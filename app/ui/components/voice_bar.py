"""Voice bar above the composer: shows a reply being read aloud ("Speak replies"), with a Stop button.

Hidden when idle. Voice input is Voice mode (the orb panel, see ``voice_mode_panel.py``), not this bar.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from app.i18n import t
from app.ui.components.common import button, clear_layout, icon_label, label
from app.ui.components.flow_layout import FlowLayout
from app.ui.styles.theme import PALETTE, tint
from app.voice.models import VoiceState


class VoiceBar(QFrame):
    stop_speaking_clicked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.state = VoiceState.IDLE
        self.compact = False  # narrow hosts (the chat popup) stack rows that would not fit side by side
        self.setObjectName("VoiceBar")
        self._col = QVBoxLayout(self)
        self._col.setContentsMargins(12, 10, 12, 10)
        self._col.setSpacing(6)
        self.status_label = label()
        self.hide()

    def set_idle(self) -> None:
        self.state = VoiceState.IDLE
        clear_layout(self._col)
        self.hide()

    def set_compact(self, compact: bool) -> None:
        """Applies to the next state shown."""
        self.compact = compact

    @staticmethod
    def _actions(*widgets: QWidget) -> FlowLayout:
        """Buttons on the right; they wrap onto a second line when the bar is too narrow for them."""
        row = FlowLayout(align=Qt.AlignmentFlag.AlignRight)
        row.add_stretch()
        for widget in widgets:
            row.addWidget(widget)
        return row

    def apply_theme(self) -> None:
        if self.styleSheet():  # styled once it has spoken
            self._style()

    def _style(self) -> None:
        self.setStyleSheet(f"QFrame#VoiceBar {{ background: {tint(PALETTE.violet, 0.08)}; border: 1px solid "
                           f"{tint(PALETTE.violet, 0.35)}; border-radius: 10px; }}")

    def set_speaking(self, voice: str, lang: str) -> None:
        self._style()
        clear_layout(self._col)
        self.show()
        self.state = VoiceState.SPEAKING
        row = QHBoxLayout()
        row.addWidget(icon_label("speaker", PALETTE.violet, 16))
        self.status_label = label(t("voice.speaking", lang, voice=voice), "muted", wrap=self.compact)
        row.addWidget(self.status_label, 1)
        stop = button(t("voice.stop", lang), variant="ghost", icon_name="stop")
        stop.clicked.connect(self.stop_speaking_clicked.emit)
        if self.compact:
            self._col.addLayout(row)
            self._col.addLayout(self._actions(stop))
        else:
            row.addWidget(stop)
            self._col.addLayout(row)
