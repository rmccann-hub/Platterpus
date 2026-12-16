# SPDX-License-Identifier: GPL-3.0-only
"""The unknown-album offer's CTDB section: CTDB's albums for the disc (TASKS R209).

When MusicBrainz has no release for the disc, the window asks the CUETools
database for its album details (``adapters/ctdb_metadata.py``) on a daemon
thread. The offer may open before CTDB answers, so this section starts with a
line saying it is asking, and the window hands it the answer when it lands
(:meth:`CtdbAlbumOffer.set_state`), even while the dialog is open.

**What it shows.** One line of state, then, when CTDB has albums: a list of
them (who, what, when, from which source, how near a match) and a box,
UNTICKED, to fill the track list from the album chosen. Unticked because CTDB's
answer is a second opinion: an album found by a near TOC can be another pressing,
and the person should look before taking it. The CD-TEXT box above it is ticked
by default because it is the disc's own text; the dialog keeps the two boxes
from both being ticked (``ui/unknown_album.py``).

**External input** (Critical rule 12): every album text came from CTDB, so the
line is PlainText and the list's items are plain text by construction (a
``QListWidget`` item never renders markup). A list rather than a drop-down: the
wheel scrolls a list, where it would change a drop-down's choice
(``ui/scroll_guards.py``), and several albums can be compared at a glance.
"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QLabel,
    QListWidget,
    QVBoxLayout,
    QWidget,
)

from platterpus.ctdb_metadata_offer import CtdbAlbumChoice, CtdbMetadataOffer

#: The box's words: what it does, and that nothing is final.
USE_CTDB_ALBUM: str = (
    "Fill the track list from the CTDB album chosen above instead of placeholders "
    "(you can still edit every tag before ripping)"
)

#: The most rows the list shows before it scrolls.
_VISIBLE_ROWS: int = 5


class CtdbAlbumOffer(QWidget):
    """A state line, then CTDB's albums and a box to use the one chosen."""

    def __init__(self, sentence: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._offer: CtdbMetadataOffer | None = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self._status: QLabel = QLabel(sentence, self)
        self._status.setTextFormat(Qt.TextFormat.PlainText)
        self._status.setWordWrap(True)
        self._status.setObjectName("ctdbAlbumStatus")
        layout.addWidget(self._status)
        self._list: QListWidget = QListWidget(self)
        self._list.setObjectName("ctdbAlbumChoices")
        self._list.setAccessibleName("CTDB's albums for this disc")
        self._list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._list.setVisible(False)
        layout.addWidget(self._list)
        self._check: QCheckBox = QCheckBox(USE_CTDB_ALBUM, self)
        self._check.setObjectName("useCtdbAlbum")
        self._check.setChecked(False)
        self._check.setVisible(False)
        layout.addWidget(self._check)

    @property
    def check(self) -> QCheckBox:
        """The box (the dialog keeps it and the CD-TEXT box from both being ticked)."""
        return self._check

    def exclusive_with(self, other: QCheckBox) -> None:
        """Untick ``other`` when this box is ticked, and this one when it is."""
        self._check.toggled.connect(lambda on: other.setChecked(False) if on else None)
        other.toggled.connect(lambda on: self._check.setChecked(False) if on else None)

    def status_text(self) -> str:
        """The state line as shown."""
        return self._status.text()

    def set_state(self, offer: CtdbMetadataOffer | None, sentence: str) -> None:
        """Show ``sentence``, and ``offer``'s albums when there is one (GUI thread).

        The list keeps the first album chosen; a later answer for the same
        dialog replaces the list, and the box stays as the person left it only
        when an offer is still there to apply.
        """
        self._offer = offer
        self._status.setText(offer.summary() if offer is not None else sentence)
        self._list.clear()
        has_offer = offer is not None and bool(offer.choices)
        if offer is not None:
            for choice in offer.choices:
                self._list.addItem(choice.label())
            self._list.setCurrentRow(0)
            rows = min(len(offer.choices), _VISIBLE_ROWS)
            row_height = max(self._list.sizeHintForRow(0), 1)
            self._list.setFixedHeight(row_height * rows + 2 * self._list.frameWidth())
        self._list.setVisible(has_offer)
        self._check.setVisible(has_offer)
        if not has_offer:
            self._check.setChecked(False)

    def chosen(self) -> CtdbAlbumChoice | None:
        """The album to fill the table from: the one chosen, when the box is ticked."""
        offer = self._offer
        if offer is None or not self._check.isChecked():
            return None
        row = self._list.currentRow()
        if not 0 <= row < len(offer.choices):
            return None
        return offer.choices[row]
