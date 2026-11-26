"""Google Gemini provider (official ``google-genai`` SDK, free-tier API key).

Receives only the sanitized AIRequest: redacted description, English facts (process names
replaced by aliases unless the user allowed sharing them), and candidate categories. No
PIDs, hostnames, usernames, paths, screenshots or raw process lists are ever sent.

Resilience: a temporarily overloaded or timed-out model is retried once after a short pause;
if the configured model is unavailable (retired for new keys, still overloaded, or its free
quota is used up), the fallback model is tried. If everything fails, the engine keeps the
rule-based diagnosis.
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Callable
from typing import Any

from app.ai.base import AIAssessment, AIProviderError, AIRequest, parse_assessment, response_json_schema
from app.ai.prompts import SYSTEM_PROMPT, user_prompt
from app.config import Settings

logger = logging.getLogger(__name__)

TIMEOUT_MS = 30_000
RETRY_DELAY_S = 2.0
RETRYABLE = {500, 503, 504}  # temporary server-side problems: retry the same model once
TRY_NEXT_MODEL = RETRYABLE | {404, 429}  # another model may work (retired model, per-model quota)

FRIENDLY = {
    400: "Gemini rejected the request",
    401: "the API key was rejected",
    403: "the API key is not allowed to use Gemini",
    404: "model {model} is not available to this key",
    429: "the free-tier quota or rate limit for {model} is used up",
    500: "Gemini had a server error",
    503: "Gemini ({model}) is overloaded right now",
    504: "Gemini ({model}) timed out",
}


def _default_client(api_key: str) -> Any:
    from google import genai
    from google.genai import types

    return genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=TIMEOUT_MS))


def _status_code(exc: Exception) -> int | None:
    code = getattr(exc, "code", None)
    if isinstance(code, int):
        return code
    match = re.match(r"\s*(\d{3})\b", str(exc))
    return int(match.group(1)) if match else None


class GeminiProvider:
    name = "gemini"
    is_cloud = True

    def __init__(
        self,
        settings: Settings,
        client_factory: Callable[[str], Any] | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if settings.gemini_api_key is None or not settings.gemini_api_key.get_secret_value():
            raise AIProviderError("no Gemini API key configured")
        self._api_key = settings.gemini_api_key.get_secret_value()
        self._model = settings.gemini_model
        fallback = (settings.gemini_fallback_model or "").strip()
        self._models = [self._model] + ([fallback] if fallback and fallback != self._model else [])
        self._client_factory = client_factory or _default_client
        self._sleep = sleep
        self.last_model: str | None = None  # the model that produced the last answer

    def _describe(self, exc: Exception, model: str) -> str:
        code = _status_code(exc)
        if code in FRIENDLY:
            return FRIENDLY[code].format(model=model)
        message = str(exc).replace(self._api_key, "***")[:160]
        return f"{type(exc).__name__}: {message}"

    def _generate(self, model: str, contents: Any, config: Any) -> str | None:
        # Keep a reference to the client: the SDK closes its HTTP connection when the Client
        # object is garbage-collected.
        client = self._client_factory(self._api_key)
        response = client.models.generate_content(model=model, contents=contents, config=config)
        return getattr(response, "text", None)

    def _call(self, contents: Any, config: Any) -> str:
        """Try each model (configured, then fallback), retrying temporary failures once."""
        failures: list[str] = []
        for model in self._models:
            for attempt in (1, 2):
                try:
                    text = self._generate(model, contents, config)
                except Exception as exc:  # SDK/network/quota errors: never leak the key
                    code = _status_code(exc)
                    if code in RETRYABLE and attempt == 1:
                        logger.info("Gemini temporarily unavailable; retrying once",
                                    extra={"context": {"model": model, "status": code}})
                        self._sleep(RETRY_DELAY_S)
                        continue
                    failures.append(self._describe(exc, model))
                    if code in TRY_NEXT_MODEL:
                        break  # try the fallback model
                    raise AIProviderError("; ".join(failures)) from None
                if not text:
                    failures.append(f"{model} returned an empty response")
                    break
                self.last_model = model
                return text
        raise AIProviderError("; ".join(failures))

    def transcribe_audio(self, wav: bytes, prompt: str) -> str:
        """Speech → text for an in-memory WAV clip (same models, retry and fallback as ``assess``)."""
        from google.genai import types

        audio = types.Part.from_bytes(data=wav, mime_type="audio/wav")
        return self._call([audio, prompt], types.GenerateContentConfig(temperature=0.0, max_output_tokens=1024))

    def assess(self, request: AIRequest) -> AIAssessment:
        from google.genai import types

        config = types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            response_mime_type="application/json",
            response_json_schema=response_json_schema(),
            temperature=0.2,
            max_output_tokens=2048,
        )
        return parse_assessment(self._call(user_prompt(request), config))

    def generate_json(self, prompt: str, schema: dict, system: str, max_tokens: int = 1024) -> str:
        """Structured text generation with the same retry/fallback rules as diagnosis."""
        from google.genai import types

        config = types.GenerateContentConfig(system_instruction=system, response_mime_type="application/json",
                                             response_json_schema=schema, temperature=0.2,
                                             max_output_tokens=max_tokens)
        return self._call(prompt, config)

    def ping(self) -> str:
        """Tiny structured request (no laptop data) to verify the key. Returns the model that answered."""
        from google.genai import types

        config = types.GenerateContentConfig(
            response_mime_type="application/json",
            response_json_schema={"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]},
            temperature=0.0, max_output_tokens=64,
        )
        text = self._call('Reply with {"ok": true}.', config)
        try:
            ok = json.loads(text or "{}").get("ok") is True
        except json.JSONDecodeError:
            ok = False
        if not ok:
            raise AIProviderError("unexpected reply from Gemini")
        return self.last_model or self._model
