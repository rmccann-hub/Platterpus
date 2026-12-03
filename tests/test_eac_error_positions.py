"""Which read an error-positions row describes (TASKS R131), and where a read was
unsure in the EAC-layout log (TASKS R44).

Real inputs first: the 2026-11-14 repeat rip of the reference disc (round 40),
whose securing pass replaced track 3 and re-read track 5 without keeping it, and
the 2026-10-22 damaged-disc rip (round 36), whose verified-read chase replaced
track 16, the one track with positions.
"""

from __future__ import annotations

import json
from typing import Any, Final

from evidence_paths import evidence

from platterpus import error_positions as ep
from platterpus import isrc_provenance as ip
from platterpus.rip_report import build_report

#: The round 40 repeat rip: track 3 replaced by the securing pass, track 5 re-read
#: and not replaced (`read_speed.retried_tracks`).
_ROUND40_REPORT: Final[str] = (
    "docs/handshake/artifactsround40/round40fullrepeatrip1report.json"
)


def _report(original: str) -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads(evidence(original).read_text(encoding="utf-8"))
    return loaded


def _record(*numbers: int) -> str:
    """A `/10` record with one clean row per track number."""
    rows = [
        {
            "number": n,
            "cd_track": n,
            "audio_ripped": True,
            "paranoia_all_reads": {"READ": 45, "READERR": 0, "SKIP": 0},
            "error_positions": [],
            "error_positions_dropped": 0,
        }
        for n in numbers
    ]
    return json.dumps(
        {"schema": "cyanrip-diagnostics/10", "rip": {"track_state": rows}}
    )


# --- R131: the row says which read it describes -------------------------------------


def test_round40_track_3s_block_crcs_are_the_album_pass_not_the_file() -> None:
    """The run R131 was found on: track 3's row carries the album pass's block
    CRCs beside a copy CRC from the securing pass's read, and now says so."""
    report = _report(_ROUND40_REPORT)
    retried = report["read_speed"]["retried_tracks"]
    rows = {row["number"]: row for row in report["disc"]["error_positions"]["tracks"]}
    # The symptom, as filed: an album-pass row beside a later read's copy CRC.
    assert report["disc"]["error_positions"]["describes"] == "album pass"
    assert rows[3]["block_crcs_state"] == "read" and rows[3]["block_crcs"]
    assert report["tracks"][2]["copy_crc"] == "59D352DD"

    kept = ep.kept_reads_by_track(retried)
    assert kept == {3: "securing_pass", 5: "first_read"}


def test_each_row_says_whether_a_later_pass_reread_it_and_which_read_is_kept() -> None:
    retried = _report(_ROUND40_REPORT)["read_speed"]["retried_tracks"]
    block = ep.report_block(ip.parse_isrcs(_record(1, 3, 5)), retried)
    rows = {row["number"]: row for row in block["tracks"]}
    assert (rows[1]["reread_by_later_pass"], rows[1]["kept_read"]) == (
        False,
        "first_read",
    )
    assert (rows[3]["reread_by_later_pass"], rows[3]["kept_read"]) == (
        True,
        "securing_pass",
    )
    assert (rows[5]["reread_by_later_pass"], rows[5]["kept_read"]) == (
        True,
        "first_read",
    )


def test_without_the_workers_record_both_facts_are_null_never_false() -> None:
    """A report written with no `retried_tracks` cannot say no later pass ran."""
    block = ep.report_block(ip.parse_isrcs(_record(1)))
    (row,) = block["tracks"]
    assert row["reread_by_later_pass"] is None
    assert row["kept_read"] is None


def test_the_facts_reach_the_written_report() -> None:
    retried = _report(_ROUND40_REPORT)["read_speed"]["retried_tracks"]
    block = ep.report_block(ip.parse_isrcs(_record(3)), retried)
    report = build_report(None, disc={"error_positions": block})
    (row,) = report["disc"]["error_positions"]["tracks"]
    assert row["kept_read"] == "securing_pass"
    assert row["reread_by_later_pass"] is True
