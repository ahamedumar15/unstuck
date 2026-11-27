"""Voice layer: honest speech-output support, spoken replies, no stored audio, error texts.

All engines here are fakes or pure functions: tests never record from or speak on this laptop. Voice mode is
covered by test_voice_mode.py and test_live_session.py.
"""

from __future__ import annotations

import re
import threading
from pathlib import Path

import pytest

from app.config import load_settings
from app.voice import microphone, tts
from app.voice.conversation import is_fix_request, smalltalk_reply
from app.voice.models import AudioClip, SupportLevel, VoiceError
from app.voice.playback import PcmPlayer
from app.voice.service import VoiceService, error_message
from tests.fakes import FakeSynth, speech_pcm

ROOT = Path(__file__).resolve().parent.parent


class Audit:
    def __init__(self) -> None:
        self.events: list[tuple[str, dict]] = []

    def append(self, event, message, **kw):  # noqa: ANN001, ANN003, ANN201
        self.events.append((event, kw.get("details", {})))


def make_service(**kw):  # noqa: ANN003, ANN201
    audit = Audit()
    return VoiceService(tts=kw.pop("synth", FakeSynth()), audit=audit), audit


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
    service, _ = make_service(synth=FakeSynth({"en": "Microsoft Zira"}))
    en, si, ta = (service.support(lang) for lang in ("en", "si", "ta"))
    assert en.output is SupportLevel.SUPPORTED and en.output_voice == "Microsoft Zira" and not en.output_note
    assert si.output is SupportLevel.UNAVAILABLE and "No Sinhala voice is installed" in si.output_note
    assert ta.output is SupportLevel.UNAVAILABLE and "No Tamil voice" in ta.output_note


def test_speaking_without_a_voice_never_claims_audio() -> None:
    synth = FakeSynth({"en": "Microsoft Zira"})
    service, audit = make_service(synth=synth)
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


# ---- "fix it" never approves ------------------------------------------------------------------------------
@pytest.mark.parametrize(("text", "expected"), [
    ("Fix it", True), ("please fix it", True), ("Go ahead", True), ("fix this", True),
    ("හදන්න", True), ("කරුණාකර එය විසඳන්න", True), ("சரி செய்", True), ("தயவுசெய்து சரிசெய்யுங்கள்", True),
    ("fix my slow laptop", False),  # describes a problem: diagnose it
    ("My laptop is very slow", False), ("Can you fix the wifi that keeps disconnecting", False),
])
def test_fix_requests_are_recognised_in_three_languages(text: str, expected: bool) -> None:
    assert is_fix_request(text) is expected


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
                 ROOT / "app" / "ui" / "voice_mode.py", ROOT / "app" / "ui" / "components" / "voice_bar.py"]:
        assert not pattern.search(path.read_text(encoding="utf-8")), path.name


def test_a_closed_speaker_is_never_restarted_by_late_audio(monkeypatch: pytest.MonkeyPatch) -> None:
    """Second review: after Voice mode ended, a late chunk of the current sentence called play(), which reopened the
    speaker on a new thread that nothing closed. The worker is a stub here: no speaker is opened."""
    monkeypatch.setattr(PcmPlayer, "_run", lambda self: self._closing.wait(2))  # runs until closed, like the real one
    player = PcmPlayer()
    player.warm()
    worker = player._thread  # noqa: SLF001
    player.close()
    worker.join(2)  # the worker has ended
    player.play(b"\x01\x02" * 100)  # the late chunk
    player.warm()
    assert player._thread is worker and not player.busy  # noqa: SLF001 — no new worker, nothing queued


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


def test_settings_voice_options() -> None:
    s = load_settings({"UNSTUCK_DATA_DIR": "x"})
    assert not s.voice_speak_replies and not s.gemini_voice_mode_enabled and s.gemini_voice_model == "gemini-3.8-live"
    on = load_settings({"UNSTUCK_DATA_DIR": "x", "UNSTUCK_SPEAK_REPLIES": "true", "GEMINI_VOICE_MODE_ENABLED": "true"})
    assert on.voice_speak_replies and on.gemini_voice_mode_enabled
    # Whisper and the old cloud transcription settings are gone. Old .env files and saved preferences still load.
    old_env = {"UNSTUCK_DATA_DIR": "x", "UNSTUCK_VOICE_MODEL": "small", "GEMINI_LIVE_ENABLED": "true",
               "GEMINI_STT_ENABLED": "true"}
    assert load_settings(old_env) == s
    assert s.with_preferences({"voice_stt_model": "small", "gemini_live_enabled": True,
                               "gemini_stt_enabled": True}) == s


def test_voice_errors_are_explained_in_the_users_language() -> None:
    blocked = VoiceError("mic_permission", "blocked")
    assert "microphone" in error_message(blocked, "en").lower()
    assert error_message(blocked, "si") != error_message(blocked, "en")  # translated, not the English fallback
    assert error_message(VoiceError("live_disconnected", "the connection ended"), "en") == "the connection ended"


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
