# SPDX-License-Identifier: GPL-3.0-only
"""May the next pass be asked for at a slower speed, and did the last one slow down?

**Why this module exists (TASKS R456, the fork's round 48 lap 3 S19).** The ladder
(:mod:`platterpus.read_speed_ladder`) re-reads a disc with read errors at 8x, 4x and
2x. It sends the ripper's ``-S`` for that, and up to the fork's ``.27`` a drive that
refused ``-S`` ended the rip, so the worker closed a lock on anything but a plain yes
in the log's ``Speed:`` line (TASKS R95). ``.28`` ended that abort: a refused speed
leaves the drive at its own (``cyanrip@178ed480:src/cyanrip_main.c:1140-1160``). It
also stopped asking the drive beforehand, so its first pass says ``default (drive not
asked whether it can change speed)``, which is no yes. The lock closed on that line
on every drive, and from ``.28`` no slower pass ever ran.

**Two questions, asked after each pass:**

1. *Is it safe to send a speed?* Yes where the drive says it can change speed, and
   where the line is one that only a build which reads on after a refusal prints.
   No for every other wording, known or not (R95's rule, kept): an unknown line may
   come from a build that aborts.
2. *Did asking do anything?* Some drives take the request, report no error and read
   exactly as before: the BDR-209D read the outer edge at 8.6x before a request for
   4x and after it. ``Speed:  4x`` is what was asked, never what happened, so it is
   not evidence. What is: each track's own ``Extraction speed:``, this pass against
   the pass before. Where it has not fallen, two more whole-disc passes would buy
   nothing, so the lock closes and the ladder goes on to ``-Z``, which reads harder
   instead of slower and works on any drive. **A small fall is neither** (TASKS
   R480): a disc read at 8.8x has little to lose at 8x, and 7.7x from a drive that
   obeyed was called "no slower", so 4x and 2x were never tried. It is more than the
   same speed read twice gives, so the next rung is asked for, and that one shows it.

**What drive setup knows comes first (TASKS R457).** A disc that the drive already reads
at about 8x or below shows no fall at 8x either, so the passes alone cannot tell a drive
that ignores the request from one that has not had to act on it yet. Setup can: it times
the drive once, on a disc it reads fast, and the answer is kept with the drive
(``speed_answer``). So:

* *It does not slow down* (the BDR-209D): the lock is closed from the start
  (:func:`lock_at_start`), and the pass that used to find it out is not spent.
* *It does*: a pass that reads no slower keeps the lock open while it reads at about
  the speed asked for or below, and 4x and 2x are asked for too. One that reads well
  above it closes the lock all the same: what this pass did outweighs what a check
  once found.
* *Not known*, or known of another firmware: decided from the passes, as above. There
  the limit stands, on purpose: asking on regardless would cost a drive that ignores
  speeds, and reads such a disc at 1 to 3x, two whole passes for nothing each time.

Pure, no Qt, no I/O, and never raises. A wrong "it did not slow down" costs the
slower passes, which is where every drive stood before; a wrong "it did" costs a
whole-disc pass or two. Where there is nothing to compare, the ladder goes on: a disc
on which every track has errors is the one that most needs a slower read.
"""

from __future__ import annotations

import logging
import statistics
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final

from platterpus.speed_answer import REACHED_SHARE

log = logging.getLogger(__name__)

#: How the line opens on a build that reads on when a speed is refused (``.28`` and
#: later), on a pass that sent no speed. Lower case, as the comparison is made.
_NOT_ASKED: Final[str] = "default (drive not asked"

#: A pass counts as slower when its tracks were read, in the middle, at no more than
#: this share of the speed the pass before read them at. Measured on 2026-12-27 over
#: the BDR-209D logs on our evidence branch: of 206 reads of a track repeated with no
#: speed asked for, 98% came out between 0.97 and 1.12 of the read before. So 0.85 is
#: well clear of a drive that did nothing, and a ladder rung halves the speed.
SLOWER_SHARE: Final[float] = 0.85

#: And as no slower at this share or more, a little below the 0.97 of those repeats.
#: Between the two, nobody can say (TASKS R480).
SAME_SPEED_SHARE: Final[float] = 0.95


@dataclass(frozen=True)
class SpeedLock:
    """Whether the ladder may send a speed on its next pass, and why not if not."""

    locked: bool
    #: Why it is locked, as the words before *"— re-reading until …"*; "" when open.
    reason: str = ""
    #: Whether this pass read more slowly than the one before it, by the tracks' own
    #: speeds. None: no speed was asked for, the two share no track to compare, or the
    #: fall was too small to say.
    slowed: bool | None = None


#: The ladder may go on slowing down.
OPEN: Final[SpeedLock] = SpeedLock(locked=False)


#: Closed before the first pass: drive setup timed the drive (TASKS R457).
KNOWN_NOT_TO_SLOW: Final[SpeedLock] = SpeedLock(
    True, "drive setup found that this drive reads no slower when asked"
)


def lock_at_start(drive_obeys: bool | None) -> SpeedLock:
    """The lock a rip begins with, from what drive setup knows (None: nothing)."""
    return KNOWN_NOT_TO_SLOW if drive_obeys is False else OPEN


def plan_words(drive_obeys: bool | None) -> str:
    """What the ladder will do, for the plan a rip prints before it starts."""
    if drive_obeys is False:
        return (
            "no later pass sends one either: drive setup found that this drive reads "
            "no slower when asked. A pass that finishes with unrecoverable read "
            "errors is followed by stricter re-reads (-Z) instead."
        )
    known = (
        " Drive setup found that this drive reads slower when asked."
        if drive_obeys
        else ""
    )
    return (
        "slower rungs are only used if a pass finishes with unrecoverable read "
        f"errors.{known}"
    )


def clean_track_speeds(parsed_log: object) -> dict[int, float]:
    """Each track's own read speed, for the tracks this pass read without errors.

    A track with failed reads is left out: the drive's retries set its speed, not the
    speed asked for, so it can go up on a slower pass and down on an equal one.
    Empty where the ripper prints no such line (upstream's does not). Never raises.
    """
    try:
        speeds: dict[int, float] = {}
        for track in getattr(parsed_log, "tracks", ()) or ():
            number = getattr(track, "number", None)
            speed = getattr(track, "extraction_speed", None)
            if not isinstance(number, int) or not isinstance(speed, int | float):
                continue
            if "error" in (getattr(track, "status", "") or "").lower() or speed <= 0:
                continue
            speeds[number] = float(speed)
        return speeds
    except Exception:  # noqa: BLE001 — a policy helper must never crash the rip
        log.exception("could not read the pass's track speeds")
        return {}


def slowed_down(before: Mapping[int, float], after: Mapping[int, float]) -> bool | None:
    """Whether ``after`` read the same tracks more slowly than ``before``.

    The middle of the per-track shares, over the tracks both passes read cleanly, so
    one odd track decides nothing. ``None`` where the two share no such track, or the
    middle one is between :data:`SLOWER_SHARE` and :data:`SAME_SPEED_SHARE`.
    """
    shares = [
        after[number] / before[number]
        for number in sorted(before.keys() & after.keys())
        if before[number] > 0
    ]
    if not shares:
        return None
    middle = statistics.median(shares)
    if SLOWER_SHARE < middle < SAME_SPEED_SHARE:
        return None
    return middle <= SLOWER_SHARE


def judge_speed_lock(
    parsed_log: object,
    *,
    asked_speed: int,
    before: Mapping[int, float],
    asked_before: int = 0,
    drive_obeys: bool | None = None,
) -> SpeedLock:
    """The lock after one pass: see the module docstring for the two questions.

    ``asked_speed`` is the ``-S`` this pass was sent (0: none); ``before`` is the
    :func:`clean_track_speeds` of the pass before it (empty for the first), and
    ``asked_before`` the ``-S`` that one was sent. ``drive_obeys`` is what drive setup
    knows (``speed_answer.drive_obeys``). Never raises; a log that cannot be judged
    locks.
    """
    try:
        info = getattr(parsed_log, "ripping_info", None)
        line = str(getattr(info, "speed_line", "") or "").strip().lower()
        if "unchangeable" in line:
            return SpeedLock(True, "drive can't change speed")
        if "failed" in line:
            return SpeedLock(True, f"drive refused {asked_speed}×", slowed=False)
        if asked_speed <= 0:
            if line.startswith(_NOT_ASKED) or "changeable" in line:
                return OPEN
            return SpeedLock(True, "the log does not say a speed may be asked for")
        if not line[:1].isdigit():
            # A disc image has no speed, and a wording we do not know is no yes.
            return SpeedLock(True, f"the log does not say {asked_speed}× was taken")
        if asked_speed == asked_before:
            # Read again at the speed it already had, to raise `-Z` at the floor:
            # no slower read was asked for, so none is missing.
            return OPEN
        after = clean_track_speeds(parsed_log)
        slowed = slowed_down(before, after)
        if slowed is False:
            both = sorted(before.keys() & after.keys())
            was = statistics.median([before[n] for n in both])
            now = statistics.median([after[n] for n in both])
            if drive_obeys and now <= asked_speed * REACHED_SHARE:
                # It reads this disc that slowly by itself, so nothing fell, and a
                # drive known to obey is asked for the next rung (TASKS R457).
                return SpeedLock(locked=False, slowed=False)
            return SpeedLock(
                True,
                f"asked for {asked_speed}×, and the drive read no slower "
                f"({was:.1f}× before, {now:.1f}× now)",
                slowed=False,
            )
        return SpeedLock(locked=False, slowed=slowed)
    except Exception:  # noqa: BLE001 — a policy helper must never crash the rip
        log.exception("could not judge the pass's speed; sending no more speeds")
        return SpeedLock(True, "the pass's speed could not be judged")
