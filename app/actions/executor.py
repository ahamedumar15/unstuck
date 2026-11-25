"""The only code path that changes anything on the system.

    preview (dry run) → human approval (button) → executor:
        1. approval valid, unexpired, unused, bound to this preview      else BLOCKED
        2. action is in the registry and executable                        else BLOCKED
        3. parameters re-validated against the strict model                else BLOCKED
        4. a FRESH dry run is produced; its fingerprint must equal the
           approved one (same target, same PID+name+start time, same files
           root, same Recycle Bin contents) and nothing may block it       else BLOCKED → re-approve
        5. the "before" measurements are captured (verification engine)
        6. the registered execution function runs (no shell, no elevation)
        7. everything is written to the audit log (and fix history for real data)

The result carries the before measurements; the verification engine compares them with
measurements taken after the action (see app/verification) and decides the verdict.
An action that ran successfully is never, by itself, recorded as having fixed anything.

Rejecting a preview records the decision and never executes anything.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from typing import Any

from app.actions.approvals import ApprovalError, ApprovalManager
from app.actions.handlers import ActionContext
from app.actions.models import ActionPreview, ActionStatus, Approval, ExecutionResult
from app.actions.preview import ActionPreviewer, OpsProvider
from app.actions.registry import get_definition
from app.core.models import AuditActor, VerificationVerdict, utc_now
from app.database.repositories import AuditLogRepository, FixHistoryRepository
from app.i18n import t
from app.verification.models import MetricWindow

logger = logging.getLogger(__name__)


def _dry_run_summary(preview: ActionPreview) -> dict[str, Any]:
    return {
        "preview_id": preview.preview_id, "title": preview.title, "target": preview.target,
        "estimated_bytes": preview.estimated_bytes, "estimated_items": preview.estimated_items,
        "risk": preview.risk.value, "reversible": preview.reversible, "blocked": preview.blocked_codes,
        "fingerprint": preview.fingerprint, "simulated": preview.simulated,
    }


class ActionExecutor:
    def __init__(self, previewer: ActionPreviewer, approvals: ApprovalManager, ops: OpsProvider,
                 audit: AuditLogRepository, fixes: FixHistoryRepository, evidence=lambda: None,  # noqa: ANN001
                 before_capture: Callable[[ActionPreview], MetricWindow | None] | None = None) -> None:
        self.previewer = previewer
        self._before_capture = before_capture
        self.approvals = approvals
        self._ops = ops
        self._audit = audit
        self._fixes = fixes
        self._evidence = evidence

    # ------------------------------------------------------------------ preview / approve / reject
    def preview(self, action_id: str, params: dict[str, Any], **kwargs: Any) -> ActionPreview:
        preview = self.previewer.build(action_id, params, **kwargs)
        self._audit.append("action.previewed", f"Dry run: {preview.title}", actor=AuditActor.SYSTEM,
                           session_id=preview.session_id, details=_dry_run_summary(preview))
        return preview

    def approve(self, preview: ActionPreview) -> Approval:
        """Called only from the APPROVE FIX button handler."""
        try:
            approval = self.approvals.approve(preview)
        except ApprovalError as exc:
            self._audit.append("action.approval_refused", f"Approval refused ({exc.code}): {preview.title}",
                               actor=AuditActor.USER, session_id=preview.session_id,
                               details={"code": exc.code, "preview_id": preview.preview_id})
            raise
        self._audit.append(
            "action.approved", f"User approved: {preview.title}", actor=AuditActor.USER,
            session_id=preview.session_id,
            details={"approval_id": approval.approval_id, "action_id": preview.action_id, "target": preview.target,
                     "fingerprint": preview.fingerprint, "expires_at": approval.expires_at.isoformat(),
                     "method": approval.method, "dry_run": _dry_run_summary(preview)},
        )
        return approval

    def reject(self, preview: ActionPreview) -> None:
        """Record the user's rejection. Never executes anything."""
        self._audit.append("action.rejected", f"User rejected: {preview.title}", actor=AuditActor.USER,
                           session_id=preview.session_id, details=_dry_run_summary(preview))
        self._record_history(preview, approved=False, result=None)

    # ------------------------------------------------------------------ execute
    def execute(self, approval_id: str, preview: ActionPreview) -> ExecutionResult:
        started = utc_now()
        lang = preview.language
        try:
            approval = self.approvals.consume(approval_id, preview)
        except ApprovalError as exc:
            key = "result.expired" if exc.code == "expired" else "result.not_approved"
            return self._finish(preview, None, self._blocked(preview, t(key, lang), started, code=exc.code))

        definition = get_definition(preview.action_id)
        if definition is None or not definition.executable:
            return self._finish(preview, approval, self._blocked(
                preview, t("block.unknown_action", lang), started, code="not_executable"))
        try:
            params = definition.params_model.model_validate(preview.params)
        except ValueError as exc:
            return self._finish(preview, approval, self._blocked(
                preview, t("block.invalid_params", lang, detail=str(exc)[:200]), started, code="invalid_params"))

        fresh = self.previewer.build(preview.action_id, preview.params, why=preview.why,
                                     session_id=preview.session_id, lang=lang, simulated=preview.simulated,
                                     category=preview.category)
        if fresh.blocked_reasons:
            return self._finish(preview, approval, self._blocked(
                preview, t("result.blocked", lang, reason="; ".join(fresh.blocked_reasons)), started,
                code="precondition", extra={"blocked": fresh.blocked_codes}))
        if fresh.fingerprint != approval.fingerprint:
            return self._finish(preview, approval, self._blocked(
                preview, t("result.changed", lang), started, code="target_changed",
                extra={"approved_target": approval.target, "current_target": fresh.target}))

        before = self._capture_before(fresh)  # immediately before the action
        ctx = ActionContext(ops=self._ops(preview.simulated), lang=lang, evidence=self._evidence)
        try:
            result = definition.execute(ctx, params, fresh)
        except Exception as exc:  # an action must never crash the app; record and report
            logger.exception("Action execution failed")
            result = ExecutionResult(
                action_id=preview.action_id, status=ActionStatus.FAILED,
                message=t("result.failed", lang, error=type(exc).__name__), errors=[f"{type(exc).__name__}: {exc}"],
                recovery=preview.recovery, simulated=preview.simulated, started_at=started, finished_at=utc_now(),
            )
        if result.finished_at is None:
            result = result.model_copy(update={"finished_at": utc_now()})
        return self._finish(preview, approval, result.model_copy(update={"before": before}))

    def _capture_before(self, preview: ActionPreview) -> MetricWindow | None:
        if self._before_capture is None:
            return None
        try:
            return self._before_capture(preview)
        except Exception:  # missing measurements make verification inconclusive; never block the fix
            logger.exception("Could not capture measurements before the action")
            return None

    # ------------------------------------------------------------------ recording
    def _blocked(self, preview: ActionPreview, message: str, started, *, code: str,  # noqa: ANN001
                 extra: dict | None = None) -> ExecutionResult:
        return ExecutionResult(action_id=preview.action_id, status=ActionStatus.BLOCKED, message=message,
                               details={"code": code, **(extra or {})}, recovery=preview.recovery,
                               simulated=preview.simulated, started_at=started, finished_at=utc_now())

    def _finish(self, preview: ActionPreview, approval: Approval | None, result: ExecutionResult) -> ExecutionResult:
        self._audit.append(
            "action.executed" if result.status is not ActionStatus.BLOCKED else "action.blocked",
            f"{preview.title}: {result.status.value}",
            actor=AuditActor.SYSTEM, session_id=preview.session_id,
            details={"approval_id": approval.approval_id if approval else None,
                     "approved_at": approval.approved_at.isoformat() if approval else None,
                     "action_id": preview.action_id, "target": preview.target,
                     "dry_run": _dry_run_summary(preview), "status": result.status.value,
                     "result": result.details, "errors": result.errors, "recovery": result.recovery,
                     "simulated": result.simulated,
                     "started_at": result.started_at.isoformat() if result.started_at else None,
                     "finished_at": result.finished_at.isoformat() if result.finished_at else None,
                     "before_measured": result.before is not None},
        )
        if result.status is not ActionStatus.BLOCKED:
            history_id = self._record_history(preview, approved=True, result=result)
            if history_id is not None:
                result = result.model_copy(update={"history_id": history_id})
        return result

    def _record_history(self, preview: ActionPreview, *, approved: bool,
                        result: ExecutionResult | None) -> int | None:
        if preview.simulated:
            return None  # demo actions are audited but never become history
        try:
            return self._fixes.add(
                session_id=preview.session_id, action_id=preview.action_id, action_title=preview.title,
                preview_text=json.dumps(_dry_run_summary(preview), default=str), approved=approved,
                executed_at=result.finished_at if result else None,
                result_status=result.status.value if result else "rejected",
                result_detail=json.dumps({"message": result.message, "details": result.details,
                                          "errors": result.errors}, default=str) if result else None,
                verdict=VerificationVerdict.NOT_RUN, params=preview.params,
            )
        except Exception:  # history must never block reporting the result
            logger.exception("Could not record fix history")
            return None
