"""Run blocking work (I/O, network probes) off the UI thread and deliver results back to it."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal, Slot

logger = logging.getLogger(__name__)


class _Relay(QObject):
    """Lives on the UI thread; receives the worker's result through a queued signal."""

    done = Signal(object)
    failed = Signal(object)
    progress = Signal(object)

    def __init__(
        self,
        on_done: Callable[[Any], None],
        on_error: Callable[[Exception], None] | None,
        receiver: QObject | None,
        on_progress: Callable[[Any], None] | None = None,
    ) -> None:
        super().__init__()
        self._on_done = on_done
        self._on_error = on_error
        self._on_progress = on_progress
        self._alive = True
        if receiver is not None:
            receiver.destroyed.connect(self._receiver_gone)
        self.done.connect(self._deliver_done)
        self.failed.connect(self._deliver_failed)
        self.progress.connect(self._deliver_progress)

    @Slot()
    def _receiver_gone(self) -> None:
        self._alive = False

    @Slot(object)
    def _deliver_done(self, value: Any) -> None:
        _pending.discard(self)
        if self._alive:
            self._on_done(value)

    @Slot(object)
    def _deliver_progress(self, value: Any) -> None:
        if self._alive and self._on_progress is not None:
            self._on_progress(value)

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
            self._emit(self._relay.failed, exc)
        else:
            self._emit(self._relay.done, result)

    @staticmethod
    def _emit(signal, value: Any) -> None:  # noqa: ANN001
        try:
            signal.emit(value)
        except RuntimeError:  # the UI was closed while the task ran: nobody to tell
            logger.debug("Background result dropped: the receiver is gone")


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


def run_with_progress(
    fn: Callable[[Callable[[Any], None]], Any],
    on_progress: Callable[[Any], None],
    on_done: Callable[[Any], None],
    on_error: Callable[[Exception], None] | None = None,
    *,
    receiver: QObject | None = None,
) -> None:
    """Like ``run_in_background``, but ``fn`` receives a thread-safe ``report(value)`` callback
    whose values are delivered to ``on_progress`` on the UI thread."""
    relay = _Relay(on_done, on_error, receiver, on_progress)
    _pending.add(relay)
    QThreadPool.globalInstance().start(_Task(lambda: fn(lambda value: _Task._emit(relay.progress, value)), relay))


def run_in_thread(
    fn: Callable[[], Any],
    on_done: Callable[[Any], None],
    on_error: Callable[[Exception], None] | None = None,
    *,
    receiver: QObject | None = None,
    name: str = "unstuck-worker",
) -> threading.Thread:
    """Like ``run_in_background``, but ``fn`` runs on its own daemon thread, NOT the shared Qt pool.

    For long, network-bound work (a background Gemini investigation may take 30 s) that must not hold one of
    the few pool workers the UI's short jobs need. Results still reach the UI thread through the same relay;
    if ``receiver`` is destroyed first they are dropped, and a result that arrives after the app is gone is
    dropped too (``_Task._emit``). Daemon, like ``RulesJob``: it never keeps the app from quitting, and Qt
    does not wait for it on exit. Must be called from the UI thread."""
    relay = _Relay(on_done, on_error, receiver)
    _pending.add(relay)
    thread = threading.Thread(target=_Task(fn, relay).run, name=name, daemon=True)
    thread.start()
    return thread
