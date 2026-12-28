# SPDX-License-Identifier: GPL-3.0-only
"""Move a file or a folder so that it is never lost and never half there.

``shutil.move`` is a rename on one disk, and a copy and then a delete between two. When
that copy failed half-way, because the other disk filled up or was unplugged, what it
had copied stayed there under the album's own name: a folder in the library that looked
like the album and was not all of it (TASKS R517). So between two disks:

1. copy into a hidden folder beside the place it is going to;
2. put every file on the disk, read it back, and compare it with what was read here;
3. give the copy its name, in one step;
4. only then delete the original, and only the files that were copied and have not
   changed since.

Until step 3 nothing has the new name, and any failure removes the hidden folder. After
it, the copy is whole. So whatever goes wrong, and whenever, one of the two is whole.

A :class:`MoveFailed` says why in a sentence for a person. It is an ``OSError``, so a
caller that handled ``shutil.move``'s failures handles this one's. No Qt. It can take
minutes, so never on the window's thread; ``stop`` ends it between two pieces of a file.
"""

from __future__ import annotations

import errno
import hashlib
import logging
import os
import shutil
import stat
import tempfile
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from platterpus.atomic_write import fsync_directory
from platterpus.disk_space import size_words

log = logging.getLogger(__name__)

#: How the hidden folder a copy is made in begins. Hidden, so a music player that
#: watches the library does not take up a half-copied album.
WORK_PREFIX: Final[str] = ".platterpus-moving-"

#: A hidden folder nothing has touched for this long is left from a move that was
#: killed. A shorter time could remove one another computer is filling.
_LEFTOVER_AFTER_SECONDS: Final[float] = 3600.0

_PIECE_BYTES: Final[int] = 1024 * 1024

#: What the system's error numbers mean to the person whose disk it is.
_PLAIN: Final[dict[int, str]] = {
    errno.ENOSPC: "the disk is full",
    errno.EDQUOT: "the space you are allowed on that disk is used up",
    errno.EROFS: "that disk can be read and not written to",
    errno.EACCES: "Platterpus is not allowed to write there",
    errno.EPERM: "the disk does not allow it",
    errno.EIO: "the disk could not be read or written",
    errno.ENAMETOOLONG: "the name is too long for that disk",
    errno.EINVAL: "that disk does not take the name, which has a character it refuses",
    errno.ENODEV: "the disk is no longer there",
    errno.ENOTCONN: "the network folder is no longer connected",
    errno.ESTALE: "the network folder is no longer connected",
    errno.EFBIG: "the file is too big for that disk",
    errno.EEXIST: "something with that name is already there",
    errno.ENOTEMPTY: "something with that name is already there",
}


class MoveFailed(OSError):
    """The move did not happen, and what was to be moved is where it was."""


class MoveStopped(MoveFailed):
    """As :class:`MoveFailed`, because ``stop`` said so."""


@dataclass(frozen=True)
class _Copied:
    """One file of the original, as it was when it was read."""

    path: Path
    size: int
    changed_ns: int


def plain_reason(exc: OSError) -> str:
    """Why, in words, naming the file when the error does."""
    if isinstance(exc, MoveFailed):
        return str(exc)
    words = _PLAIN.get(exc.errno or 0) or exc.strerror or type(exc).__name__
    name = exc.filename2 or exc.filename
    return f"{words} (at {Path(os.fsdecode(name)).name})" if name else words


def move(
    source: Path, destination: Path, *, stop: Callable[[], bool] = lambda: False
) -> str:
    """Move ``source`` to ``destination``. What could not be tidied up, or ``""``.

    ``destination`` is the new path itself, not the folder to put it in; a file there
    is replaced, as a rename does. Raises :class:`MoveFailed` when nothing was moved.
    """
    try:
        os.rename(source, destination)
        return ""
    except OSError as exc:
        if exc.errno != errno.EXDEV:
            raise MoveFailed(plain_reason(exc)) from exc
    try:
        return _across_disks(source, destination, stop)
    except MoveFailed:
        raise
    except OSError as exc:
        raise MoveFailed(plain_reason(exc)) from exc


def _across_disks(source: Path, destination: Path, stop: Callable[[], bool]) -> str:
    """The copy, the check, the naming and the deletion, in that order."""
    parent = destination.parent
    remove_leftovers(parent)
    _refuse_when_too_small(source, parent)
    work = Path(tempfile.mkdtemp(prefix=WORK_PREFIX, dir=parent))
    try:
        made = work / "copy"
        copied, folders = _copy(source, made, stop)
        fsync_directory(work)
        os.rename(made, destination)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    fsync_directory(parent)
    return _delete_original(source, copied, folders)


def _refuse_when_too_small(source: Path, parent: Path) -> None:
    """Say so before the copy, not after ten minutes of it."""
    needed = sum(path.lstat().st_size for path in _files(source))
    try:
        free = shutil.disk_usage(parent).free
    except OSError as exc:  # a network folder may not say; the copy will find out
        log.info("the free space at %s is not known: %s", parent, exc)
        return
    if free < needed:
        raise MoveFailed(
            f"that disk has {size_words(free)} free and {size_words(needed)} is needed"
        )


def _files(source: Path) -> Iterator[Path]:
    """Every file and link under ``source``, or ``source`` itself."""
    if not source.is_dir() or source.is_symlink():
        yield source
        return
    for folder, below, names in os.walk(source, onerror=_raise):
        links = [name for name in below if (Path(folder) / name).is_symlink()]
        for name in sorted([*names, *links]):
            yield Path(folder) / name


def _raise(exc: OSError) -> None:
    """``os.walk`` skips a folder it cannot read, which would lose what is in it."""
    raise exc


def _copy(
    source: Path, made: Path, stop: Callable[[], bool]
) -> tuple[list[_Copied], list[Path]]:
    """Copy ``source`` to ``made`` and check it. The files and the folders copied."""
    if not source.is_dir() or source.is_symlink():
        return [_copy_one(source, made, stop)], []
    folders = [Path(folder) for folder, _below, _names in os.walk(source)]
    for folder in folders:
        (made / folder.relative_to(source)).mkdir()
    copied = [
        _copy_one(path, made / path.relative_to(source), stop)
        for path in _files(source)
    ]
    for folder in reversed(folders):  # the innermost first: a copy changes its time
        there = made / folder.relative_to(source)
        _keep_times(folder, there)
        fsync_directory(there)
    return copied, folders


def _copy_one(source: Path, target: Path, stop: Callable[[], bool]) -> _Copied:
    """One file, written, on the disk, and read back the same."""
    before = source.lstat()
    if stat.S_ISLNK(before.st_mode):
        os.symlink(os.readlink(source), target)
        return _Copied(source, before.st_size, before.st_mtime_ns)
    if not stat.S_ISREG(before.st_mode):
        raise MoveFailed(f"{source.name} is not an ordinary file")
    read = hashlib.sha256()
    with source.open("rb") as from_here, target.open("xb") as to_there:
        while piece := from_here.read(_PIECE_BYTES):
            if stop():
                raise MoveStopped("it was stopped")
            read.update(piece)
            to_there.write(piece)
        to_there.flush()
        os.fsync(to_there.fileno())
    if _sum_of(target, stop) != read.digest():
        raise MoveFailed(f"the copy of {source.name} came out different")
    _keep_times(source, target)
    return _Copied(source, before.st_size, before.st_mtime_ns)


def _sum_of(path: Path, stop: Callable[[], bool]) -> bytes:
    """The checksum of what the disk holds, not of what memory still does."""
    found = hashlib.sha256()
    with path.open("rb") as handle:
        try:
            os.posix_fadvise(handle.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
        except OSError:  # some network folders have no such thing
            log.debug("%s is read back from memory", path)
        while piece := handle.read(_PIECE_BYTES):
            if stop():
                raise MoveStopped("it was stopped")
            found.update(piece)
    return found.digest()


def _keep_times(source: Path, target: Path) -> None:
    """Dates and permissions, where the other disk has them. The audio is there."""
    try:
        shutil.copystat(source, target)
    except OSError as exc:
        log.debug("%s keeps no dates or permissions: %s", target, exc)


def _delete_original(source: Path, copied: list[_Copied], folders: list[Path]) -> str:
    """Delete what was copied. A file that is new or changed since stays."""
    kept: list[str] = []
    for one in copied:
        try:
            now = one.path.lstat()
            if (now.st_size, now.st_mtime_ns) != (one.size, one.changed_ns):
                kept.append(f"{one.path.name} has changed since it was copied")
                continue
            one.path.unlink()
        except FileNotFoundError:
            continue
        except OSError as exc:
            kept.append(plain_reason(exc))
    for folder in reversed(folders):
        try:
            folder.rmdir()
        except OSError as exc:
            if exc.errno != errno.ENOTEMPTY:
                kept.append(plain_reason(exc))
            elif not kept:
                kept.append(f"{folder.name} has a file that was not there before")
    if not kept:
        return ""
    log.warning("the original at %s is not all gone: %s", source, "; ".join(kept))
    return kept[0]


def remove_leftovers(parent: Path) -> int:
    """Remove hidden folders a killed move left in ``parent``. Never raises.

    What is in one is a copy: the original is deleted only once the copy has left it.
    """
    removed = 0
    try:
        found = [entry for entry in parent.iterdir() if _is_leftover(entry)]
    except OSError as exc:
        log.info("%s could not be looked through for old copies: %s", parent, exc)
        return 0
    for entry in found:
        shutil.rmtree(entry, ignore_errors=True)
        removed += 1
        log.info("removed %s, left from a move that was cut short", entry)
    return removed


def _is_leftover(entry: Path) -> bool:
    """One of ours, a real folder, and untouched for an hour in every part."""
    if not entry.name.startswith(WORK_PREFIX):
        return False
    try:
        if entry.is_symlink() or not entry.is_dir():
            return False
        newest = max(
            max(path.lstat().st_ctime for path in (Path(folder), *_in(folder, names)))
            for folder, _below, names in os.walk(entry)
        )
    except (OSError, ValueError):
        return False
    return time.time() - newest > _LEFTOVER_AFTER_SECONDS


def _in(folder: str, names: list[str]) -> list[Path]:
    """The paths of ``names`` in ``folder``."""
    return [Path(folder) / name for name in names]
