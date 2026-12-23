"""The command line, run in-process against the mock."""

import getpass
import json
import shutil
import subprocess
from pathlib import Path

import pytest

import collector
from config import Paths
from conftest import FRIENDS, OWNER
from database import Database
from mock_roblox import API_KEY, Failure

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def cli(mock, tmp_path, monkeypatch):
    paths = Paths(tmp_path / "data")
    env = {
        "RSG_DATA_DIR": str(paths.data_dir),
        "RSG_FRIENDS_URL": mock.url,
        "RSG_APIS_URL": mock.url,
        "RSG_FRIENDS_INTERVAL": "0",
        "RSG_USERS_INTERVAL": "0",
        "RSG_BACKOFF_BASE": "0",
        "ROBLOX_API_KEY": API_KEY,
    }
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    monkeypatch.delenv("ROBLOX_OWNER_ID", raising=False)
    return paths


def everything_written(paths) -> bytes:
    return b"".join(path.read_bytes() for path in paths.data_dir.rglob("*") if path.is_file())


def answer(monkeypatch, text):
    monkeypatch.setattr("builtins.input", lambda prompt="": text)


def stored_friends(paths):
    with Database(paths.database) as db:
        return db.current_friend_ids(OWNER)


def test_collects_reports_progress_and_exports(cli, capsys):
    assert collector.main([]) == 0
    out = capsys.readouterr().out
    for line in ("Page 1 saved: 7 users", "Collection completed: 7 friends", "JSON export generated"):
        assert line in out
    document = json.loads(cli.export_file.read_text(encoding="utf-8"))
    assert document["metadata"]["real_data"] is True
    assert len(document["edges"]) == len(FRIENDS)
    assert "Page 1 saved" in cli.log_file.read_text(encoding="utf-8")


def test_the_key_is_never_written_or_printed(cli, capsys):
    collector.main(["-v"])
    collector.main(["--backup"])
    captured = capsys.readouterr()
    assert API_KEY not in captured.out + captured.err
    assert API_KEY.encode() not in everything_written(cli)


def test_a_key_echoed_in_an_error_is_redacted(cli, mock, capsys):
    mock.failures.append(Failure("/friends/find", 401, message=f"bad key {API_KEY}"))
    assert collector.main([]) == 3
    captured = capsys.readouterr()
    assert "[REDACTED]" in captured.out
    assert API_KEY not in captured.out + captured.err
    assert API_KEY.encode() not in everything_written(cli)


def test_asks_for_the_key_with_hidden_input(cli, monkeypatch):
    prompts = []
    monkeypatch.delenv("ROBLOX_API_KEY")
    monkeypatch.setattr(collector, "interactive", lambda: True)
    monkeypatch.setattr(getpass, "getpass", lambda prompt: prompts.append(prompt) or f"  {API_KEY} ")
    assert collector.main([]) == 0
    assert len(prompts) == 1 and "hidden" in prompts[0]


def test_without_key_or_terminal_nothing_is_requested(cli, mock, monkeypatch, capsys):
    monkeypatch.delenv("ROBLOX_API_KEY")
    monkeypatch.setattr(collector, "interactive", lambda: False)
    assert collector.main([]) == 2
    assert "ROBLOX_API_KEY" in capsys.readouterr().out
    assert mock.requests == []


def test_status(cli, capsys):
    assert collector.main(["--status"]) == 0
    assert "No data yet" in capsys.readouterr().out
    assert not cli.database.exists()

    collector.main([])
    capsys.readouterr()
    assert collector.main(["--status"]) == 0
    out = capsys.readouterr().out
    for text in (str(cli.database), "1000 (OwnerName)", "Users:             8", "7 total, 7 current, 0 historical"):
        assert text in out
    assert "#1 completed, 1 pages, 7 users" in out
    assert "Last successful:   20" in out


def test_export_works_without_the_api(cli, mock, capsys):
    assert collector.main(["--export"]) == 5  # nothing collected yet
    collector.main([])
    cli.export_file.unlink()
    mock.requests.clear()
    assert collector.main(["--export"]) == 0
    assert cli.export_file.exists()
    assert mock.requests == []


def test_a_failed_collection_keeps_the_last_export(cli, mock):
    collector.main([])
    before = cli.export_file.read_bytes()
    mock.unfriend(OWNER, FRIENDS[0])
    mock.failures.append(Failure("/friends/find", 403))
    assert collector.main([]) == 3
    assert cli.export_file.read_bytes() == before


def test_interrupting_exits_with_130(cli, mock, monkeypatch, capsys):
    class StopAfterFirstPage(collector.StopSignal):
        def __call__(self):
            return bool(mock.paths("/friends/find"))

    monkeypatch.setattr(collector, "StopSignal", StopAfterFirstPage)
    assert collector.main([]) == 130
    assert "Saved pages are kept" in capsys.readouterr().out


def test_check(cli, monkeypatch, capsys):
    assert collector.main(["--check"]) == 0
    out = capsys.readouterr().out
    assert "friend:read permission" in out and "belongs to user 1000" in out

    monkeypatch.setenv("ROBLOX_API_KEY", "wrong-key-SECRET")
    assert collector.main(["--check"]) == 2
    out = capsys.readouterr().out
    assert "FAIL" in out and "wrong-key-SECRET" not in out

    monkeypatch.delenv("ROBLOX_API_KEY")
    assert collector.main(["--check"]) == 0
    assert "No ROBLOX_API_KEY set" in capsys.readouterr().out


def test_backup_and_restore(cli, mock, monkeypatch, capsys):
    assert collector.main(["--backup"]) == 5  # nothing to back up yet
    collector.main([])
    assert collector.main(["--backup"]) == 0
    [backup] = cli.backups_dir.glob("*.db")
    mock.unfriend(OWNER, FRIENDS[0])
    collector.main([])
    assert len(stored_friends(cli)) == 6

    answer(monkeypatch, "no")
    assert collector.main(["--restore", str(backup)]) == 1
    assert len(stored_friends(cli)) == 6
    answer(monkeypatch, "RESTORE")
    assert collector.main(["--restore", str(backup)]) == 0
    assert stored_friends(cli) == FRIENDS
    assert list(cli.backups_dir.glob("*before-restore*.db"))


def test_reset_state_keeps_collected_records(cli, mock):
    mock.failures.append(Failure("/friends/find", 401))
    assert collector.main([]) == 3
    assert collector.main(["--reset-state"]) == 0
    with Database(cli.database) as db:
        assert db.incomplete_states() == []
        assert db.latest_run()["status"] == "abandoned"
        assert db.get_user(OWNER) is not None


def test_delete_data_needs_confirmation(cli, monkeypatch):
    collector.main([])
    collector.main(["--backup"])
    keep = cli.data_dir / "my-notes.txt"
    keep.write_text("not ours")

    answer(monkeypatch, "delete")
    assert collector.main(["--delete-data"]) == 1
    monkeypatch.setattr("builtins.input", lambda prompt="": (_ for _ in ()).throw(EOFError))
    assert collector.main(["--delete-data"]) == 1
    assert cli.database.exists() and cli.export_file.exists()

    answer(monkeypatch, "DELETE")
    assert collector.main(["--delete-data", "--keep-backups"]) == 0
    assert not cli.database.exists() and not cli.export_file.exists() and not cli.log_file.exists()
    assert list(cli.backups_dir.glob("*.db"))

    assert collector.main(["--delete-data", "--yes"]) == 0
    assert not list(cli.backups_dir.glob("*"))
    assert keep.exists()


def test_only_one_writer_at_a_time(cli, mock, capsys):
    assert collector.main([]) == 0
    calls = len(mock.requests)
    with collector.exclusive_access(cli):
        for command in ([], ["--reset-state"], ["--delete-data", "--yes"]):
            assert collector.main(command) == 5
        assert collector.main(["--status"]) == 0  # reading stays possible
    assert len(mock.requests) == calls
    assert "Another collector" in capsys.readouterr().out
    assert cli.database.exists()
    assert collector.main(["--delete-data", "--yes"]) == 0
    assert not any(path.is_file() for path in cli.data_dir.rglob("*"))


def test_data_may_not_live_in_the_published_folder(cli, monkeypatch, capsys):
    monkeypatch.setenv("RSG_DATA_DIR", str(REPO / "website/public/data-test"))
    assert collector.main(["--status"]) == 2
    assert "website/" in capsys.readouterr().err
    assert not (REPO / "website/public/data-test").exists()


def test_private_files_are_git_ignored():
    if not shutil.which("git") or not (REPO / ".git").exists():
        pytest.skip("needs a git checkout")

    def ignored(path):
        result = subprocess.run(["git", "check-ignore", "-q", "--no-index", path], cwd=REPO, check=False)
        return result.returncode == 0

    for path in (
        "data/Roblox_Social_Graph.db",
        "data/Roblox_Social_Graph.db-wal",
        "data/exports/social_graph.json",
        "data/backups/Roblox_Social_Graph_20261223-000000.db",
        "data/logs/collector.log",
        "data/logs/collector.log.1",
        "exports/graph.json",
        "secrets/api_key.txt",
        ".env",
        "collector/__pycache__/x.pyc",
        ".venv/pyvenv.cfg",
    ):
        assert ignored(path), path
    for path in ("secrets/.gitkeep", "website/public/data/graph.json", "website/src/test/collectorExport.fixture.json"):
        assert not ignored(path), path
