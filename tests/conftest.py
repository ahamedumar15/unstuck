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


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    """An isolated environment: no real .env, all data under tmp_path, offline."""
    return {"UNSTUCK_DATA_DIR": str(tmp_path / "data"), "UNSTUCK_OFFLINE_MODE": "true"}


@pytest.fixture
def settings(env: dict[str, str]) -> Settings:
    return load_settings(env)


@pytest.fixture
def db(settings: Settings) -> Database:
    database = Database(settings.database_path)
    database.initialize()
    return database


@pytest.fixture
def ctx(settings: Settings) -> Iterator[AppContext]:
    context = bootstrap(settings, console_logging=False)
    yield context
    shutdown_logging()
