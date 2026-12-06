"""Background monitoring service.

Each collection task runs on its own daemon thread at its own interval, so a slow network
check never delays CPU sampling and nothing ever blocks the UI thread. Failures are
recorded in the store (and shown to the user) instead of crashing a thread.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from app.monitoring.backend import SystemBackend
from app.monitoring.cpu import CpuCollector
from app.monitoring.disk import DiskCollector
from app.monitoring.memory import MemoryCollector
from app.monitoring.network import ConnectivityConfig, NetworkCollector
from app.monitoring.processes import ProcessCollector
from app.monitoring.store import MonitorStore

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Intervals:
    cpu_memory: float = 1.0
    processes: float = 2.0
    disk: float = 5.0
    network: float = 10.0


TASKS = ("cpu_memory", "processes", "disk", "network")


class MonitoringService:
    def __init__(
        self,
        backend: SystemBackend,
        *,
        connectivity: ConnectivityConfig | None = None,
        intervals: Intervals = Intervals(),
        clock: Callable[[], float] = time.monotonic,
        scenarios: Callable[[], list[str]] = list,
    ) -> None:
        self.backend = backend
        self.intervals = intervals
        self.store = MonitorStore(is_simulated=backend.is_simulated, clock=clock, scenarios=scenarios)
        self._cpu = CpuCollector(backend)
        self._memory = MemoryCollector(backend)
        self._disk = DiskCollector(backend, clock)
        self._processes = ProcessCollector(backend, lambda: self._cpu.logical_cores, clock)
        self._network = NetworkCollector(backend, connectivity, clock)
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self._last_logged: dict[str, str] = {}

    # ------------------------------------------------------------------ configuration
    def configure_network(self, config: ConnectivityConfig) -> None:
        self._network.config = config  # picked up by the next network check

    # ------------------------------------------------------------------ tasks
    def run_task(self, name: str) -> bool:
        """Run one collection task synchronously. Returns False if it failed."""
        try:
            if name == "cpu_memory":
                self.store.update_cpu_memory(self._cpu.collect(), self._memory.collect())
            elif name == "processes":
                sample = self._processes.collect()
                self.store.update_processes(sample.by_cpu, sample.by_memory, sample.total, sample.restricted,
                                            [g.model_copy(update={"detail": self._processes.details.get(g.pid)})
                                             for g in self._processes.growth.findings()])
            elif name == "disk":
                sample = self._disk.collect()
                self.store.update_disks(sample.disks, sample.io, sample.problems)
            elif name == "network":
                self.store.update_network(self._network.collect())
            else:
                raise ValueError(f"unknown monitoring task {name!r}")
        except ValueError:
            raise
        except Exception as exc:  # a metric being unavailable must never stop monitoring
            message = f"{type(exc).__name__}: {exc}" if str(exc) else type(exc).__name__
            self.store.record_error(name, message)
            if self._last_logged.get(name) != message:  # don't flood the log every second
                logger.warning("Monitoring task failed", extra={"context": {"task": name, "error": message}})
                self._last_logged[name] = message
            return False
        self.store.clear_error(name)
        self._last_logged.pop(name, None)
        return True

    def tick_all(self) -> None:
        for name in TASKS:
            self.run_task(name)

    # ------------------------------------------------------------------ threads
    @property
    def running(self) -> bool:
        return any(t.is_alive() for t in self._threads)

    def start(self) -> None:
        if self.running:
            return
        self._stop.clear()
        self._threads = [
            threading.Thread(target=self._loop, args=(name, getattr(self.intervals, name)),
                             name=f"unstuck-monitor-{name}", daemon=True)
            for name in TASKS
        ]
        for thread in self._threads:
            thread.start()
        logger.info("Monitoring started", extra={"context": {"simulated": self.backend.is_simulated}})

    def stop(self, timeout: float = 3.0) -> None:
        """Stop and wait for the threads, then close the backend. Blocks for up to ``timeout`` per thread (a network
        check in progress can't be interrupted), so the UI thread uses ``stop_in_background`` instead."""
        self._stop.set()
        threads, self._threads = self._threads, []
        for thread in threads:
            thread.join(timeout)
        try:
            self.backend.close()
        except Exception:
            logger.warning("Closing the monitoring backend failed", exc_info=True)

    def stop_in_background(self, timeout: float = 3.0) -> threading.Thread:
        """Signal every thread to stop at once, and wait for them and close the backend on a helper thread, so the
        caller (the UI switching demo mode) never waits for a slow network check. Returns that helper thread."""
        self._stop.set()  # no new task starts from here, even before the helper thread runs
        closer = threading.Thread(target=self.stop, args=(timeout,), name="unstuck-monitor-stop", daemon=True)
        closer.start()
        return closer

    def _loop(self, name: str, interval: float) -> None:
        while not self._stop.is_set():
            started = time.monotonic()
            self.run_task(name)
            self._stop.wait(max(0.05, interval - (time.monotonic() - started)))
