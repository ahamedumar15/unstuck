"""IT Tickets: evidence-backed handoff drafts with detail view, status, copy and export.

Tickets are local drafts. Unstuck never submits them to a helpdesk: the user copies or exports
them into their own system, and may mark that they did.
"""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QGuiApplication,
    QTextBlockFormat,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextFormat,
    QTextTable,
)
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QSplitter,
    QStackedWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from app.core.models import Ticket, TicketSeverity, TicketStatus, utc_now
from app.demo.data import demo_tickets
from app.tickets import watch
from app.ui.components.badges import DemoBadge, Pill
from app.ui.components.card import Card
from app.ui.components.common import button, divider, label
from app.ui.components.page import Page
from app.ui.components.state_view import StateKind, StateView
from app.ui.services import PageKey, UiServices
from app.ui.styles.theme import PALETTE, resolve
from app.ui.workers import run_in_background, run_with_progress
from app.verification.service import VerificationCancelled

STATUS_LABEL = {
    TicketStatus.DRAFT.value: "Draft · not sent",
    TicketStatus.SENT_BY_USER.value: "Sent by you",
    TicketStatus.CLOSED.value: "Closed",
    TicketStatus.CLOSED_VERIFIED.value: "Closed · verified fixed",
}
# Only a measured re-check may close a ticket as verified: shown in the status list, never selectable.
MEASURED_ONLY_STATUSES = frozenset({TicketStatus.CLOSED_VERIFIED.value})
RECHECK_TEXT = "IT says it's fixed – check now"
RECHECK_AGAIN_TEXT = "Check again"
RECHECK_RUNNING_TEXT = "Checking…"
RECHECK_TIP = ("Measures the problem again for about 30 seconds and compares it with what Unstuck recorded when "
               "the ticket was prepared. Closes the ticket only if the problem is measurably gone.")
RECHECK_BUSY_TIP = "Another re-check is running."
NO_REFERENCE_REASON = "Unstuck didn't record enough measurements of the problem to compare against"
RECHECK_NOTE = {"verified_fixed": "Verified fixed: ticket closed.", "better_still_high": "Better, but still high.",
                "still_happening": "Still happening."}
VERIFIED_STATUS_KEPT = "Measured as fixed; your status was kept."  # the user changed the status while measuring
NOT_SENT = "Draft on this laptop. Unstuck does not submit tickets: copy or export it into your helpdesk."

SEVERITY_COLOR = {
    TicketSeverity.LOW: PALETTE.accent,
    TicketSeverity.MEDIUM: PALETTE.warning,
    TicketSeverity.HIGH: PALETTE.error,
}


def style_markdown_document(doc: QTextDocument) -> None:
    """Qt's markdown importer hard-codes large headings and white table borders; tone them down."""
    block = doc.begin()
    while block.isValid():
        level = block.blockFormat().headingLevel()
        if level:
            # Select only this block's text (BlockUnderCursor would also grab the previous
            # paragraph separator and disturb neighbouring list blocks).
            cursor = QTextCursor(block)
            cursor.movePosition(QTextCursor.MoveOperation.EndOfBlock, QTextCursor.MoveMode.KeepAnchor)
            fmt = QTextCharFormat()
            # Headings carry a size *adjustment* that overrides point size; reset it.
            fmt.setProperty(QTextFormat.Property.FontSizeAdjustment, 0)
            fmt.setFontPointSize(11.5 if level <= 2 else 10.5)
            fmt.setFontWeight(QFont.Weight.DemiBold)
            fmt.setForeground(QColor(resolve(PALETTE.text)))
            cursor.mergeCharFormat(fmt)
            block_fmt = QTextBlockFormat()
            block_fmt.setTopMargin(12)
            block_fmt.setBottomMargin(4)
            QTextCursor(block).mergeBlockFormat(block_fmt)
        block = block.next()
    for frame in doc.rootFrame().childFrames():
        if isinstance(frame, QTextTable):
            table_fmt = frame.format()
            table_fmt.setBorder(1)
            table_fmt.setBorderBrush(QColor(resolve(PALETTE.border_strong)))
            table_fmt.setBorderCollapse(True)
            table_fmt.setCellPadding(6)
            frame.setFormat(table_fmt)


def ticket_text(t: Ticket) -> str:
    """What "Copy ticket" puts on the clipboard: the full Markdown ticket."""
    if t.body_markdown.lstrip().startswith("# "):
        text = t.body_markdown
    else:  # older tickets stored only the body
        text = f"# {t.title}\n\nID: {t.id}\nSeverity: {t.severity.value}\nStatus: {t.status}\n\n{t.body_markdown}"
    if t.is_demo:
        text = "[DEMO TICKET: sample data]\n\n" + text
    return text


def _recurrences(ticket: Ticket) -> int:
    return sum(e.get("kind") == "recurrence" for e in ticket.events)


def watch_marker(ticket: Ticket) -> str | None:
    """The list row's small marker: "Came back N×" once the problem recurred, else "Watching"."""
    if not watch.is_watched(ticket, utc_now()):
        return None
    count = _recurrences(ticket)
    if count >= watch.MAX_RECURRENCES:  # no more are logged after the cap
        return f"Came back {watch.MAX_RECURRENCES}+×"
    return f"Came back {count}×" if count else "Watching"


def recheck_note(ticket: Ticket) -> str:
    """One line saying how the latest re-check came out."""
    details = next((e.get("details") or {} for e in reversed(ticket.events) if e.get("kind") == "recheck"), {})
    outcome = details.get("outcome")
    if outcome == "verified_fixed" and ticket.status != TicketStatus.CLOSED_VERIFIED.value:
        return VERIFIED_STATUS_KEPT
    if outcome in RECHECK_NOTE:
        return RECHECK_NOTE[outcome]
    reasons = details.get("reasons") or []
    why = reasons[0] if reasons else details.get("explanation") or "the measurements were not clear enough"
    return f"Couldn't tell: {why}"


class _TicketListRow(QWidget):
    def __init__(self, ticket: Ticket) -> None:
        super().__init__()
        col = QVBoxLayout(self)
        col.setContentsMargins(12, 10, 12, 10)
        col.setSpacing(4)
        top = QHBoxLayout()
        top.addWidget(label(ticket.title, "cardTitle"), 1)
        top.addWidget(Pill(ticket.severity.value.title(), SEVERITY_COLOR[ticket.severity]))
        col.addLayout(top)
        status = STATUS_LABEL.get(ticket.status, ticket.status.replace("_", " ").title())
        meta = f"{ticket.id}  ·  {ticket.created_at.astimezone().strftime('%d %b %Y')}  ·  {status}"
        marker = watch_marker(ticket)
        if marker:
            meta += f"  ·  {marker}"
        self.meta_label = label(meta, "faint")
        col.addWidget(self.meta_label)


class TicketDetail(Card):
    def __init__(self) -> None:
        super().__init__(padding=22)
        self.ticket: Ticket | None = None
        head = QHBoxLayout()
        self.title_label = label("", "title", wrap=True)
        self.title_label.setStyleSheet("font-size: 14pt;")
        head.addWidget(self.title_label, 1)
        self.demo_badge = DemoBadge()
        head.addWidget(self.demo_badge, alignment=Qt.AlignmentFlag.AlignTop)
        self.body.addLayout(head)

        self.meta_row = QHBoxLayout()
        self.meta_row.setSpacing(8)
        self.severity_pill = Pill("", PALETTE.accent)
        self.status_pill = Pill("", PALETTE.neutral)
        self.meta_label = label("", "faint")
        self.meta_row.addWidget(self.severity_pill)
        self.meta_row.addWidget(self.status_pill)
        self.meta_row.addWidget(self.meta_label)
        self.meta_row.addStretch(1)
        self.status_combo = QComboBox()
        self.status_combo.setAccessibleName("Ticket status")
        for value, text in STATUS_LABEL.items():
            self.status_combo.addItem(text, value)
            if value in MEASURED_ONLY_STATUSES:  # displayed when a re-check set it, but never pickable
                self.status_combo.model().item(self.status_combo.count() - 1).setEnabled(False)
        self.status_combo.setToolTip('Local status only. "Sent by you" records that you put it into your helpdesk.')
        self.status_combo.activated.connect(lambda _i: self.status_changed(self.status_combo.currentData()))
        self.body.addLayout(self.meta_row)

        actions = QHBoxLayout()
        actions.setSpacing(6)
        actions.addWidget(label("Status", "faint"))
        actions.addWidget(self.status_combo)
        self.copy_button = button("Copy", variant="ghost", icon_name="copy")
        self.copy_button.setToolTip("Copy the full ticket (Markdown) to the clipboard")
        self.copy_button.clicked.connect(self.copy_to_clipboard)
        self.export_md_button = button(".md", variant="ghost", icon_name="folder")
        self.export_md_button.setToolTip("Export the ticket as a Markdown file")
        self.export_md_button.clicked.connect(lambda: self.export("markdown"))
        self.export_json_button = button(".json", variant="ghost", icon_name="folder")
        self.export_json_button.setToolTip("Export the ticket and its structured facts as JSON")
        self.export_json_button.clicked.connect(lambda: self.export("json"))
        self.ai_button = button("Gemini summary", variant="ghost", icon_name="sparkle")
        self.ai_button.setToolTip("Gemini rewrites only the summary paragraph from the facts; the facts are never "
                                  "changed. Rejected if it adds anything that isn't in the facts.")
        self.ai_button.clicked.connect(lambda: self.improve_clicked())
        for b in (self.copy_button, self.export_md_button, self.export_json_button, self.ai_button):
            actions.addWidget(b)
        actions.addStretch(1)
        self.body.addLayout(actions)

        watch_row = QHBoxLayout()
        watch_row.setSpacing(8)
        self.watch_label = label("", "faint", wrap=True)
        self.recheck_button = button(RECHECK_TEXT, variant="ghost")
        self.recheck_button.setToolTip(RECHECK_TIP)
        self.recheck_button.clicked.connect(lambda: self.recheck_clicked())
        watch_row.addWidget(self.watch_label, 1)
        watch_row.addWidget(self.recheck_button, alignment=Qt.AlignmentFlag.AlignTop)
        self.body.addLayout(watch_row)
        self.recheck_running_id: str | None = None  # set by the page while a re-check measures
        self.recheck_progress = ""  # the latest progress line of that re-check (the countdown)

        self.notice_label = label(NOT_SENT, "faint", wrap=True)
        self.body.addWidget(self.notice_label)
        self.completeness_label = label("", "faint", wrap=True)
        self.body.addWidget(self.completeness_label)
        self.summary_label = label("", "muted", wrap=True)
        self.body.addWidget(self.summary_label)
        self.body.addWidget(divider())
        self.browser = QTextBrowser()
        self.browser.setOpenExternalLinks(False)
        self.browser.setOpenLinks(False)
        self.body.addWidget(self.browser, 1)
        self.on_copied = lambda: None
        self.on_export = lambda kind, ticket, path: None
        self.status_changed = lambda status: None
        self.improve_clicked = lambda: None
        self.recheck_clicked = lambda: None
        self.export_dir = None  # set by tests/automation to export without a dialog

    def show_ticket(self, ticket: Ticket) -> None:
        self.ticket = ticket
        self.title_label.setText(ticket.title)
        self.demo_badge.setVisible(ticket.is_demo)
        self.severity_pill.setText(f"{ticket.severity.value.title()} severity")
        self.severity_pill.set_color(SEVERITY_COLOR[ticket.severity])
        self.status_pill.setText(STATUS_LABEL.get(ticket.status, ticket.status.title()))
        index = self.status_combo.findData(ticket.status)
        self.status_combo.setCurrentIndex(max(0, index))
        self.status_combo.setEnabled(ticket.facts is not None)
        self.export_json_button.setEnabled(ticket.facts is not None)
        self.ai_button.setVisible(ticket.facts is not None and ticket.ai_summary is None)
        if ticket.fields_total:
            writer = "template" if ticket.writer == "template" else f"{ticket.writer} (summary only)"
            self.completeness_label.setText(
                f"Evidence fields populated: {ticket.fields_populated} of {ticket.fields_total}  ·  Triage questions "
                f"already answered: {ticket.triage_answered} of {ticket.triage_total}  ·  Written by {writer}")
        else:
            self.completeness_label.setText("")
        created = ticket.created_at.astimezone().strftime("%d %b %Y, %H:%M")
        self.meta_label.setText(f"{ticket.id}  ·  Created {created}")
        self.summary_label.setText(ticket.summary)
        self.show_watch()
        body = ticket.body_markdown
        if body.startswith(f"# {ticket.title}"):  # the title is already shown above
            body = body.partition("\n")[2]
        self.browser.setMarkdown(body)
        style_markdown_document(self.browser.document())

    def apply_theme(self) -> None:
        """Headings and table borders of the shown ticket in the active palette (content and scroll kept)."""
        if self.ticket is not None:
            style_markdown_document(self.browser.document())

    def show_watch(self) -> None:
        """The "Watching since …" line and the re-check button (or why a re-check isn't possible)."""
        ticket = self.ticket
        now = utc_now()
        watched = ticket is not None and watch.is_watched(ticket, now)
        running = self.recheck_running_id is not None
        mine = running and ticket is not None and self.recheck_running_id == ticket.id
        recheckable = watched and watch.can_recheck(ticket, now)
        self.watch_label.setVisible(watched or mine)
        self.recheck_button.setVisible(recheckable or mine)
        self.recheck_button.setEnabled(not running)  # one re-check at a time
        self.recheck_button.setToolTip(RECHECK_BUSY_TIP if running and not mine else RECHECK_TIP)
        if ticket is None or not (watched or mine):
            return
        since = f"Watching since {ticket.created_at.astimezone().strftime('%d %b %Y')}."
        if mine:
            self.watch_label.setText(self.recheck_progress or "Measuring the problem again…")
            self.recheck_button.setText(RECHECK_RUNNING_TEXT)
            return
        self.watch_label.setText(since if recheckable else f"{since} Can't re-check: {NO_REFERENCE_REASON}.")
        checked = any(e.get("kind") == "recheck" for e in ticket.events)
        self.recheck_button.setText(RECHECK_AGAIN_TEXT if checked else RECHECK_TEXT)

    def copy_to_clipboard(self) -> None:
        if self.ticket is None:
            return
        QGuiApplication.clipboard().setText(ticket_text(self.ticket))
        self.on_copied()
        self.on_export("clipboard", self.ticket, None)

    def export(self, kind: str) -> None:
        if self.ticket is None:
            return
        suffix, file_filter = (".md", "Markdown (*.md)") if kind == "markdown" else (".json", "JSON (*.json)")
        default = f"{self.ticket.id}{suffix}"
        if self.export_dir is not None:
            path = str(self.export_dir / default)
        else:
            path, _ = QFileDialog.getSaveFileName(self, "Export ticket", default, file_filter)
        if path:
            self.on_export(kind, self.ticket, path)


class TicketsPage(Page):
    def __init__(self, services: UiServices) -> None:
        super().__init__("IT Tickets", "Evidence-backed handoffs for issues Unstuck couldn't resolve.",
                         scrollable=False)
        self.services = services
        self.tickets: list[Ticket] = []

        self.stack = QStackedWidget()
        self.empty_view = StateView(
            StateKind.EMPTY,
            "No tickets yet",
            "If a fix doesn't solve your problem, Unstuck drafts a ticket with the evidence it collected "
            "so IT doesn't have to start from scratch.",
            action_text="Diagnose my laptop",
            on_action=lambda: services.navigate(PageKey.ASSISTANT),
        )
        self.error_view = StateView(
            StateKind.ERROR, "Couldn't load tickets", "The local database could not be read.",
            action_text="Try again", on_action=self.refresh,
        )

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.setChildrenCollapsible(False)
        list_card = Card("Tickets", icon_name="tickets", padding=12)
        self.list_demo_badge = DemoBadge()
        list_card.add_header_widget(self.list_demo_badge)
        self.list = QListWidget()
        self.list.currentRowChanged.connect(self._select)
        list_card.body.addWidget(self.list)
        list_card.setMinimumWidth(280)
        self.detail = TicketDetail()
        self.detail.on_copied = lambda: services.notify("Ticket copied to clipboard.")
        self.detail.on_export = self._exported
        self.detail.status_changed = self._set_status
        self.detail.improve_clicked = self._improve
        self.detail.recheck_clicked = self._recheck
        self.detail.setMinimumWidth(380)
        self.splitter.addWidget(list_card)
        self.splitter.addWidget(self.detail)
        self.splitter.setStretchFactor(0, 2)
        self.splitter.setStretchFactor(1, 3)

        for view in (self.empty_view, self.error_view, self.splitter):
            self.stack.addWidget(view)
        self.body.addWidget(self.stack, 1)

    def refresh(self) -> None:
        demo = self.services.ctx.settings.demo_mode
        try:
            # Demo: tickets drafted from this session's simulated diagnoses, then labelled samples.
            tickets = ((self.services.ctx.tickets.demo_tickets + demo_tickets()) if demo
                       else self.services.ctx.repos.tickets.list_recent())
        except Exception:
            self.stack.setCurrentWidget(self.error_view)
            return
        self.tickets = tickets
        if not tickets:
            self.stack.setCurrentWidget(self.empty_view)
            return
        self.list_demo_badge.setVisible(demo)
        self.list.blockSignals(True)
        self.list.clear()
        for ticket in tickets:
            row = _TicketListRow(ticket)
            item = QListWidgetItem()
            item.setSizeHint(QSize(0, row.sizeHint().height() + 4))
            self.list.addItem(item)
            self.list.setItemWidget(item, row)
        self.list.blockSignals(False)
        self.list.setCurrentRow(0)
        self._select(0)
        self.stack.setCurrentWidget(self.splitter)

    def _select(self, row: int) -> None:
        if 0 <= row < len(self.tickets):
            self.detail.show_ticket(self.tickets[row])

    def select_ticket(self, ticket_id: str) -> None:
        for row, ticket in enumerate(self.tickets):
            if ticket.id == ticket_id:
                self.list.setCurrentRow(row)
                return

    # ------------------------------------------------------------------ actions
    def _replace(self, ticket: Ticket) -> None:
        self.tickets = [ticket if t.id == ticket.id else t for t in self.tickets]
        if self.detail.ticket is not None and self.detail.ticket.id == ticket.id:
            self.detail.show_ticket(ticket)

    def _set_status(self, status: str) -> None:
        ticket = self.detail.ticket
        if ticket is None or ticket.facts is None or status == ticket.status:
            return
        if status in MEASURED_ONLY_STATUSES:  # only a measured re-check closes a ticket as verified
            self.detail.show_ticket(ticket)
            return
        updated = self.services.ctx.tickets.set_status(ticket, TicketStatus(status))
        self.refresh()
        self.select_ticket(updated.id)

    def _exported(self, kind: str, ticket: Ticket, path: str | None) -> None:
        service = self.services.ctx.tickets
        if kind == "clipboard":
            service.record_export(ticket, "clipboard")
            return
        text = service.export_markdown(ticket) if kind == "markdown" else service.export_json(ticket)
        if ticket.is_demo and kind == "markdown":
            text = "[DEMO TICKET: sample data]\n\n" + text
        try:
            with open(path, "w", encoding="utf-8", newline="\n") as fh:  # the user chose this path
                fh.write(text)
        except OSError as exc:
            self.services.notify(f"Could not export: {exc.strerror or exc}")
            return
        service.record_export(ticket, f"{kind}_file")
        self.services.notify(f"Ticket exported as {'Markdown' if kind == 'markdown' else 'JSON'}.")

    def _improve(self) -> None:
        ticket = self.detail.ticket
        service = self.services.ctx.tickets
        if ticket is None or ticket.facts is None:
            return
        if not service.ai_available:
            self.services.notify("Gemini isn't available (no key, offline mode, or another AI provider selected). "
                                 "The template ticket is complete without it.")
            return
        self.detail.ai_button.setEnabled(False)
        self.detail.ai_button.setText("Asking Gemini…")

        def reset() -> None:
            self.detail.ai_button.setText("Gemini summary")
            self.detail.ai_button.setEnabled(True)

        def done(updated: Ticket) -> None:
            reset()
            self._replace(updated)
            self.services.notify("Summary rewritten by Gemini from the facts. The facts are unchanged.")

        def failed(exc: Exception) -> None:
            reset()
            self.services.notify(f"Kept the template summary: {str(exc)[:160]}")

        run_in_background(lambda: service.improve_with_ai(ticket), done, failed, receiver=self.detail)

    def _recheck(self) -> None:
        """"IT says it's fixed": measure the problem again in the background, then say how it came out."""
        ticket = self.detail.ticket
        if ticket is None or self.detail.recheck_running_id is not None:  # one at a time: a double press is ignored
            return
        if not watch.can_recheck(ticket, utc_now()):
            self.detail.show_watch()
            return
        service = self.services.ctx.tickets
        self.detail.recheck_running_id = ticket.id
        self.detail.recheck_progress = ""
        self.detail.show_watch()

        def progress(event) -> None:  # noqa: ANN001 — a TimelineEvent, delivered on the UI thread
            self.detail.recheck_progress = getattr(event, "text", "") or ""
            self.detail.show_watch()

        def finish() -> None:
            self.detail.recheck_running_id = None
            self.detail.recheck_progress = ""

        def done(updated: Ticket) -> None:
            finish()
            shown = self.detail.ticket.id if self.detail.ticket is not None else updated.id
            self.refresh()
            self.select_ticket(shown)  # the re-checked ticket, or whichever one the user moved to meanwhile
            self.detail.show_watch()
            self.services.notify(recheck_note(updated))

        def failed(exc: Exception) -> None:
            finish()
            self.detail.show_watch()
            if isinstance(exc, VerificationCancelled):  # the app is closing: nothing to say
                return
            self.services.notify(f"Couldn't re-check the ticket: {str(exc)[:160]}")

        # on_event runs on the worker thread; ``report`` hands each event to ``progress`` on the UI thread.
        run_with_progress(lambda report: service.recheck(ticket, on_event=report), progress, done, failed,
                          receiver=self.detail)
