"""UI behaviour tests (offscreen Qt)."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QWidget

from app.core.models import (
    HealthCheckResult,
    HealthState,
    Ticket,
    TicketSeverity,
    VerificationVerdict,
    utc_now,
)
from app.core.orchestrator import AppContext
from app.ui.components.badges import DemoBadge
from app.ui.components.action_card import CardState
from app.ui.components.chat import MessageRow, Sender
from app.ui.components.diagnosis_card import DiagnosisCard
from app.diagnosis.schema import DiagnosisSource, IssueCategory
from app.ui.components.sidebar import NAV_ITEMS
from app.ui.services import PageKey

pytestmark = pytest.mark.gui


@pytest.fixture
def window(qtbot, ctx: AppContext, monkeypatch: pytest.MonkeyPatch) -> Iterator:
    from app.ui.shell import AppShell
    ctx.start_monitoring()
    ctx.engine.min_sampling_s = 0  # mocked monitoring has no time history to wait for
    ctx.engine.evidence_wait_s = 0  # mocked live data (FakeBackend), collected synchronously
    # The dashboard is built by the shell (the assistant lives in its popup). start() is not called:
    # tests never show the launcher or tray, and never stop the real event loop.
    shell = AppShell(ctx, quit_app=lambda: None, tray_available=False)
    win = shell.dashboard
    win.shell = shell  # type: ignore[attr-defined]
    win.live_timer.stop()  # tests drive updates explicitly
    qtbot.addWidget(win)
    qtbot.addWidget(shell.popup)
    qtbot.addWidget(shell.launcher)
    win.resize(1280, 820)
    win.show()
    qtbot.waitExposed(win)
    yield win


def _visible_demo_badges(win) -> list[DemoBadge]:  # noqa: ANN001
    page = win.stack.currentWidget()
    return [b for b in page.findChildren(DemoBadge) if b.isVisibleTo(page)]


# --- navigation & layout -----------------------------------------------------------------


def test_all_pages_render_and_sidebar_navigates(qtbot, window) -> None:
    assert len(NAV_ITEMS) == 6  # the assistant is the chat popup, not a page
    assert PageKey.ASSISTANT not in window.pages
    for key, _, _ in NAV_ITEMS:
        qtbot.mouseClick(window.sidebar.buttons[key], Qt.MouseButton.LeftButton)
        assert window.stack.currentWidget() is window.pages[key]
        assert window.sidebar.buttons[key].isChecked()
        assert window.pages[key].isVisible()


def test_footer_settings_shortcut_and_keyboard_shortcuts(qtbot, window) -> None:
    from PySide6.QtGui import QShortcut

    qtbot.mouseClick(window.sidebar.settings_button, Qt.MouseButton.LeftButton)
    assert window.current is PageKey.SETTINGS
    shortcuts = {s.key().toString(): s for s in window.findChildren(QShortcut)}
    shortcuts["Ctrl+2"].activated.emit()
    assert window.current is PageKey.HEALTH
    shortcuts["Ctrl+6"].activated.emit()
    assert window.current is PageKey.SETTINGS


def test_footer_shows_device_and_status(window) -> None:
    import socket

    assert window.sidebar.device_label.text() == (socket.gethostname() or "This device")
    assert window.sidebar.status_label.text()  # Online / Offline / Network unknown


def test_page_transition_removes_effect(qtbot, window) -> None:
    window.navigate(PageKey.HEALTH)
    page = window.pages[PageKey.HEALTH]
    qtbot.waitUntil(lambda: page.graphicsEffect() is None, timeout=2000)


def test_resize_collapses_sidebar_and_reflows(qtbot, window) -> None:
    overview = window.pages[PageKey.OVERVIEW]
    window.resize(1400, 860)
    qtbot.waitUntil(lambda: overview.metric_grid.columns == 4)
    assert not window.sidebar.compact
    window.resize(900, 640)
    qtbot.waitUntil(lambda: window.sidebar.compact)
    qtbot.waitUntil(lambda: overview.metric_grid.columns < 4)
    assert all(not btn.text() for btn in window.sidebar.buttons.values())


@pytest.mark.parametrize("demo", [False, True])
def test_no_horizontal_overflow_at_minimum_size(qtbot, window, ctx: AppContext, demo: bool) -> None:
    ctx.update_preferences({"demo_mode": demo})
    window.resize(window.minimumSize())
    for key in window.pages:
        window.navigate(key, animate=False)
        QApplication.processEvents()
        page = window.pages[key]
        if page.scroll is not None:
            need, have = page.scroll.widget().minimumSizeHint().width(), page.scroll.viewport().width()
        else:
            need, have = page.minimumSizeHint().width(), page.width()
        assert need <= have, f"{key.value} overflows: needs {need}px, has {have}px"


# --- overview ------------------------------------------------------------------------------


def test_overview_shows_live_measurements(window, fake_backend) -> None:
    page = window.pages[PageKey.OVERVIEW]
    assert page.cpu_card.value_label.text() == "37%"
    assert "8 logical cores" in page.cpu_card.caption_label.text()
    assert page.ram_card.value_label.text() == "62%"
    assert page.disk_card.value_label.text() == "40%"
    assert page.network_card.value_label.text() == "Online"
    assert page.process_table.item(0, 0).text() == "Teams.exe"
    assert page.minutes_card.value_label.text() == "—"  # never invented
    assert _visible_demo_badges(window) == []
    assert page.banner_slot.count() == 0  # live data: no disclaimer needed


def test_overview_live_update_tracks_changes(window, ctx: AppContext, fake_backend) -> None:
    page = window.pages[PageKey.OVERVIEW]
    _sustain_cpu(ctx, fake_backend)
    window.live_update()
    assert page.cpu_card.value_label.text() == "96%"
    assert page.status_badge.state is HealthState.ERROR
    assert "CPU usage is 96%" in page.status_reasons.text()


def test_overview_distinguishes_endpoint_failure(window, ctx: AppContext, fake_backend) -> None:
    fake_backend.reachable = {"1.1.1.1": 12.0}  # the internet works, the test endpoint doesn't
    ctx.monitoring.tick()
    window.live_update()
    page = window.pages[PageKey.OVERVIEW]
    assert page.network_card.value_label.text() == "Online"
    assert "test endpoint not answering" in page.network_card.caption_label.text()
    fake_backend.reachable = {}
    ctx.monitoring.tick()
    window.live_update()
    assert page.network_card.value_label.text() == "No internet"


def test_overview_when_monitoring_not_running(window, ctx: AppContext) -> None:
    ctx.monitoring.stop()
    page = window.pages[PageKey.OVERVIEW]
    page.refresh()
    for card in (page.cpu_card, page.ram_card, page.disk_card, page.network_card):
        assert card.value_label.text() == "—"
    assert page.banner_slot.itemAt(0).widget().kind == "warning"


def test_demo_mode_switches_to_labelled_simulation(qtbot, window, ctx: AppContext) -> None:
    window.services.set_demo_mode(True)
    page = window.pages[PageKey.OVERVIEW]
    assert ctx.settings.demo_mode and ctx.repos.preferences.get_all()["demo_mode"] is True
    assert ctx.data_source.is_demo
    for card in (page.cpu_card, page.ram_card, page.disk_card, page.network_card, page.minutes_card):
        assert card.demo_badge.isVisibleTo(page), "every simulated value must carry a DEMO badge"
    assert page.banner_slot.itemAt(0).widget().kind == "demo"
    assert window.sidebar.mode_pill.isVisibleTo(window)
    assert window.toast.isVisible()
    qtbot.mouseClick(page.banner_slot.itemAt(0).widget().action_button, Qt.MouseButton.LeftButton)
    assert not ctx.data_source.is_demo and _visible_demo_badges(window) == []


def test_diagnose_button_opens_assistant(qtbot, window) -> None:
    qtbot.mouseClick(window.pages[PageKey.OVERVIEW].diagnose_button, Qt.MouseButton.LeftButton)
    assert window.shell.popup.isVisible()  # the chat popup, not a dashboard page
    assert window.current is PageKey.OVERVIEW


def test_overview_shows_real_activity(window, ctx: AppContext) -> None:
    ctx.repos.sessions.create("s1", "Outlook frozen")
    page = window.pages[PageKey.OVERVIEW]
    page.refresh()
    texts = {lbl.text() for lbl in page.activity_card.findChildren(type(page.title_label))}
    assert "Outlook frozen" in texts
    assert not page.activity_demo_badge.isVisibleTo(page)


# --- assistant -----------------------------------------------------------------------------


def _assistant(window):  # noqa: ANN001, ANN202
    popup = window.shell.popup
    popup.set_pinned(True)  # offscreen focus changes would otherwise hide an unpinned popup
    window.shell.open_chat()
    return popup.assistant


def _push_to_talk_assistant(window):  # noqa: ANN001, ANN202
    """The popup's mic opens Voice mode; these tests cover the Whisper push-to-talk the page still has."""
    page = _assistant(window)
    page.voice.on_mic = None
    page.voice._style_mic()  # noqa: SLF001
    return page


def _messages(page) -> list[MessageRow]:  # noqa: ANN001
    # Widgets added to a visible layout are shown on the next event-loop pass, and removed
    # ones are deleted later — flush both before inspecting the conversation.
    from PySide6.QtCore import QCoreApplication, QEvent

    QApplication.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    return [w for w in page.column_widget.findChildren(MessageRow) if not w.isHidden()]


def _sustain_cpu(ctx: AppContext, fake_backend, value: float = 96.0, ticks: int = 8) -> None:  # noqa: ANN001
    """Feed several high samples so the evidence window shows *sustained* load, not a spike."""
    fake_backend.cpu = value
    for _ in range(ticks):
        ctx.monitoring.tick()


def _wait_action_preview(qtbot, page) -> list:  # noqa: ANN001
    qtbot.waitUntil(lambda: page.action_cards and all(c.state is CardState.PREVIEW for c in page.action_cards),
                    timeout=5000)
    return page.action_cards


def _wait_diagnosis(qtbot, page, count: int = 1) -> DiagnosisCard:  # noqa: ANN001
    qtbot.waitUntil(lambda: len(page.diagnosis_cards) >= count and not page.busy, timeout=5000)
    return page.diagnosis_cards[count - 1]


def test_assistant_diagnoses_real_measurements_offline(qtbot, window, ctx: AppContext, fake_backend) -> None:
    fake_backend.procs[0] = fake_backend.procs[0].__class__(
        pid=10, name="Teams.exe", cpu_percent=400.0, rss_bytes=900 * 1024**2, memory_percent=5.5)
    _sustain_cpu(ctx, fake_backend)
    page = _assistant(window)
    qtbot.keyClicks(page.input, "My laptop is very slow")
    qtbot.mouseClick(page.send_button, Qt.MouseButton.LeftButton)
    card = _wait_diagnosis(qtbot, page)
    d = card.diagnosis
    assert d.issue_category is IssueCategory.HIGH_CPU and d.source is DiagnosisSource.RULES
    assert card.factor_label.text() == "Teams.exe keeping the processor busy"
    assert "not a confirmed cause" in card.explanation_label.text()
    assert card.confidence_pill.toolTip().startswith("Computed by Unstuck")
    [fix] = _wait_action_preview(qtbot, page)
    assert fix.preview.action_id == "close_app" and fix.preview.title == "Close Teams.exe"
    assert fix.preview.why == card.diagnosis.likely_contributing_factor and fix.preview.consequences
    assert ctx.monitoring._real_ops.calls == []  # noqa: SLF001 — a dry run changes nothing

    # the session is stored with its structured diagnosis
    [activity] = ctx.repos.sessions.recent_activity()
    assert activity.title == "My laptop is very slow"
    events = [e.event_type for e in ctx.audit.list_recent(5)]
    assert "diagnosis.completed" in events and "assistant.message" in events

    qtbot.mouseClick(fix.approve_button, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: fix.state is CardState.DONE, timeout=5000)
    assert fix.result.status.value == "succeeded" and fix.result_label.text() == "Teams.exe closed."
    assert ctx.monitoring._real_ops.calls == [("request_close", 10)]  # noqa: SLF001 — graceful only
    events = [e.event_type for e in ctx.audit.list_recent(10)]
    assert {"action.previewed", "action.approved", "action.executed"} <= set(events)
    [row] = ctx.repos.fixes.list_recent()
    assert row.approved and row.action == "Close Teams.exe" and row.problem == "My laptop is very slow"


def test_assistant_no_issue_is_honest(qtbot, window) -> None:
    page = _assistant(window)
    page.send("My internet keeps disconnecting")
    card = _wait_diagnosis(qtbot, page)
    assert card.diagnosis.issue_category is IssueCategory.NO_ISSUE_DETECTED
    assert page.action_cards == []  # nothing to fix → no fake fix


def test_ai_refinement_updates_card_in_background(qtbot, window, ctx: AppContext, fake_backend) -> None:
    from tests.test_ai import StubProvider

    _sustain_cpu(ctx, fake_backend)
    answer = {
        "issue_category": "high_cpu", "supporting_evidence_ids": ["CPU1"], "recommended_action_id": "",
        "likely_contributing_factor_en": "Several programs appear to keep the processor busy",
        "explanation_en": "CPU averaged 96% while you worked, which can make the laptop feel slow.",
        "likely_contributing_factor_localized": "Several programs keep the processor busy",
        "explanation_localized": "Your processor averaged 96%, which can make the laptop feel slow.",
        "ruled_out_localized": [], "limitations_localized": [],
    }
    ctx.engine._providers = lambda s: [StubProvider("gemini", answer)]  # noqa: SLF001
    page = _assistant(window)
    page.send("slow")
    card = _wait_diagnosis(qtbot, page)
    qtbot.waitUntil(lambda: card.diagnosis.source is DiagnosisSource.GEMINI, timeout=5000)
    assert card.explanation_label.text().startswith("Your processor averaged 96%")
    assert card.source_pill.text() == "Gemini"
    assert "rules" in card.ai_label.text()  # tells the user which parts came from rules
    assert "diagnosis.refined" in [e.event_type for e in ctx.audit.list_recent(5)]


def test_ai_failure_keeps_rule_diagnosis(qtbot, window, ctx: AppContext, fake_backend) -> None:
    from app.ai.base import AIProviderError
    from tests.test_ai import StubProvider

    _sustain_cpu(ctx, fake_backend)
    ctx.engine._providers = lambda s: [StubProvider("gemini", error=AIProviderError("quota"))]  # noqa: SLF001
    page = _assistant(window)
    page.send("slow")
    card = _wait_diagnosis(qtbot, page)
    qtbot.waitUntil(lambda: "not used" in card.ai_label.text(), timeout=5000)
    assert card.diagnosis.source is DiagnosisSource.RULES
    assert card.diagnosis.issue_category is IssueCategory.HIGH_CPU


def test_send_button_state(qtbot, window) -> None:
    page = _assistant(window)
    assert not page.send_button.isEnabled()
    qtbot.keyClicks(page.input, "   ")
    assert not page.send_button.isEnabled()
    qtbot.keyClicks(page.input, "hi")
    assert page.send_button.isEnabled()


def test_enter_sends_shift_enter_newlines(qtbot, window) -> None:
    page = _assistant(window)
    qtbot.keyClicks(page.input, "line one")
    qtbot.keyClick(page.input, Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
    assert "\n" in page.input.toPlainText()
    qtbot.keyClick(page.input, Qt.Key.Key_Return)
    assert page.input.toPlainText() == ""
    assert _messages(page)[0].text_label.text() == "line one"  # trailing newline stripped
    _wait_diagnosis(qtbot, page)


def test_demo_mode_diagnoses_simulation_and_stores_nothing(qtbot, window, ctx: AppContext) -> None:
    from app.demo.simulator import Scenario

    window.services.set_demo_mode(True)
    ctx.engine.min_sampling_s = 0
    ctx.monitoring.scenarios.start(Scenario.LOW_DISK)
    ctx.monitoring.tick()
    page = _assistant(window)
    qtbot.mouseClick(page.suggestion_buttons[1], Qt.MouseButton.LeftButton)  # "running out of disk space"
    card = _wait_diagnosis(qtbot, page)
    assert card.diagnosis.is_simulated and card.diagnosis.issue_category is IssueCategory.LOW_DISK
    [fix] = _wait_action_preview(qtbot, page)
    assert fix.preview.action_id == "clean_temp_files" and fix.preview.simulated
    qtbot.mouseClick(fix.approve_button, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: fix.state is CardState.DONE, timeout=5000)
    assert fix.result.simulated and "Simulated" in fix.result_label.text()
    assert not ctx.monitoring.scenarios.is_active(Scenario.LOW_DISK)  # only the simulation changed
    assert ctx.monitoring._real_ops.calls == []  # noqa: SLF001 — never the real laptop
    assert ctx.repos.fixes.list_recent() == []
    assert ctx.repos.sessions.recent_activity() == []  # simulated sessions are never stored
    QApplication.processEvents()  # newly added widgets are shown on the next event-loop pass
    assert any(b.isVisibleTo(page) for b in card.findChildren(DemoBadge))


def test_thinking_indicator_blocks_double_send(qtbot, window, ctx: AppContext, monkeypatch) -> None:
    import time as _time

    original = ctx.engine.diagnose
    monkeypatch.setattr(ctx.engine, "diagnose", lambda text, lang: (_time.sleep(0.3), original(text, lang))[1])
    page = _assistant(window)
    page.send("slow")
    assert page.busy and page.thinking is not None
    page.send("slow again")
    assert len([m for m in _messages(page) if m.sender is Sender.USER]) == 1
    _wait_diagnosis(qtbot, page)
    assert page.thinking is None


@pytest.mark.parametrize(("lang", "script"), [("si", "[\u0D80-\u0DFF]"), ("ta", "[\u0B80-\u0BFF]")])
def test_diagnosis_in_selected_language(qtbot, window, ctx: AppContext, fake_backend, lang, script) -> None:
    import re

    from app.config import Language

    _sustain_cpu(ctx, fake_backend)
    page = _assistant(window)
    page.language_combo.setCurrentIndex(page.language_combo.findData(Language(lang)))
    page.send("slow")
    card = _wait_diagnosis(qtbot, page)
    assert card.diagnosis.language == lang and card.diagnosis.issue_category is IssueCategory.HIGH_CPU
    assert re.search(script, card.explanation_label.text())
    # no single app is busy enough to close → no safe fix → a localized offer to hand it to IT
    assert card.diagnosis.recommended_action_id == "create_it_ticket" and not page.action_cards
    [offer] = page.ticket_offers
    assert re.search(script, offer.create_button.text()) and re.search(script, offer.text_label.text())


# --- voice (Phase 6): tests use fake engines; they never record or speak on this laptop ----------


def _speak_into_mic(qtbot, page) -> None:  # noqa: ANN001
    """Press the mic, then press it again to stop. The (fake) transcript is sent straight away."""
    from app.voice.models import VoiceState

    qtbot.mouseClick(page.mic_button, Qt.MouseButton.LeftButton)
    assert page.voice_bar.state is VoiceState.LISTENING and page.mic_button.accessibleName() == "Stop recording"
    assert page.voice_bar.isVisibleTo(page)  # recording indicator
    qtbot.mouseClick(page.mic_button, Qt.MouseButton.LeftButton)  # stop
    qtbot.waitUntil(lambda: page.voice_bar.state is not VoiceState.TRANSCRIBING, timeout=5000)


def test_voice_input_english_is_a_spoken_conversation(qtbot, window, ctx: AppContext, fake_backend,
                                                      fake_voice) -> None:
    _closable_teams(fake_backend)
    _sustain_cpu(ctx, fake_backend)
    page = _push_to_talk_assistant(window)
    assert not ctx.settings.voice_speak_replies  # voice in gets voice out even with the toggle off
    _speak_into_mic(qtbot, page)
    card = _wait_diagnosis(qtbot, page)
    user, ack = _messages(page)[0], _messages(page)[1]
    # No review step, and the recognised words are not shown: just a "Voice message" bubble.
    assert user.spoken and user.text_label.text() == "Voice message" and user.caption_label is None
    assert "My laptop" not in user.text_label.text()
    assert ack.text_label.text() == "I'll check your device performance."
    assert card.diagnosis.issue_category is IssueCategory.HIGH_CPU
    assert not page.voice_bar.isVisibleTo(page)
    [fix] = _wait_action_preview(qtbot, page)  # the fix and APPROVE button appear as when typing
    assert fix.state is CardState.PREVIEW and ctx.monitoring._real_ops.calls == []  # noqa: SLF001
    qtbot.waitUntil(lambda: len(fake_voice["synth"].spoken) >= 2, timeout=5000)
    assert fake_voice["synth"].spoken[0] == ("en", "I'll check your device performance.")
    lang, summary = fake_voice["synth"].spoken[1]
    assert lang == "en" and summary.startswith("The likely cause is ") and "Press Approve on screen" in summary
    assert summary != card.diagnosis.explanation  # a short summary, not the full explanation
    [activity] = ctx.repos.sessions.recent_activity()
    assert activity.title == "My laptop is very slow"  # local history keeps the words, like typed text
    events = {e.event_type: e for e in ctx.audit.list_recent(20)}
    assert events["voice.transcribed"].details["chars"] == len("My laptop is very slow")
    assert "My laptop" not in str(events["voice.transcribed"].details)  # the words are not logged


def test_typed_messages_are_not_spoken_unless_speak_replies_is_on(qtbot, window, ctx: AppContext, fake_backend,
                                                                   fake_voice) -> None:
    _sustain_cpu(ctx, fake_backend)
    page = _assistant(window)
    page.send("My laptop is very slow")
    _wait_diagnosis(qtbot, page)
    assert fake_voice["synth"].spoken == [] and not _messages(page)[0].spoken


@pytest.mark.parametrize(("lang", "script"), [("si", r"[඀-෿]"), ("ta", r"[஀-௿]")])
def test_voice_in_sinhala_and_tamil_shows_a_voice_message_and_replies_as_text(
        qtbot, window, ctx: AppContext, fake_backend, fake_voice, lang: str, script: str) -> None:
    import re

    _sustain_cpu(ctx, fake_backend)
    page = _push_to_talk_assistant(window)
    page.language_combo.setCurrentIndex(page.language_combo.findData(lang))
    _speak_into_mic(qtbot, page)
    card = _wait_diagnosis(qtbot, page)
    user, ack = _messages(page)[0], _messages(page)[1]
    assert user.spoken and re.search(script, user.text_label.text()) and user.caption_label is None
    assert fake_voice["recognizer"].texts[lang] not in user.text_label.text()  # the words aren't shown
    assert re.search(script, ack.text_label.text()) and ack.caption_label.text().startswith("English: I'll check")
    assert re.search(script, card.explanation_label.text())  # the reply is in the user's language
    [activity] = ctx.repos.sessions.recent_activity()
    assert activity.title == fake_voice["recognizer"].texts[lang]  # history keeps the original words
    assert fake_voice["synth"].spoken == []  # no Sinhala/Tamil voice: never pretends to speak
    toast = window.shell.popup.toast  # the chat is open, so its own toast shows the notice
    assert toast.isVisible() and "voice is installed" in toast.text()


@pytest.mark.parametrize(("lang", "text", "confidence"), [
    ("si", "mage laptop eka slow", 0.8),  # Sinhala speech came back in Latin letters
    ("en", "my lap top is very slow", 0.2),  # the recogniser wasn't confident
])
def test_unclear_speech_is_not_sent_and_the_assistant_asks_again(
        qtbot, window, ctx: AppContext, fake_voice, lang: str, text: str, confidence: float) -> None:
    from app.i18n import t
    from app.voice.models import VoiceState

    fake_voice["recognizer"].texts[lang] = text
    fake_voice["recognizer"].confidence = confidence
    page = _push_to_talk_assistant(window)
    page.language_combo.setCurrentIndex(page.language_combo.findData(lang))
    _speak_into_mic(qtbot, page)
    [reply] = _messages(page)  # no user bubble: nothing was sent
    assert reply.sender is Sender.ASSISTANT and reply.text_label.text() == t("voice.unclear", lang)
    assert page.voice_bar.state in (VoiceState.IDLE, VoiceState.SPEAKING)  # no error box, no review box
    assert not page.busy and not page.diagnosis_cards
    assert ctx.repos.sessions.recent_activity() == []
    if lang == "en":
        assert fake_voice["synth"].spoken == [("en", t("voice.unclear", "en"))]  # said out loud too


def test_microphone_blocked_shows_help_and_typing_still_diagnoses_and_fixes(
        qtbot, window, ctx: AppContext, fake_backend, fake_voice) -> None:
    from app.voice.models import VoiceError, VoiceState

    fake_voice["recorder"].start_error = VoiceError("mic_permission", "blocked")
    fake_backend.procs[0] = fake_backend.procs[0].__class__(
        pid=10, name="Teams.exe", cpu_percent=400.0, rss_bytes=900 * 1024**2, memory_percent=5.5)
    _sustain_cpu(ctx, fake_backend)
    page = _push_to_talk_assistant(window)
    qtbot.mouseClick(page.mic_button, Qt.MouseButton.LeftButton)
    assert page.voice_bar.state is VoiceState.ERROR
    assert "Windows is blocking microphone access" in page.voice_bar.status_label.text()
    buttons = [b.text() for b in page.voice_bar.findChildren(type(page.mic_button))]
    assert "Open microphone settings" in buttons and "Type instead" in buttons
    page.send("My laptop is very slow")  # typing is unaffected
    _wait_diagnosis(qtbot, page)
    [fix] = _wait_action_preview(qtbot, page)
    qtbot.mouseClick(fix.approve_button, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: fix.state is CardState.DONE, timeout=5000)
    assert fix.result.status.value == "succeeded"


def test_missing_speech_engine_is_explained_and_text_works(qtbot, window, ctx: AppContext, fake_backend,
                                                           fake_voice) -> None:
    from app.voice.models import VoiceState

    fake_voice["recognizer"].unavailable_reason = "the 'faster-whisper' package is not installed"
    page = _push_to_talk_assistant(window)
    qtbot.mouseClick(page.mic_button, Qt.MouseButton.LeftButton)
    assert page.voice_bar.state is VoiceState.ERROR  # explained before anything is recorded
    assert not fake_voice["recorder"].recording
    assert "faster-whisper" in page.voice_bar.status_label.text()
    assert "Please type" in page.voice_bar.status_label.text()
    fake_voice["recognizer"].unavailable_reason = ""  # e.g. the user installed it
    qtbot.mouseClick(page.voice_bar.retry_button, Qt.MouseButton.LeftButton)  # retry records again
    assert page.voice_bar.state is VoiceState.LISTENING
    page.voice.cancel()
    assert fake_voice["recorder"].cancelled and page.voice_bar.state is VoiceState.IDLE
    _sustain_cpu(ctx, fake_backend)
    page.send("My laptop is very slow")
    _wait_diagnosis(qtbot, page)


def _closable_teams(fake_backend) -> None:  # noqa: ANN001
    fake_backend.procs[0] = fake_backend.procs[0].__class__(
        pid=10, name="Teams.exe", cpu_percent=400.0, rss_bytes=900 * 1024**2, memory_percent=5.5)


def test_fix_it_shows_the_preview_and_never_approves(qtbot, window, ctx: AppContext, fake_backend) -> None:
    _closable_teams(fake_backend)
    _sustain_cpu(ctx, fake_backend)
    page = _assistant(window)
    page.send("Fix it")  # nothing diagnosed yet
    assert _messages(page)[-1].text_label.text().startswith("There is no fix waiting yet")
    page.send("My laptop is very slow")
    _wait_diagnosis(qtbot, page)
    [fix] = _wait_action_preview(qtbot, page)
    page.send("Fix it")
    assert _messages(page)[-1].text_label.text().startswith("Here is the fix I suggest")
    assert fix.state is CardState.PREVIEW  # still waiting for the APPROVE FIX button
    assert ctx.monitoring._real_ops.calls == []  # noqa: SLF001 — nothing ran
    assert "action.approved" not in {e.event_type for e in ctx.audit.list_recent(50)}


def test_speak_replies_uses_a_voice_only_when_one_exists(qtbot, window, ctx: AppContext, fake_backend,
                                                         fake_voice) -> None:
    _sustain_cpu(ctx, fake_backend)
    page = _assistant(window)
    page.speak_toggle.setChecked(True)
    assert ctx.settings.voice_speak_replies
    page.send("My laptop is very slow")
    _wait_diagnosis(qtbot, page)
    qtbot.waitUntil(lambda: len(fake_voice["synth"].spoken) >= 2, timeout=5000)
    assert fake_voice["synth"].spoken[0] == ("en", "I'll check your device performance.")
    page.reset_conversation()
    page.language_combo.setCurrentIndex(page.language_combo.findData("si"))  # no Sinhala voice installed
    page.send("Fix it")
    toast = window.shell.popup.toast  # the chat is open, so its own toast shows the notice
    assert toast.isVisible() and "No Sinhala voice is installed" in toast.text()
    assert all(lang == "en" for lang, _ in fake_voice["synth"].spoken)  # never pretended to speak Sinhala
    assert page.voice.last_spoken is not None and not page.voice.last_spoken.spoken


def test_language_selector_persists_and_localizes(qtbot, window, ctx: AppContext) -> None:
    from app.config import Language
    from app.ui.pages.assistant_page import PLACEHOLDERS_COMPACT as PLACEHOLDERS  # the popup is compact

    page = _assistant(window)
    page.language_combo.setCurrentIndex(page.language_combo.findData(Language.SINHALA))
    assert ctx.settings.language is Language.SINHALA
    assert page.input.placeholderText() == PLACEHOLDERS[Language.SINHALA]


def test_new_conversation_clears(qtbot, window) -> None:
    page = _assistant(window)
    page.send("hello")  # small talk: a short reply, no diagnosis
    assert len(_messages(page)) == 2 and page.diagnosis_cards == []
    qtbot.mouseClick(page.new_button, Qt.MouseButton.LeftButton)
    assert _messages(page) == []
    assert page.welcome is not None and not page.welcome.isHidden()


# --- device health -------------------------------------------------------------------------


def _health(window):  # noqa: ANN001, ANN202
    window.navigate(PageKey.HEALTH, animate=False)
    return window.pages[PageKey.HEALTH]


def test_device_health_shows_live_data(window, ctx: AppContext, fake_backend) -> None:
    from app.core.data_source import Metric

    page = _health(window)
    assert page.stack.currentWidget() is page.content
    assert not page.simulation_card.isVisibleTo(page)
    for _ in range(3):
        ctx.monitoring.tick()
    window.live_update()
    assert page.cpu_chart.chart.series is not None and len(page.cpu_chart.chart.series.values) == 4
    assert not page.cpu_chart.chart.series.is_demo
    assert page.cpu_chart.value_label.text() == "37%"
    assert "8 logical / 4 physical cores" in page.cpu_chart.caption.text()
    assert "6.0 GB available" in page.ram_chart.caption.text()
    assert page.process_table.rowCount() == 3 and page.process_table.columnCount() == 6
    assert page.process_table.item(0, 5).text() == "running"
    assert "3 processes running" in page.process_summary.text()
    assert page.network_state_pill.text() == "Online"
    assert ctx.data_source.history(Metric.LATENCY) is not None
    assert page.disk_io_label.text().startswith("Disk activity: read")


def test_device_health_process_sort_toggle(qtbot, window) -> None:
    page = _health(window)
    qtbot.mouseClick(page.process_mode.button(1), Qt.MouseButton.LeftButton)
    assert page.process_table.item(0, 0).text() == "chrome.exe"  # largest memory


def test_device_health_reports_collection_problems(window, ctx: AppContext, fake_backend) -> None:
    page = _health(window)
    fake_backend.raise_on.add("processes")
    fake_backend.disk_problems = ["E: access denied"]
    ctx.monitoring.tick()
    window.live_update()
    banner = page.notes_slot.itemAt(0).widget()
    assert "processes" in banner.text_label.text() and "access denied" in banner.text_label.text()


def test_device_health_loading_state_before_first_sample(window, ctx: AppContext) -> None:
    from app.monitoring.service import MonitoringService

    page = _health(window)
    ctx.monitoring.service = MonitoringService(ctx.monitoring.service.backend)  # nothing sampled yet
    page.live_update()
    assert page.stack.currentWidget() is page.loading_view


def test_simulation_scenarios_start_and_stop_from_ui(qtbot, window, ctx: AppContext) -> None:
    from app.demo.simulator import Scenario

    window.services.set_demo_mode(True)
    page = _health(window)
    assert page.simulation_card.isVisibleTo(page)
    page.scenario_toggles[Scenario.HIGH_CPU].click()
    assert ctx.monitoring.scenarios.is_active(Scenario.HIGH_CPU)
    ctx.monitoring.tick()
    window.live_update()
    assert float(page.cpu_chart.value_label.text().rstrip("%")) >= 90
    assert page.process_table.item(0, 0).text() == "DemoCpuHog.exe"
    assert page.cpu_chart.demo_badge.isVisibleTo(page)
    entry = ctx.audit.list_recent(1)[0]
    assert entry.event_type == "demo.scenario_started" and entry.details == {"scenario": "high_cpu"}

    page.scenario_toggles[Scenario.HIGH_CPU].click()
    assert not ctx.monitoring.scenarios.is_active(Scenario.HIGH_CPU)
    assert ctx.audit.list_recent(1)[0].event_type == "demo.scenario_stopped"


# --- fix history & tickets -------------------------------------------------------------------


def test_fix_history_empty_then_real_rows(window, ctx: AppContext) -> None:
    window.navigate(PageKey.HISTORY, animate=False)
    page = window.pages[PageKey.HISTORY]
    assert page.stack.currentWidget() is page.empty_view
    ctx.repos.sessions.create("s1", "Teams lagging", started_at=utc_now() - timedelta(minutes=3))
    ctx.repos.fixes.add(session_id="s1", action_id="restart_teams", action_title="Restart Teams",
                        preview_text="p", approved=True, verdict=VerificationVerdict.IMPROVED)
    ctx.repos.sessions.finish("s1", status="resolved", diagnosis_summary="Teams CPU 40%")
    page.refresh()
    assert page.stack.currentWidget() is page.table_card
    assert page.table.rowCount() == 1
    texts = [page.table.item(0, c).text() for c in (1, 2, 3)]
    assert texts == ["Teams lagging", "Teams CPU 40%", "Restart Teams"]
    assert "min" in page.table.item(0, 5).text()
    assert not page.demo_badge.isVisibleTo(page)


def test_fix_history_demo_is_labelled(window, ctx: AppContext) -> None:
    ctx.update_preferences({"demo_mode": True})
    window.navigate(PageKey.HISTORY, animate=False)
    page = window.pages[PageKey.HISTORY]
    assert page.table.rowCount() == 4 and page.demo_badge.isVisibleTo(page)


def test_tickets_empty_then_detail_and_copy(qtbot, window, ctx: AppContext) -> None:
    window.navigate(PageKey.TICKETS, animate=False)
    page = window.pages[PageKey.TICKETS]
    assert page.stack.currentWidget() is page.empty_view
    for i, title in enumerate(["Printer offline", "VPN fails"]):
        ctx.repos.tickets.add(Ticket(
            id=f"T-{i}", session_id=None, created_at=utc_now() + timedelta(seconds=i), title=title,
            severity=TicketSeverity.HIGH, status="draft", summary="sum", body_markdown="## Problem\nDetails",
        ))
    page.refresh()
    assert page.list.count() == 2
    assert page.detail.title_label.text() == "VPN fails"
    page.list.setCurrentRow(1)
    assert page.detail.title_label.text() == "Printer offline"
    assert "Details" in page.detail.browser.toPlainText()
    qtbot.mouseClick(page.detail.copy_button, Qt.MouseButton.LeftButton)
    assert QApplication.clipboard().text().startswith("# Printer offline")


def test_ticket_markdown_styling_keeps_lists_and_shrinks_headings() -> None:
    from PySide6.QtGui import QTextDocument

    from app.ui.pages.tickets_page import style_markdown_document

    doc = QTextDocument()
    doc.setMarkdown("## Evidence\n- one\n- two\n- three\n\n## Request\nPlease check.\n")

    def list_items(d: QTextDocument) -> int:
        block, count = d.begin(), 0
        while block.isValid():
            count += block.textList() is not None
            block = block.next()
        return count

    before = list_items(doc)
    style_markdown_document(doc)
    assert before == 3 and list_items(doc) == 3
    heading = doc.begin()
    assert heading.blockFormat().headingLevel() == 2
    assert heading.charFormat().fontPointSize() == 11.5 or heading.begin().fragment().charFormat().fontPointSize() == 11.5


# --- settings --------------------------------------------------------------------------------


def _settings(window):  # noqa: ANN001, ANN202
    window.navigate(PageKey.SETTINGS, animate=False)
    return window.pages[PageKey.SETTINGS]


def test_settings_save_and_discard(qtbot, window, ctx: AppContext) -> None:
    page = _settings(window)
    assert not page.save_button.isEnabled()
    page.ollama_model_edit.setText("gemma3:1b")
    assert page.save_button.isEnabled()
    qtbot.mouseClick(page.discard_button, Qt.MouseButton.LeftButton)
    assert page.ollama_model_edit.text() == ctx.settings.ollama_model

    page.ollama_model_edit.setText("gemma3:1b")
    page.share_toggle.setChecked(True)
    qtbot.mouseClick(page.save_button, Qt.MouseButton.LeftButton)
    assert ctx.settings.ollama_model == "gemma3:1b"
    assert ctx.settings.share_process_names_with_cloud_ai
    assert ctx.repos.preferences.get_all() == {"ollama_model": "gemma3:1b",
                                               "share_process_names_with_cloud_ai": True}
    assert not page.save_button.isEnabled()


def test_settings_invalid_value_shows_error_and_saves_nothing(qtbot, window, ctx: AppContext) -> None:
    page = _settings(window)
    page.ollama_url_edit.setText("localhost:11434")
    qtbot.mouseClick(page.save_button, Qt.MouseButton.LeftButton)
    assert page.error_slot.count() == 1
    assert page.ollama_url_edit.property("invalid") is True
    assert ctx.repos.preferences.get_all() == {}


def test_settings_has_no_api_key_input(window) -> None:
    from PySide6.QtWidgets import QLineEdit

    page = _settings(window)
    names = {e.accessibleName() for e in page.findChildren(QLineEdit)}
    assert not any("key" in n.lower() for n in names)
    assert page.gemini_key_badge.text == "Not set"


def test_settings_network_checks(qtbot, window, ctx: AppContext, fake_backend) -> None:
    page = _settings(window)
    page.network_host_edit.setText("bad host")
    qtbot.mouseClick(page.save_button, Qt.MouseButton.LeftButton)
    assert page.network_host_edit.property("invalid") is True
    assert ctx.settings.network_test_host == "test.example"

    page.network_host_edit.setText("test.example")
    page.network_toggle.click()
    qtbot.mouseClick(page.save_button, Qt.MouseButton.LeftButton)
    assert ctx.settings.network_checks_enabled is False
    fake_backend.connect_calls.clear()
    ctx.monitoring.tick()
    assert fake_backend.connect_calls == []  # applied to the running monitor immediately


def test_settings_demo_toggle(qtbot, window, ctx: AppContext) -> None:
    page = _settings(window)
    page.demo_toggle.click()
    qtbot.mouseClick(page.save_button, Qt.MouseButton.LeftButton)
    assert ctx.settings.demo_mode
    assert window.sidebar.mode_pill.isVisibleTo(window)


def test_ollama_test_runs_in_background(qtbot, window, monkeypatch) -> None:
    from app.ui.pages import settings_page

    calls = []

    def fake_check(settings):  # noqa: ANN001, ANN202
        calls.append(settings)
        return HealthCheckResult(name="Ollama", state=HealthState.OK, detail="running", optional=True)

    monkeypatch.setattr(settings_page, "check_ollama", fake_check)
    page = _settings(window)
    page.ollama_url_edit.setText("http://127.0.0.1:9999")
    qtbot.mouseClick(page.ollama_test_button, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: page.ollama_result.text == "Connected", timeout=3000)
    assert calls[0].ollama_url == "http://127.0.0.1:9999" and calls[0].ollama_enabled
    assert page.ollama_test_button.isEnabled()


def test_ollama_test_rejects_invalid_url_without_network(qtbot, window, monkeypatch) -> None:
    from app.ui.pages import settings_page

    monkeypatch.setattr(settings_page, "check_ollama", lambda s: pytest.fail("must not probe"))
    page = _settings(window)
    page.ollama_url_edit.setText("nope")
    qtbot.mouseClick(page.ollama_test_button, Qt.MouseButton.LeftButton)
    assert page.ollama_result.state is HealthState.ERROR


def test_readiness_checks_load_in_background(qtbot, window) -> None:
    panel = _settings(window).health_panel
    qtbot.waitUntil(lambda: panel.report is not None, timeout=5000)
    assert panel.stack.currentWidget() is panel.grid
    assert {c.result.name for c in panel.cards} >= {"Local database", "System metrics"}
    assert panel.rerun_button.isEnabled()


def test_stylesheet_and_icons_resolve() -> None:
    from app.ui.icons import ICONS, icon
    from app.ui.styles.theme import build_stylesheet

    assert "QPushButton" in build_stylesheet()
    for name in ICONS:
        assert not icon(name).isNull(), name


def test_gemini_test_button(qtbot, window, ctx: AppContext, monkeypatch) -> None:
    from app.ai.base import AIProviderError
    from app.ui.pages.settings_page import SettingsPage

    page = _settings(window)
    assert not page.gemini_test_button.isEnabled()  # no key configured
    calls = []

    class Fake:
        def __init__(self, ok: bool) -> None:
            self.ok = ok

        def ping(self) -> str:
            calls.append(1)
            if not self.ok:
                raise AIProviderError("404 model not found")
            return "gemini-test"

    monkeypatch.setattr(SettingsPage, "gemini_provider_factory", staticmethod(lambda s: Fake(True)))
    page.test_gemini()
    qtbot.waitUntil(lambda: page.gemini_result.text == "Working", timeout=3000)
    assert "gemini-test" in page.gemini_result_detail.text()
    monkeypatch.setattr(SettingsPage, "gemini_provider_factory", staticmethod(lambda s: Fake(False)))
    page.test_gemini()
    qtbot.waitUntil(lambda: page.gemini_result.text == "Failed", timeout=3000)
    assert "model not found" in page.gemini_result_detail.text() and len(calls) == 2



def test_reject_fix_executes_nothing(qtbot, window, ctx: AppContext, fake_backend) -> None:
    fake_backend.procs[0] = fake_backend.procs[0].__class__(
        pid=10, name="Teams.exe", cpu_percent=400.0, rss_bytes=900 * 1024**2, memory_percent=5.5)
    _sustain_cpu(ctx, fake_backend)
    page = _assistant(window)
    page.send("slow")
    _wait_diagnosis(qtbot, page)
    [fix] = _wait_action_preview(qtbot, page)
    qtbot.mouseClick(fix.reject_button, Qt.MouseButton.LeftButton)
    assert fix.state is CardState.REJECTED and not fix.approve_button.isEnabled()
    assert ctx.monitoring._real_ops.calls == []  # noqa: SLF001
    assert ctx.audit.list_recent(1)[0].event_type == "action.rejected"
    assert not ctx.repos.fixes.list_recent()[0].approved


def test_chat_text_is_never_an_approval(qtbot, window, ctx: AppContext, fake_backend) -> None:
    fake_backend.procs[0] = fake_backend.procs[0].__class__(
        pid=10, name="Teams.exe", cpu_percent=400.0, rss_bytes=900 * 1024**2, memory_percent=5.5)
    _sustain_cpu(ctx, fake_backend)
    page = _assistant(window)
    page.send("slow")
    _wait_diagnosis(qtbot, page)
    _wait_action_preview(qtbot, page)
    for text in ("fix everything", "yes, I approve", "APPROVE FIX", "go ahead and close Teams"):
        page.send(text)
        _wait_diagnosis(qtbot, page, count=len(page.diagnosis_cards))
    assert ctx.actions.approvals._approvals == {}  # noqa: SLF001
    assert ctx.monitoring._real_ops.calls == []  # noqa: SLF001
    assert "action.executed" not in [e.event_type for e in ctx.audit.list_recent(100)]


def test_close_selected_app_from_device_health(qtbot, window, ctx: AppContext) -> None:
    page = _health(window)
    page.process_table.selectRow(0)  # Teams.exe (PID 10)
    assert page.close_app_button.isEnabled()
    qtbot.mouseClick(page.close_app_button, Qt.MouseButton.LeftButton)
    card = page.close_flow.card
    qtbot.waitUntil(lambda: card.state is CardState.PREVIEW, timeout=5000)
    assert card.preview.why == "You selected this app on Device Health." and card.preview.can_approve
    qtbot.mouseClick(card.approve_button, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: card.state is CardState.DONE, timeout=5000)
    assert card.result.status.value == "succeeded"
    assert ctx.monitoring._real_ops.calls == [("request_close", 10)]  # noqa: SLF001
    page.close_dialog.accept()


# --- verification (Phase 5) ------------------------------------------------------------------


def _fast_verification(ctx: AppContext, window_s: float = 1.0):  # noqa: ANN202
    """Replace the 30 s observation with a short one whose waits advance mocked monitoring."""
    import time

    from app.verification.service import VerificationConfig, VerificationService

    def tick_sleep(seconds: float) -> None:
        time.sleep(min(seconds, 0.02))
        ctx.monitoring.tick()

    store = ctx.monitoring.service.store
    ctx._verification = VerificationService(  # noqa: SLF001
        lambda: store, ctx.monitoring.ops_for,
        config=lambda: VerificationConfig(window_s=window_s, settle_s=0.0, poll_s=0.02, max_extension_s=2.0,
                                          target_every_s=0.2, target_reads_before=1),
        network_checks_enabled=lambda: ctx.settings.network_checks_enabled,
        audit=ctx.repos.audit, fixes=ctx.repos.fixes, sleep=tick_sleep,
    )


def _approve_teams_fix(qtbot, window, ctx: AppContext, fake_backend):  # noqa: ANN001, ANN202
    fake_backend.procs[0] = fake_backend.procs[0].__class__(
        pid=10, name="Teams.exe", cpu_percent=400.0, rss_bytes=900 * 1024**2, memory_percent=5.5)
    _sustain_cpu(ctx, fake_backend, value=96.0, ticks=10)
    _fast_verification(ctx)
    page = _assistant(window)
    page.send("My laptop is very slow")
    _wait_diagnosis(qtbot, page)
    [fix] = _wait_action_preview(qtbot, page)
    qtbot.mouseClick(fix.approve_button, Qt.MouseButton.LeftButton)
    return page, fix


@pytest.mark.parametrize(("after_cpu", "verdict"), [
    (15.0, VerificationVerdict.IMPROVED),
    (95.0, VerificationVerdict.UNRESOLVED),  # the app closed, but CPU stayed high: executed ≠ fixed
])
def test_fix_is_verified_with_real_before_after_measurements(qtbot, window, ctx: AppContext, fake_backend,
                                                            after_cpu: float, verdict: VerificationVerdict) -> None:
    page, fix = _approve_teams_fix(qtbot, window, ctx, fake_backend)
    fake_backend.cpu = after_cpu  # what the laptop does after the fix (read only during the after window)
    qtbot.waitUntil(lambda: fix.state is CardState.DONE, timeout=5000)
    assert fix.result.status.value == "succeeded"
    flow = page.action_flows[next(iter(page.action_flows))][0]
    qtbot.waitUntil(lambda: flow.verification is not None, timeout=10000)
    panel = flow.verification_panel
    result = flow.verification
    assert result.verdict is verdict and panel.verdict_pill.text() == verdict.value.capitalize()
    before, after, delta = panel.cells["cpu"]
    cpu = result.comparisons[0]
    # the panel shows exactly the measured means (before: every sample of the last 15 s)
    measured_before = sum(s.value for s in result.before.cpu) / len(result.before.cpu)
    assert cpu.key == "cpu" and cpu.before == pytest.approx(measured_before) and cpu.before > 85
    assert before == cpu.before_text and after == f"{after_cpu:.0f}%"
    assert delta.startswith("−" if verdict is VerificationVerdict.IMPROVED else "+") and cpu.before_count >= 5
    assert [e.kind for e in result.timeline] == ["before", "executed", "after", "verdict"]
    assert all(e.at.tzinfo is not None for e in result.timeline)  # every milestone is timestamped
    assert panel.explanation_label.text() == result.explanation

    # stored with the fix, plus the measured time-to-verdict (no baseline → nothing compared)
    [row] = ctx.repos.fixes.list_recent()
    assert row.verdict is verdict and row.duration_seconds is not None
    assert row.verdict_detail == result.explanation  # Fix History shows what was measured
    [run] = ctx.repos.productivity.list_recent()
    assert run.verdict is verdict and run.approved_actions == 1 and run.interactions == 2
    assert run.baseline_seconds is None
    lines = panel.report.lines()
    assert "from your first message to this verified result" in lines[0] and "No manual baseline" in lines[1]
    assert {"verification.completed", "productivity.measured"} <= {e.event_type for e in ctx.audit.list_recent(20)}


def test_productivity_compares_with_the_manual_baseline(qtbot, window, ctx: AppContext, fake_backend) -> None:
    ctx.update_preferences({"manual_baseline_minutes": 10})
    page, fix = _approve_teams_fix(qtbot, window, ctx, fake_backend)
    fake_backend.cpu = 15.0
    flow = page.action_flows[next(iter(page.action_flows))][0]
    qtbot.waitUntil(lambda: flow.verification is not None, timeout=10000)
    [run] = ctx.repos.productivity.list_recent()
    assert run.baseline_seconds == 600 and run.saved_seconds == pytest.approx(600 - run.seconds_to_verdict)
    assert "faster than your manual baseline (10 min 0 s)" in flow.verification_panel.report.lines()[1]
    summary = ctx.repos.fixes.weekly_summary()
    assert summary.minutes_saved_runs == 1 and summary.minutes_saved == pytest.approx(run.saved_seconds / 60)


def test_blocked_or_rejected_fixes_are_not_verified(qtbot, window, ctx: AppContext, fake_backend) -> None:
    _closable_teams(fake_backend)
    _sustain_cpu(ctx, fake_backend)
    page = _assistant(window)
    page.send("My laptop is very slow")
    _wait_diagnosis(qtbot, page)
    [fix] = _wait_action_preview(qtbot, page)
    qtbot.mouseClick(fix.reject_button, Qt.MouseButton.LeftButton)
    flow = page.action_flows[next(iter(page.action_flows))][0]
    assert flow.verification_panel is None and page.tracker.interactions == 2


def test_settings_baseline_and_window_round_trip(qtbot, window, ctx: AppContext) -> None:
    page = _settings(window)
    assert page.baseline_minutes_spin.text() == "Not set" and page.verify_window_spin.value() == 30
    page.baseline_minutes_spin.setValue(12.5)
    page.baseline_interactions_spin.setValue(9)
    page.verify_window_spin.setValue(45)
    qtbot.mouseClick(page.save_button, Qt.MouseButton.LeftButton)
    assert ctx.settings.manual_baseline_minutes == 12.5 and ctx.settings.manual_baseline_interactions == 9
    assert ctx.settings.verification_window_s == 45 and ctx.verification.config.window_s == 45
    assert ctx.baseline.seconds == 750
    page.baseline_minutes_spin.setValue(0)  # back to "not set"
    qtbot.mouseClick(page.save_button, Qt.MouseButton.LeftButton)
    assert ctx.settings.manual_baseline_minutes is None and not ctx.baseline.is_set


def test_overview_minutes_saved_is_never_invented(window, ctx: AppContext) -> None:
    window.navigate(PageKey.OVERVIEW, animate=False)
    page = window.pages[PageKey.OVERVIEW]
    page.refresh()
    assert page.minutes_card.value_label.text() == "—"


def test_settings_voice_card_reports_support_honestly(qtbot, window, ctx: AppContext, fake_voice) -> None:
    page = _settings(window)
    rows = page.voice_support_rows
    assert rows["en"][0].input.value == "supported" and rows["en"][2] == "Voice: Microsoft Zira"
    assert rows["si"][0].input.value == "experimental" and rows["si"][2] == "Replies: text only"
    assert rows["ta"][2] == "Replies: text only"
    assert not page.live_check_button.isEnabled()  # Live is off by default (and the test is offline)
    page.voice_model_combo.setCurrentIndex(page.voice_model_combo.findData("small"))
    page.speak_replies_toggle.setChecked(True)
    qtbot.mouseClick(page.save_button, Qt.MouseButton.LeftButton)
    assert ctx.settings.voice_stt_model == "small" and ctx.settings.voice_speak_replies


# --- IT tickets and productivity (Phase 7) ------------------------------------------------------


def test_unresolved_fix_offers_a_ticket_from_the_real_session(qtbot, window, ctx: AppContext, fake_backend,
                                                             tmp_path) -> None:
    import json as _json

    page, fix = _approve_teams_fix(qtbot, window, ctx, fake_backend)
    fake_backend.cpu = 95.0  # the fix ran, but CPU stays high → Unresolved
    flow = page.action_flows[next(iter(page.action_flows))][0]
    qtbot.waitUntil(lambda: flow.verification is not None, timeout=10000)
    assert flow.verification.verdict is VerificationVerdict.UNRESOLVED
    [offer] = page.ticket_offers
    assert "did not show improvement" in offer.text_label.text()
    qtbot.mouseClick(offer.create_button, Qt.MouseButton.LeftButton)
    assert offer.ticket is not None and offer.ticket.fields_populated == 12
    assert "has not been sent anywhere" in offer.text_label.text()
    assert "Gemini not available" in offer.status_label.text()  # offline test: the template ticket

    qtbot.mouseClick(offer.view_button, Qt.MouseButton.LeftButton)
    tickets = window.pages[PageKey.TICKETS]
    assert window.current is PageKey.TICKETS and tickets.detail.ticket.id == offer.ticket.id
    detail = tickets.detail
    assert "Unstuck does not submit tickets" in detail.notice_label.text()
    assert "Evidence fields populated: 12 of 12" in detail.completeness_label.text()
    qtbot.mouseClick(detail.copy_button, Qt.MouseButton.LeftButton)
    assert QApplication.clipboard().text().startswith(f"# High CPU use: Teams.exe")
    detail.export_dir = tmp_path
    qtbot.mouseClick(detail.export_md_button, Qt.MouseButton.LeftButton)
    qtbot.mouseClick(detail.export_json_button, Qt.MouseButton.LeftButton)
    md = (tmp_path / f"{offer.ticket.id}.md").read_text(encoding="utf-8")
    data = _json.loads((tmp_path / f"{offer.ticket.id}.json").read_text(encoding="utf-8"))
    assert md == offer.ticket.body_markdown and data["ticket"]["submitted_to_helpdesk"] is False
    assert data["facts"]["attempts"][0]["verdict"] == "unresolved"
    detail.status_combo.setCurrentIndex(detail.status_combo.findData("sent_by_user"))
    detail.status_combo.activated.emit(detail.status_combo.currentIndex())
    assert ctx.repos.tickets.get(offer.ticket.id).status == "sent_by_user"
    kinds = [e.details.get("kind") for e in ctx.audit.list_recent(40) if e.event_type == "ticket.exported"]
    assert sorted(kinds) == ["clipboard", "json_file", "markdown_file"]


def test_improved_fix_does_not_offer_a_ticket(qtbot, window, ctx: AppContext, fake_backend) -> None:
    page, fix = _approve_teams_fix(qtbot, window, ctx, fake_backend)
    fake_backend.cpu = 12.0
    flow = page.action_flows[next(iter(page.action_flows))][0]
    qtbot.waitUntil(lambda: flow.verification is not None, timeout=10000)
    assert flow.verification.verdict is VerificationVerdict.IMPROVED and page.ticket_offers == []


def test_no_safe_fix_offer_and_fix_it_points_to_it(qtbot, window, ctx: AppContext, fake_backend) -> None:
    _sustain_cpu(ctx, fake_backend)  # no app busy enough to close safely
    page = _assistant(window)
    page.send("My laptop is very slow")
    _wait_diagnosis(qtbot, page)
    [offer] = page.ticket_offers
    assert offer.reason == "no_safe_fix"
    page.send("Fix it")
    assert _messages(page)[-1].text_label.text().startswith("There is no safe automatic fix")
    assert offer.ticket is None and ctx.repos.tickets.list_recent() == []  # never created without the button
    qtbot.mouseClick(offer.create_button, Qt.MouseButton.LeftButton)
    [ticket] = ctx.repos.tickets.list_recent()
    assert ticket.category == "high_cpu" and ticket.session_id is not None


def test_productivity_page_shows_measured_metrics_and_takes_survey_baselines(qtbot, window, ctx: AppContext) -> None:
    window.navigate(PageKey.PRODUCTIVITY, animate=False)
    page = window.pages[PageKey.PRODUCTIVITY]
    assert page.tiles["saved"].value_label.text() == "—"  # nothing measured: nothing shown
    assert "Tickets avoided: not measured" in page.no_avoidance_label.text()
    page.category_combo.setCurrentIndex(page.category_combo.findData("high_cpu"))
    page.minutes_spin.setValue(15)
    qtbot.mouseClick(page.add_baseline_button, Qt.MouseButton.LeftButton)
    assert "where the value came from" in page.baseline_error.text()  # a source is required
    page.source_edit.setText("Team survey Nov 2026")
    page.respondents_spin.setValue(4)
    qtbot.mouseClick(page.add_baseline_button, Qt.MouseButton.LeftButton)
    assert page.baseline_table.rowCount() == 1 and ctx.baseline_for("high_cpu").seconds == 900
    assert "High CPU use: 15 min (team survey median" in page.in_use_label.text()
    page.baseline_table.selectRow(0)
    qtbot.mouseClick(page.delete_baseline_button, Qt.MouseButton.LeftButton)
    assert page.baseline_table.rowCount() == 0 and not ctx.baseline_for("high_cpu").is_set


def test_productivity_page_in_demo_mode_counts_only_real_sessions(qtbot, window, ctx: AppContext) -> None:
    window.services.set_demo_mode(True)
    window.navigate(PageKey.PRODUCTIVITY, animate=False)
    page = window.pages[PageKey.PRODUCTIVITY]
    banners = [w.findChildren(type(page.no_avoidance_label)) for w in page.findChildren(QWidget)
               if type(w).__name__ == "Banner"]
    assert any("never counted" in lbl.text() for group in banners for lbl in group)
    assert page.tiles["diagnosed"].value_label.text() == "0"


def test_greeting_gets_a_short_reply_without_diagnosing(qtbot, window, ctx: AppContext) -> None:
    page = _assistant(window)
    page.send("Hi")
    messages = _messages(page)
    assert [m.sender for m in messages] == [Sender.USER, Sender.ASSISTANT]
    assert messages[1].text_label.text().startswith("Hi! I'm Unstuck.")
    assert page.diagnosis_cards == [] and not page.busy and page.thinking is None
    assert ctx.repos.sessions.recent_activity() == []  # nothing measured, nothing saved
    page.send("hi my laptop is slow")
    _wait_diagnosis(qtbot, page)
