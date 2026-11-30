"""Design tokens and the global Qt stylesheet.

Dark charcoal surfaces, a blue primary accent and a violet secondary accent. Components
select styles through dynamic properties (``role``, ``variant``) rather than inline CSS so
the look stays consistent and can be changed in one place.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.core.models import HealthState, VerificationVerdict


@dataclass(frozen=True, slots=True)
class Palette:
    bg: str = "#121418"
    surface: str = "#1a1d23"
    surface_alt: str = "#20242c"
    surface_hover: str = "#262b34"
    border: str = "#2a2f38"
    border_strong: str = "#373d49"
    text: str = "#e7e9ee"
    text_muted: str = "#9ba3b0"
    text_faint: str = "#6b7380"
    accent: str = "#4c8dff"
    accent_hover: str = "#6aa1ff"
    accent_pressed: str = "#3a74db"
    accent_soft: str = "rgba(76, 141, 255, 0.14)"
    violet: str = "#9b87f5"
    violet_soft: str = "rgba(155, 135, 245, 0.14)"
    ok: str = "#3fb950"
    warning: str = "#d29922"
    error: str = "#f85149"
    neutral: str = "#6e7681"
    demo: str = "#e3b341"


PALETTE = Palette()


@dataclass(frozen=True, slots=True)
class Spacing:
    xs: int = 4
    sm: int = 8
    md: int = 12
    lg: int = 16
    xl: int = 24
    xxl: int = 32


SPACING = Spacing()

FONT_FAMILIES = ["Segoe UI Variable Text", "Segoe UI", "Nirmala UI", "Inter"]
FONT_FAMILY = ", ".join(f'"{f}"' for f in FONT_FAMILIES) + ", sans-serif"


def application_font():  # noqa: ANN201
    """App-wide font with an explicit fallback chain: Segoe UI for Latin, Nirmala UI for
    Sinhala and Tamil (stylesheet family lists alone don't drive glyph fallback)."""
    from PySide6.QtGui import QFont

    font = QFont()
    font.setFamilies(FONT_FAMILIES)
    font.setPointSize(10)
    return font

STATE_COLORS: dict[HealthState, str] = {
    HealthState.OK: PALETTE.ok,
    HealthState.WARNING: PALETTE.warning,
    HealthState.ERROR: PALETTE.error,
    HealthState.SKIPPED: PALETTE.neutral,
}

STATE_LABELS: dict[HealthState, str] = {
    HealthState.OK: "Healthy",
    HealthState.WARNING: "Attention",
    HealthState.ERROR: "Problem",
    HealthState.SKIPPED: "Not in use",
}

VERDICT_STYLE: dict[VerificationVerdict, tuple[str, str]] = {
    VerificationVerdict.IMPROVED: ("Improved", PALETTE.ok),
    VerificationVerdict.UNRESOLVED: ("Unresolved", PALETTE.warning),
    VerificationVerdict.INCONCLUSIVE: ("Inconclusive", PALETTE.neutral),
    VerificationVerdict.NOT_RUN: ("Not verified", PALETTE.neutral),
}


def tint(hex_color: str, alpha: float) -> str:
    """``#rrggbb`` → ``rgba(r, g, b, alpha)``."""
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i : i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r}, {g}, {b}, {alpha})"


def build_stylesheet(p: Palette = PALETTE) -> str:
    return f"""
    * {{ outline: none; }}
    QWidget {{
        background: transparent;
        color: {p.text};
        font-size: 10pt;
    }}
    QMainWindow, QWidget#AppRoot, QStackedWidget#Pages, QWidget#PageBody, QScrollArea > QWidget > QWidget {{
        background: {p.bg};
    }}

    /* ---- typography ---- */
    QLabel[role="title"]    {{ font-size: 17pt; font-weight: 600; }}
    QLabel[role="subtitle"] {{ color: {p.text_muted}; font-size: 10pt; }}
    QLabel[role="cardTitle"] {{ font-size: 10.5pt; font-weight: 600; }}
    QLabel[role="section"]  {{ color: {p.text_faint}; font-size: 8.5pt; font-weight: 700;
                               letter-spacing: 1px; }}
    QLabel[role="muted"]    {{ color: {p.text_muted}; }}
    QLabel[role="faint"]    {{ color: {p.text_faint}; font-size: 9pt; }}
    QLabel[role="metric"]   {{ font-size: 20pt; font-weight: 600; }}
    QLabel[role="brand"]    {{ font-size: 14pt; font-weight: 700; }}
    QLabel[role="error"]    {{ color: {p.error}; }}

    /* ---- sidebar ---- */
    QFrame#Sidebar {{ background: {p.surface}; border-right: 1px solid {p.border}; }}
    QPushButton[nav="true"] {{
        background: transparent; color: {p.text_muted}; border: none; border-radius: 8px;
        padding: 9px 12px; text-align: left; font-weight: 500;
    }}
    QPushButton[nav="true"]:hover {{ background: {p.surface_hover}; color: {p.text}; }}
    QPushButton[nav="true"]:checked {{ background: {p.accent_soft}; color: {p.text}; font-weight: 600; }}
    QFrame#SidebarFooter {{ background: {p.surface_alt}; border: 1px solid {p.border}; border-radius: 10px; }}

    /* ---- cards & surfaces ---- */
    QFrame[role="card"] {{ background: {p.surface}; border: 1px solid {p.border}; border-radius: 12px; }}
    QFrame[role="cardInner"] {{ background: {p.surface_alt}; border: 1px solid {p.border}; border-radius: 10px; }}
    QFrame[role="divider"] {{ background: {p.border}; max-height: 1px; min-height: 1px; border: none; }}
    QFrame[role="banner"] {{ border-radius: 10px; }}

    /* ---- buttons ---- */
    QPushButton {{
        background: {p.accent}; color: white; border: none; border-radius: 8px;
        padding: 8px 16px; font-weight: 600;
    }}
    QPushButton:hover    {{ background: {p.accent_hover}; }}
    QPushButton:pressed  {{ background: {p.accent_pressed}; }}
    QPushButton:disabled {{ background: {p.surface_alt}; color: {p.text_faint}; }}
    QPushButton[variant="ghost"] {{ background: transparent; color: {p.text}; border: 1px solid {p.border_strong}; }}
    QPushButton[variant="ghost"]:hover {{ background: {p.surface_hover}; }}
    QPushButton[variant="ghost"]:disabled {{ color: {p.text_faint}; border-color: {p.border}; }}
    QPushButton[variant="danger"] {{ background: transparent; color: {p.error}; border: 1px solid {tint(p.error, 0.5)}; }}
    QPushButton[variant="danger"]:hover {{ background: {tint(p.error, 0.12)}; }}
    QPushButton[variant="icon"] {{ background: transparent; border: 2px solid transparent; border-radius: 8px;
                                  padding: 4px; }}
    QPushButton[variant="icon"]:hover {{ background: {p.surface_hover}; }}
    QPushButton[variant="icon"]:checked {{ background: {p.accent_soft}; }}
    QPushButton[variant="icon"]:focus {{ border-color: {p.accent}; }}
    QPushButton[variant="icon"]::menu-indicator {{ image: none; width: 0; }}
    QPushButton#AskButton {{ padding: 10px 14px; }}
    QPushButton#AskButton:focus {{ border: 2px solid {p.text}; padding: 8px 12px; }}
    QPushButton[variant="chip"] {{
        background: {p.surface_alt}; color: {p.text}; border: 1px solid {p.border_strong};
        border-radius: 15px; padding: 6px 14px; font-weight: 500;
    }}
    QPushButton[variant="chip"]:hover {{ border-color: {p.accent}; background: {p.accent_soft}; }}
    QPushButton[variant="chip"]:checked {{ border-color: {p.accent}; background: {p.accent_soft}; color: {p.text};
                                          font-weight: 600; }}

    /* ---- inputs ---- */
    QLineEdit, QPlainTextEdit, QComboBox, QSpinBox {{
        background: {p.surface_alt}; border: 1px solid {p.border_strong}; border-radius: 8px;
        padding: 7px 10px; selection-background-color: {p.accent};
    }}
    QLineEdit:focus, QPlainTextEdit:focus, QComboBox:focus {{ border-color: {p.accent}; }}
    QLineEdit:disabled, QComboBox:disabled {{ color: {p.text_faint}; }}
    QLineEdit[invalid="true"] {{ border-color: {p.error}; }}
    QComboBox::drop-down {{ border: none; width: 24px; }}
    QComboBox QAbstractItemView {{
        background: {p.surface_alt}; border: 1px solid {p.border_strong};
        selection-background-color: {p.accent_soft}; padding: 4px;
    }}
    QFrame#Composer {{ background: {p.surface}; border: 1px solid {p.border_strong}; border-radius: 14px; }}
    QFrame#Composer QPlainTextEdit {{ background: transparent; border: none; padding: 4px 2px; }}

    /* ---- tables & lists ---- */
    QTableWidget, QListWidget {{
        background: transparent; border: none; gridline-color: transparent;
        selection-background-color: {p.accent_soft}; selection-color: {p.text};
    }}
    QTableWidget::item {{ padding: 6px 8px; border-bottom: 1px solid {p.border}; }}
    QHeaderView::section {{
        background: transparent; color: {p.text_faint}; border: none;
        border-bottom: 1px solid {p.border}; padding: 6px 8px; font-weight: 600; font-size: 9pt;
    }}
    QListWidget::item {{ border-radius: 8px; margin: 2px 0; }}
    QListWidget::item:selected {{ background: {p.accent_soft}; }}
    QListWidget::item:hover:!selected {{ background: {p.surface_hover}; }}
    QTextBrowser {{ background: transparent; border: none; }}

    /* ---- progress ---- */
    QProgressBar {{ background: {p.surface_alt}; border: none; border-radius: 3px; max-height: 6px; min-height: 6px; }}
    QProgressBar::chunk {{ border-radius: 3px; background: {p.accent}; }}

    /* ---- scrollbars ---- */
    QScrollArea {{ border: none; }}
    QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
    QScrollBar::handle:vertical {{ background: {p.border_strong}; border-radius: 4px; min-height: 28px; }}
    QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
    QScrollBar::handle:horizontal {{ background: {p.border_strong}; border-radius: 4px; min-width: 28px; }}
    QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{
        width: 0; height: 0; background: transparent;
    }}

    QSplitter::handle {{ background: {p.border}; width: 1px; }}

    /* ---- chat popup (floating assistant) ---- */
    QFrame#ChatPanel {{ background: {p.bg}; border: 1px solid {p.border_strong}; border-radius: 14px; }}
    QFrame#ChatHeader {{ background: transparent; border: none; border-bottom: 1px solid {p.border};
                         border-radius: 0; }}
    QWidget#ChatPopup QWidget#PageBody, QWidget#ChatPopup QScrollArea > QWidget > QWidget {{
        background: transparent;  /* the panel paints the rounded background */
    }}
    /* keyboard focus ring on every button in the popup; the padding gives back what the border takes, so
       nothing shifts when focus moves */
    QWidget#ChatPopup QPushButton:focus {{ border: 2px solid {p.text}; padding: 6px 14px; }}
    QWidget#ChatPopup QPushButton[variant="ghost"]:focus,
    QWidget#ChatPopup QPushButton[variant="danger"]:focus {{ border-color: {p.accent_hover}; padding: 7px 15px; }}
    QWidget#ChatPopup QPushButton[variant="chip"]:focus {{ border-color: {p.accent_hover}; padding: 5px 13px; }}
    QWidget#ChatPopup QPushButton[variant="icon"]:focus {{ border-color: {p.accent}; padding: 4px; }}
    QMenu {{ background: {p.surface_alt}; border: 1px solid {p.border_strong}; border-radius: 10px; padding: 4px; }}
    QMenu::item {{ padding: 7px 18px 7px 8px; border-radius: 6px; }}
    QMenu::item:selected {{ background: {p.accent_soft}; }}
    QMenu::item:disabled {{ color: {p.text_faint}; }}
    QMenu::separator {{ height: 1px; background: {p.border}; margin: 4px 8px; }}
    QMenu::indicator {{ width: 0; height: 0; }}  /* the checked item shows an icon instead */
    QToolTip {{ background: {p.surface_alt}; color: {p.text}; border: 1px solid {p.border_strong};
                padding: 6px; border-radius: 6px; }}
    QLabel#Toast {{ background: {p.surface_hover}; color: {p.text}; border: 1px solid {p.border_strong};
                    border-radius: 10px; padding: 10px 16px; }}
    """
