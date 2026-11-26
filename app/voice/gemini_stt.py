"""Sinhala and Tamil speech recognition with Gemini (feature flag ``gemini_stt_enabled``, off by default).

Local Whisper can't transcribe Sinhala: on OpenSLR SLR30 clips, Whisper base gave ~107% character
error rate with no Sinhala script, while Gemini (free tier, gemini-3.5-flash-lite) gave ~7%
(measured 2026-11-26, see docs/VOICE.md). English stays on this laptop.

Privacy: when the flag is on, a Sinhala/Tamil recording is sent to Google as an in-memory WAV, for
transcription only. Unstuck keeps no copy. Never used in offline mode or without a key. Any
failure becomes a ``VoiceError`` and the voice service falls back to Whisper.
"""

from __future__ import annotations

import struct
from collections.abc import Callable
from typing import Any

from app.config import Settings
from app.voice.models import AudioClip, SupportLevel, Transcript, VoiceError
from app.voice.stt import review_notes

LANGUAGES = {"si": "Sinhala", "ta": "Tamil"}
PROMPT = ("Transcribe this speech exactly as spoken, in {language} script. Keep English words (such as "
          "app names or technical terms) as spoken. Return only the transcript, with no quotes or notes.")


def wav_bytes(clip: AudioClip) -> bytes:
    """The clip as WAV bytes in memory: a 44-byte PCM header (16-bit mono) plus the samples."""
    rate, data = clip.sample_rate, clip.pcm
    header = struct.pack("<4sI4s4sIHHIIHH4sI", b"RIFF", 36 + len(data), b"WAVE", b"fmt ", 16, 1, 1,
                         rate, rate * 2, 2, 16, b"data", len(data))
    return header + data


class GeminiRecognizer:
    name = "Gemini (cloud)"
    is_local = False

    def __init__(self, settings: Callable[[], Settings], provider_factory: Callable[[Settings], Any] | None = None) -> None:
        self._settings = settings
        self._provider_factory = provider_factory

    def enabled(self, lang: str) -> bool:
        s = self._settings()
        return s.gemini_stt_enabled and s.gemini_available and lang in LANGUAGES  # flag on, key set, not offline

    def support(self, lang: str) -> tuple[SupportLevel, str]:
        return (SupportLevel.SUPPORTED, "") if self.enabled(lang) else (SupportLevel.UNAVAILABLE, "turned off")

    def transcribe(self, clip: AudioClip, lang: str) -> Transcript:
        from app.ai.base import AIProviderError
        from app.ai.gemini import GeminiProvider

        try:
            provider = (self._provider_factory or GeminiProvider)(self._settings())
            text = provider.transcribe_audio(wav_bytes(clip), PROMPT.format(language=LANGUAGES[lang])).strip()
        except AIProviderError as exc:
            raise VoiceError("stt_failed", "Gemini could not transcribe the speech", detail=str(exc)) from exc
        model = getattr(provider, "last_model", None) or "Gemini"
        return Transcript(text=text, language=lang, engine=f"Gemini ({model}, cloud)", is_local=False,
                          duration_s=clip.duration_s, notes=review_notes(text, lang, None))
