"""Summarise a SystemSnapshot into an overall device status with plain-language reasons.

Thresholds are deliberately conservative and only describe what was measured; they do not
claim a cause. The diagnosis engine (later phase) does the actual reasoning.
"""

from __future__ import annotations

from dataclasses import dataclass

from collections.abc import Sequence

from app.core.models import DiskUsage, HealthState, NetworkState, SystemSnapshot

CPU_WARN, CPU_HIGH = 70.0, 90.0
MEMORY_WARN, MEMORY_HIGH = 80.0, 92.0
DISK_WARN, DISK_HIGH = 85.0, 95.0

NETWORK_TEXT: dict[NetworkState, str] = {
    NetworkState.CHECKING: "Checking connection…",
    NetworkState.ONLINE: "Online",
    NetworkState.DEGRADED: "Unstable",
    NetworkState.ENDPOINT_UNREACHABLE: "Online",
    NetworkState.DNS_FAILURE: "DNS problem",
    NetworkState.NO_INTERNET: "No internet",
    NetworkState.NO_NETWORK: "Disconnected",
    NetworkState.CHECKS_DISABLED: "Checks off",
}


def system_drive(disks: Sequence[DiskUsage]) -> DiskUsage | None:
    """The Windows system drive (C:) if present, otherwise the first readable drive. The one drive the diagnosis
    rules judge and the fixes free space on, so it is also the only drive that can turn the dot red."""
    for disk in disks:
        if disk.mount.upper().startswith("C:"):
            return disk
    return disks[0] if disks else None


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
    system = system_drive(snapshot.disks)
    for disk in snapshot.disks:
        # Another drive (a USB stick, an SD card, a data drive) is shown, but only ever as a warning: the rules
        # can't diagnose it and no fix frees space on it, so it must not start a red alert that never gets a card.
        check(disk.percent, DISK_WARN, DISK_HIGH if disk is system else float("inf"),
              f"Drive {disk.mount} is {{:.0f}}% full")

    network = snapshot.network
    if network is not None:
        if network.state in {NetworkState.NO_NETWORK, NetworkState.NO_INTERNET}:
            reasons.append((HealthState.WARNING, network.detail or "No internet connection"))
        elif network.state is NetworkState.DEGRADED:
            reasons.append((HealthState.WARNING, "Network connection is slow or unstable"))
        elif network.state is NetworkState.DNS_FAILURE:
            reasons.append((HealthState.WARNING, "Website names aren't resolving (DNS)"))
        # ENDPOINT_UNREACHABLE is not a device problem: the internet itself works.

    for growth in snapshot.memory_growth[:2]:
        reasons.append((HealthState.WARNING,
                        f"{growth.name} memory grew {growth.growth_mb:.0f} MB in "
                        f"{growth.observed_seconds / 60:.0f} min"))

    if any(s is HealthState.ERROR for s, _ in reasons):
        state, headline = HealthState.ERROR, "Your laptop is under heavy load"
    elif reasons:
        state, headline = HealthState.WARNING, "A few things need attention"
    else:
        state, headline = HealthState.OK, "Your laptop is running smoothly"
    return DeviceAssessment(state=state, headline=headline, reasons=[text for _, text in reasons])
