"""Repositories: the only place SQL for domain tables is written.

Phase 0 provides the audit log. Repositories for sessions, fixes, tickets and
metrics are added in the phases that produce that data.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from typing import Any

from app.core.models import AuditActor, AuditLogEntry, utc_now
from app.database.db import Database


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
