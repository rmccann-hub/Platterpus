# SPDX-License-Identifier: GPL-3.0-only
"""``speed-check``: drive setup's reading-speed check, from a script (TASKS R457).

A mixin on ``ScriptRunner``. It runs the very step *Set up drive* runs
(``workers.speed_check_step.run_speed_step``), so what a test run finds is what the
person's own setup would find, on the drive that is selected.

**Gathered, never judged**, as ``cache-probe`` is: INFO whatever it says, because a
drive that ignores a speed is a fact about the drive and no fault. **Nothing is saved
with the drive**: a test measures, and must not change what the person's rips do next.

Threading: the reads run on a daemon thread that touches nothing Qt. The runner's tick
picks up what it says and shows each part in the console as it starts. Stop, and a wait
that ends without the answer, end the read that is running and start no other.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Final

from platterpus import speed_answer
from platterpus.adapters import speed_check_probe
from platterpus.uiscript.offset_grading import selected_device
from platterpus.uiscript.probe_verbs import _start
from platterpus.uiscript.report import Outcome
from platterpus.workers.speed_check_step import SpeedStep, run_speed_step

if TYPE_CHECKING:
    from PySide6.QtCore import SignalInstance
    from PySide6.QtWidgets import QWidget

    from platterpus.adapters.rip_backend import RipBackend
    from platterpus.uiscript.script import Step

#: Past the check's own limit and the minute it may take to put the speed back, so the
#: check's answer is the one recorded and not the runner's.
SPEED_CHECK_WAIT_S: Final[float] = speed_check_probe.CHECK_TIMEOUT_S + 90.0


def step_words(step: SpeedStep) -> str:
    """One transcript line for what the check came to, the measured speeds first."""
    if step.stopped:
        return "the check was stopped; not determined"
    if step.reading is None:
        return f"the check could not run ({step.error or 'no answer'}); not determined"
    answer = step.reading.answer
    line = f"reads slower when asked: {speed_answer.words(answer, answer.release)}"
    if answer.why and answer.own_x is not None:
        # A not-determined answer's phrase gives its reason; the speeds say how near.
        line += f"; measured {answer.own_x}x, then {answer.at_asked_x}x"
    if step.reading.said:
        line += f"; {step.reading.said}"
    return f"{line}. Not saved with the drive"


class SpeedCheckVerbsMixin:
    """The ``speed-check`` handler."""

    if TYPE_CHECKING:
        _window: QWidget
        _deadline_outcome: Outcome
        _deadline_detail: str
        _deadline_cancel: Callable[[], None] | None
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

    def _do_speed_check(self, step: Step) -> None:
        """Whether the selected drive reads slower when asked: gathered."""
        if getattr(self._window, "_rip_worker", None) is not None:
            self._record(
                step,
                Outcome.FAIL,
                "refusing to time the drive while a rip is READING THE DISC: two "
                "readers on one drive. Put a `wait-for-rip` before this step.",
            )
            return
        device = selected_device(self._window)
        if device is None:
            self._record(step, Outcome.ERROR, "no drive is selected to check")
            return
        backend: RipBackend | None = getattr(self._window, "_backend", None)
        if backend is None or not backend.supports_speed_check():
            self._record(
                step, Outcome.INFO, "not measured: this ripper cannot check it"
            )
            return
        stop = threading.Event()
        said: list[str] = []  # appended on the helper thread, read on the tick
        job = _start(
            lambda: run_speed_step(
                backend,
                device,
                say=lambda words, gone_s: said.append(f"{words} ({gone_s:.0f} s in)"),
                cancelled=stop.is_set,
            ),
            "speed-check",
        )
        started, shown = time.monotonic(), 0

        def cancel() -> None:
            stop.set()  # first, so the next read never starts
            backend.cancel_setup()

        def answered() -> bool:
            nonlocal shown
            while shown < len(said):
                self.announced.emit(f"L{step.line_no:>3} {said[shown]}")
                shown += 1
            self._deadline_outcome = Outcome.INFO
            if not job.done.is_set():
                if time.monotonic() - started < SPEED_CHECK_WAIT_S:
                    return False
                # INFO, not the runner's FAIL: a measurement not taken is no fault.
                cancel()
                self._deadline_detail = (
                    f"the check did not answer within {SPEED_CHECK_WAIT_S:.0f}s and "
                    "was stopped; not determined"
                )
                return True
            result = job.value
            self._deadline_detail = (
                step_words(result)
                if isinstance(result, SpeedStep)
                else f"the check could not run ({job.error or 'no answer'}); "
                "not determined"
            )
            return True

        # The runner's own deadline is the backstop behind `answered`'s.
        self._arm_deadline(step, SPEED_CHECK_WAIT_S + 30.0, answered)
        self._deadline_cancel = cancel
