"""UI controller for one fix: dry run → APPROVE/REJECT → execute → result → follow-ups.

All blocking work (dry runs scan the temp folder; executions wait for apps to close) runs on
worker threads. Approvals are created only here, from the APPROVE FIX button.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from PySide6.QtWidgets import QVBoxLayout

from app.actions.approvals import ApprovalError
from app.actions.models import ActionPreview, ExecutionResult
from app.i18n import t
from app.ui.components.action_card import ActionCard
from app.ui.services import UiServices
from app.ui.workers import run_in_background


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
        on_result: Callable[[ExecutionResult], None] | None = None,
    ) -> None:
        self.services = services
        self.slot = slot
        self.action_id, self.params = action_id, dict(params)
        self.why, self.session_id, self.lang, self.simulated = why, session_id, lang, simulated
        self.on_result = on_result
        self.card = ActionCard(lang)
        self.card.approve_clicked.connect(self._approve)
        self.card.reject_clicked.connect(self._reject)
        self.card.review_again_clicked.connect(self.refresh_preview)
        self.card.force_clicked.connect(self._offer_force)
        slot.addWidget(self.card)
        self.children: list[ActionFlow] = []
        self.refresh_preview()

    @property
    def _executor(self):  # noqa: ANN202
        return self.services.ctx.actions

    def refresh_preview(self) -> None:
        self.card.set_loading()
        executor = self._executor
        run_in_background(
            lambda: executor.preview(self.action_id, self.params, why=self.why, session_id=self.session_id,
                                     lang=self.lang, simulated=self.simulated),
            self.card.set_preview,
            lambda exc: self.card.set_loading(f"Dry run failed: {exc}"),
            receiver=self.card,
        )

    def _approve(self) -> None:
        preview: ActionPreview | None = self.card.preview
        if preview is None:
            return
        try:
            approval = self._executor.approve(preview)  # explicit, button-driven approval
        except ApprovalError as exc:
            if exc.code == "expired":
                self.services.notify(t("result.expired", self.lang))
                self.refresh_preview()  # show a fresh dry run; the user must approve again
            return
        self.card.set_running()
        executor = self._executor
        run_in_background(lambda: executor.execute(approval.approval_id, preview), self._done,
                          lambda exc: self.card.set_loading(f"Execution error: {exc}"), receiver=self.card)

    def _done(self, result: ExecutionResult) -> None:
        self.card.set_result(result)
        if self.on_result is not None:
            self.on_result(result)

    def _reject(self) -> None:
        if self.card.preview is not None:
            self._executor.reject(self.card.preview)
        self.card.set_rejected()

    def _offer_force(self) -> None:
        """Graceful close failed: show a *separate* forced-end dry run that needs its own approval."""
        if self.card.follow_button is not None:
            self.card.follow_button.setEnabled(False)
        child = ActionFlow(self.services, self.slot, "end_leaking_process", {**self.params, "force": True},
                           why=t("ui.why_force", self.lang), session_id=self.session_id, lang=self.lang,
                           simulated=self.simulated, on_result=self.on_result)
        self.children.append(child)
