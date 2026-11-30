"""The bounded wait for a cancelled rip's reader to let go of the drive (TASKS R251).

`tests/conftest.py` replaces `reader_release.await_reader_released` for every
other test; the function is imported here, by name, before that patch, so these
tests run the real loop against a fake clock and a fake `fuser`.
"""

from __future__ import annotations

from collections.abc import Callable

from platterpus.reader_release import (
    READER_RELEASE_POLL_S,
    READER_RELEASE_WAIT_S,
    await_reader_released,
    describe,
)


class _Clock:
    """A clock that moves only when the code under test sleeps."""

    def __init__(self) -> None:
        self.now = 0.0
        self.slept: list[float] = []

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def _asks(*answers: bool | None) -> tuple[Callable[[str], bool | None], list[str]]:
    """A fake `device_is_held` that gives ``answers`` in turn, then the last again."""
    asked: list[str] = []

    def is_held(device: str) -> bool | None:
        asked.append(device)
        return answers[min(len(asked) - 1, len(answers) - 1)]

    return is_held, asked


def _wait(is_held: Callable[[str], bool | None], clock: _Clock) -> bool | None:
    return await_reader_released(
        "/dev/sr0", is_held=is_held, sleep=clock.sleep, clock=clock.time
    )


def test_a_drive_nothing_holds_is_released_at_once() -> None:
    clock = _Clock()
    is_held, asked = _asks(False)
    assert _wait(is_held, clock) is True
    assert asked == ["/dev/sr0"] and clock.slept == []


def test_a_reader_that_lets_go_inside_the_bound_is_released() -> None:
    """The case R251 exists for: the reader finishes its read in hand, then exits."""
    clock = _Clock()
    is_held, asked = _asks(True, True, False)
    assert _wait(is_held, clock) is True
    assert len(asked) == 3
    assert clock.now == 2 * READER_RELEASE_POLL_S


def test_a_reader_still_holding_at_the_bound_is_still_held() -> None:
    """Past the bound the answer is False, so the folder is kept, not cleared."""
    clock = _Clock()
    is_held, asked = _asks(True)
    assert _wait(is_held, clock) is False
    assert clock.now == READER_RELEASE_WAIT_S, "the wait is bounded, and runs its bound"
    assert len(asked) >= 2


def test_no_answer_is_not_released() -> None:
    """`fuser` missing or timed out: not knowing is never read as released."""
    clock = _Clock()
    is_held, _asked = _asks(None)
    assert _wait(is_held, clock) is None


def test_a_holder_seen_once_then_no_answer_is_still_held() -> None:
    clock = _Clock()
    is_held, _asked = _asks(True, None)
    assert _wait(is_held, clock) is False


def test_an_ask_that_raises_is_no_answer_and_never_escapes() -> None:
    clock = _Clock()

    def is_held(_device: str) -> bool | None:
        raise OSError("fuser vanished")

    assert _wait(is_held, clock) is None


def test_no_device_is_not_determined_and_asks_nothing() -> None:
    clock = _Clock()
    is_held, asked = _asks(False)
    assert (
        await_reader_released("", is_held=is_held, sleep=clock.sleep, clock=clock.time)
        is None
    )
    assert asked == []


def test_each_answer_has_its_words() -> None:
    assert describe(True) == "released"
    assert describe(False) == "still held"
    assert describe(None) == "not determined"


def test_the_session_waits_for_this_bound_too() -> None:
    """A session must not pack its bundle while the worker is still waiting here."""
    from platterpus import test_session
    from platterpus.workers.rip_worker import cancelled_log_wait_s

    assert test_session.rip_wait_s() >= cancelled_log_wait_s() + READER_RELEASE_WAIT_S
