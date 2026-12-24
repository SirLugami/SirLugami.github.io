import sqlite3
from contextlib import closing

import pytest

import database
from database import (
    Database,
    DatabaseError,
    backup_database,
    restore_database,
    verify_database,
)


def read_list(db, owner, friends, *, per_page=2):
    """Save a friend list page by page, as the collector does."""
    for start in range(0, max(len(friends), 1), per_page):
        chunk = friends[start : start + per_page]
        more = start + per_page < len(friends)
        db.save_page(owner, [(f, False) for f in chunk], hidden=0, next_cursor=f"c{start}" if more else None)


def collect_run(db, owner, friends):
    db.upsert_user(owner)
    run_id = db.start_run(owner)
    read_list(db, owner, friends)
    return run_id, db.complete_run(run_id)


def rows(db, sql):
    return [tuple(row) for row in db.conn.execute(sql)]


def test_initialisation_creates_the_schema(db):
    tables = {row[0] for row in db.conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert database.REQUIRED_TABLES <= tables
    assert db.schema_version() == len(database.MIGRATIONS) == 2
    assert db.conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    assert db.conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_reopening_keeps_the_data(paths):
    with Database(paths.database) as db:
        collect_run(db, 1, [2, 3])
    with Database(paths.database) as db:
        assert db.current_friend_ids(1) == [2, 3]


def test_new_migrations_upgrade_and_back_up_first(paths, monkeypatch):
    with Database(paths.database) as db:
        collect_run(db, 1, [2])
    monkeypatch.setattr(database, "MIGRATIONS", [*database.MIGRATIONS, ("ALTER TABLE users ADD COLUMN note TEXT",)])
    with Database(paths.database, backups_dir=paths.backups_dir) as db:
        assert db.schema_version() == 3
        assert db.conn.execute("SELECT note FROM users WHERE user_id = 2").fetchone()[0] is None
    [backup] = paths.backups_dir.glob("*before-migration-v2*.db")
    with closing(sqlite3.connect(backup)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 2


def test_a_failing_migration_changes_nothing(paths, monkeypatch):
    with Database(paths.database) as db:
        collect_run(db, 1, [2])
    broken = ("ALTER TABLE users ADD COLUMN note TEXT", "CREATE TABLE users (x)")
    monkeypatch.setattr(database, "MIGRATIONS", [*database.MIGRATIONS, broken])
    with pytest.raises(DatabaseError):
        Database(paths.database, backups_dir=paths.backups_dir)
    with closing(sqlite3.connect(paths.database)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 2
        assert "note" not in [row[1] for row in conn.execute("PRAGMA table_info(users)")]


def test_newer_or_foreign_files_are_refused(paths):
    with closing(sqlite3.connect(paths.database)) as conn:
        conn.execute("PRAGMA user_version = 99")
    with pytest.raises(DatabaseError, match="newer"):
        Database(paths.database)
    paths.database.write_bytes(b"this is not a database" * 100)
    with pytest.raises(DatabaseError, match="Cannot open"):
        Database(paths.database)


def test_users_are_updated_not_duplicated(paths):
    times = iter(["2026-12-01T00:00:00.000000Z", "2026-12-02T00:00:00.000000Z"])
    with Database(paths.database, now=lambda: next(times)) as db:
        db.upsert_user(5, {"has_verified_badge": True})
        db.upsert_user(5)
        assert rows(db, "SELECT first_seen, last_seen, metadata_json FROM users") == [
            ("2026-12-01T00:00:00.000000Z", "2026-12-02T00:00:00.000000Z", '{"has_verified_badge":true}')
        ]


def test_constraints_reject_bad_rows(db):
    db.upsert_user(1)
    insert = "INSERT INTO friendships (user_id, friend_user_id, source, collected_at, first_seen) VALUES "
    with pytest.raises(sqlite3.IntegrityError):  # unknown friend
        db.conn.execute(insert + "(1, 2, 't', 'now', 'now')")
    with pytest.raises(sqlite3.IntegrityError):  # self-friendship
        db.conn.execute(insert + "(1, 1, 't', 'now', 'now')")
    with pytest.raises(sqlite3.IntegrityError):
        db.upsert_user(0)


def test_duplicates_across_pages_are_stored_once(db):
    db.upsert_user(1)
    run_id = db.start_run(1)
    db.save_page(1, [(2, False), (3, False)], hidden=0, next_cursor="a")
    db.save_page(1, [(3, False), (4, False)], hidden=1, next_cursor=None)
    assert db.listed_friend_count(run_id) == 3
    assert db.complete_run(run_id) == (3, 0)
    run = db.get_run(run_id)
    assert (run["status"], run["pages_collected"], run["users_collected"], run["hidden_entries"]) == (
        "completed",
        2,
        3,
        1,
    )
    assert db.get_state(1) is None


def test_history_is_kept_when_friendships_end_and_return(db):
    collect_run(db, 1, [2, 3])
    _, changes = collect_run(db, 1, [3, 4])
    assert changes == (1, 1)
    assert db.current_friend_ids(1) == [3, 4]
    ended = rows(db, "SELECT friend_user_id, is_current, ended_at IS NOT NULL FROM friendships WHERE friend_user_id = 2")
    assert ended == [(2, 0, 1)]
    assert db.counts(1) | {"accounts": None} == {
        "users": 4,
        "friendships": 3,
        "current": 2,
        "historical": 1,
        "accounts": None,
    }

    _, changes = collect_run(db, 1, [2, 3, 4])
    assert changes == (1, 0)
    assert rows(db, "SELECT is_current, ended_at FROM friendships WHERE friend_user_id = 2") == [(1, None)]
    # Every run keeps what it saw.
    assert rows(db, "SELECT run_id, COUNT(*) FROM run_friends GROUP BY run_id") == [(1, 2), (2, 2), (3, 3)]


def test_an_incomplete_run_cannot_be_applied(db):
    collect_run(db, 1, [2, 3])
    run_id = db.start_run(1)
    db.save_page(1, [(9, False)], hidden=0, next_cursor="more")
    with pytest.raises(DatabaseError):
        db.complete_run(run_id)
    db.stop_run(run_id, "failed", "boom")
    assert db.current_friend_ids(1) == [2, 3]
    assert db.get_state(1)["status"] == "failed"


def test_restarting_a_traversal_drops_entries_only_seen_before(db):
    db.upsert_user(1)
    run_id = db.start_run(1)
    db.save_page(1, [(2, False), (3, False)], hidden=0, next_cursor="old")
    db.restart_traversal(1)
    state = db.get_state(1)
    assert (state["traversal"], state["cursor"], state["last_successful_page"]) == (2, None, 0)
    db.save_page(1, [(3, False), (4, False)], hidden=0, next_cursor=None)
    db.complete_run(run_id)
    assert db.current_friend_ids(1) == [3, 4]
    assert db.get_user(2) is not None  # collected records stay


def test_abandoning_keeps_records(db):
    db.upsert_user(1)
    run_id = db.start_run(1)
    db.save_page(1, [(2, False)], hidden=0, next_cursor="x")
    assert db.abandon(1, "reset by the user")
    assert db.get_state(1) is None
    assert db.get_run(run_id)["status"] == "abandoned"
    assert rows(db, "SELECT friend_user_id FROM run_friends") == [(2,)]
    assert not db.abandon(1, "again")


def test_status_rules(db):
    db.upsert_user(2)
    db.record_status(2, "friend_not_available", "gone")
    db.record_status(2, "temporary_error", "timeout")
    assert db.get_user(2)["account_status"] == "friend_not_available"  # no new information
    db.record_profile(2, "name", "Name")
    assert db.get_user(2)["account_status"] == "not_expanded"
    db.record_status(2, "temporary_error", "timeout")
    assert db.get_user(2)["account_status"] == "temporary_error"
    assert db.get_user(2)["username"] == "name"  # earlier data kept


def test_status_precedence_never_downgrades_evidence(db):
    db.upsert_user(3)
    db.record_status(3, "permission_denied", "403")
    db.record_status(3, "temporary_error", "timeout")  # weaker: kept
    assert db.get_user(3)["account_status"] == "permission_denied"
    db.record_profile(3, "three", "Three")  # a name does not erase a refusal
    assert db.get_user(3)["account_status"] == "permission_denied"
    db.record_status(3, "expanded", "read in full")
    db.record_status(3, "permission_denied", "403")
    db.record_status(3, "temporary_error", "timeout")
    assert db.get_user(3)["account_status"] == "expanded"
    with pytest.raises(ValueError, match="Unknown expansion status"):
        db.record_status(3, "accessible", "old name from schema v1")


def test_v1_databases_migrate_statuses_and_keep_friendships(paths):
    """A database written by the previous collector keeps its data."""
    with closing(sqlite3.connect(paths.database)) as conn:
        for statement in database.MIGRATIONS[0]:
            conn.execute(statement)
        conn.execute("PRAGMA user_version = 1")
        conn.execute(
            "INSERT INTO users VALUES (1, 'Owner', 'Owner', 'accessible', NULL, 't', 't', 't0', 't0', '{}')"
        )
        conn.execute("INSERT INTO users VALUES (2, NULL, NULL, 'inaccessible', 'gone', 't', 't', 't0', 't0', '{}')")
        conn.execute("INSERT INTO friendships VALUES (1, 2, 'friends/find', 't', 1, 't', NULL)")
        conn.commit()
    with Database(paths.database, backups_dir=paths.backups_dir) as db:
        assert db.schema_version() == 2
        assert db.get_user(1)["account_status"] == "expanded"
        assert db.get_user(2)["account_status"] == "friend_not_available"
        assert db.current_friend_ids(1) == [2]  # references survived the rebuild
    [backup] = paths.backups_dir.glob("*before-migration-v1*.db")
    with closing(sqlite3.connect(backup)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 1


def test_profiles_are_requested_once_per_run(db):
    db.upsert_user(1)
    run_id = db.start_run(1)
    db.save_page(1, [(2, False), (3, False), (4, False)], hidden=0, next_cursor=None)
    assert db.profiles_needed(run_id, "1970-01-01T00:00:00.000000Z") == [2, 3, 4]
    db.record_profile(2, "two", "Two")
    db.record_status(3, "temporary_error", "x")
    assert db.profiles_needed(run_id, "1970-01-01T00:00:00.000000Z") == [4]


def test_backup_is_verified_and_never_overwrites(paths):
    with Database(paths.database) as db:
        collect_run(db, 1, [2])
        first = backup_database(paths.database, paths.backups_dir)  # while open
    second = backup_database(paths.database, paths.backups_dir)
    assert first != second
    assert verify_database(first) == verify_database(second) == 2
    assert not list(paths.backups_dir.glob("*-wal"))


def test_restore_replaces_data_and_keeps_the_previous_one(paths):
    with Database(paths.database) as db:
        collect_run(db, 1, [2])
    old = backup_database(paths.database, paths.backups_dir)
    with Database(paths.database) as db:
        collect_run(db, 1, [2, 3])
    previous = restore_database(old, paths.database, paths.backups_dir)
    with Database(paths.database) as db:
        assert db.current_friend_ids(1) == [2]
    assert "before-restore" in previous.name
    with closing(sqlite3.connect(previous)) as conn:
        assert conn.execute("SELECT COUNT(*) FROM friendships WHERE is_current = 1").fetchone()[0] == 2


def test_restore_refuses_bad_files_and_saves_a_damaged_database(paths, tmp_path):
    with Database(paths.database) as db:
        collect_run(db, 1, [2])
    good = backup_database(paths.database, paths.backups_dir)
    junk = tmp_path / "junk.db"
    junk.write_bytes(b"junk" * 500)
    empty = tmp_path / "empty.db"
    with closing(sqlite3.connect(empty)) as conn:
        conn.execute("CREATE TABLE t (x)")
    for bad in (junk, empty, tmp_path / "missing.db", paths.database):
        with pytest.raises(DatabaseError):
            restore_database(bad, paths.database, paths.backups_dir)

    paths.database.write_bytes(b"damaged" * 500)
    previous = restore_database(good, paths.database, paths.backups_dir)
    assert previous.read_bytes().startswith(b"damaged")
    with Database(paths.database) as db:
        assert db.current_friend_ids(1) == [2]
