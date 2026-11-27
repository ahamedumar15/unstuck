"""Stand-ins for Gemini Live, the streaming microphone and the speaker: voice-mode tests never record,
play or connect to anything real."""

from __future__ import annotations

from collections.abc import Callable

from app.voice.models import VoiceError


class FakeVoiceSession:
    """Same interface as ``LiveVoiceSession``. The test plays the user and the server with ``hear`` etc."""

    def __init__(self, settings, *, on_user_text, on_audio, on_closed, language: str = "en",  # noqa: ANN001
                 start_error: VoiceError | None = None) -> None:
        self.on_user_text, self.on_audio, self.on_closed = on_user_text, on_audio, on_closed
        self.language = language  # the language the controller opened this session for
        self.start_error = start_error
        self.model = "fake-live"
        self.audio: list[bytes] = []  # microphone chunks streamed to "Google"
        self.said: list[str] = []
        self.cancelled = 0
        self.closed = False
        self._speaking = False

    def start(self) -> None:
        if self.start_error is not None:
            raise self.start_error

    @property
    def speaking(self) -> bool:
        return self._speaking

    def send_audio(self, pcm: bytes) -> None:
        self.audio.append(pcm)

    def say(self, text: str) -> None:
        self.said.append(text)
        self._speaking = True

    def cancel_speech(self) -> None:
        self.cancelled += 1
        self._speaking = False

    def close(self) -> None:
        self.closed = True

    # ---- the test acts as the user / the server
    def hear(self, text: str) -> None:
        self.on_user_text(text)

    def finish_speaking(self) -> None:
        self._speaking = False

    def drop(self, error: VoiceError | None = None) -> None:
        self.on_closed(error)


class FakePlayer:
    def __init__(self) -> None:
        self.error: VoiceError | None = None
        self.busy = False
        self.level = 0.5
        self.played: list[bytes] = []
        self.stopped = 0
        self.closed = False
        self.warmed = False

    def warm(self) -> None:
        self.warmed = True

    def play(self, pcm: bytes) -> None:
        self.played.append(pcm)

    def stop(self) -> None:
        self.stopped += 1
        self.busy = False

    def close(self) -> None:
        self.closed = True


class FakeStreamRecorder:
    def __init__(self, on_chunk: Callable[[bytes], None], start_error: VoiceError | None = None) -> None:
        self.on_chunk = on_chunk
        self.start_error = start_error
        self.level = 0.4
        self.started = False
        self.cancelled = False

    def start(self) -> None:
        if self.start_error is not None:
            raise self.start_error
        self.started = True

    def cancel(self) -> None:
        self.cancelled = True
        self.started = False

    def emit(self, data: bytes = b"\x01\x02") -> None:  # the microphone delivers a chunk
        self.on_chunk(data)


class Made:
    """Everything the voice mode created, newest last. ``session`` etc. are the latest ones."""

    def __init__(self, start_error: VoiceError | None, mic_error: VoiceError | None) -> None:
        self.sessions: list[FakeVoiceSession] = []
        self.recorders: list[FakeStreamRecorder] = []
        self.players: list[FakePlayer] = []
        self.first_start_error, self.first_mic_error = start_error, mic_error

    session = property(lambda self: self.sessions[-1])
    recorder = property(lambda self: self.recorders[-1])
    player = property(lambda self: self.players[-1])


def install(popup, *, start_error: VoiceError | None = None, mic_error: VoiceError | None = None) -> Made:  # noqa: ANN001
    """Give the popup's voice mode fake engines; returns what it creates. Errors hit the first attempt only."""
    made = Made(start_error, mic_error)

    def session_factory(settings, **callbacks):  # noqa: ANN001, ANN003, ANN202
        error = made.first_start_error if not made.sessions else None
        made.sessions.append(FakeVoiceSession(settings, start_error=error, **callbacks))
        return made.sessions[-1]

    def recorder_factory(on_chunk):  # noqa: ANN001, ANN202
        error = made.first_mic_error if not made.recorders else None
        made.recorders.append(FakeStreamRecorder(on_chunk, start_error=error))
        return made.recorders[-1]

    def player_factory():  # noqa: ANN202
        made.players.append(FakePlayer())
        return made.players[-1]

    vm = popup.voice_mode
    vm._session_factory, vm._recorder_factory, vm._player_factory = (  # noqa: SLF001
        session_factory, recorder_factory, player_factory)
    return made
