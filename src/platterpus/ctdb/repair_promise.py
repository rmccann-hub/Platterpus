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

The repair can also never be asked for: no CTDB check starts after the rip, or the
next disc is started before it is done (TASKS R476, R477). :func:`given_up_text` is
for those, and :func:`unfinished_question` is asked before the second happens.

Pure and Qt-free; never raises (the inputs are records other code wrote).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Final

from platterpus.ctdb.repair_types import RepairStatus
from platterpus.verified_read_chase import CHASE_SKIPPED_REPAIR_CONFIRMED

#: Why a repair a rip counted on was never asked for (TASKS R476): no CTDB check ran.
NO_CTDB_CHECK: Final[str] = "no CTDB check ran after this rip"
#: The same, when the check ended without an answer: it crashed (TASKS R477).
NO_CTDB_ANSWER: Final[str] = "the CTDB check ended without an answer"
#: The same, when the app was closed before the check had answered (TASKS R477).
CLOSED_FIRST: Final[str] = "the app was closed before CTDB had answered"
#: Said when the person chose to let the last album's repair finish first.
WAITING_FOR_REPAIR: Final[str] = (
    "ⓘ Not started: the last disc's repair is not finished. Press Start again when "
    "the lines here say how it ended."
)
#: The same, when it ended while the question was open (TASKS R490).
REPAIR_ENDED_SINCE: Final[str] = (
    "ⓘ Not started, as you chose. The last disc's repair has ended since then: the "
    "lines here say how. Press Start again when you are ready."
)
#: What a repair stopped by closing the app leaves, and what to do about it.
REPAIR_LATER: Final[str] = (
    "The tracks it would put right stay as they are. To have them repaired later, "
    "choose File → Check an old rip… and pick the album's folder."
)
#: The same after an uninstall, when there is no app left to do it in (TASKS R497).
REPAIR_KEEP_OPEN: Final[str] = (
    "The tracks it would put right stay as they are. To have them repaired, keep this "
    "window open until the lines in the log view say how the repair ended."
)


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


def never_repaired_text(
    retried_tracks: object, result: object, *, album: str = ""
) -> str | None:
    """What the person is told about those tracks, or None when there are none.

    ``album`` names the folder, for an album that is no longer the one on screen.
    """
    numbers = tracks_never_repaired(retried_tracks, result)
    if not numbers:
        return None
    record = getattr(result, "repair", None)
    why = getattr(record, "reason", "") or getattr(result, "message", "") or ""
    return _not_made(numbers, str(why), album)


def given_up_text(retried_tracks: object, why: str, *, album: str = "") -> str | None:
    """The same, for a repair nobody will ask for now; None when none was counted on."""
    numbers = tracks_left_to_the_repair(retried_tracks)
    return _not_made(numbers, why, album) if numbers else None


def _not_made(numbers: tuple[int, ...], why: str, album: str) -> str:
    named = ", ".join(str(n) for n in numbers)
    one = len(numbers) == 1
    which = f"Track {named}" if one else f"Tracks {named}"
    of = f" of “{album}”" if album else ""
    why = why.rstrip(".")
    return (
        f"⚠ {which}{of} {'was' if one else 'were'} not read again during the rip, "
        "because CTDB's repair was worked "
        f"out for {'it' if one else 'them'} and AccurateRip confirmed the result. "
        f"After the rip that repair was not made{f' ({why})' if why else ''}, so "
        f"{'the track is' if one else 'the tracks are'} still as first read, and not "
        "verified. What you can do: choose File → Check an old rip… and pick "
        f"{'that' if album else 'this'} "
        "album's folder, which asks CTDB again and can make a repaired copy; or rip "
        "the disc again."
    )


def copies_left_text(album: str, made: str, masters: str, *, closing: bool) -> str:
    """Said when a rip's copies were not made again from the files that replaced its
    FLACs. ``made`` names the copies; none made, no text."""
    if not made:
        return ""
    why = "Platterpus was closed first" if closing else "a newer rip had started"
    return (
        f"⚠ The copies of “{album}” ({made}) were not made again from {masters}, "
        f"because {why}. They are as they were before. What you can do: make new ones "
        "from the album's FLAC files, or rip the disc again."
    )


def unfinished_question(numbers: tuple[int, ...], album: str, *, running: bool) -> str:
    """What is asked before a new rip would cost the last album its repair.

    ``numbers`` are the tracks left to it. ``running``: it has begun, so a new rip does
    not stop it, and only the copies made from the tracks before it are at stake.
    """
    of = f" of “{album}”" if album else " of the last disc"
    if running:
        return (
            f"CTDB's repair{of} is being made. It goes on either way, but if a new rip "
            "starts now, the album's copies in other formats are not made again from "
            "the repaired tracks.\n\nStart the new rip anyway?"
        )
    named = ", ".join(str(n) for n in numbers)
    one = len(numbers) == 1
    return (
        f"{'Track' if one else 'Tracks'} {named}{of} {'was' if one else 'were'} not "
        f"read again, because CTDB's repair puts {'it' if one else 'them'} right. That "
        "repair has not been made yet. If a new rip starts now it will not be, and "
        f"{'the track stays' if one else 'the tracks stay'} as first read.\n\n"
        "Start the new rip anyway?"
    )


__all__ = [
    "CLOSED_FIRST",
    "NO_CTDB_ANSWER",
    "NO_CTDB_CHECK",
    "REPAIR_ENDED_SINCE",
    "REPAIR_KEEP_OPEN",
    "REPAIR_LATER",
    "WAITING_FOR_REPAIR",
    "copies_left_text",
    "given_up_text",
    "never_repaired_text",
    "tracks_left_to_the_repair",
    "tracks_never_repaired",
    "unfinished_question",
]
