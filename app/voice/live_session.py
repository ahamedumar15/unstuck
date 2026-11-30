"""One Gemini Live conversation for Voice Mode (hands-free, ChatGPT-style): English, Sinhala or Tamil.

Roles: Gemini Live only *hears* (it returns the words you said) and *speaks* (it reads out the text it
is given). Unstuck's rules still decide the cause and the fix, so the model's own answers are thrown
away: it is told to reply "OK" to anything you say, and that reply is never played.

How it works, learned in the 2026-11-27 spike:
- Audio must be streamed in small chunks as it is recorded; one big block is never answered.
- Live's server detects the end of your turn by itself. The first sign of the model's reply means the
  transcription of your turn is complete.
- ``say(text)`` sends ``SAY: <text>``; the model reads it back word for word (25/25 words, ~0.5 s to
  the first audio). Says are queued and sent one at a time, after the previous model turn finishes.
- The server only ends a turn when the sentence would have finished playing (~real time). New input
  (text or speech) during a turn is a barge-in: it sends ``interrupted`` and an end-of-turn for the old
  sentence within ~0.3 s, then answers the new input. So after an interruption the next say is sent at
  once, and the extra end-of-turn it causes is counted (``_stale``) and not mistaken for the new one.

Privacy: while a session is open, microphone audio (only while the app is listening) and the text to
be spoken are sent to Google. Nothing is stored. Never used in offline mode or without a key.

Callbacks (``on_user_text``, ``on_audio``, ``on_closed``) run on the session's own thread.
"""

from __future__ import annotations

import asyncio
import logging
import re
import threading
from collections.abc import Callable
from typing import Any

from app.config import Settings
from app.voice.models import VoiceError

logger = logging.getLogger(__name__)

FALLBACK_MODEL = "gemini-3.1-flash-live-preview"  # tried if the configured Live model can't connect
CONNECT_TIMEOUT_S = 12.0
# BCP-47 codes for the languages Unstuck speaks: telling Live which one to expect fixes most wrong-script guesses
# (measured 2026-11-27: Sinhala CER 24% -> 11%, Tamil 5% -> 6%).
LANGUAGE_CODES = {"en": "en-US", "si": "si-LK", "ta": "ta-IN"}
SYSTEM = ("You are the voice of a laptop helper called Unstuck. Never invent facts. A message that starts "
          "with SAY: must be read aloud exactly as written, in a calm, friendly voice, with nothing added "
          "and without saying 'SAY'. Anything else the user says gets the one-word reply: OK.")


def _status_code(exc: Exception) -> int | None:
    code = getattr(exc, "code", None)
    if isinstance(code, int):
        return code
    match = re.match(r"\s*(\d{3})\b", str(exc))
    return int(match.group(1)) if match else None


def friendly_error(exc: Exception) -> str:
    code = _status_code(exc)
    return {
        400: "Gemini Live rejected the request",
        401: "the API key was rejected",
        403: "this key has no access to Gemini Live",
        404: "the Live model is not available to this key",
        429: "the free-tier quota for Gemini Live is used up or not offered for this key",
    }.get(code or 0, f"Gemini Live failed ({type(exc).__name__})")


class LiveVoiceSession:
    def __init__(self, settings: Callable[[], Settings], *, on_user_text: Callable[[str], None],
                 on_audio: Callable[[bytes], None], on_closed: Callable[[VoiceError | None], None],
                 client_factory: Callable[[str], Any] | None = None, language: str = "en") -> None:
        self._settings = settings
        self.language = language  # en | si | ta: the language the user speaks (chosen in the chat popup)
        self._on_user_text = on_user_text
        self._on_audio = on_audio
        self._on_closed = on_closed
        self._client_factory = client_factory
        self.model: str | None = None
        self._thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._ready = threading.Event()
        self._start_error: VoiceError | None = None
        self._failure: VoiceError | None = None  # set when something we started in the background failed
        self._closing = False
        # state below is touched only on the session's loop
        self._audio_q: asyncio.Queue[bytes] | None = None
        self._stop: asyncio.Event | None = None
        self._say_q: list[str] = []
        self._heard: list[str] = []
        self._session: Any = None
        self._user_turn_open = False  # the model is replying to what the user said (reply is discarded)
        self._say_open = False  # the model is speaking text we gave it
        self._draining = False  # speech was cancelled: drop its audio until the server ends that turn
        self._stale = 0  # end-of-turns still owed for interrupted sentences (a new say was sent over them)
        self._outstanding = 0  # says given to us and not yet finished or cancelled (any thread)
        self._count_lock = threading.Lock()

    # ------------------------------------------------------------------ public (any thread)
    @property
    def speaking(self) -> bool:
        """True while there is text waiting to be spoken or being spoken."""
        with self._count_lock:
            return self._outstanding > 0

    def _add(self, n: int) -> None:
        with self._count_lock:
            self._outstanding = max(0, self._outstanding + n)

    def start(self) -> None:
        """Connect (blocking; run on a worker thread). Raises ``VoiceError``."""
        if self._thread is not None:
            raise RuntimeError("session already started")
        self._thread = threading.Thread(target=lambda: asyncio.run(self._main()), name="unstuck-live", daemon=True)
        self._thread.start()
        if not self._ready.wait(CONNECT_TIMEOUT_S):
            self.close()
            raise VoiceError("live_disconnected", "Gemini Live did not answer in time")
        if self._start_error is not None:
            raise self._start_error

    def send_audio(self, pcm: bytes) -> None:
        """16 kHz 16-bit mono microphone audio, in small chunks as it is recorded."""
        self._post(lambda: self._audio_q.put_nowait(pcm) if self._audio_q is not None else None)

    def say(self, text: str) -> None:
        """Speak ``text`` aloud, after anything already queued."""
        if text.strip():
            self._add(1)
            self._post(lambda: self._queue_say(text.strip()))

    def cancel_speech(self) -> None:
        """Interrupt: forget what is queued and drop the audio of the sentence being spoken."""
        self._post(self._cancel)

    def close(self) -> None:
        """Stop the session. Does not wait: the server's goodbye can take seconds and this runs on the UI thread;
        the session's own thread (a daemon) finishes closing in the background."""
        self._closing = True
        self._post(lambda: self._stop.set() if self._stop is not None else None)

    def _post(self, fn: Callable[[], Any]) -> None:
        loop = self._loop
        if loop is not None and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(fn)
            except RuntimeError:  # the loop closed between the check and the call
                pass

    # ------------------------------------------------------------------ session loop
    def _client(self):  # noqa: ANN202
        key = self._settings().gemini_api_key
        if key is None:
            raise VoiceError("live_unavailable", "no Gemini API key")
        if self._client_factory is not None:
            return self._client_factory(key.get_secret_value())
        from google import genai

        # Live models are only listed on the beta API; the SDK's default (v1) can't see them.
        return genai.Client(api_key=key.get_secret_value(), http_options={"api_version": "v1beta"})

    async def _main(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._audio_q, self._stop = asyncio.Queue(), asyncio.Event()
        error: VoiceError | None = None
        try:
            from google.genai import types

            client = self._client()
            config = types.LiveConnectConfig(
                response_modalities=[types.Modality.AUDIO],
                input_audio_transcription=types.AudioTranscriptionConfig(
                    language_codes=[LANGUAGE_CODES[self.language]] if self.language in LANGUAGE_CODES else None),
                system_instruction=SYSTEM)
            wanted = self._settings().gemini_voice_model.strip()
            last: Exception | None = None
            for model in dict.fromkeys(m for m in (wanted, FALLBACK_MODEL) if m):
                try:
                    async with client.aio.live.connect(model=model, config=config) as session:
                        self.model = model
                        self._session = session
                        self._ready.set()
                        await self._serve(session)
                    last = None
                    break
                except VoiceError:
                    raise
                except Exception as exc:
                    last = exc
                    if self._ready.is_set():  # it had connected, then dropped: don't switch models mid-conversation
                        break
                    logger.info("Gemini Live model %s not used: %s", model, friendly_error(exc))
            if last is not None:
                if self._ready.is_set():
                    error = VoiceError("live_disconnected", "the Gemini Live session disconnected")
                else:
                    raise VoiceError("live_unavailable", friendly_error(last)) from last
            if error is None and self._failure is not None:  # stopped because sending text to speak failed
                error = self._failure
        except VoiceError as exc:
            error = exc
        except Exception as exc:  # never let a thread die silently
            logger.exception("Gemini Live session failed")
            error = VoiceError("live_unavailable", friendly_error(exc))
        finally:
            self._add(-self._outstanding)
            if not self._ready.is_set():
                self._start_error = error
                self._ready.set()
            elif not self._closing:
                self._on_closed(error)

    async def _serve(self, session: Any) -> None:
        from google.genai import types

        async def pump() -> None:
            while True:
                data = await self._audio_q.get()
                await session.send_realtime_input(audio=types.Blob(data=data, mime_type="audio/pcm;rate=16000"))

        async def receive() -> None:
            while True:  # receive() ends after every model turn; start it again for the next one
                async for message in session.receive():
                    await self._handle(session, message)

        tasks = [asyncio.create_task(pump()), asyncio.create_task(receive()), asyncio.create_task(self._stop.wait())]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()  # re-raise a failure from pump / receive
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    # ------------------------------------------------------------------ messages
    async def _handle(self, session: Any, message: Any) -> None:
        if getattr(message, "go_away", None) is not None:
            raise VoiceError("live_disconnected", "Gemini Live is closing the session")
        content = message.server_content
        if content is None:
            return
        if content.input_transcription is not None and content.input_transcription.text:
            self._heard.append(content.input_transcription.text)
        reply_started = bool(content.model_turn) or bool(content.output_transcription)
        if self._say_open or self._draining:
            if self._say_open and not self._draining:  # while draining, audio is the tail of a cancelled sentence
                for part in (content.model_turn.parts or []) if content.model_turn else []:
                    data = part.inline_data.data if part.inline_data else None
                    if data:
                        self._on_audio(data)
        elif self._heard and (reply_started or content.turn_complete or content.generation_complete):
            # The model started answering, so the user's turn is over: the transcription is complete.
            text, self._heard = "".join(self._heard).strip(), []
            self._user_turn_open = True
            if text:
                self._on_user_text(text)
        if content.turn_complete:
            await self._turn_complete(session)

    async def _turn_complete(self, session: Any) -> None:
        if self._stale:  # the interrupted sentence has ended; the say that interrupted it is still going
            self._stale -= 1
            self._draining = False
            return
        if self._say_open:
            self._add(-1)  # that sentence has been spoken
        self._user_turn_open = self._say_open = self._draining = False
        await self._send_next(session)

    # ------------------------------------------------------------------ speaking
    def _queue_say(self, text: str) -> None:
        self._say_q.append(text)
        if not (self._say_open or self._user_turn_open) and self._session is not None:
            task = asyncio.get_running_loop().create_task(self._send_next(self._session))
            task.add_done_callback(self._say_task_done)

    def _say_task_done(self, task: asyncio.Task) -> None:
        """Nobody awaits the task that sends a reply to be spoken, so a failure would vanish and the session
        would look busy. Treat it as the connection failing: end the session and report it."""
        if task.cancelled() or task.exception() is None:
            return
        logger.warning("Could not send a reply to be spoken: %s", task.exception())
        self._failure = VoiceError("live_disconnected", "Unstuck could not speak: the voice connection failed")
        if self._stop is not None:
            self._stop.set()

    async def _send_next(self, session: Any) -> None:
        if not self._say_q or self._say_open or self._user_turn_open:
            return
        text = self._say_q.pop(0)
        if self._draining:  # sending over a cancelled sentence interrupts it: one more end-of-turn is coming
            self._stale += 1
        self._say_open = True
        await session.send_realtime_input(text="SAY: " + text)

    def _cancel(self) -> None:
        self._add(-len(self._say_q) - (1 if self._say_open else 0))
        self._say_q.clear()
        if self._say_open:
            self._say_open, self._draining = False, True  # the rest of this sentence is dropped as it arrives
