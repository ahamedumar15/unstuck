"""Drives voice input/output for the assistant page.

Microphone → (Stop) → transcribe on a worker thread → sent straight away (no review step). A
doubtful transcript is not sent; the page answers "didn't catch that" instead. Replies are spoken
on a worker thread when the user spoke (or "Speak replies" is on) and a voice exists for the
language. Any other failure shows an explanation in the voice bar; typing keeps working throughout.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable

from PySide6.QtCore import QObject, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QPushButton

from app.i18n import t
from app.ui.components.voice_bar import VoiceBar
from app.ui.icons import icon
from app.ui.services import UiServices
from app.ui.styles.theme import PALETTE
from app.ui.workers import run_in_background
from app.voice.microphone import Recorder
from app.voice.models import SpeakResult, SupportLevel, Transcript, VoiceError, VoiceState
from app.voice.service import error_message

logger = logging.getLogger(__name__)

MIC_SETTINGS_URL = "ms-settings:privacy-microphone"


class VoiceController(QObject):
    def __init__(self, services: UiServices, bar: VoiceBar, mic_button: QPushButton,
                 language: Callable[[], str], on_send: Callable[[str, Transcript], None],
                 on_unclear: Callable[[], None]) -> None:
        super().__init__(bar)
        self.services = services
        self.bar = bar
        self.mic_button = mic_button
        self._language = language
        self._on_send = on_send
        self._on_unclear = on_unclear
        self.recorder: Recorder | None = None
        self._stop_speaking = threading.Event()
        self._told_no_voice: set[str] = set()
        self.last_error: VoiceError | None = None
        self.last_spoken: SpeakResult | None = None
        self.live_say: Callable[[str], bool] | None = None  # set while Voice mode is open: Gemini Live speaks
        self.on_mic: Callable[[], None] | None = None  # the chat popup: the mic button / Ctrl+M open Voice mode
        self._meter = QTimer(self)
        self._meter.setInterval(100)
        self._meter.timeout.connect(self._tick)
        bar.stop_clicked.connect(self.stop_listening)
        bar.cancel_clicked.connect(self.cancel)
        bar.retry_clicked.connect(self.start_listening)
        bar.discard_clicked.connect(self.cancel)
        bar.stop_speaking_clicked.connect(self.stop_speaking)
        bar.open_settings_clicked.connect(lambda: QDesktopServices.openUrl(QUrl(MIC_SETTINGS_URL)))
        mic_button.clicked.connect(self.toggle)
        self._style_mic()

    @property
    def voice(self):  # noqa: ANN202
        return self.services.ctx.voice

    @property
    def state(self) -> VoiceState:
        return self.bar.state

    # ------------------------------------------------------------------ input
    def set_mic_action(self, action: Callable[[], None]) -> None:
        """Make the mic button and Ctrl+M run ``action`` (Voice mode) instead of push-to-talk."""
        self.on_mic = action
        self._style_mic()

    def toggle(self) -> None:
        if self.on_mic is not None:
            self.on_mic()
        elif self.state is VoiceState.LISTENING:
            self.stop_listening()
        elif self.state is not VoiceState.TRANSCRIBING:
            self.start_listening()

    def start_listening(self) -> None:
        if self.live_say is not None:
            return  # Voice mode owns the microphone
        self.stop_speaking()
        lang = self._language()
        support = self.voice.support(lang)
        if support.input is SupportLevel.UNAVAILABLE:
            # Say so before recording anything, rather than after the user has spoken.
            self._error(VoiceError("stt_unavailable", support.input_note, detail=support.input_note))
            return
        self.recorder = self.voice.new_recorder()
        try:
            self.recorder.start()
        except VoiceError as exc:
            self.recorder = None
            self._error(exc)
            return
        except Exception as exc:  # unexpected driver problems: explain, never crash
            logger.exception("Microphone failed to start")
            self.recorder = None
            self._error(VoiceError("mic_failed", "microphone error", detail=type(exc).__name__))
            return
        self.bar.set_listening(lang)
        self._meter.start()
        self._style_mic()

    def _tick(self) -> None:
        if self.recorder is None:
            self._meter.stop()
            return
        if not self.recorder.recording:  # reached the maximum length
            self.stop_listening()
            return
        self.bar.update_level(self.recorder.level, self.recorder.elapsed_s)

    def stop_listening(self) -> None:
        self._meter.stop()
        recorder, self.recorder = self.recorder, None
        if recorder is None:
            return
        lang = self._language()
        try:
            clip = recorder.stop()
        except VoiceError as exc:
            self._error(exc)
            return
        voice = self.voice
        self.bar.set_transcribing(voice.input_engine_name(lang))
        self._style_mic()
        run_in_background(lambda: voice.transcribe(clip, lang), self._transcribed, self._transcribe_failed,
                          receiver=self.bar)

    def cancel(self) -> None:
        self._meter.stop()
        if self.recorder is not None:
            self.recorder.cancel()  # the audio is dropped
            self.recorder = None
        self.bar.set_idle()
        self._style_mic()

    def _transcribed(self, transcript: Transcript) -> None:
        self.last_error = None
        self.bar.set_idle()
        self._style_mic()
        self._on_send(transcript.text, transcript)

    def _transcribe_failed(self, exc: Exception) -> None:
        if isinstance(exc, VoiceError) and exc.code == "unclear":
            # Not an error to fix in settings: the assistant just asks again, in the conversation.
            self.last_error = exc
            self.bar.set_idle()
            self._style_mic()
            self._on_unclear()
            return
        self._error(exc if isinstance(exc, VoiceError) else
                    VoiceError("stt_failed", "speech recognition failed", detail=type(exc).__name__))

    def _error(self, exc: VoiceError) -> None:
        self.last_error = exc
        lang = self._language()
        self.bar.set_error(error_message(exc, lang), lang, permission=exc.code == "mic_permission")
        self._style_mic()

    # ------------------------------------------------------------------ output
    def speak(self, text: str, lang: str, *, force: bool = False) -> None:
        """Read a reply aloud if enabled, or always (``force``) when the user spoke: voice in, voice out.
        Without a voice, the text on screen is the reply."""
        if self.live_say is not None:  # Voice mode: every reply is spoken, by Gemini Live
            if text.strip():
                self.live_say(text)
            return
        if not (force or self.services.ctx.settings.voice_speak_replies) or not text.strip():
            return
        if self.state in (VoiceState.LISTENING, VoiceState.TRANSCRIBING):
            return  # never talk over the user
        support = self.voice.support(lang)
        if support.output_voice is None or support.output.value == "unavailable":
            self.last_spoken = SpeakResult(spoken=False, voice=support.output_voice, reason=support.output_note)
            if lang not in self._told_no_voice:  # say it once per language, then just show text
                self._told_no_voice.add(lang)
                self.services.notify(support.output_note)
            return
        self._stop_speaking = threading.Event()
        stop, voice = self._stop_speaking, self.voice
        self.bar.set_speaking(support.output_voice, lang)
        run_in_background(lambda: voice.speak(text, lang, stop), self._spoken,
                          lambda exc: self._spoken(SpeakResult(spoken=False, reason=type(exc).__name__)),
                          receiver=self.bar)

    def _spoken(self, result: SpeakResult) -> None:
        self.last_spoken = result
        if self.state is VoiceState.SPEAKING:
            self.bar.set_idle()

    def stop_speaking(self) -> None:
        self._stop_speaking.set()
        if self.state is VoiceState.SPEAKING:
            self.bar.set_idle()

    # ------------------------------------------------------------------ mic button
    def _style_mic(self) -> None:
        state = self.state
        recording = state is VoiceState.LISTENING
        self.mic_button.setIcon(icon("stop" if recording else ("mic_off" if state is VoiceState.ERROR else "mic"),
                                     "#ffffff" if recording else None))
        self.mic_button.setStyleSheet(f"background: {PALETTE.error}; border-radius: 8px;" if recording else "")
        lang = self._language()
        if self.on_mic is not None:
            self.mic_button.setToolTip("Voice mode (Ctrl+M)")
            self.mic_button.setAccessibleName("Voice mode")
            return
        self.mic_button.setToolTip(t("voice.stop", lang) if recording else "Speak instead of typing (Ctrl+M)")
        self.mic_button.setAccessibleName("Stop recording" if recording else "Voice input")

    def shutdown(self) -> None:
        self.cancel()
        self.stop_speaking()
