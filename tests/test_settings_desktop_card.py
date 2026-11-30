"""Settings > Desktop card: launcher mode, start with Windows, start in background."""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt

from app.config import LauncherMode
from app.core.orchestrator import AppContext
from app.ui.pages.settings_page import SettingsPage
from app.ui.services import UiServices

pytestmark = pytest.mark.gui


@pytest.fixture
def page(qtbot, ctx: AppContext) -> SettingsPage:
    p = SettingsPage(UiServices(ctx=ctx, navigate=lambda k: None, notify=lambda t: None))
    qtbot.addWidget(p)
    p.refresh()
    return p


def test_load_shows_current_values_and_options(page: SettingsPage, ctx: AppContext) -> None:
    assert [page.launcher_combo.itemData(i) for i in range(3)] == ["floating", "tray", "off"]
    assert page.launcher_combo.itemText(2) == "Off (closing the dashboard quits Unstuck)"
    s = ctx.settings
    assert LauncherMode(page.launcher_combo.currentData()) is s.launcher_mode
    assert page.startup_toggle.isChecked() == s.start_with_windows
    assert page.background_toggle.isChecked() == s.start_in_background
    assert not page.save_button.isEnabled()


def test_save_writes_the_three_fields(qtbot, page: SettingsPage, ctx: AppContext) -> None:
    page.launcher_combo.setCurrentIndex(page.launcher_combo.findData(LauncherMode.TRAY))
    page.background_toggle.setChecked(not ctx.settings.start_in_background)
    assert page.save_button.isEnabled()
    qtbot.mouseClick(page.save_button, Qt.MouseButton.LeftButton)
    assert ctx.settings.launcher_mode is LauncherMode.TRAY
    assert ctx.settings.start_in_background is page.background_toggle.isChecked()
    assert ctx.repos.preferences.get_all()["launcher_mode"] == "tray"


def test_start_with_windows_adds_and_removes_the_run_value(qtbot, page: SettingsPage, ctx: AppContext) -> None:
    page.startup_toggle.setChecked(True)
    qtbot.mouseClick(page.save_button, Qt.MouseButton.LeftButton)
    assert ctx.settings.start_with_windows and len(ctx.run_key.values) == 1
    page.refresh()
    page.startup_toggle.setChecked(False)
    qtbot.mouseClick(page.save_button, Qt.MouseButton.LeftButton)
    assert not ctx.settings.start_with_windows and ctx.run_key.values == {}


def test_a_refused_startup_write_shows_the_banner_and_stays_dirty(qtbot, page: SettingsPage, ctx: AppContext) -> None:
    ctx.run_key.fail = PermissionError("access denied")
    page.startup_toggle.setChecked(True)
    qtbot.mouseClick(page.save_button, Qt.MouseButton.LeftButton)
    assert page.error_slot.count() == 1
    assert "Could not change Windows startup" in page.error_slot.itemAt(0).widget().text_label.text()
    assert page.startup_toggle.isChecked() and page.save_button.isEnabled()
    assert not ctx.settings.start_with_windows and ctx.run_key.values == {}
