"""SQLite persistence.

Privacy invariant: the database only ever contains people who are on the
consent list (the ``members`` table). Friend IDs of non-members are discarded
before anything is written.
"""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable, Iterator

SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS members (
    user_id            INTEGER PRIMARY KEY CHECK (user_id > 0),
    consented_at       TEXT NOT NULL,
    note               TEXT,
    username           TEXT,
    display_name       TEXT,
    friends_total      INTEGER,
    friends_fetched_at TEXT,
    fetch_error        TEXT
);

-- One row per unordered pair. seen_by_a / seen_by_b record whose friend list
-- reported the friendship, so refreshing one list never drops the other's view.
CREATE TABLE IF NOT EXISTS connections (
    user_a        INTEGER NOT NULL REFERENCES members(user_id) ON DELETE CASCADE,
    user_b        INTEGER NOT NULL REFERENCES members(user_id) ON DELETE CASCADE,
    seen_by_a     INTEGER NOT NULL DEFAULT 0,
    seen_by_b     INTEGER NOT NULL DEFAULT 0,
    first_seen_at TEXT NOT NULL,
    last_seen_at  TEXT NOT NULL,
    PRIMARY KEY (user_a, user_b),
    CHECK (user_a < user_b)
);
CREATE INDEX IF NOT EXISTS idx_connections_b ON connections(user_b);

CREATE TABLE IF NOT EXISTS crawls (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    seed_id            INTEGER NOT NULL,
    max_depth          INTEGER NOT NULL,
    refresh_after_days REAL NOT NULL,
    status             TEXT NOT NULL,  -- running | paused | completed | superseded
    started_at         TEXT NOT NULL,
    updated_at         TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS crawl_queue (
    crawl_id INTEGER NOT NULL REFERENCES crawls(id) ON DELETE CASCADE,
    user_id  INTEGER NOT NULL,
    depth    INTEGER NOT NULL,
    state    TEXT NOT NULL DEFAULT 'pending',  -- pending | done | failed
    PRIMARY KEY (crawl_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_queue_next ON crawl_queue(crawl_id, state, depth);
"""


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def parse_time(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc)


@dataclass(frozen=True)
class Member:
    user_id: int
    consented_at: str
    note: str | None
    username: str | None
    display_name: str | None
    friends_total: int | None
    friends_fetched_at: str | None
    fetch_error: str | None


@dataclass(frozen=True)
class Crawl:
    id: int
    seed_id: int
    max_depth: int
    refresh_after_days: float
    status: str
    started_at: str
    updated_at: str


class Database:
    def __init__(self, path: Path | str, now: Callable[[], str] = utc_now):
        self.path = Path(path)
        self.now = now
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(path), isolation_level=None, timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        self.conn.execute("PRAGMA secure_delete = ON")  # withdrawn consent leaves no traces
        self.conn.execute("PRAGMA journal_mode = WAL")
        self.conn.executescript(SCHEMA)
        row = self.conn.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
        if row is None:
            self.conn.execute("INSERT INTO meta VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),))
        elif int(row["value"]) != SCHEMA_VERSION:
            raise RuntimeError(f"Unsupported database schema version {row['value']}")

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "Database":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Atomic block; nested uses join the outer transaction."""
        if self.conn.in_transaction:
            yield self.conn
            return
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield self.conn
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        self.conn.execute("COMMIT")

    # --------------------------------------------------------------- members

    def add_member(self, user_id: int, username: str, display_name: str, note: str | None = None) -> bool:
        """Record consent. Returns False if the user was already a member."""
        with self.transaction() as conn:
            cursor = conn.execute(
                "INSERT OR IGNORE INTO members (user_id, consented_at, note, username, display_name)"
                " VALUES (?, ?, ?, ?, ?)",
                (user_id, self.now(), note, username, display_name),
            )
            added = cursor.rowcount == 1
            if not added:
                self.update_profile(user_id, username, display_name)
        return added

    def remove_member(self, user_id: int) -> bool:
        """Withdraw consent and delete everything stored about the user."""
        with self.transaction() as conn:
            conn.execute("DELETE FROM crawl_queue WHERE user_id = ?", (user_id,))
            cursor = conn.execute("DELETE FROM members WHERE user_id = ?", (user_id,))
        if not self.conn.in_transaction:  # also clear old page images from the write-ahead log
            self.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        return cursor.rowcount == 1

    def update_profile(self, user_id: int, username: str, display_name: str) -> None:
        with self.transaction() as conn:
            conn.execute(
                "UPDATE members SET username = ?, display_name = ? WHERE user_id = ?",
                (username, display_name, user_id),
            )

    def get_member(self, user_id: int) -> Member | None:
        row = self.conn.execute("SELECT * FROM members WHERE user_id = ?", (user_id,)).fetchone()
        return Member(**dict(row)) if row else None

    def find_member_by_name(self, username: str) -> Member | None:
        row = self.conn.execute(
            "SELECT * FROM members WHERE username = ? COLLATE NOCASE", (username,)
        ).fetchone()
        return Member(**dict(row)) if row else None

    def list_members(self) -> list[Member]:
        rows = self.conn.execute("SELECT * FROM members ORDER BY consented_at, user_id")
        return [Member(**dict(r)) for r in rows]

    def member_ids(self) -> set[int]:
        return {r[0] for r in self.conn.execute("SELECT user_id FROM members")}

    def latest_consent_at(self) -> str | None:
        return self.conn.execute("SELECT MAX(consented_at) FROM members").fetchone()[0]

    # ----------------------------------------------------------- connections

    def save_friend_list(self, user_id: int, friend_ids: Iterable[int]) -> int:
        """Atomically replace ``user_id``'s view of its friendships.

        ``friend_ids`` is the complete list from Roblox; only members are kept.
        Returns the number of connections this list reported.
        """
        ids = set(friend_ids)
        members = self.member_ids()
        if user_id not in members:
            raise ValueError(f"User {user_id} has not consented")
        kept = sorted((ids & members) - {user_id})
        now = self.now()
        with self.transaction() as conn:
            conn.execute("UPDATE connections SET seen_by_a = 0 WHERE user_a = ?", (user_id,))
            conn.execute("UPDATE connections SET seen_by_b = 0 WHERE user_b = ?", (user_id,))
            for friend in kept:
                a, b = min(user_id, friend), max(user_id, friend)
                column = "seen_by_a" if a == user_id else "seen_by_b"
                conn.execute(
                    f"INSERT INTO connections (user_a, user_b, {column}, first_seen_at, last_seen_at)"
                    f" VALUES (?, ?, 1, ?, ?)"
                    f" ON CONFLICT (user_a, user_b) DO UPDATE SET {column} = 1, last_seen_at = excluded.last_seen_at",
                    (a, b, now, now),
                )
            conn.execute(
                "DELETE FROM connections WHERE seen_by_a = 0 AND seen_by_b = 0 AND (user_a = ? OR user_b = ?)",
                (user_id, user_id),
            )
            conn.execute(
                "UPDATE members SET friends_total = ?, friends_fetched_at = ?, fetch_error = NULL WHERE user_id = ?",
                (len(ids), now, user_id),
            )
        return len(kept)

    def record_fetch_error(self, user_id: int, message: str) -> None:
        with self.transaction() as conn:
            conn.execute("UPDATE members SET fetch_error = ? WHERE user_id = ?", (message[:500], user_id))

    def neighbors(self, user_id: int) -> list[int]:
        rows = self.conn.execute(
            "SELECT user_b FROM connections WHERE user_a = ? "
            "UNION SELECT user_a FROM connections WHERE user_b = ?",
            (user_id, user_id),
        )
        return sorted(r[0] for r in rows)

    def connections(self) -> list[tuple[int, int]]:
        return [(r[0], r[1]) for r in self.conn.execute("SELECT user_a, user_b FROM connections ORDER BY 1, 2")]

    def count_members(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM members").fetchone()[0]

    def count_connections(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM connections").fetchone()[0]

    # ---------------------------------------------------------------- crawls

    def create_crawl(self, seed_id: int, max_depth: int, refresh_after_days: float) -> Crawl:
        now = self.now()
        with self.transaction() as conn:
            conn.execute("UPDATE crawls SET status = 'superseded' WHERE status IN ('running', 'paused')")
            conn.execute("DELETE FROM crawl_queue")  # only the newest crawl can be resumed
            cursor = conn.execute(
                "INSERT INTO crawls (seed_id, max_depth, refresh_after_days, status, started_at, updated_at)"
                " VALUES (?, ?, ?, 'running', ?, ?)",
                (seed_id, max_depth, refresh_after_days, now, now),
            )
            crawl_id = int(cursor.lastrowid)  # type: ignore[arg-type]
            conn.execute("INSERT INTO crawl_queue (crawl_id, user_id, depth) VALUES (?, ?, 0)", (crawl_id, seed_id))
        return self.get_crawl(crawl_id)  # type: ignore[return-value]

    def get_crawl(self, crawl_id: int) -> Crawl | None:
        row = self.conn.execute("SELECT * FROM crawls WHERE id = ?", (crawl_id,)).fetchone()
        return Crawl(**dict(row)) if row else None

    def latest_crawl(self, statuses: tuple[str, ...] | None = None) -> Crawl | None:
        sql = "SELECT * FROM crawls"
        args: tuple[str, ...] = ()
        if statuses:
            sql += f" WHERE status IN ({','.join('?' * len(statuses))})"
            args = statuses
        row = self.conn.execute(sql + " ORDER BY id DESC LIMIT 1", args).fetchone()
        return Crawl(**dict(row)) if row else None

    def set_crawl_status(self, crawl_id: int, status: str) -> None:
        with self.transaction() as conn:
            conn.execute("UPDATE crawls SET status = ?, updated_at = ? WHERE id = ?", (status, self.now(), crawl_id))

    def enqueue(self, crawl_id: int, user_ids: Iterable[int], depth: int) -> None:
        """Add users to the frontier; already-queued users keep their (lower) depth."""
        with self.transaction() as conn:
            conn.executemany(
                "INSERT OR IGNORE INTO crawl_queue (crawl_id, user_id, depth) VALUES (?, ?, ?)",
                [(crawl_id, user_id, depth) for user_id in user_ids],
            )

    def next_pending(self, crawl_id: int) -> tuple[int, int] | None:
        """Next user in breadth-first order: lowest depth, then insertion order."""
        row = self.conn.execute(
            "SELECT user_id, depth FROM crawl_queue WHERE crawl_id = ? AND state = 'pending'"
            " ORDER BY depth, rowid LIMIT 1",
            (crawl_id,),
        ).fetchone()
        return (row[0], row[1]) if row else None

    def set_queue_state(self, crawl_id: int, user_id: int, state: str) -> None:
        with self.transaction() as conn:
            conn.execute(
                "UPDATE crawl_queue SET state = ? WHERE crawl_id = ? AND user_id = ?", (state, crawl_id, user_id)
            )

    def requeue_failed(self, crawl_id: int) -> int:
        with self.transaction() as conn:
            cursor = conn.execute(
                "UPDATE crawl_queue SET state = 'pending' WHERE crawl_id = ? AND state = 'failed'", (crawl_id,)
            )
        return cursor.rowcount

    def queue_counts(self, crawl_id: int) -> dict[str, int]:
        counts = {"pending": 0, "done": 0, "failed": 0}
        for row in self.conn.execute(
            "SELECT state, COUNT(*) FROM crawl_queue WHERE crawl_id = ? GROUP BY state", (crawl_id,)
        ):
            counts[row[0]] = row[1]
        return counts
