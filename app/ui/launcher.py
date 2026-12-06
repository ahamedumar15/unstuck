"""The floating launcher: a small always-on-top round button on the desktop that opens the chat.

It never takes focus (so it does not interrupt what you are typing elsewhere), has no taskbar entry,
snaps to the nearest left or right screen edge after a drag, and shows a dot when the laptop needs
attention. It only reports what happened (clicked, right-clicked, moved): the shell decides what to do.
"""

from __future__ import annotations

import math
from enum import StrEnum

from PySide6.QtCore import QCoreApplication, QElapsedTimer, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QGuiApplication, QMouseEvent, QPainter, QPaintEvent, QRadialGradient, QScreen
from PySide6.QtWidgets import QWidget

from app.core.models import HealthState
from app.ui.components.ai_bubble import paint_ai_bubble
from app.ui.styles.theme import PALETTE, resolve, tint

LAUNCHER_SIZE = 56  # the circle; every position this class reports or accepts is the circle's
GLOW_MARGIN = 14  # transparent room around the circle for the alert glow (the window is this much bigger)
PULSE_PERIOD_MS = 1800  # a slow breath, well under one flash per second
PULSE_FRAME_MS = 40
PULSE_ALPHA = (0.25, 0.8)
STEADY_ALPHA = 0.55
SNAP_MARGIN = 8
CLICK_SLOP = 4  # px: a press that moves further than this is a drag, not a click
DOT_DIAMETER = 10
DOT_RING = 2
DOT_COLORS = {HealthState.WARNING: PALETTE.warning, HealthState.ERROR: PALETTE.error}
DEFAULT_TIP = "Ask Unstuck"


class AlertGlow(StrEnum):
    OFF = "off"
    PULSE = "pulse"  # a red halo that breathes slowly
    STEADY = "steady"  # a constant red halo


def pulse_alpha(elapsed_ms: int) -> float:
    """Halo strength while pulsing: a smooth breath (cosine ease) between PULSE_ALPHA's limits."""
    lo, hi = PULSE_ALPHA
    phase = (elapsed_ms % PULSE_PERIOD_MS) / PULSE_PERIOD_MS
    return lo + (hi - lo) * (0.5 - 0.5 * math.cos(2 * math.pi * phase))


def snap_to_edge(screen_rect: QRect, point: QPoint, size: QSize, margin: int = SNAP_MARGIN) -> QPoint:
    """Where a widget dropped with its top-left at ``point`` comes to rest: on the nearer of the left and
    right edges of ``screen_rect`` (``margin`` px in), with its vertical position kept fully on screen."""
    left, top = screen_rect.x(), screen_rect.y()
    right, bottom = left + screen_rect.width(), top + screen_rect.height()
    on_left = point.x() + size.width() / 2 < left + screen_rect.width() / 2
    x = left + margin if on_left else right - size.width() - margin
    y = max(top, min(point.y(), bottom - size.height()))
    return QPoint(x, y)


def clamp_into(screen_rect: QRect, point: QPoint, size: QSize) -> QPoint:
    """The nearest position to ``point`` where the whole widget is inside ``screen_rect``."""
    x = max(screen_rect.x(), min(point.x(), screen_rect.x() + screen_rect.width() - size.width()))
    y = max(screen_rect.y(), min(point.y(), screen_rect.y() + screen_rect.height() - size.height()))
    return QPoint(x, y)


class FloatingLauncher(QWidget):
    clicked = Signal()
    context_menu_requested = Signal(QPoint)  # global position
    position_changed = Signal(str, int, int)  # screen name, x, y: once, after a drag has settled

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)  # right-click comes from the mouse events
        self.setFixedSize(LAUNCHER_SIZE + 2 * GLOW_MARGIN, LAUNCHER_SIZE + 2 * GLOW_MARGIN)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName("Ask Unstuck")
        self.setWindowTitle("Unstuck")
        self.state = HealthState.OK
        self._hover = False
        self._pressed = False
        self._press_global: QPoint | None = None
        self._press_origin = QPoint()
        self._dragging = False
        self._issue = ""
        self.alert_glow = AlertGlow.OFF
        self._clock = QElapsedTimer()
        self._pulse = QTimer(self)  # runs only while pulsing and visible
        self._pulse.setInterval(PULSE_FRAME_MS)
        self._pulse.timeout.connect(self.update)
        QCoreApplication.instance().aboutToQuit.connect(self._pulse.stop)
        self.set_status(HealthState.OK, DEFAULT_TIP)
        app = QGuiApplication.instance()
        app.screenAdded.connect(self._screen_added)
        app.screenRemoved.connect(self._screens_changed)
        for screen in app.screens():
            self._watch(screen)

    # ------------------------------------------------------------------ status
    def set_status(self, state: HealthState, tooltip: str) -> None:
        """``tooltip`` is the one-line issue; the dot is hidden when healthy or not in use."""
        self.state = state
        text = tooltip or DEFAULT_TIP
        self.setToolTip(text)
        self._describe(text)
        self.update()

    def _describe(self, issue: str | None = None) -> None:
        if issue is not None:
            self._issue = issue
        if self.alert_glow is not AlertGlow.OFF:
            self.setAccessibleDescription("Problem detected. Click to see the fix.")
        else:
            self.setAccessibleDescription(self._issue if self.state in DOT_COLORS else "")

    def set_alert(self, mode: AlertGlow) -> None:
        """A soft red glow around the icon for a confirmed critical problem (the dot stays as it is)."""
        self.alert_glow = AlertGlow(mode)
        self._describe()
        self._sync_pulse()
        self.update()

    def _sync_pulse(self) -> None:
        if self.alert_glow is AlertGlow.PULSE and self.isVisible():
            if not self._pulse.isActive():
                self._clock.start()
                self._pulse.start()
        else:
            self._pulse.stop()

    def showEvent(self, event) -> None:  # noqa: N802, ANN001
        super().showEvent(event)
        self._sync_pulse()

    def hideEvent(self, event) -> None:  # noqa: N802, ANN001
        super().hideEvent(event)
        self._pulse.stop()

    def _glow_alpha(self) -> float:
        if self.alert_glow is AlertGlow.STEADY:
            return STEADY_ALPHA
        if self.alert_glow is AlertGlow.PULSE:
            return pulse_alpha(self._clock.elapsed() if self._clock.isValid() else 0)
        return 0.0

    @property
    def dot_visible(self) -> bool:
        return self.state in DOT_COLORS

    # ------------------------------------------------------------------ painting
    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        circle = QRectF(self._circle())
        alpha = self._glow_alpha()
        if alpha > 0:  # a halo outside the disc: strongest at its edge, fading to nothing
            reach = LAUNCHER_SIZE / 2 + GLOW_MARGIN
            inner = LAUNCHER_SIZE / 2 / reach
            fade = QRadialGradient(circle.center(), reach)
            red = QColor(PALETTE.error)
            red.setAlphaF(alpha)
            fade.setColorAt(inner, red)
            red.setAlphaF(alpha * 0.35)
            fade.setColorAt(0.5 * (1 + inner), red)
            red.setAlphaF(0)
            fade.setColorAt(1.0, red)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(fade)
            painter.drawEllipse(circle.center(), reach, reach)
        body = circle.adjusted(0.5, 0.5, -0.5, -0.5)
        fill = (PALETTE.accent_pressed if self._pressed else PALETTE.accent_hover if self._hover else PALETTE.accent)
        painter.setBrush(QColor(fill))
        painter.setPen(QColor(tint(PALETTE.bg, 0.55)))  # a hairline that separates it from any wallpaper
        painter.drawEllipse(body)
        paint_ai_bubble(painter, circle)
        if self.dot_visible:
            radius = DOT_DIAMETER / 2
            centre = QPointF(circle.right() - 10, circle.top() + 10)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(PALETTE.bg))  # ring in the page colour so the dot reads on any wallpaper
            painter.drawEllipse(centre, radius + DOT_RING, radius + DOT_RING)
            painter.setBrush(QColor(resolve(DOT_COLORS[self.state])))
            painter.drawEllipse(centre, radius, radius)
        painter.end()

    def enterEvent(self, event) -> None:  # noqa: N802, ANN001
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802, ANN001
        self._hover = False
        self.update()
        super().leaveEvent(event)

    # ------------------------------------------------------------------ mouse: click, drag, right-click
    def _on_disc(self, event: QMouseEvent) -> bool:
        """The glow margin is not part of the button: a press there is ignored."""
        d = event.position() - QPointF(self._circle().center())
        return d.x() ** 2 + d.y() ** 2 <= (LAUNCHER_SIZE / 2) ** 2

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if not self._on_disc(event):
            event.ignore()
            return
        if event.button() is Qt.MouseButton.LeftButton:
            self._pressed, self._dragging = True, False
            self._press_global = event.globalPosition().toPoint()
            self._press_origin = self.pos()
            self.update()
        event.accept()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._press_global is None:
            return
        delta = event.globalPosition().toPoint() - self._press_global
        if not self._dragging and delta.x() ** 2 + delta.y() ** 2 > CLICK_SLOP**2:
            self._dragging = True
        if self._dragging:
            self.move(self._press_origin + delta)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() is Qt.MouseButton.RightButton:
            if not self._on_disc(event):
                event.ignore()
                return
            self.context_menu_requested.emit(event.globalPosition().toPoint())
        elif event.button() is Qt.MouseButton.LeftButton and self._press_global is not None:
            dragged = self._dragging
            self._pressed, self._dragging, self._press_global = False, False, None
            self.update()
            if dragged:
                self._settle()
                screen = self._screen()
                self.position_changed.emit(screen.name(), self.circle_pos().x(), self.circle_pos().y())
            elif self._on_disc(event):
                self.clicked.emit()
        event.accept()

    # ------------------------------------------------------------------ position
    def anchor_rect(self) -> QRect:
        """Global rectangle of the launcher (the chat popup opens beside it)."""
        return QRect(self.circle_pos(), self._circle().size())

    def _circle(self) -> QRect:
        return QRect(GLOW_MARGIN, GLOW_MARGIN, LAUNCHER_SIZE, LAUNCHER_SIZE)

    def circle_pos(self) -> QPoint:
        """Global top-left of the circle (what is saved, restored and snapped; the window is bigger)."""
        return self.pos() + QPoint(GLOW_MARGIN, GLOW_MARGIN)

    def move_circle(self, point: QPoint) -> None:
        self.move(point - QPoint(GLOW_MARGIN, GLOW_MARGIN))

    def restore_position(self, saved: dict[str, list[int]]) -> None:
        """Put the launcher back where it was on a screen that still exists, kept inside that screen;
        with nothing usable saved, on the primary screen's right edge, vertically centred."""
        screens = QGuiApplication.screens()
        primary = QGuiApplication.primaryScreen()
        for screen in sorted(screens, key=lambda s: s is not primary):
            xy = saved.get(screen.name())
            if xy and len(xy) == 2:
                self.move_circle(clamp_into(screen.availableGeometry(), QPoint(int(xy[0]), int(xy[1])),
                                            self._circle().size()))
                return
        avail = primary.availableGeometry()
        size = self._circle().size()
        self.move_circle(snap_to_edge(avail, QPoint(avail.right(), avail.y() + (avail.height() - size.height()) // 2),
                                      size))

    def _screen(self) -> QScreen:
        return QGuiApplication.screenAt(self.anchor_rect().center()) or QGuiApplication.primaryScreen()

    def _settle(self) -> None:
        """After a drop: onto the nearer side edge of the screen it was dropped on."""
        self.move_circle(snap_to_edge(self._screen().availableGeometry(), self.circle_pos(), self._circle().size()))

    def _watch(self, screen: QScreen) -> None:
        screen.availableGeometryChanged.connect(self._screens_changed)
        screen.geometryChanged.connect(self._screens_changed)

    def _screen_added(self, screen: QScreen) -> None:
        self._watch(screen)
        self._screens_changed()

    def _screens_changed(self, *_: object) -> None:
        """A monitor was unplugged, added or resized: never be left off-screen."""
        self.move_circle(clamp_into(self._screen().availableGeometry(), self.circle_pos(), self._circle().size()))
