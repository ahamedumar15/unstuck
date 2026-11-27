"""LiveVoiceSession against a fake Google client: nothing here touches the network."""

from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import pytest

from app.config import load_settings
from app.voice.live_session import FALLBACK_MODEL, LiveVoiceSession
from app.voice.models import VoiceError


def message(heard: str | None = None, audio: bytes | None = None, turn_complete: bool = False, go_away: bool = False):  # noqa: ANN201
    parts = [SimpleNamespace(inline_data=SimpleNamespace(data=audio))] if audio else None
    content = SimpleNamespace(
        input_transcription=SimpleNamespace(text=heard) if heard else None, output_transcription=None,
        model_turn=SimpleNamespace(parts=parts) if parts else None, turn_complete=turn_complete,
        generation_complete=False)
    return SimpleNamespace(server_content=content, go_away=object() if go_away else None)


class FakeLive:
    """The bits of ``client.aio.live`` the session uses. ``push`` feeds messages from any thread."""

    def __init__(self, fail_models: tuple[str, ...] = (), close_delay: float = 0.0) -> None:
        self.fail_models = fail_models
        self.close_delay = close_delay  # how long the server takes to say goodbye when the session closes
        self.fail_text_sends = False  # the connection broke: text to speak can no longer be sent
        self.models_tried: list[str] = []
        self.configs: list = []
        self.sent: list[dict] = []
        self.loop: asyncio.AbstractEventLoop | None = None
        self.queue: asyncio.Queue | None = None
        self.aio = SimpleNamespace(live=SimpleNamespace(connect=self.connect))

    def connect(self, model, config):  # noqa: ANN001, ANN201
        self.models_tried.append(model)
        self.configs.append(config)
        fake = self

        class Ctx:
            async def __aenter__(self):  # noqa: ANN204
                if model in fake.fail_models:
                    raise RuntimeError("404 model not available")
                fake.loop, fake.queue = asyncio.get_running_loop(), asyncio.Queue()
                return fake

            async def __aexit__(self, *exc):  # noqa: ANN002, ANN204
                if fake.close_delay:
                    await asyncio.sleep(fake.close_delay)
                return False

        return Ctx()

    async def send_realtime_input(self, **kw) -> None:  # noqa: ANN003
        if "text" in kw and self.fail_text_sends:
            raise ConnectionError("the websocket closed")
        self.sent.append(kw)

    async def receive(self):  # noqa: ANN201
        while True:  # like the SDK: ends after every model turn
            m = await self.queue.get()
            yield m
            if m.server_content is not None and m.server_content.turn_complete:
                return

    def push(self, *messages) -> None:  # noqa: ANN002
        for m in messages:
            self.loop.call_soon_threadsafe(self.queue.put_nowait, m)

    def said(self) -> list[str]:
        return [kw["text"] for kw in self.sent if "text" in kw]


def wait_for(condition, timeout: float = 3.0) -> None:  # noqa: ANN001
    end = time.time() + timeout
    while not condition():
        assert time.time() < end, "timed out waiting"
        time.sleep(0.01)


@pytest.fixture
def live():  # noqa: ANN201
    settings = load_settings({"UNSTUCK_DATA_DIR": "x", "GEMINI_API_KEY": "k" * 39})
    fake, texts, audio, closed = FakeLive(), [], [], []
    session = LiveVoiceSession(lambda: settings, on_user_text=texts.append, on_audio=audio.append,
                               on_closed=closed.append, client_factory=lambda key: fake)
    session.start()
    yield SimpleNamespace(session=session, fake=fake, texts=texts, audio=audio, closed=closed, settings=settings)
    session.close()


@pytest.mark.parametrize(("language", "code"), [("en", "en-US"), ("si", "si-LK"), ("ta", "ta-IN")])
def test_live_is_told_which_language_to_expect(language: str, code: str) -> None:
    """Measured 2026-11-27: telling Live the language fixes most wrong-script guesses (Sinhala CER 24% -> 11%)."""
    settings = load_settings({"UNSTUCK_DATA_DIR": "x", "GEMINI_API_KEY": "k" * 39})
    fake = FakeLive()
    session = LiveVoiceSession(lambda: settings, on_user_text=print, on_audio=print, on_closed=print,
                               client_factory=lambda key: fake, language=language)
    session.start()
    try:
        assert fake.configs[0].input_audio_transcription.language_codes == [code]
    finally:
        session.close()


def test_user_speech_is_returned_and_the_models_own_answer_is_discarded(live) -> None:  # noqa: ANN001
    live.fake.push(message(heard="My laptop "), message(heard="is slow"), message(audio=b"OK-voice"),
                   message(turn_complete=True))
    wait_for(lambda: live.texts)
    assert live.texts == ["My laptop is slow"] and live.audio == []  # its "OK" is never played
    assert live.session.model == "gemini-3.8-live" and not live.session.speaking


def test_say_sends_the_text_and_plays_the_voice_until_the_turn_ends(live) -> None:  # noqa: ANN001
    live.session.say("Close chrome.exe.")
    assert live.session.speaking
    wait_for(lambda: live.fake.said())
    assert live.fake.said() == ["SAY: Close chrome.exe."]
    live.fake.push(message(audio=b"voice-1"), message(audio=b"voice-2"), message(turn_complete=True))
    wait_for(lambda: not live.session.speaking)
    assert live.audio == [b"voice-1", b"voice-2"]


def test_says_are_spoken_one_at_a_time_in_order(live) -> None:  # noqa: ANN001
    live.session.say("First.")
    live.session.say("Second.")
    wait_for(lambda: live.fake.said())
    time.sleep(0.15)
    assert live.fake.said() == ["SAY: First."]  # the second waits for the first to finish
    live.fake.push(message(audio=b"a"), message(turn_complete=True))
    wait_for(lambda: len(live.fake.said()) == 2)
    assert live.fake.said() == ["SAY: First.", "SAY: Second."] and live.session.speaking
    live.fake.push(message(audio=b"b"), message(turn_complete=True))
    wait_for(lambda: not live.session.speaking)


def test_a_say_waits_for_the_models_reply_to_the_user_to_finish(live) -> None:  # noqa: ANN001
    live.fake.push(message(heard="slow laptop"), message(audio=b"OK"))
    wait_for(lambda: live.texts)
    live.session.say("Checking.")
    time.sleep(0.15)
    assert live.fake.said() == []  # the model is still answering the user's turn
    live.fake.push(message(turn_complete=True))
    wait_for(lambda: live.fake.said() == ["SAY: Checking."])


def test_cancel_speech_drops_the_queue_and_the_rest_of_the_sentence(live) -> None:  # noqa: ANN001
    live.session.say("A long sentence.")
    live.session.say("Never spoken.")
    wait_for(lambda: live.fake.said())
    live.fake.push(message(audio=b"part-1"))
    wait_for(lambda: live.audio == [b"part-1"])
    live.session.cancel_speech()
    wait_for(lambda: not live.session.speaking)  # silent at once, not when the server finishes
    live.fake.push(message(audio=b"part-2"))
    time.sleep(0.15)
    assert live.audio == [b"part-1"] and live.fake.said() == ["SAY: A long sentence."]


def test_after_an_interruption_the_next_say_is_sent_at_once_and_spoken_in_full(live) -> None:  # noqa: ANN001
    """The real server (measured 2026-11-27): a say sent over a running sentence interrupts it, ends the old
    turn within ~0.3 s, then speaks the new one and ends that turn too. Two end-of-turns, in that order."""
    live.session.say("A long sentence.")
    wait_for(lambda: live.fake.said())
    live.fake.push(message(audio=b"old-1"))
    wait_for(lambda: live.audio == [b"old-1"])
    live.session.cancel_speech()
    live.session.say("After the interruption.")  # does not wait for the old turn to run out
    wait_for(lambda: len(live.fake.said()) == 2)
    assert live.fake.said()[1] == "SAY: After the interruption." and live.session.speaking
    live.fake.push(message(audio=b"old-tail"), message(turn_complete=True))  # the old sentence ends
    time.sleep(0.15)
    assert live.audio == [b"old-1"] and live.session.speaking  # its tail is dropped; the new say is still going
    live.fake.push(message(audio=b"new-1"), message(audio=b"new-2"), message(turn_complete=True))
    wait_for(lambda: not live.session.speaking)
    assert live.audio == [b"old-1", b"new-1", b"new-2"]


def test_the_user_speaking_over_a_cancelled_sentence_is_heard(live) -> None:  # noqa: ANN001
    live.session.say("A long sentence.")
    wait_for(lambda: live.fake.said())
    live.session.cancel_speech()
    live.fake.push(message(turn_complete=True))  # the server ends the interrupted turn when the user talks
    live.fake.push(message(heard="What is wrong?"), message(audio=b"OK"), message(turn_complete=True))
    wait_for(lambda: live.texts)
    assert live.texts == ["What is wrong?"] and live.audio == []


def test_microphone_audio_is_streamed_as_16khz_pcm(live) -> None:  # noqa: ANN001
    live.session.send_audio(b"\x01\x02" * 100)
    wait_for(lambda: any("audio" in kw for kw in live.fake.sent))
    blob = next(kw["audio"] for kw in live.fake.sent if "audio" in kw)
    assert blob.mime_type == "audio/pcm;rate=16000" and blob.data == b"\x01\x02" * 100


def test_noise_without_words_is_not_a_user_turn(live) -> None:  # noqa: ANN001
    live.fake.push(message(audio=b"OK"), message(turn_complete=True))
    time.sleep(0.15)
    assert live.texts == []


def test_falls_back_to_the_second_model_when_the_first_is_not_available() -> None:
    settings = load_settings({"UNSTUCK_DATA_DIR": "x", "GEMINI_API_KEY": "k" * 39})
    fake = FakeLive(fail_models=("gemini-3.8-live",))
    session = LiveVoiceSession(lambda: settings, on_user_text=print, on_audio=print, on_closed=print,
                               client_factory=lambda key: fake)
    session.start()
    try:
        assert fake.models_tried == ["gemini-3.8-live", FALLBACK_MODEL] and session.model == FALLBACK_MODEL
    finally:
        session.close()


def test_start_fails_with_a_clear_error_when_no_model_connects() -> None:
    settings = load_settings({"UNSTUCK_DATA_DIR": "x", "GEMINI_API_KEY": "k" * 39})
    fake = FakeLive(fail_models=("gemini-3.8-live", FALLBACK_MODEL))
    session = LiveVoiceSession(lambda: settings, on_user_text=print, on_audio=print, on_closed=print,
                               client_factory=lambda key: fake)
    with pytest.raises(VoiceError) as err:
        session.start()
    assert err.value.code == "live_unavailable"


def test_start_fails_without_a_key() -> None:
    settings = load_settings({"UNSTUCK_DATA_DIR": "x"})
    session = LiveVoiceSession(lambda: settings, on_user_text=print, on_audio=print, on_closed=print)
    with pytest.raises(VoiceError) as err:
        session.start()
    assert err.value.code == "live_unavailable"


def test_the_server_closing_the_session_is_reported(live) -> None:  # noqa: ANN001
    live.fake.push(message(go_away=True))
    wait_for(lambda: live.closed)
    assert isinstance(live.closed[0], VoiceError) and live.closed[0].code == "live_disconnected"


def test_a_reply_that_cannot_be_sent_ends_the_session_with_an_error_instead_of_staying_busy(live) -> None:  # noqa: ANN001
    """Review S-b: the failure happened in a background task nobody awaited, so it was swallowed and the session
    looked busy ("Speaking") until the 60 s watchdog."""
    live.fake.fail_text_sends = True
    live.session.say("Close chrome.exe.")
    wait_for(lambda: live.closed)  # the orb can show an error at once
    assert isinstance(live.closed[0], VoiceError) and live.closed[0].code == "live_disconnected"
    assert not live.session.speaking


def test_closing_does_not_wait_for_a_slow_goodbye_from_the_server() -> None:
    """Review S-a: ending Voice mode called close() on the UI thread, which waited up to 3 s for the websocket to
    finish closing, so the window froze. Closing now returns at once and finishes in the background."""
    settings = load_settings({"UNSTUCK_DATA_DIR": "x", "GEMINI_API_KEY": "k" * 39})
    fake, closed = FakeLive(close_delay=2.0), []
    session = LiveVoiceSession(lambda: settings, on_user_text=print, on_audio=print, on_closed=closed.append,
                               client_factory=lambda key: fake)
    session.start()
    started = time.time()
    session.close()
    assert time.time() - started < 0.5
    time.sleep(0.1)
    assert closed == []  # still not reported as a failure


def test_closing_ourselves_is_not_reported_as_a_failure(live) -> None:  # noqa: ANN001
    live.session.close()
    time.sleep(0.1)
    assert live.closed == []
