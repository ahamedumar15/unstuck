from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from app.core.errors import DatabaseError
from app.core.models import AuditActor
from app.database.db import EXPECTED_TABLES, MIGRATIONS, Database, Migration
from app.database.repositories import AuditLogRepository


def test_initialize_creates_all_tables(tmp_path: Path) -> None:
    db = Database(tmp_path / "nested" / "u.db")
    applied = db.initialize()
    assert applied == [m.version for m in MIGRATIONS]
    assert EXPECTED_TABLES <= db.table_names()
    assert db.current_version() == db.latest_version


def test_initialize_is_idempotent(db: Database) -> None:
    assert db.initialize() == []
    with db.connect() as conn:
        count = conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0]
    assert count == len(MIGRATIONS)


def test_new_migration_applies_incrementally(db: Database) -> None:
    extra = Migration(version=db.latest_version + 1, description="add probe", sql="CREATE TABLE probe (x INTEGER);")
    upgraded = Database(db.path, migrations=(*MIGRATIONS, extra))
    assert upgraded.initialize() == [extra.version]
    assert "probe" in upgraded.table_names()


def test_failed_migration_rolls_back(db: Database) -> None:
    bad = Migration(
        version=db.latest_version + 1,
        description="broken",
        sql="CREATE TABLE half_done (x INTEGER); THIS IS NOT SQL;",
    )
    broken = Database(db.path, migrations=(*MIGRATIONS, bad))
    with pytest.raises(DatabaseError):
        broken.initialize()
    assert "half_done" not in broken.table_names()
    assert broken.current_version() == db.latest_version


def test_refuses_database_from_newer_build(db: Database) -> None:
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO schema_migrations (version, description, applied_at) VALUES (999, 'future', 'x')"
        )
    with pytest.raises(DatabaseError):
        db.initialize()


def test_audit_log_roundtrip(db: Database) -> None:
    repo = AuditLogRepository(db)
    entry = repo.append(
        "fix.approved", "User approved fix", actor=AuditActor.USER, details={"action": "x"}, session_id="s1"
    )
    assert entry.id > 0
    [loaded] = repo.list_recent()
    assert loaded == entry


def test_audit_log_is_append_only(db: Database) -> None:
    AuditLogRepository(db).append("x", "y")
    with db.connect() as conn:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            conn.execute("UPDATE audit_logs SET message = 'tampered'")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            conn.execute("DELETE FROM audit_logs")


def test_audit_actor_constraint(db: Database) -> None:
    with db.connect() as conn, pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO audit_logs (created_at, actor, event_type, message) VALUES ('t', 'hacker', 'e', 'm')"
        )


def test_transaction_rolls_back_on_error(db: Database) -> None:
    with pytest.raises(RuntimeError):
        with db.transaction() as conn:
            conn.execute(
                "INSERT INTO weekly_metrics (week_start, updated_at) VALUES ('2026-11-23', 'now')"
            )
            raise RuntimeError("boom")
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM weekly_metrics").fetchone()[0] == 0



def test_migration_5_adds_ticket_events(tmp_path: Path) -> None:
    fresh = Database(tmp_path / "fresh.db")
    fresh.initialize()
    assert fresh.latest_version >= 5
    assert "ticket_events" in fresh.table_names()
    assert "ticket_events" in EXPECTED_TABLES
    with fresh.connect() as conn:
        assert "reference_json" in {r["name"] for r in conn.execute("PRAGMA table_info(tickets)")}

    # A database that stopped at v4 (with an existing ticket) upgrades in place.
    v4 = tuple(m for m in MIGRATIONS if m.version <= 4)
    old = Database(tmp_path / "old.db", migrations=v4)
    old.initialize()
    assert "ticket_events" not in old.table_names()
    with old.connect() as conn:
        conn.execute(
            "INSERT INTO tickets (id, created_at, title, severity, summary, evidence_json, body_markdown) "
            "VALUES ('T-old', '2026-01-01T00:00:00+00:00', 't', 'low', 's', '[]', 'b')"
        )
    upgraded = Database(old.path)
    assert upgraded.initialize() == [5]
    assert "ticket_events" in upgraded.table_names()
    with upgraded.connect() as conn:
        assert "reference_json" in {r["name"] for r in conn.execute("PRAGMA table_info(tickets)")}
        assert conn.execute("SELECT reference_json FROM tickets WHERE id = 'T-old'").fetchone()[0] is None
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO ticket_events (ticket_id, occurred_at, kind, details_json) VALUES ('T-old', 'x', 'bogus', '{}')"
            )
