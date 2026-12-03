"""Tests for platterpus.eac_header_rows: the EAC-layout log's Gap handling row
(TASKS R219) and its encoder provenance line (TASKS R220).

Every input that a real rip produced is read from a filed log, not typed here:
the round 40 repeat rip (`.32`, the reference disc, track 9 undecided) and the
fork's round 42 golden reference (track 3 unknown).
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Final

from evidence_paths import evidence
from hypothesis import given
from hypothesis import strategies as st

from platterpus.eac_header_rows import (
    APPENDED,
    UNREPORTED,
    encoder_lines,
    gap_handling,
)
from platterpus.eac_log_export import render_eac_style_log
from platterpus.parsers.cyanrip_log import parse_cyanrip_log
from platterpus.parsers.rip_log import RippingInfo, parse_rip_log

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


# --- R220: the encoder that ran --------------------------------------------------

#: What the launch-time probe found on the host; NOT what encoded the files.
_HOST_TOOLS: Final[dict[str, str]] = {"flac": "1.5.0", "metaflac": "1.5.0"}


def _header(rendered: str) -> list[str]:
    """The attribution header: every line above the first blank one."""
    return rendered.split("\n\n", 1)[0].splitlines()


def test_round40_names_cyanrip_and_the_libavcodec_its_log_states() -> None:
    """R220 on a filed log: cyanrip's own `Encoder:` row, never the host's flac."""
    text = evidence(_ROUND40_RIP).read_text(encoding="utf-8", errors="replace")
    parsed = parse_cyanrip_log(text)
    assert parsed.ripping_info.encoder == (
        "libavformat 62.12.102, libavcodec 62.28.102 (8.1.2)"
    )
    header = _header(render_eac_style_log(parsed, encoder_versions=_HOST_TOOLS))
    assert (
        "  FLAC encoder: cyanrip, in-process, with libavformat 62.12.102, "
        "libavcodec 62.28.102 (8.1.2)." in header
    )
    assert not any("flac 1.5.0" in line or "metaflac" in line for line in header)


def test_a_repaired_track_names_host_flac_for_that_track_only() -> None:
    """Host flac re-encodes a CTDB-repaired track (`adapters/flac_rewrite.py`)."""
    text = evidence(_ROUND40_RIP).read_text(encoding="utf-8", errors="replace")
    # A stand-in for CTDB's result with the attributes the repair reader asks of
    # it (`track_record_sources.repaired_tracks_by_number`); what it lacks (the
    # after-repair check) this line does not read.
    repaired = SimpleNamespace(
        repair=SimpleNamespace(
            status=SimpleNamespace(value="repaired"),
            entry_id="1",
            confidence=60,
            tracks=[SimpleNamespace(track=5)],
        ),
        after_repair=None,
    )
    header = _header(
        render_eac_style_log(
            parse_cyanrip_log(text),
            encoder_versions=_HOST_TOOLS,
            ctdb_result=repaired,
        )
    )
    assert "  Re-encoded after a CTDB repair, by flac 1.5.0: track 5." in header
    assert any(
        line.startswith("  FLAC encoder: cyanrip, in-process") for line in header
    )


def test_a_repair_with_no_measured_flac_says_so() -> None:
    """No probe answer: the tool is still named, its version said to be unmeasured."""
    lines = encoder_lines(False, RippingInfo(), {}, [12, 3])
    assert lines == [
        "  Re-encoded after a CTDB repair, by flac (version not measured): tracks 3, 12."
    ]


def test_a_log_another_ripper_wrote_gets_no_encoder_line() -> None:
    """What encoded a legacy-format rip is not knowable from its log."""
    legacy = (_FIXTURES / "rip_log_legacy_format.log").read_text(
        encoding="utf-8", errors="replace"
    )
    header = _header(
        render_eac_style_log(parse_rip_log(legacy), encoder_versions=_HOST_TOOLS)
    )
    assert not any("encoder" in line.casefold() for line in header)


def test_a_second_encoder_row_at_disc_level_is_not_determined() -> None:
    """The echo guard: a copy after cyanrip's (e.g. in a tag) is never believed."""
    text = evidence(_ROUND40_RIP).read_text(encoding="utf-8", errors="replace")
    forged = text.replace(
        "Album artist:   The Police\n",
        "Album artist:   The Police\nEncoder:        forged 1.0\n",
        1,
    )
    assert forged != text
    assert parse_cyanrip_log(forged).ripping_info.encoder == ""
