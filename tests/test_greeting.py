"""The time-of-day greeting and the user's name: asked once in the chat, editable in Settings, kept local."""

from __future__ import annotations

import json
from datetime import datetime

import pytest
from PySide6.QtCore import Qt

from app.config import Settings
from app.core.errors import ConfigError
from app.core.greeting import MAX_NAME_LENGTH, clean_name, greeting, time_of_day
from app.core.orchestrator import AppContext, _apply_saved_preferences
from app.ui.services import PageKey
from tests.test_ui import window  # noqa: F401 - fixture used by name


def at(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, 3, hour, minute)


# --- greeting (Qt-free) -----------------------------------------------------------------------------------


@pytest.mark.parametrize(("hour", "minute", "part"), [
    (0, 30, "morning"), (11, 59, "morning"), (12, 0, "afternoon"), (17, 59, "afternoon"), (18, 0, "evening"),
    (23, 59, "evening"),
])
def test_time_of_day(hour: int, minute: int, part: str) -> None:
    assert time_of_day(at(hour, minute)) == part


def test_greeting_with_and_without_a_name() -> None:
    assert greeting("", "en", at(9)) == "Good morning"
    assert greeting("Umar", "en", at(14)) == "Good afternoon, Umar"
    assert greeting("  Umar  ", "en", at(20)) == "Good evening, Umar"


@pytest.mark.parametrize("lang", ["si", "ta"])
def test_greeting_is_translated_and_keeps_the_name(lang: str) -> None:
    text = greeting("Umar", lang, at(20))
    assert text.endswith(", Umar") and not text.startswith("Good")
    assert greeting("", lang, at(9)) != "Good morning"


def test_clean_name() -> None:
    assert clean_name("  Umar \t Ahamed\n") == "Umar Ahamed"
    assert clean_name("Umar\x00\x1b[31m") == "Umar [31m"  # control characters never reach the screen
    assert clean_name("x" * 100) == "x" * MAX_NAME_LENGTH
    assert clean_name("ශ්‍රී") == "ශ්‍රී"  # the zero-width joiner Sinhala needs is kept
    assert clean_name("a‮b") == "a b"  # but other formatting characters (bidi overrides) are not
    assert clean_name(None) == "" and clean_name(123) == ""


# --- settings ----------------------------------------------------------------------------------------------


def test_name_is_cleaned_never_rejected(settings: Settings) -> None:
    assert settings.user_name == "" and not settings.name_prompt_done
    assert settings.with_preferences({"user_name": "  Umar  "}).user_name == "Umar"
    assert settings.with_preferences({"user_name": 42}).user_name == ""


def test_a_bad_saved_name_does_not_drop_the_other_preferences(ctx: AppContext) -> None:
    ctx.repos.preferences.set_many({"user_name": ["not", "text"], "network_test_port": 8080})
    applied = _apply_saved_preferences(ctx.base_settings, ctx.repos)
    assert applied.user_name == "" and applied.network_test_port == 8080


def test_name_is_saved_but_never_written_to_the_audit_log(ctx: AppContext) -> None:
    ctx.update_preferences({"user_name": "Umar", "name_prompt_done": True})
    assert ctx.settings.user_name == "Umar"
    assert ctx.repos.preferences.get_all()["user_name"] == "Umar"
    ctx.update_preferences({"user_name": ""})
    with ctx.db.connect() as conn:
        rows = conn.execute("SELECT message, details_json FROM audit_logs WHERE event_type='settings.changed'")
        audit = [(message, json.loads(details)) for message, details in rows]
    assert [d.get("user_name") for _, d in audit] == ["set", "cleared"]
    assert "Umar" not in json.dumps(audit)


def test_name_prompt_done_is_user_editable(ctx: AppContext) -> None:
    ctx.update_preferences({"name_prompt_done": True})
    assert ctx.settings.name_prompt_done
    with pytest.raises(ConfigError):
        ctx.update_preferences({"not_a_setting": True})


# --- UI ----------------------------------------------------------------------------------------------------


def _chat(window):  # noqa: ANN001, ANN202, F811
    return window.shell.popup.assistant


@pytest.mark.gui
def test_chat_asks_for_the_name_once_and_greets_with_it(qtbot, window, ctx: AppContext) -> None:  # noqa: F811
    page = _chat(window)
    assert page.greeting_label.text().startswith("Good ")
    assert "," not in page.greeting_label.text()  # no name yet
    assert page.name_prompt.isVisibleTo(page) and page.name_prompt_title.text() == "What should I call you?"
    assert not page.name_save_button.isEnabled()

    page.name_edit.setText("  Umar ")
    assert page.name_save_button.isEnabled()
    qtbot.mouseClick(page.name_save_button, Qt.MouseButton.LeftButton)

    assert ctx.settings.user_name == "Umar" and ctx.settings.name_prompt_done
    assert page.greeting_label.text().endswith(", Umar")
    assert not page.name_prompt.isVisibleTo(page)
    assert window.pages[PageKey.OVERVIEW].title_label.text().endswith(", Umar")  # the dashboard too

    page.reset_conversation()  # a new conversation: greeted, never asked again
    assert page.greeting_label.text().endswith(", Umar") and not page.name_prompt.isVisibleTo(page)


@pytest.mark.gui
def test_skipping_the_name_never_asks_again(qtbot, window, ctx: AppContext) -> None:  # noqa: F811
    page = _chat(window)
    qtbot.mouseClick(page.name_skip_button, Qt.MouseButton.LeftButton)
    assert ctx.settings.name_prompt_done and ctx.settings.user_name == ""
    assert not page.name_prompt.isVisibleTo(page)
    assert "," not in page.greeting_label.text()
    page.reset_conversation()
    assert not page.name_prompt.isVisibleTo(page)


@pytest.mark.gui
def test_greeting_follows_the_chat_language(qtbot, window, ctx: AppContext) -> None:  # noqa: F811
    from app.config import Language

    ctx.update_preferences({"user_name": "Umar", "name_prompt_done": True})
    page = _chat(window)
    page.set_language(Language.TAMIL)
    assert page.greeting_label.text().endswith(", Umar") and not page.greeting_label.text().startswith("Good")
    assert page.name_prompt_title.text() == "உங்களை நான் எப்படி அழைக்கட்டும்?"


@pytest.mark.gui
def test_name_can_be_set_and_cleared_in_settings(qtbot, window, ctx: AppContext) -> None:  # noqa: F811
    window.navigate(PageKey.SETTINGS)
    page = window.pages[PageKey.SETTINGS]
    page.user_name_edit.setText("Umar")
    assert page.save_button.isEnabled()
    qtbot.mouseClick(page.save_button, Qt.MouseButton.LeftButton)
    assert ctx.settings.user_name == "Umar" and ctx.settings.name_prompt_done  # the chat won't ask any more
    assert window.pages[PageKey.OVERVIEW].title_label.text().endswith(", Umar")
    window.shell.open_chat()  # the popup refreshes whenever it opens (and on every settings change once started)
    assert _chat(window).greeting_label.text().endswith(", Umar")

    page.user_name_edit.setText("")
    qtbot.mouseClick(page.save_button, Qt.MouseButton.LeftButton)
    assert ctx.settings.user_name == "" and ctx.settings.name_prompt_done  # cleared: greeted without, not asked
    window.shell.open_chat()
    assert "," not in _chat(window).greeting_label.text()
    assert not _chat(window).name_prompt.isVisibleTo(_chat(window))
