"""The chat bubble with "AI" inside: one painting routine for every round launcher button."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QColor, QFontMetricsF, QPainter

from app.ui.icons import icon
from app.ui.styles.theme import PALETTE, resolve

GLYPH = 44
# Measured on ph.chat-circle: the round body is centred in the glyph box, its inner opening is
# ~60% of the glyph wide (the rest is padding, stroke and the bottom-left tail).
BUBBLE_OPENING = 0.6 * GLYPH
# Optical tweak (px, +right): the bubble's tail pulls it left, so it sits a touch right of centre.
BUBBLE_NUDGE_X = 1


def paint_ai_bubble(painter: QPainter, rect: QRectF) -> None:
    """Draw the white bubble and "AI" centred in ``rect``. The caller paints the round button behind it."""
    painter.save()
    painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing
                           | QPainter.RenderHint.SmoothPixmapTransform)
    center = QRectF(rect).center()
    glyph = QRectF(0, 0, GLYPH, GLYPH)
    glyph.moveCenter(center)
    painter.save()
    painter.translate(BUBBLE_NUDGE_X, 0)  # QIcon.paint takes whole pixels; translate allows fractions
    icon("assistant_bubble", PALETTE.on_accent).paint(painter, glyph.toRect())
    painter.restore()
    font = painter.font()
    font.setBold(True)
    size = 15
    font.setPixelSize(size)
    # Leave clear space around "AI" inside the bubble, whatever font is installed.
    while size > 9 and QFontMetricsF(font).tightBoundingRect("AI").width() > BUBBLE_OPENING * 0.6:
        size -= 1
        font.setPixelSize(size)
    painter.setFont(font)
    painter.setPen(QColor(resolve(PALETTE.on_accent)))
    # Centre the letters' actual ink (not the font box, which sits low) on the bubble.
    ink = QFontMetricsF(font).tightBoundingRect("AI")
    painter.drawText(QPointF(center) - ink.center(), "AI")
    painter.restore()
