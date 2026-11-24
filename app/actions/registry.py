"""The fixed registry of actions Unstuck may ever recommend.

Neither the rules nor an AI model can invent an action: a recommendation is valid only if
its ID is in ``ACTIONS`` and ``is_eligible`` accepts its parameters. Execution (with
approval, safety validation and verification) is implemented in the actions phase.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from app.core.models import FixRecommendation, RiskLevel
from app.diagnosis.schema import IssueCategory, ParamValue
from app.i18n import t


class ActionId(StrEnum):
    CLOSE_APP = "close_app"
    CLEAN_TEMP_FILES = "clean_temp_files"
    FLUSH_DNS = "flush_dns"
    CREATE_IT_TICKET = "create_it_ticket"


@dataclass(frozen=True, slots=True)
class ActionSpec:
    id: ActionId
    categories: frozenset[IssueCategory]
    risk: RiskLevel
    reversible: bool
    changes_system: bool
    required_params: tuple[str, ...] = ()


ACTIONS: dict[ActionId, ActionSpec] = {
    ActionId.CLOSE_APP: ActionSpec(
        ActionId.CLOSE_APP, frozenset({IssueCategory.HIGH_MEMORY, IssueCategory.HIGH_CPU}),
        RiskLevel.MEDIUM, reversible=True, changes_system=True, required_params=("pid", "name"),
    ),
    ActionId.CLEAN_TEMP_FILES: ActionSpec(
        ActionId.CLEAN_TEMP_FILES, frozenset({IssueCategory.LOW_DISK}),
        RiskLevel.LOW, reversible=False, changes_system=True, required_params=("days", "gb"),
    ),
    ActionId.FLUSH_DNS: ActionSpec(
        ActionId.FLUSH_DNS, frozenset({IssueCategory.NETWORK}),
        RiskLevel.LOW, reversible=True, changes_system=True,
    ),
    ActionId.CREATE_IT_TICKET: ActionSpec(
        ActionId.CREATE_IT_TICKET, frozenset(IssueCategory),
        RiskLevel.LOW, reversible=True, changes_system=False,
    ),
}

# Processes Unstuck must never close: Windows components, security software, the shell,
# and Unstuck itself. Compared case-insensitively.
PROTECTED_PROCESS_NAMES: frozenset[str] = frozenset(
    n.lower()
    for n in (
        "System", "Registry", "Secure System", "MemCompression", "Memory Compression", "Idle",
        "smss.exe", "csrss.exe", "wininit.exe", "winlogon.exe", "services.exe", "lsass.exe", "lsaiso.exe",
        "svchost.exe", "dwm.exe", "explorer.exe", "sihost.exe", "fontdrvhost.exe", "ctfmon.exe",
        "spoolsv.exe", "audiodg.exe", "taskhostw.exe", "RuntimeBroker.exe", "conhost.exe", "dllhost.exe",
        "SearchIndexer.exe", "SearchHost.exe", "StartMenuExperienceHost.exe", "ShellExperienceHost.exe",
        "TextInputHost.exe", "WmiPrvSE.exe", "wlanext.exe", "SecurityHealthService.exe",
        "SecurityHealthSystray.exe", "MsMpEng.exe", "NisSrv.exe", "MpDefenderCoreService.exe",
        "smartscreen.exe", "SgrmBroker.exe", "WUDFHost.exe", "LsaIso.exe", "System Idle Process",
        "python.exe", "pythonw.exe", "Unstuck.exe",
    )
)


def is_protected_process(name: str | None, pid: int | None = None, own_pids: frozenset[int] = frozenset()) -> bool:
    if pid is not None and (pid <= 4 or pid in own_pids):
        return True
    return not name or name.strip().lower() in PROTECTED_PROCESS_NAMES


def is_eligible(action_id: str | None, category: IssueCategory, params: dict[str, ParamValue]) -> bool:
    """Is this action allowed for this diagnosis category with these parameters?"""
    if action_id is None:
        return True
    try:
        spec = ACTIONS[ActionId(action_id)]
    except ValueError:
        return False  # not in the registry: never allowed
    if category not in spec.categories:
        return False
    if any(p not in params for p in spec.required_params):
        return False
    if spec.id is ActionId.CLOSE_APP:
        pid = params.get("pid")
        if not isinstance(pid, int) or is_protected_process(str(params.get("name")), pid):
            return False
    return True


def recommendation(action_id: str, params: dict[str, ParamValue], lang: str = "en") -> FixRecommendation:
    """Localized, user-facing preview of a registry action."""
    spec = ACTIONS[ActionId(action_id)]
    p = {k: v for k, v in params.items()}
    key = f"action.{spec.id.value}"
    return FixRecommendation(
        action_id=spec.id.value,
        title=t(f"{key}.title", lang, **p),
        summary=t(f"{key}.summary", lang, **p),
        will_do=[t(f"{key}.do1", lang, **p), t(f"{key}.do2", lang, **p)],
        will_not_do=[t(f"{key}.dont1", lang, **p), t(f"{key}.dont2", lang, **p)],
        risk=spec.risk,
        reversible=spec.reversible,
    )
