# SPDX-License-Identifier: GPL-3.0-only
"""The line under a finished rip that offers its missing cover again (TASKS R427).

One sentence and, while pressing it can help, one button. Which sentence, and
whether there is a button, are the window's to say (``main_window_cover_again.py``);
this only shows it. Hidden on every other rip.
"""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

from platterpus.ui.accessibility import COMMIT_HEIGHT_PX, announce
from platterpus.ui.status_colours import apply_status_style


class CoverAgainRow(QWidget):
    """A sentence about the finished rip's cover, and *Get the cover*."""

    #: The person asked for the cover.
    asked = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._label: QLabel = QLabel("", self)
        # PlainText: the sentence can quote the archive's own answer.
        self._label.setTextFormat(Qt.TextFormat.PlainText)
        self._label.setWordWrap(True)
        self._label.setAccessibleName("This rip's cover")
        # Alt+G: every other letter of these words is another control's.
        self._button: QPushButton = QPushButton("&Get the cover", self)
        # It writes the cover into the album's files: a commit (TASKS R307, R520).
        self._button.setMinimumHeight(COMMIT_HEIGHT_PX)
        self._button.setAccessibleName("Get this rip's cover again")
        self._button.clicked.connect(self.asked)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self._label, stretch=1)
        row.addWidget(self._button, alignment=Qt.AlignmentFlag.AlignTop)
        self.clear()

    def show_line(self, text: str, level: str, *, button: bool) -> None:
        """Show ``text``, which leads with its own ✓, ⚠ or ⓘ, and say it aloud."""
        self._label.setText(text)
        apply_status_style(self._label, level)
        self._button.setVisible(button)
        self.setVisible(True)
        announce(self._label, text)

    def text(self) -> str:
        """The sentence on show, or "" when the row is hidden."""
        return self._label.text()

    def offers(self) -> bool:
        """Whether the button is there to press."""
        return not self.isHidden() and not self._button.isHidden()

    def clear(self) -> None:
        """Hide it: a new rip has nothing to offer yet."""
        self._label.clear()
        self.setVisible(False)
