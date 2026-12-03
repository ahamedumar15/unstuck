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


def test_an_unanswered_ticket_offer_keeps_the_conversation_from_being_replaced(
        qtbot, window, ctx: AppContext, fake_backend) -> None:  # noqa: F811
    """Second review: only a diagnosis or a fix counted as work in progress, so opening the chat for an alert wiped an
    offer to create an IT ticket that the user had not answered yet."""
    _sustain_cpu(ctx, fake_backend)  # nothing safe to close: the answer is an offer to hand it to IT
    page = _assistant(window)
    page.send("slow")
    _wait_diagnosis(qtbot, page)
    [offer] = page.ticket_offers
    assert offer.ticket is None and page.has_work_in_flight()  # waiting for the user's answer
    qtbot.mouseClick(offer.create_button, Qt.MouseButton.LeftButton)  # answered
    assert offer.ticket is None and page.has_work_in_flight()  # the questions are still open
    qtbot.mouseClick(offer.skip_all_button, Qt.MouseButton.LeftButton)
    assert offer.ticket is not None and not page.has_work_in_flight()


def test_a_forced_end_fix_that_is_waiting_counts_as_work_in_progress(
        qtbot, window, ctx: AppContext, fake_backend) -> None:  # noqa: F811
    """Third review: the forced-end fix is a child card of the first fix and was not looked at, so opening the chat for
    an alert wiped it while it waited for APPROVE (or ran)."""
    from app.actions.models import ActionStatus, ExecutionResult

    _closable_teams(fake_backend)
    _sustain_cpu(ctx, fake_backend)
    page = _assistant(window)
    page.send("My laptop is very slow")
    _wait_diagnosis(qtbot, page)
    [fix] = _wait_action_preview(qtbot, page)
    fix.set_result(ExecutionResult(action_id="close_app", status=ActionStatus.NEEDS_USER, simulated=True,
                                   message="Teams did not close in time.", follow_up="force_end"))
    assert not page.has_work_in_flight()  # the graceful fix is over; nothing else is waiting
    qtbot.mouseClick(fix.follow_button, Qt.MouseButton.LeftButton)  # "Review force end": a separate fix to approve
    [flow] = next(iter(page.action_flows.values()))
    [child] = flow.children
    qtbot.waitUntil(lambda: child.card.state is CardState.PREVIEW, timeout=5000)
    assert page.has_work_in_flight()  # the forced-end fix waits for its own approval
    child.card.reject_clicked.emit()  # the user says no
    assert not page.has_work_in_flight()


# --- voice (Phase 6): tests use fake engines; they never record or speak on this laptop ----------


def test_typed_messages_are_not_spoken_unless_speak_replies_is_on(qtbot, window, ctx: AppContext, fake_backend,
                                                                   fake_voice) -> None:
    _sustain_cpu(ctx, fake_backend)
    page = _assistant(window)
    page.send("My laptop is very slow")
    _wait_diagnosis(qtbot, page)
    assert fake_voice["synth"].spoken == [] and not _messages(page)[0].spoken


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


def test_settings_gemini_agent_switch_and_budget_persist(qtbot, window, ctx: AppContext) -> None:
    page = _settings(window)
    assert page.agent_toggle.isChecked() and page.agent_budget_spin.value() == 300_000
    assert (page.agent_budget_spin.minimum(), page.agent_budget_spin.maximum()) == (10_000, 5_000_000)
    assert page.agent_budget_spin.singleStep() == 10_000
    assert not page.save_button.isEnabled()
    page.agent_toggle.click()
    page.agent_budget_spin.setValue(120_000)
    assert page.save_button.isEnabled()
    qtbot.mouseClick(page.save_button, Qt.MouseButton.LeftButton)
    assert ctx.settings.agent_enabled is False and ctx.settings.agent_daily_token_budget == 120_000
    prefs = ctx.repos.preferences.get_all()
    assert prefs["agent_enabled"] is False and prefs["agent_daily_token_budget"] == 120_000
    page.refresh()
    assert not page.agent_toggle.isChecked() and page.agent_budget_spin.value() == 120_000
    assert not page.save_button.isEnabled()


BACKGROUND_AGENT_WORDING = ("Let the Gemini agent investigate red alerts in the background (sends redacted "
                            "measurements to Google)")


def test_settings_background_agent_switch_persists(qtbot, window, ctx: AppContext) -> None:
    page = _settings(window)
    toggle = page.background_agent_toggle
    assert toggle.accessibleName() == BACKGROUND_AGENT_WORDING
    assert not toggle.isChecked() and toggle.isEnabled()  # off by default; usable while the agent is on
    assert not page.save_button.isEnabled()
    toggle.click()
    assert page.save_button.isEnabled()
    qtbot.mouseClick(page.save_button, Qt.MouseButton.LeftButton)
    assert ctx.settings.background_agent_enabled is True
    assert ctx.repos.preferences.get_all()["background_agent_enabled"] is True
    page.refresh()
    assert page.background_agent_toggle.isChecked() and not page.save_button.isEnabled()


def test_settings_background_agent_switch_greys_out_without_the_agent(window, ctx: AppContext) -> None:
    page = _settings(window)
    page.agent_toggle.click()  # the Gemini agent switch off (not saved yet)
    assert not page.background_agent_toggle.isEnabled()
    page.agent_toggle.click()
    assert page.background_agent_toggle.isEnabled()


def test_settings_shows_tokens_used_today_and_refreshes(window, ctx: AppContext) -> None:
    page = _settings(window)
    assert page.agent_used_label.text() == "Used today: 0 tokens"
    ctx.agent_budget.spend(12_345)
    window.navigate(PageKey.OVERVIEW, animate=False)
    window.navigate(PageKey.SETTINGS, animate=False)
    assert page.agent_used_label.text() == "Used today: 12,345 tokens"


def test_overview_minutes_saved_is_never_invented(window, ctx: AppContext) -> None:
    window.navigate(PageKey.OVERVIEW, animate=False)
    page = window.pages[PageKey.OVERVIEW]
    page.refresh()
    assert page.minutes_card.value_label.text() == "—"


def test_settings_voice_card_reports_support_honestly(qtbot, window, ctx: AppContext, fake_voice) -> None:
    page = _settings(window)
    rows = page.voice_support_rows
    assert rows["en"][0].output.value == "supported" and rows["en"][1] == "Voice: Microsoft Zira"
    assert rows["si"][0].output.value == "unavailable" and rows["si"][1] == "Replies: text only"
    assert rows["ta"][1] == "Replies: text only"
    page.speak_replies_toggle.setChecked(True)
    qtbot.mouseClick(page.save_button, Qt.MouseButton.LeftButton)
    assert ctx.settings.voice_speak_replies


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
    qtbot.mouseClick(offer.skip_all_button, Qt.MouseButton.LeftButton)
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
    assert ctx.repos.tickets.list_recent() == []  # the questions first: still nothing created
    qtbot.mouseClick(offer.skip_all_button, Qt.MouseButton.LeftButton)
    [ticket] = ctx.repos.tickets.list_recent()
    assert ticket.category == "high_cpu" and ticket.session_id is not None


# --- the interview in the offer card -----------------------------------------------------------


def _no_safe_fix_offer(qtbot, window, ctx: AppContext, fake_backend, lang: str | None = None):  # noqa: ANN001, ANN202
    from app.config import Language

    _sustain_cpu(ctx, fake_backend)  # no app busy enough to close safely: an offer to hand it to IT
    page = _assistant(window)
    if lang is not None:
        page.language_combo.setCurrentIndex(page.language_combo.findData(Language(lang)))
    page.send("My laptop is very slow")
    _wait_diagnosis(qtbot, page)
    [offer] = page.ticket_offers
    return page, offer


def _meter(offer) -> tuple[int, int]:  # noqa: ANN001
    import re

    n, total = re.fullmatch(r"IT-ready: (\d+) of (\d+)", offer.meter_label.text()).groups()
    return int(n), int(total)


def test_prepare_starts_interview_then_creates_with_answers(qtbot, window, ctx: AppContext, fake_backend) -> None:
    page, offer = _no_safe_fix_offer(qtbot, window, ctx, fake_backend)
    reason = offer.text_label.text()
    started = []
    offer.interview_started.connect(lambda: started.append(True))
    qtbot.mouseClick(offer.create_button, Qt.MouseButton.LeftButton)
    assert started == [True] and offer.progress_label.text() == "Question 1 of 4"
    assert offer.question_label.text() == "When did this start?" and offer.create_button.isHidden()
    assert offer.text_label.text() == reason  # the reason text stays above the stepper
    qtbot.mouseClick(offer.skip_button, Qt.MouseButton.LeftButton)
    assert offer.progress_label.text() == "Question 2 of 4"
    chip = offer.answer_buttons["cannot_work"]
    assert chip.text() == "I can't work" and chip.accessibleName() == "I can't work"
    qtbot.mouseClick(chip, Qt.MouseButton.LeftButton)
    assert offer.report == {"impact": "cannot_work"} and offer.progress_label.text() == "Question 3 of 4"
    assert ctx.repos.tickets.list_recent() == []  # nothing is written before the questions are over
    qtbot.mouseClick(offer.skip_all_button, Qt.MouseButton.LeftButton)
    [ticket] = ctx.repos.tickets.list_recent()
    assert ticket.facts["user_report"] == {"impact": "cannot_work"}
    assert offer.ticket is not None and offer.ticket.id == ticket.id
    assert not offer.skip_button.isEnabled() and not offer.skip_all_button.isEnabled()
    assert ticket.reference is not None and offer.watching_label.isVisibleTo(offer)
    assert offer.watching_label.text() == "Unstuck will keep watching for this problem."


def test_answering_every_question_creates_once(qtbot, window, ctx: AppContext, fake_backend) -> None:
    page, offer = _no_safe_fix_offer(qtbot, window, ctx, fake_backend)
    reports = []
    offer.create_clicked.connect(reports.append)
    qtbot.mouseClick(offer.create_button, Qt.MouseButton.LeftButton)
    for answer in ("earlier_today", "slowing_down", "keeps_coming_back", "update"):
        qtbot.mouseClick(offer.answer_buttons[answer], Qt.MouseButton.LeftButton)
    expected = {"started": "earlier_today", "impact": "slowing_down", "recurring": "keeps_coming_back",
                "changed": "update"}
    assert reports == [expected]
    offer.skip_all()  # over already: nothing more is sent
    offer.answer("impact", "annoying")
    assert reports == [expected] and len(ctx.repos.tickets.list_recent()) == 1


def test_skip_questions_creates_immediately(qtbot, window, ctx: AppContext, fake_backend) -> None:
    page, offer = _no_safe_fix_offer(qtbot, window, ctx, fake_backend)
    qtbot.mouseClick(offer.create_button, Qt.MouseButton.LeftButton)
    qtbot.mouseClick(offer.skip_all_button, Qt.MouseButton.LeftButton)
    [ticket] = ctx.repos.tickets.list_recent()
    assert ticket.facts["user_report"] == {} and offer.ticket is not None


def test_meter_counts_answers(qtbot, window, ctx: AppContext, fake_backend) -> None:
    page, offer = _no_safe_fix_offer(qtbot, window, ctx, fake_backend)
    qtbot.mouseClick(offer.create_button, Qt.MouseButton.LeftButton)
    n, total = _meter(offer)
    assert total == 13 and 0 < n <= 9  # the measured part only
    qtbot.mouseClick(offer.skip_button, Qt.MouseButton.LeftButton)  # a skip adds nothing
    assert _meter(offer) == (n, 13)
    qtbot.mouseClick(offer.answer_buttons["annoying"], Qt.MouseButton.LeftButton)
    assert _meter(offer) == (n + 1, 13)


def test_open_interview_keeps_conversation(qtbot, window, ctx: AppContext, fake_backend) -> None:
    page, offer = _no_safe_fix_offer(qtbot, window, ctx, fake_backend)
    qtbot.mouseClick(offer.create_button, Qt.MouseButton.LeftButton)
    qtbot.mouseClick(offer.answer_buttons["just_now"], Qt.MouseButton.LeftButton)
    assert page.has_work_in_flight()  # the stepper is open: the chat must not be replaced
    window.shell.popup.hide()  # the user closes the chat mid-interview
    window.shell.open_chat()
    assert offer in page.ticket_offers and offer.progress_label.text() == "Question 2 of 4"
    assert ctx.repos.tickets.list_recent() == []  # never created silently
    qtbot.mouseClick(offer.skip_all_button, Qt.MouseButton.LeftButton)
    assert not page.has_work_in_flight()


def test_question_is_spoken(qtbot, window, ctx: AppContext, fake_backend) -> None:
    from app.tickets.interview import answer_text, question_text

    page, offer = _no_safe_fix_offer(qtbot, window, ctx, fake_backend, lang="si")
    spoken = []
    page.voice.speak = lambda text, lang, names=(): spoken.append((text, lang))
    qtbot.mouseClick(offer.create_button, Qt.MouseButton.LeftButton)
    assert spoken == [(question_text("started", "si"), "si")]
    assert offer.answer_buttons["just_now"].text() == answer_text("started", "just_now", "si")
    qtbot.mouseClick(offer.skip_button, Qt.MouseButton.LeftButton)
    assert spoken[-1] == (question_text("impact", "si"), "si")


def test_each_question_stops_the_previous_speech(qtbot, window, ctx: AppContext, fake_backend) -> None:
    from app.tickets.interview import question_text

    page, offer = _no_safe_fix_offer(qtbot, window, ctx, fake_backend)
    calls: list[str] = []
    page.voice.speak = lambda text, lang, names=(): calls.append(f"speak:{text}")
    page.voice.stop_speaking = lambda: calls.append("stop")
    qtbot.mouseClick(offer.create_button, Qt.MouseButton.LeftButton)
    qtbot.mouseClick(offer.skip_button, Qt.MouseButton.LeftButton)
    assert calls == ["stop", f"speak:{question_text('started', 'en')}",
                     "stop", f"speak:{question_text('impact', 'en')}"]
    qtbot.mouseClick(offer.skip_all_button, Qt.MouseButton.LeftButton)  # finished: the last question goes quiet
    assert calls[-1] == "stop" and offer.ticket is not None


def test_unsaved_session_fails_before_the_questions(qtbot, window, ctx: AppContext, fake_backend,
                                                    monkeypatch) -> None:
    page, offer = _no_safe_fix_offer(qtbot, window, ctx, fake_backend)
    for turn in page.turns.values():
        turn["session_id"] = None  # the session could not be saved
    captures = []
    monkeypatch.setattr(ctx.tickets, "capture_reference", lambda *a, **k: captures.append(a))
    qtbot.mouseClick(offer.create_button, Qt.MouseButton.LeftButton)
    assert offer.status_label.text() == "This session wasn't saved, so a ticket can't be generated from it."
    assert offer.stepper.isHidden() and offer.progress_label.text() != "Question 1 of 4"
    assert offer.create_button.isVisibleTo(offer) and captures == []
    assert ctx.repos.tickets.list_recent() == []


def _sentinel_reference():  # noqa: ANN202
    from tests.test_ticket_watch import _window

    from app.tickets.watch import TicketReference
    from app.verification.models import Focus

    return TicketReference(focus=Focus.CPU, window=_window(cpu=77.0), source="fix_after")


def test_reference_captured_at_open_is_the_one_stored(qtbot, window, ctx: AppContext, fake_backend,
                                                      monkeypatch) -> None:
    page, offer = _no_safe_fix_offer(qtbot, window, ctx, fake_backend)
    sentinel = _sentinel_reference()
    built_first = []

    def capture(diagnosis, *, session_id):  # noqa: ANN001, ANN202
        built_first.append(ctx._verification is not None)  # noqa: SLF001 — built on the UI thread, not here
        return sentinel

    ctx._verification = None  # noqa: SLF001
    monkeypatch.setattr(ctx.tickets, "capture_reference", capture)
    qtbot.mouseClick(offer.create_button, Qt.MouseButton.LeftButton)
    [turn] = [t for t in page.turns.values() if t["diagnosis"].language == offer.lang]
    qtbot.waitUntil(lambda: turn.get("reference") is not None, timeout=5000)
    assert built_first == [True]
    qtbot.mouseClick(offer.skip_all_button, Qt.MouseButton.LeftButton)
    [ticket] = ctx.repos.tickets.list_recent()
    assert ticket.reference == sentinel.model_dump(mode="json") and ticket.reference["source"] == "fix_after"


def test_reference_capture_failure_still_creates_the_ticket(qtbot, window, ctx: AppContext, fake_backend,
                                                            monkeypatch) -> None:
    page, offer = _no_safe_fix_offer(qtbot, window, ctx, fake_backend)
    calls = []

    def broken(diagnosis, *, session_id):  # noqa: ANN001, ANN202
        calls.append(session_id)
        raise RuntimeError("sensor gone")

    monkeypatch.setattr(ctx.tickets, "capture_reference", broken)
    qtbot.mouseClick(offer.create_button, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: calls != [], timeout=5000)
    qtbot.wait(50)  # let the failure reach the UI thread
    qtbot.mouseClick(offer.skip_all_button, Qt.MouseButton.LeftButton)
    [ticket] = ctx.repos.tickets.list_recent()
    assert offer.ticket is not None and offer.ticket.id == ticket.id
    assert ticket.reference is not None and ticket.reference["focus"] == "cpu"  # captured at write time instead
    assert not page.busy and offer in page.ticket_offers  # the chat carries on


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


# --- IT tickets: keep watching and the re-check --------------------------------------------------------------


def _tickets_page(window):  # noqa: ANN001, ANN202
    window.navigate(PageKey.TICKETS, animate=False)
    return window.pages[PageKey.TICKETS]


def _row_meta(page, ticket_id: str) -> str:  # noqa: ANN001
    row = page.tickets.index(next(t for t in page.tickets if t.id == ticket_id))
    return page.list.itemWidget(page.list.item(row)).meta_label.text()


def test_recheck_button_visibility(window, ctx: AppContext) -> None:
    from tests.test_ticket_watch import _reference, _ticket

    from app.verification.models import Focus

    page = _tickets_page(window)
    watched = _ticket(ctx, 1)
    no_window = _ticket(ctx, 2, reference=_reference(Focus.CPU))  # watched, but nothing to compare against
    closed = _ticket(ctx, 3, status="closed")
    old = _ticket(ctx, 4, reference=None)  # prepared before watching existed
    page.refresh()
    detail = page.detail

    page.select_ticket(watched.id)
    assert detail.recheck_button.isVisibleTo(detail)
    assert detail.recheck_button.text() == "IT says it's fixed – check now" and detail.recheck_button.isEnabled()
    assert detail.watch_label.isVisibleTo(detail) and detail.watch_label.text().startswith("Watching since ")
    assert "Watching" in _row_meta(page, watched.id)

    page.select_ticket(no_window.id)
    assert not detail.recheck_button.isVisibleTo(detail)
    assert detail.watch_label.isVisibleTo(detail)
    assert ("Unstuck didn't record enough measurements of the problem to compare against"
            in detail.watch_label.text())

    for ticket in (closed, old):
        page.select_ticket(ticket.id)
        assert not detail.recheck_button.isVisibleTo(detail) and not detail.watch_label.isVisibleTo(detail)
        assert "Watching" not in _row_meta(page, ticket.id)


def test_list_row_counts_recurrences(window, ctx: AppContext) -> None:
    from tests.test_ticket_watch import _cpu_episode, _ticket

    page = _tickets_page(window)
    ticket = _ticket(ctx, 1)
    ctx.tickets.note_recurrence(_cpu_episode())
    ctx.tickets.note_recurrence(_cpu_episode())
    page.refresh()
    assert "Came back 2×" in _row_meta(page, ticket.id)


def test_closed_verified_label_in_list(window, ctx: AppContext) -> None:
    from tests.test_ticket_watch import _ticket

    page = _tickets_page(window)
    ticket = _ticket(ctx, 1, status="closed_verified")
    page.refresh()
    page.select_ticket(ticket.id)
    assert "Closed · verified fixed" in _row_meta(page, ticket.id)
    detail = page.detail
    assert detail.status_pill.text() == "Closed · verified fixed"
    assert detail.status_combo.currentText() == "Closed · verified fixed"
    # only a measured re-check may set it: the user can't pick it
    index = detail.status_combo.findData("closed_verified")
    assert not detail.status_combo.model().item(index).isEnabled()
    assert not detail.recheck_button.isVisibleTo(detail)


def _recheck_setup(window, ctx: AppContext, monkeypatch, fake):  # noqa: ANN001, ANN202
    from tests.test_ticket_watch import _ticket

    ctx._verification = fake  # noqa: SLF001
    page = _tickets_page(window)
    ticket = _ticket(ctx, 1)
    page.refresh()
    page.select_ticket(ticket.id)
    notes: list[str] = []
    monkeypatch.setattr(page.services, "notify", notes.append)
    return page, ticket, notes


def test_recheck_button_disabled_while_running(qtbot, window, ctx: AppContext, monkeypatch) -> None:
    import threading

    from tests.test_ticket_watch import FakeVerification

    from app.verification.models import TimelineEvent

    page, ticket, notes = _recheck_setup(window, ctx, monkeypatch,
                                         FakeVerification(verdict=VerificationVerdict.IMPROVED))
    release = threading.Event()
    calls: list[str] = []
    real = ctx.tickets.recheck

    def slow(t, *, on_event=lambda e: None):  # noqa: ANN001, ANN202
        calls.append(t.id)
        on_event(TimelineEvent(at=utc_now(), kind="observing", text="Measuring: 20 s left"))
        assert release.wait(10)
        return real(t, on_event=on_event)

    monkeypatch.setattr(ctx.tickets, "recheck", slow)
    button = page.detail.recheck_button
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
    assert not button.isEnabled()
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)  # a second quick press is ignored
    page._recheck()  # noqa: SLF001 — even called directly, a running check is not started twice
    qtbot.waitUntil(lambda: page.detail.watch_label.text() == "Measuring: 20 s left", timeout=5000)
    page.refresh()  # refreshing the list while it runs keeps the button disabled
    page.select_ticket(ticket.id)
    assert not page.detail.recheck_button.isEnabled()
    release.set()
    qtbot.waitUntil(lambda: notes == ["Verified fixed: ticket closed."], timeout=5000)
    assert calls == [ticket.id]
    assert page.detail.ticket.id == ticket.id and page.detail.ticket.status == "closed_verified"
    assert not page.detail.recheck_button.isVisibleTo(page.detail)
    assert "Closed · verified fixed" in _row_meta(page, ticket.id)


@pytest.mark.parametrize(("verdict", "still", "note"), [
    (VerificationVerdict.IMPROVED, True, "Better, but still high."),
    (VerificationVerdict.UNRESOLVED, True, "Still happening."),
    (VerificationVerdict.INCONCLUSIVE, True, "Couldn't tell: note"),
])
def test_recheck_that_does_not_close_offers_check_again(qtbot, window, ctx: AppContext, monkeypatch,
                                                         verdict, still, note) -> None:
    from tests.test_ticket_watch import FakeVerification

    page, ticket, notes = _recheck_setup(window, ctx, monkeypatch,
                                         FakeVerification(verdict=verdict, still_present=still))
    qtbot.mouseClick(page.detail.recheck_button, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: notes == [note], timeout=5000)
    detail = page.detail
    assert detail.ticket.id == ticket.id and detail.ticket.status == "draft"
    assert detail.recheck_button.isVisibleTo(detail) and detail.recheck_button.isEnabled()
    assert detail.recheck_button.text() == "Check again"


def test_recheck_cancelled_resets_quietly(qtbot, window, ctx: AppContext, monkeypatch) -> None:
    from tests.test_ticket_watch import FakeVerification

    page, ticket, notes = _recheck_setup(window, ctx, monkeypatch, FakeVerification(cancel=True))
    button = page.detail.recheck_button
    qtbot.mouseClick(button, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(button.isEnabled, timeout=5000)
    assert button.text() == "IT says it's fixed – check now" and notes == []
    assert ctx.repos.tickets.get(ticket.id).events == []


def test_list_row_at_recurrence_cap_says_20_plus(window, ctx: AppContext) -> None:
    from tests.test_ticket_watch import _cpu_episode, _ticket

    page = _tickets_page(window)
    ticket = _ticket(ctx, 1)
    for _ in range(21):
        ctx.tickets.note_recurrence(_cpu_episode())
    page.refresh()
    assert "Came back 20+×" in _row_meta(page, ticket.id)


def test_recheck_verified_but_user_changed_status_keeps_it(qtbot, window, ctx: AppContext, monkeypatch) -> None:
    from tests.test_ticket_watch import FakeVerification

    from app.core.models import TicketStatus

    fake = FakeVerification(verdict=VerificationVerdict.IMPROVED)
    page, ticket, notes = _recheck_setup(window, ctx, monkeypatch, fake)
    fake.during = lambda: ctx.tickets.set_status(ticket, TicketStatus.SENT_BY_USER)
    qtbot.mouseClick(page.detail.recheck_button, Qt.MouseButton.LeftButton)
    qtbot.waitUntil(lambda: notes == ["Measured as fixed; your status was kept."], timeout=5000)
    assert ctx.repos.tickets.get(ticket.id).status == "sent_by_user"


def _slow_recheck(ctx: AppContext, monkeypatch):  # noqa: ANN202
    import threading

    release = threading.Event()
    real = ctx.tickets.recheck

    def slow(t, *, on_event=lambda e: None):  # noqa: ANN001, ANN202
        assert release.wait(10)
        return real(t, on_event=on_event)

    monkeypatch.setattr(ctx.tickets, "recheck", slow)
    return release


def test_recheck_finishing_keeps_the_ticket_the_user_moved_to(qtbot, window, ctx: AppContext, monkeypatch) -> None:
    from tests.test_ticket_watch import FakeVerification, _ticket

    page, ticket, notes = _recheck_setup(window, ctx, monkeypatch,
                                         FakeVerification(verdict=VerificationVerdict.IMPROVED))
    other = _ticket(ctx, 2)
    page.refresh()
    page.select_ticket(ticket.id)
    release = _slow_recheck(ctx, monkeypatch)
    qtbot.mouseClick(page.detail.recheck_button, Qt.MouseButton.LeftButton)
    page.select_ticket(other.id)  # the user looks at another ticket while it measures
    assert page.detail.ticket.id == other.id
    button = page.detail.recheck_button
    assert not button.isEnabled() and button.toolTip() == "Another re-check is running."
    release.set()
    qtbot.waitUntil(lambda: notes == ["Verified fixed: ticket closed."], timeout=5000)
    assert page.detail.ticket.id == other.id
    assert page.tickets[page.list.currentRow()].id == other.id
    assert button.isEnabled() and button.toolTip() != "Another re-check is running."
    assert "Closed · verified fixed" in _row_meta(page, ticket.id)
