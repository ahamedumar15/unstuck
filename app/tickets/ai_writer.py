"""Optional Gemini ticket writer: a readable summary paragraph for IT, from the facts only.

The AI never changes the ticket's facts. It only adds a summary above the deterministic fact
sections, and that summary is rejected (falling back to the template summary) if it:
- contains a number that isn't in the facts,
- names an app (``*.exe``) that isn't in the facts,
- claims certainty ("root cause", "definitely", ...),
- says the problem was fixed or resolved when verification didn't show improvement,
- claims the ticket was submitted, sent or escalated anywhere.
Process names are replaced with "application A" for the cloud unless the user allowed sharing
them, and restored locally after validation (as for diagnosis explanations). That covers every text field,
the user's description included (a red alert's description names its busiest app), through the shared
``alias_names``: known names (with their bare ``.exe`` name and script detail) and any other ``*.exe`` label.
A field that cannot be made safe is replaced by a neutral text (the description by its category only).
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

from app.ai.base import OVERCLAIM, AIProviderError, AIValidationError, _numbers, _unsupported_numbers
from app.ai.sanitize import SubjectAliaser, alias_names, cloud_text, strict_local_text
from app.config import AIProvider, Settings
from app.i18n import MESSAGES
from app.tickets.content import CATEGORY_LABEL
from app.tickets.models import TicketFacts

SYSTEM = (
    "You write short support-ticket summaries for IT engineers. Use ONLY the facts given in the JSON. "
    "Never add causes, numbers, applications, actions, results or recommendations that are not in the facts. "
    "Call the factor a 'likely contributing factor', never a cause or root cause. Do not say the problem is "
    "resolved unless the facts' verdict is 'improved'. Never say the ticket was submitted, sent or escalated. "
    "Write every number with digits, exactly as it appears in the facts (never spell numbers out). "
    "Write 3-5 plain English sentences."
)
SCHEMA = {"type": "object", "properties": {"summary": {"type": "string"}}, "required": ["summary"]}
SUBMISSION = re.compile(r"\b(submitted|has been (sent|escalated|filed|logged|forwarded)|was (sent|escalated|filed|"
                        r"forwarded)|forwarded to|raised (a|the) ticket|ticket (was|has been) (created|raised) in)\b",
                        re.IGNORECASE)
RESOLVED = re.compile(r"\b(resolved|fixed|solved)\b", re.IGNORECASE)
NEGATED = re.compile(r"\b(un(resolved|fixed|solved)|not( been| yet)? (resolved|fixed|solved)|no longer (resolved))\b",
                     re.IGNORECASE)
EXE = re.compile(r"\b[\w.-]+\.exe\b", re.IGNORECASE)
# Spelled-out quantities can't be checked against the measurements, so they are not accepted
# (seen live: Gemini wrote "twenty-three percent", which the digit check could not verify).
SPELLED_NUMBER = re.compile(
    r"\b(eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|"
    r"sixty|seventy|eighty|ninety|hundred|thousand)\b|"
    r"\b(zero|one|two|three|four|five|six|seven|eight|nine|ten)[\s-]+(percent|per cent|gb|mb|ms|seconds?|minutes?|"
    r"hours?|gigabytes?|megabytes?|milliseconds?)\b", re.IGNORECASE)


def ai_writer_available(settings: Settings) -> bool:
    return settings.gemini_available and settings.ai_provider in (AIProvider.AUTO, AIProvider.GEMINI)


# Sent instead of a fact text whose app names could not be aliased safely.
WITHHELD = "(not sent: it names an app)"
# Sent instead of the description, factor and limitations of an AI agent's diagnosis saved before Unstuck
# recorded its app names (``TicketFacts.app_names_unknown``): they may name apps nothing here can recognise.
WITHHELD_UNRECORDED = "(not sent: saved before Unstuck recorded the app names in it)"
# Sent instead of a text the local AI model (Ollama) wrote that could not be checked word by word
# (``strict_local_text``): Ollama saw the real names, so it may have written one in a form nothing recognises.
WITHHELD_LOCAL = "(not sent: written by the local AI model and could not be checked for app names)"

# Words any English sentence may use, besides Unstuck's own wording (``_vocabulary``).
_COMMON_WORDS = frozenset("""
a an the and or but if then so because of to in on at by for with from as is are was were be been being it its
this that these those there here which who whom what when where why how not no nor can could may might will would
should must do does did done has have had having more most less least very much many some any all each every other
than too also only just about into over under up down out off after before while during again still even such own
same both few per your you we our ours they their them he she his her i my me us isn aren wasn weren don doesn didn
can't couldn won wouldn shouldn hasn haven hadn ll ve re s t d m one two three four five six seven eight nine ten
first second third once twice new old high low large small big little long short slow slower fast faster now
currently recently likely possibly probably seems seem seemed appear appears appeared using used use uses
application path link email number ip network
""".split())


def _vocabulary() -> frozenset[str]:
    """The English words Unstuck's own messages use (no app names among them), plus common function words: the
    only words a local model's text may contain before it is sent to Gemini."""
    global _VOCABULARY
    if _VOCABULARY is None:
        words = set(_COMMON_WORDS)
        for entry in MESSAGES.values():
            words |= {w.lower() for w in re.findall(r"[A-Za-z][A-Za-z0-9+&_]*",
                                                     re.sub(r"\{[^}]*\}", " ", entry.get("en") or ""))}
        words |= {w.lower() for label in CATEGORY_LABEL.values() for w in re.findall(r"[A-Za-z]+", label)}
        _VOCABULARY = frozenset(words)
    return _VOCABULARY


_VOCABULARY: frozenset[str] | None = None


def _payload(facts: TicketFacts, alias: SubjectAliaser) -> dict[str, Any]:
    # Evidence subjects, plus every real name the diagnosis knew (an AI agent's diagnosis stores its tools' names,
    # startup apps included, already restored in the factor and limitations): all aliased, never sent.
    names = [*(e.subject for e in facts.evidence if e.subject), *(facts.app_names or [])]
    category = CATEGORY_LABEL.get(facts.category, facts.category)
    # Fail closed for an older agent diagnosis while names are protected: its free texts are not sent (the
    # measured evidence, ruled-out checks, fixes and verdict are rules-written and still are).
    unrecorded = alias.enabled and facts.app_names_unknown
    # A diagnosis worded by the local model (Ollama saw real names): its factor, ruled-out notes and limitations
    # are checked word by word before Gemini may see them, else withheld (fail closed).
    local = alias.enabled and facts.diagnosis_source == "ollama"

    def a(text: str) -> str:
        return alias_names(text, names, alias, fallback=WITHHELD)

    def worded(text: str) -> str:
        if not local:
            return a(text)
        return strict_local_text(text, names, alias, vocabulary=_vocabulary(), fallback=WITHHELD_LOCAL)

    return {
        "user_description": f"{category}." if unrecorded else cloud_text(facts.problem, names, alias,
                                                                          fallback=f"{category}."),
        "category": category,
        "severity": facts.severity,
        "likely_contributing_factor": WITHHELD_UNRECORDED if unrecorded else worded(facts.factor),
        "evidence": [{"kind": e.kind, "fact": a(e.text)} for e in facts.evidence],
        "ruled_out": [worded(r) for r in facts.ruled_out],
        "actions": [{"title": a(x.title), "decision": x.decision, "execution": x.result_status, "verdict": x.verdict,
                     "verification": a(x.verification or "")} for x in facts.attempts],
        "overall_verdict": facts.verdict or "not verified",
        "limitations": ([WITHHELD_UNRECORDED] if facts.limitations else []) if unrecorded
        else [worded(x) for x in facts.limitations],
    }


def validate_summary(text: str, payload_text: str, facts: TicketFacts) -> str:
    problems = []
    text = text.strip()
    if not 40 <= len(text) <= 900:
        problems.append(f"summary length {len(text)} outside 40-900 characters")
    if match := OVERCLAIM.search(text):
        problems.append(f"overclaims certainty: {match.group(0)!r}")
    if match := SUBMISSION.search(text):
        problems.append(f"claims the ticket was submitted: {match.group(0)!r}")
    if facts.verdict != "improved" and RESOLVED.search(NEGATED.sub(" ", text)):
        problems.append("claims the problem was resolved, but verification did not show improvement")
    if match := SPELLED_NUMBER.search(text):
        problems.append(f"spells out numbers, which can't be checked against the measurements: {match.group(0)!r}")
    if bad := _unsupported_numbers(text, _numbers(payload_text)):
        problems.append(f"numbers not in the facts: {sorted(bad)}")
    known_exe = {m.lower() for m in EXE.findall(payload_text)}
    if unknown := {m for m in EXE.findall(text) if m.lower() not in known_exe}:
        problems.append(f"apps not in the facts: {sorted(unknown)}")
    if problems:
        raise AIValidationError("; ".join(problems))
    return text


def write_summary(facts: TicketFacts, settings: Settings,
                  provider_factory: Callable[[Settings], Any] | None = None) -> tuple[str, str]:
    """(summary, writer label). Raises AIProviderError / AIValidationError; callers keep the template."""
    if not ai_writer_available(settings):
        raise AIProviderError("Gemini is not available (no key, offline mode, or another provider selected)")
    if provider_factory is None:
        from app.ai.gemini import GeminiProvider

        provider_factory = GeminiProvider
    alias = SubjectAliaser(enabled=not settings.share_process_names_with_cloud_ai)
    payload = _payload(facts, alias)
    payload_text = json.dumps(payload, ensure_ascii=False)
    provider = provider_factory(settings)
    raw = provider.generate_json(f"Facts:\n{payload_text}", SCHEMA, SYSTEM)
    try:
        text = json.loads(raw)["summary"]
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        raise AIProviderError(f"malformed response: {str(exc)[:120]}") from exc
    text = validate_summary(str(text), payload_text, facts)
    for fake, real in sorted(alias.reverse.items(), key=lambda kv: len(kv[0]), reverse=True):  # restore names locally
        text = re.sub(rf"\b{re.escape(fake)}\b", real, text, flags=re.IGNORECASE)
    model = getattr(provider, "last_model", None)
    return text, f"Gemini ({model})" if model else "Gemini"
