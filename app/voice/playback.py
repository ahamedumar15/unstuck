"""Plays raw 16-bit mono PCM (the Gemini Live voice) through the default Windows speaker.

Audio only ever lives in memory: chunks are queued, merged into ~0.3 s blocks and handed to winmm
``waveOut``. ``stop()`` drops everything queued and silences the device at once (interrupting Unstuck).
"""

from __future__ import annotations

import ctypes
import queue
import threading
import time
from collections import deque
from ctypes import wintypes

from app.voice.microphone import (
    CALLBACK_NULL,
    MMSYSERR_NOERROR,
    WAVE_FORMAT_PCM,
    WAVE_MAPPER,
    WAVEFORMATEX,
    WAVEHDR,
    WHDR_DONE,
)
from app.voice.models import AudioClip, VoiceError

SAMPLE_RATE = 24000  # what Gemini Live sends
BLOCK_BYTES = int(SAMPLE_RATE * 2 * 0.3)  # merge queued chunks up to ~0.3 s per device buffer
MAX_IN_FLIGHT = 6  # device buffers queued at once; the rest wait in memory (so stop() can drop them)


def _winmm_out():  # noqa: ANN202
    winmm = ctypes.windll.winmm
    hwave, phdr = wintypes.HANDLE, ctypes.POINTER(WAVEHDR)
    winmm.waveOutOpen.argtypes = [ctypes.POINTER(wintypes.HANDLE), wintypes.UINT, ctypes.POINTER(WAVEFORMATEX),
                                  ctypes.c_size_t, ctypes.c_size_t, wintypes.DWORD]
    for name in ("waveOutPrepareHeader", "waveOutWrite", "waveOutUnprepareHeader"):
        getattr(winmm, name).argtypes = [hwave, phdr, wintypes.UINT]
    for name in ("waveOutReset", "waveOutClose"):
        getattr(winmm, name).argtypes = [hwave]
    for fn in (winmm.waveOutOpen, winmm.waveOutPrepareHeader, winmm.waveOutWrite, winmm.waveOutUnprepareHeader,
               winmm.waveOutReset, winmm.waveOutClose):
        fn.restype = wintypes.UINT
    return winmm


class PcmPlayer:
    """Queue-based speaker output on its own thread. ``play`` never blocks."""

    def __init__(self, sample_rate: int = SAMPLE_RATE) -> None:
        self.sample_rate = sample_rate
        self.error: VoiceError | None = None
        self._queue: queue.Queue[bytes] = queue.Queue()
        self._lock = threading.Lock()
        self._outstanding = 0  # chunks queued or playing
        self._level = 0.0
        self._drop = threading.Event()  # stop(): drop the queue and reset the device
        self._closing = threading.Event()
        self._closed = False  # close() was called: late audio must not reopen the speaker
        self._thread: threading.Thread | None = None

    # ------------------------------------------------------------------ public (any thread)
    def warm(self) -> None:
        """Open the speaker ahead of time (the first open takes about half a second)."""
        if self._closed:
            return
        if self._thread is None or not self._thread.is_alive():
            self._closing.clear()
            self._thread = threading.Thread(target=self._run, name="unstuck-speaker", daemon=True)
            self._thread.start()

    def play(self, pcm: bytes) -> None:
        if not pcm or self.error is not None or self._closed:
            return
        self.warm()
        with self._lock:
            self._outstanding += 1
        self._queue.put(pcm)

    def stop(self) -> None:
        """Interrupt: drop everything queued and silence the speaker now."""
        self._drop.set()
        self._flush_queue()

    def close(self) -> None:
        """Stop for good. Does not wait for the worker (a daemon) to close the device: this runs on the UI thread."""
        self._closed = True
        self._closing.set()
        self._flush_queue()

    @property
    def busy(self) -> bool:
        with self._lock:
            return self._outstanding > 0

    @property
    def level(self) -> float:
        """Loudness (0..1) of the block now playing, for the orb."""
        return self._level if self.busy else 0.0

    # ------------------------------------------------------------------ worker
    def _flush_queue(self) -> None:
        dropped = 0
        while True:
            try:
                self._queue.get_nowait()
                dropped += 1
            except queue.Empty:
                break
        with self._lock:
            self._outstanding = max(0, self._outstanding - dropped)

    def _finished(self, chunks: int) -> None:
        with self._lock:
            self._outstanding = max(0, self._outstanding - chunks)

    def _run(self) -> None:
        winmm = _winmm_out()
        fmt = WAVEFORMATEX(WAVE_FORMAT_PCM, 1, self.sample_rate, self.sample_rate * 2, 2, 16, 0)
        handle = wintypes.HANDLE()
        if winmm.waveOutOpen(ctypes.byref(handle), WAVE_MAPPER, ctypes.byref(fmt), 0, 0, CALLBACK_NULL) != MMSYSERR_NOERROR:
            self.error = VoiceError("speaker_failed", "could not open the speaker")
            self._flush_queue()
            return
        in_flight: deque[tuple[WAVEHDR, ctypes.Array, int]] = deque()  # header, buffer, chunks in it

        def release(hdr: WAVEHDR, buf: ctypes.Array, chunks: int) -> None:
            winmm.waveOutUnprepareHeader(handle, ctypes.byref(hdr), ctypes.sizeof(hdr))
            ctypes.memset(buf, 0, len(buf))  # don't leave the voice lying around in memory
            self._finished(chunks)

        def reap(everything: bool = False) -> None:
            while in_flight and (everything or in_flight[0][0].dwFlags & WHDR_DONE):
                release(*in_flight.popleft())

        try:
            while not self._closing.is_set():
                if self._drop.is_set():
                    winmm.waveOutReset(handle)  # marks every queued buffer done
                    reap(everything=True)
                    self._flush_queue()
                    self._drop.clear()
                reap()
                try:
                    block, chunks = self._queue.get(timeout=0.02), 1
                except queue.Empty:
                    continue
                while len(block) < BLOCK_BYTES:  # merge what is already waiting
                    try:
                        block += self._queue.get_nowait()
                        chunks += 1
                    except queue.Empty:
                        break
                while len(in_flight) >= MAX_IN_FLIGHT and not self._closing.is_set() and not self._drop.is_set():
                    reap()
                    time.sleep(0.01)
                if self._drop.is_set() or self._closing.is_set():
                    self._finished(chunks)
                    continue
                buf = ctypes.create_string_buffer(block, len(block))
                hdr = WAVEHDR()
                hdr.lpData = ctypes.cast(buf, ctypes.c_void_p)
                hdr.dwBufferLength = len(block)
                winmm.waveOutPrepareHeader(handle, ctypes.byref(hdr), ctypes.sizeof(hdr))
                self._level = AudioClip(pcm=block).peak
                if winmm.waveOutWrite(handle, ctypes.byref(hdr), ctypes.sizeof(hdr)) != MMSYSERR_NOERROR:
                    release(hdr, buf, chunks)
                    continue
                in_flight.append((hdr, buf, chunks))
        finally:
            winmm.waveOutReset(handle)
            reap(everything=True)
            winmm.waveOutClose(handle)
