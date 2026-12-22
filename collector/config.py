"""Collector configuration.

Priority (lowest to highest): built-in defaults, a local ``.env`` file in the
repository root, environment variables, command-line flags.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Mapping

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = PROJECT_ROOT / "database" / "graph.db"
DEFAULT_ENV_FILE = PROJECT_ROOT / ".env"
EXPORTS_DIR = PROJECT_ROOT / "exports"
DEFAULT_EXPORT_PATH = EXPORTS_DIR / "graph.json"
PUBLIC_EXPORT_PATH = PROJECT_ROOT / "website" / "public" / "data" / "graph.json"

DEFAULT_DEPTH = 3
MAX_DEPTH = 5
DEFAULT_REFRESH_AFTER_DAYS = 7.0


@dataclass(frozen=True)
class Config:
    """Runtime settings. ``api_key`` is excluded from ``repr`` so it is never logged."""

    api_key: str | None = field(default=None, repr=False)
    database_path: Path = DEFAULT_DB_PATH

    users_base_url: str = "https://users.roblox.com"
    friends_base_url: str = "https://friends.roblox.com"
    cloud_base_url: str = "https://apis.roblox.com"

    # Minimum seconds between requests. The documented limit for the friends
    # endpoint with an API key is 100/minute; 0.75s keeps us at 80/minute.
    friends_interval: float = 0.75
    users_interval: float = 2.0
    cloud_interval: float = 0.25

    timeout: float = 15.0
    max_retries: int = 5
    backoff_base: float = 1.0
    backoff_max: float = 60.0
    max_rate_limit_waits: int = 10
    page_size: int = 50  # /friends/find returns nothing for limits above 50

    def with_overrides(self, **changes: object) -> "Config":
        return replace(self, **{k: v for k, v in changes.items() if v is not None})


def read_env_file(path: Path) -> dict[str, str]:
    """Parse a minimal ``KEY=VALUE`` file. Missing files yield an empty dict."""
    values: dict[str, str] = {}
    if not path.is_file():
        return values
    for raw in path.read_text(encoding="utf-8-sig").splitlines():  # tolerate a BOM
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip().removeprefix("export ").strip()] = value.strip().strip("'\"")
    return values


def load_config(env: Mapping[str, str] | None = None, env_file: Path | None = None) -> Config:
    env = os.environ if env is None else env
    merged = {**read_env_file(env_file or DEFAULT_ENV_FILE), **env}

    def number(name: str) -> float | None:
        raw = merged.get(name)
        return float(raw) if raw not in (None, "") else None

    db = merged.get("RSG_DATABASE")
    return Config().with_overrides(
        api_key=merged.get("ROBLOX_API_KEY") or None,
        database_path=Path(db).expanduser() if db else None,
        users_base_url=merged.get("RSG_USERS_URL") or None,
        friends_base_url=merged.get("RSG_FRIENDS_URL") or None,
        cloud_base_url=merged.get("RSG_CLOUD_URL") or None,
        friends_interval=number("RSG_FRIENDS_INTERVAL"),
        users_interval=number("RSG_USERS_INTERVAL"),
        cloud_interval=number("RSG_CLOUD_INTERVAL"),
        backoff_base=number("RSG_BACKOFF_BASE"),
    )
