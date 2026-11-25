"""Controlled simulation of a laptop for demo mode.

``SimulatedBackend`` implements the same ``SystemBackend`` interface as the live psutil
backend, so simulated readings flow through the *real* collectors, charts and growth
detector. Every snapshot it produces is marked ``is_demo=True`` and lists the active
scenarios, and simulated process names start with "Demo" so they can't be mistaken for
real programs.

Scenarios can be started and stopped independently:
- MEMORY_GROWTH: ``DemoLeak.exe`` gains memory steadily.
- HIGH_CPU: ``DemoCpuHog.exe`` saturates the CPU.
- LOW_DISK: drive C: fills to ~99%.
- NETWORK_INSTABILITY: slow and frequently failing connections.
"""

from __future__ import annotations

import math
import random
import socket
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from app.monitoring.backend import (
    RawDisk,
    RawDiskIo,
    RawInterface,
    RawMemory,
    RawProcess,
    RawProcessSample,
)

GB = 1024**3
MB = 1024**2


class Scenario(StrEnum):
    MEMORY_GROWTH = "memory_growth"
    HIGH_CPU = "high_cpu"
    LOW_DISK = "low_disk"
    NETWORK_INSTABILITY = "network_instability"


@dataclass(frozen=True, slots=True)
class ScenarioInfo:
    title: str
    description: str


SCENARIOS: dict[Scenario, ScenarioInfo] = {
    Scenario.MEMORY_GROWTH: ScenarioInfo(
        "Growing memory", "DemoLeak.exe gains about 8 MB every second."),
    Scenario.HIGH_CPU: ScenarioInfo(
        "High CPU", "DemoCpuHog.exe keeps the processor above 90%."),
    Scenario.LOW_DISK: ScenarioInfo(
        "Low disk space", "Drive C: fills to about 99% (6 GB free)."),
    Scenario.NETWORK_INSTABILITY: ScenarioInfo(
        "Network instability", "Connections take ~420 ms and about 40% of attempts fail."),
}

LOW_DISK_FREE_GB = 6
LEAK_START_MB = 250.0
LEAK_RATE_MB_PER_S = 8.0
LEAK_CAP_MB = 5000.0
CORES = 8


class ScenarioController:
    """Thread-safe on/off state of each scenario, with start times."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._started: dict[Scenario, float] = {}
        self.closed_pids: set[int] = set()  # simulated apps closed by demo actions
        self.recycle_bin_emptied = False
        # Free space (GB) after a demo disk fix: freeing 9.2 GB of temp files from a nearly full
        # drive leaves it at 15.2 GB, not back at the calm baseline. None = no disk fix applied.
        self.disk_free_gb: float | None = None

    def start(self, scenario: Scenario) -> None:
        with self._lock:
            self._started.setdefault(scenario, self._clock())
            if scenario is Scenario.LOW_DISK:
                self.disk_free_gb = None

    def stop(self, scenario: Scenario) -> None:
        with self._lock:
            self._started.pop(scenario, None)

    def stop_all(self) -> None:
        with self._lock:
            self._started.clear()
            self.closed_pids.clear()
            self.recycle_bin_emptied = False
            self.disk_free_gb = None

    def is_active(self, scenario: Scenario) -> bool:
        with self._lock:
            return scenario in self._started

    def elapsed(self, scenario: Scenario) -> float | None:
        with self._lock:
            started = self._started.get(scenario)
        return None if started is None else self._clock() - started

    def active(self) -> list[Scenario]:
        with self._lock:
            return [s for s in Scenario if s in self._started]

    def active_names(self) -> list[str]:
        return [SCENARIOS[s].title for s in self.active()]


DEMO_CPU_HOG = (7777, "DemoCpuHog.exe")
DEMO_LEAK = (6666, "DemoLeak.exe")

# (pid, name, share of total CPU %, resident memory MB)
_BASELINE_PROCESSES: list[tuple[int, str, float, float]] = [
    (4120, "Teams.exe", 6.0, 820.0),
    (8832, "chrome.exe", 4.5, 1450.0),
    (6620, "Outlook.exe", 1.8, 610.0),
    (1204, "OneDrive.exe", 0.9, 180.0),
    (3316, "MsMpEng.exe", 1.2, 240.0),
    (9020, "Code.exe", 2.1, 690.0),
    (5512, "explorer.exe", 0.6, 150.0),
    (2208, "svchost.exe", 0.4, 95.0),
]


class SimulatedBackend:
    is_simulated = True

    def __init__(
        self,
        controller: ScenarioController | None = None,
        clock: Callable[[], float] = time.monotonic,
        seed: int = 7,
    ) -> None:
        self.controller = controller or ScenarioController(clock)
        self._clock = clock
        self._t0 = clock()
        self._rng = random.Random(seed)  # deterministic noise
        self._rng_lock = threading.Lock()

    # ------------------------------------------------------------------ helpers
    def _t(self) -> float:
        return self._clock() - self._t0

    def _noise(self, spread: float) -> float:
        with self._rng_lock:
            return self._rng.uniform(-spread, spread)

    def _chance(self, probability: float) -> bool:
        with self._rng_lock:
            return self._rng.random() < probability

    def _leak_mb(self) -> float:
        elapsed = self.controller.elapsed(Scenario.MEMORY_GROWTH)
        return 0.0 if elapsed is None else min(LEAK_CAP_MB, LEAK_RATE_MB_PER_S * elapsed)

    # ------------------------------------------------------------------ CPU / memory
    def cpu_percent(self) -> float:
        if self.controller.is_active(Scenario.HIGH_CPU):
            return max(0.0, min(100.0, 94.0 + self._noise(3)))
        return max(0.0, 18.0 + 6.0 * math.sin(self._t() / 9.0) + self._noise(3))

    def cpu_counts(self) -> tuple[int | None, int | None]:
        return CORES, CORES // 2

    def cpu_frequency_mhz(self) -> float | None:
        return 2400.0

    def memory(self) -> RawMemory:
        total = 16 * GB
        used = int((7.6 + 0.3 * math.sin(self._t() / 20.0)) * GB + self._leak_mb() * MB)
        used = min(used, total - 200 * MB)
        return RawMemory(total=total, available=total - used, used=used, percent=used / total * 100)

    # ------------------------------------------------------------------ disks
    def disks(self) -> tuple[list[RawDisk], list[str]]:
        total = 476 * GB
        if self.controller.disk_free_gb is not None:  # after a demo disk fix: only what was freed
            used = total - int(self.controller.disk_free_gb * GB)
        elif self.controller.is_active(Scenario.LOW_DISK):
            used = total - LOW_DISK_FREE_GB * GB
        else:
            used = 310 * GB
        return [RawDisk(mount="C:\\", total=total, used=used, free=total - used)], []

    def disk_io(self) -> RawDiskIo | None:
        t = self._t()
        return RawDiskIo(read_bytes=int(t * 2.5 * MB), write_bytes=int(t * 1.1 * MB))

    # ------------------------------------------------------------------ processes
    def processes(self) -> RawProcessSample:
        procs: list[RawProcess] = []
        for pid, name, share, mem in _BASELINE_PROCESSES:
            if pid in self.controller.closed_pids:
                continue
            cpu = max(0.0, share + self._noise(share * 0.3)) * CORES
            procs.append(self._proc(pid, name, cpu, mem + self._noise(mem * 0.01)))
        if self.controller.is_active(Scenario.HIGH_CPU):
            procs.append(self._proc(7777, "DemoCpuHog.exe", (78.0 + self._noise(3)) * CORES, 120.0))
        if self.controller.is_active(Scenario.MEMORY_GROWTH):
            procs.append(self._proc(6666, "DemoLeak.exe", 1.5 * CORES, LEAK_START_MB + self._leak_mb()))
        return RawProcessSample(processes=procs, restricted=0)

    def process_statuses(self, pids: list[int]) -> dict[int, str | None]:
        return {pid: "running" for pid in pids}

    def process_scripts(self, pids: list[int]) -> dict[int, str | None]:
        return {}  # the simulated processes are named apps, not scripts

    def close(self) -> None:
        pass

    @staticmethod
    def _proc(pid: int, name: str, cpu_raw: float, mem_mb: float) -> RawProcess:
        return RawProcess(pid=pid, name=name, cpu_percent=cpu_raw, rss_bytes=int(mem_mb * MB),
                          memory_percent=mem_mb * MB / (16 * GB) * 100, status="running")

    # ------------------------------------------------------------------ network
    def interfaces(self) -> list[RawInterface]:
        t = self._t()
        return [
            RawInterface(name="Wi-Fi", is_up=True, speed_mbps=300.0, bytes_sent=int(t * 40_000),
                         bytes_recv=int(t * 180_000), errors=0, drops=0),
            RawInterface(name="Ethernet", is_up=False, speed_mbps=None, bytes_sent=0, bytes_recv=0,
                         errors=0, drops=0),
        ]

    def resolve(self, host: str, timeout: float) -> str:
        return "203.0.113.10"  # documentation-range address: never a real host

    def tcp_connect(self, ip: str, port: int, timeout: float) -> float:
        if self.controller.is_active(Scenario.NETWORK_INSTABILITY):
            if self._chance(0.4):
                raise socket.timeout("simulated connection timeout")
            return 420.0 + self._noise(100)  # always above the 300 ms "degraded" threshold
        return 32.0 + self._noise(6)
