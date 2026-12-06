"""Demo simulator and monitoring manager."""

from __future__ import annotations

import pytest

from app.config import load_settings
from app.core.data_source import NotConnectedSource
from app.core.models import NetworkState
from app.demo.simulator import SCENARIOS, Scenario, ScenarioController, SimulatedBackend
from app.monitoring.manager import MonitoringManager
from app.monitoring.network import ConnectivityConfig
from app.monitoring.service import MonitoringService
from tests.fakes import FakeBackend, FakeClock


def _service(clock: FakeClock) -> tuple[MonitoringService, ScenarioController]:
    controller = ScenarioController(clock)
    backend = SimulatedBackend(controller, clock=clock)
    service = MonitoringService(backend, clock=clock, scenarios=controller.active_names,
                                connectivity=ConnectivityConfig(host="sim.example"))
    return service, controller


def test_baseline_simulation_is_calm_and_labelled() -> None:
    service, _ = _service(FakeClock())
    service.tick_all()
    snap = service.store.snapshot()
    assert snap.is_demo and snap.simulated_scenarios == []
    assert snap.cpu_percent < 40 and snap.memory_percent < 60
    assert snap.disks[0].percent < 80
    assert snap.network.state is NetworkState.ONLINE
    assert not any(p.name.startswith("Demo") for p in snap.top_processes)


def test_high_cpu_scenario_start_and_stop() -> None:
    clock = FakeClock()
    service, controller = _service(clock)
    controller.start(Scenario.HIGH_CPU)
    service.tick_all()
    clock.advance(2)
    service.tick_all()
    snap = service.store.snapshot()
    assert snap.cpu_percent >= 90
    assert snap.top_processes[0].name == "DemoCpuHog.exe"
    assert snap.simulated_scenarios == [SCENARIOS[Scenario.HIGH_CPU].title]
    controller.stop(Scenario.HIGH_CPU)
    service.tick_all()
    snap = service.store.snapshot()
    assert snap.cpu_percent < 40 and "DemoCpuHog.exe" not in {p.name for p in snap.top_processes}


def test_low_disk_scenario() -> None:
    service, controller = _service(FakeClock())
    controller.start(Scenario.LOW_DISK)
    service.run_task("disk")
    service.run_task("cpu_memory")
    disk = service.store.snapshot().disks[0]
    assert disk.percent > 98 and disk.available_gb == pytest.approx(6)


def test_memory_growth_scenario_is_detected_by_the_real_tracker() -> None:
    clock = FakeClock()
    service, controller = _service(clock)
    controller.start(Scenario.MEMORY_GROWTH)
    for _ in range(40):  # 80 simulated seconds at the real 2 s process interval
        service.run_task("processes")
        service.run_task("cpu_memory")
        clock.advance(2)
    snap = service.store.snapshot()
    [growth] = snap.memory_growth
    assert growth.name == "DemoLeak.exe"
    assert growth.rate_mb_per_min == pytest.approx(480, rel=0.05)
    # System memory rises with it: baseline 7.6 GB ± 0.3 GB wave, plus ~0.6 GB leaked after 78 s.
    assert snap.memory.used_gb > 7.6 - 0.3 + 0.5
    controller.stop(Scenario.MEMORY_GROWTH)
    service.run_task("processes")
    assert service.store.snapshot().memory_growth == []  # process ended, history pruned


def test_network_instability_scenario() -> None:
    service, controller = _service(FakeClock())
    controller.start(Scenario.NETWORK_INSTABILITY)
    states = set()
    losses = []
    service.run_task("cpu_memory")
    for _ in range(10):
        service.run_task("network")
        report = service.store.snapshot().network
        states.add(report.state)
        losses.append(report.connection_loss_percent or 0)
    assert NetworkState.ONLINE not in states  # always slow or failing
    assert states <= {NetworkState.DEGRADED, NetworkState.ENDPOINT_UNREACHABLE, NetworkState.NO_INTERNET}
    assert max(losses) > 0


def test_scenario_controller_is_idempotent() -> None:
    controller = ScenarioController(FakeClock())
    controller.start(Scenario.LOW_DISK)
    controller.start(Scenario.LOW_DISK)
    controller.start(Scenario.HIGH_CPU)
    assert controller.active() == [Scenario.HIGH_CPU, Scenario.LOW_DISK]
    controller.stop_all()
    assert controller.active() == []


# --- manager -----------------------------------------------------------------------------------------


def test_manager_switches_between_live_and_simulated(settings) -> None:
    fake = FakeBackend(cpu=55.0)
    manager = MonitoringManager(live_backend=lambda: fake, threaded=False)
    assert isinstance(manager.source, NotConnectedSource)
    manager.start(settings)
    assert manager.source.is_demo is False and manager.source.snapshot().cpu_percent == 55.0

    manager.scenarios.start(Scenario.HIGH_CPU)
    manager.apply(settings.with_preferences({"demo_mode": True}))
    assert manager.source.is_demo
    assert manager.scenarios.active() == []  # each demo session starts calm
    assert manager.source.snapshot().is_demo

    manager.apply(settings)
    assert manager.source.is_demo is False
    manager.stop()
    assert isinstance(manager.source, NotConnectedSource)


def test_manager_applies_network_settings_without_restart(settings) -> None:
    fake = FakeBackend()
    manager = MonitoringManager(live_backend=lambda: fake, threaded=False)
    manager.start(settings)
    service = manager.service
    manager.apply(settings.with_preferences({"network_checks_enabled": False}))
    assert manager.service is service  # same service, reconfigured
    fake.connect_calls.clear()
    manager.tick()
    assert manager.source.snapshot().network.state is NetworkState.CHECKS_DISABLED
    assert fake.connect_calls == []


def test_manager_evidence(settings) -> None:
    manager = MonitoringManager(live_backend=FakeBackend, threaded=False)
    assert manager.evidence() is None
    manager.start(settings)
    evidence = manager.evidence()
    assert evidence is not None and evidence.cpu.percent == 37.0 and not evidence.is_simulated


def test_network_settings_validation() -> None:
    from app.core.errors import ConfigError

    s = load_settings({"UNSTUCK_NETWORK_TEST_HOST": "example.org", "UNSTUCK_NETWORK_TEST_PORT": "443",
                       "UNSTUCK_NETWORK_CHECKS": "false"})
    assert (s.network_test_host, s.network_test_port, s.network_checks_enabled) == ("example.org", 443, False)
    for bad in ({"UNSTUCK_NETWORK_TEST_PORT": "http"}, {"UNSTUCK_NETWORK_TEST_PORT": "70000"},
                {"UNSTUCK_NETWORK_TEST_HOST": "http://x.org/"}):
        with pytest.raises(ConfigError):
            load_settings(bad)


class _StuckNetworkBackend(FakeBackend):
    """A firewalled network that silently drops the test connections: a check hangs until released."""

    def __init__(self) -> None:
        super().__init__()
        import threading

        self.entered, self.release = threading.Event(), threading.Event()

    def resolve(self, host: str, timeout: float) -> str:
        self.entered.set()
        self.release.wait(10.0)
        return super().resolve(host, timeout)


def test_switching_demo_mode_does_not_wait_for_a_stuck_network_check(settings) -> None:
    """The UI thread calls ``apply``: it must not block on the old service's threads (each join waited up to 3 s)."""
    import time

    from app.monitoring.service import Intervals

    stuck = _StuckNetworkBackend()
    manager = MonitoringManager(live_backend=lambda: stuck, intervals=Intervals(0.05, 0.05, 0.05, 0.05))
    try:
        manager.start(settings.with_preferences({"network_checks_enabled": True}))
        assert stuck.entered.wait(5.0)  # the network thread is now inside a check that won't return
        started = time.monotonic()
        manager.apply(settings.with_preferences({"demo_mode": True}))
        assert time.monotonic() - started < 0.5
        assert manager.source.is_demo
        stuck.release.set()  # the old service then winds down on its own and closes its backend
        deadline = time.monotonic() + 5.0
        while not stuck.closed and time.monotonic() < deadline:
            time.sleep(0.02)
        assert stuck.closed
    finally:
        stuck.release.set()
        manager.stop()
