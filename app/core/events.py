"""A small, thread-safe, synchronous publish/subscribe event bus.

Kept framework-agnostic (no Qt) so the core can be tested headlessly. The UI layer
bridges events onto the Qt main thread itself.
"""

from __future__ import annotations

import logging
import threading
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.core.models import utc_now

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Event:
    name: str
    payload: dict[str, Any] = field(default_factory=dict)
    timestamp: datetime = field(default_factory=utc_now)


Handler = Callable[[Event], None]

WILDCARD = "*"


class EventBus:
    def __init__(self) -> None:
        self._handlers: dict[str, list[Handler]] = defaultdict(list)
        self._lock = threading.RLock()

    def subscribe(self, name: str, handler: Handler) -> Callable[[], None]:
        """Register ``handler`` for ``name`` (or ``"*"`` for all). Returns an unsubscribe function."""
        with self._lock:
            self._handlers[name].append(handler)

        def unsubscribe() -> None:
            with self._lock:
                if handler in self._handlers.get(name, []):
                    self._handlers[name].remove(handler)

        return unsubscribe

    def publish(self, name: str, **payload: Any) -> Event:
        """Deliver an event to subscribers. A failing handler is logged and does not stop others."""
        event = Event(name=name, payload=payload)
        with self._lock:
            handlers = [*self._handlers.get(name, []), *self._handlers.get(WILDCARD, [])]
        for handler in handlers:
            try:
                handler(event)
            except Exception:
                logger.exception("Event handler failed", extra={"context": {"event": name}})
        return event


class EventNames:
    """Canonical event names (extended in later phases)."""

    APP_STARTED = "app.started"
    APP_STOPPING = "app.stopping"
    HEALTH_CHECKED = "health.checked"
    SETTINGS_CHANGED = "settings.changed"
