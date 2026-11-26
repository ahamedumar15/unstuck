"""Speech-to-text engines.

Local first: ``WhisperRecognizer`` runs OpenAI Whisper on this laptop via the free
``faster-whisper`` package (CPU, int8). Audio is passed in memory and never written to disk.

Language support, honestly (see docs/VOICE.md):
- English: well supported by Whisper.
- Sinhala and Tamil: Whisper was trained on them, but its accuracy for both is low, especially
  with the small models that run on a laptop CPU. They are offered as EXPERIMENTAL, every
  transcript is shown for review before it is sent, and a transcript that doesn't come back in
  the expected script is flagged.
- Windows' built-in recognisers and Vosk have no Sinhala or Tamil models at all.
"""

from __future__ import annotations

import importlib.util
import logging
import math
import re
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from app.i18n import t
from app.voice.models import AudioClip, SupportLevel, Transcript, VoiceError

logger = logging.getLogger(__name__)

SCRIPT = {"si": re.compile(r"[඀-෿]"), "ta": re.compile(r"[஀-௿]")}
MIN_SCRIPT_SHARE = 0.5
LOW_CONFIDENCE = 0.45
MODEL_SIZES = ("tiny", "base", "small")
MODEL_MB = {"tiny": 75, "base": 145, "small": 480}


class Recognizer(Protocol):
    name: str
    is_local: bool

    def support(self, lang: str) -> tuple[SupportLevel, str]: ...  # (level, reason if unavailable)

    def transcribe(self, clip: AudioClip, lang: str) -> Transcript: ...


def script_share(text: str, lang: str) -> float | None:
    """Share of letters written in the language's script (None for English)."""
    pattern = SCRIPT.get(lang)
    if pattern is None:
        return None
    letters = [c for c in text if c.isalpha() or pattern.match(c)]
    return sum(1 for c in letters if pattern.match(c)) / len(letters) if letters else 0.0


def is_unclear(text: str, lang: str, confidence: float | None) -> bool:
    """True when a transcript is too doubtful to send unseen: wrong script for si/ta, or low confidence.
    Voice messages are sent without a review step, so these are not sent at all."""
    share = script_share(text, lang)
    return (share is not None and share < MIN_SCRIPT_SHARE) or (confidence is not None and confidence < LOW_CONFIDENCE)


def review_notes(text: str, lang: str, confidence: float | None) -> list[str]:
    """Caveats shown under a transcript preview."""
    language = t(f"voice.lang.{lang}", lang)
    notes = []
    if lang in SCRIPT:
        notes.append(t("voice.note.experimental", lang, language=language))
        share = script_share(text, lang)
        if share is not None and share < MIN_SCRIPT_SHARE:
            notes.append(t("voice.note.wrong_script", lang, language=language))
    if confidence is not None and confidence < LOW_CONFIDENCE:
        notes.append(t("voice.note.low_confidence", lang))
    return notes


class WhisperRecognizer:
    """Whisper on this laptop (faster-whisper, CPU int8). The model is downloaded once."""

    is_local = True

    def __init__(self, model_size: str = "base", model_dir: Path | None = None, *,
                 allow_download: Callable[[], bool] = lambda: True) -> None:
        self.model_size = model_size if model_size in MODEL_SIZES else "base"
        self.model_dir = model_dir
        self._allow_download = allow_download
        self._model = None
        self._lock = threading.Lock()

    @property
    def name(self) -> str:
        return f"Whisper {self.model_size} (on this laptop)"

    @staticmethod
    def package_problem() -> str | None:
        if importlib.util.find_spec("faster_whisper") is None:
            return "the 'faster-whisper' package is not installed"
        return None

    def model_installed(self) -> bool:
        if self.model_dir is None or not self.model_dir.exists():
            return False
        return any(self.model_dir.glob(f"models--*--faster-whisper-{self.model_size}/snapshots/*/model.bin"))

    def support(self, lang: str) -> tuple[SupportLevel, str]:
        problem = self.package_problem()
        if problem:
            return SupportLevel.UNAVAILABLE, problem
        if not self.model_installed() and not self._allow_download():
            return SupportLevel.UNAVAILABLE, f"the Whisper {self.model_size} model is not downloaded (offline mode)"
        return (SupportLevel.SUPPORTED if lang == "en" else SupportLevel.EXPERIMENTAL), ""

    def load(self):  # noqa: ANN201
        """Load (downloading once if needed, ~{MODEL_MB} MB). Blocking: call from a worker thread."""
        with self._lock:
            if self._model is None:
                problem = self.package_problem()
                if problem:
                    raise VoiceError("stt_unavailable", problem, detail=problem)
                from faster_whisper import WhisperModel

                local_only = self.model_installed() or not self._allow_download()
                try:
                    self._model = WhisperModel(self.model_size, device="cpu", compute_type="int8",
                                               download_root=str(self.model_dir) if self.model_dir else None,
                                               local_files_only=local_only)
                except Exception as exc:
                    detail = f"could not load the Whisper model: {type(exc).__name__}"
                    raise VoiceError("stt_unavailable", detail, detail=detail) from exc
            return self._model

    def transcribe(self, clip: AudioClip, lang: str) -> Transcript:
        model = self.load()
        import numpy as np

        audio = np.frombuffer(clip.pcm, dtype=np.int16).astype(np.float32) / 32768.0
        try:
            text, confidence = _run(model, audio, lang, "transcribe")
            caption = None
            if lang != "en" and text:
                caption, _ = _run(model, audio, lang, "translate")  # Whisper's own speech → English
        except Exception as exc:
            raise VoiceError("stt_failed", "Whisper failed", detail=type(exc).__name__) from exc
        finally:
            del audio
        return Transcript(text=text, language=lang, english_caption=caption or None, engine=self.name,
                          is_local=True, duration_s=clip.duration_s, confidence=confidence,
                          notes=review_notes(text, lang, confidence))


def _run(model, audio, lang: str, task: str) -> tuple[str, float | None]:  # noqa: ANN001
    segments, _info = model.transcribe(audio, language=lang, task=task, beam_size=5, vad_filter=False,
                                       condition_on_previous_text=False)
    parts, logprobs = [], []
    for seg in segments:
        if seg.no_speech_prob > 0.8 and seg.avg_logprob < -1.0:
            continue  # Whisper's own "this was silence" signal
        parts.append(seg.text.strip())
        logprobs.append(seg.avg_logprob)
    text = " ".join(p for p in parts if p).strip()
    confidence = math.exp(sum(logprobs) / len(logprobs)) if logprobs else None
    return text, confidence
