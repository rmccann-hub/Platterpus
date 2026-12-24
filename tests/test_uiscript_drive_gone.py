"""A run whose drive has gone waits for it, then stops in one sentence (R419).

The real runner, ticked by hand on a clock the test moves, against the kernel
question the product asks (`drive_presence.read_presence`) over an invented
`/dev` and `/sys/block`. The last test runs it on the real window.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from conftest import stop_window_threads
from PySide6.QtWidgets import QApplication
from test_drive_gone_window import _PIONEER, _Backend, _Computer
from test_ui_main_window import _FakeMb, _make_window
from test_uiscript_rip_verbs import _DrivePicker, _window

from platterpus import drive_presence, drive_profiles
from platterpus.drive_media import DISC, UNAVAILABLE
from platterpus.drive_presence import (
    GONE,
    NOT_DETERMINED,
    PRESENT,
    DrivePresence,
    KnownDrive,
    read_presence,
)
from platterpus.drive_watch import DriveWatch
from platterpus.uiscript import drive_gone_stop
from platterpus.uiscript.drive_gone_stop import DRIVE_RETURN_WAIT_S, SETTLE_WAIT_S
from platterpus.uiscript.report import Outcome, RunReport
from platterpus.uiscript.run_notice import YOUR_TURN
from platterpus.uiscript.runner import ScriptRunner
from platterpus.uiscript.script import parse

#: A step that fails on the stand-in window, and two that cannot.
_FAILS = "expect-status the text no status line ever shows"
_SCRIPT = f"{_FAILS}\nlog one\nlog two"


class _Scan:
    """The window's `_disc_info_thread`, as far as the runner reads it."""

    def __init__(self) -> None:
        self.running = False

    def isRunning(self) -> bool:  # Qt spelling
        return self.running


class _Run:
    """A runner on the stand-in window, one tick at a time."""

    def __init__(self, computer: _Computer, monkeypatch: pytest.MonkeyPatch) -> None:
        self.computer = computer
        self.device = computer.plug("sr0", _PIONEER)
        self.window: Any = _window(drive_picker=_DrivePicker(self.device))
        self.window._disc_info_thread = _Scan()
        self.asked_on: list[threading.Thread] = []
        self.answers: Callable[[str], DrivePresence] = lambda device: read_presence(
            device, computer.block
        )
        self.window._drive_presence_probe = self._probe
        self.window._drive_watch = DriveWatch()
        self.window._drive_watch.select(
            KnownDrive(self.device, "PIONEER BD-RW BDR-209D", "vm:x"), PRESENT, []
        )
        self.now = 1000.0
        monkeypatch.setattr(
            drive_gone_stop, "time", SimpleNamespace(monotonic=lambda: self.now)
        )
        self.runner = ScriptRunner(self.window)
        self.finished: list[RunReport] = []
        self.said: list[str] = []
        self.runner.finished.connect(self.finished.append)
        self.runner.announced.connect(self.said.append)

    def _probe(self, device: str) -> DrivePresence:
        self.asked_on.append(threading.current_thread())
        return self.answers(device)

    def start(self, script: str = _SCRIPT) -> None:
        self.runner.start(parse(script))

    def tick(self, times: int = 1, seconds: float = 0.12) -> None:
        for _ in range(times):
            if not self.runner.running:
                return  # as the real timer: an ended run is not ticked
            self.now += seconds
            self.runner._tick()
            ask = self.runner._drive_ask
            if ask is not None:
                ask.done.wait(5.0)

    def ran(self) -> list[str]:
        """The steps that ran (or were recorded), by source and outcome."""
        return [f"{s.source} {s.outcome.value}" for s in self.runner._report.steps]


@pytest.fixture
def run(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[_Run]:
    made = _Run(_Computer(tmp_path), monkeypatch)
    yield made
    made.runner._timer.stop()


def test_a_drive_that_stays_gone_stops_the_run_in_one_sentence(run: _Run) -> None:
    run.start()
    run.computer.unplug("sr0")
    run.tick()
    # Held: no later step starts, and no stop, for the whole ten minutes.
    run.tick(119, seconds=5.0)
    assert len(run.ran()) == 1 and not run.finished, run.ran()
    # Asking takes one tick and reading the answer another, so the look that ends
    # it can land three ticks past the ten minutes at these five-second ticks.
    run.tick(5, seconds=5.0)
    (report,) = run.finished
    assert report.ended_reason == (
        f"the drive PIONEER BD-RW BDR-209D ({run.device}) has been gone for 10 "
        "minutes, so no later step could be tested; check its power and its cable, "
        "then start the test again"
    )
    assert ". " not in report.ended_reason, "more than one sentence"
    assert [s.outcome for s in report.steps] == [
        Outcome.FAIL,
        Outcome.BLOCKED,
        Outcome.BLOCKED,
    ]
    assert not run.runner.running and not report.ok


def test_the_stopped_run_still_has_something_to_pack(run: _Run) -> None:
    """The session packs a bundle unless the run produced nothing: this script
    reads no disc, so without the drive's own reason it would pack none."""
    run.start()
    run.tick(12)
    assert run.finished[0].produced_no_artifacts()
    run.finished.clear()
    run.start()
    run.computer.unplug("sr0")
    run.tick(125, seconds=5.0)
    assert run.finished and not run.finished[0].produced_no_artifacts()


def test_a_drive_that_comes_back_lets_the_run_go_on(run: _Run) -> None:
    run.start()
    run.computer.unplug("sr0")
    run.tick(60, seconds=5.0)
    assert len(run.ran()) == 1
    run.computer.plug("sr0", _PIONEER)
    run.tick(8, seconds=5.0)
    (report,) = run.finished
    assert report.ended_reason == ""
    outcomes = [s.outcome for s in report.steps]
    assert outcomes == [Outcome.FAIL, Outcome.INFO, Outcome.PASS, Outcome.PASS]
    told = report.steps[1].detail
    assert "was gone for" in told and f"came back as {run.device}" in told


def test_a_drive_back_just_before_the_end_of_the_wait_is_not_stopped(
    run: _Run,
) -> None:
    run.start()
    run.computer.unplug("sr0")
    run.tick(119, seconds=5.0)
    run.computer.plug("sr0", _PIONEER)
    run.tick(20, seconds=5.0)
    assert run.finished and run.finished[0].ended_reason == ""


@pytest.mark.parametrize("state", ["running", "blocked", "quiesce", "created"])
def test_a_drive_that_is_only_slow_or_busy_never_holds_the_run(
    run: _Run, state: str
) -> None:
    """**The false stop is the one to avoid.** Forty steps fail, hours apart, on a
    drive Linux still lists: slow, busy, opening its tray or wanting a disc."""
    (run.computer.block / "sr0" / "device" / "state").write_text(state + "\n")
    (run.computer.dev / "sr0").chmod(0)  # and nothing may open it
    run.start("\n".join([_FAILS] * 40))
    run.tick(130, seconds=1800.0)
    (report,) = run.finished
    assert report.ended_reason == ""
    assert [s.outcome for s in report.steps] == [Outcome.FAIL] * 40
    assert run.said == [], "nobody was asked to look at the cable"


def test_an_answer_that_cannot_be_had_never_holds_the_run(run: _Run) -> None:
    run.answers = lambda _device: DrivePresence(NOT_DETERMINED, "no /sys here")
    run.start()
    run.tick(12, seconds=600.0)
    assert run.finished and run.finished[0].ended_reason == ""


def test_an_answer_lost_during_the_wait_ends_it_without_a_stop(run: _Run) -> None:
    """Gone, and then nothing can be asked any more: the run goes on."""
    run.start()
    run.computer.unplug("sr0")
    run.tick(10, seconds=5.0)
    run.answers = lambda _device: DrivePresence(NOT_DETERMINED, "no /sys any more")
    run.tick(130, seconds=5.0)
    assert run.finished and run.finished[0].ended_reason == ""


def test_a_question_that_never_returns_does_not_hold_the_run(run: _Run) -> None:
    never = threading.Event()

    def hangs(_device: str) -> DrivePresence:
        never.wait(20.0)
        return DrivePresence(GONE, "too late to count")

    run.answers = hangs
    run.start()
    run.runner._tick()  # the failing step
    run.runner._tick()  # the question starts, and hangs
    assert run.runner._drive_ask is not None
    run.now += 29.0
    run.runner._tick()
    assert len(run.ran()) == 1
    run.now += 2.0
    run.runner._tick()  # given up on, and the next step runs
    never.set()
    assert run.ran()[1:] == ["log one pass"]


def test_a_fault_in_the_check_itself_never_holds_or_floods_the_run(
    run: _Run, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The tick catches what it raises, records it, and ticks again: unguarded,
    this wrote one ERROR per tick for ever and no later step ran."""

    def broken(*_: object) -> str:
        raise RuntimeError("the picker is gone")

    monkeypatch.setattr(drive_gone_stop, "selected_device", broken)
    run.start()
    run.tick(10)
    assert run.finished, run.ran()
    assert [s.outcome for s in run.finished[0].steps] == [
        Outcome.FAIL,
        Outcome.PASS,
        Outcome.PASS,
    ]


def test_a_drive_this_session_never_saw_is_not_asked_about(run: _Run) -> None:
    run.window._drive_watch = DriveWatch()
    run.computer.unplug("sr0")
    run.start()
    run.tick(6, seconds=600.0)
    assert run.asked_on == []
    assert run.finished and run.finished[0].ended_reason == ""


def test_the_question_is_not_asked_on_the_gui_thread(run: _Run) -> None:
    run.start()
    run.tick(6)
    assert run.asked_on and threading.main_thread() not in run.asked_on


@pytest.mark.parametrize(
    ("line", "outcome", "asks"),
    [
        ("cyanrip -I -d (device)", Outcome.PASS, True),  # passes on any exit code
        ("cyanrip -I -d (device)", Outcome.INFO, True),
        ("rescan", Outcome.PASS, True),  # passes on a read that failed
        ("wait-for-rip 600", Outcome.PASS, True),
        ("album Anything", Outcome.FAIL, True),
        ("album Anything", Outcome.ERROR, True),
        ("album Anything", Outcome.PASS, False),
        ("cyanrip -I -d (device)", Outcome.BLOCKED, False),  # it never ran
        ("rescan", Outcome.SKIPPED, False),
    ],
)
def test_which_steps_are_worth_the_question(
    run: _Run, line: str, outcome: Outcome, asks: bool
) -> None:
    run.runner._record(parse(line)[0], outcome, "as the test says")
    assert run.runner._drive_look_due is asks


def test_a_sweep_step_that_failed_asks_too(run: _Run) -> None:
    """A sweep's failures are recorded as observations; the drive is as gone."""
    run.runner._tier = 4
    run.runner._record(parse("album Anything")[0], Outcome.FAIL, "as the test says")
    assert run.runner._report.steps[-1].outcome is Outcome.INFO
    assert run.runner._drive_look_due


def test_the_run_waits_for_the_returned_drives_disc_read(run: _Run) -> None:
    """Two readers on one drive is what the wait avoids; it is bounded too."""
    run.start()
    run.computer.unplug("sr0")
    run.tick(10, seconds=5.0)
    run.window._disc_info_thread.running = True
    run.computer.plug("sr0", _PIONEER)
    run.tick(20, seconds=5.0)
    assert len(run.ran()) == 1, "a step started beside the window's own read"
    run.tick(1, seconds=SETTLE_WAIT_S)
    run.tick(3)
    assert run.finished and run.finished[0].ended_reason == ""


def test_the_person_is_told_what_the_run_waits_for(run: _Run) -> None:
    run.start()
    assert run.runner.current_notice() is None
    run.computer.unplug("sr0")
    run.tick(3, seconds=5.0)
    notice = run.runner.current_notice()
    assert notice is not None and notice.kind == YOUR_TURN
    assert notice.title == "Your turn: check the drive's power and cable"
    assert "stops in 10 min" in notice.body and "BDR-209D" in notice.body
    first = notice.key
    run.tick(60, seconds=5.0)
    later = run.runner.current_notice()
    assert later is not None and "stops in 5 min" in later.body
    assert later.key == first, "one desktop notification, not one a second"
    (said,) = run.said
    assert said.startswith("⚠ ") and "waits up to 10 minutes" in said
    run.computer.plug("sr0", _PIONEER)
    run.tick(8, seconds=5.0)
    assert run.runner.current_notice() is None


def test_a_new_run_starts_with_nothing_held(run: _Run) -> None:
    run.start()
    run.computer.unplug("sr0")
    run.tick(10, seconds=5.0)
    run.runner.stop("stopped by the test")
    assert run.runner._drive_hold is None
    run.computer.plug("sr0", _PIONEER)
    run.finished.clear()
    run.start("log one")
    run.tick(3)
    assert run.finished and run.finished[0].ended_reason == ""


def test_the_wait_is_far_past_the_kernels_own_patience() -> None:
    """Shortening it is a decision about false stops; the reason is beside it."""
    assert DRIVE_RETURN_WAIT_S >= 5 * 60


def test_on_the_real_window_the_run_follows_the_drive_to_its_new_name(
    qapp: QApplication,
    process_until: Callable[..., bool],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both halves together: the drive drops, comes back as `sr1`, the window
    takes it back and reads its disc, and only then does the next step run."""
    computer = _Computer(tmp_path)
    old = computer.plug("sr0", _PIONEER)
    monkeypatch.setattr(
        drive_presence,
        "read_drive_identity",
        lambda device: drive_profiles.read_drive_identity(device, computer.block),
    )
    monkeypatch.setattr(drive_gone_stop, "LOOK_EVERY_S", 0.05)
    backend = _Backend(computer)
    window = _make_window(qapp, backend=backend, mb_client=_FakeMb())
    try:
        monkeypatch.setattr(window, "open_unknown_album_dialog", lambda: False)
        window._disc_status_probe = lambda device: (
            DISC if Path(device).exists() else UNAVAILABLE
        )
        window._drive_presence_probe = lambda device: read_presence(
            device, computer.block
        )
        window._drive_picker.populate(backend._real.list_drives())
        assert process_until(lambda: window._current_disc_id == "the-disc")
        window._media_poll_timer.setInterval(40)
        runner = ScriptRunner(window)
        runner._timer.setInterval(10)
        reports: list[RunReport] = []
        runner.finished.connect(reports.append)
        computer.unplug("sr0")
        runner.start(parse(f"{_FAILS}\nlog after"))
        assert process_until(lambda: runner._drive_hold is not None)
        new = computer.plug("sr1", _PIONEER)
        assert process_until(lambda: bool(reports), timeout=15.0)
        assert reports[0].ended_reason == ""
        assert window._drive_picker.current_device() == new != old
        assert backend.disc_info_calls[-1] == new
        # The window's read of the returned drive ended before the next step ran.
        assert window._current_disc_id == "the-disc"
        assert f"came back as {new}" in reports[0].steps[1].detail
        assert reports[0].steps[2].outcome is Outcome.PASS
    finally:
        stop_window_threads(window)
        window.deleteLater()
