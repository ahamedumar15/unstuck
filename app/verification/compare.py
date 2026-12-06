"""Compare a before-window with an after-window and reach an honest verdict.

Pure functions: no I/O, no clock. The rules (also in docs/VERIFICATION.md):

1. Each fix is judged on ONE primary measured problem (its *focus*): CPU, memory, disk or network.
2. INCONCLUSIVE when the primary metric is missing, has too few samples, varied too much to
   separate a real change from noise, or the problem wasn't present before the fix
   (e.g. "CPU fix" while the CPU was idle). Other measurements are shown for context only.
3. IMPROVED only when the primary metric improved by at least its minimum effect AND by more
   than the measurement noise (2 × the standard error of the difference of means).
4. UNRESOLVED otherwise: the problem remains or did not measurably improve.
5. An action that executed successfully is never, by itself, evidence of improvement.
"""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field

from app.core.models import VerificationVerdict
from app.diagnosis.rules import CPU_TRIGGER_AVG, DISK_TRIGGER_FREE_GB, DISK_TRIGGER_FREE_PCT, MEM_TRIGGER
from app.i18n import fmt_value, t
from app.verification.models import (
    Focus,
    MetricComparison,
    MetricWindow,
    Outcome,
    QualityLevel,
    Sample,
    SamplingQuality,
    mean,
    median,
    stdev,
)

# ---- minimum samples (before, after) per focus ----------------------------------------------------
MIN_SAMPLES: dict[Focus, tuple[int, int]] = {
    Focus.CPU: (5, 10),
    Focus.MEMORY: (5, 10),
    Focus.DISK: (1, 2),
    Focus.NETWORK: (1, 2),  # "were multiple measurements available?" → ≥2 checks after the fix
}
# Expected sampling interval of each focus's primary metric (monitoring intervals).
SAMPLE_INTERVAL_S: dict[Focus, float] = {Focus.CPU: 1.0, Focus.MEMORY: 1.0, Focus.DISK: 5.0, Focus.NETWORK: 10.0}

# ---- effect sizes and noise limits ----------------------------------------------------------------
# "Still a problem after improving" uses the diagnosis rules' own trigger thresholds.
CPU_MIN_EFFECT, CPU_NOISE_LIMIT, CPU_RELEVANT_AVG, CPU_STILL_HIGH = 10.0, 15.0, 50.0, CPU_TRIGGER_AVG
MEM_MIN_EFFECT, MEM_NOISE_LIMIT, MEM_RELEVANT_PCT, MEM_STILL_HIGH = 2.0, 6.0, 75.0, MEM_TRIGGER
MEM_RELEVANT_TARGET_SHARE = 0.10  # or one process held ≥10 % of RAM (e.g. a leak)
DISK_MIN_EFFECT_GB = 0.1
NET_LATENCY_MIN_MS, NET_LATENCY_MIN_FRACTION, NET_FAILURE_MIN_POINTS = 50.0, 0.3, 25.0
TARGET_BUSY_CPU = 10.0
# ``Context.execution_status`` of a "keep watching" re-check: no fix ran, so there is nothing to note about one.
RECHECK_STATUS = "recheck"


@dataclass(slots=True)
class Context:
    """What the comparison needs to know about the fix."""

    focus: Focus
    lang: str = "en"
    execution_status: str = "succeeded"
    target_name: str | None = None
    estimated_bytes: int | None = None


@dataclass(slots=True)
class Judgement:
    verdict: VerificationVerdict
    explanation: str
    reasons: list[str] = field(default_factory=list)
    comparisons: list[MetricComparison] = field(default_factory=list)


# ---- formatting -----------------------------------------------------------------------------------
def _num(v: float) -> str:
    return fmt_value(round(float(v), 1))


def fmt_gb(v: float) -> str:
    return f"{v:.2f}" if abs(v) < 10 else f"{v:.1f}"


def _text(value: float | None, unit: str, lang: str) -> str:
    if value is None:
        return t("val.none", lang)
    if unit == "%":
        return f"{_num(value)}%"
    if unit == "GB":
        return f"{fmt_gb(value)} GB"
    if unit == "MB":
        return f"{value:.0f} MB"
    if unit == "ms":
        return f"{value:.0f} ms"
    return _num(value)


def _delta_text(delta: float | None, unit: str, lang: str) -> str:
    if delta is None:
        return t("val.none", lang)
    sign = "+" if delta > 0 else ("−" if delta < 0 else "±")
    magnitude = abs(delta)
    if unit == "%":
        return f"{sign}{_num(magnitude)} {t('unit.points', lang)}"
    return sign + _text(magnitude, unit, lang)


def _comparison(key: str, label: str, unit: str, before: float | None, after: float | None, lang: str, *,
                before_count: int = 0, after_count: int = 0, lower_is_better: bool = True, primary: bool = False,
                outcome: Outcome = Outcome.INFO, min_change: float | None = None) -> MetricComparison:
    delta = (after - before) if before is not None and after is not None else None
    return MetricComparison(
        key=key, label=label, unit=unit, before=before, after=after, delta=delta,
        before_text=_text(before, unit, lang), after_text=_text(after, unit, lang),
        delta_text=_delta_text(delta, unit, lang), before_count=before_count, after_count=after_count,
        lower_is_better=lower_is_better, primary=primary, outcome=outcome, min_change=min_change,
    )


# ---- statistics -----------------------------------------------------------------------------------
@dataclass(slots=True)
class MeanTest:
    outcome: Outcome
    before: float | None
    after: float | None
    threshold: float | None = None  # smallest change treated as real
    noise: float | None = None  # 2 × standard error of the difference


def compare_means(before: list[Sample], after: list[Sample], *, min_before: int, min_after: int,
                  min_effect: float, noise_limit: float, lower_is_better: bool = True) -> MeanTest:
    b, a = mean(before), mean(after)
    if len(before) < min_before or len(after) < min_after:
        return MeanTest(Outcome.INSUFFICIENT, b, a)
    se = math.sqrt(stdev(before) ** 2 / len(before) + stdev(after) ** 2 / len(after))
    noise = 2 * se
    threshold = max(min_effect, noise)
    gain = (b - a) if lower_is_better else (a - b)
    if gain >= threshold:
        outcome = Outcome.IMPROVED  # larger than both the minimum effect and the noise
    elif noise > noise_limit:
        outcome = Outcome.NOISY  # can't separate a real change from fluctuation
    elif -gain >= threshold:
        outcome = Outcome.WORSE
    else:
        outcome = Outcome.NOT_IMPROVED
    return MeanTest(outcome, b, a, threshold, noise)


def sampling_quality(window: MetricWindow, focus: Focus, window_s: float) -> SamplingQuality:
    counts = {"cpu": len(window.cpu), "memory": len(window.memory), "disk": len(window.disk_free_gb),
              "network": len(window.network)}
    primary = {Focus.CPU: window.cpu, Focus.MEMORY: window.memory, Focus.DISK: window.disk_free_gb}.get(focus)
    times = [s.at for s in primary] if primary is not None else [s.at for s in window.network]
    covered = (max(times) - min(times)).total_seconds() if len(times) >= 2 else 0.0
    count = len(times)
    need = MIN_SAMPLES[focus][0 if window.phase == "before" else 1]
    expected = max(need, int(window_s / SAMPLE_INTERVAL_S[focus]))
    level = (QualityLevel.GOOD if count >= 0.8 * expected else
             QualityLevel.LIMITED if count >= need else QualityLevel.POOR)
    missing = [k for k, v in counts.items() if v == 0 and not (k == "network" and not window.network_checks_enabled)]
    if not window.network_checks_enabled:
        missing.append("network (checks off)")
    return SamplingQuality(level=level, window_s=window_s, covered_s=round(covered, 1), counts=counts,
                           missing=missing)


# ---- target process ----------------------------------------------------------------------------------
def _target_values(window: MetricWindow) -> tuple[bool | None, float | None, float | None]:
    """(running at the end of the window, peak memory MB while running, mean CPU % while listed)."""
    samples = window.target_samples
    if not samples:
        return None, None, None
    running = next((s.running for s in reversed(samples) if s.running is not None), None)
    mems = [s.memory_mb for s in samples if s.running and s.memory_mb is not None]
    cpus = [s.cpu_percent for s in samples if s.running and s.cpu_percent is not None]
    return running, (max(mems) if mems else None), (statistics.fmean(cpus) if cpus else None)


def _target_comparisons(before: MetricWindow, after: MetricWindow, ctx: Context,
                        include_memory: bool) -> list[MetricComparison]:
    name = ctx.target_name or (before.target.name if before.target else None)
    if not name or not before.target_samples:
        return []
    lang = ctx.lang
    run_b, mem_b, cpu_b = _target_values(before)
    run_a, mem_a, cpu_a = _target_values(after)
    running = _comparison("target_running", t("metric.target_running", lang, name=name), "", None, None, lang,
                          before_count=len(before.target_samples), after_count=len(after.target_samples))
    running = running.model_copy(update={
        "before": 1.0 if run_b else 0.0, "after": (1.0 if run_a else 0.0) if run_a is not None else None,
        "before_text": t("val.running" if run_b else "val.exited", lang),
        "after_text": t("val.none", lang) if run_a is None else t("val.running" if run_a else "val.exited", lang),
        "delta_text": t("val.none", lang),
    })
    rows = [running]
    if include_memory:
        after_mem = 0.0 if run_a is False else mem_a
        rows.append(_comparison("target_memory", t("metric.target_memory", lang, name=name), "MB", mem_b, after_mem,
                                lang, before_count=len(before.target_samples), after_count=len(after.target_samples)))
    if cpu_b is not None or cpu_a is not None:
        after_cpu = 0.0 if run_a is False else cpu_a
        rows.append(_comparison("target_cpu", t("metric.target_cpu", lang, name=name), "%", cpu_b, after_cpu, lang,
                                before_count=len(before.target_samples), after_count=len(after.target_samples)))
    return rows


def _target_notes(after: MetricWindow, ctx: Context, verdict: VerificationVerdict) -> list[str]:
    name = ctx.target_name or (after.target.name if after.target else None)
    if not name or not after.target_samples:
        return []
    running, _, cpu = _target_values(after)
    lang = ctx.lang
    notes: list[str] = []
    if running is False:
        notes.append(t("note.target_exited", lang, name=name))
        if verdict is VerificationVerdict.UNRESOLVED:
            notes.append(t("note.closed_no_effect", lang, name=name))
    elif running:
        if cpu is not None and cpu >= TARGET_BUSY_CPU:
            notes.append(t("note.target_busy", lang, name=name, cpu=round(cpu)))
        else:
            notes.append(t("note.target_running", lang, name=name))
        if verdict is VerificationVerdict.IMPROVED:
            notes.append(t("note.other_cause", lang, name=name))
    return notes


# ---- per focus ----------------------------------------------------------------------------------------
def _insufficient_detail(metric_label: str, before_n: int, after_n: int, focus: Focus, lang: str) -> str:
    need_b, need_a = MIN_SAMPLES[focus]
    parts = []
    if before_n < need_b:
        parts.append(t("exp.insufficient.detail", lang, metric=metric_label, phase=t("phase.before", lang),
                       got=before_n, need=need_b))
    if after_n < need_a:
        parts.append(t("exp.insufficient.detail", lang, metric=metric_label, phase=t("phase.after", lang),
                       got=after_n, need=need_a))
    return t("exp.insufficient", lang, detail="; ".join(parts))


def _verdict_for(outcome: Outcome) -> VerificationVerdict:
    if outcome is Outcome.IMPROVED:
        return VerificationVerdict.IMPROVED
    if outcome in (Outcome.NOT_IMPROVED, Outcome.WORSE):
        return VerificationVerdict.UNRESOLVED
    return VerificationVerdict.INCONCLUSIVE


def _judge_cpu(before: MetricWindow, after: MetricWindow, ctx: Context) -> Judgement:
    lang = ctx.lang
    need_b, need_a = MIN_SAMPLES[Focus.CPU]
    test = compare_means(before.cpu, after.cpu, min_before=need_b, min_after=need_a,
                         min_effect=CPU_MIN_EFFECT, noise_limit=CPU_NOISE_LIMIT)
    label = t("metric.cpu", lang)
    relevant = test.before is None or test.before >= CPU_RELEVANT_AVG
    outcome = test.outcome if relevant or test.outcome is Outcome.INSUFFICIENT else Outcome.INFO
    rows = [_comparison("cpu", label, "%", test.before, test.after, lang, before_count=len(before.cpu),
                        after_count=len(after.cpu), primary=True, outcome=outcome, min_change=test.threshold),
            _comparison("memory", t("metric.memory", lang), "%", mean(before.memory), mean(after.memory), lang,
                        before_count=len(before.memory), after_count=len(after.memory))]
    rows += _target_comparisons(before, after, ctx, include_memory=False)
    if test.outcome is Outcome.INSUFFICIENT:
        return Judgement(VerificationVerdict.INCONCLUSIVE,
                         _insufficient_detail(label, len(before.cpu), len(after.cpu), Focus.CPU, lang), [], rows)
    if not relevant:
        return Judgement(VerificationVerdict.INCONCLUSIVE, t("exp.cpu.not_relevant", lang, before=round(test.before)),
                         [], rows)
    if test.outcome is Outcome.NOISY:
        return Judgement(VerificationVerdict.INCONCLUSIVE,
                         t("exp.noisy", lang, metric=label, noise=round(test.noise or 0), unit=t("unit.points", lang)),
                         [], rows)
    verdict = _verdict_for(test.outcome)
    params = {"before": round(test.before), "after": round(test.after)}
    if verdict is VerificationVerdict.IMPROVED:
        text = t("exp.cpu.improved", lang, n=len(after.cpu), seconds=round(after.duration_s), **params)
        notes = [t("note.still_high_cpu", lang, after=params["after"])] if test.after >= CPU_STILL_HIGH else []
    else:
        text = t("exp.cpu.worse" if test.outcome is Outcome.WORSE else "exp.cpu.unresolved", lang, **params)
        notes = []
    return Judgement(verdict, text, notes + _target_notes(after, ctx, verdict), rows)


def _judge_memory(before: MetricWindow, after: MetricWindow, ctx: Context) -> Judgement:
    lang = ctx.lang
    need_b, need_a = MIN_SAMPLES[Focus.MEMORY]
    test = compare_means(before.memory, after.memory, min_before=need_b, min_after=need_a,
                         min_effect=MEM_MIN_EFFECT, noise_limit=MEM_NOISE_LIMIT)
    label = t("metric.memory", lang)
    _, target_mem, _ = _target_values(before)
    total_gb = before.memory_total_gb or after.memory_total_gb
    big_target = (target_mem is not None and total_gb is not None
                  and target_mem / 1024 >= MEM_RELEVANT_TARGET_SHARE * total_gb)
    relevant = test.before is None or test.before >= MEM_RELEVANT_PCT or big_target
    outcome = test.outcome if relevant or test.outcome is Outcome.INSUFFICIENT else Outcome.INFO
    used_b, used_a = mean(before.memory_used_gb), mean(after.memory_used_gb)
    rows = [_comparison("memory", label, "%", test.before, test.after, lang, before_count=len(before.memory),
                        after_count=len(after.memory), primary=True, outcome=outcome, min_change=test.threshold),
            _comparison("memory_gb", t("metric.memory_gb", lang), "GB", used_b, used_a, lang,
                        before_count=len(before.memory_used_gb), after_count=len(after.memory_used_gb))]
    rows += _target_comparisons(before, after, ctx, include_memory=True)
    rows.append(_comparison("cpu", t("metric.cpu", lang), "%", mean(before.cpu), mean(after.cpu), lang,
                            before_count=len(before.cpu), after_count=len(after.cpu)))
    if test.outcome is Outcome.INSUFFICIENT:
        return Judgement(VerificationVerdict.INCONCLUSIVE,
                         _insufficient_detail(label, len(before.memory), len(after.memory), Focus.MEMORY, lang), [],
                         rows)
    if not relevant:
        return Judgement(VerificationVerdict.INCONCLUSIVE,
                         t("exp.memory.not_relevant", lang, before=round(test.before)), [], rows)
    if test.outcome is Outcome.NOISY:
        return Judgement(VerificationVerdict.INCONCLUSIVE,
                         t("exp.noisy", lang, metric=label, noise=round(test.noise or 0), unit=t("unit.points", lang)),
                         [], rows)
    verdict = _verdict_for(test.outcome)
    params = {"before": round(test.before), "after": round(test.after)}
    if verdict is VerificationVerdict.IMPROVED:
        released = max(0.0, (used_b or 0.0) - (used_a or 0.0))
        text = t("exp.memory.improved", lang, gb=fmt_gb(released), **params)
        notes = [t("note.still_high_memory", lang, after=params["after"])] if test.after >= MEM_STILL_HIGH else []
    else:
        text = t("exp.memory.worse" if test.outcome is Outcome.WORSE else "exp.memory.unresolved", lang, **params)
        notes = []
    return Judgement(verdict, text, notes + _target_notes(after, ctx, verdict), rows)


def _judge_disk(before: MetricWindow, after: MetricWindow, ctx: Context) -> Judgement:
    lang = ctx.lang
    mount = before.disk_mount or after.disk_mount or "?"
    label = t("metric.disk_free", lang, mount=mount)
    # Free space is a level, not a fluctuating rate: compare the last reading before the fix with
    # the median after it. Earlier changes in the before window don't matter to this fix.
    b = before.disk_free_gb[-1].value if before.disk_free_gb else None
    a = median(after.disk_free_gb)
    need_b, need_a = MIN_SAMPLES[Focus.DISK]
    if before.disk_mount is None and not before.disk_free_gb:
        row = _comparison("disk_free", label, "GB", None, None, lang, lower_is_better=False, primary=True,
                          outcome=Outcome.INSUFFICIENT)
        return Judgement(VerificationVerdict.INCONCLUSIVE, t("exp.disk.no_drive", lang), [], [row])
    if len(before.disk_free_gb) < need_b or len(after.disk_free_gb) < need_a:
        row = _comparison("disk_free", label, "GB", b, a, lang, before_count=len(before.disk_free_gb),
                          after_count=len(after.disk_free_gb), lower_is_better=False, primary=True,
                          outcome=Outcome.INSUFFICIENT)
        return Judgement(VerificationVerdict.INCONCLUSIVE,
                         _insufficient_detail(label, len(before.disk_free_gb), len(after.disk_free_gb), Focus.DISK,
                                              lang), [], [row])
    # Disk readings are exact, but other apps write while we measure: the spread of the readings
    # after the fix is the noise. The space recovered must exceed it.
    spread = _spread(after.disk_free_gb)
    threshold = max(DISK_MIN_EFFECT_GB, spread)
    recovered = a - b
    if recovered >= threshold:
        outcome = Outcome.IMPROVED
    elif spread > DISK_MIN_EFFECT_GB * 5 and abs(recovered) < spread:
        outcome = Outcome.NOISY
    elif recovered <= -threshold:
        outcome = Outcome.WORSE
    else:
        outcome = Outcome.NOT_IMPROVED
    row = _comparison("disk_free", label, "GB", b, a, lang, before_count=len(before.disk_free_gb),
                      after_count=len(after.disk_free_gb), lower_is_better=False, primary=True, outcome=outcome,
                      min_change=threshold)
    params = {"mount": mount, "before": fmt_gb(b), "after": fmt_gb(a)}
    if outcome is Outcome.NOISY:
        return Judgement(VerificationVerdict.INCONCLUSIVE,
                         t("exp.noisy", lang, metric=label, noise=fmt_gb(spread), unit="GB"), [], [row])
    verdict = _verdict_for(outcome)
    notes: list[str] = []
    if ctx.estimated_bytes:
        notes.append(t("note.estimate", lang, estimate=fmt_gb(ctx.estimated_bytes / 1024**3),
                       recovered=fmt_gb(max(0.0, recovered))))
    if verdict is VerificationVerdict.IMPROVED:
        text = t("exp.disk.improved", lang, recovered=fmt_gb(recovered), **params)
        total = after.disk_total_gb or before.disk_total_gb
        if a < DISK_TRIGGER_FREE_GB or (total and a / total * 100 < DISK_TRIGGER_FREE_PCT):
            notes.append(t("note.still_low_disk", lang, after=fmt_gb(a)))
    else:
        text = t("exp.disk.worse" if outcome is Outcome.WORSE else "exp.disk.unresolved", lang, **params)
    return Judgement(verdict, text, notes, [row])


def _spread(samples: list[Sample]) -> float:
    values = [s.value for s in samples]
    return (max(values) - min(values)) if len(values) >= 2 else 0.0


def _judge_network(before: MetricWindow, after: MetricWindow, ctx: Context) -> Judgement:
    lang = ctx.lang
    nb, na = before.network, after.network

    def healthy(s) -> bool:  # noqa: ANN001
        return s.state == "online"

    def latency(samples) -> float | None:  # noqa: ANN001
        values = [s.latency_ms for s in samples if s.latency_ms is not None]
        return statistics.median(values) if values else None

    def failures(samples) -> float | None:  # noqa: ANN001
        values = [s.failure_percent for s in samples if s.failure_percent is not None]
        return statistics.fmean(values) if values else None

    lat_b, lat_a, fail_b, fail_a = latency(nb), latency(na), failures(nb), failures(na)
    share_b = 100.0 * sum(s.internet_ok for s in nb) / len(nb) if nb else None
    share_a = 100.0 * sum(s.internet_ok for s in na) / len(na) if na else None
    need_b, need_a = MIN_SAMPLES[Focus.NETWORK]
    enough = len(nb) >= need_b and len(na) >= need_a

    def rows(primary_outcome: Outcome) -> list[MetricComparison]:
        common = {"before_count": len(nb), "after_count": len(na)}
        return [
            _comparison("connectivity", t("metric.connectivity", lang), "%", share_b, share_a, lang,
                        lower_is_better=False, primary=True, outcome=primary_outcome, **common),
            _comparison("latency", t("metric.latency", lang), "ms", lat_b, lat_a, lang, **common),
            _comparison("failures", t("metric.failures", lang), "%", fail_b, fail_a, lang, **common),
        ]

    if not (before.network_checks_enabled and after.network_checks_enabled):
        return Judgement(VerificationVerdict.INCONCLUSIVE, t("exp.network.disabled", lang), [],
                         rows(Outcome.INSUFFICIENT))
    if not enough:
        return Judgement(VerificationVerdict.INCONCLUSIVE,
                         _insufficient_detail(t("metric.connectivity", lang), len(nb), len(na), Focus.NETWORK, lang),
                         [], rows(Outcome.INSUFFICIENT))
    # The before window looks back 60 s, so it can hold a failure that had already cleared on its own. Like the disk
    # judge, ask whether the problem was present just before the fix: the latest check must not be healthy.
    if healthy(max(nb, key=lambda s: s.at)):
        return Judgement(VerificationVerdict.INCONCLUSIVE, t("exp.network.not_relevant", lang), [], rows(Outcome.INFO))

    offline_after = sum(not s.internet_ok for s in na)
    if all(healthy(s) for s in na):
        outcome = Outcome.IMPROVED
    elif offline_after:
        outcome = Outcome.NOT_IMPROVED
    else:  # still reachable but degraded: did latency or failed attempts improve clearly?
        lat_gain = (lat_b - lat_a) if lat_b is not None and lat_a is not None else 0.0
        fail_gain = (fail_b - fail_a) if fail_b is not None and fail_a is not None else 0.0
        lat_needed = max(NET_LATENCY_MIN_MS, NET_LATENCY_MIN_FRACTION * (lat_b or 0.0))
        better_latency = lat_gain >= lat_needed and fail_gain > -10.0
        better_failures = fail_gain >= NET_FAILURE_MIN_POINTS and lat_gain > -lat_needed
        outcome = Outcome.IMPROVED if better_latency or better_failures else Outcome.NOT_IMPROVED
    verdict = _verdict_for(outcome)
    none = t("val.none", lang)
    fmt = {"before": f"{lat_b:.0f}" if lat_b is not None else none, "after": f"{lat_a:.0f}" if lat_a is not None else none,
           "fb": f"{fail_b:.0f}" if fail_b is not None else none, "fa": f"{fail_a:.0f}" if fail_a is not None else none,
           "n": len(na)}
    if verdict is VerificationVerdict.IMPROVED and any(not s.internet_ok for s in nb):
        text = t("exp.network.restored", lang, ok=sum(s.internet_ok for s in na), n=len(na),
                 bad_before=sum(not s.internet_ok for s in nb), n_before=len(nb))
    elif verdict is VerificationVerdict.IMPROVED:
        text = t("exp.network.improved", lang, **fmt)
    elif offline_after:
        text = t("exp.network.offline", lang, bad=offline_after, n=len(na))
    else:
        text = t("exp.network.unresolved", lang, **fmt)
    return Judgement(verdict, text, [], rows(outcome))


# ---- evidence helpers for the ticket re-check ------------------------------------------------------------
def _disk_low(window: MetricWindow) -> bool:
    """The last free-space reading is under the diagnosis trigger (absolute GB, or % of the drive)."""
    if not window.disk_free_gb:
        return False
    free = window.disk_free_gb[-1].value
    total = window.disk_total_gb
    return free < DISK_TRIGGER_FREE_GB or bool(total and free / total * 100 < DISK_TRIGGER_FREE_PCT)


def _network_bad(window: MetricWindow) -> bool:
    return window.network_checks_enabled and any(s.state != "online" for s in window.network)


def shows_problem(window: MetricWindow, focus: Focus) -> bool:
    """Does this window show the problem (so it can serve as a reference)? Needs the focus's minimum samples."""
    if _primary_samples(window, focus) < MIN_SAMPLES[focus][0]:
        return False
    if focus is Focus.CPU:
        return (mean(window.cpu) or 0.0) >= CPU_RELEVANT_AVG
    if focus is Focus.MEMORY:
        return (mean(window.memory) or 0.0) >= MEM_RELEVANT_PCT
    if focus is Focus.DISK:
        return _disk_low(window)
    return _network_bad(window)


def still_present(window: MetricWindow, focus: Focus) -> bool:
    """Is the problem still there in this (now) window? Uses the diagnosis rules' own trigger thresholds."""
    if focus is Focus.CPU:
        return bool(window.cpu) and (mean(window.cpu) or 0.0) >= CPU_STILL_HIGH
    if focus is Focus.MEMORY:
        return bool(window.memory) and (mean(window.memory) or 0.0) >= MEM_STILL_HIGH
    if focus is Focus.DISK:
        return _disk_low(window)
    return _network_bad(window)


def _primary_samples(window: MetricWindow, focus: Focus) -> int:
    return {Focus.CPU: len(window.cpu), Focus.MEMORY: len(window.memory),
            Focus.DISK: len(window.disk_free_gb), Focus.NETWORK: len(window.network)}[focus]


_JUDGES = {Focus.CPU: _judge_cpu, Focus.MEMORY: _judge_memory, Focus.DISK: _judge_disk, Focus.NETWORK: _judge_network}


def judge(before: MetricWindow, after: MetricWindow, ctx: Context) -> Judgement:
    """Reach a verdict for one fix. Never returns IMPROVED without measured improvement."""
    result = _JUDGES[ctx.focus](before, after, ctx)
    lang = ctx.lang
    notes = list(result.reasons)
    if ctx.execution_status == "succeeded" and result.verdict is not VerificationVerdict.IMPROVED:
        notes.append(t("note.executed_not_proof", lang))
    elif ctx.execution_status not in ("succeeded", "partial", RECHECK_STATUS):
        notes.append(t("note.execution_incomplete", lang, status=ctx.execution_status.replace("_", " ")))
    if before.quality and after.quality:
        notes.append(t("note.quality", lang, before=t(f"quality.{before.quality.level.value}", lang),
                       after=t(f"quality.{after.quality.level.value}", lang)))
    notes.append(t("note.attribution", lang))
    return Judgement(result.verdict, result.explanation, notes, result.comparisons)
