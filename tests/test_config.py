from __future__ import annotations

from pathlib import Path

import pytest

from app.config import PROJECT_ROOT, Language, load_settings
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
