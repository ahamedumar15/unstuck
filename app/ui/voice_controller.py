"""Spoken replies for the assistant page, and what its mic button does.

Voice input is Voice mode only (``voice_mode.py``): the mic button and Ctrl+M run the action the chat popup
installs with ``set_mic_action``. While Voice mode is open (``live_say`` is set), Gemini Live reads every reply.
Otherwise a reply is read aloud only when "Speak replies" is on and a Windows voice exists for the language,
on a worker thread; a language without a voice is shown as text only (and said once).
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Iterable

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QPushButton

from app.ai.sanitize import neutral_names
from app.i18n import t
from app.ui.components.voice_bar import VoiceBar
from app.ui.icons import set_themed_icon
from app.ui.services import UiServices
from app.ui.workers import run_in_background
from app.voice.models import SpeakResult, VoiceState

logger = logging.getLogger(__name__)


class VoiceController(QObject):
    def __init__(self, services: UiServices, bar: VoiceBar, mic_button: QPushButton,
                 language: Callable[[], str]) -> None:
        super().__init__(bar)
        self.services = services
        self.bar = bar
        self.mic_button = mic_button
        self._language = language
        self.live_say: Callable[[str], bool] | None = None  # set while Voice mode is open: Gemini Live speaks
        self.on_mic: Callable[[], None] | None = None  # the chat popup: the mic button / Ctrl+M open Voice mode
        self.last_spoken: SpeakResult | None = None
        self._stop_speaking = threading.Event()
        self._told_no_voice: set[str] = set()
        bar.stop_speaking_clicked.connect(self.stop_speaking)
        mic_button.clicked.connect(self.toggle)
        mic_button.hide()  # nothing to open until the host installs the action

    @property
    def voice(self):  # noqa: ANN202
        return self.services.ctx.voice

    @property
    def state(self) -> VoiceState:
        return self.bar.state

    # ------------------------------------------------------------------ mic button
    def set_mic_action(self, action: Callable[[], None]) -> None:
        """Make the mic button and Ctrl+M run ``action`` (Voice mode), and show the button."""
        self.on_mic = action
        set_themed_icon(self.mic_button, "mic")
        self.mic_button.setToolTip("Voice mode (Ctrl+M)")
        self.mic_button.setAccessibleName("Voice mode")
        self.mic_button.show()

    def toggle(self) -> None:
        if self.on_mic is not None:
            self.on_mic()

    # ------------------------------------------------------------------ output
    def live_text(self, text: str, lang: str, names: Iterable[str] = ()) -> str | None:
        """What Gemini Live may be asked to say. Sharing process names allowed: ``text`` as it is. Otherwise every
        real app name in it (``names``, and any ``*.exe`` label) is replaced by "the app shown on screen" in the
        reply's language, the name itself staying on screen. None (say nothing; the reply stays on screen) if that
        cannot be done safely."""
        if self.services.ctx.settings.share_process_names_with_cloud_ai:
            return text
        safe = neutral_names(text, names, t("voice.app_phrase", lang))
        if safe is None:
            logger.info("Voice mode: a reply naming an app is shown but not spoken (process names are not shared)")
        return safe

    def speak(self, text: str, lang: str, names: Iterable[str] = ()) -> None:
        """Read a reply aloud: through Gemini Live in Voice mode, else with a Windows voice if "Speak replies"
        is on. Without a voice, the text on screen is the reply. ``names``: real app names ``text`` may contain
        (Gemini Live is a cloud AI: see ``live_text``)."""
        if self.live_say is not None:
            safe = self.live_text(text, lang, names) if text.strip() else None
            if safe:
                self.live_say(safe)
            return
        if not self.services.ctx.settings.voice_speak_replies or not text.strip():
            return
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

    def shutdown(self) -> None:
        self.stop_speaking()
