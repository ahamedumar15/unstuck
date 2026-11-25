"""Read-only table of the top resource-consuming processes."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableWidget, QTableWidgetItem, QWidget

from app.core.models import ProcessInfo

ROW_HEIGHT = 36


def _item(text: str, align_right: bool = False) -> QTableWidgetItem:
    item = QTableWidgetItem(text)
    item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
    if align_right:
        item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    return item


def format_mb(mb: float) -> str:
    return f"{mb / 1024:.1f} GB" if mb >= 1024 else f"{mb:.0f} MB"


class ProcessTable(QTableWidget):
    def __init__(self, *, show_pid: bool = True, detailed: bool = False, parent: QWidget | None = None) -> None:
        self._show_pid = show_pid
        self._detailed = detailed
        headers = ["Process"] + (["PID"] if show_pid else []) + ["CPU", "Memory"]
        if detailed:
            headers += ["Mem %", "Status"]
        super().__init__(0, len(headers), parent)
        self.setHorizontalHeaderLabels(headers)
        self.verticalHeader().hide()
        self.setShowGrid(False)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        header = self.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.horizontalHeaderItem(0).setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        for col in range(1, len(headers)):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.ResizeToContents)
            self.horizontalHeaderItem(col).setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.verticalHeader().setDefaultSectionSize(ROW_HEIGHT)

    def set_processes(self, processes: list[ProcessInfo], limit: int | None = None) -> None:
        rows = processes[:limit] if limit else processes
        self.setRowCount(len(rows))
        for r, proc in enumerate(rows):
            cells = [_item(proc.label)]
            if self._show_pid:
                cells.append(_item(str(proc.pid), True))
            cells += [_item(f"{proc.cpu_percent:.1f}%", True), _item(format_mb(proc.memory_mb), True)]
            if self._detailed:
                mem_pct = f"{proc.memory_percent:.1f}%" if proc.memory_percent is not None else "—"
                cells += [_item(mem_pct, True), _item((proc.status or "—").replace("_", " "), True)]
            for c, cell in enumerate(cells):
                cell.setToolTip(proc.label if c == 0 else "")
                self.setItem(r, c, cell)
        self.setFixedHeight(self.horizontalHeader().height() + ROW_HEIGHT * len(rows) + 4)
