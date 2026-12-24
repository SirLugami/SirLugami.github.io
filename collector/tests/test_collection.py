"""The collection flow end to end against the mock: resume, failures, history."""

import logging
import signal

import pytest

from api_client import AuthError, BadRequestError, Interrupted, RobloxClient, TemporaryError
from collector import EmptyListError, StopSignal, collect
from conftest import FRIENDS, OWNER
from mock_roblox import API_KEY, Failure


@pytest.fixture
def make_client(settings, fake_time):
    def make(*, stop=lambda: False, **overrides):
        return RobloxClient(
            settings.with_overrides(**overrides),
            API_KEY,
            sleep=fake_time.sleep,
            clock=fake_time.clock,
            should_stop=stop,
        )

    return make


@pytest.fixture
def run(db, settings, make_client):
    def run_collection(*, stop=lambda: False, settings_overrides=None, **kwargs):
        overrides = settings_overrides or {}
        return collect(db, make_client(stop=stop, **overrides), settings.with_overrides(**overrides), **kwargs)

    return run_collection


def stop_when(mock, predicate):
    """A stop flag that turns on when a matching request reaches the mock."""
    flag = {"on": False}
    mock.hooks.append(lambda path: flag.update(on=True) if predicate(path) else None)
    return lambda: flag["on"]


def first_page(path):
    return "friends/find" in path and "cursor=" not in path


def statuses(db):
    return {r["user_id"]: r["account_status"] for r in db.conn.execute("SELECT * FROM users")}


def test_collects_friends_names_and_statuses(mock, db, run, caplog):
    caplog.set_level(logging.INFO, logger="rsg")
    assert run() == OWNER
    assert db.current_friend_ids(OWNER) == FRIENDS
    assert statuses(db) == {OWNER: "expanded", **{f: "not_expanded" for f in FRIENDS}}
    assert db.get_user(1003)["username"] == "Friend1003"
    assert db.get_user(OWNER)["display_name"] == "The Owner"
    last = db.latest_run()
    assert (last["status"], last["pages_collected"], last["users_collected"]) == ("completed", 3, 7)
    assert "Page 1 saved: 3 users" in caplog.messages
    assert "Collection completed: 7 friends (7 new, 0 no longer listed)" in caplog.messages
    assert mock.friend_page_requests() == [None, "pos-3", "pos-6"]


def test_names_are_not_refetched_while_fresh(mock, run):
    run()
    mock.requests.clear()
    run()
    assert mock.paths("/cloud/v2/users/") == [f"/cloud/v2/users/{OWNER}"]  # only the owner check


def test_resumes_after_an_interruption_without_refetching(mock, db, run):
    with pytest.raises(Interrupted):
        run(stop=stop_when(mock, first_page))
    state = db.get_state(OWNER)
    assert (state["last_successful_page"], state["status"]) == (1, "interrupted")
    assert db.latest_run()["status"] == "interrupted"
    assert db.current_friend_ids(OWNER) == []  # partial is not success

    mock.hooks.clear()
    mock.requests.clear()
    run()
    assert mock.friend_page_requests() == ["pos-3", "pos-6"]
    assert db.current_friend_ids(OWNER) == FRIENDS
    assert db.conn.execute("SELECT COUNT(*) FROM collection_runs").fetchone()[0] == 1


def test_interrupted_name_lookups_resume_without_rereading_the_list(mock, db, run):
    with pytest.raises(Interrupted):
        run(stop=stop_when(mock, lambda path: path.endswith("/users/1002")))
    assert db.get_state(OWNER)["list_complete"] == 1

    mock.hooks.clear()
    mock.requests.clear()
    run()
    assert mock.friend_page_requests() == []
    assert f"/cloud/v2/users/1001" not in mock.paths()  # already looked up
    assert db.get_user(1007)["username"] == "Friend1007"


def test_an_expired_cursor_restarts_from_the_first_page(mock, db, run):
    with pytest.raises(Interrupted):
        run(stop=stop_when(mock, first_page))
    mock.hooks.clear()
    mock.expired_cursors.add("pos-3")
    mock.requests.clear()
    run()
    assert mock.friend_page_requests() == ["pos-3", None, "pos-3", "pos-6"]
    assert db.current_friend_ids(OWNER) == FRIENDS
    assert db.conn.execute("SELECT COUNT(*) FROM friendships").fetchone()[0] == len(FRIENDS)


def test_a_cursor_that_keeps_failing_ends_the_run(mock, db, run):
    mock.failures += [Failure("cursor=pos-3", 400), Failure("cursor=pos-3", 400)]
    with pytest.raises(BadRequestError):
        run()
    assert db.latest_run()["status"] == "failed"


def test_an_old_unfinished_run_is_not_resumed(mock, db, run):
    with pytest.raises(Interrupted):
        run(stop=stop_when(mock, first_page))
    db.conn.execute("UPDATE collection_state SET updated_at = '2000-01-01T00:00:00.000000Z'")
    mock.hooks.clear()
    mock.requests.clear()
    run()
    assert mock.friend_page_requests() == [None, "pos-3", "pos-6"]
    assert [r["status"] for r in db.conn.execute("SELECT status FROM collection_runs")] == ["abandoned", "completed"]


def test_a_failed_run_never_ends_friendships(mock, db, run):
    run()
    mock.unfriend(OWNER, 1001)
    mock.failures += [Failure("cursor=pos-3", 500) for _ in range(3)]
    with pytest.raises(TemporaryError):
        run(settings_overrides={"max_retries": 2})
    assert db.current_friend_ids(OWNER) == FRIENDS
    assert db.latest_run()["status"] == "failed"
    assert db.latest_run(status="completed")["run_id"] == 1

    mock.requests.clear()
    run()  # resumes the failed run; six friends now fit in two pages
    assert mock.friend_page_requests() == ["pos-3"]
    assert db.current_friend_ids(OWNER) == FRIENDS[1:]
    assert db.conn.execute("SELECT is_current FROM friendships WHERE friend_user_id = 1001").fetchone()[0] == 0


def test_an_auth_error_mid_list_is_not_retried(mock, db, run):
    mock.failures.append(Failure("cursor=pos-3", 401, message=f"bad {API_KEY}"))
    with pytest.raises(AuthError):
        run()
    assert len(mock.friend_page_requests()) == 2
    assert API_KEY not in db.latest_run()["error_message"]


def test_unavailable_accounts_are_marked_but_kept(mock, db, run):
    del mock.users[1002]  # deleted account: Get User answers 404
    run()
    assert db.get_user(1002)["account_status"] == "friend_not_available"
    assert "404" in db.get_user(1002)["status_reason"]
    assert 1002 in db.current_friend_ids(OWNER)


def test_temporary_name_errors_are_retried_next_time(mock, db, run):
    mock.user_status[1003] = 500
    run()
    assert db.get_user(1003)["account_status"] == "temporary_error"
    assert db.get_user(1003)["username"] is None
    assert db.latest_run()["status"] == "completed"

    mock.user_status.clear()
    run()
    assert (db.get_user(1003)["account_status"], db.get_user(1003)["username"]) == ("not_expanded", "Friend1003")


def test_name_lookups_stop_after_repeated_failures(mock, db, run):
    mock.user_status.update({user: 503 for user in FRIENDS[:3]})
    run()
    assert not mock.paths(f"/cloud/v2/users/{FRIENDS[3]}")
    assert db.current_friend_ids(OWNER) == FRIENDS


def test_without_profile_permission_friends_stay_ids(mock, db, run):
    mock.user_status.update({user: 403 for user in FRIENDS})
    run()
    assert len(mock.paths("/cloud/v2/users/100")) == 2  # the owner, then one refused friend
    assert db.get_user(1001)["username"] is None
    assert db.get_user(1001)["account_status"] == "not_expanded"  # 403 says nothing about them
    assert db.latest_run()["status"] == "completed"


@pytest.mark.parametrize("attribute, value", [("key_enabled", False), ("key_expired", True)])
def test_unusable_keys_stop_before_any_friend_request(mock, run, attribute, value):
    setattr(mock, attribute, value)
    with pytest.raises(AuthError):
        run()
    assert not mock.paths("/friends/")


def test_the_key_must_belong_to_the_configured_owner(mock, run):
    with pytest.raises(AuthError, match="belongs to user 1000"):
        run(settings_overrides={"owner_id": 999})
    assert not mock.paths("/friends/")


def test_missing_scope_is_reported_but_tried(mock, run, caplog):
    mock.key_scopes = []
    run()
    assert any("friend:read" in message for message in caplog.messages)


def test_a_suddenly_empty_list_is_not_applied_without_consent(mock, db, run):
    run()
    for friend in FRIENDS:
        mock.unfriend(OWNER, friend)
    with pytest.raises(EmptyListError):
        run()
    assert db.current_friend_ids(OWNER) == FRIENDS
    assert db.get_state(OWNER) is None  # the next run reads the list again
    run(accept_empty=True)
    assert db.current_friend_ids(OWNER) == []


def test_hidden_entries_are_counted(mock, db, run, caplog):
    mock.hidden_entries[OWNER] = 2
    run()
    assert db.latest_run()["hidden_entries"] == 2
    assert any("hid 2 entries" in message for message in caplog.messages)


def test_an_abort_inside_a_request_still_records_the_interruption(db, run, monkeypatch):
    real = RobloxClient.get_friends_page

    def abort_on_second_page(self, user_id, cursor=None):
        if cursor:
            raise KeyboardInterrupt
        return real(self, user_id, cursor)

    monkeypatch.setattr(RobloxClient, "get_friends_page", abort_on_second_page)
    with pytest.raises(KeyboardInterrupt):
        run()
    assert db.latest_run()["status"] == "interrupted"
    assert db.get_state(OWNER)["last_successful_page"] == 1


def test_first_ctrl_c_stops_gracefully_and_the_second_aborts():
    stop = StopSignal()
    assert not stop()
    stop.handle(signal.SIGINT, None)
    assert stop()
    with pytest.raises(KeyboardInterrupt):
        stop.handle(signal.SIGINT, None)
