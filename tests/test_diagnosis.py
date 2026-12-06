"""Rule-based diagnosis: the four issue categories, intent, confidence, languages, offline use."""

from __future__ import annotations

import os
import re
import time
from pathlib import Path

import pytest

from app.actions.registry import ActionId, is_eligible, is_protected_process
from app.actions.temp_cleanup import CleanupStats
from app.config import load_settings
from app.core.models import CollectionError, EvidenceKind, MemoryGrowth, NetworkInterface, NetworkState
from app.diagnosis.confidence import no_issue_confidence, rule_confidence
from app.diagnosis.engine import DiagnosticEngine
from app.diagnosis.intent import classify
from app.diagnosis.rules import RuleContext, cpu_rule, disk_rule, memory_rule, network_rule
from app.diagnosis.schema import DiagnosisSource, IssueCategory, Severity
from app.diagnosis.temp_scan import TempScanResult
from app.i18n import MESSAGES, t
from tests.diag_helpers import evidence, network, proc

GB = 1024**3


def ctx(text: str = "", lang: str = "en", temp: TempScanResult | None = None, calls: list | None = None) -> RuleContext:
    def scan():  # noqa: ANN202
        if calls is not None:
            calls.append(1)
        return temp

    return RuleContext(lang=lang, intents=classify(text), temp_scan=scan, own_pids=frozenset({99999}))


def engine_for(ev, providers=lambda s: [], temp=None, settings=None) -> DiagnosticEngine:  # noqa: ANN001
    settings = settings or load_settings({"UNSTUCK_OFFLINE_MODE": "true"})
    eng = DiagnosticEngine(lambda: ev, lambda: settings, temp_scanner=lambda: temp, providers=providers,
                           own_pids=frozenset({99999}))
    eng.min_sampling_s = 0
    eng.evidence_wait_s = 0
    return eng


# --- A. memory ---------------------------------------------------------------------------------------


def test_memory_pressure_with_large_process() -> None:
    ev = evidence(mem_pct=93, top_mem=[proc(42, "chrome.exe", mb=4200), proc(43, "Teams.exe", mb=900)])
    f = memory_rule(ev, ctx("my laptop is running out of memory"))
    assert f.triggered and f.category is IssueCategory.HIGH_MEMORY and f.severity is Severity.MEDIUM
    assert f.contributing_factor == "chrome.exe using a large share of memory"
    assert f.recommended_action_id == "close_app" and f.action_params == {"pid": 42, "name": "chrome.exe"}
    kinds = {e.kind for e in f.evidence}
    assert kinds == {EvidenceKind.OBSERVED, EvidenceKind.ASSUMPTION}
    assert any("93%" in e.text for e in f.evidence)
    assert 0.1 <= f.confidence <= 0.95


def test_memory_growth_detected_even_without_high_total() -> None:
    growth = MemoryGrowth(pid=77, name="leaky.exe", start_mb=300, current_mb=900, rate_mb_per_min=120,
                          observed_seconds=300, samples=150)
    f = memory_rule(evidence(mem_pct=60, growth=[growth]), ctx())
    assert f.triggered and f.severity is Severity.MEDIUM  # fast growth raises LOW → MEDIUM
    assert f.contributing_factor == "leaky.exe using steadily more memory"
    assert f.recommended_action_id == "end_leaking_process"  # graceful first; force needs its own approval
    assert f.action_params == {"pid": 77, "name": "leaky.exe"}
    assert any(e.key == "ev.memory_growth" and "300 MB to 900 MB" in e.text for e in f.evidence)


def test_a_much_bigger_process_beats_a_small_steady_grower() -> None:
    """leaky.py ramps to 4.3 GB in under a minute, before it has growth history; msedgewebview2 has 10 minutes
    of slow growth. The big one holds far more memory, so it is the cause (the grower stays in the evidence)."""
    growth = MemoryGrowth(pid=77, name="msedgewebview2.exe", start_mb=113, current_mb=925, rate_mb_per_min=80,
                          observed_seconds=600, samples=200)
    leaky = proc(42, "python.exe", mb=4322).model_copy(update={"detail": "leaky.py"})
    ev = evidence(mem_pct=93, growth=[growth], top_mem=[leaky, proc(77, "msedgewebview2.exe", mb=925)])
    f = memory_rule(ev, ctx())
    assert f.contributing_factor == "python.exe (leaky.py) using a large share of memory"
    assert f.recommended_action_id == "close_app" and f.action_params == {"pid": 42, "name": "python.exe"}
    assert any(e.key == "ev.memory_growth" for e in f.evidence)  # still reported as a finding


def test_a_growing_process_still_wins_when_sizes_are_comparable() -> None:
    growth = MemoryGrowth(pid=77, name="leaky.exe", start_mb=300, current_mb=2400, rate_mb_per_min=200,
                          observed_seconds=600, samples=200)
    ev = evidence(mem_pct=93, growth=[growth], top_mem=[proc(42, "chrome.exe", mb=3000),
                                                          proc(77, "leaky.exe", mb=2400)])
    f = memory_rule(ev, ctx())
    assert f.contributing_factor == "leaky.exe using steadily more memory"
    assert f.recommended_action_id == "end_leaking_process" and f.action_params["pid"] == 77


def test_memory_never_suggests_closing_protected_processes() -> None:
    ev = evidence(mem_pct=96, top_mem=[proc(800, "svchost.exe", mb=6000)])
    f = memory_rule(ev, ctx())
    assert f.severity is Severity.HIGH
    assert f.recommended_action_id == "create_it_ticket" and f.action_params == {}


def test_memory_normal_is_ruled_out() -> None:
    f = memory_rule(evidence(mem_pct=55), ctx())
    assert not f.triggered and f.confidence == 0
    assert f.ruled_out == ["Memory use was normal (55%, 7.2 GB available)."]


# --- B. CPU -------------------------------------------------------------------------------------------


def test_sustained_cpu_with_heavy_process() -> None:
    ev = evidence(cpu_avg=92, cpu_max=99, cpu_high=0.9, top_cpu=[proc(5, "Teams.exe", cpu=61), proc(6, "a.exe", cpu=12)])
    f = cpu_rule(ev, ctx("teams call keeps freezing"))
    assert f.triggered and f.severity is Severity.MEDIUM
    assert f.contributing_factor == "Teams.exe keeping the processor busy"
    assert f.action_params == {"pid": 5, "name": "Teams.exe"}
    assert sum(e.key == "ev.cpu_top_process" for e in f.evidence) == 2


def test_short_cpu_spike_is_not_sustained_load() -> None:
    f = cpu_rule(evidence(cpu_avg=30, cpu_max=98, cpu_high=0.05), ctx("slow"))
    assert not f.triggered
    assert f.ruled_out == ["Only brief CPU spikes (peak 98%, average 30%), not sustained load."]


def test_sustained_cpu_without_single_culprit_offers_ticket() -> None:
    ev = evidence(cpu_avg=97, cpu_high=1.0, top_cpu=[proc(1, "a.exe", cpu=12), proc(2, "b.exe", cpu=11)])
    f = cpu_rule(ev, ctx())
    assert f.severity is Severity.HIGH and f.contributing_factor_key == "factor.cpu_general"
    assert f.recommended_action_id == "create_it_ticket"


# --- C. disk ------------------------------------------------------------------------------------------


def test_low_disk_with_reclaimable_temp_files() -> None:
    temp = TempScanResult(reclaimable_bytes=5 * GB, files=900, older_than_days=1, complete=True)
    f = disk_rule(evidence(disk_used_gb=478, disk_total_gb=480), ctx("disk full", temp=temp))
    assert f.triggered and f.severity is Severity.HIGH  # 2 GB free
    assert f.recommended_action_id == "clean_temp_files" and f.action_params == {"older_than_days": 1}
    assert any(e.key == "ev.temp_reclaimable" for e in f.evidence)
    assert t("lim.temp_only") in f.limitations


def test_low_disk_falls_back_to_recycle_bin() -> None:
    temp = TempScanResult(reclaimable_bytes=int(0.1 * GB), files=10, older_than_days=1, complete=True)
    c = ctx(temp=temp)
    c.recycle_bin = lambda: (120, 3 * GB)
    f = disk_rule(evidence(disk_used_gb=440, disk_total_gb=500), c)
    assert f.recommended_action_id == "empty_recycle_bin"
    assert any(e.key == "ev.recycle_bin" and "120 items (3 GB)" in e.text for e in f.evidence)


def test_low_disk_with_little_temp_offers_ticket() -> None:
    temp = TempScanResult(reclaimable_bytes=int(0.1 * GB), files=10, older_than_days=1, complete=True)
    f = disk_rule(evidence(disk_used_gb=440, disk_total_gb=500), ctx(temp=temp))
    assert f.severity is Severity.LOW and f.recommended_action_id == "create_it_ticket"
    assert any(e.key == "ev.temp_small" for e in f.evidence)


def test_healthy_disk_never_scans_temp_folder() -> None:
    calls: list = []
    f = disk_rule(evidence(disk_used_gb=200), ctx(calls=calls))
    assert not f.triggered and calls == []
    assert f.ruled_out == ["Drive C:\\ has enough free space (300 GB)."]


# --- D. network --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("state", "severity", "action"),
    [
        (NetworkState.NO_NETWORK, Severity.HIGH, "create_it_ticket"),
        (NetworkState.NO_INTERNET, Severity.HIGH, "create_it_ticket"),
        (NetworkState.DNS_FAILURE, Severity.MEDIUM, "flush_dns"),
        (NetworkState.DEGRADED, Severity.MEDIUM, "create_it_ticket"),
    ],
)
def test_network_problems(state: NetworkState, severity: Severity, action: str) -> None:
    f = network_rule(evidence(net=network(state, latency=350, loss=25)), ctx("internet keeps disconnecting"))
    assert f.triggered and f.severity is severity and f.recommended_action_id == action
    assert t("ro.local_ok_for_network") in f.ruled_out  # local CPU/memory were normal


def test_network_vs_local_load_is_distinguished() -> None:
    bad_net_busy_cpu = network_rule(evidence(cpu_avg=95, net=network(NetworkState.DEGRADED, 700, 50)), ctx())
    assert bad_net_busy_cpu.severity is Severity.HIGH
    assert t("lim.both_network_and_local") in bad_net_busy_cpu.limitations
    good_net_busy_cpu = network_rule(evidence(cpu_avg=95), ctx())
    assert not good_net_busy_cpu.triggered
    assert t("ro.network_ok_for_local") in good_net_busy_cpu.ruled_out


def test_endpoint_outage_and_disabled_checks_are_not_problems() -> None:
    f = network_rule(evidence(net=network(NetworkState.ENDPOINT_UNREACHABLE, latency=None, loss=100)), ctx())
    assert not f.triggered and f.ruled_out == [t("ro.net_endpoint")]
    f = network_rule(evidence(net=network(NetworkState.CHECKS_DISABLED, latency=None)), ctx())
    assert not f.triggered and f.limitations == [t("lim.network_disabled")]


def test_adapter_errors_are_evidence() -> None:
    iface = NetworkInterface(name="Wi-Fi", is_up=True, errors=12, drops=3)
    f = network_rule(evidence(net=network(NetworkState.DEGRADED, 400, 25, ifaces=[iface])), ctx())
    fact = next(e for e in f.evidence if e.key == "ev.net_iface_errors")
    assert fact.subject is None and fact.text == "Adapter Wi-Fi reported 12 errors and 3 dropped packets."


# --- engine ------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "ev_kwargs", "expected"),
    [
        ("My laptop is very slow.", dict(cpu_avg=93, cpu_high=0.9), IssueCategory.HIGH_CPU),
        ("My Teams call keeps freezing.", dict(net=network(NetworkState.DEGRADED, 420, 25)), IssueCategory.NETWORK),
        ("My laptop is running out of memory.", dict(mem_pct=94), IssueCategory.HIGH_MEMORY),
        ("My internet keeps disconnecting.", dict(net=network(NetworkState.NO_INTERNET, None, 100)),
         IssueCategory.NETWORK),
        ("My laptop has become unresponsive.", dict(disk_used_gb=497), IssueCategory.LOW_DISK),
    ],
)
def test_example_problems_offline(text: str, ev_kwargs: dict, expected: IssueCategory) -> None:
    d = engine_for(evidence(**ev_kwargs)).diagnose(text)
    assert d.issue_category is expected
    assert d.source is DiagnosisSource.RULES  # no AI involved
    assert d.evidence and d.explanation and d.likely_contributing_factor
    assert "not a confirmed cause" in d.explanation
    # an eligible safe action (or the IT ticket) is always offered
    assert d.recommended_action_id and is_eligible(d.recommended_action_id, d.issue_category, d.action_params)


def test_primary_finding_prefers_users_description_when_both_present() -> None:
    ev = evidence(cpu_avg=86, cpu_high=0.8, net=network(NetworkState.DEGRADED, 420, 25))
    assert engine_for(ev).diagnose("my internet keeps dropping").issue_category is IssueCategory.NETWORK
    assert engine_for(ev).diagnose("the fan is loud and the CPU is busy").issue_category is IssueCategory.HIGH_CPU


def test_no_issue_detected_is_honest() -> None:
    d = engine_for(evidence()).diagnose("My internet keeps disconnecting.")
    assert d.issue_category is IssueCategory.NO_ISSUE_DETECTED and d.severity is Severity.NONE
    assert d.recommended_action_id is None
    assert d.confidence <= 0.65
    assert t("lim.intermittent") in d.limitations
    assert t("lim.intent_mismatch", topic=t("topic.network")) in d.limitations
    assert len(d.ruled_out) == 4


def test_insufficient_data_without_monitoring() -> None:
    d = engine_for(None).diagnose("slow")
    assert d.issue_category is IssueCategory.INSUFFICIENT_DATA and d.confidence == 0.0


def test_limitations_report_data_quality() -> None:
    ev = evidence(cpu_avg=93, cpu_high=0.9, sampling_s=8, restricted=12,
                  errors=[CollectionError(source="processes", message="timeout")], simulated=True)
    d = engine_for(ev).diagnose("slow")
    assert t("lim.short_sampling", seconds=8) in d.limitations
    assert t("lim.restricted", count=12) in d.limitations
    assert t("lim.collection_errors", sources="processes") in d.limitations
    assert t("lim.simulated") in d.limitations and d.is_simulated


def test_simulated_evidence_uses_the_simulated_platform_only() -> None:
    calls = []

    class Ops:
        def scan_temp(self, days, time_budget_s=0.0):  # noqa: ANN001, ANN202
            return CleanupStats(files=10, bytes=6 * GB)

        def recycle_bin_info(self):  # noqa: ANN202
            return None

    ev = evidence(disk_used_gb=497, simulated=True)
    eng = DiagnosticEngine(lambda: ev, load_settings, ops=lambda simulated: calls.append(simulated) or Ops())
    eng.min_sampling_s = eng.evidence_wait_s = 0
    d = eng.diagnose("disk full")
    assert calls and all(calls)  # never the real laptop's temp folder during a simulation
    assert d.recommended_action_id == "clean_temp_files"


def test_evidence_collection_waits_for_enough_samples() -> None:
    clock = [0.0]
    durations = iter([2.0, 5.0, 11.0])
    from tests.diag_helpers import evidence as make

    eng = DiagnosticEngine(lambda: make(sampling_s=next(durations)), load_settings,
                           sleep=lambda s: clock.__setitem__(0, clock[0] + s), clock=lambda: clock[0])
    ev = eng.collect_evidence(min_sampling_s=10, wait_s=12)
    assert ev.sampling_duration_s == 11.0 and clock[0] == 1.0


# --- confidence ------------------------------------------------------------------------------------------


def test_confidence_formula_is_documented_and_deterministic() -> None:
    value, basis = rule_confidence(strength_value=0.5, sampling_s=30, intent_match=True, corroborating=2,
                                   data_problems=1)
    # 0.40 + 0.125 + 0.15 + 0.10 + 0.10 − 0.05 = 0.825, rounded to two decimals
    assert value == 0.83
    assert basis[-1].startswith("= 0.83")
    assert rule_confidence(strength_value=5, sampling_s=999, intent_match=True, corroborating=9,
                           data_problems=0)[0] == 0.95  # never certain
    assert no_issue_confidence(sampling_s=30, data_problems=0)[0] == 0.65


def test_confidence_reacts_to_evidence_not_text() -> None:
    strong = memory_rule(evidence(mem_pct=97, top_mem=[proc(1, "x.exe", mb=6000)]), ctx()).confidence
    weak = memory_rule(evidence(mem_pct=86, sampling_s=5), ctx()).confidence
    assert strong > weak


# --- languages ------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("lang", "script"), [("si", r"[\u0D80-\u0DFF]"), ("ta", r"[\u0B80-\u0BFF]")])
def test_localized_diagnosis_keeps_ids_and_facts(lang: str, script: str) -> None:
    ev = evidence(mem_pct=93, top_mem=[proc(42, "chrome.exe", mb=4200)])
    en = engine_for(ev).diagnose("memory")
    other = engine_for(ev).diagnose("memory", lang)
    assert (other.issue_category, other.severity, other.confidence, other.recommended_action_id,
            other.action_params) == (en.issue_category, en.severity, en.confidence, en.recommended_action_id,
                                     en.action_params)
    assert re.search(script, other.explanation) and re.search(script, other.likely_contributing_factor)
    numbers = lambda texts: sorted(re.findall(r"\d+(?:\.\d+)?", " ".join(texts)))  # noqa: E731
    assert numbers(e.text for e in other.evidence) == numbers(e.text for e in en.evidence)
    assert "chrome.exe" in other.likely_contributing_factor
    assert re.search(script, t("action.close_app.title", lang, name="chrome.exe"))


def test_catalog_is_complete_and_consistent() -> None:
    placeholder = re.compile(r"\{(\w+)\}")
    for key, entry in MESSAGES.items():
        assert set(entry) == {"en", "si", "ta"}, key
        assert set(placeholder.findall(entry["si"])) == set(placeholder.findall(entry["en"])), key
        assert set(placeholder.findall(entry["ta"])) == set(placeholder.findall(entry["en"])), key


def test_rule_texts_never_claim_a_proven_cause() -> None:
    from app.ai.base import OVERCLAIM

    for key, entry in MESSAGES.items():
        assert not OVERCLAIM.search(entry["en"]), key


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("මගේ ලැප්ටොප් එක ගොඩක් මන්දගාමීයි", IssueCategory.HIGH_CPU),
        ("අන්තර්ජාලය නිතර විසන්ධි වෙනවා", IssueCategory.NETWORK),
        ("இணையம் அடிக்கடி துண்டிக்கப்படுகிறது", IssueCategory.NETWORK),
        ("நினைவகம் நிரம்பிவிட்டது", IssueCategory.HIGH_MEMORY),
        ("ලැප්ටොප් එක hang වෙනවා", IssueCategory.HIGH_CPU),
    ],
)
def test_intent_multilingual(text: str, expected: IssueCategory) -> None:
    assert expected in classify(text).categories


@pytest.mark.parametrize("text", ["My laptop is frozen", "the screen froze", "it is running slowly",
                                  "much slower than yesterday", "there is a slowdown every afternoon"])
def test_intent_recognises_common_english_forms_of_slow_and_freeze(text: str) -> None:
    assert IssueCategory.HIGH_CPU in classify(text).categories


def test_intent_avoids_false_matches() -> None:
    assert classify("this program is fantastic and the frame looks great").categories == []


# --- action registry ------------------------------------------------------------------------------------


def test_registry_rejects_unknown_and_unsafe_actions() -> None:
    assert not is_eligible("format_disk", IssueCategory.LOW_DISK, {})
    assert not is_eligible("close_app", IssueCategory.NETWORK, {"pid": 50, "name": "chrome.exe"})
    assert not is_eligible("close_app", IssueCategory.HIGH_CPU, {"pid": 50, "name": "lsass.exe"})
    assert not is_eligible("close_app", IssueCategory.HIGH_CPU, {"pid": 4, "name": "foo.exe"})
    assert not is_eligible("clean_temp_files", IssueCategory.LOW_DISK, {"older_than_days": 99})
    assert not is_eligible("clean_temp_files", IssueCategory.LOW_DISK, {"path": "C:\\Users"})  # unknown param
    assert not is_eligible("close_app", IssueCategory.HIGH_CPU, {"pid": 50, "name": "..\\evil.exe"})
    assert is_eligible("close_app", IssueCategory.HIGH_CPU, {"pid": 50, "name": "chrome.exe"})
    assert is_eligible("create_it_ticket", IssueCategory.NO_ISSUE_DETECTED, {})
    assert is_protected_process("Explorer.EXE") and is_protected_process("x.exe", pid=7, own_pids=frozenset({7}))
    assert {a.value for a in ActionId} == {"close_app", "end_leaking_process", "clean_temp_files",
                                           "empty_recycle_bin", "flush_dns", "create_it_ticket"}


