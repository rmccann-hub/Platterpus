"""Tests for *Not verified: unreadable on this drive* (TASKS R49).

**Where the shapes come from.** The owner's Full acceptance run of 2026-12-14
(`.38`, 0.7.137), its damaged disc's secure re-read: the album pass read
track 18 five times in 41,920.89 s (`Elapsed:`, 11:38:40), no two alike
(`6962A0CB`, `75DAF096`, `7E1424E2`, `181B00F5`, kept `64E7E247`), and the
record's counters say 13,838 skips over every read while the log's own count,
for one read, says 2,939; the re-reads stopped at the repeat limit of 5. Track
14 of the same rip read five times, none alike, with no skip in any pass; track
12 had none in the album pass and two in the securing pass's re-read. The
numbers are copied from that report; the report itself is a run artifact, not
committed here (it is 6.9 MB and carries the owner's paths).
"""

from __future__ import annotations

from dataclasses import replace
from typing import Final

from hypothesis import given
from hypothesis import strategies as st

from platterpus.eac_log_export import render_eac_style_log
from platterpus.eac_track_verdict import status_line
from platterpus.other_reads import OtherRead
from platterpus.parsers.rip_log import AccurateRipResult, RipLog, TrackResult
from platterpus.reread_limit import RereadLimitStop
from platterpus.rip_report import build_report
from platterpus.ui.main_window_helpers import fidelity_summary
from platterpus.ui.track_results import result_cells
from platterpus.unreadable_track import (
    BOUND_CHASE_TIME,
    BOUND_REPEAT_LIMIT,
    BOUND_SECURING_PASS,
    BOUND_TIME_LIMIT,
    judge,
    unreadable_tracks,
)
from platterpus.unreadable_words import (
    CELL_TEXT,
    COUNTED_EVERY_READ,
    COUNTED_ONE_READ,
    EAC_VERDICT,
    ISSUE_UNREADABLE,
    VERDICT,
    report_block,
    status_clause,
)

_LOOKUP: Final[str] = "disc found in database (max confidence: 28)"
_NOT_FOUND: Final[str] = "not found, either a new pressing, or bad rip"


def _damaged(number: int = 18, **fields: object) -> TrackResult:
    """Track 18 as the 2026-12-14 album pass's log states it."""
    track = TrackResult(
        number=number,
        filename=f"{number:02d} - Streets of Laredo.flac",
        copy_crc="64E7E247",
        status="ripped with errors",
        rip_count=5,
        secure_rerip_converged=False,
        secure_rerip_limit_stop=RereadLimitStop(
            "repeat_limit", repeat_limit_reads=5, reads=5
        ),
        other_reads=tuple(
            OtherRead("read", crc, crc=crc, count=1)
            for crc in ("6962A0CB", "75DAF096", "7E1424E2", "181B00F5")
        ),
        extraction_elapsed_seconds=41920.89,
        paranoia_counts={"READ": 735919, "SKIP": 2939},
        accuraterip_v1=AccurateRipResult(1, _NOT_FOUND, None, "84915B3F"),
        accuraterip_v2=AccurateRipResult(2, _NOT_FOUND, None, "60E83B34"),
        accuraterip_lookup=_LOOKUP,
        start_sector=242462,
        end_sector=262524,
    )
    return replace(track, **fields)  # type: ignore[arg-type]  # test overrides by name


def _row(skips: int, *crcs: str, read_errors: int = 0, **fields: object) -> dict:
    """A `disc.error_positions` row whose counters were read (schema v53)."""
    row: dict[str, object] = {
        "state": "read",
        "skips": skips,
        "read_errors": read_errors,
        "counts_from": "counters",
        "audio_ripped": True,
        "distinct_reads": [
            {"eac_crc": crc, "count": 1, "kept": i == len(crcs) - 1}
            for i, crc in enumerate(crcs)
        ],
    }
    row.update(fields)
    return row


_ALBUM_18: Final[dict] = _row(
    13838, "6962A0CB", "75DAF096", "7E1424E2", "181B00F5", "64E7E247"
)


# --- the verdict, on the run's own numbers -----------------------------------------


def test_track_18_of_the_damaged_disc_is_unreadable_with_every_read_said() -> None:
    """The case the row was written for: five reads, none alike, no read
    verified, 13,838 skips by paranoia's counters, stopped at the repeat limit.
    The count is the counter's (every read), not the log's 2,939 (one read)."""
    verdict = judge(_damaged(), album_row=_ALBUM_18)

    assert verdict is not None
    assert [kind for kind, _ in verdict.bounds] == [BOUND_REPEAT_LIMIT]
    (album,) = verdict.passes
    assert (album.reads, album.skips, album.read_errors) == (5, 13838, 0)
    assert album.counted == COUNTED_EVERY_READ
    assert [r.crc for r in album.seen if r.kept] == ["64E7E247"]
    assert verdict.sentence == (
        "Not verified: unreadable on this drive. The album pass read it 5 times in "
        "11:38:40 (cyanrip times a track's reads together, not each read): "
        "6962A0CB, 75DAF096, 7E1424E2, 181B00F5, 64E7E247 (kept); paranoia counted "
        "13,838 skips and 0 hard read errors over every read. Stopped: the album "
        "pass's re-reads at the repeat limit of 5 reads."
    )


def test_reads_that_differ_with_nothing_counted_are_not_called_unreadable() -> None:
    """Track 14 of 2026-12-14: ten reads, none alike, no skip and no read error
    in either pass. The drive returned audio it never flagged; calling that
    unreadable would claim a failure nobody measured. It keeps the existing
    "re-reads did not converge"."""
    track = _damaged(14, paranoia_counts={"READ": 9, "SKIP": 0})
    retried = {"track": 14, "reripped_z": 2, "converged": False, "replaced": False}

    assert (
        judge(track, album_row=_row(0, "A"), securing_row=_row(0, "B"), retried=retried)
        is None
    )


def test_a_skip_in_the_securing_passs_reread_alone_is_enough() -> None:
    """Track 12 of 2026-12-14: the album pass counted none, the securing pass's
    re-read (not kept) counted two. Both passes are said, the securing pass's
    reads unmarked, since the file holds the album pass's."""
    retried = {"track": 12, "reripped_z": 2, "converged": False, "replaced": False}
    verdict = judge(
        _damaged(12, paranoia_counts={"SKIP": 0}),
        album_row=_row(0, "6A6B9F19", "C2BE9E15"),
        securing_row=_row(2, "9F8D3BC9", "0028C3FE"),
        retried=retried,
    )

    assert verdict is not None
    assert [kind for kind, _ in verdict.bounds] == [
        BOUND_REPEAT_LIMIT,
        BOUND_SECURING_PASS,
    ]
    album, securing = verdict.passes
    assert (album.skips, securing.skips) == (0, 2)
    assert not any(r.kept for r in securing.seen)
    assert "The securing pass read it 2 times: 9F8D3BC9, 0028C3FE;" in verdict.sentence


def test_a_securing_pass_stopped_mid_track_says_so() -> None:
    """Track 18's securing pass of 2026-12-14 was stopped in its second read."""
    verdict = judge(
        _damaged(),
        album_row=_ALBUM_18,
        securing_row=_row(3566, "AC930CAF", audio_ripped=False),
    )

    assert verdict is not None
    assert (
        "The securing pass read it 1 time and stopped before it finished the track"
        in verdict.sentence
    )


def test_without_a_record_the_logs_count_for_one_read_is_used_and_said() -> None:
    verdict = judge(_damaged())

    assert verdict is not None
    (album,) = verdict.passes
    assert (album.skips, album.counted) == (2939, COUNTED_ONE_READ)
    assert "in the one read its log counted" in verdict.sentence
    assert "64E7E247 (kept)" in verdict.sentence


def test_a_stop_at_our_time_limit_is_named_as_ours() -> None:
    stop = RereadLimitStop("time_limit", time_limit_seconds=83842, reads=2)
    verdict = judge(_damaged(secure_rerip_limit_stop=stop), album_row=_ALBUM_18)

    assert verdict is not None
    assert verdict.bounds == (
        (
            BOUND_TIME_LIMIT,
            "the album pass's re-reads at Platterpus's time limit of 83,842 s",
        ),
    )


def test_the_album_pass_own_time_limit_is_a_bound_it_reached() -> None:
    """2026-12-16 (the owner's "Same limit on the album pass"): Archival Exact's
    album pass sends the time limit too, so its OWN -Z loop can stop there. The
    line it prints, read by the parser, is a bound the verdict counts and names
    as the album pass's: one read in 2.4 hours of a 4.5-minute track whose
    limit is 5 x its length, with paranoia's skips counted."""
    from platterpus.parsers.cyanrip_log import secure_rerip_limit_stop

    stop = secure_rerip_limit_stop(
        "Done; (time limit of 1338 s reached after 1 read; at most 1 read agreed)"
    )
    assert stop is not None and stop.kind == "time_limit", "floor: the parser read it"
    track = _damaged(secure_rerip_limit_stop=stop, rip_count=1, other_reads=())
    verdict = judge(track, album_row=_row(2076, "64E7E247"))

    assert verdict is not None
    assert verdict.bounds == (
        (
            BOUND_TIME_LIMIT,
            "the album pass's re-reads at Platterpus's time limit of 1,338 s",
        ),
    )


def test_our_time_limit_with_nothing_counted_is_our_limit_not_the_disc() -> None:
    """eac_track_verdict's rule: a stop at OUR limit is not a finding about the
    disc. Without a skip or a read error there is nothing to call unreadable."""
    stop = RereadLimitStop("time_limit", time_limit_seconds=600, reads=2)
    track = _damaged(secure_rerip_limit_stop=stop, paranoia_counts={"SKIP": 0})

    assert judge(track, album_row=_row(0, "A", "B")) is None


def test_the_chases_reads_are_each_timed_and_its_budget_named() -> None:
    """The chase times each single read itself, so each read's time is given."""
    retried = {
        "track": 18,
        "reripped_z": 0,
        "converged": False,
        "replaced": False,
        "verified_read_chase": {
            "outcome": "no_read_verified",
            "stopped_reason": "time_budget",
            "time_budget_seconds": 1340.0,
            "attempt_limit": 5,
            "kept_attempt": None,
            "attempts": [
                {"attempt": 1, "eac_crc": "1A2B3C4D", "seconds": 812.5, "kept": False},
                {"attempt": 2, "eac_crc": "5E6F7081", "seconds": 640.0, "kept": False},
            ],
        },
    }
    verdict = judge(_damaged(), album_row=_ALBUM_18, retried=retried)

    assert verdict is not None
    assert BOUND_CHASE_TIME in [kind for kind, _ in verdict.bounds]
    chase = verdict.passes[-1]
    assert [r.seconds for r in chase.seen] == [812.5, 640.0]
    assert "1A2B3C4D (0:13:32), 5E6F7081 (0:10:40)" in verdict.sentence
    assert "the verified-read chase at its time budget of 1,340 s" in verdict.sentence


# --- never over a verified, repaired or single-read track ---------------------------


def test_a_track_accuraterip_verifies_is_never_unreadable() -> None:
    verified = AccurateRipResult(2, "accurately ripped", 29, "60E83B34")
    assert judge(_damaged(accuraterip_v2=verified), album_row=_ALBUM_18) is None


def test_a_repaired_track_and_a_data_track_are_never_unreadable() -> None:
    assert judge(_damaged(), album_row=_ALBUM_18, repaired=True) is None
    assert judge(_damaged(status="data track ripped"), album_row=_ALBUM_18) is None


def test_a_single_read_that_no_reread_followed_is_not_unreadable() -> None:
    """No bound ended any re-reads: there were none. Not verified, and not this."""
    track = _damaged(secure_rerip_limit_stop=None, secure_rerip_converged=None)
    assert judge(track, album_row=_ALBUM_18) is None


# --- every surface says it the same way ----------------------------------------------


def _block() -> dict:
    return {"state": "read", "tracks": [{"number": 18, **_ALBUM_18}]}


def test_the_report_carries_the_block_and_the_warning() -> None:
    log = RipLog(log_creator="cyanrip 0.9.4-rc3+platterpus.38", tracks=(_damaged(),))
    report = build_report(log, disc={"error_positions": _block()})

    (track,) = report["tracks"]
    block = track["unreadable_on_this_drive"]
    assert block["verdict"] == VERDICT
    assert block["passes"][0]["skips"] == 13838
    assert block["passes"][0]["seconds"] == 41920.89
    assert block["stopped"] == [
        {
            "by": "repeat_limit",
            "words": "the album pass's re-reads at the repeat limit of 5 reads",
        }
    ]
    issues = [i for i in report["issues"] if i["code"] == ISSUE_UNREADABLE]
    assert issues == [
        {
            "severity": "warning",
            "code": ISSUE_UNREADABLE,
            "message": f"track 18: {block['sentence']}",
        }
    ]


def test_a_track_it_does_not_apply_to_reads_null_in_the_report() -> None:
    clean = TrackResult(number=1, copy_crc="1A2B3C4D", status="ripped successfully")
    report = build_report(RipLog(tracks=(clean,)))
    assert report["tracks"][0]["unreadable_on_this_drive"] is None


def test_the_eac_layout_log_prints_the_row_and_the_verdict() -> None:
    log = RipLog(log_creator="cyanrip 0.9.4-rc3+platterpus.38", tracks=(_damaged(),))
    text = render_eac_style_log(log, error_positions=_block())
    block = text.split("Track 18", 1)[1].split("\n\n\n", 1)[0].splitlines()

    row = next(line for line in block if line.startswith("     Unreadable: "))
    assert "13,838 skips" in row and "11:38:40" in row
    verdict_line = block[block.index(row) + 1]
    assert verdict_line == f"     {EAC_VERDICT}"
    assert "Copy OK" not in "\n".join(block)


def test_the_eac_verdict_takes_the_line_and_never_says_ok() -> None:
    for skips in (True, False):
        line = status_line(
            "ripped successfully",
            reproducible=False,
            unverified_skips=skips,
            unreadable=True,
        )
        assert line == EAC_VERDICT
        assert "OK" not in line.split()


def test_the_track_table_says_it_with_a_mark_and_every_read_in_the_tooltip() -> None:
    log = RipLog(tracks=(_damaged(),))
    cells = result_cells(log, error_positions=_block())

    status = cells[18].status
    assert status.text == CELL_TEXT
    assert status.text.startswith("⚠")
    assert status.tip.startswith(f"{VERDICT}.")
    assert "13,838 skips" in status.tip
    # Without the record's block the table still decides, from the log alone.
    assert result_cells(log)[18].status.text == CELL_TEXT


def test_the_status_line_names_the_tracks_and_is_never_clean() -> None:
    log = RipLog(log_creator="cyanrip 0.9.4", tracks=(_damaged(),))
    line = fidelity_summary(log, unreadable=(18,))

    assert status_clause((18,)) in line
    assert "⚠ Not verified: unreadable on this drive: track 18." in line
    assert status_clause((12, 18)) == (
        " ⚠ Not verified: unreadable on this drive: tracks 12, 18."
    )
    assert status_clause(()) == ""


def test_a_repair_confirmed_later_takes_the_track_out_of_the_line() -> None:
    log = RipLog(log_creator="cyanrip 0.9.4", tracks=(_damaged(),))
    line = fidelity_summary(log, unreadable=(18,), repaired=(18,))
    assert "unreadable on this drive" not in line


# --- never raises --------------------------------------------------------------------

_JSON = st.recursive(
    st.none()
    | st.booleans()
    | st.integers(-5, 10**6)
    | st.floats()
    | st.text(max_size=8),
    lambda inner: (
        st.lists(inner, max_size=4)
        | st.dictionaries(st.text(max_size=12), inner, max_size=5)
    ),
    max_leaves=16,
)
_ROW_KEYS = st.sampled_from(
    [
        "state",
        "skips",
        "read_errors",
        "counts_from",
        "distinct_reads",
        "audio_ripped",
        "number",
    ]
)
_ENTRY_KEYS = st.sampled_from(
    ["track", "reripped_z", "converged", "replaced", "verified_read_chase"]
)


@given(
    st.dictionaries(_ROW_KEYS, _JSON, max_size=6),
    st.dictionaries(_ROW_KEYS, _JSON, max_size=6),
    st.dictionaries(_ENTRY_KEYS, _JSON, max_size=5),
    st.one_of(st.none(), st.integers(-3, 10**9), st.floats()),
)
def test_judge_never_raises(
    album: dict, securing: dict, retried: dict, elapsed: object
) -> None:
    verdict = judge(
        _damaged(extraction_elapsed_seconds=elapsed),
        album_row=album,
        securing_row=securing,
        retried=retried,
    )
    if verdict is not None:
        assert verdict.sentence.startswith(VERDICT)
        report_block(verdict)


def test_judge_never_raises_on_a_time_no_clock_can_print() -> None:
    """Pinned from the property test above, which found it by chance on
    2026-12-19: an infinite elapsed time reached ``_clock``'s ``int()`` and
    raised OverflowError. A time that is not a finite number at or above zero
    is no time at all. One plain loop over the four, so the cases cannot
    quietly vanish (a computed parametrize would need a floor)."""
    for elapsed in (float("inf"), float("nan"), 10**400, -1.0):
        verdict = judge(
            _damaged(extraction_elapsed_seconds=elapsed),
            album_row={},
            securing_row={},
            retried={},
        )
        if verdict is not None:
            assert "inf" not in verdict.sentence and "nan" not in verdict.sentence
            report_block(verdict)


@given(_JSON, _JSON)
def test_the_rip_wide_call_never_raises(block: object, retried: object) -> None:
    found = unreadable_tracks(
        RipLog(tracks=(_damaged(),)), error_positions=block, retried_tracks=retried
    )
    assert set(found) <= {18}


def test_the_rip_pane_hands_the_records_counters_to_the_cells(qapp: object) -> None:
    """A track whose log counted no skip in the one read it counts, and whose
    record counted 13,838 over every read: only the record decides it, so the
    pane must hand the block on (and drop it when the pane is cleared)."""
    from platterpus.ui.rip_progress import RipProgress

    log = RipLog(tracks=(_damaged(paranoia_counts={"SKIP": 0}),))
    pane = RipProgress()
    pane.set_rip_log(log)
    assert pane.track_results()[18].status.text != CELL_TEXT

    pane.set_rip_log(log, error_positions=_block(), retried_tracks=[])
    assert pane.track_results()[18].status.text == CELL_TEXT
