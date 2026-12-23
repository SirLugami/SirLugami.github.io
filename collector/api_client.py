"""Small, polite client for the Roblox endpoints the collector needs.

Endpoints (checked against Roblox's documentation in December 2026):

* ``POST apis.roblox.com/api-keys/v1/introspect``: which user owns the key
* ``GET  friends.roblox.com/v1/users/{userId}/friends/find``: one page of
  friend IDs; an Open Cloud API key with ``friend:read``
* ``GET  apis.roblox.com/cloud/v2/users/{userId}``: username and display name

Cookies (``.ROBLOSECURITY``) and undocumented endpoints are never used. The API
key is only sent to ``*.roblox.com`` over HTTPS (or to a local test server).
"""

from __future__ import annotations

import logging
import random
import time
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import urlsplit

import requests

from config import Settings
from logger import redact, register_secret

log = logging.getLogger("rsg.api")

USER_AGENT = "roblox-social-graph-collector/2.0 (personal use)"


class RobloxAPIError(Exception):
    """Base class for API failures. ``status`` is the HTTP status, if any."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class AuthError(RobloxAPIError):
    """The API key is missing, invalid, expired, disabled or for another user."""


class AccessDeniedError(RobloxAPIError):
    """HTTP 403: the key may not access this."""


class NotFoundError(RobloxAPIError):
    """HTTP 404, or HTTP 400 with Roblox's "invalid user" code: unavailable account."""


class BadRequestError(RobloxAPIError):
    """Any other HTTP 400, for example a paging position Roblox no longer accepts."""


class TemporaryError(RobloxAPIError):
    """Still failing after all retries (timeouts, 5xx, rate limits)."""


class Interrupted(Exception):
    """A stop was requested while waiting or between requests."""


@dataclass(frozen=True)
class KeyInfo:
    user_id: int
    enabled: bool
    expired: bool
    scopes: frozenset[str]  # "friend:read"


@dataclass(frozen=True)
class UserProfile:
    user_id: int
    username: str | None
    display_name: str | None


@dataclass(frozen=True)
class FriendsPage:
    friends: list[tuple[int, bool]]  # (user ID, has verified badge)
    hidden: int  # entries Roblox does not identify (IDs of 0 or less)
    next_cursor: str | None


class RateLimiter:
    """Keeps a minimum interval between calls and honours server back-off."""

    def __init__(self, interval: float, clock: Callable[[], float]):
        self.interval = interval
        self._clock = clock
        self._next_allowed = 0.0

    def delay(self) -> float:
        return max(0.0, self._next_allowed - self._clock())

    def mark_request(self) -> None:
        self._next_allowed = max(self._next_allowed, self._clock() + self.interval)

    def block_for(self, seconds: float) -> None:
        self._next_allowed = max(self._next_allowed, self._clock() + seconds)


def _header_seconds(response: requests.Response, *names: str) -> float | None:
    for name in names:
        raw = response.headers.get(name)
        if raw:
            try:
                return max(0.0, float(raw.split(",")[0].strip()))
            except ValueError:
                continue
    return None


def _error_message(response: requests.Response) -> str:
    """Extract Roblox's error text without ever echoing request headers or bodies."""
    try:
        body = response.json()
        errors = body.get("errors") if isinstance(body, dict) else None
        if errors:
            return "; ".join(str(e.get("message", e)) for e in errors if isinstance(e, dict))[:200]
        if isinstance(body, dict) and body.get("message"):
            return str(body["message"])[:200]
    except (ValueError, AttributeError):
        pass
    return response.reason or "no error message"


def _is_invalid_user(response: requests.Response) -> bool:
    """Friends endpoints answer 400 with error code 1 for unknown or deleted users."""
    try:
        errors = response.json().get("errors") or []
        return any(e.get("code") == 1 for e in errors if isinstance(e, dict))
    except (ValueError, AttributeError):
        return False


def is_key_safe_url(url: str) -> bool:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if host in {"127.0.0.1", "localhost", "::1"}:
        return True
    return parts.scheme == "https" and (host == "roblox.com" or host.endswith(".roblox.com"))


class RobloxClient:
    def __init__(
        self,
        settings: Settings,
        api_key: str,
        *,
        session: requests.Session | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        should_stop: Callable[[], bool] = lambda: False,
    ):
        self.settings = settings
        self._api_key = api_key
        register_secret(api_key)  # Roblox error texts must never carry it onwards
        self.session = session or requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
        self._sleep = sleep
        self.should_stop = should_stop
        self.requests_made = 0
        self._limiters = {
            "friends": RateLimiter(settings.friends_interval, clock),
            "users": RateLimiter(settings.users_interval, clock),
        }

    # ------------------------------------------------------------------ core

    def _wait(self, seconds: float) -> None:
        """Sleep in short slices so Ctrl+C takes effect quickly."""
        remaining = seconds
        while remaining > 0:
            if self.should_stop():
                raise Interrupted("stop requested")
            step = min(remaining, 0.5)
            self._sleep(step)
            remaining -= step

    def _backoff(self, attempt: int) -> float:
        ceiling = min(self.settings.backoff_max, self.settings.backoff_base * (2 ** (attempt - 1)))
        return ceiling * random.uniform(0.5, 1.0)

    def _request(
        self,
        method: str,
        url: str,
        *,
        bucket: str,
        key_in_body: bool = False,
        params: dict[str, Any] | None = None,
    ) -> Any:
        """One logical request with retries. The key goes in the header, except for
        introspection where Roblox expects it in the body."""
        if not is_key_safe_url(url):
            raise AuthError(f"Refusing to send the API key to non-Roblox host: {urlsplit(url).netloc}")
        headers = {} if key_in_body else {"x-api-key": self._api_key}
        body = {"apiKey": self._api_key} if key_in_body else None

        limiter = self._limiters[bucket]
        path = urlsplit(url).path
        failures = 0
        rate_limit_waits = 0

        while True:
            if self.should_stop():
                raise Interrupted("stop requested")
            self._wait(limiter.delay())

            self.requests_made += 1
            limiter.mark_request()
            try:
                # allow_redirects=False: requests would forward x-api-key to a redirect target.
                response = self.session.request(
                    method,
                    url,
                    params=params,
                    json=body,
                    headers=headers,
                    timeout=(self.settings.connect_timeout, self.settings.read_timeout),
                    allow_redirects=False,
                )
            except (
                requests.Timeout,
                requests.ConnectionError,
                requests.exceptions.ChunkedEncodingError,
                requests.exceptions.ContentDecodingError,
            ) as exc:
                failures += 1
                if failures > self.settings.max_retries:
                    raise TemporaryError(f"Network error on {path}: {type(exc).__name__}") from None
                delay = self._backoff(failures)
                log.warning("Network problem (%s); retry %d in %.1fs", type(exc).__name__, failures, delay)
                self._wait(delay)
                continue

            status = response.status_code
            if _header_seconds(response, "x-ratelimit-remaining") == 0:
                reset = _header_seconds(response, "x-ratelimit-reset")
                if reset:
                    limiter.block_for(min(reset, 300.0))

            if 200 <= status < 300:
                try:
                    return response.json()
                except ValueError:
                    failures += 1
                    if failures > self.settings.max_retries:
                        raise TemporaryError(f"Invalid JSON from {path}", status) from None
                    self._wait(self._backoff(failures))
                    continue

            if status == 429:
                rate_limit_waits += 1
                if rate_limit_waits > self.settings.max_rate_limit_waits:
                    raise TemporaryError(f"Still rate limited (429) on {path}; try again later", status)
                delay = _header_seconds(response, "retry-after", "x-ratelimit-reset")
                if delay is None:
                    delay = self._backoff(rate_limit_waits)
                delay = min(max(delay, 1.0), 300.0)
                log.warning("Rate limited (429); waiting %.0fs as Roblox asks", delay)
                limiter.block_for(delay)
                continue

            if status == 408 or status >= 500:
                failures += 1
                if failures > self.settings.max_retries:
                    raise TemporaryError(f"Roblox server error (HTTP {status}) on {path}", status)
                delay = self._backoff(failures)
                log.warning("Roblox server error (HTTP %s); retry %d in %.1fs", status, failures, delay)
                self._wait(delay)
                continue

            # Permanent errors are never retried.
            message = redact(_error_message(response))
            if status == 401:
                raise AuthError(f"Unauthorized (401) on {path}: {message}", status)
            if status == 403:
                raise AccessDeniedError(f"Forbidden (403) on {path}: {message}", status)
            if status == 404 or (status == 400 and _is_invalid_user(response)):
                raise NotFoundError(f"HTTP {status} on {path}: {message}", status)
            if status == 400:
                raise BadRequestError(f"HTTP 400 on {path}: {message}", status)
            raise RobloxAPIError(f"Unexpected HTTP {status} on {path}: {message}", status)

    # -------------------------------------------------------------- endpoints

    def introspect_key(self) -> KeyInfo:
        body = self._request(
            "POST", f"{self.settings.apis_url}/api-keys/v1/introspect", bucket="users", key_in_body=True
        )
        try:
            user_id = int(body["authorizedUserId"])
            scopes = {
                f"{scope.get('name')}:{operation}"
                for scope in body.get("scopes") or []
                for operation in scope.get("operations") or []
            }
        except (KeyError, TypeError, ValueError, AttributeError):
            raise RobloxAPIError("Unexpected response while checking the API key") from None
        return KeyInfo(user_id, body.get("enabled") is not False, body.get("expired") is True, frozenset(scopes))

    def get_user(self, user_id: int) -> UserProfile:
        body = self._request("GET", f"{self.settings.apis_url}/cloud/v2/users/{user_id}", bucket="users")
        if not isinstance(body, dict) or str(body.get("id") or str(body.get("path", "")).rpartition("/")[2]) != str(
            user_id
        ):
            raise RobloxAPIError(f"Unexpected user response for {user_id}")
        return UserProfile(user_id, body.get("name") or None, body.get("displayName") or None)

    def get_friends_page(self, user_id: int, cursor: str | None = None) -> FriendsPage:
        """One page of ``friends/find``.

        Unexpected responses raise instead of looking like "no friends", which
        would otherwise end stored friendships.
        """
        params: dict[str, Any] = {"limit": self.settings.page_size}
        if cursor:
            params["cursor"] = cursor
        body = self._request(
            "GET", f"{self.settings.friends_url}/v1/users/{user_id}/friends/find", bucket="friends", params=params
        )
        if not isinstance(body, dict) or not isinstance(body.get("PageItems"), list):
            raise RobloxAPIError("Unexpected friends response (no PageItems list); the API may have changed")

        friends: list[tuple[int, bool]] = []
        hidden = 0
        for item in body["PageItems"]:
            friend_id = item.get("id") if isinstance(item, dict) else None
            if not isinstance(friend_id, int):
                raise RobloxAPIError("Unexpected friend entry without a numeric id; the API may have changed")
            if friend_id <= 0:
                hidden += 1
            elif friend_id != user_id:
                friends.append((friend_id, item.get("hasVerifiedBadge") is True))

        next_cursor = body.get("NextCursor") or None
        if body.get("HasMore") is False:
            next_cursor = None
        elif body.get("HasMore") is True and next_cursor is None:
            raise RobloxAPIError("Roblox reported more friends but sent no cursor for them")
        return FriendsPage(friends, hidden, next_cursor)
