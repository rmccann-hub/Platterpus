"""`--reread-time-limit` (the fork's `.28`) on the securing pass (round 39, TASKS R49).

The securing pass reads with `-Z`, so the fork's time limit carries the chase
budget's rule 2 there: each track's re-reads stop starting once they have taken
the larger of 5 x its length and 2 x its album-pass read time. These tests hold
the three things that make the flag safe to send: the build gate (cyanrip refuses
an option it does not know, and a refused rip reads as a missing ripper), the
range the option's own table states (1 to INT32_MAX, every listed build), and the
refusal without `-Z`, which cyanrip refuses too. Then the value the worker
computes, and that a chase read, which has no `-Z`, never carries it.
"""

from __future__ import annotations

import math
from pathlib import Path

import pytest
from test_argv_surface_agreement import contract_flags, contract_json_of

from platterpus.adapters.cyanrip_backend import CyanripImpl
from platterpus.adapters.reread_time_limit_args import (
    REREAD_TIME_LIMIT_FLAG,
    REREAD_TIME_LIMIT_MAX_SECONDS,
    reread_time_limit_args_for_build,
)
from platterpus.adapters.rip_backend import RipError
from platterpus.deps import fork_source
from platterpus.parsers.rip_log import TrackResult
from platterpus.securing_time_limit import (
    album_pass_time_limit,
    securing_pass_time_limit,
    toc_track_seconds,
)

_TAG_27 = "platterpus-fork-g5aeefc4"
_TAG_28 = "platterpus-fork-g3f288fb"
_TAG_29 = "platterpus-fork-g8d2ca72"
_TAG_30 = "platterpus-fork-g5cc1c6b"
_TAG_31 = "platterpus-fork-ge531a33"
_TAG_32 = "platterpus-fork-gedb73dd"
_TAG_33 = "platterpus-fork-g13bec0a"
_TAG_34 = "platterpus-fork-gfb28088"
_TAG_35 = "platterpus-fork-g1280aa4"
_TAG_36 = "platterpus-fork-ged95bf2"
_TAG_37 = "platterpus-fork-ga815ed3"
#: `.38`, round 45's build under test from 2026-12-09, not published.
_TAG_38 = "platterpus-fork-g6366c07"
#: `.39` rebuilt, round 46's build under review from 2026-12-16, not published.
_TAG_39 = "platterpus-fork-gb01dfff"
_TAG_40 = "platterpus-fork-g9559c6f"
#: `.41`, round 48's build, approved by it, and `FORK_PIN` from its close.
_TAG_41 = "platterpus-fork-g178ed48"
#: `.42`, round 49's build under review, released after round 48 closed.
_TAG_42 = "platterpus-fork-g132256a"


def _argv(tag: str, **options: object) -> list[str]:
    return CyanripImpl(binary_path="cyanrip")._build_rip_argv(
        "/dev/sr0",
        unknown=False,
        cover_art="",
        max_retries=5,
        read_offset_override=667,
        ripper_build_tag=tag,
        **options,  # type: ignore[arg-type]  # keyword options of the builder, typed there
    )


# --- the gate --------------------------------------------------------------------


def test_only_28_to_42_are_listed_each_on_its_own_contracts_p1() -> None:
    assert fork_source.BUILD_TAGS_ACCEPTING_REREAD_TIME_LIMIT == frozenset(
        {
            _TAG_28,
            _TAG_29,
            _TAG_30,
            _TAG_31,
            _TAG_32,
            _TAG_33,
            _TAG_34,
            _TAG_35,
            _TAG_36,
            _TAG_37,
            _TAG_38,
            _TAG_39,
            _TAG_40,
            _TAG_41,
            _TAG_42,
        }
    )
    root = Path(__file__).resolve().parent.parent / "docs/handshake/inbound/artifacts"
    row = f"| none | `{REREAD_TIME_LIMIT_FLAG}` |"
    for name in (
        "round-37-lap-04-provider-contract-gef413b1.md",  # .28
        "round-38-lap-05-provider-contract-g2a06e064.md",  # .29
        "round-38-lap-12-provider-contract-g0c276fc.md",  # .30
        "round-39-lap-01-provider-contract-g6eacb8b.md",  # .31
        "round-40-lap-01-provider-contract-gbfe2766.md",  # .32
        "round-41-lap-01-provider-contract-g965ca8b.md",  # .33
        "round-41-lap-03-provider-contract-g3069c11.md",  # .34
        "round-42-lap-01-provider-contract-g11c2d91.md",  # .35
        "round-43-lap-05-provider-contract-g93422c9.md",  # .36
        "round-44-lap-05-provider-contract-g01fbb78.md",  # .37
        "round-45-lap-09-provider-contract-g43349d5.md",  # .38
        "round-46-lap-03-provider-contract-g8e710b4.md",  # .39 rebuilt
        "round-47-lap-01-provider-contract-g4a7b8a6.md",  # .40
        "round-48-lap-01-provider-contract-gb5be292.md",  # .41
        "round-48-lap-09-provider-contract-g153d790.md",  # .42
    ):
        path = root / name
        if contract_json_of(path) is not None:
            # `.37` on: read from its PROVIDER-CONTRACT.json, as our round 44 lap 2
            # S15 promised, not from the Markdown table beside it.
            assert REREAD_TIME_LIMIT_FLAG in contract_flags(path), name
        else:
            assert row in path.read_text(encoding="utf-8"), name
    # `.27`'s contract does not list it, which is why `.27` is not in the set.
    assert row not in (
        root / "round-36-lap-10-provider-contract-g580c46c.md"
    ).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "tag",
    [
        _TAG_28,
        _TAG_29,
        _TAG_30,
        _TAG_31,
        _TAG_32,
        _TAG_33,
        _TAG_34,
        _TAG_35,
        _TAG_36,
        _TAG_37,
        _TAG_38,
        _TAG_39,
        _TAG_40,
        _TAG_41,
        _TAG_30 + "-dirty",
    ],
)
def test_a_listed_build_is_sent_the_seconds_right_after_the_flag(tag: str) -> None:
    argv = _argv(tag, secure_rerip_matches=2, reread_time_limit_s=1457)
    index = argv.index(REREAD_TIME_LIMIT_FLAG)
    assert argv[index + 1] == "1457"
    assert argv.count(REREAD_TIME_LIMIT_FLAG) == 1


@pytest.mark.parametrize("tag", [_TAG_27, "platterpus-fork-gca0f097", "release", ""])
def test_no_other_build_is_sent_it(tag: str) -> None:
    assert REREAD_TIME_LIMIT_FLAG not in _argv(
        tag, secure_rerip_matches=2, reread_time_limit_s=1457
    )
    assert reread_time_limit_args_for_build(tag, 1457) == []


def test_no_limit_asked_sends_nothing_even_to_a_listed_build() -> None:
    assert REREAD_TIME_LIMIT_FLAG not in _argv(_TAG_30, secure_rerip_matches=2)


# --- the chokepoint's range and the -Z rule ---------------------------------------


@pytest.mark.parametrize("seconds", [1, REREAD_TIME_LIMIT_MAX_SECONDS])
def test_the_ends_of_the_options_range_are_sent(seconds: int) -> None:
    argv = _argv(_TAG_30, secure_rerip_matches=2, reread_time_limit_s=seconds)
    assert argv[argv.index(REREAD_TIME_LIMIT_FLAG) + 1] == str(seconds)


@pytest.mark.parametrize(
    "seconds", [0, -1, REREAD_TIME_LIMIT_MAX_SECONDS + 1, True, 1.5, "600"]
)
def test_a_value_outside_the_range_is_refused_not_dropped(seconds: object) -> None:
    """Refused for every build, listed or not: a caller error is a caller error,
    and a silent drop would read as a limit that was set."""
    for tag in (_TAG_30, ""):
        with pytest.raises(RipError, match="reread_time_limit_s"):
            _argv(tag, secure_rerip_matches=2, reread_time_limit_s=seconds)


def test_the_limit_without_z_is_refused_as_cyanrip_refuses_it() -> None:
    """`cyanrip@5cc1c6b:src/cyanrip_main.c:3414-3417`: exit 64 without -Z."""
    with pytest.raises(RipError, match="without -Z"):
        _argv(_TAG_30, secure_rerip_matches=0, reread_time_limit_s=600)


def test_the_range_is_the_options_own_int32() -> None:
    assert REREAD_TIME_LIMIT_MAX_SECONDS == 2**31 - 1


# --- the value -----------------------------------------------------------------


def _album(number: int, sectors: int | None, read: float | None) -> TrackResult:
    return TrackResult(
        number=number,
        start_sector=None if sectors is None else 1000,
        end_sector=None if sectors is None else 1000 + sectors - 1,
        extraction_elapsed_seconds=read,
    )


def test_one_value_for_the_pass_is_its_largest_track_budget_rounded_up() -> None:
    """Track 3 of the reference disc (21,853 sectors, read in 303.06 s) beside a
    track read slowly (75 s long, read in 900 s): max(1456.87, 1800) -> 1800, and
    track 3 alone -> ceil(1456.87) = 1457. No track is cut below its own budget."""
    albums = {3: _album(3, 21853, 303.06), 5: _album(5, 75 * 75, 900.0)}
    assert securing_pass_time_limit([3, 5], albums) == 1800
    assert securing_pass_time_limit([3], albums) == math.ceil(5 * 21853 / 75)


def test_a_track_without_a_stated_length_means_no_limit_for_the_pass() -> None:
    albums = {3: _album(3, 21853, 303.06), 5: _album(5, None, 900.0)}
    assert securing_pass_time_limit([3, 5], albums) is None
    assert securing_pass_time_limit([], albums) is None


# --- the album pass (2026-12-16, the owner's "Same limit on the album pass") -------


#: The damaged disc's TOC (Roots Music disc 1) is not committed; the reference
#: disc's is: its CTDB `toc` attribute, every start relative to track 1, plus 150.
_POLICE_STARTS = tuple(
    150 + n
    for n in (
        0, 14487, 28067, 49920, 72570, 90642, 109175, 128757, 145662, 159237,
        178332, 200862, 224510, 246527,
    )
)  # fmt: skip
_POLICE_LEAD_OUT = 150 + 268707


def test_the_tocs_lengths_are_each_tracks_sectors_over_75() -> None:
    lengths = toc_track_seconds(_POLICE_STARTS, _POLICE_LEAD_OUT)
    assert len(lengths) == 14
    assert lengths[2] == 21853 / 75, "track 3: 49920 - 28067 sectors"
    assert lengths[13] == (268707 - 246527) / 75


@pytest.mark.parametrize(
    ("offsets", "lead_out"),
    [((), 150), ((150, 150), 500), ((150, 300), 200), ((150, True), 500)],
)
def test_a_toc_that_is_not_increasing_whole_numbers_gives_no_lengths(
    offsets: tuple[int, ...], lead_out: int
) -> None:
    assert toc_track_seconds(offsets, lead_out) == ()


def test_the_album_pass_limit_is_5x_its_longest_track_rounded_up() -> None:
    """Rule 2's first term alone: the album pass has no read time of its own yet.
    Track 12 is the reference disc's longest, 23,648 sectors."""
    lengths = toc_track_seconds(_POLICE_STARTS, _POLICE_LEAD_OUT)
    longest = max(lengths)
    assert longest == (224510 - 200862) / 75
    assert album_pass_time_limit(range(1, 15), lengths) == math.ceil(5 * longest)
    assert album_pass_time_limit([3], lengths) == math.ceil(5 * 21853 / 75)


@pytest.mark.parametrize("tracks", [[], [0], [15], [True]])
def test_the_album_pass_limit_needs_every_tracks_length(tracks: list[int]) -> None:
    """No length for a track it reads (or no track) means no limit: the count
    alone bounds the pass, as before 2026-12-16, never another track's figure."""
    lengths = toc_track_seconds(_POLICE_STARTS, _POLICE_LEAD_OUT)
    assert album_pass_time_limit(tracks, lengths) is None
    assert album_pass_time_limit([1], ()) is None


def test_the_album_pass_limit_reaches_the_argv_through_the_chokepoint() -> None:
    """The album pass's value takes the same route as the securing pass's: sent
    after the flag to a listed build, nothing to an unlisted one, and refused
    without -Z rather than dropped."""
    limit = album_pass_time_limit(
        range(1, 15), toc_track_seconds(_POLICE_STARTS, _POLICE_LEAD_OUT)
    )
    assert limit == 1577
    argv = _argv(_TAG_38, secure_rerip_matches=2, reread_time_limit_s=limit)
    assert argv[argv.index(REREAD_TIME_LIMIT_FLAG) + 1] == "1577"
    assert REREAD_TIME_LIMIT_FLAG not in _argv(
        _TAG_27, secure_rerip_matches=2, reread_time_limit_s=limit
    )
    with pytest.raises(RipError):
        _argv(_TAG_38, secure_rerip_matches=0, reread_time_limit_s=limit)
