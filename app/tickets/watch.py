"""Keep watching a ticket after it was prepared: which tickets are watched, which red episodes count as the
problem coming back, and what a re-check result means for the ticket. Pure rules (no I/O, no clock).

A ticket is watched while it is a draft or "sent by you", at most 14 days old, and has a stored reference
(what it was about). Tickets prepared before this feature have no reference, so they are never watched.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.core.models import Ticket, TicketStatus, VerificationVerdict
from app.core.red_alert import RedKind
from app.verification.models import Focus, MetricWindow, RecheckResult

WATCH_DAYS = 14
MAX_RECURRENCES = 20  # recurrence events kept per ticket
SHOWN_RECURRENCES = 5  # latest recurrences listed in the ticket body
RECENT_RECURRENCE_H = 24  # "came back recently" window for the intermittent-problem warning

WATCHED_STATUSES = frozenset({TicketStatus.DRAFT.value, TicketStatus.SENT_BY_USER.value})

_CATEGORY_FOCUS = {"high_cpu": Focus.CPU, "high_memory": Focus.MEMORY, "low_disk": Focus.DISK,
                   "network": Focus.NETWORK}

RED_FOCUS: dict[RedKind, Focus] = {RedKind.CPU: Focus.CPU, RedKind.MEMORY: Focus.MEMORY, RedKind.DISK: Focus.DISK}

OUTCOME_LABEL = {"verified_fixed": "Verified fixed", "better_still_high": "Better, but still high",
                 "still_happening": "Still happening", "couldnt_tell": "Couldn't tell"}


class TicketReference(BaseModel):
    """What a ticket is about, for watching: the focus, the drive (disk only) and the measurements of the
    problem a re-check compares against. ``window is None`` (source "none") means no usable measurements:
    recurrences are still logged, but a re-check is impossible."""

    model_config = ConfigDict(frozen=True)

    focus: Focus
    disk_mount: str | None = None
    window: MetricWindow | None = None
    source: Literal["fix_after", "diagnosis", "none"] = "none"


def focus_for_category(category: str | None) -> Focus | None:
    return _CATEGORY_FOCUS.get(category or "")


def is_watched(ticket: Ticket, now: datetime) -> bool:
    return (ticket.reference is not None and ticket.status in WATCHED_STATUSES
            and now - ticket.created_at <= timedelta(days=WATCH_DAYS))


def can_recheck(ticket: Ticket, now: datetime) -> bool:
    return is_watched(ticket, now) and (ticket.reference or {}).get("window") is not None


def _drive(mount: str | None) -> str | None:
    return mount.rstrip("\\/").upper() if mount is not None else None


def recurrence_matches(ticket: Ticket, kind: RedKind, mount: str | None) -> bool:
    """Does this red episode count as the ticket's problem coming back? Disk: only on the same drive."""
    focus = RED_FOCUS.get(kind)
    if focus is None or ticket.reference is None or ticket.reference.get("focus") != focus.value:
        return False
    if focus is Focus.DISK:
        return _drive(mount) == _drive(ticket.reference.get("disk_mount"))
    return True


def recheck_outcome(result: RecheckResult, recurred_during: bool) -> tuple[str, str | None]:
    """(outcome, new status or None). Closing needs an improvement, the problem gone from the NOW window and
    no recurrence while the re-check was measuring."""
    if result.verdict is VerificationVerdict.IMPROVED:
        if not result.still_present and not recurred_during:
            return "verified_fixed", TicketStatus.CLOSED_VERIFIED.value
        return "better_still_high", None
    if result.verdict is VerificationVerdict.UNRESOLVED:
        return "still_happening", None
    return "couldnt_tell", None
