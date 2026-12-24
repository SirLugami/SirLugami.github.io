"""Paths and settings, read from environment variables.

The API key comes from ``ROBLOX_API_KEY`` or a hidden prompt. The collector
never writes it anywhere.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Mapping

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DB_FILENAME = "Roblox_Social_Graph.db"

# Printable ASCII without spaces: anything else is a copy/paste accident.
_API_KEY_PATTERN = re.compile(r"[\x21-\x7e]+")


class ConfigError(Exception):
    """A setting is missing or invalid."""


@dataclass(frozen=True)
class Paths:
    data_dir: Path

    @property
    def database(self) -> Path:
        return self.data_dir / DB_FILENAME

    @property
    def exports_dir(self) -> Path:
        return self.data_dir / "exports"

    @property
    def export_file(self) -> Path:
        return self.exports_dir / "social_graph.json"

    @property
    def backups_dir(self) -> Path:
        return self.data_dir / "backups"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def log_file(self) -> Path:
        return self.logs_dir / "collector.log"

    @property
    def lock_file(self) -> Path:
        return self.data_dir / "collector.lock"

    def create(self) -> None:
        for folder in (self.data_dir, self.exports_dir, self.backups_dir, self.logs_dir):
            folder.mkdir(parents=True, exist_ok=True)


@dataclass(frozen=True)
class Settings:
    """Runtime settings. ``api_key`` is left out of ``repr`` so it is never logged."""

    paths: Paths
    api_key: str | None = field(default=None, repr=False)
    owner_id: int | None = None

    friends_url: str = "https://friends.roblox.com"
    apis_url: str = "https://apis.roblox.com"

    connect_timeout: float = 10.0
    read_timeout: float = 30.0
    max_retries: int = 5
    max_rate_limit_waits: int = 10
    backoff_base: float = 1.0
    backoff_max: float = 60.0
    # Minimum seconds between requests. Documented limits with an API key are
    # 100/minute for friends/find and 1000/minute for Get User.
    friends_interval: float = 0.75
    users_interval: float = 0.1
    page_size: int = 50  # friends/find returns nothing for limits above 50

    profile_refresh_days: float = 7.0
    resume_window_seconds: float = 3600.0

    def with_overrides(self, **changes: object) -> "Settings":
        return replace(self, **{k: v for k, v in changes.items() if v is not None})


def parse_user_id(raw: object, name: str = "user ID") -> int:
    text = str(raw).strip()
    if not (text.isascii() and text.isdigit()) or int(text) <= 0:
        raise ConfigError(f"{name} must be a positive number, got {text!r}")
    return int(text)


def check_api_key(key: str) -> str:
    key = key.strip()
    if not key:
        raise ConfigError("The API key is empty")
    if not _API_KEY_PATTERN.fullmatch(key):
        # Never echo the value: this message goes to the screen and the log.
        raise ConfigError("The API key contains spaces or unusual characters. Copy it again.")
    return key


def load_settings(env: Mapping[str, str] | None = None, root: Path = PROJECT_ROOT) -> Settings:
    merged = dict(os.environ if env is None else env)

    def number(name: str, kind: type = float, minimum: float = 0.0):
        raw = merged.get(name)
        if raw in (None, ""):
            return None
        try:
            value = kind(raw)
        except ValueError:
            raise ConfigError(f"{name} must be a number, got {raw!r}") from None
        if value < minimum:
            raise ConfigError(f"{name} must be at least {minimum}")
        return value

    key = merged.get("ROBLOX_API_KEY", "").strip() or None

    owner = merged.get("ROBLOX_OWNER_ID", "").strip()
    data_dir = merged.get("RSG_DATA_DIR", "").strip()
    data_path = Path(data_dir).expanduser().resolve() if data_dir else root / "data"
    if data_path.resolve().is_relative_to((root / "website").resolve()):
        raise ConfigError("RSG_DATA_DIR must not be inside website/: that folder gets published")

    return Settings(paths=Paths(data_path)).with_overrides(
        api_key=key,
        owner_id=parse_user_id(owner, "ROBLOX_OWNER_ID") if owner else None,
        friends_url=merged.get("RSG_FRIENDS_URL") or None,
        apis_url=merged.get("RSG_APIS_URL") or None,
        connect_timeout=number("RSG_CONNECT_TIMEOUT", minimum=0.1),
        read_timeout=number("RSG_READ_TIMEOUT", minimum=0.1),
        max_retries=number("RSG_MAX_RETRIES", int),
        backoff_base=number("RSG_BACKOFF_BASE"),
        friends_interval=number("RSG_FRIENDS_INTERVAL"),
        users_interval=number("RSG_USERS_INTERVAL"),
    )
