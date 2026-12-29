# SPDX-License-Identifier: GPL-3.0-only
"""The New release, short test, and its *Force stop* step (TASKS R523).

What a *Force stop* costs could only be tried by hand (`docs/test-plan.md`, D12). Two
script steps do it now: one presses the two buttons a person presses, on the real
window here, and one decodes what the rip left and compares it with the rip's own log.
"""

from __future__ import annotations

import time
import zlib
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, Final

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_ui_main_window import _make_window, stop_window_threads

from platterpus.ctdb.decode import DecoderUnavailable
from platterpus.drive_tray import TrayCycle
from platterpus.parsers.cyanrip_log import parse_cyanrip_log
from platterpus.parsers.rip_log import RipLog, TrackResult
from platterpus.uiscript import force_stop_verbs, kept_tracks, prebuilt
from platterpus.uiscript.kept_tracks import Kept, read_kept, verdict
from platterpus.uiscript.report import Outcome
from platterpus.uiscript.runner import ScriptRunner
from platterpus.uiscript.script import parse

_FIXTURES: Final[Path] = Path(__file__).parent / "fixtures"
_SOUND: Final[bytes] = b"\x01\x00\x02\x00" * 5000


def _crc(sound: bytes) -> str:
    return f"{zlib.crc32(sound):08X}"


def _track(number: int, **changes: Any) -> TrackResult:
    fields: dict[str, Any] = {
        "number": number,
        "filename": f"/rips/in the container/{number}.flac",
        "copy_crc": _crc(_SOUND),
    }
    return TrackResult(**{**fields, **changes})


def _read(folder: Path, *tracks: TrackResult) -> dict[int, str]:
    """The rule, with each file's bytes standing for its sound."""
    kept = read_kept(RipLog(tracks=list(tracks)), folder, Path.read_bytes)
    return {track.number: track.state for track in kept}


# --- the rule ---------------------------------------------------------------


def test_only_the_sound_the_log_wrote_down_is_whole(tmp_path: Path) -> None:
    (tmp_path / "1.flac").write_bytes(_SOUND)
    (tmp_path / "2.flac").write_bytes(_SOUND[:-4])  # cut short, and still sound
    (tmp_path / "3.flac").write_bytes(b"")
    assert _read(tmp_path, *(_track(n) for n in (1, 2, 3, 4))) == {
        1: kept_tracks.WHOLE,
        2: kept_tracks.OTHER,
        3: kept_tracks.EMPTY,
        4: kept_tracks.MISSING,
    }


def test_a_track_the_log_did_not_finish_is_not_asked_about(tmp_path: Path) -> None:
    """The third track of a rip stopped in it: a file may be there, cut short."""
    (tmp_path / "3.flac").write_bytes(_SOUND[:100])
    assert _read(tmp_path, _track(3, copy_crc="")) == {}
    assert _read(tmp_path, _track(3, filename="")) == {}


def test_a_track_with_pre_emphasis_is_only_decoded(tmp_path: Path) -> None:
    (tmp_path / "1.flac").write_bytes(b"the corrected sound")
    assert _read(tmp_path, _track(1, pre_emphasis=True)) == {1: kept_tracks.WHOLE}
    assert _read(tmp_path, _track(1, pre_emphasis=False)) == {1: kept_tracks.OTHER}


@pytest.mark.parametrize(
    ("trouble", "state"),
    [
        (RuntimeError("flac decode failed"), kept_tracks.BROKEN),
        (DecoderUnavailable("no flac"), kept_tracks.NOT_READ),
        (OSError("the share went away"), kept_tracks.NOT_READ),
    ],
)
def test_no_decoder_is_not_a_broken_file(
    tmp_path: Path, trouble: Exception, state: str
) -> None:
    (tmp_path / "1.flac").write_bytes(_SOUND)

    def decode(_path: Path) -> bytes:
        raise trouble

    kept = read_kept(RipLog(tracks=[_track(1)]), tmp_path, decode)
    assert [track.state for track in kept] == [state]


def test_the_log_of_a_killed_rip_names_two_finished_tracks(tmp_path: Path) -> None:
    """`.42`'s own log of a rip killed in track 3 of 3, from our build of it."""
    log = (_FIXTURES / "cyanrip_fork_dot42_killed.log").read_text(encoding="utf-8")
    kept = read_kept(parse_cyanrip_log(log), tmp_path, Path.read_bytes)
    assert [track.number for track in kept] == [1, 2]


def _kept(*states: str) -> tuple[Kept, ...]:
    return tuple(Kept(n, state) for n, state in enumerate(states, start=1))


@pytest.mark.parametrize(
    ("states", "build", "stands", "says"),
    [
        (("whole", "whole"), 42, True, "2 of 2 finished track(s)"),
        (("whole", "empty"), 42, False, "track 2: empty"),
        (("whole", "missing"), 43, False, "and lost 2"),
        (("does not decode", "whole"), 42, False, "track 1: does not decode"),
        (("whole", "not read"), 42, None, "is not determined"),
        # Up to `.41` nothing was promised, so nothing it does is a failure.
        (("empty", "empty"), 41, None, "0 of 2 finished track(s)"),
        (("whole", "whole"), None, None, "not a fork build we can name"),
        ((), 42, None, "not measured: the log lists no finished track"),
    ],
)
def test_the_verdict_goes_by_what_the_build_promises(
    states: tuple[str, ...], build: int | None, stands: bool | None, says: str
) -> None:
    got, words = verdict(_kept(*states), build)
    assert got is stands
    assert says in words


@given(
    st.lists(st.tuples(st.integers(), st.text(max_size=20)), max_size=8),
    st.none() | st.integers(),
)
def test_the_verdict_never_raises(
    tracks: list[tuple[int, str]], build: int | None
) -> None:
    stands, words = verdict([Kept(n, state) for n, state in tracks], build)
    assert stands in (True, False, None) and words


# --- the two steps, on the real window --------------------------------------


@pytest.fixture
def window(qapp: Any) -> Iterator[Any]:
    made = _make_window(qapp)
    yield made
    made._rip_worker = None
    stop_window_threads(made)


def _runner(window: Any, build: int = 42) -> tuple[ScriptRunner, list[Any]]:
    runner = ScriptRunner(window)
    records: list[Any] = []
    runner.step_recorded.connect(records.append)
    runner._ripper_build_number = build
    return runner, records


def _tick(qapp: Any, runner: ScriptRunner, until: Callable[[], bool]) -> None:
    ends = time.monotonic() + 10.0
    while not until():
        assert time.monotonic() < ends, "the step did not end in time"
        qapp.processEvents()
        time.sleep(0.01)
        if runner._deadline is not None:
            runner._tick()


class _Reading:
    """A rip worker that is reading, and that a cancel alone does not stop."""

    def __init__(self, said: list[str]) -> None:
        self._said = said

    def cancel(self) -> None:
        self._said.append("cancel")


def _rip_runs(
    window: Any, runner: ScriptRunner, monkeypatch: pytest.MonkeyPatch
) -> list[str]:
    """A rip this script started, whose reader only a force stop ends."""
    said: list[str] = []
    window._rip_worker = _Reading(said)
    window._rip_controls.set_rip_active(True)
    runner._last_rip_step_started = True

    def killed(trigger: str) -> None:
        said.append(f"force stop ({trigger})")
        window._rip_worker = None

    monkeypatch.setattr(window, "_do_force_stop", killed)
    monkeypatch.setattr(window, "_rip_thread", object())
    return said


def test_the_step_presses_what_a_person_presses(
    qapp: Any, window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner, records = _runner(window)
    said = _rip_runs(window, runner, monkeypatch)
    # Until a cancel there is no such button to press, which is why it cancels first.
    assert force_stop_verbs.force_stop_button(window) is None
    runner._execute(parse("force-stop-rip")[0])
    _tick(qapp, runner, lambda: bool(records))
    assert said == ["cancel", "force stop (manual)"]
    assert records[-1].outcome is Outcome.PASS, records[-1].detail
    window._force_stop_timer.stop()
    window._rip_thread = None


def test_a_rip_nobody_can_force_to_stop_is_a_failure(
    qapp: Any, window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner, records = _runner(window)
    _rip_runs(window, runner, monkeypatch)
    monkeypatch.setattr(window._rip_controls, "set_cancel_requested", lambda _on: None)
    runner._execute(parse("force-stop-rip")[0])
    _tick(qapp, runner, lambda: bool(records))
    assert records[-1].outcome is Outcome.FAIL
    assert "brought up no Force stop button" in records[-1].detail
    window._force_stop_timer.stop()
    window._rip_thread = None


def test_only_this_scripts_own_rip_is_stopped(
    window: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    runner, records = _runner(window)
    said = _rip_runs(window, runner, monkeypatch)
    runner._last_rip_step_started = False
    runner._execute(parse("force-stop-rip")[0])
    assert records[-1].outcome is Outcome.FAIL and said == []
    window._rip_thread = None


@pytest.mark.parametrize(
    ("build", "second", "outcome"),
    [
        (42, _SOUND, Outcome.PASS),
        (42, b"", Outcome.FAIL),
        (41, b"", Outcome.INFO),
    ],
)
def test_what_the_rip_left_is_read_from_its_files(
    qapp: Any,
    window: Any,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    build: int,
    second: bytes,
    outcome: Outcome,
) -> None:
    (tmp_path / "1.flac").write_bytes(_SOUND)
    (tmp_path / "2.flac").write_bytes(second)
    runner, records = _runner(window, build)
    log = RipLog(tracks=[_track(1), _track(2), _track(3, copy_crc="")])
    monkeypatch.setattr(runner, "_rip_log_from_disk", lambda _step: log)
    monkeypatch.setattr(window, "_last_rip_log_file", tmp_path / "x.log", raising=False)
    monkeypatch.setattr("platterpus.ctdb.decode.decode_flac_to_pcm", Path.read_bytes)
    monkeypatch.setattr(
        force_stop_verbs,
        "look_and_close",
        lambda _device: (True, TrayCycle(True, True, 12.0, "")),
    )
    runner._execute(parse("record-kept-tracks")[0])
    _tick(qapp, runner, lambda: bool(records))
    assert records[-1].outcome is outcome, records[-1].detail
    assert "the tray was closed" in records[-1].detail


# --- the test it is part of ---------------------------------------------------


def test_the_short_test_asks_first_and_then_runs_alone() -> None:
    """The person's part comes first; the Force stop and a whole rip come after."""
    text, problem = prebuilt.PREBUILT_BY_NAME["newrelease"].text()
    assert problem == ""
    verbs = [step.verb for step in parse(text)]
    order = [
        "ready-to-press",
        "record-search-stopped",
        "force-stop-rip",
        "record-kept-tracks",
        "expect-rip-complete",
        "speed-check",
    ]
    assert [verb for verb in verbs if verb in order] == order


def test_the_short_test_names_no_disc() -> None:
    """Any audio CD will do: a release picked by name would stop anyone else's run."""
    text, _problem = prebuilt.PREBUILT_BY_NAME["newrelease"].text()
    picks = [step.args[0] for step in parse(text) if step.verb == "pick-release"]
    assert len(picks) >= 4
    assert set(picks) <= {"1", "started"}
