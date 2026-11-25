"""Typed objects of the action engine: identities, previews (dry runs), approvals, results."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.core.models import RiskLevel
from app.verification.models import MetricWindow


class ActionStatus(StrEnum):
    SUCCEEDED = "succeeded"
    PARTIAL = "partial"  # ran, but some items were skipped or failed
    FAILED = "failed"
    BLOCKED = "blocked"  # refused before execution (validation, expiry, changed target)
    NEEDS_USER = "needs_user"  # stopped safely and needs a decision (e.g. graceful close failed)
    NOT_AVAILABLE = "not_available"


class ProcessIdentity(BaseModel):
    """A process is identified by PID *and* name *and* start time: PIDs are reused by Windows."""

    model_config = ConfigDict(frozen=True)

    pid: int
    name: str
    create_time: float
    username: str | None = None  # None: Windows wouldn't tell us (treated as protected)

    def same_process(self, other: ProcessIdentity | None) -> bool:
        return (other is not None and other.pid == self.pid and other.name.lower() == self.name.lower()
                and abs(other.create_time - self.create_time) < 0.01)


class ActionPreview(BaseModel):
    """The dry run shown before approval. Nothing has been changed when this exists."""

    model_config = ConfigDict(frozen=True)

    preview_id: str
    action_id: str
    params: dict[str, Any]
    title: str
    why: str
    what_will_happen: list[str]
    affected: list[str]
    expected_benefit: str
    consequences: list[str]
    risk: RiskLevel
    reversible: bool
    recovery: str
    verification: list[str]
    target: dict[str, Any]  # the exact target the approval is bound to
    estimated_bytes: int | None = None
    estimated_items: int | None = None
    blocked_reasons: list[str] = Field(default_factory=list)  # localized
    blocked_codes: list[str] = Field(default_factory=list)  # language-independent (block.*)
    executable: bool = True
    simulated: bool = False
    session_id: str | None = None
    language: str = "en"
    category: str | None = None  # the diagnosed issue this fix addresses (used by verification)
    created_at: datetime
    fingerprint: str

    @property
    def can_approve(self) -> bool:
        return self.executable and not self.blocked_reasons


class Approval(BaseModel):
    """Explicit human approval of one specific preview. Single use, short-lived."""

    model_config = ConfigDict(frozen=True)

    approval_id: str
    preview_id: str
    action_id: str
    fingerprint: str
    target: dict[str, Any]
    session_id: str | None
    approved_at: datetime
    expires_at: datetime
    method: str = "ui_button"  # the only way approvals are created


class ExecutionResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    action_id: str
    status: ActionStatus
    message: str
    details: dict[str, Any] = Field(default_factory=dict)
    errors: list[str] = Field(default_factory=list)
    recovery: str = ""
    simulated: bool = False
    follow_up: str | None = None  # e.g. "force_end": the user may approve a forced end next
    started_at: datetime | None = None
    finished_at: datetime | None = None
    before: MetricWindow | None = None  # measured immediately before the action ran
    history_id: int | None = None  # fix_history row (real data only)


def fingerprint(action_id: str, params: dict[str, Any], target: dict[str, Any], simulated: bool) -> str:
    """Stable hash of everything an approval covers. Any change → a new approval is needed."""
    payload = json.dumps({"action": action_id, "params": params, "target": target, "simulated": simulated},
                         sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()
