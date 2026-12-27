"""`.38`'s `Pregap re-read:` line, read into the parse, the report and the results.

The fork's round 45 lap 9 S9 says the rebuilt `.38` (`cyanrip@6366c078`) reads
the one sector its formatted-Q pre-gap search leaves undecided a second time, as
raw P-W, and prints what those reads saw directly below `Pregap search:` in the
track block. Before this change the line fell into the parser's skimmed residue,
unread (their S16).

**Where the line comes from.** No published artifact carries it yet: the
reference disc's run is still to come, and the golden reference is an image,
which has no drive to re-read. So every shape here is the source's own format
string, copied from `cyanrip@6366c078:src/cyanrip_log.c:769-781` and filled in
by Python's `%`, which formats `%i` as C's printf does; their S9's predicted
line for the reference disc's track 9 is checked against it. The log it is set
into is `cyanrip_fork_golden_reference_r36l8.log`, whose track 3 carries an
undecided `Pregap search:` line (see `tests/test_pregap_search.py`).

Text only; no audio (Critical rule 8).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Final

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_pregap_search import _GOLDEN_LINE, _golden

from platterpus import pregap_reread
from platterpus.parsers import cyanrip_log
from platterpus.parsers.cyanrip_log import parse_cyanrip_log
from platterpus.pregap_reread import PregapReread, describe, read_reread
from platterpus.rip_audit import LEVEL_NOTE, audit_album
from platterpus.rip_report import REPORT_SCHEMA_VERSION, build_report

#: The source's three format strings, copied, with its four-space indent
#: (`cyanrip@6366c078:src/cyanrip_log.c:769-770`, `:774-775`, `:779-781`).
_HEAD: Final[str] = (
    "    Pregap re-read: raw P-W of LSN %i: %i reads; %i failed "
    "the CRC; %i frames were another sector's; "
)
_DECIDED: Final[str] = _HEAD + "decided it"
_UNDECIDED: Final[str] = _HEAD + "left it undecided"
_REFUSED: Final[str] = _HEAD + "ended by a read the drive refused"

#: Their S9's prediction for the reference disc's track 9 on the BDR-209D, as
#: the lap writes it, with the LSN its sentence names.
_S9_PREDICTED: Final[str] = (
    "    Pregap re-read: raw P-W of LSN 145567: 207 reads; 207 failed the CRC; "
    "0 frames were another sector's; left it undecided"
)


def _with_reread(line: str) -> str:
    """The golden reference with ``line`` directly below track 3's search line,
    where the source prints it."""
    text = _golden()
    assert text.count(_GOLDEN_LINE + "\n") == 1  # floor: the anchor is there, once
    return text.replace(_GOLDEN_LINE + "\n", _GOLDEN_LINE + "\n" + line + "\n")


def _open(lsn: int, reads: int, crc_failed: int, other_sector: int) -> PregapReread:
    """One sector read again and left undecided: that sector is what is still open."""
    return PregapReread(
        lsn,
        reads,
        crc_failed,
        other_sector,
        pregap_reread.UNDECIDED,
        lsn_to=lsn,
        undecided_from=lsn,
        undecided_to=lsn,
    )


# --- every shape the source can print ------------------------------------------

_SHAPES: Final[list[tuple[str, PregapReread]]] = [
    (
        _DECIDED % (16_906, 3, 2, 0),
        PregapReread(16_906, 3, 2, 0, pregap_reread.DECIDED, lsn_to=16_906),
    ),
    (
        _UNDECIDED % (145_567, 207, 207, 0),
        _open(145_567, 207, 207, 0),
    ),
    (
        _REFUSED % (377, 1, 0, 0),
        PregapReread(377, 1, 0, 0, pregap_reread.REFUSED, lsn_to=377),
    ),
    # A negative LSN (`%i`), read rather than refused.
    (_UNDECIDED % (-1, 5, 4, 1), _open(-1, 5, 4, 1)),
]


def test_the_case_table_is_populated() -> None:
    assert len(_SHAPES) >= 4  # floor
    assert {expected.outcome for _, expected in _SHAPES} == {
        pregap_reread.DECIDED,
        pregap_reread.UNDECIDED,
        pregap_reread.REFUSED,
    }


def test_their_predicted_line_is_the_source_format_filled_in() -> None:
    """Our copy of their format string reproduces the line their S9 predicts."""
    assert _UNDECIDED % (145_567, 207, 207, 0) == _S9_PREDICTED


@pytest.mark.parametrize(("line", "expected"), _SHAPES)
def test_each_shape_is_read_on_the_track_it_follows(
    line: str, expected: PregapReread
) -> None:
    log = parse_cyanrip_log(_with_reread(line))
    assert [t.number for t in log.tracks] == [1, 2, 3]  # floor: the whole log
    assert [t.pregap_reread for t in log.tracks[:2]] == [None, None]
    assert log.tracks[2].pregap_reread == expected
    # The search line above it is still read, unchanged (S9: byte for byte).
    assert log.tracks[2].pregap_search is not None
    assert log.tracks[2].pregap_search.undecided_from == 376


def test_the_line_is_claimed_by_its_own_pattern_not_skimmed() -> None:
    """Before `.38` reading, this line matched no pattern: the skimmed residue."""
    claimed = [
        name
        for name, pattern in cyanrip_log._INDENTED_LINE_PATTERNS
        if name != "gaps_value" and pattern.match(_S9_PREDICTED)
    ]
    assert claimed == ["track_pregap_reread"]


def test_a_build_without_the_line_reports_null_never_a_clean_reread() -> None:
    log = parse_cyanrip_log(_golden())
    assert len(log.tracks) == 3  # floor
    assert [t.pregap_reread for t in log.tracks] == [None, None, None]
    rows = build_report(log)["tracks"]
    assert [r["pregap_reread"] for r in rows] == [None, None, None]


# --- the report -----------------------------------------------------------------


def test_the_report_carries_the_reread_per_track() -> None:
    report = build_report(parse_cyanrip_log(_with_reread(_S9_PREDICTED)))
    assert report["schema_version"] == REPORT_SCHEMA_VERSION >= 51  # since v51
    rows = report["tracks"]
    assert len(rows) == 3
    assert [r["pregap_reread"] for r in rows[:2]] == [None, None]
    block = rows[2]["pregap_reread"]
    assert block is not None
    assert block["state"] == pregap_reread.READ
    assert (
        block["lsn"],
        block["reads"],
        block["crc_failed"],
        block["other_sector"],
    ) == (
        145_567,
        207,
        207,
        0,
    )
    assert block["outcome"] == pregap_reread.UNDECIDED
    assert block["unrecognised"] is None
    assert block["summary"] == (
        "a raw P-W re-read of LSN 145567: 207 reads; 207 failed the CRC; "
        "0 frames answered for another sector; it left the sector undecided"
    )


# --- a wording we do not know -----------------------------------------------------

_VARIANTS: Final[list[str]] = [
    "raw P-W of LSN 5: 3 reads; 1 failed the CRC; 0 frames were another sector's; gave up",
    "raw P-W of LSN 5: 3 reads; 1 failed the CRC; decided it",
    "raw R-W of LSN 5: 3 reads; 1 failed the CRC; 0 frames were another sector's; decided it",
    "something else entirely",
]


@pytest.mark.parametrize("value", _VARIANTS)
def test_a_variant_wording_is_kept_verbatim_never_dropped(
    value: str, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger="platterpus.parsers.cyanrip_log"):
        log = parse_cyanrip_log(_with_reread("    Pregap re-read: " + value))
    reread = log.tracks[2].pregap_reread
    assert reread is not None
    assert reread.state == pregap_reread.UNRECOGNISED
    assert reread.unrecognised == value
    assert reread.reads is None and reread.outcome is None and reread.lsn is None
    assert any("unrecognised Pregap re-read" in r.getMessage() for r in caplog.records)
    block = build_report(log)["tracks"][2]["pregap_reread"]
    assert block is not None
    assert (block["state"], block["unrecognised"], block["reads"]) == (
        pregap_reread.UNRECOGNISED,
        value,
        None,
    )
    assert value in block["summary"]


def test_an_absurd_value_is_bounded_with_its_cut_counted() -> None:
    reread = read_reread("raw P-W of LSN " + "9" * 5000 + " END")
    assert reread.state == pregap_reread.UNRECOGNISED
    assert reread.unrecognised.endswith("END")
    assert "character(s) omitted" in reread.unrecognised
    assert len(reread.unrecognised) < 400


def test_control_characters_in_a_variant_are_screened_visible() -> None:
    reread = read_reread("raw P-W\x1b[2J of LSN\x00")
    assert reread.state == pregap_reread.UNRECOGNISED
    assert "\x1b" not in reread.unrecognised and "\x00" not in reread.unrecognised


# --- what a person reads --------------------------------------------------------


def test_the_summary_names_both_counts_and_the_outcome() -> None:
    assert describe(PregapReread(10, 1, 0, 1, pregap_reread.DECIDED)) == (
        "a raw P-W re-read of LSN 10: 1 read; 0 failed the CRC; "
        "1 frame answered for another sector; it decided the sector"
    )
    assert describe(PregapReread(10, 2, 1, 0, pregap_reread.REFUSED)).endswith(
        "it ended at a read the drive refused"
    )
    assert describe(None) == ""


def test_the_eac_layout_row_names_what_the_reread_came_to() -> None:
    from platterpus.eac_log_export import render_eac_style_log

    log = parse_cyanrip_log(_with_reread(_S9_PREDICTED))
    said = describe(log.tracks[2].pregap_reread)
    assert said  # floor: track 3 carries the re-read
    rows = [
        ln
        for ln in render_eac_style_log(log).splitlines()
        if "Pre-gap length  (not determined" in ln
    ]
    assert len(rows) == 1, rows
    assert rows[0].endswith(f"; then {said})"), rows[0]


def test_the_audit_names_the_reread_beside_the_search(tmp_path: Path) -> None:
    report = build_report(parse_cyanrip_log(_with_reread(_S9_PREDICTED)))
    folder = tmp_path / "album"
    folder.mkdir()
    path = folder / "Album.platterpus.json"
    path.write_text(json.dumps(report), encoding="utf-8")
    notes = [
        f.text
        for f in audit_album(path).findings
        if f.level == LEVEL_NOTE and "track 3" in f.text
    ]
    assert len(notes) == 1, notes
    assert notes[0].endswith(
        "; then a raw P-W re-read of LSN 145567: 207 reads; 207 failed the CRC; "
        "0 frames answered for another sector; it left the sector undecided"
    ), notes[0]


# --- never raises ---------------------------------------------------------------


@given(st.text(max_size=300))
def test_the_parser_never_raises_on_any_value(value: str) -> None:
    parse_cyanrip_log(
        _with_reread(
            "    Pregap re-read: " + value.replace("\n", " ").replace("\r", " ")
        )
    )


@given(st.one_of(st.text(max_size=500), st.integers(), st.none(), st.floats()))
def test_the_reader_never_raises_and_never_invents_a_count(value: object) -> None:
    reread = read_reread(value)
    assert reread.state in {pregap_reread.READ, pregap_reread.UNRECOGNISED}
    if reread.state == pregap_reread.UNRECOGNISED:
        assert reread.reads is None and reread.lsn is None and reread.outcome is None
    describe(reread)
    pregap_reread.report_block(reread)


def test_report_block_of_anything_else_is_not_stated() -> None:
    assert pregap_reread.report_block("not a reread") is None
    assert pregap_reread.report_block(None) is None
