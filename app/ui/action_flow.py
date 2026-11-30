"""UI controller for one fix: dry run → APPROVE/REJECT → execute → result → verification.

All blocking work (dry runs scan the temp folder; executions wait for apps to close;
verification measures for ~30 s) runs on worker threads. Approvals are created only here,
from the APPROVE FIX button.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from PySide6.QtWidgets import QVBoxLayout

from app.actions.approvals import ApprovalError
from app.actions.models import ActionPreview, ActionStatus, ExecutionResult
from app.i18n import t
from app.metrics.productivity import ProductivityReport, ProductivityTracker
from app.ui.components.action_card import ActionCard
from app.ui.components.verification_panel import VerificationPanel
from app.ui.services import UiServices
from app.ui.workers import run_in_background, run_with_progress
from app.verification.models import VerificationResult
from app.verification.service import VERIFIABLE

logger = logging.getLogger(__name__)


class ActionFlow:
    def __init__(
        self,
        services: UiServices,
        slot: QVBoxLayout,
        action_id: str,
        params: dict[str, Any],
        *,
        why: str,
        session_id: str | None,
        lang: str,
        simulated: bool,
        category: str | None = None,
        tracker: ProductivityTracker | None = None,
        on_result: Callable[[ExecutionResult], None] | None = None,
        on_verified: Callable[[VerificationResult, ProductivityReport | None], None] | None = None,
        compact: bool = False,
        preview: ActionPreview | None = None,
    ) -> None:
        self.services = services
        self.slot = slot
        self.action_id, self.params = action_id, dict(params)
        self.why, self.session_id, self.lang, self.simulated = why, session_id, lang, simulated
        self.category = category
        self.tracker = tracker
        self.on_result = on_result
        self.on_verified = on_verified
        self.compact = compact
        self.card = ActionCard(lang, compact=compact)
        self.card.approve_clicked.connect(self._approve)
        self.card.reject_clicked.connect(self._reject)
        self.card.review_again_clicked.connect(self._review_again)
        self.card.force_clicked.connect(self._offer_force)
        slot.addWidget(self.card)
        self.children: list[ActionFlow] = []
        self.verification_panel: VerificationPanel | None = None
        self.verification: VerificationResult | None = None
        self.decision: str | None = None  # approved | rejected (for the ticket's approval history)
        self.decided_at = None
        if preview is not None:
            self.card.set_preview(preview)  # a dry run prepared in the background: the card is ready at once
        else:
            self.refresh_preview()

    @property
    def _executor(self):  # noqa: ANN202
        return self.services.ctx.actions

    def refresh_preview(self) -> None:
        self.card.set_loading()
        executor = self._executor
        run_in_background(
            lambda: executor.preview(self.action_id, self.params, why=self.why, session_id=self.session_id,
                                     lang=self.lang, simulated=self.simulated, category=self.category),
            self.card.set_preview,
            lambda exc: self.card.set_loading(f"Dry run failed: {exc}"),
            receiver=self.card,
        )

    def _review_again(self) -> None:
        if self.tracker is not None:
            self.tracker.interaction()
        self.refresh_preview()

    def _approve(self) -> None:
        preview: ActionPreview | None = self.card.preview
        if preview is None:
            return
        try:
            approval = self._executor.approve(preview)  # explicit, button-driven approval
        except ApprovalError as exc:
            if self.tracker is not None:
                self.tracker.interaction()
            if exc.code == "expired":
                self.services.notify(t("result.expired", self.lang))
                self.refresh_preview()  # show a fresh dry run; the user must approve again
            return
        if self.tracker is not None:
            self.tracker.approved()
        self.decision, self.decided_at = "approved", approval.approved_at
        self.card.set_running()
        executor = self._executor
        run_in_background(lambda: executor.execute(approval.approval_id, preview), self._done,
                          lambda exc: self.card.set_loading(f"Execution error: {exc}"), receiver=self.card)

    def _done(self, result: ExecutionResult) -> None:
        self.card.set_result(result)
        if self.on_result is not None:
            self.on_result(result)
        self._verify(result)

    # ------------------------------------------------------------------ verification
    def _verify(self, result: ExecutionResult) -> None:
        """Measure after the fix (off the UI thread) and show an evidence-based verdict.
        Executing successfully is never shown as "fixed" on its own."""
        preview = self.card.preview
        if preview is None:
            return
        verification = self.services.ctx.verification
        if result.status is ActionStatus.NEEDS_USER:
            verification.record_not_run(preview, result, "needs_user")
            return
        if result.status not in VERIFIABLE:
            return  # blocked / not available: nothing ran, so there is nothing to verify
        panel = VerificationPanel(self.lang, verification.config.window_s, simulated=preview.simulated,
                                  compact=self.compact)
        index = self.slot.indexOf(self.card)
        self.slot.insertWidget(index + 1 if index >= 0 else self.slot.count(), panel)
        self.verification_panel = panel
        run_with_progress(
            lambda report: verification.observe_and_record(preview, result, report),
            panel.add_event, self._verified, panel.set_failed, receiver=panel,
        )

    def _verified(self, verification: VerificationResult) -> None:
        self.verification = verification
        report: ProductivityReport | None = None
        ctx = self.services.ctx
        if self.tracker is not None:
            report = self.tracker.report(
                verification.verdict, verification.verified_at, ctx.baseline_for(self.category),
                category=self.category,
                session_id=self.session_id, fix_id=verification.history_id, simulated=verification.simulated,
            )
            if report is not None:
                try:
                    ctx.record_productivity(report)
                except Exception:  # storing the timer must never hide the verdict
                    logger.exception("Could not record the productivity measurement")
        if self.verification_panel is not None:
            self.verification_panel.set_result(verification)
            self.verification_panel.set_productivity(report)
        if self.on_verified is not None:
            self.on_verified(verification, report)

    # ------------------------------------------------------------------ other decisions
    def _reject(self) -> None:
        if self.tracker is not None:
            self.tracker.interaction()
        if self.card.preview is not None:
            self._executor.reject(self.card.preview)
            from app.core.models import utc_now

            self.decision, self.decided_at = "rejected", utc_now()
        self.card.set_rejected()

    def _offer_force(self) -> None:
        """Graceful close failed: show a *separate* forced-end dry run that needs its own approval."""
        if self.tracker is not None:
            self.tracker.interaction()
        if self.card.follow_button is not None:
            self.card.follow_button.setEnabled(False)
        child = ActionFlow(self.services, self.slot, "end_leaking_process", {**self.params, "force": True},
                           why=t("ui.why_force", self.lang), session_id=self.session_id, lang=self.lang,
                           simulated=self.simulated, category=self.category, tracker=self.tracker,
                           on_result=self.on_result, on_verified=self.on_verified, compact=self.compact)
        self.children.append(child)
