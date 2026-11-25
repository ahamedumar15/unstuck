"""Fix History: every fix decision with its verification result (from the local database)."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QHeaderView,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
)

from app.core.models import FixRecord
from app.demo.data import demo_fix_history
from app.ui.components.badges import DemoBadge, verdict_pill
from app.ui.components.card import Card
from app.ui.components.page import Page
from app.ui.components.state_view import StateKind, StateView
from app.ui.pages.shared import format_duration
from app.ui.services import PageKey, UiServices
from app.ui.styles.theme import VERDICT_STYLE

COLUMNS = ["Date", "Problem", "Diagnosis", "Action", "Verification", "Time taken"]


def _item(text: str, tooltip: str | None = None) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
    item.setToolTip(tooltip or text)
    return item


class FixHistoryPage(Page):
    def __init__(self, services: UiServices) -> None:
        super().__init__("Fix History", "Every fix you approved or declined, with its verified outcome.")
        self.services = services
        self.records: list[FixRecord] = []

        self.stack = QStackedWidget()
        self.empty_view = StateView(
            StateKind.EMPTY,
            "No fixes yet",
            "When you approve or decline a fix, it's recorded here with its before/after verification.",
            action_text="Diagnose my laptop",
            on_action=lambda: services.navigate(PageKey.ASSISTANT),
        )
        self.error_view = StateView(
            StateKind.ERROR, "Couldn't load fix history", "The local database could not be read.",
            action_text="Try again", on_action=self.refresh,
        )

        self.table_card = Card("Recorded fixes", icon_name="history")
        self.demo_badge = DemoBadge()
        self.table_card.add_header_widget(self.demo_badge)
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().hide()
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setDefaultSectionSize(44)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for col in (1, 2):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Stretch)
        for col in (0, 3, 5):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
        # The verdict column shows a pill widget, so size it explicitly (its item has no text).
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Fixed)
        header.resizeSection(4, 130)
        self.table_card.body.addWidget(self.table)

        for view in (self.empty_view, self.error_view, self.table_card):
            self.stack.addWidget(view)
        self.body.addWidget(self.stack, 1)

    def refresh(self) -> None:
        demo = self.services.ctx.settings.demo_mode
        try:
            records = demo_fix_history() if demo else self.services.ctx.repos.fixes.list_recent()
        except Exception:
            self.stack.setCurrentWidget(self.error_view)
            return
        self.records = records
        if not records:
            self.stack.setCurrentWidget(self.empty_view)
            return
        self.demo_badge.setVisible(demo)
        self._fill(records)
        self.stack.setCurrentWidget(self.table_card)

    def _fill(self, records: list[FixRecord]) -> None:
        self.table.clearContents()
        self.table.setRowCount(len(records))
        for row, rec in enumerate(records):
            local = rec.started_at.astimezone()
            action = rec.action if rec.approved else f"{rec.action} (declined)"
            self.table.setItem(row, 0, _item(local.strftime("%d %b %Y, %H:%M")))
            self.table.setItem(row, 1, _item(rec.problem))
            self.table.setItem(row, 2, _item(rec.diagnosis))
            self.table.setItem(row, 3, _item(action))
            verdict_text = VERDICT_STYLE[rec.verdict][0]
            detail = f"{verdict_text}: {rec.verdict_detail}" if rec.verdict_detail else verdict_text
            cell = _item("", detail)  # text is drawn by the pill widget; keep it for accessibility
            cell.setData(Qt.ItemDataRole.AccessibleTextRole, verdict_text)
            self.table.setItem(row, 4, cell)
            self.table.setCellWidget(row, 4, _pill_cell(rec))
            self.table.setItem(row, 5, _item(format_duration(rec.duration_seconds)))


def _pill_cell(rec: FixRecord) -> QWidget:
    host = QWidget()
    row = QHBoxLayout(host)
    row.setContentsMargins(8, 0, 8, 0)
    pill = verdict_pill(rec.verdict)
    if rec.verdict_detail:
        pill.setToolTip(rec.verdict_detail)  # what was measured, e.g. "Average CPU use fell from 96% to 15%"
    row.addWidget(pill)
    row.addStretch(1)
    return host
