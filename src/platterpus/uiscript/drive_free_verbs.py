"""``expect-drive-free``: after a cancel, nothing still holds the drive (R165, R251).

Section J proves a cancel let go of the drive by identifying the disc and ripping
again. That proof is indirect: a rescan that happens to wait out a reader still
finishing its read passes too. This verb asks the host directly, the way the
cancel path itself does (``drive_control.device_is_held``, ``fuser -s``), waiting
up to its bound for a reader that is merely finishing (``reader_release``).

Three answers, never two (``reader_release``'s tri-state):

* released: nothing holds the drive. PASS.
* still held when the bound ran out. FAIL: a later rip would share the drive.
* not determined (``fuser`` missing or timed out). INFO, said as not a pass:
  not knowing is not "free", and it is not a finding about the drive either.

**After a cancel, it waits for the cancelled rip to end first** (TASKS R354).
A cancel is asynchronous: the rip worker stays until the ripper has exited and
its log has settled, which on the damaged disc of 2026-12-12 took 133 s. The
verb used to refuse at once while the worker existed, 0.25 s after Z4's
``cancel-rip``, and Z4's ``abort-if-failed`` ended the whole run. Now a rip the
window has marked cancelled (``_rip_cancelled``) is waited for, inside the
step's own bound, and the time it took is said; a rip that was NOT cancelled is
still refused, since asking whether a reading drive is free answers nothing.

**Two times, said apart** (the fork's round 45 lap 11 S18). The rip WORKER's end
is not when the reader let go: after a cancel the worker also waits for the
ripper's log to settle (its footer, up to ``cancelled_log_wait_s``, about two
minutes), and on the 2026-12-13 rerun the reader had released the drive seconds
after the cancel while the worker ended 128 s in. So while a cancelled rip's
worker is still ending, a second thread watches the drive from the step's start
(the same bounded ``fuser`` poll) and the detail says both: when the worker
ended, and when ``fuser`` first found the drive free. Only the ask made AFTER
the worker ended grades the step, as before: the early watch is a measurement.

The wait runs on a daemon thread and the step waits through the runner's own
deadline, whose check reads the thread's answer when it lands, so the GUI thread
never blocks on ``fuser`` (`CLAUDE.md`: never block the GUI thread). The thread
touches no Qt object.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import TYPE_CHECKING

from platterpus.uiscript.report import Outcome

if TYPE_CHECKING:
    from collections.abc import Callable

    from PySide6.QtWidgets import QWidget

    from platterpus.uiscript.script import Step

log = logging.getLogger(__name__)

#: Seconds on top of the wait for the thread's own bounded ``fuser`` calls.
_GRACE_S: float = 15.0


class DriveFreeVerbsMixin:
    """``expect-drive-free [seconds]``."""

    if TYPE_CHECKING:
        _window: QWidget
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

        def _arm_deadline(
            self,
            step: Step,
            seconds: float,
            predicate: Callable[[], bool] | None = None,
        ) -> None: ...

    def _do_expect_drive_free(self, step: Step) -> None:
        from platterpus import reader_release
        from platterpus.uiscript.offset_grading import selected_device

        try:
            seconds = (
                float(step.args[0])
                if step.args
                else reader_release.READER_RELEASE_WAIT_S
            )
        except ValueError:
            self._record(step, Outcome.ERROR, f"{step.args[0]!r} is not a number")
            return
        if not 0 < seconds <= 600:
            self._record(step, Outcome.ERROR, "the wait must be 1 to 600 seconds")
            return
        device = selected_device(self._window) or ""
        if not device:
            self._record(
                step,
                Outcome.FAIL,
                "no drive is selected, so there is nothing to ask about",
            )
            return
        window = self._window

        def rip_running() -> bool:
            return getattr(window, "_rip_worker", None) is not None

        if rip_running() and not getattr(window, "_rip_cancelled", False):
            self._record(
                step,
                Outcome.FAIL,
                "a rip is reading the disc now and was not cancelled; this step "
                "asks after a rip has been cancelled or has ended",
            )
            return
        answer: dict[str, bool | None] = {}
        done = threading.Event()
        started_at = time.monotonic()
        #: Seconds the cancelled rip took to end, once it has (None: not yet).
        rip_ended_after: list[float] = []
        #: The early watch's answer and when it came (S18): `(released, seconds)`.
        first_free: list[tuple[bool | None, float]] = []

        def watch() -> None:  # on its own thread: no Qt here
            try:
                released = reader_release.await_reader_released(device, wait_s=seconds)
            except Exception:  # noqa: BLE001 — never raises: a watch that fails is no answer
                log.exception("expect-drive-free could not watch %s", device)
                released = None
            first_free.append((released, time.monotonic() - started_at))

        def ask(wait_s: float) -> None:  # on its own thread: no Qt here
            try:
                answer["released"] = reader_release.await_reader_released(
                    device, wait_s=wait_s
                )
            except Exception:  # noqa: BLE001 — never raises: an ask that fails is no answer
                log.exception("expect-drive-free could not ask about %s", device)
                answer["released"] = None
            finally:
                done.set()

        def start_asking() -> None:
            waited = time.monotonic() - started_at
            rip_ended_after.append(waited)
            threading.Thread(
                target=ask,
                args=(max(1.0, seconds - waited),),
                name="expect-drive-free",
                daemon=True,
            ).start()

        def landed() -> bool:  # on the GUI thread, from the runner's tick
            if not rip_ended_after:
                if rip_running():
                    return False  # the cancelled rip is still ending
                start_asking()
                return False
            if not done.is_set():
                return False
            ended = worker_and_reader_words(
                device, rip_ended_after[0], watched, list(first_free)
            )
            released = answer.get("released")
            if released is True:
                self._deadline_outcome = Outcome.PASS
                self._deadline_detail = (
                    f"{ended}nothing holds {device} (fuser -s answered: free)"
                )
            elif released is False:
                self._deadline_outcome = Outcome.FAIL
                self._deadline_detail = (
                    f"{ended}something still holds {device} {seconds:.0f}s after this "
                    "step began: a reader the cancel did not stop, so the next rip "
                    "would share the drive"
                )
            else:
                self._deadline_outcome = Outcome.INFO
                self._deadline_detail = (
                    f"{ended}not determined: fuser gave no answer about {device} "
                    "(missing or timed out); this is not a pass, and not a finding "
                    "about the drive"
                )
            return True

        watched = rip_running()
        if watched:  # a cancelled rip still ending: watch the drive meanwhile
            threading.Thread(
                target=watch, name="expect-drive-free-watch", daemon=True
            ).start()
        else:
            start_asking()
        self._arm_deadline(step, seconds + _GRACE_S, landed)
        self._deadline_timeout_detail = (
            f"the cancelled rip's worker did not end, or the check about {device} "
            f"did not answer, within {seconds + _GRACE_S:.0f}s"
        )


def worker_and_reader_words(
    device: str,
    worker_ended_s: float,
    watched: bool,
    first_free: list[tuple[bool | None, float]],
) -> str:
    """The two times S18 asks for, said apart, as the detail's opening. Pure.

    ``worker_ended_s`` is when the cancelled rip's worker ended, from the step's
    start; ``watched`` whether the early watch ran (a rip was still ending when
    the step began); ``first_free`` its answer, empty while it still watches.
    """
    if not watched:
        return ""
    from platterpus.workers.rip_worker import cancelled_log_wait_s

    words = (
        f"the cancelled rip's worker ended {worker_ended_s:.0f}s after this step "
        "began (the worker also waits for the ripper's log to settle, up to "
        f"{cancelled_log_wait_s():.0f}s, so this is not when the reader let go); "
    )
    if not first_free:
        return words + (
            f"fuser, watching {device} from this step's start, had not found it "
            "free by then; "
        )
    released, at = first_free[0]
    if released is True:
        return (
            words + f"fuser first found {device} free {at:.0f}s after this step began; "
        )
    if released is False:
        return words + (f"fuser found {device} held throughout its watch ({at:.0f}s); ")
    return words + f"fuser could not say whether {device} was held while it ended; "
