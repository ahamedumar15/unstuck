"""Application orchestrator.

Builds the application context (settings, logging, database, event bus, repositories)
and owns application-wide state changes such as saving preferences. Later phases add the
diagnose → preview → approve → execute → verify → ticket workflow here.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app import __version__
from app.config import USER_EDITABLE_FIELDS, Settings, load_settings
from app.core.data_source import DeviceDataSource, NotConnectedSource
from app.core.errors import ConfigError
from app.core.events import EventBus, EventNames
from app.core.health import run_health_checks
from app.core.logging_config import configure_logging
from app.core.models import AuditActor, HealthReport
from app.database.db import Database
from app.database.repositories import (
    AuditLogRepository,
    DiagnosticSessionRepository,
    FixHistoryRepository,
    PreferencesRepository,
    TicketRepository,
)

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class Repositories:
    audit: AuditLogRepository
    preferences: PreferencesRepository
    sessions: DiagnosticSessionRepository
    fixes: FixHistoryRepository
    tickets: TicketRepository

    @classmethod
    def for_db(cls, db: Database) -> Repositories:
        return cls(
            audit=AuditLogRepository(db),
            preferences=PreferencesRepository(db),
            sessions=DiagnosticSessionRepository(db),
            fixes=FixHistoryRepository(db),
            tickets=TicketRepository(db),
        )


@dataclass(slots=True)
class AppContext:
    settings: Settings
    """Effective settings: environment/.env with saved user preferences applied."""
    base_settings: Settings
    """Settings from the environment only (before user preferences)."""
    db: Database
    events: EventBus
    repos: Repositories
    log_file: Path
    _live_source: DeviceDataSource | None = field(default=None)

    @property
    def audit(self) -> AuditLogRepository:
        return self.repos.audit

    @property
    def data_source(self) -> DeviceDataSource:
        """Device data for the UI: demo data in demo mode, otherwise live (Phase 2) or not connected."""
        if self.settings.demo_mode:
            from app.demo.data import DemoDeviceSource

            return DemoDeviceSource()
        return self._live_source or NotConnectedSource()

    def health_check(self) -> HealthReport:
        report = run_health_checks(self.settings, self.db)
        self.audit.append(
            "health.checked",
            f"Health check: {report.overall.value}",
            details={c.name: c.state.value for c in report.checks},
        )
        self.events.publish(EventNames.HEALTH_CHECKED, report=report)
        return report

    def update_preferences(self, changes: Mapping[str, Any]) -> Settings:
        """Validate, persist and apply user preference changes. Raises ConfigError if invalid."""
        unknown = set(changes) - USER_EDITABLE_FIELDS
        if unknown:
            raise ConfigError(f"not user-editable: {sorted(unknown)}")
        new_settings = self.settings.with_preferences(changes)
        changed = {
            k: getattr(new_settings, k)
            for k in changes
            if getattr(new_settings, k) != getattr(self.settings, k)
        }
        if not changed:
            return self.settings
        serialized = {k: (v.value if hasattr(v, "value") else v) for k, v in changed.items()}
        self.repos.preferences.set_many(serialized)
        self.settings = new_settings
        self.audit.append(
            "settings.changed",
            "Settings updated: " + ", ".join(sorted(changed)),
            actor=AuditActor.USER,
            details=serialized,
        )
        self.events.publish(EventNames.SETTINGS_CHANGED, changed=sorted(changed))
        return new_settings

    def shutdown(self) -> None:
        self.events.publish(EventNames.APP_STOPPING)
        self.audit.append("app.stopped", "Unstuck stopped")
        logger.info("Unstuck stopped")


def _apply_saved_preferences(base: Settings, repos: Repositories) -> Settings:
    saved = repos.preferences.get_all()
    try:
        return base.with_preferences(saved)
    except ConfigError:
        # A corrupt/outdated preference must not stop the app from starting.
        logger.warning("Ignoring invalid saved preferences", exc_info=True)
        return base


def bootstrap(settings: Settings | None = None, *, console_logging: bool = True) -> AppContext:
    """Create the application context. Raises ConfigError / DatabaseError on fatal problems."""
    base = settings or load_settings()
    log_file = configure_logging(base.log_dir, base.log_level, secrets=base.secret_values(), console=console_logging)

    db = Database(base.database_path)
    db.initialize()
    repos = Repositories.for_db(db)
    effective = _apply_saved_preferences(base, repos)

    logger.info(
        "Starting Unstuck",
        extra={
            "context": {
                "version": __version__,
                "language": effective.language.value,
                "ai_provider": effective.ai_provider.value,
                "demo_mode": effective.demo_mode,
                "offline_mode": effective.offline_mode,
                "gemini": effective.gemini_available,
                "ollama": effective.ollama_available,
            }
        },
    )

    ctx = AppContext(
        settings=effective,
        base_settings=base,
        db=db,
        events=EventBus(),
        repos=repos,
        log_file=log_file,
    )
    ctx.audit.append("app.started", f"Unstuck {__version__} started", details={"demo_mode": effective.demo_mode})
    ctx.events.publish(EventNames.APP_STARTED)
    return ctx
