"""A repair the rip counted on is made, or the person is told that it was not.

From R468 a rip leaves a damaged track to CTDB's repair instead of reading it again.
Reviewing 0.7.144 before its release found ways for that repair never to be asked for,
each of them silent (TASKS R476, R477): the album pass ended with exit 1, as it does on
a damaged disc, and nothing runs after a failed rip; or the next disc was started before
the check after the rip had answered. The family is **every way the chance can go**, and
each case here ends in one sentence naming the track, and one diagnostic.
"""

from __future__ import annotations

import ast
import dataclasses
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PySide6.QtWidgets import QMessageBox
from test_ctdb_repair import _Disc
from test_ctdb_repair_auto import repair_window  # noqa: F401  # a fixture
from test_repair_first_in_a_rip import _Check, _finished, _promise
from test_rip_worker import _FakeBackend, _FakeHandle, _params
from test_rip_worker_verified_read import _ALBUM_PASS, _securing_pass, _single_read

from platterpus import cover_again, cue_emphasis, derived_extras, diagnostics
from platterpus.adapters.transcode import TranscodeResult
from platterpus.config import Config
from platterpus.ctdb.repair_promise import (
    REPAIR_ENDED_SINCE,
    tracks_left_to_the_repair,
)
from platterpus.ctdb.repair_types import refused
from platterpus.ctdb.verify import CtdbVerifyResult, Verdict
from platterpus.ui import main_window_rip, message_boxes
from platterpus.workers.ctdb_repair_worker import CtdbRepairOutcome
from platterpus.workers.rip_worker import RipWorker

_YES = QMessageBox.StandardButton.Yes
_NO = QMessageBox.StandardButton.No


# --- the promise: only when something will come after the rip -----------------


@pytest.mark.parametrize("album_exit", [0, 1])
def test_only_a_rip_that_ends_well_leaves_a_track_to_the_repair(
    tmp_path: Path, qapp: Any, album_exit: int
) -> None:
    """cyanrip exits 1 when the drive failed a read, and then nothing follows the rip."""
    backend = _FakeBackend(handle=_FakeHandle(lines=["ripping"], exit_code=album_exit))
    album_log = _ALBUM_PASS
    if album_exit:
        album_log = album_log.replace(
            "Track 1 ripped and encoded successfully!", "Track 1 read with errors."
        ).replace(
            "Ripping errors: 0\n",
            "Ripping errors: 3\nRip completed: yes (1 of 1 tracks)\n",
        )
        assert album_log != _ALBUM_PASS, "floor: the log says that a read failed"

    def writes(call: dict[str, Any]) -> None:
        pass_number = len(backend.rip_calls)
        folder = call["output_dir"] / "Artist" / "Album"
        folder.mkdir(parents=True, exist_ok=True)
        if pass_number > 1:
            backend.set_handle(_FakeHandle(lines=["ripping"], exit_code=0))
        text = {
            1: album_log,
            2: _securing_pass(("C96464AB", "4065BECC"), "4065BECC"),
        }.get(pass_number, _single_read("C96464AB", 200))
        (folder / "rip.log").write_text(text, encoding="utf-8")
        (folder / "01 - A.flac").write_bytes(b"PASS %d" % pass_number)

    backend.rip_side_effect = writes
    check = _Check(_promise(t1=True))
    worker = RipWorker(
        backend,
        _params(
            tmp_path,
            secure_rerip_matches=2,
            secure_rerip_dynamic=True,
            max_retries=5,
            disc_track_total=1,
        ),
        repair_first=check,
    )
    worker.start_rip()
    left = tracks_left_to_the_repair(worker.retried_tracks)
    if album_exit:
        assert left == () and len(backend.rip_calls) == 3, "the track was read again"
    else:
        assert left == (1,) and len(backend.rip_calls) == 2


# --- the ways it can go wrong after that --------------------------------------


class _Rip:
    """A finished album of which track 1 was left to the repair."""

    def __init__(self, window: Any, disc: _Disc, patch: pytest.MonkeyPatch) -> None:
        self.window = window
        self.disc = disc
        self.said: list[str] = []
        self.recorded: list[str] = []
        self.generation = _finished(window, disc)
        self.record = window._post_rip_record(self.generation)
        self.record.log_file = disc.paths[0].parent / "rip.log"
        self.record.launched.add("ctdb")
        patch.setattr(window._rip_progress, "append_log_line", self.said.append)
        patch.setattr(
            diagnostics, "record", lambda _s, code, *_a, **_k: self._note(code)
        )

    def _note(self, code: str) -> None:
        self.recorded.append(code)

    def check_runs(self, runs: bool = True) -> None:
        self.window._ctdb_thread = SimpleNamespace(
            is_alive=lambda: runs, join=lambda _seconds: None
        )

    def next_rip(self) -> None:
        """What Start does to the last album, in its own order."""
        self.window._seal_superseded_post_rip_work()
        self.window._rip_generation += 1
        self.window._open_post_rip_record()

    def told(self) -> str:
        """The one sentence about it, wherever it was shown."""
        shown = self.window._rip_progress._ctdb_repair_label.text()
        lines = [s for s in (*self.said, shown) if "not read again during the rip" in s]
        return "\n".join(dict.fromkeys(lines))


@pytest.fixture
def rip(
    tmp_path: Path,
    repair_window: Any,  # noqa: F811  # the fixture imported above
    monkeypatch: pytest.MonkeyPatch,
) -> _Rip:
    disc = _Disc(tmp_path, 41, {2 * 7000: 0x0101})
    return _Rip(repair_window(Config()), disc, monkeypatch)


def _no_check_was_started(rip: _Rip) -> None:
    rip.record.launched.discard("ctdb")
    rip.window._give_up_without_a_check()


def _the_check_crashed(rip: _Rip) -> None:
    rip.window._post_rip_step_started("_ctdb_thread")
    rip.window._on_post_rip_step_landed("_ctdb_thread")


def _the_next_disc_was_started(rip: _Rip) -> None:
    rip.check_runs()
    rip.next_rip()


def _the_next_disc_was_started_and_then_ctdb_answered(rip: _Rip) -> None:
    _the_next_disc_was_started(rip)
    rip.window._on_ctdb_verified(rip.generation, rip.disc.result)


def _the_window_closed(rip: _Rip) -> None:
    rip.check_runs()
    rip.window._land_ctdb_repair_on_close()


def _ctdb_could_not_be_reached(rip: _Rip) -> None:
    rip.window._on_ctdb_verified(
        rip.generation, CtdbVerifyResult(Verdict.LOOKUP_ERROR, message="offline")
    )


def _the_repair_was_refused_after_the_next_disc_was_started(rip: _Rip) -> None:
    """It was being made at Start, so nothing was given up then."""
    rip.window._ctdb_repair_generation = rip.generation
    rip.next_rip()
    assert rip.told() == "", "floor: it may still be made"
    declined = dataclasses.replace(rip.disc.result, repair=refused("a new reason"))
    rip.window._land_ctdb_repair(
        CtdbRepairOutcome(declined, cancelled=False), closing=False
    )


_WAYS: dict[Callable[[_Rip], None], str] = {
    _no_check_was_started: "no CTDB check ran after this rip",
    _the_check_crashed: "the CTDB check ended without an answer",
    _the_next_disc_was_started: "a newer rip started before the repair could run",
    _the_next_disc_was_started_and_then_ctdb_answered: "a newer rip started",
    _the_window_closed: "the app was closed before CTDB had answered",
    _ctdb_could_not_be_reached: "offline",
    _the_repair_was_refused_after_the_next_disc_was_started: "a new reason",
}


@pytest.mark.parametrize(
    "way",
    [
        _no_check_was_started,
        _the_check_crashed,
        _the_next_disc_was_started,
        _the_next_disc_was_started_and_then_ctdb_answered,
        _the_window_closed,
        _ctdb_could_not_be_reached,
        _the_repair_was_refused_after_the_next_disc_was_started,
    ],
)
def test_a_repair_that_will_not_be_made_is_said_once(
    rip: _Rip, way: Callable[[_Rip], None]
) -> None:
    way(rip)
    told = rip.told()
    assert told.count("not read again during the rip") == 1, told
    assert told.startswith("⚠ Track 1") and _WAYS[way] in told
    assert "Check an old rip" in told, "and what to do about it"
    assert rip.recorded.count("ctdb_repair.not_made_after_all") == 1


@pytest.mark.parametrize(
    "way",
    [
        _the_next_disc_was_started,
        _the_repair_was_refused_after_the_next_disc_was_started,
    ],
)
def test_a_track_of_an_album_no_longer_on_screen_is_named_with_its_album(
    rip: _Rip, way: Callable[[_Rip], None]
) -> None:
    """The next disc also has a track 1."""
    way(rip)
    assert f"Track 1 of “{rip.disc.paths[0].parent.name}” was" in rip.told()
    assert "pick that album's folder" in rip.told()


def test_an_album_with_nothing_left_to_a_repair_says_nothing(rip: _Rip) -> None:
    rip.record.retried_tracks = []
    for way in _WAYS:
        way(rip)
    assert rip.told() == ""
    assert "ctdb_repair.not_made_after_all" not in rip.recorded


# --- the question before the next rip -----------------------------------------


@pytest.fixture
def asked(rip: _Rip, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The questions put to the person, who says No to each."""
    questions: list[str] = []

    def question(_parent: object, _title: str, text: str, *_buttons: object) -> object:
        questions.append(text)
        return _NO

    monkeypatch.setattr(message_boxes, "question", question)
    monkeypatch.setattr(rip.window, "_no_one_to_ask", lambda: "")
    return questions


def test_the_next_rip_asks_first_and_no_leaves_the_repair_to_finish(
    rip: _Rip, asked: list[str]
) -> None:
    rip.check_runs()
    assert not rip.window._a_new_rip_may_start()
    assert len(asked) == 1 and "Track 1 of “" in asked[0]
    assert "If a new rip starts now it will not be" in asked[0]
    assert any("Not started" in line for line in rip.said)
    assert rip.told() == "", "it is still coming"


def test_yes_starts_it(
    rip: _Rip, asked: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    rip.check_runs()
    monkeypatch.setattr(message_boxes, "question", lambda *_a: _YES)
    assert rip.window._a_new_rip_may_start()


def test_nothing_is_asked_when_there_is_nothing_to_lose(
    rip: _Rip, asked: list[str]
) -> None:
    rip.check_runs(False)
    assert rip.window._a_new_rip_may_start(), "the check is over: no use waiting"
    rip.check_runs()
    rip.record.retried_tracks = []
    assert rip.window._a_new_rip_may_start(), "an ordinary check after a rip"
    assert asked == []


def test_a_yes_counts_only_for_what_was_asked(
    rip: _Rip, monkeypatch: pytest.MonkeyPatch
) -> None:
    """TASKS R490: the repair began while the question was open, and *Yes* had said
    that a repair not yet begun may be given up, not that MP3s may stay as they were."""
    context = rip.window._finished_rips[rip.generation]
    rip.window._finished_rips[rip.generation] = dataclasses.replace(
        context, transcode_fmt="mp3", extras_plan=None
    )
    rip.check_runs()
    questions: list[str] = []

    def question(_parent: object, _title: str, text: str, *_buttons: object) -> object:
        questions.append(text)
        rip.window._ctdb_repair_generation = rip.generation  # it begins now
        return _YES

    monkeypatch.setattr(rip.window, "_no_one_to_ask", lambda: "")
    monkeypatch.setattr(message_boxes, "question", question)
    try:
        assert rip.window._a_new_rip_may_start()
    finally:
        rip.window._ctdb_repair_generation = None
    assert len(questions) == 2, "asked again, once: the second Yes was for this"
    assert "it will not be" in questions[0] and "It goes on either way" in questions[1]


def test_a_no_says_what_has_happened_since(
    rip: _Rip, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The line said that the repair was still being worked on, when it had ended."""
    rip.check_runs()

    def question(*_a: object) -> object:
        rip.check_runs(False)
        return _NO

    monkeypatch.setattr(rip.window, "_no_one_to_ask", lambda: "")
    monkeypatch.setattr(message_boxes, "question", question)
    assert not rip.window._a_new_rip_may_start()
    assert [s for s in rip.said if "Not started" in s] == [REPAIR_ENDED_SINCE]


# --- nobody is there to ask (TASKS R488) ----------------------------------------


def _a_run_from_a_command(window: Any) -> None:
    """``--run-script`` or the saved *run at start* (``app.py`` sets this)."""
    window._unattended = True


def _a_run_in_the_console(window: Any) -> None:
    window._script_console = SimpleNamespace(runner=SimpleNamespace(running=True))


def _an_acceptance_session(window: Any) -> None:
    window._acceptance_layout = object()


@pytest.mark.parametrize(
    "run", [_a_run_from_a_command, _a_run_in_the_console, _an_acceptance_session]
)
def test_a_scripted_run_is_never_stopped_by_the_question(
    rip: _Rip,
    monkeypatch: pytest.MonkeyPatch,
    run: Callable[[Any], None],
) -> None:
    """On the window's own state. The first version of this test answered for
    ``_no_one_to_ask`` itself, so it passed while a run started from a command
    stopped at the question for good."""
    window = rip.window
    asked: list[object] = []
    monkeypatch.setattr(message_boxes, "question", lambda *_a: asked.append(_a) or _NO)
    rip.check_runs()
    before = {
        name: getattr(window, name)
        for name in ("_unattended", "_script_console", "_acceptance_layout")
    }
    with monkeypatch.context() as shown:
        shown.setattr(window, "isVisible", lambda: True)
        try:
            assert not window._a_new_rip_may_start(), "floor: a person is asked"
            assert len(asked) == 1
            run(window)
            assert window._a_new_rip_may_start()
            assert len(asked) == 1
        finally:
            for name, value in before.items():
                setattr(window, name, value)


# --- copies left as they were (TASKS R490) ---------------------------------------


@pytest.mark.parametrize("newer_rips", [0, 1, 2, 3])
@pytest.mark.parametrize(("fmt", "said"), [("", False), ("mp3", True)])
def test_copies_not_made_again_for_an_album_left_behind_are_said(
    rip: _Rip, fmt: str, said: bool, newer_rips: int
) -> None:
    """Only the log file knew: the album read as repaired, its MP3s did not hold it.
    With no newer rip, the window is closing, and then nobody was told either."""
    context = rip.window._finished_rips[rip.generation]
    rip.window._finished_rips[rip.generation] = dataclasses.replace(
        context, transcode_fmt=fmt, extras_plan=None
    )
    for _ in range(newer_rips):
        rip.next_rip()
    closing = newer_rips == 0
    rip.window._rerun_after_masters_changed(
        rip.generation, "the repaired FLAC", closing=closing
    )
    lines = [line for line in rip.said if "were not made again" in line]
    assert len(lines) == said and ("copies.not_made_again" in rip.recorded) == said
    if said:
        assert "(MP3)" in lines[0] and context.rip_dir.name in lines[0]
        assert "What you can do" in lines[0]
        assert ("Platterpus was closed first" in lines[0]) == closing


def _the_repair_landed(rip: _Rip, closing: bool) -> None:
    rip.window._rerun_after_masters_changed(
        rip.generation, "the repaired FLAC", closing=closing
    )


_MADE = TranscodeResult(transcoded=1)


def _the_cover_came(rip: _Rip, closing: bool) -> None:
    """A second try for the cover, which changes the FLACs too (TASKS R498)."""
    outcome = cover_again.Outcome("found", "ok", tracks_changed=True)
    rip.window._land_cover_again(rip.generation, outcome, closing=closing)


@pytest.mark.parametrize("landed", [_the_repair_landed, _the_cover_came])
@pytest.mark.parametrize("closing", [True, False])
@pytest.mark.parametrize(("fmt", "said"), [("", False), ("mp3", True)])
def test_with_the_default_settings_only_real_copies_are_spoken_of(
    rip: _Rip,
    landed: Callable[[_Rip, bool], None],
    closing: bool,
    fmt: str,
    said: bool,
) -> None:
    """The tests above plan no extras, and that hid it: by default a de-emphasised copy
    is asked for, so an album of FLACs only was said to have one (TASKS R492)."""
    context = rip.window._finished_rips[rip.generation]
    plan = derived_extras.plan_from_config(Config(), cue_emphasis.KEPT)
    assert plan.deemphasised_copy, "floor: the default asks for it"
    rip.window._finished_rips[rip.generation] = dataclasses.replace(
        context, transcode_fmt=fmt, extras_plan=plan
    )
    if not closing:
        rip.next_rip()
    rip.said.clear()
    landed(rip, closing)
    lines = [line for line in rip.said if "were not made again" in line]
    assert len(lines) == said
    if said:
        assert "(MP3)" in lines[0]


@pytest.mark.parametrize("closing", [True, False])
@pytest.mark.parametrize(
    ("fmt", "landed", "said"),
    [
        ("wav", _the_cover_came, False),
        ("mp3", _the_cover_came, True),
        ("wav", _the_repair_landed, True),
    ],
)
def test_a_late_cover_does_not_make_a_wav_old(
    rip: _Rip,
    fmt: str,
    landed: Callable[[_Rip, bool], None],
    said: bool,
    closing: bool,
) -> None:
    """A WAV holds no cover, so a new one would not either (TASKS R503)."""
    rip.window._finished_rips[rip.generation] = dataclasses.replace(
        rip.window._finished_rips[rip.generation], transcode_fmt=fmt
    )
    rip.record.transcode = _MADE
    if not closing:
        rip.next_rip()
    landed(rip, closing)
    assert any("were not made again" in line for line in rip.said) == said


_NO_FFMPEG = TranscodeResult(error="ffmpeg is missing")


@pytest.mark.parametrize(
    ("made", "said"),
    [
        (_MADE, True),
        (_NO_FFMPEG, False),
    ],
)
def test_a_copy_that_could_not_be_made_is_not_one_that_is_old(
    rip: _Rip, made: TranscodeResult, said: bool
) -> None:
    context = rip.window._finished_rips[rip.generation]
    rip.window._finished_rips[rip.generation] = dataclasses.replace(
        context, transcode_fmt="mp3"
    )
    rip.record.transcode = made
    rip.next_rip()
    _the_repair_landed(rip, False)
    assert any("were not made again" in line for line in rip.said) == said


@pytest.mark.parametrize(("fmt", "asked"), [("", False), ("mp3", True)])
def test_a_repair_being_made_costs_a_new_rip_only_real_copies(
    rip: _Rip, fmt: str, asked: bool
) -> None:
    """With FLACs only there was a question, and rip on insert waited, for nothing."""
    context = rip.window._finished_rips[rip.generation]
    rip.window._finished_rips[rip.generation] = dataclasses.replace(
        context,
        transcode_fmt=fmt,
        extras_plan=derived_extras.plan_from_config(Config(), cue_emphasis.KEPT),
    )
    rip.window._ctdb_repair_generation = rip.generation
    try:
        cost = rip.window._a_new_rip_would_cost()
    finally:
        rip.window._ctdb_repair_generation = None
    assert cost == ((True, ()) if asked else None)


# --- the pane describes one album ---------------------------------------------


def test_every_result_that_lands_late_is_held_off_the_newer_rips_pane() -> None:
    """CTDB's verdict on the last album was shown on the next one's pane: of the slots
    that take a rip's number and write to the pane, it alone never compared it."""
    tree = ast.parse(Path(main_window_rip.__file__).read_text(encoding="utf-8"))
    slots: dict[str, bool] = {}
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef) or not node.name.startswith("_on_"):
            continue
        if "generation" not in [arg.arg for arg in node.args.args]:
            continue
        names = {n.attr for n in ast.walk(node) if isinstance(n, ast.Attribute)}
        if names & {"_rip_progress", "_work_end"}:
            slots[node.name] = "_rip_generation" in names
    assert len(slots) >= 7, sorted(slots)
    assert [name for name, compares in slots.items() if not compares] == []


def test_the_last_albums_verdict_is_not_shown_on_the_next_ones_pane(
    rip: _Rip, monkeypatch: pytest.MonkeyPatch
) -> None:
    shown: list[object] = []
    monkeypatch.setattr(rip.window._rip_progress, "set_ctdb_result", shown.append)
    rip.next_rip()
    rip.window._on_ctdb_verified(
        rip.generation, CtdbVerifyResult(Verdict.NOT_IN_DATABASE)
    )
    assert shown == []
    assert rip.record.ctdb is not None, "and it is in its own album's record"
