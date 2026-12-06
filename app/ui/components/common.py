"""Small widget factories shared by all components."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QFrame, QLabel, QLayout, QPushButton, QWidget

from app.ui.icons import app_icon, icon, set_themed_icon
from app.ui.styles.theme import PALETTE


def label(text: str = "", role: str | None = None, *, wrap: bool = False, parent: QWidget | None = None) -> QLabel:
    lbl = QLabel(text, parent)
    if role:
        lbl.setProperty("role", role)
    lbl.setWordWrap(wrap)
    if wrap:
        lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return lbl


def logo_label(size: int = 32) -> QLabel:
    """The Unstuck logo (assets/unstuck.ico): use wherever the app identifies itself."""
    lbl = QLabel()
    lbl.setPixmap(app_icon().pixmap(QSize(size, size)))
    lbl.setFixedSize(size, size)
    lbl.setAccessibleName("Unstuck logo")
    return lbl


class IconLabel(QLabel):
    """A fixed-size icon that keeps its name and colour, so a theme switch can re-colour it."""

    def __init__(self, name: str, color: str | None = None, size: int = 18) -> None:
        super().__init__()
        self._name, self._color, self._size = name, color, size
        self.setFixedSize(size, size)
        self.apply_theme()

    def set_icon(self, name: str, color: str | None = None) -> None:
        self._name, self._color = name, color
        self.apply_theme()

    def apply_theme(self) -> None:
        self.setPixmap(icon(self._name, self._color).pixmap(QSize(self._size, self._size)))


def icon_label(name: str, color: str | None = None, size: int = 18) -> IconLabel:
    return IconLabel(name, color, size)


def divider() -> QFrame:
    line = QFrame()
    line.setProperty("role", "divider")
    return line


def button(
    text: str,
    *,
    variant: str | None = None,
    icon_name: str | None = None,
    icon_color: str | None = None,
    tooltip: str | None = None,
) -> QPushButton:
    btn = QPushButton(text)
    if variant:
        btn.setProperty("variant", variant)
    if icon_name:
        color = icon_color or (PALETTE.on_accent if variant is None else None)
        set_themed_icon(btn, icon_name, color)
        btn.setIconSize(QSize(16, 16))
    if tooltip:
        btn.setToolTip(tooltip)
        btn.setAccessibleName(tooltip if not text else text)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    return btn


def clear_layout(layout: QLayout) -> None:
    """Remove and delete every item in ``layout`` (recursively for nested layouts)."""
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.setParent(None)
            widget.deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout())


def repolish(widget: QWidget) -> None:
    """Re-apply the stylesheet after changing a dynamic property."""
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()
