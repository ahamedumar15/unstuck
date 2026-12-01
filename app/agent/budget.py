"""Daily token budget for the investigation agent.

Spend is counted from Gemini's ``usage_metadata.total_token_count`` and stored as a preference
(``{"date": "YYYY-MM-DD", "tokens": n}``) so it survives restarts. A new local date starts at zero.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import date
from typing import Any

from app.database.repositories import PreferencesRepository

PREF_KEY = "agent.tokens_today"


class TokenBudget:
    def __init__(
        self,
        prefs: PreferencesRepository,
        limit: Callable[[], int],
        today: Callable[[], date],
    ) -> None:
        self._prefs = prefs
        self._limit = limit
        self._today = today
        self._lock = threading.Lock()

    def remaining(self) -> int:
        with self._lock:
            return max(0, self._limit() - self._spent_today())

    def used_today(self) -> int:
        with self._lock:
            return self._spent_today()

    def exhausted(self) -> bool:
        return self.remaining() <= 0

    def spend(self, tokens: int) -> None:
        if tokens <= 0:
            return
        with self._lock:
            total = self._spent_today() + int(tokens)
            self._prefs.set_many({PREF_KEY: {"date": self._today().isoformat(), "tokens": total}})

    def _spent_today(self) -> int:
        """Tokens spent on the current local date; anything unreadable counts as zero."""
        record: Any = self._prefs.get_all().get(PREF_KEY)
        if not isinstance(record, dict) or record.get("date") != self._today().isoformat():
            return 0
        tokens = record.get("tokens")
        return tokens if isinstance(tokens, int) and not isinstance(tokens, bool) and tokens > 0 else 0
