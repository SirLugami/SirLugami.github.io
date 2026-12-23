"""Console and file logging with secrets redacted from every line."""

from __future__ import annotations

import logging
import re
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

ROOT = "rsg"
REDACTED = "[REDACTED]"

_secrets: set[str] = set()
# Backstop for header or JSON dumps that mention the key without it being registered.
_KEY_FIELD = re.compile(r"""((?:x-api-key|apiKey)["']?\s*[:=]\s*["']?)(?!\[REDACTED\])[^\s"',}]+""", re.IGNORECASE)


def register_secret(value: str | None) -> None:
    if value:
        _secrets.add(value)


def redact(text: str) -> str:
    for secret in sorted(_secrets, key=len, reverse=True):
        text = text.replace(secret, REDACTED)
    return _KEY_FIELD.sub(rf"\1{REDACTED}", text)


class RedactingFormatter(logging.Formatter):
    """Redacts the finished line, so tracebacks are covered too."""

    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))


def setup_logging(log_file: Path | None, *, verbose: bool = False) -> logging.Logger:
    close_logging()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")  # old Windows code pages

    logger = logging.getLogger(ROOT)
    logger.setLevel(logging.DEBUG)
    logger.propagate = False

    console = logging.StreamHandler(sys.stdout)
    console.setLevel(logging.DEBUG if verbose else logging.INFO)
    console.setFormatter(RedactingFormatter("[%(levelname)s] %(message)s"))
    logger.addHandler(console)

    if log_file is not None:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        file_handler = RotatingFileHandler(log_file, maxBytes=2_000_000, backupCount=3, encoding="utf-8")
        file_handler.setLevel(logging.DEBUG)
        file_handler.setFormatter(RedactingFormatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
        logger.addHandler(file_handler)

    # urllib3 debug output can include request details.
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    return logger


def close_logging() -> None:
    """Detach and close handlers (Windows cannot delete an open log file)."""
    logger = logging.getLogger(ROOT)
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        handler.close()
    logger.setLevel(logging.NOTSET)
    logger.propagate = True
