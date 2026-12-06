"""Task 4: the agent's guardrails (propose_fix and finish validation)."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta

import pytest

from app.agent.tools import ToolBox
from app.agent.validate import AgentRejection, FixProposal, check_finish, check_fix
from app.ai.base import numbers_in, script_ratio_ok, unsupported_numbers
from app.ai.sanitize import SubjectAliaser
from app.core.models import (
    CpuReading,
    DiskUsage,
    EvidenceKind,
    MemoryGrowth,
    MemoryReading,
    ProcessInfo,
)
from app.diagnosis.schema import Diagnosis, EvidenceFact, IssueCategory, RuleFinding, Severity
from app.monitoring.store import MonitorStore
from tests.test_agent_tools import FakeEngine, _evidence

NOW = datetime(2026, 12, 1, 10, 0, 0, tzinfo=UTC)
TOTAL_GB = 16.0  # 15 % of RAM = 2457.6 MB

CHROME = ProcessInfo(pid=4242, name="chrome.exe", cpu_percent=31.26, memory_mb=1800.44)  # CPU-heavy, 11 % RAM
TEAMS = ProcessInfo(pid=5151, name="Teams.exe", cpu_percent=12.04, memory_mb=3100.77)  # 18.9 % RAM, light CPU
LEAKY = ProcessInfo(pid=6161, name="python.exe", cpu_percent=1.0, memory_mb=900.0, detail="leaky.py")  # growing
NOTEPAD = ProcessInfo(pid=7171, name="notepad.exe", cpu_percent=2.0, memory_mb=40.0)  # light on both
DEFENDER = ProcessInfo(pid=8181, name="MsMpEng.exe", cpu_percent=48.0, memory_mb=2600.0)  # heavy but protected
GROWTH = MemoryGrowth(pid=6161, name="python.exe", start_mb=300.0, current_mb=900.0, rate_mb_per_min=42.37,
                      observed_seconds=600.0, samples=60, detail="leaky.py")


def _store(extra: tuple[ProcessInfo, ...] = ()) -> MonitorStore:
    store = MonitorStore(is_simulated=False, wall_clock=lambda: NOW)
    store.update_cpu_memory(CpuReading(percent=90.0, logical_cores=8),
                            MemoryReading(total_gb=TOTAL_GB, available_gb=1.2, used_gb=14.8, percent=92.5))
    by_cpu = [*extra, DEFENDER, CHROME, TEAMS, NOTEPAD, LEAKY]
    by_mem = [TEAMS, DEFENDER, CHROME, LEAKY, NOTEPAD, *extra]
    store.update_processes(by_cpu, by_mem, total=150, restricted=0, growth=[GROWTH])
    store.update_disks([DiskUsage(mount="C:\\", used_gb=440.0, total_gb=475.0, free_gb=35.0)], None, [])
    return store


def _fact(fid: str, key: str, subject: str | None = None, **params: object) -> EvidenceFact:
    return EvidenceFact(id=fid, kind=EvidenceKind.OBSERVED, key=key, params=params, subject=subject, text=key)


def _memory(triggered: bool = True, *, growth: bool = True) -> RuleFinding:
    facts = [_fact("MEM1", "ev.memory_usage", pct=92, used=14.8, total=TOTAL_GB, avail=1.2)]
    if growth:
        facts.append(_fact("MEM2", "ev.memory_growth", "python.exe (leaky.py)", start=300, current=900,
                           minutes=10.0, rate=42))
    if not triggered:
        return RuleFinding(rule_id="memory", category=IssueCategory.HIGH_MEMORY, triggered=False,
                           severity=Severity.NONE, confidence=0.0, evidence=facts[:1])
    return RuleFinding(rule_id="memory", category=IssueCategory.HIGH_MEMORY, triggered=True, severity=Severity.MEDIUM,
                       confidence=0.6, evidence=facts, contributing_factor_key="factor.memory_growth",
                       factor_params={"name": "python.exe (leaky.py)"}, recommended_action_id="end_leaking_process",
                       action_params={"pid": 6161, "name": "python.exe"})


def _cpu(triggered: bool = True) -> RuleFinding:
    if not triggered:
        return RuleFinding(rule_id="cpu", category=IssueCategory.HIGH_CPU, triggered=False, severity=Severity.NONE,
                           confidence=0.0)
    return RuleFinding(rule_id="cpu", category=IssueCategory.HIGH_CPU, triggered=True, severity=Severity.HIGH,
                       confidence=0.8, contributing_factor_key="factor.cpu_process",
                       factor_params={"name": "chrome.exe"}, recommended_action_id="close_app",
                       action_params={"pid": 4242, "name": "chrome.exe"})


def _disk(triggered: bool = True, action: str = "clean_temp_files") -> RuleFinding:
    if not triggered:
        return RuleFinding(rule_id="disk", category=IssueCategory.LOW_DISK, triggered=False, severity=Severity.NONE,
                           confidence=0.0)
    params = {"older_than_days": 3} if action == "clean_temp_files" else {}
    return RuleFinding(rule_id="disk", category=IssueCategory.LOW_DISK, triggered=True, severity=Severity.MEDIUM,
                       confidence=0.5, contributing_factor_key="factor.disk_low", factor_params={"mount": "C:\\"},
                       recommended_action_id=action, action_params=params)


def _network(triggered: bool = False) -> RuleFinding:
    return RuleFinding(rule_id="network", category=IssueCategory.NETWORK, triggered=triggered,
                       severity=Severity.MEDIUM if triggered else Severity.NONE, confidence=0.5 if triggered else 0.0,
                       recommended_action_id="flush_dns" if triggered else None)


def _diagnosis(*findings: RuleFinding) -> Diagnosis:
    triggered = [f for f in findings if f.triggered]
    main = triggered[0].category if triggered else IssueCategory.NO_ISSUE_DETECTED
    return Diagnosis(issue_category=main, severity=Severity.MEDIUM if triggered else Severity.NONE,
                     likely_contributing_factor="x", confidence=0.6 if triggered else 0.0, explanation="x",
                     language="en", findings=list(findings))


ALL = _diagnosis(_memory(), _cpu(), _disk(), _network())


def _box(*, alias: bool = True, listed: bool = True, extra: tuple[ProcessInfo, ...] = (),
         engine: FakeEngine | None = None) -> ToolBox:
    store = _store(extra)
    box = ToolBox(engine or FakeEngine(_evidence()), lambda: store, SubjectAliaser(enabled=alias), lambda: ALL, "en",
                  now=lambda: NOW, startup=lambda: [], updates=lambda days: [], uptime=lambda: 5.0)
    if listed:
        box.run("get_top_processes", {"sort_by": "cpu", "limit": 8})  # t1
        box.run("get_top_processes", {"sort_by": "memory", "limit": 8})  # t2
    return box


def _alias(box: ToolBox, label: str) -> str:
    return {real: alias for alias, real in box.aliaser.reverse.items()}.get(label, label)


def _fix(box: ToolBox, action: str, label: str | None, **extra: object) -> dict:
    return {"action_id": action, "target": _alias(box, label) if label else "",
            "reason": "It uses a large share of the processor.", "evidence_ids": ["t1"], **extra}


# ---- propose_fix ---------------------------------------------------------------------------------
def test_accepts_heavy_process() -> None:
    box = _box()
    fix = check_fix(_fix(box, "close_app", "chrome.exe"), ALL, box)
    assert isinstance(fix, FixProposal)
    assert fix.action_id == "close_app"
    assert fix.params == {"pid": 4242, "name": "chrome.exe"}  # the real process, never the alias
    assert fix.reason == "It uses a large share of the processor."


def test_accepts_heavy_memory_process_for_close_app() -> None:
    box = _box()
    fix = check_fix(_fix(box, "close_app", "Teams.exe"), ALL, box)  # 18.9 % of RAM ≥ 15 %
    assert fix.params == {"pid": 5151, "name": "Teams.exe"}


def test_rejects_light_process() -> None:
    box = _box()
    with pytest.raises(AgentRejection) as err:
        check_fix(_fix(box, "close_app", "notepad.exe"), ALL, box)
    assert "threshold" in err.value.reason or "not heavy" in err.value.reason


def test_memory_share_threshold_needs_memory_category() -> None:
    # Teams holds 18.9 % of RAM but only 12 % CPU: with only high_cpu found, closing it is not supported.
    box = _box()
    rules = _diagnosis(_memory(triggered=False), _cpu(), _disk(False))
    with pytest.raises(AgentRejection):
        check_fix(_fix(box, "close_app", "Teams.exe"), rules, box)
    # ...and chrome's 31 % CPU does not count for a memory-only diagnosis (11 % of RAM).
    rules = _diagnosis(_memory(), _cpu(triggered=False))
    with pytest.raises(AgentRejection):
        check_fix(_fix(box, "close_app", "chrome.exe"), rules, box)


def test_rejects_unknown_process() -> None:
    box = _box()
    with pytest.raises(AgentRejection) as err:
        check_fix(_fix(box, "close_app", None, target="application Z"), ALL, box)
    assert "get_top_processes" in err.value.reason
    with pytest.raises(AgentRejection):
        check_fix(_fix(box, "close_app", None, target="chrome.exe"), ALL, box)  # real name while aliasing
    with pytest.raises(AgentRejection):
        check_fix(_fix(box, "close_app", None, target=""), ALL, box)


def test_rejects_process_never_listed() -> None:
    box = _box(listed=False)
    box.run("get_health_summary", {})
    with pytest.raises(AgentRejection):
        check_fix({"action_id": "close_app", "target": "application A", "reason": "r", "evidence_ids": []}, ALL, box)


def test_rejects_protected() -> None:
    box = _box()
    with pytest.raises(AgentRejection) as err:
        check_fix(_fix(box, "close_app", "MsMpEng.exe"), ALL, box)  # 48 % CPU, 15.9 % RAM: heavy, protected
    assert "protected" in err.value.reason


def test_rejects_category_rules_did_not_find() -> None:
    box = _box()
    nothing_on_disk = _diagnosis(_memory(), _cpu(), _disk(triggered=False), _network(False))
    with pytest.raises(AgentRejection) as err:
        check_fix(_fix(box, "clean_temp_files", None), nothing_on_disk, box)
    assert "low_disk" in err.value.reason
    with pytest.raises(AgentRejection):
        check_fix(_fix(box, "flush_dns", None), nothing_on_disk, box)
    cpu_only = _diagnosis(_memory(triggered=False), _cpu())
    with pytest.raises(AgentRejection):  # a leak fix needs the memory category
        check_fix(_fix(box, "end_leaking_process", "python.exe (leaky.py)"), cpu_only, box)


def test_rejects_unknown_action() -> None:
    box = _box()
    for action in ("format_disk", "", None, 5):
        with pytest.raises(AgentRejection):
            check_fix(_fix(box, action, "chrome.exe"), ALL, box)  # type: ignore[arg-type]


def test_non_process_fix_uses_rule_params() -> None:
    box = _box()
    fix = check_fix(_fix(box, "clean_temp_files", None, target="", older_than_days=30), ALL, box)
    assert fix == FixProposal(action_id="clean_temp_files", params={"older_than_days": 3},
                              reason="It uses a large share of the processor.", category="low_disk")
    # A non-process fix the rules did not recommend for that category is not supported by a measurement.
    with pytest.raises(AgentRejection):
        check_fix(_fix(box, "empty_recycle_bin", None), ALL, box)
    rules = _diagnosis(_disk(action="empty_recycle_bin"))
    assert check_fix(_fix(box, "empty_recycle_bin", None), rules, box).params == {}
    rules = _diagnosis(_network(True))
    assert check_fix(_fix(box, "flush_dns", None), rules, box).params == {}


def test_it_ticket_allowed_for_any_found_category() -> None:
    box = _box()
    assert check_fix(_fix(box, "create_it_ticket", None), _diagnosis(_disk(), _network(True)), box).params == {}
    with pytest.raises(AgentRejection):
        check_fix(_fix(box, "create_it_ticket", None), _diagnosis(_disk(False)), box)


def test_leak_fix_needs_growth_finding() -> None:
    box = _box()
    fix = check_fix(_fix(box, "end_leaking_process", "python.exe (leaky.py)"), ALL, box)
    assert fix.action_id == "end_leaking_process"
    assert fix.params == {"pid": 6161, "name": "python.exe"}  # graceful: force never set by the agent
    with pytest.raises(AgentRejection) as err:  # Teams is big but not growing
        check_fix(_fix(box, "end_leaking_process", "Teams.exe"), ALL, box)
    assert "growth" in err.value.reason
    no_growth = _diagnosis(_memory(growth=False), _cpu())
    with pytest.raises(AgentRejection):
        check_fix(_fix(box, "end_leaking_process", "python.exe (leaky.py)"), no_growth, box)


def test_force_is_never_accepted_from_the_agent() -> None:
    box = _box()
    fix = check_fix(_fix(box, "end_leaking_process", "python.exe (leaky.py)", force=True), ALL, box)
    assert "force" not in fix.params


def test_fix_without_aliasing_uses_real_names() -> None:
    box = _box(alias=False)
    assert check_fix(_fix(box, "close_app", "chrome.exe"), ALL, box).params == {"pid": 4242, "name": "chrome.exe"}


def test_fix_rejects_bad_evidence_ids_and_overclaim() -> None:
    box = _box()
    box.run("get_metric_history", {"metric": "gpu", "seconds": 60})  # t3: fine (clamped)
    with pytest.raises(AgentRejection):
        check_fix(_fix(box, "close_app", "chrome.exe", evidence_ids=["t9"]), ALL, box)
    with pytest.raises(AgentRejection):
        check_fix(_fix(box, "close_app", "chrome.exe", reason="Chrome is definitely the root cause."), ALL, box)
    with pytest.raises(AgentRejection):
        check_fix(_fix(box, "close_app", "chrome.exe", reason="It uses 77% of the processor."), ALL, box)
    assert check_fix(_fix(box, "close_app", "chrome.exe", reason="It uses 31.3% of the processor."), ALL, box)


def test_error_results_are_not_evidence() -> None:
    box = _box()
    bad = box.run("no_such_tool", {})
    assert "error" in bad.data
    with pytest.raises(AgentRejection):
        check_fix(_fix(box, "close_app", "chrome.exe", evidence_ids=[bad.id]), ALL, box)


# ---- finish --------------------------------------------------------------------------------------
def _finish(**over: object) -> dict:
    args = {"category": "high_cpu", "summary": "One app is using a lot of the processor.",
            "factor": "An app is using about 31 % of total CPU.",
            "explanation": "The busiest app used 31.3 % of total CPU while the laptop was slow.",
            "evidence_ids": ["t1"], "limitations": []}
    args.update(over)
    return args


def test_finish_valid_english() -> None:
    box = _box()
    out = check_finish(_finish(), ALL, box, "en")
    assert out["category"] == "high_cpu"
    assert out["summary"] == "One app is using a lot of the processor."
    assert out["evidence_ids"] == ["t1"]
    assert out["summary_en"] == out["summary"]  # English copies filled in for English conversations
    assert out["explanation_en"] == out["explanation"] and out["factor_en"] == out["factor"]


def test_finish_any_found_category_allowed() -> None:
    box = _box()
    assert check_finish(_finish(category="low_disk"), ALL, box, "en")["category"] == "low_disk"
    with pytest.raises(AgentRejection):
        check_finish(_finish(category="network"), ALL, box, "en")  # rules did not find it
    with pytest.raises(AgentRejection):
        check_finish(_finish(category="no_issue_detected", evidence_ids=[]), ALL, box, "en")
    with pytest.raises(AgentRejection):
        check_finish(_finish(category="gpu"), ALL, box, "en")


def test_finish_unsupported_number() -> None:
    box = _box()
    with pytest.raises(AgentRejection) as err:
        check_finish(_finish(explanation="The busiest app used 72 % of total CPU."), ALL, box, "en")
    assert "72" in err.value.reason
    with pytest.raises(AgentRejection):
        check_finish(_finish(summary="It has been slow for 3 days."), ALL, box, "en")
    # A number the user wrote in their own (redacted) problem text is fine.
    out = check_finish(_finish(summary="It has been slow for 3 days."), ALL, box, "en",
                       problem="laptop slow for 3 days")
    assert out["summary"] == "It has been slow for 3 days."
    # Tool-result numbers within 0.5 are fine (31.26 rounds to 31.3 in the results).
    assert check_finish(_finish(explanation="About 31 % of CPU and 3100.8 MB of memory."), ALL, box, "en")


def test_finish_overclaim() -> None:
    box = _box()
    for field in ("summary", "factor", "explanation"):
        with pytest.raises(AgentRejection) as err:
            check_finish(_finish(**{field: "This is definitely the root cause of the slowness."}), ALL, box, "en")
        assert "certain" in err.value.reason or "overclaim" in err.value.reason
    with pytest.raises(AgentRejection):
        check_finish(_finish(limitations=["The cause is proven."]), ALL, box, "en")


SI_SUMMARY = "එක් යෙදුමක් ප්‍රොසෙසරය බොහෝ භාවිතා කරයි."
SI_FACTOR = "යෙදුමක් CPU වලින් 31 % ක් පමණ භාවිතා කරයි."
SI_EXPLANATION = "වඩාත්ම කාර්යබහුල යෙදුම මුළු CPU වලින් 31.3 % ක් භාවිතා කළේය."


def _si(**over: object) -> dict:
    fields = {"summary": SI_SUMMARY, "factor": SI_FACTOR, "explanation": SI_EXPLANATION,
              "summary_en": "One app is using a lot of the processor.",
              "factor_en": "An app is using about 31 % of total CPU.",
              "explanation_en": "The busiest app used 31.3 % of total CPU."}
    return _finish(**{**fields, **over})


def test_finish_script_check_si() -> None:
    box = _box()
    out = check_finish(_si(), ALL, box, "si")
    assert out["summary"] == SI_SUMMARY and out["summary_en"] == "One app is using a lot of the processor."
    with pytest.raises(AgentRejection) as err:  # English where Sinhala is required
        check_finish(_si(summary="One app is using a lot of the processor."), ALL, box, "si")
    assert "Sinhala" in err.value.reason or "script" in err.value.reason
    for field in ("factor", "explanation"):
        with pytest.raises(AgentRejection):
            check_finish(_si(**{field: "An app is using about 31 % of total CPU now."}), ALL, box, "si")
    for field in ("summary_en", "factor_en", "explanation_en"):  # English copies are required for si/ta
        args = _si()
        del args[field]
        with pytest.raises(AgentRejection) as err:
            check_finish(args, ALL, box, "si")
        assert field in err.value.reason
    with pytest.raises(AgentRejection):  # numbers are checked in the English copies too
        check_finish(_si(explanation_en="The busiest app used 72 % of total CPU."), ALL, box, "si")
    with pytest.raises(AgentRejection):  # and certainty words
        check_finish(_si(factor_en="This is definitely the reason."), ALL, box, "si")


def test_finish_lang_is_normalised() -> None:
    box = _box()
    assert check_finish(_si(), ALL, box, "SI")["summary"] == SI_SUMMARY
    with pytest.raises(AgentRejection):  # "SI" still gets the Sinhala script check and needs English copies
        check_finish(_finish(), ALL, box, "SI")
    with pytest.raises(AgentRejection):
        check_finish(_si(summary="One app is using a lot of the processor."), ALL, box, "si-LK")


def test_finish_script_ignores_app_aliases() -> None:
    box = _box()
    alias = _alias(box, "chrome.exe")
    summary = f"{alias} වැඩියි."  # without ignoring the alias only 1 of 3 words would be Sinhala
    assert not script_ratio_ok(summary, "si")
    assert check_finish(_si(summary=summary), ALL, box, "si")["summary"] == summary
    plain = _box(alias=False)  # names shared: the real names are ignored the same way
    summary = "chrome.exe Teams.exe වැඩියි."
    assert check_finish(_si(summary=summary), ALL, plain, "si")["summary"] == summary


def test_finish_no_issue_allowed_when_nothing_found() -> None:
    box = _box()
    nothing = _diagnosis(_memory(triggered=False), _cpu(False), _disk(False), _network(False))
    args = _finish(category="no_issue_detected", summary="Nothing unusual was measured.",
                   factor="No clear factor was measured.", explanation="CPU, memory and disk were all normal.",
                   evidence_ids=[])
    assert check_finish(args, nothing, box, "en")["category"] == "no_issue_detected"
    assert check_finish({**args, "category": "insufficient_data", "evidence_ids": ["t1"]}, nothing, box,
                        "en")["category"] == "insufficient_data"
    with pytest.raises(AgentRejection):  # nothing found: no problem category
        check_finish({**args, "category": "high_cpu", "evidence_ids": ["t1"]}, nothing, box, "en")


def test_finish_evidence_ids() -> None:
    box = _box()
    bad = box.run("no_such_tool", {})
    with pytest.raises(AgentRejection):
        check_finish(_finish(evidence_ids=[]), ALL, box, "en")  # a problem category needs evidence
    with pytest.raises(AgentRejection):
        check_finish(_finish(evidence_ids=["t1", "t99"]), ALL, box, "en")
    with pytest.raises(AgentRejection):
        check_finish(_finish(evidence_ids=[bad.id]), ALL, box, "en")  # an error result proves nothing
    with pytest.raises(AgentRejection):
        check_finish(_finish(evidence_ids="t1"), ALL, box, "en")


def test_finish_length_limits() -> None:
    box = _box()
    with pytest.raises(AgentRejection):
        check_finish(_finish(explanation="word " * 400), ALL, box, "en")
    with pytest.raises(AgentRejection):
        check_finish(_finish(summary="ok " * 250), ALL, box, "en")
    with pytest.raises(AgentRejection):
        check_finish(_finish(factor="x"), ALL, box, "en")
    with pytest.raises(AgentRejection):
        check_finish(_finish(summary="  "), ALL, box, "en")
    with pytest.raises(AgentRejection):
        check_finish(_finish(limitations=["a"] * 7), ALL, box, "en")
    with pytest.raises(AgentRejection):
        check_finish(_finish(summary=None), ALL, box, "en")


# ---- shared helpers in app.ai.base ---------------------------------------------------------------
def test_public_number_and_script_helpers() -> None:
    assert numbers_in("used 31.3 % of 8 cores, 1,5 GB") == {31.3, 8.0, 1.5}
    assert unsupported_numbers("31 and 72", {31.26}) == {72.0}
    assert script_ratio_ok("anything", "en")
    assert script_ratio_ok(SI_SUMMARY, "si")
    assert not script_ratio_ok("application A uses the processor", "si")
    assert script_ratio_ok("application A ප්‍රොසෙසරය බොහෝ භාවිතා කරයි", "si", ["application A"])
    from app.ai import base
    assert base._numbers is numbers_in and base._unsupported_numbers is unsupported_numbers


# ---- review fixes ----------------------------------------------------------------------------------
def test_rejects_unstuck_itself() -> None:
    me = ProcessInfo(pid=os.getpid(), name="python.exe", cpu_percent=60.0, memory_mb=3000.0)
    box = _box(extra=(me,))
    assert os.getpid() in box.own_pids
    with pytest.raises(AgentRejection) as err:  # 60 % CPU, 18 % of RAM: heavy, but it is Unstuck
        check_fix(_fix(box, "close_app", "python.exe"), ALL, box)
    assert "protected" in err.value.reason
    assert "python.exe" not in err.value.reason and str(os.getpid()) not in err.value.reason


def test_own_pids_come_from_the_engine() -> None:
    other = ProcessInfo(pid=9393, name="unstuck-helper.exe", cpu_percent=60.0, memory_mb=100.0)
    engine = FakeEngine(_evidence())
    engine._own_pids = frozenset({9393})  # type: ignore[attr-defined]
    box = _box(extra=(other,), engine=engine)
    assert box.own_pids == frozenset({9393})
    with pytest.raises(AgentRejection):
        check_fix(_fix(box, "close_app", "unstuck-helper.exe"), ALL, box)
    assert check_fix(_fix(box, "close_app", "unstuck-helper.exe"), ALL, _box(extra=(other,)))  # not ours


def test_fix_category_is_the_matched_one() -> None:
    box = _box()
    assert check_fix(_fix(box, "close_app", "chrome.exe"), ALL, box).category == "high_cpu"  # 31 % CPU, 11 % RAM
    assert check_fix(_fix(box, "close_app", "Teams.exe"), ALL, box).category == "high_memory"  # 12 % CPU
    assert check_fix(_fix(box, "end_leaking_process", "python.exe (leaky.py)"), ALL, box).category == "high_memory"
    assert check_fix(_fix(box, "clean_temp_files", None), ALL, box).category == "low_disk"
    rules = _diagnosis(_disk(), _network(True))
    assert check_fix(_fix(box, "create_it_ticket", None), rules, box).category == "low_disk"


def test_thousands_separators() -> None:
    assert numbers_in("1,800 MB") == {1800.0}
    assert numbers_in("1,234,567.5 and 12,5 and 1,8000") == {1234567.5, 12.5, 1.8}
    assert unsupported_numbers("1,800 MB", {1.8}) == {1800.0}
    assert unsupported_numbers("1,800 MB", {1800.44}) == set()
    box = _box()  # chrome: 1800.4 MB in the results, and no 1.8 anywhere
    assert check_finish(_finish(explanation="The busiest app holds 1,800 MB of memory."), ALL, box, "en")
    with pytest.raises(AgentRejection) as err:
        check_finish(_finish(explanation="The busiest app holds 1,234,567 MB of memory."), ALL, box, "en")
    assert "1234567" in err.value.reason and "e+06" not in err.value.reason


def test_leak_fix_targets_the_growing_instance_not_the_heaviest() -> None:
    """Edge runs several processes: the heaviest one (PID 301) is steady and a smaller one (PID 300) leaks. The rule
    recommends closing a much bigger app (the leak is "dominated"), so its own PID can't be borrowed. Ending PID 301
    would be blocked at the dry run ("not leaking") and would replace the rules' runnable card."""
    edge_main = ProcessInfo(pid=301, name="msedge.exe", cpu_percent=2.0, memory_mb=1400.0)
    edge_leak = ProcessInfo(pid=300, name="msedge.exe", cpu_percent=1.0, memory_mb=900.0)
    growth = MemoryGrowth(pid=300, name="msedge.exe", start_mb=300.0, current_mb=900.0, rate_mb_per_min=40.0,
                          observed_seconds=600.0, samples=60)
    store = MonitorStore(is_simulated=False, wall_clock=lambda: NOW)
    store.update_cpu_memory(CpuReading(percent=20.0, logical_cores=8),
                            MemoryReading(total_gb=TOTAL_GB, available_gb=1.2, used_gb=14.8, percent=92.5))
    procs = [TEAMS, edge_main, edge_leak]
    store.update_processes(procs, procs, total=100, restricted=0, growth=[growth])
    memory = RuleFinding(
        rule_id="memory", category=IssueCategory.HIGH_MEMORY, triggered=True, severity=Severity.HIGH, confidence=0.6,
        evidence=[_fact("MEM1", "ev.memory_usage", pct=92, used=14.8, total=TOTAL_GB, avail=1.2),
                  _fact("MEM2", "ev.memory_growth", "msedge.exe", start=300, current=900, minutes=10.0, rate=40)],
        contributing_factor_key="factor.memory_process", factor_params={"name": "Teams.exe"},
        recommended_action_id="close_app", action_params={"pid": 5151, "name": "Teams.exe"})
    rules = _diagnosis(memory)
    box = ToolBox(FakeEngine(_evidence()), lambda: store, SubjectAliaser(enabled=True), lambda: rules, "en",
                  now=lambda: NOW, startup=lambda: [], updates=lambda days: [], uptime=lambda: 5.0)
    listed = box.run("get_top_processes", {"sort_by": "memory", "limit": 8})
    edge_row = next(r for r in listed.data["processes"] if r["name"] == _alias(box, "msedge.exe"))
    assert edge_row["memory_growth_mb_per_min"] == 40.0  # the agent can see the app is growing

    fix = check_fix(_fix(box, "end_leaking_process", "msedge.exe"), rules, box)
    assert fix.params == {"pid": 300, "name": "msedge.exe"}
