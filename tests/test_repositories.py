from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.core.models import Ticket, TicketSeverity, VerificationVerdict, utc_now
from app.database.db import Database
from app.database.repositories import (
    DiagnosticSessionRepository,
    FixHistoryRepository,
    PreferencesRepository,
    TicketRepository,
    week_start,
)


def test_preferences_roundtrip_and_upsert(db: Database) -> None:
    repo = PreferencesRepository(db)
    repo.set_many({"demo_mode": True, "language": "si"})
    repo.set_many({"language": "ta"})
    assert repo.get_all() == {"demo_mode": True, "language": "ta"}


def test_preferences_refuse_api_key(db: Database) -> None:
    with pytest.raises(ValueError, match="secret"):
        PreferencesRepository(db).set_many({"gemini_api_key": "abc"})
    assert PreferencesRepository(db).get_all() == {}


def test_fix_history_joins_session(db: Database) -> None:
    sessions, fixes = DiagnosticSessionRepository(db), FixHistoryRepository(db)
    start = utc_now() - timedelta(minutes=5)
    sessions.create("s1", "Laptop slow", started_at=start)
    fixes.add(session_id="s1", action_id="restart_teams", action_title="Restart Teams", preview_text="p",
              approved=True, executed_at=utc_now(), verdict=VerificationVerdict.IMPROVED)
    sessions.finish("s1", status="resolved", diagnosis_summary="Teams high CPU", ended_at=start + timedelta(seconds=90))

    [record] = fixes.list_recent()
    assert record.problem == "Laptop slow"
    assert record.diagnosis == "Teams high CPU"
    assert record.action == "Restart Teams"
    assert record.verdict is VerificationVerdict.IMPROVED
    assert record.duration_seconds == pytest.approx(90)
    assert record.is_demo is False


def test_fix_without_session_still_listed(db: Database) -> None:
    FixHistoryRepository(db).add(session_id=None, action_id="flush_dns", action_title="Flush DNS",
                                 preview_text="p", approved=False)
    [record] = FixHistoryRepository(db).list_recent()
    assert record.problem == "—" and not record.approved and record.duration_seconds is None


def test_weekly_summary_counts_only_this_week_and_never_invents_minutes(db: Database) -> None:
    fixes = FixHistoryRepository(db)
    now = utc_now()
    fixes.add(session_id=None, action_id="a", action_title="A", preview_text="p", approved=True,
              executed_at=now, verdict=VerificationVerdict.IMPROVED, decided_at=now)
    fixes.add(session_id=None, action_id="b", action_title="B", preview_text="p", approved=True,
              executed_at=now, verdict=VerificationVerdict.UNRESOLVED, decided_at=now)
    old = week_start(now) - timedelta(days=1)
    fixes.add(session_id=None, action_id="c", action_title="C", preview_text="p", approved=True,
              executed_at=old, verdict=VerificationVerdict.IMPROVED, decided_at=old)
    summary = fixes.weekly_summary(now)
    assert summary.issues_resolved == 1
    assert summary.fixes_applied == 2
    assert summary.minutes_saved is None


def test_week_start_is_monday() -> None:
    assert week_start(datetime(2026, 11, 26, 15, 30, tzinfo=UTC)) == datetime(2026, 11, 23, tzinfo=UTC)


def test_recent_activity_includes_latest_verdict(db: Database) -> None:
    sessions = DiagnosticSessionRepository(db)
    sessions.create("s1", "Disk full")
    sessions.finish("s1", status="resolved", diagnosis_summary="Temp files 9 GB")
    FixHistoryRepository(db).add(session_id="s1", action_id="clean", action_title="Clean", preview_text="p",
                                 approved=True, verdict=VerificationVerdict.IMPROVED)
    [item] = sessions.recent_activity()
    assert item.title == "Disk full" and item.detail == "Temp files 9 GB"
    assert item.verdict is VerificationVerdict.IMPROVED


def _ticket(**kw) -> Ticket:  # noqa: ANN003
    base = dict(id="T-1", session_id=None, created_at=utc_now(), title="Wi-Fi drops",
                severity=TicketSeverity.MEDIUM, status="draft", summary="s", body_markdown="## Problem\nx")
    return Ticket(**{**base, **kw})


def test_tickets_roundtrip(db: Database) -> None:
    repo = TicketRepository(db)
    repo.add(_ticket())
    repo.add(_ticket(id="T-2", created_at=utc_now() + timedelta(seconds=1)))
    tickets = repo.list_recent()
    assert [t.id for t in tickets] == ["T-2", "T-1"]
    assert tickets[1].severity is TicketSeverity.MEDIUM


def test_demo_tickets_are_never_persisted(db: Database) -> None:
    with pytest.raises(ValueError, match="demo"):
        TicketRepository(db).add(_ticket(is_demo=True))
