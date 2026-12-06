"""Guardrails for the investigation agent's two decisions: ``propose_fix`` and ``finish``.

Nothing the model says is trusted. A rejection raises ``AgentRejection`` whose ``reason`` is sent back
to the model as the tool's response (one corrective retry, decided by the loop), so reasons name only
what the model already saw: aliases, categories, action ids and tool result ids, never a real process
name or a PID.

propose_fix
  - the action is in the registry, and the latest rules result has a TRIGGERED finding whose category
    the action serves (the rule finding is the measured precondition);
  - close_app / end_leaking_process: ``target`` is a name ``get_top_processes`` returned in this
    investigation (``ToolBox.heaviest``), and the real process meets the rule's own threshold for a
    found category:
      high_cpu    -> close_app when its CPU share of total CPU >= ``CPU_CLOSE_PROCESS`` (25 %),
                     the same ``ProcessInfo.cpu_percent`` field the CPU rule compares;
      high_memory -> close_app when ``memory_mb / max(1, total_gb * 1024)`` >= ``MEM_CLOSE_SHARE`` (15 %),
                     the memory rule's formula; end_leaking_process when the memory finding has a
                     memory-growth fact for that app;
    it is not protected, and the params ``{pid, name}`` of the real process pass ``is_eligible``
    (``force`` is never set: a forced end is only offered by the existing flow after a graceful close
    failed). The process may have exited since it was listed; the dry run re-validates it as today;
  - create_it_ticket: any found category, no params;
  - other actions (clean_temp_files, empty_recycle_bin, flush_dns): only the fix the rules themselves
    recommended for that category, with the rule finding's own params.

RAM size for the memory share: the ``total`` of the memory rule's ``ev.memory_usage`` fact (the same
evidence snapshot the memory rule measured, rounded to 0.1 GB); if absent, the latest successful
``get_health_summary`` result's ``memory_total_gb``; if neither exists the memory threshold cannot be
checked and the fix is rejected.

finish
  - category: one the rules found, or no_issue_detected / insufficient_data when they found nothing;
  - evidence_ids: ids of successful tool results (error results prove nothing), non-empty unless the
    category is no_issue_detected;
  - every text field: numbers only from tool results or the user's (redacted) problem text (within
    0.5), no certainty words (``OVERCLAIM``), lengths as ``AIAssessment``;
  - Sinhala/Tamil: summary, factor and explanation mostly in that script, and the English copies
    (summary_en, factor_en, explanation_en) present. For English the copies are the text itself.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from app.actions.registry import ActionId, get_definition, is_eligible, is_protected_process
from app.agent.tools import ToolBox
from app.ai.base import OVERCLAIM, numbers_in, script_ratio_ok, unsupported_numbers
from app.core.models import ProcessInfo
from app.diagnosis.rules import CPU_CLOSE_PROCESS, MEM_CLOSE_SHARE
from app.diagnosis.schema import Diagnosis, IssueCategory, ParamValue, RuleFinding

PROCESS_ACTIONS = frozenset({ActionId.CLOSE_APP.value, ActionId.END_LEAKING_PROCESS.value})
NO_PROBLEM = (IssueCategory.NO_ISSUE_DETECTED, IssueCategory.INSUFFICIENT_DATA)
REASON_MAX = 400
EVIDENCE_MAX = 12
LIMITATIONS_MAX, LIMITATION_MAX_CHARS = 6, 400
SCRIPT_LANGS = {"si": "Sinhala", "ta": "Tamil"}

# (min, max) characters, as AIAssessment: localized limits, and the English copies' limits.
_LOCAL_LIMITS = {"summary": (1, 600), "factor": (3, 400), "explanation": (10, 1600)}
_EN_LIMITS = {"summary_en": (1, 600), "factor_en": (3, 300), "explanation_en": (10, 1200)}


class AgentRejection(Exception):
    """The agent's proposal or conclusion failed a guardrail. ``reason`` goes back to the model."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class FixProposal:
    action_id: str
    params: dict[str, ParamValue]
    reason: str
    category: str  # the found category whose threshold and eligibility the fix met


# ---- shared helpers --------------------------------------------------------------------------------
def _triggered(rules: Diagnosis) -> list[RuleFinding]:
    return [f for f in rules.findings if f.triggered]


def _found_text(rules: Diagnosis) -> str:
    cats = list(dict.fromkeys(f.category.value for f in _triggered(rules)))
    return ", ".join(cats) if cats else "nothing"


def _evidence_ids(value: object, box: ToolBox, *, required: bool) -> tuple[list[str], list[str]]:
    """(ids, problems). Valid ids are those of successful tool results."""
    if value is None:
        value = []
    if not isinstance(value, list) or not all(isinstance(i, str) for i in value):
        return [], ["evidence_ids must be a list of tool result ids like [\"t1\"]"]
    ids = list(dict.fromkeys(i.strip() for i in value if i.strip()))
    problems: list[str] = []
    valid = {r.id for r in box.results if "error" not in r.data}
    if unknown := [i for i in ids if i not in valid]:
        problems.append(f"evidence ids {unknown} are not successful tool results (valid: {sorted(valid) or 'none'})")
    if required and not ids:
        problems.append("cite at least one tool result id in evidence_ids")
    if len(ids) > EVIDENCE_MAX:
        problems.append(f"cite at most {EVIDENCE_MAX} evidence ids")
    return ids, problems


def _known_numbers(box: ToolBox, problem: str) -> set[float]:
    return box.all_numbers() | numbers_in(problem or "")


def _text_problems(label: str, text: str, known: set[float]) -> list[str]:
    problems = []
    if match := OVERCLAIM.search(text):
        problems.append(f"{label} claims certainty ({match.group(0)!r}); say what the measurements suggest")
    if bad := unsupported_numbers(text, known):
        nums = ", ".join(f"{n:.10g}" for n in sorted(bad))
        problems.append(f"{label} contains numbers not in any tool result: {nums}")
    return problems


def _names_in_results(box: ToolBox) -> set[str]:
    """App names/aliases the tools returned (ignored by the script check, like ``_script_ratio``)."""
    names: set[str] = set()
    for alias, real in box.aliaser.reverse.items():
        names.update((alias, real))
    for result in box.results:
        for row in result.data.get("processes", []) or []:
            if isinstance(row, dict) and isinstance(row.get("name"), str):
                names.add(row["name"])
        for app in result.data.get("apps", []) or []:
            if isinstance(app, str):
                names.add(app)
    return names


# ---- propose_fix -----------------------------------------------------------------------------------
def _total_gb(rules: Diagnosis, box: ToolBox) -> float | None:
    for finding in rules.findings:
        if finding.category is IssueCategory.HIGH_MEMORY:
            for fact in finding.evidence:
                total = fact.params.get("total")
                if fact.key == "ev.memory_usage" and isinstance(total, (int, float)) and total > 0:
                    return float(total)
    for result in reversed(box.results):
        total = result.data.get("memory_total_gb") if result.name == "get_health_summary" else None
        if isinstance(total, (int, float)) and not isinstance(total, bool) and total > 0:
            return float(total)
    return None


def _growth_subjects(finding: RuleFinding) -> set[str]:
    return {f.subject for f in finding.evidence if f.key == "ev.memory_growth" and f.subject}


def _process_fix(action_id: str, target: str, found: list[RuleFinding], rules: Diagnosis,
                 box: ToolBox) -> tuple[IssueCategory, dict[str, ParamValue]]:
    if not target:
        raise AgentRejection(f"{action_id} needs a target: an app name exactly as get_top_processes returned it")
    if box.heaviest(target, "cpu") is None:
        raise AgentRejection(f"{target[:60]!r} was not returned by get_top_processes in this investigation; "
                             "call get_top_processes and use a name exactly as it returned it")
    misses: list[str] = []
    for finding in found:
        category = finding.category
        proc: ProcessInfo | None
        if category is IssueCategory.HIGH_CPU:
            proc = box.heaviest(target, "cpu")
            assert proc is not None
            if proc.cpu_percent < CPU_CLOSE_PROCESS:
                misses.append(f"for high_cpu it must use at least {CPU_CLOSE_PROCESS:.10g} % of total CPU "
                              f"(not heavy enough: {proc.cpu_percent:.1f} %)")
                continue
            params: dict[str, ParamValue] = {"pid": proc.pid, "name": proc.name}
        elif category is IssueCategory.HIGH_MEMORY and action_id == ActionId.END_LEAKING_PROCESS.value:
            # The instance that is growing, not the app's heaviest one: ending a steady instance would be blocked
            # at the dry run ("not leaking") and replace the rules' own runnable fix with a card that can't run.
            proc = box.growing(target)
            if proc is None or proc.label not in _growth_subjects(finding):
                misses.append("for high_memory, end_leaking_process needs a memory-growth finding for this app "
                              "(the rules saw no steady memory growth for it)")
                continue
            params = {"pid": proc.pid, "name": proc.name}
            rule_params = finding.action_params
            if (finding.recommended_action_id == action_id and finding.factor_params.get("name") == proc.label
                    and rule_params.get("name") == proc.name and isinstance(rule_params.get("pid"), int)):
                params = {"pid": rule_params["pid"], "name": proc.name}  # the growing instance itself
        elif category is IssueCategory.HIGH_MEMORY:
            proc = box.heaviest(target, "memory")
            assert proc is not None
            total_gb = _total_gb(rules, box)
            if total_gb is None:
                misses.append("for high_memory the laptop's memory size is unknown, so the share cannot be checked")
                continue
            share = proc.memory_mb / max(1.0, total_gb * 1024)
            if share < MEM_CLOSE_SHARE:
                misses.append(f"for high_memory it must hold at least {MEM_CLOSE_SHARE * 100:.10g} % of RAM "
                              f"(not heavy enough: {share * 100:.1f} %)")
                continue
            params = {"pid": proc.pid, "name": proc.name}
        else:  # pragma: no cover - process actions only serve the CPU and memory categories
            continue
        if is_protected_process(proc.name, proc.pid, box.own_pids):
            raise AgentRejection(f"{target!r} is a protected Windows, security or Unstuck process and must not be "
                                 "closed")
        if not is_eligible(action_id, category, params):
            raise AgentRejection(f"{action_id} is not allowed for {target!r}")
        return category, params
    raise AgentRejection(f"{target!r} does not meet the rule threshold for {action_id}: " + "; ".join(misses))


def check_fix(args: dict, rules: Diagnosis, box: ToolBox, *, problem: str = "") -> FixProposal:
    """Validate a ``propose_fix`` call against the rules result and this investigation's tool results.

    ``problem`` is the redacted problem text (numbers the user wrote may appear in the reason)."""
    args = args if isinstance(args, dict) else {}
    action_id = args.get("action_id")
    definition = get_definition(action_id.strip()) if isinstance(action_id, str) and action_id.strip() else None
    if definition is None:
        raise AgentRejection(f"unknown action {str(action_id)[:40]!r}; actions: "
                             + ", ".join(a.value for a in ActionId))
    action_id = definition.id.value
    found = [f for f in _triggered(rules) if f.category in definition.categories]
    if not found:
        needed = ", ".join(sorted(c.value for c in definition.categories))
        raise AgentRejection(f"{action_id} needs the rules to have found {needed}; they found {_found_text(rules)}")

    reason = args.get("reason")
    if not isinstance(reason, str) or not reason.strip():
        raise AgentRejection("reason is required: one sentence based on the tool results")
    reason = reason.strip()
    problems = [f"reason is longer than {REASON_MAX} characters"] if len(reason) > REASON_MAX else []
    problems += _text_problems("reason", reason, _known_numbers(box, problem))
    _, id_problems = _evidence_ids(args.get("evidence_ids"), box, required=False)
    if problems := problems + id_problems:
        raise AgentRejection("; ".join(problems))

    if action_id in PROCESS_ACTIONS:
        target = args.get("target")
        target = target.strip() if isinstance(target, str) else ""
        category, params = _process_fix(action_id, target, found, rules, box)
        return FixProposal(action_id=action_id, params=params, reason=reason, category=category.value)

    if action_id == ActionId.CREATE_IT_TICKET.value:
        finding, params = found[0], {}
    else:
        finding = next((f for f in found if f.recommended_action_id == action_id), None)
        if finding is None:
            recommended = ", ".join(f"{f.category.value}: {f.recommended_action_id}" for f in found)
            raise AgentRejection(f"{action_id} is not supported by the measurements; the rules recommend "
                                 f"{recommended}")
        params = dict(finding.action_params)
    if not is_eligible(action_id, finding.category, params):
        raise AgentRejection(f"{action_id} is not allowed for {finding.category.value}")
    return FixProposal(action_id=action_id, params=params, reason=reason, category=finding.category.value)


# ---- finish ----------------------------------------------------------------------------------------
def _text_field(args: dict, name: str, limits: tuple[int, int], *, required: bool,
                problems: list[str]) -> str | None:
    value = args.get(name)
    if value is None or (isinstance(value, str) and not value.strip() and not required):
        if required:
            problems.append(f"{name} is required")
        return None
    if not isinstance(value, str):
        problems.append(f"{name} must be text")
        return None
    text = value.strip()
    low, high = limits
    if len(text) < low:
        problems.append(f"{name} is empty or too short" if text else f"{name} is required")
    elif len(text) > high:
        problems.append(f"{name} is longer than {high} characters")
    return text


def check_finish(args: dict, rules: Diagnosis, box: ToolBox, lang: str, *, problem: str = "") -> dict:
    """Validate a ``finish`` call; return the normalised fields (category value, stripped texts, English
    copies, evidence ids, limitations). ``problem`` is the redacted problem text the user wrote."""
    args = args if isinstance(args, dict) else {}
    lang = str(lang or "").lower()[:2]
    problems: list[str] = []

    raw_category = args.get("category")
    try:
        category = IssueCategory(raw_category)
    except (ValueError, TypeError):
        category = None
        problems.append(f"unknown category {str(raw_category)[:40]!r}")
    found = {f.category for f in _triggered(rules)}
    allowed = found or set(NO_PROBLEM)
    if category is not None and category not in allowed:
        problems.append(f"category {category.value!r} is not supported by the measurements; "
                        f"allowed: {', '.join(sorted(c.value for c in allowed))}")

    script_lang = SCRIPT_LANGS.get(lang)
    local_limits = _LOCAL_LIMITS if script_lang else {k: _EN_LIMITS[f"{k}_en"] for k in _LOCAL_LIMITS}
    texts: dict[str, str | None] = {
        name: _text_field(args, name, limits, required=True, problems=problems)
        for name, limits in local_limits.items()
    }
    if script_lang:
        for name, limits in _EN_LIMITS.items():
            texts[name] = _text_field(args, name, limits, required=True, problems=problems)
    else:  # English conversation: the text is its own English copy
        for name in _LOCAL_LIMITS:
            texts[f"{name}_en"] = texts[name]

    limitations: list[str] = []
    raw_limits = args.get("limitations")
    if raw_limits is not None and (not isinstance(raw_limits, list)
                                   or not all(isinstance(x, str) for x in raw_limits)):
        problems.append("limitations must be a list of short texts")
    elif raw_limits:
        limitations = [x.strip() for x in raw_limits if x.strip()]
        if len(limitations) > LIMITATIONS_MAX:
            problems.append(f"give at most {LIMITATIONS_MAX} limitations")
        if any(len(x) > LIMITATION_MAX_CHARS for x in limitations):
            problems.append(f"each limitation must be at most {LIMITATION_MAX_CHARS} characters")

    ids, id_problems = _evidence_ids(args.get("evidence_ids"), box,
                                     required=category is not IssueCategory.NO_ISSUE_DETECTED)
    problems += id_problems

    known = _known_numbers(box, problem)
    checked = [(name, text) for name, text in texts.items() if text and (script_lang or not name.endswith("_en"))]
    checked += [(f"limitations[{i}]", text) for i, text in enumerate(limitations)]
    for name, text in checked:
        problems += _text_problems(name, text, known)

    if script_lang:
        names = _names_in_results(box)
        for name in _LOCAL_LIMITS:
            text = texts[name]
            if text and not script_ratio_ok(text, lang, names):
                problems.append(f"{name} must be written mostly in {script_lang} script")

    if problems:
        raise AgentRejection("; ".join(problems))
    assert category is not None
    return {"category": category.value, **{k: texts[k] for k in (*_LOCAL_LIMITS, *_EN_LIMITS)},
            "evidence_ids": ids, "limitations": limitations}


__all__ = ["AgentRejection", "FixProposal", "check_finish", "check_fix"]
