"""Main application window (the dashboard): sidebar navigation, page stack, transitions and notifications.

The AI assistant is not a page here: it lives in the chat popup, which the shell owns. Asking for it
(``navigate(PageKey.ASSISTANT)``, ``ask_assistant``, the sidebar button) emits ``assistant_requested``.
"""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QTimer, Signal
from PySide6.QtGui import QCloseEvent, QKeySequence, QResizeEvent, QShortcut
from PySide6.QtWidgets import QGraphicsOpacityEffect, QHBoxLayout, QMainWindow, QStackedWidget, QWidget

from app import APP_NAME
from app.config import ThemeMode
from app.core.errors import ConfigError
from app.core.events import Event, EventNames
from app.core.orchestrator import AppContext
from app.ui.components.page import Page
from app.ui.components.sidebar import NAV_ITEMS, ConnectivityMonitor, Sidebar
from app.ui.components.toast import Toast
from app.ui.pages.device_health_page import DeviceHealthPage
from app.ui.pages.fix_history_page import FixHistoryPage
from app.ui.pages.overview_page import OverviewPage
from app.ui.pages.productivity_page import ProductivityPage
from app.ui.pages.settings_page import SettingsPage
from app.ui.pages.tickets_page import TicketsPage
from app.ui.services import PageKey, UiServices
from app.ui.styles.theme import DARK_PALETTE, active_palette

COMPACT_BELOW = 1100  # window width at which the sidebar collapses to icons
TRANSITION_MS = 180
LIVE_UPDATE_MS = 1000


class MainWindow(QMainWindow):
    hidden_to_background = Signal()  # closed while the app keeps running (see ``hide_on_close``)
    closed = Signal()  # really closed: the owner decides whether that means quitting
    assistant_requested = Signal(str)  # open the chat popup; non-empty text is sent as the user's message

    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        # Set by AppShell once something else (tray, launcher) can reopen the dashboard.
        self.hide_on_close = False
        self.setWindowTitle(APP_NAME)
        self.setMinimumSize(900, 600)
        self.resize(1280, 820)

        self.services = UiServices(ctx=ctx, navigate=self.navigate, notify=self.notify,
                                   ask_assistant=self.ask_assistant)

        root = QWidget()
        root.setObjectName("AppRoot")
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.sidebar = Sidebar()
        self.sidebar.setFixedWidth(232)
        self.sidebar.navigated.connect(self.navigate)
        self.sidebar.ask_clicked.connect(lambda: self.assistant_requested.emit(""))
        self.sidebar.theme_toggled.connect(self.toggle_theme)
        layout.addWidget(self.sidebar)

        self.stack = QStackedWidget()
        self.stack.setObjectName("Pages")
        self.pages: dict[PageKey, Page] = {
            PageKey.OVERVIEW: OverviewPage(self.services),
            PageKey.HEALTH: DeviceHealthPage(self.services),
            PageKey.HISTORY: FixHistoryPage(self.services),
            PageKey.TICKETS: TicketsPage(self.services),
            PageKey.PRODUCTIVITY: ProductivityPage(self.services),
            PageKey.SETTINGS: SettingsPage(self.services),
        }
        for page in self.pages.values():
            self.stack.addWidget(page)
        layout.addWidget(self.stack, 1)
        self.setCentralWidget(root)

        self.toast = Toast(root)
        self._fade: QPropertyAnimation | None = None
        self.current: PageKey | None = None

        for index, (key, _, _) in enumerate(NAV_ITEMS):
            shortcut = QShortcut(QKeySequence(f"Ctrl+{index + 1}"), self)
            shortcut.activated.connect(lambda k=key: self.navigate(k))

        self.connectivity = ConnectivityMonitor(self._update_status)
        self._update_status()
        self._unsubscribe = ctx.events.subscribe(EventNames.SETTINGS_CHANGED, self._settings_changed)

        # Live refresh: read the monitoring store once a second (cheap, non-blocking — the
        # collectors run on their own threads).
        self.live_timer = QTimer(self)
        self.live_timer.setInterval(LIVE_UPDATE_MS)
        self.live_timer.timeout.connect(self.live_update)
        self.live_timer.start()

        self.navigate(PageKey.OVERVIEW, animate=False)

    def live_update(self) -> None:
        page = self.pages.get(self.current) if self.current else None
        if page is not None and hasattr(page, "live_update") and self.isVisible() and not self.isMinimized():
            page.live_update()

    # ------------------------------------------------------------------ navigation
    def navigate(self, key: PageKey, animate: bool = True) -> None:
        if key is PageKey.ASSISTANT:  # kept as a key so existing callers work: it opens the chat popup
            self.assistant_requested.emit("")
            return
        page = self.pages[key]
        self.sidebar.set_current(key)
        if key is self.current:
            return
        self.current = key
        page.refresh()
        self.stack.setCurrentWidget(page)
        if animate:
            self._fade_in(page)

    def ask_assistant(self, text: str) -> None:
        """Open the chat popup and send ``text`` as the user's message (it is diagnosed as usual)."""
        self.assistant_requested.emit(text)

    def _fade_in(self, page: QWidget) -> None:
        if self._fade is not None:
            self._fade.stop()
        effect = QGraphicsOpacityEffect(page)
        page.setGraphicsEffect(effect)
        fade = QPropertyAnimation(effect, b"opacity", self)
        fade.setDuration(TRANSITION_MS)
        fade.setStartValue(0.0)
        fade.setEndValue(1.0)
        fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        # Remove the effect afterwards: it would otherwise slow down charts and scrolling.
        fade.finished.connect(lambda: page.setGraphicsEffect(None))
        fade.start()
        self._fade = fade

    # ------------------------------------------------------------------ app state
    def notify(self, text: str) -> None:
        self.toast.show_message(text)

    def _update_status(self) -> None:
        self.sidebar.update_status(self.connectivity.online, self.ctx.settings)

    def toggle_theme(self) -> None:
        """The sidebar's quick switch: save the theme opposite to the one showing (Match Windows included), the
        same as choosing it in Settings and saving. The ThemeManager applies it."""
        target = ThemeMode.LIGHT if active_palette() is DARK_PALETTE else ThemeMode.DARK
        try:
            self.ctx.update_preferences({"theme": target})
        except ConfigError as exc:
            self.notify(f"Could not change the theme: {exc}")

    def _settings_changed(self, event: Event) -> None:
        self._update_status()
        settings_page = self.pages[PageKey.SETTINGS]
        if set(event.payload.get("changed", ())) == {"theme"}:  # the quick switch: keep unsaved Settings edits
            settings_page.sync_theme()
        elif self.current is PageKey.SETTINGS:
            settings_page.refresh()
        for key, page in self.pages.items():
            if key is not PageKey.SETTINGS:
                page.refresh()

    # ------------------------------------------------------------------ Qt events
    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.sidebar.set_compact(self.width() < COMPACT_BELOW)
        self.toast.parent_resized()

    def dispose(self) -> None:
        """Stop reacting to the app (idempotent). Shutting the app down is the shell's job."""
        self._unsubscribe()
        self.live_timer.stop()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        if self.hide_on_close:
            event.ignore()
            self.hide()
            self.hidden_to_background.emit()
            return
        self.dispose()
        super().closeEvent(event)
        self.closed.emit()
