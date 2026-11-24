"""Memory (RAM) collector."""

from __future__ import annotations

from app.core.models import MemoryReading
from app.monitoring.backend import SystemBackend

GB = 1024**3


class MemoryCollector:
    def __init__(self, backend: SystemBackend) -> None:
        self._backend = backend

    def collect(self) -> MemoryReading:
        raw = self._backend.memory()
        return MemoryReading(
            total_gb=raw.total / GB,
            available_gb=raw.available / GB,
            used_gb=raw.used / GB,
            percent=max(0.0, min(100.0, raw.percent)),
        )
