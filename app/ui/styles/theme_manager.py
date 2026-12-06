"""Applies the Light or Dark theme to the running app, and re-applies it when the setting or Windows changes.

The ``theme`` setting is ``system`` (match Windows; Dark when Windows doesn't say), ``light`` or ``dark``. A switch
changes widgets in place -- nothing is rebuilt, so open chats, running checks and form input are kept:

1. the active palette (``theme.set_active_palette``) -- every ``PALETTE.x`` now reads it;
2. the app stylesheet;
3. Qt's colour scheme, so the Fusion palette, message boxes and Windows title bars match (for Match Windows the
   override is removed, so Qt keeps reporting what Windows uses);
4. the icon cache and chart defaults;
5. every live widget: ``apply_theme()`` where a component defines it (it re-resolves the colours it keeps),
   icons tagged by ``icons.set_themed_icon``, and a repaint for widgets that paint themselves.

Walking ``QApplication.allWidgets()`` (rather than connecting each widget to a signal) leaves nothing to
disconnect when widgets are deleted, and widgets created later simply start in the active theme.
"""

from __future__ import annotations

import logging
from typing import Any

import shiboken6
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QApplication

from app.config import ThemeMode
from app.core.events import Event, EventNames
from app.ui.styles.theme import (
    LIGHT_PALETTE,
    Palette,
    active_palette,
    build_stylesheet,
    effective_theme,
    set_active_palette,
)

logger = logging.getLogger(__name__)

_SCHEME_NAMES = {Qt.ColorScheme.Light: "light", Qt.ColorScheme.Dark: "dark"}


def retheme_widget(widget: Any) -> None:
    """Bring one live widget up to the active palette."""
    from app.ui.icons import reapply_themed_icon

    apply_theme = getattr(widget, "apply_theme", None)
    if callable(apply_theme):
        apply_theme()
    if widget.property("themeIcon"):
        reapply_themed_icon(widget)
    widget.update()


class ThemeManager(QObject):
    """Owns the app's theme. Create it after ``bootstrap()`` and call ``apply()`` before building windows."""

    theme_applied = Signal(object)  # the Palette now in use; only after *every* widget was re-themed
    _theme_setting_changed = Signal()  # queued to the UI thread if a save ever happens elsewhere

    def __init__(self, app: QApplication, ctx: Any, *, style_hints: Any = None) -> None:
        super().__init__(app)
        self._app = app
        self._ctx = ctx
        self._hints = style_hints if style_hints is not None else app.styleHints()
        self._applied: Palette | None = None
        self._applying = False
        self._theme_setting_changed.connect(self.apply)
        self._hints.colorSchemeChanged.connect(self._windows_scheme_changed)
        self._unsubscribe = ctx.events.subscribe(EventNames.SETTINGS_CHANGED, self._settings_changed)

    # ------------------------------------------------------------------ reacting
    def _settings_changed(self, event: Event) -> None:
        if "theme" in event.payload.get("changed", ()):  # saving other settings never re-themes
            self._theme_setting_changed.emit()

    def _windows_scheme_changed(self, _scheme: object = None) -> None:
        if self._ctx.settings.theme is ThemeMode.SYSTEM:
            self.apply()

    # ------------------------------------------------------------------ applying
    def apply(self) -> None:
        """Apply the theme the settings ask for. Does nothing to widgets when the palette is unchanged."""
        if self._applying:  # setColorScheme below can emit colorSchemeChanged synchronously
            return
        self._applying = True
        try:
            mode = self._ctx.settings.theme
            if mode is ThemeMode.SYSTEM:
                self._hints.unsetColorScheme()  # report (and follow) what Windows uses
                scheme = _SCHEME_NAMES.get(self._hints.colorScheme(), "unknown")
                palette = effective_theme(mode, scheme)
            else:
                palette = effective_theme(mode, "unknown")
                self._hints.setColorScheme(Qt.ColorScheme.Light if mode is ThemeMode.LIGHT else Qt.ColorScheme.Dark)
            if palette is self._applied and palette is active_palette():
                return
            if not self._switch_to(palette):
                return  # partly applied: logged as a warning, not reported as done, retried next time
            logger.info("Theme applied", extra={"context": {
                "setting": mode.value, "palette": "light" if palette is LIGHT_PALETTE else "dark"}})
        finally:
            self._applying = False
        self.theme_applied.emit(palette)

    def _switch_to(self, palette: Palette) -> bool:
        """Switch every live widget to ``palette``. False when some could not be re-themed (each is logged)."""
        from app.ui.components.chart import apply_chart_defaults
        from app.ui.icons import clear_icon_cache

        set_active_palette(palette)
        self._app.setStyleSheet(build_stylesheet(palette))
        clear_icon_cache()
        apply_chart_defaults()
        failed = 0
        for widget in QApplication.allWidgets():
            if not shiboken6.isValid(widget):  # deleted on the C++ side while we walked the list
                continue
            try:
                retheme_widget(widget)
            except Exception:  # one broken component must not leave the rest of the UI in the old theme
                failed += 1
                logger.exception("A widget could not be re-themed",
                                 extra={"context": {"widget": type(widget).__name__}})
        if failed:  # not marked as applied, so the next apply() (a save, a Windows change) walks again
            logger.warning("Theme partly applied: %d widget(s) could not be re-themed", failed,
                           extra={"context": {"failed": failed}})
            return False
        self._applied = palette
        return True

    def dispose(self) -> None:
        """Stop following settings and Windows (idempotent)."""
        self._unsubscribe()
        try:
            self._hints.colorSchemeChanged.disconnect(self._windows_scheme_changed)
        except (RuntimeError, TypeError):
            pass
