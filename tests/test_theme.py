"""Theme palettes and colour tokens (Qt-free): Dark is unchanged, Light is accessible, tokens follow a switch."""

from __future__ import annotations

import copy
import pickle
from collections.abc import Callable
from dataclasses import asdict, fields

import pytest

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
    """AC-7: every original colour is pinned; the two new tokens reuse existing Dark values."""
    dark = asdict(DARK_PALETTE)
    assert {k: dark[k] for k in ORIGINAL_DARK} == ORIGINAL_DARK
    assert dark["on_accent"] == "#ffffff"  # the white used on accent buttons and the toggle knob
    assert dark["toggle_off"] == ORIGINAL_DARK["border_strong"]  # the toggle's off track as before
    assert set(dark) == set(ORIGINAL_DARK) | {"on_accent", "toggle_off"}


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
    assert effective_theme("system", "light") is LIGHT_PALETTE
    assert effective_theme("system", "dark") is DARK_PALETTE
    assert effective_theme("system", "unknown") is DARK_PALETTE
    for scheme in ("light", "dark", "unknown"):
        assert effective_theme("light", scheme) is LIGHT_PALETTE
        assert effective_theme("dark", scheme) is DARK_PALETTE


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
    ("hash", hash),
    ("dict lookup by colour", lambda c: {c: "hit"}.get(LIGHT_PALETTE.ok)),
    ("set membership", lambda c: LIGHT_PALETTE.ok in {c}),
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


def test_a_token_still_repr_s_its_role_and_resolves_for_qt() -> None:
    """The role stays visible in logs, and resolve() still hands Qt a plain string."""
    stored = PALETTE.accent
    set_active_palette(LIGHT_PALETTE)
    assert repr(stored) == f"ThemeColor('accent': '{LIGHT_PALETTE.accent}')"
    resolved = resolve(stored)
    assert type(resolved) is str and resolved == LIGHT_PALETTE.accent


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
