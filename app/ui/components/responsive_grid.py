"""A grid that reflows its items into as many columns as fit the available width."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QGridLayout, QLayout, QSizePolicy, QWidget


class ResponsiveGrid(QWidget):
    def __init__(
        self,
        *,
        min_column_width: int = 240,
        max_columns: int = 4,
        spacing: int = 16,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._min_width = min_column_width
        self._max_columns = max_columns
        self._items: list[QWidget] = []
        self._columns = 0
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(spacing)
        # Don't let the current column count dictate our minimum width — otherwise the grid
        # can never shrink enough to drop a column. Width comes from the parent; we reflow.
        self._grid.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.installEventFilter(self)

    @property
    def columns(self) -> int:
        return self._columns

    def add(self, widget: QWidget) -> None:
        self._items.append(widget)
        self._relayout(force=True)

    def set_items(self, widgets: list[QWidget]) -> None:
        for old in self._items:
            if old not in widgets:
                self._grid.removeWidget(old)
                old.setParent(None)
                old.deleteLater()
        self._items = list(widgets)
        self._relayout(force=True)

    def columns_for(self, width: int) -> int:
        spacing = self._grid.spacing()
        fit = max(1, (width + spacing) // (self._min_width + spacing))
        return max(1, min(self._max_columns, fit, max(1, len(self._items))))

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:  # noqa: N802
        if watched is self and event.type() == QEvent.Type.Resize:
            self._relayout()
        return False

    def _relayout(self, force: bool = False) -> None:
        columns = self.columns_for(self.width() or self._min_width * self._max_columns)
        if columns == self._columns and not force:
            return
        self._columns = columns
        for widget in self._items:
            self._grid.removeWidget(widget)
        for col in range(self._grid.columnCount()):
            self._grid.setColumnStretch(col, 0)
        for index, widget in enumerate(self._items):
            self._grid.addWidget(widget, index // columns, index % columns)
        for col in range(columns):
            self._grid.setColumnStretch(col, 1)
