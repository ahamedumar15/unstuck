"""Process collector and memory-growth tracking.

Growth detection is deliberately cautious. A process is only reported when its memory
rose steadily over at least a minute, and it is described as *potentially* growing, never
as a confirmed leak.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
import logging
import time

from app.core.models import MemoryGrowth, ProcessInfo
from app.monitoring.scripts import is_interpreter
from app.monitoring.backend import RawProcess, SystemBackend

logger = logging.getLogger(__name__)

MB = 1024**2

# Growth-detection thresholds (documented in docs/MONITORING.md).
GROWTH_MIN_OBSERVED_S = 60.0
GROWTH_MIN_SAMPLES = 10
GROWTH_MIN_MB = 50.0
GROWTH_MIN_RELATIVE = 0.10  # at least +10% of the starting size
GROWTH_MIN_RATE_MB_PER_MIN = 5.0
GROWTH_MIN_RISING_FRACTION = 0.7  # share of steps that didn't shrink
GROWTH_WINDOW_S = 600.0  # analyse the last 10 minutes


@dataclass(frozen=True, slots=True)
class ProcessSample:
    by_cpu: list[ProcessInfo]
    by_memory: list[ProcessInfo]
    total: int
    restricted: int


class MemoryGrowthTracker:
    """Keeps a bounded RSS history per process (keyed by pid *and* name, so a reused PID
    never merges two different programs)."""

    def __init__(self, window_s: float = GROWTH_WINDOW_S) -> None:
        self._window_s = window_s
        self._history: dict[tuple[int, str], deque[tuple[float, float]]] = {}

    def update(self, now: float, processes: list[RawProcess]) -> None:
        seen: set[tuple[int, str]] = set()
        for proc in processes:
            if proc.rss_bytes is None:
                continue
            key = (proc.pid, proc.name)
            seen.add(key)
            series = self._history.setdefault(key, deque())
            series.append((now, proc.rss_bytes / MB))
            while series and now - series[0][0] > self._window_s:
                series.popleft()
        for key in list(self._history):
            if key not in seen:
                del self._history[key]  # process ended

    def findings(self) -> list[MemoryGrowth]:
        results = [g for key, series in self._history.items() if (g := _analyse(key, series)) is not None]
        return sorted(results, key=lambda g: g.rate_mb_per_min, reverse=True)

    @property
    def tracked(self) -> int:
        return len(self._history)


def _analyse(key: tuple[int, str], series: deque[tuple[float, float]]) -> MemoryGrowth | None:
    if len(series) < GROWTH_MIN_SAMPLES:
        return None
    t0, start_mb = series[0]
    t_last, current_mb = series[-1]
    observed = t_last - t0
    if observed < GROWTH_MIN_OBSERVED_S:
        return None
    growth = current_mb - start_mb
    if growth < GROWTH_MIN_MB or (start_mb > 0 and growth / start_mb < GROWTH_MIN_RELATIVE):
        return None
    points = list(series)
    rising = sum(1 for a, b in zip(points, points[1:]) if b[1] >= a[1]) / (len(points) - 1)
    if rising < GROWTH_MIN_RISING_FRACTION:
        return None
    rate = _slope(points) * 60.0  # MB per minute (least-squares, robust to single spikes)
    if rate < GROWTH_MIN_RATE_MB_PER_MIN:
        return None
    return MemoryGrowth(
        pid=key[0], name=key[1], start_mb=round(start_mb, 1), current_mb=round(current_mb, 1),
        rate_mb_per_min=round(rate, 1), observed_seconds=round(observed, 1), samples=len(points),
    )


def _slope(points: list[tuple[float, float]]) -> float:
    n = len(points)
    mean_t = sum(t for t, _ in points) / n
    mean_v = sum(v for _, v in points) / n
    denom = sum((t - mean_t) ** 2 for t, _ in points)
    if denom == 0:
        return 0.0
    return sum((t - mean_t) * (v - mean_v) for t, v in points) / denom


class ProcessCollector:
    def __init__(
        self,
        backend: SystemBackend,
        logical_cores: Callable[[], int | None],
        clock: Callable[[], float] = time.monotonic,
        top_n: int = 15,
    ) -> None:
        self._backend = backend
        self._logical_cores = logical_cores
        self._clock = clock
        self._top_n = top_n
        self.growth = MemoryGrowthTracker()
        self.details: dict[int, str] = {}  # pid → script file name, for interpreter processes
        self._detail_cache: dict[int, tuple[str, str | None]] = {}

    def collect(self) -> ProcessSample:
        raw = self._backend.processes()
        # Unstuck's own memory rises while it starts up: not a problem to report about another program.
        own = self._own_pids()
        self.growth.update(self._clock(), [p for p in raw.processes if p.pid not in own])
        cores = max(1, self._logical_cores() or 1)
        infos = [self._to_info(p, cores) for p in raw.processes]
        by_cpu = sorted(infos, key=lambda p: (p.cpu_percent, p.memory_mb), reverse=True)[: self._top_n]
        by_mem = sorted(infos, key=lambda p: p.memory_mb, reverse=True)[: self._top_n]
        statuses = self._backend.process_statuses(sorted({p.pid for p in by_cpu + by_mem}))
        growing = {g.pid for g in self.growth.findings()}
        shown = by_cpu + by_mem + [p for p in infos if p.pid in growing]
        self._update_details(shown)
        by_cpu = [p.model_copy(update={"status": statuses.get(p.pid), "detail": self.details.get(p.pid)})
                  for p in by_cpu]
        by_mem = [p.model_copy(update={"status": statuses.get(p.pid), "detail": self.details.get(p.pid)})
                  for p in by_mem]
        return ProcessSample(by_cpu=by_cpu, by_memory=by_mem, total=len(raw.processes), restricted=raw.restricted)

    def _own_pids(self) -> set[int]:
        """Unstuck's own PIDs from the backend (optional: none for a backend without ``own_pids``)."""
        reader = getattr(self._backend, "own_pids", None)
        if reader is None:
            return set()
        try:
            return set(reader())
        except Exception:  # never fail process collection over it: report everything, as before
            logger.debug("Could not read Unstuck's own process IDs", exc_info=True)
            return set()

    def _update_details(self, shown: list[ProcessInfo]) -> None:
        """Script names for displayed interpreters, read once per process (cached by pid + name)."""
        reader = getattr(self._backend, "process_scripts", None)
        wanted = {p.pid: p.name for p in shown if is_interpreter(p.name)}
        missing = [pid for pid, name in wanted.items()
                   if pid not in self._detail_cache or self._detail_cache[pid][0] != name]
        if reader is not None and missing:
            try:
                found = reader(missing)
            except Exception:  # optional detail: never fail process collection over it
                found = None  # e.g. the helper timed out under memory pressure: ask again next time, don't cache
            for pid in missing if found is not None else []:
                self._detail_cache[pid] = (wanted[pid], found.get(pid))
        self._detail_cache = {pid: v for pid, v in self._detail_cache.items() if pid in wanted}
        self.details = {pid: d for pid, (_, d) in self._detail_cache.items() if d}

    @staticmethod
    def _to_info(proc: RawProcess, cores: int) -> ProcessInfo:
        # psutil reports per-process CPU relative to one core; normalise to the whole machine.
        cpu = (proc.cpu_percent or 0.0) / cores if proc.cpu_percent is not None else 0.0
        return ProcessInfo(
            pid=proc.pid,
            name=proc.name,
            cpu_percent=round(min(100.0, max(0.0, cpu)), 1),
            memory_mb=round((proc.rss_bytes or 0) / MB, 1),
            memory_percent=round(proc.memory_percent, 2) if proc.memory_percent is not None else None,
            status=proc.status,
        )
