# SPDX-License-Identifier: GPL-3.0-only
"""What closing the window would stop, and the questions that say so first.

Three questions end in the window closing: Quit, *Restart now?* after an update, and
*Close now?* after an uninstall. Each has to name what is lost, and each has to be true
when it is answered, not only when it was opened: a box can stand open while *rip on
insert* starts a rip behind it, and a *Yes* then ended a rip nobody had mentioned
(TASKS R489, R495; ``docs/architecture.md`` §3.12a). So all three ask through
:meth:`ClosingMixin._ask_before_closing`.

What a close can stop: a rip, the acceptance test, the last disc's repair, the last
disc's cover and copies while they are being made (R496), and its move to the library.
The files are found from the album's own record, by what has not landed yet, so a rip of
FLACs only asks nothing; and the album is the one they are made for, which is not the
newest once another rip has begun (R500).

Under ``CtdbRepairMixin`` (``docs/architecture.md`` §3.6), over ``PromisedRepairMixin``,
which knows the repair.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from typing import Final

from PySide6.QtWidgets import QMessageBox

from platterpus import after_rip_programs, diagnostics
from platterpus.copies_made import COVER, copies_of
from platterpus.ctdb.repair_promise import REPAIR_KEEP_OPEN, REPAIR_LATER
from platterpus.ui import message_boxes
from platterpus.ui.main_window_promised_repair import PromisedRepairMixin
from platterpus.workers import ShutdownDeadline

log = logging.getLogger(__name__)

#: What to do about files that are still being made.
FILES_LATER: Final[str] = (
    "Those files may then be missing, or be as they were before: to have them, wait "
    "until the lines in the log view say they are done."
)
#: What becomes of a test that is stopped (`unfinished_tests`, TASKS R510).
TEST_LATER: Final[str] = (
    "What the test has so far is packed into a file to send at the next start."
)
#: What becomes of a move to a library on another disk: it copies the folder, checks the
#: copy, and only then deletes the first one (`safe_move`, TASKS R517).
MOVE_LATER: Final[str] = (
    "The disc's folder then stays where it is, whole, and you can move it yourself."
)
#: How long a close waits for that copy to stop and remove what it had made. It asks
#: between two pieces of a file, so on a disk that answers it is over at once.
_MOVE_STOP_SECONDS: Final[float] = 2.0
#: And how long for the thread that makes the copies, whose programs were just ended, to
#: remove the files they were writing.
_COPIES_STOP_SECONDS: Final[float] = 2.0


def _listed(parts: Sequence[str]) -> str:
    """``a``, ``a and b``, ``a, b and c``."""
    if len(parts) < 2:
        return "".join(parts)
    return f"{', '.join(parts[:-1])} and {parts[-1]}"


class ClosingMixin(PromisedRepairMixin):
    """What a close would stop, asked and said in one place."""

    def _made_for(self, step: str) -> int:
        """The rip this step's thread works for, which need not be the newest."""
        return self._post_rip_step_rip.get(step, self._rip_generation)

    def _files_being_made(self) -> tuple[str, ...]:
        """The last disc's cover and copies that are still being made, by name.

        Tags are not named: they are written first and take a second or two.
        """
        if not self._post_rip_step_busy("_post_rip_thread"):
            return ()
        generation = self._made_for("_post_rip_thread")
        rip = self._finished_rips.get(generation)
        record = self._post_rip_record(generation)
        if rip is None or record is None:
            return ()
        cover = rip.cover_plan
        wanted = cover is not None and (cover.embed or cover.save_file)
        again = self._cover_again_running  # the person asked for it (R502)
        return (
            *(
                [COVER]
                if (wanted and record.cover_art is None)
                or (again is not None and again[0] == generation)
                else []
            ),
            *copies_of(
                rip.transcode_fmt if record.transcode is None else "",
                rip.extras_plan if record.derived_extras is None else None,
                rip.rip_log,
            ),
        )

    def _closing_would_stop(self, doing: str, *, app_stays: bool = True) -> str:
        """What closing now stops, for each question that leads to it, or "".

        ``doing`` is the question's own word: Quitting, Restarting, Closing.
        ``app_stays`` is False after an uninstall, when "later" is not an answer: the
        app it would be done in is gone (TASKS R497).
        """
        rip = self._rip_thread is not None
        repair = self._last_repair_in_flight()
        files = self._files_being_made()
        moving = self._post_rip_step_busy("_library_move_thread")
        stopped: list[str] = []
        test = self._acceptance_layout is not None
        if rip:
            stopped.append("a rip")
        if test:
            stopped.append("the acceptance test")
        if repair:
            stopped.append(repair)
        if files:
            whose = "its" if repair else "the last disc's"
            stopped.append(f"the making of {whose} {_listed(files)}")
        if moving:
            stopped.append("the move of the last disc's folder to your library")
        if not stopped:
            return ""
        parts = [f"{doing} now stops {_listed(stopped)}."]
        if rip:
            parts.append(
                "The rip is stopped, and its log is finished where it stopped."
            )
        if test and app_stays:
            parts.append(TEST_LATER)
        if repair:
            parts.append(REPAIR_LATER if app_stays else REPAIR_KEEP_OPEN)
        if files:
            parts.append(FILES_LATER)
        if moving:
            parts.append(MOVE_LATER)
        return " ".join(parts)

    def _ask_before_closing(
        self,
        doing: str,
        ask: Callable[[str], QMessageBox.StandardButton],
        *,
        app_stays: bool = True,
    ) -> bool:
        """Ask, and ask again when the answer was to something else. True to close.

        ``ask`` shows the question with what a close would stop, "" for nothing. A
        *Yes* counts only for what the box said: when a close stops something else by
        then, that is asked (TASKS R495, as R490 is for a new rip).
        """
        stops = self._closing_would_stop(doing, app_stays=app_stays)
        while ask(stops) == QMessageBox.StandardButton.Yes:
            asked = stops
            stops = self._closing_would_stop(doing, app_stays=app_stays)
            if stops in ("", asked):
                return True
            log.info("asking again before closing: it stops something else by now")
        return False

    def _confirm_close_mid_work(self, asked_by: str = "File → Quit") -> bool:
        """Ask before a close ends work that is going on. True to close.

        Asked only for closes a person or the desktop makes, never for our own:
        the unattended mode, an update relaunch and the tests close on purpose.
        The round-29 Full acceptance run lost a rip's log footer to a close nobody confirmed
        (the fork's round 30 S25).
        """
        if self._unattended or not self._closing_would_stop("Quitting"):
            return True
        return self._ask_before_closing(
            "Quitting",
            lambda stops: message_boxes.question(
                self,
                "Quit Platterpus?",
                f"{stops} Quit anyway?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
                in_answer_to=asked_by,  # a run's guard records it as declined (R398)
            ),
        )

    def _on_quit_requested(self) -> None:
        """File → Quit: the same question as a close from outside, then close."""
        if self._confirm_close_mid_work():
            self.close()

    def _tell_files_cut_short(self, deadline: ShutdownDeadline) -> None:
        """At the close: say which of the last disc's files were still being made.

        The thread that makes them ends with the process. Nobody was told, and the
        album read as finished (TASKS R496). Asked of the thread itself: an answer on
        its way to a closing window never arrives.
        """
        thread = self._post_rip_thread
        files = self._files_being_made()
        if files and thread is not None and thread.is_alive():
            self._say_cut_short(self._made_for("_post_rip_thread"), files)
        self._end_after_rip_programs(deadline)
        mover = self._library_move_thread
        if mover is not None and mover.is_alive():
            self._library_move_stop.set()
            mover.join(min(_MOVE_STOP_SECONDS, deadline.remaining_ms() / 1000))
            album = self._album_name(self._made_for("_library_move_thread"))
            self._say_at_close(
                "library.move_cut_short",
                f"⚠ Platterpus was closed while it was moving “{album}” to your "
                "library. If the library has it, that copy is whole, and what is left "
                "in the output folder can go. If not, the output folder has all of it, "
                "and you can move it yourself.",
            )

    def _end_after_rip_programs(self, deadline: ShutdownDeadline) -> None:
        """End the programs checking and copying the album; let their files be removed.

        They outlived the window before: ``ffmpeg`` worked on for a minute, and left a
        half-made ``.transcode.tmp`` beside the music (TASKS R522).
        """
        running = after_rip_programs.end_all()
        thread = self._post_rip_thread
        if not running or thread is None or not thread.is_alive():
            return
        thread.join(min(_COPIES_STOP_SECONDS, deadline.remaining_ms() / 1000))
        log.info(
            "closing: ended %d program(s) checking or copying the album; the thread "
            "making the copies %s",
            running,
            "is still at work" if thread.is_alive() else "tidied up",
        )

    def _say_cut_short(self, generation: int, files: tuple[str, ...]) -> None:
        """Say that a close ended the making of these files, and what helps now."""
        steps: list[str] = []
        if any(name != COVER for name in files):
            steps.append("make new ones from the album's FLAC files")
        if COVER in files:  # it is in no FLAC to be made from (TASKS R501)
            steps.append("add the cover with a tag editor, such as MusicBrainz Picard")
        self._say_at_close(
            "copies.cut_short",
            f"⚠ Platterpus was closed while it was making the {_listed(files)} of "
            f"“{self._album_name(generation)}”. They may be missing, or be as they "
            f"were before. What you can do: {_listed(steps)}, or rip the disc again.",
        )

    def _album_name(self, generation: int) -> str:
        """The folder that rip's album is in now, or "" when its record is gone."""
        record = self._post_rip_record(generation)
        if record is None or record.log_file is None:
            return ""
        return record.log_file.parent.name

    def _say_at_close(self, category: str, text: str) -> None:
        """Into the record and the log view, from a window that is closing."""
        diagnostics.record(
            diagnostics.WARNING, category, text, where="ui.main_window_closing"
        )
        self._rip_progress.append_log_line(text)


__all__ = ["FILES_LATER", "MOVE_LATER", "ClosingMixin"]
