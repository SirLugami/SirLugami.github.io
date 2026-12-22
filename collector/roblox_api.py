"""Small, polite client for the Roblox endpoints the collector needs.

Endpoints (checked against Roblox's documentation in December 2026):

* ``POST users.roblox.com/v1/usernames/users``  - username -> user ID (no auth)
* ``POST users.roblox.com/v1/users``            - batch profile lookup (no auth)
* ``GET  apis.roblox.com/cloud/v2/users/{id}``  - Open Cloud profile (API key)
* ``GET  friends.roblox.com/v1/users/{id}/friends/find``
  - paginated friend IDs. Requires authentication since 2 November 2026; this
    client uses an Open Cloud API key with the ``friend:read`` scope.

Cookie (``.ROBLOSECURITY``) authentication is deliberately not supported:
Roblox reserves cookie APIs for humans using its website and apps.
"""

from __future__ import annotations

import logging
import random
import time
from dataclasses import dataclass
from typing import Any, Callable, Iterable
from urllib.parse import urlsplit

import requests

from config import Config

log = logging.getLogger("collector.api")

USER_AGENT = "roblox-social-graph-collector/1.0 (consent-based; personal use)"
MAX_FRIEND_PAGES = 100  # far above Roblox's friend limit; guards against cursor loops


class RobloxAPIError(Exception):
    """Base class for API failures. ``status`` is the HTTP status, if any."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class AuthError(RobloxAPIError):
    """The API key is missing, invalid, expired or lacks a required scope."""


class AccessDeniedError(RobloxAPIError):
    """HTTP 403: this particular resource is not available to the caller."""


class NotFoundError(RobloxAPIError):
    """HTTP 404, or HTTP 400 with Roblox's "invalid user" code: deleted or unknown user."""


class TemporaryError(RobloxAPIError):
    """Still failing after all retries (timeouts, 5xx, rate limits)."""


class Interrupted(Exception):
    """A pause was requested while waiting or between requests."""


class RequestBudgetExhausted(Interrupted):
    """The ``--max-requests`` budget for this session has been used up.

    Checked between users (not between pages), so a long friend list is always
    finished and a small budget can never stall a crawl.
    """


@dataclass(frozen=True)
class UserProfile:
    user_id: int
    username: str
    display_name: str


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
    """Extract Roblox's error text without ever echoing request headers."""
    try:
        body = response.json()
        errors = body.get("errors") if isinstance(body, dict) else None
        if errors:
            return "; ".join(str(e.get("message", e)) for e in errors if isinstance(e, dict))
        if isinstance(body, dict) and body.get("message"):
            return str(body["message"])
    except ValueError:
        pass
    return response.reason or "no error message"


def _is_invalid_user(response: requests.Response) -> bool:
    """Friends endpoints answer 400 with error code 1 for unknown or deleted users."""
    try:
        errors = response.json().get("errors") or []
        return any(e.get("code") == 1 for e in errors if isinstance(e, dict))
    except (ValueError, AttributeError):
        return False


def _is_key_safe_host(url: str) -> bool:
    """Only send the API key to Roblox over HTTPS (or to a local test server)."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if host in {"127.0.0.1", "localhost", "::1"}:
        return True
    return parts.scheme == "https" and (host == "roblox.com" or host.endswith(".roblox.com"))


class RobloxClient:
    def __init__(
        self,
        config: Config,
        *,
        session: requests.Session | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
        should_stop: Callable[[], bool] = lambda: False,
        max_requests: int | None = None,
    ):
        self.config = config
        self.session = session or requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT, "Accept": "application/json"})
        self._sleep = sleep
        self.should_stop = should_stop
        self.max_requests = max_requests
        self.requests_made = 0
        self._limiters = {
            "friends": RateLimiter(config.friends_interval, clock),
            "users": RateLimiter(config.users_interval, clock),
            "cloud": RateLimiter(config.cloud_interval, clock),
        }
        self._cloud_profiles_ok = True

    @property
    def budget_exhausted(self) -> bool:
        return self.max_requests is not None and self.requests_made >= self.max_requests

    # ------------------------------------------------------------------ core

    def _wait(self, seconds: float) -> None:
        """Sleep in short slices so a pause request takes effect quickly."""
        remaining = seconds
        while remaining > 0:
            if self.should_stop():
                raise Interrupted("pause requested")
            step = min(remaining, 0.5)
            self._sleep(step)
            remaining -= step

    def _backoff(self, attempt: int) -> float:
        ceiling = min(self.config.backoff_max, self.config.backoff_base * (2**attempt))
        return ceiling * random.uniform(0.5, 1.0)

    def _request(
        self,
        method: str,
        url: str,
        *,
        bucket: str,
        authenticated: bool = False,
        params: dict[str, Any] | None = None,
        json_body: Any = None,
    ) -> Any:
        headers: dict[str, str] = {}
        if authenticated:
            if not self.config.api_key:
                raise AuthError("No API key configured. Set ROBLOX_API_KEY (see collector/README.md).")
            if not _is_key_safe_host(url):
                raise AuthError(f"Refusing to send the API key to non-Roblox host: {urlsplit(url).netloc}")
            headers["x-api-key"] = self.config.api_key

        limiter = self._limiters[bucket]
        path = urlsplit(url).path
        failures = 0
        rate_limit_waits = 0

        while True:
            if self.should_stop():
                raise Interrupted("pause requested")
            self._wait(limiter.delay())

            self.requests_made += 1
            limiter.mark_request()
            try:
                # allow_redirects=False: requests would forward x-api-key to a redirect target.
                response = self.session.request(
                    method,
                    url,
                    params=params,
                    json=json_body,
                    headers=headers,
                    timeout=self.config.timeout,
                    allow_redirects=False,
                )
            except (requests.Timeout, requests.ConnectionError) as exc:
                failures += 1
                if failures > self.config.max_retries:
                    raise TemporaryError(f"network error on {path}: {type(exc).__name__}") from exc
                delay = self._backoff(failures)
                log.warning("%s on %s; retrying in %.1fs", type(exc).__name__, path, delay)
                self._wait(delay)
                continue

            status = response.status_code
            remaining = _header_seconds(response, "x-ratelimit-remaining")
            reset = _header_seconds(response, "x-ratelimit-reset")
            if remaining == 0 and reset:
                limiter.block_for(reset)

            if 200 <= status < 300:
                try:
                    return response.json()
                except ValueError as exc:
                    failures += 1
                    if failures > self.config.max_retries:
                        raise TemporaryError(f"invalid JSON from {path}", status) from exc
                    self._wait(self._backoff(failures))
                    continue

            if status == 429:
                rate_limit_waits += 1
                if rate_limit_waits > self.config.max_rate_limit_waits:
                    raise TemporaryError(f"still rate limited on {path}", status)
                delay = _header_seconds(response, "retry-after", "x-ratelimit-reset")
                if delay is None:
                    delay = self._backoff(rate_limit_waits)
                delay = min(max(delay, 1.0), 300.0)
                log.warning("Rate limited (429) on %s; waiting %.0fs", path, delay)
                limiter.block_for(delay)
                continue

            if status == 408 or status >= 500:
                failures += 1
                if failures > self.config.max_retries:
                    raise TemporaryError(f"HTTP {status} on {path}", status)
                delay = self._backoff(failures)
                log.warning("HTTP %s on %s; retrying in %.1fs", status, path, delay)
                self._wait(delay)
                continue

            message = _error_message(response)
            if status == 401:
                raise AuthError(f"Unauthorized (401) on {path}: {message}", status)
            if status == 403:
                raise AccessDeniedError(f"Forbidden (403) on {path}: {message}", status)
            if status == 404 or (status == 400 and _is_invalid_user(response)):
                raise NotFoundError(f"HTTP {status} on {path}: {message}", status)
            raise RobloxAPIError(f"Unexpected HTTP {status} on {path}: {message}", status)

    # -------------------------------------------------------------- endpoints

    def resolve_usernames(self, usernames: Iterable[str]) -> dict[str, UserProfile]:
        """Map lower-cased requested usernames to profiles. Unknown names are omitted."""
        names = list(dict.fromkeys(usernames))
        found: dict[str, UserProfile] = {}
        for start in range(0, len(names), 100):
            body = self._request(
                "POST",
                f"{self.config.users_base_url}/v1/usernames/users",
                bucket="users",
                json_body={"usernames": names[start : start + 100], "excludeBannedUsers": False},
            )
            for item in _data_list(body, "usernames/users"):
                requested = str(item.get("requestedUsername") or item.get("name", "")).lower()
                found[requested] = _profile(item)
        return found

    def get_profiles(self, user_ids: Iterable[int]) -> dict[int, UserProfile]:
        """Profiles for the given IDs; deleted or unknown IDs are omitted.

        Uses the official Open Cloud endpoint when an API key is available and
        falls back to the public batch endpoint if the key may not read users.
        """
        ids = list(dict.fromkeys(user_ids))
        profiles: dict[int, UserProfile] = {}
        pending = ids

        if self.config.api_key and self._cloud_profiles_ok:
            pending = []
            for index, user_id in enumerate(ids):
                try:
                    body = self._request(
                        "GET",
                        f"{self.config.cloud_base_url}/cloud/v2/users/{user_id}",
                        bucket="cloud",
                        authenticated=True,
                    )
                except NotFoundError:
                    continue
                except (AuthError, AccessDeniedError) as exc:
                    log.info("Open Cloud user lookup unavailable (%s); using public endpoint", exc.status)
                    self._cloud_profiles_ok = False
                    pending = ids[index:]
                    break
                profiles[user_id] = _profile(body, fallback_id=user_id)

        for start in range(0, len(pending), 100):
            body = self._request(
                "POST",
                f"{self.config.users_base_url}/v1/users",
                bucket="users",
                json_body={"userIds": pending[start : start + 100], "excludeBannedUsers": False},
            )
            for item in _data_list(body, "users"):
                profile = _profile(item)
                profiles[profile.user_id] = profile
        return profiles

    def get_friend_ids(self, user_id: int) -> list[int]:
        """Return every friend ID of ``user_id`` (all pages, de-duplicated).

        Roblox reports hidden friends with non-positive IDs; those are skipped.
        An unexpected response shape raises instead of looking like "no friends",
        which would otherwise delete stored connections.
        """
        friends: dict[int, None] = {}
        cursor = ""
        seen_cursors: set[str] = set()
        for _ in range(MAX_FRIEND_PAGES):
            params: dict[str, Any] = {"limit": self.config.page_size}
            if cursor:
                params["cursor"] = cursor
            body = self._request(
                "GET",
                f"{self.config.friends_base_url}/v1/users/{user_id}/friends/find",
                bucket="friends",
                authenticated=True,
                params=params,
            )
            if not isinstance(body, dict) or not isinstance(body.get("PageItems"), list):
                raise RobloxAPIError("Unexpected friends response (no PageItems list); the API may have changed")
            for item in body["PageItems"]:
                friend_id = item.get("id") if isinstance(item, dict) else None
                if isinstance(friend_id, int) and friend_id > 0 and friend_id != user_id:
                    friends[friend_id] = None
            cursor = body.get("NextCursor") or ""
            if not cursor:
                return list(friends)
            if cursor in seen_cursors:
                raise RobloxAPIError("Friends pagination returned a repeated cursor")
            seen_cursors.add(cursor)
        raise RobloxAPIError(f"Friends pagination exceeded {MAX_FRIEND_PAGES} pages")


def _data_list(body: Any, endpoint: str) -> list[dict[str, Any]]:
    if not isinstance(body, dict) or not isinstance(body.get("data"), list):
        raise RobloxAPIError(f"Unexpected response from {endpoint} (no data list)")
    return [item for item in body["data"] if isinstance(item, dict)]


def _profile(item: dict[str, Any], fallback_id: int | None = None) -> UserProfile:
    raw_id = item.get("id", fallback_id)
    try:
        user_id = int(raw_id)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise RobloxAPIError("Unexpected user object without a numeric id") from exc
    name = str(item.get("name") or f"user_{user_id}")
    return UserProfile(user_id, name, str(item.get("displayName") or name))
