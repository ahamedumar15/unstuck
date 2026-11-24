"""Page scaffold: header (title, subtitle, trailing actions) over a scrollable body."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QScrollArea, QVBoxLayout, QWidget

from app.ui.components.common import label

PAGE_MARGIN_X = 32
PAGE_MARGIN_Y = 26
MAX_CONTENT_WIDTH = 1280


class Page(QWidget):
    """Base class for top-level pages. Subclasses implement ``refresh()``."""

    title: str = ""

    def __init__(self, title: str, subtitle: str = "", *, scrollable: bool = True, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("PageBody")
        self.title = title
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        header_host = QWidget()
        header = QHBoxLayout(header_host)
        header.setContentsMargins(PAGE_MARGIN_X, PAGE_MARGIN_Y, PAGE_MARGIN_X, 16)
        header.setSpacing(10)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        self.title_label = label(title, "title")
        self.subtitle_label = label(subtitle, "subtitle", wrap=True)
        titles.addWidget(self.title_label)
        titles.addWidget(self.subtitle_label)
        header.addLayout(titles, 1)
        self.header_actions = QHBoxLayout()
        self.header_actions.setSpacing(8)
        header.addLayout(self.header_actions)
        header.setAlignment(self.header_actions, Qt.AlignmentFlag.AlignTop)
        root.addWidget(header_host)

        body_host = QWidget()
        body_host.setObjectName("PageBody")
        self.body = QVBoxLayout(body_host)
        self.body.setContentsMargins(PAGE_MARGIN_X, 4, PAGE_MARGIN_X, PAGE_MARGIN_Y)
        self.body.setSpacing(16)

        if scrollable:
            self.scroll = QScrollArea()
            self.scroll.setWidgetResizable(True)
            self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.scroll.setWidget(body_host)
            root.addWidget(self.scroll, 1)
        else:
            self.scroll = None
            root.addWidget(body_host, 1)

    def refresh(self) -> None:  # pragma: no cover - overridden
        """Reload data. Called when the page is shown and when settings change."""
