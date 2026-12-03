"""Application orchestrator.

Builds the application context (settings, logging, database, event bus, repositories)
and owns application-wide state changes such as saving preferences. Later phases add the
diagnose → preview → approve → execute → verify → ticket workflow here.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

from app import __version__
from app.agent.budget import TokenBudget
from app.config import USER_EDITABLE_FIELDS, Settings, load_settings
from app.core import autostart
from app.core.autostart import RunKey, WindowsRunKey
from app.core.data_source import DeviceDataSource
from app.core.errors import ConfigError
from app.core.events import EventBus, EventNames
from app.core.health import run_health_checks
from app.core.logging_config import configure_logging
from app.ai.context import app_names
from app.core.models import AuditActor, EvidenceSnapshot, HealthReport
from app.actions.approvals import ApprovalManager
from app.actions.executor import ActionExecutor
from app.actions.preview import ActionPreviewer
from app.metrics.productivity import Baseline, ProductivityReport
from app.verification.service import VerificationConfig, VerificationService
from app.voice.service import VoiceService
from app.tickets.service import TicketService
from app.database.db import Database
from app.diagnosis.engine import DiagnosticEngine
from app.diagnosis.schema import Diagnosis
from app.monitoring.manager import MonitoringManager
from app.database.repositories import (
    AuditLogRepository,
    DiagnosticSessionRepository,
    FixHistoryRepository,
    BaselineRepository,
    PreferencesRepository,
    ProductivityRepository,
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
    productivity: ProductivityRepository
    baselines: BaselineRepository

    @classmethod
    def for_db(cls, db: Database) -> Repositories:
        return cls(
            audit=AuditLogRepository(db),
            preferences=PreferencesRepository(db),
            sessions=DiagnosticSessionRepository(db),
            fixes=FixHistoryRepository(db),
            tickets=TicketRepository(db),
            productivity=ProductivityRepository(db),
            baselines=BaselineRepository(db),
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
    monitoring: MonitoringManager = field(default_factory=MonitoringManager)
    run_key: RunKey = field(default_factory=WindowsRunKey)
    """Where "Start with Windows" is written (tests pass a fake: they never touch the real registry)."""
    _monitoring_started: bool = field(default=False)
    _engine: DiagnosticEngine | None = field(default=None)
    _actions: ActionExecutor | None = field(default=None)
    _verification: VerificationService | None = field(default=None)
    _voice: VoiceService | None = field(default=None)
    _tickets: TicketService | None = field(default=None)
    _agent_budget: TokenBudget | None = field(default=None)
    agent_provider_factory: Callable[[Settings], Any] | None = field(default=None)
    """Builds the investigation agent's Gemini provider (None: ``GeminiProvider``; tests pass a fake client)."""
    _stopped: bool = field(default=False)

    @property
    def agent_budget(self) -> TokenBudget:
        """The investigation agent's daily token budget (one shared instance; persisted in preferences)."""
        if self._agent_budget is None:
            self._agent_budget = TokenBudget(self.repos.preferences,
                                             lambda: self.settings.agent_daily_token_budget, date.today)
        return self._agent_budget

    def agent_available(self) -> bool:
        """The Gemini investigation agent may run now: enabled, a key, online, Gemini allowed, budget left."""
        return self.settings.agent_available and not self.agent_budget.exhausted()

    def agent_provider(self) -> Any:
        """A provider for the agent's tool-calling Gemini requests (``generate_with_tools``)."""
        if self.agent_provider_factory is not None:
            return self.agent_provider_factory(self.settings)
        from app.ai.gemini import GeminiProvider

        return GeminiProvider(self.settings)

    @property
    def engine(self) -> DiagnosticEngine:
        """The diagnostic engine, reading evidence from the active monitor and current settings."""
        if self._engine is None:
            self._engine = DiagnosticEngine(lambda: self.monitoring.evidence(), lambda: self.settings,
                                            ops=self.monitoring.ops_for)
        return self._engine

    @property
    def actions(self) -> ActionExecutor:
        """Preview → approve → execute. The only path that changes anything on the system."""
        if self._actions is None:
            def evidence():  # noqa: ANN202
                return self.monitoring.evidence()

            self._actions = ActionExecutor(
                ActionPreviewer(self.monitoring.ops_for, evidence), ApprovalManager(), self.monitoring.ops_for,
                self.repos.audit, self.repos.fixes, evidence,
                before_capture=lambda preview: self.verification.capture_before(preview),
            )
        return self._actions

    @property
    def verification(self) -> VerificationService:
        """Before/after measurement and verdicts for executed fixes."""
        if self._verification is None:
            def source():  # noqa: ANN202
                service = self.monitoring.service
                return service.store if service is not None else None

            self._verification = VerificationService(
                source, self.monitoring.ops_for,
                config=lambda: VerificationConfig(window_s=float(self.settings.verification_window_s)),
                network_checks_enabled=lambda: self.settings.network_checks_enabled,
                audit=self.repos.audit, fixes=self.repos.fixes,
            )
        return self._verification

    @property
    def tickets(self) -> TicketService:
        """Evidence-backed IT tickets (local drafts; never submitted anywhere)."""
        if self._tickets is None:
            # the verification service is built lazily (and tests may replace it): hand over a getter
            self._tickets = TicketService(self.db, self.repos, lambda: self.settings,
                                          verification=lambda: self.verification)
        return self._tickets

    @property
    def voice(self) -> VoiceService:
        """Optional spoken replies (Windows voices). Nothing else depends on it."""
        if self._voice is None:
            self._voice = VoiceService(audit=self.repos.audit)
        return self._voice

    @property
    def baseline(self) -> Baseline:
        """The user's personal, manually measured baseline from Settings (never invented)."""
        minutes = self.settings.manual_baseline_minutes
        return Baseline(seconds=minutes * 60 if minutes else None,
                        interactions=self.settings.manual_baseline_interactions,
                        source="your personal baseline (Settings)" if minutes else "")

    def baseline_for(self, category: str | None) -> Baseline:
        """Baseline used to estimate time saved: the team survey's median for this issue category, else the
        team-wide survey median, else the personal baseline from Settings. Empty if none was entered."""
        try:
            survey = self.repos.baselines.resolve(category)
        except Exception:
            logger.warning("Could not read survey baselines", exc_info=True)
            survey = None
        return survey or self.baseline

    def record_productivity(self, report: ProductivityReport) -> None:
        """Audit the measured time-to-verdict; store it for real data only."""
        self.audit.append(
            "productivity.measured",
            f"Verified result after {report.seconds_to_verdict:.0f} s ({report.verdict.value})",
            actor=AuditActor.SYSTEM, session_id=report.session_id,
            details={**report.model_dump(mode="json"), "saved_seconds": report.saved_seconds},
        )
        if not report.simulated:
            self.repos.productivity.add(report)

    def record_diagnosis(self, problem: str, diagnosis: Diagnosis, session_id: str | None = None,
                         *, refined: bool = False) -> str | None:
        """Persist a diagnosis (real data only: simulated demo sessions are never stored) and
        audit it. Pass ``session_id`` and ``refined=True`` after AI refinement."""
        self.audit.append(
            "diagnosis.refined" if refined else "diagnosis.completed",
            f"Diagnosis: {diagnosis.issue_category.value} ({diagnosis.severity.value}, "
            f"confidence {diagnosis.confidence:.2f}, {diagnosis.source.value})",
            actor=AuditActor.SYSTEM,
            details={**diagnosis.summary_dict(), "simulated": diagnosis.is_simulated},
            session_id=session_id,
        )
        if diagnosis.is_simulated:
            return None
        if session_id is None:
            session_id = str(uuid.uuid4())
            self.repos.sessions.create(session_id, problem, language=diagnosis.language)
        record = {**diagnosis.summary_dict(), "explanation": diagnosis.explanation,
                  "ruled_out": diagnosis.ruled_out, "limitations": diagnosis.limitations,
                  "confidence_basis": diagnosis.confidence_basis, "ai_notes": diagnosis.ai_notes,
                  "intents": [c.value for c in diagnosis.intents], "action_params": diagnosis.action_params,
                  "sampling_duration_s": diagnosis.sampling_duration_s, "english": diagnosis.english_text,
                  "checked": sorted({f.category.value for f in diagnosis.findings}),
                  "evidence_taken_at": diagnosis.evidence_taken_at.isoformat() if diagnosis.evidence_taken_at
                  else None}
        if diagnosis.agent_steps:
            record["agent_steps"] = diagnosis.agent_steps
        if diagnosis.agent_summary:
            record["agent_summary"] = diagnosis.agent_summary
        # Local only (never in the audit log's summary): the real app names the diagnosis knew, so a ticket's
        # AI summary can alias them later (an agent's factor and limitations name startup apps, for example).
        record["app_names"] = app_names(diagnosis)
        self.repos.sessions.save_diagnosis(session_id, record, [e.model_dump(mode="json") for e in diagnosis.evidence])
        return session_id

    @property
    def audit(self) -> AuditLogRepository:
        return self.repos.audit

    @property
    def data_source(self) -> DeviceDataSource:
        """Device data for the UI: live monitoring, the demo simulator, or not connected
        (before ``start_monitoring`` is called, e.g. in the headless ``--check`` mode)."""
        return self.monitoring.source

    def start_monitoring(self) -> None:
        self.monitoring.start(self.settings)
        self._monitoring_started = True

    def evidence(self) -> EvidenceSnapshot | None:
        """Standard evidence object from the last 30 s of monitoring (None if not running)."""
        return self.monitoring.evidence()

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
        if "start_with_windows" in changed:
            # First, so a refusal by Windows saves nothing and the setting never disagrees with the registry.
            try:
                autostart.set_enabled(new_settings.start_with_windows, self.run_key)
            except OSError as exc:
                raise ConfigError(f"Could not change Windows startup: {exc}") from exc
        try:
            self.repos.preferences.set_many(serialized)
        except Exception:
            if "start_with_windows" in changed:  # the save failed: put Windows back as the saved setting says
                try:
                    autostart.set_enabled(self.settings.start_with_windows, self.run_key)
                except OSError:
                    logger.warning("Could not restore the Windows startup entry after a failed save", exc_info=True)
            raise
        self.settings = new_settings
        details = dict(serialized)
        if "user_name" in details:  # personal: the audit log records that it changed, never the name itself
            details["user_name"] = "set" if details["user_name"] else "cleared"
        self.audit.append(
            "settings.changed",
            "Settings updated: " + ", ".join(sorted(changed)),
            actor=AuditActor.USER,
            details=details,
        )
        if self._monitoring_started:
            self.monitoring.apply(new_settings)  # switches live ↔ simulated, updates network checks
        self.events.publish(EventNames.SETTINGS_CHANGED, changed=sorted(changed))
        return new_settings

    def shutdown(self) -> None:
        """Cancel running checks, stop monitoring and record the stop. Safe to call twice (Quit, then the app
        ending, or Windows signing out)."""
        if self._stopped:
            return
        self._stopped = True
        self.events.publish(EventNames.APP_STOPPING)
        if self._verification is not None:
            self._verification.cancel()  # unfinished observations stop; no half-measured verdicts
        self.monitoring.stop()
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


def bootstrap(
    settings: Settings | None = None,
    *,
    console_logging: bool = True,
    monitoring: MonitoringManager | None = None,
    run_key: RunKey | None = None,
) -> AppContext:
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
        monitoring=monitoring or MonitoringManager(),
        run_key=run_key or WindowsRunKey(),
    )
    ctx.audit.append("app.started", f"Unstuck {__version__} started", details={"demo_mode": effective.demo_mode})
    ctx.events.publish(EventNames.APP_STARTED)
    return ctx
