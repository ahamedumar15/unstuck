"""App shell lifecycle and single-instance behaviour (offscreen Qt)."""

from __future__ import annotations

import subprocess
import sys
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from app.config import LauncherMode
from app.core.models import HealthState
from app.core.orchestrator import AppContext
from app.main import _parse_args
from app.ui.services import PageKey
from app.ui.shell import (
    CLOSE_HINT_KEY,
    FIRST_RUN_KEY,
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

    def make(*, tray_available: bool = False, pin: bool = True) -> AppShell:
        ctx.start_monitoring()
        ctx.engine.min_sampling_s = 0  # mocked monitoring has no time history to wait for
        ctx.engine.evidence_wait_s = 0
        s = AppShell(ctx, quit_app=lambda: quits.append(1), tray_available=tray_available)  # never stops Qt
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
    from PySide6.QtCore import Qt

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


def test_badge_follows_device_health(ctx: AppContext, make_shell, fake_backend) -> None:
    s = make_shell()
    s.start(background=True)
    for _ in range(10):
        ctx.monitoring.tick()
    s._update_badge()  # noqa: SLF001
    assert not s.launcher.dot_visible
    fake_backend.cpu = 96.0
    for _ in range(10):
        ctx.monitoring.tick()
    s._update_badge()  # noqa: SLF001
    assert s.launcher.state is HealthState.ERROR and s.launcher.dot_visible
    assert "CPU" in s.launcher.toolTip()  # the one-line issue
    assert not s.popup.isVisible()  # a red state never opens the chat on its own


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


def test_quit_hides_every_surface_and_stops_the_badge_timer(make_shell, quits) -> None:
    s = make_shell()
    s.start()
    s.open_chat()
    s.quit()
    assert not (s.launcher.isVisible() or s.popup.isVisible() or s.tray.isVisible())
    assert not s.badge_timer.isActive()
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


def test_no_running_copy_means_a_normal_start(qtbot) -> None:
    assert notify_running_instance(_unique_name(), timeout_ms=100) is False


def test_a_stale_socket_does_not_block_listening(qtbot) -> None:
    name = _unique_name()
    first = InstanceServer(name)
    assert first.listening
    second = InstanceServer(name)  # e.g. after a crash: the name is taken over, not refused
    assert second.listening
