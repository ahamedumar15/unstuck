"""Confidence is computed from evidence with a fixed, documented formula. Never by an AI.

For a triggered rule:

    confidence = 0.40                                     base: a threshold was crossed
               + 0.25 × strength                          how far past the threshold (0–1)
               + 0.15 × min(1, sampling_seconds / 30)     how much data we have
               + 0.10 if the user's description matches the category
               + 0.05 × min(2, corroborating facts)       independent supporting observations
               − 0.05 × min(3, data problems)             failed metrics, protected processes, …
    clamped to [0.10, 0.95]

For "no issue detected" (absence of evidence is weaker evidence):

    confidence = 0.30 + 0.35 × min(1, sampling_seconds / 30) − 0.05 × min(3, data problems)
    clamped to [0.10, 0.65]

The confidence never reaches 1.0: measurements show correlation, not proven causation.
"""

from __future__ import annotations

FULL_SAMPLING_S = 30.0
MAX_CONFIDENCE = 0.95
MIN_CONFIDENCE = 0.10
MAX_NO_ISSUE_CONFIDENCE = 0.65


def clamp01(value: float) -> float:
    return max(0.0, min(1.0, value))


def strength(value: float, threshold: float, ceiling: float) -> float:
    """0 at the threshold, 1 at (or beyond) the ceiling."""
    if ceiling <= threshold:
        return 1.0 if value >= threshold else 0.0
    return clamp01((value - threshold) / (ceiling - threshold))


def rule_confidence(
    *, strength_value: float, sampling_s: float, intent_match: bool, corroborating: int, data_problems: int,
) -> tuple[float, list[str]]:
    coverage = clamp01(sampling_s / FULL_SAMPLING_S)
    parts = [
        ("base (threshold crossed)", 0.40),
        (f"strength {strength_value:.2f} × 0.25", 0.25 * clamp01(strength_value)),
        (f"sampling {sampling_s:.0f}s/30s × 0.15", 0.15 * coverage),
        ("matches your description" if intent_match else "description match", 0.10 if intent_match else 0.0),
        (f"{min(2, corroborating)} corroborating fact(s) × 0.05", 0.05 * min(2, corroborating)),
        (f"{min(3, data_problems)} data problem(s) × −0.05", -0.05 * min(3, data_problems)),
    ]
    value = round(max(MIN_CONFIDENCE, min(MAX_CONFIDENCE, sum(v for _, v in parts))), 2)
    return value, [f"{label}: {v:+.2f}" for label, v in parts] + [f"= {value:.2f} (capped at {MAX_CONFIDENCE})"]


def no_issue_confidence(*, sampling_s: float, data_problems: int) -> tuple[float, list[str]]:
    coverage = clamp01(sampling_s / FULL_SAMPLING_S)
    parts = [
        ("base (no threshold crossed)", 0.30),
        (f"sampling {sampling_s:.0f}s/30s × 0.35", 0.35 * coverage),
        (f"{min(3, data_problems)} data problem(s) × −0.05", -0.05 * min(3, data_problems)),
    ]
    value = round(max(MIN_CONFIDENCE, min(MAX_NO_ISSUE_CONFIDENCE, sum(v for _, v in parts))), 2)
    return value, [f"{label}: {v:+.2f}" for label, v in parts] + [f"= {value:.2f} (capped at {MAX_NO_ISSUE_CONFIDENCE})"]
