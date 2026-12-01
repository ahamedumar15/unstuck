"""Verification engine: before snapshot → (action) → after window → comparison → verdict.

- ``capture_before`` runs inside the executor immediately before an approved action. It uses
  the monitor's last seconds of 1 s CPU/memory samples (several samples, never one spike),
  the latest disk readings and connectivity checks, and reads the target process a few times.
- ``observe`` runs on a worker thread after the action (never on the UI thread). It waits for
  the observation window (default 30 s, configurable), skipping a short settle period right
  after the action, and extends the window a little if the primary metric has too few samples.
- ``record`` writes the result to the audit log and (for real data) to fix history.

Every measurement keeps its own timestamp. A successful execution is never treated as
evidence that the problem is solved: only the measurements decide the verdict.
"""

from __future__ import annotations

import logging
import os
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import PureWindowsPath
from typing import Any, Protocol

from app.actions.models import ActionPreview, ActionStatus, ExecutionResult
from app.core.models import AuditActor, NetworkReport, ProcessInfo, SystemSnapshot, VerificationVerdict, utc_now
from app.i18n import t
from app.verification.compare import MIN_SAMPLES, RECHECK_STATUS, Context, judge, sampling_quality, still_present
from app.verification.models import (
    Focus,
    MetricWindow,
    NetworkSample,
    RecheckResult,
    Sample,
    Target,
    TargetSample,
    TimelineEvent,
    VerificationResult,
    mean,
)

logger = logging.getLogger(__name__)

# Statuses after which something may have changed on the system, so verification runs.
VERIFIABLE = frozenset({ActionStatus.SUCCEEDED, ActionStatus.PARTIAL, ActionStatus.FAILED})
PROCESS_ACTIONS = frozenset({"close_app", "end_leaking_process"})


class VerificationCancelled(Exception):
    """The app is closing: the observation stopped early and no verdict is recorded."""


class MetricSource(Protocol):
    """Timestamped readings (``app.monitoring.store.MonitorStore`` implements this)."""

    is_simulated: bool

    def timeline(self, key: str, since: datetime, until: datetime | None = None) -> list[tuple[datetime, float]]: ...

    def disk_timeline(self, since: datetime, until: datetime | None = None) -> list[tuple[datetime, dict[str, float]]]: ...

    def network_timeline(self, since: datetime, until: datetime | None = None) -> list[NetworkReport]: ...

    def top_processes(self) -> list[ProcessInfo]: ...

    def snapshot(self) -> SystemSnapshot | None: ...


@dataclass(frozen=True, slots=True)
class VerificationConfig:
    window_s: float = 30.0  # observation window after the action
    settle_s: float = 3.0  # ignore samples right after the action (transient spikes while apps close)
    max_extension_s: float = 20.0  # wait at most this much longer for enough primary samples
    before_s: float = 15.0  # CPU/memory/disk history used as the before window
    before_network_s: float = 60.0  # connectivity checks run every 10 s: look further back
    poll_s: float = 1.0
    target_every_s: float = 3.0  # how often the target process is re-read during observation
    target_reads_before: int = 3
    progress_every_s: float = 1.0
    # Finish early once the improvement is decisive (≥ 2× the minimum real change, with the full
    # minimum number of samples). Unresolved or borderline results always wait for the full window.
    early_stop: bool = True
    early_factor: float = 2.0


def focus_for(action_id: str, category: str | None, before: MetricWindow | None = None) -> Focus | None:
    """The measured problem a fix is judged against (None: nothing to verify, e.g. a ticket)."""
    if action_id in ("clean_temp_files", "empty_recycle_bin"):
        return Focus.DISK
    if action_id == "flush_dns":
        return Focus.NETWORK
    if action_id == "end_leaking_process":
        return Focus.MEMORY
    if action_id == "close_app":
        if category == "high_memory":
            return Focus.MEMORY
        if category == "high_cpu":
            return Focus.CPU
        # Unknown category (e.g. started from Device Health): judge whichever was under pressure.
        if before is not None and (mean(before.memory) or 0) >= 75 > (mean(before.cpu) or 0):
            return Focus.MEMORY
        return Focus.CPU
    return None


class VerificationService:
    def __init__(
        self,
        source: Callable[[], MetricSource | None],
        ops: Callable[[bool], Any],
        *,
        config: Callable[[], VerificationConfig] = VerificationConfig,
        network_checks_enabled: Callable[[], bool] = lambda: True,
        audit=None,  # noqa: ANN001
        fixes=None,  # noqa: ANN001
        now: Callable[[], datetime] = utc_now,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        self._source = source
        self._ops = ops
        self._config = config
        self._network_enabled = network_checks_enabled
        self._audit = audit
        self._fixes = fixes
        self._now = now
        self._cancelled = threading.Event()
        self._sleep = sleep or (lambda seconds: self._cancelled.wait(seconds))

    @property
    def config(self) -> VerificationConfig:
        return self._config()

    def cancel(self) -> None:
        """Stop running observations (app shutdown). They raise VerificationCancelled."""
        self._cancelled.set()

    def _check_cancelled(self) -> None:
        if self._cancelled.is_set():
            raise VerificationCancelled("verification stopped because Unstuck is closing")

    # ------------------------------------------------------------------ before
    def capture_before(self, preview: ActionPreview) -> MetricWindow | None:
        """Called by the executor immediately before an approved action runs."""
        if focus_for(preview.action_id, preview.category) is None:
            return None
        source = self._source()
        if source is None:
            return None
        cfg = self.config
        target = _target_of(preview)
        target_samples: list[TargetSample] = []
        if target is not None:
            for i in range(max(1, cfg.target_reads_before)):
                if i:
                    self._sleep(0.2)
                target_samples.append(self._read_target(target, preview.simulated, source))
        end = self._now()
        return self._preview_window("before", source, end - timedelta(seconds=cfg.before_s), end, preview,
                                    network_since=end - timedelta(seconds=cfg.before_network_s),
                                    target=target, target_samples=target_samples)

    def current_snapshot(self) -> SystemSnapshot | None:
        """The monitor's latest snapshot (None without a source), e.g. to pick a drive for a reference."""
        source = self._source()
        return source.snapshot() if source is not None else None

    def capture_window(self, focus: Focus, since: datetime, until: datetime, *, disk_mount: str | None,
                       simulated: bool, phase: str = "reference") -> MetricWindow | None:
        """A window of the monitor's readings over [since, until] (None without a source). Used for the
        diagnosis-time reference a later re-check compares against; the mount is the caller's choice."""
        source = self._source()
        if source is None:
            return None
        return self._window(phase, source, since, until, mount=disk_mount, simulated=simulated)

    # ------------------------------------------------------------------ after
    def observe(
        self,
        preview: ActionPreview,
        result: ExecutionResult,
        before: MetricWindow | None,
        on_event: Callable[[TimelineEvent], None] = lambda event: None,
    ) -> VerificationResult:
        """Blocking: waits for the observation window. Run it on a worker thread.

        Without a before window (measurements unavailable) the verdict is INCONCLUSIVE."""
        cfg = self.config
        lang = preview.language
        source = self._source()
        executed_at = result.finished_at or self._now()
        if before is None:
            before = MetricWindow(phase="before", started_at=executed_at, ended_at=executed_at,
                                  network_checks_enabled=self._network_enabled(), target=_target_of(preview),
                                  simulated=preview.simulated)
        focus = focus_for(preview.action_id, preview.category, before) or Focus.CPU
        timeline = [
            TimelineEvent(at=before.ended_at, kind="before",
                          text=t("tl.before", lang, count=_primary_count(before, focus),
                                 seconds=round(before.duration_s))),
            TimelineEvent(at=executed_at, kind="executed",
                          text=t("tl.executed", lang, status=result.status.value.replace("_", " "))),
        ]
        for event in timeline:
            on_event(event)

        after_start = executed_at + timedelta(seconds=cfg.settle_s)
        end = executed_at + timedelta(seconds=cfg.window_s)
        target = before.target
        target_samples: list[TargetSample] = []
        ctx = Context(focus=focus, lang=lang, execution_status=result.status.value,
                      target_name=target.name if target else None,
                      estimated_bytes=preview.estimated_bytes if focus is Focus.DISK else None)

        def decisive() -> bool:
            """Is the improvement already clear beyond doubt? Then there is no need to wait longer."""
            if not cfg.early_stop or source is None:
                return False
            partial = self._preview_window("after", source, after_start, self._now(), preview, target=target,
                                           target_samples=list(target_samples))
            if _primary_count(partial, focus) < MIN_SAMPLES[focus][1]:
                return False
            verdict = judge(before, partial, ctx)
            if verdict.verdict is not VerificationVerdict.IMPROVED:
                return False
            primary = next((c for c in verdict.comparisons if c.primary), None)
            if focus in (Focus.DISK, Focus.NETWORK) or primary is None:
                return True  # exact disk readings / every connectivity check healthy
            return (primary.delta is not None and primary.min_change is not None
                    and abs(primary.delta) >= cfg.early_factor * primary.min_change)

        early = self._wait_until(end, cfg, target, preview.simulated, source, target_samples, executed_at, on_event,
                                 lang, decisive)
        if early:
            event = TimelineEvent(at=self._now(), kind="early",
                                  text=t("tl.early", lang,
                                         seconds=round((self._now() - executed_at).total_seconds())))
            timeline.append(event)
            on_event(event)

        def measure() -> MetricWindow:
            return self._preview_window("after", source, after_start, self._now(), preview, target=target,
                                        target_samples=target_samples)

        after = self._extend(measure(), measure, source, focus, cfg, lang, timeline, on_event)

        self._check_cancelled()
        after_event = TimelineEvent(at=after.ended_at, kind="after",
                                    text=t("tl.after", lang, count=_primary_count(after, focus),
                                           seconds=round(after.duration_s)))
        timeline.append(after_event)
        on_event(after_event)

        before = before.model_copy(update={"quality": sampling_quality(before, focus, cfg.before_s)})
        observed_s = max(1.0, (after.ended_at - after.started_at).total_seconds()) if early \
            else cfg.window_s - cfg.settle_s
        after = after.model_copy(update={"quality": sampling_quality(after, focus, observed_s)})
        judgement = judge(before, after, ctx)
        english = None
        if lang != "en":  # same rules, rendered in English for IT tickets (no translation)
            english = judge(before, after, Context(focus=ctx.focus, lang="en", execution_status=ctx.execution_status,
                                                   target_name=ctx.target_name, estimated_bytes=ctx.estimated_bytes))
        verified_at = self._now()
        verdict_event = TimelineEvent(at=verified_at, kind="verdict",
                                      text=t("tl.verdict", lang, verdict=t(f"verdict.{judgement.verdict.value}", lang)))
        timeline.append(verdict_event)
        on_event(verdict_event)
        return VerificationResult(
            verdict=judgement.verdict, focus=focus, explanation=judgement.explanation, reasons=judgement.reasons,
            comparisons=judgement.comparisons, explanation_en=english.explanation if english else None,
            comparisons_en=english.comparisons if english else [], timeline=timeline, before=before, after=after,
            action_id=preview.action_id, action_title=preview.title, category=preview.category,
            execution_status=result.status.value, executed_started_at=result.started_at,
            executed_finished_at=executed_at, window_s=cfg.window_s, settle_s=cfg.settle_s,
            simulated=preview.simulated, language=lang, session_id=preview.session_id,
            history_id=result.history_id, verified_at=verified_at,
        )

    def _extend(self, after: MetricWindow, measure: Callable[[], MetricWindow], source: MetricSource | None,
                focus: Focus, cfg: VerificationConfig, lang: str, timeline: list[TimelineEvent],
                on_event: Callable[[TimelineEvent], None]) -> MetricWindow:
        """Wait a little longer (up to ``max_extension_s``) when the primary metric has too few samples."""
        need = MIN_SAMPLES[focus][1]
        if source is not None and _primary_count(after, focus) < need and cfg.max_extension_s > 0:
            extended = TimelineEvent(at=self._now(), kind="extended",
                                     text=t("tl.extended", lang, seconds=round(cfg.max_extension_s)))
            timeline.append(extended)
            on_event(extended)
            limit = self._now() + timedelta(seconds=cfg.max_extension_s)
            while self._now() < limit and _primary_count(after, focus) < need:
                self._check_cancelled()
                self._sleep(cfg.poll_s)
                after = measure()
        return after

    def _wait_until(self, end: datetime, cfg: VerificationConfig, target: Target | None, simulated: bool,
                    source: MetricSource | None, target_samples: list[TargetSample], executed_at: datetime,
                    on_event: Callable[[TimelineEvent], None], lang: str,
                    decisive: Callable[[], bool] = lambda: False) -> bool:
        """Wait for the observation window. Returns True if it finished early (decisive improvement)."""
        next_target = self._now()
        next_progress = self._now() + timedelta(seconds=cfg.progress_every_s)
        while (now := self._now()) < end:
            self._check_cancelled()
            if target is not None and source is not None and now >= next_target:
                target_samples.append(self._read_target(target, simulated, source))
                next_target = now + timedelta(seconds=cfg.target_every_s)
            if now >= next_progress:
                elapsed = min(cfg.window_s, (now - executed_at).total_seconds())
                on_event(TimelineEvent(at=now, kind="observing",
                                       text=t("tl.observing", lang, elapsed=round(elapsed), seconds=round(cfg.window_s))))
                next_progress = now + timedelta(seconds=cfg.progress_every_s)
                if decisive():
                    self._final_target(target, simulated, source, target_samples)
                    return True
            self._sleep(max(0.01, min(cfg.poll_s, (end - now).total_seconds())))
        self._final_target(target, simulated, source, target_samples)
        return False

    def _final_target(self, target: Target | None, simulated: bool, source: MetricSource | None,
                      target_samples: list[TargetSample]) -> None:
        if target is not None and source is not None:
            target_samples.append(self._read_target(target, simulated, source))  # final state

    # ------------------------------------------------------------------ helpers
    def _preview_window(self, phase: str, source: MetricSource | None, since: datetime, until: datetime,
                        preview: ActionPreview, *, network_since: datetime | None = None,
                        target: Target | None = None, target_samples: list[TargetSample] | None = None) -> MetricWindow:
        """A window for a fix: the drive is the one the fix acts on."""
        mount = _disk_mount(preview, source, until) if source is not None else None
        return self._window(phase, source, since, until, mount=mount, simulated=preview.simulated,
                            network_since=network_since, target=target, target_samples=target_samples)

    def _window(self, phase: str, source: MetricSource | None, since: datetime, until: datetime, *,
                mount: str | None, simulated: bool, network_since: datetime | None = None,
                target: Target | None = None, target_samples: list[TargetSample] | None = None) -> MetricWindow:
        enabled = self._network_enabled()
        if source is None:
            return MetricWindow(phase=phase, started_at=since, ended_at=until, network_checks_enabled=enabled,
                                target=target, target_samples=list(target_samples or []), simulated=simulated)

        def series(key: str) -> list[Sample]:
            return [Sample(at=at, value=v) for at, v in source.timeline(key, since, until)]

        disk = [Sample(at=at, value=d[mount]) for at, d in source.disk_timeline(since, until)
                if mount is not None and mount in d]
        reports = source.network_timeline(network_since or since, until)
        snapshot = source.snapshot()
        disk_total = next((d.total_gb for d in (snapshot.disks if snapshot else []) if d.mount == mount), None)
        return MetricWindow(
            phase=phase, started_at=since, ended_at=until, cpu=series("cpu_percent"), memory=series("memory_percent"),
            memory_used_gb=series("memory_used_gb"),
            memory_total_gb=snapshot.memory.total_gb if snapshot is not None else None,
            disk_mount=mount, disk_total_gb=disk_total, disk_free_gb=disk,
            network=[NetworkSample(at=r.checked_at, state=r.state.value, internet_ok=r.internet_ok,
                                   latency_ms=r.latency_ms, failure_percent=r.connection_loss_percent,
                                   attempts=r.attempts) for r in reports if r.checked_at is not None],
            network_checks_enabled=enabled, target=target, target_samples=list(target_samples or []),
            simulated=simulated,
        )

    def _read_target(self, target: Target, simulated: bool, source: MetricSource) -> TargetSample:
        at = self._now()
        try:
            ops = self._ops(simulated)
            identity = ops.identity(target.pid)
            running = (identity is not None and identity.name.lower() == target.name.lower()
                       and (target.create_time is None or abs(identity.create_time - target.create_time) < 0.01))
            memory = ops.process_memory_mb(target.pid) if running else None
        except Exception:  # unreadable target: record what we know, never fail the verification
            logger.debug("Could not read the target process", exc_info=True)
            return TargetSample(at=at, running=None, memory_mb=None)
        cpu = None
        if running:
            cpu = next((p.cpu_percent for p in source.top_processes()
                        if p.pid == target.pid and p.name.lower() == target.name.lower()), None)
        return TargetSample(at=at, running=running, memory_mb=memory, cpu_percent=cpu)

    # ------------------------------------------------------------------ re-check
    def observe_recheck(self, reference: MetricWindow, focus: Focus, *, lang: str = "en",
                        on_event: Callable[[TimelineEvent], None] = lambda event: None) -> RecheckResult:
        """Blocking ("keep watching"): measure the NOW window and judge it against the diagnosis-time
        ``reference``. Run it on a worker thread. No settle period (nothing was just changed), the same
        extension rule as ``observe``, never an early stop. Raises VerificationCancelled on shutdown."""
        cfg = self.config
        source = self._source()
        started_at = self._now()
        end = started_at + timedelta(seconds=cfg.window_s)
        simulated, mount = reference.simulated, reference.disk_mount
        timeline: list[TimelineEvent] = []
        samples: list[TargetSample] = []  # no target process in a re-check

        def measure() -> MetricWindow:
            return self._window("after", source, started_at, self._now(), mount=mount, simulated=simulated)

        if source is not None:  # without measurements there is nothing to wait for
            self._wait_until(end, cfg, None, simulated, source, samples, started_at, on_event, lang)
        after = self._extend(measure(), measure, source, focus, cfg, lang, timeline, on_event)
        self._check_cancelled()
        after_event = TimelineEvent(at=after.ended_at, kind="after",
                                    text=t("tl.after", lang, count=_primary_count(after, focus),
                                           seconds=round(after.duration_s)))
        on_event(after_event)

        before = reference.model_copy(update={"phase": "before"})
        before = before.model_copy(update={"quality": sampling_quality(before, focus,
                                                                        max(1.0, reference.duration_s))})
        after = after.model_copy(update={"quality": sampling_quality(after, focus, cfg.window_s)})
        judgement = judge(before, after, Context(focus=focus, lang=lang, execution_status=RECHECK_STATUS))
        finished_at = self._now()
        on_event(TimelineEvent(at=finished_at, kind="verdict",
                               text=t("tl.verdict", lang, verdict=t(f"verdict.{judgement.verdict.value}", lang))))
        return RecheckResult(verdict=judgement.verdict, still_present=still_present(after, focus),
                             explanation=judgement.explanation, reasons=judgement.reasons,
                             comparisons=judgement.comparisons, started_at=started_at, finished_at=finished_at)

    # ------------------------------------------------------------------ recording
    def observe_and_record(self, preview: ActionPreview, result: ExecutionResult,
                           on_event: Callable[[TimelineEvent], None] = lambda event: None) -> VerificationResult:
        verification = self.observe(preview, result, result.before, on_event)
        self.record(verification)
        return verification

    def record(self, result: VerificationResult) -> None:
        """Audit every verification; store before/after and the verdict with the fix (real data only)."""
        if self._audit is not None:
            self._audit.append(
                "verification.completed",
                f"Verification of {result.action_title}: {result.verdict.value}",
                actor=AuditActor.SYSTEM, session_id=result.session_id, details=result.summary_dict(),
            )
        if self._fixes is not None and result.history_id is not None and not result.simulated:
            try:
                self._fixes.record_verification(
                    result.history_id, verdict=result.verdict,
                    before_json=result.before.model_dump_json(),
                    after_json=result.after.model_dump_json() if result.after else None,
                    verification_json=result.model_dump_json(exclude={"before", "after"}),
                    verified_at=result.verified_at,
                )
            except Exception:  # a storage failure must not hide the verdict from the user
                logger.exception("Could not store the verification result")

    def record_not_run(self, preview: ActionPreview, result: ExecutionResult, reason: str) -> None:
        if self._audit is not None:
            self._audit.append("verification.skipped", f"Not verified: {preview.title} ({reason})",
                               actor=AuditActor.SYSTEM, session_id=preview.session_id,
                               details={"action_id": preview.action_id, "status": result.status.value,
                                        "reason": reason, "verdict": VerificationVerdict.NOT_RUN.value})


def _target_of(preview: ActionPreview) -> Target | None:
    if preview.action_id not in PROCESS_ACTIONS:
        return None
    pid, name = preview.target.get("pid"), preview.target.get("name")
    if not isinstance(pid, int) or not name:
        return None
    return Target(pid=pid, name=str(name), create_time=preview.target.get("create_time"))


def _disk_mount(preview: ActionPreview, source: MetricSource, until: datetime) -> str | None:
    """The drive a disk fix acted on: the temp folder's drive, otherwise the Windows drive."""
    if preview.action_id not in ("clean_temp_files", "empty_recycle_bin"):
        return None
    roots = preview.target.get("roots") or []
    drive = PureWindowsPath(roots[0]).drive if roots else (os.environ.get("SystemDrive") or "C:")
    readings = source.disk_timeline(until - timedelta(minutes=10), None)
    mounts = list(readings[-1][1]) if readings else []
    for mount in mounts:
        if mount.upper().startswith(drive.upper()):
            return mount
    return mounts[0] if len(mounts) == 1 else None


def _primary_count(window: MetricWindow, focus: Focus) -> int:
    return {Focus.CPU: len(window.cpu), Focus.MEMORY: len(window.memory),
            Focus.DISK: len(window.disk_free_gb), Focus.NETWORK: len(window.network)}[focus]
