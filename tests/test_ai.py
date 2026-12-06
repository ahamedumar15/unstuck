"""AI providers: schema, validation, privacy, Gemini/Ollama clients and fallback — all mocked."""

from __future__ import annotations

import json
from types import SimpleNamespace

import httpx
import pytest

from app.ai.base import (
    AIAssessment,
    AIProviderError,
    AIValidationError,
    parse_assessment,
    response_json_schema,
    validate_assessment,
)
from app.ai.context import build_request
from app.ai.gemini import GeminiProvider
from app.ai.ollama import OllamaProvider
from app.ai.sanitize import redact_text
from app.config import load_settings
from app.diagnosis.schema import DiagnosisSource, IssueCategory
from tests.diag_helpers import evidence, proc
from tests.test_diagnosis import engine_for

SECRET = "AIza-test-secret-123456"


def memory_diagnosis(lang: str = "en"):  # noqa: ANN201
    ev = evidence(mem_pct=93, top_mem=[proc(4242, "chrome.exe", mb=4200)])
    return engine_for(ev).diagnose("My laptop is running out of memory. Email me at jo@corp.com", lang)


def good_answer(**overrides) -> dict:  # noqa: ANN003
    answer = {
        "issue_category": "high_memory",
        "supporting_evidence_ids": ["MEM1", "MEM2"],
        "recommended_action_id": "close_app",
        "likely_contributing_factor_en": "application A appears to be using a large share of memory",
        "explanation_en": "Memory use is 93% and application A is using 4200 MB. This likely slows things down.",
        "likely_contributing_factor_localized": "application A appears to be using a large share of memory",
        "explanation_localized": "Memory use is 93% and one app uses 4200 MB, which likely slows things down.",
        "ruled_out_localized": ["CPU use was normal."],
        "limitations_localized": [],
    }
    answer.update(overrides)
    return answer


# --- schema & validation --------------------------------------------------------------------------------


def test_valid_answer_passes_schema_and_validation() -> None:
    d = memory_diagnosis()
    request = build_request(d, "x", anonymize_processes=True)
    assessment = parse_assessment(json.dumps(good_answer()))
    assert validate_assessment(assessment, request) is assessment
    schema = response_json_schema()
    assert set(schema["required"]) == set(AIAssessment.model_fields)
    assert "insufficient_data" not in schema["properties"]["issue_category"]["enum"]


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        (dict(issue_category="network"), "not supported by the measured evidence"),
        (dict(issue_category="no_issue_detected"), "not supported"),
        (dict(recommended_action_id="format_disk"), "not allowed"),
        (dict(recommended_action_id="flush_dns"), "not allowed"),
        (dict(recommended_action_id="run_powershell"), "not allowed"),
        (dict(supporting_evidence_ids=["MEM1", "X99"]), "unknown evidence ids"),
        (dict(supporting_evidence_ids=[]), "no supporting evidence"),
        (dict(explanation_en="The root cause is definitely Chrome eating 93% memory."), "overclaims"),
        (dict(likely_contributing_factor_en="This is proven to be the problem"), "overclaims"),
        (dict(explanation_en="Chrome is the confirmed cause of the slowdown at 93% memory."), "overclaims"),
        # The fields the user actually sees are checked too, not only the English ones:
        (dict(explanation_localized="The root cause is definitely application A."), "overclaims.*explanation_localized"),
        (dict(likely_contributing_factor_localized="application A is undoubtedly the cause"),
         "overclaims.*likely_contributing_factor_localized"),
        (dict(ruled_out_localized=["The network is certainly not the reason."]), "overclaims.*ruled_out_localized"),
        (dict(limitations_localized=["This is proven by the readings."]), "overclaims.*limitations_localized"),
        (dict(explanation_localized="Memory is at 99% and 12 apps are running."), "numbers not in the evidence"),
    ],
)
def test_invalid_ai_answers_are_rejected(overrides: dict, reason: str) -> None:
    request = build_request(memory_diagnosis(), "x", anonymize_processes=True)
    with pytest.raises(AIValidationError, match=reason):
        validate_assessment(parse_assessment(json.dumps(good_answer(**overrides))), request)


def test_wrong_script_for_language_is_rejected() -> None:
    request = build_request(memory_diagnosis("ta"), "x", anonymize_processes=True)
    with pytest.raises(AIValidationError, match="not mostly written in Tamil"):
        validate_assessment(parse_assessment(json.dumps(good_answer())), request)
    ok = good_answer(explanation_localized="நினைவக பயன்பாடு 93% ஆக உள்ளது.",
                     likely_contributing_factor_localized="ஒரு பயன்பாடு அதிக நினைவகத்தைப் பயன்படுத்துகிறது")
    validate_assessment(parse_assessment(json.dumps(ok)), request)


@pytest.mark.parametrize("raw", ["not json", "{}", json.dumps({"issue_category": "bogus"}), "[1,2]"])
def test_malformed_answers_raise_provider_error(raw: str) -> None:
    with pytest.raises(AIProviderError):
        parse_assessment(raw)


def test_fenced_json_is_accepted() -> None:
    assert parse_assessment("```json\n" + json.dumps(good_answer()) + "\n```").issue_category is IssueCategory.HIGH_MEMORY


# --- privacy ---------------------------------------------------------------------------------------------


def test_request_is_sanitized_for_cloud() -> None:
    d = memory_diagnosis()
    payload = build_request(d, "Laptop slow. Mail jo@corp.com, file C:\\Users\\jo\\secret.docx, ip 10.1.2.3",
                            anonymize_processes=True).payload()
    for private in ("chrome.exe", "4242", "jo@corp.com", "C:\\Users", "secret.docx", "10.1.2.3"):
        assert private not in payload, private
    assert "application A" in payload
    shared = build_request(d, "x", anonymize_processes=False).payload()
    assert "chrome.exe" in shared and "4242" not in shared  # PIDs are never sent


def test_redaction() -> None:
    text = "Call +94 77 123 4567 or see https://x.io/a and \\\\srv\\share\\f, D:\\data\\x.txt"
    out = redact_text(text)
    assert "[number]" in out and "[link]" in out and "[network path]" in out and "[path]" in out
    assert "4567" not in out and "x.io" not in out
    assert len(redact_text("a" * 2000)) == 500


# --- Gemini (mocked SDK client) ------------------------------------------------------------------------


class FakeGeminiClient:
    def __init__(self, text: str | None = None, error: Exception | None = None) -> None:
        self.calls: list[dict] = []
        self._text, self._error = text, error
        self.models = self

    def generate_content(self, *, model, contents, config):  # noqa: ANN001, ANN201
        self.calls.append({"model": model, "contents": contents, "config": config})
        if self._error:
            raise self._error
        return SimpleNamespace(text=self._text)


def _gemini_settings():  # noqa: ANN202
    return load_settings({"GEMINI_API_KEY": SECRET, "GEMINI_MODEL": "gemini-test"})


def test_gemini_structured_request() -> None:
    client = FakeGeminiClient(json.dumps(good_answer()))
    provider = GeminiProvider(_gemini_settings(), client_factory=lambda key: client)
    request = build_request(memory_diagnosis(), "slow", anonymize_processes=True)
    assessment = provider.assess(request)
    assert assessment.issue_category is IssueCategory.HIGH_MEMORY
    call = client.calls[0]
    assert call["model"] == "gemini-test"
    assert call["config"].response_mime_type == "application/json"
    assert call["config"].response_json_schema == response_json_schema()
    assert "root cause" in call["config"].system_instruction  # instructed not to claim it
    assert "chrome.exe" not in call["contents"] and SECRET not in call["contents"]


def test_gemini_errors_never_leak_the_key() -> None:
    client = FakeGeminiClient(error=RuntimeError(f"401 invalid key {SECRET}"))
    provider = GeminiProvider(_gemini_settings(), client_factory=lambda key: client)
    with pytest.raises(AIProviderError) as info:
        provider.assess(build_request(memory_diagnosis(), "x", anonymize_processes=True))
    assert SECRET not in str(info.value) and str(info.value) == "the API key was rejected"
    weird = FakeGeminiClient(error=RuntimeError(f"socket closed while sending key {SECRET}"))
    with pytest.raises(AIProviderError) as info:
        GeminiProvider(_gemini_settings(), client_factory=lambda key: weird).assess(
            build_request(memory_diagnosis(), "x", anonymize_processes=True))
    assert SECRET not in str(info.value) and "***" in str(info.value)  # unclassified errors are masked


def test_gemini_requires_a_key() -> None:
    with pytest.raises(AIProviderError):
        GeminiProvider(load_settings({}))


# --- Ollama (mocked HTTP) ----------------------------------------------------------------------------------


def _ollama(handler) -> OllamaProvider:  # noqa: ANN001
    settings = load_settings({"OLLAMA_ENABLED": "true", "OLLAMA_MODEL": "gemma3:1b"})
    return OllamaProvider(settings, client_factory=lambda: httpx.Client(transport=httpx.MockTransport(handler)))


def test_ollama_structured_chat() -> None:
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        seen["url"] = str(request.url)
        return httpx.Response(200, json={"message": {"content": json.dumps(good_answer())}})

    assessment = _ollama(handler).assess(build_request(memory_diagnosis(), "x", anonymize_processes=False))
    assert assessment.recommended_action_id == "close_app"
    assert seen["url"].endswith("/api/chat") and seen["model"] == "gemma3:1b" and seen["stream"] is False
    assert seen["format"] == response_json_schema()


@pytest.mark.parametrize("failure", ["refused", "http500", "empty"])
def test_ollama_failures_are_provider_errors(failure: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if failure == "refused":
            raise httpx.ConnectError("refused", request=request)
        if failure == "http500":
            return httpx.Response(500)
        return httpx.Response(200, json={"message": {"content": ""}})

    with pytest.raises(AIProviderError):
        _ollama(handler).assess(build_request(memory_diagnosis(), "x", anonymize_processes=False))


# --- engine fallback chain ------------------------------------------------------------------------------


class StubProvider:
    def __init__(self, name: str, answer: dict | None = None, error: Exception | None = None, cloud: bool = True):
        self.name, self._answer, self._error, self.is_cloud = name, answer, error, cloud
        self.requests = []

    def assess(self, request):  # noqa: ANN001, ANN201
        self.requests.append(request)
        if self._error:
            raise self._error
        return AIAssessment.model_validate(self._answer)


def _refine(*providers):  # noqa: ANN002, ANN202
    ev = evidence(mem_pct=93, top_mem=[proc(4242, "chrome.exe", mb=4200)])
    eng = engine_for(ev, providers=lambda s: list(providers))
    rules = eng.diagnose("running out of memory")
    return rules, eng.refine(rules, "running out of memory")


def test_valid_ai_explanation_is_merged_but_facts_stay_rule_based() -> None:
    rules, refined = _refine(StubProvider("gemini", good_answer()))
    assert refined.source is DiagnosisSource.GEMINI
    assert refined.explanation.startswith("Memory use is 93% and one app uses 4200 MB")
    assert (refined.confidence, refined.severity, refined.confidence_basis) == (
        rules.confidence, rules.severity, rules.confidence_basis)  # never from the model
    assert refined.recommended_action_id == "close_app" and refined.action_params == rules.action_params
    assert refined.evidence[0].id in {"MEM1", "MEM2"}
    assert "rules" in refined.ai_notes[-1]


def test_gemini_failure_falls_back_to_ollama_then_rules() -> None:
    gemini = StubProvider("gemini", error=AIProviderError("quota exceeded"))
    ollama = StubProvider("ollama", good_answer(), cloud=False)
    _, refined = _refine(gemini, ollama)
    assert refined.source is DiagnosisSource.OLLAMA and "gemini failed" in refined.ai_notes[0]
    assert "chrome.exe" in ollama.requests[0].payload()  # local provider may see names

    _, refined = _refine(StubProvider("gemini", good_answer(recommended_action_id="format_disk")),
                         StubProvider("ollama", error=AIProviderError("not running")))
    assert refined.source is DiagnosisSource.RULES
    assert any("gemini rejected" in n for n in refined.ai_notes)
    assert any("ollama failed" in n for n in refined.ai_notes)
    assert any("AI analysis was not available" in x for x in refined.limitations)


def test_ai_choosing_ticket_instead_of_rule_action_is_allowed() -> None:
    _, refined = _refine(StubProvider("gemini", good_answer(recommended_action_id="create_it_ticket")))
    assert refined.recommended_action_id == "create_it_ticket" and refined.action_params == {}


def test_offline_mode_uses_no_providers() -> None:
    from app.diagnosis.engine import default_providers

    offline = load_settings({"GEMINI_API_KEY": SECRET, "OLLAMA_ENABLED": "true", "UNSTUCK_OFFLINE_MODE": "true"})
    assert default_providers(offline) == []
    rules_only = load_settings({"GEMINI_API_KEY": SECRET, "UNSTUCK_AI_PROVIDER": "rules"})
    assert default_providers(rules_only) == []
    auto = load_settings({"GEMINI_API_KEY": SECRET, "OLLAMA_ENABLED": "true"})
    assert [p.name for p in default_providers(auto)] == ["gemini", "ollama"]
    only_ollama = load_settings({"GEMINI_API_KEY": SECRET, "OLLAMA_ENABLED": "true", "UNSTUCK_AI_PROVIDER": "ollama"})
    assert [p.name for p in default_providers(only_ollama)] == ["ollama"]


def test_gemini_ping() -> None:
    client = FakeGeminiClient('{"ok": true}')
    assert GeminiProvider(_gemini_settings(), client_factory=lambda key: client).ping() == "gemini-test"
    assert "Reply with" in client.calls[0]["contents"]  # no laptop data in the ping
    bad = FakeGeminiClient(error=RuntimeError(f"bad key {SECRET}"))
    with pytest.raises(AIProviderError) as info:
        GeminiProvider(_gemini_settings(), client_factory=lambda key: bad).ping()
    assert SECRET not in str(info.value)


# --- Gemini retry / fallback model --------------------------------------------------------------------


class _ApiError(Exception):
    def __init__(self, code: int) -> None:
        super().__init__(f"{code} error from API with key {SECRET}")
        self.code = code


class ScriptedClient:
    """Each generate_content call pops the next outcome: an int (HTTP error code) or a str (text)."""

    def __init__(self, outcomes: list) -> None:
        self.outcomes, self.models_called = list(outcomes), []
        self.models = self

    def generate_content(self, *, model, contents, config):  # noqa: ANN001, ANN201
        self.models_called.append(model)
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, int):
            raise _ApiError(outcome)
        return SimpleNamespace(text=outcome)


def _scripted(outcomes: list, **env):  # noqa: ANN003, ANN202
    client, sleeps = ScriptedClient(outcomes), []
    settings = load_settings({"GEMINI_API_KEY": SECRET, "GEMINI_MODEL": "main-model",
                              "GEMINI_FALLBACK_MODEL": "lite-model", **env})
    return GeminiProvider(settings, client_factory=lambda key: client, sleep=sleeps.append), client, sleeps


def _request():  # noqa: ANN202
    return build_request(memory_diagnosis(), "x", anonymize_processes=True)


def test_overloaded_model_is_retried_once() -> None:
    provider, client, sleeps = _scripted([503, json.dumps(good_answer())])
    assert provider.assess(_request()).issue_category is IssueCategory.HIGH_MEMORY
    assert client.models_called == ["main-model", "main-model"] and len(sleeps) == 1
    assert provider.last_model == "main-model"


@pytest.mark.parametrize("failures", [[404], [503, 503], [504, 504], [429]])
def test_unavailable_model_falls_back_to_lite_model(failures: list) -> None:
    provider, client, _ = _scripted([*failures, json.dumps(good_answer())])
    provider.assess(_request())
    assert client.models_called[-1] == "lite-model" and provider.last_model == "lite-model"


def test_key_problems_do_not_retry_or_fall_back() -> None:
    provider, client, sleeps = _scripted([401])
    with pytest.raises(AIProviderError, match="API key was rejected"):
        provider.assess(_request())
    assert client.models_called == ["main-model"] and sleeps == []


def test_everything_failing_gives_a_short_readable_reason_without_the_key() -> None:
    provider, client, _ = _scripted([404, 503, 503])
    with pytest.raises(AIProviderError) as info:
        provider.assess(_request())
    message = str(info.value)
    assert message == "model main-model is not available to this key; Gemini (lite-model) is overloaded right now"
    assert SECRET not in message


def test_fallback_can_be_disabled() -> None:
    provider, client, _ = _scripted([404], GEMINI_FALLBACK_MODEL="")
    with pytest.raises(AIProviderError):
        provider.assess(_request())
    assert client.models_called == ["main-model"]


def test_default_models() -> None:
    s = load_settings({})
    assert s.gemini_model == "gemini-3.5-flash-lite" and s.gemini_fallback_model == "gemini-3.8-flash"


def test_merged_note_names_the_model_that_answered() -> None:
    from app.diagnosis.schema import DiagnosisSource

    provider, _, _ = _scripted([404, json.dumps(good_answer())])
    ev = evidence(mem_pct=93, top_mem=[proc(4242, "chrome.exe", mb=4200)])
    eng = engine_for(ev, providers=lambda s: [provider])
    refined = eng.refine(eng.diagnose("memory"), "memory")
    assert refined.source is DiagnosisSource.GEMINI and "gemini (lite-model)" in refined.ai_notes[-1]


# --- user-facing text: real app names, and really in the requested language --------------------------


def test_aliases_are_replaced_with_real_names_locally() -> None:
    answer = good_answer(likely_contributing_factor_localized="Application A appears to use most of the memory",
                         explanation_localized="Memory use is 93% and application A is using 4200 MB.")
    _, refined = _refine(StubProvider("gemini", answer))
    assert refined.likely_contributing_factor == "chrome.exe appears to use most of the memory"
    assert "chrome.exe is using 4200 MB" in refined.explanation and "application A" not in refined.explanation


def test_half_english_tamil_answer_is_rejected() -> None:
    request = build_request(memory_diagnosis("ta"), "x", anonymize_processes=True)
    # Shape of a real Gemini reply that mixed English into the Tamil fields.
    mixed = good_answer(
        likely_contributing_factor_localized="application A processors use அதிகமாக்குகிறது",
        explanation_localized="Memory use 93% ஆக இருந்தது, peak usage high. High memory, low disk space, "
                              "and network issues were checked.")
    with pytest.raises(AIValidationError, match="not mostly written in Tamil"):
        validate_assessment(parse_assessment(json.dumps(mixed)), request)


def test_mostly_tamil_answer_with_names_and_units_is_accepted() -> None:
    request = build_request(memory_diagnosis("ta"), "x", anonymize_processes=True)
    good = good_answer(
        likely_contributing_factor_localized="application A அதிக நினைவகத்தைப் பயன்படுத்துகிறது",
        explanation_localized="நினைவக பயன்பாடு 93% ஆக உள்ளது; application A 4200 MB பயன்படுத்துகிறது. "
                              "இது லேப்டாப்பை மெதுவாக்கலாம்.")
    validate_assessment(parse_assessment(json.dumps(good)), request)
