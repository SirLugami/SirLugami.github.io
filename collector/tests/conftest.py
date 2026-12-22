from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config import Config  # noqa: E402
from database import Database  # noqa: E402
from mock_roblox import API_KEY, MockRoblox  # noqa: E402
from roblox_api import RobloxClient  # noqa: E402


class FakeTime:
    """Deterministic clock: sleeping just advances time."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds

    @property
    def slept(self) -> float:
        return sum(self.sleeps)


@pytest.fixture
def mock():
    server = MockRoblox()
    yield server
    server.close()


@pytest.fixture
def config(mock, tmp_path):
    return Config(
        api_key=API_KEY,
        database_path=tmp_path / "graph.db",
        users_base_url=mock.url,
        friends_base_url=mock.url,
        cloud_base_url=mock.url,
        friends_interval=0,
        users_interval=0,
        cloud_interval=0,
        backoff_base=0.01,
    )


@pytest.fixture
def fake_time():
    return FakeTime()


@pytest.fixture
def client(config, fake_time):
    return RobloxClient(config, sleep=fake_time.sleep, clock=fake_time.clock)


@pytest.fixture
def db(config):
    database = Database(config.database_path)
    yield database
    database.close()


@pytest.fixture
def small_world(mock):
    """Members 1..6 plus non-members 100/101.

    1-2-3-4-5 is a chain of members; 6 is only reachable through the
    non-member 100, so consent-only crawling must never reach it.
    """
    for user_id, name in [(1, "alice"), (2, "bob"), (3, "carol"), (4, "dave"), (5, "erin"), (6, "frank"),
                          (100, "stranger"), (101, "outsider")]:
        mock.add_user(user_id, name)
    for a, b in [(1, 2), (2, 3), (3, 4), (4, 5), (1, 100), (100, 6), (2, 101)]:
        mock.befriend(a, b)
    return mock


def add_members(db, mock, *ids):
    for user_id in ids:
        name, display = mock.users[user_id]
        db.add_member(user_id, name, display)
