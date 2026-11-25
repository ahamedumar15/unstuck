"""Ticket service: generate, improve (optional AI summary), change status, export.

Tickets are local drafts. Unstuck never submits them to a helpdesk; "sent by user" only records
that the user said they copied or exported it into their own system.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime
from typing import Any

from app.ai.base import AIProviderError, AIValidationError
from app.config import Settings
from app.core.models import AuditActor, Ticket, TicketSeverity, TicketStatus, utc_now
from app.database.db import Database
from app.tickets import render
from app.tickets.ai_writer import ai_writer_available, write_summary
from app.tickets.facts import FlowRecord, facts_from_db, facts_from_memory
from app.tickets.models import TicketFacts

logger = logging.getLogger(__name__)

# A ticket is offered when the problem wasn't solved: unresolved/inconclusive verification, no safe
# automatic fix, or a diagnosis that couldn't find or measure the problem.
TICKET_VERDICTS = frozenset({"unresolved", "inconclusive"})
TICKET_CATEGORIES = frozenset({"no_issue_detected", "insufficient_data"})


class TicketService:
    def __init__(self, db: Database, repos, settings: Callable[[], Settings], *,  # noqa: ANN001
                 provider_factory: Callable[[Settings], Any] | None = None,
                 now: Callable[[], datetime] = utc_now) -> None:
        self._db = db
        self._repos = repos
        self._settings = settings
        self._provider_factory = provider_factory
        self._now = now
        self.demo_tickets: list[Ticket] = []  # demo mode: shown this session only, never saved

    # ------------------------------------------------------------------ create
    def create_for_session(self, session_id: str) -> Ticket:
        """A ticket from a saved diagnostic session (diagnosis, fixes, approvals, verification)."""
        now = self._now()
        facts = facts_from_db(self._db, session_id, self._repos.tickets.next_id(now), now)
        return self._save(self._from_facts(facts))

    def create_from_screen(self, problem: str, diagnosis: Any, flows: list[FlowRecord],
                           session_started_at: datetime | None = None) -> Ticket:
        """Demo mode: the simulated session on screen (demo sessions are never stored)."""
        now = self._now()
        ticket_id = f"DEMO-{101 + len(self.demo_tickets)}"  # distinct from the static DEMO-0001 samples
        facts = facts_from_memory(problem, diagnosis, flows, ticket_id, now, session_started_at)
        return self._save(self._from_facts(facts))

    def _from_facts(self, facts: TicketFacts, *, ai_summary: str | None = None, writer: str = "template",
                    status: str = TicketStatus.DRAFT.value) -> Ticket:
        done = render.completeness(facts)
        return Ticket(
            id=facts.ticket_id, session_id=facts.session_id, created_at=facts.created_at, title=render.title(facts),
            severity=TicketSeverity(facts.severity), status=status,
            summary=ai_summary or render.summary(facts),
            body_markdown=render.markdown(facts, ai_summary=ai_summary, writer=writer, status=status),
            is_demo=facts.simulated, facts=facts.model_dump(mode="json"), writer=writer, ai_summary=ai_summary,
            category=facts.category, verdict=facts.verdict, language=facts.language,
            fields_populated=done["fields_populated"], fields_total=done["fields_total"],
            triage_answered=done["triage_answered"], triage_total=done["triage_total"], updated_at=self._now(),
        )

    def _save(self, ticket: Ticket) -> Ticket:
        if ticket.is_demo:
            self.demo_tickets.insert(0, ticket)
        else:
            self._repos.tickets.add(ticket)
        self._audit("ticket.created", f"Ticket drafted: {ticket.id}", ticket, {
            "category": ticket.category, "verdict": ticket.verdict, "severity": ticket.severity.value,
            "fields": [ticket.fields_populated, ticket.fields_total],
            "triage": [ticket.triage_answered, ticket.triage_total], "writer": ticket.writer,
            "submitted": False})
        return ticket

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
        updated = self._from_facts(facts, ai_summary=summary, writer=writer, status=ticket.status)
        self._store(updated)
        self._audit("ticket.ai_summary", f"AI summary added to {ticket.id}", ticket, {"writer": writer})
        return updated

    # ------------------------------------------------------------------ status / export
    def set_status(self, ticket: Ticket, status: TicketStatus) -> Ticket:
        facts = TicketFacts.model_validate(ticket.facts)
        updated = self._from_facts(facts, ai_summary=ticket.ai_summary, writer=ticket.writer, status=status.value)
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
                                   ai_summary=ticket.ai_summary, writer=ticket.writer)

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
