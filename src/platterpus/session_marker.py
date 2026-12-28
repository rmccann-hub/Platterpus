# SPDX-License-Identifier: GPL-3.0-only
"""A small file in each test run's folder: that it began, and whether it was packed.

A test run ends with one file to send. When the window was closed in the middle of
one, or the app or the computer stopped, nothing was packed: the folder stayed with
no word on what it was, and *Clean up old files* could not tell it from a finished
one whose file had been sent and thrown away (the owner's run of 2026-12-28, TASKS
R510). So each run says so itself:

* :func:`begin` writes the file when the run starts, and keeps it locked for as long as
  this process lives. The lock is the system's, so it ends with the process however
  that ends, and another Platterpus can see that the run is still going.
* :func:`packed` writes the name of the file to send into it, and :func:`over` that the
  run ended with nothing worth sending.

`unfinished_tests` packs the ones that began and were never packed; `old_files` reads
the same file. Never raises: a test does not stop because its note could not be written.
"""

from __future__ import annotations

import fcntl
import json
import logging
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import IO, Final

log = logging.getLogger(__name__)

NAME: Final[str] = "session.json"

#: More than any note of ours: a file this long is something else.
_MOST_READ: Final[int] = 20_000


@dataclass(frozen=True)
class Note:
    """What the file says. Every field has a default, so an older note still reads."""

    #: The run's time as its folder's and its file's names carry it.
    stamp: str = ""
    #: The word its file to send is named with (`send_folder.bundle_kind`).
    kind: str = ""
    #: When it began, as ``time.time()`` counts.
    started: float = 0.0
    #: The Platterpus that ran it.
    version: str = ""
    #: Whether it is a test of *Run tests…*, whose rips are in its own folder.
    session: bool = True
    #: The file to send, by name. "" until there is one.
    packed: str = ""
    #: Whether it ended by itself with nothing to send, so none is to be made.
    over: bool = False
    #: How often packing it afterwards was tried.
    tries: int = 0


#: The notes of this process's own runs, open and locked, by folder.
_held: Final[dict[Path, IO[str]]] = {}


def begin(folder: Path, note: Note) -> None:
    """Say that a run began in ``folder``."""
    try:
        file = open(folder / NAME, "w+", encoding="utf-8")
    except OSError as exc:
        log.warning("could not write the test's note in %s: %s", folder, exc)
        return
    _held[folder] = file
    try:
        fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        _write(file, note)
    except OSError as exc:
        log.warning("could not write the test's note in %s: %s", folder, exc)


def packed(folder: Path, name: str) -> None:
    """Say that ``folder``'s run is packed into the file called ``name``."""
    _change(folder, packed=name)


def over(folder: Path) -> None:
    """Say that ``folder``'s run ended with nothing to send."""
    _change(folder, over=True)


def ended(folder: Path, bundle: Path | None) -> None:
    """The run ended and was packed into ``bundle``; None when that failed, and then
    the next start tries again."""
    if bundle is not None:
        packed(folder, bundle.name)
    elif (file := _held.pop(folder, None)) is not None:
        file.close()


def tried(folder: Path) -> None:
    """Count one more try at packing it afterwards."""
    note = read(folder)
    _change(folder, tries=(note.tries if note else 0) + 1)


def read(folder: Path) -> Note | None:
    """The note in ``folder``; None when there is none that we can read."""
    try:
        with open(folder / NAME, encoding="utf-8", errors="replace") as file:
            found = json.loads(file.read(_MOST_READ))
    except (OSError, ValueError, RecursionError):
        return None
    if not isinstance(found, dict):
        return None
    known = {f.name: type(f.default) for f in fields(Note)}
    values: dict[str, object] = {}
    for name, kind in known.items():
        value = found.get(name)
        if kind is float and type(value) is int:
            value = float(value) if abs(value) < 1e15 else 0.0
        if type(value) is kind:
            values[name] = value
    return Note(**values)  # type: ignore[arg-type]  # each checked against its field


def is_running(folder: Path) -> bool:
    """Whether the run in ``folder`` is still going, in this Platterpus or another."""
    if folder in _held:
        return True
    try:
        with open(folder / NAME, encoding="utf-8") as file:
            fcntl.flock(file, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except OSError:
        return False
    return False


def _change(folder: Path, **values: object) -> None:
    note = read(folder)
    if note is None:
        return  # a run of before these notes, or its folder is gone
    file = _held.pop(folder, None)
    try:
        with file or open(folder / NAME, "r+", encoding="utf-8") as opened:
            _write(opened, Note(**{**asdict(note), **values}))
    except OSError as exc:
        log.warning("could not write the test's note in %s: %s", folder, exc)


def _write(file: IO[str], note: Note) -> None:
    file.seek(0)
    file.truncate()
    json.dump(asdict(note), file, indent=1)
    file.write("\n")
    file.flush()
