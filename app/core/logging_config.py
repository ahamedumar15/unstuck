"""Structured logging: JSON lines to a rotating file, readable text to the console.

Attach structured fields with ``logger.info("msg", extra={"context": {...}})``.
Known secrets are redacted from every record before it is written.
"""

from __future__ import annotations

import json
import logging
import logging.handlers
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

LOG_FILE_NAME = "unstuck.log"
_REDACTED = "***REDACTED***"


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        context = getattr(record, "context", None)
        if isinstance(context, dict):
            payload["context"] = context
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str, ensure_ascii=False)


class SecretRedactionFilter(logging.Filter):
    """Replaces any configured secret value appearing in a log record."""

    def __init__(self, secrets: Iterable[str]) -> None:
        super().__init__()
        self._secrets = [s for s in secrets if s and len(s) >= 6]

    def _scrub(self, text: str) -> str:
        for secret in self._secrets:
            text = text.replace(secret, _REDACTED)
        return text

    def filter(self, record: logging.LogRecord) -> bool:
        if not self._secrets:
            return True
        record.msg = self._scrub(record.getMessage())
        record.args = None
        context = getattr(record, "context", None)
        if isinstance(context, dict):
            record.context = json.loads(self._scrub(json.dumps(context, default=str)))
        return True


_OWNED_ATTR = "_unstuck_owned"


def _add_owned(logger: logging.Logger, handler: logging.Handler) -> None:
    setattr(handler, _OWNED_ATTR, True)
    logger.addHandler(handler)


def shutdown_logging() -> None:
    """Remove and close only the handlers Unstuck installed (leaves others, e.g. pytest's)."""
    root = logging.getLogger()
    for handler in list(root.handlers):
        if getattr(handler, _OWNED_ATTR, False):
            root.removeHandler(handler)
            handler.close()


def configure_logging(
    log_dir: Path,
    level: str = "INFO",
    secrets: Iterable[str] = (),
    console: bool = True,
) -> Path:
    """Configure the root logger. Safe to call more than once. Returns the log file path."""
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / LOG_FILE_NAME

    shutdown_logging()
    root = logging.getLogger()
    root.setLevel(level.upper())

    redactor = SecretRedactionFilter(secrets)

    file_handler = logging.handlers.RotatingFileHandler(
        log_file, maxBytes=2_000_000, backupCount=5, encoding="utf-8"
    )
    file_handler.setFormatter(JsonFormatter())
    file_handler.addFilter(redactor)
    _add_owned(root, file_handler)

    if console:
        stream = logging.StreamHandler()
        stream.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)-8s %(name)s: %(message)s", "%H:%M:%S")
        )
        stream.addFilter(redactor)
        _add_owned(root, stream)

    # Third-party libraries are noisy at DEBUG.
    for noisy in ("httpx", "httpcore", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    return log_file
