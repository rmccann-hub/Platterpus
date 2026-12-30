# SPDX-License-Identifier: GPL-3.0-only
"""Rip on insert: start the rip by itself when a disc MusicBrainz knows goes in (R214).

A mixin ``MainWindow`` inherits (``docs/architecture.md`` §3.6), so its methods
stay reachable as ``window._x`` while this one concern lives in its own file.

**What it does** (fre:ac, Sound Juicer and dBpoweramp's Batch Ripper parity;
``docs/eac-parity.md`` Part H, item 25). With Settings → *When a disc goes in*
ticked (``Config.rip_on_insert``, OFF by default), a disc put in the drive while
the app is open is read and looked up as always, and once MusicBrainz's release
is on screen the window shows a line, ``ⓘ Rip on insert: starting the rip of
<album> in 10 s``, with a **Cancel automatic rip** button. When the count reaches
zero the rip starts exactly as Start rip would start it, with the same settings.

**When it never starts, each checked when the countdown begins, on every tick,
and again at zero** (:func:`auto_start_refusal`; the precondition is checked
where the rip HAPPENS, not only where it was scheduled):

* the setting is off;
* the disc did not go in while the app watched (the disc that was in at start-up,
  a Rescan or a drive change is never ripped by itself), or a newer disc read
  replaced the one that went in;
* MusicBrainz did not match the disc: an unknown disc, a lookup that failed, or
  no release chosen yet (a disc with several matches starts only once the person
  picks one in the picker, which is then the chosen rip);
* a rip is running, or a test run (an acceptance session or a test script);
* Start rip itself is not available (it says why in its own tooltip).

While the last album's CTDB repair is still to be made the count stands still, and
the line says so: starting would cost that album its repair.

**Where the signal comes from, and why no new poll.** The insertion is the media
watcher's ``INSERTED`` event (``TrayPollMixin._poll_disc_media``); the disc read and
the MusicBrainz lookup that follow already run on worker threads, and their
results arrive by queued signals. No poll and no thread here: the countdown is a
GUI-thread ``QTimer`` that only counts, and ``closeEvent`` cancels it. The media
poll's status read stays on the GUI timer on purpose: it must see that no
drive-freeing kill is out before it opens the drive (B9 in
``docs/dependency-contracts.md``), which a worker opening it later could miss.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Final

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QStatusBar,
    QWidget,
)

from platterpus.ui.accessibility import COMMIT_HEIGHT_PX, announce
from platterpus.ui.main_window_shared import MainWindowShared
from platterpus.ui.status_notes import add_to_status_area

log = logging.getLogger(__name__)

#: Seconds between the line appearing and the rip starting: long enough to read
#: the line and press Cancel, short enough that putting a disc in and walking
#: away still starts the rip at once (fre:ac and Sound Juicer start at once;
#: this keeps a way out).
RIP_ON_INSERT_DELAY_S: Final[int] = 10

#: The button that stops a pending automatic rip. It commits (the rip does not
#: start), so it is 44 px tall (`CLAUDE.md` accessibility rule 3).
CANCEL_AUTOMATIC_RIP: Final[str] = "Cancel automatic rip"

# What the count stands still for, as the line says it.
AFTER_THE_REPAIR: Final[str] = "when the last disc's repair ends"
AFTER_THE_QUESTION: Final[str] = "once the open question is answered"
AFTER_THE_STOP: Final[str] = "once the drive has stopped"

# Why an automatic rip does not start. Each is a phrase the log line and the
# status line carry as written.
REFUSED_OFF: Final[str] = "rip on insert is off in Settings"
REFUSED_NOT_INSERTED: Final[str] = "this disc did not go in while the app watched"
REFUSED_UNKNOWN: Final[str] = "MusicBrainz has not matched this disc to a release"
REFUSED_RIP_RUNNING: Final[str] = "a rip is already running"
REFUSED_TEST_RUNNING: Final[str] = "a test run is going"
REFUSED_CANNOT_START: Final[str] = "Start rip is not available"


def auto_start_refusal(
    *,
    enabled: bool,
    inserted_disc_on_screen: bool,
    release_id: str,
    unknown_mode: bool,
    rip_running: bool,
    test_running: bool,
    can_start: bool,
) -> str:
    """``""`` when an automatic rip may start now; otherwise why not.

    Pure: the window gathers the facts, this decides, so every rule is tested
    without a drive. The order is the order a reader would ask the questions;
    the first that refuses is the reason given.
    """
    if not enabled:
        return REFUSED_OFF
    if not inserted_disc_on_screen:
        return REFUSED_NOT_INSERTED
    if rip_running:
        return REFUSED_RIP_RUNNING
    if test_running:
        return REFUSED_TEST_RUNNING
    if unknown_mode or not release_id.strip():
        return REFUSED_UNKNOWN
    if not can_start:
        return REFUSED_CANNOT_START
    return ""


class RipOnInsertMixin(MainWindowShared):
    """Arms on an insertion, counts down once the release is on screen, starts."""

    #: The drive and disc read (``_disc_retries.request``) of the disc that went
    #: in, from the media watcher's insertion until its release arrives; None
    #: otherwise. Class defaults, so `MainWindow.__init__` (at its size cap)
    #: needs no line for them.
    _rip_on_insert_armed: tuple[str, int] | None = None
    #: The same pair for the countdown running now; None when none runs.
    _rip_on_insert_counting: tuple[str, int] | None = None
    #: Seconds left on the countdown.
    _rip_on_insert_left: int = 0
    _rip_on_insert_timer: QTimer | None = None
    _rip_on_insert_note: QWidget | None = None
    _rip_on_insert_label: QLabel | None = None

    # --- the facts ---------------------------------------------------------

    def _test_run_going(self) -> bool:
        """An acceptance session, or a test script running in the console."""
        if getattr(self, "_acceptance_layout", None) is not None:
            return True
        console = getattr(self, "_script_console", None)
        runner = console.runner if console is not None else None
        return bool(runner is not None and runner.running)

    def _rip_on_insert_refusal(self, disc: tuple[str, int] | None) -> str:
        """Why ``disc`` (a drive and its disc read) may not be ripped by itself now."""
        on_screen = (
            disc is not None
            and disc[1] == self._disc_retries.request
            and disc[0] == (self._drive_picker.current_device() or "")
            and self._current_num_tracks > 0
        )
        return auto_start_refusal(
            enabled=bool(self._config.rip_on_insert),
            inserted_disc_on_screen=on_screen,
            release_id=self._current_release_id,
            unknown_mode=self._rip_controls.is_unknown_mode(),
            rip_running=(
                getattr(self, "_rip_thread", None) is not None
                or getattr(self, "_rip_worker", None) is not None
            ),
            test_running=self._test_run_going(),
            can_start=self._rip_controls.can_start(),
        )

    # --- the three moments ---------------------------------------------------

    def _arm_rip_on_insert(self, device: str) -> None:
        """A disc went in (the media watcher's insertion): remember its read.

        Called right after the insertion starts the disc read, so the read it
        remembers is that one. Nothing happens unless the setting is on.
        """
        if not self._config.rip_on_insert:
            return
        self._rip_on_insert_armed = (device, self._disc_retries.request)
        log.info(
            "rip on insert: armed for the disc that went in to %s (read %d); it "
            "starts only if MusicBrainz matches it",
            device,
            self._disc_retries.request,
        )

    def _maybe_start_rip_on_insert(self) -> None:
        """A release is on screen: start the countdown if the disc went in.

        Called when MusicBrainz's release detail has been applied
        (``_on_mb_release_detail``). One countdown per insertion: the arm is
        spent here whichever way it goes, so a second release chosen for the same
        disc (a Rescan, a new pick) never starts a second automatic rip.
        """
        armed = self._rip_on_insert_armed
        if armed is None:
            return
        if self._text_look_for is not None:
            # The disc's titles are still being read, which holds the drive. Found by
            # hand, the release ends that read, and its end asks again (`disc_text`).
            log.info("rip on insert: waits for the disc read to end")
            return
        self._rip_on_insert_armed = None
        refusal = self._rip_on_insert_refusal(armed)
        if refusal:
            log.info("rip on insert: not starting the rip: %s", refusal)
            return
        self._rip_on_insert_counting = armed
        self._rip_on_insert_left = RIP_ON_INSERT_DELAY_S
        if self._rip_on_insert_timer is None:
            parent = self if isinstance(self, QObject) else None
            self._rip_on_insert_timer = QTimer(parent)
            self._rip_on_insert_timer.setInterval(1000)
            self._rip_on_insert_timer.timeout.connect(self._rip_on_insert_tick)
        self._rip_on_insert_timer.start()
        log.info(
            "rip on insert: starting the rip in %d s unless cancelled",
            RIP_ON_INSERT_DELAY_S,
        )
        self._show_rip_on_insert_line(announce_it=True)

    def _rip_on_insert_tick(self) -> None:
        """One second of the countdown: re-check, count, and start at zero."""
        refusal = self._rip_on_insert_refusal(self._rip_on_insert_counting)
        if refusal:
            self.cancel_rip_on_insert(refusal)
            return
        if self._start_in_hand:
            # For the disc before this one: its answer decides first (TASKS R487).
            self._show_rip_on_insert_line(announce_it=False, when=AFTER_THE_QUESTION)
            return
        if self._a_new_rip_would_cost() is not None:
            # The count stands still until the last album's repair is made: nobody
            # may be here to answer the question Start would ask (TASKS R477).
            self._show_rip_on_insert_line(announce_it=False, when=AFTER_THE_REPAIR)
            return
        if self._a_stop_could_reach_a_new_rip():
            self._show_rip_on_insert_line(announce_it=False, when=AFTER_THE_STOP)
            return
        self._rip_on_insert_left -= 1
        if self._rip_on_insert_left > 0:
            self._show_rip_on_insert_line(announce_it=False)
            return
        self._stop_rip_on_insert_countdown()
        log.info("rip on insert: the countdown ended; starting the rip")
        if not self._rip_controls.press_start():
            log.warning(
                "rip on insert: Start rip refused at the last moment; no rip started"
            )

    def cancel_rip_on_insert(self, why: str) -> bool:
        """Stop a pending automatic rip; True when one was pending.

        The Cancel button calls it, and so does anything that makes the rip
        wrong to start: a tick that finds a refusal, and the window closing.
        """
        pending = self._rip_on_insert_counting is not None
        self._rip_on_insert_armed = None
        if not pending:
            return False
        self._stop_rip_on_insert_countdown()
        log.info("rip on insert: the automatic rip was cancelled: %s", why)
        if isinstance(self, QMainWindow):
            self.statusBar().showMessage(f"ⓘ Automatic rip cancelled: {why}.", 8000)
        return True

    def _stop_rip_on_insert_countdown(self) -> None:
        self._rip_on_insert_counting = None
        if self._rip_on_insert_timer is not None:
            self._rip_on_insert_timer.stop()
        if self._rip_on_insert_note is not None:
            self._rip_on_insert_note.setVisible(False)

    # --- the line ------------------------------------------------------------

    def _show_rip_on_insert_line(self, *, announce_it: bool, when: str = "") -> None:
        """Show (or update) the countdown line in the status bar.

        Marked ``ⓘ`` so it is not colour alone; PlainText, because the album's
        name is MusicBrainz's text. Announced once, when it appears, not on
        every tick (a screen reader would otherwise read ten lines).
        """
        if not isinstance(self, QMainWindow):
            return  # a test double; the log lines are the whole record
        if self._rip_on_insert_note is None or self._rip_on_insert_label is None:
            label = _new_rip_on_insert_note(self.statusBar(), self._cancel_clicked)
            self._rip_on_insert_label = label
            self._rip_on_insert_note = label.parentWidget()
        album = self._track_table.album_metadata()
        what = " — ".join(part for part in (album.artist, album.title) if part)
        when = when or f"in {self._rip_on_insert_left} s"
        text = (
            f"ⓘ Rip on insert: starting the rip of {what or 'this disc'} {when}. "
            f"Press {CANCEL_AUTOMATIC_RIP} to stop it."
        )
        self._rip_on_insert_label.setText(text)
        if self._rip_on_insert_note is not None:
            self._rip_on_insert_note.setVisible(True)
        if announce_it:
            announce(self._rip_on_insert_label, text)

    def _cancel_clicked(self) -> None:
        self.cancel_rip_on_insert("you pressed Cancel automatic rip")


def _new_rip_on_insert_note(bar: QStatusBar, on_cancel: Callable[[], None]) -> QLabel:
    """Build the countdown line and return its label (the line is its parent):
    a widget, not ``showMessage``, which any menu's empty status tip wipes (as
    `main_window_cache_check._new_cache_check_note`), on a row of its own (R386).
    """
    note = QWidget(bar)
    row = QHBoxLayout(note)
    row.setContentsMargins(0, 0, 0, 0)
    label = QLabel(note)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setAccessibleName("Rip on insert countdown")
    row.addWidget(label, 1)
    cancel = QPushButton(CANCEL_AUTOMATIC_RIP, note)
    cancel.setAccessibleName(CANCEL_AUTOMATIC_RIP)
    cancel.setMinimumHeight(COMMIT_HEIGHT_PX)
    cancel.clicked.connect(on_cancel)
    row.addWidget(cancel)
    add_to_status_area(bar, note)
    note.setVisible(False)
    return label
