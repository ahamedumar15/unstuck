"""The Voice Mode panel at the top of the chat popup: the orb, what Unstuck is doing, and the controls.

Controls: mute, interrupt, show the keyboard (the text box), and end. The chat stays below, so fix cards
and the APPROVE button are always in view. Status text is plain interface text, like the popup's tooltips.
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QPushButton, QVBoxLayout, QWidget

from app.ui.components.common import button, label
from app.ui.components.voice_orb import OrbState, VoiceOrb
from app.ui.icons import set_themed_icon
from app.ui.styles.theme import PALETTE

STATUS = {
    OrbState.IDLE: "Ready",
    OrbState.LISTENING: "Listening…",
    OrbState.PROCESSING: "Thinking…",
    OrbState.SPEAKING: "Speaking",
    OrbState.INTERRUPTED: "Interrupted",
    OrbState.MUTED: "Muted",
    OrbState.ERROR: "Voice mode stopped",
}
HINTS = {
    OrbState.LISTENING: "Tell me what's wrong.",
    OrbState.SPEAKING: "Tap the orb to interrupt.",
    OrbState.MUTED: "Microphone is off.",
}
CONTROL_SIZE = 40


class VoiceModePanel(QFrame):
    orb_clicked = Signal()
    mute_toggled = Signal(bool)
    interrupt_clicked = Signal()
    keyboard_toggled = Signal(bool)
    end_clicked = Signal()
    consent_accepted = Signal()
    consent_declined = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("VoicePanel")
        self.apply_theme()
        self.setAccessibleName("Voice mode")
        column = QVBoxLayout(self)
        column.setContentsMargins(12, 6, 12, 10)
        column.setSpacing(2)

        self.orb = VoiceOrb()
        self.orb.setFixedHeight(130)
        self.orb.clicked.connect(self.orb_clicked.emit)
        column.addWidget(self.orb)
        self.status_label = label("", "cardTitle")
        self.status_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_label.setWordWrap(True)
        column.addWidget(self.status_label)
        self.hint_label = label("", "muted", wrap=True)
        self.hint_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        column.addWidget(self.hint_label)

        column.addSpacing(6)
        self.controls = QWidget()
        row = QHBoxLayout(self.controls)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        row.addStretch(1)
        self.mute_button = self._control("mic", "Mute microphone", checkable=True)
        self.mute_button.toggled.connect(self._muted)
        self.interrupt_button = self._control("stop", "Interrupt Unstuck")
        self.interrupt_button.clicked.connect(self.interrupt_clicked.emit)
        self.keyboard_button = self._control("keyboard", "Type instead", checkable=True)
        self.keyboard_button.toggled.connect(self.keyboard_toggled.emit)
        self.end_button = self._control("close", "End voice mode")
        self.end_button.setProperty("variant", "danger")
        self.end_button.clicked.connect(self.end_clicked.emit)
        for b in (self.mute_button, self.interrupt_button, self.keyboard_button, self.end_button):
            row.addWidget(b)
        row.addStretch(1)
        column.addWidget(self.controls)
        # Voice mode is off in Settings: the mic asks first, here in the panel (no pop-up window to steal focus).
        self.consent = QWidget()
        ask = QHBoxLayout(self.consent)
        ask.setContentsMargins(0, 0, 0, 0)
        ask.setSpacing(10)
        ask.addStretch(1)
        self.consent_yes = button("Turn on", icon_name="mic")
        self.consent_yes.clicked.connect(self.consent_accepted.emit)
        self.consent_no = button("Not now", variant="ghost")
        self.consent_no.clicked.connect(self.consent_declined.emit)
        ask.addWidget(self.consent_yes)
        ask.addWidget(self.consent_no)
        ask.addStretch(1)
        column.addWidget(self.consent)
        self.consent.hide()
        self.language_name = ""
        self.set_state(OrbState.PROCESSING, "Connecting…")

    def apply_theme(self) -> None:
        self.setStyleSheet(f"QFrame#VoicePanel {{ background: {PALETTE.surface}; border: none; "
                           f"border-bottom: 1px solid {PALETTE.border}; }}")

    @staticmethod
    def _control(icon_name: str, tip: str, *, checkable: bool = False) -> QPushButton:
        b = button("", variant="icon", icon_name=icon_name, tooltip=tip)
        b.setIconSize(QSize(20, 20))
        b.setFixedSize(CONTROL_SIZE, CONTROL_SIZE)
        b.setCheckable(checkable)
        return b

    # ------------------------------------------------------------------ state
    def set_language(self, name: str) -> None:
        """The language Voice mode listens and speaks in (chosen in the popup's menu), shown while listening."""
        self.language_name = name
        if self.orb.state is OrbState.LISTENING:
            self.set_state(OrbState.LISTENING)

    def set_state(self, state: OrbState, status: str | None = None, hint: str | None = None) -> None:
        self.orb.set_state(state)
        if status is None and state is OrbState.LISTENING and self.language_name:
            status = f"Listening in {self.language_name}…"
        self.status_label.setText(status or STATUS[state])
        text = HINTS.get(state, "") if hint is None else hint
        self.hint_label.setText(text)
        self.hint_label.setVisible(bool(text))
        self.interrupt_button.setEnabled(state is OrbState.SPEAKING)

    def show_consent(self) -> None:
        self.controls.hide()
        self.consent.show()
        self.set_state(OrbState.IDLE, "Turn on Voice mode?",
                       "It sends your voice, and your name if you set one, to Google Gemini while it is open. "
                       "Nothing is kept.")

    def hide_consent(self) -> None:
        self.consent.hide()
        self.controls.show()

    def set_level(self, level: float) -> None:
        self.orb.set_level(level)

    def set_muted(self, muted: bool) -> None:
        if self.mute_button.isChecked() != muted:
            self.mute_button.setChecked(muted)

    def _muted(self, muted: bool) -> None:
        set_themed_icon(self.mute_button, "mic_off" if muted else "mic", PALETTE.accent if muted else None)
        self.mute_button.setToolTip("Unmute microphone" if muted else "Mute microphone")
        self.mute_button.setAccessibleName("Unmute microphone" if muted else "Mute microphone")
        self.mute_toggled.emit(muted)
