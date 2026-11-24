"""Design tokens and the global Qt stylesheet (dark charcoal + subtle blue accent)."""

from __future__ import annotations

from dataclasses import dataclass

from app.core.models import HealthState


@dataclass(frozen=True, slots=True)
class Palette:
    bg: str = "#16181d"
    surface: str = "#1e2128"
    surface_alt: str = "#252932"
    border: str = "#2e333d"
    text: str = "#e6e8ec"
    text_muted: str = "#9aa1ad"
    accent: str = "#4c8dff"
    accent_hover: str = "#6aa1ff"
    accent_pressed: str = "#3a74db"
    ok: str = "#3fb950"
    warning: str = "#d29922"
    error: str = "#f85149"
    skipped: str = "#6e7681"


PALETTE = Palette()

FONT_FAMILY = '"Segoe UI Variable Text", "Segoe UI", "Inter", sans-serif'

STATE_COLORS: dict[HealthState, str] = {
    HealthState.OK: PALETTE.ok,
    HealthState.WARNING: PALETTE.warning,
    HealthState.ERROR: PALETTE.error,
    HealthState.SKIPPED: PALETTE.skipped,
}

STATE_LABELS: dict[HealthState, str] = {
    HealthState.OK: "Healthy",
    HealthState.WARNING: "Attention",
    HealthState.ERROR: "Problem",
    HealthState.SKIPPED: "Not in use",
}


def build_stylesheet(p: Palette = PALETTE) -> str:
    return f"""
    QWidget {{
        background: {p.bg};
        color: {p.text};
        font-family: {FONT_FAMILY};
        font-size: 10pt;
    }}
    QLabel {{ background: transparent; }}
    QLabel[role="title"]    {{ font-size: 20pt; font-weight: 600; }}
    QLabel[role="subtitle"] {{ color: {p.text_muted}; font-size: 10.5pt; }}
    QLabel[role="section"]  {{ color: {p.text_muted}; font-size: 9pt; font-weight: 600;
                               letter-spacing: 1px; }}
    QLabel[role="muted"]    {{ color: {p.text_muted}; }}
    QLabel[role="brand"]    {{ font-size: 15pt; font-weight: 700; color: {p.text}; }}

    QFrame#Sidebar {{ background: {p.surface}; border-right: 1px solid {p.border}; }}
    QFrame#Sidebar QWidget {{ background: transparent; }}

    QFrame[role="card"] {{
        background: {p.surface};
        border: 1px solid {p.border};
        border-radius: 12px;
    }}
    QFrame[role="card"] QWidget {{ background: transparent; }}

    QFrame[role="banner"] {{
        background: {p.surface_alt};
        border: 1px solid {p.border};
        border-radius: 12px;
    }}
    QFrame[role="banner"] QWidget {{ background: transparent; }}

    QPushButton {{
        background: {p.accent};
        color: white;
        border: none;
        border-radius: 8px;
        padding: 8px 16px;
        font-weight: 600;
    }}
    QPushButton:hover   {{ background: {p.accent_hover}; }}
    QPushButton:pressed {{ background: {p.accent_pressed}; }}
    QPushButton:disabled {{ background: {p.surface_alt}; color: {p.text_muted}; }}
    QPushButton[variant="ghost"] {{
        background: transparent; color: {p.text}; border: 1px solid {p.border};
    }}
    QPushButton[variant="ghost"]:hover {{ background: {p.surface_alt}; }}

    QScrollArea {{ border: none; }}
    QScrollBar:vertical {{ background: transparent; width: 10px; }}
    QScrollBar::handle:vertical {{ background: {p.border}; border-radius: 5px; min-height: 24px; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
    QToolTip {{ background: {p.surface_alt}; color: {p.text}; border: 1px solid {p.border}; }}
    """
