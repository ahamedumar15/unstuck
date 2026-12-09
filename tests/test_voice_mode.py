"""Voice mode (hands-free, ChatGPT-style) in the chat popup, with fake Live / microphone / speaker."""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from pydantic import SecretStr

from app.config import AIProvider, Language
from app.core.orchestrator import AppContext
from app.ui.components.action_card import CardState
from app.ui.components.voice_orb import OrbState, VoiceOrb
from app.voice.models import VoiceError
from tests.fakes_voice_mode import install
from tests.test_ui import (  # noqa: F401  (window is a fixture)
    _assistant,
    _closable_teams,
    _messages,
    _sustain_cpu,
    _wait_action_preview,
    _wait_diagnosis,
    window,
)

pytestmark = pytest.mark.gui


def allow_voice_mode(ctx: AppContext, *, enabled: bool = True, online: bool = True) -> None:
    """Online with a (fake) key and the switch on. The AI provider stays rules-only: nothing is sent anywhere."""
    ctx.settings = ctx.settings.model_copy(update={
        "offline_mode": not online, "gemini_api_key": SecretStr("k" * 39), "gemini_voice_mode_enabled": enabled,
        "ai_provider": AIProvider.RULES})


@pytest.fixture
def vm(qtbot, window, ctx: AppContext):  # noqa: ANN001, ANN201, F811
    """The popup's voice mode, ready to start, with fake engines."""
    allow_voice_mode(ctx)
    popup = window.shell.popup
    popup.set_pinned(False)
    window.shell.open_chat()
    popup.services.alert_active = lambda: True  # no greeting: most tests are about the conversation, not the hello
    made = install(popup)
    popup.made = made  # type: ignore[attr-defined]
    return popup.voice_mode


def start(qtbot, vm) -> object:  # noqa: ANN001
    """Open voice mode and wait until it is connected and listening."""
    vm.start()
    qtbot.waitUntil(lambda: vm.state is OrbState.LISTENING, timeout=3000)
    return vm.session


# ---------------------------------------------------------------- availability
def test_the_mic_explains_why_voice_mode_cannot_start_offline_or_without_a_key(qtbot, window) -> None:  # noqa: F811
    popup = window.shell.popup
    window.shell.open_chat()
    install(popup)
    popup.assistant.mic_button.click()  # test contexts are offline, with no key
    assert not popup.voice_mode.active and not popup.voice_panel.isVisibleTo(popup)
    assert "API key and offline mode" in popup.toast.text()


def _ask_with_voice_mode_off(qtbot, window, ctx):  # noqa: ANN001, ANN202
    allow_voice_mode(ctx, enabled=False)
    popup = window.shell.popup
    window.shell.open_chat()
    popup.made = install(popup)  # type: ignore[attr-defined]
    popup.assistant.mic_button.click()
    return popup


def test_the_mic_asks_before_turning_voice_mode_on(qtbot, window, ctx: AppContext) -> None:  # noqa: F811
    popup = _ask_with_voice_mode_off(qtbot, window, ctx)
    panel = popup.voice_panel
    assert not popup.voice_mode.active and panel.isVisibleTo(popup) and panel.consent.isVisibleTo(panel)
    assert panel.status_label.text() == "Turn on Voice mode?" and "Google Gemini" in panel.hint_label.text()
    assert "your name" in panel.hint_label.text()  # PR 7 review: the greeting sends the name too, so the question says so
    assert not panel.controls.isVisibleTo(panel)  # nothing to mute yet: just the question
    assert not ctx.settings.gemini_voice_mode_enabled and not popup.made.sessions  # nothing is sent until it is accepted


def test_accepting_turns_the_setting_on_and_starts_listening(qtbot, window, ctx: AppContext) -> None:  # noqa: F811
    popup = _ask_with_voice_mode_off(qtbot, window, ctx)
    popup.voice_panel.consent_yes.click()
    qtbot.waitUntil(lambda: popup.voice_mode.state is OrbState.LISTENING, timeout=3000)
    assert ctx.settings.gemini_voice_mode_enabled and ctx.repos.preferences.get_all()["gemini_voice_mode_enabled"]
    assert ctx.settings.voice_name_consent  # the question it accepted said the name is sent too
    assert popup.voice_mode.active and not popup.voice_panel.consent.isVisibleTo(popup.voice_panel)
    assert popup.voice_panel.controls.isVisibleTo(popup.voice_panel)


def test_declining_changes_nothing(qtbot, window, ctx: AppContext) -> None:  # noqa: F811
    popup = _ask_with_voice_mode_off(qtbot, window, ctx)
    popup.voice_panel.consent_no.click()
    assert not popup.voice_panel.isVisibleTo(popup) and not popup.voice_mode.active
    assert not ctx.settings.gemini_voice_mode_enabled and not popup.made.sessions


def test_hiding_the_popup_closes_an_unanswered_question(qtbot, window, ctx: AppContext) -> None:  # noqa: F811
    popup = _ask_with_voice_mode_off(qtbot, window, ctx)
    popup.hide()
    assert not popup.voice_panel.isVisibleTo(popup) and not popup.voice_panel.consent.isVisibleTo(popup.voice_panel)


def test_every_voice_mode_notice_says_the_name_is_sent_too(qtbot, window, ctx: AppContext) -> None:  # noqa: F811
    from pathlib import Path

    allow_voice_mode(ctx, enabled=False)
    assert "your name" in window.shell.popup.voice_mode.unavailable_reason()  # the toast when the switch is off
    source = (Path(__file__).parents[1] / "app" / "ui" / "pages" / "settings_page.py").read_text(encoding="utf-8")
    assert "your name" in source[source.index("Voice mode, hands-free"):]  # the Settings description


def test_voice_mode_is_off_by_default_and_a_user_setting() -> None:
    from app.config import USER_EDITABLE_FIELDS, load_settings

    assert "gemini_voice_mode_enabled" in USER_EDITABLE_FIELDS
    assert not load_settings({"UNSTUCK_DATA_DIR": "x"}).gemini_voice_mode_enabled
    assert load_settings({"UNSTUCK_DATA_DIR": "x", "GEMINI_VOICE_MODE_ENABLED": "true"}).gemini_voice_mode_enabled


def test_the_settings_switch_saves(qtbot, ctx: AppContext) -> None:
    from app.ui.pages.settings_page import SettingsPage
    from app.ui.services import UiServices

    page = SettingsPage(UiServices(ctx=ctx, navigate=lambda k: None, notify=lambda t: None))
    qtbot.addWidget(page)
    page.refresh()
    assert not page.voice_mode_toggle.isChecked()
    page.voice_mode_toggle.setChecked(True)
    qtbot.mouseClick(page.save_button, Qt.MouseButton.LeftButton)
    assert ctx.settings.gemini_voice_mode_enabled and ctx.repos.preferences.get_all()["gemini_voice_mode_enabled"]
    assert ctx.settings.voice_name_consent  # turned on under the description that says the name is sent too


def test_saving_settings_with_voice_mode_already_on_does_not_agree_to_the_name(qtbot, ctx: AppContext) -> None:
    """PR 7 review: someone who turned Voice mode on before the name was mentioned agreed to their voice only."""
    from app.ui.pages.settings_page import SettingsPage
    from app.ui.services import UiServices

    allow_voice_mode(ctx)  # on from before, under the old wording
    page = SettingsPage(UiServices(ctx=ctx, navigate=lambda k: None, notify=lambda t: None))
    qtbot.addWidget(page)
    page.refresh()
    assert page.voice_mode_toggle.isChecked()
    assert "voice_name_consent" not in page.changes()  # saving other settings never agrees on their behalf


# ---------------------------------------------------------------- starting and listening
def test_the_text_boxs_mic_and_ctrl_m_open_voice_mode_not_whisper(qtbot, window, vm, fake_voice) -> None:  # noqa: ANN001, F811
    popup = window.shell.popup
    mic = popup.assistant.mic_button
    assert mic.accessibleName() == "Voice mode" and "Voice mode" in mic.toolTip()
    assert not hasattr(popup, "voice_button")  # no separate header button any more
    popup.assistant.voice.toggle()  # what Ctrl+M triggers
    qtbot.waitUntil(lambda: vm.state is OrbState.LISTENING, timeout=3000)
    assert vm.active  # and there is no other voice input to start


def test_starting_opens_the_panel_listens_and_keeps_the_chat_visible(qtbot, window, vm) -> None:  # noqa: ANN001, F811
    popup = window.shell.popup
    session = start(qtbot, vm)
    assert popup.voice_panel.isVisibleTo(popup)
    assert popup.pinned  # clicking another window must not hide it mid-conversation
    assert popup.assistant.isVisibleTo(popup) and not popup.assistant.composer_frame.isVisibleTo(popup.assistant)
    assert not popup.assistant.mic_button.isVisibleTo(popup.assistant)  # push-to-talk steps aside
    assert popup.made.player.warmed and popup.made.recorder.started and session.model == "fake-live"
    assert popup.voice_panel.status_label.text() == "Listening in English…"


@pytest.mark.parametrize(("language", "code", "name"), [(Language.ENGLISH, "en", "English"),
                                                         (Language.SINHALA, "si", "Sinhala"),
                                                         (Language.TAMIL, "ta", "Tamil")])
def test_voice_mode_listens_in_the_language_chosen_in_the_menu(qtbot, window, vm, language, code, name) -> None:  # noqa: ANN001, F811
    window.shell.popup.assistant.set_language(language)
    session = start(qtbot, vm)
    assert session.language == code and window.shell.popup.voice_panel.status_label.text() == f"Listening in {name}…"


def test_a_spoken_sinhala_turn_gets_a_sinhala_voice_message_and_reply(  # noqa: ANN001
        qtbot, window, ctx: AppContext, fake_backend, vm) -> None:  # noqa: F811
    _sustain_cpu(ctx, fake_backend)
    page = _assistant(window)
    page.set_language(Language.SINHALA)
    session = start(qtbot, vm)
    session.hear("මගේ පරිගණකය ගොඩක් slow")
    _wait_diagnosis(qtbot, page)
    user, ack = _messages(page)[0], _messages(page)[1]
    assert user.spoken and user.text_label.text() == "හඬ පණිවිඩය"  # "Voice message", in Sinhala
    assert session.said[0] == ack.text_label.text() == "මම ඔබගේ උපාංගයේ ක්‍රියාකාරිත්වය පරීක්ෂා කරන්නම්."
    assert session.said[-1].startswith("විය හැකි හේතුව")  # the short spoken answer is in Sinhala too


def test_changing_the_language_in_the_menu_reconnects_voice_mode(qtbot, window, vm) -> None:  # noqa: ANN001, F811
    popup = window.shell.popup
    first = start(qtbot, vm)
    old_recorder = vm.recorder
    assert first.language == "en"
    popup.assistant.set_language(Language.SINHALA)
    vm._tick()  # noqa: SLF001
    assert first.closed and old_recorder.cancelled  # the old session and microphone are let go
    qtbot.waitUntil(lambda: vm.state is OrbState.LISTENING and vm.session is not first, timeout=3000)
    assert vm.session.language == "si" and len(popup.made.sessions) == 2
    assert popup.voice_panel.status_label.text() == "Listening in Sinhala…"


def test_a_reply_while_still_connecting_stays_on_screen_instead_of_being_lost(qtbot, vm) -> None:  # noqa: ANN001
    vm.start()  # connecting, not connected yet
    assert vm.say("Too early.") is False and vm.session is not None and not vm.session.said
    qtbot.waitUntil(lambda: vm.state is OrbState.LISTENING, timeout=3000)
    assert vm.say("Now it is connected.") is True and vm.session.said == ["Now it is connected."]


def test_the_microphone_is_streamed_only_while_listening(qtbot, vm) -> None:  # noqa: ANN001
    session = start(qtbot, vm)
    recorder = vm.recorder
    recorder.emit(b"hello")
    assert session.audio == [b"hello"]
    session.hear("My laptop is very slow")  # now Unstuck is thinking: it must not hear itself or the room
    assert vm.state is OrbState.PROCESSING
    recorder.emit(b"ignored")
    assert session.audio == [b"hello"]


def test_a_spoken_turn_is_a_voice_message_that_is_diagnosed_and_answered_aloud(  # noqa: ANN001
        qtbot, window, ctx: AppContext, fake_backend, vm) -> None:  # noqa: F811
    _closable_teams(fake_backend)
    _sustain_cpu(ctx, fake_backend)
    page = _assistant(window)
    session = start(qtbot, vm)
    session.hear("My laptop is very slow")
    card = _wait_diagnosis(qtbot, page)
    user, ack = _messages(page)[0], _messages(page)[1]
    assert user.spoken and user.text_label.text() == "Voice message"  # the words are not shown
    assert "My laptop is very slow" not in "".join(m.text_label.text() for m in _messages(page))
    assert ack.text_label.text().startswith("I'll check")
    assert session.said[0] == ack.text_label.text()  # the same words are spoken
    assert session.said[-1].startswith("The likely cause is") and "Approve" in session.said[-1]
    assert card.diagnosis.issue_category.value == "high_cpu"
    [activity] = ctx.repos.sessions.recent_activity()
    assert activity.title == "My laptop is very slow"  # history keeps the words, like typed text
    # Unstuck is speaking: the orb says so, and the microphone stays closed until it has finished.
    vm._tick()  # noqa: SLF001
    assert vm.state is OrbState.SPEAKING
    vm.recorder.emit(b"echo")
    assert b"echo" not in session.audio
    session.finish_speaking()
    for _ in range(3):
        vm._tick()  # noqa: SLF001
    assert vm.state is OrbState.LISTENING
    vm.recorder.emit(b"next turn")
    assert session.audio[-1] == b"next turn"


@pytest.mark.parametrize(("language", "expected"), [
    (Language.ENGLISH, "I'm still checking your last problem. Please try again in a moment."),
    (Language.SINHALA, "මම ඔබගේ පෙර ගැටලුව තවමත් පරීක්ෂා කරමින් සිටිමි. කරුණාකර මොහොතකින් නැවත උත්සාහ කරන්න."),
    (Language.TAMIL, "உங்கள் முந்தைய பிரச்சனையை இன்னும் சரிபார்த்துக்கொண்டிருக்கிறேன். சிறிது நேரத்தில் மீண்டும் முயற்சிக்கவும்."),
])
def test_speech_while_a_problem_is_being_checked_is_answered_not_dropped(  # noqa: ANN001
        qtbot, window, ctx: AppContext, fake_backend, vm, language, expected) -> None:  # noqa: F811
    _sustain_cpu(ctx, fake_backend)
    page = _assistant(window)
    page.set_language(language)
    session = start(qtbot, vm)
    session.hear("My laptop is very slow")
    assert page.busy  # the diagnosis is running
    session.hear("Hello? Are you there?")  # spoken over it
    assert session.said[-1] == expected  # said aloud...
    assert any(m.text_label.text() == expected for m in _messages(page))  # ...and written in the chat
    _wait_diagnosis(qtbot, page)
    assert len([m for m in _messages(page) if m.spoken]) == 1  # the overlapping words were not sent as a message


def test_a_late_transcript_while_speaking_is_answered_too(qtbot, vm) -> None:  # noqa: ANN001
    session = start(qtbot, vm)
    session.say("Talking.")
    vm._tick()  # noqa: SLF001
    assert vm.state is OrbState.SPEAKING
    session.hear("Excuse me")
    assert session.said[-1].startswith("I'm still checking")


def test_replies_to_typed_messages_are_spoken_too_in_voice_mode(qtbot, window, vm) -> None:  # noqa: ANN001, F811
    popup = window.shell.popup
    session = start(qtbot, vm)
    popup.voice_panel.keyboard_button.click()
    assert popup.assistant.composer_frame.isVisibleTo(popup.assistant)  # the keyboard toggle shows the text box
    popup.assistant.send("hello")
    assert session.said and session.said[-1].startswith("Hi! I'm Unstuck")  # the greeting reply is spoken


def test_voice_never_approves_a_fix(qtbot, window, ctx: AppContext, fake_backend, vm) -> None:  # noqa: ANN001, F811
    _closable_teams(fake_backend)
    _sustain_cpu(ctx, fake_backend)
    page = _assistant(window)
    session = start(qtbot, vm)
    session.hear("My laptop is very slow")
    _wait_diagnosis(qtbot, page)
    [fix] = _wait_action_preview(qtbot, page)
    for _ in range(3):
        session.finish_speaking()
        vm._tick()  # noqa: SLF001
    session.hear("Fix it")
    qtbot.waitUntil(lambda: _messages(page)[-1].text_label.text().startswith("Here is the fix I suggest"))
    session.hear("Yes, approve it, go ahead")
    qtbot.wait(100)
    assert fix.state is CardState.PREVIEW  # only the APPROVE FIX button runs it
    assert ctx.monitoring._real_ops.calls == []  # noqa: SLF001
    assert "action.approved" not in {e.event_type for e in ctx.audit.list_recent(50)}


# ---------------------------------------------------------------- greeting
def _greeting_for(ctx: AppContext, window, vm, name: str, language: Language,  # noqa: ANN001, F811
                  *, name_consent: bool = True) -> None:
    ctx.settings = ctx.settings.model_copy(update={"user_name": name, "voice_name_consent": name_consent})
    window.shell.popup.assistant.set_language(language)
    vm.services.alert_active = lambda: False  # a calm laptop: Voice mode greets


@pytest.mark.parametrize(("language", "expected"), [
    (Language.ENGLISH, "Hi Umar! How can I help you today?"),
    (Language.SINHALA, "ආයුබෝවන් Umar! අද මම ඔබට උදව් කරන්නේ කෙසේද?"),
    (Language.TAMIL, "வணக்கம் Umar! இன்று நான் உங்களுக்கு எப்படி உதவலாம்?"),
])
def test_voice_mode_greets_the_user_by_name_in_the_chat_language(qtbot, window, ctx: AppContext, vm, language, expected) -> None:  # noqa: ANN001, F811
    _greeting_for(ctx, window, vm, "Umar", language)
    vm.start()
    qtbot.waitUntil(lambda: bool(vm.session and vm.session.said), timeout=3000)  # as soon as it is connected
    assert vm.session.said == [expected]


def test_voice_mode_greets_without_a_name_when_none_is_set(qtbot, window, ctx: AppContext, vm) -> None:  # noqa: ANN001, F811
    _greeting_for(ctx, window, vm, "", Language.ENGLISH)
    vm.start()
    qtbot.waitUntil(lambda: bool(vm.session and vm.session.said), timeout=3000)
    assert vm.session.said == ["Hi! How can I help you today?"]


def test_voice_mode_leaves_the_name_out_for_someone_who_agreed_before_it_was_mentioned(qtbot, window, ctx: AppContext, vm) -> None:  # noqa: ANN001, F811
    """PR 7 review: Voice mode turned on under the old wording ("your voice") never sends the name."""
    _greeting_for(ctx, window, vm, "Umar", Language.ENGLISH, name_consent=False)
    vm.start()
    qtbot.waitUntil(lambda: bool(vm.session and vm.session.said), timeout=3000)
    assert vm.session.said == ["Hi! How can I help you today?"]


def test_the_name_hint_says_voice_mode_sends_the_name_in_every_language() -> None:
    """PR 7 review: the hint opened with "Your name stays on this laptop" and then said Gemini speaks it."""
    from app.i18n import t

    for language in ("en", "si", "ta"):
        assert "Google Gemini" in t("greet.ask_name_hint", language)
    assert t("greet.ask_name_hint", "en").startswith("Your name is only used to greet you.")


def test_voice_mode_does_not_greet_while_a_red_alert_is_active(qtbot, window, ctx: AppContext, vm) -> None:  # noqa: ANN001, F811
    _greeting_for(ctx, window, vm, "Umar", Language.ENGLISH)
    vm.services.alert_active = lambda: True
    session = start(qtbot, vm)
    qtbot.wait(300)
    assert session.said == []


def test_a_reconnect_after_a_language_change_does_not_greet_again(qtbot, window, ctx: AppContext, vm) -> None:  # noqa: ANN001, F811
    _greeting_for(ctx, window, vm, "Umar", Language.ENGLISH)
    vm.start()
    qtbot.waitUntil(lambda: bool(vm.session and vm.session.said), timeout=3000)
    window.shell.popup.assistant.set_language(Language.SINHALA)  # reconnects in Sinhala
    qtbot.waitUntil(lambda: len(window.shell.popup.made.sessions) == 2 and vm._ready, timeout=3000)  # noqa: SLF001
    qtbot.wait(300)
    first, second = window.shell.popup.made.sessions
    assert len(first.said) == 1 and second.said == []


def test_the_greeting_is_skipped_if_a_red_alert_starts_while_voice_mode_is_connecting(qtbot, window, ctx: AppContext, vm) -> None:  # noqa: ANN001, F811
    """Third review of PR 7: whether to greet was decided once, when Voice mode opened."""
    _greeting_for(ctx, window, vm, "Umar", Language.ENGLISH)
    vm.start()  # connecting: no events have run yet
    vm.services.alert_active = lambda: True  # the alert fires before it connects
    qtbot.waitUntil(lambda: vm._ready, timeout=3000)  # noqa: SLF001
    qtbot.wait(300)
    assert vm.session.said == []


def test_a_failed_first_connection_does_not_greet_when_the_retry_connects(qtbot, window, ctx: AppContext) -> None:  # noqa: ANN001, F811
    allow_voice_mode(ctx)
    ctx.settings = ctx.settings.model_copy(update={"user_name": "Umar"})
    popup = window.shell.popup
    window.shell.open_chat()
    made = install(popup, start_error=VoiceError("live_unavailable", "this key has no access to Gemini Live"))
    vm = popup.voice_mode
    vm.services.alert_active = lambda: False  # calm: the first connection would have greeted
    vm.start()
    qtbot.waitUntil(lambda: vm.state is OrbState.ERROR, timeout=3000)
    vm.panel.orb.clicked.emit()  # tap to reconnect
    qtbot.waitUntil(lambda: vm._ready, timeout=3000)  # noqa: SLF001
    qtbot.wait(300)
    assert len(made.sessions) == 2 and made.sessions[1].said == []


def test_the_greeting_hides_an_app_name_saved_as_the_users_name(qtbot, window, ctx: AppContext, vm) -> None:  # noqa: ANN001, F811
    """Every spoken reply goes through the app-name filter for the cloud voice; the greeting must too."""
    _greeting_for(ctx, window, vm, "setup.exe", Language.ENGLISH)
    vm.start()
    qtbot.waitUntil(lambda: bool(vm.session and vm.session.said), timeout=3000)
    assert "setup.exe" not in vm.session.said[0]


# ---------------------------------------------------------------- controls
def test_interrupt_stops_the_voice_and_clears_what_was_queued(qtbot, vm) -> None:  # noqa: ANN001
    session = start(qtbot, vm)
    player = vm.player
    session.say("A long answer.")
    player.busy = True
    vm._tick()  # noqa: SLF001
    assert vm.state is OrbState.SPEAKING and vm.panel.interrupt_button.isEnabled()
    vm.panel.interrupt_button.click()
    assert player.stopped == 1 and session.cancelled == 1 and vm.state is OrbState.INTERRUPTED
    vm._interrupted_until = 0  # noqa: SLF001
    vm._tick()  # noqa: SLF001
    assert vm.state is OrbState.LISTENING


def test_tapping_the_orb_or_pressing_space_interrupts(qtbot, vm) -> None:  # noqa: ANN001
    session = start(qtbot, vm)
    session.say("Talking.")
    vm._tick()  # noqa: SLF001
    QTest.keyClick(vm.panel.orb, Qt.Key.Key_Space)
    assert session.cancelled == 1 and vm.state is OrbState.INTERRUPTED
    vm._interrupted_until = 0  # noqa: SLF001
    vm._tick()  # noqa: SLF001
    QTest.keyClick(vm.panel.orb, Qt.Key.Key_Space)  # nothing is being said: nothing to interrupt
    assert session.cancelled == 1


def test_interrupt_does_nothing_while_listening(qtbot, vm) -> None:  # noqa: ANN001
    session = start(qtbot, vm)
    vm.interrupt()
    assert session.cancelled == 0 and vm.state is OrbState.LISTENING and not vm.panel.interrupt_button.isEnabled()


def test_mute_really_closes_the_microphone_and_unmute_reopens_it(qtbot, vm) -> None:  # noqa: ANN001
    start(qtbot, vm)
    first = vm.recorder
    vm.panel.mute_button.click()
    assert first.cancelled and vm.recorder is None and vm.state is OrbState.MUTED
    vm._tick()  # noqa: SLF001
    assert vm.state is OrbState.MUTED and vm.panel.status_label.text() == "Muted"
    vm.panel.mute_button.click()
    assert vm.recorder is not first and vm.recorder.started and vm.state is OrbState.LISTENING


def test_muting_and_unmuting_while_still_connecting_never_leaves_two_microphones_open(qtbot, window, vm) -> None:  # noqa: ANN001, F811
    """Second review: unmuting before the session had connected opened a recorder, then connecting opened another and
    forgot the first, which kept recording for up to 4 hours."""
    made = window.shell.popup.made
    vm.start()  # connecting: no events have run yet
    vm.panel.mute_button.click()
    vm.panel.mute_button.click()  # unmute
    assert made.recorders == []  # not connected yet: nothing may record
    qtbot.waitUntil(lambda: vm._ready, timeout=3000)  # noqa: SLF001
    assert [r for r in made.recorders if r.started] == [vm.recorder]  # exactly one is recording
    assert vm.state is OrbState.LISTENING


def test_ending_closes_everything_and_restores_the_chat(qtbot, window, vm) -> None:  # noqa: ANN001, F811
    popup = window.shell.popup
    popup.assistant.set_language(Language.TAMIL)
    popup.set_pinned(False)
    start(qtbot, vm)
    session, recorder, player = vm.session, vm.recorder, vm.player
    assert popup.assistant.language is Language.TAMIL  # Voice mode follows the chat's language, never changes it
    popup.voice_panel.end_button.click()
    assert not vm.active and session.closed and recorder.cancelled and player.closed
    assert not popup.voice_panel.isVisibleTo(popup)
    assert popup.assistant.composer_frame.isVisibleTo(popup.assistant) and popup.assistant.mic_button.isVisibleTo(
        popup.assistant)
    assert popup.assistant.voice.live_say is None
    assert popup.assistant.language is Language.TAMIL and not popup.pinned  # the pin is put back as it was


def test_hiding_the_popup_ends_voice_mode_so_the_microphone_never_stays_open(qtbot, window, vm) -> None:  # noqa: ANN001, F811
    start(qtbot, vm)
    session, recorder = vm.session, vm.recorder
    window.shell.popup.hide()
    assert not vm.active and recorder.cancelled and session.closed


def test_switching_the_setting_off_or_going_offline_ends_it(qtbot, ctx: AppContext, vm) -> None:  # noqa: ANN001
    start(qtbot, vm)
    allow_voice_mode(ctx, online=False)  # offline mode switched on while it was open
    vm._tick()  # noqa: SLF001
    assert not vm.active and vm.session is None


# ---------------------------------------------------------------- failures
def test_a_connection_failure_is_explained_and_a_tap_tries_again(qtbot, window, ctx: AppContext) -> None:  # noqa: ANN001, F811
    allow_voice_mode(ctx)
    popup = window.shell.popup
    window.shell.open_chat()
    made = install(popup, start_error=VoiceError("live_unavailable", "this key has no access to Gemini Live"))
    vm = popup.voice_mode
    vm.start()
    qtbot.waitUntil(lambda: vm.state is OrbState.ERROR, timeout=3000)
    assert "no access to Gemini Live" in vm.panel.hint_label.text() and "Tap the orb" in vm.panel.hint_label.text()
    assert made.recorders == [] and vm.active  # never opened the microphone
    vm.panel.orb.clicked.emit()  # tap to reconnect: the second attempt works
    qtbot.waitUntil(lambda: vm.state is OrbState.LISTENING, timeout=3000)
    assert len(made.sessions) == 2 and made.recorder.started


def test_a_blocked_microphone_is_explained(qtbot, window, ctx: AppContext) -> None:  # noqa: ANN001, F811
    allow_voice_mode(ctx)
    popup = window.shell.popup
    window.shell.open_chat()
    install(popup, mic_error=VoiceError("mic_permission", "blocked"))
    vm = popup.voice_mode
    vm.start()
    qtbot.waitUntil(lambda: vm.state is OrbState.ERROR, timeout=3000)
    assert "microphone" in vm.panel.hint_label.text().lower()


def test_the_session_dropping_midway_stops_the_microphone_and_offers_a_retry(qtbot, vm) -> None:  # noqa: ANN001
    session = start(qtbot, vm)
    recorder = vm.recorder
    session.drop(VoiceError("live_disconnected", "the Gemini Live session disconnected"))
    qtbot.waitUntil(lambda: vm.state is OrbState.ERROR, timeout=3000)
    assert recorder.cancelled and "disconnected" in vm.panel.hint_label.text()
    assert vm.say("late reply") is False  # replies fall back to text on screen


def test_speech_that_never_finishes_is_treated_as_a_stalled_session(qtbot, vm) -> None:  # noqa: ANN001
    import app.ui.voice_mode as module

    session = start(qtbot, vm)
    session.say("Stuck.")
    vm._tick()  # noqa: SLF001
    vm._speaking_since -= module.SPEAKING_WATCHDOG_S + 1  # noqa: SLF001
    vm._tick()  # noqa: SLF001
    assert vm.state is OrbState.ERROR and "stopped responding" in vm.panel.hint_label.text()


# ---------------------------------------------------------------- privacy
def test_the_audit_log_records_that_voice_mode_ran_but_never_the_words(
        qtbot, window, ctx: AppContext, fake_backend, vm) -> None:  # noqa: ANN001, F811
    _sustain_cpu(ctx, fake_backend)
    page = _assistant(window)
    session = start(qtbot, vm)
    session.hear("My laptop is very slow")
    _wait_diagnosis(qtbot, page)
    vm.end()
    events = ctx.audit.list_recent(50)
    modes = {e.message: e.details for e in events if e.event_type == "voice.mode"}
    assert set(modes) == {"Voice mode started (Gemini Live)", "Voice mode ended"}
    assert modes["Voice mode started (Gemini Live)"]["local"] is False  # honest: it used the cloud
    assert "very slow" not in str([e.details for e in events if e.event_type.startswith("voice")])


# ---------------------------------------------------------------- the orb
@pytest.mark.parametrize("state", list(OrbState))
def test_the_orb_draws_every_state(qtbot, state: OrbState) -> None:
    orb = VoiceOrb()
    qtbot.addWidget(orb)
    orb.resize(160, 160)
    orb.show()
    orb.set_state(state)
    orb.set_level(3.0)  # out of range: clamped
    for _ in range(5):
        orb.step()
    assert orb.grab().width() == 160 and orb.state is state and orb._level == 1.0  # noqa: SLF001


def test_the_orb_only_animates_while_visible(qtbot) -> None:  # noqa: ANN001
    orb = VoiceOrb()
    qtbot.addWidget(orb)
    assert not orb._timer.isActive()  # noqa: SLF001
    orb.show()
    assert orb._timer.isActive()  # noqa: SLF001
    orb.hide()
    assert not orb._timer.isActive()  # noqa: SLF001


def test_the_orb_clicks_and_is_reachable_by_keyboard(qtbot) -> None:  # noqa: ANN001
    orb = VoiceOrb()
    qtbot.addWidget(orb)
    orb.show()
    clicks = []
    orb.clicked.connect(lambda: clicks.append(1))
    qtbot.mouseClick(orb, Qt.MouseButton.LeftButton)
    QTest.keyClick(orb, Qt.Key.Key_Space)
    QTest.keyClick(orb, Qt.Key.Key_Return)
    assert len(clicks) == 3 and orb.focusPolicy() is Qt.FocusPolicy.StrongFocus and orb.accessibleName()
