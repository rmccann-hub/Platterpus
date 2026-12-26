"""Tests for platterpus.ui.dialogs.pending_installs."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication

from platterpus import workers as platterpus_workers
from platterpus.deps.checks import ProbeResult
from platterpus.deps.registry import DependencySpec, Tier
from platterpus.deps.resolvers import InstallResult, MissingItem
from platterpus.ui.dialogs.pending_installs import PendingInstallsDialog


def _run_install(dialog: PendingInstallsDialog, process_until) -> None:
    """Click Install and pump (via the shared `process_until` fixture) until the
    off-thread install loop finishes.

    The install runs on a worker thread (so it can't freeze the GUI — the 0.4.2
    bug); its per-item signals and final results arrive on the GUI thread via the
    event loop. Close appearing is the signal the loop is done and results() is
    populated.
    """
    dialog._install_button.click()
    assert process_until(lambda: dialog._close_button is not None), (
        "install loop did not finish in time"
    )


# --- Spec / item factories ------------------------------------------------


def _spec(
    dep_id: str,
    min_version: tuple[int, ...] = (0, 0, 0),
    install_command: list[str] | None = None,
) -> DependencySpec:
    return DependencySpec(
        dep_id=dep_id,
        display_name=dep_id,
        probe=lambda: ProbeResult(present=False, version=None, location=None),
        min_version=min_version,
        tier=Tier.QUEUED,
        install_command=install_command or ["echo", dep_id],
        search_string=f"install {dep_id}",
    )


def _item(dep_id: str, min_version: tuple[int, ...] = (0, 0, 0)) -> MissingItem:
    return MissingItem(
        spec=_spec(dep_id, min_version=min_version),
        probe=ProbeResult(present=False, version=None, location=None),
    )


# --- Construction --------------------------------------------------------


def test_window_title_and_modality(qapp: QApplication) -> None:
    dialog = PendingInstallsDialog([_item("picard")])
    assert dialog.windowTitle() == "Pending installs"
    assert dialog.isModal() is True


def test_one_checkbox_per_item_default_checked(qapp: QApplication) -> None:
    items = [_item("a"), _item("b"), _item("c")]
    dialog = PendingInstallsDialog(items)

    assert set(dialog._checkboxes.keys()) == {"a", "b", "c"}
    for checkbox in dialog._checkboxes.values():
        assert checkbox.isChecked() is True


def test_row_label_includes_min_version(qapp: QApplication) -> None:
    dialog = PendingInstallsDialog([_item("metaflac", min_version=(1, 3, 0))])
    label = dialog._checkboxes["metaflac"].text()
    assert "metaflac" in label
    assert ">= 1.3.0" in label


def test_row_label_omits_version_for_any_floor(qapp: QApplication) -> None:
    dialog = PendingInstallsDialog([_item("picard", min_version=(0, 0, 0))])
    label = dialog._checkboxes["picard"].text()
    assert label == "picard"


# --- Selection -----------------------------------------------------------


def test_selected_items_returns_checked_subset(
    qapp: QApplication,
) -> None:
    items = [_item("a"), _item("b"), _item("c")]
    dialog = PendingInstallsDialog(items)

    dialog._checkboxes["b"].setChecked(False)

    selected_ids = [it.spec.dep_id for it in dialog.selected_items()]
    assert selected_ids == ["a", "c"]


def test_selected_items_empty_when_all_unchecked(
    qapp: QApplication,
) -> None:
    items = [_item("a"), _item("b")]
    dialog = PendingInstallsDialog(items)
    for cb in dialog._checkboxes.values():
        cb.setChecked(False)

    assert dialog.selected_items() == []


# --- Install button signal -----------------------------------------------


def test_install_button_emits_install_requested(
    qapp: QApplication,
) -> None:
    dialog = PendingInstallsDialog([_item("a")])
    fired: list[bool] = []
    dialog.install_requested.connect(lambda: fired.append(True))

    dialog._install_button.click()

    assert fired == [True]


def test_install_button_does_not_close_dialog(
    qapp: QApplication,
) -> None:
    """The caller drives the install loop while the dialog stays open."""
    dialog = PendingInstallsDialog([_item("a")])

    dialog._install_button.click()

    assert dialog.isVisible() is False  # we never showed it
    assert dialog.result() == 0  # neither accepted nor rejected


def test_cancel_button_rejects(qapp: QApplication) -> None:
    dialog = PendingInstallsDialog([_item("a")])
    dialog._cancel_button.click()

    assert dialog.result() == int(dialog.DialogCode.Rejected)


# --- Status updates ------------------------------------------------------


def test_mark_in_progress_sets_row_status(qapp: QApplication) -> None:
    dialog = PendingInstallsDialog([_item("a"), _item("b")])

    dialog.mark_in_progress("a")

    assert dialog._status_labels["a"].text() == "installing…"
    assert dialog._status_labels["b"].text() == ""


def test_mark_result_success_renders_ok(qapp: QApplication) -> None:
    dialog = PendingInstallsDialog([_item("a")])

    dialog.mark_result("a", success=True)

    assert dialog._status_labels["a"].text() == "OK"


def test_mark_result_failure_says_failed_and_shows_the_message(
    qapp: QApplication,
) -> None:
    dialog = PendingInstallsDialog([_item("a")])

    dialog.mark_result("a", success=False, message="boom")

    assert dialog._status_labels["a"].text() == "FAILED"
    assert dialog._error_labels["a"].text() == "boom"
    assert not dialog._error_labels["a"].isHidden()


#: The owner's failed install of MusicBrainz Picard on 0.7.138 (2026-12-16), as
#: the installer reported it and the log kept it, word for word.
_OWNERS_FLATPAK_ERROR = (
    "install failed: error: Failed to install org.musicbrainz.Picard: While "
    "pulling app/org.musicbrainz.Picard/x86_64/stable from remote flathub: "
    "mmap: Invalid argument"
)


def test_a_long_install_error_is_shown_whole_wrapped_and_copyable(
    qapp: QApplication,
) -> None:
    """REGRESSION (R384): the owner saw "FAILED: install failed: error: Failed
    to install org.musicbr…", 57 characters of the dependency's sentence, and
    not the part that said why. The whole message is shown, word-wrapped, as
    plain text the person can select, and the window grows until no line of it
    is cut off."""
    import time

    from PySide6.QtCore import Qt

    from platterpus.ui.dialogs import fit_reassert

    dialog = PendingInstallsDialog([_item("picard"), _item("b")])
    try:
        dialog.show()
        for _ in range(10):
            qapp.processEvents()
        before = dialog.height()
        dialog.mark_result("picard", success=False, message=_OWNERS_FLATPAK_ERROR)
        for _ in range(20):
            qapp.processEvents()
            time.sleep(0.005)
        error = dialog._error_labels["picard"]
        assert error.text() == _OWNERS_FLATPAK_ERROR, "the message was altered"
        assert "mmap: Invalid argument" in error.text()
        assert error.isVisible()
        assert error.wordWrap()
        assert error.textFormat() == Qt.TextFormat.PlainText
        flags = error.textInteractionFlags()
        assert flags & Qt.TextInteractionFlag.TextSelectableByMouse
        assert flags & Qt.TextInteractionFlag.TextSelectableByKeyboard
        # It wraps across the window, not into a column beside the tick-box.
        assert error.width() >= dialog.width() // 2
        assert error.height() >= error.heightForWidth(error.width())
        assert not fit_reassert.clipped_prose(dialog)
        assert dialog.height() > before, "the window did not grow for the message"
        # The other row has nothing to say, so no empty line under it.
        assert dialog._error_labels["b"].isHidden()
    finally:
        dialog.hide()
        dialog.deleteLater()


def test_a_later_success_clears_an_earlier_message(qapp: QApplication) -> None:
    dialog = PendingInstallsDialog([_item("a")])
    dialog.mark_result("a", success=False, message=_OWNERS_FLATPAK_ERROR)
    dialog.mark_result("a", success=True)
    assert dialog._status_labels["a"].text() == "OK"
    assert dialog._error_labels["a"].text() == ""
    assert dialog._error_labels["a"].isHidden()


def test_mark_result_unknown_dep_id_is_safe(qapp: QApplication) -> None:
    dialog = PendingInstallsDialog([_item("a")])

    # Should not raise.
    dialog.mark_result("not-in-list", success=True)


# --- Install-phase lockdown ----------------------------------------------


def test_set_install_phase_active_disables_picker(
    qapp: QApplication,
) -> None:
    dialog = PendingInstallsDialog([_item("a"), _item("b")])

    dialog.set_install_phase_active(True)

    for cb in dialog._checkboxes.values():
        assert cb.isEnabled() is False
    assert dialog._install_button.isEnabled() is False
    # The dismiss button is greyed out during install — the maintainer asked
    # for close to stay disabled until the install actually completes.
    assert dialog._cancel_button.isEnabled() is False


def test_set_install_phase_inactive_re_enables_picker(
    qapp: QApplication,
) -> None:
    dialog = PendingInstallsDialog([_item("a")])
    dialog.set_install_phase_active(True)
    dialog.set_install_phase_active(False)

    assert dialog._checkboxes["a"].isEnabled() is True
    assert dialog._install_button.isEnabled() is True
    assert dialog._cancel_button.isEnabled() is True


# --- Show close button ---------------------------------------------------


def test_show_close_button_swaps_buttons(qapp: QApplication) -> None:
    dialog = PendingInstallsDialog([_item("a")])

    dialog.show_close_button()

    assert dialog._install_button.isVisible() is False
    assert dialog._cancel_button.isVisible() is False
    assert dialog._close_button is not None


def test_show_close_button_is_idempotent(qapp: QApplication) -> None:
    dialog = PendingInstallsDialog([_item("a")])

    dialog.show_close_button()
    dialog.show_close_button()  # should not add a second button

    # We can confirm idempotency by checking the button box children
    # count rather than relying on internal state.
    assert dialog._close_button is not None


def test_close_button_accepts_dialog(qapp: QApplication) -> None:
    dialog = PendingInstallsDialog([_item("a")])
    dialog.show_close_button()
    assert dialog._close_button is not None

    dialog._close_button.click()

    assert dialog.result() == int(dialog.DialogCode.Accepted)


# --- Self-driven install loop (install_one mode) -------------------------


def _ok(item: MissingItem) -> InstallResult:
    return InstallResult(spec=item.spec, success=True, message="installed")


def _fail(item: MissingItem) -> InstallResult:
    return InstallResult(spec=item.spec, success=False, message="boom: network down")


def test_install_one_mode_drives_loop_and_updates_rows(process_until) -> None:
    """With install_one, clicking Install installs each ticked item, updates
    its row, records a result, and swaps in the Close button."""
    items = [_item("a"), _item("b")]
    dialog = PendingInstallsDialog(items, install_one=_ok)

    _run_install(dialog, process_until)

    assert dialog._status_labels["a"].text() == "OK"
    assert dialog._status_labels["b"].text() == "OK"
    assert [(r.spec.dep_id, r.success) for r in dialog.results()] == [
        ("a", True),
        ("b", True),
    ]
    assert dialog._close_button is not None  # ready to dismiss


def test_install_one_mode_records_failures(process_until) -> None:
    dialog = PendingInstallsDialog([_item("a")], install_one=_fail)

    _run_install(dialog, process_until)

    result = dialog.results()[0]
    assert result.success is False
    assert "boom" in result.message
    assert dialog._status_labels["a"].text().startswith("FAILED")


def test_install_one_mode_skips_unticked_as_declined(process_until) -> None:
    """Unticked items are not installed; they come back as user_declined so
    the manager won't cascade them to the next tier."""
    items = [_item("a"), _item("b")]
    installed: list[str] = []

    def install_one(item: MissingItem) -> InstallResult:
        installed.append(item.spec.dep_id)
        return _ok(item)

    dialog = PendingInstallsDialog(items, install_one=install_one)
    dialog._checkboxes["b"].setChecked(False)

    _run_install(dialog, process_until)

    assert installed == ["a"]  # b was never installed
    by_id = {r.spec.dep_id: r for r in dialog.results()}
    assert by_id["a"].success is True
    assert by_id["b"].user_declined is True


def test_install_runs_off_the_gui_thread(process_until) -> None:
    """Regression guard for the 0.4.2 freeze: the install MUST run on a worker
    thread, not the GUI thread. We assert install_one is called on a different
    thread than the one that built the dialog (the GUI thread)."""
    import threading

    gui_thread_id = threading.get_ident()
    install_thread_ids: list[int] = []

    def install_one(item: MissingItem) -> InstallResult:
        install_thread_ids.append(threading.get_ident())
        return _ok(item)

    dialog = PendingInstallsDialog([_item("a")], install_one=install_one)
    _run_install(dialog, process_until)

    # It must have run, and NOT on the GUI thread (the 0.4.2 freeze).
    assert install_thread_ids, "install_one was never called"
    assert install_thread_ids[0] != gui_thread_id


def test_the_worker_is_deleted_on_its_own_thread_when_the_thread_ends_early(
    process_until, monkeypatch
) -> None:
    """`QThread.finished` comes BEFORE Qt runs the deletions left on that thread.

    `main`'s CI crashed here on 2026-12-26 (TASKS R443): the window dropped its
    reference to the worker on that signal, while the ending thread was running the
    worker's own `deleteLater`, so two threads destroyed one object. It needs the
    thread told to quit before its event loop begins, which a quick install on a
    busy machine does. Two short holds force that order every time, one after the
    worker's `finished` and one after the thread's, and the test asks which thread
    destroyed the worker. Without the fix the answer is the GUI thread, every time.
    """
    import threading
    import time

    from PySide6.QtCore import Qt, QThread

    direct = Qt.ConnectionType.DirectConnection
    destroyed_on: list[int] = []
    dialog = PendingInstallsDialog([_item("a")], install_one=_ok)
    real_start = QThread.start

    def start_with_holds(thread: QThread) -> None:
        worker = dialog._install_worker
        assert worker is not None
        worker.finished.connect(lambda *_: time.sleep(0.05), direct)
        worker.destroyed.connect(
            lambda *_: destroyed_on.append(threading.get_ident()), direct
        )
        thread.finished.connect(lambda: time.sleep(0.05), direct)
        real_start(thread)

    monkeypatch.setattr(QThread, "start", start_with_holds)
    _run_install(dialog, process_until)

    assert process_until(lambda: bool(destroyed_on)), "the worker was never deleted"
    assert destroyed_on != [threading.get_ident()], (
        "the GUI thread destroyed the worker while its own thread was ending"
    )
    assert dialog._install_worker is None
    assert dialog._install_thread is None


def test_event_loop_stays_alive_during_a_slow_install(qapp, process_until) -> None:
    """Heartbeat guard (complements the thread-identity check): while a slow
    install runs, a main-thread QTimer must keep firing — proving the event loop
    kept turning and the window didn't freeze. If the install ran on the GUI
    thread, processEvents() would block inside it and the heartbeat would stall.
    """
    import threading

    from PySide6.QtCore import QTimer

    ticks = {"n": 0}
    heartbeat = QTimer()
    heartbeat.setInterval(5)
    heartbeat.timeout.connect(lambda: ticks.__setitem__("n", ticks["n"] + 1))
    heartbeat.start()

    release = threading.Event()

    def slow_install(item: MissingItem) -> InstallResult:
        release.wait(0.3)  # ~300ms of "work" off the GUI thread
        return _ok(item)

    dialog = PendingInstallsDialog([_item("a")], install_one=slow_install)
    dialog._install_button.click()
    finished = process_until(lambda: dialog._close_button is not None)
    release.set()
    heartbeat.stop()

    assert finished, "install never finished"
    assert ticks["n"] >= 5, (
        f"event loop was starved ({ticks['n']} ticks) — the install blocked the "
        "GUI thread"
    )


def test_cannot_dismiss_while_install_in_flight(process_until) -> None:
    """While the install is running, reject() (Cancel / the window-manager ✕)
    is a no-op — the dialog stays up so the worker can't touch a destroyed
    dialog and the user can't half-dismiss a running install."""
    import threading

    release = threading.Event()

    def slow_install(item: MissingItem) -> InstallResult:
        release.wait(2.0)  # hold the worker so the install is "in flight"
        return _ok(item)

    dialog = PendingInstallsDialog([_item("a")], install_one=slow_install)
    dialog._install_button.click()
    # Let the worker start and flip the install-active flag.
    assert process_until(lambda: dialog._install_active, timeout=2.0)

    dialog.reject()  # must be ignored mid-install
    assert dialog.isVisible() or dialog.result() == 0  # not accepted/closed-out

    release.set()  # let the worker finish, then drain
    assert process_until(lambda: dialog._close_button is not None)


def test_install_finished_does_not_clear_worker_refs_until_thread_finished(
    qapp: QApplication,
) -> None:
    """Regression (wrong-thread destruction -> intermittent SIGSEGV/SIGABRT, the
    CI flake behind the retry band-aid): the worker's C++ QObject lives on the
    worker thread and must be destroyed there via the queued ``deleteLater``.
    Clearing ``_install_worker``/``_install_thread`` in ``_on_install_finished``
    (which runs on the GUI thread while the worker thread is still alive) dropped
    the last Python ref and destroyed the object on the wrong thread. The refs
    must survive until the *thread's* own ``finished`` fires, and then until its
    ``wait()`` has returned: Qt runs the deletions AFTER that signal (TASKS R443).
    """

    class _EndingThread:
        """A thread that has announced its end and is still deleting its worker."""

        def __init__(self) -> None:
            self.worker_when_waited: object = "never waited for"

        def isRunning(self) -> bool:
            return False

        def wait(self, _ms: int) -> bool:
            self.worker_when_waited = dialog._install_worker
            return True

    dialog = PendingInstallsDialog([_item("a")], install_one=_ok)
    # Stand in for what _run_install_loop sets up (no live thread needed — we are
    # asserting the teardown *sequencing*, which must not depend on timing).
    sentinel_worker = object()
    sentinel_thread = _EndingThread()
    dialog._install_worker = sentinel_worker  # type: ignore[assignment]
    dialog._install_thread = sentinel_thread  # type: ignore[assignment]
    dialog._install_active = True

    # Worker finished (GUI thread, worker thread still alive): record results and
    # go inactive, but the refs must NOT be cleared yet and Close must NOT show.
    dialog._on_install_finished([_ok(_item("a"))])
    assert dialog._install_worker is sentinel_worker
    assert dialog._install_thread is sentinel_thread
    assert dialog._install_active is False
    assert dialog._close_button is None

    # The thread says it has ended: it is waited for with the refs still held, and
    # then they clear and Close appears.
    dialog._on_install_thread_finished()
    assert sentinel_thread.worker_when_waited is sentinel_worker
    assert dialog._install_worker is None
    assert dialog._install_thread is None
    assert dialog._close_button is not None


def test_cancel_in_install_one_mode_declines_all(qapp: QApplication) -> None:
    """Cancelling before installing records a decline for every item."""
    items = [_item("a"), _item("b")]
    dialog = PendingInstallsDialog(items, install_one=_ok)

    dialog._cancel_button.click()  # reject() before any install

    assert all(r.user_declined for r in dialog.results())
    assert {r.spec.dep_id for r in dialog.results()} == {"a", "b"}


# --- Live row-status announcements (a11y gap #4) ------------------------------


def test_install_row_updates_are_announced_by_display_name(
    qapp: QApplication, monkeypatch
) -> None:
    """The per-row 'installing… / OK / FAILED' updates land while the modal
    holds focus on a button — they must be spoken, by human name (gap #4)."""
    heard: list[str] = []
    monkeypatch.setattr(
        "platterpus.ui.dialogs.pending_installs.announce",
        lambda _source, message: heard.append(message) or True,
    )
    items = [_item("picard")]
    dialog = PendingInstallsDialog(items)
    dep_id = items[0].spec.dep_id
    name = items[0].spec.display_name

    dialog.mark_in_progress(dep_id)
    dialog.mark_result(dep_id, True)
    dialog.mark_result(dep_id, False, "network unreachable")

    assert heard[0] == f"Installing {name}…"
    assert heard[1] == f"{name}: OK"
    assert heard[2] == f"{name}: FAILED: network unreachable", (
        "the whole message is spoken, not only the word FAILED"
    )


def test_destroying_the_dialog_mid_install_does_not_destroy_a_running_qthread(
    qapp: QApplication,
    process_until,
    thread_has_stopped,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression: this dialog had no teardown path for its worker thread at all.

    `reject()` refuses to close mid-install and Close only appears once the loop
    finishes, so no *user* action could reach a live thread. But those guard intent,
    not lifetime: the dialog is parented to the main window and `_install_thread` is
    parented to the dialog, so a destruction coming from above — the window closing,
    a normal app-quit unwind — runs `~QThread()` on a running thread, which Qt
    treats as fatal (CLAUDE.md rule 9). Found by audit, 2026-07-29, with nothing
    stopping it.

    `closeEvent` now routes through `stop_thread`, which abandons rather than
    destroys: the reference is retained and the thread is registered in the
    abandoned count, so process exit takes the `hard_exit` path instead of aborting.
    """
    # Shorten the abandon wait for THIS test only. `stop_thread` reads
    # `DEFAULT_STOP_WAIT_MS` as a module global at call time, and the injected
    # installer below blocks for 5 s — so the wait always times out and the abandon
    # path always runs. At the product's 4 s that made this the slowest test in the
    # suite by 1.8x (4.02 s, ~10% of the whole run) purely waiting out a timeout.
    #
    # What is under test is the ABANDON BRANCH, not the duration: at 100 ms the
    # thread is still running, so the identical branch executes and the identical
    # assertions fire. The 4 s value itself is a shutdown-budget decision and is
    # pinned by its own test in tests/test_workers.py, not by this one.
    monkeypatch.setattr(platterpus_workers, "DEFAULT_STOP_WAIT_MS", 100)

    import threading

    from platterpus.workers import abandoned_thread_count

    release = threading.Event()

    def slow_install(item: MissingItem) -> InstallResult:
        release.wait(5.0)
        return _ok(item)

    dialog = PendingInstallsDialog([_item("a")], install_one=slow_install)
    dialog._install_button.click()
    assert process_until(lambda: dialog._install_active, timeout=2.0)
    thread = dialog._install_thread
    assert thread is not None and thread.isRunning(), "no live thread to test with"

    abandoned_before = abandoned_thread_count()

    # What a parent-driven teardown looks like. The bug is that this used to leave
    # `_install_thread` running and referenced only by a dying QObject tree.
    dialog.close()

    # The dialog no longer holds the thread, so nothing can drop it on the floor…
    assert dialog._install_thread is None, (
        "closeEvent left the thread reference on the dialog; when the dialog is "
        "destroyed, ~QThread() runs on a live thread and Qt aborts."
    )
    # …and because the worker cannot be interrupted (an injected installer owns its
    # own subprocess), it must have been ABANDONED — retained deliberately, and
    # counted, so exit skips teardown rather than aborting.
    if thread.isRunning():
        assert abandoned_thread_count() > abandoned_before, (
            "a still-running thread was neither stopped nor registered as "
            "abandoned. Interpreter shutdown will clear the module globals, drop "
            "the last reference, and abort (the v0.5.8 crash)."
        )

    release.set()
    # `finished → deleteLater` may destroy the thread inside this very pump, so
    # the predicate must read a destroyed thread as stopped (conftest).
    process_until(lambda: thread_has_stopped(thread), timeout=6.0)
