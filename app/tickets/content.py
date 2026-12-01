"""Deterministic ticket content: category labels, severity, suggested next investigation and the
standard triage questions a ticket answers. Plain rules, so a ticket is complete without AI."""

from __future__ import annotations

from collections.abc import Callable

from app.tickets.models import TicketFacts

CATEGORY_LABEL = {
    "high_cpu": "High CPU use",
    "high_memory": "High memory use",
    "low_disk": "Low disk space",
    "network": "Network problem",
    "no_issue_detected": "No issue measured",
    "insufficient_data": "Not enough measurements",
}

NEXT_STEPS = {
    "high_cpu": [
        "Check which processes keep the CPU busy over a longer period (Task Manager → Details, or Performance "
        "Monitor).",
        "Check for background updates, antivirus scans or indexing running at the time.",
        "If the CPU stays busy without a clear process, check thermal throttling and the power plan.",
    ],
    "high_memory": [
        "Check whether the named app grows in memory again after a restart (possible leak; consider updating or "
        "reinstalling it).",
        "Compare installed RAM with the user's typical workload.",
        "Review startup apps and browser extensions that stay resident.",
    ],
    "low_disk": [
        "Review large folders (Downloads, sync caches, old user profiles, Windows Update cleanup) with Storage "
        "settings or a disk-usage tool.",
        "Check whether something writes large files continuously (logs, sync loops).",
        "Consider moving data to network/cloud storage or increasing disk capacity.",
    ],
    "network": [
        "Check whether other devices on the same network have the same problem (device vs. network).",
        "Check Wi-Fi signal, adapter driver and power-saving settings; try a wired connection.",
        "Check DNS, VPN and proxy configuration if names fail to resolve.",
    ],
    "no_issue_detected": [
        "The problem was not visible in the measurements: capture it while it is happening (it may be "
        "intermittent).",
        "Ask for the exact app and time it occurs; check Windows Event Viewer around that time.",
    ],
    "insufficient_data": [
        "Monitoring data was insufficient: reproduce the problem with Unstuck open for at least a minute, then "
        "diagnose again.",
    ],
}


def ticket_severity(diagnosis_severity: str | None, verdict: str | None) -> str:
    """low | medium | high. A failed fix on a medium issue keeps it medium; nothing is escalated by guess."""
    if diagnosis_severity == "high":
        return "high"
    if diagnosis_severity == "medium" or verdict == "unresolved":
        return "medium"
    return "low"


def next_steps(facts: TicketFacts) -> list[str]:
    steps: list[str] = []
    if facts.verdict == "unresolved":
        steps.append("The approved fix ran but the measured problem did not improve, so the likely contributing "
                     "factor may not be the whole story: look for other causes.")
    elif facts.verdict == "inconclusive":
        steps.append("Verification could not confirm a change (missing, insufficient or noisy measurements): "
                     "re-measure over a longer period.")
    for attempt in facts.attempts:
        if attempt.decision == "rejected":
            steps.append(f"The user declined the suggested fix ({attempt.title}); it may still be worth trying "
                         "with their agreement.")
    steps.extend(NEXT_STEPS.get(facts.category, NEXT_STEPS["no_issue_detected"]))
    return steps


def _area(facts: TicketFacts, category: str, prefix: str) -> bool:
    return category in facts.checked or any((e.key or "").startswith(prefix) for e in facts.evidence)


# Standard first-line triage questions, and whether the ticket already answers each from measurements
# or recorded events. "Potentially avoided" only: IT may still need to ask.
TRIAGE_QUESTIONS: list[tuple[str, Callable[[TicketFacts], bool]]] = [
    ("What exactly is the problem?", lambda f: bool(f.problem.strip())),
    ("When did it happen?", lambda f: f.measured_at is not None or f.session_started_at is not None),
    ("Is the processor overloaded?", lambda f: _area(f, "high_cpu", "ev.cpu")),
    ("Is memory running out?", lambda f: _area(f, "high_memory", "ev.memory")),
    ("Is the disk full?", lambda f: _area(f, "low_disk", "ev.disk")),
    ("Is the network/internet working?", lambda f: _area(f, "network", "ev.net")),
    ("Which application is involved?", lambda f: any(e.subject for e in f.evidence)),
    ("What has already been tried?", lambda f: bool(f.attempts)),
    ("Did it help?", lambda f: any(a.verdict and a.verdict != "not_run" for a in f.attempts)),
]


# Triage version 2 adds what only the user can say; answered when the interview recorded that key.
USER_TRIAGE_QUESTIONS: list[tuple[str, str]] = [
    ("When did it start, per the user?", "started"),
    ("How much is it affecting work?", "impact"),
    ("Has it happened before?", "recurring"),
    ("Did anything change just before?", "changed"),
]


def triage_answers(facts: TicketFacts) -> list[tuple[str, bool]]:
    answers = [(question, bool(check(facts))) for question, check in TRIAGE_QUESTIONS]
    if facts.triage_version >= 2:
        answers += [(question, key in facts.user_report) for question, key in USER_TRIAGE_QUESTIONS]
    return answers
