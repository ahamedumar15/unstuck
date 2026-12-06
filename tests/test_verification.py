"""Verification engine: before/after measurement, honest verdicts, timestamps, productivity timer.

Covers all three verdicts (IMPROVED, UNRESOLVED, INCONCLUSIVE) for CPU, memory, disk and
network fixes, and proves that a successful execution alone never produces IMPROVED.
"""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime, timedelta

import pytest

from app.actions.approvals import ApprovalManager
from app.actions.executor import ActionExecutor
from app.actions.models import ActionPreview, ActionStatus, ExecutionResult
from app.actions.preview import ActionPreviewer
from app.core.models import NetworkReport, NetworkState, ProcessInfo, VerificationVerdict, utc_now
from app.database.db import Database
from app.database.repositories import (
    AuditLogRepository,
    DiagnosticSessionRepository,
    FixHistoryRepository,
    ProductivityRepository,
)
from app.metrics.productivity import Baseline, ProductivityTracker, format_duration
from app.verification.compare import Context, judge, shows_problem, still_present
from app.verification.models import (
    Focus,
    MetricWindow,
    NetworkSample,
    Outcome,
    RecheckResult,
    Sample,
    Target,
    TargetSample,
)
from app.verification.service import VerificationCancelled, VerificationConfig, VerificationService, focus_for
from tests.fakes import FakeActionOps

T0 = datetime(2026, 11, 25, 10, 0, 0, tzinfo=UTC)


# ---- helpers ------------------------------------------------------------------------------------------
def at(seconds: float) -> datetime:
    return T0 + timedelta(seconds=seconds)


def series(values: list[float], start: float, step: float = 1.0) -> list[Sample]:
    return [Sample(at=at(start + i * step), value=v) for i, v in enumerate(values)]


def window(phase: str, start: float, end: float, **kw) -> MetricWindow:  # noqa: ANN003
    return MetricWindow(phase=phase, started_at=at(start), ended_at=at(end), **kw)


def before_after(before_cpu=None, after_cpu=None, before_mem=None, after_mem=None, **kw):  # noqa: ANN001, ANN003, ANN201
    """Before: t = −15…0 s. Action at t = 0. After: t = 3…30 s."""
    b = window("before", -15, 0, cpu=series(before_cpu or [], -15), memory=series(before_mem or [], -15),
               memory_total_gb=16.0, **kw.get("before", {}))
    a = window("after", 3, 30, cpu=series(after_cpu or [], 3), memory=series(after_mem or [], 3),
               memory_total_gb=16.0, **kw.get("after", {}))
    return b, a


def wobble(level: float, n: int, spread: float = 2.0) -> list[float]:
    return [level + (spread if i % 2 else -spread) for i in range(n)]


def target_samples(running: bool, start: float, mem: float | None = 1500.0, cpu: float | None = None,
                   n: int = 3) -> list[TargetSample]:
    return [TargetSample(at=at(start + i), running=running, memory_mb=mem if running else None,
                         cpu_percent=cpu if running else None) for i in range(n)]


def primary(j) -> object:  # noqa: ANN001
    return next(c for c in j.comparisons if c.primary)


# ---- CPU ----------------------------------------------------------------------------------------------
def test_cpu_fix_improved() -> None:
    target = Target(pid=7777, name="DemoCpuHog.exe", create_time=1.0)
    b, a = before_after(wobble(94, 15), wobble(20, 27, 3),
                        before={"target": target, "target_samples": target_samples(True, -3, 120, 78)},
                        after={"target": target, "target_samples": target_samples(False, 5)})
    j = judge(b, a, Context(focus=Focus.CPU, target_name="DemoCpuHog.exe"))
    assert j.verdict is VerificationVerdict.IMPROVED
    assert "94%" in j.explanation and "20%" in j.explanation
    cpu = primary(j)
    assert cpu.key == "cpu" and cpu.outcome is Outcome.IMPROVED and cpu.delta == pytest.approx(-74, abs=0.5)
    assert cpu.before_count == 15 and cpu.after_count == 27
    rows = {c.key: c for c in j.comparisons}
    assert rows["target_running"].before_text == "Running" and rows["target_running"].after_text == "Exited"
    assert any("has exited" in r for r in j.reasons)
    assert any("doesn't prove" in r for r in j.reasons)  # never claims a proven cause


def test_cpu_fix_unresolved_even_though_the_action_succeeded() -> None:
    target = Target(pid=7, name="app.exe")
    b, a = before_after(wobble(92, 15), wobble(90, 27),
                        before={"target": target, "target_samples": target_samples(True, -3, cpu=30)},
                        after={"target": target, "target_samples": target_samples(False, 5)})
    j = judge(b, a, Context(focus=Focus.CPU, execution_status="succeeded", target_name="app.exe"))
    assert j.verdict is VerificationVerdict.UNRESOLVED
    assert primary(j).outcome is Outcome.NOT_IMPROVED
    assert any("ran successfully, but that alone" in r for r in j.reasons)
    assert any("something else is probably using" in r for r in j.reasons)


def test_cpu_fix_inconclusive_with_too_few_samples() -> None:
    b, a = before_after(wobble(94, 15), wobble(20, 4))
    j = judge(b, a, Context(focus=Focus.CPU))
    assert j.verdict is VerificationVerdict.INCONCLUSIVE
    assert "Not enough measurements" in j.explanation and "4 samples, at least 10 needed" in j.explanation
    assert primary(j).outcome is Outcome.INSUFFICIENT


def test_cpu_fix_inconclusive_when_too_noisy() -> None:
    before = [20.0, 100.0] * 3  # mean 60, huge spread
    after = [10.0, 90.0] * 5  # mean 50
    b, a = before_after(before, after)
    j = judge(b, a, Context(focus=Focus.CPU))
    assert j.verdict is VerificationVerdict.INCONCLUSIVE
    assert primary(j).outcome is Outcome.NOISY and "varied too much" in j.explanation


def test_cpu_fix_inconclusive_when_cpu_was_not_busy() -> None:
    b, a = before_after(wobble(22, 15), wobble(12, 27))
    j = judge(b, a, Context(focus=Focus.CPU))
    assert j.verdict is VerificationVerdict.INCONCLUSIVE and "was not busy" in j.explanation


def test_improvement_while_target_still_runs_is_flagged() -> None:
    target = Target(pid=7, name="app.exe")
    b, a = before_after(wobble(94, 15), wobble(30, 27),
                        before={"target": target, "target_samples": target_samples(True, -3, cpu=5)},
                        after={"target": target, "target_samples": target_samples(True, 5, cpu=4)})
    j = judge(b, a, Context(focus=Focus.CPU, target_name="app.exe"))
    assert j.verdict is VerificationVerdict.IMPROVED
    assert any("may have another cause" in r for r in j.reasons)


# ---- memory -------------------------------------------------------------------------------------------
def test_memory_fix_improved() -> None:
    target = Target(pid=6666, name="DemoLeak.exe")
    b, a = before_after(wobble(15, 15), wobble(14, 27), wobble(91, 15, 0.3), wobble(74, 27, 0.3),
                        before={"memory_used_gb": series([14.6] * 15, -15),
                                "target": target, "target_samples": target_samples(True, -3, mem=2900)},
                        after={"memory_used_gb": series([11.8] * 27, 3),
                               "target": target, "target_samples": target_samples(False, 5)})
    j = judge(b, a, Context(focus=Focus.MEMORY, target_name="DemoLeak.exe"))
    assert j.verdict is VerificationVerdict.IMPROVED
    assert "91%" in j.explanation and "74%" in j.explanation and "2.80 GB" in j.explanation
    rows = {c.key: c for c in j.comparisons}
    assert rows["target_memory"].before == 2900 and rows["target_memory"].after == 0
    assert rows["memory_gb"].delta_text == "−2.80 GB"


def test_memory_fix_unresolved() -> None:
    b, a = before_after(wobble(15, 15), wobble(15, 27), wobble(91, 15, 0.3), wobble(90.6, 27, 0.3))
    j = judge(b, a, Context(focus=Focus.MEMORY))
    assert j.verdict is VerificationVerdict.UNRESOLVED and "still 91%" in j.explanation


def test_memory_fix_inconclusive_when_memory_was_not_the_problem() -> None:
    target = Target(pid=7, name="small.exe")
    b, a = before_after(wobble(15, 15), wobble(15, 27), wobble(45, 15, 0.3), wobble(43, 27, 0.3),
                        before={"target": target, "target_samples": target_samples(True, -3, mem=200)})
    j = judge(b, a, Context(focus=Focus.MEMORY))
    assert j.verdict is VerificationVerdict.INCONCLUSIVE and "not under pressure" in j.explanation


def test_memory_fix_inconclusive_without_measurements() -> None:
    b, a = before_after(wobble(15, 15), wobble(15, 27), [], [])
    j = judge(b, a, Context(focus=Focus.MEMORY))
    assert j.verdict is VerificationVerdict.INCONCLUSIVE and "0 samples" in j.explanation


# ---- disk ---------------------------------------------------------------------------------------------
def disk(before: list[float], after: list[float]) -> tuple[MetricWindow, MetricWindow]:
    b = window("before", -15, 0, disk_mount="C:\\", disk_total_gb=476.0, disk_free_gb=series(before, -15, 5))
    a = window("after", 3, 30, disk_mount="C:\\", disk_total_gb=476.0, disk_free_gb=series(after, 5, 5))
    return b, a


def test_disk_fix_improved_reports_space_actually_recovered() -> None:
    b, a = disk([6.0, 6.0, 6.0], [15.2, 15.2, 15.19, 15.2, 15.2])
    j = judge(b, a, Context(focus=Focus.DISK, estimated_bytes=int(9.2 * 1024**3)))
    assert j.verdict is VerificationVerdict.IMPROVED
    assert "9.20 GB recovered" in j.explanation
    assert primary(j).delta_text == "+9.20 GB"
    assert any("estimated 9.20 GB; 9.20 GB was measured" in r for r in j.reasons)


def test_disk_fix_unresolved_when_space_did_not_change() -> None:
    b, a = disk([6.0, 6.0, 6.0], [6.02, 6.01, 6.02])
    j = judge(b, a, Context(focus=Focus.DISK, estimated_bytes=int(2 * 1024**3)))
    assert j.verdict is VerificationVerdict.UNRESOLVED and "did not increase meaningfully" in j.explanation


def test_disk_fix_inconclusive_with_a_single_reading_after() -> None:
    b, a = disk([6.0], [15.0])
    j = judge(b, a, Context(focus=Focus.DISK))
    assert j.verdict is VerificationVerdict.INCONCLUSIVE and "at least 2 needed" in j.explanation


def test_disk_fix_inconclusive_when_other_writes_swamp_the_change() -> None:
    b, a = disk([6.0, 7.5, 6.2], [6.4, 7.9, 6.1])
    j = judge(b, a, Context(focus=Focus.DISK))
    assert j.verdict is VerificationVerdict.INCONCLUSIVE and primary(j).outcome is Outcome.NOISY


def test_disk_baseline_is_the_last_reading_before_the_fix() -> None:
    """A large change earlier in the before window (e.g. a download that finished) is not noise
    for this fix: free space is compared from the moment the fix ran."""
    b, a = disk([166.0, 6.0, 6.0], [15.2, 15.2])
    j = judge(b, a, Context(focus=Focus.DISK, estimated_bytes=int(9.2 * 1024**3)))
    assert j.verdict is VerificationVerdict.IMPROVED and primary(j).before == 6.0
    assert any("Free space is still low (15.2 GB)" in r for r in j.reasons)


# ---- network ------------------------------------------------------------------------------------------
def net(state: str, start: float, n: int, latency: float | None = None, fail: float | None = 0.0,
        step: float = 10.0) -> list[NetworkSample]:
    ok = state in ("online", "degraded", "endpoint_unreachable", "dns_failure")
    return [NetworkSample(at=at(start + i * step), state=state, internet_ok=ok, latency_ms=latency,
                          failure_percent=fail, attempts=4) for i in range(n)]


def test_network_fix_improved_when_connectivity_is_restored() -> None:
    b = window("before", -60, 0, network=net("no_internet", -50, 3, fail=None))
    a = window("after", 3, 30, network=net("online", 8, 3, latency=35))
    j = judge(b, a, Context(focus=Focus.NETWORK))
    assert j.verdict is VerificationVerdict.IMPROVED and "works again: 3 of 3" in j.explanation


def test_network_fix_unresolved_when_still_slow() -> None:
    b = window("before", -60, 0, network=net("degraded", -50, 3, latency=420, fail=50))
    a = window("after", 3, 30, network=net("degraded", 8, 3, latency=410, fail=50))
    j = judge(b, a, Context(focus=Focus.NETWORK))
    assert j.verdict is VerificationVerdict.UNRESOLVED and "did not improve" in j.explanation
    assert {c.key for c in j.comparisons} == {"connectivity", "latency", "failures"}


def test_network_fix_inconclusive_with_only_one_check_after() -> None:
    b = window("before", -60, 0, network=net("degraded", -50, 3, latency=420, fail=50))
    a = window("after", 3, 30, network=net("online", 8, 1, latency=30))
    j = judge(b, a, Context(focus=Focus.NETWORK))
    assert j.verdict is VerificationVerdict.INCONCLUSIVE and "1 samples, at least 2 needed" in j.explanation


def test_network_fix_inconclusive_when_the_failure_had_already_cleared_before_the_fix() -> None:
    """One old failure in the 60 s before window, then healthy checks up to the fix: the problem was gone before
    the fix ran, so healthy checks after it are no evidence that it helped."""
    before = [*net("no_internet", -55, 1, fail=None), *net("online", -45, 5, latency=30)]
    b = window("before", -60, 0, network=before)
    a = window("after", 3, 30, network=net("online", 8, 2, latency=30))
    j = judge(b, a, Context(focus=Focus.NETWORK))
    assert j.verdict is VerificationVerdict.INCONCLUSIVE and "No network problem was measured" in j.explanation


def test_network_fix_improved_when_still_failing_just_before_the_fix() -> None:
    before = [*net("online", -55, 3, latency=30), *net("no_internet", -25, 2, fail=None)]
    b = window("before", -60, 0, network=before)
    a = window("after", 3, 30, network=net("online", 8, 2, latency=30))
    assert judge(b, a, Context(focus=Focus.NETWORK)).verdict is VerificationVerdict.IMPROVED


def test_network_fix_inconclusive_when_checks_are_off_or_no_problem_was_measured() -> None:
    off_b = window("before", -60, 0, network_checks_enabled=False)
    off_a = window("after", 3, 30, network_checks_enabled=False)
    assert judge(off_b, off_a, Context(focus=Focus.NETWORK)).verdict is VerificationVerdict.INCONCLUSIVE
    b = window("before", -60, 0, network=net("online", -50, 3, latency=30))
    a = window("after", 3, 30, network=net("online", 8, 3, latency=31))
    j = judge(b, a, Context(focus=Focus.NETWORK))
    assert j.verdict is VerificationVerdict.INCONCLUSIVE and "No network problem was measured" in j.explanation


# ---- shared rules -------------------------------------------------------------------------------------
def test_failed_execution_is_noted_and_never_counts_as_success() -> None:
    b, a = before_after(wobble(94, 15), wobble(93, 27))
    j = judge(b, a, Context(focus=Focus.CPU, execution_status="failed"))
    assert j.verdict is VerificationVerdict.UNRESOLVED
    assert any("did not complete (failed)" in r for r in j.reasons)


def test_localized_verdicts_keep_the_measured_numbers() -> None:
    b, a = before_after(wobble(94, 15), wobble(20, 27, 3))
    en = judge(b, a, Context(focus=Focus.CPU, lang="en"))
    ta = judge(b, a, Context(focus=Focus.CPU, lang="ta"))
    si = judge(b, a, Context(focus=Focus.CPU, lang="si"))
    assert ta.verdict is si.verdict is en.verdict is VerificationVerdict.IMPROVED
    assert "94%" in ta.explanation and "20%" in ta.explanation and any("\u0b80" <= ch <= "\u0bff" for ch in ta.explanation)
    assert "94%" in si.explanation and any("\u0d80" <= ch <= "\u0dff" for ch in si.explanation)


@pytest.mark.parametrize(("action", "category", "focus"), [
    ("close_app", "high_cpu", Focus.CPU), ("close_app", "high_memory", Focus.MEMORY),
    ("end_leaking_process", None, Focus.MEMORY), ("clean_temp_files", "low_disk", Focus.DISK),
    ("empty_recycle_bin", None, Focus.DISK), ("flush_dns", "network", Focus.NETWORK),
    ("create_it_ticket", "network", None),
])
def test_each_action_is_judged_on_its_measured_problem(action: str, category: str | None, focus: Focus | None) -> None:
    assert focus_for(action, category) is focus


# ---- the service: windows, timestamps, waiting --------------------------------------------------------
class FakeTime:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now


class FakeSource:
    """A metric source whose readings follow functions of time; the clock advances with sleep()."""

    is_simulated = False

    def __init__(self, clock: FakeTime, cpu, memory=lambda s: 60.0, disk=None, network=None) -> None:  # noqa: ANN001
        self.clock, self.cpu, self.memory, self.disk, self.network = clock, cpu, memory, disk, network
        self.points: dict[str, list[tuple[datetime, float]]] = {"cpu_percent": [], "memory_percent": [],
                                                                "memory_used_gb": []}
        self.disks: list[tuple[datetime, dict[str, float]]] = []
        self.reports: list[NetworkReport] = []
        self.top: list[ProcessInfo] = []

    def tick(self) -> None:
        s = (self.clock.now - T0).total_seconds()
        self.points["cpu_percent"].append((self.clock.now, self.cpu(s)))
        self.points["memory_percent"].append((self.clock.now, self.memory(s)))
        self.points["memory_used_gb"].append((self.clock.now, self.memory(s) * 0.16))
        if self.disk is not None and int(s) % 5 == 0:
            self.disks.append((self.clock.now, {"C:\\": self.disk(s)}))
        if self.network is not None and int(s) % 10 == 0:
            self.reports.append(self.network(s, self.clock.now))

    def sleep(self, seconds: float) -> None:
        """Advance time; monitoring samples once per whole second crossed (like the 1 s collector)."""
        start = (self.clock.now - T0).total_seconds()
        end = start + seconds
        for second in range(int(start) + 1, int(end) + 1):
            self.clock.now = T0 + timedelta(seconds=second)
            self.tick()
        self.clock.now = T0 + timedelta(seconds=end)

    def run_for(self, seconds: int) -> None:
        for _ in range(seconds):
            self.clock.now += timedelta(seconds=1)
            self.tick()

    def timeline(self, key, since, until=None):  # noqa: ANN001, ANN201
        return [(t_, v) for t_, v in self.points[key] if t_ >= since and (until is None or t_ <= until)]

    def disk_timeline(self, since, until=None):  # noqa: ANN001, ANN201
        return [(t_, d) for t_, d in self.disks if t_ >= since and (until is None or t_ <= until)]

    def network_timeline(self, since, until=None):  # noqa: ANN001, ANN201
        return [r for r in self.reports if r.checked_at >= since and (until is None or r.checked_at <= until)]

    def top_processes(self):  # noqa: ANN201
        return list(self.top)

    def snapshot(self):  # noqa: ANN201
        return None


def preview_for(action_id: str, *, category: str | None = None, target: dict | None = None,
                estimated_bytes: int | None = None) -> ActionPreview:
    return ActionPreview(
        preview_id="p1", action_id=action_id, params={}, title=f"Run {action_id}", why="", what_will_happen=[],
        affected=[], expected_benefit="", consequences=[], risk="low", reversible=True, recovery="",
        verification=[], target=target or {}, estimated_bytes=estimated_bytes, category=category,
        created_at=T0, fingerprint="f", session_id="s1",
    )


def executed(clock: FakeTime, status: ActionStatus = ActionStatus.SUCCEEDED, before=None) -> ExecutionResult:  # noqa: ANN001
    return ExecutionResult(action_id="x", status=status, message="done", started_at=clock.now,
                           finished_at=clock.now, before=before, history_id=None)


def service(clock: FakeTime, source: FakeSource, ops=None, **cfg) -> VerificationService:  # noqa: ANN001, ANN003
    config = VerificationConfig(**{"window_s": 30.0, "settle_s": 3.0, "max_extension_s": 20.0, **cfg})
    return VerificationService(lambda: source, lambda simulated: ops or FakeActionOps(), config=lambda: config,
                               now=clock, sleep=source.sleep)


def test_service_measures_before_and_after_with_timestamps() -> None:
    clock = FakeTime()
    source = FakeSource(clock, cpu=lambda s: 94.0 if s <= 20 else 18.0 + (s % 2))
    source.run_for(20)  # 20 s of monitoring before the action
    svc = service(clock, source, early_stop=False)  # the full window (early finish is tested separately)
    preview = preview_for("close_app", category="high_cpu")
    before = svc.capture_before(preview)
    assert before is not None and len(before.cpu) == 16 and all(s.value == 94.0 for s in before.cpu)
    result = executed(clock, before=before)
    events = []
    verification = svc.observe(preview, result, before, events.append)

    assert verification.verdict is VerificationVerdict.IMPROVED and verification.focus is Focus.CPU
    after = verification.after
    assert after is not None and len(after.cpu) >= 25
    # every after-sample is timestamped after the action plus the settle period
    assert all(s.at >= result.finished_at + timedelta(seconds=3) for s in after.cpu)
    assert all(s.at <= result.finished_at for s in before.cpu)
    kinds = [e.kind for e in verification.timeline]
    assert kinds == ["before", "executed", "after", "verdict"]
    times = [e.at for e in verification.timeline]
    assert times == sorted(times)
    assert any(e.kind == "observing" for e in events)  # live progress was reported
    assert verification.before.quality is not None and verification.before.quality.level.value == "good"


def test_decisive_improvement_finishes_early_but_unresolved_waits_the_full_window() -> None:
    clock = FakeTime()
    source = FakeSource(clock, cpu=lambda s: 94.0 if s <= 20 else 18.0 + (s % 2))
    source.run_for(20)
    svc = service(clock, source)
    preview = preview_for("close_app", category="high_cpu")
    before = svc.capture_before(preview)
    result = executed(clock, before=before)
    verification = svc.observe(preview, result, before)
    assert verification.verdict is VerificationVerdict.IMPROVED
    assert len(verification.after.cpu) == 10  # the minimum samples, not the whole 30 s window
    waited = (verification.verified_at - result.finished_at).total_seconds()
    assert waited < 15 and any(e.kind == "early" for e in verification.timeline)

    clock2 = FakeTime()
    stuck = FakeSource(clock2, cpu=lambda s: 92.0)  # nothing improves
    stuck.run_for(20)
    svc2 = service(clock2, stuck)
    before2 = svc2.capture_before(preview)
    result2 = executed(clock2, before=before2)
    verification2 = svc2.observe(preview, result2, before2)
    assert verification2.verdict is VerificationVerdict.UNRESOLVED
    assert (verification2.verified_at - result2.finished_at).total_seconds() >= 30  # never judged too soon
    assert not any(e.kind == "early" for e in verification2.timeline)


def test_service_extends_the_window_until_enough_network_checks() -> None:
    clock = FakeTime()

    def report(s: float, now: datetime) -> NetworkReport:
        bad = s <= 30
        return NetworkReport(state=NetworkState.NO_INTERNET if bad else NetworkState.ONLINE, checked_at=now,
                             latency_ms=None if bad else 30.0, connection_loss_percent=None if bad else 0.0,
                             attempts=4)

    source = FakeSource(clock, cpu=lambda s: 20.0, network=report)
    source.run_for(30)
    svc = service(clock, source, window_s=15.0)
    preview = preview_for("flush_dns", category="network")
    before = svc.capture_before(preview)
    verification = svc.observe(preview, executed(clock, before=before), before)
    assert len(verification.after.network) >= 2
    assert any("Waiting up to 20 s more" in e.text for e in verification.timeline)
    assert verification.verdict is VerificationVerdict.IMPROVED


def test_missing_before_measurements_make_the_verdict_inconclusive() -> None:
    clock = FakeTime()
    source = FakeSource(clock, cpu=lambda s: 10.0)
    svc = service(clock, source)
    preview = preview_for("close_app", category="high_cpu")
    verification = svc.observe(preview, executed(clock), None)
    assert verification.verdict is VerificationVerdict.INCONCLUSIVE


def test_target_process_is_tracked_by_identity() -> None:
    clock = FakeTime()
    source = FakeSource(clock, cpu=lambda s: 95.0 if s <= 20 else 15.0)
    source.top = [ProcessInfo(pid=100, name="chrome.exe", cpu_percent=70.0, memory_mb=900)]
    source.run_for(20)
    ops = FakeActionOps()
    svc = service(clock, source, ops=ops)
    preview = preview_for("close_app", category="high_cpu",
                          target={"pid": 100, "name": "chrome.exe", "create_time": 1000.0})
    before = svc.capture_before(preview)
    assert before.target is not None and all(s.running and s.cpu_percent == 70.0 for s in before.target_samples)
    del ops.procs[100]  # the app closed
    verification = svc.observe(preview, executed(clock, before=before), before)
    rows = {c.key: c for c in verification.comparisons}
    assert rows["target_running"].after_text == "Exited" and rows["target_cpu"].after == 0.0
    assert verification.verdict is VerificationVerdict.IMPROVED


def test_cancelled_observation_records_nothing() -> None:
    clock = FakeTime()
    source = FakeSource(clock, cpu=lambda s: 90.0)
    svc = service(clock, source)
    svc.cancel()
    with pytest.raises(VerificationCancelled):
        svc.observe(preview_for("close_app", category="high_cpu"), executed(clock), None)


# ---- re-check: window capture, observe_recheck, evidence helpers --------------------------------------
def ref_window(**kw) -> MetricWindow:  # noqa: ANN003
    return window("reference", -15, 0, **kw)


def test_shows_problem_thresholds() -> None:
    assert not shows_problem(ref_window(cpu=series([49.0] * 10, -15)), Focus.CPU)
    assert shows_problem(ref_window(cpu=series([60.0] * 10, -15)), Focus.CPU)
    assert not shows_problem(ref_window(cpu=series([90.0] * 3, -15)), Focus.CPU)  # too few samples
    assert not shows_problem(ref_window(memory=series([74.0] * 10, -15)), Focus.MEMORY)
    assert shows_problem(ref_window(memory=series([80.0] * 10, -15)), Focus.MEMORY)
    low = ref_window(disk_total_gb=100.0, disk_free_gb=series([9.0], -5))  # under 10 GB
    assert shows_problem(low, Focus.DISK)
    pct = ref_window(disk_total_gb=100.0, disk_free_gb=series([12.0], -5))  # 12 % < 15 %
    assert shows_problem(pct, Focus.DISK)
    assert not shows_problem(ref_window(disk_total_gb=100.0, disk_free_gb=series([40.0], -5)), Focus.DISK)
    assert not shows_problem(ref_window(disk_total_gb=None, disk_free_gb=series([12.0], -5)), Focus.DISK)
    assert not shows_problem(ref_window(), Focus.DISK)  # no readings
    last = ref_window(disk_total_gb=100.0, disk_free_gb=series([5.0, 40.0], -10, 5))  # only the last reading counts
    assert not shows_problem(last, Focus.DISK)
    online = [NetworkSample(at=at(-10 + i), state="online", internet_ok=True) for i in range(3)]
    assert not shows_problem(ref_window(network=online), Focus.NETWORK)
    degraded = online + [NetworkSample(at=at(-1), state="no_internet", internet_ok=False)]
    assert shows_problem(ref_window(network=degraded), Focus.NETWORK)
    assert not shows_problem(ref_window(network=degraded, network_checks_enabled=False), Focus.NETWORK)


def test_still_present_uses_trigger() -> None:
    assert not still_present(window("after", 0, 30, cpu=series([74.0] * 10, 0)), Focus.CPU)
    assert still_present(window("after", 0, 30, cpu=series([75.0] * 10, 0)), Focus.CPU)
    assert not still_present(window("after", 0, 30, memory=series([84.0] * 10, 0)), Focus.MEMORY)
    assert still_present(window("after", 0, 30, memory=series([85.0] * 10, 0)), Focus.MEMORY)
    assert not still_present(window("after", 0, 30), Focus.CPU)  # nothing measured: not "still present"
    assert still_present(window("after", 0, 30, disk_total_gb=100.0, disk_free_gb=series([9.0, 9.0], 0, 5)),
                         Focus.DISK)
    assert not still_present(window("after", 0, 30, disk_total_gb=100.0, disk_free_gb=series([30.0, 30.0], 0, 5)),
                             Focus.DISK)
    bad = [NetworkSample(at=at(5), state="degraded", internet_ok=True)]
    assert still_present(window("after", 0, 30, network=bad), Focus.NETWORK)
    assert not still_present(window("after", 0, 30, network=[NetworkSample(at=at(5), state="online",
                                                                           internet_ok=True)]), Focus.NETWORK)


def test_recheck_context_adds_no_execution_note() -> None:
    b, a = before_after(wobble(94, 15), [92.0] * 27)
    plain = judge(b, a, Context(focus=Focus.CPU))
    assert plain.verdict is VerificationVerdict.UNRESOLVED
    assert any("doesn't show the problem is solved" in r for r in plain.reasons)
    recheck = judge(b, a, Context(focus=Focus.CPU, execution_status="recheck"))
    assert recheck.verdict is VerificationVerdict.UNRESOLVED
    assert not any("The fix ran" in r or "did not complete" in r for r in recheck.reasons)


def test_capture_window_reads_the_given_range_mount_and_flag() -> None:
    clock = FakeTime()
    source = FakeSource(clock, cpu=lambda s: 90.0, disk=lambda s: 8.0)
    source.run_for(20)
    svc = service(clock, source)
    win = svc.capture_window(Focus.CPU, at(5), at(20), disk_mount="C:\\", simulated=True)
    assert win is not None and win.phase == "reference" and win.simulated is True
    assert win.disk_mount == "C:\\" and len(win.cpu) == 16 and win.cpu[0].at == at(5)
    assert win.disk_free_gb and all(s.value == 8.0 for s in win.disk_free_gb)
    other = svc.capture_window(Focus.CPU, at(5), at(20), disk_mount=None, simulated=False, phase="x")
    assert other.phase == "x" and other.disk_free_gb == []
    nothing = VerificationService(lambda: None, lambda simulated: FakeActionOps(), now=clock)
    assert nothing.capture_window(Focus.CPU, at(5), at(20), disk_mount=None, simulated=False) is None


def test_capture_before_unchanged_after_refactor() -> None:
    clock = FakeTime()
    source = FakeSource(clock, cpu=lambda s: 90.0, disk=lambda s: 20.0)
    source.run_for(20)
    svc = service(clock, source)
    before = svc.capture_before(preview_for("clean_temp_files", category="low_disk",
                                            target={"roots": ["C:\\Temp"]}))
    assert before is not None and before.phase == "before" and before.simulated is False
    assert before.disk_mount == "C:\\" and before.disk_free_gb
    assert before.started_at == clock.now - timedelta(seconds=15) and len(before.cpu) == 16


def recheck_service(clock: FakeTime, source: FakeSource, **cfg) -> VerificationService:  # noqa: ANN003
    return service(clock, source, **{"window_s": 15.0, **cfg})


def test_observe_recheck_improved_and_still_present() -> None:
    reference = ref_window(cpu=series(wobble(95, 15), -15), memory_total_gb=16.0)
    clock = FakeTime()
    source = FakeSource(clock, cpu=lambda s: 30.0)
    events = []
    out = recheck_service(clock, source).observe_recheck(reference, Focus.CPU, on_event=events.append)
    assert isinstance(out, RecheckResult)
    assert out.verdict is VerificationVerdict.IMPROVED and out.still_present is False
    assert out.started_at == T0 and out.finished_at >= T0 + timedelta(seconds=15)
    assert [e.kind for e in events if e.kind != "observing"] == ["after", "verdict"]
    assert any(e.kind == "observing" for e in events)
    assert any(c.primary and c.key == "cpu" for c in out.comparisons)
    assert not any("The fix ran" in r for r in out.reasons)

    clock = FakeTime()
    busy = FakeSource(clock, cpu=lambda s: 80.0)  # improved by 15 points, but still above the trigger
    out = recheck_service(clock, busy).observe_recheck(reference, Focus.CPU)
    assert out.verdict is VerificationVerdict.IMPROVED and out.still_present is True

    clock = FakeTime()
    stuck = FakeSource(clock, cpu=lambda s: 94.0)
    out = recheck_service(clock, stuck).observe_recheck(reference, Focus.CPU)
    assert out.verdict is VerificationVerdict.UNRESOLVED and out.still_present is True


def test_observe_recheck_never_stops_early() -> None:
    reference = ref_window(cpu=series(wobble(95, 15), -15))
    clock = FakeTime()
    source = FakeSource(clock, cpu=lambda s: 20.0)
    out = recheck_service(clock, source).observe_recheck(reference, Focus.CPU, lang="en")
    assert (out.finished_at - out.started_at).total_seconds() >= 15  # decisive improvement still waits the window


def test_observe_recheck_extends_for_enough_samples_and_is_inconclusive_otherwise() -> None:
    clock = FakeTime()

    def report(s: float, now: datetime) -> NetworkReport:
        return NetworkReport(state=NetworkState.ONLINE, checked_at=now, latency_ms=30.0,
                             connection_loss_percent=0.0, attempts=4)

    source = FakeSource(clock, cpu=lambda s: 20.0, network=report)
    reference = ref_window(network=[NetworkSample(at=at(-10 + i * 5), state="no_internet", internet_ok=False)
                                    for i in range(3)])
    events = []
    out = recheck_service(clock, source, window_s=5.0).observe_recheck(reference, Focus.NETWORK,
                                                                       on_event=events.append)
    assert any(e.kind == "extended" for e in events)
    assert out.verdict is VerificationVerdict.IMPROVED and out.still_present is False

    clock = FakeTime()
    empty = FakeSource(clock, cpu=lambda s: 20.0)
    thin = ref_window(cpu=series([95.0, 96.0], -15))  # too few reference samples
    out = recheck_service(clock, empty).observe_recheck(thin, Focus.CPU)
    assert out.verdict is VerificationVerdict.INCONCLUSIVE


def test_observe_recheck_cancelled_raises() -> None:
    clock = FakeTime()
    svc = recheck_service(clock, FakeSource(clock, cpu=lambda s: 90.0))
    svc.cancel()
    with pytest.raises(VerificationCancelled):
        svc.observe_recheck(ref_window(cpu=series(wobble(95, 15), -15)), Focus.CPU)


# ---- executor integration and persistence --------------------------------------------------------------
def test_executor_captures_before_immediately_before_acting_and_history_stores_the_verdict(db: Database) -> None:
    clock = FakeTime()
    clock.now = utc_now()
    source = FakeSource(clock, cpu=lambda s: 92.0)
    source.run_for(15)
    ops = FakeActionOps()
    audit, fixes = AuditLogRepository(db), FixHistoryRepository(db)
    DiagnosticSessionRepository(db).create("s1", "slow")
    svc = VerificationService(lambda: source, lambda simulated: ops, config=lambda: VerificationConfig(),
                              audit=audit, fixes=fixes, now=clock, sleep=source.sleep)
    captured = []

    def capture(preview):  # noqa: ANN001, ANN202
        captured.append(("before", list(ops.calls)))
        return svc.capture_before(preview)

    x = ActionExecutor(ActionPreviewer(lambda s: ops), ApprovalManager(), lambda s: ops, audit, fixes,
                       before_capture=capture)
    preview = x.preview("close_app", {"pid": 100, "name": "chrome.exe"}, session_id="s1", category="high_cpu")
    assert preview.category == "high_cpu"
    result = x.execute(x.approve(preview).approval_id, preview)
    assert result.status is ActionStatus.SUCCEEDED
    assert captured == [("before", [])]  # measured before anything was changed
    assert result.before is not None and len(result.before.cpu) >= 5 and result.history_id

    source.cpu = lambda s: 91.0  # closing the app did not help
    verification = svc.observe_and_record(preview, result)
    assert verification.verdict is VerificationVerdict.UNRESOLVED  # executed ≠ fixed
    [record] = fixes.list_recent()
    assert record.verdict is VerificationVerdict.UNRESOLVED
    stored = fixes.get_verification(result.history_id)
    assert stored["verdict"] == "unresolved" and stored["timeline"][0]["at"]
    with db.connect() as conn:
        row = conn.execute("SELECT before_metrics_json, after_metrics_json, verified_at FROM fix_history").fetchone()
    before_json = json.loads(row["before_metrics_json"])
    assert before_json["cpu"][0]["at"] and json.loads(row["after_metrics_json"])["phase"] == "after"
    assert row["verified_at"]
    events = [e.event_type for e in audit.list_recent(20)]
    assert "verification.completed" in events and "action.executed" in events


def test_demo_fix_is_verified_end_to_end_on_the_simulator(db: Database) -> None:
    """Real monitoring pipeline on simulated data: closing DemoCpuHog measurably lowers CPU."""
    from app.config import load_settings
    from app.demo.simulator import Scenario
    from app.monitoring.manager import MonitoringManager

    manager = MonitoringManager(threaded=False)
    manager.apply(load_settings({"UNSTUCK_DEMO_MODE": "true", "UNSTUCK_NETWORK_CHECKS": "false",
                                 "UNSTUCK_DATA_DIR": str(db.path.parent)}))
    manager.scenarios.start(Scenario.HIGH_CPU)
    for _ in range(8):
        manager.tick()
        time.sleep(0.02)
    audit, fixes = AuditLogRepository(db), FixHistoryRepository(db)

    def tick_sleep(seconds: float) -> None:
        time.sleep(min(seconds, 0.05))
        manager.tick()

    svc = VerificationService(lambda: manager.service.store, manager.ops_for,
                              config=lambda: VerificationConfig(window_s=1.2, settle_s=0.0, poll_s=0.05,
                                                                before_s=5.0, max_extension_s=3.0),
                              audit=audit, fixes=fixes, sleep=tick_sleep)
    x = ActionExecutor(ActionPreviewer(manager.ops_for), ApprovalManager(), manager.ops_for, audit, fixes,
                       before_capture=svc.capture_before)
    preview = x.preview("close_app", {"pid": 7777, "name": "DemoCpuHog.exe"}, simulated=True, category="high_cpu")
    result = x.execute(x.approve(preview).approval_id, preview)
    verification = svc.observe_and_record(preview, result)
    manager.stop()
    assert verification.simulated and verification.verdict is VerificationVerdict.IMPROVED
    cpu = next(c for c in verification.comparisons if c.primary)
    assert cpu.before > 85 and cpu.after < 40  # real measured difference from the pipeline
    assert fixes.list_recent() == []  # demo verifications are audited, never stored as history
    assert audit.list_recent(1)[0].event_type == "verification.completed"


# ---- productivity timer ------------------------------------------------------------------------------
def test_productivity_timer_measures_from_first_message_to_verdict() -> None:
    clock = FakeTime()
    tracker = ProductivityTracker(now=clock)
    assert tracker.report(VerificationVerdict.IMPROVED, T0, Baseline()) is None  # no message yet
    tracker.message()
    clock.now += timedelta(seconds=40)
    tracker.message()
    tracker.approved()
    tracker.interaction()
    report = tracker.report(VerificationVerdict.IMPROVED, T0 + timedelta(seconds=95), Baseline())
    assert report.seconds_to_verdict == 95 and report.interactions == 4 and report.approved_actions == 1
    assert report.saved_seconds is None and report.baseline_seconds is None
    assert any("No manual baseline is set" in line for line in report.lines())


def test_productivity_comparison_uses_only_the_manual_baseline() -> None:
    clock = FakeTime()
    tracker = ProductivityTracker(now=clock)
    tracker.message()
    report = tracker.report(VerificationVerdict.IMPROVED, T0 + timedelta(seconds=100),
                            Baseline(seconds=12 * 60, interactions=9))
    assert report.saved_seconds == 620
    lines = report.lines()
    assert "10 min 20 s faster than your manual baseline (12 min 0 s)" in lines[1]
    assert "Manual baseline: 9 interactions" in lines[2]
    slower = tracker.report(VerificationVerdict.UNRESOLVED, T0 + timedelta(seconds=400), Baseline(seconds=300))
    assert "slower" in slower.lines()[1]
    assert format_duration(59) == "59 s" and format_duration(61, "ta") == "1 நிமி 1 வி"


def test_productivity_runs_feed_weekly_minutes_saved_only_with_a_baseline(db: Database) -> None:
    repo, fixes = ProductivityRepository(db), FixHistoryRepository(db)
    now = utc_now()
    tracker = ProductivityTracker(now=lambda: now - timedelta(seconds=120))
    tracker.message()
    repo.add(tracker.report(VerificationVerdict.IMPROVED, now, Baseline()))  # no baseline: not counted
    assert fixes.weekly_summary(now).minutes_saved is None
    repo.add(tracker.report(VerificationVerdict.IMPROVED, now, Baseline(seconds=600)))
    repo.add(tracker.report(VerificationVerdict.UNRESOLVED, now, Baseline(seconds=600)))  # not an improvement
    summary = fixes.weekly_summary(now)
    assert summary.minutes_saved == pytest.approx(8.0) and summary.minutes_saved_runs == 1
    with pytest.raises(ValueError):
        repo.add(tracker.report(VerificationVerdict.IMPROVED, now, Baseline(), simulated=True))
    assert len(repo.list_recent()) == 3


def test_baseline_settings_are_validated_and_never_defaulted(settings) -> None:  # noqa: ANN001
    from app.config import load_settings
    from app.core.errors import ConfigError

    assert settings.manual_baseline_minutes is None and settings.manual_baseline_interactions is None
    assert settings.verification_window_s == 30
    s = load_settings({"UNSTUCK_BASELINE_MINUTES": "12.5", "UNSTUCK_BASELINE_INTERACTIONS": "8",
                       "UNSTUCK_VERIFY_WINDOW_S": "45"})
    assert s.manual_baseline_minutes == 12.5 and s.manual_baseline_interactions == 8 and s.verification_window_s == 45
    with pytest.raises(ConfigError):
        load_settings({"UNSTUCK_VERIFY_WINDOW_S": "3"})
    with pytest.raises(ConfigError):
        settings.with_preferences({"manual_baseline_minutes": -5})
    assert settings.with_preferences({"manual_baseline_minutes": 0}).manual_baseline_minutes is None


def test_legacy_verdict_values_still_load() -> None:
    assert VerificationVerdict("resolved") is VerificationVerdict.IMPROVED
    assert VerificationVerdict("no_change") is VerificationVerdict.UNRESOLVED
