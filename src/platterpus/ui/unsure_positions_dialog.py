# SPDX-License-Identifier: GPL-3.0-only
"""File → Check unsure positions…: list where a rip was unsure, and play each place.

TASKS R205, parity with EAC, which lists a rip's suspicious positions and plays
them. What the list means is ``unsure_positions.py``'s; this module is only the
window: a table (track, time into the track, what paranoia reported, a note), a
**Play the selected position** button that cuts a few seconds around the
selected position out of the kept FLAC and hands them to the desktop's own
player, **Choose a file…** to open another rip's ``.platterpus.json``, and Qt's
standard **Close**, as every other window has (Esc closes it too).

**Nothing here runs on the GUI thread that can take time** (CLAUDE.md, *never
block the GUI thread*): reading a report (megabytes of JSON) and cutting an
excerpt (an ffmpeg run) each run on a daemon thread and report back through a
queued signal. The thread never touches a widget; the emit is guarded, so a
dialog closed meanwhile costs nothing. Not a ``QThread``, so there is nothing for
``closeEvent`` to stop (``docs/architecture.md`` §3.2).

**Played by the desktop, not by us.** The excerpt is a WAV in the system's
temporary folder, opened with ``QDesktopServices`` (``external_open``), so the
user's own player plays it. Qt Multimedia is not a dependency of Platterpus, and
playing it ourselves would add one for no gain (CLAUDE.md, deviation policy).

Non-modal (``show``), so the user can listen while the main window stays usable.
"""

from __future__ import annotations

import logging
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialogButtonBox,
    QFileDialog,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from platterpus.adapters import transcode
from platterpus.error_positions import NOTE
from platterpus.ui.dialogs.centering import CenteredDialog
from platterpus.ui.external_open import open_path_externally
from platterpus.ui.plain_text import plain_tooltip
from platterpus.unsure_positions import UnsureList, UnsurePosition, load_report

log = logging.getLogger(__name__)

#: The window's title, and the menu entry's words without the mnemonic.
TITLE: str = "Unsure positions"
_COLUMNS: tuple[str, ...] = ("Track", "Time in track", "What was reported", "Note")
#: Where excerpts are written: the system's temporary folder, which it clears.
EXCERPT_DIR: Path = Path(tempfile.gettempdir()) / "platterpus-excerpts"


def note_text(note: str) -> str:
    """The line under the table: what the list means, the same before and after."""
    return f"What this list means: {note}."


class UnsurePositionsDialog(CenteredDialog):
    """The list and the Play button. Build with a report path, or none."""

    #: (report path, UnsureList), from the loading thread.
    loaded = Signal(object, object)
    #: (transcode.DerivedFile), from the excerpt thread.
    excerpt_ready = Signal(object)

    def __init__(self, report: Path | None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(TITLE)
        self._report: Path | None = None
        self._positions: tuple[UnsurePosition, ...] = ()
        #: The daemon threads, kept so tests can join them.
        self._threads: list[threading.Thread] = []

        layout = QVBoxLayout(self)
        self._summary: QLabel = QLabel(
            "Choose a rip report to list its positions.", self
        )
        self._summary.setTextFormat(Qt.TextFormat.PlainText)
        self._summary.setWordWrap(True)
        layout.addWidget(self._summary)

        self._table: QTableWidget = QTableWidget(0, len(_COLUMNS), self)
        self._table.setHorizontalHeaderLabels(list(_COLUMNS))
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        # Each column but the last is as wide as its header or its widest cell,
        # whichever is wider, so no header is cut off ("What was reported" read
        # "Vhat was reportec" in the screen audit of 2026-12-04); the Note column
        # takes the rest of the width.
        header = self._table.horizontalHeader()
        for column in range(len(_COLUMNS) - 1):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(True)
        self._table.setAccessibleName("Positions the rip was unsure of")
        self._table.itemSelectionChanged.connect(self._update_play_enabled)
        layout.addWidget(self._table)

        # What an empty list does NOT mean, always on screen (error_positions.NOTE),
        # and so from the start: before a report is chosen the table is empty, and
        # an empty table is exactly what the note is there to explain.
        self._note: QLabel = QLabel(note_text(NOTE), self)
        self._note.setTextFormat(Qt.TextFormat.PlainText)
        self._note.setWordWrap(True)
        layout.addWidget(self._note)

        self._status: QLabel = QLabel("", self)
        self._status.setTextFormat(Qt.TextFormat.PlainText)
        self._status.setWordWrap(True)
        layout.addWidget(self._status)

        # Qt's standard Close, with this window's own buttons beside it, as every
        # other window of ours has (file_viewer.py, help_dialogs.py): Esc reaches
        # it, and the desktop's style places and labels it.
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        self._choose_button: QPushButton = QPushButton("&Choose a file…", self)
        self._choose_button.setAccessibleName("Choose a rip report file")
        self._choose_button.clicked.connect(self._on_choose)
        self._play_button: QPushButton = QPushButton(
            "&Play the selected position", self
        )
        self._play_button.setToolTip(
            "Plays a few seconds around the position (two before, three after), "
            "cut from the track's FLAC, in your desktop's audio player."
        )
        self._play_button.clicked.connect(self.play_selected)
        for button in (self._choose_button, self._play_button):
            button.setMinimumHeight(24)  # the WCAG 2.2 floor for an owned size
            buttons.addButton(button, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.loaded.connect(self._on_loaded)
        self.excerpt_ready.connect(self._on_excerpt_ready)
        self._update_play_enabled()
        if report is not None:
            self.open_report(report)

    # --- loading -------------------------------------------------------------

    def _start(self, target: Callable[..., None], *args: object) -> None:
        """Run ``target`` on a daemon thread (it reports back by a signal)."""
        thread = threading.Thread(target=target, args=args, daemon=True)
        self._threads.append(thread)
        thread.start()

    def open_report(self, report: Path) -> None:
        """Read ``report`` off the GUI thread; the table fills when it lands."""
        self._summary.setText(f"Reading {report.name}…")
        self._status.setText("")

        def work(path: Path) -> None:
            listing = load_report(path)
            try:
                self.loaded.emit(path, listing)
            except RuntimeError:  # the dialog was closed and destroyed meanwhile
                pass

        self._start(work, report)

    def _on_loaded(self, report: object, listing: object) -> None:
        if not isinstance(report, Path) or not isinstance(listing, UnsureList):
            return
        self._report = report
        self._positions = listing.positions
        self._summary.setText(f"{report.name}: {listing.summary()}")
        self._note.setText(note_text(listing.note))
        self._table.setRowCount(len(listing.positions))
        for row, position in enumerate(listing.positions):
            cells = (
                str(position.track),
                position.time_text,
                position.kind_text,
                position.note,
            )
            for column, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setToolTip(plain_tooltip(f"Disc sector (LSN) {position.lsn}"))
                self._table.setItem(row, column, item)
        if listing.positions:
            self._table.selectRow(0)
        self._update_play_enabled()

    def _on_choose(self) -> None:
        start = str(self._report.parent) if self._report else ""
        chosen, _filter = QFileDialog.getOpenFileName(
            self, "Choose a rip report", start, "Rip reports (*.platterpus.json)"
        )
        if chosen:
            self.open_report(Path(chosen))

    # --- playing -------------------------------------------------------------

    def _selected(self) -> UnsurePosition | None:
        rows = self._table.selectionModel().selectedRows()
        if not rows or not 0 <= rows[0].row() < len(self._positions):
            return None
        return self._positions[rows[0].row()]

    def _update_play_enabled(self) -> None:
        position = self._selected()
        self._play_button.setEnabled(
            position is not None and position.excerpt_window() is not None
        )

    def play_selected(self) -> None:
        """Cut the excerpt off the GUI thread, then hand it to the player."""
        position = self._selected()
        window = position.excerpt_window() if position else None
        if position is None or window is None or self._report is None:
            return
        source = self._report.parent / position.file
        dest = EXCERPT_DIR / f"track{position.track:02d}lsn{position.lsn}.wav"
        start, seconds = window
        self._status.setText(
            f"Cutting {seconds:.0f} seconds of track {position.track}…"
        )
        self._play_button.setEnabled(False)

        def work() -> None:
            try:
                EXCERPT_DIR.mkdir(exist_ok=True)
            except OSError as exc:
                made = transcode.DerivedFile(path=dest, error=str(exc))
            else:
                made = transcode.derive_excerpt(
                    source, dest, start_seconds=start, seconds=seconds
                )
            try:
                self.excerpt_ready.emit(made)
            except RuntimeError:
                pass

        self._start(work)

    def _on_excerpt_ready(self, made: object) -> None:
        self._update_play_enabled()
        if not isinstance(made, transcode.DerivedFile):
            return
        if not made.ok:
            log.warning("could not cut an excerpt to %s: %s", made.path, made.error)
            self._status.setText(f"⚠ Could not cut the excerpt: {made.error}")
            return
        self._status.setText(f"▶ Playing {made.path.name} in your audio player.")
        open_path_externally(made.path, parent=self, what="excerpt")
