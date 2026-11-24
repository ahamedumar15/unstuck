"""Estimate how much space cleaning the user's temp folder could free.

Privacy: only file *sizes and modification times* inside the temp folder are read, never
contents. No file names are stored or returned, and no other folder is visited. Symlinks
and junctions are not followed. The scan stops at a file-count and time budget.
"""

from __future__ import annotations

import os
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

MAX_FILES = 200_000
TIME_BUDGET_S = 3.0
DEFAULT_OLDER_THAN_DAYS = 1


@dataclass(frozen=True, slots=True)
class TempScanResult:
    reclaimable_bytes: int
    files: int
    older_than_days: int
    complete: bool  # False if the budget ran out (the estimate is then a lower bound)
    simulated: bool = False

    @property
    def reclaimable_gb(self) -> float:
        return self.reclaimable_bytes / 1024**3


def user_temp_dir() -> Path:
    return Path(os.environ.get("TEMP") or tempfile.gettempdir())


def scan_temp(
    root: Path | None = None,
    older_than_days: int = DEFAULT_OLDER_THAN_DAYS,
    *,
    now: float | None = None,
    time_budget_s: float = TIME_BUDGET_S,
    max_files: int = MAX_FILES,
) -> TempScanResult:
    root = root or user_temp_dir()
    cutoff = (now if now is not None else time.time()) - older_than_days * 86400
    deadline = time.monotonic() + time_budget_s
    total = files = 0
    complete = True
    stack = [root]
    while stack:
        if time.monotonic() > deadline or files >= max_files:
            complete = False
            break
        current = stack.pop()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    if files >= max_files or time.monotonic() > deadline:
                        complete = False
                        break
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                        elif entry.is_file(follow_symlinks=False):
                            info = entry.stat(follow_symlinks=False)
                            if info.st_mtime < cutoff:
                                total += info.st_size
                                files += 1
                    except OSError:
                        continue  # locked or vanished: skip
        except OSError:
            continue
    return TempScanResult(reclaimable_bytes=total, files=files, older_than_days=older_than_days, complete=complete)
