"""The Gemini agent's live step list, shown inside the assistant's reply while it investigates.

A compact vertical list: a muted title ("Investigating…"), then one line per tool the agent ran (catalog
text in the conversation language). The last line carries a spinner while the agent works; finished
lines get a tick. ``finish()`` ticks the last line; ``fail()`` ends it neutrally (the rules card follows).
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from app.ui.components.common import label
from app.ui.styles.theme import PALETTE

SPINNER_FRAMES = "◐◓◑◒"
SPINNER_INTERVAL_MS = 140
DONE_MARK = "✓"
ENDED_MARK = "–"  # neutral: the agent stopped, nothing failed for the user


class AgentSteps(QFrame):
    def __init__(self, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("AgentSteps")
        self.state = "running"  # running | done | failed
        self._frame = 0
        self._col = QVBoxLayout(self)
        self._col.setContentsMargins(0, 0, 0, 0)
        self._col.setSpacing(3)
        self.title_mark, self.title_label = self._line(title, "muted")
        self._rows: list[tuple[QLabel, QLabel]] = []
        self.title_mark.setText(self.spinner_frame())
        self._timer = QTimer(self)
        self._timer.setInterval(SPINNER_INTERVAL_MS)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    # ------------------------------------------------------------------ public
    @property
    def steps(self) -> list[str]:
        return [text.text() for _, text in self._rows]

    def marks(self) -> list[str]:
        return [mark.text() for mark, _ in self._rows]

    def spinner_frame(self) -> str:
        return SPINNER_FRAMES[self._frame % len(SPINNER_FRAMES)]

    def add_step(self, text: str) -> None:
        if self.state != "running":
            return
        if self._rows:
            self._set_mark(self._rows[-1][0], DONE_MARK, PALETTE.ok)
        else:
            self.title_mark.setText("")
        mark, line = self._line(text, None)
        self._rows.append((mark, line))
        mark.setText(self.spinner_frame())

    def finish(self) -> None:
        self._end("done", DONE_MARK, PALETTE.ok)

    def fail(self) -> None:
        self._end("failed", ENDED_MARK, PALETTE.neutral)

    # ------------------------------------------------------------------ helpers
    def _line(self, text: str, role: str | None) -> tuple[QLabel, QLabel]:
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        mark = QLabel()
        mark.setFixedWidth(16)
        mark.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self._color_mark(mark, PALETTE.accent)
        line = label(text, role, wrap=True)
        line.setTextFormat(Qt.TextFormat.PlainText)
        line.setAccessibleName(text)
        row.addWidget(mark)
        row.addWidget(line, 1)
        self._col.addLayout(row)
        return mark, line

    @classmethod
    def _set_mark(cls, mark: QLabel, text: str, color: str) -> None:
        mark.setText(text)
        cls._color_mark(mark, color)

    @staticmethod
    def _color_mark(mark: QLabel, color: str) -> None:
        # A palette token is remembered by its role so a switch re-colours it; a plain colour stays as given.
        role = getattr(color, "role", None)
        mark.setProperty("markRole", role or "")
        mark.setProperty("markColor", "" if role else str(color))
        mark.setStyleSheet(f"color: {color};")

    def apply_theme(self) -> None:
        for mark in [self.title_mark, *(m for m, _ in self._rows)]:
            role = mark.property("markRole")
            self._color_mark(mark, getattr(PALETTE, role) if role else mark.property("markColor"))

    def _active_mark(self) -> QLabel:
        return self._rows[-1][0] if self._rows else self.title_mark

    def _tick(self) -> None:
        self._frame += 1
        self._active_mark().setText(self.spinner_frame())

    def _end(self, state: str, mark: str, color: str) -> None:
        if self.state != "running":
            return
        self.state = state
        self._timer.stop()
        # "Investigating…" would read as still working once it ended; with no steps there is nothing to show.
        self.title_mark.hide()
        self.title_label.hide()
        if not self._rows:
            self.hide()
        if self._rows:
            self._set_mark(self._rows[-1][0], mark, color)
        else:
            self.title_mark.setText("")
