"""The TOCID, the drive's name and the quality a CTDB submission carries (TASKS R43).

The oracle for two of them is EAC's own log of the reference disc
(``output_reference/EAC_flac/eac_baseline_police_classics.log``, UTF-16): its CTDB
plugin printed the server's TOCID for the disc (line 257) and EAC named the drive
(line 7), from which the plugin made the name it sent.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Final

import pytest
from hypothesis import given
from hypothesis import strategies as st

from platterpus.ctdb.submission_names import (
    ctdb_drive_name,
    eac_plugin_drive_name,
    quality,
    toc_id,
)

_EAC_LOG: Final[Path] = (
    Path(__file__).resolve().parents[1]
    / "output_reference/EAC_flac/eac_baseline_police_classics.log"
)
_TOC: Final[str] = (
    "0:14487:28067:49920:72570:90642:109175:128757:145662:159237:178332:200862:"
    "224510:246527:268707"
)


def _eac_lines() -> list[str]:
    return _EAC_LOG.read_text(encoding="utf-16").splitlines()


def test_the_tocid_is_the_one_eacs_plugin_printed_for_this_disc() -> None:
    printed = [
        m["id"]
        for line in _eac_lines()
        if (m := re.match(r"\[CTDB TOCID: (?P<id>\S+)\] found", line)) is not None
    ]
    assert printed, "floor: the EAC log's TOCID line was read"
    assert set(printed) == {toc_id(_TOC)}


def test_the_drive_name_is_the_plugins_from_eacs_name_and_ours_from_cyanrips() -> None:
    """EAC: ``Used drive  : PIONEER BD-RW   BDR-209D   Adapter: 1  ID: 0``. The
    plugin's rule on EAC's name, and ours on cyanrip's banner (every report's
    ``rip.drive``) and the fork's ``Drive used:`` form, must give one string."""
    used = next(line for line in _eac_lines() if line.startswith("Used drive"))
    eac_name = used.split(":", 1)[1].split("Adapter:", 1)[0].strip()
    expected = eac_plugin_drive_name(eac_name)
    assert expected == "PIONEER  - BD-RW   BDR-209D"
    assert ctdb_drive_name("PIONEER  BD-RW   BDR-209D 1.51 SCSI CD-ROM") == expected
    assert ctdb_drive_name("PIONEER  BD-RW   BDR-209D (revision 1.51)") == expected


def test_an_eight_letter_vendor_is_not_padded_further() -> None:
    assert ctdb_drive_name("HL-DT-ST DVDRAM GH24NSD1 LG00 SCSI CD-ROM") == (
        "HL-DT-ST - DVDRAM GH24NSD1"
    )


@pytest.mark.parametrize(
    "banner", ["", "   ", None, 7, "PIONEER", "a\x00b c", "x" * 201]
)
def test_no_name_rather_than_a_wrong_one(banner: object) -> None:
    assert ctdb_drive_name(banner) == ""


def test_an_enhanced_cds_data_track_is_left_out_as_the_server_does() -> None:
    """``ctdb.php:136-137,199-218``: a ``-`` marks the data track (track 3 here, at
    280,107, the lead-out at 300,000); the audio run ends where it starts, less
    the 11,400-sector gap an Enhanced CD leaves between its sessions."""
    with_data = "0:14487:-280107:300000"
    audio_only = "0:14487:268707"
    assert toc_id(with_data) == toc_id(audio_only)


def test_quality_is_cuerippers() -> None:
    assert quality(0, 268707) == 100
    assert quality(10, 268707) == 80
    for bad in (-1, True, "0"):
        assert quality(bad, 268707) == 0  # type: ignore[arg-type]  # the refusal under test
    assert quality(0, 0) == 0


@given(st.text(max_size=300))
def test_the_two_readers_never_raise(text: str) -> None:
    result = toc_id(text)
    assert result is None or len(result) == 28
    assert isinstance(ctdb_drive_name(text), str)
