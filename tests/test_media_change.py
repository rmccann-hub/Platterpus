"""TASKS R439: the lines cyanrip writes when the disc leaves the drive under a rip.

The fork's button test of 2026-12-26 opened the tray mid-rip, and of the log's 592
lines our reader knew 492 not at all: 490 of libcdio's about refused reads, ``Drive
media changed, stopping!`` and ``Error ripping:``. A line nobody had ever seen would
have been one among them. Held here through the real parser and the real report:

* our own run of 2026-12-19, the same press with three refused reads, filed whole;
* the button test's shape, built on that log from the lines the fork's page counts;
* a damaged disc's messages alone, which must never read as a disc that left.
"""

from __future__ import annotations

from typing import Final

import pytest
from evidence_paths import evidence
from hypothesis import given
from hypothesis import strategies as st

from platterpus import media_change as mc
from platterpus.parsers.cyanrip_log import parse_cyanrip_log
from platterpus.rip_report import build_report

_LOG: Final[str] = "docs/handshake/artifactsround46/round46fulldrivecaplockedeject.log"
_UNREADABLE: Final[str] = "007: Unknown, unrecoverable error reading data\n"
_THREE: Final[str] = f"cdio error: {_UNREADABLE}{_UNREADABLE}{_UNREADABLE}"
_CHANGED: Final[str] = "Drive media changed, stopping!\n"
_QUERY_FAILED: Final[str] = (
    "Drive media change query failed (libcdio error -5): the drive stopped "
    "answering, so nothing more is read; stopping!\n"
)


def _december_19() -> str:
    text = evidence(_LOG).read_text(encoding="utf-8")
    # Floors: the lines each test replaces are there, once.
    assert text.count(_THREE) == 1 and text.count(_CHANGED) == 1
    return text


def _button_test() -> str:
    """The 2026-12-26 shape: 480 of ``007:``, 10 of ``010:``, the first line a 010."""
    skipped = "010: Unable to access sector 14310: skipping...\n"
    lines = f"cdio error: {skipped}" + (skipped + _UNREADABLE * 40) * 9
    return _december_19().replace(_THREE, lines + _UNREADABLE * 120)


def test_the_december_19_log_reads_whole() -> None:
    parsed = parse_cyanrip_log(_december_19())
    assert parsed.unrecognised_lines_total == 0, parsed.unrecognised_lines
    assert parsed.media_change == mc.MediaChange(
        state=mc.CHANGED,
        rip_error="Input/output error",
        unreadable_messages=3,
        sector_skipped_messages=0,
    )


def test_the_button_test_leaves_no_line_unread_and_counts_each_kind() -> None:
    parsed = parse_cyanrip_log(_button_test())
    assert parsed.unrecognised_lines_total == 0, parsed.unrecognised_lines
    assert parsed.media_change.unreadable_messages == 480
    assert parsed.media_change.sector_skipped_messages == 10


def test_a_line_nobody_has_seen_is_now_the_only_one_counted() -> None:
    """The point of R439: before it, this line was one of 493."""
    parsed = parse_cyanrip_log(
        _button_test().replace(_CHANGED, _CHANGED + "Tray motor:     stalled\n")
    )
    assert parsed.unrecognised_lines_total == 1
    assert parsed.unrecognised_lines == ("Tray motor:     stalled",)


def test_the_report_says_the_disc_changed_and_does_not_say_who_opened_it() -> None:
    report = build_report(rip_log=parse_cyanrip_log(_button_test()))
    block = report["rip"]["media_change"]
    assert block["state"] == mc.CHANGED
    assert block["rip_error"] == "Input/output error"
    assert block["unreadable_messages"] == 480
    assert "does not say what opened it" in block["sentence"]
    assert "490 lines of the disc-reading library" in block["sentence"]
    issues = {i["code"]: i for i in report["issues"]}
    assert issues[mc.STOPPED_ISSUE]["severity"] == "warning"
    assert issues[mc.STOPPED_ISSUE]["message"] == block["sentence"]


def test_a_drive_that_stopped_answering_is_its_own_state() -> None:
    parsed = parse_cyanrip_log(_december_19().replace(_CHANGED, _QUERY_FAILED))
    assert parsed.unrecognised_lines_total == 0, parsed.unrecognised_lines
    assert parsed.media_change.state == mc.QUERY_FAILED
    assert parsed.media_change.query_error == "-5"
    block = mc.report_block(parsed.media_change)
    assert "libcdio error -5" in block["sentence"]
    assert [code for code, _ in mc.findings(block)] == [mc.STOPPED_ISSUE]


def test_a_damaged_disc_s_messages_alone_never_say_that_the_disc_left() -> None:
    text = _december_19().replace(_CHANGED, "").replace("Error ripping: ", "")
    parsed = parse_cyanrip_log(text)
    assert parsed.media_change.unreadable_messages == 3
    block = mc.report_block(parsed.media_change)
    assert block["state"] == mc.NOT_PRINTED and block["rip_error"] is None
    assert "does not say that the disc changed" in block["sentence"]
    assert mc.findings(block) == []


@pytest.mark.parametrize(
    "line",
    [
        "said: Drive media changed, stopping!",  # not at the start of the line
        "    Drive media changed, stopping!",  # a tag's own text is indented
        "Drive media changed",
        "Drive media changed, stopping! And more",
        "006: Could not read any data from drive",  # never seen; stays unknown
        "010: Unable to access sector twelve: skipping...",
    ],
)
def test_a_near_miss_is_not_read(line: str) -> None:
    assert parse_cyanrip_log(f"cyanrip 0.9.4\n{line}\n").media_change == (
        mc.MediaChange()
    )


def test_the_error_s_words_are_screened() -> None:
    parsed = parse_cyanrip_log("cyanrip 0.9.4\nError ripping: a\x1b[31mb\n")
    assert "\x1b" not in parsed.media_change.rip_error
    assert parsed.media_change.rip_error.startswith("a")


@given(st.text(max_size=200))
def test_no_reason_makes_the_reader_or_the_report_raise(value: str) -> None:
    for text in (f"Error ripping: {value}", value, f"007: {value}"):
        parsed = parse_cyanrip_log(f"cyanrip 0.9.4\n{text}\n")
        block = mc.report_block(parsed.media_change)
        assert block["state"] in mc.STATES and block["sentence"]


@pytest.mark.parametrize("value", [None, 3, "changed", {}, [], object()])
def test_a_value_of_another_shape_is_not_printed_never_a_crash(value: object) -> None:
    assert mc.report_block(value)["state"] == mc.NOT_PRINTED
    assert mc.findings(value) == []


def test_every_state_has_its_own_sentence() -> None:
    said = {mc.report_block(mc.MediaChange(state=s))["sentence"] for s in mc.STATES}
    assert len(said) == len(mc.STATES) == 3
