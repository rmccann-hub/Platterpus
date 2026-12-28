# SPDX-License-Identifier: GPL-3.0-only
r"""The `cyanrip` script verb, which is the one that runs a real subprocess.

**Why this file exists at all.** The verb was written to call ``run_capture``
inline, on the GUI thread, with a 300-second timeout and a docstring arguing the
block was acceptable *here specifically*. That is the exact shape ``CLAUDE.md``
refuses — a comment where a check belongs — and the cost is concrete: an
unattended batch that runs ``cyanrip -x`` against a wedged drive freezes the
window for five minutes, which is indistinguishable from the hang the whole
feature was built to diagnose. It now runs on a daemon thread and the tick polls
it.

**The revert check.** Every test below fails if the work moves back onto the GUI
thread, because each one asserts something only an *asynchronous* implementation
can satisfy: that the first tick returns while the command is still running, and
that a stop mid-flight kills the child rather than waiting for it. An inline
implementation cannot pass `test_the_first_tick_returns_before_the_command_does`
— it would not return until the fake had slept.

**What the stand-in does that the real thing does not** (``CLAUDE.md``): the
fake ``run_capture`` sleeps on an :class:`threading.Event` instead of spawning a
child, so nothing here proves the *kill* reaches a real process. What it does
prove is the runner's half — that a kill is requested, that the step is recorded
once and only once, and that a never-returning command is reported as an
unreapable child rather than stranding the batch. The kill's effect on a real
child is ``KillableCommand``'s own tested behaviour, and, for the verb's own
slot (TASKS R371), :class:`TestTheVerbHasASlotOfItsOwn`'s, which runs a real
stand-in child.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from conftest import supply_round_state
from PySide6.QtWidgets import QApplication, QWidget

from platterpus.config import Config
from platterpus.uiscript import runner as runner_mod
from platterpus.uiscript.report import Outcome
from platterpus.uiscript.script import parse


def _window_with_rips_folder(rips: str) -> QWidget:
    """A bare top-level carrying the ONE setting the verb reads: the rips folder.

    Deliberately a real :class:`Config` on ``_config``, the attribute the real
    window carries, rather than a stand-in object: the verb reads
    ``output_dir`` off it exactly as it reads it off `MainWindow`.
    """
    widget = QWidget()
    widget._config = Config(output_dir=rips)  # type: ignore[attr-defined]  # the window's settings slot, as MainWindow has it
    return widget


@pytest.fixture
def rips(tmp_path: Path) -> Path:
    """Where the verb must run the ripper. Not created: the verb creates it."""
    return tmp_path / "rips"


@pytest.fixture
def window(qapp: QApplication, rips: Path) -> QWidget:
    """A bare top-level whose only relevant state is its rips folder."""
    del qapp
    return _window_with_rips_folder(str(rips))


def _steps(text: str) -> list[Any]:
    parsed = parse(text)
    assert all(step.ok for step in parsed), [s.error for s in parsed]
    return parsed


class _FakeCapture:
    """Stands in for `run_capture`, and can be released on demand.

    Records the argv it was handed so a test can assert the *real* arguments
    crossed the seam, not just that something ran.
    """

    def __init__(self, result: tuple[int, str] | None = None) -> None:
        self.released: threading.Event = threading.Event()
        self.entered: threading.Event = threading.Event()
        self.calls: list[list[str]] = []
        #: The working folder each call was handed, in call order.
        self.cwds: list[Path | None] = []
        #: The killable slot each call was handed, in call order (TASKS R371).
        self.slots: list[str] = []
        self._result: tuple[int, str] = result or (0, "cyanrip 0.9.4-rc1\n")
        self.raise_riperror: str = ""

    def __call__(
        self,
        tool_name: str,
        binary: str,
        args: list[str],
        *,
        timeout: float,
        stdin_devnull: bool = False,
        cwd: Path | None = None,
        slot: str = "info",
        kill_is_planned: bool = False,
        on_line: Callable[[str], None] | None = None,
    ) -> tuple[int, str]:
        del tool_name, timeout, stdin_devnull, kill_is_planned, on_line
        self.calls.append([binary, *args])
        self.cwds.append(cwd)
        self.slots.append(slot)
        self.entered.set()
        # Bounded so a broken test cannot hang the suite; the assertions below
        # all release it explicitly long before this expires.
        self.released.wait(timeout=30.0)
        if self.raise_riperror:
            from platterpus.adapters.rip_backend import RipError

            raise RipError(self.raise_riperror)
        return self._result


@pytest.fixture
def fake_capture(monkeypatch: pytest.MonkeyPatch) -> _FakeCapture:
    fake = _FakeCapture()
    # The verb imports `run_capture` from the adapter INSIDE the function, so
    # patching the attribute on the module is what the call site actually reads.
    monkeypatch.setattr("platterpus.adapters.rip_backend.run_capture", fake)
    return fake


def _pump(run: runner_mod.ScriptRunner, *, until: float = 5.0) -> None:
    """Tick until the runner stops, bounded. Drives the state machine by hand.

    Calling `_tick` directly rather than spinning the Qt timer keeps the test
    deterministic; the tick is the same method the timer invokes.
    """
    deadline = time.monotonic() + until
    while run.running and time.monotonic() < deadline:
        run._tick()
        time.sleep(0.01)


class TestItDoesNotBlockTheGuiThread:
    def test_the_first_tick_returns_before_the_command_does(
        self, window: QWidget, fake_capture: _FakeCapture
    ) -> None:
        """The whole point. An inline implementation cannot pass this."""
        run = runner_mod.ScriptRunner(window)
        run.start(_steps("cyanrip -N --version"))
        started = time.monotonic()
        # Tick until the helper thread is actually inside the fake — proving the
        # command is in flight — and require that each tick was cheap.
        while not fake_capture.entered.is_set():
            tick_started = time.monotonic()
            run._tick()
            assert time.monotonic() - tick_started < 0.5, (
                "a tick blocked while the command was running — the work is back "
                "on the GUI thread"
            )
            assert time.monotonic() - started < 5.0, "the helper thread never ran"
            time.sleep(0.005)
        # In flight, and nothing recorded yet: the step is still open.
        assert run._pending_cyanrip is not None
        assert not run._report.steps
        fake_capture.released.set()
        _pump(run)
        assert [s.outcome for s in run._report.steps] == [Outcome.PASS]

    def test_the_argv_that_crossed_the_seam_is_the_one_asked_for(
        self, window: QWidget, fake_capture: _FakeCapture
    ) -> None:
        # Not a formality: the async rewrite moved the argv construction and the
        # call into different scopes, which is exactly where an argument gets
        # dropped. `-N` is mandatory (the sanitiser refuses without it).
        run = runner_mod.ScriptRunner(window)
        run.start(_steps("cyanrip -N --version"))
        fake_capture.released.set()
        _pump(run)
        assert len(fake_capture.calls) == 1
        assert fake_capture.calls[0][1:] == ["-N", "--version"]

    def test_the_step_is_recorded_exactly_once(
        self, window: QWidget, fake_capture: _FakeCapture
    ) -> None:
        # A poll loop's classic defect: recording on every tick after completion.
        run = runner_mod.ScriptRunner(window)
        run.start(_steps("cyanrip -N --version\nlog done"))
        fake_capture.released.set()
        _pump(run)
        cyanrip_records = [s for s in run._report.steps if "cyanrip" in s.source]
        assert len(cyanrip_records) == 1

    def test_the_output_and_exit_code_reach_the_transcript(
        self, window: QWidget, fake_capture: _FakeCapture
    ) -> None:
        fake_capture._result = (3, "Ripping errors: 1\n")
        run = runner_mod.ScriptRunner(window)
        run.start(_steps("cyanrip -N --version"))
        fake_capture.released.set()
        _pump(run)
        detail = run._report.steps[0].detail
        assert "exit: 3" in detail
        assert "Ripping errors: 1" in detail
        assert "argv:" in detail

    def test_the_track_block_survives_a_megabyte_of_progress_redraws(
        self, window: QWidget, fake_capture: _FakeCapture
    ) -> None:
        """The 2026-11-03 Full run lost section P3's result to its progress bar.

        Each one-track rip printed about 898 KB of `progress - xx.xx%` lines, and
        the head-and-tail bound kept the banner and the tail and cut the track
        block out. The redraws are folded first, counted and marked, so the CRC
        and the loudness reach the transcript.
        """
        progress = "\n".join(
            f"Ripping track 1, progress - {i / 200:.2f}%, ETA - 10s"
            for i in range(20000)
        )
        block = "Track 1 read with no error reported.\n  EAC CRC32:     B0D122E7"
        output = "\n".join(["cyanrip 0.9.4", progress, block, "x" * 6000])
        assert len(output) > 800_000
        fake_capture._result = (0, output)
        run = runner_mod.ScriptRunner(window)
        run.start(_steps("cyanrip -N --version"))
        fake_capture.released.set()
        _pump(run)
        detail = run._report.steps[0].detail
        assert "B0D122E7" in detail
        assert "19999 earlier redraw(s)" in detail
        assert progress.rsplit("\n", 1)[-1] in detail, "the last state was not kept"


class TestFailurePaths:
    def test_a_riperror_records_a_null_exit_not_a_zero(
        self, window: QWidget, fake_capture: _FakeCapture
    ) -> None:
        """Tri-state: a child that was never reaped has no exit code."""
        fake_capture.raise_riperror = "cyanrip: no such binary"
        run = runner_mod.ScriptRunner(window)
        run.start(_steps("cyanrip -N --version"))
        fake_capture.released.set()
        _pump(run)
        record = run._report.steps[0]
        assert record.outcome is Outcome.ERROR
        assert "exit: null" in record.detail
        assert "no such binary" in record.detail
        assert "exit: 0" not in record.detail

    def test_an_unexpected_exception_in_the_helper_is_reported_not_swallowed(
        self, window: QWidget, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A helper thread that dies silently is a batch that hangs."""

        def boom(*_a: object, **_k: object) -> tuple[int, str]:
            raise ValueError("something the adapter never promised")

        monkeypatch.setattr("platterpus.adapters.rip_backend.run_capture", boom)
        run = runner_mod.ScriptRunner(window)
        run.start(_steps("cyanrip -N --version"))
        _pump(run)
        record = run._report.steps[0]
        assert record.outcome is Outcome.ERROR
        assert "ValueError" in record.detail

    def test_a_command_that_never_returns_is_reported_as_unreapable(
        self,
        window: QWidget,
        fake_capture: _FakeCapture,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The grace path: `run_capture`'s own timeout failed to end the child.

        Shrunk to milliseconds rather than the shipped 320 s — the *behaviour*
        under test is what the runner does when the deadline passes, and a test
        that waited the real duration would never be run.
        """
        killed: list[bool] = []
        monkeypatch.setattr(runner_mod, "CYANRIP_VERB_TIMEOUT_S", 0.05)
        monkeypatch.setattr(runner_mod, "CYANRIP_VERB_GRACE_S", 0.05)
        monkeypatch.setattr(
            "platterpus.adapters.rip_backend.cancel_script_ripper_step",
            lambda: killed.append(True),
        )
        run = runner_mod.ScriptRunner(window)
        run.start(_steps("cyanrip -N --version"))
        _pump(run, until=5.0)
        record = run._report.steps[0]
        assert record.outcome is Outcome.ERROR
        assert "unreapable" in record.detail
        assert "exit: null" in record.detail
        assert killed == [True], "the runner gave up without asking for a kill"
        # And the batch is over rather than stranded.
        assert not run.running
        fake_capture.released.set()


class TestStopWhileInFlight:
    def test_stopping_kills_the_child_and_records_the_open_step(
        self,
        window: QWidget,
        fake_capture: _FakeCapture,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """`stop()` must not silently drop a running command.

        A cancel that only forgets is the false promise ``CLAUDE.md`` names by
        that phrase; and a transcript missing the step that was running when the
        user hit Stop reads as a batch that never reached it.
        """
        killed: list[bool] = []
        monkeypatch.setattr(
            "platterpus.adapters.rip_backend.cancel_script_ripper_step",
            lambda: killed.append(True),
        )
        run = runner_mod.ScriptRunner(window)
        run.start(_steps("cyanrip -N --version\nlog never reached"))
        while not fake_capture.entered.is_set():
            run._tick()
            time.sleep(0.005)
        run.stop("stopped by the user")
        assert killed == [True], "stop() did not kill the in-flight child"
        outcomes = [s.outcome for s in run._report.steps]
        # The open command is an ERROR; the step after it is BLOCKED (prevented —
        # it never got to run), not passed. Was SKIPPED before round 18's rename.
        assert outcomes == [Outcome.ERROR, Outcome.BLOCKED]
        assert "still running" in run._report.steps[0].detail
        assert run._report.ended_reason
        fake_capture.released.set()

    def test_stopping_a_ripper_call_frees_its_drive(
        self,
        window: QWidget,
        fake_capture: _FakeCapture,
        monkeypatch: pytest.MonkeyPatch,
        drive_frees: list[tuple[str, str]],
    ) -> None:
        """Killing the child kills our host group, not the cyanrip in the container.

        The owner's rig, 2026-11-05: a ui-script rip stopped from the console was
        still reading /dev/sr0 after the app had closed, until the disc was
        ejected. So the stop also frees the drive the argv's ``-d`` names, with
        the graceful stop a rip's log needs.
        """
        from platterpus import exit_work

        monkeypatch.setattr(
            "platterpus.adapters.rip_backend.cancel_script_ripper_step", lambda: None
        )
        run = runner_mod.ScriptRunner(window)
        run.start(_steps("cyanrip -N -I -d /dev/sr9"))
        while not fake_capture.entered.is_set():
            run._tick()
            time.sleep(0.005)
        run.stop("stopped by the user")
        fake_capture.released.set()
        assert exit_work.wait()
        assert drive_frees == [("rip", "/dev/sr9")], drive_frees

    def test_stopping_a_version_call_frees_no_drive(
        self,
        window: QWidget,
        fake_capture: _FakeCapture,
        monkeypatch: pytest.MonkeyPatch,
        drive_frees: list[tuple[str, str]],
    ) -> None:
        """A probe-only call opens no device; a free there could only hit a drive
        it never touched."""
        from platterpus import exit_work

        monkeypatch.setattr(
            "platterpus.adapters.rip_backend.cancel_script_ripper_step", lambda: None
        )
        # A drive IS selected, so the only thing that can keep it untouched is
        # the probe-only rule, not the absence of a device to free.
        monkeypatch.setattr(runner_mod, "selected_device", lambda _window: "/dev/sr9")
        run = runner_mod.ScriptRunner(window)
        run.start(_steps("cyanrip -N --version"))
        while not fake_capture.entered.is_set():
            run._tick()
            time.sleep(0.005)
        run.stop("stopped by the user")
        fake_capture.released.set()
        assert exit_work.wait()
        assert drive_frees == []

    def test_a_timed_out_ripper_call_frees_its_drive(
        self,
        window: QWidget,
        fake_capture: _FakeCapture,
        drive_frees: list[tuple[str, str]],
    ) -> None:
        """`run_capture`'s timeout kills the host side only, like a stop does."""
        from platterpus import exit_work

        fake_capture.raise_riperror = "cyanrip timed out after 320s"
        fake_capture.released.set()
        run = runner_mod.ScriptRunner(window)
        run.start(_steps("cyanrip -N -I -d /dev/sr9"))
        _pump(run)
        assert exit_work.wait()
        assert drive_frees == [("rip", "/dev/sr9")], drive_frees

    def test_a_second_run_does_not_inherit_the_first_ones_pending_job(
        self, window: QWidget, fake_capture: _FakeCapture
    ) -> None:
        # New state the fix created: a field that survives between runs. If
        # `start()` forgot to clear it, the next run would service a corpse.
        run = runner_mod.ScriptRunner(window)
        run.start(_steps("cyanrip -N --version"))
        while not fake_capture.entered.is_set():
            run._tick()
            time.sleep(0.005)
        run.stop()
        assert run._pending_cyanrip is None
        fake_capture.released.set()
        run.start(_steps("log second run"))
        assert run._pending_cyanrip is None
        _pump(run)
        assert [s.outcome for s in run._report.steps] == [Outcome.PASS]


class _PackOrder:
    """Records, in order, the drive ask and the packing, from any thread.

    The ask stands in for `reader_release.await_reader_released`: it blocks
    until the test lets the reader go, as the real one polls `fuser` until the
    drive is free, then gives ``answer``. The packing stands in for
    `evidence_bundle.build_bundle` and keeps the facts it was handed.
    """

    def __init__(self, answer: bool | None = True) -> None:
        self.answer: bool | None = answer
        self.events: list[str] = []
        self.let_go: threading.Event = threading.Event()
        self.facts: dict[str, str] = {}
        self._lock: threading.Lock = threading.Lock()

    def _note(self, event: str) -> None:
        with self._lock:
            self.events.append(event)

    def ask(self, device: str, **_kwargs: object) -> bool | None:
        self._note(f"asked {device}")
        self.let_go.wait(timeout=10.0)
        self._note("let go")
        return self.answer

    def pack(self, **kwargs: Any) -> Any:
        from platterpus.evidence_bundle import BundleResult

        self._note("packed")
        self.facts = dict(kwargs.get("facts") or {})
        return BundleResult(error="test: not written")


class TestTheBundleWaitsForAStoppedStepsReader:
    """TASKS R258 (found 2026-12-03, reviewing the Run tests console).

    Closing the console mid-`cyanrip` kills the step's host process group and
    stops the in-container reader in the background, and the run's bundle used
    to be packed at once, so it could carry cyanrip's log before its footer
    (the 2026-10-04 shape). The stand-in ask holds the reader on the drive until
    the test lets it go; the assertion is on the ORDER the two things happened
    in, not on a wait having been asked for.

    What the stand-ins do that the real thing does not: no reader exists, so
    nothing proves cyanrip writes its footer inside the bound; the background
    stop is the suite's recorder (`drive_frees`). Only a drive shows that.
    """

    @staticmethod
    def _stop_mid_step(
        window: QWidget,
        fake_capture: _FakeCapture,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        order: _PackOrder,
        line: str,
    ) -> threading.Thread:
        from platterpus import evidence_bundle, reader_release

        monkeypatch.setattr("platterpus.paths.LOG_PATH", tmp_path / "share" / "log.txt")
        monkeypatch.setattr(
            "platterpus.adapters.rip_backend.cancel_script_ripper_step", lambda: None
        )
        monkeypatch.setattr(reader_release, "await_reader_released", order.ask)
        monkeypatch.setattr(evidence_bundle, "build_bundle", order.pack)
        run = runner_mod.ScriptRunner(window)
        run.start(_steps(line))
        while not fake_capture.entered.is_set():
            run._tick()
            time.sleep(0.005)
        run.stop("the console was closed")
        fake_capture.released.set()
        thread = run._bundle_thread
        assert thread is not None, "the stopped run started no bundle"
        return thread

    def test_the_bundle_is_packed_only_after_the_reader_lets_go(
        self,
        window: QWidget,
        fake_capture: _FakeCapture,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
        drive_frees: list[tuple[str, str]],
    ) -> None:
        from platterpus.reader_release import PACK_FACT_KEY

        order = _PackOrder()
        thread = self._stop_mid_step(
            window,
            fake_capture,
            monkeypatch,
            tmp_path,
            order,
            "cyanrip -N -I -d /dev/sr9",
        )
        try:
            deadline = time.monotonic() + 10.0
            while "asked /dev/sr9" not in order.events and time.monotonic() < deadline:
                time.sleep(0.01)
            # The reader still holds the drive: give the bundle thread time in
            # which it could pack, and it must not.
            time.sleep(0.2)
            held_events = list(order.events)
        finally:
            order.let_go.set()
            thread.join(timeout=10.0)
        assert drive_frees == [("rip", "/dev/sr9")], "the precondition: a stop ran"
        assert held_events == ["asked /dev/sr9"], (
            "the bundle was packed while the stopped step's reader still held the "
            f"drive, or the drive was never asked about: {held_events}"
        )
        assert order.events == ["asked /dev/sr9", "let go", "packed"], order.events
        fact = order.facts.get(PACK_FACT_KEY, "")
        assert "/dev/sr9: let go" in fact and "packed after that" in fact, fact

    def test_past_the_bound_it_packs_anyway_and_says_so(
        self,
        window: QWidget,
        fake_capture: _FakeCapture,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
    ) -> None:
        from platterpus.reader_release import PACK_FACT_KEY

        order = _PackOrder(answer=False)
        order.let_go.set()
        thread = self._stop_mid_step(
            window,
            fake_capture,
            monkeypatch,
            tmp_path,
            order,
            "cyanrip -N -I -d /dev/sr9",
        )
        thread.join(timeout=10.0)
        assert order.events == ["asked /dev/sr9", "let go", "packed"], order.events
        fact = order.facts.get(PACK_FACT_KEY, "")
        assert "STILL HELD" in fact and "packed anyway" in fact, fact

    def test_a_version_call_opens_no_drive_and_nothing_is_waited_for(
        self,
        window: QWidget,
        fake_capture: _FakeCapture,
        monkeypatch: pytest.MonkeyPatch,
        tmp_path: Path,
    ) -> None:
        from platterpus.reader_release import PACK_FACT_KEY

        order = _PackOrder()
        thread = self._stop_mid_step(
            window, fake_capture, monkeypatch, tmp_path, order, "cyanrip -N --version"
        )
        thread.join(timeout=10.0)
        assert order.events == ["packed"], order.events
        assert "none was waited for" in order.facts.get(PACK_FACT_KEY, "")


class TestTheUnderReviewFailureNamesTheRightBuild:
    """**A real rig run aborted here and was told to install the wrong build.**

    2026-09-08, `0.6.43`, `g978f9b0` installed: `expect-ripper-under-test`
    failed correctly and then printed *"--install-ripper a9aedf0"* — while both
    projects' records say the round-16 session installs the TEST PIN `ddc1e8c`.
    It also led with *"Help -> Check for cyanrip updates..."*, a route that reads
    the fork's release manifest and therefore cannot offer a build the fork never
    published, which is what a test pin is.

    Third surface with this defect in one day. `ripper_choices`' menu and
    `target_for_commit`'s version label were both fixed hours earlier and the
    commit message called that a sweep — for the two places that had been looked
    at. This is the one an operator reads *at the moment of failure*.
    """

    @staticmethod
    def _message(window: QWidget, fake_capture: _FakeCapture, banner: str) -> str:
        """Drive the verb against `banner` and return the recorded detail."""
        fake_capture._result = (0, banner)
        fake_capture.released.set()
        run = runner_mod.ScriptRunner(window)
        run.start(_steps("cyanrip --version\nexpect-ripper-under-test"))
        _pump(run)
        rows = [r for r in run._report.steps if "under-test" in r.source]
        assert rows, [r.source for r in run._report.steps]
        return rows[0].detail

    def test_it_names_the_TEST_pin_not_the_reviewed_one(
        self,
        window: QWidget,
        fake_capture: _FakeCapture,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        from platterpus.deps import fork_source

        # Supplied, not read: this skipped in every round that named no separate
        # test pin, which was every round after 21 (2026-09-26).
        supply_round_state(monkeypatch, "round-with-test-pin")
        detail = self._message(
            window, fake_capture, "cyanrip 0.9.4 (platterpus-fork-gdeadbee)\n"
        )
        assert f"--install-ripper {fork_source.FORK_TEST_PIN}" in detail, (
            f"the fix message must name the build the rig actually needs: {detail!r}"
        )
        assert f"--install-ripper {fork_source.PIN_UNDER_REVIEW}" not in detail, (
            "it still offers the reviewed pin, which is the 2026-09-08 defect: "
            f"{detail!r}"
        )

    def test_it_does_not_send_them_to_a_route_that_cannot_work(
        self,
        window: QWidget,
        fake_capture: _FakeCapture,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The in-app check reads a RELEASE manifest; a test pin is not a release.

        Sending an operator there produces "your build is current" — true of the
        manifest, false of the build the run needs, and it ends the night at
        section A. The acceptance script's own header says this at length; the
        failure message used to contradict it.
        """
        supply_round_state(monkeypatch, "round-with-test-pin")
        detail = self._message(
            window, fake_capture, "cyanrip 0.9.4 (platterpus-fork-gdeadbee)\n"
        )
        assert "Check for cyanrip updates" not in detail, (
            "it leads with the in-app route, which cannot offer an unpublished "
            f"build: {detail!r}"
        )
        assert "not a release" in detail, (
            f"it should say WHY the in-app route is not offered: {detail!r}"
        )

    def test_an_ACCEPTED_build_still_passes(
        self, window: QWidget, fake_capture: _FakeCapture
    ) -> None:
        """Non-triviality floor: a message check is worthless if the step always
        fails. The build the rig is told to install must still be accepted.

        This used `FORK_TEST_BUILD_TAG` — round 21's test pin, still held by the
        constant in round 26 — and so asserted that a retired build passes, which
        is the defect the maintainer's 2026-09-24 run stopped on
        (`docs/testing.md` §5.bq). The floor is the build the app itself names.
        """
        from platterpus.deps import fork_source

        wanted = (
            f"{fork_source.FORK_BRANCH}-g{fork_source.pin_the_rig_should_install()}"
        )
        detail = self._message(window, fake_capture, f"cyanrip 0.9.4 ({wanted})\n")
        assert "--install-ripper" not in detail, (
            f"the build the rig is told to install must PASS, not be told to "
            f"reinstall: {detail!r}"
        )


def test_the_recorded_output_is_screened_and_the_expect_verbs_still_see_it_raw(
    window: QWidget, fake_capture: _FakeCapture
) -> None:
    """Critical rule #12, inbound: the report a person reads shows a control
    character as an escape. The ``expect-*`` verbs match what the ripper said, so
    ``_last_cyanrip_output`` keeps the raw text."""
    fake_capture._result = (0, "cyanrip 0.9.4-rc1\nbad\x00byte\x1b[2J\n")
    fake_capture.released.set()
    run = runner_mod.ScriptRunner(window)
    run.start(_steps("cyanrip -N --version"))
    _pump(run)
    [step] = run._report.steps
    assert "bad\\x00byte\\x1b[2J" in step.detail
    assert "\x00" not in step.detail and "\x1b" not in step.detail
    assert "bad\x00byte" in run._last_cyanrip_output


class TestTheWrapperProbeDoesNotBlockTheGuiThread:
    """``probe-ripper-wrapper`` spawns the host wrapper up to four times.

    It ran inline from the tick, and the tick runs on the GUI thread, so an
    acceptance run froze the window for as long as the probes took, under a
    docstring that said it ran elsewhere (found 2026-09-25 by the TASKS triage).
    """

    def test_the_tick_returns_while_the_probe_is_still_running(
        self, window: QWidget, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from platterpus.deps import ripper_wrapper_probe as probe_mod

        entered = threading.Event()
        released = threading.Event()

        def slow_probe(**_kwargs: object) -> probe_mod.WrapperReport:
            entered.set()
            released.wait(timeout=30.0)
            return probe_mod.WrapperReport(
                verdict=probe_mod.Verdict.EXITS, summary="the wrapper exits"
            )

        monkeypatch.setattr(probe_mod, "probe", slow_probe)
        run = runner_mod.ScriptRunner(window)
        run.start(_steps("probe-ripper-wrapper"))
        started = time.monotonic()
        while not entered.is_set():
            tick_started = time.monotonic()
            run._tick()
            assert time.monotonic() - tick_started < 0.5, (
                "a tick blocked while the probe was running — the probe is back "
                "on the GUI thread"
            )
            assert time.monotonic() - started < 5.0, "the helper thread never ran"
            time.sleep(0.005)
        assert run._pending_wrapper_probe is not None
        assert not run._report.steps, "recorded before the probe finished"
        released.set()
        _pump(run)
        [step] = run._report.steps
        assert step.outcome == Outcome.INFO
        assert step.detail.startswith("exits: the wrapper exits")

    def test_a_probe_that_raises_is_recorded_as_not_determined(
        self, window: QWidget, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from platterpus.deps import ripper_wrapper_probe as probe_mod

        def broken(**_kwargs: object) -> probe_mod.WrapperReport:
            raise OSError("no such wrapper")

        monkeypatch.setattr(probe_mod, "probe", broken)
        run = runner_mod.ScriptRunner(window)
        run.start(_steps("probe-ripper-wrapper"))
        _pump(run)
        [step] = run._report.steps
        assert step.outcome == Outcome.INFO
        assert "could not run" in step.detail and "no such wrapper" in step.detail


class TestItRunsInTheRipsFolder:
    """**The 2026-09-28 Full run's P3 folders were written somewhere nobody looked.**

    Section P3 of the acceptance script runs ``cyanrip ... -D r16deemphon`` and
    ``... -D r16deemphoff``. cyanrip resolves a relative ``-D`` against the folder
    it runs in, and the verb gave it no folder, so each one — a commercial track,
    its log and its cue — landed in whatever folder the app had been launched
    from: outside the session folder, and absent from the bundle the run existed
    to produce (``docs/handshake/artifactsround28/``, transcript L1207 and L1213).
    The script's own comment said they would land "beside the run's other
    output". The verb now runs the ripper in the rips folder, the same one the
    app's own rips run in.
    """

    def test_the_ripper_is_started_in_the_rips_folder(
        self, window: QWidget, rips: Path, fake_capture: _FakeCapture
    ) -> None:
        fake_capture.released.set()
        run = runner_mod.ScriptRunner(window)
        run.start(_steps("cyanrip -N -l 1 -H -E -D r16deemphon"))
        _pump(run)
        [record] = run._report.steps
        assert record.outcome is Outcome.PASS, record.detail
        assert fake_capture.cwds == [rips], (
            f"the ripper was not started in the rips folder: {fake_capture.cwds}"
        )
        # Made first, as the app's own rip makes it: a first run has none yet.
        assert rips.is_dir(), "the rips folder was not created before the ripper ran"
        # AND WRITTEN DOWN. A relative -D in the argv is not reproducible without
        # the folder it was relative to.
        assert f"cwd: {rips}" in record.detail, record.detail

    def test_the_folder_is_the_one_set_when_the_step_RUNS(
        self, window: QWidget, tmp_path: Path, fake_capture: _FakeCapture
    ) -> None:
        """Read at the step, not at `start()`: a `set output_dir` before it counts."""
        fake_capture.released.set()
        run = runner_mod.ScriptRunner(window)
        run.start(_steps("cyanrip -N -l 1 -D later"))
        moved = tmp_path / "moved rips"
        window._config = Config(output_dir=str(moved))  # type: ignore[attr-defined]  # the window's settings slot
        _pump(run)
        assert fake_capture.cwds == [moved], fake_capture.cwds

    def test_with_no_settings_it_refuses_and_runs_nothing(
        self, qapp: QApplication, fake_capture: _FakeCapture
    ) -> None:
        """The safe direction: no rips folder known means no ripper started.

        Guessing would mean the process's own folder, which is the defect itself;
        from a source checkout that folder is the public repository.
        """
        del qapp
        fake_capture.released.set()
        run = runner_mod.ScriptRunner(QWidget())
        run.start(_steps("cyanrip -N -l 1 -D r16deemphon"))
        _pump(run)
        [record] = run._report.steps
        assert record.outcome is Outcome.ERROR, record.detail
        assert "refusing to run the ripper" in record.detail, record.detail
        assert fake_capture.calls == [], "the ripper ran with no known folder"

    def test_a_relative_rips_folder_is_refused(
        self, qapp: QApplication, fake_capture: _FakeCapture
    ) -> None:
        """A relative folder resolves against the process's folder: the same
        defect by another route."""
        del qapp
        fake_capture.released.set()
        run = runner_mod.ScriptRunner(_window_with_rips_folder("Music/rips"))
        run.start(_steps("cyanrip -N -l 1 -D r16deemphon"))
        _pump(run)
        [record] = run._report.steps
        assert record.outcome is Outcome.ERROR, record.detail
        assert "'Music/rips'" in record.detail, record.detail
        assert fake_capture.calls == []

    def test_a_relative_minus_D_lands_in_the_session_and_its_text_reaches_the_bundle(
        self,
        qapp: QApplication,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """The symptom, reproduced with a REAL child process and no fake capture.

        The stand-in ripper does the one thing that matters here the way cyanrip
        does it: it writes its folder at the RELATIVE path `-D` names, so where it
        lands is decided by the working folder alone. The app is "launched" from a
        folder of its own, which must stay empty. Then the session's own album
        scan and bundler run over the result: the log and cue must be in the
        archive, and the audio stand-in (eight zero bytes, generated here) must
        not.

        What this stand-in does that cyanrip does not: it reads no disc and
        encodes nothing. Neither is what the defect was about.
        """
        import sys
        import tarfile
        from datetime import UTC, datetime

        from platterpus.test_session import (
            finish_session,
            plan_session,
            prepare_session,
            session_album_dirs,
        )

        del qapp
        banner = "cyanrip 0.9.4-rc2+platterpus.17 (platterpus-fork-ge0471f4)"
        stand_in = tmp_path / "cyanrip"
        stand_in.write_text(
            f"#!{sys.executable}\n"
            "import pathlib, sys\n"
            "folder = pathlib.Path(sys.argv[sys.argv.index('-D') + 1])\n"
            "folder.mkdir(parents=True, exist_ok=True)\n"
            f"(folder / 'Unknown disc.log').write_text({banner!r} + '\\n')\n"
            "(folder / 'Unknown disc.cue').write_text('FILE \"x\" WAVE\\n')\n"
            "(folder / '01 - Unknown track.flac').write_bytes(b'\\0' * 8)\n"
            f"print({banner!r})\n",
            encoding="utf-8",
        )
        stand_in.chmod(0o755)
        monkeypatch.setattr("platterpus.paths.CYANRIP_BINARY_DEFAULT", stand_in)
        launched_from = tmp_path / "launched from here"
        launched_from.mkdir()
        monkeypatch.chdir(launched_from)

        layout = plan_session(output=tmp_path / "home", stamp="20260928T014808Z")
        prepare_session(layout)
        started = datetime.now(UTC).timestamp() - 1.0
        run = runner_mod.ScriptRunner(_window_with_rips_folder(str(layout.rips)))
        run.start(_steps("cyanrip -N -l 1 -H -E -D r16deemphon"))
        _pump(run, until=30.0)
        [record] = run._report.steps
        assert record.outcome is Outcome.PASS, record.detail

        assert list(launched_from.iterdir()) == [], (
            "the ripper wrote into the folder the app was launched from: "
            f"{list(launched_from.rglob('*'))}"
        )
        folder = layout.rips / "r16deemphon"
        assert (folder / "Unknown disc.log").is_file(), list(tmp_path.rglob("*.log"))

        albums = session_album_dirs([layout.rips], since=started)
        assert folder in albums, f"the album scan did not find {folder}: {albums}"
        result = finish_session(layout, sources=[], album_dirs=albums)
        assert result.ok and result.path is not None, result.error
        with tarfile.open(result.path, "r:gz") as tar:
            members = tar.getnames()
            manifest_member = tar.extractfile("MANIFEST.txt")
            assert manifest_member is not None
            manifest = manifest_member.read().decode("utf-8")
        # FLOOR: the text arrived, so the audio's absence is the filter's doing.
        assert any(m.endswith("Unknown disc.log") for m in members), members
        assert any(m.endswith("Unknown disc.cue") for m in members), members
        assert not [m for m in members if m.endswith(".flac")], members
        assert "01 - Unknown track.flac" in manifest, "the refused audio is not named"


class TestEveryScriptedRipNamesItsCallerAndHasARecord:
    """The fork's round 32 lap 9 S9 (their data register's X8).

    Section R16's pre-emphasis rips call cyanrip directly, so on 2026-10-13 their
    logs read ``Consumer: not identified`` and wrote no ``--diagnostics`` record —
    the two logs of the run that did not name their caller. ``(consumer)`` and
    ``(diagnostics)`` expand to the words an APP rip sends, and these tests compare
    them with the real rip argv builder's output, not with a restatement of it.
    """

    _R16 = "cyanrip -N -l 1 -H -E -D r16deemphon (consumer) (diagnostics)"

    @staticmethod
    def _app_rip_argv(build_tag: str) -> list[str]:
        from platterpus.adapters.cyanrip_backend import CyanripImpl

        return CyanripImpl(binary_path="cyanrip")._build_rip_argv(
            "/dev/sr0",
            unknown=False,
            cover_art="embed",
            max_retries=3,
            read_offset_override=6,
            ripper_build_tag=build_tag,
        )

    def test_the_placeholders_send_what_an_app_rip_sends(
        self, window: QWidget, fake_capture: _FakeCapture
    ) -> None:
        import re

        from platterpus.deps.fork_source import FORK_EXPECTED_BUILD_TAG
        from platterpus.diagnostics_record import DIAGNOSTICS_FLAG

        fake_capture.released.set()
        run = runner_mod.ScriptRunner(window)
        run._ripper_build_tag = (
            FORK_EXPECTED_BUILD_TAG  # as `cyanrip --version` latches it
        )
        run.start(_steps(self._R16))
        _pump(run)
        [record] = run._report.steps
        assert record.outcome is Outcome.PASS, record.detail
        [argv] = fake_capture.calls
        app = self._app_rip_argv(FORK_EXPECTED_BUILD_TAG)
        # The SAME consumer words as the app's own rip of this build.
        sent = argv[argv.index("--consumer") : argv.index("--consumer") + 2]
        assert sent == app[app.index("--consumer") : app.index("--consumer") + 2]
        # The same diagnostics flag, and a record name of the same unique shape.
        assert DIAGNOSTICS_FLAG in app and DIAGNOSTICS_FLAG in argv, argv
        name = argv[argv.index(DIAGNOSTICS_FLAG) + 1]
        app_name = app[app.index(DIAGNOSTICS_FLAG) + 1]
        shape = r"cyanrip-diagnostics-\d{8}T\d{6}Z\.json"
        assert re.fullmatch(shape, name) and re.fullmatch(shape, app_name), argv
        # No placeholder reached the ripper.
        assert not [a for a in argv if a.startswith("(")], argv
        # The transcript's record shows the expanded argv.
        assert "--consumer platterpus/" in record.detail, record.detail

    def test_a_build_not_known_to_accept_consumer_gets_none_and_says_so(
        self, window: QWidget, fake_capture: _FakeCapture
    ) -> None:
        """The app's fail-safe direction, and the omission is written down."""
        fake_capture.released.set()
        run = runner_mod.ScriptRunner(window)
        run._ripper_build_tag = ""  # no `cyanrip --version` has run
        run.start(_steps(self._R16))
        _pump(run)
        [record] = run._report.steps
        [argv] = fake_capture.calls
        assert "--consumer" not in argv, argv
        # The app would not have sent it either, for the same unknown build.
        assert "--consumer" not in self._app_rip_argv(""), "the gate moved"
        assert "--diagnostics" in argv, argv
        assert "note: (consumer) sent nothing" in record.detail, record.detail

    def test_section_R16_of_the_committed_script_uses_both(self) -> None:
        """The script carries them, and the preflight judges the expanded line.

        Floor: exactly the two R16 rips are found, so "every R16 rip has both" is
        not satisfied by finding none.
        """
        from importlib import resources

        from platterpus.uiscript.script import (
            CONSUMER_PLACEHOLDER,
            DIAGNOSTICS_PLACEHOLDER,
            args_as_preflight_sees_them,
            sanitise_cyanrip_args,
        )

        text = (
            resources.files("platterpus")
            .joinpath("rig_scripts/fullacceptance.txt")
            .read_text(encoding="utf-8")
        )
        r16 = [
            s
            for s in parse(text)
            if s.verb == "cyanrip" and "-H" in s.args and "-D" in s.args
        ]
        assert len(r16) == 2, [s.source for s in r16]
        for step in r16:
            assert CONSUMER_PLACEHOLDER in step.args, step.source
            assert DIAGNOSTICS_PLACEHOLDER in step.args, step.source
            seen = args_as_preflight_sees_them(list(step.args))
            assert "--consumer" in seen and "--diagnostics" in seen, seen
            assert sanitise_cyanrip_args(seen) is None, seen


def test_a_refused_rips_summary_is_not_latched_as_the_build_tag(
    window: QWidget,
) -> None:
    """Round 35 lap 17 S10: the C1 refusal printed no banner, and its summary's
    ``(no read exceeded 10s)`` was taken as the build tag, so the deemphasis rip
    after it sent no ``--consumer``. Only a banner line names a build."""
    run = runner_mod.ScriptRunner(window)
    run._ripper_build_tag = "platterpus-fork-g5f1d036"
    refused = (
        "Opening drive...\n"
        "Offset is unset! To continue with an offset of 0, run with -s 0!\n"
        "Ripping errors: 0\n"
        "Read stalls:\n"
        "  none (no read exceeded 10s)\n"
    )
    run._latch_ripper_identity(refused)
    assert run._ripper_build_tag == "platterpus-fork-g5f1d036"

    run._latch_ripper_identity(
        "cyanrip 0.9.4-rc3+platterpus.25 (platterpus-fork-g5f1d036)\n"
    )
    assert run._ripper_build_tag == "platterpus-fork-g5f1d036"
    run._ripper_build_tag = ""
    run._latch_ripper_identity(
        "noise\ncyanrip 0.9.4-rc3+platterpus.26 (platterpus-fork-gabc1234)\n"
    )
    assert run._ripper_build_tag == "platterpus-fork-gabc1234"


# --- The verb's own killable slot (TASKS R371) ---------------------------------
#
# The verb ran in the disc probe's slot (`rip_backend.INFO_PROBE`), so a script
# rip killed at its limit was logged `ripper info probe: timed out after 30.0s`,
# and a Rescan's cancel of the disc probe killed a script's step. It now runs in
# `rip_backend.SCRIPT_RIPPER_STEP`, and every path that stops a script step
# (`ScriptRunner.stop`, which the console's Stop and close and the main window's
# close reach, and the overdue kill above) cancels that slot. These run a REAL
# child, a stand-in `cyanrip` that says one line and reads for 30 s, so the kill
# and the log line are the killable slot's own, not a fake's.


def _sleepy_cyanrip(tmp_path: Path) -> Path:
    """A stand-in host-exported ``cyanrip``: one line, then 30 s of "reading"."""
    script = tmp_path / "bin" / "cyanrip"
    script.parent.mkdir(parents=True)
    script.write_text(
        "#!/bin/sh\necho 'cyanrip 0.9.4-rc3 (a stand-in)'\nexec sleep 30\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    return script


@pytest.fixture
def real_cyanrip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The stand-in, where the verb runs ``cyanrip``, with fresh slots of the
    shipped names, so no other test's children are in play (each slot is read
    when a call is made, ``rip_backend._slot``)."""
    from platterpus.adapters import rip_backend
    from platterpus.killable import KillableCommand

    script = _sleepy_cyanrip(tmp_path)
    monkeypatch.setattr("platterpus.paths.CYANRIP_BINARY_DEFAULT", script)
    for slot in ("SCRIPT_RIPPER_STEP", "INFO_PROBE"):
        shipped = getattr(rip_backend, slot)
        monkeypatch.setattr(rip_backend, slot, KillableCommand(shipped.name))
    return script


def _first_group(slot_name: str, tick: Any = None, *, until: float = 10.0) -> int:
    """The process group of the first live child in ``rip_backend.<slot_name>``,
    ticking ``tick`` while waiting. Fails the test if none appears in time."""
    from platterpus.adapters import rip_backend

    deadline = time.monotonic() + until
    while time.monotonic() < deadline:
        groups = getattr(rip_backend, slot_name).live_process_groups()
        if groups:
            return groups[0]
        if tick is not None:
            tick()
        time.sleep(0.01)
    pytest.fail(f"no child appeared in {slot_name}")


def _alive(group: int) -> bool:
    """Whether a process group still has a member a signal can reach."""
    import os

    try:
        os.killpg(group, 0)
    except ProcessLookupError:
        return False
    return True


def _gone(group: int, *, until: float = 10.0) -> bool:
    """Whether ``group`` is gone (killed and reaped) within ``until`` seconds."""
    deadline = time.monotonic() + until
    while time.monotonic() < deadline:
        if not _alive(group):
            return True
        time.sleep(0.02)
    return False


def _disc_probe_beside(binary: Path) -> tuple[threading.Event, list[object]]:
    """An app disc probe, ``cyanrip -I`` in the disc probe's slot, on a thread."""
    from platterpus.adapters import rip_backend

    done = threading.Event()
    result: list[object] = []

    def _probe() -> None:
        try:
            result.append(
                rip_backend.run_capture(
                    "cyanrip", str(binary), ["-I"], timeout=30.0, stdin_devnull=True
                )
            )
        except rip_backend.RipError as exc:
            result.append(exc)
        finally:
            done.set()

    threading.Thread(target=_probe, name="test-disc-probe", daemon=True).start()
    return done, result


class TestTheVerbHasASlotOfItsOwn:
    def test_a_step_killed_at_its_limit_is_logged_as_the_scripts_step(
        self,
        window: QWidget,
        real_cyanrip: Path,
        monkeypatch: pytest.MonkeyPatch,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """The row's symptom: the killable slot's own timeout line named the disc
        probe. It names the script's step now, and nothing names the probe."""
        import logging

        del real_cyanrip
        monkeypatch.setattr(runner_mod, "CYANRIP_VERB_TIMEOUT_S", 0.5)
        caplog.set_level(logging.INFO)
        run = runner_mod.ScriptRunner(window)
        run.start(_steps("cyanrip -N --version"))
        _pump(run, until=20.0)
        assert not run.running
        record = run._report.steps[0]
        assert record.outcome is Outcome.ERROR and "timed out" in record.detail, (
            record.detail
        )
        said = [r.getMessage() for r in caplog.records]
        timed_out = [line for line in said if "timed out after" in line]
        assert any(
            line.startswith("test script cyanrip step: timed out after")
            for line in timed_out
        ), timed_out
        assert not [line for line in said if "ripper info probe" in line], said

    def test_stopping_the_run_kills_the_steps_real_child(
        self, window: QWidget, real_cyanrip: Path
    ) -> None:
        del real_cyanrip
        run = runner_mod.ScriptRunner(window)
        run.start(_steps("cyanrip -N --version\nlog never reached"))
        group = _first_group("SCRIPT_RIPPER_STEP", run._tick)
        run.stop("stopped by the user")
        assert _gone(group), "stop() left the script step's child running"
        assert [s.outcome for s in run._report.steps] == [
            Outcome.ERROR,
            Outcome.BLOCKED,
        ]

    def test_closing_the_console_kills_the_steps_real_child(
        self, window: QWidget, real_cyanrip: Path, qapp: QApplication
    ) -> None:
        """The path the main window's close takes: it closes the console first
        (`main_window.closeEvent`), whose close stops the run."""
        from platterpus.ui.dialogs.script_console import ScriptConsoleDialog

        del real_cyanrip
        console = ScriptConsoleDialog(window)
        try:
            console._editor.setPlainText("cyanrip -N --version\n")
            assert console.run_now()
            runner = console._runner
            assert runner is not None
            group = _first_group("SCRIPT_RIPPER_STEP", runner._tick)
            console.close_for("the main window was closed")
            qapp.processEvents()
            assert not runner.running
            assert _gone(group), "closing the console left the step's child running"
        finally:
            console.deleteLater()

    def test_the_steps_stop_does_not_reach_a_disc_probe(
        self, window: QWidget, real_cyanrip: Path
    ) -> None:
        from platterpus.adapters import rip_backend

        run = runner_mod.ScriptRunner(window)
        run.start(_steps("cyanrip -N --version"))
        step = _first_group("SCRIPT_RIPPER_STEP", run._tick)
        done, result = _disc_probe_beside(real_cyanrip)
        probe = _first_group("INFO_PROBE")
        run.stop("stopped by the user")
        assert _gone(step), "stop() left the script step's child running"
        assert _alive(probe) and not done.is_set(), (
            "stopping a script killed the app's disc probe beside it"
        )
        rip_backend.cancel_info_probe()
        assert done.wait(10.0) and _gone(probe)
        assert isinstance(result[0], rip_backend.ProbeCancelled), result

    def test_a_disc_probes_cancel_does_not_reach_the_step(
        self, window: QWidget, real_cyanrip: Path
    ) -> None:
        """A Rescan cancels the disc probe it supersedes; before R371 the same
        cancel killed a script's `cyanrip` step, which shared the slot."""
        from platterpus.adapters import rip_backend

        run = runner_mod.ScriptRunner(window)
        run.start(_steps("cyanrip -N --version"))
        step = _first_group("SCRIPT_RIPPER_STEP", run._tick)
        done, _result = _disc_probe_beside(real_cyanrip)
        probe = _first_group("INFO_PROBE")
        rip_backend.cancel_info_probe()
        assert done.wait(10.0) and _gone(probe)
        assert _alive(step) and run.running, "a disc probe's cancel killed the step"
        run.stop("stopped by the user")
        assert _gone(step)

    def test_the_verb_asks_for_the_scripts_slot(
        self, window: QWidget, fake_capture: _FakeCapture
    ) -> None:
        fake_capture.released.set()
        run = runner_mod.ScriptRunner(window)
        run.start(_steps("cyanrip -N --version"))
        _pump(run)
        assert fake_capture.slots == ["script"], fake_capture.slots
