"""Productivity timer: how long it took from the user's first message to a verified verdict.

Measured, never estimated:
- the start is the moment the user sent their first message in the conversation;
- the end is the moment a verification verdict was reached;
- interactions are counted as they happen (messages sent and fix-card buttons pressed);
- the comparison uses only a baseline the user measured themselves and entered in Settings
  (or in the environment). Without one, nothing is compared and nothing is claimed.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.core.models import VerificationVerdict, utc_now
from app.i18n import t


class Baseline(BaseModel):
    """A manually measured baseline: time (and interactions) to resolve an issue without Unstuck."""

    model_config = ConfigDict(frozen=True)

    seconds: float | None = None
    interactions: int | None = None
    source: str = ""  # where the number came from (survey median, personal setting); shown with savings

    @property
    def is_set(self) -> bool:
        return self.seconds is not None and self.seconds > 0


class ProductivityReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    started_at: datetime  # the user's first message
    verified_at: datetime
    seconds_to_verdict: float
    interactions: int
    approved_actions: int
    verdict: VerificationVerdict
    category: str | None = None
    session_id: str | None = None
    fix_id: int | None = None
    simulated: bool = False
    baseline_seconds: float | None = None
    baseline_interactions: int | None = None
    baseline_source: str | None = None

    @property
    def saved_seconds(self) -> float | None:
        """Baseline − measured time. None without a baseline (never guessed)."""
        if self.baseline_seconds is None or self.baseline_seconds <= 0:
            return None
        return self.baseline_seconds - self.seconds_to_verdict

    def lines(self, lang: str = "en") -> list[str]:
        out = [t("prod.line", lang, elapsed=format_duration(self.seconds_to_verdict, lang),
                 interactions=self.interactions, approved=self.approved_actions)]
        saved = self.saved_seconds
        if saved is None:
            out.append(t("prod.no_baseline", lang))
        else:
            key = "prod.faster" if saved >= 0 else "prod.slower"
            out.append(t(key, lang, diff=format_duration(abs(saved), lang),
                         baseline=format_duration(self.baseline_seconds or 0, lang)))
            if self.baseline_source:
                out.append(f"Baseline: {self.baseline_source}.")
        if self.baseline_interactions:
            out.append(t("prod.interactions_baseline", lang, count=self.baseline_interactions))
        return out


def format_duration(seconds: float, lang: str = "en") -> str:
    total = max(0, int(round(seconds)))
    minutes, secs = divmod(total, 60)
    return t("dur.minutes", lang, m=minutes, s=secs) if minutes else t("dur.seconds", lang, s=secs)


class ProductivityTracker:
    """Counts one conversation's interactions, from the first message to each verified verdict."""

    def __init__(self, now: Callable[[], datetime] = utc_now) -> None:
        self._now = now
        self._lock = threading.Lock()
        self.started_at: datetime | None = None
        self.interactions = 0
        self.approved_actions = 0

    def message(self) -> None:
        """The user sent a message. The first one starts the timer."""
        with self._lock:
            if self.started_at is None:
                self.started_at = self._now()
            self.interactions += 1

    def interaction(self) -> None:
        """A button the user pressed (reject, review again, review forced end, ...)."""
        with self._lock:
            self.interactions += 1

    def approved(self) -> None:
        """The user pressed APPROVE FIX."""
        with self._lock:
            self.interactions += 1
            self.approved_actions += 1

    def report(self, verdict: VerificationVerdict, verified_at: datetime, baseline: Baseline, *,
               category: str | None = None, session_id: str | None = None, fix_id: int | None = None,
               simulated: bool = False) -> ProductivityReport | None:
        """None if no message started the timer (e.g. a fix started from Device Health)."""
        with self._lock:
            if self.started_at is None:
                return None
            return ProductivityReport(
                started_at=self.started_at, verified_at=verified_at,
                seconds_to_verdict=max(0.0, (verified_at - self.started_at).total_seconds()),
                interactions=self.interactions, approved_actions=self.approved_actions, verdict=verdict,
                category=category, session_id=session_id, fix_id=fix_id, simulated=simulated,
                baseline_seconds=baseline.seconds if baseline.is_set else None,
                baseline_interactions=baseline.interactions if baseline.interactions else None,
                baseline_source=baseline.source or None if (baseline.is_set or baseline.interactions) else None,
            )
