"""The chat popup: the assistant in a compact, always-on-top window that opens beside the launcher.

It owns the one assistant page for good. Hiding the popup only hides it, so a diagnosis in flight, a
fix waiting for approval (120 s) and the whole conversation survive closing and reopening it.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QActionGroup, QColor, QCursor, QGuiApplication, QIcon, QKeyEvent, QPainter, QPaintEvent, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QMenu,
    QPushButton,
    QSizeGrip,
    QVBoxLayout,
    QWidget,
)

from app import APP_NAME
from app.ui.components.badges import DemoBadge
from app.ui.components.common import button, label, logo_label
from app.ui.components.toast import Toast
from app.ui.components.voice_mode_panel import VoiceModePanel
from app.ui.icons import icon, set_themed_icon
from app.ui.pages.assistant_page import LANGUAGE_OPTIONS, AssistantPage
from app.ui.services import UiServices
from app.ui.styles.theme import PALETTE
from app.ui.voice_mode import VoiceModeController

SHADOW = 10  # transparent margin around the panel that holds its soft shadow
RADIUS = 14
GAP = 8  # between the launcher and the panel
MIN_PANEL = QSize(360, 480)  # the panel itself; the window adds the shadow margin
ICON_BUTTON = 32
SIZE_SETTLE_MS = 300


class _Grip(QSizeGrip):
    """Resize handle in the panel's bottom corner, drawn as three quiet diagonal strokes."""

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QColor(PALETTE.text_faint))
        w, h = self.width() - 3, self.height() - 3
        for step in (4, 8, 12):
            painter.drawLine(w - step, h, w, h - step)
        painter.end()


class ChatPopup(QWidget):
    open_dashboard_requested = Signal()
    pinned_changed = Signal(bool)
    size_changed = Signal(int, int)  # after a resize has settled
    shown_or_hidden = Signal(bool)

    def __init__(self, services: UiServices, *, size: tuple[int, int] = (400, 600), pinned: bool = False,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.services = services
        self.setObjectName("ChatPopup")
        self.setWindowTitle(APP_NAME)
        self.setAccessibleName("Unstuck chat")
        self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                            | Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMinimumSize(MIN_PANEL.width() + 2 * SHADOW, MIN_PANEL.height() + 2 * SHADOW)
        self.resize(*size)
        self._pinned = False
        self._anchor: QRect | None = None
        self._reported_size = QSize(*size)

        root = QVBoxLayout(self)
        root.setContentsMargins(SHADOW, SHADOW, SHADOW, SHADOW)
        self.panel = QFrame()
        self.panel.setObjectName("ChatPanel")
        root.addWidget(self.panel)
        column = QVBoxLayout(self.panel)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        column.addWidget(self._build_header())
        self.voice_panel = VoiceModePanel()  # hidden until Voice mode starts; the chat stays visible below it
        column.addWidget(self.voice_panel)
        self.assistant = AssistantPage(services)  # created once; hiding the popup never destroys it
        self.assistant.set_compact(True)
        column.addWidget(self.assistant, 1)
        self.voice_mode = VoiceModeController(services, self.assistant, self.voice_panel)
        self.voice_mode.started.connect(self._voice_started)
        self.voice_mode.ended.connect(self._voice_ended)
        self.assistant.voice.set_mic_action(self._toggle_voice_mode)  # the text box's mic opens Voice mode
        self._pinned_before_voice = False

        self.toast = Toast(self.panel)
        self._grip = _Grip(self.panel)
        self._grip.setFixedSize(16, 16)
        self._grip.setToolTip("Drag to resize")
        self._size_timer = QTimer(self)
        self._size_timer.setSingleShot(True)
        self._size_timer.setInterval(SIZE_SETTLE_MS)
        self._size_timer.timeout.connect(self._report_size)
        self.set_pinned(pinned)
        self.refresh()

    # ------------------------------------------------------------------ header
    def _build_header(self) -> QFrame:
        header = QFrame()
        header.setObjectName("ChatHeader")
        row = QHBoxLayout(header)
        row.setContentsMargins(14, 8, 8, 8)
        row.setSpacing(2)
        row.addWidget(logo_label(22))
        self.title_label = label(APP_NAME, "cardTitle")
        row.addSpacing(6)
        row.addWidget(self.title_label)
        self.demo_badge = DemoBadge()
        row.addSpacing(6)
        row.addWidget(self.demo_badge)
        row.addStretch(1)

        self.dashboard_button = self._icon_button("open_dashboard", "Open dashboard")
        self.dashboard_button.clicked.connect(self.open_dashboard_requested.emit)
        self.new_button = self._icon_button("new_chat", "New conversation")
        self.new_button.clicked.connect(lambda: self.assistant.reset_conversation())
        self.more_button = self._icon_button("more", "More options: language and spoken replies")
        self._build_menu()
        self.pin_button = self._icon_button("pin", "Keep open")
        self.pin_button.setCheckable(True)
        self.pin_button.toggled.connect(self.set_pinned)
        self.close_button = self._icon_button("close", "Close (Esc)")
        self.close_button.clicked.connect(self.hide)
        for b in (self.dashboard_button, self.new_button, self.more_button, self.pin_button, self.close_button):
            row.addWidget(b)
        return header

    @staticmethod
    def _icon_button(name: str, tip: str) -> QPushButton:
        b = button("", variant="icon", icon_name=name, tooltip=tip)
        b.setIconSize(QSize(18, 18))
        b.setFixedSize(ICON_BUTTON, ICON_BUTTON)
        b.setAccessibleName(tip.split(":")[0].split(" (")[0])
        return b

    def _build_menu(self) -> None:
        menu = QMenu(self)
        menu.addAction("Language").setEnabled(False)  # a quiet heading for the choices below
        group = QActionGroup(menu)
        self._language_actions = {}
        for language, text in LANGUAGE_OPTIONS:
            action = menu.addAction(text)
            action.setCheckable(True)
            group.addAction(action)
            action.triggered.connect(lambda _=False, lang=language: self.assistant.set_language(lang))
            self._language_actions[language] = action
        menu.addSeparator()
        self._speak_action = menu.addAction("Speak replies")
        self._speak_action.setCheckable(True)
        self._speak_action.triggered.connect(lambda on: self.assistant.set_speak_replies(on))
        menu.aboutToShow.connect(self._sync_menu)
        self.more_button.setMenu(menu)
        self.menu = menu

    def _sync_menu(self) -> None:
        """Show what is current: a check icon on the active language and on Speak replies when it is on."""
        blank_pixmap = QPixmap(16, 16)  # an empty icon keeps the labels aligned with the checked ones
        blank_pixmap.fill(Qt.GlobalColor.transparent)
        blank = QIcon(blank_pixmap)
        current = self.assistant.language
        for language, action in self._language_actions.items():
            action.setChecked(language == current)
            action.setIcon(icon("check", PALETTE.accent) if language == current else blank)
        speaking = self.assistant.speak_toggle.isChecked()
        self._speak_action.setChecked(speaking)
        self._speak_action.setIcon(icon("check", PALETTE.accent) if speaking else blank)

    # ------------------------------------------------------------------ voice mode
    def _toggle_voice_mode(self) -> None:
        if self.voice_mode.active:
            self.voice_mode.end()
        else:
            self.voice_mode.start()  # a refusal (switched off, offline) shows why in a toast

    def _voice_started(self) -> None:
        self._pinned_before_voice = self._pinned
        self.set_pinned(True)  # clicking another window must not hide the popup (and end the conversation)

    def _voice_ended(self) -> None:
        self.set_pinned(self._pinned_before_voice)

    # ------------------------------------------------------------------ pinned
    @property
    def pinned(self) -> bool:
        return self._pinned

    def set_pinned(self, pinned: bool) -> None:
        changed = pinned != self._pinned
        self._pinned = pinned
        if self.pin_button.isChecked() != pinned:
            self.pin_button.setChecked(pinned)
        if pinned:
            set_themed_icon(self.pin_button, "pin_fill", PALETTE.accent)
        else:
            set_themed_icon(self.pin_button, "pin")
        tip = "Unpin: hide when you click elsewhere" if pinned else "Keep open"
        self.pin_button.setToolTip(tip)
        self.pin_button.setAccessibleName("Unpin" if pinned else "Pin")
        if changed:
            self.pinned_changed.emit(pinned)

    # ------------------------------------------------------------------ showing, hiding, placing
    def toggle(self) -> None:
        if self.isVisible():
            self.hide()
        else:
            self._present()

    def show_near(self, anchor: QRect) -> None:
        """Open beside ``anchor`` (the launcher's global rectangle), on the side with room, on screen."""
        self._anchor = QRect(anchor)
        self._present()

    def _present(self) -> None:
        self.move(self._position(self._anchor if self._anchor is not None else self._default_anchor()))
        self.assistant.refresh()
        self.show()
        self.raise_()
        self.activateWindow()
        self.assistant.focus_input()
        QTimer.singleShot(0, self.assistant.focus_input)  # after the window has actually been activated

    @staticmethod
    def _default_anchor() -> QRect:
        """No launcher to sit beside (tray click): the middle of the primary screen's right edge."""
        avail = QGuiApplication.primaryScreen().availableGeometry()
        return QRect(avail.right() - 56, avail.center().y() - 28, 56, 56)

    def _position(self, anchor: QRect) -> QPoint:
        screen = QGuiApplication.screenAt(anchor.center()) or QGuiApplication.primaryScreen()
        avail = screen.availableGeometry()
        w, h = self.width(), self.height()
        panel_w = w - 2 * SHADOW
        # Prefer the side towards the middle of the screen (the launcher lives on an edge), if it fits.
        left_x = anchor.left() - GAP - panel_w - SHADOW
        right_x = anchor.right() + 1 + GAP - SHADOW
        fits_left = left_x + SHADOW >= avail.left()
        fits_right = right_x + w - SHADOW <= avail.right() + 1
        on_right_half = anchor.center().x() > avail.center().x()
        x = left_x if (on_right_half and fits_left) or not fits_right else right_x
        # Grow upward from a launcher in the lower half, downward from one in the upper half.
        if anchor.center().y() > avail.center().y():
            y = anchor.bottom() + 1 - h + SHADOW
        else:
            y = anchor.top() - SHADOW
        return self._clamp(QPoint(x, y), avail)

    def _clamp(self, point: QPoint, avail: QRect) -> QPoint:
        """Keep the visible panel (not the shadow margin) inside the screen's usable area."""
        x = max(avail.left() - SHADOW, min(point.x(), avail.right() + 1 - self.width() + SHADOW))
        y = max(avail.top() - SHADOW, min(point.y(), avail.bottom() + 1 - self.height() + SHADOW))
        return QPoint(x, y)

    def ask(self, text: str) -> None:
        """Open the chat and send ``text`` as the user's message (it is diagnosed as usual). While a diagnosis is
        running the question is not sent, and the user is told so."""
        if self.isVisible():
            self.activateWindow()
        else:
            self._present()
        if not text:
            return
        if self.assistant.busy:
            self.assistant.voice_busy()
        else:
            self.assistant.send(text)

    def refresh(self) -> None:
        self.assistant.refresh()
        demo = self.services.ctx.settings.demo_mode
        self.demo_badge.setVisible(demo)
        self.title_label.setToolTip(self.assistant.subtitle_label.text())
        self._sync_menu()

    def notify(self, text: str) -> None:
        self.toast.show_message(text)  # the dashboard's own toast may be hidden

    # ------------------------------------------------------------------ events
    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            event.accept()
            return
        super().keyPressEvent(event)

    def event(self, event: QEvent) -> bool:
        if event.type() is QEvent.Type.WindowDeactivate and not self._pinned:
            QTimer.singleShot(0, self, self._hide_if_focus_left)  # tied to the popup: dropped if it is destroyed first
        return super().event(event)

    def _hide_if_focus_left(self) -> None:
        """Hide when the user moved on to another window. Not when focus only moved to one of our own
        pop-ups (the language list, the menu, a tooltip) or the popup itself is being clicked."""
        if self._pinned or not self.isVisible():
            return
        if QApplication.activePopupWidget() is not None or self.isActiveWindow():
            return
        if QApplication.mouseButtons() != Qt.MouseButton.NoButton and self.frameGeometry().contains(QCursor.pos()):
            return
        self.hide()

    def closeEvent(self, event) -> None:  # noqa: N802, ANN001
        event.ignore()  # never destroyed: the conversation lives in this window
        self.hide()

    def showEvent(self, event) -> None:  # noqa: N802, ANN001
        super().showEvent(event)
        self.shown_or_hidden.emit(True)

    def hideEvent(self, event) -> None:  # noqa: N802, ANN001
        self.voice_mode.end()  # the microphone never stays open behind a hidden window
        super().hideEvent(event)
        self.shown_or_hidden.emit(False)

    def resizeEvent(self, event) -> None:  # noqa: N802, ANN001
        super().resizeEvent(event)
        self._grip.move(self.panel.width() - self._grip.width() - 3, self.panel.height() - self._grip.height() - 3)
        self._grip.raise_()
        self.toast.setMaximumWidth(max(120, self.panel.width() - 32))
        self.toast.parent_resized()
        self._size_timer.start()

    def _report_size(self) -> None:
        size = self.size()
        if size != self._reported_size:
            self._reported_size = size
            self.size_changed.emit(size.width(), size.height())

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        """A soft shadow: a few translucent rounded rings fading out from the panel, nudged down a little."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(PALETTE.shadow))
        panel = QRectF(self.rect()).adjusted(SHADOW, SHADOW, -SHADOW, -SHADOW)
        for spread in range(SHADOW - 2, 0, -1):
            painter.drawRoundedRect(panel.adjusted(-spread, -spread + 2, spread, spread + 2), RADIUS + spread,
                                    RADIUS + spread)
        painter.end()
