"""Thread-safe store of the latest readings and short histories.

Worker threads write; the UI (and later the diagnosis engine) read. Readers get immutable
models, so no lock is held while the UI renders. Everything stays in memory on this device.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable

from app.core.data_source import Metric
from app.core.models import (
    CollectionError,
    CpuReading,
    DiskIo,
    DiskUsage,
    MemoryGrowth,
    MemoryReading,
    MetricSeries,
    NetworkReport,
    NetworkState,
    ProcessInfo,
    SystemSnapshot,
    utc_now,
)

CPU_MEMORY_HISTORY = 600  # 1 s samples → 10 minutes
LATENCY_HISTORY = 120  # 10 s samples → 20 minutes
CHART_WINDOW_S = {Metric.CPU: 120.0, Metric.MEMORY: 120.0, Metric.LATENCY: 600.0}


class MonitorStore:
    def __init__(
        self,
        *,
        is_simulated: bool,
        clock: Callable[[], float] = time.monotonic,
        scenarios: Callable[[], list[str]] = list,
    ) -> None:
        self.is_simulated = is_simulated
        self._clock = clock
        self._scenarios = scenarios
        self._lock = threading.Lock()
        self._cpu: CpuReading | None = None
        self._memory: MemoryReading | None = None
        self._disks: list[DiskUsage] = []
        self._disk_io: DiskIo | None = None
        self._network: NetworkReport | None = None
        self._by_cpu: list[ProcessInfo] = []
        self._by_memory: list[ProcessInfo] = []
        self._process_count: int | None = None
        self._restricted = 0
        self._growth: list[MemoryGrowth] = []
        self._errors: dict[str, CollectionError] = {}
        self._history: dict[Metric, deque[tuple[float, float]]] = {
            Metric.CPU: deque(maxlen=CPU_MEMORY_HISTORY),
            Metric.MEMORY: deque(maxlen=CPU_MEMORY_HISTORY),
            Metric.LATENCY: deque(maxlen=LATENCY_HISTORY),
        }

    # ------------------------------------------------------------------ writers
    def update_cpu_memory(self, cpu: CpuReading, memory: MemoryReading) -> None:
        now = self._clock()
        with self._lock:
            self._cpu, self._memory = cpu, memory
            self._history[Metric.CPU].append((now, cpu.percent))
            self._history[Metric.MEMORY].append((now, memory.percent))

    def update_processes(
        self, by_cpu: list[ProcessInfo], by_memory: list[ProcessInfo], total: int, restricted: int,
        growth: list[MemoryGrowth],
    ) -> None:
        with self._lock:
            self._by_cpu, self._by_memory = by_cpu, by_memory
            self._process_count, self._restricted, self._growth = total, restricted, growth

    def update_disks(self, disks: list[DiskUsage], io: DiskIo | None, problems: list[str]) -> None:
        with self._lock:
            self._disks, self._disk_io = disks, io
            for key in [k for k in self._errors if k.startswith("disk:")]:
                del self._errors[key]
            for problem in problems:
                self._errors[f"disk:{problem}"] = CollectionError(source="disk", message=problem)

    def update_network(self, report: NetworkReport) -> None:
        now = self._clock()
        with self._lock:
            self._network = report
            if report.latency_ms is not None:
                self._history[Metric.LATENCY].append((now, report.latency_ms))

    def record_error(self, source: str, message: str) -> None:
        with self._lock:
            self._errors[source] = CollectionError(source=source, message=message)

    def clear_error(self, source: str) -> None:
        with self._lock:
            self._errors.pop(source, None)

    # ------------------------------------------------------------------ readers
    @property
    def has_data(self) -> bool:
        with self._lock:
            return self._cpu is not None and self._memory is not None

    def errors(self) -> list[CollectionError]:
        with self._lock:
            return list(self._errors.values())

    def snapshot(self) -> SystemSnapshot | None:
        """The latest readings, or None until CPU and memory have been sampled once."""
        with self._lock:
            if self._cpu is None or self._memory is None:
                return None
            return SystemSnapshot(
                taken_at=utc_now(),
                is_demo=self.is_simulated,
                cpu=self._cpu,
                memory=self._memory,
                disks=list(self._disks),
                disk_io=self._disk_io,
                network=self._network or NetworkReport(state=NetworkState.CHECKING),
                top_processes=list(self._by_cpu),
                top_memory_processes=list(self._by_memory),
                process_count=self._process_count,
                restricted_process_count=self._restricted,
                memory_growth=list(self._growth),
                errors=list(self._errors.values()),
                simulated_scenarios=self._scenarios() if self.is_simulated else [],
            )

    def samples(self, metric: Metric, window_s: float) -> list[tuple[float, float]]:
        """(seconds_ago, value) pairs within the window, oldest first."""
        now = self._clock()
        with self._lock:
            points = list(self._history[metric])
        return [(now - t, v) for t, v in points if now - t <= window_s]

    def history(self, metric: Metric) -> MetricSeries | None:
        points = self.samples(metric, CHART_WINDOW_S[metric])
        if not points:
            return None
        name, unit = {Metric.CPU: ("CPU", "%"), Metric.MEMORY: ("Memory", "%"),
                      Metric.LATENCY: ("Latency", "ms")}[metric]
        return MetricSeries(
            name=name, unit=unit,
            seconds_ago=[round(ago, 2) for ago, _ in points],
            values=[v for _, v in points],
            is_demo=self.is_simulated,
        )
