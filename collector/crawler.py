"""Breadth-first crawl over the consenting members' friendship network.

The frontier lives in SQLite, so a crawl can be paused (Ctrl+C or
``--max-requests``) and resumed later. Each user is committed atomically.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import timedelta

from config import MAX_DEPTH
from database import Crawl, Database, Member, parse_time
from roblox_api import (
    AccessDeniedError,
    AuthError,
    Interrupted,
    NotFoundError,
    RequestBudgetExhausted,
    RobloxAPIError,
    RobloxClient,
)

log = logging.getLogger("collector.crawler")

class CrawlError(Exception):
    pass


@dataclass
class CrawlSummary:
    crawl_id: int
    status: str = "running"
    processed: int = 0
    fetched: int = 0
    cached: int = 0
    unavailable: int = 0
    failed: int = 0
    paused_reason: str | None = None


class Crawler:
    def __init__(self, db: Database, client: RobloxClient):
        self.db = db
        self.client = client

    def start(self, seed_id: int, max_depth: int, refresh_after_days: float) -> CrawlSummary:
        if not 0 <= max_depth <= MAX_DEPTH:
            raise CrawlError(f"Depth must be between 0 and {MAX_DEPTH}")
        if refresh_after_days < 0:
            raise CrawlError("--refresh-after cannot be negative")
        if self.db.get_member(seed_id) is None:
            raise CrawlError(
                f"User {seed_id} is not on the consent list. Add them first: python main.py consent add {seed_id}"
            )
        crawl = self.db.create_crawl(seed_id, max_depth, refresh_after_days)
        return self._run(crawl)

    def resume(self) -> CrawlSummary:
        crawl = self.db.latest_crawl(("running", "paused"))
        if crawl is None:
            last = self.db.latest_crawl(("completed",))
            if last and self.db.queue_counts(last.id)["failed"]:
                crawl = last
            else:
                raise CrawlError("Nothing to resume. Start a crawl with: python main.py crawl --seed <user>")
        self.db.requeue_failed(crawl.id)
        self.db.set_crawl_status(crawl.id, "running")
        return self._run(crawl)

    def _needs_fetch(self, member: Member, crawl: Crawl, latest_consent: str | None) -> bool:
        """Incremental rule: refetch lists that are old, or predate a new member."""
        fetched = member.friends_fetched_at
        if fetched is None:
            return True
        if latest_consent and fetched < latest_consent:
            return True
        cutoff = parse_time(crawl.started_at) - timedelta(days=crawl.refresh_after_days)
        return parse_time(fetched) < cutoff

    def _run(self, crawl: Crawl) -> CrawlSummary:
        summary = CrawlSummary(crawl.id)
        latest_consent = self.db.latest_consent_at()
        try:
            while True:
                if self.client.should_stop():
                    raise Interrupted("pause requested")
                item = self.db.next_pending(crawl.id)
                if item is None:
                    break
                user_id, depth = item
                member = self.db.get_member(user_id)
                if member is None:  # consent withdrawn while the crawl was paused
                    self.db.set_queue_state(crawl.id, user_id, "done")
                    continue

                state = "done"
                if self._needs_fetch(member, crawl, latest_consent):
                    if self.client.budget_exhausted:
                        raise RequestBudgetExhausted(f"request budget of {self.client.max_requests} used up")
                    try:
                        friend_ids = self.client.get_friend_ids(user_id)
                    except AuthError:
                        raise
                    except AccessDeniedError as exc:
                        # The seed is always fetched first: refusing it means the key does not work
                        # here. Later refusals are per-user restrictions and are only skipped.
                        if user_id == crawl.seed_id:
                            raise AuthError(
                                f"{exc}. Check that your API key has the friend:read permission. Roblox may "
                                "only let a key read its owner's friend list, so use your own account as the "
                                "seed (see 'Known limitations' in collector/README.md).",
                                exc.status,
                            ) from exc
                        self.db.record_fetch_error(user_id, str(exc))
                        summary.unavailable += 1
                        log.warning("Friend list of %s is not accessible (403); skipping", user_id)
                    except NotFoundError as exc:  # deleted or terminated account
                        self.db.record_fetch_error(user_id, str(exc))
                        summary.unavailable += 1
                        log.warning("User %s no longer exists on Roblox; skipping", user_id)
                    except RobloxAPIError as exc:
                        self.db.record_fetch_error(user_id, str(exc))
                        summary.failed += 1
                        state = "failed"
                        log.warning("Could not fetch friends of %s: %s", user_id, exc)
                    else:
                        kept = self.db.save_friend_list(user_id, friend_ids)
                        summary.fetched += 1
                        log.info(
                            "depth %d: %s - %d of %d friends are members",
                            depth, member.username or user_id, kept, len(friend_ids),
                        )
                else:
                    summary.cached += 1

                with self.db.transaction():
                    if depth < crawl.max_depth:
                        self.db.enqueue(crawl.id, self.db.neighbors(user_id), depth + 1)
                    self.db.set_queue_state(crawl.id, user_id, state)
                summary.processed += 1
        except (Interrupted, KeyboardInterrupt) as exc:
            summary.status = "paused"
            summary.paused_reason = str(exc) or "interrupted"
            self.db.set_crawl_status(crawl.id, "paused")
            return summary
        except AuthError:
            self.db.set_crawl_status(crawl.id, "paused")
            raise

        summary.status = "completed"
        self.db.set_crawl_status(crawl.id, "completed")
        return summary
