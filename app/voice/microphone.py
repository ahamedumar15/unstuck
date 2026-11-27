"""Microphone capture with the Windows multimedia API (winmm, via ctypes; no extra packages).

- Records 16 kHz mono 16-bit PCM into memory only. Nothing is written to disk.
- Checks Windows' microphone privacy switches first, because when desktop apps are blocked
  Windows still opens the device but delivers silence.
- Recording stops automatically after ``MAX_SECONDS``.
"""

from __future__ import annotations

import ctypes
import logging
import sys
import threading
import time
from collections import deque
from collections.abc import Callable
from ctypes import wintypes
from enum import StrEnum
from typing import Protocol

from app.voice.models import SAMPLE_RATE, AudioClip, VoiceError

logger = logging.getLogger(__name__)

MAX_SECONDS = 30.0
BUFFER_SECONDS = 0.1
BUFFERS = 8

CONSENT_KEY = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"


class Permission(StrEnum):
    ALLOWED = "allowed"
    DENIED = "denied"  # Windows privacy settings block microphone access for desktop apps
    UNKNOWN = "unknown"


def microphone_permission() -> Permission:
    """Read Windows' microphone privacy switches (global and "desktop apps"), user and machine policy."""
    if sys.platform != "win32":
        return Permission.UNKNOWN
    import winreg

    def value(root: int, path: str) -> str | None:
        try:
            with winreg.OpenKey(root, path) as key:
                return str(winreg.QueryValueEx(key, "Value")[0])
        except OSError:
            return None

    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for path in (CONSENT_KEY, CONSENT_KEY + r"\NonPackaged"):
            if (value(root, path) or "").lower() == "deny":
                return Permission.DENIED
    return Permission.ALLOWED


class Recorder(Protocol):
    def start(self) -> None: ...

    def stop(self) -> AudioClip: ...

    def cancel(self) -> None: ...

    @property
    def level(self) -> float: ...  # 0..1, loudness of the latest audio (for the level meter)

    @property
    def elapsed_s(self) -> float: ...

    @property
    def recording(self) -> bool: ...


# ---- winmm --------------------------------------------------------------------------------------------
WAVE_MAPPER = 0xFFFFFFFF
WAVE_FORMAT_PCM = 1
CALLBACK_NULL = 0
WHDR_DONE = 0x1
MMSYSERR_NOERROR, MMSYSERR_BADDEVICEID, MMSYSERR_ALLOCATED, MMSYSERR_NODRIVER = 0, 2, 4, 6


class WAVEFORMATEX(ctypes.Structure):
    _fields_ = [("wFormatTag", wintypes.WORD), ("nChannels", wintypes.WORD), ("nSamplesPerSec", wintypes.DWORD),
                ("nAvgBytesPerSec", wintypes.DWORD), ("nBlockAlign", wintypes.WORD),
                ("wBitsPerSample", wintypes.WORD), ("cbSize", wintypes.WORD)]


class WAVEHDR(ctypes.Structure):
    pass


WAVEHDR._fields_ = [("lpData", ctypes.c_void_p), ("dwBufferLength", wintypes.DWORD),  # noqa: SLF001
                    ("dwBytesRecorded", wintypes.DWORD), ("dwUser", ctypes.c_size_t), ("dwFlags", wintypes.DWORD),
                    ("dwLoops", wintypes.DWORD), ("lpNext", ctypes.POINTER(WAVEHDR)), ("reserved", ctypes.c_size_t)]


def _winmm():  # noqa: ANN202
    """winmm with explicit prototypes (WAVE_MAPPER does not fit a C int)."""
    winmm = ctypes.windll.winmm
    hwave, phdr = wintypes.HANDLE, ctypes.POINTER(WAVEHDR)
    winmm.waveInOpen.argtypes = [ctypes.POINTER(wintypes.HANDLE), wintypes.UINT, ctypes.POINTER(WAVEFORMATEX),
                                 ctypes.c_size_t, ctypes.c_size_t, wintypes.DWORD]
    for name in ("waveInPrepareHeader", "waveInAddBuffer", "waveInUnprepareHeader"):
        getattr(winmm, name).argtypes = [hwave, phdr, wintypes.UINT]
    for name in ("waveInStart", "waveInStop", "waveInReset", "waveInClose"):
        getattr(winmm, name).argtypes = [hwave]
    for fn in (winmm.waveInOpen, winmm.waveInPrepareHeader, winmm.waveInAddBuffer, winmm.waveInUnprepareHeader,
               winmm.waveInStart, winmm.waveInStop, winmm.waveInReset, winmm.waveInClose):
        fn.restype = wintypes.UINT
    return winmm


def input_device_count() -> int:
    if sys.platform != "win32":
        return 0
    try:
        return int(ctypes.windll.winmm.waveInGetNumDevs())
    except OSError:
        return 0


class WinmmRecorder:
    """Records from the default Windows microphone into memory."""

    def __init__(self, max_seconds: float = MAX_SECONDS, clock: Callable[[], float] = time.monotonic,
                 on_chunk: Callable[[bytes], None] | None = None) -> None:
        self.max_seconds = max_seconds
        self._clock = clock
        self._on_chunk = on_chunk  # streaming (voice mode): chunks are handed on as they arrive, never kept
        self._chunks: list[bytes] = []
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._started_at = 0.0
        self._level = 0.0
        self._error: VoiceError | None = None
        self._ready = threading.Event()

    # ------------------------------------------------------------------ public
    def start(self) -> None:
        if microphone_permission() is Permission.DENIED:
            raise VoiceError("mic_permission", "Windows privacy settings block the microphone for desktop apps")
        if input_device_count() == 0:
            raise VoiceError("no_microphone", "no audio input device")
        self._chunks, self._level, self._error = [], 0.0, None
        self._stop.clear()
        self._ready.clear()
        self._thread = threading.Thread(target=self._run, name="unstuck-microphone", daemon=True)
        self._thread.start()
        self._ready.wait(3.0)
        if self._error is not None:
            raise self._error

    def stop(self) -> AudioClip:
        self._finish()
        if self._error is not None:
            raise self._error
        with self._lock:
            pcm = b"".join(self._chunks)
            self._chunks = []
        return AudioClip(pcm=pcm, sample_rate=SAMPLE_RATE)

    def cancel(self) -> None:
        self._finish()
        with self._lock:
            self._chunks = []  # the recording is dropped, never kept

    @property
    def level(self) -> float:
        return self._level

    @property
    def elapsed_s(self) -> float:
        return self._clock() - self._started_at if self.recording else 0.0

    @property
    def recording(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    # ------------------------------------------------------------------ worker
    def _finish(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(3.0)
        self._thread = None

    def _keep(self, data: bytes) -> None:
        if self._on_chunk is not None:
            self._on_chunk(data)
            return
        with self._lock:
            self._chunks.append(data)

    def _run(self) -> None:
        winmm = _winmm()
        fmt = WAVEFORMATEX(WAVE_FORMAT_PCM, 1, SAMPLE_RATE, SAMPLE_RATE * 2, 2, 16, 0)
        handle = wintypes.HANDLE()
        code = winmm.waveInOpen(ctypes.byref(handle), WAVE_MAPPER, ctypes.byref(fmt), 0, 0, CALLBACK_NULL)
        if code != MMSYSERR_NOERROR:
            self._error = {
                MMSYSERR_ALLOCATED: VoiceError("mic_busy", "the microphone is in use"),
                MMSYSERR_BADDEVICEID: VoiceError("no_microphone", "no audio input device"),
                MMSYSERR_NODRIVER: VoiceError("no_microphone", "no audio driver"),
            }.get(code, VoiceError("mic_failed", "could not open the microphone", detail=f"winmm error {code}"))
            self._ready.set()
            return
        size = int(SAMPLE_RATE * 2 * BUFFER_SECONDS)
        buffers = [ctypes.create_string_buffer(size) for _ in range(BUFFERS)]
        headers = [WAVEHDR() for _ in range(BUFFERS)]
        try:
            for buf, hdr in zip(buffers, headers, strict=True):
                hdr.lpData = ctypes.cast(buf, ctypes.c_void_p)
                hdr.dwBufferLength = size
                winmm.waveInPrepareHeader(handle, ctypes.byref(hdr), ctypes.sizeof(hdr))
                winmm.waveInAddBuffer(handle, ctypes.byref(hdr), ctypes.sizeof(hdr))
            winmm.waveInStart(handle)
            self._started_at = self._clock()
            self._ready.set()
            queue = deque(range(BUFFERS))  # Windows fills buffers in the order they were queued
            while not self._stop.is_set() and self._clock() - self._started_at < self.max_seconds:
                while headers[queue[0]].dwFlags & WHDR_DONE:
                    i = queue.popleft()
                    hdr = headers[i]
                    data = ctypes.string_at(buffers[i], hdr.dwBytesRecorded)
                    self._keep(data)
                    self._level = AudioClip(pcm=data).peak
                    hdr.dwFlags &= ~WHDR_DONE
                    hdr.dwBytesRecorded = 0
                    winmm.waveInAddBuffer(handle, ctypes.byref(hdr), ctypes.sizeof(hdr))
                    queue.append(i)
                time.sleep(0.02)
            winmm.waveInStop(handle)
            winmm.waveInReset(handle)  # returns pending buffers (marked done), still in queue order
            for i in queue:
                hdr = headers[i]
                if hdr.dwFlags & WHDR_DONE and hdr.dwBytesRecorded:
                    self._keep(ctypes.string_at(buffers[i], hdr.dwBytesRecorded))
        except OSError as exc:
            self._error = VoiceError("mic_failed", "recording failed", detail=str(exc))
        finally:
            for hdr in headers:
                winmm.waveInUnprepareHeader(handle, ctypes.byref(hdr), ctypes.sizeof(hdr))
            winmm.waveInClose(handle)
            self._ready.set()
            for buf in buffers:
                ctypes.memset(buf, 0, size)  # don't leave speech lying around in memory
