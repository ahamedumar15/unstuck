"""Verification panel shown under an executed fix: a live timeline while measuring, then the
before / after / difference table, the verdict, its explanation and the productivity timer.

Everything shown comes from measurements; the panel never shows a number it was not given.
"""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QProgressBar, QSizePolicy, QVBoxLayout, QWidget

from app.core.models import VerificationVerdict
from app.i18n import t
from app.metrics.productivity import ProductivityReport
from app.ui.components.badges import DemoBadge, Pill
from app.ui.components.common import button, clear_layout, icon_label, label
from app.ui.components.flow_layout import FlowLayout, flow_group
from app.ui.components.state_view import Spinner
from app.ui.styles.theme import PALETTE, VERDICT_STYLE, tint
from app.verification.models import MetricComparison, Outcome, TimelineEvent, VerificationResult

VERDICT_ICON = {
    VerificationVerdict.IMPROVED: "approve",
    VerificationVerdict.UNRESOLVED: "warning",
    VerificationVerdict.INCONCLUSIVE: "info",
    VerificationVerdict.NOT_RUN: "info",
}


def _clock(at: datetime) -> str:
    return at.astimezone().strftime("%H:%M:%S")


def _delta_color(c: MetricComparison) -> str:
    if c.outcome is Outcome.IMPROVED:
        return PALETTE.ok
    if c.outcome is Outcome.WORSE:
        return PALETTE.error
    if c.outcome in (Outcome.NOT_IMPROVED, Outcome.NOISY, Outcome.INSUFFICIENT):
        return PALETTE.warning if c.primary else PALETTE.text_muted
    return PALETTE.text_muted


class CompareTable(QFrame):
    """Measurement / before / after / difference. Wide: four columns. Too narrow for those (the chat
    popup): each measurement gets its name on one line and its three numbers on the next."""

    GAP = 14

    def __init__(self, comparisons: list[MetricComparison], lang: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("CompareTable")
        # Width comes from the parent; the table re-flows instead of forcing a minimum width.
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(10, 8, 10, 8)
        self._grid.setHorizontalSpacing(self.GAP)
        self._grid.setVerticalSpacing(5)
        self.headers = [label(t(key, lang).upper(), "section")
                        for key in ("verify.metric", "verify.before", "verify.after", "verify.difference")]
        self.rows: list[tuple[QWidget, QWidget, QWidget, QWidget]] = []
        self.cells: dict[str, tuple[str, str, str]] = {}
        self._deltas: list[tuple[QWidget, MetricComparison]] = []
        for c in comparisons:
            name = label(c.label, wrap=True)
            if c.primary:
                name.setStyleSheet("font-weight: 600;")
            delta = label(c.delta_text)
            self._deltas.append((delta, c))
            self.rows.append((name, label(c.before_text), label(c.after_text), delta))
            self.cells[c.key] = (c.before_text, c.after_text, c.delta_text)
        self.apply_theme()
        self.narrow = False
        self._arrange(narrow=False)
        # One line of the widest cells decides when four columns no longer fit.
        longest = max((self.fontMetrics().horizontalAdvance(c.label) for c in comparisons), default=0)
        numbers = [max(w.sizeHint().width() for w in col) for col in zip(*self.rows, strict=True)]             if self.rows else [0] * 4
        numbers[0] = min(max(numbers[0], longest), 190)
        header = [h.sizeHint().width() for h in self.headers]
        self._wide_width = sum(max(n, h) for n, h in zip(numbers, header, strict=True)) + 3 * self.GAP + 20 + 2

    def apply_theme(self) -> None:
        self.setStyleSheet(f"QFrame#CompareTable {{ background: {tint(PALETTE.accent, 0.04)}; "
                           f"border: 1px solid {PALETTE.border}; border-radius: 8px; }}")
        for delta, c in self._deltas:
            delta.setStyleSheet(f"color: {_delta_color(c)}; font-weight: 600;")

    def _arrange(self, narrow: bool) -> None:
        self.narrow = narrow
        grid = self._grid
        for widget in [*self.headers, *(w for row in self.rows for w in row)]:
            grid.removeWidget(widget)
        for column in range(4):
            grid.setColumnStretch(column, 0)
        if not narrow:
            for column, header in enumerate(self.headers):
                grid.addWidget(header, 0, column)
            for r, row in enumerate(self.rows, start=1):
                row[0].setContentsMargins(0, 0, 0, 0)
                for column, widget in enumerate(row):
                    grid.addWidget(widget, r, column)
            grid.setColumnStretch(0, 1)
            self.headers[0].setVisible(True)
            return
        for column, header in enumerate(self.headers[1:]):  # the name sits above its numbers instead
            grid.addWidget(header, 0, column)
        self.headers[0].setVisible(False)
        for r, (name, before, after, delta) in enumerate(self.rows):
            name.setContentsMargins(0, 6 if r else 2, 0, 0)  # a little air between measurements
            grid.addWidget(name, 1 + 2 * r, 0, 1, 3)
            for column, widget in enumerate((before, after, delta)):
                grid.addWidget(widget, 2 + 2 * r, column)
        for column in range(3):
            grid.setColumnStretch(column, 1)

    def resizeEvent(self, event) -> None:  # noqa: N802, ANN001
        super().resizeEvent(event)
        narrow = self.width() < self._wide_width
        if narrow != self.narrow:
            self._arrange(narrow)
            self.updateGeometry()


class VerificationPanel(QFrame):
    def __init__(self, lang: str, window_s: float, *, simulated: bool = False, compact: bool = False,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.lang = lang
        # Compact (Overview instant fixes): a progress line, then the verdict and its one-sentence
        # explanation. The measurement table, notes and timeline are one click away under "Details".
        self.compact = compact
        self.details_button = None
        self.window_s = window_s
        self.result: VerificationResult | None = None
        self.report: ProductivityReport | None = None
        self.events: list[TimelineEvent] = []
        self._executed_at: datetime | None = None
        self.setObjectName("VerificationPanel")
        self._style_panel()
        col = QVBoxLayout(self)
        col.setContentsMargins(14, 12, 14, 14)
        col.setSpacing(8)

        head = FlowLayout()  # wraps when the panel is narrow (the chat popup)
        head.addWidget(icon_label("gauge", PALETTE.accent, 15))
        head.addWidget(label(t("verify.title", lang), "cardTitle", wrap=True))
        head.add_stretch()
        self.spinner = Spinner(14)
        self.verdict_pill = Pill(t("verify.pill_measuring", lang), PALETTE.accent)
        head.addWidget(flow_group(self.spinner, self.verdict_pill, *([DemoBadge()] if simulated else [])))
        col.addLayout(head)

        self.status_label = label(t("verify.measuring", lang, seconds=int(window_s)), "muted", wrap=True)
        col.addWidget(self.status_label)
        self.progress = QProgressBar()
        self.progress.setRange(0, max(1, int(window_s)))
        self.progress.setTextVisible(False)
        self.progress.setAccessibleName("Verification progress")
        self._style_progress()
        col.addWidget(self.progress)

        self.result_box = QVBoxLayout()
        self.result_box.setSpacing(8)
        col.addLayout(self.result_box)

        self.more = QWidget()  # measurement table, notes and timeline
        more = QVBoxLayout(self.more)
        more.setContentsMargins(0, 0, 0, 0)
        more.setSpacing(8)
        self.details_box = QVBoxLayout()
        self.details_box.setSpacing(8)
        more.addLayout(self.details_box)
        more.addWidget(label(t("verify.timeline", lang).upper(), "section", wrap=True))
        self.timeline_box = QVBoxLayout()
        self.timeline_box.setSpacing(3)
        more.addLayout(self.timeline_box)
        self.more.setVisible(not compact)
        col.addWidget(self.more)

        self.productivity_box = QVBoxLayout()
        self.productivity_box.setSpacing(3)
        col.addLayout(self.productivity_box)

    # ------------------------------------------------------------------ live updates
    def add_event(self, event: TimelineEvent) -> None:
        """Progress from the worker thread (delivered on the UI thread)."""
        if event.kind == "executed":
            self._executed_at = event.at
        if event.kind == "observing" and self._executed_at is not None:
            elapsed = (event.at - self._executed_at).total_seconds()
            self.progress.setValue(int(min(self.window_s, max(0.0, elapsed))))
            self.status_label.setText(event.text)
            return  # progress ticks update the bar; only milestones go on the timeline
        self.events.append(event)
        self._timeline_row(event)

    def _timeline_row(self, event: TimelineEvent) -> None:
        row = QHBoxLayout()
        row.setSpacing(8)
        stamp = label(_clock(event.at), "faint")
        stamp.setMinimumWidth(58)
        row.addWidget(stamp, alignment=Qt.AlignmentFlag.AlignTop)
        row.addWidget(label(event.text, wrap=True), 1)
        self.timeline_box.addLayout(row)

    def apply_theme(self) -> None:
        self._style_panel()
        self._style_progress()

    def _style_panel(self) -> None:
        self.setStyleSheet(
            f"QFrame#VerificationPanel {{ background: {PALETTE.surface_alt}; border: 1px solid {PALETTE.border};"
            "border-radius: 10px; }"
        )

    def _style_progress(self) -> None:
        # The panel background is surface_alt; give the track its own colour so progress is visible.
        self.progress.setStyleSheet(f"QProgressBar {{ background: {PALETTE.border}; }}")

    # ------------------------------------------------------------------ result
    def set_result(self, result: VerificationResult) -> None:
        self.result = result
        lang = self.lang
        self.spinner.hide()
        self.progress.setValue(self.progress.maximum())
        self.progress.hide()
        _, color = VERDICT_STYLE[result.verdict]
        self.verdict_pill.setText(t(f"verdict.{result.verdict.value}", lang))
        self.verdict_pill.set_color(color)
        self.status_label.hide()

        # Timeline: replace the live rows with the final, timestamped milestones.
        clear_layout(self.timeline_box)
        self.events = list(result.timeline)
        for event in self.events:
            self._timeline_row(event)

        clear_layout(self.result_box)
        clear_layout(self.details_box)
        verdict_row = FlowLayout()  # the Details button drops below the sentence when there is no room
        verdict_row.add_top(icon_label(VERDICT_ICON[result.verdict], color, 16))
        self.explanation_label = label(result.explanation, wrap=True)
        self.explanation_label.setStyleSheet("font-weight: 600;")
        verdict_row.add_fill(self.explanation_label, top=True)
        if self.compact:
            self.details_button = button(t("ui.details", lang), variant="ghost", icon_name="list")
            self.details_button.setCheckable(True)
            self.details_button.toggled.connect(self._toggle_more)
            verdict_row.addWidget(self.details_button)
        self.result_box.addLayout(verdict_row)

        if result.comparisons:
            self.table = self._table(result.comparisons)
            self.details_box.addWidget(self.table)
        if result.reasons:
            self.details_box.addWidget(label(t("verify.why", lang).upper(), "section", wrap=True))
            for reason in result.reasons:
                row = QHBoxLayout()
                row.setSpacing(6)
                row.addWidget(icon_label("info", PALETTE.text_faint, 12), alignment=Qt.AlignmentFlag.AlignTop)
                row.addWidget(label(reason, "muted", wrap=True), 1)
                self.details_box.addLayout(row)

    def _toggle_more(self, shown: bool) -> None:
        self.more.setVisible(shown)
        if self.details_button is not None:
            self.details_button.setText(t("ui.hide_details" if shown else "ui.details", self.lang))

    def _table(self, comparisons: list[MetricComparison]) -> QFrame:
        table = CompareTable(comparisons, self.lang)
        self.cells = table.cells
        return table

    def set_productivity(self, report: ProductivityReport | None) -> None:
        self.report = report
        clear_layout(self.productivity_box)
        if report is None:
            return
        self.productivity_box.addWidget(label(t("prod.title", self.lang).upper(), "section", wrap=True))
        for i, line in enumerate(report.lines(self.lang)):
            row = QHBoxLayout()
            row.setSpacing(6)
            row.addWidget(icon_label("timer" if i == 0 else "chart", PALETTE.violet, 12),
                          alignment=Qt.AlignmentFlag.AlignTop)
            row.addWidget(label(line, "muted" if i else None, wrap=True), 1)
            self.productivity_box.addLayout(row)

    def set_failed(self, exc: Exception) -> None:
        self.spinner.hide()
        self.progress.hide()
        self.verdict_pill.setText(t("verdict.inconclusive", self.lang))
        self.status_label.setText(t("verify.failed", self.lang, error=type(exc).__name__))
        self.status_label.show()
