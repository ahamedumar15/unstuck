"""Verification panel shown under an executed fix: a live timeline while measuring, then the
before / after / difference table, the verdict, its explanation and the productivity timer.

Everything shown comes from measurements; the panel never shows a number it was not given.
"""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QGridLayout, QHBoxLayout, QProgressBar, QVBoxLayout, QWidget

from app.core.models import VerificationVerdict
from app.i18n import t
from app.metrics.productivity import ProductivityReport
from app.ui.components.badges import DemoBadge, Pill
from app.ui.components.common import button, clear_layout, icon_label, label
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
        self.setStyleSheet(
            f"QFrame#VerificationPanel {{ background: {PALETTE.surface_alt}; border: 1px solid {PALETTE.border};"
            "border-radius: 10px; }"
        )
        col = QVBoxLayout(self)
        col.setContentsMargins(14, 12, 14, 14)
        col.setSpacing(8)

        head = QHBoxLayout()
        head.addWidget(icon_label("gauge", PALETTE.accent, 15))
        head.addWidget(label(t("verify.title", lang), "cardTitle"), 1)
        self.spinner = Spinner(14)
        head.addWidget(self.spinner)
        self.verdict_pill = Pill(t("verify.pill_measuring", lang), PALETTE.accent)
        head.addWidget(self.verdict_pill)
        if simulated:
            head.addWidget(DemoBadge())
        col.addLayout(head)

        self.status_label = label(t("verify.measuring", lang, seconds=int(window_s)), "muted", wrap=True)
        col.addWidget(self.status_label)
        self.progress = QProgressBar()
        self.progress.setRange(0, max(1, int(window_s)))
        self.progress.setTextVisible(False)
        self.progress.setAccessibleName("Verification progress")
        # The panel background is surface_alt; give the track its own colour so progress is visible.
        self.progress.setStyleSheet(f"QProgressBar {{ background: {PALETTE.border}; }}")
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
        more.addWidget(label(t("verify.timeline", lang).upper(), "section"))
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
        verdict_row = QHBoxLayout()
        verdict_row.addWidget(icon_label(VERDICT_ICON[result.verdict], color, 16), alignment=Qt.AlignmentFlag.AlignTop)
        self.explanation_label = label(result.explanation, wrap=True)
        self.explanation_label.setStyleSheet("font-weight: 600;")
        verdict_row.addWidget(self.explanation_label, 1)
        if self.compact:
            self.details_button = button(t("ui.details", lang), variant="ghost", icon_name="list")
            self.details_button.setCheckable(True)
            self.details_button.toggled.connect(self._toggle_more)
            verdict_row.addWidget(self.details_button, alignment=Qt.AlignmentFlag.AlignTop)
        self.result_box.addLayout(verdict_row)

        if result.comparisons:
            self.table = self._table(result.comparisons)
            self.details_box.addWidget(self.table)
        if result.reasons:
            self.details_box.addWidget(label(t("verify.why", lang).upper(), "section"))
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
        box = QFrame()
        box.setObjectName("CompareTable")
        box.setStyleSheet(f"QFrame#CompareTable {{ background: {tint(PALETTE.accent, 0.04)}; "
                          f"border: 1px solid {PALETTE.border}; border-radius: 8px; }}")
        grid = QGridLayout(box)
        grid.setContentsMargins(10, 8, 10, 8)
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(5)
        headers = [t("verify.metric", self.lang), t("verify.before", self.lang), t("verify.after", self.lang),
                   t("verify.difference", self.lang)]
        for col, text in enumerate(headers):
            grid.addWidget(label(text.upper(), "section"), 0, col)
        self.cells: dict[str, tuple[str, str, str]] = {}
        for row, c in enumerate(comparisons, start=1):
            name = label(c.label, wrap=True)
            if c.primary:
                name.setStyleSheet("font-weight: 600;")
            grid.addWidget(name, row, 0)
            grid.addWidget(label(c.before_text), row, 1)
            grid.addWidget(label(c.after_text), row, 2)
            delta = label(c.delta_text)
            delta.setStyleSheet(f"color: {_delta_color(c)}; font-weight: 600;")
            grid.addWidget(delta, row, 3)
            self.cells[c.key] = (c.before_text, c.after_text, c.delta_text)
        grid.setColumnStretch(0, 1)
        return box

    def set_productivity(self, report: ProductivityReport | None) -> None:
        self.report = report
        clear_layout(self.productivity_box)
        if report is None:
            return
        self.productivity_box.addWidget(label(t("prod.title", self.lang).upper(), "section"))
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
