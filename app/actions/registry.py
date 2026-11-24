"""The fixed registry of actions. Nothing outside ``REGISTRY`` can ever be previewed or run.

Neither the rules nor an AI model can invent an action: an action ID must be a registry key,
its parameters must validate against the action's strict model, and execution only happens
through ``ActionExecutor`` with a matching, unexpired, single-use human approval.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING

from pydantic import BaseModel, ValidationError

from app.actions.params import CleanTempParams, EndProcessParams, NoParams, ProcessParams
from app.actions.process_safety import RESERVED_PIDS, is_protected_name
from app.core.models import RiskLevel
from app.diagnosis.schema import IssueCategory, ParamValue

if TYPE_CHECKING:
    from app.actions.handlers import ActionContext, PreviewParts
    from app.actions.models import ActionPreview, ExecutionResult


class ActionId(StrEnum):
    CLOSE_APP = "close_app"
    END_LEAKING_PROCESS = "end_leaking_process"
    CLEAN_TEMP_FILES = "clean_temp_files"
    EMPTY_RECYCLE_BIN = "empty_recycle_bin"
    FLUSH_DNS = "flush_dns"
    CREATE_IT_TICKET = "create_it_ticket"


@dataclass(frozen=True, slots=True)
class ActionDefinition:
    id: ActionId
    categories: frozenset[IssueCategory]
    risk: RiskLevel
    reversible: bool
    changes_system: bool
    executable: bool
    params_model: type[BaseModel]
    preconditions: tuple[str, ...]  # documented checks performed by the preview/validator
    verification: tuple[str, ...]  # what the verification engine must measure afterwards
    preview: Callable[[ActionContext, BaseModel], PreviewParts]
    execute: Callable[[ActionContext, BaseModel, ActionPreview], ExecutionResult]

    @property
    def display_name_key(self) -> str:
        return f"action.{self.id.value}.title"

    @property
    def description_key(self) -> str:
        return f"action.{self.id.value}.description"

    @property
    def recovery_key(self) -> str:
        return f"action.{self.id.value}.recovery"


def _build() -> dict[ActionId, ActionDefinition]:
    from app.actions import handlers as h

    proc_checks = ("process still running with the previewed PID, name and start time",
                   "not a Windows, security or antivirus process", "not a Windows service",
                   "owned by the current user", "not Unstuck itself")
    return {
        ActionId.CLOSE_APP: ActionDefinition(
            ActionId.CLOSE_APP, frozenset({IssueCategory.HIGH_MEMORY, IssueCategory.HIGH_CPU}),
            RiskLevel.MEDIUM, reversible=True, changes_system=True, executable=True, params_model=ProcessParams,
            preconditions=(*proc_checks, "has a window that can receive a normal close request"),
            verification=("process_exited", "memory_released", "cpu_reduced"),
            preview=h.preview_close_app, execute=h.execute_close_app,
        ),
        ActionId.END_LEAKING_PROCESS: ActionDefinition(
            ActionId.END_LEAKING_PROCESS, frozenset({IssueCategory.HIGH_MEMORY}),
            RiskLevel.MEDIUM, reversible=True, changes_system=True, executable=True, params_model=EndProcessParams,
            preconditions=(*proc_checks, "currently shows steady memory growth",
                           "forced end only after a graceful close failed and the user approved it"),
            verification=("process_exited", "memory_released"),
            preview=h.preview_end_process, execute=h.execute_end_process,
        ),
        ActionId.CLEAN_TEMP_FILES: ActionDefinition(
            ActionId.CLEAN_TEMP_FILES, frozenset({IssueCategory.LOW_DISK}),
            RiskLevel.LOW, reversible=False, changes_system=True, executable=True, params_model=CleanTempParams,
            preconditions=("only the current user's temp folder", "paths resolved and contained",
                           "no links/junctions/reparse points", "only old, writable regular files",
                           "locked files skipped", "never directories"),
            verification=("disk_free_increased",),
            preview=h.preview_clean_temp, execute=h.execute_clean_temp,
        ),
        ActionId.EMPTY_RECYCLE_BIN: ActionDefinition(
            ActionId.EMPTY_RECYCLE_BIN, frozenset({IssueCategory.LOW_DISK}),
            RiskLevel.MEDIUM, reversible=False, changes_system=True, executable=True, params_model=NoParams,
            preconditions=("Recycle Bin not empty", "item count and size disclosed and unchanged since approval"),
            verification=("disk_free_increased",),
            preview=h.preview_empty_recycle_bin, execute=h.execute_empty_recycle_bin,
        ),
        ActionId.FLUSH_DNS: ActionDefinition(
            ActionId.FLUSH_DNS, frozenset({IssueCategory.NETWORK}),
            RiskLevel.LOW, reversible=True, changes_system=True, executable=True, params_model=NoParams,
            preconditions=("user-level Windows API; no administrator rights",),
            verification=("dns_resolves", "network_state"),
            preview=h.preview_flush_dns, execute=h.execute_flush_dns,
        ),
        ActionId.CREATE_IT_TICKET: ActionDefinition(
            ActionId.CREATE_IT_TICKET, frozenset(IssueCategory),
            RiskLevel.LOW, reversible=True, changes_system=False, executable=False, params_model=NoParams,
            preconditions=("drafted locally; never sent without review",),
            verification=(),
            preview=h.preview_ticket, execute=h.execute_ticket,
        ),
    }


_REGISTRY: dict[ActionId, ActionDefinition] | None = None


def registry() -> dict[ActionId, ActionDefinition]:
    global _REGISTRY
    if _REGISTRY is None:
        _REGISTRY = _build()
    return _REGISTRY


def get_definition(action_id: str) -> ActionDefinition | None:
    try:
        return registry()[ActionId(action_id)]
    except ValueError:
        return None


def is_protected_process(name: str | None, pid: int | None = None, own_pids: frozenset[int] = frozenset()) -> bool:
    """Static check used while *diagnosing* (live checks happen again in preview/execution)."""
    if pid is not None and (pid in RESERVED_PIDS or pid in own_pids):
        return True
    return is_protected_name(name)


def is_eligible(action_id: str | None, category: IssueCategory, params: dict[str, ParamValue]) -> bool:
    """May this action be *recommended* for this diagnosis category with these parameters?"""
    if action_id is None:
        return True
    definition = get_definition(action_id)
    if definition is None or category not in definition.categories:
        return False
    try:
        validated = definition.params_model.model_validate(params)
    except ValidationError:
        return False
    if isinstance(validated, ProcessParams) and is_protected_process(validated.name, validated.pid):
        return False
    return True
