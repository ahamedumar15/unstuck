"""Building blocks for the assistant conversation."""

from __future__ import annotations

from collections.abc import Callable
from enum import StrEnum

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from app.core.models import Evidence, EvidenceKind, FixRecommendation, RiskLevel
from app.ui.components.badges import DemoBadge, Pill
from app.ui.components.common import button, icon_label, label
from app.ui.components.responsive_grid import ResponsiveGrid
from app.ui.styles.theme import PALETTE, tint


class Sender(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"


def _avatar() -> QLabel:
    avatar = icon_label("sparkle", PALETTE.violet, 16)
    avatar.setFixedSize(30, 30)
    avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
    avatar.setStyleSheet(f"background: {tint(PALETTE.violet, 0.16)}; border-radius: 15px;")
    return avatar


class MessageRow(QWidget):
    """A message from the user (right) or the assistant (left, with avatar)."""

    def __init__(self, sender: Sender, text: str, *, is_demo: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.sender = sender
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)

        self.bubble = QFrame()
        self.bubble.setObjectName("Bubble")
        bubble_col = QVBoxLayout(self.bubble)
        bubble_col.setContentsMargins(14, 10, 14, 10)
        bubble_col.setSpacing(6)
        if is_demo:
            badge_row = QHBoxLayout()
            badge_row.addWidget(DemoBadge())
            badge_row.addStretch(1)
            bubble_col.addLayout(badge_row)
        self.text_label = label(text, wrap=True)
        self.text_label.setTextFormat(Qt.TextFormat.PlainText)
        if sender is Sender.USER:
            # Wrapped labels collapse to a narrow column. Short messages stay on one line;
            # long ones wrap at a comfortable width.
            longest = max(self.text_label.fontMetrics().horizontalAdvance(line) for line in text.splitlines() or [""])
            if longest < 420:
                self.text_label.setWordWrap(False)
            else:
                self.text_label.setMinimumWidth(420)
        bubble_col.addWidget(self.text_label)
        self.body = bubble_col  # extra content (cards) can be appended here
        self.bubble.setMaximumWidth(640)

        if sender is Sender.USER:
            self.bubble.setStyleSheet(
                f"QFrame#Bubble {{ background: {tint(PALETTE.accent, 0.18)}; border: 1px solid "
                f"{tint(PALETTE.accent, 0.35)}; border-radius: 14px; border-top-right-radius: 4px; }}"
            )
            row.addStretch(1)
            row.addWidget(self.bubble)
        else:
            self.bubble.setStyleSheet(
                f"QFrame#Bubble {{ background: {PALETTE.surface}; border: 1px solid {PALETTE.border};"
                "border-radius: 14px; border-top-left-radius: 4px; }"
            )
            row.addWidget(_avatar(), alignment=Qt.AlignmentFlag.AlignTop)
            row.addWidget(self.bubble, 1)
            row.addStretch(0)


class EvidenceCard(QFrame):
    """Lists evidence, visibly separating what was measured from what is assumed."""

    def __init__(self, evidence: list[Evidence], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("role", "cardInner")
        self.evidence = evidence
        col = QVBoxLayout(self)
        col.setContentsMargins(14, 12, 14, 12)
        col.setSpacing(10)
        head = QHBoxLayout()
        head.addWidget(icon_label("magnifier", PALETTE.accent, 15))
        head.addWidget(label("Evidence", "cardTitle"))
        head.addStretch(1)
        col.addLayout(head)
        for item in evidence:
            observed = item.kind is EvidenceKind.OBSERVED
            row = QHBoxLayout()
            row.setSpacing(10)
            pill = Pill("Observed" if observed else "Assumption", PALETTE.ok if observed else PALETTE.violet)
            pill.setToolTip(
                "Measured on this device." if observed else "Inferred — not proven by a measurement."
            )
            pill.setFixedWidth(92)
            pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
            row.addWidget(pill, alignment=Qt.AlignmentFlag.AlignTop)
            text_col = QVBoxLayout()
            text_col.setSpacing(1)
            text_col.addWidget(label(item.title, wrap=True))
            text_col.addWidget(label(item.detail, "faint", wrap=True))
            row.addLayout(text_col, 1)
            col.addLayout(row)


class Decision(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


_RISK_COLOR = {RiskLevel.LOW: PALETTE.ok, RiskLevel.MEDIUM: PALETTE.warning, RiskLevel.HIGH: PALETTE.error}


class FixCard(QFrame):
    """A single recommended fix with a full preview and explicit approve / reject controls."""

    def __init__(
        self,
        recommendation: FixRecommendation,
        *,
        on_approve: Callable[[], None],
        on_reject: Callable[[], None],
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.recommendation = recommendation
        self.decision = Decision.PENDING
        self.setObjectName("FixCard")
        self.setStyleSheet(
            f"QFrame#FixCard {{ background: {PALETTE.surface_alt}; border: 1px solid {tint(PALETTE.accent, 0.4)};"
            "border-radius: 10px; }"
        )
        col = QVBoxLayout(self)
        col.setContentsMargins(14, 12, 14, 14)
        col.setSpacing(10)

        head = QHBoxLayout()
        head.addWidget(icon_label("wrench", PALETTE.accent, 15))
        head.addWidget(label("Recommended fix", "faint"))
        head.addStretch(1)
        risk = recommendation.risk
        head.addWidget(Pill(f"{risk.value.title()} risk", _RISK_COLOR[risk]))
        head.addWidget(
            Pill("Reversible" if recommendation.reversible else "Not reversible",
                 PALETTE.accent if recommendation.reversible else PALETTE.warning)
        )
        col.addLayout(head)
        col.addWidget(label(recommendation.title, "cardTitle"))
        col.addWidget(label(recommendation.summary, "muted", wrap=True))

        lists = ResponsiveGrid(min_column_width=220, max_columns=2, spacing=16)
        lists.add(self._list("What this will do", recommendation.will_do, "approve", PALETTE.ok))
        lists.add(self._list("What it won't do", recommendation.will_not_do, "shield", PALETTE.text_muted))
        col.addWidget(lists)

        self.actions = QHBoxLayout()
        self.actions.addStretch(1)
        self.reject_button = button("Not now", variant="ghost", icon_name="reject")
        self.approve_button = button("Approve && run", icon_name="approve")  # && = literal &
        self.reject_button.clicked.connect(lambda: self._decide(Decision.REJECTED, on_reject))
        self.approve_button.clicked.connect(lambda: self._decide(Decision.APPROVED, on_approve))
        self.actions.addWidget(self.reject_button)
        self.actions.addWidget(self.approve_button)
        col.addLayout(self.actions)
        self.status_label = label("", "muted", wrap=True)
        self.status_label.hide()
        col.addWidget(self.status_label)

    @staticmethod
    def _list(title: str, items: list[str], icon_name: str, color: str) -> QWidget:
        host = QWidget()
        col = QVBoxLayout(host)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(4)
        col.addWidget(label(title.upper(), "section"))
        for text in items:
            row = QHBoxLayout()
            row.setSpacing(6)
            row.addWidget(icon_label(icon_name, color, 13), alignment=Qt.AlignmentFlag.AlignTop)
            row.addWidget(label(text, wrap=True), 1)
            col.addLayout(row)
        col.addStretch(1)
        return host

    def _decide(self, decision: Decision, callback: Callable[[], None]) -> None:
        if self.decision is not Decision.PENDING:
            return  # a decision is final; guard against double clicks
        self.decision = decision
        self.approve_button.setEnabled(False)
        self.reject_button.setEnabled(False)
        callback()

    def set_status(self, text: str) -> None:
        self.status_label.setText(text)
        self.status_label.show()


class ThinkingIndicator(QWidget):
    """'Analyzing…' row with animated dots."""

    def __init__(self, text: str = "Analyzing your laptop", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        row.addWidget(_avatar())
        self._base = text
        self._dots = 0
        self.text_label = label(text, "muted")
        row.addWidget(self.text_label)
        row.addStretch(1)
        self._timer = QTimer(self)
        self._timer.setInterval(380)
        self._timer.timeout.connect(self._tick)

    def showEvent(self, event) -> None:  # noqa: N802, ANN001
        self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:  # noqa: N802, ANN001
        self._timer.stop()
        super().hideEvent(event)

    def _tick(self) -> None:
        self._dots = (self._dots + 1) % 4
        self.text_label.setText(self._base + "." * self._dots)
