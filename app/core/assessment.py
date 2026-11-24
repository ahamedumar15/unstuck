"""Summarise a SystemSnapshot into an overall device status with plain-language reasons.

Thresholds are deliberately conservative and only describe what was measured; they do not
claim a cause. The diagnosis engine (later phase) does the actual reasoning.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.core.models import HealthState, NetworkState, SystemSnapshot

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
