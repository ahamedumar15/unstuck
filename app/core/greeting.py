"""The time-of-day greeting ("Good morning, Umar") and the user's name.

The name is optional, typed by the user once (the chat's welcome asks, or Settings), and kept in the local
preferences. It is shown on screen. The only place it leaves the laptop is Voice mode's spoken hello ("Hi Umar!"),
which Google Gemini says while Voice mode is open (see ``VoiceModeController``). It is never sent to any other
AI service and never written to the audit log (``AppContext.update_preferences`` records only that it changed).
"""

from __future__ import annotations

import unicodedata
from datetime import datetime

from app.i18n import t

MAX_NAME_LENGTH = 40


def clean_name(value: object) -> str:
    """The name as it may be stored and shown: control and formatting characters removed (zero-width joiners,
    which Sinhala needs, are kept), whitespace collapsed, at most ``MAX_NAME_LENGTH`` characters. Anything that
    is not text becomes "" (no name), so a bad saved value can never stop the other preferences loading."""
    if not isinstance(value, str):
        return ""
    kept = "".join(ch if unicodedata.category(ch) not in {"Cc", "Cf"} or ch in "‌‍" else " "
                   for ch in value)
    return " ".join(kept.split())[:MAX_NAME_LENGTH].strip()


def time_of_day(now: datetime | None = None) -> str:
    """``"morning"`` before noon, ``"afternoon"`` until 18:00, else ``"evening"`` (the laptop's local time)."""
    hour = (now or datetime.now()).hour
    if hour < 12:
        return "morning"
    if hour < 18:
        return "afternoon"
    return "evening"


def greeting(name: str = "", lang: str = "en", now: datetime | None = None) -> str:
    """"Good morning" or "Good morning, Umar", in ``lang``."""
    part = time_of_day(now)
    name = clean_name(name)
    return t(f"greet.{part}.name", lang, name=name) if name else t(f"greet.{part}", lang)


__all__ = ["MAX_NAME_LENGTH", "clean_name", "greeting", "time_of_day"]
