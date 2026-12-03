"""Tests for platterpus.eac_header_rows: the EAC-layout log's Gap handling row
(TASKS R219) and its encoder provenance line (TASKS R220).

Every input that a real rip produced is read from a filed log, not typed here:
the round 40 repeat rip (`.32`, the reference disc, track 9 undecided) and the
fork's round 42 golden reference (track 3 unknown).
"""

from __future__ import annotations

from pathlib import Path
from typing import Final

from evidence_paths import evidence
from hypothesis import given
from hypothesis import strategies as st

from platterpus.eac_header_rows import APPENDED, UNREPORTED, gap_handling
from platterpus.eac_log_export import render_eac_style_log
from platterpus.parsers.cyanrip_log import parse_cyanrip_log
from platterpus.parsers.rip_log import RippingInfo

_FIXTURES: Final[Path] = Path(__file__).resolve().parent / "fixtures"
#: The round 40 repeat rip of the reference disc: `.32` reports track 9 as
#: `94 or 95 frames (undecided)`, every other pregap measured and merged.
_ROUND40_RIP: Final[str] = "docs/handshake/artifactsround40/round40fullrepeatrip2.log"
#: The fork's round 42 golden reference: track 3 `unknown (sub-channel unreadable)`.
_R42_GOLDEN: Final[Path] = _FIXTURES / "cyanrip_fork_golden_reference_r42.log"


def _gap_row(text: str) -> str:
    """The Gap handling row of the EAC-layout log rendered from ``text``."""
    rendered = render_eac_style_log(parse_cyanrip_log(text))
    rows = [line for line in rendered.splitlines() if line.startswith("Gap handling")]
    assert len(rows) == 1, rows
    return rows[0].split(":", 1)[1].strip()


def test_round40_names_track_9_instead_of_undetermined() -> None:
    """R219 on the filed log that showed it: track 9 undecided, the rest merged.

    Before 2026-12-03 this row read "(undetermined: the ripper could not measure
    a pregap)" for the whole disc; the wording here is TASKS R219's.
    """
    text = evidence(_ROUND40_RIP).read_text(encoding="utf-8", errors="replace")
    assert "pregap of track 9: 94 or 95 frames (undecided)" in text
    assert _gap_row(text) == (
        "Appended to previous track (track 9's pregap undecided: 94 or 95 frames)"
    )


def test_r42_golden_names_the_unknown_track_with_its_reason() -> None:
    """An unknown pregap carries the ripper's reason, screened, beside the policy."""
    text = _R42_GOLDEN.read_text(encoding="utf-8", errors="replace")
    assert "pregap of track 3 unknown (sub-channel unreadable)" in text
    assert _gap_row(text) == (
        "Appended to previous track (track 3's pregap unknown: sub-channel unreadable)"
    )


def test_every_undecided_track_is_named_in_order() -> None:
    """Two undecided tracks are both named, joined, in the order printed."""
    row = gap_handling(
        RippingInfo(
            gap_detection=(
                "160 frame pregap in track 2, merging into track 1; "
                "pregap of track 9: 94 or 95 frames (undecided); "
                "pregap of track 12 unknown"
            )
        ),
        True,
    )
    assert row == (
        f"{APPENDED} (track 9's pregap undecided: 94 or 95 frames; "
        "track 12's pregap unknown)"
    )


def test_an_undecided_track_does_not_rescue_an_unreported_policy() -> None:
    """A policy EAC has no wording for stays unreported, undecided track or not."""
    row = gap_handling(
        RippingInfo(
            gap_detection=(
                "90 frame pregap in track 4, dropping; "
                "pregap of track 9: 94 or 95 frames (undecided)"
            )
        ),
        True,
    )
    assert row == UNREPORTED


def test_a_control_character_in_the_reason_is_escaped() -> None:
    """The reason is the ripper's text echoed into an archival file: screened."""
    row = gap_handling(
        RippingInfo(gap_detection="pregap of track 5 unknown (bad\x1b[2Jread)"), True
    )
    assert "\x1b" not in row
    assert row.startswith(f"{APPENDED} (track 5's pregap unknown: bad")


@given(st.text(max_size=400), st.booleans())
def test_gap_handling_never_raises(text: str, cyanrip: bool) -> None:
    """The Gaps block is the ripper's text: any of it yields a row, never an error."""
    row = gap_handling(RippingInfo(gap_detection=text), cyanrip)
    assert isinstance(row, str) and row
    assert "\n" not in row
