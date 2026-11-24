"""System readiness page: shows the real health report and lets the user re-run it."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.core.models import HealthReport, HealthState
from app.ui.components.health_card import HealthCard
from app.ui.components.status_badge import StatusBadge

_SUMMARY: dict[HealthState, str] = {
    HealthState.OK: "Everything Unstuck needs is working.",
    HealthState.WARNING: "Unstuck is running. Some items need attention.",
    HealthState.ERROR: "Unstuck found a problem that may stop it from working correctly.",
    HealthState.SKIPPED: "No checks were run.",
}

COLUMNS = 2


class HealthPage(QWidget):
    def __init__(self, run_checks: Callable[[], HealthReport], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._run_checks = run_checks
        self.cards: list[HealthCard] = []

        root = QVBoxLayout(self)
        root.setContentsMargins(32, 28, 32, 28)
        root.setSpacing(20)

        header = QHBoxLayout()
        titles = QVBoxLayout()
        title = QLabel("System readiness")
        title.setProperty("role", "title")
        subtitle = QLabel("Checks that Unstuck can run safely on this laptop.")
        subtitle.setProperty("role", "subtitle")
        titles.addWidget(title)
        titles.addWidget(subtitle)
        header.addLayout(titles)
        header.addStretch(1)
        self.rerun_button = QPushButton("Run checks again")
        self.rerun_button.setProperty("variant", "ghost")
        self.rerun_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.rerun_button.clicked.connect(self.refresh)
        header.addWidget(self.rerun_button, alignment=Qt.AlignmentFlag.AlignTop)
        root.addLayout(header)

        banner = QFrame()
        banner.setProperty("role", "banner")
        banner_layout = QHBoxLayout(banner)
        banner_layout.setContentsMargins(18, 14, 18, 14)
        self.overall_badge = StatusBadge(HealthState.SKIPPED)
        self.summary_label = QLabel()
        self.summary_label.setWordWrap(True)
        self.timestamp_label = QLabel()
        self.timestamp_label.setProperty("role", "muted")
        banner_layout.addWidget(self.overall_badge)
        banner_layout.addSpacing(12)
        banner_layout.addWidget(self.summary_label, 1)
        banner_layout.addWidget(self.timestamp_label)
        root.addWidget(banner)

        section = QLabel("CHECKS")
        section.setProperty("role", "section")
        root.addWidget(section)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        grid_host = QWidget()
        self._grid = QGridLayout(grid_host)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(16)
        self._grid.setVerticalSpacing(16)
        self._grid.setAlignment(Qt.AlignmentFlag.AlignTop)
        scroll.setWidget(grid_host)
        root.addWidget(scroll, 1)

    def refresh(self) -> HealthReport:
        self.rerun_button.setEnabled(False)
        try:
            report = self._run_checks()
            self.show_report(report)
            return report
        finally:
            self.rerun_button.setEnabled(True)

    def show_report(self, report: HealthReport) -> None:
        for card in self.cards:
            self._grid.removeWidget(card)
            card.deleteLater()
        self.cards = []
        for index, result in enumerate(report.checks):
            card = HealthCard(result)
            self._grid.addWidget(card, index // COLUMNS, index % COLUMNS)
            self.cards.append(card)
        self.overall_badge.set_state(report.overall)
        self.summary_label.setText(_SUMMARY[report.overall])
        self.timestamp_label.setText(
            "Checked " + report.generated_at.astimezone().strftime("%H:%M:%S")
        )
