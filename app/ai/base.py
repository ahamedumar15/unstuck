"""AI provider contract: request, structured response, and strict validation.

AI output is *never* trusted directly. ``validate_assessment`` rejects any answer that:
- picks a category the rules did not find (or "no issue" when they did),
- recommends an action outside the registry or not allowed for that category,
- cites evidence IDs that were not provided,
- claims certainty ("root cause", "definitely", "proven", ...),
- puts numbers in its explanation that do not appear in the evidence,
- answers in the wrong script for Sinhala/Tamil.
Confidence and severity always come from the rules, never from the model.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.diagnosis.schema import IssueCategory


class AIProviderError(Exception):
    """The provider could not produce an answer (network, quota, malformed JSON, ...)."""


class AIValidationError(Exception):
    """The provider answered, but the answer failed validation and was rejected."""


class AIFact(BaseModel):
    id: str
    kind: str  # observed | assumption
    fact: str  # English, anonymised as required


class AICandidate(BaseModel):
    category: IssueCategory
    severity: str
    factor: str
    evidence_ids: list[str]
    allowed_action_ids: list[str]


class AIRequest(BaseModel):
    """Everything an AI provider may see. Built by ``app.ai.context.build_request``."""

    language: str  # en | si | ta
    language_name: str
    problem: str  # redacted user description
    facts: list[AIFact]
    candidates: list[AICandidate]  # categories the rules found (empty → nothing found)
    ruled_out: list[str]
    limitations: list[str]
    aliases: dict[str, str] = {}  # alias → real process name; local only, never sent (see payload())

    @property
    def allowed_categories(self) -> set[IssueCategory]:
        return {c.category for c in self.candidates} or {IssueCategory.NO_ISSUE_DETECTED}

    def allowed_actions(self, category: IssueCategory) -> set[str]:
        for c in self.candidates:
            if c.category is category:
                return set(c.allowed_action_ids)
        return set()

    def payload(self) -> str:
        return self.model_dump_json(include={"language", "language_name", "problem", "facts", "candidates",
                                             "ruled_out", "limitations"}, indent=1)


class AIAssessment(BaseModel):
    """The JSON object every provider must return."""

    model_config = ConfigDict(extra="ignore")

    issue_category: IssueCategory
    supporting_evidence_ids: list[str] = Field(max_length=12)
    recommended_action_id: str = Field(default="", max_length=40)  # "" = none
    likely_contributing_factor_en: str = Field(min_length=3, max_length=300)
    explanation_en: str = Field(min_length=10, max_length=1200)
    likely_contributing_factor_localized: str = Field(min_length=3, max_length=400)
    explanation_localized: str = Field(min_length=10, max_length=1600)
    ruled_out_localized: list[str] = Field(default_factory=list, max_length=6)
    limitations_localized: list[str] = Field(default_factory=list, max_length=6)


def response_json_schema() -> dict:
    """JSON schema for providers' structured-output mode (no $refs, simple types)."""
    categories = [c.value for c in IssueCategory if c is not IssueCategory.INSUFFICIENT_DATA]
    string_list = {"type": "array", "items": {"type": "string"}}
    return {
        "type": "object",
        "properties": {
            "issue_category": {"type": "string", "enum": categories},
            "supporting_evidence_ids": string_list,
            "recommended_action_id": {"type": "string"},
            "likely_contributing_factor_en": {"type": "string"},
            "explanation_en": {"type": "string"},
            "likely_contributing_factor_localized": {"type": "string"},
            "explanation_localized": {"type": "string"},
            "ruled_out_localized": string_list,
            "limitations_localized": string_list,
        },
        "required": ["issue_category", "supporting_evidence_ids", "recommended_action_id",
                     "likely_contributing_factor_en", "explanation_en",
                     "likely_contributing_factor_localized", "explanation_localized",
                     "ruled_out_localized", "limitations_localized"],
    }


class AIProvider(Protocol):
    name: str  # "gemini" | "ollama"
    is_cloud: bool

    def assess(self, request: AIRequest) -> AIAssessment: ...


# ---- validation --------------------------------------------------------------------------------

OVERCLAIM = re.compile(
    r"\broot[- ]cause\b|\bdefinitely\b|\bcertainly\b|\bundoubtedly\b|\bwithout (?:a |any )?doubt\b|"
    r"\bproven\b|(?<!not a )\bconfirmed cause\b|\bguarantee[sd]?\b|\b100\s?%\s*(?:sure|certain)\b|"
    r"\bthe cause is\b|\bis caused by\b|\bis the reason\b",
    re.IGNORECASE,
)
# "1,800" (thousands separators) is 1800; any other comma form ("1,5") is a decimal comma.
_NUMBER = re.compile(r"\d{1,3}(?:,\d{3})+(?!\d)(?:\.\d+)?|\d+(?:[.,]\d+)?")
_THOUSANDS = re.compile(r"^\d{1,3}(?:,\d{3})+(?:\.\d+)?$")
_SCRIPT = {"si": re.compile(r"[඀-෿]"), "ta": re.compile(r"[஀-௿]")}


MIN_SCRIPT_RATIO = 0.7
# Words that legitimately stay in Latin script inside Sinhala/Tamil text.
_LATIN_OK = {"cpu", "ram", "gb", "mb", "ms", "s", "kb", "dns", "wi", "fi", "wifi", "windows", "it", "unstuck",
             "teams", "ssd", "pid"}
_WORD = re.compile(r"[^\W\d_][\w'\-.]*", re.UNICODE)


def script_ratio(text: str, script: re.Pattern[str], aliases: Iterable[str] = ()) -> float:
    """Share of words written in ``script``, ignoring the given app names/aliases and Latin units."""
    for name in sorted({a for a in aliases if a}, key=len, reverse=True):  # longest first: "chrome.exe" before "chrome"
        text = re.sub(re.escape(name), " ", text, flags=re.IGNORECASE)
    words = [w for w in _WORD.findall(text) if w.lower().strip(".-'") not in _LATIN_OK]
    words = [w for w in words if not re.search(r"\.(exe|com)$", w, re.IGNORECASE)]
    if not words:
        return 0.0
    return sum(1 for w in words if script.search(w)) / len(words)


def script_ratio_ok(text: str, lang: str, aliases: Iterable[str] = ()) -> bool:
    """Is ``text`` mostly (≥ ``MIN_SCRIPT_RATIO`` of words) in the script of ``lang``? Always True for a
    language without a script check (English)."""
    script = _SCRIPT.get(lang)
    return script is None or script_ratio(text, script, aliases) >= MIN_SCRIPT_RATIO


def _script_ratio(text: str, script: re.Pattern[str], request: AIRequest) -> float:
    """``script_ratio`` with the request's aliases (alias and real name both ignored)."""
    return script_ratio(text, script, [*request.aliases, *request.aliases.values()])


def numbers_in(text: str) -> set[float]:
    """Every number written in ``text`` ("1,800" reads as 1800, "1,5" as 1.5)."""
    return {float(n.replace(",", "") if _THOUSANDS.match(n) else n.replace(",", "."))
            for n in _NUMBER.findall(text)}


def unsupported_numbers(text: str, known: set[float]) -> set[float]:
    """Numbers in ``text`` that are not within 0.5 of any ``known`` number."""
    return {n for n in numbers_in(text) if not any(abs(n - k) <= 0.5 for k in known)}


# Old private names, still imported elsewhere.
_numbers = numbers_in
_unsupported_numbers = unsupported_numbers


def validate_assessment(assessment: AIAssessment, request: AIRequest) -> AIAssessment:
    """Return the assessment if every check passes; otherwise raise AIValidationError."""
    problems: list[str] = []
    category = assessment.issue_category
    if category not in request.allowed_categories:
        problems.append(f"category {category.value!r} is not supported by the measured evidence")

    action = assessment.recommended_action_id.strip()
    if action and action not in request.allowed_actions(category):
        problems.append(f"action {action!r} is not allowed for {category.value!r}")

    known_ids = {f.id for f in request.facts}
    unknown = set(assessment.supporting_evidence_ids) - known_ids
    if unknown:
        problems.append(f"unknown evidence ids {sorted(unknown)}")
    if category is not IssueCategory.NO_ISSUE_DETECTED and not assessment.supporting_evidence_ids:
        problems.append("no supporting evidence cited")

    # Every field the user can see, not only the English ones: the diagnosis card shows the *_localized fields
    # (English text for an English user), and the ruled-out and limitation lines. The terms are English, so
    # Sinhala and Tamil wording is only caught where it uses them.
    shown = {"likely_contributing_factor_en": assessment.likely_contributing_factor_en,
             "explanation_en": assessment.explanation_en,
             "likely_contributing_factor_localized": assessment.likely_contributing_factor_localized,
             "explanation_localized": assessment.explanation_localized,
             "ruled_out_localized": " ".join(assessment.ruled_out_localized),
             "limitations_localized": " ".join(assessment.limitations_localized)}
    for field_name, text in shown.items():
        if match := OVERCLAIM.search(text):
            problems.append(f"overclaims certainty in {field_name}: {match.group(0)!r}")

    known_numbers = _numbers(request.payload())
    localized = " ".join([assessment.explanation_localized, assessment.likely_contributing_factor_localized,
                          *assessment.ruled_out_localized, *assessment.limitations_localized])
    english = assessment.explanation_en + " " + assessment.likely_contributing_factor_en
    for label, text in (("localized text", localized), ("English text", english)):
        if bad := _unsupported_numbers(text, known_numbers):
            problems.append(f"{label} contains numbers not in the evidence: {sorted(bad)}")

    script = _SCRIPT.get(request.language)
    if script:
        for field_name in ("explanation_localized", "likely_contributing_factor_localized"):
            ratio = _script_ratio(getattr(assessment, field_name), script, request)
            if ratio < MIN_SCRIPT_RATIO:
                problems.append(f"{field_name} is not mostly written in {request.language_name} "
                                f"({ratio:.0%} of words)")

    if problems:
        raise AIValidationError("; ".join(problems))
    return assessment


def parse_assessment(raw: str) -> AIAssessment:
    """Parse provider text into an AIAssessment (tolerates a ```json fence)."""
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        return AIAssessment.model_validate(json.loads(text))
    except (json.JSONDecodeError, ValueError) as exc:
        raise AIProviderError(f"malformed response: {str(exc)[:200]}") from exc
