"""``record-kernel-log`` and ``cycle-tray``: what else could move the drive's cap (R254, R255).

The owner's answers of 2026-12-02 to the fork's round 44 lap 1 S17: *"All three
kinds (Recommended)"* of step, and journalctl *"Yes, read-only, optional
(Recommended)"*.

* ``record-kernel-log <label>`` reads this boot's kernel messages about the drive
  since the run began (`platterpus.kernel_log`): a SATA reset or a step-down
  between two probes would explain a cap neither side commanded. INFO always,
  with the lines' head and tail in the detail and every line in the run folder's
  ``kernel<label>.txt``; "not read" (no journalctl, no permission) is said, and
  is not a pass.
* ``cycle-tray [times]`` opens and closes the tray with the disc in, and waits
  for the drive to report the disc again (`platterpus.drive_tray`), so a probe
  after it shows whether reloading the disc resets the cap. INFO for each cycle
  that worked; FAIL when the tray would not open or close, because the steps
  after it then measure a drive the script did not set up.

Both run on a daemon thread and the step waits through the runner's deadline,
whose check reads the thread's answer when it lands: no Qt on the thread, and the
GUI thread never blocks on a process (`CLAUDE.md`: never block the GUI thread).
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import TYPE_CHECKING, Any

from platterpus.uiscript.report import Outcome

if TYPE_CHECKING:
    from collections.abc import Callable

    from PySide6.QtWidgets import QWidget

    from platterpus.drive_tray import TrayCycle
    from platterpus.uiscript.report import RunReport
    from platterpus.uiscript.script import Step

log = logging.getLogger(__name__)

#: The most tray cycles one step may ask for.
MAX_TRAY_CYCLES: int = 5
#: ``cycle-tray``'s last argument, when a tray that will not open is a measurement.
HELD_IS_MEASURED: str = "held-is-measured"


def tray_held_outcome(cycles: list[TrayCycle], said: str) -> tuple[Outcome, str]:
    """``cycle-tray … held-is-measured``'s grade. Pure; never raises.

    After a rip that held the tray with ``--lock-tray`` was SIGKILLed, cyanrip
    sent no release (the fork's round 44 lap 3 S18: SIGKILL sends nothing), and
    what the drive and kernel do then is theirs (HW-26). So a tray that will not
    OPEN is recorded as INFO, a measurement of that. A tray that opened and will
    not CLOSE is still a FAIL: the disc is out and nothing after it measures the
    drive the script set up.
    """
    if any(c.opened and not c.closed for c in cycles):
        return Outcome.FAIL, said
    if any(not c.opened for c in cycles):
        # R267: asking for the lock is not holding it (every rip of the owner's
        # 2026-12-04 run printed `Tray lock: not held: ...`), so the line names
        # where to read whether it held, and never says it did.
        return Outcome.INFO, (
            f"{said}. The tray stayed shut: recorded as a measurement, not a "
            "failure. Whether a lock is the cause is in the SIGKILLed rip's own "
            "Tray lock: row: held, and SIGKILL sent no release (the fork's HW-26); "
            "not held, and the lock is not the cause"
        )
    return Outcome.INFO, said


class DriveStateVerbsMixin:
    """``record-kernel-log <label>`` and ``cycle-tray [times]``."""

    if TYPE_CHECKING:
        _window: QWidget
        _report: RunReport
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

        def _ensure_artifact_dir(self) -> Path | None: ...

    def _off_thread(
        self,
        step: Step,
        name: str,
        work: Callable[[], Any],
        land: Callable[[Any], tuple[Outcome, str]],
        bound_s: float,
    ) -> None:
        """Run ``work`` on a daemon thread; the step resolves with ``land(result)``."""
        result: dict[str, Any] = {}
        done = threading.Event()

        def run() -> None:  # on its own thread: no Qt here
            try:
                result["value"] = work()
            except Exception as exc:  # noqa: BLE001 — a failed ask is reported, never raised
                log.exception("%s failed", name)
                result["error"] = repr(exc)
            finally:
                done.set()

        def landed() -> bool:  # on the GUI thread, from the runner's tick
            if not done.is_set():
                return False
            if "error" in result:
                self._deadline_outcome = Outcome.ERROR
                self._deadline_detail = f"{name} faulted: {result['error']}"
            else:
                self._deadline_outcome, self._deadline_detail = land(
                    result.get("value")
                )
            return True

        threading.Thread(target=run, name=name, daemon=True).start()
        self._arm_deadline(step, bound_s, landed)
        self._deadline_timeout_detail = f"{name} did not answer within {bound_s:.0f}s"

    def _do_record_kernel_log(self, step: Step) -> None:
        from platterpus import drive_speed_state, kernel_log
        from platterpus.drive_speed_compare import utc
        from platterpus.uiscript.offset_grading import selected_device

        label = step.args[0]
        device = selected_device(self._window) or ""
        port = drive_speed_state.link_state(device).port
        since = utc(self._report.started_at).timestamp()

        def work() -> kernel_log.JournalRead:
            return kernel_log.read_journal(since, port, device)

        def land(read: kernel_log.JournalRead) -> tuple[Outcome, str]:
            # The folder is asked for HERE, when the text is in hand: one taken
            # when the step started may have left since (TASKS R436).
            folder = self._ensure_artifact_dir()
            text = "".join(f"{line.at} {line.message}\n" for line in read.lines)
            unsaved = "" if folder is not None else "its folder could not be made"
            if folder is not None:
                try:
                    (folder / f"kernel{label}.txt").write_text(
                        f"# {' '.join(read.argv)}\n# exit: {read.exit_code}\n"
                        f"# problem: {read.problem or 'none'}\n{text}",
                        encoding="utf-8",
                    )
                except OSError as exc:
                    unsaved = repr(exc)
            if unsaved:
                # The capture is the evidence, so what no file holds the
                # transcript does. It used to end the step on a bare fault.
                log.error("cannot write kernel%s.txt: %s", label, unsaved)
                unsaved = f"\nkernel{label}.txt could not be saved ({unsaved}):\n{text}"
            about = f"about {port or 'the drive'} and {device or 'no device'}"
            if read.problem and not read.lines:
                return (
                    Outcome.INFO,
                    f"{label}: kernel log not read ({read.problem}); this is not a "
                    f"pass{unsaved}",
                )
            return Outcome.INFO, (
                f"{label}: {len(read.lines)} kernel line(s) {about} since the run "
                f"began: {kernel_log.describe(list(read.lines))}"
                + (f" ({read.problem})" if read.problem else "")
                + unsaved
            )

        self._off_thread(
            step, "record-kernel-log", work, land, kernel_log.JOURNAL_TIMEOUT_S + 10
        )

    def _do_cycle_tray(self, step: Step) -> None:
        from platterpus import drive_tray
        from platterpus.uiscript.offset_grading import selected_device

        args = list(step.args)
        # `held-is-measured` (round 44, drivecap.txt section G): a tray that will
        # not OPEN is a measurement, not a failure; see `tray_held_outcome`.
        measured = bool(args) and args[-1] == HELD_IS_MEASURED
        if measured:
            args.pop()
        try:
            times = int(args[0]) if args else 1
        except ValueError:
            self._record(step, Outcome.ERROR, f"{args[0]!r} is not a whole number")
            return
        if not 1 <= times <= MAX_TRAY_CYCLES:
            self._record(
                step, Outcome.ERROR, f"cycle the tray 1 to {MAX_TRAY_CYCLES} times"
            )
            return
        device = selected_device(self._window) or ""
        if not device:
            self._record(step, Outcome.FAIL, "no drive is selected")
            return
        if getattr(self._window, "_rip_worker", None) is not None:
            self._record(
                step, Outcome.FAIL, "a rip is reading the disc; the tray stays shut"
            )
            return

        def work() -> list[drive_tray.TrayCycle]:
            cycles: list[drive_tray.TrayCycle] = []
            for _ in range(times):
                cycles.append(drive_tray.cycle(device))
                if cycles[-1].problem:
                    break
            return cycles

        def land(cycles: list[drive_tray.TrayCycle]) -> tuple[Outcome, str]:
            said = [
                f"cycle {n}: disc back after {c.ready_after_s}s"
                if not c.problem
                else f"cycle {n}: {c.problem}"
                for n, c in enumerate(cycles, 1)
            ]
            failed = any(not (c.opened and c.closed) for c in cycles)
            if measured:
                return tray_held_outcome(cycles, "; ".join(said))
            return (Outcome.FAIL if failed else Outcome.INFO), "; ".join(said)

        bound = times * (
            drive_tray.OPEN_FOR_S
            + drive_tray.READY_WITHIN_S
            + 2 * drive_tray.EJECT_TIMEOUT_S
        )
        self._off_thread(step, "cycle-tray", work, land, bound + 10)
