"""Read-only probes the investigation agent can call: startup apps, recent updates, uptime.

Privacy: results are names, ids and dates only. Never a full path, a command-line argument, a user
name or a host name. For startup apps the displayed name is the registry VALUE NAME (the friendly
label the vendor chose, e.g. ``OneDrive``); for the Startup folders it is the file stem
(``Notes.lnk`` -> ``Notes``). If a name still looks like a path or a command, it is reduced to the
program's file stem (``"C:\\Foo\\foo.exe" --min`` -> ``foo``).

Every probe fails soft: any error, or a non-Windows platform, gives an empty result. Tests inject
runners, so nothing here touches the real registry or PowerShell under test.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import psutil

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
MAX_STARTUP_APPS = 40
MAX_UPDATES = 20
MAX_NAME_LEN = 60
PS_TIMEOUT_S = 5
HOTFIX_COMMAND = "Get-HotFix | Select-Object HotFixID,InstalledOn | ConvertTo-Json"

_EXTS = r"(?:exe|lnk|bat|cmd|url|com)"
_PROGRAM_RE = re.compile(rf"^(.*?\.{_EXTS})(?=$|[\s\"'])", re.IGNORECASE)
_EXT_SUFFIX_RE = re.compile(rf"\.{_EXTS}$", re.IGNORECASE)
_KB_RE = re.compile(r"^KB\d{4,9}$", re.IGNORECASE)
_MS_DATE_RE = re.compile(r"/Date\((-?\d+)(?:([+-])(\d{2})(\d{2}))?\)/")
_ISO_DATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")
_US_DATE_RE = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})")
_IGNORED_FILES = {"desktop.ini", "thumbs.db"}


def _clean_name(raw: object) -> str:
    """A display name with no path, no arguments."""
    text = str(raw or "").strip()
    if not text:
        return ""
    if text.startswith('"'):
        end = text.find('"', 1)
        text = text[1:end] if end > 0 else text[1:]
    pathlike = any(c in text for c in '\\/"')
    program = _PROGRAM_RE.match(text)
    if program:
        text = program.group(1)
    elif pathlike:
        text = text.split()[0] if text.split() else ""
    text = re.split(r"[\\/]", text)[-1].strip()
    text = _EXT_SUFFIX_RE.sub("", text).strip()
    if text.lower() in {n.rsplit(".", 1)[0] for n in _IGNORED_FILES} | _IGNORED_FILES:
        return ""
    return text[:MAX_NAME_LEN]


def _identity_tokens() -> list[str]:
    """The signed-in user name and the computer name (lower-case), when long enough to match safely."""
    tokens = (os.environ.get("USERNAME", ""), os.environ.get("COMPUTERNAME", ""))
    return [t.strip().lower() for t in tokens if len(t.strip()) >= 3]


def _finish_names(raw: list[str]) -> list[str]:
    seen: dict[str, str] = {}
    identity = _identity_tokens()
    for item in raw:
        name = _clean_name(item)
        # Privacy: a name that embeds the user or host name is dropped, not sent on.
        if name and not any(t in name.lower() for t in identity):
            seen.setdefault(name.lower(), name)
    return sorted(seen.values(), key=str.lower)[:MAX_STARTUP_APPS]


def _real_startup_names() -> list[str]:
    """Run-key value names (HKCU + HKLM) and Startup-folder file stems. Windows only."""
    if sys.platform != "win32":
        return []
    import winreg

    names: list[str] = []
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(root, RUN_KEY_PATH) as key:
                for i in range(winreg.QueryInfoKey(key)[1]):
                    names.append(winreg.EnumValue(key, i)[0])
        except OSError:
            continue
    tail = Path("Microsoft") / "Windows" / "Start Menu" / "Programs" / "StartUp"
    for var in ("APPDATA", "PROGRAMDATA"):
        base = os.environ.get(var)
        if not base:
            continue
        try:
            for entry in (Path(base) / tail).iterdir():
                if entry.is_file() and entry.name.lower() not in _IGNORED_FILES:
                    names.append(entry.stem)
        except OSError:
            continue
    return names


def startup_apps(*, runner: Callable[[], list[str]] | None = None) -> list[str]:
    """Names of apps that start with Windows: de-duplicated, sorted, at most 40. Any error -> []."""
    try:
        return _finish_names((runner or _real_startup_names)())
    except Exception:
        return []


def _real_hotfix_json() -> str:
    if sys.platform != "win32":
        return ""
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", HOTFIX_COMMAND],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=PS_TIMEOUT_S,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        check=False,
    )
    return result.stdout if result.returncode == 0 else ""


def _parse_date(value: object) -> date | None:
    """Understands '/Date(ms)/', ISO 'YYYY-MM-DD...', 'M/D/YYYY...', and {'value'|'DateTime': ...}."""
    if isinstance(value, dict):
        for key in ("value", "DateTime"):
            parsed = _parse_date(value.get(key))
            if parsed:
                return parsed
        return None
    if not isinstance(value, str):
        return None
    text = value.strip()
    try:
        if m := _MS_DATE_RE.fullmatch(text):
            seconds = int(m.group(1)) / 1000
            if m.group(2):  # '/Date(ms+hhmm)/': honour the stated offset
                offset = timedelta(hours=int(m.group(3)), minutes=int(m.group(4)))
                offset = -offset if m.group(2) == "-" else offset
                return datetime.fromtimestamp(seconds, tz=timezone(offset)).date()
            return datetime.fromtimestamp(seconds).date()  # no offset: InstalledOn is local midnight
        if m := _ISO_DATE_RE.match(text):
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if m := _US_DATE_RE.match(text):
            return date(int(m.group(3)), int(m.group(1)), int(m.group(2)))
    except (ValueError, OverflowError, OSError):
        return None
    return None


def recent_updates(
    days: int, *, runner: Callable[[], str] | None = None, today: date | None = None
) -> list[dict]:
    """Windows updates installed in the last ``days`` (1-30): [{"kb", "installed_on"}], newest first, <= 20."""
    try:
        days = max(1, min(30, int(days)))
        data = json.loads((runner or _real_hotfix_json)() or "")
        if isinstance(data, dict):
            data = [data]
        if not isinstance(data, list):
            return []
        cutoff = (today or date.today()) - timedelta(days=days)
        found: dict[str, date] = {}
        for row in data:
            if not isinstance(row, dict):
                continue
            kb = str(row.get("HotFixID") or "").strip().upper()
            installed = _parse_date(row.get("InstalledOn"))
            if _KB_RE.match(kb) and installed and installed >= cutoff:
                found[kb] = max(installed, found.get(kb, installed))
        ordered = sorted(found.items(), key=lambda kv: (kv[1], kv[0]), reverse=True)
        return [{"kb": kb, "installed_on": d.isoformat()} for kb, d in ordered[:MAX_UPDATES]]
    except Exception:
        return []


def uptime_hours(
    *,
    boot_time: Callable[[], float] = psutil.boot_time,
    now: Callable[[], float] = time.time,
) -> float:
    """Hours since the last boot, rounded to 0.1 (never negative)."""
    return round(max(0.0, now() - boot_time()) / 3600, 1)


def simulated_probes(*, today: date | None = None) -> dict:
    """Obviously fake values for demo mode (used when the evidence is simulated). The update dates are
    3 and 11 days before ``today`` (default: the local date), so the demo always has updates in the
    default 14-day window."""
    today = today or date.today()
    return {
        "simulated": True,
        "startup_apps": ["Simulated Chat App", "Simulated Cloud Sync", "Simulated Updater"],
        "recent_updates": [
            {"kb": "KB0000002", "installed_on": (today - timedelta(days=3)).isoformat()},
            {"kb": "KB0000001", "installed_on": (today - timedelta(days=11)).isoformat()},
        ],
        "uptime_hours": 72.5,
    }
