# SPDX-License-Identifier: GPL-3.0-only
"""Run one step per file, a few files at a time, with the results in file order.

**Why** (TASKS R469, 2026-12-28). A rip's copies in another format were made one
after another, and each MP3's loudness measured one after another. ``ffmpeg``'s
MP3 encoder and its loudness filter each keep one processor core busy, so on a
machine with several the rest stood idle: twelve made-up tracks of four minutes
took 74.2 s as MP3 one at a time, and 35.6 s three at a time on four cores.

**Why threads of our own and not** ``concurrent.futures``. Its pool threads are
not daemon threads, and Python waits for them, and for every file still queued,
when the program exits (:func:`threading._register_atexit`). The copies run on a
daemon thread so that closing the window never waits for them; a pool inside it
would have taken that away. These threads are daemons, so the program closes as
it did: a copy in progress is a hidden temporary file, never a half-made one.

**The files' order is kept where it shows.** Results come back in the order of
the files, whichever finished first, so a report or a log reads the same as when
the work was done one file at a time.
"""

from __future__ import annotations

import logging
import os
import threading
from collections.abc import Callable, Sequence
from typing import Final

log = logging.getLogger(__name__)

#: The most files worked on at one time. Four already takes most of the wait
#: away, and each one is an ``ffmpeg`` reading and writing the same disk.
MOST_AT_ONCE: Final[int] = 4


def files_at_once() -> int:
    """How many files to work on together here: one core is left for the window.

    Counts the processors this program may use, which a container or ``taskset``
    can make fewer than the machine has. Always at least one, at most
    :data:`MOST_AT_ONCE`.
    """
    try:
        usable = len(os.sched_getaffinity(0))
    except (AttributeError, OSError):  # not Linux, or the kernel would not say
        usable = os.cpu_count() or 1
    return max(1, min(MOST_AT_ONCE, usable - 1))


def run_at_once[In, Out](
    work: Callable[[In], Out],
    items: Sequence[In],
    *,
    limit: int | None = None,
    stop_after: Callable[[Out], bool] | None = None,
) -> list[Out | None]:
    """``work(item)`` for each item, at most ``limit`` at a time; results in order.

    ``limit`` defaults to :func:`files_at_once`. When ``stop_after`` says yes to a
    result, no further item starts; those already started finish. An item that
    never started is ``None`` in the list, so a caller cannot take it for done.

    An exception from ``work`` also stops new items, and the first one (in item
    order) is raised here once every started item has ended, as a plain loop
    would have raised it.
    """
    results: list[Out | None] = [None] * len(items)
    errors: list[tuple[int, BaseException]] = []
    lock = threading.Lock()
    waiting = iter(range(len(items)))
    stopped = threading.Event()

    def take() -> int | None:
        with lock:
            return None if stopped.is_set() else next(waiting, None)

    def loop() -> None:
        while (index := take()) is not None:
            try:
                result = work(items[index])
            except BaseException as exc:  # noqa: BLE001 — raised again by the caller's thread
                with lock:
                    errors.append((index, exc))
                stopped.set()
                return
            results[index] = result
            if stop_after is not None and stop_after(result):
                stopped.set()

    # This thread works too, so one file at a time needs no other thread, and a
    # system that will give us no more threads still gets every file done.
    count = min(len(items), max(1, files_at_once() if limit is None else limit))
    helpers: list[threading.Thread] = []
    for number in range(1, count):
        helper = threading.Thread(
            target=loop, name=f"platterpus-file-{number}", daemon=True
        )
        try:
            helper.start()
        except RuntimeError:  # "can't start new thread"
            log.warning("no thread for a file at once; going on with %d", number)
            break
        helpers.append(helper)
    loop()
    for helper in helpers:
        helper.join()
    if errors:
        raise min(errors, key=lambda pair: pair[0])[1]
    return results


__all__ = ["MOST_AT_ONCE", "files_at_once", "run_at_once"]
