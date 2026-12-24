#!/usr/bin/env python3
"""Roblox Social Graph: collect your own friend list into a local SQLite database.

    python collector/collector.py                 start or continue a collection
    python collector/collector.py --status        database summary (no API)
    python collector/collector.py --export        rewrite the JSON export (no API)
    python collector/collector.py --check         check setup and API key
    python collector/collector.py --backup        verified, timestamped database copy
    python collector/collector.py --restore FILE  replace the database with a backup
    python collector/collector.py --reset-state   forget an unfinished collection's position
    python collector/collector.py --delete-data   delete all collected data

Guide (Persian): collector/README_FA.md
"""

from __future__ import annotations

import argparse
import contextlib
import getpass
import importlib.metadata
import logging
import os
import signal
import sqlite3
import sys
import tempfile
from datetime import timedelta
from pathlib import Path
from types import FrameType
from typing import TYPE_CHECKING, Iterator

from config import ConfigError, Paths, Settings, check_api_key, load_settings
from database import (
    TIME_FORMAT,
    Database,
    DatabaseError,
    backup_database,
    parse_time,
    restore_database,
    verify_database,
)
from exporter import ExportError, build_export, write_json
from logger import close_logging, redact, register_secret, setup_logging

if TYPE_CHECKING:  # api_client needs "requests"; --check must work without it
    from api_client import RobloxClient

MIN_PYTHON = (3, 11)
MAX_PAGES = 200  # far above Roblox's friend limit; stops cursor loops
EXIT_OK, EXIT_CANCELLED, EXIT_USAGE, EXIT_AUTH, EXIT_ROBLOX, EXIT_DATA, EXIT_INTERRUPTED = 0, 1, 2, 3, 4, 5, 130
KEY_PAGE = "https://create.roblox.com/dashboard/credentials"

log = logging.getLogger("rsg")


class EmptyListError(Exception):
    pass


class StopSignal:
    """First Ctrl+C stops after the current request; a second one aborts at once."""

    def __init__(self) -> None:
        self.requested = False

    def __call__(self) -> bool:
        return self.requested

    def handle(self, signum: int, frame: FrameType | None) -> None:
        if self.requested:
            raise KeyboardInterrupt
        self.requested = True
        print("\nStopping after the current request... (Ctrl+C again to abort now)", file=sys.stderr)


@contextlib.contextmanager
def exclusive_access(paths: Paths) -> Iterator[None]:
    """One writing command per data folder. The system drops the lock even if the process dies."""
    lock = sqlite3.connect(paths.lock_file, timeout=0, isolation_level=None)
    try:
        try:
            lock.execute("BEGIN EXCLUSIVE")
        except sqlite3.OperationalError:
            raise DatabaseError("Another collector is already working on this data folder.") from None
        yield
    finally:
        lock.close()


# ---------------------------------------------------------------- collection


def identify_owner(db: Database, client: "RobloxClient", settings: Settings) -> int:
    """The key's own account: the only friend list this collector reads."""
    from api_client import AccessDeniedError, AuthError, NotFoundError

    info = client.introspect_key()
    if not info.enabled:
        raise AuthError(f"This API key is disabled. Enable it on {KEY_PAGE}")
    if info.expired:
        raise AuthError(f"This API key has expired. Create a new one on {KEY_PAGE}")
    if settings.owner_id and info.user_id != settings.owner_id:
        raise AuthError(
            f"This API key belongs to user {info.user_id}, not ROBLOX_OWNER_ID {settings.owner_id}. "
            "Use a key created by the owner account."
        )
    if "friend:read" not in info.scopes:
        log.warning("The key does not list the friend:read permission, so Roblox may refuse to read friends.")

    db.upsert_user(info.user_id)
    try:
        profile = client.get_user(info.user_id)
    except NotFoundError:
        raise AuthError(f"Roblox says account {info.user_id} is not available") from None
    except AccessDeniedError:
        log.warning("This key may not read user profiles, so names are left empty.")
    else:
        db.record_profile(info.user_id, profile.username, profile.display_name)
    name = db.get_user(info.user_id)["username"] or "name unknown"
    log.info("API key accepted. Owner: %s (ID %d)", name, info.user_id)
    return info.user_id


def prepare_run(db: Database, owner_id: int, settings: Settings) -> int:
    """Continue a recent unfinished run; otherwise start a new one."""
    state = db.get_state(owner_id)
    if state is not None:
        age = parse_time(db.now()) - parse_time(state["updated_at"])
        if age <= timedelta(seconds=settings.resume_window_seconds):
            run_id = db.resume_run(owner_id)
            where = "the friend list is already saved"
            if not state["list_complete"]:
                where = f"continuing after page {state['last_successful_page']}"
            log.info("Resuming collection #%d: %s", run_id, where)
            return run_id
        log.info("The unfinished collection is too old to continue reliably; reading the list again.")
        db.abandon(owner_id, "too old to resume")
    run_id = db.start_run(owner_id)
    log.info("Starting collection #%d", run_id)
    return run_id


def read_friend_list(db: Database, client: "RobloxClient", owner_id: int) -> None:
    """Page through friends/find, saving each page before asking for the next."""
    from api_client import BadRequestError, RobloxAPIError

    restarted = False
    while not (state := db.get_state(owner_id))["list_complete"]:
        cursor = state["cursor"]
        try:
            page = client.get_friends_page(owner_id, cursor)
        except BadRequestError:
            if cursor is None or restarted:
                raise
            restarted = True
            log.warning("Roblox no longer accepts the saved position; reading the list again from page 1.")
            db.restart_traversal(owner_id)
            continue
        if page.next_cursor is not None and page.next_cursor == cursor:
            raise RobloxAPIError("The friend pages keep returning the same cursor; stopping")
        if state["last_successful_page"] >= MAX_PAGES:
            raise RobloxAPIError(f"More than {MAX_PAGES} friend pages; stopping")
        number = db.save_page(owner_id, page.friends, hidden=page.hidden, next_cursor=page.next_cursor)
        log.info("Page %d saved: %d users", number, len(page.friends))


def fetch_names(db: Database, client: "RobloxClient", run_id: int, settings: Settings) -> None:
    """Usernames and display names (one Get User request per account), and account status."""
    from api_client import AccessDeniedError, AuthError, NotFoundError, RobloxAPIError

    stale = (parse_time(db.now()) - timedelta(days=settings.profile_refresh_days)).strftime(TIME_FORMAT)
    pending = db.profiles_needed(run_id, stale)
    if not pending:
        return
    log.info("Looking up names for %d accounts (one request each)", len(pending))
    failures = 0
    for done, user_id in enumerate(pending, 1):
        try:
            profile = client.get_user(user_id)
        except NotFoundError:
            # The account itself is gone, so its friend list cannot be available.
            log.debug("User %d is unavailable (404)", user_id)
            db.record_status(user_id, "friend_not_available", "Get User: not found (404)")
            failures = 0
        except AccessDeniedError:
            # A name lookup being refused says nothing about the friend list,
            # so these users stay not_expanded rather than permission_denied:
            # that status is for a refused friend-list read (imported datasets).
            log.warning("This key may not read user profiles; the other friends stay listed by ID.")
            return
        except AuthError:
            raise
        except RobloxAPIError as exc:
            log.debug("Name lookup for %d failed: %s", user_id, exc)
            db.record_status(user_id, "temporary_error", redact(str(exc)))
            failures += 1
            if failures >= 3:
                log.warning("Name lookups keep failing; the rest are tried again on the next run.")
                return
        else:
            db.record_profile(user_id, profile.username, profile.display_name)
            failures = 0
        if done % 50 == 0 or done == len(pending):
            log.info("Names: %d/%d", done, len(pending))


def collect(db: Database, client: "RobloxClient", settings: Settings, *, accept_empty: bool = False) -> int:
    """One complete collection run (or the rest of one). Returns the owner ID."""
    from api_client import Interrupted

    owner_id = identify_owner(db, client, settings)
    run_id = prepare_run(db, owner_id, settings)
    try:
        read_friend_list(db, client, owner_id)
        fetch_names(db, client, run_id, settings)
        friends = db.listed_friend_count(run_id)
        known = db.current_friend_count(owner_id)
        if friends == 0 and known and not accept_empty:
            raise EmptyListError(
                f"Roblox returned no friends, but {known} are stored. Nothing was changed. This can happen "
                "with privacy settings or an API problem. If you really have no friends now, run again "
                "with --accept-empty."
            )
        hidden = db.get_run(run_id)["hidden_entries"]
        added, removed = db.complete_run(run_id)
    except (Interrupted, KeyboardInterrupt):
        db.stop_run(run_id, "interrupted", "stopped by the user")
        raise
    except EmptyListError as exc:
        db.stop_run(run_id, "failed", str(exc), keep_state=False)
        raise
    except Exception as exc:
        db.stop_run(run_id, "failed", redact(f"{type(exc).__name__}: {exc}"))
        raise
    log.info("Collection completed: %d friends (%d new, %d no longer listed)", friends, added, removed)
    if hidden:
        log.warning("Roblox hid %d entries (no ID), so some friendships may be missing.", hidden)
    return owner_id


def write_export(db: Database, owner_id: int, paths: Paths) -> None:
    write_json(build_export(db, owner_id, generated_at=db.now()), paths.export_file)
    log.info("JSON export generated: %s", paths.export_file)


# ------------------------------------------------------------------ commands


def interactive() -> bool:
    return sys.stdin is not None and sys.stdin.isatty()


def get_api_key(settings: Settings) -> str:
    key = settings.api_key
    if key:
        log.info("Using the API key from the ROBLOX_API_KEY environment variable")
    else:
        if not interactive():
            raise ConfigError("Set the ROBLOX_API_KEY environment variable (there is no terminal to ask in).")
        key = getpass.getpass("Roblox Open Cloud API key (input is hidden): ")
    register_secret(key.strip())
    return check_api_key(key)


def confirm(word: str, assume_yes: bool) -> bool:
    if assume_yes:
        return True
    try:
        return input(f"Type {word} to continue: ").strip() == word
    except EOFError:
        return False


def open_database(paths: Paths) -> Database:
    return Database(paths.database, backups_dir=paths.backups_dir)


def cmd_collect(settings: Settings, args: argparse.Namespace) -> int:
    from api_client import AccessDeniedError, AuthError, Interrupted, RobloxAPIError, RobloxClient

    api_key = get_api_key(settings)
    stop = StopSignal()
    previous = signal.signal(signal.SIGINT, stop.handle)
    try:
        client = RobloxClient(settings, api_key, should_stop=stop)
        with open_database(settings.paths) as db:
            owner_id = collect(db, client, settings, accept_empty=args.accept_empty)
            write_export(db, owner_id, settings.paths)
    except Interrupted:
        log.warning("Stopped. Saved pages are kept; run again within an hour to continue where it left off.")
        return EXIT_INTERRUPTED
    except AuthError as exc:
        log.error("%s", exc)
        log.error("Check the key on %s", KEY_PAGE)
        return EXIT_AUTH
    except AccessDeniedError as exc:
        log.error("%s", exc)
        log.error("The key needs the friend:read permission, and can only be relied on for your own friends.")
        return EXIT_AUTH
    except EmptyListError as exc:
        log.error("%s", exc)
        return EXIT_ROBLOX
    except RobloxAPIError as exc:
        log.error("%s", exc)
        log.error("No friendships were removed. Saved pages are kept; run again to continue.")
        return EXIT_ROBLOX
    finally:
        signal.signal(signal.SIGINT, previous)
    return EXIT_OK


def cmd_status(settings: Settings, args: argparse.Namespace) -> int:
    paths = settings.paths
    print(f"Database:          {paths.database}")
    if not paths.database.exists():
        print("No data yet. Run: python collector/collector.py")
        return EXIT_OK
    with open_database(paths) as db:
        latest = db.latest_run()
        owner_id = settings.owner_id or (latest["owner_user_id"] if latest else None)
        counts = db.counts(owner_id)
        owner = db.get_user(owner_id) if owner_id else None
        last_success = db.latest_run(owner_id, status="completed")
        last = db.latest_run(owner_id)
        state = db.get_state(owner_id) if owner_id else None

    name = f" ({owner['username']})" if owner and owner["username"] else ""
    print(f"Owner ID:          {owner_id or 'unknown'}{name}")
    print(f"Users:             {counts['users']}")
    print(
        f"Friendships:       {counts['friendships']} total, {counts['current']} current, "
        f"{counts['historical']} historical"
    )
    accounts = ", ".join(f"{status.replace('_', ' ')} {n}" for status, n in sorted(counts["accounts"].items()))
    print(f"Account status:    {accounts or 'none'}")
    if last:
        print(
            f"Last run:          #{last['run_id']} {last['status']}, {last['pages_collected']} pages, "
            f"{last['users_collected']} users (started {last['started_at'][:19]} UTC)"
        )
        if last["error_message"]:
            print(f"                   {last['error_message']}")
    else:
        print("Last run:          none")
    print(f"Last successful:   {last_success['finished_at'][:19] + ' UTC' if last_success else 'never'}")
    if state:
        print(f"Unfinished:        page {state['last_successful_page']} saved; run the collector to continue")
    export = paths.export_file
    print(f"Export file:       {export}{'' if export.exists() else ' (not generated yet)'}")
    return EXIT_OK


def cmd_export(settings: Settings, args: argparse.Namespace) -> int:
    paths = settings.paths
    if not paths.database.exists():
        raise DatabaseError("No database yet. Run a collection first: python collector/collector.py")
    with open_database(paths) as db:
        latest = db.latest_run(settings.owner_id, status="completed")
        if latest is None:
            raise ExportError("No successful collection yet, so there is nothing to export.")
        write_export(db, latest["owner_user_id"], paths)
    return EXIT_OK


def cmd_check(settings: Settings, args: argparse.Namespace) -> int:
    problems = 0

    def check(ok: bool, message: str) -> None:
        nonlocal problems
        if ok:
            log.info("OK    %s", message)
        else:
            problems += 1
            log.error("FAIL  %s", message)

    version = ".".join(map(str, sys.version_info[:3]))
    check(sys.version_info >= MIN_PYTHON, f"Python {version} (3.11 or newer needed)")
    try:
        check(True, f"requests {importlib.metadata.version('requests')}")
    except importlib.metadata.PackageNotFoundError:
        check(False, "requests is missing: pip install -r collector/requirements.txt")
    check(True, f"SQLite {sqlite3.sqlite_version}")

    paths = settings.paths
    try:
        with tempfile.TemporaryFile(dir=paths.data_dir):
            pass
        check(True, f"Data folder is writable: {paths.data_dir}")
    except OSError as exc:
        check(False, f"Data folder is not writable: {paths.data_dir} ({exc})")
    if paths.database.exists():
        try:
            check(True, f"Database is healthy (schema {verify_database(paths.database)})")
        except DatabaseError as exc:
            check(False, str(exc))
    else:
        check(True, "Database will be created on the first collection")

    if not settings.api_key:
        log.info("--    No ROBLOX_API_KEY set; the collector asks for it (hidden) when you collect.")
    else:
        try:
            key = check_api_key(settings.api_key)
            from api_client import RobloxAPIError, RobloxClient

            info = RobloxClient(settings, key).introspect_key()
        except ImportError:
            check(False, "Cannot test the API key without the requests package")
        except (ConfigError, RobloxAPIError) as exc:
            check(False, f"API key check: {exc}")
        else:
            check(info.enabled and not info.expired, f"API key is active; it belongs to user {info.user_id}")
            check("friend:read" in info.scopes, "API key has the friend:read permission")
            if settings.owner_id:
                check(info.user_id == settings.owner_id, f"API key owner matches ROBLOX_OWNER_ID {settings.owner_id}")

    if problems:
        log.error("%d problem(s) found", problems)
        return EXIT_USAGE
    log.info("Everything looks ready.")
    return EXIT_OK


def cmd_backup(settings: Settings, args: argparse.Namespace) -> int:
    target = backup_database(settings.paths.database, settings.paths.backups_dir)
    log.info("Backup written and verified: %s", target)
    return EXIT_OK


def cmd_restore(settings: Settings, args: argparse.Namespace) -> int:
    paths = settings.paths
    verify_database(args.restore)
    print(f"This replaces {paths.database}\n        with {args.restore}")
    print("The current database is backed up first.")
    if not confirm("RESTORE", args.yes):
        log.warning("Cancelled; nothing changed.")
        return EXIT_CANCELLED
    previous = restore_database(args.restore, paths.database, paths.backups_dir)
    log.info("Database restored from %s", args.restore)
    if previous:
        log.info("The previous database is kept at %s", previous)
    return EXIT_OK


def cmd_reset_state(settings: Settings, args: argparse.Namespace) -> int:
    if not settings.paths.database.exists():
        log.info("Nothing to reset: there is no database yet.")
        return EXIT_OK
    with open_database(settings.paths) as db:
        states = db.incomplete_states()
        for state in states:
            db.abandon(state["owner_user_id"], "reset by the user")
    if states:
        log.info("Unfinished collection cleared. All collected records are kept.")
    else:
        log.info("Nothing to reset: there is no unfinished collection.")
    return EXIT_OK


def data_files(paths: Paths, *, include_backups: bool) -> list[Path]:
    """Only the files the collector itself creates."""
    database = paths.database
    files = [database, Path(f"{database}-wal"), Path(f"{database}-shm")]
    files += sorted(paths.exports_dir.glob("*.json")) + sorted(paths.logs_dir.glob("collector.log*"))
    if include_backups:
        files += sorted(paths.backups_dir.glob("Roblox_Social_Graph*.db*"))
    return [path for path in files if path.is_file()]


def cmd_delete_data(settings: Settings, args: argparse.Namespace) -> int:
    paths = settings.paths
    files = data_files(paths, include_backups=not args.keep_backups)
    if not files:
        print("There is no collected data to delete.")
        return EXIT_OK
    print("This permanently deletes:")
    for path in files:
        print(f"  {path}")
    if args.keep_backups:
        print(f"Backups in {paths.backups_dir} are kept.")
    if not confirm("DELETE", args.yes):
        print("Cancelled; nothing deleted.")
        return EXIT_CANCELLED
    for path in files:
        path.unlink(missing_ok=True)
    print(f"Deleted {len(files)} files.")
    return EXIT_OK


COMMANDS = {
    "status": cmd_status,
    "export": cmd_export,
    "check": cmd_check,
    "backup": cmd_backup,
    "restore": cmd_restore,
    "reset_state": cmd_reset_state,
    "delete_data": cmd_delete_data,
}


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="collector.py",
        description="Collect your own Roblox friend list into a local database. "
        "Without an option, it starts or continues a collection.",
    )
    command = parser.add_mutually_exclusive_group()
    command.add_argument("--status", action="store_true", help="show what the database holds (no API)")
    command.add_argument("--export", action="store_true", help="rewrite the JSON export (no API)")
    command.add_argument("--check", action="store_true", help="check setup, dependencies and the API key")
    command.add_argument("--backup", action="store_true", help="make a verified copy of the database")
    command.add_argument("--restore", metavar="FILE", type=Path, help="replace the database with a backup")
    command.add_argument("--reset-state", action="store_true", help="forget an unfinished collection's position")
    command.add_argument("--delete-data", action="store_true", help="delete the database, exports, logs and backups")
    parser.add_argument("--yes", action="store_true", help="skip the confirmation for --restore and --delete-data")
    parser.add_argument("--keep-backups", action="store_true", help="with --delete-data: keep backups")
    parser.add_argument("--accept-empty", action="store_true", help="accept an empty friend list from Roblox")
    parser.add_argument("-v", "--verbose", action="store_true", help="show details")
    return parser


def main(argv: list[str] | None = None) -> int:
    if sys.version_info < MIN_PYTHON:
        print("Python 3.11 or newer is needed.", file=sys.stderr)
        return EXIT_USAGE
    args = build_parser().parse_args(argv)
    try:
        settings = load_settings()
        register_secret(settings.api_key)
        if not args.delete_data:  # deleting must not create a new log
            settings.paths.create()
        setup_logging(None if args.delete_data else settings.paths.log_file, verbose=args.verbose)
    except (ConfigError, OSError) as exc:
        print(f"[ERROR] {redact(str(exc))}", file=sys.stderr)
        return EXIT_USAGE

    command = next((fn for name, fn in COMMANDS.items() if getattr(args, name)), cmd_collect)
    writes = command in (cmd_collect, cmd_restore, cmd_reset_state, cmd_delete_data)
    try:
        guard = writes and settings.paths.data_dir.is_dir()
        with exclusive_access(settings.paths) if guard else contextlib.nullcontext():
            code = command(settings, args)
        if command is cmd_delete_data and code == EXIT_OK:
            settings.paths.lock_file.unlink(missing_ok=True)
        return code
    except ConfigError as exc:
        log.error("%s", exc)
        return EXIT_USAGE
    except ModuleNotFoundError as exc:
        log.error("The Python package %r is missing in %s", exc.name, sys.executable)
        log.error("Activate your virtual environment, or run: python -m pip install -r collector/requirements.txt")
        return EXIT_USAGE
    except (DatabaseError, ExportError, OSError) as exc:
        log.error("%s", exc)
        return EXIT_DATA
    except sqlite3.Error as exc:
        log.error("Database error: %s. Is another collector running?", exc)
        return EXIT_DATA
    except KeyboardInterrupt:
        log.warning("Aborted.")
        return EXIT_INTERRUPTED
    except Exception:
        log.exception("Unexpected error. Please report it (the log never contains your API key).")
        return EXIT_ROBLOX
    finally:
        close_logging()


if __name__ == "__main__":
    os.umask(0o077)  # the database, logs and backups are readable by you only
    raise SystemExit(main())
