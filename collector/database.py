"""SQLite storage: schema and migrations, collection runs, backups.

The latest friendship state (``friendships``) is kept apart from the record of
what each run saw (``collection_runs`` and ``run_friends``). Friendships change
only when a run completes, so a partial run can never remove anything.
"""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable, Iterator

TIME_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"
FRIEND_SOURCE = "friends/find"
BACKUP_PREFIX = "Roblox_Social_Graph_"

# The expansion status of a user's friend list. Only ``expanded`` means the
# list was actually read; the website uses these exact names in its JSON.
EXPANSION_STATUSES = (
    "expanded",
    "not_expanded",
    "friend_not_available",
    "temporary_error",
    "permission_denied",
)
# Evidence quality, for merge/conflict decisions: a failure or a missing check
# must never replace a conclusive answer from Roblox.
STATUS_RANK = {
    "expanded": 5,
    "friend_not_available": 4,
    "permission_denied": 3,
    "temporary_error": 2,
    "not_expanded": 1,
}

# Append new migrations; never edit one that has been released.
# Each entry is a tuple of statements applied in one transaction.
MIGRATIONS: list[tuple[str, ...]] = [
    (
        """CREATE TABLE users (
            user_id            INTEGER PRIMARY KEY CHECK (user_id > 0),
            username           TEXT,
            display_name       TEXT,
            account_status     TEXT NOT NULL DEFAULT 'not_expanded' CHECK (
                account_status IN ('accessible', 'not_expanded', 'inaccessible', 'temporary_error')),
            status_reason      TEXT,
            status_checked_at  TEXT,
            profile_checked_at TEXT,
            first_seen         TEXT NOT NULL,
            last_seen          TEXT NOT NULL,
            metadata_json      TEXT NOT NULL DEFAULT '{}'
        )""",
        """CREATE TABLE friendships (
            user_id        INTEGER NOT NULL REFERENCES users(user_id),
            friend_user_id INTEGER NOT NULL REFERENCES users(user_id),
            source         TEXT NOT NULL,
            collected_at   TEXT NOT NULL,  -- last complete run that saw it
            is_current     INTEGER NOT NULL DEFAULT 1 CHECK (is_current IN (0, 1)),
            first_seen     TEXT NOT NULL,
            ended_at       TEXT,           -- first complete run that no longer saw it
            PRIMARY KEY (user_id, friend_user_id),
            CHECK (user_id <> friend_user_id)
        )""",
        "CREATE INDEX idx_friendships_friend ON friendships(friend_user_id)",
        "CREATE INDEX idx_friendships_current ON friendships(is_current, user_id)",
        """CREATE TABLE collection_runs (
            run_id          INTEGER PRIMARY KEY AUTOINCREMENT,
            owner_user_id   INTEGER NOT NULL REFERENCES users(user_id),
            started_at      TEXT NOT NULL,
            finished_at     TEXT,
            status          TEXT NOT NULL CHECK (
                status IN ('running', 'completed', 'interrupted', 'failed', 'abandoned')),
            pages_collected INTEGER NOT NULL DEFAULT 0,
            users_collected INTEGER NOT NULL DEFAULT 0,
            hidden_entries  INTEGER NOT NULL DEFAULT 0,
            friends_added   INTEGER,
            friends_removed INTEGER,
            error_message   TEXT
        )""",
        "CREATE INDEX idx_runs_owner ON collection_runs(owner_user_id, status)",
        """CREATE TABLE run_friends (
            run_id         INTEGER NOT NULL REFERENCES collection_runs(run_id),
            friend_user_id INTEGER NOT NULL REFERENCES users(user_id),
            traversal      INTEGER NOT NULL,  -- goes up when paging restarts
            page_number    INTEGER NOT NULL,
            seen_at        TEXT NOT NULL,
            PRIMARY KEY (run_id, friend_user_id)
        )""",
        """CREATE TABLE collection_state (
            owner_user_id        INTEGER PRIMARY KEY REFERENCES users(user_id),
            run_id               INTEGER NOT NULL REFERENCES collection_runs(run_id),
            cursor               TEXT,
            last_successful_page INTEGER NOT NULL DEFAULT 0,
            traversal            INTEGER NOT NULL DEFAULT 1,
            list_complete        INTEGER NOT NULL DEFAULT 0,
            updated_at           TEXT NOT NULL,
            status               TEXT NOT NULL CHECK (status IN ('in_progress', 'interrupted', 'failed'))
        )""",
    ),
    # v2: expansion statuses renamed to the website's canonical names
    # (accessible -> expanded, inaccessible -> friend_not_available) and the
    # new permission_denied status added. Rebuilding ``users`` needs foreign
    # keys off while the old table is dropped (see _migrate).
    (
        "PRAGMA legacy_alter_table = ON",
        "ALTER TABLE users RENAME TO users_old_v1",
        """CREATE TABLE users (
            user_id            INTEGER PRIMARY KEY CHECK (user_id > 0),
            username           TEXT,
            display_name       TEXT,
            account_status     TEXT NOT NULL DEFAULT 'not_expanded' CHECK (
                account_status IN ('expanded', 'not_expanded', 'friend_not_available', 'temporary_error', 'permission_denied')),
            status_reason      TEXT,
            status_checked_at  TEXT,
            profile_checked_at TEXT,
            first_seen         TEXT NOT NULL,
            last_seen          TEXT NOT NULL,
            metadata_json      TEXT NOT NULL DEFAULT '{}'
        )""",
        """INSERT INTO users (user_id, username, display_name, account_status, status_reason,
                status_checked_at, profile_checked_at, first_seen, last_seen, metadata_json)
           SELECT user_id, username, display_name,
                  CASE account_status WHEN 'accessible' THEN 'expanded'
                                      WHEN 'inaccessible' THEN 'friend_not_available'
                                      ELSE account_status END,
                  status_reason, status_checked_at, profile_checked_at, first_seen, last_seen, metadata_json
           FROM users_old_v1""",
        "DROP TABLE users_old_v1",
        "PRAGMA legacy_alter_table = OFF",
    ),
]

REQUIRED_TABLES = {"users", "friendships", "collection_runs", "run_friends", "collection_state"}


class DatabaseError(Exception):
    """The database or a backup cannot be used."""


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime(TIME_FORMAT)


def parse_time(value: str) -> datetime:
    return datetime.strptime(value, TIME_FORMAT).replace(tzinfo=timezone.utc)


class Database:
    def __init__(self, path: Path | str, *, now: Callable[[], str] = utc_now, backups_dir: Path | None = None):
        self.path = Path(path)
        self.now = now
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path, isolation_level=None, timeout=30)
        try:
            self.conn.row_factory = sqlite3.Row
            self.conn.execute("PRAGMA foreign_keys = ON")
            self.conn.execute("PRAGMA secure_delete = ON")  # deleted data leaves no traces
            self.conn.execute("PRAGMA journal_mode = WAL")
            self._migrate(backups_dir)
        except sqlite3.DatabaseError as exc:
            self.conn.close()
            raise DatabaseError(f"Cannot open {self.path}: {exc}") from exc
        except BaseException:
            self.conn.close()
            raise

    def _migrate(self, backups_dir: Path | None) -> None:
        version = self.schema_version()
        latest = len(MIGRATIONS)
        if version > latest:
            raise DatabaseError(
                f"The database uses schema {version}, newer than this collector ({latest}). Update the collector."
            )
        if 0 < version < latest and backups_dir is not None:
            backup_database(self.path, backups_dir, label=f"before-migration-v{version}")
        for number in range(version + 1, latest + 1):
            # Rebuilding a table (v2) cannot drop the old one with foreign keys
            # on, and PRAGMA foreign_keys is a no-op inside a transaction.
            self.conn.execute("PRAGMA foreign_keys = OFF")
            try:
                with self.transaction() as conn:
                    if self.schema_version() >= number:  # another process got there first
                        continue
                    for statement in MIGRATIONS[number - 1]:
                        conn.execute(statement)
                    if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
                        raise DatabaseError(f"Migration to schema {number} would corrupt references; rolled back")
                    conn.execute(f"PRAGMA user_version = {number}")
            finally:
                self.conn.execute("PRAGMA foreign_keys = ON")

    def schema_version(self) -> int:
        return self.conn.execute("PRAGMA user_version").fetchone()[0]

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

    # ----------------------------------------------------------------- users

    def upsert_user(self, user_id: int, metadata: dict | None = None) -> None:
        now = self.now()
        self.conn.execute(
            "INSERT INTO users (user_id, first_seen, last_seen, metadata_json) VALUES (?, ?, ?, ?) "
            "ON CONFLICT (user_id) DO UPDATE SET last_seen = excluded.last_seen, "
            "metadata_json = json_patch(users.metadata_json, excluded.metadata_json)",
            (user_id, now, now, json.dumps(metadata or {})),
        )

    def get_user(self, user_id: int) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)).fetchone()

    def record_profile(self, user_id: int, username: str | None, display_name: str | None) -> None:
        now = self.now()
        self.conn.execute(
            "UPDATE users SET username = COALESCE(?, username), display_name = COALESCE(?, display_name), "
            "account_status = CASE account_status WHEN 'expanded' THEN 'expanded' "
            "WHEN 'permission_denied' THEN 'permission_denied' ELSE 'not_expanded' END, "
            "status_reason = NULL, status_checked_at = ?, profile_checked_at = ? WHERE user_id = ?",
            (username, display_name, now, now, user_id),
        )

    def record_status(self, user_id: int, status: str, reason: str) -> None:
        """Record what Roblox told us about this user's friend list.

        Weaker evidence never replaces stronger: a temporary error does not
        override an expanded, unavailable or permission-denied result, and a
        permission denial does not override either conclusive answer.
        ``friend_not_available`` and ``expanded`` are conclusive and always
        recorded. Permission errors are never read as "not available".
        """
        if status not in EXPANSION_STATUSES:
            raise ValueError(f"Unknown expansion status: {status!r}")
        now = self.now()
        if status == "temporary_error":
            keep = "('expanded', 'friend_not_available', 'permission_denied')"
        elif status == "permission_denied":
            keep = "('expanded', 'friend_not_available')"
        else:
            keep = "()"
        self.conn.execute(
            f"UPDATE users SET account_status = CASE WHEN account_status IN {keep} THEN account_status ELSE ? END, "
            "status_reason = ?, status_checked_at = ?, profile_checked_at = ? WHERE user_id = ?",
            (status, reason[:300], now, now, user_id),
        )

    # ------------------------------------------------------- collection runs

    def get_state(self, owner_id: int) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM collection_state WHERE owner_user_id = ?", (owner_id,)).fetchone()

    def incomplete_states(self) -> list[sqlite3.Row]:
        return self.conn.execute("SELECT * FROM collection_state ORDER BY updated_at").fetchall()

    def get_run(self, run_id: int) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM collection_runs WHERE run_id = ?", (run_id,)).fetchone()

    def latest_run(self, owner_id: int | None = None, status: str | None = None) -> sqlite3.Row | None:
        clauses, values = [], []
        if owner_id is not None:
            clauses.append("owner_user_id = ?")
            values.append(owner_id)
        if status is not None:
            clauses.append("status = ?")
            values.append(status)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        return self.conn.execute(
            f"SELECT * FROM collection_runs {where} ORDER BY run_id DESC LIMIT 1", values
        ).fetchone()

    def start_run(self, owner_id: int) -> int:
        with self.transaction() as conn:
            self.abandon(owner_id, "replaced by a new collection")
            now = self.now()
            run_id = conn.execute(
                "INSERT INTO collection_runs (owner_user_id, started_at, status) VALUES (?, ?, 'running')",
                (owner_id, now),
            ).lastrowid
            conn.execute(
                "INSERT INTO collection_state (owner_user_id, run_id, updated_at, status) "
                "VALUES (?, ?, ?, 'in_progress')",
                (owner_id, run_id, now),
            )
        return run_id

    def resume_run(self, owner_id: int) -> int:
        with self.transaction() as conn:
            state = self.get_state(owner_id)
            conn.execute(
                "UPDATE collection_runs SET status = 'running', finished_at = NULL, error_message = NULL "
                "WHERE run_id = ?",
                (state["run_id"],),
            )
            conn.execute("UPDATE collection_state SET status = 'in_progress' WHERE owner_user_id = ?", (owner_id,))
        return state["run_id"]

    def save_page(
        self, owner_id: int, friends: Iterable[tuple[int, bool]], *, hidden: int, next_cursor: str | None
    ) -> int:
        """Store one page and the position after it atomically; returns the page number."""
        with self.transaction() as conn:
            state = self.get_state(owner_id)
            run_id, traversal = state["run_id"], state["traversal"]
            page = state["last_successful_page"] + 1
            now = self.now()
            for friend_id, verified in friends:
                self.upsert_user(friend_id, {"has_verified_badge": verified})
                conn.execute(
                    "INSERT INTO run_friends (run_id, friend_user_id, traversal, page_number, seen_at) "
                    "VALUES (?, ?, ?, ?, ?) ON CONFLICT (run_id, friend_user_id) DO UPDATE SET "
                    "traversal = excluded.traversal, page_number = excluded.page_number, seen_at = excluded.seen_at",
                    (run_id, friend_id, traversal, page, now),
                )
            conn.execute(
                "UPDATE collection_state SET cursor = ?, last_successful_page = ?, list_complete = ?, "
                "updated_at = ?, status = 'in_progress' WHERE owner_user_id = ?",
                (next_cursor, page, int(next_cursor is None), now, owner_id),
            )
            conn.execute(
                "UPDATE collection_runs SET pages_collected = ?, hidden_entries = hidden_entries + ?, "
                "users_collected = (SELECT COUNT(*) FROM run_friends WHERE run_id = ? AND traversal = ?) "
                "WHERE run_id = ?",
                (page, hidden, run_id, traversal, run_id),
            )
        return page

    def restart_traversal(self, owner_id: int) -> None:
        """Read the list again from page 1. Earlier pages stay in ``run_friends``."""
        with self.transaction() as conn:
            state = self.get_state(owner_id)
            conn.execute(
                "UPDATE collection_state SET traversal = traversal + 1, cursor = NULL, last_successful_page = 0, "
                "list_complete = 0, updated_at = ? WHERE owner_user_id = ?",
                (self.now(), owner_id),
            )
            conn.execute(
                "UPDATE collection_runs SET pages_collected = 0, hidden_entries = 0, users_collected = 0 "
                "WHERE run_id = ?",
                (state["run_id"],),
            )

    def stop_run(self, run_id: int, status: str, message: str, *, keep_state: bool = True) -> None:
        with self.transaction() as conn:
            conn.execute(
                "UPDATE collection_runs SET status = ?, finished_at = ?, error_message = ? WHERE run_id = ?",
                (status, self.now(), message[:500], run_id),
            )
            if keep_state:
                state_status = "interrupted" if status == "interrupted" else "failed"
                conn.execute("UPDATE collection_state SET status = ? WHERE run_id = ?", (state_status, run_id))
            else:
                conn.execute("DELETE FROM collection_state WHERE run_id = ?", (run_id,))

    def abandon(self, owner_id: int, reason: str) -> bool:
        """Drop the resume position of an incomplete run. Collected rows are kept."""
        state = self.get_state(owner_id)
        if state is None:
            return False
        self.stop_run(state["run_id"], "abandoned", reason, keep_state=False)
        return True

    def listed_friend_count(self, run_id: int) -> int:
        """Friends seen by the run's current traversal."""
        return self.conn.execute(
            "SELECT COUNT(*) FROM run_friends r JOIN collection_state s "
            "ON s.run_id = r.run_id AND s.traversal = r.traversal WHERE r.run_id = ?",
            (run_id,),
        ).fetchone()[0]

    def current_friend_count(self, owner_id: int) -> int:
        return self.conn.execute(
            "SELECT COUNT(*) FROM friendships WHERE user_id = ? AND is_current = 1", (owner_id,)
        ).fetchone()[0]

    def profiles_needed(self, run_id: int, stale_before: str) -> list[int]:
        """Listed friends without a fresh name or status (each at most once per run)."""
        rows = self.conn.execute(
            "SELECT u.user_id FROM run_friends r "
            "JOIN collection_state s ON s.run_id = r.run_id AND s.traversal = r.traversal "
            "JOIN collection_runs c ON c.run_id = r.run_id "
            "JOIN users u ON u.user_id = r.friend_user_id "
            "WHERE r.run_id = ? AND (u.profile_checked_at IS NULL OR (u.profile_checked_at < c.started_at AND "
            "  (u.account_status IN ('friend_not_available', 'permission_denied', 'temporary_error') "
            "OR u.profile_checked_at < ?))) "
            "ORDER BY r.page_number, u.user_id",
            (run_id, stale_before),
        )
        return [row["user_id"] for row in rows]

    def complete_run(self, run_id: int) -> tuple[int, int]:
        """Apply a fully read friend list. Returns (new friendships, no longer listed)."""
        with self.transaction() as conn:
            run = self.get_run(run_id)
            owner_id = run["owner_user_id"]
            state = self.get_state(owner_id)
            if state is None or state["run_id"] != run_id or not state["list_complete"]:
                raise DatabaseError(f"Run {run_id} has not read the whole friend list")
            now = self.now()
            listed = "SELECT friend_user_id FROM run_friends WHERE run_id = ? AND traversal = ?"
            key = (run_id, state["traversal"])

            added = conn.execute(
                f"SELECT COUNT(*) FROM ({listed}) WHERE friend_user_id NOT IN "
                "(SELECT friend_user_id FROM friendships WHERE user_id = ? AND is_current = 1)",
                (*key, owner_id),
            ).fetchone()[0]
            conn.execute(
                "INSERT INTO friendships (user_id, friend_user_id, source, collected_at, is_current, first_seen) "
                "SELECT ?, friend_user_id, ?, ?, 1, ? FROM run_friends WHERE run_id = ? AND traversal = ? "
                "ON CONFLICT (user_id, friend_user_id) DO UPDATE SET is_current = 1, ended_at = NULL, "
                "source = excluded.source, collected_at = excluded.collected_at",
                (owner_id, FRIEND_SOURCE, now, now, *key),
            )
            removed = conn.execute(
                "UPDATE friendships SET is_current = 0, ended_at = ? "
                f"WHERE user_id = ? AND is_current = 1 AND friend_user_id NOT IN ({listed})",
                (now, owner_id, *key),
            ).rowcount

            conn.execute(
                "UPDATE users SET account_status = 'expanded', status_reason = NULL, status_checked_at = ?, "
                "last_seen = ? WHERE user_id = ?",
                (now, now, owner_id),
            )
            conn.execute(
                "UPDATE collection_runs SET status = 'completed', finished_at = ?, friends_added = ?, "
                "friends_removed = ?, error_message = NULL WHERE run_id = ?",
                (now, added, removed, run_id),
            )
            conn.execute("DELETE FROM collection_state WHERE owner_user_id = ?", (owner_id,))
        return added, removed

    # --------------------------------------------------------------- queries

    def current_friend_ids(self, owner_id: int) -> list[int]:
        rows = self.conn.execute(
            "SELECT friend_user_id FROM friendships WHERE user_id = ? AND is_current = 1 ORDER BY friend_user_id",
            (owner_id,),
        )
        return [row[0] for row in rows]

    def current_edges_among(self, user_ids: set[int]) -> list[tuple[int, int]]:
        rows = self.conn.execute("SELECT user_id, friend_user_id FROM friendships WHERE is_current = 1")
        return [(a, b) for a, b in rows if a in user_ids and b in user_ids]

    def current_friendships_among(self, user_ids: set[int]) -> list[sqlite3.Row]:
        """Current friendships among ``user_ids``, with source and collection time."""
        rows = self.conn.execute(
            "SELECT user_id, friend_user_id, source, collected_at FROM friendships WHERE is_current = 1 "
            "ORDER BY user_id, friend_user_id"
        ).fetchall()
        return [row for row in rows if row["user_id"] in user_ids and row["friend_user_id"] in user_ids]

    def users_by_ids(self, user_ids: Iterable[int]) -> dict[int, sqlite3.Row]:
        return {user_id: self.get_user(user_id) for user_id in user_ids}

    def counts(self, owner_id: int | None = None) -> dict:
        """Totals for ``--status`` and export metadata (friendships of one owner if given)."""
        where, values = ("WHERE user_id = ?", (owner_id,)) if owner_id is not None else ("", ())
        total, current = self.conn.execute(
            f"SELECT COUNT(*), COALESCE(SUM(is_current), 0) FROM friendships {where}", values
        ).fetchone()
        accounts = dict(
            self.conn.execute("SELECT account_status, COUNT(*) FROM users GROUP BY account_status").fetchall()
        )
        return {
            "users": self.conn.execute("SELECT COUNT(*) FROM users").fetchone()[0],
            "friendships": total,
            "current": current,
            "historical": total - current,
            "accounts": accounts,
        }


# ------------------------------------------------------------------- backups


def _read_only(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)


def verify_database(path: Path) -> int:
    """Check integrity, foreign keys and tables. Returns the schema version."""
    if not path.is_file():
        raise DatabaseError(f"No such file: {path}")
    try:
        with closing(_read_only(path)) as conn:
            if conn.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise DatabaseError(f"Integrity check failed: {path}")
            if conn.execute("PRAGMA foreign_key_check").fetchone() is not None:
                raise DatabaseError(f"Foreign key check failed: {path}")
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    except sqlite3.DatabaseError as exc:
        raise DatabaseError(f"Not a usable database: {path} ({exc})") from exc
    if not 1 <= version <= len(MIGRATIONS) or not REQUIRED_TABLES <= tables:
        raise DatabaseError(f"Not a social graph database from this collector version or older: {path}")
    return version


def _new_backup_path(backups_dir: Path, label: str) -> Path:
    backups_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    name = BACKUP_PREFIX + stamp + (f"_{label}" if label else "")
    path, number = backups_dir / f"{name}.db", 1
    while path.exists():
        number += 1
        path = backups_dir / f"{name}_{number}.db"
    return path


def backup_database(source: Path, backups_dir: Path, *, label: str = "") -> Path:
    """Copy with SQLite's backup API (safe while in use) and verify the copy."""
    if not source.is_file():
        raise DatabaseError("There is no database to back up yet")
    target = _new_backup_path(backups_dir, label)
    try:
        with closing(sqlite3.connect(source)) as src, closing(sqlite3.connect(target)) as dst:
            src.backup(dst)
            dst.execute("PRAGMA journal_mode = DELETE")  # one self-contained file
        with closing(_read_only(target)) as conn:
            if conn.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise DatabaseError(f"The backup failed its integrity check: {target}")
    except sqlite3.DatabaseError as exc:
        target.unlink(missing_ok=True)
        raise DatabaseError(f"Backup failed: {exc}") from exc
    return target


def restore_database(backup: Path, database: Path, backups_dir: Path) -> Path | None:
    """Replace ``database`` with a verified backup, keeping the current one first.

    Returns where the previous database went (None if there was none).
    """
    backup = Path(backup)
    verify_database(backup)
    if database.exists() and backup.resolve() == database.resolve():
        raise DatabaseError("That file is the active database, not a backup")

    previous = None
    if database.exists():
        try:
            previous = backup_database(database, backups_dir, label="before-restore")
        except DatabaseError:  # the active database is damaged: move it aside unchanged
            previous = _new_backup_path(backups_dir, "damaged")
            os.replace(database, previous)
            for suffix in ("-wal", "-shm"):
                Path(f"{database}{suffix}").unlink(missing_ok=True)

    database.parent.mkdir(parents=True, exist_ok=True)
    try:
        with closing(_read_only(backup)) as src, closing(sqlite3.connect(database)) as dst:
            src.backup(dst)
    except sqlite3.DatabaseError as exc:
        raise DatabaseError(f"Restore failed: {exc}. Your previous data is in {previous}") from exc
    Database(database, backups_dir=backups_dir).close()  # upgrade an older backup
    verify_database(database)
    return previous
