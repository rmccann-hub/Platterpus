# SPDX-License-Identifier: GPL-3.0-only
"""Whether the selected drive has gone, come back, or moved to another name.

The state machine between a look at the drives (``drive_presence.take_look``) and
what the window does about it (``ui/main_window_drive_gone.py``). Pure: it reads
no file, holds no widget and takes its clock from the caller, so every case is
tested without a drive. ``drive_media.MediaWatcher`` is the same shape for the
disc; this one is for the drive around it.

Three rules carry the design:

* **Only a drive that was seen can go.** An absence counts only once this session
  has seen that drive present. A machine where the question cannot be answered
  (no ``/sys``, a test with an invented ``/dev/sr0``) therefore never reports a
  drive gone.
* **A drive must stay gone before anyone is told** (:data:`ABSENCE_CONFIRM_S`).
* **Follow the drive, not the name, and never a lookalike.** A drive that turns
  up under a new name is followed only when its drive-profile key is the lost
  one's, when it is the only such newcomer, and when no drive with that key was
  already at that name while the lost one was still there. The last is for two
  drives of one model, neither giving a serial: the one that stayed is not the
  one that left.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Final

from platterpus.drive_presence import (
    NOT_DETERMINED,
    PRESENT,
    DriveLook,
    KnownDrive,
)

#: How long a drive must stay gone before the window says so. The kernel's own
#: figure: after a link drop it gives a drive 10 s to spin up and answer before
#: it tries again (``ata_eh_reset_timeouts[]`` in ``drivers/ata/libata-eh.c``,
#: *"most drives spin up by 10sec"*, read 2026-12-24), so a shorter wait would
#: warn about drives that are on their way back. What each side costs: too short
#: shows an untrue sentence, too long shows a true one ten seconds late.
ABSENCE_CONFIRM_S: Final[float] = 10.0

#: And at least this many looks, so one look before a long pause (the poll does
#: not run during a rip) and one after it cannot add up to "gone all that time".
ABSENCE_MIN_LOOKS: Final[int] = 3

# What one look told us. Plain strings, as drive_media's events are.
NO_NEWS: Final[str] = "no_news"
LOST: Final[str] = "lost"  # gone long enough to say so; said once
BACK: Final[str] = "back"  # it answers again under its old name
MOVED: Final[str] = "moved"  # the same drive, under another device name
REPLACED: Final[str] = "replaced"  # another drive now has the lost one's name


@dataclass(frozen=True)
class DriveNews:
    """What a look means for the window, and the drive it is about."""

    kind: str
    drive: KnownDrive | None = None
    #: How long the drive had been gone, for the log line.
    gone_s: float = 0.0
    #: Whether it had been gone long enough to be said (:data:`LOST`). A drive
    #: BACK before that usually needs nothing done: no warning went up.
    was_said: bool = False


class DriveWatch:
    """Follows one selected drive through going away and coming back."""

    def __init__(
        self,
        clock: Callable[[], float] = time.monotonic,
        confirm_s: float = ABSENCE_CONFIRM_S,
    ) -> None:
        self._clock: Callable[[], float] = clock
        self._confirm_s: float = confirm_s
        self._known: KnownDrive | None = None
        self._seen: bool = False
        # Where OTHER drives with the same key stood while this one was still
        # there (two drives of one model): none of them is where it went.
        self._twins: frozenset[str] = frozenset()
        self._gone_since: float | None = None
        self._gone_looks: int = 0
        self._lost: bool = False

    @property
    def known(self) -> KnownDrive | None:
        """The drive being watched, or None before one was selected."""
        return self._known

    @property
    def absent(self) -> bool:
        """The last answer was "gone", told or not. Nothing may open the drive."""
        return self._gone_since is not None

    @property
    def lost(self) -> bool:
        """Gone long enough to have been said."""
        return self._lost

    def has_seen(self, device: str) -> bool:
        """Whether this session saw ``device`` present: the ground for "gone"."""
        return self._seen and self._known is not None and self._known.device == device

    def select(
        self, drive: KnownDrive, state: str, listed: Iterable[KnownDrive]
    ) -> None:
        """A drive was chosen (or re-read). ``state`` is its presence right now,
        and ``listed`` every drive on offer beside it.

        Choosing a drive that was here and does not answer now changes nothing: a
        Rescan of a lost drive must not restart the wait, and its key cannot be
        read again from a drive Linux no longer lists.
        """
        if self.has_seen(drive.device) and state != PRESENT:
            return
        self._known = drive
        self._seen = state == PRESENT
        self._twins = _same_key_elsewhere(drive, listed)
        self._clear_absence()

    def observe(self, look: DriveLook) -> DriveNews:
        """Take one look into account. A look at any other drive is no news."""
        known = self._known
        if known is None or look.device != known.device:
            return DriveNews(NO_NEWS)
        if look.presence.state == PRESENT:
            return self._answered(known, look)
        if look.presence.state == NOT_DETERMINED or not self._seen:
            return DriveNews(NO_NEWS)  # neither confirms an absence nor ends one
        now = self._clock()
        if self._gone_since is None:
            self._gone_since = now
            self._gone_looks = 0
        self._gone_looks += 1
        gone_s = now - self._gone_since
        # A drive found under another name is followed at once: its key is
        # evidence of where it is, which no wait would add to.
        moved = self._moved_to(known, look)
        if moved is not None:
            return self._settle_on(moved, MOVED, gone_s)
        if (
            not self._lost
            and gone_s >= self._confirm_s
            and self._gone_looks >= ABSENCE_MIN_LOOKS
        ):
            self._lost = True
            return DriveNews(LOST, known, gone_s, was_said=True)
        return DriveNews(NO_NEWS)

    def _answered(self, known: KnownDrive, look: DriveLook) -> DriveNews:
        """The drive's old name answers. Is it the same drive behind it?"""
        since = self._gone_since
        gone_s = self._clock() - since if since is not None else 0.0
        here = look.at(known.device)
        if (
            self.absent
            and here is not None
            and here.fingerprint
            and here.fingerprint != known.fingerprint
        ):
            # Two drives that dropped together can come back with their names
            # swapped, so look for the lost one before settling on this one.
            moved = self._moved_to(known, look)
            if moved is not None:
                return self._settle_on(moved, MOVED, gone_s)
            return self._settle_on(here, REPLACED, gone_s)
        was_absent, was_said = self.absent, self._lost
        self._seen = True
        if look.drives:  # an empty listing is a listing that failed, not news
            self._twins = _same_key_elsewhere(known, look.drives)
        self._clear_absence()
        if not was_absent:
            return DriveNews(NO_NEWS)
        return DriveNews(BACK, known, gone_s, was_said)

    def _moved_to(self, known: KnownDrive, look: DriveLook) -> KnownDrive | None:
        """The one new node that carries the lost drive's key, or None."""
        if not known.fingerprint:
            return None
        newcomers = _same_key_elsewhere(known, look.drives) - self._twins
        if len(newcomers) != 1:
            return None
        return look.at(next(iter(newcomers)))

    def _settle_on(self, drive: KnownDrive, kind: str, gone_s: float) -> DriveNews:
        """Watch ``drive`` from now on, and say why."""
        was_said = self._lost
        self._known = drive
        self._seen = True
        self._clear_absence()
        return DriveNews(kind, drive, gone_s, was_said)

    def _clear_absence(self) -> None:
        self._gone_since = None
        self._gone_looks = 0
        self._lost = False


def _same_key_elsewhere(
    drive: KnownDrive, listed: Iterable[KnownDrive]
) -> frozenset[str]:
    """The other nodes in ``listed`` whose drive carries ``drive``'s key."""
    return frozenset(
        other.device
        for other in listed
        if other.fingerprint
        and other.fingerprint == drive.fingerprint
        and other.device != drive.device
    )
