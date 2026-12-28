# SPDX-License-Identifier: GPL-3.0-only
"""A repair a rip counted on, and what is said when it was not made after all.

During a rip, a track may be left as it was read because CTDB's repair was worked
out for it and both databases confirmed the result (``ctdb/repair_first.py``,
``PLANNING.md`` KDD-55). The repair itself runs after the rip and asks CTDB anew,
so it can still fail to happen: the network drops in between, a tool goes missing,
a file is changed. The track then holds a read AccurateRip did not verify **and**
nobody read it again, which is worse than either way on its own. This finds those
tracks, and says so with what to do; without it the person saw only "the CTDB
lookup failed".

Pure and Qt-free; never raises (the inputs are records other code wrote).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from platterpus.ctdb.repair_types import RepairStatus
from platterpus.verified_read_chase import CHASE_SKIPPED_REPAIR_CONFIRMED


def tracks_left_to_the_repair(retried_tracks: object) -> tuple[int, ...]:
    """The tracks this rip did not read again because a repair was confirmed.

    ``retried_tracks`` is the worker's own list (the report's
    ``read_speed.retried_tracks``), as objects read back from it may be.
    """
    if not isinstance(retried_tracks, Iterable) or isinstance(retried_tracks, str):
        return ()
    found: set[int] = set()
    for entry in retried_tracks:
        if not isinstance(entry, Mapping):
            continue
        number = entry.get("track")
        block = entry.get("verified_read_chase")
        if (
            isinstance(number, int)
            and not isinstance(number, bool)
            and isinstance(block, Mapping)
            and block.get("outcome") == CHASE_SKIPPED_REPAIR_CONFIRMED
        ):
            found.add(number)
    return tuple(sorted(found))


def tracks_never_repaired(retried_tracks: object, result: object) -> tuple[int, ...]:
    """Of those, the tracks the repair after the rip did not put right.

    ``result`` is the finished CTDB result, with its ``repair`` record when a
    repair was tried. A repair that rewrote other tracks does not cover this one.
    """
    left = tracks_left_to_the_repair(retried_tracks)
    record = getattr(result, "repair", None)
    if getattr(record, "status", None) is not RepairStatus.REPAIRED:
        return left
    rewritten = {getattr(row, "track", None) for row in getattr(record, "tracks", ())}
    return tuple(number for number in left if number not in rewritten)


def never_repaired_text(retried_tracks: object, result: object) -> str | None:
    """What the person is told about those tracks, or None when there are none."""
    numbers = tracks_never_repaired(retried_tracks, result)
    if not numbers:
        return None
    named = ", ".join(str(n) for n in numbers)
    one = len(numbers) == 1
    which = f"Track {named} was" if one else f"Tracks {named} were"
    record = getattr(result, "repair", None)
    why = str(
        getattr(record, "reason", "") or getattr(result, "message", "") or ""
    ).rstrip(".")
    return (
        f"⚠ {which} not read again during the rip, because CTDB's repair was worked "
        f"out for {'it' if one else 'them'} and AccurateRip confirmed the result. "
        f"After the rip that repair was not made{f' ({why})' if why else ''}, so "
        f"{'the track is' if one else 'the tracks are'} still as first read, and not "
        "verified. What you can do: choose File → Check an old rip… and pick this "
        "album's folder, which asks CTDB again and can make a repaired copy; or rip "
        "the disc again."
    )


__all__ = [
    "never_repaired_text",
    "tracks_left_to_the_repair",
    "tracks_never_repaired",
]
