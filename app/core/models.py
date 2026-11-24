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
