# SPDX-License-Identifier: GPL-3.0-only
"""The window notices a disc going in or coming out, without waiting for the drive.

A mixin ``MainWindow`` inherits (``docs/architecture.md`` §3.6). It was part of
``main_window_drive.py`` until 2026-12-27 (TASKS R428), when the question to the
drive moved off the window's thread: the question and its answer are now two
moments, and this file holds both halves side by side.

**The two halves.**

* :meth:`TrayPollMixin._poll_disc_media` runs every 2.5 s on the window's thread.
  It decides whether the drive may be asked at all, and hands the question to
  ``tray_reading.TrayReader``, which asks on a daemon thread.
* :meth:`TrayPollMixin._on_tray_state` runs when the answer has landed, back on
  the window's thread. **It checks everything again**, because a rip, a disc read,
  a drive change or a force-stop may have started while the drive was thinking.
  An answer that no longer fits is dropped: the next poll asks again.

**While a question is out** the drive is not opened a second time. The next poll
asks Linux's own list whether the drive is still there (``DriveGoneMixin``),
which opens nothing, so a drive that never answers is still found to be gone.
"""

from __future__ import annotations

import logging

from platterpus import drive_media
from platterpus.tray_reading import TrayReading
from platterpus.ui.main_window_shared import MainWindowShared

log = logging.getLogger(__name__)


class TrayPollMixin(MainWindowShared):
    """Watch the selected drive's tray, and act on a disc arriving or leaving."""

    def _tray_answer_may_be_used(self) -> bool:
        """Whether the drive is ours to ask about, and nothing else is using it.

        Asked before the question and again when its answer lands. A rip holds
        the drive (``_rip_thread``); a disc read is already doing what an
        insertion would start (``_disc_info_thread``); and while the drive is
        being freed nothing of ours may hold it open (review B9).
        """
        if getattr(self, "_rip_thread", None) is not None:
            return False
        scan = getattr(self, "_disc_info_thread", None)
        if scan is not None and scan.isRunning():
            return False
        return not self._drive_being_freed()

    def _poll_disc_media(self) -> None:
        """Ask the drive whether a disc is in (media-poll timer slot).

        Fixes the "cancel the rip, put a new CD in, nothing happens" gap: cancel
        force-stops AND ejects the drive, and there was no media-change detection,
        so the new disc stayed invisible until a manual Rescan. Best-effort
        throughout: a background poll must never disrupt the UI.
        """
        try:
            if not self._tray_answer_may_be_used():
                return
            if self._drive_watch.absent:
                # Linux has dropped the drive: look for it, and do not open it.
                # Before the device check, because a Refresh while it is away can
                # leave the list empty and the drive is still waited for (R418).
                self._look_for_drive()
                return
            device = self._drive_picker.current_device()
            if not device:
                return
            if self._tray_reader.is_out(device):
                # Still thinking since an earlier poll, so the open or the ioctl
                # is waiting inside Linux. Never a second open on top of it.
                self._look_for_drive()
                return
            # What the watcher knew when the question went out. A read that
            # succeeds meanwhile teaches it something better than this answer.
            known = self._media_watcher.generation
            self._tray_reader.ask(
                device,
                self._disc_status_probe,
                lambda status: self._on_tray_state(device, status, known),
            )
        except Exception:  # noqa: BLE001 — a background poll must never crash the UI
            log.exception("disc-media poll failed; skipping this tick")

    def _on_tray_read(self, reading: object) -> None:
        """An answer arrived from its thread (queued): give it to who asked."""
        if isinstance(reading, TrayReading):
            self._tray_reader.land(reading)

    def _on_tray_state(self, device: str, status: str, known: int) -> None:
        """The drive answered the poll: act on it, if it still means anything.

        Only when the pure MediaWatcher sees a real empty→disc transition does
        this kick the SAME rescan path as the Rescan button. An empty tray is a
        removal only once it has lasted (`drive_media.REMOVAL_CONFIRM_S`); shorter,
        and the disc is re-read instead (`drive_media.RETURNED`).
        """
        if (
            not self._tray_answer_may_be_used()
            or self._drive_watch.absent
            or self._drive_picker.current_device() != device
            or self._media_watcher.generation != known
        ):
            log.debug("tray state of %s (%s) came too late to use", device, status)
            return
        if status == drive_media.UNAVAILABLE:
            # No news about the disc, below. Whether the DRIVE is still there
            # is another question, asked on a thread (R418).
            self._look_for_drive()
        previous = self._media_watcher.last_status
        event = self._media_watcher.observe_event(status)
        # The raw stream, on change only: when an insertion went missing on
        # the rig (2026-09-28) nothing said what the drive had reported. DEBUG
        # so a flickering drive cannot flood the log; the event lines carry
        # the part that matters at INFO.
        if status != previous:
            log.debug("media status of %s: %s -> %s", device, previous, status)
        bridged = self._media_watcher.bridge_note()
        if event == drive_media.INSERTED:
            log.info(
                "disc inserted in %s (drive reports %s%s) — auto-rescanning",
                device,
                status,
                bridged,
            )
            # Whatever the view holds belongs to an earlier disc. A removal
            # normally cleared it, but not always: the poll is skipped while
            # a scan runs, so a disc ejected DURING a scan that then fails
            # leaves "open" as the first reading afterwards — a baseline, not
            # a removal — and the next disc fires INSERTED with the old one
            # still on screen. (A scan that READ the disc tells the watcher,
            # so an eject after it is a removal: `note_disc_present`.)
            # (The other route, disc → unknown → empty → disc, now fires
            # REMOVED first: unknown readings are bridged since 2026-09-28.)
            self._reset_disc_view()
            # Say the disc is being read: the reset left only dashes, which is
            # what an app that saw nothing looks like (Rescan does the same).
            self._disc_info_panel.set_disc_info_loading()
            self._start_disc_info(device)
            # Rip on insert remembers this read; it starts nothing unless the
            # setting is on and MusicBrainz matches the disc (R214).
            self._arm_rip_on_insert(device)
        elif event == drive_media.RETURNED:
            # Empty for less than the removal bound, then a disc: kept, and
            # re-read to learn whether it is the same disc (disc_return).
            self._on_disc_returned(device, status, self._media_watcher.last_gap_seconds)
        elif event == drive_media.REMOVED:
            # The disc left the drive (an eject or a physical removal). Clear
            # the now-stale disc-identity view so the app doesn't look like it
            # still has the old disc loaded (the results pane keeps the last
            # rip's outcome — this only clears "what's in the drive now").
            # The drive's own word is logged: whether the rig's removals were
            # real ejects or a drive saying "tray open" with the disc still in
            # is not settled, and this line is what would settle it.
            log.info(
                "disc removed from %s (drive reports %s%s) — clearing the disc view",
                device,
                status,
                bridged,
            )
            # The removal ends the read a pending retry was for. Left armed,
            # its timer replaced the no-disc line with an error about the
            # disc that had left (code review, 2026-09-28). The next disc is
            # read by the insertion, with a fresh budget.
            if self._disc_retries.pending is not None:
                log.info(
                    "pending automatic re-read of %s dropped: the disc left",
                    device,
                )
            # Kept, so the same disc put back keeps its release and edits. Before the
            # new request: part of what is kept is known by the scan that is over.
            self._park_disc()
            self._begin_disc_request()
            # Their questions are about the disc that left.
            self._close_superseded_picker()
            self._close_superseded_unknown_offer()
            self._reset_disc_view()
            self._disc_info_panel.set_no_disc()
