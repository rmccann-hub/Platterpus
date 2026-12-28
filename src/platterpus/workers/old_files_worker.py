# SPDX-License-Identifier: GPL-3.0-only
"""OldFilesWorker: looks for old files, and clears the picked ones, off the GUI thread.

A test run can be thousands of files on a slow disk, so neither half may run on the
Qt main thread (CLAUDE.md, *Never block the GUI thread*).

``cancel()`` is a flag, and the engine reads it: `old_files.measure` asks before
every file it looks at and `old_files.clear` before every item it clears. Neither
starts a program, so there is no child to kill. The longest it can take to notice is
one item going to the Trash, which on one disk is a rename.

Signals:
  scanned(object)   — old_files.FoundFiles, when :meth:`scan` finishes
  clearing(object)  — the OldFile about to go
  finished(object)  — a ClearResult from :meth:`clear`, or None from a scan or a crash
"""

from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QFile, QObject, Signal, Slot

from platterpus import old_files
from platterpus.old_files import FoundFiles, OldFile, Places, Trash

log = logging.getLogger(__name__)


def to_trash(path: Path) -> bool:
    """Put ``path`` in the desktop's Trash, where it can be restored from."""
    return bool(QFile.moveToTrash(str(path)))


class OldFilesWorker(QObject):
    """Runs one look or one clean-up on a worker thread."""

    scanned = Signal(object)  # FoundFiles (old_files): the files, and what was left out
    clearing = Signal(object)  # OldFile
    #: What went and what stayed; None when it only looked.
    finished = Signal(object)  # ClearResult | None

    def __init__(
        self,
        places: Places,
        files: tuple[OldFile, ...] = (),
        trash: Trash = to_trash,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._places: Places = places
        self._files: tuple[OldFile, ...] = files
        self._trash: Trash = trash
        self._cancelled: bool = False

    def cancel(self) -> None:
        """Stop before the next file. Safe from any thread: it sets one flag."""
        self._cancelled = True

    @Slot()
    def scan(self) -> None:
        """Look; emit ``scanned``, then ``finished(None)``."""
        try:
            found = old_files.scan(self._places, stopped=lambda: self._cancelled)
        except Exception:  # noqa: BLE001 — a worker must always finish
            log.exception("looking for old files crashed")
            found = FoundFiles()
        self.scanned.emit(found)
        self.finished.emit(None)

    @Slot()
    def clear(self) -> None:
        """Clear the files given; emit each, then what happened."""
        try:
            done = old_files.clear(
                self._files,
                self._places,
                self._trash,
                progress=self.clearing.emit,
                stopped=lambda: self._cancelled,
            )
        except Exception:  # noqa: BLE001 — a worker must always finish
            log.exception("clearing old files crashed")
            done = None
        self.finished.emit(done)
