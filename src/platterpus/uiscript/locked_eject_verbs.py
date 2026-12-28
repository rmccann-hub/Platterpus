"""``eject-while-ripping`` and ``press-eject-button``: X7, the tray under a live lock (R265).

The owner's *"Allow, as a measurement (Recommended)"* (2026-12-04). The rules and
the words are ``uiscript/locked_eject.py``; this is the engine. ``cycle-tray``
still refuses while a rip reads: these two are the only steps that ask the tray
to open under a rip, and only under a rip this script started with
``--lock-tray`` on a build that lists it, and (TASKS R267) only once that rip's
own ``Tray lock:`` row says the lock is HELD; otherwise "not measured" and why,
with nothing sent and nobody asked (INFO, never FAIL).

* ``eject-while-ripping``: one request by ``eject``'s CD-ROM method alone
  (``drive_tray.request_eject``). The kernel is expected to refuse it while
  cyanrip has the drive open, and the line then says the lock was not reached;
  refused, the step settles at once, the rip reading on.
* ``press-eject-button [seconds]``: the real check. The console asks the person
  to press the drive's own button, and shows *I pressed the eject button*
  (``answer_hand_prompt``) for the time box; no dialog waits for anyone.

A request that opened the tray, and the button step always, then wait for the
rip to end, read how it ended, and ask the drive off the GUI thread whether its
tray is open; an open tray is said plainly, closed and waited for. Threading:
the eject, the status read, the rip's record (R402) and the close are read or
run on daemon threads; the waits and the reads of the rip's output and status
line run in the step's predicate, on the GUI thread (the runner's tick).
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Final

from platterpus.drive_tray import TrayCycle
from platterpus.uiscript import locked_eject as le
from platterpus.uiscript import locked_eject_record as ler
from platterpus.uiscript import search_eject
from platterpus.uiscript.report import Outcome

if TYPE_CHECKING:
    from PySide6.QtCore import SignalInstance
    from PySide6.QtWidgets import QWidget

    from platterpus.uiscript.script import Step

#: A bound on each daemon thread's work, with room over ``drive_tray``'s own.
THREAD_WAIT_S: Final[float] = 200.0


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

    threading.Thread(target=run, name="locked-tray-ask", daemon=True).start()
    return job


@dataclass
class _Run:
    """Where one X7 step has got to. Touched on the GUI thread only."""

    device: str
    #: ``"request"`` or ``"press"``.
    kind: str
    since: float
    phase: str
    seconds: int = 0
    asked: _Job | None = None
    opened_by_request: bool = False
    said: str = ""
    rip_ended: bool = False
    rip_status: str = ""
    probing: _Job | None = None
    tray_open: bool = False
    closing: _Job | None = None
    #: Why a press step measured nothing ("" when it asked): it still waits for
    #: its rip to end, so the step after it never meets a rip (TASKS R347).
    not_measured: str = ""
    #: What the press step reads besides the person (TASKS R397): the rip's
    #: worker, kept so its output is read once the window lets it go; when the
    #: step saw the rip end, and how long after that the media poll (which sleeps
    #: while a rip holds the drive) first read the tray open.
    worker: object = None
    rip_ended_at: float = 0.0
    opened_after_s: float | None = None
    #: The rip's own record, read on a helper thread once the rip ends (R402).
    record: _Job | None = None


class LockedEjectVerbsMixin:
    """``eject-while-ripping`` and ``press-eject-button [seconds]``."""

    if TYPE_CHECKING:
        _window: QWidget
        _ripper_build_tag: str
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

        def _own_rip_running(self) -> bool: ...

        def _arm_deadline(
            self,
            step: Step,
            seconds: float,
            predicate: Callable[[], bool] | None = None,
        ) -> None: ...

        def _search_press_line(self) -> str: ...

    #: What the console shows while ``press-eject-button`` waits; "" otherwise.
    _hand_prompt: str = ""
    _hand_answered: bool = False

    # --- The console's side ---------------------------------------------------

    def hand_prompt_line(self) -> str:
        """The by-hand instruction to keep on show, "" when none waits."""
        return self._hand_prompt or self._search_press_line()

    def hand_button_text(self) -> str:
        """What the console's button says, "" when nothing needs clicking."""
        if not self._hand_prompt:
            return ""  # none waits, or a search's own, which its ending answers
        coming = self._hand_prompt == search_eject.READY_PROMPT
        return search_eject.READY_BUTTON if coming else le.PRESSED_BUTTON

    def answer_hand_prompt(self) -> None:
        """The person did what the instruction asked (the console's button)."""
        if self._hand_prompt:
            self._hand_answered = True

    # --- The steps -------------------------------------------------------------

    def _locked_rip_problem(self) -> tuple[str, str]:
        """``(device, problem)``: the selected drive, and why X7 may not ask."""
        from platterpus.adapters.drive_flags_args import lock_tray_args_for_build
        from platterpus.uiscript.offset_grading import selected_device

        device = selected_device(self._window) or ""
        worker = getattr(self._window, "_rip_worker", None)
        argv = tuple(str(a) for a in (getattr(worker, "_ripper_argv", ()) or ()))
        return device, le.precondition_problem(
            device=device,
            own_rip=self._own_rip_running(),
            build_lists=bool(lock_tray_args_for_build(self._ripper_build_tag)),
            rip_argv=argv,
        )

    def _do_eject_while_ripping(self, step: Step) -> None:
        device, problem = self._locked_rip_problem()
        if problem:
            self._record(step, Outcome.INFO, f"not measured: {problem}")
            return
        run = _Run(device, "request", time.monotonic(), "gating")
        self._arm_x7(step, run, 0.0)

    def _do_press_eject_button(self, step: Step) -> None:
        seconds, why = le.press_seconds(step.args)
        if seconds is None:
            self._record(step, Outcome.ERROR, why)
            return
        device, problem = self._locked_rip_problem()
        if problem:
            if getattr(self._window, "_rip_worker", None) is None:
                self._record(step, Outcome.INFO, f"not measured: {problem}")
                return
            # Not measured, but a rip reads: this step waits for it to end on
            # every path, so the step after it asks that no rip is left
            # (`expect-no-rip`) instead of waiting for one (TASKS R347).
            run = _Run(device, "press", time.monotonic(), "waiting", seconds=seconds)
            run.not_measured = f"not measured: {problem}"
            self._arm_x7(step, run, 0.0)
            return
        run = _Run(device, "press", time.monotonic(), "gating", seconds=seconds)
        self._arm_x7(step, run, float(seconds))

    # --- The engine -------------------------------------------------------------

    def _rip_status_now(self) -> str:
        """The rip status line, as ``expect-status`` reads it. GUI thread only."""
        progress = getattr(self._window, "_rip_progress", None)
        reader = getattr(progress, "current_status", None)
        return str(reader()) if callable(reader) else ""

    def _rip_output_lines(self, worker: object = None) -> list[str]:
        """The rip's retained output so far (head, then tail). GUI thread only.

        The live rip's, or ``worker``'s once the window has let it go. The worker
        appends on its own thread; a copy of an append-only list is taken whole
        under the interpreter lock.
        """
        worker = worker or getattr(self._window, "_rip_worker", None)
        try:
            head = list(getattr(worker, "_stdout_lines", ()) or ())
            return head + list(getattr(worker, "_stdout_tail", ()) or ())
        except (RuntimeError, TypeError):  # a worker Qt already deleted: no lines
            return []

    def _watch_tray(self, run: _Run, now: float) -> None:
        """Each tick after the rip: when the app's media poll read open (R397)."""
        from platterpus import drive_media

        if getattr(self._window, "_rip_worker", None) is not None:
            return  # the poll sleeps while a rip holds the drive: nothing to read
        run.rip_ended_at = run.rip_ended_at or now
        watcher = getattr(self._window, "_media_watcher", None)
        if (
            getattr(watcher, "last_status", None) == drive_media.OPEN
            and run.opened_after_s is None
        ):
            run.opened_after_s = now - run.rip_ended_at

    def _arm_x7(self, step: Step, run: _Run, hand_s: float) -> None:
        from platterpus import drive_media, drive_tray

        def ask(now: float) -> None:
            """The lock held: send the request, or ask the person."""
            run.since = now
            if run.kind == "request":
                run.asked = _start(lambda: drive_tray.request_eject(run.device))
                run.phase = "asking"
                return
            self._hand_prompt, self._hand_answered = le.PRESS_PROMPT, False
            self.announced.emit(f"L{step.line_no:>3} {le.PRESS_PROMPT}")
            run.worker = getattr(self._window, "_rip_worker", None)
            run.phase = "pressing"

        def finish() -> bool:
            if run.not_measured:
                first = run.not_measured
            elif run.kind == "request":
                first = le.request_words(
                    run.opened_by_request or run.tray_open, run.said
                )
            else:
                printed = self._rip_output_lines(run.worker)
                first = le.press_words(
                    self._hand_answered,
                    run.seconds,
                    run.tray_open,
                    stopped=le.disc_stop_line(printed),
                    opened_after_s=run.opened_after_s,
                    record=ler.as_reading(run.record.value if run.record else None),
                    exit_lock=le.lock_at_exit(printed),
                )
            closed = run.closing.value if run.closing is not None else None
            rest = le.rest_words(
                rip_ended=run.rip_ended,
                rip_status=run.rip_status,
                tray_open=run.tray_open,
                closed=closed if isinstance(closed, TrayCycle) else None,
                shut_again=run.opened_after_s is not None and not run.tray_open,
            )
            self._deadline_outcome = Outcome.INFO
            self._deadline_detail = f"{first}; {rest}"
            return True

        def predicate() -> bool:  # the runner's tick, on the GUI thread
            now = time.monotonic()
            if run.kind == "press" and run.phase not in ("gating", "closing"):
                self._watch_tray(run, now)
            if run.phase == "gating":
                reading = getattr(self._window, "_rip_worker", None) is not None
                line = le.lock_line(self._rip_output_lines()) if reading else None
                if line is None and reading and now - run.since < le.LOCK_LINE_WAIT_S:
                    return False
                go, why = le.lock_gate(line, rip_reading=reading)
                if not go:
                    if run.kind == "press" and reading:
                        # Nothing to ask, but the rip still reads: wait it out
                        # like every other path, so the step after this one
                        # never meets it (TASKS R347).
                        run.not_measured = (
                            f"{why}; nothing was sent and nobody was asked"
                        )
                        run.phase, run.since = "waiting", now
                        return False
                    self._deadline_outcome = Outcome.INFO
                    self._deadline_detail = (
                        f"{why}; nothing was sent and nobody was asked"
                    )
                    return True
                ask(now)
                return False
            if run.phase == "asking":
                if run.asked is None or not run.asked.done.is_set():
                    return False
                run.opened_by_request, run.said = le.eject_answer(run.asked.value)
                if not run.opened_by_request:
                    # Refused: the rip reads on under its lock, so the button
                    # step after this one can ask under the SAME rip.
                    self._deadline_outcome = Outcome.INFO
                    self._deadline_detail = (
                        f"{le.request_words(False, run.said)}; the rip reads on"
                    )
                    return True
                run.phase, run.since = "waiting", now
                return False
            if run.phase == "pressing":
                if not self._hand_answered and now - run.since < run.seconds:
                    return False
                self._hand_prompt = ""
                run.phase, run.since = "waiting", now
                return False
            if run.phase == "waiting":
                reading = getattr(self._window, "_rip_worker", None) is not None
                if reading and now - run.since < le.RIP_WAIT_S:
                    return False
                if run.kind == "press" and not reading:
                    # The drive may act on a press once the lock is let go (R397).
                    if now - (run.rip_ended_at or now) < le.AFTER_RIP_WATCH_S:
                        return False
                run.rip_ended = not reading
                run.rip_status = self._rip_status_now()
                if not run.rip_ended:
                    run.tray_open = run.opened_by_request
                    return finish()
                run.probing = _start(lambda: drive_media.probe_disc_status(run.device))
                if run.kind == "press" and not run.not_measured:  # R402: off the GUI
                    paths = ler.record_paths(run.worker)
                    run.record = _start(lambda: ler.load_records(paths))
                run.phase = "probing"
                return False
            if run.phase == "probing":
                pending = [j for j in (run.probing, run.record) if j is not None]
                if run.probing is None or not all(j.done.is_set() for j in pending):
                    return False
                found = run.probing.value == drive_media.OPEN
                run.tray_open = found or run.opened_by_request
                if run.tray_open:
                    run.closing = _start(lambda: drive_tray.close_and_wait(run.device))
                    run.phase = "closing"
                    return False
                return finish()
            if run.closing is None or not run.closing.done.is_set():
                return False
            return finish()

        self._arm_deadline(
            step,
            le.LOCK_LINE_WAIT_S + hand_s + le.RIP_WAIT_S + 3 * THREAD_WAIT_S,
            predicate,
        )
        self._deadline_timeout_detail = (
            f"{step.verb} did not settle; the ask, the rip and the tray are in the "
            "app log"
        )
