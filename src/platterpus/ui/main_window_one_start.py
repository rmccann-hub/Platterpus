# SPDX-License-Identifier: GPL-3.0-only
"""One Start at a time, and only of what is still there when it happens.

Start asks questions before it rips: the drive's offset, the last album's repair, an
album that is already in the folder. Each is a box, and while a box is open the app's
timers go on. So between Start and the rip, *rip on insert* could press Start for the
same disc and begin its rip behind the box; a *Yes* to the box then began a second one,
and two rippers read one drive, the first out of reach of Cancel (TASKS R487, found by
review before 0.7.144 was released). The disc could be changed in that time too.

Two rules, whoever presses Start: a Start waiting for an answer refuses another, and
when the last question is answered everything it rests on is looked at once more
(``docs/architecture.md`` §3.12a: at the moment of acting, not of asking).

Under ``RipMixin`` (``docs/architecture.md`` §3.6), so ``_on_rip_requested`` is still
found there.
"""

from __future__ import annotations

import logging
from typing import Final

from platterpus.ui import message_boxes
from platterpus.ui.main_window_shared import MainWindowShared
from platterpus.workers.rip_worker import RipParameters

log = logging.getLogger(__name__)

RIP_IS_RUNNING: Final[str] = "A rip is already running, so this Start did nothing."
DRIVE_CHANGED: Final[str] = (
    "The drive changed while the question was open: it went away, or another one was "
    "selected or took its place. Each drive has its own read offset. Check which "
    "drive is selected, then press Start again."
)
#: No disc ID, or no tracks, after a disc that had them: the tray's flicker and a disc
#: taken out look the same from here, and "changed" was untrue of both (TASKS R494).
DISC_NOT_READ: Final[str] = (
    "The disc is not read at the moment: it was taken out, or the drive is reading it "
    "again. Press Start again once its titles are back on screen."
)
DISC_CHANGED: Final[str] = (
    "The disc was changed while the question was open, so the titles it was about may "
    "not be this disc's. Press Start again once the disc on screen is the right one."
)
#: A stop goes by the drive, and in part by the ripper's name, so it would end this rip.
DRIVE_BEING_FREED: Final[str] = (
    "The drive is still being stopped after the last read, and a rip started now could "
    "be stopped with it. Press Start again in a few seconds."
)
#: Said to a second Start while the first still waits for its answer.
START_IN_HAND: Final[str] = (
    "ⓘ Not started: Start was pressed before, and its question is still open. Answer "
    "that one first."
)


def why_not_start_now(
    *,
    rip_running: bool,
    drive_asked: tuple[str, str],
    drive_now: tuple[str, str],
    disc_asked: tuple[str, int],
    disc_now: tuple[str, int],
    disc_being_read: bool = False,
    drive_being_freed: bool = False,
) -> str:
    """``""`` when a Start that has been answered may go on; otherwise what changed.

    Pure. A disc is its disc ID and its number of tracks: a disc whose ID could not
    be read still has tracks, and an empty tray has neither. A drive is its device
    path and its profile key: another drive can take the path of one that went away,
    and was then ripped at the first one's offset (TASKS R499).
    """
    if rip_running:
        return RIP_IS_RUNNING
    if drive_now != drive_asked:
        return DRIVE_CHANGED
    gone = any(had and not has for had, has in zip(disc_asked, disc_now, strict=True))
    if disc_being_read or gone:
        return DISC_NOT_READ
    if disc_now != disc_asked:
        return DISC_CHANGED
    if drive_being_freed:
        return DRIVE_BEING_FREED
    return ""


class OneStartMixin(MainWindowShared):
    """Start's door: one at a time, looked at again before the rip begins."""

    #: A Start is being answered. A class default, so `MainWindow.__init__` (at its
    #: size cap) needs no line for it.
    _start_in_hand: bool = False
    #: The disc that was on screen when Start was pressed, before any question.
    _disc_at_start: tuple[str, int] = ("", 0)
    #: The drive that was selected then (`DriveMixin._drive_now`).
    _drive_at_start: tuple[str, str] = ("", "")

    def _disc_on_screen(self) -> tuple[str, int]:
        """The disc in the window now: its disc ID and its number of tracks."""
        return (
            getattr(self, "_current_disc_id", "") or "",
            getattr(self, "_current_num_tracks", 0) or 0,
        )

    def _on_rip_requested(self, params: RipParameters) -> None:
        """Start was pressed, by a person, a script or rip on insert."""
        if self._start_in_hand:
            log.info("a second Start came while the first waits for an answer")
            self._rip_progress.append_log_line(START_IN_HAND)
            return
        # Its countdown would press Start behind the first question. When the
        # countdown itself is what pressed, it is over and this does nothing.
        self.cancel_rip_on_insert("you pressed Start rip")
        self._start_in_hand = True
        # Now, before the first question. `params` is given its disc after the offset's
        # question, so a disc changed during that one compared equal to itself, and was
        # ripped under the last one's release (TASKS R493).
        self._disc_at_start = self._disc_on_screen()
        self._drive_at_start = self._drive_now()
        try:
            self._ask_and_start_rip(params)
        finally:
            self._start_in_hand = False

    def _start_still_stands(self) -> bool:
        """After a question: is there still nothing against this rip? Says why not.

        Asked after the last one, and after each about the offset, BEFORE its answer
        is used. A *Yes* saves the listed offset for the selected drive, and it was
        saved for another one that had been selected meanwhile (TASKS R499); and the
        checks below said "Album artist is required" of a disc that had been taken out.
        """
        scan = self._disc_info_thread
        why = why_not_start_now(
            rip_running=self._rip_thread is not None or self._rip_worker is not None,
            drive_asked=self._drive_at_start,
            drive_now=self._drive_now(),
            disc_asked=self._disc_at_start,
            disc_now=self._disc_on_screen(),
            disc_being_read=scan is not None and scan.isRunning(),
            drive_being_freed=self._a_stop_could_reach_a_new_rip(),
        )
        if not why:
            return True
        log.warning("Start was answered, but the rip was not started: %s", why)
        message_boxes.warning(self, "Rip not started", why)
        return False


__all__ = [
    "DISC_CHANGED",
    "DISC_NOT_READ",
    "DRIVE_BEING_FREED",
    "DRIVE_CHANGED",
    "RIP_IS_RUNNING",
    "START_IN_HAND",
    "OneStartMixin",
    "why_not_start_now",
]
