"""Centralized exception types and global exception handling."""

from __future__ import annotations

import logging
import sys
import threading
from collections.abc import Callable
from types import TracebackType

logger = logging.getLogger(__name__)


class UnstuckError(Exception):
    """Base class for all expected application errors."""

    user_message: str = "Something went wrong inside Unstuck."

    def __init__(self, message: str, *, user_message: str | None = None) -> None:
        super().__init__(message)
        if user_message is not None:
            self.user_message = user_message


class ConfigError(UnstuckError):
    user_message = "Unstuck's configuration is invalid. Check your .env file."


class DatabaseError(UnstuckError):
    user_message = "Unstuck could not access its local database."


# Signature: (exc_type, exc_value, traceback) -> None
ErrorNotifier = Callable[[type[BaseException], BaseException, TracebackType | None], None]


def install_exception_hooks(notifier: ErrorNotifier | None = None) -> None:
    """Route uncaught exceptions (main thread and worker threads) to the log.

    ``notifier`` is an optional callback (e.g. a UI dialog) invoked after logging.
    KeyboardInterrupt is passed through to the default handler.
    """

    def _handle(
        exc_type: type[BaseException],
        exc_value: BaseException,
        tb: TracebackType | None,
    ) -> None:
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, tb)
            return
        logger.critical("Uncaught exception", exc_info=(exc_type, exc_value, tb))
        if notifier is not None:
            try:
                notifier(exc_type, exc_value, tb)
            except Exception:  # never let the error handler itself crash
                logger.exception("Error notifier failed")

    def _thread_handle(args: threading.ExceptHookArgs) -> None:
        if args.exc_value is None:
            return
        _handle(args.exc_type, args.exc_value, args.exc_traceback)

    sys.excepthook = _handle
    threading.excepthook = _thread_handle
