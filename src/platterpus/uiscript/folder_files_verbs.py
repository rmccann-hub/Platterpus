# SPDX-License-Identifier: GPL-3.0-only
"""``record-folder-files`` and ``compare-folder-files``: a folder judged by its files (O).

**Why** (the fork's round 45 lap 1 S28, their O; our lap 2 S24). cyanrip
refuses a rip that would overwrite a file already there (exit 64, *"… already
exists and this rip would overwrite it …"*), and replaces such files only
under ``--overwrite-existing``. The Full acceptance run's H3 rips one track
three times into one folder: the second must write NOTHING, the third must
REPLACE what is there. The fork asked for each to be **checked by the files'
own hashes, not by the log**: a log can say "refused" while a file changed, and
the log is itself one of the files.

* ``record-folder-files <label> <folder>`` keeps every file under ``<folder>``
  (relative to the rips folder, where the ``cyanrip`` verb runs): its SHA-256,
  its size and its modification time.
* ``compare-folder-files <before> <after> <same|replaced>`` compares two of them.
  ``same``: no file added, removed, changed or rewritten. ``replaced``: every
  file of ``<before>`` is still there and was written again (new content, or
  the same content with a new modification time: a bit-perfect re-rip writes
  the same audio bytes, and that is the right answer, said). Anything else is a
  FAIL, naming the files. A ``<before>`` with no file in it is an ERROR: a
  check that passes on an empty folder checks nothing.

**Never on the GUI thread.** Hashing a FLAC is reading it whole, so the snapshot
is taken on a daemon thread through ``DriveStateVerbsMixin._off_thread``.
Comparing two snapshots is a few dictionary reads and runs on the GUI thread.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final

from platterpus.uiscript.report import Outcome

if TYPE_CHECKING:
    from PySide6.QtWidgets import QWidget

    from platterpus.uiscript.script import Step

log = logging.getLogger(__name__)

#: The two comparisons a script may ask for.
SAME: Final[str] = "same"
REPLACED: Final[str] = "replaced"
MODES: Final[frozenset[str]] = frozenset({SAME, REPLACED})

#: How long a snapshot may take: one album folder of a few tracks.
SNAPSHOT_BOUND_S: Final[float] = 300.0
#: The most files one snapshot keeps; past it the folder is not the one meant.
MAX_FILES: Final[int] = 2000
#: How many names a detail lists per kind, before "and N more".
_NAMES_SHOWN: Final[int] = 6
_CHUNK: Final[int] = 1 << 20


@dataclass(frozen=True)
class FileState:
    """One file as the snapshot found it."""

    sha256: str
    size: int
    mtime_ns: int


Snapshot = dict[str, FileState]


def take_snapshot(folder: Path) -> tuple[Snapshot | None, str]:
    """``(snapshot, "")`` or ``(None, why not)``; on the helper thread, no Qt."""
    if not folder.is_dir():
        return None, f"{folder} is not a folder"
    out: Snapshot = {}
    try:
        for path in sorted(folder.rglob("*")):
            if not path.is_file():
                continue
            if len(out) >= MAX_FILES:
                return None, f"{folder} holds more than {MAX_FILES} files"
            digest = hashlib.sha256()
            with path.open("rb") as handle:
                while chunk := handle.read(_CHUNK):
                    digest.update(chunk)
            stat = path.stat()
            name = path.relative_to(folder).as_posix()
            out[name] = FileState(digest.hexdigest(), stat.st_size, stat.st_mtime_ns)
    except OSError as exc:
        return None, f"{folder} could not be read: {exc}"
    return out, ""


def _names(kind: str, names: list[str]) -> str:
    """``"kind: a, b"`` with at most :data:`_NAMES_SHOWN` names, or ``""``."""
    if not names:
        return ""
    shown = ", ".join(names[:_NAMES_SHOWN])
    more = len(names) - _NAMES_SHOWN
    return f"; {kind}: {shown}" + (f" and {more} more" if more > 0 else "")


def compare(
    before: Mapping[str, FileState], after: Mapping[str, FileState], mode: str
) -> tuple[Outcome, str]:
    """``compare-folder-files``' outcome for two snapshots. Pure."""
    if mode not in MODES:
        return Outcome.ERROR, f"{mode!r} is not one of {sorted(MODES)}"
    if not before:
        return Outcome.ERROR, (
            "the first snapshot holds no file, so there is nothing to compare: a "
            "folder that was never written cannot show a refusal or a replacement"
        )
    added = sorted(after.keys() - before.keys())
    removed = sorted(before.keys() - after.keys())
    common = sorted(before.keys() & after.keys())
    changed = [n for n in common if before[n].sha256 != after[n].sha256]
    rewritten = [
        n
        for n in common
        if before[n].sha256 == after[n].sha256
        and before[n].mtime_ns != after[n].mtime_ns
    ]
    untouched = [n for n in common if before[n] == after[n]]
    detail = (
        f"{len(before)} file(s) before, {len(after)} after: {len(changed)} with new "
        f"content, {len(rewritten)} written again with the same content, "
        f"{len(untouched)} untouched, {len(added)} added, {len(removed)} removed"
        + _names("new content", changed)
        + _names("same content written again", rewritten)
        + _names("untouched", untouched if mode == REPLACED else [])
        + _names("added", added)
        + _names("removed", removed)
    )
    if mode == SAME:
        moved = added or removed or changed or rewritten
        return (Outcome.FAIL if moved else Outcome.PASS), (
            ("something was written: " if moved else "nothing was written: ") + detail
        )
    ok = not removed and not untouched
    return (Outcome.PASS if ok else Outcome.FAIL), (
        ("every file was written again: " if ok else "not every file was replaced: ")
        + detail
    )


def folder_under(root: Path, name: str) -> tuple[Path | None, str]:
    """``root / name`` when ``name`` is a plain relative path inside ``root``. Pure."""
    candidate = Path(name)
    if not name or candidate.is_absolute() or ".." in candidate.parts:
        return None, (
            f"{name!r} is not a folder name inside the rips folder: give the `-D` "
            "name the `cyanrip` step used, with no `..` and no leading `/`"
        )
    return root / candidate, ""


class FolderFilesVerbsMixin:
    """``record-folder-files <label> <folder>`` and ``compare-folder-files``."""

    if TYPE_CHECKING:
        _window: QWidget
        _folder_snapshots: dict[str, Snapshot]

        def _record(
            self,
            step: Step,
            outcome: Outcome,
            detail: str = "",
            *,
            elapsed: float = 0.0,
            artifact: str = "",
        ) -> None: ...

        def _off_thread(
            self,
            step: Step,
            name: str,
            work: Callable[[], object],
            land: Callable[[object], tuple[Outcome, str]],
            bound_s: float,
        ) -> None: ...

    def _do_record_folder_files(self, step: Step) -> None:
        from platterpus.uiscript.runner import _ripper_workdir

        label, name = step.args[0], step.args[1]
        root, why = _ripper_workdir(self._window)
        if root is None:
            self._record(step, Outcome.ERROR, f"the rips folder is not known: {why}")
            return
        folder, why = folder_under(root, name)
        if folder is None:
            self._record(step, Outcome.ERROR, why)
            return
        if not hasattr(self, "_folder_snapshots"):
            self._folder_snapshots = {}
        store = self._folder_snapshots

        def land(found: object) -> tuple[Outcome, str]:  # on the GUI thread
            snapshot, problem = found if isinstance(found, tuple) else (None, "")
            if not isinstance(snapshot, dict):
                return Outcome.ERROR, f"{label}: {problem or 'no snapshot was taken'}"
            store[label] = snapshot
            size = sum(state.size for state in snapshot.values())
            return Outcome.INFO, (
                f"{label}: {len(snapshot)} file(s), {size} bytes, in {name}"
                + _names("files", sorted(snapshot))
            )

        target = folder
        self._off_thread(
            step,
            "record-folder-files",
            lambda: take_snapshot(target),
            land,
            SNAPSHOT_BOUND_S,
        )

    def _do_compare_folder_files(self, step: Step) -> None:
        before_label, after_label, mode = step.args[0], step.args[1], step.args[2]
        store = getattr(self, "_folder_snapshots", {})
        missing = [x for x in (before_label, after_label) if x not in store]
        if missing:
            self._record(
                step,
                Outcome.ERROR,
                f"no `record-folder-files` snapshot named {', '.join(missing)} in this "
                "run, so there is nothing to compare",
            )
            return
        outcome, detail = compare(store[before_label], store[after_label], mode)
        self._record(step, outcome, f"{before_label} to {after_label}: {detail}")
