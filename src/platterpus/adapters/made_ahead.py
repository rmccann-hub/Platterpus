# SPDX-License-Identifier: GPL-3.0-only
"""One big thing per file, handed over in the files' order, the next few made meanwhile.

**Why** (TASKS R512, 2026-12-28). The CTDB check reads a disc's audio from its first
sample to its last, so it takes the tracks in order and one at a time. Decoding each
is a ``flac`` that keeps one core busy, and the reading waited for each in turn while
the other cores stood idle. :func:`run_at_once` cannot help: it hands over its results
when all are there, and a whole disc decoded is over 700 MB of memory.

So here the next few are made while the first is read, **and no more than fit in a
stated size**: a file is not begun while what has been begun and not yet let go would
pass ``most``. One file is always allowed, however big, because that is what a plain
loop needs too. The helpers are the ones of ``at_once.py``, out of the same allowance.

**Everything else is as a plain loop has it.** The order; a failure, which is raised
at the turn of the file that failed, after every file before it was handed over; and
nothing made at all until the first is asked for.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from typing import Final, cast

from platterpus.adapters import at_once
from platterpus.adapters.at_once import TURNS, start_helpers


class _Failed:
    """In place of a result: what the work raised."""

    def __init__(self, error: BaseException) -> None:
        self.error: Final[BaseException] = error


class _Line[In, Out]:
    """The files of one :func:`made_ahead`, and how far each has got.

    Every field below ``_items`` is read and written with ``TURNS.changed`` held.
    """

    def __init__(
        self,
        work: Callable[[In], Out],
        items: Sequence[In],
        size: Callable[[In], int],
        most: int,
    ) -> None:
        self._work: Final[Callable[[In], Out]] = work
        self._items: Final[Sequence[In]] = items
        self._sizes: Final[tuple[int, ...]] = tuple(size(item) for item in items)
        self._most: Final[int] = most
        self._made: dict[int, Out | _Failed] = {}
        self._waiting: int = 0  # the first item nobody has begun
        self._held: int = 0  # the size of all that is begun and not let go
        self._stopped: bool = False
        self._helpers: list[threading.Thread] = []

    def _over(self) -> bool:
        return self._stopped or self._waiting >= len(self._items)

    def _take(self) -> int | None:
        """The next item's number if there is room for it, marked as begun."""
        if self._over():
            return None
        index = self._waiting
        if self._held and self._held + self._sizes[index] > self._most:
            return None
        self._waiting += 1
        self._held += self._sizes[index]
        if self._over():
            TURNS.changed.notify_all()  # no more: the helpers waiting may go
        return index

    def _make(self, index: int) -> None:
        made: Out | _Failed
        try:
            made = self._work(self._items[index])
        except BaseException as exc:  # noqa: BLE001 — raised again by the reader's thread
            made = _Failed(exc)
        with TURNS.changed:
            self._made[index] = made
            if isinstance(made, _Failed):
                self._stopped = True  # a plain loop would begin nothing after it
            TURNS.changed.notify_all()

    def _help_out(self) -> None:
        while (index := TURNS.next_item(self._take, self._over)) is not None:
            try:
                self._make(index)
            finally:
                TURNS.give_back()

    def _get(self, index: int) -> Out:
        """Item ``index``, made here if nobody has begun it; waited for if one has.

        While it is waited for, this thread makes one further on, if there is room.
        """
        while True:
            mine: int | None = None
            with TURNS.changed:
                while index not in self._made:
                    mine = self._take()
                    if mine is not None:
                        break
                    TURNS.changed.wait()
                made = self._made.pop(index) if mine is None else None
            if mine is not None:
                self._make(mine)
                continue
            if isinstance(made, _Failed):
                raise made.error
            return cast("Out", made)

    def hand_over(self) -> Iterator[Out]:
        """Each result in the items' order. The helpers start with the first."""
        count = min(len(self._items), at_once.files_at_once())
        self._helpers = start_helpers(count - 1, self._help_out)
        for index, size in enumerate(self._sizes):
            yield self._get(index)
            with TURNS.changed:  # asked for the next, so this one is let go
                self._held -= size
                TURNS.changed.notify_all()

    def end(self) -> None:
        """Begin nothing more, and wait for what is being made: it reads a file."""
        with TURNS.changed:
            self._stopped = True
            TURNS.changed.notify_all()
        for helper in self._helpers:
            helper.join()
        self._made.clear()


@contextmanager
def made_ahead[In, Out](
    work: Callable[[In], Out],
    items: Sequence[In],
    *,
    size: Callable[[In], int],
    most: int,
) -> Iterator[Iterator[Out]]:
    """``work(item)`` for each item, in order, the next few made while one is used.

    ``work`` is called from several threads, once per item. ``size`` says how big an
    item's result will be, and ``most`` how much of that may be held at once: what
    is being made, what is waiting to be read, and what is being read. Whoever reads
    may stop early or fail; leaving the ``with`` ends the work and waits for the
    file in hand, so nothing still reads the files after it.
    """
    line = _Line(work, items, size, most)
    try:
        yield line.hand_over()
    finally:
        line.end()


__all__ = ["made_ahead"]
