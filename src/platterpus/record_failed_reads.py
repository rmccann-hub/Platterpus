# SPDX-License-Identifier: GPL-3.0-only
"""The reads the drive failed, and the C2 pointers, from ``cyanrip-diagnostics/15``.

**What ``/15`` adds** (the fork's round 44 lap 3 S16, as their lap 5 S9 amends it,
and S17 with lap 5 S8; ``cyanrip@a815ed3:src/diagnostics.c:420-459`` and
``:864-938``). Each ``rip.track_state`` row gains:

* ``failed_reads``: one entry per read the cdda layer failed while the track was
  being read, in order, at most 64 a track (the first 32 and the last 32), with
  ``failed_reads_dropped`` counting the middle. An entry is ``lsn`` (the first
  sector asked for), ``sectors`` (how many), and ``sense``: the sense bytes
  libcdio held when the read returned, in hex, with ``sense_key``, ``asc`` and
  ``ascq`` read from SPC's fixed or descriptor format (else ``null``), or
  ``sense: null`` with ``sense_reason`` (``libcdio returned none``, or ``not read
  on this platform`` off Linux). **No ``cdb``**: libcdio never hands back the
  command it built, and the cdda layer retries a failed request up to 8 times,
  shrinking it after the fifth, so an entry is one failed cdda-layer read, never
  one SCSI command (their lap 5 S9). ``null`` for a track whose read never ran.
  From ``/16`` an entry also carries ``utc``, when the read returned (their round
  45 lap 3 S8); kept here since TASKS R402, which times the drive's tray-open sense.
* ``c2_reads``, ``c2_reads_dropped`` and ``c2_refused_reads``, under
  ``--read-c2`` only (``null`` for a track not read with C2 pointers, a disc
  image's included): each read whose pointers flagged a byte, at most 256 a
  track, with ``lsn``, ``sectors``, ``flagged`` (at most 2352 byte offsets in the
  read) and ``flagged_total`` (every flagged byte); the reads past 256 counted;
  and each read whose C2 form did not complete, read again without it. A
  measurement, never a verdict: no line says a byte was wrong (their S17).

**How it is read.** As every ``-j`` key since ``/10``: by the schema PREFIX, so a
``/14`` record (no keys) reads as ``not_present``, never as "no failed reads".
Tri-state per list: ``read`` (a list, ``[]`` the claim "none"), ``not_stated``
(``null``: the track was not read, or not read with C2), ``not_present`` (no key)
and ``unrecognised`` (not a list). An entry that is not an object is counted,
never dropped silently; a field of the wrong type is ``None`` and the entry
``complete`` is False. Every bound is the fork's own, so a record that keeps its
promise is never cut here.

**Read once, with the rest of the row.** This module opens nothing:
:func:`platterpus.isrc_provenance.parse_isrcs`, the one reader of
``rip.track_state``, hands each row here; what the report makes of it is
:mod:`platterpus.failed_reads_report`. Pure, Qt-free, never raises; a
``hypothesis`` property holds that in ``tests/test_round44_dot37_lines.py``.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

from platterpus import inbound_text

#: The record's keys, spelled once.
FAILED_READS_KEY: Final[str] = "failed_reads"
FAILED_READS_DROPPED_KEY: Final[str] = "failed_reads_dropped"
C2_READS_KEY: Final[str] = "c2_reads"
C2_READS_DROPPED_KEY: Final[str] = "c2_reads_dropped"
C2_REFUSED_READS_KEY: Final[str] = "c2_refused_reads"

READ: Final[str] = "read"
NOT_STATED: Final[str] = "not_stated"
NOT_PRESENT: Final[str] = "not_present"
UNRECOGNISED: Final[str] = "unrecognised"
STATES: Final[frozenset[str]] = frozenset({READ, NOT_STATED, NOT_PRESENT, UNRECOGNISED})

#: The fork's bounds (``cyanrip@a815ed3:src/cyanrip_main.h:302,322-323``):
#: ``CRIP_FAILED_READS_HALF`` from each end, ``CRIP_C2_READS_MAX`` C2 reads and
#: ``CRIP_C2_FLAGGED_MAX`` offsets in one.
FAILED_READS_HALF: Final[int] = 32
C2_READS_MAX: Final[int] = 256
C2_FLAGGED_MAX: Final[int] = 2352

#: A CD's address range in logical sectors, the same bounds as
#: ``error_positions.LSN_MIN``/``LSN_MAX`` (kept here so the report's types can
#: import this module without a cycle): 00:00:00 is -150, 99:59:74 is 449,849.
_LSN_MIN: Final[int] = -150
_LSN_MAX: Final[int] = 99 * 60 * 75 + 59 * 75 + 74 - 150
#: The most sectors one read can ask for, generously: paranoia asks for tens.
_SECTORS_MAX: Final[int] = 100_000
#: Sense data in hex: SPC's longest is 252 bytes; even length, two digits a byte.
_SENSE_HEX: Final[re.Pattern[str]] = re.compile(r"(?:[0-9a-fA-F]{2}){1,252}")
#: A ``sense_reason`` is a short phrase; anything longer is cut and counted.
_REASON_CHARS: Final[int] = 120
#: ``/16``'s ``utc``: ISO 8601 UTC to the millisecond, the fork's one form
#: (``diag_utc``, ``cyanrip@b01dfff:src/diagnostics.c:462-472``), so it sorts as text.
_UTC: Final[re.Pattern[str]] = re.compile(
    r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z"
)


@dataclass(frozen=True)
class FailedRead:
    """One read the drive failed. ``None`` is a field missing, mistyped or null."""

    lsn: int | None
    sectors: int | None
    #: The sense bytes in lower-case hex, or ``None`` (then ``sense_reason`` says why).
    sense: str | None
    sense_key: int | None
    asc: int | None
    ascq: int | None
    sense_reason: str | None
    complete: bool
    #: When the read returned (``/16``), or ``None``: absent, null or not that form.
    utc: str | None = None


@dataclass(frozen=True)
class FailedReads:
    """One row's ``failed_reads`` and its drop count, as the record states them."""

    state: str = NOT_PRESENT
    reads: tuple[FailedRead, ...] = ()
    #: ``failed_reads_dropped``: the fork's count of reads it did not list.
    dropped_by_ripper: int | None = None
    #: Entries WE did not keep: past the fork's own bound (head and tail).
    not_kept: int = 0
    #: Entries that were not objects, skipped and counted.
    not_read: int = 0


@dataclass(frozen=True)
class C2Read:
    """One read whose C2 pointers flagged a byte (a measurement, not a verdict)."""

    lsn: int | None
    sectors: int | None
    #: The flagged bytes' offsets in the read, as listed (at most 2352).
    flagged: tuple[int, ...]
    #: Every flagged byte, listed or not.
    flagged_total: int | None
    complete: bool


@dataclass(frozen=True)
class C2Reads:
    """One row's three ``--read-c2`` keys; ``not_stated`` for a track read without."""

    state: str = NOT_PRESENT
    reads: tuple[C2Read, ...] = ()
    dropped_by_ripper: int | None = None
    refused_reads: int | None = None
    not_kept: int = 0
    not_read: int = 0


@dataclass(frozen=True)
class TrackDriveReads:
    """Both ``/15`` additions of one ``track_state`` row."""

    failed: FailedReads = FailedReads()
    c2: C2Reads = C2Reads()


def _int_in(value: object, low: int, high: int) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and low <= value <= high:
        return value
    return None


def _count(value: object) -> int | None:
    """A non-negative integer from the record, or ``None`` when it is not one."""
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None


def _failed_read(entry: Mapping[str, object]) -> FailedRead:
    lsn = _int_in(entry.get("lsn"), _LSN_MIN, _LSN_MAX)
    sectors = _int_in(entry.get("sectors"), 1, _SECTORS_MAX)
    raw_sense = entry.get("sense")
    sense = (
        raw_sense.lower()
        if isinstance(raw_sense, str) and _SENSE_HEX.fullmatch(raw_sense)
        else None
    )
    raw_reason = entry.get("sense_reason")
    reason = (
        inbound_text.screen_line(raw_reason[:_REASON_CHARS]).text
        if isinstance(raw_reason, str)
        else None
    )
    key = _int_in(entry.get("sense_key"), 0, 15)
    asc = _int_in(entry.get("asc"), 0, 255)
    ascq = _int_in(entry.get("ascq"), 0, 255)
    utc = entry.get("utc")
    if raw_sense is None:
        # No sense: the record says why instead, and carries no key, ASC or ASCQ.
        complete = reason is not None
    else:
        # Sense bytes: the three are numbers, or all null where the bytes are in
        # neither SPC format (their S9).
        triple = (entry.get("sense_key"), entry.get("asc"), entry.get("ascq"))
        complete = sense is not None and (
            None not in (key, asc, ascq) or triple == (None, None, None)
        )
    return FailedRead(
        lsn=lsn,
        sectors=sectors,
        sense=sense,
        sense_key=key,
        asc=asc,
        ascq=ascq,
        sense_reason=reason,
        complete=complete and lsn is not None and sectors is not None,
        utc=utc if isinstance(utc, str) and _UTC.fullmatch(utc) else None,
    )


def _c2_read(entry: Mapping[str, object]) -> C2Read:
    lsn = _int_in(entry.get("lsn"), _LSN_MIN, _LSN_MAX)
    sectors = _int_in(entry.get("sectors"), 1, _SECTORS_MAX)
    raw = entry.get("flagged")
    listed = raw[:C2_FLAGGED_MAX] if isinstance(raw, list) else []
    flagged = tuple(o for o in listed if _count(o) is not None)
    total = _count(entry.get("flagged_total"))
    complete = (
        lsn is not None
        and sectors is not None
        and isinstance(raw, list)
        and len(raw) <= C2_FLAGGED_MAX
        and len(flagged) == len(raw)
        and total is not None
        and total >= len(flagged)
    )
    return C2Read(lsn, sectors, flagged, total, complete)


def _bounded(
    value: list[object], keep: int, head_and_tail: bool
) -> tuple[list[object], int]:
    """``value`` within ``keep`` entries, as the fork bounds it, and how many were cut."""
    if len(value) <= keep:
        return value, 0
    if head_and_tail:
        half = keep // 2
        kept = value[:half] + value[-half:]
    else:
        kept = value[:keep]
    return kept, len(value) - len(kept)


def parse_failed_reads(row: Mapping[str, object]) -> FailedReads:
    """The ``failed_reads`` keys of one ``track_state`` row. Pure; never raises."""
    try:
        if FAILED_READS_KEY not in row:
            return FailedReads()
        dropped = _count(row.get(FAILED_READS_DROPPED_KEY))
        value = row.get(FAILED_READS_KEY)
        if value is None:
            return FailedReads(state=NOT_STATED, dropped_by_ripper=dropped)
        if not isinstance(value, list):
            return FailedReads(state=UNRECOGNISED, dropped_by_ripper=dropped)
        candidates, not_kept = _bounded(value, 2 * FAILED_READS_HALF, True)
        reads = tuple(_failed_read(e) for e in candidates if isinstance(e, Mapping))
        return FailedReads(READ, reads, dropped, not_kept, len(candidates) - len(reads))
    except (AttributeError, TypeError):
        return FailedReads(state=UNRECOGNISED)


def parse_c2_reads(row: Mapping[str, object]) -> C2Reads:
    """The three ``--read-c2`` keys of one ``track_state`` row. Pure; never raises."""
    try:
        if C2_READS_KEY not in row:
            return C2Reads()
        dropped = _count(row.get(C2_READS_DROPPED_KEY))
        refused = _count(row.get(C2_REFUSED_READS_KEY))
        value = row.get(C2_READS_KEY)
        if value is None:
            return C2Reads(NOT_STATED, (), dropped, refused)
        if not isinstance(value, list):
            return C2Reads(UNRECOGNISED, (), dropped, refused)
        candidates, not_kept = _bounded(value, C2_READS_MAX, False)
        reads = tuple(_c2_read(e) for e in candidates if isinstance(e, Mapping))
        return C2Reads(
            READ, reads, dropped, refused, not_kept, len(candidates) - len(reads)
        )
    except (AttributeError, TypeError):
        return C2Reads(state=UNRECOGNISED)


def parse_track_drive_reads(row: Mapping[str, object]) -> TrackDriveReads:
    """Both ``/15`` additions of one row. Pure; never raises."""
    return TrackDriveReads(parse_failed_reads(row), parse_c2_reads(row))
