"""Metric card: icon, title, big value, caption, optional usage bar and DEMO badge."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QProgressBar, QVBoxLayout, QWidget

from app.ui.components.badges import DemoBadge
from app.ui.components.common import label
from app.ui.icons import icon
from app.ui.styles.theme import PALETTE, tint


def usage_color(percent: float) -> str:
    if percent >= 90:
        return PALETTE.error
    if percent >= 75:
        return PALETTE.warning
    return PALETTE.accent


class StatCard(QFrame):
    def __init__(
        self,
        title: str,
        icon_name: str,
        *,
        accent: str = PALETTE.accent,
        show_bar: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setProperty("role", "card")
        self.setMinimumHeight(132)
        col = QVBoxLayout(self)
        col.setContentsMargins(18, 16, 18, 16)
        col.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(10)
        tile = QLabel()
        tile.setFixedSize(30, 30)
        tile.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tile.setPixmap(icon(icon_name, accent).pixmap(QSize(17, 17)))
        tile.setStyleSheet(f"background: {tint(accent, 0.14)}; border-radius: 8px;")
        top.addWidget(tile)
        self.title_label = label(title, "muted", wrap=True)
        top.addWidget(self.title_label)
        top.addStretch(1)
        self.demo_badge = DemoBadge()
        self.demo_badge.hide()
        top.addWidget(self.demo_badge)
        col.addLayout(top)

        col.addSpacing(4)
        self.value_label = label("—", "metric")
        col.addWidget(self.value_label)
        self.caption_label = label("", "faint", wrap=True)
        col.addWidget(self.caption_label)

        self.bar: QProgressBar | None = None
        if show_bar:
            self.bar = QProgressBar()
            self.bar.setRange(0, 100)
            self.bar.setTextVisible(False)
            col.addWidget(self.bar)
        col.addStretch(1)

    def set_value(
        self,
        value: str,
        caption: str = "",
        *,
        percent: float | None = None,
        is_demo: bool = False,
        value_color: str | None = None,
    ) -> None:
        self.value_label.setText(value)
        self.value_label.setStyleSheet(f"color: {value_color};" if value_color else "")
        self.caption_label.setText(caption)
        self.demo_badge.setVisible(is_demo)
        if self.bar is not None:
            self.bar.setVisible(percent is not None)
            if percent is not None:
                self.bar.setValue(round(percent))
                self.bar.setStyleSheet(f"QProgressBar::chunk {{ background: {usage_color(percent)}; }}")

    def set_unavailable(self, reason: str, *, is_demo: bool = False) -> None:
        """Show that no real value exists (never a fake number)."""
        self.set_value("—", reason, is_demo=is_demo)
        self.value_label.setStyleSheet(f"color: {PALETTE.text_faint};")
