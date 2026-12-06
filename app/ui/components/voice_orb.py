"""The Voice Mode orb: one animated circle that shows what Unstuck is doing.

Idle breathes slowly, Listening swells with your voice, Processing turns a shimmering arc around it,
Speaking sends out ripples, Interrupted collapses and springs back, Muted dims and Error turns red.
Drawn with QPainter (no extra dependencies). The animation only runs while the widget is visible.
"""

from __future__ import annotations

import math
from enum import StrEnum

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeyEvent, QMouseEvent, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QSizePolicy, QWidget

from app.ui.styles.theme import PALETTE, resolve

FRAME_MS = 33
SMOOTHING = 0.25  # how quickly the shown loudness follows the real one (0..1 per frame)


class OrbState(StrEnum):
    IDLE = "idle"
    LISTENING = "listening"
    PROCESSING = "processing"
    SPEAKING = "speaking"
    INTERRUPTED = "interrupted"
    MUTED = "muted"
    ERROR = "error"


STATE_COLOR = {
    OrbState.IDLE: PALETTE.accent, OrbState.LISTENING: PALETTE.accent, OrbState.PROCESSING: PALETTE.accent_hover,
    OrbState.SPEAKING: PALETTE.violet, OrbState.INTERRUPTED: PALETTE.warning, OrbState.MUTED: PALETTE.text_faint,
    OrbState.ERROR: PALETTE.error,
}


class VoiceOrb(QWidget):
    clicked = Signal()  # a tap on the orb, or Space / Enter while it has focus

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.state = OrbState.IDLE
        self._level = 0.0  # real loudness, 0..1
        self._shown = 0.0  # smoothed loudness that is drawn
        self._phase = 0.0  # 0..1, advances every frame
        self._spring = 1.0  # Interrupted: size factor springing back to 1
        self.setMinimumSize(120, 120)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName("Voice mode orb")
        self._timer = QTimer(self)
        self._timer.setInterval(FRAME_MS)
        self._timer.timeout.connect(self.step)

    # ------------------------------------------------------------------ control
    def set_state(self, state: OrbState) -> None:
        if state is self.state:
            return
        self.state = state
        self._spring = 0.55 if state is OrbState.INTERRUPTED else self._spring
        self.setAccessibleDescription(f"State: {state.value}. Tap to interrupt or reconnect.")
        self.update()

    def set_level(self, level: float) -> None:
        self._level = max(0.0, min(1.0, level))

    def step(self) -> None:
        """Advance the animation one frame (the timer calls this; tests call it directly)."""
        self._phase = (self._phase + 0.018) % 1.0
        target = self._level if self.state in (OrbState.LISTENING, OrbState.SPEAKING) else 0.0
        self._shown += (target - self._shown) * SMOOTHING
        self._spring += (1.0 - self._spring) * 0.18
        self.update()

    # ------------------------------------------------------------------ events
    def showEvent(self, event) -> None:  # noqa: N802, ANN001
        super().showEvent(event)
        self._timer.start()

    def hideEvent(self, event) -> None:  # noqa: N802, ANN001
        super().hideEvent(event)
        self._timer.stop()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() is Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.clicked.emit()
            event.accept()
            return
        super().keyPressEvent(event)

    # ------------------------------------------------------------------ painting
    def paintEvent(self, event) -> None:  # noqa: N802, ANN001
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        centre = QPointF(self.width() / 2, self.height() / 2)
        base = min(self.width(), self.height()) * 0.5
        state, phase = self.state, self._phase
        color = QColor(resolve(STATE_COLOR[state]))

        # size: breathing when idle, swelling with the voice when listening or speaking
        breathe = 0.04 * math.sin(phase * 2 * math.pi)
        radius = base * 0.46 * (1 + breathe + 0.30 * self._shown) * self._spring
        if state is OrbState.MUTED:
            radius = base * 0.42

        # soft glow
        glow = QRadialGradient(centre, radius * 1.9)
        strength = 0.18 if state is OrbState.MUTED else 0.38 + 0.3 * self._shown
        glow.setColorAt(0.0, _alpha(color, strength))
        glow.setColorAt(1.0, _alpha(color, 0.0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(centre, radius * 1.9, radius * 1.9)

        if state is OrbState.SPEAKING:  # ripples spreading outwards
            for i in range(3):
                t = (phase * 2 + i / 3) % 1.0
                painter.setPen(QPen(_alpha(color, 0.55 * (1 - t)), 2))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                ring = radius * (1.05 + 0.75 * t)
                painter.drawEllipse(centre, ring, ring)

        if state is OrbState.PROCESSING:  # a shimmering arc turning around the orb
            pen = QPen(_alpha(color.lighter(130), 0.9), 3)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            ring = radius * 1.3
            painter.drawArc(QRectF(centre.x() - ring, centre.y() - ring, 2 * ring, 2 * ring),
                            int(-phase * 360 * 16 * 2), 100 * 16)

        # the orb itself: a lit sphere
        core = QRadialGradient(QPointF(centre.x() - radius * 0.3, centre.y() - radius * 0.35), radius * 1.25)
        core.setColorAt(0.0, color.lighter(150))
        core.setColorAt(0.55, color)
        core.setColorAt(1.0, color.darker(160))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(core)
        painter.drawEllipse(centre, radius, radius)

        if self.hasFocus():
            painter.setPen(QPen(QColor(PALETTE.text), 1.5, Qt.PenStyle.DotLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(centre, radius * 1.12, radius * 1.12)
        painter.end()


def _alpha(color: QColor, alpha: float) -> QColor:
    out = QColor(color)
    out.setAlphaF(max(0.0, min(1.0, alpha)))
    return out
