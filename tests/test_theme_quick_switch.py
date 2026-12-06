"""The sidebar's one-click Light/Dark switch: saves the other theme, re-themes the app, and leaves other unsaved
Settings edits alone."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QApplication

from app.config import ThemeMode
from app.core.events import EventNames
from app.core.orchestrator import AppContext
from app.ui.components.chart import apply_chart_defaults
from app.ui.icons import clear_icon_cache
from app.ui.main_window import MainWindow
from app.ui.services import PageKey
from app.ui.styles.theme import DARK_PALETTE, LIGHT_PALETTE, active_palette
from app.ui.styles.theme_manager import ThemeManager

pytestmark = pytest.mark.gui


class _Hints(QObject):
    """QStyleHints stand-in: the scheme Windows reports, and the app's override."""

    colorSchemeChanged = Signal(Qt.ColorScheme)  # noqa: N815 — Qt's name

    def __init__(self, windows: Qt.ColorScheme) -> None:
        super().__init__()
        self.windows, self.override = windows, None

    def colorScheme(self) -> Qt.ColorScheme:  # noqa: N802
        return self.override if self.override is not None else self.windows

    def setColorScheme(self, scheme: Qt.ColorScheme) -> None:  # noqa: N802
        self.override = scheme

    def unsetColorScheme(self) -> None:  # noqa: N802
        self.override = None


def _window(qtbot, ctx: AppContext, windows: Qt.ColorScheme) -> Iterator[MainWindow]:  # noqa: ANN001
    app = QApplication.instance()
    css = app.styleSheet()
    manager = ThemeManager(app, ctx, style_hints=_Hints(windows))
    manager.apply()
    window = MainWindow(ctx)
    window.live_timer.stop()
    qtbot.addWidget(window)
    window.resize(1280, 820)
    window.show()
    yield window
    window.dispose()
    manager.dispose()
    app.setStyleSheet(css)
    clear_icon_cache()
    apply_chart_defaults()


@pytest.fixture
def window(qtbot, ctx: AppContext) -> Iterator[MainWindow]:  # noqa: ANN001
    yield from _window(qtbot, ctx, Qt.ColorScheme.Unknown)  # Match Windows, Windows says nothing: Dark


@pytest.fixture
def light_windows(qtbot, ctx: AppContext) -> Iterator[MainWindow]:  # noqa: ANN001
    yield from _window(qtbot, ctx, Qt.ColorScheme.Light)  # Match Windows, Windows says Light


def _click(qtbot, window: MainWindow) -> None:  # noqa: ANN001
    qtbot.mouseClick(window.sidebar.theme_button, Qt.MouseButton.LeftButton)


def test_one_click_switches_and_saves_the_theme_both_ways(qtbot, window: MainWindow, ctx: AppContext) -> None:  # noqa: ANN001
    button = window.sidebar.theme_button
    assert active_palette() is DARK_PALETTE
    assert button.isVisible() and button.toolTip() == "Switch to light theme"
    assert button.property("themeIcon") == "theme_light"

    saved: list[list[str]] = []
    ctx.events.subscribe(EventNames.SETTINGS_CHANGED, lambda e: saved.append(e.payload["changed"]))
    _click(qtbot, window)
    assert active_palette() is LIGHT_PALETTE
    assert ctx.settings.theme is ThemeMode.LIGHT and ctx.repos.preferences.get_all()["theme"] == "light"
    assert button.toolTip() == "Switch to dark theme" and button.accessibleName() == "Switch to dark theme"
    assert button.property("themeIcon") == "theme_dark"

    _click(qtbot, window)
    assert active_palette() is DARK_PALETTE and ctx.settings.theme is ThemeMode.DARK
    assert button.property("themeIcon") == "theme_light"
    assert saved == [["theme"], ["theme"]]  # saved like any setting (audited), nothing else changed


def test_from_match_windows_it_switches_to_the_opposite_of_what_shows(
        qtbot, light_windows: MainWindow, ctx: AppContext) -> None:  # noqa: ANN001
    assert ctx.settings.theme is ThemeMode.SYSTEM and active_palette() is LIGHT_PALETTE
    assert light_windows.sidebar.theme_button.toolTip() == "Switch to dark theme"
    _click(qtbot, light_windows)
    assert ctx.settings.theme is ThemeMode.DARK and active_palette() is DARK_PALETTE


def test_settings_shows_the_new_theme_and_keeps_other_unsaved_edits(
        qtbot, window: MainWindow, ctx: AppContext) -> None:  # noqa: ANN001
    window.navigate(PageKey.SETTINGS, animate=False)
    page = window.pages[PageKey.SETTINGS]
    page.user_name_edit.setText("Sam")  # typed, not saved
    assert page.save_button.isEnabled()

    _click(qtbot, window)
    assert ThemeMode(page.theme_combo.currentData()) is ThemeMode.LIGHT  # the dropdown follows the switch
    assert page.user_name_edit.text() == "Sam" and page.save_button.isEnabled()  # the edit survived
    assert "theme" not in page.changes() and page.changes()["user_name"] == "Sam"  # still to save: the name only


def test_the_switch_is_hidden_in_the_icon_only_sidebar(qtbot, window: MainWindow) -> None:  # noqa: ANN001
    window.sidebar.set_compact(True)
    assert not window.sidebar.theme_button.isVisible()
    window.sidebar.set_compact(False)
    assert window.sidebar.theme_button.isVisible()
