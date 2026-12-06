"""Productivity: employee and IT metrics from recorded events, the weekly counter, and the team's
manually measured baselines. Every number shows how it was computed; nothing is estimated
without a measurement, and ticket avoidance is never claimed."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.metrics.dashboard import Metric, compute, period_start
from app.tickets.content import CATEGORY_LABEL
from app.ui.components.banner import Banner
from app.ui.components.card import Card
from app.ui.components.common import button, clear_layout, label
from app.ui.components.page import Page
from app.ui.components.responsive_grid import ResponsiveGrid
from app.ui.services import UiServices
from app.ui.styles.theme import PALETTE

PERIODS = [("week", "This week"), ("30d", "Last 30 days"), ("all", "All time")]
BASELINE_CATEGORIES = [("any", "All issues"), ("high_cpu", CATEGORY_LABEL["high_cpu"]),
                       ("high_memory", CATEGORY_LABEL["high_memory"]), ("low_disk", CATEGORY_LABEL["low_disk"]),
                       ("network", CATEGORY_LABEL["network"])]
NO_AVOIDANCE = ("Tickets avoided: not measured. Unstuck has no evidence that an employee would otherwise have "
                "filed a ticket, so it never claims ticket avoidance.")


class MetricTile(QFrame):
    def __init__(self, metric: Metric, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.measurement = metric  # not "metric": that would shadow QWidget.metric(), which Qt calls
        self.setProperty("role", "card")
        col = QVBoxLayout(self)
        col.setContentsMargins(14, 12, 14, 12)
        col.setSpacing(4)
        col.addWidget(label(metric.label.upper(), "section"))
        self.value_label = label(metric.display, "metric")
        self.apply_theme()
        col.addWidget(self.value_label)
        self.method_label = label(metric.method if metric.value is not None
                                  else "Not measured yet. " + metric.method, "faint", wrap=True)
        col.addWidget(self.method_label)
        self.setToolTip(metric.method)

    def apply_theme(self) -> None:
        if self.measurement.value is None:  # not measured: a faint dash, never a fake number
            self.value_label.setStyleSheet(f"color: {PALETTE.text_faint};")


class ProductivityPage(Page):
    def __init__(self, services: UiServices) -> None:
        super().__init__("Productivity", "Measured from real sessions on this laptop. Every number says how it "
                                         "was computed.")
        self.services = services
        self.period_combo = QComboBox()
        self.period_combo.setAccessibleName("Period")
        for key, text in PERIODS:
            self.period_combo.addItem(text, key)
        self.period_combo.currentIndexChanged.connect(self.refresh)
        self.header_actions.addWidget(self.period_combo)
        self.tiles: dict[str, MetricTile] = {}

        self.banner_slot = QVBoxLayout()
        self.body.addLayout(self.banner_slot)
        self.week_card = Card("This week", icon_name="timer")
        self.week_grid = ResponsiveGrid(min_column_width=220, max_columns=3)
        self.week_card.body.addWidget(self.week_grid)
        self.body.addWidget(self.week_card)
        self.employee_card = Card("For employees", icon_name="laptop")
        self.employee_grid = ResponsiveGrid(min_column_width=240, max_columns=3)
        self.employee_card.body.addWidget(self.employee_grid)
        self.body.addWidget(self.employee_card)
        self.it_card = Card("For IT engineers", icon_name="tickets")
        self.it_grid = ResponsiveGrid(min_column_width=240, max_columns=2)
        self.it_card.body.addWidget(self.it_grid)
        self.no_avoidance_label = label(NO_AVOIDANCE, "faint", wrap=True)
        self.it_card.body.addWidget(self.no_avoidance_label)
        self.body.addWidget(self.it_card)
        self.body.addWidget(self._build_baselines())
        self.body.addStretch(1)

    # ------------------------------------------------------------------ baselines
    def _build_baselines(self) -> Card:
        card = Card("Manual baselines (from your team's survey)", icon_name="clipboard")
        card.body.addWidget(label(
            "How long resolving an issue took WITHOUT Unstuck, measured by people (stopwatch, survey). Time saved "
            "is only estimated for verified improvements, as baseline − measured time. For each issue category "
            "Unstuck uses the respondent-weighted median of these entries (else the 'All issues' entries, else "
            "your personal baseline in Settings). Unstuck never fills these in.", "muted", wrap=True))
        self.baseline_table = QTableWidget(0, 6)
        self.baseline_table.setHorizontalHeaderLabels(["Entered", "Issue", "Minutes", "Steps", "Respondents",
                                                       "Source / note"])
        self.baseline_table.verticalHeader().hide()
        self.baseline_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.baseline_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.baseline_table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Stretch)
        self.baseline_table.setMinimumHeight(140)
        card.body.addWidget(self.baseline_table)
        self.in_use_label = label("", "faint", wrap=True)
        card.body.addWidget(self.in_use_label)

        form = QHBoxLayout()
        form.setSpacing(6)
        self.category_combo = QComboBox()
        for key, text in BASELINE_CATEGORIES:
            self.category_combo.addItem(text, key)
        self.category_combo.setAccessibleName("Baseline issue category")
        self.minutes_spin = QDoubleSpinBox()
        self.minutes_spin.setRange(0, 1440)
        self.minutes_spin.setDecimals(1)
        self.minutes_spin.setSuffix(" min")
        self.minutes_spin.setAccessibleName("Baseline minutes")
        self.steps_spin = QSpinBox()
        self.steps_spin.setRange(0, 1000)
        self.steps_spin.setSpecialValueText("steps: —")
        self.steps_spin.setAccessibleName("Baseline steps")
        self.respondents_spin = QSpinBox()
        self.respondents_spin.setRange(1, 10000)
        self.respondents_spin.setPrefix("× ")
        self.respondents_spin.setAccessibleName("Respondents")
        self.source_edit = QLineEdit()
        self.source_edit.setPlaceholderText("Source, e.g. Team survey Nov 2026 (required)")
        self.source_edit.setAccessibleName("Baseline source")
        self.add_baseline_button = button("Add", icon_name="approve")
        self.add_baseline_button.clicked.connect(self.add_baseline)
        self.delete_baseline_button = button("Delete selected", variant="ghost", icon_name="reject")
        self.delete_baseline_button.clicked.connect(self.delete_baseline)
        for w in (self.category_combo, self.minutes_spin, self.steps_spin, self.respondents_spin):
            form.addWidget(w)
        form.addWidget(self.source_edit, 1)
        form.addWidget(self.add_baseline_button)
        card.body.addLayout(form)
        row = QHBoxLayout()
        self.baseline_error = label("", "error", wrap=True)
        row.addWidget(self.baseline_error, 1)
        row.addWidget(self.delete_baseline_button)
        card.body.addLayout(row)
        return card

    def add_baseline(self) -> None:
        self.baseline_error.setText("")
        minutes = self.minutes_spin.value()
        if minutes <= 0:
            self.baseline_error.setText("Enter the measured minutes (more than 0).")
            return
        if not self.source_edit.text().strip():
            self.baseline_error.setText("Say where the value came from (e.g. 'Team survey, Nov 2026').")
            return
        repos = self.services.ctx.repos
        entry_id = repos.baselines.add(minutes=minutes, category=self.category_combo.currentData(),
                                       interactions=self.steps_spin.value() or None,
                                       respondents=self.respondents_spin.value(), source=self.source_edit.text())
        repos.audit.append("baseline.added", f"Manual baseline added ({minutes:g} min)",
                           details={"id": entry_id, "category": self.category_combo.currentData(), "minutes": minutes,
                                    "respondents": self.respondents_spin.value()})
        self.minutes_spin.setValue(0)
        self.steps_spin.setValue(0)
        self.respondents_spin.setValue(1)
        self.source_edit.clear()
        self.services.notify("Baseline saved. It is used for fixes verified from now on.")
        self.refresh()

    def delete_baseline(self) -> None:
        row = self.baseline_table.currentRow()
        if row < 0:
            return
        entry_id = self.baseline_table.item(row, 0).data(Qt.ItemDataRole.UserRole)
        self.services.ctx.repos.baselines.delete(entry_id)
        self.services.ctx.audit.append("baseline.deleted", "Manual baseline deleted", details={"id": entry_id})
        self.refresh()

    # ------------------------------------------------------------------ refresh
    def refresh(self) -> None:
        ctx = self.services.ctx
        clear_layout(self.banner_slot)
        if ctx.settings.demo_mode:
            self.banner_slot.addWidget(Banner("info", "Demo mode: productivity is measured only from real, saved "
                                                      "sessions. Demo sessions are never counted here."))
        period = self.period_combo.currentData()
        try:
            board = compute(ctx.db, period_start(period))
        except Exception as exc:
            self.banner_slot.addWidget(Banner("error", f"Couldn't read the metrics: {type(exc).__name__}"))
            return
        self.tiles = {}
        for grid, metrics in ((self.week_grid, board.week), (self.employee_grid, board.employee),
                              (self.it_grid, board.it)):
            tiles = [MetricTile(metric) for metric in metrics]
            self.tiles.update({tile.measurement.key: tile for tile in tiles})
            grid.set_items(tiles)
        self._fill_baselines()

    def _fill_baselines(self) -> None:
        repos = self.services.ctx.repos
        entries = repos.baselines.list_all()
        self.baseline_table.setRowCount(len(entries))
        labels = dict(BASELINE_CATEGORIES)
        for row, e in enumerate(entries):
            values = [e["entered_at"][:10], labels.get(e["category"], e["category"]), f"{e['minutes']:g}",
                      str(e["interactions"] or "—"), str(e["respondents"]),
                      e["source"] + (f" · {e['note']}" if e["note"] else "")]
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                if col == 0:
                    item.setData(Qt.ItemDataRole.UserRole, e["id"])
                self.baseline_table.setItem(row, col, item)
        in_use = []
        for key, text in BASELINE_CATEGORIES[1:]:
            baseline = self.services.ctx.baseline_for(key)
            in_use.append(f"{text}: {baseline.seconds / 60:g} min ({baseline.source})" if baseline.is_set
                          else f"{text}: no baseline")
        self.in_use_label.setText("In use now: " + "  ·  ".join(in_use))
