"""Read-only table of the top resource-consuming processes."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableWidget, QTableWidgetItem, QWidget

from app.core.models import ProcessInfo


def _item(text: str, align_right: bool = False) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
    if align_right:
        item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    return item


class ProcessTable(QTableWidget):
    def __init__(self, *, show_pid: bool = True, parent: QWidget | None = None) -> None:
        self._show_pid = show_pid
        headers = ["Process", "PID", "CPU", "Memory"] if show_pid else ["Process", "CPU", "Memory"]
        super().__init__(0, len(headers), parent)
        self.setHorizontalHeaderLabels(headers)
        self.verticalHeader().hide()
        self.setShowGrid(False)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        header = self.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.horizontalHeaderItem(0).setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        for col in range(1, len(headers)):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
            self.horizontalHeaderItem(col).setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.verticalHeader().setDefaultSectionSize(36)

    def set_processes(self, processes: list[ProcessInfo], limit: int | None = None) -> None:
        rows = processes[:limit] if limit else processes
        self.setRowCount(len(rows))
        for r, proc in enumerate(rows):
            cells = [_item(proc.name)]
            if self._show_pid:
                cells.append(_item(str(proc.pid), True))
            cells += [_item(f"{proc.cpu_percent:.1f}%", True), _item(_fmt_mb(proc.memory_mb), True)]
            for c, cell in enumerate(cells):
                self.setItem(r, c, cell)
        self.setFixedHeight(self.horizontalHeader().height() + 36 * len(rows) + 4)


def _fmt_mb(mb: float) -> str:
    return f"{mb / 1024:.1f} GB" if mb >= 1024 else f"{mb:.0f} MB"
