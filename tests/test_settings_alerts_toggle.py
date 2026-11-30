"""Settings > Desktop: the critical-alerts switch."""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt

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


def test_loads_the_current_value(page: SettingsPage, ctx: AppContext) -> None:
    assert ctx.settings.critical_alerts_enabled is True
    assert page.alerts_toggle.isChecked() and not page.save_button.isEnabled()
    assert page.alerts_toggle.accessibleName() == "Glow red and prepare a fix when the dot stays red"


def test_turning_it_off_saves_and_persists(qtbot, page: SettingsPage, ctx: AppContext) -> None:
    page.alerts_toggle.setChecked(False)
    assert page.save_button.isEnabled()
    qtbot.mouseClick(page.save_button, Qt.MouseButton.LeftButton)
    assert ctx.settings.critical_alerts_enabled is False
    assert ctx.repos.preferences.get_all()["critical_alerts_enabled"] is False
    page.refresh()
    assert not page.alerts_toggle.isChecked()
    page.alerts_toggle.setChecked(True)
    qtbot.mouseClick(page.save_button, Qt.MouseButton.LeftButton)
    assert ctx.settings.critical_alerts_enabled is True
