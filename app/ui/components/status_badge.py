"""A coloured status dot + label."""

from __future__ import annotations

from PySide6.QtWidgets import QHBoxLayout, QLabel, QWidget

from app.core.models import HealthState
from app.ui.styles.theme import STATE_COLORS, STATE_LABELS


class StatusBadge(QWidget):
    def __init__(self, state: HealthState, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self._dot = QLabel()
        self._dot.setFixedSize(10, 10)
        self._label = QLabel()
        layout.addWidget(self._dot)
        layout.addWidget(self._label)
        self.set_state(state)

    def set_state(self, state: HealthState) -> None:
        color = STATE_COLORS[state]
        self.state = state
        self._dot.setStyleSheet(f"background: {color}; border-radius: 5px;")
        self._label.setText(STATE_LABELS[state])
        self._label.setStyleSheet(f"color: {color}; font-weight: 600;")
