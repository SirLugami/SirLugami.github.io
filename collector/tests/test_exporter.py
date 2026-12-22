import json
import random

import pytest

from conftest import add_members
from crawler import Crawler
from demo_data import demo_graph
from exporter import ExportError, build_graph, check_destination, write_json
from roblox_api import RobloxClient


@pytest.fixture
def crawled(small_world, db, config, fake_time):
    add_members(db, small_world, 1, 2, 3, 4)
    Crawler(db, RobloxClient(config, sleep=fake_time.sleep, clock=fake_time.clock)).start(1, 3, 7)
    return db


def assert_consistent(document):
    ids = [n["id"] for n in document["nodes"]]
    assert len(ids) == len(set(ids))
    pairs = [frozenset((e["source"], e["target"])) for e in document["edges"]]
    assert len(pairs) == len(set(pairs))
    assert all(e["source"] in ids and e["target"] in ids for e in document["edges"])
    assert document["metadata"]["total_users"] == len(ids)
    assert document["metadata"]["total_connections"] == len(pairs)


def test_identified_export_matches_documented_schema(crawled):
    document = build_graph(crawled)
    assert_consistent(document)
    assert document["metadata"]["crawl_depth"] == 3
    assert document["metadata"]["source"] == "collector"
    alice = next(n for n in document["nodes"] if n["id"] == "1")
    assert alice == {
        "id": "1",
        "username": "alice",
        "displayName": "Alice",
        "profileUrl": "https://www.roblox.com/users/1/profile",
        "depth": 0,
        "friendCount": 2,  # includes the non-member "stranger", who is never stored
    }
    assert {e["source"] + "-" + e["target"] for e in document["edges"]} == {"1-2", "2-3", "3-4"}


def test_public_export_has_no_identifiers(crawled):
    document = build_graph(crawled, public=True, rng=random.Random(1))
    assert_consistent(document)
    assert document["metadata"]["source"] == "anonymized"
    assert "seed_id" not in document["metadata"]
    text = json.dumps(document["nodes"]) + json.dumps(document["edges"])
    for secret in ("alice", "bob", "carol", "dave", "roblox.com", "friendCount", "profileUrl"):
        assert secret.lower() not in text.lower()
    assert {n["id"] for n in document["nodes"]} == {"m1", "m2", "m3", "m4"}
    seed = next(n for n in document["nodes"] if n["id"] == "m1")
    assert seed["depth"] == 0


def test_export_needs_a_crawl(db):
    with pytest.raises(ExportError):
        build_graph(db)


def test_identified_export_cannot_land_in_tracked_folders(tmp_path):
    root = tmp_path / "repo"
    exports = root / "exports"
    for bad in ("website/public/data/graph.json", "graph.json", "database/x.json", "exports/../website/public/g.json"):
        with pytest.raises(ExportError, match="Refusing"):
            check_destination(root / bad, public=False, project_root=root, exports=exports)
    check_destination(exports / "graph.json", public=False, project_root=root, exports=exports)
    check_destination(tmp_path / "elsewhere.json", public=False, project_root=root, exports=exports)
    check_destination(root / "website/public/data/graph.json", public=True, project_root=root, exports=exports)


def test_write_json_is_atomic_and_readable(tmp_path):
    path = tmp_path / "nested" / "graph.json"
    write_json({"a": "ü"}, path)
    assert json.loads(path.read_text(encoding="utf-8")) == {"a": "ü"}
    assert [p.name for p in path.parent.iterdir()] == ["graph.json"]


def test_demo_graph_is_synthetic_and_deterministic():
    document = demo_graph()
    assert_consistent(document)
    assert document == demo_graph()
    assert document["metadata"]["source"] == "demo"
    assert all(n["id"].startswith("demo-") and "profileUrl" not in n for n in document["nodes"])
    assert len(document["nodes"]) > 100
    assert max(n["depth"] for n in document["nodes"]) == 3
