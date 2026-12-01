"""Ticket service: generate, improve (optional AI summary), change status, export, keep watching.

Tickets are local drafts. Unstuck never submits them to a helpdesk; "sent by user" only records
that the user said they copied or exported it into their own system.

Keep watching: a ticket stores a reference (what it was about). While it is watched, red episodes of the
same problem are logged against it (``note_recurrence``), and "IT says it's fixed" runs a re-check that
measures a fresh window against that reference (``recheck``). Demo tickets do all of this in memory only.
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from app.ai.base import AIProviderError, AIValidationError
from app.config import Settings
from app.core.models import AuditActor, Ticket, TicketSeverity, TicketStatus, utc_now
from app.core.red_alert import RedProblem
from app.database.db import Database
from app.tickets import interview, render, watch
from app.tickets.ai_writer import ai_writer_available, write_summary
from app.tickets.facts import FlowRecord, facts_from_db, facts_from_memory
from app.tickets.models import TicketFacts
from app.tickets.watch import TicketReference
from app.verification import compare
from app.verification.models import Focus, MetricWindow, TimelineEvent

if TYPE_CHECKING:
    from app.verification.service import VerificationService

logger = logging.getLogger(__name__)

# A ticket is offered when the problem wasn't solved: unresolved/inconclusive verification, no safe
# automatic fix, or a diagnosis that couldn't find or measure the problem.
TICKET_VERDICTS = frozenset({"unresolved", "inconclusive"})
TICKET_CATEGORIES = frozenset({"no_issue_detected", "insufficient_data"})
TRIAGE_VERSION = 2  # new tickets carry the four questions only the user can answer


def _event_at(event: dict) -> datetime | None:
    try:
        return datetime.fromisoformat(event["occurred_at"])
    except (KeyError, TypeError, ValueError):
        return None


class TicketService:
    def __init__(self, db: Database, repos, settings: Callable[[], Settings], *,  # noqa: ANN001
                 provider_factory: Callable[[Settings], Any] | None = None,
                 now: Callable[[], datetime] = utc_now,
                 verification: VerificationService | Callable[[], VerificationService | None] | None = None) -> None:
        self._db = db
        self._repos = repos
        self._settings = settings
        self._provider_factory = provider_factory
        self._now = now
        self._verification = verification  # the service, or a callable returning it (the app builds it lazily)
        self._lock = threading.RLock()  # recurrences (UI thread) and a re-check (worker) may add events together
        self.demo_tickets: list[Ticket] = []  # demo mode: shown this session only, never saved

    # ------------------------------------------------------------------ create
    def create_for_session(self, session_id: str, *, user_report: dict[str, str] | None = None,
                           reference: dict | TicketReference | None = None) -> Ticket:
        """A ticket from a saved diagnostic session (diagnosis, fixes, approvals, verification).
        ``reference`` is the one captured when the interview opened; without it one is captured now."""
        now = self._now()
        facts = facts_from_db(self._db, session_id, self._repos.tickets.next_id(now), now,
                              user_report=interview.validate(user_report or {}), triage_version=TRIAGE_VERSION)
        if reference is None:
            reference = self._session_reference(facts)
        return self._save(self._from_facts(facts, reference=_reference_dict(reference)))

    def create_from_screen(self, problem: str, diagnosis: Any, flows: list[FlowRecord],
                           session_started_at: datetime | None = None, *, user_report: dict[str, str] | None = None,
                           reference: dict | TicketReference | None = None) -> Ticket:
        """Demo mode: the simulated session on screen (demo sessions are never stored)."""
        now = self._now()
        ticket_id = f"DEMO-{101 + len(self.demo_tickets)}"  # distinct from the static DEMO-0001 samples
        facts = facts_from_memory(problem, diagnosis, flows, ticket_id, now, session_started_at,
                                  user_report=interview.validate(user_report or {}), triage_version=TRIAGE_VERSION)
        if reference is None:
            reference = self.capture_reference(diagnosis, session_id=None)
        return self._save(self._from_facts(facts, reference=_reference_dict(reference)))

    def triage_preview(self, *, session_id: str | None, problem: str, diagnosis: Any, flows: list[FlowRecord],
                       started_at: datetime | None) -> tuple[int, int]:
        """(answered, total) of the triage questions for the measured part alone: the four user questions
        count as unanswered. Builds the facts only; nothing is saved or audited."""
        now = self._now()
        if session_id is None:
            facts = facts_from_memory(problem, diagnosis, flows, "PREVIEW", now, started_at,
                                      triage_version=TRIAGE_VERSION)
        else:
            facts = facts_from_db(self._db, session_id, "PREVIEW", now, triage_version=TRIAGE_VERSION)
        done = render.completeness(facts)
        return done["triage_answered"], done["triage_total"]

    def _from_facts(self, facts: TicketFacts, *, ai_summary: str | None = None, writer: str = "template",
                    status: str = TicketStatus.DRAFT.value, reference: dict | None = None,
                    events: list[dict] | tuple = ()) -> Ticket:
        done = render.completeness(facts)
        return Ticket(
            id=facts.ticket_id, session_id=facts.session_id, created_at=facts.created_at, title=render.title(facts),
            severity=TicketSeverity(facts.severity), status=status,
            summary=ai_summary or render.summary(facts),
            body_markdown=render.markdown(facts, ai_summary=ai_summary, writer=writer, status=status, events=events),
            is_demo=facts.simulated, facts=facts.model_dump(mode="json"), writer=writer, ai_summary=ai_summary,
            category=facts.category, verdict=facts.verdict, language=facts.language,
            fields_populated=done["fields_populated"], fields_total=done["fields_total"],
            triage_answered=done["triage_answered"], triage_total=done["triage_total"], updated_at=self._now(),
            reference=reference, events=list(events),
        )

    def _rebuilt(self, ticket: Ticket, *, status: str | None = None, ai_summary: str | None = None,
                 writer: str | None = None) -> Ticket:
        """The ticket re-rendered with its current events, keeping its reference, summary and writer."""
        facts = TicketFacts.model_validate(ticket.facts)
        return self._from_facts(facts, ai_summary=ai_summary if ai_summary is not None else ticket.ai_summary,
                                writer=writer or ticket.writer, status=status or ticket.status,
                                reference=ticket.reference, events=ticket.events)

    def _save(self, ticket: Ticket) -> Ticket:
        if ticket.is_demo:
            with self._lock:  # a recurrence or re-check may be rewriting the demo list at the same time
                self.demo_tickets.insert(0, ticket)
        else:
            self._repos.tickets.add(ticket)  # stores reference_json with the ticket
        self._audit("ticket.created", f"Ticket drafted: {ticket.id}", ticket, {
            "category": ticket.category, "verdict": ticket.verdict, "severity": ticket.severity.value,
            "fields": [ticket.fields_populated, ticket.fields_total],
            "triage": [ticket.triage_answered, ticket.triage_total], "writer": ticket.writer,
            "user_report_keys": sorted(ticket.facts.get("user_report") or {}), "submitted": False,
            "watch_focus": (ticket.reference or {}).get("focus"),
            "reference_source": (ticket.reference or {}).get("source")})
        return ticket

    # ------------------------------------------------------------------ reference (keep watching)
    def _verifier(self) -> VerificationService | None:
        v = self._verification
        if v is None or hasattr(v, "observe_recheck"):
            return v
        return v()

    def capture_reference(self, diagnosis: Any, *, session_id: str | None) -> TicketReference | None:
        """What the ticket is about, captured when the interview opens. None only when the category has no
        focus (no issue detected / not enough measurements): such tickets are never watched."""
        category = getattr(diagnosis.issue_category, "value", diagnosis.issue_category)
        focus = watch.focus_for_category(category)
        if focus is None:
            return None
        mount = _evidence_mount([e.model_dump(mode="json") for e in diagnosis.evidence]) \
            if focus is Focus.DISK else None
        return self._reference(focus, session_id=session_id, measured_at=diagnosis.evidence_taken_at,
                               sampling_s=diagnosis.sampling_duration_s, mount=mount,
                               simulated=bool(diagnosis.is_simulated))

    def _session_reference(self, facts: TicketFacts) -> TicketReference | None:
        """A reference for a ticket written without one, from the saved session."""
        focus = watch.focus_for_category(facts.category)
        if focus is None:
            return None
        mount = None
        if focus is Focus.DISK and facts.session_id:
            with self._db.connect() as conn:
                row = conn.execute("SELECT evidence_json FROM diagnostic_sessions WHERE id = ?",
                                   (facts.session_id,)).fetchone()
            mount = _evidence_mount(json.loads(row["evidence_json"] or "[]")) if row else None
        return self._reference(focus, session_id=facts.session_id, measured_at=facts.measured_at,
                               sampling_s=facts.sampling_duration_s, mount=mount, simulated=facts.simulated)

    def _reference(self, focus: Focus, *, session_id: str | None, measured_at: datetime | None,
                   sampling_s: float | None, mount: str | None, simulated: bool) -> TicketReference:
        window: MetricWindow | None = None
        source = "none"
        if session_id:
            window = self._fix_after_window(session_id, focus)
            if window is not None and compare.shows_problem(window, focus):
                source = "fix_after"
            else:
                window = None  # missing or quiet (e.g. the fix helped for a while): use the diagnosis time
        if window is None and measured_at is not None:
            verifier = self._verifier()
            if verifier is not None:
                if focus is Focus.DISK and mount is None:
                    mount = _fullest_drive(verifier)
                try:
                    window = verifier.capture_window(focus, measured_at - timedelta(seconds=sampling_s or 0.0),
                                                     measured_at, disk_mount=mount, simulated=simulated)
                except Exception:  # a reading failure must not stop the ticket
                    logger.warning("Could not read the reference window", exc_info=True)
                    window = None
                source = "diagnosis"
        if focus is Focus.DISK and window is not None and window.disk_mount:
            mount = window.disk_mount
        if window is None or not compare.shows_problem(window, focus):
            return TicketReference(focus=focus, disk_mount=mount, window=None, source="none")
        return TicketReference(focus=focus, disk_mount=mount, window=window, source=source)

    def _fix_after_window(self, session_id: str, focus: Focus) -> MetricWindow | None:
        """The after window of this session's latest verified fix that was judged on the same focus."""
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT after_metrics_json, verification_json FROM fix_history WHERE session_id = ? "
                "AND after_metrics_json IS NOT NULL AND verification_json IS NOT NULL ORDER BY id DESC",
                (session_id,)).fetchall()
        for row in rows:
            try:
                if json.loads(row["verification_json"]).get("focus") != focus.value:
                    continue
                return MetricWindow.model_validate_json(row["after_metrics_json"])
            except ValueError:
                logger.warning("Unreadable stored verification window", exc_info=True)
        return None

    # ------------------------------------------------------------------ recurrences
    def note_recurrence(self, problem: RedProblem, mount: str | None = None) -> list[str]:
        """A red episode was seen: log it against every watched ticket about the same problem (disk: same
        drive). At most ``MAX_RECURRENCES`` per ticket. Returns the ticket ids that got an event."""
        now = self._now()
        hit: list[str] = []
        for ticket in self.list_tickets():
            if not (watch.is_watched(ticket, now) and watch.recurrence_matches(ticket, problem.kind, mount)):
                continue
            try:
                with self._lock:
                    current = self._fresh(ticket)  # the listed copy may be stale (closed or re-checked since)
                    if not (watch.is_watched(current, now)
                            and watch.recurrence_matches(current, problem.kind, mount)):
                        continue
                    count = (sum(e["kind"] == "recurrence" for e in current.events) if ticket.is_demo
                             else self._repos.tickets.count_events(ticket.id, "recurrence"))
                    if count >= watch.MAX_RECURRENCES:
                        continue
                    self._add_event(current, "recurrence", {"message": problem.message, "kind": problem.kind.value},
                                    now)
            except Exception:  # one ticket's storage problem must not stop the others
                logger.exception("Could not log a recurrence on %s", ticket.id)
                continue
            self._audit("ticket.recurrence", f"Problem came back for ticket {ticket.id}", ticket,
                        {"kind": problem.kind.value, "count": count + 1})
            hit.append(ticket.id)
        return hit

    # ------------------------------------------------------------------ re-check
    def recheck(self, ticket: Ticket, *,
                on_event: Callable[[TimelineEvent], None] = lambda event: None) -> Ticket:
        """Blocking (worker thread): "IT says it's fixed". Measures a fresh window against the ticket's
        reference, records a re-check event and closes the ticket as verified only when the problem is
        measurably gone and did not come back while measuring. Raises ValueError when the ticket can't be
        re-checked; VerificationCancelled (app closing) leaves the ticket unchanged."""
        ticket = self._fresh(ticket)  # the caller's copy may be stale (status changed, events added)
        started_status = ticket.status
        if not watch.can_recheck(ticket, self._now()):
            raise ValueError(f"ticket {ticket.id} can't be re-checked")
        verifier = self._verifier()
        if verifier is None:
            raise ValueError("no verification service")
        reference = TicketReference.model_validate(ticket.reference)
        result = verifier.observe_recheck(reference.window, reference.focus, lang="en", on_event=on_event)
        with self._lock:
            current = self._fresh(ticket)
            recurrences = [at for e in current.events if e["kind"] == "recurrence" and (at := _event_at(e))]
            recurred_during = any(result.started_at <= at <= result.finished_at for at in recurrences)
            outcome, status = watch.recheck_outcome(result, recurred_during)
            now = self._now()
            if current.status != started_status or not watch.is_watched(current, now):
                status = None  # the user changed the status while measuring: their choice wins; still record it
            recent = sum(at >= now - timedelta(hours=watch.RECENT_RECURRENCE_H) for at in recurrences)
            details = {"outcome": outcome, "verdict": result.verdict.value, "explanation": result.explanation,
                       "comparisons": [c.model_dump(mode="json") for c in result.comparisons],
                       "recent_recurrences": recent, "reasons": list(result.reasons)}
            updated = self._add_event(current, "recheck", details, now, status=status)
        self._audit("ticket.recheck", f"Re-check of ticket {ticket.id}: {outcome}", ticket, {
            "outcome": outcome, "verdict": result.verdict.value, "from": current.status, "to": updated.status,
            "recurred_during": recurred_during, "recent_recurrences": recent})
        return updated

    def _fresh(self, ticket: Ticket) -> Ticket:
        """The ticket as stored now (events may have been added since the caller read it)."""
        if ticket.is_demo:
            return next((t for t in self.demo_tickets if t.id == ticket.id), ticket)
        return self._repos.tickets.get(ticket.id) or ticket

    def _add_event(self, ticket: Ticket, kind: str, details: dict, at: datetime, *,
                   status: str | None = None) -> Ticket:
        event = {"occurred_at": at.isoformat(), "kind": kind, "details": details}
        if ticket.is_demo:
            current = self._fresh(ticket)
            current = current.model_copy(update={"events": [*current.events, event]})
        else:
            self._repos.tickets.add_event(ticket.id, kind, at, details)
            current = self._fresh(ticket)
        updated = self._rebuilt(current, status=status)
        self._store(updated)
        return updated

    # ------------------------------------------------------------------ AI summary (optional)
    @property
    def ai_available(self) -> bool:
        return ai_writer_available(self._settings())

    def improve_with_ai(self, ticket: Ticket) -> Ticket:
        """Blocking (worker thread). Adds a validated Gemini summary; facts are unchanged.
        Raises AIProviderError / AIValidationError: the template ticket stays as it is."""
        facts = TicketFacts.model_validate(ticket.facts)
        try:
            summary, writer = write_summary(facts, self._settings(), self._provider_factory)
        except (AIProviderError, AIValidationError) as exc:
            self._audit("ticket.ai_summary_rejected", f"AI summary not used for {ticket.id}", ticket,
                        {"reason": str(exc)[:300]})
            raise
        with self._lock:
            updated = self._rebuilt(self._fresh(ticket), ai_summary=summary, writer=writer)
            self._store(updated)
        self._audit("ticket.ai_summary", f"AI summary added to {ticket.id}", ticket, {"writer": writer})
        return updated

    # ------------------------------------------------------------------ status / export
    def set_status(self, ticket: Ticket, status: TicketStatus) -> Ticket:
        with self._lock:
            updated = self._rebuilt(self._fresh(ticket), status=status.value)
            self._store(updated)
        self._audit("ticket.status_changed", f"Ticket {ticket.id}: {ticket.status} → {status.value}", ticket,
                    {"from": ticket.status, "to": status.value}, actor=AuditActor.USER)
        return updated

    def export_markdown(self, ticket: Ticket) -> str:
        return ticket.body_markdown

    def export_json(self, ticket: Ticket) -> str:
        facts = TicketFacts.model_validate(ticket.facts)
        return render.export_json(facts, title_text=ticket.title, status=ticket.status,
                                   severity=ticket.severity.value, summary_text=ticket.summary,
                                   ai_summary=ticket.ai_summary, writer=ticket.writer, events=ticket.events,
                                   reference_focus=(ticket.reference or {}).get("focus"))

    def record_export(self, ticket: Ticket, kind: str) -> None:
        """kind: clipboard | markdown_file | json_file. The file path is not logged (it may contain a name)."""
        self._audit("ticket.exported", f"Ticket {ticket.id} exported ({kind})", ticket, {"kind": kind},
                    actor=AuditActor.USER)

    def list_tickets(self) -> list[Ticket]:
        return list(self.demo_tickets) if self._settings().demo_mode else self._repos.tickets.list_recent()

    def _store(self, ticket: Ticket) -> None:
        if ticket.is_demo:
            self.demo_tickets = [ticket if t.id == ticket.id else t for t in self.demo_tickets]
        else:
            self._repos.tickets.update(ticket)

    def _audit(self, event: str, message: str, ticket: Ticket, details: dict,
               actor: AuditActor = AuditActor.SYSTEM) -> None:
        try:
            self._repos.audit.append(event, message, actor=actor, session_id=ticket.session_id,
                                     details={"ticket_id": ticket.id, "simulated": ticket.is_demo, **details})
        except Exception:
            logger.warning("Could not audit ticket event", exc_info=True)


def _reference_dict(reference: dict | TicketReference | None) -> dict | None:
    """Validated, JSON-safe form of a reference (as stored in ``Ticket.reference``)."""
    if reference is None:
        return None
    model = reference if isinstance(reference, TicketReference) else TicketReference.model_validate(reference)
    return model.model_dump(mode="json")


def _evidence_mount(evidence: list[dict]) -> str | None:
    """The drive the diagnosis measured (the ``ev.disk_free`` evidence)."""
    for fact in evidence:
        if fact.get("key") == "ev.disk_free" and (fact.get("params") or {}).get("mount"):
            return str(fact["params"]["mount"])
    return None


def _fullest_drive(verifier: Any) -> str | None:
    """No drive in the diagnosis: the fullest drive in the monitor's current snapshot."""
    try:
        snapshot = verifier.current_snapshot() if hasattr(verifier, "current_snapshot") else None
    except Exception:
        logger.debug("No snapshot for the reference drive", exc_info=True)
        return None
    disks = snapshot.disks if snapshot is not None else []
    return max(disks, key=lambda d: d.percent).mount if disks else None
