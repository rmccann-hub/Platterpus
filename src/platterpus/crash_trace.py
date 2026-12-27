# SPDX-License-Identifier: GPL-3.0-only
"""Record the ends of a run that no code of ours is there to see.

`app._install_excepthook` logs an error raised in Python. Four things never reach it,
and until TASKS R462 each left nothing at all:

* **a crash inside a library** (bad memory access, or Qt stopping the program, as it
  does when a running thread's object is destroyed): the process is gone at once;
* **a window that stops answering**: the main thread is stuck, so none of its code runs;
* **a stop from outside**: killed, out of memory, power lost, or closed by force;
* **an error in a place Python cannot raise from**, such as an object's clean-up.

**How.** Each run keeps one small file open in `paths.STATE_DIR` for as long as it
lives, and `faulthandler` (part of Python) writes every thread's position into it at
the moment of a crash, or when the window has given no sign of life (:func:`beat`) for
`FREEZE_S`. A run that closes writes a last line. The next start reads what earlier
runs left, puts it in the logs and in Copy diagnostics, and removes the file.

The file must stay open for the whole run. `faulthandler` writes to its number, and a
closed file's number goes to the next file opened, so the trace would land in that.
"""

from __future__ import annotations

import atexit
import faulthandler
import fcntl
import logging
import os
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from typing import Final, TextIO

from platterpus import diagnostics, paths

log = logging.getLogger(__name__)

_PATTERN: Final[str] = "run-*.txt"
_ENDED: Final[str] = "ended "
#: How `faulthandler` begins a crash and a freeze.
_CRASH_LINE: Final[str] = "Fatal Python error"
_FREEZE_LINE: Final[str] = "Timeout ("

#: How long the window may give no sign of life before what it is doing is recorded.
#: Well past any wait we accept on its thread, so an entry is a fault of ours.
FREEZE_S: Final[float] = 20.0
#: How often it gives one.
BEAT_S: Final[float] = 5.0
#: No more freezes are recorded in one run once its file is this long.
_ENOUGH: Final[int] = 65_536
#: A trace is a few kB for each thread; this is a bound on a file gone wrong.
_MOST_READ: Final[int] = 262_144


class Ending(Enum):
    """How an earlier run ended, as far as its file tells."""

    CRASHED = "crashed"
    FROZE = "froze"
    STOPPED = "stopped from outside"
    CLOSED = "closed"


@dataclass(frozen=True)
class EarlierRun:
    """What one earlier run's file says about how it ended."""

    #: Its first line: the version, the process and when it started.
    started: str
    #: Everything a crash or a freeze wrote, or ``""``.
    trace: str
    #: Whether it wrote its last line.
    closed: bool

    @property
    def ending(self) -> Ending:
        """What to call it. A crash after a freeze is a crash."""
        starts = [line for line in self.trace.splitlines() if line]
        if any(line.startswith(_FREEZE_LINE) for line in starts) and not any(
            line.startswith(_CRASH_LINE) for line in starts
        ):
            return Ending.FROZE
        if self.trace:
            return Ending.CRASHED
        return Ending.CLOSED if self.closed else Ending.STOPPED


def read_run(text: str) -> EarlierRun:
    """An earlier run's file, taken apart. Never raises.

    What follows the last line counts as a trace too: a crash while Python and Qt
    shut down comes after it.
    """
    lines = text.splitlines()
    started = lines[0].strip() if lines else ""
    rest = lines[1:]
    closed = any(line.startswith(_ENDED) for line in rest)
    trace = "\n".join(line for line in rest if not line.startswith(_ENDED)).strip()
    return EarlierRun(started or "(it left no first line)", trace, closed)


class _ThisRun:
    """The running process's own file. One for each process, in :data:`_this_run`."""

    def __init__(self, folder: Path, what: str) -> None:
        now = datetime.now(UTC)
        name = f"run-{now:%Y%m%dT%H%M%SZ}-{os.getpid()}.txt"
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        # Under another name until it is locked and has its first line, so another
        # Platterpus that starts now cannot take it for one that was left behind.
        early = folder / f"{name}.new"
        self.file: TextIO = early.open("w", encoding="utf-8")
        self.ended: bool = False
        #: Whether `faulthandler` is ours to use in this process.
        self.traces: bool = False
        fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.write(f"{what}, process {os.getpid()}, started {now:%Y-%m-%dT%H:%M:%SZ}")
        os.replace(early, folder / name)

    def write(self, line: str) -> None:
        self.file.write(line + "\n")
        self.file.flush()


_this_run: _ThisRun | None = None


def watch(what: str, folder: Path | None = None) -> None:
    """Start this run's file and report what earlier runs left. Never raises.

    Call it once logging is up. A second call in one process does nothing.
    """
    global _this_run
    if _this_run is not None:
        return
    folder = paths.STATE_DIR if folder is None else folder
    try:
        report_earlier_runs(folder)
        _this_run = _ThisRun(folder, what)
        # One already on is somebody's own choice (`python -X faulthandler`, or a
        # test run), and its trace goes where they asked for it.
        if not faulthandler.is_enabled():
            faulthandler.enable(file=_this_run.file)
            _this_run.traces = True
    except (OSError, ValueError) as exc:
        log.warning("a crash of this run would leave no trace in %s: %s", folder, exc)
        return
    atexit.register(end)
    sys.unraisablehook = _log_unraisable


def note(line: str) -> None:
    """Add a line to this run's file, for something the crash itself will not say."""
    if _this_run is None:
        return
    try:
        _this_run.write(line)
    except (OSError, ValueError):
        pass  # the crash goes on whatever we do here


def beat() -> None:
    """The window's sign of life, from a timer on its own thread (`app.main`).

    Each one starts the countdown again. When none comes for `FREEZE_S`, a thread of
    `faulthandler`'s own, which needs nothing from the stuck one, writes down where
    every thread is. The window may go on afterwards, and so does the watch.
    """
    if _this_run is None or not _this_run.traces or _this_run.ended:
        return
    faulthandler.cancel_dump_traceback_later()
    if os.fstat(_this_run.file.fileno()).st_size < _ENOUGH:
        faulthandler.dump_traceback_later(FREEZE_S, file=_this_run.file)


def end() -> None:
    """Say that this run closed by itself. Safe to call twice.

    The file stays, and stays open: a crash later in the shutdown still lands in it.
    """
    if _this_run is None or _this_run.ended:
        return
    _this_run.ended = True
    if _this_run.traces:
        faulthandler.cancel_dump_traceback_later()
    note(f"{_ENDED}{datetime.now(UTC):%Y-%m-%dT%H:%M:%SZ}")


def report_earlier_runs(folder: Path) -> list[EarlierRun]:
    """Log what each run that is over left in ``folder``, and remove its file."""
    found: list[EarlierRun] = []
    for path in sorted(folder.glob(_PATTERN)):
        try:
            with path.open("r+", encoding="utf-8", errors="replace") as handle:
                # A run still going holds the lock. It is let go however a process
                # ends, which a process number in a file cannot promise.
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                if os.fstat(handle.fileno()).st_nlink == 0:
                    continue  # another Platterpus reported it a moment ago
                run = read_run(handle.read(_MOST_READ))
                _report(run)
                found.append(run)
                path.unlink()
        except BlockingIOError:
            continue
        except OSError as exc:
            log.warning("could not read what an earlier run left in %s: %s", path, exc)
    return found


def _report(run: EarlierRun) -> None:
    """Put how ``run`` ended in the logs and in Copy diagnostics, unless it closed.

    Through `diagnostics`, which writes to both: a person starts the app again after a
    crash and then reports it, and Copy diagnostics knows only this session.
    """
    ending = run.ending
    where = "an earlier run"
    if ending is Ending.CRASHED:
        when = "while it was closing" if run.closed else "and stopped at once"
        diagnostics.error(
            "internal.earlier_run_crashed",
            f"an earlier run crashed inside a library {when}: {run.started}",
            detail=run.trace,
            where=where,
        )
    elif ending is Ending.FROZE:
        then = "then went on" if run.closed else "the run ended without closing"
        diagnostics.error(
            "internal.earlier_run_froze",
            f"the window of an earlier run did not answer for {FREEZE_S:g} seconds or "
            f"more, and {then}: {run.started}",
            detail=run.trace,
            where=where,
        )
    elif ending is Ending.STOPPED:
        diagnostics.warning(
            "internal.earlier_run_stopped",
            "an earlier run ended without closing: it was stopped from outside "
            "(closed by force, killed, out of memory, or the power went): "
            f"{run.started}",
            where=where,
        )


def _log_unraisable(args: sys.UnraisableHookArgs) -> None:
    """Log an error Python could not raise. Its default prints it to a terminal that
    an app started from the menu does not have.

    The object is named by type alone: it may be half destroyed, and its own
    ``repr()`` could fail or bring it back.
    """
    if args.exc_value is None:
        return
    log.error(
        "%s (in a %s)",
        args.err_msg or "error in a place Python cannot raise from",
        type(args.object).__name__,
        exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
    )
