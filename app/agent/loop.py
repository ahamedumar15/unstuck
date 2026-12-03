"""The investigation agent's loop: manual Gemini function calling, validated and bounded.

One ``run_turn`` handles one user message: model -> tool calls -> results -> model ... until the model
calls ``finish`` (validated -> ``Finished``), ``ask_user`` (-> ``Asked``; the next message continues the
same history) or something goes wrong (-> ``Fallback``: the caller shows the rules card).

Limits per user message (defaults; ``run_turn`` takes others): ``MAX_TOOL_CALLS`` work calls
(read-only tools and ``propose_fix``; the terminal ``finish``/``ask_user`` calls are not counted; past
the cap a call is answered "not run" and the following model calls may only call ``finish``),
``MAX_MODEL_CALLS`` model calls (the last one may only call ``finish``), and the
caller's absolute ``deadline`` (a ``clock()`` value), checked before every model call and every tool
call. Each model request's HTTP timeout is capped at the time left (``GeminiProvider.generate_with_tools``),
so a hanging Gemini cannot hold the turn past the deadline by more than the connection teardown.
Every response's ``usage_metadata.total_token_count`` is spent on the daily budget, including responses
the provider drops as empty and the calls of a turn that falls back.

History (``AgentSession.contents``): the user message, then each model ``Content`` appended unchanged
(it carries thought signatures), then one user ``Content`` with a function response per call. Gemini
needs every function call answered, so the responses to an ``ask_user`` turn's last model content are
held in the session and sent at the start of the next turn, in the same user ``Content`` as the answer.
An investigation ends with ``finish`` (the agent's answer) or a fallback to the rules card (a limit, a
Gemini error, an unexpected failure). Either way ``AgentSession.end_investigation`` clears the history,
the open function responses, the pending question, the steps, the problem text and the tool box's
readings (``ToolBox.new_investigation``), so a later problem is judged on its own fresh readings only and
no unanswered call is left in the history. The aliases are kept, and after a finish the next message
starts with a one-line recap ("Previous finding: ..."; a fallback keeps the earlier recap), so follow-ups
keep context without resending tool payloads. An ``ask_user`` turn does not end the investigation.

Called from a worker thread (tools and the rules callable may block).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from app.agent.budget import TokenBudget
from app.agent.prompts import SYSTEM_PROMPT
from app.agent.tools import QUESTION_MAX, READ_ONLY_TOOLS, ToolBox, declarations
from app.agent.validate import AgentRejection, FixProposal, check_finish, check_fix
from app.ai.base import AIProviderError
from app.ai.context import LANGUAGE_NAMES
from app.ai.sanitize import cloud_text
from app.diagnosis.schema import Diagnosis

logger = logging.getLogger(__name__)

MAX_TOOL_CALLS = 8
MAX_MODEL_CALLS = 6
MAX_QUESTIONS = 3
TEMPERATURE = 0.2
# Sent instead of a message whose app names could not be aliased safely (process-name sharing off).
MESSAGE_WITHHELD = "(The user's message is not shown here because it names an app.)"
_NOT_RUN = {"error": "not run: the turn already ended"}
_CAP_REACHED = {"status": "not run", "reason": "tool limit reached; call finish now with what you have"}


@dataclass
class AgentSession:
    """One chat conversation's agent state (reset by "new conversation").

    Not thread-safe: run one turn at a time per session (the chat waits for a turn to end before the
    next message starts one)."""

    lang: str
    interactive: bool = True
    contents: list = field(default_factory=list)  # genai Content history
    questions_asked: int = 0
    pending_question: str | None = None
    steps: list[str] = field(default_factory=list)  # tool names run, across turns
    # Redacted user messages (numbers the user wrote may appear in the agent's text).
    messages: list[str] = field(default_factory=list)
    # The accepted fix of the investigation in progress (kept across an ask_user turn).
    fix: FixProposal | None = None
    # Function responses to the last model content, sent with the next message.
    _open_responses: list = field(default_factory=list, repr=False)
    # One-line recap of the last finished investigation, sent with the next message (the history is
    # reset after a finish so follow-ups don't resend old tool payloads).
    recap: str | None = None

    @property
    def problem(self) -> str:
        return " ".join(self.messages)

    def end_investigation(self, box: ToolBox | None) -> None:
        """The investigation is over (answered, or fell back to the rules card): forget its history, open
        responses, question, fix, steps, problem text and the tool box's readings. Keeps the aliases (in the
        box) and ``recap``. Never called for an ``ask_user`` turn: the answer continues the investigation."""
        self.contents.clear()
        self._open_responses = []
        self.pending_question = None
        self.fix = None
        self.steps = []
        self.messages = []
        if box is not None:
            box.new_investigation()


@dataclass(frozen=True)
class Finished:
    finish: dict
    fix: FixProposal | None
    steps: list[str]
    tokens: int


@dataclass(frozen=True)
class Asked:
    question: str
    steps: list[str]
    tokens: int


@dataclass(frozen=True)
class Fallback:
    reason: str
    steps: list[str]
    tokens: int


Outcome = Finished | Asked | Fallback


def _response_part(call: Any, response: dict) -> Any:
    from google.genai import types

    part = types.Part.from_function_response(name=str(call.name or ""), response=response)
    call_id = getattr(call, "id", None)
    if call_id and part.function_response is not None:
        part.function_response.id = call_id  # pair the response with its call when the model gave ids
    return part


def _config(session: AgentSession, *, finish_only: bool = False) -> Any:
    """The request config. ``finish_only`` (the turn's last model call, or any call after the tool cap) still offers every declaration but
    lets the model call only ``finish``, so the turn ends with a diagnosis rather than running out."""
    from google.genai import types

    offered = declarations(interactive=session.interactive and session.questions_asked < MAX_QUESTIONS)
    tool = types.Tool(function_declarations=[
        types.FunctionDeclaration(name=d["name"], description=d["description"],
                                  parameters_json_schema=d["parameters"])
        for d in offered
    ])
    return types.GenerateContentConfig(
        system_instruction=SYSTEM_PROMPT,
        tools=[tool],
        tool_config=types.ToolConfig(function_calling_config=types.FunctionCallingConfig(
            mode="ANY", allowed_function_names=["finish"] if finish_only else None)),
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        temperature=TEMPERATURE,
    )


def _calls(content: Any) -> list[Any]:
    return [p.function_call for p in (getattr(content, "parts", None) or [])
            if getattr(p, "function_call", None) is not None]


def _args(call: Any) -> dict:
    args = getattr(call, "args", None)
    return dict(args) if isinstance(args, dict) else {}


class _Turn:
    """State and limits of one ``run_turn``."""

    def __init__(self, session: AgentSession, *, provider: Any, box: ToolBox,
                 rules: Callable[[float], Diagnosis], budget: TokenBudget, deadline: float,
                 clock: Callable[[], float], on_step: Callable[[str], None], max_tool_calls: int,
                 max_model_calls: int) -> None:
        self.session = session
        self.provider = provider
        self.box = box
        self.rules = rules
        self.budget = budget
        self.deadline = deadline
        self.clock = clock
        self.on_step = on_step
        self.max_tool_calls = max_tool_calls
        self.max_model_calls = max_model_calls
        self.tokens = 0
        self.model_calls = 0
        self.tool_calls = 0
        self.fix_rejections = 0
        self.finish_rejections = 0
        self.must_finish = False  # the work-call cap was reached: the next model calls may only finish
        # A fallback keeps the recap of the last finished investigation (this turn consumed it).
        self.start_recap = session.recap

    # ------------------------------------------------------------------ outcomes
    def fallback(self, reason: str) -> Fallback:
        """End the investigation: the rules card answers this problem, the next message starts fresh."""
        s = self.session
        steps = list(s.steps)  # the card and the audit still show what was checked
        s.recap = self.start_recap
        s.end_investigation(self.box)
        logger.info("Agent fell back to the rules", extra={"context": {
            "reason": reason[:160], "model_calls": self.model_calls, "tool_calls": self.tool_calls}})
        return Fallback(reason=reason, steps=steps, tokens=self.tokens)

    def timed_out(self) -> bool:
        return self.clock() >= self.deadline

    # ------------------------------------------------------------------ steps
    def step(self, name: str) -> None:
        self.session.steps.append(name)
        try:
            self.on_step(name)
        except Exception as exc:  # noqa: BLE001 - a UI failure must never end the investigation
            logger.warning("Agent step callback failed", extra={"context": {"error": type(exc).__name__}})

    def latest_rules(self) -> Diagnosis:
        """The latest rules result, waiting at most until the deadline (TimeoutError past it)."""
        return self.rules(max(0.0, self.deadline - self.clock()))

    def spend(self, tokens: int) -> None:
        self.budget.spend(tokens)
        self.tokens += max(0, tokens)

    def model(self) -> Any:
        """One model call, or a ``Fallback``."""
        if self.model_calls >= self.max_model_calls:
            return self.fallback(f"stopped after {self.max_model_calls} model calls")
        if self.timed_out():
            return self.fallback("timed out")
        if self.budget.exhausted():
            return self.fallback("the daily token budget is used up")
        last = self.model_calls == self.max_model_calls - 1
        finish_only = last or self.must_finish
        self.model_calls += 1
        try:
            response = self.provider.generate_with_tools(
                self.session.contents, _config(self.session, finish_only=finish_only),
                remaining=lambda: self.deadline - self.clock(),
                on_usage=self.spend)  # every response's tokens, also those dropped as empty
        except AIProviderError as exc:  # messages come from GeminiProvider._describe: never the key
            return self.fallback(str(exc))
        return response

    def call_tool(self, call: Any) -> tuple[dict, Outcome | None]:
        """Run one function call: (its response, an outcome when the turn ends here)."""
        s = self.session
        name = str(getattr(call, "name", "") or "")
        args = _args(call)

        if name == "finish":
            try:
                result = check_finish(args, self.latest_rules(), self.box, s.lang, problem=s.problem)
            except AgentRejection as exc:
                self.finish_rejections += 1
                if self.finish_rejections >= 2:
                    return {}, self.fallback(f"finish rejected twice: {exc.reason}"[:300])
                return {"status": "rejected", "reason": exc.reason}, None
            fix = s.fix
            if fix is not None and fix.category != result["category"]:
                fix = None  # the card uses the rules' recommendation for the finish category
            s.fix = None  # this investigation is over
            summary = str(result.get("summary_en") or result.get("summary") or "").strip().rstrip(".")
            s.recap = f"Previous finding: {summary}." if summary else None
            return ({"status": "accepted; the diagnosis is shown to the user"},
                    Finished(finish=result, fix=fix, steps=list(s.steps), tokens=self.tokens))

        if name == "ask_user":
            if not (s.interactive and s.questions_asked < MAX_QUESTIONS):
                return {"error": "ask_user is not available now; decide with the measurements and call finish"}, None
            question = str(args.get("question") or "").strip()[:QUESTION_MAX]
            if not question:
                return {"error": "question is required"}, None
            s.questions_asked += 1
            s.pending_question = question
            return ({"status": "the question is shown to the user; their reply follows"},
                    Asked(question=question, steps=list(s.steps), tokens=self.tokens))

        # Work calls: read-only tools and propose_fix count toward the cap. Past it a call is answered but
        # not run, and the next model call may only finish (with what it has): the cap never falls back.
        if self.tool_calls >= self.max_tool_calls:
            self.must_finish = True
            return dict(_CAP_REACHED), None
        if self.timed_out():
            return {}, self.fallback("timed out")
        self.tool_calls += 1

        if name == "propose_fix":
            self.step(name)
            if self.fix_rejections >= 2:
                return {"status": "rejected", "reason": "no more fix proposals in this turn; the rules' "
                                                        "recommendation will be used. Call finish."}, None
            try:
                s.fix = check_fix(args, self.latest_rules(), self.box, problem=s.problem)
            except AgentRejection as exc:
                self.fix_rejections += 1
                if self.fix_rejections >= 2:
                    s.fix = None  # rejected twice: the rules' recommendation for the category
                    return {"status": "rejected", "reason": exc.reason,
                            "note": "no more fix proposals; the rules' recommendation will be used. "
                                    "Call finish."}, None
                return {"status": "rejected", "reason": exc.reason}, None
            return {"status": "accepted"}, None

        if name in READ_ONLY_TOOLS:
            self.step(name)
        result = self.box.run(name, args)  # unknown names get an error result
        return {"id": result.id, "result": result.data}, None


def run_turn(
    session: AgentSession,
    message: str,
    *,
    provider: Any,
    box: ToolBox,
    rules: Callable[[float], Diagnosis],
    budget: TokenBudget,
    deadline: float,
    clock: Callable[[], float] = time.monotonic,
    on_step: Callable[[str], None] = lambda name: None,
    max_tool_calls: int = MAX_TOOL_CALLS,
    max_model_calls: int = MAX_MODEL_CALLS,
) -> Outcome:
    """Run the agent on one user message (the answer to ``session.pending_question`` if one is pending).

    ``deadline`` is an absolute ``clock()`` value. ``rules(seconds_left)`` returns the latest rules
    diagnosis, waiting at most ``seconds_left`` (>= 0) for the rule samples, and raises ``TimeoutError``
    when they are not ready in time; it is the guardrail for ``propose_fix`` and ``finish``.
    ``max_tool_calls`` / ``max_model_calls`` bound this message (the background investigation uses
    tighter limits). Never raises: any unexpected error becomes ``Fallback("internal error")``. A fallback
    ends the investigation like a finish (``AgentSession.end_investigation``)."""
    turn = _Turn(session, provider=provider, box=box, rules=rules, budget=budget, deadline=deadline,
                 clock=clock, on_step=on_step, max_tool_calls=max_tool_calls, max_model_calls=max_model_calls)
    try:
        return _run(turn, message)
    except TimeoutError:  # the rules were not ready before the deadline
        return turn.fallback("timed out")
    except Exception as exc:  # noqa: BLE001 - never leave an unanswered call in the history
        logger.warning("Agent turn failed", extra={"context": {"error": type(exc).__name__}})
        return turn.fallback("internal error")


def _run(turn: _Turn, message: str) -> Outcome:
    from google.genai import types

    session = turn.session
    # The user's own words (or a red alert's) may name apps: they get the tools' aliases while sharing is off
    # (known names and any *.exe label), else a neutral text, never the real name. Paths and other identifiers
    # are redacted first, so a user name inside a path is never left behind an alias.
    box = turn.box
    text = cloud_text(message, box.known_app_names(), box.aliaser, fallback=MESSAGE_WITHHELD)
    session.messages.append(text)
    session.pending_question = None
    language = LANGUAGE_NAMES.get(str(session.lang or "")[:2].lower(), "English")
    recap = f"{session.recap}\n" if session.recap else ""
    session.recap = None
    session.contents.append(types.Content(
        role="user",
        parts=[*session._open_responses, types.Part.from_text(text=f"[language: {language}] {recap}{text}")]))
    session._open_responses = []

    while True:
        response = turn.model()
        if isinstance(response, Fallback):
            return response
        content = response.candidates[0].content
        calls = _calls(content)
        if not calls:
            return turn.fallback("Gemini answered without calling a tool")
        session.contents.append(content)  # unchanged: keeps thought signatures

        parts: list[Any] = []
        ended: Outcome | None = None
        for call in calls:
            if ended is not None:
                parts.append(_response_part(call, dict(_NOT_RUN)))
                continue
            reply, outcome = turn.call_tool(call)
            if isinstance(outcome, Fallback):
                return outcome
            parts.append(_response_part(call, reply))
            ended = outcome
        if isinstance(ended, Finished):
            # The investigation is over: the next problem starts fresh (the recap carries the finding).
            # Its readings, steps and the problem text (numbers allowed in the agent's text) are dropped, so
            # nothing measured or written for this problem supports a fix or a number in the next one.
            session.end_investigation(turn.box)
            return ended
        if ended is not None:
            session._open_responses = parts  # sent with the next message (the answer to ask_user)
            return ended
        session.contents.append(types.Content(role="user", parts=parts))


__all__ = ["MAX_MODEL_CALLS", "MAX_QUESTIONS", "MAX_TOOL_CALLS", "AgentSession", "Asked", "Fallback",
           "Finished", "run_turn"]
