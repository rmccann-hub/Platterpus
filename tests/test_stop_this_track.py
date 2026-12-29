# SPDX-License-Identifier: GPL-3.0-only
"""*Stop this track* (TASKS R49) on cyanrip ``.39`` rebuilt's ``--stop-track-file``.

The owner's word of 2026-12-16 (*"use the new per-track stop option"*), on the
fork's round 46 lap 3 S4 (their US-76). Held here, layer by layer:

* the gate: the builds sent the option are exactly those whose filed provider
  contract lists it, read from the contracts, never typed;
* the argv chokepoint: the path's checks (absolute, in no home folder, no
  control characters, bounded), a bad path raised, never dropped, and every app
  rip's argv still passing ``assert_metadata_lookup_disabled``;
* the rip's stop file: made empty in the system's temporary folder, never in a
  home (TASKS R392: cyanrip copies the path into the log it signs), a request
  added (never creating the file, so a request after the rip leaves nothing
  behind), removed when the rip ends;
* R392 end to end: every pass, album, securing and chase, run by a real program
  in its own folder, resolves the one file, and no word of any argv a rip
  builds names a home folder;
* the worker: the file handed to every pass, the window told whether the pass
  took it, cyanrip's own words for what the stop did, and a stopped track kept
  out of the securing pass;
* the control: 44 px, a mnemonic and no bare key, greyed out with its reason;
* the window's write, off the GUI thread, and the two script verbs.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any, Final

import pytest
from PySide6.QtWidgets import QApplication
from test_argv_surface_agreement import contract_flags
from test_rip_worker import _FakeBackend, _FakeHandle, _params
from test_rip_worker_verified_read import _ALBUM_PASS, _securing_pass, _single_read

from platterpus import stop_track
from platterpus.adapters.cyanrip_backend import (
    CyanripImpl,
    assert_metadata_lookup_disabled,
)
from platterpus.adapters.rip_backend import RipError, RipMetadata, TrackTag
from platterpus.adapters.stop_track_file_args import (
    STOP_TRACK_FILE_FLAG,
    stop_track_file_args_for_build,
    stop_track_file_problem,
)
from platterpus.config import Config
from platterpus.deps import fork_source
from platterpus.export_redaction import names_a_home, this_machines_homes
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
_TAG_40: Final[str] = "platterpus-fork-g9559c6f"
#: `.41`, round 48's build, approved by it, and `FORK_PIN` from its close.
_TAG_41: Final[str] = "platterpus-fork-g178ed48"
#: `.42`, round 49's build under review, released after round 48 closed.
_TAG_42: Final[str] = "platterpus-fork-g132256a"
_CONTRACTS: Final[dict[str, str]] = {
    "platterpus-fork-ga815ed3": "round-44-lap-05-provider-contract-g01fbb78.md",
    _TAG_38: "round-45-lap-09-provider-contract-g43349d5.md",
    _TAG_39: "round-46-lap-03-provider-contract-g8e710b4.md",
    _TAG_40: "round-47-lap-01-provider-contract-g4a7b8a6.md",
    _TAG_41: "round-48-lap-01-provider-contract-gb5be292.md",
    _TAG_42: "round-48-lap-09-provider-contract-g153d790.md",
}
#: S5 and S7's lines, as the fork's lap 3 gives them.
_DONE_STOPPED: Final[str] = (
    "Done; (stopped on request during read 4, after 3 whole reads; at most 2 reads "
    "agreed; kept B664A115, read 2 times; last whole read 2FFECF45, not kept)"
)
_NOT_WHOLE: Final[str] = (
    "Track 3 not read whole: stopped on request before a whole read finished"
)
#: Where a rip's stop file is made: the system's temporary folder (TASKS R392).
_PATH: Final[str] = "/tmp/platterpus-stop-track-20270115T080000Z-k3j2h1ab.txt"
#: Where 0.7.138 made it: the rips folder, in the home, so the signed log named it.
_HOME_PATH: Final[str] = "/home/user/Music/platterpus-stop-track-20270115T080000Z.txt"
#: The banner of `.39` rebuilt, the build that lists the option.
_BANNER_39: Final[str] = "cyanrip 0.9.4-rc3+platterpus.39 (platterpus-fork-gb01dfff)"


# --- the gate and the chokepoint ---------------------------------------------------


def test_the_set_is_the_builds_whose_contract_lists_the_flag() -> None:
    listing = {
        tag
        for tag, name in _CONTRACTS.items()
        if STOP_TRACK_FILE_FLAG in contract_flags(_ARTIFACTS / name)
    }
    assert listing == {_TAG_39, _TAG_40, _TAG_41, _TAG_42}, (
        "floor: .39 rebuilt's lists it, .38's not"
    )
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
        # R392: cyanrip copies the path into the log it signs. Each shape the
        # export would replace, so the check and the export cannot disagree.
        (_HOME_PATH, "home folder"),
        ("/var/home/user/Music/stop.txt", "home folder"),
        ("/Users/user/Music/stop.txt", "home folder"),
    ],
)
def test_a_path_the_ripper_could_not_use_is_named(path: str, word: str) -> None:
    assert word in stop_track_file_problem(path)
    assert stop_track_file_problem(_PATH) == ""  # floor: the rip's own path passes


def test_this_machines_own_home_is_refused_even_off_the_usual_shape() -> None:
    """A home outside `/home` (`/root`, a custom `$HOME`): the export's exact match."""
    path = "/srv/people/ann/rips/platterpus-stop-track.txt"
    assert stop_track_file_problem(path) == "", "floor: not a home by its shape"
    assert "home folder" in stop_track_file_problem(path, ["/srv/people/ann"])
    assert names_a_home(path, homes=["/srv/people/ann"])  # the export's own answer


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
    # R392: a home folder is refused at the chokepoint, whatever the build.
    for tag in (_TAG_39, _TAG_38):
        with pytest.raises(RipError, match="home folder"):
            argv(tag, _HOME_PATH)


def test_the_chokepoint_reads_this_machines_home(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The builder asks with `this_machines_homes()`, not the shape alone."""
    monkeypatch.setenv("HOME", "/srv/people/ann")
    inside = "/srv/people/ann/rips/platterpus-stop-track.txt"
    with pytest.raises(RipError, match="home folder"):
        stop_track_file_args_for_build(_TAG_39, inside)
    assert stop_track_file_args_for_build(_TAG_39, _PATH) == [
        STOP_TRACK_FILE_FLAG,
        _PATH,
    ]


# --- the rip's stop file ------------------------------------------------------------


def test_the_file_is_made_empty_asked_into_and_never_recreated(tmp_path: Path) -> None:
    path, problem = stop_track.create_stop_file(tmp_path)
    assert problem == "" and path is not None
    assert path.is_absolute() and path.parent == tmp_path.resolve()
    assert path.name.startswith(stop_track.STOP_FILE_PREFIX)
    assert path.suffix == ".txt"
    assert path.stat().st_mode & 0o077 == 0, "readable by this user only"
    again, _ = stop_track.create_stop_file(tmp_path)
    assert again is not None and again != path, "two rips never share one file"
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


def test_the_file_is_in_the_temporary_folder_and_never_in_a_home(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R392: made where the securing pass and the chase run, refused in a home."""
    home = tmp_path / "home" / "ann"
    systemp = tmp_path / "systemp"
    (home / "tmp").mkdir(parents=True)
    systemp.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(tempfile, "tempdir", str(systemp))
    path, problem = stop_track.create_stop_file()
    assert problem == "" and path is not None
    assert path.parent == systemp.resolve() == stop_track.stop_file_folder().resolve()
    assert not names_a_home(str(path), homes=this_machines_homes())
    stop_track.remove_stop_file(path)
    # A temporary folder that is itself in the home (TMPDIR set to one): no file,
    # nothing made there, and why, in the words the chokepoint would have used.
    monkeypatch.setattr(tempfile, "tempdir", str(home / "tmp"))
    path, problem = stop_track.create_stop_file()
    assert path is None and "home folder" in problem
    assert list((home / "tmp").iterdir()) == []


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
    systemp = tmp_path / "systemp"
    systemp.mkdir()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(tempfile, "tempdir", str(systemp))
        worker.start_rip()

    sent = backend.rip_calls[0]["stop_track_file"]
    assert isinstance(sent, str) and Path(sent).is_absolute()
    # The system's temporary folder, never the rips folder (R392).
    assert Path(sent).parent == systemp.resolve()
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


def test_a_rip_with_no_stop_file_says_why_in_the_live_log(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R392: a temporary folder in a home gives no file; the rip goes on, says why."""
    home = tmp_path / "home" / "ann"
    (home / "tmp").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setattr(tempfile, "tempdir", str(home / "tmp"))
    backend = _FakeBackend(handle=_FakeHandle(lines=["one"], exit_code=0))
    worker = RipWorker(backend, _params(tmp_path))
    ready: list[tuple[str, str]] = []
    lines: list[str] = []
    worker.stop_track_ready.connect(lambda path, why: ready.append((path, why)))
    worker.log_line.connect(lines.append)
    worker.start_rip()
    assert backend.rip_calls[0]["stop_track_file"] == ""
    assert ready == [("", stop_track.NO_STOP_FILE)]
    said = [line for line in lines if line.startswith("[stop this track]")]
    assert len(said) == 1 and "home folder" in said[0], lines


def test_a_stopped_track_is_not_read_again_by_the_securing_pass(
    qapp: QApplication, tmp_path: Path
) -> None:
    """The person gave up on the track: the securing pass would read it for hours."""
    worker = RipWorker(_FakeBackend(), _params(tmp_path))
    log = parse_cyanrip_log(
        f"cyanrip 0.9.4-rc3+platterpus.39 (platterpus-fork-gb01dfff)\n{_NOT_WHOLE}\n"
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
    controls = RipControls(Config(output_dir="/music", track_template="t"))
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


# --- R392: no home folder in any argv, and one file from every pass's folder -------
#
# 0.7.138 made the stop file in the rips folder, and cyanrip copies its whole argv
# into the `Invoked as:` line of the log it signs, so every signed log named the
# home. The file now lives in the system's temporary folder. What holds it:


#: A stand-in for the host-exported wrapper, a REAL program, so each pass runs in
#: the folder the real backend's `Popen(cwd=…)` gives it and the stop file's path
#: is resolved by the kernel from there, as cyanrip resolves it in the container.
#: It records, per pass: the folder it ran in, the identity (device:inode) of the
#: file its `--stop-track-file` names from there, and its argv after argv[0]
#: (argv[0] is the host wrapper, which the container never sees: the rig's
#: `Invoked as:` names the container's binary, round 32's app log lines 310 and
#: 317). Then it writes the log that pass's position in the rip calls for. A
#: probe is not a pass: the `--verify-log <log>` after each rip names no codec,
#: runs in the app's own folder, reads a log and signs nothing, so it does nothing.
_SPAWN: Final[str] = r"""#!/bin/sh
case " $* " in *" -o "*) ;; *) exit 0 ;; esac
record="$PLATTERPUS_TEST_RECORD"
n=$(( $(find "$record" -name '*.where' | wc -l) ))
printf '%s\0' "$@" > "$record/$n.argv"
stop=""
prev=""
for word in "$@"; do
    if [ "$prev" = "--stop-track-file" ]; then stop="$word"; fi
    prev="$word"
done
seen=none
if [ -n "$stop" ] && [ -f "$stop" ]; then seen=$(stat -c %d:%i "$stop"); fi
printf '%s\n%s\n' "$(pwd -P)" "$seen" > "$record/$n.where"
case "$n" in 0) kind=album ;; 1) kind=securing ;; *) kind=single ;; esac
mkdir -p Artist/Album
cp "$PLATTERPUS_TEST_LOGS/$kind.log" "Artist/Album/$kind.log"
printf '%s' "$kind" > "Artist/Album/01 - A.flac"
echo ripping
"""


def test_every_pass_resolves_the_one_file_and_no_argv_names_a_home(
    qapp: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Album pass, securing pass, one chase read: the real backend, real spawns.

    The rips folder is in the home, as on the rig, so a stop file made there
    names the home (the floor below shows the check would catch it). Each pass
    runs in its own folder, the album pass in the rips folder and the others in
    temporary ones, and from each the path names the same file, the one the
    window writes to. No word of any argv names a home folder.
    """
    home = tmp_path / "home" / "ann"
    rips = home / "Music" / "rips"
    systemp = tmp_path / "systemp"
    record = tmp_path / "record"
    logs = tmp_path / "logs"
    for folder in (rips, systemp, record, logs):
        folder.mkdir(parents=True)
    (logs / "album.log").write_text(_ALBUM_PASS, encoding="utf-8")
    (logs / "securing.log").write_text(
        _securing_pass(("C96464AB", "4065BECC"), "4065BECC"), encoding="utf-8"
    )
    (logs / "single.log").write_text(_single_read("C96464AB", 200), encoding="utf-8")
    binary = tmp_path / "bin" / "cyanrip"
    binary.parent.mkdir()
    binary.write_text(_SPAWN, encoding="utf-8")
    binary.chmod(0o755)
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("PLATTERPUS_TEST_RECORD", str(record))
    monkeypatch.setenv("PLATTERPUS_TEST_LOGS", str(logs))
    monkeypatch.setattr(tempfile, "tempdir", str(systemp))
    homes = this_machines_homes()
    assert names_a_home(str(rips / "stop.txt"), homes=homes), (
        "floor: a stop file in the rips folder would name the home, so the check "
        "below can fail"
    )

    impl = CyanripImpl(binary_path=str(binary))
    monkeypatch.setattr(impl, "version", lambda: _BANNER_39)
    worker = RipWorker(
        impl,
        _params(
            rips,
            read_speed_mode="auto_ladder",
            secure_rerip_matches=2,
            secure_rerip_dynamic=True,
            max_retries=5,
        ),
    )
    ready: list[tuple[str, tuple[int, int] | None]] = []

    def on_ready(path: str, why: str) -> None:
        # Its identity while the rip holds it: the file the window writes to.
        st = os.stat(path) if path else None
        ready.append((path, (st.st_dev, st.st_ino) if st else None))

    worker.stop_track_ready.connect(on_ready)
    worker.start_rip()

    wheres = sorted(record.glob("*.where"), key=lambda p: int(p.stem))
    assert len(wheres) == 3, "floor: album, securing pass, one chase read"
    # First, the defect itself: every word every pass was handed, not only the
    # stop file's, checked as the export would check it.
    argvs = [
        argv.read_bytes().decode("utf-8").split("\0")[:-1]
        for argv in sorted(record.glob("*.argv"), key=lambda p: int(p.stem))
    ]
    assert len(argvs) == 3 and all(STOP_TRACK_FILE_FLAG in argv for argv in argvs)
    named = [word for argv in argvs for word in argv if names_a_home(word, homes=homes)]
    assert named == [], f"a rip argv names a home folder: {named}"
    passes = [where.read_text(encoding="utf-8").splitlines() for where in wheres]
    folders = [Path(folder) for folder, _seen in passes]
    assert folders[0] == rips.resolve(), "the album pass runs in the rips folder"
    assert len(set(folders)) == 3, "each pass runs in a folder of its own"
    for folder in folders[1:]:
        assert folder.parent == systemp.resolve(), "re-reads run in temporary folders"
    # One file, from every pass's own folder, and it is the window's.
    assert len(ready) == 3 and len({path for path, _ in ready}) == 1
    path, identity = ready[0]
    assert identity is not None and Path(path).parent == systemp.resolve()
    assert [seen for _folder, seen in passes] == [f"{identity[0]}:{identity[1]}"] * 3
    assert not Path(path).exists(), "the stop file outlived its rip"


#: Every build we gate a flag on (each fork build that takes `--consumer`, and the
#: ones that take `--stop-track-file`), an unknown build and stock cyanrip.
_SWEPT_BUILDS: Final[list[str]] = sorted(
    fork_source.BUILD_TAGS_ACCEPTING_CONSUMER_FLAG
    | fork_source.BUILD_TAGS_ACCEPTING_STOP_TRACK_FILE
    | {"", "release"}
)


def test_the_maximal_argv_sweep_covers_every_gated_build() -> None:
    """The sweep's floor: its population is computed, so an empty one would pass."""
    assert len(_SWEPT_BUILDS) >= 50, "52 builds on 2026-12-19; tags are never retired"
    assert {_TAG_39, _TAG_38, "", "release"} <= set(_SWEPT_BUILDS)


@pytest.mark.parametrize("tag", _SWEPT_BUILDS)
def test_no_word_of_a_maximal_rip_argv_names_a_home(
    tag: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every option on, for every build we gate a flag on: no word names a home.

    The rip argv's paths are relative to the folder cyanrip runs in (`-D`, `-F`,
    `--diagnostics`) but for the stop file, so a home could only come in through
    an option; this sweeps them all, with this machine's home on the rig's shape.
    """
    monkeypatch.setenv("HOME", "/var/home/ann")
    options: dict[str, Any] = {
        "unknown": False,
        "cover_art": "",
        "max_retries": 8,
        "read_offset_override": 667,
        "release_id": "00000000-0000-0000-0000-000000000000",
        "track_template": "%A/%d/%t %n",
        "metadata": RipMetadata(
            album_artist="Artist",
            album_title="Album",
            year="1986",
            tracks=(TrackTag(number=1, title="Track"),),
        ),
        "secure_rerip_matches": 2,
        "force_overread": True,
        "read_speed": 8,
        "only_tracks": (1, 2),
        "disc_track_total": 14,
        "prefer_disc_isrc": True,
        "reread_time_limit_s": 600,
        "reread_until_accuraterip": 2,
        "overwrite_existing": True,
        "lock_tray": True,
        "stop_track_file": _PATH,
        "ripper_build_tag": tag,
    }
    impl = CyanripImpl(binary_path="cyanrip")
    argv = impl._build_rip_argv("/dev/sr0", **options)
    homes = this_machines_homes()
    assert [word for word in argv[1:] if names_a_home(word, homes=homes)] == []
    # Floor: the same argv with the stop file in the home is refused, so this
    # sweep is not passing because nothing could have named one.
    options["stop_track_file"] = "/var/home/ann/Music/rips/platterpus-stop-track.txt"
    with pytest.raises(RipError, match="home folder"):
        impl._build_rip_argv("/dev/sr0", **options)
