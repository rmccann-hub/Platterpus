# SPDX-License-Identifier: GPL-3.0-only
"""*Not verified: unreadable on this drive*: the verdict for a track no re-read could secure.

**Why this exists (TASKS R49; ``docs/eac-parity.md`` Part F row 5).** EAC reads a
bad sector up to 82 times, then flags it and moves on. We re-read too, bounded by
count (cyanrip's ``-r``) and, since round 39, by time (``chase_budget.py``,
``securing_time_limit.py``). What was missing is the ANSWER at the end: on the
owner's damaged disc (2026-10-21, and again 2026-12-14, when the album pass read
track 18 five times in 11 h 39 min with 13,838 paranoia skips) the log said
*re-reads did not converge* or *the ripper could not verify every read*, true and
not enough. The person needs to hear that this drive will not give this track
back, with the evidence: every read, its checksum, the time, and paranoia's own
count of what it could not read.

**The verdict applies when all three hold, and only then:**

1. **Nothing verifies the copy**: ``track_proof`` finds no proof (no AccurateRip
   match, no CTDB match, no reads agreeing), and no CTDB repair replaced it;
2. **its re-reads ended at a bound**: the ``-Z`` loop of the read kept stopped at
   the repeat limit or at our time limit (``secure_rerip_limit_stop``; the album
   pass's own ``-Z`` has the time limit too from 2026-12-16, so its stop there is
   named as the album pass's, ``securing_time_limit.album_pass_time_limit``), or the
   securing pass's re-read ended with nothing verified and was not kept, or the
   verified-read chase stopped at its attempt limit or time budget with nothing
   verified;
3. **paranoia counted what it could not read**: at least one skip or hard read
   error in a pass's counters (the ``-j`` record's ``paranoia_all_reads``, every
   read; or, without a record, the log's count for one read).

The third condition is what separates *unreadable* from *unstable*. Reads that
differ while paranoia reports nothing (tracks 12 and 14 of 2026-12-14's album
pass) keep the existing *re-reads did not converge* wording: the drive returned
audio it did not flag, and calling that unreadable would claim a failure nobody
measured. And a stop at OUR time limit with nothing counted is our limit, not a
finding about the disc (``eac_track_verdict``'s time-limit wording), so it is not
this verdict either.

**Each read's time.** The chase times each of its single reads itself, so each
is given. Before ``.39`` rebuilt, cyanrip timed a track's ``-Z`` reads together
(its ``Elapsed:`` row, the record's ``rip_time_us``), so such a pass gives the
total and says so; never a total divided by the count, which would be a number
nobody measured. From ``.39`` rebuilt the record's ``/17`` gives each whole read
its own time (``times`` on each distinct read, the fork's round 46 lap 3 S8), and
each value then carries its reads' own times, numbered as cyanrip numbers them.

Pure; no Qt, no I/O; never raises (property-tested).
"""

from __future__ import annotations

import logging
from collections.abc import Collection, Mapping
from typing import Final

from platterpus.chase_record import STOPPED_ATTEMPT_LIMIT, STOPPED_TIME_BUDGET
from platterpus.data_tracks import is_data_track
from platterpus.reread_limit import STOPPED_BY_REPEAT_LIMIT, STOPPED_BY_TIME_LIMIT
from platterpus.track_proof import PROOF_NONE, track_proof
from platterpus.unreadable_passes import kept_pass, number, passes_for, whole
from platterpus.unreadable_words import ALBUM_PASS, CHASE, Unreadable
from platterpus.verified_read_chase import CHASE_NONE_VERIFIED

log = logging.getLogger(__name__)

#: Which bound ended a pass's re-reads (the report's ``stopped[].by``).
BOUND_REPEAT_LIMIT: Final[str] = "repeat_limit"
BOUND_TIME_LIMIT: Final[str] = "time_limit"
BOUND_SECURING_PASS: Final[str] = "securing_pass_not_verified"
BOUND_CHASE_ATTEMPTS: Final[str] = "chase_attempt_limit"
BOUND_CHASE_TIME: Final[str] = "chase_time_budget"


def unreadable_tracks(
    rip_log: object,
    *,
    error_positions: object = None,
    retried_tracks: object = None,
    chased: Collection[int] = (),
    ctdb_rows: Mapping[int, object] | None = None,
    repaired: Collection[int] = (),
) -> dict[int, Unreadable]:
    """:func:`judge` for every track of a rip: the one call each surface makes.

    ``error_positions`` is the report's ``disc.error_positions`` block (with its
    ``securing_pass``), ``retried_tracks`` the worker's ``retried_tracks``,
    ``chased`` the tracks whose file is a chase read, ``ctdb_rows`` CTDB's
    per-track rows by number and ``repaired`` the tracks a CTDB repair rewrote.
    Never raises: an input of the wrong shape gives no verdict, never an error.
    """
    found: dict[int, Unreadable] = {}
    try:
        album = _rows(error_positions)
        securing = _rows(
            error_positions.get("securing_pass")
            if isinstance(error_positions, Mapping)
            else None
        )
        entries: dict[int, Mapping[str, object]] = {}
        for entry in retried_tracks if isinstance(retried_tracks, list) else ():
            if isinstance(entry, Mapping) and isinstance(entry.get("track"), int):
                entries.setdefault(int(entry["track"]), entry)
        for track in getattr(rip_log, "tracks", ()) or ():
            number = getattr(track, "number", None)
            if not isinstance(number, int) or isinstance(number, bool):
                continue
            verdict = judge(
                track,
                album_row=album.get(number),
                securing_row=securing.get(number),
                retried=entries.get(number),
                chased=number in chased,
                ctdb_track=(ctdb_rows or {}).get(number),
                repaired=number in repaired,
            )
            if verdict is not None:
                found[number] = verdict
    except (AttributeError, TypeError, ValueError):
        log.warning("could not judge the rip's tracks for unreadable", exc_info=True)
    return found


def _rows(block: object) -> dict[int, Mapping[str, object]]:
    """A positions block's rows by track number; ``{}`` for anything else."""
    rows = block.get("tracks") if isinstance(block, Mapping) else None
    found: dict[int, Mapping[str, object]] = {}
    for row in rows if isinstance(rows, list) else ():
        if isinstance(row, Mapping) and isinstance(row.get("number"), int):
            found.setdefault(int(row["number"]), row)
    return found


def judge(
    track: object,
    *,
    album_row: Mapping[str, object] | None = None,
    securing_row: Mapping[str, object] | None = None,
    retried: Mapping[str, object] | None = None,
    chased: bool = False,
    ctdb_track: object | None = None,
    repaired: bool = False,
) -> Unreadable | None:
    """The verdict for ``track`` (the parsed read the album keeps), or None.

    ``album_row`` and ``securing_row`` are the track's ``disc.error_positions``
    rows (the album pass's, and ``securing_pass``'s); ``retried`` its
    ``read_speed.retried_tracks`` entry; ``chased``, ``ctdb_track`` and
    ``repaired`` the facts ``track_proof`` and the record take. Never raises.
    """
    try:
        number = getattr(track, "number", None)
        if not isinstance(number, int) or isinstance(number, bool):
            return None
        if repaired or is_data_track(track):
            return None
        proof = track_proof(track, verified_reread=chased, ctdb_track=ctdb_track)
        if proof.kind != PROOF_NONE:
            return None
        entry: Mapping[str, object] = retried if isinstance(retried, Mapping) else {}
        bounds = _bounds(track, entry)
        if not bounds:
            return None
        passes = passes_for(track, album_row, securing_row, entry)
        if not any((p.skips or 0) + (p.read_errors or 0) > 0 for p in passes):
            return None
        return Unreadable(number, tuple(bounds), tuple(passes))
    except (AttributeError, TypeError, ValueError, KeyError):
        log.warning("could not judge whether a track is unreadable", exc_info=True)
        return None


def _bounds(track: object, entry: Mapping[str, object]) -> list[tuple[str, str]]:
    """Each bound that ended a pass's re-reads with nothing verified."""
    found: list[tuple[str, str]] = []
    kept = kept_pass(entry)
    stop = getattr(track, "secure_rerip_limit_stop", None)
    kind = getattr(stop, "kind", None)
    if kind == STOPPED_BY_REPEAT_LIMIT:
        reads = whole(getattr(stop, "repeat_limit_reads", None))
        said = f" of {reads} reads" if reads else ""
        found.append(
            (BOUND_REPEAT_LIMIT, f"{kept}'s re-reads at the repeat limit{said}")
        )
    elif kind == STOPPED_BY_TIME_LIMIT:
        seconds = whole(getattr(stop, "time_limit_seconds", None))
        said = f" of {seconds:,} s" if seconds else ""
        found.append(
            (BOUND_TIME_LIMIT, f"{kept}'s re-reads at Platterpus's time limit{said}")
        )
    if (
        whole(entry.get("reripped_z"))
        and entry.get("converged") is False
        and kept == ALBUM_PASS
    ):
        found.append(
            (BOUND_SECURING_PASS, "the securing pass's re-reads, none verified or kept")
        )
    chase = entry.get("verified_read_chase")
    if isinstance(chase, Mapping) and chase.get("outcome") == CHASE_NONE_VERIFIED:
        if chase.get("stopped_reason") == STOPPED_TIME_BUDGET:
            budget = number(chase.get("time_budget_seconds"))
            words = f" of {budget:,.0f} s" if budget is not None else ""
            found.append((BOUND_CHASE_TIME, f"{CHASE} at its time budget{words}"))
        elif chase.get("stopped_reason") == STOPPED_ATTEMPT_LIMIT:
            attempts = whole(chase.get("attempt_limit"))
            words = f" of {attempts} single reads" if attempts else ""
            found.append((BOUND_CHASE_ATTEMPTS, f"{CHASE} at its limit{words}"))
    return found
