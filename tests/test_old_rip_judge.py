"""Check an old rip's decisions, one rule at a time (TASKS R204, ``old_rip/judge.py``).

Each verdict rule and each guard of the offset search is driven here with
numbers built by hand, so a rule that stopped applying fails on its own line,
and the wording of every verdict is held to the words the window shows.
"""

from __future__ import annotations

from pathlib import Path

from platterpus.accuraterip_crc import AccurateRipCrcs
from platterpus.accuraterip_db_answer import ArDbAnswer
from platterpus.adapters.accuraterip_db import DbarLookup, LookupState
from platterpus.ctdb.matching import CtdbTrackResult, TrackVerdict
from platterpus.old_rip.ar_sweep import SweepPoint
from platterpus.old_rip.check import OldRipCheck
from platterpus.old_rip.judge import (
    NOT_DETERMINED,
    NOT_IN_DATABASE,
    SHIFTED,
    VERDICTS,
    VERIFIED,
    WRONG,
    OffsetFinding,
    TrackJudgement,
    disc_verdict,
    find_offset,
    judge_track,
    offset_candidates,
)
from platterpus.old_rip.wording import disc_sentence, offset_sentence, track_line
from platterpus.parsers.accuraterip_dbar import DbarResponse, DbarTrack

CRCS = AccurateRipCrcs(v1=0x11111111, v2=0x22222222)


def found(*crcs: int, confidence: int = 9, complete: bool = True) -> DbarLookup:
    tracks = tuple(DbarTrack(confidence, crc, 0) for crc in crcs)
    response = DbarResponse(len(crcs), 1, 2, 3, tracks)
    return DbarLookup(LookupState.FOUND, responses=(response,), complete=complete)


def ctdb_track(
    verdict: TrackVerdict, offset: int | None = 0, confidence: int = 5
) -> CtdbTrackResult:
    return CtdbTrackResult(1, verdict, confidence=confidence, offset=offset)


def test_accuraterip_holding_v2_verifies_the_track_at_its_confidence() -> None:
    j = judge_track(
        1, CRCS, found(CRCS.v2, confidence=42), None, ctdb_in_database=False
    )
    assert (j.verdict, j.confidence, j.by) == (VERIFIED, 42, "AccurateRip")


def test_ctdb_alone_verifies_at_alignment_but_not_when_outvoted_or_shifted() -> None:
    absent = DbarLookup(LookupState.NOT_IN_DATABASE)
    ok = judge_track(
        1, CRCS, absent, ctdb_track(TrackVerdict.MATCH), ctdb_in_database=True
    )
    assert (ok.verdict, ok.by, ok.confidence) == (VERIFIED, "CTDB", 5)
    moved = judge_track(
        1,
        CRCS,
        absent,
        ctdb_track(TrackVerdict.MATCH, offset=12),
        ctdb_in_database=True,
    )
    assert moved.verdict != VERIFIED
    outvoted = CtdbTrackResult(
        1, TrackVerdict.MATCH, confidence=1, strongest_disagreeing=50, offset=0
    )
    assert (
        judge_track(1, CRCS, absent, outvoted, ctdb_in_database=True).verdict
        != VERIFIED
    )


def test_a_track_accuraterip_holds_a_different_checksum_for_is_wrong() -> None:
    j = judge_track(1, CRCS, found(0x33333333), None, ctdb_in_database=False)
    assert (j.verdict, j.by) == (WRONG, "AccurateRip")


def test_a_cut_short_reply_without_our_checksum_decides_nothing() -> None:
    j = judge_track(
        1, CRCS, found(0x33333333, complete=False), None, ctdb_in_database=False
    )
    assert j.verdict == NOT_DETERMINED
    assert "cut short" in j.reason


def test_neither_database_holding_the_disc_is_not_in_database() -> None:
    absent = DbarLookup(LookupState.NOT_IN_DATABASE)
    assert (
        judge_track(1, CRCS, absent, None, ctdb_in_database=False).verdict
        == NOT_IN_DATABASE
    )
    # CTDB holding it with no per-track answer is not "not in the database".
    assert (
        judge_track(1, CRCS, absent, None, ctdb_in_database=True).verdict
        == NOT_DETERMINED
    )


def test_a_failed_lookup_is_not_determined_with_its_reason() -> None:
    failed = DbarLookup(LookupState.FAILED, reason="network down")
    j = judge_track(1, CRCS, failed, None, ctdb_in_database=False)
    assert (j.verdict, j.reason) == (NOT_DETERMINED, "network down")


def test_a_track_in_the_finding_is_shifted() -> None:
    finding = OffsetFinding(30, (1,), 9, {1: CRCS}, {}, False)
    j = judge_track(
        1, CRCS, found(0x33333333), None, ctdb_in_database=False, shifted=finding
    )
    assert j.verdict == SHIFTED


def test_ctdb_agreeing_at_the_offset_shifts_the_track_too() -> None:
    finding = OffsetFinding(12, (), 0, {}, {}, True)
    j = judge_track(
        1,
        CRCS,
        None,
        ctdb_track(TrackVerdict.MATCH, offset=12),
        ctdb_in_database=True,
        shifted=finding,
    )
    assert (j.verdict, j.by) == (SHIFTED, "CTDB")


def test_one_track_alone_is_not_an_offset_on_a_many_track_disc() -> None:
    """One 32-bit coincidence must not move a whole disc."""
    # A million non-silent frames: v2's band is about 500,000 ± 4,600 carries,
    # so a value whose implied carries are tiny is outside it.
    point = SweepPoint(v1=0xABCDEF01, high=0, nonzero=1_000_000)
    lookup = found(0xABCDEF01, 0x0)
    sweep = [{40: point}, {40: SweepPoint(1, 0, 1_000_000)}]
    assert offset_candidates(sweep, lookup, None) == []
    sweep2 = [{40: point}, {40: SweepPoint(0x0, 0, 1_000_000)}]
    assert offset_candidates(sweep2, lookup, None) == [40]
    assert offset_candidates([{}, {}], lookup, 17) == [17]


def test_the_best_offset_is_the_one_most_tracks_match_exactly() -> None:
    a, b = AccurateRipCrcs(1, 2), AccurateRipCrcs(3, 4)
    lookup = found(2, 4)
    exact = {(1, 5): a, (2, 5): AccurateRipCrcs(0, 0), (1, 9): a, (2, 9): b}
    finding = find_offset(exact, [5, 9], lookup, 2, None)
    assert finding is not None
    assert (finding.offset, finding.tracks, finding.confidence) == (9, (1, 2), 9)
    assert find_offset({(1, 5): None, (2, 5): None}, [5], lookup, 2, None) is None


def _judged(verdict: str) -> TrackJudgement:
    nothing = ArDbAnswer("not_determined", reason="none")
    return TrackJudgement(1, None, nothing, nothing, None, verdict)


def test_the_disc_verdict_is_the_worst_track_and_never_an_empty_pass() -> None:
    assert disc_verdict([]) == NOT_DETERMINED
    assert disc_verdict([_judged(VERIFIED)] * 3) == VERIFIED
    assert (
        disc_verdict([_judged(VERIFIED), _judged(NOT_IN_DATABASE)]) == NOT_IN_DATABASE
    )
    assert disc_verdict([_judged(SHIFTED), _judged(NOT_DETERMINED)]) == SHIFTED
    assert disc_verdict([_judged(SHIFTED), _judged(WRONG)]) == WRONG
    assert VERDICTS == {VERIFIED, SHIFTED, WRONG, NOT_IN_DATABASE, NOT_DETERMINED}


def test_every_line_carries_a_mark_that_is_not_colour() -> None:
    lookup = found(CRCS.v2)
    for crc, verdict in ((CRCS.v2, VERIFIED), (0x9, WRONG)):
        judged = judge_track(1, CRCS, found(crc), None, ctdb_in_database=False)
        assert judged.verdict == verdict
        line = track_line(judged, "01.flac", None)
        assert line[0] in "✓⚠ⓘ"
    assert lookup.complete


def test_the_offset_sentence_says_which_way_and_what_the_copy_does() -> None:
    plus = offset_sentence(667)
    assert "+667 samples" in plus and "drops the first 667" in plus
    minus = offset_sentence(-30)
    assert "-30 samples" in minus and "adds 30 samples of silence at the start" in minus


def test_a_stopped_check_and_a_refused_one_say_so() -> None:
    assert "stopped" in disc_sentence(OldRipCheck(Path("/x"), cancelled=True))
    refused = disc_sentence(OldRipCheck(Path("/x"), problem="The folder is empty."))
    assert refused == "⚠ The folder is empty."
