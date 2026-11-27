"""Voice service: what works for each language, recording → transcript, and spoken replies.

Rules:
- Voice is an extra way in and out. Typing, diagnosis and fixes never depend on it; every
  failure becomes a ``VoiceError`` with a message, and the text interface carries on.
- Recordings stay in memory and are discarded right after transcription; nothing is saved.
- Engine order: Gemini Live (only if its feature flag is on and its check passed), then Gemini
  for Sinhala/Tamil (only if ``gemini_stt_enabled``), then Whisper on this laptop. If a cloud
  engine fails, the same clip is transcribed locally.
- Speech output is only claimed when a voice for the language actually spoke.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable

from app.config import Settings
from app.core.models import AuditActor
from app.i18n import t
from app.voice.gemini_live import GeminiLiveRecognizer
from app.voice.gemini_stt import GeminiRecognizer
from app.voice.microphone import Recorder, WinmmRecorder
from app.voice.models import AudioClip, LanguageSupport, SpeakResult, SupportLevel, Transcript, VoiceError
from app.voice.stt import WhisperRecognizer, is_unclear
from app.voice.tts import SapiSynthesizer, SpeechSynthesizer

logger = logging.getLogger(__name__)

MIN_CLIP_S = 0.4
SILENCE_PEAK = 0.02  # below ~-34 dBFS throughout: nobody spoke (or the wrong mic is selected)
LANGUAGES = ("en", "si", "ta")


class VoiceService:
    def __init__(
        self,
        settings: Callable[[], Settings],
        *,
        recorder_factory: Callable[[], Recorder] = WinmmRecorder,
        whisper: WhisperRecognizer | None = None,
        live: GeminiLiveRecognizer | None = None,
        gemini: GeminiRecognizer | None = None,
        tts: SpeechSynthesizer | None = None,
        audit=None,  # noqa: ANN001
    ) -> None:
        self._settings = settings
        self._recorder_factory = recorder_factory
        self._whisper_override = whisper
        self._whisper: WhisperRecognizer | None = whisper
        self.live = live or GeminiLiveRecognizer(settings)
        self.gemini = gemini or GeminiRecognizer(settings)
        self.tts = tts or SapiSynthesizer()
        self._audit = audit

    # ------------------------------------------------------------------ engines
    @property
    def whisper(self) -> WhisperRecognizer:
        s = self._settings()
        if self._whisper_override is not None:
            return self._whisper_override
        if self._whisper is None or self._whisper.model_size != s.voice_stt_model:
            self._whisper = WhisperRecognizer(s.voice_stt_model, s.data_dir / "models" / "whisper",
                                              allow_download=lambda: not self._settings().offline_mode)
        return self._whisper

    def support(self, lang: str) -> LanguageSupport:
        """What actually works for ``lang`` right now (input and output), with reasons."""
        engine, level, note = None, SupportLevel.UNAVAILABLE, ""
        live_level, live_note = self.live.support(lang)
        whisper_level, whisper_note = self.whisper.support(lang)
        if live_level is not SupportLevel.UNAVAILABLE:
            engine, level = self.live.name, live_level
        elif self.gemini.enabled(lang):
            engine, level = self.gemini.name, SupportLevel.SUPPORTED
        elif whisper_level is not SupportLevel.UNAVAILABLE:
            engine, level = self.whisper.name, whisper_level
        else:
            note = whisper_note
        if level is SupportLevel.EXPERIMENTAL:
            note = t("voice.note.experimental", "en", language=t(f"voice.lang.{lang}", "en"))
        out_level, voice, reason = self.tts.support(lang)
        out_note = ""
        if out_level is SupportLevel.UNAVAILABLE:
            out_note = (t("voice.no_voice", "en", language=t(f"voice.lang.{lang}", "en")) if reason == "no_voice"
                        else t("voice.tts_unavailable", "en", detail=reason))
        return LanguageSupport(language=lang, input=level, input_engine=engine, input_note=note,
                               output=out_level, output_voice=voice, output_note=out_note)

    def input_engine_name(self, lang: str = "en") -> str:
        if self.live.support(lang)[0] is not SupportLevel.UNAVAILABLE:
            return self.live.name
        if self.gemini.enabled(lang):
            return self.gemini.name
        return self.whisper.name

    # ------------------------------------------------------------------ input
    def new_recorder(self) -> Recorder:
        return self._recorder_factory()

    def transcribe(self, clip: AudioClip, lang: str) -> Transcript:
        """Blocking (run on a worker thread). The clip is discarded afterwards, whatever happens."""
        try:
            if clip.duration_s < MIN_CLIP_S:
                raise VoiceError("too_short", "the recording was too short")
            if not any(clip.samples):
                # All-zero audio: Windows delivers this when the microphone is blocked for apps.
                raise VoiceError("mic_permission", "the microphone delivered no audio at all")
            if clip.peak < SILENCE_PEAK:
                raise VoiceError("silence", "no speech was heard")
            transcript = self._transcribe(clip, lang)
            if not transcript.text.strip():
                raise VoiceError("empty", "no words were recognised")
            # Only local Whisper garbles si/ta into the wrong script; Gemini may rightly answer in
            # Singlish ("mage computer eka slow"), which the diagnosis understands.
            if transcript.is_local and is_unclear(transcript.text, lang, transcript.confidence):
                raise VoiceError("unclear", "the speech was not recognised clearly")
        finally:
            duration = clip.duration_s
            clip.discard()  # recordings are never kept
        self._log("voice.transcribed", f"Speech transcribed ({transcript.engine})",
                  {"engine": transcript.engine, "local": transcript.is_local, "language": lang,
                   "seconds": round(duration, 1), "chars": len(transcript.text),
                   "caption": transcript.english_caption is not None})  # never the words or the audio
        return transcript

    def _transcribe(self, clip: AudioClip, lang: str) -> Transcript:
        fallback_note: str | None = None
        if self.live.enabled():
            try:
                return self.live.transcribe(clip, lang)
            except VoiceError as exc:
                logger.info("Gemini Live not used: %s", exc.message)
                fallback_note = t("voice.note.live_fallback", lang, reason=exc.message)
        if self.gemini.enabled(lang):
            try:
                return self.gemini.transcribe(clip, lang)
            except VoiceError as exc:  # quota, network, ...: transcribe the same clip locally instead
                logger.info("Gemini transcription not used: %s", exc.detail or exc.message)
        level, reason = self.whisper.support(lang)
        if level is SupportLevel.UNAVAILABLE:
            raise VoiceError("stt_unavailable", reason, detail=reason)
        transcript = self.whisper.transcribe(clip, lang)
        if fallback_note:
            transcript = transcript.model_copy(update={"notes": [fallback_note, *transcript.notes]})
        return transcript

    # ------------------------------------------------------------------ output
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
    """The user-facing, localized explanation of a voice problem."""
    key = f"voice.err.{exc.code}"
    try:
        return t(key, lang, detail=exc.detail or exc.message)
    except KeyError:
        return t("voice.err.stt_failed", lang, detail=exc.message)
