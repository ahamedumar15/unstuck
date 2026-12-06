"""Dry-run confirmation card: what will happen, why, target, benefit, consequences, risk —
with APPROVE FIX / REJECT FIX, then the execution result."""

from __future__ import annotations

from enum import StrEnum

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from app.actions.approvals import APPROVAL_TTL_S
from app.actions.models import ActionPreview, ActionStatus, ExecutionResult
from app.core.models import RiskLevel
from app.i18n import t
from app.ui.components.badges import DemoBadge, Pill
from app.ui.components.common import button, clear_layout, icon_label, label
from app.ui.components.flow_layout import FlowLayout, flow_group
from app.ui.components.state_view import Spinner
from app.ui.styles.theme import PALETTE, tint

RISK_COLOR = {RiskLevel.LOW: PALETTE.ok, RiskLevel.MEDIUM: PALETTE.warning, RiskLevel.HIGH: PALETTE.error}
STATUS_STYLE = {
    ActionStatus.SUCCEEDED: ("approve", PALETTE.ok),
    ActionStatus.PARTIAL: ("warning", PALETTE.warning),
    ActionStatus.NEEDS_USER: ("info", PALETTE.warning),
    ActionStatus.FAILED: ("error", PALETTE.error),
    ActionStatus.BLOCKED: ("shield", PALETTE.error),
    ActionStatus.NOT_AVAILABLE: ("info", PALETTE.neutral),
}


class CardState(StrEnum):
    LOADING = "loading"
    PREVIEW = "preview"
    RUNNING = "running"
    DONE = "done"
    REJECTED = "rejected"


class ActionCard(QFrame):
    approve_clicked = Signal()
    reject_clicked = Signal()
    review_again_clicked = Signal()
    force_clicked = Signal()

    def __init__(self, lang: str = "en", parent: QWidget | None = None, *, compact: bool = False) -> None:
        super().__init__(parent)
        self.lang = lang
        # Compact (Overview "Instant fixes"): the key facts and APPROVE FIX up front, the full dry run
        # one click away under "Details". The approval is the same either way.
        self.compact = compact
        self.details_box: QWidget | None = None
        self.details_button = None
        self.state = CardState.LOADING
        self.preview: ActionPreview | None = None
        self.result: ExecutionResult | None = None
        self.setObjectName("ActionCard")
        self.apply_theme()
        self._col = QVBoxLayout(self)
        self._col.setContentsMargins(*((12, 10, 12, 12) if compact else (14, 12, 14, 14)))
        self._col.setSpacing(8)
        self.approve_button = button(t("ui.approve", lang), icon_name="approve")
        self.reject_button = button(t("ui.reject", lang), variant="ghost", icon_name="reject")
        self.approve_button.clicked.connect(self._approve)
        self.reject_button.clicked.connect(self._reject)
        self.set_loading()

    def apply_theme(self) -> None:
        self.setStyleSheet(
            f"QFrame#ActionCard {{ background: {PALETTE.surface_alt}; border: 1px solid {tint(PALETTE.accent, 0.4)};"
            "border-radius: 10px; }"
        )
        for box in self.findChildren(QFrame, "Blocked"):
            self._style_blocked(box)

    @staticmethod
    def _style_blocked(box: QFrame) -> None:
        box.setStyleSheet(f"QFrame#Blocked {{ background: {tint(PALETTE.error, 0.08)}; border: 1px solid "
                          f"{tint(PALETTE.error, 0.35)}; border-radius: 8px; }}")

    # ------------------------------------------------------------------ states
    def _reset(self) -> None:
        for b in (self.approve_button, self.reject_button):
            b.setParent(None)
        clear_layout(self._col)

    def set_loading(self, text: str = "Preparing a dry run (nothing is changed)…") -> None:
        self._reset()
        self.state = CardState.LOADING
        row = QHBoxLayout()
        row.addWidget(Spinner(16))
        row.addWidget(label(text, "muted"), 1)
        self._col.addLayout(row)

    def set_preview(self, preview: ActionPreview) -> None:
        self._reset()
        self.state, self.preview, lang = CardState.PREVIEW, preview, preview.language
        # The head and button rows wrap when the card is narrow (the chat popup); wide cards are unchanged.
        head = FlowLayout()
        head.addWidget(icon_label("wrench", PALETTE.accent, 15))
        head.addWidget(label(t("ui.dry_run", lang), "faint", wrap=True))
        head.add_stretch()
        pills = [Pill(t("ui.risk", lang, risk=t(f"risk.{preview.risk.value}", lang)), RISK_COLOR[preview.risk]),
                 Pill(t("ui.reversible" if preview.reversible else "ui.irreversible", lang),
                      PALETTE.accent if preview.reversible else PALETTE.warning)]
        if preview.simulated:
            pills.append(DemoBadge())
        head.addWidget(flow_group(*pills))
        self._col.addLayout(head)
        self.title_label = label(preview.title, "cardTitle", wrap=True)
        self._col.addWidget(self.title_label)

        target = self._col
        if self.compact:
            self._compact_summary(preview)
            self.details_box = QWidget()
            target = QVBoxLayout(self.details_box)
            target.setContentsMargins(0, 0, 0, 0)
            target.setSpacing(8)
            self.details_box.setVisible(False)
            self._col.addWidget(self.details_box)
        if preview.why and not self.compact:
            self._section(t("ui.why", lang), [preview.why], "info", PALETTE.text_muted)
        self._section(t("ui.what_will_happen", lang), preview.what_will_happen, "arrow_right", PALETTE.accent, target)
        self._section(t("ui.affected", lang), preview.affected, "magnifier", PALETTE.text_muted, target)
        if preview.expected_benefit and not self.compact:
            self._section(t("ui.benefit", lang), [preview.expected_benefit], "trend", PALETTE.ok)
        self._section(t("ui.consequences", lang), preview.consequences, "warning", PALETTE.warning, target)
        if preview.recovery:
            self._section(t("ui.recovery", lang), [preview.recovery], "refresh", PALETTE.text_muted, target)

        if preview.blocked_reasons:
            box = QFrame()
            box.setObjectName("Blocked")
            self._style_blocked(box)
            col = QVBoxLayout(box)
            col.setContentsMargins(10, 8, 10, 8)
            col.addWidget(label(t("ui.cannot_run", lang), "cardTitle", wrap=True))
            for reason in preview.blocked_reasons:
                col.addWidget(label(reason, wrap=True))
            self.blocked_box = box
            self._col.addWidget(box)

        actions = FlowLayout(align=Qt.AlignmentFlag.AlignRight)
        if self.compact:
            self.details_button = button(t("ui.details", lang), variant="ghost", icon_name="list")
            self.details_button.setCheckable(True)
            self.details_button.toggled.connect(self._toggle_details)
            actions.addWidget(self.details_button)
        else:
            actions.addWidget(label(t("ui.expires", lang, seconds=int(APPROVAL_TTL_S)), "faint", wrap=True))
        actions.add_stretch()
        # Reject and Approve stay together while they fit, then stack with Approve last.
        actions.addWidget(flow_group(self.reject_button, self.approve_button, align=Qt.AlignmentFlag.AlignRight))
        self.approve_button.setEnabled(preview.can_approve)
        self.reject_button.setEnabled(True)
        self._col.addLayout(actions)

    def set_running(self) -> None:
        self.state = CardState.RUNNING
        self.approve_button.setEnabled(False)
        self.reject_button.setEnabled(False)
        row = QHBoxLayout()
        row.addWidget(Spinner(14))
        row.addWidget(label(t("ui.running", self.lang if not self.preview else self.preview.language), "muted"), 1)
        self._col.addLayout(row)

    def set_result(self, result: ExecutionResult) -> None:
        self.state, self.result = CardState.DONE, result
        lang = self.preview.language if self.preview else self.lang
        title = self.preview.title if self.preview else result.action_id
        self._reset()
        icon_name, color = STATUS_STYLE[result.status]
        head = FlowLayout()
        head.addWidget(icon_label(icon_name, color, 16))
        head.add_fill(label(title, "cardTitle", wrap=True), 110)
        self.status_pill = Pill(result.status.value.replace("_", " "), color)
        head.addWidget(flow_group(self.status_pill, *([DemoBadge()] if result.simulated else [])))
        self._col.addLayout(head)
        self.result_label = label(result.message, wrap=True)
        self._col.addWidget(self.result_label)
        for error in result.errors[:3]:
            self._col.addWidget(label(error, "faint", wrap=True))
        if result.recovery and result.status in (ActionStatus.SUCCEEDED, ActionStatus.PARTIAL):
            self._section(t("ui.recovery", lang), [result.recovery], "refresh", PALETTE.text_muted)
        row = FlowLayout(align=Qt.AlignmentFlag.AlignRight)
        row.add_stretch()
        self.follow_button = None
        if result.follow_up == "force_end":
            self.follow_button = button(t("ui.review_force", lang), variant="danger", icon_name="warning")
            self.follow_button.clicked.connect(self.force_clicked.emit)
            row.addWidget(self.follow_button)
        if result.status is ActionStatus.BLOCKED:
            self.follow_button = button(t("ui.review_again", lang), variant="ghost", icon_name="refresh")
            self.follow_button.clicked.connect(self.review_again_clicked.emit)
            row.addWidget(self.follow_button)
        self._col.addLayout(row)

    def set_rejected(self) -> None:
        self.state = CardState.REJECTED
        self.approve_button.setEnabled(False)
        self.reject_button.setEnabled(False)
        lang = self.preview.language if self.preview else self.lang
        self.status_label = label(t("ui.rejected", lang), "muted")
        self._col.addWidget(self.status_label)

    # ------------------------------------------------------------------ helpers
    def _compact_summary(self, preview: ActionPreview) -> None:
        """Why, the expected benefit and the main consequence: enough to decide in one look."""
        lang = preview.language
        for text, icon_name, color, role in (
            (preview.why, "info", PALETTE.text_muted, None),
            (preview.expected_benefit, "trend", PALETTE.ok, "muted"),
            (preview.consequences[0] if preview.consequences else "", "warning", PALETTE.warning, "muted"),
        ):
            if not text:
                continue
            row = QHBoxLayout()
            row.setSpacing(6)
            row.addWidget(icon_label(icon_name, color, 13), alignment=Qt.AlignmentFlag.AlignTop)
            row.addWidget(label(text, role, wrap=True), 1)
            self._col.addLayout(row)
        self.summary_lang = lang

    def _toggle_details(self, shown: bool) -> None:
        if self.details_box is not None:
            self.details_box.setVisible(shown)
        if self.details_button is not None:
            lang = self.preview.language if self.preview else self.lang
            self.details_button.setText(t("ui.hide_details" if shown else "ui.details", lang))

    def _section(self, title: str, items: list[str], icon_name: str, color: str, target=None) -> None:  # noqa: ANN001
        if not items:
            return
        col = target if target is not None else self._col
        col.addWidget(label(title.upper(), "section", wrap=True))
        for text in items:
            row = QHBoxLayout()
            row.setSpacing(6)
            row.addWidget(icon_label(icon_name, color, 13), alignment=Qt.AlignmentFlag.AlignTop)
            row.addWidget(label(text, wrap=True), 1)
            col.addLayout(row)

    def _approve(self) -> None:
        if self.state is CardState.PREVIEW and self.preview is not None and self.preview.can_approve:
            self.approve_button.setEnabled(False)  # guard double clicks
            self.reject_button.setEnabled(False)
            self.approve_clicked.emit()

    def _reject(self) -> None:
        if self.state is CardState.PREVIEW:
            self.approve_button.setEnabled(False)
            self.reject_button.setEnabled(False)
            self.reject_clicked.emit()
