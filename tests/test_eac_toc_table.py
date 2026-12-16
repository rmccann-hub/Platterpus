# SPDX-License-Identifier: GPL-3.0-only
"""A partial rip's *TOC of the extracted CD* is the whole disc's (TASKS R369).

The rule Picard applies to the table is held in ``test_picard_reads_our_log.py``;
this file holds :mod:`platterpus.eac_toc_table`'s own edges (a data track, a
disc that starts past track 1, a TOC that does not fit, a disc ID that does not
match) and the window handing the scan's TOC to the log it writes.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any, Final

import pytest
from conftest import stop_window_threads
from PySide6.QtWidgets import QApplication
from test_ui_main_window import _make_window

from platterpus.eac_toc_table import musicbrainz_disc_id, whole_disc_rows
from platterpus.parsers.cd_info import DiscInfo
from platterpus.parsers.cyanrip_log import parse_cyanrip_log
from platterpus.sibling_names import eac_log_name
from platterpus.submit_url_toc import DiscToc, toc_from_submit_url

#: The reference disc's start sectors, as EAC's own log of it prints them.
_RELATIVE: Final[tuple[int, ...]] = (
    0, 14487, 28067, 49920, 72570, 90642, 109175, 128757,
    145662, 159237, 178332, 200862, 224510, 246527,
)  # fmt: skip
#: Its last end sector, as EAC's log prints it.
_LAST_END: Final[int] = 268706
#: cyanrip's MusicBrainz address for it: absolute sectors (each + 150).
_URL: Final[str] = (
    "https://musicbrainz.org/cdtoc/attach?id=x&tracks=14&toc=1+14+"
    + "+".join(str(n + 150) for n in (_LAST_END + 1, *_RELATIVE))
)
#: The disc ID cyanrip printed for it (``DiscID:``), the oracle here.
_DISC_ID: Final[str] = "pNtImOkdBm9RMBIalzx0w9cfsYY-"
_FORK_LOG: Final[Path] = (
    Path(__file__).resolve().parents[1]
    / "output_reference"
    / "cyanrip_fork_flac"
    / "cyanrip_fork_police_classics.log"
)


@pytest.fixture()
def teardown_threads(qapp: QApplication) -> Any:
    """Windows made by the test, their threads joined before the next test."""
    created: list[Any] = []

    def factory(**kwargs: Any) -> Any:
        window = _make_window(qapp, **kwargs)
        created.append(window)
        return window

    yield factory
    for window in created:
        stop_window_threads(window)
        window.deleteLater()


def _toc() -> DiscToc:
    toc = toc_from_submit_url(_URL)
    assert toc is not None, "the reference address no longer parses"
    return toc


def test_the_disc_id_of_the_scans_toc_is_the_one_cyanrip_printed() -> None:
    """The ID is MusicBrainz's, computed from the address the scan printed;
    the oracle is cyanrip's own ``DiscID:`` line for the same disc."""
    assert musicbrainz_disc_id(_toc()) == _DISC_ID
    assert f"DiscID:         {_DISC_ID}" in _FORK_LOG.read_text(encoding="utf-8")


def test_every_row_is_eacs_start_and_end_sector() -> None:
    """Start sectors are EAC's (the address's less 150); each track ends one
    sector before the next starts, the last one before the lead-out."""
    rows = whole_disc_rows(_toc(), 14, _DISC_ID)
    assert rows is not None
    assert [row[1] for row in rows] == list(_RELATIVE)
    assert [row[2] for row in rows] == [*(s - 1 for s in _RELATIVE[1:]), _LAST_END]
    assert [row[0] for row in rows] == list(range(1, 15))


def test_a_data_track_past_the_tocs_audio_tracks_keeps_its_row_unmeasured() -> None:
    """``disc_track_total`` counts a data track MusicBrainz's TOC leaves out; its
    row stays, with no sectors, as the table prints a data track already."""
    rows = whole_disc_rows(_toc(), 15, _DISC_ID)
    assert rows is not None
    assert rows[-1] == (15, None, None)
    assert all(start is not None for _, start, _end in rows[:14])


def test_a_disc_whose_audio_starts_past_track_one_numbers_its_rows_from_one() -> None:
    """A TOC from track 2 (a data track first) puts track 1's row first, unmeasured."""
    toc = _toc()
    moved = replace(toc, first_track=2, last_track=15)
    rows = whole_disc_rows(moved, 15, musicbrainz_disc_id(moved))
    assert rows is not None
    assert rows[0] == (1, None, None)
    assert rows[1] == (2, 0, 14486)


@pytest.mark.parametrize(
    ("total", "disc_id", "why"),
    [
        (13, _DISC_ID, "the TOC lists more tracks than the disc has"),
        (14, "", "the rip printed no disc ID"),
        (14, None, "the rip's disc ID is missing"),
        (14, "x" * 28, "the TOC is another disc's"),
    ],
)
def test_no_rows_when_the_toc_cannot_be_known_to_be_this_discs(
    total: int, disc_id: object, why: str
) -> None:
    assert whole_disc_rows(_toc(), total, disc_id) is None, why
    assert whole_disc_rows(None, 14, _DISC_ID) is None


def test_the_window_hands_the_scans_toc_to_a_partial_rips_log(
    teardown_threads: Callable[..., Any], tmp_path: Path
) -> None:
    """REGRESSION GUARD (R369), where it happens: the log the window writes for
    a rip of tracks 1 and 2 lists all 14 of the scanned disc's tracks."""
    window = teardown_threads()
    window._config.write_eac_log_after_rip = True
    window._remember_disc_facts(
        DiscInfo(
            musicbrainz_disc_id=_DISC_ID, musicbrainz_submit_url=_URL, num_tracks=14
        )
    )
    window._current_num_tracks = 14
    parsed = parse_cyanrip_log(_FORK_LOG.read_text(encoding="utf-8"))
    rip_log = replace(parsed, tracks=parsed.tracks[:2])
    log_file = tmp_path / "Album.log"
    log_file.write_text("cyanrip log", encoding="utf-8")
    window._write_eac_log(rip_log, log_file)
    text = (tmp_path / eac_log_name(log_file.name)).read_text(encoding="utf-8")
    assert "(the whole disc's; 2 of its 14 tracks were selected for this rip)" in text
    # Track 14 was not ripped; its row is EAC's own, byte for byte (its log, line 47).
    assert "       14  | 54:47.02 |  4:55.55 |    246527    |   268706   " in text
