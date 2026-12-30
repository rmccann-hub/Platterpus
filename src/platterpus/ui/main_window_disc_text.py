# SPDX-License-Identifier: GPL-3.0-only
"""Reading a disc on a worker thread, and the second look for every track's own text.

A mixin ``ReleasePickerMixin`` builds on (``docs/architecture.md`` §3.6), so its methods
stay reachable as ``window._x``. ``MainWindow._start_disc_info`` starts a SCAN through
:meth:`DiscTextMixin._start_disc_worker`; this file adds the one other read there is.

**Every track's text is read only when it is needed (TASKS R532, issue #738).** A scan
asks cyanrip for one track's block, because on a slow drive each further one costs 15 to
25 seconds (``adapters/disc_look.py``). The disc's header still says how many tracks
carry text. So when MusicBrainz has no release and some of that text was left out,
:meth:`DiscTextMixin._read_all_disc_text_first` reads the disc once more, in full,
before the unknown-album offer is made. It can take minutes.

**It belongs to the scan it follows, and is not a new one.** Until 2026-12-29 it was
started as a scan of its own, which first forgot everything the scan had found. Then a
person who pressed Force stop on it, or whose drive did not finish it, was left with no
offer, no disc ID and no link to submit it, for a disc that had been read; and titles
typed while it ran were wiped. Now:

* what the scan found stays, and what waits only for MusicBrainz's answer (the submit
  link, CTDB) does not wait for the drive;
* **however it ends, the offer is made**: with every title when it was read, and with
  what the header gave when it was stopped, failed or ran out of time
  (:meth:`DiscTextMixin._text_look_ended`). It is a help and never a condition;
* MusicBrainz is not asked again, and no row is written, so typing is kept
  (``TrackTable.fill_keeping_typed`` keeps it when the offer is accepted, too);
* it uses the scan's own worker, thread and Force stop, so everything that waits for
  the drive (Start, a script, the tray poll, closing the window) waits for it as well.

It is asked for at most once a scan, and never while a rip, another read or drive
setup's check has the drive. If the disc that answers is another one, that disc is
scanned from the start.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QThread

from platterpus import drive_media
from platterpus.adapters.disc_look import text_was_left_out
from platterpus.disc_probe_retry import retry_blocker
from platterpus.parsers.cd_info import DiscInfo
from platterpus.still_moving import READING_DISC
from platterpus.ui.main_window_ctdb_cover import CtdbCoverMixin

log = logging.getLogger(__name__)

#: What the panel says in place of "reading disc…" while the second look runs.
READING_TITLES: str = "not in MusicBrainz; reading the disc’s own titles…"


class DiscTextMixin(CtdbCoverMixin):
    """Run a disc read; read every track's text before a no-match offer needs it."""

    #: The scan whose second look is running now; None when none is. Class defaults,
    #: so `MainWindow.__init__` (at its size cap) needs no line for either.
    _text_look_for: int | None = None
    #: The scan whose second look was asked for, whether it could start or not.
    _text_look_asked_for: int | None = None

    # --- One read of the disc -------------------------------------------------

    def _start_disc_worker(
        self, device: str, *, free_first: str = "", every_track: bool = False
    ) -> None:
        """Read ``device`` on a worker thread; its end comes to the window's two slots."""
        from platterpus.workers import start_worker_thread
        from platterpus.workers.disc_info_worker import DiscInfoWorker

        # A read can wedge the drive (a stuck in-container TOC reader), so make
        # Force-stop available for the duration and clear any prior stop flag.
        self._scan_force_stopped = False
        self._rip_controls.set_scan_active(True)
        self._disc_info_worker = DiscInfoWorker(
            self._backend, device, free_first=free_first, every_track=every_track
        )
        self._disc_info_thread = QThread(self)
        self._disc_info_worker.finished.connect(self._on_disc_info_ready)
        self._disc_info_worker.failed.connect(self._on_disc_info_failed)
        self._disc_info_worker.words.connect(self._on_disc_info_words)
        start_worker_thread(
            self._disc_info_worker,
            self._disc_info_thread,
            self._disc_info_worker.run,
            also_quit_on=(self._disc_info_worker.failed,),
        )

    def _on_disc_info_words(self, device: str, words: str) -> None:
        """A disc read that takes long says how it is going (TASKS R532)."""
        if self._disc_info_worker is None or self._is_stale_disc_result(device):
            return  # it has ended since, or is another drive's
        if self._text_look_for is not None:
            if self._current_release_id:
                return  # found by hand meanwhile, and the panel names it
            words = words.replace(READING_DISC, READING_TITLES, 1)
        self._disc_info_panel.set_disc_info_words(words)

    # --- The second look ------------------------------------------------------

    def _read_all_disc_text_first(self) -> bool:
        """Read every track's text before the no-match offer. True: the offer waits,
        for a look started now or already running (see the module docstring)."""
        info = self._disc_facts_now()
        scan = self._disc_retries.request
        device = self._drive_picker.current_device()
        if self._text_look_for == scan:
            return True  # MusicBrainz's answer came twice
        if info is None or not device or not text_was_left_out(info.cd_text):
            return False
        if self._text_look_asked_for == scan or self._rip_controls.is_unknown_mode():
            return False
        self._text_look_asked_for = scan
        if busy := self._why_no_text_look(device, scan):
            log.info("the disc's text for every track is not read: %s", busy)
            return False
        log.info("no MusicBrainz release: reading the disc's own text for every track")
        self._text_look_for = scan
        # What needs only MusicBrainz's answer does not wait for the drive.
        self._mb_found_no_release_for = scan
        self._ask_ctdb_for_album()
        self._disc_info_panel.set_disc_info_words(READING_TITLES)
        self._start_disc_worker(device, every_track=True)
        return True

    def _why_no_text_look(self, device: str, scan: int) -> str:
        """What has the drive now, in words, or "" when the look may start."""
        setup = self._drive_setup_dialog
        if setup is not None and setup.check_holds_drive() == device:
            return "drive setup is checking this drive"
        now = self._disc_retry_conditions(device, scan, drive_media.UNAVAILABLE)
        return retry_blocker(now)

    def _text_look_ended(
        self, device: str, info: DiscInfo | None, message: str = ""
    ) -> bool:
        """A disc read has ended. True when it was the second look, which is ended
        here: ``info`` is what it read, or None with ``message`` when it failed."""
        if self._text_look_for is None:
            return False
        scan, self._text_look_for = self._text_look_for, None
        if scan != self._disc_retries.request:
            return False  # a newer scan has begun, and this is its answer
        first = self._disc_facts_now()
        if info is not None:
            if first is None or _is_another_disc(first, info):
                log.info("another disc answered the second look; scanning that one")
                self._on_drive_changed(device)
                return True
            self._remember_disc_facts(info)
            self._all_disc_text_read_for = scan
        elif self._scan_force_stopped:
            self._scan_force_stopped = False
            log.info("the second look was stopped; the scan's own facts are kept")
        else:
            log.warning("the disc's text for every track was not read: %s", message)
            if "timed out" in message:
                # The reader may still be wedged inside the container: free it.
                self._free_drive_for_scan("auto")
        if first is None or self._current_release_id:
            return True  # no disc on screen, or its release was found by hand
        self._disc_info_panel.set_mb_matches([])
        self._refresh_cover_preview()  # says why there is no cover (R350)
        self._hold_unknown_album_offer()
        return True


def _is_another_disc(first: DiscInfo, second: DiscInfo) -> bool:
    """Whether two reads are of different discs, by disc ID and track count."""
    return (first.musicbrainz_disc_id, first.num_tracks) != (
        second.musicbrainz_disc_id,
        second.num_tracks,
    )
