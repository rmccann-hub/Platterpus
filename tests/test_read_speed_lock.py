"""Whether a slower pass may be asked for, and whether the last one was slower (R456)."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest
from hypothesis import given
from hypothesis import strategies as st

from platterpus.read_speed_lock import (
    SAME_SPEED_SHARE,
    SLOWER_SHARE,
    clean_track_speeds,
    judge_speed_lock,
    lock_at_start,
    plan_words,
    slowed_down,
)

_NOT_ASKED = "default (drive not asked whether it can change speed)"


@dataclass
class _Info:
    speed_line: str = ""


@dataclass
class _Track:
    number: int
    extraction_speed: float | None = 3.0
    status: str = "read successfully!"


@dataclass
class _Log:
    ripping_info: _Info = field(default_factory=_Info)
    tracks: list[_Track] = field(default_factory=list)


def _log(line: str, *speeds: float) -> _Log:
    return _Log(_Info(line), [_Track(n, x) for n, x in enumerate(speeds, 1)])


@pytest.mark.parametrize(
    ("line", "locked"),
    [
        (_NOT_ASKED, False),
        ("default (changeable)", False),
        ("default (unchangeable)", True),
        ("default", True),
        ("", True),
        ("a wording nobody has printed yet", True),
    ],
)
def test_a_first_pass_leaves_the_ladder_free_only_where_a_speed_is_safe(
    line: str, locked: bool
) -> None:
    lock = judge_speed_lock(_log(line, 3.0), asked_speed=0, before={})
    assert lock.locked is locked
    assert bool(lock.reason) is locked  # a closed lock always says why
    assert lock.slowed is None  # nothing was asked for


def test_a_drive_that_takes_the_speed_and_ignores_it_is_asked_once() -> None:
    """The BDR-209D: `8x` in the log, and every track as fast as before."""
    before = clean_track_speeds(_log(_NOT_ASKED, 3.0, 3.1, 2.9))
    lock = judge_speed_lock(_log("8x", 3.0, 3.0, 2.9), asked_speed=8, before=before)
    assert lock.locked is True and lock.slowed is False
    assert lock.reason == (
        "asked for 8×, and the drive read no slower (3.0× before, 3.0× now)"
    )


def test_a_pass_at_the_speed_it_already_had_owes_no_slower_read() -> None:
    """At the floor the ladder reads again at 2x with a higher `-Z`."""
    before = {1: 2.0, 2: 2.0}
    log = _log("2x", 2.0, 2.0)
    lock = judge_speed_lock(log, asked_speed=2, before=before, asked_before=2)
    assert lock.locked is False and lock.slowed is None
    # The control: the same log after a pass at 4x is a drive that took no notice.
    lock = judge_speed_lock(log, asked_speed=2, before=before, asked_before=4)
    assert lock.locked is True and lock.slowed is False


@pytest.mark.parametrize(
    ("now", "slowed", "locked"),
    [
        (7.4, True, False),
        # Reviewing 0.7.144: read at 8.6x to 9.1x, then at 7.6x to 7.8x when asked for
        # 8x. It obeyed, was called "no slower", and 4x and 2x were never tried.
        (7.7, None, False),
        (8.3, None, False),
        (8.6, False, True),
    ],
)
def test_a_small_fall_does_not_end_the_slower_reads(
    now: float, slowed: bool | None, locked: bool
) -> None:
    """TASKS R480. The next rung halves the speed, and that one shows it."""
    before = clean_track_speeds(_log(_NOT_ASKED, 8.6, 8.8, 9.1))
    lock = judge_speed_lock(_log("8x", now, now, now), asked_speed=8, before=before)
    assert (lock.slowed, lock.locked) == (slowed, locked)


def test_a_drive_that_slows_down_is_asked_again() -> None:
    before = clean_track_speeds(_log(_NOT_ASKED, 12.0, 14.0, 16.0))
    lock = judge_speed_lock(_log("8x", 6.0, 6.5, 7.0), asked_speed=8, before=before)
    assert lock.locked is False and lock.slowed is True


@pytest.mark.parametrize("line", ["default (setting 8x failed)", "default", "9 yards"])
def test_a_refusal_or_an_unknown_line_after_a_request(line: str) -> None:
    """`9 yards` opens with a digit, so only its measured speed can speak for it."""
    lock = judge_speed_lock(_log(line, 3.0), asked_speed=8, before={1: 3.0})
    assert lock.locked is True


def test_a_disc_image_is_never_asked_again() -> None:
    log = _log("default (disc image, 8x not applied)", 3.0)
    assert judge_speed_lock(log, asked_speed=8, before={}).locked is True


def test_a_track_with_failed_reads_has_no_say() -> None:
    """The drive's retries set such a track's speed, not the speed asked for."""
    log = _log("8x", 3.0, 0.4)
    log.tracks[1].status = "read with errors."
    assert clean_track_speeds(log) == {1: 3.0}


def test_with_nothing_to_compare_the_ladder_goes_on() -> None:
    """A disc with errors on every track is the one that most needs a slower read."""
    log = _log("8x", 0.4)
    log.tracks[0].status = "read with errors."
    lock = judge_speed_lock(log, asked_speed=8, before={})
    assert lock.locked is False and lock.slowed is None


def test_the_middle_track_decides_and_one_odd_track_does_not() -> None:
    before = {1: 10.0, 2: 10.0, 3: 10.0}
    assert slowed_down(before, {1: 5.0, 2: 5.0, 3: 11.0}) is True
    assert slowed_down(before, {1: 10.0, 2: 10.0, 3: 2.0}) is False
    assert slowed_down(before, {4: 2.0}) is None


def test_the_share_is_clear_of_one_drives_own_spread() -> None:
    """98% of 206 repeats on the BDR-209D fell between 0.97 and 1.12 (the module)."""
    assert slowed_down({1: 1.0}, {1: 0.97}) is False
    assert slowed_down({1: 1.0}, {1: SLOWER_SHARE}) is True
    assert slowed_down({1: 1.0}, {1: SAME_SPEED_SHARE}) is False
    assert 0.5 < SLOWER_SHARE < SAME_SPEED_SHARE < 0.97  # a rung halves the speed


@given(
    line=st.text(max_size=80),
    asked=st.integers(min_value=-5, max_value=100),
    speeds=st.lists(
        st.one_of(st.none(), st.floats(allow_nan=True, allow_infinity=True)),
        max_size=5,
    ),
    before=st.dictionaries(st.integers(0, 6), st.floats(0.0, 60.0), max_size=5),
)
def test_judging_never_raises_and_a_closed_lock_says_why(
    line: str, asked: int, speeds: list[float | None], before: dict[int, float]
) -> None:
    log = _Log(_Info(line), [_Track(n, x) for n, x in enumerate(speeds, 1)])
    lock = judge_speed_lock(log, asked_speed=asked, before=before)
    assert lock.locked is bool(lock.reason)


@pytest.mark.parametrize("junk", [None, 3, "text"])
def test_a_log_that_cannot_be_judged_locks(junk: object) -> None:
    assert judge_speed_lock(junk, asked_speed=0, before={}).locked is True


# --- What drive setup knows (TASKS R457) ----------------------------------------------


def test_only_a_drive_known_to_ignore_a_speed_starts_with_the_lock_closed() -> None:
    assert lock_at_start(False).locked and lock_at_start(False).reason
    assert not lock_at_start(None).locked
    assert not lock_at_start(True).locked
    assert plan_words(None) == (
        "slower rungs are only used if a pass finishes with unrecoverable read errors."
    )


@pytest.mark.parametrize(
    ("known", "asked", "was", "now", "locked"),
    [
        # A disc the drive reads at about the speed asked for, or below, by itself.
        (True, 8, 8.8, 8.7, False),
        (True, 4, 3.0, 3.0, False),
        (True, 2, 2.4, 2.4, False),
        (None, 8, 8.8, 8.7, True),  # not known: the rule there always was
        (False, 8, 8.8, 8.7, True),
        # Read well above what was asked for, and no slower: this pass outweighs what
        # a check once found, so a wrong answer costs one pass and not three.
        (True, 8, 30.0, 30.0, True),
        (True, 4, 8.6, 8.6, True),
    ],
)
def test_a_drive_known_to_obey_is_asked_on_where_there_was_nothing_to_lose(
    known: bool | None, asked: int, was: float, now: float, locked: bool
) -> None:
    lock = judge_speed_lock(
        _log(f"{asked}x", now, now),
        asked_speed=asked,
        before={1: was, 2: was},
        drive_obeys=known,
    )
    assert (lock.locked, lock.slowed) == (locked, False)


@pytest.mark.parametrize(
    "line", ["default (unchangeable)", "default (setting 8x failed)"]
)
def test_what_the_drive_says_now_closes_the_lock_whatever_setup_found(
    line: str,
) -> None:
    lock = judge_speed_lock(
        _log(line, 3.0), asked_speed=8, before={1: 3.0}, drive_obeys=True
    )
    assert lock.locked
