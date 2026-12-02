from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pytest

from app.agent.budget import PREF_KEY, TokenBudget
from app.config import USER_EDITABLE_FIELDS, load_settings
from app.core.errors import ConfigError
from app.database.db import Database
from app.database.repositories import PreferencesRepository

DAY = date(2026, 12, 1)


def _env(tmp_path: Path, **extra: str) -> dict[str, str]:
    return {"UNSTUCK_DATA_DIR": str(tmp_path), **extra}


def test_settings_defaults_and_env(tmp_path: Path) -> None:
    s = load_settings(_env(tmp_path, GEMINI_MODEL="gm"))
    assert s.gemini_agent_model == ""
    assert s.agent_model == "gm"  # empty -> the normal Gemini model
    assert s.agent_enabled is True
    assert s.agent_daily_token_budget == 300_000
    assert {"agent_enabled", "agent_daily_token_budget"} <= USER_EDITABLE_FIELDS

    s = load_settings(
        _env(
            tmp_path,
            GEMINI_AGENT_MODEL="agent-x",
            UNSTUCK_AGENT_ENABLED="false",
            UNSTUCK_AGENT_DAILY_TOKENS="50000",
        )
    )
    assert s.agent_model == "agent-x"
    assert s.agent_enabled is False
    assert s.agent_daily_token_budget == 50_000

    for bad in ("9999", "5000001", "0", "-5"):
        with pytest.raises(ConfigError):
            load_settings(_env(tmp_path, UNSTUCK_AGENT_DAILY_TOKENS=bad))
    with pytest.raises(ConfigError):
        load_settings(_env(tmp_path, UNSTUCK_AGENT_DAILY_TOKENS="lots"))
    with pytest.raises(ConfigError):
        load_settings(_env(tmp_path, UNSTUCK_AGENT_ENABLED="maybe"))
    # The boundaries themselves are accepted, also via saved preferences.
    assert load_settings(_env(tmp_path, UNSTUCK_AGENT_DAILY_TOKENS="10000")).agent_daily_token_budget == 10_000
    base = load_settings(_env(tmp_path))
    assert base.with_preferences({"agent_daily_token_budget": 5_000_000}).agent_daily_token_budget == 5_000_000
    with pytest.raises(ConfigError):
        base.with_preferences({"agent_daily_token_budget": 5})


def test_agent_available_matrix(tmp_path: Path) -> None:
    key = {"GEMINI_API_KEY": "test-key-123456"}
    # no key
    assert not load_settings(_env(tmp_path)).agent_available
    # key, default provider (auto) -> available
    assert load_settings(_env(tmp_path, **key)).agent_available
    assert load_settings(_env(tmp_path, **key, UNSTUCK_AI_PROVIDER="gemini")).agent_available
    # offline
    assert not load_settings(_env(tmp_path, **key, UNSTUCK_OFFLINE_MODE="true")).agent_available
    # provider rules / ollama
    assert not load_settings(_env(tmp_path, **key, UNSTUCK_AI_PROVIDER="rules")).agent_available
    assert not load_settings(
        _env(tmp_path, **key, UNSTUCK_AI_PROVIDER="ollama", OLLAMA_ENABLED="true")
    ).agent_available
    # switched off by the user
    assert not load_settings(_env(tmp_path, **key, UNSTUCK_AGENT_ENABLED="false")).agent_available


def test_background_agent_setting_default_env_and_preferences(tmp_path: Path) -> None:
    s = load_settings(_env(tmp_path))
    assert s.background_agent_enabled is False  # opt-in: off by default
    assert "background_agent_enabled" in USER_EDITABLE_FIELDS
    assert load_settings(_env(tmp_path, UNSTUCK_BACKGROUND_AGENT="true")).background_agent_enabled is True
    assert load_settings(_env(tmp_path, UNSTUCK_BACKGROUND_AGENT="false")).background_agent_enabled is False
    with pytest.raises(ConfigError):
        load_settings(_env(tmp_path, UNSTUCK_BACKGROUND_AGENT="maybe"))
    on = s.with_preferences({"background_agent_enabled": True})
    assert on.background_agent_enabled is True
    assert on.with_preferences({"background_agent_enabled": False}).background_agent_enabled is False


def test_background_agent_available_needs_the_agent(tmp_path: Path) -> None:
    key = {"GEMINI_API_KEY": "test-key-123456"}
    assert not load_settings(_env(tmp_path, **key)).background_agent_available  # switch off (default)
    assert load_settings(_env(tmp_path, **key, UNSTUCK_BACKGROUND_AGENT="true")).background_agent_available
    # The background agent is the chat agent run on its own: everything that stops the agent stops it too.
    for extra in ({"UNSTUCK_AGENT_ENABLED": "false"}, {"UNSTUCK_OFFLINE_MODE": "true"},
                  {"UNSTUCK_AI_PROVIDER": "rules"}):
        assert not load_settings(_env(tmp_path, **key, UNSTUCK_BACKGROUND_AGENT="true", **extra)
                                 ).background_agent_available
    assert not load_settings(_env(tmp_path, UNSTUCK_BACKGROUND_AGENT="true")).background_agent_available  # no key


class _Clock:
    def __init__(self, day: date) -> None:
        self.day = day

    def __call__(self) -> date:
        return self.day


@pytest.fixture
def prefs(tmp_path: Path) -> PreferencesRepository:
    db = Database(tmp_path / "u.db")
    db.initialize()
    return PreferencesRepository(db)


def test_budget_spend_and_reset(prefs: PreferencesRepository) -> None:
    clock = _Clock(DAY)
    budget = TokenBudget(prefs, lambda: 300_000, clock)
    assert budget.remaining() == 300_000
    budget.spend(1000)
    assert budget.remaining() == 299_000
    assert not budget.exhausted()
    clock.day = DAY + timedelta(days=1)
    assert budget.remaining() == 300_000  # new local date resets
    budget.spend(10)
    assert budget.remaining() == 299_990
    assert prefs.get_all()[PREF_KEY] == {"date": "2026-12-02", "tokens": 10}


def test_budget_used_today_is_independent_of_the_limit(prefs: PreferencesRepository) -> None:
    clock = _Clock(DAY)
    budget = TokenBudget(prefs, lambda: 10_000, clock)
    assert budget.used_today() == 0
    budget.spend(12_000)  # past the limit: "used" is what was spent, "remaining" stays 0
    assert budget.used_today() == 12_000 and budget.remaining() == 0
    clock.day = DAY + timedelta(days=1)
    assert budget.used_today() == 0


def test_budget_blocks_after_limit(prefs: PreferencesRepository) -> None:
    budget = TokenBudget(prefs, lambda: 10_000, _Clock(DAY))
    budget.spend(9_999)
    assert not budget.exhausted()
    budget.spend(5_000)  # overshoot is allowed once, then it blocks
    assert budget.exhausted()
    assert budget.remaining() == 0  # never negative
    budget.spend(-50)  # ignore nonsense
    budget.spend(0)
    assert budget.exhausted()


def test_budget_follows_a_changed_limit(prefs: PreferencesRepository) -> None:
    limit = [10_000]
    budget = TokenBudget(prefs, lambda: limit[0], _Clock(DAY))
    budget.spend(10_000)
    assert budget.exhausted()
    limit[0] = 20_000
    assert budget.remaining() == 10_000


def test_budget_persists_across_instances(prefs: PreferencesRepository) -> None:
    TokenBudget(prefs, lambda: 300_000, _Clock(DAY)).spend(1234)
    again = TokenBudget(prefs, lambda: 300_000, _Clock(DAY))
    assert again.remaining() == 300_000 - 1234


def test_budget_survives_garbage_in_preferences(prefs: PreferencesRepository) -> None:
    for junk in ("oops", {"date": "not-a-date", "tokens": 5}, {"date": "2026-12-01", "tokens": "x"}, None):
        prefs.set_many({PREF_KEY: junk})
        budget = TokenBudget(prefs, lambda: 1000, _Clock(DAY))
        assert budget.remaining() == 1000
        budget.spend(100)
        assert budget.remaining() == 900
