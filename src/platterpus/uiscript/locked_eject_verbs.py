"""``eject-while-ripping``: ask the tray to open under a live, locked rip, as a measurement (R265).

**The owner's word** (2026-12-04, R265's decision 2: *"Allow, as a measurement
(Recommended)"*). A tray lock exists to refuse exactly this: an eject while
cyanrip reads. Every app rip on ``.37`` asks for it (``--lock-tray``, R223, the
fork's HW-26), and nothing yet shows a drive refusing while a read is live: X5
only shows what a lock left by a SIGKILL does.

**A narrow, argued exception, and the only one.** ``cycle-tray`` refuses while a
rip reads, on purpose, and still does. This verb is the one place a script may
ask the tray to open under a rip, and only when all of these hold, or it records
"not measured" and why (INFO, never FAIL):

* the rip running is the one this script's last ``rip`` step started;
* the installed build lists ``--lock-tray`` (``lock_tray_args_for_build``);
* that rip was started with it: ``--lock-tray`` is in its argv as spawned.

**What it does.** One eject request by ``eject``'s CD-ROM method alone
(``drive_tray.request_eject``), never the SCSI method that allows removal first,
so a refusal is the drive's or the kernel's and the step never forces the tray.
Then it waits for the rip to end, whatever happened, and says how it ended (the
rip status line). If the tray DID open, the step says so plainly, and once the
rip has ended it closes the tray and waits for the disc, so the run goes on.

**A measurement, never a FAIL** (``docs/testing.md``, *Acceptance severity*, X7):
every result is INFO. The tray refusing is what the lock promises; the tray
opening is a finding about the lock, said in full. The rip's CRCs and
AccurateRip results are recorded by the ``record-accuracy`` step after it, and
the kernel's lines by ``record-kernel-log``.

Threading: the eject and the close run on daemon threads (``subprocess`` via
``drive_tray``); the wait for the rip and the status read happen in the step's
predicate, which the runner's tick calls on the GUI thread.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final

from platterpus.drive_tray import TrayCycle
from platterpus.uiscript.report import Outcome

if TYPE_CHECKING:
    from PySide6.QtWidgets import QWidget

    from platterpus.uiscript.script import Step

#: The flag whose presence in the live rip's argv this verb needs.
LOCK_TRAY_FLAG: Final[str] = "--lock-tray"
#: How long the step waits for the rip to end after the request: tracks 1 to 3
#: of the reference disc and a securing pass, with room. Past it the step says
#: the rip was still reading, and ends without a verdict on it (INFO).
RIP_WAIT_S: Final[float] = 3 * 3600.0
#: A bound on each daemon thread's work: an ``eject`` call, or a close and the
#: wait for the disc (``drive_tray``'s own bounds, with room).
THREAD_WAIT_S: Final[float] = 200.0


def precondition_problem(
    *, device: str, own_rip: bool, build_lists: bool, rip_argv: tuple[str, ...]
) -> str:
    """Why the request must not be made, or ``""`` when it may. Pure."""
    if not device:
        return "no drive is selected"
    if not own_rip:
        return "no rip this script started is reading, so there is nothing to ask under"
    if not build_lists:
        return "the installed ripper build does not list --lock-tray, so no lock holds the tray"
    if LOCK_TRAY_FLAG not in rip_argv:
        return "the rip under it was not started with --lock-tray, so no lock holds the tray"
    return ""


def describe_result(
    *,
    opened: bool,
    said: str,
    rip_ended: bool,
    rip_status: str,
    closed: TrayCycle | None,
) -> str:
    """The step's line. Pure; never raises."""
    if not opened:
        first = (
            "the eject request was REFUSED while the rip held the tray: the tray "
            f"did not move ({said or 'eject gave no words'})"
        )
    else:
        first = (
            "THE TRAY OPENED while the rip was reading, though the rip had asked "
            "for --lock-tray: the lock did not hold against a CD-ROM eject request"
        )
    if rip_ended:
        second = f"the rip then ended: {rip_status or 'its status line was empty'}"
    else:
        second = (
            f"the rip was still running {RIP_WAIT_S / 3600:.0f} h after the "
            "request; this step ends without a verdict on it"
        )
    parts = [first, second]
    if opened:
        if closed is None:
            parts.append("the tray was NOT closed (the rip had not ended)")
        elif closed.closed and not closed.problem:
            parts.append(
                f"the tray was closed after the rip ended; disc back after "
                f"{closed.ready_after_s}s"
            )
        else:
            parts.append(f"closing the tray after the rip: {closed.problem}")
    return "; ".join(parts)


@dataclass
class _Job:
    """One daemon thread's result, read by the GUI thread once ``done`` is set."""

    done: threading.Event = field(default_factory=threading.Event)
    value: object = None


def _start(work: Callable[[], object]) -> _Job:
    job = _Job()

    def run() -> None:  # on its own thread: no Qt here
        try:
            job.value = work()
        finally:
            job.done.set()

    threading.Thread(target=run, name="eject-while-ripping", daemon=True).start()
    return job


def eject_answer(value: object) -> tuple[bool, str]:
    """``request_eject``'s ``(opened, said)``, or a refusal saying it gave none."""
    if (
        isinstance(value, tuple)
        and len(value) == 2
        and isinstance(value[0], bool)
        and isinstance(value[1], str)
    ):
        return value[0], value[1]
    return False, "the eject request gave no answer"


@dataclass
class _Run:
    """Where one ``eject-while-ripping`` step has got to. Touched on the GUI thread."""

    asked: _Job
    since: float
    phase: str = "asking"
    opened: bool = False
    said: str = ""
    rip_ended: bool = False
    rip_status: str = ""
    closing: _Job | None = None


class LockedEjectVerbsMixin:
    """``eject-while-ripping``."""

    if TYPE_CHECKING:
        _window: QWidget
        _ripper_build_tag: str
        _deadline_outcome: Outcome
        _deadline_detail: str
        _deadline_timeout_detail: str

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

        def _own_rip_running(self) -> bool: ...

        def _arm_deadline(
            self,
            step: Step,
            seconds: float,
            predicate: Callable[[], bool] | None = None,
        ) -> None: ...

    def _rip_status_now(self) -> str:
        """The rip status line, as ``expect-status`` reads it. GUI thread only."""
        progress = getattr(self._window, "_rip_progress", None)
        reader = getattr(progress, "current_status", None)
        return str(reader()) if callable(reader) else ""

    def _rip_reading(self) -> bool:
        return getattr(self._window, "_rip_worker", None) is not None

    def _do_eject_while_ripping(self, step: Step) -> None:
        from platterpus import drive_tray
        from platterpus.adapters.drive_flags_args import lock_tray_args_for_build
        from platterpus.uiscript.offset_grading import selected_device

        device = selected_device(self._window) or ""
        worker = getattr(self._window, "_rip_worker", None)
        argv = tuple(str(a) for a in (getattr(worker, "_ripper_argv", ()) or ()))
        problem = precondition_problem(
            device=device,
            own_rip=self._own_rip_running(),
            build_lists=bool(lock_tray_args_for_build(self._ripper_build_tag)),
            rip_argv=argv,
        )
        if problem:
            self._record(step, Outcome.INFO, f"not measured: {problem}")
            return
        run = _Run(_start(lambda: drive_tray.request_eject(device)), time.monotonic())

        def finish(closed: TrayCycle | None) -> bool:
            self._deadline_outcome = Outcome.INFO
            self._deadline_detail = describe_result(
                opened=run.opened,
                said=run.said,
                rip_ended=run.rip_ended,
                rip_status=run.rip_status,
                closed=closed,
            )
            return True

        def predicate() -> bool:  # the runner's tick, on the GUI thread
            if run.phase == "asking":
                if not run.asked.done.is_set():
                    return False
                run.opened, run.said = eject_answer(run.asked.value)
                run.phase, run.since = "waiting", time.monotonic()
                return False
            if run.phase == "waiting":
                reading = self._rip_reading()
                if reading and time.monotonic() - run.since < RIP_WAIT_S:
                    return False
                run.rip_ended = not reading
                run.rip_status = self._rip_status_now()
                if run.opened and run.rip_ended:
                    run.closing = _start(lambda: drive_tray.close_and_wait(device))
                    run.phase = "closing"
                    return False
                return finish(None)
            if run.closing is None or not run.closing.done.is_set():
                return False
            value = run.closing.value
            return finish(value if isinstance(value, TrayCycle) else None)

        self._arm_deadline(step, RIP_WAIT_S + 2 * THREAD_WAIT_S, predicate)
        self._deadline_timeout_detail = (
            "eject-while-ripping did not settle; the request, the rip and the tray "
            "are in the app log"
        )
