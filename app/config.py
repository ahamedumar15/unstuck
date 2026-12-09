"""Application configuration.

Values come from environment variables (optionally loaded from a ``.env`` file in
the project root). Real environment variables always win over ``.env``.
Secrets are never hard-coded; the Gemini key is held as a ``SecretStr``.
"""

from __future__ import annotations

import logging
import os
import sys
from collections.abc import Mapping
from enum import StrEnum
from pathlib import Path

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, SecretStr, ValidationError, field_validator

from app.core.errors import ConfigError

PROJECT_ROOT = Path(__file__).resolve().parent.parent

_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off", ""}


class Language(StrEnum):
    ENGLISH = "en"
    SINHALA = "si"
    TAMIL = "ta"


def default_data_dir() -> Path:
    """Where runtime data lives.

    From source: ``<project>/data``. As a PyInstaller build: ``%LOCALAPPDATA%/Unstuck``
    (the bundle directory is read-only / temporary).
    """
    if getattr(sys, "frozen", False):
        base = os.environ.get("LOCALAPPDATA") or str(Path.home())
        return Path(base) / "Unstuck"
    return PROJECT_ROOT / "data"


class AIProvider(StrEnum):
    AUTO = "auto"  # best available: Gemini → Ollama → rules
    GEMINI = "gemini"
    OLLAMA = "ollama"
    RULES = "rules"  # offline rule engine only


class LauncherMode(StrEnum):
    FLOATING = "floating"  # floating icon + tray icon
    TRAY = "tray"  # tray icon only
    OFF = "off"  # neither: the dashboard is the only surface and closing it quits


class ThemeMode(StrEnum):
    SYSTEM = "system"  # match Windows (Dark when Windows doesn't say)
    LIGHT = "light"
    DARK = "dark"


# Non-secret settings the user may change from the Settings page. Saved preferences
# override environment/.env values. Secrets (the API key) are never editable here.
USER_EDITABLE_FIELDS: frozenset[str] = frozenset(
    {
        "ai_provider",
        "gemini_model",
        "ollama_enabled",
        "ollama_url",
        "ollama_model",
        "language",
        "demo_mode",
        "offline_mode",
        "share_process_names_with_cloud_ai",
        "network_checks_enabled",
        "network_test_host",
        "network_test_port",
        "verification_window_s",
        "manual_baseline_minutes",
        "manual_baseline_interactions",
        "voice_speak_replies",
        "launcher_mode",
        "theme",
        "start_with_windows",
        "start_in_background",
        "critical_alerts_enabled",
        "gemini_voice_mode_enabled",
        "voice_name_consent",
        "agent_enabled",
        "agent_daily_token_budget",
        "background_agent_enabled",
        "user_name",
        "name_prompt_done",
    }
)

# Windows' own connectivity-check host: Windows already contacts it, so probing it reveals
# nothing new about the user.
DEFAULT_TEST_HOST = "www.msftconnecttest.com"

# Google retires Gemini models for new keys over time (gemini-2.5-flash was, in 2026), so the
# model is configurable and a fallback model is tried when the main one is unavailable.
# Flash Lite is the default: in live tests (2026-11-25) it answered in 2-9 s with valid
# explanations, while gemini-3.8-flash was often overloaded and its free-tier quota ran out.
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
DEFAULT_GEMINI_FALLBACK_MODEL = "gemini-3.8-flash"
DEFAULT_TEST_PORT = 80
DEFAULT_VERIFICATION_WINDOW_S = 30
DEFAULT_AGENT_DAILY_TOKENS = 300_000
MIN_AGENT_DAILY_TOKENS = 10_000
MAX_AGENT_DAILY_TOKENS = 5_000_000


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True)

    ai_provider: AIProvider = AIProvider.AUTO
    gemini_api_key: SecretStr | None = None
    gemini_model: str = DEFAULT_GEMINI_MODEL
    gemini_fallback_model: str = DEFAULT_GEMINI_FALLBACK_MODEL  # "" disables the fallback
    # Investigation agent (tool-calling Gemini). "" = use gemini_model.
    gemini_agent_model: str = ""

    ollama_enabled: bool = False
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "gemma3:4b"

    data_dir: Path
    database_path: Path
    log_dir: Path
    log_level: str = "INFO"

    language: Language = Language.ENGLISH
    demo_mode: bool = False
    offline_mode: bool = False

    # Privacy: process names can reveal what someone is working on. Off by default for
    # cloud AI; local providers (Ollama, rules) never send data off the machine.
    share_process_names_with_cloud_ai: bool = False

    # Network checks: periodic TCP probes to a test endpoint (no data is sent).
    network_checks_enabled: bool = True
    network_test_host: str = DEFAULT_TEST_HOST
    network_test_port: int = DEFAULT_TEST_PORT

    # Verification: how long to measure after a fix before reaching a verdict.
    verification_window_s: int = DEFAULT_VERIFICATION_WINDOW_S

    # Productivity baseline: measured by the user (e.g. with a stopwatch) for resolving a typical
    # issue WITHOUT Unstuck. None = not set; Unstuck never invents one.
    manual_baseline_minutes: float | None = None
    manual_baseline_interactions: int | None = None

    # Voice. "Speak replies" reads replies aloud with an installed Windows voice (only when one exists).
    voice_speak_replies: bool = False
    # Voice mode (hands-free, ChatGPT-style) runs on a Gemini Live session: the microphone is streamed to
    # Google and the reply is spoken by Gemini. Off by default.
    gemini_voice_mode_enabled: bool = False
    # Voice mode was turned on after its consent text said the user's name is sent too. Users who turned it on
    # earlier agreed to their voice only, so the spoken hello leaves the name out for them (see voice_mode.py).
    voice_name_consent: bool = False
    gemini_voice_model: str = "gemini-3.8-live"

    # Desktop: floating launcher + tray. ``start_with_windows`` mirrors the HKCU Run value;
    # ``start_in_background`` skips the dashboard on start once the first run is done.
    launcher_mode: LauncherMode = LauncherMode.FLOATING
    # Light or Dark look; "system" follows Windows. Applied by app/ui/styles/theme_manager.py.
    theme: ThemeMode = ThemeMode.SYSTEM
    start_with_windows: bool = False
    start_in_background: bool = True
    # A bubble beside the floating icon when a crash or freeze is likely (see app/core/critical.py).
    critical_alerts_enabled: bool = True

    # Investigation agent: Gemini may call read-only tools to look into a problem before answering.
    # It is capped per day by a token budget (see app/agent/budget.py).
    agent_enabled: bool = True
    agent_daily_token_budget: int = DEFAULT_AGENT_DAILY_TOKENS
    # Background agent (opt-in, off by default): on a red alert the agent investigates on its own, so the
    # chat opens with its card ready (see app/agent/background.py). Off: no background cloud call.
    background_agent_enabled: bool = False

    # The user's name, for the greeting only ("Good evening, Umar"). Optional and local: shown on screen. Only Voice
    # mode's spoken hello sends it to Google Gemini; never to another AI service, never written to the audit log
    # (see app/core/greeting.py).
    user_name: str = ""
    # The chat's welcome asked for the name once and the user answered or skipped: it does not ask again.
    name_prompt_done: bool = False

    @field_validator("user_name", mode="before")
    @classmethod
    def _clean_user_name(cls, value: object) -> str:
        # Cleaned, never rejected: one bad saved value would make the app drop ALL saved preferences.
        from app.core.greeting import clean_name

        return clean_name(value)

    @field_validator("launcher_mode", mode="before")
    @classmethod
    def _known_launcher_mode(cls, value: object) -> LauncherMode:
        # One bad saved value would make the app drop ALL saved preferences, so fall back instead.
        try:
            return LauncherMode(value)
        except (ValueError, TypeError):
            return LauncherMode.FLOATING

    @field_validator("theme", mode="before")
    @classmethod
    def _known_theme(cls, value: object) -> ThemeMode:
        # Same reason as launcher_mode: an unknown saved value must not drop every saved preference.
        try:
            return ThemeMode(value)
        except (ValueError, TypeError):
            logging.getLogger(__name__).warning("Unknown theme setting; using Match Windows")  # value not logged
            return ThemeMode.SYSTEM

    def with_preferences(self, preferences: Mapping[str, object]) -> Settings:
        """Return validated settings with user preferences applied.

        Unknown or non-editable keys are ignored. Raises ConfigError on invalid values.
        """
        updates = {k: v for k, v in preferences.items() if k in USER_EDITABLE_FIELDS}
        if not updates:
            return self
        try:
            return Settings.model_validate({**self.model_dump(), **updates})
        except ValidationError as exc:
            raise ConfigError(f"Invalid preference: {_format_errors(exc)}") from exc

    @field_validator("log_level")
    @classmethod
    def _valid_level(cls, value: str) -> str:
        value = value.upper()
        if value not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError(f"invalid log level {value!r}")
        return value

    @field_validator("ollama_url")
    @classmethod
    def _valid_url(cls, value: str) -> str:
        if not value.startswith(("http://", "https://")):
            raise ValueError("OLLAMA_URL must start with http:// or https://")
        return value.rstrip("/")

    @field_validator("network_test_host")
    @classmethod
    def _valid_host(cls, value: str) -> str:
        value = value.strip()
        if not value or any(c.isspace() for c in value) or "/" in value or ":" in value:
            raise ValueError("test host must be a bare host name or IPv4 address (no scheme, path or port)")
        return value

    @field_validator("network_test_port")
    @classmethod
    def _valid_port(cls, value: int) -> int:
        if not 1 <= value <= 65535:
            raise ValueError("test port must be between 1 and 65535")
        return value

    @field_validator("verification_window_s")
    @classmethod
    def _valid_window(cls, value: int) -> int:
        # ≥15 s: after a 3 s settle period that still yields the 10 one-second samples a verdict needs.
        if not 15 <= value <= 120:
            raise ValueError("verification window must be between 15 and 120 seconds")
        return value

    @field_validator("manual_baseline_minutes")
    @classmethod
    def _valid_baseline_minutes(cls, value: float | None) -> float | None:
        if value is None or value == 0:
            return None  # 0 means "not set"
        if not 0 < value <= 24 * 60:
            raise ValueError("manual baseline must be between 0 and 1440 minutes")
        return float(value)

    @field_validator("manual_baseline_interactions")
    @classmethod
    def _valid_baseline_interactions(cls, value: int | None) -> int | None:
        if value is None or value == 0:
            return None
        if not 0 < value <= 1000:
            raise ValueError("manual baseline interactions must be between 0 and 1000")
        return value

    @field_validator("agent_daily_token_budget")
    @classmethod
    def _valid_agent_budget(cls, value: int) -> int:
        if not MIN_AGENT_DAILY_TOKENS <= value <= MAX_AGENT_DAILY_TOKENS:
            raise ValueError(
                f"agent daily token budget must be between {MIN_AGENT_DAILY_TOKENS:,} and {MAX_AGENT_DAILY_TOKENS:,}"
            )
        return value

    @field_validator("gemini_model", "ollama_model")
    @classmethod
    def _non_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("model name must not be empty")
        return value.strip()

    @property
    def gemini_available(self) -> bool:
        """Gemini may be used: a key is set and offline mode is off."""
        key = self.gemini_api_key.get_secret_value() if self.gemini_api_key else ""
        return bool(key) and not self.offline_mode

    @property
    def agent_model(self) -> str:
        """Model for the investigation agent: its own setting, else the normal Gemini model."""
        return self.gemini_agent_model.strip() or self.gemini_model

    @property
    def agent_available(self) -> bool:
        """The investigation agent may run (the daily token budget is checked separately)."""
        return (
            self.agent_enabled
            and self.gemini_available
            and self.ai_provider in (AIProvider.AUTO, AIProvider.GEMINI)
        )

    @property
    def background_agent_available(self) -> bool:
        """The agent may investigate red alerts in the background: the user opted in and the agent may run
        (the daily token budget is checked separately)."""
        return self.background_agent_enabled and self.agent_available

    @property
    def ollama_available(self) -> bool:
        return self.ollama_enabled and not self.offline_mode

    def secret_values(self) -> list[str]:
        """Secret strings that must never appear in logs."""
        if self.gemini_api_key and self.gemini_api_key.get_secret_value():
            return [self.gemini_api_key.get_secret_value()]
        return []


def _format_errors(exc: ValidationError) -> str:
    return "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors())


def _parse_bool(name: str, raw: str | None, default: bool) -> bool:
    if raw is None:
        return default
    value = raw.strip().lower()
    if value in _TRUE:
        return True
    if value in _FALSE:
        return False
    raise ConfigError(f"{name} must be a boolean (true/false), got {raw!r}")


def _parse_int(name: str, raw: str | None, default: int) -> int:
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        raise ConfigError(f"{name} must be a whole number, got {raw!r}") from None


def _parse_optional_float(name: str, raw: str | None) -> float | None:
    if not raw:
        return None
    try:
        return float(raw)
    except ValueError:
        raise ConfigError(f"{name} must be a number, got {raw!r}") from None


def _resolve_path(raw: str | None, default: Path) -> Path:
    if not raw:
        return default
    path = Path(raw).expanduser()
    return path if path.is_absolute() else (PROJECT_ROOT / path)


def load_settings(
    environ: Mapping[str, str] | None = None,
    *,
    env_file: Path | None = None,
) -> Settings:
    """Build Settings from the environment.

    ``environ`` lets tests supply an isolated mapping; when given, no ``.env`` file is read.
    """
    if environ is None:
        load_dotenv(env_file or PROJECT_ROOT / ".env", override=False)
        environ = os.environ

    def get(name: str) -> str | None:
        value = environ.get(name)
        return value.strip() if value is not None else None

    data_dir = _resolve_path(get("UNSTUCK_DATA_DIR"), default_data_dir())
    api_key = get("GEMINI_API_KEY")
    try:
        language_raw = (get("UNSTUCK_LANGUAGE") or "en").lower()
        return Settings(
            ai_provider=AIProvider((get("UNSTUCK_AI_PROVIDER") or "auto").lower()),
            gemini_api_key=SecretStr(api_key) if api_key else None,
            gemini_model=get("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL,
            gemini_agent_model=get("GEMINI_AGENT_MODEL") or "",
            agent_enabled=_parse_bool("UNSTUCK_AGENT_ENABLED", get("UNSTUCK_AGENT_ENABLED"), True),
            agent_daily_token_budget=_parse_int("UNSTUCK_AGENT_DAILY_TOKENS", get("UNSTUCK_AGENT_DAILY_TOKENS"),
                                                DEFAULT_AGENT_DAILY_TOKENS),
            background_agent_enabled=_parse_bool("UNSTUCK_BACKGROUND_AGENT", get("UNSTUCK_BACKGROUND_AGENT"), False),
            gemini_fallback_model=(get("GEMINI_FALLBACK_MODEL") if get("GEMINI_FALLBACK_MODEL") is not None
                                   else DEFAULT_GEMINI_FALLBACK_MODEL),
            ollama_enabled=_parse_bool("OLLAMA_ENABLED", get("OLLAMA_ENABLED"), False),
            ollama_url=get("OLLAMA_URL") or "http://localhost:11434",
            ollama_model=get("OLLAMA_MODEL") or "gemma3:4b",
            data_dir=data_dir,
            database_path=_resolve_path(get("UNSTUCK_DB_PATH"), data_dir / "unstuck.db"),
            log_dir=_resolve_path(get("UNSTUCK_LOG_DIR"), data_dir / "logs"),
            log_level=get("UNSTUCK_LOG_LEVEL") or "INFO",
            language=Language(language_raw),
            demo_mode=_parse_bool("UNSTUCK_DEMO_MODE", get("UNSTUCK_DEMO_MODE"), False),
            offline_mode=_parse_bool("UNSTUCK_OFFLINE_MODE", get("UNSTUCK_OFFLINE_MODE"), False),
            share_process_names_with_cloud_ai=_parse_bool(
                "UNSTUCK_SHARE_PROCESS_NAMES", get("UNSTUCK_SHARE_PROCESS_NAMES"), False
            ),
            network_checks_enabled=_parse_bool(
                "UNSTUCK_NETWORK_CHECKS", get("UNSTUCK_NETWORK_CHECKS"), True
            ),
            network_test_host=get("UNSTUCK_NETWORK_TEST_HOST") or DEFAULT_TEST_HOST,
            network_test_port=_parse_int("UNSTUCK_NETWORK_TEST_PORT", get("UNSTUCK_NETWORK_TEST_PORT"),
                                         DEFAULT_TEST_PORT),
            verification_window_s=_parse_int("UNSTUCK_VERIFY_WINDOW_S", get("UNSTUCK_VERIFY_WINDOW_S"),
                                             DEFAULT_VERIFICATION_WINDOW_S),
            manual_baseline_minutes=_parse_optional_float("UNSTUCK_BASELINE_MINUTES",
                                                          get("UNSTUCK_BASELINE_MINUTES")),
            manual_baseline_interactions=(_parse_int("UNSTUCK_BASELINE_INTERACTIONS",
                                                     get("UNSTUCK_BASELINE_INTERACTIONS"), 0) or None),
            voice_speak_replies=_parse_bool("UNSTUCK_SPEAK_REPLIES", get("UNSTUCK_SPEAK_REPLIES"), False),
            gemini_voice_mode_enabled=_parse_bool("GEMINI_VOICE_MODE_ENABLED", get("GEMINI_VOICE_MODE_ENABLED"), False),
            gemini_voice_model=get("GEMINI_VOICE_MODEL") or "gemini-3.8-live",
        )
    except ValueError as exc:  # includes pydantic ValidationError and bad enum values
        details = _format_errors(exc) if isinstance(exc, ValidationError) else str(exc)
        raise ConfigError(f"Invalid configuration: {details}") from exc


__all__ = [
    "PROJECT_ROOT",
    "USER_EDITABLE_FIELDS",
    "AIProvider",
    "Language",
    "Settings",
    "load_settings",
    "default_data_dir",
]
