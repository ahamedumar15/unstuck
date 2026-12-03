"""Build ``TicketFacts`` from a diagnostic session.

- ``facts_from_db``: a saved (real) session: diagnostic_sessions + fix_history (+ verification).
- ``facts_from_memory``: the session on screen, used in demo mode (demo sessions are never saved).

Tickets are written in English for IT. Sinhala/Tamil sessions are rendered in English from the
same language-independent data (evidence keys + parameters, the English rendering stored with
the diagnosis and the verification), never machine-translated. The user's own words are kept
unchanged.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from app.ai.context import app_names as diagnosis_app_names
from app.database.db import Database
from app.i18n import MESSAGES, t
from app.tickets.content import next_steps, ticket_severity
from app.tickets.models import ActionAttempt, Comparison, EvidenceItem, TicketFacts


class SessionNotFound(LookupError):
    pass


def _dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def _evidence_en(fact: dict[str, Any], lang: str) -> str:
    key, params = fact.get("key"), dict(fact.get("params") or {})
    if fact.get("subject") and "name" not in params:
        params["name"] = fact["subject"]  # process names are stored as the fact's subject
    if lang != "en" and key in MESSAGES:
        try:
            return t(key, "en", **params)
        except (KeyError, IndexError, ValueError):
            pass
    return fact.get("text", "")


def _title_en(action_id: str, params: dict[str, Any], stored: str, lang: str) -> str:
    if lang == "en":
        return stored
    try:
        return t(f"action.{action_id}.title", "en", **params)
    except (KeyError, IndexError, ValueError):
        return stored


def _comparisons(raw: list[dict[str, Any]]) -> list[Comparison]:
    return [Comparison(label=c["label"], before=c["before_text"], after=c["after_text"], difference=c["delta_text"],
                       primary=bool(c.get("primary"))) for c in raw]


def _finish(base: dict[str, Any], attempts: list[ActionAttempt], *, user_report: dict[str, str] | None = None,
            triage_version: int = 1) -> TicketFacts:
    verdicts = [a.verdict for a in attempts if a.verdict and a.verdict != "not_run"]
    verdict = verdicts[-1] if verdicts else None
    draft = TicketFacts(**base, attempts=attempts, verdict=verdict,
                        severity=ticket_severity(base.get("diagnosis_severity"), verdict),
                        user_report=dict(user_report or {}), triage_version=triage_version)
    return draft.model_copy(update={"next_steps": next_steps(draft)})


# ---- saved sessions ----------------------------------------------------------------------------------------
def _saved_app_names(diag: dict[str, Any], fixes: list[Any]) -> list[str] | None:
    """The real app names a saved diagnosis knew, plus the apps its fixes named. None for an AI agent's diagnosis
    saved before Unstuck recorded them (its texts may name startup apps that can't be recognised: fail closed)."""
    fix_names = [str(p["name"]) for f in fixes
                 if (p := json.loads(f["action_params_json"] or "{}")).get("name")]
    if "app_names" in diag:
        return [str(n) for n in diag.get("app_names") or []] + fix_names
    if diag.get("source") == "gemini_agent" or diag.get("agent_steps"):
        return None
    return fix_names  # a rules diagnosis: its texts name only the evidence's and the fixes' apps


def facts_from_db(db: Database, session_id: str, ticket_id: str, created_at: datetime, *,
                  user_report: dict[str, str] | None = None, triage_version: int = 1) -> TicketFacts:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM diagnostic_sessions WHERE id = ?", (session_id,)).fetchone()
        if row is None:
            raise SessionNotFound(session_id)
        fixes = conn.execute("SELECT * FROM fix_history WHERE session_id = ? ORDER BY id", (session_id,)).fetchall()
    lang = row["language"] or "en"
    diag = json.loads(row["diagnosis_json"]) if row["diagnosis_json"] else {}
    english = diag.get("english") or {}
    evidence = json.loads(row["evidence_json"] or "[]")
    attempts = []
    for f in fixes:
        detail = json.loads(f["result_detail"]) if f["result_detail"] else {}
        verification = json.loads(f["verification_json"]) if f["verification_json"] else {}
        verified_in_en = verification.get("language", lang) == "en"  # the verification records its own language
        params = json.loads(f["action_params_json"] or "{}")
        attempts.append(ActionAttempt(
            action_id=f["action_id"],
            title=_title_en(f["action_id"], params, f["action_title"] or f["action_id"], lang),
            decision="approved" if f["approved"] else "rejected",
            decided_at=_dt(f["decided_at"]), executed_at=_dt(f["executed_at"]),
            result_status=None if f["result_status"] == "rejected" else f["result_status"],
            result_message=detail.get("message") if lang == "en" else None,
            errors=list(detail.get("errors") or [])[:5],
            verdict=f["verdict"],
            verification=verification.get("explanation_en") or (verification.get("explanation") if verified_in_en
                                                                 else None),
            verified_at=_dt(f["verified_at"]),
            comparisons=_comparisons(verification.get("comparisons_en") or (verification.get("comparisons", [])
                                                                            if verified_in_en else [])),
        ))
    base = dict(
        ticket_id=ticket_id, created_at=created_at, session_id=session_id,
        session_started_at=_dt(row["started_at"]), problem=row["problem_text"], language=lang, simulated=False,
        category=diag.get("issue_category", "insufficient_data"), diagnosis_severity=diag.get("severity"),
        factor=english.get("factor") or (diag.get("summary") or ""),
        explanation=english.get("explanation") or (diag.get("explanation") or ""),
        confidence=diag.get("confidence"), confidence_basis=list(diag.get("confidence_basis") or []),
        diagnosis_source=diag.get("source") or "rules", measured_at=_dt(diag.get("evidence_taken_at")),
        sampling_duration_s=diag.get("sampling_duration_s"), checked=list(diag.get("checked") or []),
        evidence=[EvidenceItem(kind=e.get("kind", "observed"), text=_evidence_en(e, lang), key=e.get("key"),
                               subject=e.get("subject")) for e in evidence],
        ruled_out=list(english.get("ruled_out") or (diag.get("ruled_out") if lang == "en" else []) or []),
        limitations=list(english.get("limitations") or (diag.get("limitations") if lang == "en" else []) or []),
        agent_steps=list(diag.get("agent_steps") or []),
        app_names=_saved_app_names(diag, fixes),
    )
    if lang != "en" and not english:  # older session without an English rendering: keep the original text
        base.update(ruled_out=list(diag.get("ruled_out") or []), limitations=list(diag.get("limitations") or []))
    return _finish(base, attempts, user_report=user_report, triage_version=triage_version)


# ---- the session on screen (demo mode) -------------------------------------------------------------------
@dataclass(slots=True)
class FlowRecord:
    """One fix card's outcome, from the UI objects."""

    preview: Any  # ActionPreview
    decision: str  # approved | rejected
    decided_at: datetime | None
    result: Any = None  # ExecutionResult | None
    verification: Any = None  # VerificationResult | None


def facts_from_memory(problem: str, diagnosis: Any, flows: Iterable[FlowRecord], ticket_id: str,
                      created_at: datetime, session_started_at: datetime | None = None, *,
                      user_report: dict[str, str] | None = None, triage_version: int = 1) -> TicketFacts:
    lang = diagnosis.language
    english = diagnosis.english_text or {}
    attempts = []
    for flow in flows:
        p, r, v = flow.preview, flow.result, flow.verification
        attempts.append(ActionAttempt(
            action_id=p.action_id, title=_title_en(p.action_id, p.params, p.title, lang), decision=flow.decision,
            decided_at=flow.decided_at, executed_at=r.finished_at if r is not None else None,
            result_status=r.status.value if r is not None else None,
            result_message=r.message if r is not None and lang == "en" else None,
            errors=list(r.errors[:5]) if r is not None else [],
            verdict=v.verdict.value if v is not None else None,
            verification=(v.explanation_en or (v.explanation if v.language == "en" else None)) if v is not None
            else None,
            verified_at=v.verified_at if v is not None else None,
            comparisons=[Comparison(label=c.label, before=c.before_text, after=c.after_text, difference=c.delta_text,
                                    primary=c.primary)
                         for c in ((v.comparisons_en or (v.comparisons if v.language == "en" else [])) if v else [])],
        ))
    base = dict(
        ticket_id=ticket_id, created_at=created_at, session_id=None, session_started_at=session_started_at,
        problem=problem, language=lang, simulated=diagnosis.is_simulated, category=diagnosis.issue_category.value,
        diagnosis_severity=diagnosis.severity.value,
        factor=english.get("factor") or diagnosis.likely_contributing_factor,
        explanation=english.get("explanation") or diagnosis.explanation, confidence=diagnosis.confidence,
        confidence_basis=list(diagnosis.confidence_basis), diagnosis_source=diagnosis.source.value,
        measured_at=diagnosis.evidence_taken_at, sampling_duration_s=diagnosis.sampling_duration_s,
        checked=sorted({f.category.value for f in diagnosis.findings}),
        evidence=[EvidenceItem(kind=e.kind.value, text=_evidence_en(e.model_dump(mode="json"), lang), key=e.key,
                               subject=e.subject) for e in diagnosis.evidence],
        ruled_out=list(english.get("ruled_out") or diagnosis.ruled_out),
        limitations=list(english.get("limitations") or diagnosis.limitations),
        agent_steps=list(diagnosis.agent_steps),
        app_names=diagnosis_app_names(diagnosis),
    )
    return _finish(base, attempts, user_report=user_report, triage_version=triage_version)
