"""How far a post-rip job has got, counted where the work happens (TASKS R263).

**Why.** After a rip, the CTDB check, the FLAC check and the format copy each
run on a daemon thread for a minute or more, and none of them said how long was
left. The owner's design asks for a time-left line at every progress bar, in one
form, "where there is a basis (bytes or tracks done over elapsed)", and "Time
left: not known yet" where there is not.

**The basis.** Each of these jobs already takes an injectable per-file callable
(the CTDB check's ``decoder``, the FLAC check's and the format copy's
``runner``), called once per track. :meth:`WorkCounter.counting` wraps that
callable, so the count is of files the job really finished, taken at the point
the job does the work, never a guess from outside it. The clock starts at the
first call, so time spent waiting for an earlier step is not counted as this
job's pace. Time left is then :func:`time_left.from_progress`: files done over
time gone.

A job with no per-file step (the CTDB repair, the disc image, written in one
ffmpeg run) has no basis, and its counter says so with a reason.

Thread-safe: a daemon thread counts, the GUI thread reads, under one lock. No Qt.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import TypeVar

from platterpus.time_left import TimeLeft, from_progress

_In = TypeVar("_In")
_Out = TypeVar("_Out")


class WorkCounter:
    """One post-rip job's progress: files done of how many, since when.

    ``what`` names the job as the person reads it ("CTDB check"); ``unit`` is
    what it counts ("track"). ``no_basis`` is set for a job that cannot be
    counted, and is the reason its line gives.
    """

    def __init__(
        self,
        what: str,
        unit: str = "track",
        *,
        total: int | None = None,
        no_basis: str = "",
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.what: str = what
        self._unit: str = unit
        self._total: int | None = total
        self._no_basis: str = no_basis
        self._clock: Callable[[], float] = clock
        self._lock: threading.Lock = threading.Lock()
        self._done: int = 0
        self._started: float | None = None

    def set_total(self, total: int) -> None:
        """How many items the job has, once the worker knows (any thread)."""
        with self._lock:
            self._total = total

    def counting(self, call: Callable[[_In], _Out]) -> Callable[[_In], _Out]:
        """``call``, counting each time it returns: one item finished.

        The clock starts at the first call. Exceptions pass through uncounted:
        an item that failed to run did not finish.
        """

        def counted(arg: _In) -> _Out:
            with self._lock:
                if self._started is None:
                    self._started = self._clock()
            result = call(arg)
            with self._lock:
                self._done += 1
            return result

        return counted

    def time_left(self) -> TimeLeft:
        """The job's time left, or why it has none. Never raises."""
        with self._lock:
            done, total, started = self._done, self._total, self._started
        if self._no_basis:
            return TimeLeft.unknown(self._no_basis)
        if started is None:
            return TimeLeft.unknown("not started yet")
        if not total:
            return TimeLeft.unknown(f"the number of {self._unit}s is not known")
        return from_progress(
            min(done, total), total, self._clock() - started, unit=self._unit
        )
