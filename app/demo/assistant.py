"""Scripted demo diagnosis. Produces sample evidence and a sample fix; executes nothing."""

from __future__ import annotations

from dataclasses import dataclass

from app.core.models import Evidence, EvidenceKind, FixRecommendation, RiskLevel


@dataclass(frozen=True, slots=True)
class DemoDiagnosis:
    summary: str
    evidence: list[Evidence]
    recommendation: FixRecommendation


_KEYWORDS: dict[str, tuple[str, ...]] = {
    "disk": ("disk", "storage", "space", "full"),
    "network": ("wifi", "wi-fi", "internet", "network", "disconnect", "slow internet"),
}


def _topic(problem: str) -> str:
    text = problem.lower()
    for topic, words in _KEYWORDS.items():
        if any(w in text for w in words):
            return topic
    return "performance"


def demo_diagnose(problem: str) -> DemoDiagnosis:
    topic = _topic(problem)
    if topic == "disk":
        return DemoDiagnosis(
            summary="Your C: drive is nearly full, which can slow Windows down.",
            evidence=[
                Evidence(kind=EvidenceKind.OBSERVED, title="C: drive 85% full", detail="402 GB of 475 GB used."),
                Evidence(kind=EvidenceKind.OBSERVED, title="9.2 GB of temporary files",
                         detail="Found in the Windows and user temp folders."),
                Evidence(kind=EvidenceKind.ASSUMPTION, title="Low space may slow updates",
                         detail="Not measured; Windows needs free space for updates and paging."),
            ],
            recommendation=FixRecommendation(
                action_id="clean_temp_files",
                title="Clean temporary files",
                summary="Delete temporary files older than 7 days from your temp folders.",
                will_do=["Delete files older than 7 days in %TEMP% and C:\\Windows\\Temp",
                         "Skip any file currently in use"],
                will_not_do=["Touch Documents, Desktop, Downloads or any personal folder",
                             "Empty the Recycle Bin"],
                risk=RiskLevel.LOW,
                reversible=False,
            ),
        )
    if topic == "network":
        return DemoDiagnosis(
            summary="Connection drops look local to this laptop, but the cause isn't confirmed.",
            evidence=[
                Evidence(kind=EvidenceKind.OBSERVED, title="Latency spikes to 220 ms",
                         detail="Usually ~40 ms to your gateway."),
                Evidence(kind=EvidenceKind.ASSUMPTION, title="Stale DNS cache possible",
                         detail="Not proven; a cache flush is a safe first step."),
            ],
            recommendation=FixRecommendation(
                action_id="flush_dns",
                title="Flush DNS cache",
                summary="Clear Windows' cached DNS lookups so names are resolved again.",
                will_do=["Run the built-in DNS cache flush"],
                will_not_do=["Change network settings", "Disconnect you from Wi-Fi"],
                risk=RiskLevel.LOW,
                reversible=True,
            ),
        )
    return DemoDiagnosis(
        summary="Teams is the biggest load on your laptop right now.",
        evidence=[
            Evidence(kind=EvidenceKind.OBSERVED, title="CPU at 72%", detail="Sustained for the last 2 minutes."),
            Evidence(kind=EvidenceKind.OBSERVED, title="Teams.exe using 31% CPU",
                     detail="And 1.5 GB of memory — the top consumer."),
            Evidence(kind=EvidenceKind.ASSUMPTION, title="Teams cache may be bloated",
                     detail="Not proven; a large cache is a common cause of high Teams usage."),
        ],
        recommendation=FixRecommendation(
            action_id="restart_teams",
            title="Restart Microsoft Teams",
            summary="Close Teams gracefully and start it again.",
            will_do=["Ask Teams to close (unsaved drafts are kept by Teams)", "Start Teams again"],
            will_not_do=["End any other app", "Delete chats, files or settings"],
            risk=RiskLevel.LOW,
            reversible=True,
        ),
    )
