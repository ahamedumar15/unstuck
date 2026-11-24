"""Disk space and throughput collector."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import time

from app.core.models import DiskIo, DiskUsage
from app.monitoring.backend import RawDiskIo, SystemBackend

GB = 1024**3


@dataclass(frozen=True, slots=True)
class DiskSample:
    disks: list[DiskUsage]
    io: DiskIo | None
    problems: list[str]


class DiskCollector:
    def __init__(self, backend: SystemBackend, clock: Callable[[], float] = time.monotonic) -> None:
        self._backend = backend
        self._clock = clock
        self._last_io: tuple[float, RawDiskIo] | None = None

    def collect(self) -> DiskSample:
        raw_disks, problems = self._backend.disks()
        disks = [
            DiskUsage(mount=d.mount, used_gb=d.used / GB, total_gb=d.total / GB, free_gb=d.free / GB)
            for d in raw_disks
        ]
        return DiskSample(disks=disks, io=self._io_rate(), problems=problems)

    def _io_rate(self) -> DiskIo | None:
        """Throughput since the previous sample. None on the first sample or if unsupported."""
        raw = self._backend.disk_io()
        now = self._clock()
        previous = self._last_io
        self._last_io = (now, raw) if raw is not None else None
        if raw is None or previous is None:
            return None
        elapsed = now - previous[0]
        if elapsed <= 0:
            return None
        # Counters can reset (e.g. after resume); never report negative throughput.
        read = max(0, raw.read_bytes - previous[1].read_bytes) / elapsed
        write = max(0, raw.write_bytes - previous[1].write_bytes) / elapsed
        return DiskIo(read_bytes_per_s=read, write_bytes_per_s=write)
