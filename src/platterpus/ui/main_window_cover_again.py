# SPDX-License-Identifier: GPL-3.0-only
"""Offer a finished rip's missing cover again, and add it (TASKS R427): the window half.

``cover_again.py`` says when it may be offered and in what words, and
``cover_again_job.py`` does it. This decides WHEN each is asked, on the GUI thread:

1. The rip's cover step lands with no answer from the archive. The window then
   waits, half a second at a time, until the rip's own work is over, a move to the
   library and the rip's file to send included: the album must have stopped moving
   before anyone is asked about it.
2. The folder is looked at, off this thread, and the line with its button appears.
3. The button is pressed. The same questions are asked again, here and then on the
   job's own thread. The job runs on the after-rip thread (``_post_rip_thread``), so
   everything that waits for the rip's work waits for this too.
4. It lands. A failure changes nothing: no file, no record, no report. A cover that
   was added is recorded, and what was made or measured from the FLACs is made again
   (``main_window_remake``).

**Closing** (Critical rule 9). The thread is a daemon, so the exit never waits for a
request in flight. It waits, bounded, only for a job already writing in the album
(``CoverAgainJob.writing``), after ending its waits and killing its ``metaflac``;
no half-made file can be left under a track's own name either way (``cover_swap``).
"""

from __future__ import annotations

import logging
import threading
from typing import TYPE_CHECKING, Final

from PySide6.QtCore import QObject, QTimer, Signal

from platterpus import cover_again
from platterpus.adapters.cover_art import CoverArtResult
from platterpus.cover_again_job import CoverAgainJob
from platterpus.ui.main_window_remake import FLAC_WITH_COVER, RemakeMixin

if TYPE_CHECKING:
    from platterpus.workers import ShutdownDeadline

log = logging.getLogger(__name__)

#: How often to ask whether the rip's own work is over; the library move's rate.
_POLL_MS: Final[int] = 500

#: The most a closing window waits for a job that is writing. Its commands are
#: killed first, so what is left is a file copy, or the renames.
_CLOSE_WAIT_S: Final[float] = 2.0


class CoverAgainSignals(QObject):
    """Brings the two threads' answers to the GUI thread, each with its rip."""

    looked = Signal(int, object)  # (generation, look_at_album's tuple[str, …])
    done = Signal(int, object)  # tuple[int, cover_again.Outcome]


class CoverAgainMixin(RemakeMixin):
    """Offer the cover again and land what came of it (see the module docstring)."""

    # Class defaults, so `MainWindow.__init__` (at its size cap) needs no line.
    _cover_again_signals: CoverAgainSignals | None = None
    _cover_again_timer: QTimer | None = None
    #: Whether the last tick already found the rip's work over (`_poll_cover_again`).
    _cover_again_was_settled: bool = False
    #: The look at the folder before the offer, kept so the tests can join it.
    _cover_again_look_thread: threading.Thread | None = None
    #: The job under way and the rip it is for; None when there is none.
    _cover_again_running: tuple[int, CoverAgainJob] | None = None

    # --- before the offer -------------------------------------------------------

    def _watch_for_cover_again(self, generation: int) -> None:
        """A rip's cover step landed: wait for its other work, if it got no answer."""
        if self._cover_again_blocker(generation) not in ("", cover_again.STILL_WORKING):
            return  # every rip that got its cover, or was told there is none
        if self._cover_again_signals is None:
            self._cover_again_signals = CoverAgainSignals(self)
            self._cover_again_signals.looked.connect(self._on_cover_again_looked)
            self._cover_again_signals.done.connect(self._on_cover_again_done)
            self._rip_progress.cover_again.asked.connect(self._on_get_cover_again)
            self._cover_again_timer = QTimer(self)
            self._cover_again_timer.setInterval(_POLL_MS)
            self._cover_again_timer.timeout.connect(self._poll_cover_again)
        self._cover_again_was_settled = False
        if self._cover_again_timer is not None:
            self._cover_again_timer.start()

    def _cover_again_blocker(self, generation: int) -> str:
        """Why this rip's cover is not asked for again now, or ""."""
        record = self._post_rip_record(generation)
        return cover_again.blocker(
            record.cover_art if record is not None else None,
            newest=generation == self._rip_generation,
            # The rip's file to send counts as its work: packing it writes the
            # report once more, and that must not come after the button.
            settled=self._album_folder_settled()
            and self._pending_evidence_bundle is None,
        )

    def _cover_again_album(self) -> cover_again.Album | None:
        """The newest rip as the job needs it, or None when its record falls short."""
        generation = self._rip_generation
        record = self._post_rip_record(generation)
        rip = self._finished_rips.get(generation)
        if record is None or rip is None or rip.cover_plan is None:
            return None
        if record.log_file is None or not isinstance(record.cover_art, CoverArtResult):
            return None
        return cover_again.Album(
            # The record's, not the one frozen at the finish: a move to the library
            # updates it, so this is where the album is now.
            log_file=record.log_file,
            rip_log=rip.rip_log,
            plan=rip.cover_plan,
            first=record.cover_art,
        )

    def _poll_cover_again(self) -> None:
        """Once the rip's work is over, look at its folder off this thread.

        "Over" has to be true at two ticks running. It is asked of threads, and a
        thread is over a moment before the answer it queued is heard: at the first
        tick the album can be in the library while the record still names the folder
        it left. Everything queued by then is delivered before the next one.
        """
        why = self._cover_again_blocker(self._rip_generation)
        settled, before = (
            why != cover_again.STILL_WORKING,
            self._cover_again_was_settled,
        )
        self._cover_again_was_settled = settled
        if not (settled and before):
            return
        if self._cover_again_timer is not None:
            self._cover_again_timer.stop()
        album = self._cover_again_album()
        if why or album is None or self._cover_again_signals is None:
            log.info("the cover is not offered again: %s", why or cover_again.NO_RECORD)
            return
        self._launch_post_rip_daemon(
            compute=lambda _still_current: cover_again.look_at_album(album),
            signal=self._cover_again_signals.looked,
            thread_attr="_cover_again_look_thread",
        )

    def _on_cover_again_looked(self, generation: int, answer: object) -> None:
        """The folder was looked at (GUI thread): offer the cover, or log why not."""
        why = self._cover_again_blocker(generation)
        if not why and isinstance(answer, tuple):
            why = str(answer[0])
        if why:
            log.info("the cover is not offered again: %s", why)
            return
        self._rip_progress.cover_again.show_line(
            cover_again.OFFER, "neutral", button=True
        )

    # --- the button ---------------------------------------------------------------

    def _on_get_cover_again(self) -> None:
        """The person asked for the cover: check again, then start the job."""
        generation = self._rip_generation
        why = self._cover_again_blocker(generation)
        album = self._cover_again_album()
        signals = self._cover_again_signals
        if why or album is None or signals is None:
            wait = why == cover_again.STILL_WORKING  # it may be pressed again after
            self._show_cover_again(
                cover_again.not_added(why or cover_again.NO_RECORD, ask_again=wait)
            )
            return
        job = CoverAgainJob(
            album,
            metaflac=self._metaflac,
            fetcher=self._cover_art_fetcher,
            stop=self._cover_fetch_stop,  # set by `closeEvent` before anything else
        )
        self._cover_again_running = (generation, job)
        self._rip_progress.cover_again.show_line(
            cover_again.WORKING, "neutral", button=False
        )
        self._launch_post_rip_daemon(
            compute=job.run, signal=signals.done, thread_attr="_post_rip_thread"
        )

    # --- the outcome ----------------------------------------------------------------

    def _on_cover_again_done(self, generation: int, outcome: object) -> None:
        """The job is over (GUI thread): land it, unless a closing window has."""
        running = self._cover_again_running
        if running is None or running[0] != generation:
            return
        self._cover_again_running = None
        if isinstance(outcome, cover_again.Outcome):
            self._land_cover_again(generation, outcome, closing=False)

    def _land_cover_again(
        self, generation: int, outcome: cover_again.Outcome, *, closing: bool
    ) -> None:
        """Record what changed against its own album, say it, and make the rest again.

        With nothing changed there is nothing to record, so not even the report is
        written. ``closing`` and a rip the window has moved on from get the record
        and no more: the re-makes belong to the album on screen.
        """
        record = self._post_rip_record(generation)
        if outcome.cover is not None and record is not None:
            if outcome.tracks_changed:
                # BEFORE the record is written: these are sums of files that are
                # gone. The audio's own MD5s stay, since the audio is proved the same.
                record.checksums = None
            self._record_post_rip_result(generation, "cover_art", outcome.cover)
        if closing or generation != self._rip_generation:
            return
        self._show_cover_again(outcome)
        if outcome.tracks_changed:
            self._rerun_after_masters_changed(generation, FLAC_WITH_COVER)

    def _show_cover_again(self, outcome: cover_again.Outcome) -> None:
        """Put the outcome's words on the line, and in the log view."""
        self._rip_progress.cover_again.show_line(
            outcome.text, outcome.level, button=outcome.ask_again
        )
        self._rip_progress.append_log_line(outcome.text)

    # --- closing ----------------------------------------------------------------------

    def _stop_cover_again(self, deadline: ShutdownDeadline) -> None:
        """End it for a closing window, and record what it had done by then."""
        if self._cover_again_timer is not None:
            self._cover_again_timer.stop()
        running = self._cover_again_running
        if running is None:
            return
        self._cover_again_running = None
        generation, job = running
        job.cancel()
        thread = self._post_rip_thread
        if job.writing.is_set() and thread is not None:
            thread.join(min(_CLOSE_WAIT_S, deadline.remaining_ms() / 1000))
            if thread.is_alive():
                log.warning(
                    "closing while a cover is being added to %s; its tracks are whole, "
                    "and a hidden work folder may be left there",
                    job.album.folder,
                )
        if job.outcome is not None:
            self._land_cover_again(generation, job.outcome, closing=True)
