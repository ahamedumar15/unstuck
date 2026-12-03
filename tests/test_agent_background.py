"""Phase 2, Task 2: the background investigation of a red alert (Qt-free; scripted fake Gemini - no network)."""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from typing import Any

import pytest

from app.agent.background import (
    MAX_MODEL_CALLS,
    MAX_TOOL_CALLS,
    BackgroundResult,
    agent_message,
    alert_message,
    investigate_alert,
)
from app.ai.gemini import GeminiProvider
from app.ai.sanitize import SubjectAliaser
from app.core.orchestrator import AppContext
from app.core.red_alert import RedKind, RedProblem
from app.diagnosis.schema import DiagnosisSource, IssueCategory
from tests.test_agent_loop import ScriptedClient, call, reply

SECRET = "AIzaSy-background-secret"
CPU_ALERT = RedProblem(RedKind.CPU, "CPU usage is very high", "The processor has been at 96% for a while.")
MEMORY_ALERT = RedProblem(RedKind.MEMORY, "Memory is almost full", "Memory has been at 95% used for a while.")
TEAMS = "Teams.exe (Microsoft Teams)"
# What red_problems() builds when Teams is the busiest app: its real name is in the message.
NAMED_CPU_ALERT = RedProblem(RedKind.CPU, "CPU usage is very high",
                             f"The CPU is at 96%. {TEAMS} is using the most.", subject=TEAMS,
                             measurement="The CPU is at 96%.")

FINISH_CPU = {"category": "high_cpu", "summary": "application A is keeping the processor busy.",
              "factor": "A busy app is keeping the processor busy.",
              "explanation": "The busiest app was using a large share of total CPU in the latest readings.",
              "evidence_ids": ["t1"]}


class Clock:
    def __init__(self) -> None:
        self.now = 9000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def env(env: dict[str, str]) -> dict[str, str]:
    """The agent is available: a key, online, provider auto. Network checks off (no probes)."""
    return {**env, "UNSTUCK_OFFLINE_MODE": "false", "GEMINI_API_KEY": SECRET, "GEMINI_MODEL": "main-model",
            "GEMINI_AGENT_MODEL": "agent-model", "UNSTUCK_NETWORK_CHECKS": "false",
            "UNSTUCK_BACKGROUND_AGENT": "true"}


@pytest.fixture
def client(ctx: AppContext, monkeypatch: pytest.MonkeyPatch, fake_backend) -> ScriptedClient:  # noqa: ANN001
    def no_network(key: str) -> Any:
        raise AssertionError("a test tried to reach Gemini")

    monkeypatch.setattr("app.ai.gemini._default_client", no_network)
    scripted = ScriptedClient([])
    ctx.agent_provider_factory = lambda settings: GeminiProvider(
        settings, client_factory=lambda key: scripted, sleep=lambda s: None)
    ctx.start_monitoring()
    ctx.engine.min_sampling_s = 0
    ctx.engine.evidence_wait_s = 0
    # Teams.exe keeps the CPU busy, sustained (the CPU rule finds high_cpu and allows closing it).
    fake_backend.procs[0] = fake_backend.procs[0].__class__(
        pid=10, name="Teams.exe", cpu_percent=400.0, rss_bytes=900 * 1024**2, memory_percent=5.5)
    fake_backend.cpu = 96.0
    for _ in range(8):
        ctx.monitoring.tick()
    return scripted


def _names(config: Any) -> list[str]:
    return [d.name for d in config.tools[0].function_declarations]


def _agent_turns(ctx: AppContext) -> list:
    return [e for e in ctx.audit.list_recent(40) if e.event_type == "agent.turn"]


def test_background_module_is_qt_free() -> None:
    code = ("import sys, app.agent.background, app.agent.rules_job, app.core.red_alert; "
            "sys.exit(any(m.startswith('PySide6') for m in sys.modules))")
    assert subprocess.run([sys.executable, "-B", "-c", code], check=False).returncode == 0


def test_alert_message_uses_the_spec_wording() -> None:
    assert alert_message(CPU_ALERT) == ("The laptop has been in the red for a few seconds: "
                                        "The processor has been at 96% for a while.")


def test_finished_matching_kind_returns_agent_diagnosis(ctx: AppContext, client: ScriptedClient) -> None:
    client.outcomes = [
        reply(call("get_top_processes", sort_by="cpu", limit=3), call("run_rules")),
        reply(call("propose_fix", action_id="close_app", target="application A",
                   reason="It is the busiest app.", evidence_ids=["t1"])),
        reply(call("finish", **FINISH_CPU)),
    ]
    result = investigate_alert(ctx, CPU_ALERT)
    assert isinstance(result, BackgroundResult) and result.reason == "ok"
    d = result.diagnosis
    assert d is not None and d.source is DiagnosisSource.GEMINI_AGENT
    assert d.issue_category is IssueCategory.HIGH_CPU
    assert d.agent_steps == ["get_top_processes", "run_rules", "propose_fix"]
    assert d.agent_summary == "Teams.exe is keeping the processor busy."  # real app name, de-aliased locally
    assert d.recommended_action_id == "close_app" and d.action_params == {"pid": 10, "name": "Teams.exe"}
    assert client.calls[0]["model"] == "agent-model"
    # The agent saw only the alias, never the real name.
    sent = json.dumps([str(c["contents"]) for c in client.calls])
    assert "Teams.exe" not in sent and "application A" in sent
    assert "The laptop has been in the red for a few seconds" in str(client.calls[0]["contents"][0])


def test_category_must_match_red_kind(ctx: AppContext, client: ScriptedClient) -> None:
    # A valid high_cpu finding, but the alert is about memory: the rules card answers the memory alert.
    client.outcomes = [reply(call("run_rules")), reply(call("finish", **FINISH_CPU))]
    result = investigate_alert(ctx, MEMORY_ALERT)
    assert result.diagnosis is None and "does not match" in result.reason
    assert len(client.calls) == 2
    [entry] = _agent_turns(ctx)
    assert entry.details["outcome"] == "mismatch"


def test_never_offers_ask_user(ctx: AppContext, client: ScriptedClient) -> None:
    client.outcomes = [reply(call("run_rules")), reply(call("finish", **FINISH_CPU))]
    investigate_alert(ctx, CPU_ALERT)
    for c in client.calls:
        names = _names(c["config"])
        assert "ask_user" not in names and "finish" in names


def test_limits_are_six_tools_four_calls(ctx: AppContext, client: ScriptedClient) -> None:
    assert (MAX_TOOL_CALLS, MAX_MODEL_CALLS) == (6, 4)
    # Seven work calls in one step: six run, the seventh is answered "not run", and the next call may only finish.
    client.outcomes = [
        reply(call("run_rules"), *[call("get_health_summary") for _ in range(6)]),
        reply(call("finish", **FINISH_CPU)),
    ]
    result = investigate_alert(ctx, CPU_ALERT)
    assert result.diagnosis is not None
    assert result.diagnosis.agent_steps == ["run_rules"] + ["get_health_summary"] * 5
    replies = [p.function_response.response for p in client.calls[1]["contents"][-1].parts]
    assert replies[-1]["status"] == "not run" and all("status" not in r for r in replies[:-1])
    fc = client.calls[1]["config"].tool_config.function_calling_config
    assert fc.allowed_function_names == ["finish"]

    # Four model calls at most: the fourth may only finish; without a finish the rules card is used.
    client.calls.clear()
    client.outcomes = [reply(call("get_uptime")) for _ in range(4)]
    result = investigate_alert(ctx, CPU_ALERT)
    assert result.diagnosis is None and result.reason == "stopped after 4 model calls"
    assert len(client.calls) == 4
    assert client.calls[3]["config"].tool_config.function_calling_config.allowed_function_names == ["finish"]
    assert client.calls[2]["config"].tool_config.function_calling_config.allowed_function_names is None


def test_deadline_falls_back(ctx: AppContext, client: ScriptedClient) -> None:
    clock = Clock()

    def slow() -> Any:
        clock.now += 31  # Gemini took longer than the background limit
        return reply(call("get_health_summary"))

    client.outcomes = [slow]
    result = investigate_alert(ctx, CPU_ALERT, clock=clock)
    assert result.diagnosis is None and result.reason == "timed out"
    assert len(client.calls) == 1


def test_provider_error_returns_none(ctx: AppContext, client: ScriptedClient) -> None:
    client.outcomes = [400]
    result = investigate_alert(ctx, CPU_ALERT)
    assert result.diagnosis is None and SECRET not in result.reason
    [entry] = _agent_turns(ctx)
    assert entry.details["outcome"] == "fallback"


def test_budget_exhausted_returns_none_without_calls(ctx: AppContext, client: ScriptedClient) -> None:
    ctx.agent_budget.spend(ctx.settings.agent_daily_token_budget)
    result = investigate_alert(ctx, CPU_ALERT)
    assert result.diagnosis is None and result.reason == "agent unavailable"
    assert client.calls == [] and _agent_turns(ctx) == []


def test_audit_marks_background_and_has_no_text(ctx: AppContext, client: ScriptedClient) -> None:
    client.outcomes = [
        reply(call("get_top_processes", sort_by="cpu", limit=3), call("run_rules"), tokens=150),
        reply(call("finish", **FINISH_CPU), tokens=250),
    ]
    investigate_alert(ctx, CPU_ALERT)
    [entry] = _agent_turns(ctx)
    assert entry.details == {"model": "agent-model", "tools": ["get_top_processes", "run_rules"], "tokens": 400,
                             "outcome": "finished", "background": True}
    dumped = json.dumps(entry.details) + entry.message
    assert "processor" not in dumped and "Teams" not in dumped and "application A" not in dumped
    assert ctx.agent_budget.used_today() == 400  # the chat's daily budget


def test_never_raises(ctx: AppContext, client: ScriptedClient) -> None:
    def broken_rules(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("rules failed")

    ctx.engine.diagnose = broken_rules  # type: ignore[method-assign]
    client.outcomes = [reply(call("finish", **FINISH_CPU))]
    result = investigate_alert(ctx, CPU_ALERT)
    assert result.diagnosis is None and result.reason == "internal error"

    def no_provider(settings: Any) -> Any:
        raise RuntimeError("cannot build the provider")

    ctx.agent_provider_factory = no_provider
    result = investigate_alert(ctx, CPU_ALERT)
    assert result.diagnosis is None and result.reason == "internal error"


# ---------------------------------------------------------------- the process-name setting (review finding 1)
def test_alert_naming_an_app_is_aliased_when_sharing_is_off() -> None:
    aliaser = SubjectAliaser(enabled=True)
    text = agent_message(NAMED_CPU_ALERT, aliaser)
    assert text == alert_message(NAMED_CPU_ALERT, "The CPU is at 96%. application A is using the most.")
    assert aliaser.reverse == {"application A": TEAMS}  # the same alias the tools will use for Teams


def test_alert_keeps_the_real_name_when_sharing_is_on() -> None:
    assert agent_message(NAMED_CPU_ALERT, SubjectAliaser(enabled=False)) == alert_message(NAMED_CPU_ALERT)


class BrokenAliaser(SubjectAliaser):
    def __call__(self, name: str | None) -> str:
        raise RuntimeError("alias failed")


class LeakyAliaser(SubjectAliaser):
    def __call__(self, name: str | None) -> str:
        return "Microsoft Teams helper"  # an "alias" that still contains part of the real name


@pytest.mark.parametrize("aliaser", [BrokenAliaser(enabled=True), LeakyAliaser(enabled=True)])
def test_alias_failure_or_leak_sends_numbers_only(aliaser: SubjectAliaser) -> None:
    text = agent_message(NAMED_CPU_ALERT, aliaser)
    assert text == "The laptop has been in the red for a few seconds: The CPU is at 96%."
    assert "Teams" not in text


def test_name_without_a_subject_sends_numbers_only() -> None:
    # A message that names an app the alert did not record as its subject: never sent while sharing is off.
    alert = RedProblem(RedKind.CPU, "CPU usage is very high", "The CPU is at 96%. chrome.exe is using the most.")
    text = agent_message(alert, SubjectAliaser(enabled=True))
    assert "chrome" not in text and text.endswith("CPU usage is very high")


def test_red_problems_record_the_subject_and_the_numbers() -> None:
    from app.core.red_alert import red_problems
    from tests.test_red_alert import snap

    found = red_problems(snap(cpu=97.0, free_gb=0.5))
    cpu, memory = found[RedKind.CPU], found[RedKind.MEMORY]
    assert cpu.subject == "Hog.exe" and cpu.measurement == "The CPU is at 97%." and "Hog.exe" in cpu.message
    assert memory.subject == "Chrome.exe" and "Chrome.exe" not in memory.measurement
    disk = red_problems(snap(disk_free_gb=1.0))[RedKind.DISK]
    assert disk.subject is None and disk.measurement == disk.message


def test_real_app_name_never_reaches_gemini_when_sharing_is_off(ctx: AppContext, client: ScriptedClient) -> None:
    assert ctx.settings.share_process_names_with_cloud_ai is False
    client.outcomes = [reply(call("get_top_processes", sort_by="cpu", limit=3), call("run_rules")),
                       reply(call("finish", **FINISH_CPU))]
    result = investigate_alert(ctx, NAMED_CPU_ALERT)
    sent = json.dumps([str(c["contents"]) for c in client.calls])
    assert "Teams" not in sent and "application A is using the most" in sent
    assert result.diagnosis is not None and result.diagnosis.agent_summary == f"{TEAMS} is keeping the processor busy."


def test_real_app_name_is_sent_when_sharing_is_on(ctx: AppContext, client: ScriptedClient) -> None:
    ctx.settings = ctx.settings.model_copy(update={"share_process_names_with_cloud_ai": True})
    client.outcomes = [reply(call("run_rules")), reply(call("finish", **FINISH_CPU))]
    investigate_alert(ctx, NAMED_CPU_ALERT)
    assert f"{TEAMS} is using the most" in str(client.calls[0]["contents"][0])


# ---------------------------------------------------------------- reusing the rules' diagnosis (review finding 4)
def test_fallback_returns_the_finished_rules_diagnosis(ctx: AppContext, client: ScriptedClient) -> None:
    client.outcomes = [reply(call("run_rules"))] + [reply(call("get_uptime")) for _ in range(3)]
    result = investigate_alert(ctx, CPU_ALERT)
    assert result.diagnosis is None and result.reason == "stopped after 4 model calls"
    assert result.rules is not None and result.rules.source is DiagnosisSource.RULES
    assert result.rules.issue_category is IssueCategory.HIGH_CPU


def test_mismatch_returns_the_finished_rules_diagnosis(ctx: AppContext, client: ScriptedClient) -> None:
    client.outcomes = [reply(call("run_rules")), reply(call("finish", **FINISH_CPU))]
    result = investigate_alert(ctx, MEMORY_ALERT)
    assert result.diagnosis is None and result.rules is not None


def test_unfinished_rules_are_not_returned(ctx: AppContext, client: ScriptedClient) -> None:
    release = threading.Event()
    real = ctx.engine.diagnose

    def slow_rules(*args: Any, **kwargs: Any) -> Any:
        release.wait(5)
        return real(*args, **kwargs)

    ctx.engine.diagnose = slow_rules  # type: ignore[method-assign]
    client.outcomes = [400, 400]  # Gemini refuses at once, before the rules are done
    try:
        result = investigate_alert(ctx, CPU_ALERT)
    finally:
        release.set()
    assert result.diagnosis is None and result.rules is None  # the caller diagnoses once instead


def test_agent_card_carries_no_rules_copy(ctx: AppContext, client: ScriptedClient) -> None:
    client.outcomes = [reply(call("run_rules")), reply(call("finish", **FINISH_CPU))]
    result = investigate_alert(ctx, CPU_ALERT)
    assert result.diagnosis is not None and result.rules is None
