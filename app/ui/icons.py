"""Icon access (Phosphor icon set via qtawesome). Every icon used in the app is named here."""

from __future__ import annotations

from functools import lru_cache

import qtawesome as qta
from PySide6.QtGui import QIcon

from app.ui.styles.theme import PALETTE

ICONS: dict[str, str] = {
    "overview": "ph.house",
    "assistant": "ph.chat-circle-dots",
    "assistant_bubble": "ph.chat-circle",
    "health": "ph.heartbeat",
    "history": "ph.clock-counter-clockwise",
    "tickets": "ph.ticket",
    "settings": "ph.gear-six",
    "cpu": "ph.cpu",
    "memory": "ph.stack",
    "disk": "ph.hard-drives",
    "network": "ph.wifi-high",
    "offline": "ph.wifi-slash",
    "mic": "ph.microphone",
    "mic_off": "ph.microphone-slash",
    "keyboard": "ph.keyboard",
    "speaker": "ph.speaker-high",
    "stop": "ph.stop-circle",
    "send": "ph.paper-plane-right",
    "approve": "ph.check-circle",
    "reject": "ph.x-circle",
    "sparkle": "ph.sparkle",
    "warning": "ph.warning",
    "error": "ph.warning-circle",
    "info": "ph.info",
    "list": "ph.list-bullets",
    "timer": "ph.timer",
    "refresh": "ph.arrow-clockwise",
    "folder": "ph.folder-open",
    "eye": "ph.eye",
    "lock": "ph.lock-key",
    "robot": "ph.robot",
    "globe": "ph.globe",
    "chart": "ph.chart-line",
    "trend": "ph.trend-up",
    "translate": "ph.translate",
    "flask": "ph.flask",
    "cloud": "ph.cloud",
    "laptop": "ph.laptop",
    "empty": "ph.tray",
    "activity": "ph.activity",
    "gauge": "ph.gauge",
    "wrench": "ph.wrench",
    "clipboard": "ph.clipboard-text",
    "copy": "ph.copy",
    "arrow_right": "ph.arrow-right",
    "shield": "ph.shield-check",
    "magnifier": "ph.magnifying-glass",
    "lightning": "ph.lightning",
    "hourglass": "ph.hourglass",
    "pin": "ph.push-pin",
    "pin_fill": "ph.push-pin-fill",
    "close": "ph.x",
    "more": "ph.dots-three-vertical",
    "open_dashboard": "ph.arrow-square-out",
    "new_chat": "ph.note-pencil",
    "check": "ph.check",
}


@lru_cache(maxsize=256)
def icon(name: str, color: str | None = None) -> QIcon:
    """Return a themed icon. Raises KeyError for an unknown logical name."""
    return qta.icon(ICONS[name], color=color or PALETTE.text_muted)


def app_icon_path():  # noqa: ANN201
    """assets/unstuck.ico, from the source tree or a PyInstaller bundle (regenerate: scripts/make_icon.py)."""
    import sys
    from pathlib import Path

    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent.parent))
    return base / "assets" / "unstuck.ico"


def app_icon() -> QIcon:
    path = app_icon_path()
    return QIcon(str(path)) if path.exists() else QIcon()
