"""Helpers shared by pages."""

from __future__ import annotations

from datetime import datetime

from app.ui.components.banner import Banner
from app.ui.services import UiServices

NOT_CONNECTED_TEXT = (
    "Live monitoring isn't running, so nothing on this page is a measurement. "
    "Restart Unstuck to start monitoring."
)
DEMO_TEXT = (
    "Demo mode is on. Device values are SIMULATED, not measurements of this laptop. "
    "Start scenarios from Device Health."
)


def data_source_banner(services: UiServices) -> Banner | None:
    """Explain where the numbers on a page come from. None when data is live."""
    source = services.ctx.data_source
    if source.is_demo:
        return Banner(
            "demo", DEMO_TEXT, action_text="Turn off", on_action=lambda: services.set_demo_mode(False)
        )
    if not source.connected:
        return Banner(
            "warning",
            NOT_CONNECTED_TEXT,
            action_text="Preview with demo data",
            on_action=lambda: services.set_demo_mode(True),
        )
    return None


def relative_time(moment: datetime, now: datetime | None = None) -> str:
    now = now or datetime.now(moment.tzinfo)
    seconds = (now - moment).total_seconds()
    if seconds < 60:
        return "just now"
    if seconds < 3600:
        return f"{int(seconds // 60)} min ago"
    if seconds < 86400:
        return f"{int(seconds // 3600)} h ago"
    days = int(seconds // 86400)
    return "yesterday" if days == 1 else f"{days} days ago"


def format_rate(bytes_per_s: float | None) -> str:
    if bytes_per_s is None:
        return "—"
    for unit, size in (("GB/s", 1024**3), ("MB/s", 1024**2), ("KB/s", 1024)):
        if bytes_per_s >= size:
            return f"{bytes_per_s / size:.1f} {unit}"
    return f"{bytes_per_s:.0f} B/s"


def format_duration(seconds: float | None) -> str:
    if seconds is None:
        return "—"
    if seconds < 60:
        return f"{seconds:.0f} s"
    minutes, secs = divmod(int(seconds), 60)
    return f"{minutes} min {secs:02d} s" if minutes < 60 else f"{minutes // 60} h {minutes % 60} min"
