"""One Start at a time, and only of what is still there when it happens (R487, R493).

Reviewing the repair-first fixes before 0.7.144 was released, a reviewer started two
rips on one drive: the person pressed Start, a question opened, *rip on insert* went on
counting behind it and began the rip, and *Yes* to the question began a second one.

The family is **a decision acted on after a question, when the app went on meanwhile**.
Here every box between Start and the rip is crossed with everything that can change
while a box is open, on the real window, with only the worker's start recorded. The
first version crossed two of the boxes, and the hole was in the third: a disc changed
during the offset's question was ripped as the one before it (TASKS R493). The second
always answered that box with No, and the hole was in its Yes: the first drive's offset
was saved for the drive that had been selected meanwhile (R499).
"""

from __future__ import annotations

import ast
import dataclasses
import inspect
import textwrap
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from PySide6.QtWidgets import QMessageBox
from test_per_drive_read_offset import _PIONEER, _UNLISTED, _Rig, make_window  # noqa: F401
from test_rip_on_insert import _inserted_and_known, _run_out

from platterpus.config import Config
from platterpus.offset_config import OffsetSource
from platterpus.ui import message_boxes
from platterpus.ui.main_window_one_start import (
    DISC_CHANGED,
    DISC_NOT_READ,
    DRIVE_BEING_FREED,
    DRIVE_CHANGED,
    RIP_IS_RUNNING,
    START_IN_HAND,
    why_not_start_now,
)
from platterpus.ui.main_window_rip import RipMixin
from platterpus.ui.main_window_rip_on_insert import AFTER_THE_QUESTION

_PACKAGE = Path(__file__).resolve().parents[1] / "src" / "platterpus"
_YES = QMessageBox.StandardButton.Yes
_NO = QMessageBox.StandardButton.No

# --- the rule ------------------------------------------------------------------

_SAME: dict[str, Any] = {
    "rip_running": False,
    "drive_asked": ("/dev/sr0", "one"),
    "drive_now": ("/dev/sr0", "one"),
    "disc_asked": ("disc", 9),
    "disc_now": ("disc", 9),
}


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({}, ""),
        ({"rip_running": True}, RIP_IS_RUNNING),
        ({"drive_now": ("/dev/sr1", "one")}, DRIVE_CHANGED),
        # Another drive that took the path of the one that went away (TASKS R499).
        ({"drive_now": ("/dev/sr0", "two")}, DRIVE_CHANGED),
        ({"drive_now": ("", "")}, DRIVE_CHANGED),
        ({"drive_asked": ("", ""), "drive_now": ("", "")}, ""),
        ({"disc_now": ("another", 9)}, DISC_CHANGED),
        ({"disc_now": ("", 0)}, DISC_NOT_READ),
        # The tray flickered and the same disc is being read again (TASKS R494).
        ({"disc_now": ("", 9)}, DISC_NOT_READ),
        ({"disc_being_read": True}, DISC_NOT_READ),
        # The stop of an earlier read could end the rip Start begins (R532).
        ({"drive_being_freed": True}, DRIVE_BEING_FREED),
        ({"rip_running": True, "drive_being_freed": True}, RIP_IS_RUNNING),
        # Two discs whose IDs could not be read are told apart by their tracks.
        ({"disc_asked": ("", 9), "disc_now": ("", 12)}, DISC_CHANGED),
        ({"disc_asked": ("", 9), "disc_now": ("", 9)}, ""),
        ({"disc_asked": ("", 9), "disc_now": ("", 0)}, DISC_NOT_READ),
        (
            {"disc_asked": ("", 9), "disc_now": ("", 9), "disc_being_read": True},
            DISC_NOT_READ,
        ),
    ],
)
def test_what_stops_a_start_that_has_been_answered(
    change: dict[str, Any], why: str
) -> None:
    assert why_not_start_now(**{**_SAME, **change}) == why


@given(
    st.booleans(),
    st.tuples(st.text(max_size=8), st.text(max_size=8)),
    st.tuples(st.text(max_size=8), st.text(max_size=8)),
    st.tuples(st.text(max_size=8), st.integers()),
    st.tuples(st.text(max_size=8), st.integers()),
)
def test_a_running_rip_always_stops_it_and_nothing_raises(
    running: bool,
    asked: tuple[str, str],
    now: tuple[str, str],
    disc: tuple[str, int],
    later: tuple[str, int],
) -> None:
    why = why_not_start_now(
        rip_running=running,
        drive_asked=asked,
        drive_now=now,
        disc_asked=disc,
        disc_now=later,
    )
    assert (why == RIP_IS_RUNNING) == running
    if not running:
        # Never a changed disc under the old one's titles, nor a changed drive at the
        # old one's offset; and nothing that is as it was is refused.
        assert bool(why) == (disc != later or asked != now)


# --- the window ----------------------------------------------------------------


class _Start:
    """A known disc that went in, and what happens while a question is open."""

    def __init__(
        self, window: Any, rig: _Rig, box: str, patch: pytest.MonkeyPatch
    ) -> None:
        self.window = window
        self.rig = rig
        self.box = box
        self.answer = _YES
        self.meanwhile: Callable[[], object] = lambda: None
        self.asked = 0
        self.said: list[str] = []
        self.refused: list[str] = []
        patch.setattr(window._rip_progress, "append_log_line", self.said.append)
        patch.setattr(window, "_no_one_to_ask", lambda: "")

        def warning(_p: object, title: str, text: str, *_a: object) -> object:
            if title == "Read offset disagreement":
                self._open()
                return (
                    _YES if box == _THE_OFFSET_TAKEN else _NO
                )  # it goes on either way
            self.refused.append(f"{title}: {text}")
            return QMessageBox.StandardButton.Ok

        patch.setattr(message_boxes, "warning", warning)
        if box == "the last disc's repair":
            # Ended while the question was open, so nothing else holds the count.
            patch.setattr(
                window, "_a_new_rip_would_cost", lambda: None if self.asked else COST
            )
            patch.setattr(message_boxes, "question", lambda *_a: self._open())
        elif box == _THE_OFFSET_FILLED_IN:
            patch.setattr(message_boxes, "information", lambda *_a: self._open())
        elif box not in (_THE_OFFSET_KEPT, _THE_OFFSET_TAKEN):
            patch.setattr(
                window,
                "_confirm_known_overwrite",
                lambda params: params if self._open() == _YES else None,
            )

    def _open(self) -> object:
        """A box is on the screen: the app goes on, then the person answers."""
        self.asked += 1
        self.meanwhile()
        return self.answer

    def offset_of(self, drive: object) -> int | None:
        """The read offset saved for this drive."""
        held, self.rig.selected = self.rig.selected, drive  # type: ignore[assignment]
        value = self.window._selected_drive_offset().value
        self.rig.selected = held
        return value

    def press(self) -> None:
        assert self.window._rip_controls.press_start(), "floor: Start could be pressed"


COST = (False, (5,))
#: Another drive that has the first one's path now (`drive_watch.REPLACED`).
_TOOK_ITS_PLACE = dataclasses.replace(_UNLISTED, device=_PIONEER.device)
#: The three about the offset. They come first, and the rip goes on either way.
_THE_OFFSET_KEPT = "the drive's offset: No, keep the saved one"
_THE_OFFSET_TAKEN = "the drive's offset: Yes, take the list's"
_THE_OFFSET_FILLED_IN = "the drive had no offset, and the list's was filled in"
_DECLINABLE = ["the last disc's repair", "the album is already there"]
#: The other drive's own offset, which nothing asked about this one may touch.
_THE_OTHERS: int = 102


@pytest.fixture(
    params=[_THE_OFFSET_KEPT, _THE_OFFSET_TAKEN, _THE_OFFSET_FILLED_IN, *_DECLINABLE]
)
def start(
    request: pytest.FixtureRequest,
    make_window: Any,  # noqa: F811  # the fixture imported above
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> _Start:
    return _start(request.param, make_window, monkeypatch, tmp_path)


@pytest.fixture(params=_DECLINABLE)
def declinable(
    request: pytest.FixtureRequest,
    make_window: Any,  # noqa: F811  # the fixture imported above
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> _Start:
    """The boxes in which No means no rip."""
    return _start(request.param, make_window, monkeypatch, tmp_path)


def _start(
    box: str,
    make_window: Any,  # noqa: F811  # the fixture imported above
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> _Start:
    config = Config(
        drive_setup_prompted=True, rip_on_insert=True, output_dir=str(tmp_path)
    )
    window = make_window(config=dataclasses.replace(config))
    rig = _Rig(window, monkeypatch)
    # The rig's serial goes by the path alone; two drives can have the same path.
    monkeypatch.setattr(
        "platterpus.ui.main_window_drive.read_drive_identity",
        lambda path: (f"SN {path} {rig.selected is _TOOK_ITS_PLACE}", ""),
    )
    for other in (_UNLISTED, _TOOK_ITS_PLACE):
        rig.select(other)
        window._set_read_offset_override(_THE_OTHERS, OffsetSource.MANUAL)
    rig.select(_PIONEER)
    if box in (_THE_OFFSET_KEPT, _THE_OFFSET_TAKEN):
        window._set_read_offset_override(5, OffsetSource.OFFSET_FIND)
    elif box != _THE_OFFSET_FILLED_IN:
        window._set_read_offset_override(667, OffsetSource.ACCURATERIP_LIST)
    monkeypatch.setattr(window._drive_picker, "current_device", lambda: _PIONEER.device)
    _inserted_and_known(window)
    assert window._rip_on_insert_counting is not None, "floor: the count runs"
    return _Start(window, rig, box, monkeypatch)


def test_a_start_with_its_question_answered_starts_one_rip(start: _Start) -> None:
    start.press()
    assert start.asked == 1 and len(start.rig.started) == 1
    ripped_at = start.rig.started[0].read_offset_override
    assert ripped_at == start.offset_of(_PIONEER)
    assert ripped_at == (5 if start.box == _THE_OFFSET_KEPT else 667)
    assert start.refused == [] and START_IN_HAND not in start.said


def test_pressing_start_ends_the_countdown_for_the_same_disc(start: _Start) -> None:
    seen: list[object] = []
    start.meanwhile = lambda: (
        seen.append(start.window._rip_on_insert_counting),
        _run_out(start.window),
    )
    start.press()
    assert seen == [None], "the count was still running behind the question"
    assert len(start.rig.started) == 1


@pytest.mark.parametrize("answer", [_YES, _NO])
def test_a_second_start_is_refused_while_the_first_waits(
    declinable: _Start, answer: object
) -> None:
    start = declinable
    start.answer = answer
    start.meanwhile = start.press
    start.press()
    assert start.asked == 1, "the second Start asked nothing"
    assert start.said.count(START_IN_HAND) == 1
    assert len(start.rig.started) == (1 if answer == _YES else 0)
    # And the door is open again afterwards.
    start.meanwhile = lambda: None
    start.answer = _YES
    start.asked = 0
    start.press()
    assert start.rig.started


def test_no_rip_starts_while_an_earlier_read_is_being_stopped(start: _Start) -> None:
    """TASKS R532: Force stop kills by the ripper's name as well as by the drive, and
    the rip Start began a moment later went with it."""
    window = start.window
    window._a_stop_could_reach_a_new_rip = lambda: True
    start.press()
    assert start.rig.started == []
    assert [why for why in start.refused if DRIVE_BEING_FREED in why], start.refused
    window._a_stop_could_reach_a_new_rip = lambda: False
    start.press()
    assert len(start.rig.started) == 1, "and the door is open again"


def test_a_disc_that_goes_in_behind_the_question_waits_for_the_answer(
    declinable: _Start,
) -> None:
    start = declinable
    lines: list[str] = []

    def another_disc() -> None:
        _inserted_and_known(start.window)
        _run_out(start.window)
        lines.append(start.window._rip_on_insert_label.text())

    start.answer = _NO
    start.meanwhile = another_disc
    start.press()
    assert AFTER_THE_QUESTION in lines[0]
    assert start.rig.started == [] and START_IN_HAND not in start.said
    start.answer = _YES
    start.meanwhile = lambda: None
    _run_out(start.window)
    assert len(start.rig.started) == 1, "and then it starts by itself"


def _a_rip_began(start: _Start) -> None:
    start.window._rip_worker = SimpleNamespace()


def _another_drive(start: _Start) -> None:
    start.rig.select(_UNLISTED)


def _another_drive_took_its_place(start: _Start) -> None:
    start.rig.select(_TOOK_ITS_PLACE)


def _the_drive_went_away(start: _Start) -> None:
    start.rig.selected = None


def _another_disc(start: _Start) -> None:
    start.window._current_disc_id = "the next disc"


def _another_disc_with_no_id(start: _Start) -> None:
    start.window._current_num_tracks += 1


def _the_disc_came_out(start: _Start) -> None:
    start.window._reset_disc_view()


def _another_disc_was_read_and_matched(start: _Start) -> None:
    """All of it, as the rip on insert's tests have it: only its identity is new."""
    start.window._reset_disc_view()
    _inserted_and_known(start.window)
    start.window._current_disc_id = "the next disc"


def _the_tray_flickered(start: _Start) -> None:
    """The same disc is being read again; its ID is cleared first."""
    start.window._current_disc_id = ""


def _a_disc_with_no_id_is_read_again(start: _Start) -> None:
    start.window._disc_info_thread = SimpleNamespace(isRunning=lambda: True)


@pytest.mark.parametrize(
    ("change", "why"),
    [
        (_a_rip_began, RIP_IS_RUNNING),
        (_another_drive, DRIVE_CHANGED),
        (_another_drive_took_its_place, DRIVE_CHANGED),
        (_the_drive_went_away, DRIVE_CHANGED),
        (_another_disc, DISC_CHANGED),
        (_another_disc_with_no_id, DISC_CHANGED),
        (_another_disc_was_read_and_matched, DISC_CHANGED),
        (_the_disc_came_out, DISC_NOT_READ),
        (_the_tray_flickered, DISC_NOT_READ),
        (_a_disc_with_no_id_is_read_again, DISC_NOT_READ),
    ],
)
def test_what_changed_behind_the_question_stops_the_start_and_is_said(
    start: _Start, change: Callable[[_Start], None], why: str
) -> None:
    start.window._current_disc_id = "this disc"
    start.meanwhile = lambda: change(start)
    generation = start.window._rip_generation
    its_own = start.offset_of(_PIONEER)
    try:
        start.press()
        assert start.asked == 1
        assert start.rig.started == []
        assert start.refused == [f"Rip not started: {why}"]
        assert start.window._rip_generation == generation, "the last album is untouched"
        # Whatever was answered, it was about the first drive and before the change.
        for other in (_UNLISTED, _TOOK_ITS_PLACE):
            assert start.offset_of(other) == _THE_OTHERS
        if start.box != _THE_OFFSET_FILLED_IN:  # saved before its box opened
            assert start.offset_of(_PIONEER) == its_own
    finally:
        start.window._rip_worker = None
        start.window._disc_info_thread = None


# --- the code: nothing asks after the last look ---------------------------------


def _calls(function: object) -> list[tuple[int, str]]:
    """Every call in a method, with its line, as ``name`` or ``module.name``."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(function)))  # type: ignore[arg-type]
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            found.append((node.lineno, ast.unparse(node.func)))
    return sorted(found)


def test_no_question_comes_between_the_last_look_and_the_rip() -> None:
    """A box added below the look would open the same hole again."""
    calls = _calls(RipMixin._ask_and_start_rip)
    looks = [line for line, name in calls if name == "self._start_still_stands"]
    [begins] = [line for line, name in calls if name == "self._start_rip_worker"]
    asks = [
        line
        for line, name in calls
        if name.startswith("message_boxes.")
        or name in ("self._a_new_rip_may_start", "self._confirm_known_overwrite")
    ]
    assert len(asks) >= 6, "floor: the questions Start asks were found"
    assert max(asks) < max(looks) < begins
    # Nor between a look and a saved offset: that is for the drive selected THEN.
    [saves] = [line for line, name in calls if name == "self._set_read_offset_override"]
    asked = max(line for line in asks if line < saves)
    assert asked < max(line for line in looks if line < saves)


def test_only_start_and_the_one_retry_start_a_worker() -> None:
    """Every other way to a rip presses Start, so it goes through the door."""
    callers = []
    for path in sorted(_PACKAGE.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef):
                for inner in ast.walk(node):
                    if (
                        isinstance(inner, ast.Attribute)
                        and inner.attr in ("_start_rip_worker", "_ask_and_start_rip")
                        and isinstance(inner.ctx, ast.Load)
                    ):
                        callers.append((node.name, inner.attr))
    assert sorted(callers) == [
        ("_ask_and_start_rip", "_start_rip_worker"),
        ("_on_rip_finished", "_start_rip_worker"),  # the retry, under the same Start
        ("_on_rip_requested", "_ask_and_start_rip"),
    ]
