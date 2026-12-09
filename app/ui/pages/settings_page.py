"""Settings: AI providers, language, privacy, demo mode and system readiness.

Changes are validated and saved to the local database (non-secret values only). The Gemini
API key is never entered or stored here — it is read from the environment / .env file.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QHBoxLayout,
    QLineEdit,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from app import __version__
from app.config import (
    MAX_AGENT_DAILY_TOKENS,
    MIN_AGENT_DAILY_TOKENS,
    PROJECT_ROOT,
    AIProvider,
    Language,
    LauncherMode,
    ThemeMode,
)
from app.core.errors import ConfigError
from app.core.greeting import MAX_NAME_LENGTH, clean_name
from app.core.health import check_ollama
from app.core.models import HealthCheckResult, HealthState
from app.ui.components.badges import Pill, StatusBadge
from app.ui.components.banner import Banner
from app.ui.components.card import Card
from app.ui.components.common import button, clear_layout, divider, icon_label, label, logo_label, repolish
from app.ui.components.health_panel import HealthPanel
from app.ui.components.page import Page
from app.ui.components.responsive_grid import ResponsiveGrid
from app.ui.components.toggle import ToggleSwitch
from app.ui.pages.assistant_page import LANGUAGE_OPTIONS
from app.ui.services import UiServices
from app.ui.styles.theme import PALETTE
from app.ui.workers import run_in_background

PROVIDER_OPTIONS: list[tuple[AIProvider, str]] = [
    (AIProvider.AUTO, "Automatic (best available)"),
    (AIProvider.GEMINI, "Google Gemini (cloud, free tier)"),
    (AIProvider.OLLAMA, "Ollama / Gemma (local)"),
    (AIProvider.RULES, "Offline rules only"),
]

LAUNCHER_OPTIONS: list[tuple[LauncherMode, str]] = [
    (LauncherMode.FLOATING, "Floating icon + tray"),
    (LauncherMode.TRAY, "Tray icon only"),
    (LauncherMode.OFF, "Off (closing the dashboard quits Unstuck)"),
]

THEME_OPTIONS: list[tuple[ThemeMode, str]] = [
    (ThemeMode.SYSTEM, "Match Windows"),
    (ThemeMode.LIGHT, "Light"),
    (ThemeMode.DARK, "Dark"),
]

NEVER_COLLECTED = ["Keystrokes", "Screenshots", "Browsing history", "Window titles", "Personal files"]


def _gemini_provider(settings):  # noqa: ANN001, ANN202
    from app.ai.gemini import GeminiProvider

    return GeminiProvider(settings)


def setting_row(title: str, description: str, control: QWidget) -> QWidget:
    row = QWidget()
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 4, 0, 4)
    layout.setSpacing(16)
    text = QVBoxLayout()
    text.setSpacing(2)
    text.addWidget(label(title))
    if description:
        text.addWidget(label(description, "faint", wrap=True))
    layout.addLayout(text, 1)
    layout.addWidget(control)
    return row


def _combo(options: list[tuple[Any, str]], width: int = 210) -> QComboBox:
    combo = QComboBox()
    for value, text in options:
        combo.addItem(text, value)
    combo.setMinimumWidth(width)
    return combo


def _line_edit(width: int = 210) -> QLineEdit:
    edit = QLineEdit()
    edit.setMinimumWidth(width)
    return edit


class SettingsPage(Page):
    def __init__(self, services: UiServices) -> None:
        super().__init__("Settings", "Choose how Unstuck thinks, talks and handles your data.")
        self.services = services

        self.discard_button = button("Discard", variant="ghost")
        self.save_button = button("Save changes", icon_name="approve")
        self.discard_button.clicked.connect(self.refresh)
        self.save_button.clicked.connect(self.save)
        self.header_actions.addWidget(self.discard_button)
        self.header_actions.addWidget(self.save_button)

        self.error_slot = QVBoxLayout()
        self.body.addLayout(self.error_slot)

        grid = ResponsiveGrid(min_column_width=460, max_columns=2)
        grid.add(self._build_ai_card())
        grid.add(self._build_gemini_card())
        grid.add(self._build_ollama_card())
        grid.add(self._build_language_card())
        grid.add(self._build_privacy_card())
        grid.add(self._build_network_card())
        grid.add(self._build_verification_card())
        grid.add(self._build_voice_card())
        grid.add(self._build_desktop_card())
        grid.add(self._build_demo_card())
        grid.add(self._build_appearance_card())
        self.body.addWidget(grid)

        readiness = Card("System readiness", icon_name="shield")
        self.health_panel = HealthPanel(services.ctx.health_check)
        readiness.body.addWidget(self.health_panel)
        self.body.addWidget(readiness)
        self.body.addWidget(self._build_about_card())
        self.body.addStretch(1)

        for signal in (
            self.provider_combo.currentIndexChanged,
            self.gemini_model_edit.textChanged,
            self.ollama_url_edit.textChanged,
            self.ollama_model_edit.textChanged,
            self.language_combo.currentIndexChanged,
            self.user_name_edit.textChanged,
            self.network_host_edit.textChanged,
            self.network_port_spin.valueChanged,
            self.verify_window_spin.valueChanged,
            self.baseline_minutes_spin.valueChanged,
            self.baseline_interactions_spin.valueChanged,
            self.agent_budget_spin.valueChanged,
            self.launcher_combo.currentIndexChanged,
            self.theme_combo.currentIndexChanged,
        ):
            signal.connect(self._update_dirty)
        for toggle in (self.offline_toggle, self.ollama_toggle, self.share_toggle, self.demo_toggle,
                       self.network_toggle, self.speak_replies_toggle,
                       self.startup_toggle, self.background_toggle, self.alerts_toggle,
                       self.voice_mode_toggle, self.agent_toggle, self.background_agent_toggle):
            toggle.toggled.connect(self._update_dirty)
        self._health_started = False

    # ------------------------------------------------------------------ cards
    def _build_ai_card(self) -> Card:
        card = Card("AI provider", icon_name="robot")
        self.provider_combo = _combo(PROVIDER_OPTIONS)
        self.provider_combo.setAccessibleName("AI provider")
        card.body.addWidget(setting_row("Provider", "Which engine explains problems. Rules always work offline.",
                                        self.provider_combo))
        self.offline_toggle = ToggleSwitch()
        self.offline_toggle.setAccessibleName("Offline mode")
        card.body.addWidget(setting_row("Offline mode", "Never contact any AI service, even if configured.",
                                        self.offline_toggle))
        card.body.addStretch(1)
        return card

    def _build_gemini_card(self) -> Card:
        card = Card("Google Gemini", icon_name="cloud")
        self.gemini_key_badge = StatusBadge(HealthState.SKIPPED)
        card.body.addWidget(setting_row(
            "API key",
            "Read from GEMINI_API_KEY in your .env file. Unstuck never stores keys in its database.",
            self.gemini_key_badge,
        ))
        self.gemini_model_edit = _line_edit()
        self.gemini_model_edit.setAccessibleName("Gemini model")
        self.gemini_model_edit.setPlaceholderText("gemini-3.5-flash-lite")
        card.body.addWidget(setting_row("Model", "Any Gemini model your key can use.", self.gemini_model_edit))
        env_button = button("Open .env folder", variant="ghost", icon_name="folder")
        env_button.clicked.connect(lambda: self._open_folder(PROJECT_ROOT))
        self.gemini_test_button = button("Test Gemini", variant="ghost", icon_name="lightning")
        self.gemini_test_button.setToolTip("Sends one tiny request (no laptop data) to check the key and model.")
        self.gemini_test_button.clicked.connect(self.test_gemini)
        self.gemini_result = StatusBadge(HealthState.SKIPPED, text="Not tested")
        self.gemini_result_detail = label("", "faint", wrap=True)
        result_col = QVBoxLayout()
        result_col.setSpacing(2)
        result_col.addWidget(self.gemini_result)
        result_col.addWidget(self.gemini_result_detail)
        row = QHBoxLayout()
        row.addLayout(result_col, 1)
        row.addWidget(env_button)
        row.addWidget(self.gemini_test_button)
        card.body.addLayout(row)
        card.body.addWidget(divider())
        self.agent_toggle = ToggleSwitch()
        self.agent_toggle.setAccessibleName("Gemini agent")
        card.body.addWidget(setting_row(
            "Gemini agent",
            "Lets Gemini look into a problem with read-only checks before it answers, and ask you a short "
            "question when it needs one. It sends only summarized, anonymized results (process names are "
            "aliased; no paths, user or computer names), never runs anything itself, and every fix still needs "
            "your approval. Needs the key above; off, offline or out of budget means the built-in rules answer.",
            self.agent_toggle))
        self.background_agent_toggle = ToggleSwitch()
        background_agent_title = ("Let the Gemini agent investigate red alerts in the background (sends redacted "
                                  "measurements to Google)")
        self.background_agent_toggle.setAccessibleName(background_agent_title)
        card.body.addWidget(setting_row(
            background_agent_title,
            "When the floating icon glows red, the agent looks into it on its own (no questions), so the chat "
            "opens with its findings and a fix ready for your approval. Off: the built-in rules prepare the card "
            "and nothing is sent until you open the chat. Needs the Gemini agent switch above.",
            self.background_agent_toggle))
        self.agent_budget_spin = QSpinBox()
        self.agent_budget_spin.setRange(MIN_AGENT_DAILY_TOKENS, MAX_AGENT_DAILY_TOKENS)
        self.agent_budget_spin.setSingleStep(10_000)
        self.agent_budget_spin.setSuffix(" tokens")
        self.agent_budget_spin.setAccessibleName("Gemini agent daily token budget")
        self.agent_budget_spin.setMinimumWidth(150)
        card.body.addWidget(setting_row(
            "Daily token budget",
            "The most the agent may use per day. Resets at local midnight; when it is used up, the rules answer.",
            self.agent_budget_spin))
        self.agent_used_label = label("", "faint")
        card.body.addWidget(self.agent_used_label)
        card.body.addStretch(1)
        return card

    def _build_ollama_card(self) -> Card:
        card = Card("Ollama (local)", icon_name="laptop")
        self.ollama_toggle = ToggleSwitch()
        self.ollama_toggle.setAccessibleName("Use Ollama")
        card.body.addWidget(setting_row("Use Ollama", "Run Gemma locally — nothing leaves this laptop.",
                                        self.ollama_toggle))
        self.ollama_url_edit = _line_edit()
        self.ollama_url_edit.setAccessibleName("Ollama URL")
        card.body.addWidget(setting_row("Server URL", "", self.ollama_url_edit))
        self.ollama_model_edit = _line_edit()
        self.ollama_model_edit.setAccessibleName("Ollama model")
        card.body.addWidget(setting_row("Model", "", self.ollama_model_edit))
        test_row = QHBoxLayout()
        self.ollama_result = StatusBadge(HealthState.SKIPPED, text="Not tested")
        self.ollama_result_detail = label("", "faint", wrap=True)
        test_col = QVBoxLayout()
        test_col.setSpacing(2)
        test_col.addWidget(self.ollama_result)
        test_col.addWidget(self.ollama_result_detail)
        test_row.addLayout(test_col, 1)
        self.ollama_test_button = button("Test connection", variant="ghost", icon_name="lightning")
        self.ollama_test_button.clicked.connect(self.test_ollama)
        test_row.addWidget(self.ollama_test_button)
        card.body.addLayout(test_row)
        card.body.addStretch(1)
        return card

    def _build_language_card(self) -> Card:
        card = Card("Language and greeting", icon_name="translate")
        self.language_combo = _combo(LANGUAGE_OPTIONS)
        self.language_combo.setAccessibleName("Default language")
        card.body.addWidget(setting_row("Default language", "Used by the assistant and voice features.",
                                        self.language_combo))
        self.user_name_edit = _line_edit()
        self.user_name_edit.setMaxLength(MAX_NAME_LENGTH)
        self.user_name_edit.setPlaceholderText("Optional")
        self.user_name_edit.setAccessibleName("Your name")
        card.body.addWidget(setting_row(
            "Your name", "Used only to greet you (\"Good morning, …\"). It stays on this laptop, except that Voice "
            "mode, if you turn it on, says it aloud through Google Gemini. It is never sent to any other AI service. "
            "Leave empty for a greeting without a name.", self.user_name_edit))
        card.body.addStretch(1)
        return card

    def _build_privacy_card(self) -> Card:
        card = Card("Privacy", icon_name="lock")
        card.body.addWidget(label("NEVER COLLECTED", "section"))
        chips = QHBoxLayout()
        chips.setSpacing(6)
        for item in NEVER_COLLECTED:
            chips.addWidget(Pill(item, PALETTE.ok))
        chips.addStretch(1)
        card.body.addLayout(chips)
        card.body.addWidget(divider())
        self.share_toggle = ToggleSwitch()
        self.share_toggle.setAccessibleName("Share process names with cloud AI")
        card.body.addWidget(setting_row(
            "Share process names with cloud AI",
            "Process names can reveal what you work on. Local providers never send data off this laptop.",
            self.share_toggle,
        ))
        card.body.addStretch(1)
        return card

    def _build_network_card(self) -> Card:
        card = Card("Network checks", icon_name="network")
        self.network_toggle = ToggleSwitch()
        self.network_toggle.setAccessibleName("Network checks")
        card.body.addWidget(setting_row(
            "Check connectivity every 10 s",
            "Opens and closes a TCP connection to the test endpoint (no data sent). If it fails, two "
            "public addresses (1.1.1.1, 8.8.8.8) are tried to tell an internet outage from an endpoint outage.",
            self.network_toggle,
        ))
        self.network_host_edit = _line_edit()
        self.network_host_edit.setAccessibleName("Network test host")
        card.body.addWidget(setting_row("Test endpoint", "Host name or IPv4 address.", self.network_host_edit))
        self.network_port_spin = QSpinBox()
        self.network_port_spin.setRange(1, 65535)
        self.network_port_spin.setAccessibleName("Network test port")
        self.network_port_spin.setMinimumWidth(110)
        card.body.addWidget(setting_row("Port", "", self.network_port_spin))
        card.body.addStretch(1)
        return card

    def _build_verification_card(self) -> Card:
        card = Card("Verification & productivity", icon_name="gauge")
        self.verify_window_spin = QSpinBox()
        self.verify_window_spin.setRange(15, 120)
        self.verify_window_spin.setSuffix(" s")
        self.verify_window_spin.setAccessibleName("Verification window")
        self.verify_window_spin.setMinimumWidth(110)
        card.body.addWidget(setting_row(
            "Measure after a fix for",
            "After an approved fix, Unstuck compares measurements from before and after it. Longer windows "
            "are more reliable; the app stays usable while it measures.",
            self.verify_window_spin,
        ))
        self.baseline_minutes_spin = QDoubleSpinBox()
        self.baseline_minutes_spin.setRange(0, 1440)
        self.baseline_minutes_spin.setDecimals(1)
        self.baseline_minutes_spin.setSingleStep(0.5)
        self.baseline_minutes_spin.setSuffix(" min")
        self.baseline_minutes_spin.setSpecialValueText("Not set")
        self.baseline_minutes_spin.setAccessibleName("Manual baseline minutes")
        self.baseline_minutes_spin.setMinimumWidth(110)
        card.body.addWidget(setting_row(
            "Your manual baseline",
            "Time it took YOU to diagnose and fix a typical slowdown without Unstuck (use a stopwatch). "
            "Used only to compare with measured times; Unstuck never fills this in.",
            self.baseline_minutes_spin,
        ))
        self.baseline_interactions_spin = QSpinBox()
        self.baseline_interactions_spin.setRange(0, 1000)
        self.baseline_interactions_spin.setSpecialValueText("Not set")
        self.baseline_interactions_spin.setAccessibleName("Manual baseline interactions")
        self.baseline_interactions_spin.setMinimumWidth(110)
        card.body.addWidget(setting_row("Steps it took (optional)",
                                        "Clicks, messages or calls you needed without Unstuck.",
                                        self.baseline_interactions_spin))
        card.body.addStretch(1)
        return card

    def _build_voice_card(self) -> Card:
        card = Card("Voice", icon_name="mic")
        card.body.addWidget(label(
            "Talk to Unstuck in Voice mode and hear replies. What works depends on what is installed: checked "
            "below, never assumed.", "muted", wrap=True))
        self.voice_support_box = QVBoxLayout()
        self.voice_support_box.setSpacing(4)
        card.body.addLayout(self.voice_support_box)
        self.speak_replies_toggle = ToggleSwitch()
        self.speak_replies_toggle.setAccessibleName("Speak replies")
        card.body.addWidget(setting_row("Speak replies", "Read replies aloud with an installed Windows voice. "
                                        "Languages without a voice are shown as text.", self.speak_replies_toggle))
        self.mic_status = label("", "faint", wrap=True)
        mic_button = button("Microphone privacy settings", variant="ghost", icon_name="lock")
        mic_button.clicked.connect(lambda: QDesktopServices.openUrl(QUrl("ms-settings:privacy-microphone")))
        row = QHBoxLayout()
        row.addWidget(self.mic_status, 1)
        row.addWidget(mic_button)
        card.body.addLayout(row)
        card.body.addWidget(divider())
        self.voice_mode_toggle = ToggleSwitch()
        self.voice_mode_toggle.setAccessibleName("Voice mode with Gemini Live")
        card.body.addWidget(setting_row(
            "Voice mode, hands-free (Gemini Live, cloud)",
            "A voice conversation in the chat: just talk and Unstuck answers out loud. While it is open, your "
            "voice, your name if you set one (it says hello by name) and Unstuck's replies are streamed to Google "
            "Gemini. In English, Sinhala or Tamil (the language chosen in the chat's menu). Nothing is "
            "kept, and fixes still need your approval.", self.voice_mode_toggle))
        card.body.addStretch(1)
        return card

    def _refresh_voice(self) -> None:
        from app.voice.microphone import Permission, input_device_count, microphone_permission

        voice = self.services.ctx.voice
        clear_layout(self.voice_support_box)
        names = {"en": "English", "si": "Sinhala", "ta": "Tamil"}
        colors = {"supported": PALETTE.ok, "experimental": PALETTE.warning, "unavailable": PALETTE.neutral}
        self.voice_support_rows = {}
        for lang, name in names.items():
            s = voice.support(lang)
            row = QHBoxLayout()
            row.setSpacing(8)
            row.addWidget(label(name), 1)
            spoken = Pill(f"Voice: {s.output_voice or 'none'}" if s.output.value != "unavailable"
                          else "Replies: text only", colors[s.output.value])
            spoken.setToolTip(s.output_note or (s.output_voice or ""))
            row.addWidget(spoken)
            self.voice_support_box.addLayout(row)
            self.voice_support_rows[lang] = (s, spoken.text())
        permission = microphone_permission()
        devices = input_device_count()
        if permission is Permission.DENIED:
            self.mic_status.setText("Microphone: blocked for desktop apps in Windows privacy settings.")
        elif devices == 0:
            self.mic_status.setText("Microphone: none found.")
        else:
            self.mic_status.setText(f"Microphone: allowed · {devices} input device(s).")

    def _build_desktop_card(self) -> Card:
        card = Card("Desktop", icon_name="laptop")
        self.launcher_combo = _combo(LAUNCHER_OPTIONS, width=250)
        self.launcher_combo.setAccessibleName("Floating icon and tray")
        card.body.addWidget(setting_row(
            "Floating icon and tray",
            "How Unstuck stays within reach. With Off, closing the dashboard quits Unstuck.",
            self.launcher_combo))
        self.startup_toggle = ToggleSwitch()
        self.startup_toggle.setAccessibleName("Start Unstuck when I sign in to Windows")
        card.body.addWidget(setting_row(
            "Start Unstuck when I sign in to Windows",
            "Adds one startup entry for your account only. No administrator rights; switching this off "
            "removes it.", self.startup_toggle))
        self.background_toggle = ToggleSwitch()
        self.background_toggle.setAccessibleName("Start without opening the dashboard")
        card.body.addWidget(setting_row(
            "Start without opening the dashboard (after the first run)",
            "Unstuck starts quietly with the floating icon or tray icon.", self.background_toggle))
        self.alerts_toggle = ToggleSwitch()
        self.alerts_toggle.setAccessibleName("Glow red and prepare a fix when the dot stays red")
        card.body.addWidget(setting_row(
            "Glow red and prepare a fix when the dot stays red",
            "When CPU, memory or a drive stays in the red for a few seconds, the floating icon glows and Unstuck "
            "has a diagnosis and fix ready in the chat. It never fixes anything on its own.", self.alerts_toggle))
        card.body.addStretch(1)
        return card

    def _build_demo_card(self) -> Card:
        card = Card("Demo mode", icon_name="flask")
        self.demo_toggle = ToggleSwitch()
        self.demo_toggle.setAccessibleName("Demo mode")
        card.body.addWidget(setting_row(
            "Show sample data",
            "Fills pages with clearly labelled DEMO DATA for presentations. Nothing is executed or saved.",
            self.demo_toggle,
        ))
        card.body.addStretch(1)
        return card

    def _build_appearance_card(self) -> Card:
        card = Card("Appearance", icon_name="theme")
        self.theme_combo = _combo(THEME_OPTIONS)
        self.theme_combo.setAccessibleName("Theme")
        card.body.addWidget(setting_row(
            "Theme",
            "Light or Dark for every Unstuck window. Match Windows follows your Windows colour setting (Dark when "
            "Windows doesn't say). Applied when you save.", self.theme_combo))
        card.body.addStretch(1)
        return card

    def _build_about_card(self) -> Card:
        card = Card("About", icon_name="info")
        row = QHBoxLayout()
        self.about_logo = logo_label(20)
        row.addWidget(self.about_logo)
        row.addWidget(label(f"Unstuck {__version__}"))
        # A long path has no wrap points; let it clip (full path in the tooltip) rather than
        # forcing the whole page wider than the window.
        path_label = label(f"·  Logs: {self.services.ctx.log_file}", "faint")
        path_label.setToolTip(str(self.services.ctx.log_file))
        path_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        row.addWidget(path_label, 1)
        logs_button = button("Open logs folder", variant="ghost", icon_name="folder")
        logs_button.clicked.connect(lambda: self._open_folder(self.services.ctx.log_file.parent))
        row.addWidget(logs_button)
        card.body.addLayout(row)
        return card

    # ------------------------------------------------------------------ form <-> settings
    def form_values(self) -> dict[str, Any]:
        return {
            # Qt stores enum item data as plain strings; convert back.
            "ai_provider": AIProvider(self.provider_combo.currentData()),
            "offline_mode": self.offline_toggle.isChecked(),
            "gemini_model": self.gemini_model_edit.text().strip(),
            "ollama_enabled": self.ollama_toggle.isChecked(),
            "ollama_url": self.ollama_url_edit.text().strip(),
            "ollama_model": self.ollama_model_edit.text().strip(),
            "language": Language(self.language_combo.currentData()),
            "share_process_names_with_cloud_ai": self.share_toggle.isChecked(),
            "demo_mode": self.demo_toggle.isChecked(),
            "network_checks_enabled": self.network_toggle.isChecked(),
            "network_test_host": self.network_host_edit.text().strip(),
            "network_test_port": self.network_port_spin.value(),
            "verification_window_s": self.verify_window_spin.value(),
            "manual_baseline_minutes": self.baseline_minutes_spin.value() or None,  # 0 = not set
            "manual_baseline_interactions": self.baseline_interactions_spin.value() or None,
            "voice_speak_replies": self.speak_replies_toggle.isChecked(),
            "launcher_mode": LauncherMode(self.launcher_combo.currentData()),
            "theme": ThemeMode(self.theme_combo.currentData()),
            "start_with_windows": self.startup_toggle.isChecked(),
            "start_in_background": self.background_toggle.isChecked(),
            "critical_alerts_enabled": self.alerts_toggle.isChecked(),
            "gemini_voice_mode_enabled": self.voice_mode_toggle.isChecked(),
            # Turning Voice mode on here, under the text that says the name is sent too, also agrees to the name.
            "voice_name_consent": self.services.ctx.settings.voice_name_consent
                                  or (self.voice_mode_toggle.isChecked()
                                      and not self.services.ctx.settings.gemini_voice_mode_enabled),
            "agent_enabled": self.agent_toggle.isChecked(),
            "agent_daily_token_budget": self.agent_budget_spin.value(),
            "background_agent_enabled": self.background_agent_toggle.isChecked(),
            "user_name": clean_name(self.user_name_edit.text()),
            # A name given here answers the chat's one-time question too (clearing it later never re-asks).
            "name_prompt_done": self.services.ctx.settings.name_prompt_done
                                or bool(clean_name(self.user_name_edit.text())),
        }

    def changes(self) -> dict[str, Any]:
        current = self.services.ctx.settings
        return {k: v for k, v in self.form_values().items() if getattr(current, k) != v}

    def refresh(self) -> None:
        s = self.services.ctx.settings
        widgets = (self.provider_combo, self.gemini_model_edit, self.ollama_url_edit, self.ollama_model_edit,
                   self.language_combo, self.user_name_edit, self.offline_toggle, self.ollama_toggle,
                   self.share_toggle,
                   self.demo_toggle, self.network_toggle, self.network_host_edit, self.network_port_spin,
                   self.verify_window_spin, self.baseline_minutes_spin, self.baseline_interactions_spin,
                   self.speak_replies_toggle, self.launcher_combo, self.startup_toggle, self.background_toggle,
                   self.alerts_toggle, self.voice_mode_toggle, self.agent_toggle, self.agent_budget_spin,
                   self.background_agent_toggle, self.theme_combo)
        for w in widgets:
            w.blockSignals(True)
        self.provider_combo.setCurrentIndex(self.provider_combo.findData(s.ai_provider))
        self.offline_toggle.setChecked(s.offline_mode)
        self.gemini_model_edit.setText(s.gemini_model)
        self.ollama_toggle.setChecked(s.ollama_enabled)
        self.ollama_url_edit.setText(s.ollama_url)
        self.ollama_model_edit.setText(s.ollama_model)
        self.language_combo.setCurrentIndex(self.language_combo.findData(s.language))
        self.user_name_edit.setText(s.user_name)
        self.share_toggle.setChecked(s.share_process_names_with_cloud_ai)
        self.demo_toggle.setChecked(s.demo_mode)
        self.network_toggle.setChecked(s.network_checks_enabled)
        self.network_host_edit.setText(s.network_test_host)
        self.network_port_spin.setValue(s.network_test_port)
        self.verify_window_spin.setValue(s.verification_window_s)
        self.baseline_minutes_spin.setValue(s.manual_baseline_minutes or 0)
        self.baseline_interactions_spin.setValue(s.manual_baseline_interactions or 0)
        self.speak_replies_toggle.setChecked(s.voice_speak_replies)
        self.launcher_combo.setCurrentIndex(self.launcher_combo.findData(s.launcher_mode))
        self.theme_combo.setCurrentIndex(self.theme_combo.findData(s.theme))
        self.startup_toggle.setChecked(s.start_with_windows)
        self.background_toggle.setChecked(s.start_in_background)
        self.alerts_toggle.setChecked(s.critical_alerts_enabled)
        self.voice_mode_toggle.setChecked(s.gemini_voice_mode_enabled)
        self.agent_toggle.setChecked(s.agent_enabled)
        self.agent_budget_spin.setValue(s.agent_daily_token_budget)
        self.background_agent_toggle.setChecked(s.background_agent_enabled)
        for w in widgets:
            w.blockSignals(False)
        self.agent_used_label.setText(f"Used today: {self.services.ctx.agent_budget.used_today():,} tokens")

        has_key = s.gemini_api_key is not None and bool(s.gemini_api_key.get_secret_value())
        if has_key:
            self.gemini_key_badge.set_state(HealthState.OK, "Configured")
        else:
            self.gemini_key_badge.set_state(HealthState.SKIPPED, "Not set")
        clear_layout(self.error_slot)
        self._refresh_voice()
        self._set_invalid(self.ollama_url_edit, False)
        self._set_invalid(self.network_host_edit, False)
        self._update_dirty()
        if not self._health_started:
            self._health_started = True
            self.health_panel.refresh()

    def sync_theme(self) -> None:
        """Show the saved theme (after the sidebar's quick switch) without touching other unsaved edits."""
        self.theme_combo.blockSignals(True)
        self.theme_combo.setCurrentIndex(self.theme_combo.findData(self.services.ctx.settings.theme))
        self.theme_combo.blockSignals(False)
        self._update_dirty()

    def _update_dirty(self) -> None:
        dirty = bool(self.changes())
        self.save_button.setEnabled(dirty)
        self.discard_button.setEnabled(dirty)
        self.gemini_model_edit.setEnabled(not self.offline_toggle.isChecked())
        self.gemini_test_button.setEnabled(not self.offline_toggle.isChecked() and self._has_gemini_key())
        self.network_host_edit.setEnabled(self.network_toggle.isChecked())
        self.network_port_spin.setEnabled(self.network_toggle.isChecked())
        # The background agent is the Gemini agent run on its own: greyed out (value kept) while that is off.
        self.background_agent_toggle.setEnabled(self.agent_toggle.isChecked())

    def _has_gemini_key(self) -> bool:
        key = self.services.ctx.settings.gemini_api_key
        return key is not None and bool(key.get_secret_value())

    @staticmethod
    def _set_invalid(widget: QWidget, invalid: bool) -> None:
        widget.setProperty("invalid", invalid)
        repolish(widget)

    def save(self) -> None:
        changes = self.changes()
        if not changes:
            return
        clear_layout(self.error_slot)
        try:
            self.services.ctx.update_preferences(changes)
        except ConfigError as exc:
            self._set_invalid(self.ollama_url_edit, "ollama_url" in str(exc))
            self._set_invalid(self.network_host_edit, "network_test_host" in str(exc))
            self.error_slot.addWidget(Banner("error", f"Not saved — {exc}"))
            return
        self.services.notify("Settings saved.")
        # update_preferences publishes SETTINGS_CHANGED; the window refreshes every page.

    # ------------------------------------------------------------------ actions
    def test_ollama(self) -> None:
        try:
            probe_settings = self.services.ctx.settings.with_preferences(
                {"ollama_enabled": True, "offline_mode": False,
                 "ollama_url": self.ollama_url_edit.text().strip(),
                 "ollama_model": self.ollama_model_edit.text().strip()}
            )
        except ConfigError as exc:
            self._show_ollama_result(HealthState.ERROR, "Invalid settings", str(exc))
            return
        self.ollama_test_button.setEnabled(False)
        self.ollama_result.set_state(HealthState.SKIPPED, "Testing…")
        self.ollama_result_detail.setText("")
        run_in_background(
            lambda: check_ollama(probe_settings),
            self._ollama_done,
            lambda exc: self._show_ollama_result(HealthState.ERROR, "Test failed", str(exc)),
            receiver=self,
        )

    def test_gemini(self) -> None:
        from app.ai.base import AIProviderError

        model = self.gemini_model_edit.text().strip()
        try:
            settings = self.services.ctx.settings.with_preferences({"gemini_model": model or "x"})
            provider = self.gemini_provider_factory(settings)
        except (ConfigError, AIProviderError) as exc:
            self._show_gemini_result(HealthState.ERROR, "Not configured", str(exc))
            return
        self.gemini_test_button.setEnabled(False)
        self.gemini_result.set_state(HealthState.SKIPPED, "Testing…")
        self.gemini_result_detail.setText("")
        run_in_background(
            provider.ping,
            lambda name: self._show_gemini_result(HealthState.OK, "Working", f"Model {name} answered."),
            lambda exc: self._show_gemini_result(HealthState.ERROR, "Failed", str(exc)),
            receiver=self,
        )

    # Swappable in tests (the real provider needs a key and network access).
    gemini_provider_factory = staticmethod(lambda settings: _gemini_provider(settings))

    def _show_gemini_result(self, state: HealthState, text: str, detail: str) -> None:
        self.gemini_test_button.setEnabled(True)
        self.gemini_result.set_state(state, text)
        self.gemini_result_detail.setText(detail)

    def _ollama_done(self, result: HealthCheckResult) -> None:
        text = {HealthState.OK: "Connected", HealthState.WARNING: "Not ready"}.get(result.state, "Not connected")
        self._show_ollama_result(result.state, text, result.detail)

    def _show_ollama_result(self, state: HealthState, text: str, detail: str) -> None:
        self.ollama_test_button.setEnabled(True)
        self.ollama_result.set_state(state, text)
        self.ollama_result_detail.setText(detail)

    def _open_folder(self, path) -> None:  # noqa: ANN001
        path.mkdir(parents=True, exist_ok=True)
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            self.services.notify(f"Couldn't open {path}")

