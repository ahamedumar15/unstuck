"""The floating launcher: a small always-on-top round button on the desktop that opens the chat.

It never takes focus (so it does not interrupt what you are typing elsewhere), has no taskbar entry,
snaps to the nearest left or right screen edge after a drag, and shows a dot when the laptop needs
attention. It only reports what happened (clicked, right-clicked, moved): the shell decides what to do.
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QMouseEvent, QPainter, QPaintEvent, QScreen
from PySide6.QtWidgets import QWidget

from app.core.models import HealthState
from app.ui.components.ai_bubble import paint_ai_bubble
from app.ui.styles.theme import PALETTE, tint

LAUNCHER_SIZE = 56
SNAP_MARGIN = 8
CLICK_SLOP = 4  # px: a press that moves further than this is a drag, not a click
DOT_DIAMETER = 10
DOT_RING = 2
DOT_COLORS = {HealthState.WARNING: PALETTE.warning, HealthState.ERROR: PALETTE.error}
DEFAULT_TIP = "Ask Unstuck"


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
        self.setFixedSize(LAUNCHER_SIZE, LAUNCHER_SIZE)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName("Ask Unstuck")
        self.setWindowTitle("Unstuck")
        self.state = HealthState.OK
        self._hover = False
        self._pressed = False
        self._press_global: QPoint | None = None
        self._press_origin = QPoint()
        self._dragging = False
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
        self.setAccessibleDescription(text if state in DOT_COLORS else "")
        self.update()

    @property
    def dot_visible(self) -> bool:
        return self.state in DOT_COLORS

    # ------------------------------------------------------------------ painting
    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        body = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        fill = (PALETTE.accent_pressed if self._pressed else PALETTE.accent_hover if self._hover else PALETTE.accent)
        painter.setBrush(QColor(fill))
        painter.setPen(QColor(tint(PALETTE.bg, 0.55)))  # a hairline that separates it from any wallpaper
        painter.drawEllipse(body)
        paint_ai_bubble(painter, QRectF(self.rect()))
        if self.dot_visible:
            radius = DOT_DIAMETER / 2
            centre = QPointF(self.width() - 10, 10)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(PALETTE.bg))  # ring in the page colour so the dot reads on any wallpaper
            painter.drawEllipse(centre, radius + DOT_RING, radius + DOT_RING)
            painter.setBrush(QColor(DOT_COLORS[self.state]))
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
    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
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
            self.context_menu_requested.emit(event.globalPosition().toPoint())
        elif event.button() is Qt.MouseButton.LeftButton and self._press_global is not None:
            dragged = self._dragging
            self._pressed, self._dragging, self._press_global = False, False, None
            self.update()
            if dragged:
                self._settle()
                screen = self._screen()
                self.position_changed.emit(screen.name(), self.x(), self.y())
            elif self.rect().contains(event.position().toPoint()):
                self.clicked.emit()
        event.accept()

    # ------------------------------------------------------------------ position
    def anchor_rect(self) -> QRect:
        """Global rectangle of the launcher (the chat popup opens beside it)."""
        return QRect(self.pos(), self.size())

    def restore_position(self, saved: dict[str, list[int]]) -> None:
        """Put the launcher back where it was on a screen that still exists, kept inside that screen;
        with nothing usable saved, on the primary screen's right edge, vertically centred."""
        screens = QGuiApplication.screens()
        primary = QGuiApplication.primaryScreen()
        for screen in sorted(screens, key=lambda s: s is not primary):
            xy = saved.get(screen.name())
            if xy and len(xy) == 2:
                self.move(clamp_into(screen.availableGeometry(), QPoint(int(xy[0]), int(xy[1])), self.size()))
                return
        avail = primary.availableGeometry()
        self.move(snap_to_edge(avail, QPoint(avail.right(), avail.y() + (avail.height() - self.height()) // 2),
                               self.size()))

    def _screen(self) -> QScreen:
        return QGuiApplication.screenAt(self.geometry().center()) or QGuiApplication.primaryScreen()

    def _settle(self) -> None:
        """After a drop: onto the nearer side edge of the screen it was dropped on."""
        self.move(snap_to_edge(self._screen().availableGeometry(), self.pos(), self.size()))

    def _watch(self, screen: QScreen) -> None:
        screen.availableGeometryChanged.connect(self._screens_changed)
        screen.geometryChanged.connect(self._screens_changed)

    def _screen_added(self, screen: QScreen) -> None:
        self._watch(screen)
        self._screens_changed()

    def _screens_changed(self, *_: object) -> None:
        """A monitor was unplugged, added or resized: never be left off-screen."""
        self.move(clamp_into(self._screen().availableGeometry(), self.pos(), self.size()))
