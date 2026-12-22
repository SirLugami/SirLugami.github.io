"""End-to-end runs of ``main.py`` against the mock server."""

import json
import os
import subprocess
import sys
from pathlib import Path

from config import load_config
from mock_roblox import API_KEY

COLLECTOR = Path(__file__).resolve().parents[1]


def run_cli(mock, tmp_path, *args, key=API_KEY):
    env = {
        **os.environ,
        "ROBLOX_API_KEY": key,
        "RSG_USERS_URL": mock.url,
        "RSG_FRIENDS_URL": mock.url,
        "RSG_CLOUD_URL": mock.url,
        "RSG_FRIENDS_INTERVAL": "0",
        "RSG_USERS_INTERVAL": "0",
        "RSG_CLOUD_INTERVAL": "0",
        "RSG_BACKOFF_BASE": "0.01",
        "RSG_DATABASE": str(tmp_path / "graph.db"),
    }
    result = subprocess.run(
        [sys.executable, str(COLLECTOR / "main.py"), *args],
        env=env, capture_output=True, text=True, timeout=60, cwd=tmp_path,
    )
    assert API_KEY not in result.stdout + result.stderr, "API key leaked into output"
    return result


def test_full_workflow(small_world, tmp_path):
    members = tmp_path / "members.txt"
    members.write_text("bob  # friends who said yes\n3  # carol\n", encoding="utf-8-sig")  # BOM, as Notepad writes

    added = run_cli(small_world, tmp_path, "-v", "consent", "add", "Alice", "--file", str(members), "--note", "asked")
    assert added.returncode == 0, added.stderr
    assert "Added alice (1)" in added.stdout and "Added carol (3)" in added.stdout

    crawl = run_cli(small_world, tmp_path, "-v", "crawl", "--seed", "alice", "--depth", "2")
    assert crawl.returncode == 0, crawl.stderr
    assert "completed" in crawl.stdout

    listing = run_cli(small_world, tmp_path, "consent", "list")
    assert "3 member(s)" in listing.stdout
    status = run_cli(small_world, tmp_path, "status")
    assert "Members: 3   Connections: 2" in status.stdout

    out = tmp_path / "graph.json"
    exported = run_cli(small_world, tmp_path, "export", "--output", str(out))
    assert exported.returncode == 0, exported.stderr
    document = json.loads(out.read_text(encoding="utf-8"))
    assert [n["username"] for n in document["nodes"]] == ["alice", "bob", "carol"]

    public = tmp_path / "public.json"
    assert run_cli(small_world, tmp_path, "export", "--public", "--output", str(public)).returncode == 0
    assert "alice" not in public.read_text(encoding="utf-8")

    refused = run_cli(small_world, tmp_path, "export", "--output", str(COLLECTOR.parent / "website/public/x.json"))
    assert refused.returncode == 2 and "Refusing" in refused.stderr
    assert not (COLLECTOR.parent / "website/public/x.json").exists()

    removed = run_cli(small_world, tmp_path, "consent", "remove", "carol")
    assert removed.returncode == 0
    run_cli(small_world, tmp_path, "export", "--output", str(out))
    assert "carol" not in out.read_text(encoding="utf-8")


def test_env_file_with_bom(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("ROBLOX_API_KEY=abc\n# comment\nRSG_FRIENDS_INTERVAL = '1.5'\n", encoding="utf-8-sig")
    config = load_config(env={}, env_file=env_file)
    assert config.api_key == "abc" and config.friends_interval == 1.5
    assert "abc" not in repr(config)
    assert load_config(env={"ROBLOX_API_KEY": "from-env"}, env_file=env_file).api_key == "from-env"


def test_helpful_errors(small_world, tmp_path):
    no_members = run_cli(small_world, tmp_path, "crawl", "--seed", "alice")
    assert no_members.returncode == 2 and "consent add" in no_members.stderr

    run_cli(small_world, tmp_path, "consent", "add", "alice")
    bad_key = run_cli(small_world, tmp_path, "crawl", "--seed", "alice", key="nope")
    assert bad_key.returncode == 3 and "401" in bad_key.stderr

    no_key = run_cli(small_world, tmp_path, "crawl", "--seed", "alice", key="")
    assert no_key.returncode == 3 and "ROBLOX_API_KEY" in no_key.stderr

    unknown = run_cli(small_world, tmp_path, "consent", "add", "nobody_here")
    assert unknown.returncode == 1 and "Not found" in unknown.stderr
