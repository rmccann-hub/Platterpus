"""The one time-left line (TASKS R263, the owner's design of 2026-12-04).

"About 25 min left (finishes about 9:40 PM)" while work runs; a range before it
starts; "Time left: not known yet (reason)" with no basis; the clock in the
person's 12- or 24-hour form. One pure function writes every one, held here,
with a hypothesis "never raises" property over any input.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from hypothesis import given, settings
from hypothesis import strategies as st

from platterpus import time_left
from platterpus.time_left import Pacer, TimeLeft, line

_EVENING = datetime(2026, 12, 4, 21, 15, 0, tzinfo=UTC)


def test_a_running_figure_reads_in_the_owners_form() -> None:
    assert (
        line(TimeLeft.point(25 * 60), _EVENING, twenty_four_hour=False)
        == "About 25 min left (finishes about 9:40 PM)"
    )


def test_the_clock_follows_the_locales_form() -> None:
    assert (
        line(TimeLeft.point(25 * 60), _EVENING, twenty_four_hour=True)
        == "About 25 min left (finishes about 21:40)"
    )


def test_before_work_starts_it_is_a_range() -> None:
    text = line(
        TimeLeft.between(2.2 * 3600, 2.9 * 3600), _EVENING, twenty_four_hour=False
    )
    assert text.startswith("About 2–3 h left (finishes about "), text
    # Both ends of the clock, the shared AM marker said once.
    assert text.endswith("11:25 PM–12:10 AM)"), text


def test_a_range_in_one_half_of_the_day_says_its_marker_once() -> None:
    text = line(TimeLeft.between(40 * 60, 55 * 60), _EVENING, twenty_four_hour=False)
    assert text == "About 40–55 min left (finishes about 9:55–10:10 PM)", text


def test_no_basis_says_not_known_yet_and_why() -> None:
    assert (
        line(
            TimeLeft.unknown("measuring how fast the drive reads"),
            _EVENING,
            twenty_four_hour=False,
        )
        == "Time left: not known yet (measuring how fast the drive reads)"
    )


def test_amounts_round_as_a_person_says_them() -> None:
    def said(seconds: float) -> str:
        return line(TimeLeft.point(seconds), _EVENING, twenty_four_hour=True).split(
            " left"
        )[0]

    assert said(2) == "About 5 s"
    assert said(42) == "About 40 s"
    assert said(59.9) == "About 1 min"
    assert said(3599) == "About 1 h"
    assert said(3600 + 4 * 60) == "About 1 h 5 min"
    assert said(3 * 3600) == "About 3 h"


def test_a_figure_past_any_sane_bound_is_not_known() -> None:
    for left in (
        TimeLeft.point(float("nan")),
        TimeLeft.point(float("inf")),
        TimeLeft.point(-5),
        TimeLeft.point(time_left.MAX_SECONDS * 2),
    ):
        assert line(left, _EVENING, twenty_four_hour=False).startswith(
            time_left.NOT_KNOWN
        ), left


def test_a_forecast_overtaken_by_the_time_gone_says_so() -> None:
    forecast = TimeLeft.between(600, 900)
    assert forecast.rebased(300) == TimeLeft.between(300, 600)
    later = forecast.rebased(1200)
    assert later.kind == "unknown" and "longer than the estimate" in later.reason


def test_progress_projects_a_straight_line_and_is_unknown_before_any_done() -> None:
    assert time_left.from_progress(1, 4, 60, unit="track").low_s == 180
    nothing = time_left.from_progress(0, 4, 60, unit="track")
    assert nothing.kind == "unknown" and nothing.reason == "no track done yet"


def test_a_countdown_is_exact_and_says_no_about() -> None:
    assert (
        time_left.countdown_line(700, _EVENING, twenty_four_hour=False)
        == "11 min 40 s left (until 9:26 PM)"
    )


def test_the_pacer_lets_a_new_kind_through_at_once_and_a_figure_every_ten_s() -> None:
    pacer = Pacer()
    assert pacer.offer(TimeLeft.unknown("measuring"), 0.0)
    assert pacer.offer(TimeLeft.point(100), 1.0)  # unknown -> a figure: at once
    assert not pacer.offer(TimeLeft.point(90), 5.0)  # the same kind, too soon
    assert pacer.offer(TimeLeft.point(80), 11.0)  # ten seconds on
    assert pacer.offer(TimeLeft.unknown("stuck"), 12.0)  # kind change: at once


def test_the_24h_reader_never_raises() -> None:
    assert isinstance(time_left.system_clock_is_24h(), bool)


_ANY_FLOAT = st.one_of(
    st.none(),
    st.floats(allow_nan=True, allow_infinity=True),
    st.integers(min_value=-(10**30), max_value=10**30),
)


@settings(max_examples=400, deadline=None)
@given(
    low=_ANY_FLOAT,
    high=_ANY_FLOAT,
    reason=st.text(max_size=40),
    minutes=st.integers(min_value=0, max_value=60 * 24 * 365 * 50),
    twenty_four_hour=st.booleans(),
    elapsed=_ANY_FLOAT,
)
def test_the_line_never_raises(
    low: float | None,
    high: float | None,
    reason: str,
    minutes: int,
    twenty_four_hour: bool,
    elapsed: float | None,
) -> None:
    now = datetime(1990, 1, 1, tzinfo=UTC) + timedelta(minutes=minutes)
    left = TimeLeft(low, high, reason)
    text = line(left, now, twenty_four_hour=twenty_four_hour)
    assert text.startswith(("About ", time_left.NOT_KNOWN)), text
    if elapsed is not None:
        line(left.rebased(elapsed), now, twenty_four_hour=twenty_four_hour)
    assert left.kind in {"unknown", "point", "range"}
    time_left.countdown_line(
        low if low is not None else 0.0, now, twenty_four_hour=twenty_four_hour
    )
    time_left.from_progress(
        low if low is not None else 0.0,
        high if high is not None else 0.0,
        elapsed if elapsed is not None else 0.0,
        unit="track",
    )
