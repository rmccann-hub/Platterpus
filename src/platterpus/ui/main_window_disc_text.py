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
  (:meth:`DiscTextMixin._text_look_ended`). It is a help and never a condition. A look
  that failed is followed by a short read, like the scan's own, because the tray is not
  watched while the drive is read: the disc may have been changed, and was then ripped
  under the last one's titles. Only a disc that cannot be read at all is not offered;
* MusicBrainz is not asked again, and no row is written, so typing is kept
  (``TrackTable.fill_keeping_typed`` keeps it when the offer is accepted, too);
* it uses the scan's own worker, thread and Force stop, so everything that waits for
  the drive (Start, a script, the tray poll, closing the window) waits for it as well,
  and is told when it is over (:meth:`DiscTextMixin._hand_the_drive_back`);
* it is stopped, as Force stop would, once a release found by hand has answered the disc.

It is asked for at most once a scan, and never while a rip, another read or drive
setup's check has the drive. If the disc that answers is another one, that disc is
scanned from the start.
"""

from __future__ import annotations

import logging

from PySide6.QtCore import QThread, QTimer
from PySide6.QtWidgets import QMainWindow, QWidget

from platterpus import drive_media
from platterpus.adapters.disc_look import text_was_left_out
from platterpus.disc_probe_retry import retry_blocker
from platterpus.parsers.cd_info import DiscInfo
from platterpus.still_moving import READING_DISC
from platterpus.ui.main_window_ctdb_cover import CtdbCoverMixin

log = logging.getLogger(__name__)

#: What the panel says in place of "reading disc…" while the second look runs.
READING_TITLES: str = "not in MusicBrainz; reading the disc’s own titles…"
#: And while the disc is read the short way after a second look that failed.
CHECKING_DISC: str = (
    "not in MusicBrainz; the disc’s own titles could not be read; checking the disc…"
)
#: The titles were read after the unknown album was accepted, and it did not offer them.
TITLES_READ_LATER: str = (
    "ⓘ This disc names its own tracks. Rip → Rip as unknown album… fills them in."
)
#: How often a drive that is being freed is asked about, before it is handed on.
DRIVE_FREED_POLL_MS: int = 500


class DiscTextMixin(CtdbCoverMixin):
    """Run a disc read; read every track's text before a no-match offer needs it."""

    #: The scan whose second look is running now; None when none is. Class defaults,
    #: so `MainWindow.__init__` (at its size cap) needs no line for either.
    _text_look_for: int | None = None
    #: The scan whose second look was asked for, whether it could start or not.
    _text_look_asked_for: int | None = None
    #: The look failed, and what runs now is the short read that checks the disc.
    _text_look_checks_disc: bool = False
    #: The window is closing: no disc read starts, and none's end opens anything.
    _window_is_closing: bool = False

    # --- One read of the disc -------------------------------------------------

    def _start_disc_worker(
        self, device: str, *, free_first: str = "", every_track: bool = False
    ) -> None:
        """Read ``device`` on a worker thread; its end comes to the window's two slots."""
        from platterpus.workers import start_worker_thread
        from platterpus.workers.disc_info_worker import DiscInfoWorker

        if self._window_is_closing:
            log.info("no disc read of %s starts: the window is closing", device)
            return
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
            now = CHECKING_DISC if self._text_look_checks_disc else READING_TITLES
            words = words.replace(READING_DISC, now, 1)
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

    def _titles_are_being_read(self) -> bool:
        """Whether the look for every track's title is running now."""
        return (
            self._text_look_for == self._disc_retries.request
            and not self._text_look_checks_disc
        )

    def _stop_text_look(self, why: str) -> None:
        """End a look whose answer is not needed any more, the way Force stop does."""
        if self._text_look_for is None or self._scan_force_stopped:
            return
        log.info("the second look is stopped: %s", why)
        self._scan_force_stopped = True
        self._free_drive_for_scan(why)

    def _text_look_ended(
        self, device: str, info: DiscInfo | None, message: str = ""
    ) -> bool:
        """A disc read has ended. True when it was the second look, which is ended
        here: ``info`` is what it read, or None with ``message`` when it failed."""
        if self._text_look_for is None:
            return False
        scan, self._text_look_for = self._text_look_for, None
        checking, self._text_look_checks_disc = self._text_look_checks_disc, False
        if scan != self._disc_retries.request:
            return False  # a newer scan has begun, and this is its answer
        first = self._disc_facts_now()
        if info is not None:
            if first is None or _is_another_disc(first, info):
                log.info("another disc answered the second look; scanning that one")
                self._on_drive_changed(device)
                return True
            if not checking:
                self._remember_disc_facts(info)
                self._all_disc_text_read_for = scan
        elif self._scan_force_stopped:
            self._scan_force_stopped = False
            log.info("the second look was stopped; the scan's own facts are kept")
        elif checking:
            log.warning("the disc cannot be read any more: %s", message)
            self._mb_found_no_release_for = None  # MusicBrainz is asked again
            return False  # an ordinary scan that failed: shown, and tried again
        else:
            log.warning("the disc's text for every track was not read: %s", message)
            if first is not None:
                self._check_it_is_the_same_disc(device, scan, "timed out" in message)
                return True
        if first is None:
            return True  # no disc on screen
        self._hand_the_drive_back(device, first.num_tracks)
        if self._current_release_id:  # found by hand meanwhile
            self._maybe_start_rip_on_insert()
            return True
        self._disc_info_panel.set_mb_matches([])
        self._refresh_cover_preview()  # says why there is no cover (R350)
        self._add_titles_to_an_accepted_offer(scan)
        self._hold_unknown_album_offer()
        return True

    def _check_it_is_the_same_disc(self, device: str, scan: int, wedged: bool) -> None:
        """The look failed: read the disc the short way before its titles are offered.

        ``wedged``: it ran out of time, so its reader may still hold the drive inside
        the container. The new read's thread frees the drive before it reads.
        """
        self._text_look_for, self._text_look_checks_disc = scan, True
        self._disc_info_panel.set_disc_info_words(CHECKING_DISC)
        free = wedged and not self._drive_free_refusal(device)
        self._start_disc_worker(device, free_first=device if free else "")

    def _hand_the_drive_back(self, device: str, num_tracks: int) -> None:
        """Tell what waited for the drive that the second look is over.

        The scan it follows told them too, but a Set up drive opened since then says its
        check starts by itself when this read ends, and it never did. Not while the
        drive is being freed: that ends any reader it finds, the check's included.
        """
        if self._window_is_closing or self._drive_picker.current_device() != device:
            return
        if self._drive_being_freed():
            if isinstance(self, QWidget):
                QTimer.singleShot(
                    DRIVE_FREED_POLL_MS,
                    self,
                    lambda: self._hand_the_drive_back(device, num_tracks),
                )
            return
        if self._current_num_tracks != num_tracks or self._disc_info_thread is not None:
            return  # taken out, or being read again, which tells them itself
        self._tell_drive_setup_disc_ready(device, num_tracks)
        self._maybe_start_drive_review(device, num_tracks)

    def _add_titles_to_an_accepted_offer(self, scan: int) -> None:
        """*Rip as unknown album…* was accepted from the menu before every title was in.

        Accepted with the disc's text: the rest of it goes into the cells nobody typed
        in. Accepted without being offered any (its first track had none): say so.
        """
        if self._all_disc_text_read_for != scan:
            return
        if not self._rip_controls.is_unknown_mode():
            return
        offer = self._cd_text_offer()
        if offer is None or self._cd_text_declined_for == scan:
            return
        if self._cd_text_applied_for == scan:
            self._apply_cd_text_offer(offer)
        elif isinstance(self, QMainWindow):
            log.info("the disc's titles were read after the offer was accepted")
            self.statusBar().showMessage(TITLES_READ_LATER)


def _is_another_disc(first: DiscInfo, second: DiscInfo) -> bool:
    """Whether two reads are of different discs, by disc ID and track count."""
    return (first.musicbrainz_disc_id, first.num_tracks) != (
        second.musicbrainz_disc_id,
        second.num_tracks,
    )
