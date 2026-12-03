"""The diagnostic pipeline.

    user input → intent → evidence → rules → structured diagnosis → safe action   (diagnose)
                                          ↘ optional AI explanation (validated)      (refine)

``diagnose()`` is deterministic and works fully offline. ``refine()`` asks the configured AI
providers (Gemini, then Ollama) to explain the findings in the user's language; any provider
failure or invalid answer falls back to the rule-based diagnosis. Severity, confidence,
evidence and eligible actions always come from the rules.
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from collections.abc import Callable, Iterable
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.actions.registry import ActionId, is_eligible
from app.ai.base import AIAssessment, AIProvider, AIProviderError, AIValidationError, validate_assessment
from app.ai.context import build_request, measured_app_names
from app.config import AIProvider as ProviderChoice
from app.config import Settings
from app.core.models import CollectionError, EvidenceKind, EvidenceSnapshot
from app.diagnosis.confidence import no_issue_confidence
from app.diagnosis.intent import classify
from app.diagnosis.rules import TEMP_WORTH_CLEANING_GB, RuleContext, run_rules, system_disk
from app.diagnosis.schema import (
    PROBLEM_CATEGORIES,
    SEVERITY_RANK,
    Diagnosis,
    DiagnosisSource,
    EvidenceFact,
    IssueCategory,
    ParamValue,
    RuleFinding,
    Severity,
)
from app.actions.platform import SystemOps
from app.diagnosis.temp_scan import TempScanResult
from app.i18n import t

logger = logging.getLogger(__name__)

MIN_SAMPLING_S = 10.0
EVIDENCE_WAIT_S = 12.0
SHORT_SAMPLING_S = 20.0
INTENT_WEIGHT = 1.0
TEMP_ESTIMATE_BUDGET_S = 3.0  # diagnosis only needs a lower-bound estimate; the preview counts fully

EvidenceProvider = Callable[[], EvidenceSnapshot | None]
ProvidersFactory = Callable[[Settings], list[AIProvider]]


def default_providers(settings: Settings) -> list[AIProvider]:
    """Providers to try, in order, according to the user's choice and availability."""
    from app.ai.gemini import GeminiProvider
    from app.ai.ollama import OllamaProvider

    choice = settings.ai_provider
    providers: list[AIProvider] = []
    if choice in (ProviderChoice.AUTO, ProviderChoice.GEMINI) and settings.gemini_available:
        providers.append(GeminiProvider(settings))
    if choice in (ProviderChoice.AUTO, ProviderChoice.OLLAMA) and settings.ollama_available:
        providers.append(OllamaProvider(settings))
    return providers


class DiagnosticEngine:
    def __init__(
        self,
        evidence: EvidenceProvider,
        settings: Callable[[], Settings],
        *,
        ops: Callable[[bool], SystemOps] | None = None,
        temp_scanner: Callable[[], TempScanResult | None] | None = None,
        recycle_bin: Callable[[], tuple[int, int] | None] | None = None,
        providers: ProvidersFactory = default_providers,
        own_pids: frozenset[int] = frozenset({os.getpid()}),
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._evidence = evidence
        self._settings = settings
        self._ops = ops
        self._temp_scanner = temp_scanner
        self._recycle_bin = recycle_bin
        self._providers = providers
        self._own_pids = own_pids
        self._sleep = sleep
        self._clock = clock
        self.min_sampling_s = MIN_SAMPLING_S
        self.evidence_wait_s = EVIDENCE_WAIT_S

    def ai_provider_names(self, *, cloud: bool = True) -> list[str]:
        """Names of the AI providers ``refine`` would try (empty → rules only); ``cloud=False``: local ones only."""
        try:
            return [p.name for p in self._providers(self._settings()) if cloud or not getattr(p, "is_cloud", True)]
        except AIProviderError:
            return []

    # ------------------------------------------------------------------ evidence
    def collect_evidence(self, min_sampling_s: float = MIN_SAMPLING_S,
                         wait_s: float = EVIDENCE_WAIT_S) -> EvidenceSnapshot | None:
        """Wait (on the calling worker thread) until at least ``min_sampling_s`` of data exists."""
        deadline = self._clock() + wait_s
        ev = self._evidence()
        while ev is not None and ev.sampling_duration_s < min_sampling_s and self._clock() < deadline:
            self._sleep(0.5)
            ev = self._evidence()
        return ev

    def current_evidence(self) -> EvidenceSnapshot | None:
        """The latest evidence, without waiting for more samples (None until something was measured)."""
        return self._evidence()

    def scan_disk(self, ev: EvidenceSnapshot) -> tuple[TempScanResult | None, tuple[int, int] | None]:
        """Reclaimable old temp files and the Recycle Bin's (items, bytes), measured as the rules do."""
        temp, recycle = self._scanners(ev)
        return temp(), recycle()

    # ------------------------------------------------------------------ rules
    def diagnose(self, problem: str, lang: str = "en", *, disk_scan: SharedDiskScan | None = None) -> Diagnosis:
        """The rules' diagnosis. ``disk_scan`` shares the temp-folder and Recycle Bin measurements with the
        agent's ``get_disk_details`` in the same turn (each is taken at most once between them)."""
        intents = classify(problem)
        ev = self.collect_evidence(self.min_sampling_s, self.evidence_wait_s)
        if ev is None:
            return Diagnosis(
                issue_category=IssueCategory.INSUFFICIENT_DATA, severity=Severity.NONE,
                likely_contributing_factor=t("factor.insufficient", lang), confidence=0.0,
                explanation=t("explain.insufficient", lang), limitations=[t("lim.no_monitoring", lang)],
                language=lang, intents=intents.categories,
            )

        # scan the disk once, even for two languages
        temp, recycle = disk_scan.scanners(ev) if disk_scan is not None else self._scanners(ev)
        ctx = RuleContext(lang=lang, intents=intents, temp_scan=temp, recycle_bin=recycle,
                          own_pids=self._own_pids)
        findings = run_rules(ev, ctx)
        diagnosis = self._compose(findings, ev, intents.categories, intents.explicit, lang)
        # Local only: lets the user's words and later texts alias any measured app (see ``app_names``).
        diagnosis = diagnosis.model_copy(update={"measured_app_names": measured_app_names(ev)})
        if lang != "en":
            # English captions: the same deterministic rules on the same evidence, rendered in English
            # (no machine translation, so numbers and names are identical).
            en_ctx = RuleContext(lang="en", intents=intents, temp_scan=temp, recycle_bin=recycle,
                                 own_pids=self._own_pids)
            en = self._compose(run_rules(ev, en_ctx), ev, intents.categories, intents.explicit, "en")
            if en.issue_category is diagnosis.issue_category:
                diagnosis = diagnosis.model_copy(update={
                    "english_caption": en.explanation,
                    "english_text": {"factor": en.likely_contributing_factor, "explanation": en.explanation,
                                     "ruled_out": en.ruled_out, "limitations": en.limitations},
                })
        return diagnosis

    def _scanners(self, ev: EvidenceSnapshot):  # noqa: ANN202
        """Temp-folder and Recycle Bin measurements, each taken at most once. They come from the same
        platform the actions would use: the real laptop, or the simulator in demo mode (never mixed)."""

        def temp() -> TempScanResult | None:
            try:
                if self._temp_scanner is not None:
                    return self._temp_scanner()
                if self._ops is None:
                    return None
                stats = self._ops(ev.is_simulated).scan_temp(1, time_budget_s=TEMP_ESTIMATE_BUDGET_S)
                return TempScanResult(reclaimable_bytes=stats.bytes, files=stats.files, older_than_days=1,
                                      complete=stats.complete, simulated=ev.is_simulated)
            except (OSError, ValueError, RuntimeError):
                return None

        def recycle() -> tuple[int, int] | None:
            try:
                if self._recycle_bin is not None:
                    return self._recycle_bin()
                return self._ops(ev.is_simulated).recycle_bin_info() if self._ops is not None else None
            except (OSError, RuntimeError):
                return None

        return _once(temp), _once(recycle)

    # ------------------------------------------------------------------ instant fixes
    def instant_fixes(self, lang: str = "en") -> InstantFixes:
        """Fixes the rules recommend from the current measurements, without a user message.

        Only executable, eligible actions on triggered findings are returned (never a ticket, never an
        AI suggestion). Each still goes through dry run → explicit approval → execution → verification.
        When the disk is low, emptying a large Recycle Bin is offered as well as cleaning temp files.
        """
        ev = self.collect_evidence(self.min_sampling_s, self.evidence_wait_s)
        if ev is None:
            return InstantFixes(fixes=[], measured=False)
        temp, recycle = self._scanners(ev)
        ctx = RuleContext(lang=lang, intents=classify(""), temp_scan=temp, recycle_bin=recycle,
                          own_pids=self._own_pids)
        fixes: list[InstantFix] = []
        for finding in run_rules(ev, ctx):
            if not finding.triggered:
                continue
            actions = [(finding.recommended_action_id, dict(finding.action_params))]
            if finding.category is IssueCategory.LOW_DISK and finding.recommended_action_id != ActionId.EMPTY_RECYCLE_BIN:
                info = recycle()
                if info is not None and info[1] / 1024**3 >= TEMP_WORTH_CLEANING_GB:
                    actions.append((ActionId.EMPTY_RECYCLE_BIN.value, {}))
            for action_id, params in actions:
                if not action_id or action_id == ActionId.CREATE_IT_TICKET:
                    continue
                if not is_eligible(action_id, finding.category, params):
                    continue
                fixes.append(InstantFix(
                    category=finding.category, severity=finding.severity, action_id=str(action_id),
                    params=params, factor=finding.contributing_factor or t("factor.none", lang),
                    confidence=finding.confidence, simulated=ev.is_simulated))
        fixes.sort(key=lambda f: (-SEVERITY_RANK[f.severity], -f.confidence))
        return InstantFixes(fixes=fixes, measured=True, measured_at=ev.taken_at,
                            sampling_duration_s=ev.sampling_duration_s, simulated=ev.is_simulated)

    def _compose(self, findings: list[RuleFinding], ev: EvidenceSnapshot, intents: list[IssueCategory],
                 explicit: set[IssueCategory], lang: str) -> Diagnosis:
        triggered = [f for f in findings if f.triggered]
        limitations = _common_limitations(ev, lang)
        for f in findings:
            limitations.extend(f.limitations)
        for category in explicit:
            if category in PROBLEM_CATEGORIES and not any(f.category is category for f in triggered):
                limitations.append(t("lim.intent_mismatch", lang, topic=t(f"topic.{category.value}", lang)))

        if not triggered:
            confidence, basis = no_issue_confidence(sampling_s=ev.sampling_duration_s,
                                                    data_problems=len(ev.errors) + (ev.restricted_process_count > 0))
            limitations.append(t("lim.intermittent", lang))
            return Diagnosis(
                issue_category=IssueCategory.NO_ISSUE_DETECTED, severity=Severity.NONE,
                likely_contributing_factor=t("factor.none", lang), confidence=confidence, confidence_basis=basis,
                evidence=[_all_normal_fact(ev, lang)] + [e for f in findings for e in f.evidence],
                ruled_out=_dedupe([r for f in findings for r in f.ruled_out]),
                recommended_action_id=None, explanation=t("explain.no_issue", lang),
                limitations=_dedupe(limitations), language=lang, intents=intents, findings=findings,
                evidence_taken_at=ev.taken_at, sampling_duration_s=ev.sampling_duration_s,
                is_simulated=ev.is_simulated,
            )

        # Primary finding: severity rank + confidence, plus one severity level when it matches
        # what the user described (their words decide between comparable findings).
        primary = max(triggered, key=lambda f: (
            SEVERITY_RANK[f.severity] + f.confidence + (INTENT_WEIGHT if f.category in intents else 0.0)))
        action_id, params = primary.recommended_action_id, dict(primary.action_params)
        if not is_eligible(action_id, primary.category, params):
            action_id, params = ActionId.CREATE_IT_TICKET.value, {}
        explanation = _explanation(primary, lang, action_id, params)
        ruled_out = list(primary.ruled_out) + [r for f in findings if not f.triggered for r in f.ruled_out]
        evidence = list(primary.evidence) + [e for f in triggered if f is not primary for e in f.evidence]
        return Diagnosis(
            issue_category=primary.category, severity=primary.severity,
            likely_contributing_factor=primary.contributing_factor or t("factor.none", lang),
            confidence=primary.confidence, confidence_basis=primary.confidence_basis,
            evidence=evidence, ruled_out=_dedupe(ruled_out), recommended_action_id=action_id,
            action_params=params, explanation=explanation, limitations=_dedupe(limitations), language=lang,
            intents=intents, findings=findings, evidence_taken_at=ev.taken_at,
            sampling_duration_s=ev.sampling_duration_s, is_simulated=ev.is_simulated,
        )

    # ------------------------------------------------------------------ AI
    def refine(self, diagnosis: Diagnosis, problem: str, *, cloud: bool = True, names: Iterable[str] = (),
               fallback: str | None = None) -> Diagnosis:
        """Ask AI providers to explain the findings. Falls back to ``diagnosis`` on any failure.
        ``cloud=False`` skips cloud providers (after a Gemini agent fallback only a local model may word it).
        ``names`` / ``fallback``: see ``build_request`` (app names in ``problem``, and what a cloud provider is sent
        instead of it if they can't be aliased safely)."""
        if diagnosis.issue_category is IssueCategory.INSUFFICIENT_DATA:
            return diagnosis
        settings = self._settings()
        try:
            providers = self._providers(settings)
        except AIProviderError as exc:
            providers = []
            logger.info("AI providers unavailable", extra={"context": {"reason": str(exc)}})
        if not cloud:
            providers = [p for p in providers if not getattr(p, "is_cloud", True)]
        if not providers:
            return diagnosis
        notes: list[str] = []
        for provider in providers:
            request = build_request(diagnosis, problem, names=names, fallback=fallback,
                                    anonymize_processes=provider.is_cloud and not settings.share_process_names_with_cloud_ai)
            started = self._clock()
            try:
                assessment = validate_assessment(provider.assess(request), request)
            except (AIProviderError, AIValidationError) as exc:
                kind = "rejected" if isinstance(exc, AIValidationError) else "failed"
                notes.append(f"{provider.name} {kind}: {exc}")
                logger.warning("AI provider %s", kind, extra={"context": {"provider": provider.name,
                                                                         "reason": str(exc)[:300]}})
                continue
            logger.info("AI explanation accepted", extra={"context": {
                "provider": provider.name, "seconds": round(self._clock() - started, 1)}})
            label = provider.name
            if getattr(provider, "last_model", None):
                label = f"{provider.name} ({provider.last_model})"
            return _merge(diagnosis, _dealias(assessment, request.aliases), label, notes)
        # Every provider failed or was rejected: keep the rule-based diagnosis and say why.
        return diagnosis.model_copy(update={
            "ai_notes": diagnosis.ai_notes + notes,
            "limitations": diagnosis.limitations + [
                t("lim.ai_unavailable", diagnosis.language, reason=_short_reason(notes))],
        })


# ---- helpers --------------------------------------------------------------------------------------
def _dedupe(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


class InstantFix(BaseModel):
    """One fix the rules recommend right now (shown on the Overview)."""

    model_config = ConfigDict(frozen=True)

    category: IssueCategory
    severity: Severity
    action_id: str
    params: dict[str, ParamValue]
    factor: str  # likely contributing factor, in the user's language
    confidence: float
    simulated: bool = False


class InstantFixes(BaseModel):
    model_config = ConfigDict(frozen=True)

    fixes: list[InstantFix]
    measured: bool  # False: monitoring isn't running yet
    measured_at: datetime | None = None
    sampling_duration_s: float = 0.0
    simulated: bool = False


def _once(fn):  # noqa: ANN001, ANN202
    """Call ``fn`` at most once and reuse its result (thread-safe: a second caller waits for the first)."""
    cache: list = []
    lock = threading.Lock()

    def wrapper():  # noqa: ANN202
        with lock:
            if not cache:
                cache.append(fn())
            return cache[0]

    return wrapper


class SharedDiskScan:
    """The temp-folder and Recycle Bin measurements of one agent turn, shared by the rules job
    (``diagnose(..., disk_scan=)``) and the agent's ``get_disk_details`` on another thread: each
    measurement is taken at most once. The first caller's evidence decides real vs simulated."""

    def __init__(self, engine: DiagnosticEngine) -> None:
        self._engine = engine
        self._lock = threading.Lock()
        self._pair = None

    def scanners(self, ev: EvidenceSnapshot):  # noqa: ANN201 - the (temp, recycle) once-callables
        with self._lock:
            if self._pair is None:
                self._pair = self._engine._scanners(ev)  # noqa: SLF001
            return self._pair


def _common_limitations(ev: EvidenceSnapshot, lang: str) -> list[str]:
    out = []
    if ev.is_simulated:
        out.append(t("lim.simulated", lang))
    if ev.sampling_duration_s < SHORT_SAMPLING_S:
        out.append(t("lim.short_sampling", lang, seconds=round(ev.sampling_duration_s)))
    if ev.restricted_process_count:
        out.append(t("lim.restricted", lang, count=ev.restricted_process_count))
    if ev.errors:
        out.append(t("lim.collection_errors", lang, sources=", ".join(_error_sources(ev.errors))))
    return out


def _error_sources(errors: list[CollectionError]) -> list[str]:
    return list(dict.fromkeys(e.source for e in errors))


def _all_normal_fact(ev: EvidenceSnapshot, lang: str) -> EvidenceFact:
    disk = system_disk(ev)
    net = ev.network.state.value.replace("_", " ") if ev.network else "not checked"
    params = {"cpu": round(ev.cpu_percent_avg), "mem": round(ev.memory.percent),
              "mount": disk.mount if disk else "—", "disk": round(disk.percent) if disk else 0, "net": net}
    return EvidenceFact(id="GEN1", kind=EvidenceKind.OBSERVED, key="ev.all_normal", params=params,
                        text=t("ev.all_normal", lang, **params))


def _explanation(primary: RuleFinding, lang: str, action_id: str | None, params: dict) -> str:
    text = t("explain.problem", lang, sev=t(f"sev.{primary.severity.value}", lang),
             topic=t(f"topic.{primary.category.value}", lang), factor=primary.contributing_factor or "")
    return text + " " + _action_sentence(lang, action_id, params)


def _action_sentence(lang: str, action_id: str | None, params: dict) -> str:
    if not action_id or action_id == ActionId.CREATE_IT_TICKET.value:
        return t("explain.suggest_ticket", lang)
    return t("explain.suggest_action", lang, action=t(f"action.{action_id}.title", lang, **params))


def _short_reason(notes: list[str]) -> str:
    return "; ".join(n.split(":")[0] for n in notes)


def dealias_text(text: str, aliases: dict[str, str]) -> str:
    """Replace each alias ("application A") with the real name, longest alias first."""
    for alias in sorted(aliases, key=len, reverse=True):  # "application AB" before "application A"
        text = re.sub(rf"\b{re.escape(alias)}\b", aliases[alias], text, flags=re.IGNORECASE)
    return text


def _dealias(ai: AIAssessment, aliases: dict[str, str]) -> AIAssessment:
    """Cloud providers only saw "application A"; show the user the real app name again.
    The substitution happens on this laptop, after validation."""
    if not aliases:
        return ai

    def fix(text: str) -> str:
        return dealias_text(text, aliases)

    return ai.model_copy(update={
        "likely_contributing_factor_localized": fix(ai.likely_contributing_factor_localized),
        "explanation_localized": fix(ai.explanation_localized),
        "ruled_out_localized": [fix(x) for x in ai.ruled_out_localized],
        "limitations_localized": [fix(x) for x in ai.limitations_localized],
    })


def _merge(diagnosis: Diagnosis, ai: AIAssessment, provider: str, notes: list[str]) -> Diagnosis:
    """Combine a validated AI explanation with rule-derived facts."""
    finding = next((f for f in diagnosis.findings if f.category is ai.issue_category and f.triggered), None)
    if finding is None:  # validated "no issue detected"
        severity, confidence, basis = diagnosis.severity, diagnosis.confidence, diagnosis.confidence_basis
        evidence, params = diagnosis.evidence, {}
    else:
        severity, confidence, basis = finding.severity, finding.confidence, finding.confidence_basis
        cited = set(ai.supporting_evidence_ids)
        evidence = sorted(finding.evidence, key=lambda e: e.id not in cited) + [
            e for e in diagnosis.evidence if e.id not in {x.id for x in finding.evidence}]
        params = dict(finding.action_params)
    action = ai.recommended_action_id.strip() or None
    if action and action != (finding.recommended_action_id if finding else None):
        params = {}  # only the ticket action can differ from the rule's choice; it takes no params
    explanation = ai.explanation_localized.strip() + " " + _action_sentence(diagnosis.language, action, params)
    source = DiagnosisSource.GEMINI if provider.startswith("gemini") else DiagnosisSource.OLLAMA
    return diagnosis.model_copy(update={
        "issue_category": ai.issue_category, "severity": severity, "confidence": confidence,
        "confidence_basis": basis, "evidence": evidence,
        "likely_contributing_factor": ai.likely_contributing_factor_localized.strip(),
        "explanation": explanation, "recommended_action_id": action, "action_params": params,
        "ruled_out": _dedupe(diagnosis.ruled_out + [r.strip() for r in ai.ruled_out_localized if r.strip()]),
        "limitations": _dedupe(diagnosis.limitations + [x.strip() for x in ai.limitations_localized if x.strip()]),
        "source": source,
        "ai_notes": diagnosis.ai_notes + notes + [
            f"Explanation written by {provider}; severity, confidence, evidence and actions come from Unstuck's rules."],
    })
