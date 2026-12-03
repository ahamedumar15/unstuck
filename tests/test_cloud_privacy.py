"""Process-name privacy on every cloud-AI path: the shared protection (``alias_names`` / ``neutral_names``), the
Gemini wording of a red alert's rules card, AI ticket summaries and Voice mode speech. While sharing is off, no
real app name may leave the laptop; if a name can't be aliased safely, a numbers-only / neutral text is sent."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import pytest

import app.ai.sanitize as sanitize
from app.ai.context import PROBLEM_WITHHELD, build_request
from app.ai.gemini import GeminiProvider
from app.ai.sanitize import SubjectAliaser, alias_names, leaks_names, name_parts, neutral_names
from app.core.models import ProcessInfo
from app.core.orchestrator import AppContext
from app.core.red_alert import RedKind
from app.i18n import t
from app.tickets.ai_writer import WITHHELD, _payload, write_summary
from app.tickets.models import ActionAttempt, EvidenceItem, TicketFacts
from tests.test_agent_loop import _ApiError
from tests.test_ai import memory_diagnosis
from tests.test_shell import (  # noqa: F401 - fixtures used by name
    MAXED,
    Feed,
    alerts,
    feed,
    make_shell,
    prepared_for,
    quits,
    run,
)

SCRIPT_LABEL = "python.exe (leaky.py)"
ALERT_TEXT = "CPU usage is very high. The CPU is at 97%. python.exe (leaky.py) is using the most."


class Boom(Exception):
    pass


def _explode(*args: Any, **kwargs: Any) -> str:
    raise Boom("aliasing failed")


# ---------------------------------------------------------------- the shared protection
def test_name_parts_cover_label_bare_name_and_script() -> None:
    assert name_parts(SCRIPT_LABEL) == [SCRIPT_LABEL, "python.exe", "leaky.py"]
    assert name_parts("Teams.exe") == ["Teams.exe"]


def test_alias_names_replaces_every_part_with_one_alias() -> None:
    aliaser = SubjectAliaser(enabled=True)
    text = alias_names(f"{ALERT_TEXT} Close python.exe. LEAKY.PY too.", [SCRIPT_LABEL], aliaser, fallback="numbers")
    assert text == ("CPU usage is very high. The CPU is at 97%. application A is using the most. "
                    "Close application A. application A too.")
    assert aliaser.reverse == {"application A": SCRIPT_LABEL}


def test_alias_names_reuses_the_aliases_already_given() -> None:
    aliaser = SubjectAliaser(enabled=True)
    aliaser("chrome.exe")  # e.g. a fact aliased first
    aliaser(SCRIPT_LABEL)
    assert alias_names(ALERT_TEXT, [SCRIPT_LABEL], aliaser, fallback="n").endswith("application B is using the most.")


def test_unknown_exe_names_in_typed_text_are_aliased() -> None:
    aliaser = SubjectAliaser(enabled=True)
    text = alias_names("Teams.exe freezes and node.exe (build.js) too, since Monday", [], aliaser, fallback="n")
    assert text == "application A freezes and application B too, since Monday"
    assert aliaser.reverse == {"application A": "Teams.exe", "application B": "node.exe (build.js)"}


def test_a_label_is_replaced_whole_when_only_its_bare_name_is_known() -> None:
    # Found by the canary test: the facts knew only "python.exe", the alert text named "python.exe (leaky.py)";
    # replacing the bare name first left the script name behind.
    aliaser = SubjectAliaser(enabled=True)
    text = alias_names(ALERT_TEXT + " Close python.exe.", ["python.exe"], aliaser, fallback="n")
    assert "leaky" not in text and text.endswith("application A is using the most. Close application A.")
    assert aliaser.reverse == {"application A": "python.exe"}  # one app, one alias


def test_known_names_without_exe_are_aliased() -> None:  # e.g. a startup app
    assert alias_names("Spotify opens at start; spotify is slow", ["Spotify"], SubjectAliaser(enabled=True),
                       fallback="n") == "application A opens at start; application A is slow"


def test_sharing_allowed_leaves_the_text_unchanged() -> None:
    assert alias_names(ALERT_TEXT, [SCRIPT_LABEL], SubjectAliaser(enabled=False), fallback="n") == ALERT_TEXT


def test_alias_failure_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sanitize, "_substitute", _explode)
    assert alias_names(ALERT_TEXT, [SCRIPT_LABEL], SubjectAliaser(enabled=True), fallback="numbers") == "numbers"


class LeakyAliaser(SubjectAliaser):
    def __call__(self, name: str | None) -> str:
        return "leaky.py helper"  # an "alias" that still contains part of the real name


def test_a_remaining_name_part_fails_closed() -> None:
    assert alias_names(ALERT_TEXT, [SCRIPT_LABEL], LeakyAliaser(enabled=True), fallback="numbers") == "numbers"
    assert leaks_names("application A is busy", [SCRIPT_LABEL]) is False
    assert leaks_names("Teams.exe is busy", []) is True


def test_neutral_names_for_speech(monkeypatch: pytest.MonkeyPatch) -> None:
    spoken = neutral_names("Close python.exe. python.exe (leaky.py) is busy.", [SCRIPT_LABEL], "the app")
    assert spoken == "Close the app. the app is busy."
    monkeypatch.setattr(sanitize, "_substitute", _explode)
    assert neutral_names("Close python.exe.", [SCRIPT_LABEL], "the app") is None


# ---------------------------------------------------------------- the Gemini wording request (build_request)
def test_wording_request_aliases_the_alert_names_like_the_facts() -> None:
    d = memory_diagnosis()  # its facts name chrome.exe
    request = build_request(d, ALERT_TEXT + " chrome.exe is open too.", anonymize_processes=True,
                            names=[SCRIPT_LABEL], fallback="numbers only")
    payload = request.payload()
    for private in ("python.exe", "leaky.py", "chrome.exe"):
        assert private not in payload, private
    assert request.aliases["application A"] == "chrome.exe"  # the facts keep their letters...
    assert "application A is open too" in request.problem  # ...and the problem uses the same alias
    assert request.aliases["application B"] == SCRIPT_LABEL  # restored locally from the request's aliases


def test_wording_request_aliases_names_typed_by_the_user() -> None:
    request = build_request(memory_diagnosis(), "chrome.exe and Teams.exe freeze", anonymize_processes=True)
    assert request.problem == "application A and application B freeze"


def test_wording_request_falls_back_to_numbers(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sanitize, "_substitute", _explode)
    alert = build_request(memory_diagnosis(), ALERT_TEXT, anonymize_processes=True, names=[SCRIPT_LABEL],
                          fallback="CPU usage is very high. The CPU is at 97%.")
    assert alert.problem == "CPU usage is very high. The CPU is at 97%."
    typed = build_request(memory_diagnosis(), "Teams.exe freezes", anonymize_processes=True)
    assert typed.problem == PROBLEM_WITHHELD


def test_wording_request_keeps_names_when_sharing_is_allowed() -> None:
    request = build_request(memory_diagnosis(), ALERT_TEXT, anonymize_processes=False, names=[SCRIPT_LABEL])
    assert SCRIPT_LABEL in request.problem


# ---------------------------------------------------------------- AI ticket summaries
def _alert_ticket() -> TicketFacts:
    return TicketFacts(
        ticket_id="T-1", created_at=datetime(2026, 12, 3, tzinfo=UTC), session_id="s1", problem=ALERT_TEXT,
        category="high_cpu", severity="high", factor="python.exe (leaky.py) is using a large share of CPU",
        evidence=[EvidenceItem(kind="observed", text="python.exe (leaky.py) used 96% of the CPU.",
                               subject=SCRIPT_LABEL)],
        attempts=[ActionAttempt(action_id="close_app", title="Close python.exe", decision="approved",
                                verification="CPU stayed at 95% after closing python.exe.")],
    )


def test_ticket_payload_aliases_the_description_and_bare_names() -> None:
    payload = json.dumps(_payload(_alert_ticket(), SubjectAliaser(enabled=True)))
    for private in ("python.exe", "leaky.py"):
        assert private not in payload, private
    data = json.loads(payload)
    assert data["user_description"].endswith("application A is using the most.")
    assert data["actions"][0]["title"] == "Close application A"


def test_ticket_payload_falls_back_when_aliasing_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sanitize, "_substitute", _explode)
    data = _payload(_alert_ticket(), SubjectAliaser(enabled=True))
    assert data["user_description"] == "High CPU use."  # the category only
    assert data["likely_contributing_factor"] == WITHHELD and "python" not in json.dumps(data)


class StubWriter:
    last_model = "gemini-test"

    def __init__(self) -> None:
        self.prompts: list[str] = []

    def generate_json(self, prompt: str, schema: dict, system: str, max_tokens: int = 1024) -> str:
        self.prompts.append(prompt)
        return json.dumps({"summary": "The user reported that application A kept the CPU busy. Closing it did "
                                      "not bring the measured CPU use down, so IT should look at it."})


def test_ticket_summary_sends_no_names_and_restores_them(ctx: AppContext) -> None:
    from pydantic import SecretStr

    settings = ctx.settings.model_copy(update={"offline_mode": False, "gemini_api_key": SecretStr("k" * 39)})
    stub = StubWriter()
    summary, _ = write_summary(_alert_ticket(), settings, provider_factory=lambda s: stub)
    assert "python.exe" not in stub.prompts[0] and "leaky.py" not in stub.prompts[0]
    assert SCRIPT_LABEL in summary  # restored on this laptop
    shared = settings.model_copy(update={"share_process_names_with_cloud_ai": True})
    write_summary(_alert_ticket(), shared, provider_factory=lambda s: stub)
    assert SCRIPT_LABEL in stub.prompts[1]


# ---------------------------------------------------------------- the whole flow, at the transport boundary
CANARY_EXE, CANARY_SCRIPT = "Zq7Canary.exe", "zq7_canary.py"


class RecordingGemini:
    """Stands in for the google-genai client: records everything sent to Gemini, then refuses it."""

    def __init__(self) -> None:
        self.sent: list[str] = []
        self.models = self

    def generate_content(self, *, model: str, contents: Any, config: Any) -> Any:
        self.sent.append(str(contents))
        raise _ApiError(400)


@pytest.fixture
def env(env: dict[str, str]) -> dict[str, str]:
    """Gemini is available (a key, online); the background agent is off, so the rules prepare the card."""
    return {**env, "UNSTUCK_OFFLINE_MODE": "false", "GEMINI_API_KEY": "AIzaSy-privacy-test-key",
            "UNSTUCK_NETWORK_CHECKS": "false", "UNSTUCK_BACKGROUND_AGENT": "false"}


@pytest.fixture
def gemini(ctx: AppContext, monkeypatch: pytest.MonkeyPatch) -> RecordingGemini:
    def no_network(key: str) -> Any:
        raise AssertionError("a test tried to reach Gemini")

    monkeypatch.setattr("app.ai.gemini._default_client", no_network)
    recorder = RecordingGemini()

    def provider(settings: Any) -> GeminiProvider:
        return GeminiProvider(settings, client_factory=lambda key: recorder, sleep=lambda s: None)

    ctx.engine._providers = lambda settings: [provider(settings)]  # noqa: SLF001 - the wording request
    ctx.tickets._provider_factory = provider  # noqa: SLF001 - the ticket summary
    return recorder


def _canary_flow(qtbot, alerts, feed: Feed, ctx: AppContext, fake_backend,  # noqa: ANN001
                 gemini: RecordingGemini) -> list[str]:
    """A red alert names the canary script; the chat opens in Voice mode (the rules card is worded by Gemini and
    read aloud by Gemini Live); a ticket is made and summarised by Gemini. Returns what Live was asked to say."""
    fake_backend.procs[0] = fake_backend.procs[0].__class__(pid=10, name=CANARY_EXE, cpu_percent=400.0,
                                                            rss_bytes=900 * 1024**2, memory_percent=5.5)
    fake_backend.cpu = 96.0
    for _ in range(10):  # monitoring has measured it, so the offline rules see the busy app
        ctx.monitoring.tick()
    reading = MAXED.model_copy(update={"top_processes": [
        ProcessInfo(pid=10, name=CANARY_EXE, detail=CANARY_SCRIPT, cpu_percent=96.0, memory_mb=900.0)]})
    said: list[str] = []
    chat = alerts.popup.assistant
    chat.voice.live_say = lambda text: said.append(text) or True  # Voice mode is open: Gemini Live speaks
    run(alerts, feed, reading, 12)
    prepared = prepared_for(alerts, qtbot, RedKind.CPU)
    assert CANARY_SCRIPT in prepared.problem_text  # the alert really names the app
    alerts.launcher.clicked.emit()  # open the chat: the rules card, worded by Gemini
    qtbot.waitUntil(lambda: bool(gemini.sent), timeout=8000)
    ticket = ctx.tickets.create_for_session(prepared.session_id)
    before = len(gemini.sent)
    try:
        ctx.tickets.improve_with_ai(ticket)
    except Exception:  # noqa: BLE001 - the recording client refuses every call; only what was sent matters
        pass
    assert len(gemini.sent) > before  # the ticket summary request went out too
    return said


def test_no_real_app_name_reaches_any_cloud_ai_while_sharing_is_off(qtbot, alerts, feed: Feed, ctx: AppContext,
                                                                    fake_backend, gemini: RecordingGemini) -> None:
    assert ctx.settings.share_process_names_with_cloud_ai is False
    said = _canary_flow(qtbot, alerts, feed, ctx, fake_backend, gemini)
    for text in [*gemini.sent, *said]:
        assert "zq7" not in text.lower(), text
    assert any("application A" in text for text in gemini.sent)
    assert said and any(t("voice.app_phrase", "en") in text for text in said)


def test_the_canary_is_sent_when_sharing_is_allowed(qtbot, alerts, feed: Feed, ctx: AppContext, fake_backend,
                                                    gemini: RecordingGemini) -> None:
    # Proves the recorder would see a leak: with sharing allowed, the real names go out.
    ctx.settings = ctx.settings.model_copy(update={"share_process_names_with_cloud_ai": True})
    said = _canary_flow(qtbot, alerts, feed, ctx, fake_backend, gemini)
    assert any(CANARY_SCRIPT in text for text in gemini.sent)
    assert any(CANARY_EXE in text for text in said)


# ---------------------------------------------------------------- Voice mode speech
@pytest.mark.parametrize("lang", ["en", "si", "ta"])
def test_voice_replaces_app_names_in_every_language(alerts, lang: str) -> None:
    voice = alerts.popup.assistant.voice
    text = f"Close python.exe. {SCRIPT_LABEL} is busy."
    spoken = voice.live_text(text, lang, [SCRIPT_LABEL])
    phrase = t("voice.app_phrase", lang)
    assert spoken == f"Close {phrase}. {phrase} is busy."


def test_voice_keeps_names_when_sharing_is_allowed(alerts, ctx: AppContext) -> None:
    ctx.settings = ctx.settings.model_copy(update={"share_process_names_with_cloud_ai": True})
    assert alerts.popup.assistant.voice.live_text("Close python.exe.", "en", [SCRIPT_LABEL]) == "Close python.exe."


def test_voice_says_nothing_if_names_cannot_be_hidden(alerts, monkeypatch: pytest.MonkeyPatch) -> None:
    voice = alerts.popup.assistant.voice
    said: list[str] = []
    voice.live_say = lambda text: said.append(text) or True
    monkeypatch.setattr(sanitize, "_substitute", _explode)
    voice.speak("Close python.exe.", "en", [SCRIPT_LABEL])
    assert said == []  # the reply stays on screen only


# ---------------------------------------------------------------- the agent chat: the user's own words
def _first_message(box: Any, message: str) -> str:
    from app.agent.loop import AgentSession
    from tests.test_agent_loop import ScriptedClient, _run

    client = ScriptedClient([400, 400])  # Gemini refuses: only what was sent matters
    _run(AgentSession("en"), client, message, box=box)
    return str(client.calls[0]["contents"])


def test_agent_chat_aliases_names_the_user_types() -> None:
    from tests.test_agent_validate import _box

    box = _box(listed=False)  # monitoring sees Teams.exe and python.exe (leaky.py), among others
    sent = _first_message(box, "Teams.exe and leaky.py are slow, and Zoom.exe crashed")
    for private in ("Teams", "leaky", "Zoom"):
        assert private not in sent, private
    assert "application A and application B are slow, and application C crashed" in sent
    # The tools will use the same aliases for the same apps later in this conversation.
    assert box.aliaser.reverse == {"application A": "Teams.exe", "application B": SCRIPT_LABEL,
                                   "application C": "Zoom.exe"}


def test_agent_chat_keeps_typed_names_when_sharing_is_allowed() -> None:
    from tests.test_agent_validate import _box

    assert "Teams.exe is slow" in _first_message(_box(alias=False, listed=False), "Teams.exe is slow")


def test_agent_chat_withholds_a_message_that_cannot_be_aliased(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.agent.loop import MESSAGE_WITHHELD
    from tests.test_agent_validate import _box

    monkeypatch.setattr(sanitize, "_substitute", _explode)
    sent = _first_message(_box(listed=False), "Teams.exe is slow")
    assert "Teams" not in sent and MESSAGE_WITHHELD in sent


# ---------------------------------------------------------------- review follow-ups
MULTI = "GitHub Desktop.exe"  # a real kind of Windows process name: words with spaces
SI_TEXT = "Spotifyට මතකය"  # a Sinhala suffix written straight after the name
TA_TEXT = "Spotifyஐ மூடு"  # a Tamil suffix written straight after the name


def test_known_multi_word_names_are_replaced_whole() -> None:  # review bug 1
    aliaser = SubjectAliaser(enabled=True)
    text = alias_names(f"{MULTI} is using the most. Close {MULTI}. Steam Client WebHelper.exe (x.py) too.",
                       [MULTI, "Steam Client WebHelper.exe (x.py)"], aliaser, fallback="n")
    assert text == "application A is using the most. Close application A. application B too."
    for word in ("GitHub", "Desktop", "Steam", "Client", "WebHelper"):
        assert word not in text, word


def test_ticket_payload_hides_multi_word_names() -> None:  # review bug 1, in a cloud request
    facts = _alert_ticket().model_copy(update={
        "problem": f"{MULTI} keeps freezing", "factor": f"{MULTI} is using a large share of CPU",
        "evidence": [EvidenceItem(kind="observed", text=f"{MULTI} used 96% of the CPU.", subject=MULTI)],
        "attempts": [ActionAttempt(action_id="close_app", title=f"Close {MULTI}", decision="approved")]})
    payload = json.dumps(_payload(facts, SubjectAliaser(enabled=True)))
    assert "GitHub" not in payload and "Desktop" not in payload
    assert "Close application A" in payload


def test_voice_hides_multi_word_names(alerts) -> None:  # review bug 1, in speech
    phrase = t("voice.app_phrase", "en")
    assert alerts.popup.assistant.voice.live_text(f"Close {MULTI}.", "en", [MULTI]) == f"Close {phrase}."


@pytest.mark.parametrize(("lang", "text"), [("si", SI_TEXT), ("ta", TA_TEXT)])
def test_sinhala_and_tamil_suffixes_cannot_hide_a_name(alerts, lang: str, text: str) -> None:  # review bug 2
    # Gemini may write a suffix straight after "application A"; de-aliased, that is "Spotify" + the suffix.
    assert leaks_names(text, ["Spotify"]) is True
    assert "Spotify" not in alias_names(text, ["Spotify"], SubjectAliaser(enabled=True), fallback="n")
    spoken = alerts.popup.assistant.voice.live_text(text, lang, ["Spotify"])
    assert spoken is not None and "Spotify" not in spoken and spoken.startswith(t("voice.app_phrase", lang))


def test_known_app_names_skip_windows_pseudo_processes() -> None:  # review bug 3
    from tests.test_agent_validate import _box

    box = _box(listed=False, extra=(ProcessInfo(pid=4, name="System", cpu_percent=60.0, memory_mb=1.0),))
    box.aliaser("Spotify")  # a startup app the agent already reported
    names = box.known_app_names()
    assert "System" not in names and "Spotify" in names and "Teams.exe" in names
    sent = _first_message(box, "my system is slow and Spotify starts with Windows")
    assert "my system is slow" in sent and "Spotify" not in sent and "application A starts with Windows" in sent


def test_agent_card_speech_hides_names_behind_the_agents_aliases(alerts, ctx: AppContext) -> None:
    # A startup app (no ".exe": only the agent's own aliases know it) named in the agent's summary.
    from app.agent.compose import compose
    from app.core.red_alert import RedProblem
    from app.ui.prepared_alert import PreparedAlert
    from tests.test_agent_compose import _finish, _finished, _rules
    from tests.test_agent_validate import _cpu

    diagnosis = compose(_rules(_cpu()), _finished(_finish(summary="application B starts with Windows.")),
                        model_label="Gemini agent (test)", aliases={"application B": "Spotify"})
    assert diagnosis.agent_summary == "Spotify starts with Windows." and diagnosis.agent_app_names == ["Spotify"]
    problem = RedProblem(RedKind.CPU, "CPU usage is very high", "The CPU is at 96%.", measurement="The CPU is at 96%.")
    chat = alerts.popup.assistant
    said: list[str] = []
    chat.voice.live_say = lambda text: said.append(text) or True  # Voice mode is open
    chat.present_prepared(PreparedAlert(problem, diagnosis, None, None))
    assert said == [f"{t('voice.app_phrase', 'en')} starts with Windows."]


def test_agent_card_speech_hides_the_alerts_busiest_app_missing_from_the_aliases(alerts, ctx: AppContext) -> None:
    # PR #5 review: the background-agent card passes the alert's busiest app to speech too, so it is hidden from
    # Gemini Live even if the agent's alias list lacks it (here: none at all) and the summary uses its bare name.
    from app.agent.compose import compose
    from app.core.red_alert import RedProblem
    from app.ui.prepared_alert import PreparedAlert
    from tests.test_agent_compose import _finish, _finished, _rules
    from tests.test_agent_validate import _cpu

    busiest = "Zq7Busy.exe"
    diagnosis = compose(_rules(_cpu()), _finished(_finish(summary="Zq7Busy is keeping the processor busy.")),
                        model_label="Gemini agent (test)", aliases={})
    assert diagnosis.agent_app_names == [] and "Zq7Busy" in (diagnosis.agent_summary or "")
    problem = RedProblem(RedKind.CPU, "CPU usage is very high", f"The CPU is at 96%. {busiest} is using the most.",
                         subject=busiest, measurement="The CPU is at 96%.")
    chat = alerts.popup.assistant
    said: list[str] = []
    chat.voice.live_say = lambda text: said.append(text) or True  # Voice mode is open
    chat.present_prepared(PreparedAlert(problem, diagnosis, None, None))
    assert said == [f"{t('voice.app_phrase', 'en')} is keeping the processor busy."]
    assert all("zq7" not in text.lower() for text in said)


def test_rules_wording_of_a_typed_message_sends_no_names(qtbot, alerts, ctx: AppContext, fake_backend,
                                                        gemini: RecordingGemini) -> None:
    # The agent is off: the rules diagnose the typed message and Gemini words the card (refine).
    ctx.settings = ctx.settings.with_preferences({"agent_enabled": False})
    fake_backend.procs[0] = fake_backend.procs[0].__class__(pid=10, name=CANARY_EXE, cpu_percent=400.0,
                                                            rss_bytes=900 * 1024**2, memory_percent=5.5)
    fake_backend.cpu = 96.0
    for _ in range(10):
        ctx.monitoring.tick()
    alerts.popup.assistant.send(f"My laptop is very slow and {CANARY_EXE} ({CANARY_SCRIPT}) keeps freezing")
    qtbot.waitUntil(lambda: bool(gemini.sent), timeout=8000)
    assert all("zq7" not in text.lower() for text in gemini.sent)
    assert any("application A" in text for text in gemini.sent)


class LocalModel:
    """A local model (Ollama): not a cloud AI, so it may see real names. Records what it is sent."""

    name, is_cloud, last_model = "ollama", False, None

    def __init__(self) -> None:
        self.prompts: list[str] = []

    def assess(self, request: Any) -> Any:
        from app.ai.base import AIProviderError
        from app.ai.prompts import user_prompt

        self.prompts.append(user_prompt(request))
        raise AIProviderError("refused")


def test_ollama_still_gets_real_names_while_sharing_is_off(ctx: AppContext) -> None:
    assert ctx.settings.share_process_names_with_cloud_ai is False
    local = LocalModel()
    ctx.engine._providers = lambda settings: [local]  # noqa: SLF001
    ctx.engine.refine(memory_diagnosis(), ALERT_TEXT, names=[SCRIPT_LABEL], fallback="numbers only")
    assert SCRIPT_LABEL in local.prompts[0] and "chrome.exe" in local.prompts[0]
    assert "application A" not in local.prompts[0]


# ---------------------------------------------------------------- final security review follow-ups
PATH_TEXT = r"Zoom.exe is slow. Its log C:\Users\jsmith\AppData\Roaming\Zoom\logs\jsmith-2026.log is huge."
PATH_PRIVATE = ("jsmith", "AppData", "Roaming", "logs", "2026.log", "Users", "Zoom")


def test_paths_are_redacted_before_app_names_are_aliased() -> None:  # final review 1
    sent = sanitize.cloud_text(PATH_TEXT, ["Zoom.exe"], SubjectAliaser(enabled=True), fallback="n")
    assert sent == "application A is slow. Its log [path] is huge."
    for private in PATH_PRIVATE:
        assert private not in sent, private
    # Sharing allowed: exactly the usual redaction; the cut comes after aliasing, so no name half survives it.
    assert sanitize.cloud_text(PATH_TEXT, ["Zoom.exe"], SubjectAliaser(enabled=False), fallback="n") == \
        sanitize.redact_text(PATH_TEXT)
    long_text = "x " * 300 + "Zoom.exe"
    assert "Zoom" not in sanitize.cloud_text(long_text, ["Zoom.exe"], SubjectAliaser(enabled=True), fallback="n")


def test_every_cloud_path_redacts_paths_before_aliasing() -> None:  # final review 1: each call site
    from tests.test_agent_validate import _box

    request = build_request(memory_diagnosis(), PATH_TEXT, anonymize_processes=True, names=["Zoom.exe"])
    ticket = _payload(_alert_ticket().model_copy(update={"problem": PATH_TEXT}), SubjectAliaser(enabled=True))
    chat = _first_message(_box(listed=False), PATH_TEXT)
    for sent in (request.problem, ticket["user_description"], chat):
        assert "[path]" in sent
        for private in PATH_PRIVATE:
            assert private not in sent, (private, sent)


def _agent_session(ctx: AppContext) -> str:
    """An AI agent's diagnosis recorded like the app does: its factor, limitations and description name startup
    apps (no ".exe"), restored from the agent's aliases, and no evidence item names them."""
    from app.agent.compose import compose
    from tests.test_agent_compose import _finish, _finished, _rules
    from tests.test_agent_validate import _cpu

    finish = _finish(summary="application A and application B start with Windows.",
                     factor="application A and application B start with Windows",
                     factor_en="application A and application B start with Windows",
                     limitations=["application B was not measured for long."])
    diagnosis = compose(_rules(_cpu()), _finished(finish), model_label="Gemini agent (test)",
                        aliases={"application A": "Spotify", "application B": "Discord"})
    session_id = ctx.record_diagnosis("Spotify and Discord make my laptop slow", diagnosis)
    assert session_id is not None
    return session_id


def test_agent_diagnosis_ticket_summary_sends_no_startup_names(ctx: AppContext) -> None:  # final review 2
    session_id = _agent_session(ctx)
    ticket = ctx.tickets.create_for_session(session_id)
    facts = TicketFacts.model_validate(ticket.facts)
    assert "Spotify" in facts.factor and "Discord" in " ".join(facts.limitations)  # real names, on this laptop
    stub = StubWriter()
    ctx.tickets._provider_factory = lambda settings: stub  # noqa: SLF001
    improved = ctx.tickets.improve_with_ai(ticket)
    for private in ("Spotify", "Discord"):
        assert private not in stub.prompts[0], private
    assert "application A" in stub.prompts[0] and "application B" in stub.prompts[0]
    assert "Spotify" in (improved.ai_summary or "")  # restored locally
    assert "app_names" not in json.loads(ctx.tickets.export_json(improved))["facts"]


def test_agent_diagnosis_ticket_payload_from_memory_hides_startup_names() -> None:  # final review 2, demo path
    from app.agent.compose import compose
    from app.tickets.facts import facts_from_memory
    from tests.test_agent_compose import _finish, _finished, _rules
    from tests.test_agent_validate import _cpu

    diagnosis = compose(_rules(_cpu()), _finished(_finish(factor="application A starts with Windows",
                                                          factor_en="application A starts with Windows",
                                                          limitations=["application A was not measured."])),
                        model_label="Gemini agent (test)", aliases={"application A": "Spotify"})
    facts = facts_from_memory("Spotify is slow", diagnosis, [], "T-9", datetime(2026, 12, 3, tzinfo=UTC))
    payload = json.dumps(_payload(facts, SubjectAliaser(enabled=True)))
    assert "Spotify" not in payload and "application A starts with Windows" in payload


@pytest.mark.parametrize("space", ["  ", "\n", "\u00a0", "\t", " \r\n "])
def test_irregular_whitespace_inside_a_known_name(alerts, space: str) -> None:  # final review 3
    text = f"GitHub{space}Desktop.exe is slow"
    assert leaks_names(text, [MULTI]) is True
    sent = alias_names(text, [MULTI], SubjectAliaser(enabled=True), fallback="n")
    assert sent == "application A is slow"
    spoken = alerts.popup.assistant.voice.live_text(text, "en", [MULTI])
    assert spoken == f"{t('voice.app_phrase', 'en')} is slow"


def test_invisible_characters_cannot_split_a_name() -> None:  # final review 3
    for text in ("Team\u200bs.exe is slow", "GitHub Desk\u00adtop.exe is slow"):
        sent = alias_names(text, ["Teams.exe", MULTI], SubjectAliaser(enabled=True), fallback="n")
        assert sent == "application A is slow" or sent == "application B is slow", sent
    # Sinhala needs its zero-width joiner ("ක්‍රියාකාරිත්වය"): left as written.
    sinhala = "Teams.exe ක්‍රියාකාරිත්වය"
    sent = alias_names(sinhala, ["Teams.exe"], SubjectAliaser(enabled=True), fallback="n")
    assert sent == "application A " + sinhala.split(" ", 1)[1]


def test_bare_stems_of_measured_apps_are_aliased() -> None:  # final review 5
    aliaser = SubjectAliaser(enabled=True)
    sent = alias_names("Teams is slow, chrome too, and so is CHROME. MsMpEng is busy.",
                       ["Teams.exe", "chrome.exe", "MsMpEng.exe"], aliaser, fallback="n")
    assert sent == "application A is slow, application B too, and so is application B. application C is busy."
    assert aliaser.reverse == {"application A": "Teams.exe", "application B": "chrome.exe",
                               "application C": "MsMpEng.exe"}


def test_short_plain_stems_leave_ordinary_words_alone() -> None:  # final review 5: no broad replacement
    sent = alias_names("my teams meeting shows error code 5 in Code and Teams",
                       ["Teams.exe", "Code.exe"], SubjectAliaser(enabled=True), fallback="n")
    assert sent == "my teams meeting shows error code 5 in Code and application A"  # "Code": generic (round 4)
    # A stem in the leak check too: the fallback if one were left behind as measured.
    assert leaks_names("Teams is slow", ["Teams.exe"]) is True
    assert leaks_names("my teams meeting", ["Teams.exe"]) is False
    # Generic stems are everyday words: only the whole label is a name (final review round 4).
    sent = alias_names("Windows Update is stuck; Update.exe and Update are busy",
                       ["Update.exe"], SubjectAliaser(enabled=True), fallback="n")
    assert sent == "Windows Update is stuck; application A and Update are busy"


def test_agent_chat_aliases_a_typed_stem() -> None:  # final review 5, in the agent chat
    from tests.test_agent_validate import _box

    sent = _first_message(_box(listed=False), "Teams keeps freezing")  # monitoring sees Teams.exe
    assert "Teams" not in sent and "application A keeps freezing" in sent


def test_pseudo_processes_stay_words_after_the_tools_aliased_them() -> None:  # final review 4
    from tests.test_agent_validate import _box

    box = _box(listed=False, extra=(ProcessInfo(pid=4, name="System", cpu_percent=60.0, memory_mb=1.0),))
    box.aliaser("System")  # a tool result already named Windows' own process
    box.aliaser("Memory Compression")
    box.aliaser("Spotify")  # and a startup app
    sent = _first_message(box, "my system is slow, memory compression is high and Spotify starts with Windows")
    assert "my system is slow, memory compression is high" in sent
    assert "Spotify" not in sent and "application C starts with Windows" in sent
    assert sanitize.is_pseudo_process("System Idle Process") and not sanitize.is_pseudo_process("Spotify")


def test_pseudo_processes_in_an_agent_diagnosis_are_not_names(alerts) -> None:  # final review 4, lifecycle
    from app.agent.compose import compose
    from app.ai.context import app_names
    from tests.test_agent_compose import _finish, _finished, _rules
    from tests.test_agent_validate import _cpu

    diagnosis = compose(_rules(_cpu()), _finished(_finish(summary="application A starts with Windows.")),
                        model_label="Gemini agent (test)", aliases={"application A": "Spotify", "application B": "System"})
    request = build_request(diagnosis, "my system is slow because of Spotify", anonymize_processes=True)
    spotify = next(alias for alias, name in request.aliases.items() if name == "Spotify")
    assert request.problem == f"my system is slow because of {spotify}"
    assert "System" not in request.aliases.values()
    assert "Spotify" in app_names(diagnosis)
    spoken = alerts.popup.assistant.voice.live_text("Your system is fine; Spotify starts with Windows.", "en",
                                                    app_names(diagnosis))
    assert spoken == f"Your system is fine; {t('voice.app_phrase', 'en')} starts with Windows."


@pytest.mark.parametrize("label", ["python.exe (report (1).py)", "python.exe(leaky.py)", "python.exe\n(leaky.py)",
                                   "python.exe ( leaky.py )"])
def test_nested_and_unspaced_script_details_are_replaced_whole(label: str) -> None:  # final review 6
    for names in ([SCRIPT_LABEL], []):  # known (by its bare name) or not known at all
        sent = alias_names(f"{label} is leaking memory", names, SubjectAliaser(enabled=True), fallback="n")
        assert sent == "application A is leaking memory", (names, sent)
        assert "leaky" not in sent and "report" not in sent


# ---------------------------------------------------------------- sessions saved before app names were recorded
def _forget_app_names(ctx: AppContext, session_id: str) -> None:
    """Make a saved session look like one saved before this change: no ``app_names`` in its diagnosis."""
    with ctx.db.connect() as conn:
        row = conn.execute("SELECT diagnosis_json FROM diagnostic_sessions WHERE id = ?", (session_id,)).fetchone()
        diag = json.loads(row["diagnosis_json"])
        diag.pop("app_names")
        conn.execute("UPDATE diagnostic_sessions SET diagnosis_json = ? WHERE id = ?", (json.dumps(diag), session_id))


def test_older_agent_session_never_sends_its_free_texts(ctx: AppContext) -> None:
    from app.tickets.ai_writer import WITHHELD_UNRECORDED

    session_id = _agent_session(ctx)
    _forget_app_names(ctx, session_id)
    ticket = ctx.tickets.create_for_session(session_id)  # the template ticket is still created, in full
    facts = TicketFacts.model_validate(ticket.facts)
    assert facts.app_names is None and facts.app_names_unknown
    assert "Spotify" in facts.factor and "Discord" in " ".join(facts.limitations)  # kept on this laptop
    assert "Spotify" in ticket.body_markdown
    stub = StubWriter()
    ctx.tickets._provider_factory = lambda settings: stub  # noqa: SLF001
    improved = ctx.tickets.improve_with_ai(ticket)  # an AI summary is still possible, from the safe facts
    sent = stub.prompts[0]
    for private in ("Spotify", "Discord"):
        assert private not in sent, private
    data = json.loads(sent.split("Facts:\n", 1)[1])
    assert data["user_description"] == "High CPU use."
    assert data["likely_contributing_factor"] == WITHHELD_UNRECORDED
    assert data["limitations"] == [WITHHELD_UNRECORDED]
    assert data["category"] == "High CPU use" and data["severity"]  # the rules' facts are still sent
    assert improved.ai_summary and improved.writer != "template"


def test_older_ticket_saved_without_the_list_also_fails_closed(ctx: AppContext) -> None:
    # A ticket created before this change keeps its own facts (no app_names key) and may be improved later.
    session_id = _agent_session(ctx)
    ticket = ctx.tickets.create_for_session(session_id)
    stored = dict(ticket.facts)
    stored.pop("app_names")
    facts = TicketFacts.model_validate(stored)
    assert facts.app_names_unknown
    payload = json.dumps(_payload(facts, SubjectAliaser(enabled=True)))
    assert "Spotify" not in payload and "Discord" not in payload


def test_older_rules_session_is_not_affected(ctx: AppContext, fake_backend) -> None:
    # A rules diagnosis's texts name only its evidence's and fixes' apps: nothing is withheld.
    from tests.test_tickets import _diagnose

    _, session_id = _diagnose(ctx, fake_backend)
    _forget_app_names(ctx, session_id)
    facts = TicketFacts.model_validate(ctx.tickets.create_for_session(session_id).facts)
    assert facts.app_names == [] and not facts.app_names_unknown
    data = _payload(facts, SubjectAliaser(enabled=True))
    assert data["likely_contributing_factor"] not in (WITHHELD, "") and "not sent" not in json.dumps(data)


def test_older_agent_session_is_sent_whole_when_sharing_is_allowed(ctx: AppContext) -> None:
    session_id = _agent_session(ctx)
    _forget_app_names(ctx, session_id)
    facts = TicketFacts.model_validate(ctx.tickets.create_for_session(session_id).facts)
    data = _payload(facts, SubjectAliaser(enabled=False))
    assert "Spotify" in data["likely_contributing_factor"] and "Discord" in data["limitations"][0]


def test_new_agent_session_summary_is_unchanged(ctx: AppContext) -> None:
    session_id = _agent_session(ctx)
    facts = TicketFacts.model_validate(ctx.tickets.create_for_session(session_id).facts)
    assert facts.app_names is not None and not facts.app_names_unknown
    data = _payload(facts, SubjectAliaser(enabled=True))
    assert "not sent" not in json.dumps(data)
    assert data["likely_contributing_factor"].endswith("start with Windows")
    assert "Spotify" not in json.dumps(data)


def test_red_alert_text_is_redacted_before_aliasing() -> None:
    from app.agent.background import agent_message
    from app.core.red_alert import RedProblem

    problem = RedProblem(RedKind.CPU, "CPU usage is very high",
                         r"Zoom.exe is using the most. Its log: C:\Users\jsmith\Zoom\logs\today.txt",
                         subject="Zoom.exe", measurement="The CPU is at 97%.")
    sent = agent_message(problem, SubjectAliaser(enabled=True))
    assert "jsmith" not in sent and "Zoom" not in sent and "logs" not in sent, sent
    assert sent.endswith("application A is using the most. Its log: [path]")


# ---------------------------------------------------------------- independent review (round 3) follow-ups
@pytest.mark.parametrize(("text", "expected"), [
    ("Notepad++.exe freezes", "application A freezes"),
    ("AT&T.exe crashes", "application A crashes"),
    ("Résumé.exe is slow", "application A is slow"),
    ('"Zoom-Beta!.exe" hangs', '"application A" hangs'),
])
def test_exe_names_with_special_characters_are_aliased(text: str, expected: str) -> None:  # review M1
    assert leaks_names(text, []) is True
    assert alias_names(text, [], SubjectAliaser(enabled=True), fallback="n") == expected


def test_agent_chat_aliases_exe_names_with_special_characters() -> None:  # review M1, in the request
    from tests.test_agent_validate import _box

    sent = _first_message(_box(listed=False), "Notepad++.exe and AT&T.exe freeze")
    assert "Notepad" not in sent and "AT&T" not in sent and "AT&" not in sent
    assert "application A and application B freeze" in sent


@pytest.mark.parametrize("path", [
    r"C:\Program Files\Slack\slack.exe",
    r"C:\Program Files (x86)\My Corp\Slack\slack.exe",
    "C:/Users/bob/AppData/Roaming/Slack/slack.exe",
    r"%LOCALAPPDATA%\Slack\slack.exe",
    r"%USERPROFILE%",
    r"\\fileserver\home share\bob\Slack\slack.exe",
])
def test_paths_with_spaces_slashes_and_variables_are_removed_whole(path: str) -> None:  # review M2
    sent = sanitize.cloud_text(f"Started from {path} and it is slow", ["slack.exe"], SubjectAliaser(enabled=True),
                               fallback="n")
    assert sent in ("Started from [path] and it is slow", "Started from [network path] and it is slow"), sent
    for private in ("bob", "Slack", "slack", "Program", "Corp", "AppData", "LOCALAPPDATA", "USERPROFILE", "home"):
        assert private not in sent, private


def test_two_paths_in_one_sentence_stay_two_paths() -> None:  # review M2: no over-reach
    assert sanitize.redact_text(r"see C:\temp\a.txt, D:\data\b.txt and then retry") == \
        "see [path] [path] and then retry"
    assert sanitize.redact_text("drive C: is nearly full, 97% used") == "drive C: is nearly full, 97% used"


def _measured_diagnosis(ctx: AppContext, fake_backend, problem: str):  # noqa: ANN001, ANN202
    """The rules diagnose high CPU (Teams.exe is busiest); a light app (Zq7Light.exe) is measured too, but no
    evidence item names it."""
    fake_backend.procs[2] = fake_backend.procs[2].__class__(pid=12, name="Zq7Light.exe", cpu_percent=6.0,
                                                            rss_bytes=120 * 1024**2, memory_percent=1.0)
    fake_backend.procs[0] = fake_backend.procs[0].__class__(pid=10, name="Teams.exe", cpu_percent=400.0,
                                                            rss_bytes=900 * 1024**2, memory_percent=5.5)
    fake_backend.cpu = 96.0
    ctx.start_monitoring()
    for _ in range(10):
        ctx.monitoring.tick()
    ctx.engine.min_sampling_s = ctx.engine.evidence_wait_s = 0
    diagnosis = ctx.engine.diagnose(problem)
    assert "Zq7Light.exe" in diagnosis.measured_app_names
    assert not any("Zq7Light" in (e.subject or "") for e in diagnosis.evidence)
    return diagnosis


def test_card_wording_aliases_a_measured_app_outside_the_evidence(ctx: AppContext, fake_backend,  # review M3
                                                                  gemini: RecordingGemini) -> None:
    problem = "My laptop is slow since I opened zq7light"
    diagnosis = _measured_diagnosis(ctx, fake_backend, problem)
    ctx.engine.refine(diagnosis, problem)  # the wording request, through the real Gemini provider
    assert gemini.sent and all("zq7" not in text.lower() for text in gemini.sent)
    assert any("since I opened application" in text for text in gemini.sent)


def test_ticket_summary_aliases_a_measured_app_outside_the_evidence(ctx: AppContext, fake_backend,  # review M3
                                                                   gemini: RecordingGemini) -> None:
    problem = "My laptop is slow since I opened Zq7Light"
    diagnosis = _measured_diagnosis(ctx, fake_backend, problem)
    session_id = ctx.record_diagnosis(problem, diagnosis)
    ticket = ctx.tickets.create_for_session(session_id)
    assert "Zq7Light.exe" in (TicketFacts.model_validate(ticket.facts).app_names or [])  # saved with the session
    with pytest.raises(Exception):  # noqa: B017 - the recording client refuses; only what was sent matters
        ctx.tickets.improve_with_ai(ticket)
    assert gemini.sent and all("zq7" not in text.lower() for text in gemini.sent)


def test_measured_names_stay_out_of_the_audit_log_and_exports(ctx: AppContext, fake_backend) -> None:  # M3
    diagnosis = _measured_diagnosis(ctx, fake_backend, "My laptop is slow")
    session_id = ctx.record_diagnosis("My laptop is slow", diagnosis)
    assert "measured_app_names" not in json.dumps(diagnosis.summary_dict())
    ticket = ctx.tickets.create_for_session(session_id)
    assert "app_names" not in json.loads(ctx.tickets.export_json(ticket))["facts"]


@pytest.mark.parametrize(("text", "expected"), [
    ("Spotify.exe keeps crashing and Spotify won't open", "application A keeps crashing and application A won't open"),
    ("python.exe (leaky.py) grows; leaky.py is mine", "application A grows; application A is mine"),
    ("Zq7Tool.exe is slow, zq7tool too", "application A is slow, application A too"),
])
def test_a_found_exe_names_bare_name_is_aliased_too(text: str, expected: str) -> None:  # review L1 / fix 4
    aliaser = SubjectAliaser(enabled=True)
    assert alias_names(text, [], aliaser, fallback="n") == expected
    assert len(aliaser.reverse) == 1  # one app, one alias


def test_a_found_label_takes_the_known_names_alias() -> None:  # fix 4: one app, one alias
    aliaser = SubjectAliaser(enabled=True)
    text = alias_names("python.exe (leaky.py) grows; leaky.py again", ["python.exe"], aliaser, fallback="n")
    assert text == "application A grows; application A again" and aliaser.reverse == {"application A": "python.exe"}


def test_system_exe_does_not_make_system_a_name() -> None:  # fix 4 must not alias Windows' own words
    sent = alias_names("System.exe is busy and my system is slow", [], SubjectAliaser(enabled=True), fallback="n")
    assert sent == "application A is busy and my system is slow"


def test_agent_chat_aliases_the_bare_name_after_a_typed_exe() -> None:  # fix 4, in the request
    from tests.test_agent_validate import _box

    sent = _first_message(_box(listed=False), "Zq7Tool.exe crashed and now Zq7Tool won't start")
    assert "Zq7Tool" not in sent and "application" in sent


def _ollama_session(ctx: AppContext, fake_backend, factor: str, limitation: str) -> str:  # noqa: ANN001
    """A diagnosis worded by the local model (Ollama saw the real names) and saved like the app does."""
    from app.diagnosis.schema import DiagnosisSource
    from tests.test_tickets import _diagnose

    diagnosis, _ = _diagnose(ctx, fake_backend)
    worded = diagnosis.model_copy(update={"source": DiagnosisSource.OLLAMA, "likely_contributing_factor": factor,
                                          "limitations": [*diagnosis.limitations, limitation]})
    session_id = ctx.record_diagnosis("My laptop is very slow", worded)
    assert session_id is not None
    return session_id


def test_ollama_text_with_unrecognised_names_never_reaches_gemini(ctx: AppContext, fake_backend,  # review M4
                                                                  gemini: RecordingGemini) -> None:
    from app.tickets.ai_writer import WITHHELD_LOCAL

    session_id = _ollama_session(ctx, fake_backend, "teams is using a lot of memory (Microsoft Teams), like Slack",
                                 "Slack was not measured.")
    ticket = ctx.tickets.create_for_session(session_id)
    with pytest.raises(Exception):  # noqa: B017
        ctx.tickets.improve_with_ai(ticket)
    sent = gemini.sent[-1]
    for private in ("teams", "Teams", "Slack", "Microsoft"):
        assert private not in sent, private
    assert sent.count(WITHHELD_LOCAL) == 2  # the factor and the local model's limitation
    assert "application A" in sent  # the rules-written evidence still went out, aliased


def test_ollama_text_in_unstucks_own_words_is_still_sent(ctx: AppContext, fake_backend,  # review M4: not over-wide
                                                         gemini: RecordingGemini) -> None:
    from app.tickets.ai_writer import WITHHELD_LOCAL

    session_id = _ollama_session(ctx, fake_backend, "Teams.exe is using most of the processor",
                                 "Measured for only a short time.")
    ticket = ctx.tickets.create_for_session(session_id)
    with pytest.raises(Exception):  # noqa: B017
        ctx.tickets.improve_with_ai(ticket)
    sent = gemini.sent[-1]
    assert "Teams" not in sent and WITHHELD_LOCAL not in sent
    assert "application A is using most of the processor" in sent


def test_ollama_text_check_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:  # review M4: fail closed
    monkeypatch.setattr(sanitize, "_with_found", _explode)
    assert sanitize.strict_local_text("the processor is busy", ["Teams.exe"], SubjectAliaser(enabled=True),
                                      vocabulary={"the", "processor", "is", "busy"}, fallback="F") == "F"


def test_ollama_text_is_sent_as_written_when_sharing_is_allowed(ctx: AppContext, fake_backend) -> None:
    session_id = _ollama_session(ctx, fake_backend, "teams is using a lot of memory", "Slack was not measured.")
    facts = TicketFacts.model_validate(ctx.tickets.create_for_session(session_id).facts)
    data = _payload(facts, SubjectAliaser(enabled=False))
    assert data["likely_contributing_factor"] == "teams is using a lot of memory"
    assert "Slack was not measured." in data["limitations"]


def test_older_agent_session_protection_still_applies_with_measured_names(ctx: AppContext) -> None:
    from app.tickets.ai_writer import WITHHELD_UNRECORDED

    session_id = _agent_session(ctx)
    _forget_app_names(ctx, session_id)
    facts = TicketFacts.model_validate(ctx.tickets.create_for_session(session_id).facts)
    assert _payload(facts, SubjectAliaser(enabled=True))["likely_contributing_factor"] == WITHHELD_UNRECORDED


# ---------------------------------------------------------------- independent review (round 4) follow-ups
@pytest.mark.parametrize(("text", "expected"), [
    (r"C:\Program Files\Zoomy App\Zoomy.exe is slow, Zoomy too", "[path] is slow, application A too"),
    (r"%LOCALAPPDATA%\Discordy\app-1.0\Discordy.exe and Discordy", "[path] and application A"),
    (r"\\fs\apps\Slacky.exe crashed and Slacky froze", "[network path] crashed and application A froze"),
    ("C:/Users/bob/Apps/Zq7Tool.exe hangs and zq7tool won't close", "[path] hangs and application A won't close"),
])
def test_an_exe_inside_a_path_still_protects_its_bare_name(text: str, expected: str) -> None:  # round 4, M1
    sent = sanitize.cloud_text(text, [], SubjectAliaser(enabled=True), fallback="n")
    assert sent == expected
    for private in ("Zoomy", "Discordy", "Slacky", "Zq7", "zq7", "bob"):
        assert private not in sent, private


def test_agent_chat_protects_the_bare_name_of_an_exe_in_a_path() -> None:  # round 4, M1, in the request
    from tests.test_agent_validate import _box

    sent = _first_message(_box(listed=False), r"C:\Program Files\Zoomy App\Zoomy.exe is slow and Zoomy froze")
    assert "Zoomy" not in sent and "[path] is slow and application" in sent


def test_card_wording_protects_the_bare_name_of_an_exe_in_a_path(ctx: AppContext,  # round 4, M1, transport
                                                                 gemini: RecordingGemini) -> None:
    ctx.engine.refine(memory_diagnosis(), r"C:\Tools\Zq7Tool.exe keeps crashing; zq7tool is unusable")
    assert gemini.sent and all("zq7" not in text.lower() for text in gemini.sent)


def test_path_labels_are_found_before_redaction_only_while_names_are_protected() -> None:  # round 4: sharing on
    text = r"C:\Program Files\Zoomy App\Zoomy.exe is slow, Zoomy too"
    assert sanitize.cloud_text(text, [], SubjectAliaser(enabled=False), fallback="n") == sanitize.redact_text(text)


def _strict(text: str, names: tuple[str, ...] = ("Teams.exe",)) -> str:
    from app.tickets.ai_writer import _vocabulary

    return sanitize.strict_local_text(text, list(names), SubjectAliaser(enabled=True), vocabulary=_vocabulary(),
                                      fallback="WITHHELD")


@pytest.mark.parametrize("text", [
    "\u0422\u0435\u0430\u043cs is using a lot of memory.",  # Cyrillic look-alike letters
    "\u0421\u043f\u043e\u0442\u0438\u0444\u0430\u0439 is using a lot of memory.",  # transliterated
    "\uff33\uff4c\uff41\uff43\uff4b is using a lot of memory.",  # full-width Latin
    "S l a c k is using a lot of memory.", "T-e-a-m-s is using a lot of memory.", "s.l.a.c.k is busy.",
    "the 7z app is using a lot of memory.",  # letters glued to a number
    "\u0dc3\u0dca\u0db4\u0ddc\u0da7\u0dd2\u0dc6\u0dba\u0dd2 is using a lot of memory.",  # Sinhala script
    "\u0bb8\u0bcd\u0baa\u0bbe\u0b9f\u0bbf\u0b83\u0baa\u0bc8 is using a lot of memory.",  # Tamil script
    "TEAMS is using a lot of memory.", "teams is using a lot of memory.", "Slack is using a lot of memory.",
    "R\u00e9sum\u00e9 is using a lot of memory.",
])
def test_ollama_strict_check_cannot_be_bypassed(text: str) -> None:  # round 4, L1
    assert _strict(text) == "WITHHELD"


def test_ollama_strict_check_still_accepts_unstucks_own_words() -> None:  # round 4, L1: not over-wide
    assert _strict("Teams.exe is using most of the processor, about 40% of it.") == \
        "application A is using most of the processor, about 40% of it."
    assert _strict("\uff34\uff45\uff41\uff4d\uff53.exe is using most of the processor.") == \
        "application A is using most of the processor."  # full-width folded, then aliased


def test_older_sinhala_ollama_session_never_reaches_gemini(ctx: AppContext, fake_backend,  # round 4, L1, transport
                                                           gemini: RecordingGemini) -> None:
    from app.tickets.ai_writer import WITHHELD_LOCAL

    sinhala_name = "\u0dc3\u0dca\u0dbd\u0dd0\u0d9a\u0dca"  # "Slack" written in Sinhala letters
    session_id = _ollama_session(ctx, fake_backend, f"{sinhala_name} \u0db8\u0dad\u0d9a\u0dba \u0db4\u0dbb\u0dd2\u0dc4\u0dbb\u0dab\u0dba \u0d9a\u0dbb\u0dba\u0dd2",
                                 f"{sinhala_name} \u0db8\u0dd0\u0db1\u0dd4\u0dc0\u0dda \u0db1\u0dd0\u0dad.")
    with ctx.db.connect() as conn:  # an older si session: no English rendering saved
        row = conn.execute("SELECT diagnosis_json FROM diagnostic_sessions WHERE id = ?", (session_id,)).fetchone()
        diag = json.loads(row["diagnosis_json"])
        diag.pop("english", None)
        conn.execute("UPDATE diagnostic_sessions SET diagnosis_json = ?, language = 'si' WHERE id = ?",
                     (json.dumps(diag), session_id))
    ticket = ctx.tickets.create_for_session(session_id)
    with pytest.raises(Exception):  # noqa: B017 - the recording client refuses; only what was sent matters
        ctx.tickets.improve_with_ai(ticket)
    sent = gemini.sent[-1]
    for form in (sinhala_name, json.dumps(sinhala_name)[1:-1], json.dumps(sinhala_name)[1:-1].replace("\\", "\\\\")):
        assert form not in sent  # neither as written nor JSON-escaped
    assert sent.count(WITHHELD_LOCAL) == 2  # the factor and the local model's limitation


@pytest.mark.parametrize(("text", "names"), [
    ("Windows Update is stuck at 40%", ["Update.exe"]),
    ("Update.exe is slow since Windows Update ran", ["Update.exe"]),
    ("Code 43 error on my GPU", ["Code.exe"]),
    ("Setup failed with an error", ["Setup.exe"]),
])
def test_generic_stems_are_names_only_inside_their_label(text: str, names: list[str]) -> None:  # round 4, L2
    sent = alias_names(text, names, SubjectAliaser(enabled=True), fallback="n")
    for word in ("Update", "Code", "Setup"):
        if word in text.replace(f"{word}.exe", ""):
            assert word in sent, (word, sent)
    assert ".exe" not in sent


def test_voice_keeps_windows_update_with_update_exe_measured(alerts) -> None:  # round 4, L2, speech
    assert alerts.popup.assistant.voice.live_text("Windows Update is stuck.", "en", ["Update.exe"]) == \
        "Windows Update is stuck."


def test_distinctive_stems_are_still_aliased() -> None:  # round 4, L2: the earlier protection is kept
    sent = alias_names("Teams is slow and chrome too", ["Teams.exe", "chrome.exe"], SubjectAliaser(enabled=True),
                       fallback="n")
    assert sent == "application A is slow and application B too"


@pytest.mark.parametrize(("text", "name", "expected"), [
    ("my personal laptop runs Microsoft OneDrive", "Microsoft OneDrive (Personal)",
     "my personal laptop runs application A"),
    ("the beta of Spotify is slow", "Spotify (beta)", "the beta of application A is slow"),
    ("let's go, Go is slow", "Go", "let's go, Go is slow"),
])
def test_startup_names_do_not_replace_ordinary_words(text: str, name: str, expected: str) -> None:  # round 4, L3
    assert alias_names(text, [name], SubjectAliaser(enabled=True), fallback="n") == expected


def test_a_startup_names_whole_label_is_still_aliased() -> None:  # round 4, L3: the name itself stays protected
    sent = alias_names("Microsoft OneDrive (Personal) starts with Windows", ["Microsoft OneDrive (Personal)"],
                       SubjectAliaser(enabled=True), fallback="n")
    assert sent == "application A starts with Windows"
