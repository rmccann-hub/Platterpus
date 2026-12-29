# SPDX-License-Identifier: GPL-3.0-only
"""TASKS R528: a track the ripper may have moved after a bad spot (the fork's US-113).

The log is a real one: our own build of `.42` (`132256ae`) ripping an imitated disc of
six tracks with one sector it cannot read, in the silence that ends track 4. Track 5
came out with 191 of its 270 frames out of place, and the log says of it `read with no
error reported`. Track 6 was right. The folder names were made neutral; no drive read
it, and none has shown the fault to us.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Final

import pytest
from hypothesis import given
from hypothesis import strategies as st

from platterpus import moved_track
from platterpus.ctdb.repair_types import RepairedTrack, RepairRecord, RepairStatus
from platterpus.ctdb.verify import CtdbVerifyResult, Verdict
from platterpus.eac_log_export import render_eac_style_log
from platterpus.eac_track_verdict import MOVED_VERDICT
from platterpus.parsers.cyanrip_log import parse_cyanrip_log
from platterpus.parsers.rip_log import AccurateRipResult, RipLog, TrackResult
from platterpus.rebuilt_record import rebuilt_record
from platterpus.rebuilt_track import RebuiltFrom
from platterpus.rip_report import build_report
from platterpus.track_record import RECORD_REPAIRED
from platterpus.ui.main_window_rip import _merge_shipped_track
from platterpus.ui.track_results import STATUS_PLACE_IN_DOUBT, result_cells
from platterpus.uiscript.track_record_grading import eac_log_blocks

_LOG: Final[str] = (
    Path(__file__).parent / "fixtures" / "cyanrip_fork_dot42_moved_track.log"
).read_text(encoding="utf-8")
_DOT42: Final[str] = "cyanrip 0.9.4-rc3+platterpus.42"
_FOUND: Final[str] = "Accurip:    disc found in database (max confidence: 200)"


def _doubted(text: str) -> list[int]:
    return [t.number for t in parse_cyanrip_log(text).tracks if t.place_in_doubt]


def _warnings(rip_log: RipLog) -> list[dict[str, Any]]:
    found = build_report(rip_log)["issues"]
    return [i for i in found if i["code"] == moved_track.MOVED_CODE]


def _with_track5(**fields: Any) -> RipLog:
    """The real rip, with track 5's own record changed."""
    rip_log = parse_cyanrip_log(_LOG)
    return dataclasses.replace(
        rip_log,
        tracks=[
            dataclasses.replace(t, **fields) if t.number == 5 else t
            for t in rip_log.tracks
        ],
    )


def _matched() -> dict[str, object]:
    return {
        "accuraterip_v1": AccurateRipResult(1, "accurately ripped", 128, "11111111"),
        "accuraterip_v2": AccurateRipResult(2, "accurately ripped", 200, "22222222"),
        "accuraterip_lookup": _FOUND,
    }


def test_the_moved_track_of_a_real_log_is_the_one_in_doubt() -> None:
    assert "Track 5 read with no error reported." in _LOG  # the ripper's own word
    assert _doubted(_LOG) == [5]
    (warning,) = _warnings(parse_cyanrip_log(_LOG))
    assert warning["severity"] == "warning"
    for words in (
        "track 5: after a spot the drive cannot read",
        "a few milliseconds",
        "no database confirms its place",
        "Ripping it again by itself settles it",
    ):
        assert words in warning["message"], words
    rows = build_report(parse_cyanrip_log(_LOG))["tracks"]
    assert [r["place_in_doubt"] for r in rows] == [r["number"] == 5 for r in rows]


def test_every_surface_says_it_and_none_calls_the_track_fine() -> None:
    rip_log = parse_cyanrip_log(_LOG)
    block = eac_log_blocks(render_eac_style_log(rip_log))[5]
    assert MOVED_VERDICT in "\n".join(block) and "Copy OK" not in "\n".join(block)
    cell = result_cells(rip_log)[5].status
    assert cell.text == STATUS_PLACE_IN_DOUBT
    assert "Ripping it again by itself settles it" in cell.tip
    assert "The ripper reported: “ripped successfully”" in cell.tip
    # The mirror: the track after it, which the ripper gave no such count.
    assert MOVED_VERDICT not in "\n".join(
        eac_log_blocks(render_eac_style_log(rip_log))[6]
    )
    assert result_cells(rip_log)[6].status.text != STATUS_PLACE_IN_DOUBT


@pytest.mark.parametrize(
    ("build", "doubted"),
    [
        ("+platterpus.41", [5]),
        ("+platterpus.42", [5]),
        ("+platterpus.43", []),
        ("+platterpus.44", []),
        ("+platterpus.100", []),
        ("", [5]),  # upstream's: every build has the fault
    ],
)
def test_the_doubt_ends_with_the_build_that_cures_it(
    build: str, doubted: list[int]
) -> None:
    text = _LOG.replace("+platterpus.42", build)
    assert _doubted(text) == doubted


def test_a_database_match_or_a_repair_ends_the_doubt_on_every_surface() -> None:
    rip_log = _with_track5(**_matched())
    assert rip_log.tracks[4].place_in_doubt is True  # the fact stays on the record
    assert _warnings(rip_log) == []
    assert MOVED_VERDICT not in render_eac_style_log(rip_log)
    assert result_cells(rip_log)[5].status.text != STATUS_PLACE_IN_DOUBT
    # CTDB's per-track answer, which settles it on a condition, is
    # `test_track_place.py`'s.


@pytest.mark.parametrize("checked_again", [True, False])
def test_a_ctdb_repair_ends_the_doubt_too(checked_again: bool) -> None:
    """The repair put CTDB's own samples in the file, whatever the read had."""
    rip_log = parse_cyanrip_log(_LOG)
    row = RepairedTrack(
        track=5,
        path="/music/05.flac",
        original_kept_as="/music/05.flac.before-ctdb-repair",
        samples_corrected=6,
        pcm_crc32_before=0xE0036697,
        pcm_crc32_after=0xC96464AB,
        ctdb_crc_expected=0x1CB564CC,
        ctdb_crc_after=0x1CB564CC,
        accuraterip_v1_after=0x134C0B9D,
        accuraterip_v2_after=0xBCF4E815,
    )
    record = RepairRecord(
        RepairStatus.REPAIRED, entry_id="32115", confidence=1416, tracks=(row,)
    )
    after = CtdbVerifyResult(
        verdict=Verdict.MATCH, confidence=1416, best_confidence=1416
    )
    answer = CtdbVerifyResult(
        verdict=Verdict.MATCH,
        confidence=1416,
        best_confidence=1416,
        repair=record,
        after_repair=after if checked_again else None,
    )
    found = build_report(rip_log, ctdb_result=answer)
    assert found["tracks"][4]["place_in_doubt"] is True
    assert found["tracks"][4]["record"]["kind"] == RECORD_REPAIRED
    assert moved_track.MOVED_CODE not in {i["code"] for i in found["issues"]}
    assert MOVED_VERDICT not in render_eac_style_log(rip_log, ctdb_result=answer)
    cell = result_cells(rip_log, (), answer)[5].status
    assert cell.text != STATUS_PLACE_IN_DOUBT


def test_a_track_accuraterip_contradicts_is_told_the_likely_reason() -> None:
    """A moved track of a listed disc is one AccurateRip matches nothing of."""
    rip_log = _with_track5(
        accuraterip_v1=AccurateRipResult(1, "not found, bad rip", None, "9D8E7F60"),
        accuraterip_v2=AccurateRipResult(2, "not found, bad rip", None, "6902BCF0"),
        accuraterip_lookup=_FOUND,
    )
    cell = result_cells(rip_log)[5].status
    assert cell.text == "⚠ Differs from AccurateRip"
    assert "Possibly: track 5: after a spot the drive cannot read" in cell.tip
    assert MOVED_VERDICT in render_eac_style_log(rip_log)
    assert len(_warnings(rip_log)) == 1


def _track(number: int, **counts: int) -> TrackResult:
    return TrackResult(number=number, paranoia_counts=dict(counts))


@pytest.mark.parametrize(
    ("counts", "places"),
    [
        ({1: {"SKIP": 1}, 2: {"DRIFT": 1}}, [1]),
        # The drift can come out two tracks later.
        ({1: {"SKIP": 1}, 2: {}, 3: {"DRIFT": 2}}, [2]),
        # Before the bad spot, or in the same track only: no doubt about it.
        ({1: {"DRIFT": 3}, 2: {"SKIP": 1}}, []),
        ({1: {"SKIP": 1, "DRIFT": 1}}, []),
        # Neither count alone, and a count of 0 is none.
        ({1: {"SKIP": 1}, 2: {"SKIP": 9}}, []),
        ({1: {}, 2: {"DRIFT": 1}}, []),
        ({1: {"SKIP": 0}, 2: {"DRIFT": 1}}, []),
        ({1: {"SKIP": 1}, 2: {"DRIFT": 0}}, []),
        # Read again by itself: a run of one track.
        ({5: {"DRIFT": 2}}, []),
        ({}, []),
    ],
)
def test_the_rule_reads_an_earlier_skip_and_the_tracks_own_drift(
    counts: dict[int, dict[str, int]], places: list[int]
) -> None:
    tracks = [_track(number, **of_it) for number, of_it in counts.items()]
    assert moved_track.in_doubt(tracks, _DOT42) == set(places)


#: Our build of `.42` on the same disc, told to stop track 4 while it read the bad
#: spot. Track 5 came out with the same 191 frames out of place.
_STOPPED: Final[str] = (
    Path(__file__).parent / "fixtures" / "cyanrip_fork_dot42_stopped_then_moved.log"
).read_text(encoding="utf-8")


def test_a_track_you_stopped_counts_as_the_one_with_the_bad_spot() -> None:
    """It has no counts of its own, and track 5 then read ``Copy OK``."""
    rip_log = parse_cyanrip_log(_STOPPED)
    assert rip_log.tracks_not_read_whole == (4,)
    assert not any(t.paranoia_counts.get("SKIP") for t in rip_log.tracks)
    assert _doubted(_STOPPED) == [5]
    assert MOVED_VERDICT in "\n".join(eac_log_blocks(render_eac_style_log(rip_log))[5])


@pytest.mark.parametrize(
    ("stopped", "disc", "places"),
    [
        ((2,), {"SKIP": 3}, [2]),  # a skip no track holds: track 2's
        ((2,), None, [2]),  # the log ends before the disc's counts
        ((2,), {}, [2]),
        ((2,), {"SKIP": 0, "DRIFT": 1}, []),  # the disc had no skip at all
        ((2,), {"DRIFT": 1}, []),
        ((4,), {"SKIP": 3}, []),  # stopped after the track with the drift
        ((), {"SKIP": 3}, []),  # none stopped: a pass read again, say
    ],
)
def test_a_stopped_track_is_judged_by_the_discs_total(
    stopped: tuple[int, ...], disc: dict[str, int] | None, places: list[int]
) -> None:
    tracks = [_track(1), _track(3), _track(3, DRIFT=1)]
    tracks[2] = dataclasses.replace(tracks[2], number=4 if stopped != (4,) else 3)
    found = moved_track.in_doubt(tracks, _DOT42, stopped=stopped, disc_counts=disc)
    assert found == set(places)


def test_a_skip_that_is_another_tracks_own_is_not_the_stopped_ones() -> None:
    """Track 2 stopped; the one skip is track 4's, after the drift of track 3."""
    tracks = [_track(1), _track(3, DRIFT=1), _track(4, SKIP=1)]
    found = moved_track.in_doubt(
        tracks, _DOT42, stopped=(2,), disc_counts={"SKIP": 1, "DRIFT": 1}
    )
    assert found == set()


def test_a_track_ripped_again_by_itself_answers_for_itself() -> None:
    """The kept read's doubt replaces the first read's, whichever way round."""
    doubted = parse_cyanrip_log(_LOG).tracks[4]
    alone = dataclasses.replace(doubted, place_in_doubt=False, copy_crc="0A0B0C0D")
    assert _merge_shipped_track(doubted, alone, {5: True}).place_in_doubt is False
    assert _merge_shipped_track(alone, doubted, {5: True}).place_in_doubt is True
    # The first read stays: so does what is known of it.
    assert _merge_shipped_track(doubted, None, {}).place_in_doubt is True


#: What a track's record says of the track or the disc, which a second read of it does
#: not change. Everything else is of ONE read, and must go when the read goes.
_NOT_OF_THE_READ: Final[frozenset[str]] = frozenset(
    {
        "number",
        "filename",
        "pre_emphasis",
        "accuraterip_lookup",
        "start_sector",
        "end_sector",
        "read_start_sector",
        "pregap_sectors",
        "pregap_start_lsn",
        "pregap_state",
        "pregap_unknown_reason",
        "pregap_length_frames",
        "pregap_source",
        "pregap_search_frames",
        "pregap_search",
        "pregap_reread",
        "pregap_undecided_frames",
        "pregap_peak",
        "filtered",
        "ripper_cover_art",
        "appended_silence_frames",
        "appended_silence_samples",
        "prepended_silence_frames",
        "prepended_silence_samples",
        "data_crc32",
        "data_sector_edc",
        "disc_isrc",
        "disc_isrc_state",
        "disc_isrc_reason",
        "session_gap",
        # Facts of the re-reading itself, which the merge writes from its own record.
        "first_pass_reread",
        "kept_read_pass",
        "secure_rerip_converged",
        "secure_rerip_agreement",
        "secure_rerip_kept_read",
        "secure_rerip_limit_stop",
        "secure_rerip_ar_overrule",
    }
)


def test_every_fact_of_a_read_is_replaced_with_the_read() -> None:
    """The family: `filled_in` (R527) had stayed behind with the first read.

    Each field gets a value of its own on the two records, so a field nobody thought
    of fails here until it is replaced or named above as a fact of the track.
    """
    fields = [f.name for f in dataclasses.fields(TrackResult)]
    of_the_read = [name for name in fields if name not in _NOT_OF_THE_READ]
    assert len(of_the_read) >= 20 and set(fields) > _NOT_OF_THE_READ
    first = TrackResult(number=5, **dict.fromkeys(of_the_read, "first"))  # type: ignore[arg-type]  # told apart by value
    second = TrackResult(
        number=5,
        **{  # type: ignore[arg-type]  # told apart by value; the counts are copied as a dict
            name: {"READ": 1} if name == "paranoia_counts" else "second"
            for name in of_the_read
        },
    )
    merged = _merge_shipped_track(first, second, {5: True})
    left = [name for name in of_the_read if getattr(merged, name) == "first"]
    assert left == []


def test_a_rebuilt_track_carries_no_doubt_of_the_reads_it_came_from() -> None:
    """It is kept only when AccurateRip verifies it, so its place is proved."""
    kept = parse_cyanrip_log(_LOG).tracks[4]
    match = AccurateRipResult(1, "accurately ripped", 128, "11111111")
    rebuilt = rebuilt_record(
        kept, bytes(4), v1=match, v2=match, source=RebuiltFrom(reads=3, mixes=1)
    )
    assert kept.place_in_doubt is True and rebuilt.place_in_doubt is False


_ANY: Final = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(),
    st.text(max_size=5),
    st.dictionaries(
        st.sampled_from(["SKIP", "DRIFT", "READ"]),
        st.one_of(st.none(), st.booleans(), st.integers(), st.text(max_size=3)),
    ),
)


@given(
    st.lists(st.tuples(_ANY, _ANY), max_size=6),
    st.text(max_size=40),
    st.lists(st.integers(-1, 9), max_size=3),
    _ANY,
)
def test_the_rule_never_raises_and_names_only_tracks_it_was_given(
    rows: list[tuple[object, object]], version: str, stopped: list[int], disc: object
) -> None:
    tracks = [SimpleNamespace(number=n, paranoia_counts=c) for n, c in rows]
    found = moved_track.in_doubt(
        [*tracks, object()], version, stopped=stopped, disc_counts=disc
    )
    assert found <= set(range(len(tracks)))


@given(_ANY, _ANY, st.booleans(), _ANY)
def test_the_sentence_is_said_only_of_a_doubt_nothing_settles(
    number: object, doubt: object, settled: bool, away: object
) -> None:
    said = moved_track.finding(number, doubt, settled=settled, samples_away=away)
    assert (said is not None) == (doubt is True and not settled)
