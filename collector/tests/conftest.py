from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from api_client import RobloxClient  # noqa: E402
from config import Paths, Settings  # noqa: E402
from database import Database  # noqa: E402
from mock_roblox import API_KEY, MockRoblox  # noqa: E402

OWNER = 1000
FRIENDS = list(range(1001, 1008))  # seven friends: three pages of three


class FakeTime:
    """Deterministic clock: sleeping just advances time."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.slept: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


@pytest.fixture
def fake_time() -> FakeTime:
    return FakeTime()


@pytest.fixture
def mock():
    server = MockRoblox()
    server.key_owner = OWNER
    server.add_user(OWNER, "OwnerName", "The Owner")
    for user_id in FRIENDS:
        server.add_user(user_id, f"Friend{user_id}")
        server.befriend(OWNER, user_id)
    yield server
    server.close()


@pytest.fixture
def paths(tmp_path) -> Paths:
    paths = Paths(tmp_path / "data")
    paths.create()
    return paths


@pytest.fixture
def settings(mock, paths) -> Settings:
    return Settings(
        paths=paths,
        friends_url=mock.url,
        apis_url=mock.url,
        friends_interval=0,
        users_interval=0,
        backoff_base=0,
        page_size=3,
    )


@pytest.fixture
def client(settings, fake_time) -> RobloxClient:
    return RobloxClient(settings, API_KEY, sleep=fake_time.sleep, clock=fake_time.clock)


@pytest.fixture
def db(paths):
    with Database(paths.database, backups_dir=paths.backups_dir) as database:
        yield database
