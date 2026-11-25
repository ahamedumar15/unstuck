"""Static sample history for demo mode: activity, fix history, tickets, weekly summary.

Live device readings in demo mode come from ``app.demo.simulator`` instead.
"""

from __future__ import annotations

from datetime import timedelta

from app.core.models import (
    ActivityItem,
    FixRecord,
    Ticket,
    TicketSeverity,
    VerificationVerdict,
    WeeklySummary,
    utc_now,
)
from app.database.repositories import week_start


def demo_activity() -> list[ActivityItem]:
    now = utc_now()
    return [
        ActivityItem(
            occurred_at=now - timedelta(hours=2),
            title="Laptop slow during Teams calls",
            detail="High CPU from Teams.exe; cleared Teams cache",
            verdict=VerificationVerdict.IMPROVED,
            is_demo=True,
        ),
        ActivityItem(
            occurred_at=now - timedelta(days=1, hours=3),
            title="Low disk space warning",
            detail="Temporary files were 9.2 GB; cleaned with approval",
            verdict=VerificationVerdict.IMPROVED,
            is_demo=True,
        ),
        ActivityItem(
            occurred_at=now - timedelta(days=3),
            title="Wi-Fi keeps disconnecting",
            detail="Adapter resets observed; escalated to IT",
            verdict=VerificationVerdict.UNRESOLVED,
            is_demo=True,
        ),
    ]


def demo_weekly_summary() -> WeeklySummary:
    return WeeklySummary(
        week_start=week_start(utc_now()), issues_resolved=3, fixes_applied=4, minutes_saved=None, is_demo=True
    )


def demo_fix_history() -> list[FixRecord]:
    now = utc_now()
    rows = [
        ("Laptop slow during Teams calls", "Teams.exe using 31% CPU and 1.5 GB RAM", "Clear Teams cache",
         VerificationVerdict.IMPROVED, 2, 214),
        ("Low disk space warning", "9.2 GB of temporary files on C:", "Clean temporary files",
         VerificationVerdict.IMPROVED, 27, 168),
        ("Wi-Fi keeps disconnecting", "Repeated adapter resets; cause not confirmed", "Flush DNS cache",
         VerificationVerdict.UNRESOLVED, 72, 305),
        ("Outlook not responding", "Outlook.exe hung for 40 s; no high resource use", "Restart Outlook",
         VerificationVerdict.IMPROVED, 120, 96),
    ]
    return [
        FixRecord(
            id=-(i + 1),
            session_id=None,
            started_at=now - timedelta(hours=hours),
            problem=problem,
            diagnosis=diagnosis,
            action=action,
            approved=True,
            verdict=verdict,
            duration_seconds=float(seconds),
            is_demo=True,
        )
        for i, (problem, diagnosis, action, verdict, hours, seconds) in enumerate(rows)
    ]


def demo_tickets() -> list[Ticket]:
    now = utc_now()
    body = """## Problem
Wi-Fi disconnects several times per hour since Monday.

## Observed evidence
- Wireless adapter reset **6 times** in the last 2 hours (system event log).
- Signal strength during drops: 78–84% (not a weak-signal issue).
- Other devices on the same network were not checked.

## Assumptions (not proven)
- Possibly an outdated wireless driver.

## Actions already tried
| Action | Approved | Result |
|---|---|---|
| Flush DNS cache | Yes | No change |

## Request
Please check the wireless adapter driver version and power-management policy.
"""
    return [
        Ticket(
            id="DEMO-0001",
            session_id=None,
            created_at=now - timedelta(days=3),
            title="Wi-Fi keeps disconnecting",
            severity=TicketSeverity.MEDIUM,
            status="draft",
            summary="Adapter resets observed 6× in 2 h; DNS flush did not help.",
            body_markdown=body,
            is_demo=True,
        ),
        Ticket(
            id="DEMO-0002",
            session_id=None,
            created_at=now - timedelta(days=9),
            title="Docking station display not detected",
            severity=TicketSeverity.LOW,
            status="sent",
            summary="External monitor not detected after sleep; no local fix available.",
            body_markdown="## Problem\nExternal display is not detected after waking from sleep.\n\n"
            "## Observed evidence\n- No display device change events after wake.\n\n"
            "## Request\nPlease check the docking station firmware.",
            is_demo=True,
        ),
    ]
