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

import importlib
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
CONNECTION_DROPPED = "the connection to Gemini dropped"


def _default_client(api_key: str) -> Any:
    from google import genai
    from google.genai import types

    return genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=TIMEOUT_MS))


class _OutOfTime(Exception):
    """The caller's deadline passed before another attempt could start."""


class _CallerError(Exception):
    """Wraps an exception raised by a caller's callback so the retry loop re-raises it unchanged."""

    def __init__(self, error: Exception) -> None:
        super().__init__(type(error).__name__)
        self.error = error


def _with_timeout(config: Any, timeout_ms: int) -> Any:
    """``config`` with a per-request HTTP timeout (milliseconds); the SDK applies it to this call only."""
    from google.genai import types

    return config.model_copy(update={"http_options": types.HttpOptions(timeout=max(1, timeout_ms))})


def _has_content(response: Any) -> bool:
    candidates = getattr(response, "candidates", None) or []
    content = getattr(candidates[0], "content", None) if candidates else None
    return bool(content is not None and getattr(content, "parts", None))


def _status_code(exc: Exception) -> int | None:
    code = getattr(exc, "code", None)
    if isinstance(code, int):
        return code
    match = re.match(r"\s*(\d{3})\b", str(exc))
    return int(match.group(1)) if match else None


def _transport_errors() -> tuple[tuple[type, ...], tuple[type, ...]]:
    """(transport errors, timeouts) of the HTTP clients the SDK may use: httpx and its fork httpx2. The SDK
    raises these unwrapped (they have no HTTP status)."""
    errors: list[type] = []
    timeouts: list[type] = []
    for name in ("httpx", "httpx2"):
        try:
            module = importlib.import_module(name)
        except ImportError:
            continue
        errors.append(module.TransportError)
        timeouts.append(module.TimeoutException)
    return tuple(errors), tuple(timeouts)


def _connection_dropped(exc: Exception) -> bool:
    """The connection failed before any HTTP status (disconnected, refused, reset: ``RemoteProtocolError``,
    ``ConnectError``, ``ReadError``, ``WriteError``, ...). Timeouts are not included: a request that already
    used its time is not repeated."""
    errors, timeouts = _transport_errors()
    return bool(errors) and isinstance(exc, errors) and not isinstance(exc, timeouts)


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
        self._agent_model = settings.agent_model  # investigation agent; falls back like _call
        self._client_factory = client_factory or _default_client
        self._sleep = sleep
        self.last_model: str | None = None  # the model that produced the last answer

    def _describe(self, exc: Exception, model: str) -> str:
        if _connection_dropped(exc):
            return CONNECTION_DROPPED  # never the exception text
        code = _status_code(exc)
        if code in FRIENDLY:
            return FRIENDLY[code].format(model=model)
        message = str(exc).replace(self._api_key, "***")[:160]
        return f"{type(exc).__name__}: {message}"

    def _request(self, model: str, contents: Any, config: Any) -> Any:
        # Keep a reference to the client: the SDK closes its HTTP connection when the Client
        # object is garbage-collected.
        client = self._client_factory(self._api_key)
        return client.models.generate_content(model=model, contents=contents, config=config)

    def _generate(self, model: str, contents: str, config: Any) -> str | None:
        return getattr(self._request(model, contents, config), "text", None)

    def _call(self, contents: str, config: Any) -> str:
        """Try each model (configured, then fallback), retrying temporary failures once."""
        return self._with_models(self._models, lambda model: self._generate(model, contents, config))

    def generate_with_tools(self, contents: list, config: Any, *,
                            remaining: Callable[[], float] | None = None,
                            on_usage: Callable[[int], None] | None = None) -> Any:
        """One function-calling request for the investigation agent; returns the full response.

        Uses the agent model, then the fallback model, with the same retry rules as ``_call``.
        ``remaining`` (seconds left before the caller's deadline) caps each attempt's HTTP timeout
        and stops retries once the time is up. ``on_usage(total_token_count)`` is called for every
        response received (also one dropped as empty), so every billed token can be counted; an
        exception it raises propagates unchanged."""
        agent = self._agent_model
        models = [agent] + [m for m in self._models[1:] if m != agent]

        def attempt(model: str) -> Any:
            cfg = config
            if remaining is not None:
                left_ms = int(remaining() * 1000)
                if left_ms <= 0:
                    raise _OutOfTime()
                cfg = _with_timeout(config, min(TIMEOUT_MS, left_ms))
            response = self._request(model, contents, cfg)
            usage = getattr(response, "usage_metadata", None)
            if on_usage is not None and usage is not None:
                try:
                    on_usage(int(getattr(usage, "total_token_count", None) or 0))
                except Exception as exc:  # the caller's error, not Gemini's: never retried
                    raise _CallerError(exc) from exc
            return response if _has_content(response) else None

        return self._with_models(models, attempt)

    def _with_models(self, models: list[str], attempt: Callable[[str], Any]) -> Any:
        """Run ``attempt(model)`` for each model in turn, retrying temporary failures once.
        A falsy result counts as an empty response and moves on to the next model."""
        failures: list[str] = []
        for model in models:
            for attempt_no in (1, 2):
                try:
                    result = attempt(model)
                except _CallerError as wrapped:
                    raise wrapped.error from None
                except _OutOfTime:
                    failures.append("the time limit was reached")
                    raise AIProviderError("; ".join(failures)) from None
                except Exception as exc:  # SDK/network/quota errors: never leak the key
                    # A dropped connection has no status: temporary, handled like a 500/503/504.
                    dropped = _connection_dropped(exc)
                    code = None if dropped else _status_code(exc)
                    if (dropped or code in RETRYABLE) and attempt_no == 1:
                        logger.info("Gemini temporarily unavailable; retrying once",
                                    extra={"context": {"model": model, "status": code or "connection dropped"}})
                        self._sleep(RETRY_DELAY_S)
                        continue
                    failures.append(self._describe(exc, model))
                    if dropped or code in TRY_NEXT_MODEL:
                        break  # try the fallback model
                    raise AIProviderError("; ".join(failures)) from None
                if not result:
                    failures.append(f"{model} returned an empty response")
                    break
                self.last_model = model
                return result
        raise AIProviderError("; ".join(failures))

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
