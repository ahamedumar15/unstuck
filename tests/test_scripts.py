"""Pinpointing scripts run by interpreters: "python.exe" becomes "python.exe (leaky.py)".

Only the script's file name is kept (no folders, no arguments), only for known interpreters,
and fixes still target the real process by PID + name + start time.
"""

from __future__ import annotations

import pytest

from app.core.models import MemoryGrowth
from app.monitoring.processes import ProcessCollector
from app.monitoring.scripts import process_label, script_name
from tests.diag_helpers import evidence, proc
from tests.fakes import FakeBackend
from tests.fakes import proc as raw_proc


@pytest.mark.parametrize(("cmdline", "expected"), [
    (["C:\\Python\\python.exe", "C:\\Personal Projects\\dex-pulse\\leaky.py"], "leaky.py"),
    (["python.exe", "-u", "C:\\work\\leaky.py", "--size", "9", "--token", "secret"], "leaky.py"),
    (["python.exe", "-m", "http.server", "8000"], "-m http.server"),
    (["node.exe", "D:\\apps\\server.js"], "server.js"),
    (["java.exe", "-Xmx2g", "-jar", "C:\\tools\\build.jar"], "build.jar"),
    (["powershell.exe", "-File", "C:\\Users\\me\\cleanup.ps1"], "cleanup.ps1"),
    (["python.exe", "-c", "import os; print(os.environ)"], None),  # inline code is never kept
    (["powershell.exe", "-EncodedCommand", "SQBFAFgA"], None),
    (["python.exe"], None),
])
def test_only_the_script_file_name_is_kept(cmdline: list[str], expected: str | None) -> None:
    name = script_name(cmdline)
    assert name == expected
    if name:
        assert "\\" not in name and "secret" not in name and "Personal Projects" not in name


def test_collector_labels_interpreters_only(fake_backend: FakeBackend) -> None:
    fake_backend.procs = [raw_proc(20, "python.exe", cpu=8.0, rss_mb=2900), raw_proc(11, "chrome.exe", rss_mb=1500)]
    fake_backend.scripts = {20: "leaky.py", 11: "should-not-be-asked.js"}
    collector = ProcessCollector(fake_backend, lambda: 8)
    sample = collector.collect()
    by_pid = {p.pid: p for p in sample.by_memory}
    assert by_pid[20].label == "python.exe (leaky.py)" and by_pid[11].label == "chrome.exe"
    assert collector.details == {20: "leaky.py"}


def test_a_failed_script_lookup_is_retried_not_remembered_as_no_script(fake_backend: FakeBackend) -> None:
    """Under memory pressure (leaky.py itself) the helper can time out. That must not leave the script
    unnamed ("python.exe") for the rest of its life: the next reading asks again."""
    fake_backend.procs = [raw_proc(20, "python.exe", rss_mb=2900)]
    fake_backend.scripts = {20: "leaky.py"}
    real = fake_backend.process_scripts
    fake_backend.process_scripts = lambda pids: (_ for _ in ()).throw(TimeoutError("process sampler did not answer"))
    collector = ProcessCollector(fake_backend, lambda: 8)
    assert collector.collect().by_memory[0].label == "python.exe"  # this reading can't know yet
    fake_backend.process_scripts = real
    assert collector.collect().by_memory[0].label == "python.exe (leaky.py)"


def test_diagnosis_names_the_script_but_the_fix_targets_the_real_process() -> None:
    from app.config import load_settings
    from app.diagnosis.engine import DiagnosticEngine

    python = proc(20, "python.exe", mb=2900).model_copy(update={"detail": "leaky.py"})
    growth = MemoryGrowth(pid=20, name="python.exe", start_mb=250, current_mb=2900, rate_mb_per_min=480,
                          observed_seconds=330, samples=165, detail="leaky.py")
    ev = evidence(mem_pct=91, top_mem=[python], growth=[growth])
    eng = DiagnosticEngine(lambda: ev, lambda: load_settings({"UNSTUCK_DATA_DIR": "x"}), providers=lambda s: [])
    eng.min_sampling_s = eng.evidence_wait_s = 0
    d = eng.diagnose("my laptop is out of memory", "en")
    assert "python.exe (leaky.py)" in d.likely_contributing_factor
    assert any("python.exe (leaky.py)" in e.text for e in d.evidence)
    assert d.action_params == {"pid": 20, "name": "python.exe"}  # identity checks use the real name


def test_label_helper() -> None:
    assert process_label("python.exe", "leaky.py") == "python.exe (leaky.py)"
    assert process_label("chrome.exe", None) == "chrome.exe"


def test_command_line_is_read_only_for_interpreters() -> None:
    """Privacy guard: chrome.exe's command line is never touched; python.exe's yields only the file name."""
    from types import SimpleNamespace

    from app.monitoring.process_worker import ProcessReader

    class Proc:
        def __init__(self, pid: int, name: str, cmdline: list[str]) -> None:
            self.pid, self._name, self._cmdline = pid, name, cmdline

        def name(self) -> str:
            return self._name

        def cmdline(self) -> list[str]:
            if self._name == "chrome.exe":
                raise AssertionError("privacy: a non-interpreter's command line must never be read")
            return self._cmdline

    class Denied(Exception):
        pass

    reader = ProcessReader(SimpleNamespace(AccessDenied=Denied, NoSuchProcess=Denied, ZombieProcess=Denied))
    reader._procs = {  # noqa: SLF001
        1: Proc(1, "python.exe", ["python.exe", r"C:\secret\folder\leaky.py", "--password", "hunter2"]),
        2: Proc(2, "chrome.exe", ["chrome.exe", "--profile", "work"]),
    }
    assert reader.scripts([1, 2]) == {1: "leaky.py"}
