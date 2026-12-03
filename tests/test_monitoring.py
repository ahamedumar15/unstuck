"""Monitoring collectors, service, store and evidence, all on mocked system data."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

from app.core.data_source import Metric
from app.core.models import NetworkState
from app.core.own_process import own_process_ids
from app.monitoring.backend import RawDisk, RawDiskIo, RawInterface, RawMemory
from app.monitoring.cpu import CpuCollector
from app.monitoring.disk import DiskCollector
from app.monitoring.evidence import build_evidence
from app.monitoring.memory import MemoryCollector
from app.monitoring.network import ConnectivityConfig, NetworkCollector
from app.monitoring.processes import MemoryGrowthTracker, ProcessCollector
from app.monitoring.service import Intervals, MonitoringService
from app.monitoring.store import MonitorStore
from tests.fakes import GB, MB, FakeBackend, FakeClock, proc

# --- CPU / memory ------------------------------------------------------------------------------


def test_cpu_reading_and_clamping() -> None:
    backend = FakeBackend(cpu=104.0, frequency=None, counts=(16, None))
    reading = CpuCollector(backend).collect()
    assert reading.percent == 100.0
    assert reading.logical_cores == 16 and reading.physical_cores is None
    assert reading.frequency_mhz is None


def test_memory_reading_in_gb() -> None:
    backend = FakeBackend(mem=RawMemory(total=16 * GB, available=4 * GB, used=12 * GB, percent=75.0))
    reading = MemoryCollector(backend).collect()
    assert (reading.total_gb, reading.available_gb, reading.used_gb, reading.percent) == (16, 4, 12, 75.0)


# --- disk ---------------------------------------------------------------------------------------


def test_disk_space_and_io_rates() -> None:
    clock = FakeClock()
    backend = FakeBackend(io=RawDiskIo(read_bytes=0, write_bytes=0))
    collector = DiskCollector(backend, clock)
    first = collector.collect()
    assert first.io is None  # a rate needs two samples
    disk = first.disks[0]
    assert (disk.mount, disk.total_gb, disk.used_gb, disk.available_gb) == ("C:\\", 500, 200, 300)
    assert disk.percent == pytest.approx(40.0)

    clock.advance(5)
    backend.io = RawDiskIo(read_bytes=50 * MB, write_bytes=10 * MB)
    io = collector.collect().io
    assert io.read_bytes_per_s == pytest.approx(10 * MB)
    assert io.write_bytes_per_s == pytest.approx(2 * MB)


def test_disk_counter_reset_and_unsupported_io() -> None:
    clock = FakeClock()
    backend = FakeBackend(io=RawDiskIo(read_bytes=10 * MB, write_bytes=10 * MB))
    collector = DiskCollector(backend, clock)
    collector.collect()
    clock.advance(1)
    backend.io = RawDiskIo(read_bytes=0, write_bytes=0)  # counters reset after resume
    io = collector.collect().io
    assert io.read_bytes_per_s == 0 and io.write_bytes_per_s == 0
    backend.io = None  # disk performance counters disabled
    clock.advance(1)
    assert collector.collect().io is None


def test_disk_problems_are_reported_not_fatal() -> None:
    backend = FakeBackend(disk_problems=["E:\\: access denied"])
    sample = DiskCollector(backend).collect()
    assert sample.problems == ["E:\\: access denied"] and len(sample.disks) == 1


# --- processes -----------------------------------------------------------------------------------


def test_processes_normalised_sorted_and_status_only_for_displayed() -> None:
    backend = FakeBackend(counts=(8, 4), statuses={10: "running", 11: "sleeping"})
    backend.procs += [proc(100 + i, f"tiny{i}.exe", cpu=0.0, rss_mb=1) for i in range(40)]
    sample = ProcessCollector(backend, lambda: 8, top_n=3).collect()
    assert [p.name for p in sample.by_cpu] == ["Teams.exe", "chrome.exe", "explorer.exe"]
    assert sample.by_cpu[0].cpu_percent == pytest.approx(20.0)  # 160% of one core / 8 cores
    assert sample.by_memory[0].name == "chrome.exe" and sample.by_memory[0].memory_mb == pytest.approx(1500)
    assert sample.by_cpu[1].status == "sleeping"
    assert sample.total == 43
    assert len(backend.status_calls) <= 6  # never for all 43 processes


def test_restricted_processes_are_counted_and_safe() -> None:
    backend = FakeBackend(procs=[proc(1, "System", cpu=None, rss_mb=None)], restricted=1)
    sample = ProcessCollector(backend, lambda: 4).collect()
    assert sample.restricted == 1
    assert sample.by_cpu[0].cpu_percent == 0.0 and sample.by_cpu[0].memory_mb == 0.0


def _feed(tracker: MemoryGrowthTracker, clock: FakeClock, series: list[float], name: str = "app.exe",
          pid: int = 1, step: float = 2.0) -> None:
    for mb in series:
        tracker.update(clock(), [proc(pid, name, rss_mb=mb)])
        clock.advance(step)


def test_memory_growth_detected_for_steady_increase() -> None:
    tracker, clock = MemoryGrowthTracker(), FakeClock()
    _feed(tracker, clock, [300 + 4 * i for i in range(40)])  # +4 MB / 2 s for 78 s
    [finding] = tracker.findings()
    assert finding.name == "app.exe" and finding.start_mb == 300
    assert finding.growth_mb == pytest.approx(156)
    assert finding.rate_mb_per_min == pytest.approx(120, rel=0.05)
    assert finding.observed_seconds == pytest.approx(78)


@pytest.mark.parametrize(
    "series",
    [
        [300 + 4 * i for i in range(20)],  # too short (38 s)
        [500.0] * 40,  # flat
        [300 + (60 if i % 2 else 0) for i in range(40)],  # oscillating, not growing
        [2000 + i for i in range(40)],  # rising, but only +2% and 30 MB/min… below thresholds
    ],
)
def test_memory_growth_not_reported_without_sustained_growth(series: list[float]) -> None:
    tracker, clock = MemoryGrowthTracker(), FakeClock()
    _feed(tracker, clock, series)
    assert tracker.findings() == []


def test_memory_growth_keyed_by_pid_and_name_and_pruned() -> None:
    tracker, clock = MemoryGrowthTracker(), FakeClock()
    _feed(tracker, clock, [300 + 4 * i for i in range(20)], name="old.exe")
    _feed(tracker, clock, [300 + 4 * i for i in range(20)], name="new.exe")  # PID reused
    assert tracker.findings() == []  # neither history alone is long enough
    assert tracker.tracked == 1  # old.exe ended and was pruned


def _grow_both(backend: FakeBackend) -> ProcessCollector:
    """Unstuck (pid 1, python.exe) and another app (pid 2) both rise steadily, as Unstuck does while it starts."""
    clock = FakeClock()
    collector = ProcessCollector(backend, lambda: 4, clock)
    for i in range(40):  # +4 MB / 2 s for 78 s: well over every growth threshold
        backend.procs = [proc(1, "python.exe", rss_mb=300 + 4 * i), proc(2, "leaky.exe", rss_mb=300 + 4 * i)]
        collector.collect()
        clock.advance(2.0)
    return collector


def test_unstuck_does_not_report_its_own_memory_growth() -> None:
    backend = FakeBackend(own={1})
    collector = _grow_both(backend)
    assert [g.name for g in collector.growth.findings()] == ["leaky.exe"]
    sample = collector.collect()
    assert 1 in {p.pid for p in sample.by_memory}  # still listed, so the numbers add up


def test_own_pids_failure_reports_everything_as_before() -> None:
    backend = FakeBackend(own={1}, raise_on={"own_pids"})
    collector = _grow_both(backend)
    assert sorted(g.name for g in collector.growth.findings()) == ["leaky.exe", "python.exe"]


def test_own_process_ids_include_this_process_and_its_helpers() -> None:
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        pids = own_process_ids()
        assert os.getpid() in pids and child.pid in pids
    finally:
        child.kill()
        child.wait()


# --- network ----------------------------------------------------------------------------------------


def _net(backend: FakeBackend, **config) -> NetworkCollector:  # noqa: ANN003
    return NetworkCollector(backend, ConnectivityConfig(host="test.example", port=80, **config), FakeClock())


def test_network_online() -> None:
    report = _net(FakeBackend()).collect()
    assert report.state is NetworkState.ONLINE
    assert report.latency_ms == 25.0 and report.connection_loss_percent == 0 and report.attempts == 4
    assert report.dns_ok is True and report.endpoint == "test.example:80"


def test_network_degraded_by_connection_loss() -> None:
    backend = FakeBackend(fail_pattern=[True, False, True, False])
    report = _net(backend).collect()
    assert report.state is NetworkState.DEGRADED and report.connection_loss_percent == 50


def test_network_degraded_by_latency() -> None:
    backend = FakeBackend(reachable={"198.51.100.1": 450.0})
    assert _net(backend).collect().state is NetworkState.DEGRADED


def test_endpoint_failure_is_not_reported_as_internet_failure() -> None:
    backend = FakeBackend(reachable={"1.1.1.1": 15.0})  # endpoint down, internet up
    report = _net(backend).collect()
    assert report.state is NetworkState.ENDPOINT_UNREACHABLE
    assert report.reference_reachable is True and report.internet_ok
    assert report.connection_loss_percent == 100


def test_dns_failure_distinguished() -> None:
    backend = FakeBackend(dns={})
    report = _net(backend).collect()
    assert report.state is NetworkState.DNS_FAILURE and report.dns_ok is False and report.internet_ok


def test_no_internet_when_nothing_answers() -> None:
    backend = FakeBackend(reachable={})
    report = _net(backend).collect()
    assert report.state is NetworkState.NO_INTERNET and not report.internet_ok


def test_no_network_when_only_virtual_adapters_are_up() -> None:
    backend = FakeBackend(ifaces=[
        RawInterface("Wi-Fi", False, None, 0, 0, 0, 0),
        RawInterface("vEthernet (WSL)", True, 10000.0, 0, 0, 0, 0, is_virtual=True),
        RawInterface("Loopback Pseudo-Interface 1", True, None, 0, 0, 0, 0, is_loopback=True),
    ])
    report = _net(backend).collect()
    assert report.state is NetworkState.NO_NETWORK
    assert backend.connect_calls == []  # no probes without a link
    assert [i.name for i in report.interfaces] == ["Wi-Fi", "vEthernet (WSL)"]  # loopback hidden


def test_network_checks_can_be_disabled() -> None:
    backend = FakeBackend()
    report = _net(backend, enabled=False).collect()
    assert report.state is NetworkState.CHECKS_DISABLED and backend.connect_calls == []


def test_interface_throughput_rates() -> None:
    clock = FakeClock()
    backend = FakeBackend(ifaces=[RawInterface("Wi-Fi", True, 300.0, 1000, 5000, 0, 0)])
    collector = NetworkCollector(backend, ConnectivityConfig(enabled=False), clock)
    collector.collect()
    clock.advance(10)
    backend.ifaces = [RawInterface("Wi-Fi", True, 300.0, 11000, 105000, 2, 1)]
    [iface] = collector.collect().interfaces
    assert iface.sent_bytes_per_s == 1000 and iface.recv_bytes_per_s == 10000
    assert (iface.errors, iface.drops) == (2, 1)


# --- store, service and evidence ---------------------------------------------------------------------


def test_store_snapshot_requires_cpu_and_memory() -> None:
    service = MonitoringService(FakeBackend())
    assert service.store.snapshot() is None
    service.run_task("disk")
    assert service.store.snapshot() is None
    service.run_task("cpu_memory")
    snap = service.store.snapshot()
    assert snap.cpu_percent == 37.0 and snap.network.state is NetworkState.CHECKING
    assert snap.is_demo is False


def test_history_window_and_series() -> None:
    clock = FakeClock()
    service = MonitoringService(FakeBackend(), clock=clock)
    for value in range(200):
        service.backend.cpu = float(value % 100)
        service.run_task("cpu_memory")
        clock.advance(1)
    series = service.store.history(Metric.CPU)
    assert len(series.values) == 120  # 2-minute chart window
    assert series.seconds_ago[0] > series.seconds_ago[-1]  # oldest first
    assert service.store.history(Metric.LATENCY) is None  # no network check yet


def test_failing_metric_is_recorded_and_others_continue() -> None:
    backend = FakeBackend(raise_on={"processes"})
    service = MonitoringService(backend)
    service.tick_all()
    snap = service.store.snapshot()
    assert snap is not None and snap.cpu_percent == 37.0
    assert [e.source for e in snap.errors] == ["processes"]
    assert "processes unavailable" in snap.errors[0].message
    backend.raise_on.clear()
    service.run_task("processes")
    assert service.store.snapshot().errors == []  # recovered


def test_unknown_task_is_a_programming_error() -> None:
    with pytest.raises(ValueError):
        MonitoringService(FakeBackend()).run_task("bogus")


def test_threads_collect_in_background_and_stop() -> None:
    service = MonitoringService(FakeBackend(), intervals=Intervals(0.02, 0.02, 0.02, 0.05),
                                connectivity=ConnectivityConfig(host="test.example"))
    service.start()
    try:
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            snap = service.store.snapshot()
            if snap and snap.top_processes and snap.disks and snap.network.state is NetworkState.ONLINE:
                break
            time.sleep(0.02)
        else:
            pytest.fail("background collection produced no complete snapshot")
    finally:
        service.stop()
    assert not service.running


def test_evidence_snapshot() -> None:
    clock = FakeClock()
    backend = FakeBackend(disk_problems=["E:\\: not ready"], restricted=3)
    service = MonitoringService(backend, clock=clock, connectivity=ConnectivityConfig(host="test.example"))
    assert build_evidence(service.store) is None
    for cpu in (20.0, 40.0, 60.0):
        backend.cpu = cpu
        service.run_task("cpu_memory")
        clock.advance(10)
    for task in ("processes", "disk", "network"):
        service.run_task(task)
    evidence = build_evidence(service.store, window_s=30)
    assert evidence.sample_count == 3
    assert evidence.sampling_duration_s == pytest.approx(30)
    assert (evidence.cpu_percent_avg, evidence.cpu_percent_max) == (40.0, 60.0)
    assert evidence.top_cpu_processes[0].name == "Teams.exe"
    assert evidence.network.state is NetworkState.ONLINE
    assert evidence.restricted_process_count == 3
    assert [e.message for e in evidence.errors] == ["E:\\: not ready"]
    assert evidence.is_simulated is False
    dumped = evidence.model_dump()
    assert not {"cmdline", "exe", "username", "cwd"} & set(dumped["top_cpu_processes"][0])


def test_store_is_thread_safe_under_concurrent_writes() -> None:
    import threading

    store = MonitorStore(is_simulated=False)
    service = MonitoringService(FakeBackend())
    service.run_task("cpu_memory")
    cpu, mem = service.store.snapshot().cpu, service.store.snapshot().memory
    threads = [threading.Thread(target=lambda: [store.update_cpu_memory(cpu, mem) for _ in range(500)])
               for _ in range(4)]
    for t in threads:
        t.start()
    for _ in range(200):
        store.snapshot()
        store.history(Metric.CPU)
    for t in threads:
        t.join()
    assert len(store.samples(Metric.CPU, 1e9)) == 600  # bounded history


# --- psutil backend (mocked psutil module) -----------------------------------------------------------


class _AccessDenied(Exception):
    pass


class _NoSuchProcess(Exception):
    pass


class _FakeProc:
    """Fake psutil.Process. Any attribute outside the permitted set fails the test."""

    PERMITTED = {"pid", "oneshot", "name", "memory_info", "cpu_percent", "status"}

    def __init__(self, pid: int, name: str, rss: int | None, cpu: float | Exception, status: str = "running"):
        self.pid = pid
        self._name, self._rss, self._cpu, self._status = name, rss, cpu, status

    def __getattr__(self, item: str):  # noqa: ANN204
        raise AssertionError(f"privacy: Unstuck must not read process attribute {item!r}")

    def oneshot(self):  # noqa: ANN201
        from contextlib import nullcontext

        return nullcontext()

    def name(self) -> str:
        if isinstance(self._cpu, _NoSuchProcess):
            raise self._cpu
        return self._name

    def memory_info(self):  # noqa: ANN201
        if self._rss is None:
            raise _AccessDenied()
        return SimpleNamespace(rss=self._rss)

    def cpu_percent(self, interval=None):  # noqa: ANN001, ANN201
        if isinstance(self._cpu, Exception):
            raise self._cpu
        return self._cpu

    def status(self) -> str:
        return self._status


def _fake_psutil(**overrides):  # noqa: ANN003, ANN202
    requested = {}

    def process_iter(attrs=None, ad_value=None):  # noqa: ANN001, ANN202
        requested["attrs"] = attrs
        return [
            _FakeProc(0, "System Idle Process", 1, 800.0),
            _FakeProc(4, "System", None, _AccessDenied()),
            _FakeProc(50, "gone.exe", 10, _NoSuchProcess()),
            _FakeProc(60, "Code.exe", 400 * MB, 25.0),
        ]

    def disk_usage(mount: str):  # noqa: ANN202
        if mount == "E:\\":
            raise PermissionError("denied")
        return SimpleNamespace(total=100 * GB, used=40 * GB, free=60 * GB)

    module = SimpleNamespace(
        AccessDenied=_AccessDenied, NoSuchProcess=_NoSuchProcess, ZombieProcess=_NoSuchProcess,
        cpu_percent=lambda interval=None: 12.5,
        cpu_count=lambda logical=True: 8 if logical else 4,
        cpu_freq=lambda: None,
        virtual_memory=lambda: SimpleNamespace(total=16 * GB, available=8 * GB, used=8 * GB, percent=50.0),
        disk_partitions=lambda all=False: [
            SimpleNamespace(mountpoint="C:\\", fstype="NTFS", opts="rw,fixed"),
            SimpleNamespace(mountpoint="D:\\", fstype="", opts="cdrom"),
            SimpleNamespace(mountpoint="E:\\", fstype="NTFS", opts="rw,removable"),
        ],
        disk_usage=disk_usage,
        disk_io_counters=lambda perdisk=False: None,
        process_iter=process_iter,
        net_if_stats=lambda: {
            "Wi-Fi": SimpleNamespace(isup=True, speed=300),
            "vEthernet (Default Switch)": SimpleNamespace(isup=True, speed=10000),
            "Loopback Pseudo-Interface 1": SimpleNamespace(isup=True, speed=1073),
        },
        net_io_counters=lambda pernic=True: {
            "Wi-Fi": SimpleNamespace(bytes_sent=10, bytes_recv=20, errin=1, errout=0, dropin=0, dropout=2),
        },
    )
    for key, value in overrides.items():
        setattr(module, key, value)
    return module, requested


def test_psutil_backend_reads_only_permitted_process_fields() -> None:
    from app.monitoring.psutil_backend import PsutilBackend

    module, requested = _fake_psutil()
    backend = PsutilBackend(module)  # injected module → in-process reader
    sample = backend.processes()  # _FakeProc raises on any non-permitted attribute
    assert requested["attrs"] is None  # no bulk attribute requests
    names = {p.name: p for p in sample.processes}
    assert "System Idle Process" not in names and "gone.exe" not in names
    assert names["System"].cpu_percent is None and names["System"].rss_bytes is None
    assert sample.restricted == 1
    assert names["Code.exe"].memory_percent == pytest.approx(400 / (16 * 1024) * 100)
    assert backend.process_statuses([60, 999]) == {60: "running", 999: None}


def test_psutil_backend_handles_unavailable_metrics() -> None:
    from app.monitoring.psutil_backend import PsutilBackend

    module, _ = _fake_psutil(cpu_freq=lambda: (_ for _ in ()).throw(OSError("no freq")))
    backend = PsutilBackend(module)
    assert backend.cpu_frequency_mhz() is None
    assert backend.disk_io() is None
    disks, problems = backend.disks()
    assert [d.mount for d in disks] == ["C:\\"]  # CD drive skipped, E: denied
    assert problems == ["E:\\: access denied"]
    assert backend.cpu_counts() == (8, 4) and backend.cpu_percent() == 12.5


def test_psutil_backend_interfaces_flag_virtual_and_loopback() -> None:
    from app.monitoring.psutil_backend import PsutilBackend

    module, _ = _fake_psutil()
    ifaces = {i.name: i for i in PsutilBackend(module).interfaces()}
    assert not ifaces["Wi-Fi"].is_virtual and ifaces["Wi-Fi"].errors == 1 and ifaces["Wi-Fi"].drops == 2
    assert ifaces["vEthernet (Default Switch)"].is_virtual
    assert ifaces["Loopback Pseudo-Interface 1"].is_loopback
    assert ifaces["vEthernet (Default Switch)"].bytes_sent is None  # no counters reported


def test_psutil_backend_resolve_passes_ip_through() -> None:
    from app.monitoring.psutil_backend import PsutilBackend

    module, _ = _fake_psutil()
    assert PsutilBackend(module).resolve("203.0.113.5", 1.0) == "203.0.113.5"


def test_raw_disk_dataclass_is_plain() -> None:
    assert RawDisk("C:\\", 1, 1, 0).mount == "C:\\"


def test_process_helper_runs_out_of_process_and_restarts() -> None:
    """Integration: the real helper process samples this machine and survives being killed."""
    import os

    from app.monitoring.process_worker import ProcessWorkerClient

    client = ProcessWorkerClient()
    try:
        sample = client.sample()
        assert len(sample.processes) > 5
        assert any(p.pid == os.getpid() for p in sample.processes)  # sees this test process
        helper = client.helper_pid
        assert helper is not None and helper != os.getpid()
        statuses = client.statuses([os.getpid()])
        assert statuses[os.getpid()] in {"running", "sleeping", "stopped", None}

        client._proc.kill()  # simulate a crash
        client._proc.join(5)
        assert len(client.sample().processes) > 5  # dead helper detected and restarted transparently
        assert client.helper_pid not in (None, helper)
    finally:
        client.close()
    assert client.helper_pid is None


def test_service_stop_closes_backend() -> None:
    backend = FakeBackend()
    service = MonitoringService(backend, intervals=Intervals(0.05, 0.05, 0.05, 0.05))
    service.start()
    service.stop()
    assert backend.closed
