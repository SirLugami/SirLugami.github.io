import pytest

from conftest import add_members  # noqa: F401  (fixtures live in conftest)
from mock_roblox import API_KEY, Failure
from roblox_api import (
    AccessDeniedError,
    AuthError,
    Interrupted,
    NotFoundError,
    RobloxAPIError,
    RobloxClient,
    TemporaryError,
)


def test_resolve_usernames(mock, client):
    mock.add_user(7, "Builder")
    found = client.resolve_usernames(["builder", "nobody"])
    assert list(found) == ["builder"]
    assert found["builder"].user_id == 7


def test_friend_pagination_skips_hidden_and_self(mock, config, fake_time):
    mock.add_user(1, "a")
    for other in range(2, 9):
        mock.befriend(1, other)
    mock.hidden_entries[1] = 3
    client = RobloxClient(config.with_overrides(page_size=3), sleep=fake_time.sleep, clock=fake_time.clock)
    assert client.get_friend_ids(1) == [2, 3, 4, 5, 6, 7, 8]
    assert mock.friend_requests(1) == 4  # 7 friends + 3 hidden at 3 per page


def test_api_key_is_only_sent_where_needed(mock, client):
    mock.add_user(1, "a")
    client.resolve_usernames(["a"])
    client.get_friend_ids(1)
    sent = {path.split("?")[0]: headers.get("x-api-key") for _, path, headers in mock.requests}
    assert sent["/v1/usernames/users"] is None
    assert sent["/v1/users/1/friends/find"] == API_KEY
    assert "cookie" not in {h for _, _, headers in mock.requests for h in headers}


def test_refuses_to_send_key_to_other_hosts(config, fake_time):
    client = RobloxClient(
        config.with_overrides(friends_base_url="https://friends.example.com"),
        sleep=fake_time.sleep,
        clock=fake_time.clock,
    )
    with pytest.raises(AuthError, match="non-Roblox host"):
        client.get_friend_ids(1)
    assert client.requests_made == 0


def test_does_not_follow_redirects(mock, client):
    mock.add_user(1, "a")
    mock.failures.append(Failure("/friends/find", 302, {"Location": "https://evil.example/steal"}))
    with pytest.raises(RobloxAPIError, match="302"):
        client.get_friend_ids(1)
    assert len(mock.requests) == 1


def test_429_waits_for_retry_after_then_succeeds(mock, client, fake_time):
    mock.add_user(1, "a")
    mock.befriend(1, 2)
    mock.failures.append(Failure("/friends/find", 429, {"retry-after": "7"}))
    assert client.get_friend_ids(1) == [2]
    assert fake_time.slept >= 7


def test_429_uses_ratelimit_reset_header(mock, client, fake_time):
    mock.add_user(1, "a")
    mock.failures.append(Failure("/friends/find", 429, {"x-ratelimit-reset": "12"}))
    client.get_friend_ids(1)
    assert fake_time.slept >= 12


def test_exhausted_quota_delays_next_request(mock, client, fake_time):
    mock.add_user(1, "a")
    mock.extra_headers = {"x-ratelimit-remaining": "0", "x-ratelimit-reset": "30"}
    client.get_friend_ids(1)
    mock.extra_headers = {}
    client.get_friend_ids(1)
    assert fake_time.slept >= 30


def test_requests_are_paced(mock, config, fake_time):
    mock.add_user(1, "a")
    client = RobloxClient(config.with_overrides(friends_interval=0.75), sleep=fake_time.sleep, clock=fake_time.clock)
    for _ in range(4):
        client.get_friend_ids(1)
    assert fake_time.slept == pytest.approx(3 * 0.75)


def test_server_errors_are_retried(mock, client):
    mock.add_user(1, "a")
    mock.failures += [Failure("/friends/find", 500), Failure("/friends/find", 503)]
    assert client.get_friend_ids(1) == []
    assert client.requests_made == 3


def test_gives_up_after_max_retries(mock, config, fake_time):
    mock.add_user(1, "a")
    client = RobloxClient(config.with_overrides(max_retries=2), sleep=fake_time.sleep, clock=fake_time.clock)
    mock.failures += [Failure("/friends/find", 502) for _ in range(5)]
    with pytest.raises(TemporaryError):
        client.get_friend_ids(1)
    assert client.requests_made == 3


def test_timeouts_are_retried_then_reported(mock, config, fake_time):
    mock.add_user(1, "a")
    client = RobloxClient(
        config.with_overrides(timeout=0.2, max_retries=1), sleep=fake_time.sleep, clock=fake_time.clock
    )
    mock.failures += [Failure("/friends/find", 0, delay=0.5), Failure("/friends/find", 0, delay=0.5)]
    with pytest.raises(TemporaryError, match="Timeout"):
        client.get_friend_ids(1)


def test_auth_and_access_errors(mock, config, fake_time):
    mock.add_user(1, "a")
    bad = RobloxClient(config.with_overrides(api_key="wrong"), sleep=fake_time.sleep, clock=fake_time.clock)
    with pytest.raises(AuthError):
        bad.get_friend_ids(1)
    good = RobloxClient(config, sleep=fake_time.sleep, clock=fake_time.clock)
    mock.denied.add(1)
    with pytest.raises(AccessDeniedError):
        good.get_friend_ids(1)


def test_unexpected_shape_is_an_error_not_an_empty_list(mock, client):
    mock.failures.append(Failure("/friends/find", 200))  # body has "errors", no PageItems
    with pytest.raises(RobloxAPIError, match="PageItems"):
        client.get_friend_ids(1)


def test_only_the_invalid_user_code_means_not_found(mock, client):
    with pytest.raises(NotFoundError):
        client.get_friend_ids(12345)
    mock.failures.append(Failure("/friends/find", 400))  # injected errors use code 0
    with pytest.raises(RobloxAPIError) as error:
        client.get_friend_ids(12345)
    assert not isinstance(error.value, NotFoundError)


def test_profiles_fall_back_when_open_cloud_refuses(mock, client):
    mock.add_user(1, "a")
    mock.add_user(2, "b")
    mock.cloud_status = 403
    profiles = client.get_profiles([1, 2, 3])
    assert sorted(profiles) == [1, 2]
    assert profiles[2].username == "b"


def test_profiles_use_open_cloud_first(mock, client):
    mock.add_user(1, "a", "Display A")
    assert client.get_profiles([1, 404])[1].display_name == "Display A"
    assert all("/cloud/v2/users/" in path for _, path, _ in mock.requests)


def test_pause_interrupts_waiting(mock, config, fake_time):
    mock.add_user(1, "a")
    stop = {"now": False}

    def sleep(seconds):
        stop["now"] = True
        fake_time.sleep(seconds)

    client = RobloxClient(config, sleep=sleep, clock=fake_time.clock, should_stop=lambda: stop["now"])
    mock.failures.append(Failure("/friends/find", 429, {"retry-after": "60"}))
    with pytest.raises(Interrupted):
        client.get_friend_ids(1)
    assert fake_time.slept < 1
