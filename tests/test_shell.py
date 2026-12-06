"""App shell lifecycle and single-instance behaviour (offscreen Qt)."""

from __future__ import annotations

import subprocess
import sys
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from PySide6.QtCore import QCoreApplication, QEvent, QObject, Qt, Signal
from PySide6.QtWidgets import QApplication

from app.config import LauncherMode
from app.core.models import HealthState
from app.core.orchestrator import AppContext
from app.core.red_alert import RedKind, RedMonitor
from app.verification.models import Focus
from app.main import _parse_args
from app.ui.components.action_card import CardState
from app.ui.components.chat import MessageRow, Sender
from app.ui.launcher import AlertGlow
from app.ui.services import PageKey
from tests.test_red_alert import Clock, snap
from tests.test_ticket_watch import _ticket as watched_ticket
from app.ui.shell import (
    CLOSE_HINT_KEY,
    FIRST_RUN_KEY,
    HEALTH_POLL_MS,
    LAUNCHER_POSITIONS_KEY,
    POPUP_PINNED_KEY,
    POPUP_SIZE_KEY,
    AppShell,
    should_show_dashboard,
)
from app.ui.single_instance import InstanceServer, notify_running_instance

pytestmark = pytest.mark.gui


@pytest.fixture
def quits() -> list[int]:
    return []


@pytest.fixture
def make_shell(qtbot, ctx: AppContext, quits: list[int]) -> Iterator[Callable[..., AppShell]]:
    made: list[AppShell] = []

    def make(*, tray_available: bool = False, pin: bool = True, **extra) -> AppShell:
        ctx.start_monitoring()
        ctx.engine.min_sampling_s = 0  # mocked monitoring has no time history to wait for
        ctx.engine.evidence_wait_s = 0
        s = AppShell(ctx, quit_app=lambda: quits.append(1), tray_available=tray_available, **extra)  # never stops Qt
        s.dashboard.live_timer.stop()  # tests drive updates explicitly
        for widget in (s.dashboard, s.popup, s.launcher):
            qtbot.addWidget(widget)
        if pin:
            s.popup.set_pinned(True)  # offscreen focus changes would otherwise hide an unpinned popup
        made.append(s)
        return s

    yield make
    for s in made:
        s.quit()  # stops timers and hides the launcher


@pytest.fixture
def shell(qtbot, make_shell) -> AppShell:
    s = make_shell()
    s.show_dashboard()
    qtbot.waitExposed(s.dashboard)
    return s


def _unique_name() -> str:
    # The real app owns "Unstuck.Desktop"; tests must never talk to a copy running on this laptop.
    return f"unstuck-test-{uuid.uuid4().hex}"


# --- lifecycle (T1) ----------------------------------------------------------------------


def test_closing_dashboard_quits_when_nothing_can_reopen_it(shell: AppShell, ctx: AppContext, quits) -> None:
    shell.dashboard.close()
    assert quits == [1]
    assert ctx.monitoring.service is None  # monitoring threads were stopped


def test_closing_dashboard_hides_it_and_keeps_monitoring_running(shell: AppShell, ctx: AppContext, quits) -> None:
    shell.dashboard.hide_on_close = True
    shell.dashboard.close()
    assert not shell.dashboard.isVisible()
    assert quits == []
    assert ctx.monitoring.service is not None

    shell.show_dashboard()
    assert shell.dashboard.isVisible()


def test_quit_stops_monitoring_once(shell: AppShell, ctx: AppContext, quits) -> None:
    shell.dashboard.hide_on_close = True
    shell.quit()
    shell.quit()
    assert quits == [1]
    assert ctx.monitoring.service is None


def test_hidden_dashboard_does_not_run_live_updates(shell: AppShell) -> None:
    calls: list[int] = []
    page = shell.dashboard.pages[shell.dashboard.current]
    page.live_update = lambda: calls.append(1)  # type: ignore[method-assign]
    shell.dashboard.live_update()
    assert calls == [1]
    shell.dashboard.hide_on_close = True
    shell.dashboard.close()
    shell.dashboard.live_update()
    assert calls == [1]


# --- routing to the chat popup (T4, T7) ---------------------------------------------------


def test_navigating_to_the_assistant_opens_the_popup_not_a_page(shell: AppShell) -> None:
    shell.dashboard.navigate(PageKey.ASSISTANT)
    assert shell.popup.isVisible()
    assert shell.dashboard.current is PageKey.OVERVIEW  # the dashboard didn't move


def test_ask_assistant_opens_the_popup_and_sends_the_text_once(shell: AppShell, monkeypatch) -> None:
    sent: list[str] = []
    monkeypatch.setattr(shell.popup.assistant, "send", sent.append)
    shell.dashboard.ask_assistant("My laptop is very slow")
    assert shell.popup.isVisible()
    assert sent == ["My laptop is very slow"]
    shell.popup.assistant.busy = True  # a diagnosis is running: the text isn't sent over it
    shell.dashboard.ask_assistant("again")
    assert sent == ["My laptop is very slow"]


def test_sidebar_ask_button_opens_the_popup(qtbot, shell: AppShell) -> None:
    qtbot.mouseClick(shell.dashboard.sidebar.ask_button, Qt.MouseButton.LeftButton)
    assert shell.popup.isVisible()


def test_open_dashboard_button_in_the_popup_shows_the_dashboard(shell: AppShell) -> None:
    shell.dashboard.hide_on_close = True
    shell.dashboard.close()
    shell.open_chat()
    shell.popup.open_dashboard_requested.emit()
    assert shell.dashboard.isVisible() and not shell.popup.isVisible()


def test_popup_can_navigate_the_dashboard(shell: AppShell) -> None:
    shell.dashboard.hide_on_close = True
    shell.dashboard.close()
    shell.popup.services.navigate(PageKey.TICKETS)  # e.g. "View ticket" in the chat
    assert shell.dashboard.isVisible() and shell.dashboard.current is PageKey.TICKETS


def test_launcher_click_toggles_the_popup_without_reopening_after_a_blur_hide(shell: AppShell) -> None:
    shell.launcher.clicked.emit()
    assert shell.popup.isVisible()
    shell.launcher.clicked.emit()
    assert not shell.popup.isVisible()
    shell.launcher.clicked.emit()  # the same click that just hid it by blur must not reopen it
    assert not shell.popup.isVisible()
    shell._popup_hidden_at = 0.0  # noqa: SLF001 — a later, separate click does
    shell.launcher.clicked.emit()
    assert shell.popup.isVisible()


# --- launcher mode, tray, badge (T5, T6, T8) --------------------------------------------


def test_background_start_shows_only_the_launcher(make_shell) -> None:
    s = make_shell()
    s.start(background=True)
    assert s.launcher.isVisible() and not s.dashboard.isVisible()
    assert s.dashboard.hide_on_close  # something can bring it back, so closing hides


def test_launcher_off_starts_with_the_dashboard_and_closing_quits(ctx: AppContext, make_shell, quits) -> None:
    ctx.update_preferences({"launcher_mode": "off"})
    s = make_shell()
    s.start(background=True)  # never an invisible start
    assert s.dashboard.isVisible() and not s.launcher.isVisible()
    s.dashboard.close()
    assert quits == [1]


def test_tray_only_mode_without_a_tray_falls_back_to_the_launcher(ctx: AppContext, make_shell) -> None:
    ctx.update_preferences({"launcher_mode": "tray"})
    s = make_shell(tray_available=False)
    s.start(background=True)
    assert s.launcher.isVisible()


def test_changing_the_launcher_mode_applies_immediately(ctx: AppContext, make_shell) -> None:
    s = make_shell()
    s.start(background=True)
    ctx.update_preferences({"launcher_mode": "off"})
    assert not s.launcher.isVisible() and not s.dashboard.hide_on_close
    ctx.update_preferences({"launcher_mode": "floating"})
    assert s.launcher.isVisible() and s.dashboard.hide_on_close


def test_menu_has_the_documented_entries_and_they_work(shell: AppShell, quits) -> None:
    actions = {a.text(): a for a in shell.menu.actions() if a.text()}
    assert list(actions) == ["Open chat", "Open dashboard", "Hide floating icon", "Settings", "Quit Unstuck"]
    actions["Open chat"].trigger()
    assert shell.popup.isVisible()
    shell.dashboard.hide_on_close = True
    shell.dashboard.close()
    actions["Settings"].trigger()
    assert shell.dashboard.isVisible() and shell.dashboard.current is PageKey.SETTINGS
    actions["Quit Unstuck"].trigger()
    assert quits == [1]


def _floating_action(shell: AppShell):  # noqa: ANN202
    return next(a for a in shell.menu.actions() if a.text().endswith("floating icon"))


def test_floating_icon_menu_item_says_what_the_click_does(ctx: AppContext, make_shell) -> None:
    s = make_shell(tray_available=True)
    s.start(background=True)
    toggle = _floating_action(s)
    assert toggle.text() == "Hide floating icon" and not toggle.isCheckable() and toggle.isEnabled()
    toggle.trigger()
    assert ctx.settings.launcher_mode is LauncherMode.TRAY and not s.launcher.isVisible()
    assert toggle.text() == "Show floating icon"  # the same item now offers the opposite
    toggle.trigger()
    assert ctx.settings.launcher_mode is LauncherMode.FLOATING and s.launcher.isVisible()
    assert toggle.text() == "Hide floating icon"


def test_the_label_follows_a_change_made_in_settings(ctx: AppContext, make_shell) -> None:
    s = make_shell(tray_available=True)
    s.start(background=True)
    ctx.update_preferences({"launcher_mode": "tray"})
    assert _floating_action(s).text() == "Show floating icon"


def test_without_a_tray_the_floating_icon_cannot_be_hidden(make_shell) -> None:
    s = make_shell(tray_available=False)
    s.start(background=True)
    assert not _floating_action(s).isEnabled()  # it is the only way back in


def test_dot_reacts_at_once_but_one_busy_reading_never_glows(ctx: AppContext, make_shell, fake_backend) -> None:
    s = make_shell()
    s.start(background=True)
    for _ in range(10):
        ctx.monitoring.tick()
    s._update_health()  # noqa: SLF001
    assert not s.launcher.dot_visible
    fake_backend.cpu = 96.0
    for _ in range(10):
        ctx.monitoring.tick()
    s._update_health()  # noqa: SLF001
    # The dot follows the reading at once (CPU 96% is red), but one reading never glows: it must stay red for 3 s.
    assert s.launcher.state is HealthState.ERROR and s.launcher.dot_visible
    assert "CPU" in s.launcher.toolTip()  # the one-line issue
    assert not s.popup.isVisible() and s.launcher.alert_glow is AlertGlow.OFF


def test_first_run_shows_the_dashboard_once(ctx: AppContext, make_shell) -> None:
    first = make_shell()
    first.start()
    assert first.dashboard.isVisible()
    assert ctx.repos.preferences.get_all()[FIRST_RUN_KEY] is True
    first.dashboard.hide()
    second = make_shell()
    second.start()  # not the first run any more, and start-in-background is on by default
    assert not second.dashboard.isVisible() and second.launcher.isVisible()


def test_first_close_into_the_background_says_the_app_is_still_running(shell: AppShell, monkeypatch) -> None:
    messages: list[tuple] = []
    monkeypatch.setattr(shell.tray, "isVisible", lambda: True)
    monkeypatch.setattr(shell.tray, "showMessage", lambda *args: messages.append(args))
    shell.dashboard.hide_on_close = True
    shell.dashboard.close()
    shell.show_dashboard()
    shell.dashboard.close()
    assert len(messages) == 1 and "still running" in messages[0][0]
    assert ctx_pref(shell, CLOSE_HINT_KEY) is True


def ctx_pref(shell: AppShell, key: str):  # noqa: ANN202
    return shell.ctx.repos.preferences.get_all().get(key)


def test_ui_state_is_remembered_without_settings_noise(ctx: AppContext, make_shell) -> None:
    s = make_shell(pin=False)
    s.launcher.position_changed.emit("Screen 1", 1500, 300)
    s.popup.size_changed.emit(420, 640)
    s.popup.set_pinned(True)
    saved = ctx.repos.preferences.get_all()
    assert saved[LAUNCHER_POSITIONS_KEY] == {"Screen 1": [1500, 300]}
    assert saved[POPUP_SIZE_KEY] == [420, 640] and saved[POPUP_PINNED_KEY] is True
    # Dragging the icon must not look like a settings change (no audit row, no page refresh).
    assert "settings.changed" not in {e.event_type for e in ctx.audit.list_recent(50)}
    again = make_shell(pin=False)
    assert again.popup.pinned and again._positions == {"Screen 1": [1500, 300]}  # noqa: SLF001


def test_quit_hides_every_surface_and_stops_the_health_timer(make_shell, quits) -> None:
    s = make_shell()
    s.start()
    s.open_chat()
    s.quit()
    assert not (s.launcher.isVisible() or s.popup.isVisible() or s.tray.isVisible())
    assert not s.health_timer.isActive()
    assert quits == [1]


def test_background_flag_is_accepted() -> None:
    assert _parse_args(["--background"]).background is True
    assert _parse_args([]).background is False


# --- start-up rules (T10) ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("background", "first_run", "start_in_background", "mode", "expected"),
    [
        (False, True, True, LauncherMode.FLOATING, True),  # new users see the dashboard once
        (False, False, True, LauncherMode.FLOATING, False),  # then it starts as just the icon
        (False, False, False, LauncherMode.FLOATING, True),  # unless they turned that off
        (True, True, False, LauncherMode.FLOATING, False),  # --background always skips it
        (True, False, True, LauncherMode.TRAY, False),
        (False, False, True, LauncherMode.OFF, True),  # never start invisible
        (True, False, True, LauncherMode.OFF, True),
    ],
)
def test_start_up_rules(background, first_run, start_in_background, mode, expected) -> None:
    assert should_show_dashboard(
        background=background, first_run=first_run, start_in_background=start_in_background, launcher_mode=mode,
    ) is expected


# --- the app ending without the Quit menu: Windows sign-out and shutdown (review #5) ---------------------


class FakeApp(QObject):
    """Just the signal Qt emits when the event loop is ending, however it ended."""

    aboutToQuit = Signal()  # noqa: N815


def stopped_records(ctx: AppContext) -> list:
    return [e for e in ctx.audit.list_recent(200) if e.event_type == "app.stopped"]


def test_the_app_ending_without_the_quit_menu_runs_the_same_cleanup(make_shell, ctx: AppContext, quits: list[int]) -> None:
    from app.main import stop_when_app_ends

    s = make_shell()
    s.start(background=True)
    app = FakeApp()
    stop_when_app_ends(app, s)
    assert not stopped_records(ctx)
    app.aboutToQuit.emit()  # what Qt does when Windows signs out or shuts down
    assert len(stopped_records(ctx)) == 1 and quits == [1]
    app.aboutToQuit.emit()  # and again, or the Quit menu on top: nothing is done twice
    s.quit()
    assert len(stopped_records(ctx)) == 1


def test_shutting_the_context_down_twice_writes_one_record_and_cancels_checks_once(
        ctx: AppContext, monkeypatch: pytest.MonkeyPatch) -> None:
    cancelled: list[int] = []
    monkeypatch.setattr(type(ctx.verification), "cancel", lambda self: cancelled.append(1))
    ctx.shutdown()
    ctx.shutdown()
    assert len(stopped_records(ctx)) == 1 and cancelled == [1]


# --- red alert: glow and a fix prepared in the background once a limit stays red -----------------------


class Feed:
    """A controllable snapshot source and clock for the red-alert rule."""

    def __init__(self) -> None:
        self.clock = Clock()
        self.snapshot = snap()

    def __call__(self):  # noqa: ANN204
        return self.snapshot


@pytest.fixture
def feed() -> Feed:
    return Feed()


@pytest.fixture
def alerts(make_shell, feed: Feed) -> AppShell:
    s = make_shell(snapshots=feed, red=RedMonitor(feed.clock))
    s.start(background=True)
    return s


POLL_S = HEALTH_POLL_MS / 1000


def run(s: AppShell, feed: Feed, snapshot, seconds: float) -> None:  # noqa: ANN001
    """Poll like the timer does (every POLL_S seconds), with ``snapshot`` as the reading."""
    feed.snapshot = snapshot
    for _ in range(round(seconds / POLL_S)):
        s._update_health()  # noqa: SLF001
        feed.clock.now += POLL_S


def busy_teams(ctx: AppContext, fake_backend) -> None:  # noqa: ANN001
    """The mocked laptop really is pegged by Teams.exe, so the offline rules recommend closing it."""
    fake_backend.procs[0] = fake_backend.procs[0].__class__(pid=10, name="Teams.exe", cpu_percent=400.0,
                                                            rss_bytes=900 * 1024**2, memory_percent=5.5)
    fake_backend.cpu = 96.0
    for _ in range(10):
        ctx.monitoring.tick()


MAXED = snap(cpu=100.0)  # CPU over its red limit: it glows once that has lasted 3 s
LOW_MEMORY = snap(free_gb=0.3)


def texts(chat) -> list[str]:  # noqa: ANN001
    QApplication.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)  # removed rows are deleted later
    return [row.text_label.text() for row in chat.findChildren(MessageRow)]


def prepared_for(s: AppShell, qtbot, kind: RedKind):  # noqa: ANN201
    qtbot.waitUntil(lambda: kind in s._prepared, timeout=8000)  # noqa: SLF001
    return s._prepared[kind]  # noqa: SLF001


def test_a_one_reading_spike_turns_the_dot_red_at_once_but_does_not_glow_or_prepare(alerts: AppShell, feed: Feed) -> None:
    run(alerts, feed, snap(cpu=100.0), 3)  # one poll, then it is over
    assert alerts.launcher.state is HealthState.ERROR and alerts.launcher.dot_visible  # the dot reacts at once
    assert alerts.launcher.alert_glow is AlertGlow.OFF and not alerts._prepared and not alerts._preparing  # noqa: SLF001
    run(alerts, feed, snap(), 12)
    assert alerts.launcher.alert_glow is AlertGlow.OFF and not alerts._preparing  # noqa: SLF001


def test_the_glow_starts_within_four_seconds_even_if_the_problem_began_just_after_a_poll(
        alerts: AppShell, feed: Feed) -> None:
    """Review S-d: with polls every 3 s a problem that began just after one was first seen up to 3 s later and
    then had to last 3 s more: about 6 s. Polling every second brings the worst case to about 4 s."""
    feed.snapshot = snap()
    alerts._update_health()  # noqa: SLF001 — a calm poll
    calm_at = feed.clock.now
    onset = calm_at + 0.1  # the CPU goes over its limit just after that poll
    feed.snapshot = MAXED
    for i in range(1, 15):
        feed.clock.now = calm_at + i * POLL_S
        alerts._update_health()  # noqa: SLF001
        if alerts.launcher.alert_glow is not AlertGlow.OFF:
            break
    else:
        pytest.fail("it never glowed")
    seconds_after_onset = feed.clock.now - onset
    assert 3.0 <= seconds_after_onset <= 4.0  # held for the 3 s it promises, and no more than a poll longer


def test_it_glows_once_the_red_has_lasted_three_seconds(alerts: AppShell, feed: Feed) -> None:
    run(alerts, feed, snap(cpu=100.0), 3)
    assert alerts.launcher.alert_glow is AlertGlow.OFF
    run(alerts, feed, snap(cpu=100.0), 3)  # the second reading in a row: 3 s in the red
    assert alerts.launcher.alert_glow is AlertGlow.PULSE
    assert alerts._preparing  # noqa: SLF001 — and the fix is being prepared


@pytest.mark.parametrize(("snapshot", "kind"), [
    (snap(cpu=90.0), RedKind.CPU),
    (snap(free_gb=1.2), RedKind.MEMORY),  # 92.5% of 16 GB used
    (snap(disk_total_gb=100.0, disk_free_gb=5.0), RedKind.DISK),  # 95% full
])
def test_each_limit_starts_the_alert_and_just_under_does_not(alerts: AppShell, feed: Feed, snapshot, kind) -> None:
    run(alerts, feed, snapshot, 9)
    assert {p.kind for p in alerts.red.active} == {kind} and alerts.launcher.alert_glow is AlertGlow.PULSE


def test_a_lasting_problem_turns_the_dot_red_and_the_icon_pulses(alerts: AppShell, feed: Feed) -> None:
    run(alerts, feed, MAXED, 12)
    assert alerts.launcher.state is HealthState.ERROR
    assert alerts.launcher.alert_glow is AlertGlow.PULSE
    assert not alerts.popup.isVisible()  # an alert never opens the chat by itself


def test_the_fix_is_prepared_in_the_background_and_nothing_runs(qtbot, alerts, feed, ctx, fake_backend) -> None:
    busy_teams(ctx, fake_backend)
    run(alerts, feed, MAXED, 12)
    prepared = prepared_for(alerts, qtbot, RedKind.CPU)
    assert prepared.diagnosis.recommended_action_id == "close_app" and prepared.preview is not None
    assert prepared.preview.session_id == prepared.session_id  # its approval and history belong to the session
    assert ctx.monitoring._real_ops.calls == []  # noqa: SLF001 — a dry run only
    assert not alerts.popup.isVisible()


def test_clicking_the_icon_shows_the_ready_card_in_a_fresh_conversation(qtbot, alerts, feed, ctx, fake_backend) -> None:
    busy_teams(ctx, fake_backend)
    chat = alerts.popup.assistant
    chat._append(MessageRow(Sender.USER, "an earlier question"))  # noqa: SLF001
    run(alerts, feed, MAXED, 12)
    prepared = prepared_for(alerts, qtbot, RedKind.CPU)
    alerts.launcher.clicked.emit()
    assert alerts.popup.isVisible()
    shown = texts(chat)
    assert "an earlier question" not in shown  # a fresh conversation
    assert prepared.intro in shown  # Unstuck's own message comes first
    [card] = chat.diagnosis_cards
    assert card.diagnosis.issue_category.value == "high_cpu"
    [flow] = [f for flows in chat.action_flows.values() for f in flows]
    assert flow.card.state is CardState.PREVIEW and flow.card.preview is prepared.preview  # ready: no waiting
    assert alerts.launcher.alert_glow is AlertGlow.STEADY  # seen: it stops pulsing
    assert ctx.monitoring._real_ops.calls == []  # noqa: SLF001


def test_the_chat_intro_says_what_unstuck_noticed(qtbot, alerts, feed, ctx, fake_backend) -> None:
    busy_teams(ctx, fake_backend)
    run(alerts, feed, MAXED, 12)
    prepared = prepared_for(alerts, qtbot, RedKind.CPU)
    alerts.open_chat()
    assert prepared.intro.startswith("I noticed a serious problem: CPU usage is very high")
    assert prepared.intro in texts(alerts.popup.assistant)


def test_a_conversation_with_work_in_flight_is_not_wiped(qtbot, alerts, feed, ctx, fake_backend) -> None:
    busy_teams(ctx, fake_backend)
    chat = alerts.popup.assistant
    chat._append(MessageRow(Sender.USER, "keep me"))  # noqa: SLF001
    chat.busy = True  # a diagnosis is running in this conversation
    run(alerts, feed, MAXED, 12)
    prepared = prepared_for(alerts, qtbot, RedKind.CPU)
    alerts.open_chat()
    assert "keep me" in texts(chat) and prepared.intro in texts(chat)  # the card was added below, nothing removed
    assert len(chat.diagnosis_cards) == 1


def test_if_the_chat_is_already_open_the_card_is_added_without_wiping_it(qtbot, alerts, feed, ctx, fake_backend) -> None:
    busy_teams(ctx, fake_backend)
    alerts.open_chat()
    chat = alerts.popup.assistant
    chat._append(MessageRow(Sender.USER, "what you are reading"))  # noqa: SLF001
    run(alerts, feed, MAXED, 12)
    qtbot.waitUntil(lambda: len(chat.diagnosis_cards) == 1, timeout=8000)
    assert "what you are reading" in texts(chat)


def test_a_prepared_card_is_dropped_if_the_problem_clears_first(qtbot, alerts, feed, ctx, fake_backend) -> None:
    busy_teams(ctx, fake_backend)
    chat = alerts.popup.assistant
    chat._append(MessageRow(Sender.USER, "still here"))  # noqa: SLF001
    run(alerts, feed, MAXED, 12)
    prepared_for(alerts, qtbot, RedKind.CPU)
    run(alerts, feed, snap(), 60)  # it went away before anyone looked
    assert not alerts._prepared and alerts.launcher.alert_glow is AlertGlow.OFF  # noqa: SLF001
    alerts.open_chat()
    assert chat.diagnosis_cards == [] and "still here" in texts(chat)  # the chat was left alone


def test_the_glow_pulses_until_the_chat_is_opened_then_stays_steady_until_it_clears(alerts, feed) -> None:
    run(alerts, feed, MAXED, 12)
    assert alerts.launcher.alert_glow is AlertGlow.PULSE
    alerts.open_chat()
    assert alerts.launcher.alert_glow is AlertGlow.STEADY
    alerts.popup.hide()
    run(alerts, feed, MAXED, 30)
    assert alerts.launcher.alert_glow is AlertGlow.STEADY  # still in trouble: the icon stays honest
    run(alerts, feed, snap(), 12)
    assert alerts.launcher.alert_glow is AlertGlow.OFF and not alerts.launcher.dot_visible
    run(alerts, feed, MAXED, 12)  # a new episode catches the eye again
    assert alerts.launcher.alert_glow is AlertGlow.PULSE


def test_a_second_problem_makes_the_glow_pulse_again(alerts, feed) -> None:
    run(alerts, feed, MAXED, 12)
    alerts.open_chat()
    alerts.popup.hide()
    assert alerts.launcher.alert_glow is AlertGlow.STEADY
    run(alerts, feed, snap(cpu=100.0, free_gb=0.3), 45)  # memory is now critical too
    assert alerts.launcher.alert_glow is AlertGlow.PULSE


def test_asking_a_question_does_not_swallow_the_prepared_card(qtbot, alerts, feed, ctx, fake_backend, monkeypatch) -> None:
    busy_teams(ctx, fake_backend)
    run(alerts, feed, MAXED, 12)
    prepared_for(alerts, qtbot, RedKind.CPU)
    sent: list[str] = []
    monkeypatch.setattr(alerts.popup.assistant, "send", sent.append)
    alerts.ask_chat("a specific question")
    assert sent == ["a specific question"] and RedKind.CPU in alerts._prepared  # noqa: SLF001
    alerts.popup.hide()
    alerts.ask_chat("")  # the sidebar's "Ask Unstuck" just opens the chat: now the card shows
    assert RedKind.CPU not in alerts._prepared and alerts.popup.assistant.diagnosis_cards  # noqa: SLF001


def test_opening_the_chat_for_an_alert_keeps_a_fix_that_is_waiting_for_approval(
        qtbot, alerts, feed, ctx: AppContext, fake_backend) -> None:
    """Review #3: a fix card waiting for APPROVE was not counted as work in progress, so the chat was wiped."""
    busy_teams(ctx, fake_backend)
    run(alerts, feed, MAXED, 12)
    prepared_for(alerts, qtbot, RedKind.CPU)
    page = alerts.popup.assistant
    page.send("My laptop is very slow")  # an ordinary conversation whose fix is waiting for the button
    qtbot.waitUntil(lambda: bool(page.diagnosis_cards) and not page.busy, timeout=8000)
    qtbot.waitUntil(lambda: bool(page.action_cards) and all(c.state is CardState.PREVIEW for c in page.action_cards),
                    timeout=8000)
    [fix] = page.action_cards
    assert page.has_work_in_flight()  # a waiting fix counts
    alerts.open_chat()  # the alert's prepared card arrives now
    messages = texts(page)
    assert "My laptop is very slow" in messages  # the conversation was not replaced
    assert len(page.diagnosis_cards) == 2 and fix.state is CardState.PREVIEW  # the old card is still there, waiting
    assert fix in page.action_cards


def test_an_alert_card_arriving_during_your_diagnosis_does_not_end_it(
        qtbot, alerts, feed, ctx: AppContext, fake_backend) -> None:
    """Second review: adding the alert's card cleared "Measuring your laptop" and re-enabled Send while the user's own
    diagnosis was still running, so a second one could be started on top of it."""
    busy_teams(ctx, fake_backend)
    run(alerts, feed, MAXED, 12)
    prepared_for(alerts, qtbot, RedKind.CPU)
    page = alerts.popup.assistant
    page.send("My laptop is very slow")  # the diagnosis is running in the background
    assert page.busy and page.thinking is not None
    alerts.open_chat()  # the alert's card arrives now
    assert page.busy and page.thinking is not None  # still measuring, and Send is still off
    qtbot.waitUntil(lambda: not page.busy, timeout=8000)  # the user's diagnosis finishes
    assert page.thinking is None and len(page.diagnosis_cards) == 2  # and both cards are there


def test_a_conversation_with_nothing_waiting_is_replaced_by_the_alert(
        qtbot, alerts, feed, ctx: AppContext, fake_backend) -> None:
    busy_teams(ctx, fake_backend)
    run(alerts, feed, MAXED, 12)
    prepared_for(alerts, qtbot, RedKind.CPU)
    page = alerts.popup.assistant
    page.send("hello")  # small talk: nothing running, nothing waiting
    assert not page.has_work_in_flight()
    alerts.open_chat()
    assert "hello" not in texts(page) and len(page.diagnosis_cards) == 1  # a fresh conversation, as designed


def test_alerts_off_in_settings_keep_the_red_dot_but_no_glow_and_no_preparing(alerts, feed, ctx: AppContext) -> None:
    ctx.update_preferences({"critical_alerts_enabled": False})
    run(alerts, feed, MAXED, 12)
    assert alerts.launcher.state is HealthState.ERROR  # the dot stays honest
    assert alerts.launcher.alert_glow is AlertGlow.OFF and not alerts._prepared and not alerts._preparing  # noqa: SLF001


def test_switching_alerts_off_stops_the_glow_and_on_prepares_for_a_problem_already_confirmed(
        qtbot, alerts, feed, ctx: AppContext, fake_backend) -> None:
    busy_teams(ctx, fake_backend)
    run(alerts, feed, MAXED, 12)
    assert alerts.launcher.alert_glow is AlertGlow.PULSE
    ctx.update_preferences({"critical_alerts_enabled": False})
    assert alerts.launcher.alert_glow is AlertGlow.OFF and not alerts._prepared  # noqa: SLF001
    ctx.update_preferences({"critical_alerts_enabled": True})  # the problem is still there
    assert alerts.launcher.alert_glow is AlertGlow.PULSE
    prepared_for(alerts, qtbot, RedKind.CPU)


def test_changing_an_unrelated_setting_during_a_red_alert_does_not_prepare_it_again(
        qtbot, alerts, feed, ctx: AppContext, fake_backend) -> None:
    """Review #2: any settings change used to re-prepare every red problem: a second card and a second session."""
    busy_teams(ctx, fake_backend)
    run(alerts, feed, MAXED, 12)
    prepared_for(alerts, qtbot, RedKind.CPU)
    alerts.open_chat()  # the prepared card is shown once
    page = alerts.popup.assistant
    assert len(page.diagnosis_cards) == 1 and not alerts._prepared  # noqa: SLF001
    sessions = len(ctx.repos.sessions.recent_activity(50))
    for change in ({"voice_speak_replies": True}, {"language": "si"}, {"gemini_voice_mode_enabled": True},
                   {"language": "en"}):
        ctx.update_preferences(change)  # none of these is about alerts
    qtbot.wait(400)  # a wrong re-preparation would finish in the background by now
    assert not alerts._preparing and not alerts._prepared  # noqa: SLF001
    assert len(ctx.repos.sessions.recent_activity(50)) == sessions  # no second session written
    alerts.popup.hide()
    alerts.open_chat()
    assert len(page.diagnosis_cards) == 1  # and no second card


def test_switching_alerts_off_and_on_does_not_show_a_card_that_was_already_shown(
        qtbot, alerts, feed, ctx: AppContext, fake_backend) -> None:
    """Second review: showing a card forgot it had been shown, so switching alerts off and on while the problem was
    still red prepared it again: a second card and a second session row."""
    busy_teams(ctx, fake_backend)
    run(alerts, feed, MAXED, 12)
    prepared_for(alerts, qtbot, RedKind.CPU)
    alerts.open_chat()  # the card is shown once
    page = alerts.popup.assistant
    assert len(page.diagnosis_cards) == 1
    sessions = len(ctx.repos.sessions.recent_activity(50))
    ctx.update_preferences({"critical_alerts_enabled": False})
    ctx.update_preferences({"critical_alerts_enabled": True})  # the same problem is still red
    qtbot.wait(400)  # a wrong re-preparation would finish in the background by now
    assert not alerts._preparing and not alerts._prepared  # noqa: SLF001
    assert len(ctx.repos.sessions.recent_activity(50)) == sessions
    alerts.popup.hide()
    alerts.open_chat()
    assert len(page.diagnosis_cards) == 1
    # a new episode (it cleared, then went red again) is a new problem and gets its own card
    run(alerts, feed, snap(), 12)
    assert alerts.launcher.alert_glow is AlertGlow.OFF
    run(alerts, feed, MAXED, 12)
    qtbot.waitUntil(lambda: len(page.diagnosis_cards) == 2, timeout=8000)  # the chat is open: shown at once


def test_nothing_is_prepared_when_the_rules_see_nothing_to_act_on(qtbot, alerts, feed) -> None:
    # The reading says CPU is pegged but the mocked laptop is calm, so there is nothing honest to show.
    run(alerts, feed, MAXED, 12)
    qtbot.waitUntil(lambda: not alerts._preparing, timeout=8000)  # noqa: SLF001
    assert not alerts._prepared  # noqa: SLF001
    assert alerts.launcher.alert_glow is AlertGlow.PULSE  # the glow still shows; the chat just opens normally
    alerts.open_chat()
    assert alerts.popup.assistant.diagnosis_cards == []


# --- single instance (T2) ----------------------------------------------------------------


def test_second_launch_asks_the_running_copy_to_show(qtbot) -> None:
    name = _unique_name()
    server = InstanceServer(name)
    assert server.listening
    # A real second launch is another process: the client blocks while it connects, so running it
    # in this thread would starve the server.
    code = (
        "import sys; from PySide6.QtCore import QCoreApplication; QCoreApplication([]); "
        "from app.ui.single_instance import notify_running_instance as n; sys.exit(0 if n(sys.argv[1]) else 1)"
    )
    try:
        with qtbot.waitSignal(server.show_requested, timeout=15000):
            client = subprocess.Popen([sys.executable, "-c", code, name], cwd=Path(__file__).resolve().parent.parent)
        assert client.wait(timeout=15) == 0
    finally:
        server.close()
        qtbot.wait(50)


def test_a_launch_during_startup_still_opens_the_chat(qtbot) -> None:
    """The running copy listens before its slow startup (bootstrap, building the windows) and only reads once its
    event loop runs. A second launch in that window used to write, disconnect and exit, and the request was lost."""
    import time

    name = _unique_name()
    server = InstanceServer(name)
    code = (
        "import sys; from PySide6.QtCore import QCoreApplication; QCoreApplication([]); "
        "from app.ui.single_instance import notify_running_instance as n; sys.exit(0 if n(sys.argv[1]) else 1)"
    )
    client = subprocess.Popen([sys.executable, "-c", code, name], cwd=Path(__file__).resolve().parent.parent)
    try:
        time.sleep(2.0)  # startup: no event loop yet, nothing can be read
        opened: list[int] = []
        server.on_show(lambda: opened.append(1))  # main.py: instance_server.on_show(shell.open_chat)
        qtbot.waitUntil(lambda: opened == [1], timeout=15000)
        assert client.wait(timeout=15) == 0
    finally:
        client.kill()
        server.close()
        qtbot.wait(50)


def test_no_running_copy_means_a_normal_start(qtbot) -> None:
    assert notify_running_instance(_unique_name(), timeout_ms=100) is False


def test_a_stale_socket_does_not_block_listening(qtbot) -> None:
    name = _unique_name()
    first = InstanceServer(name)
    assert first.listening
    second = InstanceServer(name)  # e.g. after a crash: the name is taken over, not refused
    assert second.listening


# --- a prepared card must match its own problem, and appear once ------------------------------


def _diagnosis(category: str, lang: str = "en"):  # noqa: ANN202
    from app.diagnosis.schema import Diagnosis, IssueCategory, Severity

    return Diagnosis(issue_category=IssueCategory(category), severity=Severity.HIGH, likely_contributing_factor="x",
                     confidence=0.8, explanation="x", limitations=[], language=lang, intents=[])


def test_a_diagnosis_about_a_different_problem_is_not_shown_for_this_one(qtbot, alerts, feed, ctx, monkeypatch) -> None:
    # CPU is critical, but the rules' most urgent finding is the disk: no CPU card (no wrong fix, no duplicate).
    monkeypatch.setattr(ctx.engine, "diagnose", lambda question, lang: _diagnosis("low_disk"))
    run(alerts, feed, MAXED, 12)
    qtbot.waitUntil(lambda: not alerts._preparing, timeout=8000)  # noqa: SLF001
    assert not alerts._prepared and alerts.launcher.alert_glow is AlertGlow.PULSE  # noqa: SLF001


# --- the fix card is retried while the problem lasts ---------------------------------------------


def _settle(qtbot, s: AppShell) -> None:  # noqa: ANN001
    qtbot.waitUntil(lambda: not s._preparing, timeout=8000)  # noqa: SLF001


def test_the_card_is_retried_until_the_rules_see_the_problem(qtbot, alerts, feed, ctx, fake_backend, monkeypatch) -> None:
    busy_teams(ctx, fake_backend)
    real, calls = ctx.engine.diagnose, []

    def diagnose(question, lang):  # noqa: ANN001, ANN202
        calls.append(1)
        return _diagnosis("no_issue_detected") if len(calls) < 3 else real(question, lang)  # not seen at first

    monkeypatch.setattr(ctx.engine, "diagnose", diagnose)
    feed.snapshot = MAXED
    for _ in range(30):  # polls, letting each background attempt finish
        run(alerts, feed, MAXED, 3)
        _settle(qtbot, alerts)
        if RedKind.CPU in alerts._prepared:  # noqa: SLF001
            break
    assert RedKind.CPU in alerts._prepared and len(calls) == 3  # noqa: SLF001
    assert alerts.launcher.alert_glow is AlertGlow.PULSE  # the glow never waited for the card


def test_it_gives_up_after_a_few_tries_but_the_glow_stays(qtbot, alerts, feed, ctx, monkeypatch) -> None:
    calls: list[int] = []
    monkeypatch.setattr(ctx.engine, "diagnose", lambda question, lang: (calls.append(1), _diagnosis("no_issue_detected"))[1])
    for _ in range(60):
        run(alerts, feed, MAXED, 3)
        _settle(qtbot, alerts)
    assert len(calls) == 5 and not alerts._prepared  # noqa: SLF001 — the first try and four retries
    assert alerts.launcher.alert_glow is AlertGlow.PULSE
    run(alerts, feed, snap(), 12)  # it clears; a later episode starts counting again
    assert alerts.launcher.alert_glow is AlertGlow.OFF and not alerts._retry_at  # noqa: SLF001


# --- keep watching: each red episode is logged against the watched tickets about it ---------------------


def test_red_episode_logs_recurrence_with_alerts_off(alerts, feed, ctx: AppContext) -> None:
    """Turning alerts off stops the glow and the prepared fix, not the ticket's log."""
    ctx.update_preferences({"critical_alerts_enabled": False})
    ticket = watched_ticket(ctx, 1)
    run(alerts, feed, MAXED, 2)  # not red for long enough yet
    assert ctx.repos.tickets.count_events(ticket.id, "recurrence") == 0
    run(alerts, feed, MAXED, 12)  # one episode, however long it lasts
    [event] = ctx.repos.tickets.events(ticket.id)
    assert event["kind"] == "recurrence" and event["details"]["message"].startswith("The CPU is at 100%.")
    assert alerts.launcher.alert_glow is AlertGlow.OFF and not alerts._preparing  # noqa: SLF001
    run(alerts, feed, snap(), 12)  # it clears, then comes back: a second episode
    run(alerts, feed, MAXED, 6)
    assert ctx.repos.tickets.count_events(ticket.id, "recurrence") == 2


def test_disk_recurrence_is_logged_only_on_the_ticket_drive(alerts, feed, ctx: AppContext) -> None:
    on_c = watched_ticket(ctx, 1, Focus.DISK, mount="C:\\")
    on_d = watched_ticket(ctx, 2, Focus.DISK, mount="D:\\")
    run(alerts, feed, snap(disk_total_gb=100.0, disk_free_gb=5.0), 9)  # drive C: is 95% full
    assert [p.mount for p in alerts.red.active] == ["C:\\"]
    assert ctx.repos.tickets.count_events(on_c.id, "recurrence") == 1
    assert ctx.repos.tickets.count_events(on_d.id, "recurrence") == 0


def test_recurrence_errors_never_break_shell(alerts, feed, ctx: AppContext, monkeypatch, caplog) -> None:
    def broken(problem, mount=None):  # noqa: ANN001, ANN202
        raise RuntimeError("database is locked")

    monkeypatch.setattr(ctx.tickets, "note_recurrence", broken)
    run(alerts, feed, MAXED, 12)
    assert alerts.launcher.state is HealthState.ERROR and alerts.launcher.alert_glow is AlertGlow.PULSE
    assert alerts._preparing or alerts._prepared  # noqa: SLF001 — the alert went on as usual
    assert "database is locked" in caplog.text  # logged, not raised
