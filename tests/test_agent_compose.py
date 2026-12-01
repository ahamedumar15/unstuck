"""Task 6: composing the agent's finish into the Diagnosis the chat shows (and the ticket reads)."""

from __future__ import annotations

from app.agent.compose import compose
from app.agent.loop import Finished
from app.agent.validate import FixProposal
from app.diagnosis.schema import Diagnosis, DiagnosisSource, EvidenceFact, IssueCategory, Severity
from app.core.models import EvidenceKind
from app.i18n import t
from tests.test_agent_validate import _cpu, _diagnosis, _disk, _memory

ALIASES = {"application A": "chrome.exe", "application AB": "Teams.exe"}
STEPS = ["get_health_summary", "get_top_processes", "run_rules", "propose_fix"]
LABEL = "gemini-2.5-flash"


def _finish(category: str = "high_cpu", **over: object) -> dict:
    base = {"category": category, "summary": "application A is keeping the processor busy.",
            "factor": "application A is using most of the processor",
            "explanation": "application A uses 31% of the processor, so everything feels slow.",
            "summary_en": "application A is keeping the processor busy.",
            "factor_en": "application A is using most of the processor",
            "explanation_en": "application A uses 31% of the processor, so everything feels slow.",
            "evidence_ids": [], "limitations": ["Measured for only a short time."]}
    return {**base, **over}


def _finished(finish: dict, fix: FixProposal | None = None, steps: list[str] | None = None) -> Finished:
    return Finished(finish=finish, fix=fix, steps=list(STEPS if steps is None else steps), tokens=1200)


def _rules(*findings, lang: str = "en", **update: object) -> Diagnosis:
    return _diagnosis(*findings).model_copy(update={"language": lang, **update})


CLOSE_CHROME = FixProposal("close_app", {"pid": 4242, "name": "chrome.exe"}, "heavy", "high_cpu")


def test_uses_the_accepted_fix() -> None:
    rules = _rules(_cpu(), _memory())
    d = compose(rules, _finished(_finish(), CLOSE_CHROME), model_label=LABEL, aliases=ALIASES)
    assert d.recommended_action_id == "close_app"
    assert d.action_params == {"pid": 4242, "name": "chrome.exe"}  # the real process
    assert d.source is DiagnosisSource.GEMINI_AGENT
    assert d.explanation.endswith(t("explain.suggest_action", "en", action=t("action.close_app.title", "en",
                                                                              pid=4242, name="chrome.exe")))
    assert d.agent_steps == STEPS


def test_falls_back_to_the_rules_recommendation_when_no_fix() -> None:
    rules = _rules(_cpu(), _disk())
    d = compose(rules, _finished(_finish("low_disk")), model_label=LABEL, aliases={})
    assert d.issue_category is IssueCategory.LOW_DISK
    assert d.recommended_action_id == "clean_temp_files" and d.action_params == {"older_than_days": 3}
    assert "Clean" in d.explanation or "clean" in d.explanation.lower()


def test_category_other_than_the_main_one_keeps_that_findings_numbers() -> None:
    rules = _rules(_cpu(), _disk())  # the rules' main category is CPU (high, 0.8)
    assert rules.issue_category is IssueCategory.HIGH_CPU
    d = compose(rules, _finished(_finish("low_disk")), model_label=LABEL, aliases={})
    assert d.severity is Severity.MEDIUM and d.confidence == 0.5  # the disk finding's, not the CPU's


def test_evidence_is_the_findings_own_in_rule_order() -> None:
    fact_a = EvidenceFact(id="MEM1", kind=EvidenceKind.OBSERVED, key="k", text="a")
    fact_b = EvidenceFact(id="MEM2", kind=EvidenceKind.OBSERVED, key="k", text="b")
    fact_c = EvidenceFact(id="CPU1", kind=EvidenceKind.OBSERVED, key="k", text="c")
    finding = _memory().model_copy(update={"evidence": [fact_a, fact_b]})
    rules = _rules(finding, _cpu(), evidence=[fact_a, fact_b, fact_c])
    # The agent cites tool result ids (t1, t2...), never rule fact ids: they don't reorder anything.
    d = compose(rules, _finished(_finish("high_memory", evidence_ids=["t2", "t1"])), model_label=LABEL, aliases={})
    assert [e.id for e in d.evidence] == ["MEM1", "MEM2", "CPU1"]


def test_text_is_de_aliased_longest_alias_first() -> None:
    rules = _rules(_cpu())
    finish = _finish(factor="application AB and application A compete",
                     explanation="application AB and application A are both busy.", summary="application A is busy.")
    d = compose(rules, _finished(finish), model_label=LABEL, aliases=ALIASES)
    assert d.likely_contributing_factor == "Teams.exe and chrome.exe compete"
    assert d.explanation.startswith("Teams.exe and chrome.exe are both busy.")
    assert d.agent_summary == "chrome.exe is busy."
    assert "application" not in " ".join(d.limitations + [d.explanation])


def test_sinhala_keeps_english_copy_for_tickets() -> None:
    rules = _rules(_cpu(), lang="si", english_text={"factor": "f", "explanation": "e", "ruled_out": ["r"],
                                                    "limitations": ["l"]})
    finish = _finish(summary="application A සැකසුම්කරු කාර්යබහුලයි.", factor="application A වැඩිපුර භාවිත කරයි",
                     explanation="application A සැකසුම්කරුව 31% භාවිත කරයි.",
                     summary_en="application A is busy.", factor_en="application A is heavy",
                     explanation_en="application A uses 31% of the processor.")
    d = compose(rules, _finished(finish, CLOSE_CHROME), model_label=LABEL, aliases=ALIASES)
    assert d.language == "si" and "chrome.exe" in d.explanation and "chrome.exe" in d.likely_contributing_factor
    assert d.english_text["factor"] == "chrome.exe is heavy"
    en_action = t("explain.suggest_action", "en", action=t("action.close_app.title", "en", pid=4242, name="chrome.exe"))
    assert d.english_text["explanation"] == "chrome.exe uses 31% of the processor. " + en_action
    assert d.english_caption == d.english_text["explanation"]
    assert d.english_text["ruled_out"] == ["r"] and d.english_text["limitations"] == ["l"]  # the rules' own
    assert d.explanation.endswith(t("explain.suggest_action", "si", action=t("action.close_app.title", "si",
                                                                              pid=4242, name="chrome.exe")))


def test_english_conversation_has_no_english_copy() -> None:
    d = compose(_rules(_cpu()), _finished(_finish()), model_label=LABEL, aliases={})
    assert d.english_text is None and d.english_caption is None


def test_no_issue_uses_the_rules_own_values_and_no_action() -> None:
    rules = _rules(_cpu(False), _disk(False), confidence=0.55, confidence_basis=["b"])
    assert rules.issue_category is IssueCategory.NO_ISSUE_DETECTED
    d = compose(rules, _finished(_finish("no_issue_detected")), model_label=LABEL, aliases={})
    assert d.issue_category is IssueCategory.NO_ISSUE_DETECTED
    assert d.severity is Severity.NONE and d.confidence == 0.55 and d.confidence_basis == ["b"]
    assert d.recommended_action_id is None and d.action_params == {}


def test_notes_summary_and_limitations() -> None:
    rules = _rules(_cpu(), limitations=["Simulated."], ai_notes=["earlier"])
    d = compose(rules, _finished(_finish()), model_label=LABEL, aliases={})
    assert d.ai_notes == ["earlier", f"Investigated by {LABEL}; severity, confidence and allowed fixes come from "
                                     "Unstuck's rules."]
    assert d.limitations == ["Simulated.", "Measured for only a short time."]
    assert d.agent_summary == "application A is keeping the processor busy."
    assert rules.source is DiagnosisSource.RULES and rules.agent_steps == []  # the input is not changed


def test_old_diagnosis_json_still_loads() -> None:
    stored = _rules(_cpu()).model_dump(mode="json")
    stored.pop("agent_steps"), stored.pop("agent_summary")
    d = Diagnosis.model_validate(stored)
    assert d.agent_steps == [] and d.agent_summary is None


def test_fix_for_another_category_is_ignored() -> None:
    rules = _rules(_cpu(), _disk())
    d = compose(rules, _finished(_finish("low_disk"), CLOSE_CHROME), model_label=LABEL, aliases={})
    assert d.issue_category is IssueCategory.LOW_DISK
    assert d.recommended_action_id == "clean_temp_files" and d.action_params == {"older_than_days": 3}
