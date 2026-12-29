# SPDX-License-Identifier: GPL-3.0-only
"""`speed-check`: Set up drive's reading-speed check from a script (TASKS R457).

Through a real `ScriptRunner` and cyanrip's own backend, with a pretend drive answering
the argvs, so what is tested is what a run does: the reads happen off the GUI thread,
each part is shown as it starts, whatever is found is INFO, stopping the run ends the
read, and nothing is saved with the drive.
"""

from __future__ import annotations

import threading
from typing import Any

import pytest
from pretend_speed_drive import PretendDrive
from test_speed_check_step import _Backend
from test_uiscript_rip_verbs import _DrivePicker, _step_outcome, _window

from platterpus.adapters import speed_check_probe
from platterpus.adapters.rip_backend import ProbeCancelled
from platterpus.adapters.speed_check_probe import SpeedCheckReading
from platterpus.uiscript import speed_check_verbs
from platterpus.uiscript.report import Outcome
from platterpus.uiscript.runner import ScriptRunner
from platterpus.uiscript.script import parse
from platterpus.workers.speed_check_step import SpeedStep

pytest.importorskip("PySide6.QtWidgets")
pytestmark = pytest.mark.usefixtures("qapp")


def _runner(
    monkeypatch: pytest.MonkeyPatch, drive: PretendDrive, **window: Any
) -> tuple[ScriptRunner, _Backend, list[int]]:
    """A runner whose window has cyanrip's backend over ``drive``."""
    backend = _Backend()
    backend.drive = drive
    threads: list[int] = []

    def run_capture(*args: Any, **kwargs: Any) -> tuple[int, str]:
        threads.append(threading.get_ident())
        return drive.run_capture(*args, **kwargs)

    monkeypatch.setattr(speed_check_probe, "run_capture", run_capture)
    win = _window(drive_picker=_DrivePicker("/dev/sr1"), **window)
    win._backend = backend
    return ScriptRunner(win), backend, threads


@pytest.mark.parametrize(
    ("obeys", "words"),
    [(True, "reads slower when asked: yes"), (False, "reads slower when asked: no")],
)
def test_what_the_drive_does_is_gathered_and_never_judged(
    qapp: Any,
    process_until: Any,
    monkeypatch: pytest.MonkeyPatch,
    obeys: bool,
    words: str,
) -> None:
    drive = PretendDrive(own_x=30.0, obeys=obeys)
    runner, _backend, threads = _runner(monkeypatch, drive)
    shown: list[str] = []
    runner.announced.connect(shown.append)
    step = _step_outcome(runner, qapp, process_until, "speed-check")
    assert step.outcome is Outcome.INFO, step.detail
    assert words in step.detail and "Not saved with the drive" in step.detail
    assert threads and threading.get_ident() not in threads, "read on the GUI thread"
    assert all("/dev/sr1" in argv for argv in drive.argvs), "another drive was read"
    # Each part, as it started, with how far in it was.
    parts = [line for line in shown if "reading speed" in line]
    assert len(parts) >= 3 and "s in)" in parts[0], shown


def test_a_disc_that_cannot_settle_it_says_why(
    qapp: Any, process_until: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner, _backend, _threads = _runner(monkeypatch, PretendDrive(lengths=(60.0,)))
    step = _step_outcome(runner, qapp, process_until, "speed-check")
    assert step.outcome is Outcome.INFO
    assert "not determined: " in step.detail


def test_a_rip_that_is_reading_is_not_disturbed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runner, backend, _threads = _runner(
        monkeypatch, PretendDrive(), rip_worker=object()
    )
    runner._execute(parse("speed-check")[0])
    step = runner._report.steps[-1]
    assert step.outcome is Outcome.FAIL and "wait-for-rip" in step.detail
    assert backend.ran == []


def test_with_no_drive_or_a_ripper_that_cannot_there_is_nothing_to_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    runner, backend, _threads = _runner(monkeypatch, PretendDrive())
    monkeypatch.setattr(backend, "supports_speed_check", lambda: False)
    runner._execute(parse("speed-check")[0])
    step = runner._report.steps[-1]
    assert step.outcome is Outcome.INFO and "not measured" in step.detail
    runner._window._drive_picker = _DrivePicker("")  # type: ignore[attr-defined]  # the stand-in window's own field
    runner._execute(parse("speed-check")[0])
    assert runner._report.steps[-1].outcome is Outcome.ERROR
    assert backend.ran == []


class _Reading(_Backend):
    """A check that is in the middle of a read until it is told to stop."""

    def __init__(self) -> None:
        super().__init__()
        self.reading = threading.Event()
        self.killed = threading.Event()
        self.asked_to_stop = False

    def check_read_speed(
        self, device: str, on_step: Any, should_stop: Any
    ) -> SpeedCheckReading:
        self.reading.set()
        self.killed.wait(10)
        self.asked_to_stop = should_stop()
        raise ProbeCancelled("the speed check was stopped")

    def cancel_setup(self) -> None:
        self.killed.set()


def test_stopping_the_run_ends_the_read_and_starts_no_other(
    qapp: Any, process_until: Any
) -> None:
    """CLAUDE.md rule 9: abandoning the helper is safe only once its child is dead."""
    backend = _Reading()
    win = _window(drive_picker=_DrivePicker("/dev/sr1"))
    win._backend = backend
    runner = ScriptRunner(win)
    emitted: list[Any] = []
    runner.finished.connect(emitted.append)
    runner.start(parse("speed-check\nlog after"), source="speed-check\nlog after")
    assert process_until(backend.reading.is_set)
    runner.stop()
    assert process_until(lambda: bool(emitted))
    assert backend.killed.wait(5), "the run ended and the drive was left reading"
    assert process_until(lambda: backend.asked_to_stop), "the next read would start"


def test_out_of_time_stops_the_read_and_stays_info(
    qapp: Any, process_until: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(speed_check_verbs, "SPEED_CHECK_WAIT_S", 0.2)
    backend = _Reading()
    win = _window(drive_picker=_DrivePicker("/dev/sr1"))
    win._backend = backend
    step = _step_outcome(ScriptRunner(win), qapp, process_until, "speed-check")
    assert step.outcome is Outcome.INFO, step.detail
    assert "was stopped; not determined" in step.detail
    assert backend.killed.is_set()


def test_the_line_for_a_check_that_never_ran_says_not_determined() -> None:
    assert "stopped" in speed_check_verbs.step_words(SpeedStep(stopped=True))
    line = speed_check_verbs.step_words(SpeedStep(error="no such binary"))
    assert "no such binary" in line and "not determined" in line
    assert speed_check_verbs.SPEED_CHECK_WAIT_S > speed_check_probe.CHECK_TIMEOUT_S
