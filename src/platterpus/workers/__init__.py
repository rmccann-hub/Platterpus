"""Background workers that drive the adapters off the GUI thread.

Each worker is a `QObject` instance the main thread constructs and
then moves to a `QThread` via `moveToThread()`. Signals carry results
back to the GUI thread automatically as queued connections.

The workers are deliberately small — they're glue, not logic. All
parsing and subprocess handling lives in `adapters/` and `parsers/`.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterable

from PySide6.QtCore import QObject, QThread, SignalInstance

log = logging.getLogger(__name__)

# How long a single stop attempt waits before abandoning the thread.
#
# 2000 ms was the old value and it could not cover a **cold** distrobox/podman
# exec, measured at 3.45 s in the v0.5.8 crash — so a worker that was about to
# finish got abandoned anyway. 4 s clears that measurement with margin.
DEFAULT_STOP_WAIT_MS: int = 4_000

# The total budget for stopping EVERY worker on one shutdown.
#
# This is the constant that matters, and it is why the crash brief's advice —
# "raise the per-worker timeout to 10 s" — is not what we did. `closeEvent` makes
# six `stop_thread` calls; a 10 s wait on each is up to a **60 s frozen window**
# on close, and a GUI that stops responding is the failure this project guards
# hardest against (CLAUDE.md, "Never block the GUI thread"). So the budget is
# shared: the *whole* teardown gets 10 s, and each worker gets whatever is left.
# The pathological case degrades to "the last workers are abandoned immediately",
# which is exactly right — abandoning is safe now that exit bypasses teardown.
WORKER_SHUTDOWN_BUDGET_MS: int = 10_000


#: How long the GUI thread waits for a thread that has already said it ended. Only
#: its last clean-up is left by then, so this is a limit, not a wait anyone sees.
_THREAD_END_WAIT_MS: int = 2_000

#: Every worker `start_worker_thread` started, with its thread, until that thread is
#: truly over (:func:`_let_go`). The caller's own references do not last that long.
_RUNNING: dict[int, tuple[QObject, QThread]] = {}


class ShutdownDeadline:
    """A shared wall-clock budget for stopping several workers in sequence.

    Hand the same instance to every ``stop_thread`` call on one shutdown path and
    the total wait is bounded by the budget rather than by (number of workers ×
    per-worker timeout). Uses a monotonic clock so a system clock adjustment
    mid-shutdown cannot extend or collapse the budget.
    """

    def __init__(self, budget_ms: int = WORKER_SHUTDOWN_BUDGET_MS) -> None:
        self._budget_ms: int = budget_ms
        self._started: float = time.monotonic()

    def remaining_ms(self) -> int:
        """Milliseconds left in the budget; never negative.

        Zero means "don't wait at all" — ``QThread.wait(0)`` still reports
        truthfully whether the thread has already finished, so a worker that
        stopped on its own is still detected rather than needlessly abandoned.
        """
        spent_ms = (time.monotonic() - self._started) * 1000.0
        return max(0, int(self._budget_ms - spent_ms))


# Threads we abandoned because they wouldn't stop promptly on close.
#
# **This list keeps them alive for the rest of the process; it does NOT make
# exiting safe.** It stops the *garbage collector* destroying a running QThread
# mid-session (which Qt treats as fatal), and each entry reaps itself via its own
# finished→quit→deleteLater once its blocked step finally returns. But it is a
# **module global**, and CPython clears module globals during interpreter
# shutdown — so if the process exits while an entry is still running, the last
# reference drops there, `~QThread()` runs on a running thread, and Qt calls
# qFatal() → SIGABRT.
#
# That is the v0.5.8 crash, reproduced: a child process that abandons a running
# QThread and then returns from main() exits **134 (SIGABRT)** with
# `QThread: Destroyed while thread 'DiscInfoWorker' is still running`. The
# retention was already here when it crashed; retention alone was never the fix.
#
# So `abandoned_thread_count()` exists, and every exit path that can run while an
# entry is live MUST hard-exit instead of unwinding — see
# `platterpus.hard_exit.exit_without_teardown`. Never "just drop the reference",
# and never assume this list protects process exit.
# (Module-scoped on purpose: it must outlive the widget that owned the thread.)
_abandoned_threads: list[QThread] = []


def _prune_finished_abandoned_threads() -> None:
    """Drop entries whose thread has since finished.

    The list was append-only, and one call site abandons unconditionally
    (`main_window` supersedes an in-flight disc probe with `wait_ms=0`). So a
    single mid-probe rescan latched the count at ≥1 for the whole session and
    made the hard exit fire on *every* subsequent quit — turning "skip teardown
    only when it is unsafe" into "never run teardown", so `atexit` never ran.
    Found by a threading audit, 2026-07-29.

    Dropping the reference is safe **only** once the thread has finished: that is
    the entire point of retaining it. `start_worker_thread` wires
    `finished → deleteLater`, so Qt owns the deletion by then.
    """
    still_running: list[QThread] = []
    for thread in _abandoned_threads:
        try:
            if thread.isRunning():
                still_running.append(thread)
        except RuntimeError:
            # The C++ object is already gone (deleteLater ran): nothing left to
            # retain, and asking again would raise the same way.
            continue
    _abandoned_threads[:] = still_running


def abandoned_thread_count() -> int:
    """How many abandoned worker threads are **still running**.

    Non-zero means **interpreter shutdown is unsafe**: see the note on
    `_abandoned_threads`. Exit paths use this to decide whether they must bypass
    teardown rather than unwind through it. Finished entries are pruned first, so
    a session that abandoned a thread which later completed still exits normally.
    """
    _prune_finished_abandoned_threads()
    return len(_abandoned_threads)


def stop_thread(
    thread: QThread | None,
    worker: object | None = None,
    *,
    wait_ms: int | None = None,
    deadline: ShutdownDeadline | None = None,
    superseded_by: str = "",
) -> None:
    """Stop a one-shot worker thread on close WITHOUT a GUI-thread freeze or a
    destroyed-while-running abort.

    The trap this avoids: a widget's ``closeEvent``/``reject`` used to call
    ``thread.wait(N)`` on the GUI thread with N up to 120s. ``quit()`` cannot
    interrupt a ``run()`` blocked inside a subprocess/HTTP call, so that wait
    froze the window for the whole step; and if it timed out, destroying the
    (widget-parented) QThread while it was still running aborted the app.

    So: cancel the worker (if it exposes ``cancel()``), ask the thread to quit,
    and wait only briefly. If it's still running after ``wait_ms`` (a step is in
    flight), **abandon** it — reparent to ``None`` and keep a reference in
    ``_abandoned_threads`` — rather than block longer or let the caller's
    destruction take it down. The abandoned thread finishes its current step and
    reaps itself. Best-effort; never raises. Safe when ``thread`` is ``None`` or
    already stopped.

    **"Abandon", never "detach".** Qt has no detach operation: there is no API
    that severs Python ownership from C++ lifetime, and the word invited exactly
    the mistake of dropping the reference. We keep the reference.

    **Abandoning does not make process exit safe** — see the note on
    ``_abandoned_threads``. A caller that abandons a thread and then lets the
    interpreter shut down will abort. Exit paths must consult
    ``abandoned_thread_count()`` and hard-exit; that is not this function's job,
    because it is also called mid-session (dialog close), where unwinding is
    fine.

    ``wait_ms`` overrides the per-call wait; ``deadline`` shares one budget across
    a whole shutdown (pass the *same* ``ShutdownDeadline`` to every call on that
    path). Give at most one — a deadline wins if both are supplied, because the
    shared budget is the stronger guarantee. With neither, the wait is
    ``DEFAULT_STOP_WAIT_MS``.

    ``superseded_by`` names what REPLACED the worker, for the one caller that
    abandons on purpose: a rescan hands in a newer disc probe and stops the old
    one with ``wait_ms=0``, so it is abandoned every time by design. That case is
    logged at INFO, in words that say so. Every other abandonment (a shutdown, a
    real timeout) stays a WARNING, because there it means something did not stop
    when asked. Before this, each rescan put a WARNING in a rig transcript for
    normal operation, and a warning that fires on healthy runs is one a reader
    learns to skip (TASKS, rig run 2026-08-20).
    """
    if thread is None:
        return
    # Resolve the wait once, so the log line below reports the number actually
    # used rather than the caller's request.
    if deadline is not None:
        effective_wait_ms = deadline.remaining_ms()
    elif wait_ms is not None:
        effective_wait_ms = wait_ms
    else:
        effective_wait_ms = DEFAULT_STOP_WAIT_MS
    if worker is not None:
        cancel = getattr(worker, "cancel", None)
        if callable(cancel):
            try:
                cancel()
            except Exception:  # noqa: BLE001 — cancel is best-effort
                log.exception("worker cancel() during stop_thread raised; ignored")
    try:
        running = thread.isRunning()
    except RuntimeError:
        # Qt already destroyed it: every worker thread is wired
        # `finished → deleteLater`, so a holder that kept its reference past the
        # finish (the uninstaller does, on purpose, TASKS R196) finds a husk. A
        # destroyed thread is a stopped one. Logged as an ERROR with a traceback
        # until 2026-11-25 (the owner's log), which read as a crash.
        log.debug("stop_thread: the thread was already destroyed; nothing to stop")
        return
    except Exception:  # noqa: BLE001 — teardown must never crash close
        log.exception("stop_thread failed; ignored")
        return
    try:
        if not running:
            return
        thread.quit()
        if thread.wait(effective_wait_ms):
            return
        # Still running — a step can't be interrupted by quit(). Abandon it so we
        # neither block the GUI thread longer nor destroy a live QThread.
        name = thread.objectName() or type(thread).__name__
        if superseded_by:
            # Planned, not a fault: the caller replaced this worker and chose not
            # to wait for it. Same abandonment, same retained reference, same
            # consequence for exit; only the level and the wording differ.
            log.info(
                "worker thread %s was superseded by %s — abandoned while it "
                "finishes its current step (by design; reference retained, so "
                "process exit bypasses teardown until it finishes)",
                name,
                superseded_by,
            )
        else:
            log.warning(
                "worker thread %s did not stop within %dms — abandoning it "
                "(reference retained; process exit must now bypass teardown)",
                name,
                effective_wait_ms,
            )
        thread.setParent(None)
        _abandoned_threads.append(thread)
    except Exception:  # noqa: BLE001 — teardown must never crash close
        log.exception("stop_thread failed; ignored")


def _let_go(key: int) -> None:
    """Drop our hold on a worker whose thread has ended. GUI thread only.

    **A worker must be destroyed here, never on its own thread (TASKS R444).** Its
    owner drops its reference as soon as ``finished`` arrives, while the thread is
    still coming back from the worker's method. That call then held the last
    reference, so the worker was destroyed over there: Qt holds one of its own
    locks while it does that, and needs Python's lock to finish. If this thread
    started another job at that moment it held Python's lock and wanted Qt's, and
    each waited for the other for good: a frozen window (its native stacks were
    read on 2026-12-27, in a test that ends and starts threads back to back).

    ``QThread.finished`` comes just before the end, so the rest is waited for.
    """
    held = _RUNNING.get(key)
    if held is None:
        return
    thread = held[1]
    try:
        if not thread.wait(_THREAD_END_WAIT_MS):
            log.warning(
                "a worker thread did not end within %d ms of saying it had; "
                "keeping it and its worker",
                _THREAD_END_WAIT_MS,
            )
            return
    except RuntimeError:
        log.debug("a worker thread was already deleted; nothing to wait for")
    del _RUNNING[key]


def start_worker_thread(
    worker: QObject,
    thread: QThread,
    on_started: Callable[[], None],
    *,
    also_quit_on: Iterable[SignalInstance] = (),
) -> None:
    """Move `worker` onto `thread` and wire the standard one-shot lifecycle.

    Every off-thread worker here tore down the same way by hand: the worker's
    `finished` signal quits the thread, the thread's `finished` schedules its own
    `deleteLater`, and the work begins via `on_started` when the thread spins up.
    This wires exactly that and starts the thread, so the lifecycle contract
    lives in one place instead of being copied at every call site.

    Callers create `worker` and `thread` themselves — so a test that patches the
    module's `QThread` (or the worker class) still intercepts — and connect their
    own result/progress/status slots BEFORE calling this. Those handlers are
    connected first, so they run before the thread quits. `also_quit_on` lists
    any *extra* worker signals that should also stop the thread (e.g. a separate
    `failed` signal on workers that report success and failure distinctly).

    The worker and its thread are kept here until the thread is over, so a caller
    may drop its own references whenever it likes (:func:`_let_go`).

    This intentionally does NOT cover the persistent MusicBrainz worker (which
    lives for the window's lifetime and is never torn down per-call).
    """
    # Name the worker + thread after the worker class, so log lines and any
    # crash backtrace identify *which* background job is running (a freeze or a
    # "QThread destroyed while running" abort is far easier to diagnose when the
    # thread isn't anonymous). Observability-only and strictly best-effort: it
    # must never break the lifecycle, so a minimal test fake without
    # setObjectName (or anything else odd) is tolerated.
    name = type(worker).__name__
    for obj in (worker, thread):
        setter = getattr(obj, "setObjectName", None)
        if callable(setter):
            try:
                setter(name)
            except Exception:  # noqa: BLE001, S110 — naming is cosmetic, never fatal
                pass
    log.debug("starting worker thread: %s", name)

    worker.moveToThread(thread)
    worker.finished.connect(thread.quit)  # type: ignore[attr-defined]
    for signal in also_quit_on:
        signal.connect(thread.quit)
    key = id(worker)
    _RUNNING[key] = (worker, thread)
    # Before `deleteLater`, so the thread is still there to be waited for.
    thread.finished.connect(lambda: _let_go(key))
    thread.finished.connect(thread.deleteLater)
    thread.started.connect(on_started)
    thread.start()
