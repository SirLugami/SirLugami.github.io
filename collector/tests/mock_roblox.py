"""A tiny local stand-in for the Roblox endpoints the collector uses.

It follows the documented request/response shapes so the collector can be
tested end to end without network access.
"""

from __future__ import annotations

import json
import re
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlsplit

API_KEY = "test-api-key-SECRET-123"


@dataclass
class Failure:
    path_part: str
    status: int
    headers: dict[str, str] = field(default_factory=dict)
    delay: float = 0.0


class _QuietServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request: Any, client_address: Any) -> None:
        """Clients that time out on purpose close the socket early; that is fine."""


class MockRoblox:
    def __init__(self) -> None:
        self.users: dict[int, tuple[str, str]] = {}
        self.friends: dict[int, set[int]] = {}
        self.hidden_entries: dict[int, int] = {}
        self.denied: set[int] = set()
        self.failures: list[Failure] = []
        self.extra_headers: dict[str, str] = {}
        self.requests: list[tuple[str, str, dict[str, str]]] = []
        self.cloud_status: int | None = None
        self.server = _QuietServer(("127.0.0.1", 0), _handler(self))
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()

    def add_user(self, user_id: int, name: str, display: str | None = None) -> None:
        self.users[user_id] = (name, display or name.title())
        self.friends.setdefault(user_id, set())

    def befriend(self, a: int, b: int) -> None:
        self.friends.setdefault(a, set()).add(b)
        self.friends.setdefault(b, set()).add(a)

    def unfriend(self, a: int, b: int) -> None:
        self.friends[a].discard(b)
        self.friends[b].discard(a)

    def friend_requests(self, user_id: int | None = None) -> int:
        pattern = re.compile(rf"/v1/users/{user_id if user_id else chr(92) + 'd+'}/friends/find")
        return sum(1 for _, path, _ in self.requests if pattern.search(path))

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
            for failure in mock.failures:
                if failure.path_part in self.path:
                    mock.failures.remove(failure)
                    time.sleep(failure.delay)
                    if failure.status == 0:  # delay only
                        return False
                    self._send(failure.status, {"errors": [{"code": 0, "message": "injected"}]}, failure.headers)
                    return True
            return False

        def _profile(self, user_id: int) -> dict[str, Any]:
            name, display = mock.users[user_id]
            return {"id": user_id, "name": name, "displayName": display, "hasVerifiedBadge": False}

        def do_POST(self) -> None:  # noqa: N802
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            if self._intercept():
                return
            if self.path == "/v1/usernames/users":
                by_name = {name.lower(): uid for uid, (name, _) in mock.users.items()}
                data = [
                    {"requestedUsername": n, **self._profile(by_name[n.lower()])}
                    for n in body["usernames"]
                    if n.lower() in by_name
                ]
                return self._send(200, {"data": data})
            if self.path == "/v1/users":
                return self._send(200, {"data": [self._profile(i) for i in body["userIds"] if i in mock.users]})
            self._send(404, {"errors": [{"message": "NotFound"}]})

        def do_GET(self) -> None:  # noqa: N802
            if self._intercept():
                return
            parts = urlsplit(self.path)
            cloud = re.fullmatch(r"/cloud/v2/users/(\d+)", parts.path)
            friends = re.fullmatch(r"/v1/users/(\d+)/friends/find", parts.path)
            if (cloud or friends) and self.headers.get("x-api-key") != API_KEY:
                return self._send(401, {"errors": [{"code": 0, "message": "Authorization has been denied"}]})
            if cloud:
                user_id = int(cloud.group(1))
                if mock.cloud_status:
                    return self._send(mock.cloud_status, {"message": "nope"})
                if user_id not in mock.users:
                    return self._send(404, {"message": "not found"})
                name, display = mock.users[user_id]
                return self._send(200, {"path": f"users/{user_id}", "id": str(user_id), "name": name, "displayName": display})
            if friends:
                user_id = int(friends.group(1))
                if user_id in mock.denied:
                    return self._send(403, {"errors": [{"code": 0, "message": "Forbidden"}]})
                if user_id not in mock.users:
                    return self._send(400, {"errors": [{"code": 1, "message": "The target user is invalid"}]})
                query = parse_qs(parts.query)
                limit = int(query.get("limit", ["50"])[0])
                offset = int(query.get("cursor", ["0"])[0])
                items = [{"id": i} for i in sorted(mock.friends[user_id])]
                items += [{"id": -1}] * mock.hidden_entries.get(user_id, 0)
                page = items[offset : offset + limit]
                nxt = str(offset + limit) if offset + limit < len(items) else None
                return self._send(200, {"PreviousCursor": None, "PageItems": page, "NextCursor": nxt})
            self._send(404, {"errors": [{"message": "NotFound"}]})

    return Handler
