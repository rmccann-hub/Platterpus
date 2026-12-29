"""A scripted run never waits on a dialog nobody answers, and never steals focus.

The owner's Full acceptance run of 2026-11-23 (0.7.129) sat 3m29s on a
*"Dependency check complete"* box until they clicked OK, and its dialogs took
focus from whatever they were doing (their word, 2026-11-24: *"they should run
on their own, not need acceptance by a user, and also not interrupt a user with
bringing windows and things to the front"*). The guard, the quiet presentation
and the `open dependencies` wait are `uiscript/unanswered_dialog_guard.py`,
`ui/dialogs/quiet_presentation.py` and `uiscript/dependency_verbs.py`.
"""

from __future__ import annotations

import time
from collections.abc import Generator
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

import pytest

pytest.importorskip("PySide6.QtWidgets")

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, Qt, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QMessageBox,
    QPushButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from platterpus.ui import message_boxes as _message_boxes
from platterpus.ui.dialogs import front_events
from platterpus.ui.dialogs import quiet_presentation as centering
from platterpus.ui.dialogs.auto_center import DialogCenterFilter
from platterpus.uiscript import unanswered_dialog_guard
from platterpus.uiscript.report import Outcome
from platterpus.uiscript.runner import ScriptRunner
from platterpus.uiscript.script import Step, parse
from platterpus.uiscript.unanswered_dialog_guard import UNANSWERED_DIALOG_TIMEOUT_S

_SRC: Final[Path] = Path(__file__).resolve().parents[1] / "src" / "platterpus"
#: The real `question`, taken at import: `tests/conftest.py` puts a non-blocking
#: stand-in on the module for every test, and the mark is the real one's to set.
_REAL_QUESTION: Final = _message_boxes.question


@pytest.fixture(autouse=True)
def _loud_presentation_after(
    qapp: object, monkeypatch: pytest.MonkeyPatch
) -> Generator[None, None, None]:
    """Every test here starts with Platterpus in front and leaves windows
    presenting normally, as it found them: who is in front is pinned, never
    read off the test machine's window system (`docs/testing.md` §5.ah)."""
    monkeypatch.setattr(centering, "another_program_is_in_front", lambda: False)
    yield
    centering.present_quietly(False)
    centering._held.clear()


class _Window(QWidget):
    """A bare window for the runner to drive: the guard reads nothing of it."""


def _runner() -> tuple[ScriptRunner, _Window]:
    window = _Window()
    runner = ScriptRunner(window)
    runner._steps = parse("log one\nlog two")
    runner._index = 1
    runner._report.steps.clear()
    return runner, window


def _box(parent: QWidget, title: str, text: str) -> QMessageBox:
    """An OK-only box, shown modal without blocking, like the one in the run.

    OK-only on purpose: such a box refuses `close()` (no escape button), and the
    guard must still be able to put it away.
    """
    box = QMessageBox(parent)
    box.setWindowTitle(title)
    box.setText(text)
    box.setStandardButtons(QMessageBox.StandardButton.Ok)
    box.setWindowModality(Qt.WindowModality.ApplicationModal)
    box.show()
    QApplication.processEvents()
    return box


# --- The guard ---------------------------------------------------------------


def test_a_dialog_nobody_answers_is_cancelled_and_recorded_as_a_fail() -> None:
    runner, window = _runner()
    box = _box(window, "Dependency check complete", "8 installed, 0 need attention.")
    try:
        runner._close_dialog_nobody_answered(now=1000.0)  # starts its clock
        assert box.isVisible()
        runner._close_dialog_nobody_answered(now=1000.0 + UNANSWERED_DIALOG_TIMEOUT_S)
        QApplication.processEvents()
        assert not box.isVisible(), "the run would still be waiting for a person"
        assert box.result() == QDialog.DialogCode.Rejected, (
            "answered with anything but Cancel"
        )
        record = runner._report.steps[-1]
        assert record.outcome is Outcome.FAIL, record
        assert "'Dependency check complete'" in record.detail
        assert "closed it with Cancel" in record.detail
        assert "8 installed, 0 need attention." in record.detail
    finally:
        box.done(0)
        window.deleteLater()


def _quit_question(parent: QWidget, asked: str) -> QMessageBox:
    """The window's "Quit Platterpus?", built as `message_boxes.question` builds
    it, shown modal without blocking; ``asked`` is its mark, or "" for none."""
    from platterpus.ui import message_boxes

    box = message_boxes.build(
        QMessageBox.Icon.Question,
        parent,
        "Quit Platterpus?",
        "Quitting now stops the acceptance test. Quit anyway?",
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    if asked:
        box.setProperty(message_boxes.IN_ANSWER_TO_PROPERTY, asked)
    box.setWindowModality(Qt.WindowModality.ApplicationModal)
    box.show()
    QApplication.processEvents()
    return box


def test_a_quit_a_person_asked_for_is_declined_and_recorded_as_info() -> None:
    """TASKS R398: L3441 on 2026-12-19. The owner closed the window at 03:31:30Z;
    the app asked "Quit Platterpus?", nobody answered, and the guard closed it
    as a FAIL, "a defect in the script or the app". It was a person's request the
    run declined: still Cancel, recorded as INFO naming the request."""
    runner, window = _runner()
    box = _quit_question(window, "a close of the window from outside the app")
    try:
        runner._close_dialog_nobody_answered(now=1000.0)
        runner._close_dialog_nobody_answered(now=1000.0 + UNANSWERED_DIALOG_TIMEOUT_S)
        QApplication.processEvents()
        assert not box.isVisible()
        assert box.result() == QDialog.DialogCode.Rejected, "Cancel keeps the run"
        record = runner._report.steps[-1]
        assert record.outcome is Outcome.INFO, record
        assert record.source.startswith("(a request from outside the run, declined)")
        assert "answering a close of the window from outside the app" in record.detail
        assert "not a defect in the script or the app" in record.detail
        assert "Quitting now stops the acceptance test" in record.detail
        assert runner._report.ok, "a person's declined request fails nothing"
    finally:
        box.done(0)
        window.deleteLater()


def test_the_same_question_raised_by_the_app_on_its_own_is_still_a_defect() -> None:
    """The mark, not the title, says a person asked: the same box without it is
    one nobody predicted, so it stays a FAIL."""
    runner, window = _runner()
    box = _quit_question(window, "")
    try:
        runner._close_dialog_nobody_answered(now=0.0)
        runner._close_dialog_nobody_answered(now=UNANSWERED_DIALOG_TIMEOUT_S)
        record = runner._report.steps[-1]
        assert record.outcome is Outcome.FAIL, record
        assert "a defect in the script or the app" in record.detail
        assert not runner._report.ok
    finally:
        box.done(0)
        window.deleteLater()


def test_question_keeps_what_it_answers_on_the_box(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`message_boxes.question(..., in_answer_to=...)` marks the box it shows;
    without the keyword the box carries no mark."""
    from platterpus.ui import message_boxes

    shown: list[QMessageBox] = []

    def _no_wait(box: QMessageBox) -> QMessageBox.StandardButton:
        shown.append(box)
        return QMessageBox.StandardButton.No

    monkeypatch.setattr(message_boxes, "_run_modal", _no_wait)
    _REAL_QUESTION(None, "Quit Platterpus?", "Quit anyway?", in_answer_to="File → Quit")
    _REAL_QUESTION(None, "Something else?", "Go on?")
    marks = [b.property(message_boxes.IN_ANSWER_TO_PROPERTY) for b in shown]
    assert marks[0] == "File → Quit"
    assert marks[1] in (None, ""), marks


def test_a_dialog_is_given_the_whole_timeout_first() -> None:
    runner, window = _runner()
    box = _box(window, "Album already ripped", "Replace it?")
    try:
        runner._close_dialog_nobody_answered(now=0.0)
        runner._close_dialog_nobody_answered(now=UNANSWERED_DIALOG_TIMEOUT_S - 0.5)
        assert box.isVisible(), "closed before a step had its chance to answer"
        assert not runner._report.steps
    finally:
        box.done(0)
        window.deleteLater()


def test_each_new_dialog_gets_its_own_clock() -> None:
    """A second dialog is not charged the time the first one was up."""
    runner, window = _runner()
    first = _box(window, "First", "one")
    runner._close_dialog_nobody_answered(now=0.0)
    first.done(0)
    QApplication.processEvents()
    second = _box(window, "Second", "two")
    try:
        runner._close_dialog_nobody_answered(now=UNANSWERED_DIALOG_TIMEOUT_S - 1)
        runner._close_dialog_nobody_answered(now=UNANSWERED_DIALOG_TIMEOUT_S + 1)
        assert second.isVisible(), "the second dialog inherited the first's clock"
    finally:
        second.done(0)
        window.deleteLater()


def test_the_guard_runs_on_every_tick_whatever_step_is_waiting() -> None:
    """Called at the top of `_tick`, before any pending wait returns early: in
    the run that made this, a step was waiting the whole time."""
    source = (_SRC / "uiscript" / "runner.py").read_text(encoding="utf-8")
    tick = source[source.index("    def _tick(self) -> None:") :]
    tick = tick[: tick.index("    def _service_deadline")]
    guard_at = tick.index("self._close_dialog_nobody_answered()")
    for early in ("_service_cyanrip()", "_service_deadline()"):
        assert guard_at < tick.index(early), f"the guard runs after {early}"


def test_a_box_a_step_opens_itself_is_closed_while_that_step_still_runs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """REGRESSION (TASKS R338). A step presses a button inside a tick, and the box
    that press opens with `exec()` keeps that tick from returning. Qt does not fire
    a timer again while its slot runs, so the look at the top of the tick never came
    and the run stood on the box (the crash box, in a run started from the menu)
    until a person clicked it. The guard's own timer closes it.

    Through the real `start` and a real `exec()`: a box that was only shown would
    leave the tick free, and pass without the timer.
    """
    monkeypatch.setattr(unanswered_dialog_guard, "UNANSWERED_DIALOG_TIMEOUT_S", 0.2)
    monkeypatch.setattr(unanswered_dialog_guard, "GUARD_LOOK_MS", 20)
    window = _Window()
    runner = ScriptRunner(window)
    boxes: list[QMessageBox] = []
    by_hand: list[str] = []

    def press_that_breaks(step: Step) -> None:
        box = QMessageBox(window)
        box.setWindowTitle("Platterpus — error")
        box.setText("a slot broke")
        boxes.append(box)
        box.exec()  # nested in the tick, as a pressed button's own box is
        runner._record(step, Outcome.INFO, "pressed")

    def give_up() -> None:
        if boxes and boxes[-1].isVisible():
            by_hand.append(boxes[-1].windowTitle())
            boxes[-1].reject()

    monkeypatch.setattr(runner, "_do_log", press_that_breaks)
    # So a failure is a failure and not a hang: somebody "clicks" after 10 s.
    QTimer.singleShot(10_000, window, give_up)
    try:
        runner.start(parse("log press"))
        end = time.monotonic() + 15
        while runner.running and time.monotonic() < end:
            QApplication.processEvents()
        assert not runner.running
        assert not by_hand, "the run stood on the box until somebody clicked it"
        rows = [(r.outcome, r.source) for r in runner._report.steps]
        assert rows == [
            (Outcome.FAIL, "(no step answered a dialog) log press"),
            (Outcome.INFO, "log press"),
        ]
        assert runner._guard_timer is None, "the guard is still looking after the run"
    finally:
        window.deleteLater()


# --- Quiet presentation ---------------------------------------------------------


class _Raisable:
    def __init__(self) -> None:
        self.raised = 0
        self.activated = 0

    def raise_(self) -> None:
        self.raised += 1

    def activateWindow(self) -> None:
        self.activated += 1


def test_bring_to_front_does_nothing_while_quiet_and_works_otherwise() -> None:
    widget = _Raisable()
    centering.present_quietly(True)
    centering.bring_to_front(widget)  # type: ignore[arg-type]  # a stand-in
    assert (widget.raised, widget.activated) == (0, 0)
    centering.present_quietly(False)
    centering.bring_to_front(widget)  # type: ignore[arg-type]  # a stand-in
    assert (widget.raised, widget.activated) == (1, 1)


@pytest.mark.parametrize("quiet", [True, False])
def test_a_shown_window_is_marked_not_to_take_focus_only_while_quiet(
    quiet: bool,
) -> None:
    centering.present_quietly(quiet)
    app = QApplication.instance()
    assert app is not None
    flt = DialogCenterFilter()
    app.installEventFilter(flt)
    main = QWidget()
    dialog = QDialog(main)
    try:
        main.show()
        dialog.show()
        QApplication.processEvents()
        for window in (main, dialog):
            assert (
                window.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
                is quiet
            ), window
            handle = window.windowHandle()
            assert handle is not None
            assert (
                bool(handle.property(centering.SHOW_WITHOUT_ACTIVATING_PROPERTY))
                is quiet
            ), window
    finally:
        app.removeEventFilter(flt)
        dialog.done(0)
        main.hide()
        main.deleteLater()


def test_a_run_is_quiet_while_it_runs_and_puts_back_what_it_found() -> None:
    runner, window = _runner()
    try:
        assert not centering.presenting_quietly()
        runner.start(parse("log only"))
        assert centering.presenting_quietly(), "a run let its windows take focus"
        while runner.running:
            runner._tick()
        assert not centering.presenting_quietly(), "the run left the app quiet"
        # A `--run-script` launch is quiet before the run, and stays so after.
        centering.present_quietly(True)
        runner.start(parse("log again"))
        runner.stop("ended by the test")
        assert centering.presenting_quietly()
    finally:
        window.deleteLater()


def test_a_scripted_launch_is_quiet_before_its_first_window_shows() -> None:
    source = (_SRC / "app.py").read_text(encoding="utf-8")
    code_show = source.index("\n        window.show()\n")
    assert "present_quietly(" in source
    assert source.index("present_quietly(") < code_show


def test_the_app_asks_for_the_front_in_one_place() -> None:
    """Every raise-and-focus goes through `bring_to_front`, so quiet mode is
    one switch, not one per caller."""
    offenders = []
    for path in (_SRC / "ui").rglob("*.py"):
        if path.name == "quiet_presentation.py":
            continue
        text = path.read_text(encoding="utf-8")
        if ".activateWindow()" in text:
            offenders.append(path.name)
    assert not offenders, f"raise and focus outside bring_to_front: {offenders}"


# --- Another program in front (the owner, 2026-12-09) -------------------------
#
# *"stop it from stealing focus from other windows ... stop all from doing
# that"*. Qt's X11 plugin asks the window manager to activate every window it
# maps while `QGuiApplication.modalWindow()` is that window
# (`quiet_presentation`'s docstring has the line). These tests hold what makes
# that check false: Qt never registers the window as modal.


def _main_with_button() -> tuple[QWidget, QPushButton, list[int]]:
    main = QWidget()
    main.setWindowTitle("main")
    button = QPushButton("behind", main)
    QVBoxLayout(main).addWidget(button)
    clicks: list[int] = []
    button.clicked.connect(lambda: clicks.append(1))
    main.show()
    QApplication.processEvents()
    return main, button, clicks


@pytest.mark.parametrize("in_front", [True, False])
def test_a_modal_window_is_never_registered_modal_while_another_program_is_in_front(
    in_front: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(centering, "another_program_is_in_front", lambda: in_front)
    app = QApplication.instance()
    assert app is not None
    flt = DialogCenterFilter()
    app.installEventFilter(flt)
    main, _button, _clicks = _main_with_button()
    try:
        box = _box(main, "question", "Is this held?")
        handle = box.windowHandle()
        assert handle is not None
        # Qt's own list: the xcb plugin asks for focus only when this is the box.
        assert (QGuiApplication.modalWindow() is handle) is not in_front
        assert (handle.modality() == Qt.WindowModality.NonModal) is in_front
        box.done(0)
        QApplication.processEvents()
        # Put back on hide, so the next show is decided afresh.
        assert handle.modality() == Qt.WindowModality.ApplicationModal
        assert not centering._held
    finally:
        app.removeEventFilter(flt)
        main.hide()
        main.deleteLater()


def test_the_window_behind_a_held_question_refuses_clicks_until_it_closes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(centering, "another_program_is_in_front", lambda: True)
    app = QApplication.instance()
    assert app is not None
    flt = DialogCenterFilter()
    app.installEventFilter(flt)
    main, button, clicks = _main_with_button()
    try:
        box = _box(main, "question", "Is this held?")
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        assert clicks == [], "a click reached the window behind an open question"
        ok = box.button(QMessageBox.StandardButton.Ok)
        assert ok is not None
        QTest.mouseClick(ok, Qt.MouseButton.LeftButton)
        QApplication.processEvents()
        assert not box.isVisible(), "the question itself must take clicks"
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        assert clicks == [1], "the window behind stayed blocked after the question"
    finally:
        app.removeEventFilter(flt)
        main.hide()
        main.deleteLater()


def test_coming_back_to_platterpus_hands_the_keyboard_to_the_held_question(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(centering, "another_program_is_in_front", lambda: True)
    app = QApplication.instance()
    assert app is not None
    flt = DialogCenterFilter()
    app.installEventFilter(flt)
    main, _button, _clicks = _main_with_button()
    raised: list[QWidget] = []
    try:
        box = _box(main, "question", "Is this held?")
        monkeypatch.setattr(centering, "another_program_is_in_front", lambda: False)
        monkeypatch.setattr(centering, "bring_to_front", raised.append)
        centering.note_application_state(Qt.ApplicationState.ApplicationInactive)
        assert raised == []
        centering.note_application_state(Qt.ApplicationState.ApplicationActive)
        assert raised == [box]
        box.done(0)
    finally:
        app.removeEventFilter(flt)
        main.hide()
        main.deleteLater()


def test_bring_to_front_does_nothing_while_another_program_is_in_front(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    widget = _Raisable()
    monkeypatch.setattr(centering, "another_program_is_in_front", lambda: True)
    centering.bring_to_front(widget)  # type: ignore[arg-type]  # a stand-in
    assert (widget.raised, widget.activated) == (0, 0)


def test_a_just_launched_app_is_not_treated_as_behind_another_program(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Before the app was ever in front, its first window may take focus: the
    person just started it. The real function, not the fixture's stand-in."""
    monkeypatch.undo()
    monkeypatch.setattr(centering, "_been_in_front", False)
    assert centering.another_program_is_in_front() is False


def test_the_app_follows_who_is_in_front() -> None:
    source = (_SRC / "app.py").read_text(encoding="utf-8")
    assert "applicationStateChanged.connect(" in source
    assert "quiet_presentation.note_application_state" in source


# --- Which windows come forward, by name, and none over the program in front --
#
# TASKS R346 (the owner's run of 2026-12-10): the keyboard went to Platterpus
# five times with nothing in the log, and windows appeared stacked over other
# programs. Every window that comes forward while windows must not take focus is
# now logged and kept for the run's bundle, and one shown while another program
# is in front is lowered under it.


class _Lowerable(QWidget):
    """A window that counts the lowering asked of it."""

    def __init__(self) -> None:
        super().__init__()
        self.lowered = 0

    def lower(self) -> None:  # the window's own slot, called from Python
        self.lowered += 1
        super().lower()


@pytest.fixture()
def _fresh_record() -> Generator[None, None, None]:
    front_events.clear_front_events()
    yield
    front_events.clear_front_events()


def _settle(ms: int = 700) -> None:
    """Let deferred judgements and lowerings run."""
    QTest.qWait(ms)


@pytest.mark.parametrize("in_front", [True, False])
def test_a_window_shown_while_another_program_is_in_front_is_lowered_under_it(
    in_front: bool, monkeypatch: pytest.MonkeyPatch, _fresh_record: None
) -> None:
    monkeypatch.setattr(centering, "another_program_is_in_front", lambda: in_front)
    app = QApplication.instance()
    assert app is not None
    flt = DialogCenterFilter()
    app.installEventFilter(flt)
    window = _Lowerable()
    window.setWindowTitle("Album already ripped")
    try:
        window.show()
        _settle(50)
        assert window.lowered == (1 if in_front else 0)
        events = [(e.what, e.title) for e in front_events.front_events()]
        if in_front:
            assert ("shown", "Album already ripped") in events
            assert ("lowered", "Album already ripped") in events
        else:
            assert events == [], "a window shown with Platterpus in front was logged"
    finally:
        app.removeEventFilter(flt)
        window.hide()
        window.deleteLater()


def test_a_tooltip_is_not_a_window_coming_forward(
    monkeypatch: pytest.MonkeyPatch, _fresh_record: None
) -> None:
    """REGRESSION GUARD (R365): the run of 2026-12-14 recorded *shown QLabel ''*
    at 10:19:03Z. It was a tooltip: Qt's is a private ``QLabel`` subclass, so it
    reached the record as an untitled QLabel, and no window of ours is one. A
    tooltip never takes the keyboard and opens only under the pointer over a
    window already showing, so it is left out; a real window still is not."""
    app = QApplication.instance()
    assert app is not None
    flt = DialogCenterFilter()
    app.installEventFilter(flt)
    centering.present_quietly(True)
    window = QWidget()
    window.setWindowTitle("Main")
    try:
        window.show()
        _settle(50)
        QToolTip.showText(window.mapToGlobal(QPoint(5, 5)), "a tooltip", window)
        _settle(50)
        tip = [
            w
            for w in QApplication.topLevelWidgets()
            if w.isVisible() and w.windowType() == Qt.WindowType.ToolTip
        ]
        assert tip, "the tooltip never showed, so this test proves nothing"
        assert type(tip[0]).__name__ == "QLabel", "the record's own spelling of it"
        shown = [
            (e.class_name, e.title)
            for e in front_events.front_events()
            if e.what == "shown"
        ]
        assert ("QLabel", "") not in shown, shown
        assert ("QWidget", "Main") in shown, "a real window must still be recorded"
    finally:
        QToolTip.hideText()
        app.removeEventFilter(flt)
        window.hide()
        window.deleteLater()


def _back_from_another_program(seconds: float = 30.0) -> None:
    """Another program had the keyboard for ``seconds``, and Platterpus got it back
    now: what Qt tells `note_application_state`, the absence moved into the past."""
    centering.note_application_state(Qt.ApplicationState.ApplicationActive)
    centering.note_application_state(Qt.ApplicationState.ApplicationInactive)
    assert centering._left_front_at is not None
    centering._left_front_at -= seconds
    centering.note_application_state(Qt.ApplicationState.ApplicationActive)


def test_focus_moving_between_our_own_windows_is_not_called_taken(
    _fresh_record: None,
) -> None:
    """The owner's run of 2026-12-22: 32 activations, 15 of them the main window's,
    each straight after a window of ours closed, and nothing to say whether any took
    the keyboard from another program (TASKS R414)."""
    app = QApplication.instance()
    assert app is not None
    flt = DialogCenterFilter()
    app.installEventFilter(flt)
    centering.present_quietly(True)
    first, second = QWidget(), QWidget()
    first.setWindowTitle("Taken")
    second.setWindowTitle("Ours already")
    gap = QWidget()
    gap.setWindowTitle("After a gap")

    def recorded(title: str) -> list[str]:
        return [e.what for e in front_events.front_events() if e.title == title]

    try:
        # Back after 30 s in another program: this window took the keyboard.
        _back_from_another_program()
        first.show()
        first.activateWindow()
        QApplication.processEvents()
        # The next one, a moment later, took it from the window before.
        second.show()
        second.activateWindow()
        _settle()
        assert "activated" in recorded("Taken"), front_events.front_events()
        assert "activated" not in recorded("Ours already"), front_events.front_events()
        assert "refocused" in recorded("Ours already"), front_events.front_events()
        # A window of ours closing can leave the keyboard with nobody for a moment.
        _back_from_another_program(seconds=0.05)
        gap.show()
        gap.activateWindow()
        _settle()
        assert "activated" not in recorded("After a gap"), front_events.front_events()
        assert "refocused" in recorded("After a gap"), front_events.front_events()
    finally:
        app.removeEventFilter(flt)
        for widget in (first, second, gap):
            widget.hide()
            widget.deleteLater()


def test_a_window_that_takes_the_keyboard_unasked_is_named_and_a_clicked_one_is_not(
    monkeypatch: pytest.MonkeyPatch, _fresh_record: None
) -> None:
    """In a scripted run, activation with no click or key in the window first is
    recorded with the window's title and class; after the person's click it is
    not."""
    app = QApplication.instance()
    assert app is not None
    flt = DialogCenterFilter()
    app.installEventFilter(flt)
    centering.present_quietly(True)
    unasked = QWidget()
    unasked.setWindowTitle("Edit script")
    clicked = QPushButton("clicked")
    clicked.setWindowTitle("Run tests")
    try:
        _back_from_another_program()
        unasked.show()
        unasked.activateWindow()
        _settle()
        names = [(e.what, e.class_name, e.title) for e in front_events.front_events()]
        assert ("activated", "QWidget", "Edit script") in names, names
        front_events.clear_front_events()
        clicked.show()
        _settle(50)
        QTest.mouseClick(clicked, Qt.MouseButton.LeftButton)
        clicked.activateWindow()
        _settle()
        assert not any(
            e.what == "activated" and e.title == "Run tests"
            for e in front_events.front_events()
        ), front_events.front_events()
    finally:
        app.removeEventFilter(flt)
        for widget in (unasked, clicked):
            widget.hide()
            widget.deleteLater()


#: How many new windows the address-reuse test makes before it gives up on
#: getting the freed one's address. Measured 2026-12-16 (Python 3.13, PySide6
#: 6.11): it came at the first to the fourth, alone and under ``-n 4``.
_ADDRESS_REUSE_ATTEMPTS: Final[int] = 200


def test_a_window_at_a_closed_clicked_windows_address_is_judged_on_its_own(
    _fresh_record: None,
) -> None:
    """A click belongs to the window that got it, never to the next window Python
    puts at the same address (TASKS R378).

    Seen in CI on 2026-12-16 (PR #635, Python 3.12): the test above failed with
    only ``('shown', 'QWidget', 'Edit script')`` recorded, because a window
    clicked in an earlier test had closed less than two seconds before and
    CPython gave the new window its address. The click was remembered by
    ``id(window)``, so the new window inherited it and its unasked activation
    went unrecorded: the trap ``auto_center.CENTERED_PROPERTY`` documents as
    BUG-10. Here the reuse is made to happen, not hoped for.
    """
    app = QApplication.instance()
    assert app is not None
    flt = DialogCenterFilter()
    app.installEventFilter(flt)
    centering.present_quietly(True)
    clicked_earlier = QWidget()
    clicked_earlier.setWindowTitle("Clicked, then closed")
    centering.note_input(clicked_earlier)
    address = id(clicked_earlier)
    clicked_earlier.deleteLater()
    del clicked_earlier
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    # CPython hands a freed block to the next object of its size (BUG-10
    # measured it 50 times in 50), but whatever Qt allocates while it deletes
    # the old window can take the block first. So new windows are made, and
    # kept, until one lands at the old address.
    passed_over: list[QWidget] = []
    unasked: QWidget | None = None
    for _ in range(_ADDRESS_REUSE_ATTEMPTS):
        candidate = QWidget()
        if id(candidate) == address:
            unasked = candidate
            break
        passed_over.append(candidate)
    try:
        # The precondition this test exists for: without the old address it
        # cannot reach the bug. CPython does not promise the reuse (none in 200
        # tries on 3.14 in CI, 2026-12-20, PR #647), so it skips rather than
        # failing a green tree; the floor is the test below, which forces the
        # same collision through `id` and needs no allocator's cooperation.
        if unasked is None:
            pytest.skip(
                "no new window got the old address in this process; "
                "test_a_click_follows_its_window_not_its_address covers it"
            )
        unasked.setWindowTitle("Edit script")
        _back_from_another_program()
        unasked.show()
        unasked.activateWindow()
        _settle()
        names = [(e.what, e.class_name, e.title) for e in front_events.front_events()]
        assert ("activated", "QWidget", "Edit script") in names, names
    finally:
        app.removeEventFilter(flt)
        for widget in [*passed_over, *([unasked] if unasked is not None else [])]:
            widget.hide()
            widget.deleteLater()


def test_a_click_follows_its_window_not_its_address(
    _fresh_record: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The floor under the address-reuse test above (TASKS R378): every window
    is given the SAME ``id``, the collision the allocator only sometimes makes,
    and a click in one window must still not count as a click in another.
    A record keyed by ``id(window)`` fails this every time; the record kept on
    the window itself (``LAST_INPUT_PROPERTY``) passes, as the fix intends."""
    monkeypatch.setattr(centering, "id", lambda _obj: 0x1D, raising=False)
    clicked = QWidget()
    clicked.setWindowTitle("Clicked")
    other = QWidget()
    other.setWindowTitle("Never clicked")
    try:
        centering.note_input(clicked)
        assert centering._last_input_at(clicked) > 0.0
        assert centering._last_input_at(other) == 0.0
    finally:
        for widget in (clicked, other):
            widget.deleteLater()


def test_the_record_reads_as_the_bundle_carries_it(_fresh_record: None) -> None:
    assert front_events.front_events_text().rstrip().endswith("none")
    centering._record(QWidget(), "shown")
    text = front_events.front_events_text()
    assert "shown" in text and "QWidget" in text and "UTC" in text


def test_the_record_gives_the_moment_the_window_took_the_keyboard(
    _fresh_record: None, monkeypatch: pytest.MonkeyPatch, qapp: QApplication
) -> None:
    """The judgement waits, so the record used to give a time half a second late,
    and R346's evidence read as a window that took the keyboard *after* a pause."""
    monkeypatch.setattr(centering, "should_not_take_focus", lambda: True)
    monkeypatch.setattr(centering, "_JUDGE_AFTER_MS", 60)
    recorded: list[datetime | None] = []
    monkeypatch.setattr(
        centering, "_record", lambda _w, _what, at=None: recorded.append(at)
    )
    widget = QWidget()
    try:
        before = datetime.now(UTC)
        centering.note_window_activated(widget)
        after = datetime.now(UTC)
        assert recorded == [], "judged at once: the delay is what this test is about"
        deadline = time.monotonic() + 5
        while not recorded and time.monotonic() < deadline:
            QTest.qWait(10)
        assert len(recorded) == 1 and recorded[0] is not None
        assert before <= recorded[0] <= after
    finally:
        widget.deleteLater()


def test_a_run_starts_a_fresh_record() -> None:
    """The guard clears the record when a run starts.

    That the run's BUNDLE carries the record is no longer read off the runner's
    source here: a source check sees one bundle path and is blind to the other,
    which is how R361 escaped (the session's bundle sent none). Both paths are
    now held on what reaches `build_bundle`, with a window recorded during the
    run (`tests/test_ui_acceptance_session.py::
    test_both_bundle_paths_carry_the_same_records`, TASKS R363).
    """
    guard = (_SRC / "uiscript" / "unanswered_dialog_guard.py").read_text(
        encoding="utf-8"
    )
    assert "clear_front_events()" in guard
