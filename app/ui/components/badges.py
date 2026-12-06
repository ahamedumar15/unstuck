"""Pills and status badges."""

from __future__ import annotations

from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QWidget

from app.core.models import HealthState, VerificationVerdict
from app.ui.styles.theme import PALETTE, STATE_COLORS, STATE_LABELS, VERDICT_STYLE, resolve, tint


class Pill(QLabel):
    """A compact rounded label tinted with ``color``."""

    def __init__(self, text: str, color: str, parent: QWidget | None = None) -> None:
        super().__init__(text, parent)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.set_color(color)

    def set_color(self, color: str) -> None:
        self._color = color
        self.apply_theme()

    def apply_theme(self) -> None:
        color = resolve(self._color)
        self.setStyleSheet(
            f"background: {tint(color, 0.16)}; color: {color}; border: 1px solid {tint(color, 0.35)};"
            "border-radius: 9px; padding: 1px 8px; font-size: 8.5pt; font-weight: 600;"
        )


class DemoBadge(Pill):
    """Marks sample data. Every demo value on screen carries one of these."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__("DEMO DATA", PALETTE.demo, parent)
        self.setObjectName("DemoBadge")
        self.setToolTip("Sample data for demonstration — not measured on this device.")


def verdict_pill(verdict: VerificationVerdict) -> Pill:
    text, color = VERDICT_STYLE[verdict]
    return Pill(text, color)


class StatusBadge(QWidget):
    """A coloured dot + label for a HealthState."""

    def __init__(self, state: HealthState, parent: QWidget | None = None, text: str | None = None) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        self._dot = QLabel()
        self._dot.setFixedSize(8, 8)
        self._label = QLabel()
        layout.addWidget(self._dot)
        layout.addWidget(self._label)
        self.set_state(state, text)

    def set_state(self, state: HealthState, text: str | None = None) -> None:
        self.state = state
        self._label.setText(text or STATE_LABELS[state])
        self.apply_theme()

    def apply_theme(self) -> None:
        color = resolve(STATE_COLORS[self.state])
        self._dot.setStyleSheet(f"background: {color}; border-radius: 4px;")
        self._label.setStyleSheet(f"color: {color}; font-weight: 600;")

    @property
    def text(self) -> str:
        return self._label.text()
