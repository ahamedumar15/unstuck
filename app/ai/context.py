"""Build the sanitized AIRequest from a rule-based diagnosis.

What a provider sees: the redacted problem text (app names in it aliased like the facts, see
``alias_names``); each evidence fact re-rendered in English
from its language-independent key/params (process names aliased for cloud providers unless
the user allowed sharing); the categories the rules found with their allowed actions; and
what was ruled out. Never PIDs, hostnames, usernames, file paths or raw process lists.
"""

from __future__ import annotations

from collections.abc import Iterable

from app.actions.registry import ActionId, is_eligible
from app.ai.base import AICandidate, AIFact, AIRequest
from app.ai.sanitize import SubjectAliaser, cloud_text
from app.diagnosis.schema import Diagnosis, EvidenceFact, RuleFinding
from app.i18n import t

LANGUAGE_NAMES = {"en": "English", "si": "Sinhala", "ta": "Tamil"}
_PRIVATE_PARAMS = {"pid"}
# Sent instead of a problem description that could not be made safe (a real app name would have remained).
PROBLEM_WITHHELD = "(The description is not shown here because it names an app.)"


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


def measured_app_names(snapshot: object) -> list[str]:
    """The ``*.exe`` processes an evidence snapshot measured (labels, script detail included). Names without
    ``.exe`` are Windows' own pseudo-processes ("System"): not private, and left out."""
    processes = [*getattr(snapshot, "top_cpu_processes", []), *getattr(snapshot, "top_memory_processes", []),
                 *getattr(snapshot, "memory_growth", [])]
    return list(dict.fromkeys(p.label for p in processes if p.name.lower().endswith(".exe")))


def app_names(diagnosis: Diagnosis) -> list[str]:
    """Every real app name the diagnosis knows (evidence subjects, factor and fix names, the names the AI
    agent's tools aliased, startup apps included, and every ``.exe`` app monitoring measured): local use only. Windows' pseudo-processes are dropped later
    (``app.ai.sanitize``)."""
    names: list[str | None] = [f.subject for f in diagnosis.evidence]
    for finding in diagnosis.findings:
        names += [f.subject for f in finding.evidence]
        names += [str(p["name"]) for p in (finding.factor_params, finding.action_params) if p.get("name")]
    if diagnosis.action_params.get("name"):
        names.append(str(diagnosis.action_params["name"]))
    names += diagnosis.agent_app_names
    names += diagnosis.measured_app_names
    return list(dict.fromkeys(n for n in names if n))


def build_request(diagnosis: Diagnosis, problem: str, *, anonymize_processes: bool, names: Iterable[str] = (),
                  fallback: str | None = None) -> AIRequest:
    """``names``: other app names the problem text may contain (e.g. a red alert's busiest app). ``fallback``:
    what to send instead of the problem if its app names cannot be aliased safely (default ``PROBLEM_WITHHELD``;
    a red alert passes its measurements only)."""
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
    # The problem text is the user's words or a red alert's (which names the busiest app): its app names get the
    # SAME aliases as the facts (aliased last, so the facts keep their letters), else the fallback is sent.
    # Paths are redacted before aliasing and the text is cut after it (``cloud_text``).
    safe_problem = cloud_text(problem, [*app_names(diagnosis), *names], alias,
                              fallback=PROBLEM_WITHHELD if fallback is None else fallback)
    return AIRequest(
        language=diagnosis.language,
        language_name=LANGUAGE_NAMES.get(diagnosis.language, "English"),
        problem=safe_problem,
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
