"""TASKS R353: two different notices in a test run.

The owner, 2026-12-12: *"when you are opening and closing the drive you have a
text box saying not to touch anything ... and when you actually want a disk
change you have a different one saying waiting on me to change the disk to X"*.
While a step moves the tray by itself: *Drive test in progress: don't touch the
tray*, closed when the step ends. While a swap waits, and for the BY HAND eject
button press: *Your turn: ...*, with the time left and one desktop
notification, closed once the disc is read. Neither takes the keyboard, and
both stay over Platterpus only.
"""

from __future__ import annotations

import time
from typing import Any

import pytest

from platterpus.ui.dialogs import run_notice_window
from platterpus.ui.dialogs.run_notice_window import RunNoticeWindow
from platterpus.uiscript.run_notice import (
    DRIVE_MOVING,
    DRIVE_MOVING_TITLE,
    YOUR_TURN,
    Notice,
)
from platterpus.uiscript.runner import ScriptRunner
from platterpus.uiscript.script import parse

_DAMAGED = "the damaged disc (Roots Music: An American Journey, disc 1)"


def _runner(qapp: object) -> ScriptRunner:
    from test_uiscript_rip_verbs import _window

    return ScriptRunner(_window())


def test_a_step_that_moves_the_tray_says_hands_off(qapp: object) -> None:
    runner = _runner(qapp)
    assert runner.current_notice() is None, "nothing waits: no notice"
    for line in ("cycle-tray 3", "eject-while-ripping"):
        runner._deadline_step = parse(line)[0]
        notice = runner.current_notice()
        assert notice is not None and notice.kind == DRIVE_MOVING
        assert notice.title == DRIVE_MOVING_TITLE
    runner._deadline_step = parse("wait-for-rip 600")[0]
    assert runner.current_notice() is None, "a rip's wait moves no tray"


def test_a_swap_says_your_turn_with_the_disc_the_script_names(qapp: object) -> None:
    runner = _runner(qapp)
    runner._deadline_step = parse(f"swap-disc 720 {_DAMAGED}")[0]
    runner._index = 7
    runner._swap_countdown = (_DAMAGED, time.monotonic() + 600, 7)
    notice = runner.current_notice()
    assert notice is not None and notice.kind == YOUR_TURN
    assert notice.title == f"Your turn: put in {_DAMAGED}"
    assert notice.body.startswith("Time left: "), notice.body
    assert "carries on by itself" in notice.body
    # A countdown left over from an earlier step is not this step's.
    runner._index = 8
    assert runner.current_notice() is None


def test_the_by_hand_press_is_your_turn_too_and_wins(qapp: object) -> None:
    runner = _runner(qapp)
    runner._deadline_step = parse("press-eject-button 120")[0]
    runner._hand_prompt = "Press the drive's own eject button once now."
    notice = runner.current_notice()
    assert notice is not None and notice.kind == YOUR_TURN
    assert notice.title == "Your turn: press the drive's eject button once"
    assert notice.body == runner._hand_prompt


def test_the_window_never_takes_the_keyboard_and_stays_over_its_console(
    qapp: object,
) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QWidget

    console = QWidget()
    window = RunNoticeWindow(console)
    flags = window.windowFlags()
    assert flags & Qt.WindowType.WindowDoesNotAcceptFocus
    assert flags & Qt.WindowType.Tool, "a tool window stays over its parent only"
    assert not flags & Qt.WindowType.WindowStaysOnTopHint, "never over other programs"
    assert window.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    assert window.parentWidget() is console
    assert window.focusPolicy() == Qt.FocusPolicy.NoFocus


def test_the_two_kinds_look_different_and_a_countdown_is_not_a_new_notice(
    qapp: object,
) -> None:
    from PySide6.QtWidgets import QWidget

    console = QWidget()  # kept: the notice is its child, and dies with it
    window = RunNoticeWindow(console)
    turn = Notice(YOUR_TURN, "Your turn: put in X", "Time left: 5 min", "disc:1:X")
    assert window.show_notice(turn) is True
    turn_title = window._title.text()
    assert (
        window.show_notice(Notice(YOUR_TURN, turn.title, "Time left: 4 min", turn.key))
        is False
    )
    assert window._body.text() == "Time left: 4 min"
    drive = Notice(DRIVE_MOVING, DRIVE_MOVING_TITLE, "leave it", "drive:2")
    assert window.show_notice(drive) is True
    assert window._title.text()[0] != turn_title[0], (
        "a different glyph, not colour alone"
    )
    assert window.windowTitle() != "Your turn"
    window.show_notice(None)
    assert window.shown is None and not window.isVisible()


def test_a_notice_the_person_closed_stays_closed_until_there_is_a_new_one(
    qapp: object,
) -> None:
    """TASKS R433. The console asks once a second, and each answer put the window
    back: the log of 2026-12-23 has 15 *Your turn* windows between 22:31:39 and
    22:31:56, one a second, and then the run stopped at its console."""
    from PySide6.QtWidgets import QWidget

    console = QWidget()  # kept: the notice is its child, and dies with it
    window = RunNoticeWindow(console)
    first = Notice(YOUR_TURN, "Your turn: put in X", "Time left: 5 min", "disc:1:X")
    assert window.show_notice(first) is True and window.isVisible()
    assert window.close(), "floor: the person can close it"
    for minutes in (4, 3, 2):  # the console's next answers for the same disc
        again = Notice(YOUR_TURN, first.title, f"Time left: {minutes} min", first.key)
        assert window.show_notice(again) is False
        assert not window.isVisible(), "the window the person closed came back"
    # Another disc is a new notice: it opens, and closing the last one is over.
    other = Notice(YOUR_TURN, "Your turn: put in Y", "Time left: 9 min", "disc:2:Y")
    assert window.show_notice(other) is True and window.isVisible()
    # As is the same one asked again after the run had nothing to say.
    assert window.close()
    window.show_notice(None)
    assert window.show_notice(other) is True and window.isVisible()
    window.hide()


def test_one_desktop_notification_per_your_turn_and_none_for_hands_off(
    qapp: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    from PySide6.QtWidgets import QWidget

    sent: list[str] = []
    monkeypatch.setattr(
        run_notice_window,
        "_notify_desktop",
        lambda console, notice: sent.append(notice.key),
    )
    console = QWidget()
    turn = Notice(YOUR_TURN, "Your turn: put in X", "Time left: 5 min", "disc:1:X")
    window: Any = None
    for _ in range(3):  # the console asks every second
        window = run_notice_window.refresh(console, window, turn)
    window = run_notice_window.refresh(
        console, window, Notice(DRIVE_MOVING, DRIVE_MOVING_TITLE, "", "d")
    )
    window = run_notice_window.refresh(console, window, None)
    assert sent == ["disc:1:X"]
    assert window is not None and window.shown is None, "closed once the step is over"


def test_the_desktop_notification_goes_through_the_windows_tray(
    qapp: object,
) -> None:
    from PySide6.QtWidgets import QWidget

    posted: list[tuple[str, str]] = []

    class _Icon:
        def showMessage(self, title: str, body: str, *_: object) -> None:
            posted.append((title, body))

    console = QWidget()
    console._target = type("W", (), {"_ensure_tray_icon": lambda self: _Icon()})()  # type: ignore[attr-defined]  # a stand-in window
    run_notice_window._notify_desktop(
        console, Notice(YOUR_TURN, "Your turn: put in <X>", "soon", "k")
    )
    assert posted == [("Platterpus — Your turn: put in ‹X›", "soon")]
