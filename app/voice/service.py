"""Voice output: replies read aloud through installed Windows voices ("Speak replies").

Voice input is Voice mode only (``app/ui/voice_mode.py`` over ``app/voice/live_session.py``).

Rules:
- Voice is an extra way out. Typing, diagnosis and fixes never depend on it; every failure becomes a
  ``VoiceError`` or a ``SpeakResult`` with a reason, and the text on screen carries on.
- Speech output is only claimed when a voice for the language actually spoke.
"""

from __future__ import annotations

import logging
import threading

from app.core.models import AuditActor
from app.i18n import t
from app.voice.models import LanguageSupport, SpeakResult, VoiceError
from app.voice.tts import SapiSynthesizer, SpeechSynthesizer

logger = logging.getLogger(__name__)


class VoiceService:
    def __init__(self, *, tts: SpeechSynthesizer | None = None, audit=None) -> None:  # noqa: ANN001
        self.tts = tts or SapiSynthesizer()
        self._audit = audit

    def support(self, lang: str) -> LanguageSupport:
        """Whether a Windows voice can read replies in ``lang`` right now, with the reason if not."""
        out_level, voice, reason = self.tts.support(lang)
        note = ""
        if reason == "no_voice":
            note = t("voice.no_voice", "en", language=t(f"voice.lang.{lang}", "en"))
        elif reason:
            note = t("voice.tts_unavailable", "en", detail=reason)
        return LanguageSupport(language=lang, output=out_level, output_voice=voice, output_note=note)

    def speak(self, text: str, lang: str, stop: threading.Event | None = None) -> SpeakResult:
        """Blocking (worker thread). Returns spoken=False with a reason when no voice could speak."""
        if not text.strip():
            return SpeakResult(spoken=False, reason="nothing to say")
        try:
            result = self.tts.speak(text, lang, stop or threading.Event())
        except Exception as exc:  # never let speech output break the conversation
            logger.warning("Speech output failed", exc_info=True)
            result = SpeakResult(spoken=False, reason=type(exc).__name__)
        self._log("voice.spoken" if result.spoken else "voice.not_spoken",
                  f"Reply {'spoken' if result.spoken else 'shown as text only'}",
                  {"language": lang, "voice": result.voice, "reason": result.reason, "chars": len(text)})
        return result

    def _log(self, event: str, message: str, details: dict) -> None:
        if self._audit is not None:
            try:
                self._audit.append(event, message, actor=AuditActor.SYSTEM, details=details)
            except Exception:
                logger.debug("Could not audit voice event", exc_info=True)


def error_message(exc: VoiceError, lang: str) -> str:
    """The user-facing, localized explanation of a voice problem (the plain message if there is no text for it)."""
    try:
        return t(f"voice.err.{exc.code}", lang, detail=exc.detail or exc.message)
    except KeyError:
        return exc.message
