# SPDX-License-Identifier: GPL-3.0-only
"""A run whose drive has gone waits for it, then stops in one sentence (R419).

**Why it exists** (TASKS R129, the owner's run of 0.7.119). The drive dropped off
its SATA link in the middle of a run and ``/dev/sr0`` ceased to exist. The run
went on: sixteen steps failed, one after another, against a device that was not
there, and the reason was nowhere in the summary.

**What happens now.** When a step that uses the drive ends, or any step fails,
the run asks the kernel once whether its drive is still listed, before the next
step starts. If it is, the run goes on; nearly always that is all there is to it.
If it is not, the run HOLDS: no step starts, the test window says *your turn:
check the drive*, and the question is asked again every few seconds.

* The drive comes back: the run goes on, once the window has taken the drive back
  and read its disc (``ui/main_window_drive_gone.py``), with a line in the
  transcript that says how long it was away.
* It stays away for :data:`DRIVE_RETURN_WAIT_S`: the run stops through
  ``ScriptRunner.stop``, the way the wrong ripper stops it (``abort-if-failed``),
  so the transcript is written, the later steps are marked as prevented, and the
  bundle is packed.

**Which failure the safe direction avoids: the false stop.** Ending an unattended
run of eighteen hours for a drive that was only slow costs all of it; holding a
run ten minutes for a drive that will never return costs ten minutes. So every
doubt goes the same way:

* only the kernel's own "not listed" or "offline" counts as gone. A drive that is
  slow, busy, opening its tray or being asked for a disc is still listed
  (``drive_presence``), and nothing here looks at whether it could be opened;
* a drive this session never saw present cannot be missed (``DriveWatch.has_seen``);
* an answer that cannot be had never stops a run, however long it is not had.

The question runs on a daemon thread, read by the runner's tick when it lands, so
the GUI thread never waits for it. The thread touches no Qt object.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Final

from platterpus.drive_presence import GONE, NOT_DETERMINED, PRESENT, DrivePresence
from platterpus.uiscript.offset_grading import selected_device
from platterpus.uiscript.report import Outcome, RunReport, StepRecord
from platterpus.uiscript.run_notice import Notice, drive_wanted
from platterpus.uiscript.scan_verbs import RESCAN_WAIT_S, scan_running

if TYPE_CHECKING:
    from PySide6.QtCore import SignalInstance
    from PySide6.QtWidgets import QWidget

    from platterpus.uiscript.script import Step

log = logging.getLogger(__name__)

#: How long a run waits for a drive that has gone. The kernel itself gives up on
#: a dropped drive after about a minute (``ata_eh_reset_timeouts[]`` in
#: ``drivers/ata/libata-eh.c``: *"> 1 min has elapsed, give up"*, read
#: 2026-12-24), so what is left to wait for is a person, or a drive that
#: reconnects by itself. Ten minutes is ten times the kernel's own patience, long
#: enough to walk over and reseat a cable, and under one percent of an 18-hour
#: run. (``time.monotonic`` does not run while the computer sleeps, so a night
#: asleep is not ten minutes gone.)
DRIVE_RETURN_WAIT_S: Final[float] = 600.0

#: How often it asks while it waits.
LOOK_EVERY_S: Final[float] = 5.0

#: How long one question may take. They are small local reads; one that hangs is
#: abandoned (a daemon thread with no child) and counts as no answer.
ASK_TIMEOUT_S: Final[float] = 30.0

#: How long a returned drive's disc read may take before the run goes on anyway:
#: the scan's own ceiling, plus the seconds the window needs to notice.
SETTLE_WAIT_S: Final[float] = RESCAN_WAIT_S + 30.0

#: Steps that use the drive and may end without a FAIL when it is not there: a
#: ``cyanrip`` step passes on any exit code, a ``rescan`` or a ``settle-scan`` on a
#: read that failed.
_DRIVE_VERBS: Final[frozenset[str]] = frozenset(
    {"cyanrip", "cyanrip-alongside", "rescan", "settle-scan", "wait-for-rip"}
)


@dataclass
class _DriveAsk:
    """One question on its thread. The tick reads ``answer`` after ``done``."""

    started: float
    done: threading.Event = field(default_factory=threading.Event)
    answer: DrivePresence = field(
        default_factory=lambda: DrivePresence(NOT_DETERMINED, "no answer yet")
    )


@dataclass
class _DriveHold:
    """The run is waiting for its drive."""

    label: str
    device: str
    since: float
    next_ask: float
    #: Set when the drive answered: until when to wait for the window to read it.
    settle_until: float | None = None


class DriveGoneStopMixin:
    """The hold, the return and the stop. Asked by the tick before each step."""

    if TYPE_CHECKING:
        _window: QWidget
        _report: RunReport
        announced: SignalInstance
        step_recorded: SignalInstance

        @property
        def running(self) -> bool: ...
        def stop(self, reason: str = ...) -> None: ...

    _drive_look_due: bool = False
    #: The step whose end asked for the look, for the transcript line on a return.
    _drive_look_step: Step | None = None
    _drive_ask: _DriveAsk | None = None
    _drive_hold: _DriveHold | None = None

    def _reset_drive_gone(self) -> None:
        """A run starts, or ends, with no question asked and nothing held."""
        self._drive_look_due = False
        self._drive_look_step = None
        self._drive_ask = None
        self._drive_hold = None

    def _step_may_have_met_a_gone_drive(self, step: Step, outcome: Outcome) -> None:
        """A step ended: is it worth asking whether the drive is still there?"""
        failed = outcome in (Outcome.FAIL, Outcome.ERROR)
        used_the_drive = step.verb in _DRIVE_VERBS and outcome in (
            Outcome.PASS,
            Outcome.INFO,
        )
        if failed or used_the_drive:
            self._drive_look_due = True
            self._drive_look_step = step

    def drive_gone_notice(self) -> Notice | None:
        """The console's notice while the run waits for its drive, else None."""
        hold = self._drive_hold
        if hold is None or hold.settle_until is not None:
            return None
        left = max(0.0, DRIVE_RETURN_WAIT_S - (time.monotonic() - hold.since))
        return drive_wanted(hold.label, left, hold.since)

    def _drive_gone_holds(self) -> bool:
        """Whether the next step must wait (or the run has just been stopped).

        Never raises. The tick would record a fault here and ask again on the
        next one, for ever; a check that is broken must cost the run nothing.
        """
        try:
            return self._drive_holds_the_run()
        except Exception:  # noqa: BLE001 — a broken check goes on, never stops a run
            log.exception("the check for a missing drive failed; the run goes on")
            self._reset_drive_gone()
            return not self.running

    def _drive_holds_the_run(self) -> bool:
        now = time.monotonic()
        hold = self._drive_hold
        if hold is not None and hold.settle_until is not None:
            return self._drive_is_settling(hold, hold.settle_until, now)
        ask = self._drive_ask
        if ask is not None:
            if ask.done.is_set():
                answer = ask.answer
            elif now - ask.started <= ASK_TIMEOUT_S:
                return True
            else:
                log.warning("asking about the drive did not return; going on without")
                answer = DrivePresence(NOT_DETERMINED, "the question did not return")
            self._drive_ask = None
            return self._take_drive_answer(answer, now)
        if hold is not None:
            return now < hold.next_ask or self._ask_about_drive(hold.device, now)
        if not self._drive_look_due:
            return False
        self._drive_look_due = False
        device = selected_device(self._window)
        seen = getattr(getattr(self._window, "_drive_watch", None), "has_seen", None)
        if not device or not callable(seen) or not seen(device):
            return False  # nothing says this drive was ever here to go
        return self._ask_about_drive(device, now)

    def _ask_about_drive(self, device: str, now: float) -> bool:
        """Start one question on its thread. True: wait for the answer."""
        probe: Callable[[str], DrivePresence] | None = getattr(
            self._window, "_drive_presence_probe", None
        )
        if probe is None:
            return False
        # While holding, the window may have followed the drive to another name.
        asked = selected_device(self._window) or device
        ask = _DriveAsk(now)

        def work() -> None:  # on its own thread: no Qt here
            try:
                ask.answer = probe(asked)
            except Exception:  # noqa: BLE001 — a question that fails is no answer
                log.exception("could not ask whether %s is there", asked)
            finally:
                ask.done.set()  # LAST: the tick reads the answer after this

        self._drive_ask = ask
        threading.Thread(target=work, name="uiscript-drive-gone", daemon=True).start()
        return True

    def _take_drive_answer(self, answer: DrivePresence, now: float) -> bool:
        """What the answer means for the run. True: do not start the next step."""
        hold = self._drive_hold
        if hold is None:
            return answer.state == GONE and self._hold_for_drive(answer, now)
        if answer.state == PRESENT:
            hold.settle_until = now + SETTLE_WAIT_S
            return True
        hold.next_ask = now + LOOK_EVERY_S
        waited = now - hold.since
        if waited < DRIVE_RETURN_WAIT_S:
            return True
        if answer.state != GONE:
            log.warning("cannot tell whether %s is back; the run goes on", hold.label)
            self._drive_hold = None
            return False
        # One sentence: it is the run's `ended_reason`, which the transcript, the
        # closing box and the bundle's records each show as it stands.
        self._report.stopped_for_drive = True
        self.stop(
            f"the drive {hold.label} has been gone for {waited / 60:.0f} minutes, so "
            "no later step could be tested; check its power and its cable, then "
            "start the test again"
        )
        return True

    def _hold_for_drive(self, answer: DrivePresence, now: float) -> bool:
        """The drive is not there: start waiting, and say so everywhere."""
        device = selected_device(self._window) or ""
        known = getattr(getattr(self._window, "_drive_watch", None), "known", None)
        label = str(getattr(known, "label", "") or device)
        self._drive_hold = _DriveHold(label, device, now, now + LOOK_EVERY_S)
        minutes = DRIVE_RETURN_WAIT_S / 60
        log.warning(
            "ui script: the drive %s has gone (%s); holding the run for up to "
            "%.0f minutes",
            label,
            answer.reason,
            minutes,
        )
        self.announced.emit(
            f"⚠ The drive {label} is not answering: Linux has lost contact with it. "
            f"The run waits up to {minutes:.0f} minutes for it to come back."
        )
        return True

    def _drive_is_settling(self, hold: _DriveHold, until: float, now: float) -> bool:
        """The drive is back: let the window read its disc before the next step.

        Two readers on one drive is what this avoids. Bounded, and running out of
        it goes on rather than stopping: the steps themselves will say if the
        drive is no good.
        """
        watch = getattr(self._window, "_drive_watch", None)
        window_busy = bool(getattr(watch, "absent", False)) or scan_running(
            self._window
        )
        if window_busy and now < until:
            return True
        self._drive_hold = None
        device = selected_device(self._window) or hold.device
        said = (
            f"after this step the drive {hold.label} was gone for "
            f"{now - hold.since:.0f}s and came back as {device}; the run waited for "
            "it and went on"
        )
        log.info("ui script: %s", said)
        step = self._drive_look_step
        if step is not None:
            # Appended rather than recorded through `_record`: it is a fact about
            # the run between two steps, not a second verdict on this one.
            record = StepRecord(step.line_no, step.source, Outcome.INFO, said)
            record.ended_at = datetime.now(UTC).isoformat(timespec="seconds")
            self._report.steps.append(record)
            self.step_recorded.emit(record)
        return False
