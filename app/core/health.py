"""Health checks: verify the runtime environment before the user relies on the app.

Each check is isolated — one failing check never prevents the others from running.
AI provider checks are marked optional: the app must work without any AI available.
"""

from __future__ import annotations

import logging
import platform
import sys
import tempfile
from collections.abc import Callable

import httpx
import psutil

from app.config import Settings
from app.core.models import HealthCheckResult, HealthReport, HealthState
from app.database.db import EXPECTED_TABLES, Database

logger = logging.getLogger(__name__)

MIN_PYTHON = (3, 11)


def check_python() -> HealthCheckResult:
    version = ".".join(map(str, sys.version_info[:3]))
    if sys.version_info[:2] >= MIN_PYTHON:
        return HealthCheckResult(name="Python runtime", state=HealthState.OK, detail=f"Python {version}")
    return HealthCheckResult(
        name="Python runtime",
        state=HealthState.ERROR,
        detail=f"Python {version} found; {MIN_PYTHON[0]}.{MIN_PYTHON[1]}+ required",
    )


def check_platform() -> HealthCheckResult:
    system = platform.system()
    if system == "Windows":
        release = platform.release()
        build = platform.version()
        return HealthCheckResult(
            name="Operating system", state=HealthState.OK, detail=f"Windows {release} (build {build})"
        )
    return HealthCheckResult(
        name="Operating system",
        state=HealthState.WARNING,
        detail=f"{system} detected — Unstuck targets Windows 10/11; fixes may be unavailable",
    )


def check_data_dir(settings: Settings) -> HealthCheckResult:
    try:
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=settings.data_dir, prefix=".probe-", delete=True):
            pass
    except OSError as exc:
        return HealthCheckResult(
            name="Data directory", state=HealthState.ERROR, detail=f"{settings.data_dir} not writable: {exc}"
        )
    return HealthCheckResult(name="Data directory", state=HealthState.OK, detail=str(settings.data_dir))


def check_database(db: Database) -> HealthCheckResult:
    try:
        version = db.current_version()
        missing = EXPECTED_TABLES - db.table_names()
    except Exception as exc:
        return HealthCheckResult(name="Local database", state=HealthState.ERROR, detail=str(exc))
    if missing:
        return HealthCheckResult(
            name="Local database",
            state=HealthState.ERROR,
            detail=f"missing tables: {', '.join(sorted(missing))}",
        )
    if version < db.latest_version:
        return HealthCheckResult(
            name="Local database",
            state=HealthState.ERROR,
            detail=f"schema v{version}, expected v{db.latest_version}",
        )
    return HealthCheckResult(
        name="Local database", state=HealthState.OK, detail=f"schema v{version} at {db.path.name}"
    )


def check_system_metrics() -> HealthCheckResult:
    try:
        cpu_count = psutil.cpu_count(logical=True)
        mem = psutil.virtual_memory()
    except Exception as exc:
        return HealthCheckResult(
            name="System metrics", state=HealthState.ERROR, detail=f"psutil cannot read metrics: {exc}"
        )
    return HealthCheckResult(
        name="System metrics",
        state=HealthState.OK,
        detail=f"{cpu_count} logical CPUs, {mem.total / 1024**3:.1f} GB RAM readable",
    )


def check_gemini(settings: Settings) -> HealthCheckResult:
    # No network call here: a key's validity is verified when the provider is first used,
    # so startup never depends on (or spends quota with) a remote API.
    name = "Gemini (optional)"
    if settings.offline_mode:
        return HealthCheckResult(name=name, state=HealthState.SKIPPED, detail="offline mode", optional=True)
    if not settings.gemini_available:
        return HealthCheckResult(
            name=name, state=HealthState.SKIPPED, detail="no GEMINI_API_KEY set", optional=True
        )
    return HealthCheckResult(
        name=name, state=HealthState.OK, detail=f"key configured, model {settings.gemini_model}", optional=True
    )


def check_ollama(
    settings: Settings, client_factory: Callable[[], httpx.Client] | None = None
) -> HealthCheckResult:
    name = "Ollama (optional)"
    if settings.offline_mode and not settings.ollama_enabled:
        return HealthCheckResult(name=name, state=HealthState.SKIPPED, detail="offline mode", optional=True)
    if not settings.ollama_enabled:
        return HealthCheckResult(name=name, state=HealthState.SKIPPED, detail="disabled", optional=True)
    factory = client_factory or (lambda: httpx.Client(timeout=1.5))
    try:
        with factory() as client:
            response = client.get(f"{settings.ollama_url}/api/tags")
            response.raise_for_status()
            models = {m.get("name", "") for m in response.json().get("models", [])}
    except (httpx.HTTPError, ValueError) as exc:
        return HealthCheckResult(
            name=name, state=HealthState.WARNING, detail=f"not reachable at {settings.ollama_url}: {exc}", optional=True
        )
    if settings.ollama_model not in models and f"{settings.ollama_model}:latest" not in models:
        return HealthCheckResult(
            name=name,
            state=HealthState.WARNING,
            detail=f"running, but model '{settings.ollama_model}' not pulled",
            optional=True,
        )
    return HealthCheckResult(
        name=name, state=HealthState.OK, detail=f"running with {settings.ollama_model}", optional=True
    )


def run_health_checks(settings: Settings, db: Database) -> HealthReport:
    checks: list[Callable[[], HealthCheckResult]] = [
        check_python,
        check_platform,
        lambda: check_data_dir(settings),
        lambda: check_database(db),
        check_system_metrics,
        lambda: check_gemini(settings),
        lambda: check_ollama(settings),
    ]
    results: list[HealthCheckResult] = []
    for check in checks:
        try:
            results.append(check())
        except Exception as exc:  # a buggy check must not hide the rest
            logger.exception("Health check crashed")
            results.append(HealthCheckResult(name="Health check", state=HealthState.ERROR, detail=str(exc)))
    report = HealthReport(checks=results)
    logger.info(
        "Health check complete",
        extra={"context": {"overall": report.overall.value, "checks": {r.name: r.state.value for r in results}}},
    )
    return report
