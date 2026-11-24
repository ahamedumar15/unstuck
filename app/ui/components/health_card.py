"""Card showing the result of a single health check."""

from __future__ import annotations

from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from app.core.models import HealthCheckResult
from app.ui.components.status_badge import StatusBadge


class HealthCard(QFrame):
    def __init__(self, result: HealthCheckResult, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setProperty("role", "card")
        self.setObjectName("HealthCard")
        self.result = result

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 16)
        layout.setSpacing(8)

        header = QHBoxLayout()
        name = QLabel(result.name)
        name.setStyleSheet("font-weight: 600; font-size: 11pt;")
        header.addWidget(name)
        header.addStretch(1)
        self.badge = StatusBadge(result.state)
        header.addWidget(self.badge)
        layout.addLayout(header)

        detail = QLabel(result.detail)
        detail.setProperty("role", "muted")
        detail.setWordWrap(True)
        detail.setToolTip(result.detail)
        layout.addWidget(detail)
        layout.addStretch(1)
