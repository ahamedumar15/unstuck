"""Overview "Instant fixes": fixes the rules found in the current measurements, one click each.

The single click is the approval of a dry run that is already on screen (the compact fix card
shows what will change, the risk, whether it can be undone, and "Details" for the full preview).
Nothing is executed without that click, and every fix takes the normal path: fresh dry run →
execution → before/after verification. Only fixes the rules actually found are shown. When the
measurements are normal, the card says so and suggests nothing.
"""

from __future__ import annotations

import logging
import time

from PySide6.QtCore import QSize
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from app.diagnosis.engine import InstantFixes
from app.ui.action_flow import ActionFlow
from app.ui.components.badges import DemoBadge, Pill
from app.ui.components.card import Card
from app.ui.components.common import button, clear_layout, icon_label, label
from app.ui.components.state_view import Spinner
from app.ui.icons import icon
from app.ui.services import UiServices
from app.ui.styles.theme import PALETTE
from app.ui.workers import run_in_background

logger = logging.getLogger(__name__)

AUTO_RESCAN_S = 60.0  # re-measure when the Overview is shown again after this long
CATEGORY_LABEL = {"high_cpu": "High CPU use", "high_memory": "High memory use", "low_disk": "Low disk space",
                  "network": "Network problem"}
SEVERITY_COLOR = {"high": PALETTE.error, "medium": PALETTE.warning, "low": PALETTE.accent}
# What "Ask Unstuck about this" sends to the assistant (it is diagnosed like any message).
ASK_TEXT = {"high_cpu": "My laptop is very slow", "high_memory": "My laptop is running out of memory",
            "low_disk": "I'm running out of disk space", "network": "My internet connection is slow"}


class InstantFixesCard(Card):
    def __init__(self, services: UiServices) -> None:
        super().__init__("Instant fixes", icon_name="lightning", icon_color=PALETTE.warning)
        self.services = services
        self.flows: list[ActionFlow] = []
        self.result: InstantFixes | None = None
        self.scanning = False
        self._last_scan = 0.0
        self._last_demo: bool | None = None
        self.demo_badge = DemoBadge()
        self.demo_badge.hide()
        self.add_header_widget(self.demo_badge)
        self.check_button = button("Check again", variant="ghost", icon_name="refresh")
        self.check_button.clicked.connect(lambda: self.refresh(force=True))
        self.add_header_widget(self.check_button)
        self.body.addWidget(label("Problems Unstuck measured on your laptop, each with one safe fix. You see exactly "
                                  "what it will do first; nothing runs until you approve it.", "muted", wrap=True))
        status = QHBoxLayout()
        status.setSpacing(8)
        self.spinner = Spinner(14)
        status.addWidget(self.spinner)
        self.status_icon = icon_label("approve", PALETTE.ok, 15)
        status.addWidget(self.status_icon)
        self.status_label = label("", "muted", wrap=True)
        status.addWidget(self.status_label, 1)
        self.body.addLayout(status)
        self.list = QVBoxLayout()
        self.list.setSpacing(12)
        self.body.addLayout(self.list)

    # ------------------------------------------------------------------ scanning
    @property
    def busy(self) -> bool:
        """A fix is running or being verified: don't replace it with a new scan."""
        for flow in self.flows:
            for f in (flow, *flow.children):
                if f.card.state.value == "running":
                    return True
                if f.verification_panel is not None and f.verification is None:
                    return True
        return False

    @property
    def acted_on(self) -> bool:
        return any(f.decision for flow in self.flows for f in (flow, *flow.children))

    def refresh(self, force: bool = False) -> None:
        demo = self.services.ctx.settings.demo_mode
        if demo != self._last_demo:
            force = True  # live ↔ demo: the old fixes belong to the other data source
        if self.scanning or self.busy:
            return
        if not force and (self.acted_on or time.monotonic() - self._last_scan < AUTO_RESCAN_S):
            return  # keep results the user is looking at; "Check again" always re-measures
        self._last_demo = demo
        source = self.services.ctx.data_source
        if not source.connected:
            self._set_status("Monitoring isn't running, so there is nothing to check.", icon_name="info")
            return
        self.scanning = True
        self.check_button.setEnabled(False)
        self._set_status("Measuring your laptop…", spinning=True)
        engine = self.services.ctx.engine
        lang = self.services.ctx.settings.language.value
        run_in_background(lambda: engine.instant_fixes(lang), self._show, self._failed, receiver=self)

    def _failed(self, exc: Exception) -> None:
        self.scanning = False
        self.check_button.setEnabled(True)
        logger.warning("Instant fixes scan failed: %s", exc)
        self._set_status("Couldn't check for fixes right now. Try again in a moment.", icon_name="warning",
                         color=PALETTE.warning)

    def _show(self, result: InstantFixes) -> None:
        self.scanning = False
        self.check_button.setEnabled(True)
        self._last_scan = time.monotonic()
        self.result = result
        self.flows = []
        clear_layout(self.list)
        self.demo_badge.setVisible(result.simulated)
        if not result.measured:
            self._set_status("Waiting for measurements (about 10 seconds after start-up)…", icon_name="hourglass")
            return
        when = result.measured_at.astimezone().strftime("%H:%M") if result.measured_at else "now"
        if not result.fixes:
            self._set_status(f"Nothing needs fixing right now. CPU, memory, disk and network were within normal "
                             f"ranges (measured {when}).", icon_name="approve", color=PALETTE.ok)
            return
        count = len(result.fixes)
        self._set_status(f"{count} fix{'es' if count != 1 else ''} found from measurements at {when}.",
                         icon_name="lightning", color=PALETTE.warning)
        lang = self.services.ctx.settings.language.value
        for fix in result.fixes:
            self.list.addWidget(self._fix_item(fix, lang))

    def _fix_item(self, fix, lang: str) -> QWidget:  # noqa: ANN001
        box = QFrame()
        col = QVBoxLayout(box)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(6)
        head = QHBoxLayout()
        category = fix.category.value
        head.addWidget(Pill(CATEGORY_LABEL.get(category, category), SEVERITY_COLOR.get(fix.severity.value,
                                                                                     PALETTE.accent)))
        head.addStretch(1)
        ask = button("Ask Unstuck about this", variant="ghost", icon_name="assistant")
        ask.setToolTip("Open the AI Assistant with this problem: full evidence, explanation and options.")
        ask.clicked.connect(lambda _=False, c=category: self.services.ask_assistant(ASK_TEXT.get(c, "")))
        head.addWidget(ask)
        col.addLayout(head)
        slot = QVBoxLayout()
        slot.setSpacing(8)
        col.addLayout(slot)
        flow = ActionFlow(self.services, slot, fix.action_id, dict(fix.params), why=fix.factor, session_id=None,
                          lang=lang, simulated=fix.simulated, category=category, compact=True)
        self.flows.append(flow)
        return box

    def _set_status(self, text: str, *, spinning: bool = False, icon_name: str = "info",
                    color: str = PALETTE.text_muted) -> None:
        self.spinner.setVisible(spinning)
        self.status_icon.setVisible(not spinning)
        if not spinning:
            self.status_icon.setPixmap(icon(icon_name, color).pixmap(QSize(15, 15)))
        self.status_label.setText(text)

    @property
    def cards(self) -> list:
        return [f.card for flow in self.flows for f in (flow, *flow.children)]
