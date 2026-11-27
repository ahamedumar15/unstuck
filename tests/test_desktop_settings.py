"""Desktop launcher settings and "Start with Windows" (never touches the real registry)."""

from __future__ import annotations

import pytest

from app.config import LauncherMode
from app.core import autostart
from app.core.errors import ConfigError
from app.core.orchestrator import AppContext
from tests.fakes_autostart import FakeRunKey


def test_defaults_keep_the_floating_launcher_and_start_in_background(ctx: AppContext) -> None:
    s = ctx.settings
    assert s.launcher_mode is LauncherMode.FLOATING
    assert s.start_with_windows is False
    assert s.start_in_background is True


def test_launcher_mode_is_editable_and_persists(ctx: AppContext) -> None:
    ctx.update_preferences({"launcher_mode": "tray"})
    assert ctx.settings.launcher_mode is LauncherMode.TRAY
    assert ctx.repos.preferences.get_all()["launcher_mode"] == "tray"


def test_unknown_launcher_mode_falls_back_instead_of_dropping_all_preferences(ctx: AppContext) -> None:
    # One bad saved value must not make the app ignore every other saved preference.
    assert ctx.settings.with_preferences({"launcher_mode": "bogus", "language": "si"}).language.value == "si"
    assert ctx.settings.with_preferences({"launcher_mode": ["x"]}).launcher_mode is LauncherMode.FLOATING


def test_startup_command_quotes_paths_with_spaces() -> None:
    frozen = autostart.startup_command(frozen=True, executable=r"C:\Program Files\Unstuck\Unstuck.exe")
    assert frozen == r'"C:\Program Files\Unstuck\Unstuck.exe" --background'
    # No pythonw.exe next to this fake interpreter, so it falls back to python.exe.
    source = autostart.startup_command(
        frozen=False, executable=r"C:\no such dir\.venv\Scripts\python.exe", script=r"C:\My Files\run.py")
    assert source == r'"C:\no such dir\.venv\Scripts\python.exe" "C:\My Files\run.py" --background'


def test_start_with_windows_writes_and_removes_the_run_value(ctx: AppContext, fake_run_key: FakeRunKey) -> None:
    ctx.update_preferences({"start_with_windows": True})
    command = fake_run_key.values[autostart.VALUE_NAME]
    assert command.endswith("--background") and command.startswith('"')
    assert autostart.is_enabled(fake_run_key)

    ctx.update_preferences({"start_with_windows": False})
    assert autostart.VALUE_NAME not in fake_run_key.values


def test_a_failed_save_puts_the_windows_startup_entry_back(
        ctx: AppContext, fake_run_key: FakeRunKey, monkeypatch: pytest.MonkeyPatch) -> None:
    """Review #6: the Run entry is written before the setting is saved. If the save fails, it must not stay."""
    def disk_full(values) -> None:  # noqa: ANN001
        raise RuntimeError("disk full")

    monkeypatch.setattr(ctx.repos.preferences, "set_many", disk_full)
    with pytest.raises(RuntimeError):
        ctx.update_preferences({"start_with_windows": True})
    assert autostart.VALUE_NAME not in fake_run_key.values  # Windows must not start Unstuck at sign-in
    assert ctx.settings.start_with_windows is False  # and the setting still says so


def test_a_failed_save_keeps_the_entry_when_turning_it_off_fails(
        ctx: AppContext, fake_run_key: FakeRunKey, monkeypatch: pytest.MonkeyPatch) -> None:
    ctx.update_preferences({"start_with_windows": True})
    command = fake_run_key.values[autostart.VALUE_NAME]

    def disk_full(values) -> None:  # noqa: ANN001
        raise RuntimeError("disk full")

    monkeypatch.setattr(ctx.repos.preferences, "set_many", disk_full)
    with pytest.raises(RuntimeError):
        ctx.update_preferences({"start_with_windows": False})
    assert fake_run_key.values.get(autostart.VALUE_NAME) == command  # still on: the saved setting is still on
    assert ctx.settings.start_with_windows is True


def test_a_refusal_by_windows_saves_nothing(ctx: AppContext, fake_run_key: FakeRunKey) -> None:
    fake_run_key.fail = PermissionError("access denied")
    with pytest.raises(ConfigError, match="Windows startup"):
        ctx.update_preferences({"start_with_windows": True})
    assert ctx.settings.start_with_windows is False  # setting and registry still agree
    assert "start_with_windows" not in ctx.repos.preferences.get_all()


def test_other_preferences_never_touch_the_run_key(ctx: AppContext, fake_run_key: FakeRunKey) -> None:
    fake_run_key.fail = PermissionError("would raise if touched")
    ctx.update_preferences({"launcher_mode": "off", "start_in_background": False})
    assert ctx.settings.launcher_mode is LauncherMode.OFF
