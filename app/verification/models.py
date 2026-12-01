"""Typed objects of the verification engine.

Every measurement carries its own timestamp. A window (before or after a fix) records
what was sampled, how much, and what could not be measured, so a verdict never claims
more than the data supports.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from app.core.models import VerificationVerdict


class Focus(StrEnum):
    """Which measured problem a fix is verified against."""

    CPU = "cpu"
    MEMORY = "memory"
    DISK = "disk"
    NETWORK = "network"


class Sample(BaseModel):
    model_config = ConfigDict(frozen=True)

    at: datetime
    value: float


class NetworkSample(BaseModel):
    """One completed connectivity check."""

    model_config = ConfigDict(frozen=True)

    at: datetime
    state: str
    internet_ok: bool
    latency_ms: float | None = None
    failure_percent: float | None = None  # failed TCP connection attempts (not ICMP loss)
    attempts: int = 0


class Target(BaseModel):
    """The process a fix acted on, identified by PID + name + start time."""

    model_config = ConfigDict(frozen=True)

    pid: int
    name: str
    create_time: float | None = None


class TargetSample(BaseModel):
    model_config = ConfigDict(frozen=True)

    at: datetime
    running: bool | None  # the *same* process (PID + name + start time) is running; None = couldn't tell
    memory_mb: float | None = None  # None: unreadable or exited
    cpu_percent: float | None = None  # share of total CPU, when the monitor lists the process


class QualityLevel(StrEnum):
    GOOD = "good"  # the window has the expected number of samples
    LIMITED = "limited"  # enough to judge, fewer than expected
    POOR = "poor"  # not enough to judge


class SamplingQuality(BaseModel):
    model_config = ConfigDict(frozen=True)

    level: QualityLevel
    window_s: float  # requested window length
    covered_s: float  # span actually covered by the primary metric's samples
    counts: dict[str, int] = Field(default_factory=dict)
    missing: list[str] = Field(default_factory=list)  # metrics that could not be measured


def mean(samples: list[Sample]) -> float | None:
    return statistics.fmean(s.value for s in samples) if samples else None


def median(samples: list[Sample]) -> float | None:
    return statistics.median(s.value for s in samples) if samples else None


def stdev(samples: list[Sample]) -> float:
    return statistics.stdev(s.value for s in samples) if len(samples) >= 2 else 0.0


class MetricWindow(BaseModel):
    """Everything measured in one window (immediately before, or after, a fix)."""

    model_config = ConfigDict(frozen=True)

    phase: str  # "before" | "after"
    started_at: datetime
    ended_at: datetime
    cpu: list[Sample] = Field(default_factory=list)  # system CPU %, ~1 s samples
    memory: list[Sample] = Field(default_factory=list)  # system memory %
    memory_used_gb: list[Sample] = Field(default_factory=list)
    memory_total_gb: float | None = None
    disk_mount: str | None = None
    disk_total_gb: float | None = None
    disk_free_gb: list[Sample] = Field(default_factory=list)
    network: list[NetworkSample] = Field(default_factory=list)
    network_checks_enabled: bool = True
    target: Target | None = None
    target_samples: list[TargetSample] = Field(default_factory=list)
    quality: SamplingQuality | None = None
    simulated: bool = False

    @property
    def duration_s(self) -> float:
        return max(0.0, (self.ended_at - self.started_at).total_seconds())


class Outcome(StrEnum):
    IMPROVED = "improved"
    NOT_IMPROVED = "not_improved"
    WORSE = "worse"
    INSUFFICIENT = "insufficient"  # too few samples
    NOISY = "noisy"  # varied more than the effect
    INFO = "info"  # shown for context, not judged


class MetricComparison(BaseModel):
    """Before vs after for one metric, with ready-to-show text."""

    model_config = ConfigDict(frozen=True)

    key: str
    label: str
    unit: str
    before: float | None
    after: float | None
    delta: float | None  # after − before
    before_text: str
    after_text: str
    delta_text: str
    before_count: int = 0
    after_count: int = 0
    lower_is_better: bool = True
    primary: bool = False
    outcome: Outcome = Outcome.INFO
    min_change: float | None = None  # smallest change treated as real (effect size / noise)


class TimelineEvent(BaseModel):
    model_config = ConfigDict(frozen=True)

    at: datetime
    kind: str  # before | executed | observing (progress) | extended | after | verdict
    text: str


@dataclass(frozen=True)
class RecheckResult:
    """The outcome of a "keep watching" re-check: the verdict against the diagnosis-time reference window,
    and whether the problem is still present in the NOW (after) window. Texts are in the requested language."""

    verdict: VerificationVerdict
    still_present: bool
    explanation: str
    reasons: list[str]
    comparisons: list[MetricComparison]
    started_at: datetime
    finished_at: datetime


class VerificationResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    verdict: VerificationVerdict
    focus: Focus
    explanation: str  # localized summary
    explanation_en: str | None = None  # the same verdict rendered in English (non-English sessions), for IT tickets
    reasons: list[str] = Field(default_factory=list)  # localized supporting points
    comparisons: list[MetricComparison] = Field(default_factory=list)
    comparisons_en: list[MetricComparison] = Field(default_factory=list)
    timeline: list[TimelineEvent] = Field(default_factory=list)
    before: MetricWindow
    after: MetricWindow | None = None
    action_id: str
    action_title: str
    category: str | None = None
    execution_status: str
    executed_started_at: datetime | None = None
    executed_finished_at: datetime | None = None
    window_s: float
    settle_s: float
    simulated: bool = False
    language: str = "en"
    session_id: str | None = None
    history_id: int | None = None
    verified_at: datetime

    def summary_dict(self) -> dict:
        """Compact, JSON-safe record for the audit log."""
        return {
            "verdict": self.verdict.value, "focus": self.focus.value, "action_id": self.action_id,
            "execution_status": self.execution_status,
            "executed_at": self.executed_finished_at.isoformat() if self.executed_finished_at else None,
            "window_s": self.window_s, "simulated": self.simulated,
            "comparisons": [{"key": c.key, "before": c.before, "after": c.after, "delta": c.delta,
                             "outcome": c.outcome.value, "primary": c.primary,
                             "n": [c.before_count, c.after_count]} for c in self.comparisons],
            "quality": {"before": self.before.quality.level.value if self.before.quality else None,
                        "after": self.after.quality.level.value if self.after and self.after.quality else None},
        }
