"""IT Tickets: saved handoff tickets with a detailed view."""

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
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QSplitter,
    QStackedWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from app.core.models import Ticket, TicketSeverity
from app.demo.data import demo_tickets
from app.ui.components.badges import DemoBadge, Pill
from app.ui.components.card import Card
from app.ui.components.common import button, divider, label
from app.ui.components.page import Page
from app.ui.components.state_view import StateKind, StateView
from app.ui.services import PageKey, UiServices
from app.ui.styles.theme import PALETTE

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
            fmt.setForeground(QColor(PALETTE.text))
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
            table_fmt.setBorderBrush(QColor(PALETTE.border_strong))
            table_fmt.setBorderCollapse(True)
            table_fmt.setCellPadding(6)
            frame.setFormat(table_fmt)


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
        meta = f"{ticket.id}  ·  {ticket.created_at.astimezone().strftime('%d %b %Y')}  ·  {ticket.status.title()}"
        col.addWidget(label(meta, "faint"))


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
        self.copy_button = button("Copy ticket", variant="ghost", icon_name="copy")
        self.copy_button.clicked.connect(self.copy_to_clipboard)
        self.meta_row.addWidget(self.copy_button)
        self.body.addLayout(self.meta_row)

        self.summary_label = label("", "muted", wrap=True)
        self.body.addWidget(self.summary_label)
        self.body.addWidget(divider())
        self.browser = QTextBrowser()
        self.browser.setOpenExternalLinks(False)
        self.browser.setOpenLinks(False)
        self.body.addWidget(self.browser, 1)
        self.on_copied = lambda: None

    def show_ticket(self, ticket: Ticket) -> None:
        self.ticket = ticket
        self.title_label.setText(ticket.title)
        self.demo_badge.setVisible(ticket.is_demo)
        self.severity_pill.setText(f"{ticket.severity.value.title()} severity")
        self.severity_pill.set_color(SEVERITY_COLOR[ticket.severity])
        self.status_pill.setText(ticket.status.title())
        created = ticket.created_at.astimezone().strftime("%d %b %Y, %H:%M")
        self.meta_label.setText(f"{ticket.id}  ·  Created {created}")
        self.summary_label.setText(ticket.summary)
        self.browser.setMarkdown(ticket.body_markdown)
        style_markdown_document(self.browser.document())

    def copy_to_clipboard(self) -> None:
        if self.ticket is None:
            return
        t = self.ticket
        text = f"# {t.title}\n\nID: {t.id}\nSeverity: {t.severity.value}\nStatus: {t.status}\n\n{t.body_markdown}"
        if t.is_demo:
            text = "[DEMO TICKET — sample data]\n\n" + text
        QGuiApplication.clipboard().setText(text)
        self.on_copied()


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
            tickets = demo_tickets() if demo else self.services.ctx.repos.tickets.list_recent()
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
