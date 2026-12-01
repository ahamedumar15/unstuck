from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

from app.agent import probes
from app.agent.probes import recent_updates, simulated_probes, startup_apps, uptime_hours

TODAY = date(2026, 12, 1)


def _boom() -> list[str]:
    raise RuntimeError("registry refused")


# --- startup_apps -----------------------------------------------------------

def test_startup_names_are_stripped_of_paths_and_args() -> None:
    raw = [
        r'"C:\Program Files\Foo\foo.exe" --minimized',
        r"C:\Users\alice\AppData\Local\Bar\bar.exe /silent",
        "Slack",
        r"C:\Users\alice\AppData\Roaming\Microsoft\Windows\Start Menu\Programs\Startup\Notes.lnk",
        "desktop.ini",
        "   ",
    ]
    out = startup_apps(runner=lambda: raw)
    assert out == ["bar", "foo", "Notes", "Slack"]
    for name in out:
        assert "\\" not in name and "/" not in name and "alice" not in name.lower()


def test_startup_names_deduped_case_insensitively_and_sorted() -> None:
    out = startup_apps(runner=lambda: ["zoom", "Slack", "ZOOM", "slack", "Teams"])
    assert out == ["Slack", "Teams", "zoom"]


def test_startup_capped_at_40() -> None:
    out = startup_apps(runner=lambda: [f"app{i:03d}" for i in range(100)])
    assert len(out) == 40


def test_startup_failure_returns_empty() -> None:
    assert startup_apps(runner=_boom) == []


def test_startup_names_with_user_or_host_are_dropped(monkeypatch) -> None:
    monkeypatch.setenv("USERNAME", "Alice")
    monkeypatch.setenv("COMPUTERNAME", "DESKTOP-9XYZ")
    out = startup_apps(runner=lambda: ["Slack", "Alice Sync", "backup-desktop-9xyz", "OneDrive"])
    assert out == ["OneDrive", "Slack"]


def test_startup_short_or_empty_identity_is_ignored(monkeypatch) -> None:
    monkeypatch.setenv("USERNAME", "ab")  # < 3 chars would match far too much
    monkeypatch.setenv("COMPUTERNAME", "")
    assert startup_apps(runner=lambda: ["Cab Tool", "Slack"]) == ["Cab Tool", "Slack"]


def test_startup_default_runner_never_raises(monkeypatch) -> None:
    monkeypatch.setattr(probes.sys, "platform", "linux")
    assert startup_apps() == []


# --- recent_updates ---------------------------------------------------------

def _ms(y: int, m: int, d: int) -> int:
    """Epoch ms of LOCAL midnight, as Get-HotFix reports InstalledOn."""
    return int(datetime(y, m, d).timestamp() * 1000)


def test_updates_parse_list_newest_first_and_filter_by_days() -> None:
    payload = json.dumps(
        [
            {"HotFixID": "KB5000001", "InstalledOn": "2026-11-10T00:00:00"},
            {"HotFixID": "KB5000002", "InstalledOn": "2026-11-28T00:00:00"},
            {"HotFixID": "KB5000003", "InstalledOn": "2026-11-20T00:00:00"},
            {"HotFixID": "KB5000004", "InstalledOn": "2026-01-01T00:00:00"},
        ]
    )
    out = recent_updates(14, runner=lambda: payload, today=TODAY)
    assert out == [
        {"kb": "KB5000002", "installed_on": "2026-11-28"},
        {"kb": "KB5000003", "installed_on": "2026-11-20"},
    ]


def test_updates_single_object_and_ms_date_format() -> None:
    payload = json.dumps({"HotFixID": "KB5031234", "InstalledOn": f"/Date({_ms(2026, 11, 28)})/"})
    assert recent_updates(7, runner=lambda: payload, today=TODAY) == [
        {"kb": "KB5031234", "installed_on": "2026-11-28"}
    ]


def test_updates_nested_value_and_datetime_shapes() -> None:
    payload = json.dumps(
        [
            {"HotFixID": "KB5000010", "InstalledOn": {"value": f"/Date({_ms(2026, 11, 30)})/", "DisplayHint": 2}},
            {"HotFixID": "KB5000011", "InstalledOn": {"DateTime": "Friday, November 27, 2026 12:00:00 AM"}},
            {"HotFixID": "KB5000012", "InstalledOn": "11/26/2026 12:00:00 AM"},
        ]
    )
    out = recent_updates(10, runner=lambda: payload, today=TODAY)
    assert [u["kb"] for u in out] == ["KB5000010", "KB5000012"]  # DateTime long form is unparseable -> skipped


def test_updates_ms_date_is_local_midnight_not_utc() -> None:
    # Local midnight of 2026-11-28 must stay 2026-11-28 whatever the machine's time zone is.
    for y, m, d in [(2026, 11, 28), (2026, 11, 14), (2026, 12, 1)]:
        payload = json.dumps({"HotFixID": "KB5000001", "InstalledOn": f"/Date({_ms(y, m, d)})/"})
        out = recent_updates(30, runner=lambda: payload, today=date(2026, 12, 1))
        assert out == [{"kb": "KB5000001", "installed_on": date(y, m, d).isoformat()}]


def test_updates_ms_date_with_offset_is_honoured_independent_of_machine_tz() -> None:
    def ms_at(offset_h: float, y: int, m: int, d: int) -> int:
        tz = timezone(timedelta(hours=offset_h))
        return int(datetime(y, m, d, tzinfo=tz).timestamp() * 1000)

    east = f"/Date({ms_at(5.5, 2026, 11, 28)}+0530)/"  # midnight in UTC+5:30 = 18:30Z the day before
    west = f"/Date({ms_at(-8, 2026, 11, 28)}-0800)/"  # midnight in UTC-8 = 08:00Z same day
    for raw in (east, west):
        out = recent_updates(7, runner=lambda: json.dumps({"HotFixID": "KB5000001", "InstalledOn": raw}), today=TODAY)
        assert out == [{"kb": "KB5000001", "installed_on": "2026-11-28"}], raw


def test_updates_dict_form_prefers_value_then_datetime() -> None:
    payload = json.dumps(
        [
            {
                "HotFixID": "KB5000020",
                "InstalledOn": {"value": f"/Date({_ms(2026, 11, 29)})/", "DisplayHint": 2, "DateTime": "11/01/2026 12:00:00 AM"},
            },
            {"HotFixID": "KB5000021", "InstalledOn": {"value": None, "DateTime": "11/27/2026 12:00:00 AM"}},
        ]
    )
    assert recent_updates(7, runner=lambda: payload, today=TODAY) == [
        {"kb": "KB5000020", "installed_on": "2026-11-29"},
        {"kb": "KB5000021", "installed_on": "2026-11-27"},
    ]


def test_updates_run_powershell_headless_with_no_stdin(monkeypatch) -> None:
    import subprocess

    seen: dict = {}

    class _R:
        returncode = 0
        stdout = "[]"

    def fake_run(cmd, **kw):
        seen.update(kw, cmd=cmd)
        return _R()

    monkeypatch.setattr(probes.sys, "platform", "win32")
    monkeypatch.setattr(probes.subprocess, "run", fake_run)
    assert recent_updates(7, today=TODAY) == []
    assert seen["stdin"] is subprocess.DEVNULL
    assert seen["timeout"] == 5
    assert seen["creationflags"] == getattr(subprocess, "CREATE_NO_WINDOW", 0)
    assert "Get-HotFix" in seen["cmd"][-1]


def test_updates_days_clamped_to_1_30() -> None:
    payload = json.dumps(
        [
            {"HotFixID": "KB5000001", "InstalledOn": "2026-11-01T00:00:00"},  # 30 days ago
            {"HotFixID": "KB5000002", "InstalledOn": "2026-10-20T00:00:00"},  # 42 days ago
        ]
    )
    assert [u["kb"] for u in recent_updates(999, runner=lambda: payload, today=TODAY)] == ["KB5000001"]
    assert recent_updates(0, runner=lambda: payload, today=TODAY) == []  # clamped to 1 day


def test_updates_capped_at_20_and_only_kb_ids() -> None:
    rows = [{"HotFixID": f"KB{5000000 + i}", "InstalledOn": "2026-11-28T00:00:00"} for i in range(30)]
    rows.append({"HotFixID": r"C:\secret", "InstalledOn": "2026-11-28T00:00:00"})
    out = recent_updates(30, runner=lambda: json.dumps(rows), today=TODAY)
    assert len(out) == 20
    assert all(u["kb"].startswith("KB") for u in out)


def test_updates_failures_return_empty() -> None:
    def boom() -> str:
        raise OSError("powershell missing")

    assert recent_updates(7, runner=boom, today=TODAY) == []
    assert recent_updates(7, runner=lambda: "not json", today=TODAY) == []
    assert recent_updates(7, runner=lambda: "", today=TODAY) == []
    assert recent_updates(7, runner=lambda: "null", today=TODAY) == []


def test_updates_default_runner_never_raises_off_windows(monkeypatch) -> None:
    monkeypatch.setattr(probes.sys, "platform", "linux")
    assert recent_updates(7) == []


# --- uptime -----------------------------------------------------------------

def test_uptime_rounds_to_tenth_of_an_hour() -> None:
    assert uptime_hours(boot_time=lambda: 1000.0, now=lambda: 1000.0 + 3600 * 5.26) == 5.3
    assert uptime_hours(boot_time=lambda: 0.0, now=lambda: 90.0) == 0.0
    assert uptime_hours(boot_time=lambda: 100.0, now=lambda: 50.0) == 0.0  # clock skew never negative


# --- demo mode --------------------------------------------------------------

def test_simulated_probes_are_stable_and_labelled() -> None:
    a, b = simulated_probes(), simulated_probes()
    assert a == b
    assert a["simulated"] is True
    assert a["startup_apps"] and a["recent_updates"] and a["uptime_hours"] > 0
    assert all("simulated" in n.lower() for n in a["startup_apps"])
    assert all(set(u) == {"kb", "installed_on"} for u in a["recent_updates"])


def test_simulated_update_dates_follow_today() -> None:
    from datetime import date

    rows = simulated_probes(today=date(2031, 3, 2))["recent_updates"]
    assert [r["installed_on"] for r in rows] == ["2031-02-27", "2031-02-19"]  # 3 and 11 days ago
    assert simulated_probes(today=date(2031, 3, 2)) == simulated_probes(today=date(2031, 3, 2))
