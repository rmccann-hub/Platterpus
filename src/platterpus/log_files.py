# SPDX-License-Identifier: GPL-3.0-only
"""A log file that says which build wrote it, and that comes back when it is deleted.

Both of the app's logs are this class: ``log.txt`` (`logging_setup`) and the problem
log with its copy (`problem_log`).

**Why it comes back.** A program goes on writing to a file after the file is deleted:
the lines land in something no name leads to, and vanish when the program ends. The
logs are in the person's own Downloads folder since TASKS R442, which people empty,
so an emptied Downloads folder used to end the log of everything after it, without a
word (TASKS R462). Now each record first checks that the file is still there.

**Why it must also be told to stop.** An uninstall removes these folders for good
while the app is running. A log that came back then would leave a folder behind after
the window said that everything was gone, so the uninstaller calls :func:`let_go`.
"""

from __future__ import annotations

import logging
import os
import shutil
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import TextIO


class LogFile(RotatingFileHandler):
    """A rotating log file stamped with the build, opened again if it is deleted.

    The banner is written each time a file is opened and after each rotation, because
    a log excerpt is often the only thing in a bug report, and a rotated backup
    (``log.txt.3``) would otherwise not say which Platterpus wrote it.

    ``banner_first=False`` keeps the banner back until there is a record to put under
    it, for a log that is meant to be short: a run with nothing to say adds nothing.

    ``restore_from`` names another file that holds the same records. When this one is
    gone, it starts again as a copy of that one instead of empty.
    """

    def __init__(
        self,
        path: Path,
        *,
        banner: str,
        max_bytes: int,
        backups: int,
        banner_first: bool = True,
        restore_from: Path | None = None,
        folder_mode: int = 0o777,
    ) -> None:
        # Set before super().__init__, which opens the file.
        self._banner: str = banner
        self._restore_from: Path | None = restore_from
        self._folder_mode: int = folder_mode
        self._finished: bool = False
        self._banner_due: bool = not banner_first
        self.path: Path = path
        path.parent.mkdir(mode=folder_mode, parents=True, exist_ok=True)
        super().__init__(
            path, maxBytes=max_bytes, backupCount=backups, encoding="utf-8"
        )
        if banner_first:
            self._write_line(banner)

    def emit(self, record: logging.LogRecord) -> None:
        """Write ``record``, to a file that is there.

        One that cannot be opened again is passed over without an error on the
        terminal for every record, and tried again at the next: a full or read-only
        disk can recover, and the other logs still have the record.
        """
        if self._finished or not self._file_is_there():
            return
        if self._banner_due:
            self._banner_due = False
            self._write_line(self._banner)
        super().emit(record)

    def doRollover(self) -> None:  # noqa: N802 — RotatingFileHandler's own name
        super().doRollover()
        self._write_line(self._banner)

    def finish(self) -> None:
        """Close the file and never open it again: its folder is being removed."""
        self.acquire()
        try:
            self._finished = True
            self.close()
        finally:
            self.release()

    def _file_is_there(self) -> bool:
        """Whether the open file is still at its path; opens it again when it is not."""
        if self.stream is not None and not self._was_deleted(self.stream):
            return True
        try:
            if self.stream is not None:
                self.stream.close()
                self.stream = None  # logging's own way of saying "closed"
            self.path.parent.mkdir(mode=self._folder_mode, parents=True, exist_ok=True)
            brought_back = bring_back(self.path, self._restore_from)
            self.stream = self._open()
        except OSError:
            return False
        self._write_line(self._banner)
        self._banner_due = False
        self._write_line(
            "(this file was deleted while Platterpus was running, and was "
            + (
                f"brought back from {self._restore_from})"
                if brought_back
                else "begun again)"
            )
        )
        return True

    def _was_deleted(self, open_file: TextIO) -> bool:
        """Whether nothing leads to the open file any more.

        Two ways to see it: no file at the path (also what moving the folder to the
        Trash looks like), or an open file with no name left, which is a deletion
        after which another copy of the app made a new file at the same path.
        """
        try:
            os.stat(self.path)
            return os.fstat(open_file.fileno()).st_nlink == 0
        except (FileNotFoundError, NotADirectoryError):
            return True
        except (OSError, ValueError):
            return False  # could not tell: go on writing where we were

    def _write_line(self, text: str) -> None:
        """Write one line of our own. A log must never stop the app, so an I/O error
        is let go: only this line is lost, and the next record says so itself."""
        try:
            if self.stream is not None:
                self.stream.write(text + "\n")
                self.stream.flush()
        except OSError:
            pass


def bring_back(missing: Path, source: Path | None) -> bool:
    """Copy ``source`` to ``missing`` when only ``source`` exists. Says whether it did.

    Through a temporary name, so a copy cut short is never taken for the log.
    """
    if source is None or missing.exists() or not source.is_file():
        return False
    part = missing.with_name(f"{missing.name}.part")
    try:
        missing.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, part)
        os.replace(part, missing)
    except OSError:
        part.unlink(missing_ok=True)
        return False
    return True


def let_go(folder: Path) -> int:
    """Close every log file in ``folder`` for good, and say how many.

    For the uninstaller, just before it removes the folder (see the module's own
    description). The terminal and the in-memory log go on.
    """
    gone = Path(os.path.realpath(folder))
    count = 0
    for handler in list(logging.getLogger().handlers):
        if isinstance(handler, LogFile) and Path(
            os.path.realpath(handler.path)
        ).is_relative_to(gone):
            handler.finish()
            count += 1
    return count
