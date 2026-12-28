"""A repair the rip counted on: what a new rip would cost it, and saying it is lost.

A rip that finds CTDB can repair a damaged track, with AccurateRip or CTDB's own check
to prove the result, leaves the track to that repair instead of reading it again
(TASKS R468). The repair is made after the rip, by :mod:`~platterpus.ui.
main_window_ctdb_repair`, so between the two there is a promise, and it can be broken:
the rip can end in a way that nothing follows, the check can crash, the next disc can
be started, the window can be closed. Reviewing 0.7.144 before its release found each
of those silent (TASKS R476, R477): the report said the track waited for a repair, and
the damaged read was what the album kept.

So this mixin does two things. **It asks before a new rip costs the last album its
repair**, where somebody is there to answer; rip on insert waits instead. And **where
the chance goes, it says so once**: in the log view with the track, the album and what
to do, and in the diagnostics. The words are ``ctdb/repair_promise.py``'s and
``ctdb/repair_wording.py``'s; whether a track was left to a repair is the rip's own
record of why it was not read again (``retried_tracks``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtWidgets import QMessageBox

from platterpus import diagnostics
from platterpus.ctdb.repair_promise import (
    NO_CTDB_ANSWER,
    NO_CTDB_CHECK,
    REPAIR_ENDED_SINCE,
    WAITING_FOR_REPAIR,
    given_up_text,
    never_repaired_text,
    tracks_left_to_the_repair,
    unfinished_question,
)
from platterpus.ctdb.repair_wording import NEWER_RIP
from platterpus.ui import message_boxes
from platterpus.ui.main_window_remake import RemakeMixin

if TYPE_CHECKING:
    from platterpus.ctdb.verify import CtdbVerifyResult


class PromisedRepairMixin(RemakeMixin):
    """The window's half of a repair the rip counted on (TASKS R476, R477)."""

    def _album_left_behind(self, generation: int) -> str:
        """The album's folder name, once the window shows a newer rip; else ""."""
        record = self._post_rip_record(generation)
        if record is None or record.log_file is None:
            return ""
        return "" if generation == self._rip_generation else record.log_file.parent.name

    def _tracks_waiting_for_a_repair(self, generation: int) -> tuple[int, ...]:
        """The tracks a rip left to a repair that nobody has yet asked CTDB for."""
        record = self._post_rip_record(generation)
        if (
            record is None
            or record.repair_given_up
            or record.ctdb is not None  # it has answered, and what follows is said
            or self._ctdb_repair_generation == generation  # it is being made
        ):
            return ()
        return tracks_left_to_the_repair(record.retried_tracks)

    def _last_repair_in_flight(self) -> str:
        """The last disc's repair, in words, while a close would stop it; else ""."""
        waiting = self._tracks_waiting_for_a_repair(self._rip_generation)
        if self._ctdb_repair_running() or (
            waiting and self._post_rip_step_busy("_ctdb_thread")
        ):
            return "the last disc's repair"
        return ""

    def _a_new_rip_would_cost(self) -> tuple[bool, tuple[int, ...]] | None:
        """What a rip started now takes from the last album, or None for nothing.

        ``(running, tracks)``: a repair being made, whose copies would not be made
        again from it; or the tracks left to a repair that would never be made. None
        once CTDB's check has ended without an answer: there is nothing to wait for.
        """
        generation = self._rip_generation
        if self._ctdb_repair_generation == generation:
            return (True, ()) if self._copies_beside(generation) else None
        waiting = self._tracks_waiting_for_a_repair(generation)
        if waiting and self._post_rip_step_busy("_ctdb_thread"):
            return False, waiting
        return None

    def _a_new_rip_may_start(self) -> bool:
        """Ask before a new rip costs the last album its repair. True to go on.

        The next disc goes in as soon as the last one is out, which is before the
        check after the rip has finished, or even begun. Not asked of a scripted run,
        however it was started (TASKS R488), or of a window nobody can see: it goes
        on, and what was lost is said. Rip on insert waits instead
        (``main_window_rip_on_insert``).

        The check goes on while the box is open, so a *Yes* counts only for what was
        asked: when a rip costs something else by then, that is asked (TASKS R490).
        """
        # Three ways for nobody to be there. The last two are not in `_no_one_to_ask`,
        # which also answers a check of cyanrip that a person asked for.
        if self._no_one_to_ask() or self._unattended or self._test_run_going():
            return True
        cost = self._a_new_rip_would_cost()
        record = self._post_rip_record(self._rip_generation)
        folder = record.log_file.parent.name if record and record.log_file else ""
        while cost is not None:
            running, waiting = asked = cost
            answer = message_boxes.question(
                self,
                "The last disc is not finished",
                unfinished_question(waiting, folder, running=running),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            cost = self._a_new_rip_would_cost()
            if answer != QMessageBox.StandardButton.Yes:
                self._rip_progress.append_log_line(
                    WAITING_FOR_REPAIR if cost is not None else REPAIR_ENDED_SINCE
                )
                return False
            if cost == asked:
                break
        return True

    def _give_up_on_repair(self, generation: int, why: str) -> None:
        """Say that a repair this rip counted on will not be asked for, once.

        ``why`` is one of ``repair_promise``'s reasons, or ``NEWER_RIP``. Called where
        the chance goes: a finish that starts no CTDB check, a check that crashed, a
        newer rip's Start, and the window closing.
        """
        waiting = self._tracks_waiting_for_a_repair(generation)
        record = self._post_rip_record(generation)
        if record is None or not waiting:
            return
        record.repair_given_up = True
        album = record.log_file.parent.name if record.log_file is not None else ""
        text = given_up_text(record.retried_tracks, why, album=album)
        if text is None:
            return
        diagnostics.record(
            diagnostics.WARNING,
            "ctdb_repair.not_made_after_all",
            text,
            where="ui.main_window_promised_repair",
        )
        self._rip_progress.append_log_line(text)

    def _give_up_without_a_check(self) -> None:
        """At a rip's finish: no CTDB check was started, so no repair can follow."""
        record = self._post_rip_record(self._rip_generation)
        if record is not None and "ctdb" not in record.launched:
            self._give_up_on_repair(self._rip_generation, NO_CTDB_CHECK)

    def _give_up_without_an_answer(self) -> None:
        """CTDB's check is over. A check that crashed leaves no result behind."""
        self._give_up_on_repair(self._rip_generation, NO_CTDB_ANSWER)

    def _give_up_for_a_newer_rip(self) -> None:
        """At the next rip's Start, before the record of this one is written out."""
        self._give_up_on_repair(self._rip_generation, NEWER_RIP)

    # --- one that was asked for and not made -----------------------------------------

    def _never_repaired_text(
        self, generation: int, result: CtdbVerifyResult
    ) -> str | None:
        """What to say of a repair the rip counted on and did not get, or None.

        None too when it was said already, as the album was left behind.
        """
        record = self._post_rip_record(generation)
        if record is None or record.repair_given_up:
            return None
        return never_repaired_text(
            record.retried_tracks, result, album=self._album_left_behind(generation)
        )

    def _diagnose_never_repaired(
        self, generation: int, result: CtdbVerifyResult
    ) -> None:
        """Put the same in the diagnostics, before the report is written."""
        text = self._never_repaired_text(generation, result)
        if text is not None:
            diagnostics.record(
                diagnostics.WARNING,
                "ctdb_repair.not_made_after_all",
                text,
                where="ui.main_window_promised_repair",
            )
