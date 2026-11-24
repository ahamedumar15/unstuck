"""Static, deterministic sample data for demo mode. Not measurements of this device."""

from __future__ import annotations

import math
from datetime import timedelta

from app.core.data_source import Metric
from app.core.models import (
    ActivityItem,
    DiskUsage,
    FixRecord,
    MetricSeries,
    ProcessInfo,
    SystemSnapshot,
    Ticket,
    TicketSeverity,
    VerificationVerdict,
    WeeklySummary,
    utc_now,
)
from app.database.repositories import week_start

_POINTS = 60  # one sample every 2 s → 2 minutes of history


def _wave(base: float, amp: float, period: float, phase: float = 0.0, noise: float = 0.0) -> list[float]:
    # Deterministic pseudo-variation (no randomness, so tests and screenshots are stable).
    return [
        round(
            base
            + amp * math.sin(i / period + phase)
            + noise * math.sin(i * 2.7 + phase * 3.1),
            1,
        )
        for i in range(_POINTS)
    ]


class DemoDeviceSource:
    connected = True
    is_demo = True

    def snapshot(self) -> SystemSnapshot:
        return SystemSnapshot(
            is_demo=True,
            cpu_percent=72.0,
            memory_used_gb=12.4,
            memory_total_gb=16.0,
            disks=[DiskUsage(mount="C:\\", used_gb=402.0, total_gb=475.0)],
            network_online=True,
            latency_ms=38.0,
            top_processes=[
                ProcessInfo(pid=4120, name="Teams.exe", cpu_percent=31.5, memory_mb=1480.0),
                ProcessInfo(pid=8832, name="chrome.exe", cpu_percent=18.2, memory_mb=2210.0),
                ProcessInfo(pid=1204, name="OneDrive.exe", cpu_percent=9.7, memory_mb=310.0),
                ProcessInfo(pid=6620, name="Outlook.exe", cpu_percent=4.1, memory_mb=640.0),
                ProcessInfo(pid=3316, name="MsMpEng.exe", cpu_percent=3.3, memory_mb=280.0),
                ProcessInfo(pid=9020, name="Code.exe", cpu_percent=2.0, memory_mb=720.0),
            ],
        )

    def history(self, metric: Metric) -> MetricSeries:
        seconds = [float((_POINTS - 1 - i) * 2) for i in range(_POINTS)]
        if metric is Metric.CPU:
            values, name, unit = _wave(62, 14, 6.0, noise=5), "CPU", "%"
        elif metric is Metric.MEMORY:
            values, name, unit = _wave(76, 3, 14.0, phase=1.0, noise=0.8), "Memory", "%"
        else:
            values, name, unit = _wave(42, 9, 4.0, phase=2.0, noise=6), "Latency", "ms"
        return MetricSeries(name=name, unit=unit, seconds_ago=seconds, values=values, is_demo=True)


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
            verdict=VerificationVerdict.RESOLVED,
            is_demo=True,
        ),
        ActivityItem(
            occurred_at=now - timedelta(days=3),
            title="Wi-Fi keeps disconnecting",
            detail="Adapter resets observed; escalated to IT",
            verdict=VerificationVerdict.NO_CHANGE,
            is_demo=True,
        ),
    ]


def demo_weekly_summary() -> WeeklySummary:
    return WeeklySummary(
        week_start=week_start(utc_now()), issues_resolved=3, fixes_applied=4, minutes_saved=52, is_demo=True
    )


def demo_fix_history() -> list[FixRecord]:
    now = utc_now()
    rows = [
        ("Laptop slow during Teams calls", "Teams.exe using 31% CPU and 1.5 GB RAM", "Clear Teams cache",
         VerificationVerdict.IMPROVED, 2, 214),
        ("Low disk space warning", "9.2 GB of temporary files on C:", "Clean temporary files",
         VerificationVerdict.RESOLVED, 27, 168),
        ("Wi-Fi keeps disconnecting", "Repeated adapter resets; cause not confirmed", "Flush DNS cache",
         VerificationVerdict.NO_CHANGE, 72, 305),
        ("Outlook not responding", "Outlook.exe hung for 40 s; no high resource use", "Restart Outlook",
         VerificationVerdict.RESOLVED, 120, 96),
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
