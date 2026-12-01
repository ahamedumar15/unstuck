"""SQLite access with a versioned, forward-only migration mechanism.

Each migration has an integer version and runs exactly once inside a transaction.
Applied versions are recorded in ``schema_migrations``. Opening a database created by
a newer Unstuck build (unknown higher version) is refused rather than risking damage.
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from app.core.errors import DatabaseError
from app.core.models import utc_now

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Migration:
    version: int
    description: str
    sql: str


MIGRATIONS: tuple[Migration, ...] = (
    Migration(
        version=1,
        description="initial schema",
        sql="""
        CREATE TABLE audit_logs (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at    TEXT    NOT NULL,
            actor         TEXT    NOT NULL CHECK (actor IN ('system', 'user', 'ai')),
            event_type    TEXT    NOT NULL,
            message       TEXT    NOT NULL,
            details_json  TEXT    NOT NULL DEFAULT '{}',
            session_id    TEXT
        );
        CREATE INDEX idx_audit_logs_created_at ON audit_logs (created_at);
        CREATE INDEX idx_audit_logs_session    ON audit_logs (session_id);

        -- The audit trail is append-only.
        CREATE TRIGGER audit_logs_no_update BEFORE UPDATE ON audit_logs
        BEGIN SELECT RAISE(ABORT, 'audit_logs is append-only'); END;
        CREATE TRIGGER audit_logs_no_delete BEFORE DELETE ON audit_logs
        BEGIN SELECT RAISE(ABORT, 'audit_logs is append-only'); END;

        CREATE TABLE diagnostic_sessions (
            id              TEXT PRIMARY KEY,
            started_at      TEXT NOT NULL,
            ended_at        TEXT,
            problem_text    TEXT NOT NULL,
            language        TEXT NOT NULL DEFAULT 'en',
            input_mode      TEXT NOT NULL DEFAULT 'text' CHECK (input_mode IN ('text', 'voice')),
            status          TEXT NOT NULL DEFAULT 'open',
            ai_provider     TEXT,
            evidence_json   TEXT NOT NULL DEFAULT '[]',
            diagnosis_json  TEXT
        );
        CREATE INDEX idx_sessions_started_at ON diagnostic_sessions (started_at);

        CREATE TABLE fix_history (
            id                   INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id           TEXT REFERENCES diagnostic_sessions (id) ON DELETE SET NULL,
            action_id            TEXT NOT NULL,
            action_params_json   TEXT NOT NULL DEFAULT '{}',
            preview_text         TEXT NOT NULL,
            approved             INTEGER NOT NULL DEFAULT 0 CHECK (approved IN (0, 1)),
            decided_at           TEXT,
            executed_at          TEXT,
            result_status        TEXT,
            result_detail        TEXT,
            before_metrics_json  TEXT,
            after_metrics_json   TEXT,
            verdict              TEXT
        );
        CREATE INDEX idx_fix_history_session ON fix_history (session_id);

        CREATE TABLE tickets (
            id             TEXT PRIMARY KEY,
            session_id     TEXT REFERENCES diagnostic_sessions (id) ON DELETE SET NULL,
            created_at     TEXT NOT NULL,
            title          TEXT NOT NULL,
            severity       TEXT NOT NULL,
            status         TEXT NOT NULL DEFAULT 'draft',
            summary        TEXT NOT NULL,
            evidence_json  TEXT NOT NULL DEFAULT '[]',
            body_markdown  TEXT NOT NULL
        );

        CREATE TABLE weekly_metrics (
            week_start         TEXT PRIMARY KEY,  -- ISO date of the Monday
            sessions_count     INTEGER NOT NULL DEFAULT 0,
            fixes_applied      INTEGER NOT NULL DEFAULT 0,
            fixes_resolved     INTEGER NOT NULL DEFAULT 0,
            tickets_created    INTEGER NOT NULL DEFAULT 0,
            updated_at         TEXT NOT NULL
        );
        """,
    ),
    Migration(
        version=2,
        description="user preferences and fix titles",
        sql="""
        -- Non-secret user preferences set from the Settings page. Never stores API keys.
        CREATE TABLE user_preferences (
            key         TEXT PRIMARY KEY,
            value_json  TEXT NOT NULL,
            updated_at  TEXT NOT NULL
        );

        ALTER TABLE fix_history ADD COLUMN action_title TEXT;
        """,
    ),
    Migration(
        version=3,
        description="verification results and productivity runs",
        sql="""
        -- Full verification record (verdict, comparisons, timeline); before/after windows are
        -- stored in the existing before_metrics_json / after_metrics_json columns.
        ALTER TABLE fix_history ADD COLUMN verification_json TEXT;
        ALTER TABLE fix_history ADD COLUMN verified_at TEXT;

        -- One row per verified fix: time from the user's first message to the verdict, compared
        -- with the manual baseline that was set at the time (NULL = no baseline, never guessed).
        CREATE TABLE productivity_runs (
            id                     INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id             TEXT REFERENCES diagnostic_sessions (id) ON DELETE SET NULL,
            fix_id                 INTEGER REFERENCES fix_history (id) ON DELETE SET NULL,
            started_at             TEXT NOT NULL,
            verified_at            TEXT NOT NULL,
            seconds_to_verdict     REAL NOT NULL CHECK (seconds_to_verdict >= 0),
            interactions           INTEGER NOT NULL CHECK (interactions >= 0),
            approved_actions       INTEGER NOT NULL CHECK (approved_actions >= 0),
            verdict                TEXT NOT NULL,
            category               TEXT,
            baseline_seconds       REAL,
            baseline_interactions  INTEGER
        );
        CREATE INDEX idx_productivity_verified_at ON productivity_runs (verified_at);
        """,
    ),
    Migration(
        version=4,
        description="evidence-backed tickets, survey baselines, weekly snapshots",
        sql="""
        -- Tickets keep the structured facts they were generated from, how they were written, and
        -- how complete their evidence is (for IT metrics).
        ALTER TABLE tickets ADD COLUMN facts_json TEXT;
        ALTER TABLE tickets ADD COLUMN writer TEXT NOT NULL DEFAULT 'template';
        ALTER TABLE tickets ADD COLUMN ai_summary TEXT;
        ALTER TABLE tickets ADD COLUMN category TEXT;
        ALTER TABLE tickets ADD COLUMN verdict TEXT;
        ALTER TABLE tickets ADD COLUMN language TEXT;
        ALTER TABLE tickets ADD COLUMN fields_populated INTEGER;
        ALTER TABLE tickets ADD COLUMN fields_total INTEGER;
        ALTER TABLE tickets ADD COLUMN triage_answered INTEGER;
        ALTER TABLE tickets ADD COLUMN triage_total INTEGER;
        ALTER TABLE tickets ADD COLUMN updated_at TEXT;
        CREATE INDEX idx_tickets_created_at ON tickets (created_at);

        -- Manually measured baselines (e.g. from a team survey): how long resolving an issue took
        -- WITHOUT Unstuck. Never filled in by the app.
        CREATE TABLE baseline_measurements (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            entered_at    TEXT NOT NULL,
            category      TEXT NOT NULL DEFAULT 'any',
            minutes       REAL NOT NULL CHECK (minutes > 0),
            interactions  INTEGER CHECK (interactions IS NULL OR interactions > 0),
            respondents   INTEGER NOT NULL DEFAULT 1 CHECK (respondents > 0),
            source        TEXT NOT NULL,
            note          TEXT
        );

        ALTER TABLE productivity_runs ADD COLUMN baseline_source TEXT;

        ALTER TABLE weekly_metrics ADD COLUMN minutes_saved REAL;
        ALTER TABLE weekly_metrics ADD COLUMN minutes_saved_runs INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE weekly_metrics ADD COLUMN improved_fixes INTEGER NOT NULL DEFAULT 0;
        """,
    ),
    Migration(
        version=5,
        description="ticket watching: reference window and events",
        sql="""
        -- What a ticket was about when it was created (focus, disk mount, the numbers then), so the
        -- app can keep watching for the same problem. Never rewritten by a normal ticket update.
        ALTER TABLE tickets ADD COLUMN reference_json TEXT;

        -- Things that happened to a ticket after it was created: the problem coming back, or a re-check.
        CREATE TABLE ticket_events (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            ticket_id     TEXT NOT NULL,
            occurred_at   TEXT NOT NULL,
            kind          TEXT NOT NULL CHECK (kind IN ('recurrence','recheck')),
            details_json  TEXT NOT NULL
        );
        CREATE INDEX idx_ticket_events_ticket ON ticket_events (ticket_id, occurred_at);
        """,
    ),
)

EXPECTED_TABLES = frozenset(
    {
        "audit_logs",
        "fix_history",
        "diagnostic_sessions",
        "tickets",
        "weekly_metrics",
        "user_preferences",
        "productivity_runs",
        "baseline_measurements",
        "ticket_events",
    }
)


class Database:
    def __init__(self, path: Path, migrations: tuple[Migration, ...] = MIGRATIONS) -> None:
        self.path = path
        self._migrations = tuple(sorted(migrations, key=lambda m: m.version))
        versions = [m.version for m in self._migrations]
        if len(set(versions)) != len(versions):
            raise DatabaseError("duplicate migration versions")

    @property
    def latest_version(self) -> int:
        return self._migrations[-1].version if self._migrations else 0

    def _open(self) -> sqlite3.Connection:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        except (OSError, sqlite3.Error) as exc:
            raise DatabaseError(f"cannot open database at {self.path}: {exc}") from exc
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA journal_mode = WAL")
        return conn

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        """Autocommit connection; use ``transaction()`` for multi-statement atomic writes."""
        conn = self._open()
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                yield conn
            except BaseException:
                conn.execute("ROLLBACK")
                raise
            else:
                conn.execute("COMMIT")

    def current_version(self) -> int:
        with self.connect() as conn:
            exists = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='schema_migrations'"
            ).fetchone()
            if not exists:
                return 0
            row = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
            return int(row[0] or 0)

    def initialize(self) -> list[int]:
        """Apply pending migrations. Returns the versions applied in this call."""
        applied: list[int] = []
        with self.connect() as conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS schema_migrations (
                       version     INTEGER PRIMARY KEY,
                       description TEXT NOT NULL,
                       applied_at  TEXT NOT NULL
                   )"""
            )
            current = int(
                conn.execute("SELECT COALESCE(MAX(version), 0) FROM schema_migrations").fetchone()[0]
            )
            if current > self.latest_version:
                raise DatabaseError(
                    f"database schema v{current} is newer than this build supports "
                    f"(v{self.latest_version})",
                    user_message="This database was created by a newer version of Unstuck.",
                )
            for migration in self._migrations:
                if migration.version <= current:
                    continue
                try:
                    # The script opens a transaction that stays open, so the DDL and its
                    # version record commit (or roll back) together.
                    conn.executescript(f"BEGIN;\n{migration.sql}")
                    conn.execute(
                        "INSERT INTO schema_migrations (version, description, applied_at) "
                        "VALUES (?, ?, ?)",
                        (migration.version, migration.description, utc_now().isoformat()),
                    )
                    conn.execute("COMMIT")
                except sqlite3.Error as exc:
                    if conn.in_transaction:
                        conn.execute("ROLLBACK")
                    raise DatabaseError(
                        f"migration v{migration.version} ({migration.description}) failed: {exc}"
                    ) from exc
                applied.append(migration.version)
                logger.info(
                    "Applied database migration",
                    extra={"context": {"version": migration.version, "desc": migration.description}},
                )
        return applied

    def table_names(self) -> set[str]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        return {r["name"] for r in rows}
