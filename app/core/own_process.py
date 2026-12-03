"""Unstuck's own processes: the app, the launcher that started it and its helper processes.

Used to keep Unstuck from acting on itself (it never offers to close its own process) and from reporting itself
as a problem (its memory rises while it starts up, which is not a leak in some other program).
"""

from __future__ import annotations

import os

import psutil


def own_process_ids() -> set[int]:
    """Unstuck itself, its launcher (a venv's ``python.exe`` or ``unstuck.exe``) and its helper processes
    (e.g. the process sampler). Always contains the current process; never raises."""
    pids = {os.getpid()}
    try:
        me = psutil.Process(os.getpid())
        parent = me.parent()
        if parent is not None and parent.name().lower().startswith(("python", "unstuck")):
            pids.add(parent.pid)  # the venv launcher
        pids.update(c.pid for c in me.children(recursive=True))
    except psutil.Error:
        pass
    return pids


__all__ = ["own_process_ids"]
