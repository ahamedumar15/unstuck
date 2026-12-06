"""Device Health: live CPU / memory charts, disks, network, processes, memory growth.

``live_update()`` runs every second while the page is visible. It only reads the
monitoring store (cheap, non-blocking) and updates widgets in place.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QHBoxLayout,
    QProgressBar,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app.core.assessment import NETWORK_TEXT
from app.core.data_source import Metric
from app.core.models import (
    AuditActor,
    CollectionError,
    DiskUsage,
    MemoryGrowth,
    MetricSeries,
    NetworkInterface,
    NetworkReport,
    NetworkState,
    SystemSnapshot,
)
from app.demo.simulator import SCENARIOS, Scenario
from app.ui.components.badges import DemoBadge, Pill
from app.ui.components.banner import Banner
from app.ui.components.card import Card
from app.ui.components.chart import LineChart
from app.i18n import t
from app.ui.action_flow import ActionFlow
from app.ui.components.common import button, clear_layout, divider, icon_label, label
from app.ui.components.page import Page
from app.ui.components.process_table import ProcessTable
from app.ui.components.responsive_grid import ResponsiveGrid
from app.ui.components.stat_card import usage_color
from app.ui.components.state_view import StateKind, StateView
from app.ui.components.toggle import ToggleSwitch
from app.ui.pages.overview_page import NETWORK_COLORS
from app.ui.pages.shared import data_source_banner, format_rate
from app.ui.services import UiServices
from app.ui.styles.theme import PALETTE, resolve


class _ChartCard(Card):
    def __init__(self, title: str, icon_name: str, color: str, y_range: tuple[float, float] | None) -> None:
        super().__init__(title, icon_name=icon_name)
        self.value_label = label("", "cardTitle")
        self.demo_badge = DemoBadge()
        self.add_header_widget(self.value_label)
        self.add_header_widget(self.demo_badge)
        self.caption = label("", "faint", wrap=True)
        self.body.addWidget(self.caption)
        self.chart = LineChart(color, y_range=y_range)
        self.body.addWidget(self.chart)

    def set_series(self, series: MetricSeries | None, value_text: str, caption: str, demo: bool) -> None:
        if series is not None:
            self.chart.set_series(series)
        else:
            self.chart.clear_series()
        self.value_label.setText(value_text)
        self.caption.setText(caption)
        self.demo_badge.setVisible(demo)


class _DiskRow(QWidget):
    def __init__(self, disk: DiskUsage) -> None:
        super().__init__()
        self.mount = disk.mount
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 4, 0, 4)
        col.setSpacing(6)
        top = QHBoxLayout()
        top.addWidget(label(disk.mount, "cardTitle"))
        top.addStretch(1)
        self.usage_label = label("", "muted")
        top.addWidget(self.usage_label)
        col.addLayout(top)
        self.bar = QProgressBar()
        self.bar.setRange(0, 100)
        self.bar.setTextVisible(False)
        col.addWidget(self.bar)
        self.free_label = label("", "faint")
        col.addWidget(self.free_label)
        self.update_disk(disk)

    def update_disk(self, disk: DiskUsage) -> None:
        self.usage_label.setText(f"{disk.used_gb:.0f} / {disk.total_gb:.0f} GB  ·  {disk.percent:.0f}%")
        self.bar.setValue(round(disk.percent))
        self._percent = disk.percent
        self.apply_theme()
        self.free_label.setText(f"{disk.available_gb:.1f} GB free")

    def apply_theme(self) -> None:
        self.bar.setStyleSheet(f"QProgressBar::chunk {{ background: {resolve(usage_color(self._percent))}; }}")


class _CloseDialog(QDialog):
    """The "Close selected app" dialog (its background follows the theme even if Windows switches meanwhile)."""

    def apply_theme(self) -> None:
        self.setStyleSheet(f"QDialog {{ background: {PALETTE.bg}; }}")


def _growth_row(growth: MemoryGrowth) -> QWidget:
    row = QWidget()
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 6, 0, 6)
    layout.setSpacing(10)
    layout.addWidget(icon_label("trend", PALETTE.warning, 16), alignment=Qt.AlignmentFlag.AlignTop)
    text = QVBoxLayout()
    text.setSpacing(2)
    text.addWidget(label(f"{growth.name}  (PID {growth.pid})", "cardTitle"))
    text.addWidget(label(
        f"{growth.start_mb:.0f} MB → {growth.current_mb:.0f} MB over {growth.observed_seconds / 60:.1f} min "
        f"(about {growth.rate_mb_per_min:.0f} MB/min). Observed growth only; not proof of a leak.",
        "faint", wrap=True,
    ))
    layout.addLayout(text, 1)
    return row


def _interface_line(iface: NetworkInterface) -> str:
    parts = [iface.name, "connected" if iface.is_up else "disconnected"]
    if iface.speed_mbps:
        parts.append(f"{iface.speed_mbps:.0f} Mbps link")
    if iface.recv_bytes_per_s is not None:
        parts.append(f"↓ {format_rate(iface.recv_bytes_per_s)}  ↑ {format_rate(iface.sent_bytes_per_s)}")
    if iface.errors or iface.drops:
        parts.append(f"{iface.errors} errors, {iface.drops} drops")
    return "  ·  ".join(parts)


class DeviceHealthPage(Page):
    def __init__(self, services: UiServices) -> None:
        super().__init__("Device Health", "Live performance of this laptop, measured locally.")
        self.services = services
        self._growth_key: tuple = ()
        self._notes_key: tuple = ()
        self._disk_rows: dict[str, _DiskRow] = {}

        self.banner_slot = QVBoxLayout()
        self.body.addLayout(self.banner_slot)
        self.simulation_card = self._build_simulation_card()
        self.body.addWidget(self.simulation_card)
        self.notes_slot = QVBoxLayout()
        self.body.addLayout(self.notes_slot)

        self.stack = QStackedWidget()
        self.disconnected_view = StateView(
            StateKind.DISCONNECTED, "Monitoring isn't running",
            "Live charts appear here while Unstuck is monitoring this laptop.",
        )
        self.loading_view = StateView(StateKind.LOADING, "Taking the first readings…",
                                      "CPU and memory appear within a second; processes and network shortly after.")
        self.stack.addWidget(self.disconnected_view)
        self.stack.addWidget(self.loading_view)
        self.content = self._build_content()
        self.stack.addWidget(self.content)
        self.body.addWidget(self.stack, 1)

    # ------------------------------------------------------------------ construction
    def _build_content(self) -> QWidget:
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
        self.disk_io_label = label("", "faint")
        self.disk_card.body.addWidget(divider())
        self.disk_card.body.addWidget(self.disk_io_label)
        self.disk_card.body.addStretch(1)

        self.latency_chart = _ChartCard("Network latency", "network", PALETTE.ok, None)
        self.network_state_pill = Pill("", PALETTE.neutral)
        self.latency_chart.header.insertWidget(3, self.network_state_pill)
        self.network_detail = label("", "muted", wrap=True)
        self.interfaces_label = label("", "faint", wrap=True)
        self.latency_chart.body.insertWidget(0, self.network_detail)
        self.latency_chart.body.addWidget(self.interfaces_label)
        mid = ResponsiveGrid(min_column_width=360, max_columns=2)
        mid.add(self.disk_card)
        mid.add(self.latency_chart)
        col.addWidget(mid)

        self.growth_card = Card("Memory growth", icon_name="trend")
        self.growth_demo_badge = DemoBadge()
        self.growth_card.add_header_widget(self.growth_demo_badge)
        self.growth_list = QVBoxLayout()
        self.growth_list.setSpacing(0)
        self.growth_card.body.addLayout(self.growth_list)
        col.addWidget(self.growth_card)

        self.process_card = Card("Top resource-consuming processes", icon_name="list")
        self.process_mode = QButtonGroup(self)
        for index, text in enumerate(("By CPU", "By memory")):
            btn = QPushButton(text)
            btn.setCheckable(True)
            btn.setProperty("variant", "chip")
            btn.setChecked(index == 0)
            btn.clicked.connect(self.live_update)
            self.process_mode.addButton(btn, index)
            self.process_card.add_header_widget(btn)
        self.process_demo_badge = DemoBadge()
        self.process_card.add_header_widget(self.process_demo_badge)
        self.close_app_button = button("Close selected app…", variant="ghost", icon_name="reject")
        self.close_app_button.setToolTip("Shows a dry run first. Nothing happens until you approve it.")
        self.close_app_button.setEnabled(False)
        self.close_app_button.clicked.connect(self.close_selected_app)
        self.process_summary = label("", "faint", wrap=True)
        summary_row = QHBoxLayout()
        summary_row.addWidget(self.process_summary, 1)
        summary_row.addWidget(self.close_app_button, alignment=Qt.AlignmentFlag.AlignTop)
        self.process_card.body.addLayout(summary_row)
        self.process_table = ProcessTable(show_pid=True, detailed=True)
        self.process_table.itemSelectionChanged.connect(self._selection_changed)
        self.process_card.body.addWidget(self.process_table)
        self.close_dialog: QDialog | None = None
        col.addWidget(self.process_card)
        col.addStretch(1)
        return content

    def _build_simulation_card(self) -> Card:
        card = Card("Simulation scenarios", icon_name="flask", icon_color=PALETTE.demo)
        card.add_header_widget(DemoBadge())
        card.body.addWidget(label(
            "Start or stop simulated problems. They affect only the simulated values on these pages, "
            "never this laptop.", "faint", wrap=True))
        grid = ResponsiveGrid(min_column_width=300, max_columns=2, spacing=10)
        self.scenario_toggles: dict[Scenario, ToggleSwitch] = {}
        for scenario, info in SCENARIOS.items():
            row = QWidget()
            layout = QHBoxLayout(row)
            layout.setContentsMargins(0, 2, 0, 2)
            text = QVBoxLayout()
            text.setSpacing(1)
            text.addWidget(label(info.title))
            text.addWidget(label(info.description, "faint", wrap=True))
            layout.addLayout(text, 1)
            toggle = ToggleSwitch()
            toggle.setAccessibleName(f"Simulate {info.title}")
            toggle.toggled.connect(lambda on, s=scenario: self._toggle_scenario(s, on))
            layout.addWidget(toggle)
            self.scenario_toggles[scenario] = toggle
            grid.add(row)
        card.body.addWidget(grid)
        return card

    # ------------------------------------------------------------------ simulation
    def _toggle_scenario(self, scenario: Scenario, on: bool) -> None:
        controller = self.services.ctx.monitoring.scenarios
        if on:
            controller.start(scenario)
        else:
            controller.stop(scenario)
        title = SCENARIOS[scenario].title
        self.services.ctx.audit.append(
            "demo.scenario_started" if on else "demo.scenario_stopped",
            f"Simulation '{title}' {'started' if on else 'stopped'} (demo only)",
            actor=AuditActor.USER, details={"scenario": scenario.value},
        )
        self.services.notify(f"Simulation “{title}” {'started' if on else 'stopped'}.")
        self.live_update()

    def _sync_scenario_toggles(self) -> None:
        controller = self.services.ctx.monitoring.scenarios
        for scenario, toggle in self.scenario_toggles.items():
            toggle.blockSignals(True)
            toggle.setChecked(controller.is_active(scenario))
            toggle.blockSignals(False)

    # ------------------------------------------------------------------ refresh
    def refresh(self) -> None:
        clear_layout(self.banner_slot)
        banner = data_source_banner(self.services)
        if banner is not None:
            self.banner_slot.addWidget(banner)
        self.simulation_card.setVisible(self.services.ctx.data_source.is_demo)
        self._sync_scenario_toggles()
        self._growth_key = self._notes_key = ("<reset>",)
        self.live_update()

    def live_update(self) -> None:
        source = self.services.ctx.data_source
        if not source.connected:
            self.stack.setCurrentWidget(self.disconnected_view)
            return
        snapshot = source.snapshot()
        if snapshot is None:
            self.stack.setCurrentWidget(self.loading_view)
            return
        self.stack.setCurrentWidget(self.content)
        demo = snapshot.is_demo

        cpu = snapshot.cpu
        cpu_caption = ", ".join(filter(None, [
            f"{cpu.logical_cores} logical / {cpu.physical_cores} physical cores" if cpu.logical_cores else None,
            f"{cpu.frequency_mhz / 1000:.2f} GHz reported" if cpu.frequency_mhz else "frequency not reported",
        ]))
        self.cpu_chart.set_series(source.history(Metric.CPU), f"{cpu.percent:.0f}%", cpu_caption, demo)
        mem = snapshot.memory
        self.ram_chart.set_series(
            source.history(Metric.MEMORY), f"{mem.percent:.0f}%",
            f"{mem.used_gb:.1f} GB used · {mem.available_gb:.1f} GB available · {mem.total_gb:.1f} GB total", demo)

        self._update_disks(snapshot)
        self._update_network(snapshot.network, source.history(Metric.LATENCY), demo)
        self._update_growth(snapshot)
        self._update_processes(snapshot)
        self._update_notes(snapshot.errors, snapshot.restricted_process_count)

    def _update_disks(self, snapshot: SystemSnapshot) -> None:
        mounts = [d.mount for d in snapshot.disks]
        if list(self._disk_rows) != mounts:
            clear_layout(self.disk_rows)
            self._disk_rows = {d.mount: _DiskRow(d) for d in snapshot.disks}
            for row in self._disk_rows.values():
                self.disk_rows.addWidget(row)
            if not snapshot.disks:
                self.disk_rows.addWidget(StateView(StateKind.LOADING, "Reading drives…", compact=True))
        else:
            for disk in snapshot.disks:
                self._disk_rows[disk.mount].update_disk(disk)
        io = snapshot.disk_io
        self.disk_io_label.setText(
            f"Disk activity: read {format_rate(io.read_bytes_per_s)} · write {format_rate(io.write_bytes_per_s)}"
            if io else "Disk activity: measuring (or not reported by Windows)")
        self.disk_demo_badge.setVisible(snapshot.is_demo)

    def _update_network(self, report: NetworkReport | None, latency: MetricSeries | None, demo: bool) -> None:
        state = report.state if report else NetworkState.CHECKING
        self.network_state_pill.setText(NETWORK_TEXT[state])
        self.network_state_pill.set_color(NETWORK_COLORS.get(state, PALETTE.neutral))
        value = f"{report.latency_ms:.0f} ms" if report and report.latency_ms is not None else "—"
        loss = ""
        if report and report.connection_loss_percent is not None:
            loss = f"Failed connection attempts: {report.connection_loss_percent:.0f}% of {report.attempts}"
        self.latency_chart.set_series(latency, value, loss, demo)
        detail = report.detail if report and report.detail else "First check runs within 10 seconds."
        self.network_detail.setText(detail)
        interfaces = report.interfaces if report else []
        physical = [i for i in interfaces if not i.is_virtual]
        lines = [_interface_line(i) for i in sorted(physical, key=lambda i: not i.is_up)[:3]]
        virtual = len(interfaces) - len(physical)
        if virtual:
            lines.append(f"+ {virtual} virtual adapter{'s' if virtual != 1 else ''} (Hyper-V, WSL, VPN…) not shown")
        self.interfaces_label.setText("\n".join(lines))

    def _update_growth(self, snapshot: SystemSnapshot) -> None:
        key = tuple((g.pid, g.name, round(g.current_mb, -1)) for g in snapshot.memory_growth)
        self.growth_demo_badge.setVisible(snapshot.is_demo and bool(snapshot.memory_growth))
        if key == self._growth_key:
            return
        self._growth_key = key
        clear_layout(self.growth_list)
        if not snapshot.memory_growth:
            self.growth_list.addWidget(label(
                "No process shows steadily growing memory. Unstuck watches each process for up to "
                "10 minutes and reports only sustained growth (at least 50 MB over 1 minute or more).",
                "muted", wrap=True))
            return
        for index, growth in enumerate(snapshot.memory_growth[:5]):
            if index:
                self.growth_list.addWidget(divider())
            self.growth_list.addWidget(_growth_row(growth))

    def selected_process(self) -> tuple[int, str] | None:
        rows = self.process_table.selectionModel().selectedRows() if self.process_table.selectionModel() else []
        if not rows:
            return None
        row = rows[0].row()
        name_item, pid_item = self.process_table.item(row, 0), self.process_table.item(row, 1)
        if name_item is None or pid_item is None:
            return None
        return int(pid_item.text()), name_item.text()

    def _selection_changed(self) -> None:
        self.close_app_button.setEnabled(self.selected_process() is not None)

    def close_selected_app(self) -> None:
        """The user picked an app: show a dry run of closing it gracefully (approval required)."""
        selected = self.selected_process()
        if selected is None:
            return
        pid, name = selected
        lang = self.services.ctx.settings.language.value
        dialog = _CloseDialog(self)
        dialog.setWindowTitle(f"Close {name}")
        dialog.setMinimumWidth(560)
        dialog.apply_theme()
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(16, 16, 16, 16)
        self.close_flow = ActionFlow(
            self.services, layout, "close_app", {"pid": pid, "name": name}, why=t("ui.why_selected", lang),
            session_id=None, lang=lang, simulated=self.services.ctx.data_source.is_demo,
        )
        close = button("Close window", variant="ghost")
        close.clicked.connect(dialog.accept)
        layout.addWidget(close)
        self.close_dialog = dialog
        dialog.open()

    def _update_processes(self, snapshot: SystemSnapshot) -> None:
        by_memory = self.process_mode.checkedId() == 1
        processes = snapshot.top_memory_processes if by_memory else snapshot.top_processes
        selected = self.selected_process()
        self.process_table.set_processes(processes[:10])
        if selected is not None:  # keep the user's selection across live refreshes
            for row in range(self.process_table.rowCount()):
                if self.process_table.item(row, 1) and int(self.process_table.item(row, 1).text()) == selected[0]:
                    self.process_table.selectRow(row)
                    break
        total = snapshot.process_count
        summary = f"{total} processes running" if total is not None else "Reading processes…"
        if snapshot.restricted_process_count:
            summary += f" · {snapshot.restricted_process_count} protected by Windows (partly unreadable)"
        summary += " · CPU is the share of the whole machine. Only names and resource use are read."
        self.process_summary.setText(summary)
        self.process_demo_badge.setVisible(snapshot.is_demo)

    def _update_notes(self, errors: list[CollectionError], restricted: int) -> None:
        key = tuple((e.source, e.message) for e in errors)
        if key == self._notes_key:
            return
        self._notes_key = key
        clear_layout(self.notes_slot)
        if errors:
            text = "Some data couldn't be collected: " + "; ".join(f"{e.source}: {e.message}" for e in errors[:4])
            self.notes_slot.addWidget(Banner("info", text))
