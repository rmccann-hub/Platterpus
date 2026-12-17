"""The main window's status area: each note on a row of its own, as tall as its text.

**Why this exists (TASKS R386, the owner's screenshot of 0.7.138).** Every
status-bar note (the drive review, the audio-cache check, the rip-on-insert
countdown, the cyanrip rebuild offer) and the dependency sentence were each added
to the status bar with ``addWidget(…, 1)``, so they shared ONE row and split its
width. In a window about 996 px wide the drive review note got about 150 px beside
the dependency sentence, wrapped into a column, and lost its first and last lines
to the bar's height: ``QStatusBar`` sets its height from each widget's
``sizeHint``, and a word-wrapped label's hint is measured at a width of its own
choosing, not at the width it is given. Measured on the offscreen platform before
the fix: the note had 45 px of the 60 px its text needed, at 196 px wide.

**What it does.** The status bar holds one widget, a :class:`StatusNoteArea`;
everything that used to go into the bar goes into the area instead
(:func:`add_to_status_area`), one row per item, each as wide as the bar. The area's
minimum height is the height its rows need AT ITS OWN WIDTH, and a resize that
changes that height asks the bar to measure again (a shown, hidden or re-worded
note does so by itself), so the bar grows to show every line and shrinks back.

**Why rows in the status bar, rather than notes moved out of it.** The notes are
status: they say what the app did or is about to do, and the person looks for
them where the dependency sentence has always been. A full row each is the width
they need; the bar's growth is the height. Moving them into the window's body
would push the track table about on every note.
"""

from __future__ import annotations

from PySide6.QtCore import QSize
from PySide6.QtGui import QResizeEvent
from PySide6.QtWidgets import QStatusBar, QVBoxLayout, QWidget

#: Space between two rows of the area, in pixels: enough to tell two notes apart.
_ROW_SPACING_PX: int = 2


class StatusNoteArea(QWidget):
    """The one widget in the status bar: every note on a full-width row."""

    def __init__(self, bar: QStatusBar) -> None:
        super().__init__(bar)
        self.setObjectName("statusNoteArea")
        self._rows: QVBoxLayout = QVBoxLayout(self)
        self._rows.setContentsMargins(0, 0, 0, 0)
        self._rows.setSpacing(_ROW_SPACING_PX)
        #: The rows' height at the last resize, so a resize that leaves the
        #: text's height unchanged does not make the bar measure again.
        self._reported_height: int = -1
        bar.addWidget(self, 1)

    def add_row(self, row: QWidget) -> None:
        """Put ``row`` under the rows already here, as wide as the bar."""
        self._rows.addWidget(row)

    def _needed_height(self) -> int:
        """The rows' height at this area's width (word-wrapped text included)."""
        width = self.width()
        if width > 0 and self._rows.hasHeightForWidth():
            return self._rows.totalHeightForWidth(width)
        return self._rows.totalSizeHint().height()

    def minimumSizeHint(self) -> QSize:  # noqa: N802 — Qt API
        # Never shorter than its text at the width it has: the bar and the
        # window's layout honour a minimum, where a wrapped label's own minimum
        # is one line. Narrow as anything, because a row wraps.
        return QSize(0, self._needed_height())

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 — Qt API
        super().resizeEvent(event)
        needed = self._needed_height()
        if needed != self._reported_height:
            # A new width wraps the text onto more (or fewer) lines. Nothing
            # else tells the bar: its layout was valid for the old width, so
            # it would keep the old height and cut the new lines off.
            self._reported_height = needed
            self.updateGeometry()


def status_area(bar: QStatusBar) -> StatusNoteArea:
    """The bar's note area, made on first use."""
    area = bar.findChild(StatusNoteArea, "statusNoteArea")
    return area if area is not None else StatusNoteArea(bar)


def add_to_status_area(bar: QStatusBar, row: QWidget) -> None:
    """Add ``row`` (a note, or the dependency sentence) to ``bar``'s note area.

    The one way into the status bar for a widget of ours, so no two of them
    share a row again (`tests/test_ui_status_notes.py` sweeps the callers).
    """
    status_area(bar).add_row(row)
