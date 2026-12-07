"""App shell: owns the dashboard, chat popup, floating launcher and tray icon, and the app lifecycle.

Closing the dashboard no longer ends the app: while a launcher or tray can bring it back, the
dashboard just hides and monitoring keeps running. The app ends only through ``quit()``.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QPoint, QRect, QTimer
from PySide6.QtGui import QAction, QGuiApplication
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from app import APP_NAME
from app.config import LauncherMode
from app.core.assessment import assess_snapshot
from app.core.errors import ConfigError
from app.core.events import Event, EventNames
from app.core.models import HealthState, SystemSnapshot
from app.core.orchestrator import AppContext
from app.core.red_alert import RedKind, RedMonitor, RedProblem, RedState
from app.ui.chat_popup import ChatPopup
from app.ui.icons import app_icon
from app.ui.launcher import DEFAULT_TIP, AlertGlow, FloatingLauncher
from app.ui.main_window import MainWindow
from app.ui.prepared_alert import PreparedAlert, prepare
from app.ui.services import PageKey, UiServices

logger = logging.getLogger(__name__)

# UI state kept beside the preferences (not editable settings, so no audit row and no SETTINGS_CHANGED).
FIRST_RUN_KEY = "ui_first_run_done"
CLOSE_HINT_KEY = "ui_close_hint_shown"
LAUNCHER_POSITIONS_KEY = "ui_launcher_positions"
POPUP_SIZE_KEY = "ui_popup_size"
POPUP_PINNED_KEY = "ui_popup_pinned"

# The health dot and the red-alert rule are polled (nothing publishes health). A limit must stay red for 3 s
# counted from the first poll that sees it, so polling every 3 s meant up to 6 s before the glow; the collectors
# already sample CPU and memory every second, so one poll per second brings the worst case to about 4 s.
HEALTH_POLL_MS = 1000
REOPEN_GUARD_S = 0.3  # a click that just hid the popup (by blur) must not immediately reopen it
# The diagnosis rules judge the last 30 s, so right after the 3 s trigger they may not see the problem yet. The
# fix card is then retried every few polls while it lasts, and given up after about 45 s.
RETRY_POLLS = 9  # polls between tries: about 9 s
MAX_ATTEMPTS = 5


def should_show_dashboard(*, background: bool, first_run: bool, start_in_background: bool,
                          launcher_mode: LauncherMode) -> bool:
    """Whether a start opens the dashboard.

    A start is never invisible: with the launcher off nothing else could bring the app back, so the
    dashboard always opens. Otherwise ``--background`` skips it, and a plain start shows it only on the
    first run or when the user turned "start in background" off.
    """
    if launcher_mode is LauncherMode.OFF:
        return True
    if background:
        return False
    return first_run or not start_in_background


def _size_from(value: object) -> tuple[int, int]:
    if isinstance(value, list) and len(value) == 2 and all(isinstance(v, int) and v > 0 for v in value):
        return value[0], value[1]
    return 400, 600


class AppShell(QObject):
    def __init__(self, ctx: AppContext, *, quit_app: Callable[[], None] = QApplication.quit,
                 tray_available: bool | None = None, red: RedMonitor | None = None,
                 snapshots: Callable[[], SystemSnapshot | None] | None = None,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._quit_app = quit_app  # injectable so tests never stop the real event loop
        self._snapshots = snapshots or (lambda: ctx.data_source.snapshot())
        self._tray_available = QSystemTrayIcon.isSystemTrayAvailable() if tray_available is None else tray_available
        self._quitting = False
        self._started = False
        self._popup_hidden_at = 0.0
        state = self._ui_state()

        self.dashboard = MainWindow(ctx)
        self.dashboard.closed.connect(self.quit)
        self.dashboard.hidden_to_background.connect(self._dashboard_hidden)
        self.dashboard.assistant_requested.connect(self.ask_chat)

        services = UiServices(ctx=ctx, navigate=self._navigate_from_popup, notify=self._notify_from_popup,
                              ask_assistant=self.ask_chat,
                              alert_active=lambda: bool(self.red.active) and self._alerts_enabled())
        self.popup = ChatPopup(services, size=_size_from(state.get(POPUP_SIZE_KEY)),
                               pinned=state.get(POPUP_PINNED_KEY) is True)
        self.popup.open_dashboard_requested.connect(self._open_dashboard_from_popup)
        self.popup.pinned_changed.connect(lambda pinned: self._save_ui_state({POPUP_PINNED_KEY: pinned}))
        self.popup.size_changed.connect(lambda w, h: self._save_ui_state({POPUP_SIZE_KEY: [w, h]}))
        self.popup.shown_or_hidden.connect(self._popup_visibility)

        positions = state.get(LAUNCHER_POSITIONS_KEY)
        self._positions: dict[str, list[int]] = dict(positions) if isinstance(positions, dict) else {}
        self.launcher = FloatingLauncher()
        self.launcher.restore_position(self._positions)
        self.launcher.clicked.connect(self.toggle_chat)
        self.launcher.position_changed.connect(self._launcher_moved)

        self.menu = QMenu()
        self.launcher.context_menu_requested.connect(self.menu.popup)
        self._build_menu()
        self.tray = QSystemTrayIcon(app_icon(), self)
        self.tray.setToolTip(APP_NAME)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self._tray_activated)

        # Red alert: once CPU, memory or a drive has stayed over its red limit for 3 s (see app/core/red_alert.py)
        # the icon glows and a diagnosis with its fix card is prepared in the background, to be shown the moment
        # the chat is opened.
        self.red = red or RedMonitor()
        self._prepared: dict[RedKind, PreparedAlert] = {}  # ready, not yet shown in the chat
        self._preparing: set[RedKind] = set()
        self._shown: set[RedKind] = set()  # its card was already shown in the chat during this episode
        self._attempts: dict[RedKind, int] = {}  # tries to prepare a card in this episode
        # Red episodes are numbered per kind (each time ``state.new`` reports it, alerts on or off): a preparation
        # carries the number it started in, so a result that arrives after its episode ended (an agent run may
        # last 30 s) never touches a later episode's state.
        self._episode: dict[RedKind, int] = {}
        # The episode in which the background agent was already offered: once per red episode, whatever happens
        # to the retry counter (switching critical alerts off and on resets it).
        self._agent_episode: dict[RedKind, int] = {}
        self._retry_at: dict[RedKind, int] = {}  # the poll at which to try again
        self._polls = 0
        self._acknowledged = False  # the chat has been opened since the glow began (pulse -> steady)

        self.health_timer = QTimer(self)
        self.health_timer.setInterval(HEALTH_POLL_MS)
        self.health_timer.timeout.connect(self._update_health)
        self._unsubscribe = ctx.events.subscribe(EventNames.SETTINGS_CHANGED, self._settings_changed)

    # ------------------------------------------------------------------ start / quit
    def start(self, *, background: bool = False) -> None:
        """Show what a start should show: the launcher and tray, and the dashboard when due."""
        self._started = True
        self._apply_mode()
        first_run = not self._ui_state().get(FIRST_RUN_KEY)
        settings = self.ctx.settings
        if should_show_dashboard(background=background, first_run=first_run,
                                 start_in_background=settings.start_in_background,
                                 launcher_mode=settings.launcher_mode):
            self.show_dashboard()
        if first_run:
            self._save_ui_state({FIRST_RUN_KEY: True})

    def quit(self) -> None:
        """Stop monitoring and exit the event loop (the only way the app ends). Idempotent."""
        if self._quitting:
            return
        self._quitting = True
        self._unsubscribe()
        self.health_timer.stop()
        self.dashboard.hide_on_close = False
        self.dashboard.dispose()
        self.popup.hide()
        self.launcher.hide()
        self.tray.hide()  # else Windows keeps a ghost icon until the mouse passes over it
        self.ctx.shutdown()
        self._quit_app()

    # ------------------------------------------------------------------ surfaces
    def show_dashboard(self, page: PageKey | None = None) -> None:
        dashboard = self.dashboard
        if page is not None:
            dashboard.navigate(page, animate=False)
        dashboard.showNormal() if dashboard.isMinimized() else dashboard.show()
        dashboard.raise_()
        dashboard.activateWindow()

    def open_chat(self) -> None:
        was_visible = self.popup.isVisible()
        self.popup.show_near(self._anchor())
        self._present_prepared(fresh=not was_visible)

    def ask_chat(self, text: str = "") -> None:
        """Open the chat popup and send ``text`` as the user's message (empty: just open it)."""
        was_visible = self.popup.isVisible()
        if not was_visible:
            self.popup.show_near(self._anchor())
        if not text:  # a specific question isn't interrupted by a prepared card; just opening the chat shows it
            self._present_prepared(fresh=not was_visible)
        self.popup.ask(text)

    def toggle_chat(self) -> None:
        if self.popup.isVisible():
            self.popup.hide()
        elif time.monotonic() - self._popup_hidden_at > REOPEN_GUARD_S:
            self.open_chat()

    def _anchor(self) -> QRect:
        """Where the popup opens: beside the launcher, else near the tray icon, else the screen corner."""
        if self.launcher.isVisible():
            return self.launcher.anchor_rect()
        geometry = self.tray.geometry() if self.tray.isVisible() else QRect()
        if not geometry.isEmpty():
            return geometry
        avail = (QGuiApplication.primaryScreen()).availableGeometry()
        return QRect(avail.right() - 55, avail.bottom() - 55, 56, 56)

    def _popup_visibility(self, visible: bool) -> None:
        if visible:
            self._acknowledged = True  # they have seen it: the glow stops pulsing
            self._sync_glow()
        else:
            self._popup_hidden_at = time.monotonic()

    def _open_dashboard_from_popup(self) -> None:
        self.popup.hide()
        self.show_dashboard()

    def _navigate_from_popup(self, key: PageKey) -> None:
        if key is PageKey.ASSISTANT:
            self.open_chat()
        else:
            self.show_dashboard(key)

    def _notify_from_popup(self, text: str) -> None:
        (self.popup if self.popup.isVisible() else self.dashboard).notify(text)

    def _dashboard_hidden(self) -> None:
        """First time the dashboard is closed into the background, say the app is still running."""
        if self.tray.isVisible() and not self._ui_state().get(CLOSE_HINT_KEY):
            self.tray.showMessage(APP_NAME + " is still running", "Click the icon to chat.", app_icon(), 5000)
            self._save_ui_state({CLOSE_HINT_KEY: True})

    # ------------------------------------------------------------------ launcher mode, tray, badge
    def _build_menu(self) -> None:
        menu = self.menu
        menu.addAction("Open chat", self.open_chat)
        menu.addAction("Open dashboard", self.show_dashboard)
        # One plain action whose label says what the click does ("Hide ..." while shown, "Show ..." while
        # hidden), not a checkbox whose label never changes.
        self._floating_action = QAction(menu)
        self._floating_action.triggered.connect(lambda _checked=False: self._toggle_floating())
        menu.addAction(self._floating_action)
        self._sync_floating_action()
        menu.addAction("Settings", lambda: self.show_dashboard(PageKey.SETTINGS))
        menu.addSeparator()
        menu.addAction("Quit Unstuck", self.quit)

    def _launcher_wanted(self) -> bool:
        mode = self.ctx.settings.launcher_mode
        return mode is LauncherMode.FLOATING or (mode is LauncherMode.TRAY and not self._tray_available)

    def _sync_floating_action(self) -> None:
        self._floating_action.setText("Hide floating icon" if self._launcher_wanted() else "Show floating icon")
        self._floating_action.setEnabled(self._tray_available)  # never hide the last way back in

    def _toggle_floating(self) -> None:
        mode = LauncherMode.TRAY if self._launcher_wanted() else LauncherMode.FLOATING
        try:
            self.ctx.update_preferences({"launcher_mode": mode.value})
        except ConfigError as exc:
            self.dashboard.notify(str(exc))

    def _apply_mode(self) -> None:
        """Show or hide the launcher and tray for the current ``launcher_mode``."""
        mode = self.ctx.settings.launcher_mode
        launcher_on = self._launcher_wanted()
        self.tray.setVisible(self._tray_available and mode is not LauncherMode.OFF)
        self.launcher.setVisible(launcher_on)
        # Without a launcher or tray nothing could bring a hidden dashboard back, so closing it quits.
        self.dashboard.hide_on_close = mode is not LauncherMode.OFF
        self._sync_floating_action()
        if mode is not LauncherMode.OFF:  # the dot and the glow need a launcher or tray to sit by
            self._update_health()
            self.health_timer.start()
        else:
            self.health_timer.stop()
            self.launcher.set_alert(AlertGlow.OFF)

    # ------------------------------------------------------------------ health dot and red alert
    def _update_health(self) -> None:
        """Poll the monitor: set the launcher dot, and for a problem that stayed red glow and prepare the fix."""
        if self._quitting:
            return
        snapshot = self._snapshots()
        state = self.red.update(snapshot)
        self._polls += 1
        self._set_dot(snapshot)
        self._handle_red(state)

    def _set_dot(self, snapshot: SystemSnapshot | None) -> None:
        """The dot reacts at once, like the Overview's device health (yellow, red, from one reading). It also stays
        red while a red alert is active. The glow and the prepared fix wait for the problem to stay red."""
        if snapshot is None:
            self.launcher.set_status(HealthState.SKIPPED, DEFAULT_TIP)
            return
        assessment = assess_snapshot(snapshot)
        if self.red.active:
            self.launcher.set_status(HealthState.ERROR, self.red.active[0].title)
        else:
            self.launcher.set_status(assessment.state, assessment.reasons[0] if assessment.reasons else DEFAULT_TIP)

    def _handle_red(self, state: RedState) -> None:
        for kind in state.resolved:  # gone: whatever was prepared for it is stale
            self._forget(kind)
        for problem in state.new:  # logged on watched tickets even with alerts off: they only stop the glow
            self._episode[problem.kind] = self._episode.get(problem.kind, 0) + 1
            self._note_recurrence(problem)
        if self._alerts_enabled():
            for problem in state.new:  # once per episode: ``new`` only reports a problem that has stayed red
                self._acknowledged = False  # a new problem: catch the eye again
                self._attempts[problem.kind] = 0
                self._prepare(problem)
            for problem in self.red.active:  # the rules may not see it yet: try again while it lasts
                due = self._retry_at.get(problem.kind)
                if due is not None and self._polls >= due:
                    self._prepare(problem)
        self._sync_glow()

    def _note_recurrence(self, problem: RedProblem) -> None:
        """The problem came back: note it on the watched tickets about it. Never breaks the poll."""
        try:
            self.ctx.tickets.note_recurrence(problem, problem.mount)
        except Exception:  # noqa: BLE001 — a ticket log problem must not stop the dot, glow or fix
            logger.exception("Could not log a recurrence of %s on the watched tickets", problem.kind.value)

    def _forget(self, kind: RedKind) -> None:
        self._shown.discard(kind)
        self._prepared.pop(kind, None)
        self._preparing.discard(kind)
        self._attempts.pop(kind, None)
        self._retry_at.pop(kind, None)

    def _alerts_enabled(self) -> bool:
        return self.ctx.settings.critical_alerts_enabled

    def _sync_glow(self) -> None:
        """Red glow while a red alert lasts: pulsing until the chat has been opened, then steady."""
        if not self.red.active:
            self._acknowledged = False
        if not (self.red.active and self._alerts_enabled()):
            self.launcher.set_alert(AlertGlow.OFF)
        else:
            self.launcher.set_alert(AlertGlow.STEADY if self._acknowledged else AlertGlow.PULSE)

    def _prepare(self, problem: RedProblem) -> None:
        """Diagnose (offline rules; the background agent first when the user opted in) and dry-run the fix in the
        background so the chat can show it at once."""
        kind = problem.kind
        if kind in self._preparing or kind in self._prepared or kind in self._shown:
            return
        self._preparing.add(kind)
        self._attempts[kind] = self._attempts.get(kind, 0) + 1
        self._retry_at.pop(kind, None)
        # Only an episode's first preparation may use the background agent: the retries (and a preparation after
        # critical alerts were switched off and on) use the rules only.
        episode = self._episode.get(kind, 0)
        use_agent = self._agent_episode.get(kind) != episode
        if use_agent:
            self._agent_episode[kind] = episode
        prepare(self.ctx, problem, lambda prepared, k=kind, ep=episode: self._prepared_ready(k, ep, prepared),
                receiver=self, use_agent=use_agent)

    def _prepared_ready(self, kind: RedKind, episode: int, prepared: PreparedAlert | None) -> None:
        if episode != self._episode.get(kind, 0):  # from an episode that has ended: ignore it entirely
            return
        self._preparing.discard(kind)
        if (self._quitting or not self._alerts_enabled()
                or not any(p.kind is kind for p in self.red.active)):  # it cleared while we prepared
            return
        if prepared is None:  # the rules don't see a problem yet: try again soon, a few times
            if self._attempts.get(kind, 0) < MAX_ATTEMPTS:
                self._retry_at[kind] = self._polls + RETRY_POLLS
            return
        self._prepared[kind] = prepared
        if self.popup.isVisible():  # they are in the chat: add it below what they see, never wipe it
            self._present_prepared(fresh=False)

    def _present_prepared(self, *, fresh: bool) -> None:
        """Show the prepared cards in the chat (a fresh conversation unless something is running in it)."""
        for problem in self.red.active:
            prepared = self._prepared.pop(problem.kind, None)
            if prepared is not None:
                self.popup.assistant.present_prepared(prepared, fresh=fresh)
                self._shown.add(problem.kind)
                fresh = False  # later cards are added below the first

    def _tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason is QSystemTrayIcon.ActivationReason.Trigger:
            self.toggle_chat()

    def _settings_changed(self, event: Event) -> None:
        if self._started and not self._quitting:
            self._apply_mode()
            self.popup.refresh()
            if "critical_alerts_enabled" in event.payload.get("changed", ()):  # only this setting affects alerts
                if self._alerts_enabled():  # switched on while a problem is already red: prepare it now
                    for problem in self.red.active:
                        self._attempts[problem.kind] = 0
                        self._prepare(problem)
                else:
                    self._prepared.clear()
                    self._retry_at.clear()
            self._sync_glow()

    # ------------------------------------------------------------------ remembered UI state
    def _ui_state(self) -> dict[str, Any]:
        try:
            return self.ctx.repos.preferences.get_all()
        except Exception:  # noqa: BLE001 — remembered positions must never stop the app
            logger.warning("Could not read saved UI state", exc_info=True)
            return {}

    def _save_ui_state(self, values: dict[str, Any]) -> None:
        try:
            self.ctx.repos.preferences.set_many(values)
        except Exception:  # noqa: BLE001
            logger.warning("Could not save UI state", exc_info=True)

    def _launcher_moved(self, screen: str, x: int, y: int) -> None:
        self._positions[screen] = [x, y]
        self._save_ui_state({LAUNCHER_POSITIONS_KEY: self._positions})
