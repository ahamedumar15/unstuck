"""Sidebar navigation with a status footer (online state, device, settings shortcut)."""

from __future__ import annotations

import socket
from collections.abc import Callable

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtNetwork import QNetworkInformation
from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from app import APP_NAME
from app.config import Settings
from app.ui.components.badges import Pill
from app.ui.components.common import icon_label, label
from app.ui.icons import icon
from app.ui.services import PageKey
from app.ui.styles.theme import PALETTE, tint

NAV_ITEMS: list[tuple[PageKey, str, str]] = [
    (PageKey.OVERVIEW, "Overview", "overview"),
    (PageKey.ASSISTANT, "AI Assistant", "assistant"),
    (PageKey.HEALTH, "Device Health", "health"),
    (PageKey.HISTORY, "Fix History", "history"),
    (PageKey.TICKETS, "IT Tickets", "tickets"),
    (PageKey.PRODUCTIVITY, "Productivity", "chart"),
    (PageKey.SETTINGS, "Settings", "settings"),
]

WIDE_WIDTH = 232
COMPACT_WIDTH = 72


class ConnectivityMonitor:
    """Wraps Qt's OS-level reachability (Windows Network List Manager). No traffic is sent."""

    def __init__(self, on_change: Callable[[], None]) -> None:
        self.available = False
        try:
            self.available = QNetworkInformation.loadDefaultBackend()
        except Exception:  # backend plugin missing in some builds
            self.available = False
        info = QNetworkInformation.instance() if self.available else None
        if info is not None:
            info.reachabilityChanged.connect(lambda *_: on_change())

    @property
    def online(self) -> bool | None:
        info = QNetworkInformation.instance() if self.available else None
        if info is None:
            return None
        reach = info.reachability()
        if reach == QNetworkInformation.Reachability.Unknown:
            return None
        return reach == QNetworkInformation.Reachability.Online


class Sidebar(QFrame):
    navigated = Signal(object)  # PageKey

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("Sidebar")
        self.compact = False
        self.buttons: dict[PageKey, QPushButton] = {}
        self._labels: dict[PageKey, str] = {}

        col = QVBoxLayout(self)
        col.setContentsMargins(14, 20, 14, 14)
        col.setSpacing(2)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        mark = icon_label("sparkle", PALETTE.violet, 18)
        mark.setFixedSize(34, 34)
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mark.setStyleSheet(
            f"background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {tint(PALETTE.accent, 0.25)},"
            f" stop:1 {tint(PALETTE.violet, 0.25)}); border-radius: 10px;"
        )
        brand_row.addWidget(mark)
        brand_text = QVBoxLayout()
        brand_text.setSpacing(0)
        self.brand_label = label(APP_NAME, "brand")
        self.tagline_label = label("Your AI IT teammate", "faint")
        brand_text.addWidget(self.brand_label)
        brand_text.addWidget(self.tagline_label)
        brand_row.addLayout(brand_text, 1)
        col.addLayout(brand_row)
        col.addSpacing(22)

        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        for index, (key, text, icon_name) in enumerate(NAV_ITEMS):
            btn = QPushButton(text)
            btn.setProperty("nav", True)
            btn.setCheckable(True)
            btn.setIcon(icon(icon_name))
            btn.setIconSize(QSize(18, 18))
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(f"{text}  (Ctrl+{index + 1})")
            btn.setAccessibleName(text)
            btn.clicked.connect(lambda _=False, k=key: self.navigated.emit(k))
            self._group.addButton(btn)
            self.buttons[key] = btn
            self._labels[key] = text
            col.addWidget(btn)
        col.addStretch(1)

        col.addWidget(self._build_footer())

    def _build_footer(self) -> QFrame:
        footer = QFrame()
        footer.setObjectName("SidebarFooter")
        self.footer = footer
        col = QVBoxLayout(footer)
        col.setContentsMargins(12, 10, 8, 10)
        col.setSpacing(6)

        status_row = QHBoxLayout()
        status_row.setSpacing(8)
        self.status_icon = QLabel()
        self.status_icon.setFixedSize(16, 16)
        status_row.addWidget(self.status_icon)
        self.status_label = label("", "muted")
        status_row.addWidget(self.status_label, 1)
        self.settings_button = QPushButton()
        self.settings_button.setProperty("variant", "icon")
        self.settings_button.setIcon(icon("settings"))
        self.settings_button.setIconSize(QSize(16, 16))
        self.settings_button.setToolTip("Settings")
        self.settings_button.setAccessibleName("Settings shortcut")
        self.settings_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.settings_button.clicked.connect(lambda: self.navigated.emit(PageKey.SETTINGS))
        status_row.addWidget(self.settings_button)
        col.addLayout(status_row)

        device_row = QHBoxLayout()
        device_row.setSpacing(8)
        device_name = socket.gethostname() or "This device"
        device_icon = icon_label("laptop", PALETTE.text_faint, 16)
        device_icon.setToolTip(f"Current device: {device_name}")
        device_row.addWidget(device_icon)
        self.device_label = label(device_name, "faint")
        self.device_label.setToolTip("Current device")
        device_row.addWidget(self.device_label, 1)
        col.addLayout(device_row)

        self._demo = False
        self.mode_pill = Pill("DEMO MODE", PALETTE.demo)
        self.mode_pill.setToolTip("Pages show labelled sample data. Turn off in Settings.")
        self.mode_pill.hide()
        col.addWidget(self.mode_pill, alignment=Qt.AlignmentFlag.AlignLeft)
        return footer

    def set_current(self, key: PageKey) -> None:
        self.buttons[key].setChecked(True)

    def update_status(self, online: bool | None, settings: Settings) -> None:
        if online is None:
            text, color, icon_name = "Network unknown", PALETTE.text_faint, "globe"
        elif online:
            text, color, icon_name = "Online", PALETTE.ok, "network"
        else:
            text, color, icon_name = "Offline", PALETTE.warning, "offline"
        if settings.offline_mode:
            text += " · AI off"
        self.status_label.setText(text)
        self.status_icon.setPixmap(icon(icon_name, color).pixmap(QSize(16, 16)))
        self.status_icon.setToolTip(text)
        self.online = online

        self._demo = settings.demo_mode
        self.mode_pill.setVisible(self._demo and not self.compact)

    def set_compact(self, compact: bool) -> None:
        if compact == self.compact:
            return
        self.compact = compact
        self.setFixedWidth(COMPACT_WIDTH if compact else WIDE_WIDTH)
        for key, btn in self.buttons.items():
            btn.setText("" if compact else self._labels[key])
            btn.setStyleSheet("text-align: center; padding: 9px 0;" if compact else "")
        # In compact mode the footer keeps only the status and device icons (with tooltips);
        # Settings stays reachable from the nav list.
        for widget in (self.brand_label, self.tagline_label, self.status_label, self.device_label,
                       self.settings_button):
            widget.setVisible(not compact)
        self.footer.layout().setContentsMargins(*((14, 10, 8, 10) if compact else (12, 10, 8, 10)))
        self.mode_pill.setVisible(self._demo and not compact)
