"""The bounded wait for a cancelled rip's reader to let go of the drive (TASKS R251).

`tests/conftest.py` replaces `reader_release.await_reader_released` for every
other test; the function is imported here, by name, before that patch, so these
tests run the real loop against a fake clock and a fake `fuser`.
"""

from __future__ import annotations

from collections.abc import Callable

from platterpus.reader_release import (
    PACK_WAIT_S,
    READER_RELEASE_POLL_S,
    READER_RELEASE_WAIT_S,
    PackWait,
    await_reader_released,
    await_readers_before_packing,
    describe,
    pack_fact,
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


# --- Before a bundle is packed (TASKS R258) -----------------------------------


class _Packing:
    """Stand-ins for the background stop and the drive ask, on a fake clock.

    ``stop_takes`` is how long each drive's background stop runs; the join
    returns at the stop's end or at its timeout, whichever comes first, moving
    the clock as a real join would. ``answers`` is what the drive ask says.
    """

    def __init__(
        self, stop_takes: dict[str, float], answers: dict[str, bool | None]
    ) -> None:
        self.clock = _Clock()
        self.stop_takes = stop_takes
        self.answers = answers
        self.joins: list[tuple[str, float]] = []
        self.asks: list[tuple[str, float]] = []

    def join(self, device: str, timeout_s: float) -> bool:
        self.joins.append((device, timeout_s))
        takes = self.stop_takes.get(device, 0.0)
        self.clock.now += min(takes, timeout_s)
        return takes <= timeout_s

    def ask(self, device: str, *, wait_s: float) -> bool | None:
        self.asks.append((device, wait_s))
        return self.answers.get(device)


def _pack(fake: _Packing, devices: list[str]) -> tuple[PackWait, ...]:
    return await_readers_before_packing(
        devices, wait_s=100.0, join_free=fake.join, ask=fake.ask, clock=fake.clock.time
    )


def test_packing_waits_for_the_stop_then_asks_the_drive() -> None:
    """The stop is joined FIRST (it is what makes the reader exit), then asked."""
    fake = _Packing({"/dev/sr0": 30.0}, {"/dev/sr0": True})
    assert _pack(fake, ["/dev/sr0"]) == (PackWait("/dev/sr0", True, 30.0),)
    assert fake.joins == [("/dev/sr0", 100.0)]
    # What is left of the bound, capped at the R251 ask's own bound.
    assert fake.asks == [("/dev/sr0", READER_RELEASE_WAIT_S)]


def test_one_bound_covers_every_drive() -> None:
    """Two stopped drives share the bound; the second gets only what is left."""
    fake = _Packing({"/dev/sr0": 90.0, "/dev/sr1": 90.0}, {"/dev/sr0": True})
    waits = _pack(fake, ["/dev/sr0", "/dev/sr1"])
    assert fake.joins == [("/dev/sr0", 100.0), ("/dev/sr1", 10.0)]
    assert fake.asks == [("/dev/sr0", 10.0), ("/dev/sr1", 0.0)]
    assert fake.clock.now == 100.0, "the whole wait ran past its one bound"
    assert [w.released for w in waits] == [True, None]


def test_a_call_with_no_drive_is_not_determined_and_asks_nothing() -> None:
    fake = _Packing({}, {})
    assert _pack(fake, [""]) == (PackWait("", None, 0.0),)
    assert fake.joins == [] and fake.asks == []


def test_a_join_or_ask_that_raises_never_escapes() -> None:
    def boom(*_args: object, **_kwargs: object) -> bool:
        raise OSError("no fuser")

    waits = await_readers_before_packing(
        ["/dev/sr0"], wait_s=1.0, join_free=boom, ask=boom
    )
    assert [w.released for w in waits] == [None]


def test_the_fact_says_what_was_waited_for_and_what_was_not() -> None:
    assert "none was waited for" in pack_fact(())
    released = pack_fact((PackWait("/dev/sr0", True, 12.0),))
    assert "/dev/sr0: let go after 12s; packed after that" in released
    held = pack_fact((PackWait("/dev/sr0", False, PACK_WAIT_S),))
    assert "STILL HELD" in held and "packed anyway" in held, held
    assert f"{PACK_WAIT_S:.0f}s" in held, "the bound that ran out is not named"
    unknown = pack_fact((PackWait("/dev/sr0", None, 1.0),))
    assert "NOT DETERMINED" in unknown and "packed anyway" in unknown, unknown
    nameless = pack_fact((PackWait("", None, 0.0),))
    assert "named no drive" in nameless and "NOT" in nameless, nameless


def test_the_packing_bound_outlasts_the_background_stop() -> None:
    """Shorter than the stop's own budget, the wait would give up while the
    reader was still inside the grace that exists to let it write its footer."""
    from platterpus import exit_work

    assert PACK_WAIT_S >= exit_work.RIP_FREE_BUDGET_S


def test_join_free_waits_for_the_stop_started_for_that_drive() -> None:
    """`exit_work.join_free`: True with no stop, and only once a stop has ended."""
    import threading

    from platterpus import exit_work

    assert exit_work.join_free("/dev/nothing-here", 0.0) is True
    release = threading.Event()
    thread = threading.Thread(target=release.wait, args=(10.0,), daemon=True)
    thread.start()
    exit_work._FREEING["/dev/sr7"] = thread
    try:
        assert exit_work.join_free("/dev/sr7", 0.05) is False
        release.set()
        assert exit_work.join_free("/dev/sr7", 5.0) is True
    finally:
        release.set()
        exit_work._FREEING.pop("/dev/sr7", None)
