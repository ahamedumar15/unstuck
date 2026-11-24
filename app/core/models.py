"""Typed data models shared across layers."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


def utc_now() -> datetime:
    return datetime.now(UTC)


class HealthState(StrEnum):
    OK = "ok"
    WARNING = "warning"
    ERROR = "error"
    SKIPPED = "skipped"


class HealthCheckResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    state: HealthState
    detail: str
    optional: bool = False
    """Optional components (e.g. AI providers) never make the overall report fail."""


class HealthReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    checks: list[HealthCheckResult]
    generated_at: datetime = Field(default_factory=utc_now)

    @property
    def overall(self) -> HealthState:
        required = [c for c in self.checks if not c.optional]
        if any(c.state is HealthState.ERROR for c in required):
            return HealthState.ERROR
        if any(c.state is HealthState.WARNING for c in self.checks):
            return HealthState.WARNING
        return HealthState.OK

    @property
    def healthy(self) -> bool:
        return self.overall is not HealthState.ERROR


class AuditActor(StrEnum):
    SYSTEM = "system"
    USER = "user"
    AI = "ai"


class AuditLogEntry(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: int
    created_at: datetime
    actor: AuditActor
    event_type: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)
    session_id: str | None = None


# --- System metrics (populated by demo data in Phase 1, live monitoring from Phase 2) ---

class ProcessInfo(BaseModel):
    model_config = ConfigDict(frozen=True)

    pid: int
    name: str
    cpu_percent: float
    memory_mb: float


class DiskUsage(BaseModel):
    model_config = ConfigDict(frozen=True)

    mount: str
    used_gb: float
    total_gb: float

    @property
    def percent(self) -> float:
        return 0.0 if self.total_gb <= 0 else min(100.0, self.used_gb / self.total_gb * 100)


class SystemSnapshot(BaseModel):
    """One point-in-time reading of the device. ``is_demo`` marks sample data."""

    model_config = ConfigDict(frozen=True)

    taken_at: datetime = Field(default_factory=utc_now)
    is_demo: bool = False
    cpu_percent: float
    memory_used_gb: float
    memory_total_gb: float
    disks: list[DiskUsage] = Field(default_factory=list)
    network_online: bool
    latency_ms: float | None = None
    top_processes: list[ProcessInfo] = Field(default_factory=list)

    @property
    def memory_percent(self) -> float:
        return 0.0 if self.memory_total_gb <= 0 else self.memory_used_gb / self.memory_total_gb * 100


class MetricSeries(BaseModel):
    """A time series for charts (seconds-ago on x, value on y)."""

    model_config = ConfigDict(frozen=True)

    name: str
    unit: str
    seconds_ago: list[float]
    values: list[float]
    is_demo: bool = False


# --- Diagnosis & fixes -------------------------------------------------------------

class EvidenceKind(StrEnum):
    OBSERVED = "observed"  # measured on this device
    ASSUMPTION = "assumption"  # inferred, not proven


class Evidence(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: EvidenceKind
    title: str
    detail: str


class RiskLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class FixRecommendation(BaseModel):
    model_config = ConfigDict(frozen=True)

    action_id: str
    title: str
    summary: str
    will_do: list[str]
    will_not_do: list[str]
    risk: RiskLevel
    reversible: bool


class VerificationVerdict(StrEnum):
    RESOLVED = "resolved"
    IMPROVED = "improved"
    NO_CHANGE = "no_change"
    WORSE = "worse"
    INCONCLUSIVE = "inconclusive"
    NOT_RUN = "not_run"


class FixRecord(BaseModel):
    """A row of fix history, joined with its diagnostic session."""

    model_config = ConfigDict(frozen=True)

    id: int
    session_id: str | None
    started_at: datetime
    problem: str
    diagnosis: str
    action: str
    approved: bool
    verdict: VerificationVerdict
    duration_seconds: float | None
    is_demo: bool = False


class TicketSeverity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class Ticket(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    session_id: str | None
    created_at: datetime
    title: str
    severity: TicketSeverity
    status: str
    summary: str
    body_markdown: str
    is_demo: bool = False


class ActivityItem(BaseModel):
    """A line in the 'recent diagnostic activity' feed."""

    model_config = ConfigDict(frozen=True)

    occurred_at: datetime
    title: str
    detail: str
    verdict: VerificationVerdict | None = None
    is_demo: bool = False


class WeeklySummary(BaseModel):
    """Productivity summary. ``minutes_saved`` is None until it can be measured honestly."""

    model_config = ConfigDict(frozen=True)

    week_start: datetime
    issues_resolved: int
    fixes_applied: int
    minutes_saved: float | None = None
    is_demo: bool = False
