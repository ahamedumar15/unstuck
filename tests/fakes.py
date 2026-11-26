"""Mocked system data for tests: a fully controllable SystemBackend and a fake clock."""

from __future__ import annotations

import socket
from dataclasses import dataclass, field
from pathlib import Path

from app.actions import temp_cleanup
from app.actions.models import ProcessIdentity

from app.monitoring.backend import (
    RawDisk,
    RawDiskIo,
    RawInterface,
    RawMemory,
    RawProcess,
    RawProcessSample,
)

GB = 1024**3
MB = 1024**2
ME = "LAPTOP\\jo"


class FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def proc(pid: int, name: str, cpu: float | None = 0.0, rss_mb: float | None = 100.0) -> RawProcess:
    return RawProcess(pid=pid, name=name, cpu_percent=cpu,
                      rss_bytes=None if rss_mb is None else int(rss_mb * MB),
                      memory_percent=None if rss_mb is None else rss_mb * MB / (16 * GB) * 100)


@dataclass
class FakeBackend:
    is_simulated: bool = False
    cpu: float = 37.0
    counts: tuple[int | None, int | None] = (8, 4)
    frequency: float | None = 2400.0
    mem: RawMemory = field(default_factory=lambda: RawMemory(16 * GB, 6 * GB, 10 * GB, 62.5))
    disk_list: list[RawDisk] = field(default_factory=lambda: [RawDisk("C:\\", 500 * GB, 200 * GB, 300 * GB)])
    disk_problems: list[str] = field(default_factory=list)
    io: RawDiskIo | None = field(default_factory=lambda: RawDiskIo(0, 0))
    procs: list[RawProcess] = field(default_factory=lambda: [
        proc(10, "Teams.exe", cpu=160.0, rss_mb=900),
        proc(11, "chrome.exe", cpu=40.0, rss_mb=1500),
        proc(12, "explorer.exe", cpu=8.0, rss_mb=150),
    ])
    restricted: int = 0
    statuses: dict[int, str] = field(default_factory=dict)
    scripts: dict[int, str] = field(default_factory=dict)  # pid → script file name (interpreters)
    ifaces: list[RawInterface] = field(default_factory=lambda: [
        RawInterface("Wi-Fi", True, 300.0, 0, 0, 0, 0),
    ])
    dns: dict[str, str] = field(default_factory=lambda: {"test.example": "198.51.100.1"})
    reachable: dict[str, float] = field(default_factory=lambda: {"198.51.100.1": 25.0, "1.1.1.1": 15.0,
                                                                 "8.8.8.8": 18.0})
    fail_pattern: list[bool] = field(default_factory=list)  # per attempt to the endpoint: True = fail
    raise_on: set[str] = field(default_factory=set)  # method names that raise
    status_calls: list[int] = field(default_factory=list)
    connect_calls: list[tuple[str, int]] = field(default_factory=list)
    closed: bool = False

    def _maybe_raise(self, name: str) -> None:
        if name in self.raise_on:
            raise RuntimeError(f"{name} unavailable")

    def cpu_percent(self) -> float:
        self._maybe_raise("cpu_percent")
        return self.cpu

    def cpu_counts(self) -> tuple[int | None, int | None]:
        return self.counts

    def cpu_frequency_mhz(self) -> float | None:
        return self.frequency

    def memory(self) -> RawMemory:
        self._maybe_raise("memory")
        return self.mem

    def disks(self) -> tuple[list[RawDisk], list[str]]:
        self._maybe_raise("disks")
        return list(self.disk_list), list(self.disk_problems)

    def disk_io(self) -> RawDiskIo | None:
        return self.io

    def processes(self) -> RawProcessSample:
        self._maybe_raise("processes")
        return RawProcessSample(processes=list(self.procs), restricted=self.restricted)

    def process_statuses(self, pids: list[int]) -> dict[int, str | None]:
        self.status_calls.extend(pids)
        return {pid: self.statuses.get(pid, "running") for pid in pids}

    def process_scripts(self, pids: list[int]) -> dict[int, str | None]:
        return {pid: self.scripts[pid] for pid in pids if pid in self.scripts}

    def close(self) -> None:
        self.closed = True

    def interfaces(self) -> list[RawInterface]:
        self._maybe_raise("interfaces")
        return list(self.ifaces)

    def resolve(self, host: str, timeout: float) -> str:
        if host in self.dns:
            return self.dns[host]
        if host.replace(".", "").isdigit():
            return host
        raise socket.gaierror(f"cannot resolve {host}")

    def tcp_connect(self, ip: str, port: int, timeout: float) -> float:
        self.connect_calls.append((ip, port))
        is_endpoint = ip not in ("1.1.1.1", "8.8.8.8")
        if is_endpoint and self.fail_pattern:
            if self.fail_pattern.pop(0):
                raise TimeoutError("timed out")
        if ip not in self.reachable:
            raise ConnectionRefusedError("refused")
        return self.reachable[ip]


class FakeActionOps:
    """Controllable platform. Records every state-changing call."""

    simulated = False

    def __init__(self, temp_roots: list[Path] | None = None, extra: dict[int, list] | None = None) -> None:
        # pid → [name, create_time, username, windows, exits_when_asked]
        self.procs: dict[int, list] = {
            100: ["chrome.exe", 1000.0, ME, 1, True],
            200: ["leaky.exe", 2000.0, ME, 1, False],
            300: ["svchost.exe", 3000.0, "NT AUTHORITY\\SYSTEM", 0, False],
            400: ["MsMpEng.exe", 4000.0, "NT AUTHORITY\\SYSTEM", 0, False],
            500: ["other.exe", 5000.0, "LAPTOP\\someone_else", 1, True],
            600: ["svc.exe", 6000.0, ME, 0, False],
            700: ["background.exe", 7000.0, ME, 0, False],
            800: ["secret.exe", 8000.0, None, 1, True],
            900: ["unstuck.exe", 9000.0, ME, 1, True],
            950: ["python.exe", 9500.0, ME, 1, True],
        }
        self.procs.update(extra or {})
        self.services = {600}
        self.own = {950}
        self.roots = temp_roots or []
        self.recycle = (12, 2 * GB)
        self.calls: list[tuple] = []
        self.dns_fails = False

    def identity(self, pid):  # noqa: ANN001, ANN201
        p = self.procs.get(pid)
        return ProcessIdentity(pid=pid, name=p[0], create_time=p[1], username=p[2]) if p else None

    def current_username(self):  # noqa: ANN201
        return ME

    def service_pids(self):  # noqa: ANN201
        return set(self.services)

    def own_pids(self):  # noqa: ANN201
        return set(self.own)

    def process_memory_mb(self, pid):  # noqa: ANN001, ANN201
        return 1500.0 if pid in self.procs else None

    def window_count(self, pid):  # noqa: ANN001, ANN201
        return self.procs[pid][3] if pid in self.procs else 0

    def request_close(self, pid):  # noqa: ANN001, ANN201
        self.calls.append(("request_close", pid))
        p = self.procs.get(pid)
        if not p or p[3] == 0:
            return 0
        if p[4]:
            del self.procs[pid]
        return p[3]

    def wait_for_exit(self, identity, timeout_s):  # noqa: ANN001, ANN201
        return not identity.same_process(self.identity(identity.pid))

    def terminate(self, identity):  # noqa: ANN001, ANN201
        self.calls.append(("terminate", identity.pid))
        self.procs.pop(identity.pid, None)

    def approved_temp_roots(self):  # noqa: ANN201
        roots = []
        for r in self.roots:
            try:
                roots.append(temp_cleanup.validate_root(r))
            except (OSError, temp_cleanup.UnsafeRootError):
                pass
        return roots

    def scan_temp(self, older_than_days, time_budget_s=20.0):  # noqa: ANN001, ANN201
        return temp_cleanup.scan(self.approved_temp_roots(), older_than_days)

    def clean_temp(self, older_than_days):  # noqa: ANN001, ANN201
        self.calls.append(("clean_temp", older_than_days))
        return temp_cleanup.clean(self.approved_temp_roots(), older_than_days)

    def recycle_bin_info(self):  # noqa: ANN201
        return self.recycle

    def empty_recycle_bin(self):  # noqa: ANN201
        self.calls.append(("empty_recycle_bin",))
        self.recycle = (0, 0)

    def flush_dns(self):  # noqa: ANN201
        self.calls.append(("flush_dns",))
        if self.dns_fails:
            raise OSError("DnsFlushResolverCache failed")


# ---- voice ---------------------------------------------------------------------------------------------
def speech_pcm(seconds: float = 1.5, amplitude: float = 0.3, rate: int = 16_000) -> bytes:
    """A tone loud enough to count as speech (tests never touch the real microphone)."""
    import array
    import math

    samples = array.array("h", (int(amplitude * 32767 * math.sin(2 * math.pi * 220 * i / rate))
                                for i in range(int(seconds * rate))))
    return samples.tobytes()


class FakeRecorder:
    """Stands in for the microphone. ``start_error`` simulates permission / device problems."""

    def __init__(self, pcm: bytes | None = None, start_error=None) -> None:  # noqa: ANN001
        self.pcm = speech_pcm() if pcm is None else pcm
        self.start_error = start_error
        self.recording = False
        self.level = 0.25
        self.elapsed_s = 0.0
        self.cancelled = False

    def start(self) -> None:
        if self.start_error is not None:
            raise self.start_error
        self.recording = True

    def stop(self):  # noqa: ANN201
        from app.voice.models import AudioClip

        self.recording = False
        return AudioClip(pcm=self.pcm)

    def cancel(self) -> None:
        self.recording = False
        self.cancelled = True


class FakeRecognizer:
    """Stands in for Whisper: returns scripted text per language."""

    name = "Fake recogniser (on this laptop)"
    is_local = True
    model_size = "base"

    def package_problem(self):  # noqa: ANN201
        return self.unavailable_reason or None

    def model_installed(self) -> bool:
        return True

    def __init__(self) -> None:
        from app.voice.models import SupportLevel

        self.texts = {"en": "My laptop is very slow", "si": "මගේ ලැප්ටොප් එක ගොඩක් slow",
                      "ta": "என் லேப்டாப் மிகவும் மெதுவாக உள்ளது"}
        self.captions = {"si": "My laptop is very slow", "ta": "My laptop is very slow"}
        self.levels = {"en": SupportLevel.SUPPORTED, "si": SupportLevel.EXPERIMENTAL, "ta": SupportLevel.EXPERIMENTAL}
        self.unavailable_reason = ""
        self.error = None
        self.confidence = 0.8
        self.calls: list[tuple[int, str]] = []

    def support(self, lang):  # noqa: ANN001, ANN201
        from app.voice.models import SupportLevel

        if self.unavailable_reason:
            return SupportLevel.UNAVAILABLE, self.unavailable_reason
        return self.levels[lang], ""

    def transcribe(self, clip, lang):  # noqa: ANN001, ANN201
        from app.voice.models import Transcript
        from app.voice.stt import review_notes

        self.calls.append((len(clip.pcm), lang))
        if self.error is not None:
            raise self.error
        text = self.texts[lang]
        return Transcript(text=text, language=lang, english_caption=self.captions.get(lang), engine=self.name,
                          duration_s=clip.duration_s, confidence=self.confidence,
                          notes=review_notes(text, lang, self.confidence))


class FakeSynth:
    """Stands in for Windows voices. Only languages in ``voices`` can be spoken."""

    def __init__(self, voices: dict[str, str] | None = None) -> None:
        self.voices = {"en": "Microsoft Zira"} if voices is None else voices
        self.spoken: list[tuple[str, str]] = []

    def support(self, lang):  # noqa: ANN001, ANN201
        from app.voice.models import SupportLevel

        name = self.voices.get(lang)
        return (SupportLevel.SUPPORTED, name, "") if name else (SupportLevel.UNAVAILABLE, None, "no_voice")

    def speak(self, text, lang, stop):  # noqa: ANN001, ANN201
        from app.voice.models import SpeakResult

        if lang not in self.voices:
            return SpeakResult(spoken=False, reason="no_voice")
        self.spoken.append((lang, text))
        return SpeakResult(spoken=True, voice=self.voices[lang])
