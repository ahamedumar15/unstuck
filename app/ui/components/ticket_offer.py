"""Offer to draft an IT ticket when Unstuck couldn't solve the problem.

Shown after an Unresolved/Inconclusive verification, when there is no safe automatic fix, or when
the diagnosis found or measured nothing. Creating a ticket changes nothing on the laptop and sends
nothing anywhere: it is a local draft the user can copy or export.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget

from app.core.models import Ticket
from app.i18n import t
from app.ui.components.badges import DemoBadge
from app.ui.components.common import button, icon_label, label
from app.ui.components.flow_layout import FlowLayout
from app.ui.styles.theme import PALETTE, tint

class TicketOffer(QFrame):
    create_clicked = Signal()
    view_clicked = Signal()

    def __init__(self, reason: str, lang: str = "en", *, simulated: bool = False,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.reason = reason
        self.lang = lang
        self.ticket: Ticket | None = None
        self.setObjectName("TicketOffer")
        self.setStyleSheet(f"QFrame#TicketOffer {{ background: {tint(PALETTE.violet, 0.07)}; border: 1px solid "
                           f"{tint(PALETTE.violet, 0.35)}; border-radius: 10px; }}")
        col = QVBoxLayout(self)
        col.setContentsMargins(14, 10, 14, 12)
        col.setSpacing(6)
        head = QHBoxLayout()
        head.addWidget(icon_label("tickets", PALETTE.violet, 15))
        head.addWidget(label(t("ticket.offer.title", lang), "cardTitle", wrap=True), 1)
        if simulated:
            head.addWidget(DemoBadge())
        col.addLayout(head)
        self.text_label = label(f"{t(f'ticket.reason.{reason}', lang)} {t('ticket.offer.body', lang)}", "muted",
                                wrap=True)
        col.addWidget(self.text_label)
        self.status_label = label("", "faint", wrap=True)
        self.status_label.hide()
        col.addWidget(self.status_label)
        row = FlowLayout(align=Qt.AlignmentFlag.AlignRight)  # wraps when the offer is narrow
        row.add_stretch()
        self.view_button = button(t("ticket.offer.view", lang), variant="ghost", icon_name="arrow_right")
        self.view_button.clicked.connect(self.view_clicked.emit)
        self.view_button.hide()
        self.create_button = button(t("ticket.offer.create", lang), icon_name="tickets")
        self.create_button.clicked.connect(self._create)
        row.addWidget(self.view_button)
        row.addWidget(self.create_button)
        col.addLayout(row)

    def _create(self) -> None:
        self.create_button.setEnabled(False)  # one ticket per offer
        self.create_clicked.emit()

    def set_created(self, ticket: Ticket) -> None:
        self.ticket = ticket
        self.create_button.hide()
        self.view_button.show()
        self.text_label.setText(t("ticket.offer.created", self.lang, id=ticket.id, fields=ticket.fields_populated or 0,
                                  total=ticket.fields_total or 0))

    def set_status(self, text: str) -> None:
        self.status_label.setText(text)
        self.status_label.setVisible(bool(text))

    def set_failed(self, text: str) -> None:
        self.create_button.setEnabled(True)
        self.set_status(text)
