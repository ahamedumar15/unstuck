"""Building blocks for the assistant conversation."""

from __future__ import annotations

from enum import StrEnum

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from app.ui.components.badges import DemoBadge
from app.ui.components.common import icon_label, label, logo_label
from app.ui.styles.theme import PALETTE, tint


class Sender(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"


def _avatar() -> QLabel:
    return logo_label(30)  # Unstuck's replies carry the app logo


class MessageRow(QWidget):
    """A message from the user (right) or the assistant (left, with avatar)."""

    def __init__(self, sender: Sender, text: str, *, is_demo: bool = False, caption: str | None = None,
                 spoken: bool = False, compact: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.sender = sender
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6 if compact else 10)

        self.bubble = QFrame()
        self.bubble.setObjectName("Bubble")
        bubble_col = QVBoxLayout(self.bubble)
        bubble_col.setContentsMargins(*((9, 8, 9, 8) if compact else (14, 10, 14, 10)))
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
            if compact:  # narrow host: always wrap, never force more width than a phone-sized popup has
                self.text_label.setMinimumWidth(min(longest + 4, 220))
            elif longest < 420:
                self.text_label.setWordWrap(False)
            else:
                self.text_label.setMinimumWidth(420)
        self.spoken = spoken
        if spoken:
            # A voice message: a mic icon beside the label; the recognised words are not shown.
            voice_row = QHBoxLayout()
            voice_row.setSpacing(6)
            voice_row.addWidget(icon_label("mic", PALETTE.accent, 16))
            voice_row.addWidget(self.text_label)
            self.setToolTip("Sent by voice. The recording itself was not kept.")
            self.text_label.setAccessibleName(text)
            bubble_col.addLayout(voice_row)
        else:
            bubble_col.addWidget(self.text_label)
        # An English caption can be added underneath (si/ta replies).
        self.caption_label = None
        if caption:
            self.caption_label = label(caption, "faint", wrap=True)
            self.caption_label.setTextFormat(Qt.TextFormat.PlainText)
            bubble_col.addWidget(self.caption_label)
        self.body = bubble_col  # extra content (cards) can be appended here
        self.bubble.setMaximumWidth(640)

        self.apply_theme()
        if sender is Sender.USER:
            row.addStretch(1)
            row.addWidget(self.bubble)
        else:
            if not compact:  # the popup header already says who is talking; the width is better spent on content
                row.addWidget(_avatar(), alignment=Qt.AlignmentFlag.AlignTop)
            row.addWidget(self.bubble, 1)
            row.addStretch(0)

    def apply_theme(self) -> None:
        if self.sender is Sender.USER:
            self.bubble.setStyleSheet(
                f"QFrame#Bubble {{ background: {tint(PALETTE.accent, 0.18)}; border: 1px solid "
                f"{tint(PALETTE.accent, 0.35)}; border-radius: 14px; border-top-right-radius: 4px; }}"
            )
        else:
            self.bubble.setStyleSheet(
                f"QFrame#Bubble {{ background: {PALETTE.surface}; border: 1px solid {PALETTE.border};"
                "border-radius: 14px; border-top-left-radius: 4px; }"
            )


class ThinkingIndicator(QWidget):
    """'Analyzing…' row with animated dots."""

    def __init__(self, text: str = "Analyzing your laptop", parent: QWidget | None = None, *,
                 compact: bool = False) -> None:
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6 if compact else 10)
        if not compact:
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
