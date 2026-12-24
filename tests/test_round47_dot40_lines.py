# SPDX-License-Identifier: GPL-3.0-only
"""cyanrip `.40`'s new lines, read in both forms (the fork's round 47 lap 1, S5 to S8).

`.40` is built at `cyanrip@9559c6fd`, and no drive had printed any of these when this
was written; the owner's one-disc run of 2026-12-23 has since (evidence `aa0d4081`). **Where each text comes from:** the golden log and
record are `.40`'s own, byte for byte (`docs/golden-reference.log` and
`docs/golden-reference.diagnostics.json` there); track 9's lines are the ones the
fork's own rendering test expects (`tests/logrender.c:1100-1290` there), which no
image reaches; the lock's wordings are `src/drive_caps.c:84-101`'s. Each reader is
also given `.39`'s form, which must read as it did.

What each half holds:

* **S5** `Lock at exit:`, the drive's lock state before cyanrip released its own, in
  the closing block, under `-I`, and in a refusal's log with no `Tray lock:`. X7's
  words from it (S20, their PP-21) are held in `tests/test_locked_eject.py`.
* **S6** a pre-gap decided from failing raw reads one bit from passing, an outcome of
  its own with its count, never folded into a read that passed.
* **S7** the search's own *undecided* clause kept where the re-read then decided the
  sector: **the pre-gap is known, and no surface of ours calls it undecided**; and the
  disc-level `Pregap re-reads:` block, tracks not ripped included.

S8's two halves are held beside their readers: the record's `system` in
`tests/test_record_system.py`, and the two lines a failed start prints in
`tests/test_failed_start_next_steps.py`.

Text only; no audio (Critical rule 8).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Final

import pytest
from hypothesis import given
from hypothesis import strategies as st

from platterpus import pregap_reread
from platterpus.eac_header_rows import gap_handling
from platterpus.eac_log_export import _pregap_line
from platterpus.parsers import cyanrip_disc_blocks as blocks
from platterpus.parsers import cyanrip_run_notes as notes
from platterpus.parsers.cyanrip_log import parse_cyanrip_log
from platterpus.parsers.rip_log import RipLog
from platterpus.rip_audit import audit_album
from platterpus.rip_report import REPORT_SCHEMA_VERSION, build_report
from platterpus.tray_lock_report import (
    LOCK_NOT_HELD_AT_EXIT_ISSUE,
    lock_at_exit_block,
    lock_at_exit_findings,
)
from platterpus.uiscript.pregap_grading import compare, read_gap_list

_FIXTURES: Final[Path] = Path(__file__).parent / "fixtures"
_DOT40_LOG: Final[Path] = _FIXTURES / "cyanrip_fork_golden_reference_r47_dot40.log"
_DOT37_LOG: Final[Path] = _FIXTURES / "cyanrip_fork_golden_reference_r44_dot37.log"


def _dot40() -> str:
    return _DOT40_LOG.read_text(encoding="utf-8")


def test_the_golden_log_is_dot40s_and_none_of_its_lines_went_unread() -> None:
    text = _dot40()
    assert text.startswith("cyanrip 0.9.4-rc3+platterpus.40 (platterpus-fork-g")
    parsed = parse_cyanrip_log(text)
    assert len(parsed.tracks) == 3
    assert parsed.unrecognised_lines_total == 0, parsed.unrecognised_lines


# --- S5: `Lock at exit:` --------------------------------------------------------

_HELD: Final[str] = "held (the drive's lock state, read before cyanrip released it)"
_NOT_HELD: Final[str] = (
    "NOT held (the drive's lock state read unlocked before cyanrip released it)"
)
#: The four reasons, `cyanrip@9559c6fd:src/drive_caps.c:91-100`.
_REASONS: Final[tuple[str, ...]] = (
    "the run was stopped by a signal",
    "the drive did not answer MODE SENSE for page 2Ah",
    "the drive's page 2Ah came back without its lock state",
    "the drive was not asked",
)
#: Where `.40` prints it in a rip's log (`src/cyanrip_log.c:1949`).
_STALLS: Final[str] = "Read stalls:    none (no read exceeded 10s)\n"

_FORMS: Final[list[tuple[str, notes.LockAtExit]]] = [
    (_HELD, notes.LockAtExit(notes.LOCK_AT_EXIT_HELD)),
    (_NOT_HELD, notes.LockAtExit(notes.LOCK_AT_EXIT_NOT_HELD)),
    *(
        (f"not read ({why})", notes.LockAtExit(notes.LOCK_AT_EXIT_NOT_READ, why))
        for why in _REASONS
    ),
]


def _locked(value: str | None) -> str:
    text = _dot40()
    assert text.count(_STALLS) == 1  # floor: the anchor is there, once
    if value is None:
        return text
    return text.replace(_STALLS, f"{_STALLS}Lock at exit:   {value}\n")


def test_every_form_the_source_can_print_is_in_the_table() -> None:
    assert len(_FORMS) == 6 and len({value for value, _ in _FORMS}) == 6


@pytest.mark.parametrize(("value", "want"), _FORMS)
def test_each_form_is_read_in_the_closing_block(
    value: str, want: notes.LockAtExit
) -> None:
    assert parse_cyanrip_log(_locked(value)).lock_at_exit == want


def test_a_log_without_the_line_is_not_present_never_not_held() -> None:
    for text in (_locked(None), _DOT37_LOG.read_text(encoding="utf-8")):
        parsed = parse_cyanrip_log(text)
        assert parsed.lock_at_exit == notes.LockAtExit()
        block = lock_at_exit_block(parsed.lock_at_exit)
        assert block["state"] == notes.LOCK_AT_EXIT_NOT_PRESENT
        assert "not held when the drive opened" in block["sentence"]
        assert lock_at_exit_findings(block) == []


def test_a_refusal_s_log_and_an_info_run_carry_it_with_no_tray_lock() -> None:
    """Their S5: the line prints wherever the lock was held at the open, so a
    refusal that came before the header has it with no `Tray lock:`, and `-I` ends
    with it."""
    refusal = (
        "cyanrip 0.9.4-rc3+platterpus.40 (platterpus-fork-g9559c6f)\n"
        "Invoked as:     cyanrip -d /dev/sr0 -N --lock-tray -l 99\n"
        "Invalid track number 99, list has 14 tracks!\n"
        f"Lock at exit:   {_NOT_HELD}\n"
    )
    parsed = parse_cyanrip_log(refusal)
    assert parsed.tray_lock.state == notes.TRAY_LOCK_NOT_PRESENT
    assert parsed.lock_at_exit.state == notes.LOCK_AT_EXIT_NOT_HELD


def test_the_report_carries_it_beside_the_tray_lock_as_information() -> None:
    def codes(value: str) -> list[tuple[str, str]]:
        report = build_report(parse_cyanrip_log(_locked(value)))
        block = report["rip"]["lock_at_exit"]
        assert block["sentence"]
        return [
            (i["code"], i["severity"])
            for i in report["issues"]
            if i["code"] == LOCK_NOT_HELD_AT_EXIT_ISSUE
        ]

    assert REPORT_SCHEMA_VERSION >= 58
    assert codes(_NOT_HELD) == [(LOCK_NOT_HELD_AT_EXIT_ISSUE, "info")]
    assert codes(_HELD) == []
    assert codes(f"not read ({_REASONS[0]})") == []


def test_the_sentences_say_the_drives_state_and_claim_no_owner_and_no_tray() -> None:
    held = lock_at_exit_block(notes.LockAtExit(notes.LOCK_AT_EXIT_HELD))["sentence"]
    assert "not whose lock it is" in held
    gone = lock_at_exit_block(notes.LockAtExit(notes.LOCK_AT_EXIT_NOT_HELD))["sentence"]
    assert "does not say what let it go, nor that the tray moved" in gone


@pytest.mark.parametrize(
    "value", ["held", "HELD (x)", "not held (x)", "NOT held", "not read", "not read ()"]
)
def test_a_wording_we_do_not_know_is_kept_and_logged(
    value: str, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING):
        got = parse_cyanrip_log(_locked(value)).lock_at_exit
    assert got == notes.LockAtExit(notes.LOCK_AT_EXIT_UNRECOGNISED, value)
    assert value in caplog.text
    assert lock_at_exit_findings(lock_at_exit_block(got))


def test_an_absurd_or_hostile_value_is_bounded_and_screened() -> None:
    long = notes.read_lock_at_exit("held " + "x" * 5_000)
    assert long.state == notes.LOCK_AT_EXIT_UNRECOGNISED and len(long.reason) < 300
    assert "omitted" in long.reason
    screened = notes.read_lock_at_exit("not read (a\x1b[31mb)")
    assert "\x1b" not in screened.reason and "\\x1b" in screened.reason


# --- S6 and S7: track 9, decided ---------------------------------------------------

_SEARCH: Final[str] = (
    "412 sectors asked; 0 reads failed the CRC; 0 sectors gave no frame passing it; "
    "408 frames were another sector's; 0 had no address; frames answer +1 sectors "
    "off; 200-retry pass ran; LSN 145567 to 145567 undecided"
)
_ONE_BIT: Final[str] = (
    "raw P-W of LSN 145567: 207 reads; 207 failed the CRC; 0 frames were another "
    "sector's; decided it from 201 failed reads, each one bit from passing the CRC"
)
_PASSED: Final[str] = (
    "raw P-W of LSN 145567: 142 reads; 141 failed the CRC; 0 frames were another "
    "sector's; decided it"
)
_SOURCE_ONE_BIT: Final[str] = (
    "sub-channel (not signalled by TOC; formatted Q left LSN 145567 undecided, raw "
    "P-W reads one bit from passing the CRC decided it"
)
_SOURCE_PASSED: Final[str] = (
    "sub-channel (not signalled by TOC; formatted Q left LSN 145567 undecided, a raw "
    "P-W re-read decided it"
)
_TWO: Final[str] = "; two searches read 95 and 94 frames, the first is used"

#: The golden log's track 3, whose search decided nothing: the lines replaced.
_T3_SEARCH: Final[str] = (
    "1 sectors asked; 0 reads failed the CRC; 0 sectors gave no frame passing it; 0 "
    "frames were another sector's; 0 had no address; frames answer +0 sectors off; "
    "LSN 376 to 524 undecided"
)


def _decided(source: str, reread: str) -> str:
    """The golden log with track 3's pre-gap decided as `.40` prints track 9's:
    `Gaps:`, `Pregap searches:`, `Pregap re-reads:` and the track block."""
    text = _dot40()
    for old, new in (
        (
            "    pregap of track 3 unknown (sub-channel unreadable)\n",
            "    95 frame pregap in track 3, merging into track 2\n",
        ),
        (
            f"    track 3: {_T3_SEARCH}\n\n",
            f"    track 3: {_SEARCH}\n\nPregap re-reads:\n    track 3: {reread}\n\n",
        ),
        (
            f"    Pregap LSN:  unknown (sub-channel unreadable)\n"
            f"    Pregap search: {_T3_SEARCH}\n",
            f"    Pregap LSN:  430 (duration: 00:01.20)\n"
            f"    Pregap length: 95 frames\n"
            f"    Pregap source: {source})\n"
            f"    Pregap search: {_SEARCH}\n"
            f"    Pregap re-read: {reread}\n",
        ),
    ):
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    return text


def _track3(parsed: RipLog) -> Any:
    return next(t for t in parsed.tracks if t.number == 3)


@pytest.mark.parametrize(
    ("source", "reread", "outcome", "one_bit", "pair"),
    [
        (_SOURCE_ONE_BIT, _ONE_BIT, pregap_reread.DECIDED_ONE_BIT, 201, None),
        (_SOURCE_ONE_BIT + _TWO, _ONE_BIT, pregap_reread.DECIDED_ONE_BIT, 201, (95, 94)),
        (_SOURCE_PASSED, _PASSED, pregap_reread.DECIDED, None, None),
        (_SOURCE_PASSED + _TWO, _PASSED, pregap_reread.DECIDED, None, (95, 94)),
    ],
)  # fmt: skip
def test_a_decided_pregap_is_known_whatever_the_search_left(
    source: str,
    reread: str,
    outcome: str,
    one_bit: int | None,
    pair: tuple[int, int] | None,
) -> None:
    """S7: `.40` prints `; LSN A to B undecided` above a re-read that decided it."""
    parsed = parse_cyanrip_log(_decided(source, reread))
    assert parsed.unrecognised_lines_total == 0
    track = _track3(parsed)
    assert (track.pregap_state, track.pregap_sectors) == ("known", 95)
    assert track.pregap_undecided_frames is None
    assert track.pregap_search.undecided_from == 145567  # the search's own record
    assert (track.pregap_reread.outcome, track.pregap_reread.one_bit_reads) == (
        outcome,
        one_bit,
    )
    assert track.pregap_search_frames == pair
    # The provenance is the same whichever search count follows it.
    assert track.pregap_source == source.removesuffix(_TWO) + ")"


def test_no_surface_calls_a_decided_pregap_undecided(tmp_path: Path) -> None:
    """Every reader of the pre-gap, on `.40`'s full block: the EAC-layout rows, the
    audit, the `Gaps:` grader, and the report's own words for the search."""
    text = _decided(_SOURCE_ONE_BIT, _ONE_BIT)
    parsed = parse_cyanrip_log(text)
    track = _track3(parsed)
    assert _pregap_line(track)[0] == "     Pre-gap length  0:00:01.26"
    row = gap_handling(parsed.ripping_info, True)
    assert "undecided" not in row and "unknown" not in row, row
    report = build_report(parsed)
    said = next(t for t in report["tracks"] if t["number"] == 3)
    assert said["pregap_state"] == "known"
    # The one place the word may stand, and it names the search, not the pre-gap.
    assert (
        "this search left LSN 145567 to 145567 undecided"
        in (said["pregap_search"]["summary"])
    )
    assert "decided the sector" in said["pregap_reread"]["summary"]
    path = tmp_path / "Album.platterpus.json"
    path.write_text(json.dumps(report), "utf-8")
    texts = [f.text for f in audit_album(path).findings]
    assert any("pre-gap provenance across 3 track(s)" in t for t in texts), texts
    assert not [t for t in texts if "track 3" in t and "unknown" in t], texts
    reading = read_gap_list(text, "one")
    assert reading.pregaps is not None and reading.pregaps[3] == 95
    assert "undecided" not in compare([reading, read_gap_list(text, "two")]).detail


def test_an_undecided_one_still_reads_undecided_in_dot40() -> None:
    """The contrast: the same clause, and the log leaving it open."""
    text = _decided(_SOURCE_PASSED, _PASSED)
    left = _PASSED.replace("decided it", "left it undecided")
    for old, new in (
        ("    Pregap LSN:  430 (duration: 00:01.20)\n", "    Pregap LSN:  430 or 431 (undecided)\n"),
        ("    Pregap length: 95 frames\n", "    Pregap length: 94 or 95 frames (undecided)\n"),
        (f"    Pregap source: {_SOURCE_PASSED})\n", ""),
        (f"    Pregap re-read: {_PASSED}\n", f"    Pregap re-read: {left}\n"),
    ):  # fmt: skip
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    track = _track3(parse_cyanrip_log(text))
    assert track.pregap_state == "unknown"
    assert track.pregap_undecided_frames == (94, 95)
    assert "94 or 95 frames" in _pregap_line(track)[0]


def test_the_one_bit_outcome_is_never_said_as_a_read_that_passed() -> None:
    words = pregap_reread.describe(pregap_reread.read_reread(_ONE_BIT))
    assert "no read passed" in words and "201 failed reads" in words
    assert pregap_reread.describe(pregap_reread.read_reread(_PASSED)).endswith(
        "it decided the sector"
    )


def test_a_reworded_one_bit_line_is_kept_not_guessed() -> None:
    for value in (
        _ONE_BIT.replace("201 failed", "-1 failed"),
        _ONE_BIT.replace("one bit", "two bits"),
        _ONE_BIT + " again",
        _ONE_BIT.replace("201", "9" * 40),
    ):
        assert value != _ONE_BIT, "the rewording did not change the line"
        got = pregap_reread.read_reread(value)
        assert got.unrecognised, value
        assert got.outcome is None and got.one_bit_reads is None, value


# --- S7: the disc-level block --------------------------------------------------------

#: The fork's own expected text, `tests/logrender.c:1236-1258` at `9559c6fd`.
_BLOCKS: Final[str] = (
    "Pregap searches:\n"
    "    track 4: 90 sectors asked; 0 reads failed the CRC; 0 sectors gave no frame "
    "passing it; 0 frames were another sector's; 0 had no address; frames answer +0 "
    "sectors off\n"
    "    track 9: 175 sectors asked; 201 reads failed the CRC; 1 sectors gave no frame "
    "passing it; 117 frames were another sector's; 0 had no address; frames answer +0 "
    "sectors off; 200-retry pass ran; LSN 145567 to 145567 undecided\n"
    "\n"
    "Pregap re-reads:\n"
    f"    track 9: {_PASSED}\n"
    "\n"
)


def _with_blocks(blocks_text: str) -> str:
    text = _dot40()
    anchor = f"Pregap searches:\n    track 3: {_T3_SEARCH}\n\n"
    assert text.count(anchor) == 1
    return text.replace(anchor, blocks_text)


def test_a_track_not_ripped_has_its_reread_in_the_parse_and_the_report() -> None:
    parsed = parse_cyanrip_log(_with_blocks(_BLOCKS))
    info = parsed.ripping_info
    assert [track for track, _ in info.pregap_searches] == [4, 9]
    assert info.pregap_rereads == ((9, _PASSED),)
    assert 9 not in {t.number for t in parsed.tracks}, "track 9 was not ripped"
    rows = build_report(parsed)["rip"]["pregap_rereads"]
    assert [row["track"] for row in rows] == [9]
    assert rows[0]["reread"]["outcome"] == pregap_reread.DECIDED
    assert rows[0]["reread"]["reads"] == 142
    assert parsed.unrecognised_lines_total == 0


def test_a_build_without_the_block_reports_null() -> None:
    for text in (_dot40(), _DOT37_LOG.read_text(encoding="utf-8")):
        assert build_report(parse_cyanrip_log(text))["rip"]["pregap_rereads"] is None


def test_a_reworded_row_is_kept_and_a_stray_line_ends_the_block() -> None:
    odd = _BLOCKS.replace(_PASSED, "raw P-W of LSN 145567: some new words")
    parsed = parse_cyanrip_log(_with_blocks(odd))
    rows = build_report(parsed)["rip"]["pregap_rereads"]
    assert rows[0]["reread"]["state"] == pregap_reread.UNRECOGNISED
    assert rows[0]["reread"]["unrecognised"].endswith("some new words")
    ended = _BLOCKS.replace("Pregap re-reads:\n", "Pregap re-reads:\nnot a row\n")
    assert parse_cyanrip_log(_with_blocks(ended)).ripping_info.pregap_rereads == ()


# --- never raises ---------------------------------------------------------------------

_WORDS: Final[st.SearchStrategy[str]] = st.one_of(
    st.text(max_size=400),
    st.sampled_from([_HELD, _NOT_HELD, _ONE_BIT, _PASSED]).flatmap(
        lambda s: st.tuples(st.integers(0, len(s)), st.text(max_size=20)).map(
            lambda cut: s[: cut[0]] + cut[1] + s[cut[0] :]
        )
    ),
)


@given(_WORDS)
def test_no_reader_of_a_dot40_line_raises(value: str) -> None:
    lock = notes.read_lock_at_exit(value)
    assert lock.state in notes.LOCK_AT_EXIT_STATES
    assert lock_at_exit_block(lock)["sentence"]
    reread = pregap_reread.read_reread(value)
    if reread.outcome == pregap_reread.DECIDED_ONE_BIT:
        assert reread.one_bit_reads is not None
    else:
        assert reread.one_bit_reads is None
    blocks.parse_pregap_reread_line(f"    track 9: {value}")
    parse_cyanrip_log(_locked(value.replace("\n", " ") or "x"))


@given(
    st.one_of(
        st.none(),
        st.integers(),
        st.lists(st.none()),
        st.dictionaries(st.text(), st.none()),
    )
)
def test_no_block_raises_on_anything_else(value: object) -> None:
    assert lock_at_exit_block(value)["state"] == notes.LOCK_AT_EXIT_NOT_PRESENT
    assert notes.read_lock_at_exit(value).state == notes.LOCK_AT_EXIT_UNRECOGNISED
    assert lock_at_exit_findings(value) == []
