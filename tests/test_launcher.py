"""The floating launcher: click, drag, snap, status dot, position restore. Offscreen: there is one
800x600 screen, so multi-monitor behaviour is covered by the pure functions and by signals."""

from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QSize, Qt
from PySide6.QtGui import QColor, QGuiApplication, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app.core.models import HealthState
from app.ui.launcher import FloatingLauncher, clamp_into, snap_to_edge
from app.ui.styles.theme import PALETTE

pytestmark = pytest.mark.gui

SCREEN = QRect(0, 0, 1920, 1080)
SIZE = QSize(56, 56)


@pytest.fixture
def launcher(qtbot) -> FloatingLauncher:
    widget = FloatingLauncher()
    qtbot.addWidget(widget)
    widget.show()
    return widget


def _mouse(widget: FloatingLauncher, kind: QEvent.Type, global_pos: QPoint, button=Qt.MouseButton.LeftButton,
           buttons=Qt.MouseButton.LeftButton) -> None:
    local = QPointF(global_pos - widget.pos())
    QApplication.sendEvent(widget, QMouseEvent(kind, local, QPointF(global_pos), button, buttons,
                                               Qt.KeyboardModifier.NoModifier))


def _drag(widget: FloatingLauncher, dx: int, dy: int) -> None:
    start = widget.pos() + QPoint(28, 28)
    _mouse(widget, QEvent.Type.MouseButtonPress, start)
    _mouse(widget, QEvent.Type.MouseMove, start + QPoint(dx // 2, dy // 2), Qt.MouseButton.NoButton)
    _mouse(widget, QEvent.Type.MouseMove, start + QPoint(dx, dy), Qt.MouseButton.NoButton)
    _mouse(widget, QEvent.Type.MouseButtonRelease, start + QPoint(dx, dy), buttons=Qt.MouseButton.NoButton)


# --- pure placement -------------------------------------------------------------------------------


@pytest.mark.parametrize(("drop", "expected"), [
    (QPoint(100, 400), QPoint(8, 400)),  # nearer the left edge
    (QPoint(1700, 400), QPoint(1920 - 56 - 8, 400)),  # nearer the right edge
    (QPoint(960 - 28 - 1, 400), QPoint(8, 400)),  # centre of the widget just left of the middle
    (QPoint(960 - 28 + 1, 400), QPoint(1920 - 56 - 8, 400)),  # and just right of it
    (QPoint(500, -90), QPoint(8, 0)),  # fully inside vertically: top
    (QPoint(1800, 5000), QPoint(1920 - 56 - 8, 1080 - 56)),  # bottom
])
def test_snap_to_edge(drop: QPoint, expected: QPoint) -> None:
    assert snap_to_edge(SCREEN, drop, SIZE) == expected


def test_snap_to_edge_is_relative_to_the_screen_and_margin() -> None:
    second = QRect(1920, 100, 1280, 720)  # a monitor to the right, with an offset
    assert snap_to_edge(second, QPoint(1930, 50), SIZE, margin=12) == QPoint(1920 + 12, 100)
    assert snap_to_edge(second, QPoint(3100, 900), SIZE, margin=12) == QPoint(1920 + 1280 - 56 - 12, 100 + 720 - 56)


def test_clamp_into_keeps_the_whole_widget_inside() -> None:
    assert clamp_into(SCREEN, QPoint(-30, 2000), SIZE) == QPoint(0, 1080 - 56)
    assert clamp_into(SCREEN, QPoint(5000, -5), SIZE) == QPoint(1920 - 56, 0)
    assert clamp_into(SCREEN, QPoint(300, 300), SIZE) == QPoint(300, 300)


# --- window behaviour -------------------------------------------------------------------------------


def test_window_flags_size_and_accessibility(launcher: FloatingLauncher) -> None:
    flags = launcher.windowFlags()
    for flag in (Qt.WindowType.Tool, Qt.WindowType.FramelessWindowHint, Qt.WindowType.WindowStaysOnTopHint,
                 Qt.WindowType.WindowDoesNotAcceptFocus):
        assert flags & flag
    assert launcher.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    assert launcher.size() == SIZE
    assert launcher.accessibleName() == "Ask Unstuck" and launcher.toolTip() == "Ask Unstuck"
    assert launcher.cursor().shape() is Qt.CursorShape.PointingHandCursor
    assert launcher.anchor_rect() == QRect(launcher.pos(), SIZE)


def test_a_click_emits_clicked(qtbot, launcher: FloatingLauncher) -> None:
    with qtbot.waitSignal(launcher.clicked, timeout=1000):
        QTest.mouseClick(launcher, Qt.MouseButton.LeftButton)


def test_a_small_wobble_is_still_a_click_but_a_drag_is_not(qtbot, launcher: FloatingLauncher) -> None:
    launcher.move(300, 300)
    clicks, moves = [], []
    launcher.clicked.connect(lambda: clicks.append(1))
    launcher.position_changed.connect(lambda *a: moves.append(a))
    _drag(launcher, 3, 2)  # 3.6 px
    assert clicks == [1] and moves == [] and launcher.pos() == QPoint(300, 300)
    _drag(launcher, 5, 0)  # more than 4 px
    assert clicks == [1] and len(moves) == 1


def test_drag_snaps_to_the_nearest_side_and_reports_once_after_release(qtbot, launcher: FloatingLauncher) -> None:
    avail = QGuiApplication.primaryScreen().availableGeometry()
    launcher.move(avail.center())
    moves = []
    launcher.position_changed.connect(lambda *a: moves.append(a))
    start = launcher.pos() + QPoint(28, 28)
    _mouse(launcher, QEvent.Type.MouseButtonPress, start)
    for step in range(1, 6):
        _mouse(launcher, QEvent.Type.MouseMove, start + QPoint(-60 * step, 10), Qt.MouseButton.NoButton)
    assert moves == []  # never while dragging
    _mouse(launcher, QEvent.Type.MouseButtonRelease, start + QPoint(-300, 10), buttons=Qt.MouseButton.NoButton)
    name = QGuiApplication.primaryScreen().name()
    assert moves == [(name, avail.x() + 8, launcher.y())]
    assert launcher.x() == avail.x() + 8 and avail.y() <= launcher.y() <= avail.bottom() - 56


def test_right_click_asks_for_the_menu_with_the_global_position(qtbot, launcher: FloatingLauncher) -> None:
    got = []
    launcher.context_menu_requested.connect(got.append)
    clicks = []
    launcher.clicked.connect(lambda: clicks.append(1))
    QTest.mouseClick(launcher, Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, QPoint(10, 12))
    assert got == [launcher.mapToGlobal(QPoint(10, 12))] and clicks == []


# --- status dot -------------------------------------------------------------------------------------


def _dot_pixel(launcher: FloatingLauncher) -> QColor:
    return QColor(launcher.grab().toImage().pixel(46, 10))


@pytest.mark.parametrize(("state", "color"), [(HealthState.WARNING, PALETTE.warning),
                                              (HealthState.ERROR, PALETTE.error)])
def test_dot_shows_for_warning_and_error(launcher: FloatingLauncher, state: HealthState, color: str) -> None:
    launcher.set_status(state, "CPU is at 96%")
    assert launcher.dot_visible and launcher.toolTip() == "CPU is at 96%"
    assert _dot_pixel(launcher).name() == color


@pytest.mark.parametrize("state", [HealthState.OK, HealthState.SKIPPED])
def test_no_dot_when_healthy_and_tooltip_falls_back(launcher: FloatingLauncher, state: HealthState) -> None:
    launcher.set_status(HealthState.ERROR, "Disk is full")
    launcher.set_status(state, "")
    assert not launcher.dot_visible and launcher.toolTip() == "Ask Unstuck"
    assert _dot_pixel(launcher).name() not in (PALETTE.warning, PALETTE.error)


def test_hover_and_press_change_the_fill(launcher: FloatingLauncher) -> None:
    def disc() -> str:  # a pixel inside the disc, away from the bubble
        return QColor(launcher.grab().toImage().pixel(6, 28)).name()

    QApplication.sendEvent(launcher, QEvent(QEvent.Type.Leave))  # the offscreen cursor starts over the widget
    assert disc() == PALETTE.accent
    QApplication.sendEvent(launcher, QEvent(QEvent.Type.Enter))
    assert disc() == PALETTE.accent_hover
    _mouse(launcher, QEvent.Type.MouseButtonPress, launcher.pos() + QPoint(28, 28))
    assert disc() == PALETTE.accent_pressed
    _mouse(launcher, QEvent.Type.MouseButtonRelease, launcher.pos() + QPoint(28, 28), buttons=Qt.MouseButton.NoButton)
    QApplication.sendEvent(launcher, QEvent(QEvent.Type.Leave))
    assert disc() == PALETTE.accent


# --- position -----------------------------------------------------------------------------------------


def test_default_position_is_the_right_edge_vertically_centred(launcher: FloatingLauncher) -> None:
    launcher.restore_position({})
    avail = QGuiApplication.primaryScreen().availableGeometry()
    assert launcher.x() == avail.x() + avail.width() - 56 - 8
    assert launcher.y() == avail.y() + (avail.height() - 56) // 2


def test_saved_position_is_restored_and_clamped_on_the_screen(launcher: FloatingLauncher) -> None:
    screen = QGuiApplication.primaryScreen()
    avail = screen.availableGeometry()
    launcher.restore_position({screen.name(): [avail.x() + 20, avail.y() + 90]})
    assert launcher.pos() == QPoint(avail.x() + 20, avail.y() + 90)
    launcher.restore_position({screen.name(): [99999, -400]})  # the spot is off-screen now
    assert launcher.pos() == QPoint(avail.right() + 1 - 56, avail.y())


def test_a_saved_position_for_a_screen_that_is_gone_uses_the_default(launcher: FloatingLauncher) -> None:
    launcher.restore_position({"DISPLAY9-gone": [10, 10]})
    avail = QGuiApplication.primaryScreen().availableGeometry()
    assert launcher.x() == avail.x() + avail.width() - 56 - 8


def test_it_comes_back_on_screen_when_a_monitor_goes_away(qtbot, launcher: FloatingLauncher) -> None:
    screen = QGuiApplication.primaryScreen()
    launcher.move(5000, 4000)  # where a second monitor used to be
    QGuiApplication.instance().screenRemoved.emit(screen)
    assert screen.availableGeometry().contains(launcher.geometry())
