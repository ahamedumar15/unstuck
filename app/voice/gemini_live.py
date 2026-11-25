"""Optional Gemini Live speech recognition (feature flag ``gemini_live_enabled``, off by default).

Before it is used, ``check()`` verifies with the user's key that a Live-capable model
(``bidiGenerateContent``) is actually available. Free-tier keys may have no Live model at all,
and Google changes which models are offered. Every failure maps to a ``VoiceError``, and the
voice service then transcribes locally instead. Nothing else in Unstuck depends on this.

Privacy: when enabled, the recorded clip is streamed to Google for transcription only. Unstuck
uses just the input transcription (it ignores the model's own reply), keeps no copy of the
audio, and never enables this in offline mode.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Callable
from typing import Any

from pydantic import BaseModel, ConfigDict

from app.config import Settings
from app.voice.models import AudioClip, SupportLevel, Transcript, VoiceError
from app.voice.stt import review_notes

logger = logging.getLogger(__name__)

TIMEOUT_S = 20.0


class LiveStatus(BaseModel):
    model_config = ConfigDict(frozen=True)

    available: bool
    model: str | None = None
    reason: str = ""


def _status_code(exc: Exception) -> int | None:
    code = getattr(exc, "code", None)
    if isinstance(code, int):
        return code
    match = re.match(r"\s*(\d{3})\b", str(exc))
    return int(match.group(1)) if match else None


def friendly_error(exc: Exception) -> str:
    code = _status_code(exc)
    return {
        400: "Gemini Live rejected the request",
        401: "the API key was rejected",
        403: "this key has no access to Gemini Live",
        404: "the Live model is not available to this key",
        429: "the free-tier quota for Gemini Live is used up or not offered for this key",
    }.get(code or 0, f"Gemini Live failed ({type(exc).__name__})")


class GeminiLiveRecognizer:
    name = "Gemini Live (cloud)"
    is_local = False

    def __init__(self, settings: Callable[[], Settings], client_factory: Callable[[str], Any] | None = None,
                 timeout_s: float = TIMEOUT_S) -> None:
        self._settings = settings
        self._client_factory = client_factory
        self.timeout_s = timeout_s
        self.status: LiveStatus | None = None  # result of the last check()

    # ------------------------------------------------------------------ gate
    def enabled(self) -> bool:
        s = self._settings()
        return s.gemini_live_enabled and s.gemini_available  # flag on, key set, not offline

    def _client(self):  # noqa: ANN202
        key = self._settings().gemini_api_key
        if key is None:
            raise VoiceError("live_unavailable", "no Gemini API key")
        if self._client_factory is not None:
            return self._client_factory(key.get_secret_value())
        from google import genai

        return genai.Client(api_key=key.get_secret_value())

    def check(self) -> LiveStatus:
        """Which Live model this key can use (blocking network call: run on a worker thread)."""
        if not self.enabled():
            self.status = LiveStatus(available=False, reason="Gemini Live is turned off (or offline mode / no key)")
            return self.status
        wanted = self._settings().gemini_live_model.strip()
        try:
            live = [m.name.removeprefix("models/") for m in self._client().models.list()
                    if "bidiGenerateContent" in (m.supported_actions or [])]
        except VoiceError as exc:
            self.status = LiveStatus(available=False, reason=exc.message)
            return self.status
        except Exception as exc:
            self.status = LiveStatus(available=False, reason=friendly_error(exc))
            return self.status
        if not live:
            self.status = LiveStatus(available=False, reason="this API key has no Gemini Live model available "
                                                             "(none supports live streaming)")
        elif wanted and wanted.removeprefix("models/") not in live:
            self.status = LiveStatus(available=False,
                                     reason=f"model {wanted} is not available for Live; available: {', '.join(live)}")
        else:
            self.status = LiveStatus(available=True, model=wanted.removeprefix("models/") or live[0])
        return self.status

    def support(self, lang: str) -> tuple[SupportLevel, str]:
        if not self.enabled():
            return SupportLevel.UNAVAILABLE, "turned off"
        if self.status is None:
            return SupportLevel.UNAVAILABLE, "not checked yet"
        if not self.status.available:
            return SupportLevel.UNAVAILABLE, self.status.reason
        return (SupportLevel.SUPPORTED if lang == "en" else SupportLevel.EXPERIMENTAL), ""

    # ------------------------------------------------------------------ transcription
    def transcribe(self, clip: AudioClip, lang: str) -> Transcript:
        status = self.status if self.status is not None else self.check()
        if not status.available or not status.model:
            raise VoiceError("live_unavailable", status.reason)
        try:
            text = asyncio.run(asyncio.wait_for(self._session(status.model, clip), self.timeout_s))
        except VoiceError:
            raise
        except TimeoutError as exc:
            raise VoiceError("live_disconnected", "Gemini Live did not answer in time") from exc
        except Exception as exc:
            if "ConnectionClosed" in type(exc).__name__ or "closed" in str(exc).lower():
                raise VoiceError("live_disconnected", "the Gemini Live session disconnected") from exc
            raise VoiceError("live_unavailable", friendly_error(exc)) from exc
        return Transcript(text=text, language=lang, engine=f"Gemini Live ({status.model})", is_local=False,
                          duration_s=clip.duration_s, notes=review_notes(text, lang, None))

    async def _session(self, model: str, clip: AudioClip) -> str:
        from google.genai import types

        config = types.LiveConnectConfig(response_modalities=[types.Modality.AUDIO],
                                         input_audio_transcription=types.AudioTranscriptionConfig())
        parts: list[str] = []
        async with self._client().aio.live.connect(model=model, config=config) as session:
            await session.send_realtime_input(audio=types.Blob(data=clip.pcm, mime_type="audio/pcm;rate=16000"))
            await session.send_realtime_input(audio_stream_end=True)
            async for message in session.receive():
                if getattr(message, "go_away", None) is not None:
                    raise VoiceError("live_disconnected", "Gemini Live is closing the session")
                content = message.server_content
                if content is None:
                    continue
                if content.input_transcription is not None and content.input_transcription.text:
                    parts.append(content.input_transcription.text)
                if content.turn_complete or content.generation_complete:
                    break
        return "".join(parts).strip()
