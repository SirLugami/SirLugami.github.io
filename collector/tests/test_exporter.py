"""The export format, and the contract with the website's importer."""

import json
import os
from pathlib import Path

import pytest

from database import Database
from exporter import ExportError, build_export, validate_document, write_json

# A committed fixture with invented accounts. The website's tests import it, so
# both sides fail if the format drifts.
FIXTURE = Path(__file__).resolve().parents[2] / "website/src/test/collectorExport.fixture.json"
OWNER = 5001


def fixture_database(path) -> Database:
    """Two runs: one friendship ended, one account unavailable, one lookup failed."""
    ticks = iter(f"2026-12-23T10:{minute:02d}:{second:02d}.000000Z" for minute in range(60) for second in range(60))
    db = Database(path, now=lambda: next(ticks))
    db.upsert_user(OWNER)
    db.record_profile(OWNER, "FakeOwner", "Fake Owner")
    for friends in ([5002, 5003, 5004, 5005, 5006], [5002, 5003, 5004, 5005]):
        db.start_run(OWNER)
        db.save_page(OWNER, [(friend, False) for friend in friends], hidden=1, next_cursor=None)
        db.complete_run(db.get_state(OWNER)["run_id"])
    db.record_profile(5002, "FakeFriendA", "Friend A")
    db.record_status(5003, "friend_not_available", "Get User: not found (404)")
    db.record_profile(5004, "FakeFriendC", "FakeFriendC")
    db.record_status(5005, "temporary_error", "HTTP 503")
    return db


@pytest.fixture
def exported(tmp_path):
    with fixture_database(tmp_path / "graph.db") as db:
        yield build_export(db, OWNER, generated_at="2026-12-23T11:00:00.000000Z")


def by_id(document):
    return {node["id"]: node for node in document["nodes"]}


def test_metadata_describes_real_data_and_its_limits(exported):
    meta = exported["metadata"]
    assert (meta["source"], meta["real_data"], meta["coverage"]) == ("collector", True, "owner_friends_only")
    assert (meta["seed_id"], meta["owner"]) == ("5001", {"id": "5001", "username": "FakeOwner"})
    assert (meta["total_users"], meta["total_connections"], meta["crawl_depth"]) == (5, 4, 1)
    assert meta["collection"]["run_id"] == 2
    assert meta["collection"]["status"] == "completed"
    assert meta["counts"] == {
        "current_friendships": 4,
        "historical_friendships": 1,
        "accounts": {"expanded": 1, "not_expanded": 2, "friend_not_available": 1, "temporary_error": 1},
    }
    assert any("friends/find" in source for source in meta["data_sources"])


def test_nodes_and_edges(exported):
    nodes = by_id(exported)
    assert exported["nodes"][0]["id"] == "5001"
    assert "5006" not in nodes  # historical friendships are not current edges
    assert [(e["source"], e["target"]) for e in exported["edges"]] == [
        ("5001", str(f)) for f in (5002, 5003, 5004, 5005)
    ]
    assert all(e["sources"] and e["collectedAt"] for e in exported["edges"])  # relationship provenance
    owner = nodes["5001"]
    assert (owner["depth"], owner["status"], owner["directCount"], owner["friendCount"]) == (0, "expanded", 4, 5)
    assert owner["lastCheckedAt"] and owner["sources"]
    friend = nodes["5002"]
    assert (friend["depth"], friend["status"], friend["mutualFriendCount"]) == (1, "not_expanded", None)
    assert friend["profileUrl"] == "https://www.roblox.com/users/5002/profile"
    gone = nodes["5003"]
    assert gone["status"] == "friend_not_available"
    assert "profileUrl" not in gone
    assert (nodes["5005"]["username"], nodes["5005"]["status"]) == (None, "temporary_error")


def test_matches_the_website_fixture(exported):
    assert exported == json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_needs_a_successful_run(tmp_path):
    with Database(tmp_path / "graph.db") as db:
        db.upsert_user(1)
        db.start_run(1)
        with pytest.raises(ExportError, match="No successful collection"):
            build_export(db, 1)


def test_an_incomplete_run_does_not_change_the_export(tmp_path):
    with fixture_database(tmp_path / "graph.db") as db:
        before = build_export(db, OWNER, generated_at="x")
        db.start_run(OWNER)
        db.save_page(OWNER, [(7777, False)], hidden=0, next_cursor="more")
        after = build_export(db, OWNER, generated_at="x")
    assert after == before


@pytest.mark.parametrize(
    "change, message",
    [
        (lambda d: d["nodes"].append(dict(d["nodes"][0])), "Duplicate user"),
        (lambda d: d["edges"].append({"source": "5001", "target": "404"}), "Invalid connection"),
        (lambda d: d["edges"].append({"source": "5002", "target": "5001"}), "Duplicate connection"),
        (lambda d: d["metadata"].update(total_users=1), "totals"),
    ],
)
def test_validation_rejects_broken_graphs(exported, change, message):
    change(exported)
    with pytest.raises(ExportError, match=message):
        validate_document(exported)


def test_write_is_atomic_and_private(tmp_path, exported):
    path = tmp_path / "exports" / "social_graph.json"
    write_json(exported, path)
    write_json(exported, path)
    assert json.loads(path.read_text(encoding="utf-8")) == exported
    assert list(path.parent.iterdir()) == [path]
    if os.name == "posix":
        assert path.stat().st_mode & 0o777 == 0o600
