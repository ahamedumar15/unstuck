"""Entry point.

    python run.py                launch the desktop app
    python run.py --background   start with only the floating icon and tray (no dashboard)
    python run.py --check        run health checks headlessly (exit code 0 = healthy)
"""

from __future__ import annotations

import argparse
import logging
import sys
import threading
from types import TracebackType

from app import APP_NAME, __version__
from app.core.errors import UnstuckError, install_exception_hooks
from app.core.models import HealthState
from app.core.orchestrator import bootstrap

logger = logging.getLogger(__name__)

_ICONS = {HealthState.OK: "[ OK ]", HealthState.WARNING: "[WARN]", HealthState.ERROR: "[FAIL]", HealthState.SKIPPED: "[SKIP]"}


def _parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="unstuck", description=f"{APP_NAME} — AI IT teammate")
    parser.add_argument("--check", action="store_true", help="run health checks and exit")
    parser.add_argument("--background", action="store_true",
                        help="start with only the floating icon and tray icon (no dashboard)")
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    return parser.parse_args(argv)


def run_check() -> int:
    try:
        ctx = bootstrap(console_logging=False)
    except UnstuckError as exc:
        print(f"[FAIL] startup: {exc}", file=sys.stderr)
        return 2
    report = ctx.health_check()
    print(f"{APP_NAME} {__version__} health check")
    for check in report.checks:
        print(f"  {_ICONS[check.state]} {check.name}: {check.detail}")
    print(f"Overall: {report.overall.value.upper()}  (log: {ctx.log_file})")
    return 0 if report.healthy else 1


def _qt_error_dialog(
    exc_type: type[BaseException], exc_value: BaseException, tb: TracebackType | None
) -> None:
    from PySide6.QtWidgets import QApplication, QMessageBox

    if QApplication.instance() is None or threading.current_thread() is not threading.main_thread():
        return
    message = exc_value.user_message if isinstance(exc_value, UnstuckError) else (
        "An unexpected error occurred. Details were written to the log file."
    )
    QMessageBox.critical(None, APP_NAME, message)


def run_gui(background: bool = False) -> int:
    from PySide6.QtWidgets import QApplication, QMessageBox

    from app.ui.shell import AppShell
    from app.ui.single_instance import InstanceServer, notify_running_instance
    from app.ui.styles.theme import application_font, build_stylesheet

    if sys.platform == "win32":
        try:  # own taskbar grouping/icon instead of python.exe's
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Unstuck.Desktop")
        except (AttributeError, OSError):
            pass

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)  # the shell decides when the app ends
    if notify_running_instance():  # one copy at a time: wake the running one and leave
        return 0
    instance_server = InstanceServer(parent=app)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setStyle("Fusion")
    app.setFont(application_font())
    app.setStyleSheet(build_stylesheet())  # Dark until the saved theme is known (a startup error dialog)
    from app.ui.icons import app_icon

    app.setWindowIcon(app_icon())  # window, title bar and taskbar (with the AppUserModelID above)
    install_exception_hooks(_qt_error_dialog)

    try:
        ctx = bootstrap()
    except UnstuckError as exc:
        logger.critical("Startup failed: %s", exc)
        QMessageBox.critical(None, APP_NAME, f"{exc.user_message}\n\n{exc}")
        return 2

    from app.ui.styles.theme_manager import ThemeManager

    theme = ThemeManager(app, ctx)  # Light/Dark from the saved setting (or Windows), before any window exists
    theme.apply()
    app.aboutToQuit.connect(theme.dispose)

    ctx.start_monitoring()  # background threads; the UI only reads the results
    shell = AppShell(ctx)
    instance_server.on_show(shell.open_chat)  # also replays a launch that came during startup
    stop_when_app_ends(app, shell)
    shell.start(background=background)
    try:
        return app.exec()
    finally:
        shell.quit()  # however the loop ended; does nothing if the Quit menu already did it


def stop_when_app_ends(app, shell) -> None:  # noqa: ANN001
    """Windows sign-out and shutdown end the event loop without the Quit menu: run the same cleanup then
    (cancel running checks, stop monitoring, write "app stopped"). ``shell.quit`` is safe to call twice."""
    app.aboutToQuit.connect(shell.quit)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(sys.argv[1:] if argv is None else argv)
    install_exception_hooks()
    return run_check() if args.check else run_gui(background=args.background)


if __name__ == "__main__":
    sys.exit(main())
