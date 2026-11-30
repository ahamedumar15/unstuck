"""Deterministic diagnostic rules.

Every rule reads only the EvidenceSnapshot (plus, for disk, the size of old files in the
temp folder) and returns a RuleFinding with evidence, severity, confidence, a *possible*
contributing factor and an optional registry action. Thresholds are listed in
docs/DIAGNOSIS.md. Rules never claim a proven cause.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from app.actions.registry import ActionId, is_protected_process
from app.core.models import EvidenceKind, EvidenceSnapshot, NetworkState, ProcessInfo
from app.diagnosis.confidence import rule_confidence, strength
from app.diagnosis.intent import IntentResult
from app.diagnosis.schema import EvidenceFact, IssueCategory, ParamValue, RuleFinding, Severity
from app.diagnosis.temp_scan import TempScanResult
from app.i18n import t

# ---- thresholds -----------------------------------------------------------------------------
MEM_TRIGGER, MEM_MEDIUM, MEM_HIGH, MEM_CEILING = 85.0, 90.0, 95.0, 97.0
MEM_LOW_AVAILABLE_GB, MEM_CRITICAL_AVAILABLE_GB = 1.0, 0.5
MEM_BIG_PROCESS_MB = 300.0
MEM_CLOSE_SHARE = 0.15  # a single app must hold ≥15 % of RAM before closing it is suggested
MEM_DOMINANT_RATIO = 2.0  # a process this many times bigger than the growing one is the likelier cause
GROWTH_FAST_MB_PER_MIN = 60.0

CPU_TRIGGER_AVG, CPU_SUSTAINED_FRACTION, CPU_ALWAYS_AVG = 75.0, 0.5, 85.0
CPU_MEDIUM, CPU_HIGH, CPU_CEILING = 85.0, 95.0, 100.0
CPU_SPIKE_MAX = 90.0
CPU_NOTABLE_PROCESS, CPU_CLOSE_PROCESS = 10.0, 25.0

DISK_TRIGGER_FREE_PCT, DISK_TRIGGER_FREE_GB = 15.0, 10.0
DISK_MEDIUM_FREE_PCT, DISK_MEDIUM_FREE_GB = 10.0, 6.0
DISK_HIGH_FREE_PCT, DISK_HIGH_FREE_GB = 5.0, 3.0
TEMP_WORTH_CLEANING_GB = 0.5

NET_SEVERE_LATENCY_MS, NET_SEVERE_LOSS = 600.0, 75.0
LOCAL_LOAD_CPU, LOCAL_LOAD_MEMORY = 85.0, 92.0


@dataclass(slots=True)
class RuleContext:
    lang: str
    intents: IntentResult
    temp_scan: Callable[[], TempScanResult | None] = lambda: None
    recycle_bin: Callable[[], tuple[int, int] | None] = lambda: None  # (items, bytes)
    own_pids: frozenset[int] = frozenset()


@dataclass(slots=True)
class _Facts:
    """Builds EvidenceFacts with stable IDs (prefix + counter) rendered in the user's language."""

    lang: str
    prefix: str
    items: list[EvidenceFact] = field(default_factory=list)

    def add(self, kind: EvidenceKind, key: str, subject: str | None = None, **params: ParamValue) -> EvidenceFact:
        fact = EvidenceFact(
            id=f"{self.prefix}{len(self.items) + 1}", kind=kind, key=key, params=dict(params), subject=subject,
            text=t(key, self.lang, **{"name": subject or "", **params}),
        )
        self.items.append(fact)
        return fact

    def observed(self, key: str, subject: str | None = None, **params: ParamValue) -> EvidenceFact:
        return self.add(EvidenceKind.OBSERVED, key, subject, **params)

    def assumption(self, key: str, **params: ParamValue) -> EvidenceFact:
        return self.add(EvidenceKind.ASSUMPTION, key, None, **params)


def data_problems(ev: EvidenceSnapshot) -> int:
    return len(ev.errors) + (1 if ev.restricted_process_count > 0 else 0)


def _finding(
    rule_id: str, category: IssueCategory, ev: EvidenceSnapshot, ctx: RuleContext, facts: _Facts, *,
    severity: Severity, strength_value: float, corroborating: int,
    factor_key: str, factor_params: dict[str, ParamValue], action_id: ActionId | None,
    action_params: dict[str, ParamValue] | None = None, ruled_out: list[str] | None = None,
    limitations: list[str] | None = None,
) -> RuleFinding:
    confidence, basis = rule_confidence(
        strength_value=strength_value, sampling_s=ev.sampling_duration_s,
        intent_match=category in ctx.intents.categories, corroborating=corroborating,
        data_problems=data_problems(ev),
    )
    return RuleFinding(
        rule_id=rule_id, category=category, triggered=True, severity=severity,
        confidence=confidence, confidence_basis=basis, evidence=facts.items,
        contributing_factor=t(factor_key, ctx.lang, **factor_params), contributing_factor_key=factor_key,
        factor_params=factor_params, ruled_out=ruled_out or [], limitations=limitations or [],
        recommended_action_id=(action_id or ActionId.CREATE_IT_TICKET).value,
        action_params=action_params or {},
    )


def _not_triggered(rule_id: str, category: IssueCategory, facts: _Facts, ruled_out: list[str],
                   limitations: list[str] | None = None) -> RuleFinding:
    return RuleFinding(rule_id=rule_id, category=category, triggered=False, severity=Severity.NONE,
                       confidence=0.0, evidence=facts.items, ruled_out=ruled_out, limitations=limitations or [])


def _closable(proc: ProcessInfo | None, ctx: RuleContext) -> bool:
    return proc is not None and not is_protected_process(proc.name, proc.pid, ctx.own_pids)


# ---- A. memory -------------------------------------------------------------------------------
def memory_rule(ev: EvidenceSnapshot, ctx: RuleContext) -> RuleFinding:
    m = ev.memory
    facts = _Facts(ctx.lang, "MEM")
    pct, avail = round(m.percent), round(m.available_gb, 1)
    facts.observed("ev.memory_usage", pct=pct, used=round(m.used_gb, 1), total=round(m.total_gb, 1), avail=avail)
    low_available = m.total_gb >= 4 and m.available_gb < MEM_LOW_AVAILABLE_GB
    pressure = m.percent >= MEM_TRIGGER or low_available
    growth = ev.memory_growth
    if not pressure and not growth:
        return _not_triggered("memory", IssueCategory.HIGH_MEMORY, facts,
                              [t("ro.memory_ok", ctx.lang, pct=pct, avail=avail)])

    if m.percent >= MEM_HIGH or (m.total_gb >= 4 and m.available_gb < MEM_CRITICAL_AVAILABLE_GB):
        severity = Severity.HIGH
    elif m.percent >= MEM_MEDIUM:
        severity = Severity.MEDIUM
    else:
        severity = Severity.LOW
    if growth and growth[0].rate_mb_per_min >= GROWTH_FAST_MB_PER_MIN and severity is Severity.LOW:
        severity = Severity.MEDIUM

    for g in growth[:2]:
        facts.observed("ev.memory_growth", g.label, start=round(g.start_mb), current=round(g.current_mb),
                       minutes=round(g.observed_seconds / 60, 1), rate=round(g.rate_mb_per_min))
    total_mb = max(1.0, m.total_gb * 1024)
    big = [p for p in ev.top_memory_processes if p.memory_mb >= MEM_BIG_PROCESS_MB][:3]
    for p in big:
        facts.observed("ev.memory_top_process", p.label, mb=round(p.memory_mb), share=round(p.memory_mb / total_mb * 100))
    if pressure:
        facts.assumption("ev.memory_pressure_assumption")

    candidate: ProcessInfo | None = None
    top = big[0] if big and big[0].memory_mb / total_mb >= MEM_CLOSE_SHARE else None
    # A process still in its first minute (a fast leak) has no growth history yet, so a small steady grower
    # must not hide a process that holds far more memory.
    dominated = bool(growth and top and top.pid != growth[0].pid
                     and top.memory_mb >= MEM_DOMINANT_RATIO * growth[0].current_mb)
    leak = bool(growth) and not dominated
    if leak:
        g = growth[0]
        factor_key, factor_params = "factor.memory_growth", {"name": g.label}
        candidate = next((p for p in ev.top_memory_processes if p.pid == g.pid), None) or ProcessInfo(
            pid=g.pid, name=g.name, cpu_percent=0.0, memory_mb=g.current_mb, detail=g.detail)
    elif top:
        factor_key, factor_params = "factor.memory_process", {"name": top.label}
        candidate = top
    else:
        factor_key, factor_params = "factor.memory_general", {}

    action, params = None, {}
    if _closable(candidate, ctx):
        # A steadily growing process gets the leak action (graceful first, forced end only
        # after a separate approval); a merely large app gets a graceful close.
        action = ActionId.END_LEAKING_PROCESS if leak else ActionId.CLOSE_APP
        params = {"pid": candidate.pid, "name": candidate.name}

    strength_value = max(
        strength(m.percent, MEM_TRIGGER, MEM_CEILING),
        strength(MEM_LOW_AVAILABLE_GB - m.available_gb, 0.0, MEM_LOW_AVAILABLE_GB) if low_available else 0.0,
        strength(growth[0].rate_mb_per_min, 5.0, 120.0) if growth else 0.0,
    )
    return _finding("memory", IssueCategory.HIGH_MEMORY, ev, ctx, facts, severity=severity,
                    strength_value=strength_value, corroborating=len(growth[:2]) + len(big),
                    factor_key=factor_key, factor_params=factor_params, action_id=action, action_params=params)


# ---- B. CPU ------------------------------------------------------------------------------------
def cpu_rule(ev: EvidenceSnapshot, ctx: RuleContext) -> RuleFinding:
    facts = _Facts(ctx.lang, "CPU")
    avg, peak, high = ev.cpu_percent_avg, ev.cpu_percent_max, ev.cpu_high_fraction
    facts.observed("ev.cpu_usage", avg=round(avg), max=round(peak), seconds=round(ev.sampling_duration_s),
                   high=round(high * 100))
    sustained = (avg >= CPU_TRIGGER_AVG and high >= CPU_SUSTAINED_FRACTION) or avg >= CPU_ALWAYS_AVG
    if not sustained:
        key = "ro.cpu_spike" if peak >= CPU_SPIKE_MAX else "ro.cpu_ok"
        return _not_triggered("cpu", IssueCategory.HIGH_CPU, facts,
                              [t(key, ctx.lang, avg=round(avg), max=round(peak))])

    severity = Severity.HIGH if avg >= CPU_HIGH else Severity.MEDIUM if avg >= CPU_MEDIUM else Severity.LOW
    notable = [p for p in ev.top_cpu_processes if p.cpu_percent >= CPU_NOTABLE_PROCESS][:3]
    for p in notable:
        facts.observed("ev.cpu_top_process", p.label, pct=round(p.cpu_percent))
    facts.assumption("ev.cpu_load_assumption")

    action, params = None, {}
    if notable and notable[0].cpu_percent >= CPU_CLOSE_PROCESS:
        factor_key, factor_params = "factor.cpu_process", {"name": notable[0].label}
        if _closable(notable[0], ctx):
            action, params = ActionId.CLOSE_APP, {"pid": notable[0].pid, "name": notable[0].name}
    else:
        factor_key, factor_params = "factor.cpu_general", {}
    return _finding("cpu", IssueCategory.HIGH_CPU, ev, ctx, facts, severity=severity,
                    strength_value=strength(avg, CPU_TRIGGER_AVG, CPU_CEILING), corroborating=len(notable),
                    factor_key=factor_key, factor_params=factor_params, action_id=action, action_params=params)


# ---- C. disk -----------------------------------------------------------------------------------
def system_disk(ev: EvidenceSnapshot):  # noqa: ANN201
    for disk in ev.disks:
        if disk.mount.upper().startswith("C:"):
            return disk
    return ev.disks[0] if ev.disks else None


def disk_rule(ev: EvidenceSnapshot, ctx: RuleContext) -> RuleFinding:
    facts = _Facts(ctx.lang, "DSK")
    disk = system_disk(ev)
    if disk is None:
        return _not_triggered("disk", IssueCategory.LOW_DISK, facts, [])
    free_gb = round(disk.available_gb, 1)
    free_pct = 100.0 - disk.percent
    facts.observed("ev.disk_free", mount=disk.mount, free=free_gb, total=round(disk.total_gb), pct=round(disk.percent))
    if free_pct >= DISK_TRIGGER_FREE_PCT and disk.available_gb >= DISK_TRIGGER_FREE_GB:
        return _not_triggered("disk", IssueCategory.LOW_DISK, facts,
                              [t("ro.disk_ok", ctx.lang, mount=disk.mount, free=free_gb)])

    if free_pct < DISK_HIGH_FREE_PCT or disk.available_gb < DISK_HIGH_FREE_GB:
        severity = Severity.HIGH
    elif free_pct < DISK_MEDIUM_FREE_PCT or disk.available_gb < DISK_MEDIUM_FREE_GB:
        severity = Severity.MEDIUM
    else:
        severity = Severity.LOW
    facts.assumption("ev.disk_assumption")

    action, params, corroborating = None, {}, 0
    scan = ctx.temp_scan()
    if scan is not None:
        gb = round(scan.reclaimable_gb, 1)
        if scan.reclaimable_gb >= TEMP_WORTH_CLEANING_GB:
            facts.observed("ev.temp_reclaimable", gb=gb, days=scan.older_than_days)
            action, params, corroborating = ActionId.CLEAN_TEMP_FILES, {"older_than_days": scan.older_than_days}, 1
        else:
            facts.observed("ev.temp_small", gb=gb)
    if action is None:
        bin_info = ctx.recycle_bin()
        if bin_info is not None and bin_info[1] / 1024**3 >= TEMP_WORTH_CLEANING_GB:
            facts.observed("ev.recycle_bin", items=bin_info[0], gb=round(bin_info[1] / 1024**3, 1))
            action, corroborating = ActionId.EMPTY_RECYCLE_BIN, corroborating + 1
    return _finding("disk", IssueCategory.LOW_DISK, ev, ctx, facts, severity=severity,
                    strength_value=strength(disk.percent, 100 - DISK_TRIGGER_FREE_PCT, 99.0),
                    corroborating=corroborating, factor_key="factor.disk_low", factor_params={"mount": disk.mount},
                    action_id=action, action_params=params, limitations=[t("lim.temp_only", ctx.lang)])


# ---- D. network ----------------------------------------------------------------------------------
def local_load_high(ev: EvidenceSnapshot) -> bool:
    return ev.cpu_percent_avg >= LOCAL_LOAD_CPU or ev.memory.percent >= LOCAL_LOAD_MEMORY


def network_rule(ev: EvidenceSnapshot, ctx: RuleContext) -> RuleFinding:
    facts = _Facts(ctx.lang, "NET")
    report = ev.network
    lang = ctx.lang
    if report is None or report.state is NetworkState.CHECKING:
        return _not_triggered("network", IssueCategory.NETWORK, facts, [], [t("lim.network_unchecked", lang)])
    if report.state is NetworkState.CHECKS_DISABLED:
        return _not_triggered("network", IssueCategory.NETWORK, facts, [], [t("lim.network_disabled", lang)])

    latency = round(report.latency_ms) if report.latency_ms is not None else 0
    loss = round(report.connection_loss_percent or 0)
    local_high = local_load_high(ev)
    for iface in report.interfaces:
        if not iface.is_virtual and (iface.errors or iface.drops):
            # adapter names are not process names: a plain parameter, never anonymised
            facts.observed("ev.net_iface_errors", None, name=iface.name, errors=iface.errors, drops=iface.drops)

    if report.state in (NetworkState.ONLINE, NetworkState.ENDPOINT_UNREACHABLE):
        if report.state is NetworkState.ONLINE:
            facts.observed("ev.net_online", latency=latency, loss=loss)
            ruled = [t("ro.net_ok", lang, latency=latency, loss=loss)]
        else:
            ruled = [t("ro.net_endpoint", lang)]
        if local_high:
            ruled.append(t("ro.network_ok_for_local", lang))
        return _not_triggered("network", IssueCategory.NETWORK, facts, ruled)

    action: ActionId | None = None
    if report.state is NetworkState.NO_NETWORK:
        facts.observed("ev.net_no_network")
        severity, factor_key, strength_value = Severity.HIGH, "factor.net_no_network", 1.0
    elif report.state is NetworkState.NO_INTERNET:
        facts.observed("ev.net_no_internet")
        severity, factor_key, strength_value = Severity.HIGH, "factor.net_no_internet", 1.0
    elif report.state is NetworkState.DNS_FAILURE:
        host = (report.endpoint or "").rsplit(":", 1)[0] or "the test host"
        facts.observed("ev.net_dns", host=host)
        severity, factor_key, strength_value, action = Severity.MEDIUM, "factor.net_dns", 0.7, ActionId.FLUSH_DNS
    else:  # DEGRADED
        facts.observed("ev.net_degraded", latency=latency, loss=loss)
        severe = latency >= NET_SEVERE_LATENCY_MS or loss >= NET_SEVERE_LOSS
        severity = Severity.HIGH if severe else Severity.MEDIUM
        factor_key = "factor.net_degraded"
        strength_value = max(strength(latency, 300.0, 1000.0), strength(loss, 50.0, 100.0))

    ruled, limitations = [], []
    if local_high:
        facts.assumption("ev.local_load_assumption")
        limitations.append(t("lim.both_network_and_local", lang))
    else:
        ruled.append(t("ro.local_ok_for_network", lang))
    return _finding("network", IssueCategory.NETWORK, ev, ctx, facts, severity=severity,
                    strength_value=strength_value, corroborating=len(facts.items) - 1,
                    factor_key=factor_key, factor_params={}, action_id=action,
                    ruled_out=ruled, limitations=limitations)


RULES: tuple[Callable[[EvidenceSnapshot, RuleContext], RuleFinding], ...] = (
    memory_rule, cpu_rule, disk_rule, network_rule,
)


def run_rules(ev: EvidenceSnapshot, ctx: RuleContext) -> list[RuleFinding]:
    return [rule(ev, ctx) for rule in RULES]
