"""Owns the active monitoring service and switches between live and simulated data.

- Demo mode off → live ``PsutilBackend``.
- Demo mode on  → ``SimulatedBackend`` (scenarios controlled from the UI).
Only one service runs at a time.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from app.config import Settings
from app.core.data_source import DeviceDataSource, Metric, NotConnectedSource
from app.core.models import EvidenceSnapshot, MetricSeries, SystemSnapshot
from app.demo.simulator import ScenarioController, SimulatedBackend
from app.monitoring.backend import SystemBackend
from app.monitoring.evidence import DEFAULT_WINDOW_S, build_evidence
from app.monitoring.network import ConnectivityConfig
from app.monitoring.service import Intervals, MonitoringService
from app.monitoring.store import MonitorStore

logger = logging.getLogger(__name__)


def connectivity_from(settings: Settings) -> ConnectivityConfig:
    return ConnectivityConfig(
        enabled=settings.network_checks_enabled,
        host=settings.network_test_host,
        port=settings.network_test_port,
    )


class StoreDataSource:
    """DeviceDataSource backed by a running MonitoringService."""

    connected = True

    def __init__(self, store: MonitorStore) -> None:
        self._store = store

    @property
    def is_demo(self) -> bool:
        return self._store.is_simulated

    def snapshot(self) -> SystemSnapshot | None:
        return self._store.snapshot()

    def history(self, metric: Metric) -> MetricSeries | None:
        return self._store.history(metric)


class MonitoringManager:
    def __init__(
        self,
        *,
        live_backend: Callable[[], SystemBackend] | None = None,
        simulated_backend: Callable[[ScenarioController], SystemBackend] | None = None,
        threaded: bool = True,
        intervals: Intervals = Intervals(),
    ) -> None:
        if live_backend is None:
            from app.monitoring.psutil_backend import PsutilBackend

            live_backend = PsutilBackend
        self._live_factory = live_backend
        self._sim_factory = simulated_backend or (lambda controller: SimulatedBackend(controller))
        self._threaded = threaded
        self._intervals = intervals
        self.scenarios = ScenarioController()
        self.service: MonitoringService | None = None
        self._demo: bool | None = None
        self._real_ops = None

    # ------------------------------------------------------------------ lifecycle
    def start(self, settings: Settings) -> None:
        self.apply(settings)

    def apply(self, settings: Settings) -> None:
        """Start, switch (live ↔ simulated) or reconfigure according to settings."""
        if self.service is not None and self._demo == settings.demo_mode:
            self.service.configure_network(connectivity_from(settings))
            return
        # Called from the UI thread (Settings, the demo switch): the old service winds down on its own thread, so a
        # network check that is still running can't freeze the window. It owns its own backend and store.
        if self.service is not None and self._threaded:
            self.service.stop_in_background()
            self.service = None
        self.stop()
        self._demo = settings.demo_mode
        if settings.demo_mode:
            self.scenarios.stop_all()  # every demo session starts from a calm baseline
            backend = self._sim_factory(self.scenarios)
        else:
            backend = self._live_factory()
        self.service = MonitoringService(
            backend, connectivity=connectivity_from(settings), intervals=self._intervals,
            scenarios=self.scenarios.active_names,
        )
        if self._threaded:
            self.service.start()
        else:
            self.service.tick_all()

    def stop(self) -> None:
        """Stop and wait (app shutdown: the windows are already hidden, and the helper process must be closed)."""
        if self.service is not None:
            self.service.stop()
            self.service = None
        self._demo = None

    def tick(self) -> None:
        """Run every task once synchronously (non-threaded mode, used by tests)."""
        if self.service is not None:
            self.service.tick_all()

    # ------------------------------------------------------------------ reading
    @property
    def source(self) -> DeviceDataSource:
        return StoreDataSource(self.service.store) if self.service is not None else NotConnectedSource()

    def ops_for(self, simulated: bool):  # noqa: ANN201
        """Action platform: the real Windows operations, or the simulator's in demo mode."""
        if simulated:
            from app.demo.sim_actions import SimulatedOps

            backend = self.service.backend if self.service is not None else None
            if not isinstance(backend, SimulatedBackend):
                raise RuntimeError("simulated action requested while demo mode is off")
            return SimulatedOps(backend)
        if self._real_ops is None:
            from app.actions.platform import WindowsOps

            self._real_ops = WindowsOps()
        return self._real_ops

    def evidence(self, window_s: float = DEFAULT_WINDOW_S) -> EvidenceSnapshot | None:
        return build_evidence(self.service.store, window_s) if self.service is not None else None
