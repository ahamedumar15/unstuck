"""Application orchestrator.

Phase 0: builds the application context (settings, logging, database, event bus,
audit log) in a well-defined order. Later phases add the diagnose → preview →
approve → execute → verify → ticket workflow here.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from app import __version__
from app.config import Settings, load_settings
from app.core.events import EventBus, EventNames
from app.core.health import run_health_checks
from app.core.logging_config import configure_logging
from app.core.models import HealthReport
from app.database.db import Database
from app.database.repositories import AuditLogRepository

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class AppContext:
    settings: Settings
    db: Database
    events: EventBus
    audit: AuditLogRepository
    log_file: Path

    def health_check(self) -> HealthReport:
        report = run_health_checks(self.settings, self.db)
        self.audit.append(
            "health.checked",
            f"Health check: {report.overall.value}",
            details={c.name: c.state.value for c in report.checks},
        )
        self.events.publish(EventNames.HEALTH_CHECKED, report=report)
        return report

    def shutdown(self) -> None:
        self.events.publish(EventNames.APP_STOPPING)
        self.audit.append("app.stopped", "Unstuck stopped")
        logger.info("Unstuck stopped")


def bootstrap(settings: Settings | None = None, *, console_logging: bool = True) -> AppContext:
    """Create the application context. Raises ConfigError / DatabaseError on fatal problems."""
    settings = settings or load_settings()
    log_file = configure_logging(
        settings.log_dir, settings.log_level, secrets=settings.secret_values(), console=console_logging
    )
    logger.info(
        "Starting Unstuck",
        extra={
            "context": {
                "version": __version__,
                "language": settings.language.value,
                "demo_mode": settings.demo_mode,
                "offline_mode": settings.offline_mode,
                "gemini": settings.gemini_available,
                "ollama": settings.ollama_available,
            }
        },
    )

    db = Database(settings.database_path)
    db.initialize()

    ctx = AppContext(
        settings=settings,
        db=db,
        events=EventBus(),
        audit=AuditLogRepository(db),
        log_file=log_file,
    )
    ctx.audit.append("app.started", f"Unstuck {__version__} started", details={"demo_mode": settings.demo_mode})
    ctx.events.publish(EventNames.APP_STARTED)
    return ctx
