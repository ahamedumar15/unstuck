"""The system backend interface.

Collectors never call psutil directly. They read through a ``SystemBackend``:
- ``PsutilBackend`` reads this machine (live monitoring);
- ``app.demo.simulator.SimulatedBackend`` produces labelled simulated data (demo mode);
- tests supply fakes with mocked system data.

Backends return plain raw values; all interpretation (rates, normalisation, growth
detection, connectivity classification) lives in the collectors so it is tested once.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True, slots=True)
class RawMemory:
    total: int
    available: int
    used: int
    percent: float


@dataclass(frozen=True, slots=True)
class RawDisk:
    mount: str
    total: int
    used: int
    free: int


@dataclass(frozen=True, slots=True)
class RawDiskIo:
    read_bytes: int
    write_bytes: int


@dataclass(frozen=True, slots=True)
class RawProcess:
    """Only the fields Unstuck is allowed to read. ``None`` = not readable (access denied)."""

    pid: int
    name: str
    cpu_percent: float | None  # psutil semantics: may exceed 100 on multi-core machines
    rss_bytes: int | None
    memory_percent: float | None
    status: str | None = None  # filled in by the collector for displayed processes only


@dataclass(frozen=True, slots=True)
class RawProcessSample:
    processes: list[RawProcess]
    restricted: int  # processes whose details Windows refused to share


@dataclass(frozen=True, slots=True)
class RawInterface:
    name: str
    is_up: bool
    speed_mbps: float | None
    bytes_sent: int | None
    bytes_recv: int | None
    errors: int
    drops: int
    is_loopback: bool = False
    is_virtual: bool = False  # Hyper-V / WSL / VPN / VM adapters: "up" without real connectivity


class SystemBackend(Protocol):
    """Everything Unstuck reads from the operating system. All calls must be non-blocking
    except ``resolve`` and ``tcp_connect``, which take an explicit timeout."""

    is_simulated: bool

    def cpu_percent(self) -> float: ...

    def cpu_counts(self) -> tuple[int | None, int | None]: ...  # (logical, physical)

    def cpu_frequency_mhz(self) -> float | None: ...

    def memory(self) -> RawMemory: ...

    def disks(self) -> tuple[list[RawDisk], list[str]]: ...  # (readable disks, problems)

    def disk_io(self) -> RawDiskIo | None: ...

    def processes(self) -> RawProcessSample: ...

    def process_statuses(self, pids: list[int]) -> dict[int, str | None]: ...  # costly: displayed only

    # Optional: script file names for interpreter processes (python.exe → "leaky.py"); displayed only.
    def process_scripts(self, pids: list[int]) -> dict[int, str | None]: ...

    # Optional: Unstuck's own PIDs (the app, its launcher, its helpers), left out of memory-growth findings.
    # A backend without it (the demo simulator, test fakes) excludes nothing.
    def own_pids(self) -> set[int]: ...

    def close(self) -> None: ...  # release helpers (e.g. the process-sampler helper process)

    def interfaces(self) -> list[RawInterface]: ...

    def resolve(self, host: str, timeout: float) -> str: ...  # IPv4 address; raises OSError

    def tcp_connect(self, ip: str, port: int, timeout: float) -> float: ...  # latency ms; raises OSError
