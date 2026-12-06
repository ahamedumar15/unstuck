"""Has the laptop stayed "in the red" long enough to glow and prepare a fix?

The launcher's dot turns red the instant one reading crosses a limit (``assess_snapshot``). The glow and the
prepared fix wait until it has *stayed* red for a few seconds, so a flickering reading doesn't start and stop
them over and over. The limits are the dot's own: CPU >= 90%, memory >= 92% used, the system drive >= 95% full
(another drive only ever makes the dot yellow: the rules can't diagnose it).
Network trouble and growing memory only ever make the dot yellow, so they never count here.

Qt-free and clock-injected, so it is tested without waiting.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from app.core.assessment import CPU_HIGH, DISK_HIGH, MEMORY_HIGH, system_drive
from app.core.models import SystemSnapshot

HOLD_S = 3.0  # a limit must stay crossed this long (counted from the first poll that sees it) to count, and stay clear this long to stop counting


class RedKind(StrEnum):
    MEMORY = "memory"
    DISK = "disk"
    CPU = "cpu"


# What a problem category asks the diagnosis: the Overview's "Ask Unstuck about this" sends it to the
# assistant, and a red alert is diagnosed with it (it is diagnosed like any message).
ASK_TEXT = {"high_cpu": "My laptop is very slow", "high_memory": "My laptop is running out of memory",
            "low_disk": "I'm running out of disk space", "network": "My internet connection is slow"}
# The diagnosis category each red problem must be: a prepared card (rules or background agent) is kept only
# when its category matches the red kind.
ASK_CATEGORY = {RedKind.MEMORY: "high_memory", RedKind.DISK: "low_disk", RedKind.CPU: "high_cpu"}


@dataclass(frozen=True, slots=True)
class RedProblem:
    kind: RedKind
    title: str
    message: str  # one or two plain sentences
    mount: str | None = None  # disk only: the drive's mount (e.g. "C:\\"), to match a ticket about that drive
    # The busiest app's label as it appears in ``message`` (CPU / memory), or None. A cloud AI must see it only
    # through the user's process-name setting (see app.agent.background.agent_message).
    subject: str | None = None
    # ``message`` without any app name: the measurements only (what a cloud AI may always be told).
    measurement: str = ""


@dataclass(frozen=True, slots=True)
class RedState:
    active: tuple[RedProblem, ...] = ()
    new: tuple[RedProblem, ...] = ()  # became active in this update: act once per episode
    resolved: tuple[RedKind, ...] = ()  # confirmed gone in this update


def _size(gb: float) -> str:
    return f"{gb:.1f} GB" if gb >= 1 else f"{gb * 1024:.0f} MB"


def red_problems(s: SystemSnapshot) -> dict[RedKind, RedProblem]:
    """The problems this single reading puts in the red (the same limits as the dot)."""
    found: dict[RedKind, RedProblem] = {}
    if s.cpu.percent >= CPU_HIGH:
        top = s.top_processes[0] if s.top_processes else None
        cause = f" {top.label} is using the most." if top else ""
        measured = f"The CPU is at {s.cpu.percent:.0f}%."
        found[RedKind.CPU] = RedProblem(RedKind.CPU, "CPU usage is very high", f"{measured}{cause}",
                                        subject=top.label if top else None, measurement=measured)
    if s.memory.percent >= MEMORY_HIGH:
        top = s.top_memory_processes[0] if s.top_memory_processes else None
        cause = f" {top.label} is using the most ({_size(top.memory_mb / 1024)})." if top else ""
        measured = f"Memory is {s.memory.percent:.0f}% used, {_size(s.memory.available_gb)} left."
        found[RedKind.MEMORY] = RedProblem(RedKind.MEMORY, "Memory is almost full", f"{measured}{cause}",
                                           subject=top.label if top else None, measurement=measured)
    disk = system_drive(s.disks)  # the drive the rules diagnose: another full drive would never get a card
    if disk is not None and disk.percent >= DISK_HIGH:
        drive = disk.mount.rstrip("\\/")
        measured = f"Drive {drive} is {disk.percent:.0f}% full, {_size(disk.available_gb)} free."
        found[RedKind.DISK] = RedProblem(RedKind.DISK, f"Drive {drive} is almost full", measured, disk.mount,
                                         measurement=measured)
    return found


class RedMonitor:
    """Feed it the latest snapshot every few seconds; it says what has stayed red."""

    def __init__(self, clock: Callable[[], float] = time.monotonic, hold_s: float = HOLD_S) -> None:
        self._clock = clock
        self._hold_s = hold_s
        self._bad_since: dict[RedKind, float] = {}
        self._good_since: dict[RedKind, float] = {}
        self._active: dict[RedKind, RedProblem] = {}

    @property
    def active(self) -> tuple[RedProblem, ...]:
        return tuple(self._active.values())

    def reset(self) -> None:
        self._bad_since.clear()
        self._good_since.clear()
        self._active.clear()

    def update(self, snapshot: SystemSnapshot | None) -> RedState:
        if snapshot is None:  # no data (monitoring not running): nothing can be confirmed
            gone = tuple(self._active)
            self.reset()
            return RedState(resolved=gone)
        now = self._clock()
        found = red_problems(snapshot)
        new: list[RedProblem] = []
        resolved: list[RedKind] = []
        for kind in RedKind:
            problem = found.get(kind)
            if problem is not None:
                self._good_since.pop(kind, None)
                since = self._bad_since.setdefault(kind, now)
                if kind in self._active:
                    self._active[kind] = problem  # keep the numbers in the text fresh
                elif now - since >= self._hold_s:
                    self._active[kind] = problem
                    new.append(problem)
            else:
                self._bad_since.pop(kind, None)
                if kind in self._active:
                    since = self._good_since.setdefault(kind, now)
                    if now - since >= self._hold_s:
                        del self._active[kind]
                        self._good_since.pop(kind, None)
                        resolved.append(kind)
        return RedState(active=self.active, new=tuple(new), resolved=tuple(resolved))
