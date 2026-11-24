"""Run blocking work (I/O, network probes) off the UI thread and deliver results back to it."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot

logger = logging.getLogger(__name__)


class _Relay(QObject):
    """Lives on the UI thread; receives the worker's result through a queued signal."""

    done = Signal(object)
    failed = Signal(object)

    def __init__(
        self,
        on_done: Callable[[Any], None],
        on_error: Callable[[Exception], None] | None,
        receiver: QObject | None,
    ) -> None:
        super().__init__()
        self._on_done = on_done
        self._on_error = on_error
        self._alive = True
        if receiver is not None:
            receiver.destroyed.connect(self._receiver_gone)
        self.done.connect(self._deliver_done)
        self.failed.connect(self._deliver_failed)

    @Slot()
    def _receiver_gone(self) -> None:
        self._alive = False

    @Slot(object)
    def _deliver_done(self, value: Any) -> None:
        _pending.discard(self)
        if self._alive:
            self._on_done(value)

    @Slot(object)
    def _deliver_failed(self, exc: Exception) -> None:
        _pending.discard(self)
        if self._alive and self._on_error is not None:
            self._on_error(exc)


class _Task(QRunnable):
    def __init__(self, fn: Callable[[], Any], relay: _Relay) -> None:
        super().__init__()
        self._fn = fn
        self._relay = relay

    def run(self) -> None:
        try:
            result = self._fn()
        except Exception as exc:  # surfaced to the UI as an error state
            logger.exception("Background task failed")
            self._relay.failed.emit(exc)
        else:
            self._relay.done.emit(result)


_pending: set[_Relay] = set()  # keeps relays alive until delivery


def run_in_background(
    fn: Callable[[], Any],
    on_done: Callable[[Any], None],
    on_error: Callable[[Exception], None] | None = None,
    *,
    receiver: QObject | None = None,
) -> None:
    """Run ``fn`` on the global thread pool; callbacks run on the UI thread.

    If ``receiver`` is destroyed first, the callbacks are skipped.
    Must be called from the UI thread.
    """
    relay = _Relay(on_done, on_error, receiver)
    _pending.add(relay)
    QThreadPool.globalInstance().start(_Task(fn, relay))
