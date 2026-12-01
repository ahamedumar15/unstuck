"""Task 5: the agent loop (manual Gemini function calling) with a scripted fake client — no network."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace
from typing import Any

import pytest
from google.genai import types

from app.agent.budget import TokenBudget
from app.agent.loop import (
    MAX_MODEL_CALLS,
    MAX_TOOL_CALLS,
    AgentSession,
    Asked,
    Fallback,
    Finished,
    run_turn,
)
from app.agent.prompts import SYSTEM_PROMPT
from app.ai.gemini import GeminiProvider
from app.config import load_settings
from app.diagnosis.schema import Diagnosis
from tests.test_agent_validate import ALL, _alias, _box, _cpu, _diagnosis

SECRET = "AIzaSy-loop-secret-key"
NOTHING = _diagnosis(_cpu(triggered=False))  # the rules found nothing: no_issue_detected is allowed


# ---- fakes -----------------------------------------------------------------------------------------
def call(name: str, **args: Any) -> types.Part:
    return types.Part(function_call=types.FunctionCall(name=name, args=args))


def reply(*parts: types.Part, tokens: int = 100) -> SimpleNamespace:
    content = types.Content(role="model", parts=list(parts))
    return SimpleNamespace(candidates=[SimpleNamespace(content=content)],
                           usage_metadata=SimpleNamespace(total_token_count=tokens))


class _ApiError(Exception):
    def __init__(self, code: int) -> None:
        super().__init__(f"{code} error from API with key {SECRET}")
        self.code = code


class ScriptedClient:
    """Each generate_content call pops the next outcome: a response, an int (HTTP error) or a callable."""

    def __init__(self, outcomes: list) -> None:
        self.outcomes = list(outcomes)
        self.calls: list[dict] = []
        self.models = self

    def generate_content(self, *, model, contents, config):  # noqa: ANN001, ANN201
        self.calls.append({"model": model, "contents": list(contents), "config": config})
        if not self.outcomes:
            raise AssertionError("the loop made more model calls than scripted")
        outcome = self.outcomes.pop(0)
        if callable(outcome):
            outcome = outcome()
        if isinstance(outcome, int):
            raise _ApiError(outcome)
        return outcome


class MemoryPrefs:
    def __init__(self) -> None:
        self.data: dict[str, Any] = {}

    def get_all(self) -> dict[str, Any]:
        return dict(self.data)

    def set_many(self, values: dict[str, Any]) -> None:
        self.data.update(values)


def _budget(limit: int = 300_000) -> TokenBudget:
    return TokenBudget(MemoryPrefs(), lambda: limit, lambda: date(2026, 12, 1))  # type: ignore[arg-type]


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _provider(client: ScriptedClient, **env: str) -> GeminiProvider:
    settings = load_settings({"GEMINI_API_KEY": SECRET, "GEMINI_MODEL": "main-model",
                              "GEMINI_FALLBACK_MODEL": "lite-model", "GEMINI_AGENT_MODEL": "agent-model", **env})
    return GeminiProvider(settings, client_factory=lambda key: client, sleep=lambda s: None)


def _finish(**over: Any) -> dict:
    return {"category": "high_cpu", "summary": "One app is using a large share of the processor.",
            "factor": "A busy app is keeping the processor busy.",
            "explanation": "The busiest app was using a large share of total CPU in the latest readings.",
            "evidence_ids": ["t1"], **over}


def _run(session: AgentSession, client: ScriptedClient, message: str = "my laptop is slow", *, box=None,
         budget: TokenBudget | None = None, clock: Clock | None = None, deadline: float | None = None,
         steps: list[str] | None = None, rules: Diagnosis = ALL, rules_fn=None, on_step=None,
         **limits: int):  # noqa: ANN001, ANN202
    clock = clock or Clock()
    box = box if box is not None else _box(listed=False)
    return run_turn(session, message, provider=_provider(client), box=box,
                    rules=rules_fn or (lambda seconds_left: rules), **limits,
                    budget=budget or _budget(), deadline=clock.now + 45 if deadline is None else deadline,
                    clock=clock, on_step=on_step or (steps.append if steps is not None else (lambda name: None)))


def _responses(content: types.Content) -> list[types.FunctionResponse]:
    return [p.function_response for p in content.parts or [] if p.function_response is not None]


# ---- tests -----------------------------------------------------------------------------------------
def test_happy_path_finish_with_fix() -> None:
    box = _box(listed=False)
    chrome = None

    def fix() -> SimpleNamespace:
        nonlocal chrome
        chrome = _alias(box, "chrome.exe")
        return reply(call("propose_fix", action_id="close_app", target=chrome,
                          reason="It uses a large share of the processor.", evidence_ids=["t1"]))

    client = ScriptedClient([reply(call("get_top_processes", sort_by="cpu", limit=5)), fix,
                             reply(call("finish", **_finish()))])
    session, steps = AgentSession("en"), []
    outcome = _run(session, client, box=box, steps=steps)

    assert isinstance(outcome, Finished), outcome
    assert outcome.finish["category"] == "high_cpu"
    assert outcome.fix is not None and outcome.fix.action_id == "close_app"
    assert outcome.fix.params == {"pid": 4242, "name": "chrome.exe"} and outcome.fix.category == "high_cpu"
    assert steps == ["get_top_processes", "propose_fix"] == outcome.steps
    assert session.steps == []  # the investigation is over: the next problem starts its own list
    assert outcome.tokens == 300
    # config: system prompt, ANY mode, AFC off, low temperature, agent model first
    first = client.calls[0]
    assert first["model"] == "agent-model"
    config = first["config"]
    assert config.system_instruction == SYSTEM_PROMPT and config.temperature == 0.2
    assert config.tool_config.function_calling_config.mode == types.FunctionCallingConfigMode.ANY
    assert config.automatic_function_calling.disable is True
    names = [d.name for d in config.tools[0].function_declarations]
    assert "ask_user" in names and "finish" in names
    assert config.http_options is not None and 0 < config.http_options.timeout <= 30_000
    # the user message is redacted and tagged with the language
    user = first["contents"][0]
    assert user.role == "user" and user.parts[0].text.startswith("[language: English] ")
    # the fix was validated against the processes the model actually saw
    responses = _responses(client.calls[2]["contents"][-1])
    assert responses[0].name == "propose_fix" and responses[0].response["status"] == "accepted"


def test_user_message_is_redacted() -> None:
    client = ScriptedClient([401])
    session = AgentSession("en")
    _run(session, client, message="slow since C:\\Users\\umar\\secret.docx opened, mail me at a@b.com")
    text = client.calls[0]["contents"][0].parts[0].text
    assert "umar" not in text and "a@b.com" not in text


def test_ask_user_then_continue() -> None:
    client = ScriptedClient([reply(call("get_health_summary")),
                             reply(call("ask_user", question="Did this start after an update?"))])
    session = AgentSession("en")
    asked = _run(session, client)
    assert isinstance(asked, Asked) and asked.question == "Did this start after an update?"
    assert session.pending_question == "Did this start after an update?" and session.questions_asked == 1
    history = list(session.contents)

    box = _box(listed=False)
    client2 = ScriptedClient([reply(call("get_top_processes", sort_by="cpu", limit=5)),
                              reply(call("finish", **_finish(evidence_ids=["t1"])))])
    done = _run(session, client2, "yes", box=box)
    assert isinstance(done, Finished), done
    assert session.pending_question is None
    sent = client2.calls[0]["contents"]
    assert sent[:len(history)] == history  # the second turn resumes the same history
    answer = sent[len(history)]
    assert answer.role == "user"
    assert [r.name for r in _responses(answer)] == ["ask_user"]  # the question's call gets its response
    assert answer.parts[-1].text == "[language: English] yes"
    assert done.steps == ["get_health_summary", "get_top_processes"]


def test_tool_call_cap() -> None:
    burst = reply(*[call("get_uptime") for _ in range(MAX_TOOL_CALLS)])  # several calls in one response
    client = ScriptedClient([reply(call("get_uptime")), burst,
                             reply(call("finish", **_finish(category="no_issue_detected", evidence_ids=[])))])
    steps: list[str] = []
    outcome = _run(AgentSession("en"), client, steps=steps, rules=NOTHING)
    assert isinstance(outcome, Finished), outcome  # the cap asks for finish, it doesn't fall back
    assert len(steps) == MAX_TOOL_CALLS  # the 9th never ran
    assert _responses(client.calls[2]["contents"][-1])[-1].response["status"] == "not run"
    assert outcome.tokens == 300


def test_model_call_cap() -> None:
    client = ScriptedClient([reply(call("get_uptime")) for _ in range(MAX_MODEL_CALLS)])
    session = AgentSession("en")
    before = len(session.contents)
    outcome = _run(session, client)
    assert isinstance(outcome, Fallback) and "model" in outcome.reason
    assert len(client.calls) == MAX_MODEL_CALLS
    assert len(session.contents) == before == 0  # a fallback ends the investigation: no history kept


def test_deadline_falls_back() -> None:
    clock = Clock()

    def slow() -> SimpleNamespace:
        clock.now += 50  # Gemini answered after the deadline
        return reply(call("get_uptime"))

    client = ScriptedClient([slow])
    steps: list[str] = []
    outcome = _run(AgentSession("en"), client, clock=clock, steps=steps)
    assert isinstance(outcome, Fallback) and "time" in outcome.reason
    assert steps == []  # the tool call after the deadline never started
    assert outcome.tokens == 100


def test_deadline_before_first_call_makes_no_request() -> None:
    clock = Clock()
    client = ScriptedClient([])
    outcome = _run(AgentSession("en"), client, clock=clock, deadline=clock.now - 1)
    assert isinstance(outcome, Fallback) and client.calls == []


def test_request_timeout_never_exceeds_time_left() -> None:
    clock = Clock()
    client = ScriptedClient([reply(call("finish", **_finish(category="no_issue_detected", evidence_ids=[])))])
    assert isinstance(_run(AgentSession("en"), client, clock=clock, deadline=clock.now + 7.5, rules=NOTHING), Finished)
    assert client.calls[0]["config"].http_options.timeout == 7500


def test_finish_rejected_twice_falls_back() -> None:
    bad = _finish(summary="This is definitely the cause.")
    client = ScriptedClient([reply(call("get_uptime")), reply(call("finish", **bad)), reply(call("finish", **bad))])
    outcome = _run(AgentSession("en"), client)
    assert isinstance(outcome, Fallback) and "finish" in outcome.reason
    rejection = _responses(client.calls[2]["contents"][-1])[0]
    assert rejection.name == "finish" and rejection.response["status"] == "rejected"
    assert "certainty" in rejection.response["reason"]


def test_finish_rejected_once_then_accepted() -> None:
    client = ScriptedClient([reply(call("get_top_processes", sort_by="cpu", limit=5)),
                             reply(call("finish", **_finish(summary="This is definitely it."))),
                             reply(call("finish", **_finish()))])
    assert isinstance(_run(AgentSession("en"), client), Finished)


def test_fix_rejected_twice_finishes_without_fix() -> None:
    box = _box(listed=False)

    def notepad() -> SimpleNamespace:
        return reply(call("propose_fix", action_id="close_app", target=_alias(box, "notepad.exe"),
                          reason="It is open.", evidence_ids=["t1"]))

    def chrome() -> SimpleNamespace:  # a valid proposal after giving up is ignored
        return reply(call("propose_fix", action_id="close_app", target=_alias(box, "chrome.exe"),
                          reason="It is busy.", evidence_ids=["t1"]))

    client = ScriptedClient([reply(call("get_top_processes", sort_by="cpu", limit=8)), notepad, notepad, chrome,
                             reply(call("finish", **_finish()))])
    outcome = _run(AgentSession("en"), client, box=box)
    assert isinstance(outcome, Finished) and outcome.fix is None
    first = _responses(client.calls[2]["contents"][-1])[0]
    assert first.response["status"] == "rejected" and "threshold" in first.response["reason"]


def test_fix_dropped_when_finish_picks_another_category() -> None:
    box = _box(listed=False)

    def fix() -> SimpleNamespace:
        return reply(call("propose_fix", action_id="close_app", target=_alias(box, "chrome.exe"),
                          reason="It uses a large share of the processor.", evidence_ids=["t1"]))

    finish = _finish(category="low_disk", summary="The system drive is nearly full.",
                     factor="Little free space is left on the system drive.",
                     explanation="The latest readings show little free space left on the system drive.")
    client = ScriptedClient([reply(call("get_top_processes", sort_by="cpu", limit=5)), fix,
                             reply(call("finish", **finish))])
    outcome = _run(AgentSession("en"), client, box=box)
    assert isinstance(outcome, Finished) and outcome.finish["category"] == "low_disk"
    assert outcome.fix is None


def test_last_accepted_fix_wins() -> None:
    box = _box(listed=False)

    def fix(action: str, label: str | None) -> Any:
        return lambda: reply(call("propose_fix", action_id=action, target=_alias(box, label) if label else "",
                                  reason="Based on the readings.", evidence_ids=["t1"]))

    client = ScriptedClient([reply(call("get_top_processes", sort_by="cpu", limit=5)),
                             fix("close_app", "chrome.exe"), fix("create_it_ticket", None),
                             reply(call("finish", **_finish(category="high_memory")))])
    outcome = _run(AgentSession("en"), client, box=box)
    assert isinstance(outcome, Finished) and outcome.fix is not None
    assert outcome.fix.action_id == "create_it_ticket" and outcome.fix.category == "high_memory"


def test_provider_error_falls_back() -> None:
    client = ScriptedClient([401])
    outcome = _run(AgentSession("en"), client)
    assert isinstance(outcome, Fallback)
    assert outcome.reason == "the API key was rejected" and SECRET not in outcome.reason


def test_provider_error_after_retry_and_fallback_model() -> None:
    client = ScriptedClient([503, 503, 429])
    outcome = _run(AgentSession("en"), client)
    assert isinstance(outcome, Fallback) and SECRET not in outcome.reason
    assert [c["model"] for c in client.calls] == ["agent-model", "agent-model", "lite-model"]


def test_unknown_error_text_never_leaks_key() -> None:
    client = ScriptedClient([lambda: (_ for _ in ()).throw(RuntimeError(f"socket closed {SECRET}"))])
    outcome = _run(AgentSession("en"), client)
    assert isinstance(outcome, Fallback) and SECRET not in outcome.reason


def test_tokens_counted() -> None:
    budget = _budget()
    client = ScriptedClient([reply(call("get_uptime"), tokens=1200), reply(call("get_uptime"), tokens=0),
                             SimpleNamespace(candidates=[SimpleNamespace(content=types.Content(
                                 role="model", parts=[call("finish", **_finish(category="no_issue_detected",
                                                                               evidence_ids=[]))]))],
                                 usage_metadata=None)])
    outcome = _run(AgentSession("en"), client, budget=budget, rules=NOTHING)
    assert isinstance(outcome, Finished)
    assert outcome.tokens == 1200
    assert budget.remaining() == 300_000 - 1200


def test_fallback_tokens_still_spent() -> None:
    budget = _budget()
    client = ScriptedClient([reply(call("get_uptime"), tokens=500), 401])
    outcome = _run(AgentSession("en"), client, budget=budget)
    assert isinstance(outcome, Fallback) and outcome.tokens == 500
    assert budget.remaining() == 300_000 - 500


def test_budget_exhausted_mid_turn_falls_back() -> None:
    budget = _budget(limit=1000)
    client = ScriptedClient([reply(call("get_uptime"), tokens=1500)])
    outcome = _run(AgentSession("en"), client, budget=budget)
    assert isinstance(outcome, Fallback) and "budget" in outcome.reason
    assert len(client.calls) == 1


def test_no_ask_user_after_three_questions() -> None:
    session = AgentSession("en")
    for i in range(3):
        client = ScriptedClient([reply(call("ask_user", question=f"Question {i}?"))])
        assert isinstance(_run(session, client, f"answer {i}"), Asked)
    assert session.questions_asked == 3
    client = ScriptedClient([reply(call("ask_user", question="One more?")),
                             reply(call("finish", **_finish(category="no_issue_detected", evidence_ids=[])))])
    outcome = _run(session, client, "answer 3", rules=NOTHING)
    names = [d.name for d in client.calls[0]["config"].tools[0].function_declarations]
    assert "ask_user" not in names
    assert isinstance(outcome, Finished)  # the stray question got an error response, not a turn end
    assert session.questions_asked == 3
    assert "error" in _responses(client.calls[1]["contents"][-1])[0].response


def test_non_interactive_never_offers_ask_user() -> None:
    client = ScriptedClient([reply(call("finish", **_finish(category="no_issue_detected", evidence_ids=[])))])
    assert isinstance(_run(AgentSession("en", interactive=False), client, rules=NOTHING), Finished)
    names = [d.name for d in client.calls[0]["config"].tools[0].function_declarations]
    assert "ask_user" not in names


def test_history_keeps_model_content_verbatim() -> None:
    signed = types.Part(function_call=types.FunctionCall(name="get_uptime", args={}),
                        thought_signature=b"opaque-signature")
    thought = types.Part(text="thinking...", thought=True)
    first = reply(thought, signed)
    model_content = first.candidates[0].content
    client = ScriptedClient([first, reply(call("finish", **_finish(category="no_issue_detected", evidence_ids=[])))])
    session = AgentSession("en")
    assert isinstance(_run(session, client, rules=NOTHING), Finished)
    sent = client.calls[1]["contents"]
    assert sent[1] is model_content  # appended unchanged: same object, signature kept
    assert sent[1].parts[1].thought_signature == b"opaque-signature"
    tool_reply = sent[2]
    assert tool_reply.role == "user"
    responses = _responses(tool_reply)
    assert [r.name for r in responses] == ["get_uptime"]
    assert responses[0].response["id"] == "t1" and responses[0].response["result"]["hours_since_boot"] == 5.0


def test_several_calls_in_one_response_run_in_order() -> None:
    client = ScriptedClient([reply(call("get_uptime"), call("get_health_summary")),
                             reply(call("finish", **_finish(category="no_issue_detected", evidence_ids=[])))])
    steps: list[str] = []
    assert isinstance(_run(AgentSession("en"), client, steps=steps, rules=NOTHING), Finished)
    assert steps == ["get_uptime", "get_health_summary"]
    responses = _responses(client.calls[1]["contents"][-1])
    assert [r.name for r in responses] == ["get_uptime", "get_health_summary"]
    assert [r.response["id"] for r in responses] == ["t1", "t2"]


def test_finished_turn_history_stays_valid_for_next_message() -> None:
    session = AgentSession("en")
    client = ScriptedClient([reply(call("finish", **_finish(category="no_issue_detected", evidence_ids=[])))])
    assert isinstance(_run(session, client, rules=NOTHING), Finished)
    client2 = ScriptedClient([reply(call("finish", **_finish(category="no_issue_detected", evidence_ids=[])))])
    assert isinstance(_run(session, client2, "still slow", rules=NOTHING), Finished)
    sent = client2.calls[0]["contents"]
    assert len(sent) == 1 and _responses(sent[0]) == []  # history reset after a finish: no old payloads
    assert sent[0].parts[-1].text == ("[language: English] Previous finding: One app is using a large share "
                                      "of the processor.\nstill slow")
    assert session.recap is not None and "Previous finding" in session.recap  # from the second finish


def test_recap_survives_a_fallback_turn() -> None:
    session = AgentSession("en")
    client = ScriptedClient([reply(call("finish", **_finish(category="no_issue_detected", evidence_ids=[])))])
    _run(session, client, rules=NOTHING)
    assert session.contents == []
    assert isinstance(_run(session, ScriptedClient([401]), "again"), Fallback)
    assert session.recap == "Previous finding: One app is using a large share of the processor."
    client3 = ScriptedClient([401])
    _run(session, client3, "third")
    assert "Previous finding" in client3.calls[0]["contents"][0].parts[0].text


def _no_unanswered_calls(contents: list) -> None:
    """Every model function call is answered by the next content (Gemini rejects the history otherwise)."""
    for i, content in enumerate(contents):
        calls = [p.function_call for p in content.parts or [] if p.function_call is not None]
        if calls:
            assert i + 1 < len(contents), "the history ends with an unanswered function call"
            assert len(_responses(contents[i + 1])) == len(calls)


def test_raising_on_step_does_not_end_the_investigation() -> None:
    def boom(name: str) -> None:
        raise RuntimeError("the UI is gone")

    client = ScriptedClient([reply(call("get_top_processes", sort_by="cpu", limit=5)),
                             reply(call("finish", **_finish()))])
    session = AgentSession("en")
    outcome = _run(session, client, on_step=boom)
    assert isinstance(outcome, Finished) and outcome.steps == ["get_top_processes"]


def test_raising_rules_falls_back_with_valid_history() -> None:
    def broken(seconds_left: float) -> Diagnosis:
        raise ValueError("rules exploded")

    session = AgentSession("en")
    client = ScriptedClient([reply(call("get_health_summary")), reply(call("ask_user", question="When?"))])
    assert isinstance(_run(session, client), Asked)
    client2 = ScriptedClient([reply(call("get_top_processes", sort_by="cpu", limit=5)),
                              reply(call("finish", **_finish()))])
    outcome = _run(session, client2, "yesterday", rules_fn=broken)
    assert isinstance(outcome, Fallback) and outcome.reason == "internal error"
    client3 = ScriptedClient([reply(call("finish", **_finish(category="no_issue_detected", evidence_ids=[])))])
    _run(session, client3, "still slow", rules=NOTHING)
    _no_unanswered_calls(client3.calls[0]["contents"])


def test_rules_timeout_falls_back_as_timed_out() -> None:
    seen: list[float] = []

    def slow(seconds_left: float) -> Diagnosis:
        seen.append(seconds_left)
        raise TimeoutError

    clock = Clock()
    client = ScriptedClient([reply(call("get_uptime")), reply(call("finish", **_finish()))])
    session = AgentSession("en")
    outcome = _run(session, client, clock=clock, deadline=clock.now + 20, rules_fn=slow)
    assert isinstance(outcome, Fallback) and outcome.reason == "timed out"
    assert seen == [20.0] and session.contents == []


def test_rules_get_zero_not_negative_time() -> None:
    seen: list[float] = []
    clock = Clock()

    def rules_fn(seconds_left: float) -> Diagnosis:
        seen.append(seconds_left)
        return NOTHING

    def late() -> SimpleNamespace:
        clock.now += 30  # the deadline passes while the model answers; finish still validates
        return reply(call("finish", **_finish(category="no_issue_detected", evidence_ids=[])))

    outcome = _run(AgentSession("en"), ScriptedClient([late]), clock=clock, deadline=clock.now + 10,
                   rules_fn=rules_fn)
    assert isinstance(outcome, Finished) and seen == [0.0]


def test_raising_budget_spend_falls_back() -> None:
    class BrokenBudget:
        def exhausted(self) -> bool:
            return False

        def spend(self, tokens: int) -> None:
            raise OSError("database locked")

    session = AgentSession("en")
    client = ScriptedClient([reply(call("get_uptime"))])
    outcome = _run(session, client, budget=BrokenBudget())  # type: ignore[arg-type]
    assert isinstance(outcome, Fallback) and outcome.reason == "internal error"
    assert session.contents == [] and len(client.calls) == 1  # not retried as a Gemini failure


def test_tokens_of_empty_responses_are_spent() -> None:
    empty = SimpleNamespace(candidates=[], usage_metadata=SimpleNamespace(total_token_count=500))
    budget = _budget()
    client = ScriptedClient([empty, empty])  # agent and fallback model both return nothing usable
    outcome = _run(AgentSession("en"), client, budget=budget)
    assert isinstance(outcome, Fallback) and "empty" in outcome.reason
    assert outcome.tokens == 1000 and budget.remaining() == 300_000 - 1000


def test_limits_are_parameters() -> None:
    client = ScriptedClient([reply(*[call("get_uptime") for _ in range(7)]),
                             reply(call("finish", **_finish(category="no_issue_detected", evidence_ids=[])))])
    steps: list[str] = []
    outcome = _run(AgentSession("en"), client, steps=steps, max_tool_calls=6, rules=NOTHING)
    assert isinstance(outcome, Finished) and len(steps) == 6
    assert client.calls[1]["config"].tool_config.function_calling_config.allowed_function_names == ["finish"]
    client = ScriptedClient([reply(call("get_uptime")) for _ in range(2)])
    outcome = _run(AgentSession("en"), client, max_model_calls=2)
    assert isinstance(outcome, Fallback) and "2 model calls" in outcome.reason and len(client.calls) == 2


def test_sinhala_language_tag() -> None:
    client = ScriptedClient([401])
    _run(AgentSession("si"), client, "laptop eka slow")
    assert client.calls[0]["contents"][0].parts[0].text.startswith("[language: Sinhala] ")


def test_existing_call_path_unchanged() -> None:
    client = ScriptedClient([503, SimpleNamespace(text='{"ok": true}')])
    provider = _provider(client)
    assert provider.ping() == "main-model"
    assert [c["model"] for c in client.calls] == ["main-model", "main-model"]


@pytest.mark.parametrize("lang", ["en", "si", "ta"])
def test_system_prompt_rules(lang: str) -> None:
    text = SYSTEM_PROMPT.lower()
    for phrase in ("tool", "question", "english", "personal"):
        assert phrase in text
    assert AgentSession(lang).lang == lang


# ---- fix wave --------------------------------------------------------------------------------------
def test_next_problem_after_finish_uses_fresh_readings() -> None:
    box = _box(listed=False)
    session = AgentSession("en")
    first = ScriptedClient([reply(call("get_top_processes", sort_by="cpu", limit=5)),
                            reply(call("finish", **_finish()))])
    done = _run(session, first, "slow for 37 minutes", box=box)
    assert isinstance(done, Finished) and done.steps == ["get_top_processes"]
    assert session.steps == [] and session.messages == [] and box.results == []
    chrome = _alias(box, "chrome.exe")
    assert chrome != "chrome.exe"  # the alias itself is kept for the conversation

    def stale_fix() -> SimpleNamespace:  # chrome was listed for the previous problem, not this one
        return reply(call("propose_fix", action_id="close_app", target=chrome,
                          reason="It uses a large share of the processor.", evidence_ids=[]))

    old_number = _finish(summary="It has been slow for 37 minutes.", evidence_ids=["t2"])
    second = ScriptedClient([stale_fix, reply(call("get_uptime")), reply(call("finish", **old_number)),
                             reply(call("finish", **_finish(evidence_ids=["t2"])))])
    steps: list[str] = []
    outcome = _run(session, second, "and now the fan is loud", box=box, steps=steps)
    assert isinstance(outcome, Finished), outcome
    assert outcome.fix is None
    rejected = _responses(second.calls[1]["contents"][-1])[0].response
    assert rejected["status"] == "rejected" and "was not returned by get_top_processes" in rejected["reason"]
    uptime = _responses(second.calls[2]["contents"][-1])[0].response
    assert uptime["id"] == "t2"  # ids keep counting: t1 of the last problem is never reused
    number = _responses(second.calls[3]["contents"][-1])[0].response
    assert number["status"] == "rejected" and "37" in number["reason"]  # problem 1's text is not evidence now
    assert outcome.steps == steps == ["propose_fix", "get_uptime"]  # only this investigation's tools
    assert "Previous finding" in second.calls[0]["contents"][0].parts[-1].text  # the recap is kept


def test_asked_turn_keeps_the_investigation() -> None:
    box = _box(listed=False)
    session = AgentSession("en")
    client = ScriptedClient([reply(call("get_top_processes", sort_by="cpu", limit=5)),
                             reply(call("ask_user", question="Since when?"))])
    assert isinstance(_run(session, client, box=box), Asked)
    assert session.steps == ["get_top_processes"] and len(box.results) == 1 and session.messages


def test_last_model_call_may_only_finish() -> None:
    client = ScriptedClient([reply(call("get_uptime")), reply(call("get_uptime")),
                             reply(call("finish", **_finish(category="no_issue_detected", evidence_ids=[])))])
    outcome = _run(AgentSession("en"), client, rules=NOTHING, max_model_calls=3)
    assert isinstance(outcome, Finished)
    configs = [c["config"].tool_config.function_calling_config for c in client.calls]
    assert [c.allowed_function_names for c in configs] == [None, None, ["finish"]]
    assert all(c.mode == types.FunctionCallingConfigMode.ANY for c in configs)


def test_last_call_finish_rejected_falls_back() -> None:
    bad = _finish(summary="This is definitely the cause.")
    client = ScriptedClient([reply(call("get_uptime")), reply(call("finish", **bad))])
    outcome = _run(AgentSession("en"), client, max_model_calls=2)
    assert isinstance(outcome, Fallback) and "2 model calls" in outcome.reason
    assert client.calls[1]["config"].tool_config.function_calling_config.allowed_function_names == ["finish"]


def test_system_prompt_asks_for_parallel_calls_and_exact_numbers() -> None:
    text = SYSTEM_PROMPT.lower()
    assert "several function calls at once" in text and "about 5 steps" in text
    assert "call finish" in text and "300 seconds stays 300 seconds" in text


# ---- fix wave 2: a fallback ends the investigation too --------------------------------------------
def test_next_problem_after_fallback_uses_fresh_readings() -> None:
    box = _box(listed=False)
    session = AgentSession("en")
    failed = _run(session, ScriptedClient([reply(call("get_top_processes", sort_by="cpu", limit=5)), 401]),
                  "slow for 37 minutes", box=box)
    assert isinstance(failed, Fallback) and failed.steps == ["get_top_processes"]  # the card still shows them
    assert session.steps == [] and session.messages == [] and box.results == []
    assert session.contents == [] and session._open_responses == [] and session.fix is None  # noqa: SLF001
    chrome = _alias(box, "chrome.exe")
    assert chrome != "chrome.exe"

    def stale_fix() -> SimpleNamespace:
        return reply(call("propose_fix", action_id="close_app", target=chrome,
                          reason="It uses a large share of the processor.", evidence_ids=[]))

    old_number = _finish(summary="It has been slow for 37 minutes.", evidence_ids=["t2"])
    second = ScriptedClient([stale_fix, reply(call("get_uptime")), reply(call("finish", **old_number)),
                             reply(call("finish", **_finish(evidence_ids=["t2"])))])
    outcome = _run(session, second, "and now the fan is loud", box=box)
    assert isinstance(outcome, Finished), outcome
    assert outcome.fix is None
    rejected = _responses(second.calls[1]["contents"][-1])[0].response
    assert rejected["status"] == "rejected" and "was not returned by get_top_processes" in rejected["reason"]
    number = _responses(second.calls[3]["contents"][-1])[0].response
    assert number["status"] == "rejected" and "37" in number["reason"]
    assert outcome.steps == ["propose_fix", "get_uptime"]
    assert len(second.calls[0]["contents"]) == 1  # a fresh history


def test_fallback_in_an_answer_turn_leaves_nothing_open() -> None:
    session = AgentSession("en")
    asked = _run(session, ScriptedClient([reply(call("get_health_summary")),
                                          reply(call("ask_user", question="Since when?"))]))
    assert isinstance(asked, Asked) and session._open_responses  # noqa: SLF001 - the question's response waits
    assert isinstance(_run(session, ScriptedClient([401]), "since yesterday"), Fallback)
    assert session._open_responses == [] and session.contents == [] and session.pending_question is None  # noqa: SLF001
    assert session.steps == [] and session.messages == []
    client = ScriptedClient([reply(call("finish", **_finish(category="no_issue_detected", evidence_ids=[])))])
    assert isinstance(_run(session, client, "still slow", rules=NOTHING), Finished)
    sent = client.calls[0]["contents"]
    assert len(sent) == 1 and _responses(sent[0]) == []  # no answer to a call the model no longer remembers


def test_fallback_keeps_the_previous_recap() -> None:
    session = AgentSession("en")
    _run(session, ScriptedClient([reply(call("finish", **_finish(category="no_issue_detected", evidence_ids=[])))]),
         rules=NOTHING)
    recap = session.recap
    assert recap and isinstance(_run(session, ScriptedClient([reply(call("get_uptime")), 401]), "again"), Fallback)
    assert session.recap == recap


# ---- fix wave 3: the work-call cap asks for finish instead of falling back -------------------------
NOT_RUN_REASON = "tool limit reached; call finish now with what you have"


def _three(*names: str) -> SimpleNamespace:
    return reply(*[call(n) for n in names])


def test_tool_cap_then_finish_is_accepted() -> None:
    client = ScriptedClient([
        _three("get_health_summary", "get_uptime", "run_rules"),
        _three("check_network", "get_startup_apps", "get_uptime"),
        _three("get_health_summary", "get_uptime", "check_network"),  # the 9th call is over the cap
        reply(call("finish", **_finish(category="no_issue_detected", evidence_ids=["t1"]))),
    ])
    steps: list[str] = []
    outcome = _run(AgentSession("en"), client, steps=steps, rules=NOTHING)
    assert isinstance(outcome, Finished), outcome
    assert len(steps) == MAX_TOOL_CALLS == 8 and steps[-1] == "get_uptime"
    answered = _responses(client.calls[3]["contents"][-1])
    assert len(answered) == 3  # every call is answered
    assert "id" in answered[1].response
    assert answered[2].response == {"status": "not run", "reason": NOT_RUN_REASON}
    configs = [c["config"].tool_config.function_calling_config for c in client.calls]
    assert [c.allowed_function_names for c in configs] == [None, None, None, ["finish"]]
    assert all(c.mode == types.FunctionCallingConfigMode.ANY for c in configs)


def test_tool_cap_then_finish_rejected_twice_falls_back() -> None:
    bad = _finish(summary="This is definitely the cause.")
    client = ScriptedClient([reply(*[call("get_uptime") for _ in range(9)]), reply(call("finish", **bad)),
                             reply(call("finish", **bad))])
    outcome = _run(AgentSession("en"), client)
    assert isinstance(outcome, Fallback) and "finish rejected twice" in outcome.reason
    assert all(c["config"].tool_config.function_calling_config.allowed_function_names == ["finish"]
               for c in client.calls[1:])


def test_tool_cap_on_the_last_model_call_falls_back() -> None:
    client = ScriptedClient([reply(call("get_uptime")), reply(*[call("get_uptime") for _ in range(8)])])
    outcome = _run(AgentSession("en"), client, max_model_calls=2)
    assert isinstance(outcome, Fallback) and outcome.reason == "stopped after 2 model calls"
    assert len(client.calls) == 2


def test_system_prompt_asks_for_relevant_checks_only() -> None:
    text = SYSTEM_PROMPT.lower()
    assert "only the checks relevant" in text and "usually 3-5 checks" in text
    assert "several function calls at once" in text


# ---- fix wave 4: a dropped connection is retried like a 503 ----------------------------------------
def _drop() -> Any:
    import httpx

    raise httpx.RemoteProtocolError(f"Server disconnected without sending a response. key={SECRET}")


def test_dropped_connection_is_retried_once() -> None:
    slept: list[float] = []
    client = ScriptedClient([_drop, reply(call("get_uptime"))])
    provider = GeminiProvider(load_settings({"GEMINI_API_KEY": SECRET, "GEMINI_MODEL": "main-model",
                                             "GEMINI_FALLBACK_MODEL": "lite-model",
                                             "GEMINI_AGENT_MODEL": "agent-model"}),
                              client_factory=lambda key: client, sleep=slept.append)
    response = provider.generate_with_tools([], types.GenerateContentConfig(), remaining=lambda: 30.0)
    assert response.candidates[0].content.parts[0].function_call.name == "get_uptime"
    assert [c["model"] for c in client.calls] == ["agent-model", "agent-model"] and slept == [2.0]
    assert provider.last_model == "agent-model"


def test_dropped_connection_on_both_models_is_a_friendly_error() -> None:
    from app.ai.base import AIProviderError

    client = ScriptedClient([_drop, _drop, _drop, _drop])
    provider = _provider(client)
    with pytest.raises(AIProviderError) as info:
        provider.generate_with_tools([], types.GenerateContentConfig(), remaining=lambda: 30.0)
    assert str(info.value) == "the connection to Gemini dropped; the connection to Gemini dropped"
    assert SECRET not in str(info.value) and "Server disconnected" not in str(info.value)
    assert [c["model"] for c in client.calls] == ["agent-model", "agent-model", "lite-model", "lite-model"]


def test_dropped_connection_in_a_turn_still_finishes() -> None:
    client = ScriptedClient([_drop, reply(call("finish", **_finish(category="no_issue_detected", evidence_ids=[])))])
    assert isinstance(_run(AgentSession("en"), client, rules=NOTHING), Finished)


def test_dropped_connection_retry_respects_the_deadline() -> None:
    from app.ai.base import AIProviderError

    left = {"s": 30.0}

    def drop_and_run_out() -> Any:
        left["s"] = 0.0  # the deadline passes while the request fails
        return _drop()

    client = ScriptedClient([drop_and_run_out])
    with pytest.raises(AIProviderError) as info:
        _provider(client).generate_with_tools([], types.GenerateContentConfig(), remaining=lambda: left["s"])
    assert "time limit" in str(info.value) and len(client.calls) == 1  # no retry after the deadline


def test_timed_out_request_is_not_retried() -> None:
    import httpx

    from app.ai.base import AIProviderError

    def timeout() -> Any:
        raise httpx.ReadTimeout("The read operation timed out")

    client = ScriptedClient([timeout, reply(call("get_uptime"))])
    with pytest.raises(AIProviderError):
        _provider(client).generate_with_tools([], types.GenerateContentConfig(), remaining=lambda: 30.0)
    assert len(client.calls) == 1  # unchanged: a request that already timed out is not repeated
