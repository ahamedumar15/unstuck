"""Services the main window hands to every page (navigation, notifications, app context)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from app.core.errors import ConfigError
from app.core.orchestrator import AppContext


class PageKey(StrEnum):
    OVERVIEW = "overview"
    ASSISTANT = "assistant"
    HEALTH = "health"
    HISTORY = "history"
    TICKETS = "tickets"
    PRODUCTIVITY = "productivity"
    SETTINGS = "settings"


@dataclass(slots=True)
class UiServices:
    ctx: AppContext
    navigate: Callable[[PageKey], None]
    notify: Callable[[str], None]
    # Open the assistant and send a message (e.g. "Ask Unstuck about this" on an instant fix).
    ask_assistant: Callable[[str], None] = lambda text: None
    # True while a critical (red) alert is active and alerts are on: Voice mode then skips its greeting.
    alert_active: Callable[[], bool] = lambda: False

    def set_demo_mode(self, enabled: bool) -> bool:
        """Persist the demo-mode preference. Returns False (and notifies) on failure."""
        try:
            self.ctx.update_preferences({"demo_mode": enabled})
        except ConfigError as exc:
            self.notify(f"Could not change demo mode: {exc}")
            return False
        self.notify("Demo mode on — sample data is labelled DEMO." if enabled else "Demo mode off.")
        return True
