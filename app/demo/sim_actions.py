"""Demo-mode implementation of the action platform interface.

Approved demo actions change only the simulator (stopping a scenario, removing a simulated
app). They never touch this laptop. Every result is labelled as simulated.
"""

from __future__ import annotations

from pathlib import Path

from app.actions.models import ProcessIdentity
from app.actions.temp_cleanup import CleanupStats
from app.demo.simulator import (
    _BASELINE_PROCESSES,
    DEMO_CPU_HOG,
    DEMO_LEAK,
    LEAK_START_MB,
    LOW_DISK_FREE_GB,
    Scenario,
    SimulatedBackend,
)

DEMO_USER = "DEMO\\user"
GB = 1024**3
SIM_TEMP_ROOT = Path("C:/Users/demo/AppData/Local/Temp")  # display only; never accessed


class SimulatedOps:
    simulated = True

    def __init__(self, backend: SimulatedBackend) -> None:
        self._backend = backend
        self._controller = backend.controller

    # ------------------------------------------------------------------ processes
    def _running(self) -> dict[int, str]:
        procs = {pid: name for pid, name, _, _ in _BASELINE_PROCESSES if pid not in self._controller.closed_pids}
        if self._controller.is_active(Scenario.HIGH_CPU):
            procs[DEMO_CPU_HOG[0]] = DEMO_CPU_HOG[1]
        if self._controller.is_active(Scenario.MEMORY_GROWTH):
            procs[DEMO_LEAK[0]] = DEMO_LEAK[1]
        return procs

    def identity(self, pid: int) -> ProcessIdentity | None:
        name = self._running().get(pid)
        if name is None:
            return None
        user = None if name.lower() in ("svchost.exe", "msmpeng.exe") else DEMO_USER  # system-owned in the demo
        return ProcessIdentity(pid=pid, name=name, create_time=1_700_000_000.0 + pid, username=user)

    def current_username(self) -> str | None:
        return DEMO_USER

    def service_pids(self) -> set[int]:
        return {pid for pid, name, _, _ in _BASELINE_PROCESSES if name.lower() == "svchost.exe"}

    def own_pids(self) -> set[int]:
        return set()

    def process_memory_mb(self, pid: int) -> float | None:
        if pid == DEMO_LEAK[0]:
            return LEAK_START_MB + self._backend._leak_mb()  # noqa: SLF001
        for p_pid, _, _, mem in _BASELINE_PROCESSES:
            if p_pid == pid:
                return mem
        return 120.0 if pid == DEMO_CPU_HOG[0] else None

    def window_count(self, pid: int) -> int:
        return 0 if pid == DEMO_LEAK[0] else (1 if pid in self._running() else 0)  # DemoLeak is windowless

    def request_close(self, pid: int) -> int:
        if self.window_count(pid) == 0:
            return 0
        self._remove(pid)
        return 1

    def wait_for_exit(self, identity: ProcessIdentity, timeout_s: float) -> bool:
        return identity.pid not in self._running()

    def terminate(self, identity: ProcessIdentity) -> None:
        self._remove(identity.pid)

    def _remove(self, pid: int) -> None:
        if pid == DEMO_CPU_HOG[0]:
            self._controller.stop(Scenario.HIGH_CPU)
        elif pid == DEMO_LEAK[0]:
            self._controller.stop(Scenario.MEMORY_GROWTH)
        else:
            self._controller.closed_pids.add(pid)

    # ------------------------------------------------------------------ files
    def approved_temp_roots(self) -> list[Path]:
        return [SIM_TEMP_ROOT]

    def _temp_stats(self) -> CleanupStats:
        if self._controller.is_active(Scenario.LOW_DISK):
            return CleanupStats(files=4210, bytes=int(9.2 * GB), skipped_recent=312, skipped_locked=0)
        return CleanupStats(files=180, bytes=int(0.3 * GB), skipped_recent=95)

    def scan_temp(self, older_than_days: int, time_budget_s: float = 0.0) -> CleanupStats:
        return self._temp_stats()

    def clean_temp(self, older_than_days: int) -> CleanupStats:
        stats = self._temp_stats()
        stats.skipped_locked = 7  # a few files are "in use", as on a real laptop
        self._free(stats.bytes)
        self._controller.stop(Scenario.LOW_DISK)
        return stats

    def _free(self, freed_bytes: int) -> None:
        """A demo disk fix frees exactly what it deleted (verification measures this)."""
        controller = self._controller
        if controller.is_active(Scenario.LOW_DISK):
            controller.disk_free_gb = LOW_DISK_FREE_GB + freed_bytes / GB
        elif controller.disk_free_gb is not None:
            controller.disk_free_gb += freed_bytes / GB

    # ------------------------------------------------------------------ recycle bin / DNS
    def recycle_bin_info(self) -> tuple[int, int] | None:
        return (0, 0) if self._controller.recycle_bin_emptied else (37, int(2.4 * GB))

    def empty_recycle_bin(self) -> None:
        if not self._controller.recycle_bin_emptied:
            self._free(int(2.4 * GB))
        self._controller.recycle_bin_emptied = True

    def flush_dns(self) -> None:
        pass  # honest demo: flushing DNS doesn't fix the simulated slow network
