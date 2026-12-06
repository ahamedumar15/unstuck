"""Deterministic ticket rendering: title, summary, Markdown body and JSON export.

This template is always available (no AI needed). An optional AI summary is added on top,
clearly labelled; the fact sections below it are always these deterministic ones.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from app.agent.tools import step_key
from app.i18n import MESSAGES, t
from app.tickets import interview
from app.tickets.content import CATEGORY_LABEL, triage_answers
from app.tickets.models import TICKET_FIELDS, TicketFacts
from app.tickets.watch import MAX_RECURRENCES, OUTCOME_LABEL, SHOWN_RECURRENCES

LANGUAGE_NAME = {"en": "English", "si": "Sinhala", "ta": "Tamil"}
VERDICT_LABEL = {"improved": "Improved", "unresolved": "Unresolved", "inconclusive": "Inconclusive",
                 "not_run": "Not verified"}
NOT_SUBMITTED = "Draft prepared by Unstuck on this laptop. It has not been sent to any helpdesk."
FIELD_LABEL = {
    "ticket_id": "Ticket ID", "created_at": "Date and time", "problem": "User's description",
    "category": "Issue category", "factor": "Likely contributing factor", "evidence": "Measured evidence",
    "actions_attempted": "Actions attempted", "approval_history": "Approval history",
    "execution_result": "Execution result", "verification_result": "Verification result",
    "limitations": "Limitations", "next_steps": "Suggested next investigation",
}


def agent_step_labels(steps: Sequence[str]) -> list[str]:
    """English labels of the tools the Gemini agent ran, each once, in order (unknown names are skipped)."""
    labels = (t(step_key(name), "en") for name in dict.fromkeys(steps) if step_key(name) in MESSAGES)
    return list(dict.fromkeys(labels))


def _when(value: datetime | None) -> str:
    return value.astimezone().strftime("%Y-%m-%d %H:%M:%S %Z").strip() if value else "—"


def _escape(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _one_line(text: str) -> str:
    """The user's words on one line (they may type several with Shift+Enter): for a heading or a sentence."""
    return " ".join(text.split())


def _quoted(text: str) -> list[str]:
    """Every line of the user's words inside the quote, so a line like "# ..." or "- ..." can't become a heading
    or a list item of the ticket itself. Blank lines stay inside the quote as ">"."""
    return [f"> {line}" if line.strip() else ">" for line in text.strip().splitlines()] or [">"]


def title(facts: TicketFacts) -> str:
    label = CATEGORY_LABEL.get(facts.category, facts.category)
    detail = facts.factor.strip().rstrip(".") if facts.category not in ("no_issue_detected", "insufficient_data") \
        else _one_line(facts.problem)
    text = f"{label}: {detail}" if detail else label
    return text if len(text) <= 90 else text[:87].rstrip() + "…"


def summary(facts: TicketFacts) -> str:
    """One-paragraph deterministic summary built only from the facts."""
    label = CATEGORY_LABEL.get(facts.category, facts.category).lower()
    parts = [f'The user reported: "{_one_line(facts.problem)}".']
    if facts.category in ("no_issue_detected", "insufficient_data"):
        parts.append(f"Unstuck's measurements found {label}." if facts.category == "no_issue_detected"
                     else "Unstuck did not have enough measurements to diagnose it.")
    else:
        parts.append(f"Unstuck measured {label}; likely contributing factor (not a confirmed cause): "
                     f"{facts.factor.rstrip('.')}.")
    approved = [a for a in facts.attempts if a.decision == "approved"]
    if approved:
        last = approved[-1]
        outcome = f"; verification: {VERDICT_LABEL.get(last.verdict or '', 'not verified').lower()}" \
            if last.verdict and last.verdict != "not_run" else ""
        parts.append(f"Approved fix: {last.title} ({last.result_status or 'not run'}{outcome}).")
    elif facts.attempts:
        parts.append("The suggested fix was declined by the user.")
    else:
        parts.append("No fix was attempted.")
    return " ".join(parts)


def completeness(facts: TicketFacts) -> dict[str, Any]:
    populated = facts.populated()
    triage = triage_answers(facts)
    return {
        "fields_populated": sum(populated.values()), "fields_total": len(TICKET_FIELDS),
        "fields": populated,
        "triage_answered": sum(ok for _, ok in triage), "triage_total": len(triage),
        "triage": [{"question": q, "answered": ok} for q, ok in triage],
    }


def _times(n: int) -> str:
    return "1 time" if n == 1 else f"{n} times"


def _at(event: dict[str, Any]) -> datetime | None:
    try:
        return datetime.fromisoformat(event["occurred_at"])
    except (KeyError, TypeError, ValueError):
        return None


def since_prepared(events: Sequence[dict[str, Any]]) -> list[str]:
    """The section "Since this ticket was prepared": the problem coming back, and each re-check after IT's fix."""
    if not events:
        return []
    lines = ["## Since this ticket was prepared", ""]
    recurrences = [e for e in events if e.get("kind") == "recurrence"]
    if recurrences:
        # at the cap no more are logged, so the count is a floor
        count = _times(len(recurrences)) if len(recurrences) < MAX_RECURRENCES else f"{MAX_RECURRENCES} or more times"
        lines += [f"Came back {count} (first {_when(_at(recurrences[0]))}, "
                  f"last {_when(_at(recurrences[-1]))}). Unstuck's live monitor saw it cross its red limit again:", ""]
        lines += [f"- {_when(_at(e))}: {(e.get('details') or {}).get('message', '')}"
                  for e in recurrences[-SHOWN_RECURRENCES:][::-1]]
        if len(recurrences) > SHOWN_RECURRENCES:
            lines.append(f"- … {len(recurrences) - SHOWN_RECURRENCES} earlier (latest {SHOWN_RECURRENCES} shown)")
        lines.append("")
    for e in (e for e in events if e.get("kind") == "recheck"):
        d = e.get("details") or {}
        outcome = d.get("outcome", "")
        lines += [f"### Re-check {_when(_at(e))}: {OUTCOME_LABEL.get(outcome, outcome)}", "",
                  "_Measured after IT's fix, compared with the measurements of the problem taken when this ticket "
                  "was prepared._", ""]
        if d.get("explanation"):
            lines += [d["explanation"], ""]
        recent = int(d.get("recent_recurrences") or 0)
        if outcome == "verified_fixed" and recent > 0:
            lines += [f"It came back {_times(recent)} in the last 24 h; one quiet window may not catch an "
                      "intermittent problem.", ""]
        if outcome == "couldnt_tell" and d.get("reasons"):
            lines += [f"- {r}" for r in d["reasons"]] + [""]
        if d.get("comparisons"):
            lines += ["| Measurement | Before | Now | Difference |", "| --- | --- | --- | --- |"]
            lines += [f"| {'**' + _escape(c.get('label', '')) + '**' if c.get('primary') else _escape(c.get('label', ''))}"
                      f" | {_escape(c.get('before_text', ''))} | {_escape(c.get('after_text', ''))} | "
                      f"{_escape(c.get('delta_text', ''))} |" for c in d["comparisons"]]
            lines.append("")
    return lines


def markdown(facts: TicketFacts, *, ai_summary: str | None = None, writer: str = "template",
             status: str = "draft", events: Sequence[dict[str, Any]] = ()) -> str:
    lines: list[str] = [f"# {title(facts)}", "", f"> {NOT_SUBMITTED}"]
    if facts.simulated:
        lines += [">", "> DEMO: simulated data, not measurements of a real laptop."]
    lines += ["", "| Field | Value |", "| --- | --- |",
              f"| Ticket ID | {facts.ticket_id} |",
              f"| Created | {_when(facts.created_at)} |",
              f"| Status | {status.replace('_', ' ')} |",
              f"| Severity | {facts.severity.title()} |",
              f"| Category | {CATEGORY_LABEL.get(facts.category, facts.category)} |",
              f"| Verification | {VERDICT_LABEL.get(facts.verdict or '', 'Not verified')} |",
              f"| User's language | {LANGUAGE_NAME.get(facts.language, facts.language)} |", ""]

    lines += ["## Summary", "", ai_summary or summary(facts), ""]
    if ai_summary:
        lines += [f"_Summary written by {writer} from the facts below. The facts themselves were not changed._", ""]

    lines += ["## User's description", "", *_quoted(facts.problem), ""]
    if facts.language != "en":
        lines += [f"_Original words in {LANGUAGE_NAME.get(facts.language, facts.language)}, unchanged. "
                  "Everything else in this ticket is rendered in English from the same measurements._", ""]

    if facts.user_report:
        lines += ["## Reported by the user", ""]
        for q in interview.QUESTIONS:
            answer = facts.user_report.get(q.key)
            if answer is None:
                continue
            label = "User-reported impact" if q.key == "impact" else interview.question_text(q.key, "en").rstrip("?")
            lines.append(f"- **{label}:** {interview.answer_text(q.key, answer, 'en')}")
        lines += ["", "_Reported by the user in the interview; not measured._", ""]

    lines += ["## Likely contributing factor (not a confirmed cause)", "", facts.factor or "—", ""]
    if facts.explanation:
        lines += [facts.explanation, ""]
    if facts.confidence is not None:
        basis = f" ({'; '.join(facts.confidence_basis)})" if facts.confidence_basis else ""
        lines += [f"Confidence computed from the measurements: {facts.confidence:.0%}{basis}.", ""]
    investigated = agent_step_labels(facts.agent_steps)
    if investigated:
        lines += [f"Investigated by the Gemini agent: {', '.join(investigated)}", ""]

    lines += ["## Measured evidence", ""]
    if facts.evidence:
        lines += [f"- **{'Observed' if e.kind == 'observed' else 'Assumption'}:** {e.text}" for e in facts.evidence]
    else:
        lines.append("- No measurements were available.")
    sampling = f", sampled over {facts.sampling_duration_s:.0f} s" if facts.sampling_duration_s else ""
    lines += ["", f"Measured at {_when(facts.measured_at)}{sampling}. Diagnosis by {facts.diagnosis_source}.", ""]
    if facts.ruled_out:
        lines += ["### Ruled out", ""] + [f"- {r}" for r in facts.ruled_out] + [""]

    lines += ["## Actions attempted, approvals and results", ""]
    if not facts.attempts:
        lines += ["No fix was attempted in this session.", ""]
    for i, a in enumerate(facts.attempts, 1):
        lines += [f"### {i}. {a.title}", "",
                  f"- **Approval:** {a.decision} by the user at {_when(a.decided_at)} (APPROVE/REJECT button; "
                  "nothing runs without it)"]
        if a.decision == "approved":
            result = a.result_status or "not run"
            message = f": {a.result_message}" if a.result_message else ""
            lines.append(f"- **Execution:** {result} at {_when(a.executed_at)}{message}")
            for err in a.errors:
                lines.append(f"  - error: {err}")
            verdict = VERDICT_LABEL.get(a.verdict or "", "Not verified")
            lines.append(f"- **Verification:** {verdict}" + (f": {a.verification}" if a.verification else "")
                         + (f" (verified {_when(a.verified_at)})" if a.verified_at else ""))
            if a.comparisons:
                lines += ["", "| Measurement | Before | After | Difference |", "| --- | --- | --- | --- |"]
                lines += [f"| {'**' + _escape(c.label) + '**' if c.primary else _escape(c.label)} | "
                          f"{_escape(c.before)} | {_escape(c.after)} | {_escape(c.difference)} |" for c in a.comparisons]
        lines.append("")

    lines += since_prepared(events)
    lines += ["## Limitations", ""] + ([f"- {x}" for x in facts.limitations] or ["- None recorded."]) + [""]
    lines += ["## Suggested next investigation", ""] + [f"{i}. {s}" for i, s in enumerate(facts.next_steps, 1)] + [""]

    done = completeness(facts)
    lines += ["## Evidence completeness", "",
              f"- Ticket fields populated: {done['fields_populated']} of {done['fields_total']}"
              + (f" (missing: {', '.join(FIELD_LABEL[k].lower() for k, v in done['fields'].items() if not v)})"
                 if done["fields_populated"] < done["fields_total"] else ""),
              f"- Standard triage questions already answered by this ticket: {done['triage_answered']} of "
              f"{done['triage_total']}"]
    lines += [f"  - {'✓' if item['answered'] else '✗'} {item['question']}" for item in done["triage"]]
    return "\n".join(lines).rstrip() + "\n"


def export_json(facts: TicketFacts, *, title_text: str, status: str, severity: str, summary_text: str,
                ai_summary: str | None, writer: str, events: Sequence[dict[str, Any]] = (),
                reference_focus: str | None = None) -> str:
    payload = {
        "ticket": {"id": facts.ticket_id, "title": title_text, "status": status, "severity": severity,
                   "created_at": facts.created_at.isoformat(), "summary": summary_text, "ai_summary": ai_summary,
                   "written_by": writer, "submitted_to_helpdesk": False, "simulated": facts.simulated,
                   "notice": NOT_SUBMITTED},
        "facts": facts.model_dump(mode="json", exclude={"app_names"}),  # an internal list, not ticket content
        "completeness": completeness(facts),
        "events": list(events),
        "reference_focus": reference_focus,
    }
    return json.dumps(payload, indent=2, ensure_ascii=False)
