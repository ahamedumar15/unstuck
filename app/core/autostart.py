"""Start with Windows: a single value under ``HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Run``.

User-level only (no elevation). The registry is reached through the small ``RunKey`` interface so
tests use a fake and never touch the real laptop.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Protocol

from app.config import PROJECT_ROOT

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE_NAME = "Unstuck"


class RunKey(Protocol):
    def get(self, name: str) -> str | None: ...

    def set(self, name: str, command: str) -> None: ...

    def delete(self, name: str) -> None: ...


class WindowsRunKey:
    """The real per-user Run key. Raises OSError if Windows refuses."""

    def get(self, name: str) -> str | None:
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH) as key:
                return str(winreg.QueryValueEx(key, name)[0])
        except FileNotFoundError:
            return None

    def set(self, name: str, command: str) -> None:
        import winreg

        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, command)

    def delete(self, name: str) -> None:
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, name)
        except FileNotFoundError:
            pass  # already off


def startup_command(*, frozen: bool | None = None, executable: str | None = None, script: Path | None = None) -> str:
    """The command Windows runs at sign-in. Paths are quoted (this folder name has spaces)."""
    frozen = getattr(sys, "frozen", False) if frozen is None else frozen
    exe = executable or sys.executable
    if frozen:
        return f'"{exe}" --background'
    # From source: pythonw.exe avoids a console window at every sign-in.
    pythonw = Path(exe).with_name("pythonw.exe")
    interpreter = pythonw if pythonw.exists() else Path(exe)
    return f'"{interpreter}" "{script or PROJECT_ROOT / "run.py"}" --background'


def is_enabled(run_key: RunKey) -> bool:
    return run_key.get(VALUE_NAME) is not None


def set_enabled(enabled: bool, run_key: RunKey, command: str | None = None) -> None:
    """Write or remove the Run value. Raises OSError if the registry refuses."""
    if enabled:
        run_key.set(VALUE_NAME, command or startup_command())
    else:
        run_key.delete(VALUE_NAME)
