#!/usr/bin/env python3
"""Command-line interface of the Roblox Social Graph collector."""

from __future__ import annotations

import argparse
import logging
import signal
import sys
from pathlib import Path
from types import FrameType
from typing import Sequence

from config import (
    DEFAULT_DEPTH,
    DEFAULT_EXPORT_PATH,
    DEFAULT_REFRESH_AFTER_DAYS,
    MAX_DEPTH,
    PUBLIC_EXPORT_PATH,
    Config,
    load_config,
)
from crawler import CrawlError, Crawler, CrawlSummary
from database import Database
from demo_data import demo_graph
from exporter import ExportError, build_graph, check_destination, write_json
from roblox_api import AuthError, Interrupted, RobloxAPIError, RobloxClient

log = logging.getLogger("collector")

CONSENT_NOTICE = (
    "Only add people who have agreed to appear in your graph (for under-16s, with a parent's "
    "permission). Remove anyone who asks: python main.py consent remove <user>"
)


class UsageError(Exception):
    pass


class PauseSignal:
    """First Ctrl+C pauses gracefully; a second one aborts immediately."""

    def __init__(self) -> None:
        self.requested = False

    def __call__(self) -> bool:
        return self.requested

    def handle(self, signum: int, frame: FrameType | None) -> None:
        if self.requested:
            raise KeyboardInterrupt
        self.requested = True
        print("\nPausing after the current request... (Ctrl+C again to abort)", file=sys.stderr)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="main.py",
        description="Collect the friendship graph of consenting Roblox users into SQLite and export it.",
    )
    parser.add_argument("--db", type=Path, help="SQLite database (default: database/graph.db)")
    parser.add_argument("-v", "--verbose", action="store_true", help="show debug logging")
    commands = parser.add_subparsers(dest="command", required=True)

    consent = commands.add_parser("consent", help="manage who has agreed to be included")
    actions = consent.add_subparsers(dest="action", required=True)
    add = actions.add_parser("add", help="add users (usernames or IDs)")
    add.add_argument("users", nargs="*", help="usernames or numeric IDs; prefix a numeric username with @")
    add.add_argument("--file", type=Path, help="file with one username/ID per line (# for comments)")
    add.add_argument("--note", help="e.g. how/when consent was given")
    remove = actions.add_parser("remove", help="withdraw consent and delete their data")
    remove.add_argument("users", nargs="+")
    actions.add_parser("list", help="show all members")

    crawl = commands.add_parser("crawl", help="crawl breadth-first from a seed (incremental)")
    crawl.add_argument("--seed", required=True, help="username or numeric ID of a member")
    crawl.add_argument("--depth", type=int, default=DEFAULT_DEPTH, help=f"hops from the seed, 0-{MAX_DEPTH} (default {DEFAULT_DEPTH})")
    crawl.add_argument(
        "--refresh-after", type=float, default=DEFAULT_REFRESH_AFTER_DAYS, metavar="DAYS",
        help=f"reuse friend lists younger than this (default {DEFAULT_REFRESH_AFTER_DAYS:g}; 0 refetches all)",
    )
    crawl.add_argument("--max-requests", type=int, help="pause after this many API requests")

    resume = commands.add_parser("resume", help="continue a paused crawl and retry failures")
    resume.add_argument("--max-requests", type=int, help="pause after this many API requests")

    commands.add_parser("status", help="summarise the database")

    export = commands.add_parser("export", help="write the graph as JSON")
    export.add_argument("--public", action="store_true", help="anonymized export for the public website")
    export.add_argument("--output", type=Path, help="destination (default: exports/graph.json)")

    demo = commands.add_parser("demo", help="write a synthetic demo graph (no API access)")
    demo.add_argument("--output", type=Path, default=PUBLIC_EXPORT_PATH)
    demo.add_argument("--size", type=int, default=180)
    return parser


def read_identifiers(users: Sequence[str], file: Path | None) -> list[str]:
    identifiers = [u.strip() for u in users if u.strip()]
    if file:
        if not file.is_file():
            raise UsageError(f"No such file: {file}")
        for line in file.read_text(encoding="utf-8-sig").splitlines():  # tolerate a BOM
            entry = line.split("#", 1)[0].strip()
            if entry:
                identifiers.append(entry)
    if not identifiers:
        raise UsageError("Give at least one username or user ID (or --file)")
    return identifiers


def split_identifiers(identifiers: Sequence[str]) -> tuple[list[int], list[str]]:
    """Digits are user IDs; anything else (or @-prefixed) is a username."""
    ids: list[int] = []
    names: list[str] = []
    for item in identifiers:
        if item.startswith("@"):
            names.append(item[1:])
        elif item.isdigit():
            if int(item) <= 0:
                raise UsageError(f"Invalid user ID: {item}")
            ids.append(int(item))
        else:
            names.append(item)
    return ids, names


def resolve_seed(db: Database, client: RobloxClient, identifier: str) -> int:
    ids, names = split_identifiers([identifier])
    if ids:
        return ids[0]
    member = db.find_member_by_name(names[0])
    if member:
        return member.user_id
    profile = client.resolve_usernames(names).get(names[0].lower())
    if profile is None:
        raise UsageError(f"Roblox has no user named {names[0]!r}")
    return profile.user_id


def cmd_consent(args: argparse.Namespace, db: Database, client: RobloxClient) -> int:
    if args.action == "list":
        members = db.list_members()
        for member in members:
            note = f"  ({member.note})" if member.note else ""
            print(f"{member.user_id:>14}  {member.username or '?':<22} added {member.consented_at[:10]}{note}")
        print(f"{len(members)} member(s)")
        return 0

    if args.action == "remove":
        ids, names = split_identifiers(read_identifiers(args.users, None))
        for name in names:
            member = db.find_member_by_name(name)
            if member:
                ids.append(member.user_id)
            else:
                print(f"Not a member: {name}")
        removed = sum(db.remove_member(uid) for uid in ids)
        print(f"Removed {removed} member(s) and their connections.")
        print("Export again (and re-publish) so earlier exports no longer include them.")
        return 0 if removed else 1

    ids, names = split_identifiers(read_identifiers(args.users, args.file))
    profiles = client.get_profiles(ids) if ids else {}
    by_name = client.resolve_usernames(names) if names else {}
    missing = [str(uid) for uid in ids if uid not in profiles] + [n for n in names if n.lower() not in by_name]
    added = 0
    for profile in [*profiles.values(), *by_name.values()]:
        if db.add_member(profile.user_id, profile.username, profile.display_name, args.note):
            added += 1
            print(f"Added {profile.username} ({profile.user_id})")
        else:
            print(f"Already a member: {profile.username} ({profile.user_id})")
    for item in missing:
        print(f"Not found on Roblox: {item}", file=sys.stderr)
    if added:
        print(CONSENT_NOTICE)
    return 1 if missing else 0


def report(summary: CrawlSummary, db: Database, client: RobloxClient) -> None:
    print(
        f"Crawl #{summary.crawl_id} {summary.status}: {summary.processed} processed "
        f"({summary.fetched} fetched, {summary.cached} reused, {summary.unavailable} unavailable, "
        f"{summary.failed} failed), {client.requests_made} API requests."
    )
    print(f"Database: {db.count_members()} members, {db.count_connections()} connections.")
    if summary.status == "paused":
        print(f"Paused ({summary.paused_reason}). Continue with: python main.py resume")
    elif summary.failed:
        print("Some friend lists could not be fetched (see the warnings above). Retry with: python main.py resume")


def cmd_status(db: Database) -> int:
    print(f"Database: {db.path}")
    print(f"Members: {db.count_members()}   Connections: {db.count_connections()}")
    crawl = db.latest_crawl(("completed", "paused", "running"))
    if crawl is None:
        print("No crawl yet.")
        return 0
    counts = db.queue_counts(crawl.id)
    print(
        f"Last crawl #{crawl.id}: {crawl.status}, seed {crawl.seed_id}, depth {crawl.max_depth}, "
        f"started {crawl.started_at[:19]}Z"
    )
    print(f"Queue: {counts['done']} done, {counts['pending']} pending, {counts['failed']} failed")
    problems = [m for m in db.list_members() if m.fetch_error]
    for member in problems[:10]:
        print(f"  ! {member.username or member.user_id}: {member.fetch_error}")
    return 0


def run(args: argparse.Namespace, config: Config) -> int:
    if args.command == "demo":
        write_json(demo_graph(args.size), args.output, private=False)
        print(f"Wrote synthetic demo graph to {args.output}")
        return 0

    pause = PauseSignal()
    previous = signal.signal(signal.SIGINT, pause.handle)
    try:
        with Database(config.database_path) as db:
            client = RobloxClient(config, should_stop=pause, max_requests=getattr(args, "max_requests", None))
            if args.command == "consent":
                return cmd_consent(args, db, client)
            if args.command == "status":
                return cmd_status(db)
            if args.command == "export":
                path = args.output or (PUBLIC_EXPORT_PATH if args.public else DEFAULT_EXPORT_PATH)
                check_destination(path, public=args.public)
                document = build_graph(db, public=args.public)
                write_json(document, path, private=not args.public)
                meta = document["metadata"]
                kind = "anonymized public" if args.public else "identified (local use only)"
                print(f"Wrote {meta['total_users']} users, {meta['total_connections']} connections [{kind}] to {path}")
                return 0

            if not config.api_key:
                raise AuthError("No API key. Set ROBLOX_API_KEY in your environment or .env (see collector/README.md)")
            crawler = Crawler(db, client)
            if args.command == "crawl":
                if db.count_members() == 0:
                    raise CrawlError("No members yet. Start with: python main.py consent add <your username>")
                seed = resolve_seed(db, client, args.seed)
                summary = crawler.start(seed, args.depth, args.refresh_after)
            else:
                summary = crawler.resume()
            report(summary, db, client)
            return 0
    finally:
        signal.signal(signal.SIGINT, previous)


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO, format="%(message)s")
    # urllib3 debug logs can include request details; keep them quiet even with -v.
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    try:
        config = load_config().with_overrides(database_path=args.db)
        return run(args, config)
    except (UsageError, CrawlError, ExportError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    except AuthError as exc:
        print(f"Authentication error: {exc}", file=sys.stderr)
        return 3
    except RobloxAPIError as exc:
        print(f"Roblox API error: {exc}", file=sys.stderr)
        return 4
    except (Interrupted, KeyboardInterrupt):
        print("Interrupted.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
