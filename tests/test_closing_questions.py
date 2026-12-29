"""What closing the window would stop is asked about, truly, before it is stopped.

Three questions end in the window closing: Quit, *Restart now?* after an update and
*Close now?* after an uninstall. Reviews of 0.7.144 before its release found each of
them silent about something: a repair (TASKS R489), a rip that rip on insert had begun
behind the open box (R495), the copies being made (R496). The family is **a close that
ends work nobody was told about**, so here every question is crossed with every kind of
work, both under way before it opens and begun while it is open.
"""

from __future__ import annotations

import ast
import dataclasses
import threading
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PySide6.QtWidgets import QMessageBox
from test_ctdb_repair_auto import repair_window  # noqa: F401  # a fixture
from test_per_drive_read_offset import _PIONEER, _Rig, make_window  # noqa: F401
from test_promised_repair import _Rip, rip  # noqa: F401  # a fixture
from test_rip_on_insert import _inserted_and_known, _run_out

from platterpus import derived_extras, exit_audit, hard_exit
from platterpus.adapters.cover_art import CoverArtResult
from platterpus.adapters.transcode import TranscodeResult
from platterpus.config import Config
from platterpus.cover_again import CoverPlan, Outcome
from platterpus.derived_extras import ExtrasResult
from platterpus.offset_config import OffsetSource
from platterpus.ui import main_window_remake, main_window_rip, message_boxes
from platterpus.workers import ShutdownDeadline

_YES = QMessageBox.StandardButton.Yes
_NO = QMessageBox.StandardButton.No


# --- the three questions, and what a close can stop -------------------------------


def _quit(window: Any, _tmp: Path) -> None:
    window._on_quit_requested()


def _restart_after_an_update(window: Any, tmp: Path) -> None:
    window._on_update_install_finished(True, str(tmp / "new.AppImage"))


def _close_after_an_uninstall(window: Any, _tmp: Path) -> None:
    window._on_uninstall_finished(True)


def _a_rip(of: _Rip) -> None:
    of.window._rip_thread = SimpleNamespace()


def _a_repair(of: _Rip) -> None:
    of.check_runs()


def _copies(of: _Rip) -> None:
    """An MP3 of each track is being made, and none has landed."""
    context = of.window._finished_rips[of.generation]
    of.window._finished_rips[of.generation] = dataclasses.replace(
        context, transcode_fmt="mp3"
    )
    of.window._post_rip_thread = SimpleNamespace(is_alive=lambda: True)
    of.window._post_rip_step_rip = {"_post_rip_thread": of.generation}


def _a_cover_asked_for_again(of: _Rip) -> None:
    """The first try got no answer, and the person pressed the button (R502)."""
    of.record.cover_art = _NO_ANSWER
    job = SimpleNamespace(
        cancel=lambda: None, writing=threading.Event(), outcome=None, album=None
    )
    of.window._cover_again_running = (of.generation, job)
    of.window._post_rip_thread = SimpleNamespace(
        is_alive=lambda: True, join=lambda *_a: None
    )
    of.window._post_rip_step_rip = {"_post_rip_thread": of.generation}


def _a_move(of: _Rip) -> None:
    of.window._library_move_thread = SimpleNamespace(
        is_alive=lambda: True, join=lambda *_a: None
    )
    of.window._post_rip_step_rip = {"_library_move_thread": of.generation}


_NO_ANSWER = CoverArtResult(mode="embed", found=False, reason="network", message="…")


class _Close:
    """The person's answers, and whether the window was closed."""

    def __init__(self, window: Any, patch: pytest.MonkeyPatch) -> None:
        import subprocess

        import platterpus.appimage_integration as ai

        self.boxes: list[tuple[str, object]] = []
        self.closed = 0
        self.answers = [_NO]
        self.meanwhile: Callable[[], object] = lambda: None
        patch.setattr(ai, "integrate", lambda *_a, **_k: None)
        patch.setattr(subprocess, "Popen", lambda *_a, **_k: None)
        patch.setattr(exit_audit, "finish", lambda *_a, **_k: None)
        patch.setattr(hard_exit, "exit_without_teardown", lambda *_a, **_k: None)
        patch.setattr(window, "close", self._close)
        patch.setattr(message_boxes, "question", self._question)

    def _close(self) -> None:
        self.closed += 1

    def _question(self, *args: object, **_named: object) -> object:
        self.boxes.append((str(args[2]), args[-1]))
        if len(self.boxes) == 1:
            self.meanwhile()
        return self.answers[min(len(self.boxes), len(self.answers)) - 1]


@pytest.fixture
def close(
    rip: _Rip,  # noqa: F811  # the fixture imported above
    monkeypatch: pytest.MonkeyPatch,
) -> Any:
    yield _Close(rip.window, monkeypatch)
    rip.window._rip_thread = None
    rip.window._post_rip_thread = None
    rip.window._library_move_thread = None
    rip.window._cover_again_running = None


_QUESTIONS = pytest.mark.parametrize(
    "ask", [_quit, _restart_after_an_update, _close_after_an_uninstall]
)
_WORK = pytest.mark.parametrize(
    ("begin", "named"),
    [
        (_a_rip, "a rip"),
        (_a_repair, "the last disc's repair"),
        (_copies, "the making of the last disc's MP3"),
        (_a_cover_asked_for_again, "the making of the last disc's cover art"),
        (_a_move, "the move of the last disc's folder to your library"),
    ],
)


@_QUESTIONS
@_WORK
def test_every_question_names_the_work_it_stops(
    rip: _Rip,  # noqa: F811
    close: _Close,
    tmp_path: Path,
    ask: Callable[[Any, Path], None],
    begin: Callable[[_Rip], None],
    named: str,
) -> None:
    ask(rip.window, tmp_path)
    assert not any("now stops" in text for text, _default in close.boxes)
    close.boxes.clear()
    close.closed = 0
    begin(rip)
    ask(rip.window, tmp_path)
    [(text, default)] = close.boxes
    assert f"now stops {named}." in text
    assert default == _NO, "Enter must not throw it away"
    assert close.closed == 0


@_QUESTIONS
@_WORK
@pytest.mark.parametrize("second", [_YES, _NO])
def test_a_yes_does_not_count_for_work_begun_while_the_box_was_open(
    rip: _Rip,  # noqa: F811
    close: _Close,
    tmp_path: Path,
    ask: Callable[[Any, Path], None],
    begin: Callable[[_Rip], None],
    named: str,
    second: object,
) -> None:
    """Quit asks nothing when there is nothing to stop, so its box is about a repair."""
    if ask is _quit:
        if begin is _a_repair:
            rip.window._rip_thread = SimpleNamespace()
        else:
            rip.check_runs()
    close.answers = [_YES, second]
    close.meanwhile = lambda: begin(rip)
    ask(rip.window, tmp_path)
    assert len(close.boxes) == 2, "it asked again"
    before, after = (text for text, _default in close.boxes)
    whose = named.replace("making of the last disc's", "making of its")
    whose = whose if ask is _quit else named
    assert whose not in before and whose in after
    assert close.boxes[1][1] == _NO
    assert close.closed == (second == _YES)


@_QUESTIONS
def test_work_that_ends_while_the_box_is_open_is_not_asked_about_again(
    rip: _Rip,  # noqa: F811
    close: _Close,
    tmp_path: Path,
    ask: Callable[[Any, Path], None],
) -> None:
    rip.check_runs()
    close.answers = [_YES]
    close.meanwhile = lambda: rip.check_runs(False)
    ask(rip.window, tmp_path)
    assert len(close.boxes) == 1 and close.closed == 1


def test_rip_on_insert_behind_the_restart_question_is_not_ended_unsaid(
    make_window: Any,  # noqa: F811  # the fixture imported above
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The reviewer's case, with the real countdown pressing the real Start."""
    window = make_window(
        config=Config(
            drive_setup_prompted=True, rip_on_insert=True, output_dir=str(tmp_path)
        )
    )
    rig = _Rig(window, monkeypatch)
    rig.select(_PIONEER)
    window._set_read_offset_override(667, OffsetSource.ACCURATERIP_LIST)
    monkeypatch.setattr(window._drive_picker, "current_device", lambda: _PIONEER.device)
    began: list[object] = []

    def start_rip_worker(params: object) -> None:
        began.append(params)
        window._rip_thread = SimpleNamespace()

    monkeypatch.setattr(window, "_start_rip_worker", start_rip_worker)

    def a_disc_goes_in() -> None:
        _inserted_and_known(window)
        _run_out(window)

    close = _Close(window, monkeypatch)
    close.answers = [_YES, _NO]
    close.meanwhile = a_disc_goes_in
    try:
        _restart_after_an_update(window, tmp_path)
        assert len(began) == 1, "floor: the count began a rip"
        named = ["now stops a rip" in text for text, _default in close.boxes]
        assert named == [False, True] and close.closed == 0
    finally:
        window._rip_thread = None


@pytest.mark.parametrize(
    ("begin", "named"),
    [
        (_copies, "a rip and the making of the last disc's MP3."),
        (_a_move, "a rip and the move of the last disc's folder to your library."),
    ],
)
def test_the_last_disc_is_still_named_once_the_next_rip_has_begun(
    rip: _Rip,  # noqa: F811
    close: _Close,
    begin: Callable[[_Rip], None],
    named: str,
) -> None:
    """Its thread goes on by design, and only the newest rip was asked about (R500)."""
    begin(rip)
    rip.next_rip()
    _a_rip(rip)
    assert rip.window._closing_would_stop("Quitting").startswith(
        f"Quitting now stops {named}"
    )


def test_all_of_it_is_named_at_once(rip: _Rip, close: _Close) -> None:  # noqa: F811
    _a_rip(rip)
    _a_repair(rip)
    _copies(rip)
    text = rip.window._closing_would_stop("Quitting")
    assert text.startswith(
        "Quitting now stops a rip, the last disc's repair and the making of its MP3."
    )
    assert "its log is finished" in text and "Check an old rip" in text
    assert "wait until the lines in the log view say they are done" in text


def test_after_an_uninstall_the_advice_is_not_in_the_app_that_is_gone(
    rip: _Rip,  # noqa: F811
    close: _Close,
    tmp_path: Path,
) -> None:
    """It said *choose File → Check an old rip…* of an app just removed (R497)."""
    _a_repair(rip)
    for ask in (_quit, _restart_after_an_update, _close_after_an_uninstall):
        ask(rip.window, tmp_path)
    advice = ["File →" in text for text, _default in close.boxes]
    assert advice == [True, True, False]
    assert "keep this window open" in close.boxes[2][0]


# --- which files are still being made (TASKS R496) --------------------------------


_COVER = CoverPlan(mode="embed", embed=True, save_file=False)
_MADE = TranscodeResult(transcoded=1)
_RAN = ExtrasResult()
_LANDED = object()


@pytest.mark.parametrize(
    ("fmt", "settings", "cover", "landed", "names"),
    [
        # The default settings: the HDCD check runs on for a while, and a close loses
        # nothing the person asked for, so nothing is asked.
        ("", {}, None, {}, ()),
        ("mp3", {}, None, {}, ("MP3",)),
        ("mp3", {}, _COVER, {}, ("cover art", "MP3")),
        ("mp3", {}, _COVER, {"cover_art": _LANDED}, ("MP3",)),
        ("mp3", {}, None, {"transcode": _MADE}, ()),
        ("", {"extra_output_formats": "opus"}, None, {}, ("Opus",)),
        (
            "",
            {"extra_output_formats": "opus"},
            None,
            {"derived_extras": _RAN},
            (),
        ),
    ],
)
def test_only_what_has_not_landed_yet_is_named(
    rip: _Rip,  # noqa: F811
    close: _Close,
    fmt: str,
    settings: dict[str, Any],
    cover: CoverPlan | None,
    landed: dict[str, object],
    names: tuple[str, ...],
) -> None:
    window = rip.window
    window._finished_rips[rip.generation] = dataclasses.replace(
        window._finished_rips[rip.generation],
        transcode_fmt=fmt,
        cover_plan=cover,
        extras_plan=derived_extras.plan_from_config(Config(**settings), "kept"),
    )
    for name, value in landed.items():
        setattr(rip.record, name, value)
    assert window._files_being_made() == (), "floor: nothing is running"
    window._post_rip_thread = SimpleNamespace(is_alive=lambda: True)
    assert window._files_being_made() == names
    assert bool(window._closing_would_stop("Quitting")) == bool(names)


@pytest.mark.parametrize("next_rip_began", [False, True])
def test_closing_while_the_copies_are_made_again_is_asked_and_said(
    rip: _Rip,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    next_rip_began: bool,
) -> None:
    """The reviewer's case, with the real re-make on its real thread, and a real close.

    The repair had landed, so the album read as repaired; the MP3s were being made
    again, and Quit ended that without a question or a word."""
    window = rip.window
    go = threading.Event()

    def slow(*_args: object, **_named: object) -> TranscodeResult:
        go.wait(20)
        return TranscodeResult(transcoded=1)

    monkeypatch.setattr(main_window_remake, "transcode_files", slow)
    window._finished_rips[rip.generation] = dataclasses.replace(
        window._finished_rips[rip.generation], transcode_fmt="mp3", flac_verify=False
    )
    rip.record.ctdb = rip.disc.result
    try:
        window._rerun_after_masters_changed(rip.generation, "the repaired FLAC")
        if next_rip_began:
            rip.next_rip()
        assert "making of the last disc's MP3" in window._closing_would_stop("Quitting")
        window.close()
        told = [line for line in rip.said if "closed while it was making" in line]
        assert len(told) == 1 and "making the MP3 of" in told[0]
        assert f"of “{rip.disc.paths[0].parent.name}”" in told[0]
        assert "make new ones from the album's FLAC files, or rip" in told[0]
        assert rip.recorded.count("copies.cut_short") == 1
    finally:
        go.set()


_PICARD = "add the cover with a tag editor, such as MusicBrainz Picard"
_FROM_FLAC = "make new ones from the album's FLAC files"


@pytest.mark.parametrize(
    ("fmt", "advice"),
    [("", _PICARD), ("mp3", f"{_FROM_FLAC} and {_PICARD}")],
)
def test_what_helps_after_a_close_is_something_that_can_help(
    rip: _Rip,  # noqa: F811
    fmt: str,
    advice: str,
) -> None:
    """With the default settings only the cover is cut short, and the advice was to
    make a new one from the FLACs, which do not have it (R501)."""
    window = rip.window
    window._finished_rips[rip.generation] = dataclasses.replace(
        window._finished_rips[rip.generation], transcode_fmt=fmt, cover_plan=_COVER
    )
    window._post_rip_thread = SimpleNamespace(is_alive=lambda: True)
    try:
        window._tell_files_cut_short(ShutdownDeadline())
    finally:
        window._post_rip_thread = None
    [told] = [line for line in rip.said if "closed while it was making" in line]
    assert f"What you can do: {advice}, or rip the disc again." in told


_STOPPED = Outcome("Platterpus was closing", "warn", ask_again=True)
_NOTHING_TO_ADD = Outcome("The album has a cover", "ok", ask_again=False)


@pytest.mark.parametrize(
    ("outcome", "said"), [(None, True), (_STOPPED, True), (_NOTHING_TO_ADD, False)]
)
def test_a_close_ends_a_cover_asked_for_again_and_says_so(
    rip: _Rip,  # noqa: F811
    outcome: Outcome | None,
    said: bool,
) -> None:
    """A real close, once; its button does not come back with the next start."""
    _a_cover_asked_for_again(rip)
    rip.window._cover_again_running[1].outcome = outcome
    try:
        rip.window.close()
    finally:
        rip.window._post_rip_thread = None
    if not said:
        assert "copies.cut_short" not in rip.recorded
        return
    [told] = [line for line in rip.said if "closed while it was making" in line]
    assert "making the cover art of" in told and _PICARD in told
    assert rip.recorded.count("copies.cut_short") == 1


def test_a_close_in_the_middle_of_a_move_to_the_library_is_said(
    rip: _Rip,  # noqa: F811
) -> None:
    _a_move(rip)
    try:
        rip.window.close()
    finally:
        rip.window._library_move_thread = None
    [told] = [line for line in rip.said if "closed while it was moving" in line]
    assert "that copy is whole" in told and "the output folder has all of it" in told
    assert rip.window._library_move_stop.is_set(), "the copy was told to stop"
    assert rip.recorded.count("library.move_cut_short") == 1


@pytest.mark.parametrize("answer_on_its_way", [False, True])
def test_a_close_with_nothing_being_made_says_nothing(
    rip: _Rip,  # noqa: F811
    answer_on_its_way: bool,
) -> None:
    """The copies can be finished, and only their answer not heard of yet."""
    if answer_on_its_way:
        _copies(rip)
        rip.window._post_rip_thread = SimpleNamespace(is_alive=lambda: False)
        rip.window._post_rip_step_started("_post_rip_thread")
        assert rip.window._files_being_made() == ("MP3",), "floor"
    rip.window.close()
    assert "copies.cut_short" not in rip.recorded
    assert "library.move_cut_short" not in rip.recorded


# --- the sweep --------------------------------------------------------------------


def test_every_close_of_the_window_is_accounted_for() -> None:
    """Each place our own code closes the main window asks, and asks through the one
    way that looks again after the answer."""
    asks = {"_ask_before_closing", "_confirm_close_mid_work"}
    package = Path(main_window_rip.__file__).parents[1]
    closes: dict[str, bool] = {}
    looks: set[str] = set()
    for path in sorted(package.glob("ui/main_window*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if not isinstance(node, ast.FunctionDef):
                continue
            called = {
                ast.unparse(inner.func).removeprefix("self.")
                for inner in ast.walk(node)
                if isinstance(inner, ast.Call)
            }
            if "close" in called:
                closes[node.name] = bool(called & asks)
            if "_closing_would_stop" in called:
                looks.add(node.name)
    assert closes == {
        "_on_quit_requested": True,
        "_on_update_install_finished": True,
        "_on_uninstall_finished": True,
    }
    assert looks == {"_ask_before_closing", "_confirm_close_mid_work"}
    # And the app's own, which no person is asked about: a signal to stop.
    app = ast.parse((package / "app.py").read_text(encoding="utf-8"))
    calls = [ast.unparse(n.func) for n in ast.walk(app) if isinstance(n, ast.Call)]
    assert calls.count("window.close") == 1
