"""Dry-run previews. A preview never changes anything; it is what the user approves."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from typing import Any

from pydantic import ValidationError

from app.actions.handlers import ActionContext
from app.actions.models import ActionPreview, fingerprint
from app.actions.platform import SystemOps
from app.actions.registry import get_definition
from app.core.models import EvidenceSnapshot, RiskLevel, utc_now
from app.i18n import t

OpsProvider = Callable[[bool], SystemOps]  # simulated? → ops


class ActionPreviewer:
    def __init__(self, ops: OpsProvider, evidence: Callable[[], EvidenceSnapshot | None] = lambda: None) -> None:
        self._ops = ops
        self._evidence = evidence

    def build(self, action_id: str, params: dict[str, Any], *, why: str = "", session_id: str | None = None,
              lang: str = "en", simulated: bool = False, category: str | None = None) -> ActionPreview:
        definition = get_definition(action_id)
        now = utc_now()
        if definition is None:
            return self._refused(action_id, params, "block.unknown_action", {}, why, session_id, lang, simulated)
        try:
            validated = definition.params_model.model_validate(params)
        except ValidationError as exc:
            detail = "; ".join(f"{'.'.join(map(str, e['loc'])) or 'params'}: {e['msg']}" for e in exc.errors())
            return self._refused(action_id, params, "block.invalid_params", {"detail": detail[:300]}, why,
                                 session_id, lang, simulated)

        ctx = ActionContext(ops=self._ops(simulated), lang=lang, evidence=self._evidence)
        parts = definition.preview(ctx, validated)
        canonical = validated.model_dump()
        return ActionPreview(
            preview_id=str(uuid.uuid4()), action_id=definition.id.value, params=canonical,
            title=parts.title, why=why, what_will_happen=parts.what_will_happen, affected=parts.affected,
            expected_benefit=parts.expected_benefit, consequences=parts.consequences,
            risk=parts.risk or definition.risk,
            reversible=definition.reversible if parts.reversible is None else parts.reversible,
            recovery=parts.recovery, verification=list(definition.verification), target=parts.target,
            estimated_bytes=parts.estimated_bytes, estimated_items=parts.estimated_items,
            blocked_reasons=[t(key, lang, **{"name": "", "pid": "", "actual": "", "detail": "", **kw})
                             for key, kw in parts.blocked],
            blocked_codes=[key for key, _ in parts.blocked],
            executable=definition.executable, simulated=simulated, session_id=session_id, language=lang,
            category=category, created_at=now, fingerprint=fingerprint(definition.id.value, canonical, parts.target, simulated),
        )

    @staticmethod
    def _refused(action_id: str, params: dict, key: str, kw: dict, why: str, session_id: str | None,
                 lang: str, simulated: bool) -> ActionPreview:
        safe_params = {k: str(v)[:100] for k, v in params.items()} if isinstance(params, dict) else {}
        return ActionPreview(
            preview_id=str(uuid.uuid4()), action_id=str(action_id)[:60], params=safe_params,
            title=t("block.title", lang), why=why, what_will_happen=[], affected=[], expected_benefit="",
            consequences=[], risk=RiskLevel.HIGH, reversible=False, recovery="", verification=[], target={},
            blocked_reasons=[t(key, lang, **kw)], blocked_codes=[key], executable=False, simulated=simulated,
            session_id=session_id, language=lang, created_at=utc_now(),
            fingerprint=fingerprint(str(action_id), safe_params, {}, simulated),
        )
