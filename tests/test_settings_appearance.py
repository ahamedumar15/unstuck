"""Settings > Appearance card: the Theme choice (AC-3)."""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt

from app.config import ThemeMode
from app.core.events import EventNames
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


def test_theme_choice_shows_saves_and_discards(qtbot, page: SettingsPage, ctx: AppContext) -> None:
    combo = page.theme_combo
    assert [combo.itemText(i) for i in range(combo.count())] == ["Match Windows", "Light", "Dark"]
    assert ThemeMode(combo.currentData()) is ThemeMode.SYSTEM and combo.accessibleName() == "Theme"
    assert not page.save_button.isEnabled()

    combo.setCurrentIndex(combo.findData(ThemeMode.LIGHT))  # a change enables Save; Discard restores it
    assert page.save_button.isEnabled()
    qtbot.mouseClick(page.discard_button, Qt.MouseButton.LeftButton)
    assert ThemeMode(combo.currentData()) is ThemeMode.SYSTEM and not page.save_button.isEnabled()

    saved: list[list[str]] = []
    ctx.events.subscribe(EventNames.SETTINGS_CHANGED, lambda event: saved.append(event.payload["changed"]))
    combo.setCurrentIndex(combo.findData(ThemeMode.DARK))
    qtbot.mouseClick(page.save_button, Qt.MouseButton.LeftButton)
    assert saved == [["theme"]]  # only the theme was saved
    assert ctx.settings.theme is ThemeMode.DARK
    assert ctx.repos.preferences.get_all()["theme"] == "dark"
