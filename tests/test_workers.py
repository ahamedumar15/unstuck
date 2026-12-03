"""Worker helpers: results always reach the UI thread; ``run_in_thread`` keeps long work off the shared pool."""

from __future__ import annotations

import threading

import pytest
from PySide6.QtCore import QObject, QThreadPool

from app.ui.workers import run_in_background, run_in_thread

pytestmark = pytest.mark.gui


def test_run_in_thread_delivers_on_the_ui_thread(qtbot) -> None:
    ui = threading.current_thread()
    seen: dict[str, object] = {}

    def work() -> int:
        seen["worker"] = threading.current_thread()
        return 42

    def done(value: int) -> None:
        seen["value"], seen["done_on"] = value, threading.current_thread()

    thread = run_in_thread(work, done, name="unstuck-test-worker")
    qtbot.waitUntil(lambda: "value" in seen, timeout=5000)
    assert seen["value"] == 42 and seen["done_on"] is ui
    assert seen["worker"] is thread and thread.daemon and thread.name == "unstuck-test-worker"


def test_run_in_thread_reports_errors_on_the_ui_thread(qtbot) -> None:
    errors: list[tuple[Exception, threading.Thread]] = []

    def work() -> None:
        raise ValueError("boom")

    run_in_thread(work, lambda v: None, lambda exc: errors.append((exc, threading.current_thread())))
    qtbot.waitUntil(lambda: bool(errors), timeout=5000)
    exc, on = errors[0]
    assert isinstance(exc, ValueError) and on is threading.current_thread()


def test_run_in_thread_drops_results_once_the_receiver_is_gone(qtbot) -> None:
    release = threading.Event()
    delivered: list[object] = []
    receiver = QObject()
    thread = run_in_thread(lambda: release.wait(5), delivered.append, delivered.append, receiver=receiver)
    receiver.deleteLater()
    qtbot.waitUntil(lambda: _is_deleted(receiver), timeout=5000)
    release.set()
    thread.join(5)
    qtbot.wait(100)  # let any queued delivery run
    assert delivered == []


def _is_deleted(obj: QObject) -> bool:
    import shiboken6

    return not shiboken6.isValid(obj)


def test_run_in_thread_does_not_use_the_shared_pool(qtbot) -> None:
    pool = QThreadPool.globalInstance()
    old = pool.maxThreadCount()
    block, ran = threading.Event(), []
    pool.setMaxThreadCount(1)
    try:
        run_in_background(lambda: block.wait(10), lambda v: None)  # the only pool worker is now busy
        qtbot.waitUntil(lambda: pool.activeThreadCount() == 1, timeout=5000)
        run_in_thread(lambda: "investigated", ran.append)
        qtbot.waitUntil(lambda: bool(ran), timeout=5000)  # finished while the pool is still fully occupied
        assert ran == ["investigated"] and pool.activeThreadCount() == 1
    finally:
        block.set()
        pool.waitForDone(5000)
        pool.setMaxThreadCount(old)
