"""Where pages get device data from.

Phase 1 ships two sources:
- ``NotConnectedSource``: honest "monitoring not connected" (returns nothing).
- ``app.demo.data.DemoDeviceSource``: clearly-labelled sample data (demo mode only).

Phase 2 adds a live psutil-backed source implementing the same protocol.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Protocol

from app.core.models import MetricSeries, SystemSnapshot


class Metric(StrEnum):
    CPU = "cpu"
    MEMORY = "memory"
    LATENCY = "latency"


class DeviceDataSource(Protocol):
    @property
    def connected(self) -> bool: ...

    @property
    def is_demo(self) -> bool: ...

    def snapshot(self) -> SystemSnapshot | None: ...

    def history(self, metric: Metric) -> MetricSeries | None: ...


class NotConnectedSource:
    """Used when no real monitoring is available and demo mode is off."""

    connected = False
    is_demo = False

    def snapshot(self) -> SystemSnapshot | None:
        return None

    def history(self, metric: Metric) -> MetricSeries | None:
        return None
