"""CPU collector."""

from __future__ import annotations

from app.core.models import CpuReading
from app.monitoring.backend import SystemBackend


class CpuCollector:
    def __init__(self, backend: SystemBackend) -> None:
        self._backend = backend
        self._counts: tuple[int | None, int | None] | None = None

    @property
    def logical_cores(self) -> int | None:
        if self._counts is None:
            self._counts = self._backend.cpu_counts()
        return self._counts[0]

    def collect(self) -> CpuReading:
        percent = max(0.0, min(100.0, float(self._backend.cpu_percent())))
        if self._counts is None:
            self._counts = self._backend.cpu_counts()  # static: read once
        logical, physical = self._counts
        return CpuReading(
            percent=percent,
            logical_cores=logical,
            physical_cores=physical,
            frequency_mhz=self._backend.cpu_frequency_mhz(),
        )
