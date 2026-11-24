"""Overview: device status at a glance, recent activity and weekly impact."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from app.core.assessment import assess_snapshot
from app.core.models import ActivityItem, HealthState, SystemSnapshot, WeeklySummary
from app.demo.data import demo_activity, demo_weekly_summary
from app.ui.components.badges import DemoBadge, StatusBadge, verdict_pill
from app.ui.components.card import Card
from app.ui.components.common import button, clear_layout, divider, icon_label, label
from app.ui.components.page import Page
from app.ui.components.process_table import ProcessTable
from app.ui.components.responsive_grid import ResponsiveGrid
from app.ui.components.stat_card import StatCard
from app.ui.components.state_view import StateKind, StateView
from app.ui.pages.shared import data_source_banner, relative_time
from app.ui.services import PageKey, UiServices
from app.ui.styles.theme import PALETTE


def greeting(now: datetime | None = None) -> str:
    hour = (now or datetime.now()).hour
    if hour < 12:
        return "Good morning"
    if hour < 18:
        return "Good afternoon"
    return "Good evening"


class OverviewPage(Page):
    def __init__(self, services: UiServices) -> None:
        super().__init__(greeting(), "Here's how your laptop is doing.")
        self.services = services

        self.diagnose_button = button("Diagnose my laptop", icon_name="sparkle")
        self.diagnose_button.clicked.connect(lambda: services.navigate(PageKey.ASSISTANT))
        self.header_actions.addWidget(self.diagnose_button)

        self.banner_slot = QVBoxLayout()
        self.banner_slot.setContentsMargins(0, 0, 0, 0)
        self.body.addLayout(self.banner_slot)

        # Row 1 — status hero + weekly impact
        self.status_card = Card("Device health", icon_name="health")
        self.status_badge = StatusBadge(HealthState.SKIPPED, text="Unknown")
        self.status_card.add_header_widget(self.status_badge)
        self.status_headline = label("", "cardTitle", wrap=True)
        self.status_reasons = label("", "muted", wrap=True)
        self.status_card.body.addWidget(self.status_headline)
        self.status_card.body.addWidget(self.status_reasons)
        self.status_card.body.addStretch(1)

        self.minutes_card = StatCard("Minutes saved this week", "timer", accent=PALETTE.violet, show_bar=False)
        self.resolved_card = StatCard("Issues resolved this week", "approve", accent=PALETTE.ok, show_bar=False)
        top = ResponsiveGrid(min_column_width=250, max_columns=3)
        for w in (self.status_card, self.minutes_card, self.resolved_card):
            top.add(w)
        self.body.addWidget(top)

        # Row 2 — live metrics
        self.body.addWidget(label("RIGHT NOW", "section"))
        self.cpu_card = StatCard("CPU usage", "cpu")
        self.ram_card = StatCard("Memory usage", "memory", accent=PALETTE.violet)
        self.disk_card = StatCard("Disk usage", "disk")
        self.network_card = StatCard("Network", "network", accent=PALETTE.ok, show_bar=False)
        self.metric_grid = ResponsiveGrid(min_column_width=200, max_columns=4)
        for w in (self.cpu_card, self.ram_card, self.disk_card, self.network_card):
            self.metric_grid.add(w)
        self.body.addWidget(self.metric_grid)

        # Row 3 — processes + activity
        self.process_card = Card("Active processes", icon_name="list")
        self.process_card.setMinimumHeight(300)
        self.process_demo_badge = DemoBadge()
        self.process_card.add_header_widget(self.process_demo_badge)
        self.process_table = ProcessTable(show_pid=False)
        self.process_card.body.addWidget(self.process_table)
        self.process_empty = StateView(
            StateKind.DISCONNECTED, "No live process data", "Process monitoring connects in the next update.",
            compact=True,
        )
        self.process_card.body.addWidget(self.process_empty)
        self.process_card.body.addStretch(1)

        self.activity_card = Card("Recent diagnostic activity", icon_name="activity")
        self.activity_card.setMinimumHeight(300)
        self.activity_demo_badge = DemoBadge()
        self.activity_card.add_header_widget(self.activity_demo_badge)
        self.activity_list = QVBoxLayout()
        self.activity_list.setSpacing(0)
        self.activity_card.body.addLayout(self.activity_list)
        self.activity_card.body.addStretch(1)

        bottom = ResponsiveGrid(min_column_width=380, max_columns=2)
        bottom.add(self.process_card)
        bottom.add(self.activity_card)
        self.body.addWidget(bottom)
        self.body.addStretch(1)

    # ------------------------------------------------------------------ refresh
    def refresh(self) -> None:
        self.title_label.setText(greeting())
        clear_layout(self.banner_slot)
        banner = data_source_banner(self.services)
        if banner is not None:
            self.banner_slot.addWidget(banner)

        source = self.services.ctx.data_source
        snapshot = source.snapshot()
        self._show_snapshot(snapshot)

        if source.is_demo:
            self._show_summary(demo_weekly_summary())
            self._show_activity(demo_activity(), is_demo=True)
        else:
            repos = self.services.ctx.repos
            try:
                self._show_summary(repos.fixes.weekly_summary())
                self._show_activity(repos.sessions.recent_activity(5), is_demo=False)
            except Exception:
                self._show_activity_error()

    def _show_snapshot(self, snapshot: SystemSnapshot | None) -> None:
        if snapshot is None:
            self.status_badge.set_state(HealthState.SKIPPED, "Not connected")
            self.status_headline.setText("Live device status isn't available yet")
            self.status_reasons.setText("Device monitoring connects in the next update.")
            for card in (self.cpu_card, self.ram_card, self.disk_card, self.network_card):
                card.set_unavailable("Not connected")
            self.process_table.hide()
            self.process_empty.show()
            self.process_demo_badge.hide()
            return

        demo = snapshot.is_demo
        assessment = assess_snapshot(snapshot)
        self.status_badge.set_state(assessment.state)
        self.status_headline.setText(assessment.headline)
        self.status_reasons.setText(" · ".join(assessment.reasons) or "No readings above warning levels.")

        self.cpu_card.set_value(f"{snapshot.cpu_percent:.0f}%", "Across all cores", percent=snapshot.cpu_percent,
                                is_demo=demo)
        self.ram_card.set_value(
            f"{snapshot.memory_percent:.0f}%",
            f"{snapshot.memory_used_gb:.1f} of {snapshot.memory_total_gb:.0f} GB",
            percent=snapshot.memory_percent, is_demo=demo,
        )
        if snapshot.disks:
            disk = snapshot.disks[0]
            self.disk_card.set_value(
                f"{disk.percent:.0f}%", f"{disk.mount} · {disk.total_gb - disk.used_gb:.0f} GB free",
                percent=disk.percent, is_demo=demo,
            )
        else:
            self.disk_card.set_unavailable("No drives reported")
        if snapshot.network_online:
            latency = f"{snapshot.latency_ms:.0f} ms latency" if snapshot.latency_ms is not None else "Latency unknown"
            self.network_card.set_value("Online", latency, is_demo=demo, value_color=PALETTE.ok)
        else:
            self.network_card.set_value("Offline", "No connection", is_demo=demo, value_color=PALETTE.warning)

        self.process_table.set_processes(snapshot.top_processes, limit=5)
        self.process_table.show()
        self.process_empty.hide()
        self.process_demo_badge.setVisible(demo)

    def _show_summary(self, summary: WeeklySummary) -> None:
        if summary.minutes_saved is None:
            self.minutes_card.set_unavailable("Measured from verified fixes — none recorded yet")
        else:
            self.minutes_card.set_value(f"{summary.minutes_saved:.0f}", "Estimated from verified fixes",
                                        is_demo=summary.is_demo)
        self.resolved_card.set_value(
            str(summary.issues_resolved), f"{summary.fixes_applied} fixes applied", is_demo=summary.is_demo
        )

    def _show_activity(self, items: list[ActivityItem], *, is_demo: bool) -> None:
        clear_layout(self.activity_list)
        self.activity_demo_badge.setVisible(is_demo)
        if not items:
            self.activity_list.addWidget(
                StateView(
                    StateKind.EMPTY, "No diagnostics yet",
                    "Describe a problem to the assistant and the session will appear here.",
                    action_text="Diagnose my laptop",
                    on_action=lambda: self.services.navigate(PageKey.ASSISTANT),
                    compact=True,
                )
            )
            return
        for index, item in enumerate(items):
            if index:
                self.activity_list.addWidget(divider())
            self.activity_list.addWidget(_ActivityRow(item))

    def _show_activity_error(self) -> None:
        clear_layout(self.activity_list)
        self.activity_demo_badge.hide()
        self.activity_list.addWidget(
            StateView(StateKind.ERROR, "Couldn't load activity", "The local database could not be read.",
                      action_text="Try again", on_action=self.refresh, compact=True)
        )


class _ActivityRow(QWidget):
    def __init__(self, item: ActivityItem) -> None:
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 10, 0, 10)
        row.setSpacing(12)
        row.addWidget(icon_label("magnifier", PALETTE.text_faint, 16), alignment=Qt.AlignmentFlag.AlignTop)
        text = QVBoxLayout()
        text.setSpacing(2)
        text.addWidget(label(item.title, wrap=True))
        text.addWidget(label(item.detail, "faint", wrap=True))
        row.addLayout(text, 1)
        side = QVBoxLayout()
        side.setSpacing(4)
        if item.verdict is not None:
            side.addWidget(verdict_pill(item.verdict), alignment=Qt.AlignmentFlag.AlignRight)
        side.addWidget(label(relative_time(item.occurred_at), "faint"), alignment=Qt.AlignmentFlag.AlignRight)
        row.addLayout(side)
