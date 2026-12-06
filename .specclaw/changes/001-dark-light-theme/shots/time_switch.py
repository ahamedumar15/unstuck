"""Deterministic offscreen screenshots of every Unstuck surface, for the theme change (AC-7, AC-11).

Usage (from the repo root):  python <this file> <out_dir> [dark|light]

Builds the real AppShell over the test fakes (FakeBackend: fixed CPU/memory/disk/processes, offline, no
real actions), then grabs: each dashboard page at a tall fixed size (so scroll areas show everything), the chat
popup after a real offline diagnosis with its fix card, and the floating launcher (healthy, and red with glow).
Before the theme feature exists only "dark" is possible (the app's only look); afterwards the theme is applied
through ThemeManager exactly as run_gui does.
"""

from __future__ import annotations

import os
import socket
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "windows")
REPO = Path.cwd()
sys.path.insert(0, str(REPO))

DEMO_COMPUTER_NAME = "DEMO-LAPTOP"
DEMO_DATA_ROOT = Path(os.environ.get("UNSTUCK_SHOTS_DIR", "C:/Users/Public/UnstuckDemo"))

from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402


def pump(seconds: float = 0.3) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QApplication.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        time.sleep(0.01)


def main() -> int:
    out = Path(sys.argv[1])
    theme = sys.argv[2] if len(sys.argv) > 2 else "dark"
    live = theme == "light-live"  # build everything in Dark, then switch to Light with the windows open
    if live:
        theme = "dark"
    out.mkdir(parents=True, exist_ok=True)

    from app.config import load_settings
    from app.core.orchestrator import bootstrap
    from app.monitoring.manager import MonitoringManager
    from app.ui.styles.theme import application_font
    from tests.fakes import FakeActionOps, FakeBackend, FakeSynth
    from tests.fakes_autostart import FakeRunKey

    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setFont(application_font())

    import shutil
    # Neutral demo values, because both are visible in the screenshots: the computer name (sidebar) and the data
    # folder (Settings > System readiness). Never the real machine name or a path under the user's profile.
    socket.gethostname = lambda: DEMO_COMPUTER_NAME
    tmp = DEMO_DATA_ROOT
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir()
    env = {"UNSTUCK_DATA_DIR": str(tmp / "data"), "UNSTUCK_OFFLINE_MODE": "true",
           "UNSTUCK_NETWORK_TEST_HOST": "test.example"}
    settings = load_settings(env)
    backend = FakeBackend()
    temp = tmp / "Temp"
    temp.mkdir()
    manager = MonitoringManager(live_backend=lambda: backend, threaded=False)
    manager._real_ops = FakeActionOps([temp], extra={10: ["Teams.exe", 10.0, "LAPTOP\\jo", 1, True]})  # noqa: SLF001
    ctx = bootstrap(settings, console_logging=False, monitoring=manager, run_key=FakeRunKey())
    from app.voice.service import VoiceService
    ctx._voice = VoiceService(tts=FakeSynth(), audit=ctx.repos.audit)  # noqa: SLF001

    try:
        from app.ui.styles.theme_manager import ThemeManager  # exists only after the feature
    except ImportError:
        if theme != "dark":
            print("ERROR: no ThemeManager yet; only the dark baseline can be captured")
            return 2
        from app.ui.styles.theme import build_stylesheet
        app.setStyleSheet(build_stylesheet())
    else:
        if theme != "dark" or ctx.settings.theme.value != "dark":
            ctx.update_preferences({"theme": theme})
        ThemeManager(app, ctx).apply()

    ctx.start_monitoring()
    ctx.engine.min_sampling_s = 0
    ctx.engine.evidence_wait_s = 0
    for _ in range(6):
        ctx.monitoring.tick()

    from app.core.models import HealthState
    from app.ui.launcher import AlertGlow
    from app.ui.services import PageKey
    from app.ui.shell import AppShell

    shell = AppShell(ctx, quit_app=lambda: None, tray_available=False)
    win = shell.dashboard
    win.live_timer.stop()
    win.resize(1280, 800)
    win.show()
    pump(0.8)

    if live:  # build every page and a full conversation first, in Dark
        for key in win.pages:
            win.navigate(key, animate=False)
            win.pages[key].refresh()
            pump(0.3)
        backend.cpu = 96.0
        backend.procs[0] = backend.procs[0].__class__(pid=10, name="Teams.exe", cpu_percent=400.0,
                                                      rss_bytes=900 * 1024**2, memory_percent=5.5)
        for _ in range(60):
            ctx.monitoring.tick()
        shell.popup.set_pinned(True)
        shell.open_chat()
        shell.popup.resize(460, 1500)
        shell.popup.assistant.input.setPlainText("My laptop is very slow")
        shell.popup.assistant.send_current()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and not (shell.popup.assistant.action_cards and not shell.popup.assistant.busy):
            pump(0.1)
        pass  # no approval: no background measurement
        pump(1.5)
        from PySide6.QtWidgets import QApplication as _QA
        import os, collections
        from app.ui.styles import theme_manager as _tm
        if os.environ.get("EXP_NOUPDATES"):
            _orig=_tm.ThemeManager._switch_to
            def _patched(self, palette):
                tops=[w for w in _QA.topLevelWidgets() if w.isVisible()]
                for w in tops: w.setUpdatesEnabled(False)
                try: _orig(self, palette)
                finally:
                    for w in tops: w.setUpdatesEnabled(True)
            _tm.ThemeManager._switch_to=_patched
        _c=collections.Counter(type(w).__name__ for w in _QA.allWidgets())
        print("TOPTYPES", _c.most_common(8), "toplevels", len(_QA.topLevelWidgets()))
        _times=[]
        for _t in ("light","dark")*5:
            _before=collections.Counter(type(w).__name__ for w in _QA.allWidgets())
            _s=time.perf_counter(); ctx.update_preferences({"theme": _t}); _QA.processEvents(); _times.append(time.perf_counter()-_s)
            for _ in range(5): _QA.processEvents()
            from PySide6.QtCore import QCoreApplication, QEvent
            QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
            _after=collections.Counter(type(w).__name__ for w in _QA.allWidgets())
            print("SWITCH", _t, sum(_before.values()), "->", sum(_after.values()), dict((_after-_before).most_common(6)))
        print("SWITCH_TIMES_S", [round(x,3) for x in _times], "widgets", len(_QA.allWidgets()))
        return 0
        pump(1.0)
        shell.popup.grab().save(str(out / "chat_popup_verifying.png"))
        shell.launcher.show()
        shell.launcher.set_status(HealthState.ERROR, "CPU usage is very high")
        shell.launcher.set_alert(AlertGlow.STEADY)
        pump(0.3)
        shell.launcher.grab().save(str(out / "launcher_alert.png"))
    for key in (PageKey.OVERVIEW, PageKey.HEALTH, PageKey.HISTORY, PageKey.TICKETS, PageKey.PRODUCTIVITY,
                PageKey.SETTINGS):
        win.navigate(key, animate=False)
        win.pages[key].refresh()
        pump(0.6)
        win.pages[key].refresh()  # charts: draw from the same, complete series
        pump(1.5 if key is PageKey.HEALTH else 0.4)
        win.grab().save(str(out / f"page_{key.value}.png"))

    if live:
        shell.quit()
        ctx.verification.cancel()
        ctx.monitoring.stop()
        print(f"captured {len(list(out.glob('*.png')))} screenshots (live switch to light) -> {out}")
        return 0
    # Chat popup after a real offline diagnosis of sustained high CPU, with its dry-run fix card.
    backend.cpu = 96.0
    backend.procs[0] = backend.procs[0].__class__(pid=10, name="Teams.exe", cpu_percent=400.0,
                                                  rss_bytes=900 * 1024**2, memory_percent=5.5)
    for _ in range(60):
        ctx.monitoring.tick()
    popup = shell.popup
    popup.set_pinned(True)
    popup.resize(460, 1500)
    shell.open_chat()
    popup.resize(460, 1500)
    popup.assistant.input.setPlainText("My laptop is very slow")
    popup.assistant.send_current()
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline and not (popup.assistant.action_cards and not popup.assistant.busy):
        pump(0.1)
    pump(0.8)
    popup.grab().save(str(out / "chat_popup.png"))
    cards = popup.assistant.action_cards
    if cards:  # approve the dry-run fix: the action result + the verification panel (measuring)
        cards[0].approve_button.click()
        pump(1.5)
        popup.grab().save(str(out / "chat_popup_verifying.png"))
    else:
        print("WARNING: no fix card was offered")

    launcher = shell.launcher
    launcher.show()
    launcher.set_status(HealthState.OK, "Healthy")
    pump(0.3)
    launcher.grab().save(str(out / "launcher_ok.png"))
    launcher.set_status(HealthState.ERROR, "CPU usage is very high")
    launcher.set_alert(AlertGlow.STEADY)
    pump(0.3)
    launcher.grab().save(str(out / "launcher_alert.png"))

    shell.quit()
    ctx.verification.cancel()
    ctx.monitoring.stop()
    print(f"captured {len(list(out.glob('*.png')))} screenshots ({theme}) -> {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
