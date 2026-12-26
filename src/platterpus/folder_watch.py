# SPDX-License-Identifier: GPL-3.0-only
"""Keep hold of a folder, and say where it went if somebody moves it (TASKS R436).

**Why it exists.** On 2026-12-26 a Full acceptance run's session folder left its
place in the middle of a rip, eleven hours in. Everything written by path after
that failed or was lost, and the app could only say *no such file or directory*:
not whether the folder had been deleted, which loses what was in it, or moved
(the desktop's Trash moves), which loses nothing.

**How it can know.** A path is a name; an open folder is the folder itself. On
Linux a process that holds a folder open can ask the kernel for that folder's
name NOW (``/proc/self/fd/<n>``, `proc_pid_fd(5)
<https://man7.org/linux/man-pages/man5/proc_pid_fd.5.html>`_), and the answer
follows a rename, whoever did it. The answer is checked, never trusted: only a
name that leads back to the very same folder (its device and inode) counts as
where it is.

**What it cannot follow.** A move to another disk is a copy and a delete, so it
reads as deleted. That is said as it is: what this process holds IS deleted.

The folder is opened with ``O_PATH``, which gives a handle to the folder and no
access to what is in it. Small local reads; never raises. Qt-free.
"""

from __future__ import annotations

import logging
import os
import weakref
from dataclasses import dataclass
from pathlib import Path
from typing import Final

log = logging.getLogger(__name__)

#: The folder is where it was.
PRESENT: Final[str] = "present"
#: It is somewhere else now, and :attr:`FolderFate.where` says where.
MOVED: Final[str] = "moved"
#: It has been deleted (or moved to another disk, which deletes it here).
DELETED: Final[str] = "deleted"
#: It is not where it was, and where it went is not determined.
GONE: Final[str] = "gone"
#: The question could not be answered. Never read as gone.
NOT_DETERMINED: Final[str] = "not determined"

#: What the kernel adds to the name of a folder that has been deleted.
_DELETED_SUFFIX: Final[str] = " (deleted)"


@dataclass(frozen=True)
class FolderFate:
    """What became of a watched folder; ``where`` is set only for ``MOVED``."""

    state: str
    where: Path | None = None

    @property
    def left(self) -> bool:
        """Whether the folder is known to be no longer in its place."""
        return self.state in (MOVED, DELETED, GONE)


class FolderWatch:
    """One folder, held from now on. Close it, or let it go out of use."""

    def __init__(self, path: Path) -> None:
        """Take hold of ``path``. A folder that cannot be held is not watched
        (:attr:`holding` is False), which costs the caller only the answer."""
        self.path: Path = path
        self._fd: int | None = None
        self._identity: tuple[int, int] | None = None
        try:
            fd = os.open(path, os.O_PATH | os.O_DIRECTORY | os.O_CLOEXEC)
        except OSError as exc:
            log.debug("cannot watch the folder %s: %r", path, exc)
            return
        # Closed when this object goes, so a caller that never reaches its own
        # `close` (a run whose window is destroyed) does not leak the handle.
        self._closer = weakref.finalize(self, os.close, fd)
        self._fd = fd
        try:
            held = os.fstat(fd)
        except OSError as exc:  # pragma: no cover: fstat of a handle just opened
            log.debug("cannot read the folder %s: %r", path, exc)
            self.close()
            return
        self._identity = (held.st_dev, held.st_ino)

    @property
    def holding(self) -> bool:
        """Whether the folder is held, so its fate can be told."""
        return self._fd is not None

    def close(self) -> None:
        """Let go of the folder. Safe to call twice."""
        if self._fd is not None:
            self._fd = None
            self._closer()

    def fate(self) -> FolderFate:
        """Where the folder is now. Never raises."""
        if self._fd is None:
            return FolderFate(NOT_DETERMINED)
        try:
            here = os.stat(self.path)
        except (FileNotFoundError, NotADirectoryError):
            pass  # the name leads nowhere now: ask what became of the folder
        except OSError:
            return FolderFate(NOT_DETERMINED)
        else:
            if (here.st_dev, here.st_ino) == self._identity:
                return FolderFate(PRESENT)
            # Another folder has taken its name: the one held is elsewhere.
        return self.whereabouts()

    def whereabouts(self) -> FolderFate:
        """Where the folder held is, whatever is at its old name. Never raises.

        :meth:`fate` asks whether it left; this asks only where it is, for a
        caller that knows it left and has since put a new folder in its place.
        """
        if self._fd is None:
            return FolderFate(NOT_DETERMINED)
        try:
            name = os.readlink(f"/proc/self/fd/{self._fd}")
        except OSError:
            return FolderFate(GONE)
        try:
            there = os.stat(name)
        except OSError:
            deleted = name.endswith(_DELETED_SUFFIX)
            return FolderFate(DELETED if deleted else GONE)
        if (there.st_dev, there.st_ino) != self._identity:
            return FolderFate(DELETED if name.endswith(_DELETED_SUFFIX) else GONE)
        return FolderFate(MOVED, Path(name))


def left_sentence(folder: Path, fate: FolderFate) -> str:
    """What a person is told of a rips folder that left while a disc was read.

    "" for a folder still in its place, or one nothing could be learned about:
    a sentence is a claim, and there is none to make.
    """
    if fate.state == MOVED:
        return (
            f"Your output folder {folder} was moved to {fate.where} while the disc "
            "was being read. This rip is there."
        )
    if fate.state == DELETED:
        return (
            f"Your output folder {folder} was deleted while the disc was being read, "
            "so this rip's files are gone. Rip the disc again."
        )
    if fate.state == GONE:
        return (
            f"Your output folder {folder} disappeared while the disc was being read, "
            "and where it went could not be found out. If you moved it, this rip is "
            "in it."
        )
    return ""
