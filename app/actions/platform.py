"""Operating-system operations used by actions, behind one interface.

``WindowsOps`` uses psutil and documented Win32 functions through ctypes (no shell, no
PowerShell, no elevation). ``app.demo.sim_actions.SimulatedOps`` implements the same
interface against the demo simulator. Tests use fakes.
"""

from __future__ import annotations

import ctypes
import logging
import os
import sys
import time
from pathlib import Path
from typing import Protocol

import psutil

from app.actions import temp_cleanup
from app.actions.models import ProcessIdentity
from app.actions.temp_cleanup import CleanupStats, UnsafeRootError, validate_root

logger = logging.getLogger(__name__)

WM_CLOSE = 0x0010
GW_OWNER = 4
SHERB_NOCONFIRMATION, SHERB_NOPROGRESSUI, SHERB_NOSOUND = 0x1, 0x2, 0x4


class AccessDeniedError(Exception):
    """Windows refused the operation. Unstuck never elevates to work around this."""


class SystemOps(Protocol):
    simulated: bool

    # processes
    def identity(self, pid: int) -> ProcessIdentity | None: ...
    def current_username(self) -> str | None: ...
    def service_pids(self) -> set[int]: ...
    def own_pids(self) -> set[int]: ...
    def process_memory_mb(self, pid: int) -> float | None: ...
    def window_count(self, pid: int) -> int: ...
    def request_close(self, pid: int) -> int: ...  # graceful: WM_CLOSE to top-level windows
    def wait_for_exit(self, identity: ProcessIdentity, timeout_s: float) -> bool: ...
    def terminate(self, identity: ProcessIdentity) -> None: ...  # forced; only after explicit approval
    # files (only inside approved temp roots)
    def approved_temp_roots(self) -> list[Path]: ...
    def scan_temp(self, older_than_days: int, time_budget_s: float = ...) -> CleanupStats: ...  # dry run
    def clean_temp(self, older_than_days: int) -> CleanupStats: ...
    # recycle bin / DNS
    def recycle_bin_info(self) -> tuple[int, int] | None: ...  # (items, bytes)
    def empty_recycle_bin(self) -> None: ...
    def flush_dns(self) -> None: ...


class _SHQUERYRBINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_ulong), ("i64Size", ctypes.c_longlong), ("i64NumItems", ctypes.c_longlong)]


class WindowsOps:
    simulated = False

    def __init__(self) -> None:
        self._windows = sys.platform == "win32"

    # ------------------------------------------------------------------ processes
    def identity(self, pid: int) -> ProcessIdentity | None:
        try:
            proc = psutil.Process(pid)
            with proc.oneshot():
                name, created = proc.name(), proc.create_time()
                try:
                    user = proc.username()
                except psutil.AccessDenied:
                    user = None
        except (psutil.NoSuchProcess, psutil.ZombieProcess):
            return None
        except psutil.AccessDenied:
            return ProcessIdentity(pid=pid, name=f"PID {pid}", create_time=0.0, username=None)
        return ProcessIdentity(pid=pid, name=name, create_time=created, username=user)

    def current_username(self) -> str | None:
        try:
            return psutil.Process(os.getpid()).username()
        except psutil.Error:
            return None

    def service_pids(self) -> set[int]:
        if not self._windows:
            return set()
        pids: set[int] = set()
        for service in psutil.win_service_iter():
            try:
                pid = service.pid()
            except (psutil.Error, OSError):
                continue
            if pid:
                pids.add(pid)
        return pids

    def own_pids(self) -> set[int]:
        """Unstuck itself, its launcher and its helper processes."""
        me = psutil.Process(os.getpid())
        pids = {me.pid}
        try:
            parent = me.parent()
            if parent is not None and parent.name().lower().startswith(("python", "unstuck")):
                pids.add(parent.pid)  # the venv launcher
            pids.update(c.pid for c in me.children(recursive=True))
        except psutil.Error:
            pass
        return pids

    def process_memory_mb(self, pid: int) -> float | None:
        try:
            return psutil.Process(pid).memory_info().rss / 1024**2
        except psutil.Error:
            return None

    def _top_level_windows(self, pid: int) -> list[int]:
        if not self._windows:
            return []
        user32 = ctypes.windll.user32
        handles: list[int] = []
        proc_id = ctypes.c_ulong()

        @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        def callback(hwnd, _lparam):  # noqa: ANN001, ANN202
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(proc_id))
            if proc_id.value == pid and user32.IsWindowVisible(hwnd) and not user32.GetWindow(hwnd, GW_OWNER):
                handles.append(hwnd)
            return True

        user32.EnumWindows(callback, 0)
        return handles

    def _app_root(self, pid: int) -> int:
        """Multi-process apps (Chrome, Teams, VS Code, Electron) keep their windows in the top
        process of the app: walk up through parents with the same name."""
        try:
            proc = psutil.Process(pid)
            name = proc.name().lower()
            for _ in range(8):
                parent = proc.parent()
                if parent is None or parent.name().lower() != name:
                    break
                proc = parent
            return proc.pid
        except psutil.Error:
            return pid

    def window_count(self, pid: int) -> int:
        return len(self._top_level_windows(pid)) or len(self._top_level_windows(self._app_root(pid)))

    def request_close(self, pid: int) -> int:
        """Ask the app to close, exactly like clicking its × button. Returns windows asked."""
        handles = self._top_level_windows(pid) or self._top_level_windows(self._app_root(pid))
        for hwnd in handles:
            ctypes.windll.user32.PostMessageW(ctypes.c_void_p(hwnd), WM_CLOSE, 0, 0)
        return len(handles)

    def wait_for_exit(self, identity: ProcessIdentity, timeout_s: float) -> bool:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if not identity.same_process(self.identity(identity.pid)):
                return True
            time.sleep(0.25)
        return not identity.same_process(self.identity(identity.pid))

    def terminate(self, identity: ProcessIdentity) -> None:
        try:
            proc = psutil.Process(identity.pid)
            current = ProcessIdentity(pid=proc.pid, name=proc.name(), create_time=proc.create_time())
            if not identity.same_process(current):  # last-moment identity check
                raise ProcessLookupError("process identity changed")
            proc.terminate()
        except psutil.AccessDenied as exc:
            raise AccessDeniedError(str(exc)) from None
        except psutil.NoSuchProcess:
            return  # already gone

    # ------------------------------------------------------------------ files
    def approved_temp_roots(self) -> list[Path]:
        """The current user's temp folder(s), validated (real directory, named Temp/Tmp)."""
        roots: list[Path] = []
        for root in self._candidate_temp_roots():
            try:
                validated = validate_root(root)
            except (OSError, UnsafeRootError):
                continue
            if validated not in roots:
                roots.append(validated)
        return roots

    def scan_temp(self, older_than_days: int, time_budget_s: float = temp_cleanup.TIME_BUDGET_S) -> CleanupStats:
        return temp_cleanup.scan(self.approved_temp_roots(), older_than_days, time_budget_s=time_budget_s)

    def clean_temp(self, older_than_days: int) -> CleanupStats:
        return temp_cleanup.clean(self.approved_temp_roots(), older_than_days)

    def _candidate_temp_roots(self) -> list[Path]:
        candidates = [os.environ.get("TEMP"), os.environ.get("TMP")]
        local = os.environ.get("LOCALAPPDATA")
        if local:
            candidates.append(str(Path(local) / "Temp"))
        roots: list[Path] = []
        for raw in filter(None, candidates):
            try:
                root = Path(raw).resolve(strict=True)
            except OSError:
                continue
            if root.is_dir() and root not in roots:
                roots.append(root)
        return roots

    # ------------------------------------------------------------------ recycle bin / DNS
    def recycle_bin_info(self) -> tuple[int, int] | None:
        if not self._windows:
            return None
        info = _SHQUERYRBINFO(cbSize=ctypes.sizeof(_SHQUERYRBINFO))
        result = ctypes.windll.shell32.SHQueryRecycleBinW(None, ctypes.byref(info))
        if result != 0:
            return None
        return int(info.i64NumItems), int(info.i64Size)

    def empty_recycle_bin(self) -> None:
        flags = SHERB_NOCONFIRMATION | SHERB_NOPROGRESSUI | SHERB_NOSOUND
        result = ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, flags)
        # S_OK, or E_UNEXPECTED when already empty
        if result not in (0, ctypes.c_long(0x8000FFFF).value):
            raise OSError(f"SHEmptyRecycleBin failed (HRESULT {result & 0xFFFFFFFF:#010x})")

    def flush_dns(self) -> None:
        if not ctypes.windll.dnsapi.DnsFlushResolverCache():
            raise OSError("DnsFlushResolverCache failed")
