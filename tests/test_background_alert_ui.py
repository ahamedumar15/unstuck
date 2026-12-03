"""Phase 2, Task 3: the background agent prepares the red-alert card, and the chat shows it (offscreen Qt, scripted
fake Gemini client - no network)."""

from __future__ import annotations

import threading
from typing import Any

import pytest
from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import QLabel

import app.ui.prepared_alert as prepared_alert
import app.ui.shell as shell_module
from app.agent.background import BackgroundResult
from app.ai.gemini import GeminiProvider
from app.core.models import ProcessInfo
from app.core.orchestrator import AppContext
from app.core.red_alert import RedKind, RedProblem
from app.diagnosis.schema import DiagnosisSource
from app.i18n import t
from app.ui.components.action_card import CardState
from app.ui.components.agent_steps import AgentSteps
from app.ui.workers import run_in_background
from tests.test_agent_loop import ScriptedClient, call, reply
from tests.test_red_alert import snap
from tests.test_shell import (  # noqa: F401 - fixtures used by name
    MAXED,
    Feed,
    alerts,
    busy_teams,
    feed,
    make_shell,
    prepared_for,
    quits,
    run,
    texts,
)

pytestmark = pytest.mark.gui

SECRET = "AIzaSy-background-ui-secret"
FINISH_CPU = {"category": "high_cpu", "summary": "application A is keeping the processor busy.",
              "factor": "A busy app is keeping the processor busy.",
              "explanation": "The busiest app was using a large share of total CPU in the latest readings.",
              "evidence_ids": ["t1"]}
# The red reading as monitoring sees it in busy_teams(): Teams.exe is the busiest app, so the alert names it (and
# the agent is told "application A", the same alias its tools give Teams.exe).
MAXED_TEAMS = MAXED.model_copy(update={"top_processes": [
    ProcessInfo(pid=10, name="Teams.exe", cpu_percent=96.0, memory_mb=900.0)]})


@pytest.fixture
def env(env: dict[str, str]) -> dict[str, str]:
    """The agent is available and the user opted in to the background agent. Network checks off."""
    return {**env, "UNSTUCK_OFFLINE_MODE": "false", "GEMINI_API_KEY": SECRET, "GEMINI_MODEL": "main-model",
            "GEMINI_AGENT_MODEL": "agent-model", "UNSTUCK_NETWORK_CHECKS": "false",
            "UNSTUCK_BACKGROUND_AGENT": "true"}


@pytest.fixture
def client(ctx: AppContext, monkeypatch: pytest.MonkeyPatch) -> ScriptedClient:
    def no_network(key: str) -> Any:
        raise AssertionError("a test tried to reach Gemini")

    monkeypatch.setattr("app.ai.gemini._default_client", no_network)
    scripted = ScriptedClient([])
    ctx.agent_provider_factory = lambda settings: GeminiProvider(
        settings, client_factory=lambda key: scripted, sleep=lambda s: None)
    ctx.engine._providers = lambda s: []  # noqa: SLF001 - no explanation providers (no wording requests)
    return scripted


def _switch_off(ctx: AppContext) -> None:
    ctx.settings = ctx.settings.with_preferences({"background_agent_enabled": False})


def _agent_script(client: ScriptedClient) -> None:
    client.outcomes = [
        reply(call("get_top_processes", sort_by="cpu", limit=3), call("run_rules")),
        reply(call("propose_fix", action_id="close_app", target="application A",
                   reason="It is the busiest app.", evidence_ids=["t1"])),
        reply(call("finish", **FINISH_CPU)),
    ]


def test_switch_off_makes_no_cloud_call(qtbot, alerts, feed: Feed, ctx: AppContext, fake_backend,
                                        client: ScriptedClient) -> None:
    _switch_off(ctx)
    busy_teams(ctx, fake_backend)
    run(alerts, feed, MAXED, 12)
    prepared = prepared_for(alerts, qtbot, RedKind.CPU)
    assert client.calls == []  # no background cloud call at all
    assert prepared.diagnosis.source is DiagnosisSource.RULES  # today's rules-prepared card
    assert prepared.diagnosis.recommended_action_id == "close_app" and prepared.preview is not None
    assert not [e for e in ctx.audit.list_recent(40) if e.event_type == "agent.turn"]


def test_agent_prepares_card_when_on(qtbot, alerts, feed: Feed, ctx: AppContext, fake_backend,
                                     client: ScriptedClient) -> None:
    busy_teams(ctx, fake_backend)
    _agent_script(client)
    run(alerts, feed, MAXED_TEAMS, 12)
    prepared = prepared_for(alerts, qtbot, RedKind.CPU)
    d = prepared.diagnosis
    assert d.source is DiagnosisSource.GEMINI_AGENT and d.issue_category.value == "high_cpu"
    assert d.agent_summary == "Teams.exe is keeping the processor busy."
    assert prepared.preview is not None and prepared.preview.action_id == "close_app"
    assert prepared.preview.session_id == prepared.session_id  # recorded, then dry-run like the rules path
    assert ctx.monitoring._real_ops.calls == []  # noqa: SLF001 - a dry run only: nothing runs without approval
    [entry] = [e for e in ctx.audit.list_recent(40) if e.event_type == "agent.turn"]
    assert entry.details["background"] is True and entry.details["outcome"] == "finished"
    assert not alerts.popup.isVisible()  # an alert never opens the chat by itself


def test_agent_failure_uses_rules_card(qtbot, alerts, feed: Feed, ctx: AppContext, fake_backend,
                                       client: ScriptedClient) -> None:
    busy_teams(ctx, fake_backend)
    client.outcomes = [400, 400]  # Gemini refuses (agent model, then the fallback model)
    run(alerts, feed, MAXED, 12)
    prepared = prepared_for(alerts, qtbot, RedKind.CPU)
    assert client.calls  # the agent was tried
    assert prepared.diagnosis.source is DiagnosisSource.RULES
    assert prepared.diagnosis.recommended_action_id == "close_app" and prepared.preview is not None
    assert alerts.launcher.alert_glow.name == "PULSE"  # the glow still works


def test_retries_use_rules_only(qtbot, alerts, feed: Feed, ctx: AppContext, client: ScriptedClient,
                                monkeypatch: pytest.MonkeyPatch) -> None:
    # The mocked laptop is calm, so the rules don't see the red problem and the shell retries a few times.
    investigations: list[RedKind] = []

    def fake_investigate(ctx_: AppContext, problem: Any, **kwargs: Any) -> BackgroundResult:
        investigations.append(problem.kind)
        return BackgroundResult(None, "fallback")

    monkeypatch.setattr(prepared_alert, "investigate_alert", fake_investigate)
    flags: list[bool] = []
    real_prepare = shell_module.prepare

    def recording_prepare(*args: Any, use_agent: bool = False, **kwargs: Any) -> None:
        flags.append(use_agent)
        real_prepare(*args, use_agent=use_agent, **kwargs)

    monkeypatch.setattr(shell_module, "prepare", recording_prepare)
    run(alerts, feed, MAXED, 12)
    for attempt in range(2, 4):  # two retries
        qtbot.waitUntil(lambda: not alerts._preparing, timeout=8000)  # noqa: SLF001
        run(alerts, feed, MAXED, 10)
        qtbot.waitUntil(lambda a=attempt: len(flags) >= a, timeout=8000)
    qtbot.waitUntil(lambda: not alerts._preparing, timeout=8000)  # noqa: SLF001
    assert flags[:3] == [True, False, False]
    assert investigations == [RedKind.CPU]  # one background investigation per red episode


def test_present_agent_card_skips_refine(qtbot, alerts, feed: Feed, ctx: AppContext, fake_backend,
                                         client: ScriptedClient, monkeypatch: pytest.MonkeyPatch) -> None:
    busy_teams(ctx, fake_backend)
    _agent_script(client)
    run(alerts, feed, MAXED_TEAMS, 12)
    prepared = prepared_for(alerts, qtbot, RedKind.CPU)
    calls_before = len(client.calls)
    refined: list = []
    monkeypatch.setattr(ctx.engine, "refine", lambda *a, **k: refined.append(a))
    chat = alerts.popup.assistant
    spoken: list = []
    chat.voice.speak = lambda text, lang, names=(): spoken.append(text)
    alerts.launcher.clicked.emit()  # opening the chat

    shown = texts(chat)
    assert prepared.intro in shown and t("agent.background_intro", "en") in shown
    [steps] = chat.column_widget.findChildren(AgentSteps)
    assert steps.state == "done" and all(m == "✓" for m in steps.marks())
    assert steps.steps == [t("agent.step.get_top_processes", "en"), t("agent.step.run_rules", "en"),
                           t("agent.step.propose_fix", "en")]
    [summary] = chat.column_widget.findChildren(QLabel, "AgentSummary")
    assert summary.text() == "Teams.exe is keeping the processor busy."
    [card] = chat.diagnosis_cards
    assert card.diagnosis.source is DiagnosisSource.GEMINI_AGENT
    [flow] = [f for flows in chat.action_flows.values() for f in flows]
    assert flow.card.state is CardState.PREVIEW and flow.card.preview is prepared.preview  # ready: no waiting
    qtbot.wait(200)
    assert refined == [] and len(client.calls) == calls_before  # opening the chat asks Gemini nothing more
    assert "Teams.exe is keeping the processor busy." in spoken  # read aloud like the chat's agent reply


def test_present_rules_card_unchanged(qtbot, alerts, feed: Feed, ctx: AppContext, fake_backend,
                                      client: ScriptedClient) -> None:
    _switch_off(ctx)
    busy_teams(ctx, fake_backend)
    run(alerts, feed, MAXED, 12)
    prepared = prepared_for(alerts, qtbot, RedKind.CPU)
    chat = alerts.popup.assistant
    alerts.launcher.clicked.emit()
    shown = texts(chat)
    assert prepared.intro in shown and t("agent.background_intro", "en") not in shown
    assert chat.column_widget.findChildren(AgentSteps) == []
    [card] = chat.diagnosis_cards
    assert card.diagnosis.source is DiagnosisSource.RULES


# ---------------------------------------------------------------- red episodes (review findings 2 and 5)
CALM = snap()


class HeldPrepare:
    """Stands in for ``prepare``: records each call and lets the test finish it whenever it likes."""

    def __init__(self) -> None:
        self.calls: list[tuple[Any, Any, bool]] = []  # (problem, done, use_agent)

    def __call__(self, ctx: AppContext, problem: Any, done: Any, *, receiver: Any, use_agent: bool = False) -> None:
        self.calls.append((problem, done, use_agent))

    @property
    def flags(self) -> list[bool]:
        return [use_agent for _, _, use_agent in self.calls]


@pytest.fixture
def held(monkeypatch: pytest.MonkeyPatch) -> HeldPrepare:
    fake = HeldPrepare()
    monkeypatch.setattr(shell_module, "prepare", fake)
    return fake


def _two_episodes(alerts: Any, feed: Feed, held: HeldPrepare) -> None:
    run(alerts, feed, MAXED, 12)  # episode 1 starts preparing
    run(alerts, feed, CALM, 12)  # it clears while that preparation is still running
    run(alerts, feed, MAXED, 12)  # episode 2 starts its own
    assert len(held.calls) == 2 and held.flags == [True, True]  # a new episode may use the agent again


def test_stale_result_from_an_earlier_episode_is_ignored(alerts, feed: Feed, held: HeldPrepare) -> None:
    _two_episodes(alerts, feed, held)
    old_card, new_card = object(), object()
    held.calls[0][1](old_card)  # episode 1's (agent) result arrives late
    assert RedKind.CPU not in alerts._prepared  # noqa: SLF001 - never shown as episode 2's card
    assert RedKind.CPU in alerts._preparing  # noqa: SLF001 - episode 2 is still preparing
    held.calls[1][1](new_card)
    assert alerts._prepared[RedKind.CPU] is new_card  # noqa: SLF001
    assert RedKind.CPU not in alerts._preparing  # noqa: SLF001


def test_stale_failure_from_an_earlier_episode_is_ignored(alerts, feed: Feed, held: HeldPrepare) -> None:
    _two_episodes(alerts, feed, held)
    attempts = dict(alerts._attempts)  # noqa: SLF001
    held.calls[0][1](None)  # episode 1 found nothing (or failed)
    assert RedKind.CPU in alerts._preparing  # noqa: SLF001 - episode 2's running state is untouched
    assert RedKind.CPU not in alerts._retry_at and alerts._attempts == attempts  # noqa: SLF001 - no retry for it


def test_toggling_critical_alerts_never_runs_the_agent_twice_in_one_episode(alerts, feed: Feed, ctx: AppContext,
                                                                            held: HeldPrepare) -> None:
    run(alerts, feed, MAXED, 12)
    held.calls[0][1](None)  # the agent's card did not come through
    ctx.update_preferences({"critical_alerts_enabled": False})
    ctx.update_preferences({"critical_alerts_enabled": True})  # the same problem is still red
    assert held.flags == [True, False]  # prepared again, with the rules only
    held.calls[1][1](None)
    run(alerts, feed, CALM, 12)
    run(alerts, feed, MAXED, 12)  # a new episode
    assert held.flags[-1] is True


def test_alerts_switched_on_mid_episode_may_still_use_the_agent(alerts, feed: Feed, ctx: AppContext,
                                                                held: HeldPrepare) -> None:
    ctx.update_preferences({"critical_alerts_enabled": False})
    run(alerts, feed, MAXED, 12)  # red, but alerts are off: nothing prepared, no agent run yet
    assert held.calls == []
    ctx.update_preferences({"critical_alerts_enabled": True})
    assert held.flags == [True]


# ---------------------------------------------------------------- the rules run once on fallback (review finding 4)
def _count_diagnose(ctx: AppContext, monkeypatch: pytest.MonkeyPatch) -> list[int]:
    calls: list[int] = []
    real = ctx.engine.diagnose

    def counting(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        return real(*args, **kwargs)

    monkeypatch.setattr(ctx.engine, "diagnose", counting)
    return calls


def test_agent_fallback_reuses_the_rules_diagnosis(qtbot, alerts, feed: Feed, ctx: AppContext, fake_backend,
                                                   client: ScriptedClient, monkeypatch: pytest.MonkeyPatch) -> None:
    busy_teams(ctx, fake_backend)
    calls = _count_diagnose(ctx, monkeypatch)
    # The agent asks for the rules (they finish), then Gemini refuses (agent model, then the fallback model).
    client.outcomes = [reply(call("run_rules")), 400, 400]
    run(alerts, feed, MAXED_TEAMS, 12)
    prepared = prepared_for(alerts, qtbot, RedKind.CPU)
    assert prepared.diagnosis.source is DiagnosisSource.RULES and prepared.preview is not None
    assert len(calls) == 1  # the investigation's own rules diagnosis: not diagnosed (nor disk-scanned) again


CPU_PROBLEM = RedProblem(RedKind.CPU, "CPU usage is very high", "The CPU is at 96%.")


def _prepare_now(qtbot, ctx: AppContext, receiver: Any) -> Any:
    results: list = []
    prepared_alert.prepare(ctx, CPU_PROBLEM, results.append, receiver=receiver, use_agent=True)
    qtbot.waitUntil(lambda: bool(results), timeout=8000)
    return results[0]


def test_prepare_uses_the_returned_rules_without_diagnosing(qtbot, alerts, ctx: AppContext, fake_backend,
                                                           monkeypatch: pytest.MonkeyPatch) -> None:
    busy_teams(ctx, fake_backend)
    for _ in range(8):
        ctx.monitoring.tick()
    rules = ctx.engine.diagnose("My laptop is very slow", "en")
    calls = _count_diagnose(ctx, monkeypatch)
    monkeypatch.setattr(prepared_alert, "investigate_alert",
                        lambda c, p, **k: BackgroundResult(None, "fallback", rules=rules))
    prepared = _prepare_now(qtbot, ctx, alerts)
    assert prepared is not None and prepared.diagnosis is rules
    assert calls == []


def test_prepare_diagnoses_once_when_no_rules_came_back(qtbot, alerts, ctx: AppContext, fake_backend,
                                                       monkeypatch: pytest.MonkeyPatch) -> None:
    busy_teams(ctx, fake_backend)
    for _ in range(8):
        ctx.monitoring.tick()
    calls = _count_diagnose(ctx, monkeypatch)
    monkeypatch.setattr(prepared_alert, "investigate_alert", lambda c, p, **k: BackgroundResult(None, "timed out"))
    prepared = _prepare_now(qtbot, ctx, alerts)
    assert prepared is not None and prepared.diagnosis.source is DiagnosisSource.RULES
    assert len(calls) == 1


# ---------------------------------------------------------------- not on the shared Qt pool (review finding 3)
def test_investigation_does_not_occupy_the_shared_pool(qtbot, alerts, ctx: AppContext,
                                                       monkeypatch: pytest.MonkeyPatch) -> None:
    pool = QThreadPool.globalInstance()
    old = pool.maxThreadCount()
    block = threading.Event()
    seen: list[tuple[str, int]] = []

    def fake_investigate(ctx_: AppContext, problem: Any, **kwargs: Any) -> BackgroundResult:
        seen.append((threading.current_thread().name, pool.activeThreadCount()))
        return BackgroundResult(None, "fallback")

    monkeypatch.setattr(prepared_alert, "investigate_alert", fake_investigate)
    pool.setMaxThreadCount(1)
    try:
        run_in_background(lambda: block.wait(10), lambda v: None)  # other UI work holds the only pool worker
        qtbot.waitUntil(lambda: pool.activeThreadCount() == 1, timeout=5000)
        prepared_alert.prepare(ctx, CPU_PROBLEM, lambda p: None, receiver=alerts, use_agent=True)
        qtbot.waitUntil(lambda: bool(seen), timeout=5000)  # it ran although the pool is fully occupied
        assert seen == [("unstuck-background-agent", 1)]
    finally:
        block.set()
        pool.waitForDone(10000)
        pool.setMaxThreadCount(old)
