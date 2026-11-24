from __future__ import annotations

import pytest

from app.core.models import HealthState
from app.core.orchestrator import AppContext

pytestmark = pytest.mark.gui


def test_main_window_shows_real_health_report(qtbot, ctx: AppContext) -> None:
    from app.ui.main_window import MainWindow

    window = MainWindow(ctx)
    qtbot.addWidget(window)
    page = window.health_page
    assert len(page.cards) == len(ctx.health_check().checks)
    names = {card.result.name for card in page.cards}
    assert "Local database" in names
    assert page.overall_badge.state in {HealthState.OK, HealthState.WARNING}


def test_rerun_button_refreshes_and_audits(qtbot, ctx: AppContext) -> None:
    from PySide6.QtCore import Qt

    from app.ui.main_window import MainWindow

    window = MainWindow(ctx)
    qtbot.addWidget(window)
    before = sum(1 for e in ctx.audit.list_recent() if e.event_type == "health.checked")
    qtbot.mouseClick(window.health_page.rerun_button, Qt.MouseButton.LeftButton)
    after = sum(1 for e in ctx.audit.list_recent() if e.event_type == "health.checked")
    assert after == before + 1
    assert window.health_page.rerun_button.isEnabled()


def test_stylesheet_builds() -> None:
    from app.ui.styles.theme import build_stylesheet

    qss = build_stylesheet()
    assert "QPushButton" in qss and "#4c8dff" in qss
