"""Application entry point.

Wires the persistent-state layers (config, logging) and the running-app
layers (QApplication, adapters, workers, MainWindow) into the correct
startup order.

Order:
  1. configure_logging() — captures any startup failure
  2. config.load()       — falls back to defaults on first run
  3. QApplication        — required before any QWidget
  4. construct adapters  — CyanripImpl, MusicBrainzNgsImpl,
                           MetaflacAdapter, DependencyManager
  5. construct MainWindow
  6. run_dependency_check_async() — off the GUI thread, silent unless missing
  7. window.show() and refresh_drives()
  8. app.exec()
"""

from __future__ import annotations

import argparse
import datetime
import logging
import math
import os
import signal
import sys
import threading
import time
import traceback
from pathlib import Path
from typing import TYPE_CHECKING, cast

from platterpus import (
    __version__,
    diagnostics,
    exit_audit,
    exit_work,
    hard_exit,
    help_content,
    log_copies,
    window_system,
)
from platterpus.paths import APP_ID, APP_NAME, APP_SUMMARY

if TYPE_CHECKING:
    # Type-only. Qt is imported lazily inside the functions that need it, so
    # importing it at module scope purely to annotate a signature would undo that
    # (and `from __future__ import annotations` means these names are never
    # evaluated at runtime).
    from PySide6.QtCore import QCoreApplication, QObject, QTimer
    from PySide6.QtWidgets import QMessageBox, QWidget

    from platterpus.ui.dialogs.script_console import ScriptConsoleDialog
    from platterpus.ui.main_window import MainWindow
from platterpus.build_info import build_fingerprint

log = logging.getLogger(__name__)


#: True while a fatal dialog is on screen. See `_show_fatal_dialog` — this is a
#: re-entrancy guard, and it is deliberately a plain module flag rather than
#: anything cleverer: it is only ever read and written on the GUI thread (the
#: off-thread path returns before reaching it), so there is nothing to lock.
_fatal_dialog_open: bool = False

#: How long the fatal-error dialog waits for a click before closing ITSELF — on a
#: `--run-script` launch only (maintainer, 2026-09-27). Without it, ONE uncaught
#: exception parks an unattended batch on this dialog until somebody walks past
#: the rig: the *"an unattended run needs no attendant"* defect the quit timer
#: closed (`_arm_unattended_quit`). 60 s lets an operator who IS watching read it
#: and click, and is short against a batch that runs for hours. Without
#: `--run-script` the dialog stays modal and waits: a crash report the person
#: never got to read is the failure this dialog exists to prevent.
UNATTENDED_FATAL_DIALOG_TIMEOUT_S: float = 60.0

#: How often the dialog's countdown line is refreshed. Display only: the close is
#: a separate single-shot timer, so this cannot make it close early or late.
_FATAL_DIALOG_COUNTDOWN_TICK_MS: int = 1000


def _unattended_dismiss_notice(seconds_left: int) -> str:
    """The sentence the fatal dialog carries while it counts down: that it will
    close BY ITSELF, WHY (the launch is unattended), and that nothing is lost
    when it does (the error and its traceback are in the log)."""
    return (
        "This launch is running a test script unattended (--run-script), so "
        "nobody may be at the screen to click OK. This dialog will close by "
        f"itself in {seconds_left} s so the run is not left waiting for a click. "
        "The error and its full traceback are in the log."
    )


def _arm_fatal_dialog_auto_dismiss(
    box: QMessageBox,
    title: str,
    exc: BaseException,
    informative: str,
    timeout_s: float,
) -> tuple[QTimer, QTimer]:
    """Give the fatal dialog a deadline and a countdown; return both, unstarted.

    **Timers, never a sleep.** They fire inside `box.exec()`'s nested event loop,
    so the GUI thread keeps delivering events throughout — the script runner's
    ticks included. A `time.sleep` would freeze the window.

    * The **deadline** is single-shot and `PreciseTimer` (Qt's default coarse
      timer may fire 5% early — three seconds at 60 s). It logs why the dialog is
      closing plus the traceback, flushes the log, then closes the dialog.
    * The **countdown** only refreshes the "close by itself in N s" line, reading
      the time left off the deadline itself: one clock for the number shown and
      the moment of closing.

    Children of `box`; the caller starts them just before `exec()` and stops them
    in its `finally`, so a dialog a person dismissed early leaves nothing ticking.
    """
    from PySide6.QtCore import Qt, QTimer
    from PySide6.QtWidgets import QMessageBox as _QMessageBox

    deadline = QTimer(box)
    deadline.setSingleShot(True)
    deadline.setTimerType(Qt.TimerType.PreciseTimer)
    deadline.setInterval(max(1, int(timeout_s * 1000)))
    countdown = QTimer(box)
    countdown.setInterval(_FATAL_DIALOG_COUNTDOWN_TICK_MS)

    def _show_seconds_left() -> None:
        # A dialog whose C++ side is gone raises `RuntimeError`; stop ticking
        # rather than raise into the excepthook once a second.
        try:
            left_ms = deadline.remainingTime()
            if left_ms < 0:  # -1: the deadline is no longer running
                return
            box.setInformativeText(
                f"{informative}\n\n"
                f"{_unattended_dismiss_notice(math.ceil(left_ms / 1000))}"
            )
        except RuntimeError:
            countdown.stop()

    def _dismiss() -> None:
        countdown.stop()
        # `finally`: a dismiss that logging could talk out of dismissing is the
        # hang again. Anything escaping this slot meets the excepthook while the
        # guard is still set, so it is logged and dropped, never stacked.
        try:
            # ERROR, with the traceback: on an unattended run this line is the
            # only record anyone will read of what the dialog said.
            log.error(
                "fatal-error dialog %r closed by itself after %gs without a "
                "click: this launch runs --run-script (unattended), so nobody is "
                "expected to be at the screen. Carrying on exactly as if OK had "
                "been clicked. The error it was showing: %s: %s",
                title,
                timeout_s,
                type(exc).__name__,
                exc,
                exc_info=(type(exc), exc, exc.__traceback__),
            )
            # BEFORE the close, so whatever follows — the batch ending, the quit
            # timer, a kill — finds the reason already on disk.
            hard_exit.flush_logs()
        finally:
            box.done(_QMessageBox.StandardButton.Ok.value)

    deadline.timeout.connect(_dismiss)
    countdown.timeout.connect(_show_seconds_left)
    return deadline, countdown


def _qt_object_alive(obj: QObject) -> bool:
    """Whether Qt has NOT yet destroyed ``obj``'s C++ side. Never raises.

    A wrapper whose object Qt deleted (a child destroyed with its parent) raises
    `RuntimeError` on any call; asked here with the cheapest one. `shiboken6`
    has `isValid`, but it is not a declared dependency of ours.
    """
    try:
        obj.objectName()
    except RuntimeError:
        return False
    return True


def _fatal_dialog_parent() -> QWidget | None:
    """The window the fatal dialog attaches to: the active one, if it is ON SCREEN.

    `activeWindow()` is Qt's last record of activation, and it can name a window
    that has been hidden and is waiting for its deferred delete (TASKS R128,
    measured: a hidden `GettingStartedDialog` and `ReleasePickerDialog`). A box
    parented to that dies with it the moment the box's own `exec()` loop runs the
    delete, before anyone has read it. So a hidden answer is not used: the first
    main window on screen is, and None only when no window of ours is up.
    """
    from PySide6.QtWidgets import QApplication, QMainWindow

    active = QApplication.activeWindow()
    if active is not None and active.isVisible():
        return active
    for widget in QApplication.topLevelWidgets():
        if isinstance(widget, QMainWindow) and widget.isVisible():
            return widget
    return None


def _show_fatal_dialog(
    title: str, exc: BaseException, *, unattended: bool = False
) -> None:
    """Show a last-resort error dialog so a crash is never silent.

    The window otherwise just disappears, leaving the user with nothing
    to report. We surface the exception text plus the log-file path (the
    full traceback is already in the log) so a screenshot is actionable.
    A QApplication must already exist; if the GUI itself is what failed
    to come up, this is best-effort and may no-op.

    **ONE AT A TIME, and the guard is load-bearing.** `box.exec()` runs a NESTED
    EVENT LOOP, which keeps delivering Qt events — so an exception escaping any
    callback while the dialog is up re-enters `sys.excepthook`, which calls this
    again, which opens a second modal dialog inside the first one's loop. There is
    no bound on that: each dialog must be dismissed before the one beneath it can
    be, and every one of them can spawn another. The `except Exception` below does
    not help, because nothing *raises* — the recursion goes through Qt's loop.

    Measured, not theorised: the CI stack dump on 2026-08-19 is literally
    `_show_fatal_dialog → hook → _show_fatal_dialog → hook → <a test>`, two
    dialogs deep and blocked in the inner `exec()`. On a headless run there is
    nobody to click OK, so the process parked there until the job timed out — 15
    minutes a leg, four legs, twice. A user hitting this gets a pile of
    un-dismissable dialogs instead, which is the same defect with a worse ending.

    So a fatal error arriving while a fatal dialog is open is LOGGED and dropped.
    The first dialog is the one the user needs; the second is noise raised by the
    first one's own event loop.

    **`unattended=True` is a `--run-script` launch, and nothing else.** The guard
    stops the recursion but never did anything about the FIRST dialog, which on
    the rig parked the batch until somebody clicked OK. On that launch the dialog
    says it will close by itself and does, after
    `UNATTENDED_FATAL_DIALOG_TIMEOUT_S`, logging the reason and traceback and
    flushing first; control then goes wherever a click would have sent it. The
    guard holds for the whole countdown: the flag spans `exec()` either way.
    """
    global _fatal_dialog_open
    try:
        from PySide6.QtCore import Qt, QThread
        from PySide6.QtWidgets import QApplication, QMessageBox

        from platterpus.paths import LOG_PATH, PROBLEM_LOG_PATH

        app = QApplication.instance()
        if app is None:
            return
        # Only the GUI thread may touch widgets. An exception escaping a slot that
        # runs on a worker QThread invokes `sys.excepthook` **on that worker thread**
        # (verified by probe), so without this guard the crash handler would build a
        # QMessageBox and enter a nested event loop off the GUI thread — undefined
        # behaviour, and `exec()` may never return, in which case the worker's
        # `finished` never fires and its thread is abandoned at shutdown. A crash
        # handler that is unsafe exactly when it is needed is worse than none, so off
        # the GUI thread we log and return; the traceback is already in the log via
        # the caller (audit, 2026-07-29).
        if QThread.currentThread() is not app.thread():
            # Log the PYTHON thread name, not the QThread object. `logging` formats
            # lazily, so a Qt wrapper handed in as a `%s` arg is formatted whenever a
            # handler gets to it — by which time the C++ object may be destroyed, and
            # `str()` on a dead shiboken wrapper RAISES inside logging. A crash
            # handler whose own log call can throw is not a crash handler. The name is
            # also what a reader actually wants ("post-rip-hash", not an address).
            log.error(
                "fatal error on non-GUI thread %r — logged only, no dialog: %s: %s",
                threading.current_thread().name,
                type(exc).__name__,
                exc,
            )
            return
        # Checked HERE and not earlier so the off-GUI-thread branch above still
        # logs: that path never opens a dialog, so it can never be the re-entry
        # this guard is about, and suppressing its log would lose a real report.
        if _fatal_dialog_open:
            log.error(
                "second fatal error while the fatal-error dialog is already open — "
                "logged only, no second dialog (it would nest inside the first "
                "one's event loop and neither could be dismissed): %s: %s",
                type(exc).__name__,
                exc,
            )
            return
        # PARENTED to the window the user is looking at (operator, 2026-10-19:
        # a prompt must never open as a window of its own). With no parent it was
        # a free-standing top-level, which a desktop may place anywhere, give its
        # own taskbar entry, or put behind the app. None only when no window of
        # ours is on screen, and then there is nothing to attach to.
        box = QMessageBox(_fatal_dialog_parent())
        box.setIcon(QMessageBox.Icon.Critical)
        # PlainText, because `{exc}` below is EXTERNAL TEXT. Qt's default
        # `AutoText` auto-detects HTML, so an exception message containing `<` —
        # a MusicBrainz album title, a cyanrip line, a path — is parsed as markup
        # and the run of text after it is silently swallowed. That failure has the
        # worst possible home: this is the dialog whose entire job is giving the
        # user something accurate to report, and a screenshot missing the middle of
        # the message is worse than no dialog, because nobody can tell it happened
        # (Critical rule #12, "the user never learns text went missing").
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setWindowTitle(title)
        box.setText(
            f"Platterpus hit an unexpected error.\n\n{type(exc).__name__}: {exc}"
        )
        box.setDetailedText(
            "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
        )
        # The next step, not just "see the log" (gap G32, TASKS R304): a person
        # who meets this box needs to know what to send and where.
        informative = (
            f"Details were written to:\n{LOG_PATH}\nand to:\n{PROBLEM_LOG_PATH}\n\n"
            f"{help_content.REPORT_NEXT_STEP}"
        )
        # Empty unless unattended: a person driving gets no timers at all, so
        # nothing exists that could close the dialog on them.
        timers: tuple[QTimer, ...] = ()
        if unattended:
            # Read at call time, so a test can shorten it with no second path.
            timeout_s = UNATTENDED_FATAL_DIALOG_TIMEOUT_S
            box.setInformativeText(
                f"{informative}\n\n{_unattended_dismiss_notice(math.ceil(timeout_s))}"
            )
            timers = _arm_fatal_dialog_auto_dismiss(
                box, title, exc, informative, timeout_s
            )
            log.warning(
                "fatal-error dialog %r is up on a --run-script launch — it will "
                "close by itself in %gs if nobody clicks OK",
                title,
                timeout_s,
            )
        else:
            box.setInformativeText(informative)
        _fatal_dialog_open = True
        try:
            # Inside the `try`, so the `finally` stops them however `exec()`
            # ends. A QTimer fires only from an event loop, i.e. `exec()`'s.
            for timer in timers:
                timer.start()
            box.exec()
        finally:
            # `finally`, so a dialog torn down by anything at all — an exception,
            # the app quitting under it, the window being destroyed — still clears
            # the flag. A guard that can latch ON permanently would silence every
            # later crash report, which is a worse failure than the one it fixes.
            # Cleared BEFORE the timers stop, so a `stop()` that raised could not
            # latch it; no event loop turns between the two statements.
            _fatal_dialog_open = False
            # A click before the deadline must not leave it live behind the box.
            # And disconnect: the slots close over `box`, and a Qt connection is
            # a reference Python's GC cannot see, so without this every dialog
            # that closed itself stayed alive, hidden, as a top-level widget
            # (measured: one leaked QMessageBox per auto-close).
            #
            # Unless the box is gone: a window destroyed under it takes the box
            # and its child timers along, Qt having stopped and disconnected them,
            # and `stop()` on a deleted timer raised, which the `except` below
            # then reported as "failed to show" (TASKS R128).
            for timer in timers:
                if _qt_object_alive(timer):
                    timer.stop()
                    timer.timeout.disconnect()
            if not _qt_object_alive(box):
                log.warning(
                    "fatal-error dialog %r was destroyed before anyone dismissed "
                    "it: the window it was attached to went away. The error it "
                    "showed was %s: %s",
                    title,
                    type(exc).__name__,
                    exc,
                )
    except Exception:  # noqa: BLE001 — the crash handler must never crash
        log.exception("failed to show the fatal-error dialog")


# How often the signal-relay timer ticks. Qt's event loop is C++ code, so a
# pending Python signal handler is only *run* when the interpreter regains
# control — a process sitting in `app.exec()` would otherwise ignore SIGTERM
# until the next user interaction. A short no-op timer guarantees the handler
# runs promptly. 200 ms is imperceptible to the user and negligible in CPU.
_SIGNAL_POLL_MS: int = 200

# Signals that mean "shut down now": a desktop-session logout or `systemctl`
# stop sends SIGTERM, and Ctrl-C in a terminal sends SIGINT.
_TERMINATION_SIGNALS: tuple[int, ...] = (signal.SIGTERM, signal.SIGINT)


def _install_termination_handlers(
    app: QCoreApplication, window: QWidget
) -> QTimer | None:
    """Make SIGTERM/SIGINT close the window properly instead of killing us dead.

    **The bug this closes.** ``closeEvent`` was the *only* thing that stopped the
    in-container reader. A rip runs as a host wrapper → podman → cyanrip inside
    the container, and podman does not forward signals into the container — so a
    session logout, a ``kill <pid>``, or Ctrl-C during a rip killed the GUI and
    left cyanrip ripping, holding the drive. The drive ignores its own eject
    button while a read holds the device, so the user had **no in-app and no
    hardware** way to stop it. That is the 2026-07-01 real-user bug arriving
    through a third door, found by a rip-path audit.

    **Why a timer, and why the handler does almost nothing.** Two separate
    hazards, both worth naming because each is easy to get wrong:

    * A Python signal handler installed while Qt owns the loop does not run until
      the interpreter next executes bytecode. Without something to yield control,
      SIGTERM would sit pending indefinitely. The timer exists solely to give the
      interpreter that chance — its slot does no work in the common case.
    * A signal handler runs at an arbitrary point between bytecodes, so doing
      real work there (touching widgets, killing subprocesses) is asking for
      re-entrancy bugs. So the handler only records the signal number; the timer
      slot — an ordinary, fully event-loop-safe callback — does the shutdown.

    Returns the timer so the caller can keep a reference (a QTimer whose last
    Python reference is dropped stops firing), or ``None`` when handlers cannot
    be installed. ``signal.signal`` raises :class:`ValueError` off the main
    thread, which is the normal case under a test runner or an embedded
    interpreter; that is not an error and must not stop the app from starting.
    """
    # Written by the signal handler, read by the timer slot. A list because a
    # handler must not rebind a module global under a lock it cannot take; append
    # is atomic enough for a one-shot flag and needs no synchronisation.
    from PySide6.QtCore import QTimer as _QTimer

    pending: list[int] = []

    def _handler(signum: int, _frame: object) -> None:
        # Absolute minimum inside a signal handler: record and return.
        pending.append(signum)

    installed: list[int] = []
    for sig in _TERMINATION_SIGNALS:
        try:
            signal.signal(sig, _handler)
        except (ValueError, OSError) as exc:
            # ValueError: not the main thread (test runners, embedded use).
            # OSError: the platform refuses this signal. Neither is fatal — the
            # app simply keeps the previous behaviour for that one signal.
            log.warning("could not install a handler for signal %s: %s", sig, exc)
            continue
        installed.append(sig)

    if not installed:
        log.warning(
            "no termination-signal handlers installed — a logout or kill during a "
            "rip will not stop the in-container reader"
        )
        return None

    def _drain() -> None:
        if not pending:
            return
        signum = pending[0]
        log.info(
            "received signal %s — closing the window so the rip and the drive are "
            "stopped, then quitting",
            signum,
        )
        # `close()` runs the real `closeEvent`: it cancels every worker, stops the
        # in-container reader within a bounded budget, and frees the drive. Going
        # through it rather than reimplementing the teardown is the whole point —
        # a second copy of shutdown logic is how the two paths drift apart.
        try:
            window.close()
        except Exception:  # noqa: BLE001 — shutdown must not raise into the loop
            log.exception("window.close() during signal shutdown failed; quitting")
        # Quit regardless of whether the close was accepted: the user (or the
        # session) asked us to terminate, and a vetoed close must not turn a
        # logout into a window that refuses to go away.
        app.quit()

    timer = _QTimer(app)
    timer.setInterval(_SIGNAL_POLL_MS)
    timer.timeout.connect(_drain)
    timer.start()
    log.info("termination-signal handlers installed for %s", installed)
    return timer


def _record_crash(
    exc: BaseException | None, exc_type: type[BaseException] | None, where: str
) -> None:
    """Record an uncaught exception in the diagnostics. Never raises (KDD-53).

    **Why.** Both excepthooks only logged, so a crash left nothing in the one
    collector Help → Report a problem → Copy diagnostics reads, while the crash
    dialog tells the user to send exactly that (the audit of 2026-12-21). The
    person on a drive or distribution we have never seen copied a report that
    said nothing went wrong. The traceback goes in the diagnostic's detail
    (``diagnostics.exception``), so the line that raised travels with it.

    The message names only the type: ``str()`` of a broken exception can raise,
    and the traceback in the detail already carries its text, formatted by the
    standard library, which survives that.
    """
    try:
        name = exc_type.__name__ if exc_type is not None else "an exception"
        message = f"uncaught {name} on {where}"
        if exc is None:
            diagnostics.error(
                "internal.unexpected_exception",
                f"{message} (no exception object)",
                where=where,
            )
        else:
            diagnostics.exception(
                "internal.unexpected_exception", message, exc, where=where
            )
    except Exception:  # noqa: BLE001 — the crash handler must never crash
        log.exception("could not record the uncaught exception as a diagnostic")


def _install_excepthook(*, unattended: bool = False) -> None:
    """Route otherwise-uncaught exceptions (e.g. raised inside a Qt slot
    during the event loop) to the log file and an on-screen dialog,
    instead of letting them print to a stderr the user never sees.

    ``unattended`` (a ``--run-script`` launch only) is handed to every dialog
    this hook opens, so it closes itself rather than parking the batch. Captured
    by the hook, not kept as a module flag, so restoring ``sys.excepthook``
    restores it too: no second piece of global state to outlive its hook."""

    def hook(exc_type, exc_value, exc_tb):  # type: ignore[no-untyped-def]
        if issubclass(exc_type, KeyboardInterrupt):
            sys.__excepthook__(exc_type, exc_value, exc_tb)
            return
        log.error("uncaught exception", exc_info=(exc_type, exc_value, exc_tb))
        # Recorded BEFORE the dialog, which tells the user to Copy diagnostics.
        _record_crash(exc_value, exc_type, "the main thread (sys.excepthook)")
        _show_fatal_dialog("Platterpus — error", exc_value, unattended=unattended)

    sys.excepthook = hook

    # `sys.excepthook` does NOT cover plain `threading.Thread`s: CPython routes
    # those to `threading.excepthook`, whose default writes to stderr and returns.
    # An AppImage launched from the applications menu has no attached stderr, so
    # every exception from the fire-and-forget post-rip daemon threads went
    # **nowhere** — not the log, not the report, not the screen. The user saw a step
    # silently never complete and filed a bug report with no evidence it ever ran
    # (audit, 2026-07-29). No dialog here: these are worker threads, so showing one
    # would be the wrong-thread hazard `_show_fatal_dialog` now guards against.
    def thread_hook(args: threading.ExceptHookArgs) -> None:
        if issubclass(args.exc_type, SystemExit):
            return  # a thread exiting deliberately is not a crash
        thread_name = getattr(args.thread, "name", "(unknown)")
        # `exc_value` is Optional in the stubs and genuinely can be None during
        # interpreter shutdown; narrow rather than widen the log call's type.
        if args.exc_value is None:
            log.error(
                "uncaught exception on thread %s (no exception object)", thread_name
            )
            _record_crash(None, args.exc_type, f"thread {thread_name}")
            return
        log.error(
            "uncaught exception on thread %s",
            thread_name,
            exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
        )
        _record_crash(args.exc_value, args.exc_type, f"thread {thread_name}")

    threading.excepthook = thread_hook


#: How long an unattended run may keep the process alive **after its batch ends**,
#: waiting for post-rip work to settle. Generous — a 14-track transcode plus
#: hashing plus a CTDB round-trip is minutes — and bounded, because a wedged step
#: must not leave a process behind forever. That is the whole point of the timer.
#:
#: The emphasis on *after its batch ends* is not decoration: this constant meant
#: that for four days and was not implemented that way. See `_arm_unattended_quit`.
UNATTENDED_QUIT_BUDGET_S: float = 900.0


def _bundle_being_written(runner: object) -> bool:
    """Whether a script run's evidence bundle is still being archived.

    **`getattr`, not a direct call, and the difference is not style.** The first
    version of this read `runner.bundle_in_progress()` directly; a runner without
    the method — a stand-in, an older build, a partially-constructed one — raised
    `AttributeError`, which the caller's blanket `except` turned into
    `settled = True`. That is the *dangerous* direction: the helper would quit
    precisely when it could not establish that quitting was safe. Caught by an
    existing test that uses a minimal runner stub, which is the whole reason that
    stub is minimal.

    Never raises: a quit helper that can throw can put a modal on screen.
    """
    probe = getattr(runner, "bundle_in_progress", None)
    if not callable(probe):
        return False
    try:
        return bool(probe())
    except Exception:  # noqa: BLE001 — never block a quit on our own bug
        log.exception("bundle_in_progress() raised; treating it as finished")
        return False


def _rip_in_flight(window: object) -> bool:
    """Is a rip actively reading the disc right now?

    Read from the window's live worker slot — the same attribute `closeEvent`
    reports as `rip active=` — rather than from any derived "is the app busy"
    notion, so the quit helper and the teardown path cannot disagree about
    whether a rip exists. They did on 2026-08-24: the quit helper said the run
    had settled and `closeEvent`, 1 millisecond later, said `rip active=True`.

    Never raises: a quit helper that crashes leaves the process up forever, which
    is the failure this whole path exists to avoid. An unreadable window is
    reported as "no rip", because the alternative — blocking a quit on a state we
    cannot read — is the hang.
    """
    try:
        return getattr(window, "_rip_worker", None) is not None
    except Exception:  # noqa: BLE001 — see above
        log.exception("could not read the rip worker slot; assuming no rip")
        return False


def _arm_unattended_quit(
    app: QCoreApplication,
    window: MainWindow,
    console: ScriptConsoleDialog,
    *,
    budget_s: float = UNATTENDED_QUIT_BUDGET_S,
) -> QTimer:
    """Quit once an unattended `--run-script` batch is genuinely finished.

    **The defect this closes** (maintainer, 2026-08-19: *"we shouldn't need to
    hard quit these consoles if they are done actually"*). `--run-script` ran the
    batch and then simply left the window open, so the terminal that launched it
    kept a live `python3.12` and Konsole asked *"There is a process running in
    this window. Do you still want to quit?"* on close. On the 2026-08-19 rig the
    process sat idle for **five and a half minutes** after its last step until a
    person closed the dialog. An unattended run that needs an attendant to end it
    is not unattended.

    **Why it is a poll and not a `finished` connection.** The batch ending is NOT
    the work ending. On that same run the script finished at 17:51:15.8 and the
    rip's own evidence bundle sealed at **17:51:18.4** — after the CTDB verdict,
    the FLAC verify and the checksums landed. Quitting on `finished` would have
    truncated exactly the artifact this session spent its time making trustworthy.
    So the gate is the settlement predicate the bundle itself waits on, and the
    quit happens when the *last* of those is done.

    Bounded and loud in both directions: it says why it is quitting, and if the
    budget runs out it says what was still alive rather than leaving silently.

    **When the clock starts, and why that is the whole feature** (measured
    2026-08-23, the full-acceptance hardware run). The budget above says "after
    its batch ends" and the first implementation armed it *here*, at process
    start, before a single step had run. The two agree only for a batch shorter
    than the budget. The acceptance run took **1h49m**, so the deadline had
    expired **1h34m before the script finished** — and because a tick returns
    early while the batch is running, nothing observed it until the batch was
    over. The first post-batch tick therefore found the deadline already blown
    and quit **3.0 seconds** into post-rip work that had just started, killing
    the cover-art fetch, the CTDB verify, the FLAC verify and the SHA-256
    digests. The grace period, on the one run it exists for, was **zero**.

    So the clock starts when the batch is first *seen* to be finished. Nothing
    bounds the batch itself here, and nothing should: every step the runner can
    execute already carries its own ceiling (`uiscript.runner.MAX_WAIT_S`,
    `MAX_RIP_WAIT_S`, `CYANRIP_VERB_TIMEOUT_S`), so `runner.running` is
    guaranteed to go False. The old absolute deadline never protected against a
    wedged runner either — the `running` early-return above sits in front of it —
    so moving the clock forfeits nothing that was ever there.

    This is `CLAUDE.md`'s *"did I check the preconditions where the thing HAPPENS,
    or where it was scheduled?"* with the deferral being the batch's own runtime.
    """
    from PySide6.QtCore import QTimer

    # None until the batch is first observed finished; then the moment the grace
    # period began. A single-element list because a closure needs to rebind it.
    grace_began: list[float | None] = [None]
    timer = QTimer(window)  # parented, so the window's teardown owns it
    timer.setInterval(1000)

    def _tick() -> None:
        # EVERY read below touches an object this closure outlives by design — the
        # console, the window, the app. Once any of their C++ sides is gone, a
        # PySide6 wrapper raises `RuntimeError` on attribute access, and a raise
        # from inside a Qt timer callback goes to `sys.excepthook`, i.e. straight
        # into the fatal-error dialog. A helper whose whole job is ending the
        # process quietly must not be able to put a modal on screen, so the guard
        # wraps the WHOLE tick and stops the timer rather than ticking again every
        # second against the same dead object.
        try:
            _tick_body()
        except RuntimeError:
            # The specific, expected one: a wrapper whose C++ object is gone.
            timer.stop()
            log.debug("unattended-quit timer stopped: its window is already gone")

    def _tick_body() -> None:
        runner = getattr(console, "runner", None)
        if runner is not None and getattr(runner, "running", False):
            return  # the batch itself is still going
        # The batch is done. Start the grace clock on the FIRST tick that sees
        # that — not at arm time, which is a different instant by however long
        # the batch took (1h49m on the run that exposed this).
        if grace_began[0] is None:
            grace_began[0] = time.monotonic()
        # A RIP IN FLIGHT IS NOT "POST-RIP WORK", AND THAT GAP KILLED ONE.
        #
        # **Measured, 2026-08-24.** The batch ended while a whole-disc rip was
        # 1.48% into track 1 (a `wait-for-rip` over its cap refused to wait at all
        # — fixed separately). Both checks below passed, because
        # `_post_rip_work_settled()` describes the checks that run *after* a rip
        # and there was no post-rip work: the rip had not finished. So this helper
        # logged *"post-rip work has settled — quitting"*, `closeEvent` reported
        # `rip active=True`, and `fuser -k /dev/sr0` killed the reader. The log
        # from that rip has no FUN512 footer and no report; it is not in the
        # library audit at all.
        #
        # This is `CLAUDE.md`'s *did I check the preconditions where the thing
        # HAPPENS?* — the guard was written for the deferral it knew about
        # (post-rip work outliving the batch) and never asked the prior question.
        #
        # The rip case deliberately does NOT start the grace clock. The budget is
        # 15 minutes and a full-disc secure re-read is hours; counting a live rip
        # against it would delay the kill rather than prevent it. A rip carries
        # its own ceilings, so blocking on one is already bounded — and if it
        # never ends, an unattended session staying up is strictly better than one
        # that destroys the disc pass it was there to produce.
        settled = True
        try:
            if _rip_in_flight(window):
                settled = False
                grace_began[0] = None  # the grace is for AFTER the rip, not during
                log.info(
                    "unattended run: the batch is finished but a RIP IS STILL "
                    "READING THE DISC — not quitting. Killing it here would "
                    "destroy the rip and its log. Waiting for the rip to end; it "
                    "carries its own timeout."
                )
            elif getattr(window, "_pending_evidence_bundle", None) is not None:
                settled = False
            elif _bundle_being_written(runner):
                # THE SCRIPT RUN'S OWN BUNDLE, which is a DIFFERENT mechanism from
                # `_pending_evidence_bundle` above — that one is the *rip's*
                # bundle, owned by the window; this one is the *batch's*, owned by
                # the runner and built on a daemon thread.
                #
                # It was not checked here, and on an overnight run it is the whole
                # deliverable: one `.tar.gz` with the transcript, the reports, the
                # screenshots, the app log and the rig-check manifest. Interpreter
                # shutdown kills a daemon thread mid-archive silently, so quitting
                # here would leave a truncated file or none — after a six-hour
                # disc pass, with nothing in the log to say why.
                #
                # **It has been winning this race by under a second.** Measured on
                # the 2026-08-24 run: the batch finished at 00:17:53,606 and the
                # bundle landed at 00:17:53,821 — 215 ms, against a helper that
                # ticks every 1000 ms. It worked. Nothing made it work, and a run
                # with more screenshots or a larger rotated log is the one that
                # loses. Same shape as the rip-in-flight gap directly above: a
                # guard written for the deferral it knew about, blind to a sibling.
                settled = False
                log.info(
                    "unattended run: the batch is finished but its TEST "
                    "BUNDLE is still being written — waiting. That archive is "
                    "the file the operator sends; quitting now would truncate it."
                )
            elif not window._post_rip_work_settled():
                settled = False
        except Exception:  # noqa: BLE001 — a quit helper must never be the crash
            log.exception("could not read post-rip state; quitting anyway")
            settled = True
        if settled:
            timer.stop()
            log.info(
                "unattended run finished and post-rip work has settled — quitting. "
                "Nothing is left running, so the terminal will not ask."
            )
            app.quit()
            return
        waited = time.monotonic() - (grace_began[0] or time.monotonic())
        if waited >= budget_s:
            timer.stop()
            # WRITE THE GIVE-UP INTO THE REPORT BEFORE QUITTING (TASKS.md P2 #5):
            # the record left behind read complete with checks still running. A
            # stand-in window without the recorder only names what was running.
            still = ""
            recorder = getattr(window, "_record_post_rip_cut_short", None)
            try:
                still = (
                    recorder()
                    if callable(recorder)
                    else window._post_rip_still_running()
                )
            except Exception:  # noqa: BLE001 — a shutdown step must never stop the exit
                log.exception("could not record the cut-short verification")
            # The ELAPSED wait, not the budget. The old message printed the
            # constant, so a give-up 0.55 s into the grace period reported itself
            # as "after 900s" — the one line explaining why results are missing,
            # asserting the opposite of what happened.
            log.warning(
                "unattended run: gave up waiting after %.1fs (budget %.0fs) for "
                "post-rip work to settle (still running: %s) — quitting anyway. "
                "Results already written are complete; anything from those steps "
                "is not.",
                waited,
                budget_s,
                still or "(unknown)",
            )
            app.quit()

    timer.timeout.connect(_tick)
    timer.start()
    # RETURNED so a caller — in practice a test — can stop it. A test that armed
    # this and walked away left a live 1000 ms QTimer parented to a widget it then
    # only `deleteLater()`d, which is precisely the harness-fidelity violation
    # `CLAUDE.md` forbids: a timer production would own, left running by the
    # harness. Handing it back is cheaper than making the test guess at
    # `findChild`.
    return timer


def rig_session_script() -> Path:
    """Absolute path of the shipped rig-session harness.

    One function, so the CLI, the tests and any future caller all name the same
    file. The script sits beside this module inside the package precisely so this
    resolves identically from a checkout, a pipx install and the AppImage.
    """
    return Path(__file__).resolve().parent / "rig_session.sh"


def _run_rig_session(output_dir: Path) -> int:
    """Run the rig-session harness into ``output_dir`` and return its exit code.

    Deliberately thin. The harness itself is the authority on what a rig session
    does — porting its fourteen steps into Python here would be a second
    description of the same procedure, and the two would disagree the first time
    one changed. What this adds is *reachability*: resolving the script inside
    the package, telling the harness which app binary to interrogate, and
    streaming its output to the terminal.
    """
    import subprocess

    from platterpus import settings_validation

    script = rig_session_script()
    if not script.is_file():
        # A packaging failure, not a user error — say which, and say where we
        # looked, because "it didn't run" with no path is undiagnosable.
        print(f"error: the rig-session harness is missing from this build: {script}")
        return 2
    # The output dir is CLI input and gets the same boundary treatment as every
    # other path flag: `type=Path` constructs, it does not check. A relative dir
    # beginning with "-" would reach the shell script as an option.
    resolved, error = settings_validation.resolve_input_directory(
        "--rig-session output dir", output_dir, must_exist=False
    )
    if resolved is None:
        print(f"error: {error}")
        return 2
    # Which app binary the harness should ask for `--version` and `--doctor`.
    # Inside an AppImage that is the AppImage itself ($APPIMAGE, set by the
    # runtime); otherwise it is whatever launched us. Passing it explicitly beats
    # the harness's own default, which guesses a path in ~/Applications.
    app_binary = os.environ.get("APPIMAGE") or sys.argv[0]
    argv = ["bash", str(script), str(resolved), app_binary]
    log.info("rig session starting: %s", " ".join(argv))
    print(f"Running the rig-session harness into {resolved}")
    print(f"  harness: {script}")
    print(f"  app:     {app_binary}")
    try:
        # Streamed, not captured: a rig session takes minutes and the person
        # running it wants to see it progress. The harness writes every step's
        # artifact to disk anyway, so nothing depends on this terminal output.
        completed = subprocess.run(argv, check=False)  # noqa: S603 — argv list, no shell
    except OSError as exc:
        print(f"error: could not run the harness: {exc}")
        log.exception("rig session could not start")
        return 2
    print(f"\nrig session finished with exit code {completed.returncode}")
    print(f"Send the whole folder: {resolved}")
    return completed.returncode


def main(argv: list[str] | None = None) -> int:
    """Process entry point.

    `argv` defaults to `sys.argv[1:]` for normal invocation. Tests pass
    an explicit list (typically `["--version"]` to exercise the parser
    without spinning up the full GUI).
    """
    parser = argparse.ArgumentParser(
        prog="platterpus",
        description=APP_SUMMARY,
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"platterpus {__version__} ({build_fingerprint()})",
    )
    parser.add_argument(
        "--uninstall",
        action="store_true",
        help="open only the uninstaller (used by the Uninstall menu entry)",
    )
    parser.add_argument(
        "--doctor",
        action="store_true",
        help="run a first-pass check of the rip environment (no CD needed) "
        "and exit; prints a pass/fail report",
    )
    parser.add_argument(
        "--install-ripper",
        nargs="?",
        const="",
        default=None,
        metavar="COMMIT",
        help="set up the ripping stack from the terminal and exit: the Distrobox "
        "container, cyanrip, and the pinned Platterpus fork of cyanrip built over "
        "it, then re-point the host export at the fork. Idempotent — steps already "
        "satisfied report 'already present'. Same steps the GUI's setup wizard "
        "runs; this is the no-GUI front end for them. Optionally takes a fork "
        "COMMIT to build instead of the pinned one, so a pin that moves mid-round "
        "is reachable without waiting for a Platterpus release. COMMIT may also be "
        "'list' (show the builds), or 'latest' / 'latest-beta' (the newest build "
        "the fork's release manifest publishes on that channel — never the default)",
    )
    parser.add_argument(
        "--run-script",
        metavar="FILE",
        type=Path,
        default=None,
        help="launch the GUI, open the test-script console with FILE loaded, and "
        "run it immediately — the unattended-testing path. The window is real and "
        "on screen (the script drives it), so this needs a display; it is 'no "
        "person needed', not 'no display needed'. Overrides the saved script path "
        "for this launch only",
    )
    parser.add_argument(
        "--rig-session",
        nargs="?",
        const="",
        metavar="OUTPUT-DIR",
        default=None,
        help="run the unattended rig-session harness into OUTPUT-DIR and exit: "
        "app and ripper versions, --doctor, the ripper's own -j (which a rip "
        "never sends), pre-gap screening, --audit-rips, handshake status and "
        "preflight — one artifact per step, never stopping on a failure. Does "
        "NOT run their -x cache probe: it measures and then rips the whole "
        "disc, holding the drive (measured 2026-08-19), so step 5a of the "
        "harness deliberately skips it. Works from the AppImage, so a hardware "
        "session needs no source checkout",
    )
    parser.add_argument(
        "--rig-check",
        metavar="OUTPUT-DIR",
        type=Path,
        default=None,
        help="run Platterpus's half of the cyanrip seam check into OUTPUT-DIR and "
        "exit, appending to the MANIFEST.txt their script writes into the same "
        "directory so the two projects' evidence is ONE upload rather than two "
        "piles. Read-only: nothing rips, re-encodes or writes into the library. "
        "--rig-session runs this for you; the flag exists so their script can too",
    )
    parser.add_argument(
        "--rig-check-album",
        metavar="FOLDER",
        type=Path,
        default=None,
        help="the already-ripped album folder --rig-check should read its log "
        "from. Optional: without it the log-reading checks report SKIP (did not "
        "run) rather than a pass, because a check that quietly found nothing and "
        "a check that quietly did not run look identical in a summary",
    )
    parser.add_argument(
        "--rig-check-device",
        metavar="DEVICE",
        default=None,
        help="the optical device --rig-check should name in its record, e.g. "
        "/dev/sr0. It is recorded, not opened — the drive passes belong to "
        "cyanrip's own script and are deliberately not duplicated here",
    )
    parser.add_argument(
        "--ctdb-calibrate",
        metavar="FOLDER",
        type=Path,
        help="verify an already-ripped album folder against CTDB and sweep the "
        "CRC-offset trims to pin the CTDB-CRC algorithm on real hardware "
        "(KDD-16), then exit; no CD or re-rip needed",
    )
    parser.add_argument(
        "--audit-rips",
        metavar="FOLDER",
        type=Path,
        help="audit every already-ripped album under FOLDER and exit: which "
        "cyanrip built each rip, whether the ripper said it finished, which "
        "disc of a multi-disc set the tags came from, what pre-gap provenance "
        "was observed, and whether the audio files the log claims actually "
        "have bytes in them. Read-only; no CD, no re-rip, nothing modified",
    )
    parser.add_argument(
        "--compare",
        nargs="*",
        metavar="REPORT.json",
        type=Path,
        default=None,
        help="compare two .platterpus.json rip reports of the same disc "
        "track-by-track (which tracks are byte-identical, which differ, and "
        "which rip is the better master), then exit; no CD needed. "
        "WITH NO ARGUMENTS it finds them itself: the newest rip and the best "
        "earlier rip of the same disc — which is what makes a double test rip "
        "one command instead of two pasted paths",
    )
    parser.add_argument(
        "--assemble-best-of",
        nargs=3,
        metavar=("DEST", "A.json", "B.json"),
        type=Path,
        help="assemble a best-of-both master folder DEST by copying, per track, "
        "the better of two rips of the same disc (non-destructive — the source "
        "folders are untouched), then exit",
    )
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])

    # Logging is the first thing — any failure below this line shows up
    # in the app log (`paths.LOG_PATH`).
    from platterpus.logging_setup import configure_logging, set_debug_logging

    configure_logging()
    # Log OUR OWN argv, not just the version. Critical rule #12 requires the
    # exact argv of every dependency we spawn; the same reasoning applies to the
    # invocation that produced the run, because this program's behaviour changes
    # completely by flag — `--install-ripper` rebuilds and replaces the ripper,
    # `--doctor` touches nothing.
    #
    # Measured cost of not having it (2026-08-14): the rig's installed ripper
    # silently changed from the approved build to another build. The log showed a
    # second `platterpus … starting` at the exact minute, followed by the whole
    # build-install-export sequence — but not WHICH pin it was asked for, so the
    # question could only be answered from the operator's shell history, which
    # no bug report carries. `--rig-session` already logs its argv (see
    # `rig session starting:` above); the main entry point did not.
    #
    # `argv` is the caller-supplied list in tests and `sys.argv[1:]` in
    # production, so this records what was actually parsed rather than
    # re-reading the process arguments and risking the two disagreeing.
    _invoked = argv if argv is not None else sys.argv[1:]
    log.info(
        "platterpus %s (build %s) starting; args: %s",
        __version__,
        build_fingerprint(),
        " ".join(_invoked) if _invoked else "(none — GUI launch)",
    )
    # From here a crash inside a library leaves a trace, and what an earlier run
    # left is reported now, into the log just opened (TASKS R462).
    from platterpus import crash_trace

    crash_trace.watch(f"Platterpus {__version__} (build {build_fingerprint()})")
    # The copies in Downloads, with that report in them. On a thread of its own:
    # Downloads may be slow, and the app needs nothing in it (TASKS R508).
    log_copies.refresh_soon()
    # BEFORE anything below can spawn a child: a container one of our tools
    # starts must not belong to this window's systemd unit, or closing the
    # window can kill a rip running in another (2026-09-23; see the module).
    from platterpus.container_scope import release_launcher_unit_hold

    release_launcher_unit_hold(os.environ)

    # Config first; both the logging path and the adapter constructors
    # depend on what the user has configured.
    from platterpus import config as config_module

    cfg = config_module.load()
    # Apply the user's debug-logging preference now that config is loaded
    # (configure_logging ran first, before config, to catch startup failures).
    set_debug_logging(cfg.debug_logging)

    # Doctor mode: a no-GUI, no-disc first-pass test of the rip environment.
    # Runs before QApplication — it's a terminal diagnostic, not a window.
    if args.doctor:
        from platterpus import preflight, settings_validation

        ctx = preflight.default_context(cfg)
        color = sys.stdout.isatty()
        print(
            f"Platterpus {__version__} (build {build_fingerprint()}) preflight "
            f"— backend: {ctx.backend_name}\n"
        )
        # Config values that failed validation were reset to defaults above. Say
        # so *here*, on the terminal: doctor is the no-GUI front end, so a reset
        # that only reached the log file would be the same silent reset the GUI
        # notice exists to prevent (a reset read_offset rips at the wrong offset).
        reset_notice = settings_validation.describe_resets(
            config_module.take_load_resets()
        )
        if reset_notice:
            print(reset_notice + "\n")
        results = preflight.run_preflight(
            ctx, on_result=lambda r: print(preflight.format_line(r, color=color))
        )
        details = preflight.format_details(results)
        if details:
            print("\n" + details)
        print("\n" + preflight.format_summary(results, color=color))
        return preflight.exit_code(results)

    # Install the ripping stack from the terminal. Like --doctor this runs before
    # QApplication — no window, no event loop, so none of the GUI-thread rules
    # apply and the multi-minute dnf/meson/ninja commands can run inline.
    #
    # WHY THIS EXISTS AT ALL, given the wizard does the same thing: the wizard
    # ships *inside* a Platterpus release, so a user on an older build has no
    # in-app route to a newer ripper pin — the very situation a moving fork pin
    # creates every time it moves. This flag is that route, and it reuses the one
    # step engine rather than duplicating the commands (Critical rule #6): a
    # hand-copied shell snippet in the docs would be a second description of the
    # install that drifts the first time the pin or a build dep changes.
    if args.install_ripper is not None:
        from platterpus.deps import ripper_install
        from platterpus.deps.fork_source import ripper_choices

        # `--install-ripper list` shows the menu instead of installing. A
        # literal, because the flag already takes an optional COMMIT and a
        # separate --list-ripper-builds would be a second surface for one
        # question. "list" is not a valid abbreviated SHA (at least 4 hex
        # characters), so it cannot collide with a real commit.
        if args.install_ripper.strip().lower() == "list":
            print(
                f"Platterpus {__version__} — cyanrip builds this version can install\n"
            )
            for choice in ripper_choices():
                print(f"  {choice.label}")
                # The plain sentence first, the record under it (TASKS R306),
                # as Change cyanrip build… shows them.
                print(f"      {choice.plain}")
                print(f"      Details: {choice.why}\n")
            print(
                "Install one with:  --install-ripper <commit>\n"
                "The build tag in brackets is what the binary prints and what\n"
                "--rig-check compares, so it is how a rip is traced to a build later.\n"
                "Any other commit on the fork works too; it reports as unapproved,\n"
                "which is the correct answer for a build no round has verified."
            )
            return 0

        # EVERYTHING BELOW IS `deps/ripper_install.py`; this block only prints it.
        # The acceptance run's `install-ripper` script verb drives the same
        # functions (`CLAUDE.md`: a verb and a flag doing one job are two thin
        # callers of ONE function, never two implementations). The target is
        # resolved once, so the banner, the build and the verify read the same
        # one, and a `latest` the manifest cannot answer is a refusal, never the
        # approved build instead.
        target, preamble = ripper_install.resolve_cli_target(args.install_ripper)
        if preamble:
            print(f"{preamble}\n")
        if target is None:
            return 1
        # Named BEFORE minutes of dnf and meson, with the note when the build is
        # not the approved one: a surprise in a rip report reads as a defect.
        print(ripper_install.install_preamble(target))
        # Each step's result is printed as it lands, so a long step (an image
        # pull, a meson build) looks like progress instead of a hang — the
        # terminal equivalent of the wizard's live row updates.
        outcome = ripper_install.run_install(
            target,
            progress=lambda result: print(ripper_install.step_line(result), flush=True),
        )
        print()
        print(ripper_install.outcome_text(outcome))
        return outcome.exit_code

    # Rig-session mode: the unattended hardware-session harness. A terminal
    # diagnostic like --doctor, so it runs before QApplication and exits.
    #
    # The harness is a shell script SHIPPED INSIDE THE PACKAGE, and this flag
    # exists because of where it used to live. It sat in `scripts/`, reachable
    # only from a source checkout — while the person who runs it has an AppImage
    # and the rig sheet told him to run `bash ~/path/to/Platterpus/scripts/…`.
    # A test nobody can start is not a test.
    if args.rig_session is not None:
        # OUTPUT-DIR is optional. Requiring it made the one command a person runs
        # after a rip into a command they have to *compose*, and a directory they
        # invent per session is one they can collide with a previous one. The
        # default is timestamped, so re-running never overwrites the last session's
        # evidence — the same reasoning as giving each rip pass its own album title.
        chosen = str(args.rig_session or "")
        if not chosen:
            # UTC, like every other stamp on a record (`CLAUDE.md`, *Times*): a
            # folder named in local time sorts wrongly beside the session folders
            # `test_session.session_stamp` names in UTC, and jumps an hour at a
            # DST change. Found by ruff's DTZ005 (external review 2026-10-27,
            # item 3.4).
            stamp = datetime.datetime.now(datetime.UTC).strftime("%Y%m%d-%H%M%S")
            # IN THE ONE FOLDER, beside the test sessions, never loose in $HOME:
            # this used to be a fresh top-level folder per run, the litter the
            # maintainer asked us to stop making on 2026-09-11. The same constant
            # `plan_session`'s caller uses, so the two cannot drift apart.
            from platterpus.paths import TESTS_DIR

            chosen = str(TESTS_DIR / f"rigsession{stamp}")
            print(f"no output directory given — using {chosen}")
        return _run_rig_session(Path(chosen))

    # Platterpus's half of the cyanrip seam check. A terminal diagnostic like
    # --doctor: no GUI, no disc, read-only. `--rig-session` calls it for us, so an
    # operator still runs one command; the flag exists because the FORK's script
    # calls it too, and both writing into one directory is what makes the two
    # projects' evidence a single upload instead of two piles to reconcile.
    if args.rig_check is not None:
        from platterpus import settings_validation
        from platterpus.rig_check import run_rig_check

        # Validate at the boundary: `type=Path` constructs, it does not check.
        out_dir, error = settings_validation.resolve_input_directory(
            "--rig-check output dir", args.rig_check, must_exist=False
        )
        if out_dir is None:
            print(f"error: {error}")
            return 2
        album: Path | None = None
        if args.rig_check_album is not None:
            # must_exist=True: refuse rather than degrade to SKIP. A folder that
            # was named and is missing is a mistake, and SKIP would report it as
            # an omission — the two are not the same answer.
            album, error = settings_validation.resolve_input_directory(
                "--rig-check-album", args.rig_check_album, must_exist=True
            )
            if album is None:
                print(f"error: {error}")
                return 2
        return run_rig_check(out_dir, album_dir=album, device=args.rig_check_device)

    # CTDB calibrate mode: a no-GUI, no-disc CTDB verify + CRC-trim sweep over an
    # already-ripped folder (KDD-16 hardware validation from the AppImage). Like
    # --doctor, it's a terminal diagnostic that runs before QApplication.
    if args.ctdb_calibrate is not None:
        from platterpus import settings_validation
        from platterpus.ctdb.diagnose import run_diagnostics

        # Validate the CLI path at its boundary: `type=Path` constructs, it does
        # not check. An absent folder used to be reported as "no .flac files
        # found" (wrong subsystem), and a relative folder starting with "-"
        # ("./-x" normalises to "-x") produced "-x/track.flac" argv entries that
        # `flac`/`metaflac` parse as OPTIONS. Resolving makes both impossible.
        folder, error = settings_validation.resolve_input_directory(
            "--ctdb-calibrate folder", args.ctdb_calibrate
        )
        if folder is None:
            print(f"error: {error}")
            return 2
        return run_diagnostics(folder, calibrate_crc=True)

    # Audit a whole library of finished rips. Terminal diagnostic like
    # --doctor: no GUI, no CD, and read-only — it answers the questions the
    # hardware test plan used to ask a human to answer by opening files.
    if args.audit_rips is not None:
        from platterpus import rip_audit, settings_validation

        folder, error = settings_validation.resolve_input_directory(
            "--audit-rips folder", args.audit_rips
        )
        if folder is None:
            print(f"error: {error}")
            return 2
        return rip_audit.run_audit(folder)

    # Compare two rip reports of the same disc (a re-rip vs the previous one).
    # Terminal diagnostic like --doctor: no GUI, no CD.
    if args.compare is not None:
        from platterpus import cli_compare, rip_compare

        if len(args.compare) == 2:
            previous, later = args.compare
            return cli_compare.run_compare(previous, later)
        if args.compare:
            # One path, or three. Refuse with the count rather than silently
            # comparing the wrong things or falling through to discovery — a
            # caller who named files meant those files.
            print(
                f"error: --compare takes two report paths or none (got "
                f"{len(args.compare)}). With no arguments it discovers the "
                "newest rip and the best earlier rip of the same disc."
            )
            return 2
        # Zero arguments: discover. This is the double-test-rip path — rip the
        # disc twice, then ask for the comparison without naming either folder.
        pair = rip_compare.discover_pair_to_compare()
        if not pair.found:
            # Never silent, and never a bare "nothing found": the four causes
            # are genuinely different and the operator acts differently on each.
            print(f"nothing to compare: {pair.reason}")
            return 1
        print(f"comparing (found automatically): {pair.reason}\n")
        assert pair.previous is not None and pair.later is not None  # noqa: S101 — narrows for mypy; pair.found above means both are set
        return cli_compare.run_compare(pair.previous, pair.later)

    # Assemble a best-of-both master folder from two rips of the same disc.
    if args.assemble_best_of is not None:
        from platterpus import cli_compare

        dest, report_a, report_b = args.assemble_best_of
        return cli_compare.run_assemble_best_of(dest, report_a, report_b)

    # QApplication MUST exist before any QWidget. Build it as early as
    # possible so the dep-check dialogs can run.
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QApplication

    # Must happen before QApplication reads the platform. Prefers XWayland on
    # Wayland, after putting right a DISPLAY an older version damaged when it
    # restarted us (TASKS R346).
    window_system.prepare(os.environ)
    # Before the first Qt object, so what Qt says while it starts is logged too.
    from platterpus import qt_messages

    qt_messages.install()
    app = QApplication.instance() or QApplication(sys.argv)
    # The window's sign of life: without one, what it is stuck on is written down
    # (`crash_trace.beat`). A child of `app`, so it stops with it.
    sign_of_life = QTimer(app)
    sign_of_life.timeout.connect(crash_trace.beat)
    sign_of_life.start(int(crash_trace.BEAT_S * 1000))
    # What Qt chose, which is not always what we asked for.
    window_system.report_in_use(
        QGuiApplication.platformName(), os.environ.get("QT_QPA_PLATFORM", "")
    )
    # APP_NAME, not a literal: this string is also the window's X11 WM_CLASS
    # res_class (measured, Qt 6.11.2/xcb), which is what the desktop entry's
    # `StartupWMClass` has to match for a Plasma panel launcher to recognise the
    # running window. Two copies of that fact would drift on the first rename.
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(__version__)
    app.setOrganizationName(APP_NAME)  # affects QSettings paths
    # Names the desktop entry that represents us, for native Wayland's app_id
    # and D-Bus activation. It does NOT set WM_CLASS on xcb — measured, both
    # halves unchanged with and without it — and we force XWayland below to
    # dodge a Plasma 6 repaint bug, so today the taskbar association rests on
    # `StartupWMClass` in `appimage_integration._desktop_contents`. Called
    # anyway because the XWayland preference is a workaround, not a decision,
    # and this is the correct surface the moment it is dropped.
    # Static on QGuiApplication, and called there rather than through `app`:
    # `QApplication.instance()` is typed as the base QCoreApplication, which has
    # no desktop-file concept. A cast would work and would say less.
    QGuiApplication.setDesktopFileName(APP_ID)
    # The app/window icon (the Platterpus logo). Best-effort: app_icon()
    # returns None if the bundled SVG or the Qt SVG plugin is unavailable, in
    # which case we simply leave the default icon rather than fail startup.
    from platterpus.app_icon import app_icon

    _icon = app_icon()
    if _icon is not None:
        # `QApplication.instance()` is typed as the base QCoreApplication (which
        # has no window-icon concept); the instance we hold is always the concrete
        # QApplication created just above, so the cast is safe.
        cast("QApplication", app).setWindowIcon(_icon)

    # Centre every dialog (incl. QMessageBox / QFileDialog) over the window the
    # user is looking at, so a prompt never opens on a different monitor and
    # looks frozen. Parented to `app` so it lives for the whole session. No-op
    # under native Wayland (clients can't self-position). See auto_center.
    from platterpus.ui.dialogs import quiet_presentation
    from platterpus.ui.dialogs.auto_center import DialogCenterFilter

    _dialog_center_filter = DialogCenterFilter(app)
    app.installEventFilter(_dialog_center_filter)
    # Who is in front decides whether a window may take focus: none may while
    # the person works in another program (the owner, 2026-12-09), and coming
    # back hands the keyboard to a question that opened meanwhile.
    cast("QApplication", app).applicationStateChanged.connect(
        quiet_presentation.note_application_state
    )

    # From here on, any uncaught exception (including ones raised inside a
    # Qt slot during the event loop) goes to the log + an on-screen dialog
    # rather than silently aborting the process.
    #
    # `--run-script` and NOTHING ELSE lets that dialog close itself (maintainer,
    # 2026-09-27): the flag is the operator saying, for this launch, that nobody
    # will be at the screen. The saved config-autorun pair is not included; it
    # says nothing about who is in front of THIS launch. Read once, for both
    # fatal-dialog callers below.
    _launched_with_run_script = args.run_script is not None
    _install_excepthook(unattended=_launched_with_run_script)

    # Uninstaller-only mode: the "Uninstall Platterpus" menu entry launches
    # `<app> --uninstall`, so removal works without opening (or needing) the
    # main window — none of the adapters below are required for it.
    if args.uninstall:
        from platterpus.ui.uninstall_dialog import UninstallDialog

        log.info("uninstall mode requested")
        dialog = UninstallDialog()
        dialog.exec()
        # Same guard as the main exit below. The uninstall dialog's worker runs
        # `podman`/`flatpak`/`dnf` commands; its cancel kills the one in flight
        # (TASKS R190), but a child stuck in the kernel can outlive the wait, so
        # closing mid-teardown can still abandon a running thread — and this
        # path used to return straight into interpreter shutdown, which then
        # destroyed it. Found by a threading audit, 2026-07-29.
        hard_exit.exit_now_if_threads_abandoned(0)
        return 0

    # Bringing up the adapters + window can fail (bad config path, an
    # unexpected ripper output that trips a parser, a Qt error). Guard the
    # whole bring-up so the user gets a dialog they can screenshot instead
    # of a window that flashes and disappears with nothing to report.
    try:
        # Adapter layer. Per CLAUDE.md Critical Rule #1, every external tool is
        # reached through an adapter constructed exactly once here. The cyanrip
        # backend (the sole engine since KDD-18) and the
        # MusicBrainz client are built via the shared composition root so the
        # GUI and `--doctor` can never wire the adapters differently.
        from platterpus import composition
        from platterpus.adapters.ctdb_client import CtdbHttpImpl
        from platterpus.deps.manager import DependencyManager
        from platterpus.ui.main_window import MainWindow

        backend, _backend_name = composition.build_backend(cfg)
        mb_client = composition.build_musicbrainz_client()
        metaflac = composition.build_metaflac(cfg)

        # CTDB lookup transport (KDD-14 Phase 1) — only used when the user
        # enables "Verify with CTDB after a rip".
        ctdb_client = CtdbHttpImpl()

        dependency_manager = DependencyManager()

        window = MainWindow(
            config=cfg,
            backend=backend,
            mb_client=mb_client,
            metaflac=metaflac,
            dependency_manager=dependency_manager,
            ctdb_client=ctdb_client,
        )

        # Unattended testing, decided before the first `show()`: a scripted launch
        # shows every window without taking focus (`quiet_presentation`, R195).
        # `--run-script FILE` wins over the saved config (a flag typed for one
        # launch is more specific); the config pair needs BOTH path and autorun.
        _script = args.run_script
        _autorun = _script is not None or (
            cfg.test_script_autorun and bool(cfg.test_script_path)
        )
        quiet_presentation.present_quietly(_autorun)
        window.show()
        # The launch dependency check shells out to cyanrip (whose wrapper enters
        # the Distrobox container — slow on a cold start), so run it OFF the GUI
        # thread: the window is responsive immediately and the probe can't
        # freeze it. Resolver dialogs for anything missing surface on the GUI
        # thread when the probe finishes. Guarded so a failure still leaves a
        # usable window.
        try:
            window.run_dependency_check_async(launch=True)
        except Exception:  # noqa: BLE001 — last-resort guard
            log.exception("initial dependency check failed; continuing anyway")
        # Drive listing is kept after show() so the window appears immediately.
        # (The previous backend shelled out for it; cyanrip's is a local /dev +
        # sysfs scan. Off-threading this probe too is tracked in TASKS.)
        try:
            window.refresh_drives()
        except Exception:  # noqa: BLE001 — last-resort guard
            log.exception("initial drive refresh failed; continuing anyway")

        # The unattended run is guarded like the probes above, so a broken script
        # leaves a usable window; `open_script_console` is Run tests' Edit script… route too.

        # The automatic cyanrip check — armed HERE, from the launch path, and not
        # from `MainWindow.__init__`. Building a window is not the same event as
        # starting the application, and only the second one licenses interrupting
        # somebody with a dialog. See `MainWindow.schedule_ripper_update_check`.
        #
        # **NOT during a scripted run**, and that is the important half. A script
        # drives the real GUI unattended, for 30–50 minutes on the rig, with nobody
        # watching — so a modal appearing eight seconds in would sit there blocking
        # the batch until a person happened to look, and answering it "yes" would
        # swap the ripper *mid-session*, invalidating the evidence the session
        # exists to produce. Found 2026-08-18 by the suite, which drives this same
        # path: two `cyanrip update` dialogs were left standing over the script
        # console. A harness run is not a person sitting down, which is the same
        # distinction the arming rule above is already about.
        #
        # It runs off-thread, stays silent unless it finds something it can fix in
        # one click, and never blocks the window.
        # Tell the window it is being driven, before the event loop starts. Every
        # launch-time modal reads this at the moment it would appear — see
        # `ProvisioningMixin._maybe_offer_first_run_setup`. Nothing between
        # `MainWindow(...)` above and here spins the event loop, so the deferred
        # first-run offers cannot have fired yet.
        window._unattended = _autorun

        if not _autorun:
            try:
                window.schedule_ripper_update_check()
            except Exception:  # noqa: BLE001 — last-resort guard
                log.exception("could not arm the cyanrip update check; continuing")
            # A test that a crash or a closed window cut short gets its file to send.
            window.pack_unfinished_tests()
        else:
            log.info(
                "not arming the automatic cyanrip check — this launch runs a script"
            )

        if _autorun:
            try:
                console = window.open_script_console(autorun=False)
                # A named file that will not load must STOP the run, not fall
                # through to whatever the editor happens to hold — which is the
                # built-in starter sample on a fresh install. On the rig
                # (2026-08-13) that produced a nine-line transcript stamped with
                # the right app version and reading like a real result, for a
                # script the operator had never seen. `run_now()` clears the
                # transcript pane, so the "could not read" line `load_file` had
                # just written was erased before anyone could read it.
                #
                # The file the operator named IS the run. There is no sensible
                # fallback, so there is no fallback.
                #
                # The path is resolved leniently first: the same artifact is
                # spelled `round08joint.txt` by the cyanrip fork and
                # `round-08-joint.txt` here, and that mismatch is what lost the
                # run. Matching ignores case and separators, which works
                # whichever convention either side picks. It does NOT guess:
                # ambiguity is a refusal, same as absence.
                _resolved: Path | None = None
                _why = ""
                if _script is not None:
                    from platterpus.uiscript.find_script import resolve_script_path

                    _resolved, _why = resolve_script_path(str(_script))
                    log.info("--run-script %s -> %s", _script, _why)
                if _script is not None and (
                    _resolved is None or not console.load_file(_resolved)
                ):
                    log.error(
                        "--run-script %s could not be read; NOT running anything "
                        "else. The console is open with the reason in it.",
                        _script,
                    )
                    console.report_autorun_refused(Path(_script).expanduser(), _why)
                else:
                    log.info(
                        "unattended test script starting (%s)",
                        "--run-script" if _script is not None else "config autorun",
                    )
                    console.run_now()
                    _arm_unattended_quit(app, window, console)
            except Exception:  # noqa: BLE001 — last-resort guard
                log.exception("the unattended test script could not be started")
    except Exception as exc:  # noqa: BLE001 — fatal-startup guard
        log.exception("fatal error during startup")
        # Closes itself on a `--run-script` launch too, then returns 1 exactly as
        # after a click: the terminal gets its exit code, not a waiting window.
        _show_fatal_dialog(
            "Platterpus — startup failed", exc, unattended=_launched_with_run_script
        )
        return 1

    # A logout, a `kill <pid>` or a Ctrl-C during a rip must stop the
    # in-container reader, which until now only `closeEvent` did. The timer is
    # retained deliberately: a QTimer whose last Python reference is dropped stops
    # firing, and this one is the only thing that lets a pending signal handler
    # run while Qt owns the loop.
    _termination_timer = _install_termination_handlers(app, window)

    status = int(app.exec())
    # Referenced after the loop so no linter or future refactor can decide the
    # assignment above is dead and remove the reference that keeps it alive.
    del _termination_timer
    # The window has gone; what it handed over must finish before the process
    # does. Today that is stopping the ripper after a quit mid-rip, which gives
    # cyanrip its grace to write the end of its log (`exit_work`, the fork's
    # round 30 lap 5 S17). Bounded, and a no-op when nothing was handed over.
    exit_work.wait()
    # Then say, in the log, whether anything was left behind: a bundle is written
    # while the app runs, so this line, read in the next session's log, is the
    # only record that a close let go of the drive (our operator, 2026-10-05).
    try:
        audit_device = window.exit_audit_device()
    except RuntimeError:  # the window's Qt side is already gone: check no drive
        audit_device = ""
    exit_audit.audit(audit_device)
    # The copies of the logs in Downloads, now that the last line is written (R508).
    log_copies.refresh_within(log_copies.LAST_COPY_S)
    # If any worker thread had to be abandoned still-running, returning from here
    # would let interpreter shutdown clear `workers._abandoned_threads`, drop the
    # last reference to a live QThread, and abort with SIGABRT (the v0.5.8 crash —
    # see `hard_exit`). In that case leave the process immediately instead, after
    # flushing the log. A clean shutdown is unaffected and unwinds normally.
    hard_exit.exit_now_if_threads_abandoned(status)
    return status


if __name__ == "__main__":
    raise SystemExit(main())
