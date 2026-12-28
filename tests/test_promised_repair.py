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
import inspect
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

from platterpus import diagnostics
from platterpus.config import Config
from platterpus.ctdb.repair_promise import tracks_left_to_the_repair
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


def test_a_scripted_run_is_never_stopped_by_the_question(
    rip: _Rip, asked: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    rip.check_runs()
    monkeypatch.setattr(rip.window, "_no_one_to_ask", lambda: "a test is running")
    assert rip.window._a_new_rip_may_start()
    assert asked == []


def test_a_repair_being_made_is_asked_about_only_when_copies_depend_on_it(
    rip: _Rip, asked: list[str]
) -> None:
    rip.window._ctdb_repair_generation = rip.generation
    context = rip.window._finished_rips[rip.generation]
    for fmt, questions in (("", 0), ("mp3", 1)):
        rip.window._finished_rips[rip.generation] = dataclasses.replace(
            context, transcode_fmt=fmt, extras_plan=None
        )
        rip.window._a_new_rip_may_start()
        assert len(asked) == questions
    assert "It goes on either way" in asked[0]
    rip.window._ctdb_repair_generation = None


def test_start_asks_before_it_touches_the_last_album() -> None:
    """The question is worth nothing after the pane is cleared and the album sealed."""
    source = inspect.getsource(main_window_rip.RipMixin._on_rip_requested)
    asks = source.index("self._a_new_rip_may_start()")
    assert asks < source.index("self._rip_progress.clear()")
    assert asks < source.index("self._seal_superseded_post_rip_work()")


def test_closing_the_app_names_the_repair_as_work_in_flight(rip: _Rip) -> None:
    rip.check_runs()
    assert rip.window._work_in_flight() == "the last disc's repair"
    rip.check_runs(False)
    assert rip.window._work_in_flight() == ""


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
