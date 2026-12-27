"""Tests for platterpus.workers.start_worker_thread (the shared lifecycle)."""

from __future__ import annotations

import logging
import threading
import time
import weakref

import pytest
from PySide6.QtCore import QObject, QThread, Signal
from PySide6.QtWidgets import QApplication

from platterpus import workers
from platterpus.workers import start_worker_thread, stop_thread


class _Worker(QObject):
    finished = Signal()


class _FakeThread:
    """Duck-typed QThread for stop_thread unit tests (no real thread needed)."""

    def __init__(self, *, running: bool, stops: bool) -> None:
        self._running = running
        self._stops = stops  # does wait() succeed (thread stopped) in time?
        self.quit_calls = 0
        self.wait_calls: list[int] = []
        self.parent_cleared = False

    def isRunning(self) -> bool:  # Qt API name
        return self._running

    def quit(self) -> None:
        self.quit_calls += 1

    def wait(self, ms: int) -> bool:
        self.wait_calls.append(ms)
        return self._stops

    def objectName(self) -> str:  # Qt API name
        return "FakeThread"

    def setParent(self, parent: object) -> None:  # Qt API name
        self.parent_cleared = parent is None


def test_stop_thread_none_is_a_noop() -> None:
    stop_thread(None)  # must not raise


def test_stop_thread_cancels_worker_and_returns_when_thread_stops() -> None:
    """A thread that stops within the wait is joined, not abandoned; the worker's
    cancel() is called first."""
    cancelled: list[bool] = []
    worker = type("W", (), {"cancel": lambda self: cancelled.append(True)})()
    thread = _FakeThread(running=True, stops=True)

    stop_thread(thread, worker, wait_ms=10)

    assert cancelled == [True]
    assert thread.quit_calls == 1
    assert thread.wait_calls == [10]
    assert not thread.parent_cleared  # stopped cleanly → not abandoned


def test_stop_thread_abandons_a_stuck_thread_instead_of_blocking() -> None:
    """Regression: a thread still running after the brief wait (a step in flight
    quit() can't interrupt) is DETACHED — never blocked-on longer, never
    destroyed while running."""
    thread = _FakeThread(running=True, stops=False)
    before = len(workers._abandoned_threads)

    stop_thread(thread, wait_ms=5)

    assert thread.parent_cleared  # reparented to None
    assert thread in workers._abandoned_threads  # held so the GC can't kill it
    assert len(workers._abandoned_threads) == before + 1


def _abandon_and_capture(
    caplog: pytest.LogCaptureFixture, **kwargs: object
) -> tuple[_FakeThread, list[logging.LogRecord]]:
    """Abandon a stuck fake thread and return it with the records it logged.

    The fake is un-stuck afterwards so the prune in `abandoned_thread_count()`
    drops it. Left "running", it would sit in the module list for the rest of
    the session and tell every later test that process exit is unsafe.
    """
    thread = _FakeThread(running=True, stops=False)
    with caplog.at_level(logging.DEBUG, logger="platterpus.workers"):
        stop_thread(thread, wait_ms=0, **kwargs)
    records = [r for r in caplog.records if r.name == "platterpus.workers"]
    assert thread.parent_cleared, "the fake was not abandoned, so nothing was logged"
    assert thread in workers._abandoned_threads, "abandoned without the reference"
    thread._running = False
    workers.abandoned_thread_count()  # prunes the now-finished fake
    return thread, records


def test_a_superseded_worker_is_abandoned_at_info_and_says_it_was_superseded(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """TASKS (rig run 2026-08-20): a rescan's superseded probe is not a fault.

    `main_window` stops the old disc probe with `wait_ms=0` on every rescan, so it
    is abandoned every time, by design. It logged the same WARNING as a worker
    that ignored a shutdown, and each rig transcript carried one for normal
    operation. The abandonment itself must not change: the reference is still
    retained (asserted in the helper), because dropping it is the SIGABRT.
    """
    _thread, records = _abandon_and_capture(caplog, superseded_by="a newer probe")
    assert [r.levelno for r in records] == [logging.INFO], [
        (r.levelname, r.getMessage()) for r in records
    ]
    message = records[0].getMessage()
    assert "superseded by a newer probe" in message, message
    assert "did not stop" not in message, "the fault wording survived"


def test_an_abandonment_nobody_planned_is_still_a_warning(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The other half: shutdown and real timeouts must keep their WARNING."""
    _thread, records = _abandon_and_capture(caplog)
    assert [r.levelno for r in records] == [logging.WARNING]
    assert "did not stop within 0ms" in records[0].getMessage()


def test_stop_thread_skips_wait_for_an_already_stopped_thread() -> None:
    thread = _FakeThread(running=False, stops=True)
    stop_thread(thread)
    assert thread.quit_calls == 0
    assert thread.wait_calls == []


def test_names_the_thread_after_the_worker_class(
    qapp: QApplication, process_until, thread_has_stopped
) -> None:
    """The thread is named after the worker class so logs / crash backtraces
    identify which background job is running (observability)."""
    worker = _Worker()
    thread = QThread()

    def on_started() -> None:
        worker.finished.emit()  # finish immediately → clean teardown

    start_worker_thread(worker, thread, on_started)
    # Naming is set synchronously, before the thread starts.
    assert thread.objectName() == "_Worker"

    # And the standard lifecycle still tears the thread down.
    assert process_until(lambda: thread_has_stopped(thread))


def test_extra_quit_signal_also_stops_the_thread(
    qapp: QApplication, process_until, thread_has_stopped
) -> None:
    """`also_quit_on` lets a worker that reports failure on a separate signal
    still stop its thread."""

    class _FailingWorker(QObject):
        finished = Signal()
        failed = Signal()

    worker = _FailingWorker()
    thread = QThread()

    def on_started() -> None:
        worker.failed.emit()  # only the failure signal fires

    start_worker_thread(worker, thread, on_started, also_quit_on=[worker.failed])

    assert process_until(lambda: thread_has_stopped(thread))


def test_a_worker_is_never_destroyed_on_its_own_thread(
    qapp: QApplication, process_until
) -> None:
    """Its owner drops it on ``finished``; the thread is still inside its method.

    Destroying it there takes Qt's lock and then wants Python's, while the GUI
    thread, starting the next job, holds Python's and wants Qt's: a frozen window
    (TASKS R444). Here the method lingers after its last signal, which makes the
    moment every run instead of one in many thousands.
    """

    class _Lingers(QObject):
        finished = Signal()

        def run(self) -> None:
            self.finished.emit()
            time.sleep(0.2)

    class _Owner(QObject):
        def __init__(self) -> None:
            super().__init__()
            self.worker: _Lingers | None = _Lingers()
            self.thread_: QThread | None = QThread()

        def drop(self) -> None:
            self.worker = None
            self.thread_ = None

    owner = _Owner()
    assert owner.worker is not None and owner.thread_ is not None
    destroyed_on: list[threading.Thread] = []
    weakref.finalize(
        owner.worker, lambda: destroyed_on.append(threading.current_thread())
    )
    owner.worker.finished.connect(owner.drop)
    key = id(owner.worker)
    start_worker_thread(owner.worker, owner.thread_, owner.worker.run)
    assert key in workers._RUNNING

    assert process_until(lambda: bool(destroyed_on))
    assert owner.worker is None, "the owner never heard that the work was over"
    assert destroyed_on == [threading.main_thread()]
    assert key not in workers._RUNNING, "the finished worker is kept for good"


# --- Shared shutdown budget ---------------------------------------------------
# The crash brief advised raising the per-worker stop timeout to 10 s. That would
# be wrong here: `MainWindow.closeEvent` makes six `stop_thread` calls, so a 10 s
# wait each is up to a 60 s frozen window on close — the failure this project
# guards hardest against. The budget is shared instead, and these pin that.


def test_the_shutdown_budget_is_shared_not_per_worker() -> None:
    """A deadline hands out the REMAINING time, so N workers can't cost N × T."""
    from platterpus.workers import ShutdownDeadline

    deadline = ShutdownDeadline(budget_ms=500)
    first = deadline.remaining_ms()
    assert 0 < first <= 500

    # Spend some of it, as a slow worker would.
    time.sleep(0.2)
    second = deadline.remaining_ms()
    assert second < first, (
        f"the deadline did not shrink ({first} → {second}); every worker would "
        "get the full budget and close could freeze for the sum of them"
    )
    assert second <= 300


def test_an_exhausted_budget_reports_zero_not_a_negative_wait() -> None:
    """QThread.wait() must never be handed a negative number.

    Qt treats a negative wait as "wait forever", so an overrun budget that
    returned -1 would freeze the window indefinitely — the exact opposite of the
    intent. Zero is correct: wait(0) still truthfully reports whether the thread
    already finished.
    """
    from platterpus.workers import ShutdownDeadline

    deadline = ShutdownDeadline(budget_ms=0)
    time.sleep(0.01)
    assert deadline.remaining_ms() == 0


def test_stop_thread_prefers_the_shared_deadline_over_a_per_call_wait() -> None:
    """When both are given the deadline wins — it is the stronger guarantee."""
    from platterpus.workers import ShutdownDeadline, stop_thread

    waits: list[int] = []

    class _RecordingThread:
        def isRunning(self) -> bool:
            return True

        def quit(self) -> None:
            pass

        def wait(self, ms: int) -> bool:
            waits.append(ms)
            return True  # "stopped", so nothing is abandoned

        def objectName(self) -> str:
            return "recorder"

    deadline = ShutdownDeadline(budget_ms=250)
    stop_thread(_RecordingThread(), None, wait_ms=99_999, deadline=deadline)  # type: ignore[arg-type]  # a minimal stand-in, not a real QThread
    assert waits and waits[0] <= 250, (
        f"stop_thread waited {waits} — it used the per-call wait_ms instead of "
        "the shared budget, so a long-running close could still freeze"
    )


# --- Waiting on a thread that deletes itself ----------------------------------
# Every worker thread is wired `finished → deleteLater`, so a test pumping events
# until a thread stops can have Qt destroy that thread inside the pump. Asking a
# destroyed thread `isRunning()` raises, which failed a teardown test that had
# stopped its thread exactly as intended (2026-09-26, under `-n auto`).


def test_a_thread_qt_has_already_destroyed_reads_as_stopped(
    qapp: QApplication, thread_has_stopped
) -> None:
    """The conftest predicate answers "stopped" for a destroyed thread, not raises.

    Destroyed the way production destroys one: `deleteLater`, then the deferred
    delete delivered. The first assertion proves the C++ object is really gone, so
    the second is about a destroyed thread and not a live idle one.
    """
    from PySide6.QtCore import QCoreApplication, QEvent

    thread = QThread()
    thread.deleteLater()
    QCoreApplication.sendPostedEvents(thread, QEvent.Type.DeferredDelete)
    try:
        thread.isRunning()
    except RuntimeError:
        pass
    else:
        raise AssertionError("the thread was not destroyed, so this proves nothing")

    assert thread_has_stopped(thread) is True


def test_no_test_polls_a_self_deleting_thread_with_a_bare_is_running() -> None:
    """Sweep: a `process_until` over `not <thread>.isRunning()` races deleteLater.

    Three tests had the bare form; one of them failed on it. Found at one site and
    fixed at all three, so the sweep keeps a fourth from arriving (§5.o).
    """
    import re
    from pathlib import Path

    bare = re.compile(r"lambda:\s*not\s+[\w.]+\.isRunning\(\)")
    tests_dir = Path(__file__).parent
    examined = 0
    offenders: list[str] = []
    for path in sorted(tests_dir.glob("test_*.py")):
        examined += 1
        for number, line in enumerate(path.read_text().splitlines(), start=1):
            if bare.search(line):
                offenders.append(f"{path.name}:{number}: {line.strip()}")
    assert examined >= 100, f"swept only {examined} test files; the glob is wrong"
    assert not offenders, (
        "poll with `thread_has_stopped(thread)` (conftest) instead — a thread "
        "wired finished → deleteLater can be destroyed inside the pump:\n"
        + "\n".join(offenders)
    )


def test_stopping_a_thread_qt_already_destroyed_is_quiet(
    qapp: QApplication, caplog: pytest.LogCaptureFixture
) -> None:
    """REGRESSION (the owner's log, 2026-11-25): the uninstaller keeps its finished
    job's thread until it stops it (R196), Qt has deleted it by then, and
    `stop_thread` logged "stop_thread failed; ignored" with a traceback, twice. A
    destroyed thread is a stopped one: nothing to do, and nothing at ERROR."""
    import logging

    from PySide6.QtCore import QCoreApplication, QEvent

    thread = QThread()
    thread.deleteLater()
    QCoreApplication.sendPostedEvents(thread, QEvent.Type.DeferredDelete)
    with pytest.raises(RuntimeError):
        thread.isRunning()  # really destroyed, so the next line proves something

    with caplog.at_level(logging.DEBUG, logger="platterpus.workers"):
        stop_thread(thread)
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING]
