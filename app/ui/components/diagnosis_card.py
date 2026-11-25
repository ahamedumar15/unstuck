"""Structured diagnosis display: category, severity, confidence, factor, evidence, ruled out,
limitations, and which engine wrote the explanation."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from app.core.models import EvidenceKind
from app.diagnosis.schema import Diagnosis, DiagnosisSource, IssueCategory, Severity
from app.i18n import t
from app.ui.components.badges import DemoBadge, Pill
from app.ui.components.common import clear_layout, icon_label, label
from app.ui.components.state_view import Spinner
from app.ui.styles.theme import PALETTE

SEVERITY_COLOR = {
    Severity.NONE: PALETTE.ok, Severity.LOW: PALETTE.accent,
    Severity.MEDIUM: PALETTE.warning, Severity.HIGH: PALETTE.error,
}
CATEGORY_ICON = {
    IssueCategory.HIGH_MEMORY: "memory", IssueCategory.HIGH_CPU: "cpu", IssueCategory.LOW_DISK: "disk",
    IssueCategory.NETWORK: "network", IssueCategory.NO_ISSUE_DETECTED: "shield",
    IssueCategory.INSUFFICIENT_DATA: "info",
}
SOURCE_LABEL = {
    DiagnosisSource.RULES: "Built-in rules", DiagnosisSource.GEMINI: "Gemini",
    DiagnosisSource.OLLAMA: "Gemma (local)",
}


def _section(title: str) -> QWidget:
    return label(title.upper(), "section")


class DiagnosisCard(QFrame):
    def __init__(self, diagnosis: Diagnosis, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("role", "cardInner")
        self._col = QVBoxLayout(self)
        self._col.setContentsMargins(14, 12, 14, 14)
        self._col.setSpacing(10)
        self.ai_row = QWidget()
        ai_layout = QHBoxLayout(self.ai_row)
        ai_layout.setContentsMargins(0, 0, 0, 0)
        ai_layout.setSpacing(8)
        self.ai_spinner = Spinner(14)
        self.ai_label = label("", "faint", wrap=True)
        ai_layout.addWidget(self.ai_spinner)
        ai_layout.addWidget(self.ai_label, 1)
        self.set_diagnosis(diagnosis)

    # ------------------------------------------------------------------ content
    def set_diagnosis(self, d: Diagnosis) -> None:
        self.diagnosis = d
        lang = d.language
        self.ai_row.setParent(None)
        clear_layout(self._col)

        head = QHBoxLayout()
        head.setSpacing(8)
        head.addWidget(icon_label(CATEGORY_ICON[d.issue_category], SEVERITY_COLOR[d.severity], 16))
        self.category_label = label(t(f"cat.{d.issue_category.value}", lang), "cardTitle")
        head.addWidget(self.category_label)
        head.addStretch(1)
        if d.severity is not Severity.NONE:
            self.severity_pill = Pill(f"{t('ui.severity', lang)}: {t(f'sevlabel.{d.severity.value}', lang)}",
                                      SEVERITY_COLOR[d.severity])
            head.addWidget(self.severity_pill)
        self.confidence_pill = Pill(f"{t('ui.confidence', lang)}: {d.confidence:.0%}", PALETTE.violet)
        self.confidence_pill.setToolTip(
            "Computed by Unstuck from the measurements (never by AI):\n" + "\n".join(d.confidence_basis))
        head.addWidget(self.confidence_pill)
        self.source_pill = Pill(SOURCE_LABEL[d.source], PALETTE.accent if d.source is not DiagnosisSource.RULES
                                else PALETTE.neutral)
        head.addWidget(self.source_pill)
        if d.is_simulated:
            head.addWidget(DemoBadge())
        self._col.addLayout(head)

        self._col.addWidget(label(t("ui.factor", lang), "faint"))
        self.factor_label = label(d.likely_contributing_factor, "cardTitle", wrap=True)
        self._col.addWidget(self.factor_label)
        self.explanation_label = label(d.explanation, wrap=True)
        self._col.addWidget(self.explanation_label)
        self.caption_label = None
        if d.english_caption and d.language != "en":
            self.caption_label = label(t("voice.caption", "en", text=d.english_caption), "faint", wrap=True)
            self._col.addWidget(self.caption_label)

        if d.evidence:
            self._col.addWidget(_section(t("ui.evidence", lang)))
            for fact in d.evidence[:8]:
                self._col.addWidget(self._evidence_row(fact.kind, fact.text, lang))
        self._list(t("ui.ruled_out", lang), d.ruled_out, "approve", PALETTE.text_faint)
        self._list(t("ui.limitations", lang), d.limitations, "info", PALETTE.text_faint)
        self._col.addWidget(self.ai_row)
        self.ai_row.setVisible(bool(self.ai_label.text()))

    def _evidence_row(self, kind: EvidenceKind, text: str, lang: str) -> QWidget:
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        observed = kind is EvidenceKind.OBSERVED
        pill = Pill(t("ui.observed" if observed else "ui.assumption", lang), PALETTE.ok if observed else PALETTE.violet)
        pill.setToolTip("Measured on this device." if observed else "Inferred — not proven by a measurement.")
        layout.addWidget(pill, alignment=Qt.AlignmentFlag.AlignTop)
        layout.addWidget(label(text, wrap=True), 1)
        return row

    def _list(self, title: str, items: list[str], icon_name: str, color: str) -> None:
        if not items:
            return
        self._col.addWidget(_section(title))
        for text in items[:6]:
            row = QHBoxLayout()
            row.setSpacing(8)
            row.addWidget(icon_label(icon_name, color, 13), alignment=Qt.AlignmentFlag.AlignTop)
            row.addWidget(label(text, "muted", wrap=True), 1)
            self._col.addLayout(row)

    # ------------------------------------------------------------------ AI status
    def set_ai_status(self, text: str, busy: bool) -> None:
        self.ai_label.setText(text)
        self.ai_spinner.setVisible(busy)
        self.ai_row.setVisible(bool(text))
