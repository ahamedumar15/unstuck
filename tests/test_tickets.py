"""Phase 7: evidence-backed tickets, the optional AI ticket writer, baselines and productivity metrics.

Tickets here are generated from real recorded sessions: monitoring (mocked hardware) → diagnosis
→ approval → execution → verification → database → ticket.
"""

from __future__ import annotations

import json
import re
import time
from datetime import timedelta

import pytest

from app.ai.base import AIProviderError, AIValidationError
from app.core.models import TicketStatus, VerificationVerdict, utc_now
from app.core.orchestrator import AppContext
from app.metrics.dashboard import compute, weekly
from app.metrics.productivity import Baseline, ProductivityTracker
from app.tickets import render
from app.tickets.models import TICKET_FIELDS, TicketFacts
from app.verification.service import VerificationConfig, VerificationService


# ---- helpers: a real recorded session --------------------------------------------------------------------
def _diagnose(ctx: AppContext, fake_backend, problem: str = "My laptop is very slow", lang: str = "en",  # noqa: ANN001
              cpu: float = 96.0, teams_cpu: float = 400.0):
    fake_backend.procs[0] = fake_backend.procs[0].__class__(pid=10, name="Teams.exe", cpu_percent=teams_cpu,
                                                            rss_bytes=900 * 1024**2, memory_percent=5.5)
    fake_backend.cpu = cpu
    ctx.start_monitoring()
    for _ in range(10):
        ctx.monitoring.tick()
    ctx.engine.min_sampling_s = ctx.engine.evidence_wait_s = 0
    diagnosis = ctx.engine.diagnose(problem, lang)
    session_id = ctx.record_diagnosis(problem, diagnosis)
    return diagnosis, session_id


def _fix_and_verify(ctx: AppContext, fake_backend, diagnosis, session_id: str, cpu_after: float):  # noqa: ANN001
    def tick_sleep(seconds: float) -> None:
        time.sleep(min(seconds, 0.01))
        ctx.monitoring.tick()

    store = ctx.monitoring.service.store
    ctx._verification = VerificationService(  # noqa: SLF001
        lambda: store, ctx.monitoring.ops_for,
        config=lambda: VerificationConfig(window_s=0.5, settle_s=0.0, poll_s=0.01, max_extension_s=2.0,
                                          target_every_s=0.1, target_reads_before=1),
        audit=ctx.repos.audit, fixes=ctx.repos.fixes, sleep=tick_sleep)
    x = ctx.actions
    preview = x.preview(diagnosis.recommended_action_id, dict(diagnosis.action_params), why="test",
                        session_id=session_id, category=diagnosis.issue_category.value, lang=diagnosis.language)
    result = x.execute(x.approve(preview).approval_id, preview)
    fake_backend.cpu = cpu_after
    return result, ctx.verification.observe_and_record(preview, result)


# ---- tickets from real sessions -------------------------------------------------------------------------
def test_unresolved_fix_produces_a_complete_evidence_backed_ticket(ctx: AppContext, fake_backend) -> None:
    diagnosis, session_id = _diagnose(ctx, fake_backend)
    assert diagnosis.recommended_action_id == "close_app"
    result, verification = _fix_and_verify(ctx, fake_backend, diagnosis, session_id, cpu_after=95.0)
    assert result.status.value == "succeeded" and verification.verdict is VerificationVerdict.UNRESOLVED

    ticket = ctx.tickets.create_for_session(session_id)
    facts = TicketFacts.model_validate(ticket.facts)
    assert re.fullmatch(r"UNS-\d{8}-001", ticket.id) and ticket.status == "draft" and not ticket.is_demo
    assert facts.problem == "My laptop is very slow" and facts.category == "high_cpu"
    assert facts.factor == diagnosis.likely_contributing_factor and facts.verdict == "unresolved"
    assert ticket.fields_populated == ticket.fields_total == len(TICKET_FIELDS)  # every required field has data
    [attempt] = facts.attempts
    assert attempt.decision == "approved" and attempt.result_status == "succeeded"
    assert attempt.verification == verification.explanation and attempt.comparisons[0].primary
    assert facts.next_steps[0].startswith("The approved fix ran but the measured problem did not improve")
    # the evidence is the measured evidence, unchanged
    assert [e.text for e in facts.evidence] == [e.text for e in diagnosis.evidence]
    md = ticket.body_markdown
    for section in ("## User's description", "## Likely contributing factor (not a confirmed cause)",
                    "## Measured evidence", "## Actions attempted, approvals and results", "## Limitations",
                    "## Suggested next investigation", "## Evidence completeness"):
        assert section in md
    assert render.NOT_SUBMITTED in md and "Unresolved" in md and "Close Teams.exe" in md
    assert ctx.repos.tickets.get(ticket.id).body_markdown == md  # persisted
    created = next(e for e in ctx.audit.list_recent(30) if e.event_type == "ticket.created")
    assert created.details["submitted"] is False and created.session_id == session_id


def test_ticket_exports_round_trip(ctx: AppContext, fake_backend) -> None:
    diagnosis, session_id = _diagnose(ctx, fake_backend)
    _fix_and_verify(ctx, fake_backend, diagnosis, session_id, cpu_after=95.0)
    ticket = ctx.tickets.create_for_session(session_id)
    data = json.loads(ctx.tickets.export_json(ticket))
    assert data["ticket"]["id"] == ticket.id and data["ticket"]["submitted_to_helpdesk"] is False
    # Everything but the internal list of real app names (kept locally for the AI summary's aliasing).
    assert "app_names" not in data["facts"]
    assert TicketFacts.model_validate(data["facts"]) == TicketFacts.model_validate(ticket.facts).model_copy(
        update={"app_names": None})
    assert data["completeness"]["fields_populated"] == 12
    assert ctx.tickets.export_markdown(ticket) == ticket.body_markdown


def test_no_safe_fix_and_no_attempt_ticket_is_honest_about_missing_fields(ctx: AppContext, fake_backend) -> None:
    diagnosis, session_id = _diagnose(ctx, fake_backend, teams_cpu=160.0)  # no app busy enough to close
    assert diagnosis.recommended_action_id == "create_it_ticket"
    ticket = ctx.tickets.create_for_session(session_id)
    facts = TicketFacts.model_validate(ticket.facts)
    assert facts.attempts == [] and facts.verdict is None
    assert ticket.fields_populated == 8  # no actions, approvals, execution or verification to report
    assert "No fix was attempted in this session." in ticket.body_markdown
    assert "missing: actions attempted, approval history, execution result, verification result" in ticket.body_markdown


@pytest.mark.parametrize("lang", ["si", "ta"])
def test_sinhala_tamil_sessions_become_english_tickets_keeping_the_original_words(
        ctx: AppContext, fake_backend, lang: str) -> None:
    problem = {"si": "මගේ ලැප්ටොප් එක ගොඩක් slow", "ta": "என் லேப்டாப் மிகவும் மெதுவாக உள்ளது"}[lang]
    diagnosis, session_id = _diagnose(ctx, fake_backend, problem=problem, lang=lang)
    _fix_and_verify(ctx, fake_backend, diagnosis, session_id, cpu_after=95.0)
    ticket = ctx.tickets.create_for_session(session_id)
    facts = TicketFacts.model_validate(ticket.facts)
    assert facts.problem == problem and facts.language == lang  # the user's words, unchanged
    english_only = "\n".join([facts.factor, facts.explanation, *(e.text for e in facts.evidence), *facts.ruled_out,
                              *facts.limitations, facts.attempts[0].title, facts.attempts[0].verification or ""])
    assert not re.search(r"[඀-෿஀-௿]", english_only)  # rendered in English for IT
    assert facts.attempts[0].title == "Close Teams.exe" and facts.attempts[0].verification
    numbers = lambda text: set(re.findall(r"\d+", text))  # noqa: E731
    assert numbers(diagnosis.evidence[0].text) == numbers(facts.evidence[0].text)  # same measurements


def test_status_changes_re_render_and_never_claim_submission(ctx: AppContext, fake_backend) -> None:
    _, session_id = _diagnose(ctx, fake_backend, teams_cpu=160.0)
    ticket = ctx.tickets.create_for_session(session_id)
    sent = ctx.tickets.set_status(ticket, TicketStatus.SENT_BY_USER)
    assert ctx.repos.tickets.get(ticket.id).status == "sent_by_user" and "| Status | sent by user |" in sent.body_markdown
    assert render.NOT_SUBMITTED in sent.body_markdown
    assert any(e.event_type == "ticket.status_changed" for e in ctx.audit.list_recent(10))


def test_demo_tickets_are_labelled_and_never_saved(ctx: AppContext) -> None:
    from app.diagnosis.engine import DiagnosticEngine
    from tests.diag_helpers import evidence

    ev = evidence(cpu_avg=96, cpu_high=1.0).model_copy(update={"is_simulated": True})
    engine = DiagnosticEngine(lambda: ev, lambda: ctx.settings)
    engine.min_sampling_s = engine.evidence_wait_s = 0
    diagnosis = engine.diagnose("slow", "en")
    ticket = ctx.tickets.create_from_screen("slow", diagnosis, [])
    assert ticket.is_demo and ticket.id.startswith("DEMO-") and "DEMO: simulated data" in ticket.body_markdown
    assert ctx.repos.tickets.list_recent() == [] and ctx.tickets.demo_tickets == [ticket]


# ---- AI ticket writer -------------------------------------------------------------------------------------
class StubGemini:
    def __init__(self, summary: str) -> None:
        self.summary, self.last_model, self.prompts = summary, "gemini-test", []

    def generate_json(self, prompt, schema, system, max_tokens=1024):  # noqa: ANN001, ANN201
        self.prompts.append(prompt)
        return json.dumps({"summary": self.summary})


def _online(ctx: AppContext) -> None:
    from pydantic import SecretStr

    ctx.settings = ctx.settings.model_copy(update={"offline_mode": False, "gemini_api_key": SecretStr("k" * 39)})


def _unresolved_ticket(ctx: AppContext, fake_backend):  # noqa: ANN001, ANN202
    diagnosis, session_id = _diagnose(ctx, fake_backend)
    _fix_and_verify(ctx, fake_backend, diagnosis, session_id, cpu_after=95.0)
    return ctx.tickets.create_for_session(session_id)


def test_ai_summary_is_added_without_changing_facts_and_names_stay_private(ctx: AppContext, fake_backend) -> None:
    ticket = _unresolved_ticket(ctx, fake_backend)
    _online(ctx)
    stub = StubGemini("The user reported a slow laptop. CPU use was high and application A was a likely contributing "
                      "factor. Closing it did not improve the measured CPU use, so the issue remains open for IT.")
    ctx.tickets._provider_factory = lambda settings: stub  # noqa: SLF001
    improved = ctx.tickets.improve_with_ai(ticket)
    assert "Teams.exe was a likely contributing factor" in improved.ai_summary  # restored locally
    assert "Teams.exe" not in stub.prompts[0]  # never sent to the cloud (sharing is off by default)
    assert improved.facts == ticket.facts and improved.writer == "Gemini (gemini-test)"
    assert "_Summary written by Gemini (gemini-test) from the facts below." in improved.body_markdown
    assert ctx.repos.tickets.get(ticket.id).ai_summary == improved.ai_summary


@pytest.mark.parametrize(("summary", "problem"), [
    ("The user reported a slow laptop. CPU was at 42% and closing application A did not help at all.", "numbers"),
    ("The root cause of the slow laptop is application A, which kept the CPU busy for the whole check.", "overclaims"),
    ("The slow laptop issue was fixed by closing application A, and CPU use is now within normal range.", "resolved"),
    ("The user reported a slow laptop and the ticket has been escalated to the service desk for review today.",
     "submitted"),
    ("The user reported a slow laptop. chrome.exe was probably keeping the processor busy during the check.", "apps"),
    # seen live from Gemini: numbers written as words can't be checked, so they are rejected
    ("The user reported a slow laptop. CPU averaged ninety-six percent while application A was running.", "spells"),
    ("The user reported a slow laptop. The check ran for ten seconds and application A was busy.", "spells"),
])
def test_ai_summaries_that_add_facts_are_rejected(ctx: AppContext, fake_backend, summary: str, problem: str) -> None:
    ticket = _unresolved_ticket(ctx, fake_backend)
    _online(ctx)
    ctx.tickets._provider_factory = lambda settings: StubGemini(summary)  # noqa: SLF001
    with pytest.raises(AIValidationError) as err:
        ctx.tickets.improve_with_ai(ticket)
    assert problem in str(err.value)
    stored = ctx.repos.tickets.get(ticket.id)
    assert stored.ai_summary is None and stored.writer == "template"  # the template ticket is kept


def test_ai_writer_is_unavailable_offline(ctx: AppContext, fake_backend) -> None:
    ticket = _unresolved_ticket(ctx, fake_backend)
    assert not ctx.tickets.ai_available
    with pytest.raises(AIProviderError):
        ctx.tickets.improve_with_ai(ticket)


# ---- baselines ----------------------------------------------------------------------------------------------
def test_survey_baselines_resolve_by_category_with_their_source(ctx: AppContext) -> None:
    repo = ctx.repos.baselines
    assert ctx.baseline_for("high_cpu") == ctx.baseline and not ctx.baseline_for("high_cpu").is_set  # nothing invented
    repo.add(minutes=20, category="any", respondents=3, source="Team survey Nov 2026")
    any_baseline = ctx.baseline_for("high_cpu")
    assert any_baseline.seconds == 1200 and "all issues" in any_baseline.source and "3 respondents" in any_baseline.source
    repo.add(minutes=10, category="high_cpu", interactions=6, respondents=1, source="Team survey")
    repo.add(minutes=30, category="high_cpu", interactions=9, respondents=5, source="Team survey")
    cpu = ctx.baseline_for("high_cpu")
    assert cpu.seconds == 30 * 60 and cpu.interactions == 9  # respondent-weighted median
    assert "high cpu" in cpu.source and "2 entries, 6 respondents" in cpu.source
    with pytest.raises(ValueError):
        repo.add(minutes=0, source="x")
    with pytest.raises(ValueError):
        repo.add(minutes=5, source="  ")


def test_personal_baseline_is_the_last_fallback(ctx: AppContext) -> None:
    ctx.update_preferences({"manual_baseline_minutes": 12})
    baseline = ctx.baseline_for("network")
    assert baseline.seconds == 720 and baseline.source == "your personal baseline (Settings)"


# ---- metrics from real events -----------------------------------------------------------------------------
def test_dashboard_is_empty_not_invented_on_a_new_install(ctx: AppContext) -> None:
    board = compute(ctx.db)
    values = {m.key: m.value for m in board.employee + board.it + board.week}
    assert values["diagnosed"] == 0 and values["tickets"] == 0
    for key in ("avg_time", "steps", "saved", "fields", "triage", "week_saved"):
        assert values[key] is None  # shown as "—", never a made-up number
    assert all(m.method for m in board.employee + board.it)
    assert not any("avoid" in m.key for m in board.it)  # ticket avoidance is never claimed


def test_dashboard_counts_recorded_events(ctx: AppContext, fake_backend) -> None:
    diagnosis, session_id = _diagnose(ctx, fake_backend)
    _fix_and_verify(ctx, fake_backend, diagnosis, session_id, cpu_after=10.0)  # improved
    now = utc_now()
    tracker = ProductivityTracker(now=lambda: now - timedelta(seconds=90))
    tracker.message()
    tracker.approved()
    ctx.repos.productivity.add(tracker.report(VerificationVerdict.IMPROVED, now, Baseline(seconds=600, source="s"),
                                              category="high_cpu", session_id=session_id))
    d2, s2 = _diagnose(ctx, fake_backend, teams_cpu=160.0)
    ctx.tickets.create_for_session(s2)

    board = compute(ctx.db)
    v = {m.key: m for m in board.employee + board.it}
    assert v["diagnosed"].value == 2 and v["approved"].value == 1 and v["improved"].value == 1
    assert v["avg_time"].value == pytest.approx(90) and v["steps"].value == 2
    assert v["saved"].value == pytest.approx((600 - 90) / 60)
    assert v["tickets"].value == 1 and v["fields"].value == pytest.approx(8 / 12 * 100)
    assert v["triage"].display.endswith("of 13") and v["unresolved"].value == 1  # the ticket session
    week = {m.key: m.value for m in weekly(ctx.db)}
    assert week["week_tickets"] == 1 and week["week_improved"] == 1 and week["week_saved"] == pytest.approx(8.5)
    with ctx.db.connect() as conn:  # persisted weekly snapshot
        row = conn.execute("SELECT tickets_created, improved_fixes, minutes_saved FROM weekly_metrics").fetchone()
    assert (row[0], row[1]) == (1, 1) and row[2] == pytest.approx(8.5)
    assert ctx.repos.fixes.weekly_summary().tickets_generated == 1


def test_productivity_report_records_the_baseline_source(ctx: AppContext) -> None:
    now = utc_now()
    tracker = ProductivityTracker(now=lambda: now)
    tracker.message()
    report = tracker.report(VerificationVerdict.IMPROVED, now + timedelta(seconds=60),
                            Baseline(seconds=600, source="team survey median for all issues"))
    ctx.repos.productivity.add(report)
    [stored] = ctx.repos.productivity.list_recent()
    assert stored.baseline_source == "team survey median for all issues"
    assert "Baseline: team survey median for all issues." in report.lines()


# ---- tickets after a Gemini agent investigation ---------------------------------------------------------
def _agent_diagnosis(diagnosis, steps: list[str], lang: str = "en"):  # noqa: ANN001, ANN202
    from app.agent.compose import compose
    from app.agent.loop import Finished

    text = {"summary": "application A is busy.", "factor": "application A is using the processor",
            "explanation": "application A uses most of the processor."}
    finish = {"category": diagnosis.issue_category.value, **text, **{f"{k}_en": v for k, v in text.items()},
              "evidence_ids": [], "limitations": []}
    return compose(diagnosis, Finished(finish=finish, fix=None, steps=steps, tokens=10),
                   model_label="gemini-test", aliases={"application A": "Teams.exe"})


def test_ticket_names_the_agent_steps_in_english(ctx: AppContext, fake_backend) -> None:
    diagnosis, session_id = _diagnose(ctx, fake_backend, teams_cpu=160.0)
    agent = _agent_diagnosis(diagnosis, ["get_health_summary", "get_top_processes", "get_top_processes", "run_rules"])
    ctx.record_diagnosis("My laptop is very slow", agent, session_id=session_id, refined=True)
    facts = TicketFacts.model_validate(ctx.tickets.create_for_session(session_id).facts)
    assert facts.agent_steps == ["get_health_summary", "get_top_processes", "get_top_processes", "run_rules"]
    assert facts.diagnosis_source == "gemini_agent"
    body = ctx.tickets.create_for_session(session_id).body_markdown
    line = ("Investigated by the Gemini agent: Checked the current CPU, memory, disk and network readings, "
            "Looked at the busiest apps, Compared the readings with Unstuck's built-in rules")
    assert line in body
    assert body.index("## Likely contributing factor") < body.index(line) < body.index("## Measured evidence")


def test_tickets_without_agent_steps_render_unchanged(ctx: AppContext, fake_backend) -> None:
    _, session_id = _diagnose(ctx, fake_backend, teams_cpu=160.0)
    ticket = ctx.tickets.create_for_session(session_id)
    assert TicketFacts.model_validate(ticket.facts).agent_steps == []
    assert "Investigated by" not in ticket.body_markdown


def test_demo_ticket_from_the_screen_names_agent_steps(ctx: AppContext) -> None:
    from app.diagnosis.engine import DiagnosticEngine
    from tests.diag_helpers import evidence

    ev = evidence(cpu_avg=96, cpu_high=1.0).model_copy(update={"is_simulated": True})
    engine = DiagnosticEngine(lambda: ev, lambda: ctx.settings)
    engine.min_sampling_s = engine.evidence_wait_s = 0
    agent = _agent_diagnosis(engine.diagnose("slow", "en"), ["check_network", "not_a_step"])
    ticket = ctx.tickets.create_from_screen("slow", agent, [])
    assert "Investigated by the Gemini agent: Checked the internet connection\n" in ticket.body_markdown


def test_a_description_on_several_lines_stays_inside_its_quote() -> None:
    """The chat allows new lines (Shift+Enter): no line of the user's words may become a heading or a list item
    of the ticket itself, and the title stays on one line."""
    from app.tickets import render

    facts = TicketFacts(ticket_id="T-1", created_at=utc_now(), session_id=None, category="no_issue_detected",
                        severity="low", problem="Excel keeps freezing\n# when I open the budget file\n\n- also Teams")
    md = render.markdown(facts)
    quote = md.split("## User's description\n\n", 1)[1].split("\n\n", 1)[0]
    assert quote == "> Excel keeps freezing\n> # when I open the budget file\n>\n> - also Teams"
    assert "\n# when" not in md and "\n- also" not in md
    assert "\n" not in render.title(facts)
    assert md.startswith(f"# {render.title(facts)}\n")
    assert 'The user reported: "Excel keeps freezing # when I open the budget file - also Teams".' in md
