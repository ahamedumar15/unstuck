from __future__ import annotations

import logging
from pathlib import Path

import pytest

from app.config import PROJECT_ROOT, USER_EDITABLE_FIELDS, Language, Settings, ThemeMode, load_settings
from app.core.errors import ConfigError


def test_defaults_are_offline_safe(tmp_path: Path) -> None:
    s = load_settings({"UNSTUCK_DATA_DIR": str(tmp_path)})
    assert s.gemini_api_key is None
    assert not s.gemini_available
    assert not s.ollama_available
    assert s.language is Language.ENGLISH
    assert s.database_path == tmp_path / "unstuck.db"
    assert s.log_dir == tmp_path / "logs"


def test_all_values_loaded_from_environment(tmp_path: Path) -> None:
    s = load_settings(
        {
            "GEMINI_API_KEY": "test-key-123456",
            "GEMINI_MODEL": "gemini-x",
            "OLLAMA_ENABLED": "yes",
            "OLLAMA_URL": "http://127.0.0.1:9999/",
            "OLLAMA_MODEL": "gemma3:1b",
            "UNSTUCK_DB_PATH": str(tmp_path / "custom.db"),
            "UNSTUCK_LANGUAGE": "TA",
            "UNSTUCK_DEMO_MODE": "1",
            "UNSTUCK_LOG_LEVEL": "debug",
        }
    )
    assert s.gemini_available
    assert s.gemini_model == "gemini-x"
    assert s.ollama_available
    assert s.ollama_url == "http://127.0.0.1:9999"
    assert s.ollama_model == "gemma3:1b"
    assert s.database_path == tmp_path / "custom.db"
    assert s.language is Language.TAMIL
    assert s.demo_mode is True
    assert s.log_level == "DEBUG"


def test_offline_mode_disables_all_ai() -> None:
    s = load_settings({"GEMINI_API_KEY": "abcdefgh", "OLLAMA_ENABLED": "true", "UNSTUCK_OFFLINE_MODE": "true"})
    assert not s.gemini_available
    assert not s.ollama_available


def test_api_key_is_not_exposed_in_repr() -> None:
    s = load_settings({"GEMINI_API_KEY": "super-secret-value"})
    assert "super-secret-value" not in repr(s)
    assert "super-secret-value" not in s.model_dump_json()
    assert s.secret_values() == ["super-secret-value"]


def test_relative_paths_resolve_against_project_root() -> None:
    s = load_settings({"UNSTUCK_DATA_DIR": "somewhere"})
    assert s.data_dir == PROJECT_ROOT / "somewhere"


@pytest.mark.parametrize(
    "env",
    [
        {"UNSTUCK_LANGUAGE": "fr"},
        {"UNSTUCK_DEMO_MODE": "maybe"},
        {"OLLAMA_URL": "localhost:11434"},
        {"UNSTUCK_LOG_LEVEL": "LOUD"},
    ],
)
def test_invalid_values_raise_config_error(env: dict[str, str]) -> None:
    with pytest.raises(ConfigError):
        load_settings(env)


def test_theme_defaults_to_match_windows_and_tolerates_unknown_values(settings: Settings) -> None:
    """AC-1: Match Windows by default; a bad saved value falls back instead of dropping every preference."""
    assert settings.theme is ThemeMode.SYSTEM
    assert "theme" in USER_EDITABLE_FIELDS
    kept = settings.with_preferences({"theme": "purple", "language": "si"})
    assert kept.theme is ThemeMode.SYSTEM and kept.language is Language.SINHALA


def test_an_unknown_theme_value_is_logged_when_it_falls_back(settings: Settings, caplog) -> None:  # noqa: ANN001
    caplog.set_level(logging.WARNING, logger="app.config")
    assert settings.with_preferences({"theme": "Dark"}).theme is ThemeMode.SYSTEM
    assert "Unknown theme setting; using Match Windows" in [r.getMessage() for r in caplog.records]
    assert all("Dark" not in str(vars(r)) for r in caplog.records)  # the saved value itself is never logged
    caplog.clear()
    assert settings.with_preferences({"theme": "dark"}).theme is ThemeMode.DARK
    assert caplog.records == []  # a valid value is not reported


def test_saved_theme_survives_a_restart(settings: Settings) -> None:
    """AC-2: the choice is persisted and a fresh start (same data folder) uses it."""
    from app.core.logging_config import shutdown_logging
    from app.core.orchestrator import bootstrap

    first = bootstrap(settings, console_logging=False)
    first.update_preferences({"theme": "light"})
    assert first.repos.preferences.get_all()["theme"] == "light"
    first.shutdown()
    shutdown_logging()

    restarted = bootstrap(settings, console_logging=False)
    try:
        assert restarted.settings.theme is ThemeMode.LIGHT
    finally:
        restarted.shutdown()
        shutdown_logging()
