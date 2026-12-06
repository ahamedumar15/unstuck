"""Red-alert trigger: the dot's own limits, but acted on only after they have stayed red for a few seconds."""

from __future__ import annotations

import pytest

from app.core.red_alert import HOLD_S, RedKind, RedMonitor
from app.core.models import (
    CpuReading,
    DiskUsage,
    MemoryGrowth,
    MemoryReading,
    ProcessInfo,
    SystemSnapshot,
)

POLL_S = 3.0


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def disk(mount: str = "C:\\", total: float = 476.0, free: float = 200.0) -> DiskUsage:
    return DiskUsage(mount=mount, used_gb=total - free, total_gb=total, free_gb=free)


def snap(*, cpu: float = 20.0, free_gb: float = 8.0, total_gb: float = 16.0, disk_free_gb: float = 200.0,
         disk_total_gb: float = 476.0, disks: list[DiskUsage] | None = None, demo: bool = False,
         growth: list[MemoryGrowth] | None = None, top_mem: str | None = "Chrome.exe") -> SystemSnapshot:
    used = total_gb - free_gb
    procs = [ProcessInfo(pid=1, name=top_mem, cpu_percent=5.0, memory_mb=3000.0)] if top_mem else []
    return SystemSnapshot(
        is_demo=demo, cpu=CpuReading(percent=cpu),
        memory=MemoryReading(total_gb=total_gb, available_gb=free_gb, used_gb=used, percent=used / total_gb * 100),
        disks=disks if disks is not None else [disk(total=disk_total_gb, free=disk_free_gb)],
        top_memory_processes=procs,
        top_processes=[ProcessInfo(pid=2, name="Hog.exe", cpu_percent=90.0, memory_mb=100.0)],
        memory_growth=growth or [],
    )


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def monitor(clock: Clock) -> RedMonitor:
    return RedMonitor(clock)


def feed(monitor: RedMonitor, clock: Clock, snapshot: SystemSnapshot, seconds: float):  # noqa: ANN201
    """Poll every 3 s for ``seconds``; returns every state seen."""
    states = []
    for _ in range(max(1, round(seconds / POLL_S))):
        states.append(monitor.update(snapshot))
        clock.now += POLL_S
    return states


def kinds(state) -> set[RedKind]:  # noqa: ANN001
    return {p.kind for p in state.active}


def test_the_hold_time_is_three_seconds() -> None:
    assert HOLD_S == 3.0


def test_a_calm_laptop_has_nothing_red(monitor, clock) -> None:
    assert all(not s.active and not s.new for s in feed(monitor, clock, snap(), 60))


# --- the dot's own limits: CPU >= 90, memory >= 92, a drive >= 95 ------------------------------


@pytest.mark.parametrize(("snapshot", "kind"), [
    (snap(cpu=90.0), RedKind.CPU),
    (snap(free_gb=1.2), RedKind.MEMORY),  # 92.5% of 16 GB used
    (snap(disk_total_gb=100.0, disk_free_gb=5.0), RedKind.DISK),  # 95% full
])
def test_each_limit_turns_red_once_it_has_stayed_there(monitor, clock, snapshot, kind) -> None:
    assert kinds(feed(monitor, clock, snapshot, 12)[-1]) == {kind}


@pytest.mark.parametrize("snapshot", [
    snap(cpu=89.0),
    snap(free_gb=2.0),  # 87.5% used
    snap(disk_total_gb=100.0, disk_free_gb=6.0),  # 94% full
])
def test_just_under_a_limit_is_not_red(monitor, clock, snapshot) -> None:
    assert all(not s.active for s in feed(monitor, clock, snapshot, 60))


def test_growing_memory_and_a_bad_network_never_count(monitor, clock) -> None:
    growth = MemoryGrowth(pid=9, name="Leaky.exe", start_mb=100.0, current_mb=2000.0, rate_mb_per_min=900.0,
                          observed_seconds=120.0, samples=40)
    assert all(not s.active for s in feed(monitor, clock, snap(growth=[growth]), 60))  # yellow at most


# --- staying red, not flickering ------------------------------------------------------------------


def test_a_spike_shorter_than_the_hold_never_alerts(monitor, clock) -> None:
    states = feed(monitor, clock, snap(cpu=100.0), POLL_S)  # one reading, then fine again
    states += feed(monitor, clock, snap(), 30)
    assert all(not s.active and not s.new for s in states)


def test_it_alerts_once_after_three_seconds_in_the_red(monitor, clock) -> None:
    states = feed(monitor, clock, snap(cpu=100.0), 30)
    assert sum(len(s.new) for s in states) == 1  # one alert for the whole episode
    first = next(i for i, s in enumerate(states) if s.new) * POLL_S
    assert HOLD_S <= first < HOLD_S + POLL_S  # not before 3 s
    problem = states[-1].active[0]
    assert problem.title == "CPU usage is very high"
    assert "100%" in problem.message and "Hog.exe" in problem.message


def test_a_flicker_does_not_clear_or_re_alert(monitor, clock) -> None:
    states = feed(monitor, clock, snap(cpu=100.0), 12)  # active
    states += feed(monitor, clock, snap(), POLL_S)  # one reading fine
    states += feed(monitor, clock, snap(cpu=100.0), 12)
    assert sum(len(s.new) for s in states) == 1 and sum(len(s.resolved) for s in states) == 0
    assert kinds(states[-1]) == {RedKind.CPU}


def test_it_clears_after_three_seconds_of_recovery_and_a_later_episode_alerts_again(monitor, clock) -> None:
    first = feed(monitor, clock, snap(cpu=100.0), 12)
    after = feed(monitor, clock, snap(), 12)
    assert RedKind.CPU in {k for s in after for k in s.resolved} and not kinds(after[-1])
    again = feed(monitor, clock, snap(cpu=100.0), 12)
    assert sum(len(s.new) for s in first + after + again) == 2


# --- the details of each problem -----------------------------------------------------------------


def test_memory_names_what_is_left_and_the_biggest_user(monitor, clock) -> None:
    problem = feed(monitor, clock, snap(free_gb=0.3), 12)[-1].active[0]
    assert problem.title == "Memory is almost full"
    assert "98% used" in problem.message and "307 MB left" in problem.message and "Chrome.exe" in problem.message


def test_only_the_system_drive_can_go_red(monitor, clock) -> None:
    """A full USB stick, SD card or data drive must not start a red alert: the rules judge only the system drive,
    so the prepared card would never come and the glow would stay on for as long as the drive is plugged in."""
    drives = [disk("C:\\", 476.0, 100.0), disk("D:\\", 1000.0, 20.0), disk("E:\\", 32.0, 1.0)]  # 79%, 98%, 97%
    assert feed(monitor, clock, snap(disks=drives), 12)[-1].active == ()


def test_a_full_system_drive_is_reported_even_beside_fuller_drives(monitor, clock) -> None:
    drives = [disk("E:\\", 500.0, 2.0), disk("C:\\", 476.0, 10.0)]  # 99.6%, 98%
    problem = feed(monitor, clock, snap(disks=drives), 12)[-1].active[0]
    assert problem.kind is RedKind.DISK and problem.title == "Drive C: is almost full" and problem.mount == "C:\\"


def test_a_full_other_drive_is_only_a_warning_on_the_dot() -> None:
    from app.core.assessment import assess_snapshot
    from app.core.models import HealthState

    drives = [disk("C:\\", 476.0, 200.0), disk("E:\\", 32.0, 1.0)]  # 58%, 97%
    result = assess_snapshot(snap(disks=drives))
    assert result.state is HealthState.WARNING and any("E:\\ is 97% full" in r for r in result.reasons)


def test_the_rules_and_the_red_alert_watch_the_same_drive() -> None:
    from app.core.assessment import system_drive
    from app.diagnosis import rules

    assert rules.system_drive is system_drive


def test_several_problems_at_once_are_each_reported(monitor, clock) -> None:
    state = feed(monitor, clock, snap(cpu=100.0, free_gb=0.3), 12)[-1]
    assert kinds(state) == {RedKind.CPU, RedKind.MEMORY}


# --- demo data and missing data ---------------------------------------------------------------------


def test_demo_data_uses_the_same_limits(monitor, clock) -> None:
    # The demo simulator's scenarios (about 94% CPU, 6 GB free of 476 GB) cross these limits as they are.
    state = feed(monitor, clock, snap(demo=True, cpu=94.0, disk_total_gb=476.0, disk_free_gb=6.0), 12)[-1]
    assert kinds(state) == {RedKind.CPU, RedKind.DISK}


def test_no_snapshot_clears_everything(monitor, clock) -> None:
    feed(monitor, clock, snap(cpu=100.0), 12)
    state = monitor.update(None)
    assert not state.active and RedKind.CPU in state.resolved
