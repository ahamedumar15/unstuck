"""Loading, empty, error and disconnected states, shared by every page."""

from __future__ import annotations

from collections.abc import Callable
from enum import StrEnum

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from app.ui.components.common import button, icon_label, label
from app.ui.styles.theme import PALETTE


class StateKind(StrEnum):
    LOADING = "loading"
    EMPTY = "empty"
    ERROR = "error"
    DISCONNECTED = "disconnected"


_ICON: dict[StateKind, tuple[str, str]] = {
    StateKind.EMPTY: ("empty", PALETTE.text_faint),
    StateKind.ERROR: ("error", PALETTE.error),
    StateKind.DISCONNECTED: ("offline", PALETTE.warning),
}


class Spinner(QWidget):
    """A lightweight indeterminate spinner (painted arc)."""

    def __init__(self, size: int = 28, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(size, size)
        self._angle = 0
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)

    def showEvent(self, event) -> None:  # noqa: N802, ANN001
        self._timer.start()
        super().showEvent(event)

    def hideEvent(self, event) -> None:  # noqa: N802, ANN001
        self._timer.stop()
        super().hideEvent(event)

    def _tick(self) -> None:
        self._angle = (self._angle + 6) % 360
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(3, 3, self.width() - 6, self.height() - 6)
        track = QPen(QColor(PALETTE.border_strong), 3)
        painter.setPen(track)
        painter.drawEllipse(rect)
        arc = QPen(QColor(PALETTE.accent), 3)
        arc.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(arc)
        painter.drawArc(rect, -self._angle * 16, 100 * 16)


class StateView(QWidget):
    """Centered message with icon (or spinner), optional detail and an optional action."""

    def __init__(
        self,
        kind: StateKind,
        title: str,
        message: str = "",
        *,
        action_text: str | None = None,
        on_action: Callable[[], None] | None = None,
        compact: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.kind = kind
        self.setObjectName(f"State_{kind.value}")
        col = QVBoxLayout(self)
        margin = 12 if compact else 40
        col.setContentsMargins(margin, margin, margin, margin)
        col.setSpacing(8)
        col.addStretch(1)

        holder = QHBoxLayout()
        holder.addStretch(1)
        if kind is StateKind.LOADING:
            holder.addWidget(Spinner(22 if compact else 30))
        else:
            name, color = _ICON[kind]
            holder.addWidget(icon_label(name, color, 24 if compact else 34))
        holder.addStretch(1)
        col.addLayout(holder)

        self.title_label = label(title, "cardTitle")
        self.title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        col.addWidget(self.title_label)
        if message:
            # Full-width, centre-aligned text: wrapping labels inside stretch rows collapse to
            # a narrow column, so margins limit the line length instead.
            self.message_label = label(message, "muted", wrap=True)
            self.message_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.message_label.setContentsMargins(0 if compact else 60, 0, 0 if compact else 60, 0)
            col.addWidget(self.message_label)

        self.action_button = None
        if action_text and on_action:
            self.action_button = button(action_text, variant="ghost")
            self.action_button.clicked.connect(on_action)
            row = QHBoxLayout()
            row.addStretch(1)
            row.addWidget(self.action_button)
            row.addStretch(1)
            col.addSpacing(4)
            col.addLayout(row)
        col.addStretch(1)
