"""The structured facts an IT ticket is generated from.

Every field comes from a recorded diagnostic session (or, in demo mode, the labelled simulated
session on screen). Rendering (template or AI summary) never changes these facts.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

# The fields a support ticket must carry (Phase 7 spec). Used for the "evidence fields populated" metric.
TICKET_FIELDS = (
    "ticket_id", "created_at", "problem", "category", "factor", "evidence", "actions_attempted",
    "approval_history", "execution_result", "verification_result", "limitations", "next_steps",
)


class EvidenceItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: str  # observed | assumption
    text: str  # English
    key: str | None = None  # catalog key (language-independent), e.g. ev.cpu_usage
    subject: str | None = None  # process name, if any


class Comparison(BaseModel):
    model_config = ConfigDict(frozen=True)

    label: str
    before: str
    after: str
    difference: str
    primary: bool = False


class ActionAttempt(BaseModel):
    """One fix that was previewed for this session, and what happened to it."""

    model_config = ConfigDict(frozen=True)

    action_id: str
    title: str
    decision: str  # approved | rejected
    decided_at: datetime | None = None
    executed_at: datetime | None = None
    result_status: str | None = None  # succeeded | partial | failed | needs_user | blocked ...
    result_message: str | None = None
    errors: list[str] = Field(default_factory=list)
    verdict: str | None = None  # improved | unresolved | inconclusive | not_run
    verification: str | None = None  # the verification explanation (measured numbers)
    verified_at: datetime | None = None
    comparisons: list[Comparison] = Field(default_factory=list)


class TicketFacts(BaseModel):
    model_config = ConfigDict(frozen=True)

    ticket_id: str
    created_at: datetime
    session_id: str | None
    session_started_at: datetime | None = None
    problem: str  # the user's original words, unchanged
    language: str = "en"  # language the user wrote/spoke in
    simulated: bool = False
    category: str
    severity: str  # low | medium | high (ticket severity)
    diagnosis_severity: str | None = None
    factor: str = ""  # likely contributing factor (English), never a proven cause
    explanation: str = ""
    confidence: float | None = None
    confidence_basis: list[str] = Field(default_factory=list)
    diagnosis_source: str = "rules"
    measured_at: datetime | None = None
    sampling_duration_s: float | None = None
    checked: list[str] = Field(default_factory=list)  # areas the rules measured (cpu, memory, disk, network)
    evidence: list[EvidenceItem] = Field(default_factory=list)
    ruled_out: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    attempts: list[ActionAttempt] = Field(default_factory=list)
    verdict: str | None = None  # latest verification verdict, if any fix was verified
    next_steps: list[str] = Field(default_factory=list)
    user_report: dict[str, str] = Field(default_factory=dict)  # interview answers (keys), reported not measured
    agent_steps: list[str] = Field(default_factory=list)  # Gemini agent's tools run (names); empty = rules only
    # Every real app name the diagnosis knew (local only): aliased in the AI summary's payload, left out of exports.
    # None: not recorded (a session or ticket saved before Unstuck kept this list).
    app_names: list[str] | None = None

    @property
    def app_names_unknown(self) -> bool:
        """An AI agent's diagnosis saved without its app names: its factor, limitations and the user's
        description may name startup apps that nothing here can recognise, so they are never sent to a cloud AI."""
        return self.app_names is None and (self.diagnosis_source == "gemini_agent" or bool(self.agent_steps))
    triage_version: int = 1  # 1 = the nine measured questions; 2 adds the four the user answers

    # ------------------------------------------------------------------ completeness
    def populated(self) -> dict[str, bool]:
        executed = [a for a in self.attempts if a.executed_at is not None or a.result_status]
        return {
            "ticket_id": bool(self.ticket_id),
            "created_at": True,
            "problem": bool(self.problem.strip()),
            "category": self.category not in ("", "insufficient_data"),
            "factor": bool(self.factor.strip()),
            "evidence": any(e.kind == "observed" for e in self.evidence),
            "actions_attempted": bool(self.attempts),
            "approval_history": any(a.decided_at is not None for a in self.attempts),
            "execution_result": bool(executed),
            "verification_result": any(a.verdict and a.verdict != "not_run" for a in self.attempts),
            "limitations": bool(self.limitations),
            "next_steps": bool(self.next_steps),
        }
