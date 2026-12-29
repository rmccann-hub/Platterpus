# SPDX-License-Identifier: GPL-3.0-only
"""TASKS R527: the fork's `Filled in:` line, frames read once more, alone (its US-97).

The log is a real one: our own build of `cyanrip@af55cdef`, `.43` before it was
published, ripping an imitated disc with one bad sector in it, with the folder names
made neutral. No drive has printed the line yet.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Final

import pytest
from hypothesis import given
from hypothesis import strategies as st

from platterpus.ctdb.matching import CtdbTrackResult, TrackVerdict
from platterpus.ctdb.repair_types import RepairedTrack, RepairRecord, RepairStatus
from platterpus.ctdb.verify import CtdbVerifyResult, Verdict
from platterpus.filled_in import (
    CONFIRMED_BY,
    FILLED_IN_CODE,
    FilledIn,
    finding,
    read_filled_in,
)
from platterpus.parsers.cyanrip_log import parse_cyanrip_log
from platterpus.rip_report import build_report

_LOG: Final[str] = (
    Path(__file__).parent / "fixtures" / "cyanrip_fork_dot43_filled_in.log"
).read_text(encoding="utf-8")
_LINE: Final[str] = next(ln for ln in _LOG.splitlines() if "Filled in:" in ln)
#: The C format, as `cyanrip@af55cdef:src/cyanrip_log.c:997` prints it.
_FORMAT: Final[str] = (
    "    Filled in:   %i %s read without paranoia: %i used, unverified; %i not filled"
)


def _printed(used: int, left: int) -> str:
    total = used + left
    return _FORMAT % (total, "frame" if total == 1 else "frames", used, left)


def _issues(text: str) -> list[dict]:
    report = build_report(parse_cyanrip_log(text))
    return [i for i in report["issues"] if i["code"] == FILLED_IN_CODE]


def test_a_real_log_is_read_into_the_report_and_said_in_words() -> None:
    report = build_report(parse_cyanrip_log(_LOG))
    blocks = [row["filled_in"] for row in report["tracks"]]
    assert {"frames": 10, "used": 9, "not_filled": 1} in blocks
    (issue,) = _issues(_LOG)
    assert issue["severity"] == "info"
    for words in (
        "10 frames (1/75 of a second each)",
        "read each of them once more by itself",
        "It used 9; 1 could not be filled in and may hold silence.",
        "only a database match of the whole track proves it",
    ):
        assert words in issue["message"], words


def test_the_real_line_is_the_form_the_source_prints() -> None:
    assert _printed(9, 1) == _LINE


@given(st.integers(0, 10**6), st.integers(0, 10**6))
def test_what_cyanrip_can_print_is_read_as_it_was_meant(used: int, left: int) -> None:
    expected = FilledIn(used + left, used, left) if used + left else None
    assert read_filled_in(_printed(used, left)) == expected


@pytest.mark.parametrize(
    "line",
    [
        "    Filled in:   10 frames read without paranoia: 8 used, unverified; 1 not filled",
        "    Filled in:   0 frames read without paranoia: 0 used, unverified; 0 not filled",
        "Filled in:   10 frames read without paranoia: 9 used, unverified; 1 not filled",
        "    Filled in:   10 frames read without paranoia: 9 used, unverified; 1 silent",
        "    FILLED IN:   10 frames read without paranoia: 9 used, unverified; 1 not filled",
    ],
)
def test_a_line_that_cannot_be_right_gives_nothing(line: str) -> None:
    assert read_filled_in(line) is None
    text = _LOG.replace(_LINE, line)
    assert text != _LOG
    assert all(t.filled_in is None for t in parse_cyanrip_log(text).tracks)
    assert _issues(text) == []


def test_numbers_that_do_not_add_up_are_said_in_the_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    parse_cyanrip_log(_LOG.replace("9 used", "8 used"))
    assert "Filled in line does not hold together" in caplog.text


@given(st.text(max_size=300))
def test_the_reader_never_raises(text: str) -> None:
    read_filled_in(text)
    read_filled_in(f"    Filled in: {text}")


@given(
    st.recursive(
        st.none() | st.booleans() | st.integers() | st.text(max_size=5),
        lambda inner: st.dictionaries(
            st.sampled_from(["frames", "used", "not_filled", "x"]), inner
        ),
        max_leaves=6,
    )
)
def test_a_block_from_a_file_never_raises(block: object) -> None:
    said = finding(1, block)
    assert said is None or said.startswith("track 1: ")


def test_a_proven_track_is_not_called_doubtful() -> None:
    block = {"frames": 3, "used": 3, "not_filled": 0}
    open_ = finding(4, block)
    assert open_ is not None
    assert "read only once" in open_ and "confirms" not in open_
    for name, words in CONFIRMED_BY.items():
        proven = finding(4, block, confirmed_by=name)
        assert proven is not None and proven.endswith(words), name
        assert "proves it" not in proven, name


def _answer(repaired: bool) -> CtdbVerifyResult:
    """CTDB with the whole of track 2, or with a repair of it that a check confirmed."""
    agrees = CtdbVerifyResult(
        Verdict.MATCH,
        confidence=9,
        best_confidence=9,
        tracks=(
            CtdbTrackResult(1, TrackVerdict.NOT_DETERMINED),
            CtdbTrackResult(2, TrackVerdict.MATCH, confidence=9, offset=0),
        ),
    )
    if not repaired:
        return agrees
    row = RepairedTrack(2, "/m/2.flac", "/m/2.flac.bak", 6, 1, 2, 3, 3)
    record = RepairRecord(RepairStatus.REPAIRED, confidence=9, tracks=(row,))
    return CtdbVerifyResult(
        Verdict.NO_MATCH, best_confidence=9, repair=record, after_repair=agrees
    )


@pytest.mark.parametrize(("repaired", "by"), [(False, "ctdb"), (True, "ctdb_repair")])
def test_ctdbs_word_on_the_track_reaches_the_sentence(repaired: bool, by: str) -> None:
    """Until 2026-12-29 only AccurateRip's did, so a track CTDB had confirmed, or whose
    file held CTDB's own samples, was still said to be unproven."""
    report = build_report(parse_cyanrip_log(_LOG), ctdb_result=_answer(repaired))
    (issue,) = [i for i in report["issues"] if i["code"] == FILLED_IN_CODE]
    assert issue["message"].endswith(CONFIRMED_BY[by])


def test_one_frame_is_said_as_one() -> None:
    one = finding(2, {"frames": 1, "used": 0, "not_filled": 1})
    assert one == (
        "track 2: 1 frame (1/75 of a second) came back empty, so cyanrip read "
        "it once more by itself. It used 0; 1 could not be filled in and may hold "
        "silence."
    )


def test_a_log_without_the_line_says_nothing_of_it() -> None:
    text = _LOG.replace(_LINE + "\n", "")
    report = build_report(parse_cyanrip_log(text))
    assert report["tracks"] and all(r["filled_in"] is None for r in report["tracks"])
    assert _issues(text) == []


@pytest.mark.parametrize(
    "why",
    [
        "not looked up: the whole track matched",
        "not looked up: AccurateRip lists the whole track at confidence 0",
    ],
)
def test_a_450_line_that_was_not_looked_up_answers_nothing(why: str) -> None:
    """`cyanrip@af55cdef:src/cyanrip_log.c:1465` and `:1468`: there for every track.

    The second ends `at confidence 0`, which is the whole track's and no answer about
    this frame. Its checksum is kept: a submission to AccurateRip carries it.
    """
    text, changed = re.subn(
        r"(AccurateRip 450: [0-9A-F]{8})$", rf"\1 ({why})", _LOG, flags=re.M
    )
    assert changed >= 1, "floor"
    tracks = [t for t in parse_cyanrip_log(text).tracks if t.accuraterip_offset]
    assert tracks
    for track in tracks:
        assert track.accuraterip_offset is not None
        assert track.accuraterip_offset.confidence is None
        assert len(track.accuraterip_offset.local_crc or "") == 8
        assert track.accuraterip_offset.result == why


def test_a_450_line_that_was_looked_up_still_gives_its_confidence() -> None:
    text = re.sub(
        r"(AccurateRip 450: [0-9A-F]{8})$",
        r"\1 (matches AccurateRip, confidence 7, one frame only)",
        _LOG,
        flags=re.M,
    )
    read = [t.accuraterip_offset for t in parse_cyanrip_log(text).tracks]
    assert [r.confidence for r in read if r is not None] == [7] * len(read)
