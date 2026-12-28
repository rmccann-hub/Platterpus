# SPDX-License-Identifier: GPL-3.0-only
"""Copies of the app's logs and small histories, in the one folder of files it makes.

The owner, 2026-12-28 (TASKS R508): *"this folder should only be an output folder,
copies of needed files. if logs are important for the function of the app, keep the
master copy somewhere that makes sense near the app. only send duplicates here."*

* **The master copies** are in `paths.LOG_DIR` (``~/.local/state/platterpus``), the
  folder the XDG Base Directory Specification gives to logs and history. The app reads
  and writes only those, so a Downloads folder that is emptied, full, read-only or on a
  stalled network share takes nothing from it.
* **The duplicates** are in `paths.LOG_COPIES_DIR`, where a person finds them and every
  "attach a file" window shows them. :func:`refresh` makes them again when the app
  starts, after each file to send, and as it closes.

**Either folder can be deleted.** Missing duplicates are made again from the masters.
Missing masters are taken back from the duplicates (:func:`take_back`), which is also
how an installation of 0.7.143, whose masters were in Downloads, moves over. When both
are gone, the app starts from nothing.

Never raises: neither folder may keep the app from starting or a rip from finishing.
"""

from __future__ import annotations

import contextlib
import logging
import os
import re
import shutil
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from platterpus import drive_setup_record, paths

log = logging.getLogger(__name__)

#: The files that are ours in either folder: the two logs with their rotations, the
#: histories, and each drive's setup record. By name, because Downloads is a person's
#: own folder and a file of theirs must never be taken from it.
_OURS: Final[re.Pattern[str]] = re.compile(
    r"(?P<log>log|problems)\.txt(?:\.(?P<rotation>\d{1,3}))?"
    r"|[a-z]{1,40}(?:-[a-z]{1,40}){0,5}\.jsonl"
    r"|drivesetup[a-z0-9]{1,80}\.json"
)

#: Rotations copied beside each log. One: a log that has just rotated is nearly empty,
#: and what was asked about is then in the first. A file to send carries them all.
_ROTATIONS_COPIED: Final[int] = 1

#: How long a closing app waits for its last copies. Ordinarily they take milliseconds.
LAST_COPY_S: Final[float] = 2.0

#: One at a time: two could write the same temporary name.
_refreshing: Final[threading.Lock] = threading.Lock()

#: Set when the person has just cleared the copies. The one at the app's end would put
#: them straight back, seconds after they were told that the files are gone; the next
#: start, or the next file to send, makes them again.
_paused: Final[threading.Event] = threading.Event()


@dataclass(frozen=True)
class Done:
    """What :func:`refresh` or :func:`take_back` did, by file name."""

    done: tuple[str, ...] = ()
    failed: tuple[str, ...] = ()


def is_ours(name: str) -> bool:
    """Whether ``name`` is a log or history this module copies or takes back. Pure."""
    return _OURS.fullmatch(name) is not None


def _is_copied(name: str) -> bool:
    match = _OURS.fullmatch(name)
    return match is not None and int(match["rotation"] or 0) <= _ROTATIONS_COPIED


def _files(folder: Path) -> list[Path]:
    """The regular files directly in ``folder``; links are not followed."""
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.iterdir() if p.is_file() and not p.is_symlink())


def _put(source: Path, target: Path) -> None:
    """Copy through a temporary name, so a copy cut short is never taken for the file."""
    part = target.with_name(f"{target.name}.part")
    try:
        shutil.copy2(source, part)
        os.replace(part, target)
    except OSError:
        with contextlib.suppress(OSError):
            part.unlink(missing_ok=True)
        raise


def _same(source: Path, target: Path) -> bool:
    """Whether the duplicate is already of this version, by size and time."""
    try:
        a, b = source.stat(), target.stat()
    except OSError:
        return False
    return (a.st_size, a.st_mtime_ns) == (b.st_size, b.st_mtime_ns)


def refresh(master: Path | None = None, copies: Path | None = None) -> Done:
    """Make each duplicate again that is missing or older than its master.

    Removes nothing: an old duplicate is for *Clean up old files*. With no master
    folder (an uninstall has just removed it) it makes nothing either.
    """
    master = paths.LOG_DIR if master is None else master
    copies = paths.LOG_COPIES_DIR if copies is None else copies
    done: list[str] = []
    failed: list[str] = []
    _paused.clear()
    with _refreshing:
        try:
            if master == copies:
                return Done()
            wanted = [p for p in _files(master) if _is_copied(p.name)]
            if wanted:
                copies.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            log.info("no copies of the logs in %s: %s", copies, exc)
            return Done(failed=(str(exc),))
        for source in wanted:
            target = copies / source.name
            if _same(source, target):
                continue
            try:
                _put(source, target)
                done.append(source.name)
            except OSError as exc:
                failed.append(f"{source.name} ({exc})")
    if failed:
        log.info("logs not copied to %s: %s", copies, "; ".join(failed))
    return Done(tuple(done), tuple(failed))


def refresh_within(seconds: float) -> bool:
    """:func:`refresh`, waited for no longer than ``seconds``: for the app's last act.

    Says whether it ended. One that did not is a thread the process ends with; the
    next start makes the copies. Does nothing after :func:`pause`.
    """
    if _paused.is_set():
        return True
    thread = refresh_soon()
    thread.join(max(0.0, seconds))
    return not thread.is_alive()


def pause() -> None:
    """The person cleared the copies: leave them away until something asks for them."""
    _paused.set()


def refresh_soon() -> threading.Thread:
    """:func:`refresh` on a thread of its own, for the window's thread to call."""
    thread = threading.Thread(target=refresh, daemon=True, name="log-copies")
    thread.start()
    return thread


def take_back(master: Path | None = None, copies: Path | None = None) -> Done:
    """Move into the master folder what only the duplicates' folder has.

    For the start of the app, before the log is opened. A rotated log comes back only
    when the log itself is missing: that is what a deleted folder looks like, and one
    rotation removed on its own was removed on purpose. For the same reason a drive's
    older setup record comes back only when none of that drive's is left: the app keeps
    the newest few and removes the rest, and each start would undo that.
    """
    master = paths.LOG_DIR if master is None else master
    copies = paths.LOG_COPIES_DIR if copies is None else copies
    done: list[str] = []
    failed: list[str] = []
    try:
        if master == copies:
            return Done()
        found = [p for p in _files(copies) if is_ours(p.name)]
        lost = {n for n in ("log.txt", "problems.txt") if not (master / n).exists()}
        kept = drive_setup_record.kept_by_drive(master)
        wanted = [
            p
            for p in found
            if not os.path.lexists(master / p.name)
            and (
                (match := _OURS.fullmatch(p.name)) is None
                or match["log"] is None
                or f"{match['log']}.txt" in lost
            )
            and drive_setup_record.drive_of(p.name) not in kept
        ]
        if wanted:
            master.mkdir(mode=0o700, parents=True, exist_ok=True)
    except OSError as exc:
        return Done(failed=(str(exc),))
    for source in wanted:
        try:
            _put(source, master / source.name)
            source.unlink()
            done.append(source.name)
        except OSError as exc:
            failed.append(f"{source.name} ({exc})")
    done += _take_back_rip_records(master, copies)
    return Done(tuple(done), tuple(failed))


def _take_back_rip_records(master: Path, copies: Path) -> list[str]:
    """0.7.143 kept cyanrip's record of each rip there: for some, the only copy."""
    from platterpus.rip_records_folder import RIP_RECORDS_DIR_NAME, file_away

    folder = copies / RIP_RECORDS_DIR_NAME
    try:
        records = [p for p in _files(folder) if p.suffix == ".json"]
    except OSError:
        return []
    moved = file_away(records, master / RIP_RECORDS_DIR_NAME)
    with contextlib.suppress(OSError):
        folder.rmdir()  # only an empty folder goes
    return [f"{RIP_RECORDS_DIR_NAME}/{p.name}" for p in moved]
