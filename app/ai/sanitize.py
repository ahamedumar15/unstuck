"""Remove personal identifiers before anything is sent to an AI provider."""

from __future__ import annotations

import re

MAX_PROBLEM_CHARS = 500

_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+"), "[email]"),
    (re.compile(r"\b(?:https?://|www\.)\S+", re.IGNORECASE), "[link]"),
    (re.compile(r"\\\\[^\s\\]+\\\S*"), "[network path]"),  # \\server\share
    (re.compile(r"\b[A-Za-z]:\\\S*"), "[path]"),  # C:\Users\name\...
    (re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"), "[ip]"),
    (re.compile(r"(?<!\w)\+?\d[\d\s()-]{7,}\d(?!\w)"), "[number]"),  # phone-like digit runs
]


def redact_text(text: str, max_chars: int = MAX_PROBLEM_CHARS) -> str:
    for pattern, replacement in _PATTERNS:
        text = pattern.sub(replacement, text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:max_chars]


class SubjectAliaser:
    """Replaces process names with neutral aliases ("application A") for cloud providers."""

    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled
        self._aliases: dict[str, str] = {}

    def __call__(self, name: str | None) -> str:
        if not name:
            return ""
        if not self.enabled:
            return name
        if name not in self._aliases:
            index = len(self._aliases)
            self._aliases[name] = "application " + (chr(ord("A") + index) if index < 26 else str(index + 1))
        return self._aliases[name]

    @property
    def reverse(self) -> dict[str, str]:
        """alias → real name. Used only locally, after validation, to show real app names."""
        return {alias: name for name, alias in self._aliases.items()}
