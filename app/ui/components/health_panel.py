"""System readiness checks, run in the background with loading and error states."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtWidgets import QHBoxLayout, QStackedWidget, QVBoxLayout, QWidget

from app.core.models import HealthReport, HealthState
from app.ui.components.badges import StatusBadge
from app.ui.components.common import button, label
from app.ui.components.health_card import HealthCard
from app.ui.components.responsive_grid import ResponsiveGrid
from app.ui.components.state_view import StateKind, StateView
from app.ui.workers import run_in_background

_SUMMARY: dict[HealthState, str] = {
    HealthState.OK: "Everything Unstuck needs is working.",
    HealthState.WARNING: "Unstuck is running. Some items need attention.",
    HealthState.ERROR: "Unstuck found a problem that may stop it from working correctly.",
    HealthState.SKIPPED: "No checks were run.",
}


class HealthPanel(QWidget):
    def __init__(self, run_checks: Callable[[], HealthReport], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._run_checks = run_checks
        self.report: HealthReport | None = None
        self.cards: list[HealthCard] = []

        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(12)

        top = QHBoxLayout()
        self.overall_badge = StatusBadge(HealthState.SKIPPED, text="Not checked yet")
        top.addWidget(self.overall_badge)
        self.summary_label = label("", "muted", wrap=True)
        top.addWidget(self.summary_label, 1)
        self.rerun_button = button("Run checks", variant="ghost", icon_name="refresh")
        self.rerun_button.clicked.connect(self.refresh)
        top.addWidget(self.rerun_button)
        col.addLayout(top)

        self.stack = QStackedWidget()
        self.loading_view = StateView(StateKind.LOADING, "Running checks…", compact=True)
        self.grid = ResponsiveGrid(min_column_width=260, max_columns=2, spacing=10)
        self.error_view = StateView(
            StateKind.ERROR, "Checks could not run", "See the log file for details.",
            action_text="Try again", on_action=self.refresh, compact=True,
        )
        for view in (self.loading_view, self.grid, self.error_view):
            self.stack.addWidget(view)
        col.addWidget(self.stack)

    @property
    def is_running(self) -> bool:
        return not self.rerun_button.isEnabled()

    def refresh(self) -> None:
        if self.is_running:
            return
        self.rerun_button.setEnabled(False)
        self.stack.setCurrentWidget(self.loading_view)
        run_in_background(self._run_checks, self._show_report, self._show_error, receiver=self)

    def _show_error(self, exc: Exception) -> None:
        self.rerun_button.setEnabled(True)
        self.stack.setCurrentWidget(self.error_view)

    def _show_report(self, report: HealthReport) -> None:
        self.report = report
        self.rerun_button.setEnabled(True)
        self.cards = [HealthCard(result) for result in report.checks]
        self.grid.set_items(list(self.cards))
        self.overall_badge.set_state(report.overall)
        stamp = report.generated_at.astimezone().strftime("%H:%M:%S")
        self.summary_label.setText(f"{_SUMMARY[report.overall]}  ·  Checked {stamp}")
        self.stack.setCurrentWidget(self.grid)
