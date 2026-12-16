# SPDX-License-Identifier: GPL-3.0-only
"""Where a track's read was unsure, in EAC's ``Suspicious position`` layout (TASKS R44).

**Why this exists.** EAC's log says *where* it was unsure of a track, one
``Suspicious position`` line per spot, timed from the track's start. cyanrip's
``-j`` record lists, from ``.25``, every sector paranoia reported a hard read
error or a skip at (``error_positions.py`` reads it into the report's
``disc.error_positions``). Until this module the EAC-layout log printed none of
it, so a rip with read errors said how many in the report and never where in the
log a reader diffs against EAC's.

**The wording is agreed, not ours alone** (our round 43 lap 2 S29; the fork
accepted the build in its round 44 lap 3 S42, and checked the line's shape
against OPS's logchecker in its round 36 lap 5 S6): one line per run of adjacent
unsure sectors, under its track, the time from the track's start to the second,

    ``     Suspicious position 0:02:20``
    ``     Suspicious position 0:02:20 - 0:02:21``

and, where positions were not listed, two lines EAC does not have:

    ``     Suspicious positions not all listed: N more``
    ``     Suspicious positions outside this track's read: N``

**The subtraction** is the fork's answer to our round 36 question (their lap 5
S7): a position is the sector paranoia passed, and every read of a track seeks to
the read's start, which the track block prints as ``Start LSN:`` and, when the
read offset moves it, ``(with offset: N)``. So a position's place in the track
is ``lsn - N`` where the line carries ``N``, else ``lsn - Start LSN``
(:attr:`TrackResult.read_start_sector`, ``start_sector``).

**What each count means, so nothing is listed twice or lost:**

* The record holds one entry per report, so a sector reported twice is listed
  twice (the fork's round 43 lap 3 S11: track 17's 28 entries on 16 sectors). A
  position is a place, so sectors are de-duplicated before runs are made.
* Two runs that fall in the same second would print the same line twice; a run
  that starts in a second the previous line already covers is merged into it.
* ``N more`` counts the positions of this track this log does not list: the
  fork's dropped entries (it keeps the first 500 and the last 500,
  ``error_positions_dropped``), entries we could not read
  (``error_positions_not_kept``), and, when the log gives the track no start,
  every sector, since none can be placed.
* **Sectors outside the track's read are counted apart** (TASKS R380, the
  fork's round 46 lap 3 S22). The record's row for this track can name a sector
  past its end or before its start (a skip at sector 0 means paranoia had
  verified nothing, ``error_positions.py``). Counted in ``N more`` they told a
  reader that one more position IN the track was left out (0:05:00, past track
  18's end, read as *"1 more"*). EAC's ``Suspicious position`` lines are only
  ever a place in the track, so ``N more`` keeps that meaning, and the sectors
  outside get a line of their own, which says where they are not.
* An empty list prints nothing, as EAC prints nothing for a clean track; the
  report's note says what an empty list does not mean.

**A track a later pass re-read (TASKS R131, R44).** Each pass has its own
record. EAC's ``Suspicious position`` lines, which a reader and a logchecker
take to be about this copy, are printed from the record of the pass whose read
the file holds: the album pass's, or, when the securing pass's read replaced it,
the securing pass's (``disc.error_positions.securing_pass``, read from
2026-12-16; before that, a replaced track's own positions were in no record
this log read). Every other pass's positions are printed under a heading of
ours that says whose read they were and that the file does not hold it. A
verified-read chase's single reads are separate runs whose positions no block
carries, so a chased track prints none as EAC's.

Pure; no Qt, no I/O; never raises.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Final

from platterpus.error_positions import LSN_MAX, LSN_MIN
from platterpus.parsers.rip_log import TrackResult
from platterpus.verified_read_chase import KEPT_SECURING_PASS, KEPT_VERIFIED_REREAD

#: Sectors per second on an audio CD (Red Book).
SECTORS_PER_SECOND: Final[int] = 75

#: EAC's own prefix, five spaces and all (the fork read it in OPS's checker,
#: ``src/Parser/EAC/languages/en.json:14``, their round 36 lap 5 S6).
EAC_PREFIX: Final[str] = "     Suspicious position "
#: Ours, for positions of the track this log does not list: EAC has no such line.
NOT_ALL_LISTED: Final[str] = "     Suspicious positions not all listed: {count} more"
#: Ours, for sectors the row names outside the track's read (R380): nor this one.
OUTSIDE_THE_READ: Final[str] = (
    "     Suspicious positions outside this track's read: {count}"
)

#: Who replaced the album pass's read, by ``kept_read`` value.
_REPLACED_BY: Final[dict[str, str]] = {
    KEPT_SECURING_PASS: "the securing pass",
    KEPT_VERIFIED_REREAD: "a verified-read chase",
}


def securing_rows_by_track(block: object) -> dict[int, Mapping[str, object]]:
    """The securing pass's rows by track number (``securing_pass``, v53); ``{}`` if none."""
    if not isinstance(block, Mapping):
        return {}
    return rows_by_track(block.get("securing_pass"))


def rows_by_track(block: object) -> dict[int, Mapping[str, object]]:
    """The ``disc.error_positions`` rows by track number; ``{}`` when not read."""
    if not isinstance(block, Mapping) or block.get("state") != "read":
        return {}
    rows = block.get("tracks")
    found: dict[int, Mapping[str, object]] = {}
    for row in rows if isinstance(rows, list) else ():
        if isinstance(row, Mapping):
            number = row.get("number")
            if isinstance(number, int) and not isinstance(number, bool):
                found.setdefault(number, row)
    return found


def track_lines(
    row: Mapping[str, object] | None,
    track: TrackResult,
    securing_row: Mapping[str, object] | None = None,
) -> list[str]:
    """The lines for one track block, each section ending in a blank line, or ``[]``.

    ``row`` is the track's ``disc.error_positions`` row (:func:`rows_by_track`)
    and ``securing_row`` its securing pass row (:func:`securing_rows_by_track`);
    ``None`` is a log rendered with no such record, which prints nothing for it.
    """
    kept = str((row or {}).get("kept_read") or "")
    if kept == KEPT_SECURING_PASS and _was_read(securing_row):
        # The file holds the securing pass's read: its positions are EAC's.
        return _eac_section(securing_row, track) + _ours_section(
            row,
            track,
            "Album pass's unsure positions (not this file's read: the securing "
            "pass replaced it):",
        )
    replaced_by = _REPLACED_BY.get(kept)
    if replaced_by is None:
        out = _eac_section(row, track)
    else:
        out = _ours_section(
            row,
            track,
            f"Album pass's unsure positions (not this file's read: {replaced_by} "
            "replaced it):",
        )
    why = (
        "a verified-read chase replaced it"
        if kept == KEPT_VERIFIED_REREAD
        else "its re-read was not kept"
    )
    return out + _ours_section(
        securing_row,
        track,
        f"Securing pass's unsure positions (not this file's read: {why}):",
    )


def _was_read(row: Mapping[str, object] | None) -> bool:
    return row is not None and row.get("state") == "read"


def _timed(
    row: Mapping[str, object] | None, track: TrackResult
) -> tuple[list[str], int, int] | None:
    """A row's times (one per run of sectors), how many of the track's positions
    it does not list, and how many sectors fall outside the track's read (R380).

    ``None`` when the row was not read or names nothing at all.
    """
    if row is None or not _was_read(row):
        return None
    sectors = _distinct_sectors(row.get("positions"))
    unlisted = _count(row.get("error_positions_dropped")) + _count(
        row.get("error_positions_not_kept")
    )
    if not sectors and not unlisted:
        return None
    placed = _place(sectors, track)
    if placed is None:  # no start: none can be placed, and none shown outside
        return [], unlisted + len(sectors), 0
    offsets, outside = placed
    return [_span(first, last) for first, last in _runs(offsets)], unlisted, outside


def _eac_section(row: Mapping[str, object] | None, track: TrackResult) -> list[str]:
    """EAC's own lines, for the pass whose read the file holds."""
    timed = _timed(row, track)
    if timed is None:
        return []
    times, unlisted, outside = timed
    out = [f"{EAC_PREFIX}{time}" for time in times]
    if unlisted:
        out.append(NOT_ALL_LISTED.format(count=unlisted))
    if outside:
        out.append(OUTSIDE_THE_READ.format(count=outside))
    return [*out, ""]


def _ours_section(
    row: Mapping[str, object] | None, track: TrackResult, heading: str
) -> list[str]:
    """Another pass's positions, under a heading of ours that says whose they are."""
    timed = _timed(row, track)
    if timed is None:
        return []
    times, unlisted, outside = timed
    out = [f"     {heading}"]
    out.extend(f"       {time}" for time in times)
    if unlisted:
        out.append(f"       not all listed: {unlisted} more")
    if outside:
        out.append(f"       outside this track's read: {outside}")
    return [*out, ""]


def _count(value: object) -> int:
    """A non-negative count from the row, or 0."""
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return 0


def _distinct_sectors(positions: object) -> list[int]:
    """Every distinct, in-range sector the row lists, ascending."""
    found: set[int] = set()
    for entry in positions if isinstance(positions, list) else ():
        if not isinstance(entry, Mapping):
            continue
        lsn = entry.get("lsn")
        if (
            isinstance(lsn, int)
            and not isinstance(lsn, bool)
            and LSN_MIN <= lsn <= LSN_MAX
        ):
            found.add(lsn)
    return sorted(found)


def _place(sectors: Sequence[int], track: TrackResult) -> tuple[list[int], int] | None:
    """Each sector's offset into the track's read, and how many fell outside it.

    The read starts at ``(with offset: N)`` when the log printed it, else at
    ``Start LSN:``; it is as long as the track (``End LSN - Start LSN``). With no
    start at all, no sector can be placed: ``None``, and the caller counts them
    as not listed, since whether one lies outside cannot be said.
    """
    start = track.read_start_sector
    if start is None:
        start = track.start_sector
    if not isinstance(start, int):
        return None
    length: int | None = None
    if isinstance(track.start_sector, int) and isinstance(track.end_sector, int):
        length = track.end_sector - track.start_sector
    placed = [
        lsn - start
        for lsn in sectors
        if lsn >= start and (length is None or lsn - start <= length)
    ]
    return placed, len(sectors) - len(placed)


def _runs(offsets: Sequence[int]) -> list[tuple[int, int]]:
    """Runs of adjacent sectors as ``(first, last)`` offsets, merged by the second.

    A run beginning in a second the previous run already reaches joins it, so
    no two lines name the same second.
    """
    runs: list[tuple[int, int]] = []
    for offset in offsets:
        if runs and (
            offset == runs[-1][1] + 1
            or offset // SECTORS_PER_SECOND <= runs[-1][1] // SECTORS_PER_SECOND
        ):
            runs[-1] = (runs[-1][0], offset)
        else:
            runs.append((offset, offset))
    return runs


def _clock(offset: int) -> str:
    """A sector offset as EAC's ``h:mm:ss``, to the second, rounded down."""
    seconds = offset // SECTORS_PER_SECOND
    return f"{seconds // 3600}:{seconds // 60 % 60:02d}:{seconds % 60:02d}"


def _span(first: int, last: int) -> str:
    """One run as EAC writes it: a single time, or ``first - last``."""
    start, end = _clock(first), _clock(last)
    return start if start == end else f"{start} - {end}"
