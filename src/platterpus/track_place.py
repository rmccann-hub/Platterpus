# SPDX-License-Identifier: GPL-3.0-only
"""What settles the place of a track the ripper may have moved (TASKS R528).

The doubt is :mod:`platterpus.moved_track`'s, from the ripper's log. Three things end it
(:func:`settled_by`): AccurateRip matching the whole track, which it does only where the
track belongs; a CTDB repair, whose file holds CTDB's own samples; and CTDB, on one
condition.

CTDB confirms a track's **sound** wherever within 2,939 samples it finds it, as CUETools
does, so that another pressing of a disc still matches. A track the ripper moved
is moved by less than that. So it matches too, and until 2026-12-29 that match cleared
the doubt: a track 320 samples out of place read ``✓ CTDB (100)`` and ``Copy OK`` (found
by an independent review, before any release).

What settles the place is **where** it matches: at the offset at which the same
submission has the disc's other tracks (:func:`ctdb.matching.samples_from_the_others`).
Anywhere else, the match is the best evidence there is that the track did move.

**Which other tracks count.** Not one in doubt itself, and not one with a skip of its
own: two tracks moved by one drift agree with each other and prove nothing.

**One place for it.** :func:`placed_rows` writes the answer on CTDB's row (``displaced``)
where each surface takes its rows, and :func:`ctdb_confirms` is the one question they
ask of a row. A row nobody placed does not settle a doubt.

Pure; no Qt, no I/O; reads with ``getattr`` and never raises.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from dataclasses import replace
from typing import Final

from platterpus import moved_track
from platterpus.ctdb.matching import CtdbTrackResult, samples_from_the_others
from platterpus.parsers.rip_log import track_accuraterip_verified

#: What :func:`settled_by` answers with, and the report's ``place_settled_by``.
BY_ACCURATERIP: Final[str] = "accuraterip"
BY_CTDB: Final[str] = "ctdb"
BY_CTDB_REPAIR: Final[str] = "ctdb_repair"


def in_doubt(track: object) -> bool:
    """The ripper's log puts this track's place in doubt (``place_in_doubt``)."""
    return getattr(track, "place_in_doubt", False) is True


def _skipped(track: object) -> bool:
    counts = getattr(track, "paranoia_counts", None)
    return bool(counts.get("SKIP")) if isinstance(counts, dict) else False


def placed_rows(
    rows: Mapping[int, object], tracks: Iterable[object]
) -> dict[int, object]:
    """``rows`` with ``displaced`` set for each track whose place is in doubt.

    ``rows`` are CTDB's by track number, ``tracks`` the parsed log's. A row of another
    type is passed on as it is, so it settles nothing (:func:`ctdb_confirms`).
    """
    placed = dict(rows)
    known = [t for t in tracks if isinstance(getattr(t, "number", None), int)]
    doubted = [t for t in known if in_doubt(t)]
    if not doubted:
        return placed
    sure = [
        row
        for track in known
        if not in_doubt(track) and not _skipped(track)
        for row in (rows.get(getattr(track, "number", 0)),)
        if isinstance(row, CtdbTrackResult) and not row.outvoted
    ]
    for track in doubted:
        number = getattr(track, "number", 0)
        row = rows.get(number)
        if isinstance(row, CtdbTrackResult):
            placed[number] = replace(row, displaced=samples_from_the_others(row, sure))
    return placed


def ctdb_confirms(row: object | None, track: object) -> bool:
    """CTDB's per-track entry agrees, is not outvoted, and has the track in its place.

    The last is asked only of a track whose place is in doubt.
    """
    return ctdb_has_the_sound(row) and (
        not in_doubt(track) or getattr(row, "displaced", None) == 0
    )


def ctdb_has_the_sound(row: object | None) -> bool:
    """CTDB's per-track entry agrees and no stronger entry disagrees (TASKS R34)."""
    verdict = getattr(getattr(row, "verdict", None), "value", None)
    return verdict == "match" and getattr(row, "outvoted", None) is False


def place_words(row: object | None) -> str:
    """Where CTDB found a track whose place is in doubt: a clause, or ``""``."""
    displaced = samples_away(row)
    if displaced is None:
        return ", which does not say that it is in its place"
    if displaced == 0:
        return ""
    return f", but {moved_track.samples_off(displaced)}"


def samples_away(row: object | None) -> int | None:
    """The row's ``displaced``, for the report and the sentences; ``None`` unknown."""
    displaced = getattr(row, "displaced", None)
    return displaced if type(displaced) is int else None


def settled_by(
    track: object, ctdb_row: object | None = None, *, repaired: bool = False
) -> str | None:
    """What proves a doubted track is in its place; ``None`` where nothing does, or
    where there is no doubt to settle. ``ctdb_row`` is one of :func:`placed_rows`.
    """
    if not in_doubt(track):
        return None
    if track_accuraterip_verified(track):
        return BY_ACCURATERIP
    if repaired:
        return BY_CTDB_REPAIR
    return BY_CTDB if ctdb_confirms(ctdb_row, track) else None


def unsettled_tracks(
    rip_log: object,
    ctdb_rows: Mapping[int, object] | None = None,
    repaired: Collection[object] = (),
) -> list[int]:
    """The numbers of the tracks still in doubt, in the log's order.

    ``ctdb_rows`` are CTDB's as they come, by track number; they are placed here.
    """
    tracks = tuple(getattr(rip_log, "tracks", ()) or ())
    rows = placed_rows(ctdb_rows or {}, tracks)
    return [
        number
        for track in tracks
        if in_doubt(track)
        and type(number := getattr(track, "number", None)) is int
        and settled_by(track, rows.get(number), repaired=number in repaired) is None
    ]
