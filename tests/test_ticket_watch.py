"""Keep watching a ticket: which tickets are watched, recurrences of the problem, and the re-check."""

from __future__ import annotations

import json
from datetime import timedelta

import pytest

from app.core.models import Ticket, TicketStatus, VerificationVerdict, utc_now
from app.core.orchestrator import AppContext
from app.core.red_alert import RedKind, RedProblem
from app.tickets import watch
from app.tickets.models import TicketFacts
from app.tickets.watch import TicketReference
from app.verification.models import Focus, MetricWindow, RecheckResult, Sample
from app.verification.service import VerificationCancelled


# ---- helpers ----------------------------------------------------------------------------------------------
def _window(cpu: float = 96.0, n: int = 30, *, memory: float = 50.0, disk_mount: str | None = None,
            disk_free: float | None = None) -> MetricWindow:
    end = utc_now()
    at = [end - timedelta(seconds=n - i) for i in range(n)]
    return MetricWindow(phase="reference", started_at=at[0], ended_at=end,
                        cpu=[Sample(at=a, value=cpu) for a in at], memory=[Sample(at=a, value=memory) for a in at],
                        disk_mount=disk_mount, disk_total_gb=500.0 if disk_mount else None,
                        disk_free_gb=[Sample(at=a, value=disk_free) for a in at] if disk_free is not None else [])


def _reference(focus: Focus = Focus.CPU, *, window: MetricWindow | None = None, mount: str | None = None) -> dict:
    return TicketReference(focus=focus, disk_mount=mount, window=window,
                           source="diagnosis" if window else "none").model_dump(mode="json")


_CATEGORY = {Focus.CPU: "high_cpu", Focus.MEMORY: "high_memory", Focus.DISK: "low_disk", Focus.NETWORK: "network"}


def _ticket(ctx: AppContext, n: int, focus: Focus = Focus.CPU, *, status: str = "draft", age_days: float = 0,
            reference: dict | None | bool = True, mount: str | None = None, demo: bool = False) -> Ticket:
    """A stored (or demo) ticket built from minimal facts."""
    created = utc_now() - timedelta(days=age_days)
    facts = TicketFacts(ticket_id=f"{'DEMO' if demo else 'UNS'}-T{n:03d}", created_at=created, session_id=None,
                        problem="slow", category=_CATEGORY[focus], severity="medium", simulated=demo,
                        triage_version=2)
    ref = _reference(focus, window=_window(), mount=mount) if reference is True else reference
    ticket = ctx.tickets._from_facts(facts, status=status, reference=ref)  # noqa: SLF001
    if demo:
        ctx.tickets.demo_tickets.insert(0, ticket)
    else:
        ctx.repos.tickets.add(ticket)
    return ticket


def _cpu_episode() -> RedProblem:
    return RedProblem(RedKind.CPU, "CPU usage is very high", "The CPU is at 96%. chrome.exe is using the most.")


def _events(ctx: AppContext, ticket: Ticket, kind: str = "recurrence") -> int:
    return ctx.repos.tickets.count_events(ticket.id, kind)


class FakeVerification:
    """Stands in for VerificationService: a fixed reference window and a fixed re-check result."""

    def __init__(self, *, window: MetricWindow | None = None, verdict: VerificationVerdict = VerificationVerdict.IMPROVED,
                 still_present: bool = False, cancel: bool = False, during=None) -> None:  # noqa: ANN001
        self.window, self.verdict, self.still, self.raise_cancel, self.during = window, verdict, still_present, cancel, during
        self.captured: list[tuple] = []
        self.observed: list[tuple] = []

    def capture_window(self, focus, since, until, *, disk_mount, simulated, phase="reference"):  # noqa: ANN001, ANN201
        self.captured.append((focus, since, until, disk_mount, simulated))
        return self.window

    def observe_recheck(self, reference, focus, *, lang="en", on_event=lambda e: None):  # noqa: ANN001, ANN201
        self.observed.append((reference, focus, lang))
        started = utc_now()
        if self.raise_cancel:
            raise VerificationCancelled("closing")
        if self.during is not None:
            self.during()
        return RecheckResult(verdict=self.verdict, still_present=self.still,
                             explanation="CPU went from 96% to 12% after the fix.", reasons=["note"],
                             comparisons=[], started_at=started, finished_at=utc_now())

    def cancel(self) -> None:
        pass


def _cpu_diagnosis(ctx: AppContext, *, simulated: bool = False, cpu: float = 96.0):  # noqa: ANN202
    from app.diagnosis.engine import DiagnosticEngine
    from tests.diag_helpers import evidence

    ev = evidence(cpu_avg=cpu, cpu_high=1.0 if cpu >= 90 else 0.0, simulated=simulated)
    engine = DiagnosticEngine(lambda: ev, lambda: ctx.settings)
    engine.min_sampling_s = engine.evidence_wait_s = 0
    return engine.diagnose("slow", "en")


# ---- pure rules ---------------------------------------------------------------------------------------------
def test_focus_for_category() -> None:
    assert watch.focus_for_category("high_cpu") is Focus.CPU
    assert watch.focus_for_category("high_memory") is Focus.MEMORY
    assert watch.focus_for_category("low_disk") is Focus.DISK
    assert watch.focus_for_category("network") is Focus.NETWORK
    for category in ("no_issue_detected", "insufficient_data", "", None):
        assert watch.focus_for_category(category) is None
    assert (watch.WATCH_DAYS, watch.MAX_RECURRENCES, watch.SHOWN_RECURRENCES, watch.RECENT_RECURRENCE_H) == (14, 20, 5, 24)
    assert watch.RED_FOCUS == {RedKind.CPU: Focus.CPU, RedKind.MEMORY: Focus.MEMORY, RedKind.DISK: Focus.DISK}


def test_is_watched_limits(ctx: AppContext) -> None:
    now = utc_now()
    assert watch.is_watched(_ticket(ctx, 1), now)
    assert watch.is_watched(_ticket(ctx, 2, status="sent_by_user"), now)
    assert not watch.is_watched(_ticket(ctx, 3, status="closed"), now)
    assert not watch.is_watched(_ticket(ctx, 4, status="closed_verified"), now)
    assert not watch.is_watched(_ticket(ctx, 5, age_days=15), now)
    assert watch.is_watched(_ticket(ctx, 6, age_days=13.9), now)
    assert not watch.is_watched(_ticket(ctx, 7, reference=None), now)  # pre-feature ticket
    assert watch.can_recheck(_ticket(ctx, 8), now)
    assert not watch.can_recheck(_ticket(ctx, 9, reference=_reference(window=None)), now)


def test_recurrence_only_hits_watched_matching_tickets(ctx: AppContext) -> None:
    cpu_a, cpu_b = _ticket(ctx, 1), _ticket(ctx, 2, status="sent_by_user")
    memory = _ticket(ctx, 3, Focus.MEMORY)
    closed = _ticket(ctx, 4, status="closed")
    old = _ticket(ctx, 5, age_days=15)
    disk_c = _ticket(ctx, 6, Focus.DISK, mount="C:\\")
    network = _ticket(ctx, 7, Focus.NETWORK)

    hit = ctx.tickets.note_recurrence(_cpu_episode())
    assert sorted(hit) == sorted([cpu_a.id, cpu_b.id])
    assert [_events(ctx, t) for t in (cpu_a, cpu_b, memory, closed, old, disk_c, network)] == [1, 1, 0, 0, 0, 0, 0]
    [event] = ctx.repos.tickets.events(cpu_a.id)
    assert event["details"] == {"message": _cpu_episode().message, "kind": "cpu"}
    stored = ctx.repos.tickets.get(cpu_a.id)
    assert "## Since this ticket was prepared" in stored.body_markdown and "chrome.exe is using the most" in stored.body_markdown
    assert stored.reference == cpu_a.reference  # the reference survives the re-render

    disk_d = RedProblem(RedKind.DISK, "Drive D: is almost full", "Drive D: is 97% full, 2.0 GB free.")
    assert ctx.tickets.note_recurrence(disk_d, "D:\\") == []
    assert ctx.tickets.note_recurrence(disk_d, "c:") == [disk_c.id]  # same drive: case and trailing "\" ignored
    assert sum(e.event_type == "ticket.recurrence" for e in ctx.audit.list_recent(50)) == 3


def test_recurrence_cap_20(ctx: AppContext) -> None:
    ticket = _ticket(ctx, 1)
    for _ in range(25):
        ctx.tickets.note_recurrence(_cpu_episode())
    assert _events(ctx, ticket) == 20
    md = ctx.repos.tickets.get(ticket.id).body_markdown
    assert "Came back 20 or more times" in md and "Came back 20 times" not in md
    assert md.count("chrome.exe is using the most") == watch.SHOWN_RECURRENCES


def _result(verdict: VerificationVerdict, still: bool) -> RecheckResult:
    now = utc_now()
    return RecheckResult(verdict=verdict, still_present=still, explanation="x", reasons=[], comparisons=[],
                         started_at=now, finished_at=now)


def test_recheck_outcome_mapping() -> None:
    v = VerificationVerdict
    assert watch.recheck_outcome(_result(v.IMPROVED, False), False) == ("verified_fixed", "closed_verified")
    assert watch.recheck_outcome(_result(v.IMPROVED, True), False) == ("better_still_high", None)
    assert watch.recheck_outcome(_result(v.IMPROVED, False), True) == ("better_still_high", None)
    assert watch.recheck_outcome(_result(v.UNRESOLVED, True), False) == ("still_happening", None)
    assert watch.recheck_outcome(_result(v.INCONCLUSIVE, False), False) == ("couldnt_tell", None)


# ---- the reference --------------------------------------------------------------------------------------------
def test_capture_reference_refuses_window_without_problem(ctx: AppContext) -> None:
    fake = FakeVerification(window=_window(cpu=8.0))  # CPU was idle over the diagnosis time
    ctx._verification = fake  # noqa: SLF001
    diagnosis = _cpu_diagnosis(ctx)
    assert diagnosis.issue_category.value == "high_cpu"
    reference = ctx.tickets.capture_reference(diagnosis, session_id=None)
    assert reference is not None and reference.focus is Focus.CPU
    assert reference.window is None and reference.source == "none"
    [(focus, since, until, _, simulated)] = fake.captured
    assert focus is Focus.CPU and until == diagnosis.evidence_taken_at and not simulated
    assert (until - since).total_seconds() == pytest.approx(diagnosis.sampling_duration_s)

    ticket = ctx.tickets.create_from_screen("slow", diagnosis, [], reference=reference.model_dump(mode="json"))
    assert ctx.repos.tickets.get(ticket.id).reference["source"] == "none"
    assert ctx.tickets.note_recurrence(_cpu_episode()) == [ticket.id]  # still logs recurrences
    assert not watch.can_recheck(ticket, utc_now())
    with pytest.raises(ValueError):
        ctx.tickets.recheck(ticket)
    assert fake.observed == []


def test_capture_reference_keeps_a_window_that_shows_the_problem(ctx: AppContext) -> None:
    ctx._verification = FakeVerification(window=_window(cpu=96.0))  # noqa: SLF001
    reference = ctx.tickets.capture_reference(_cpu_diagnosis(ctx), session_id=None)
    assert reference.source == "diagnosis" and reference.window is not None


def test_no_focus_category_has_no_reference(ctx: AppContext) -> None:
    fake = FakeVerification(window=_window())
    ctx._verification = fake  # noqa: SLF001
    diagnosis = _cpu_diagnosis(ctx, cpu=10.0)
    assert diagnosis.issue_category.value == "no_issue_detected"
    assert ctx.tickets.capture_reference(diagnosis, session_id=None) is None
    ticket = ctx.tickets.create_from_screen("slow", diagnosis, [])
    assert ticket.reference is None and not watch.is_watched(ticket, utc_now())
    assert ctx.tickets.note_recurrence(_cpu_episode()) == [] and fake.captured == []


def test_capture_reference_prefers_same_focus_fix_after_window(ctx: AppContext, fake_backend) -> None:  # noqa: ANN001
    from tests.test_tickets import _diagnose, _fix_and_verify

    diagnosis, session_id = _diagnose(ctx, fake_backend)
    _, verification = _fix_and_verify(ctx, fake_backend, diagnosis, session_id, cpu_after=95.0)
    assert verification.verdict is VerificationVerdict.UNRESOLVED and verification.focus is Focus.CPU
    reference = ctx.tickets.capture_reference(diagnosis, session_id=session_id)
    assert reference.source == "fix_after" and reference.focus is Focus.CPU
    assert reference.window.started_at == verification.after.started_at

    # creating the ticket without a reference captures one too (every ticket with a focus is watched)
    ticket = ctx.tickets.create_for_session(session_id)
    assert ticket.reference["source"] == "fix_after" and watch.can_recheck(ticket, utc_now())
    assert ctx.repos.tickets.get(ticket.id).reference == ticket.reference
    data = json.loads(ctx.tickets.export_json(ticket))
    assert data["reference_focus"] == "cpu" and data["events"] == []


def test_capture_reference_falls_back_to_diagnosis_window_when_fix_after_is_quiet(
        ctx: AppContext, fake_backend) -> None:  # noqa: ANN001
    from app.verification import compare
    from tests.test_tickets import _diagnose, _fix_and_verify

    diagnosis, session_id = _diagnose(ctx, fake_backend)
    _, verification = _fix_and_verify(ctx, fake_backend, diagnosis, session_id, cpu_after=5.0)
    assert verification.focus is Focus.CPU and not compare.shows_problem(verification.after, Focus.CPU)
    fake = FakeVerification(window=_window(cpu=96.0))
    ctx._verification = fake  # noqa: SLF001
    reference = ctx.tickets.capture_reference(diagnosis, session_id=session_id)
    assert reference.source == "diagnosis" and reference.window is not None and len(fake.captured) == 1

    fake.window = _window(cpu=8.0)  # the diagnosis-time window is quiet too: no usable reference
    reference = ctx.tickets.capture_reference(diagnosis, session_id=session_id)
    assert reference.source == "none" and reference.window is None


# ---- the re-check --------------------------------------------------------------------------------------------
def test_recheck_closes_verified_and_renders(ctx: AppContext) -> None:
    fake = FakeVerification(verdict=VerificationVerdict.IMPROVED, still_present=False)
    ctx._verification = fake  # noqa: SLF001
    ticket = _ticket(ctx, 1)
    ctx.tickets.note_recurrence(_cpu_episode())
    ctx.tickets.note_recurrence(_cpu_episode())

    updated = ctx.tickets.recheck(ticket)
    [(reference, focus, lang)] = fake.observed
    assert focus is Focus.CPU and lang == "en" and reference.cpu  # the stored window, rebuilt
    assert updated.status == TicketStatus.CLOSED_VERIFIED.value
    stored = ctx.repos.tickets.get(ticket.id)
    assert stored.status == "closed_verified" and stored.body_markdown == updated.body_markdown
    [recheck] = [e for e in stored.events if e["kind"] == "recheck"]
    assert recheck["details"]["outcome"] == "verified_fixed" and recheck["details"]["verdict"] == "improved"
    assert recheck["details"]["recent_recurrences"] == 2
    md = updated.body_markdown
    assert "## Since this ticket was prepared" in md and ": Verified fixed" in md and "### Re-check " in md
    assert "after IT's fix" in md and "CPU went from 96% to 12% after the fix." in md
    assert ("It came back 2 times in the last 24 h; one quiet window may not catch an intermittent problem."
            in md)
    assert "| Status | closed verified |" in md
    assert not watch.is_watched(updated, utc_now())  # closed: no longer watched
    audit = next(e for e in ctx.audit.list_recent(30) if e.event_type == "ticket.recheck")
    assert audit.details["outcome"] == "verified_fixed" and audit.details["to"] == "closed_verified"
    data = json.loads(ctx.tickets.export_json(updated))
    assert [e["kind"] for e in data["events"]] == ["recurrence", "recurrence", "recheck"]

    # a later status change keeps the events and the reference
    reopened = ctx.tickets.set_status(updated, TicketStatus.DRAFT)
    assert reopened.reference == ticket.reference and "## Since this ticket was prepared" in reopened.body_markdown


def test_recurrence_during_recheck_blocks_closing(ctx: AppContext) -> None:
    ctx._verification = FakeVerification(  # noqa: SLF001
        verdict=VerificationVerdict.IMPROVED, during=lambda: ctx.tickets.note_recurrence(_cpu_episode()))
    ticket = _ticket(ctx, 1)
    updated = ctx.tickets.recheck(ticket)
    assert updated.status == "draft" and ": Better, but still high" in updated.body_markdown


@pytest.mark.parametrize(("verdict", "label"), [(VerificationVerdict.UNRESOLVED, "Still happening"),
                                                 (VerificationVerdict.INCONCLUSIVE, "Couldn't tell")])
def test_recheck_that_does_not_close(ctx: AppContext, verdict: VerificationVerdict, label: str) -> None:
    ctx._verification = FakeVerification(verdict=verdict, still_present=True)  # noqa: SLF001
    ticket = _ticket(ctx, 1)
    updated = ctx.tickets.recheck(ticket)
    assert updated.status == "draft" and f": {label}" in updated.body_markdown
    assert watch.can_recheck(updated, utc_now())  # can be checked again


def test_recheck_does_not_override_status_changed_during_measurement(ctx: AppContext) -> None:
    ticket = _ticket(ctx, 1)
    ctx._verification = FakeVerification(  # noqa: SLF001
        verdict=VerificationVerdict.IMPROVED, still_present=False,
        during=lambda: ctx.tickets.set_status(ticket, TicketStatus.CLOSED))
    updated = ctx.tickets.recheck(ticket)
    stored = ctx.repos.tickets.get(ticket.id)
    assert updated.status == stored.status == "closed"
    assert [e["kind"] for e in stored.events] == ["recheck"]
    assert stored.events[0]["details"]["outcome"] == "verified_fixed"  # the measurement is still recorded


def test_user_status_change_during_recheck_wins_even_if_still_watched(ctx: AppContext) -> None:
    ticket = _ticket(ctx, 1)
    ctx._verification = FakeVerification(  # noqa: SLF001
        verdict=VerificationVerdict.IMPROVED, still_present=False,
        during=lambda: ctx.tickets.set_status(ticket, TicketStatus.SENT_BY_USER))
    updated = ctx.tickets.recheck(ticket)
    stored = ctx.repos.tickets.get(ticket.id)
    assert updated.status == stored.status == "sent_by_user"  # "sent by you" is still watched, but it was a choice
    assert [e["kind"] for e in stored.events] == ["recheck"]
    assert stored.events[0]["details"]["outcome"] == "verified_fixed"


def test_recurrence_skips_ticket_closed_after_listing(ctx: AppContext, monkeypatch) -> None:  # noqa: ANN001
    ticket = _ticket(ctx, 1)
    stale = ctx.tickets.list_tickets()  # read while the ticket was still a draft
    ctx.tickets.set_status(ticket, TicketStatus.CLOSED)
    monkeypatch.setattr(ctx.tickets, "list_tickets", lambda: stale)
    assert ctx.tickets.note_recurrence(_cpu_episode()) == []
    assert _events(ctx, ticket) == 0 and ctx.repos.tickets.get(ticket.id).status == "closed"


def test_recheck_cancelled_records_nothing(ctx: AppContext) -> None:
    ctx._verification = FakeVerification(cancel=True)  # noqa: SLF001
    ticket = _ticket(ctx, 1)
    before = ctx.repos.tickets.get(ticket.id)
    with pytest.raises(VerificationCancelled):
        ctx.tickets.recheck(ticket)
    after = ctx.repos.tickets.get(ticket.id)
    assert after == before and after.events == [] and after.status == "draft"
    assert not any(e.event_type == "ticket.recheck" for e in ctx.audit.list_recent(30))


def test_demo_tickets_watched_in_memory_only(ctx: AppContext) -> None:
    ctx.settings = ctx.settings.model_copy(update={"demo_mode": True})
    ctx._verification = FakeVerification(window=_window())  # noqa: SLF001
    diagnosis = _cpu_diagnosis(ctx, simulated=True)
    reference = ctx.tickets.capture_reference(diagnosis, session_id=None)
    assert reference.source == "diagnosis"
    ticket = ctx.tickets.create_from_screen("slow", diagnosis, [], reference=reference.model_dump(mode="json"))
    assert ticket.is_demo and ticket.reference["focus"] == "cpu"
    real = _ticket(ctx, 1)  # a saved ticket is not touched while demo mode is on

    assert ctx.tickets.note_recurrence(_cpu_episode()) == [ticket.id]
    [demo] = ctx.tickets.demo_tickets
    assert len(demo.events) == 1 and "## Since this ticket was prepared" in demo.body_markdown
    assert "DEMO: simulated data" in demo.body_markdown
    assert _events(ctx, real) == 0

    closed = ctx.tickets.recheck(demo)
    assert closed.status == "closed_verified" and ctx.tickets.demo_tickets == [closed]
    assert [e["kind"] for e in closed.events] == ["recurrence", "recheck"]
    assert [t.id for t in ctx.repos.tickets.list_recent()] == [real.id]
    with ctx.db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM ticket_events").fetchone()[0] == 0
