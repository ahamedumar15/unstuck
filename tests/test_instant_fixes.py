"""Overview "Instant fixes": only fixes the rules found in real measurements, each still previewed,
approved by one explicit click, executed safely and verified."""

from __future__ import annotations

import pytest
from PySide6.QtCore import Qt

from app.config import load_settings
from app.diagnosis.engine import DiagnosticEngine
from app.diagnosis.temp_scan import TempScanResult
from tests.diag_helpers import evidence, network, proc

GB = 1024**3


def engine(ev, temp=None, recycle=None) -> DiagnosticEngine:  # noqa: ANN001
    eng = DiagnosticEngine(lambda: ev, lambda: load_settings({"UNSTUCK_DATA_DIR": "x"}),
                           temp_scanner=lambda: temp, recycle_bin=lambda: recycle, providers=lambda s: [])
    eng.min_sampling_s = eng.evidence_wait_s = 0
    return eng


def test_calm_laptop_has_no_instant_fixes() -> None:
    result = engine(evidence()).instant_fixes()
    assert result.measured and result.fixes == []


def test_busy_app_gets_a_close_fix() -> None:
    ev = evidence(cpu_avg=94, cpu_max=99, cpu_high=0.95, top_cpu=[proc(7777, "DemoCpuHog.exe", cpu=78)])
    [fix] = engine(ev).instant_fixes().fixes
    assert fix.action_id == "close_app" and fix.params == {"pid": 7777, "name": "DemoCpuHog.exe"}
    assert fix.category.value == "high_cpu" and "DemoCpuHog.exe" in fix.factor


def test_low_disk_offers_temp_cleanup_and_a_large_recycle_bin() -> None:
    ev = evidence(disk_used_gb=470, disk_total_gb=476)
    temp = TempScanResult(reclaimable_bytes=int(9.2 * GB), files=4210, older_than_days=1, complete=True)
    fixes = engine(ev, temp=temp, recycle=(37, int(2.4 * GB))).instant_fixes().fixes
    assert [f.action_id for f in fixes] == ["clean_temp_files", "empty_recycle_bin"]
    small_bin = engine(ev, temp=temp, recycle=(3, int(0.1 * GB))).instant_fixes().fixes
    assert [f.action_id for f in small_bin] == ["clean_temp_files"]  # not worth offering


def test_problems_without_a_safe_fix_are_not_instant_fixes() -> None:
    from app.core.models import NetworkState

    ev = evidence(net=network(NetworkState.DEGRADED, 420, 50))
    assert engine(ev).instant_fixes().fixes == []  # network → IT ticket, which is not a one-click fix


def test_protected_or_small_processes_are_never_offered() -> None:
    ev = evidence(cpu_avg=94, cpu_high=0.95, top_cpu=[proc(4, "System", cpu=70)])
    assert engine(ev).instant_fixes().fixes == []


def test_no_monitoring_means_not_measured() -> None:
    eng = engine(None)
    result = eng.instant_fixes()
    assert not result.measured and result.fixes == []


# ---- UI --------------------------------------------------------------------------------------------------


@pytest.fixture
def window(qtbot, ctx):  # noqa: ANN001, ANN201
    from app.ui.shell import AppShell

    ctx.start_monitoring()
    ctx.engine.min_sampling_s = ctx.engine.evidence_wait_s = 0
    shell = AppShell(ctx, quit_app=lambda: None, tray_available=False)  # the assistant lives in its popup
    shell.popup.set_pinned(True)  # offscreen focus changes would otherwise hide an unpinned popup
    win = shell.dashboard
    win.shell = shell  # type: ignore[attr-defined]
    win.live_timer.stop()
    qtbot.addWidget(win)
    qtbot.addWidget(shell.popup)
    qtbot.addWidget(shell.launcher)
    win.resize(1280, 900)
    win.show()
    qtbot.waitExposed(win)
    return win


def _busy_teams(ctx, fake_backend) -> None:  # noqa: ANN001
    fake_backend.procs[0] = fake_backend.procs[0].__class__(pid=10, name="Teams.exe", cpu_percent=400.0,
                                                            rss_bytes=900 * 1024**2, memory_percent=5.5)
    fake_backend.cpu = 96.0
    for _ in range(10):
        ctx.monitoring.tick()


def _scan(qtbot, window):  # noqa: ANN001, ANN202
    card = window.pages["overview"].instant_fixes
    card.refresh(force=True)
    qtbot.waitUntil(lambda: not card.scanning, timeout=5000)
    return card


@pytest.mark.gui
def test_overview_says_so_when_nothing_needs_fixing(qtbot, window) -> None:
    card = _scan(qtbot, window)
    assert card.flows == [] and card.status_label.text().startswith("Nothing needs fixing right now")


@pytest.mark.gui
def test_one_click_approves_the_previewed_fix_and_verifies_it(qtbot, window, ctx, fake_backend) -> None:
    from app.ui.components.action_card import CardState

    _busy_teams(ctx, fake_backend)
    card = _scan(qtbot, window)
    [fix_card] = card.cards
    qtbot.waitUntil(lambda: fix_card.state is CardState.PREVIEW, timeout=5000)
    assert fix_card.compact and fix_card.preview.title == "Close Teams.exe"
    assert not fix_card.details_box.isVisibleTo(fix_card)  # full dry run one click away
    qtbot.mouseClick(fix_card.details_button, Qt.MouseButton.LeftButton)
    assert fix_card.details_box.isVisibleTo(fix_card)
    assert ctx.monitoring._real_ops.calls == []  # noqa: SLF001 — nothing has run yet

    qtbot.mouseClick(fix_card.approve_button, Qt.MouseButton.LeftButton)  # the one click = the approval
    qtbot.waitUntil(lambda: fix_card.state is CardState.DONE, timeout=5000)
    assert fix_card.result.status.value == "succeeded"
    assert ctx.monitoring._real_ops.calls == [("request_close", 10)]  # noqa: SLF001 — graceful close only
    events = [e.event_type for e in ctx.audit.list_recent(20)]
    assert {"action.previewed", "action.approved", "action.executed"} <= set(events)
    assert card.flows[0].verification_panel is not None  # before/after verification runs as usual
    card.refresh()  # a re-scan never replaces a fix that is running or being verified
    assert card.cards == [fix_card]


@pytest.mark.gui
def test_ask_unstuck_opens_the_assistant_with_the_problem(qtbot, window, ctx, fake_backend) -> None:
    _busy_teams(ctx, fake_backend)
    card = _scan(qtbot, window)
    ask = next(b for b in card.findChildren(type(card.check_button)) if b.text() == "Ask Unstuck about this")
    qtbot.mouseClick(ask, Qt.MouseButton.LeftButton)
    assistant = window.shell.popup.assistant
    assert window.shell.popup.isVisible()
    qtbot.waitUntil(lambda: bool(assistant.diagnosis_cards), timeout=5000)
    assert assistant.diagnosis_cards[0].diagnosis.issue_category.value == "high_cpu"

