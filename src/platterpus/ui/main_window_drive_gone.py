# SPDX-License-Identifier: GPL-3.0-only
"""The window notices that its drive has gone, says so, and takes it back.

A mixin ``MainWindow`` inherits (``docs/architecture.md`` §3.6), so its methods
stay reachable as ``window._x`` while this one concern lives in its own file.

**Why it exists** (TASKS R418). A drive that dropped off its cable or its SATA
link stayed on screen as if nothing had happened. The tray poll that could not
open it answered ``unavailable``, which the media watcher rightly reads as no
news about the DISC, and nothing else looked at the list of drives again.

**What happens now.** A tray poll that cannot read the drive asks a second
question on a thread: does Linux still list this drive (``drive_presence``)?
``drive_watch`` turns the answers into one of five pieces of news, and this file
does the visible part of each:

* gone for ten seconds: the **Drive** row and the drive's entry in the list say
  it is not answering, once, and the disc on screen is kept;
* back under its old name: the warning goes, and the disc is read again. The
  same disc keeps the chosen release and the user's edits
  (``main_window_disc_return``);
* back under another name: the window selects it there, the same way;
* another drive under the old name: the window treats it as the drive change it is.

**A busy drive has not gone.** The question is asked of the kernel's own list,
never by opening the drive, so a drive a rip or another program holds is still
there and nothing is said.

**Threads.** The look runs on a daemon thread (it lists every drive) and lands
through a queued signal, as the eject and the post-rip checks do. A drive known
to be away is never opened by the tray poll either.
"""

from __future__ import annotations

import logging
import threading

from platterpus import drive_presence, drive_watch
from platterpus.drive_presence import DriveLook, KnownDrive
from platterpus.ui.accessibility import announce
from platterpus.ui.main_window_shared import MainWindowShared

log = logging.getLogger(__name__)


def drive_not_answering_text(drive: KnownDrive) -> str:
    """The Drive row while the drive is away. Pure, so its words are testable."""
    return (
        f"⚠ {drive.label} is not answering: Linux has lost contact with it. "
        "Check its power and its data cable. Platterpus keeps looking, and uses "
        "it again when it comes back."
    )


class DriveGoneMixin(MainWindowShared):
    """Watch the selected drive itself, as the media poll watches its disc."""

    def _watch_selected_drive(self, device: str) -> None:
        """A drive was chosen, or the disc in it asked for again.

        Its profile key is read NOW, while it is there to be read: a drive that
        has gone can no longer say who it was. These are the same small sysfs
        reads the drive-profile line makes at this moment
        (``DriveMixin._refresh_drive_profile_display``), not a use of the drive.
        """
        try:
            listed = [
                drive_presence.identify(drive)
                for drive in self._drive_picker.all_drives()
            ]
            chosen = next(
                (drive for drive in listed if drive.device == device),
                KnownDrive(device, "", ""),
            )
            state = self._drive_presence_probe(device).state
            self._drive_watch.select(chosen, state, listed)
            self._show_whether_drive_answers()
        except Exception:  # noqa: BLE001 — watching a drive must never stop its use
            log.exception("could not start watching %s", device)

    def _look_for_drive(self) -> None:
        """Ask, on a thread, whether the watched drive is still there.

        One look at a time: the poll asks again every 2.5 s, and a look that is
        still running has not failed.
        """
        known = self._drive_watch.known
        running = self._drive_look_thread
        if known is None or (running is not None and running.is_alive()):
            return
        list_drives, probe = self._backend.list_drives, self._drive_presence_probe

        def look() -> None:  # on its own thread: no widget, only the queued signal
            answer = drive_presence.take_look(known.device, list_drives, probe)
            try:
                self.drive_looked.emit(answer)
            except RuntimeError:  # the window was destroyed while this looked
                log.debug("the window closed before a look for %s landed", known.device)

        self._drive_look_thread = threading.Thread(
            target=look, name="platterpus-drive-look", daemon=True
        )
        self._drive_look_thread.start()

    def _drive_look_must_wait(self) -> bool:
        """Whether something of ours is using the drive at this moment.

        Asked when the look LANDS, not only when it was started: following a
        drive starts a disc read, and a rip or a scripted command may have begun
        in between. Nothing is lost by waiting, since the next poll asks again.
        """
        scan = self._disc_info_thread
        console = getattr(self, "_script_console", None)
        runner = console.runner if console is not None else None
        return (
            self._rip_thread is not None
            or (scan is not None and scan.isRunning())
            or self._drive_being_freed()
            or (runner is not None and runner.cyanrip_in_flight)
        )

    def _on_drive_looked(self, look: object) -> None:
        """A look landed (queued, GUI thread): say or do what it means."""
        try:
            if not isinstance(look, DriveLook) or self._drive_look_must_wait():
                return
            news = self._drive_watch.observe(look)
            drive = news.drive
            if drive is None:
                return
            if (
                news.kind == drive_watch.BACK
                and not news.was_said
                and self._drive_picker.current_device() == drive.device
            ):
                # A blip nobody was told about, on the drive still selected (a
                # Refresh in between can have emptied the list): nothing changed.
                log.debug("%s was away for %.0f s", drive.label, news.gone_s)
                return
            if news.kind == drive_watch.LOST:
                log.warning(
                    "the drive %s has been gone for %.0f s (%s): saying so, and "
                    "looking for it every few seconds",
                    drive.label,
                    news.gone_s,
                    look.presence.reason,
                )
                self._show_whether_drive_answers()
                announce(self._drive_picker, drive_not_answering_text(drive))
            else:
                log.info(
                    "the drive %s after %.0f s away: %s",
                    drive.label,
                    news.gone_s,
                    news.kind,
                )
                self._use_drive_again(look, news)
        except Exception:  # noqa: BLE001 — a background look must never crash the UI
            log.exception("could not act on a look for the drive; the next one will")

    def _show_whether_drive_answers(self) -> None:
        """Put the warning on the Drive row and the list entry, or take it off.

        Taking it off the row is not done here: every path that ends an absence
        writes the row itself, with the drive that is there now.
        """
        watch = self._drive_watch
        lost = watch.known if watch.lost else None
        self._drive_picker.mark_not_answering(lost.device if lost else None)
        if lost is not None:
            self._disc_info_panel.set_drive_line(drive_not_answering_text(lost))

    def _use_drive_again(self, look: DriveLook, news: drive_watch.DriveNews) -> None:
        """Select the drive that answered and read its disc.

        The disc on screen is parked first when the SAME drive came back, so the
        read decides by disc ID whether the chosen release and the edits still
        belong. An already parked disc (it left the drive before the drive went)
        is kept: the empty view on screen now would only overwrite it.
        """
        drive = news.drive
        if drive is None:
            return
        same_drive = news.kind != drive_watch.REPLACED
        if same_drive and self._current_disc_id:
            self._park_disc()
        parked = self._parked_disc if same_drive else None
        selected_before = self._drive_picker.current_device()
        self._drive_picker.populate(list(look.listed), prefer=drive.device)
        # `populate` announces a drive change only when the device path changed;
        # a drive back under its own name needs the same handling.
        if selected_before == drive.device:
            self._on_drive_changed(drive.device)
        # A drive change drops the parked disc on purpose (the user asked again).
        # Here nobody asked, so it is handed back for the read that just started.
        self._parked_disc = parked
