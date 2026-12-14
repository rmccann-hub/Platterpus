"""The rip-driving verbs, executed against a stand-in window.

`test_uiscript.py` covers the parser, the vocabulary and the report. Nothing
covered the **runner's handlers**, which is why eleven verbs could be added and
the suite stay green — and a verb that fails at run time fails in front of an
unattended batch, at the worst possible moment.

**What this stand-in does that a real MainWindow does not, stated rather than
left implicit** (`CLAUDE.md`: *what does my stand-in do that the real thing does
not?*). It is a plain `QWidget` carrying the same attribute *names* the handlers
reach for — `_track_table`, `_rip_controls`, `_drive_picker`, `_config`,
`_rip_worker`, `_on_drive_changed`, `_on_rip_cancel`, `_save_config`. It does not
rip, does not touch a drive, and does not persist anything.

That is a real difference, so the names themselves are pinned separately: the
sibling test below asserts every attribute this stub fakes actually exists on the
real `MainWindow` / `RipControls` / `TrackTable` / `DrivePicker`. Without that,
the stub would happily satisfy handlers that reach for methods the product does
not have — which is exactly the failure mode a stub invites, and the one that
five wrong `OPENABLE` names were caught by.
"""

from __future__ import annotations

import dataclasses
import inspect
import json
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from evidence_paths import evidence_dir

from platterpus.config import Config
from platterpus.uiscript.report import Outcome
from platterpus.uiscript.runner import ScriptRunner, _CyanripJob
from platterpus.uiscript.script import parse

pytest.importorskip("PySide6.QtWidgets")


@pytest.fixture(autouse=True)
def _an_application_exists(qapp: Any) -> None:
    """Every test here builds `_window()`, a `QWidget`, which Qt refuses to create
    without an application — it aborts the process. 69 of the 122 tests did not
    ask for one and passed only because an earlier test in the same worker had
    made it; under `pytest -n` a worker that drew one of them first died with
    "Fatal Python error: Aborted" (measured 2026-09-28, two runs in three).
    """


class _Track:
    """A track row, as much of one as `tracks()` consumers need."""

    def __init__(self, number: int) -> None:
        self.number: int = number


class _TrackTable:
    def __init__(self, count: int = 14) -> None:
        self._tracks = [_Track(n) for n in range(1, count + 1)]
        self.selected: list[int] | None = None
        self.all_selected: bool | None = None
        from PySide6.QtWidgets import QLineEdit

        self._album_title_edit = QLineEdit()
        self._album_artist_edit = QLineEdit()

    def tracks(self) -> list[_Track]:
        return list(self._tracks)

    def set_all_selected(self, selected: bool) -> None:
        self.all_selected = selected

    def set_only_selected(self, numbers: list[int]) -> None:
        self.selected = list(numbers)


class _RipControls:
    def __init__(self, *, startable: bool = True) -> None:
        self._startable = startable
        self.started = False
        self.config_pushed: Config | None = None

    def can_start(self) -> bool:
        return self._startable

    def _on_start(self) -> None:
        self.started = True

    def set_config(self, config: Config) -> None:
        self.config_pushed = config


class _RipProgress:
    """The rip-progress pane, as much of it as `expect-status` needs.

    Mirrors `RipProgress.current_status()` exactly — the floor test in this file
    checks every faked attribute exists on the real class, which is what stops a
    stub being kinder than the product.
    """

    def __init__(self, status: str = "") -> None:
        self._status = status

    def current_status(self) -> str:
        return self._status


class _DrivePicker:
    def __init__(self, device: str = "/dev/sr0") -> None:
        self._device = device

    def current_device(self) -> str:
        return self._device


def _window(**overrides: Any):
    """A QWidget carrying the attribute names the handlers reach for."""
    from PySide6.QtWidgets import QWidget

    win = QWidget()
    win._track_table = overrides.get("track_table", _TrackTable())
    win._rip_controls = overrides.get("rip_controls", _RipControls())
    win._drive_picker = overrides.get("drive_picker", _DrivePicker())
    win._config = overrides.get("config", Config())
    win._rip_worker = overrides.get("rip_worker", None)
    win._rip_progress = overrides.get("rip_progress", _RipProgress())
    # `expect-rip-complete` reads the PARSED LOG rather than a label, so the
    # stand-in carries the same attribute the product sets in `_on_rip_finished`.
    # Default None: "no rip has been parsed" is the state a fresh window is in,
    # and the handler's floor has to fail on it rather than pass on an empty room.
    win._last_rip_log = overrides.get("last_rip_log", None)
    # Those verbs now read the log FROM DISK (`ScriptRunner._rip_log_from_disk`),
    # so the stand-in carries the two attributes the product exposes for it: the
    # path the log came from, and the window's single re-parse of it.
    #
    # PINNED DIFFERENCE, per `CLAUDE.md`'s stand-in rule — *what does my stand-in
    # do that the real thing does not?* The product re-reads and re-parses the
    # file, so it CAN raise and it CAN disagree with the snapshot. This one
    # returns the snapshot, i.e. it models a disk that agrees, which is the
    # ordinary case and keeps these tests about the grading logic. The two things
    # it therefore cannot see are covered against real files in
    # `tests/test_uiscript_log_from_disk.py`: a stale snapshot over a good log
    # (the 2026-09-09 defect) and a log that cannot be re-read.
    win._last_rip_log_file = overrides.get(
        "last_rip_log_file", Path("/nonexistent/stand-in-rip.log")
    )
    win.parse_rip_log_from_disk = overrides.get(
        "parse_rip_log_from_disk", lambda _path: win._last_rip_log
    )
    win.rescanned = []
    win.cancelled = False
    win.saved = []
    win._on_drive_changed = win.rescanned.append
    win._on_rip_cancel = lambda cause=None: setattr(win, "cancelled", cause or True)
    win._save_config = win.saved.append
    return win


def _run_one(window: Any, line: str) -> Any:
    """Execute a single script line synchronously and return its StepRecord."""
    runner = ScriptRunner(window)
    steps = parse(line)
    assert len(steps) == 1, f"{line!r} did not parse to one step"
    runner._report.steps.clear()
    runner._execute(steps[0])
    # A deadline-arming verb records nothing until its deadline resolves; the
    # caller inspects `runner` in that case.
    return runner._report.steps[-1] if runner._report.steps else None, runner


# --- The stand-in must not be kinder than the product -----------------------


def test_every_attribute_the_stub_fakes_exists_on_the_real_classes() -> None:
    """**The floor for this whole file.**

    A stub answers whatever the handler asks. If a handler reached for a method
    the real window does not have, every test here would still pass and the verb
    would die at run time — which is precisely how five wrong dialog names got
    into `OPENABLE` on the first attempt.

    So the names are checked against the real classes, not against the stub.

    **`hasattr` alone is not enough, and finding that out was the point.** The
    first version of this test failed on `MainWindow._save_config` — not because
    the attribute is missing, but because it is an *injected instance attribute*
    (``self._save_config: Callable[[Config], None] = save_config`` in
    ``__init__``), so it exists on every real window and on no class object. A
    check that only looked at the class would have declared a working verb broken;
    one that only looked at `__init__` would miss the ordinary methods. Both are
    searched, and the failure message says which kind was expected.
    """
    import inspect

    from platterpus.ui.drive_picker import DrivePicker
    from platterpus.ui.main_window import MainWindow
    from platterpus.ui.rip_controls import RipControls
    from platterpus.ui.track_table import TrackTable

    def _provides(owner: type, name: str) -> bool:
        if hasattr(owner, name):
            return True
        # An attribute assigned in __init__ (an injected dependency) is real but
        # invisible on the class. Look for the assignment, on any class in the MRO
        # — a mixin's __init__ counts, and this window is built from mixins.
        for klass in owner.__mro__:
            init = klass.__dict__.get("__init__")
            if init is None:
                continue
            try:
                source = inspect.getsource(init)
            except (OSError, TypeError):  # C-implemented or unavailable
                continue
            if f"self.{name}" in source:
                return True
        return False

    for owner, names in (
        (
            MainWindow,
            (
                "_on_drive_changed",
                "_on_rip_cancel",
                "_save_config",
                # The from-disk re-read the log-grading verbs delegate to. Named
                # here for the reason the docstring gives: the stub would answer
                # a method the real window lacks, and the verb would die in front
                # of an unattended batch.
                "_last_rip_log_file",
                "parse_rip_log_from_disk",
            ),
        ),
        (RipControls, ("can_start", "_on_start", "set_config")),
        (TrackTable, ("tracks", "set_all_selected", "set_only_selected")),
        (DrivePicker, ("current_device",)),
    ):
        for name in names:
            assert _provides(owner, name), (
                f"{owner.__name__} provides no {name!r} — neither as a method nor as "
                f"an attribute assigned in __init__ — but a script verb calls it. "
                f"The verb would fail at RUN time in front of an unattended batch."
            )


def test_the_attribute_check_can_actually_fail() -> None:
    """Non-triviality floor: `_provides` must not accept everything.

    Without this, a helper that returned True unconditionally would make the test
    above pass for every name including invented ones — a check satisfiable by the
    wrong thing.
    """
    import inspect

    from platterpus.ui.rip_controls import RipControls

    def _provides(owner: type, name: str) -> bool:
        if hasattr(owner, name):
            return True
        for klass in owner.__mro__:
            init = klass.__dict__.get("__init__")
            if init is None:
                continue
            try:
                source = inspect.getsource(init)
            except (OSError, TypeError):
                continue
            if f"self.{name}" in source:
                return True
        return False

    assert _provides(RipControls, "can_start")
    assert not _provides(RipControls, "definitely_not_a_real_method_name")


def test_the_track_row_really_carries_a_number_attribute() -> None:
    """`select-tracks` reads `t.number` off whatever `tracks()` returns."""
    from platterpus.ui.track_table import TrackSummary

    assert "number" in {f.name for f in dataclasses.fields(TrackSummary)}


# --- rescan -----------------------------------------------------------------


def test_rescan_reaches_the_windows_own_drive_pipeline(qapp, process_until) -> None:
    win = _window()
    record, _ = _run_one(win, "rescan")
    assert record.outcome is Outcome.PASS
    # Deferred via singleShot(0); pump the loop so the deferred call lands.
    assert process_until(lambda: win.rescanned == ["/dev/sr0"]), (
        "the deferred call never landed"
    )


def test_rescan_with_no_drive_fails_rather_than_silently_doing_nothing(
    qapp, process_until
) -> None:
    win = _window(drive_picker=_DrivePicker(device=""))
    record, _ = _run_one(win, "rescan")
    assert record.outcome is Outcome.FAIL
    assert "no drive" in record.detail.lower()


# --- album / album-artist ---------------------------------------------------


def test_album_takes_the_whole_rest_of_the_line(qapp, process_until) -> None:
    """Titles have spaces, brackets and colons; none of that needs quoting."""
    win = _window()
    record, _ = _run_one(win, "album Synchronicity (rig ddf7ac3 pass 1)")
    assert record.outcome is Outcome.PASS
    assert win._track_table._album_title_edit.text() == (
        "Synchronicity (rig ddf7ac3 pass 1)"
    )


def test_album_artist_sets_its_own_field(qapp, process_until) -> None:
    win = _window()
    record, _ = _run_one(win, "album-artist The Police")
    assert record.outcome is Outcome.PASS
    assert win._track_table._album_artist_edit.text() == "The Police"


# --- select-tracks ----------------------------------------------------------


def test_select_tracks_all_and_none(qapp, process_until) -> None:
    win = _window()
    record, _ = _run_one(win, "select-tracks all")
    assert record.outcome is Outcome.PASS
    assert win._track_table.all_selected is True

    record, _ = _run_one(win, "select-tracks none")
    assert record.outcome is Outcome.PASS
    assert win._track_table.all_selected is False


def test_select_tracks_expands_a_range(qapp, process_until) -> None:
    win = _window()
    record, _ = _run_one(win, "select-tracks 3,7,11-13")
    assert record.outcome is Outcome.PASS
    assert win._track_table.selected == [3, 7, 11, 12, 13]


def test_select_tracks_refuses_a_track_the_disc_does_not_have(
    qapp, process_until
) -> None:
    """Silently dropping it would rip a different disc than the script says.

    The disc here has 14 tracks; asking for 15 must FAIL rather than quietly
    selecting the 14 that exist.
    """
    win = _window()
    record, _ = _run_one(win, "select-tracks 13-15")
    assert record.outcome is Outcome.FAIL
    assert "15" in record.detail
    assert win._track_table.selected is None, "nothing may be selected on refusal"


def test_select_tracks_with_no_tracks_loaded_fails(qapp, process_until) -> None:
    win = _window(track_table=_TrackTable(count=0))
    record, _ = _run_one(win, "select-tracks all")
    assert record.outcome is Outcome.FAIL


# --- rip / cancel-rip -------------------------------------------------------


def test_rip_presses_the_real_start_slot(qapp, process_until) -> None:
    win = _window()
    record, _ = _run_one(win, "rip")
    assert record.outcome is Outcome.PASS
    assert process_until(lambda: win._rip_controls.started), (
        "the deferred call never landed"
    )


def test_rip_refuses_when_the_start_button_would_be_disabled(
    qapp, process_until
) -> None:
    """An unstarted rip reporting PASS is the worst outcome available here."""
    win = _window(rip_controls=_RipControls(startable=False))
    record, _ = _run_one(win, "rip")
    assert record.outcome is Outcome.FAIL
    assert not win._rip_controls.started


def test_rip_refuses_while_one_is_already_running(qapp, process_until) -> None:
    win = _window(rip_worker=object())
    record, _ = _run_one(win, "rip")
    assert record.outcome is Outcome.FAIL
    assert "already running" in record.detail


def test_rip_refuses_while_a_dialog_is_waiting_for_an_answer(
    qapp, process_until
) -> None:
    """The 0.6.18 re-entrancy guard, at the state the other two guards cannot see.

    Both pre-existing guards — `_rip_worker is not None` and `can_start()` — say
    "go ahead" while the window is holding its overwrite confirmation up: the
    worker is created *after* that dialog is answered, and the controls behind it
    are still enabled. Qt runs this runner's timer inside the modal's nested event
    loop, so the batch does not pause there; a script with two `rip` steps reaches
    the second one and, when the operator finally clicks through, launches **two
    cyanrip processes against one drive**.

    Asserted on the OUTCOME OF THE PRESS, not only on the record: the thing that
    must not happen is Start being pressed, and a test that checked the FAIL alone
    would pass against a guard that recorded FAIL and pressed Start anyway.
    """
    from PySide6.QtWidgets import QDialog

    win = _window()
    dialog = QDialog(win)
    dialog.setWindowTitle("Album folder already has audio")
    dialog.setModal(True)
    dialog.show()
    try:
        assert process_until(lambda: dialog.isVisible()), "the stand-in never showed"
        record, _ = _run_one(win, "rip")
        assert record.outcome is Outcome.FAIL, record.detail
        assert "Album folder already has audio" in record.detail, (
            "the refusal did not name the dialog that caused it — the whole "
            "point is that the transcript carries the diagnosis"
        )
        # Give the deferred `singleShot(0, start)` every chance to land, then
        # prove it never armed.
        process_until(lambda: win._rip_controls.started, timeout=0.5)
        assert not win._rip_controls.started, (
            "Start was pressed behind an open modal — this is the two-rippers-"
            "on-one-drive defect"
        )
    finally:
        dialog.close()
        dialog.deleteLater()


def test_wait_for_rip_names_the_modal_that_is_blocking_the_rip(
    qapp, process_until
) -> None:
    """ "No rip is running" is true and useless when a modal is why.

    The rip WAS requested; the worker does not exist yet because the app is
    blocked on a confirmation. On the rig that rendered as an unexplained
    failure while the explanation was on screen.
    """
    from PySide6.QtWidgets import QDialog

    win = _window()
    dialog = QDialog(win)
    dialog.setWindowTitle("Album folder already has audio")
    dialog.setModal(True)
    dialog.show()
    try:
        assert process_until(lambda: dialog.isVisible())
        record, _ = _run_one(win, "wait-for-rip 30")
        assert record.outcome is Outcome.FAIL, record.detail
        assert "Album folder already has audio" in record.detail, record.detail
    finally:
        dialog.close()
        dialog.deleteLater()


def test_cancel_rip_needs_a_rip_to_cancel(qapp, process_until) -> None:
    win = _window()
    record, _ = _run_one(win, "cancel-rip")
    assert record.outcome is Outcome.FAIL
    assert not win.cancelled


def _run_lines(window: Any, *lines: str) -> tuple[list[Any], Any]:
    """Execute several script lines on ONE runner; return every record."""
    runner = ScriptRunner(window)
    runner._report.steps.clear()
    for line in lines:
        (step,) = parse(line)
        runner._execute(step)
    return list(runner._report.steps), runner


def test_cancel_rip_reaches_the_windows_cancel_handler(qapp, process_until) -> None:
    win = _window()
    runner = ScriptRunner(win)
    (rip,) = parse("rip")
    runner._execute(rip)
    assert runner._report.steps[-1].outcome is Outcome.PASS, "floor: Start pressed"
    win._rip_worker = object()  # the worker the pressed Start created
    (cancel,) = parse("cancel-rip")
    runner._execute(cancel)
    assert runner._report.steps[-1].outcome is Outcome.PASS
    assert process_until(lambda: win.cancelled), "the deferred call never landed"
    # Who: the script's step, named, never "the user" (TASKS R62).
    from platterpus.cancel_cause import BY_SCRIPT_STEP

    assert win.cancelled.by == BY_SCRIPT_STEP and "cancel-rip" in win.cancelled.detail


def test_cancel_rip_refuses_a_rip_its_last_rip_step_did_not_start(
    qapp, process_until
) -> None:
    """The 2026-10-04 rig run: section I's `rip` was refused because section F's
    seven-hour rip was still running, and its `cancel-rip` cancelled F's rip."""
    win = _window(rip_worker=object())  # an earlier section's rip, still running
    records, _ = _run_lines(win, "rip", "cancel-rip")
    assert records[0].outcome is Outcome.FAIL, "floor: the rip step was refused"
    assert records[1].outcome is Outcome.FAIL, records[1].detail
    assert "earlier step" in records[1].detail
    process_until(lambda: win.cancelled, timeout=0.5)
    assert not win.cancelled, "an earlier step's rip was cancelled"


def test_cancel_rip_with_no_rip_step_before_it_refuses(qapp, process_until) -> None:
    win = _window(rip_worker=object())
    record, _ = _run_one(win, "cancel-rip")
    assert record.outcome is Outcome.FAIL
    assert not win.cancelled


# --- wait-for-rip -----------------------------------------------------------


def test_wait_for_rip_arms_a_deadline_rather_than_blocking(qapp, process_until) -> None:
    """A `sleep` here would freeze the window for the whole rip.

    Asserted structurally: after the step, the runner holds a pending deadline
    and a predicate, and control has already returned to us.
    """
    win = _window(rip_worker=object())
    runner = ScriptRunner(win)
    steps = parse("wait-for-rip 60")
    runner._execute(steps[0])
    assert runner._deadline is not None
    assert runner._deadline_predicate is not None
    assert runner._deadline_predicate() is False, "a live rip is not finished"

    # And the predicate flips the moment the window clears its worker — the same
    # fact the UI uses to re-enable its controls, not a second notion of doneness.
    win._rip_worker = None
    assert runner._deadline_predicate() is True


def test_wait_for_rip_refuses_a_nonsense_timeout(qapp, process_until) -> None:
    win = _window()
    for line in ("wait-for-rip 0", "wait-for-rip -5", "wait-for-rip soon"):
        record, _ = _run_one(win, line)
        assert record.outcome is Outcome.ERROR, line


def test_wait_for_rip_caps_an_absurd_timeout_loudly(qapp, process_until) -> None:
    """Never a silent clamp — and, since 2026-08-24, never a silent SKIP either.

    **This test used to assert the wait was REFUSED, and that behaviour destroyed
    a night of drive time.** `wait-for-rip 21600` against the 10800 s cap recorded
    FAIL and returned immediately, so the wait was zero. The next step graded a
    rip 0.4 s old, a cache probe opened the same drive 1.2 s later, and the
    unattended-quit helper killed the reader at 1.48% of track 1.

    The transcript must still say the request was clamped — that half was always
    right, and the word "cap" is still asserted. What changed is that the clamp is
    now honoured rather than used as a reason not to wait. With no rip running
    there is nothing to wait *for*, so the outcome here is still FAIL; the
    behaviour under test is that the detail names the clamp.
    """
    from platterpus.uiscript.runner import MAX_RIP_WAIT_S

    win = _window()
    record, _ = _run_one(win, f"wait-for-rip {int(MAX_RIP_WAIT_S) + 1000}")
    assert record.outcome is Outcome.FAIL
    assert "cap" in record.detail
    assert "CLAMPED" in record.detail or "no rip is running" in record.detail, (
        record.detail
    )


def test_a_wait_for_rip_that_runs_out_ends_the_run_and_cancels_its_rip(
    qapp, process_until, tmp_path, monkeypatch
) -> None:
    """The 2026-10-04 run: section F's wait ran out with its rip still reading.

    H and I then failed against F's rip, and I's `cancel-rip` stopped it, so
    nothing after F was evidence. A wait that runs out with the rip still
    reading now ends the run, every later step is recorded as never reached,
    and the run's own rip is cancelled rather than left to outlive it.

    Since R253 (2026-12-01) it is the CEILING that runs out, not the step's own
    number, so the ceiling is made one second long here.
    """
    monkeypatch.setattr(
        "platterpus.paths.LOG_PATH", tmp_path / "share" / "log.txt", raising=False
    )
    monkeypatch.setattr("platterpus.uiscript.runner.MAX_RIP_WAIT_S", 1.0)
    win = _window()
    runner = ScriptRunner(win)
    emitted: list[Any] = []
    runner.finished.connect(emitted.append)
    runner.start(parse("rip\nwait-for-rip 1\nlog after the wait"))
    assert process_until(lambda: win._rip_controls.started), "floor: Start pressed"
    win._rip_worker = object()  # the rip Start created, still reading

    assert process_until(lambda: bool(emitted), timeout=10), "the run never ended"
    report = emitted[0]
    by_source = {r.source: r for r in report.steps}
    assert by_source["wait-for-rip 1"].outcome is Outcome.FAIL
    assert by_source["log after the wait"].outcome is Outcome.BLOCKED, (
        "a step after a wait that ran out still ran against the live rip"
    )
    assert "still reading" in report.ended_reason, report.ended_reason
    assert win.cancelled, "the run ended and left its rip reading"
    assert any(
        r.outcome is Outcome.INFO and "cancelled" in r.detail for r in report.steps
    ), "the cancel is not in the transcript"
    # TASKS R62: disc 1 of 2026-10-21 was cancelled this way, and the app log and
    # the EAC-layout log both said the user had done it. The cause names the limit.
    from platterpus.cancel_cause import BY_TIME_LIMIT

    assert win.cancelled.by == BY_TIME_LIMIT, win.cancelled
    assert "wait-for-rip 1" in win.cancelled.detail


def test_a_rip_past_what_the_script_expected_is_waited_for_not_cancelled(
    qapp, process_until, tmp_path, monkeypatch
) -> None:
    """TASKS R253, the owner's option A of 2026-12-01.

    On 2026-11-30 `wait-for-rip 21600` cancelled the damaged disc's securing pass
    on track 18, 12,632 s into the 13,379 s its own limit allowed, and 518 steps
    never ran. The step's number is now what the script EXPECTS: a rip still
    reading past it is waited for, up to the ceiling, the step passes when it
    finishes and says it ran over, and the run goes on.
    """
    monkeypatch.setattr(
        "platterpus.paths.LOG_PATH", tmp_path / "share" / "log.txt", raising=False
    )
    monkeypatch.setattr("platterpus.uiscript.runner.MAX_RIP_WAIT_S", 60.0)
    win = _window()
    runner = ScriptRunner(win)
    emitted: list[Any] = []
    runner.finished.connect(emitted.append)
    runner.start(parse("rip\nwait-for-rip 1\nlog after the wait"))
    assert process_until(lambda: win._rip_controls.started), "floor: Start pressed"
    win._rip_worker = object()  # the rip Start created, still reading
    started = time.monotonic()
    # Past the step's own second, the run is still waiting, not ended.
    assert not process_until(lambda: bool(emitted), timeout=2.5), (
        "the run ended at the step's expected time with the rip still reading"
    )
    assert not win.cancelled, "a rip within its own limits was cancelled"
    win._rip_worker = None  # the rip finishes by itself
    assert process_until(lambda: bool(emitted), timeout=10), "the run never ended"
    assert time.monotonic() - started >= 2.5
    by_source = {r.source: r for r in emitted[0].steps}
    wait = by_source["wait-for-rip 1"]
    assert wait.outcome is Outcome.PASS, wait.detail
    assert "past the 1s this step expected" in wait.detail, wait.detail
    assert by_source["log after the wait"].outcome is Outcome.PASS


def test_the_rip_wait_ceiling_is_the_owners_ten_hours() -> None:
    """The owner's number (2026-12-01, R253): changing it is the owner's call."""
    from platterpus.uiscript.runner import MAX_RIP_WAIT_S

    assert MAX_RIP_WAIT_S == 10 * 60 * 60


def test_an_overnight_wait_outlasts_the_ordinary_ceiling_and_says_so(
    qapp, process_until, tmp_path, monkeypatch
) -> None:
    """TASKS R356, the owner's "Reorder, longer wait" of 2026-12-14.

    On 2026-12-13 the damaged disc's secure re-read was cancelled at the
    ten-hour ceiling at 96 % of track 18's fourth pass. The step that says
    `overnight` waits to the sixteen-hour ceiling instead, for itself alone: a
    rip still reading past the ORDINARY ceiling is waited for, not cancelled.
    The ceilings are shortened here so the same shape runs in seconds.
    """
    monkeypatch.setattr(
        "platterpus.paths.LOG_PATH", tmp_path / "share" / "log.txt", raising=False
    )
    monkeypatch.setattr("platterpus.uiscript.runner.MAX_RIP_WAIT_S", 1.0)
    monkeypatch.setattr("platterpus.uiscript.runner.MAX_OVERNIGHT_RIP_WAIT_S", 60.0)
    win = _window()
    runner = ScriptRunner(win)
    emitted: list[Any] = []
    runner.finished.connect(emitted.append)
    runner.start(parse("rip\nwait-for-rip 1 overnight\nlog after the wait"))
    assert process_until(lambda: win._rip_controls.started), "floor: Start pressed"
    win._rip_worker = object()  # the rip Start created, still reading
    assert not process_until(lambda: bool(emitted), timeout=2.5), (
        "the overnight wait ended at the ordinary ceiling with the rip reading"
    )
    assert not win.cancelled, "a rip inside the overnight ceiling was cancelled"
    win._rip_worker = None  # the rip finishes by itself
    assert process_until(lambda: bool(emitted), timeout=10), "the run never ended"
    by_source = {r.source: r for r in emitted[0].steps}
    wait = by_source["wait-for-rip 1 overnight"]
    assert wait.outcome is Outcome.PASS, wait.detail
    assert by_source["log after the wait"].outcome is Outcome.PASS


def test_an_overnight_wait_still_ends_at_its_own_ceiling(
    qapp, process_until, tmp_path, monkeypatch
) -> None:
    """The allowance is longer, not unbounded: at the overnight ceiling the run
    ends and its rip is cancelled, as at the ordinary one (R253)."""
    monkeypatch.setattr(
        "platterpus.paths.LOG_PATH", tmp_path / "share" / "log.txt", raising=False
    )
    monkeypatch.setattr("platterpus.uiscript.runner.MAX_RIP_WAIT_S", 0.5)
    monkeypatch.setattr("platterpus.uiscript.runner.MAX_OVERNIGHT_RIP_WAIT_S", 1.5)
    win = _window()
    runner = ScriptRunner(win)
    emitted: list[Any] = []
    runner.finished.connect(emitted.append)
    runner.start(parse("rip\nwait-for-rip 1 overnight\nlog after the wait"))
    assert process_until(lambda: win._rip_controls.started), "floor: Start pressed"
    win._rip_worker = object()
    assert process_until(lambda: bool(emitted), timeout=10), "the run never ended"
    by_source = {r.source: r for r in emitted[0].steps}
    assert by_source["wait-for-rip 1 overnight"].outcome is Outcome.FAIL
    assert "ceiling" in by_source["wait-for-rip 1 overnight"].detail
    assert by_source["log after the wait"].outcome is Outcome.BLOCKED
    assert win.cancelled, "the run ended and left its rip reading"


def test_a_second_word_that_is_not_overnight_is_refused() -> None:
    """A typo is not the ordinary ceiling read quietly: it is said."""
    from platterpus.uiscript.runner import (
        MAX_OVERNIGHT_RIP_WAIT_S,
        MAX_RIP_WAIT_S,
        rip_wait_ceiling,
    )

    assert rip_wait_ceiling(()) == (MAX_RIP_WAIT_S, "")
    assert rip_wait_ceiling(("overnight",)) == (MAX_OVERNIGHT_RIP_WAIT_S, "")
    assert rip_wait_ceiling(("Overnight",)) == (MAX_OVERNIGHT_RIP_WAIT_S, "")
    ceiling, problem = rip_wait_ceiling(("tonight",))
    assert ceiling == MAX_RIP_WAIT_S and "tonight" in problem
    win = _window()
    record, _ = _run_one(win, "wait-for-rip 60 tonight")
    assert record.outcome is Outcome.ERROR and "overnight" in record.detail


def test_stopping_a_run_cancels_only_its_own_rip(qapp, process_until) -> None:
    """The console's Stop, and `abort`: the run's rip stops with the run.

    Only a rip this script's last `rip` step started, which is the predicate
    `cancel-rip` uses; a rip already being cancelled is not cancelled again.
    """
    own = _window()
    records, runner = _run_lines(own, "rip")
    assert records[0].outcome is Outcome.PASS, "floor: Start pressed"
    own._rip_worker = object()
    runner._timer.start()  # what `start()` does, so `stop()` sees a live run
    runner.stop("stopped by the user")
    assert own.cancelled, "Stop left the run's own rip reading"
    from platterpus.cancel_cause import BY_RUN_ENDED

    assert own.cancelled.by == BY_RUN_ENDED, own.cancelled  # TASKS R62

    # The 2026-10-04 shape: an earlier `rip` step started a rip (F), and the
    # last one was refused because that rip was still reading (I). The rip
    # running now is not the last `rip` step's, so Stop must leave it to the
    # predicate `cancel-rip` uses rather than to "some rip is running".
    foreign = _window()
    records, runner = _run_lines(foreign, "rip")
    assert records[0].outcome is Outcome.PASS, "floor: the earlier rip started"
    foreign._rip_worker = object()  # F's rip, still reading
    (refused,) = parse("rip")
    runner._execute(refused)
    assert runner._report.steps[-1].outcome is Outcome.FAIL, "floor: I was refused"
    runner._timer.start()
    runner.stop("stopped by the user")
    assert not foreign.cancelled, "Stop cancelled a rip the last rip step did not start"

    cancelling = _window()
    records, runner = _run_lines(cancelling, "rip")
    cancelling._rip_worker = object()
    cancelling._rip_cancelled = True  # the window is already cancelling it
    runner._timer.start()
    runner.stop("stopped by the user")
    assert not cancelling.cancelled, "a second Cancel was sent to a rip stopping"


def test_a_run_that_reaches_its_end_leaves_a_rip_it_did_not_wait_for(
    qapp, process_until, tmp_path, monkeypatch
) -> None:
    """Only an early stop cancels. A script that starts a rip and ends without
    waiting has said what it wants; the session then waits for the rip before
    it packs (`_acceptance_rip_at_end`)."""
    monkeypatch.setattr(
        "platterpus.paths.LOG_PATH", tmp_path / "share" / "log.txt", raising=False
    )
    win = _window()
    controls = win._rip_controls

    def press_start() -> None:
        controls.started = True
        win._rip_worker = object()  # the rip Start creates, still reading

    controls._on_start = press_start
    runner = ScriptRunner(win)
    emitted: list[Any] = []
    runner.finished.connect(emitted.append)
    runner.start(parse("rip\nwait 1\nlog done"))
    assert process_until(lambda: bool(emitted), timeout=10)
    assert win._rip_worker is not None, "floor: the rip was not running at the end"
    assert emitted[0].steps[-1].source == "log done", "floor: the run reached its end"
    assert not win.cancelled


# --- expect-tracks ----------------------------------------------------------


def test_expect_tracks_is_a_real_floor(qapp, process_until) -> None:
    win = _window()
    assert _run_one(win, "expect-tracks 14")[0].outcome is Outcome.PASS
    assert _run_one(win, "expect-tracks 13")[0].outcome is Outcome.FAIL
    assert _run_one(win, "expect-tracks nine")[0].outcome is Outcome.ERROR


def test_expect_tracks_fails_when_nothing_is_loaded(qapp, process_until) -> None:
    """The case the floor exists for: a rip that identified nothing."""
    win = _window(track_table=_TrackTable(count=0))
    assert _run_one(win, "expect-tracks 14")[0].outcome is Outcome.FAIL


def test_expect_tracks_at_least_form(qapp, process_until) -> None:
    """`3+` means at least three, which is what a disc-agnostic script wants.

    Added 0.6.18. `rigcancelandoverread.txt` promises at the top that it needs no
    editing and works on any ordinary CD, and then asserted `expect-tracks 3` —
    "this disc has exactly three tracks" — while meaning "at least the three I am
    about to select". It failed twice per run on the 14-track rig disc, in a
    transcript whose purpose was proving the rip worked, and there was no exact
    number that could satisfy both the assertion and the promise.
    """
    win = _window()  # 14 rows
    assert _run_one(win, "expect-tracks 3+")[0].outcome is Outcome.PASS
    assert _run_one(win, "expect-tracks 14+")[0].outcome is Outcome.PASS
    assert _run_one(win, "expect-tracks 15+")[0].outcome is Outcome.FAIL


def test_the_at_least_form_still_catches_a_disc_that_identified_nothing(
    qapp, process_until
) -> None:
    """The counter-test, and the one that matters most.

    A looser assertion is only worth having if it still fails on the case the
    strict one existed for. `1+` against an empty table is the vacuous-pass shape
    the verb's own docstring calls the floor — if the `+` form had been written as
    "pass unless we can prove otherwise" it would report PASS here, and every
    script using it would have a check that cannot fail.
    """
    win = _window(track_table=_TrackTable(count=0))
    assert _run_one(win, "expect-tracks 1+")[0].outcome is Outcome.FAIL
    assert _run_one(win, "expect-tracks 3+")[0].outcome is Outcome.FAIL


def test_a_malformed_at_least_count_is_an_error_not_a_pass(qapp, process_until) -> None:
    """`+` alone, or a word with a `+`, must not read as zero-or-more."""
    win = _window()
    assert _run_one(win, "expect-tracks +")[0].outcome is Outcome.ERROR
    assert _run_one(win, "expect-tracks nine+")[0].outcome is Outcome.ERROR


# --- set / expect / expect-contains -----------------------------------------


def test_set_changes_the_config_and_pushes_it_to_the_rip_controls(
    qapp, process_until
) -> None:
    win = _window()
    record, _ = _run_one(win, "set force_overread off")
    assert record.outcome is Outcome.PASS
    assert win._config.force_overread is False
    assert win._rip_controls.config_pushed is win._config
    assert win.saved and win.saved[-1] is win._config


def test_set_refuses_a_value_the_settings_dialog_would_refuse(
    qapp, process_until
) -> None:
    win = _window()
    before = win._config
    record, _ = _run_one(win, "set output_format mp4")
    assert record.outcome is Outcome.FAIL
    assert win._config is before, "a rejected set must not have been applied"
    assert not win.saved, "a rejected set must not reach the disk"


def test_set_refuses_an_unknown_field(qapp, process_until) -> None:
    win = _window()
    record, _ = _run_one(win, "set not_a_setting 3")
    assert record.outcome is Outcome.ERROR
    assert "not_a_setting" in record.detail


def test_set_refuses_a_malformed_value_for_a_known_field(qapp, process_until) -> None:
    win = _window()
    record, _ = _run_one(win, "set max_retries lots")
    assert record.outcome is Outcome.ERROR


def test_expect_and_expect_contains(qapp, process_until) -> None:
    win = _window(config=dataclasses.replace(Config(), output_format="flac"))
    assert _run_one(win, "expect output_format flac")[0].outcome is Outcome.PASS
    assert _run_one(win, "expect output_format wavpack")[0].outcome is Outcome.FAIL
    assert _run_one(win, "expect-contains output_format fla")[0].outcome is Outcome.PASS
    assert _run_one(win, "expect-contains output_format zzz")[0].outcome is Outcome.FAIL
    assert _run_one(win, "expect nope 1")[0].outcome is Outcome.ERROR


def test_a_saved_config_failure_is_reported_not_swallowed(qapp, process_until) -> None:
    """The set still applies for the session, and the transcript says it did not
    reach disk. Going quiet would leave a run whose settings nobody can reproduce."""
    win = _window()

    def boom(_config: Config) -> None:
        raise OSError("read-only file system")

    win._save_config = boom
    record, _ = _run_one(win, "set force_overread on")
    assert record.outcome is Outcome.PASS
    assert "not saved to disk" in record.detail
    assert win._config.force_overread is True


# --- The run must leave a folder, not a window full of text -----------------


def _finished_report(runner: Any, qapp: Any, process_until: Any) -> Any:
    """Drive `runner` to its natural end and return the emitted RunReport.

    Uses the real `start()` → `_tick()` path rather than poking `_persist`
    directly, because the defect this guards against is not "the writer is
    broken" — it is "the writer exists and nothing calls it", which is the shape
    `CLAUDE.md` records as having shipped three times (a `cancel()` calling an
    ABC no-op, a `RipHandle.cancel` called from nowhere, a flag nobody checks).
    """
    emitted: list[Any] = []
    runner.finished.connect(emitted.append)
    runner.start(parse("log hello\nlog goodbye"), source="log hello\nlog goodbye")
    assert process_until(lambda: bool(emitted)), "the run never finished"
    return emitted[0]


def test_a_finished_run_writes_its_transcript_and_json_to_disk(
    qapp, process_until, tmp_path, monkeypatch
) -> None:
    """The operator's deliverable is a folder, not a text selection.

    Before this, the only route off the rig was the console's *Save transcript…*
    button — a human, after an unattended run. On the 2026-08-12 pass the
    transcript came back pasted into a chat message instead.
    """
    monkeypatch.setattr(
        "platterpus.paths.LOG_PATH", tmp_path / "share" / "log.txt", raising=False
    )
    runner = ScriptRunner(_window())
    report = _finished_report(runner, qapp, process_until)

    assert report.artifact_dir, "the run finished without naming an output folder"
    directory = Path(report.artifact_dir)
    transcript = (directory / "transcript.txt").read_text(encoding="utf-8")
    payload = json.loads((directory / "report.json").read_text(encoding="utf-8"))

    # Non-triviality: an empty file compares equal to an empty file, so assert
    # the run's actual content reached both forms rather than that they exist.
    assert "log hello" in transcript and "log goodbye" in transcript
    assert [step["source"] for step in payload["steps"]] == ["log hello", "log goodbye"]
    # And the transcript must name the folder it is sitting in — that string is
    # the entire answer to "what do I upload".
    assert str(directory) in transcript


def test_the_writer_is_reachable_from_both_ends_of_a_run(
    qapp, process_until, tmp_path, monkeypatch
) -> None:
    """A run stopped early is the case that most needs its evidence kept, and it
    leaves by a different exit than a run that completes. Both call the writer.

    This is the revert-proof: deleting either `_persist()` call site leaves the
    other passing, so each is asserted through the path that reaches it.
    """
    monkeypatch.setattr(
        "platterpus.paths.LOG_PATH", tmp_path / "share" / "log.txt", raising=False
    )
    runner = ScriptRunner(_window())
    emitted: list[Any] = []
    runner.finished.connect(emitted.append)
    runner.start(parse("wait 30\nlog never reached"))
    runner.stop("stopped by the operator")
    assert emitted, "stopping did not finish the run"
    report = emitted[0]

    assert report.artifact_dir, "a stopped run left nothing on disk"
    transcript = (Path(report.artifact_dir) / "transcript.txt").read_text(
        encoding="utf-8"
    )
    assert "stopped by the operator" in transcript
    assert "skip" in transcript, "the unreached step is not recorded as skipped"


def test_a_write_failure_is_logged_and_does_not_lose_the_run(
    qapp, process_until, tmp_path, monkeypatch, caplog
) -> None:
    """A full disk at the end of an hour-long disc pass must not also take the
    transcript still sitting in the window. `_persist` reports and returns."""
    monkeypatch.setattr(
        "platterpus.paths.LOG_PATH", tmp_path / "share" / "log.txt", raising=False
    )

    def boom(self: Any, *args: Any, **kwargs: Any) -> None:
        raise OSError("no space left on device")

    monkeypatch.setattr(Path, "write_text", boom)
    runner = ScriptRunner(_window())
    with caplog.at_level("ERROR"):
        report = _finished_report(runner, qapp, process_until)

    # The run itself is intact and still emitted; only the copy on disk is lost.
    assert [step.source for step in report.steps] == ["log hello", "log goodbye"]
    assert "no space left on device" in caplog.text


# --- pick-release: answering the MusicBrainz picker without a person --------


class _Release:
    """As much of a `ReleaseSummary` as the verb touches."""

    def __init__(self, mbid: str, title: str = "Every Breath You Take") -> None:
        self.mbid = mbid
        self.title = title


class _FakeTable:
    """Stands in for the picker's `QTableWidget`.

    **`setCurrentCell`, not `setCurrentRow`** — and getting that wrong is the
    whole reason this class is now pinned against the real widget below. The
    first version provided `setCurrentRow`, which `QListWidget` has and
    `QTableWidget` does not, so every test here passed while the shipped verb
    raised `AttributeError` on the rig 25 times in a single step. The stub was
    kinder than the product, exactly as `CLAUDE.md` warns.
    """

    def __init__(self) -> None:
        self.current = -1

    def setCurrentCell(self, row: int, column: int) -> None:  # Qt
        self.current = row


class ReleasePickerDialog:  # the name IS the interface here
    """Stand-in matched by class name, exactly as the runner matches the real one.

    **What it does that the real dialog does not:** it does not lay out widgets,
    does not populate a table, and `accept()` only records a flag instead of
    ending a modal loop. The three things the verb actually touches — `_releases`,
    `_table.setCurrentRow`, `accept()` — are pinned against the real class by
    `test_the_stand_in_matches_the_real_pickers_surface` below, so this cannot
    drift into satisfying a verb the product would not.
    """

    def __init__(
        self, releases: list[_Release], visible: bool = True, scan_request: int = 0
    ) -> None:
        self._releases = releases
        self._table = _FakeTable()
        self._visible = visible
        self.accepted = False
        self.scan_request = scan_request

    def isVisible(self) -> bool:  # Qt spelling
        return self._visible

    def accept(self) -> None:
        self.accepted = True


def _with_picker(monkeypatch: Any, dialog: Any) -> None:
    """Make `_release_picker()` find `dialog` (or nothing, for None)."""
    import platterpus.uiscript.runner as runner_mod

    monkeypatch.setattr(runner_mod, "_release_picker", lambda: dialog)


def test_the_stand_in_matches_the_real_pickers_surface() -> None:
    """The floor. A stub that answers whatever the verb asks would let the verb
    reach for attributes the real dialog does not have, and every test below
    would still pass while the verb died in front of an unattended batch."""
    from platterpus.ui.release_picker import ReleasePickerDialog as Real

    for name in ("_releases", "_table", "accept", "isVisible", "scan_request"):
        assert hasattr(Real, name) or f"self.{name}" in __import__("inspect").getsource(
            Real.__init__
        ), f"the real ReleasePickerDialog has no {name!r}, but the verb uses it"


def test_it_chooses_the_release_the_script_names(
    qapp, process_until, monkeypatch
) -> None:
    win = _window()
    runner = ScriptRunner(win)
    dialog = ReleasePickerDialog(
        [
            _Release("aaaa1111-0000-0000-0000-000000000000"),
            _Release("d14a7546-815b-43c6-8af6-35cff6cee1d0"),
            _Release("bbbb2222-0000-0000-0000-000000000000"),
        ]
    )
    _with_picker(monkeypatch, dialog)

    runner.start(parse("pick-release d14a7546-815b-43c6-8af6-35cff6cee1d0"))
    assert process_until(lambda: bool(runner._report.steps)), "never resolved"

    record = runner._report.steps[-1]
    assert record.outcome is Outcome.PASS, record.detail
    assert dialog._table.current == 1, "selected the wrong row"
    assert dialog.accepted, "the picker was never accepted"
    assert "d14a7546-815b-43c6-8af6-35cff6cee1d0" in record.detail
    assert "row 2 of 3" in record.detail


def test_the_optional_timeout_is_not_swallowed_into_the_mbid(
    qapp, process_until, monkeypatch
) -> None:
    """Regression: the first version used `joined()`, so `pick-release <mbid> 60`
    searched for "<mbid> 60" and matched nothing — the verb would have timed out
    on the very disc it was written for."""
    win = _window()
    runner = ScriptRunner(win)
    dialog = ReleasePickerDialog([_Release("d14a7546-815b-43c6-8af6-35cff6cee1d0")])
    _with_picker(monkeypatch, dialog)

    runner.start(parse("pick-release d14a7546-815b-43c6-8af6-35cff6cee1d0 60"))
    assert process_until(lambda: bool(runner._report.steps))
    assert runner._report.steps[-1].outcome is Outcome.PASS
    assert dialog.accepted


def test_an_unknown_release_fails_and_leaves_the_picker_alone(
    qapp, process_until, monkeypatch
) -> None:
    """Choosing *something else* would tag the rip from the wrong release — an
    error that survives into an archive. Failing the step is the cheap outcome."""
    win = _window()
    runner = ScriptRunner(win)
    dialog = ReleasePickerDialog([_Release("aaaa1111-0000-0000-0000-000000000000")])
    _with_picker(monkeypatch, dialog)

    runner.start(parse("pick-release ffff9999-0000-0000-0000-000000000000"))
    assert process_until(lambda: bool(runner._report.steps))

    record = runner._report.steps[-1]
    assert record.outcome is Outcome.FAIL
    assert not dialog.accepted, "it accepted a release the script did not name"
    assert dialog._table.current == -1, "it moved the selection anyway"
    assert "aaaa1111-0000-0000-0000-000000000000" in record.detail, (
        "the failure does not say what WAS offered, so it cannot be acted on"
    )


def test_no_picker_plus_loaded_tracks_is_a_pass_that_says_why(
    qapp, process_until, monkeypatch
) -> None:
    """A disc with one candidate opens no picker. That must not fail — but it is
    the 'satisfied by finding nothing' shape, so it is only accepted alongside
    positive evidence that the disc really did identify."""
    win = _window()  # the stub track table carries 14 tracks
    win._current_release_id = "d14a7546-815b-43c6-8af6-35cff6cee1d0"
    runner = ScriptRunner(win)
    _with_picker(monkeypatch, None)

    runner.start(parse("pick-release d14a7546"))
    assert process_until(lambda: bool(runner._report.steps))

    record = runner._report.steps[-1]
    assert record.outcome is Outcome.PASS
    assert "14 track(s) are loaded" in record.detail
    assert "d14a7546-815b-43c6-8af6-35cff6cee1d0" in record.detail
    assert "nothing to pick" in record.detail


def test_loaded_rows_under_the_unknown_album_dialog_are_not_an_identification(
    qapp, process_until, monkeypatch
) -> None:
    """The 2026-10-04 rig runs 1 and 2: a disc MusicBrainz does not know loads
    placeholder rows and opens "Rip as unknown album", and this verb said "the
    disc identified unambiguously"."""
    import platterpus.uiscript.runner as runner_mod

    win = _window()  # 14 rows, and no release held
    runner = ScriptRunner(win)
    _with_picker(monkeypatch, None)
    monkeypatch.setattr(runner_mod, "_unknown_album_dialog", lambda: object())

    runner.start(parse("pick-release 1"))
    assert process_until(lambda: bool(runner._report.steps))

    record = runner._report.steps[-1]
    assert record.outcome is Outcome.FAIL, record.detail
    assert "Rip as unknown album" in record.detail
    assert "identified unambiguously" not in record.detail


def test_a_malformed_release_id_is_not_an_identification(
    qapp, process_until, monkeypatch
) -> None:
    """The fact `expect-identified` keys on is a WELL-FORMED id; so does this."""
    win = _window()
    win._current_release_id = "not-a-uuid"
    runner = ScriptRunner(win)
    _with_picker(monkeypatch, None)

    runner.start(parse("pick-release 1 2"))
    assert process_until(lambda: bool(runner._report.steps), timeout=8.0)

    assert runner._report.steps[-1].outcome is Outcome.FAIL


def test_loaded_rows_with_no_release_yet_keep_waiting(
    qapp, process_until, monkeypatch
) -> None:
    """Rows from the disc scan arrive before the MusicBrainz answer: not yet a pass."""
    win = _window()  # 14 rows, and no release held
    runner = ScriptRunner(win)
    _with_picker(monkeypatch, None)

    runner.start(parse("pick-release 1 2"))
    assert process_until(lambda: bool(runner._report.steps), timeout=8.0)

    record = runner._report.steps[-1]
    assert record.outcome is Outcome.FAIL, "it passed before anything was identified"
    assert "no release was identified" in record.detail, record.detail


def test_no_picker_and_no_tracks_keeps_waiting_then_fails(
    qapp, process_until, monkeypatch
) -> None:
    """The case the pass above must not absorb: the scan simply has not finished.
    Passing here would report success for a disc that was never identified."""
    win = _window(track_table=_TrackTable(count=0))
    runner = ScriptRunner(win)
    _with_picker(monkeypatch, None)

    runner.start(parse("pick-release d14a7546 1"))
    assert process_until(lambda: bool(runner._report.steps), timeout=8.0)

    record = runner._report.steps[-1]
    assert record.outcome is Outcome.FAIL
    assert "no release picker appeared" in record.detail
    assert "no tracks" in record.detail


def test_an_ambiguous_prefix_refuses_rather_than_taking_the_first(
    qapp, process_until, monkeypatch
) -> None:
    win = _window()
    runner = ScriptRunner(win)
    dialog = ReleasePickerDialog(
        [
            _Release("d14a7546-aaaa-0000-0000-000000000000"),
            _Release("d14a7546-bbbb-0000-0000-000000000000"),
        ]
    )
    _with_picker(monkeypatch, dialog)

    runner.start(parse("pick-release d14a7546"))
    assert process_until(lambda: bool(runner._report.steps))
    assert runner._report.steps[-1].outcome is Outcome.FAIL
    assert not dialog.accepted


def test_a_picker_whose_internals_changed_is_reported_not_crashed(
    qapp, process_until, monkeypatch
) -> None:
    """The verb reaches `_table` duck-typed, because importing the real dialog
    here would be circular. That makes a rename an AttributeError inside an
    unattended batch unless it is checked — so it is checked, and it says which
    attribute went missing rather than dying."""

    class _Renamed:
        def __init__(self) -> None:
            self._releases = [_Release("d14a7546-815b-43c6-8af6-35cff6cee1d0")]
            self.accepted = False

        def isVisible(self) -> bool:  # Qt spelling
            return True

        def accept(self) -> None:
            self.accepted = True

    win = _window()
    runner = ScriptRunner(win)
    dialog = _Renamed()
    _with_picker(monkeypatch, dialog)

    runner.start(parse("pick-release d14a7546-815b-43c6-8af6-35cff6cee1d0"))
    assert process_until(lambda: bool(runner._report.steps))

    record = runner._report.steps[-1]
    assert record.outcome is Outcome.ERROR
    assert "setCurrentCell" in record.detail
    assert not dialog.accepted, "it accepted without ever moving the selection"


def test_the_fake_table_speaks_the_real_widgets_api() -> None:
    """The floor that was missing, and its absence shipped a broken verb.

    `test_the_stand_in_matches_the_real_pickers_surface` checked that the dialog
    has a `_table`. It did not check what that table *is*, so the fake was free
    to offer `setCurrentRow` — a `QListWidget` method — while the real
    `QTableWidget` has only `setCurrentCell`. Every test passed; the rig raised
    `AttributeError` 25 times in one step.

    So: every method the verb calls on the table is asserted to exist on the
    **real** widget class, and the method the fake does NOT have is asserted
    absent, so the fake cannot drift back into inventing API.
    """
    from PySide6.QtWidgets import QTableWidget

    from platterpus.ui.release_picker import ReleasePickerDialog as Real

    assert "QTableWidget" in inspect.getsource(Real.__init__), (
        "the picker no longer builds a QTableWidget — re-check what the verb calls"
    )
    assert hasattr(QTableWidget, "setCurrentCell"), (
        "the real widget lost setCurrentCell; the verb calls it"
    )
    assert not hasattr(QTableWidget, "setCurrentRow"), (
        "QTableWidget gained setCurrentRow — this test encodes that it has NOT, "
        "which is why the shipped verb was wrong; revisit the fix"
    )
    assert hasattr(_FakeTable, "setCurrentCell")
    assert not hasattr(_FakeTable, "setCurrentRow"), (
        "the fake is offering API the real widget does not have — the exact "
        "shape that let a broken verb ship"
    )


def test_a_faulting_predicate_ends_the_step_once(
    qapp, process_until, monkeypatch
) -> None:
    """One raise must end the step, not be retried every 120 ms forever.

    On the rig a single `AttributeError` produced **25 identical ERROR rows** for
    one script line, and only a human clicking the dialog stopped it. A
    transcript like that buries every other finding in the run.
    """
    import platterpus.uiscript.runner as runner_mod

    def boom() -> bool:
        raise RuntimeError("predicate is broken")

    win = _window()
    runner = ScriptRunner(win)
    monkeypatch.setattr(
        runner_mod,
        "_release_picker",
        lambda: (_ for _ in ()).throw(RuntimeError("predicate is broken")),
    )

    runner.start(parse("pick-release d14a7546 30"))
    assert process_until(lambda: bool(runner._report.steps))
    # Give it several more ticks — a retry loop would pile up more records.
    assert not process_until(lambda: len(runner._report.steps) > 1, timeout=2.0), (
        f"the faulting step was retried: {len(runner._report.steps)} records for "
        "one line — this is the 25-row rig failure"
    )

    record = runner._report.steps[0]
    assert record.outcome is Outcome.ERROR
    assert "faulted and the step was ended rather than retried" in record.detail
    assert "predicate is broken" in record.detail


# --- pick-release phase 2: the tracks have to actually arrive ---------------
#
# The rig failure this section pins (2026-08-18, app 0.6.16). `pick-release`
# returned PASS the instant it called `dialog.accept()`, but the window's
# `_fetch_release_detail` *emits* to the MusicBrainz worker thread rather than
# calling it — so at the moment the verb declared success, no release had been
# fetched, no tags applied and no track rows existed. Measured: picker accepted
# at 20:08:25,436, `expect-tracks 3` failed with "found 0" at 20:08:25,560 —
# 124 ms later. All eight failures in that run descend from this one line.
#
# Note what the pre-existing tests above could not see: `_TrackTable()` starts
# with 14 rows, so the stand-in was already in the post-fetch state before the
# verb ran. The fake was kinder than the product, which is why every one of them
# passed against the broken verb. These tests start EMPTY.


class _LateTrackTable(_TrackTable):
    """A track table that starts empty and is filled by the test, on cue.

    This is the difference between the harness and the rig that mattered: on the
    rig the table is empty when the picker closes and fills a network round-trip
    later. A fixture that is already full cannot express the bug.
    """

    def __init__(self) -> None:
        super().__init__(count=0)

    def arrive(self, count: int = 14) -> None:
        """The MusicBrainz release detail came back and the rows were built."""
        self._tracks = [_Track(n) for n in range(1, count + 1)]


def test_it_does_not_pass_until_the_tracks_actually_load(
    qapp, process_until, monkeypatch
) -> None:
    """The regression. Accepting the dialog is not the end of the work.

    Revert check: with `_try_pick_release` returning True straight after
    `dialog.accept()`, the first `process_until` below succeeds and the assertion
    that no step was recorded fails — which is the rig transcript exactly.
    """
    table = _LateTrackTable()
    win = _window(track_table=table)
    runner = ScriptRunner(win)
    dialog = ReleasePickerDialog([_Release("d14a7546-815b-43c6-8af6-35cff6cee1d0")])
    _with_picker(monkeypatch, dialog)

    runner.start(parse("pick-release d14a7546-815b-43c6-8af6-35cff6cee1d0 30"))

    # The picker is answered promptly...
    assert process_until(lambda: dialog.accepted), "the picker was never accepted"
    # ...and the step is still open, because nothing has loaded yet. This is the
    # window in which the old verb handed control to `expect-tracks`.
    assert not process_until(lambda: bool(runner._report.steps), timeout=1.0), (
        "pick-release reported a result while the track table was still empty — "
        "the rig race is back"
    )

    # The MB detail lands.
    table.arrive(14)
    assert process_until(lambda: bool(runner._report.steps)), "never resolved"

    record = runner._report.steps[-1]
    assert record.outcome is Outcome.PASS, record.detail
    assert "d14a7546-815b-43c6-8af6-35cff6cee1d0" in record.detail
    assert "14 track(s) loaded" in record.detail, (
        f"the transcript must record the positive evidence, got {record.detail!r}"
    )


def test_a_release_whose_tracks_never_arrive_fails_and_says_so(
    qapp, process_until, monkeypatch
) -> None:
    """Timing out after a successful pick must not blame the picker.

    The message armed at the start of the verb says "no release picker appeared".
    Once one has appeared and been answered, that sentence is false, and a report
    that carries it sends the next reader into the wrong subsystem. The failure
    is real either way; only the diagnosis differs, and the diagnosis is the
    whole value of the transcript.
    """
    table = _LateTrackTable()  # nothing ever arrives
    win = _window(track_table=table)
    runner = ScriptRunner(win)
    dialog = ReleasePickerDialog([_Release("d14a7546-815b-43c6-8af6-35cff6cee1d0")])
    _with_picker(monkeypatch, dialog)

    runner.start(parse("pick-release d14a7546-815b-43c6-8af6-35cff6cee1d0 1"))
    assert process_until(lambda: bool(runner._report.steps), timeout=10.0)

    record = runner._report.steps[-1]
    assert record.outcome is Outcome.FAIL, record.detail
    assert "no tracks ever loaded" in record.detail, record.detail
    assert "MusicBrainz" in record.detail, record.detail
    assert "no release picker appeared" not in record.detail, (
        "it blamed the picker, which appeared and was answered: " + record.detail
    )


def test_the_no_picker_and_picker_arms_demand_the_same_evidence(
    qapp, process_until, monkeypatch
) -> None:
    """Both branches of the verb must refuse to pass on an empty track table.

    The asymmetry is what shipped: the "no picker appeared" branch already
    required loaded tracks as positive evidence (a pass that can be satisfied by
    finding nothing is decoration — `CLAUDE.md`), while the "picker appeared"
    branch passed on an empty table. The rule had been applied where it was
    noticed rather than where it held.
    """
    for with_picker in (True, False):
        table = _LateTrackTable()
        win = _window(track_table=table)
        runner = ScriptRunner(win)
        dialog = (
            ReleasePickerDialog([_Release("d14a7546-815b-43c6-8af6-35cff6cee1d0")])
            if with_picker
            else None
        )
        _with_picker(monkeypatch, dialog)

        runner.start(parse("pick-release d14a7546-815b-43c6-8af6-35cff6cee1d0 30"))
        # `r=runner` binds this iteration's runner into the lambda. Without it
        # ruff's B023 fires and, worse, both iterations would poll whichever
        # runner the loop variable last held.
        assert not process_until(lambda r=runner: bool(r._report.steps), timeout=1.0), (
            f"passed on an empty track table (picker present: {with_picker})"
        )
        runner.stop()


# --- `(ripper)` in an album title: the two-pass collision fix ---------------
#
# A two-pass hardware session rips the same disc on two ripper builds. The album
# title decides the output folder, so a fixed title makes pass 2 land on top of
# pass 1 and destroy the evidence. The workaround was two `mv` commands handed to
# the operator between passes — hand-work the software should do (`CLAUDE.md`).


def _run_cyanrip_step(runner: ScriptRunner, output: str, exit_code: int = 0) -> None:
    """Play a completed `cyanrip` verb through the runner's REAL collector.

    Deliberately not `runner._last_cyanrip_output = banner`, which is what this
    helper used to do. That shortcut is the *"what does my stand-in do that the
    real thing does not?"* trap in miniature: it wrote the field the reader read,
    so it would have kept passing against a build where the absorber that
    populates the latch was never called at all — which is precisely the 0.6.18
    defect. Constructing the job and calling `_service_cyanrip` exercises the
    production path from a finished subprocess to the latched tag.
    """
    job = _CyanripJob(
        step=parse("cyanrip --version")[0],
        argv=["cyanrip", "--version"],
        started=time.monotonic(),
        done=threading.Event(),
        result=(exit_code, output),
    )
    job.done.set()
    runner._pending_cyanrip = job
    runner._service_cyanrip()


def _window_with_banner(runner: ScriptRunner, banner: str) -> None:
    """Give the runner a captured `cyanrip --version` banner, as section A does."""
    if banner:
        _run_cyanrip_step(runner, banner)


def test_the_ripper_placeholder_expands_to_the_installed_build_tag(qapp) -> None:
    win = _window()
    runner = ScriptRunner(win)
    _window_with_banner(
        runner, "cyanrip 0.9.4-rc1+platterpus.5 (platterpus-fork-gddf7ac3)"
    )

    runner._execute(parse("album cancel me (ripper)")[0])

    record = runner._report.steps[-1]
    assert record.outcome is Outcome.PASS, record.detail
    assert win._track_table._album_title_edit.text() == (
        "cancel me platterpus-fork-gddf7ac3"
    )


def test_two_builds_produce_two_different_album_folders(qapp) -> None:
    """The property the whole fix exists for, asserted as a RELATION.

    Testing one expansion alone would pass against a function that returned a
    constant. What matters is that two different builds give two different
    titles — that is what stops pass 2 overwriting pass 1.
    """
    titles = []
    for banner in (
        "cyanrip 0.9.4-rc1+platterpus.5 (platterpus-fork-gddf7ac3)",
        "cyanrip 0.9.4-rc1+platterpus.6 (platterpus-fork-gc4d1a00)",
    ):
        win = _window()
        runner = ScriptRunner(win)
        _window_with_banner(runner, banner)
        runner._execute(parse("album cancel me (ripper)")[0])
        titles.append(win._track_table._album_title_edit.text())

    assert titles[0] != titles[1], (
        f"both builds produced the album folder {titles[0]!r} — pass 2 would "
        "overwrite pass 1's evidence, which is the bug this fixes"
    )
    assert "ddf7ac3" in titles[0] and "c4d1a00" in titles[1], titles


def test_a_later_cyanrip_step_cannot_destroy_the_latched_build_tag(qapp) -> None:
    """The 0.6.18 regression, reproduced from the rig transcript.

    Sequence, exactly as `rigcancelandoverread.txt` runs it: section A captures
    the `--version` banner, section C runs the cache probe, section D expands
    `(ripper)` into the album title. On the real rig section C's probe TIMED OUT
    (`-x` rips the whole disc, so the verb's five-minute ceiling ended it), and
    the timeout path wrote its own error text into the single
    `_last_cyanrip_output` slot the placeholder was reading. Both `album …
    (ripper)` steps then failed with "no build tag has been captured yet" —
    twenty minutes after the tag had been captured and thrown away.

    The rip fell back to the default album title, which is how a cancelled rip's
    two FLACs landed in the real album folder and produced the overwrite prompt
    the maintainer reported as *"that doesn't seem right"*.

    So the assertion is about SURVIVAL, not expansion: the test above already
    proves a fresh banner expands. This one proves a banner survives the traffic
    that follows it.
    """
    win = _window()
    runner = ScriptRunner(win)
    _window_with_banner(
        runner, "cyanrip 0.9.4-rc1+platterpus.5 (platterpus-fork-gddf7ac3)"
    )

    # Section C: a `cyanrip` step whose output carries no version banner at all.
    # Both shapes the rig produced, in the order it produced them.
    _run_cyanrip_step(runner, "Cache probe: 32 sectors\nRipping...", exit_code=1)
    runner._last_cyanrip_output = ""  # the timeout path's own invalidation

    runner._execute(parse("album cancel me (ripper)")[0])

    record = runner._report.steps[-1]
    assert record.outcome is Outcome.PASS, record.detail
    assert win._track_table._album_title_edit.text() == (
        "cancel me platterpus-fork-gddf7ac3"
    ), (
        "a later cyanrip step destroyed the build tag — this is the defect that "
        "sent a cancelled rip into the real album folder"
    )


def test_an_unresolvable_ripper_placeholder_fails_loudly(qapp) -> None:
    """Refusing beats writing the literal text.

    A silently unexpanded `(ripper)` gives both passes the SAME folder name — it
    restores the exact collision the placeholder exists to prevent, while looking
    like it worked. The step fails and names the cause instead.
    """
    win = _window()
    runner = ScriptRunner(win)
    _window_with_banner(runner, "")  # no `cyanrip --version` ran yet

    runner._execute(parse("album cancel me (ripper)")[0])

    record = runner._report.steps[-1]
    assert record.outcome is Outcome.FAIL, record.detail
    assert "cyanrip --version" in record.detail
    assert "(ripper)" not in win._track_table._album_title_edit.text(), (
        "the literal placeholder was written into the album title"
    )


def test_a_title_without_the_placeholder_is_untouched(qapp) -> None:
    """Non-triviality: the expansion must not rewrite ordinary titles, and must
    not require a banner for them."""
    win = _window()
    runner = ScriptRunner(win)
    _window_with_banner(runner, "")

    runner._execute(parse("album Every Breath You Take")[0])

    record = runner._report.steps[-1]
    assert record.outcome is Outcome.PASS, record.detail
    assert win._track_table._album_title_edit.text() == "Every Breath You Take"


# --- `answer-dialog`: the verb that had to exist ----------------------------
#
# Added 2026-08-20 after the cancel-path rig run finished pass=58 fail=2 with
# BOTH failures descending from one unanswered "Album already ripped" modal. The
# obvious fix — put `ok` after `rip` — is a race, because `rip` returns as soon
# as the start is *requested* and the confirmation appears a beat later. These
# tests pin the waiting and the refusal-to-answer-the-wrong-thing, because those
# are the two properties a bare `ok` does not have.


def _drive_deadline(runner: Any, process_until: Any, timeout: float = 2.0) -> Any:
    """Pump until the runner's armed deadline resolves; return its record."""
    process_until(lambda: _service_and_check(runner), timeout=timeout)
    return runner._report.steps[-1] if runner._report.steps else None


def _service_and_check(runner: Any) -> bool:
    if runner._deadline is None:
        return True
    runner._service_deadline()
    return runner._deadline is None


def test_answer_dialog_waits_for_a_dialog_that_is_not_up_yet(
    qapp, process_until
) -> None:
    """**The regression test for the race.**

    A bare `ok` fails here with "no dialog is open", which is the whole reason
    this verb exists: on the rig the dialog arrives after the step that provoked
    it has already returned. So the dialog is deliberately created *after* the
    step is executed, which is the ordering a script actually meets.
    """
    from PySide6.QtWidgets import QDialog

    win = _window()
    record, runner = _run_one(win, "answer-dialog ok 30 Album already ripped")
    assert record is None, "the verb should arm a deadline, not resolve instantly"

    dialog = QDialog(win)
    dialog.setWindowTitle("Album already ripped")
    dialog.setModal(True)
    dialog.show()
    try:
        assert process_until(lambda: dialog.isVisible())
        resolved = _drive_deadline(runner, process_until)
        assert resolved is not None, "the deadline never resolved"
        assert resolved.outcome is Outcome.PASS, resolved.detail
        assert "accepted" in resolved.detail, resolved.detail
        assert "Album already ripped" in resolved.detail, (
            "the transcript must name WHICH dialog was answered — an unattended "
            "run has no operator to remember"
        )
    finally:
        dialog.close()
        dialog.deleteLater()


def test_answer_dialog_refuses_to_answer_a_dialog_it_was_not_told_to_expect(
    qapp, process_until
) -> None:
    """The property that makes an unattended accept safe.

    A verb that answered whatever was on top would dismiss a crash report, an
    overwrite prompt, or a "disc has changed" without anyone knowing. This one
    leaves it alone and says what it saw.

    Asserted on the DIALOG'S STATE, not only on the record: a guard that recorded
    FAIL and accepted anyway would pass a record-only check.
    """
    from PySide6.QtWidgets import QDialog

    win = _window()
    dialog = QDialog(win)
    dialog.setWindowTitle("Something nobody predicted")
    dialog.setModal(True)
    dialog.show()
    try:
        assert process_until(lambda: dialog.isVisible())
        _, runner = _run_one(win, "answer-dialog ok 1 Album already ripped")
        resolved = _drive_deadline(runner, process_until, timeout=4.0)
        assert resolved is not None, "the deadline never resolved"
        assert resolved.outcome is Outcome.FAIL, resolved.detail
        assert "Something nobody predicted" in resolved.detail, (
            "the timeout must name the dialog it found instead — 'no dialog "
            "appeared' and 'the wrong one appeared' are different findings"
        )
        assert dialog.isVisible(), (
            "the unexpected dialog was ANSWERED; refusing to touch it is the "
            "entire safety property of this verb"
        )
    finally:
        dialog.close()
        dialog.deleteLater()


def test_answer_dialog_says_no_dialog_opened_at_all_when_none_does(
    qapp, process_until
) -> None:
    """The other half of the timeout, which must not be conflated with the first.

    Nothing opened => the action that should have raised it did not run. A
    different dialog opened => the app did something unexpected. Reporting both
    as one message throws away the distinction that tells you which.
    """
    win = _window()
    _, runner = _run_one(win, "answer-dialog ok 1 Album already ripped")
    resolved = _drive_deadline(runner, process_until, timeout=4.0)
    assert resolved is not None, "the deadline never resolved"
    assert resolved.outcome is Outcome.FAIL, resolved.detail
    assert "no dialog opened at all" in resolved.detail, resolved.detail


def test_answer_dialog_rejects_a_zero_timeout_because_that_is_the_race() -> None:
    """A zero wait is `ok` with extra steps, so it is refused by name."""
    win = _window()
    record, _ = _run_one(win, "answer-dialog ok 0 Album already ripped")
    assert record is not None
    assert record.outcome is Outcome.ERROR, record.detail
    assert "race" in record.detail, record.detail


def test_answer_dialog_rejects_an_unknown_action() -> None:
    win = _window()
    record, _ = _run_one(win, "answer-dialog maybe 30 Album already ripped")
    assert record is not None
    assert record.outcome is Outcome.ERROR, record.detail
    # Asserted token by token rather than on one phrasing, so growing the
    # vocabulary again does not silently stop checking the earlier members.
    for token in ("ok", "cancel", "click="):
        assert token in record.detail, (
            f"the refusal must name {token!r} as an accepted form; a script "
            f"author reads this message instead of the source"
        )


# --- `answer-dialog click=<label>`: two answers were not enough -------------
#
# `ok`/`cancel` call accept()/reject(), which is the entire vocabulary a
# two-button dialog needs. A dialog with three NAMED choices cannot be answered
# that way at all — and it fails at it *silently*, which is why this needed a
# verb rather than a note. Added 2026-08-21, before it shipped, by reading
# `_confirm_known_overwrite`'s fall-through rather than assuming it.


def _three_button_box(parent: Any, title: str) -> Any:
    """A QMessageBox shaped exactly like `_confirm_known_overwrite`'s.

    Built with `addButton` and a `RejectRole` cancel — the shape whose
    `clickedButton()` stays None after `accept()`. The stand-in must not be
    kinder than the product, so the buttons are added the same way and in the
    same order the product adds them.
    """
    from PySide6.QtWidgets import QMessageBox

    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setText("This album already has a rip.")
    replace = box.addButton("Replace it", QMessageBox.ButtonRole.DestructiveRole)
    new_folder = box.addButton("Rip to a new folder", QMessageBox.ButtonRole.AcceptRole)
    cancel = box.addButton(QMessageBox.StandardButton.Cancel)
    box.setDefaultButton(cancel)
    box.setModal(True)
    return box, replace, new_folder, cancel


def test_answer_dialog_click_presses_the_named_button(qapp, process_until) -> None:
    """**The reason this form exists.**

    Asserted on `clickedButton()` — the thing the product branches on — not on
    the record. A verb that recorded PASS while leaving `clickedButton()` as
    None is exactly the defect being fixed, and a record-only check would pass
    against it.
    """
    win = _window()
    box, _replace, new_folder, _cancel = _three_button_box(win, "Album already ripped")
    box.show()
    try:
        assert process_until(lambda: box.isVisible())
        _, runner = _run_one(win, "answer-dialog click=new 5 Album already ripped")
        resolved = _drive_deadline(runner, process_until, timeout=6.0)
        assert resolved is not None, "the deadline never resolved"
        assert resolved.outcome is Outcome.PASS, resolved.detail
        assert box.clickedButton() is new_folder, (
            f"the named button was not the one pressed; clickedButton() is "
            f"{box.clickedButton()!r}. This is the assertion the whole form "
            f"exists for — `ok` leaves it None."
        )
        assert "Rip to a new folder" in resolved.detail, (
            "the transcript must name the FULL label that was pressed, not the "
            "substring the script happened to type — an unattended run's "
            "transcript is the only record of which choice was taken"
        )
    finally:
        box.close()
        box.deleteLater()


def test_answer_dialog_ok_does_not_choose_a_button_on_this_dialog_shape(
    qapp, process_until
) -> None:
    """**Pins the Qt behaviour that made `ok` unsafe here, so we learn if it moves.**

    `accept()` on a QMessageBox built with `addButton` closes the dialog and
    leaves `clickedButton()` as **None**. A caller shaped like
    `_confirm_known_overwrite` — `if clicked is replace … if clicked is new …
    return None  # Cancel` — therefore falls through to CANCEL. So
    `answer-dialog ok` on this dialog would have cancelled the rip while the
    transcript said "accepted", and no assertion in this file would have
    noticed.

    This test does not assert a bug in our code; it asserts the Qt fact the
    `click=` form was added because of. If a future PySide6 makes `accept()`
    populate `clickedButton()`, this fails and the reasoning gets re-read
    rather than inherited.
    """
    win = _window()
    box, _replace, _new_folder, _cancel = _three_button_box(win, "Album already ripped")
    box.show()
    try:
        assert process_until(lambda: box.isVisible())
        _, runner = _run_one(win, "answer-dialog ok 5 Album already ripped")
        resolved = _drive_deadline(runner, process_until, timeout=6.0)
        assert resolved is not None, "the deadline never resolved"
        assert resolved.outcome is Outcome.PASS, resolved.detail
        assert "accepted" in resolved.detail, resolved.detail
        assert box.clickedButton() is None, (
            "PySide6 now reports a clicked button after accept() on an "
            "addButton-built QMessageBox. That is the premise `click=` was "
            "added on — re-read the reasoning in `_do_answer_dialog` before "
            "changing this test to match."
        )
    finally:
        box.close()
        box.deleteLater()


def test_answer_dialog_click_names_every_button_when_none_matches(
    qapp, process_until
) -> None:
    """A refusal has to carry the labels, or the author is left guessing.

    The one thing a script author needs at this moment is the text of the
    buttons that were actually there — that is the input to the fix. Also
    asserts nothing was clicked: a guard that reported FAIL and pressed
    something anyway would pass a record-only check.
    """
    win = _window()
    box, _replace, _new_folder, _cancel = _three_button_box(win, "Album already ripped")
    box.show()
    try:
        assert process_until(lambda: box.isVisible())
        _, runner = _run_one(
            win, "answer-dialog click=obliterate 1 Album already ripped"
        )
        resolved = _drive_deadline(runner, process_until, timeout=4.0)
        assert resolved is not None, "the deadline never resolved"
        assert resolved.outcome is Outcome.FAIL, resolved.detail
        assert "Replace it" in resolved.detail, resolved.detail
        assert "Rip to a new folder" in resolved.detail, resolved.detail
        assert box.clickedButton() is None, "a non-matching name pressed something"
        assert box.isVisible(), "the dialog was answered despite no match"
    finally:
        box.close()
        box.deleteLater()


def test_answer_dialog_click_refuses_an_ambiguous_substring(
    qapp, process_until
) -> None:
    """Two matches is a refusal, not a coin flip.

    Same call `uiscript/find_script.py` makes for two files matching one name,
    and for the same reason: guessing here answers a question the wrong way, and
    the transcript would say it answered it correctly. `rip` matches both
    "Rip to a new folder" and "Rip and keep both".
    """
    from PySide6.QtWidgets import QMessageBox

    win = _window()
    box = QMessageBox(win)
    box.setWindowTitle("Album already ripped")
    box.addButton("Rip to a new folder", QMessageBox.ButtonRole.AcceptRole)
    box.addButton("Rip and keep both", QMessageBox.ButtonRole.AcceptRole)
    box.setModal(True)
    box.show()
    try:
        assert process_until(lambda: box.isVisible())
        _, runner = _run_one(win, "answer-dialog click=rip 1 Album already ripped")
        resolved = _drive_deadline(runner, process_until, timeout=4.0)
        assert resolved is not None, "the deadline never resolved"
        assert resolved.outcome is Outcome.FAIL, resolved.detail
        assert "matches 2 buttons" in resolved.detail, resolved.detail
        assert box.clickedButton() is None, (
            "an ambiguous substring picked one anyway — the transcript would "
            "then record a confident answer to the wrong question"
        )
    finally:
        # Not `close()`: Qt REFUSES it here. A QMessageBox with no escape button
        # (two AcceptRole buttons and no Cancel) ignores its close event, so this
        # box was still on screen when the test ended, and only the cycle
        # collector's teardown pass took it down. `done()` hides it whatever
        # buttons it has. Caught by `conftest._no_test_leaves_a_dialog_behind`.
        box.done(0)
        box.deleteLater()


def test_answer_dialog_click_refuses_a_disabled_button(qapp, process_until) -> None:
    """The failure nobody thinks of, and the only silent one left.

    `QAbstractButton.click()` on a disabled button raises nothing and does
    nothing. Without this check the step records PASS, the dialog stays on
    screen, and the NEXT step's failure gets the blame.
    """
    from PySide6.QtWidgets import QMessageBox

    win = _window()
    box = QMessageBox(win)
    box.setWindowTitle("Album already ripped")
    disabled = box.addButton("Rip to a new folder", QMessageBox.ButtonRole.AcceptRole)
    disabled.setEnabled(False)
    box.addButton(QMessageBox.StandardButton.Cancel)
    box.setModal(True)
    box.show()
    try:
        assert process_until(lambda: box.isVisible())
        _, runner = _run_one(win, "answer-dialog click=new 1 Album already ripped")
        resolved = _drive_deadline(runner, process_until, timeout=4.0)
        assert resolved is not None, "the deadline never resolved"
        assert resolved.outcome is Outcome.FAIL, resolved.detail
        assert "DISABLED" in resolved.detail, resolved.detail
        assert box.clickedButton() is None
        assert box.isVisible(), "a disabled button still closed the dialog"
    finally:
        box.close()
        box.deleteLater()


def test_answer_dialog_click_says_so_when_the_dialog_has_no_buttons(
    qapp, process_until
) -> None:
    """A plain QDialog cannot be answered by name, and must say that."""
    from PySide6.QtWidgets import QDialog

    win = _window()
    dialog = QDialog(win)
    dialog.setWindowTitle("Album already ripped")
    dialog.setModal(True)
    dialog.show()
    try:
        assert process_until(lambda: dialog.isVisible())
        _, runner = _run_one(win, "answer-dialog click=new 1 Album already ripped")
        resolved = _drive_deadline(runner, process_until, timeout=4.0)
        assert resolved is not None, "the deadline never resolved"
        assert resolved.outcome is Outcome.FAIL, resolved.detail
        assert "no buttons at all" in resolved.detail, resolved.detail
        assert "'ok' or 'cancel'" in resolved.detail, (
            "the message must name the form that WOULD work here"
        )
    finally:
        dialog.close()
        dialog.deleteLater()


def test_answer_dialog_rejects_an_empty_click_substring() -> None:
    """`click=` with nothing after it would match every button."""
    win = _window()
    record, _ = _run_one(win, "answer-dialog click= 30 Album already ripped")
    assert record is not None
    assert record.outcome is Outcome.ERROR, record.detail
    assert "substring" in record.detail, record.detail


# --- The pure matcher, tested where the refusal branches are reachable ------


def test_button_matching_is_case_insensitive_and_refuses_ambiguity() -> None:
    from platterpus.uiscript.runner import _match_button_label

    labels = ["Replace it", "Rip to a new folder", "Cancel"]
    assert _match_button_label(labels, "NEW") == (1, "")
    assert _match_button_label(labels, "replace")[0] == 0

    index, why = _match_button_label(labels, "r")
    assert index is None, "a one-letter substring matching 3 labels picked one"
    assert "refuses to guess" in why, why

    index, why = _match_button_label(labels, "nope")
    assert index is None
    for label in labels:
        assert repr(label) in why, f"the refusal dropped {label!r}"

    index, why = _match_button_label([], "new")
    assert index is None
    assert "no buttons at all" in why, why


def test_one_sweep_finds_the_same_buttons_qmessagebox_reports_itself(qapp) -> None:
    """**Pins the measurement that deleted a special case.**

    `_dialog_buttons` used to branch on `isinstance(dialog, QMessageBox)` to use
    the box's own `buttons()`, on the stated grounds that a `findChildren` sweep
    would additionally pick up the internal "Show Details…" toggle. Measured on
    PySide6 6.9.1, that is false — `buttons()` reports the toggle too — so the
    branch distinguished nothing and was removed. The revert-proof had already
    said so by failing to fail.

    This test is what stops that from being a claim in a comment. A detailed-text
    box is used deliberately, because the toggle is the only button the two
    accessors could plausibly disagree about. Compared as SETS, since the two
    orders genuinely differ and order is not something we depend on.
    """
    from PySide6.QtWidgets import QAbstractButton, QMessageBox

    from platterpus.uiscript.runner import _dialog_buttons

    box = QMessageBox()
    box.setText("hi")
    box.setDetailedText("the gory details")
    box.addButton("Replace it", QMessageBox.ButtonRole.DestructiveRole)
    box.addButton(QMessageBox.StandardButton.Cancel)
    try:
        own = {b.text() for b in box.buttons()}
        swept = {b.text() for b in box.findChildren(QAbstractButton)}
        assert own == swept, (
            f"QMessageBox.buttons() and a findChildren sweep now DISAGREE — "
            f"buttons()={sorted(own)}, sweep={sorted(swept)}. Re-read the "
            f"docstring of `_dialog_buttons`: the special case was deleted "
            f"because these were measured equal."
        )
        assert len(swept) >= 3, (
            "fewer than three buttons means the fixture stopped building the "
            "shape this test is about, and the comparison above is vacuous"
        )
        assert {b.text() for b in _dialog_buttons(box)} == own, (
            "the production accessor no longer returns what the box reports"
        )
    finally:
        box.deleteLater()


def test_mnemonic_markers_are_stripped_but_a_literal_ampersand_survives() -> None:
    """`&Replace` reads as "Replace"; `Save && Close` reads as "Save & Close".

    The second half is why this is not a bare `.replace("&", "")`: that would
    render the label `Save  Close`, and a script written as `click=&` — or as
    `click=save & close` — would then match nothing while the button sat right
    there.
    """
    from platterpus.uiscript.runner import _plain_label

    assert _plain_label("&Replace it") == "Replace it"
    assert _plain_label("Rip to a &new folder") == "Rip to a new folder"
    assert _plain_label("Save && Close") == "Save & Close"
    assert _plain_label("Cancel") == "Cancel"


def test_wait_for_rip_advises_the_non_racy_verb() -> None:
    """The advice the app prints must not reintroduce the bug.

    Before 0.6.20 this message said to add `ok`, which races the very dialog it
    is complaining about. Guidance that is wrong is worse than none: it is
    followed.
    """
    from PySide6.QtWidgets import QDialog

    win = _window()
    dialog = QDialog(win)
    dialog.setWindowTitle("Album already ripped")
    dialog.setModal(True)
    dialog.show()
    try:
        record, _ = _run_one(win, "wait-for-rip 30")
        assert record is not None
        assert record.outcome is Outcome.FAIL, record.detail
        assert "answer-dialog" in record.detail, record.detail
        assert "NOT a bare `ok`" in record.detail, (
            "the message must say why the obvious fix is wrong, or it will be "
            "applied anyway"
        )
    finally:
        dialog.close()
        dialog.deleteLater()


# --- expect-status: implemented 2026-08-24, and it names its surface ---------


def test_expect_status_matches_the_rip_status_line_case_insensitively(qapp) -> None:
    """The verb the full-acceptance run needed and got an ERROR from.

    It sat in the table `implemented=False` with a written reason — there is no
    single "status line" to assert against, so any implementation would pick one
    surface and *silently* mean only that. The objection was about the silence:
    the fix is to pick the surface and say which, in the help text and in every
    message. It reads `RipProgress.current_status()`, which is also what the
    desktop notification reads, so the two cannot disagree.

    Case-insensitive substring, like `expect-dialog`: the real line carries a
    `HH:MM:SS ·` stamp and a sentence assembled from several sources, so an exact
    match is unusable and case is unpredictable from a script.
    """
    win = _window(
        rip_progress=_RipProgress(
            "Done — all 2 tracks ripped cleanly, no read errors. "
            "AccurateRip: all 2 verified."
        )
    )
    record, _ = _run_one(win, "expect-status all 2 tracks ripped cleanly")
    assert record.outcome is Outcome.PASS, record.detail
    # Case folded in BOTH directions, not just one.
    record, _ = _run_one(win, "expect-status ACCURATERIP: ALL 2 VERIFIED")
    assert record.outcome is Outcome.PASS, record.detail


def test_expect_status_failure_quotes_the_line_it_actually_read(qapp) -> None:
    """A status assertion that says only "no match" makes the reader re-run a
    two-hour rip to discover what it did say."""
    win = _window(rip_progress=_RipProgress("Rip cancelled by user."))
    record, _ = _run_one(win, "expect-status ripped cleanly")
    assert record.outcome is Outcome.FAIL
    assert "Rip cancelled by user." in record.detail, (
        f"the failure did not report the line it read: {record.detail!r}"
    )


def test_expect_status_says_so_when_no_status_has_been_set(qapp) -> None:
    """An empty line is a different fact from a wrong line, and reporting the
    empty string as the "actual" reads like a rendering bug."""
    win = _window(rip_progress=_RipProgress(""))
    record, _ = _run_one(win, "expect-status anything")
    assert record.outcome is Outcome.FAIL
    assert "empty" in record.detail and "no status has been set" in record.detail


def test_expect_status_errors_rather_than_passing_when_the_pane_is_missing(
    qapp,
) -> None:
    """A missing surface must never read as a satisfied assertion — the
    "can this check be satisfied by finding nothing?" question."""
    win = _window()
    del win._rip_progress
    record, _ = _run_one(win, "expect-status anything")
    assert record.outcome is Outcome.ERROR
    assert "status line" in record.detail


def test_the_preflight_names_an_unimplemented_verb_before_step_one_runs() -> None:
    """MEASURED: the full-acceptance run found this at step 179 of 288, 1h 49m in.

    The verb table was honest and the generated reference printed
    `NOT IMPLEMENTED`; the handler lookup simply happens at dispatch, so a batch
    learns about it when it gets there. `_preflight` already did exactly this job
    for `cyanrip` steps — one function wide — and the since-removed `uses_unsafe`'s docstring
    already states the principle: *"an unattended run that dies two-thirds
    through is worse than one that never started."*

    Uses a verb that is *currently* unimplemented rather than a hardcoded name,
    so the test keeps testing the mechanism as verbs land. It skips if the table
    ever has none left, and asserts the population is non-empty rather than
    passing vacuously on an empty sweep.
    """
    from platterpus.uiscript import verbs as verbs_mod
    from platterpus.uiscript.runner import _preflight

    unimplemented = [n for n, v in verbs_mod.VERBS.items() if not v.implemented]
    if not unimplemented:
        pytest.skip("every verb is implemented — the happy future")
    name = unimplemented[0]
    steps = parse(f"log fine\n{name} something")
    problems = _preflight(steps)
    assert problems, f"preflight said nothing about the unimplemented {name!r}"
    joined = "\n".join(problems)
    assert name in joined and "no handler" in joined, joined
    assert "L2" in joined, f"the notice must name the line: {joined}"
    # And it must not cry wolf over the implemented verb on line 1.
    assert len(problems) == 1, f"preflight flagged an implemented verb too: {problems}"


# --- abort-if-failed: preconditions stop, findings do not -------------------


def _run_to_end(runner: Any, script: str, process_until: Any) -> Any:
    """Drive a script to its natural end and return the emitted RunReport."""
    emitted: list[Any] = []
    runner.finished.connect(emitted.append)
    runner.start(parse(script), source=script)
    assert process_until(lambda: bool(emitted)), "the run never finished"
    return emitted[0]


def test_abort_if_failed_does_not_stop_a_clean_run(
    qapp, process_until, tmp_path, monkeypatch
) -> None:
    """The common case: nothing has failed, so the six-hour run proceeds.

    A precondition guard that stops a healthy run is worse than no guard — it
    would cost exactly the night it exists to protect.
    """
    monkeypatch.setattr(
        "platterpus.paths.LOG_PATH", tmp_path / "share" / "log.txt", raising=False
    )
    runner = ScriptRunner(_window())
    report = _run_to_end(
        runner, "log first\nabort-if-failed\nlog after the guard", process_until
    )
    sources = [s.source for s in report.steps]
    assert "log after the guard" in sources, (
        f"the guard stopped a run with no failures; steps were {sources}"
    )
    assert all(s.outcome is Outcome.PASS for s in report.steps), [
        (s.source, s.outcome) for s in report.steps
    ]


def test_abort_if_failed_stops_the_batch_once_something_has_failed(
    qapp, process_until, tmp_path, monkeypatch
) -> None:
    """The identity case, which is why the verb exists.

    `fullacceptance.txt` promised that its identity section *"stops you in the
    first four seconds"* on the wrong ripper build. It did not: nothing but
    `abort` stops a batch and the file never used it, so a six-hour unattended
    run would gather a night of evidence about the wrong binary and report it as
    a run. The cyanrip fork read that sentence and relayed it to the operator
    (round 14 lap 11 §J7), which is how a false promise in our own header became
    an instruction someone was about to follow.
    """
    monkeypatch.setattr(
        "platterpus.paths.LOG_PATH", tmp_path / "share" / "log.txt", raising=False
    )
    runner = ScriptRunner(_window())
    # `expect` on a setting that does not hold is a FAIL, which is the shape the
    # identity assertions produce on the wrong build.
    report = _run_to_end(
        runner,
        "expect output_format definitely-not-a-format\n"
        "abort-if-failed wrong ripper\n"
        "log the night that must not be spent",
        process_until,
    )
    # `stop()` RECORDS the unreached steps as skipped rather than dropping them,
    # so presence in the transcript is not the question — the OUTCOME is. Asserting
    # on presence passed for a run that executed every step, which is the check
    # being satisfied by the wrong thing.
    after = [
        s for s in report.steps if s.source == "log the night that must not be spent"
    ]
    assert after, "the trailing step vanished from the transcript entirely"
    assert after[0].outcome is Outcome.BLOCKED, (
        "the batch RAN past a failed precondition; the trailing step recorded "
        f"{after[0].outcome} rather than BLOCKED (prevented — round 18's token "
        "for a step that wanted to run and could not)"
    )
    guard = [s for s in report.steps if s.source.startswith("abort-if-failed")]
    assert guard, "the guard never executed"
    # It must name WHICH step failed — a stop with no subject sends the operator
    # back through a transcript to find out why their night ended.
    assert "L1" in guard[0].detail and "output_format" in guard[0].detail, (
        f"the guard stopped without naming the failure: {guard[0].detail!r}"
    )


def test_abort_if_failed_ignores_blocked_steps(qapp, tmp_path, monkeypatch) -> None:
    """BLOCKED is a setting being off — not evidence the rig is wrong.

    Counting it would let the unsafe-verb opt-in end a six-hour run, which is a
    completely different claim from "you are on the wrong build".

    Driven through the handler directly, and the reason is worth stating: BLOCKED
    is **unreachable from a script today** — both unsafe verbs are
    `implemented=False`, and dispatch looks up the handler before the unsafe gate
    (deliberately, so the refusal names the real problem). An end-to-end version
    of this test would therefore skip forever, which is a check satisfied by
    finding nothing. The branch exists in the handler, so it is asserted there.
    """
    from platterpus.uiscript.report import StepRecord

    monkeypatch.setattr(
        "platterpus.paths.LOG_PATH", tmp_path / "share" / "log.txt", raising=False
    )
    runner = ScriptRunner(_window())
    runner.start(parse("log seed"), source="log seed")
    stopped: list[str] = []
    monkeypatch.setattr(runner, "stop", lambda reason="": stopped.append(reason))

    runner._report.steps.append(
        # DECLINED: the operator chose not to enable the escape hatch.
        StepRecord(1, "call something", Outcome.SKIPPED, "the setting is off")
    )
    runner._do_abort_if_failed(parse("abort-if-failed")[0])

    assert not stopped, f"a BLOCKED step ended the batch: {stopped}"
    assert "no failures" in runner._report.steps[-1].detail

    # Non-triviality: the same handler MUST stop on a real failure, or the
    # assertion above is satisfied by a handler that never stops at all.
    runner._report.steps.append(
        StepRecord(2, "expect x y", Outcome.FAIL, "expected x, got y")
    )
    runner._do_abort_if_failed(parse("abort-if-failed")[0])
    assert stopped, "the handler did not stop on a genuine FAIL either"


def test_the_quit_helpers_predicate_has_a_real_subject(
    qapp, process_until, tmp_path, monkeypatch
) -> None:
    """The RELATION between the two sides of the bundle guard.

    `app._bundle_being_written()` asks the runner; the runner answers from
    `_bundle_thread`. Each side is testable alone and each passes alone — and the
    guard is worthless if the runner never populates what the predicate reads,
    because `bundle_in_progress()` returns False for a `None` thread. That is the
    "two surfaces, one relation" defect: a property no test of either side can
    express, so it needs its own.

    Proved by revert: dropping `self._bundle_thread = thread` broke NOTHING until
    this existed.

    Asserts the thread was *recorded*, not that it is still alive — a fast bundle
    may finish first, and asserting liveness would be a race the test loses on a
    quick machine.
    """
    monkeypatch.setattr(
        "platterpus.paths.LOG_PATH", tmp_path / "share" / "log.txt", raising=False
    )
    runner = ScriptRunner(_window())
    _run_to_end(runner, "log hello", process_until)

    assert runner._bundle_thread is not None, (
        "the run finished without recording its bundle thread, so the unattended "
        "quit helper's guard has no subject and can never fire"
    )
    # And the predicate the helper actually calls agrees about liveness.
    runner._bundle_thread.join(timeout=30)
    assert not runner.bundle_in_progress(), (
        "bundle_in_progress() still reports work after the thread joined — the "
        "helper would hold the process open until its budget expired"
    )


def test_the_bundle_thread_does_not_keep_the_runner_alive(
    qapp, process_until, tmp_path, monkeypatch
) -> None:
    """The runner must die on the GUI thread, never on the bundle thread (R104).

    CI's py3.14 leg hung once (2026-11-03, run 41557841640) with the
    `uiscript-bundle` thread on `threading.py:1028`, the `del self._target`
    that ends `Thread.run()`, and the GUI thread inside a `QLineEdit`
    constructor. The accused test made its runner as a temporary, so the
    thread's closure, which captured `self`, held the LAST reference: the del
    ran `~QObject` on the bundle thread while the GUI thread built a widget.

    Held here by behaviour, not by reading the closure: the archive is parked
    on an event, the test drops its runner, and the runner must be gone while
    the thread is still running. Before the fix it stayed alive, owned by the
    thread, until the thread let go of it.
    """
    import gc
    import weakref

    from platterpus import evidence_bundle

    monkeypatch.setattr(
        "platterpus.paths.LOG_PATH", tmp_path / "share" / "log.txt", raising=False
    )
    release = threading.Event()
    entered = threading.Event()
    real_build = evidence_bundle.build_bundle

    def _parked_build(**kwargs: Any) -> Any:
        entered.set()
        release.wait(30)
        return real_build(**kwargs)

    monkeypatch.setattr(evidence_bundle, "build_bundle", _parked_build)
    runner = ScriptRunner(_window())
    _run_to_end(runner, "log hello", process_until)
    thread = runner._bundle_thread
    assert thread is not None, "the run started no bundle, so nothing is tested"
    try:
        assert entered.wait(10), "the bundle thread never reached the archive"
        alive = weakref.ref(runner)
        del runner
        gc.collect()
        still_held = alive() is not None
        assert thread.is_alive(), "the precondition: the thread is still working"
    finally:
        release.set()
        thread.join(30)
    assert not still_held, (
        "the bundle thread's closure holds the ScriptRunner, so when every other "
        "reference is gone the thread drops the last one and ~QObject runs off "
        "the GUI thread (TASKS R104)"
    )


def test_a_contained_run_writes_into_its_folder_and_packs_no_bundle(
    qapp, process_until, tmp_path, monkeypatch
) -> None:
    """The acceptance session's one-folder rule, at the runner (2026-09-24).

    A contained run writes its transcript and report into the folder it was
    given, and starts no bundle of its own: the session builds the ONE bundle.
    Before this, every acceptance run also packed a second archive under the
    app's data directory, and both were logged as "SEND THIS ONE FILE".
    """
    monkeypatch.setattr(
        "platterpus.paths.LOG_PATH", tmp_path / "share" / "log.txt", raising=False
    )
    folder = tmp_path / "session" / "evidence" / "run"
    runner = ScriptRunner(_window())
    runner.contain_in(folder)
    _run_to_end(runner, "log hello", process_until)

    assert (folder / "transcript.txt").is_file()
    assert (folder / "report.json").is_file()
    assert runner._bundle_thread is None, "a contained run packed its own bundle"
    assert not (tmp_path / "share" / "uiscript").exists(), "it wrote elsewhere too"
    # Non-triviality: an UNcontained run on the same machine still does both,
    # or the assertions above describe a runner that never writes anything.
    other = ScriptRunner(_window())
    _run_to_end(other, "log hello", process_until)
    assert other._bundle_thread is not None
    assert (tmp_path / "share" / "uiscript").is_dir()
    other._bundle_thread.join(timeout=30)


# --- (run): an acceptance script must be re-runnable ------------------------


def test_the_run_placeholder_expands_to_a_filesystem_safe_stamp(
    qapp, tmp_path, monkeypatch
) -> None:
    """`(run)` makes each run's album folders unique, so re-runs do not collide.

    **The defect it removes.** Every album name was a fixed string plus
    `(ripper)`, so a second run against the same build produced the same folders
    and the app — correctly — raised "Album already ripped" over each one. On the
    2026-08-25 run that cost sixteen of seventeen failures and the whole of T1:
    the script answers that prompt at exactly one of its eight rips, so the other
    seven were refused behind an unanswered modal.

    `answer-dialog` after every rip is the obvious repair and is wrong — it FAILS
    when the dialog does not appear, so it breaks the first run on a clean
    library. Uniqueness removes the collision instead of answering it.

    The stamp must also be safe in a folder name: `started_at` is an ISO string
    carrying `:` and `+`, which the album sanitiser renders as `∶` (U+2236), so a
    raw expansion would name a folder `22∶57∶21+00∶00`.
    """
    monkeypatch.setattr(
        "platterpus.paths.LOG_PATH", tmp_path / "share" / "log.txt", raising=False
    )
    runner = ScriptRunner(_window())
    runner.start(parse("log seed"), source="log seed")

    expanded, err = runner._expand_ripper_placeholder("album (run) x")
    assert not err, err
    stamp = expanded.replace("album ", "").replace(" x", "")
    assert stamp and stamp.isalnum(), (
        f"the run stamp {stamp!r} is not alphanumeric, so it will be mangled by "
        "the album sanitiser into a folder name with U+2236 in it"
    )
    assert stamp == stamp.lower()

    # STABLE WITHIN A RUN. §H rips the same album name as §F on purpose, to raise
    # the overwrite prompt; if `(run)` drifted between the two, that deliberate
    # collision would stop happening and the prompt would never be exercised.
    again, _ = runner._expand_ripper_placeholder("album (run) x")
    assert again == expanded, "(run) is not stable within a single run"


def test_the_acceptance_script_still_collides_with_itself_on_purpose() -> None:
    """§F and §H must name the SAME album, or the overwrite prompt is never raised.

    Making names unique per run fixes cross-run collisions. It must not silently
    disable the one collision the script *wants*: §H exists to answer
    "Album already ripped" with `click=new`, and that prompt only appears because
    §F ripped the same name first. A `(run)` that differed between them would turn
    a deliberate test into a step that quietly passes by never firing.
    """
    script = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "platterpus"
        / "rig_scripts"
        / "fullacceptance.txt"
    )
    albums = [
        ln.strip()
        for ln in script.read_text(encoding="utf-8").splitlines()
        if ln.startswith("album ")
    ]
    assert len(albums) >= 8, f"only {len(albums)} album lines found: {albums}"
    duplicated = [a for a in albums if albums.count(a) > 1]
    assert duplicated, (
        "no album name is used twice, so nothing raises the overwrite prompt and "
        f"§H's `answer-dialog click=new` can never fire. Albums: {albums}"
    )
    # And every one must carry the stamp, or that section re-collides across runs.
    missing = [a for a in albums if "(run)" not in a]
    assert not missing, f"album lines without (run) will collide on a re-run: {missing}"


# --- expect-rip-complete: the assertion `expect-status Done` should have been --


def _log(**kw: Any) -> Any:
    """A parsed rip log, minimal but real — the product's own dataclass.

    Built from `platterpus.parsers.rip_log.RipLog` rather than a hand-rolled
    stub, deliberately: this handler's whole point is that it reads the ARTIFACT,
    so a fixture that invents its own shape would be testing the fixture. Every
    field has a default, so each test names only the field it is about.
    """
    from platterpus.parsers.rip_log import RipLog, TrackResult

    tracks = kw.pop("tracks", None)
    if tracks is None:
        tracks = tuple(
            TrackResult(number=n, secure_rerip_converged=True) for n in (1, 2)
        )
    kw.setdefault("rip_completed", True)
    kw.setdefault("rip_completed_tracks", len(tracks))
    kw.setdefault("rip_completed_total", len(tracks))
    return RipLog(tracks=tuple(tracks), **kw)


def test_expect_rip_complete_passes_a_rip_whose_tracks_did_NOT_converge(qapp) -> None:
    """**The 2026-09-03 regression, exactly.** Section N — ARCHIVAL, "the accuracy
    claim itself" — failed on a rip that wrote all 14 tracks with
    `Ripping errors: 0` and an intact completion footer, because three tracks on
    that disc will not converge and the status line says so instead of "Done".

    The disc's non-convergence is reproducible: tracks 3 and 5 failed in BOTH
    whole-disc rips four hours apart, and AccurateRip independently places
    exactly those on an offset-variant pressing at confidence 200. So this is not
    a flake to tolerate — it is an ordinary CD, which the acceptance script's own
    header promises to accept.

    The rip finished. The verb must say so. And it must still SAY which tracks
    did not converge, because a fact dropped silently reads as a fact absent.
    """
    from platterpus.parsers.rip_log import TrackResult

    tracks = [
        TrackResult(number=n, secure_rerip_converged=(n not in (3, 4, 5)))
        for n in range(1, 15)
    ]
    win = _window(last_rip_log=_log(tracks=tracks))
    record, _ = _run_one(win, "expect-rip-complete")
    assert record.outcome is Outcome.PASS, record.detail
    # The disc fact survives into the transcript rather than being swallowed.
    assert "3, 4, 5" in record.detail, (
        f"the non-convergent tracks were not reported: {record.detail!r}"
    )
    assert "did NOT converge" in record.detail


def test_expect_rip_complete_refuses_a_log_with_no_completion_footer(qapp) -> None:
    """Tri-state: `rip_completed is None` is NOT DETERMINED, and never a pass.

    An absence is a fact about the capture before it is a fact about the rip. A
    verb that read `None` as falsy-but-fine would pass a log the ripper never
    finished writing.
    """
    win = _window(last_rip_log=_log(rip_completed=None))
    record, _ = _run_one(win, "expect-rip-complete")
    assert record.outcome is Outcome.FAIL
    assert "NOT DETERMINED" in record.detail, record.detail


def test_expect_rip_complete_refuses_an_incomplete_rip_and_quotes_the_reason(
    qapp,
) -> None:
    """The ripper's own words, not a generic failure — CLAUDE.md's surfacing rule."""
    win = _window(
        last_rip_log=_log(
            rip_completed=False, rip_completed_reason="interrupted by user"
        )
    )
    record, _ = _run_one(win, "expect-rip-complete")
    assert record.outcome is Outcome.FAIL
    assert "interrupted by user" in record.detail, record.detail


def test_expect_rip_complete_has_a_floor_and_cannot_pass_on_an_empty_room(
    qapp,
) -> None:
    """Three ways to be satisfied by finding nothing, all closed.

    "Can this check be satisfied by finding nothing? Then give it a floor." A
    fresh window has no parsed log; a log can carry a completion footer and zero
    tracks; and its own tally can disagree with itself.
    """
    # 1. No rip parsed at all — the state a fresh window is in.
    record, _ = _run_one(_window(), "expect-rip-complete")
    assert record.outcome is Outcome.FAIL
    assert "no rip log has been parsed" in record.detail

    # 2. A completion footer over zero tracks is not a rip.
    record, _ = _run_one(
        _window(
            last_rip_log=_log(tracks=[], rip_completed_tracks=0, rip_completed_total=0)
        ),
        "expect-rip-complete",
    )
    assert record.outcome is Outcome.FAIL
    assert "no track blocks" in record.detail, record.detail

    # 3. The log disagreeing with ITSELF — it claims more completed tracks than
    #    it carries blocks for. Note what this is NOT: a partial rip. See
    #    `test_expect_rip_complete_passes_a_PARTIAL_rip` for why that distinction
    #    is the whole point.
    record, _ = _run_one(
        _window(last_rip_log=_log(rip_completed_tracks=11, rip_completed_total=14)),
        "expect-rip-complete",
    )
    assert record.outcome is Outcome.FAIL
    assert "disagrees with itself" in record.detail, record.detail


def test_expect_rip_complete_refuses_a_record_that_is_itself_damaged(qapp) -> None:
    """A rip that "finished" into a truncated or interrupted log is not a pass.

    These are the states the cancel-path work of 0.6.26 was about: a log the
    ripper signed while incomplete is the worst artifact, because it looks whole.
    """
    for field, needle in (
        ("log_truncated", "truncated"),
        ("last_track_incomplete", "last track"),
    ):
        win = _window(last_rip_log=_log(**{field: True}))
        record, _ = _run_one(win, "expect-rip-complete")
        assert record.outcome is Outcome.FAIL, f"{field} was accepted"
        assert needle in record.detail, (field, record.detail)

    win = _window(last_rip_log=_log(interrupted_at="00:04:11"))
    record, _ = _run_one(win, "expect-rip-complete")
    assert record.outcome is Outcome.FAIL
    assert "00:04:11" in record.detail, record.detail


def test_expect_rip_complete_distinguishes_not_measured_from_converged(qapp) -> None:
    """Two different facts, and rendering them the same is the defect this
    project keeps paying for. A rip with no secure re-read has measured nothing
    about convergence; that must not read as "every track converged"."""
    from platterpus.parsers.rip_log import TrackResult

    unmeasured = [TrackResult(number=n, secure_rerip_converged=None) for n in (1, 2)]
    record, _ = _run_one(
        _window(last_rip_log=_log(tracks=unmeasured)), "expect-rip-complete"
    )
    assert record.outcome is Outcome.PASS, record.detail
    assert "not measured" in record.detail, record.detail

    record, _ = _run_one(_window(last_rip_log=_log()), "expect-rip-complete")
    assert record.outcome is Outcome.PASS, record.detail
    assert "every measured track converged" in record.detail, record.detail


def _run_lines(window: Any, *lines: str) -> Any:
    """Execute several lines through ONE runner, returning every record.

    `_run_one` builds a fresh runner per call, which cannot exercise state the
    runner carries BETWEEN steps — and the freshness guard below is exactly that
    state. A test that used `_run_one` twice would pass with the guard deleted.
    """
    runner = ScriptRunner(window)
    runner._report.steps.clear()
    for line in lines:
        steps = parse(line)
        assert len(steps) == 1, f"{line!r} did not parse to one step"
        runner._execute(steps[0])
    return runner._report.steps, runner


def test_expect_rip_complete_passes_a_PARTIAL_rip(qapp) -> None:
    """**The regression this verb nearly shipped, caught before hardware.**

    cyanrip's completion footer counts against the DISC, not the selection.
    Measured, from all seven real rips in the 2026-09-03 bundle: a two-track
    selection off a fourteen-track disc writes

        Rip completed:  yes (2 of 14 tracks)

    The first version of this handler asserted ``completed == total``, which is
    true only for a whole-disc rip. It was added to five partial-rip sites — §H,
    §J, §K1, §K2, §K3 — every one of them ARCHIVAL, so it would have converted
    five passing sections into five failures: worse than the `expect-status Done`
    it replaced, and undetectable until six hours of drive time had been spent.

    The invariant that actually holds on all seven is that the footer's completed
    count equals the number of track blocks the log carries — the record agrees
    with itself. Disc-independent AND selection-independent, which is the only
    reason this verb is better than the label it replaced.
    """
    from platterpus.parsers.rip_log import TrackResult

    two_of_fourteen = _log(
        tracks=[TrackResult(number=n, secure_rerip_converged=True) for n in (1, 2)],
        rip_completed_tracks=2,
        rip_completed_total=14,
    )
    record, _ = _run_one(_window(last_rip_log=two_of_fourteen), "expect-rip-complete")
    assert record.outcome is Outcome.PASS, record.detail


def test_expect_rip_complete_refuses_to_grade_a_rip_that_never_started(qapp) -> None:
    """A green completion for the PREVIOUS section's rip is the worst outcome here.

    `window._last_rip_log` is SESSION-scoped: it holds the last parsed log until
    a new rip finishes and replaces it. `rip` has three refusal paths — no disc,
    Start disabled, a rip already running — and every one of them leaves that
    field untouched. So without a freshness key, a section whose rip never
    started would report the previous section's rip as its own, in a transcript
    claiming otherwise. Five independent reviewers found this in the first
    version of the verb.

    Keyed on OBJECT IDENTITY rather than a flag, because "has a rip finished
    since I asked for one" is a fact about a specific log and a bool would need
    resetting at a moment no call site owns.
    """
    from platterpus.parsers.rip_log import TrackResult

    previous = _log(
        tracks=[TrackResult(number=1, secure_rerip_converged=True)],
        rip_completed_tracks=1,
        rip_completed_total=14,
    )
    win = _window(last_rip_log=previous)
    # `rip` is refused here (the stub's controls report they cannot start), which
    # is precisely the case that used to slip through — the marker is taken and
    # the log never changes.
    win._rip_controls._startable = False
    records, _ = _run_lines(win, "rip", "expect-rip-complete")
    assert records[-1].outcome is Outcome.FAIL, records[-1].detail
    assert "no rip has finished since this section asked for one" in records[-1].detail

    # ...and it still passes when a rip genuinely DID replace the log.
    win2 = _window(last_rip_log=previous)
    win2._rip_controls._startable = True
    records2, runner = _run_lines(win2, "rip")
    assert records2[-1].outcome is Outcome.PASS, records2[-1].detail
    win2._last_rip_log = _log(
        tracks=[TrackResult(number=1, secure_rerip_converged=True)],
        rip_completed_tracks=1,
        rip_completed_total=14,
    )
    steps = parse("expect-rip-complete")
    runner._execute(steps[0])
    assert runner._report.steps[-1].outcome is Outcome.PASS, runner._report.steps[
        -1
    ].detail


def test_abort_if_failed_is_scoped_to_its_own_section(
    qapp, process_until, tmp_path, monkeypatch
) -> None:
    """**A UX failure must not end fourteen ARCHIVAL sections.**

    This verb scanned the whole transcript, which inverts the rule the entire
    acceptance run is graded by. `docs/testing.md`'s severity table exists to
    say a UX failure is recorded and **non-blocking** — and §D ("dialogs open
    and close; annoying when wrong, not a claim about a disc") is UX, sits
    *before* §E's guard, and contributes twenty steps. So one dialog-plumbing
    FAIL in §D aborted at §E and skipped every remaining archival section: six
    hours of drive time yielding no archival evidence, on the strength of a
    failure the release bar says to ignore.

    The scope now matches what both real call sites' own messages claim — L211
    *"the installed ripper is not the build the handshake record names"*, L341
    *"the disc was never identified"*. Each is about ITS OWN section's
    precondition.
    """
    monkeypatch.setattr(
        "platterpus.paths.LOG_PATH", tmp_path / "share" / "log.txt", raising=False
    )
    runner = ScriptRunner(_window())
    report = _run_to_end(
        runner,
        "log --- D. dialogs (UX) ---\n"
        "expect output_format definitely-not-a-format\n"
        "log --- E. disc: scan and identify ---\n"
        "abort-if-failed the disc was never identified\n"
        "log the archival sections that must still run",
        process_until,
    )
    trailing = [
        s
        for s in report.steps
        if s.source == "log the archival sections that must still run"
    ]
    assert trailing, "the trailing step vanished from the transcript"
    assert trailing[0].outcome is Outcome.PASS, (
        "a UX-section failure still ended the archival half of the run; the "
        f"trailing step recorded {trailing[0].outcome}"
    )
    guard = [s for s in report.steps if s.source.startswith("abort-if-failed")]
    assert guard, "the guard never executed"
    # The earlier failure is REPORTED, not dropped — an unmentioned elision reads
    # as an absence, and an operator must be able to see it was noticed.
    assert "earlier failure" in guard[0].detail, (
        f"the guard silently ignored the earlier failure: {guard[0].detail!r}"
    )
    assert "E. disc: scan and identify" in guard[0].detail, (
        f"the guard did not name the section it was scoped to: {guard[0].detail!r}"
    )


def test_abort_if_failed_still_stops_on_a_failure_in_its_OWN_section(
    qapp, process_until, tmp_path, monkeypatch
) -> None:
    """The scoping must not have turned the guard off.

    A narrowing is only safe if the case the guard exists for still fires — so
    this is the same script as the test above with the failure moved into the
    guard's own section. Without it, the scoping change would pass its sibling
    while disabling the verb entirely.
    """
    monkeypatch.setattr(
        "platterpus.paths.LOG_PATH", tmp_path / "share" / "log.txt", raising=False
    )
    runner = ScriptRunner(_window())
    report = _run_to_end(
        runner,
        "log --- D. dialogs (UX) ---\n"
        "log --- E. disc: scan and identify ---\n"
        "expect output_format definitely-not-a-format\n"
        "abort-if-failed the disc was never identified\n"
        "log the night that must not be spent",
        process_until,
    )
    trailing = [
        s for s in report.steps if s.source == "log the night that must not be spent"
    ]
    assert trailing and trailing[0].outcome is Outcome.BLOCKED, (
        "the guard no longer stops on a failure in its own section — the scoping "
        f"disabled it: {[(s.source, s.outcome) for s in report.steps]}"
    )


def test_a_stop_quotes_the_failed_steps_first_line_not_its_whole_text(
    qapp, process_until, tmp_path, monkeypatch
) -> None:
    """A run stopped by one step prints that step's text ONCE (TASKS, 0.6.63 quick run).

    The 22:13Z quick run on 0.6.63 stopped at section A, on a ripper that was
    not the reviewed build. `expect-ripper-under-test`'s failure is several
    lines long — the sentence, the one command that fixes it, and the banner it
    read — and `abort-if-failed` quoted ALL of it inside its own reason. So the
    transcript printed the whole text three times (the failed step, the guard
    under it, and ENDED EARLY), and the closing dialog printed it twice, the
    second copy as "Why it stopped" directly under the first.

    The real verb is driven, not a hand-made record, so the failure text is the
    one an operator actually gets. The stop names the step and its FIRST line,
    and points up at the rest, saying how many lines it left there.
    """
    from platterpus.uiscript.report import render

    monkeypatch.setattr(
        "platterpus.paths.LOG_PATH", tmp_path / "share" / "log.txt", raising=False
    )
    runner = ScriptRunner(_window())
    # The state a `cyanrip --version` step leaves: an upstream banner, which no
    # handshake record names, so the verb below fails as it did on the rig.
    runner._last_cyanrip_argv = ["cyanrip", "--version"]
    runner._last_cyanrip_output = "cyanrip 0.9.4 (upstream build, no fork tag)"
    report = _run_to_end(
        runner,
        "log --- A. identity: which ripper is installed ---\n"
        "expect-ripper-under-test\n"
        "abort-if-failed the installed ripper is not the build the record names\n"
        "log the night that must not be spent",
        process_until,
    )
    failed = [s for s in report.steps if s.source == "expect-ripper-under-test"]
    assert failed and failed[0].outcome is Outcome.FAIL, (
        f"the fixture did not fail the identity step: {report.steps}"
    )
    lines = [line for line in failed[0].detail.splitlines() if line.strip()]
    # Non-triviality: a one-line detail cannot show the duplication at all.
    assert len(lines) >= 3, f"the failure detail is not multi-line: {lines!r}"

    transcript = render(report)
    for line in lines[1:]:
        # Each line after the first belongs to the failed step and nowhere else.
        assert transcript.count(line.strip()) == 1, (
            f"{line.strip()!r} is printed {transcript.count(line.strip())} times — "
            f"the stop repeats the failed step's whole text:\n{transcript}"
        )
    reason = report.ended_reason
    assert "\n" not in reason, f"the stop reason is several lines long: {reason!r}"
    assert lines[0].strip() in reason and "L2" in reason, (
        f"the stop must name the step and quote its first line: {reason!r}"
    )
    # The elision is COUNTED and points at where the rest is (CLAUDE.md: a silent
    # truncation reads as completeness).
    more = len(failed[0].detail.strip().splitlines()) - 1
    assert f"{more} more line(s), printed in full with L2" in reason, (
        f"the stop dropped the rest of the detail without saying so: {reason!r}"
    )


def test_a_headline_is_the_whole_detail_when_there_is_only_one_line() -> None:
    """The cut marks an elision only when something was elided.

    A one-line detail quoted with "0 more line(s)" would be noise, and an empty
    one quoted as `''` would read as a step that said nothing on purpose.
    """
    from platterpus.uiscript.report import StepRecord

    one = StepRecord(4, "expect x y", Outcome.FAIL, "  expected x, got y  \n")
    assert one.headline() == "expected x, got y"
    empty = StepRecord(5, "expect x y", Outcome.FAIL, "")
    assert empty.headline() == "no detail was recorded"
    three = StepRecord(6, "s", Outcome.FAIL, "first\nsecond\n\nfourth")
    assert three.headline() == "first [3 more line(s), printed in full with L6]"


# --- The four checks that passed without testing anything (2026-09-05) --------
#
# All four were ARCHIVAL-section steps that could be satisfied by finding
# nothing. They would not have FAILED the acceptance run; they would have passed
# it, which is worse — a green transcript over an untested claim.


def _wf(**kw: Any) -> Any:
    """A well-formed CANCELLED record: footer present, signed, not truncated.

    Measured shape, from the 2026-09-03 bundle: cyanrip signs off a cancelled rip
    with ``rip_completed=True, 3 of 14``. That is why §I needs its own verb —
    `expect-rip-complete` PASSES on this log and says nothing about §I's claim.
    """
    kw.setdefault("log_checksum", "A" * 86)
    return _log(**kw)


def test_expect_log_well_formed_passes_the_real_cancelled_log(qapp) -> None:
    """The exact shape the 2026-09-03 cancel produced must pass."""
    from platterpus.parsers.rip_log import TrackResult

    tracks = tuple(TrackResult(number=n) for n in (1, 2, 3))
    log = _wf(
        tracks=tracks,
        rip_completed=True,
        rip_completed_tracks=3,
        rip_completed_total=14,
    )
    record, _ = _run_one(_window(last_rip_log=log), "expect-log-well-formed")
    assert record.outcome is Outcome.PASS, record.detail


def test_expect_log_well_formed_fails_when_the_footer_is_GONE(qapp) -> None:
    """**The defect section I is named for** — round 14 lap 10, a cancel that
    destroyed the completion footer. Tri-state: absent is NOT DETERMINED, and
    NOT DETERMINED is never a pass."""
    record, _ = _run_one(
        _window(last_rip_log=_wf(rip_completed=None)), "expect-log-well-formed"
    )
    assert record.outcome is Outcome.FAIL
    assert "NO completion footer" in record.detail


def test_expect_log_well_formed_fails_an_UNATTESTED_log(qapp) -> None:
    """cyanrip writes `Log FUN512:` from `atexit`, so a hard kill leaves the log
    unsigned. That is the failure mode this section exists to catch, and it is
    invisible to every other verb."""
    record, _ = _run_one(
        _window(last_rip_log=_wf(log_checksum="")), "expect-log-well-formed"
    )
    assert record.outcome is Outcome.FAIL
    assert "FUN512" in record.detail


def test_a_malformed_signature_is_a_DIFFERENT_finding_from_a_missing_one(
    qapp,
) -> None:
    """*"A wrong digest and a missing one send a reader in opposite directions."*
    Reporting the second as the first is the conflation the seam rules forbid."""
    record, _ = _run_one(
        _window(last_rip_log=_wf(log_checksum="tooshort")), "expect-log-well-formed"
    )
    assert record.outcome is Outcome.FAIL
    assert "malformed" in record.detail


def test_expect_log_well_formed_has_a_floor(qapp) -> None:
    """It cannot pass by finding nothing: no parsed log, and no tracks."""
    empty, _ = _run_one(_window(), "expect-log-well-formed")
    assert empty.outcome is Outcome.FAIL
    trackless, _ = _run_one(
        _window(last_rip_log=_wf(tracks=())), "expect-log-well-formed"
    )
    assert trackless.outcome is Outcome.FAIL


def test_expect_log_well_formed_does_not_grade_whether_the_rip_FINISHED(
    qapp,
) -> None:
    """A log saying the rip did NOT complete is still a well-formed record.

    The two propositions are separate on purpose: asserting completion here would
    make the verb unusable in the cancel section it was written for.
    """
    record, _ = _run_one(
        _window(last_rip_log=_wf(rip_completed=False)), "expect-log-well-formed"
    )
    assert record.outcome is Outcome.PASS, record.detail
    assert "did not complete" in record.detail


def _scoped(n: int, total: int = 3) -> Any:
    from platterpus.parsers.rip_log import TrackResult

    return _log(
        tracks=tuple(
            TrackResult(number=i, paranoia_scope="track" if i <= n else "")
            for i in range(1, total + 1)
        )
    )


def test_expect_secure_rerip_fails_when_minus_Z_DID_NOTHING(qapp) -> None:
    """**Section N's stated criterion, graded at last.** The script says T1
    passes when rig-check reports *"secure re-read genuinely exercised: YES"* —
    and that row is INFO, so a rip where `-Z` did nothing passed the section
    whose whole subject is that `-Z` worked."""
    record, _ = _run_one(_window(last_rip_log=_scoped(0)), "expect-secure-rerip")
    assert record.outcome is Outcome.FAIL
    assert "did NOT run" in record.detail


def test_expect_secure_rerip_passes_when_it_ran(qapp) -> None:
    record, _ = _run_one(_window(last_rip_log=_scoped(2)), "expect-secure-rerip")
    assert record.outcome is Outcome.PASS
    assert "2 of 3" in record.detail


def test_expect_secure_rerip_does_not_grade_CONVERGENCE(qapp) -> None:
    """Whether re-reads AGREED is a property of the disc; whether the re-read RAN
    is a property of the rip. Grading the first would fail the run on an ordinary
    scratched CD — the mistake this very section paid for with
    `expect-status Done`."""
    from platterpus.parsers.rip_log import TrackResult

    log = _log(
        tracks=(
            TrackResult(number=1, paranoia_scope="t", secure_rerip_converged=False),
        )
    )
    record, _ = _run_one(_window(last_rip_log=log), "expect-secure-rerip")
    assert record.outcome is Outcome.PASS, record.detail
    assert "not converge" in record.detail  # reported, not graded


def test_expect_secure_rerip_shares_ONE_predicate_with_rig_check(qapp) -> None:
    """One predicate, two callers. If these ever diverge, the acceptance script
    and the manifest would answer the same question differently with both suites
    green — which is the defect this arrangement exists to prevent."""
    from platterpus.parsers.rip_log import secure_rerip_tracks_scoped

    log = _scoped(2, total=5)
    assert secure_rerip_tracks_scoped(log) == 2
    record, _ = _run_one(_window(last_rip_log=log), "expect-secure-rerip")
    assert "2 of 5" in record.detail


_MBID = "c9e0d7b4-1a2b-4c3d-8e9f-0a1b2c3d4e5f"


def test_expect_identified_fails_on_PLACEHOLDER_rows(qapp) -> None:
    """**Section E's gate could be satisfied by a disc nobody identified.**
    `set_placeholder_tracks` fills the table for exactly the unidentified disc,
    so `expect-tracks 2+` passed and every later rip would have been evidence
    about a release nobody chose."""
    win = _window()
    win._current_release_id = ""
    record, _ = _run_one(win, "expect-identified")
    assert record.outcome is Outcome.FAIL
    assert "NOT identified" in record.detail


def test_expect_identified_passes_on_a_real_release(qapp) -> None:
    win = _window()
    win._current_release_id = _MBID
    record, _ = _run_one(win, "expect-identified")
    assert record.outcome is Outcome.PASS, record.detail


def test_a_malformed_mbid_is_its_own_finding(qapp) -> None:
    """Format-validated at the boundary, per CLAUDE.md — and a malformed id and
    an absent one are different findings pointing at different subsystems."""
    win = _window()
    win._current_release_id = "not-a-uuid"
    record, _ = _run_one(win, "expect-identified")
    assert record.outcome is Outcome.FAIL
    assert "not a well-formed MBID" in record.detail


def test_expect_identified_refuses_a_release_with_no_rows(qapp) -> None:
    """It cannot pass by finding nothing, from either direction."""

    class _Empty:
        def tracks(self):
            return []

    win = _window(track_table=_Empty())
    win._current_release_id = _MBID
    record, _ = _run_one(win, "expect-identified")
    assert record.outcome is Outcome.FAIL


def test_snapshot_FAILS_when_it_captured_nothing(qapp) -> None:
    """**22 unfailable PASSes.** A snapshot that captured nothing read exactly
    like one that captured everything — the worst shape an evidence step can
    take, and precisely *"can this check be satisfied by finding nothing?"*."""
    win = _window()  # no _disc_info_panel, so `_panel_fields` returns {}
    record, _ = _run_one(win, "snapshot nothinghere")
    assert record.outcome is Outcome.FAIL
    assert "NO PANEL FIELDS CAPTURED" in record.detail


def test_snapshot_still_passes_when_it_captured_the_panel(qapp) -> None:
    """The floor must not break the ordinary case."""

    class _Label:
        def __init__(self, text: str) -> None:
            self._t = text

        def text(self) -> str:
            return self._t

    class _Panel:
        _drive_value = _Label("/dev/sr0")
        _mb_match_value = _Label("exact")
        _accuraterip_value = _Label("2 of 2")
        _offset_value = _Label("+6")
        _cache_value = _Label("defeated")

    win = _window()
    win._disc_info_panel = _Panel()
    record, _ = _run_one(win, "snapshot real")
    assert record.outcome is Outcome.PASS
    assert "/dev/sr0" in record.detail


# --- expect-derived-output -------------------------------------------------
#
# The verb written because sections K1 and K2 could not fail. Both are graded
# ARCHIVAL, and between them they asserted the setting round-trip,
# `expect-rip-complete` and `rig-check` — none of which can see a derived file,
# because cyanrip is always invoked `-o flac` and the transcode happens after it
# in us. On the 2026-09-15 acceptance run both passed and no `.mp3` and no `.wv`
# was written at all.


def _window_after_a_rip_into(log_file: Path) -> Any:
    """A window whose state says a rip finished, writing `log_file`.

    `expect-derived-output` goes through `ScriptRunner._rip_log_from_disk`, so it
    inherits that reader's freshness and existence guards — which is the point:
    without them a `rip` that was REFUSED leaves `_last_rip_log_file` pointing at
    a PREVIOUS section's album, and a verb that counts files in a folder would
    count the wrong folder. The stand-in therefore has to satisfy the same
    precondition the product does, rather than the verb reaching past it.
    """
    from platterpus.parsers.rip_log import RipLog

    return _window(last_rip_log=RipLog(), last_rip_log_file=log_file)


def _album_with(
    tmp_path: Path,
    masters: int,
    derived_ext: str,
    derived: int,
    derived_gate: str | None = "ran — passed",
) -> Path:
    """An album folder with FLAC masters, derived files and a settled report.

    The report is part of the stand-in because the verb reads it: since run C
    (2026-10-22) a set of derived files whose verification did not run is a
    FAIL, so the verb waits for the report's derived gate. ``derived_gate`` None
    writes no report at all.
    """
    album = tmp_path / "The Police" / "derived mp3 test"
    album.mkdir(parents=True)
    if derived_gate is not None:
        report = {
            "outcome": {"status": "success"},
            "verification": {"gates": {"derived": derived_gate}},
            "issues": [],
        }
        (album / "derived mp3 test.platterpus.json").write_text(
            json.dumps(report), encoding="utf-8"
        )
    for n in range(1, masters + 1):
        (album / f"{n:02d} - Track.flac").write_text("master", encoding="utf-8")
    for n in range(1, derived + 1):
        (album / f"{n:02d} - Track.{derived_ext}").write_text(
            "derived", encoding="utf-8"
        )
    log_file = album / "derived mp3 test.log"
    log_file.write_text("log", encoding="utf-8")
    return log_file


# The failure-path tests below pass a 0.2 s timeout. The verdict comes from the
# files already on disk, so the wait adds nothing to what they prove, and at 1 s
# eight of them spent 8 s of every suite run waiting for a result they had
# already been handed (2026-09-26). Tests of the WAIT itself keep their long one.
def _step_outcome(runner: Any, qapp: Any, process_until: Any, source: str) -> Any:
    emitted: list[Any] = []
    runner.finished.connect(emitted.append)
    runner.start(parse(source), source=source)
    assert process_until(lambda: bool(emitted)), "the run never finished"
    return emitted[0].steps[-1]


def test_expect_derived_output_passes_when_every_master_has_its_derived_file(
    qapp, process_until, tmp_path
) -> None:
    win = _window_after_a_rip_into(
        _album_with(tmp_path, masters=2, derived_ext="mp3", derived=2)
    )
    step = _step_outcome(
        ScriptRunner(win), qapp, process_until, "expect-derived-output mp3 5"
    )
    assert step.outcome is Outcome.PASS, step.detail
    assert "2 .mp3 file(s)" in step.detail


def test_expect_derived_output_fails_when_the_transcode_never_ran(
    qapp, process_until, tmp_path
) -> None:
    """THE 2026-09-15 SHAPE, exactly: FLAC masters present, zero derived files,
    and a ripper log that is complete and correct because cyanrip did its job."""
    win = _window_after_a_rip_into(
        _album_with(tmp_path, masters=2, derived_ext="mp3", derived=0)
    )
    step = _step_outcome(
        ScriptRunner(win), qapp, process_until, "expect-derived-output mp3 0.2"
    )
    assert step.outcome is Outcome.FAIL, step.detail
    assert "-o flac" in step.detail, "the detail must explain why the rip log agrees"


def test_expect_derived_output_fails_on_a_short_count_not_only_on_zero(
    qapp, process_until, tmp_path
) -> None:
    """ "At least one" would pass a transcode that wrote one file of fourteen."""
    win = _window_after_a_rip_into(
        _album_with(tmp_path, masters=3, derived_ext="wv", derived=1)
    )
    step = _step_outcome(
        ScriptRunner(win), qapp, process_until, "expect-derived-output wavpack 0.2"
    )
    assert step.outcome is Outcome.FAIL, step.detail


def test_expect_derived_output_refuses_flac_rather_than_passing_on_it(
    qapp, process_until, tmp_path
) -> None:
    """FLAC is the master and is derived from nothing, so the claim is empty —
    and an empty claim that PASSES is how a section comes to assert nothing."""
    win = _window_after_a_rip_into(
        _album_with(tmp_path, masters=2, derived_ext="mp3", derived=2)
    )
    step = _step_outcome(
        ScriptRunner(win), qapp, process_until, "expect-derived-output flac"
    )
    assert step.outcome is Outcome.ERROR, step.detail


def test_expect_derived_output_fails_rather_than_passing_over_an_empty_room(
    qapp, process_until, tmp_path
) -> None:
    win = _window(last_rip_log=None)
    win._last_rip_log_file = None
    step = _step_outcome(
        ScriptRunner(win), qapp, process_until, "expect-derived-output mp3 0.2"
    )
    assert step.outcome is Outcome.FAIL, step.detail


def test_expect_derived_output_waits_for_a_transcode_that_is_still_running(
    qapp, process_until, tmp_path
) -> None:
    """The transcode runs after `wait-for-rip` returns, so a step that looked once
    would be asserting the work was REQUESTED. Same class as the `pick-release`
    step that outran its own worker by 124 ms."""
    log_file = _album_with(tmp_path, masters=2, derived_ext="mp3", derived=0)
    win = _window_after_a_rip_into(log_file)
    album = log_file.parent

    emitted: list[Any] = []
    runner = ScriptRunner(win)
    runner.finished.connect(emitted.append)
    source = "expect-derived-output mp3 30"
    runner.start(parse(source), source=source)

    # Still nothing on disk: the step must not have resolved yet.
    assert not emitted, "the step resolved before the transcode could have finished"

    for n in range(1, 3):
        (album / f"{n:02d} - Track.mp3").write_text("derived", encoding="utf-8")
    assert process_until(lambda: bool(emitted)), "the wait never resolved"
    assert emitted[0].steps[-1].outcome is Outcome.PASS


def test_expect_derived_output_fails_when_the_derived_verification_did_not_run(
    qapp, process_until, tmp_path
) -> None:
    """Run C, 2026-10-22: every .mp3 was there a minute after the rip, so the
    verb passed, while the verify had given up at 60 s and recorded "not run —
    no mp3 files found to verify". Files whose verification did not run are not
    a verified derived output."""
    win = _window_after_a_rip_into(
        _album_with(
            tmp_path,
            masters=2,
            derived_ext="mp3",
            derived=2,
            derived_gate="not run — no mp3 files found to verify",
        )
    )
    step = _step_outcome(
        ScriptRunner(win), qapp, process_until, "expect-derived-output mp3 5"
    )
    assert step.outcome is Outcome.FAIL, step.detail
    assert "did not run" in step.detail
    assert "no mp3 files found to verify" in step.detail


def test_expect_derived_output_does_not_pass_files_with_no_settled_report(
    qapp, process_until, tmp_path
) -> None:
    """Files with no report to say they were verified: not determined, a FAIL."""
    win = _window_after_a_rip_into(
        _album_with(
            tmp_path, masters=2, derived_ext="mp3", derived=2, derived_gate=None
        )
    )
    step = _step_outcome(
        ScriptRunner(win), qapp, process_until, "expect-derived-output mp3 0.2"
    )
    assert step.outcome is Outcome.FAIL, step.detail
    assert "never settled" in step.detail


def test_expect_derived_output_will_not_grade_a_previous_sections_album(
    qapp, process_until, tmp_path
) -> None:
    """The guard `tests/test_uiscript_log_from_disk.py` bought us.

    The first version of this verb walked straight to
    `_last_rip_log_file.parent`, skipping `_rip_log_from_disk`'s freshness check.
    A `rip` can be REFUSED — no disc, Start disabled, a rip already running — and
    leave that attribute pointing at the album a PREVIOUS section wrote. A verb
    whose whole job is counting files in a folder would then count the wrong
    folder, and if that album happened to be a complete MP3 rip it would PASS,
    which is worse than failing.
    """
    from platterpus.parsers.rip_log import RipLog

    previous = RipLog()
    # A complete, correct previous album: if the folder were graded, it passes.
    win = _window(
        last_rip_log=previous,
        last_rip_log_file=_album_with(
            tmp_path, masters=2, derived_ext="mp3", derived=2
        ),
    )
    runner = ScriptRunner(win)
    # `rip` snapshots the log that was current when this section asked — the same
    # object, because no rip has finished since.
    runner._rip_log_when_requested = previous

    emitted: list[Any] = []
    runner.finished.connect(emitted.append)
    source = "expect-derived-output mp3 0.2"
    runner.start(parse(source), source=source)
    assert process_until(lambda: bool(emitted)), "the run never finished"
    step = emitted[0].steps[-1]

    assert step.outcome is Outcome.FAIL, step.detail
    assert "no rip has finished since this section asked for one" in step.detail


# --- expect-verification ----------------------------------------------------
#
# The verb written because section F could not fail over its own title. F is
# graded ARCHIVAL, is called "every post-rip check on", switches CTDB and FLAC
# integrity ON and then asserts the SETTINGS round-tripped. On the 2026-09-22
# acceptance run both checks were dropped unfinished — section G is a 0.7s
# rig-check and then H starts a rip — and the report said so in the words
# "an absent result is not a passed one" while the run reported 247 of 247.


def _album_with_report(tmp_path: Path, report: dict, name: str = "verif test") -> Path:
    """An album folder holding one rip report, returning its log path.

    The report is written as the product writes it — `<album>.platterpus.json`
    beside the log — because the verb globs for it rather than being handed a
    path, and a fixture that handed it one would not exercise the glob.
    """
    album = tmp_path / "The Police" / name
    album.mkdir(parents=True)
    (album / f"{name}.platterpus.json").write_text(json.dumps(report), encoding="utf-8")
    log_file = album / f"{name}.log"
    log_file.write_text("log", encoding="utf-8")
    return log_file


def _report(gates: dict, issues: list[dict], status: str = "success") -> dict:
    """A settled report's verification shape. `outcome.status` is here because
    every real report carries one (`rip_report.build_outcome`), and the verb
    now asks it whether the record is final (`artifact_grading.settle_state`)."""
    return {
        "outcome": {"status": status},
        "verification": {"gates": gates},
        "issues": issues,
    }


def test_expect_verification_does_not_pass_an_in_progress_report(
    qapp, process_until, tmp_path
) -> None:
    """The report is written INCREMENTALLY during a rip, with `outcome.status`
    `"in_progress"` (`rip_worker`). Its gates can already read "ran" from the
    settings, so the verb used to accept it as final; it now waits for the
    finished record and times out on one that never finishes."""
    win = _window_after_a_rip_into(
        _album_with_report(
            tmp_path,
            _report(
                {"ctdb": "ran", "flac_integrity": "ran"},
                issues=[],
                status="in_progress",
            ),
        )
    )
    step = _step_outcome(
        ScriptRunner(win), qapp, process_until, "expect-verification 0.2"
    )
    assert step.outcome is Outcome.FAIL, step.detail
    assert "did not all leave a result" in step.detail


def test_expect_verification_passes_when_every_started_check_left_a_result(
    qapp, process_until, tmp_path
) -> None:
    """Section N's shape on 2026-09-22: gates ran, results present, no issues."""
    win = _window_after_a_rip_into(
        _album_with_report(
            tmp_path,
            _report({"ctdb": "ran", "flac_integrity": "ran"}, issues=[]),
        )
    )
    step = _step_outcome(
        ScriptRunner(win), qapp, process_until, "expect-verification 5"
    )
    assert step.outcome is Outcome.PASS, step.detail
    assert "left a result" in step.detail


def test_expect_verification_fails_when_a_later_rip_superseded_the_checks(
    qapp, process_until, tmp_path
) -> None:
    """Section F's shape on 2026-09-22 — the state the run graded as a pass.

    This is the regression: the report carries the diagnosis, and until this
    verb existed nothing in the script read it.
    """
    win = _window_after_a_rip_into(
        _album_with_report(
            tmp_path,
            _report(
                {"ctdb": "superseded — a newer rip started before this finished"},
                issues=[
                    {
                        "severity": "warning",
                        "code": "verification_superseded",
                        "message": "the CTDB check was started for this rip and "
                        "dropped unfinished because a newer rip began",
                    }
                ],
            ),
        )
    )
    step = _step_outcome(
        ScriptRunner(win), qapp, process_until, "expect-verification 0.2"
    )
    assert step.outcome is Outcome.FAIL, step.detail
    assert "verification_superseded" in step.detail


def test_expect_verification_fails_when_the_derived_verification_did_not_run(
    qapp, process_until, tmp_path
) -> None:
    """Run C, 2026-10-22: the derived gate read "not run — no mp3 files found to
    verify" beside a passed FLAC check, and the verb passed because SOME gate
    had run. A derived format that was asked for and not verified is a FAIL."""
    win = _window_after_a_rip_into(
        _album_with_report(
            tmp_path,
            _report(
                {
                    "ctdb": "not run — CTDB verifies whole discs, and this rip is "
                    "not the whole disc",
                    "flac_integrity": "ran — passed",
                    "derived": "not run — no mp3 files found to verify",
                },
                issues=[],
            ),
        )
    )
    step = _step_outcome(
        ScriptRunner(win), qapp, process_until, "expect-verification 5"
    )
    assert step.outcome is Outcome.FAIL, step.detail
    assert "derived-file verification did not run" in step.detail


def test_expect_verification_still_passes_a_rip_whose_derived_check_ran(
    qapp, process_until, tmp_path
) -> None:
    """The narrowing written down: a partial rip's CTDB "not run" is not this
    verb's FAIL (it is an accurate account of a check that cannot apply), and a
    derived check that ran passes."""
    win = _window_after_a_rip_into(
        _album_with_report(
            tmp_path,
            _report(
                {
                    "ctdb": "not run — CTDB verifies whole discs, and this rip is "
                    "not the whole disc",
                    "flac_integrity": "ran — passed",
                    "derived": "ran — passed",
                },
                issues=[],
            ),
        )
    )
    step = _step_outcome(
        ScriptRunner(win), qapp, process_until, "expect-verification 5"
    )
    assert step.outcome is Outcome.PASS, step.detail


@pytest.mark.parametrize(
    ("gate", "block", "named"),
    [
        # A FLAC master failing `flac --test`.
        (
            "flac_integrity",
            {"ran": True, "ok": False, "failures": ["/rips/a/01 - One.flac"]},
            "01 - One.flac",
        ),
        # A derived WavPack that is not bit-identical to its master.
        (
            "derived",
            {"ran": True, "ok": False, "mismatches": ["/rips/a/02 - Two.wv"]},
            "02 - Two.wv",
        ),
    ],
)
def test_expect_verification_fails_a_check_that_ran_and_failed(
    qapp, process_until, tmp_path, gate: str, block: dict, named: str
) -> None:
    """Review C1 of the 2026-11-03 Full run: the floor needed only SOME gate to
    have run, and `gate_claims_ran` counts "ran — failed" as ran, so a check
    that ran and FAILED passed sections F, H, J, K and N. Every gate is held."""
    gates = {"ctdb": "ran", "flac_integrity": "ran — passed", "derived": "flac-only"}
    gates[gate] = "ran — failed"
    report = _report(gates, issues=[])
    report["verification"][gate] = block
    win = _window_after_a_rip_into(_album_with_report(tmp_path, report))
    step = _step_outcome(
        ScriptRunner(win), qapp, process_until, "expect-verification 5"
    )
    assert step.outcome is Outcome.FAIL, step.detail
    assert "FAILED" in step.detail and gate in step.detail and named in step.detail


def test_expect_derived_output_fails_when_the_derived_verification_failed(
    qapp, process_until, tmp_path
) -> None:
    """C1's other half: every .mp3 is there and its verification RAN and FAILED."""
    win = _window_after_a_rip_into(
        _album_with(
            tmp_path,
            masters=2,
            derived_ext="mp3",
            derived=2,
            derived_gate="ran — failed",
        )
    )
    step = _step_outcome(
        ScriptRunner(win), qapp, process_until, "expect-derived-output mp3 5"
    )
    assert step.outcome is Outcome.FAIL, step.detail
    assert "ran and FAILED" in step.detail


def test_expect_verification_fails_on_a_gate_claiming_to_have_run_over_nothing(
    qapp, process_until, tmp_path
) -> None:
    """The cancelled rip's shape on 2026-09-22: gates "ran", results null.

    A different defect from supersession — the gate is computed from the
    settings and the work never landed — and the report files it under its own
    code, so the verb must reject both rather than only the one it was named for.
    """
    win = _window_after_a_rip_into(
        _album_with_report(
            tmp_path,
            _report(
                {"ctdb": "ran", "flac_integrity": "ran"},
                issues=[
                    {
                        "severity": "warning",
                        "code": "verification_result_missing",
                        "message": "the CTDB check is recorded as having run but "
                        "this report carries no result for it",
                    }
                ],
            ),
        )
    )
    step = _step_outcome(
        ScriptRunner(win), qapp, process_until, "expect-verification 0.2"
    )
    assert step.outcome is Outcome.FAIL, step.detail


def test_expect_verification_fails_at_once_over_a_rip_that_did_not_finish(
    qapp, process_until, tmp_path
) -> None:
    """Section F's shape on 2026-09-24: the rip was killed, so nothing could land.

    The post-rip chain only starts after a successful rip. The step polled for
    its full 600 s anyway and then blamed "still running, or superseded" —
    neither was true. It must FAIL (the checks are untested by this run), and it
    must do so on the first poll: the timeout here is 30 s and the assertion is
    that the step ended in a small fraction of it.
    """
    report = _report(
        {"ctdb": "ran", "flac_integrity": "ran"},
        issues=[{"severity": "error", "code": "rip_failed", "message": "x"}],
    )
    report["outcome"] = {"status": "failed", "ripper_exit_code": 137}
    win = _window_after_a_rip_into(_album_with_report(tmp_path, report))
    step = _step_outcome(
        ScriptRunner(win), qapp, process_until, "expect-verification 30"
    )
    assert step.outcome is Outcome.FAIL, step.detail
    assert "did not finish" in step.detail and "137" in step.detail, step.detail
    assert "UNTESTED" in step.detail, step.detail
    assert step.elapsed_s < 10, (
        f"the step waited {step.elapsed_s:.1f}s for checks that cannot run on a "
        "failed rip"
    )


def test_expect_verification_says_which_pass_each_exit_came_from(
    qapp, process_until, tmp_path
) -> None:
    """Schema v31 (ruling C1): a failed album pass can be followed by a securing
    pass, so the FAIL names each pass's exit in `rip_pass_exit`'s one phrasing."""
    report = _report(
        {"ctdb": "ran", "flac_integrity": "ran"},
        issues=[{"severity": "error", "code": "rip_failed", "message": "x"}],
    )
    report["outcome"] = {
        "status": "failed",
        "ripper_exit_code": 1,
        "securing_pass_started": True,
        "securing_pass_exit_code": 0,
    }
    win = _window_after_a_rip_into(_album_with_report(tmp_path, report))
    step = _step_outcome(
        ScriptRunner(win), qapp, process_until, "expect-verification 30"
    )
    assert step.outcome is Outcome.FAIL, step.detail
    assert "album pass exit 1; securing pass exit 0" in step.detail, step.detail


def test_expect_verification_cannot_pass_over_a_rip_that_checked_nothing(
    qapp, process_until, tmp_path
) -> None:
    """The floor. No gate ran, so "nothing was dropped" is a claim about nothing.

    Without this, a section that turned every post-rip check OFF would satisfy
    the verb — which is the "can this check be satisfied by finding nothing?"
    question asked of a check that was itself written to answer it.
    """
    win = _window_after_a_rip_into(
        _album_with_report(
            tmp_path,
            _report({"ctdb": "disabled", "derived": "flac-only"}, issues=[]),
        )
    )
    step = _step_outcome(
        ScriptRunner(win), qapp, process_until, "expect-verification 0.2"
    )
    assert step.outcome is Outcome.FAIL, step.detail


#: Through its fixture (HR-2 moved the folder off `main`): a slim extract without
#: `debug.lines`, which `expect-verification` does not read.
_ROUND31 = evidence_dir("docs/handshake/artifactsround31")


@pytest.mark.parametrize("keep_retired_keys", [True, False])
def test_expect_verification_reads_a_report_with_or_without_the_recompress_keys(
    qapp, process_until, tmp_path, keep_retired_keys: bool
) -> None:
    """Schema v33 removed the re-compress keys with the inert setting (2026-10-07).

    A REAL report from the 2026-10-07 Full run (schema 32) carries them; the same
    report with them deleted is what v33 writes. The verb reads the gates it
    finds, so it must PASS both. Read from the committed artifact rather than a
    hand-built gates dict, because a fixture would only hold the shape we believe
    a report has.
    """
    report = json.loads(
        (_ROUND31 / "round31fullwholediscreport.json").read_text(encoding="utf-8")
    )
    gates = report["verification"]["gates"]
    # Floor: the committed report is the old shape, and a gate in it really ran,
    # or the PASS below could be the verb's no-gate-ran refusal being missed.
    assert gates["recompress"] == "disabled"
    assert any(state == "ran" for state in gates.values())
    if not keep_retired_keys:
        del gates["recompress"]
        del report["verification"]["recompress"]
        del report["settings"]["recompress_flac_after_rip"]
        report["settings"]["every_setting"].pop("recompress_flac_after_rip", None)
    win = _window_after_a_rip_into(_album_with_report(tmp_path, report))
    step = _step_outcome(
        ScriptRunner(win), qapp, process_until, "expect-verification 5"
    )
    assert step.outcome is Outcome.PASS, step.detail
    assert "left a result" in step.detail


def test_expect_verification_fails_rather_than_passing_when_no_report_exists(
    qapp, process_until, tmp_path
) -> None:
    """An unreadable record is NOT DETERMINED, which is never a pass."""
    album = tmp_path / "The Police" / "no report"
    album.mkdir(parents=True)
    log_file = album / "no report.log"
    log_file.write_text("log", encoding="utf-8")
    win = _window_after_a_rip_into(log_file)
    step = _step_outcome(
        ScriptRunner(win), qapp, process_until, "expect-verification 0.2"
    )
    assert step.outcome is Outcome.FAIL, step.detail


# --- screenshot: a picture only of what was on screen -----------------------


def test_screenshot_photographs_only_windows_on_screen_main_window_first(
    qapp, process_until, tmp_path
) -> None:
    """The 2026-09-24 run's screenshots were mostly of nothing.

    Each step wrote 21-23 PNGs: a dozen 100-byte renders of 2x2 frames Qt never
    showed, hidden dialogs rendered as if open, and — the part that misleads —
    the headline ``<name>.png`` was a HIDDEN release picker (the same 47,191
    bytes at every step), because the list was in Qt's order. A render of a
    window nobody could see is not a picture of what happened.
    """
    from PySide6.QtWidgets import QApplication, QDialog

    main = _window()  # the runner's own window: the headline is chosen by identity
    main.setWindowTitle("the main window")
    main.resize(320, 200)
    main.show()
    never_shown = QDialog()
    never_shown.setWindowTitle("never shown")
    was_shown = QDialog()
    was_shown.setWindowTitle("shown then hidden")
    was_shown.show()
    # A second window that IS on screen and is the ACTIVE one: without the fix the
    # active window leads Qt's list and takes the headline.
    other = QDialog()
    other.setWindowTitle("another window")
    other.resize(500, 120)
    other.show()
    assert process_until(lambda: main.windowHandle() is not None)
    assert process_until(lambda: main.windowHandle().isExposed())
    assert process_until(lambda: other.windowHandle() is not None)
    other.activateWindow()
    assert process_until(lambda: QApplication.activeWindow() is other), (
        "the premise: the other window is active, so it leads Qt's list"
    )
    was_shown.hide()
    try:
        runner = ScriptRunner(main)
        runner.contain_in(tmp_path)
        step = _step_outcome(runner, qapp, process_until, "screenshot shot")
        assert step.outcome is Outcome.PASS, step.detail
        pngs = sorted(p.name for p in tmp_path.glob("shot*.png"))
        assert "shot.png" in pngs, pngs
        # The headline is the main window, by its own size — not whatever came
        # first in Qt's list.
        from PySide6.QtGui import QImage

        headline = QImage(str(tmp_path / "shot.png"))
        assert (headline.width(), headline.height()) == (
            main.grab().width(),
            main.grab().height(),
        )
        assert "'never shown'" in step.detail and "'shown then hidden'" in step.detail
        assert step.detail.count("no picture: not on screen") >= 2, step.detail
        assert not any("never" in name or "hidden" in name for name in pngs), pngs
    finally:
        # Close before deleting: `deleteLater` alone leaves the window on screen
        # until an event loop processes the delete, and a test's pump does not.
        # "another window" was still visible at the start of 112 later tests
        # across two suite runs (2026-09-26), in front of every check for an
        # open dialog.
        for widget in (main, never_shown, was_shown, other):
            widget.close()
            widget.deleteLater()


def test_screenshot_renders_open_windows_when_the_display_shows_none(
    qapp, process_until, tmp_path, monkeypatch
) -> None:
    """The round 30 Full run (2026-09-30): after section F's 91-minute rip every
    window read `visible=True`, platform window present, `exposed=False`, with the
    screen-saver inhibit held — and all seven post-rip screenshots FAILED with no
    picture. The display went dark, not the app. An OPEN window is rendered and
    labelled, and the step reports INFO, not PASS: it proves what the app drew,
    not that the screen showed it. A window never shown still gets no picture."""
    from PySide6.QtWidgets import QDialog

    from platterpus.uiscript import runner as runner_module

    main = _window()
    main.setWindowTitle("the main window")
    main.resize(320, 200)
    main.show()
    never_shown = QDialog()
    never_shown.setWindowTitle("never shown")
    assert process_until(lambda: main.windowHandle() is not None)
    # The one fact that changed on the rig: the windowing system stopped
    # reporting any window as exposed.
    monkeypatch.setattr(runner_module, "_is_on_screen", lambda _widget: False)
    try:
        runner = ScriptRunner(main)
        runner.contain_in(tmp_path)
        step = _step_outcome(runner, qapp, process_until, "screenshot dark")
        assert step.outcome is Outcome.INFO, step.detail
        assert "NONE was on screen" in step.detail and "RENDERED" in step.detail
        assert (tmp_path / "dark.png").is_file()
        assert "'never shown'" in step.detail
        assert not any("never" in p.name for p in tmp_path.glob("dark*.png"))
    finally:
        for widget in (main, never_shown):
            widget.close()
            widget.deleteLater()


def test_screenshot_still_fails_when_no_window_is_open(
    qapp, process_until, tmp_path, monkeypatch
) -> None:
    """The floor survives the fallback: with the display dark AND no window open,
    there is nothing honest to render, and the step fails as before."""
    from platterpus.uiscript import runner as runner_module

    main = _window()
    main.setWindowTitle("the main window")
    monkeypatch.setattr(runner_module, "_is_on_screen", lambda _widget: False)
    monkeypatch.setattr(runner_module, "_is_open", lambda _widget: False)
    try:
        runner = ScriptRunner(main)
        runner.contain_in(tmp_path)
        step = _step_outcome(runner, qapp, process_until, "screenshot nothing")
        assert step.outcome is Outcome.FAIL, step.detail
        assert "none was on screen" in step.detail
    finally:
        main.close()
        main.deleteLater()
