"""The next few files made while one is read, in order and within a stated size (R512).

A plain loop is the reference throughout: the same results, in the same order, the
same failure at the same place. What the module adds over the loop is that several
are made at once, and what it must never add is memory without a bound.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Sequence

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from platterpus.adapters import at_once
from platterpus.adapters.made_ahead import made_ahead


class _Held:
    """What is held at once, counted from the outside, and the most it ever was."""

    def __init__(self, sizes: Sequence[int]) -> None:
        self.sizes: Sequence[int] = sizes
        self._lock: threading.Lock = threading.Lock()
        self.now: int = 0
        self.most: int = 0

    def make(self, index: int) -> int:
        with self._lock:
            self.now += self.sizes[index]
            self.most = max(self.most, self.now)
        time.sleep(0.001)
        return index

    def let_go(self, index: int) -> None:
        with self._lock:
            self.now -= self.sizes[index]


def _helpers_alive() -> list[str]:
    return [
        t.name for t in threading.enumerate() if t.name.startswith("platterpus-file")
    ]


@pytest.mark.parametrize("at_a_time", [1, 2, 4])
def test_the_order_is_the_files_whichever_is_ready_first(
    monkeypatch: pytest.MonkeyPatch, at_a_time: int
) -> None:
    monkeypatch.setattr(at_once, "files_at_once", lambda: at_a_time)

    def work(item: int) -> int:
        time.sleep(0.004 * (4 - item % 4))  # every fourth is the slowest
        return item * 10

    with made_ahead(work, range(12), size=lambda _i: 1, most=100) as results:
        assert list(results) == [n * 10 for n in range(12)]
    assert not _helpers_alive()


def test_the_next_ones_are_made_while_the_first_is_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The point of the module: with the first in hand, two more get made."""
    monkeypatch.setattr(at_once, "files_at_once", lambda: 3)
    made = [threading.Event() for _ in range(6)]

    def work(item: int) -> int:
        made[item].set()
        return item

    with made_ahead(work, range(6), size=lambda _i: 1, most=3) as results:
        assert next(results) == 0
        assert made[1].wait(10) and made[2].wait(10)
        # Three are held, and three is the most: the fourth waits for the first.
        assert not made[3].wait(0.05)
        assert next(results) == 1
        assert made[3].wait(10)


def test_nothing_is_made_until_the_first_is_asked_for() -> None:
    """The second pass of the CTDB check may turn out not to be needed at all."""
    asked: list[int] = []
    with made_ahead(asked.append, range(5), size=lambda _i: 1, most=9):
        pass
    assert asked == []


def test_stopping_early_ends_the_work_and_waits_for_the_file_in_hand(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """After the ``with`` nothing of ours still reads the album."""
    monkeypatch.setattr(at_once, "files_at_once", lambda: 3)
    lock = threading.Lock()
    working, begun = 0, 0

    def work(item: int) -> int:
        nonlocal working, begun
        with lock:
            working += 1
            begun += 1
        time.sleep(0.02)
        with lock:
            working -= 1
        return item

    with made_ahead(work, range(50), size=lambda _i: 1, most=100) as results:
        assert next(results) == 0
    assert working == 0 and begun < 10
    assert not _helpers_alive()


@pytest.mark.parametrize("at_a_time", [1, 2, 4])
def test_a_failure_is_raised_at_its_own_turn(
    monkeypatch: pytest.MonkeyPatch, at_a_time: int
) -> None:
    """Every file before it is handed over first, though a later one failed sooner."""
    monkeypatch.setattr(at_once, "files_at_once", lambda: at_a_time)

    def work(item: int) -> int:
        if item == 3:
            time.sleep(0.02)
        if item in (3, 4):
            raise ValueError(f"item {item}")
        return item

    got: list[int] = []
    with (
        pytest.raises(ValueError, match="item 3"),
        made_ahead(work, range(9), size=lambda _i: 1, most=100) as results,
    ):
        got.extend(iter(lambda: next(results), None))
    assert got == [0, 1, 2]
    assert not _helpers_alive()


def test_no_thread_to_be_had_still_makes_every_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(_self: threading.Thread) -> None:
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(at_once, "files_at_once", lambda: 4)
    monkeypatch.setattr(threading.Thread, "start", refuse)
    with made_ahead(str, range(5), size=lambda _i: 1, most=100) as results:
        assert list(results) == ["0", "1", "2", "3", "4"]


@settings(max_examples=60, deadline=None)
@given(
    sizes=st.lists(st.integers(min_value=0, max_value=60), max_size=14),
    most=st.integers(min_value=1, max_value=100),
    at_a_time=st.integers(min_value=1, max_value=4),
    fails_at=st.none() | st.integers(min_value=0, max_value=14),
    read=st.integers(min_value=0, max_value=14),
)
def test_as_a_plain_loop_and_never_more_held_than_allowed(
    sizes: list[int], most: int, at_a_time: int, fails_at: int | None, read: int
) -> None:
    """Any sizes, any allowance, any failure, any place to stop reading.

    What is held never passes the allowance, but for a file bigger than all of it,
    which is held alone, as a plain loop holds it.
    """
    held = _Held(sizes)

    def work(index: int) -> int:
        made = held.make(index)
        if index == fails_at:
            raise ValueError(index)
        return made

    before = at_once.files_at_once
    at_once.files_at_once = lambda: at_a_time
    try:
        got = _read(work, range(len(sizes)), sizes, most, read, held.let_go)
    finally:
        at_once.files_at_once = before
    assert got == _read_plainly(work_of(fails_at), len(sizes), read)
    assert held.most <= max([most, *sizes])
    assert not _helpers_alive()


def work_of(fails_at: int | None) -> Callable[[int], int]:
    def work(index: int) -> int:
        if index == fails_at:
            raise ValueError(index)
        return index

    return work


def _read(
    work: Callable[[int], int],
    items: Sequence[int],
    sizes: Sequence[int],
    most: int,
    read: int,
    let_go: Callable[[int], None],
) -> tuple[list[int], str]:
    got: list[int] = []
    try:
        with made_ahead(work, items, size=lambda i: sizes[i], most=most) as results:
            while len(got) < read:
                made = next(results, None)
                if made is None:
                    break
                got.append(made)
                let_go(made)  # counted as gone before the module may count it so
    except ValueError as exc:
        return got, f"failed at {exc}"
    return got, "read"


def _read_plainly(
    work: Callable[[int], int], count: int, read: int
) -> tuple[list[int], str]:
    got: list[int] = []
    for index in range(min(count, read)):
        try:
            got.append(work(index))
        except ValueError as exc:
            return got, f"failed at {exc}"
    return got, "read"
