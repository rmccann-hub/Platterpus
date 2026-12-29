# SPDX-License-Identifier: GPL-3.0-only
"""TASKS R528: what settles the place of a track the ripper may have moved.

CTDB's per-track match counts at any offset within CUETools' ±2939 samples, and a track
the ripper moved is moved by less than that, so its match alone proves the sound and not
the place. An independent review found that it cleared the doubt all the same: a track
320 samples out read `✓ CTDB (100)` and `Copy OK`.

The rows here come out of `match_tracks` itself, from the offsets that review measured
on our own build of `.42` (`132256ae`): track 5 moved by 320 samples, and in another rip
tracks 2 and 3 moved by 448 together.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any, Final

import pytest
from conftest import stop_window_threads
from hypothesis import given
from hypothesis import strategies as st
from PySide6.QtWidgets import QApplication
from test_ui_main_window import _make_window

from platterpus import track_place
from platterpus.adapters.ctdb_client import CtdbEntry
from platterpus.config import Config
from platterpus.ctdb.matching import (
    CtdbTrackResult,
    TrackVerdict,
    match_tracks,
    samples_from_the_others,
)
from platterpus.ctdb.track_wording import per_track_sentence
from platterpus.ctdb.verify import CtdbVerifyResult, Verdict
from platterpus.eac_log_export import render_eac_style_log
from platterpus.eac_track_verdict import MOVED_VERDICT
from platterpus.moved_track import MOVED_CODE
from platterpus.parsers.cyanrip_log import parse_cyanrip_log
from platterpus.parsers.rip_log import AccurateRipResult, RipLog, TrackResult
from platterpus.reconciled_verdict import reconcile_verdict
from platterpus.rip_health import CLEAN_HEALTH
from platterpus.rip_report import build_report
from platterpus.ui.main_window_helpers import FinishedLine, fidelity_summary
from platterpus.ui.track_results import STATUS_PLACE_IN_DOUBT, result_cells
from platterpus.uiscript.track_record_grading import eac_log_blocks

_LOG: Final[str] = (
    Path(__file__).parent / "fixtures" / "cyanrip_fork_dot42_moved_track.log"
).read_text(encoding="utf-8")
_IN_PLACE: Final[dict[int, int | None]] = {n: 0 for n in (1, 2, 3, 5)}
_MOVED: Final[dict[int, int | None]] = {**_IN_PLACE, 5: 320}


def _rows(
    offsets: Mapping[int, int | None], count: int = 6, confidence: int = 100
) -> tuple[CtdbTrackResult, ...]:
    """`match_tracks`'s own answer where one entry has each track at that offset;
    a track not named, or named with None, differs from the entry."""
    entry = CtdbEntry(
        crc=1, confidence=confidence, track_crcs=tuple(100 + n for n in range(count))
    )
    crcs = []
    for n in range(count):
        at = offsets.get(n + 1)
        crcs.append({0: 900 + n} | ({} if at is None else {at: 100 + n}))
    return match_tracks([entry], crcs, {})


def _answer(offsets: Mapping[int, int | None]) -> CtdbVerifyResult:
    return CtdbVerifyResult(
        Verdict.NO_MATCH, best_confidence=100, tracks=_rows(offsets)
    )


def _doubted(**fields: Any) -> RipLog:
    """The real rip of `test_moved_track.py`; track 5 is the one in doubt."""
    rip_log = parse_cyanrip_log(_LOG)
    if not fields:
        return rip_log
    return dataclasses.replace(
        rip_log,
        tracks=[
            dataclasses.replace(t, **fields) if t.number == 5 else t
            for t in rip_log.tracks
        ],
    )


def test_a_match_out_of_line_with_the_other_tracks_settles_nothing() -> None:
    """The reviewer's case, on every surface at once."""
    rip_log, answer = _doubted(), _answer(_MOVED)
    assert answer.tracks[4].verdict is TrackVerdict.MATCH  # the sound IS CTDB's
    away = "320 samples (7.3 ms) out of line with the disc's other tracks"

    report = build_report(rip_log, ctdb_result=answer)
    row = report["tracks"][4]
    assert row["place_in_doubt"] is True and row["place_settled_by"] is None
    assert row["place_ctdb_samples_away"] == 320
    assert row["proof"]["kind"] == "none"
    assert (
        f"CTDB has the same sound (confidence 100), but {away}"
        in (row["proof"]["line"])
    )
    (warning,) = [i for i in report["issues"] if i["code"] == MOVED_CODE]
    assert (
        f"CTDB has its sound {away}, so it most likely did move" in (warning["message"])
    )

    text = render_eac_style_log(rip_log, ctdb_result=answer)
    assert MOVED_VERDICT in "\n".join(eac_log_blocks(text)[5])
    assert "Track placement     : track(s) 5 may be" in text

    cells = result_cells(rip_log, answer.tracks)[5]
    assert cells.status.text == STATUS_PLACE_IN_DOUBT
    assert "✓" not in cells.verified.text
    assert away in cells.verified.tip and away in cells.status.tip


def test_a_match_in_line_with_the_other_tracks_settles_it_everywhere() -> None:
    """The mirror, on the same surfaces, at another pressing's shift too."""
    for shift in (0, -1176):
        rip_log = _doubted()
        answer = _answer({n: shift for n in _IN_PLACE})
        report = build_report(rip_log, ctdb_result=answer)
        row = report["tracks"][4]
        assert row["place_in_doubt"] is True  # the fact stays on the record
        assert row["place_settled_by"] == track_place.BY_CTDB, shift
        assert row["place_ctdb_samples_away"] == 0
        assert row["proof"]["kind"] == "ctdb"
        assert MOVED_CODE not in {i["code"] for i in report["issues"]}
        text = render_eac_style_log(rip_log, ctdb_result=answer)
        assert MOVED_VERDICT not in text and "Track placement" not in text
        cells = result_cells(rip_log, answer.tracks)[5]
        assert cells.status.text != STATUS_PLACE_IN_DOUBT
        assert cells.verified.text == "✓ CTDB (100)"


def test_a_track_without_a_doubt_is_judged_as_before() -> None:
    """Only a doubted track is asked for its place: track 3, out of line, still counts
    as CTDB's. Its place is CTDB's sentence to tell, not a fault of the ripper's."""
    rip_log = _doubted()
    answer = _answer({**_IN_PLACE, 3: 320})
    row = build_report(rip_log, ctdb_result=answer)["tracks"][2]
    assert row["proof"]["kind"] == "ctdb" and row["place_settled_by"] is None
    assert row["place_ctdb_samples_away"] is None


def _track(number: int, *, doubt: bool = False, **counts: int) -> TrackResult:
    return TrackResult(
        number=number, place_in_doubt=doubt, paranoia_counts=dict(counts)
    )


def _displaced(
    tracks: list[TrackResult], offsets: Mapping[int, int | None]
) -> dict[int, int | None]:
    rows = {r.track: r for r in _rows(offsets, count=len(tracks))}
    placed = track_place.placed_rows(rows, tracks)
    return {t.number: track_place.samples_away(placed[t.number]) for t in tracks}


def test_two_tracks_moved_together_do_not_settle_each_other() -> None:
    """The review's second case: 2 and 3 are both 448 out. 2 has a skip of its own and
    no drift, so no doubt; were it asked, 3 would be told it lies in its place."""
    tracks = [
        _track(1, SKIP=3, DRIFT=1),
        _track(2, SKIP=1),
        _track(3, doubt=True, DRIFT=1),
        *(_track(n) for n in (4, 5, 6)),
    ]
    at = {1: 0, 2: 448, 3: 448, 4: 0, 5: 0, 6: 0}
    assert _displaced(tracks, at)[3] == 448
    # The one other track CTDB has is the skipped one, moved as far: no witness.
    assert _displaced(tracks[:3], {2: 448, 3: 448})[3] is None
    # Nor do two in doubt, where they outnumber the one track that is sure.
    pair = [_track(1), _track(2, doubt=True), _track(3, doubt=True)]
    assert _displaced(pair, {1: 0, 2: 448, 3: 448}) == {1: None, 2: 448, 3: 448}


@pytest.mark.parametrize(
    ("offsets", "expected"),
    [
        ({1: 0, 2: 0, 3: 0}, 0),
        ({1: -30, 2: -30, 3: -30}, 0),
        ({1: -30, 2: -30, 3: 0}, 30),
        ({1: 0, 2: 7, 3: 0}, None),  # the others do not agree with each other
        ({3: 0}, 0),  # nobody to measure from: only an aligned match is a place
        ({3: 12}, None),
        ({1: 0, 2: 0}, None),  # CTDB has not this sound at all
    ],
)
def test_the_place_is_measured_from_the_other_tracks(
    offsets: dict[int, int | None], expected: int | None
) -> None:
    rows = _rows(offsets, count=3)
    assert samples_from_the_others(rows[2], rows) == expected


def test_the_strongest_submission_both_agree_with_decides() -> None:
    """A weak submission may have the track elsewhere, from another misread."""
    strong = CtdbEntry(crc=1, confidence=90, track_crcs=(100, 101, 102))
    weak = CtdbEntry(crc=2, confidence=3, track_crcs=(100, 101, 202))
    crcs = [{0: 100}, {0: 101}, {0: 900, 64: 102, 5: 202}]
    for entries in ([strong, weak], [weak, strong]):
        rows = match_tracks(entries, crcs, {})
        assert samples_from_the_others(rows[2], rows[:2]) == 64
        assert rows[2].offset == rows[2].places[0][1] == 64


def test_a_whole_disc_match_has_every_track_in_its_place() -> None:
    """An entry whose whole disc matches lists every track at the disc's offset, also
    where the submission is too old to hold a CRC per track."""
    old = CtdbEntry(crc=1, confidence=8)
    rows = match_tracks([old], [{0: 1}, {0: 2}], {0: -12})
    tracks = [_track(1), _track(2, doubt=True)]
    placed = track_place.placed_rows({r.track: r for r in rows}, tracks)
    assert track_place.settled_by(tracks[1], placed[2]) == track_place.BY_CTDB


def test_a_row_nobody_placed_settles_nothing() -> None:
    track, row = _track(5, doubt=True), _rows(_IN_PLACE)[4]
    assert track_place.settled_by(track, row) is None
    assert track_place.settled_by(track, row, repaired=True) == "ctdb_repair"
    assert track_place.settled_by(_track(5), row, repaired=True) is None


def test_accuraterip_settles_it_before_anything_else() -> None:
    match = AccurateRipResult(1, "accurately ripped", 128, "11111111")
    track = dataclasses.replace(_track(5, doubt=True), accuraterip_v1=match)
    assert track_place.settled_by(track, None, repaired=True) == "accuraterip"


def test_the_disc_line_says_which_track_is_out_of_line() -> None:
    said = per_track_sentence(_rows(_MOVED), 100)
    assert "track 5 agrees, but 320 samples out of line with the others" in said
    assert "out of line" not in per_track_sentence(_rows(_IN_PLACE), 100)
    # Another pressing: every track shifted alike is in line.
    assert "out of line" not in per_track_sentence(
        _rows({n: -30 for n in range(1, 7)}), 100
    )


def test_the_reconciled_line_does_not_rest_on_a_displaced_match() -> None:
    """AccurateRip contradicts track 5, as it does a moved track of a listed disc."""
    bad = {
        "accuraterip_v1": AccurateRipResult(1, "not found, bad rip", None, "9D8E7F60"),
        "accuraterip_v2": AccurateRipResult(2, "not found, bad rip", None, "6902BCF0"),
        "accuraterip_lookup": "Accurip:    disc found in database (max confidence: 200)",
    }
    rip_log = _doubted(**bad)
    in_place = reconcile_verdict(rip_log, _answer(_IN_PLACE))
    displaced = reconcile_verdict(rip_log, _answer(_MOVED))
    assert in_place is not None and "CTDB matches it" in in_place.text
    assert displaced is None or "CTDB matches it" not in displaced.text


# --- the finished line ---------------------------------------------------------------


@pytest.fixture()
def window(qapp: QApplication) -> Iterator[Any]:
    made = _make_window(qapp, config=Config(host_setup_prompted=True))
    yield made
    stop_window_threads(made)
    made.deleteLater()


def _clean(rip_log: RipLog) -> RipLog:
    """The same rip as if the bad spot had cost nothing but track 5's place."""
    return dataclasses.replace(
        rip_log,
        health_status=CLEAN_HEALTH,
        ripper_error_lines=(),
        ripper_error_lines_total=0,
        tracks=[
            dataclasses.replace(
                t,
                status="ripped successfully",
                paranoia_counts={} if t.number != 5 else {"DRIFT": 2},
            )
            for t in rip_log.tracks
        ],
    )


def test_the_status_line_counts_no_doubted_track_as_clean() -> None:
    line = fidelity_summary(_doubted(), expected_track_total=6)
    assert "2/6 tracks ripped cleanly" in line  # it read 3/6
    assert "Track 5 may be a few milliseconds out of place" in line
    assert "rip it again by itself" in line
    settled = fidelity_summary(_doubted(), expected_track_total=6, in_place=(5,))
    assert "3/6 tracks ripped cleanly" in settled and "out of place" not in settled


@pytest.mark.parametrize("in_place", [True, False])
def test_ctdbs_answer_rebuilds_the_finished_line_only_where_it_settles(
    window: Any, in_place: bool
) -> None:
    pane = window._rip_progress
    rip_log = _doubted()
    pane.set_rip_log(rip_log, disc_track_total=6)
    status = fidelity_summary(rip_log, expected_track_total=6)
    pane.set_status(status)
    window._finished_line = FinishedLine(rip_log, 6, False, None, "", status)
    assert "Track 5 may be" in status

    window._on_ctdb_verified(
        window._rip_generation, _answer(_IN_PLACE if in_place else _MOVED)
    )
    assert ("Track 5 may be" in pane.current_status()) is not in_place


def test_the_status_line_is_whole_where_the_place_is_all_there_is_to_say() -> None:
    line = fidelity_summary(_clean(_doubted()), expected_track_total=6)
    assert "5/6 tracks ripped cleanly. Track 5 may be" in line


# --- never raises --------------------------------------------------------------------

_ROWS: Final = st.builds(
    CtdbTrackResult,
    track=st.integers(0, 4),
    verdict=st.sampled_from(TrackVerdict),
    confidence=st.integers(0, 9),
    disagreeing_confidence=st.integers(0, 9),
    strongest_disagreeing=st.integers(0, 9),
    places=st.lists(
        st.tuples(st.integers(0, 2), st.integers(-3000, 3000)), max_size=3
    ).map(tuple),
)
_ODD: Final = st.one_of(st.none(), st.integers(), st.text(max_size=3), _ROWS)


@given(
    st.dictionaries(st.integers(0, 4), _ODD, max_size=5),
    st.lists(
        st.one_of(
            st.none(),
            st.builds(
                _track,
                st.integers(0, 4),
                doubt=st.booleans(),
                SKIP=st.integers(0, 2),
            ),
        ),
        max_size=5,
    ),
)
def test_placing_rows_never_raises_and_never_invents_a_settlement(
    rows: dict[int, object], tracks: list[TrackResult | None]
) -> None:
    placed = track_place.placed_rows(rows, tracks)
    assert placed.keys() == rows.keys()
    for track in tracks:
        row = placed.get(getattr(track, "number", -1))
        track_place.place_words(row)
        if track_place.settled_by(track, row) is not None:
            assert track is not None and track.place_in_doubt is True
            assert getattr(row, "displaced", None) == 0
