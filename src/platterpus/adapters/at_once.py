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

**One allowance for the whole program** (TASKS R512). After a rip, several steps
that work this way run beside each other (the FLAC check, the CTDB check). Each
taking its own few threads would fill every core twice over and make the computer
crawl. So the helping threads share one allowance (:data:`TURNS`): each step always
has the thread it was started on, and the helpers take turns, a file each, so a
step that is alone gets them all and one that ends hands them on.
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


class HelperTurns:
    """How many helping threads may be at work at one moment, in the whole program.

    One fewer than :func:`files_at_once`, because the thread that asked works too.
    ``changed`` guards the count and, for every user, the list its helpers take
    from, so "is there work?" and "is it my turn?" are asked in one breath and no
    thread sleeps through the answer changing. It is held only for that question,
    never while a file is worked on.
    """

    def __init__(self) -> None:
        self.changed: threading.Condition = threading.Condition()
        self._working: int = 0

    def next_item(
        self, take: Callable[[], int | None], over: Callable[[], bool]
    ) -> int | None:
        """Wait for a turn and an item; the item's number, or None when it is over.

        ``take`` gives the next item's number and marks it as begun, or None when
        there is none just now. ``over`` says that there never will be. Both are
        asked with ``changed`` held. Pair it with :meth:`give_back`.
        """
        with self.changed:
            while not over():
                if self._working < files_at_once() - 1:
                    index = take()
                    if index is not None:
                        self._working += 1
                        return index
                self.changed.wait()
        return None

    def give_back(self) -> None:
        """This helper's file is done: the turn is anybody's."""
        with self.changed:
            self._working -= 1
            self.changed.notify_all()


#: The one allowance (see the module docstring).
TURNS: Final[HelperTurns] = HelperTurns()


def start_helpers(count: int, loop: Callable[[], None]) -> list[threading.Thread]:
    """``count`` daemon threads running ``loop``, or as many as the system gives."""
    helpers: list[threading.Thread] = []
    for number in range(1, count + 1):
        helper = threading.Thread(
            target=loop, name=f"platterpus-file-{number}", daemon=True
        )
        try:
            helper.start()
        except RuntimeError:  # "can't start new thread"
            log.warning("no thread for a file at once; going on with %d", number)
            break
        helpers.append(helper)
    return helpers


def run_at_once[In, Out](
    work: Callable[[In], Out],
    items: Sequence[In],
    *,
    limit: int | None = None,
    stop_after: Callable[[Out], bool] | None = None,
) -> list[Out | None]:
    """``work(item)`` for each item, a few at a time; the results in item order.

    A few is :func:`files_at_once`, helpers shared with whatever else works this
    way just then (:data:`TURNS`). ``limit`` instead gives this one call that many
    threads of its own. When ``stop_after`` says yes to a
    result, no further item starts; those already started finish. An item that
    never started is ``None`` in the list, so a caller cannot take it for done.
    Items start in order, so every item before one that started has started too.

    An exception from ``work`` also stops new items, and the first one (in item
    order) is raised here once every started item has ended, as a plain loop
    would have raised it.
    """
    results: list[Out | None] = [None] * len(items)
    errors: list[tuple[int, BaseException]] = []
    waiting = 0  # the first item nobody has begun
    stopped = False

    # Asked with `TURNS.changed` held, as are the two names above.
    def over() -> bool:
        return stopped or waiting >= len(items)

    def take() -> int | None:
        nonlocal waiting
        if over():
            return None
        waiting += 1
        if over():
            TURNS.changed.notify_all()  # no more: the helpers waiting may go
        return waiting - 1

    def take_now() -> int | None:
        with TURNS.changed:
            return take()

    def do(index: int) -> None:
        nonlocal stopped
        stop = False
        try:
            result = work(items[index])
            results[index] = result
            stop = stop_after is not None and stop_after(result)
        except BaseException as exc:  # noqa: BLE001 — raised again by the caller's thread
            errors.append((index, exc))
            stop = True
        if stop:
            with TURNS.changed:
                stopped = True
                TURNS.changed.notify_all()

    def loop() -> None:
        while (index := take_now()) is not None:
            do(index)

    def help_out() -> None:
        while (index := TURNS.next_item(take, over)) is not None:
            try:
                do(index)
            finally:
                TURNS.give_back()

    # This thread works too, so one file at a time needs no other thread, and a
    # system that will give us no more threads still gets every file done.
    count = min(len(items), max(1, files_at_once() if limit is None else limit))
    helpers = start_helpers(count - 1, help_out if limit is None else loop)
    loop()
    for helper in helpers:
        helper.join()
    if errors:
        raise min(errors, key=lambda pair: pair[0])[1]
    return results


__all__ = [
    "MOST_AT_ONCE",
    "TURNS",
    "HelperTurns",
    "files_at_once",
    "run_at_once",
    "start_helpers",
]
