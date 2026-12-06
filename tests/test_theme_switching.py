"""Live theme switching across the whole running UI (AC-4, AC-5, AC-6), both directions, plus Match Windows.

The app is built like the real one (AppShell: dashboard with every page, the chat popup, the launcher) with a
real offline diagnosis and fix card in the popup. Switching must update every widget in place: afterwards no
widget's stylesheet may still carry a colour that only the other theme uses.
"""

from __future__ import annotations

import logging
import re
from collections import Counter
from collections.abc import Iterator
from dataclasses import asdict

import pytest
import shiboken6
from PySide6.QtCore import QObject, QSize, Qt, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QAbstractButton, QApplication, QComboBox, QLabel, QMenu, QWidget

from app.config import ThemeMode
from app.core.orchestrator import AppContext
from app.ui.components.chart import LineChart, apply_chart_defaults
from app.ui.components.common import IconLabel
from app.ui.components.toggle import ToggleSwitch
from app.ui.icons import clear_icon_cache
from app.ui.services import PageKey
from app.ui.styles.theme import DARK_PALETTE, LIGHT_PALETTE, Palette, active_palette, build_stylesheet
from app.ui.styles import theme_manager as theme_manager_module
from app.ui.styles.theme_manager import ThemeManager

pytestmark = pytest.mark.gui


class FakeStyleHints(QObject):
    """Stands in for QStyleHints: what Windows reports, and the app's override (setColorScheme)."""

    colorSchemeChanged = Signal(Qt.ColorScheme)  # noqa: N815 — Qt's name

    def __init__(self, windows: Qt.ColorScheme = Qt.ColorScheme.Unknown) -> None:
        super().__init__()
        self.windows = windows
        self.override: Qt.ColorScheme | None = None

    def colorScheme(self) -> Qt.ColorScheme:  # noqa: N802
        return self.override if self.override is not None else self.windows

    def setColorScheme(self, scheme: Qt.ColorScheme) -> None:  # noqa: N802
        self.override = scheme

    def unsetColorScheme(self) -> None:  # noqa: N802
        self.override = None

    def windows_switches_to(self, scheme: Qt.ColorScheme) -> None:
        self.windows = scheme
        self.colorSchemeChanged.emit(scheme)


def _only_in(palette: Palette, other: Palette) -> list[str]:
    """Colour strings (as they appear in stylesheets) that ``palette`` uses and ``other`` doesn't."""
    theirs = set(asdict(other).values())
    out: list[str] = []
    for value in asdict(palette).values():
        if value in theirs:
            continue
        if value.startswith("#"):
            r, g, b = (int(value[i:i + 2], 16) for i in (1, 3, 5))
            out += [value.lower(), f"rgba({r}, {g}, {b},"]  # the colour itself and any tint() of it
        else:
            out.append(value[: value.rindex(",") + 1])  # an rgba token, without its alpha
    return out


def _widgets(shell) -> list[QWidget]:  # noqa: ANN001
    tops = [shell.dashboard, shell.popup, shell.launcher]
    return [w for top in tops for w in (top, *top.findChildren(QWidget))]


def _leftovers(shell, stale: Palette, current: Palette) -> list[str]:  # noqa: ANN001
    needles = _only_in(stale, current)
    found = []
    for w in _widgets(shell):
        css = re.sub(r"\s+", " ", w.styleSheet().lower())
        found += [f"{type(w).__name__}#{w.objectName()}: {n}" for n in needles if n in css]
    return found


def _same_in_both_themes(color: object) -> bool:
    """An icon colour both palettes share (on_accent white): nothing to re-colour, so Qt may reuse it."""
    role = color[5:] if isinstance(color, str) and color.startswith("role:") else getattr(color, "role", None)
    return bool(role) and getattr(DARK_PALETTE, role) == getattr(LIGHT_PALETTE, role)


def _icon_keys(shell) -> dict[int, tuple[str, int]]:  # noqa: ANN001
    """Icons whose colour differs between the themes, by widget: (description, rendered icon's cache key)."""
    keys = {}
    for w in _widgets(shell):
        if w.property("themeIcon") and not _same_in_both_themes(w.property("themeIconColor")):
            keys[id(w)] = (f"{type(w).__name__}:{w.property('themeIcon')}", w.icon().cacheKey())
        elif isinstance(w, IconLabel) and not _same_in_both_themes(w._color):  # noqa: SLF001
            keys[id(w)] = (f"IconLabel:{w._name}", w.pixmap().cacheKey())  # noqa: SLF001
    return keys


# Images meant to look the same in both themes: the brand logo (the app icon file, as on the title bar).
_SAME_IN_BOTH_THEMES = {"QLabel:Unstuck logo"}


def _ink(picture: QIcon | QPixmap) -> str | None:
    """The colour a picture is drawn in: its most common fully opaque pixel, or None if it draws nothing opaque
    (a blank spacer icon). Comparing ink, not cache keys, proves an icon was re-coloured, not merely set again."""
    image = (picture.pixmap(QSize(24, 24)) if isinstance(picture, QIcon) else picture).toImage()
    counts = Counter(c.name() for c in (image.pixelColor(x, y) for x in range(image.width())
                                        for y in range(image.height())) if c.alpha() == 255)
    return counts.most_common(1)[0][0] if counts else None


def _role_of(color: object) -> str | None:
    if isinstance(color, str) and color.startswith("role:"):
        return color[5:]
    return getattr(color, "role", None)


def _every_image(shell) -> dict[tuple[int, str], tuple[str, str | None, str | None]]:  # noqa: ANN001
    """Every button icon, label image, combo-box item icon and action/menu icon, tagged for re-theming or not:
    (description, ink colour, palette role if known). Menus are opened first (aboutToShow), as a user would."""
    images = {}
    widgets = _widgets(shell)
    for menu in [w for w in widgets if isinstance(w, QMenu)]:
        menu.aboutToShow.emit()
    for w in widgets:
        name = w.property("themeIcon") or getattr(w, "_name", "") or w.objectName() or w.accessibleName()
        if isinstance(w, QAbstractButton) and not w.icon().isNull():
            images[(id(w), "")] = (f"{type(w).__name__}:{name}", _ink(w.icon()), _role_of(w.property("themeIconColor")))
        elif isinstance(w, QLabel) and w.pixmap() is not None and not w.pixmap().isNull():
            images[(id(w), "")] = (f"{type(w).__name__}:{name}", _ink(w.pixmap()), _role_of(getattr(w, "_color", None)))
        if isinstance(w, QComboBox):
            for i in range(w.count()):
                if not w.itemIcon(i).isNull():
                    images[(id(w), f"item{i}")] = (f"QComboBox:{name}:{w.itemText(i)}", _ink(w.itemIcon(i)), None)
        for action in w.actions():
            if not action.icon().isNull():
                images[(id(action), "")] = (f"QAction:{action.text()}", _ink(action.icon()), None)
    return images


@pytest.fixture
def hints() -> FakeStyleHints:
    return FakeStyleHints()


@pytest.fixture
def shell(qtbot, ctx: AppContext, fake_backend, hints: FakeStyleHints) -> Iterator:  # noqa: ANN001
    from app.ui.shell import AppShell

    app = QApplication.instance()
    original_css = app.styleSheet()
    manager = ThemeManager(app, ctx, style_hints=hints)
    manager.apply()  # Match Windows, Windows says nothing: Dark (the start state)
    ctx.start_monitoring()
    ctx.engine.min_sampling_s = 0
    ctx.engine.evidence_wait_s = 0
    s = AppShell(ctx, quit_app=lambda: None, tray_available=False)
    s.theme = manager
    s.dashboard.live_timer.stop()
    for widget in (s.dashboard, s.popup, s.launcher):
        qtbot.addWidget(widget)
    s.dashboard.resize(1280, 820)
    s.dashboard.show()
    for key in s.dashboard.pages:  # build every page's content
        s.dashboard.navigate(key, animate=False)
    s.dashboard.navigate(PageKey.OVERVIEW, animate=False)

    # A real offline diagnosis with its dry-run fix card in the popup.
    fake_backend.procs[0] = fake_backend.procs[0].__class__(
        pid=10, name="Teams.exe", cpu_percent=400.0, rss_bytes=900 * 1024**2, memory_percent=5.5)
    fake_backend.cpu = 96.0
    for _ in range(8):
        ctx.monitoring.tick()
    s.popup.set_pinned(True)
    s.open_chat()
    page = s.popup.assistant
    page.input.setPlainText("My laptop is very slow")
    page.send_current()
    qtbot.waitUntil(lambda: bool(page.action_cards) and not page.busy, timeout=5000)
    yield s
    s.quit()
    manager.dispose()
    app.setStyleSheet(original_css)
    clear_icon_cache()
    apply_chart_defaults()


def test_dark_to_light_and_back_updates_every_widget_in_place(qtbot, shell, ctx: AppContext) -> None:  # noqa: ANN001
    """AC-4 (+FR-8): saved through Settings, the whole app re-themes in place, in both directions."""
    assert active_palette() is DARK_PALETTE and _leftovers(shell, LIGHT_PALETTE, DARK_PALETTE) == []
    shell.popup.hide()  # hidden windows are re-themed too
    objects = (shell.dashboard, shell.popup, shell.launcher, dict(shell.dashboard.pages))
    cards = list(shell.popup.assistant.action_cards)
    icons_dark = _icon_keys(shell)
    applied: list[Palette] = []
    shell.theme.theme_applied.connect(applied.append)

    settings = shell.dashboard.pages[PageKey.SETTINGS]  # the real path: Settings > Theme > Save changes
    shell.dashboard.navigate(PageKey.SETTINGS, animate=False)
    settings.theme_combo.setCurrentIndex(settings.theme_combo.findData(ThemeMode.LIGHT))
    qtbot.mouseClick(settings.save_button, Qt.MouseButton.LeftButton)

    assert applied == [LIGHT_PALETTE] and active_palette() is LIGHT_PALETTE
    assert QApplication.instance().styleSheet() == build_stylesheet(LIGHT_PALETTE)
    assert _leftovers(shell, DARK_PALETTE, LIGHT_PALETTE) == []
    icons_light = _icon_keys(shell)
    unchanged = [icons_dark[k][0] for k in icons_dark if k in icons_light and icons_light[k] == icons_dark[k]]
    assert icons_light and unchanged == [], unchanged
    for chart in shell.dashboard.findChildren(LineChart):
        assert chart.getPlotItem().getAxis("left").pen().color().name() == LIGHT_PALETTE.border
    assert (shell.dashboard, shell.popup, shell.launcher, dict(shell.dashboard.pages)) == objects
    assert shell.popup.assistant.action_cards == cards  # the conversation is untouched

    ctx.update_preferences({"theme": "dark"})  # and back
    assert applied == [LIGHT_PALETTE, DARK_PALETTE]
    assert QApplication.instance().styleSheet() == build_stylesheet(DARK_PALETTE)
    assert _leftovers(shell, LIGHT_PALETTE, DARK_PALETTE) == []
    for chart in shell.dashboard.findChildren(LineChart):
        assert chart.getPlotItem().getAxis("left").pen().color().name() == DARK_PALETTE.border


def test_every_icon_and_image_is_re_drawn_after_a_switch(shell, ctx: AppContext) -> None:  # noqa: ANN001
    """Not only the icons tagged for re-theming: any button icon or label image anywhere that is still the
    same picture after a switch is a missed conversion, unless its colour is one both themes share."""
    before = _every_image(shell)
    ctx.update_preferences({"theme": "light"})
    after = _every_image(shell)

    def shared(role: str | None) -> bool:
        return bool(role) and getattr(DARK_PALETTE, role) == getattr(LIGHT_PALETTE, role)

    stale = sorted(desc for k, (desc, ink, role) in before.items()
                   if k in after and ink is not None and after[k][1] == ink and not shared(role)
                   and desc not in _SAME_IN_BOTH_THEMES)
    wrong = sorted(f"{desc}: {ink} is not {role} {getattr(LIGHT_PALETTE, role)}"
                   for desc, ink, role in after.values() if role and ink and ink != getattr(LIGHT_PALETTE, role))
    assert len([v for v in before.values() if v[1]]) > 20 and stale == [], stale
    assert wrong == [], wrong  # a tagged icon is drawn in exactly its role's Light colour


def test_agent_step_marks_take_tokens_or_plain_colours(qtbot) -> None:  # noqa: ANN001
    """A mark given a palette token follows a switch; one given a plain colour keeps it (and never crashes)."""
    from app.ui.components.agent_steps import AgentSteps
    from app.ui.styles.theme import PALETTE, resolve, set_active_palette

    steps = AgentSteps("Investigating…")
    qtbot.addWidget(steps)
    AgentSteps._color_mark(steps.title_mark, PALETTE.ok)  # noqa: SLF001
    set_active_palette(LIGHT_PALETTE)
    steps.apply_theme()
    assert steps.title_mark.styleSheet() == f"color: {LIGHT_PALETTE.ok};"  # a token follows the switch

    AgentSteps._color_mark(steps.title_mark, resolve(PALETTE.violet))  # noqa: SLF001 -- a plain str
    set_active_palette(DARK_PALETTE)
    steps.apply_theme()
    assert steps.title_mark.styleSheet() == f"color: {LIGHT_PALETTE.violet};"  # a plain colour is kept as given


def test_painted_widgets_repaint_in_the_new_theme(shell, ctx: AppContext) -> None:  # noqa: ANN001
    """Custom-painted widgets read the palette while painting: an off toggle's track follows the theme."""
    toggle = next(t for t in shell.dashboard.pages[PageKey.SETTINGS].findChildren(ToggleSwitch)
                  if not t.isChecked() and t.isEnabled())
    toggle.resize(44, 24)

    def track() -> str:
        img = toggle.grab().toImage()
        return img.pixelColor(img.width() - 5, img.height() // 2).name()

    assert track() == DARK_PALETTE.toggle_off
    ctx.update_preferences({"theme": "light"})
    assert track() == LIGHT_PALETTE.toggle_off


def test_switching_keeps_what_the_user_was_doing(shell, ctx: AppContext) -> None:  # noqa: ANN001
    """AC-5: the current page, the chat, and an unsaved Settings field survive a switch."""
    shell.dashboard.navigate(PageKey.HEALTH, animate=False)
    settings = shell.dashboard.pages[PageKey.SETTINGS]
    settings.network_host_edit.setText("typed.example")  # not saved
    page = shell.popup.assistant
    messages = page.column_widget.findChildren(QWidget)

    ctx.update_preferences({"theme": "light"})

    assert shell.dashboard.current is PageKey.HEALTH
    assert settings.network_host_edit.text() == "typed.example"
    assert page.column_widget.findChildren(QWidget) == messages
    assert page.input.toPlainText() == ""


def test_saving_other_settings_does_not_re_theme(shell, ctx: AppContext) -> None:  # noqa: ANN001
    applied: list[Palette] = []
    shell.theme.theme_applied.connect(applied.append)
    ctx.update_preferences({"verification_window_s": 45})
    assert applied == [] and active_palette() is DARK_PALETTE


def test_match_windows_follows_windows_and_explicit_choices_do_not(shell, ctx: AppContext,  # noqa: ANN001
                                                                    hints: FakeStyleHints) -> None:
    """AC-6: with Match Windows a Windows change re-themes the running app; with Light/Dark it doesn't."""
    assert ctx.settings.theme is ThemeMode.SYSTEM and hints.override is None
    hints.windows_switches_to(Qt.ColorScheme.Light)
    assert active_palette() is LIGHT_PALETTE and _leftovers(shell, DARK_PALETTE, LIGHT_PALETTE) == []
    hints.windows_switches_to(Qt.ColorScheme.Dark)
    assert active_palette() is DARK_PALETTE

    ctx.update_preferences({"theme": "dark"})
    assert hints.override is Qt.ColorScheme.Dark  # title bars and dialogs follow the app, not Windows
    hints.windows_switches_to(Qt.ColorScheme.Light)
    assert active_palette() is DARK_PALETTE

    ctx.update_preferences({"theme": "light"})
    assert hints.override is Qt.ColorScheme.Light and active_palette() is LIGHT_PALETTE
    hints.windows_switches_to(Qt.ColorScheme.Dark)
    assert active_palette() is LIGHT_PALETTE

    ctx.update_preferences({"theme": "system"})  # back to following Windows (which now says Dark)
    assert hints.override is None and active_palette() is DARK_PALETTE


def test_a_saved_theme_is_applied_at_start_before_any_window(qtbot, ctx: AppContext) -> None:  # noqa: ANN001
    """FR-2 at startup: what was saved last time is in effect before the first window is built."""
    app = QApplication.instance()
    original_css = app.styleSheet()
    ctx.update_preferences({"theme": "light"})  # saved in an earlier session
    manager = ThemeManager(app, ctx, style_hints=FakeStyleHints(Qt.ColorScheme.Dark))
    try:
        manager.apply()
        assert active_palette() is LIGHT_PALETTE and app.styleSheet() == build_stylesheet(LIGHT_PALETTE)
    finally:
        manager.dispose()
        app.setStyleSheet(original_css)
        clear_icon_cache()
        apply_chart_defaults()


# Every way UI code can hard-code a colour: hex in all of Qt's forms (#rgb, #rrggbb, #aarrggbb, #rrrgggbbb,
# #rrrrggggbbbb), rgb()/rgba()/hsl()/hsla(), a colour name Qt knows (as a string or in a stylesheet value),
# QColor built from numbers, and Qt.GlobalColor members. "transparent" is no colour, so it is allowed.
_HEX_OR_FUNCTION = re.compile(
    r"#(?:[0-9a-fA-F]{12}|[0-9a-fA-F]{9}|[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b|\b(?:rgba?|hsla?)\(")
_NOT_A_COLOUR = {"transparent"}
_QCOLOR_FROM_NUMBERS = {"QColor", "fromRgb", "fromRgbF", "fromRgba", "fromRgba64", "fromHsv", "fromHsvF", "fromHsl",
                        "fromHslF", "fromCmyk", "fromCmykF"}  # QColor(...), QtGui.QColor(...), QColor.fromX(...)
_PG_COLOUR_CALLS = {"mkColor", "mkPen", "mkBrush"}  # pyqtgraph also takes (r, g, b) tuples and a number


def colour_literals(source: str) -> list[int]:
    """Line numbers of colours written into ``source`` instead of taken from the palette."""
    import ast

    from PySide6.QtGui import QColor

    names = {n.lower() for n in QColor.colorNames()} - _NOT_A_COLOUR
    in_css = re.compile(  # a colour name in a colour property's value, the last declaration included: "color: gray"
        r"(?:^|[;{\s])(?:[a-z-]*color|background|border(?:-[a-z]+)*|outline|selection-[a-z-]+)\s*:[^;{}:]*\b(?:"
        + "|".join(sorted(names, key=len, reverse=True)) + r")\b[^;{}:]*(?:[;}]|$)", re.IGNORECASE)
    lines = {n for n, line in enumerate(source.splitlines(), 1) if _HEX_OR_FUNCTION.search(line)}
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if node.value.strip().lower() in names or in_css.search(node.value):
                lines.add(node.lineno)
        elif isinstance(node, ast.Call) and node.args:
            name = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
            first = node.args[0]
            numeric = isinstance(first, ast.Constant) and isinstance(first.value, int | float) \
                and not isinstance(first.value, bool)
            numbers = isinstance(first, ast.Tuple | ast.List) and first.elts and all(
                isinstance(e, ast.Constant) and isinstance(e.value, int | float) for e in first.elts)
            if (name in _QCOLOR_FROM_NUMBERS and numeric) or (name in _PG_COLOUR_CALLS and (numeric or numbers)):
                lines.add(node.lineno)
        elif isinstance(node, ast.Attribute) and node.attr.lower() in names and (
                ast.unparse(node.value) in {"Qt", "Qt.GlobalColor", "QtCore.Qt.GlobalColor"}):
            lines.add(node.lineno)
    return sorted(lines)


@pytest.mark.parametrize(("source", "is_colour"), [
    ('css = "color: #fff;"', True),
    ('c = QColor("#1a2b3c")', True),
    ('css = "background: #1a2b3c80;"', True),  # 8 digits: #aarrggbb
    ('c = "#123456789"', True),  # 9 digits: #rrrgggbbb
    ('c = "#123456789abc"', True),  # 12 digits: #rrrrggggbbbb
    ('pen = "#ABC"', True),
    ('css = "rgba(0, 0, 0, 0.5)"', True),
    ('css = "hsl(120, 50%, 50%)"', True),
    ('fill("white")', True),
    ('c = QColor("red")', True),  # any colour name Qt knows, not only white and black
    ('css = "border: 1px solid gray;"', True),  # a name as a stylesheet value
    ("c = QColor(255, 255, 255)", True),
    ("c = QColor(0, 0, 0, 11)", True),
    ("pix.fill(Qt.GlobalColor.white)", True),
    ('w.setStyleSheet("color: gray")', True),  # the last declaration, no ";"
    ('css = f"background: {x}; border: 1px solid gray"', True),  # the tail of an f-string
    ("c = QtGui.QColor(255, 255, 255)", True),
    ("c = QColor.fromRgb(255, 0, 0)", True),
    ("c = QColor.fromHsv(120, 255, 255)", True),
    ("c = QColor.fromRgbF(1.0, 0.0, 0.0)", True),
    ("pen = pg.mkPen((255, 0, 0))", True),
    ("pen = pg.mkColor([255, 0, 0])", True),
    ("pen = pg.mkPen(resolve(PALETTE.border), width=2)", False),
    ("pix.fill(Qt.GlobalColor.transparent)", False),  # not a colour
    ('css = "background: transparent;"', False),
    ("# a comment", False),
    ('t = "ticket #12"', False),
    ('t = "#abcd" ', False),
    ('css = f"color: {PALETTE.text};"', False),
    ("c = QColor(PALETTE.shadow)", False),
    ('label = "Red alert"', False),  # a word in text, not a colour value
    ('"""Poll the monitor: set the dot, and glow red when it stays red."""', False),  # prose with a colon
])
def test_the_colour_literal_check_catches_every_form(source: str, is_colour: bool) -> None:
    assert bool(colour_literals(source)) is is_colour


def test_no_colour_literals_outside_the_theme_module() -> None:
    """AC-9 / NFR-6: every colour in the UI comes from the palette, so both themes reach it."""
    from pathlib import Path

    ui = Path(__file__).resolve().parent.parent / "app" / "ui"
    offenders = [f"{path.relative_to(ui)}:{n}" for path in sorted(ui.rglob("*.py")) if path.name != "theme.py"
                 for n in colour_literals(path.read_text(encoding="utf-8"))]
    assert offenders == []


def test_one_broken_widget_is_logged_and_every_other_widget_still_switches(
        qtbot, ctx: AppContext, monkeypatch, caplog) -> None:  # noqa: ANN001
    """A deleted widget is skipped quietly; a component whose apply_theme() fails is logged and the walk goes
    on, so one bug never leaves the rest of the UI in the old theme."""

    class Broken(QWidget):
        def apply_theme(self) -> None:
            raise RuntimeError("component bug")

    class Good(QWidget):
        themed = 0

        def apply_theme(self) -> None:
            self.themed += 1

    deleted, broken, good = QWidget(), Broken(), Good()
    walk = [deleted, broken, good]
    shiboken6.delete(deleted)  # gone on the C++ side, still in the list being walked
    app = QApplication.instance()
    original_css = app.styleSheet()
    manager = ThemeManager(app, ctx, style_hints=FakeStyleHints())
    applied: list[Palette] = []
    manager.theme_applied.connect(applied.append)
    only_these = type("OnlyTheseWidgets", (), {"allWidgets": staticmethod(lambda: walk)})
    monkeypatch.setattr(theme_manager_module, "QApplication", only_these)
    caplog.set_level(logging.WARNING, logger=theme_manager_module.__name__)
    try:
        ctx.update_preferences({"theme": "light"})
        assert good.themed == 1  # the widget after the broken one was still re-themed
        assert active_palette() is LIGHT_PALETTE
        assert applied == []  # a partial walk is not reported as an applied theme
        messages = [r.getMessage() for r in caplog.records]
        assert "A widget could not be re-themed" in messages
        assert "Theme partly applied: 1 widget(s) could not be re-themed" in messages
        assert "Theme applied" not in messages
        assert any(r.exc_info and r.exc_info[0] is RuntimeError for r in caplog.records)
        manager.apply()  # a failed walk is not marked done: the next apply (a save, Windows) walks again
        assert good.themed == 2
    finally:
        manager.dispose()
        app.setStyleSheet(original_css)
        clear_icon_cache()
        apply_chart_defaults()
        broken.deleteLater()
        good.deleteLater()
