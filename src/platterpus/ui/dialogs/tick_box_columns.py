# SPDX-License-Identifier: GPL-3.0-only
"""A list of tick-boxes that grows sideways where there is room: :class:`ColumnFlowLayout`.

**Why it exists** (TASKS R256, found 2026-12-01 by
`tests/test_ui_opens_full_size.py`). The Run tests screen's Combination tab
listed one tick-box per combinable block in ONE column, so every new block made
the window one row taller. Three new blocks in round 44 put the screen at the
height cap of a 1,100 px tall screen, and those blocks were left off the tab to
dodge it. The two obvious fixes were both wrong for this screen:

* **a fixed two-column grid** needs about 1,200 px at 150% text, wider than a
  Steam Deck's screen, so on the smallest screens it would clip;
* **a scroll area around the boxes** would be a second scroll surface inside the
  body's own, and an inner surface with nothing left to scroll swallows the
  mouse wheel (`fit_scroll_area`'s docstring).

So the boxes are laid out in **as many columns as the width holds**, decided
every time Qt asks: one column on a narrow screen (the body's single scroll area
then scrolls, as before), two or more on a wide one. Because the layout answers
Qt's height-for-width question, a dialog that widens at the height cap
(`fit_scroll_area._widen_until_it_fits`) gets a shorter page for it, which is
the whole point.

**Reading order and keyboard order agree.** The boxes fill DOWN each column and
then across, in the order they were added; Tab moves between widgets in the order
they were created. So a reader going down column one and on to column two meets
the boxes in exactly the order Tab visits them, and every box is reachable by
keyboard, however many columns there are.

Its own module because `run_tests_dialog.py` is past the ~300-line cohesion
heuristic, and because nothing here is about tests: any screen with a long list
of short tick-boxes can use it. Pure layout arithmetic; nothing blocks.
"""

from __future__ import annotations

from typing import Final

from PySide6.QtCore import QMargins, QRect, QSize, Qt
from PySide6.QtWidgets import QLayout, QLayoutItem, QWidget

#: The gap between two columns, in px. Wider than the gap between two words, so
#: two columns read as two lists and not as one ragged line of text; narrow
#: enough that two columns of the Combination tab's boxes fit the window it opens
#: at (760 px) at 100% text.
COLUMN_GAP_PX: Final[int] = 24

#: The gap between two rows when the layout has no spacing of its own: Fusion's
#: own vertical layout spacing, so the rows sit as they did in the old column.
DEFAULT_ROW_GAP_PX: Final[int] = 6

#: How many columns the layout ASKS for in its size hint. The hint is what a
#: window reads before it knows its own width, so it should describe a likely
#: shape: two columns is what a desktop screen gives the Combination tab. The
#: real number is always decided from the real width (:meth:`setGeometry`).
PREFERRED_COLUMNS: Final[int] = 2


class ColumnFlowLayout(QLayout):
    """Items in as many columns as the width holds, filled down each column first.

    Each column is as wide as its widest item (tick-boxes do not wrap), every row
    is as tall as the tallest item, and the number of columns is the largest that
    fits the width it is given. With no room for two, it is a plain column.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        #: The items, in the order they were added (the reading and Tab order).
        self._items: list[QLayoutItem] = []

    # --- The QLayout contract: hold the items -------------------------------

    def addItem(self, item: QLayoutItem) -> None:  # noqa: N802 — Qt override
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QLayoutItem | None:  # noqa: N802 — Qt override
        # Qt walks the items by asking for index 0, 1, 2… until it gets None.
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int) -> QLayoutItem | None:  # noqa: N802 — Qt override
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self) -> Qt.Orientation:  # noqa: N802 — Qt override
        # It never wants more room than its columns need: any spare space below
        # belongs to the page's stretch, not to gaps between tick-boxes.
        return Qt.Orientation(0)

    # --- The size questions Qt asks -----------------------------------------

    def hasHeightForWidth(self) -> bool:  # noqa: N802 — Qt override
        # The height depends on the width (more columns, fewer rows), and saying
        # so is what lets a window that widens get a shorter page for it.
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802 — Qt override
        return self._arrange(QRect(0, 0, width, 0), place=False)

    def sizeHint(self) -> QSize:  # noqa: N802 — Qt override
        widths = self._item_widths()
        if not widths:
            return self._margin_size()
        columns = min(PREFERRED_COLUMNS, len(widths))
        rows = -(-len(widths) // columns)  # ceiling division
        inner = self._columns_width(widths, rows)
        width = inner + self._margin_size().width()
        return QSize(width, self.heightForWidth(width))

    def minimumSize(self) -> QSize:  # noqa: N802 — Qt override
        # One column: as wide as the widest item, so a tick-box is never cut.
        # The height a given width needs comes from heightForWidth.
        widest = max((item.minimumSize().width() for item in self._items), default=0)
        tallest = max((item.minimumSize().height() for item in self._items), default=0)
        margins = self._margin_size()
        return QSize(widest + margins.width(), tallest + margins.height())

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802 — Qt override
        super().setGeometry(rect)
        self._arrange(rect, place=True)

    # --- The arithmetic -------------------------------------------------------

    def _margin_size(self) -> QSize:
        m: QMargins = self.contentsMargins()
        return QSize(m.left() + m.right(), m.top() + m.bottom())

    def _row_gap(self) -> int:
        spacing = self.spacing()
        return spacing if spacing >= 0 else DEFAULT_ROW_GAP_PX

    def _item_widths(self) -> list[int]:
        return [item.sizeHint().width() for item in self._items]

    def _row_height(self) -> int:
        return max((item.sizeHint().height() for item in self._items), default=0)

    @staticmethod
    def _columns_width(widths: list[int], rows: int) -> int:
        """The width ``widths`` take laid out ``rows`` deep, gaps included."""
        columns = [
            widths[start : start + rows] for start in range(0, len(widths), rows)
        ]
        return sum(max(column) for column in columns) + COLUMN_GAP_PX * (
            len(columns) - 1
        )

    def rows_for_width(self, width: int) -> int:
        """How many rows deep the items lie in ``width`` px (margins included).

        The fewest rows (so the most columns) whose columns fit the width; with
        room for no more than one column, every item gets its own row. Public so
        a test can read the layout's decision without measuring pixels.
        """
        widths = self._item_widths()
        if not widths:
            return 0
        room = width - self._margin_size().width()
        # Fewest rows first; a single column (rows == len) always "fits", because
        # a column narrower than its widest box is not something we can offer.
        for rows in range(1, len(widths) + 1):
            if self._columns_width(widths, rows) <= room:
                return rows
        return len(widths)

    def _arrange(self, rect: QRect, *, place: bool) -> int:
        """Lay the items out in ``rect`` (when ``place``); return the height used."""
        margins: QMargins = self.contentsMargins()
        widths = self._item_widths()
        if not widths:
            return margins.top() + margins.bottom()
        rows = self.rows_for_width(rect.width())
        row_height = self._row_height()
        gap = self._row_gap()
        if place:
            x = rect.x() + margins.left()
            for start in range(0, len(self._items), rows):
                column = self._items[start : start + rows]
                column_width = max(widths[start : start + rows])
                y = rect.y() + margins.top()
                for item in column:
                    item.setGeometry(QRect(x, y, column_width, row_height))
                    y += row_height + gap
                x += column_width + COLUMN_GAP_PX
        return margins.top() + margins.bottom() + rows * row_height + gap * (rows - 1)
