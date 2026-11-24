"""Build the standard evidence object from recent monitoring data.

The evidence snapshot is what a diagnosis is based on. It records how long the data was
sampled and which metrics could not be collected, so nothing claims more certainty than
the measurements support. It never leaves this device.
"""

from __future__ import annotations

from datetime import timedelta

from app.core.data_source import Metric
from app.core.models import EvidenceSnapshot
from app.monitoring.store import MonitorStore

DEFAULT_WINDOW_S = 30.0
TOP_N = 5
HIGH_CPU_SAMPLE = 80.0


def build_evidence(store: MonitorStore, window_s: float = DEFAULT_WINDOW_S) -> EvidenceSnapshot | None:
    """Summarise the last ``window_s`` seconds. None if nothing has been measured yet."""
    snapshot = store.snapshot()
    if snapshot is None:
        return None
    cpu_points = store.samples(Metric.CPU, window_s)
    values = [v for _, v in cpu_points] or [snapshot.cpu.percent]
    duration = max((ago for ago, _ in cpu_points), default=0.0)
    taken = snapshot.taken_at
    return EvidenceSnapshot(
        taken_at=taken,
        sampling_started_at=taken - timedelta(seconds=duration),
        sampling_duration_s=round(duration, 1),
        sample_count=len(cpu_points) or 1,
        cpu_percent_avg=round(sum(values) / len(values), 1),
        cpu_percent_max=round(max(values), 1),
        cpu_high_fraction=round(sum(1 for v in values if v >= HIGH_CPU_SAMPLE) / len(values), 2),
        cpu=snapshot.cpu,
        memory=snapshot.memory,
        disks=snapshot.disks,
        disk_io=snapshot.disk_io,
        network=snapshot.network,
        top_cpu_processes=snapshot.top_processes[:TOP_N],
        top_memory_processes=snapshot.top_memory_processes[:TOP_N],
        memory_growth=snapshot.memory_growth,
        restricted_process_count=snapshot.restricted_process_count,
        errors=snapshot.errors,
        is_simulated=snapshot.is_demo,
        simulated_scenarios=snapshot.simulated_scenarios,
    )
