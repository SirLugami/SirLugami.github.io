import socket

import pytest

from api_client import (
    AccessDeniedError,
    AuthError,
    BadRequestError,
    Interrupted,
    NotFoundError,
    RobloxAPIError,
    RobloxClient,
    TemporaryError,
)
from conftest import FRIENDS, OWNER
from mock_roblox import API_KEY, Failure


def read_all(client, user_id=OWNER):
    friends, hidden, cursor = [], 0, None
    while True:
        page = client.get_friends_page(user_id, cursor)
        friends += [friend for friend, _ in page.friends]
        hidden += page.hidden
        cursor = page.next_cursor
        if cursor is None:
            return friends, hidden


def test_introspect_reports_the_owner_and_scopes(mock, client):
    info = client.introspect_key()
    assert (info.user_id, info.enabled, info.expired) == (OWNER, True, False)
    assert info.scopes == {"friend:read"}
    method, path, headers = mock.requests[0]
    assert (method, path) == ("POST", "/api-keys/v1/introspect")
    assert "x-api-key" not in headers  # introspection takes the key in the body


def test_pagination_follows_cursors_and_counts_hidden_entries(mock, client):
    mock.hidden_entries[OWNER] = 2
    mock.befriend(OWNER, OWNER)  # never listed as their own friend
    friends, hidden = read_all(client)
    assert friends == FRIENDS
    assert hidden == 2
    assert mock.friend_page_requests() == [None, "pos-3", "pos-6", "pos-9"]


def test_get_user(mock, client):
    profile = client.get_user(1001)
    assert (profile.username, profile.display_name) == ("Friend1001", "Friend1001")
    with pytest.raises(NotFoundError):
        client.get_user(999)


def test_key_header_and_no_cookies(mock, client):
    client.get_friends_page(OWNER)
    client.get_user(OWNER)
    for _, _, headers in mock.requests:
        assert headers["x-api-key"] == API_KEY
        assert "cookie" not in headers


def test_refuses_to_send_key_to_other_hosts(settings, fake_time):
    client = RobloxClient(
        settings.with_overrides(friends_url="https://friends.example.com", apis_url="http://apis.roblox.com"),
        API_KEY,
        sleep=fake_time.sleep,
        clock=fake_time.clock,
    )
    with pytest.raises(AuthError, match="non-Roblox host"):
        client.get_friends_page(OWNER)
    with pytest.raises(AuthError, match="non-Roblox host"):  # plain HTTP, even to Roblox
        client.introspect_key()
    assert client.requests_made == 0


def test_does_not_follow_redirects(mock, client):
    mock.failures.append(Failure("/friends/find", 302, {"Location": "https://evil.example/steal"}))
    with pytest.raises(RobloxAPIError, match="302"):
        client.get_friends_page(OWNER)
    assert len(mock.requests) == 1


def test_429_waits_as_asked_and_retries(mock, client, fake_time):
    mock.failures.append(Failure("/friends/find", 429, {"retry-after": "7"}))
    assert [f for f, _ in client.get_friends_page(OWNER).friends] == FRIENDS[:3]
    assert sum(fake_time.slept) == pytest.approx(7)
    assert len(mock.requests) == 2


def test_429_gives_up_eventually(mock, settings, fake_time):
    client = RobloxClient(
        settings.with_overrides(max_rate_limit_waits=2), API_KEY, sleep=fake_time.sleep, clock=fake_time.clock
    )
    mock.failures += [Failure("/friends/find", 429, {"x-ratelimit-reset": "3"}) for _ in range(5)]
    with pytest.raises(TemporaryError, match="429"):
        client.get_friends_page(OWNER)
    assert len(mock.requests) == 3


def test_waits_when_no_quota_is_left(mock, client, fake_time):
    mock.extra_headers = {"x-ratelimit-remaining": "0", "x-ratelimit-reset": "20"}
    client.get_friends_page(OWNER)
    client.get_friends_page(OWNER)
    assert sum(fake_time.slept) == pytest.approx(20)


@pytest.mark.parametrize(
    "status, error",
    [(401, AuthError), (403, AccessDeniedError), (400, BadRequestError), (404, NotFoundError)],
)
def test_permanent_errors_are_not_retried(mock, client, status, error):
    mock.failures.append(Failure("/friends/find", status))
    with pytest.raises(error):
        client.get_friends_page(OWNER)
    assert len(mock.requests) == 1


def test_invalid_user_is_reported_as_not_found(client):
    with pytest.raises(NotFoundError):
        client.get_friends_page(424242)


def test_server_errors_are_retried(mock, client):
    mock.failures += [Failure("/friends/find", 500), Failure("/friends/find", 503)]
    assert len(client.get_friends_page(OWNER).friends) == 3
    assert len(mock.requests) == 3


def test_server_errors_stop_after_the_retry_limit(mock, settings, fake_time):
    client = RobloxClient(settings.with_overrides(max_retries=2), API_KEY, sleep=fake_time.sleep, clock=fake_time.clock)
    mock.failures += [Failure("/friends/find", 502) for _ in range(5)]
    with pytest.raises(TemporaryError, match="502"):
        client.get_friends_page(OWNER)
    assert len(mock.requests) == 3


def test_network_failures_are_retried_then_reported(settings, fake_time):
    with socket.socket() as probe:  # a port with nothing listening
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    client = RobloxClient(
        settings.with_overrides(friends_url=f"http://127.0.0.1:{port}", max_retries=2, connect_timeout=1),
        API_KEY,
        sleep=fake_time.sleep,
        clock=fake_time.clock,
    )
    with pytest.raises(TemporaryError, match="Network error") as caught:
        client.get_friends_page(OWNER)
    assert client.requests_made == 3
    assert API_KEY not in str(caught.value)


def test_timeouts_are_retried(mock, settings, fake_time):
    client = RobloxClient(
        settings.with_overrides(read_timeout=0.2), API_KEY, sleep=fake_time.sleep, clock=fake_time.clock
    )
    mock.failures.append(Failure("/friends/find", 0, delay=0.6))
    assert len(client.get_friends_page(OWNER).friends) == 3
    assert client.requests_made == 2


@pytest.mark.parametrize(
    "body",
    [{"data": []}, {"PageItems": [{"name": "no id"}]}, {"PageItems": [], "HasMore": True, "NextCursor": None}],
)
def test_unexpected_friend_responses_raise(client, monkeypatch, body):
    monkeypatch.setattr(client, "_request", lambda *a, **k: body)
    with pytest.raises(RobloxAPIError):
        client.get_friends_page(OWNER)


def test_has_more_false_ends_the_list(client, monkeypatch):
    body = {"PageItems": [{"id": 5}], "NextCursor": "again", "HasMore": False}
    monkeypatch.setattr(client, "_request", lambda *a, **k: body)
    assert client.get_friends_page(OWNER).next_cursor is None


def test_stop_interrupts_a_long_wait(mock, settings, fake_time):
    stop = {"now": False}
    client = RobloxClient(
        settings, API_KEY, sleep=fake_time.sleep, clock=fake_time.clock, should_stop=lambda: stop["now"]
    )
    mock.failures.append(Failure("/friends/find", 429, {"retry-after": "60"}))
    mock.hooks.append(lambda path: stop.update(now=True))
    with pytest.raises(Interrupted):
        client.get_friends_page(OWNER)
    assert sum(fake_time.slept) < 1
