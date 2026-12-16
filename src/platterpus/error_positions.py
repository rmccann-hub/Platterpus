# SPDX-License-Identifier: GPL-3.0-only
"""Where cdparanoia reported a hard read error or a skip, per track (TASKS R44).

**Why this exists.** EAC's log says *where* a track was doubtful (its
``Suspicious position`` lines); the cyanrip builds before ``.25`` printed only
how many errors and skips each track had. From ``.25`` (round 35, release 36,
``cyanrip-diagnostics/10``) the fork's ``-j`` record carries, per track, every
position paranoia's status callback reported, and the paranoia counters summed
over every read of the track. Until this module nothing of ours read them, so a
rip with read errors said how many and never where.

**What the record says, per ``rip.track_state[]`` row** (read in the fork's own
source, not from a description of it):

* ``error_positions``: a list of ``{"lsn": <int>, "kind": "read_error" |
  "skip"}`` (``cyanrip@5f1d036:src/diagnostics.c:302-307``). ``lsn`` is a
  logical sector number on the disc, an absolute position, not one counted from
  the track's start: paranoia's callback passes a position in 16-bit words and
  the fork divides it by ``CD_FRAMEWORDS``, as cd-paranoia itself does
  (``cyanrip@5f1d036:src/cyanrip_main.c:635-646``). A ``read_error`` names the
  first sector of the read that failed, and a ``skip`` the end of what paranoia
  had verified, or 0 when it had verified nothing
  (``cyanrip@5f1d036:src/diagnostics.c:458-463``). Each is the position
  paranoia passed, not a sector the fork located. A ``-Z`` re-read that
  disagreed has no position, so it is never here.
* ``error_positions_dropped``: how many the fork did not keep. It keeps the
  first 500 and a ring of the last 500, and counts the middle
  (``cyanrip@5f1d036:src/diagnostics.c:269-293``, ``CRIP_ERROR_POS_HALF`` at
  ``src/cyanrip_main.h:229``), the amendment our round 35 lap 8 S8 asked for.
* ``paranoia_all_reads``: the sixteen counters (``READ``, ``VERIFY``, ...,
  ``READERR``, ``SKIP``, ...) summed over EVERY read, ``-Z`` re-reads included
  (``cyanrip@5f1d036:src/diagnostics.c:312-329`` for the key table,
  ``:469-473`` for the object, ``:474-486`` for the list).
* All three are ``null`` for a track whose read never ran, a different claim from
  a read that counted nothing (``cyanrip@5f1d036:src/diagnostics.c:464-467``).

So an unamended list is as long as ``READERR`` plus ``SKIP`` (the fork's comment,
``:456-458``). :func:`parse_reads` checks that: a list whose length, with both
drop counts, disagrees with the counters is said, not reconciled.

**What an empty list does not mean.** The fork measured it on round 35's Full acceptance run
(their lap 17 S8): ``error_positions`` was empty on every track, *even on reads
AccurateRip shows were wrong*. Paranoia reporting nothing is not the audio being
verified; AccurateRip and CTDB are what verify it. The report block says so.

**Tri-state throughout.** A key absent from the row (every build before ``.25``)
is ``not_present``; ``null`` is ``track_not_read``; a value of the wrong type is
``not_determined``. Never a negative for something we could not read.

**Bounded, and every drop counted.** The fork already bounds the list at 1,000;
we bound it again at the same size, because a record is external input, and keep
the head and the tail as the fork does. An entry we cannot read (not an object,
no integer ``lsn``, an ``lsn`` outside a CD's address range) is skipped and
counted, never silently lost: CLAUDE.md's diagnostic-completeness rule.

**Which read a row describes (TASKS R131).** The record is the album pass's, so
every row's positions and block CRCs describe the album pass's read. When a later
pass re-read a track and its read was kept, the file holds another read: a reader
comparing the row's block CRCs with the track's copy CRC compares two reads
(tracks 3 and 5 of the 2026-11-14 repeat rip). Each row says so beside itself:
``reread_by_later_pass`` and ``kept_read``, from the worker's ``retried_tracks``
through ``verified_read_chase.kept_read``, the one derivation the report's
``read_speed.retried_tracks`` also uses.

**Counted by paranoia's counters, placed by the list (TASKS R44, 2026-12-16).**
A row's ``read_errors`` and ``skips`` are the counters' ``READERR`` and ``SKIP``
whenever the counters were read (``counts_from: "counters"``), and the list's
own counts only otherwise (``"list"``): on the damaged disc of 2026-10-21 track
18's list held the record's capped 1,000 while paranoia counted 2,076, and the
report said 1,000. A sector reported twice is one place (track 17's 28 entries
on 16 sectors), so ``sectors_listed`` and the finding's sentence count and name
distinct sectors, while the counts stay the counters' reports.

**The securing pass's own record (TASKS R44).** The securing pass is a cyanrip
run of its own with its own ``-j`` record; until 2026-12-16 nothing read its
positions (track 12's skip at LSN 151669 on 2026-10-21 reached no report). Its
rows sit in the block as ``securing_pass``, built by the same code, each row
saying through ``kept_read`` whether the file holds that pass's read.

**Read once, with the record's other per-track fields.** This module does not
open the record: :func:`platterpus.isrc_provenance.parse_isrcs` is the one
reader of ``rip.track_state`` and hands each row here, so the file is read,
size-bounded and parsed in one place. Pure, Qt-free, and never raises.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from platterpus import inbound_text
from platterpus.failed_reads_report import report_fields as drive_read_fields
from platterpus.record_block_crcs import READ as BLOCK_CRCS_READ
from platterpus.record_embed import DESCRIBES_SECURING
from platterpus.record_reads import report_entries
from platterpus.record_track_v17 import stopped_read_entry
from platterpus.report_types import (
    ErrorPositionEntry,
    ErrorPositionsBlock,
    RetriedTrackBlock,
    TrackErrorPositionsBlock,
)
from platterpus.ripper_ending import DESCRIBES, STATE_NOT_READ
from platterpus.verified_read_chase import KEPT_FIRST_READ, kept_read

if TYPE_CHECKING:  # the reader imports this module, so only its type is needed
    from platterpus.isrc_provenance import IsrcReading, TrackIsrc

#: The record's keys, spelled once.
POSITIONS_KEY: Final[str] = "error_positions"
DROPPED_KEY: Final[str] = "error_positions_dropped"
COUNTERS_KEY: Final[str] = "paranoia_all_reads"

#: The two kinds the fork writes (``cyanrip@5f1d036:src/diagnostics.c:306``).
KIND_READ_ERROR: Final[str] = "read_error"
KIND_SKIP: Final[str] = "skip"

#: The two counters an unamended list's length equals the sum of.
_READERR: Final[str] = "READERR"
_SKIP: Final[str] = "SKIP"

#: How many positions we keep from each end of a list. The fork keeps 500 of each
#: (``CRIP_ERROR_POS_HALF``); the same number here means a record from a build
#: that keeps its promise is never cut by us, and one that does not is.
KEEP_HEAD: Final[int] = 500
KEEP_TAIL: Final[int] = 500

#: A CD's address range in logical sectors: MSF 00:00:00 is LSN -150, and the
#: Red Book's last address, 99:59:74, is 449,849. A position outside it is not a
#: sector of any CD, so the entry is counted as unreadable rather than reported.
LSN_MIN: Final[int] = -150
LSN_MAX: Final[int] = 99 * 60 * 75 + 59 * 75 + 74 - 150

#: A counter name is upper case and short (the fork's longest is 13). Longer or
#: other text is not a counter, and at most this many are read from one object.
_COUNTER_NAME: Final[re.Pattern[str]] = re.compile(r"[A-Z_]{1,32}")
MAX_COUNTERS: Final[int] = 32

#: An unrecognised kind is kept as the record says it, screened and cut to this.
MAX_KIND_CHARS: Final[int] = 32

#: One track's state for each of the two fields.
READ: Final[str] = "read"
TRACK_NOT_READ: Final[str] = "track_not_read"
NOT_PRESENT: Final[str] = "not_present"
NOT_DETERMINED: Final[str] = "not_determined"

#: ``counts_from``: where a row's ``read_errors`` and ``skips`` came from.
COUNTS_FROM_COUNTERS: Final[str] = "counters"
COUNTS_FROM_LIST: Final[str] = "list"

#: The issue codes :func:`findings` raises.
ISSUE_REPORTED: Final[str] = "error_positions_reported"
ISSUE_COUNT_DISAGREES: Final[str] = "error_positions_count_disagrees"

#: Said in every block, because an empty list reads as a clean track otherwise.
NOTE: Final[str] = (
    "positions where cdparanoia reported a hard read error or a skip, as disc "
    "sectors (LSN); an empty list means it reported none, not that the audio "
    "was verified: AccurateRip and CTDB say that"
)

#: How many LSNs a finding's sentence names before it says "and N more".
_SENTENCE_LSNS: Final[int] = 5


@dataclass(frozen=True)
class ErrorPosition:
    """One position paranoia reported: a disc sector and what happened there."""

    lsn: int
    #: ``read_error`` or ``skip``; anything else is kept as the record says it.
    kind: str


@dataclass(frozen=True)
class TrackReads:
    """One track's error positions and all-reads counters, as the record states them."""

    #: :data:`READ`, :data:`TRACK_NOT_READ`, :data:`NOT_PRESENT` or
    #: :data:`NOT_DETERMINED`, for ``error_positions``.
    state: str = NOT_PRESENT
    positions: tuple[ErrorPosition, ...] = ()
    #: ``error_positions_dropped`` as the record states it: the fork's own count
    #: of positions it did not keep. ``None`` when absent, null or mistyped.
    dropped_by_ripper: int | None = None
    #: Entries WE did not keep: past our head-and-tail bound, or unreadable.
    not_kept: int = 0
    #: The same four states, for ``paranoia_all_reads``.
    counters_state: str = NOT_PRESENT
    #: The counters, in the record's order, as ``(name, count)``; empty unless read.
    counters: tuple[tuple[str, int], ...] = ()
    #: Counter entries skipped: a name or a value that was not a counter.
    counters_not_read: int = 0

    def count(self, kind: str) -> int:
        """How many kept positions are of ``kind``."""
        return sum(1 for position in self.positions if position.kind == kind)

    def counted(self) -> tuple[int, int, str]:
        """``(read errors, skips, COUNTS_FROM_*)``: the counters' when read, else the list's.

        The list is capped (the fork keeps 500 of each end) and holds one entry
        per report, so its length is a count only of what it kept; paranoia's own
        ``READERR`` and ``SKIP`` count every report of every read (TASKS R44).
        """
        counters = dict(self.counters)
        if self.counters_state == READ and _READERR in counters and _SKIP in counters:
            return counters[_READERR], counters[_SKIP], COUNTS_FROM_COUNTERS
        return self.count(KIND_READ_ERROR), self.count(KIND_SKIP), COUNTS_FROM_LIST

    def sectors(self) -> tuple[int, ...]:
        """The distinct sectors the kept positions name, in the order first listed."""
        return tuple(dict.fromkeys(position.lsn for position in self.positions))

    def complete(self) -> bool | None:
        """Whether the list holds every position paranoia reported.

        ``None`` when that cannot be said: no list, or no readable drop count.
        """
        if self.state != READ or self.dropped_by_ripper is None:
            return None
        return self.dropped_by_ripper == 0 and self.not_kept == 0

    def agrees_with_counters(self) -> bool | None:
        """Whether every position reported, kept or dropped, equals READERR + SKIP.

        The fork's own invariant (``cyanrip@5f1d036:src/diagnostics.c:456-458``).
        ``None`` without a list, a drop count, or both counters to compare.
        """
        counters = dict(self.counters)
        if (
            self.state != READ
            or self.dropped_by_ripper is None
            or self.counters_state != READ
            or _READERR not in counters
            or _SKIP not in counters
        ):
            return None
        reported = len(self.positions) + self.not_kept + self.dropped_by_ripper
        return reported == counters[_READERR] + counters[_SKIP]


def parse_reads(row: Mapping[str, object]) -> TrackReads:
    """The three ``/10`` fields of one ``track_state`` row. Pure; never raises."""
    state, positions, not_kept = _positions(row)
    counters_state, counters, counters_not_read = _counters(row)
    return TrackReads(
        state=state,
        positions=positions,
        dropped_by_ripper=_count(row.get(DROPPED_KEY)),
        not_kept=not_kept,
        counters_state=counters_state,
        counters=counters,
        counters_not_read=counters_not_read,
    )


def kept_reads_by_track(
    retried_tracks: Sequence[RetriedTrackBlock] | None,
) -> dict[int, str] | None:
    """``{track: kept_read}`` for each track a later pass re-read; None if not known.

    ``retried_tracks`` is the worker's record; a track absent from it was read
    once, by the album pass. ``None`` is a report written without that record.
    """
    if retried_tracks is None:
        return None
    found: dict[int, str] = {}
    for entry in retried_tracks:
        number = entry.get("track") if isinstance(entry, Mapping) else None
        if isinstance(number, int) and not isinstance(number, bool):
            found[number] = kept_read(entry)
    return found


def report_block(
    reading: IsrcReading | None,
    retried_tracks: Sequence[RetriedTrackBlock] | None = None,
    *,
    securing: IsrcReading | None = None,
) -> ErrorPositionsBlock:
    """The report's ``disc.error_positions`` block (schema v39). Pure.

    ``reading`` is the record as :mod:`platterpus.isrc_provenance` read it, the
    worker's ``isrc_reading``; ``None`` is a report written with no reading.
    ``retried_tracks`` (v49, TASKS R131) says which read each track's files hold.
    ``securing`` (v53, TASKS R44) is the securing pass's own record, read the
    same way; when given, its rows for the tracks that pass read are the block's
    ``securing_pass``.
    """
    block = _block(reading, retried_tracks, DESCRIBES, only_read=False)
    if securing is not None:
        block["securing_pass"] = _block(
            securing, retried_tracks, DESCRIBES_SECURING, only_read=True
        )
    return block


def _block(
    reading: IsrcReading | None,
    retried_tracks: Sequence[RetriedTrackBlock] | None,
    describes: str,
    *,
    only_read: bool,
) -> ErrorPositionsBlock:
    """One pass's block. ``only_read`` keeps only the tracks the pass read: the
    securing pass's record has a row for every track of the disc, and a row for
    a track it never re-read says nothing the album pass's row does not."""
    kept_reads = kept_reads_by_track(retried_tracks)
    tracks: Sequence[TrackIsrc]
    if reading is None:
        state, detail, tracks, rows_not_read = STATE_NOT_READ, "", (), 0
    else:
        state, detail = reading.state, reading.detail
        tracks, rows_not_read = reading.tracks, reading.dropped
    rows: list[TrackErrorPositionsBlock] = []
    for track in tracks:
        reads = track.reads
        if only_read and reads.state == TRACK_NOT_READ:
            continue
        counted = reads.counted()
        # Null, never `[]` or 0, for a list we do not have: an empty list is the
        # claim "paranoia reported nothing", which a track never read cannot make.
        listed = reads.state == READ
        rows.append(
            {
                "number": track.number,
                "audio_ripped": track.ripped,
                "state": reads.state,
                "positions": (
                    [
                        ErrorPositionEntry(lsn=position.lsn, kind=position.kind)
                        for position in reads.positions
                    ]
                    if listed
                    else None
                ),
                # Paranoia's counters, not the list's length, whenever they
                # were read (R44: the list is capped; the counters are not).
                "read_errors": counted[0] if listed else None,
                "skips": counted[1] if listed else None,
                "counts_from": counted[2] if listed else None,
                "sectors_listed": len(reads.sectors()) if listed else None,
                # Beside the list, always, so an elided list never reads as whole.
                "error_positions_dropped": reads.dropped_by_ripper,
                "error_positions_not_kept": reads.not_kept,
                "complete": reads.complete(),
                "count_agrees_with_counters": reads.agrees_with_counters(),
                "paranoia_all_reads_state": reads.counters_state,
                "paranoia_all_reads": (
                    dict(reads.counters) if reads.counters_state == READ else None
                ),
                "paranoia_all_reads_not_read": reads.counters_not_read,
                # v40 (`/11`): when the read the files carry began, as the
                # record states it (`record_track_v11`), beside the log's copy.
                "kept_read_began": track.record.kept_read_began,
                "kept_read_began_state": track.record.kept_read_began_state,
                # v43 (`/12`): a CRC32 per second of the kept read, position-
                # aligned, null where an entry was unreadable (`record_block_crcs`).
                "block_crcs": (
                    list(track.block_crcs.crcs)
                    if track.block_crcs.state == BLOCK_CRCS_READ
                    else None
                ),
                "block_crcs_state": track.block_crcs.state,
                "block_crcs_not_read": track.block_crcs.not_read,
                "block_crcs_not_kept": track.block_crcs.not_kept,
                # v44 (`/13`): every distinct -Z read, the kept one among them,
                # each with its own per-second CRCs (`record_reads`).
                "distinct_reads": report_entries(track.distinct_reads),
                "distinct_reads_state": track.distinct_reads.state,
                "distinct_reads_not_kept": track.distinct_reads.not_kept,
                "distinct_reads_not_read": track.distinct_reads.not_read,
                # v49 (R131): whether the row above describes the files' read.
                "reread_by_later_pass": (
                    None if kept_reads is None else track.number in kept_reads
                ),
                "kept_read": (
                    None
                    if kept_reads is None
                    else kept_reads.get(track.number, KEPT_FIRST_READ)
                ),
                # v49 (`/15`): the reads the drive failed, and the C2 reads.
                **drive_read_fields(track.drive_reads),
                # v55 (`/17`): where the person's stop ended the track's reads,
                # and the read it stopped midway (`record_track_v17`).
                "stopped_on_request": track.stopped.stopped_on_request,
                "stopped_on_request_state": track.stopped.stopped_on_request_state,
                "stopped_read": stopped_read_entry(track.stopped.stopped_read),
                "stopped_read_state": track.stopped.stopped_read_state,
            }
        )
    return {
        "describes": describes,
        "state": state,
        "detail": detail or None,
        "note": NOTE,
        "tracks": rows,
        "rows_not_read": rows_not_read,
    }


def findings(block: object) -> list[tuple[str, str]]:
    """The report's ``(issue code, sentence)`` pairs for a block. Pure; never raises.

    A track with any position, kept or dropped, is named with its counts, and its
    first and last sectors. A list that disagrees with its own counters is named
    too, because it is the record contradicting itself. The securing pass's rows
    (``securing_pass``, v53) are named after the album pass's, as that pass's.
    """
    if not isinstance(block, Mapping):
        return []
    found = _pass_findings(block.get("tracks"), "")
    securing = block.get("securing_pass")
    if isinstance(securing, Mapping):
        found += _pass_findings(securing.get("tracks"), "the securing pass's reads of ")
    return found


def _pass_findings(rows: object, whose: str) -> list[tuple[str, str]]:
    """One pass's findings; ``whose`` opens each sentence (empty for the album pass)."""
    found: list[tuple[str, str]] = []
    for row in rows if isinstance(rows, list) else ():
        if not isinstance(row, Mapping):
            continue
        number = row.get("number")
        positions = row.get("positions")
        kept = positions if isinstance(positions, list) else []
        dropped = _count(row.get("error_positions_dropped")) or 0
        not_kept = _count(row.get("error_positions_not_kept")) or 0
        if kept or dropped or not_kept:
            found.append(
                (
                    ISSUE_REPORTED,
                    whose + _reported_sentence(row, kept, dropped, not_kept),
                )
            )
        if row.get("count_agrees_with_counters") is False:
            counters = row.get("paranoia_all_reads")
            said = counters if isinstance(counters, Mapping) else {}
            found.append(
                (
                    ISSUE_COUNT_DISAGREES,
                    f"{whose}track {number}: cyanrip's record lists "
                    f"{len(kept) + dropped + not_kept} error position(s), counting "
                    f"those not listed, but its counters say {said.get(_READERR)} "
                    f"read error(s) and {said.get(_SKIP)} skip(s); the two should "
                    "be equal",
                )
            )
    return found


def _reported_sentence(
    row: Mapping[str, object], kept: Sequence[object], dropped: int, not_kept: int
) -> str:
    """One track's ``error_positions_reported`` sentence: counts, then where.

    The counts are paranoia's counters when the row read them (R44: the list is
    capped, so its length is not a count), and the sectors are distinct, since
    the record lists a sector once per report (track 17's 28 entries on 16).
    """
    lsns = list(
        dict.fromkeys(
            entry["lsn"]
            for entry in kept
            if isinstance(entry, Mapping) and isinstance(entry.get("lsn"), int)
        )
    )
    where = ", ".join(str(lsn) for lsn in lsns[:_SENTENCE_LSNS])
    if len(lsns) > _SENTENCE_LSNS:
        where += f" and {len(lsns) - _SENTENCE_LSNS} more"
    counts = (
        f"{row.get('read_errors')} hard read error(s) and {row.get('skips')} skip(s)"
    )
    if row.get("counts_from") == COUNTS_FROM_COUNTERS:
        sentence = (
            f"track {row.get('number')}: cdparanoia's counters say {counts} over "
            f"every read, {len(kept)} listed"
        )
    else:
        sentence = f"track {row.get('number')}: cdparanoia reported {counts}"
    if where:
        sentence += f" at {len(lsns)} distinct disc sector(s): {where}"
    if dropped:
        sentence += f"; cyanrip did not list {dropped} more"
    if not_kept:
        sentence += f"; Platterpus did not keep {not_kept} more"
    return sentence + " (AccurateRip and CTDB say whether the audio is right)"


def _positions(row: Mapping[str, object]) -> tuple[str, tuple[ErrorPosition, ...], int]:
    """``error_positions`` as ``(state, kept positions, entries not kept)``."""
    if POSITIONS_KEY not in row:
        return NOT_PRESENT, (), 0
    value = row.get(POSITIONS_KEY)
    if value is None:
        return TRACK_NOT_READ, (), 0
    if not isinstance(value, list):
        return NOT_DETERMINED, (), 0
    # Head and tail, as the fork keeps them: a run of errors at a track's end is
    # what a damaged disc's last track looks like, and a head-only cap loses it.
    if len(value) > KEEP_HEAD + KEEP_TAIL:
        candidates = value[:KEEP_HEAD] + value[-KEEP_TAIL:]
        not_kept = len(value) - len(candidates)
    else:
        candidates, not_kept = value, 0
    kept: list[ErrorPosition] = []
    for entry in candidates:
        position = _position(entry)
        if position is None:
            not_kept += 1
        else:
            kept.append(position)
    return READ, tuple(kept), not_kept


def _position(entry: object) -> ErrorPosition | None:
    """One ``{"lsn", "kind"}`` entry, or ``None`` when it is not one."""
    if not isinstance(entry, Mapping):
        return None
    lsn = entry.get("lsn")
    kind = entry.get("kind")
    if not isinstance(lsn, int) or isinstance(lsn, bool):
        return None
    if not LSN_MIN <= lsn <= LSN_MAX or not isinstance(kind, str):
        return None
    if kind not in (KIND_READ_ERROR, KIND_SKIP):
        kind = inbound_text.screen_line(kind).text[:MAX_KIND_CHARS]
    return ErrorPosition(lsn, kind)


def _counters(
    row: Mapping[str, object],
) -> tuple[str, tuple[tuple[str, int], ...], int]:
    """``paranoia_all_reads`` as ``(state, counters, entries not read)``."""
    if COUNTERS_KEY not in row:
        return NOT_PRESENT, (), 0
    value = row.get(COUNTERS_KEY)
    if value is None:
        return TRACK_NOT_READ, (), 0
    if not isinstance(value, Mapping):
        return NOT_DETERMINED, (), 0
    counters: list[tuple[str, int]] = []
    skipped = 0
    for name, count in value.items():
        number = _count(count)
        if (
            len(counters) >= MAX_COUNTERS
            or not isinstance(name, str)
            or _COUNTER_NAME.fullmatch(name) is None
            or number is None
        ):
            skipped += 1
            continue
        counters.append((name, number))
    return READ, tuple(counters), skipped


def _count(value: object) -> int | None:
    """A non-negative integer from the record, or ``None`` when it is not one."""
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None
