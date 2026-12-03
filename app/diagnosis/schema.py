"""Typed diagnosis schema.

Identifiers (categories, severities, rule and action IDs, message keys) are language-
independent. Only the rendered ``text`` fields are localized.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.core.models import EvidenceKind


class IssueCategory(StrEnum):
    HIGH_MEMORY = "high_memory"
    HIGH_CPU = "high_cpu"
    LOW_DISK = "low_disk"
    NETWORK = "network"
    NO_ISSUE_DETECTED = "no_issue_detected"
    INSUFFICIENT_DATA = "insufficient_data"


PROBLEM_CATEGORIES = (IssueCategory.HIGH_MEMORY, IssueCategory.HIGH_CPU, IssueCategory.LOW_DISK,
                      IssueCategory.NETWORK)


class Severity(StrEnum):
    NONE = "none"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


SEVERITY_RANK = {Severity.NONE: 0, Severity.LOW: 1, Severity.MEDIUM: 2, Severity.HIGH: 3}


class DiagnosisSource(StrEnum):
    RULES = "rules"
    GEMINI = "gemini"
    OLLAMA = "ollama"
    GEMINI_AGENT = "gemini_agent"


ParamValue = str | int | float


class EvidenceFact(BaseModel):
    """One piece of evidence. ``key``/``params`` are the language-independent facts; ``text``
    is their rendering in the user's language. ``subject`` is a process name, if any."""

    model_config = ConfigDict(frozen=True)

    id: str
    kind: EvidenceKind
    key: str
    params: dict[str, ParamValue] = Field(default_factory=dict)
    subject: str | None = None
    text: str


class RuleFinding(BaseModel):
    """Output of one deterministic rule."""

    model_config = ConfigDict(frozen=True)

    rule_id: str
    category: IssueCategory
    triggered: bool
    severity: Severity
    confidence: float = Field(ge=0.0, le=1.0)
    confidence_basis: list[str] = Field(default_factory=list)
    evidence: list[EvidenceFact] = Field(default_factory=list)
    contributing_factor: str | None = None
    contributing_factor_key: str | None = None
    factor_params: dict[str, ParamValue] = Field(default_factory=dict)
    ruled_out: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    recommended_action_id: str | None = None
    action_params: dict[str, ParamValue] = Field(default_factory=dict)


class Diagnosis(BaseModel):
    """The structured diagnosis shown to the user and stored with the session."""

    model_config = ConfigDict(frozen=True)

    issue_category: IssueCategory
    severity: Severity
    likely_contributing_factor: str
    confidence: float = Field(ge=0.0, le=1.0)
    confidence_basis: list[str] = Field(default_factory=list)
    evidence: list[EvidenceFact] = Field(default_factory=list)
    ruled_out: list[str] = Field(default_factory=list)
    recommended_action_id: str | None = None
    action_params: dict[str, ParamValue] = Field(default_factory=dict)
    explanation: str
    limitations: list[str] = Field(default_factory=list)
    english_caption: str | None = None  # same diagnosis rendered in English (for si/ta conversations)
    # The same diagnosis rendered in English (factor, explanation, ruled_out, limitations), kept for
    # IT tickets. None for English diagnoses (the fields above already are English).
    english_text: dict[str, Any] | None = None

    language: str
    source: DiagnosisSource = DiagnosisSource.RULES
    intents: list[IssueCategory] = Field(default_factory=list)
    findings: list[RuleFinding] = Field(default_factory=list)
    ai_notes: list[str] = Field(default_factory=list)
    evidence_taken_at: datetime | None = None
    sampling_duration_s: float = 0.0
    is_simulated: bool = False
    # Gemini investigation agent: the tools it ran (names) and its one-paragraph summary (user's language).
    agent_steps: list[str] = Field(default_factory=list)
    agent_summary: str | None = None
    # The real app names behind the agent's aliases (its text was de-aliased with them). Local only, never sent:
    # lets cloud speech (Voice mode) replace them while process-name sharing is off.
    agent_app_names: list[str] = Field(default_factory=list)
    # Every *.exe app monitoring measured when the rules diagnosed (busiest, largest, growing): local only, never
    # sent. Lets the problem text, the card's wording, the saved session's ticket and speech alias a measured app
    # the user names even if no evidence item names it.
    measured_app_names: list[str] = Field(default_factory=list)

    def summary_dict(self) -> dict[str, Any]:
        """Compact, language-independent record for storage."""
        return {
            "summary": self.likely_contributing_factor,
            "issue_category": self.issue_category.value,
            "severity": self.severity.value,
            "confidence": self.confidence,
            "recommended_action_id": self.recommended_action_id,
            "source": self.source.value,
            "language": self.language,
        }
