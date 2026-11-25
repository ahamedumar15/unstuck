"""Process enumeration, optionally in a helper process.

Why a helper process: on Windows, psutil reads protected processes through a call that
snapshots the whole system process table (~4 ms) *while holding Python's GIL*. With
~250 processes every 2 seconds, those calls starve the UI thread of the GIL and make
the window stutter, even though the work runs on a background thread. Running the
enumeration in a separate process removes the contention entirely.

``ProcessReader`` does the reading (used in-process by tests and inside the helper).
``ProcessWorkerClient`` talks to the helper over a pipe, with timeouts and automatic
restart if the helper dies.

Privacy: only pid, name, resident memory, CPU time share and (for displayed processes)
status are read. Paths, users, environments and window titles never are. The one narrow
exception: for displayed script interpreters (python.exe, node.exe, ...) the command line is
read only to keep the script's FILE NAME (see app/monitoring/scripts.py); the rest is discarded.
"""

from __future__ import annotations

import logging
import multiprocessing
import threading
from multiprocessing.connection import Connection
from types import ModuleType
from typing import Any

from app.monitoring.backend import RawProcess, RawProcessSample
from app.monitoring.scripts import is_interpreter, script_name

logger = logging.getLogger(__name__)

_IDLE_PIDS = {0}  # "System Idle Process" is not a real consumer of CPU
REQUEST_TIMEOUT_S = 15.0


class ProcessReader:
    """Reads processes with psutil in the current process."""

    def __init__(self, ps: ModuleType) -> None:
        self._ps = ps
        self._procs: dict[int, Any] = {}

    def sample(self) -> RawProcessSample:
        ps = self._ps
        total_memory = ps.virtual_memory().total or 1
        result: list[RawProcess] = []
        restricted = 0
        procs: dict[int, Any] = {}
        # process_iter caches Process objects between calls, so cpu_percent(None) measures
        # the interval since the previous sample.
        for proc in ps.process_iter():
            pid = proc.pid
            if pid in _IDLE_PIDS:
                continue
            try:
                # oneshot() shares one expensive system query between name/memory/CPU reads.
                with proc.oneshot():
                    name = proc.name() or f"PID {pid}"
                    try:
                        rss = proc.memory_info().rss
                    except ps.AccessDenied:
                        rss = None
                    try:
                        cpu = proc.cpu_percent(interval=None)
                    except ps.AccessDenied:
                        cpu = None
            except (ps.NoSuchProcess, ps.ZombieProcess):
                continue
            except ps.AccessDenied:
                name, rss, cpu = f"PID {pid}", None, None
            if rss is None or cpu is None:
                restricted += 1
            procs[pid] = proc
            result.append(RawProcess(
                pid=pid, name=name, cpu_percent=cpu, rss_bytes=rss,
                memory_percent=(rss / total_memory * 100) if rss is not None else None,
            ))
        self._procs = procs
        return RawProcessSample(processes=result, restricted=restricted)

    def statuses(self, pids: list[int]) -> dict[int, str | None]:
        out: dict[int, str | None] = {}
        for pid in pids:
            proc = self._procs.get(pid)
            try:
                out[pid] = str(proc.status()) if proc is not None else None
            except (self._ps.AccessDenied, self._ps.NoSuchProcess, self._ps.ZombieProcess):
                out[pid] = None
        return out

    def scripts(self, pids: list[int]) -> dict[int, str | None]:
        """Script file names for interpreter processes only (the rest of the command line is discarded)."""
        out: dict[int, str | None] = {}
        for pid in pids:
            proc = self._procs.get(pid)
            if proc is None:
                continue
            try:
                if not is_interpreter(proc.name()):
                    continue
                out[pid] = script_name(proc.cmdline())
            except (self._ps.AccessDenied, self._ps.NoSuchProcess, self._ps.ZombieProcess, OSError):
                out[pid] = None
        return out


def _worker_main(conn: Connection) -> None:  # pragma: no cover - runs in the helper process
    import psutil

    reader = ProcessReader(psutil)
    while True:
        try:
            command, payload = conn.recv()
        except (EOFError, OSError):
            return  # parent went away
        try:
            if command == "sample":
                conn.send(("ok", reader.sample()))
            elif command == "status":
                conn.send(("ok", reader.statuses(payload)))
            elif command == "scripts":
                conn.send(("ok", reader.scripts(payload)))
            elif command == "stop":
                return
            else:
                conn.send(("error", f"unknown command {command!r}"))
        except Exception as exc:  # report, keep serving
            conn.send(("error", f"{type(exc).__name__}: {exc}"))


class ProcessWorkerClient:
    """Thread-safe client for the helper process. Starts it lazily; restarts it on failure."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: multiprocessing.process.BaseProcess | None = None
        self._conn: Connection | None = None

    def _ensure_started(self) -> Connection:
        if self._proc is not None and self._proc.is_alive() and self._conn is not None:
            return self._conn
        self._shutdown_locked()
        ctx = multiprocessing.get_context("spawn")  # Windows-safe; no inherited state
        parent, child = ctx.Pipe()
        proc = ctx.Process(target=_worker_main, args=(child,), name="unstuck-process-sampler", daemon=True)
        proc.start()
        child.close()
        self._proc, self._conn = proc, parent
        logger.info("Process sampler helper started", extra={"context": {"pid": proc.pid}})
        return parent

    def request(self, command: str, payload: Any = None) -> Any:
        with self._lock:
            conn = self._ensure_started()
            try:
                conn.send((command, payload))
                if not conn.poll(REQUEST_TIMEOUT_S):
                    raise TimeoutError("process sampler did not answer in time")
                status, value = conn.recv()
            except (EOFError, OSError, TimeoutError):
                self._shutdown_locked()  # restart on next request
                raise
            if status != "ok":
                raise RuntimeError(value)
            return value

    def sample(self) -> RawProcessSample:
        return self.request("sample")

    def statuses(self, pids: list[int]) -> dict[int, str | None]:
        return self.request("status", list(pids))

    def scripts(self, pids: list[int]) -> dict[int, str | None]:
        return self.request("scripts", list(pids))

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.send(("stop", None))
                except (OSError, EOFError):
                    pass
            self._shutdown_locked()

    def _shutdown_locked(self) -> None:
        if self._conn is not None:
            self._conn.close()
        if self._proc is not None:
            self._proc.join(timeout=1.0)
            if self._proc.is_alive():
                self._proc.terminate()
                self._proc.join(timeout=1.0)
        self._proc, self._conn = None, None

    @property
    def helper_pid(self) -> int | None:
        return self._proc.pid if self._proc is not None and self._proc.is_alive() else None
