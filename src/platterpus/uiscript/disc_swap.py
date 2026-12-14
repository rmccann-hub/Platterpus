"""``swap-disc``: what a disc swap asked for, and when it is over. Pure; no Qt.

**Why** (TASKS R260, the owner's choices of 2026-12-04). Full acceptance became
*every* pre-built test that uses the reference disc, run overnight, and then the
tests that need another disc: the damaged disc, and the Disc census over every
disc the owner has. A script could not change the disc, so each of those was a
run of its own. The owner chose *"Yes, add a swap step (Recommended)"*: a step
that says which disc to put in, waits a long time for the drive to report a new
one, and carries on. Runs stay unattended until a swap.

**The grammar**, read by :func:`parse_swap`::

    swap-disc [minutes] [until-none | optional | back | again] <what to put in, in words>

* ``minutes`` (a whole number, first): how long to wait, 1 to
  :data:`MAX_MINUTES`; :data:`DEFAULT_MINUTES` when left out.
* ``until-none``: the census's form. The swap may also END the census instead of
  bringing a disc: the tray closed with no disc in it, a disc this run has already
  read put back, or no new disc within the time. Without it the swap is
  REQUIRED: only a disc other than the one taken out ends it, and running out of
  time is a FAIL.
* ``optional`` (TASKS R277, the owner's word of 2026-12-05 to make the Full
  acceptance run test everything it can): a section that needs a disc the person
  may not have (one MusicBrainz does not know). It ends as a census ends, and
  then the rest of its ``run-block`` is DECLINED, not failed; the console says
  how to skip it, not how to finish.
* ``back`` (R277): put back the disc the run began with (the disc taken out at
  its first swap). Already in, it passes at once and the tray stays shut; only
  that disc ends the wait, and running out of time is a FAIL, as for a required
  swap. So the Full acceptance run's last step finds the reference disc however
  the swaps before it ended.
* ``again`` (the fork's A, our round 45 lap 2 S26, built 2026-12-14): put in
  again the last disc the census COUNTED, so a change of disc is measured apart
  from heat (another disc, the reference disc, the other again, the reference
  again). Already in, it passes at once; only that disc ends the wait, and
  running out of time is a FAIL. With no disc counted by a census in this run
  there is nothing to alternate with, and the rest of the section is declined.
* the words: what the person reads, after "Put in". Required: a swap that does
  not say what to put in cannot be followed.

**When is a disc "new"?** Identity is the window's own disc ID
(``MainWindow._current_disc_id``, the MusicBrainz disc ID the app's disc read
computes from the table of contents), read only once the app's own read of the
new disc has finished. The window finds the new disc itself, through the same
media poll that notices any disc put in (`drive_media.MediaWatcher`): this step
only watches what the window concluded, so there is one detector, not two.

:class:`SwapWatch` is the decision, fed one :class:`DriveView` per runner tick.
The step that feeds it is ``uiscript/disc_swap_verbs.py``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Final

from platterpus import drive_media

#: The word that makes a swap the census's form.
UNTIL_NONE: Final[str] = "until-none"
#: The word that makes a swap one the person may decline (TASKS R277).
OPTIONAL: Final[str] = "optional"
#: The word that asks for the disc the run began with (TASKS R277).
BACK: Final[str] = "back"
#: The word that asks for the last disc a census counted, again (the fork's A).
AGAIN: Final[str] = "again"
#: How long a swap waits when the script names no time: four hours.
DEFAULT_MINUTES: Final[int] = 240
#: The longest a swap may wait: a day. Longer is a typing mistake.
MAX_MINUTES: Final[int] = 24 * 60
#: How long the tray must read closed-and-empty before that ends a census.
#: Longer than the drive's own flicker (2.6 s at most, `drive_media`) and the
#: time a person takes to drop a disc on an open tray and push it in.
EMPTY_DONE_S: Final[float] = 15.0
#: How long, after a new disc is read, a census waits for MusicBrainz to answer,
#: so that a release picker or the unknown-album offer it opens is closed by the
#: step (a census needs no release) rather than by the run's 90 s guard.
SETTLE_S: Final[float] = 120.0


@dataclass(frozen=True)
class SwapRequest:
    """One parsed ``swap-disc`` line."""

    minutes: int
    until_none: bool
    words: str
    #: ``optional``: may end without a new disc, and the rest is declined.
    optional: bool = False
    #: ``back``: only the disc the run began with ends it.
    back: bool = False
    #: ``again``: only the last disc a census counted ends it.
    again: bool = False

    @property
    def may_end_without_disc(self) -> bool:
        """A census or an optional swap: an empty tray or a disc read before ends it."""
        return self.until_none or self.optional

    def limit_text(self) -> str:
        """``"4 hours"``, ``"30 minutes"``: the wait, as a person reads it."""
        hours, minutes = divmod(self.minutes, 60)
        if minutes == 0:
            return f"{hours} hour{'' if hours == 1 else 's'}"
        if hours == 0:
            return f"{minutes} minute{'' if minutes == 1 else 's'}"
        return f"{hours} h {minutes} min"

    def announcement(self) -> str:
        """What the console shows when the tray opens: the whole instruction."""
        verb = "put back" if self.back else ("put in again" if self.again else "put in")
        said = (
            f"NOW: {verb} {self.words}, and close the tray. The run carries on by "
            f"itself once the drive has read it (it waits up to {self.limit_text()})."
        )
        if self.back or self.again:
            said += " Only that disc ends the wait; another opens the tray again."
        if self.optional:
            said += (
                " To skip this part, put back a disc this run has already read, or "
                "close the tray with no disc in it; with no new disc in that time it "
                "is skipped. A skipped part is declined, not failed."
            )
        if self.until_none:
            said += (
                " To finish, close the tray with no disc in it, or put back a disc "
                "this run has already read; with no new disc in that time it "
                "finishes by itself."
            )
        return said


def parse_swap(args: tuple[str, ...] | list[str]) -> tuple[SwapRequest | None, str]:
    """``(request, problem)`` for the words after ``swap-disc``. Never raises."""
    words = list(args)
    minutes = DEFAULT_MINUTES
    if words and words[0].isdigit():
        minutes = int(words.pop(0))
        if not 1 <= minutes <= MAX_MINUTES:
            return None, f"wait 1 to {MAX_MINUTES} minutes, not {minutes}"
    mode = words[0].lower() if words else ""
    if mode in (UNTIL_NONE, OPTIONAL, BACK, AGAIN):
        words.pop(0)
    else:
        mode = ""
    text = " ".join(words).strip()
    if not text:
        return None, (
            "say what to put in: swap-disc [minutes] [until-none | optional | back "
            "| again] <which disc, in words>"
        )
    return (
        SwapRequest(
            minutes,
            mode == UNTIL_NONE,
            text,
            mode == OPTIONAL,
            mode == BACK,
            mode == AGAIN,
        ),
        "",
    )


def again_check(counted: str, current: str) -> tuple[str, str]:
    """``(answer, words)`` for ``swap-disc again`` before the tray opens. Pure.

    ``counted`` is the last disc a census counted in this run (``""``: none);
    ``current`` the disc in the drive now. The answer is ``"none"`` (nothing to
    alternate with: the rest of the section is declined), ``"in"`` (that disc is
    in already; the tray stays shut) or ``"swap"`` (open the tray and wait).
    """
    if not counted:
        return "none", (
            "no disc was counted by a census in this run, so there is no other "
            "disc to alternate with the reference disc"
        )
    if current == counted:
        return "in", f"the last disc the census counted ({counted}) is in already"
    return "swap", ""


def back_check(swapped: bool, first: str, current: str) -> tuple[str, str]:
    """``(answer, words)`` for ``swap-disc back`` before the tray opens. Pure.

    ``swapped``: a swap ran earlier in this run; ``first``: the disc it took out
    (``""`` when none was identified); ``current``: the disc in the drive now.
    The answer is ``"in"`` (nothing to do), ``"unknown"`` (which disc to ask for
    cannot be said, so nothing is asked) or ``"swap"`` (open the tray and wait).
    """
    if not swapped:
        return "in", (
            "no disc was swapped in this run, so the disc it began with is still "
            "in; the tray stays shut"
        )
    if not first:
        return "unknown", (
            "the disc this run began with was not identified when it was taken "
            "out, so which disc to put back cannot be checked; nothing is asked"
        )
    if current == first:
        return (
            "in",
            f"the disc this run began with ({first}) is in; the tray stays shut",
        )
    return "swap", ""


@dataclass(frozen=True)
class DriveView:
    """What the window shows about the drive, read on one tick."""

    #: The media poll's last reading (`drive_media` statuses), or ``None``.
    status: str | None
    #: The window's disc ID, ``""`` when no disc is identified.
    disc_id: str
    #: Tracks the window read from the disc in the drive; 0 when none.
    tracks: int
    #: The window's own disc read is running.
    scanning: bool


class Verdict(Enum):
    """What one tick decided."""

    WAIT = "wait"
    #: A disc other than the one taken out (and, for a census, not read before).
    NEW = "new"
    #: The disc taken out came back: a required swap opens the tray again.
    SAME_BACK = "same back"
    #: A census ends: a disc already read was put back.
    DONE_REPEAT = "done: a disc already read"
    #: A census ends: the tray was closed with no disc in it.
    DONE_EMPTY = "done: the tray closed empty"
    #: ``back``: a disc other than the one asked for: the tray opens again.
    WRONG = "wrong disc"


#: Readings that say no disc is in: the tray is open, empty, or still loading.
_GONE: Final[frozenset[str]] = frozenset(
    {drive_media.OPEN, drive_media.EMPTY, drive_media.NOT_READY}
)


@dataclass
class SwapWatch:
    """Decides, tick by tick, whether the swap is over. Pure state.

    ``taken_out`` is the disc in the drive when the tray opened (``""`` if none
    was identified); ``seen`` every disc this run's swaps have already met, which
    a census will not count twice; ``until_none`` is True for a census and for an
    optional swap, which end the same way; ``wanted``, for ``back``, the only disc
    that ends the wait.
    """

    taken_out: str
    seen: frozenset[str]
    until_none: bool
    wanted: str = ""
    #: The disc that was in has been seen to leave (the window cleared it, the
    #: drive reported the tray open or empty, or another disc ID showed).
    left: bool = False
    #: Since it left, the window has cleared its view or read a disc: a disc it
    #: shows now is one it READ after the swap began, not the one still on
    #: screen from before (the window keeps showing the old disc for the six
    #: seconds a removal takes to be believed, `drive_media.REMOVAL_CONFIRM_S`).
    fresh: bool = False
    #: When the tray first read empty-and-closed in the current run of readings.
    empty_since: float | None = None
    #: The drive reported the tray open at some point: an empty reading before
    #: that is the tray still on its way out, not a person's answer.
    saw_open: bool = False
    #: Discs the window read during this swap that it did not accept, in order.
    refused: list[str] = field(default_factory=list)

    def observe(self, view: DriveView, now: float) -> tuple[Verdict, str]:
        """``(verdict, disc id)`` for one tick's view. Never raises."""
        if view.status == drive_media.OPEN:
            self.saw_open = True
        if (
            view.status in _GONE
            or view.tracks == 0
            or (self.taken_out and view.disc_id != self.taken_out)
        ):
            self.left = True
        if self.left and (view.tracks == 0 or view.scanning):
            self.fresh = True
        if view.status == drive_media.EMPTY and self.saw_open:
            if self.empty_since is None:
                self.empty_since = now
        else:
            self.empty_since = None
        if (
            self.until_none
            and self.empty_since is not None
            and now - self.empty_since >= EMPTY_DONE_S
        ):
            return Verdict.DONE_EMPTY, ""
        landed = (
            self.left
            and self.fresh
            and not view.scanning
            and view.tracks > 0
            and view.status not in _GONE
        )
        if not landed:
            return Verdict.WAIT, ""
        disc = view.disc_id
        if disc and disc == self.taken_out:
            # The same disc back: never the one asked for. Wait for it to leave
            # again before anything else can count.
            self.left = self.fresh = False
            self.refused.append(disc)
            if self.until_none:
                return Verdict.DONE_REPEAT, disc
            return Verdict.SAME_BACK, disc
        if disc and self.until_none and disc in self.seen:
            self.refused.append(disc)
            return Verdict.DONE_REPEAT, disc
        if self.wanted and disc != self.wanted:
            self.left = self.fresh = False
            self.refused.append(disc)
            return Verdict.WRONG, disc
        return Verdict.NEW, disc
