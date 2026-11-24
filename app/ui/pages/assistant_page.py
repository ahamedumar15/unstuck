"""AI Assistant: describe a problem, review evidence, approve or reject a single safe fix.

Phase 1 behaviour (honest by design):
- Demo mode off: the assistant says the diagnosis engine isn't connected yet.
- Demo mode on: a scripted, clearly labelled sample diagnosis. Approving executes nothing.
Every decision is written to the audit log.
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.config import Language
from app.core.errors import ConfigError
from app.core.models import AuditActor
from app.demo.assistant import demo_diagnose
from app.ui.components.chat import EvidenceCard, FixCard, MessageRow, Sender, ThinkingIndicator
from app.ui.components.common import button, icon_label, label
from app.ui.components.page import Page
from app.ui.components.responsive_grid import ResponsiveGrid
from app.ui.icons import icon
from app.ui.services import UiServices
from app.ui.styles.theme import PALETTE, tint

LANGUAGE_OPTIONS: list[tuple[Language, str]] = [
    (Language.ENGLISH, "English"),
    (Language.SINHALA, "සිංහල  ·  Sinhala"),
    (Language.TAMIL, "தமிழ்  ·  Tamil"),
]

PLACEHOLDERS: dict[Language, str] = {
    Language.ENGLISH: "Describe what's wrong with your laptop…",
    Language.SINHALA: "ඔබේ ලැප්ටොප් එකේ ගැටලුව විස්තර කරන්න…",
    Language.TAMIL: "உங்கள் லேப்டாப்பில் உள்ள பிரச்சனையை விவரிக்கவும்…",
}

SUGGESTIONS = [
    "My laptop is really slow today",
    "I'm running out of disk space",
    "Wi-Fi keeps disconnecting",
]

NOT_CONNECTED_REPLY = (
    "I can't diagnose problems yet — live monitoring and the diagnosis engine are still being "
    "connected (they arrive in the next updates). I won't guess without real evidence from your laptop.\n\n"
    "You can preview how a diagnosis works by turning on demo mode."
)

MAX_MESSAGE_CHARS = 2000
CONTENT_MAX_WIDTH = 820


class Composer(QPlainTextEdit):
    """Enter sends; Shift+Enter inserts a newline. Grows from 1 to 5 lines."""

    def __init__(self, on_submit) -> None:  # noqa: ANN001
        super().__init__()
        self._on_submit = on_submit
        self.setTabChangesFocus(True)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.textChanged.connect(self._resize)
        self._resize()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not (
            event.modifiers() & Qt.KeyboardModifier.ShiftModifier
        ):
            self._on_submit()
            return
        super().keyPressEvent(event)

    def _resize(self) -> None:
        lines = max(1, min(5, self.document().blockCount()))
        line_height = self.fontMetrics().lineSpacing()
        self.setFixedHeight(line_height * lines + 14)


class AssistantPage(Page):
    THINKING_DELAY_MS = 1100  # demo only: lets the user see the analysis state; tests set 0

    def __init__(self, services: UiServices) -> None:
        super().__init__("AI Assistant", "", scrollable=False)
        self.services = services
        self.busy = False
        self.fix_cards: list[FixCard] = []

        # header: language + new conversation
        self.language_combo = QComboBox()
        self.language_combo.setAccessibleName("Conversation language")
        self.language_combo.setToolTip("Conversation language")
        for lang, text in LANGUAGE_OPTIONS:
            self.language_combo.addItem(icon("translate"), text, lang)
        self.language_combo.setMinimumWidth(180)
        self.language_combo.currentIndexChanged.connect(self._language_changed)
        self.new_button = button("New conversation", variant="ghost", icon_name="refresh")
        self.new_button.clicked.connect(self.reset_conversation)
        self.header_actions.addWidget(self.language_combo)
        self.header_actions.addWidget(self.new_button)

        # conversation
        self.conversation_scroll = QScrollArea()
        self.conversation_scroll.setWidgetResizable(True)
        self.conversation_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        host = QWidget()
        host.setObjectName("PageBody")
        outer = QHBoxLayout(host)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addStretch(1)
        self.column_widget = QWidget()
        self.column_widget.setMaximumWidth(CONTENT_MAX_WIDTH)
        self.column = QVBoxLayout(self.column_widget)
        self.column.setContentsMargins(0, 8, 0, 8)
        self.column.setSpacing(14)
        self.column.addStretch(1)
        outer.addWidget(self.column_widget, 100)
        outer.addStretch(1)
        self.conversation_scroll.setWidget(host)
        self.conversation_scroll.verticalScrollBar().rangeChanged.connect(
            lambda _min, maximum: self.conversation_scroll.verticalScrollBar().setValue(maximum)
        )
        self.body.addWidget(self.conversation_scroll, 1)

        # composer
        composer_row = QHBoxLayout()
        composer_row.addStretch(1)
        self.composer_frame = QFrame()
        self.composer_frame.setObjectName("Composer")
        self.composer_frame.setMaximumWidth(CONTENT_MAX_WIDTH)
        comp = QHBoxLayout(self.composer_frame)
        comp.setContentsMargins(12, 8, 8, 8)
        comp.setSpacing(6)
        self.input = Composer(self.send_current)
        self.input.setAccessibleName("Describe your problem")
        self.input.textChanged.connect(self._update_send_state)
        comp.addWidget(self.input, 1)
        self.mic_button = QPushButton()
        self.mic_button.setProperty("variant", "icon")
        self.mic_button.setIcon(icon("mic"))
        self.mic_button.setIconSize(QSize(18, 18))
        self.mic_button.setToolTip("Voice input — not available yet")
        self.mic_button.setAccessibleName("Voice input")
        self.mic_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mic_button.clicked.connect(self._voice_unavailable)
        comp.addWidget(self.mic_button, alignment=Qt.AlignmentFlag.AlignBottom)
        self.send_button = QPushButton()
        self.send_button.setIcon(icon("send", "#ffffff"))
        self.send_button.setIconSize(QSize(16, 16))
        self.send_button.setToolTip("Send (Enter)")
        self.send_button.setAccessibleName("Send")
        self.send_button.setFixedSize(38, 34)
        self.send_button.setStyleSheet("padding: 0;")
        self.send_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.send_button.clicked.connect(self.send_current)
        comp.addWidget(self.send_button, alignment=Qt.AlignmentFlag.AlignBottom)
        composer_row.addWidget(self.composer_frame, 100)
        composer_row.addStretch(1)
        self.body.addLayout(composer_row)
        self.privacy_hint = label(
            "Unstuck only reads performance data — never keystrokes, screenshots, browsing history or files.",
            "faint",
            wrap=True,
        )
        self.privacy_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.body.addWidget(self.privacy_hint)

        self.thinking: ThinkingIndicator | None = None
        self.welcome: QWidget | None = None
        self.reset_conversation()

    # ------------------------------------------------------------------ state
    @property
    def language(self) -> Language:
        # Qt stores enum item data as plain strings; convert back.
        return Language(self.language_combo.currentData())

    def refresh(self) -> None:
        settings = self.services.ctx.settings
        index = self.language_combo.findData(settings.language)
        if index >= 0 and index != self.language_combo.currentIndex():
            self.language_combo.blockSignals(True)
            self.language_combo.setCurrentIndex(index)
            self.language_combo.blockSignals(False)
        self.input.setPlaceholderText(PLACEHOLDERS[self.language])
        if settings.demo_mode:
            mode = "Demo mode — sample diagnoses, nothing is executed"
        else:
            mode = "Describe a problem in English, Sinhala or Tamil"
        self.subtitle_label.setText(mode)
        self._update_send_state()

    def focus_input(self) -> None:
        self.input.setFocus()

    def _language_changed(self) -> None:
        self.input.setPlaceholderText(PLACEHOLDERS[self.language])
        try:
            self.services.ctx.update_preferences({"language": self.language})
        except ConfigError as exc:
            self.services.notify(f"Could not save language: {exc}")

    def _update_send_state(self) -> None:
        self.send_button.setEnabled(bool(self.input.toPlainText().strip()) and not self.busy)

    def _voice_unavailable(self) -> None:
        self.services.notify("Voice input isn't available yet — it arrives in a later update. Please type for now.")

    # ------------------------------------------------------------------ conversation
    def _append(self, widget: QWidget) -> None:
        self.column.insertWidget(self.column.count() - 1, widget)

    def reset_conversation(self) -> None:
        while self.column.count() > 1:
            item = self.column.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self.fix_cards = []
        self.thinking = None
        self.busy = False
        self.welcome = self._build_welcome()
        self._append(self.welcome)
        self.input.clear()
        self._update_send_state()

    def _build_welcome(self) -> QWidget:
        w = QWidget()
        col = QVBoxLayout(w)
        col.setContentsMargins(0, 40, 0, 0)
        col.setSpacing(10)
        mark = icon_label("sparkle", PALETTE.violet, 26)
        mark.setFixedSize(52, 52)
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mark.setStyleSheet(
            f"background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {tint(PALETTE.accent, 0.22)},"
            f" stop:1 {tint(PALETTE.violet, 0.22)}); border-radius: 16px;"
        )
        col.addWidget(mark, alignment=Qt.AlignmentFlag.AlignHCenter)
        title = label("What's slowing you down?", "title")
        title.setStyleSheet("font-size: 15pt;")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        col.addWidget(title)
        sub = label(
            "Describe the problem in your own words. I'll check your laptop, show you the evidence, "
            "and suggest one safe fix — nothing runs without your approval.",
            "muted", wrap=True,
        )
        sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sub.setMaximumWidth(520)
        col.addWidget(sub, alignment=Qt.AlignmentFlag.AlignHCenter)
        chips = ResponsiveGrid(min_column_width=210, max_columns=3, spacing=8)
        self.suggestion_buttons: list[QPushButton] = []
        for text in SUGGESTIONS:
            chip = button(text, variant="chip")
            chip.clicked.connect(lambda _=False, t=text: self.send(t))
            chips.add(chip)
            self.suggestion_buttons.append(chip)
        chips.setMaximumWidth(720)
        col.addSpacing(6)
        col.addWidget(chips, alignment=Qt.AlignmentFlag.AlignHCenter)
        return w

    def send_current(self) -> None:
        self.send(self.input.toPlainText())

    def send(self, text: str) -> None:
        text = text.strip()[:MAX_MESSAGE_CHARS]
        if not text or self.busy:
            return
        if self.welcome is not None:
            self.welcome.hide()
        self.input.clear()
        self._append(MessageRow(Sender.USER, text))

        if not self.services.ctx.settings.demo_mode:
            self.services.ctx.audit.append(
                "assistant.message", "Problem described; diagnosis engine not connected",
                actor=AuditActor.USER, details={"chars": len(text), "language": self.language.value},
            )
            reply = MessageRow(Sender.ASSISTANT, NOT_CONNECTED_REPLY)
            demo_btn = button("Turn on demo mode", variant="ghost", icon_name="flask")
            demo_btn.clicked.connect(lambda: self.services.set_demo_mode(True))
            demo_row = QHBoxLayout()
            demo_row.addWidget(demo_btn)
            demo_row.addStretch(1)
            reply.body.addLayout(demo_row)
            self._append(reply)
            return

        self.busy = True
        self._update_send_state()
        self.thinking = ThinkingIndicator()
        self._append(self.thinking)
        QTimer.singleShot(self.THINKING_DELAY_MS, lambda: self._demo_reply(text))

    def _demo_reply(self, problem: str) -> None:
        if self.thinking is not None:
            self.thinking.hide()
            self.thinking.deleteLater()
            self.thinking = None
        diagnosis = demo_diagnose(problem)
        self.services.ctx.audit.append(
            "assistant.demo_diagnosis", "Demo diagnosis shown (sample data)",
            actor=AuditActor.SYSTEM, details={"action_id": diagnosis.recommendation.action_id},
        )
        text = diagnosis.summary
        if self.language is not Language.ENGLISH:
            text += "\n\n(Demo replies are in English. Sinhala and Tamil replies arrive with the AI update.)"
        reply = MessageRow(Sender.ASSISTANT, text, is_demo=True)
        reply.body.addWidget(EvidenceCard(diagnosis.evidence))
        rec = diagnosis.recommendation
        # The lambdas resolve ``card`` when clicked (after assignment); FixCard guards double clicks.
        card = FixCard(
            rec,
            on_approve=lambda: self._decided(card, True),
            on_reject=lambda: self._decided(card, False),
        )
        reply.body.addWidget(card)
        self.fix_cards.append(card)
        self._append(reply)
        self.busy = False
        self._update_send_state()

    def _decided(self, card: FixCard, approved: bool) -> None:
        rec = card.recommendation
        self.services.ctx.audit.append(
            "fix.demo_decision",
            f"User {'approved' if approved else 'declined'} demo fix '{rec.title}' (not executed)",
            actor=AuditActor.USER,
            details={"action_id": rec.action_id, "approved": approved, "executed": False, "demo": True},
        )
        if approved:
            card.set_status("Approved. Demo mode: nothing was executed on your laptop.")
            follow = (
                "Thanks. In demo mode I don't run anything. Once fixes are connected, I'll run "
                f"“{rec.title}”, measure your laptop again, and tell you honestly whether it helped."
            )
        else:
            card.set_status("Declined. Nothing was changed.")
            follow = "Okay — nothing was changed. If the problem continues, I can draft an IT ticket with this evidence."
        self._append(MessageRow(Sender.ASSISTANT, follow, is_demo=True))
