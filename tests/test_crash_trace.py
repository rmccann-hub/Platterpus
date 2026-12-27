"""A run that ends where no code of ours can see it is reported by the next (R462)."""

from __future__ import annotations

import logging
import os
import signal
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from platterpus import crash_trace, diagnostics, paths

REPO = Path(__file__).resolve().parents[1]

#: The real start of the app, as far as the logs: `app.main` does these in this order.
_START = """
import sys
from platterpus import crash_trace, logging_setup, qt_messages
logging_setup.configure_logging()
crash_trace.watch("Platterpus 9.9.9 (build test)")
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
    for text in machine.problems():
        assert "ValueError: from the clean-up" in text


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
    assert sorted(n.split("-")[0] for n in names) == ["problems.txt", "run"], names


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
    assert paths.PROBLEM_LOG_COPY_PATH.parent == paths.LOG_PATH.parent
