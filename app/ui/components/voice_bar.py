"""Voice bar above the composer: listening, transcribing, transcript preview, speaking, error.

Hidden when idle. Recognised speech is always shown as text (and can be corrected) before it is
sent; Sinhala and Tamil transcripts show an English caption when one is available.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QPlainTextEdit, QProgressBar, QVBoxLayout, QWidget

from app.i18n import t
from app.ui.components.common import button, clear_layout, icon_label, label
from app.ui.components.flow_layout import FlowLayout
from app.ui.components.state_view import Spinner
from app.ui.styles.theme import PALETTE, tint
from app.voice.models import Transcript, VoiceState


class VoiceBar(QFrame):
    stop_clicked = Signal()  # stop recording → transcribe
    cancel_clicked = Signal()  # drop the recording
    send_clicked = Signal(str)  # (possibly corrected) transcript text
    retry_clicked = Signal()
    discard_clicked = Signal()
    stop_speaking_clicked = Signal()
    open_settings_clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.state = VoiceState.IDLE
        self.compact = False  # narrow hosts (the chat popup) stack rows that would not fit side by side
        self.lang = "en"
        self.transcript: Transcript | None = None
        self.setObjectName("VoiceBar")
        self._col = QVBoxLayout(self)
        self._col.setContentsMargins(12, 10, 12, 10)
        self._col.setSpacing(6)
        self._pulse = QTimer(self)
        self._pulse.setInterval(450)
        self._pulse.timeout.connect(self._blink)
        self._pulse_on = False
        self.status_label = label()
        self.preview_edit: QPlainTextEdit | None = None
        self.level_bar: QProgressBar | None = None
        self.elapsed_label = None
        self.dot = None
        self.notes: list[str] = []
        self.hide()

    # ------------------------------------------------------------------ states
    def _frame(self, color: str) -> None:
        self._pulse.stop()
        self.setStyleSheet(f"QFrame#VoiceBar {{ background: {tint(color, 0.08)}; border: 1px solid "
                           f"{tint(color, 0.35)}; border-radius: 10px; }}")
        clear_layout(self._col)
        self.preview_edit = self.level_bar = self.elapsed_label = self.dot = None
        self.notes = []
        self.show()

    def set_idle(self) -> None:
        self._pulse.stop()
        self.state = VoiceState.IDLE
        self.transcript = None
        clear_layout(self._col)
        self.hide()

    def set_compact(self, compact: bool) -> None:
        """Applies to the next state shown."""
        self.compact = compact

    @staticmethod
    def _actions(*widgets: QWidget) -> FlowLayout:
        """Buttons on the right; they wrap onto a second line when the bar is too narrow for them."""
        row = FlowLayout(align=Qt.AlignmentFlag.AlignRight)
        row.add_stretch()
        for widget in widgets:
            row.addWidget(widget)
        return row

    def set_listening(self, lang: str) -> None:
        self.lang = lang
        self._frame(PALETTE.error)
        self.state = VoiceState.LISTENING
        row = QHBoxLayout()
        self.dot = label("●")
        self.dot.setAccessibleName("Recording")
        row.addWidget(self.dot)
        self.status_label = label(t("voice.listening", lang), "cardTitle", wrap=self.compact)
        row.addWidget(self.status_label)
        self.elapsed_label = label("0:00", "muted")
        row.addWidget(self.elapsed_label)
        if self.compact:
            row.addStretch(1)
            self._col.addLayout(row)
            row = QHBoxLayout()
        self.level_bar = QProgressBar()
        self.level_bar.setRange(0, 100)
        self.level_bar.setTextVisible(False)
        self.level_bar.setAccessibleName("Microphone level")
        self.level_bar.setStyleSheet(f"QProgressBar {{ background: {PALETTE.border}; }} "
                                     f"QProgressBar::chunk {{ background: {PALETTE.error}; border-radius: 3px; }}")
        row.addWidget(self.level_bar, 1)
        cancel = button(t("voice.discard", lang), variant="ghost")
        cancel.clicked.connect(self.cancel_clicked.emit)
        stop = button(t("voice.stop", lang), icon_name="stop")
        stop.clicked.connect(self.stop_clicked.emit)
        self.stop_button = stop
        if self.compact:
            self._col.addLayout(row)
            self._col.addLayout(self._actions(cancel, stop))
        else:
            row.addWidget(cancel)
            row.addWidget(stop)
            self._col.addLayout(row)
        self._pulse.start()

    def update_level(self, level: float, elapsed_s: float) -> None:
        if self.state is not VoiceState.LISTENING or self.level_bar is None:
            return
        self.level_bar.setValue(int(min(1.0, level * 3) * 100))  # speech peaks are often ~0.1-0.3
        seconds = int(elapsed_s)
        self.elapsed_label.setText(f"{seconds // 60}:{seconds % 60:02d}")

    def _blink(self) -> None:
        self._pulse_on = not self._pulse_on
        if self.dot is not None:
            self.dot.setStyleSheet(f"color: {PALETTE.error if self._pulse_on else tint(PALETTE.error, 0.3)};"
                                   "font-size: 14pt;")

    def set_transcribing(self, engine: str) -> None:
        self._frame(PALETTE.accent)
        self.state = VoiceState.TRANSCRIBING
        row = QHBoxLayout()
        row.addWidget(Spinner(16))
        self.status_label = label(t("voice.transcribing", self.lang, engine=engine), "muted", wrap=True)
        row.addWidget(self.status_label, 1)
        self._col.addLayout(row)

    def set_preview(self, transcript: Transcript) -> None:
        self._frame(PALETTE.accent)
        self.state = VoiceState.PREVIEW
        self.transcript = transcript
        lang = transcript.language
        head = QHBoxLayout()
        head.addWidget(icon_label("mic", PALETTE.accent, 14))
        self.status_label = label(t("voice.heard", lang, language=t(f"voice.lang.{lang}", lang)), "section",
                                  wrap=self.compact)
        head.addWidget(self.status_label, 1)
        head.addWidget(label(transcript.engine, "faint", wrap=self.compact))
        self._col.addLayout(head)
        self.preview_edit = QPlainTextEdit(transcript.text)
        self.preview_edit.setAccessibleName("Recognised speech (you can correct it)")
        self.preview_edit.setFixedHeight(56)
        self._col.addWidget(self.preview_edit)
        if transcript.english_caption:
            self.caption_label = label(t("voice.caption", "en", text=transcript.english_caption), "muted", wrap=True)
            self._col.addWidget(self.caption_label)
        for note in transcript.notes:
            row = QHBoxLayout()
            row.setSpacing(6)
            row.addWidget(icon_label("warning", PALETTE.warning, 12), alignment=Qt.AlignmentFlag.AlignTop)
            row.addWidget(label(note, "faint", wrap=True), 1)
            self._col.addLayout(row)
            self.notes.append(note)
        discard = button(t("voice.discard", lang), variant="ghost")
        discard.clicked.connect(self.discard_clicked.emit)
        retry = button(t("voice.retry", lang), variant="ghost", icon_name="refresh")
        retry.clicked.connect(self.retry_clicked.emit)
        self.send_button = button(t("voice.send", lang), icon_name="send")
        self.send_button.clicked.connect(lambda: self.send_clicked.emit(self.preview_edit.toPlainText().strip()))
        self._col.addLayout(self._actions(discard, retry, self.send_button))
        self.preview_edit.setFocus()

    def set_speaking(self, voice: str, lang: str) -> None:
        self._frame(PALETTE.violet)
        self.state = VoiceState.SPEAKING
        row = QHBoxLayout()
        row.addWidget(icon_label("speaker", PALETTE.violet, 16))
        self.status_label = label(t("voice.speaking", lang, voice=voice), "muted", wrap=self.compact)
        row.addWidget(self.status_label, 1)
        stop = button(t("voice.stop", lang), variant="ghost", icon_name="stop")
        stop.clicked.connect(self.stop_speaking_clicked.emit)
        if self.compact:
            self._col.addLayout(row)
            self._col.addLayout(self._actions(stop))
        else:
            row.addWidget(stop)
            self._col.addLayout(row)

    def set_error(self, message: str, lang: str, *, permission: bool = False) -> None:
        self._frame(PALETTE.warning)
        self.state = VoiceState.ERROR
        row = QHBoxLayout()
        row.addWidget(icon_label("mic_off", PALETTE.warning, 16), alignment=Qt.AlignmentFlag.AlignTop)
        self.status_label = label(message, wrap=True)
        row.addWidget(self.status_label, 1)
        self._col.addLayout(row)
        buttons = []
        if permission:
            open_settings = button("Open microphone settings", variant="ghost", icon_name="settings")
            open_settings.clicked.connect(self.open_settings_clicked.emit)
            buttons.append(open_settings)
        dismiss = button(t("voice.type_instead", lang), variant="ghost")
        dismiss.clicked.connect(self.discard_clicked.emit)
        retry = button(t("voice.retry", lang), icon_name="refresh")
        retry.clicked.connect(self.retry_clicked.emit)
        self.retry_button = retry
        self._col.addLayout(self._actions(*buttons, dismiss, retry))
