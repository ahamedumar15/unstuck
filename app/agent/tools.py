"""The investigation agent's tools: Gemini function declarations and the read-only executors.

Every result is a small JSON-able dict with numbers rounded to one decimal. Results never contain a
PID, a path, a host name or a user name. Process and startup-app names go through the session's
``SubjectAliaser`` ("application A") unless the user allowed sharing names; the same aliaser is used
for every tool so an alias means the same app throughout the conversation.

``ToolBox.run`` may block (rule samples, the temp-folder scan, PowerShell probes): it is always
called from a worker thread, never the UI thread.

CPU shares: ``ProcessInfo.cpu_percent`` already is the share of total machine CPU (0-100, like Task
Manager), and the CPU rule compares that same field with ``CPU_CLOSE_PROCESS``; it is reported as
``cpu_percent_of_total`` unchanged (rounded). Memory share of RAM is ``memory_mb / (total_gb * 1024)``,
the normalisation the memory rule uses for ``MEM_CLOSE_SHARE``.
"""

from __future__ import annotations

import logging
import math
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal

from app.agent import probes
from app.ai.sanitize import SubjectAliaser
from app.core.models import DiskUsage, EvidenceSnapshot, MemoryReading, ProcessInfo, utc_now
from app.diagnosis.schema import Diagnosis, IssueCategory, RuleFinding
from app.i18n import t

logger = logging.getLogger(__name__)

TOOL_NAMES: tuple[str, ...] = (
    "get_health_summary", "get_metric_history", "get_top_processes", "get_disk_details", "check_network",
    "get_startup_apps", "get_recent_updates", "get_uptime", "run_rules", "propose_fix", "ask_user", "finish",
)
READ_ONLY_TOOLS: tuple[str, ...] = TOOL_NAMES[:9]

METRICS = ("cpu", "memory")
_METRIC_KEYS = {"cpu": "cpu_percent", "memory": "memory_percent"}
SECONDS_MIN, SECONDS_MAX, SECONDS_DEFAULT = 30, 600, 300
LIMIT_MIN, LIMIT_MAX, LIMIT_DEFAULT = 1, 8, 5
DAYS_MIN, DAYS_MAX, DAYS_DEFAULT = 1, 30, 14
QUESTION_MAX = 300
# Declared maxLength of finish's factor / explanation: the limits enforced for English (the lowest).
FACTOR_MAX, EXPLANATION_MAX = 300, 1200
RECENT_NETWORK_CHECKS = 5
NETWORK_LOOKBACK_S = 600

_DRIVE_RE = re.compile(r"^([A-Za-z]:)[\\/]?$")
_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")
_FAILED = "the measurement could not be read"
_SORT_KEYS: dict[str, Callable[[ProcessInfo], float]] = {
    "cpu": lambda p: p.cpu_percent,
    "memory": lambda p: p.memory_mb,
}


def step_key(name: str) -> str:
    """Catalog key of the step-list line shown while the agent runs ``name``."""
    return f"agent.step.{name}"


# ---- declarations --------------------------------------------------------------------------------
def _obj(properties: dict[str, dict] | None = None, required: list[str] | None = None) -> dict:
    schema: dict[str, Any] = {"type": "object", "properties": properties or {}}
    if required:
        schema["required"] = required
    return schema


def _str(description: str, **extra: Any) -> dict:
    return {"type": "string", "description": description, **extra}


def _strings(description: str) -> dict:
    return {"type": "array", "description": description, "items": {"type": "string"}}


def declarations(*, interactive: bool) -> list[dict]:
    """Function declarations for Gemini (name, description, JSON-schema parameters), in ``TOOL_NAMES``
    order. ``ask_user`` is left out when nobody can answer (background investigation)."""
    decls = [
        {"name": "get_health_summary",
         "description": "Latest readings: CPU %, memory % and GB available, each drive's free GB and %, "
                        "network state.",
         "parameters": _obj()},
        {"name": "get_metric_history",
         "description": "Statistics of CPU or memory use over the last N seconds: mean, max, p90, sample "
                        "count, seconds covered.",
         "parameters": _obj({
             "metric": _str("Which metric.", enum=list(METRICS)),
             "seconds": {"type": "integer", "description": "How far back to look, in seconds.",
                         "minimum": SECONDS_MIN, "maximum": SECONDS_MAX},
         }, ["metric", "seconds"])},
        {"name": "get_top_processes",
         "description": "The busiest apps: name, CPU % of total CPU, memory MB, memory % of RAM, memory "
                        "growth MB/min when a steady rise was seen. Names may be aliases like "
                        "'application A'; use them as given.",
         "parameters": _obj({
             "sort_by": _str("Order by CPU or memory.", enum=list(METRICS)),
             "limit": {"type": "integer", "description": "How many apps.", "minimum": LIMIT_MIN,
                       "maximum": LIMIT_MAX},
         }, ["sort_by", "limit"])},
        {"name": "get_disk_details",
         "description": "Each drive's free and total GB, reclaimable old temp files (GB) and the Recycle "
                        "Bin's size.",
         "parameters": _obj()},
        {"name": "check_network",
         "description": "Latest internet connectivity checks: state, latency ms, failed connection "
                        "attempts %.",
         "parameters": _obj()},
        {"name": "get_startup_apps",
         "description": "Names of apps that start with Windows (names only, may be aliases).",
         "parameters": _obj()},
        {"name": "get_recent_updates",
         "description": "Windows updates installed in the last N days: KB id and install date.",
         "parameters": _obj({
             "days": {"type": "integer", "description": "How many days back.", "minimum": DAYS_MIN,
                      "maximum": DAYS_MAX},
         }, ["days"])},
        {"name": "get_uptime",
         "description": "Hours since the laptop last started.",
         "parameters": _obj()},
        {"name": "run_rules",
         "description": "Unstuck's built-in rule diagnosis: categories found, main category, likely factor, "
                        "recommended action, confidence. Fixes and the final category must match a category "
                        "found here.",
         "parameters": _obj()},
        {"name": "propose_fix",
         "description": "Propose one safe fix for the user to approve (it is never run without approval). "
                        "Allowed only for a category run_rules found; a process target must come from "
                        "get_top_processes and be heavy enough.",
         "parameters": _obj({
             "action_id": _str("The fix's action id, e.g. close_app, end_leaking_process, clean_temp_files."),
             "target": _str("App name exactly as get_top_processes returned it, or \"\" when the fix has "
                            "no app."),
             "reason": _str("One sentence: why this fix, based on the results."),
             "evidence_ids": _strings("Ids of the tool results that support it, e.g. [\"t2\"]."),
         }, ["action_id", "target", "reason", "evidence_ids"])},
        {"name": "ask_user",
         "description": "Ask the user one short question when the measurements cannot decide. Ends this "
                        "turn; their reply continues the investigation.",
         "parameters": _obj({
             "question": _str("The question, in the user's language.", maxLength=QUESTION_MAX),
         }, ["question"])},
        {"name": "finish",
         "description": "End the investigation with the diagnosis. Text in the user's language; *_en fields "
                        "in English (required for Sinhala/Tamil). Only use numbers that appear in tool "
                        "results; never claim certainty.",
         "parameters": _obj({
             "category": _str("Diagnosis category.", enum=[c.value for c in IssueCategory]),
             "summary": _str("Short reply to the user (1-3 sentences).", maxLength=600),
             # The English limits: in English these fields are their own English copy (validate._EN_LIMITS).
             "factor": _str("Likely contributing factor.", maxLength=FACTOR_MAX),
             "explanation": _str("What was measured and what it suggests.", maxLength=EXPLANATION_MAX),
             "summary_en": _str("summary in English.", maxLength=600),
             "factor_en": _str("factor in English.", maxLength=FACTOR_MAX),
             "explanation_en": _str("explanation in English.", maxLength=EXPLANATION_MAX),
             "evidence_ids": _strings("Ids of the tool results the diagnosis is based on."),
             "limitations": _strings("What could not be checked or proven (user's language)."),
         }, ["category", "summary", "factor", "explanation", "evidence_ids"])},
    ]
    return [d for d in decls if interactive or d["name"] != "ask_user"]


# ---- results -------------------------------------------------------------------------------------
@dataclass
class ToolResult:
    id: str
    name: str
    data: dict


def _r(value: float) -> float:
    return round(float(value), 1)


def _clamp_int(value: object, low: int, high: int, default: int) -> int:
    try:
        number = float(value)  # type: ignore[arg-type]
        if math.isnan(number):
            return default
        return int(max(low, min(high, round(number)))) if math.isfinite(number) else (high if number > 0 else low)
    except (TypeError, ValueError):
        return default


def _choice(value: object, options: tuple[str, ...], arg: str) -> tuple[str, str | None]:
    """The chosen option, plus a note for the model when ``value`` was missing or not an option."""
    text = str(value or "").strip().lower()
    if text in options:
        return text, None
    return options[0], f"unknown {arg} {str(value or '')[:20]!r}, used {options[0]}"


def _drive_name(mount: str, index: int) -> str:
    """A drive letter like ``C:``; anything else (a folder mount) becomes ``drive N``, never a path."""
    match = _DRIVE_RE.match(str(mount).strip())
    return match.group(1).upper() if match else f"drive {index + 1}"


def _drives(disks: list[DiskUsage]) -> list[dict]:
    out = []
    for i, disk in enumerate(disks):
        free = disk.available_gb
        free_pct = 0.0 if disk.total_gb <= 0 else free / disk.total_gb * 100
        out.append({"drive": _drive_name(disk.mount, i), "free_gb": _r(free), "total_gb": _r(disk.total_gb),
                    "free_percent": _r(free_pct)})
    return out


def _percentile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    index = max(0, math.ceil(q * len(ordered)) - 1)
    return ordered[index]


def _numbers(value: object, out: set[float]) -> None:
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, (int, float)):
        out.add(float(value))
    elif isinstance(value, str):
        out.update(float(n) for n in _NUMBER_RE.findall(value))
    elif isinstance(value, dict):
        for v in value.values():
            _numbers(v, out)
    elif isinstance(value, (list, tuple)):
        for v in value:
            _numbers(v, out)


def _factor_en(finding: RuleFinding | None, diagnosis: Diagnosis, alias: SubjectAliaser) -> str:
    """The rule's factor rendered in English from its key and params, with the app name aliased."""
    if finding is None or not finding.contributing_factor_key:
        key = "factor.insufficient" if diagnosis.issue_category is IssueCategory.INSUFFICIENT_DATA else "factor.none"
        return t(key, "en")
    params: dict[str, object] = {}
    for key, value in finding.factor_params.items():
        if key == "name":
            params[key] = alias(str(value))
        elif key == "mount":
            # The disk rule's system disk: C: when present, else the first disk ("drive 1" in the other tools).
            params[key] = _drive_name(str(value), 0)
        elif isinstance(value, (int, float)) and not isinstance(value, bool) and key != "pid":
            params[key] = value
        else:
            params[key] = "[hidden]"  # any other text could be a path or a host name: never sent
    return t(finding.contributing_factor_key, "en", **params)


class ToolBox:
    """Runs the read-only tools for one investigation (one conversation's turn-session)."""

    def __init__(
        self,
        engine: Any,
        store_fn: Callable[[], Any],
        aliaser: SubjectAliaser,
        rules: Callable[[], Diagnosis],
        lang: str,
        *,
        startup: Callable[[], list[str]] = probes.startup_apps,
        updates: Callable[[int], list[dict]] = probes.recent_updates,
        uptime: Callable[[], float] = probes.uptime_hours,
        now: Callable[[], datetime] = utc_now,
    ) -> None:
        self._engine = engine
        # Unstuck's own PIDs: never a fix target (the rules use the same set).
        own = getattr(engine, "_own_pids", None)
        self.own_pids: frozenset[int] = (frozenset(own) if isinstance(own, (set, frozenset)) and own
                                         else frozenset({os.getpid()}))
        self._store_fn = store_fn
        self._alias = aliaser
        self._rules = rules
        self.lang = lang
        self._startup = startup
        self._updates = updates
        self._uptime = uptime
        self._now = now
        self.results: list[ToolResult] = []
        self._next_id = 1  # result ids never repeat in a conversation, across investigations
        # alias -> the instance shown by the call that last listed it (kept for compatibility; the
        # guardrails use ``heaviest``).
        self.process_index: dict[str, ProcessInfo] = {}
        self._seen: dict[str, dict[int, ProcessInfo]] = {}  # alias -> every instance listed, by PID
        self._growing: dict[str, dict[int, float]] = {}  # alias -> instances seen growing steadily: PID -> MB/min
        self._disk_scan: tuple[Any, Any] | None = None
        self._shared_scan: Any = None  # the turn's SharedDiskScan, also used by the rules job
        self._handlers: dict[str, Callable[[dict], dict]] = {
            "get_health_summary": self._health_summary,
            "get_metric_history": self._metric_history,
            "get_top_processes": self._top_processes,
            "get_disk_details": self._disk_details,
            "check_network": self._check_network,
            "get_startup_apps": self._startup_apps,
            "get_recent_updates": self._recent_updates,
            "get_uptime": self._get_uptime,
            "run_rules": self._run_rules,
        }

    # ------------------------------------------------------------------ public
    @property
    def aliaser(self) -> SubjectAliaser:
        """The session's aliaser (``.reverse`` maps alias -> real name; local use only)."""
        return self._alias

    def known_app_names(self) -> list[str]:
        """Real app names this conversation may mention (local use only): those already aliased (startup apps
        included), and the ``.exe`` processes monitoring sees now. Used to alias the user's own words with the same
        aliases before Gemini sees them. Monitoring names without ``.exe`` ("System", "Registry", "Memory
        Compression") are Windows' own pseudo-processes, not private, and common words: they are left out here,
        and ``app.ai.sanitize`` also ignores them when a tool has already aliased one, so "my system is slow"
        reaches Gemini as written."""
        names = list(self._alias.reverse.values())
        try:
            snap = self._snapshot()
        except Exception:  # noqa: BLE001 - no measurements: the names already aliased (and *.exe) still apply
            snap = None
        if snap is not None:
            names += [p.label for p in [*snap.top_processes, *snap.top_memory_processes, *snap.memory_growth]
                      if p.name.lower().endswith(".exe")]
        return names

    def new_investigation(self) -> None:
        """Forget this investigation's readings before the next problem: results (and so the numbers and
        evidence ids the guardrails accept), listed processes and the disk scan. The aliaser is kept (an
        alias means the same app all conversation) and result ids keep counting, so they never repeat."""
        self.results = []
        self.process_index = {}
        self._seen = {}
        self._growing = {}
        self._disk_scan = None

    def use_disk_scan(self, shared: Any) -> None:
        """Measure the disk through ``shared`` (``SharedDiskScan``) for this turn: the rules job uses the same
        one, so the temp folder is scanned once per turn. Drops a scan cached by an earlier turn."""
        self._shared_scan = shared
        self._disk_scan = None

    def run(self, name: str, args: dict | None) -> ToolResult:
        """Run a read-only tool. Bad arguments are clamped; failures become ``{"error": ...}``."""
        handler = self._handlers.get(name)
        args = args if isinstance(args, dict) else {}
        if handler is None:
            data = {"error": f"unknown tool {str(name)[:40]!r}; read-only tools: {', '.join(READ_ONLY_TOOLS)}"}
        else:
            try:
                data = handler(args)
            except Exception as exc:  # noqa: BLE001 - a tool failure must never end the investigation
                logger.warning("Agent tool failed", extra={"context": {"tool": name, "error": type(exc).__name__}})
                data = {"error": _FAILED}
        result = ToolResult(id=f"t{self._next_id}", name=str(name), data=data)
        self._next_id += 1
        self.results.append(result)
        return result

    def heaviest(self, alias: str, by: Literal["cpu", "memory"]) -> ProcessInfo | None:
        """The heaviest instance (CPU share of total, or memory MB) of an app ``get_top_processes`` listed
        in this investigation; None for a name it never returned. The guardrail API for fix targets."""
        instances = self._seen.get(alias)
        if not instances:
            return None
        return max(instances.values(), key=_SORT_KEYS["cpu" if by == "cpu" else "memory"])

    def growing(self, alias: str) -> ProcessInfo | None:
        """The fastest-growing instance of an app ``get_top_processes`` listed in this investigation, or None if
        none of its instances was growing steadily. The target for ending a leak: an app's heaviest instance is
        often not the one that leaks (Edge, Chrome and Teams run many)."""
        rates = self._growing.get(alias)
        instances = self._seen.get(alias, {})
        candidates = [pid for pid in rates or () if pid in instances]
        return instances[max(candidates, key=lambda pid: rates[pid])] if candidates and rates else None

    def all_numbers(self) -> set[float]:
        """Every number in every result (values and digits inside strings), for the number check."""
        out: set[float] = set()
        for result in self.results:
            _numbers(result.data, out)
        return out

    # ------------------------------------------------------------------ helpers
    def _store(self) -> Any:
        return self._store_fn()

    def _snapshot(self) -> Any:
        store = self._store()
        return store.snapshot() if store is not None else None

    def _simulated(self) -> bool:
        ev = self._engine.current_evidence()
        if ev is not None:
            return bool(ev.is_simulated)
        store = self._store()
        return bool(getattr(store, "is_simulated", False))

    # ------------------------------------------------------------------ tools
    def _health_summary(self, args: dict) -> dict:
        snap = self._snapshot()
        if snap is None:
            return {"error": "no measurements yet"}
        memory: MemoryReading = snap.memory
        network = snap.network.state.value if snap.network is not None else "unknown"
        return {"cpu_percent": _r(snap.cpu.percent), "memory_percent": _r(memory.percent),
                "memory_available_gb": _r(memory.available_gb), "memory_total_gb": _r(memory.total_gb),
                "drives": _drives(snap.disks), "network_state": network}

    def _metric_history(self, args: dict) -> dict:
        metric, note = _choice(args.get("metric"), METRICS, "metric")
        seconds = _clamp_int(args.get("seconds"), SECONDS_MIN, SECONDS_MAX, SECONDS_DEFAULT)
        store = self._store()
        if store is None:
            return {"error": "no measurements yet"}
        points = store.timeline(_METRIC_KEYS[metric], self._now() - timedelta(seconds=seconds))
        base: dict[str, Any] = {"metric": metric, "seconds": seconds, "samples": len(points)}
        if note:
            base["note"] = note
        if not points:
            return {**base, "note": "; ".join(filter(None, [note, "no samples in this window"]))}
        values = [v for _, v in points]
        covered = (points[-1][0] - points[0][0]).total_seconds()
        return {**base, "mean": _r(sum(values) / len(values)), "max": _r(max(values)),
                "p90": _r(_percentile(values, 0.9)), "seconds_covered": _r(covered)}

    def _top_processes(self, args: dict) -> dict:
        sort_by, note = _choice(args.get("sort_by"), METRICS, "sort_by")
        limit = _clamp_int(args.get("limit"), LIMIT_MIN, LIMIT_MAX, LIMIT_DEFAULT)
        snap = self._snapshot()
        if snap is None:
            return {"error": "no measurements yet"}
        growth = {g.pid: g for g in snap.memory_growth}
        procs: dict[int, ProcessInfo] = {}
        for p in [*snap.top_processes, *snap.top_memory_processes]:
            procs.setdefault(p.pid, p)
        for g in snap.memory_growth:  # a steady grower is a candidate even outside the top lists (memory rule)
            procs.setdefault(g.pid, ProcessInfo(pid=g.pid, name=g.name, cpu_percent=0.0, memory_mb=g.current_mb,
                                                detail=g.detail))
        key = _SORT_KEYS[sort_by]
        # Processes are per PID, but several instances share one name (and one alias): one row per name,
        # showing its heaviest instance for the sort key, with the instance count (values are not summed).
        groups: dict[str, list[ProcessInfo]] = {}
        for p in procs.values():
            groups.setdefault(p.label, []).append(p)
        ranked = sorted(groups.values(), key=lambda g: key(max(g, key=key)), reverse=True)[:limit]
        total_mb = max(1.0, snap.memory.total_gb * 1024)
        rows = []
        for group in ranked:
            p = max(group, key=key)
            name = self._alias(p.label)
            seen = self._seen.setdefault(name, {})
            seen.update({q.pid: q for q in group})
            rates = {q.pid: growth[q.pid].rate_mb_per_min for q in group if q.pid in growth}
            self._growing.setdefault(name, {}).update(rates)
            self.process_index[name] = p
            row: dict[str, Any] = {"name": name, "cpu_percent_of_total": _r(p.cpu_percent),
                                   "memory_mb": _r(p.memory_mb),
                                   "memory_percent_of_ram": _r(p.memory_mb / total_mb * 100)}
            if rates:  # any instance growing, even when the row shows a heavier one that isn't
                row["memory_growth_mb_per_min"] = _r(max(rates.values()))
            if len(group) > 1:
                row["instances"] = len(group)
            rows.append(row)
        data: dict[str, Any] = {"sort_by": sort_by, "processes": rows}
        if note:
            data["note"] = note
        return data

    def _disk_details(self, args: dict) -> dict:
        ev: EvidenceSnapshot | None = self._engine.current_evidence()
        if ev is None:
            return {"error": "no measurements yet"}
        # The temp-folder scan is slow: at most once per turn. It is cached here until the next turn
        # (``use_disk_scan``) or investigation (``new_investigation``), and comes from the turn's shared scan
        # when there is one, so the rules job and this tool measure the disk only once between them.
        if self._disk_scan is None:
            if self._shared_scan is not None:
                temp_fn, recycle_fn = self._shared_scan.scanners(ev)
                self._disk_scan = (temp_fn(), recycle_fn())
            else:
                self._disk_scan = self._engine.scan_disk(ev)
        temp, recycle = self._disk_scan
        data: dict[str, Any] = {"drives": _drives(ev.disks)}
        if temp is not None:
            data.update(old_temp_files_gb=_r(temp.reclaimable_gb), old_temp_files_older_than_days=temp.older_than_days,
                        temp_scan_complete=bool(temp.complete))
        if recycle is not None:
            data.update(recycle_bin_items=int(recycle[0]), recycle_bin_gb=_r(recycle[1] / 1024**3))
        return data

    def _check_network(self, args: dict) -> dict:
        store = self._store()
        if store is None:
            return {"error": "no measurements yet"}
        now = self._now()
        reports = store.network_timeline(now - timedelta(seconds=NETWORK_LOOKBACK_S))[-RECENT_NETWORK_CHECKS:]
        snap = store.snapshot()
        latest = reports[-1] if reports else (snap.network if snap is not None else None)
        if latest is None:
            return {"state": "unknown", "recent_checks": []}

        def verdict(report: Any) -> dict:
            out: dict[str, Any] = {"state": report.state.value}
            if report.latency_ms is not None:
                out["latency_ms"] = _r(report.latency_ms)
            if report.connection_loss_percent is not None:
                out["failed_attempt_percent"] = _r(report.connection_loss_percent)
            return out

        data = verdict(latest)
        if latest.dns_ok is not None:
            data["dns_ok"] = bool(latest.dns_ok)
        if latest.reference_reachable is not None:
            data["reference_site_reachable"] = bool(latest.reference_reachable)
        data["recent_checks"] = [{**verdict(r), "seconds_ago": _r((now - r.checked_at).total_seconds())}
                                 for r in reports]
        return data

    def _startup_apps(self, args: dict) -> dict:
        if self._simulated():
            names = probes.simulated_probes(today=self._now().date())["startup_apps"]
            return {"count": len(names), "apps": [self._alias(n) for n in names], "simulated": True}
        names = self._startup()
        return {"count": len(names), "apps": [self._alias(n) for n in names]}

    def _recent_updates(self, args: dict) -> dict:
        days = _clamp_int(args.get("days"), DAYS_MIN, DAYS_MAX, DAYS_DEFAULT)
        if self._simulated():
            cutoff = (self._now().date() - timedelta(days=days)).isoformat()
            rows = [r for r in probes.simulated_probes(today=self._now().date())["recent_updates"]
                    if r["installed_on"] >= cutoff]
            return {"days": days, "count": len(rows), "updates": rows, "simulated": True}
        rows = [{"kb": str(r["kb"]), "installed_on": str(r["installed_on"])} for r in self._updates(days)]
        return {"days": days, "count": len(rows), "updates": rows}

    def _get_uptime(self, args: dict) -> dict:
        if self._simulated():
            return {"hours_since_boot": _r(probes.simulated_probes(today=self._now().date())["uptime_hours"]),
                    "simulated": True}
        return {"hours_since_boot": _r(self._uptime())}

    def _run_rules(self, args: dict) -> dict:
        diagnosis = self._rules()
        triggered = [f for f in diagnosis.findings if f.triggered]
        main = next((f for f in triggered if f.category is diagnosis.issue_category), None)
        return {
            "categories_found": list(dict.fromkeys(f.category.value for f in triggered)),
            "main_category": diagnosis.issue_category.value,
            "factor_en": _factor_en(main, diagnosis, self._alias),
            "recommended_action": diagnosis.recommended_action_id or None,
            "confidence": round(float(diagnosis.confidence), 2),
        }


__all__ = ["TOOL_NAMES", "READ_ONLY_TOOLS", "ToolBox", "ToolResult", "declarations", "step_key"]
