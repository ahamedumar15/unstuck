"""Rounded card container with an optional header (icon, title, trailing widgets)."""

from __future__ import annotations

from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from app.ui.components.common import icon_label, label
from app.ui.styles.theme import PALETTE


class Card(QFrame):
    def __init__(
        self,
        title: str | None = None,
        *,
        icon_name: str | None = None,
        icon_color: str | None = None,
        parent: QWidget | None = None,
        padding: int = 18,
    ) -> None:
        super().__init__(parent)
        self.setProperty("role", "card")
        self._outer = QVBoxLayout(self)
        self._outer.setContentsMargins(padding, padding - 2, padding, padding)
        self._outer.setSpacing(12)

        self.header: QHBoxLayout | None = None
        if title is not None:
            self.header = QHBoxLayout()
            self.header.setSpacing(8)
            if icon_name:
                self.header.addWidget(icon_label(icon_name, icon_color or PALETTE.text_muted, 16))
            self.title_label = label(title, "cardTitle")
            self.header.addWidget(self.title_label)
            self.header.addStretch(1)
            self._outer.addLayout(self.header)

        self.body = QVBoxLayout()
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(10)
        self._outer.addLayout(self.body, 1)

    def add_header_widget(self, widget: QWidget) -> None:
        if self.header is None:
            raise RuntimeError("card has no header")
        self.header.addWidget(widget)
