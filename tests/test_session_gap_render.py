"""`.35`'s `Session gap: not determined (...)` shown where a track's end is (R192).

The line says a track's `End LSN:` is cyanrip's assumption: the last-session query
failed, and the CD-Extra gap was cut from the track's end anyway
(`cyanrip@ce0be45:src/cyanrip_log.c:772-788`). It was kept on the track since
2026-11-23 and rendered nowhere. Pinned here, each surface from one synthetic log
in the fork's exact wording:

* the report's per-track row (`tracks[].session_gap`, schema 49) and an info issue;
* the track's record (`tracks[].record.line`, the EAC-layout log's `Record:` row);
* the EAC-layout log's TOC, where the end sector is printed.

No drive has printed the line yet (the fork's HW-18); every image does on such a
disc. The log is the fork's golden reference with track 3 made the last audio
track before a data session, as `.35` prints it: its `End LSN:` with the cut
(`(less 11400 frame CD-Extra session gap, read to: N)`) and the line below it.
Text only; no audio (Critical rule 8).
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

from hypothesis import given, settings
from hypothesis import strategies as st

from platterpus.eac_log_export import render_eac_style_log
from platterpus.parsers.cyanrip_log import parse_cyanrip_log
from platterpus.parsers.rip_log import RipLog
from platterpus.rip_report import build_report
from platterpus.session_gap import (
    SESSION_GAP_NOT_DETERMINED,
    SESSION_GAP_UNRECOGNISED,
    end_sentence,
    read_session_gap,
    report_block,
)
from platterpus.track_record import track_record

_GOLDEN_LOG: Final[Path] = (
    Path(__file__).parent / "fixtures" / "cyanrip_fork_golden_reference_r42.log"
)

#: The two lines `.35` prints for the cut, `%i` filled: the end as cut, then where
#: the read went to (599 + 11400), then the session-gap line
#: (`cyanrip@ce0be45:src/cyanrip_log.c:772-777` and `:786-787`).
_END_CUT: Final[str] = (
    "    End LSN:     599 (less 11400 frame CD-Extra session gap, read to: 11999)\n"
)
_SESSION_GAP: Final[str] = (
    "    Session gap: not determined (the last-session query failed; 11400 frames "
    "cut by assumption)\n"
)


def _log_text(gap_line: str = _SESSION_GAP) -> str:
    text = _GOLDEN_LOG.read_text(encoding="utf-8")
    end = "    End LSN:     599\n"
    assert text.count(end) == 1, "the fixture changed under this test"
    return text.replace(end, _END_CUT + gap_line)


def _parsed(gap_line: str = _SESSION_GAP) -> RipLog:
    return parse_cyanrip_log(_log_text(gap_line))


# --- the sentence ---------------------------------------------------------------


def test_the_sentence_says_what_was_assumed_and_how_much() -> None:
    gap = read_session_gap(
        "not determined (the last-session query failed; 11400 frames cut by assumption)"
    )
    sentence = end_sentence(gap)
    assert sentence.startswith("the session layout was not determined")
    assert "(the last-session query failed)" in sentence
    assert "11,400 frames were cut from this track's end by assumption" in sentence
    assert "not a measurement" in sentence


def test_a_reason_naming_no_frames_says_the_count_is_not_known() -> None:
    sentence = end_sentence(
        read_session_gap("not determined (the last-session query failed)")
    )
    assert "how many, the ripper did not say" in sentence


def test_an_unread_wording_never_claims_a_count() -> None:
    gap = read_session_gap("11400 frames")
    assert gap.state == SESSION_GAP_UNRECOGNISED
    sentence = end_sentence(gap)
    assert "this release does not read" in sentence and "11400 frames" in sentence
    block = report_block(gap)
    assert block is not None and block["end_assumed"] is None
    assert block["frames_cut"] is None


def test_no_line_renders_nothing() -> None:
    assert end_sentence(None) == "" and report_block(None) is None


# --- the three surfaces, from one log ---------------------------------------------


def test_the_report_row_carries_the_gap_and_raises_an_info_issue() -> None:
    report = build_report(_parsed())
    rows = {t["number"]: t for t in report["tracks"]}
    gap = rows[3]["session_gap"]
    assert gap["state"] == SESSION_GAP_NOT_DETERMINED
    assert gap["frames_cut"] == 11400 and gap["end_assumed"] is True
    assert rows[3]["end_sector"] == 599
    assert "11,400 frames" in gap["sentence"]
    assert rows[1]["session_gap"] is None and rows[2]["session_gap"] is None
    issues = [i for i in report["issues"] if i["code"] == "track_end_assumed"]
    assert len(issues) == 1 and issues[0]["severity"] == "info"
    assert issues[0]["message"].startswith("track 3: ")


def test_the_track_record_says_so() -> None:
    tracks = {t.number: t for t in _parsed().tracks}
    line = track_record(tracks[3]).line
    assert line.endswith(end_sentence(tracks[3].session_gap))
    assert "session layout" not in track_record(tracks[2]).line
    report = build_report(_parsed())
    assert "11,400 frames" in report["tracks"][2]["record"]["line"]


def test_the_eac_layout_log_says_so_under_the_toc_and_in_the_record_row() -> None:
    text = render_eac_style_log(_parsed())
    toc, _, blocks = text.partition("\nTrack  1\n")
    assert "Track  3's end sector: the session layout was not determined" in toc
    track3 = blocks.split("Track  3\n", 1)[1]
    record_row = next(r for r in track3.splitlines() if "Record:" in r)
    assert "11,400 frames were cut from this track's end" in record_row
    # The golden log, with no cut, says none of it.
    plain = render_eac_style_log(
        parse_cyanrip_log(_GOLDEN_LOG.read_text(encoding="utf-8"))
    )
    assert "session layout" not in plain


@settings(max_examples=200, deadline=None)
@given(st.one_of(st.text(max_size=120), st.none(), st.integers()))
def test_any_value_renders_without_raising(value: object) -> None:
    """Rendering is downstream of a parser of external output: it never raises,
    and only a `not determined` line states a count."""
    gap = read_session_gap(value)
    sentence = end_sentence(gap)
    block = report_block(gap)
    assert block is not None and block["sentence"] == sentence
    if gap.state != SESSION_GAP_NOT_DETERMINED:
        assert block["frames_cut"] is None and block["end_assumed"] is None
