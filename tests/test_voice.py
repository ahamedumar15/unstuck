"""Voice layer: honest language support, safe fallbacks, no stored recordings, optional Gemini Live.

All engines here are fakes or pure functions: tests never record from or speak on this laptop.
"""

from __future__ import annotations

import re
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.config import load_settings
from app.voice import microphone, tts
from app.voice.conversation import is_fix_request, smalltalk_reply
from app.voice.gemini_live import GeminiLiveRecognizer, friendly_error
from app.voice.models import AudioClip, SupportLevel, VoiceError
from app.voice.service import VoiceService, error_message
from app.voice.stt import WhisperRecognizer, review_notes, script_share
from tests.fakes import FakeRecognizer, FakeRecorder, FakeSynth, speech_pcm

ROOT = Path(__file__).resolve().parent.parent


class Audit:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    def append(self, event, message, **kw):  # noqa: ANN001, ANN003, ANN201
        self.events.append((event, kw.get("details", {})))


def make_service(settings=None, **kw):  # noqa: ANN001, ANN003, ANN201
    settings = settings or load_settings({"UNSTUCK_DATA_DIR": "x", "UNSTUCK_OFFLINE_MODE": "true"})
    audit = Audit()
    recognizer = kw.pop("recognizer", FakeRecognizer())
    service = VoiceService(lambda: settings, recorder_factory=lambda: FakeRecorder(), whisper=recognizer,
                           tts=kw.pop("synth", FakeSynth()), audit=audit, **kw)
    return service, recognizer, audit


# ---- transcription rules ---------------------------------------------------------------------------
def test_transcript_is_returned_and_the_recording_discarded() -> None:
    service, recognizer, audit = make_service()
    clip = AudioClip(pcm=speech_pcm())
    transcript = service.transcribe(clip, "en")
    assert transcript.text == "My laptop is very slow" and transcript.is_local
    assert clip.pcm == b""  # the audio is dropped right after transcription
    event, details = audit.events[-1]
    assert event == "voice.transcribed" and details["chars"] == 22 and "My laptop" not in str(details)


@pytest.mark.parametrize(("pcm", "code"), [
    (speech_pcm(0.2), "too_short"),
    (bytes(32000), "mic_permission"),  # all zeros: Windows' sign that the mic is blocked for apps
    (speech_pcm(1.5, amplitude=0.005), "silence"),
])
def test_unusable_recordings_are_explained_and_still_discarded(pcm: bytes, code: str) -> None:
    service, recognizer, _ = make_service()
    clip = AudioClip(pcm=pcm)
    with pytest.raises(VoiceError) as err:
        service.transcribe(clip, "en")
    assert err.value.code == code and clip.pcm == b"" and recognizer.calls == []
    assert error_message(err.value, "en")  # a readable explanation exists for every code


def test_no_speech_engine_means_a_clear_error_not_a_crash() -> None:
    recognizer = FakeRecognizer()
    recognizer.unavailable_reason = "the 'faster-whisper' package is not installed"
    service, _, _ = make_service(recognizer=recognizer)
    with pytest.raises(VoiceError) as err:
        service.transcribe(AudioClip(pcm=speech_pcm()), "si")
    assert err.value.code == "stt_unavailable"
    assert "faster-whisper" in error_message(err.value, "en")
    assert re.search(r"[඀-෿]", error_message(err.value, "si"))  # localized


def test_empty_transcript_is_an_error() -> None:
    recognizer = FakeRecognizer()
    recognizer.texts["en"] = "  "
    service, _, _ = make_service(recognizer=recognizer)
    with pytest.raises(VoiceError) as err:
        service.transcribe(AudioClip(pcm=speech_pcm()), "en")
    assert err.value.code == "empty"


@pytest.mark.parametrize(("lang", "text", "confidence"), [
    ("si", "mage laptop eka slow", 0.8),  # Sinhala speech returned in Latin letters
    ("ta", "en laptop slow", 0.8),
    ("en", "my laptop is slow", 0.2),  # low engine confidence
])
def test_doubtful_transcripts_are_not_sent(lang: str, text: str, confidence: float) -> None:
    recognizer = FakeRecognizer()
    recognizer.texts[lang], recognizer.confidence = text, confidence
    service, _, audit = make_service(recognizer=recognizer)
    clip = AudioClip(pcm=speech_pcm())
    with pytest.raises(VoiceError) as err:
        service.transcribe(clip, lang)
    assert err.value.code == "unclear" and clip.pcm == b""  # still discarded
    assert not audit.events  # nothing counted as a transcribed message


def test_clear_transcripts_in_each_language_are_sent() -> None:
    service, _, _ = make_service()
    for lang in ("en", "si", "ta"):
        assert service.transcribe(AudioClip(pcm=speech_pcm()), lang).text  # right script, confident


# ---- short spoken reply ---------------------------------------------------------------------------------
@pytest.mark.parametrize("lang", ["en", "si", "ta"])
def test_spoken_reply_is_a_short_summary_with_the_same_facts(lang: str) -> None:
    from app.diagnosis.engine import DiagnosticEngine
    from app.voice.conversation import spoken_reply
    from tests.diag_helpers import evidence, proc

    hog = proc(10, "Teams.exe", cpu=90.0)
    ev = evidence(cpu_avg=96, cpu_high=1.0, top_cpu=[hog], top_mem=[hog])
    engine = DiagnosticEngine(lambda: ev, lambda: load_settings({"UNSTUCK_DATA_DIR": "x"}))
    engine.min_sampling_s = engine.evidence_wait_s = 0
    diagnosis = engine.diagnose("slow", lang)
    said = spoken_reply(diagnosis)
    assert diagnosis.likely_contributing_factor in said and "Teams.exe" in said
    assert set(re.findall(r"\d+", said)) <= set(re.findall(r"\d+", diagnosis.explanation))  # no new numbers
    if lang == "en":
        assert said.startswith("The likely cause is ") and said.endswith("Press Approve on screen if you want me to do it.")


def test_spoken_reply_when_nothing_is_wrong_is_the_short_explanation() -> None:
    from app.diagnosis.engine import DiagnosticEngine
    from app.voice.conversation import spoken_reply
    from tests.diag_helpers import evidence

    engine = DiagnosticEngine(lambda: evidence(), lambda: load_settings({"UNSTUCK_DATA_DIR": "x"}))
    engine.min_sampling_s = engine.evidence_wait_s = 0
    diagnosis = engine.diagnose("slow", "en")
    assert spoken_reply(diagnosis) == diagnosis.explanation


# ---- honest language support ---------------------------------------------------------------------------
def test_support_report_matches_what_is_installed() -> None:
    service, _, _ = make_service(synth=FakeSynth({"en": "Microsoft Zira"}))
    en, si, ta = (service.support(lang) for lang in ("en", "si", "ta"))
    assert en.input is SupportLevel.SUPPORTED and en.output is SupportLevel.SUPPORTED and en.output_voice
    assert si.input is SupportLevel.EXPERIMENTAL and "experimental" in si.input_note
    assert si.output is SupportLevel.UNAVAILABLE and "No Sinhala voice is installed" in si.output_note
    assert ta.output is SupportLevel.UNAVAILABLE and "No Tamil voice" in ta.output_note


def test_speaking_without_a_voice_never_claims_audio() -> None:
    synth = FakeSynth({"en": "Microsoft Zira"})
    service, _, audit = make_service(synth=synth)
    assert service.speak("hello", "en").spoken
    result = service.speak("ආයුබෝවන්", "si")
    assert not result.spoken and result.reason == "no_voice" and synth.spoken == [("en", "hello")]
    assert audit.events[-1][0] == "voice.not_spoken"


@pytest.mark.parametrize(("attribute", "langs"), [("409;9", ("en",)), ("809", ("en",)), ("45B", ("si",)),
                                                   ("449", ("ta",)), ("411", ()), ("bad", ())])
def test_windows_voice_languages_are_read_from_lcids(attribute: str, langs: tuple) -> None:
    assert tts._languages(attribute) == langs  # noqa: SLF001


def test_sapi_reports_missing_voice_and_missing_component(monkeypatch: pytest.MonkeyPatch) -> None:
    voices = [tts.WindowsVoice(token_id=r"HKEY_LOCAL_MACHINE\x\Tokens\a", name="Microsoft Zira", languages=("en",)),
              tts.WindowsVoice(token_id=r"HKEY_LOCAL_MACHINE\y\Tokens\b", name="Microsoft Valluvar",
                               languages=("ta",), onecore=True)]
    synth = tts.SapiSynthesizer(voices=lambda: voices)
    assert synth.support("si") == (SupportLevel.UNAVAILABLE, None, "no_voice")
    monkeypatch.setattr(tts.SapiSynthesizer, "engine_problem", staticmethod(lambda: "the 'comtypes' package is "
                                                                                   "not installed"))
    level, voice, reason = synth.support("ta")
    assert level is SupportLevel.UNAVAILABLE and voice == "Microsoft Valluvar" and "comtypes" in reason
    assert not synth.speak("வணக்கம்", "ta", threading.Event()).spoken
    monkeypatch.setattr(tts.SapiSynthesizer, "engine_problem", staticmethod(lambda: None))
    assert synth.support("en") == (SupportLevel.SUPPORTED, "Microsoft Zira", "")


def test_installed_voices_on_this_laptop_are_reported_not_assumed() -> None:
    """Runs against the real registry: whatever is installed, each voice has a name and known languages."""
    for voice in tts.installed_voices():
        assert voice.name and set(voice.languages) <= {"en", "si", "ta"}


def test_whisper_support_depends_on_the_package_and_model(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(WhisperRecognizer, "package_problem", staticmethod(lambda: "the 'faster-whisper' package "
                                                                                   "is not installed"))
    whisper = WhisperRecognizer("base", tmp_path)
    assert whisper.support("en")[0] is SupportLevel.UNAVAILABLE
    monkeypatch.setattr(WhisperRecognizer, "package_problem", staticmethod(lambda: None))
    assert whisper.support("en")[0] is SupportLevel.SUPPORTED
    assert whisper.support("si")[0] is SupportLevel.EXPERIMENTAL and whisper.support("ta")[0] is SupportLevel.EXPERIMENTAL
    offline = WhisperRecognizer("base", tmp_path, allow_download=lambda: False)
    level, reason = offline.support("en")
    assert level is SupportLevel.UNAVAILABLE and "not downloaded" in reason
    (tmp_path / "models--Systran--faster-whisper-base" / "snapshots" / "abc").mkdir(parents=True)
    (tmp_path / "models--Systran--faster-whisper-base" / "snapshots" / "abc" / "model.bin").write_bytes(b"x")
    assert offline.model_installed() and offline.support("en")[0] is SupportLevel.SUPPORTED


def test_transcripts_in_the_wrong_script_are_flagged() -> None:
    assert script_share("என் லேப்டாப் மெதுவாக", "ta") == 1.0
    assert script_share("en laptop methuvaga", "ta") == 0.0
    assert script_share("anything", "en") is None
    ok = review_notes("මගේ ලැප්ටොප් එක", "si", 0.8)
    assert len(ok) == 1  # only the "experimental" caveat
    wrong = review_notes("mage laptop eka", "si", 0.8)
    assert len(wrong) == 2 and re.search(r"[඀-෿]", wrong[1])
    assert review_notes("my laptop", "en", 0.2) == ["The recogniser was not confident about this. Check the text."]
    assert review_notes("my laptop", "en", 0.9) == []


# ---- "fix it" never approves ------------------------------------------------------------------------------
@pytest.mark.parametrize(("text", "expected"), [
    ("Fix it", True), ("please fix it", True), ("Go ahead", True), ("fix this", True),
    ("හදන්න", True), ("කරුණාකර එය විසඳන්න", True), ("சரி செய்", True), ("தயவுசெய்து சரிசெய்யுங்கள்", True),
    ("fix my slow laptop", False),  # describes a problem: diagnose it
    ("My laptop is very slow", False), ("Can you fix the wifi that keeps disconnecting", False),
])
def test_fix_requests_are_recognised_in_three_languages(text: str, expected: bool) -> None:
    assert is_fix_request(text) is expected


# ---- Gemini Live: optional, checked, falls back ---------------------------------------------------------------
class LiveSession:
    def __init__(self, messages: list, error: Exception | None = None) -> None:
        self.messages, self.error, self.sent = messages, error, []

    async def __aenter__(self):  # noqa: ANN204
        return self

    async def __aexit__(self, *exc):  # noqa: ANN002, ANN204
        return False

    async def send_realtime_input(self, **kw):  # noqa: ANN003, ANN201
        self.sent.append(kw)

    async def receive(self):  # noqa: ANN201
        for m in self.messages:
            yield m
        if self.error is not None:
            raise self.error


def live_client(models: list[tuple[str, list[str]]], session: LiveSession | None = None, list_error=None):  # noqa: ANN001, ANN201
    calls = {"connect": 0}

    def list_models():  # noqa: ANN202
        if list_error is not None:
            raise list_error
        return [SimpleNamespace(name=f"models/{n}", supported_actions=a) for n, a in models]

    def connect(model, config):  # noqa: ANN001, ANN202
        calls["connect"] += 1
        return session

    client = SimpleNamespace(models=SimpleNamespace(list=list_models),
                             aio=SimpleNamespace(live=SimpleNamespace(connect=connect)))
    return client, calls


def transcription(text: str, done: bool = False):  # noqa: ANN201
    return SimpleNamespace(go_away=None, server_content=SimpleNamespace(
        input_transcription=SimpleNamespace(text=text), turn_complete=done, generation_complete=False))


def live_settings(enabled: bool = True, **extra):  # noqa: ANN003, ANN201
    env = {"UNSTUCK_DATA_DIR": "x", "GEMINI_API_KEY": "k" * 39, "GEMINI_LIVE_ENABLED": str(enabled).lower(), **extra}
    return load_settings(env)


def test_live_is_off_by_default_and_never_contacted() -> None:
    settings = load_settings({"UNSTUCK_DATA_DIR": "x", "GEMINI_API_KEY": "k" * 39})
    assert not settings.gemini_live_enabled
    contacted = []
    live = GeminiLiveRecognizer(lambda: settings, client_factory=lambda key: contacted.append(key))
    service, recognizer, _ = make_service(settings, live=live)
    assert not live.check().available and contacted == []
    assert service.transcribe(AudioClip(pcm=speech_pcm()), "en").engine == recognizer.name


def test_live_check_reports_keys_without_live_models() -> None:
    settings = live_settings()
    client, _ = live_client([("gemini-3.8-flash", ["generateContent"])])
    live = GeminiLiveRecognizer(lambda: settings, client_factory=lambda key: client)
    status = live.check()
    assert not status.available and "no Gemini Live model" in status.reason
    assert live.support("en") == (SupportLevel.UNAVAILABLE, status.reason)


@pytest.mark.parametrize(("code", "text"), [(401, "key was rejected"), (429, "free-tier quota"), (404, "not available")])
def test_live_api_errors_are_explained(code: int, text: str) -> None:
    error = Exception(f"{code} something")
    client, _ = live_client([], list_error=error)
    live = GeminiLiveRecognizer(lambda: live_settings(), client_factory=lambda key: client)
    assert text in live.check().reason and text in friendly_error(error)


def test_live_transcribes_when_available() -> None:
    session = LiveSession([transcription("My laptop "), transcription("is slow", done=True)])
    client, calls = live_client([("gemini-live-x", ["bidiGenerateContent"])], session)
    live = GeminiLiveRecognizer(lambda: live_settings(), client_factory=lambda key: client)
    assert live.check().model == "gemini-live-x"
    service, recognizer, _ = make_service(live_settings(), live=live)
    transcript = service.transcribe(AudioClip(pcm=speech_pcm()), "en")
    assert transcript.text == "My laptop is slow" and not transcript.is_local and recognizer.calls == []
    assert session.sent[0]["audio"].mime_type == "audio/pcm;rate=16000" and session.sent[1] == {"audio_stream_end": True}


def test_live_disconnection_falls_back_to_local_transcription() -> None:
    class ConnectionClosedError(Exception):
        pass

    session = LiveSession([transcription("My lap")], error=ConnectionClosedError("connection closed"))
    client, _ = live_client([("gemini-live-x", ["bidiGenerateContent"])], session)
    live = GeminiLiveRecognizer(lambda: live_settings(), client_factory=lambda key: client)
    live.check()
    service, recognizer, _ = make_service(live_settings(), live=live)
    transcript = service.transcribe(AudioClip(pcm=speech_pcm()), "en")
    assert transcript.is_local and recognizer.calls  # the same clip was transcribed on this laptop
    assert "Gemini Live was not available (the Gemini Live session disconnected)" in transcript.notes[0]


def test_live_is_never_used_in_offline_mode() -> None:
    settings = live_settings(UNSTUCK_OFFLINE_MODE="true")
    live = GeminiLiveRecognizer(lambda: settings, client_factory=lambda key: pytest.fail("contacted Google"))
    assert not live.enabled() and not live.check().available


# ---- microphone --------------------------------------------------------------------------------------------
def test_blocked_microphone_is_detected_before_recording(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(microphone, "microphone_permission", lambda: microphone.Permission.DENIED)
    with pytest.raises(VoiceError) as err:
        microphone.WinmmRecorder().start()
    assert err.value.code == "mic_permission"
    monkeypatch.setattr(microphone, "microphone_permission", lambda: microphone.Permission.ALLOWED)
    monkeypatch.setattr(microphone, "input_device_count", lambda: 0)
    with pytest.raises(VoiceError) as err:
        microphone.WinmmRecorder().start()
    assert err.value.code == "no_microphone"


def test_recordings_are_never_written_to_disk() -> None:
    """Static guarantee: nothing in the voice layer opens files for writing or saves audio."""
    pattern = re.compile(r"open\([^)]*['\"][wa]b?['\"]|write_bytes|write_text|wave\.open|soundfile|\.tofile\(|"
                         r"NamedTemporaryFile|mkstemp")
    for path in [*(ROOT / "app" / "voice").glob("*.py"), ROOT / "app" / "ui" / "voice_controller.py",
                 ROOT / "app" / "ui" / "components" / "voice_bar.py"]:
        assert not pattern.search(path.read_text(encoding="utf-8")), path.name


def test_audio_clip_measures_and_discards() -> None:
    clip = AudioClip(pcm=speech_pcm(1.0, amplitude=0.5))
    assert clip.duration_s == pytest.approx(1.0) and 0.45 < clip.peak <= 0.5 and clip.rms > 0.3
    clip.discard()
    assert clip.pcm == b"" and clip.duration_s == 0


# ---- English captions for Sinhala/Tamil diagnoses ---------------------------------------------------------------
@pytest.mark.parametrize("lang", ["si", "ta"])
def test_localized_diagnosis_carries_an_exact_english_caption(lang: str) -> None:
    from app.diagnosis.engine import DiagnosticEngine
    from tests.diag_helpers import evidence

    ev = evidence(cpu_avg=96, cpu_high=1.0)
    engine = DiagnosticEngine(lambda: ev, lambda: load_settings({"UNSTUCK_DATA_DIR": "x"}))
    engine.min_sampling_s = engine.evidence_wait_s = 0
    local, english = engine.diagnose("slow", lang), engine.diagnose("slow", "en")
    assert local.issue_category is english.issue_category
    assert local.english_caption == english.explanation and english.english_caption is None
    numbers = set(re.findall(r"\d+", english.explanation))
    assert numbers <= set(re.findall(r"\d+", local.explanation))  # same facts in both languages
    assert local.explanation != english.explanation


def test_settings_validate_voice_options() -> None:
    from app.core.errors import ConfigError

    s = load_settings({"UNSTUCK_DATA_DIR": "x"})
    assert s.voice_stt_model == "base" and not s.voice_speak_replies and not s.gemini_live_enabled
    assert load_settings({"UNSTUCK_VOICE_MODEL": "SMALL"}).voice_stt_model == "small"
    with pytest.raises(ConfigError):
        load_settings({"UNSTUCK_VOICE_MODEL": "large-v3"})


@pytest.mark.parametrize(("text", "key"), [
    ("Hi", "chat.greeting"), ("hello there", "chat.greeting"), ("Good morning!", "chat.greeting"),
    ("ආයුබෝවන්", "chat.greeting"), ("வணக்கம்", "chat.greeting"),
    ("thanks", "chat.thanks"), ("Thank you so much", "chat.thanks"), ("ස්තූතියි", "chat.thanks"), ("நன்றி", "chat.thanks"),
    ("what can you do?", "chat.help"), ("who are you", "chat.help"), ("bye", "chat.bye"), ("ok", "chat.prompt"),
    # anything that describes a problem is diagnosed, even with a greeting
    ("hi my laptop is slow", None), ("Hello, my wifi keeps disconnecting", None),
    ("My computer is acting weird", None), ("thanks but it is still slow", None),
])
def test_small_talk_gets_a_short_reply_and_problems_are_still_diagnosed(text: str, key: str | None) -> None:
    assert smalltalk_reply(text) == key


# ---- Sinhala/Tamil transcription with Gemini (fake provider: nothing is sent anywhere) -------------------
class FakeGeminiProvider:
    def __init__(self, text: str = "මගේ ලැප්ටොප් එක හරිම slow", error: Exception | None = None) -> None:
        self.text, self.error, self.calls, self.last_model = text, error, [], "gemini-3.5-flash-lite"

    def transcribe_audio(self, wav: bytes, prompt: str) -> str:
        self.calls.append((wav, prompt))
        if self.error is not None:
            raise self.error
        return self.text


def gemini_service(enabled: bool = True, offline: bool = False, provider: FakeGeminiProvider | None = None):  # noqa: ANN201
    from app.voice.gemini_stt import GeminiRecognizer

    settings = load_settings({"UNSTUCK_DATA_DIR": "x", "GEMINI_API_KEY": "k" * 39,
                              "GEMINI_STT_ENABLED": str(enabled).lower(), "UNSTUCK_OFFLINE_MODE": str(offline).lower()})
    provider = provider or FakeGeminiProvider()
    service, recognizer, audit = make_service(settings, gemini=GeminiRecognizer(lambda: settings, lambda s: provider))
    return service, recognizer, audit, provider


def test_gemini_transcribes_sinhala_when_enabled_and_the_clip_is_discarded() -> None:
    import wave
    import io

    service, recognizer, audit, provider = gemini_service()
    clip = AudioClip(pcm=speech_pcm())
    transcript = service.transcribe(clip, "si")
    assert transcript.text == "මගේ ලැප්ටොප් එක හරිම slow" and not transcript.is_local
    assert transcript.engine == "Gemini (gemini-3.5-flash-lite, cloud)" and recognizer.calls == []
    [(wav, prompt)] = provider.calls
    with wave.open(io.BytesIO(wav)) as w:  # a valid 16 kHz mono WAV, built in memory
        assert (w.getframerate(), w.getnchannels(), w.getsampwidth()) == (16000, 1, 2)
    assert "Sinhala script" in prompt and clip.pcm == b""
    assert audit.events[-1][1]["local"] is False and "මගේ" not in str(audit.events)  # the words are not logged
    assert service.support("si").input is SupportLevel.SUPPORTED and service.input_engine_name("si") == "Gemini (cloud)"


@pytest.mark.parametrize(("enabled", "offline", "lang"), [(False, False, "si"), (True, True, "si"), (True, False, "en")])
def test_gemini_is_off_by_default_offline_and_for_english(enabled: bool, offline: bool, lang: str) -> None:
    service, recognizer, _, provider = gemini_service(enabled=enabled, offline=offline)
    service.transcribe(AudioClip(pcm=speech_pcm()), lang)
    assert provider.calls == [] and recognizer.calls  # transcribed on this laptop
    assert not load_settings({"UNSTUCK_DATA_DIR": "x"}).gemini_stt_enabled


def test_gemini_failure_falls_back_to_local_transcription() -> None:
    from app.ai.base import AIProviderError

    service, recognizer, _, provider = gemini_service(provider=FakeGeminiProvider(error=AIProviderError("429 quota")))
    transcript = service.transcribe(AudioClip(pcm=speech_pcm()), "si")
    assert provider.calls and recognizer.calls and transcript.engine == recognizer.name


def test_gemini_singlish_answer_is_accepted() -> None:
    # Sri Lankans often speak Singlish; the diagnosis understands it, so it isn't "unclear".
    service, _, _, _ = gemini_service(provider=FakeGeminiProvider(text="mage computer eka slow"))
    assert service.transcribe(AudioClip(pcm=speech_pcm()), "si").text == "mage computer eka slow"
