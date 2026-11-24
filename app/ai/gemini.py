"""Google Gemini provider (official ``google-genai`` SDK, free-tier API key).

Receives only the sanitized AIRequest: redacted description, English facts (process names
replaced by aliases unless the user allowed sharing them), and candidate categories. No
PIDs, hostnames, usernames, paths, screenshots or raw process lists are ever sent.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from typing import Any

from app.ai.base import AIAssessment, AIProviderError, AIRequest, parse_assessment, response_json_schema
from app.ai.prompts import SYSTEM_PROMPT, user_prompt
from app.config import Settings

logger = logging.getLogger(__name__)

TIMEOUT_MS = 30_000


def _default_client(api_key: str) -> Any:
    from google import genai
    from google.genai import types

    return genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=TIMEOUT_MS))


class GeminiProvider:
    name = "gemini"
    is_cloud = True

    def __init__(self, settings: Settings, client_factory: Callable[[str], Any] | None = None) -> None:
        if settings.gemini_api_key is None or not settings.gemini_api_key.get_secret_value():
            raise AIProviderError("no Gemini API key configured")
        self._api_key = settings.gemini_api_key.get_secret_value()
        self._model = settings.gemini_model
        self._client_factory = client_factory or _default_client

    def assess(self, request: AIRequest) -> AIAssessment:
        from google.genai import types

        config = types.GenerateContentConfig(
            system_instruction=SYSTEM_PROMPT,
            response_mime_type="application/json",
            response_json_schema=response_json_schema(),
            temperature=0.2,
            max_output_tokens=2048,
        )
        try:
            client = self._client_factory(self._api_key)
            response = client.models.generate_content(model=self._model, contents=user_prompt(request), config=config)
            text = getattr(response, "text", None)
        except AIProviderError:
            raise
        except Exception as exc:  # SDK/network/quota errors: never leak the key in messages
            message = str(exc).replace(self._api_key, "***")[:200]
            raise AIProviderError(f"Gemini request failed: {type(exc).__name__}: {message}") from None
        if not text:
            raise AIProviderError("Gemini returned an empty response")
        return parse_assessment(text)

    def ping(self) -> str:
        """Tiny structured request (no laptop data) to verify the key and model. Returns the model."""
        from google.genai import types

        config = types.GenerateContentConfig(
            response_mime_type="application/json",
            response_json_schema={"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]},
            temperature=0.0, max_output_tokens=64,
        )
        try:
            response = self._client_factory(self._api_key).models.generate_content(
                model=self._model, contents='Reply with {"ok": true}.', config=config)
            ok = json.loads(getattr(response, "text", "") or "{}").get("ok") is True
        except Exception as exc:
            message = str(exc).replace(self._api_key, "***")[:200]
            raise AIProviderError(f"{type(exc).__name__}: {message}") from None
        if not ok:
            raise AIProviderError("unexpected reply from Gemini")
        return self._model
