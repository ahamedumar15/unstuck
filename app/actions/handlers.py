"""Preview (dry run) and execution functions for every registered action.

Previews change nothing. Executions re-check their targets (identity, protection, paths)
immediately before acting, never escalate privileges, and never force-end a process unless
the user approved a separate forced-end preview after a graceful close failed.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.actions.models import ActionPreview, ActionStatus, ExecutionResult, ProcessIdentity
from app.actions.params import CleanTempParams, EndProcessParams, NoParams, ProcessParams
from app.actions.platform import AccessDeniedError, SystemOps
from app.actions.process_safety import check_identity, check_process
from app.core.models import EvidenceSnapshot, RiskLevel, utc_now
from app.i18n import t

GRACEFUL_WAIT_S = 15.0
FORCE_WAIT_S = 5.0
GB = 1024**3


@dataclass(slots=True)
class ActionContext:
    ops: SystemOps
    lang: str = "en"
    evidence: Callable[[], EvidenceSnapshot | None] = lambda: None


@dataclass(slots=True)
class PreviewParts:
    title: str
    what_will_happen: list[str]
    affected: list[str]
    expected_benefit: str
    consequences: list[str]
    target: dict[str, Any]
    recovery: str
    blocked: list[tuple[str, dict[str, Any]]] = field(default_factory=list)  # (i18n key, params)
    estimated_bytes: int | None = None
    estimated_items: int | None = None
    risk: RiskLevel | None = None  # override the definition's default (e.g. forced end → HIGH)
    reversible: bool | None = None


def _result(ctx: ActionContext, preview: ActionPreview, status: ActionStatus, key: str, *,
            details: dict[str, Any] | None = None, errors: list[str] | None = None, follow_up: str | None = None,
            started: datetime | None = None, **params: Any) -> ExecutionResult:
    message = t(key, ctx.lang, **params)
    if ctx.ops.simulated:
        message += " " + t("result.simulated", ctx.lang)
    return ExecutionResult(
        action_id=preview.action_id, status=status, message=message, details=details or {},
        errors=errors or [], recovery=preview.recovery, simulated=ctx.ops.simulated, follow_up=follow_up,
        started_at=started or utc_now(), finished_at=utc_now(),
    )


# ---------------------------------------------------------------------------------------------- processes
def _process_target(ctx: ActionContext, p: ProcessParams) -> tuple[ProcessIdentity | None, list[tuple[str, dict]]]:
    identity = ctx.ops.identity(p.pid)
    if identity is None:
        return None, [("block.not_running", {"name": p.name})]
    if identity.name.lower() != p.name.lower():
        return identity, [("block.name_mismatch", {"pid": p.pid, "name": p.name, "actual": identity.name})]
    verdict = check_identity(identity, ctx.ops)
    return identity, [(key, {"name": p.name}) for key in verdict.reason_keys]


def display_name(ctx: ActionContext, p: ProcessParams) -> str:
    """How the target is named to the user: "python.exe (leaky.py)" when the measurements know which
    script an interpreter runs. Identity checks always use the real PID, name and start time."""
    ev = ctx.evidence()
    if ev is not None:
        for proc in (*ev.top_cpu_processes, *ev.top_memory_processes, *ev.memory_growth):
            if proc.pid == p.pid and proc.name.lower() == p.name.lower() and proc.detail:
                return proc.label
    return p.name


def _memory_text(ctx: ActionContext, pid: int) -> tuple[float | None, str]:
    mb = ctx.ops.process_memory_mb(pid)
    return mb, (f"{mb:.0f}" if mb is not None else "?")


def _target_dict(identity: ProcessIdentity | None, p: ProcessParams) -> dict[str, Any]:
    return {"pid": p.pid, "name": p.name, "create_time": round(identity.create_time, 3) if identity else None}


def _identity_from(preview: ActionPreview) -> ProcessIdentity:
    target = preview.target
    return ProcessIdentity(pid=target["pid"], name=target["name"], create_time=target["create_time"] or 0.0)


def preview_close_app(ctx: ActionContext, p: ProcessParams) -> PreviewParts:
    lang, name = ctx.lang, display_name(ctx, p)
    identity, blocked = _process_target(ctx, p)
    if identity is not None and not blocked and ctx.ops.window_count(p.pid) == 0:
        blocked.append(("block.no_window", {"name": name}))
    mb, mb_text = _memory_text(ctx, p.pid)
    return PreviewParts(
        title=t("action.close_app.title", lang, name=name),
        what_will_happen=[t("action.close_app.what1", lang, name=name),
                          t("action.close_app.what2", lang, seconds=int(GRACEFUL_WAIT_S)),
                          t("action.close_app.what3", lang, name=name)],
        affected=[t("ui.affected_process", lang, name=name, pid=p.pid)],
        expected_benefit=t("action.close_app.benefit", lang, mb=mb_text),
        consequences=[t("action.close_app.cons1", lang, name=name), t("action.close_app.cons2", lang)],
        target=_target_dict(identity, p), recovery=t("action.close_app.recovery", lang, name=name),
        blocked=blocked, estimated_bytes=int(mb * 1024**2) if mb else None,
    )


def execute_close_app(ctx: ActionContext, p: ProcessParams, preview: ActionPreview) -> ExecutionResult:
    started = utc_now()
    identity = _identity_from(preview)
    verdict = check_process(identity, ctx.ops)  # revalidate PID + name + start time + protection
    if not verdict.allowed:
        return _result(ctx, preview, ActionStatus.BLOCKED, verdict.reason_keys[0], name=display_name(ctx, p), pid=p.pid,
                       actual="?", started=started)
    asked = ctx.ops.request_close(p.pid)
    if asked == 0:
        return _result(ctx, preview, ActionStatus.NEEDS_USER, "result.no_window", name=display_name(ctx, p), started=started)
    if ctx.ops.wait_for_exit(identity, GRACEFUL_WAIT_S):
        return _result(ctx, preview, ActionStatus.SUCCEEDED, "result.closed", name=display_name(ctx, p), started=started,
                       details={"windows_asked": asked})
    # Never force automatically: the app may be showing a "save changes?" prompt.
    return _result(ctx, preview, ActionStatus.NEEDS_USER, "result.not_closed", name=display_name(ctx, p),
                   seconds=int(GRACEFUL_WAIT_S), details={"windows_asked": asked}, started=started)


def _growth_for(ctx: ActionContext, p: ProcessParams):  # noqa: ANN202
    ev = ctx.evidence()
    if ev is None:
        return None
    return next((g for g in ev.memory_growth if g.pid == p.pid and g.name.lower() == p.name.lower()), None)


def preview_end_process(ctx: ActionContext, p: EndProcessParams) -> PreviewParts:
    lang, name = ctx.lang, display_name(ctx, p)
    identity, blocked = _process_target(ctx, p)
    growth = _growth_for(ctx, p)
    if identity is not None and growth is None:
        blocked.append(("block.not_leaking", {"name": name}))
    mb, mb_text = _memory_text(ctx, p.pid)
    rate = f"{growth.rate_mb_per_min:.0f}" if growth else "?"
    target = {**_target_dict(identity, p), "force": p.force}
    if p.force:
        return PreviewParts(
            title=t("action.end_leaking_process.force_title", lang, name=name),
            what_will_happen=[t("action.end_leaking_process.force_what1", lang, name=name),
                              t("action.end_leaking_process.force_what2", lang)],
            affected=[t("ui.affected_process", lang, name=name, pid=p.pid)],
            expected_benefit=t("action.end_leaking_process.benefit", lang, mb=mb_text, name=name, rate=rate),
            consequences=[t("action.end_leaking_process.force_cons1", lang, name=name),
                          t("action.close_app.cons2", lang)],
            target=target, recovery=t("action.end_leaking_process.recovery", lang, name=name),
            blocked=blocked, estimated_bytes=int(mb * 1024**2) if mb else None,
            risk=RiskLevel.HIGH, reversible=False,
        )
    no_window = identity is not None and ctx.ops.window_count(p.pid) == 0
    what = [t("action.end_leaking_process.what1", lang, name=name),
            t("action.close_app.what2", lang, seconds=int(GRACEFUL_WAIT_S)),
            t("action.end_leaking_process.what3", lang, name=name)]
    if no_window:
        what[0] = t("action.end_leaking_process.what1_no_window", lang, name=name)
    return PreviewParts(
        title=t("action.end_leaking_process.title", lang, name=name), what_will_happen=what,
        affected=[t("ui.affected_process", lang, name=name, pid=p.pid)],
        expected_benefit=t("action.end_leaking_process.benefit", lang, mb=mb_text, name=name, rate=rate),
        consequences=[t("action.close_app.cons1", lang, name=name), t("action.close_app.cons2", lang)],
        target=target, recovery=t("action.end_leaking_process.recovery", lang, name=name),
        blocked=blocked, estimated_bytes=int(mb * 1024**2) if mb else None,
    )


def execute_end_process(ctx: ActionContext, p: EndProcessParams, preview: ActionPreview) -> ExecutionResult:
    started = utc_now()
    identity = _identity_from(preview)
    verdict = check_process(identity, ctx.ops)
    if not verdict.allowed:
        return _result(ctx, preview, ActionStatus.BLOCKED, verdict.reason_keys[0], name=display_name(ctx, p), pid=p.pid,
                       actual="?", started=started)
    if p.force:
        try:
            ctx.ops.terminate(identity)
        except AccessDeniedError:
            return _result(ctx, preview, ActionStatus.FAILED, "result.access_denied", started=started)
        except ProcessLookupError:
            return _result(ctx, preview, ActionStatus.BLOCKED, "result.changed", started=started)
        if ctx.ops.wait_for_exit(identity, FORCE_WAIT_S):
            return _result(ctx, preview, ActionStatus.SUCCEEDED, "result.ended", name=display_name(ctx, p), started=started)
        return _result(ctx, preview, ActionStatus.FAILED, "result.end_failed", name=display_name(ctx, p), started=started)

    asked = ctx.ops.request_close(p.pid)
    if asked == 0:
        return _result(ctx, preview, ActionStatus.NEEDS_USER, "result.no_window_force_offer", name=display_name(ctx, p),
                       follow_up="force_end", started=started)
    if ctx.ops.wait_for_exit(identity, GRACEFUL_WAIT_S):
        return _result(ctx, preview, ActionStatus.SUCCEEDED, "result.closed", name=display_name(ctx, p), started=started)
    return _result(ctx, preview, ActionStatus.NEEDS_USER, "result.not_closed_force_offer", name=display_name(ctx, p),
                   seconds=int(GRACEFUL_WAIT_S), follow_up="force_end", started=started)


# ---------------------------------------------------------------------------------------------- temp files
def preview_clean_temp(ctx: ActionContext, p: CleanTempParams) -> PreviewParts:
    lang = ctx.lang
    roots = ctx.ops.approved_temp_roots()
    blocked: list[tuple[str, dict]] = []
    if not roots:
        blocked.append(("block.no_temp_root", {}))
        stats = None
    else:
        stats = ctx.ops.scan_temp(p.older_than_days)
        if stats.files == 0:
            blocked.append(("block.nothing_to_clean", {}))
    files = stats.files if stats else 0
    gb = round((stats.bytes if stats else 0) / GB, 2)
    skipped = (stats.skipped_links + stats.skipped_readonly + stats.skipped_recent) if stats else 0
    return PreviewParts(
        title=t("action.clean_temp_files.title", lang),
        what_will_happen=[t("action.clean_temp_files.what1", lang, count=files, days=p.older_than_days),
                          t("action.clean_temp_files.what2", lang, skipped=skipped),
                          t("action.clean_temp_files.what3", lang)],
        affected=[str(r) for r in roots],
        expected_benefit=t("action.clean_temp_files.benefit" if not stats or stats.complete
                           else "action.clean_temp_files.benefit_partial", lang, gb=gb),
        consequences=[t("action.clean_temp_files.cons1", lang), t("action.clean_temp_files.cons2", lang)],
        target={"roots": [str(r) for r in roots], "older_than_days": p.older_than_days},
        recovery=t("action.clean_temp_files.recovery", lang), blocked=blocked,
        estimated_bytes=stats.bytes if stats else 0, estimated_items=files,
    )


def execute_clean_temp(ctx: ActionContext, p: CleanTempParams, preview: ActionPreview) -> ExecutionResult:
    started = utc_now()
    roots = [str(r) for r in ctx.ops.approved_temp_roots()]
    if roots != preview.target["roots"]:
        return _result(ctx, preview, ActionStatus.BLOCKED, "result.changed", started=started)
    stats = ctx.ops.clean_temp(p.older_than_days)
    skipped = stats.skipped_locked + stats.skipped_readonly + stats.skipped_recent + stats.skipped_links
    status = ActionStatus.SUCCEEDED if not stats.errors else ActionStatus.PARTIAL
    if stats.files == 0 and stats.errors:
        status = ActionStatus.FAILED
    return _result(ctx, preview, status, "result.temp_cleaned", files=stats.files,
                   gb=round(stats.bytes / GB, 2), skipped=skipped, details=stats.as_dict(),
                   errors=stats.errors[:10], started=started)


# ---------------------------------------------------------------------------------------------- recycle bin
def preview_empty_recycle_bin(ctx: ActionContext, p: NoParams) -> PreviewParts:
    lang = ctx.lang
    info = ctx.ops.recycle_bin_info()
    blocked: list[tuple[str, dict]] = []
    items, size = info if info else (0, 0)
    if info is None:
        blocked.append(("block.recycle_unavailable", {}))
    elif items == 0:
        blocked.append(("block.recycle_empty", {}))
    gb = round(size / GB, 2)
    return PreviewParts(
        title=t("action.empty_recycle_bin.title", lang),
        what_will_happen=[t("action.empty_recycle_bin.what1", lang, items=items, gb=gb),
                          t("action.empty_recycle_bin.what2", lang)],
        affected=[t("action.empty_recycle_bin.affected", lang, items=items, gb=gb)],
        expected_benefit=t("action.empty_recycle_bin.benefit", lang, gb=gb),
        consequences=[t("action.empty_recycle_bin.cons1", lang), t("action.empty_recycle_bin.cons2", lang)],
        # Count AND size are part of the approval: anything deleted after preview needs re-approval.
        target={"items": items, "bytes": size}, recovery=t("action.empty_recycle_bin.recovery", lang),
        blocked=blocked, estimated_bytes=size, estimated_items=items,
    )


def execute_empty_recycle_bin(ctx: ActionContext, p: NoParams, preview: ActionPreview) -> ExecutionResult:
    started = utc_now()
    try:
        ctx.ops.empty_recycle_bin()
    except OSError as exc:
        return _result(ctx, preview, ActionStatus.FAILED, "result.failed", error=str(exc), errors=[str(exc)],
                       started=started)
    return _result(ctx, preview, ActionStatus.SUCCEEDED, "result.recycle_emptied",
                   items=preview.target["items"], gb=round(preview.target["bytes"] / GB, 2), started=started,
                   details={"items": preview.target["items"], "bytes": preview.target["bytes"]})


# ---------------------------------------------------------------------------------------------- DNS
def preview_flush_dns(ctx: ActionContext, p: NoParams) -> PreviewParts:
    lang = ctx.lang
    return PreviewParts(
        title=t("action.flush_dns.title", lang),
        what_will_happen=[t("action.flush_dns.what1", lang), t("action.flush_dns.what2", lang)],
        affected=[t("action.flush_dns.affected", lang)],
        expected_benefit=t("action.flush_dns.benefit", lang),
        consequences=[t("action.flush_dns.cons1", lang)],
        target={"dns_cache": "user"}, recovery=t("action.flush_dns.recovery", lang),
    )


def execute_flush_dns(ctx: ActionContext, p: NoParams, preview: ActionPreview) -> ExecutionResult:
    started = utc_now()
    try:
        ctx.ops.flush_dns()
    except OSError as exc:
        return _result(ctx, preview, ActionStatus.FAILED, "result.failed", error=str(exc), errors=[str(exc)],
                       started=started)
    return _result(ctx, preview, ActionStatus.SUCCEEDED, "result.dns_flushed", started=started)


# ---------------------------------------------------------------------------------------------- ticket
def preview_ticket(ctx: ActionContext, p: NoParams) -> PreviewParts:
    lang = ctx.lang
    return PreviewParts(
        title=t("action.create_it_ticket.title", lang),
        what_will_happen=[t("action.create_it_ticket.what1", lang), t("action.create_it_ticket.what2", lang)],
        affected=[t("action.create_it_ticket.affected", lang)],
        expected_benefit=t("action.create_it_ticket.benefit", lang),
        consequences=[t("action.create_it_ticket.cons1", lang)],
        target={}, recovery=t("action.create_it_ticket.recovery", lang),
        blocked=[("block.ticket_next_phase", {})],
    )


def execute_ticket(ctx: ActionContext, p: NoParams, preview: ActionPreview) -> ExecutionResult:
    return _result(ctx, preview, ActionStatus.NOT_AVAILABLE, "block.ticket_next_phase")
