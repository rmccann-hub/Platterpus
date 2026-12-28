# SPDX-License-Identifier: GPL-3.0-only
"""Bring the log and its histories from where older versions kept them.

Until 2026-12-26 the app's log, its rotations and the small histories beside it
(drive speeds, setup runs, a run's section times, each drive's setup record) were
in ``~/.local/share/platterpus``. They are now in the state folder (`paths.LOG_DIR`,
TASKS R508), with copies in the one folder of files Platterpus makes. 0.7.143 kept them
in that one folder; `log_copies.take_back` is what moves those.

Called once, as logging starts and before the log file is opened, so the history
goes on instead of beginning again. **Only files directly in the old folder move.**
Its sub-folders are old test runs and bundles: nothing reads them, they can be
large, and the clean-up window lists them for the person to decide.

**A file whose name is already taken in the new folder stays where it is**: an
older version started again beside this one writes a second ``log.txt``, and
neither may be lost to the other.

One file goes elsewhere: the note of the system packages we installed is not a log.
The uninstaller decides by it, so it lives with the settings, which nobody empties
the way they empty Downloads.

Never raises: a log that cannot be moved must not stop the app from starting.
"""

from __future__ import annotations

import errno
import logging
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from platterpus import paths
from platterpus.deps.system_packages_marker import MARKER_NAME, MARKER_PATH

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class MovedLogs:
    """What :func:`bring_old_logs` did, to be logged once the log is open."""

    moved: int = 0
    left: tuple[str, ...] = ()

    def line(self, old: Path, new: Path) -> str:
        """One sentence for the log, or ``""`` when there was nothing to do."""
        if not self.moved and not self.left:
            return ""
        text = f"moved {self.moved} file(s) from the old log folder {old} to {new}"
        if self.left:
            text += f"; left in place: {'; '.join(self.left)}"
        return text


def _move(source: Path, target: Path) -> None:
    """Rename, or copy and then delete when the two are on different disks."""
    try:
        os.rename(source, target)
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise
        shutil.move(source, target)


def bring_old_logs(
    old: Path | None = None,
    new: Path | None = None,
    install_note: Path = MARKER_PATH,
) -> MovedLogs:
    """Move every file of the old log folder into the new one. Never raises."""
    old = paths.OLD_LOG_DIR if old is None else old
    new = paths.LOG_DIR if new is None else new
    moved = 0
    left: list[str] = []
    try:
        if old == new or not old.is_dir():
            return MovedLogs()
        files = sorted(p for p in old.iterdir() if p.is_file() or p.is_symlink())
    except OSError as exc:
        return MovedLogs(left=(f"the folder could not be read ({exc})",))
    for source in files:
        target = install_note if source.name == MARKER_NAME else new / source.name
        if os.path.lexists(target):
            left.append(f"{source.name} (the new folder already has one)")
            continue
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            _move(source, target)
            moved += 1
        except OSError as exc:
            left.append(f"{source.name} ({exc})")
    try:
        old.rmdir()  # only an empty folder goes; anything left keeps it
    except OSError:
        pass
    return MovedLogs(moved, tuple(left))
