"""A row that wraps onto more lines when it runs out of width.

It behaves like a plain horizontal box while everything fits (``add_stretch()`` pushes the items after
it to the right), and only wraps when the row would otherwise be wider than its container. That keeps
wide layouts exactly as designed and lets the same rows fit a 360px chat popup. Items that are
word-wrapped labels count as one line of text, so they wrap only when they must.
"""

from __future__ import annotations

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtWidgets import QLabel, QLayout, QLayoutItem, QPushButton, QSizePolicy, QSpacerItem, QWidget



class FlowLayout(QLayout):
    def __init__(self, parent: QWidget | None = None, *, spacing: int | None = None,
                 align: Qt.AlignmentFlag = Qt.AlignmentFlag.AlignLeft) -> None:
        super().__init__(parent)
        self._items: list[QLayoutItem] = []
        self._gap = spacing  # None: like a plain horizontal box, 8px between buttons and 6px otherwise
        self._align = align  # for lines without a stretch: Left (default) or Right
        self._v_gap = 6 if spacing is None else spacing
        self._fill: dict[int, int] = {}  # items that take the rest of their line -> the least width they need
        self._top: set[int] = set()  # items aligned to the top of their line instead of centred
        self.setContentsMargins(0, 0, 0, 0)

    # ------------------------------------------------------------------ QLayout API
    def addItem(self, item: QLayoutItem) -> None:  # noqa: N802
        self._items.append(item)
        self.invalidate()  # so a parent that is already on screen lays itself out again

    def add_fill(self, widget: QWidget, min_width: int = 160, *, top: bool = False) -> None:
        """A word-wrapped text that takes the rest of its line, like a stretch factor in a horizontal box.
        The items after it move to a new line when it would have to be narrower than ``min_width``."""
        self.addWidget(widget)
        self._fill[id(self._items[-1])] = min_width
        if top:
            self._top.add(id(self._items[-1]))

    def add_top(self, widget: QWidget) -> None:
        """A small widget (an icon) aligned with the first line of a wrapping text next to it."""
        self.addWidget(widget)
        self._top.add(id(self._items[-1]))

    def add_stretch(self) -> None:
        self.addItem(QSpacerItem(0, 0, QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum))

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:  # noqa: N802
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int) -> QLayoutItem | None:  # noqa: N802
        if not 0 <= index < len(self._items):
            return None
        item = self._items.pop(index)
        self._fill.pop(id(item), None)
        self._top.discard(id(item))
        self.invalidate()
        return item

    def expandingDirections(self) -> Qt.Orientation:  # noqa: N802
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        m = self.contentsMargins()
        return self._arrange(max(0, width - m.left() - m.right()), None) + m.top() + m.bottom()

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802
        super().setGeometry(rect)
        m = self.contentsMargins()
        self._arrange(max(0, rect.width() - m.left() - m.right()),
                      rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom()))

    def sizeHint(self) -> QSize:  # noqa: N802
        m = self.contentsMargins()
        items = [i for i in self._items if not self._skip(i)]
        sizes = [self._natural(i) for i in items]
        width = sum(s.width() for s in sizes) + sum(self._gap_between(a, b) for a, b in zip(items, items[1:]))
        height = max((s.height() for s in sizes), default=0)
        return QSize(width + m.left() + m.right(), height + m.top() + m.bottom())

    def minimumSize(self) -> QSize:  # noqa: N802
        m = self.contentsMargins()
        sizes = [i.minimumSize() for i in self._items if not self._skip(i)]
        return QSize(max((s.width() for s in sizes), default=0) + m.left() + m.right(),
                     max((s.height() for s in sizes), default=0) + m.top() + m.bottom())

    # ------------------------------------------------------------------ layout
    def _gap_between(self, a: QLayoutItem, b: QLayoutItem) -> int:
        if self._gap is not None:
            return self._gap
        both_buttons = isinstance(a.widget(), QPushButton) and isinstance(b.widget(), QPushButton)
        return 8 if both_buttons else 6

    @staticmethod
    def _skip(item: QLayoutItem) -> bool:
        """Hidden widgets take no room. (A spacer always reports itself empty, but it is the stretch.)"""
        return item.spacerItem() is None and item.isEmpty()

    @staticmethod
    def _natural(item: QLayoutItem) -> QSize:
        """Size of the item on one line (a word-wrapped label is measured unwrapped)."""
        hint = item.sizeHint()
        widget = item.widget()
        if isinstance(widget, QLabel) and widget.wordWrap() and widget.text():
            m = widget.contentsMargins()
            text_w = max(widget.fontMetrics().horizontalAdvance(line) for line in widget.text().splitlines())
            return QSize(text_w + m.left() + m.right() + 2 * widget.margin() + 4, hint.height())
        return hint

    def _arrange(self, width: int, rect: QRect | None) -> int:
        """Lay the items out in ``width`` and return the height. Moves nothing when ``rect`` is None."""
        lines: list[list[list]] = [[]]  # each entry: [item, width, gap before it]
        used = 0
        for item in self._items:
            if self._skip(item):
                continue
            w = self._natural(item).width()
            if id(item) in self._fill:
                w = min(w, self._fill[id(item)])  # a filling item only insists on this much
            if item.spacerItem() is None and width > 0:
                w = min(w, width)
            gap = self._gap_between(lines[-1][-1][0], item) if lines[-1] else 0
            if lines[-1] and used + gap + w > width:
                lines.append([])
                used, gap = 0, 0
            lines[-1].append([item, w, gap])
            used += gap + w
        lines = [line for line in lines if line]

        y = 0
        for number, line in enumerate(lines):
            slack = max(0, width - sum(w + gap for _, w, gap in line))
            fills = [e for e in line if id(e[0]) in self._fill]
            spacers = [e for e in line if e[0].spacerItem() is not None]
            for group in (fills, spacers if not fills else []):  # the slack goes to filling items, else to stretches
                for index, entry in enumerate(group):
                    entry[1] += slack // len(group) + (slack % len(group) if index == len(group) - 1 else 0)
            heights = [e[0].heightForWidth(e[1]) if e[0].hasHeightForWidth() else e[0].sizeHint().height()
                       for e in line]
            line_h = max(heights)
            if rect is not None:
                x = rect.x()
                if not fills and not spacers and self._align & Qt.AlignmentFlag.AlignRight:
                    x += slack
                for (item, w, gap), h in zip(line, heights, strict=True):
                    x += gap
                    top = id(item) in self._top
                    item.setGeometry(QRect(x, rect.y() + y + (0 if top else (line_h - h) // 2), w, h))
                    x += w
            y += line_h + (self._v_gap if number < len(lines) - 1 else 0)
        return y


def flow_group(*widgets: QWidget, spacing: int | None = None, align: Qt.AlignmentFlag = Qt.AlignmentFlag.AlignLeft) -> QWidget:
    """Widgets that stay together on one line when they fit and wrap among themselves when they don't."""
    host = QWidget()
    layout = FlowLayout(host, spacing=spacing, align=align)
    for widget in widgets:
        layout.addWidget(widget)
    return host
