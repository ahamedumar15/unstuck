"""The background agent: one non-interactive investigation of a red alert (phase 2).

When a problem has stayed in the red and the user opted in (``Settings.background_agent_available``),
``app.ui.prepared_alert.prepare`` calls ``investigate_alert`` on a worker before the chat is opened. It is
phase 1's agent with tighter limits and nobody to answer questions:

- ``AgentSession(lang, interactive=False)``: ``ask_user`` is never offered;
- at most ``MAX_TOOL_CALLS`` work calls and ``MAX_MODEL_CALLS`` model calls, and ``DEADLINE_S`` seconds from
  the start of the investigation (including the wait for the rule samples); the daily token budget is the
  chat's (``ctx.agent_budget``);
- the same guardrails (``run_turn`` -> ``check_fix`` / ``check_finish``), the same composed card;
- held to the red kind: the finish category must be ``ASK_CATEGORY[problem.kind]``, else no agent card.
- held to the process-name setting: unless the user allowed sharing names, the alert's busiest app reaches
  Gemini only as the tools' alias ("application A"), else the measurements only (``agent_message``).

Any other ending (fallback, timeout, error, a different category, no budget) gives ``diagnosis=None`` and the
caller prepares today's rules card: from ``rules``, the rules' diagnosis this investigation already computed
for its guardrail, when it finished; else by diagnosing once. Never raises. Each investigation is audited as
``agent.turn`` with ``background: True`` (model, tool names, tokens, outcome; never any text).

Qt-free and blocking: call it from a worker thread, never the UI thread.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from app.agent.compose import compose
from app.agent.loop import AgentSession, Asked, Fallback, Finished, run_turn
from app.agent.rules_job import RulesJob
from app.agent.tools import ToolBox
from app.ai.sanitize import SubjectAliaser
from app.core.models import AuditActor
from app.core.red_alert import ASK_CATEGORY, ASK_TEXT, RedProblem
from app.diagnosis.engine import SharedDiskScan, dealias_text
from app.diagnosis.schema import Diagnosis

if TYPE_CHECKING:
    from app.core.orchestrator import AppContext

logger = logging.getLogger(__name__)

MAX_TOOL_CALLS = 6
MAX_MODEL_CALLS = 4
DEADLINE_S = 30.0


@dataclass
class BackgroundResult:
    """``diagnosis``: the composed agent diagnosis (source ``gemini_agent``, ``agent_steps`` and
    ``agent_summary`` set, real app names), or None for the rules card. ``reason``: ``"ok"`` or a short
    internal reason, for the log only. ``summary_en``: the summary's English copy with real app names (shown
    as the caption in Sinhala/Tamil, like the chat), or None. ``rules``: when ``diagnosis`` is None, the rules'
    diagnosis of this same alert that the investigation already computed (its guardrail), if it finished in
    time without an error; the caller reuses it instead of diagnosing (and scanning the disk) again."""

    diagnosis: Diagnosis | None
    reason: str
    summary_en: str | None = None
    rules: Diagnosis | None = None


ALERT_PREFIX = "The laptop has been in the red for a few seconds: "


def alert_message(problem: RedProblem, text: str | None = None) -> str:
    """The sentence the agent is told: the spec wording around ``text`` (default: the alert's own message)."""
    return f"{ALERT_PREFIX}{problem.message if text is None else text}"


def _numbers_only(problem: RedProblem) -> str:
    """The alert without any app name: its measurements, else its title (never a process name)."""
    return problem.measurement or problem.title


def _name_parts(subject: str) -> list[str]:
    """``"Teams.exe (Microsoft Teams)"`` -> the label, ``Teams.exe`` and ``Microsoft Teams``: none may be sent."""
    parts = [subject]
    name, _, detail = subject.partition(" (")
    parts += [name, detail.rstrip(")")]
    return [p.strip() for p in parts if len(p.strip()) >= 2]


def agent_message(problem: RedProblem, aliaser: SubjectAliaser) -> str:
    """What the background agent is told about ``problem``, held to the process-name setting.

    Sharing names allowed (``aliaser.enabled`` False): the alert's message as it is. Otherwise the busiest app
    is replaced by the SAME alias the tools use ("application A"); an alert naming no subject, an aliaser that
    fails, or any part of the real name still present: fail closed, the measurements only. ``run_turn`` also
    runs ``redact_text`` on it, like any message."""
    if not aliaser.enabled:
        return alert_message(problem)
    subject = problem.subject
    if not subject or subject not in problem.message:
        return alert_message(problem, _numbers_only(problem))
    try:
        alias = aliaser(subject)
        text = problem.message.replace(subject, alias)
    except Exception:  # noqa: BLE001 - never risk the real name: numbers only
        logger.warning("Could not alias the alert's app name; sending the measurements only")
        return alert_message(problem, _numbers_only(problem))
    lowered = text.lower()
    if not alias or any(part.lower() in lowered for part in _name_parts(subject)):
        return alert_message(problem, _numbers_only(problem))
    return alert_message(problem, text)


def investigate_alert(ctx: AppContext, problem: RedProblem, *, clock: Callable[[], float] = time.monotonic,
                      deadline_s: float = DEADLINE_S) -> BackgroundResult:
    """Run one background investigation of ``problem``. Blocking (call it on a worker). Never raises."""
    try:
        return _investigate(ctx, problem, clock=clock, deadline_s=deadline_s)
    except Exception as exc:  # noqa: BLE001 - the shell must always get an answer: the rules card
        logger.warning("Background agent failed", extra={"context": {"error": type(exc).__name__}})
        return BackgroundResult(None, "internal error")


def _investigate(ctx: AppContext, problem: RedProblem, *, clock: Callable[[], float],
                 deadline_s: float) -> BackgroundResult:
    if not ctx.agent_available():  # switched off, offline, no key, or the daily budget is used up
        return BackgroundResult(None, "agent unavailable")
    deadline = clock() + deadline_s  # from the start of the investigation, including the rule samples
    settings, engine, monitoring = ctx.settings, ctx.engine, ctx.monitoring
    lang = settings.language.value
    expected = ASK_CATEGORY[problem.kind]
    question = ASK_TEXT[expected]

    # One temp-folder / Recycle Bin measurement, shared by the rules job and get_disk_details.
    scan = SharedDiskScan(engine)
    job = RulesJob(lambda: engine.diagnose(question, lang, disk_scan=scan))
    aliaser = SubjectAliaser(enabled=not settings.share_process_names_with_cloud_ai)

    def store() -> Any:
        return monitoring.service.store if monitoring.service is not None else None

    box = ToolBox(engine, store, aliaser, lambda: job.wait(deadline - clock()), lang)
    box.use_disk_scan(scan)

    model = settings.agent_model
    provider = ctx.agent_provider()
    outcome = run_turn(AgentSession(lang, interactive=False), agent_message(problem, aliaser), provider=provider,
                       box=box, rules=job.wait, budget=ctx.agent_budget, deadline=deadline, clock=clock,
                       max_tool_calls=MAX_TOOL_CALLS, max_model_calls=MAX_MODEL_CALLS)
    model = getattr(provider, "last_model", None) or model

    result, kind = _result(outcome, expected, job, box, model)
    if result.diagnosis is None:
        result.rules = _ready_rules(job)
    _audit(ctx, model, outcome, kind)
    if result.diagnosis is None:
        logger.info("Background agent: rules card instead", extra={"context": {"reason": result.reason[:160]}})
    return result


def _ready_rules(job: RulesJob) -> Diagnosis | None:
    """The rules' diagnosis if it is already done (never waits), else None (still running, or it failed)."""
    try:
        return job.wait(0)
    except Exception:  # noqa: BLE001 - TimeoutError (not ready) or the rules' own error: diagnose afresh
        return None


def _result(outcome: Finished | Asked | Fallback, expected: str, job: RulesJob, box: ToolBox,
            model: str) -> tuple[BackgroundResult, str]:
    """(the result, the audit outcome)."""
    if isinstance(outcome, Fallback):
        return BackgroundResult(None, outcome.reason), "fallback"
    if isinstance(outcome, Asked):  # pragma: no cover - ask_user is never offered in the background
        return BackgroundResult(None, "asked a question"), "asked"
    category = str(outcome.finish.get("category") or "")
    if category != expected:  # held to the red kind: a different problem gets the rules card for this one
        return BackgroundResult(None, f"category {category} does not match the red alert ({expected})"), "mismatch"
    aliases = box.aliaser.reverse
    try:
        diagnosis = compose(job.wait(0), outcome, model_label=f"Gemini agent ({model})", aliases=aliases)
        english = str(outcome.finish.get("summary_en") or "").strip()
        summary_en = dealias_text(english, aliases) if english else None
    except Exception as exc:  # noqa: BLE001 - never a broken card: the rules card instead
        logger.warning("Background agent result could not be composed",
                       extra={"context": {"error": type(exc).__name__}})
        return BackgroundResult(None, "internal error"), "error"
    return BackgroundResult(diagnosis, "ok", summary_en), "finished"


def _audit(ctx: AppContext, model: str, outcome: Finished | Asked | Fallback, kind: str) -> None:
    try:  # names, counts and the model only: never the agent's text
        ctx.audit.append("agent.turn", f"Gemini agent background investigation: {kind}", actor=AuditActor.SYSTEM,
                         details={"model": model, "tools": list(outcome.steps), "tokens": outcome.tokens,
                                  "outcome": kind, "background": True})
    except Exception:  # noqa: BLE001 - auditing must not lose the card
        logger.warning("Could not audit the background agent turn", exc_info=True)


__all__ = ["DEADLINE_S", "MAX_MODEL_CALLS", "MAX_TOOL_CALLS", "BackgroundResult", "agent_message",
           "alert_message", "investigate_alert"]
