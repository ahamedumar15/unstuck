"""Builders for diagnosis tests: evidence snapshots with controlled (mocked) measurements."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from app.core.models import (
    CpuReading,
    DiskUsage,
    EvidenceSnapshot,
    MemoryGrowth,
    MemoryReading,
    NetworkInterface,
    NetworkReport,
    NetworkState,
    ProcessInfo,
    utc_now,
)


def proc(pid: int, name: str, cpu: float = 1.0, mb: float = 200.0) -> ProcessInfo:
    return ProcessInfo(pid=pid, name=name, cpu_percent=cpu, memory_mb=mb, memory_percent=mb / 16384 * 100,
                       status="running")


def network(state: NetworkState = NetworkState.ONLINE, latency: float | None = 30.0, loss: float = 0.0,
            ifaces: list[NetworkInterface] | None = None) -> NetworkReport:
    return NetworkReport(state=state, checked_at=utc_now(), endpoint="test.example:80", latency_ms=latency,
                         connection_loss_percent=loss, attempts=4, dns_ok=state is not NetworkState.DNS_FAILURE,
                         interfaces=ifaces or [NetworkInterface(name="Wi-Fi", is_up=True)], detail="")


def evidence(
    *,
    cpu_avg: float = 20.0,
    cpu_max: float | None = None,
    cpu_high: float = 0.0,
    mem_pct: float = 50.0,
    total_gb: float = 16.0,
    disk_used_gb: float = 200.0,
    disk_total_gb: float = 500.0,
    net: NetworkReport | None = None,
    top_cpu: list[ProcessInfo] | None = None,
    top_mem: list[ProcessInfo] | None = None,
    growth: list[MemoryGrowth] | None = None,
    sampling_s: float = 30.0,
    simulated: bool = False,
    **extra: Any,
) -> EvidenceSnapshot:
    now = utc_now()
    used = total_gb * mem_pct / 100
    return EvidenceSnapshot(
        taken_at=now,
        sampling_started_at=now - timedelta(seconds=sampling_s),
        sampling_duration_s=sampling_s,
        sample_count=max(1, int(sampling_s)),
        cpu_percent_avg=cpu_avg,
        cpu_percent_max=cpu_max if cpu_max is not None else cpu_avg,
        cpu_high_fraction=cpu_high,
        cpu=CpuReading(percent=cpu_avg, logical_cores=8, physical_cores=4),
        memory=MemoryReading(total_gb=total_gb, available_gb=total_gb - used, used_gb=used, percent=mem_pct),
        disks=[DiskUsage(mount="C:\\", used_gb=disk_used_gb, total_gb=disk_total_gb,
                         free_gb=disk_total_gb - disk_used_gb)],
        disk_io=None,
        network=net if net is not None else network(),
        top_cpu_processes=top_cpu or [proc(10, "Teams.exe", cpu=2.0, mb=800)],
        top_memory_processes=top_mem or [proc(10, "Teams.exe", cpu=2.0, mb=800)],
        memory_growth=growth or [],
        restricted_process_count=extra.pop("restricted", 0),
        errors=extra.pop("errors", []),
        is_simulated=simulated,
        simulated_scenarios=[],
    )
