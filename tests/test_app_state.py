"""Preferences, data sources, assessment and demo data."""

from __future__ import annotations

import pytest

from app.config import AIProvider, Language, load_settings
from app.core.assessment import assess_snapshot
from app.core.data_source import Metric, NotConnectedSource
from app.core.errors import ConfigError
from app.core.events import EventNames
from app.core.logging_config import shutdown_logging
from app.core.models import DiskUsage, EvidenceKind, HealthState, RiskLevel, SystemSnapshot
from app.core.orchestrator import AppContext, bootstrap
from app.demo.assistant import demo_diagnose
from app.demo.data import DemoDeviceSource, demo_activity, demo_fix_history, demo_tickets, demo_weekly_summary

# --- settings / preferences ----------------------------------------------------------


def test_with_preferences_validates_and_ignores_non_editable(settings) -> None:
    updated = settings.with_preferences({"language": "si", "demo_mode": True, "database_path": "x.db"})
    assert updated.language is Language.SINHALA and updated.demo_mode
    assert updated.database_path == settings.database_path
    with pytest.raises(ConfigError):
        settings.with_preferences({"ollama_url": "not-a-url"})


def test_ai_provider_from_env() -> None:
    assert load_settings({"UNSTUCK_AI_PROVIDER": "OLLAMA"}).ai_provider is AIProvider.OLLAMA
    with pytest.raises(ConfigError):
        load_settings({"UNSTUCK_AI_PROVIDER": "skynet"})


def test_update_preferences_persists_audits_and_publishes(ctx: AppContext) -> None:
    seen = []
    ctx.events.subscribe(EventNames.SETTINGS_CHANGED, lambda e: seen.append(e.payload["changed"]))
    ctx.update_preferences({"demo_mode": True, "language": Language.TAMIL})
    assert ctx.settings.demo_mode and ctx.settings.language is Language.TAMIL
    assert ctx.repos.preferences.get_all() == {"demo_mode": True, "language": "ta"}
    assert seen == [["demo_mode", "language"]]
    assert ctx.audit.list_recent(1)[0].event_type == "settings.changed"


def test_update_preferences_noop_and_rejections(ctx: AppContext) -> None:
    ctx.update_preferences({"demo_mode": ctx.settings.demo_mode})
    assert ctx.repos.preferences.get_all() == {}
    with pytest.raises(ConfigError):
        ctx.update_preferences({"gemini_api_key": "x"})
    with pytest.raises(ConfigError):
        ctx.update_preferences({"ollama_url": "ftp://nope"})
    assert ctx.repos.preferences.get_all() == {}


def test_saved_preferences_apply_on_next_start(settings) -> None:
    first = bootstrap(settings, console_logging=False)
    first.update_preferences({"demo_mode": True, "ai_provider": AIProvider.RULES})
    shutdown_logging()
    second = bootstrap(settings, console_logging=False)
    try:
        assert second.settings.demo_mode and second.settings.ai_provider is AIProvider.RULES
        assert not second.base_settings.demo_mode
    finally:
        shutdown_logging()


def test_corrupt_saved_preference_does_not_block_startup(settings) -> None:
    first = bootstrap(settings, console_logging=False)
    first.repos.preferences.set_many({"ollama_url": "garbage"})
    shutdown_logging()
    second = bootstrap(settings, console_logging=False)
    try:
        assert second.settings.ollama_url == settings.ollama_url
    finally:
        shutdown_logging()


# --- data sources ---------------------------------------------------------------------


def test_data_source_follows_demo_mode(ctx: AppContext) -> None:
    source = ctx.data_source
    assert isinstance(source, NotConnectedSource)
    assert source.snapshot() is None and source.history(Metric.CPU) is None
    ctx.update_preferences({"demo_mode": True})
    assert ctx.data_source.is_demo and ctx.data_source.snapshot().is_demo


def test_demo_data_is_always_labelled() -> None:
    source = DemoDeviceSource()
    assert source.snapshot().is_demo
    assert all(source.history(m).is_demo for m in Metric)
    assert all(i.is_demo for i in demo_activity())
    assert all(r.is_demo for r in demo_fix_history())
    assert all(t.is_demo for t in demo_tickets())
    assert demo_weekly_summary().is_demo


def test_demo_history_is_deterministic() -> None:
    assert DemoDeviceSource().history(Metric.CPU) == DemoDeviceSource().history(Metric.CPU)


@pytest.mark.parametrize("problem", ["laptop slow", "disk is full", "wifi keeps dropping"])
def test_demo_diagnosis_separates_evidence_and_is_low_risk(problem: str) -> None:
    diagnosis = demo_diagnose(problem)
    kinds = {e.kind for e in diagnosis.evidence}
    assert kinds == {EvidenceKind.OBSERVED, EvidenceKind.ASSUMPTION}
    rec = diagnosis.recommendation
    assert rec.risk is RiskLevel.LOW and rec.will_do and rec.will_not_do


# --- assessment -------------------------------------------------------------------------


def _snap(cpu: float = 10, used: float = 4, disk_used: float = 100, online: bool = True) -> SystemSnapshot:
    return SystemSnapshot(cpu_percent=cpu, memory_used_gb=used, memory_total_gb=16,
                          disks=[DiskUsage(mount="C:\\", used_gb=disk_used, total_gb=500)], network_online=online)


def test_assessment_levels() -> None:
    assert assess_snapshot(_snap()).state is HealthState.OK
    warn = assess_snapshot(_snap(cpu=75))
    assert warn.state is HealthState.WARNING and warn.reasons == ["CPU usage is 75%"]
    assert assess_snapshot(_snap(disk_used=490)).state is HealthState.ERROR
    assert assess_snapshot(_snap(online=False)).state is HealthState.WARNING
