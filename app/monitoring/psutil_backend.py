"""Live backend: reads this machine with psutil and the standard socket library.

Process enumeration runs in a helper process by default (see ``process_worker``) so that
psutil's GIL-holding calls on Windows can't make the UI stutter.

Privacy: per process only pid, name, resident memory, CPU share and (for displayed
processes) status are read. Command lines, executable paths, usernames, open files,
environment variables and window titles are never requested.
"""

from __future__ import annotations

import concurrent.futures
import ipaddress
import logging
import socket
import time
from types import ModuleType

import psutil

from app.core.own_process import own_process_ids
from app.monitoring.backend import (
    RawDisk,
    RawDiskIo,
    RawInterface,
    RawMemory,
    RawProcessSample,
)
from app.monitoring.process_worker import ProcessReader, ProcessWorkerClient

logger = logging.getLogger(__name__)

_VIRTUAL_ADAPTER_HINTS = ("vethernet", "virtual", "vmware", "vbox", "hyper-v", "wsl", "docker",
                          "loopback", "pseudo", "tap-", "tunnel", "bluetooth")

_resolver_pool = concurrent.futures.ThreadPoolExecutor(max_workers=2, thread_name_prefix="unstuck-dns")


class PsutilBackend:
    is_simulated = False

    def __init__(self, ps: ModuleType = psutil, *, out_of_process: bool | None = None) -> None:
        self._ps = ps
        if out_of_process is None:
            out_of_process = ps is psutil  # injected (mock) modules can't cross process boundaries
        self._reader: ProcessReader | ProcessWorkerClient = (
            ProcessWorkerClient() if out_of_process else ProcessReader(ps)
        )
        # The first cpu_percent(None) call only primes the counters and returns 0.0.
        try:
            self._ps.cpu_percent(interval=None)
        except Exception:  # surfaced by the collector on first real read
            logger.debug("CPU counter priming failed", exc_info=True)

    # --- CPU / memory -------------------------------------------------------------
    def cpu_percent(self) -> float:
        return float(self._ps.cpu_percent(interval=None))

    def cpu_counts(self) -> tuple[int | None, int | None]:
        return self._ps.cpu_count(logical=True), self._ps.cpu_count(logical=False)

    def cpu_frequency_mhz(self) -> float | None:
        try:
            freq = self._ps.cpu_freq()
        except (OSError, NotImplementedError, AttributeError):
            return None
        if freq is None or not freq.current:
            return None
        return float(freq.current)

    def memory(self) -> RawMemory:
        vm = self._ps.virtual_memory()
        return RawMemory(total=vm.total, available=vm.available, used=vm.used, percent=float(vm.percent))

    # --- disks ----------------------------------------------------------------------
    def disks(self) -> tuple[list[RawDisk], list[str]]:
        disks: list[RawDisk] = []
        problems: list[str] = []
        for part in self._ps.disk_partitions(all=False):
            opts = (part.opts or "").lower()
            if "cdrom" in opts or not part.fstype:
                continue  # optical drives / empty card readers have no usable space
            try:
                usage = self._ps.disk_usage(part.mountpoint)
            except PermissionError:
                problems.append(f"{part.mountpoint}: access denied")
                continue
            except OSError as exc:  # e.g. drive not ready
                problems.append(f"{part.mountpoint}: {exc.strerror or 'not ready'}")
                continue
            disks.append(RawDisk(mount=part.mountpoint, total=usage.total, used=usage.used, free=usage.free))
        return disks, problems

    def disk_io(self) -> RawDiskIo | None:
        try:
            counters = self._ps.disk_io_counters(perdisk=False)
        except (OSError, RuntimeError, NotImplementedError):
            return None
        if counters is None:  # disk performance counters disabled on this machine
            return None
        return RawDiskIo(read_bytes=counters.read_bytes, write_bytes=counters.write_bytes)

    # --- processes --------------------------------------------------------------------
    def processes(self) -> RawProcessSample:
        return self._reader.sample()

    def process_statuses(self, pids: list[int]) -> dict[int, str | None]:
        return self._reader.statuses(pids)

    def process_scripts(self, pids: list[int]) -> dict[int, str | None]:
        return self._reader.scripts(pids)

    def own_pids(self) -> set[int]:
        return own_process_ids()

    def close(self) -> None:
        if isinstance(self._reader, ProcessWorkerClient):
            self._reader.close()

    # --- network -------------------------------------------------------------------------
    def interfaces(self) -> list[RawInterface]:
        stats = self._ps.net_if_stats()
        try:
            counters = self._ps.net_io_counters(pernic=True)
        except (OSError, RuntimeError):
            counters = {}
        result: list[RawInterface] = []
        for name, st in stats.items():
            io = counters.get(name)
            lowered = name.lower()
            result.append(
                RawInterface(
                    name=name,
                    is_up=bool(st.isup),
                    speed_mbps=float(st.speed) if st.speed else None,
                    bytes_sent=io.bytes_sent if io else None,
                    bytes_recv=io.bytes_recv if io else None,
                    errors=(io.errin + io.errout) if io else 0,
                    drops=(io.dropin + io.dropout) if io else 0,
                    is_loopback="loopback" in lowered or lowered == "lo",
                    is_virtual=any(hint in lowered for hint in _VIRTUAL_ADAPTER_HINTS),
                )
            )
        return result

    def resolve(self, host: str, timeout: float) -> str:
        try:
            ipaddress.IPv4Address(host)
            return host
        except ValueError:
            pass
        # getaddrinfo has no timeout parameter; bound it with a worker thread.
        future = _resolver_pool.submit(socket.getaddrinfo, host, None, socket.AF_INET, socket.SOCK_STREAM)
        try:
            infos = future.result(timeout=timeout)
        except concurrent.futures.TimeoutError as exc:
            raise socket.timeout(f"DNS lookup for {host} timed out") from exc
        if not infos:
            raise socket.gaierror(f"no address for {host}")
        return str(infos[0][4][0])

    def tcp_connect(self, ip: str, port: int, timeout: float) -> float:
        start = time.perf_counter()
        with socket.create_connection((ip, port), timeout=timeout):
            pass  # connect only: no data is sent
        return (time.perf_counter() - start) * 1000.0
