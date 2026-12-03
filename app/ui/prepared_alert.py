"""A diagnosis and fix card prepared in the background when a problem has stayed in the red.

By default Unstuck diagnoses with its own offline rules (no AI request is made: the Gemini wording is added
only when the chat is opened). If the user opted in to the background agent (``background_agent_enabled``,
off by default) and the agent may run, an episode's first attempt lets the Gemini agent investigate first
(``app.agent.background``); any failure falls back to the rules, reusing the rules' diagnosis that
investigation already computed when it is ready (else diagnosing once). Either way it records the session and
dry-runs the recommended fix, so the chat can show it at once. Nothing is executed and nothing is approved
here.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass

from PySide6.QtCore import QObject

from app.actions.models import ActionPreview
from app.actions.registry import is_eligible
from app.agent.background import BackgroundResult, investigate_alert
from app.core.orchestrator import AppContext
from app.core.red_alert import ASK_CATEGORY, ASK_TEXT, RedProblem
from app.diagnosis.schema import Diagnosis
from app.ui.workers import run_in_background, run_in_thread

logger = logging.getLogger(__name__)

# What each red problem asks the diagnosis (the same sentences the Overview's instant fixes use): ``ASK_TEXT``
# and ``ASK_CATEGORY`` live Qt-free in app.core.red_alert (shared with app.agent.background); imported here so
# ``prepared_alert.ASK_CATEGORY`` keeps working.


@dataclass(slots=True)
class PreparedAlert:
    problem: RedProblem
    diagnosis: Diagnosis
    session_id: str | None
    preview: ActionPreview | None  # None: no runnable fix to dry-run (the chat shows its normal ticket offer)
    # The background agent's summary in English with real app names (the si/ta caption); None for the rules.
    summary_en: str | None = None

    @property
    def problem_text(self) -> str:
        return f"{self.problem.title}. {self.problem.message}"

    @property
    def intro(self) -> str:
        return f"I noticed a serious problem: {self.problem_text}"

    @property
    def app_names(self) -> tuple[str, ...]:
        """The app the alert names (its busiest app), for aliasing ``problem_text`` before a cloud AI sees it."""
        return (self.problem.subject,) if self.problem.subject else ()

    @property
    def numbers_text(self) -> str:
        """``problem_text`` without any app name: what a cloud AI is sent if the name can't be aliased safely."""
        measured = f" {self.problem.measurement}" if self.problem.measurement else ""
        return f"{self.problem.title}.{measured}"


def _runnable(diagnosis: Diagnosis) -> bool:
    action_id = diagnosis.recommended_action_id
    return bool(action_id and action_id != "create_it_ticket"
                and is_eligible(action_id, diagnosis.issue_category, diagnosis.action_params))


def prepare(ctx: AppContext, problem: RedProblem, done: Callable[[PreparedAlert | None], None],
            *, receiver: QObject, use_agent: bool = False) -> None:
    """Diagnose, record and dry-run off the UI thread, then call ``done`` (``None`` if nothing was found).

    ``use_agent`` (the shell passes it on an episode's first attempt only): when the user opted in and the
    agent may run now, the background agent investigates first; on any failure, today's rules path runs."""
    lang = ctx.settings.language.value
    question = ASK_TEXT[ASK_CATEGORY[problem.kind]]

    def diagnosed(diagnosis: Diagnosis, summary_en: str | None = None) -> None:
        if diagnosis.issue_category.value != ASK_CATEGORY[problem.kind]:
            # The rules answer with their single most urgent finding. If that is a different problem (or nothing),
            # this one gets no card of its own: the glow still shows and the chat stays as usual.
            done(None)
            return
        prepared = PreparedAlert(problem, diagnosis, None, None, summary_en)
        prepared.session_id = ctx.record_diagnosis(prepared.problem_text, diagnosis)
        if not _runnable(diagnosis):
            done(prepared)
            return
        def dry_run() -> ActionPreview:
            return ctx.actions.preview(
                diagnosis.recommended_action_id, dict(diagnosis.action_params),
                why=diagnosis.likely_contributing_factor, session_id=prepared.session_id, lang=diagnosis.language,
                simulated=diagnosis.is_simulated, category=diagnosis.issue_category.value)

        def previewed(preview: ActionPreview) -> None:
            prepared.preview = preview
            done(prepared)

        def preview_failed(exc: Exception) -> None:
            logger.warning("Could not pre-run the dry run: %s", exc)
            done(prepared)  # without a preview: the chat's card does its own dry run

        run_in_background(dry_run, previewed, preview_failed, receiver=receiver)

    def diagnosis_failed(exc: Exception) -> None:
        logger.warning("Could not prepare the alert diagnosis: %s", exc)
        done(None)

    def with_rules() -> None:
        run_in_background(lambda: ctx.engine.diagnose(question, lang), diagnosed, diagnosis_failed,
                          receiver=receiver)

    if use_agent and ctx.settings.background_agent_available and ctx.agent_available():
        def investigated(result: BackgroundResult) -> None:
            if result.diagnosis is not None:
                diagnosed(result.diagnosis, result.summary_en)
            elif result.rules is not None:
                # Silently today's rules card, from the rules' diagnosis this investigation already computed for
                # this same alert (no second diagnosis or disk scan). The reason is logged by the agent.
                diagnosed(result.rules)
            else:
                with_rules()  # the rules had not finished (or failed): diagnose once

        def investigation_failed(exc: Exception) -> None:  # investigate_alert never raises; belt and braces
            logger.warning("Background agent failed; preparing the rules card: %s", type(exc).__name__)
            with_rules()

        # Its own daemon thread, not the shared Qt pool: an investigation may take 30 s, and the UI's short jobs
        # (the dry run, the chat's diagnosis, tickets) must not queue behind it.
        run_in_thread(lambda: investigate_alert(ctx, problem), investigated, investigation_failed,
                      receiver=receiver, name="unstuck-background-agent")
        return
    with_rules()
