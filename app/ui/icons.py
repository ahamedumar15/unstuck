"""Icon access (Phosphor icon set via qtawesome). Every icon used in the app is named here."""

from __future__ import annotations

from functools import lru_cache
from typing import Any

import qtawesome as qta
from PySide6.QtGui import QIcon

from app.ui.styles.theme import PALETTE, resolve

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
    "theme": "ph.circle-half",
    "theme_dark": "ph.moon",  # the quick switch's icon in Light: "switch to dark"
    "theme_light": "ph.sun",  # ... and in Dark: "switch to light"
}


def icon(name: str, color: str | None = None) -> QIcon:
    """Return a themed icon in the active palette's colours. Raises KeyError for an unknown logical name."""
    return _icon(name, resolve(color) if color else resolve(PALETTE.text_muted))


@lru_cache(maxsize=256)
def _icon(name: str, color: str) -> QIcon:
    return qta.icon(ICONS[name], color=color)


def clear_icon_cache() -> None:
    """Forget rendered icons (after a theme switch the same token resolves to a different colour)."""
    _icon.cache_clear()


def set_themed_icon(widget: Any, name: str, color: str | None = None) -> None:
    """``widget.setIcon(icon(name, color))``, remembered so a theme switch re-colours it.

    A palette token (``PALETTE.x``) is remembered by role, a plain colour as itself, no colour as the default.
    """
    role = getattr(color, "role", None)
    widget.setProperty("themeIcon", name)
    widget.setProperty("themeIconColor", f"role:{role}" if role else (str(color) if color else ""))
    widget.setIcon(icon(name, color))


def reapply_themed_icon(widget: Any) -> None:
    """Re-render an icon set with ``set_themed_icon`` in the active palette."""
    stored = widget.property("themeIconColor") or ""
    color = getattr(PALETTE, stored[5:]) if stored.startswith("role:") else (stored or None)
    widget.setIcon(icon(widget.property("themeIcon"), color))


def app_icon_path():  # noqa: ANN201
    """assets/unstuck.ico, from the source tree or a PyInstaller bundle (regenerate: scripts/make_icon.py)."""
    import sys
    from pathlib import Path

    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent.parent))
    return base / "assets" / "unstuck.ico"


def app_icon() -> QIcon:
    path = app_icon_path()
    return QIcon(str(path)) if path.exists() else QIcon()
