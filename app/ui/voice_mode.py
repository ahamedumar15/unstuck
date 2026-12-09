"""Voice mode: a hands-free, ChatGPT-style conversation inside the chat popup, in the chat's language (English, Sinhala or Tamil).

Flow: connect to a Gemini Live session, stream the microphone while *listening*, turn what Live heard
into an ordinary chat message (so the rules diagnose it and the fix card appears below, exactly as when
typing), then *speak* each reply through Live, and listen again once Unstuck has finished.

Safety and privacy:
- Voice never approves a fix: the dry-run card and APPROVE button are the only way, as always.
- The microphone is only read while Voice mode is open and only streamed while listening (never while
  Unstuck is thinking or speaking, which also stops it hearing itself). Ending Voice mode, hiding the
  popup or quitting closes the microphone, the speaker and the session.
- The session is opt-in (Settings) and never used offline or without a key. Audio is kept in memory only;
  the audit log records that voice mode ran, never the words.

The state shown (orb + status) is derived from what is actually happening, every 100 ms: speaking if
there is speech queued or playing, else thinking while the assistant is busy, else listening (or muted).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal

from app.core.errors import ConfigError
from app.core.greeting import clean_name
from app.core.models import AuditActor
from app.i18n import t
from app.ui.components.voice_mode_panel import VoiceModePanel
from app.ui.components.voice_orb import OrbState
from app.ui.services import UiServices
from app.ui.workers import run_in_background
from app.voice.live_session import LiveVoiceSession
from app.voice.microphone import WinmmRecorder
from app.voice.models import Transcript, VoiceError
from app.voice.playback import PcmPlayer
from app.voice.service import error_message

logger = logging.getLogger(__name__)

TICK_MS = 100
IDLE_TICKS = 2  # quiet ticks in a row before a turn counts as finished (bridges the gap between replies)
INTERRUPTED_S = 0.6  # how long "Interrupted" shows
SPEAKING_WATCHDOG_S = 60.0  # one spoken answer never takes this long: the session has stalled
MAX_SESSION_S = 4 * 3600


LANGUAGE_NAMES = {"en": "English", "si": "Sinhala", "ta": "Tamil"}


def _default_recorder(on_chunk: Callable[[bytes], None]) -> WinmmRecorder:
    return WinmmRecorder(max_seconds=MAX_SESSION_S, on_chunk=on_chunk)


class VoiceModeController(QObject):
    started = Signal()
    ended = Signal()
    _heard = Signal(str)  # from the session thread
    _closed = Signal(object)

    def __init__(self, services: UiServices, assistant, panel: VoiceModePanel, *,  # noqa: ANN001
                 session_factory: Callable[..., Any] = LiveVoiceSession,
                 recorder_factory: Callable[[Callable[[bytes], None]], Any] = _default_recorder,
                 player_factory: Callable[[], Any] = PcmPlayer) -> None:
        super().__init__(panel)
        self.services = services
        self.assistant = assistant
        self.panel = panel
        self._session_factory, self._recorder_factory, self._player_factory = (
            session_factory, recorder_factory, player_factory)
        self.active = False
        self.state = OrbState.IDLE
        self.session: Any = None
        self.recorder: Any = None
        self.player: Any = None
        self.error: VoiceError | None = None
        self._muted = False
        self._turn_active = False  # the user spoke and the assistant has not finished answering yet
        self._idle_ticks = 0
        self._interrupted_until = 0.0
        self._speaking_since = 0.0
        self._started_at = 0.0
        self._language = "en"  # the language this session was opened with (the chat's language at the time)
        self._ready = False  # connected: replies can be spoken
        self._greet = False  # say hello once, when this Voice mode first connects (not on a reconnect)
        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self._tick)
        self._heard.connect(self._user_spoke)
        self._closed.connect(self._session_closed)
        panel.orb_clicked.connect(self.orb_clicked)
        panel.mute_toggled.connect(self.set_muted)
        panel.interrupt_clicked.connect(self.interrupt)
        panel.keyboard_toggled.connect(self._keyboard)
        panel.end_clicked.connect(self.end)
        panel.consent_accepted.connect(self._consent_accepted)
        panel.consent_declined.connect(self._cancel_consent)
        panel.hide()

    # ------------------------------------------------------------------ availability
    def unavailable_reason(self) -> str | None:
        settings = self.services.ctx.settings
        if not settings.gemini_available:
            return "Voice mode needs a Gemini API key and offline mode turned off."
        if not settings.gemini_voice_mode_enabled:
            return ("Turn on Voice mode in Settings → Voice. It sends your voice, and your name if you set one, to "
                    "Google Gemini while it is open.")
        return None

    # ------------------------------------------------------------------ start / end
    def start(self) -> None:
        if self.active:
            return
        settings = self.services.ctx.settings
        if settings.gemini_available and not settings.gemini_voice_mode_enabled:
            self._ask_consent()  # one click turns it on; the choice stays the user's
            return
        if (reason := self.unavailable_reason()) is not None:
            self.services.notify(reason)
            return
        self.active = True
        self.error = None
        self._muted = False
        self._turn_active = False
        self._started_at = time.monotonic()
        self._greet = not self.services.alert_active()  # during a red alert the problem comes first, not a hello
        self.panel.set_muted(False)
        self.panel.keyboard_button.setChecked(False)
        self.assistant.voice.live_say = self.say  # replies are now spoken by Gemini Live
        self.assistant.mic_button.setVisible(False)
        self.assistant.composer_frame.setVisible(False)
        self.panel.setVisible(True)
        self.panel.orb.setFocus()
        self._audit("Voice mode started (Gemini Live)", {"engine": "gemini-live", "local": False})
        self._timer.start()
        self.started.emit()
        self._open_session()

    def _ask_consent(self) -> None:
        self.panel.show_consent()
        self.panel.setVisible(True)

    def _cancel_consent(self) -> None:
        if not self.active:  # the panel is only the question
            self.panel.hide_consent()
            self.panel.setVisible(False)

    def _consent_accepted(self) -> None:
        self.panel.hide_consent()
        self.panel.setVisible(False)
        try:
            self.services.ctx.update_preferences({"gemini_voice_mode_enabled": True, "voice_name_consent": True})
        except ConfigError as exc:
            self.services.notify(f"Could not turn on Voice mode: {exc}")
            return
        self.start()

    def end(self) -> None:
        self._cancel_consent()  # also closes the question if it is open (the popup was hidden, say)
        if not self.active:
            return
        self.active = False
        self._timer.stop()
        self._release()
        self.assistant.voice.live_say = None
        self.assistant.mic_button.setVisible(True)
        self.assistant.composer_frame.setVisible(True)
        self.panel.setVisible(False)
        self.state = OrbState.IDLE
        self._audit("Voice mode ended", {"seconds": round(time.monotonic() - self._started_at)})
        self.ended.emit()

    def _release(self) -> None:
        """Close the microphone, the speaker and the session."""
        recorder, player, session = self.recorder, self.player, self.session
        self.recorder = self.player = self.session = None
        self._ready = False
        if recorder is not None:
            recorder.cancel()
        if player is not None:
            player.stop()
            player.close()
        if session is not None:
            session.close()

    # ------------------------------------------------------------------ connecting
    def _open_session(self) -> None:
        self._release()
        self.error = None
        self._language = self.assistant.language.value  # Voice mode speaks and listens in the chat's language
        self.panel.set_language(LANGUAGE_NAMES[self._language])
        self._set(OrbState.PROCESSING, "Connecting…")
        self.player = self._player_factory()
        self.player.warm()
        session = self.session = self._session_factory(
            lambda: self.services.ctx.settings, on_user_text=self._heard.emit, on_audio=self.player.play,
            on_closed=self._closed.emit, language=self._language)
        run_in_background(session.start, lambda _: self._connected(session), lambda exc: self._start_failed(exc, session),
                          receiver=self.panel)

    def _connected(self, session: Any) -> None:
        if not self.active or session is not self.session:
            session.close()
            return
        self._ready = True
        if not self._muted:
            self._open_microphone()
        if self.error is None:
            self._set(OrbState.MUTED if self._muted else OrbState.LISTENING)
            if self._greet:
                self._greet = False
                if not self.services.alert_active():  # an alert may have fired while it was connecting
                    # the same app-name filter as every reply: the name is typed by the user, "setup.exe" included
                    self.assistant.voice.speak(self._greeting(), self._language)

    def _greeting(self) -> str:
        """"Hi <name>! How can I help you today?" in the session's language ("Hi! ..." without a name).

        The name is used only if Voice mode was turned on under the consent text that mentions it: someone who
        agreed earlier, to their voice only, is greeted without it.
        """
        settings = self.services.ctx.settings
        name = clean_name(settings.user_name) if settings.voice_name_consent else ""
        return t("voice.greet.name", self._language, name=name) if name else t("voice.greet", self._language)

    def _start_failed(self, exc: Exception, session: Any) -> None:
        if self.active and session is self.session:
            self._fail(exc if isinstance(exc, VoiceError) else VoiceError("live_unavailable", type(exc).__name__))

    def _open_microphone(self) -> None:
        if self.recorder is not None:  # never two microphones: the old one would keep recording, unseen
            self.recorder.cancel()
            self.recorder = None
        try:
            self.recorder = self._recorder_factory(self._mic_chunk)
            self.recorder.start()
        except VoiceError as exc:
            self.recorder = None
            self._fail(exc)
        except Exception as exc:  # unexpected driver problems: explain, never crash
            logger.exception("Microphone failed to start")
            self.recorder = None
            self._fail(VoiceError("mic_failed", "microphone error", detail=type(exc).__name__))

    def _mic_chunk(self, data: bytes) -> None:
        """Runs on the microphone thread. Audio is only streamed while listening."""
        session = self.session
        if session is not None and self.state is OrbState.LISTENING:
            session.send_audio(data)

    # ------------------------------------------------------------------ the conversation
    def _user_spoke(self, text: str) -> None:
        text = text.strip()
        if not self.active or not text or self.session is None:
            return
        if self.state is not OrbState.LISTENING or self.assistant.busy:
            self.assistant.voice_busy()  # a late or overlapping utterance is answered, never dropped silently
            return
        self._turn_active, self._idle_ticks = True, 0
        self._set(OrbState.PROCESSING)
        transcript = Transcript(text=text, language=self._language,
                                engine=f"Gemini Live ({self.session.model}, cloud)", is_local=False)
        self.assistant.send(text, transcript=transcript)  # "Voice message" in the chat; diagnosed as usual

    def say(self, text: str) -> bool:
        """Speak a reply through Live (called by the assistant's voice controller). False if it can't."""
        if not self.active or self.error is not None or self.session is None or not self._ready:
            return False  # not connected (yet): the reply stays on screen only
        self.session.say(text)
        return True

    def interrupt(self) -> None:
        if not self.active or self.session is None or not self._speaking():
            return
        self.player.stop()
        self.session.cancel_speech()
        self._interrupted_until = time.monotonic() + INTERRUPTED_S
        self._set(OrbState.INTERRUPTED)

    def orb_clicked(self) -> None:
        if self.error is not None:
            self._open_session()  # tap to reconnect
        elif self._speaking():
            self.interrupt()

    def set_muted(self, muted: bool) -> None:
        if muted == self._muted or not self.active:
            return
        self._muted = muted
        if muted:
            if self.recorder is not None:
                self.recorder.cancel()  # really off, not just ignored
                self.recorder = None
            self._set(OrbState.MUTED)
        elif self._ready and self.error is None:  # while still connecting, _connected() opens it
            self._open_microphone()
            self._set(OrbState.LISTENING)

    def _keyboard(self, shown: bool) -> None:
        self.assistant.composer_frame.setVisible(shown)
        if shown:
            self.assistant.focus_input()

    # ------------------------------------------------------------------ state
    def _speaking(self) -> bool:
        return bool(self.session is not None and (self.session.speaking or (self.player and self.player.busy)))

    def _tick(self) -> None:
        if not self.active or self.error is not None or self.session is None:
            return
        if (reason := self.unavailable_reason()) is not None:  # switched off, or offline mode turned on
            self.end()
            self.services.notify(reason)
            return
        if self.player is not None and self.player.error is not None:
            self._fail(self.player.error)
            return
        if self.assistant.language.value != self._language:  # the language was changed in the menu: reconnect
            self._open_session()
            return
        now = time.monotonic()
        speaking = self._speaking()
        if speaking:
            self._speaking_since = self._speaking_since or now
            if now - self._speaking_since > SPEAKING_WATCHDOG_S:
                self._fail(VoiceError("live_disconnected", "Unstuck stopped responding"))
                return
        else:
            self._speaking_since = 0.0
        if self.state is OrbState.INTERRUPTED and now < self._interrupted_until:
            return
        if speaking:
            new, self._idle_ticks = OrbState.SPEAKING, 0
        elif self.assistant.busy:
            new, self._idle_ticks = OrbState.PROCESSING, 0
        elif self._turn_active:
            self._idle_ticks += 1
            if self._idle_ticks >= IDLE_TICKS:
                self._turn_active = False
            new = OrbState.PROCESSING if self._turn_active else (OrbState.MUTED if self._muted else OrbState.LISTENING)
        else:
            new = OrbState.MUTED if self._muted else OrbState.LISTENING
        self._set(new)
        level = (self.recorder.level if self.recorder is not None else 0.0) if new is OrbState.LISTENING else (
            self.player.level if new is OrbState.SPEAKING and self.player is not None else 0.0)
        self.panel.set_level(level)

    def _set(self, state: OrbState, status: str | None = None, hint: str | None = None) -> None:
        if state is self.state and status is None and hint is None:
            return
        self.state = state
        self.panel.set_state(state, status, hint)

    # ------------------------------------------------------------------ failures
    def _session_closed(self, exc: object) -> None:
        if self.active and self.error is None:
            self._fail(exc if isinstance(exc, VoiceError) else VoiceError("live_disconnected", "the voice connection ended"))

    def _fail(self, exc: VoiceError) -> None:
        """Stop everything, show why, and let a tap on the orb try again."""
        self.error = exc
        self._greet = False  # a retry after a failed first connection does not say hello
        self._release()
        self._turn_active = False
        message = exc.message if exc.code.startswith(("live_", "speaker")) else error_message(exc, "en")
        self._set(OrbState.ERROR, "Voice mode stopped", f"{message}. Tap the orb to try again.")
        self.panel.set_level(0.0)

    def _audit(self, message: str, details: dict) -> None:
        try:
            self.services.ctx.audit.append("voice.mode", message, actor=AuditActor.SYSTEM, details=details)
        except Exception:
            logger.debug("Could not audit voice mode", exc_info=True)
