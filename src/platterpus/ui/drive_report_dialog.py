# SPDX-License-Identifier: GPL-3.0-only
"""The drive report window: the report as copied, with the read-speed cap charted (R315).

Help → Report a problem → *Report this drive* copies the drive report at once
(R137) and, since TASKS R315, opens this window to show what was copied: the
drive-speed chart (``drive_speed_chart``), then the report's text with the
numbers the chart draws. A reading window under the owner's window rule (R348):
it never blocks, there is one of it, and it is over the main window. Asked
again, it shows the report as it is then.

**One scroll surface, the chart inside it** (``docs/architecture.md`` §3.9). The
chart is 720 pixels wide and about 420 tall, more than a Steam Deck's screen
leaves beside the text, so it is not a widget of its own: it is the first thing
in the text box's document, an image resource, with the report's text below it.
The document is built with a cursor, never from HTML, so the drive's own words
in the report are text and nothing else (``inbound_text``, rule 12).

The chart is drawn for the window's theme and again when the theme changes
(``ui/svg_render.py``).
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QEvent, Qt, QUrl
from PySide6.QtGui import (
    QFontDatabase,
    QGuiApplication,
    QImage,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
    QTextImageFormat,
)
from PySide6.QtWidgets import (
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from platterpus.ui.dialogs.centering import CenteredDialog
from platterpus.ui.status_colours import PALETTE_EVENTS
from platterpus.ui.svg_render import svg_image

log = logging.getLogger(__name__)

#: The window's title, and what a screen reader announces when it opens.
TITLE: str = "Drive report"
#: The chart's name in the text box's document.
CHART_URL: QUrl = QUrl("drive-speed-chart")


class DriveReportDialog(CenteredDialog):
    """The copied drive report, its drive-speed chart at the top of its text."""

    def __init__(self, parent: QWidget | None, *, intro: str) -> None:
        super().__init__(parent)
        #: The chart's SVG and the report's text, kept to build the page again on
        #: a theme change. `changeEvent` allows for an event from inside the base
        #: constructor, before these exist.
        self._chart_svg: str = ""
        self._report: str = ""
        self.setWindowTitle(TITLE)
        self.resize(800, 800)
        root = QVBoxLayout(self)
        self._intro: QLabel = QLabel(intro, self)
        self._intro.setTextFormat(Qt.TextFormat.PlainText)
        self._intro.setWordWrap(True)
        self._intro.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        root.addWidget(self._intro)
        self._page: QTextEdit = QTextEdit(self)
        self._page.setReadOnly(True)
        self._page.setLineWrapMode(QTextEdit.LineWrapMode.NoWrap)
        self._page.setAccessibleName("Drive report, as copied, under its chart")
        root.addWidget(self._page, 1)
        row = QHBoxLayout()
        self._copy: QPushButton = QPushButton("&Copy again", self)
        self._copy.clicked.connect(self._on_copy)
        row.addWidget(self._copy)
        self._copied: QLabel = QLabel("", self)
        self._copied.setTextFormat(Qt.TextFormat.PlainText)
        row.addWidget(self._copied)
        row.addStretch(1)
        root.addLayout(row)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        box.rejected.connect(self.reject)
        root.addWidget(box)

    def show_report(self, text: str, chart_svg: str, chart_summary: str) -> None:
        """Show ``text`` (what was copied) under its chart, drawn for the theme now."""
        self._report = text
        self._chart_svg = chart_svg
        # What the chart shows, for a screen reader; its numbers are the text.
        self._page.setAccessibleDescription(chart_summary)
        self._copied.setText("")
        self._build_page()

    def _build_page(self) -> None:
        """The chart, then the report's text, built with a cursor: never as HTML."""
        document = self._page.document()
        document.clear()
        cursor = QTextCursor(document)
        image = svg_image(
            self._chart_svg, self.palette(), pixel_ratio=self.devicePixelRatioF()
        )
        if image.isNull():
            # Said in words where the picture would have been: never an empty space.
            cursor.insertText(
                "ⓘ The drive-speed chart could not be drawn; its numbers are below.\n"
            )
        else:
            document.addResource(
                QTextDocument.ResourceType.ImageResource, CHART_URL, image
            )
            picture = QTextImageFormat()
            picture.setName(CHART_URL.toString())
            cursor.insertImage(picture)
            cursor.insertBlock()
        mono = QTextCharFormat()
        mono.setFont(QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont))
        cursor.insertText(self._report, mono)
        self._page.moveCursor(QTextCursor.MoveOperation.Start)

    def text(self) -> str:
        """The report as shown under the chart. For tests."""
        return self._report

    def chart_image(self) -> QImage:
        """The chart as the page draws it now; a null image if there is none. For tests."""
        found = self._page.document().resource(
            QTextDocument.ResourceType.ImageResource, CHART_URL
        )
        return found if isinstance(found, QImage) else QImage()

    def _on_copy(self) -> None:
        """Copy the report again, and say so."""
        clipboard = QGuiApplication.clipboard()
        if clipboard is None:
            self._copied.setText("⚠ No clipboard is available on this system.")
            log.warning("drive report window: no clipboard available")
            return
        clipboard.setText(self._report)
        self._copied.setText("✓ Copied.")

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802 — Qt's name
        """Draw the chart again when the theme changes while the window is open."""
        super().changeEvent(event)
        # `getattr`: the base class can send this before `__init__` sets it.
        chart = getattr(self, "_chart_svg", None)
        if event.type() in PALETTE_EVENTS and chart:
            self._build_page()
