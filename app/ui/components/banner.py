"""Inline notice banner (info / warning / demo / error) with an optional action."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtWidgets import QFrame, QHBoxLayout, QWidget

from app.ui.components.common import button, icon_label, label
from app.ui.styles.theme import PALETTE, resolve, tint

_KINDS: dict[str, tuple[str, str]] = {
    "info": ("info", PALETTE.accent),
    "warning": ("warning", PALETTE.warning),
    "demo": ("flask", PALETTE.demo),
    "error": ("error", PALETTE.error),
    "success": ("approve", PALETTE.ok),
}


class Banner(QFrame):
    def __init__(
        self,
        kind: str,
        text: str,
        *,
        action_text: str | None = None,
        on_action: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        icon_name, color = _KINDS[kind]
        self.kind = kind
        self.setProperty("role", "banner")
        self.setObjectName(f"Banner_{kind}")
        self.apply_theme()
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 10, 10, 10)
        row.setSpacing(10)
        row.addWidget(icon_label(icon_name, color, 18))
        self.text_label = label(text, wrap=True)
        row.addWidget(self.text_label, 1)
        self.action_button = None
        if action_text and on_action:
            self.action_button = button(action_text, variant="ghost")
            self.action_button.clicked.connect(on_action)
            row.addWidget(self.action_button)

    def set_text(self, text: str) -> None:
        self.text_label.setText(text)

    def apply_theme(self) -> None:
        color = resolve(_KINDS[self.kind][1])
        self.setStyleSheet(
            f"QFrame#Banner_{self.kind} {{ background: {tint(color, 0.08)}; border: 1px solid {tint(color, 0.3)};"
            "border-radius: 10px; }"
        )
