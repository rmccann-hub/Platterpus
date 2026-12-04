"""``swap-disc``: what a disc swap asked for, and when it is over. Pure; no Qt.

**Why** (TASKS R260, the owner's choices of 2026-12-04). Full acceptance became
*every* pre-built test that uses the reference disc, run overnight, and then the
tests that need another disc: the damaged disc, and the Disc census over every
disc the owner has. A script could not change the disc, so each of those was a
run of its own. The owner chose *"Yes, add a swap step (Recommended)"*: a step
that says which disc to put in, waits a long time for the drive to report a new
one, and carries on. Runs stay unattended until a swap.

**The grammar**, read by :func:`parse_swap`::

    swap-disc [minutes] [until-none] <what to put in, in words>

* ``minutes`` (a whole number, first): how long to wait, 1 to
  :data:`MAX_MINUTES`; :data:`DEFAULT_MINUTES` when left out.
* ``until-none``: the census's form. The swap may also END the census instead of
  bringing a disc: the tray closed with no disc in it, a disc this run has already
  read put back, or no new disc within the time. Without it the swap is
  REQUIRED: only a disc other than the one taken out ends it, and running out of
  time is a FAIL.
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
        said = (
            f"NOW: put in {self.words}, and close the tray. The run carries on by "
            f"itself once the drive has read it (it waits up to {self.limit_text()})."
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
    until_none = bool(words) and words[0].lower() == UNTIL_NONE
    if until_none:
        words.pop(0)
    text = " ".join(words).strip()
    if not text:
        return None, (
            "say what to put in: swap-disc [minutes] [until-none] <which disc, in words>"
        )
    return SwapRequest(minutes, until_none, text), ""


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


#: Readings that say no disc is in: the tray is open, empty, or still loading.
_GONE: Final[frozenset[str]] = frozenset(
    {drive_media.OPEN, drive_media.EMPTY, drive_media.NOT_READY}
)


@dataclass
class SwapWatch:
    """Decides, tick by tick, whether the swap is over. Pure state.

    ``taken_out`` is the disc in the drive when the tray opened (``""`` if none
    was identified); ``seen`` every disc this run's swaps have already met, which
    a census will not count twice.
    """

    taken_out: str
    seen: frozenset[str]
    until_none: bool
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
        return Verdict.NEW, disc
