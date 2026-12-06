"""Theme palettes and colour tokens (Qt-free): Dark is unchanged, Light is accessible, tokens follow a switch."""

from __future__ import annotations

import ast
import copy
import pickle
from collections.abc import Callable
from dataclasses import asdict, fields
from pathlib import Path

import pytest

from app.config import ThemeMode
from app.core.models import HealthState
from app.ui.styles.theme import (
    DARK_PALETTE,
    LIGHT_PALETTE,
    PALETTE,
    STATE_COLORS,
    Palette,
    ThemeColor,
    active_palette,
    build_stylesheet,
    effective_theme,
    resolve,
    set_active_palette,
    tint,
)

# The original dark look, value by value (AC-7). Changing any of these changes Dark Mode.
ORIGINAL_DARK = {
    "bg": "#121418", "surface": "#1a1d23", "surface_alt": "#20242c", "surface_hover": "#262b34",
    "border": "#2a2f38", "border_strong": "#373d49", "text": "#e7e9ee", "text_muted": "#9ba3b0",
    "text_faint": "#6b7380", "accent": "#4c8dff", "accent_hover": "#6aa1ff", "accent_pressed": "#3a74db",
    "accent_soft": "rgba(76, 141, 255, 0.14)", "violet": "#9b87f5", "violet_soft": "rgba(155, 135, 245, 0.14)",
    "ok": "#3fb950", "warning": "#d29922", "error": "#f85149", "neutral": "#6e7681", "demo": "#e3b341",
}


def _luminance(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    channels = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a: str, b: str) -> float:
    """WCAG 2.1 contrast ratio between two #rrggbb colours."""
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def blend(fg: str, bg: str, alpha: float) -> str:
    f = [int(fg.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)]
    b = [int(bg.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)]
    return "#" + "".join(f"{round(alpha * x + (1 - alpha) * y):02x}" for x, y in zip(f, b, strict=True))


def test_dark_palette_is_the_original_look_unchanged() -> None:
    """AC-7: every original colour is pinned; the new tokens reuse values Dark already painted."""
    dark = asdict(DARK_PALETTE)
    assert {k: dark[k] for k in ORIGINAL_DARK} == ORIGINAL_DARK
    assert dark["on_accent"] == "#ffffff"  # the white used on accent buttons and the toggle knob
    assert dark["toggle_off"] == ORIGINAL_DARK["border_strong"]  # the toggle's off track as before
    assert dark["shadow"] == "#0b000000"  # the popup's shadow, QColor(0, 0, 0, 11) before (#AARRGGBB)
    assert set(dark) == set(ORIGINAL_DARK) | {"on_accent", "toggle_off", "shadow"}


def test_light_palette_has_every_token_and_is_not_an_inversion() -> None:
    assert [f.name for f in fields(LIGHT_PALETTE)] == [f.name for f in fields(DARK_PALETTE)]
    light = asdict(LIGHT_PALETTE)
    assert light["bg"] != DARK_PALETTE.bg and _luminance(light["bg"]) > 0.85  # light page
    assert _luminance(light["text"]) < 0.03  # near-black text


@pytest.mark.parametrize("surface", ["bg", "surface", "surface_alt"])
@pytest.mark.parametrize(
    "token", ["text", "text_muted", "text_faint", "accent", "violet", "ok", "warning", "error", "neutral", "demo"])
def test_light_text_colours_meet_wcag_aa_on_every_surface(token: str, surface: str) -> None:
    """AC-8 / NFR-1: normal-size text needs 4.5:1."""
    ratio = contrast(getattr(LIGHT_PALETTE, token), getattr(LIGHT_PALETTE, surface))
    assert ratio >= 4.5, f"{token} on {surface}: {ratio:.2f}"


def test_light_buttons_pills_and_toggle_are_readable() -> None:
    """AC-8 / NFR-1: button text 4.5:1; pill text on its own 16 % tint 4.0:1 (Dark's pills are ~4.2:1);
    the off toggle track 3:1 (non-text UI, WCAG 1.4.11)."""
    p = LIGHT_PALETTE
    assert contrast(p.on_accent, p.accent) >= 4.5
    for token in ("accent", "violet", "ok", "warning", "error", "neutral", "demo"):
        color = getattr(p, token)
        assert contrast(color, blend(color, p.surface, 0.16)) >= 4.0, token
    assert contrast(p.toggle_off, p.surface) >= 3.0


def test_effective_theme_follows_windows_only_for_match_windows() -> None:
    """AC-6: Match Windows uses Light only when Windows says Light; explicit choices ignore Windows."""
    assert effective_theme(ThemeMode.SYSTEM, "light") is LIGHT_PALETTE
    assert effective_theme(ThemeMode.SYSTEM, "dark") is DARK_PALETTE
    assert effective_theme(ThemeMode.SYSTEM, "unknown") is DARK_PALETTE
    for scheme in ("light", "dark", "unknown"):
        assert effective_theme(ThemeMode.LIGHT, scheme) is LIGHT_PALETTE
        assert effective_theme(ThemeMode.DARK, scheme) is DARK_PALETTE
        assert effective_theme("light", scheme) is LIGHT_PALETTE  # the saved string value works the same


def test_tokens_follow_the_active_palette() -> None:
    """A colour kept from before a switch (module-level dicts, stored widget colours) re-resolves after it."""
    assert active_palette() is DARK_PALETTE
    ok = PALETTE.ok
    state_error = STATE_COLORS[HealthState.ERROR]
    assert isinstance(ok, ThemeColor) and ok.role == "ok" and ok == DARK_PALETTE.ok

    set_active_palette(LIGHT_PALETTE)
    assert resolve(ok) == LIGHT_PALETTE.ok and resolve(state_error) == LIGHT_PALETTE.error
    assert f"color: {ok};" == f"color: {LIGHT_PALETTE.ok};"  # stylesheets built now are current
    assert str(PALETTE.text) == LIGHT_PALETTE.text
    assert tint(ok, 0.5) == tint(LIGHT_PALETTE.ok, 0.5)
    assert resolve("#123456") == "#123456"  # a plain colour is left alone

    set_active_palette(DARK_PALETTE)
    assert resolve(ok) == DARK_PALETTE.ok


# Every way Python code can use a stored token (B4). Each must see the *active* colour after a switch; the
# operations are picked so the Light and Dark answers differ, so a token frozen to Dark fails every row.
_TOKEN_OPERATIONS: list[tuple[str, Callable[[str], object]]] = [
    ("str()", str),
    ("f-string", lambda c: f"color: {c};"),
    ("== active colour", lambda c: c == LIGHT_PALETTE.ok),
    ("!= other theme's colour", lambda c: c != DARK_PALETTE.ok),
    ("token + str", lambda c: c + "80"),
    ("str + token", lambda c: "background: " + c),
    ("slice", lambda c: c[1:3]),
    ("index", lambda c: c[2]),
    ("lstrip", lambda c: c.lstrip("#")),
    ("startswith", lambda c: c.startswith(LIGHT_PALETTE.ok[:3])),
    ("upper", lambda c: c.upper()),
    ("in", lambda c: LIGHT_PALETTE.ok[1:4] in c),
    ("% format", lambda c: "%s" % c),
    ("< ordering", lambda c: c < DARK_PALETTE.ok),
    ("token.join", lambda c: c.join(["a", "b"])),
    ("copy", lambda c: copy.copy(c) == LIGHT_PALETTE.ok),
    ("pickle", lambda c: pickle.loads(pickle.dumps(c)) == LIGHT_PALETTE.ok),
]


@pytest.mark.parametrize(("name", "operation"), _TOKEN_OPERATIONS, ids=[n for n, _ in _TOKEN_OPERATIONS])
def test_a_stored_token_behaves_as_the_active_colour_after_a_switch(
        name: str, operation: Callable[[str], object]) -> None:
    """B4: a token kept from before a switch has one value, the active one, for every Python operation."""
    stored = PALETTE.ok  # read while Dark is active, like STATE_COLORS or a widget's stored colour
    expected_dark = operation(DARK_PALETTE.ok)
    set_active_palette(LIGHT_PALETTE)
    expected_light = operation(LIGHT_PALETTE.ok)
    assert expected_light != expected_dark, f"{name}: the row cannot tell the themes apart"
    assert operation(stored) == expected_light, name


def test_tokens_passed_to_a_token_s_methods_follow_the_switch_positionally_and_by_keyword() -> None:
    stored, separator = PALETTE.ok, PALETTE.ok  # both read while Dark is active
    set_active_palette(LIGHT_PALETTE)
    assert stored.split(separator) == ["", ""]
    assert stored.split(sep=separator) == ["", ""]  # keyword arguments are re-resolved too


def test_design_rule_resolve_a_stored_token_before_giving_it_to_plain_strings() -> None:
    """The design rule (see ThemeColor): before a stored token is handed to code that reads its characters itself
    (a plain string's methods, join, Qt), it is passed through resolve(), which gives the active colour."""
    stored = PALETTE.ok  # read while Dark is active
    set_active_palette(LIGHT_PALETTE)
    css = f"color: {LIGHT_PALETTE.ok};"  # built now, so it holds the Light colour
    assert css.replace(resolve(stored), "X") == "color: X;" and resolve(stored) in css
    assert css.split(resolve(stored)) == ["color: ", ";"] and css.endswith(resolve(stored) + ";")
    assert ",".join([resolve(stored)]) == LIGHT_PALETTE.ok and type(resolve(stored)) is str


def test_a_token_cannot_be_kept_in_a_set_or_dict_so_it_never_goes_missing() -> None:
    """B4: a hash must not change, and a token's value does at a switch. So tokens refuse to be hashed, loudly,
    at the moment someone tries to store one, instead of silently missing from the container after a switch."""
    stored = PALETTE.ok  # read while Dark is active
    for keep in (lambda c: {c}, lambda c: {c: "x"}, lambda c: frozenset([c]), hash):
        with pytest.raises(TypeError):
            keep(stored)
    by_value, by_role = {resolve(stored): "x"}, {stored.role: "x"}  # the supported ways to key by a colour
    set_active_palette(LIGHT_PALETTE)
    assert by_value.get(DARK_PALETTE.ok) == "x" and by_role[stored.role] == "x"
    with pytest.raises(TypeError):
        _ = {stored}  # still refused after a switch


def test_a_token_still_repr_s_its_role_and_resolves_for_qt() -> None:
    """The role stays visible in logs, and resolve() still hands Qt a plain string."""
    stored = PALETTE.accent
    set_active_palette(LIGHT_PALETTE)
    assert repr(stored) == f"ThemeColor('accent': '{LIGHT_PALETTE.accent}')"
    resolved = resolve(stored)
    assert type(resolved) is str and resolved == LIGHT_PALETTE.accent


# Qt reads a str's characters directly, so a colour handed to a Qt colour call must be *current*: a literal, an
# f-string, a fresh PALETTE.x read, a Qt constant, or the result of resolve()/tint()/a Qt colour constructor. Any
# other expression (a widget attribute, a dict entry, .get(), getattr(), a loop variable, an unannotated or str
# parameter, or a name with any such assignment anywhere in the function) may be a stored token from before a
# switch, so it is flagged.
_QT_COLOUR_ARGS = {  # call name -> positions of its colour arguments
    "QColor": (0,), "QPen": (0,), "QBrush": (0,), "mkColor": (0,), "mkPen": (0,), "mkBrush": (0,),
    "setStyleSheet": (0,), "setColor": (0, 1), "setColorAt": (1,), "setForeground": (0,), "setBackground": (0,),
}
_CURRENT_CALLS = {"resolve", "tint", "usage_color", "build_stylesheet", "QColor", "QPen", "QBrush", "QLinearGradient",
                  "QRadialGradient", "lighter", "darker", "_alpha", "format", "join", "str"}
_RESOLVED_TYPES = {"QColor", "QPen", "QBrush", "QGradient", "QLinearGradient", "QRadialGradient"}
_STORED = ast.Name(id="<stored>")  # stands for a value that may be a stored token


def _call_name(call: ast.Call) -> str | None:
    return getattr(call.func, "id", None) or getattr(call.func, "attr", None)


def _is_current(node: ast.expr, assigned: dict[str, list[ast.expr]], seen: frozenset[str] = frozenset()) -> bool:
    if node is _STORED:
        return False
    if isinstance(node, ast.Constant | ast.JoinedStr):
        return True
    if isinstance(node, ast.Attribute):  # PALETTE.text, Qt.PenStyle.NoPen
        root = node
        while isinstance(root, ast.Attribute):
            root = root.value
        return isinstance(root, ast.Name) and root.id in {"PALETTE", "Qt", "QtCore", "pg"}
    if isinstance(node, ast.Call):
        return _call_name(node) in _CURRENT_CALLS
    if isinstance(node, ast.IfExp):
        return _is_current(node.body, assigned, seen) and _is_current(node.orelse, assigned, seen)
    if isinstance(node, ast.BinOp):  # "a" + f"..."
        return _is_current(node.left, assigned, seen) and _is_current(node.right, assigned, seen)
    if isinstance(node, ast.NamedExpr):
        return _is_current(node.value, assigned, seen)
    if isinstance(node, ast.Name):
        if node.id in seen:
            return True
        values = assigned.get(node.id)
        return values is not None and all(_is_current(v, assigned, seen | {node.id}) for v in values)
    return False  # module-level names (a constant of stored tokens, say), subscripts, comprehensions, anything else


def _assignments(func: ast.FunctionDef | ast.AsyncFunctionDef) -> dict[str, list[ast.expr]]:
    """Every value each local name can hold: parameters, =, :=, annotated =, +=, for targets, with ... as,
    and tuple unpacking (an element of a stored value is stored)."""
    out: dict[str, list[ast.expr]] = {}

    def bind(target: ast.expr, value: ast.expr) -> None:
        if isinstance(target, ast.Name):
            out.setdefault(target.id, []).append(value)
        elif isinstance(target, ast.Tuple | ast.List):
            values = value.elts if isinstance(value, ast.Tuple | ast.List) and len(value.elts) == len(target.elts) \
                else [_STORED] * len(target.elts)
            for t, v in zip(target.elts, values, strict=True):
                bind(t, v)
        elif isinstance(target, ast.Starred):
            bind(target.value, _STORED)

    for node in ast.walk(func):
        if isinstance(node, ast.Assign):
            for t in node.targets:
                bind(t, node.value)
        elif isinstance(node, ast.AnnAssign | ast.AugAssign) and node.value is not None:
            bind(node.target, node.value if isinstance(node, ast.AnnAssign) else _STORED)
        elif isinstance(node, ast.NamedExpr):
            bind(node.target, node.value)
        elif isinstance(node, ast.For | ast.AsyncFor | ast.comprehension):
            bind(node.target, _STORED)
        elif isinstance(node, ast.withitem) and node.optional_vars is not None:
            bind(node.optional_vars, node.context_expr)
    # A parameter holds whatever the caller passed, unless it is annotated as a Qt colour object or the function
    # replaces it (``color = resolve(color)``, the usual way to sanitise one).
    for a in [*func.args.posonlyargs, *func.args.args, *func.args.kwonlyargs]:
        if a.arg in {"self", "cls"} or a.arg in out:
            continue
        resolved = isinstance(a.annotation, ast.Name) and a.annotation.id in _RESOLVED_TYPES
        out[a.arg] = [ast.Constant(value=0) if resolved else _STORED]
    return out


def unresolved_qt_colours(source: str) -> list[int]:
    """Line numbers where something that may be a stored colour token reaches a Qt colour call unresolved."""
    lines = []
    for func in [n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)]:
        assigned = _assignments(func)
        for call in [n for n in ast.walk(func) if isinstance(n, ast.Call)]:
            positions = _QT_COLOUR_ARGS.get(_call_name(call) or "")
            if positions is None:
                continue
            args = [call.args[i] for i in positions if i < len(call.args)]
            args += [k.value for k in call.keywords if k.arg in {"color", "styleSheet"}]
            if any(not _is_current(a, assigned) for a in args):
                lines.append(call.lineno)
    return lines


@pytest.mark.parametrize(("source", "flagged"), [
    # stored shapes
    ("def f(self):\n    QColor(self._color)", True),
    ("def f(state):\n    pg.mkPen(STATE_COLORS[state], width=2)", True),
    ("def f(self, state):\n    QColor(STATE_COLORS.get(state))", True),
    ("def f(self):\n    QColor(getattr(self, '_color'))", True),
    ("def f(self):\n    c = self._color\n    QColor(c)", True),
    ("def f(self):\n    c: str = self._color\n    QColor(c)", True),
    ("def f(self):\n    if (c := self._color):\n        QColor(c)", True),
    ("def f(self):\n    a, b = self._colors\n    QColor(a)", True),
    ("def f(self):\n    for c in self._colors:\n        QColor(c)", True),
    ("def f(self):\n    c = self._color\n    QColor(c)\n    c = PALETTE.text", True),  # any assignment counts
    ("def f(self, on):\n    c = self._a if on else PALETTE.b\n    QPen(c)", True),
    ("def f(self):\n    pg.mkPen(color=self._color)", True),
    ("def f(self, color):\n    QColor(color)", True),  # a helper that may be handed a stored token
    ("def f(self, color: str):\n    pg.mkPen(color, width=2)", True),
    ("def f(self):\n    w.setStyleSheet(self._css)", True),
    ("def f(self, g):\n    g.setColorAt(0, self._color)", True),
    ("def f(self, item):\n    item.setForeground(self._color)", True),
    # current shapes
    ("def f(self):\n    QColor(resolve(self._color))", False),
    ("def f(self):\n    c = resolve(self._color)\n    QColor(c)\n    pg.mkPen(c, width=2)", False),
    ("def f(self, on):\n    c = PALETTE.a if on else PALETTE.b\n    QColor(c)", False),
    ("def f():\n    QColor(PALETTE.text)\n    QColor(0, 0, 0, 11)\n    QPen(Qt.PenStyle.NoPen)", False),
    ("def f(color: QColor):\n    QColor(color)\n    QPen(color.lighter(130))", False),
    ("def f(self, color: str):\n    color = resolve(color)\n    QColor(color)", False),
    ("def f(self):\n    self.setStyleSheet(f'color: {self._color};')\n    self.setStyleSheet('')", False),
    ("def f(self):\n    css = f'color: {self._color};'\n    self.setStyleSheet(css)", False),
    ("def f(self, g):\n    g.setColorAt(0, QColor(PALETTE.error))", False),
])
def test_the_unresolved_qt_colour_check_finds_every_stored_token_shape(source: str, flagged: bool) -> None:
    assert bool(unresolved_qt_colours(source)) is flagged


def test_no_stored_token_reaches_qt_without_resolve() -> None:
    """The one place a token cannot follow the palette by itself (C code reading the characters) is guarded."""
    ui = Path(__file__).resolve().parent.parent / "app" / "ui"
    offenders = [f"{path.relative_to(ui)}:{line}" for path in sorted(ui.rglob("*.py"))
                 for line in unresolved_qt_colours(path.read_text(encoding="utf-8"))]
    assert offenders == []


def test_palette_view_is_read_only_and_rejects_unknown_tokens() -> None:
    with pytest.raises(AttributeError):
        PALETTE.accent = "#000000"
    with pytest.raises(AttributeError):
        _ = PALETTE.no_such_token


def test_stylesheet_uses_only_the_given_palette() -> None:
    """The Light stylesheet carries no Dark-only colour, and the default is the active palette."""
    light_css = build_stylesheet(LIGHT_PALETTE)
    light_values = set(asdict(LIGHT_PALETTE).values())
    leftovers = [v for v in asdict(DARK_PALETTE).values() if v not in light_values and v in light_css]
    assert leftovers == []
    assert build_stylesheet() == build_stylesheet(DARK_PALETTE)
    set_active_palette(LIGHT_PALETTE)
    assert build_stylesheet() == light_css


def test_palette_rejects_mutation() -> None:
    with pytest.raises(AttributeError):
        DARK_PALETTE.bg = "#000000"  # type: ignore[misc]
    assert isinstance(DARK_PALETTE, Palette)
