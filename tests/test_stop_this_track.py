# SPDX-License-Identifier: GPL-3.0-only
"""*Stop this track* (TASKS R49) on cyanrip ``.39`` rebuilt's ``--stop-track-file``.

The owner's word of 2026-12-16 (*"use the new per-track stop option"*), on the
fork's round 46 lap 3 S4 (their US-76). Held here, layer by layer:

* the gate: the builds sent the option are exactly those whose filed provider
  contract lists it, read from the contracts, never typed;
* the argv chokepoint: the path's checks (absolute, no control characters,
  bounded), a bad path raised, never dropped, and every app rip's argv still
  passing ``assert_metadata_lookup_disabled``;
* the rip's stop file: made empty, a request added (never creating the file, so a
  request after the rip leaves nothing behind), removed when the rip ends;
* the worker: the file handed to every pass, the window told whether the pass
  took it, cyanrip's own words for what the stop did, and a stopped track kept
  out of the securing pass;
* the control: 44 px, a mnemonic and no bare key, greyed out with its reason;
* the window's write, off the GUI thread, and the two script verbs.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Final

import pytest
from PySide6.QtWidgets import QApplication
from test_argv_surface_agreement import contract_flags
from test_rip_worker import _FakeBackend, _FakeHandle, _params

from platterpus import stop_track
from platterpus.adapters.cyanrip_backend import (
    CyanripImpl,
    assert_metadata_lookup_disabled,
)
from platterpus.adapters.rip_backend import RipError
from platterpus.adapters.stop_track_file_args import (
    STOP_TRACK_FILE_FLAG,
    stop_track_file_args_for_build,
    stop_track_file_problem,
)
from platterpus.config import Config
from platterpus.deps import fork_source
from platterpus.parsers.cyanrip_log import parse_cyanrip_log
from platterpus.securing_pass import SecuringPlan
from platterpus.ui.accessibility import COMMIT_HEIGHT_PX
from platterpus.ui.main_window_stop_track import StopTrackWriter, said_sentence
from platterpus.ui.rip_controls import RipControls
from platterpus.uiscript.report import Outcome
from platterpus.uiscript.stop_track_verbs import StopTrackVerbsMixin
from platterpus.workers.rip_worker import RipWorker

_ARTIFACTS: Final[Path] = (
    Path(__file__).resolve().parent.parent / "docs/handshake/inbound/artifacts"
)
_TAG_38: Final[str] = "platterpus-fork-g6366c07"
_TAG_39: Final[str] = "platterpus-fork-gb01dfff"
_CONTRACTS: Final[dict[str, str]] = {
    "platterpus-fork-ga815ed3": "round-44-lap-05-provider-contract-g01fbb78.md",
    _TAG_38: "round-45-lap-09-provider-contract-g43349d5.md",
    _TAG_39: "round-46-lap-03-provider-contract-g8e710b4.md",
}
#: S5 and S7's lines, as the fork's lap 3 gives them.
_DONE_STOPPED: Final[str] = (
    "Done; (stopped on request during read 4, after 3 whole reads; at most 2 reads "
    "agreed; kept B664A115, read 2 times; last whole read 2FFECF45, not kept)"
)
_NOT_WHOLE: Final[str] = (
    "Track 3 not read whole: stopped on request before a whole read finished"
)
_PATH: Final[str] = "/home/user/Music/platterpus-stop-track-20270115T080000Z.txt"


# --- the gate and the chokepoint ---------------------------------------------------


def test_the_set_is_the_builds_whose_contract_lists_the_flag() -> None:
    listing = {
        tag
        for tag, name in _CONTRACTS.items()
        if STOP_TRACK_FILE_FLAG in contract_flags(_ARTIFACTS / name)
    }
    assert listing == {_TAG_39}, "floor: .39 rebuilt's contract lists it, .38's not"
    assert fork_source.BUILD_TAGS_ACCEPTING_STOP_TRACK_FILE == listing
    assert fork_source.accepts_stop_track_file(_TAG_39 + "-dirty")
    for tag in (_TAG_38, "release", "", "platterpus-fork-gab41c79"):
        assert not fork_source.accepts_stop_track_file(tag), tag


@pytest.mark.parametrize(
    ("path", "word"),
    [
        ("", "empty"),
        ("platterpus-stop-track.txt", "relative"),
        ("/music/stop\nfile.txt", "control"),
        ("/music/stop\x00file.txt", "control"),
        ("/" + "x" * 4096, "longer"),
    ],
)
def test_a_path_the_ripper_could_not_use_is_named(path: str, word: str) -> None:
    assert word in stop_track_file_problem(path)


def test_the_argv_carries_the_file_only_to_a_build_that_lists_it() -> None:
    def argv(tag: str, path: str) -> list[str]:
        return CyanripImpl(binary_path="cyanrip")._build_rip_argv(
            "/dev/sr0",
            unknown=False,
            cover_art="",
            max_retries=5,
            read_offset_override=667,
            ripper_build_tag=tag,
            stop_track_file=path,
        )

    sent = argv(_TAG_39, _PATH)
    assert sent[sent.index(STOP_TRACK_FILE_FLAG) + 1] == _PATH
    assert_metadata_lookup_disabled(sent)  # every app rip's chokepoint, still
    assert STOP_TRACK_FILE_FLAG not in argv(_TAG_38, _PATH)
    assert STOP_TRACK_FILE_FLAG not in argv(_TAG_39, "")  # none asked for
    with pytest.raises(RipError, match="relative"):
        argv(_TAG_39, "stop.txt")  # refused whatever the build, never dropped
    with pytest.raises(RipError):
        stop_track_file_args_for_build(_TAG_38, "stop\n.txt")


# --- the rip's stop file ------------------------------------------------------------


def test_the_file_is_made_empty_asked_into_and_never_recreated(tmp_path: Path) -> None:
    path, problem = stop_track.create_stop_file(tmp_path)
    assert problem == "" and path is not None
    assert path.is_absolute() and path.parent == tmp_path.resolve()
    assert path.name.startswith(stop_track.STOP_FILE_PREFIX)
    assert path.read_text(encoding="ascii") == ""  # names no track: go on
    assert stop_track.request_stop(path, 18) == ""
    assert stop_track.request_stop(path, 3) == ""
    # Every track stopped stays named; `12` names 12 and not 1 or 2 (their S4).
    assert path.read_text(encoding="ascii").split() == ["18", "3"]
    assert "1 to 99" in stop_track.request_stop(path, 0)
    assert "1 to 99" in stop_track.request_stop(path, 100)
    stop_track.remove_stop_file(path)
    assert not path.exists()
    # A request that lands after the rip ends leaves nothing behind.
    assert "ended" in stop_track.request_stop(path, 18)
    assert not path.exists()


def test_a_folder_that_cannot_hold_it_is_said(tmp_path: Path) -> None:
    missing = tmp_path / "not-there"
    path, problem = stop_track.create_stop_file(missing)
    assert path is None and "could not create" in problem


def test_what_the_stop_did_is_read_in_cyanrips_own_line() -> None:
    assert stop_track.stop_said(_DONE_STOPPED, 2) == (2, _DONE_STOPPED)
    assert stop_track.stop_said(_DONE_STOPPED, 0) is None  # no track named yet
    assert stop_track.stop_said(_NOT_WHOLE, 7) == (3, _NOT_WHOLE)
    for other in (
        "Done; (repeat limit of 3 reads reached; at most 2 reads agreed)",
        "Track 3 read with errors.",
        "  Secure re-read:  did NOT converge after 3 reads (stopped on request)",
    ):
        assert stop_track.stop_said(other, 2) is None, other
    assert (
        stop_track.stop_track_file_sent(("cyanrip", "-N", STOP_TRACK_FILE_FLAG, _PATH))
        == _PATH
    )
    assert stop_track.stop_track_file_sent(("cyanrip", "-N")) == ""


# --- the worker -------------------------------------------------------------------


def test_the_worker_hands_every_pass_the_file_and_says_what_the_stop_did(
    qapp: QApplication, tmp_path: Path
) -> None:
    handle = _FakeHandle(
        lines=[
            "Ripping track 2, progress - 10.00%",
            _DONE_STOPPED,
            "Track 2 read with errors.",
            _NOT_WHOLE,
        ],
        exit_code=0,
    )
    backend = _FakeBackend(handle=handle)
    worker = RipWorker(backend, _params(tmp_path))
    ready: list[tuple[str, str]] = []
    stopped: list[tuple[int, str]] = []
    worker.stop_track_ready.connect(lambda path, why: ready.append((path, why)))
    worker.track_stopped_on_request.connect(lambda n, said: stopped.append((n, said)))

    def spawned(call: dict[str, object]) -> None:
        # The real handle's argv is what the backend built for a build that
        # lists the option; this stand-in says so the same way.
        handle.argv = ("cyanrip", STOP_TRACK_FILE_FLAG, str(call["stop_track_file"]))

    backend.rip_side_effect = spawned
    worker.start_rip()

    sent = backend.rip_calls[0]["stop_track_file"]
    assert isinstance(sent, str) and Path(sent).is_absolute()
    assert Path(sent).parent == tmp_path.resolve()
    assert ready == [(sent, "")]
    assert stopped == [(2, _DONE_STOPPED), (3, _NOT_WHOLE)]
    assert not Path(sent).exists(), "the stop file outlived its rip"


def test_a_pass_not_handed_the_file_greys_the_control_out_with_why(
    qapp: QApplication, tmp_path: Path
) -> None:
    backend = _FakeBackend(handle=_FakeHandle(lines=["one"], exit_code=0))
    worker = RipWorker(backend, _params(tmp_path))
    ready: list[tuple[str, str]] = []
    worker.stop_track_ready.connect(lambda path, why: ready.append((path, why)))
    worker.start_rip()
    assert ready == [("", stop_track.NOT_THIS_BUILD)]


def test_a_stopped_track_is_not_read_again_by_the_securing_pass(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The person gave up on the track: the securing pass would read it for hours."""
    worker = RipWorker(_FakeBackend(), _params(tmp_path))
    log = parse_cyanrip_log(
        "cyanrip 0.9.4-rc3+platterpus.39 (platterpus-fork-gb01dfff)\n" + _NOT_WHOLE
    )
    plan = SecuringPlan(applies=True, tracks=(2, 3, 5), trigger="accuraterip")
    worker._stopped_on_request.add(5)  # seen on the stream, the `Done;` form
    lines: list[str] = []
    worker.log_line.connect(lines.append)
    narrowed = worker._without_stopped_tracks(plan, log)
    assert narrowed.tracks == (2,)
    assert narrowed.trigger == plan.trigger
    assert any("not re-reading track(s) 3, 5" in line for line in lines)
    # Floor: nothing stopped, nothing narrowed.
    fresh = RipWorker(_FakeBackend(), _params(tmp_path))
    assert fresh._without_stopped_tracks(plan, parse_cyanrip_log("")) is plan


# --- the control ---------------------------------------------------------------------


def test_the_control_commits_at_44_px_and_says_why_it_is_greyed_out(
    qapp: QApplication,
) -> None:
    controls = RipControls(
        Config(output_dir="/music", track_template="t", disc_template="d")
    )
    button = controls._stop_track_button
    assert button.minimumHeight() >= COMMIT_HEIGHT_PX
    assert "&" in button.text()  # Alt+K, never a bare key
    assert not button.isEnabled()
    assert controls.stop_track_why_not() == stop_track.NOT_RIPPING
    controls.set_rip_active(True)
    assert controls.stop_track_why_not() == stop_track.NOT_THIS_BUILD
    controls.set_stop_track(0, "")
    assert controls.stop_track_why_not() == stop_track.NO_TRACK_YET
    controls.set_stop_track(18, "")
    assert button.isEnabled() and controls.stop_track_number() == 18
    assert "Stop reading track 18" in button.toolTip()
    asked: list[bool] = []
    controls.stop_track_requested.connect(lambda: asked.append(True))
    button.click()
    assert asked == [True]
    controls.set_cancel_requested(True)
    assert not button.isEnabled() and controls.stop_track_number() == 0
    controls.set_rip_active(False)  # the next rip names its own track
    assert controls.stop_track_why_not() == stop_track.NOT_RIPPING


def test_the_request_is_written_off_the_gui_thread_and_answered(
    qapp: QApplication, tmp_path: Path, process_until: Any
) -> None:
    path, _ = stop_track.create_stop_file(tmp_path)
    assert path is not None
    writer = StopTrackWriter()
    answers: list[tuple[int, str]] = []
    writer.written.connect(lambda n, problem: answers.append((n, problem)))
    thread = writer.start(path, 18)
    assert process_until(lambda: bool(answers), timeout=5.0)
    thread.join(timeout=5.0)
    assert answers == [(18, "")]
    assert path.read_text(encoding="ascii").split() == ["18"]
    assert said_sentence(18, _NOT_WHOLE).startswith("ⓘ Track 18")  # never ⚠


# --- the verbs ---------------------------------------------------------------------


class _Step:
    def __init__(self, *args: str) -> None:
        self.args = list(args)
        self.source = "expect-stopped-on-request " + " ".join(args)
        self.line_no = 1
        self.verb = "expect-stopped-on-request"


class _Runner(StopTrackVerbsMixin):
    """The two methods the verb uses from the runner, and a record of outcomes."""

    def __init__(self, log_text: str) -> None:
        self.log = parse_cyanrip_log(log_text)
        self.recorded: list[tuple[Outcome, str]] = []

    def _record(
        self, step: object, outcome: Outcome, detail: str = "", **_: object
    ) -> None:
        self.recorded.append((outcome, detail))

    def _rip_log_from_disk(self, step: object) -> Any:
        return self.log


_FOOTER: Final[str] = "\nRip completed:  yes (0 of 18 tracks)\n"
_BANNER: Final[str] = "cyanrip 0.9.4-rc3+platterpus.39 (platterpus-fork-gb01dfff)\n"


def test_expect_stopped_on_request_reads_both_forms_and_asks_the_rip_finished() -> None:
    whole = (
        _BANNER
        + "Track 18 not read whole: stopped on request before a whole read finished"
        + _FOOTER
    )
    runner = _Runner(whole)
    runner._do_expect_stopped_on_request(_Step("18"))  # type: ignore[arg-type]  # a stand-in step
    assert runner.recorded[0][0] is Outcome.PASS
    assert "not read whole" in runner.recorded[0][1]
    # Another track: no stop on request in the log.
    runner._do_expect_stopped_on_request(_Step("17"))  # type: ignore[arg-type]  # a stand-in step
    assert runner.recorded[1][0] is Outcome.FAIL
    # The stop line with no footer: a record a kill cut short is not a finish.
    cut = _Runner(
        _BANNER
        + "Track 18 not read whole: stopped on request before a whole read finished\n"
    )
    cut._do_expect_stopped_on_request(_Step("18"))  # type: ignore[arg-type]  # a stand-in step
    assert cut.recorded[0][0] is Outcome.FAIL
    assert "did not finish" in cut.recorded[0][1]
