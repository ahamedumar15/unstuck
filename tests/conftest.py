from __future__ import annotations

import os

# Must be set before any Qt import so GUI tests run headless.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from collections.abc import Iterator
from pathlib import Path

import pytest

from app.config import Settings, load_settings
from app.core.logging_config import shutdown_logging
from app.core.orchestrator import AppContext, bootstrap
from app.database.db import Database
from app.monitoring.manager import MonitoringManager
from tests.fakes import FakeActionOps, FakeBackend, FakeSynth
from tests.fakes_autostart import FakeRunKey


@pytest.fixture(autouse=True)
def _dark_palette_after_each_test() -> Iterator[None]:
    """The active theme palette is process-wide: a test that switches to Light must not leak it."""
    yield
    from app.ui.styles.theme import DARK_PALETTE, set_active_palette

    set_active_palette(DARK_PALETTE)


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    """An isolated environment: no real .env, all data under tmp_path, offline, test endpoint."""
    return {
        "UNSTUCK_DATA_DIR": str(tmp_path / "data"),
        "UNSTUCK_OFFLINE_MODE": "true",
        "UNSTUCK_NETWORK_TEST_HOST": "test.example",
    }


@pytest.fixture
def settings(env: dict[str, str]) -> Settings:
    return load_settings(env)


@pytest.fixture
def db(settings: Settings) -> Database:
    database = Database(settings.database_path)
    database.initialize()
    return database


@pytest.fixture
def fake_backend() -> FakeBackend:
    return FakeBackend()


@pytest.fixture
def fake_action_ops(tmp_path: Path) -> FakeActionOps:
    """Action platform for app-level tests: Teams.exe (PID 10) matches FakeBackend's process."""
    temp = tmp_path / "Temp"
    temp.mkdir(exist_ok=True)
    return FakeActionOps([temp], extra={10: ["Teams.exe", 10.0, "LAPTOP\\jo", 1, True]})


@pytest.fixture
def fake_voice() -> dict:
    """Voice engines for app-level tests: tests never speak on the real laptop."""
    return {"synth": FakeSynth()}


@pytest.fixture
def fake_run_key() -> FakeRunKey:
    return FakeRunKey()


@pytest.fixture
def ctx(settings: Settings, fake_backend: FakeBackend, fake_action_ops: FakeActionOps,
        fake_voice: dict, fake_run_key: FakeRunKey) -> Iterator[AppContext]:
    """App context whose live monitoring reads mocked system data, synchronously (no threads).
    Tests advance monitoring with ``ctx.monitoring.tick()``."""
    manager = MonitoringManager(live_backend=lambda: fake_backend, threaded=False)
    manager._real_ops = fake_action_ops  # noqa: SLF001 — tests must never act on the real laptop
    context = bootstrap(settings, console_logging=False, monitoring=manager, run_key=fake_run_key)
    from app.voice.service import VoiceService

    context._voice = VoiceService(tts=fake_voice["synth"], audit=context.repos.audit)  # noqa: SLF001
    yield context
    context.verification.cancel()  # stop observations started by UI tests (they wait ~30 s)
    context.monitoring.stop()
    shutdown_logging()
