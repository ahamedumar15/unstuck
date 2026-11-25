"""Conversation helpers for voice and text: "fix it" requests and short spoken replies.

"Fix it" (in any of the three languages) never approves anything. It only brings the
suggested fix's dry-run card back into view; the APPROVE FIX button is still the only way
to run it.
"""

from __future__ import annotations

import re

from app.diagnosis.intent import classify
from app.diagnosis.schema import Diagnosis

_FIX_PATTERNS = [
    # English
    r"\bfix (it|this|that|the problem|my laptop|my computer)\b", r"^\s*(please )?fix\b", r"\bgo ahead\b",
    r"\bapply (it|the fix)\b", r"\bdo it\b", r"\brepair it\b", r"\bsort it out\b",
    # Sinhala: හදන්න / හදලා දෙන්න (repair), විසඳන්න (solve), fix කරන්න
    r"හදන්න", r"හදලා", r"විසඳන්න", r"fix\s*කරන්න",
    # Tamil: சரி செய் / சரிசெய் (repair), தீர்த்து வை (resolve), fix பண்ணு
    r"சரி\s*செய்", r"சரிசெய்", r"தீர்த்து", r"fix\s*பண்ண",
]
_FIX = re.compile("|".join(_FIX_PATTERNS), re.IGNORECASE)
MAX_FIX_WORDS = 8


def is_fix_request(text: str) -> bool:
    """A short request to apply the suggested fix, not a description of a new problem."""
    if not _FIX.search(text) or len(text.split()) > MAX_FIX_WORDS:
        return False
    # "fix my slow laptop" describes a problem: diagnose it instead.
    return not classify(text).categories


def spoken_reply(diagnosis: Diagnosis) -> str:
    """What is read aloud after a diagnosis: exactly the explanation shown on screen."""
    return diagnosis.explanation
