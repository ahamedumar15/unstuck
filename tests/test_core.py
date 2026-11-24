from __future__ import annotations

import json
import logging
from pathlib import Path

import httpx
import pytest

from app.config import load_settings
from app.core.events import EventBus
from app.core.health import check_database, check_gemini, check_ollama, run_health_checks
from app.core.logging_config import configure_logging, shutdown_logging
from app.core.models import HealthCheckResult, HealthReport, HealthState
from app.core.orchestrator import AppContext
from app.database.db import Database


# --- events -------------------------------------------------------------------

def test_event_bus_delivers_and_unsubscribes() -> None:
    bus = EventBus()
    seen: list[str] = []
    unsubscribe = bus.subscribe("a", lambda e: seen.append(e.payload["v"]))
    bus.subscribe("*", lambda e: seen.append("wild:" + e.name))
    bus.publish("a", v="1")
    unsubscribe()
    bus.publish("a", v="2")
    assert seen == ["1", "wild:a", "wild:a"]


def test_failing_handler_does_not_block_others() -> None:
    bus = EventBus()
    seen: list[int] = []

    def boom(_: object) -> None:
        raise ValueError("x")

    bus.subscribe("e", boom)
    bus.subscribe("e", lambda e: seen.append(1))
    bus.publish("e")
    assert seen == [1]


# --- health ---------------------------------------------------------------------

def _report(*states: tuple[HealthState, bool]) -> HealthReport:
    return HealthReport(
        checks=[HealthCheckResult(name=f"c{i}", state=s, detail="", optional=o) for i, (s, o) in enumerate(states)]
    )


def test_optional_errors_do_not_fail_report() -> None:
    assert _report((HealthState.OK, False), (HealthState.ERROR, True)).healthy
    assert not _report((HealthState.ERROR, False)).healthy
    assert _report((HealthState.OK, False), (HealthState.WARNING, True)).overall is HealthState.WARNING


def test_full_health_check_passes_offline(settings, db: Database) -> None:
    report = run_health_checks(settings, db)
    states = {c.name: c.state for c in report.checks}
    assert states["Local database"] is HealthState.OK
    assert states["System metrics"] is HealthState.OK
    assert states["Gemini (optional)"] is HealthState.SKIPPED
    assert report.healthy


def test_database_check_detects_uninitialized(tmp_path: Path) -> None:
    result = check_database(Database(tmp_path / "empty.db"))
    assert result.state is HealthState.ERROR


def test_gemini_check_never_calls_network() -> None:
    s = load_settings({"GEMINI_API_KEY": "abcdefgh"})
    result = check_gemini(s)
    assert result.state is HealthState.OK and result.optional


def _ollama_settings():
    return load_settings({"OLLAMA_ENABLED": "true", "OLLAMA_MODEL": "gemma3:4b"})


def _mock_client(handler):
    return lambda: httpx.Client(transport=httpx.MockTransport(handler))


def test_ollama_check_model_present() -> None:
    client = _mock_client(lambda r: httpx.Response(200, json={"models": [{"name": "gemma3:4b"}]}))
    assert check_ollama(_ollama_settings(), client).state is HealthState.OK


def test_ollama_check_model_missing() -> None:
    client = _mock_client(lambda r: httpx.Response(200, json={"models": []}))
    result = check_ollama(_ollama_settings(), client)
    assert result.state is HealthState.WARNING and "not pulled" in result.detail


def test_ollama_check_unreachable() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    result = check_ollama(_ollama_settings(), _mock_client(refuse))
    assert result.state is HealthState.WARNING and result.optional


# --- logging ------------------------------------------------------------------

def test_logs_are_json_and_secrets_redacted(tmp_path: Path) -> None:
    secret = "AIzaSECRET-1234567890"
    log_file = configure_logging(tmp_path, "INFO", secrets=[secret], console=False)
    try:
        log = logging.getLogger("test.redaction")
        log.info("key is %s", secret, extra={"context": {"k": secret, "n": 1}})
    finally:
        shutdown_logging()
    lines = log_file.read_text(encoding="utf-8").strip().splitlines()
    record = json.loads(lines[-1])
    assert secret not in log_file.read_text(encoding="utf-8")
    assert record["msg"] == "key is ***REDACTED***"
    assert record["context"] == {"k": "***REDACTED***", "n": 1}


# --- bootstrap --------------------------------------------------------------------

def test_bootstrap_initializes_db_and_audits(ctx: AppContext) -> None:
    assert ctx.settings.database_path.exists()
    report = ctx.health_check()
    assert report.healthy
    events = [e.event_type for e in ctx.audit.list_recent()]
    assert events[:2] == ["health.checked", "app.started"]


def test_check_mode_exit_code(monkeypatch: pytest.MonkeyPatch, env: dict[str, str], capsys) -> None:
    import sys
    import threading

    from app import main as main_module

    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    try:
        code = main_module.main(["--check"])
    finally:
        shutdown_logging()
    out = capsys.readouterr().out
    assert code == 0
    assert "Overall:" in out
