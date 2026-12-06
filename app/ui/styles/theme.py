"""Design tokens and the global Qt stylesheet.

Two palettes with the same token names: Dark (charcoal surfaces, the original look) and Light. Components
select styles through dynamic properties (``role``, ``variant``) rather than inline CSS so the look stays
consistent and can be changed in one place.

Live theme switching: ``PALETTE`` is a read-only view of the *active* palette. Each attribute is a
``ThemeColor`` -- a ``str`` holding the colour that also remembers its role (``"ok"``, ``"accent"``...).
A component that keeps a colour (a pill, an icon, an inline stylesheet) re-resolves it with ``resolve()``
in its ``apply_theme()`` method; ``app/ui/styles/theme_manager.py`` swaps the palette and calls
``apply_theme()`` on every live widget. See .specclaw/changes/001-dark-light-theme/design.md.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.config import ThemeMode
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
    on_accent: str = "#ffffff"  # text/icons on an accent-filled button
    toggle_off: str = "#373d49"  # a toggle switch's track when off (Dark: same as border_strong)
    shadow: str = "#0b000000"  # the chat popup's soft drop shadow (#AARRGGBB: black at alpha 11), both themes


# The defaults ARE the original dark look; tests pin these values (Dark must not change).
DARK_PALETTE = Palette()

# Designed for light backgrounds, not inverted. Every text colour is >= 4.5:1 (WCAG AA) on bg, surface and
# surface_alt, white on the accent is 5.5:1, the off toggle track 3:1 (see tests/test_theme.py).
LIGHT_PALETTE = Palette(
    bg="#f5f6f8",
    surface="#ffffff",
    surface_alt="#f6f8fa",
    surface_hover="#eaeef2",
    border="#d8dee4",
    border_strong="#c2c9d1",
    text="#1f2328",
    text_muted="#4f5761",
    text_faint="#626a74",
    accent="#1a63d6",
    accent_hover="#1756be",
    accent_pressed="#134a9f",
    accent_soft="rgba(26, 99, 214, 0.12)",
    violet="#6f4fd1",
    violet_soft="rgba(111, 79, 209, 0.12)",
    ok="#1a7f37",
    warning="#8a5c00",
    error="#c62a33",
    neutral="#5f6873",
    demo="#8a5c00",
    on_accent="#ffffff",
    toggle_off="#8c959f",
    shadow="#0b000000",
)

_active: Palette = DARK_PALETTE


class ThemeColor(str):
    """A palette colour that remembers its role, so it always means the *active* palette's colour for that role.

    It is a ``str``, so it works anywhere a colour string does. When the token is the one being operated on, the
    operation uses the active colour: ``str()``, f-strings, ``%``, ``==``/``!=``/``<`` (either side), ``+``
    (either side), slicing, ``len``, iteration, ``x in token`` and every ``str`` method called *on the token*
    (``token.startswith(...)``, ``token.lstrip(...)``, ``token.join(...)``), including tokens passed to those
    methods as arguments or keyword arguments. A token kept from before a theme switch (``STATE_COLORS``, a
    widget's stored colour) therefore never compares or concatenates as the old colour.

    It is **not hashable**: a token cannot be a set member or a dict key. Its value changes at a switch, and a
    hash must not, so a stored token would silently go missing from its container. Use ``resolve(token)`` (a
    plain string) or the role name as the key instead.

    **Design rule -- resolve() before handing a token to anything else.** Underneath, a token is the ``str`` it
    was created as: the colour of the palette active when it was read. Python cannot redirect code that reads
    those characters itself rather than asking the token, so a *stored* token passed as an argument to it sees the
    old colour after a switch:

    - Qt and other C code: ``QColor(token)``, pens, ``setStyleSheet(token)``, ``re``, ``json``;
    - a plain string's methods and operators: ``css.replace(token, x)``, ``css.find(token)``, ``token in css``,
      ``css.split(token)``, and the items of ``"sep".join([token])``.

    Pass the token through ``resolve()`` (a plain ``str``) or an f-string first. tests/test_theme.py pins this
    rule, and its AST check fails when a stored token reaches a Qt colour call without ``resolve()``. (A token that
    was not a ``str`` would avoid the rule, but every colour argument in the UI would have to change: see
    design.md, decision 1, and the review follow-ups.)
    """

    __slots__ = ("role",)

    def __new__(cls, value: str, role: str) -> ThemeColor:
        color = super().__new__(cls, value)
        color.role = role
        return color

    def __str__(self) -> str:
        return getattr(_active, self.role)

    def __format__(self, spec: str) -> str:
        return format(getattr(_active, self.role), spec)

    def __repr__(self) -> str:
        return f"ThemeColor({self.role!r}: {getattr(_active, self.role)!r})"

    __hash__ = None  # type: ignore[assignment]  # its value follows the palette; a hash must never change

    def __radd__(self, other: str) -> str:  # "x" + token: str has no __radd__, so this subclass method runs first
        return other + getattr(_active, self.role)

    def __getnewargs__(self) -> tuple[str, str]:  # copy/pickle: rebuild with the active colour and the role
        return getattr(_active, self.role), self.role


def _current(value: object) -> object:
    return getattr(_active, value.role) if isinstance(value, ThemeColor) else value


def _on_active_colour(name: str):  # noqa: ANN202
    method = getattr(str, name)

    def call(self: ThemeColor, *args: object, **kwargs: object) -> object:
        return method(getattr(_active, self.role), *map(_current, args),
                      **{key: _current(value) for key, value in kwargs.items()})

    call.__name__ = call.__qualname__ = name
    call.__doc__ = method.__doc__
    return call


# Every other str operation (==, <, +, [i], len, in, iteration, %, and all methods) runs on the active colour.
_NOT_REDIRECTED = {
    "__new__", "__init__", "__init_subclass__", "__subclasshook__", "__class__", "__getattribute__", "__setattr__",
    "__delattr__", "__dir__", "__sizeof__", "__reduce__", "__reduce_ex__", "__getstate__", "__getnewargs__",
    "__str__", "__format__", "__repr__", "__hash__", "__radd__",
}
for _name in dir(str):
    if _name not in _NOT_REDIRECTED and callable(getattr(str, _name)):
        setattr(ThemeColor, _name, _on_active_colour(_name))
del _name


class _ActivePalette:
    """``PALETTE``: read-only view of the active palette whose attributes are ``ThemeColor`` tokens."""

    __slots__ = ()

    def __getattr__(self, name: str) -> ThemeColor:
        return ThemeColor(getattr(_active, name), name)

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("PALETTE is read-only; switch themes with set_active_palette()")


PALETTE = _ActivePalette()


def active_palette() -> Palette:
    return _active


def set_active_palette(palette: Palette) -> None:
    """Make ``palette`` the one every ``PALETTE.x`` / ``resolve()`` reads. Re-theming live widgets is the
    ThemeManager's job; this only changes the values."""
    global _active
    _active = palette


def resolve(color: str) -> str:
    """The colour to paint now: a ``ThemeColor`` gives its role in the active palette, a plain string itself."""
    role = getattr(color, "role", None)
    return getattr(_active, role) if role else str(color)


def effective_theme(mode: ThemeMode | str, windows_scheme: str) -> Palette:
    """The palette for the ``theme`` setting (a ``ThemeMode``) and the scheme Windows reports
    (``light``/``dark``/``unknown``). Match Windows uses Light only when Windows says Light: Dark otherwise."""
    if mode == ThemeMode.LIGHT:
        return LIGHT_PALETTE
    if mode == ThemeMode.DARK:
        return DARK_PALETTE
    return LIGHT_PALETTE if windows_scheme == "light" else DARK_PALETTE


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
    """``#rrggbb`` (or a ``ThemeColor``, resolved in the active palette) → ``rgba(r, g, b, alpha)``."""
    h = resolve(hex_color).lstrip("#")
    r, g, b = (int(h[i : i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r}, {g}, {b}, {alpha})"


def build_stylesheet(p: Palette | None = None) -> str:
    """The global stylesheet for ``p`` (default: the active palette)."""
    p = p or _active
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
