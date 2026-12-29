# SPDX-License-Identifier: GPL-3.0-only
"""Does this drive read slower when it is asked to? The answer, kept per drive (R457).

**Why.** A disc with read errors is read again at 8x, 4x and 2x, because a slower
read often gets what a fast one missed. Some drives take the request, report no
error, and read exactly as before: the test rig's Pioneer does. Until 0.7.144 that
was found out afresh on every such disc, at the cost of one whole pass, and a drive
that does obey was given up on when the disc was already being read slowly (the
limit TASKS R480 kept). It is a property of the drive, so drive setup measures it
once (the owner's rule of 2026-11-12) and the answer is kept here, in the drive's
profile, with the firmware it was measured under and the day.

**Three answers.** :data:`OBEYS`, :data:`IGNORES` and :data:`NOT_DETERMINED`; how
they are reached is ``speed_check_rule``. The third is saved too, so that the drive's
report can say why nothing is known, but nothing acts on it: a rip then finds out as
it goes, as it always has. A **new firmware** makes any answer stale, because the
firmware is what obeys or does not (:func:`state_now`).

**No words of the ripper's are kept in the profile.** Its messages can name a file
in a home folder, and the drive report, which people send, promises there is none.
So a reason is one of our own codes (:data:`WHY_WORDS`); cyanrip's own sentence is
shown in the window and written to the log when the check runs.

Pure, Qt-free, never raises. ``tests/test_speed_answer.py`` holds it.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Mapping
from dataclasses import asdict, dataclass, replace
from typing import Final

from platterpus import inbound_text

log = logging.getLogger(__name__)

#: What the drive did when it was asked to read at :data:`ASKED_X`.
OBEYS: Final[str] = "obeys"
IGNORES: Final[str] = "ignores"
NOT_DETERMINED: Final[str] = "not_determined"
_STATES: Final[frozenset[str]] = frozenset({OBEYS, IGNORES, NOT_DETERMINED})

#: :func:`state_now` only: there is no answer, or one from another firmware.
NOT_CHECKED: Final[str] = "not_checked"
FIRMWARE_CHANGED: Final[str] = "firmware_changed"

#: The speed the check asks for. 4x is the middle of the three the slower passes use
#: (``read_speed_ladder.DEFAULT_LADDER``), and at a disc's outer edge even a slow
#: drive reads at twice that by itself, so an answer can be seen.
ASKED_X: Final[int] = 4

#: A drive that came down to no more than this share of what was asked for "reached"
#: it. One that obeys but stops at its own lowest speed (8x is common) is above it,
#: and asking such a drive for 4x and 2x on a disc it reads slowly buys nothing.
REACHED_SHARE: Final[float] = 1.3

# --- Why there is no answer, or what is odd about the one there is ----------------
WHY_NONE: Final[str] = ""
#: The drive answered the request with an error, and read on at its own speed.
WHY_REFUSED: Final[str] = "refused"
WHY_SHORT: Final[str] = "disc_too_short"
WHY_UNSTEADY: Final[str] = "speed_not_steady"
WHY_READ_ERRORS: Final[str] = "read_errors"
WHY_ALREADY_SLOW: Final[str] = "already_slow"
WHY_SMALL_FALL: Final[str] = "small_fall"
WHY_FASTER: Final[str] = "read_faster"
WHY_TOO_SLOW: Final[str] = "slower_than_asked"
WHY_NOT_BACK: Final[str] = "did_not_come_back"
WHY_IMPLAUSIBLE: Final[str] = "implausible"
WHY_NOT_ASKED: Final[str] = "not_known_to_be_asked"
WHY_NO_TOC: Final[str] = "no_track_list"
#: cyanrip took too long to look at the disc before it reads, which every read repeats.
WHY_SLOW_LOOK: Final[str] = "slow_to_look_at_a_disc"
WHY_RIPPER: Final[str] = "ripper_failed"
WHY_OLD_RIPPER: Final[str] = "ripper_cannot_stop_a_track"
WHY_NO_FILE: Final[str] = "no_temporary_file"
#: :func:`keep` only: two checks under one firmware came out differently.
WHY_DISAGREE: Final[str] = "two_checks_disagree"

#: The same, as a person reads them after "not determined: ". One home for the
#: window, the drive report and the review, so none can word one differently.
WHY_WORDS: Final[dict[str, str]] = {
    WHY_REFUSED: "the drive answered the request with an error",
    WHY_SHORT: "this disc is too short for the check; a full-length CD works",
    WHY_UNSTEADY: "the drive's speed kept changing while it read this disc",
    WHY_READ_ERRORS: "this disc has read errors where the check reads",
    WHY_ALREADY_SLOW: "it read this disc too slowly by itself to tell a difference",
    WHY_SMALL_FALL: "it read a little slower, too little to be sure",
    WHY_FASTER: "it read faster when asked to read slower, so something else changed",
    WHY_TOO_SLOW: "it read far slower than it was asked to, so something else held it up",
    WHY_NOT_BACK: (
        "it did not speed up again when asked to, so the disc or the drive may have "
        "slowed by itself"
    ),
    WHY_IMPLAUSIBLE: "the speeds measured are not ones a drive reads at",
    WHY_NOT_ASKED: "cyanrip did not say that it asked the drive for a speed",
    WHY_NO_TOC: "the disc's track list could not be read",
    WHY_SLOW_LOOK: "the drive takes too long to look at a disc for the check",
    WHY_RIPPER: "cyanrip stopped before the check was done",
    WHY_OLD_RIPPER: "this cyanrip build cannot stop reading a track partway",
    WHY_NO_FILE: "no temporary file could be made for the check",
    WHY_DISAGREE: "two checks of this drive came out differently",
}

#: No CD drive reads past this; a saved figure above it is not one we wrote.
_MAX_X: Final[float] = 100.0


@dataclass(frozen=True)
class SpeedAnswer:
    """One speed check's answer. Saved per drive in its profile."""

    state: str
    #: How fast it read by itself, and when asked for ``asked_x``; None: not measured.
    own_x: float | None = None
    at_asked_x: float | None = None
    asked_x: int = ASKED_X
    #: One of the ``WHY_*`` codes; "" where there is nothing to explain.
    why: str = WHY_NONE
    #: The firmware the drive reported then, the moment (UTC), and the ripper build.
    release: str = ""
    measured_at: str = ""
    ripper: str = ""


def state_now(answer: SpeedAnswer | None, current_release: str) -> str:
    """The answer that holds for the drive as it is now. Never raises.

    The same rule as the cache check's (``cache_check_plan.verdict_state``): stale only
    where both firmware revisions are known and differ. A drive that reports none is
    taken at its saved answer, since asking again would not make it report one.
    """
    if answer is None:
        return NOT_CHECKED
    measured_under, now = answer.release.strip(), current_release.strip()
    if measured_under and now and measured_under != now:
        return FIRMWARE_CHANGED
    return answer.state


def check_due(answer: SpeedAnswer | None, current_release: str) -> bool:
    """Whether drive setup should run the check: there is no answer that holds.

    *Not determined* counts as none. Its reason is nearly always the disc that was in,
    and the next disc may do; the setup window still tries once per opening, no more.
    """
    return state_now(answer, current_release) not in (OBEYS, IGNORES)


def drive_obeys(answer: SpeedAnswer | None, current_release: str) -> bool | None:
    """What the rip's slower passes may take as known; None: find out as before.

    True only for a drive that got down to about the speed asked for. One that obeys but
    has a higher lowest speed is None: on a disc it already reads that slowly, asking
    again would cost whole passes for nothing, and the passes themselves show it.
    """
    state = state_now(answer, current_release)
    if state == IGNORES:
        return False
    if state != OBEYS or answer is None or answer.at_asked_x is None:
        return None
    return True if answer.at_asked_x <= answer.asked_x * REACHED_SHARE else None


def keep(saved: SpeedAnswer | None, new: SpeedAnswer) -> SpeedAnswer:
    """Which answer the profile holds after a check. Pure, never raises.

    The new one, with two exceptions, both for the same firmware. A check that could
    not tell (a short disc, a scratch) takes nothing away from one that could. And two
    checks that both could, and differ, leave the question open (:data:`WHY_DISAGREE`),
    so the next check decides: one of them was wrong, and nothing here says which.
    """
    if saved is None or state_now(saved, new.release) not in (OBEYS, IGNORES):
        return new
    if new.state == NOT_DETERMINED:
        return saved
    if new.state != saved.state:
        return replace(new, state=NOT_DETERMINED, why=WHY_DISAGREE)
    return new


def _x(value: float | None) -> str:
    return "?" if value is None else f"{value:.1f}×"


def words(answer: SpeedAnswer | None, current_release: str = "") -> str:
    """The answer as one plain phrase, for every place that shows it. Never raises."""
    state = state_now(answer, current_release)
    if answer is None or state == NOT_CHECKED:
        return "not checked yet"
    if state == FIRMWARE_CHANGED:
        return "not checked yet with the drive's new firmware"
    asked = f"{answer.asked_x}×"
    if state == OBEYS:
        said = f"yes: {_x(answer.own_x)} by itself, {_x(answer.at_asked_x)} when asked for {asked}"
        if drive_obeys(answer, current_release) is None:
            said += ", which is probably its slowest"
        return said
    if state == IGNORES:
        said = (
            f"no: {_x(answer.own_x)} by itself and still {_x(answer.at_asked_x)} when "
            f"asked for {asked}"
        )
        if answer.why:
            said += f" ({WHY_WORDS.get(answer.why, answer.why)})"
        return said
    return f"not determined: {WHY_WORDS.get(answer.why, 'no reason was recorded')}"


def report_block(answer: SpeedAnswer | None, current_release: str) -> dict[str, object]:
    """``settings.drive_setup.speed_check`` for a rip report (schema 61). Pure.

    ``answer`` is :func:`state_now`: an answer from another firmware is recorded as
    ``firmware_changed``, never as the answer it was, because the rip did not use it.
    """
    known = answer if answer is not None else SpeedAnswer(NOT_CHECKED)
    return {
        "answer": state_now(answer, current_release),
        "asked_speed_x": known.asked_x if answer is not None else None,
        "own_speed_x": known.own_x,
        "speed_when_asked_x": known.at_asked_x,
        "why": known.why or None,
        "firmware": known.release or None,
        "checked_at": known.measured_at or None,
        "ripper": known.ripper or None,
    }


# --- Stored form --------------------------------------------------------------------


def to_dict(answer: SpeedAnswer | None) -> dict[str, object] | None:
    """JSON-ready values for ``drive_profiles.json``."""
    return asdict(answer) if answer is not None else None


def _speed(value: object) -> float | None:
    """A stored speed, or None when it is not one a drive reads at."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    try:
        speed = float(value)  # a whole number too large for a float raises here
    except OverflowError:
        return None
    return speed if math.isfinite(speed) and 0 < speed <= _MAX_X else None


def from_dict(raw: object) -> SpeedAnswer | None:
    """Rebuild a saved answer; None when absent or not one. Never raises.

    An *obeys* or *ignores* whose two speeds are not both there is dropped whole: a
    rip would act on it, and what it rests on is gone. Dropped means checked again.
    """
    if not isinstance(raw, Mapping):
        return None
    state = raw.get("state")
    if not isinstance(state, str) or state not in _STATES:
        return None
    own, at_asked = _speed(raw.get("own_x")), _speed(raw.get("at_asked_x"))
    if state != NOT_DETERMINED and (own is None or at_asked is None):
        log.warning("a saved speed answer has no speeds beside it; ignored")
        return None
    asked = raw.get("asked_x")
    if type(asked) is not int or not 1 <= asked <= _MAX_X:
        return None
    why = raw.get("why")
    return SpeedAnswer(
        state=state,
        own_x=own,
        at_asked_x=at_asked,
        asked_x=asked,
        why=why if isinstance(why, str) and why in WHY_WORDS else WHY_NONE,
        release=inbound_text.stored_text(raw.get("release"), 40),
        measured_at=inbound_text.stored_text(raw.get("measured_at"), 40),
        ripper=inbound_text.stored_text(raw.get("ripper"), 120),
    )
