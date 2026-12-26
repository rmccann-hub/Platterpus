# SPDX-License-Identifier: GPL-3.0-only
"""A run notices that its folder has left its place, says so, and goes on (R436).

**Why it exists** (the owner's Full acceptance run of 2026-12-25). Its session
folder left its place between two steps' reads, in the middle of a rip, and
nothing noticed. Ten later steps failed on *no such file or directory*, five of
them with no hint that a folder was the reason; and at the end, five hours on,
``report.json`` and ``transcript.txt`` were not written, because nothing ever
made their folder again. The bundle of an eighteen-hour run had no transcript.

**What happens now.** Every few seconds, and before anything is written, the
runner asks whether its folders are where they were (``folder_watch``). One that
has left is made again at once, so every later step writes as before; the test
window and the transcript say what happened, and where the old folder is; and
the file to send takes what is in the old one too (``folder_moves``).

**The run is not stopped.** Its later steps measure the drive, not the folder,
and an unattended run ended over this would lose hours to save files that a
moved folder still has.

**What it does to the verdict.** Moved, nothing is lost: the row is information.
Deleted, or gone nobody knows where, the run's earlier evidence is lost, and a
run missing evidence must not read as a clean one: the row is an ERROR.

Runs on the GUI thread, from the runner's tick: one ``stat`` a folder on the disk
the app's own log is written to from the same thread. The rips folder is watched
only in a session, whose folder is ours and local; a script's rips folder is the
user's own, may be a network share, and is not asked about here.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Final

from platterpus.folder_watch import FolderFate, FolderWatch
from platterpus.uiscript.folder_moves import EVIDENCE, RIPS, FolderMove
from platterpus.uiscript.report import Outcome, RunReport, StepRecord

if TYPE_CHECKING:
    from PySide6.QtCore import SignalInstance

    from platterpus.uiscript.script import Step

log = logging.getLogger(__name__)

#: How often the run asks. The gap is how long a step can write into nothing, and
#: every write asks again first, so it need only be short against a step.
LOOK_EVERY_S: Final[float] = 5.0


@dataclass
class _RunFolders:
    """The folders one run watches, and the ones that have left."""

    watched: dict[str, FolderWatch] = field(default_factory=dict)
    #: Each folder that left, still held, so that where it is can be asked again
    #: at the end: somebody may move it twice, or empty the Trash.
    departed: list[tuple[FolderWatch, FolderMove]] = field(default_factory=list)
    next_look: float = 0.0

    def close(self) -> None:
        """Let go of every folder."""
        for watch in self.watched.values():
            watch.close()
        for watch, _move in self.departed:
            watch.close()
        self.watched.clear()
        self.departed.clear()


class RunFolderWatchMixin:
    """The look, the new folder and the words. Asked by the tick and by writers."""

    if TYPE_CHECKING:
        _report: RunReport
        _steps: list[Step]
        _index: int
        announced: SignalInstance
        step_recorded: SignalInstance

    #: The session's own run folder and rips folder (`contain_in`), or None: a
    #: script's rips folder is the user's own and is not watched.
    _contained_dir: Path | None = None
    _contained_rips: Path | None = None
    _run_folders: _RunFolders | None = None

    def _reset_run_folders(self) -> None:
        """A run starts: a session's two folders are there already, so watch them.
        A script's own run folder is watched once it is made."""
        if self._run_folders is not None:
            self._run_folders.close()
        self._run_folders = _RunFolders()
        for what, folder in (
            (EVIDENCE, self._contained_dir),
            (RIPS, self._contained_rips),
        ):
            if folder is not None:
                self._watch_run_folder(what, folder)

    def _watch_run_folder(self, what: str, folder: Path) -> None:
        """Take hold of ``folder``, if it is there and not held already."""
        if self._run_folders is None:
            self._run_folders = _RunFolders()
        held = self._run_folders.watched.get(what)
        if held is not None and held.path == folder:
            return  # holding a second one would lose the first one's answer
        watch = FolderWatch(folder)
        if watch.holding:
            self._run_folders.watched[what] = watch

    def _look_at_run_folders(self, *, now: bool = False) -> None:
        """Ask about each folder, when it is time or when ``now``. Never raises.

        The tick would record a fault here and ask again on the next one, for
        ever; a check that is broken must cost the run nothing.
        """
        folders = self._run_folders
        if folders is None:
            return
        clock = time.monotonic()
        if not now and clock < folders.next_look:
            return
        folders.next_look = clock + LOOK_EVERY_S
        try:
            left = [
                (what, watch, fate)
                for what, watch in list(folders.watched.items())
                if (fate := watch.fate()).left
            ]
            if left:
                self._run_folders_left(folders, left)
        except Exception:  # noqa: BLE001 — a broken check goes on, never stops a run
            log.exception("the check on this run's folders failed; the run goes on")

    def _run_folders_left(
        self, folders: _RunFolders, left: list[tuple[str, FolderWatch, FolderFate]]
    ) -> None:
        """Make each folder again, keep hold of the old one, and say so once."""
        noticed = datetime.now(UTC).isoformat(timespec="seconds")
        moves: list[FolderMove] = []
        for what, watch, fate in left:
            move = FolderMove(
                what=what,
                path=str(watch.path),
                state=fate.state,
                where=str(fate.where or ""),
                noticed_at=noticed,
            )
            moves.append(move)
            del folders.watched[what]
            folders.departed.append((watch, move))
            try:
                watch.path.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                # The next writer says it in its own step; this names the cause.
                log.error("cannot make %s again: %r", watch.path, exc)
            else:
                self._watch_run_folder(what, watch.path)
        self._report.folder_moves.extend(moves)
        said = "; ".join(move.sentence() for move in moves)
        log.error("ui script: %s", said)
        self._note_run_folders(said, lost=any(move.lost for move in moves))
        self.announced.emit(f"⚠ {said[:1].upper()}{said[1:]}.")

    def _note_run_folders(self, said: str, *, lost: bool) -> None:
        """A row in the transcript, beside the step that was running."""
        if not self._steps:
            return
        step = self._steps[min(max(self._index - 1, 0), len(self._steps) - 1)]
        # Appended rather than recorded through `_record`: it is a fact about the
        # run, not a second verdict on this step (as `drive_gone_stop` does).
        record = StepRecord(
            step.line_no, step.source, Outcome.ERROR if lost else Outcome.INFO, said
        )
        record.ended_at = datetime.now(UTC).isoformat(timespec="seconds")
        self._report.steps.append(record)
        self.step_recorded.emit(record)

    def _settle_run_folders(self) -> None:
        """The run is over: where is each departed folder NOW? Then let go.

        Asked again because the answer is what the bundle packs from, hours after
        the move was noticed. Never raises.
        """
        folders = self._run_folders
        if folders is None:
            return
        self._look_at_run_folders(now=True)
        for watch, move in folders.departed:
            was_lost = move.lost
            fate = watch.whereabouts()
            move.state, move.where = fate.state, str(fate.where or "")
            if move.lost and not was_lost:
                log.error("ui script: %s", move.sentence())
                self._note_run_folders(move.sentence(), lost=True)
        folders.close()
        self._run_folders = None


__all__ = ["EVIDENCE", "LOOK_EVERY_S", "RIPS", "RunFolderWatchMixin"]
