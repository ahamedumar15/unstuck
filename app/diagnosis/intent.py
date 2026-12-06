"""Keyword intent classification (English, Sinhala, Tamil, and English words mixed in).

Intent only *prioritises* rules and slightly raises confidence when the user's words match
what was measured. It never creates a diagnosis on its own: every rule still needs evidence.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.diagnosis.schema import IssueCategory

C = IssueCategory

# Each phrase maps to the categories it suggests. English keywords match whole words (with
# common suffixes: s/es/ed/ing/y); a trailing "*" means prefix match ("freez*" → freezing).
# Sinhala/Tamil keywords are stems matched as substrings (suffixes attach to the stem).
_KEYWORDS: dict[str, tuple[IssueCategory, ...]] = {
    # general slowness / hangs → check local resources
    "slow*": (C.HIGH_CPU, C.HIGH_MEMORY, C.LOW_DISK),  # slow, slower, slowly, slowness, slowdown
    "sluggish": (C.HIGH_CPU, C.HIGH_MEMORY, C.LOW_DISK),
    "lag*": (C.HIGH_CPU, C.HIGH_MEMORY, C.NETWORK),
    "hang*": (C.HIGH_CPU, C.HIGH_MEMORY),
    "freez*": (C.HIGH_CPU, C.HIGH_MEMORY, C.NETWORK),
    "froze*": (C.HIGH_CPU, C.HIGH_MEMORY, C.NETWORK),  # the irregular past: froze, frozen
    "unresponsive": (C.HIGH_CPU, C.HIGH_MEMORY, C.LOW_DISK),
    "not responding": (C.HIGH_CPU, C.HIGH_MEMORY),
    "stuck": (C.HIGH_CPU, C.HIGH_MEMORY),
    "takes forever": (C.HIGH_CPU, C.HIGH_MEMORY, C.LOW_DISK),
    # memory
    "memory": (C.HIGH_MEMORY,),
    "ram": (C.HIGH_MEMORY,),
    "out of memory": (C.HIGH_MEMORY,),
    # CPU / heat
    "cpu": (C.HIGH_CPU,),
    "processor": (C.HIGH_CPU,),
    "fan": (C.HIGH_CPU,),
    "hot": (C.HIGH_CPU,),
    "overheat*": (C.HIGH_CPU,),
    # disk
    "disk": (C.LOW_DISK,),
    "storage": (C.LOW_DISK,),
    "space": (C.LOW_DISK,),
    "drive": (C.LOW_DISK,),
    "full": (C.LOW_DISK, C.HIGH_MEMORY),
    # network
    "internet": (C.NETWORK,),
    "wifi": (C.NETWORK,),
    "wi-fi": (C.NETWORK,),
    "network": (C.NETWORK,),
    "disconnect*": (C.NETWORK,),
    "connection": (C.NETWORK,),
    "vpn": (C.NETWORK,),
    "website": (C.NETWORK,),
    "browser": (C.NETWORK, C.HIGH_MEMORY),
    "offline": (C.NETWORK,),
    # calls: both network and local load can make calls stutter
    "teams": (C.NETWORK, C.HIGH_CPU, C.HIGH_MEMORY),
    "zoom": (C.NETWORK, C.HIGH_CPU),
    "call": (C.NETWORK, C.HIGH_CPU),
    "meeting": (C.NETWORK, C.HIGH_CPU),
    "video": (C.NETWORK, C.HIGH_CPU),
    # ---- Sinhala
    "මන්දගාමී": (C.HIGH_CPU, C.HIGH_MEMORY, C.LOW_DISK),  # slow
    "හෙමින්": (C.HIGH_CPU, C.HIGH_MEMORY, C.LOW_DISK),  # slowly
    "හිර": (C.HIGH_CPU, C.HIGH_MEMORY),  # stuck
    "ප්‍රතිචාර නොදක්වයි": (C.HIGH_CPU, C.HIGH_MEMORY),  # not responding
    "මතක": (C.HIGH_MEMORY,),  # memory
    "ඉඩ": (C.LOW_DISK,),  # space
    "තැටි": (C.LOW_DISK,),  # disk
    "අන්තර්ජාල": (C.NETWORK,),  # internet
    "ජාල": (C.NETWORK,),  # network
    "සම්බන්ධතා": (C.NETWORK,),  # connection
    "විසන්ධි": (C.NETWORK,),  # disconnect
    "ඇමතුම": (C.NETWORK, C.HIGH_CPU),  # call
    "රස්නය": (C.HIGH_CPU,),  # heat
    # ---- Tamil
    "மெதுவா": (C.HIGH_CPU, C.HIGH_MEMORY, C.LOW_DISK),  # slow
    "உறைந்": (C.HIGH_CPU, C.HIGH_MEMORY),  # frozen
    "பதிலளிக்க": (C.HIGH_CPU, C.HIGH_MEMORY),  # (not) responding
    "நினைவக": (C.HIGH_MEMORY,),  # memory
    "இடம்": (C.LOW_DISK,),  # space
    "வட்டு": (C.LOW_DISK,),  # disk
    "இணைய": (C.NETWORK,),  # internet
    "பிணைய": (C.NETWORK,),  # network
    "இணைப்பு": (C.NETWORK,),  # connection
    "துண்டி": (C.NETWORK,),  # disconnect
    "அழைப்பு": (C.NETWORK, C.HIGH_CPU),  # call
    "சூடா": (C.HIGH_CPU,),  # hot
}


@dataclass(frozen=True, slots=True)
class IntentResult:
    categories: list[IssueCategory]  # most likely first
    matched: list[str] = field(default_factory=list)

    @property
    def explicit(self) -> set[IssueCategory]:
        """Categories the user named directly (single-category keywords)."""
        return {cats[0] for kw in self.matched if len(cats := _KEYWORDS[kw]) == 1}


def _normalise(text: str) -> str:
    text = text.lower().replace("wi fi", "wifi")
    return re.sub(r"\s+", " ", text)


def _pattern(keyword: str) -> re.Pattern[str]:
    if not keyword.isascii():
        return re.compile(re.escape(keyword))
    if keyword.endswith("*"):
        return re.compile(r"(?<![a-z])" + re.escape(keyword[:-1]))
    return re.compile(r"(?<![a-z])" + re.escape(keyword) + r"(?:s|es|ed|ing|y)?(?![a-z])")


_PATTERNS = {kw: _pattern(kw) for kw in _KEYWORDS}


def classify(text: str) -> IntentResult:
    norm = _normalise(text)
    scores: dict[IssueCategory, float] = {}
    matched: list[str] = []
    for keyword, categories in _KEYWORDS.items():
        if _PATTERNS[keyword].search(norm):
            matched.append(keyword)
            weight = 1.0 if len(categories) == 1 else 0.5  # specific words count more
            for cat in categories:
                scores[cat] = scores.get(cat, 0.0) + weight
    ordered = sorted(scores, key=lambda c: (-scores[c], list(IssueCategory).index(c)))
    return IntentResult(categories=ordered, matched=matched)
