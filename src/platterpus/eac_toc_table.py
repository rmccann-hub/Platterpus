# SPDX-License-Identifier: GPL-3.0-only
"""The EAC-layout log's *TOC of the extracted CD*, and a partial rip's whole disc (R369).

The table moved here from ``eac_log_export.py`` with R369, which gave it the
whole disc's rows; the log calls :func:`toc_block`.

**Why this exists.** EAC prints the whole disc's table of contents in that table,
whatever was extracted. Our EAC-layout log printed only the tracks of the rip,
with a *partial* note in the heading. MusicBrainz Picard reads a disc ID from
that table (*Lookup CD* from a ripping log), and it finds the table by its
column layout, so it never sees the note: given a rip of tracks 1 and 2 of a
14-track disc, it computed the ID of a two-track disc and said nothing. Of the
244 EAC-layout logs filed on `evidence` by round 45, 119 partial rips gave
Picard a wrong disc ID that way, and 49 more were refused (`TASKS.md` R369).

**Where the whole table comes from.** The disc scan (``cyanrip -I``) prints
MusicBrainz's submission address, whose ``toc`` is the disc's table of contents
(``submit_url_toc.py`` reads it). Its offsets are each audio track's start plus
the 150-sector lead-in; EAC's *Start sector* is the same start without them, and
each track ends one sector before the next one starts (the last, one before the
lead-out). So every row is derived from the disc's own TOC, not guessed.

**Which disc.** The scan is of the disc in the drive NOW; the rip was of the disc
in the drive THEN. A table from another disc would be worse than none, so the
TOC is used only when the MusicBrainz disc ID computed from it is the one the
ripper's own log printed (``DiscID:``). When they differ, or either is missing,
there are no rows, and the caller says so instead of printing the selected
tracks alone (which a reader of the table would take for a shorter disc).
"""

from __future__ import annotations

import base64
import hashlib
import logging
from collections.abc import Sequence
from typing import Final

from platterpus.parsers.rip_log import RipLog
from platterpus.session_gap import end_sentence as session_gap_sentence
from platterpus.submit_url_toc import DiscToc

log = logging.getLogger(__name__)

#: The lead-in every MusicBrainz offset carries: 2 seconds of 75 sectors.
LEAD_IN_SECTORS: Final[int] = 150

#: One row of the table: the track number, and its start and end sectors (both
#: ``None`` for a track the TOC does not list, which is a data track).
TocRow = tuple[int, int | None, int | None]


def musicbrainz_disc_id(toc: DiscToc) -> str:
    """The MusicBrainz disc ID of ``toc`` (https://musicbrainz.org/doc/Disc_ID_Calculation).

    SHA-1 of the first and last track numbers, the lead-out and 99 offsets, in
    upper-case hex, then base64 with MusicBrainz's three substitutions.
    """
    offsets = toc.offsets
    text = f"{toc.first_track:02X}{toc.last_track:02X}{toc.lead_out:08X}" + "".join(
        f"{offsets[i] if i < len(offsets) else 0:08X}" for i in range(99)
    )
    # MusicBrainz's own definition of the ID, not a security use of SHA-1.
    digest = hashlib.sha1(text.encode("ascii"), usedforsecurity=False).digest()
    encoded = base64.b64encode(digest).decode("ascii")
    return encoded.replace("+", ".").replace("/", "_").replace("=", "-")


def whole_disc_rows(
    toc: DiscToc | None, disc_track_total: int | None, ripped_disc_id: object
) -> list[TocRow] | None:
    """Every track of the disc as ``(number, start, end)``, or None. Never raises.

    None when there is no TOC, when its disc ID is not ``ripped_disc_id`` (the
    rip's own, so the scan is known to be of the same disc), or when the TOC does
    not fit inside ``disc_track_total`` (which counts a data track the TOC
    leaves out). A track number the TOC does not list gets ``None`` sectors,
    as the table already prints a data track.
    """
    if toc is None or not isinstance(ripped_disc_id, str) or not ripped_disc_id:
        return None
    if musicbrainz_disc_id(toc) != ripped_disc_id:
        return None
    total = disc_track_total or toc.last_track
    if total < toc.last_track:
        return None
    starts = [offset - LEAD_IN_SECTORS for offset in toc.offsets]
    if starts[0] < 0:
        return None
    ends = [start - 1 for start in starts[1:]] + [toc.lead_out - LEAD_IN_SECTORS - 1]
    rows: list[TocRow] = []
    for number in range(1, total + 1):
        index = number - toc.first_track
        if 0 <= index < len(starts):
            rows.append((number, starts[index], ends[index]))
        else:
            rows.append((number, None, None))
    return rows


# --- The table itself, as the EAC-layout log prints it ------------------------

# The TOC's columns are too narrow for the sentence above, so an unmeasured cell
# gets this instead. Same rule: name the gap, never compute a value from nothing.
_UNMEASURED = "  ?"


def _msf(sectors: int) -> str:
    """Sector count → EAC's ``M:SS.FF`` (75 sectors == 1 second == 75 frames)."""
    return f"{sectors // 75 // 60}:{sectors // 75 % 60:02d}.{sectors % 75:02d}"


#: EAC's column header and the rule under it, byte for byte.
_TOC_COLUMNS: Final[tuple[str, str]] = (
    "     Track |   Start  |  Length  | Start sector | End sector ",
    "    ---------------------------------------------------------",
)


def toc_block(
    rip_log: RipLog,
    disc_track_total: int | None = None,
    disc_toc: DiscToc | None = None,
) -> list[str]:
    """EAC's "TOC of the extracted CD" table, derived from the per-track sectors.

    EAC's Start and Length columns are pure functions of the disc geometry that
    cyanrip already reports as each track's Start/End LSN, so this table is
    *derived*, not approximated: run against a real EAC log of the reference
    disc it reproduces every row exactly (verified 2026-07-27).

    Rendered only when every track carries its sectors — a partial table would
    invite the reader to trust a gap. Column widths match EAC's byte for byte.

    **A partial rip** (fewer tracks than the disc has) gets the WHOLE disc's
    table, as EAC prints it, from ``disc_toc`` (TASKS R369): the selected tracks
    alone read as a shorter disc, and Picard computed that disc's ID from them.
    Without a TOC known to be this disc's, it prints no rows and says why.
    """
    tracks = rip_log.tracks
    # EAC always prints the WHOLE disc's TOC. Platterpus can rip a subset (the
    # per-track "Rip?" column → cyanrip -l), and a 4-row table under EAC's header
    # would read as a 4-track disc. Say which it is (review finding, 2026-07-28).
    if disc_track_total and disc_track_total > len(tracks):
        return _partial_toc_block(rip_log, disc_track_total, disc_toc)
    if not tracks or all(
        t.start_sector is None or t.end_sector is None for t in tracks
    ):
        return []  # nothing measured at all — no table to draw
    out = ["TOC of the extracted CD", "", *_TOC_COLUMNS]
    for track in tracks:
        number = f"{track.number:>5}" if isinstance(track.number, int) else "    ?"
        start, end = track.start_sector, track.end_sector
        if start is None or end is None or end < start:
            # A data track carries no LSN lines, and a garbled log can invert
            # them. Keep the row — dropping it would silently renumber the disc —
            # but say the geometry is unknown rather than print a computed
            # nonsense duration (review finding, 2026-07-28).
            out.append(
                f"    {number}  | {_UNMEASURED:>8} | {_UNMEASURED:>8} | "
                f"{_UNMEASURED:>9}    | {_UNMEASURED:>8}   "
            )
            continue
        out.append(_toc_row(number, start, end))
    out.extend(_session_gap_rows(tracks))
    out.append("")
    out.append("")
    return out


def _toc_row(number: str, start: int, end: int) -> str:
    """One measured row of EAC's table, its widths byte for byte."""
    return (
        f"    {number}  | {_msf(start):>8} | "
        f"{_msf(end - start + 1):>8} | {start:>9}    | {end:>8}   "
    )


def _session_gap_rows(tracks: Sequence[object]) -> list[str]:
    """A row of our own under EAC's table (TASKS R192): an End sector above that
    `.35` says it cut by assumption (`Session gap:`), so the table does not read
    as a measured session layout. Only when the log printed the line."""
    rows: list[str] = []
    for track in tracks:
        note = session_gap_sentence(getattr(track, "session_gap", None))
        number = getattr(track, "number", None)
        if note and isinstance(number, int):
            rows.append(f"    Track {number:>2}'s end sector: {note}.")
    return rows


def _partial_toc_block(
    rip_log: RipLog, disc_track_total: int, disc_toc: DiscToc | None
) -> list[str]:
    """The table for a rip of fewer tracks than the disc has (TASKS R369).

    With the disc's own TOC (checked against the rip's disc ID), every track of
    the disc, as EAC prints it; the selected tracks' sections follow as usual.
    Without one, no rows at all: a table of the selected tracks alone is read,
    by Picard and by a person, as the table of a shorter disc.
    """
    tracks = rip_log.tracks
    selected = len(tracks)
    rows = whole_disc_rows(
        disc_toc, disc_track_total, getattr(rip_log, "disc_id", None)
    )
    if rows is None:
        if all(t.start_sector is None or t.end_sector is None for t in tracks):
            return []  # nothing measured and no TOC: no table, as before R369
        return [
            f"TOC of the extracted CD  (partial — {selected} of {disc_track_total} "
            "disc tracks were selected for this rip)",
            "",
            "    Not printed: the whole disc's table of contents could not be read",
            "    for this disc, and a table of the selected tracks alone would",
            "    describe a shorter disc to a program that reads its disc ID here.",
            "",
            "",
        ]
    _note_disagreements(tracks, rows)
    out = [
        f"TOC of the extracted CD  (the whole disc's; {selected} of its "
        f"{disc_track_total} tracks were selected for this rip)",
        "",
        *_TOC_COLUMNS,
    ]
    for number, start, end in rows:
        if start is None or end is None:
            out.append(
                f"    {number:>5}  | {_UNMEASURED:>8} | {_UNMEASURED:>8} | "
                f"{_UNMEASURED:>9}    | {_UNMEASURED:>8}   "
            )
        else:
            out.append(_toc_row(f"{number:>5}", start, end))
    out.extend(_session_gap_rows(tracks))
    out.append("")
    out.append("")
    return out


def _note_disagreements(tracks: Sequence[object], rows: list[TocRow]) -> None:
    """Log a selected track whose own sectors differ from the disc's TOC.

    The table prints the TOC's (EAC's table is the drive's TOC too); a
    difference is worth a line in the app log, not a guess in the archival one.
    """
    by_number = {number: (start, end) for number, start, end in rows}
    for track in tracks:
        number = getattr(track, "number", None)
        own = (getattr(track, "start_sector", None), getattr(track, "end_sector", None))
        if isinstance(number, int) and None not in own:
            toc = by_number.get(number)
            if toc is not None and toc != own:
                log.warning(
                    "EAC-layout log: track %s's sectors %s differ from the disc's "
                    "TOC %s; the table prints the TOC's",
                    number,
                    own,
                    toc,
                )
