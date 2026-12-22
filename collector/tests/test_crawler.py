import pytest

from conftest import add_members
from crawler import CrawlError, Crawler
from exporter import build_graph
from mock_roblox import Failure
from roblox_api import AuthError, RobloxClient


def make_crawler(db, config, fake_time, **kwargs):
    return Crawler(db, RobloxClient(config, sleep=fake_time.sleep, clock=fake_time.clock, **kwargs))


def node_ids(db):
    return sorted(int(n["id"]) for n in build_graph(db)["nodes"])


def test_depth_limit_and_consent_boundary(small_world, db, config, fake_time):
    add_members(db, small_world, 1, 2, 3, 4, 5, 6)
    summary = make_crawler(db, config, fake_time).start(1, max_depth=3, refresh_after_days=7)
    assert summary.status == "completed"
    assert node_ids(db) == [1, 2, 3, 4]  # 5 is 4 hops away; 6 only via a non-member
    assert small_world.friend_requests(100) == 0  # non-members are never queried
    assert small_world.friend_requests(6) == 0
    stored = {uid for pair in db.connections() for uid in pair}
    assert stored <= db.member_ids()

    make_crawler(db, config, fake_time).start(1, max_depth=5, refresh_after_days=7)
    assert node_ids(db) == [1, 2, 3, 4, 5]


def test_seed_must_be_a_member(db, config, fake_time):
    with pytest.raises(CrawlError, match="consent"):
        make_crawler(db, config, fake_time).start(1, 3, 7)


@pytest.mark.parametrize("depth", [-1, 6])
def test_depth_is_bounded(db, config, fake_time, depth):
    db.add_member(1, "a", "A")
    with pytest.raises(CrawlError, match="Depth"):
        make_crawler(db, config, fake_time).start(1, depth, 7)


def test_pause_with_request_budget_and_resume(small_world, db, config, fake_time):
    add_members(db, small_world, 1, 2, 3, 4, 5)
    summary = make_crawler(db, config, fake_time, max_requests=2).start(1, 5, 7)
    assert summary.status == "paused"
    assert db.latest_crawl().status == "paused"
    assert db.queue_counts(summary.crawl_id)["pending"] >= 1

    resumed = make_crawler(db, config, fake_time).resume()
    assert resumed.status == "completed"
    assert resumed.crawl_id == summary.crawl_id
    for user_id in (1, 2, 3, 4, 5):
        assert small_world.friend_requests(user_id) == 1  # nothing fetched twice
    assert node_ids(db) == [1, 2, 3, 4, 5]


def test_pause_request_leaves_current_user_pending(small_world, db, config, fake_time):
    add_members(db, small_world, 1, 2, 3)
    stop_after_first_request = lambda: len(small_world.requests) >= 1  # noqa: E731
    summary = make_crawler(db, config, fake_time, should_stop=stop_after_first_request).start(1, 3, 7)
    assert summary.status == "paused"
    assert db.queue_counts(summary.crawl_id)["pending"] >= 1
    assert make_crawler(db, config, fake_time).resume().status == "completed"
    assert db.connections() == [(1, 2), (2, 3)]


def test_incremental_runs_reuse_fresh_lists(small_world, db, config, fake_time):
    add_members(db, small_world, 1, 2, 3)
    make_crawler(db, config, fake_time).start(1, 3, 7)
    before = small_world.friend_requests()
    summary = make_crawler(db, config, fake_time).start(1, 3, 7)
    assert summary.cached == 3 and summary.fetched == 0
    assert small_world.friend_requests() == before


def test_new_member_is_discovered_on_next_run(small_world, db, config, fake_time):
    add_members(db, small_world, 1, 2)
    make_crawler(db, config, fake_time).start(1, 3, 7)
    assert node_ids(db) == [1, 2]
    add_members(db, small_world, 3)
    summary = make_crawler(db, config, fake_time).start(1, 3, 7)
    assert summary.fetched == 3  # older lists predate the new consent
    assert node_ids(db) == [1, 2, 3]


def test_refresh_removes_ended_friendships(small_world, db, config, fake_time):
    add_members(db, small_world, 1, 2, 3)
    make_crawler(db, config, fake_time).start(1, 3, 7)
    small_world.unfriend(2, 3)
    make_crawler(db, config, fake_time).start(1, 3, 0)
    assert db.connections() == [(1, 2)]


def test_forbidden_member_is_skipped(small_world, db, config, fake_time):
    add_members(db, small_world, 1, 2, 3)
    small_world.denied.add(2)
    summary = make_crawler(db, config, fake_time).start(1, 3, 7)
    assert summary.status == "completed" and summary.unavailable == 1
    assert "403" in db.get_member(2).fetch_error
    assert db.connections() == [(1, 2)]  # seen from user 1's side


def test_forbidden_seed_points_to_the_api_key(small_world, db, config, fake_time):
    add_members(db, small_world, 1)
    small_world.denied.add(1)
    with pytest.raises(AuthError, match="friend:read"):
        make_crawler(db, config, fake_time).start(1, 3, 7)
    assert db.latest_crawl().status == "paused"


def test_key_that_only_reads_its_owner_still_completes(small_world, db, config, fake_time):
    add_members(db, small_world, 1, 2, 3, 4, 5)
    for user_id in (1, 3, 4, 5):
        small_world.befriend(2, user_id)
    small_world.denied |= {1, 3, 4, 5}
    summary = make_crawler(db, config, fake_time).start(2, 3, 7)
    assert summary.status == "completed" and summary.unavailable == 4
    assert db.connections() == [(1, 2), (2, 3), (2, 4), (2, 5)]


def test_temporary_failures_are_retried_by_resume(small_world, db, config, fake_time):
    add_members(db, small_world, 1, 2, 3)
    config = config.with_overrides(max_retries=1)
    small_world.failures += [Failure("/users/2/friends", 500), Failure("/users/2/friends", 500)]
    summary = make_crawler(db, config, fake_time).start(1, 3, 7)
    assert summary.status == "completed" and summary.failed == 1
    resumed = make_crawler(db, config, fake_time).resume()
    assert resumed.failed == 0 and resumed.fetched >= 1
    assert db.connections() == [(1, 2), (2, 3)]
    assert node_ids(db) == [1, 2, 3]


def test_deleted_account_is_not_retried_forever(small_world, db, config, fake_time):
    add_members(db, small_world, 1, 2)
    del small_world.users[2]
    summary = make_crawler(db, config, fake_time).start(1, 3, 7)
    assert summary.unavailable == 1 and summary.failed == 0
    assert db.queue_counts(summary.crawl_id)["failed"] == 0


def test_resume_without_crawl(db, config, fake_time):
    with pytest.raises(CrawlError, match="Nothing to resume"):
        make_crawler(db, config, fake_time).resume()
