"""Device Health: CPU / memory charts, disk utilization, network latency, top processes."""

from __future__ import annotations

from PySide6.QtWidgets import QHBoxLayout, QProgressBar, QStackedWidget, QVBoxLayout, QWidget

from app.core.data_source import Metric
from app.core.models import DiskUsage, MetricSeries
from app.ui.components.badges import DemoBadge
from app.ui.components.card import Card
from app.ui.components.chart import LineChart
from app.ui.components.common import clear_layout, label
from app.ui.components.page import Page
from app.ui.components.process_table import ProcessTable
from app.ui.components.responsive_grid import ResponsiveGrid
from app.ui.components.stat_card import usage_color
from app.ui.components.state_view import StateKind, StateView
from app.ui.pages.shared import data_source_banner
from app.ui.services import UiServices
from app.ui.styles.theme import PALETTE


class _ChartCard(Card):
    def __init__(self, title: str, icon_name: str, color: str, y_range: tuple[float, float] | None) -> None:
        super().__init__(title, icon_name=icon_name)
        self.value_label = label("", "cardTitle")
        self.demo_badge = DemoBadge()
        self.add_header_widget(self.value_label)
        self.add_header_widget(self.demo_badge)
        self.chart = LineChart(color, y_range=y_range)
        self.body.addWidget(self.chart)

    def set_series(self, series: MetricSeries) -> None:
        self.chart.set_series(series)
        latest = series.values[-1] if series.values else None
        self.value_label.setText(f"{latest:.0f} {series.unit}".replace(" %", "%") if latest is not None else "—")
        self.demo_badge.setVisible(series.is_demo)


class _DiskRow(QWidget):
    def __init__(self, disk: DiskUsage) -> None:
        super().__init__()
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 4, 0, 4)
        col.setSpacing(6)
        top = QHBoxLayout()
        top.addWidget(label(disk.mount, "cardTitle"))
        top.addStretch(1)
        top.addWidget(label(f"{disk.used_gb:.0f} / {disk.total_gb:.0f} GB  ·  {disk.percent:.0f}%", "muted"))
        col.addLayout(top)
        bar = QProgressBar()
        bar.setRange(0, 100)
        bar.setValue(round(disk.percent))
        bar.setTextVisible(False)
        bar.setStyleSheet(f"QProgressBar::chunk {{ background: {usage_color(disk.percent)}; }}")
        col.addWidget(bar)
        col.addWidget(label(f"{disk.total_gb - disk.used_gb:.0f} GB free", "faint"))


class DeviceHealthPage(Page):
    def __init__(self, services: UiServices) -> None:
        super().__init__("Device Health", "Detailed performance of this laptop.")
        self.services = services

        self.banner_slot = QVBoxLayout()
        self.body.addLayout(self.banner_slot)

        self.stack = QStackedWidget()
        self.disconnected_view = StateView(
            StateKind.DISCONNECTED,
            "Monitoring not connected",
            "CPU, memory, disk and network charts appear here once live monitoring is connected "
            "in the next update. You can preview the layout with demo data.",
            action_text="Preview with demo data",
            on_action=lambda: services.set_demo_mode(True),
        )
        self.stack.addWidget(self.disconnected_view)

        content = QWidget()
        col = QVBoxLayout(content)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(16)

        self.cpu_chart = _ChartCard("CPU", "cpu", PALETTE.accent, (0, 100))
        self.ram_chart = _ChartCard("Memory", "memory", PALETTE.violet, (0, 100))
        charts = ResponsiveGrid(min_column_width=360, max_columns=2)
        charts.add(self.cpu_chart)
        charts.add(self.ram_chart)
        col.addWidget(charts)

        self.disk_card = Card("Disk utilization", icon_name="disk")
        self.disk_demo_badge = DemoBadge()
        self.disk_card.add_header_widget(self.disk_demo_badge)
        self.disk_rows = QVBoxLayout()
        self.disk_card.body.addLayout(self.disk_rows)
        self.disk_card.body.addStretch(1)
        self.latency_chart = _ChartCard("Network latency", "network", PALETTE.ok, None)
        mid = ResponsiveGrid(min_column_width=360, max_columns=2)
        mid.add(self.disk_card)
        mid.add(self.latency_chart)
        col.addWidget(mid)

        self.process_card = Card("Top resource-consuming processes", icon_name="list")
        self.process_demo_badge = DemoBadge()
        self.process_card.add_header_widget(self.process_demo_badge)
        self.process_table = ProcessTable(show_pid=True)
        self.process_card.body.addWidget(self.process_table)
        col.addWidget(self.process_card)
        col.addStretch(1)

        self.content = content
        self.stack.addWidget(content)
        self.body.addWidget(self.stack, 1)

    def refresh(self) -> None:
        clear_layout(self.banner_slot)
        banner = data_source_banner(self.services)
        if banner is not None:
            self.banner_slot.addWidget(banner)

        source = self.services.ctx.data_source
        snapshot = source.snapshot()
        if snapshot is None:
            self.stack.setCurrentWidget(self.disconnected_view)
            return
        self.stack.setCurrentWidget(self.content)
        demo = snapshot.is_demo

        for card, metric in ((self.cpu_chart, Metric.CPU), (self.ram_chart, Metric.MEMORY),
                             (self.latency_chart, Metric.LATENCY)):
            series = source.history(metric)
            if series is not None:
                card.set_series(series)
            else:
                card.chart.clear_series()
                card.value_label.setText("—")

        clear_layout(self.disk_rows)
        for disk in snapshot.disks:
            self.disk_rows.addWidget(_DiskRow(disk))
        if not snapshot.disks:
            self.disk_rows.addWidget(StateView(StateKind.EMPTY, "No drives reported", compact=True))
        self.disk_demo_badge.setVisible(demo)

        self.process_table.set_processes(snapshot.top_processes)
        self.process_demo_badge.setVisible(demo)
