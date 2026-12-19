"""The window's half of *Stop this track* (TASKS R49; cyanrip ``.39``'s ``--stop-track-file``).

**What the person gets.** Beside Cancel, a button that stops reading the track
the ripper is on and goes on to the next one, EAC's way of giving up on a track
that will not read (the owner's word of 2026-12-16, *"use the new per-track stop
option"*; the fork's round 46 lap 3 S4, their US-76). Cancel ends the whole rip;
this ends one track's reads. cyanrip then says what it did, and this mixin shows
that sentence as cyanrip wrote it (S5: the read kept; S7: the track not read
whole), with ⓘ, never ⚠: the stop is the person's choice, not a failure and not a
fault of the drive.

**How it reaches the ripper.** The rip worker makes the rip's stop file and hands
it to every pass (``stop_track.py``, ``adapters/stop_track_file_args.py``); after
each pass spawns it says whether the ripper was handed it (``stop_track_ready``).
The button ADDS the current track's number to that file, and cyanrip reads it
within about a second, or when the read it is waiting on returns.

**Never on the GUI thread.** The write is file I/O (CLAUDE.md, *Never block the
GUI thread*), so it runs on a daemon thread and its answer comes back through a
queued signal; the slot only reads two values and starts the thread. The path is
the one the pass's argv carries, absolute, in the system's temporary folder.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QMainWindow

from platterpus import stop_track
from platterpus.ui.accessibility import announce
from platterpus.ui.main_window_shared import MainWindowShared

if TYPE_CHECKING:
    from platterpus.workers.rip_worker import RipWorker

log = logging.getLogger(__name__)

#: How long the status bar keeps the stop's sentence (it stays in the live log).
NOTICE_MS: int = 15000


class StopTrackWriter(QObject):
    """Writes a stop request on a daemon thread and hands the answer back, queued."""

    written = Signal(int, str)  # (track, "" when written, else what went wrong)

    def start(self, path: Path, track: int) -> threading.Thread:
        """Ask for ``track``'s stop in ``path`` on a daemon thread."""

        def work() -> None:
            self.written.emit(track, stop_track.request_stop(path, track))

        thread = threading.Thread(
            target=work, name="platterpus-stop-track", daemon=True
        )
        thread.start()
        return thread


def asked_sentence(track: int) -> str:
    """What the window says once the request is written. Pure."""
    return (
        f"ⓘ Asked cyanrip to stop reading track {track}. It stops within about a "
        "second, or when the read it is waiting on returns, then goes on to the "
        "next track."
    )


def said_sentence(track: int, said: str) -> str:
    """cyanrip's own line saying what the stop did, led by the track. Pure."""
    return f"ⓘ Track {track}, stopped on request: cyanrip says “{said}”"


class StopTrackMixin(MainWindowShared):
    """Stop this track: follows the rip, writes the request, says what happened."""

    # Class defaults, so `MainWindow.__init__` needs no line for them.
    _stop_track_writer_obj: StopTrackWriter | None = None
    #: The newest request's thread, kept so a test can join it.
    _stop_track_thread: threading.Thread | None = None
    #: The stop file the running pass was handed, "" when none.
    _stop_track_path: str = ""
    #: The track the ripper is reading, 0 before it names one.
    _stop_track_current: int = 0
    #: Why the control cannot work on this pass, "" when it can.
    _stop_track_why_not: str = stop_track.NOT_THIS_BUILD
    #: The newest request's answer, ``(track, "" or what went wrong)``, and what
    #: cyanrip said each stop did, by track: read by the `stop-track` script verb.
    _stop_track_written_last: tuple[int, str] | None = None
    _stop_track_said: dict[int, str] | None = None

    def _stop_track_writer(self) -> StopTrackWriter:
        """The writer, made and wired on first use."""
        if self._stop_track_writer_obj is None:
            writer = StopTrackWriter(self)
            writer.written.connect(self._on_stop_track_written)
            self._stop_track_writer_obj = writer
        return self._stop_track_writer_obj

    def _wire_stop_track(self, worker: RipWorker) -> None:
        """Follow ``worker``'s rip for the control. Called as each rip starts."""
        self._stop_track_path = ""
        self._stop_track_current = 0
        self._stop_track_why_not = stop_track.NOT_THIS_BUILD
        self._stop_track_written_last = None
        self._stop_track_said = {}
        worker.stop_track_ready.connect(self._on_stop_track_ready)
        worker.current_track.connect(self._on_stop_track_current)
        worker.track_stopped_on_request.connect(self._on_track_stopped_on_request)

    def _on_stop_track_ready(self, path: str, why_not: str) -> None:
        """A pass spawned, handed the stop file (``path``) or not (``why_not``)."""
        self._stop_track_path = path
        self._stop_track_why_not = (
            "" if path else (why_not or stop_track.NOT_THIS_BUILD)
        )
        self._rip_controls.set_stop_track(
            self._stop_track_current, self._stop_track_why_not
        )

    def _on_stop_track_current(self, number: int) -> None:
        """The ripper named the track it is reading."""
        self._stop_track_current = number
        self._rip_controls.set_stop_track(number, self._stop_track_why_not)

    def _on_stop_track_requested(self) -> None:
        """The button: ask cyanrip to stop reading the current track. Quick.

        Reads the track the button names and the file this pass was handed, and
        starts the write on a daemon thread; nothing here touches the disk.
        """
        track = self._rip_controls.stop_track_number()
        path = self._stop_track_path
        if not track or not path:
            log.info(
                "Stop this track pressed with no track or no stop file; nothing sent"
            )
            return
        self._rip_progress.append_log_line(
            f"[stop this track] asking cyanrip to stop reading track {track}"
        )
        self._stop_track_thread = self._stop_track_writer().start(Path(path), track)

    def _on_stop_track_written(self, track: int, problem: str) -> None:
        """The request was written (``problem`` empty), or could not be."""
        self._stop_track_written_last = (track, problem)
        if problem:
            text = f"⚠ Could not ask cyanrip to stop track {track}: {problem}."
        else:
            text = asked_sentence(track)
        self._say_stop(text)

    def _on_track_stopped_on_request(self, track: int, said: str) -> None:
        """cyanrip said a stop on request ended ``track``'s reads, in ``said``."""
        if self._stop_track_said is None:
            self._stop_track_said = {}
        self._stop_track_said[track] = said
        self._track_table.mark_track_stopped_on_request(track)
        self._say_stop(said_sentence(track, said))

    def _say_stop(self, text: str) -> None:
        """The live log keeps it; the status bar shows it; a screen reader hears it."""
        self._rip_progress.append_log_line(text)
        if isinstance(self, QMainWindow):
            bar = self.statusBar()
            bar.showMessage(text, NOTICE_MS)
            announce(bar, text)
