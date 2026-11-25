"""Build the sanitized AIRequest from a rule-based diagnosis.

What a provider sees: the redacted problem text; each evidence fact re-rendered in English
from its language-independent key/params (process names aliased for cloud providers unless
the user allowed sharing); the categories the rules found with their allowed actions; and
what was ruled out. Never PIDs, hostnames, usernames, file paths or raw process lists.
"""

from __future__ import annotations

from app.actions.registry import ActionId, is_eligible
from app.ai.base import AICandidate, AIFact, AIRequest
from app.ai.sanitize import SubjectAliaser, redact_text
from app.diagnosis.schema import Diagnosis, EvidenceFact, RuleFinding
from app.i18n import t

LANGUAGE_NAMES = {"en": "English", "si": "Sinhala", "ta": "Tamil"}
_PRIVATE_PARAMS = {"pid"}


def _english(fact: EvidenceFact, alias: SubjectAliaser) -> str:
    params = {k: v for k, v in fact.params.items() if k not in _PRIVATE_PARAMS}
    return t(fact.key, "en", **{**params, "name": alias(fact.subject) if fact.subject else params.get("name", "")})


def _factor_english(finding: RuleFinding, alias: SubjectAliaser) -> str:
    if not finding.contributing_factor_key:
        return ""
    params = dict(finding.factor_params)
    if "name" in params:
        params["name"] = alias(str(params["name"]))
    return t(finding.contributing_factor_key, "en", **params)


def build_request(diagnosis: Diagnosis, problem: str, *, anonymize_processes: bool) -> AIRequest:
    alias = SubjectAliaser(enabled=anonymize_processes)
    facts: list[AIFact] = []
    seen: set[str] = set()
    for finding in diagnosis.findings:
        for fact in finding.evidence:
            if fact.id not in seen:
                seen.add(fact.id)
                facts.append(AIFact(id=fact.id, kind=fact.kind.value, fact=_english(fact, alias)))

    candidates = []
    for finding in diagnosis.findings:
        if not finding.triggered:
            continue
        # Each candidate action is checked with its own parameters (the ticket takes none).
        allowed = [ActionId.CREATE_IT_TICKET.value]
        if finding.recommended_action_id and is_eligible(finding.recommended_action_id, finding.category,
                                                         finding.action_params):
            allowed.append(finding.recommended_action_id)
        candidates.append(AICandidate(
            category=finding.category, severity=finding.severity.value, factor=_factor_english(finding, alias),
            evidence_ids=[f.id for f in finding.evidence], allowed_action_ids=sorted(set(allowed)),
        ))

    # Ruled-out / limitation notes are re-rendered in English for the model.
    ruled_out_en = [r for f in diagnosis.findings if not f.triggered for r in _ruled_out_english(f, diagnosis)]
    return AIRequest(
        language=diagnosis.language,
        language_name=LANGUAGE_NAMES.get(diagnosis.language, "English"),
        problem=redact_text(problem),
        facts=facts,
        candidates=candidates,
        ruled_out=ruled_out_en,
        limitations=[],
        aliases=alias.reverse,
    )


def _ruled_out_english(finding: RuleFinding, diagnosis: Diagnosis) -> list[str]:
    # Ruled-out texts are already rendered in the user's language; for the model we only
    # need the category that was ruled out plus its measured facts (already in ``facts``).
    return [f"{finding.category.value}: not detected (see facts {', '.join(f.id for f in finding.evidence)})"]
