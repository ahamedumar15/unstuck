"""Turn the agent's validated ``finish`` into the Diagnosis the chat shows.

Like ``engine._merge`` for the plain Gemini explanation: the agent chooses the category, the wording and
(through ``propose_fix``) the fix, but severity, confidence, its basis and the evidence always come from
that category's triggered rule finding, and the action is one the rules would also allow.
"""

from __future__ import annotations

from app.actions.registry import ActionId, is_eligible
from app.agent.loop import Finished
from app.diagnosis.engine import _action_sentence, _dedupe, dealias_text
from app.diagnosis.schema import Diagnosis, DiagnosisSource, IssueCategory, ParamValue, PROBLEM_CATEGORIES


def _action(finding, fix) -> tuple[str | None, dict[str, ParamValue]]:  # noqa: ANN001
    """The accepted fix, else the finding's own recommendation (as the rules would offer it)."""
    if fix is not None:
        return fix.action_id, dict(fix.params)
    if finding is None or not finding.recommended_action_id:
        return None, {}
    action_id, params = finding.recommended_action_id, dict(finding.action_params)
    if not is_eligible(action_id, finding.category, params):
        return ActionId.CREATE_IT_TICKET.value, {}
    return action_id, params


def compose(rules: Diagnosis, finished: Finished, *, model_label: str, aliases: dict[str, str]) -> Diagnosis:
    """The agent's conclusion as a Diagnosis. ``rules`` is the rules' own diagnosis of the same problem;
    ``aliases`` maps "application A" back to the real names (done here, on this laptop)."""
    finish = finished.finish

    def real(text: str) -> str:
        return dealias_text(text.strip(), aliases)

    category = IssueCategory(finish["category"])
    finding = next((f for f in rules.findings if f.category is category and f.triggered), None)
    if finding is None:  # "no issue" / "not enough data": the rules' own values
        severity, confidence, basis = rules.severity, rules.confidence, rules.confidence_basis
        evidence = rules.evidence
    else:
        severity, confidence, basis = finding.severity, finding.confidence, finding.confidence_basis
        # The finding's own facts first, in rule order, then the rest. (The agent cites tool result ids,
        # never rule fact ids, so its evidence_ids can't select or order these.)
        own = {e.id for e in finding.evidence}
        evidence = list(finding.evidence) + [e for e in rules.evidence if e.id not in own]

    fix = finished.fix
    if fix is not None and fix.category != category.value:
        fix = None  # never a fix for another category: the rules' recommendation for this one
    action_id, params = _action(finding, fix)
    # No sentence for "nothing wrong"; a problem without a fix points to the IT ticket, as the rules do.
    wants_sentence = category in PROBLEM_CATEGORIES or action_id is not None

    def sentence(lang: str) -> str:
        return " " + _action_sentence(lang, action_id, params) if wants_sentence else ""

    lang = rules.language
    update: dict[str, object] = {
        "issue_category": category, "severity": severity, "confidence": confidence, "confidence_basis": basis,
        "evidence": evidence, "likely_contributing_factor": real(finish["factor"]),
        "explanation": real(finish["explanation"]) + sentence(lang),
        "recommended_action_id": action_id, "action_params": params,
        "limitations": _dedupe(rules.limitations + [real(x) for x in finish.get("limitations") or [] if x.strip()]),
        "source": DiagnosisSource.GEMINI_AGENT,
        "agent_steps": list(finished.steps), "agent_summary": real(finish["summary"]),
        "agent_app_names": sorted(set(aliases.values())),
        "ai_notes": rules.ai_notes + [f"Investigated by {model_label}; severity, confidence and allowed fixes "
                                      "come from Unstuck's rules."],
    }
    if lang != "en":
        english = real(finish["explanation_en"]) + sentence("en")
        update["english_caption"] = english
        update["english_text"] = {
            "factor": real(finish["factor_en"]), "explanation": english,
            "ruled_out": list((rules.english_text or {}).get("ruled_out") or []),
            "limitations": list((rules.english_text or {}).get("limitations") or []),
        }
    else:
        update["english_caption"] = update["english_text"] = None
    return rules.model_copy(update=update)
