"""Message catalog for user-facing diagnosis text (English, Sinhala, Tamil).

Facts (numbers, names) are passed as parameters and inserted unchanged, so translation
can never alter a technical value. Missing translations fall back to English.

NOTE: the Sinhala and Tamil strings were written for this prototype and should be
reviewed by native speakers before production use (see docs/DIAGNOSIS.md).
"""

from __future__ import annotations

from app.i18n.catalog import MESSAGES

SUPPORTED = ("en", "si", "ta")


def fmt_value(value: object) -> str:
    """Render a parameter: whole numbers without decimals, others with one decimal."""
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return str(int(round(value))) if abs(value - round(value)) < 0.05 or abs(value) >= 100 else f"{value:.1f}"
    return str(value)


def t(key: str, lang: str = "en", **params: object) -> str:
    """Translate ``key`` into ``lang`` and fill parameters. Unknown keys raise KeyError."""
    entry = MESSAGES[key]
    template = entry.get(lang) or entry["en"]
    return template.format(**{k: fmt_value(v) for k, v in params.items()})


__all__ = ["t", "fmt_value", "SUPPORTED", "MESSAGES"]
