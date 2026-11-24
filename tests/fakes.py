"""Mocked system data for tests: a fully controllable SystemBackend and a fake clock."""

from __future__ import annotations

import socket
from dataclasses import dataclass, field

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
