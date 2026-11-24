"""Main application window."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app import APP_NAME, __version__
from app.core.orchestrator import AppContext
from app.ui.pages.health_page import HealthPage


def _mode_lines(ctx: AppContext) -> list[str]:
    s = ctx.settings
    lines = [f"Language: {s.language.name.title()}"]
    if s.offline_mode:
        lines.append("Offline mode")
    else:
        providers = [n for n, on in (("Gemini", s.gemini_available), ("Ollama", s.ollama_available)) if on]
        lines.append("AI: " + (", ".join(providers) if providers else "not configured"))
    if s.demo_mode:
        lines.append("Demo mode")
    return lines


class MainWindow(QMainWindow):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__()
        self.ctx = ctx
        self.setWindowTitle(APP_NAME)
        self.setMinimumSize(960, 620)
        self.resize(1180, 760)

        central = QWidget()
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        layout.addWidget(self._build_sidebar())

        self.pages = QStackedWidget()
        self.health_page = HealthPage(ctx.health_check)
        self.pages.addWidget(self.health_page)
        layout.addWidget(self.pages, 1)

        self.setCentralWidget(central)
        self.health_page.refresh()

    def _build_sidebar(self) -> QFrame:
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(220)
        col = QVBoxLayout(sidebar)
        col.setContentsMargins(20, 24, 20, 20)
        col.setSpacing(4)

        brand = QLabel(APP_NAME)
        brand.setProperty("role", "brand")
        tagline = QLabel("Your AI IT teammate")
        tagline.setProperty("role", "muted")
        col.addWidget(brand)
        col.addWidget(tagline)
        col.addStretch(1)

        self.mode_label = QLabel("\n".join(_mode_lines(self.ctx)))
        self.mode_label.setProperty("role", "muted")
        self.mode_label.setAlignment(Qt.AlignmentFlag.AlignLeft)
        version = QLabel(f"v{__version__}")
        version.setProperty("role", "muted")
        col.addWidget(self.mode_label)
        col.addSpacing(8)
        col.addWidget(version)
        return sidebar

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 (Qt naming)
        self.ctx.shutdown()
        super().closeEvent(event)
