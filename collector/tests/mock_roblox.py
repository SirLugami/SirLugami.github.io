"""A tiny local stand-in for the Roblox endpoints the collector uses.

It follows the documented request and response shapes so the collector can be
tested end to end without network access or a real key.
"""

from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable
from urllib.parse import parse_qs, urlsplit

API_KEY = "test-api-key-SECRET-123"


@dataclass
class Failure:
    """Applied once to the next request whose path contains ``path_part``."""

    path_part: str
    status: int  # 0: only delay, then answer normally
    headers: dict[str, str] = field(default_factory=dict)
    delay: float = 0.0
    message: str = "injected"


class _QuietServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request: Any, client_address: Any) -> None:
        """Clients that time out on purpose close the socket early; that is fine."""


class MockRoblox:
    def __init__(self) -> None:
        self.users: dict[int, tuple[str, str]] = {}  # deleted accounts are absent
        self.friends: dict[int, set[int]] = {}
        self.hidden_entries: dict[int, int] = {}
        self.key_owner = 1000
        self.key_scopes = [{"name": "friend", "operations": ["read"]}]
        self.key_enabled = True
        self.key_expired = False
        self.user_status: dict[int, int] = {}  # Get User answers with this status
        self.expired_cursors: set[str] = set()
        self.failures: list[Failure] = []
        self.hooks: list[Callable[[str], None]] = []  # called with each request path
        self.extra_headers: dict[str, str] = {}
        self.requests: list[tuple[str, str, dict[str, str]]] = []
        self.server = _QuietServer(("127.0.0.1", 0), _handler(self))
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()

    def add_user(self, user_id: int, name: str, display: str | None = None) -> None:
        self.users[user_id] = (name, display or name)
        self.friends.setdefault(user_id, set())

    def befriend(self, a: int, b: int) -> None:
        self.friends.setdefault(a, set()).add(b)
        self.friends.setdefault(b, set()).add(a)

    def unfriend(self, a: int, b: int) -> None:
        self.friends[a].discard(b)
        self.friends[b].discard(a)

    def paths(self, part: str = "") -> list[str]:
        return [path for _, path, _ in self.requests if part in path]

    def friend_page_requests(self) -> list[str | None]:
        """The cursor of every friends/find request, in order."""
        return [parse_qs(urlsplit(p).query).get("cursor", [None])[0] for p in self.paths("/friends/find")]

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def _handler(mock: MockRoblox) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args: Any) -> None:
            pass

        def _send(self, status: int, body: Any, headers: dict[str, str] | None = None) -> None:
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            for key, value in {**mock.extra_headers, **(headers or {})}.items():
                self.send_header(key, value)
            self.end_headers()
            self.wfile.write(data)

        def _intercept(self) -> bool:
            mock.requests.append((self.command, self.path, {k.lower(): v for k, v in self.headers.items()}))
            for hook in mock.hooks:
                hook(self.path)
            for failure in mock.failures:
                if failure.path_part in self.path:
                    mock.failures.remove(failure)
                    time.sleep(failure.delay)
                    if failure.status == 0:
                        return False
                    body = {"errors": [{"code": 0, "message": failure.message}]}
                    self._send(failure.status, body, failure.headers)
                    return True
            return False

        def do_POST(self) -> None:  # noqa: N802
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            if self._intercept():
                return
            if self.path == "/api-keys/v1/introspect":
                if body.get("apiKey") != API_KEY:
                    return self._send(401, {"errors": [{"code": 0, "message": "Invalid API key"}]})
                return self._send(
                    200,
                    {
                        "name": "test key",
                        "authorizedUserId": mock.key_owner,
                        "scopes": mock.key_scopes,
                        "enabled": mock.key_enabled,
                        "expired": mock.key_expired,
                        "expirationTimeUtc": None,
                    },
                )
            self._send(404, {"errors": [{"message": "NotFound"}]})

        def do_GET(self) -> None:  # noqa: N802
            if self._intercept():
                return
            if self.headers.get("x-api-key") != API_KEY:
                return self._send(401, {"errors": [{"code": 0, "message": "Authorization has been denied"}]})
            parts = urlsplit(self.path)
            if user := re.fullmatch(r"/cloud/v2/users/(\d+)", parts.path):
                return self._get_user(int(user.group(1)))
            if friends := re.fullmatch(r"/v1/users/(\d+)/friends/find", parts.path):
                return self._find_friends(int(friends.group(1)), parse_qs(parts.query))
            self._send(404, {"errors": [{"message": "NotFound"}]})

        def _get_user(self, user_id: int) -> None:
            if user_id in mock.user_status:
                return self._send(mock.user_status[user_id], {"code": "ERROR", "message": "nope"})
            if user_id not in mock.users:
                return self._send(404, {"code": "NOT_FOUND", "message": "The user does not exist."})
            name, display = mock.users[user_id]
            self._send(200, {"path": f"users/{user_id}", "id": str(user_id), "name": name, "displayName": display})

        def _find_friends(self, user_id: int, query: dict[str, list[str]]) -> None:
            if user_id not in mock.users:
                return self._send(400, {"errors": [{"code": 1, "message": "The target user is invalid"}]})
            limit = int(query.get("limit", ["50"])[0])
            cursor = query.get("cursor", [None])[0]
            expired = cursor in mock.expired_cursors  # one-shot: newly issued cursors work
            mock.expired_cursors.discard(cursor)
            if expired or (cursor is not None and not cursor.startswith("pos-")):
                return self._send(400, {"errors": [{"code": 6, "message": "Invalid parameters"}]})
            offset = int(cursor.removeprefix("pos-")) if cursor else 0
            items = [{"id": i, "hasVerifiedBadge": False} for i in sorted(mock.friends.get(user_id, set()))]
            items += [{"id": -1, "hasVerifiedBadge": False}] * mock.hidden_entries.get(user_id, 0)
            more = offset + limit < len(items)
            self._send(
                200,
                {
                    "PreviousCursor": None,
                    "PageItems": items[offset : offset + limit],
                    "NextCursor": f"pos-{offset + limit}" if more else None,
                    "HasMore": more,
                },
            )

    return Handler
