"""Optional local provider: Gemma (or any small model) through Ollama's HTTP API.

Runs entirely on this laptop. Used for triage and to turn the evidence into a short,
plain-language summary. If Ollama is not running, the engine falls back to rules.
"""

from __future__ import annotations

from collections.abc import Callable

import httpx

from app.ai.base import AIAssessment, AIProviderError, AIRequest, parse_assessment, response_json_schema
from app.ai.prompts import SYSTEM_PROMPT, user_prompt
from app.config import Settings

TIMEOUT_S = 120.0  # small models on a laptop CPU can take a while


class OllamaProvider:
    name = "ollama"
    is_cloud = False

    def __init__(self, settings: Settings, client_factory: Callable[[], httpx.Client] | None = None) -> None:
        self._url = settings.ollama_url
        self._model = settings.ollama_model
        self._client_factory = client_factory or (lambda: httpx.Client(timeout=TIMEOUT_S))

    def assess(self, request: AIRequest) -> AIAssessment:
        body = {
            "model": self._model,
            "stream": False,
            "format": response_json_schema(),
            "options": {"temperature": 0.2},
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_prompt(request)},
            ],
        }
        try:
            with self._client_factory() as client:
                response = client.post(f"{self._url}/api/chat", json=body)
                response.raise_for_status()
                content = response.json().get("message", {}).get("content", "")
        except httpx.HTTPStatusError as exc:
            raise AIProviderError(f"Ollama returned HTTP {exc.response.status_code}") from None
        except (httpx.HTTPError, ValueError) as exc:
            raise AIProviderError(f"Ollama not reachable at {self._url}: {type(exc).__name__}") from None
        if not content:
            raise AIProviderError("Ollama returned an empty response")
        return parse_assessment(content)
