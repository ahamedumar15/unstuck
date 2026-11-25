"""Productivity dashboard metrics, computed only from events recorded in the local database.

Every metric carries the method used to compute it. Nothing is estimated without a measured
input: time saved needs a verified improvement AND a manually measured baseline; values that
can't be measured are shown as unavailable, never filled in. Demo sessions are never stored,
so they never appear here.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from pydantic import BaseModel, ConfigDict

from app.core.models import utc_now
from app.database.db import Database
from app.database.repositories import week_start


class Metric(BaseModel):
    model_config = ConfigDict(frozen=True)

    key: str
    label: str
    value: float | None  # None = cannot be measured yet
    display: str
    method: str  # how it was calculated (shown as a tooltip / footnote)


class Dashboard(BaseModel):
    model_config = ConfigDict(frozen=True)

    since: datetime | None
    employee: list[Metric]
    it: list[Metric]
    week: list[Metric]


def _fmt_minutes(seconds: float) -> str:
    seconds = round(seconds)
    m, s = divmod(abs(seconds), 60)
    sign = "−" if seconds < 0 else ""
    return f"{sign}{m} min {s} s" if m else f"{sign}{s} s"


def _metric(key: str, label: str, value: float | None, display: str | None, method: str) -> Metric:
    return Metric(key=key, label=label, value=value, display=display if value is not None else "—", method=method)


def compute(db: Database, since: datetime | None = None, now: datetime | None = None) -> Dashboard:
    """All metrics for the period starting at ``since`` (None = all time)."""
    lo = since.astimezone(UTC).isoformat() if since else ""  # timestamps are stored in UTC
    with db.connect() as conn:
        def one(sql: str, *args):  # noqa: ANN002, ANN202
            return conn.execute(sql, args).fetchone()

        diagnosed = one("SELECT COUNT(*) FROM diagnostic_sessions WHERE diagnosis_json IS NOT NULL AND started_at >= ?",
                        lo)[0]
        approved = one("SELECT COUNT(*) FROM fix_history WHERE approved = 1 AND decided_at >= ?", lo)[0]
        verified = one("""SELECT COUNT(*) AS n, SUM(CASE WHEN verdict IN ('improved','resolved') THEN 1 ELSE 0 END) AS ok
                          FROM fix_history WHERE verdict IN ('improved','resolved','unresolved','inconclusive','no_change',
                          'worse') AND decided_at >= ?""", lo)
        runs = one("SELECT COUNT(*) AS n, AVG(seconds_to_verdict) AS t, AVG(interactions) AS steps "
                   "FROM productivity_runs WHERE verified_at >= ?", lo)
        saved = one("""SELECT COUNT(*) AS n, SUM(baseline_seconds - seconds_to_verdict) AS s FROM productivity_runs
                       WHERE verified_at >= ? AND verdict = 'improved' AND baseline_seconds IS NOT NULL""", lo)
        improved_runs = one("SELECT COUNT(*) FROM productivity_runs WHERE verified_at >= ? AND verdict = 'improved'",
                            lo)[0]
        tickets = one("""SELECT COUNT(*) AS n, AVG(CAST(fields_populated AS REAL) / fields_total) AS fields,
                                SUM(triage_answered) AS triage, SUM(triage_total) AS triage_total
                         FROM tickets WHERE created_at >= ?""", lo)
        # Unresolved: sessions whose latest verified fix did not improve, or that ended in a ticket
        # without any improved fix.
        unresolved = one("""
            SELECT COUNT(*) FROM (
                SELECT f.session_id FROM fix_history f
                WHERE f.session_id IS NOT NULL AND f.decided_at >= ? AND f.verdict IN ('unresolved','inconclusive')
                  AND f.id = (SELECT MAX(g.id) FROM fix_history g WHERE g.session_id = f.session_id
                              AND g.verdict NOT IN ('not_run'))
                UNION
                SELECT t.session_id FROM tickets t
                WHERE t.session_id IS NOT NULL AND t.created_at >= ?
                  AND NOT EXISTS (SELECT 1 FROM fix_history h WHERE h.session_id = t.session_id
                                  AND h.verdict IN ('improved','resolved'))
            )""", lo, lo)[0]

    n_verified, n_improved = int(verified["n"] or 0), int(verified["ok"] or 0)
    n_runs, n_saved = int(runs["n"] or 0), int(saved["n"] or 0)
    n_tickets = int(tickets["n"] or 0)
    employee = [
        _metric("diagnosed", "Issues diagnosed", diagnosed, str(diagnosed),
                "Saved diagnostic sessions with a diagnosis (demo sessions are never saved)."),
        _metric("approved", "Fixes approved", approved, str(approved),
                "APPROVE FIX decisions recorded in fix history."),
        _metric("improved", "Fixes verified as improved", n_improved,
                f"{n_improved} of {n_verified} verified" if n_verified else "0",
                "Verification verdicts of Improved, from before/after measurements (not from 'the fix ran')."),
        _metric("avg_time", "Average time to verified result", runs["t"] if n_runs else None,
                _fmt_minutes(runs["t"] or 0),
                f"Mean of {n_runs} measured runs: from the user's first message to the verification verdict."),
        _metric("steps", "Steps taken (average)", runs["steps"] if n_runs else None, f"{(runs['steps'] or 0):.1f}",
                "Mean interactions per verified run: messages sent and fix-card buttons pressed."),
        _metric("saved", "Estimated minutes saved", (saved["s"] / 60) if n_saved else None,
                f"{(saved['s'] or 0) / 60:.1f} min" + (f" ({n_saved} of {improved_runs} improved fixes)" if n_saved
                                                      else ""),
                "Sum over verified IMPROVED fixes of (manual baseline − measured time to verified result). "
                "Uses the baseline in effect when each fix was verified (team survey median for the issue "
                "category, else team-wide median, else your personal baseline). Improved fixes without a "
                "baseline are not counted. Can be negative."),
    ]
    it = [
        _metric("tickets", "Tickets generated", n_tickets, str(n_tickets),
                "Tickets drafted from saved diagnostic sessions (local drafts; none are submitted by Unstuck)."),
        _metric("fields", "Evidence fields populated", (tickets["fields"] * 100) if n_tickets and tickets["fields"]
                is not None else None, f"{(tickets['fields'] or 0) * 100:.0f}% average",
                "Share of the 12 required ticket fields (description, category, factor, evidence, actions, "
                "approvals, execution, verification, limitations, next steps, ID, date) that had data."),
        _metric("triage", "Triage questions potentially avoided", tickets["triage"] if n_tickets else None,
                f"{int(tickets['triage'] or 0)} of {int(tickets['triage_total'] or 0)}",
                "Standard first-line questions (what, when, CPU, memory, disk, network, which app, what was tried, "
                "did it help) already answered by each ticket's recorded data. 'Potentially': IT may still ask."),
        _metric("unresolved", "Issues unresolved", unresolved, str(unresolved),
                "Sessions whose latest verified fix was Unresolved or Inconclusive, or that ended in a ticket "
                "without an improved fix."),
    ]
    week = weekly(db, now)
    return Dashboard(since=since, employee=employee, it=it, week=week)


def weekly(db: Database, now: datetime | None = None) -> list[Metric]:
    """This week's counter (Monday 00:00 local time onwards), persisted to weekly_metrics."""
    now = now or utc_now()
    start = week_start(now.astimezone())  # Monday 00:00 in the user's local time…
    lo = start.astimezone(UTC).isoformat()  # …compared with UTC timestamps
    with db.connect() as conn:
        saved = conn.execute("""SELECT COUNT(*) AS n, SUM(baseline_seconds - seconds_to_verdict) AS s
                                FROM productivity_runs WHERE verified_at >= ? AND verdict = 'improved'
                                AND baseline_seconds IS NOT NULL""", (lo,)).fetchone()
        improved = conn.execute("SELECT COUNT(*) FROM fix_history WHERE verdict IN ('improved','resolved') "
                                "AND decided_at >= ?", (lo,)).fetchone()[0]
        applied = conn.execute("SELECT COUNT(*) FROM fix_history WHERE executed_at IS NOT NULL AND decided_at >= ?",
                               (lo,)).fetchone()[0]
        sessions = conn.execute("SELECT COUNT(*) FROM diagnostic_sessions WHERE started_at >= ?", (lo,)).fetchone()[0]
        tickets = conn.execute("SELECT COUNT(*) FROM tickets WHERE created_at >= ?", (lo,)).fetchone()[0]
        n_saved = int(saved["n"] or 0)
        minutes = (saved["s"] / 60) if n_saved else None
        conn.execute(
            """INSERT INTO weekly_metrics (week_start, sessions_count, fixes_applied, fixes_resolved, tickets_created,
                   minutes_saved, minutes_saved_runs, improved_fixes, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(week_start) DO UPDATE SET sessions_count = excluded.sessions_count,
                   fixes_applied = excluded.fixes_applied, fixes_resolved = excluded.fixes_resolved,
                   tickets_created = excluded.tickets_created, minutes_saved = excluded.minutes_saved,
                   minutes_saved_runs = excluded.minutes_saved_runs, improved_fixes = excluded.improved_fixes,
                   updated_at = excluded.updated_at""",
            (start.date().isoformat(), sessions, applied, improved, tickets, minutes, n_saved, improved,
             utc_now().isoformat()),
        )
    return [
        _metric("week_saved", "Minutes saved this week", minutes, f"{(minutes or 0):.1f}",
                f"Verified improvements this week compared with the manual baseline ({n_saved} with a baseline)."),
        _metric("week_improved", "Improved fixes this week", improved, str(improved),
                "Fixes whose before/after verification showed improvement."),
        _metric("week_tickets", "Tickets generated this week", tickets, str(tickets),
                "Tickets drafted this week (local drafts only)."),
    ]


def period_start(period: str, now: datetime | None = None) -> datetime | None:
    now = (now or utc_now()).astimezone()
    return {"week": week_start(now), "30d": now - timedelta(days=30), "all": None}[period]
