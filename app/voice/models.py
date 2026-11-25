"""Typed objects of the voice layer.

Audio exists only in memory (``AudioClip``) for as long as it takes to transcribe it. Nothing
in the voice layer writes audio to disk, and transcripts are handled like typed messages.
"""

from __future__ import annotations

import array
import math
from dataclasses import dataclass, field
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

SAMPLE_RATE = 16_000  # what speech recognisers expect: 16 kHz, mono, 16-bit


class VoiceState(StrEnum):
    IDLE = "idle"
    LISTENING = "listening"
    TRANSCRIBING = "transcribing"
    PREVIEW = "preview"  # transcript shown, waiting for Send / Retry / Discard
    SPEAKING = "speaking"
    ERROR = "error"


class SupportLevel(StrEnum):
    SUPPORTED = "supported"
    EXPERIMENTAL = "experimental"  # works, but accuracy is known to be limited: check the text
    UNAVAILABLE = "unavailable"


@dataclass(slots=True)
class AudioClip:
    """Recorded speech, in memory only. 16-bit little-endian mono PCM."""

    pcm: bytes
    sample_rate: int = SAMPLE_RATE
    _samples: array.array | None = field(default=None, repr=False)

    @property
    def samples(self) -> array.array:
        if self._samples is None:
            data = array.array("h")
            data.frombytes(self.pcm[: len(self.pcm) - len(self.pcm) % 2])
            self._samples = data
        return self._samples

    @property
    def duration_s(self) -> float:
        return len(self.pcm) / 2 / self.sample_rate

    @property
    def peak(self) -> float:
        """0..1"""
        s = self.samples
        return (max(abs(min(s)), abs(max(s))) / 32768.0) if len(s) else 0.0

    @property
    def rms(self) -> float:
        """0..1"""
        s = self.samples
        return math.sqrt(sum(v * v for v in s) / len(s)) / 32768.0 if len(s) else 0.0

    def discard(self) -> None:
        """Drop the audio as soon as it has been transcribed."""
        self.pcm = b""
        self._samples = None


class Transcript(BaseModel):
    model_config = ConfigDict(frozen=True)

    text: str  # what was recognised, in the original language (kept as-is in the conversation)
    language: str  # en | si | ta
    english_caption: str | None = None  # for Sinhala/Tamil speech
    engine: str  # e.g. "whisper-base (local)", "gemini-live"
    is_local: bool = True
    duration_s: float = 0.0
    confidence: float | None = None  # 0..1, engine-reported
    notes: list[str] = Field(default_factory=list)  # honest caveats shown under the preview


class LanguageSupport(BaseModel):
    """What actually works for one language on this laptop, right now."""

    model_config = ConfigDict(frozen=True)

    language: str
    input: SupportLevel
    input_engine: str | None = None
    input_note: str = ""
    output: SupportLevel = SupportLevel.UNAVAILABLE
    output_voice: str | None = None
    output_note: str = ""


class SpeakResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    spoken: bool
    voice: str | None = None
    reason: str = ""  # why nothing was spoken (shown; text is always on screen anyway)


class VoiceError(Exception):
    """A voice problem with a user-facing explanation. Never stops typing, diagnosis or fixes."""

    def __init__(self, code: str, message: str, *, detail: str = "") -> None:
        super().__init__(message)
        self.code = code  # mic_permission | no_microphone | mic_busy | mic_failed | too_short | silence |
        #                   stt_unavailable | stt_failed | live_unavailable | live_disconnected | cancelled
        self.message = message
        self.detail = detail
