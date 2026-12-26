# SPDX-License-Identifier: GPL-3.0-only
"""Find the old files Platterpus made, and clear the ones the person picked.

The engine of *Tools → Clean up old files…* (the owner, 2026-12-26: *"platterpus
should also have a "cleanup" option to remove all old and unused files"*, TASKS
R446). No Qt: the worker hands in the desktop's Trash as a function.

**Only files Platterpus or cyanrip GENERATED**: test runs, files to send, old logs
and records, and what a crash left in the temporary folder. Never the app, its
dependencies, the settings or the music (the owner, the same day: *"i meant this to
be for generated files and logs, not the app, dependencies, or music files"*).

**It lists what it recognises, and nothing else.** Every rule below names a folder
or a file name we or cyanrip write. A file it does not know is not listed: the cost
of missing one is a file left behind, the cost of guessing is somebody's own file.
The one exception is anything else lying in our own output folder, which starts
unticked and says so.

**What it never offers,** whatever its age: the log in use, the small histories
beside it (drive speeds, setup runs, a run's section times, each drive's setup
record; the app reads them), anything that changed in the last hour, and the music
folder or any folder that holds it.

**Looked at twice.** :func:`clear` checks each item again just before it goes, since
the list may have been on screen for an hour, and looks afterwards whether it is
really gone, so the window says what happened and not what was asked.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import tempfile
import time
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import Final

from platterpus import paths
from platterpus.deps.install_footprint import LEGACY_APP_SLUG
from platterpus.deps.user_locations import would_take_music
from platterpus.rip_records_folder import RIP_RECORDS_DIR_NAME

log = logging.getLogger(__name__)

#: A file or folder that changed this recently may be in use: never offered.
IN_USE_S: Final[float] = 3600.0

#: One day, for the ages the window offers.
DAY_S: Final[float] = 86400.0


class Group(Enum):
    """What an old file is. The value is the heading the window shows."""

    TEST_RUNS = "Test runs already packed into a file to send"
    UNSENT_RUNS = "Test runs with no file to send"
    TO_SEND = "Files to send"
    LOGS = "Older logs and records"
    OLDER_VERSIONS = "Left by older versions"
    CYANRIP_TESTS = "Files of cyanrip's own tests"
    TEMPORARY = "Temporary files a crash left behind (deleted, not put in the Trash)"


@dataclass(frozen=True)
class OldFile:
    """One file or folder that can go, measured when the list was made."""

    path: Path
    group: Group
    size: int
    #: The newest change of anything in it, as ``time.time()`` counts.
    changed: float
    #: Whether its box starts ticked. Off where only the person can know.
    suggested: bool = True
    #: Why it starts unticked, in the window's words; "" when it does not.
    note: str = ""


@dataclass(frozen=True)
class Places:
    """The folders to look in. Built once, so a test can point all of them away."""

    output: Path
    home: Path
    downloads: Path
    data_home: Path
    temporary: Path
    #: The folder the settings keep the music in; None when they name none.
    music: Path | None

    @classmethod
    def current(cls, music: Path | None) -> Places:
        return cls(
            output=paths.OUTPUT_DIR,
            home=Path.home(),
            downloads=paths.DOWNLOADS_DIR,
            data_home=paths.OLD_LOG_DIR.parent,
            temporary=Path(tempfile.gettempdir()),
            music=music,
        )

    @property
    def logs(self) -> Path:
        return self.output / "logs"

    @property
    def tests(self) -> Path:
        return paths.tests_dir(self.output)

    @property
    def to_send(self) -> Path:
        return paths.send_dir(self.output)

    def old_folders(self) -> tuple[Path, ...]:
        """Folders only older versions wrote: removed once they are empty."""
        return (
            self.home / paths.OLD_RIG_DIR_NAME,
            self.data_home / paths.APP_NAME,
            self.data_home / LEGACY_APP_SLUG,
        )


# --- Names we know ----------------------------------------------------------

#: cyanrip's record of one pass (`cyanrip_backend.diagnostics_record_name`, and
#: `chase_record_keep`'s copies). The only name taken from the music folder, and
#: only at its top level: older versions left these there (`rip_records_folder`).
_RIP_RECORD: Final[re.Pattern[str]] = re.compile(
    r"cyanrip-diagnostics-\d{8}T\d{6}Z(?:-[a-z0-9-]+)?\.json"
)

#: A rotated log: ``log.txt.1``. Never ``log.txt``, which is being written.
_ROTATED_LOG: Final[re.Pattern[str]] = re.compile(r"log\.txt\.\d+")

#: The folder the drive-cache check works in (`cache_probe_folder`).
_CACHE_CHECK: Final[re.Pattern[str]] = re.compile(r"cacheprobe\w+")

#: What each `tempfile` call of ours is named after; see each module's prefix.
_TEMPORARY: Final[re.Pattern[str]] = re.compile(
    r"platterpus-(?:refix|verified-read|ctdb-cover|declarations|stop-track)-.+"
    r"|platterpus-excerpts"
)

#: The UTC stamp in a test folder's and a bundle's name, which is how the two are
#: matched: ``20261226t140500z``, whichever case it was written in.
_STAMP: Final[re.Pattern[str]] = re.compile(r"\d{8}t\d{6}z")

#: Where the cyanrip fork's tools wrote before both programs shared one folder. The
#: first two carry our name. The rest are plain words that could be anyone's, so
#: they start unticked.
_CYANRIP_HOME: Final[tuple[str, ...]] = ("platterpus-send", "platterpus-gather.sh")
#: Its rig check's folder until 2026-12-26, which it asked us to add (its round 47
#: lap 5 S15). The name is not ours, so it starts unticked too.
_CYANRIP_HOME_OLDER: Final[tuple[str, ...]] = ("cyanrip-rig-checks",)
_CYANRIP_DOWNLOADS: Final[tuple[str, ...]] = (
    "output-gather",
    "output-speed-states",
    "output-rig-check",
)

_NOTHING_TO_SEND: Final[str] = "never packed: the only copy"
_NOT_OURS: Final[str] = "check it first: Platterpus did not make it"
_MAYBE_YOURS: Final[str] = "check that it is not yours: the name is a plain one"


# --- Looking ----------------------------------------------------------------


class _Stopped(Exception):
    """The window was closed while the disc was being looked at."""


def _children(folder: Path) -> list[Path]:
    """What is directly in ``folder``, by name; nothing when it is not a folder.

    A ``folder`` that is itself a link is not followed: what it leads to may be
    anywhere. A name that starts with a dot is a program's own note to itself (the
    fork's gather script keeps one that says what it has sent), not a leftover.
    """
    try:
        if folder.is_symlink() or not folder.is_dir():
            return []
        return sorted(p for p in folder.iterdir() if not p.name.startswith("."))
    except OSError as exc:
        log.warning("clean-up: could not read %s: %s", folder, exc)
        return []


def measure(path: Path, stopped: Callable[[], bool]) -> tuple[int, float]:
    """``(bytes, newest change)`` of a file or a whole folder. Follows no link.

    Raises ``OSError`` when ``path`` itself cannot be read; a file inside it that
    cannot is skipped, since it was very likely just removed.
    """
    top = path.lstat()
    size, newest = top.st_size, top.st_mtime
    if path.is_symlink() or not path.is_dir():
        return size, newest
    size = 0  # a folder's own few bytes are noise beside what is in it
    for folder, _names, files in os.walk(path):
        for name in (*files, "."):
            if stopped():
                raise _Stopped
            try:
                found = os.lstat(os.path.join(folder, name))
            except OSError:
                continue
            newest = max(newest, found.st_mtime)
            if name != ".":
                size += found.st_size
    return size, newest


def _packed_stamps(places: Places) -> set[str]:
    """The stamps of every test run that has a file to send, here or in old folders."""
    old = places.old_folders()
    folders = [places.to_send, *(folder / paths.SEND_DIR_NAME for folder in old)]
    return {
        stamp.group()
        for folder in folders
        for child in _children(folder)
        if child.name.endswith(".tar.gz")
        and (stamp := _STAMP.search(child.name.lower())) is not None
    }


def _test_run(path: Path, packed: set[str]) -> tuple[Path, Group, str]:
    stamp = _STAMP.search(path.name.lower())
    if stamp is not None and stamp.group() in packed:
        return path, Group.TEST_RUNS, ""
    return path, Group.UNSENT_RUNS, _NOTHING_TO_SEND


def _candidates(places: Places) -> Iterator[tuple[Path, Group, str]]:
    """Everything recognised, as ``(path, group, why it starts unticked)``."""
    packed = _packed_stamps(places)
    known = {"bundles", "logs", "tests"}
    for run in (*_children(places.tests), *_children(places.logs / "uiscript")):
        if run.is_dir():
            yield _test_run(run, packed)
        else:  # a script somebody saved beside the runs, not a run
            yield run, Group.CYANRIP_TESTS, _NOT_OURS
    for made in _children(places.to_send):
        yield made, Group.TO_SEND, ""
    for item in _children(places.logs):
        if _ROTATED_LOG.fullmatch(item.name) or _CACHE_CHECK.fullmatch(item.name):
            yield item, Group.LOGS, ""
    for record in _children(places.logs / RIP_RECORDS_DIR_NAME):
        yield record, Group.LOGS, ""
    if places.music is not None:
        for item in _children(places.music):
            if _RIP_RECORD.fullmatch(item.name):
                yield item, Group.LOGS, ""
    # Older versions' folders, one row per thing in them, a test run told apart
    # from a packed one here too. One level deeper for the files to send, so that
    # one of them can be kept.
    for folder in places.old_folders():
        for item in _children(folder):
            if item.name == paths.SEND_DIR_NAME:
                for made in _children(item):
                    yield made, Group.OLDER_VERSIONS, ""
            elif item.name.startswith(("platterpustestsession", "rigsession")):
                yield _test_run(item, packed)
            else:
                yield item, Group.OLDER_VERSIONS, ""
    for item in _children(places.home):
        if item.name in _CYANRIP_HOME:
            yield item, Group.CYANRIP_TESTS, ""
        elif item.name in _CYANRIP_HOME_OLDER:
            yield item, Group.CYANRIP_TESTS, _NOT_OURS
        elif item.name.startswith(
            (f"{paths.APP_NAME}testsession", f"{paths.OLD_RIG_DIR_NAME}-")
        ):
            yield _test_run(item, packed)
    for item in _children(places.downloads):
        if item.name in _CYANRIP_DOWNLOADS:
            yield item, Group.CYANRIP_TESTS, _MAYBE_YOURS
    for item in _children(places.output):
        if item.name not in known:
            yield item, Group.CYANRIP_TESTS, _NOT_OURS
    for item in _children(places.temporary):
        if _TEMPORARY.fullmatch(item.name) and _is_mine(item):
            yield item, Group.TEMPORARY, ""


def _is_mine(path: Path) -> bool:
    """Whether this account made it: the temporary folder is everyone's."""
    try:
        return path.lstat().st_uid == os.getuid()
    except OSError:
        return False


def _is_music(path: Path, places: Places) -> bool:
    """Whether removing ``path`` could take music with it.

    cyanrip's own record, a file with exactly its name at the top of the music
    folder, is the one thing in there that is not.
    """
    if (
        path.parent == places.music
        and _RIP_RECORD.fullmatch(path.name) is not None
        and not path.is_dir()
    ):
        return False
    return would_take_music(path, places.music)


def scan(
    places: Places,
    now: float | None = None,
    stopped: Callable[[], bool] = lambda: False,
) -> tuple[OldFile, ...]:
    """Everything that could go, biggest first in each group. Reads only.

    Empty when ``stopped`` said to stop.
    """
    now = time.time() if now is None else now
    found: list[OldFile] = []
    try:
        for path, group, note in _candidates(places):
            if _is_music(path, places):
                log.info("clean-up: %s holds music or is in it; not listed", path)
                continue
            try:
                size, changed = measure(path, stopped)
            except OSError as exc:
                log.warning("clean-up: could not measure %s: %s", path, exc)
                continue
            if now - changed < IN_USE_S:
                continue
            found.append(OldFile(path, group, size, changed, not note, note))
    except _Stopped:
        return ()
    order = list(Group)
    found.sort(key=lambda f: (order.index(f.group), -f.size, str(f.path)))
    return tuple(found)


def older_than(files: Iterable[OldFile], days: float, now: float) -> list[OldFile]:
    """The files whose last change is at least ``days`` days ago. Pure."""
    return [f for f in files if now - f.changed >= days * DAY_S]


def size_text(count: int) -> str:
    """Bytes as a person reads them: ``"12 KB"``, ``"412 MB"``, ``"1.6 GB"``. Pure."""
    for unit, scale, form in (("GB", 1e9, ".1f"), ("MB", 1e6, ".0f")):
        if count >= scale:
            return f"{count / scale:{form}} {unit}"
    return f"{max(1, round(count / 1000)) if count > 0 else 0} KB"


# --- Clearing ---------------------------------------------------------------


@dataclass(frozen=True)
class ClearResult:
    """What :func:`clear` did, from looking afterwards."""

    gone: tuple[OldFile, ...] = ()
    #: What is still there, and why.
    left: tuple[tuple[OldFile, str], ...] = ()
    stopped: bool = False

    @property
    def freed(self) -> int:
        return sum(f.size for f in self.gone)


#: Puts one path in the desktop's Trash; True when it did.
Trash = Callable[[Path], bool]


def clear(
    files: Iterable[OldFile],
    places: Places,
    trash: Trash,
    progress: Callable[[OldFile], None] = lambda _file: None,
    stopped: Callable[[], bool] = lambda: False,
    now: Callable[[], float] = time.time,
) -> ClearResult:
    """Put each file in the Trash (a temporary one is deleted). Never raises.

    One that cannot be put in the Trash **stays**: deleting it instead would turn
    something that can be undone into something that cannot.
    """
    gone: list[OldFile] = []
    left: list[tuple[OldFile, str]] = []
    was_stopped = False
    for file in files:
        if stopped():
            was_stopped = True
            break
        progress(file)
        try:
            why = _clear_one(file, places, trash, stopped, now())
        except _Stopped:
            was_stopped = True
            break
        except OSError as exc:
            why = f"{exc.strerror or exc}"
        if why:
            log.warning("clean-up: %s stays: %s", file.path, why)
            left.append((file, why))
        else:
            log.info("clean-up: cleared %s (%s)", file.path, size_text(file.size))
            gone.append(file)
    for folder in places.old_folders():
        for empty in (folder / paths.SEND_DIR_NAME, folder):
            try:
                empty.rmdir()  # only an empty folder goes
            except OSError:
                pass
    return ClearResult(tuple(gone), tuple(left), was_stopped)


def _clear_one(
    file: OldFile,
    places: Places,
    trash: Trash,
    stopped: Callable[[], bool],
    now: float,
) -> str:
    """Clear one file; ``""``, or why it is still there."""
    if not os.path.lexists(file.path):
        return ""  # someone else cleared it: gone is what was wanted
    if _is_music(file.path, places):
        return "your music is in it"
    _size, changed = measure(file.path, stopped)
    if now - changed < IN_USE_S:
        return "it changed in the last hour, so it may be in use"
    if file.group is Group.TEMPORARY:
        if file.path.is_dir() and not file.path.is_symlink():
            shutil.rmtree(file.path)
        else:
            file.path.unlink()
    elif not trash(file.path):
        return "it could not be put in the Trash"
    return "it is still there" if os.path.lexists(file.path) else ""


def summary(done: ClearResult) -> str:
    """The window's last line. Pure."""
    count = len(done.gone)
    trashed = sum(1 for f in done.gone if f.group is not Group.TEMPORARY)
    what = "1 item" if count == 1 else f"{count} items"
    if done.stopped:
        text = f"⚠ Stopped. {what} cleared before that, {size_text(done.freed)}."
    elif not count and not done.left:
        return "ⓘ Nothing was cleared."
    else:
        text = f"{'⚠' if done.left else '✓'} Cleared {what}, {size_text(done.freed)}."
    if trashed:
        text += f" {'It is' if count == 1 else 'They are'} in the Trash: empty it to free the space."
    if done.left:
        some = "1 item is" if len(done.left) == 1 else f"{len(done.left)} items are"
        text += f" {some} still there; the list says why."
    return text
