# SPDX-License-Identifier: GPL-3.0-only
"""The report's view of the reads the drive failed, and the C2 reads (schema v49).

:mod:`platterpus.record_failed_reads` reads ``.37``'s ``cyanrip-diagnostics/15``
keys into dataclasses; this module turns one track's into the keys its row of
``disc.error_positions`` gains (beside paranoia's own positions, the evidence
of where a read went wrong that the report already carries), and words the
issue a track whose drive failed a read raises. Information, not a warning: each
entry is one failed cdda-layer read after its own retries, never one drive
command (the fork's round 44 lap 5 S9), and whether the audio is right is
AccurateRip's and CTDB's to say. The C2 offsets are counted, not copied: up to
2352 a read and 256 reads a track would swamp the report.

Pure, Qt-free, never raises.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Final, TypedDict

from platterpus.record_failed_reads import READ, TrackDriveReads

#: How many LSNs a finding's sentence names before "and N more".
_SENTENCE_LSNS: Final[int] = 5

#: The issue code a track with failed reads raises in the report.
ISSUE_FAILED_READS: Final[str] = "drive_failed_reads_reported"


def _count(value: object) -> int | None:
    """A non-negative integer from the report, or ``None`` when it is not one."""
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None


class FailedReadEntry(TypedDict):
    """One entry of a track's ``failed_reads`` in the report (v49)."""

    lsn: int | None
    sectors: int | None
    sense: str | None
    sense_key: int | None
    asc: int | None
    ascq: int | None
    sense_reason: str | None
    complete: bool


class C2ReadEntry(TypedDict):
    """One entry of a track's ``c2_reads`` in the report (v49): the offsets are
    counted, not copied (up to 2352 a read, 256 reads a track)."""

    lsn: int | None
    sectors: int | None
    flagged_listed: int
    flagged_total: int | None
    complete: bool


class TrackDriveReadsFields(TypedDict):
    """The keys a track's row of ``disc.error_positions`` gains at v49."""

    failed_reads_state: str
    failed_reads: list[FailedReadEntry] | None
    failed_reads_dropped: int | None
    failed_reads_not_kept: int
    failed_reads_not_read: int
    c2_reads_state: str
    c2_reads: list[C2ReadEntry] | None
    c2_reads_dropped: int | None
    c2_refused_reads: int | None


def report_fields(reads: TrackDriveReads) -> TrackDriveReadsFields:
    """The report's v49 keys for one track. Null, never ``[]``, for a list we do
    not have: an empty list is the claim "the drive failed no read". Never raises."""
    failed, c2 = reads.failed, reads.c2
    return {
        "failed_reads_state": failed.state,
        "failed_reads": (
            [
                FailedReadEntry(
                    lsn=r.lsn,
                    sectors=r.sectors,
                    sense=r.sense,
                    sense_key=r.sense_key,
                    asc=r.asc,
                    ascq=r.ascq,
                    sense_reason=r.sense_reason,
                    complete=r.complete,
                )
                for r in failed.reads
            ]
            if failed.state == READ
            else None
        ),
        "failed_reads_dropped": failed.dropped_by_ripper,
        "failed_reads_not_kept": failed.not_kept,
        "failed_reads_not_read": failed.not_read,
        "c2_reads_state": c2.state,
        "c2_reads": (
            [
                C2ReadEntry(
                    lsn=r.lsn,
                    sectors=r.sectors,
                    flagged_listed=len(r.flagged),
                    flagged_total=r.flagged_total,
                    complete=r.complete,
                )
                for r in c2.reads
            ]
            if c2.state == READ
            else None
        ),
        "c2_reads_dropped": c2.dropped_by_ripper,
        "c2_refused_reads": c2.refused_reads,
    }


def findings(rows: object) -> list[tuple[str, str]]:
    """``(issue code, sentence)`` for each track whose drive failed a read. Never raises.

    ``rows`` is ``disc.error_positions.tracks``. The sentence counts the reads,
    names the first sectors and the first sense, and says what an entry is not
    (one SCSI command); whether the audio is right is AccurateRip's and CTDB's
    to say, never this list's.
    """
    found: list[tuple[str, str]] = []
    for row in rows if isinstance(rows, Sequence) and not isinstance(rows, str) else ():
        if not isinstance(row, Mapping):
            continue
        listed = row.get("failed_reads")
        entries = (
            [e for e in listed if isinstance(e, Mapping)]
            if isinstance(listed, list)
            else []
        )
        dropped = _count(row.get("failed_reads_dropped")) or 0
        not_kept = _count(row.get("failed_reads_not_kept")) or 0
        total = len(entries) + dropped + not_kept
        if not total:
            continue
        lsns = [e["lsn"] for e in entries if isinstance(e.get("lsn"), int)]
        where = ", ".join(str(lsn) for lsn in lsns[:_SENTENCE_LSNS])
        if len(lsns) > _SENTENCE_LSNS:
            where += f" and {len(lsns) - _SENTENCE_LSNS} more"
        sentence = f"track {row.get('number')}: the drive failed {total} read(s)"
        if where:
            sentence += f" starting at disc sector(s) {where}"
        sense = next((e for e in entries if isinstance(e.get("sense"), str)), None)
        triple = [sense.get(k) for k in ("sense_key", "asc", "ascq")] if sense else []
        numbers = [v for v in triple if isinstance(v, int) and not isinstance(v, bool)]
        if len(numbers) == 3:
            key, asc, ascq = numbers
            sentence += (
                f"; the first sense was key {key:X}h, ASC {asc:02X}h, ASCQ {ascq:02X}h"
            )
        if dropped:
            sentence += f"; cyanrip did not list {dropped} more"
        sentence += (
            " (each is one failed read after the cdda layer's own retries, not one "
            "drive command; AccurateRip and CTDB say whether the audio is right)"
        )
        found.append((ISSUE_FAILED_READS, sentence))
    return found
