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


# --- System monitoring ---------------------------------------------------------------
# Readings come from live monitoring (``is_demo=False``) or the demo simulator (``True``).


class CpuReading(BaseModel):
    model_config = ConfigDict(frozen=True)

    percent: float
    logical_cores: int | None = None
    physical_cores: int | None = None
    frequency_mhz: float | None = None  # None when Windows doesn't report it


class MemoryReading(BaseModel):
    model_config = ConfigDict(frozen=True)

    total_gb: float
    available_gb: float
    used_gb: float
    percent: float


class DiskUsage(BaseModel):
    model_config = ConfigDict(frozen=True)

    mount: str
    used_gb: float
    total_gb: float
    free_gb: float | None = None

    @property
    def percent(self) -> float:
        return 0.0 if self.total_gb <= 0 else min(100.0, self.used_gb / self.total_gb * 100)

    @property
    def available_gb(self) -> float:
        return self.free_gb if self.free_gb is not None else max(0.0, self.total_gb - self.used_gb)


class DiskIo(BaseModel):
    """System-wide disk throughput, computed from counter deltas."""

    model_config = ConfigDict(frozen=True)

    read_bytes_per_s: float
    write_bytes_per_s: float


class ProcessInfo(BaseModel):
    """Only non-sensitive fields: no command line, path, user, or window title."""

    model_config = ConfigDict(frozen=True)

    pid: int
    name: str
    cpu_percent: float  # share of total machine CPU (0–100), like Task Manager
    memory_mb: float
    memory_percent: float | None = None
    status: str | None = None
    detail: str | None = None  # script file name for interpreters, e.g. "leaky.py" (see monitoring/scripts.py)

    @property
    def label(self) -> str:
        return f"{self.name} ({self.detail})" if self.detail else self.name


class MemoryGrowth(BaseModel):
    """A process whose memory rose steadily while observed. Not proof of a leak."""

    model_config = ConfigDict(frozen=True)

    pid: int
    name: str
    start_mb: float
    current_mb: float
    rate_mb_per_min: float
    observed_seconds: float
    samples: int
    detail: str | None = None  # script file name for interpreters

    @property
    def label(self) -> str:
        return f"{self.name} ({self.detail})" if self.detail else self.name

    @property
    def growth_mb(self) -> float:
        return self.current_mb - self.start_mb


class NetworkState(StrEnum):
    CHECKING = "checking"  # no check completed yet
    ONLINE = "online"
    DEGRADED = "degraded"  # reachable, but slow or losing connections
    ENDPOINT_UNREACHABLE = "endpoint_unreachable"  # internet works; the test endpoint doesn't
    DNS_FAILURE = "dns_failure"  # internet works; name resolution fails
    NO_INTERNET = "no_internet"  # adapter up, nothing reachable
    NO_NETWORK = "no_network"  # no adapter connected
    CHECKS_DISABLED = "checks_disabled"


class NetworkInterface(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    is_up: bool
    is_virtual: bool = False
    speed_mbps: float | None = None
    sent_bytes_per_s: float | None = None
    recv_bytes_per_s: float | None = None
    errors: int = 0
    drops: int = 0


class NetworkReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    state: NetworkState
    checked_at: datetime | None = None
    endpoint: str | None = None
    latency_ms: float | None = None
    connection_loss_percent: float | None = None
    """Failed TCP connection attempts to the endpoint, as a percentage (not ICMP loss)."""
    attempts: int = 0
    dns_ok: bool | None = None
    reference_reachable: bool | None = None
    interfaces: list[NetworkInterface] = Field(default_factory=list)
    detail: str = ""

    @property
    def internet_ok(self) -> bool:
        return self.state in {
            NetworkState.ONLINE, NetworkState.DEGRADED,
            NetworkState.ENDPOINT_UNREACHABLE, NetworkState.DNS_FAILURE,
        }


class CollectionError(BaseModel):
    """A metric that could not be collected (shown to the user, never hidden)."""

    model_config = ConfigDict(frozen=True)

    source: str
    message: str
    occurred_at: datetime = Field(default_factory=utc_now)


class SystemSnapshot(BaseModel):
    """Latest reading of the device. ``is_demo`` marks simulated data."""

    model_config = ConfigDict(frozen=True)

    taken_at: datetime = Field(default_factory=utc_now)
    is_demo: bool = False
    cpu: CpuReading
    memory: MemoryReading
    disks: list[DiskUsage] = Field(default_factory=list)
    disk_io: DiskIo | None = None
    network: NetworkReport | None = None
    top_processes: list[ProcessInfo] = Field(default_factory=list)  # by CPU
    top_memory_processes: list[ProcessInfo] = Field(default_factory=list)
    process_count: int | None = None
    restricted_process_count: int = 0  # processes Windows wouldn't let us read fully
    memory_growth: list[MemoryGrowth] = Field(default_factory=list)
    errors: list[CollectionError] = Field(default_factory=list)
    simulated_scenarios: list[str] = Field(default_factory=list)

    # Convenience accessors used across the UI.
    @property
    def cpu_percent(self) -> float:
        return self.cpu.percent

    @property
    def memory_percent(self) -> float:
        return self.memory.percent

    @property
    def memory_used_gb(self) -> float:
        return self.memory.used_gb

    @property
    def memory_total_gb(self) -> float:
        return self.memory.total_gb

    @property
    def network_online(self) -> bool | None:
        """True/False once checked; None while unknown or checks are disabled."""
        if self.network is None or self.network.state in {NetworkState.CHECKING, NetworkState.CHECKS_DISABLED}:
            return None
        return self.network.internet_ok

    @property
    def latency_ms(self) -> float | None:
        return self.network.latency_ms if self.network else None


class EvidenceSnapshot(BaseModel):
    """Standard evidence object captured for a diagnosis. Stays on this device."""

    model_config = ConfigDict(frozen=True)

    taken_at: datetime
    sampling_started_at: datetime
    sampling_duration_s: float
    sample_count: int
    cpu_percent_avg: float
    cpu_percent_max: float
    cpu_high_fraction: float = 0.0  # share of CPU samples ≥ 80 % (sustained vs. spike)
    cpu: CpuReading
    memory: MemoryReading
    disks: list[DiskUsage]
    disk_io: DiskIo | None
    network: NetworkReport | None
    top_cpu_processes: list[ProcessInfo]
    top_memory_processes: list[ProcessInfo]
    memory_growth: list[MemoryGrowth]
    restricted_process_count: int
    errors: list[CollectionError]
    is_simulated: bool
    simulated_scenarios: list[str]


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
    """Outcome of comparing measurements before and after a fix (see docs/VERIFICATION.md).

    A fix that *executed* successfully can still be UNRESOLVED or INCONCLUSIVE."""

    IMPROVED = "improved"  # enough relevant measurements show improvement
    UNRESOLVED = "unresolved"  # the measured problem did not improve
    INCONCLUSIVE = "inconclusive"  # measurements unavailable, insufficient or too noisy
    NOT_RUN = "not_run"  # nothing was executed, or verification has not finished

    @classmethod
    def _missing_(cls, value: object) -> VerificationVerdict | None:
        # Values written by earlier builds.
        legacy = {"resolved": "improved", "no_change": "unresolved", "worse": "unresolved"}
        return cls(legacy[value]) if isinstance(value, str) and value in legacy else None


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
    verdict_detail: str | None = None  # the verification's explanation (measured numbers)
    is_demo: bool = False


class TicketSeverity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class TicketStatus(StrEnum):
    """Local status only. Unstuck never submits tickets to a helpdesk."""

    DRAFT = "draft"  # created by Unstuck, not sent anywhere
    SENT_BY_USER = "sent_by_user"  # the user says they copied/exported it into their helpdesk
    CLOSED = "closed"
    CLOSED_VERIFIED = "closed_verified"  # a re-check confirmed the fix held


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
    facts: dict[str, Any] | None = None  # structured facts the ticket was generated from
    writer: str = "template"  # "template" or e.g. "gemini (gemini-3.5-flash-lite)" for the summary
    ai_summary: str | None = None
    category: str | None = None
    verdict: str | None = None
    language: str | None = None
    fields_populated: int | None = None
    fields_total: int | None = None
    triage_answered: int | None = None
    triage_total: int | None = None
    updated_at: datetime | None = None
    reference: dict[str, Any] | None = None  # what the ticket was about, for watching (focus, disk_mount, window, source)
    events: list[dict[str, Any]] = []  # {"occurred_at": iso str, "kind": str, "details": dict}, oldest first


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
    minutes_saved_runs: int = 0  # verified fixes the saving was measured from (vs. the manual baseline)
    tickets_generated: int = 0
    is_demo: bool = False
