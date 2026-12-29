"""Tools → Run acceptance test…: the overnight session, done by the program.

**What this covers.** The maintainer's ruling was that the overnight acceptance
run must stop being two bash scripts and a thing to remember in the morning —
*"make the app make the rig folder and anything else, this was supposed to be a
no cli program, not give me commands to use"*. `ProvisioningMixin` is the wiring
that does it, and these tests hold the four properties that wiring can get wrong
in ways nothing else would notice:

* the run starts against the **packaged** script, and refuses — visibly, with a
  reason, having started nothing — when that script is not there;
* a sleep lock that could not be taken **downgrades the run, it does not cancel
  it**, and its own sentence reaches the user (a silent downgrade is how you
  spend a night and learn nothing);
* the archive is built **off the GUI thread** (it gzips a log measured at 4.4 MB);
* the `systemd-inhibit` **child process** is released on every exit path — the
  run finishing, the window closing, and the bundle blowing up — because a leaked
  one holds the machine awake until reboot with nothing on screen to say why.

**Why the message boxes are patched at `exec`.** This feature builds its own
`QMessageBox` (it needs an "Open the folder" button and `PlainText`), so
conftest's `_non_blocking_message_boxes` — which covers only the stock boxes
(`ui/message_boxes`' four functions, and Qt's static helpers) — does not
reach it. Under the headless `offscreen` platform a real
`exec()` blocks forever, so the autouse fixture below records the box and
returns.
"""

from __future__ import annotations

import dataclasses
import tarfile
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from conftest import stop_window_threads
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QLabel, QMessageBox, QWidget

from platterpus import paths, session_marker, unfinished_tests
from platterpus.adapters.metaflac import MetaflacAdapter
from platterpus.adapters.musicbrainz_client import MusicBrainzClient
from platterpus.adapters.rip_backend import DiscInfo, RipBackend, RipHandle
from platterpus.config import Config
from platterpus.deps.manager import DependencyManager
from platterpus.evidence_bundle import BundleResult
from platterpus.parsers.drive_list import DriveDescriptor
from platterpus.sleep_inhibit import (
    INHIBIT_WHAT,
    STATE_HELD,
    STATE_NOT_INSTALLED,
    STATE_UNAVAILABLE,
    InhibitOutcome,
)
from platterpus.ui.dialogs.script_console import ScriptConsoleDialog
from platterpus.ui.main_window import MainWindow
from platterpus.uiscript import blocks
from platterpus.uiscript.report import Outcome, RunReport, StepRecord
from platterpus.uiscript.transcript_so_far import UNFINISHED

#: The real `run_now`, captured at import time — BEFORE any fixture patches the
#: class. `live_run` needs the genuine article, and reading it off the class
#: inside that fixture would hand back whatever `session` had already installed.
_REAL_RUN_NOW = ScriptConsoleDialog.run_now

# --- Fakes ----------------------------------------------------------------


class _Backend(RipBackend):
    """Enough of the backend to build a window; nothing here is ever called."""

    def list_drives(self) -> list[DriveDescriptor]:
        return []

    def disc_info(self, drive: str, **_asked: object) -> DiscInfo:
        return DiscInfo()

    def rip(
        self,
        drive: str,
        release_id: str,
        output_dir: Path,
        track_template: str,
        unknown: bool = False,
        **kwargs: object,
    ) -> RipHandle:
        raise NotImplementedError

    def version(self) -> str:
        return "fake 0.0.0"


class _Mb(MusicBrainzClient):
    """No lookup ever happens here; the window just needs a client to hold."""

    def releases_by_disc_id(self, disc_id: str) -> list:  # type: ignore[type-arg]
        return []

    def releases_by_toc(self, toc: Any) -> list:  # type: ignore[type-arg]
        return []

    def release_by_mbid(
        self,
        mbid: str,
        *,
        disc_id: str = "",
        disc_track_count: int | None = None,
    ) -> Any:
        raise NotImplementedError

    def set_user_agent(self, app: str, version: str, contact: str) -> None:
        pass


class _FakeInhibitor:
    """A `SleepInhibitor` stand-in that never spawns anything.

    Deliberately narrower than the real class — it implements exactly the three
    members the window uses. `CLAUDE.md` asks what a stand-in does that the real
    thing does not; here the difference is that it starts no child, which is the
    whole reason a test may use it, and it cannot hide a defect in the window
    because the window's entire contract with it is `acquire()` once and
    `release()` at least once.
    """

    def __init__(self, outcome: InhibitOutcome, *, why: str = "") -> None:
        self.outcome = outcome
        self.why = why
        self.acquires = 0
        self.releases = 0

    def acquire(self) -> InhibitOutcome:
        self.acquires += 1
        return self.outcome

    def release(self) -> None:
        self.releases += 1


class _FakeScreenInhibitor:
    """A `ScreenInhibitor` stand-in that never touches a bus.

    The window's contract with it is `acquire(on_done)` once, `on_done` called with
    an outcome, and `release()` at least once. `defer` holds the answer back, for the
    case the real one has: the desktop answering after the session has ended.
    """

    def __init__(self, outcome: InhibitOutcome, *, defer: bool = False) -> None:
        self.outcome = outcome
        self.defer = defer
        self.acquires = 0
        self.releases = 0
        self.on_done: Any = None

    def acquire(self, on_done: Any) -> None:
        self.acquires += 1
        self.on_done = on_done
        if not self.defer:
            on_done(self.outcome)

    def release(self) -> None:
        self.releases += 1


def _screen_held() -> InhibitOutcome:
    return InhibitOutcome(
        state=STATE_HELD,
        detail="The screen is held on, with no blanking and no lock, for this run.",
        what="screensaver (no blanking, no lock)",
    )


def _held() -> InhibitOutcome:
    return InhibitOutcome(
        state=STATE_HELD,
        detail="Idle, sleep and lid suspend are held off for this run.",
        what=INHIBIT_WHAT,
    )


def _refused() -> InhibitOutcome:
    return InhibitOutcome(
        state=STATE_UNAVAILABLE,
        detail=(
            "`systemd-inhibit` is installed but could not take the lock this run "
            "needs — the probe exited 1. It said: Failed to inhibit: Access denied. "
            "The run will proceed WITHOUT the lock."
        ),
        what=INHIBIT_WHAT,
    )


# --- Fixtures -------------------------------------------------------------


@pytest.fixture(autouse=True)
def shown_boxes(monkeypatch: pytest.MonkeyPatch) -> list[QMessageBox]:
    """Record every `QMessageBox.exec()` instead of blocking on it."""
    boxes: list[QMessageBox] = []

    def fake_exec(self: QMessageBox) -> int:
        boxes.append(self)
        return int(QMessageBox.StandardButton.Close)

    monkeypatch.setattr(QMessageBox, "exec", fake_exec)
    return boxes


@pytest.fixture()
def window(qapp: QApplication):
    """A real MainWindow, torn down the one canonical way."""
    made: list[MainWindow] = []

    def factory() -> MainWindow:
        win = MainWindow(
            config=Config(),
            backend=_Backend(),
            mb_client=_Mb(),
            metaflac=MetaflacAdapter(),
            dependency_manager=DependencyManager(specs=[]),
            save_config=lambda _cfg: None,
        )
        made.append(win)
        return win

    yield factory

    for win in made:
        # `close()` runs the real closeEvent, which is what releases the sleep
        # lock and stops the console — the product's own teardown, not the
        # harness doing its job for it.
        win.close()
        stop_window_threads(win)
        win.deleteLater()


@pytest.fixture()
def session(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Point the whole session at `tmp_path` and hand back the knobs.

    Returns a `SimpleNamespace` with the packaged-script stand-in, the list the
    fake inhibitors are recorded in, and the list of `run_now()` calls. Every
    path the session touches — `$HOME`, the app log, the config file — is
    redirected, so a run never reads or writes the developer's own files.
    """
    home = tmp_path / "home"
    home.mkdir()
    log_path = tmp_path / "log.txt"
    log_path.write_text("app log line\n", encoding="utf-8")
    config_path = tmp_path / "config.toml"
    config_path.write_text("read_offset = 6\n", encoding="utf-8")

    script = tmp_path / "fullacceptance.txt"
    script.write_text("log a self-check\n", encoding="utf-8")

    monkeypatch.setattr(Path, "home", staticmethod(lambda: home))
    monkeypatch.setattr("platterpus.paths.LOG_PATH", log_path)
    monkeypatch.setattr("platterpus.paths.CONFIG_PATH", config_path)

    state = SimpleNamespace(
        home=home,
        script=script,
        log_path=log_path,
        inhibitors=[],
        outcome=_held(),
        runs=[],
    )

    monkeypatch.setattr(
        "platterpus.test_session.builtin_acceptance_script",
        lambda: (script, f"using the acceptance script shipped in the app: {script}"),
    )

    def make_inhibitor(**kwargs: Any) -> _FakeInhibitor:
        inhibitor = _FakeInhibitor(state.outcome, why=str(kwargs.get("why", "")))
        state.inhibitors.append(inhibitor)
        return inhibitor

    monkeypatch.setattr("platterpus.sleep_inhibit.SleepInhibitor", make_inhibitor)

    state.screens = []
    state.screen_defer = False

    def make_screen(**kwargs: Any) -> _FakeScreenInhibitor:
        screen = _FakeScreenInhibitor(_screen_held(), defer=state.screen_defer)
        state.screens.append(screen)
        return screen

    monkeypatch.setattr("platterpus.screen_inhibit.ScreenInhibitor", make_screen)

    # The batch itself is not the subject of this file — `test_uiscript.py` owns
    # that — and letting it drive the real window here would make every test in
    # this module depend on the acceptance script's contents.
    #
    # **The stub returns True**, because the real `run_now()` returns whether a
    # run actually started and the window now branches on that. A stub returning
    # `None` would make every test in this file take the refusal path — and,
    # worse, a stub that returned True *unconditionally* would hide a window that
    # stopped checking. `live_run` below is the fixture that uses the real thing.
    def fake_run_now(self: ScriptConsoleDialog) -> bool:
        state.runs.append(self)
        return True

    monkeypatch.setattr(ScriptConsoleDialog, "run_now", fake_run_now)

    return state


@pytest.fixture()
def live_run(session, monkeypatch: pytest.MonkeyPatch):
    """Un-stub `run_now`, so the console really starts a real `ScriptRunner`.

    **Why this exists.** `session` patches `run_now` to a recorder, which is right
    for every test whose subject is the wiring. It is fatal for the one test whose
    subject is what happens when a *live* run ends during window teardown: with no
    runner, closing the console emits no `run_finished`, so the guard that test
    claims to cover is never reached and the test passes with the guard deleted.
    Measured, not assumed — the guard was deleted and the test stayed green.

    So this fixture keeps the recorder (the `_start` helper waits on it) and
    **delegates to the real method**, and it swaps in a script that takes long
    enough that the run is still in flight when the window closes. `wait` is
    serviced by the runner's own tick, so this holds the run open without
    blocking anything.
    """
    session.script.write_text(
        "log an acceptance batch that is still running\nwait 60\nlog never reached\n",
        encoding="utf-8",
    )

    def recording_run_now(self: ScriptConsoleDialog) -> bool:
        started = _REAL_RUN_NOW(self)
        session.runs.append(self)
        return started

    monkeypatch.setattr(ScriptConsoleDialog, "run_now", recording_run_now)
    return session


def _start(window_factory, session, process_until) -> MainWindow:
    """Arm a session and pump until the batch has been started."""
    win = window_factory()
    assert win.run_acceptance_session("full") is True
    assert process_until(lambda: session.runs), (
        "the batch never started — the sleep-lock signal did not land"
    )
    return win


def _a_run_that_ripped() -> RunReport:
    """A report shaped like a run that actually did something.

    **The default used to be an EMPTY `RunReport`, and no real finished run looks
    like that.** A run that reaches the end has executed steps; an empty one has
    executed nothing, which is now a meaningful state — `produced_no_artifacts()`
    reads it as "nothing to send" and the session correctly skips the archive.
    Four tests in this file asserted bundle behaviour against a shape the product
    will never emit, and only noticed when the guard landed.

    `CLAUDE.md`: *what does my stand-in do that the real thing does not?* This one
    was **emptier** than the product, which made it look like the guard was wrong.
    """
    from platterpus.uiscript.report import Outcome, StepRecord

    report = RunReport(started_at="t", app_version="v")
    report.steps = [StepRecord(line_no=1, source="rip", outcome=Outcome.PASS)]
    return report


def _finish(win: MainWindow, process_until, report: object | None = None) -> None:
    """Fire the console's `run_finished` and pump until the bundle has landed."""
    console = win._acceptance_console
    assert console is not None
    console.run_finished.emit(report if report is not None else _a_run_that_ripped())
    thread = win._acceptance_bundle_thread
    assert thread is not None, "no bundle daemon was started"
    assert process_until(lambda: not thread.is_alive()), "the bundle daemon wedged"
    process_until(lambda: False, timeout=0.05)  # deliver the queued result


def _embedded(captured: dict[str, object]) -> dict[str, str]:
    """The in-memory records that reached `finish_session`.

    Since TASKS R363 they travel as the run's records
    (`run_bundle_records.RunRecords`), gathered by the one function both bundle
    paths call, rather than as an `embedded_text` dict this path wrote by hand.
    """
    from platterpus.run_bundle_records import RunRecords

    records = captured.get("records")
    assert isinstance(records, RunRecords), sorted(captured)
    return dict(records.texts)


# --- The console's seam ---------------------------------------------------


def test_the_console_re_emits_the_runs_report(qapp: QApplication) -> None:
    """`run_finished` is the seam: the runner is built lazily inside `_on_run`,
    so a caller cannot connect to `runner().finished` before starting a run."""
    holder = QWidget()
    console = ScriptConsoleDialog(holder)
    seen: list[object] = []
    console.run_finished.connect(seen.append)

    report = RunReport(started_at="t", app_version="v")
    console._on_finished(report)

    assert seen == [report]
    console.close()
    holder.close()


def test_the_console_emits_after_the_transcript_is_rendered(
    qapp: QApplication,
) -> None:
    """Ordering matters: a listener's first act is to read `transcript_text()`,
    and emitting before the render would hand it the streaming lines instead."""
    holder = QWidget()
    console = ScriptConsoleDialog(holder)
    seen_text: list[str] = []
    console.run_finished.connect(lambda _r: seen_text.append(console.transcript_text()))

    console._on_finished(RunReport(started_at="2026-08-28", app_version="9.9.9"))

    assert seen_text and "9.9.9" in seen_text[0], (
        f"the transcript was not rendered before the emit: {seen_text!r}"
    )
    console.close()
    holder.close()


def test_run_now_says_whether_a_run_actually_started(qapp: QApplication) -> None:
    """`run_now()` is a REQUEST to start; the answer is whether one is running.

    The console refuses a second run while one is in flight — correctly, since
    two runners driving one window is a race with no useful outcome. Until this
    returned a value, that refusal was invisible to the caller, and a caller that
    arms something for the duration of the run (the acceptance session holds a
    `systemd-inhibit` child) recorded the batch as started and then waited for a
    `run_finished` belonging to a different script.
    """
    holder = QWidget()
    console = ScriptConsoleDialog(holder)
    console.set_script_text("log a batch that stays in flight\nwait 60\n")

    assert console.run_now() is True, "a first run did not report that it started"
    assert console.runner is not None and console.runner.running

    assert console.run_now() is False, (
        "a run that was REFUSED was reported as a run that STARTED — a caller "
        "would arm a session around a batch that never began"
    )

    console.close()
    holder.close()


def test_run_now_reports_a_start_once_the_previous_run_is_over(
    qapp: QApplication,
) -> None:
    """Non-vacuous companion: the False above must be about the run in flight,
    not about `run_now` always saying no after the first call."""
    holder = QWidget()
    console = ScriptConsoleDialog(holder)
    console.set_script_text("log a batch that stays in flight\nwait 60\n")
    assert console.run_now() is True
    assert console.runner is not None
    console.runner.stop("test")

    assert console.run_now() is True, (
        "no run was in flight, so this start should have been reported as one"
    )

    console.close()
    holder.close()


def test_the_console_emits_even_for_a_payload_it_cannot_narrow(
    qapp: QApplication,
) -> None:
    """A run that ends with an unreadable payload is still a run that ended —
    and whoever is holding a child process open for its duration must hear."""
    holder = QWidget()
    console = ScriptConsoleDialog(holder)
    seen: list[object] = []
    console.run_finished.connect(seen.append)

    console._on_finished("not a RunReport")

    assert seen == ["not a RunReport"]
    console.close()
    holder.close()


# --- Starting the session -------------------------------------------------


def test_the_action_runs_the_packaged_script_in_the_console(
    window, session, process_until
) -> None:
    win = _start(window, session, process_until)

    console = win._script_console
    assert console is not None, "the script console was never opened"
    assert console.script_text() == session.script.read_text(encoding="utf-8")
    assert session.runs == [console], "the batch was not started on that console"
    # And the session folder really exists — `prepare_session` ran.
    layout = win._acceptance_layout
    assert layout is not None
    assert layout.root.is_dir() and layout.artifacts.is_dir()


def _run_tests_choice(win: MainWindow, name: str) -> None:
    """Open Tools → Run tests…, choose ``name``, press Run."""
    action = next(
        a for a in win.menuBar().findChildren(QAction) if a.text() == "&Run tests…"
    )
    action.trigger()
    dialog = win._run_tests_dialog
    assert dialog is not None, "the menu item did not open the Run tests screen"
    assert dialog.select_prebuilt(name), f"{name} is not on the Pre-built tab"
    assert dialog._run_button.isEnabled(), dialog.summary_text()
    dialog._run_button.click()


def test_the_consoles_run_starts_a_test_session(window, session, process_until) -> None:
    """TASKS R262 (the owner, 2026-12-04): the console's own Run used to run its
    script OUTSIDE a test session, with no session folder and no settings
    restore. It now starts a session, the way Run tests does: the script is
    written into the session folder, loaded back and run there, under its own
    name so it is never evidence."""
    win = window()
    console = win.open_script_console()
    console.set_script_text("log a script typed into the console\n")
    console._run_button.click()
    assert process_until(lambda: bool(session.runs)), (
        "pressing the console's Run did not start a session"
    )
    layout = win._acceptance_layout
    script = win._acceptance_script
    assert layout is not None, "the run started outside a test session"
    assert script is not None and script.parent == layout.root
    assert script.read_text(encoding="utf-8") == "log a script typed into the console\n"
    assert win._acceptance_test_name == "console"
    assert win._acceptance_run_size == "full"
    assert session.runs == [console]
    # The session snapshotted the user's settings, so it can put them back.
    assert win._acceptance_user_config is not None


def test_the_console_runs_at_the_size_run_tests_chose(
    window, session, process_until
) -> None:
    """Edit script… carries the chosen test's size into the console's Run."""
    from platterpus.uiscript import chosen_test, prebuilt

    win = window()
    choice = chosen_test.from_prebuilt(prebuilt.PREBUILT_BY_NAME["standard"])
    win.edit_chosen_test(choice)
    console = win._script_console
    assert console is not None
    console._run_button.click()
    assert process_until(lambda: bool(session.runs))
    assert win._acceptance_run_size == "standard"


def test_an_empty_console_starts_no_session(window, session) -> None:
    """An empty editor must not fall back to the session's default script."""
    win = window()
    console = win.open_script_console()
    console.set_script_text("   \n")
    console._run_button.click()
    assert win._acceptance_layout is None
    assert session.inhibitors == []
    assert "Nothing to run" in console.transcript_text()
    assert win.run_console_script("", "full") is False
    assert win._acceptance_layout is None


def test_the_tools_menu_item_is_wired_to_the_session(
    window, session, process_until
) -> None:
    """The wiring, not the method. A capability nobody can invoke is not a
    capability — the exact lesson the script console itself was built from
    (`docs/testing.md` §5.p). Tools → Run tests… (TASKS R188) opens
    the screen, and its Run starts the same session the old item did."""
    win = window()
    _run_tests_choice(win, "full")

    assert process_until(lambda: bool(session.runs)), (
        "pressing Run did not start the acceptance batch"
    )
    assert win._script_console is not None
    assert win._acceptance_test_name == "full"
    assert win._acceptance_script is not None
    assert win._acceptance_script.name == "fullacceptance.txt"
    console = win._script_console
    assert console._name_next_run == ("full", blocks.FULL_ORDER)


def test_a_smaller_size_is_chosen_on_the_screen_and_no_question_is_asked(
    window, session, process_until
) -> None:
    """Standard acceptance is a choice on the list, so the size box never shows."""
    win = window()
    _run_tests_choice(win, "standard")
    assert process_until(lambda: bool(session.runs))
    assert win._acceptance_run_size == "standard"
    assert win._acceptance_script is not None
    assert win._acceptance_script.name == "fullacceptance.txt"


def test_the_unknown_disc_test_runs_its_own_script_without_a_size_question(
    window, session, process_until
) -> None:
    """Unknown-disc acceptance (KDD-41 C4) is a pre-built test now: the SECOND
    packaged script, through the same session, at Full, with no size asked."""
    win = window()
    _run_tests_choice(win, "unknowndisc")
    assert process_until(lambda: bool(session.runs))
    assert win._acceptance_script is not None
    assert win._acceptance_script.name == "unknowndiscacceptance.txt"
    assert win._acceptance_run_size == "full"


def test_a_test_made_of_blocks_is_written_into_the_session_folder(
    window, session, process_until
) -> None:
    """Repeat rips ×5 is not one file: its text is written where the run keeps
    everything, and the run is named for the report."""
    win = window()
    _run_tests_choice(win, "repeatrips")
    assert process_until(lambda: bool(session.runs))
    layout = win._acceptance_layout
    script = win._acceptance_script
    assert layout is not None and script is not None
    assert script.parent == layout.root
    assert "run-block repeatrip ×5 as repeat" in script.read_text(encoding="utf-8")
    assert win._script_console is not None
    name, ran = win._script_console._name_next_run or ("", ())
    assert name == "repeatrips" and ran[-1] == "repeatrip"


def test_a_missing_packaged_script_says_why_and_starts_nothing(
    window, session, process_until, shown_boxes, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The refusal names the path it looked for, and nothing is set in motion:
    no console, no sleep lock, no session folder."""
    missing = session.script.parent / "gone" / "fullacceptance.txt"
    monkeypatch.setattr(
        "platterpus.test_session.builtin_acceptance_script",
        lambda: (
            None,
            f"the acceptance script that ships inside Platterpus is not there: "
            f"{missing}. This build did not include it.",
        ),
    )
    win = window()

    assert win.run_acceptance_session("full") is False

    assert shown_boxes, "nothing was said on screen"
    assert str(missing) in shown_boxes[-1].text()
    assert win._script_console is None
    assert win._acceptance_layout is None
    assert session.inhibitors == [], "a sleep lock was taken for a run that never ran"
    assert session.runs == []


def test_a_script_that_will_not_load_stops_the_session_and_frees_the_lock(
    window, session, process_until, shown_boxes, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The 2026-08-13 rig defect, at this call site: a script that will not load
    must not fall through to whatever the editor happens to hold."""
    monkeypatch.setattr(ScriptConsoleDialog, "load_file", lambda self, path: False)
    win = window()

    assert win.run_acceptance_session("full") is True
    assert process_until(lambda: bool(shown_boxes)), "no refusal was shown"

    assert session.runs == [], "the batch ran anyway"
    assert win._acceptance_layout is None
    assert session.inhibitors[-1].releases == 1, "the sleep lock was left held"


def test_a_batch_that_will_not_start_does_not_leave_a_session_armed(
    window, session, process_until, shown_boxes, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The seam the acceptance session added: `run_now()` can decline.

    A session armed around a batch that never began holds the sleep lock, keeps
    `_acceptance_layout` set (so a later, unrelated `run_finished` packs a bundle
    for it) and waits forever for a signal that is never coming. Asserting that a
    thing was REQUESTED where the claim is that it HAPPENED — `CLAUDE.md`.
    """
    monkeypatch.setattr(ScriptConsoleDialog, "run_now", lambda self: False)
    win = window()

    assert win.run_acceptance_session("full") is True
    assert process_until(lambda: bool(shown_boxes)), "the refusal was never shown"

    assert win._acceptance_layout is None, (
        "a session stayed armed around a batch that never started"
    )
    assert session.inhibitors[-1].releases == 1, (
        "the sleep lock was left held for a run that never began — the machine "
        "stays awake until reboot with nothing on screen to say why"
    )
    assert "Nothing was run" in shown_boxes[-1].text()


def test_the_refusal_names_the_run_that_is_already_in_progress(
    window, live_run, process_until, shown_boxes
) -> None:
    """End to end, with a real runner: a console already running somebody's
    script refuses the acceptance batch, and the message says so.

    "It did not start" tells nobody what to do; naming the cause is what makes
    the message actionable, and the operator's next move (stop that run) is in
    the same box.
    """
    win = window()
    console = win.open_script_console()
    console.set_script_text("log a script started by hand\nwait 60\n")
    assert console.run_now() is True, "the hand-started run did not begin"

    assert win.run_acceptance_session("full") is True
    assert process_until(lambda: bool(shown_boxes)), "the refusal was never shown"

    text = shown_boxes[-1].text()
    assert "ALREADY RUNNING" in text, f"the cause was not named:\n{text}"
    assert "Stop" in text, f"the message does not say what to do:\n{text}"
    assert win._acceptance_layout is None
    assert live_run.inhibitors[-1].releases == 1, "the sleep lock was left held"


# --- The sleep lock -------------------------------------------------------


def test_the_run_proceeds_and_says_so_when_the_lock_is_refused(
    window, session, process_until
) -> None:
    """`unavailable` is a downgrade, not a cancellation — and the tool's own
    sentence has to reach the user, or the downgrade is silent."""
    session.outcome = _refused()

    win = _start(window, session, process_until)

    assert session.runs, "an unavailable sleep lock aborted the run"
    note = win._acceptance_inhibit_note
    assert STATE_UNAVAILABLE in note
    assert "Access denied" in note, f"the tool's own words were dropped: {note!r}"
    assert note.startswith("⚠"), "a status level carried by colour alone"
    # On screen, not only in the log: the rip pane's live view is where the
    # operator is already looking, and it is not a dialog that could race the
    # script.
    assert "Access denied" in win._rip_progress._log_view.toPlainText()


def test_a_missing_systemd_inhibit_also_proceeds(
    window, session, process_until
) -> None:
    session.outcome = InhibitOutcome(
        state=STATE_NOT_INSTALLED,
        detail="`systemd-inhibit` is not installed, so sleep could NOT be held off.",
        what=INHIBIT_WHAT,
    )

    win = _start(window, session, process_until)

    assert session.runs, "a missing systemd-inhibit aborted the run"
    assert STATE_NOT_INSTALLED in win._acceptance_inhibit_note
    assert "not installed" in win._rip_progress._log_view.toPlainText()


def test_a_held_lock_is_reported_as_held(window, session, process_until) -> None:
    win = _start(window, session, process_until)

    assert win._acceptance_inhibit_note.startswith("✓")
    assert STATE_HELD in win._acceptance_inhibit_note
    assert session.inhibitors[-1].acquires == 1


def test_the_screen_is_held_beside_the_sleep_lock_and_said_so(
    window, session, process_until
) -> None:
    """The round 29 Full run's three screenshot failures found no window exposed."""
    win = _start(window, session, process_until)

    assert session.screens and session.screens[-1].acquires == 1
    assert win._acceptance_screen_note.startswith("✓"), win._acceptance_screen_note
    assert "Screen lock" in win._rip_progress._log_view.toPlainText()


def test_the_screen_hold_is_released_when_the_run_finishes(
    window, session, process_until, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "platterpus.test_session.finish_session",
        lambda layout, **kwargs: BundleResult(path=Path("/dev/null")),
    )
    win = _start(window, session, process_until)
    screen = session.screens[-1]
    assert screen.releases == 0

    _finish(win, process_until)

    assert screen.releases >= 1, "the screen was left held after the run"


def test_a_screen_answer_after_the_session_ended_gives_it_back(
    window, session, process_until
) -> None:
    session.screen_defer = True
    win = _start(window, session, process_until)
    screen = session.screens[-1]
    win._end_acceptance_session("test: ended before the desktop answered")
    before = screen.releases
    notices = win._rip_progress._log_view.toPlainText().count("Screen lock")

    screen.on_done(_screen_held())

    assert screen.releases >= before, "released on the end, and again is harmless"
    assert win._acceptance_screen_inhibitor is None
    assert win._rip_progress._log_view.toPlainText().count("Screen lock") == notices, (
        "a notice was shown for a session that had already ended"
    )


def test_an_unreadable_outcome_is_reported_as_not_determined(
    window, session, process_until
) -> None:
    """Tri-state: a payload we cannot narrow is never reported as held."""
    win = window()
    win._acceptance_layout = object()  # type: ignore[assignment]  # armed enough
    win._on_acceptance_inhibitor_ready("not an InhibitOutcome")

    assert "not determined" in win._acceptance_inhibit_note
    assert STATE_HELD not in win._acceptance_inhibit_note


# --- The bundle -----------------------------------------------------------


def test_the_bundle_does_not_run_on_the_gui_thread(
    window, session, process_until, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The rule this project has been bitten by three times, at the one place
    this change could reintroduce it: the archive gzips a 4.4 MB log."""
    gui_thread = threading.get_ident()
    ran_on: list[int] = []

    def fake_finish(layout: object, **kwargs: object) -> BundleResult:
        ran_on.append(threading.get_ident())
        return BundleResult(path=Path("/dev/null"))

    monkeypatch.setattr("platterpus.test_session.finish_session", fake_finish)
    win = _start(window, session, process_until)

    _finish(win, process_until)

    assert ran_on, "the bundle was never built"
    assert ran_on[0] != gui_thread, (
        "the session bundle ran on the GUI thread — a stalled filesystem or a "
        "large log would freeze the window"
    )


def test_the_event_loop_keeps_turning_while_the_bundle_is_packed(
    window, session, process_until, qapp: QApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Heartbeat guard beside the thread-identity one: if the pack ran on the
    GUI thread, a main-thread timer would stop firing for its duration."""
    from PySide6.QtCore import QTimer

    release = threading.Event()
    ticks = {"n": 0}
    heartbeat = QTimer()
    heartbeat.setInterval(5)
    heartbeat.timeout.connect(lambda: ticks.__setitem__("n", ticks["n"] + 1))
    heartbeat.start()

    def slow_finish(layout: object, **kwargs: object) -> BundleResult:
        release.wait(0.3)
        return BundleResult(path=Path("/dev/null"))

    monkeypatch.setattr("platterpus.test_session.finish_session", slow_finish)
    win = _start(window, session, process_until)
    _finish(win, process_until)
    heartbeat.stop()

    assert ticks["n"] >= 5, (
        f"the event loop was starved ({ticks['n']} ticks) — the pack blocked the "
        "GUI thread"
    )


def test_the_success_path_names_a_file_that_exists(
    window, session, process_until, shown_boxes
) -> None:
    """The floor. A 'send this one file' message that names a path which is not
    there is worse than no message: it is acted on."""
    win = _start(window, session, process_until)

    _finish(win, process_until)

    assert shown_boxes, "the operator was never told where the file is"
    text = shown_boxes[-1].text()
    named = [
        Path(word)
        for word in text.split()
        if word.endswith(".tar.gz") and word.startswith("/")
    ]
    assert named, f"no archive path was named in:\n{text}"
    assert named[0].is_file(), f"the named file does not exist: {named[0]}"
    # And the operator gets a way to reach it without retyping the path.
    assert any("Open" in button.text() for button in shown_boxes[-1].buttons())


def test_a_bundle_error_is_surfaced_not_reported_as_success(
    window, session, process_until, shown_boxes, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`BundleResult.error` is a real answer and has to reach the user — with
    the session folder named, because that workspace is still complete."""
    monkeypatch.setattr(
        "platterpus.test_session.finish_session",
        lambda layout, **kwargs: BundleResult(error="OSError: No space left on device"),
    )
    win = _start(window, session, process_until)
    root = win._acceptance_root
    assert root is not None

    _finish(win, process_until)

    assert shown_boxes, "a failed bundle said nothing at all"
    text = shown_boxes[-1].text()
    assert "No space left on device" in text
    assert str(root) in text
    assert ".tar.gz" not in text, "a failed bundle was reported as a written file"


def test_a_bundle_that_raises_is_reported_rather_than_lost(
    window, session, process_until, shown_boxes, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(layout: object, **kwargs: object) -> BundleResult:
        raise RuntimeError("the packer exploded")

    monkeypatch.setattr("platterpus.test_session.finish_session", boom)
    win = _start(window, session, process_until)

    _finish(win, process_until)

    assert shown_boxes
    assert "the packer exploded" in shown_boxes[-1].text()


def test_the_bundle_collects_the_app_log_and_the_transcript(
    window, session, process_until, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The morning script's job, done by the program: the one archive carries
    the app log and the run's transcript, and the sleep verdict is a fact in it."""
    captured: dict[str, object] = {}

    def spy(layout: object, **kwargs: object) -> BundleResult:
        captured["sources"] = kwargs["sources"]
        captured["facts"] = kwargs["facts"]
        captured["record_files"] = kwargs.get("record_files")
        return BundleResult(path=Path("/dev/null"))

    monkeypatch.setattr("platterpus.test_session.finish_session", spy)
    win = _start(window, session, process_until)
    layout = win._acceptance_layout
    assert layout is not None
    transcript_path = layout.transcript

    _finish(win, process_until)

    sources = [Path(p) for p in captured["sources"]]  # type: ignore[union-attr]
    assert session.log_path in sources, f"the app log was not collected: {sources}"
    assert transcript_path in sources
    assert transcript_path.is_file(), "the transcript was never written"
    facts = captured["facts"]
    assert isinstance(facts, dict)
    assert STATE_HELD in facts["sleep lock"]
    assert STATE_HELD in facts["screen lock"]
    # The rips' `-j` records were looked for (a list, possibly empty), never
    # left out: `None` would put "not determined" in the bundle's facts.
    assert isinstance(captured["record_files"], list), captured["record_files"]


# --- What the closing dialog says about the RUN ---------------------------
#
# The bundle succeeding and the run passing are two different facts, and the
# dialog used to report the first while looking like it reported the second: it
# opened with "✓ Send this one file" whenever the archive was written. An
# operator who aborted in section A, or whose batch recorded forty failures, got
# a tick. Every field true, the sentence false.


@pytest.fixture()
def quick_bundle(monkeypatch: pytest.MonkeyPatch):
    """Make `finish_session` succeed instantly — these tests are about the RUN."""
    monkeypatch.setattr(
        "platterpus.test_session.finish_session",
        lambda layout, **kwargs: BundleResult(path=Path("/dev/null")),
    )


def _steps(*outcomes: Outcome) -> list[StepRecord]:
    """Steps carrying the given outcomes, the first of them a `rip`.

    **The `rip` is load-bearing, not decoration.** These tests are about how a
    *finished* acceptance run is reported, and a finished acceptance run has
    ripped — that is what the session exists to do. The sources used to be
    uniformly `log step N`, which since 2026-09-08 means
    `RunReport.produced_no_artifacts()` reads every one of these reports as a run
    with nothing to send, so the session skips the archive and these dialogs are
    never reached.

    The stand-in was quietly *less* than the product it stood for. Fixed here
    rather than by weakening the guard, because the guard is right: a run that
    executed nothing but `log` really has produced nothing.
    """
    return [
        StepRecord(index, "rip" if index == 1 else f"log step {index}", outcome)
        for index, outcome in enumerate(outcomes, start=1)
    ]


def test_a_run_with_failures_is_not_stamped_with_a_tick(
    window, session, process_until, shown_boxes, quick_bundle
) -> None:
    win = _start(window, session, process_until)

    _finish(
        win,
        process_until,
        RunReport(
            started_at="t",
            app_version="v",
            steps=_steps(Outcome.PASS, Outcome.FAIL, Outcome.ERROR),
        ),
    )

    text = shown_boxes[-1].text()
    assert not text.startswith("✓"), f"a failed run was stamped with a tick:\n{text}"
    assert "2 FAILURE(S)" in text, f"the run's own outcome is missing:\n{text}"
    # The file line STAYS. A failed run's evidence is exactly what has to be
    # sent, so a dialog that withheld the path on a failure would lose the run.
    assert "/dev/null" in text, f"the file to send was dropped:\n{text}"


def test_a_run_that_was_aborted_says_it_did_not_complete(
    window, session, process_until, shown_boxes, quick_bundle
) -> None:
    """An abort is not a failure count — the steps after it measured nothing,
    which is a different thing to tell somebody."""
    win = _start(window, session, process_until)

    _finish(
        win,
        process_until,
        RunReport(
            started_at="t",
            app_version="v",
            ended_reason="stopped from the console",
            steps=_steps(Outcome.PASS, Outcome.BLOCKED, Outcome.BLOCKED),
        ),
    )

    text = shown_boxes[-1].text()
    assert "DID NOT COMPLETE" in text, f"an aborted run read as a finished one:\n{text}"
    assert "stopped from the console" in text, (
        f"the run's own reason for stopping was dropped:\n{text}"
    )
    assert not text.startswith("✓")


def test_a_clean_run_is_reported_as_passed(
    window, session, process_until, shown_boxes, quick_bundle
) -> None:
    """The control that makes the two above non-vacuous: a run that really did
    pass must still say so, or the dialog has simply stopped saying anything."""
    win = _start(window, session, process_until)

    _finish(
        win,
        process_until,
        RunReport(
            started_at="t",
            app_version="v",
            steps=_steps(Outcome.PASS, Outcome.PASS, Outcome.PASS),
        ),
    )

    text = shown_boxes[-1].text()
    assert text.startswith("✓ The run PASSED"), f"a clean run was not reported:\n{text}"
    assert "3 step(s)" in text


def test_a_QUICK_run_whose_declined_sections_were_skipped_is_not_incomplete(
    window, session, process_until, shown_boxes, quick_bundle
) -> None:
    """The maintainer's quick run of 2026-09-26: 206 passed, 0 failed, 114 declined
    by the run size. The transcript said every step it ran passed; this dialog
    said "DID NOT COMPLETE — it stopped before the last step", because it treated
    any skip as a stop. It now asks `RunReport.ok`, as the transcript does."""
    win = _start(window, session, process_until)
    declined = StepRecord(
        9,
        "set rip_goal fast_verified",
        Outcome.SKIPPED,
        run_size="standard",
        declined_by_size=True,
    )
    _finish(
        win,
        process_until,
        RunReport(
            started_at="t",
            app_version="v",
            run_size="quick",
            steps=[*_steps(Outcome.PASS, Outcome.PASS), declined],
        ),
    )
    text = shown_boxes[-1].text()
    assert "DID NOT COMPLETE" not in text, f"a quick run read as a stopped one:\n{text}"
    assert text.startswith("✓ Every step this quick run ran PASSED"), text
    assert "not evidence" in text, "a quick run must not read as evidence"


def test_a_step_this_equipment_cannot_run_is_counted_and_is_not_a_tick(
    window, session, process_until, shown_boxes, quick_bundle
) -> None:
    """`expect-offset-refusal` on a listed drive records `unreachable` (KDD-41 C4).

    This dialog counted pass, fail, error, blocked and skipped and nothing else,
    so an unreachable step vanished from the total and the run read "✓ The run
    PASSED — all 2 step(s) passed". It is neither a failure nor a pass, and the
    dialog now says which, with the count.
    """
    win = _start(window, session, process_until)
    _finish(
        win,
        process_until,
        RunReport(
            started_at="t",
            app_version="v",
            steps=_steps(Outcome.PASS, Outcome.PASS, Outcome.UNREACHABLE),
        ),
    )
    text = shown_boxes[-1].text()
    assert not text.startswith("✓"), (
        f"an unchecked step was stamped with a tick:\n{text}"
    )
    assert "FAILURE" not in text and "DID NOT COMPLETE" not in text, text
    assert "2 of 3" in text and "1 step(s) cannot run on this equipment" in text, text


def test_a_skip_that_was_NOT_declined_by_size_still_reads_as_incomplete(
    window, session, process_until, shown_boxes, quick_bundle
) -> None:
    """The other half: only a size's own declines are forgiven, as in
    `RunReport.ok`. Any other skip is a step that should have run and did not."""
    win = _start(window, session, process_until)
    _finish(
        win,
        process_until,
        RunReport(
            started_at="t",
            app_version="v",
            run_size="quick",
            steps=_steps(Outcome.PASS, Outcome.SKIPPED),
        ),
    )
    text = shown_boxes[-1].text()
    assert "DID NOT COMPLETE" in text, f"a skipped step read as a pass:\n{text}"


def test_a_report_with_no_steps_is_not_reported_as_a_pass(
    window, session, process_until, shown_boxes, quick_bundle
) -> None:
    """The floor. "All 0 step(s) passed" is a verdict satisfied by finding
    nothing, and this is the dialog somebody acts on.

    **The ROUTE changed on 2026-09-08 and the floor did not.** A report with no
    steps now reaches the "nothing to send" dialog rather than the bundle dialog
    — a run that executed nothing produced nothing, so no archive is built. What
    must never change is that it is not reported as a pass, and that is asserted
    here on whichever dialog it lands on.
    """
    win = _start(window, session, process_until)

    console = win._acceptance_console
    assert console is not None
    console.run_finished.emit(RunReport(started_at="t", app_version="v"))
    process_until(lambda: bool(shown_boxes))

    text = shown_boxes[-1].text()
    assert not text.startswith("✓"), f"an empty report was stamped a pass:\n{text}"
    assert "nothing to send" in text.casefold(), (
        f"an empty report did not take the nothing-to-send route:\n{text}"
    )
    assert win._acceptance_bundle_thread is None, (
        "an archive was packed for a run that executed nothing"
    )


def test_an_unreadable_report_is_reported_as_not_determined(
    window, session, process_until, shown_boxes, quick_bundle
) -> None:
    """Tri-state, as everywhere else here: a payload we cannot read is never a
    pass, and never a crash on top of a finished six-hour run."""
    win = _start(window, session, process_until)

    _finish(win, process_until, "not a RunReport at all")

    text = shown_boxes[-1].text()
    assert "NOT DETERMINED" in text
    assert not text.startswith("✓")


def test_a_failed_bundle_also_states_the_runs_outcome(
    window, session, process_until, shown_boxes, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ "The bundle failed" is not an answer to "did the run pass" either."""
    monkeypatch.setattr(
        "platterpus.test_session.finish_session",
        lambda layout, **kwargs: BundleResult(error="OSError: No space left on device"),
    )
    win = _start(window, session, process_until)

    _finish(
        win,
        process_until,
        RunReport(
            started_at="t", app_version="v", steps=_steps(Outcome.PASS, Outcome.FAIL)
        ),
    )

    text = shown_boxes[-1].text()
    assert "1 FAILURE(S)" in text, f"the run's outcome is missing:\n{text}"
    assert "No space left on device" in text


def test_a_second_session_does_not_inherit_the_first_ones_verdict(
    window, session, process_until, shown_boxes, quick_bundle
) -> None:
    """A stale verdict stamped on a new session is the same defect wearing a
    different hat: every field true, the sentence about the wrong run."""
    win = _start(window, session, process_until)
    _finish(
        win,
        process_until,
        RunReport(started_at="t", app_version="v", steps=_steps(Outcome.PASS)),
    )
    assert shown_boxes[-1].text().startswith("✓")

    assert win.run_acceptance_session("full") is True
    assert win._acceptance_run_verdict == "", (
        "the new session started holding the previous run's verdict"
    )


# --- Nothing may interrupt a running session ------------------------------


def test_an_acceptance_session_blocks_a_launch_armed_modal(
    window, session, process_until
) -> None:
    """`_interruption_blocker` is the one place that answers "may we raise a
    dialog right now", and an unattended acceptance session was not one of its
    reasons — so the automatic cyanrip check could open a window-modal install
    offer over a live overnight batch, with "Install it now" pre-selected. That
    is the 2026-08-18 rig defect (a modal over a running script, then swept up by
    the script's own `cancel`), against the one binary the batch is measuring.

    `_rip_thread` does not cover it: a session spends most of its hours between
    rips, and the window is every bit as unavailable then.
    """
    win = _start(window, session, process_until)
    win.show()

    assert win._interruption_blocker() == "an acceptance test session is running"

    # The control, and it is what makes the assertion above about the SESSION
    # rather than about some other condition that happened to be true: with the
    # session ended and nothing else changed, this window is interruptible.
    win._end_acceptance_session("test")
    assert win._interruption_blocker() == ""


def test_the_install_offer_does_not_surface_over_a_running_session(
    window, session, process_until, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Checked where the modal would SURFACE, not only where it was armed.

    The automatic check is armed at launch and its worker answers tens of seconds
    later — a manifest fetch plus a `distrobox enter` probe — so a session can
    begin in the gap. `_on_ripper_update_result` is where the offer actually
    opens, and it is the instant the condition has to hold at.
    """
    from platterpus.deps.ripper_offer import OFFER_AVAILABLE

    win = _start(window, session, process_until)
    win.show()
    offered: list[object] = []
    # A ripper is installed, as on a rig: with none the automatic offer is not
    # shown at all (UX review of 0.7.127, F2), and the control below needs it shown.
    monkeypatch.setattr(MainWindow, "_host_stack_ready", lambda self: True)
    monkeypatch.setattr(
        MainWindow,
        "_offer_ripper_install",
        # `**_` absorbs `needs_consent` and anything added later: this test is
        # about whether the offer surfaces AT ALL during a session, not about how
        # it is presented. A stub that pins the signature would fail on every
        # future parameter while measuring nothing new.
        lambda self, offer, detail, commit, **_: offered.append(offer),
    )
    offer = SimpleNamespace(
        verdict=OFFER_AVAILABLE,
        detail="a newer cyanrip build is available",
        install_commit="abc1234",
        auto_installable=True,
    )

    win._ripper_check_is_automatic = True
    win._on_ripper_update_result(offer)

    assert offered == [], (
        "a one-click ripper install offer opened over a running acceptance "
        "session — it would replace the binary the batch is measuring"
    )

    # Control: the same offer, the same window, no session. If this did not
    # surface either, the assertion above would prove nothing.
    win._end_acceptance_session("test")
    win._ripper_check_is_automatic = True
    win._on_ripper_update_result(offer)

    assert offered == [offer], (
        "the offer did not surface with no session running, so the assertion "
        "above was not about the session"
    )


# --- Releasing the lock ---------------------------------------------------


def test_the_lock_is_released_when_the_run_finishes(
    window, session, process_until, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "platterpus.test_session.finish_session",
        lambda layout, **kwargs: BundleResult(path=Path("/dev/null")),
    )
    win = _start(window, session, process_until)
    inhibitor = session.inhibitors[-1]
    assert inhibitor.releases == 0

    _finish(win, process_until)

    assert inhibitor.releases == 1, "the systemd-inhibit child was left holding"


def test_the_lock_is_released_before_the_bundle_is_built(
    window, session, process_until, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ordering, not just eventual release. A bundle that wedges must not be
    able to hold the machine awake, so the release cannot be downstream of it."""
    order: list[str] = []

    def note_finish(layout: object, **kwargs: object) -> BundleResult:
        order.append("bundle")
        return BundleResult(path=Path("/dev/null"))

    monkeypatch.setattr("platterpus.test_session.finish_session", note_finish)
    win = _start(window, session, process_until)
    inhibitor = session.inhibitors[-1]
    original_release = inhibitor.release

    def note_release() -> None:
        order.append("release")
        original_release()

    inhibitor.release = note_release  # type: ignore[method-assign]

    _finish(win, process_until)

    assert order[:2] == ["release", "bundle"], f"wrong order: {order}"


def test_the_lock_is_released_even_when_the_bundle_raises(
    window, session, process_until, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Non-vacuous against the ordering above: if the release were placed after
    the pack without a guard, an exploding packer would leak the child."""

    def boom(layout: object, **kwargs: object) -> BundleResult:
        raise RuntimeError("the packer exploded")

    monkeypatch.setattr("platterpus.test_session.finish_session", boom)
    win = _start(window, session, process_until)
    inhibitor = session.inhibitors[-1]

    _finish(win, process_until)

    assert inhibitor.releases == 1, (
        "a bundle that raised left the systemd-inhibit child running — it would "
        "keep the machine awake until reboot"
    )


def test_the_lock_is_released_when_the_window_closes(
    window, session, process_until
) -> None:
    win = _start(window, session, process_until)
    inhibitor = session.inhibitors[-1]
    assert inhibitor.releases == 0

    win.close()

    assert inhibitor.releases == 1, "closing the window leaked the sleep lock"
    assert win._acceptance_layout is None


def test_closing_the_window_does_not_start_a_bundle_daemon(
    window, live_run, process_until
) -> None:
    """Closing the window closes the console, which ends a LIVE run — and that
    must not start a pack in the middle of a teardown.

    **This test was vacuous until 2026-09-01, and the fixture is why.** The
    `session` fixture stubs `run_now`, so no `ScriptRunner` ever exists; closing
    the console then emits no `run_finished`, `_on_acceptance_run_finished` is
    never called, and the guard it opens with —

        layout = self._acceptance_layout
        if layout is None:
            return

    — could be deleted with the test still green. Measured by deleting it. So
    this one uses `live_run`: a real runner, a real script, really still running
    when the window closes.

    Three assertions, and the first two exist so the third cannot pass by
    accident (`CLAUDE.md` — can this check be satisfied by finding nothing?):
    the run really was in flight, the end-of-run signal really did arrive, and
    only then does "no daemon" mean the guard did its job.
    """
    win = _start(window, live_run, process_until)
    console = win._acceptance_console
    assert console is not None
    runner = console.runner
    assert runner is not None and runner.running, (
        "the batch was not actually running — this test cannot see the guard "
        "unless a live run ends during the close"
    )
    finished: list[object] = []
    console.run_finished.connect(finished.append)

    win.close()

    assert finished, (
        "closing the window did not end the run — nothing reached the guard, so "
        "this assertion would hold with the guard deleted"
    )
    assert win._acceptance_bundle_thread is None, (
        "a bundle daemon was started during window teardown"
    )
    # Best-effort tidy-up: the runner persists its own transcript on stop, which
    # spawns a short-lived archiving daemon. Drained here rather than left to
    # race the tmp_path teardown.
    process_until(lambda: not runner.bundle_in_progress(), timeout=5.0)


def test_a_second_session_is_refused_while_one_is_running(
    window, session, process_until, shown_boxes
) -> None:
    win = _start(window, session, process_until)

    assert win.run_acceptance_session("full") is False
    assert shown_boxes and "already" in shown_boxes[-1].text().lower()
    assert len(session.inhibitors) == 1, "a second sleep lock was taken"


def test_a_run_that_finishes_after_the_session_ended_builds_nothing(
    window, session, process_until
) -> None:
    """The guard that makes the teardown order safe, asserted directly."""
    win = _start(window, session, process_until)
    console = win._acceptance_console
    assert console is not None
    win._end_acceptance_session("test")

    console.run_finished.emit(RunReport(started_at="t", app_version="v"))

    assert win._acceptance_bundle_thread is None


def test_the_session_bundle_carries_the_diagnostics_blob(
    window, session, process_until, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every per-rip evidence bundle has carried the rendered diagnostics since
    0.6.19; the session bundle was silently missing it.

    It is the version PAIR, the environment and the dependency states — assembled
    in one place. The app log holds the same facts scattered across six hours of
    lines, and assembling them from a transcript is exactly the work this whole
    feature exists to stop handing back.

    Asserted on what reaches `finish_session`, not on the archive, because the
    archive is `evidence_bundle`'s contract and is tested there. This test's
    question is narrower and is the one that was wrong: *does the caller pass it
    at all?*
    """
    captured: dict[str, object] = {}

    def fake_finish(layout: object, **kwargs: object) -> BundleResult:
        captured.update(kwargs)
        return BundleResult(path=Path("/dev/null"))

    monkeypatch.setattr("platterpus.test_session.finish_session", fake_finish)
    win = _start(window, session, process_until)
    _finish(win, process_until)

    embedded = _embedded(captured)
    assert embedded, (
        f"the session bundle was built with no embedded text: {captured.keys()}"
    )
    assert "DIAGNOSTICS.txt" in embedded, (
        f"the diagnostics blob is absent from the session bundle: {sorted(embedded)}"
    )
    body = str(embedded["DIAGNOSTICS.txt"])
    # A floor: an empty string is a dict entry and proves nothing.
    assert len(body) > 100, f"the diagnostics blob is suspiciously short: {body!r}"
    assert "Platterpus" in body, (
        f"the blob does not look like diagnostics: {body[:200]!r}"
    )


def test_the_session_bundle_carries_the_windows_that_came_forward(
    window, session, process_until, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TASKS R361 (the Full acceptance run of 2026-12-14): R346's record of the
    windows that came forward was packed only by the script console's own
    bundle, so a run started from Run tests, the way the owner runs, sent none.
    Asserted on what reaches `finish_session`, and with an event recorded during
    the session, so an empty record cannot satisfy it."""
    from platterpus.ui.dialogs import quiet_presentation

    captured: dict[str, object] = {}

    def fake_finish(layout: object, **kwargs: object) -> BundleResult:
        captured.update(kwargs)
        return BundleResult(path=Path("/dev/null"))

    monkeypatch.setattr("platterpus.test_session.finish_session", fake_finish)
    win = _start(window, session, process_until)
    marker = QWidget()
    marker.setWindowTitle("R361 marker")
    quiet_presentation._record(marker, "shown")
    _finish(win, process_until)
    marker.deleteLater()

    embedded = _embedded(captured)
    assert "WINDOWS-TO-FRONT.txt" in embedded, sorted(embedded)
    body = str(embedded["WINDOWS-TO-FRONT.txt"])
    assert "R346" in body and "R361 marker" in body, body


def _console_bundle_kwargs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, report: RunReport
) -> dict[str, object]:
    """What the script console's OWN bundle hands `build_bundle` for ``report``.

    The runner's `_write_run_bundle` driven on a stand-in with no dialog: only
    the bundle method runs, and `build_bundle` is a recorder.
    """
    from platterpus import evidence_bundle, paths
    from platterpus.uiscript import runner as runner_module

    seen: dict[str, object] = {}

    def record(**kwargs: object) -> BundleResult:
        seen.update(kwargs)
        return BundleResult()

    monkeypatch.setattr(evidence_bundle, "build_bundle", record)
    monkeypatch.setattr(paths, "SEND_DIR", tmp_path / "send")

    class _Window:
        _config = Config()

    class _Runner(runner_module.ScriptRunner):
        def __init__(self) -> None:  # no dialog: only the bundle method runs
            self._report = report
            self._scripted_rip_dirs = []
            self._window = _Window()  # type: ignore[assignment]  # a config holder
            self._script_file_name = "fullacceptance.txt"
            self._bundle_thread = None

        def readers_to_release(self) -> tuple[str, ...]:
            return ()

    stub = _Runner.__new__(_Runner)
    _Runner.__init__(stub)
    run_dir = tmp_path / "consolerun"
    run_dir.mkdir()
    stub._write_run_bundle(run_dir)
    assert stub._bundle_thread is not None
    stub._bundle_thread.join(60)
    return seen


def test_both_bundle_paths_carry_the_same_records(
    window, session, process_until, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """TASKS R363 (R361's root): the two bundle paths each kept a hand-written
    list of records, and they drifted, so a run started from Run tests sent no
    WINDOWS-TO-FRONT.txt. Both now build from `run_bundle_records`.

    Asserted on what reaches `build_bundle` from EACH path (§5.ap), never on
    source text: the session's through the real `finish_session`, the script
    console's through the runner's own bundle method. Each must hand every
    in-memory record of the one list, and its late records must write every
    late record of it; and a window recorded during the run must be in each
    one's WINDOWS-TO-FRONT.txt, so an empty record cannot satisfy it.
    """
    from platterpus import run_bundle_records
    from platterpus.ui.dialogs import quiet_presentation

    texts = {r.name for r in run_bundle_records.TEXT_RECORDS}
    lates = {r.name for r in run_bundle_records.LATE_RECORDS}
    assert texts and lates, "floor: the one list names records of both kinds"

    session_seen: dict[str, object] = {}

    def recorder(**kwargs: object) -> BundleResult:
        session_seen.update(kwargs)
        return BundleResult(path=Path("/dev/null"))

    monkeypatch.setattr("platterpus.test_session.build_bundle", recorder)
    win = _start(window, session, process_until)
    marker = QWidget()
    marker.setWindowTitle("R363 marker")
    quiet_presentation._record(marker, "shown")
    report = _a_run_that_ripped()
    _finish(win, process_until, report)
    console_seen = _console_bundle_kwargs(tmp_path, monkeypatch, report)
    marker.deleteLater()

    for path, seen in (("session", session_seen), ("console", console_seen)):
        given = seen.get("extra_text")
        assert isinstance(given, dict), (path, sorted(seen))
        assert set(given) == texts, (path, sorted(given))
        assert "R363 marker" in str(given["WINDOWS-TO-FRONT.txt"]), path
        late = seen.get("late_text")
        assert callable(late), (path, sorted(seen))
        written = late(())
        assert set(written) == lates, (path, sorted(written))
        sources = str(written[run_bundle_records.SOURCES_NAME])
        assert "RECORDS THIS BUNDLE WAS MEANT TO CARRY" in sources, path


def test_the_session_packs_only_after_a_stopped_cyanrip_steps_reader_lets_go(
    window, session, process_until, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TASKS R258, at the session: the same wait as the script run's own bundle.

    A `rip` step's rip is waited for by `_acceptance_rip_at_end`; a `cyanrip`
    step stopped mid-read was not, and the session packed beside its reader.
    The runner names the step's drive; the stand-in ask holds the drive until
    the test lets it go, and the packing must come after.
    """
    from platterpus import reader_release

    events: list[str] = []
    let_go = threading.Event()
    captured: dict[str, object] = {}

    def held_ask(device: str, **_kwargs: object) -> bool | None:
        events.append(f"asked {device}")
        let_go.wait(timeout=10.0)
        events.append("let go")
        return True

    def fake_finish(layout: object, **kwargs: object) -> BundleResult:
        events.append("packed")
        captured.update(kwargs)
        return BundleResult(path=Path("/dev/null"))

    monkeypatch.setattr(reader_release, "await_reader_released", held_ask)
    monkeypatch.setattr("platterpus.test_session.finish_session", fake_finish)
    win = _start(window, session, process_until)
    console = win._acceptance_console
    assert console is not None
    # What the runner holds after `stop()` killed a `cyanrip -d /dev/sr9` step.
    console._runner = SimpleNamespace(  # type: ignore[assignment]  # the one method the session reads
        readers_to_release=lambda: ("/dev/sr9",), running=False
    )
    console.run_finished.emit(_a_run_that_ripped())
    thread = win._acceptance_bundle_thread
    assert thread is not None, "no bundle daemon was started"
    try:
        assert process_until(lambda: bool(events)), "the drive was never asked about"
        process_until(lambda: False, timeout=0.2)  # time in which it could pack
        held = list(events)
    finally:
        let_go.set()
        assert process_until(lambda: not thread.is_alive()), "the bundle daemon wedged"
    assert held == ["asked /dev/sr9"], f"packed while the reader held the drive: {held}"
    assert events == ["asked /dev/sr9", "let go", "packed"], events
    facts = captured.get("facts")
    assert isinstance(facts, dict), captured.keys()
    fact = str(facts.get(reader_release.PACK_FACT_KEY, ""))
    assert "/dev/sr9: let go" in fact, fact


# --- a run with nothing in it must not pack an archive ------------------------


def _report_with(*steps: tuple[str, str]) -> object:
    """A `RunReport` whose steps carry the given (source, outcome) pairs."""
    from platterpus.uiscript.report import Outcome, RunReport, StepRecord

    report = RunReport(started_at="s", app_version="v")
    report.steps = [
        StepRecord(line_no=n, source=src, outcome=Outcome(out))
        for n, (src, out) in enumerate(steps, start=1)
    ]
    return report


def test_a_precondition_abort_packs_no_archive_and_offers_no_folder(
    window, session, shown_boxes, monkeypatch: pytest.MonkeyPatch
) -> None:
    """**The call site, not the predicate.**

    A revert probe graded the unit tests `unaffected` against deleting this
    guard — correctly, because they assert the *function* and this asserts the
    *caller*. That distinction cost a vacuous test earlier the same day, so the
    branch gets its own test at the place it actually runs.
    """
    launched: list[object] = []
    monkeypatch.setattr(
        type(window()),
        "_launch_acceptance_bundle",
        lambda self, *a, **k: launched.append(a),
    )
    win = window()
    win._acceptance_layout = object()  # type: ignore[assignment]  # armed enough

    win._on_acceptance_run_finished(
        _report_with(
            ("cyanrip --version", "pass"),
            ("expect-ripper-under-test", "fail"),
            # PREVENTED, in its wire spelling. Vocabulary 2 (round 18).
            ("rip", "blocked"),
        )
    )

    assert launched == [], "an archive was packed for a run that touched nothing"
    assert shown_boxes, "the operator was told nothing at all"
    said = shown_boxes[-1].text()
    assert "nothing to send" in said.casefold(), said
    assert "expect-ripper-under-test" in said, (
        f"the dialog must name the step that stopped it, not just the fact: {said}"
    )


def test_the_stop_dialog_prints_the_failed_steps_text_once(
    window, session, shown_boxes, process_until, tmp_path: Path, monkeypatch
) -> None:
    """The closing dialog shows the failed step's text ONCE (TASKS, 0.6.63 quick run).

    It shows the failed step in full and then *"Why it stopped"*, the run's own
    reason. That reason used to quote the failed step's whole detail — the fix and
    the banner included — so the operator read the same block twice, the second
    copy directly under the first. Driven through the real runner and the real
    `abort-if-failed`, because the reason is the runner's sentence, not ours.
    """
    from platterpus.uiscript.runner import ScriptRunner
    from platterpus.uiscript.script import parse

    launched: list[object] = []
    monkeypatch.setattr(
        type(window()),
        "_launch_acceptance_bundle",
        lambda self, *a, **k: launched.append(a),
    )
    runner = ScriptRunner(QWidget())
    runner.contain_in(tmp_path / "run")
    # What `cyanrip --version` leaves behind on an upstream build: a banner no
    # handshake record names, so section A's identity check fails as on the rig.
    runner._last_cyanrip_argv = ["cyanrip", "--version"]
    runner._last_cyanrip_output = "cyanrip 0.9.4 (upstream build, no fork tag)"
    script = (
        "log --- A. identity: which ripper is installed ---\n"
        "expect-ripper-under-test\n"
        "abort-if-failed the installed ripper is not the build the record names\n"
        "log the night that must not be spent"
    )
    reports: list[object] = []
    runner.finished.connect(reports.append)
    runner.start(parse(script), source=script)
    assert process_until(lambda: bool(reports)), "the run never finished"
    report = reports[0]
    failed = [s for s in report.steps if s.source == "expect-ripper-under-test"]
    assert failed, f"the identity step never ran: {report.steps}"
    lines = [line.strip() for line in failed[0].detail.splitlines() if line.strip()]
    assert len(lines) >= 3, f"the fixture's failure is not multi-line: {lines!r}"

    win = window()
    win._acceptance_layout = object()  # type: ignore[assignment]  # armed enough
    win._on_acceptance_run_finished(report)

    assert launched == [], "an archive was packed for a run that touched nothing"
    said = shown_boxes[-1].text()
    assert "Why it stopped" in said, f"the dialog lost its reason:\n{said}"
    for line in lines[1:]:
        assert said.count(line) == 1, (
            f"{line!r} appears {said.count(line)} times in the stop dialog — the "
            f"reason repeats the failed step's whole text:\n{said}"
        )
    # The first line is quoted by the reason as well as shown with the step, and
    # that pair is the intended shape: the reason names what stopped the run.
    assert said.count(lines[0]) == 2, (
        f"the reason no longer names the failed step's first line:\n{said}"
    )


def test_a_run_that_ripped_still_packs_its_archive(
    window, session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The direction that must never break: suppressing this loses a disc pass."""
    launched: list[object] = []
    monkeypatch.setattr(
        type(window()),
        "_launch_acceptance_bundle",
        lambda self, *a, **k: launched.append(a),
    )
    win = window()
    win._acceptance_layout = object()  # type: ignore[assignment]

    win._on_acceptance_run_finished(
        _report_with(("rip", "pass"), ("expect-rip-complete", "fail"))
    )

    assert launched, "a run that ripped was denied its evidence archive"


def test_a_run_its_missing_drive_ended_still_packs_its_archive(
    window, session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TASKS R419: the drive went before any step read a disc, and the run stopped
    for it. By its steps alone that run "produced nothing", and the app log that
    says when the drive went would stay on the test computer. Driven through the
    real stop, so the flag is the runner's and not this test's.
    """
    from types import SimpleNamespace

    from platterpus.drive_presence import GONE, PRESENT, DrivePresence, KnownDrive
    from platterpus.drive_watch import DriveWatch
    from platterpus.uiscript import drive_gone_stop
    from platterpus.uiscript.runner import ScriptRunner
    from platterpus.uiscript.script import parse

    launched: list[object] = []
    monkeypatch.setattr(
        type(window()),
        "_launch_acceptance_bundle",
        lambda self, *a, **k: launched.append(a),
    )
    host = QWidget()
    host._drive_picker = SimpleNamespace(current_device=lambda: "/dev/sr0")
    host._drive_presence_probe = lambda _device: DrivePresence(GONE, "unplugged")
    host._drive_watch = DriveWatch()
    host._drive_watch.select(KnownDrive("/dev/sr0", "A DRIVE", "vm:a"), PRESENT, [])
    now = [0.0]
    monkeypatch.setattr(
        drive_gone_stop, "time", SimpleNamespace(monotonic=lambda: now[0])
    )
    runner = ScriptRunner(host)
    reports: list[object] = []
    runner.finished.connect(reports.append)
    runner.start(parse("expect-status no status line ever shows this\nlog later"))
    for _ in range(200):
        if reports:
            break
        now[0] += 5.0
        runner._tick()
        if runner._drive_ask is not None:
            runner._drive_ask.done.wait(5.0)
    assert reports, "the run never stopped"
    assert "A DRIVE (/dev/sr0) has been gone" in reports[0].ended_reason

    win = window()
    win._acceptance_layout = object()  # type: ignore[assignment]  # armed enough
    win._on_acceptance_run_finished(reports[0])

    assert launched, "the run its drive ended was denied its evidence archive"


def test_an_UNREADABLE_payload_still_packs_an_archive(
    window, session, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The doubtful case falls to the safe side.

    `_on_acceptance_run_finished` reads its payload through `getattr` on purpose,
    so a payload with no `produced_no_artifacts` must build the archive rather
    than skip it — 'we could not tell' is not 'there is nothing'.
    """
    launched: list[object] = []
    monkeypatch.setattr(
        type(window()),
        "_launch_acceptance_bundle",
        lambda self, *a, **k: launched.append(a),
    )
    win = window()
    win._acceptance_layout = object()  # type: ignore[assignment]

    win._on_acceptance_run_finished("not a RunReport at all")

    assert launched, "an unreadable report skipped the archive"


# --- A run's rip does not outlive the session (2026-10-04) -------------------


def test_the_session_waits_for_a_rip_still_reading_before_it_packs(
    window, session, process_until, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The 2026-10-04 run was stopped while section N's rip was still reading,
    and in the same second the session restored the user's settings and packed
    its bundle around a log still being written. It now waits for the rip, keeps
    the session armed while it does, and the bundle says what it waited for.
    """
    from platterpus import test_session as provision

    launched: list[dict] = []
    monkeypatch.setattr(
        type(window()),
        "_launch_acceptance_bundle",
        lambda self, *a, **k: launched.append(k),
    )
    monkeypatch.setattr(provision, "RIP_POLL_MS", 20)
    win = window()
    win._acceptance_layout = object()  # type: ignore[assignment]  # armed enough
    win._rip_worker = object()  # type: ignore[assignment]  # still reading

    win._on_acceptance_run_finished(_report_with(("rip", "pass")))
    assert launched == [], "the bundle was packed around a rip still reading"
    assert win._acceptance_layout is not None, "the session ended under the rip"

    win._rip_worker = None  # the cancel lands; the worker is released
    assert process_until(lambda: bool(launched), timeout=5), "never packed"
    note = launched[0]["facts"]["rip at the end of the run"]
    assert "waited" in note, note
    assert win._acceptance_layout is None


def test_the_session_waits_for_a_cancelled_rips_rescue_before_it_packs(
    window, session, process_until, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TASKS R409, the owner's *Close the console* test of 2026-12-22: the cancel
    armed the rescue's 5 s countdown, the rip stopped 1.25 s later, and the
    bundle was packed at 3 s, before the rescue had asked whether anything still
    held the drive. The session now waits for its answer and carries it, and a
    rescue with no thread yet (the countdown running) is waited for too."""
    import threading

    from platterpus import test_session as provision

    launched: list[dict] = []
    monkeypatch.setattr(
        type(window()),
        "_launch_acceptance_bundle",
        lambda self, *a, **k: launched.append(k),
    )
    monkeypatch.setattr(provision, "RIP_POLL_MS", 20)
    win = window()
    win._acceptance_layout = object()  # type: ignore[assignment]
    win._rip_worker = None  # the rip has stopped
    win._force_stop_timer.start(60_000)  # the countdown, still running
    answered = threading.Event()

    def rescue() -> None:
        answered.wait(5.0)
        win._rescue_outcome.append("released on its own")

    try:
        win._on_acceptance_run_finished(_report_with(("rip", "pass")))
        assert launched == [], "packed while the rescue's countdown was running"
        thread = threading.Thread(target=rescue, daemon=True)
        thread.start()
        win._force_stop_thread = thread
        win._force_stop_timer.stop()  # it fired: the rescue is asking now
        assert not process_until(lambda: bool(launched), timeout=0.3)
        assert win._acceptance_layout is not None, "the session ended under it"
    finally:
        answered.set()
        win._force_stop_timer.stop()
    thread.join(5.0)
    assert process_until(lambda: bool(launched), timeout=5), "never packed"
    fact = launched[0]["facts"]["post-cancel rescue at packing"]
    assert "waited" in fact and fact.endswith("released on its own"), fact


def test_a_rescue_that_never_answers_is_packed_around_and_named(
    window, session, process_until, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The wait is bounded, and what it could not learn is said, not left out."""
    from platterpus import test_session as provision

    launched: list[dict] = []
    monkeypatch.setattr(
        type(window()),
        "_launch_acceptance_bundle",
        lambda self, *a, **k: launched.append(k),
    )
    monkeypatch.setattr(provision, "RIP_POLL_MS", 20)
    monkeypatch.setattr(provision, "rescue_wait_s", lambda: 0.2)
    win = window()
    win._acceptance_layout = object()  # type: ignore[assignment]
    win._rip_worker = None
    win._force_stop_timer.start(60_000)
    try:
        win._on_acceptance_run_finished(_report_with(("rip", "pass")))
        assert process_until(lambda: bool(launched), timeout=5), "never packed"
    finally:
        win._force_stop_timer.stop()
    fact = launched[0]["facts"]["post-cancel rescue at packing"]
    assert "STILL RUNNING" in fact and "not determined" in fact, fact


def test_the_rescue_wait_covers_its_countdown_and_its_own_wait() -> None:
    """The bound is asked of the modules that own its parts, so it cannot be
    shorter than what it waits for."""
    from platterpus import test_session
    from platterpus.cancel_rescue import RESCUE_READ_WAIT_S
    from platterpus.drive_control import FORCE_STOP_COUNTDOWN_S

    assert test_session.rescue_wait_s() > RESCUE_READ_WAIT_S + FORCE_STOP_COUNTDOWN_S


def test_a_rip_that_will_not_stop_is_packed_around_and_named(
    window, session, process_until, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The wait is bounded: a run must not be held forever by a rip that will
    not stop. Past the bound the bundle is packed and says the rip was STILL
    READING, so the absence of a footer in it is not read as anything else."""
    from platterpus import test_session as provision

    launched: list[dict] = []
    monkeypatch.setattr(
        type(window()),
        "_launch_acceptance_bundle",
        lambda self, *a, **k: launched.append(k),
    )
    monkeypatch.setattr(provision, "RIP_POLL_MS", 20)
    monkeypatch.setattr(provision, "rip_wait_s", lambda: 0.2)
    win = window()
    win._acceptance_layout = object()  # type: ignore[assignment]
    win._rip_worker = object()  # type: ignore[assignment]  # never stops
    try:
        win._on_acceptance_run_finished(_report_with(("rip", "pass")))
        assert process_until(lambda: bool(launched), timeout=5), "never packed"
    finally:
        win._rip_worker = None
    note = launched[0]["facts"]["rip at the end of the run"]
    assert "STILL READING" in note, note


def test_the_session_waits_for_the_post_rip_checks_before_it_packs(
    window, session, process_until, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Run B, 2026-10-21: the rip stopped at 23:46:21, the session packed its
    bundle from 23:46:22, and the CTDB and FLAC results landed at 23:47:29 and
    23:47:34, so the bundled report said `verification_result_missing`. The
    session now waits for the post-rip checks too, and says it did."""
    import threading

    from platterpus import test_session as provision

    launched: list[dict] = []
    monkeypatch.setattr(
        type(window()),
        "_launch_acceptance_bundle",
        lambda self, *a, **k: launched.append(k),
    )
    monkeypatch.setattr(provision, "RIP_POLL_MS", 20)
    win = window()
    win._acceptance_layout = object()  # type: ignore[assignment]
    win._rip_worker = None  # the rip has stopped
    done = threading.Event()
    ctdb = threading.Thread(target=lambda: done.wait(5.0), daemon=True)
    ctdb.start()
    win._ctdb_thread = ctdb  # its CTDB check is still running
    try:
        win._on_acceptance_run_finished(_report_with(("rip", "pass")))
        assert launched == [], "packed while a post-rip check was still running"
        assert win._acceptance_layout is not None, "the session ended under it"
    finally:
        done.set()
    ctdb.join(5.0)
    assert process_until(lambda: bool(launched), timeout=5), "never packed"
    facts = launched[0]["facts"]
    assert "waited" in facts["post-rip checks at packing"], facts
    # The rip's own note survives the re-polls rather than being re-answered.
    assert facts["rip at the end of the run"] == "no rip was reading when the run ended"


def test_the_rips_note_survives_the_wait_for_its_post_rip_checks(
    window, session, process_until, monkeypatch: pytest.MonkeyPatch
) -> None:
    """New state the post-rip wait creates: the session re-polls after the rip
    has stopped, and asking about the rip again would answer "no rip was
    reading", which is false. The first answer is kept across the re-polls."""
    import threading

    from platterpus import test_session as provision

    launched: list[dict] = []
    monkeypatch.setattr(
        type(window()),
        "_launch_acceptance_bundle",
        lambda self, *a, **k: launched.append(k),
    )
    monkeypatch.setattr(provision, "RIP_POLL_MS", 20)
    win = window()
    win._acceptance_layout = object()  # type: ignore[assignment]
    win._rip_worker = object()  # type: ignore[assignment]  # still reading
    done = threading.Event()
    checks = threading.Thread(target=lambda: done.wait(5.0), daemon=True)
    checks.start()
    win._checksums_thread = checks
    try:
        win._on_acceptance_run_finished(_report_with(("rip", "pass")))
        win._rip_worker = None  # the rip stops; its checks keep running
        assert process_until(
            lambda: win._acceptance_post_rip_wait_since is not None, timeout=5
        ), "floor: the session never reached the post-rip wait"
    finally:
        done.set()
    assert process_until(lambda: bool(launched), timeout=5), "never packed"
    note = launched[0]["facts"]["rip at the end of the run"]
    assert "waited" in note and "still reading" in note, note


def test_post_rip_checks_that_outlast_the_wait_are_named_in_the_bundle(
    window, session, process_until, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Bounded: past `post_rip_wait_s` the bundle is packed and names the checks
    still running, so a report without their results is not read as complete."""
    import threading

    from platterpus import test_session as provision

    launched: list[dict] = []
    monkeypatch.setattr(
        type(window()),
        "_launch_acceptance_bundle",
        lambda self, *a, **k: launched.append(k),
    )
    monkeypatch.setattr(provision, "RIP_POLL_MS", 20)
    monkeypatch.setattr(provision, "post_rip_wait_s", lambda: 0.2)
    win = window()
    win._acceptance_layout = object()  # type: ignore[assignment]
    win._rip_worker = None
    done = threading.Event()
    flac = threading.Thread(target=lambda: done.wait(5.0), daemon=True)
    flac.start()
    win._flac_verify_thread = flac
    try:
        win._on_acceptance_run_finished(_report_with(("rip", "pass")))
        assert process_until(lambda: bool(launched), timeout=5), "never packed"
    finally:
        done.set()
    note = launched[0]["facts"]["post-rip checks at packing"]
    assert "STILL RUNNING" in note and "flac_verify" in note, note


def test_with_no_rip_running_the_session_packs_at_once_and_says_so(
    window, session, monkeypatch: pytest.MonkeyPatch
) -> None:
    launched: list[dict] = []
    monkeypatch.setattr(
        type(window()),
        "_launch_acceptance_bundle",
        lambda self, *a, **k: launched.append(k),
    )
    win = window()
    win._acceptance_layout = object()  # type: ignore[assignment]
    win._on_acceptance_run_finished(_report_with(("rip", "pass")))
    assert launched, "a run with no rip running was not packed at once"
    assert launched[0]["facts"]["rip at the end of the run"] == (
        "no rip was reading when the run ended"
    )


def test_the_bundle_names_the_ripper_processes_the_host_sees(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Tri-state, from the exit check's own probe: none, the processes, or not
    determined, never an empty answer read as none."""
    from platterpus import drive_control
    from platterpus.test_session import ripper_processes_fact as _ripper_processes_fact

    key = "ripper processes when packed"
    monkeypatch.setattr(drive_control, "running_readers", lambda: ())
    assert _ripper_processes_fact() == {key: "none"}
    monkeypatch.setattr(drive_control, "running_readers", lambda: ("4242 cyanrip",))
    assert _ripper_processes_fact() == {key: "STILL RUNNING: 4242 cyanrip"}
    monkeypatch.setattr(drive_control, "running_readers", lambda: None)
    assert "not determined" in _ripper_processes_fact()[key]


# --- The user's settings survive the run (2026-09-23) --------------------


def test_the_users_own_settings_come_back_when_the_run_finishes(
    window, session, process_until, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The run writes test values; the person gets THEIR settings back.

    It used to end on the shipped defaults, so a user on Archival Exact with the
    beta ripper channel, debug logging and the EAC log on lost all four. The
    script's own comment said it could not do better; the app can.
    """
    monkeypatch.setattr(
        "platterpus.test_session.finish_session",
        lambda layout, **kwargs: BundleResult(path=Path("/dev/null")),
    )
    # The user's settings are what the window held BEFORE the session: arming it
    # also points the rips into the session folder, which is a run value too.
    win = window()
    original = dataclasses.replace(win._config)
    assert win.run_acceptance_session("full") is True
    assert process_until(lambda: session.runs)
    # What the script does to the live config while it runs.
    win._config = dataclasses.replace(
        win._config, output_format="wav", max_retries=3, write_eac_log_after_rip=False
    )

    _finish(win, process_until)

    assert _settings_only(win._config) == _settings_only(original), (
        "the run's test values were left in place"
    )


def _settings_only(config: Config) -> dict[str, object]:
    """The user's settings — everything but the app's own bookkeeping."""
    from platterpus.config import APP_STATE_FIELDS

    return {
        k: v for k, v in dataclasses.asdict(config).items() if k not in APP_STATE_FIELDS
    }


def test_restoring_settings_leaves_the_apps_own_state_alone(
    window, session, process_until
) -> None:
    """The first version restored EVERYTHING, and this is what it broke.

    During a run the app answers its own first-run questions (here, the host
    setup offer); putting `host_setup_prompted` back to False would re-ask it
    after every acceptance run.
    """
    win = _start(window, session, process_until)
    win._config = dataclasses.replace(
        win._config, host_setup_prompted=True, output_format="wav"
    )

    win.close()

    assert win._config.host_setup_prompted is True, "an answered prompt was re-armed"
    assert win._config.output_format != "wav", "the run's test value survived"


def test_the_users_settings_come_back_when_the_run_is_cut_short(
    window, session, process_until
) -> None:
    """The case the script's own reset can never reach: it stopped partway.

    Closing the window mid-run is one of those exits; a run that died in the
    format sections would otherwise leave the user ripping WAV.
    """
    win = window()
    original = dataclasses.replace(win._config)
    assert win.run_acceptance_session("full") is True
    assert process_until(lambda: session.runs)
    win._config = dataclasses.replace(win._config, output_format="wav")

    win.close()

    assert _settings_only(win._config) == _settings_only(original), (
        "an aborted run left its test values behind"
    )


def test_the_session_bundle_records_every_setting_before_and_during_the_run(
    window, session, process_until, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`SETTINGS.json`: what the run RAN under, which config.toml cannot say.

    The bundle's copy of config.toml is read after the user's settings are
    restored, so it describes the user, not the run. The maintainer's ask
    (2026-09-23): the run should "report all" its settings as a double check.
    """
    import json

    captured: dict[str, object] = {}

    def fake_finish(layout: object, **kwargs: object) -> BundleResult:
        captured.update(kwargs)
        return BundleResult(path=Path("/dev/null"))

    monkeypatch.setattr("platterpus.test_session.finish_session", fake_finish)
    win = _start(window, session, process_until)
    win._config = dataclasses.replace(win._config, output_format="wav", max_retries=3)
    _finish(win, process_until)

    embedded = _embedded(captured)
    assert "SETTINGS.json" in embedded, sorted(embedded)
    record = json.loads(str(embedded["SETTINGS.json"]))
    from platterpus.user_settings import user_setting_names

    assert set(record["run_ended_with"]) == set(user_setting_names())
    assert record["run_ended_with"]["output_format"] == "wav"
    assert record["before_run"]["output_format"] != "wav"
    assert {"output_format", "max_retries"} <= set(record["changed_by_run"])
    # And the restore still happened: the record did not replace it.
    assert win._config.output_format != "wav"


# --- Everything in ONE folder (maintainer, 2026-09-24) ------------------------


def test_the_run_rips_into_the_session_folder_and_gives_the_folders_back(
    window, session, process_until, monkeypatch: pytest.MonkeyPatch
) -> None:
    """*"keep this all contained to 1 folder"* — the rips too, and not the library.

    Arming points `output_dir` at the session's `rips` and empties `library_dir`,
    so a test album never lands in, or is moved into, the user's music. Both come
    back when the run ends.
    """
    monkeypatch.setattr(
        "platterpus.test_session.finish_session",
        lambda layout, **kwargs: BundleResult(path=Path("/dev/null")),
    )
    win = window()
    win._config = dataclasses.replace(win._config, library_dir="/music/library")
    before = dataclasses.replace(win._config)
    assert win.run_acceptance_session("full") is True
    layout = win._acceptance_layout
    assert layout is not None
    assert win._config.output_dir == str(layout.rips)
    assert win._config.library_dir == ""
    assert layout.rips.is_dir() and layout.rips.parent == layout.root
    assert process_until(lambda: session.runs)

    _finish(win, process_until)

    assert win._config.output_dir == before.output_dir
    assert win._config.library_dir == "/music/library"


def test_the_bundle_and_the_run_folder_are_inside_the_session_folder(
    window, session, process_until, monkeypatch: pytest.MonkeyPatch
) -> None:
    """ONE bundle, in the folder of files to send; the runner writes into the
    session folder and packs none.

    A run used to write its transcript, report and screenshots under the app's
    data directory and pack a SECOND bundle beside them, while the session's
    bundle went to `~/Downloads` — two files each logged as *"SEND THIS ONE
    FILE"*. From R270 (2026-12-05) the one bundle is in the folder of files to
    send beside the session folders, named for the test.
    """
    captured: dict[str, object] = {}

    def fake_finish(layout: object, **kwargs: object) -> BundleResult:
        captured["layout"] = layout
        captured.update(kwargs)
        return BundleResult(path=Path("/dev/null"))

    monkeypatch.setattr("platterpus.test_session.finish_session", fake_finish)
    win = _start(window, session, process_until)
    layout = win._acceptance_layout
    assert layout is not None
    # The console hands the folder to the runner it creates (the stubbed
    # `run_now` here creates none; `test_uiscript_rip_verbs` covers the runner).
    assert session.runs[-1]._contain_next_run_in == layout.run_dir, (
        "the run was not pointed at the session folder"
    )
    from platterpus.paths import send_dir

    assert layout.bundle.parent == send_dir(layout.root.parent.parent)
    assert layout.bundle.name.startswith("platterpusFullacceptance")
    assert layout.run_dir.parent == layout.evidence

    _finish(win, process_until)

    assert captured.get("layout") is layout
    album_dirs_roots = win._acceptance_album_roots(layout)
    assert layout.rips in album_dirs_roots


# --- Run sizes --------------------------------------------------------------


def test_the_session_hands_its_run_size_to_the_console(
    window, session, process_until, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The size chosen at the start reaches the runner, through the console."""
    sized: list[str] = []
    real = ScriptConsoleDialog.size_next_run

    def record(self: ScriptConsoleDialog, size: str) -> None:
        sized.append(size)
        real(self, size)

    monkeypatch.setattr(ScriptConsoleDialog, "size_next_run", record)
    win = window()
    assert win.run_acceptance_session(size="quick") is True
    assert process_until(lambda: bool(session.runs))
    assert sized == ["quick"]


def test_the_session_always_takes_its_size_and_asks_no_question() -> None:
    """TASKS R262 (the owner, 2026-12-04): the "Which run?" box was reachable only
    when no size was passed, and Run tests always passes one, so the box and the
    optional size are gone. Reverting either brings this back to red."""
    import inspect

    from platterpus.ui.main_window_provision import ProvisioningMixin

    size = inspect.signature(ProvisioningMixin.run_acceptance_session).parameters[
        "size"
    ]
    assert size.default is inspect.Parameter.empty, "the size is optional again"
    assert not hasattr(ProvisioningMixin, "_ask_acceptance_run_size")
    source = inspect.getsource(ProvisioningMixin)
    assert "Which run?" not in source


def test_an_unknown_size_is_refused_before_anything_is_created(window, session) -> None:
    win = window()
    with pytest.raises(ValueError, match="unknown run size"):
        win.run_acceptance_session(size="medium")
    assert win._acceptance_layout is None


# --- What the restore SAYS it put back (TASKS R106) ---------------------------
#
# The owner's Settings before the 0.7.117 Full run had Overread ticked. The run
# turned it off and was safe; the restore then turned it back on and logged only
# `restored your settings (the run had changed force_overread, …)`, no values.
# `-O` hung the owner's BDR-209D for about 23 minutes, and its bound is not yet
# verified on that drive (`docs/rig-session.md` → *Before you start*). So each
# restored field is logged with both values, the same list reaches the bundle's
# manifest facts, and Overread coming back on is said in the log and the
# closing dialog, without changing the user's choice.


def _run_that_changed(
    window, session, process_until, monkeypatch: pytest.MonkeyPatch, **user: object
) -> tuple[MainWindow, dict[str, object]]:
    """Arm a session over the user's ``user`` settings, let the "script" switch
    Overread off and WAV on, finish the run, and return the window and the
    facts the bundle was handed."""
    captured: dict[str, object] = {}

    def spy(layout: object, **kwargs: object) -> BundleResult:
        captured["facts"] = kwargs["facts"]
        return BundleResult(path=Path("/dev/null"))

    monkeypatch.setattr("platterpus.test_session.finish_session", spy)
    win = window()
    win._config = dataclasses.replace(win._config, **user)  # type: ignore[arg-type]  # Config fields by name
    assert win.run_acceptance_session("full") is True
    assert process_until(lambda: session.runs)
    # What `fullacceptance.txt` does to the live config while it runs.
    win._config = dataclasses.replace(
        win._config, force_overread=False, output_format="wav"
    )
    _finish(win, process_until)
    facts = captured["facts"]
    assert isinstance(facts, dict)
    return win, facts


def test_each_restored_setting_is_logged_with_the_runs_value_and_yours(
    window, session, process_until, monkeypatch, caplog: pytest.LogCaptureFixture
) -> None:
    import logging

    with caplog.at_level(logging.INFO, logger="platterpus"):
        win, facts = _run_that_changed(
            window, session, process_until, monkeypatch, force_overread=True
        )
    assert "restored force_overread: the run had False, yours is True" in caplog.text, (
        caplog.text
    )
    assert "restored output_format: the run had 'wav', yours is 'flac'" in (
        caplog.text
    ), caplog.text
    # The same list, in the facts the bundle's manifest renders.
    said = str(facts["your settings"])
    assert "force_overread: the run had False, yours is True" in said, said
    assert "output_format: the run had 'wav', yours is 'flac'" in said, said


def test_overread_coming_back_on_is_said_in_the_log_and_the_closing_dialog(
    window,
    session,
    process_until,
    monkeypatch,
    shown_boxes,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """And the user's choice is KEPT: the warning names the risk, it does not
    untick the box."""
    import logging

    from platterpus.user_settings import OVERREAD_RESTORED_NOTE

    with caplog.at_level(logging.INFO, logger="platterpus"):
        win, facts = _run_that_changed(
            window, session, process_until, monkeypatch, force_overread=True
        )
    assert win._config.force_overread is True, "the restore changed the choice"
    warned = [
        r
        for r in caplog.records
        if r.levelno == logging.WARNING and OVERREAD_RESTORED_NOTE in r.getMessage()
    ]
    assert warned, caplog.text
    assert shown_boxes, "no closing dialog"
    closing = shown_boxes[-1].text()
    assert "Acceptance run finished" == shown_boxes[-1].windowTitle()
    assert OVERREAD_RESTORED_NOTE in closing, closing
    assert "23 minutes" in closing
    assert str(facts["overread after the run"]).startswith("ON, put back"), facts


def test_no_overread_warning_when_the_user_had_it_off(
    window,
    session,
    process_until,
    monkeypatch,
    shown_boxes,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The control: the run changed other settings, Overread stayed off, and a
    warning about it would be a false alarm."""
    import logging

    from platterpus.user_settings import OVERREAD_RESTORED_NOTE

    with caplog.at_level(logging.INFO, logger="platterpus"):
        win, facts = _run_that_changed(
            window, session, process_until, monkeypatch, force_overread=False
        )
    assert OVERREAD_RESTORED_NOTE not in caplog.text
    assert OVERREAD_RESTORED_NOTE not in shown_boxes[-1].text()
    assert facts["overread after the run"] == "off"
    assert "output_format: the run had 'wav', yours is 'flac'" in str(
        facts["your settings"]
    )


def test_a_run_with_nothing_to_send_also_says_overread_is_back_on(
    window, session, shown_boxes, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The other closing dialog: a precondition abort packs no archive, and the
    restore still ran, so the warning belongs in its text as well."""
    from platterpus.user_settings import OVERREAD_RESTORED_NOTE

    win = window()
    monkeypatch.setattr(
        type(win), "_launch_acceptance_bundle", lambda self, *a, **k: None
    )
    win._acceptance_layout = object()  # type: ignore[assignment]  # armed enough
    win._acceptance_user_config = dataclasses.replace(win._config, force_overread=True)
    win._config = dataclasses.replace(win._config, force_overread=False)

    win._on_acceptance_run_finished(
        _report_with(("expect-ripper-under-test", "fail"), ("rip", "blocked"))
    )

    said = shown_boxes[-1].text()
    assert "nothing to send" in said.casefold(), said
    assert OVERREAD_RESTORED_NOTE in said, said
    assert win._config.force_overread is True


def test_the_closing_message_says_the_per_rip_bundles_are_not_the_file_to_send(
    window, session, process_until, shown_boxes, quick_bundle
) -> None:
    """The 2026-11-03 Full run left 20 per-rip bundles (89.8 MB) in the session
    folder's `ripbundles`, each made for its rip's Send button (the design,
    `test_session.SessionLayout.rip_bundles`), while the message said "Send this
    one file" and named the folder as holding everything. It now names them and
    says the one file carries the same."""
    from platterpus.test_session import RIP_BUNDLES_DIR

    win = _start(window, session, process_until)
    _finish(
        win,
        process_until,
        RunReport(started_at="t", app_version="v", steps=_steps(Outcome.PASS)),
    )
    text = shown_boxes[-1].text()
    assert "Send this one file" in text, text
    assert RIP_BUNDLES_DIR in text and "no need to send those" in text, text


def test_run_messages_name_the_test_that_ran_not_acceptance(
    window, session, shown_boxes, tmp_path: Path
) -> None:
    """Gap G33 (TASKS R305): a Disc census or Drive tests run was told "The
    acceptance test cannot run" or "Acceptance run finished". Through the Run
    tests screen's own entry point, a census whose file is gone is refused in a
    box whose title names the census."""
    from platterpus.uiscript import run_sizes
    from platterpus.uiscript.chosen_test import ChosenTest

    win = window()
    choice = ChosenTest(
        name="census",
        title="Disc census",
        size=run_sizes.QUICK,
        text="log census\n",
        path=tmp_path / "gone.txt",
    )
    assert win.run_chosen_test(choice) is False
    assert shown_boxes, "the refusal said nothing"
    title = shown_boxes[-1].windowTitle()
    assert "Disc census" in title, title
    assert "acceptance" not in title.casefold(), title


def test_a_finished_census_is_called_a_census(
    window, session, shown_boxes, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Gap G33: the end of a run names the test too, here on the nothing-to-send
    path a census that stops early reaches."""
    monkeypatch.setattr(
        type(window()), "_launch_acceptance_bundle", lambda self, *a, **k: None
    )
    win = window()
    win._acceptance_layout = object()  # type: ignore[assignment]  # armed enough
    win._acceptance_test_title = "Disc census"
    win._on_acceptance_run_finished(_report_with(("expect-disc", "fail")))
    title = shown_boxes[-1].windowTitle()
    assert title == "“Disc census” stopped early — nothing to send", title


def test_nothing_to_send_names_the_kept_session_folder_and_the_by_hand_step(
    window, session, shown_boxes, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Gap G22 (TASKS R295): the "nothing to send" box said to fix the step and
    start again, and never that the session folder was kept or how a run that
    read the drive is sent by hand. It now names the folder and the step."""
    from platterpus.help_content import ISSUES_URL

    monkeypatch.setattr(
        type(window()), "_launch_acceptance_bundle", lambda self, *a, **k: None
    )
    win = window()
    win._acceptance_layout = object()  # type: ignore[assignment]  # armed enough
    root = tmp_path / "session-20261209"
    win._acceptance_root = root
    win._on_acceptance_run_finished(_report_with(("expect-disc", "fail")))
    said = shown_boxes[-1].text()
    assert "nothing to send" in shown_boxes[-1].windowTitle().casefold()
    assert str(root) in said, said
    assert "Compress" in said and ISSUES_URL in said, said


# --- A session folder that leaves its place mid-run (TASKS R436) ---------------


def test_a_moved_session_folder_is_packed_from_where_it_is(
    window, session, process_until, tmp_path: Path
) -> None:
    """The owner's Full acceptance run of 2026-12-25: its folder left mid-rip, and
    the bundle carried no transcript, no picture and none of the first rips.

    The real runner notices, the real session packs, and the archive on disk is
    what is read: the early capture and the early rip's log are in it, from where
    the folder was moved to, beside what the run wrote after.
    """
    import tarfile

    from platterpus.uiscript.runner import ScriptRunner
    from platterpus.uiscript.script import parse

    win = _start(window, session, process_until)
    layout = win._acceptance_layout
    assert layout is not None
    runner = ScriptRunner(QWidget())
    runner.contain_in(layout.run_dir, rips=layout.rips)
    reports: list[object] = []
    runner.finished.connect(reports.append)
    runner.start(parse("wait 1\nlog the run went on"))
    (layout.run_dir / "kernelearly.txt").write_text("ata2: early\n", encoding="utf-8")
    album = layout.rips / "Artist" / "Early Album"
    album.mkdir(parents=True)
    (album / "Early Album.log").write_text(
        "cyanrip 0.9.4 (0.9.4-rc3+platterpus.40)\nRipping errors: 0\n",
        encoding="utf-8",
    )
    trash = tmp_path / "Trash"
    trash.mkdir()
    layout.root.rename(trash / layout.root.name)
    assert process_until(lambda: bool(reports)), "the run never ended"
    report = reports[0]
    # The bundle is withheld from a run that read no disc; this one did.
    report.steps.extend(_a_run_that_ripped().steps)  # type: ignore[attr-defined]

    _finish(win, process_until, report)

    assert layout.bundle.is_file(), "no bundle was written"
    with tarfile.open(layout.bundle) as archive:
        names = archive.getnames()
    for wanted in (
        "transcript.txt",
        "report.json",
        "kernelearly.txt",
        "Early Album.log",
    ):
        assert any(name.endswith(wanted) for name in names), (wanted, names)


def test_a_transcript_is_written_though_its_folder_is_gone(
    window, session, process_until
) -> None:
    """The last write of a session makes its folder: on 2026-12-26 it did not, and
    the transcript that was in memory went nowhere."""
    import shutil

    win = _start(window, session, process_until)
    layout = win._acceptance_layout
    assert layout is not None
    shutil.rmtree(layout.root)
    _finish(win, process_until)
    assert layout.transcript.is_file()


# --- A test that was cut short gets its file at the next start (TASKS R510) ---


@pytest.fixture()
def end_of_process(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Callable[[], None]]:
    """What the system does with a run's lock when its process ends, however it does.

    With an output folder of its own: every session of this file leaves one in the
    folder the tests share, and here each would be a test cut short.
    """
    output = tmp_path / "output-platterpus"
    monkeypatch.setattr(paths, "OUTPUT_DIR", output)
    monkeypatch.setattr(paths, "TESTS_DIR", paths.tests_dir(output))
    monkeypatch.setattr(paths, "SEND_DIR", paths.send_dir(output))

    def end() -> None:
        for file in session_marker._held.values():
            file.close()
        session_marker._held.clear()

    yield end
    end()


def _notes(win: MainWindow) -> list[str]:
    return [
        label.text()
        for label in win.statusBar().findChildren(QLabel)
        if label.accessibleName() == "Unfinished test note"
    ]


@pytest.mark.parametrize("ended_by", ["a closed window", "a crash"])
def test_a_test_cut_short_is_packed_at_the_next_start(
    window,
    live_run,
    process_until,
    end_of_process: Callable[[], None],
    monkeypatch: pytest.MonkeyPatch,
    ended_by: str,
) -> None:
    """The owner's first try at the short test (2026-12-28) left a folder and no file."""
    from platterpus.ui import main_window_unfinished_tests

    monkeypatch.setattr(main_window_unfinished_tests, "_TOOLS_WAIT_S", 0.0)
    win = _start(window, live_run, process_until)
    layout = win._acceptance_layout
    assert layout is not None
    so_far = layout.run_dir / "transcript.txt"
    # The transcript is written as the test goes: this is all a crash leaves.
    assert process_until(so_far.exists)
    assert "batch that is still running" in so_far.read_text("utf-8")
    assert UNFINISHED in so_far.read_text("utf-8")
    assert session_marker.is_running(layout.root)
    assert unfinished_tests.find(paths.OUTPUT_DIR) == []

    left_by_a_crash = so_far.read_text("utf-8")
    win.close()
    if ended_by == "a crash":
        so_far.write_text(left_by_a_crash, encoding="utf-8")
        (layout.run_dir / "report.json").unlink()
    else:
        assert UNFINISHED not in so_far.read_text("utf-8")
    assert not layout.bundle.exists()
    end_of_process()

    following = window()
    packing = following.pack_unfinished_tests()
    assert process_until(lambda: not packing.is_alive(), timeout=30)
    assert process_until(lambda: bool(_notes(following)))
    assert "That file is there now." in _notes(following)[0]
    with tarfile.open(layout.bundle) as tar:
        names = tar.getnames()
        (name,) = [n for n in names if n.endswith("session/transcript.txt")]
        file = tar.extractfile(name)
        assert file is not None and b"batch that is still running" in file.read()
    assert any(n.endswith("/log.txt") for n in names), names
    # Said once: the start after that has nothing to do.
    window().pack_unfinished_tests().join(30)
    assert unfinished_tests.find(paths.OUTPUT_DIR) == []


def test_a_test_that_ended_says_so_in_its_folder(
    window, session, process_until, end_of_process: Callable[[], None]
) -> None:
    win = _start(window, session, process_until)
    layout = win._acceptance_layout
    assert layout is not None
    _finish(win, process_until)
    note = session_marker.read(layout.root)
    assert note is not None and note.packed == layout.bundle.name
    end_of_process()
    assert unfinished_tests.find(paths.OUTPUT_DIR) == []


def test_a_test_whose_packing_failed_is_packed_at_the_next_start(
    window,
    session,
    process_until,
    end_of_process: Callable[[], None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with monkeypatch.context() as broken:
        broken.setattr(
            "platterpus.test_session.finish_session",
            lambda layout, **kwargs: BundleResult(error="No space left on device"),
        )
        win = _start(window, session, process_until)
        layout = win._acceptance_layout
        assert layout is not None
        _finish(win, process_until)
    (run,) = unfinished_tests.find(paths.OUTPUT_DIR)
    assert run.folder == layout.root


def test_a_test_with_nothing_to_send_is_not_packed_later(
    window, session, process_until, end_of_process: Callable[[], None]
) -> None:
    """It ended by itself and said what to fix: a file later would be for nothing."""
    win = _start(window, session, process_until)
    assert win._acceptance_console is not None
    report = RunReport(started_at="t", app_version="v")
    report.steps = [StepRecord(1, "expect-ripper-under-test", Outcome.FAIL)]
    assert report.produced_no_artifacts()
    win._acceptance_console.run_finished.emit(report)
    assert process_until(lambda: win._acceptance_layout is None)
    end_of_process()
    assert unfinished_tests.find(paths.OUTPUT_DIR) == []


def test_closing_on_a_test_says_what_becomes_of_it(
    window, session, process_until
) -> None:
    win = _start(window, session, process_until)
    said = win._closing_would_stop("Quitting")
    assert said == (
        "Quitting now stops the acceptance test. What the test has so far is packed "
        "into a file to send at the next start."
    )
    # After an uninstall there is no next start.
    assert "next start" not in win._closing_would_stop("Closing", app_stays=False)
