# SPDX-License-Identifier: GPL-3.0-only
"""What each pass did to one track, as the evidence for *unreadable on this drive* (TASKS R49).

:mod:`platterpus.unreadable_track` decides the verdict; this gathers what it
cites, one :class:`~platterpus.unreadable_words.PassReads` per pass that read the
track, from the three places each fact lives:

* **the parsed log** (the read the album keeps, after the auto-fix merge): how
  many reads (``rip_count``), the values (the kept ``Copy CRC`` and each ``Other
  read:``), and the time cyanrip gave the track's reads together (``Elapsed:``);
* **the ``-j`` record's rows** (``disc.error_positions``, and its
  ``securing_pass`` for the securing pass): every distinct read with how many
  reads gave it (``distinct_reads``), and paranoia's counters over every read
  (``counts_from: counters``, TASKS R44), preferred to the log's count for one;
* **the verified-read chase's block**: each single read's value and its own time,
  which the chase measures itself.

Split from the decision to keep each module one job and under the size
heuristic. Pure; no Qt, no I/O; never raises.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence

from platterpus.unreadable_words import (
    ALBUM_PASS,
    CHASE,
    COUNTED_EVERY_READ,
    COUNTED_ONE_READ,
    SECURING_PASS,
    PassReads,
    SeenRead,
)


def kept_pass(entry: Mapping[str, object]) -> str:
    """Which pass's read the album keeps, by the worker's record.

    The rule ``verified_read_chase.kept_read`` states, read from a plain mapping
    (a chase's kept attempt wins, then a swapped-in securing read).
    """
    chase = entry.get("verified_read_chase")
    if isinstance(chase, Mapping) and chase.get("kept_attempt") is not None:
        return CHASE
    if entry.get("replaced"):
        return SECURING_PASS
    return ALBUM_PASS


def passes_for(
    track: object,
    album_row: Mapping[str, object] | None,
    securing_row: Mapping[str, object] | None,
    entry: Mapping[str, object],
) -> list[PassReads]:
    """What each pass that read the track did: the kept read's pass first."""
    kept = kept_pass(entry)
    kept_row = securing_row if kept == SECURING_PASS else album_row
    other_name = ALBUM_PASS if kept == SECURING_PASS else SECURING_PASS
    other_row = album_row if kept == SECURING_PASS else securing_row
    out = [_kept_pass_reads(track, kept, kept_row)]
    if was_read(other_row):
        out.append(_row_pass_reads(other_name, other_row))
    chase = entry.get("verified_read_chase")
    attempts = chase.get("attempts") if isinstance(chase, Mapping) else None
    if isinstance(attempts, Sequence) and not isinstance(attempts, str) and attempts:
        out.append(_chase_reads(attempts))
    return out


def _kept_pass_reads(
    track: object, name: str, row: Mapping[str, object] | None
) -> PassReads:
    """The kept read's pass, from the parsed log (which describes it) and its row."""
    seen = _row_seen(row) if was_read(row) else ()
    if not seen:
        crc = str(getattr(track, "copy_crc", "") or "").upper()
        others = tuple(
            SeenRead(str(o.crc).upper(), whole(getattr(o, "count", None)))
            for o in getattr(track, "other_reads", ()) or ()
            if getattr(o, "crc", None)
        )
        seen = ((SeenRead(crc, None, True),) if crc else ()) + others
    skips, errors, counted = _row_counts(row)
    if counted is None:
        counts = getattr(track, "paranoia_counts", None)
        if isinstance(counts, Mapping) and "SKIP" in counts:
            skips = whole(counts.get("SKIP"))
            errors = whole(counts.get("READERR", 0))
            counted = COUNTED_ONE_READ if skips is not None else None
    elapsed = number(getattr(track, "extraction_elapsed_seconds", None))
    reads = whole(getattr(track, "rip_count", None))
    return PassReads(name, reads, seen, elapsed, skips, errors, counted)


def _row_pass_reads(name: str, row: Mapping[str, object] | None) -> PassReads:
    """A pass the parsed log does not describe, from its record row alone.

    None of its reads is the file's, so none is marked kept, whatever its own
    record kept; and a row whose track did not finish says so
    (``audio_ripped: false``: the securing pass of 2026-12-14 was stopped in
    its second read of track 18).
    """
    seen = tuple(SeenRead(r.crc, r.times, each=r.each) for r in _row_seen(row))
    skips, errors, counted = _row_counts(row)
    total = sum(r.times or 0 for r in seen)
    finished = (row or {}).get("audio_ripped")
    return PassReads(
        name,
        total or None,
        seen,
        None,
        skips,
        errors,
        counted,
        finished=finished if isinstance(finished, bool) else None,
    )


def _chase_reads(attempts: Sequence[object]) -> PassReads:
    """The chase's single reads, each timed by the chase itself."""
    seen: list[SeenRead] = []
    for attempt in attempts:
        if not isinstance(attempt, Mapping):
            continue
        crc = str(attempt.get("eac_crc") or "?").upper()
        seconds = number(attempt.get("seconds"))
        seen.append(SeenRead(crc, 1, bool(attempt.get("kept")), seconds))
    timed = [r.seconds for r in seen if r.seconds is not None]
    total = sum(timed) if timed and len(timed) == len(seen) else None
    return PassReads(CHASE, len(seen), tuple(seen), total, None, None, None)


def _row_seen(row: Mapping[str, object] | None) -> tuple[SeenRead, ...]:
    """A record row's distinct reads (``distinct_reads``, ``/13``), or ()."""
    entries = (row or {}).get("distinct_reads")
    if not isinstance(entries, list):
        return ()
    return tuple(
        SeenRead(
            str(e.get("eac_crc") or "?").upper(),
            whole(e.get("count")),
            e.get("kept") is True,
            each=_each(e.get("times")),
        )
        for e in entries
        if isinstance(e, Mapping)
    )


def _each(times: object) -> tuple[tuple[int, float], ...]:
    """A distinct read's ``times`` (``/17``) as ``(read, seconds)``, or ().

    Every entry must give its read number and its time, or none is used: a value
    timed for some of its reads and not others is not timed read by read.
    """
    if not isinstance(times, list) or not times:
        return ()
    found: list[tuple[int, float]] = []
    for entry in times:
        read = whole(entry.get("read")) if isinstance(entry, Mapping) else None
        us = whole(entry.get("us")) if isinstance(entry, Mapping) else None
        if not read or us is None:
            return ()
        found.append((read, us / 1_000_000))
    return tuple(found)


def _row_counts(
    row: Mapping[str, object] | None,
) -> tuple[int | None, int | None, str | None]:
    """``(skips, read errors, COUNTED_*)`` from a row's counters, or Nones."""
    if not was_read(row) or (row or {}).get("counts_from") != "counters":
        return None, None, None
    skips = whole((row or {}).get("skips"))
    errors = whole((row or {}).get("read_errors"))
    if skips is None or errors is None:
        return None, None, None
    return skips, errors, COUNTED_EVERY_READ


def was_read(row: Mapping[str, object] | None) -> bool:
    return isinstance(row, Mapping) and row.get("state") == "read"


def whole(value: object) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None


def number(value: object) -> float | None:
    """A time or count from a record: a finite number at or above zero, else None.

    Infinite and too-large values are refused as well as negative ones and NaN:
    the words print a time with ``int()``, which raises on infinity, and a
    record's JSON can hold an integer too large for a float. Never raises.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        as_float = float(value)
    except OverflowError:  # an integer larger than any float
        return None
    return as_float if as_float >= 0 and math.isfinite(as_float) else None
