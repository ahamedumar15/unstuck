"""Card showing the result of a single health check."""

from __future__ import annotations

from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from app.core.models import HealthCheckResult
from app.ui.components.badges import StatusBadge
from app.ui.components.common import label


class HealthCard(QFrame):
    def __init__(self, result: HealthCheckResult, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("role", "cardInner")
        self.result = result
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(4)
        header = QHBoxLayout()
        header.addWidget(label(result.name, "cardTitle"))
        header.addStretch(1)
        self.badge = StatusBadge(result.state)
        header.addWidget(self.badge)
        layout.addLayout(header)
        detail = label(result.detail, "muted", wrap=True)
        detail.setToolTip(result.detail)
        layout.addWidget(detail)
