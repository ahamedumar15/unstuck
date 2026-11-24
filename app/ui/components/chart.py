"""Themed pyqtgraph line chart for a MetricSeries."""

from __future__ import annotations

import pyqtgraph as pg
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QWidget

from app.core.models import MetricSeries
from app.ui.styles.theme import PALETTE

pg.setConfigOptions(antialias=True, background=None, foreground=PALETTE.text_faint)


class LineChart(pg.PlotWidget):
    def __init__(
        self,
        color: str = PALETTE.accent,
        *,
        y_range: tuple[float, float] | None = (0, 100),
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent=parent)
        self.setMinimumHeight(170)
        self.setMaximumHeight(230)
        self.setBackground(None)
        self.setStyleSheet("background: transparent; border: none;")
        self.setMenuEnabled(False)
        self.setMouseEnabled(x=False, y=False)
        self.hideButtons()
        item = self.getPlotItem()
        item.showGrid(x=False, y=True, alpha=0.12)
        for side in ("left", "bottom"):
            axis = item.getAxis(side)
            axis.setPen(pg.mkPen(PALETTE.border))
            axis.setTextPen(pg.mkPen(PALETTE.text_faint))
        item.getAxis("bottom").setLabel("seconds ago")
        item.invertX(True)
        if y_range is not None:
            self.setYRange(*y_range, padding=0.02)
        fill = QColor(color)
        fill.setAlphaF(0.12)
        self._curve = self.plot([], [], pen=pg.mkPen(color, width=2), fillLevel=0, brush=fill)
        self.series: MetricSeries | None = None

    def set_series(self, series: MetricSeries) -> None:
        self.series = series
        self._curve.setData(series.seconds_ago, series.values)
        if series.seconds_ago:
            self.setXRange(min(series.seconds_ago), max(series.seconds_ago), padding=0.01)

    def clear_series(self) -> None:
        self.series = None
        self._curve.setData([], [])
