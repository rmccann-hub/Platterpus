"""Which read an error-positions row describes (TASKS R131), and where a read was
unsure in the EAC-layout log (TASKS R44).

Real inputs first: the 2026-11-14 repeat rip of the reference disc (round 40),
whose securing pass replaced track 3 and re-read track 5 without keeping it, and
the 2026-10-22 damaged-disc rip (round 36), whose verified-read chase replaced
track 16, the one track with positions.
"""

from __future__ import annotations

import json
from typing import Any, Final

from evidence_paths import evidence
from hypothesis import given
from hypothesis import strategies as st

from platterpus import error_positions as ep
from platterpus import isrc_provenance as ip
from platterpus.eac_error_positions import (
    rows_by_track,
    securing_rows_by_track,
    track_lines,
)
from platterpus.eac_log_export import render_eac_style_log
from platterpus.parsers.cyanrip_log import parse_cyanrip_log
from platterpus.parsers.rip_log import RipLog, TrackResult
from platterpus.rip_report import build_report
from platterpus.ui.post_rip_record import EacLogRender

#: The round 40 repeat rip: track 3 replaced by the securing pass, track 5 re-read
#: and not replaced (`read_speed.retried_tracks`).
_ROUND40_REPORT: Final[str] = (
    "docs/handshake/artifactsround40/round40fullrepeatrip1report.json"
)


def _report(original: str) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(evidence(original).read_text(encoding="utf-8"))
    return loaded


def _record(*numbers: int) -> str:
    """A `/10` record with one clean row per track number."""
    rows = [
        {
            "number": n,
            "cd_track": n,
            "audio_ripped": True,
            "paranoia_all_reads": {"READ": 45, "READERR": 0, "SKIP": 0},
            "error_positions": [],
            "error_positions_dropped": 0,
        }
        for n in numbers
    ]
    return json.dumps(
        {"schema": "cyanrip-diagnostics/10", "rip": {"track_state": rows}}
    )


# --- R131: the row says which read it describes -------------------------------------


def test_round40_track_3s_block_crcs_are_the_album_pass_not_the_file() -> None:
    """The run R131 was found on: track 3's row carries the album pass's block
    CRCs beside a copy CRC from the securing pass's read, and now says so."""
    report = _report(_ROUND40_REPORT)
    retried = report["read_speed"]["retried_tracks"]
    rows = {row["number"]: row for row in report["disc"]["error_positions"]["tracks"]}
    # The symptom, as filed: an album-pass row beside a later read's copy CRC.
    assert report["disc"]["error_positions"]["describes"] == "album pass"
    assert rows[3]["block_crcs_state"] == "read" and rows[3]["block_crcs"]
    assert report["tracks"][2]["copy_crc"] == "59D352DD"

    kept = ep.kept_reads_by_track(retried)
    assert kept == {3: "securing_pass", 5: "first_read"}


def test_each_row_says_whether_a_later_pass_reread_it_and_which_read_is_kept() -> None:
    retried = _report(_ROUND40_REPORT)["read_speed"]["retried_tracks"]
    block = ep.report_block(ip.parse_isrcs(_record(1, 3, 5)), retried)
    rows = {row["number"]: row for row in block["tracks"]}
    assert (rows[1]["reread_by_later_pass"], rows[1]["kept_read"]) == (
        False,
        "first_read",
    )
    assert (rows[3]["reread_by_later_pass"], rows[3]["kept_read"]) == (
        True,
        "securing_pass",
    )
    assert (rows[5]["reread_by_later_pass"], rows[5]["kept_read"]) == (
        True,
        "first_read",
    )


def test_without_the_workers_record_both_facts_are_null_never_false() -> None:
    """A report written with no `retried_tracks` cannot say no later pass ran."""
    block = ep.report_block(ip.parse_isrcs(_record(1)))
    (row,) = block["tracks"]
    assert row["reread_by_later_pass"] is None
    assert row["kept_read"] is None


def test_the_facts_reach_the_written_report() -> None:
    retried = _report(_ROUND40_REPORT)["read_speed"]["retried_tracks"]
    block = ep.report_block(ip.parse_isrcs(_record(3)), retried)
    report = build_report(None, disc={"error_positions": block})
    (row,) = report["disc"]["error_positions"]["tracks"]
    assert row["kept_read"] == "securing_pass"
    assert row["reread_by_later_pass"] is True


# --- R44: EAC's Suspicious position lines ---------------------------------------------

#: The damaged-disc rip of 2026-10-22: track 16 has two skips, and its read was
#: replaced by a verified-read chase (`read_speed.retried_tracks`).
_DAMAGED_REPORT: Final[str] = (
    "docs/handshake/artifactsround36/round36full1022asecurerereadreport.json"
)
#: A filed log whose `Start LSN:` rows carry `(with offset: N)`.
_ROUND40_LOG: Final[str] = "docs/handshake/artifactsround40/round40fullrepeatrip2.log"
#: The build the damaged-disc report names.
_CREATOR: Final[str] = "cyanrip 0.9.4-rc3+platterpus.26"


def _damaged() -> tuple[dict[str, Any], TrackResult]:
    """Track 16's report row and its geometry, as the damaged-disc report states."""
    report = _report(_DAMAGED_REPORT)
    row = rows_by_track(report["disc"]["error_positions"])[16]
    filed = next(t for t in report["tracks"] if t["number"] == 16)
    track = TrackResult(
        number=16, start_sector=filed["start_sector"], end_sector=filed["end_sector"]
    )
    return dict(row), track


def test_the_damaged_discs_skips_print_as_eacs_lines_timed_from_the_track() -> None:
    """Track 16's skips at LSN 250715 and 251158, from Start LSN 245135: 5,580 and
    6,023 sectors in, 74.4 s and 80.3 s, so 0:01:14 and 0:01:20 (our round 43
    lap 2 S29's wording). The filed row predates `kept_read`, so it prints as
    the file's read."""
    row, track = _damaged()
    assert [p["lsn"] for p in row["positions"]] == [250715, 251158]
    assert track.start_sector == 245135
    assert track_lines(row, track) == [
        "     Suspicious position 0:01:14",
        "     Suspicious position 0:01:20",
        "",
    ]


def test_a_read_a_later_pass_replaced_is_never_given_eacs_lines() -> None:
    """R131 in the log: track 16's file holds the chase's read, so the album
    pass's positions go under a heading of ours, never EAC's `Suspicious position`."""
    row, track = _damaged()
    retried = _report(_DAMAGED_REPORT)["read_speed"]["retried_tracks"]
    kept = ep.kept_reads_by_track(retried)
    assert kept == {16: "verified_reread"}
    row["kept_read"] = kept[16]
    lines = track_lines(row, track)
    assert lines == [
        "     Album pass's unsure positions (not this file's read: a verified-read "
        "chase replaced it):",
        "       0:01:14",
        "       0:01:20",
        "",
    ]
    assert not any("Suspicious position" in line for line in lines)


def test_the_position_is_counted_from_the_reads_own_start() -> None:
    """The fork's round 36 lap 5 S7: subtract `(with offset: N)` where the line
    carries it. Track 2 of round 40's log reads from 14488, not its Start LSN
    14487, so a sector 10,499 into the read is 0:02:19, where counting from the
    Start LSN would print 0:02:20."""
    parsed = parse_cyanrip_log(
        evidence(_ROUND40_LOG).read_text(encoding="utf-8", errors="replace")
    )
    two = next(t for t in parsed.tracks if t.number == 2)
    assert (two.start_sector, two.read_start_sector) == (14487, 14488)
    row = {"state": "read", "positions": [{"lsn": 14488 + 10499, "kind": "skip"}]}
    assert track_lines(row, two) == ["     Suspicious position 0:02:19", ""]


def _row(*lsns: int, **fields: object) -> dict[str, object]:
    row: dict[str, object] = {
        "state": "read",
        "positions": [{"lsn": n, "kind": "skip"} for n in lsns],
        "error_positions_dropped": 0,
        "error_positions_not_kept": 0,
    }
    row.update(fields)
    return row


_TRACK: Final[TrackResult] = TrackResult(number=5, start_sector=1000, end_sector=31000)


def test_adjacent_sectors_make_one_range_and_repeats_one_place() -> None:
    """One line per run of adjacent sectors; a sector listed twice is one place
    (the record holds one entry per report: the fork's round 43 lap 3 S11)."""
    start = 1000 + 75 * 140  # 0:02:20
    lsns = [*range(start, start + 80), start + 5, start + 5]
    assert track_lines(_row(*lsns), _TRACK) == [
        "     Suspicious position 0:02:20 - 0:02:21",
        "",
    ]


def test_two_runs_in_one_second_print_one_line() -> None:
    start = 1000 + 75 * 60
    assert track_lines(_row(start, start + 10), _TRACK) == [
        "     Suspicious position 0:01:00",
        "",
    ]


def test_positions_not_listed_are_counted_with_the_agreed_line() -> None:
    """The fork's dropped entries and ours are positions of the track this log
    does not list; a sector outside the track (a skip at sector 0) is counted
    apart, never among them (TASKS R380)."""
    row = _row(0, 1000 + 75, error_positions_dropped=1076, error_positions_not_kept=2)
    assert track_lines(row, _TRACK) == [
        "     Suspicious position 0:00:01",
        "     Suspicious positions not all listed: 1078 more",
        "     Suspicious positions outside this track's read: 1",
        "",
    ]


#: Track 18 of the owner's damaged disc, 2026-12-14: `Start LSN:   242462 (with
#: offset: 242463)`, `End LSN:     262524` (the fork's filed log, `cyanrip@decfeb69`,
#: `... CD1.log:1676-1677`).
_TRACK_18: Final[TrackResult] = TrackResult(
    number=18, start_sector=242462, end_sector=262524, read_start_sector=242463
)


def _at(seconds: int) -> int:
    """The sector `seconds` into track 18's read."""
    return 242463 + 75 * seconds


def test_a_position_past_the_tracks_end_is_not_one_more_in_the_track() -> None:
    """TASKS R380, the fork's round 46 lap 3 S22, on our round 46 lap 2 S34's own
    sample: 0:05:00 lies past track 18's end (4:27), and was printed as
    *"Suspicious positions not all listed: 1 more"*, which tells a reader one
    more position IN the track was left out. EAC's lines are only ever a place
    in the track; the sector outside is counted on a line that says so."""
    album = _row(_at(61), _at(62), _at(300), kept_read="first_read")
    securing = _row(_at(61), _at(300))
    lines = track_lines(album, _TRACK_18, securing)
    assert lines == [
        "     Suspicious position 0:01:01",
        "     Suspicious position 0:01:02",
        "     Suspicious positions outside this track's read: 1",
        "",
        "     Securing pass's unsure positions (not this file's read: its re-read "
        "was not kept):",
        "       0:01:01",
        "       outside this track's read: 1",
        "",
    ]
    assert not any("not all listed" in line for line in lines)


def test_with_no_start_no_sector_is_called_outside_the_track() -> None:
    """A log that gives the track no start cannot place any sector, so none is
    said to lie outside it: each is one of the track's positions not listed."""
    row = _row(_at(61), _at(300))
    assert track_lines(row, TrackResult(number=18)) == [
        "     Suspicious positions not all listed: 2 more",
        "",
    ]


def test_a_clean_track_and_an_unread_row_print_nothing() -> None:
    assert track_lines(_row(), _TRACK) == []
    assert track_lines({"state": "track_not_read", "positions": None}, _TRACK) == []
    assert track_lines(None, _TRACK) == []


def test_the_lines_sit_after_the_pregap_and_before_peak_level() -> None:
    """EAC's place for them (our round 36 lap 3 S10, the fork's lap 5 S6)."""
    report = _report(_DAMAGED_REPORT)
    _row16, track = _damaged()
    log = RipLog(log_creator=_CREATOR, tracks=(track,))
    text = render_eac_style_log(log, error_positions=report["disc"]["error_positions"])
    block = text.split("Track 16", 1)[1].splitlines()
    first = block.index("     Suspicious position 0:01:14")
    assert block[first + 1] == "     Suspicious position 0:01:20"
    assert block[first + 2] == ""
    assert block[first + 3].startswith("     Peak level ")


# --- R44: the securing pass's own positions ---------------------------------------------


def test_the_securing_passs_own_positions_print_as_eacs_when_its_read_is_kept() -> None:
    """The file holds the securing pass's read, so ITS positions are EAC's lines,
    and the album pass's go under our heading. Until 2026-12-16 no record this
    log read held the replacing read's positions (R44's open item)."""
    album = _row(1000 + 75 * 60, kept_read="securing_pass")
    securing = _row(1000 + 75 * 90)
    assert track_lines(album, _TRACK, securing) == [
        "     Suspicious position 0:01:30",
        "",
        "     Album pass's unsure positions (not this file's read: the securing "
        "pass replaced it):",
        "       0:01:00",
        "",
    ]


def test_a_securing_reread_not_kept_prints_under_our_heading_after_eacs() -> None:
    """Track 12 of 2026-10-21 and of 2026-12-14: the album pass's read is kept,
    and the securing pass's re-read skipped where the album pass had not. Its
    positions are printed, under a heading that says the file does not hold
    that read, never as EAC's lines."""
    album = _row(kept_read="first_read")
    securing = _row(1000 + 75 * 30, 1000 + 75 * 31 + 1)
    lines = track_lines(album, _TRACK, securing)
    assert lines == [
        "     Securing pass's unsure positions (not this file's read: its re-read "
        "was not kept):",
        "       0:00:30",
        "       0:00:31",
        "",
    ]
    assert not any("Suspicious position" in line for line in lines)


def test_a_chased_track_prints_neither_pass_as_eacs() -> None:
    album = _row(1000 + 75 * 10, kept_read="verified_reread")
    securing = _row(1000 + 75 * 20)
    lines = track_lines(album, _TRACK, securing)
    assert not any("Suspicious position" in line for line in lines)
    assert "a verified-read chase replaced it):" in lines[0]
    assert "a verified-read chase replaced it):" in lines[3]


def test_the_rendered_log_reads_the_securing_pass_from_the_block() -> None:
    """End to end through the renderer: the report's block carries the securing
    pass's rows (`securing_pass`), and the log prints them."""
    album = ip.parse_isrcs(_record(5))
    securing = ip.parse_isrcs(
        json.dumps(
            {
                "schema": "cyanrip-diagnostics/10",
                "rip": {
                    "track_state": [
                        {
                            "number": 5,
                            "audio_ripped": True,
                            "paranoia_all_reads": {"READERR": 0, "SKIP": 1},
                            "error_positions": [
                                {"lsn": 1000 + 75 * 42, "kind": "skip"}
                            ],
                            "error_positions_dropped": 0,
                        }
                    ]
                },
            }
        )
    )
    block = ep.report_block(
        album,
        [
            {
                "track": 5,
                "trigger": "accuraterip",
                "reripped_z": 2,
                "converged": True,
                "replaced": True,
                "replaced_because": "accuraterip",
            }
        ],
        securing=securing,
    )
    text = render_eac_style_log(
        RipLog(log_creator=_CREATOR, tracks=(_TRACK,)), error_positions=block
    )
    assert "     Suspicious position 0:00:42" in text


def test_the_windows_render_record_carries_the_block() -> None:
    """The log is rendered again when CTDB answers: the positions must survive."""
    report = _report(_DAMAGED_REPORT)
    _row16, track = _damaged()
    log = RipLog(log_creator=_CREATOR, tracks=(track,))
    render = EacLogRender(
        log,
        "0.7.132",
        "",
        {},
        "success",
        16,
        None,
        None,
        error_positions=report["disc"]["error_positions"],
    )
    text, _defused = render.render()
    assert "     Suspicious position 0:01:14" in text


_JSONISH = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=8),
    lambda inner: (
        st.lists(inner, max_size=4)
        | st.dictionaries(st.text(max_size=8), inner, max_size=4)
    ),
    max_leaves=12,
)
_ROW_KEYS: Final[list[str]] = [
    "state",
    "positions",
    "error_positions_dropped",
    "error_positions_not_kept",
    "kept_read",
]
_SECTOR = st.one_of(st.none(), st.integers(-200, 500000))


@given(
    st.dictionaries(st.sampled_from(_ROW_KEYS), _JSONISH),
    st.dictionaries(st.sampled_from(_ROW_KEYS), _JSONISH),
    _SECTOR,
    _SECTOR,
    _SECTOR,
)
def test_track_lines_never_raise(
    row: dict[str, object],
    securing: dict[str, object],
    start: int | None,
    end: int | None,
    read: int | None,
) -> None:
    """The row is the ripper's record: any shape yields lines, never an error."""
    row.setdefault("state", "read")
    securing.setdefault("state", "read")
    track = TrackResult(
        number=1, start_sector=start, end_sector=end, read_start_sector=read
    )
    lines = track_lines(row, track, securing)
    assert all(isinstance(line, str) and "\n" not in line for line in lines)
    assert isinstance(rows_by_track({"state": "read", "tracks": [row]}), dict)
    assert isinstance(
        securing_rows_by_track({"securing_pass": {"state": "read", "tracks": [row]}}),
        dict,
    )
