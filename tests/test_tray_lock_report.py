# SPDX-License-Identifier: GPL-3.0-only
"""`rip.tray_lock`: the drive's answer to `--lock-tray`, in the report (R223, round 44 lap 4 S10).

Every app rip asks `.37` to hold the tray shut; the report says whether the drive
did, from cyanrip's own `Tray lock:` row (the forms in the fork's round 44 lap 5
S5), and a refusal is information about the drive, never a failure. Driven from
the `.37` golden log with the row inserted where cyanrip prints it, through the
real parser and the real report builder.
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

import pytest
from hypothesis import given
from hypothesis import strategies as st

from platterpus.parsers import cyanrip_run_notes as notes
from platterpus.parsers.cyanrip_log import parse_cyanrip_log
from platterpus.rip_report import build_report
from platterpus.tray_lock_report import (
    TRAY_LOCK_NOT_HELD_ISSUE,
    findings,
    report_block,
)

_DOT37_LOG: Final[Path] = (
    Path(__file__).parent / "fixtures" / "cyanrip_fork_golden_reference_r44_dot37.log"
)
#: The header row the `Tray lock:` row follows in `.37`'s log
#: (`cyanrip@a815ed3:src/cyanrip_log.c:1503-1511`).
_ROW_BEFORE: Final[str] = "Recordable:     unknown (image)\n"


def _report(value: str | None) -> dict:  # type: ignore[type-arg]  # the report is a plain dict
    text = _DOT37_LOG.read_text(encoding="utf-8")
    assert text.count(_ROW_BEFORE) == 1
    if value is not None:
        text = text.replace(_ROW_BEFORE, f"{_ROW_BEFORE}Tray lock:      {value}\n")
    return build_report(parse_cyanrip_log(text), generated_at="2026-12-03T00:00:00Z")


def _codes(report: dict) -> list[tuple[str, str]]:  # type: ignore[type-arg]  # plain dict
    return [(i["code"], i["severity"]) for i in report["issues"]]


def test_a_held_lock_is_said_and_raises_nothing() -> None:
    report = _report("held by cyanrip (--lock-tray)")
    block = report["rip"]["tray_lock"]
    assert block["state"] == notes.TRAY_LOCK_HELD
    assert block["reason"] is None
    assert "held the drive's tray shut" in block["sentence"]
    assert TRAY_LOCK_NOT_HELD_ISSUE not in {c for c, _ in _codes(report)}


def test_a_refused_lock_is_information_in_the_drives_words() -> None:
    report = _report("not held: the drive refused it (sense key 5h, ASC 24h, ASCQ 00h)")
    block = report["rip"]["tray_lock"]
    assert block["state"] == notes.TRAY_LOCK_NOT_HELD
    assert (block["sense_key"], block["asc"], block["ascq"]) == (5, 0x24, 0)
    assert "sense key 5h, ASC 24h" in block["sentence"]
    assert "not a failure" in block["sentence"]
    # Information, never a warning or an error: the reads are unchanged.
    assert (TRAY_LOCK_NOT_HELD_ISSUE, "info") in _codes(report)
    assert (TRAY_LOCK_NOT_HELD_ISSUE, "warning") not in _codes(report)


def test_no_row_is_not_present_never_not_held() -> None:
    """`.35` and `.36` print no row; nothing was asked, so nothing is said."""
    report = _report(None)
    assert report["rip"]["tray_lock"]["state"] == notes.TRAY_LOCK_NOT_PRESENT
    assert TRAY_LOCK_NOT_HELD_ISSUE not in {c for c, _ in _codes(report)}


def test_an_unknown_wording_is_not_determined_and_said() -> None:
    report = _report("locked, probably")
    block = report["rip"]["tray_lock"]
    assert block["state"] == notes.TRAY_LOCK_UNRECOGNISED
    assert "not determined" in block["sentence"]
    assert (TRAY_LOCK_NOT_HELD_ISSUE, "info") in _codes(report)


@pytest.mark.parametrize("value", [None, 3, "held", object()])
def test_a_missing_or_odd_reading_is_not_present(value: object) -> None:
    assert report_block(value)["state"] == notes.TRAY_LOCK_NOT_PRESENT
    assert findings(report_block(value)) == []


@given(st.text(max_size=200))
def test_the_block_and_its_findings_never_raise(value: str) -> None:
    block = report_block(notes.read_tray_lock(value))
    assert block["state"] in notes.TRAY_LOCK_STATES
    assert isinstance(findings(block), list)
    assert findings(value) == []
