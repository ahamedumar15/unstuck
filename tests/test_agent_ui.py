"""Task 7: the Gemini investigation agent in the chat (offscreen Qt, scripted fake Gemini client - no network)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest
from PySide6.QtWidgets import QLabel

from app.ai.base import AIProviderError
from app.ai.gemini import GeminiProvider
from app.config import Language
from app.core.orchestrator import AppContext
from app.diagnosis.schema import DiagnosisSource, IssueCategory
from app.i18n import t
from app.ui.components.action_card import CardState
from app.ui.components.agent_steps import AgentSteps
from tests.test_agent_loop import ScriptedClient, call, reply
from tests.test_agent_validate import SI_FACTOR, SI_SUMMARY
from tests.test_ai import StubProvider
from tests.test_ui import _assistant, _messages, _sustain_cpu

pytestmark = pytest.mark.gui

SECRET = "AIzaSy-agent-ui-secret"


class Clock:
    def __init__(self) -> None:
        self.now = 5000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def env(env: dict[str, str]) -> dict[str, str]:
    """The agent is available: a key, online, provider auto. Network checks off (no probes)."""
    return {**env, "UNSTUCK_OFFLINE_MODE": "false", "GEMINI_API_KEY": SECRET, "GEMINI_MODEL": "main-model",
            "GEMINI_AGENT_MODEL": "agent-model", "UNSTUCK_NETWORK_CHECKS": "false"}


@pytest.fixture
def client(ctx: AppContext, monkeypatch: pytest.MonkeyPatch) -> ScriptedClient:
    def no_network(key: str) -> Any:
        raise AssertionError("a test tried to reach Gemini")

    monkeypatch.setattr("app.ai.gemini._default_client", no_network)
    scripted = ScriptedClient([])
    ctx.agent_provider_factory = lambda settings: GeminiProvider(  # the test seam: never the real client
        settings, client_factory=lambda key: scripted, sleep=lambda s: None)
    ctx.engine._providers = lambda s: []  # noqa: SLF001 - no explanation providers unless a test adds some
    return scripted


@pytest.fixture
def window(qtbot, ctx: AppContext, client: ScriptedClient) -> Iterator:
    from app.ui.shell import AppShell

    ctx.start_monitoring()
    ctx.engine.min_sampling_s = 0
    ctx.engine.evidence_wait_s = 0
    shell = AppShell(ctx, quit_app=lambda: None, tray_available=False)
    win = shell.dashboard
    win.shell = shell  # type: ignore[attr-defined]
    win.live_timer.stop()
    qtbot.addWidget(win)
    qtbot.addWidget(shell.popup)
    qtbot.addWidget(shell.launcher)
    win.resize(1280, 820)
    win.show()
    qtbot.waitExposed(win)
    yield win


def _page(window, spoken: list | None = None):  # noqa: ANN001, ANN202
    page = _assistant(window)
    if spoken is not None:
        page.voice.speak = lambda text, lang, names=(): spoken.append((lang, text))
    return page


def _wait_idle(qtbot, page, cards: int = 1) -> None:  # noqa: ANN001
    qtbot.waitUntil(lambda: len(page.diagnosis_cards) >= cards and not page.busy, timeout=15000)


def _steps(page) -> AgentSteps:  # noqa: ANN001
    widgets = page.column_widget.findChildren(AgentSteps)
    assert widgets, "no step list in the chat"
    return widgets[-1]


def _summary(page) -> str:  # noqa: ANN001
    labels = [w for w in page.column_widget.findChildren(QLabel, "AgentSummary")]
    return labels[-1].text() if labels else ""


def _texts(page) -> list[str]:  # noqa: ANN001
    return [m.text_label.text() for m in _messages(page)]


FINISH_CPU = {"category": "high_cpu", "summary": "One app is keeping the processor busy.",
              "factor": "A busy app is keeping the processor busy.",
              "explanation": "The busiest app was using a large share of total CPU in the latest readings.",
              "evidence_ids": ["t1"]}
FINISH_OK = {"category": "no_issue_detected", "summary": "Nothing looks wrong in the readings.",
             "factor": "No measured problem.",
             "explanation": "The readings look normal; nothing stands out as slowing the laptop.",
             "evidence_ids": []}


def _cpu_backend(ctx: AppContext, fake_backend) -> None:  # noqa: ANN001
    fake_backend.procs[0] = fake_backend.procs[0].__class__(
        pid=10, name="Teams.exe", cpu_percent=400.0, rss_bytes=900 * 1024**2, memory_percent=5.5)
    _sustain_cpu(ctx, fake_backend)


# ---- the step list component -----------------------------------------------------------------------
def test_agent_steps_component(qtbot) -> None:
    steps = AgentSteps("Investigating…")
    qtbot.addWidget(steps)
    steps.show()
    assert steps.state == "running" and steps.steps == []
    steps.add_step("Looked at the busiest apps")
    steps.add_step("Checked the internet connection")
    assert steps.steps == ["Looked at the busiest apps", "Checked the internet connection"]
    assert steps.marks() == ["✓", steps.spinner_frame()]  # the spinner is on the last step only
    assert not steps.title_label.isHidden()
    steps.finish()
    assert steps.state == "done" and steps.marks() == ["✓", "✓"]
    assert steps.title_label.isHidden()  # "Investigating…" no longer reads as still working
    steps.add_step("late")  # ignored once over
    assert len(steps.steps) == 2

    failed = AgentSteps("Investigating…")
    qtbot.addWidget(failed)
    failed.show()
    failed.add_step("Looked at the busiest apps")
    failed.fail()
    assert failed.state == "failed" and failed.marks() == ["–"]  # a neutral end, not a tick
    assert failed.title_label.isHidden() and not failed.isHidden()

    empty = AgentSteps("Investigating…")
    qtbot.addWidget(empty)
    empty.show()
    empty.fail()
    assert empty.isHidden()  # no steps: nothing left to show


# ---- the chat ----------------------------------------------------------------------------------------
def test_agent_happy_path_shows_steps_summary_and_fix_card(qtbot, window, ctx: AppContext, fake_backend,
                                                           client: ScriptedClient) -> None:
    _cpu_backend(ctx, fake_backend)
    client.outcomes = [
        reply(call("get_top_processes", sort_by="cpu", limit=3)),
        reply(call("run_rules")),
        reply(call("propose_fix", action_id="close_app", target="application A",
                   reason="It is the busiest app.", evidence_ids=["t1"])),
        reply(call("finish", **FINISH_CPU)),
    ]
    spoken: list = []
    page = _page(window, spoken)
    page.send("My laptop is very slow")
    assert page.busy and page.has_work_in_flight()
    _wait_idle(qtbot, page)

    steps = _steps(page)
    assert steps.state == "done"
    assert steps.steps == [t("agent.step.get_top_processes", "en"), t("agent.step.run_rules", "en"),
                           t("agent.step.propose_fix", "en")]
    assert _summary(page) == "One app is keeping the processor busy."
    card = page.diagnosis_cards[-1]
    d = card.diagnosis
    assert d.source is DiagnosisSource.GEMINI_AGENT and d.issue_category is IssueCategory.HIGH_CPU
    assert d.agent_summary == "One app is keeping the processor busy."
    assert d.agent_steps == ["get_top_processes", "run_rules", "propose_fix"]
    qtbot.waitUntil(lambda: page.action_cards and page.action_cards[0].state is CardState.PREVIEW, timeout=5000)
    [fix] = page.action_cards
    assert fix.preview.action_id == "close_app" and fix.preview.title == "Close Teams.exe"
    assert ("en", "One app is keeping the processor busy.") in spoken
    assert len(client.calls) == 4 and client.calls[0]["model"] == "agent-model"
    assert "voice.ack" not in [m.text_label.text() for m in _messages(page)]  # the step list is the reply

    # the session is stored with the composed diagnosis
    [activity] = ctx.repos.sessions.recent_activity()
    assert activity.title == "My laptop is very slow"
    completed = [e for e in ctx.audit.list_recent(30) if e.event_type == "diagnosis.completed"]
    assert completed and completed[0].details["source"] == "gemini_agent"


def test_pending_question_takes_next_message(qtbot, window, ctx: AppContext, client: ScriptedClient) -> None:
    problems: list[str] = []
    engine = ctx.engine
    original = engine.diagnose
    engine.diagnose = lambda problem, lang="en", **kw: (problems.append(problem), original(problem, lang, **kw))[1]
    client.outcomes = [
        reply(call("get_health_summary")),
        reply(call("ask_user", question="Is it slow in every app, or only one?")),
        reply(call("finish", **FINISH_OK)),
    ]
    spoken: list = []
    page = _page(window, spoken)
    page.send("my laptop is slow")
    qtbot.waitUntil(lambda: not page.busy, timeout=15000)
    assert page.diagnosis_cards == []
    assert page.agent_session is not None
    assert page.agent_session.pending_question == "Is it slow in every app, or only one?"
    assert "Is it slow in every app, or only one?" in _texts(page)
    assert ("en", "Is it slow in every app, or only one?") in spoken
    assert page.has_work_in_flight()  # a prepared alert must not replace the chat and drop the question

    page.send("yes")  # an answer, not small talk
    _wait_idle(qtbot, page)
    assert t("chat.prompt", "en") not in _texts(page)
    assert len(client.calls) == 3
    sent = client.calls[2]["contents"][-1]
    assert any("yes" in (p.text or "") for p in sent.parts)
    assert problems == ["my laptop is slow", "my laptop is slow\nyes"]
    assert page.agent_session.pending_question is None
    assert page.diagnosis_cards[-1].diagnosis.source is DiagnosisSource.GEMINI_AGENT


def test_agent_timeout_shows_rules_card(qtbot, window, ctx: AppContext, fake_backend,
                                         client: ScriptedClient) -> None:
    _cpu_backend(ctx, fake_backend)
    clock = Clock()

    def slow() -> Any:  # Gemini answers after the 45 s limit
        clock.now += 50
        return reply(call("get_health_summary"))

    client.outcomes = [slow]
    page = _page(window)
    page.agent_clock = clock
    page.send("My laptop is very slow")
    _wait_idle(qtbot, page)
    assert _steps(page).state == "failed"
    note = t("agent.fallback", "en", reason=t("agent.reason.timeout", "en"))
    assert note in _texts(page)
    d = page.diagnosis_cards[-1].diagnosis
    assert d.source is DiagnosisSource.RULES and d.issue_category is IssueCategory.HIGH_CPU
    assert not page.busy and len(client.calls) == 1


def test_budget_exhausted_uses_rules(qtbot, window, ctx: AppContext, fake_backend, client: ScriptedClient) -> None:
    _cpu_backend(ctx, fake_backend)
    cloud = StubProvider("gemini", error=AIProviderError("quota"))
    local = StubProvider("ollama", error=AIProviderError("down"), cloud=False)
    ctx.engine._providers = lambda s: [cloud, local]  # noqa: SLF001
    ctx.agent_budget.spend(ctx.settings.agent_daily_token_budget)
    assert ctx.settings.agent_available and not ctx.agent_available()
    page = _page(window)
    page.send("My laptop is very slow")
    _wait_idle(qtbot, page)
    assert t("agent.budget", "en") in _texts(page)
    assert page.column_widget.findChildren(AgentSteps) == []
    assert page.diagnosis_cards[-1].diagnosis.source is DiagnosisSource.RULES
    qtbot.waitUntil(lambda: len(local.requests) == 1, timeout=5000)
    assert client.calls == [] and cloud.requests == []  # no Gemini call at all


def test_no_key_uses_today_flow(qtbot, window, ctx: AppContext, fake_backend, client: ScriptedClient) -> None:
    ctx.settings = ctx.settings.model_copy(update={"gemini_api_key": None})
    _cpu_backend(ctx, fake_backend)
    cloud = StubProvider("gemini", error=AIProviderError("quota"))
    ctx.engine._providers = lambda s: [cloud]  # noqa: SLF001
    assert not ctx.agent_available()
    page = _page(window)
    page.send("My laptop is very slow")
    _wait_idle(qtbot, page)
    assert t("voice.ack", "en") in _texts(page)  # today's acknowledgement
    assert page.column_widget.findChildren(AgentSteps) == []
    assert page.diagnosis_cards[-1].diagnosis.source is DiagnosisSource.RULES
    qtbot.waitUntil(lambda: len(cloud.requests) == 1, timeout=5000)  # today's refine, unchanged
    assert client.calls == []
    assert page.agent_session is None


def test_fallback_does_not_call_cloud_refine(qtbot, window, ctx: AppContext, fake_backend,
                                             client: ScriptedClient) -> None:
    from google.genai import types

    _cpu_backend(ctx, fake_backend)
    cloud = StubProvider("gemini", error=AIProviderError("quota"))
    local = StubProvider("ollama", error=AIProviderError("down"), cloud=False)
    ctx.engine._providers = lambda s: [cloud, local]  # noqa: SLF001
    client.outcomes = [reply(types.Part(text="I think it is fine."))]  # no tool call: rejected
    page = _page(window)
    page.send("My laptop is very slow")
    _wait_idle(qtbot, page)
    note = t("agent.fallback", "en", reason=t("agent.reason.error", "en"))
    assert note in _texts(page)
    assert SECRET not in " ".join(_texts(page))
    assert page.diagnosis_cards[-1].diagnosis.source is DiagnosisSource.RULES
    qtbot.waitUntil(lambda: len(local.requests) == 1, timeout=5000)  # Ollama-only refine still runs
    assert cloud.requests == []
    qtbot.waitUntil(lambda: "not used" in page.diagnosis_cards[-1].ai_label.text(), timeout=5000)
    assert "gemini" not in page.diagnosis_cards[-1].ai_label.text()  # only the local provider was asked
    assert len(client.calls) == 1


def test_si_steps_and_summary(qtbot, window, ctx: AppContext, fake_backend, client: ScriptedClient) -> None:
    _cpu_backend(ctx, fake_backend)
    si_finish = {**FINISH_CPU, "summary": SI_SUMMARY, "factor": "යෙදුමක් ප්‍රොසෙසරය කාර්යබහුල කරයි.",
                 "explanation": "වඩාත්ම කාර්යබහුල යෙදුම මුළු CPU වලින් විශාල කොටසක් භාවිතා කළේය.",
                 "summary_en": "One app is using a lot of the processor.",
                 "factor_en": "An app is keeping the processor busy.",
                 "explanation_en": "The busiest app used a large share of total CPU."}
    assert SI_FACTOR  # the validator's own Sinhala examples are the reference
    client.outcomes = [reply(call("get_top_processes", sort_by="cpu", limit=3)),
                       reply(call("finish", **si_finish))]
    spoken: list = []
    page = _page(window, spoken)
    page.set_language(Language.SINHALA)
    page.send("laptop eka slow")
    _wait_idle(qtbot, page)
    steps = _steps(page)
    assert steps.steps == [t("agent.step.get_top_processes", "si")]
    assert steps.title_label.text().startswith(t("agent.thinking", "si").rstrip("…"))
    assert _summary(page) == SI_SUMMARY
    captions = [w.text() for w in page.column_widget.findChildren(QLabel, "AgentSummaryCaption")]
    assert captions and "One app is using a lot of the processor." in captions[-1]
    assert ("si", SI_SUMMARY) in spoken
    d = page.diagnosis_cards[-1].diagnosis
    assert d.language == "si" and d.english_text is not None


def test_agent_turn_audited_without_text(qtbot, window, ctx: AppContext, fake_backend,
                                         client: ScriptedClient) -> None:
    _cpu_backend(ctx, fake_backend)
    client.outcomes = [reply(call("get_top_processes", sort_by="cpu", limit=3), tokens=120),
                       reply(call("finish", **FINISH_CPU), tokens=80)]
    page = _page(window)
    page.send("My laptop is very slow because of Teams")
    _wait_idle(qtbot, page)
    [entry] = [e for e in ctx.audit.list_recent(40) if e.event_type == "agent.turn"]
    assert set(entry.details) == {"model", "tools", "tokens", "outcome"}
    assert entry.details["model"] == "agent-model"
    assert entry.details["tools"] == ["get_top_processes"]
    assert entry.details["tokens"] == 200 and entry.details["outcome"] == "finished"
    dumped = json.dumps(entry.details) + entry.message
    for text in ("Teams", "slow", "processor busy", SECRET):
        assert text not in dumped
    assert ctx.agent_budget.remaining() == ctx.settings.agent_daily_token_budget - 200


def test_new_conversation_clears_question(qtbot, window, ctx: AppContext, client: ScriptedClient) -> None:
    client.outcomes = [reply(call("ask_user", question="Is it slow in every app, or only one?"))]
    page = _page(window)
    page.send("my laptop is slow")
    qtbot.waitUntil(lambda: not page.busy, timeout=15000)
    assert page.agent_session.pending_question
    assert page.has_work_in_flight()
    page.reset_conversation()
    assert page.agent_session is None and not page.has_work_in_flight()
    page.send("yes")  # a new conversation: small talk again, never an answer to the old question
    assert t("chat.prompt", "en") in _texts(page)
    assert len(client.calls) == 1


def test_ticket_from_agent_session(qtbot, window, ctx: AppContext, client: ScriptedClient,
                                   monkeypatch: pytest.MonkeyPatch) -> None:
    from PySide6.QtCore import Qt

    monkeypatch.setattr(type(ctx.tickets), "ai_available", property(lambda self: False))
    client.outcomes = [reply(call("get_health_summary")), reply(call("check_network")),
                       reply(call("finish", **FINISH_OK))]
    page = _page(window)
    page.send("my laptop is slow")
    _wait_idle(qtbot, page)
    assert page.diagnosis_cards[-1].diagnosis.issue_category is IssueCategory.NO_ISSUE_DETECTED
    [offer] = page.ticket_offers
    qtbot.mouseClick(offer.create_button, Qt.MouseButton.LeftButton)
    qtbot.mouseClick(offer.skip_all_button, Qt.MouseButton.LeftButton)
    [ticket] = ctx.repos.tickets.list_recent()
    body = json.dumps(ticket.model_dump(mode="json"))
    assert "Investigated by the Gemini agent" in body
    assert t("agent.step.get_health_summary", "en") in body


def test_question_shows_real_app_names(qtbot, window, ctx: AppContext, fake_backend,
                                       client: ScriptedClient) -> None:
    _cpu_backend(ctx, fake_backend)
    assert not ctx.settings.share_process_names_with_cloud_ai  # aliasing on
    client.outcomes = [reply(call("get_top_processes", sort_by="cpu", limit=3)),
                       reply(call("ask_user", question="Do you need application A open right now?"))]
    spoken: list = []
    page = _page(window, spoken)
    page.send("My laptop is very slow")
    qtbot.waitUntil(lambda: not page.busy, timeout=15000)
    sent = json.dumps([r.data for r in page._agent.box.results])  # noqa: SLF001 - what the tools sent Gemini
    assert "Teams" not in sent and "application A" in sent  # Gemini only ever saw the alias
    assert "Do you need Teams.exe open right now?" in _texts(page)
    assert ("en", "Do you need Teams.exe open right now?") in spoken
    assert "application A" not in " ".join(_texts(page))


def test_voice_mode_question_never_says_the_real_name(qtbot, window, ctx: AppContext, fake_backend,
                                                    client: ScriptedClient) -> None:
    # Voice mode: the agent's question (de-aliased on screen) reaches Gemini Live with the app named neutrally.
    _cpu_backend(ctx, fake_backend)
    client.outcomes = [reply(call("get_top_processes", sort_by="cpu", limit=3)),
                       reply(call("ask_user", question="Do you need application A open right now?"))]
    page = _page(window)
    said: list[str] = []
    page.voice.live_say = lambda text: said.append(text) or True
    page.send("My laptop is very slow")
    qtbot.waitUntil(lambda: not page.busy, timeout=15000)
    assert "Do you need Teams.exe open right now?" in _texts(page)  # the real name on screen
    assert f"Do you need {t('voice.app_phrase', 'en')} open right now?" in said
    assert all("Teams" not in text for text in said)


def test_reset_during_running_turn_drops_the_result(qtbot, window, ctx: AppContext,
                                                    client: ScriptedClient) -> None:
    import threading

    from PySide6.QtCore import QCoreApplication, QEvent
    from PySide6.QtWidgets import QApplication

    release, started = threading.Event(), threading.Event()

    def blocked() -> Any:  # Gemini is still thinking when the user starts a new conversation
        started.set()
        assert release.wait(10)
        return reply(call("get_health_summary"))

    client.outcomes = [blocked, reply(call("finish", **FINISH_OK))]
    page = _page(window)
    page.send("my laptop is slow")
    assert started.wait(10) and page.busy
    page.reset_conversation()
    QApplication.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)  # the old step list is gone
    assert not page.busy and not page.has_work_in_flight()
    release.set()
    qtbot.waitUntil(lambda: any(e.event_type == "agent.turn" for e in ctx.audit.list_recent(20)), timeout=15000)
    qtbot.wait(200)  # let the (dropped) step and result deliveries run
    QApplication.processEvents()
    assert page.diagnosis_cards == [] and page.column_widget.findChildren(AgentSteps) == []
    assert page.agent_session is None and not page.busy
    assert len(client.calls) == 2  # the old turn finished on its worker; nothing reached the new chat


# ---- fix wave ----------------------------------------------------------------------------------------
def test_unshown_question_is_not_pending(qtbot, window, ctx: AppContext, client: ScriptedClient,
                                         monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(text: str, aliases: dict) -> str:
        raise RuntimeError("could not show the question")

    monkeypatch.setattr("app.ui.pages.assistant_page.dealias_text", broken)
    client.outcomes = [reply(call("ask_user", question="Is it slow in every app, or only one?"))]
    page = _page(window)
    page.send("my laptop is slow")
    qtbot.waitUntil(lambda: not page.busy, timeout=15000)
    assert "Is it slow in every app, or only one?" not in _texts(page)
    assert page.agent_session is not None and page.agent_session.pending_question is None
    assert not page.has_work_in_flight()
    page.send("yes")  # small talk again, not an answer to a question nobody saw
    assert t("chat.prompt", "en") in _texts(page)
    assert len(client.calls) == 1


def test_second_problem_has_only_its_own_steps(qtbot, window, ctx: AppContext, fake_backend,
                                               client: ScriptedClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from PySide6.QtCore import Qt

    monkeypatch.setattr(type(ctx.tickets), "ai_available", property(lambda self: False))
    client.outcomes = [reply(call("get_top_processes", sort_by="cpu", limit=3)), reply(call("finish", **FINISH_OK))]
    page = _page(window)
    page.send("my laptop is slow")
    _wait_idle(qtbot, page)
    assert page.diagnosis_cards[-1].diagnosis.agent_steps == ["get_top_processes"]

    client.outcomes = [reply(call("check_network")),
                       reply(call("finish", **{**FINISH_OK, "evidence_ids": ["t1"]})),  # t1 is gone
                       reply(call("finish", **{**FINISH_OK, "evidence_ids": ["t2"]}))]
    page.send("the wifi keeps dropping")
    _wait_idle(qtbot, page, cards=2)
    second = page.diagnosis_cards[-1].diagnosis
    assert second.source is DiagnosisSource.GEMINI_AGENT
    assert second.agent_steps == ["check_network"]
    rejected = [p.function_response.response for p in client.calls[-1]["contents"][-1].parts
                if p.function_response is not None]
    assert rejected[0]["status"] == "rejected"  # t1 belonged to the first problem
    offer = [o for o in page.ticket_offers if o.ticket is None][-1]
    qtbot.mouseClick(offer.create_button, Qt.MouseButton.LeftButton)
    qtbot.mouseClick(offer.skip_all_button, Qt.MouseButton.LeftButton)
    [ticket] = ctx.repos.tickets.list_recent()
    body = json.dumps(ticket.model_dump(mode="json"))
    assert t("agent.step.check_network", "en") in body
    assert t("agent.step.get_top_processes", "en") not in body


def test_one_disk_scan_per_turn(qtbot, window, ctx: AppContext, fake_backend, client: ScriptedClient) -> None:
    from app.diagnosis.temp_scan import TempScanResult
    from tests.fakes import GB, RawDisk

    fake_backend.disk_list = [RawDisk("C:\\", 500 * GB, 495 * GB, 5 * GB)]  # 1 % free: the disk rule scans
    for _ in range(3):
        ctx.monitoring.tick()
    scans: list[int] = []
    ctx.engine._temp_scanner = lambda: scans.append(1) or TempScanResult(  # noqa: SLF001
        reclaimable_bytes=3 * GB, files=10, older_than_days=1, complete=True)
    ctx.engine._recycle_bin = lambda: (0, 0)  # noqa: SLF001
    client.outcomes = [reply(call("get_disk_details"), call("run_rules")),
                       reply(call("finish", **{**FINISH_OK, "category": "low_disk", "evidence_ids": ["t1"]}))]
    page = _page(window)
    page.send("my disk is full")
    _wait_idle(qtbot, page)
    assert page.diagnosis_cards[-1].diagnosis.issue_category is IssueCategory.LOW_DISK
    assert len(scans) == 1


def test_provider_unavailable_ends_the_pending_question(qtbot, window, ctx: AppContext,
                                                       client: ScriptedClient) -> None:
    client.outcomes = [reply(call("get_health_summary")),
                       reply(call("ask_user", question="Is it slow in every app, or only one?"))]
    page = _page(window)
    page.send("my laptop is slow")
    qtbot.waitUntil(lambda: not page.busy, timeout=15000)
    assert page.agent_session.pending_question and page.agent_session.steps == ["get_health_summary"]

    def unavailable(settings: Any) -> Any:
        raise RuntimeError("no provider")

    ctx.agent_provider_factory = unavailable
    page.send("only one")
    _wait_idle(qtbot, page)
    assert page.diagnosis_cards[-1].diagnosis.source is DiagnosisSource.RULES
    session = page.agent_session
    assert session.pending_question is None  # (the rules card's ticket offer may still be open)
    assert session.steps == [] and session.messages == [] and session.contents == []
    assert session._open_responses == [] and page._agent.box.results == []  # noqa: SLF001


def _app_names_sent(calls: list) -> set[str]:
    import re

    text = " ".join(str([x.model_dump(mode="json") for x in c["contents"]]) for c in calls)
    return set(re.findall(r"Teams\.exe|application [A-Z]\b", text))


def test_turning_name_sharing_off_mid_conversation_takes_effect_at_once(qtbot, window, ctx: AppContext,
                                                                        fake_backend, client: ScriptedClient) -> None:
    """The tool box and its aliaser were built once per conversation: after the user turned "Share process names
    with cloud AI" off, the same chat kept sending real app names until "New conversation"."""
    _cpu_backend(ctx, fake_backend)
    ctx.update_preferences({"share_process_names_with_cloud_ai": True})
    client.outcomes = [reply(call("get_top_processes", sort_by="cpu", limit=3)), reply(call("finish", **FINISH_OK))]
    page = _page(window, [])
    page.send("My laptop is very slow")
    _wait_idle(qtbot, page)
    first = len(client.calls)
    assert "Teams.exe" in _app_names_sent(client.calls[:first])  # sharing on: the real name, as the user chose

    ctx.update_preferences({"share_process_names_with_cloud_ai": False})
    client.outcomes = [reply(call("get_top_processes", sort_by="cpu", limit=3)), reply(call("finish", **FINISH_OK))]
    page.send("It is still slow")
    _wait_idle(qtbot, page, cards=2)
    sent = _app_names_sent(client.calls[first:])
    assert "Teams.exe" not in sent and "application A" in sent  # nor resent from the earlier turn's history
    assert page._agent.box.aliaser.enabled
