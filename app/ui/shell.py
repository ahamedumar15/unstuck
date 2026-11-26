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
from app.core.models import HealthState
from app.core.orchestrator import AppContext
from app.ui.chat_popup import ChatPopup
from app.ui.icons import app_icon
from app.ui.launcher import DEFAULT_TIP, FloatingLauncher
from app.ui.main_window import MainWindow
from app.ui.services import PageKey, UiServices

logger = logging.getLogger(__name__)

# UI state kept beside the preferences (not editable settings, so no audit row and no SETTINGS_CHANGED).
FIRST_RUN_KEY = "ui_first_run_done"
CLOSE_HINT_KEY = "ui_close_hint_shown"
LAUNCHER_POSITIONS_KEY = "ui_launcher_positions"
POPUP_SIZE_KEY = "ui_popup_size"
POPUP_PINNED_KEY = "ui_popup_pinned"

BADGE_POLL_MS = 3000
REOPEN_GUARD_S = 0.3  # a click that just hid the popup (by blur) must not immediately reopen it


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
                 tray_available: bool | None = None, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._quit_app = quit_app  # injectable so tests never stop the real event loop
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
                              ask_assistant=self.ask_chat)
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

        self.badge_timer = QTimer(self)
        self.badge_timer.setInterval(BADGE_POLL_MS)
        self.badge_timer.timeout.connect(self._update_badge)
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
        self.badge_timer.stop()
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
        self.popup.show_near(self._anchor())

    def ask_chat(self, text: str = "") -> None:
        """Open the chat popup and send ``text`` as the user's message (empty: just open it)."""
        if not self.popup.isVisible():
            self.popup.show_near(self._anchor())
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
        if not visible:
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
        if launcher_on:
            self._update_badge()
            self.badge_timer.start()
        else:
            self.badge_timer.stop()

    def _update_badge(self) -> None:
        """Health dot on the launcher: polled (nothing publishes device health as an event)."""
        snapshot = self.ctx.data_source.snapshot()
        if snapshot is None:
            self.launcher.set_status(HealthState.SKIPPED, DEFAULT_TIP)
            return
        assessment = assess_snapshot(snapshot)
        tip = assessment.reasons[0] if assessment.reasons else DEFAULT_TIP
        self.launcher.set_status(assessment.state, tip)

    def _tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason is QSystemTrayIcon.ActivationReason.Trigger:
            self.toggle_chat()

    def _settings_changed(self, event: Event) -> None:
        if self._started and not self._quitting:
            self._apply_mode()
            self.popup.refresh()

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
