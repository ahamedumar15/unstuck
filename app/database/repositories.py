"""Repositories: the only place SQL for domain tables is written."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import Any

from app.core.models import (
    ActivityItem,
    AuditActor,
    AuditLogEntry,
    FixRecord,
    Ticket,
    TicketSeverity,
    VerificationVerdict,
    WeeklySummary,
    utc_now,
)
from app.database.db import Database
from app.metrics.productivity import ProductivityReport

# Keys that must never be persisted as preferences, whatever the caller passes.
_FORBIDDEN_PREFERENCE_KEYS = frozenset({"gemini_api_key"})


def _dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def week_start(moment: datetime) -> datetime:
    """Monday 00:00 of the week containing ``moment`` (in moment's timezone)."""
    day = moment.replace(hour=0, minute=0, second=0, microsecond=0)
    return day - timedelta(days=day.weekday())


class AuditLogRepository:
    """Append-only audit trail. Every user-visible action must be recorded here."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def append(
        self,
        event_type: str,
        message: str,
        *,
        actor: AuditActor = AuditActor.SYSTEM,
        details: dict[str, Any] | None = None,
        session_id: str | None = None,
    ) -> AuditLogEntry:
        if not event_type.strip():
            raise ValueError("event_type must not be empty")
        created_at = utc_now()
        details = details or {}
        with self._db.connect() as conn:
            cursor = conn.execute(
                """INSERT INTO audit_logs (created_at, actor, event_type, message, details_json, session_id)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    created_at.isoformat(),
                    actor.value,
                    event_type,
                    message,
                    json.dumps(details, default=str, ensure_ascii=False),
                    session_id,
                ),
            )
            new_id = int(cursor.lastrowid or 0)
        return AuditLogEntry(
            id=new_id,
            created_at=created_at,
            actor=actor,
            event_type=event_type,
            message=message,
            details=details,
            session_id=session_id,
        )

    def list_recent(self, limit: int = 100) -> list[AuditLogEntry]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?", (max(1, limit),)
            ).fetchall()
        return [self._to_entry(r) for r in rows]

    @staticmethod
    def _to_entry(row: sqlite3.Row) -> AuditLogEntry:
        return AuditLogEntry(
            id=row["id"],
            created_at=datetime.fromisoformat(row["created_at"]),
            actor=AuditActor(row["actor"]),
            event_type=row["event_type"],
            message=row["message"],
            details=json.loads(row["details_json"] or "{}"),
            session_id=row["session_id"],
        )


class PreferencesRepository:
    """Key/value store for non-secret user preferences (JSON-encoded values)."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def get_all(self) -> dict[str, Any]:
        with self._db.connect() as conn:
            rows = conn.execute("SELECT key, value_json FROM user_preferences").fetchall()
        return {r["key"]: json.loads(r["value_json"]) for r in rows}

    def set_many(self, values: Mapping[str, Any]) -> None:
        forbidden = _FORBIDDEN_PREFERENCE_KEYS & set(values)
        if forbidden:
            raise ValueError(f"refusing to store secret preference(s): {sorted(forbidden)}")
        now = utc_now().isoformat()
        with self._db.transaction() as conn:
            conn.executemany(
                """INSERT INTO user_preferences (key, value_json, updated_at) VALUES (?, ?, ?)
                   ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json,
                                                  updated_at = excluded.updated_at""",
                [(k, json.dumps(v, default=str), now) for k, v in values.items()],
            )


class DiagnosticSessionRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def create(
        self,
        session_id: str,
        problem_text: str,
        *,
        language: str = "en",
        input_mode: str = "text",
        started_at: datetime | None = None,
    ) -> None:
        with self._db.connect() as conn:
            conn.execute(
                """INSERT INTO diagnostic_sessions (id, started_at, problem_text, language, input_mode)
                   VALUES (?, ?, ?, ?, ?)""",
                (session_id, (started_at or utc_now()).isoformat(), problem_text, language, input_mode),
            )

    def finish(
        self,
        session_id: str,
        *,
        status: str,
        diagnosis_summary: str | None = None,
        ended_at: datetime | None = None,
    ) -> None:
        diagnosis = json.dumps({"summary": diagnosis_summary}) if diagnosis_summary else None
        with self._db.connect() as conn:
            conn.execute(
                """UPDATE diagnostic_sessions
                   SET ended_at = ?, status = ?, diagnosis_json = COALESCE(?, diagnosis_json)
                   WHERE id = ?""",
                ((ended_at or utc_now()).isoformat(), status, diagnosis, session_id),
            )

    def save_diagnosis(self, session_id: str, diagnosis: dict[str, Any], evidence: list[dict[str, Any]],
                       *, status: str = "diagnosed") -> None:
        """Store the structured diagnosis (must include a ``summary`` key) and its evidence."""
        with self._db.connect() as conn:
            conn.execute(
                """UPDATE diagnostic_sessions
                   SET ended_at = ?, status = ?, ai_provider = ?, diagnosis_json = ?, evidence_json = ?
                   WHERE id = ?""",
                (utc_now().isoformat(), status, diagnosis.get("source"),
                 json.dumps(diagnosis, default=str, ensure_ascii=False),
                 json.dumps(evidence, default=str, ensure_ascii=False), session_id),
            )

    def get_diagnosis(self, session_id: str) -> dict[str, Any] | None:
        with self._db.connect() as conn:
            row = conn.execute("SELECT diagnosis_json FROM diagnostic_sessions WHERE id = ?", (session_id,)).fetchone()
        return json.loads(row["diagnosis_json"]) if row and row["diagnosis_json"] else None

    def recent_activity(self, limit: int = 5) -> list[ActivityItem]:
        with self._db.connect() as conn:
            rows = conn.execute(
                """SELECT s.started_at, s.problem_text, s.status, s.diagnosis_json,
                          (SELECT f.verdict FROM fix_history f WHERE f.session_id = s.id
                           ORDER BY f.id DESC LIMIT 1) AS verdict
                   FROM diagnostic_sessions s ORDER BY s.started_at DESC LIMIT ?""",
                (max(1, limit),),
            ).fetchall()
        items: list[ActivityItem] = []
        for r in rows:
            summary = (json.loads(r["diagnosis_json"]) or {}).get("summary") if r["diagnosis_json"] else None
            items.append(
                ActivityItem(
                    occurred_at=datetime.fromisoformat(r["started_at"]),
                    title=r["problem_text"],
                    detail=summary or f"Session {r['status']}",
                    verdict=VerificationVerdict(r["verdict"]) if r["verdict"] else None,
                )
            )
        return items


class FixHistoryRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def add(
        self,
        *,
        session_id: str | None,
        action_id: str,
        action_title: str,
        preview_text: str,
        approved: bool,
        decided_at: datetime | None = None,
        executed_at: datetime | None = None,
        result_status: str | None = None,
        result_detail: str | None = None,
        verdict: VerificationVerdict = VerificationVerdict.NOT_RUN,
        params: Mapping[str, Any] | None = None,
    ) -> int:
        with self._db.connect() as conn:
            cursor = conn.execute(
                """INSERT INTO fix_history (session_id, action_id, action_title, action_params_json,
                       preview_text, approved, decided_at, executed_at, result_status, result_detail, verdict)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    session_id,
                    action_id,
                    action_title,
                    json.dumps(dict(params or {})),
                    preview_text,
                    int(approved),
                    (decided_at or utc_now()).isoformat(),
                    executed_at.isoformat() if executed_at else None,
                    result_status,
                    result_detail,
                    verdict.value,
                ),
            )
            return int(cursor.lastrowid or 0)

    def record_verification(self, fix_id: int, *, verdict: VerificationVerdict, before_json: str,
                            after_json: str | None, verification_json: str, verified_at: datetime) -> None:
        """Store the before/after measurements and the verdict with the fix they verify."""
        with self._db.connect() as conn:
            conn.execute(
                """UPDATE fix_history SET verdict = ?, before_metrics_json = ?, after_metrics_json = ?,
                       verification_json = ?, verified_at = ? WHERE id = ?""",
                (verdict.value, before_json, after_json, verification_json, verified_at.isoformat(), fix_id),
            )

    def get_verification(self, fix_id: int) -> dict[str, Any] | None:
        with self._db.connect() as conn:
            row = conn.execute("SELECT verification_json FROM fix_history WHERE id = ?", (fix_id,)).fetchone()
        return json.loads(row["verification_json"]) if row and row["verification_json"] else None

    def list_recent(self, limit: int = 200) -> list[FixRecord]:
        with self._db.connect() as conn:
            rows = conn.execute(
                """SELECT f.id, f.session_id, f.action_id, f.action_title, f.approved, f.decided_at,
                          f.verdict, f.verified_at, f.verification_json, s.started_at, s.ended_at, s.problem_text,
                          s.diagnosis_json
                   FROM fix_history f LEFT JOIN diagnostic_sessions s ON s.id = f.session_id
                   ORDER BY f.id DESC LIMIT ?""",
                (max(1, limit),),
            ).fetchall()
        records: list[FixRecord] = []
        for r in rows:
            started = _dt(r["started_at"]) or _dt(r["decided_at"]) or utc_now()
            ended = _dt(r["verified_at"]) or _dt(r["ended_at"])  # verified: time to the verdict
            diagnosis = (json.loads(r["diagnosis_json"]) or {}).get("summary") if r["diagnosis_json"] else None
            records.append(
                FixRecord(
                    id=r["id"],
                    session_id=r["session_id"],
                    started_at=started,
                    problem=r["problem_text"] or "—",
                    diagnosis=diagnosis or "—",
                    action=r["action_title"] or r["action_id"],
                    approved=bool(r["approved"]),
                    verdict=VerificationVerdict(r["verdict"] or VerificationVerdict.NOT_RUN),
                    duration_seconds=(ended - started).total_seconds() if ended else None,
                    verdict_detail=(json.loads(r["verification_json"]).get("explanation")
                                    if r["verification_json"] else None),
                )
            )
        return records

    def weekly_summary(self, now: datetime | None = None) -> WeeklySummary:
        start = week_start((now or utc_now()))
        with self._db.connect() as conn:
            row = conn.execute(
                """SELECT
                       SUM(CASE WHEN executed_at IS NOT NULL THEN 1 ELSE 0 END) AS applied,
                       SUM(CASE WHEN verdict IN ('improved', 'resolved') THEN 1 ELSE 0 END) AS resolved
                   FROM fix_history WHERE decided_at >= ?""",
                (start.isoformat(),),
            ).fetchone()
            # Time saved only from verified, improved fixes measured against a manual baseline.
            saving = conn.execute(
                """SELECT COUNT(*) AS runs, SUM(baseline_seconds - seconds_to_verdict) AS saved
                   FROM productivity_runs
                   WHERE verified_at >= ? AND verdict = 'improved' AND baseline_seconds IS NOT NULL""",
                (start.isoformat(),),
            ).fetchone()
        runs = int(saving["runs"] or 0)
        return WeeklySummary(
            week_start=start,
            issues_resolved=int(row["resolved"] or 0),
            fixes_applied=int(row["applied"] or 0),
            # None unless measured: no baseline or no verified improvement -> nothing is claimed.
            minutes_saved=(float(saving["saved"]) / 60.0) if runs else None,
            minutes_saved_runs=runs,
        )


class ProductivityRepository:
    """Measured time-to-verdict per verified fix (real data only)."""

    def __init__(self, db: Database) -> None:
        self._db = db

    def add(self, report: ProductivityReport) -> int:
        if report.simulated:
            raise ValueError("demo measurements must never be persisted")
        with self._db.connect() as conn:
            cursor = conn.execute(
                """INSERT INTO productivity_runs (session_id, fix_id, started_at, verified_at, seconds_to_verdict,
                       interactions, approved_actions, verdict, category, baseline_seconds, baseline_interactions)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (report.session_id, report.fix_id, report.started_at.isoformat(), report.verified_at.isoformat(),
                 report.seconds_to_verdict, report.interactions, report.approved_actions, report.verdict.value,
                 report.category, report.baseline_seconds, report.baseline_interactions),
            )
            return int(cursor.lastrowid or 0)

    def list_recent(self, limit: int = 100) -> list[ProductivityReport]:
        with self._db.connect() as conn:
            rows = conn.execute("SELECT * FROM productivity_runs ORDER BY id DESC LIMIT ?",
                                (max(1, limit),)).fetchall()
        return [
            ProductivityReport(
                started_at=datetime.fromisoformat(r["started_at"]),
                verified_at=datetime.fromisoformat(r["verified_at"]),
                seconds_to_verdict=r["seconds_to_verdict"], interactions=r["interactions"],
                approved_actions=r["approved_actions"], verdict=VerificationVerdict(r["verdict"]),
                category=r["category"], session_id=r["session_id"], fix_id=r["fix_id"],
                baseline_seconds=r["baseline_seconds"], baseline_interactions=r["baseline_interactions"],
            )
            for r in rows
        ]


class TicketRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    def add(self, ticket: Ticket) -> None:
        if ticket.is_demo:
            raise ValueError("demo tickets must never be persisted")
        with self._db.connect() as conn:
            conn.execute(
                """INSERT INTO tickets (id, session_id, created_at, title, severity, status, summary,
                                        body_markdown)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    ticket.id,
                    ticket.session_id,
                    ticket.created_at.isoformat(),
                    ticket.title,
                    ticket.severity.value,
                    ticket.status,
                    ticket.summary,
                    ticket.body_markdown,
                ),
            )

    def list_recent(self, limit: int = 200) -> list[Ticket]:
        with self._db.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM tickets ORDER BY created_at DESC LIMIT ?", (max(1, limit),)
            ).fetchall()
        return [
            Ticket(
                id=r["id"],
                session_id=r["session_id"],
                created_at=datetime.fromisoformat(r["created_at"]),
                title=r["title"],
                severity=TicketSeverity(r["severity"]),
                status=r["status"],
                summary=r["summary"],
                body_markdown=r["body_markdown"],
            )
            for r in rows
        ]
