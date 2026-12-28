"""``ready-to-press``, ``press-eject-in-search`` and ``record-search-stopped``: X8 (R507).

The drive's own eject button pressed while ``cyanrip -f`` reads, the fork's HW-36.
The rules, the words and the reasons are ``uiscript/search_eject.py``; this is the
engine, in three steps:

* ``ready-to-press [seconds]`` waits for the person to say they are at the drive, and
  is where the installed build is checked, so nobody is called over for nothing.
* ``press-eject-in-search`` runs the search as any ``cyanrip`` step runs (its argv,
  exit code and whole output are recorded, and Stop and the time limit reach it), and
  shows the words to press from the moment cyanrip says it is reading a track.
* ``record-search-stopped`` says how the search ended, and closes a tray it finds
  open, waiting for the disc, so the next step finds the drive as it was.

Threading: the search runs on ``_do_cyanrip``'s own helper thread and its lines are
heard on a reading thread, which only appends to a list; the drive is asked, and the
tray closed, on a daemon thread. Nothing here blocks the window.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from platterpus.drive_tray import TrayCycle
from platterpus.uiscript import locked_eject, search_eject
from platterpus.uiscript.locked_eject_verbs import THREAD_WAIT_S, _start
from platterpus.uiscript.report import Outcome

if TYPE_CHECKING:
    from PySide6.QtCore import SignalInstance
    from PySide6.QtWidgets import QWidget

    from platterpus.uiscript.script import Step


def look_and_close(device: str) -> tuple[bool, TrayCycle | None]:
    """``(open, how it closed)``: look for an opening tray, and close it. Blocking."""
    from platterpus import drive_media, drive_tray

    for _ in range(search_eject.TRAY_LOOK_S):
        if drive_media.probe_disc_status(device) == drive_media.OPEN:
            return True, drive_tray.close_and_wait(device)
        time.sleep(1.0)
    return False, None


class SearchEjectVerbsMixin:
    """X8's three verbs."""

    if TYPE_CHECKING:
        _window: QWidget
        _ripper_build_number: int | None
        _pending_cyanrip: Any  # runner._CyanripJob; importing it would be a cycle
        _last_cyanrip_exit: int | None
        _last_cyanrip_output: str
        _hand_prompt: str
        _hand_answered: bool
        _deadline_outcome: Outcome
        _deadline_detail: str
        _deadline_timeout_detail: str
        announced: SignalInstance

        def _record(
            self,
            step: Step,
            outcome: Outcome,
            detail: str = "",
            *,
            elapsed: float = 0.0,
            artifact: str = "",
            declined_by_size: bool = False,
        ) -> None: ...

        def _arm_deadline(
            self,
            step: Step,
            seconds: float,
            predicate: Callable[[], bool] | None = None,
        ) -> None: ...

        def _do_cyanrip(self, step: Step) -> None: ...

    #: The person said they are at the drive, for the next search only.
    _at_drive: bool = False
    #: The step before started a search, so there is one to read.
    _search_ran: bool = False

    def _reset_search_press(self) -> None:
        """A new run: nobody is at the drive, and no search has run."""
        self._hand_prompt = ""
        self._at_drive = False
        self._search_ran = False

    def _search_press_line(self) -> str:
        """The words to press, from when the search reads a track until it ends."""
        job = self._pending_cyanrip
        if job is None or job.step.verb != search_eject.PRESS_VERB:
            return ""
        return search_eject.PRESS_PROMPT if search_eject.reading(job.heard) else ""

    def _do_ready_to_press(self, step: Step) -> None:
        self._at_drive = False
        seconds, why = locked_eject.press_seconds(
            step.args or (str(search_eject.READY_DEFAULT_S),)
        )
        if seconds is None:
            self._record(step, Outcome.ERROR, why)
            return
        problem = search_eject.build_problem(self._ripper_build_number)
        if problem:
            self._record(step, Outcome.INFO, problem)
            return
        self._hand_prompt, self._hand_answered = search_eject.READY_PROMPT, False
        self.announced.emit(f"L{step.line_no:>3} {search_eject.READY_PROMPT}")
        started = time.monotonic()

        def answered() -> bool:
            if not self._hand_answered and time.monotonic() - started < seconds:
                return False
            self._hand_prompt = ""
            self._at_drive = self._hand_answered
            self._deadline_outcome = Outcome.INFO
            self._deadline_detail = (
                "you said you are at the drive"
                if self._at_drive
                else f"nobody said they were at the drive within {seconds} s"
            )
            return True

        self._arm_deadline(step, seconds + 30.0, answered)

    def _do_press_eject_in_search(self, step: Step) -> None:
        at_drive, self._at_drive = self._at_drive, False
        self._search_ran = False
        if not at_drive:
            self._record(
                step,
                Outcome.INFO,
                "not measured: nobody is at the drive to press its button (the "
                "`ready-to-press` step before this one says why), so no search ran",
            )
            return
        self.announced.emit(f"L{step.line_no:>3} {search_eject.WAIT_WORDS}")
        self._do_cyanrip(replace(step, args=search_eject.SEARCH_ARGS))
        # None when `_do_cyanrip` refused the step and recorded why.
        self._search_ran = self._pending_cyanrip is not None

    def _do_record_search_stopped(self, step: Step) -> None:
        from platterpus.uiscript.offset_grading import selected_device

        ran, self._search_ran = self._search_ran, False
        if not ran:
            self._record(step, Outcome.INFO, "not measured: no search ran to read")
            return
        device = selected_device(self._window) or ""
        looking = _start(lambda: look_and_close(device))
        exit_code, output = self._last_cyanrip_exit, self._last_cyanrip_output

        def looked() -> bool:
            if not looking.done.is_set():
                return False
            seen = looking.value if isinstance(looking.value, tuple) else (False, None)
            tray_open, closed = seen
            stands, words = search_eject.search_verdict(
                exit_code=exit_code,
                output=output,
                tray_open=tray_open,
            )
            self._deadline_outcome = Outcome.INFO if stands else Outcome.FAIL
            self._deadline_detail = words + search_eject.tray_words(closed)
            return True

        self._arm_deadline(step, THREAD_WAIT_S, looked)
        self._deadline_timeout_detail = (
            "the drive did not say whether its tray is open; how the search ended is "
            "in the step before this one"
        )
