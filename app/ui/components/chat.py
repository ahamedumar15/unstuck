"""Building blocks for the assistant conversation."""

from __future__ import annotations

from enum import StrEnum

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from app.ui.components.badges import DemoBadge
from app.ui.components.common import icon_label, label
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

    def __init__(self, sender: Sender, text: str, *, is_demo: bool = False, caption: str | None = None,
                 spoken: bool = False, parent: QWidget | None = None) -> None:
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
        self.text_label.setVisible(bool(text))
        if sender is Sender.USER:
            # Wrapped labels collapse to a narrow column. Short messages stay on one line;
            # long ones wrap at a comfortable width.
            longest = max(self.text_label.fontMetrics().horizontalAdvance(line) for line in text.splitlines() or [""])
            if longest < 420:
                self.text_label.setWordWrap(False)
            else:
                self.text_label.setMinimumWidth(420)
        bubble_col.addWidget(self.text_label)
        # The original words are always kept; an English caption is added underneath (si/ta).
        self.caption_label = None
        if caption:
            self.caption_label = label(caption, "faint", wrap=True)
            self.caption_label.setTextFormat(Qt.TextFormat.PlainText)
            bubble_col.addWidget(self.caption_label)
        self.spoken = spoken
        if spoken:
            marker = label("🎙 spoken", "faint")
            marker.setToolTip("Sent by voice. The recording itself was not kept.")
            bubble_col.addWidget(marker, alignment=Qt.AlignmentFlag.AlignRight)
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
