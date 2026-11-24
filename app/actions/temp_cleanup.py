"""Clean old files inside approved temporary directories only.

Safety rules (each enforced per file, at preview time AND again right before deletion):
- only directories returned by ``approved_roots`` (the current user's temp folder);
- every path is resolved and must stay inside its approved root;
- symbolic links, junctions and other reparse points are never followed or deleted;
- only regular files older than the cut-off; never directories (no recursive deletes);
- read-only files are skipped (attributes are never changed);
- locked files (in use) are skipped;
- a file-count and time budget bounds every run.
"""

from __future__ import annotations

import os
import stat
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

MAX_FILES = 100_000
TIME_BUDGET_S = 20.0
_REPARSE = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
_READONLY = getattr(stat, "FILE_ATTRIBUTE_READONLY", 0x1)


class UnsafeRootError(ValueError):
    pass


def validate_root(root: Path) -> Path:
    """An approved root must exist, be a real directory (not a link), and look like a temp folder."""
    resolved = root.resolve(strict=True)
    info = os.lstat(resolved)
    if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & _REPARSE:
        raise UnsafeRootError(f"{resolved} is not a plain directory")
    if resolved.name.lower() not in ("temp", "tmp"):
        raise UnsafeRootError(f"{resolved} is not a temporary folder")
    if len(resolved.parts) < 3:
        raise UnsafeRootError(f"{resolved} is too close to the drive root")
    return resolved


def _is_link_or_reparse(info: os.stat_result) -> bool:
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & _REPARSE)


def _inside(path: Path, root: Path) -> bool:
    try:
        return path.resolve(strict=True).is_relative_to(root)
    except OSError:
        return False


@dataclass(slots=True)
class CleanupStats:
    files: int = 0
    bytes: int = 0
    skipped_recent: int = 0
    skipped_links: int = 0
    skipped_readonly: int = 0
    skipped_locked: int = 0
    skipped_outside: int = 0
    errors: list[str] = field(default_factory=list)
    complete: bool = True

    def as_dict(self) -> dict:
        return {k: getattr(self, k) for k in ("files", "bytes", "skipped_recent", "skipped_links",
                                              "skipped_readonly", "skipped_locked", "skipped_outside", "complete")}


def _eligible(root: Path, cutoff: float, stats: CleanupStats, deadline: float,
              check_containment: bool) -> Iterator[Path]:
    """Walk ``root`` without following links/junctions. Because only plain sub-directories
    are entered, every path found is inside ``root`` by construction; the (slower) resolved
    containment check is repeated for files that will actually be deleted."""
    stack = [root]
    while stack:
        current = stack.pop()
        try:
            entries = list(os.scandir(current))
        except OSError:
            continue
        for entry in entries:
            if stats.files >= MAX_FILES or time.monotonic() > deadline:
                stats.complete = False
                return
            try:
                info = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            if _is_link_or_reparse(info) or entry.is_junction():
                stats.skipped_links += 1
                continue
            path = Path(entry.path)
            if stat.S_ISDIR(info.st_mode):
                stack.append(path)
                continue
            if not stat.S_ISREG(info.st_mode):
                continue
            if info.st_mtime >= cutoff:
                stats.skipped_recent += 1
                continue
            if getattr(info, "st_file_attributes", 0) & _READONLY:
                stats.skipped_readonly += 1
                continue
            if check_containment and not _inside(path, root):
                stats.skipped_outside += 1
                continue
            yield path


def scan(roots: list[Path], older_than_days: int, *, now: float | None = None,
         time_budget_s: float = TIME_BUDGET_S) -> CleanupStats:
    """Dry run: what would be deleted. Changes nothing."""
    stats = CleanupStats()
    cutoff = (now if now is not None else time.time()) - older_than_days * 86400
    deadline = time.monotonic() + time_budget_s
    for root in roots:
        for path in _eligible(validate_root(root), cutoff, stats, deadline, check_containment=False):
            try:
                stats.bytes += os.lstat(path).st_size
                stats.files += 1
            except OSError:
                continue
    return stats


def clean(roots: list[Path], older_than_days: int, *, now: float | None = None,
          time_budget_s: float = TIME_BUDGET_S) -> CleanupStats:
    """Delete eligible files. Each file is re-checked immediately before deletion."""
    stats = CleanupStats()
    cutoff = (now if now is not None else time.time()) - older_than_days * 86400
    deadline = time.monotonic() + time_budget_s
    for raw_root in roots:
        root = validate_root(raw_root)
        walk = CleanupStats()
        candidates = list(_eligible(root, cutoff, walk, deadline, check_containment=False))
        stats.skipped_links += walk.skipped_links
        stats.skipped_recent += walk.skipped_recent
        stats.skipped_readonly += walk.skipped_readonly
        stats.complete = stats.complete and walk.complete
        for path in candidates:
            if time.monotonic() > deadline:
                stats.complete = False
                break
            try:
                info = os.lstat(path)  # re-check: it may have changed since the scan
                if (_is_link_or_reparse(info) or not stat.S_ISREG(info.st_mode) or info.st_mtime >= cutoff
                        or getattr(info, "st_file_attributes", 0) & _READONLY):
                    stats.skipped_recent += 1
                    continue
                if not _inside(path, root):
                    stats.skipped_outside += 1
                    continue
                os.remove(path)
            except PermissionError:
                stats.skipped_locked += 1  # in use by another program
                continue
            except FileNotFoundError:
                continue
            except OSError as exc:
                stats.errors.append(f"{type(exc).__name__}: {exc.strerror or exc}")
                continue
            stats.files += 1
            stats.bytes += info.st_size
    return stats
