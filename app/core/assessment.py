"""Summarise a SystemSnapshot into an overall device status with plain-language reasons.

Thresholds are deliberately conservative and only describe what was measured; they do not
claim a cause. The diagnosis engine (later phase) does the actual reasoning.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.core.models import HealthState, SystemSnapshot

CPU_WARN, CPU_HIGH = 70.0, 90.0
MEMORY_WARN, MEMORY_HIGH = 80.0, 92.0
DISK_WARN, DISK_HIGH = 85.0, 95.0


@dataclass(frozen=True, slots=True)
class DeviceAssessment:
    state: HealthState
    headline: str
    reasons: list[str]


def assess_snapshot(snapshot: SystemSnapshot) -> DeviceAssessment:
    reasons: list[tuple[HealthState, str]] = []

    def check(value: float, warn: float, high: float, text: str) -> None:
        if value >= high:
            reasons.append((HealthState.ERROR, text.format(value)))
        elif value >= warn:
            reasons.append((HealthState.WARNING, text.format(value)))

    check(snapshot.cpu_percent, CPU_WARN, CPU_HIGH, "CPU usage is {:.0f}%")
    check(snapshot.memory_percent, MEMORY_WARN, MEMORY_HIGH, "Memory usage is {:.0f}%")
    for disk in snapshot.disks:
        check(disk.percent, DISK_WARN, DISK_HIGH, f"Drive {disk.mount} is {{:.0f}}% full")
    if not snapshot.network_online:
        reasons.append((HealthState.WARNING, "No network connection"))

    if any(s is HealthState.ERROR for s, _ in reasons):
        state, headline = HealthState.ERROR, "Your laptop is under heavy load"
    elif reasons:
        state, headline = HealthState.WARNING, "A few things need attention"
    else:
        state, headline = HealthState.OK, "Your laptop is running smoothly"
    return DeviceAssessment(state=state, headline=headline, reasons=[text for _, text in reasons])
