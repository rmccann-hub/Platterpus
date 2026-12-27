# SPDX-License-Identifier: GPL-3.0-only
"""cyanrip `.41`'s new lines, read beside `.40`'s (the fork's round 48 lap 1, S5 to S7).

`.41` is built at `cyanrip@178ed480`, published on 2026-12-27 (TASKS R458); no drive had
printed any of these when this was written. **Where each text comes from:** the pre-gap forms are the
ones the fork's own rendering test expects (`tests/logrender.c` there, the stretch of
LSN 145567 to 145568), the stop is `tests/rip_images.py`'s `no_disc_stops_the_read`,
and the C2 value is `tests/logrender.c:1390`'s. Each reader is also given `.40`'s form,
which must read as it did. TASKS R452.

What each part holds:

* **S5**, a stretch of two to four sectors read again raw: the four endings `.40` has,
  over a stretch, and a fifth that leaves less of it open;
* **S6**, a rip that ends at the first read refused because no disc is present: its own
  state, what it says of the tray, and a warning in the report. The button-press step's
  half is in `tests/test_locked_eject.py`;
* **S7**, `C2 errors:` naming the CD Read feature.

Text only; no audio (Critical rule 8).
"""

from __future__ import annotations

from typing import Any, Final

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_media_change import _CHANGED, _THREE, _december_19
from test_round47_dot40_lines import _PASSED, _TWO, _decided, _track3

from platterpus import c2_declaration as c2
from platterpus import media_change as mc
from platterpus import pregap_reread as pr
from platterpus.drive_report import _c2
from platterpus.eac_header_rows import gap_handling
from platterpus.eac_log_export import _pregap_line
from platterpus.parsers.cyanrip_log import parse_cyanrip_log
from platterpus.rip_report import build_report

# --- S5: a stretch read again -------------------------------------------------------

_HEAD: Final[str] = (
    "raw P-W of LSN 145567 to 145568: 207 reads; 204 failed the CRC; 0 frames were "
    "another sector's; "
)
_ONE: Final[str] = _HEAD.replace(" to 145568", "")
_BIT: Final[str] = "decided it from 200 failed reads, each one bit from passing the CRC"


@pytest.mark.parametrize(
    ("head", "ending", "outcome", "still"),
    [
        (_HEAD, "decided it", pr.DECIDED, (None, None)),
        (_HEAD, _BIT, pr.DECIDED_ONE_BIT, (None, None)),
        (_HEAD, "ended by a read the drive refused", pr.REFUSED, (None, None)),
        (_HEAD, "left it undecided", pr.UNDECIDED, (145_567, 145_568)),
        (_HEAD, "left LSN 145568 undecided", pr.UNDECIDED, (145_568, 145_568)),
        (_HEAD, "left LSN 145567 to 145568 undecided", pr.UNDECIDED, (145_567, 145_568)),
        (_ONE, "decided it", pr.DECIDED, (None, None)),
        (_ONE, "left it undecided", pr.UNDECIDED, (145_567, 145_567)),
    ],
)  # fmt: skip
def test_every_ending_is_read_over_a_stretch_and_over_one_sector(
    head: str, ending: str, outcome: str, still: tuple[int | None, int | None]
) -> None:
    read = pr.read_reread(head + ending)
    assert read.state == pr.READ, read.unrecognised
    assert (read.lsn, read.reads, read.crc_failed) == (145_567, 207, 204)
    assert read.lsn_to == (145_567 if head is _ONE else 145_568)
    assert (read.outcome, read.undecided_from, read.undecided_to) == (outcome, *still)
    block = pr.report_block(read)
    assert block is not None and block["lsn_to"] == read.lsn_to
    assert (block["undecided_from"], block["undecided_to"]) == still


def test_the_words_say_a_stretch_and_what_is_left_of_it() -> None:
    def said(ending: str, head: str = _HEAD) -> str:
        return pr.describe(pr.read_reread(head + ending))

    assert said("decided it").startswith(
        "a raw P-W re-read of LSN 145567 to 145568: 207 reads; "
    )
    assert said("decided it").endswith("it decided where the pre-gap starts")
    assert said("left it undecided").endswith("it left them undecided")
    assert said("left LSN 145568 undecided").endswith(
        "it settled some of them and left LSN 145568 undecided"
    )
    # A stretch may have had reads that passed, so "no read passed" is not claimed.
    assert "no read passed" not in said(_BIT)
    assert said(_BIT).endswith("decided where the pre-gap starts")
    # One sector's words are what they were.
    assert said("decided it", _ONE).endswith("it decided the sector")
    assert said("left it undecided", _ONE).endswith("it left the sector undecided")
    assert "no read passed" in said(_BIT, _ONE)


@pytest.mark.parametrize(
    ("stretch", "ending"),
    [
        ("145567 to 145568", "left LSN undecided"),
        ("145567 to 145568", "left LSN 145568 undecided too"),
        ("145567 to", "decided it"),
        ("145567 and 145568", "decided it"),
    ],
)
def test_a_near_miss_is_kept_not_guessed(stretch: str, ending: str) -> None:
    value = _HEAD.replace("145567 to 145568", stretch) + ending
    read = pr.read_reread(value)
    assert read.state == pr.UNRECOGNISED and read.lsn is None
    assert (read.lsn_to, read.undecided_from, read.undecided_to) == (None, None, None)


_SOURCE: Final[str] = (
    "sub-channel (not signalled by TOC; formatted Q left LSN 145567 to 145568 "
    "undecided, "
)


@pytest.mark.parametrize(
    "how",
    ["a raw P-W re-read decided it", "raw P-W reads one bit from passing the CRC decided it"],
)  # fmt: skip
@pytest.mark.parametrize("pair", [None, (95, 94)])
def test_a_stretch_s_source_is_read_with_and_without_two_searches(
    how: str, pair: tuple[int, int] | None
) -> None:
    """Their S8: the two-search form fell to the plain pattern, its counts unread."""
    source = _SOURCE + how
    ending = "decided it" if how.startswith("a raw") else _BIT
    parsed = parse_cyanrip_log(
        _decided(source + (_TWO if pair else ""), _HEAD + ending)
    )
    track = _track3(parsed)
    assert track.pregap_search_frames == pair
    assert track.pregap_source == source + ")"
    assert (track.pregap_state, track.pregap_sectors) == ("known", 95)
    assert track.pregap_reread.lsn_to == 145_568
    row = build_report(parsed)["rip"]["pregap_rereads"][0]
    assert row["reread"]["lsn_to"] == 145_568, "the disc-level row reads it too"
    assert parsed.unrecognised_lines_total == 0


def test_the_fifth_ending_with_one_sector_left_reads_undecided_everywhere() -> None:
    text = _decided("SOURCE", _HEAD + "left LSN 145568 undecided")
    for old, new in (
        ("    Pregap LSN:  430 (duration: 00:01.20)\n", "    Pregap LSN:  431 or 432 (undecided)\n"),
        ("    Pregap length: 95 frames\n", "    Pregap length: 93 or 94 frames (undecided)\n"),
        ("    Pregap source: SOURCE)\n", ""),
        ("    95 frame pregap in track 3, merging into track 2\n", "    pregap of track 3: 93 or 94 frames (undecided)\n"),
    ):  # fmt: skip
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    parsed = parse_cyanrip_log(text)
    track = _track3(parsed)
    assert (track.pregap_state, track.pregap_undecided_frames) == ("unknown", (93, 94))
    line = _pregap_line(track)[0]
    assert "93 or 94 frames" in line
    assert "93 or 94 frames" in gap_handling(parsed.ripping_info, True)
    said = next(t for t in build_report(parsed)["tracks"] if t["number"] == 3)
    assert said["pregap_reread"]["undecided_to"] == 145_568


# --- S6: a read the drive answered with no disc -------------------------------------


def _no_disc(ascq: str) -> str:
    return (
        "Drive answered a read with no disc present (sense key 2h, ASC 3Ah, "
        f"ASCQ {ascq}), stopping!\n"
    )


def _dot41_stop(ascq: str = "02h, tray open") -> str:
    """Our own run of 2026-12-19 as `.41` prints it: none of libcdio's lines, and the
    new line where the media-change line stood."""
    return _december_19().replace(_THREE, "").replace(_CHANGED, _no_disc(ascq))


@pytest.mark.parametrize(
    ("ascq", "tray", "words"),
    [
        ("02h, tray open", "open", "with its tray open"),
        ("01h, tray closed", "closed", "with its tray closed"),
        ("00h", None, "that it held no disc."),
        ("04h", None, "that it held no disc."),
    ],
)
def test_the_new_stop_is_its_own_state_and_says_where_the_tray_was(
    ascq: str, tray: str | None, words: str
) -> None:
    parsed = parse_cyanrip_log(_dot41_stop(ascq))
    assert parsed.unrecognised_lines_total == 0, parsed.unrecognised_lines
    assert parsed.media_change.state == mc.NO_DISC
    report = build_report(rip_log=parsed)
    block = report["rip"]["media_change"]
    assert (block["state"], block["tray"]) == (mc.NO_DISC, tray)
    assert block["rip_error"] == "Input/output error"
    assert (block["unreadable_messages"], block["sector_skipped_messages"]) == (0, 0)
    assert words in block["sentence"]
    assert ("does not say what opened it" in block["sentence"]) is (tray == "open")
    issues = {i["code"]: i for i in report["issues"]}
    assert issues[mc.STOPPED_ISSUE]["message"] == block["sentence"]


def test_dot40_s_stop_says_nothing_of_the_tray() -> None:
    block = mc.report_block(parse_cyanrip_log(_december_19()).media_change)
    assert (block["state"], block["tray"]) == (mc.CHANGED, None)


@pytest.mark.parametrize(
    ("indent", "asc", "ascq"),
    [
        ("    ", "3Ah", "02h, tray open"),  # a tag's own text is indented
        ("", "3Ah", "2h, tray open"),
        ("", "3Ah", "02h, tray ajar"),
        ("", "3Bh", "02h, tray open"),
    ],
)
def test_a_near_miss_of_the_stop_is_left_unread(
    indent: str, asc: str, ascq: str
) -> None:
    line = indent + _no_disc(ascq).replace("ASC 3Ah", f"ASC {asc}").strip()
    parsed = parse_cyanrip_log(f"cyanrip 0.9.4\n{line}\n")
    assert parsed.media_change == mc.MediaChange()


def test_a_tray_value_no_line_prints_is_not_reported() -> None:
    odd = mc.MediaChange(state=mc.NO_DISC, tray="half open")
    block = mc.report_block(odd)
    assert block["tray"] is None and "half" not in block["sentence"]


# --- S7: C2 declared by the CD Read feature -----------------------------------------

_C2_FEATURE: Final[str] = (
    "declared supported by drive (CD Read feature, not the capabilities page), not used"
)


def test_the_feature_s_declaration_is_read_and_c2_still_not_used() -> None:
    state, reason = c2.c2_declaration_state(_C2_FEATURE)
    assert state == c2.C2_DECLARED_SUPPORTED
    assert reason == "CD Read feature, not the capabilities page"
    assert c2.c2_used(_C2_FEATURE) is False
    # `.40`'s two wordings, as they were.
    page = "declared supported by drive (capabilities page), not used"
    assert c2.c2_declaration_state(page) == (state, "capabilities page")
    silent = "not declared by drive (capabilities page, not measured)"
    assert c2.c2_declaration_state(silent)[0] == c2.C2_NOT_DECLARED


def test_the_drive_report_never_says_the_page_declares_what_the_feature_does() -> None:
    declared: Any = type(
        "D", (), {"c2": c2.C2_DECLARED_SUPPORTED, "c2_reason": c2.c2_declaration_state(_C2_FEATURE)[1]}
    )()  # fmt: skip
    assert _c2(declared) == (
        "declared supported (CD Read feature, not the capabilities page)"
    )


# --- never raises -------------------------------------------------------------------

_CUT: Final[st.SearchStrategy[str]] = st.sampled_from(
    [_HEAD + "left LSN 145568 undecided", _PASSED, _no_disc("02h, tray open"), _C2_FEATURE]
).flatmap(
    lambda s: st.tuples(st.integers(0, len(s)), st.text(max_size=20)).map(
        lambda cut: s[: cut[0]] + cut[1] + s[cut[0] :]
    )
)  # fmt: skip


@given(st.one_of(st.text(max_size=300), _CUT))
def test_no_reader_of_a_dot41_line_raises(value: str) -> None:
    read = pr.read_reread(value)
    assert (read.undecided_from is None) is (read.outcome != pr.UNDECIDED)
    assert pr.describe(read)
    assert c2.c2_declaration_state(value)[0] in c2.C2_DECLARED_STATES
    parsed = parse_cyanrip_log(f"cyanrip 0.9.4\n{value}\n")
    assert mc.report_block(parsed.media_change)["state"] in mc.STATES
