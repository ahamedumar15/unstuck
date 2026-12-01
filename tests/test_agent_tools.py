"""Task 3: the investigation agent's read-only tools (declarations + executors)."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta

import pytest

from app.agent.tools import TOOL_NAMES, ToolBox, ToolResult, declarations, step_key
from app.ai.sanitize import SubjectAliaser
from app.core.models import (
    CpuReading,
    DiskUsage,
    EvidenceSnapshot,
    MemoryGrowth,
    MemoryReading,
    NetworkReport,
    NetworkState,
    ProcessInfo,
)
from app.diagnosis.engine import DiagnosticEngine
from app.diagnosis.schema import Diagnosis, IssueCategory, RuleFinding, Severity
from app.diagnosis.temp_scan import TempScanResult
from app.i18n import MESSAGES, t
from app.monitoring.store import MonitorStore

NOW = datetime(2026, 12, 1, 10, 0, 0, tzinfo=UTC)
HOST = "corp-endpoint.example.net"


# ---- fakes ---------------------------------------------------------------------------------------
def _store(*, simulated: bool = False) -> MonitorStore:
    wall = [NOW - timedelta(seconds=120)]
    store = MonitorStore(is_simulated=simulated, wall_clock=lambda: wall[0])
    for i in range(120):  # one sample a second for the last two minutes
        wall[0] = NOW - timedelta(seconds=119 - i)
        cpu = 40.0 if i < 60 else 90.0 + (i % 3)  # 90, 91, 92 in the last minute
        store.update_cpu_memory(CpuReading(percent=cpu, logical_cores=8),
                                MemoryReading(total_gb=16.0, available_gb=4.26, used_gb=11.74, percent=73.36))
    chrome = ProcessInfo(pid=4242, name="chrome.exe", cpu_percent=31.26, memory_mb=1800.44)
    teams = ProcessInfo(pid=5151, name="Teams.exe", cpu_percent=12.04, memory_mb=3100.77)
    python = ProcessInfo(pid=6161, name="python.exe", cpu_percent=1.0, memory_mb=900.0, detail="leaky.py")
    growth = [MemoryGrowth(pid=6161, name="python.exe", start_mb=300.0, current_mb=900.0, rate_mb_per_min=42.37,
                           observed_seconds=600.0, samples=60, detail="leaky.py"),
              MemoryGrowth(pid=7777, name="ghost.exe", start_mb=100.0, current_mb=400.0, rate_mb_per_min=12.0,
                           observed_seconds=600.0, samples=60)]
    store.update_processes([chrome, teams, python], [teams, chrome, python], total=210, restricted=3, growth=growth)
    store.update_disks([DiskUsage(mount="C:\\", used_gb=440.55, total_gb=475.0, free_gb=34.45),
                        DiskUsage(mount="D:\\Mounts\\alice", used_gb=10.0, total_gb=100.0, free_gb=90.0)], None, [])
    for i, (state, latency, loss) in enumerate([(NetworkState.ONLINE, 21.44, 0.0),
                                                (NetworkState.DEGRADED, 480.26, 33.33)]):
        store.update_network(NetworkReport(state=state, checked_at=NOW - timedelta(seconds=20 - 10 * i),
                                           endpoint=HOST, latency_ms=latency, connection_loss_percent=loss,
                                           attempts=3, dns_ok=True, reference_reachable=True,
                                           detail=f"checked {HOST}"))
    return store


def _evidence(*, simulated: bool = False) -> EvidenceSnapshot:
    return EvidenceSnapshot(
        taken_at=NOW, sampling_started_at=NOW - timedelta(seconds=30), sampling_duration_s=30.0, sample_count=30,
        cpu_percent_avg=80.0, cpu_percent_max=95.0, cpu=CpuReading(percent=80.0),
        memory=MemoryReading(total_gb=16.0, available_gb=4.26, used_gb=11.74, percent=73.36),
        disks=[DiskUsage(mount="C:\\", used_gb=440.55, total_gb=475.0, free_gb=34.45)], disk_io=None,
        network=None, top_cpu_processes=[], top_memory_processes=[], memory_growth=[], restricted_process_count=0,
        errors=[], is_simulated=simulated, simulated_scenarios=[])


class FakeEngine:
    def __init__(self, ev: EvidenceSnapshot | None) -> None:
        self.ev = ev
        self.scans = 0

    def current_evidence(self) -> EvidenceSnapshot | None:
        return self.ev

    def scan_disk(self, ev: EvidenceSnapshot):  # noqa: ANN201
        self.scans += 1
        return (TempScanResult(reclaimable_bytes=int(3.456 * 1024**3), files=812, older_than_days=1, complete=True),
                (57, int(2.04 * 1024**3)))


def _rules(lang: str = "en") -> Diagnosis:
    cpu = RuleFinding(rule_id="cpu", category=IssueCategory.HIGH_CPU, triggered=True, severity=Severity.HIGH,
                      confidence=0.8312, contributing_factor=t("factor.cpu_process", lang, name="chrome.exe"),
                      contributing_factor_key="factor.cpu_process", factor_params={"name": "chrome.exe"},
                      recommended_action_id="close_app", action_params={"pid": 4242, "name": "chrome.exe"})
    mem = RuleFinding(rule_id="memory", category=IssueCategory.HIGH_MEMORY, triggered=True, severity=Severity.LOW,
                      confidence=0.4, contributing_factor_key="factor.memory_general")
    disk = RuleFinding(rule_id="disk", category=IssueCategory.LOW_DISK, triggered=False, severity=Severity.NONE,
                       confidence=0.0)
    return Diagnosis(issue_category=IssueCategory.HIGH_CPU, severity=Severity.HIGH,
                     likely_contributing_factor=cpu.contributing_factor, confidence=0.8312,
                     recommended_action_id="close_app", action_params={"pid": 4242, "name": "chrome.exe"},
                     explanation="x", language=lang, findings=[cpu, mem, disk])


FOLDER_MOUNT = "D:\\Mounts\\Data"


def _disk_rules(lang: str = "en") -> Diagnosis:
    """The disk rule triggered on a disk mounted in a folder (its factor carries the mount path)."""
    disk = RuleFinding(rule_id="disk", category=IssueCategory.LOW_DISK, triggered=True, severity=Severity.HIGH,
                       confidence=0.7, contributing_factor=t("factor.disk_low", lang, mount=FOLDER_MOUNT),
                       contributing_factor_key="factor.disk_low", factor_params={"mount": FOLDER_MOUNT},
                       recommended_action_id="clean_temp_files", action_params={"older_than_days": 1})
    return Diagnosis(issue_category=IssueCategory.LOW_DISK, severity=Severity.HIGH,
                     likely_contributing_factor=disk.contributing_factor, confidence=0.7,
                     recommended_action_id="clean_temp_files", action_params={"older_than_days": 1},
                     explanation="x", language=lang, findings=[disk])


def _box(*, alias: bool = True, lang: str = "en", simulated: bool = False, store: MonitorStore | None = None,
         ev: EvidenceSnapshot | None | str = "default", rules=_rules, **kw: object) -> ToolBox:  # noqa: ANN001
    store = store if store is not None else _store(simulated=simulated)
    ev = _evidence(simulated=simulated) if ev == "default" else ev
    kw.setdefault("startup", lambda: ["OneDrive", "Slack", "Spotify"])
    kw.setdefault("updates", lambda days: [{"kb": "KB5034123", "installed_on": "2026-11-28"}])
    kw.setdefault("uptime", lambda: 50.27)
    return ToolBox(FakeEngine(ev), lambda: store, SubjectAliaser(enabled=alias), lambda: rules(lang), lang,
                   now=lambda: NOW, **kw)


# ---- names, ids, declarations ----------------------------------------------------------------------
def test_tool_names_exact_order() -> None:
    assert TOOL_NAMES == ("get_health_summary", "get_metric_history", "get_top_processes", "get_disk_details",
                          "check_network", "get_startup_apps", "get_recent_updates", "get_uptime", "run_rules",
                          "propose_fix", "ask_user", "finish")


def _check_schema(schema: dict) -> None:
    allowed = {"type", "properties", "required", "enum", "minimum", "maximum", "maxLength", "items",
               "description"}
    assert set(schema) <= allowed, schema
    assert schema["type"] in {"object", "string", "integer", "number", "array", "boolean"}
    for sub in schema.get("properties", {}).values():
        _check_schema(sub)
    if "items" in schema:
        _check_schema(schema["items"])
    for req in schema.get("required", []):
        assert req in schema["properties"]


def test_declarations_are_simple_json_schema() -> None:
    decls = declarations(interactive=True)
    assert [d["name"] for d in decls] == list(TOOL_NAMES)
    for d in decls:
        assert set(d) == {"name", "description", "parameters"}
        assert d["description"] and len(d["description"]) <= 400
        assert d["parameters"]["type"] == "object"
        _check_schema(d["parameters"])
        json.dumps(d)
    by = {d["name"]: d["parameters"] for d in decls}
    hist = by["get_metric_history"]["properties"]
    assert hist["metric"]["enum"] == ["cpu", "memory"]
    assert (hist["seconds"]["minimum"], hist["seconds"]["maximum"]) == (30, 600)
    top = by["get_top_processes"]["properties"]
    assert top["sort_by"]["enum"] == ["cpu", "memory"]
    assert (top["limit"]["minimum"], top["limit"]["maximum"]) == (1, 8)
    upd = by["get_recent_updates"]["properties"]["days"]
    assert (upd["minimum"], upd["maximum"]) == (1, 30)
    assert set(by["propose_fix"]["properties"]) == {"action_id", "target", "reason", "evidence_ids"}
    assert by["propose_fix"]["properties"]["evidence_ids"]["items"]["type"] == "string"
    assert by["ask_user"]["properties"]["question"]["maxLength"] == 300
    fin = by["finish"]["properties"]
    assert set(fin) == {"category", "summary", "factor", "explanation", "summary_en", "factor_en",
                        "explanation_en", "evidence_ids", "limitations"}
    assert fin["category"]["enum"] == [c.value for c in IssueCategory]


def test_ask_user_absent_when_not_interactive() -> None:
    names = [d["name"] for d in declarations(interactive=False)]
    assert "ask_user" not in names
    assert names == [n for n in TOOL_NAMES if n != "ask_user"]


def test_ids_are_sequential_per_toolbox() -> None:
    box = _box()
    a = box.run("get_uptime", {})
    b = box.run("get_health_summary", {})
    assert isinstance(a, ToolResult) and (a.id, b.id) == ("t1", "t2")
    assert a.name == "get_uptime" and box.results == [a, b]
    assert _box().run("get_uptime", {}).id == "t1"


def test_unknown_tool_is_an_error() -> None:
    box = _box()
    res = box.run("format_disk", {})
    assert "error" in res.data
    assert "error" in box.run("finish", {}).data  # not a read-only tool: handled by the loop, not here


# ---- each tool -------------------------------------------------------------------------------------
def test_health_summary_shape_and_rounding() -> None:
    data = _box().run("get_health_summary", {}).data
    assert data["cpu_percent"] == 92.0  # the last reading
    assert data["memory_percent"] == 73.4 and data["memory_available_gb"] == 4.3
    assert data["memory_total_gb"] == 16.0
    assert data["drives"][0] == {"drive": "C:", "free_gb": 34.5, "total_gb": 475.0, "free_percent": 7.3}
    assert data["drives"][1]["drive"] == "drive 2"  # a folder mount is not sent as a path
    assert data["network_state"] == "degraded"


def test_health_summary_without_measurements() -> None:
    store = MonitorStore(is_simulated=False)
    assert "error" in _box(store=store).run("get_health_summary", {}).data


def test_metric_history_stats() -> None:
    data = _box().run("get_metric_history", {"metric": "cpu", "seconds": 60}).data
    assert data["metric"] == "cpu" and data["seconds"] == 60
    assert data["samples"] == 61  # inclusive window
    assert data["max"] == 92.0 and data["mean"] == pytest.approx(90.5, abs=0.6)
    assert data["p90"] == 92.0
    assert data["seconds_covered"] == 60.0
    mem = _box().run("get_metric_history", {"metric": "memory", "seconds": 600}).data
    assert mem["metric"] == "memory" and mem["max"] == 73.4 and mem["samples"] == 120


def test_metric_history_clamps_args() -> None:
    box = _box()
    low = box.run("get_metric_history", {"metric": "cpu", "seconds": 5}).data
    assert low["seconds"] == 30
    high = box.run("get_metric_history", {"metric": "gpu", "seconds": 99999}).data
    assert high["seconds"] == 600 and high["metric"] == "cpu"
    junk = box.run("get_metric_history", {"seconds": "lots"}).data
    assert junk["seconds"] in range(30, 601) and junk["metric"] == "cpu"


def test_top_processes_aliased_by_cpu() -> None:
    box = _box()
    data = box.run("get_top_processes", {"sort_by": "cpu", "limit": 2}).data
    procs = data["processes"]
    assert [p["name"] for p in procs] == ["application A", "application B"]
    assert procs[0]["cpu_percent_of_total"] == 31.3 and procs[0]["memory_mb"] == 1800.4
    assert procs[0]["memory_percent_of_ram"] == 11.0  # 1800.44 MB of 16 GB
    assert "memory_growth_mb_per_min" not in procs[0]
    assert box.process_index["application A"].pid == 4242
    assert box.process_index["application B"].pid == 5151


def test_top_processes_by_memory_include_growth() -> None:
    box = _box()
    procs = box.run("get_top_processes", {"sort_by": "memory", "limit": 8}).data["processes"]
    assert [p["memory_mb"] for p in procs] == [3100.8, 1800.4, 900.0, 400.0]
    leaky = procs[2]
    assert leaky["memory_growth_mb_per_min"] == 42.4
    # A growing process outside the top lists is still a candidate (as in the memory rule).
    assert procs[3]["memory_growth_mb_per_min"] == 12.0
    assert box.process_index[procs[3]["name"]].pid == 7777
    assert box.process_index[leaky["name"]].pid == 6161


def test_top_processes_without_aliasing_and_clamped() -> None:
    box = _box(alias=False)
    procs = box.run("get_top_processes", {"sort_by": "bogus", "limit": 0}).data["processes"]
    assert len(procs) == 1 and procs[0]["name"] == "chrome.exe"  # cpu, limit clamped to 1
    assert box.process_index == {"chrome.exe": box.process_index["chrome.exe"]}
    many = box.run("get_top_processes", {"sort_by": "memory", "limit": 50}).data["processes"]
    assert "python.exe (leaky.py)" in [p["name"] for p in many]  # the label the rules use


def test_aliases_stable_across_tools() -> None:
    aliaser = SubjectAliaser(enabled=True)
    store = _store()
    box = ToolBox(FakeEngine(_evidence()), lambda: store, aliaser, _rules, "en", now=lambda: NOW,
                  startup=lambda: ["chrome.exe", "Slack"], updates=lambda d: [], uptime=lambda: 1.0)
    first = box.run("get_top_processes", {"sort_by": "cpu", "limit": 1}).data["processes"][0]["name"]
    apps = box.run("get_startup_apps", {}).data["apps"]
    assert apps == [first, "application B"]
    assert aliaser.reverse[first] == "chrome.exe"


def test_disk_details() -> None:
    data = _box().run("get_disk_details", {}).data
    assert data["drives"][0] == {"drive": "C:", "free_gb": 34.5, "total_gb": 475.0, "free_percent": 7.3}
    assert data["old_temp_files_gb"] == 3.5 and data["old_temp_files_older_than_days"] == 1
    assert data["temp_scan_complete"] is True
    assert data["recycle_bin_gb"] == 2.0 and data["recycle_bin_items"] == 57


def test_disk_details_without_evidence() -> None:
    assert "error" in _box(ev=None).run("get_disk_details", {}).data


def test_check_network() -> None:
    data = _box().run("check_network", {}).data
    assert data["state"] == "degraded" and data["latency_ms"] == 480.3
    assert data["failed_attempt_percent"] == 33.3
    assert [c["state"] for c in data["recent_checks"]] == ["online", "degraded"]
    assert data["recent_checks"][0]["seconds_ago"] == 20.0


def test_startup_apps_aliased_and_plain() -> None:
    data = _box().run("get_startup_apps", {}).data
    assert data == {"count": 3, "apps": ["application A", "application B", "application C"]}
    assert _box(alias=False).run("get_startup_apps", {}).data["apps"] == ["OneDrive", "Slack", "Spotify"]


def test_recent_updates_clamps_days() -> None:
    seen: list[int] = []
    box = _box(updates=lambda days: seen.append(days) or [{"kb": "KB5034123", "installed_on": "2026-11-28"}])
    data = box.run("get_recent_updates", {"days": 365}).data
    box.run("get_recent_updates", {"days": -4})
    box.run("get_recent_updates", {})
    assert seen[:2] == [30, 1] and 1 <= seen[2] <= 30
    assert data == {"days": 30, "count": 1, "updates": [{"kb": "KB5034123", "installed_on": "2026-11-28"}]}


def test_uptime() -> None:
    assert _box().run("get_uptime", {}).data == {"hours_since_boot": 50.3}


def test_simulated_evidence_uses_simulated_probes() -> None:
    def boom(*_a: object) -> list:
        raise AssertionError("real probe called in demo mode")

    box = _box(simulated=True, startup=boom, updates=boom, uptime=boom)
    assert box.run("get_startup_apps", {}).data["count"] == 3
    assert box.run("get_recent_updates", {"days": 30}).data["updates"][0]["kb"] == "KB0000002"
    assert box.run("get_uptime", {}).data["hours_since_boot"] == 72.5
    assert all(r.data.get("simulated") is True for r in box.results)


def test_run_rules_english_and_aliased() -> None:
    data = _box().run("run_rules", {}).data
    assert data == {"categories_found": ["high_cpu", "high_memory"], "main_category": "high_cpu",
                    "factor_en": t("factor.cpu_process", "en", name="application A"),
                    "recommended_action": "close_app", "confidence": 0.83}


def test_run_rules_si_gives_english_with_real_names_when_sharing() -> None:
    data = _box(alias=False, lang="si").run("run_rules", {}).data
    assert data["factor_en"] == t("factor.cpu_process", "en", name="chrome.exe")


def test_run_rules_no_issue() -> None:
    nothing = Diagnosis(issue_category=IssueCategory.NO_ISSUE_DETECTED, severity=Severity.NONE,
                        likely_contributing_factor="none", confidence=0.6, explanation="x", language="en")
    box = ToolBox(FakeEngine(_evidence()), _store, SubjectAliaser(True), lambda: nothing, "en", now=lambda: NOW)
    data = box.run("run_rules", {}).data
    assert data["categories_found"] == [] and data["main_category"] == "no_issue_detected"
    assert data["recommended_action"] is None and data["factor_en"] == t("factor.none", "en")


def test_tool_failure_becomes_error_result() -> None:
    def broken():  # noqa: ANN202
        raise RuntimeError("boom at C:\\Users\\alice")

    box = ToolBox(FakeEngine(_evidence()), broken, SubjectAliaser(True), _rules, "en", now=lambda: NOW)
    res = box.run("get_health_summary", {})
    assert "error" in res.data and "alice" not in json.dumps(res.data)


# ---- review fixes ----------------------------------------------------------------------------------
def _same_name_store() -> MonitorStore:
    store = MonitorStore(is_simulated=False, wall_clock=lambda: NOW)
    store.update_cpu_memory(CpuReading(percent=50.0), MemoryReading(total_gb=16.0, available_gb=8.0, used_gb=8.0,
                                                                    percent=50.0))
    busy = ProcessInfo(pid=101, name="chrome.exe", cpu_percent=40.0, memory_mb=300.0)
    big = ProcessInfo(pid=102, name="chrome.exe", cpu_percent=3.0, memory_mb=2000.0)
    other = ProcessInfo(pid=103, name="Teams.exe", cpu_percent=10.0, memory_mb=500.0)
    store.update_processes([busy, other, big], [big, other, busy], total=50, restricted=0, growth=[])
    return store


def test_same_name_processes_grouped_by_alias() -> None:
    box = _box(store=_same_name_store())
    rows = box.run("get_top_processes", {"sort_by": "cpu", "limit": 8}).data["processes"]
    assert [r["name"] for r in rows] == ["application A", "application B"]
    assert rows[0]["instances"] == 2 and rows[0]["cpu_percent_of_total"] == 40.0
    assert rows[0]["memory_mb"] == 300.0  # the heaviest instance's own values, not sums
    assert "instances" not in rows[1]
    assert box.heaviest("application A", "cpu").pid == 101
    assert box.heaviest("application A", "memory").pid == 102
    assert box.process_index["application A"].pid == 101
    assert box.heaviest("application Z", "cpu") is None


def test_same_name_memory_sort_picks_by_memory() -> None:
    box = _box(store=_same_name_store())
    rows = box.run("get_top_processes", {"sort_by": "memory", "limit": 1}).data["processes"]
    assert rows == [{"name": "application A", "cpu_percent_of_total": 3.0, "memory_mb": 2000.0,
                     "memory_percent_of_ram": 12.2, "instances": 2}]
    assert box.process_index["application A"].pid == 102
    assert box.heaviest("application A", "cpu").pid == 101


def test_run_rules_disk_folder_mount_not_sent() -> None:
    data = _box(rules=_disk_rules).run("run_rules", {}).data
    assert data["factor_en"] == t("factor.disk_low", "en", mount="drive 1")
    assert "Mounts" not in data["factor_en"] and "\\" not in data["factor_en"]
    assert _box(rules=lambda lang: _rules(lang)).run("run_rules", {}).data["factor_en"] == t(
        "factor.cpu_process", "en", name="application A")


def test_run_rules_drive_letter_mount_kept() -> None:
    def rules(lang: str) -> Diagnosis:
        d = _disk_rules(lang)
        finding = d.findings[0].model_copy(update={"factor_params": {"mount": "C:\\"}})
        return d.model_copy(update={"findings": [finding]})

    assert _box(rules=rules).run("run_rules", {}).data["factor_en"] == t("factor.disk_low", "en", mount="C:")


def test_simulated_updates_respect_days() -> None:
    box = _box(simulated=True)
    week = box.run("get_recent_updates", {"days": 7}).data
    month = box.run("get_recent_updates", {"days": 30}).data
    assert [u["kb"] for u in week["updates"]] == ["KB0000002"] and week["count"] == 1
    assert [u["kb"] for u in month["updates"]] == ["KB0000002", "KB0000001"]


def test_invalid_choice_args_get_a_note() -> None:
    box = _box()
    hist = box.run("get_metric_history", {"metric": "gpu", "seconds": 60}).data
    assert hist["metric"] == "cpu" and hist["note"] == "unknown metric 'gpu', used cpu"
    top = box.run("get_top_processes", {"sort_by": "disk", "limit": 2}).data
    assert top["sort_by"] == "cpu" and top["note"] == "unknown sort_by 'disk', used cpu"
    assert "note" not in box.run("get_metric_history", {"metric": "memory", "seconds": 60}).data
    assert "note" not in box.run("get_top_processes", {"sort_by": "memory", "limit": 2}).data


def test_disk_scan_cached_per_toolbox() -> None:
    box = _box()
    first = box.run("get_disk_details", {}).data
    second = box.run("get_disk_details", {}).data
    assert first == second
    assert box._engine.scans == 1  # noqa: SLF001


# ---- privacy & numbers ------------------------------------------------------------------------------
def _all_results(alias: bool, rules=_rules) -> list[ToolResult]:  # noqa: ANN001
    box = _box(alias=alias, rules=rules)
    for name in TOOL_NAMES[:9]:
        box.run(name, {"sort_by": "memory", "limit": 8} if name == "get_top_processes" else {})
    box.run("get_top_processes", {"sort_by": "cpu", "limit": 8})
    return box.results


@pytest.mark.parametrize("rules", [_rules, _disk_rules])
@pytest.mark.parametrize("alias", [True, False])
def test_no_identifiers_in_results(alias: bool, rules) -> None:  # noqa: ANN001
    bad_keys = {"pid", "path", "endpoint", "host", "hostname", "user", "username", "mount", "detail"}

    def walk(value: object) -> None:
        if isinstance(value, dict):
            assert not set(value) & bad_keys, value
            for v in value.values():
                walk(v)
        elif isinstance(value, list):
            for v in value:
                walk(v)
        elif isinstance(value, str):
            assert "\\" not in value and "/" not in value, value
            assert HOST not in value and "alice" not in value.lower()

    results = _all_results(alias, rules)
    assert len(results) == 10
    assert "Mounts" not in json.dumps([r.data for r in results])
    for res in results:
        assert "error" not in res.data, res
        walk(res.data)
        text = json.dumps(res.data)
        for pid in ("4242", "5151", "6161", "7777"):
            assert pid not in text
        if alias:
            assert "chrome" not in text.lower() and "teams" not in text.lower() and "slack" not in text.lower()


def test_all_numbers() -> None:
    box = _box()
    box.run("get_top_processes", {"sort_by": "cpu", "limit": 3})
    box.run("get_recent_updates", {"days": 7})
    box.run("get_uptime", {})
    nums = box.all_numbers()
    assert {31.3, 1800.4, 50.3, 5034123.0, 2026.0, 11.0, 28.0} <= nums
    assert 4242.0 not in nums
    assert all(isinstance(n, float) for n in nums)
    assert not any(isinstance(n, bool) for n in nums)


# ---- catalog ---------------------------------------------------------------------------------------
def test_step_keys_exist_in_all_languages() -> None:
    placeholder = re.compile(r"\{(\w+)\}")
    keys = [step_key(n) for n in TOOL_NAMES[:9]] + [step_key("propose_fix"), "agent.thinking", "agent.fallback",
                                                     "agent.budget"]
    assert step_key("get_uptime") == "agent.step.get_uptime"
    for key in keys:
        entry = MESSAGES[key]
        assert set(entry) == {"en", "si", "ta"}, key
        assert set(placeholder.findall(entry["si"])) == set(placeholder.findall(entry["en"])), key
        assert set(placeholder.findall(entry["ta"])) == set(placeholder.findall(entry["en"])), key
        assert re.search("[\u0D80-\u0DFF]", entry["si"]) and re.search("[\u0B80-\u0BFF]", entry["ta"]), key
    assert t("agent.thinking", "en") == "Investigating…"
    assert t("agent.fallback", "en", reason="timeout") == (
        "The Gemini agent couldn't finish (timeout); showing the rule-based diagnosis.")
    assert t("agent.budget", "en") == (
        "Today's Gemini agent budget is used up; using the built-in rules until tomorrow.")


# ---- engine wrappers -------------------------------------------------------------------------------
def test_engine_current_evidence_and_scan_disk() -> None:
    ev = _evidence()
    calls: list[str] = []
    scan = TempScanResult(reclaimable_bytes=10, files=1, older_than_days=1, complete=True)
    engine = DiagnosticEngine(lambda: ev, lambda: None,  # type: ignore[arg-type]
                              temp_scanner=lambda: calls.append("temp") or scan,
                              recycle_bin=lambda: calls.append("bin") or (3, 400))
    assert engine.current_evidence() is ev
    assert engine.scan_disk(ev) == (scan, (3, 400))
    assert calls == ["temp", "bin"]
    nothing = DiagnosticEngine(lambda: ev, lambda: None)  # type: ignore[arg-type]
    assert nothing.scan_disk(ev) == (None, None)


# ---- fix wave: fresh readings per investigation, one disk scan per turn, declared limits -----------
def test_new_investigation_clears_readings_but_keeps_aliases_and_ids() -> None:
    box = _box()
    box.run("get_top_processes", {"sort_by": "cpu", "limit": 8})  # t1
    box.run("get_disk_details", {})  # t2
    chrome = next(a for a, real in box.aliaser.reverse.items() if real == "chrome.exe")
    assert box.heaviest(chrome, "cpu") is not None
    box.new_investigation()
    assert box.results == [] and box.process_index == {} and box.heaviest(chrome, "cpu") is None
    assert box.all_numbers() == set()
    assert box.aliaser.reverse[chrome] == "chrome.exe"  # the same alias means the same app all conversation
    assert box.run("get_uptime", {}).id == "t3"  # ids never repeat in a conversation
    box.run("get_disk_details", {})
    assert box._engine.scans == 2  # noqa: SLF001 - the disk is measured again for the new problem


def test_finish_declared_lengths_never_exceed_enforced() -> None:
    from app.agent.validate import _EN_LIMITS, _LOCAL_LIMITS

    fin = {d["name"]: d for d in declarations(interactive=True)}["finish"]["parameters"]["properties"]
    for name in _LOCAL_LIMITS:  # the localized fields are enforced with the English limits in English
        enforced = min(_LOCAL_LIMITS[name][1], _EN_LIMITS[f"{name}_en"][1])
        assert fin[name]["maxLength"] <= enforced, name
    for name, (_, high) in _EN_LIMITS.items():
        assert fin[name]["maxLength"] <= high, name


def test_disk_details_reuse_the_rules_scan_once_per_turn() -> None:
    from app.config import load_settings
    from app.diagnosis.engine import SharedDiskScan

    ev = _evidence()  # C: has 7 % free: the disk rule measures the temp folder
    temp_calls: list[int] = []
    bin_calls: list[int] = []
    scan = TempScanResult(reclaimable_bytes=int(3.456 * 1024**3), files=812, older_than_days=1, complete=True)
    settings = load_settings({})
    engine = DiagnosticEngine(lambda: ev, lambda: settings, providers=lambda s: [],
                              temp_scanner=lambda: temp_calls.append(1) or scan,
                              recycle_bin=lambda: bin_calls.append(1) or (3, 400))
    engine.min_sampling_s = 0
    store = _store()
    box = ToolBox(engine, lambda: store, SubjectAliaser(enabled=True), lambda: _rules(), "en", now=lambda: NOW)

    shared = SharedDiskScan(engine)
    box.use_disk_scan(shared)
    diagnosis = engine.diagnose("my disk is full", "en", disk_scan=shared)
    assert diagnosis.issue_category is IssueCategory.LOW_DISK
    data = box.run("get_disk_details", {}).data
    assert data["old_temp_files_gb"] == 3.5 and data["recycle_bin_items"] == 3
    assert len(temp_calls) == 1 and len(bin_calls) == 1  # one scan for the rules and the tool together

    shared2 = SharedDiskScan(engine)  # the next turn measures again, once
    box.use_disk_scan(shared2)
    box.run("get_disk_details", {})
    engine.diagnose("still full", "en", disk_scan=shared2)
    assert len(temp_calls) == 2


def test_simulated_updates_are_recent_whatever_the_date() -> None:
    later = datetime(2031, 3, 2, 9, 0, tzinfo=UTC)
    store = _store(simulated=True)
    box = ToolBox(FakeEngine(_evidence(simulated=True)), lambda: store, SubjectAliaser(enabled=True),
                  lambda: _rules(), "en", now=lambda: later)
    data = box.run("get_recent_updates", {"days": 14}).data  # the default window
    assert [u["installed_on"] for u in data["updates"]] == ["2031-02-27", "2031-02-19"]
