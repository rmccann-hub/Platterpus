# SPDX-License-Identifier: GPL-3.0-only
"""Where the drive's C2 pointers flagged bytes, laid against paranoia's errors (K2).

**Why** (the fork's round 45 lap 1 S28, their K2, our lap 2 S20; HW-1, HW-3).
Every C2 read so far was on the reference disc, where little is flagged. On the
damaged disc the question is whether the bytes the drive flags fall where
paranoia reported its errors, and whether the drive refuses C2 mid-track. The
``-j`` record of a ``--read-c2 --diagnostics`` rip holds the answer, per track
(``cyanrip-diagnostics/15``):

* ``c2_reads``: each read whose pointers flagged a byte, by ``lsn`` and
  ``sectors``, with ``c2_refused_reads`` (reads whose C2 form did not complete
  and were read again without it) — read by ``record_failed_reads``;
* ``failed_reads``: each read the cdda layer failed — the same module;
* ``error_positions``: each sector paranoia reported, ``read_error`` or
  ``skip`` — read by ``error_positions``;
* ``reads``: every distinct result of the track's reads, with its count.

This module reads them through those modules' own parsers (one reader per key,
so this report and the rip report cannot disagree about a key), and says per
track how many of paranoia's positions fall inside a C2-flagged read and how
many C2-flagged reads hold none of them. **A measurement, never a verdict**: no
line here says a byte was wrong — the fork's own rule for the C2 keys (their
S17). Pure, Qt-free, never raises (a property test holds that).
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from typing import Final

from platterpus import error_positions as ep
from platterpus import record_failed_reads as rfr

log = logging.getLogger(__name__)

#: The record's per-track rows, as every reader of it names them.
_RIP_KEY: Final[str] = "rip"
_ROWS_KEY: Final[str] = "track_state"

#: The words every C2-read track's line carries; the step's floor looks for them.
C2_LINE_MARK: Final[str] = ": C2 flagged "

Span = tuple[int, int]


def _spans(reads: Sequence[rfr.C2Read] | Sequence[rfr.FailedRead]) -> list[Span]:
    """``[(first, past_last)]`` sector spans of reads with a known LSN and size."""
    out: list[Span] = []
    for read in reads:
        if read.lsn is not None and read.sectors is not None and read.sectors > 0:
            out.append((read.lsn, read.lsn + read.sectors))
    return out


def _inside(lsn: int, spans: Sequence[Span]) -> bool:
    """Whether a sector falls in any span (first inclusive, past_last exclusive)."""
    return any(first <= lsn < past for first, past in spans)


def _reads_total(row: Mapping[str, object]) -> str:
    """``"N in M distinct result(s)"`` from the row's ``reads``, or ``"not stated"``."""
    reads = row.get("reads")
    if not isinstance(reads, list):
        return "not stated"
    total = 0
    for entry in reads:
        if isinstance(entry, Mapping):
            count = entry.get("count")
            if isinstance(count, int) and not isinstance(count, bool) and count > 0:
                total += count
    return f"{total} in {len(reads)} distinct result(s)"


def track_line(row: Mapping[str, object]) -> str:
    """One track's laying-out, as one sentence. Never raises."""
    try:
        head = f"track {row.get('number', '?')}"
        c2 = rfr.parse_c2_reads(row)
        if c2.state != rfr.READ:
            return (
                f"{head}: no C2 pointers in the record ({c2.state}): the track was "
                "not read with --read-c2, or the build does not list it"
            )
        errors = ep.parse_reads(row)
        failed = rfr.parse_failed_reads(row)
        c2_spans = _spans(c2.reads)
        positions = [p.lsn for p in errors.positions] if errors.state == ep.READ else []
        within = sum(1 for lsn in positions if _inside(lsn, c2_spans))
        quiet = sum(
            1
            for first, past in c2_spans
            if not any(first <= p < past for p in positions)
        )
        failed_spans = _spans(failed.reads) if failed.state == rfr.READ else []
        failed_in_c2 = sum(1 for first, _ in failed_spans if _inside(first, c2_spans))
        flagged = sum(read.flagged_total or 0 for read in c2.reads)
        where = (
            f", LSN {min(s[0] for s in c2_spans)} to {max(s[1] for s in c2_spans) - 1}"
            if c2_spans
            else ""
        )
        refused = "not stated" if c2.refused_reads is None else str(c2.refused_reads)
        paranoia = (
            f"paranoia reported {len(positions)} position(s), {within} inside a "
            "C2-flagged read"
            if errors.state == ep.READ
            else f"paranoia's positions are {errors.state}"
        )
        return (
            f"{head}{C2_LINE_MARK}{len(c2.reads)} read(s) ({flagged} byte(s){where}; "
            f"{c2.dropped_by_ripper or 0} more the ripper did not list); refused "
            f"C2: {refused}; {paranoia}; {quiet} C2-flagged read(s) hold none of "
            f"paranoia's positions; {len(failed_spans)} failed read(s), "
            f"{failed_in_c2} inside a C2-flagged read; reads: {_reads_total(row)}"
        )
    except Exception:  # noqa: BLE001 — a reader of external output never raises
        log.exception("could not lay out a track's C2 pointers")
        return "a track could not be read"


def lay_out(record: object) -> list[str]:
    """Every track's line from a parsed ``-j`` record, or why there are none."""
    try:
        rip = record.get(_RIP_KEY) if isinstance(record, Mapping) else None
        rows = rip.get(_ROWS_KEY) if isinstance(rip, Mapping) else None
        if not isinstance(rows, list):
            return ["the record holds no rip.track_state rows"]
        lines = [track_line(row) for row in rows if isinstance(row, Mapping)]
        return lines or ["the record's rip.track_state holds no track"]
    except Exception:  # noqa: BLE001 — a reader of external output never raises
        log.exception("could not lay out the record's C2 pointers")
        return ["the record could not be read"]


def any_c2_read(lines: Sequence[str]) -> bool:
    """Whether any track line came from a C2-read track (the step's floor)."""
    return any(C2_LINE_MARK in line for line in lines)
