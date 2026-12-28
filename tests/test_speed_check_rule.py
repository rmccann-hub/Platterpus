# SPDX-License-Identifier: GPL-3.0-only
"""Did the drive read slower when asked to? The pure rule (TASKS R457).

``test_speed_check_probe.py`` drives the rule through pretend drives; this file holds
each branch at its margin, the place on the disc, and that nothing raises.
"""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from platterpus import speed_answer, speed_check_rule
from platterpus.speed_answer import IGNORES, NOT_DETERMINED, OBEYS
from platterpus.speed_check_place import Place, choose_place
from platterpus.speed_check_rule import Sample, TimedRead, Verdict
from platterpus.submit_url_toc import DiscToc


def _read(
    speed: float, seconds: float = 20.0, *, errors: bool = False, late: float = 0.0
) -> TimedRead:
    """A read at one speed, four samples a second; ``late`` changes the last 5 s."""
    samples, audio = [Sample(100.0, 0.0)], 0.0
    for step in range(1, int(seconds * 4) + 1):
        now = step / 4
        audio += (late if late and now > seconds - 5 else speed) / 4
        samples.append(Sample(100.0 + now, audio))
    return TimedRead(tuple(samples), errors)


def _toc(*lengths_s: float) -> DiscToc:
    offsets = [150]
    for length in lengths_s:
        offsets.append(offsets[-1] + round(length * 75))
    return DiscToc(1, len(lengths_s), offsets[-1], tuple(offsets[:-1]))


@pytest.mark.parametrize(
    ("own", "asked", "state", "why"),
    [
        # A drive that obeys: from its own speed to 4x. The read back up is needed.
        (17.0, 4.0, None, ""),
        (40.0, 8.0, None, ""),
        (17.0, 11.9, None, ""),
        # The margins: 0.70 of its own speed is a fall, 0.71 is too little to say.
        (17.0, 12.1, NOT_DETERMINED, speed_answer.WHY_SMALL_FALL),
        (17.0, 15.9, NOT_DETERMINED, speed_answer.WHY_SMALL_FALL),
        # The reference drive: 8.6x before and after, and its repeats' own spread.
        (8.6, 8.6, IGNORES, ""),
        (17.1, 16.5, IGNORES, ""),
        (15.3, 17.1, IGNORES, ""),
        # At 8x a drive may be at its lowest speed: that it stays there says nothing.
        (8.2, 8.2, NOT_DETERMINED, speed_answer.WHY_ALREADY_SLOW),
        (4.1, 4.0, NOT_DETERMINED, speed_answer.WHY_ALREADY_SLOW),
        (10.0, 12.0, NOT_DETERMINED, speed_answer.WHY_FASTER),
        # Slower than it was asked to be: that is not the request.
        (17.0, 2.0, NOT_DETERMINED, speed_answer.WHY_TOO_SLOW),
        (300.0, 290.0, NOT_DETERMINED, speed_answer.WHY_IMPLAUSIBLE),
    ],
)
def test_what_two_reads_show(
    own: float, asked: float, state: str | None, why: str
) -> None:
    got = speed_check_rule.judge(_read(own), _read(asked))
    if state is None:
        assert got is None
    else:
        assert got is not None and (got.state, got.why) == (state, why), got


@pytest.mark.parametrize(
    ("back", "state", "why"),
    [
        (17.0, OBEYS, ""),
        (14.0, OBEYS, ""),
        (13.0, NOT_DETERMINED, speed_answer.WHY_NOT_BACK),
        (4.0, NOT_DETERMINED, speed_answer.WHY_NOT_BACK),
    ],
)
def test_a_fall_counts_only_when_the_speed_comes_back(
    back: float, state: str, why: str
) -> None:
    got = speed_check_rule.judge(_read(17.0), _read(4.0), _read(back))
    assert got is not None and (got.state, got.why) == (state, why)
    assert (got.own_x, got.at_asked_x) == (17.0, 4.0)


def test_the_way_back_is_judged_past_what_the_drive_may_remember() -> None:
    """At 4x the second read ended at 80 s of audio. A third that hands those 80 s over
    at once and then goes on at 4x has not come back."""
    samples = [Sample(0.0, 0.0), Sample(0.5, 80.0)]
    samples += [Sample(0.5 + n / 4, 80.0 + n) for n in range(1, 80)]
    got = speed_check_rule.judge(_read(17.0), _read(4.0), TimedRead(tuple(samples)))
    assert got is not None and got.why == speed_answer.WHY_NOT_BACK


def test_speeds_are_compared_over_the_same_stretch_of_the_disc() -> None:
    """A stretch that reads slowly in both reads is the disc's doing. The first read is
    at 4x over the first 80 s of audio (a scratch) and 17x after it; the second is at 4x
    there too, and that is no fall."""
    samples = [Sample(n / 4, n * 1.0) for n in range(81)]
    samples += [Sample(20 + n / 4, 80 + n * 17 / 4) for n in range(1, 81)]
    got = speed_check_rule.judge(TimedRead(tuple(samples)), _read(4.0))
    assert got is not None and got.why == speed_answer.WHY_ALREADY_SLOW


OWN, AT_4X, AT_40X = _read(17.0), _read(4.0), _read(40.0)
CHANGED_MIDWAY = _read(17.0, late=4.0)
OWN_WITH_ERRORS, AT_4X_WITH_ERRORS = _read(17.0, errors=True), _read(4.0, errors=True)
OWN_TOO_SHORT, AT_4X_TOO_SHORT = _read(17.0, seconds=15), _read(4.0, seconds=15)
NO_LINES = TimedRead()


@pytest.mark.parametrize(
    ("own", "asked", "why"),
    [
        (OWN, CHANGED_MIDWAY, speed_answer.WHY_UNSTEADY),
        (OWN_WITH_ERRORS, AT_4X, speed_answer.WHY_READ_ERRORS),
        (OWN, AT_4X_WITH_ERRORS, speed_answer.WHY_READ_ERRORS),
        (OWN_TOO_SHORT, AT_4X, speed_answer.WHY_SHORT),
        (OWN, AT_4X_TOO_SHORT, speed_answer.WHY_SHORT),
        (OWN, NO_LINES, speed_answer.WHY_SHORT),
        # A read far past the first's end has nothing to be compared with.
        (AT_4X, AT_40X, speed_answer.WHY_UNSTEADY),
    ],
)
def test_reads_that_show_nothing(own: TimedRead, asked: TimedRead, why: str) -> None:
    got = speed_check_rule.judge(own, asked)
    assert got is not None and (got.state, got.why) == (NOT_DETERMINED, why)


def test_a_refusal_is_an_answer_only_when_the_drive_read_on_as_before() -> None:
    same = speed_check_rule.judge(_read(6.0), _read(6.0), refused=True)
    assert same is not None
    assert (same.state, same.why) == (IGNORES, speed_answer.WHY_REFUSED)
    fell = speed_check_rule.judge(_read(17.0), _read(4.0), refused=True)
    assert fell is not None
    assert (fell.state, fell.why) == (NOT_DETERMINED, speed_answer.WHY_REFUSED)


@pytest.mark.parametrize(
    ("state", "why", "again"),
    [
        (IGNORES, "", True),
        (IGNORES, speed_answer.WHY_REFUSED, False),
        (NOT_DETERMINED, speed_answer.WHY_UNSTEADY, True),
        (NOT_DETERMINED, speed_answer.WHY_SMALL_FALL, True),
        (NOT_DETERMINED, speed_answer.WHY_ALREADY_SLOW, False),
        (NOT_DETERMINED, speed_answer.WHY_READ_ERRORS, False),
        (OBEYS, "", False),
    ],
)
def test_when_it_asks_again(state: str, why: str, again: bool) -> None:
    assert speed_check_rule.ask_again(Verdict(state, why=why)) is again


def test_the_place_is_the_last_tracks_with_enough_to_read() -> None:
    place = choose_place(_toc(*[300.0] * 12))
    assert place == Place((10, 11, 12), (0.0, 300.0, 600.0), (300.0, 300.0, 300.0))


@pytest.mark.parametrize(
    ("lengths", "tracks"),
    [
        ((3600.0,), (1,)),  # one long track: from its start
        ((200.0, 200.0), (1, 2)),  # a short disc: all of it
        ((100.0, 150.0), None),
        ((600.0, *[10.0] * 40), None),  # twelve tracks are the most, and too little
        ((600.0, *[60.0] * 20), (10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21)),
    ],
)
def test_where_it_reads_on_odd_discs(
    lengths: tuple[float, ...], tracks: tuple[int, ...] | None
) -> None:
    place = choose_place(_toc(*lengths))
    assert (place.tracks if place else None) == tracks


def test_a_disc_whose_first_track_is_not_1_names_its_own_numbers() -> None:
    toc = DiscToc(5, 6, 150 + 75 * 1200, (150, 150 + 75 * 600))
    place = choose_place(toc)
    assert place is not None and place.tracks == (5, 6)
    assert place.position_s(6, 50.0) == 900.0
    assert place.position_s(4, 50.0) is None
    assert place.position_s(6, 101.0) is None


_FLOATS = st.floats(allow_nan=True, allow_infinity=True)
_SAMPLES = st.lists(st.builds(Sample, _FLOATS, _FLOATS), max_size=60).map(tuple)
_TICKS = st.lists(
    st.tuples(st.floats(0, 2), st.floats(0, 200)), min_size=1, max_size=120
)


def _forward(ticks: list[tuple[float, float]]) -> tuple[Sample, ...]:
    now = audio = 0.0
    out = []
    for time_step, audio_step in ticks:
        now, audio = now + time_step, audio + audio_step
        out.append(Sample(now, audio))
    return tuple(out)


_READS = st.builds(TimedRead, _SAMPLES | _TICKS.map(_forward), st.booleans())


@given(own=_READS, asked=_READS, back=_READS | st.none(), refused=st.booleans())
def test_the_rule_never_raises(
    own: TimedRead, asked: TimedRead, back: TimedRead | None, refused: bool
) -> None:
    """Any times and positions at all. Called past the catch-all, so that one cannot
    hide a crash; and with the read back up given there is always an answer."""
    got = speed_check_rule._judge(own, asked, back, refused)
    assert got is not None or back is None
    if got is not None:
        assert got.state in (OBEYS, IGNORES, NOT_DETERMINED)
        assert got.state != NOT_DETERMINED or got.why in speed_answer.WHY_WORDS
        if got.state != NOT_DETERMINED:
            assert got.own_x and got.at_asked_x


@given(
    st.lists(st.integers(-5, 10**7), max_size=30),
    st.integers(-5, 120),
    st.integers(-5, 10**7),
)
def test_choosing_a_place_never_raises(
    offsets: list[int], first: int, lead_out: int
) -> None:
    toc = DiscToc(first, first + len(offsets) - 1, lead_out, tuple(offsets))
    place = choose_place(toc)
    assert place is None or 1 <= len(place.tracks) <= 12
