"""Conversation helpers for voice and text: small talk, "fix it" requests and short spoken replies.

Small talk ("Hi", "thanks", "what can you do?") gets a short reply and never starts a diagnosis:
only a message that describes a problem makes Unstuck measure the laptop.

"Fix it" (in any of the three languages) never approves anything. It only brings the
suggested fix's dry-run card back into view; the APPROVE FIX button is still the only way
to run it.
"""

from __future__ import annotations

import re

from app.diagnosis.intent import classify
from app.diagnosis.schema import PROBLEM_CATEGORIES, Diagnosis
from app.i18n import t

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


_SMALLTALK: list[tuple[str, list[str]]] = [
    ("chat.thanks", [r"\b(thanks|thank you|thank u|thx|ty|cheers|much appreciated|appreciate it)\b",
                     r"ස්තූතියි", r"ස්තුතියි", r"நன்றி"]),
    ("chat.bye", [r"\b(bye|goodbye|good bye|see you|see ya|cya|good night)\b", r"ගිහින් එන්නම්", r"බායි",
                  r"போய் வருகிறேன்", r"\bபை\b"]),
    ("chat.help", [r"\b(help|what can you do|what do you do|who are you|what are you|how does (this|it) work|"
                   r"what is unstuck|how do i use)\b", r"උදව්", r"ඔබ කවුද", r"ඔබට කුමක් කළ හැකිද",
                   r"உதவி", r"நீ யார்", r"நீங்கள் யார்", r"என்ன செய்ய முடியும்"]),
    ("chat.greeting", [r"^\s*(hi+|hello+|hey+|hiya|howdy|yo|greetings|good (morning|afternoon|evening|day))\b",
                       r"ආයුබෝවන්", r"හෙලෝ", r"හායි", r"සුභ (උදෑසනක්|සන්ධ්‍යාවක්)", r"வணக்கம்", r"ஹலோ",
                       r"ஹாய்"]),
    ("chat.prompt", [r"^\s*(ok|okay|k|cool|great|nice|yes|yeah|no|nope|test|testing|hmm+|sure|alright)\s*[.!?]*\s*$"]),
]
_SMALLTALK_RE = [(key, re.compile("|".join(patterns), re.IGNORECASE)) for key, patterns in _SMALLTALK]
MAX_SMALLTALK_WORDS = 7


def smalltalk_reply(text: str) -> str | None:
    """Catalog key of a short reply for small talk, or None if the message may describe a problem.

    "Hi, my laptop is slow" describes a problem (it has a diagnosis intent), so it is diagnosed."""
    if len(text.split()) > MAX_SMALLTALK_WORDS or classify(text).categories:
        return None
    for key, pattern in _SMALLTALK_RE:
        if pattern.search(text):
            return key
    return None


def spoken_reply(diagnosis: Diagnosis) -> str:
    """A short spoken answer after a diagnosis: the likely cause and the suggested step, built from
    the rule-based facts (so names and numbers match the screen). The full detail stays in the chat."""
    lang = diagnosis.language
    if diagnosis.issue_category not in PROBLEM_CATEGORIES:
        return diagnosis.explanation  # "nothing found" / "no measurements" are already one or two sentences
    factor = diagnosis.likely_contributing_factor
    action = diagnosis.recommended_action_id
    if not action or action == "create_it_ticket":
        return t("voice.say.ticket", lang, factor=factor)
    return t("voice.say.fix", lang, factor=factor, action=t(f"action.{action}.title", lang, **diagnosis.action_params))
