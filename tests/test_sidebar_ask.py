"""The sidebar's "Ask Unstuck" button: a plain button, not a page."""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt

from app.ui.components.sidebar import COMPACT_WIDTH, NAV_ITEMS, WIDE_WIDTH, Sidebar
from app.ui.services import PageKey

pytestmark = pytest.mark.gui


@pytest.fixture
def sidebar(qtbot) -> Sidebar:
    s = Sidebar()
    qtbot.addWidget(s)
    s.setFixedWidth(WIDE_WIDTH)
    s.show()
    return s


def test_six_nav_items_without_the_assistant(sidebar: Sidebar) -> None:
    assert len(NAV_ITEMS) == 6 and PageKey.ASSISTANT not in sidebar.buttons
    assert sidebar.buttons[PageKey.OVERVIEW].toolTip().endswith("(Ctrl+1)")
    assert sidebar.buttons[PageKey.SETTINGS].toolTip().endswith("(Ctrl+6)")


def test_ask_button_emits_and_is_not_a_nav_item(qtbot, sidebar: Sidebar) -> None:
    sidebar.set_current(PageKey.HEALTH)
    with qtbot.waitSignal(sidebar.ask_clicked, timeout=1000):
        qtbot.mouseClick(sidebar.ask_button, Qt.MouseButton.LeftButton)
    assert not sidebar.ask_button.isCheckable() and sidebar.ask_button not in sidebar.buttons.values()
    assert sidebar.buttons[PageKey.HEALTH].isChecked()  # asking does not change the current page
    assert sidebar.ask_button.text() == "Ask Unstuck"


def test_compact_keeps_a_named_icon_button(sidebar: Sidebar) -> None:
    sidebar.set_compact(True)
    assert sidebar.width() == COMPACT_WIDTH and sidebar.ask_button.text() == ""
    assert not sidebar.ask_button.icon().isNull()
    assert sidebar.ask_button.toolTip() == "Ask Unstuck" and sidebar.ask_button.accessibleName() == "Ask Unstuck"
    assert sidebar.ask_button.width() <= COMPACT_WIDTH
    sidebar.set_compact(False)
    assert sidebar.width() == WIDE_WIDTH and sidebar.ask_button.text() == "Ask Unstuck"


def test_ask_button_is_keyboard_reachable(sidebar: Sidebar) -> None:
    assert sidebar.ask_button.focusPolicy() & Qt.FocusPolicy.TabFocus
