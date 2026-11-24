"""Preferences, data sources, assessment and demo data."""

from __future__ import annotations

import pytest

from app.config import AIProvider, Language, load_settings
from app.core.assessment import assess_snapshot
from app.core.data_source import Metric, NotConnectedSource
from app.core.errors import ConfigError
from app.core.events import EventNames
from app.core.logging_config import shutdown_logging
from app.core.models import (
    CpuReading,
    DiskUsage,
    EvidenceKind,
    HealthState,
    MemoryGrowth,
    MemoryReading,
    NetworkReport,
    NetworkState,
    RiskLevel,
    SystemSnapshot,
)
from app.core.orchestrator import AppContext, bootstrap
from app.demo.assistant import demo_diagnose
from app.demo.data import demo_activity, demo_fix_history, demo_tickets, demo_weekly_summary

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


def test_data_source_follows_monitoring_and_demo_mode(ctx: AppContext) -> None:
    source = ctx.data_source
    assert isinstance(source, NotConnectedSource)  # monitoring not started yet
    assert source.snapshot() is None and source.history(Metric.CPU) is None
    ctx.start_monitoring()
    assert ctx.data_source.connected and not ctx.data_source.is_demo
    assert ctx.data_source.snapshot().cpu_percent == 37.0  # mocked live data
    ctx.update_preferences({"demo_mode": True})
    assert ctx.data_source.is_demo and ctx.data_source.snapshot().is_demo
    ctx.update_preferences({"demo_mode": False})
    assert not ctx.data_source.is_demo


def test_evidence_from_context(ctx: AppContext) -> None:
    assert ctx.evidence() is None
    ctx.start_monitoring()
    evidence = ctx.evidence()
    assert evidence.cpu.percent == 37.0 and evidence.top_cpu_processes[0].name == "Teams.exe"


def test_sample_history_is_always_labelled() -> None:
    assert all(i.is_demo for i in demo_activity())
    assert all(r.is_demo for r in demo_fix_history())
    assert all(t.is_demo for t in demo_tickets())
    assert demo_weekly_summary().is_demo


@pytest.mark.parametrize("problem", ["laptop slow", "disk is full", "wifi keeps dropping"])
def test_demo_diagnosis_separates_evidence_and_is_low_risk(problem: str) -> None:
    diagnosis = demo_diagnose(problem)
    kinds = {e.kind for e in diagnosis.evidence}
    assert kinds == {EvidenceKind.OBSERVED, EvidenceKind.ASSUMPTION}
    rec = diagnosis.recommendation
    assert rec.risk is RiskLevel.LOW and rec.will_do and rec.will_not_do


# --- assessment -------------------------------------------------------------------------


def _snap(cpu: float = 10, used: float = 4, disk_used: float = 100,
          network: NetworkState = NetworkState.ONLINE, growth: list[MemoryGrowth] | None = None) -> SystemSnapshot:
    return SystemSnapshot(
        cpu=CpuReading(percent=cpu),
        memory=MemoryReading(total_gb=16, available_gb=16 - used, used_gb=used, percent=used / 16 * 100),
        disks=[DiskUsage(mount="C:\\", used_gb=disk_used, total_gb=500)],
        network=NetworkReport(state=network, detail="x"),
        memory_growth=growth or [],
    )


def test_assessment_levels() -> None:
    assert assess_snapshot(_snap()).state is HealthState.OK
    warn = assess_snapshot(_snap(cpu=75))
    assert warn.state is HealthState.WARNING and warn.reasons == ["CPU usage is 75%"]
    assert assess_snapshot(_snap(disk_used=490)).state is HealthState.ERROR
    assert assess_snapshot(_snap(network=NetworkState.NO_INTERNET)).state is HealthState.WARNING
    assert assess_snapshot(_snap(network=NetworkState.DEGRADED)).state is HealthState.WARNING


def test_endpoint_outage_is_not_a_device_problem() -> None:
    assert assess_snapshot(_snap(network=NetworkState.ENDPOINT_UNREACHABLE)).state is HealthState.OK
    assert assess_snapshot(_snap(network=NetworkState.CHECKS_DISABLED)).state is HealthState.OK


def test_memory_growth_raises_attention() -> None:
    growth = MemoryGrowth(pid=1, name="app.exe", start_mb=300, current_mb=900, rate_mb_per_min=120,
                          observed_seconds=300, samples=150)
    result = assess_snapshot(_snap(growth=[growth]))
    assert result.state is HealthState.WARNING and "app.exe memory grew 600 MB in 5 min" in result.reasons
