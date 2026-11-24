"""Safe action engine: registry, process safety, dry runs, approvals, execution, temp cleanup, audit.

These tests prove that unsafe actions are rejected and that nothing runs without a valid,
matching, unexpired, single-use human approval.
"""

from __future__ import annotations

import json
import os
import re
import stat
import time
from datetime import timedelta
from pathlib import Path

import pytest

from app.actions import temp_cleanup
from app.actions.approvals import ApprovalError, ApprovalManager
from app.actions.executor import ActionExecutor
from app.actions.models import ActionStatus, ProcessIdentity
from app.actions.preview import ActionPreviewer
from app.actions.process_safety import PROTECTED_NAMES
from app.actions.registry import ActionId, registry
from app.core.models import MemoryGrowth, RiskLevel, utc_now
from app.database.db import Database
from app.database.repositories import AuditLogRepository, DiagnosticSessionRepository, FixHistoryRepository
from app.i18n import MESSAGES
from tests.diag_helpers import evidence
from tests.fakes import ME, FakeActionOps as FakeOps

GB = 1024**3


class Clock:
    def __init__(self) -> None:
        self.now = utc_now()

    def __call__(self):  # noqa: ANN204
        return self.now


@pytest.fixture
def ops(tmp_path: Path) -> FakeOps:
    temp = tmp_path / "Temp"
    temp.mkdir()
    return FakeOps([temp])


@pytest.fixture
def ax(db: Database, ops: FakeOps):  # noqa: ANN201
    clock = Clock()
    growth = MemoryGrowth(pid=200, name="leaky.exe", start_mb=400, current_mb=1500, rate_mb_per_min=110,
                          observed_seconds=600, samples=300)
    ev_holder = {"ev": evidence(mem_pct=93, growth=[growth])}
    audit, fixes = AuditLogRepository(db), FixHistoryRepository(db)
    previewer = ActionPreviewer(lambda simulated: ops, lambda: ev_holder["ev"])
    approvals = ApprovalManager(clock=clock)
    executor = ActionExecutor(previewer, approvals, lambda simulated: ops, audit, fixes, lambda: ev_holder["ev"])
    DiagnosticSessionRepository(db).create("s1", "slow")
    return {"x": executor, "ops": ops, "clock": clock, "audit": audit, "fixes": fixes, "ev": ev_holder, "db": db}


def run(ax, action_id: str, params: dict):  # noqa: ANN001, ANN201
    """Preview → approve (button) → execute."""
    x = ax["x"]
    preview = x.preview(action_id, params, why="test", session_id="s1")
    approval = x.approve(preview)
    return preview, x.execute(approval.approval_id, preview)


def events(ax) -> list[str]:  # noqa: ANN001
    return [e.event_type for e in reversed(ax["audit"].list_recent(200))]


def changes(ops: FakeOps) -> list[tuple]:
    return [c for c in ops.calls if c[0] in ("request_close", "terminate", "clean_temp", "empty_recycle_bin",
                                             "flush_dns")]


# --- registry ----------------------------------------------------------------------------------------


def test_registry_definitions_are_complete() -> None:
    assert {a.value for a in ActionId} == {"close_app", "end_leaking_process", "clean_temp_files",
                                           "empty_recycle_bin", "flush_dns", "create_it_ticket"}
    for action_id, d in registry().items():
        assert d.id is action_id and isinstance(d.risk, RiskLevel)
        assert d.preconditions, action_id
        assert callable(d.preview) and callable(d.execute)
        for key in (d.display_name_key, d.description_key, d.recovery_key):
            assert set(MESSAGES[key]) == {"en", "si", "ta"}, key
        if d.executable:
            assert d.verification, action_id


def test_unknown_action_is_refused_and_cannot_be_approved(ax) -> None:
    x = ax["x"]
    preview = x.preview("run_powershell", {"script": "Remove-Item C:\\ -Recurse"})
    assert not preview.can_approve and preview.blocked_codes == ["block.unknown_action"]
    with pytest.raises(ApprovalError):
        x.approve(preview)
    assert x.execute("forged-approval-id", preview).status is ActionStatus.BLOCKED
    assert changes(ax["ops"]) == []


@pytest.mark.parametrize("params", [
    {"pid": -1, "name": "chrome.exe"},
    {"pid": 4, "name": "chrome.exe"},  # reserved system PID
    {"pid": 100},  # PID alone is never enough
    {"pid": 100, "name": "C:\\Windows\\System32\\chrome.exe"},  # names, not paths
    {"pid": 100, "name": "chrome.exe", "command": "taskkill /F /IM *"},  # unknown field
    {"pid": "100; rm -rf", "name": "chrome.exe"},
])
def test_invalid_parameters_are_blocked(ax, params: dict) -> None:
    preview = ax["x"].preview("close_app", params)
    assert preview.blocked_codes == ["block.invalid_params"] and not preview.can_approve


# --- process safety -------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["svchost.exe", "lsass.exe", "csrss.exe", "winlogon.exe", "explorer.exe",
                                  "MsMpEng.exe", "CSFalconService.exe", "avp.exe", "SentinelAgent.exe",
                                  "SecurityHealthService.exe", "dwm.exe", "unstuck.exe"])
def test_protected_names_are_on_the_denylist(name: str) -> None:
    assert name.lower() in PROTECTED_NAMES


@pytest.mark.parametrize(("pid", "name", "code"), [
    (300, "svchost.exe", "block.protected"),
    (400, "MsMpEng.exe", "block.protected"),
    (600, "svc.exe", "block.service"),
    (500, "other.exe", "block.other_user"),
    (800, "secret.exe", "block.other_user"),  # owner unreadable → treated as protected
    (900, "unstuck.exe", "block.protected"),
    (950, "python.exe", "block.own"),  # Unstuck's own process
    (12345, "ghost.exe", "block.not_running"),
    (100, "notepad.exe", "block.name_mismatch"),
])
def test_unsafe_process_targets_are_blocked(ax, pid: int, name: str, code: str) -> None:
    for action in ("close_app", "end_leaking_process"):
        preview = ax["x"].preview(action, {"pid": pid, "name": name})
        assert code in preview.blocked_codes, (action, preview.blocked_codes)
        with pytest.raises(ApprovalError):
            ax["x"].approve(preview)
    assert changes(ax["ops"]) == []


def test_pid_reuse_after_approval_blocks_execution(ax) -> None:
    x, ops = ax["x"], ax["ops"]
    preview = x.preview("close_app", {"pid": 100, "name": "chrome.exe"})
    approval = x.approve(preview)
    ops.procs[100][1] = 1234.5  # same PID and name, different process (restarted)
    result = x.execute(approval.approval_id, preview)
    assert result.status is ActionStatus.BLOCKED
    assert changes(ops) == []
    assert "action.blocked" in events(ax)


# --- A. graceful close ----------------------------------------------------------------------------------


def test_close_app_is_graceful_and_recorded(ax) -> None:
    preview, result = run(ax, "close_app", {"pid": 100, "name": "chrome.exe"})
    assert preview.what_will_happen and preview.affected == ["chrome.exe (process ID 100)"]
    assert preview.expected_benefit.startswith("Frees about 1500 MB") and preview.consequences
    assert result.status is ActionStatus.SUCCEEDED and result.message == "chrome.exe closed."
    assert changes(ax["ops"]) == [("request_close", 100)]  # never terminate
    [row] = ax["fixes"].list_recent()
    assert row.approved and row.action == "Close chrome.exe"
    assert events(ax)[-3:] == ["action.previewed", "action.approved", "action.executed"]


def test_close_app_that_does_not_exit_stops_and_never_forces(ax) -> None:
    ax["ops"].procs[100][4] = False  # e.g. a "save changes?" prompt
    _, result = run(ax, "close_app", {"pid": 100, "name": "chrome.exe"})
    assert result.status is ActionStatus.NEEDS_USER and result.follow_up is None
    assert ("terminate", 100) not in ax["ops"].calls


def test_close_app_without_window_is_blocked(ax) -> None:
    preview = ax["x"].preview("close_app", {"pid": 700, "name": "background.exe"})
    assert preview.blocked_codes == ["block.no_window"]


# --- B. leaking process ----------------------------------------------------------------------------------


def test_end_process_requires_observed_memory_growth(ax) -> None:
    preview = ax["x"].preview("end_leaking_process", {"pid": 100, "name": "chrome.exe"})
    assert preview.blocked_codes == ["block.not_leaking"]


def test_leaking_process_graceful_failure_asks_before_forcing(ax) -> None:
    ops = ax["ops"]
    _, result = run(ax, "end_leaking_process", {"pid": 200, "name": "leaky.exe"})
    assert result.status is ActionStatus.NEEDS_USER and result.follow_up == "force_end"
    assert ("terminate", 200) not in ops.calls  # never forced automatically

    force = ax["x"].preview("end_leaking_process", {"pid": 200, "name": "leaky.exe", "force": True})
    assert force.risk is RiskLevel.HIGH and not force.reversible
    assert any("WILL be lost" in c for c in force.consequences)
    approval = ax["x"].approve(force)  # a separate, explicit approval
    result = ax["x"].execute(approval.approval_id, force)
    assert result.status is ActionStatus.SUCCEEDED and ops.calls.count(("terminate", 200)) == 1


def test_graceful_approval_cannot_be_reused_to_force(ax) -> None:
    x = ax["x"]
    graceful = x.preview("end_leaking_process", {"pid": 200, "name": "leaky.exe"})
    approval = x.approve(graceful)
    force = x.preview("end_leaking_process", {"pid": 200, "name": "leaky.exe", "force": True})
    assert x.execute(approval.approval_id, force).status is ActionStatus.BLOCKED
    assert ("terminate", 200) not in ax["ops"].calls


# --- approvals -------------------------------------------------------------------------------------------


def test_rejecting_never_executes(ax) -> None:
    x, ops = ax["x"], ax["ops"]
    preview = x.preview("close_app", {"pid": 100, "name": "chrome.exe"})
    x.reject(preview)
    assert changes(ops) == [] and 100 in ops.procs
    [row] = ax["fixes"].list_recent()
    assert not row.approved
    assert events(ax)[-1] == "action.rejected"


def test_approval_expires(ax) -> None:
    x, clock = ax["x"], ax["clock"]
    preview = x.preview("close_app", {"pid": 100, "name": "chrome.exe"})
    approval = x.approve(preview)
    clock.now += timedelta(seconds=121)
    result = x.execute(approval.approval_id, preview)
    assert result.status is ActionStatus.BLOCKED and "expired" in result.message
    assert changes(ax["ops"]) == []


def test_stale_preview_cannot_be_approved(ax) -> None:
    preview = ax["x"].preview("close_app", {"pid": 100, "name": "chrome.exe"})
    ax["clock"].now += timedelta(minutes=5)
    with pytest.raises(ApprovalError) as info:
        ax["x"].approve(preview)
    assert info.value.code == "expired"


def test_approval_is_single_use(ax) -> None:
    x = ax["x"]
    ax["ops"].procs[100][4] = False
    preview = x.preview("close_app", {"pid": 100, "name": "chrome.exe"})
    approval = x.approve(preview)
    x.execute(approval.approval_id, preview)
    again = x.execute(approval.approval_id, preview)
    assert again.status is ActionStatus.BLOCKED
    assert ax["ops"].calls.count(("request_close", 100)) == 1


def test_approval_is_bound_to_its_target(ax) -> None:
    x = ax["x"]
    approved = x.preview("close_app", {"pid": 100, "name": "chrome.exe"}, session_id="s1")
    approval = x.approve(approved)
    other = x.preview("close_app", {"pid": 700, "name": "background.exe"})
    assert x.execute(approval.approval_id, other).status is ActionStatus.BLOCKED
    assert changes(ax["ops"]) == []
    assert approval.session_id == "s1" and approval.method == "ui_button"
    assert approval.expires_at == approved.created_at + timedelta(seconds=120)


def test_tampered_preview_is_rejected(ax) -> None:
    x = ax["x"]
    preview = x.preview("close_app", {"pid": 100, "name": "chrome.exe"})
    approval = x.approve(preview)
    forged = preview.model_copy(update={"params": {"pid": 400, "name": "MsMpEng.exe"},
                                        "target": {"pid": 400, "name": "MsMpEng.exe", "create_time": 4000.0}})
    assert x.execute(approval.approval_id, forged).status is ActionStatus.BLOCKED
    assert changes(ax["ops"]) == []


# --- C. temp cleanup (real files) -----------------------------------------------------------------------


def _old(path: Path, days: float = 3) -> Path:
    ts = time.time() - days * 86400
    os.utime(path, (ts, ts))
    return path


def _write(path: Path, size: int = 1000, *, days_old: float | None = 3) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    if days_old is not None:
        _old(path, days_old)
    return path


def _make_temp(root: Path) -> dict[str, Path]:
    files = {
        "old": _write(root / "old.tmp"),
        "nested": _write(root / "cache" / "deep" / "nested.bin"),
        "recent": _write(root / "recent.tmp", days_old=None),
        "readonly": _write(root / "readonly.tmp"),
        "locked": _write(root / "locked.tmp"),
    }
    os.chmod(files["readonly"], stat.S_IREAD)
    return files


def test_temp_cleanup_preview_and_execution(ax, tmp_path: Path) -> None:
    root = tmp_path / "Temp"
    files = _make_temp(root)
    with open(files["locked"], "rb"):  # held open → Windows refuses deletion
        preview = ax["x"].preview("clean_temp_files", {"older_than_days": 1})
        assert preview.estimated_items == 3 and preview.estimated_bytes == 3000  # old, nested, locked
        assert preview.affected == [str(root.resolve())]
        approval = ax["x"].approve(preview)
        result = ax["x"].execute(approval.approval_id, preview)
    assert result.status is ActionStatus.SUCCEEDED
    assert result.details["files"] == 2 and result.details["bytes"] == 2000
    assert result.details["skipped_locked"] == 1
    assert not files["old"].exists() and not files["nested"].exists()
    assert files["recent"].exists() and files["readonly"].exists() and files["locked"].exists()
    assert (root / "cache" / "deep").is_dir()  # directories are never deleted
    os.chmod(files["readonly"], stat.S_IWRITE)


def test_temp_cleanup_never_follows_junctions(ax, tmp_path: Path) -> None:
    _winapi = pytest.importorskip("_winapi")
    root = tmp_path / "Temp"
    precious = tmp_path / "Documents"
    precious.mkdir()
    thesis = precious / "thesis.docx"
    thesis.write_bytes(b"important" * 100)
    _old(thesis)
    _write(root / "junk.tmp")
    _winapi.CreateJunction(str(precious), str(root / "link-to-documents"))
    preview = ax["x"].preview("clean_temp_files", {"older_than_days": 1})
    approval = ax["x"].approve(preview)
    result = ax["x"].execute(approval.approval_id, preview)
    assert thesis.exists(), "a junction inside Temp must never lead to deleting personal files"
    assert result.details["skipped_links"] >= 1 and not (root / "junk.tmp").exists()


def test_temp_cleanup_never_follows_symlinks(ax, tmp_path: Path) -> None:
    root = tmp_path / "Temp"
    target = tmp_path / "outside.txt"
    target.write_bytes(b"keep")
    _old(target)
    try:
        os.symlink(target, root / "link.txt")
    except OSError:
        pytest.skip("creating symlinks needs Developer Mode or admin on Windows")
    ax["x"].execute(ax["x"].approve(p := ax["x"].preview("clean_temp_files", {})).approval_id, p)
    assert target.exists()


def test_file_changed_after_preview_is_skipped(ax, tmp_path: Path) -> None:
    root = tmp_path / "Temp"
    f = _write(root / "a.tmp")
    other = _write(root / "b.tmp")
    preview = ax["x"].preview("clean_temp_files", {"older_than_days": 1})
    approval = ax["x"].approve(preview)
    f.write_bytes(b"now in use again")  # modified after the dry run → no longer old
    result = ax["x"].execute(approval.approval_id, preview)
    assert f.exists() and not other.exists() and result.details["files"] == 1


def test_fresh_dry_run_blocks_when_nothing_is_left(ax, tmp_path: Path) -> None:
    f = _write(tmp_path / "Temp" / "a.tmp")
    preview = ax["x"].preview("clean_temp_files", {"older_than_days": 1})
    approval = ax["x"].approve(preview)
    f.write_bytes(b"touched")
    result = ax["x"].execute(approval.approval_id, preview)
    assert result.status is ActionStatus.BLOCKED and f.exists()


@pytest.mark.parametrize("make", ["documents", "drive_root", "junction"])
def test_unsafe_roots_are_rejected(tmp_path: Path, make: str) -> None:
    if make == "documents":
        root = tmp_path / "Documents"
        root.mkdir()
    elif make == "drive_root":
        root = Path(Path.cwd().anchor)
    else:
        _winapi = pytest.importorskip("_winapi")
        real = tmp_path / "real"
        real.mkdir()
        root = tmp_path / "Temp"
        _winapi.CreateJunction(str(real), str(root))
    with pytest.raises((temp_cleanup.UnsafeRootError, OSError)):
        temp_cleanup.validate_root(root)


def test_nothing_to_clean_is_blocked(ax) -> None:
    preview = ax["x"].preview("clean_temp_files", {"older_than_days": 1})
    assert preview.blocked_codes == ["block.nothing_to_clean"]


# --- D. recycle bin ----------------------------------------------------------------------------------------


def test_recycle_bin_discloses_and_requires_reapproval_if_contents_change(ax) -> None:
    x, ops = ax["x"], ax["ops"]
    preview = x.preview("empty_recycle_bin", {})
    assert "PERMANENTLY delete 12 items (2 GB)" in preview.what_will_happen[0]
    assert not preview.reversible and any("can NOT be restored" in c for c in preview.consequences)
    approval = x.approve(preview)
    ops.recycle = (13, 2 * GB + 5000)  # something new was deleted after the preview
    result = x.execute(approval.approval_id, preview)
    assert result.status is ActionStatus.BLOCKED and ("empty_recycle_bin",) not in ops.calls

    preview = x.preview("empty_recycle_bin", {})
    result = x.execute(x.approve(preview).approval_id, preview)
    assert result.status is ActionStatus.SUCCEEDED and ops.calls.count(("empty_recycle_bin",)) == 1


def test_empty_recycle_bin_is_blocked(ax) -> None:
    ax["ops"].recycle = (0, 0)
    assert ax["x"].preview("empty_recycle_bin", {}).blocked_codes == ["block.recycle_empty"]


# --- DNS, ticket, failures -----------------------------------------------------------------------------------


def test_flush_dns_success_and_failure_are_recorded(ax) -> None:
    _, ok = run(ax, "flush_dns", {})
    assert ok.status is ActionStatus.SUCCEEDED
    ax["ops"].dns_fails = True
    _, failed = run(ax, "flush_dns", {})
    assert failed.status is ActionStatus.FAILED and failed.errors
    executed = [e for e in ax["audit"].list_recent(50) if e.event_type == "action.executed"]
    assert {e.details["status"] for e in executed} == {"succeeded", "failed"}
    assert all(e.details["recovery"] for e in executed)
    statuses = {r.action for r in ax["fixes"].list_recent()}
    assert statuses == {"Flush the DNS cache"}


def test_ticket_action_is_not_executable_yet(ax) -> None:
    preview = ax["x"].preview("create_it_ticket", {})
    assert not preview.can_approve and preview.blocked_codes == ["block.ticket_next_phase"]


def test_audit_record_contains_everything(ax) -> None:
    run(ax, "close_app", {"pid": 100, "name": "chrome.exe"})
    executed = next(e for e in ax["audit"].list_recent(10) if e.event_type == "action.executed")
    d = executed.details
    assert d["approval_id"] and d["approved_at"] and d["action_id"] == "close_app"
    assert d["target"] == {"pid": 100, "name": "chrome.exe", "create_time": 1000.0}
    assert d["dry_run"]["fingerprint"] and d["status"] == "succeeded"
    assert d["errors"] == [] and d["recovery"].startswith("Open chrome.exe again")
    approved = next(e for e in ax["audit"].list_recent(10) if e.event_type == "action.approved")
    assert approved.actor.value == "user" and approved.details["expires_at"]


def test_crashing_action_is_recorded_as_failure(ax, monkeypatch) -> None:
    def boom(identity):  # noqa: ANN001, ANN202
        raise RuntimeError("driver exploded")

    ax["ops"].procs[100][3] = 1
    monkeypatch.setattr(ax["ops"], "request_close", boom)
    _, result = run(ax, "close_app", {"pid": 100, "name": "chrome.exe"})
    assert result.status is ActionStatus.FAILED and "driver exploded" in result.errors[0]


# --- no arbitrary code execution ------------------------------------------------------------------------------


def test_action_code_never_spawns_shells_or_elevates() -> None:
    forbidden = re.compile(r"subprocess|os\.system|os\.popen|powershell|cmd\.exe|ShellExecute|runas|"
                           r"\beval\(|\bexec\(|CreateProcess|os\.startfile", re.IGNORECASE)
    for path in Path("app/actions").glob("*.py"):
        source = "\n".join(line for line in path.read_text(encoding="utf-8").splitlines()
                           if not line.strip().startswith("#"))
        code = re.sub(r'"""[\s\S]*?"""', "", source)  # ignore docstrings
        assert not forbidden.search(code), f"{path} contains {forbidden.search(code).group(0)!r}"


# --- demo (simulated) actions ---------------------------------------------------------------------------------


def test_demo_actions_change_only_the_simulation(db: Database) -> None:
    from app.demo.sim_actions import SimulatedOps
    from app.demo.simulator import Scenario, ScenarioController, SimulatedBackend

    controller = ScenarioController()
    controller.start(Scenario.HIGH_CPU)
    sim = SimulatedOps(SimulatedBackend(controller))
    audit, fixes = AuditLogRepository(db), FixHistoryRepository(db)
    x = ActionExecutor(ActionPreviewer(lambda s: sim), ApprovalManager(), lambda s: sim, audit, fixes)
    preview = x.preview("close_app", {"pid": 7777, "name": "DemoCpuHog.exe"}, simulated=True)
    assert preview.simulated and preview.can_approve
    result = x.execute(x.approve(preview).approval_id, preview)
    assert result.status is ActionStatus.SUCCEEDED and result.simulated and "Simulated" in result.message
    assert not controller.is_active(Scenario.HIGH_CPU)
    assert fixes.list_recent() == []  # demo actions never become history
    assert json.dumps(audit.list_recent(1)[0].details["simulated"]) == "true"
