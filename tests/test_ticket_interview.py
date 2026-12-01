"""The IT-ticket interview: the four questions, how their answers render and count in a ticket."""

from __future__ import annotations

import json

import pytest

from app.core.models import utc_now
from app.tickets import interview, render
from app.tickets.models import TicketFacts

LANGS = ("en", "si", "ta")


def _facts(**overrides) -> TicketFacts:  # noqa: ANN003
    base = dict(ticket_id="T-1", created_at=utc_now(), session_id=None, problem="My laptop is slow",
                category="high_cpu", severity="medium", factor="Teams is busy")
    base.update(overrides)
    return TicketFacts(**base)


def test_questions_and_answers_are_exactly_the_spec():
    spec = {
        "started": ("just_now", "earlier_today", "this_week", "longer_ago"),
        "impact": ("cannot_work", "slowing_down", "annoying"),
        "recurring": ("first_time", "keeps_coming_back"),
        "changed": ("update", "new_app", "network_or_place", "nothing_known"),
    }
    assert [q.key for q in interview.QUESTIONS] == list(spec)
    assert {q.key: q.answers for q in interview.QUESTIONS} == spec


@pytest.mark.parametrize("lang", LANGS)
def test_every_question_and_answer_has_en_si_ta_text(lang):
    for q in interview.QUESTIONS:
        text = interview.question_text(q.key, lang)
        assert text and text != q.key
        if lang != "en":
            assert text != interview.question_text(q.key, "en")
        for answer in q.answers:
            label = interview.answer_text(q.key, answer, lang)
            assert label and label != answer
            if lang != "en":
                assert label != interview.answer_text(q.key, answer, "en")


@pytest.mark.parametrize("lang", LANGS)
def test_interview_chrome_strings_exist_in_every_language(lang):
    from app.i18n import t
    progress = t("ticket.interview.progress", lang, n=3, total=4)
    assert "3" in progress and "4" in progress
    assert t("ticket.interview.skip", lang) and t("ticket.interview.skip_all", lang)
    assert "7" in t("ticket.interview.meter", lang, n=5, total=7)
    assert t("ticket.offer.watching", lang)
    if lang != "en":
        assert t("ticket.offer.watching", lang) != t("ticket.offer.watching", "en")


def test_english_chrome_strings_are_exact():
    from app.i18n import t
    assert t("ticket.interview.progress", "en", n=2, total=4) == "Question 2 of 4"
    assert t("ticket.interview.skip", "en") == "Skip"
    assert t("ticket.interview.skip_all", "en") == "Skip questions"
    assert t("ticket.interview.meter", "en", n=10, total=13) == "IT-ready: 10 of 13"
    assert t("ticket.offer.watching", "en") == "Unstuck will keep watching for this problem."


def test_validate_drops_unknown():
    assert interview.validate({"impact": "cannot_work", "impact2": "x", "started": "bogus"}) == {
        "impact": "cannot_work"}


def test_user_report_section_and_triage_13():
    facts = _facts(triage_version=2, user_report={"impact": "cannot_work", "started": "this_week"})
    md = render.markdown(facts)
    assert "## Reported by the user" in md
    assert "**User-reported impact:** I can't work" in md
    assert "_Reported by the user in the interview; not measured._" in md
    assert md.index("## User's description") < md.index("## Reported by the user") < md.index(
        "## Likely contributing factor")
    done = render.completeness(facts)
    assert done["triage_total"] == 13
    base = render.completeness(_facts())["triage_answered"]
    assert done["triage_answered"] == base + 2
    answered = {item["question"]: item["answered"] for item in done["triage"]}
    assert answered["When did it start, per the user?"] is True
    assert answered["How much is it affecting work?"] is True
    assert answered["Has it happened before?"] is False
    assert answered["Did anything change just before?"] is False


def test_impact_never_changes_severity():
    facts = _facts(severity="medium", triage_version=2, user_report={"impact": "cannot_work"})
    assert facts.severity == "medium"
    assert "| Severity | Medium |" in render.markdown(facts)


def test_version_1_keeps_nine_questions():
    facts = _facts()
    assert facts.triage_version == 1 and facts.user_report == {}
    assert render.completeness(facts)["triage_total"] == 9
    assert "## Reported by the user" not in render.markdown(facts)


def test_empty_report_in_version_2_has_no_section_but_counts_13():
    facts = _facts(triage_version=2)
    assert "## Reported by the user" not in render.markdown(facts)
    assert render.completeness(facts)["triage_total"] == 13


def test_user_report_renders_english_for_si_ta():
    facts = _facts(language="si", triage_version=2, user_report={"recurring": "keeps_coming_back"})
    md = render.markdown(facts)
    assert "It keeps coming back" in md
    assert "Has this happened before" in md


def test_export_json_keeps_user_report_and_triage_version():
    facts = _facts(triage_version=2, user_report={"impact": "annoying"})
    payload = json.loads(render.export_json(facts, title_text="t", status="draft", severity="medium",
                                            summary_text="s", ai_summary=None, writer="template"))
    assert payload["facts"]["user_report"] == {"impact": "annoying"}
    assert payload["facts"]["triage_version"] == 2
    assert payload["completeness"]["triage_total"] == 13


# ---- creation with answers and the meter preview -----------------------------------------------------------
def _recorded_session(ctx, fake_backend):  # noqa: ANN001
    from tests.test_tickets import _diagnose, _fix_and_verify
    diagnosis, session_id = _diagnose(ctx, fake_backend)
    _fix_and_verify(ctx, fake_backend, diagnosis, session_id, cpu_after=95.0)
    return diagnosis, session_id


def test_ticket_created_with_answers_counts_them(ctx, fake_backend):  # noqa: ANN001
    diagnosis, session_id = _recorded_session(ctx, fake_backend)
    preview_answered, total = ctx.tickets.triage_preview(
        session_id=session_id, problem="My laptop is very slow", diagnosis=diagnosis, flows=[], started_at=None)
    assert total == 13
    ticket = ctx.tickets.create_for_session(session_id, user_report={"impact": "slowing_down", "bogus": "x"})
    facts = TicketFacts.model_validate(ticket.facts)
    assert facts.triage_version == 2 and facts.user_report == {"impact": "slowing_down"}
    assert ticket.triage_total == 13 and ticket.triage_answered == preview_answered + 1
    assert "## Reported by the user" in ticket.body_markdown
    created = next(e for e in ctx.audit.list_recent(30) if e.event_type == "ticket.created")
    assert created.details["submitted"] is False
    assert created.details["user_report_keys"] == ["impact"]


def test_ticket_without_answers_is_version_2_with_no_report(ctx, fake_backend):  # noqa: ANN001
    _, session_id = _recorded_session(ctx, fake_backend)
    ticket = ctx.tickets.create_for_session(session_id)
    facts = TicketFacts.model_validate(ticket.facts)
    assert facts.triage_version == 2 and facts.user_report == {} and ticket.triage_total == 13
    created = next(e for e in ctx.audit.list_recent(30) if e.event_type == "ticket.created")
    assert created.details["user_report_keys"] == []


def test_triage_preview_saves_nothing(ctx, fake_backend):  # noqa: ANN001
    diagnosis, session_id = _recorded_session(ctx, fake_backend)
    before_tickets = len(ctx.repos.tickets.list_recent())
    before_audit = len(ctx.audit.list_recent(200))
    answered, total = ctx.tickets.triage_preview(
        session_id=session_id, problem="My laptop is very slow", diagnosis=diagnosis, flows=[], started_at=None)
    assert total == 13 and 0 < answered < 13
    assert len(ctx.repos.tickets.list_recent()) == before_tickets
    assert len(ctx.audit.list_recent(200)) == before_audit


def test_triage_preview_and_demo_creation_from_screen(ctx):  # noqa: ANN001
    from app.diagnosis.engine import DiagnosticEngine
    from tests.diag_helpers import evidence

    ev = evidence(cpu_avg=96, cpu_high=1.0).model_copy(update={"is_simulated": True})
    engine = DiagnosticEngine(lambda: ev, lambda: ctx.settings)
    engine.min_sampling_s = engine.evidence_wait_s = 0
    diagnosis = engine.diagnose("slow", "en")
    answered, total = ctx.tickets.triage_preview(
        session_id=None, problem="slow", diagnosis=diagnosis, flows=[], started_at=None)
    assert total == 13 and ctx.tickets.demo_tickets == []
    ticket = ctx.tickets.create_from_screen("slow", diagnosis, [], user_report={"started": "just_now"},
                                            reference={"focus": "cpu", "disk_mount": None,
                                                       "window": None, "source": "none"})
    assert ticket.triage_total == 13 and ticket.triage_answered == answered + 1
    assert ticket.id.startswith("DEMO-") and ctx.repos.tickets.list_recent() == []
    assert ticket.reference == {"focus": "cpu", "disk_mount": None, "window": None, "source": "none"}
