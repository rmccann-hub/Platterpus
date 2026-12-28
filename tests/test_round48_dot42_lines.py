# SPDX-License-Identifier: GPL-3.0-only
"""cyanrip `.42`'s new lines, read before any release prints them (TASKS R475).

`.42` was built on 2026-12-28 (`cyanrip@94c041a0`) and is not published. Two of its
changes reach a line we read:

* the drive's speed asked for again at exit (their US-91): `Speed at exit:`, a row
  no build printed before, in both its values (`src/drive_caps.c:182-186`);
* `cyanrip -f` ending on a rip's own three lines when its disc is gone (their US-95),
  where every build before it went on reading an empty drive.

Its third, the reworded `Speed:` line, is one our readers took already (our round 48
lap 4 S8); it is held here on the exact text. Each text is from their source; no drive
has printed one. Text only; no audio (Critical rule 8).
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

import pytest
from hypothesis import given
from hypothesis import strategies as st

from platterpus.parsers import cyanrip_run_notes as notes
from platterpus.parsers.cyanrip_log import parse_cyanrip_log
from platterpus.parsers.cyanrip_offset_search import accept, parse_found_offset
from platterpus.read_speed_lock import judge_speed_lock
from platterpus.rip_report import build_report

_LOG: Final[str] = (
    Path(__file__).parent / "fixtures" / "cyanrip_fork_golden_reference_r47_dot40.log"
).read_text(encoding="utf-8")
_STALLS: Final[str] = "Read stalls:    none (no read exceeded 10s)\n"
_ASKED: Final[str] = "best speed asked of the drive again, which reported no error"
_FAILED: Final[str] = "asking the drive for its best speed again failed"
_SPEED: Final[str] = "4x asked of the drive, which reported no error"

_NO_DISC: Final[str] = (
    "Drive answered a read with no disc present (sense key 2h, ASC 3Ah, ASCQ 02h, "
    "tray open), stopping!"
)
_CHANGED: Final[str] = "Drive media changed, stopping!"
_NO_ANSWER: Final[str] = (
    "Drive media change query failed (libcdio error -5): the drive stopped answering, "
    "so nothing more is read; stopping!"
)


def _with_row(value: str) -> str:
    assert _LOG.count(_STALLS) == 1
    return _LOG.replace(_STALLS, f"{_STALLS}Speed at exit:  {value}\n")


@pytest.mark.parametrize(("value", "noted"), [(_ASKED, False), (_FAILED, True)])
def test_speed_at_exit_is_kept_and_only_a_failure_is_noted(
    value: str, noted: bool
) -> None:
    parsed = parse_cyanrip_log(_with_row(value))
    assert parsed.speed_at_exit == value
    assert parsed.unrecognised_lines == ()
    report = build_report(parsed)
    assert report["rip"]["speed_at_exit"] == value
    found = [i for i in report["issues"] if i["code"] == notes.SPEED_NOT_PUT_BACK_ISSUE]
    assert len(found) == noted
    assert not noted or ("may stay slow" in found[0]["message"])
    assert not noted or found[0]["severity"] == "info"


def test_a_log_without_the_row_says_nothing_of_it() -> None:
    parsed = parse_cyanrip_log(_LOG)
    assert parsed.speed_at_exit == ""
    assert build_report(parsed)["rip"]["speed_at_exit"] is None


def test_the_reworded_speed_line_is_a_request_and_not_an_answer() -> None:
    row = next(line for line in _LOG.splitlines() if line.startswith("Speed:"))
    parsed = parse_cyanrip_log(_LOG.replace(row, f"Speed:          {_SPEED}"))
    assert parsed.ripping_info.speed_line == _SPEED
    assert parsed.ripping_info.speed_changeable is None
    assert parsed.unrecognised_lines == ()
    lock = judge_speed_lock(parsed, asked_speed=4, before={})
    assert not lock.locked, "a slower pass may still be asked for"


@pytest.mark.parametrize("line", [_NO_DISC, _CHANGED, _NO_ANSWER])
def test_a_search_whose_disc_left_says_so_and_saves_nothing(line: str) -> None:
    """All three lines a rip stops on, and with an offset one track had agreed on."""
    found = parse_found_offset(
        f"Offset of +667 found in track 1, trying to confirm with another\n\n{line}\n"
    )
    assert found.disc_gone == line
    decision = accept(found)
    assert decision.offset is None
    assert "the disc left the drive" in decision.reason and line in decision.reason
    assert "try again" in decision.reason


def test_a_search_that_finished_is_untouched() -> None:
    found = parse_found_offset("Drive offset of +667 found (confidence: 14)!\n")
    assert found.disc_gone == "" and accept(found).offset == 667


@given(st.one_of(st.text(max_size=900), st.none(), st.integers(), st.binary()))
def test_the_row_s_readers_never_raise(value: object) -> None:
    kept = notes.read_speed_at_exit(value)
    assert "\n" not in kept and len(kept) <= 400
    assert isinstance(notes.speed_at_exit_findings(value), list)
