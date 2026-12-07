"""AI Assistant: describe a problem, review evidence, approve or reject a single safe fix.

Phase 1 behaviour (honest by design):
- Demo mode off: the assistant says the diagnosis engine isn't connected yet.
- Demo mode on: a scripted, clearly labelled sample diagnosis. Approving executes nothing.
Every decision is written to the audit log.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QKeyEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from typing import TYPE_CHECKING

from app.actions.models import ActionPreview
from app.agent.compose import compose
from app.agent.loop import AgentSession, Asked, Fallback, Finished, run_turn
from app.agent.rules_job import RulesJob
from app.agent.tools import ToolBox, step_key
from app.ai.context import app_names as diagnosis_app_names
from app.ai.sanitize import SubjectAliaser
from app.diagnosis.engine import SharedDiskScan, dealias_text
from app.config import Language
from app.core.errors import ConfigError
from app.core.greeting import MAX_NAME_LENGTH, clean_name, greeting
from app.core.models import AuditActor
from app.actions.registry import is_eligible
from app.diagnosis.schema import Diagnosis, DiagnosisSource, IssueCategory
from app.i18n import t
from app.metrics.productivity import ProductivityTracker
from app.ui.action_flow import ActionFlow
from app.ui.components.action_card import ActionCard, CardState
from app.ui.components.agent_steps import AgentSteps
from app.ui.components.chat import MessageRow, Sender, ThinkingIndicator
from app.ui.components.diagnosis_card import DiagnosisCard
from app.ui.components.ticket_offer import TicketOffer
from app.ui.components.voice_bar import VoiceBar
from app.ui.voice_controller import VoiceController
from app.voice.conversation import is_fix_request, smalltalk_reply, spoken_reply
from app.voice.models import Transcript
from app.ui.workers import run_in_background, run_with_progress
from app.ui.components.common import button, clear_layout, icon_label, label, logo_label, repolish
from app.ui.components.page import PAGE_MARGIN_X, PAGE_MARGIN_Y, Page
from app.ui.components.responsive_grid import ResponsiveGrid
from app.ui.icons import icon, set_themed_icon
from app.ui.services import PageKey, UiServices
from app.ui.styles.theme import PALETTE, tint

if TYPE_CHECKING:
    from app.ui.prepared_alert import PreparedAlert

logger = logging.getLogger(__name__)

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

# The same prompts without "your laptop", for the narrow popup where the full line does not fit.
PLACEHOLDERS_COMPACT: dict[Language, str] = {
    Language.ENGLISH: "Describe the problem…",
    Language.SINHALA: "ගැටලුව විස්තර කරන්න…",
    Language.TAMIL: "பிரச்சனையை விவரிக்கவும்…",
}

SUGGESTIONS = [
    "My laptop is really slow today",
    "I'm running out of disk space",
    "Wi-Fi keeps disconnecting",
]

DIAGNOSIS_FAILED_REPLY = (
    "Something went wrong while analysing your laptop, so I won't guess. The details are in the "
    "log file. Please try again."
)
PROVIDER_NAMES = {"gemini": "Gemini", "ollama": "Gemma (local)"}

MAX_MESSAGE_CHARS = 2000
CONTENT_MAX_WIDTH = 820
QWIDGETSIZE_MAX = 16777215
PRIVACY_HINT = "Unstuck only reads performance data — never keystrokes, screenshots, browsing history or files."
PRIVACY_HINT_COMPACT = "Reads performance data only: no keystrokes, screenshots, history or files."

AGENT_TURN_S = 45.0  # one agent turn, from the message being sent (includes waiting for rule samples)
# After an agent fallback the rules card is shown: if the rules haven't finished by the deadline, wait this
# much longer (their own sampling wait is bounded at ~12 s), then show the failure reply. Never spins.
RULES_GRACE_S = 15.0


def _fallback_reason_key(reason: str) -> str:
    """Catalog key of the short, user-facing reason for an agent fallback (never the raw reason text)."""
    if reason.startswith("timed out"):
        return "agent.reason.timeout"
    if reason.startswith("stopped after"):
        return "agent.reason.limit"
    if "budget" in reason:
        return "agent.reason.budget"
    if reason.startswith("finish rejected"):
        return "agent.reason.rejected"
    return "agent.reason.error"


@dataclass
class _AgentChat:
    """One conversation's agent state: the session (history, pending question), ONE tool box and aliaser
    (aliases stay stable across turns), the problem so far, and the current turn's rules and deadline."""

    session: AgentSession
    problem: list[str] = field(default_factory=list)
    box: ToolBox | None = None
    job: RulesJob | None = None
    deadline: float = 0.0
    clock: Callable[[], float] = time.monotonic

    def rules_now(self) -> Diagnosis:  # the tool box's run_rules: waits until the turn's deadline at most
        assert self.job is not None
        return self.job.wait(self.deadline - self.clock())


@dataclass
class _AgentResult:
    outcome: Finished | Asked | Fallback
    diagnosis: Diagnosis | None = None  # composed (Finished) or the rules' own (Fallback)
    error: Exception | None = None  # the rules failed too (Fallback without a diagnosis)
    summary_en: str | None = None
    question: str | None = None  # Asked: the question with real app names (never sent anywhere)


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
    def __init__(self, services: UiServices) -> None:
        super().__init__("AI Assistant", "", scrollable=False)
        self.services = services
        self.compact = False  # see set_compact(): the chat popup's narrow layout
        self.busy = False
        self.action_flows: dict[int, list[ActionFlow]] = {}
        self.diagnosis_cards: list[DiagnosisCard] = []
        self.turns: dict[int, dict] = {}  # per reply slot: problem, diagnosis, session_id (for tickets)
        self.ticket_offers: list[TicketOffer] = []
        self._agent: _AgentChat | None = None  # the Gemini agent's state in this conversation
        self.agent_clock: Callable[[], float] = time.monotonic  # the agent's deadline clock (tests inject one)
        # Productivity timer: starts at the first message of a conversation (see app/metrics).
        self.tracker = ProductivityTracker()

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
        self.speak_toggle = button("Speak replies", variant="ghost", icon_name="speaker")
        self.speak_toggle.setCheckable(True)
        self.speak_toggle.setToolTip("Read replies aloud with an installed Windows voice for the conversation "
                                     "language. Without one, replies are shown as text only.")
        self.speak_toggle.toggled.connect(self._speak_toggled)
        self.header_actions.addWidget(self.speak_toggle)
        self.header_actions.addWidget(self.language_combo)
        self.header_actions.addWidget(self.new_button)

        # conversation
        self.conversation_scroll = QScrollArea()
        self.conversation_scroll.setWidgetResizable(True)
        self.conversation_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        host = QWidget()
        host.setObjectName("PageBody")
        outer = self._conversation_row = QHBoxLayout(host)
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

        # voice bar (listening / transcribing / preview / speaking / error), hidden when idle
        voice_row = self._voice_row = QHBoxLayout()
        voice_row.addStretch(1)
        self.voice_bar = VoiceBar()
        self.voice_bar.setMaximumWidth(CONTENT_MAX_WIDTH)
        voice_row.addWidget(self.voice_bar, 100)
        voice_row.addStretch(1)
        self.body.addLayout(voice_row)

        # composer
        composer_row = self._composer_row = QHBoxLayout()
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
        set_themed_icon(self.mic_button, "mic")
        self.mic_button.setIconSize(QSize(18, 18))
        self.mic_button.setAccessibleName("Voice input")
        self.mic_button.setCursor(Qt.CursorShape.PointingHandCursor)
        comp.addWidget(self.mic_button, alignment=Qt.AlignmentFlag.AlignBottom)
        self.send_button = QPushButton()
        set_themed_icon(self.send_button, "send", PALETTE.on_accent)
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
        self.privacy_hint = label(PRIVACY_HINT, "faint", wrap=True)
        self.privacy_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.body.addWidget(self.privacy_hint)

        self.voice = VoiceController(services, self.voice_bar, self.mic_button, lambda: self.language.value)
        QShortcut(QKeySequence("Ctrl+M"), self, activated=self.voice.toggle)

        self.thinking: ThinkingIndicator | None = None
        self.welcome: QWidget | None = None
        self.reset_conversation()

    # ------------------------------------------------------------------ compact (chat popup)
    def apply_theme(self) -> None:
        for index in range(self.language_combo.count()):  # the conversation-language menu's icons
            self.language_combo.setItemIcon(index, icon("translate"))

    def set_compact(self, compact: bool) -> None:
        """Narrow layout for the chat popup (fits 360px wide): no page header, the conversation uses the
        full width and every card and bar uses its compact form. Header widgets stay alive for
        ``set_language`` / ``set_speak_replies`` / ``reset_conversation``. Applies to content created
        from now on; call it right after creating the page."""
        self.compact = compact
        self.title_label.parentWidget().setVisible(not compact)  # title, subtitle and the header actions
        self.body.setContentsMargins(*((12, 0, 12, 10) if compact else (PAGE_MARGIN_X, 4, PAGE_MARGIN_X,
                                                                         PAGE_MARGIN_Y)))
        self.body.setSpacing(8 if compact else 16)
        cap, side = (QWIDGETSIZE_MAX, 0) if compact else (CONTENT_MAX_WIDTH, 1)
        for widget in (self.column_widget, self.voice_bar, self.composer_frame):
            widget.setMaximumWidth(cap)
        for row in (self._conversation_row, self._voice_row, self._composer_row):
            row.setStretch(0, side)  # the side spacers
            row.setStretch(2, side)
        self.column.setSpacing(10 if compact else 14)
        self.voice_bar.set_compact(compact)
        self.privacy_hint.setText(PRIVACY_HINT_COMPACT if compact else PRIVACY_HINT)
        self.privacy_hint.setProperty("role", "muted" if compact else "faint")  # faint grey is 3.9:1 on the page
        repolish(self.privacy_hint)
        self._set_placeholder()
        if self.column.count() == 2:  # nothing said yet: rebuild the welcome for the new width
            self.reset_conversation()

    def set_language(self, language: Language) -> None:
        index = self.language_combo.findData(language)
        if index >= 0:
            self.language_combo.setCurrentIndex(index)  # saves the preference like the combo does

    def set_speak_replies(self, enabled: bool) -> None:
        self.speak_toggle.setChecked(enabled)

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
        self._set_placeholder()
        self._refresh_welcome()
        self.speak_toggle.blockSignals(True)
        self.speak_toggle.setChecked(settings.voice_speak_replies)
        self.speak_toggle.blockSignals(False)
        providers = self.services.ctx.engine.ai_provider_names()
        engine = " + ".join(PROVIDER_NAMES.get(n, n) for n in providers) if providers else "built-in rules (offline)"
        mode = f"Diagnosis by measurements · explanations by {engine}"
        if settings.demo_mode:
            mode = "Demo mode — diagnosing SIMULATED data · " + mode
        self.subtitle_label.setText(mode)
        self._update_send_state()

    def focus_input(self) -> None:
        self.input.setFocus()

    def _set_placeholder(self) -> None:
        texts = PLACEHOLDERS_COMPACT if self.compact else PLACEHOLDERS
        self.input.setPlaceholderText(texts[self.language])

    def _language_changed(self) -> None:
        self._set_placeholder()
        self._refresh_welcome()
        try:
            self.services.ctx.update_preferences({"language": self.language})
        except ConfigError as exc:
            self.services.notify(f"Could not save language: {exc}")

    def _update_send_state(self) -> None:
        self.send_button.setEnabled(bool(self.input.toPlainText().strip()) and not self.busy)

    def _speak_toggled(self, checked: bool) -> None:
        try:
            self.services.ctx.update_preferences({"voice_speak_replies": checked})
        except ConfigError as exc:
            self.services.notify(f"Could not save: {exc}")
            return
        if checked:
            support = self.services.ctx.voice.support(self.language.value)
            if support.output_note:
                self.services.notify(support.output_note)  # honest: no voice → text only
        else:
            self.voice.stop_speaking()

    # ------------------------------------------------------------------ conversation
    def _append(self, widget: QWidget) -> None:
        self.column.insertWidget(self.column.count() - 1, widget)

    def reset_conversation(self) -> None:
        while self.column.count() > 1:
            item = self.column.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        self.action_flows = {}
        self.diagnosis_cards = []
        self.turns = {}
        self.ticket_offers = []
        self._agent = None  # a new conversation clears the agent's history and any pending question
        self.tracker = ProductivityTracker()
        if hasattr(self, "voice"):
            self.voice.shutdown()
        self.thinking = None
        self.busy = False
        self.welcome = self._build_welcome()
        self._append(self.welcome)
        self.input.clear()
        self._update_send_state()

    def _build_welcome(self) -> QWidget:
        w = QWidget()
        col = QVBoxLayout(w)
        col.setContentsMargins(0, 12 if self.compact else 40, 0, 0)
        col.setSpacing(10)
        mark = logo_label(44 if self.compact else 52)
        self.welcome_logo = mark
        col.addWidget(mark, alignment=Qt.AlignmentFlag.AlignHCenter)
        # "Good evening, Umar": on screen; only Voice mode's hello says the name aloud; see app/core/greeting.py.
        self.greeting_label = label("", "muted", wrap=True)
        self.greeting_label.setObjectName("welcomeGreeting")
        self.greeting_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        col.addWidget(self.greeting_label)
        title = label("What's slowing you down?", "title", wrap=self.compact)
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
        if self.compact:
            col.addWidget(sub)  # full width: a centred item would shrink to a narrow column and clip the text
        else:
            col.addWidget(sub, alignment=Qt.AlignmentFlag.AlignHCenter)
        self.name_prompt = self._build_name_prompt()
        if self.compact:
            col.addWidget(self.name_prompt)
        else:
            col.addWidget(self.name_prompt, alignment=Qt.AlignmentFlag.AlignHCenter)
        self._refresh_welcome()
        chips = ResponsiveGrid(min_column_width=210, max_columns=3, spacing=8)
        self.suggestion_buttons: list[QPushButton] = []
        for text in SUGGESTIONS:
            chip = button(text, variant="chip")
            chip.clicked.connect(lambda _=False, t=text: self.send(t))
            chips.add(chip)
            self.suggestion_buttons.append(chip)
        chips.setMaximumWidth(720)
        col.addSpacing(6)
        if self.compact:
            col.addWidget(chips)
        else:
            col.addWidget(chips, alignment=Qt.AlignmentFlag.AlignHCenter)
        return w

    def _build_name_prompt(self) -> QFrame:
        """Asked once, in the welcome: "What should I call you?" with Save and Skip."""
        frame = QFrame()
        frame.setObjectName("namePrompt")
        frame.setMaximumWidth(520)
        col = QVBoxLayout(frame)
        col.setContentsMargins(0, 4, 0, 0)
        col.setSpacing(6)
        self.name_prompt_title = label("", wrap=True)
        self.name_prompt_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        col.addWidget(self.name_prompt_title)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.name_edit = QLineEdit()
        self.name_edit.setMaxLength(MAX_NAME_LENGTH)
        self.name_edit.setPlaceholderText("Your name")
        self.name_edit.setAccessibleName("Your name")
        self.name_edit.returnPressed.connect(self._save_name)
        self.name_edit.textChanged.connect(
            lambda text: self.name_save_button.setEnabled(bool(clean_name(text))))
        self.name_save_button = button("Save")
        self.name_save_button.setEnabled(False)
        self.name_save_button.clicked.connect(self._save_name)
        self.name_skip_button = button("Skip", variant="ghost")
        self.name_skip_button.clicked.connect(self._skip_name)
        row.addWidget(self.name_edit, 1)
        row.addWidget(self.name_save_button)
        row.addWidget(self.name_skip_button)
        col.addLayout(row)
        self.name_prompt_hint = label("", "muted", wrap=True)
        self.name_prompt_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        col.addWidget(self.name_prompt_hint)
        return frame

    def _refresh_welcome(self) -> None:
        """The greeting for the time of day and the saved name, in the chat's language, and the name question
        while it has not been answered or skipped."""
        if getattr(self, "greeting_label", None) is None:
            return
        settings = self.services.ctx.settings
        lang = self.language.value
        try:
            self.greeting_label.setText(greeting(settings.user_name, lang))
            self.name_prompt_title.setText(t("greet.ask_name", lang))
            self.name_prompt_hint.setText(t("greet.ask_name_hint", lang))
            self.name_prompt.setVisible(not settings.user_name and not settings.name_prompt_done)
        except RuntimeError:  # the welcome was deleted (a new conversation is being built)
            pass

    def _save_name(self) -> None:
        name = clean_name(self.name_edit.text())
        if not name:
            return
        self._update_name({"user_name": name, "name_prompt_done": True})

    def _skip_name(self) -> None:
        self._update_name({"name_prompt_done": True})

    def _update_name(self, changes: dict[str, object]) -> None:
        try:
            self.services.ctx.update_preferences(changes)
        except ConfigError as exc:
            self.services.notify(f"Could not save your name: {exc}")
            return
        self._refresh_welcome()  # at once; SETTINGS_CHANGED also refreshes the other pages and the popup
        self.input.setFocus()

    def send_current(self) -> None:
        self.send(self.input.toPlainText())

    def voice_busy(self) -> None:
        """A request (spoken, or a dashboard Ask) came while the last problem is still being checked: say so, in
        writing and aloud, instead of dropping it silently."""
        if self.welcome is not None:
            self.welcome.hide()
        self._reply("voice.busy", self.language.value)

    def send(self, text: str, *, transcript: Transcript | None = None) -> None:
        text = text.strip()[:MAX_MESSAGE_CHARS]
        if not text or self.busy:
            return
        if self.welcome is not None:
            self.welcome.hide()
        if transcript is None:
            self.input.clear()
        self.tracker.message()
        lang = self.language.value
        # A spoken message shows as "Voice message", not the recognised words. The words are still
        # what gets diagnosed and kept in the local session history, like typed text.
        shown = t("voice.message", lang) if transcript is not None else text
        self._append(MessageRow(Sender.USER, shown, spoken=transcript is not None, compact=self.compact))
        self.services.ctx.audit.append(
            "assistant.message", "Problem described", actor=AuditActor.USER,
            details={"chars": len(text), "language": lang, "voice": transcript is not None},
        )
        if self.agent_session is not None and self.agent_session.pending_question:
            self._agent_turn(text, lang, answer=True)  # "yes" / "go ahead" answer the agent's question
            return
        if is_fix_request(text):
            self._fix_requested(lang)
            return
        if (key := smalltalk_reply(text)) is not None:
            self._reply(key, lang)  # a greeting is not a problem: no measuring, no diagnosis
            return
        ctx = self.services.ctx
        if ctx.agent_available():
            self._agent_turn(text, lang, answer=False)
            return
        if ctx.settings.agent_available:  # only the daily budget is used up: no Gemini call at all
            self._reply("agent.budget", lang)
            self._rules_turn(text, lang, refine="local")
            return
        self._reply("voice.ack", lang)
        self._rules_turn(text, lang)

    def _rules_turn(self, problem: str, lang: str, *, refine: str = "all") -> None:
        self.busy = True
        self._update_send_state()
        self.thinking = ThinkingIndicator("Measuring your laptop", compact=self.compact)
        self._append(self.thinking)
        engine = self.services.ctx.engine
        # Evidence collection may wait for ~10 s of samples, and the disk rule measures the temp
        # folder: run on a worker thread so the UI stays responsive.
        run_in_background(lambda: engine.diagnose(problem, lang),
                          lambda d: self._diagnosed(problem, d, refine=refine), self._diagnosis_failed,
                          receiver=self)

    # ------------------------------------------------------------------ Gemini investigation agent
    @property
    def agent_session(self) -> AgentSession | None:
        return self._agent.session if self._agent is not None else None

    def _agent_turn(self, text: str, lang: str, *, answer: bool) -> None:
        """One agent turn on a worker (bounded by ``AGENT_TURN_S``) while the rules diagnose the problem so far
        on another. Ends in the agent's card, its question, or the rules card with a one-line note."""
        ctx = self.services.ctx
        chat = self._agent
        if not ctx.agent_available():  # a question was pending, but the agent can't run any more
            problem = "\n".join([*chat.problem, text]) if chat is not None and answer else text
            if chat is not None:
                chat.session.pending_question = None
            if ctx.settings.agent_available:  # the daily budget ran out
                self._reply("agent.budget", lang)
                self._rules_turn(problem, lang, refine="local")
            else:
                self._reply("voice.ack", lang)
                self._rules_turn(problem, lang)
            return
        hide_names = not ctx.settings.share_process_names_with_cloud_ai
        if chat is not None and chat.box is not None and chat.box.aliaser.enabled != hide_names:
            # "Share process names with cloud AI" changed during this conversation. The history, recap and aliases
            # were made under the old setting (with sharing on they hold real names and would be resent), so the
            # agent starts over under the new one, keeping only the user's own words.
            if answer:
                text = "\n".join([*chat.problem, text])
                answer = False
            chat = self._agent = None
        if chat is None:
            chat = self._agent = _AgentChat(session=AgentSession(lang))
            monitoring = ctx.monitoring
            aliaser = SubjectAliaser(enabled=hide_names)
            chat.box = ToolBox(ctx.engine, lambda: monitoring.service.store if monitoring.service is not None
                               else None, aliaser, chat.rules_now, lang)
        chat.problem = [*chat.problem, text] if answer else [text]
        problem = "\n".join(chat.problem)
        session, box = chat.session, chat.box
        assert box is not None
        session.lang = box.lang = lang
        engine, budget, settings = ctx.engine, ctx.agent_budget, ctx.settings
        chat.clock = clock = self.agent_clock
        chat.deadline = deadline = clock() + AGENT_TURN_S
        # One temp-folder / Recycle Bin measurement per turn, shared by the rules job and get_disk_details.
        disk_scan = SharedDiskScan(engine)
        box.use_disk_scan(disk_scan)
        chat.job = job = RulesJob(lambda: engine.diagnose(problem, lang, disk_scan=disk_scan))

        self.busy = True
        self._update_send_state()
        row = MessageRow(Sender.ASSISTANT, "", compact=self.compact)
        steps = AgentSteps(t("agent.thinking", lang))
        row.body.addWidget(steps)
        self._append(row)
        first_step = len(session.steps)

        def work(report: Callable[[str], None]) -> _AgentResult:
            model = settings.agent_model
            try:
                provider = ctx.agent_provider()
            except Exception as exc:  # noqa: BLE001 - no agent: the rules card
                logger.warning("Agent provider unavailable", extra={"context": {"error": type(exc).__name__}})
                provider = None
            if provider is None:
                outcome: Finished | Asked | Fallback = Fallback("internal error", list(session.steps), 0)
                session.end_investigation(box)  # the rules card answers: the next message starts fresh
            else:
                outcome = run_turn(session, text, provider=provider, box=box, rules=job.wait, budget=budget,
                                   deadline=deadline, clock=clock, on_step=report)
                model = getattr(provider, "last_model", None) or model
            result = _AgentResult(outcome)
            if isinstance(outcome, Asked):  # the model saw aliases: show the real app names, locally
                result.question = dealias_text(outcome.question, box.aliaser.reverse)
            if isinstance(outcome, Finished):
                try:
                    aliases = box.aliaser.reverse
                    result.diagnosis = compose(job.wait(0), outcome, model_label=f"Gemini agent ({model})",
                                               aliases=aliases)
                    english = str(outcome.finish.get("summary_en") or "").strip()
                    result.summary_en = dealias_text(english, aliases) if english else None
                except Exception as exc:  # noqa: BLE001 - never a broken card: the rules card instead
                    logger.warning("Agent result could not be shown",
                                   extra={"context": {"error": type(exc).__name__}})
                    outcome = result.outcome = Fallback("internal error", outcome.steps, outcome.tokens)
            if isinstance(outcome, Fallback):
                try:
                    result.diagnosis = job.wait(max(0.0, deadline - clock()) + RULES_GRACE_S)
                except Exception as exc:  # noqa: BLE001 - shown as today's failure reply
                    result.error = exc
            kind = {Finished: "finished", Asked: "asked", Fallback: "fallback"}[type(outcome)]
            try:  # names, counts and the model only: never the user's or the agent's text
                ctx.audit.append("agent.turn", f"Gemini agent turn: {kind}", actor=AuditActor.SYSTEM,
                                 details={"model": model, "tools": list(outcome.steps[first_step:]),
                                          "tokens": outcome.tokens, "outcome": kind})
            except Exception:  # noqa: BLE001 - auditing must not lose the reply
                logger.warning("Could not audit the agent turn", exc_info=True)
            return result

        def step(name: object) -> None:
            steps.add_step(t(step_key(str(name)), lang))

        def failed(exc: Exception) -> None:
            # The turn may have ended Asked before ``work`` raised: that question was never shown, so the next
            # message must not be taken as its answer. The failure reply ends the investigation, like a fallback.
            session.end_investigation(box)
            if chat is not self._agent:
                return
            self._end_steps(steps, row, failed=True)
            self._diagnosis_failed(exc)

        run_with_progress(work, step, lambda result: self._agent_done(chat, steps, row, problem, lang, result),
                          failed, receiver=steps)

    @staticmethod
    def _end_steps(steps: AgentSteps, row: MessageRow, *, failed: bool = False) -> None:
        """End the step list; a reply row with no steps (and nothing else in it) is hidden, not left empty."""
        if failed:
            steps.fail()
        else:
            steps.finish()
        if not steps.steps:
            row.hide()

    def _agent_done(self, chat: _AgentChat, steps: AgentSteps, row: MessageRow, problem: str, lang: str,
                    result: _AgentResult) -> None:
        if chat is not self._agent:  # "new conversation" while it ran: nothing to show
            return
        outcome = result.outcome
        if isinstance(outcome, Finished) and result.diagnosis is not None:
            steps.finish()
            summary = result.diagnosis.agent_summary or ""
            text = label(summary, wrap=True)
            text.setObjectName("AgentSummary")
            text.setTextFormat(Qt.TextFormat.PlainText)
            row.body.addWidget(text)
            if lang != "en" and result.summary_en:
                caption = label(t("voice.caption", "en", text=result.summary_en), "faint", wrap=True)
                caption.setObjectName("AgentSummaryCaption")
                caption.setTextFormat(Qt.TextFormat.PlainText)
                row.body.addWidget(caption)
            # The agent's validated text is the card's wording: no refine afterwards.
            self._diagnosed(problem, result.diagnosis, refine="none", spoken=summary)
            return
        if isinstance(outcome, Asked):
            self._end_steps(steps, row)
            self._clear_thinking()
            question = result.question or outcome.question
            self._append(MessageRow(Sender.ASSISTANT, question, compact=self.compact))
            names = chat.box.aliaser.reverse.values() if chat.box is not None else ()  # de-aliased in the question
            self.voice.speak(question, lang, names)
            return
        self._end_steps(steps, row, failed=True)
        reason = _fallback_reason_key(outcome.reason if isinstance(outcome, Fallback) else "")
        note = t("agent.fallback", lang, reason=t(reason, lang))
        caption = (t("voice.caption", "en", text=t("agent.fallback", "en", reason=t(reason, "en")))
                   if lang != "en" else None)
        self._append(MessageRow(Sender.ASSISTANT, note, caption=caption, compact=self.compact))
        if result.diagnosis is None:
            self._diagnosis_failed(result.error or RuntimeError("no diagnosis"))
            return
        self._diagnosed(problem, result.diagnosis, refine="local")  # no second Gemini call; Ollama may word it

    def _reply(self, key: str, lang: str) -> MessageRow:
        """One of Unstuck's own short replies (catalog text, with its English caption in si/ta),
        read aloud if enabled."""
        text = t(key, lang)
        caption = t("voice.caption", "en", text=t(key, "en")) if lang != "en" else None
        row = MessageRow(Sender.ASSISTANT, text, caption=caption, compact=self.compact)
        self._append(row)
        self.voice.speak(text, lang)
        return row

    def _fix_requested(self, lang: str) -> None:
        """"Fix it": show the suggested fix's dry run again. Never approves or runs anything."""
        flows = [f for slot in self.action_flows.values() for f in slot]
        flow = flows[-1] if flows else None
        offers = [o for o in self.ticket_offers if o.ticket is None]
        if flow is None and offers:
            self._reply("voice.fix_ticket", lang)  # no safe fix: point to the ticket, never auto-create it
            self.conversation_scroll.ensureWidgetVisible(offers[-1], 0, 40)
            return
        if flow is None:
            self._reply("voice.fix_none", lang)
            return
        state = flow.card.state.value
        if state not in ("loading", "preview"):
            self._reply("voice.fix_done", lang)
            return
        if state == "preview" and flow.card.preview is not None:
            from app.actions.approvals import APPROVAL_TTL_S
            from app.core.models import utc_now

            if (utc_now() - flow.card.preview.created_at).total_seconds() > APPROVAL_TTL_S * 0.75:
                flow.refresh_preview()  # a fresh dry run, so the approval won't expire
        self._reply("voice.fix_shown", lang)
        self.conversation_scroll.ensureWidgetVisible(flow.card, 0, 40)
        flow.card.setFocus()

    def _clear_thinking(self) -> None:
        if self.thinking is not None:
            self.thinking.hide()
            self.thinking.deleteLater()
            self.thinking = None
        self.busy = False
        self._update_send_state()

    def _diagnosis_failed(self, exc: Exception) -> None:
        self._clear_thinking()
        self._append(MessageRow(Sender.ASSISTANT, DIAGNOSIS_FAILED_REPLY, compact=self.compact))

    def has_work_in_flight(self) -> bool:
        """A diagnosis is running, a fix is being prepared, is waiting for APPROVE, or is running with its
        verification (a forced-end fix is a child of the fix it follows, so those count too), or an offer to
        create a ticket is unanswered, or the Gemini agent's question is waiting for an answer: so this chat
        must not be replaced."""
        if self.busy or any(offer.ticket is None for offer in self.ticket_offers):
            return True
        if self.agent_session is not None and self.agent_session.pending_question:
            return True
        return any(
            f.card.state in (CardState.LOADING, CardState.PREVIEW, CardState.RUNNING)
            or (f.verification_panel is not None and f.verification is None)
            for flows in self.action_flows.values() for flow in flows for f in (flow, *flow.children))

    def present_prepared(self, prepared: PreparedAlert, *, fresh: bool = True) -> None:
        """Show a diagnosis Unstuck prepared in the background: its own message, then the diagnosis and the fix
        card (dry run already done, so nothing is left to wait for). ``fresh`` starts a new conversation first,
        unless something is still running in this one."""
        if fresh and not self.has_work_in_flight():
            self.reset_conversation()
        if self.welcome is not None:
            self.welcome.hide()
        self._append(MessageRow(Sender.ASSISTANT, prepared.intro, is_demo=prepared.diagnosis.is_simulated,
                                compact=self.compact))
        preview = prepared.preview
        if preview is not None:  # an approval lasts 120 s from the dry run: only reuse one with time to spare
            from app.actions.approvals import APPROVAL_TTL_S
            from app.core.models import utc_now

            if (utc_now() - preview.created_at).total_seconds() > APPROVAL_TTL_S * 0.75:
                preview = None
        if prepared.diagnosis.source is DiagnosisSource.GEMINI_AGENT:
            # The background agent's card: its finished step list and summary, then the card as it is. Its text
            # already passed the agent's checks, so opening the chat asks Gemini nothing more (refine="none").
            summary = self._show_background_investigation(prepared)
            self._diagnosed(prepared.problem_text, prepared.diagnosis, session_id=prepared.session_id,
                            preview=preview, finish_turn=False, refine="none", spoken=summary)
            return
        # The user's own diagnosis, if one is running, is still running. The alert's text names its busiest app:
        # a cloud AI wording the card sees it aliased (or only the measurements), never the real name.
        self._diagnosed(prepared.problem_text, prepared.diagnosis, session_id=prepared.session_id, preview=preview,
                        finish_turn=False, app_names=prepared.app_names, fallback=prepared.numbers_text)

    def _show_background_investigation(self, prepared: PreparedAlert) -> str:
        """The background agent's reply, as the chat shows its own: "the agent looked into it", the finished step
        list, the summary (and its English caption in si/ta). Returns the summary (what is read aloud)."""
        diagnosis = prepared.diagnosis
        lang = diagnosis.language
        caption = (t("voice.caption", "en", text=t("agent.background_intro", "en")) if lang != "en" else None)
        row = MessageRow(Sender.ASSISTANT, t("agent.background_intro", lang), caption=caption,
                         is_demo=diagnosis.is_simulated, compact=self.compact)
        steps = AgentSteps(t("agent.thinking", lang))
        for name in diagnosis.agent_steps:
            steps.add_step(t(step_key(name), lang))
        steps.finish()  # it already ran: every step ticked, no spinner
        row.body.addWidget(steps)
        summary = diagnosis.agent_summary or ""
        if summary:
            text = label(summary, wrap=True)
            text.setObjectName("AgentSummary")
            text.setTextFormat(Qt.TextFormat.PlainText)
            row.body.addWidget(text)
        if lang != "en" and prepared.summary_en:
            english = label(t("voice.caption", "en", text=prepared.summary_en), "faint", wrap=True)
            english.setObjectName("AgentSummaryCaption")
            english.setTextFormat(Qt.TextFormat.PlainText)
            row.body.addWidget(english)
        self._append(row)
        return summary

    def _diagnosed(self, problem: str, diagnosis: Diagnosis, *, session_id: str | None = None,
                   preview: ActionPreview | None = None, finish_turn: bool = True, refine: str = "all",
                   spoken: str | None = None, app_names: tuple[str, ...] = (), fallback: str | None = None) -> None:
        """Show a diagnosis card (and its fix). ``refine``: "all" asks every AI provider to word it (today's
        flow), "local" only local ones (after an agent fallback), "none" keeps it as it is (the agent's own).
        ``spoken``: what to read aloud instead of the rule-based short answer. ``app_names`` / ``fallback``: app
        names ``problem`` may contain, and what a cloud AI is sent instead of it if they can't be aliased safely
        (see ``build_request``)."""
        if finish_turn:  # the diagnosis the user is waiting for has arrived
            self._clear_thinking()
        ctx = self.services.ctx
        if session_id is None:  # a prepared diagnosis was recorded when it was made
            session_id = ctx.record_diagnosis(problem, diagnosis)
        reply = MessageRow(Sender.ASSISTANT, "", is_demo=diagnosis.is_simulated, compact=self.compact)
        card = DiagnosisCard(diagnosis)
        reply.body.addWidget(card)
        self.diagnosis_cards.append(card)
        fix_slot = QVBoxLayout()
        reply.body.addLayout(fix_slot)
        self.turns[id(fix_slot)] = {"problem": problem, "diagnosis": diagnosis, "session_id": session_id,
                                    "started_at": self.tracker.started_at}
        self._show_fix(fix_slot, diagnosis, session_id, preview)
        self._append(reply)
        names = [*diagnosis_app_names(diagnosis), *diagnosis.agent_app_names, *app_names]  # for cloud speech
        self.voice.speak(spoken if spoken is not None else spoken_reply(diagnosis), diagnosis.language, names)

        if refine == "none":
            return
        cloud = refine != "local"
        providers = ctx.engine.ai_provider_names() if cloud else ctx.engine.ai_provider_names(cloud=False)
        if providers and diagnosis.issue_category is not IssueCategory.INSUFFICIENT_DATA:
            names = " → ".join(PROVIDER_NAMES.get(n, n) for n in providers)
            card.set_ai_status(f"Asking {names} to explain this in plain language…", busy=True)
            engine = ctx.engine
            run_in_background(
                lambda: (engine.refine(diagnosis, problem, names=app_names, fallback=fallback) if cloud
                         else engine.refine(diagnosis, problem, cloud=False)),
                lambda refined: self._refined(card, fix_slot, refined, session_id, problem),
                lambda exc: card.set_ai_status("AI explanation failed; showing the rule-based diagnosis.", busy=False),
                receiver=card,
            )

    def _refined(self, card: DiagnosisCard, fix_slot: QVBoxLayout, refined: Diagnosis,
                 session_id: str | None, problem: str) -> None:
        if refined.source is DiagnosisSource.RULES:
            # Every provider failed or was rejected: keep the rule-based diagnosis, say why.
            card.set_diagnosis(refined)
            details = " | ".join(refined.ai_notes)
            card.set_ai_status(f"AI explanation not used ({details}). Showing the rule-based diagnosis.", busy=False)
            return
        card.set_diagnosis(refined)
        card.set_ai_status(refined.ai_notes[-1] if refined.ai_notes else "", busy=False)
        if id(fix_slot) in self.turns:
            self.turns[id(fix_slot)]["diagnosis"] = refined
        self.services.ctx.record_diagnosis(problem, refined, session_id=session_id, refined=True)
        # Only replace the fix if the user hasn't acted on it yet and the action changed.
        flows = self.action_flows.get(id(fix_slot), [])
        untouched = all(f.card.state.value in ("loading", "preview") for f in flows)
        changed = refined.recommended_action_id != (flows[0].action_id if flows else None)
        if untouched and changed:
            clear_layout(fix_slot)
            self.action_flows[id(fix_slot)] = []
            self._show_fix(fix_slot, refined, session_id)

    def _show_fix(self, slot: QVBoxLayout, diagnosis: Diagnosis, session_id: str | None,
                  preview: ActionPreview | None = None) -> None:
        """Show a dry-run card for the recommended registry action (never anything else)."""
        action_id = diagnosis.recommended_action_id
        category = diagnosis.issue_category.value
        if category in ("no_issue_detected", "insufficient_data"):
            self._offer_ticket(slot, category)  # nothing measured to fix: IT may still help
            return
        if action_id == "create_it_ticket":
            self._offer_ticket(slot, "no_safe_fix")
            return
        if not action_id or not is_eligible(action_id, diagnosis.issue_category, diagnosis.action_params):
            return
        flow = ActionFlow(
            self.services, slot, action_id, dict(diagnosis.action_params),
            why=diagnosis.likely_contributing_factor, session_id=session_id, lang=diagnosis.language,
            simulated=diagnosis.is_simulated, category=diagnosis.issue_category.value, tracker=self.tracker,
            on_verified=lambda verification, report, s=slot: self._verified(s, verification),
            compact=self.compact, preview=preview,
        )
        self.action_flows.setdefault(id(slot), []).append(flow)

    # ------------------------------------------------------------------ IT tickets
    def _verified(self, slot: QVBoxLayout, verification) -> None:  # noqa: ANN001
        if verification.verdict.value in ("unresolved", "inconclusive"):
            self._offer_ticket(slot, verification.verdict.value)

    def _offer_ticket(self, slot: QVBoxLayout, reason: str) -> None:
        turn = self.turns.get(id(slot))
        if turn is None:
            return
        offer = TicketOffer(reason, turn["diagnosis"].language, simulated=turn["diagnosis"].is_simulated)
        offer.interview_started.connect(lambda s=slot, o=offer: self._start_interview(s, o))
        offer.question_shown.connect(lambda text, o=offer: self._speak_question(text, o.lang))
        offer.create_clicked.connect(lambda report: self.voice.stop_speaking())  # the questions are over
        offer.create_clicked.connect(lambda report, s=slot, o=offer: self._create_ticket(s, o, report))
        offer.view_clicked.connect(lambda: self.services.navigate(PageKey.TICKETS))
        slot.addWidget(offer)
        self.ticket_offers.append(offer)

    def _speak_question(self, text: str, lang: str) -> None:
        self.voice.stop_speaking()  # a quick answer moves on: never read two questions over each other
        self.voice.speak(text, lang)

    def _flow_records(self, slot: QVBoxLayout) -> list:
        from app.tickets.facts import FlowRecord

        records = []
        for flow in self.action_flows.get(id(slot), []):
            for f in (flow, *flow.children):
                if f.decision and f.card.preview is not None:
                    records.append(FlowRecord(preview=f.card.preview, decision=f.decision, decided_at=f.decided_at,
                                              result=f.card.result, verification=f.verification))
        return records

    def _start_interview(self, slot: QVBoxLayout, offer: TicketOffer) -> None:
        """"Prepare IT ticket": open the questions with the meter at what the evidence already answers, and
        capture what the ticket is about (for watching) on a worker while the user answers."""
        turn = self.turns[id(slot)]
        tickets = self.services.ctx.tickets
        diagnosis, session_id = turn["diagnosis"], turn["session_id"]
        if not diagnosis.is_simulated and session_id is None:  # say so now, not after four questions
            offer.set_failed("This session wasn't saved, so a ticket can't be generated from it.")
            return
        session = None if diagnosis.is_simulated else session_id  # demo sessions are never saved
        try:
            measured, total = tickets.triage_preview(session_id=session, problem=turn["problem"], diagnosis=diagnosis,
                                                     flows=self._flow_records(slot), started_at=turn["started_at"])
        except Exception:  # a ticket problem must never break the conversation: ask without the meter
            logger.exception("Couldn't count the triage questions for the ticket meter")
            measured, total = 0, 0
        offer.start_interview(measured, total)
        turn["reference"] = None  # None until captured: the ticket service then captures one when it writes

        def captured(reference) -> None:  # noqa: ANN001
            turn["reference"] = reference.model_dump(mode="json") if reference is not None else None

        def failed(exc: Exception) -> None:  # the ticket is still written, with a reference captured at write time
            logger.warning("Couldn't capture the ticket reference: %s", type(exc).__name__)

        try:
            self.services.ctx.verification  # noqa: B018 — build the lazy service here, never first on the worker
        except Exception:  # the capture then fails on the worker and the ticket captures one when it writes
            logger.warning("Couldn't start the verification service", exc_info=True)
        run_in_background(lambda: tickets.capture_reference(diagnosis, session_id=session), captured, failed,
                          receiver=offer)

    def _create_ticket(self, slot: QVBoxLayout, offer: TicketOffer, report: dict[str, str] | None = None) -> None:
        turn = self.turns[id(slot)]
        tickets = self.services.ctx.tickets
        diagnosis = turn["diagnosis"]
        reference = turn.get("reference")  # None if the capture hasn't finished: never wait for it
        try:
            if diagnosis.is_simulated:  # demo sessions are never saved: build from what's on screen
                ticket = tickets.create_from_screen(turn["problem"], diagnosis, self._flow_records(slot),
                                                    turn["started_at"], user_report=report, reference=reference)
            elif turn["session_id"] is None:
                offer.set_failed("This session wasn't saved, so a ticket can't be generated from it.")
                return
            else:
                ticket = tickets.create_for_session(turn["session_id"], user_report=report, reference=reference)
        except Exception as exc:  # a ticket problem must never break the conversation
            offer.set_failed(f"Couldn't prepare the ticket: {type(exc).__name__}")
            return
        offer.set_created(ticket)
        self.tracker.interaction()
        if tickets.ai_available:
            offer.set_status("Asking Gemini to write a readable summary from the facts…")
            run_in_background(lambda: tickets.improve_with_ai(ticket),
                              lambda t: offer.set_status(f"Summary written by {t.writer} from the facts. The facts "
                                                         "are unchanged."),
                              lambda exc: offer.set_status(f"Template summary kept ({str(exc)[:120]})."),
                              receiver=offer)
        else:
            offer.set_status("Written from the evidence template (Gemini not available).")

    @property
    def action_cards(self) -> list[ActionCard]:
        cards = []
        for flows in self.action_flows.values():
            for flow in flows:
                cards.append(flow.card)
                cards.extend(child.card for child in flow.children)
        return cards
