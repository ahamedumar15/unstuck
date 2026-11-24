"""Explicit human approval.

An approval can only be created by ``approve(preview)``, which the UI calls from the
APPROVE FIX button. No text ("fix everything", "yes", ...) can create one. Each approval:
- is bound to one preview's action ID, exact target and fingerprint, and the diagnostic session;
- expires (default 2 minutes after the preview was produced);
- can be used once.
"""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta

from app.actions.models import ActionPreview, Approval
from app.core.models import utc_now

APPROVAL_TTL_S = 120.0


class ApprovalError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code  # expired | used | unknown | not_approvable | mismatch


class ApprovalManager:
    def __init__(self, ttl_s: float = APPROVAL_TTL_S, clock: Callable[[], datetime] = utc_now) -> None:
        self.ttl = timedelta(seconds=ttl_s)
        self._clock = clock
        self._approvals: dict[str, Approval] = {}
        self._used: set[str] = set()
        self._lock = threading.Lock()

    def approve(self, preview: ActionPreview) -> Approval:
        if not preview.can_approve:
            raise ApprovalError("not_approvable", "this preview cannot be approved: " + "; ".join(preview.blocked_reasons))
        now = self._clock()
        expires = preview.created_at + self.ttl
        if now > expires:
            raise ApprovalError("expired", "the preview is too old; review it again")
        approval = Approval(
            approval_id=str(uuid.uuid4()), preview_id=preview.preview_id, action_id=preview.action_id,
            fingerprint=preview.fingerprint, target=preview.target, session_id=preview.session_id,
            approved_at=now, expires_at=expires,
        )
        with self._lock:
            self._approvals[approval.approval_id] = approval
        return approval

    def consume(self, approval_id: str, preview: ActionPreview) -> Approval:
        """Validate and spend an approval for exactly this preview."""
        with self._lock:
            approval = self._approvals.get(approval_id)
            if approval is None:
                raise ApprovalError("unknown", "no such approval")
            if approval_id in self._used:
                raise ApprovalError("used", "this approval was already used")
            if self._clock() > approval.expires_at:
                raise ApprovalError("expired", "the approval expired")
            if (approval.preview_id != preview.preview_id or approval.action_id != preview.action_id
                    or approval.fingerprint != preview.fingerprint or approval.target != preview.target):
                raise ApprovalError("mismatch", "the approval does not match this action and target")
            self._used.add(approval_id)
            return approval
