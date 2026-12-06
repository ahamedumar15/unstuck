"""Offer to draft an IT ticket when Unstuck couldn't solve the problem.

Shown after an Unresolved/Inconclusive verification, when there is no safe automatic fix, or when
the diagnosis found or measured nothing. Creating a ticket changes nothing on the laptop and sends
nothing anywhere: it is a local draft the user can copy or export.

**Prepare IT ticket** first opens a short interview below the reason text: four fixed questions, one at
a time, answered with taps on chips (or skipped). Only answer keys are kept; the ticket is created once,
after the last question or "Skip questions".
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from app.core.models import Ticket
from app.i18n import t
from app.tickets.interview import QUESTIONS, answer_text, question_text
from app.ui.components.badges import DemoBadge
from app.ui.components.common import button, clear_layout, icon_label, label
from app.ui.components.flow_layout import FlowLayout
from app.ui.styles.theme import PALETTE, tint


CHIP_TEXT_MAX = 200  # px: a longer answer breaks onto two lines, so a chip always fits a 360px chat


def _wrap_chip(chip: QPushButton, words: str) -> None:
    """Break a long answer onto more lines (a push button can't word-wrap by itself). The accessible
    name keeps the answer on one line."""
    chip.ensurePolished()
    metrics = chip.fontMetrics()
    if metrics.horizontalAdvance(words) <= CHIP_TEXT_MAX:
        return
    lines: list[str] = []
    for word in words.split():
        if lines and metrics.horizontalAdvance(f"{lines[-1]} {word}") <= CHIP_TEXT_MAX:
            lines[-1] = f"{lines[-1]} {word}"
        else:
            lines.append(word)
    chip.setText("\n".join(lines))


class TicketOffer(QFrame):
    interview_started = Signal()
    question_shown = Signal(str)  # the question's text, to be read aloud
    create_clicked = Signal(dict)  # the user's report: question key -> answer key (skipped questions absent)
    view_clicked = Signal()

    def __init__(self, reason: str, lang: str = "en", *, simulated: bool = False,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.reason = reason
        self.lang = lang
        self.ticket: Ticket | None = None
        self._report: dict[str, str] = {}
        self._index = -1  # the question on screen; -1 before the interview starts
        self._measured = 0
        self._total = 0
        self._done = False  # the questions are over and the report was sent
        self.answer_buttons: dict[str, QPushButton] = {}  # answer key -> chip, for the question on screen
        self.setObjectName("TicketOffer")
        self.apply_theme()
        col = QVBoxLayout(self)
        col.setContentsMargins(14, 10, 14, 12)
        col.setSpacing(6)
        head = QHBoxLayout()
        head.addWidget(icon_label("tickets", PALETTE.violet, 15))
        head.addWidget(label(t("ticket.offer.title", lang), "cardTitle", wrap=True), 1)
        if simulated:
            head.addWidget(DemoBadge())
        col.addLayout(head)
        self.text_label = label(f"{t(f'ticket.reason.{reason}', lang)} {t('ticket.offer.body', lang)}", "muted",
                                wrap=True)
        col.addWidget(self.text_label)
        col.addWidget(self._build_stepper())
        self.watching_label = label(t("ticket.offer.watching", lang), "muted", wrap=True)
        self.watching_label.hide()
        col.addWidget(self.watching_label)
        self.status_label = label("", "faint", wrap=True)
        self.status_label.hide()
        col.addWidget(self.status_label)
        row = FlowLayout(align=Qt.AlignmentFlag.AlignRight)  # wraps when the offer is narrow
        row.add_stretch()
        self.view_button = button(t("ticket.offer.view", lang), variant="ghost", icon_name="arrow_right")
        self.view_button.clicked.connect(self.view_clicked.emit)
        self.view_button.hide()
        self.create_button = button(t("ticket.offer.create", lang), icon_name="tickets")
        self.create_button.clicked.connect(self._create)
        row.addWidget(self.view_button)
        row.addWidget(self.create_button)
        col.addLayout(row)

    def apply_theme(self) -> None:
        self.setStyleSheet(f"QFrame#TicketOffer {{ background: {tint(PALETTE.violet, 0.07)}; border: 1px solid "
                           f"{tint(PALETTE.violet, 0.35)}; border-radius: 10px; }}")

    def _build_stepper(self) -> QWidget:
        self.stepper = QWidget()
        box = QVBoxLayout(self.stepper)
        box.setContentsMargins(0, 4, 0, 0)
        box.setSpacing(6)
        self.meter_label = label("", "faint", wrap=True)
        box.addWidget(self.meter_label)
        self.progress_label = label("", "faint", wrap=True)
        box.addWidget(self.progress_label)
        self.question_label = label("", "cardTitle", wrap=True)
        box.addWidget(self.question_label)
        self.chips = FlowLayout()  # the answers wrap onto more lines in a narrow chat
        box.addLayout(self.chips)
        controls = FlowLayout(align=Qt.AlignmentFlag.AlignRight)
        controls.add_stretch()
        self.skip_all_button = button(t("ticket.interview.skip_all", self.lang), variant="ghost")
        self.skip_all_button.clicked.connect(self.skip_all)
        self.skip_button = button(t("ticket.interview.skip", self.lang), variant="ghost")
        self.skip_button.clicked.connect(self.skip)
        controls.addWidget(self.skip_all_button)
        controls.addWidget(self.skip_button)
        box.addLayout(controls)
        self.stepper.hide()
        return self.stepper

    @property
    def report(self) -> dict[str, str]:
        return dict(self._report)

    def _create(self) -> None:
        self.create_button.setEnabled(False)  # one ticket per offer
        if self._done:  # the questions are over and creating failed: try again with the same answers
            self.create_clicked.emit(self.report)
        else:
            self.interview_started.emit()

    # ------------------------------------------------------------------ interview
    def start_interview(self, measured: int, total: int) -> None:
        """Show the first question. ``measured`` of ``total`` triage questions are answered by the evidence
        alone; each answer adds one to the meter (``total`` 0 hides the meter)."""
        if self._index >= 0 or self._done:
            return
        self._measured, self._total = measured, total
        self.create_button.hide()
        self.stepper.show()
        self.meter_label.setVisible(total > 0)
        self._show_question(0)

    def answer(self, key: str, answer: str) -> None:
        if self._done or not 0 <= self._index < len(QUESTIONS) or QUESTIONS[self._index].key != key \
                or answer not in QUESTIONS[self._index].answers:
            return
        self._report[key] = answer
        self._next()

    def skip(self) -> None:
        if not self._done and self._index >= 0:
            self._next()

    def skip_all(self) -> None:
        if not self._done and self._index >= 0:
            self._finish()

    def _next(self) -> None:
        if self._index + 1 < len(QUESTIONS):
            self._show_question(self._index + 1)
        else:
            self._finish()

    def _show_question(self, index: int) -> None:
        self._index = index
        question = QUESTIONS[index]
        self._update_meter()
        self.progress_label.setText(t("ticket.interview.progress", self.lang, n=index + 1, total=len(QUESTIONS)))
        text = question_text(question.key, self.lang)
        self.question_label.setText(text)
        clear_layout(self.chips)
        self.answer_buttons = {}
        for answer in question.answers:
            words = answer_text(question.key, answer, self.lang)
            chip = button(words, variant="ghost")
            chip.setAccessibleName(words)
            _wrap_chip(chip, words)
            chip.clicked.connect(lambda _=False, k=question.key, a=answer: self.answer(k, a))
            self.chips.addWidget(chip)
            self.answer_buttons[answer] = chip
        self.question_shown.emit(text)

    def _update_meter(self) -> None:
        self.meter_label.setText(t("ticket.interview.meter", self.lang, n=self._measured + len(self._report),
                                   total=self._total))

    def _finish(self) -> None:
        self._done = True
        self._update_meter()
        for widget in (*self.answer_buttons.values(), self.skip_button, self.skip_all_button):
            widget.setEnabled(False)
        self.create_clicked.emit(self.report)

    # ------------------------------------------------------------------ result
    def set_created(self, ticket: Ticket) -> None:
        self.ticket = ticket
        self.create_button.hide()
        self.stepper.hide()
        self.view_button.show()
        self.watching_label.setVisible(ticket.reference is not None)
        self.text_label.setText(t("ticket.offer.created", self.lang, id=ticket.id, fields=ticket.fields_populated or 0,
                                  total=ticket.fields_total or 0))

    def set_status(self, text: str) -> None:
        self.status_label.setText(text)
        self.status_label.setVisible(bool(text))

    def set_failed(self, text: str) -> None:
        self.create_button.setEnabled(True)
        self.create_button.show()  # after the questions: retry with the same answers
        if self._done:
            self.stepper.hide()
        self.set_status(text)
