"""A run that ends where no code of ours can see it is reported by the next (R462)."""

from __future__ import annotations

import logging
import os
import signal
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from platterpus import crash_trace, diagnostics, paths

REPO = Path(__file__).resolve().parents[1]

#: The real start of the app, as far as the logs: `app.main` does these in this order.
_START = """
import sys
from platterpus import crash_trace, log_copies, logging_setup, qt_messages
logging_setup.configure_logging()
crash_trace.watch("Platterpus 9.9.9 (build test)")
log_copies.refresh_soon().join()
qt_messages.install()
from PySide6.QtCore import QCoreApplication, QThread
app = QCoreApplication([])
"""


class _Machine:
    """One person's home folder, and runs of the app's own start in it."""

    def __init__(self, home: Path) -> None:
        self.state = home / ".local/state/platterpus"
        self.logs = home / "Downloads/output-platterpus/logs"
        home.mkdir()
        self.env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith("XDG_") and key != "PYTHONFAULTHANDLER"
        } | {
            "HOME": str(home),
            "QT_QPA_PLATFORM": "offscreen",
            "PYTHONPATH": str(REPO / "src"),
        }

    def run(self, then: str = "") -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "-c", _START + textwrap.dedent(then)],
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )

    def problems(self) -> tuple[str, str]:
        return (
            (self.state / "problems.txt").read_text("utf-8"),
            (self.logs / "problems.txt").read_text("utf-8"),
        )


@pytest.fixture
def machine(tmp_path: Path) -> _Machine:
    return _Machine(tmp_path / "home")


def test_a_crash_in_a_library_is_in_both_logs_at_the_next_start(
    machine: _Machine,
) -> None:
    crashed = machine.run("""
        import ctypes
        def reads_a_bad_address():
            ctypes.string_at(0)
        reads_a_bad_address()
    """)
    assert crashed.returncode == -signal.SIGSEGV, crashed.stderr
    assert machine.run().returncode == 0
    for text in machine.problems():
        assert "an earlier run crashed inside a library and stopped at once" in text
        assert text.count("Segmentation fault") == 1, "logged once, not twice"
        assert "Platterpus 9.9.9 (build test), process " in text
        assert "Segmentation fault" in text and "reads_a_bad_address" in text


def test_qts_last_words_are_kept_with_the_trace(machine: _Machine) -> None:
    """The way our own threading rules were paid for: a running thread's object
    destroyed. Qt's sentence says why; the trace says which threads were running."""
    crashed = machine.run("""
        thread = QThread()
        thread.start()
        QThread.msleep(300)
        del thread
    """)
    assert crashed.returncode == -signal.SIGABRT, crashed.stderr
    # Qt's sentence reached the log at once; the trace needs the next start.
    assert "Destroyed while thread" in machine.problems()[0]
    machine.run()
    for text in machine.problems():
        report = text.split("an earlier run crashed inside a library")[1]
        assert "Qt stopped the program: QThread: Destroyed while thread" in report
        assert "Fatal Python error: Aborted" in report


_FROZEN = """
    from PySide6.QtCore import QTimer
    import time
    crash_trace.FREEZE_S = 1.0
    alive = QTimer()
    alive.timeout.connect(crash_trace.beat)
    alive.start(100)
    def blocks_the_window():
        time.sleep(2.5)
    QTimer.singleShot(500, blocks_the_window)
"""


@pytest.mark.parametrize("closed_by_force", [False, True])
def test_a_window_that_stopped_answering_says_what_it_was_doing(
    machine: _Machine, closed_by_force: bool
) -> None:
    how = (
        """
    import os, signal, threading
    threading.Timer(2.2, os.kill, (os.getpid(), signal.SIGKILL)).start()
"""
        if closed_by_force
        else """
    QTimer.singleShot(4000, app.quit)
"""
    )
    frozen = machine.run(_FROZEN + how + "    app.exec()\n")
    assert frozen.returncode == (-signal.SIGKILL if closed_by_force else 0)
    machine.run()
    for text in machine.problems():
        assert text.count("internal.earlier_run_froze") == 1, text
        assert "blocks_the_window" in text
        assert ("ended without closing" in text) is closed_by_force
        assert ("then went on" in text) is not closed_by_force


def test_a_window_that_answers_records_nothing(machine: _Machine) -> None:
    out = machine.run(
        _FROZEN.replace("time.sleep(2.5)", "time.sleep(0.2)")
        + "    QTimer.singleShot(2500, app.quit)\n    app.exec()\n"
    )
    assert out.returncode == 0, out.stderr
    machine.run()
    assert machine.problems() == ("", "")


def test_one_late_sign_of_life_is_not_a_freeze() -> None:
    """That the app gives one at all is in `test_app_smoke.py`, which starts it."""
    assert 2 * crash_trace.BEAT_S < crash_trace.FREEZE_S


def test_a_run_that_was_killed_is_named_and_one_that_closed_is_not(
    machine: _Machine,
) -> None:
    machine.run()
    killed = machine.run("import os, signal; os.kill(os.getpid(), signal.SIGKILL)")
    assert killed.returncode == -signal.SIGKILL
    machine.run()
    machine.run()
    for text in machine.problems():
        assert text.count("ended without closing") == 1, text


def test_the_way_out_that_skips_pythons_own_still_counts_as_closing(
    machine: _Machine,
) -> None:
    """`hard_exit`: closing with a stuck worker, and the restart after an update."""
    out = machine.run("""
        from platterpus import hard_exit
        hard_exit.exit_without_teardown(0, "a test")
    """)
    assert out.returncode == 0, out.stderr
    machine.run()
    assert "earlier run" not in machine.problems()[0]


def test_a_crash_while_closing_is_seen_too(machine: _Machine) -> None:
    """The crash of v0.5.8: a running worker keeps its own object alive until Python
    itself shuts down, which is after this run said that it closed."""
    out = machine.run("""
        class Worker(QThread):
            def run(self):
                self.msleep(20000)
        worker = Worker()
        worker.start()
        QThread.msleep(300)
    """)
    assert out.returncode == -signal.SIGABRT, out.stderr
    machine.run()
    text = machine.problems()[0]
    assert "crashed inside a library while it was closing" in text
    assert "Fatal Python error: Aborted" in text and "in run" in text


def test_an_error_python_cannot_raise_is_logged(machine: _Machine) -> None:
    machine.run("""
        class Thing:
            def __del__(self):
                raise ValueError("from the clean-up")
        Thing()
    """)
    assert "ValueError: from the clean-up" in machine.problems()[0]
    machine.run()  # the copy is made at the next start, when a run ended like this
    assert "ValueError: from the clean-up" in machine.problems()[1]


def test_a_run_still_going_is_left_alone(machine: _Machine) -> None:
    """Two copies of Platterpus, or the app and its command line, at one time."""
    first = subprocess.Popen(
        [sys.executable, "-c", _START + "print('up', flush=True); sys.stdin.read()"],
        env=machine.env,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )
    assert first.stdout is not None and first.stdin is not None
    try:
        assert first.stdout.readline() == "up\n"
        machine.run()
        assert "earlier run" not in machine.problems()[0]
        assert len(list(machine.state.glob("run-*.txt"))) == 2, "its file was taken"
    finally:
        first.kill()
        first.wait(timeout=30)
        first.stdin.close()
        first.stdout.close()
    machine.run()
    assert "ended without closing" in machine.problems()[0]


def test_the_files_do_not_pile_up(machine: _Machine) -> None:
    for _ in range(3):
        machine.run()
    names = [p.name for p in machine.state.iterdir()]
    kinds = sorted(n.split("-")[0] for n in names)
    assert kinds == ["log.txt", "problems.txt", "run"], names


def test_the_crash_reaches_copy_diagnostics(tmp_path: Path) -> None:
    """A person starts the app again after a crash, and then reports it."""
    (tmp_path / "run-20261227T000000Z-1.txt").write_text(
        "Platterpus 9.9.9, process 1\nFatal Python error: Aborted\n  File x\n",
        encoding="utf-8",
    )
    diagnostics.clear()
    try:
        assert len(crash_trace.report_earlier_runs(tmp_path)) == 1
        items = diagnostics.to_report_block()["items"]
        assert [i["code"] for i in items] == ["internal.earlier_run_crashed"]
        assert "Fatal Python error: Aborted" in items[0]["detail"]
    finally:
        diagnostics.clear()
    assert not list(tmp_path.iterdir())


def test_a_folder_that_cannot_be_written_does_not_stop_the_app(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(crash_trace, "_this_run", None)
    (tmp_path / "file").write_text("x", encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        crash_trace.watch("Platterpus", tmp_path / "file" / "state")
    assert "would leave no trace" in caplog.text
    crash_trace.note("nobody to write to")
    crash_trace.end()


@given(st.text())
def test_read_run_never_raises(text: str) -> None:
    run = crash_trace.read_run(text)
    assert run.started
    assert isinstance(run.ending, crash_trace.Ending)


@pytest.mark.parametrize(
    ("text", "ending"),
    [
        ("start\nended 2026\n", "CLOSED"),
        ("start\n", "STOPPED"),
        ("start\nTimeout (0:00:20)!\nThread 1\nended 2026\n", "FROZE"),
        ("start\nTimeout (0:00:20)!\nThread 1\n", "FROZE"),
        ("start\nTimeout (0:00:20)!\nFatal Python error: Aborted\n", "CRASHED"),
        ("start\nended 2026\nFatal Python error: Aborted\n", "CRASHED"),
        ("start\nQt stopped the program: the reason\n", "CRASHED"),
    ],
)
def test_each_ending_has_its_name(text: str, ending: str) -> None:
    assert crash_trace.read_run(text).ending is crash_trace.Ending[ending]


@pytest.mark.parametrize(
    ("text", "trace", "closed"),
    [
        ("start\n", "", False),
        ("start\nended 2026\n", "", True),
        ("start\nFatal\nmore\n", "Fatal\nmore", False),
        ("start\nended 2026\nFatal\n", "Fatal", True),
        ("", "", False),
    ],
)
def test_read_run(text: str, trace: str, closed: bool) -> None:
    run = crash_trace.read_run(text)
    assert (run.trace, run.closed) == (trace, closed)


def test_the_place_is_the_one_the_specification_names(
    machine: _Machine,
) -> None:
    """`~/.local/state`, or `$XDG_STATE_HOME` when it is set."""
    code = "from platterpus import paths; print(paths.PROBLEM_LOG_PATH)"
    said: list[str] = []
    for more in ({}, {"XDG_STATE_HOME": "/elsewhere"}):
        done = subprocess.run(
            [sys.executable, "-c", code],
            env=machine.env | more,
            capture_output=True,
            text=True,
            check=True,
        )
        said.append(done.stdout.strip())
    assert said == [
        str(machine.state / "problems.txt"),
        "/elsewhere/platterpus/problems.txt",
    ]
    assert paths.PROBLEM_LOG_PATH.parent == paths.LOG_PATH.parent


# --- what looks like a freeze and is not (TASKS R483) ---------------------------------


@pytest.fixture
def this_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> crash_trace._ThisRun:
    """A run of our own, with `faulthandler`'s countdown replaced by a list."""
    run = crash_trace._ThisRun(tmp_path / "state", "Platterpus 9.9.9")
    run.traces = True
    monkeypatch.setattr(crash_trace, "_this_run", run)
    counting: list[float] = []
    monkeypatch.setattr(
        crash_trace.faulthandler,
        "dump_traceback_later",
        lambda seconds, **_k: counting.append(seconds),
    )
    monkeypatch.setattr(
        crash_trace.faulthandler, "cancel_dump_traceback_later", counting.clear
    )
    run.counting = counting  # type: ignore[attr-defined]  # read by the tests
    return run


_TRACE = "Timeout (0:00:20)!\nThread 0x1 (most recent call first):\n  File x\n"


@pytest.mark.parametrize(
    ("since_the_last_beat", "stays"),
    [(5.0, False), (crash_trace.FREEZE_S - 0.1, False), (crash_trace.FREEZE_S, True)],
)
def test_a_night_asleep_is_not_a_window_that_stopped(
    this_run: crash_trace._ThisRun,
    monkeypatch: pytest.MonkeyPatch,
    since_the_last_beat: float,
    stays: bool,
) -> None:
    """Python's countdown can run on the wall clock, which goes on while the computer
    sleeps: at the moment it woke, a freeze was written of a window that never froze."""
    now = [1000.0]
    monkeypatch.setattr(crash_trace.time, "monotonic", lambda: now[0])
    crash_trace.beat()
    crash_trace.note("a line of ours")
    now[0] += 5.0
    crash_trace.beat()
    this_run.write(_TRACE.rstrip())
    now[0] += since_the_last_beat
    crash_trace.beat()
    crash_trace.note("written afterwards")
    text = this_run.path.read_text("utf-8")
    assert ("Timeout" in text) is stays
    assert "a line of ours\n" in text and text.endswith("written afterwards\n")
    assert "\0" not in text, "what follows a cut must join on"
    assert this_run.counting == [crash_trace.FREEZE_S]  # type: ignore[attr-defined]


def test_a_line_of_ours_is_never_taken_for_a_freeze(
    this_run: crash_trace._ThisRun,
) -> None:
    crash_trace.beat()
    crash_trace.note("Qt stopped the program: a sentence")
    crash_trace.beat()
    assert "Qt stopped the program" in this_run.path.read_text("utf-8")


def test_the_wait_after_the_window_closed_is_not_a_freeze(
    this_run: crash_trace._ThisRun,
) -> None:
    """Quitting during a slow read of a damaged disc: the reader can take a minute to
    let go, and the next start said that the window had stopped answering."""
    from platterpus import exit_work

    crash_trace.beat()
    assert this_run.counting, "floor: the countdown runs"  # type: ignore[attr-defined]
    exit_work.wait()
    assert this_run.counting == []  # type: ignore[attr-defined]
    crash_trace.beat()
    assert this_run.counting == [], "and it stays off"  # type: ignore[attr-defined]


def test_a_start_that_cannot_keep_its_file_leaves_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*_args: object) -> None:
        raise OSError(37, "No locks available")

    monkeypatch.setattr(crash_trace.fcntl, "flock", refuse)
    with pytest.raises(OSError, match="locks"):
        crash_trace._ThisRun(tmp_path, "Platterpus 9.9.9")
    assert list(tmp_path.iterdir()) == []


# --- another copy is open (TASKS R482) --------------------------------------------------


def test_another_open_copy_is_seen_and_this_one_is_not(
    this_run: crash_trace._ThisRun, tmp_path: Path
) -> None:
    folder = this_run.path.parent
    assert crash_trace.others_open(folder) == ()
    (folder / "run-20260101T000000Z-1.txt").write_text("one that ended\n", "utf-8")
    assert crash_trace.others_open(folder) == ()
    other = tmp_path / "other"
    running = crash_trace._ThisRun(other, "Platterpus 8.8.8")
    os.rename(running.path, folder / running.path.name.replace("run-", "run-0"))
    found = crash_trace.others_open(folder)
    assert len(found) == 1 and found[0].startswith("Platterpus 8.8.8, process ")
    running.file.close()
    assert crash_trace.others_open(folder) == ()
    assert crash_trace.others_open(tmp_path / "no such folder") == ()


@pytest.mark.parametrize("unreadable", ["run-00.txt", "run-zz.txt"])
def test_a_run_file_that_cannot_be_opened_hides_no_open_copy(
    this_run: crash_trace._ThisRun,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    unreadable: str,
) -> None:
    """TASKS R491. The search ended at the first file it could not open, so the
    uninstaller went on beside an open Platterpus. Root may read anything, so the
    refusal is given here; one file sorts before the open copy's and one after."""
    folder = this_run.path.parent
    (folder / unreadable).write_text("another user's\n", "utf-8")
    running = crash_trace._ThisRun(tmp_path / "other", "Platterpus 8.8.8")
    os.rename(running.path, folder / "run-5.txt")
    really_open = Path.open

    def refuse(path: Path, *args: Any, **named: Any) -> Any:
        if path.name == unreadable:
            raise PermissionError(13, "Permission denied", str(path))
        return really_open(path, *args, **named)

    monkeypatch.setattr(Path, "open", refuse)
    try:
        found = crash_trace.others_open(folder)
        assert len(found) == 1 and found[0].startswith("Platterpus 8.8.8, process ")
        assert unreadable in caplog.text, "and the one that could not be read is named"
    finally:
        running.file.close()
