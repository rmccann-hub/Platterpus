"""``compare-rips``: do two rips of one track hold the same sound? (TASKS R530)

The fork's round 49 lap 1 S60 asks for one damaged track ripped twice at our usual
settings, so that the frames `.43` reads once more, alone, in one rip can be laid against
the other's. Two rips that agree prove nothing right, and the words must not say so.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Final

import pytest
from hypothesis import given
from hypothesis import strategies as st

from platterpus.ctdb.decode import DecoderUnavailable
from platterpus.filled_in import FilledIn
from platterpus.parsers.rip_log import RipLog
from platterpus.uiscript import two_rips
from platterpus.uiscript.find_script import packaged_scripts_dir
from platterpus.uiscript.report import Outcome
from platterpus.uiscript.script import parse

_FRAME = two_rips.FRAME_BYTES


def _sound(frames: int, **other: bytes) -> bytes:
    """``frames`` frames of sound, no two alike; ``other`` replaces some, by number."""
    made = [bytes([1 + n % 250]) * _FRAME for n in range(frames)]
    for name, value in other.items():
        made[int(name.removeprefix("f"))] = value
    return b"".join(made)


def test_the_same_sound_twice_is_said_and_not_called_right() -> None:
    found = two_rips.difference(_sound(40), _sound(40))
    assert (found.frames, found.differing) == (40, ())
    said = two_rips.describe(found)
    assert said == "all 40 frames are the same in both rips"
    assert "right" not in said and "verified" not in said


def test_each_differing_frame_is_named_and_silence_is_told_apart() -> None:
    silence = b"\0" * _FRAME
    one = _sound(40, f3=silence, f20=b"x" * _FRAME)
    two = _sound(40, f21=silence, f39=b"y" * _FRAME)
    found = two_rips.difference(one, two)
    assert found.differing == (3, 20, 21, 39)
    assert (found.silent_first, found.silent_second) == (1, 1)
    said = two_rips.describe(found)
    assert said.startswith("4 of 40 frames differ: 3, 20 to 21, 39;")
    assert "1 of them silence in the first rip only" in said
    assert "1 of them silence in the second rip only" in said


def test_one_sample_apart_is_a_frame_that_differs() -> None:
    """The smallest difference there is, in the last frame, is not missed."""
    one = _sound(5)
    two = one[:-1] + bytes([one[-1] ^ 1])
    assert two_rips.difference(one, two).differing == (4,)


def test_a_longer_file_and_a_cut_off_last_frame_are_said() -> None:
    one = _sound(5)
    found = two_rips.difference(one, one + b"\1" * 400)
    assert (found.frames, found.differing, found.longer_by) == (5, (), 400)
    assert "the second file is 100 samples longer" in two_rips.describe(found)
    short = two_rips.difference(one, one[: 4 * _FRAME + 8])
    assert short.frames == 5 and "the first file is" in two_rips.describe(short)


def test_a_track_read_differently_all_through_stays_a_short_line() -> None:
    one = _sound(2000)
    two = b"".join(
        (b"\7" * _FRAME if n % 2 else one[n * _FRAME : (n + 1) * _FRAME])
        for n in range(2000)
    )
    said = two_rips.describe(two_rips.difference(one, two))
    assert "more place(s)" in said and len(said) < 300


@given(st.binary(max_size=6000), st.binary(max_size=6000))
def test_the_comparison_agrees_with_the_bytes(one: bytes, two: bytes) -> None:
    """It names a frame exactly where the bytes of that frame are not the same."""
    found = two_rips.difference(one, two)
    shared = min(len(one), len(two))
    want = tuple(
        n
        for n in range(found.frames)
        if one[n * _FRAME : (n + 1) * _FRAME][: shared - n * _FRAME]
        != two[n * _FRAME : (n + 1) * _FRAME][: shared - n * _FRAME]
    )
    assert found.differing == want
    assert found.longer_by == len(two) - len(one)
    assert two_rips.describe(found)


@given(st.lists(st.integers(0, 400), unique=True))
def test_the_runs_hold_every_frame_once(frames: list[int]) -> None:
    rising = sorted(frames)
    spans = two_rips.runs(rising)
    assert [n for first, last in spans for n in range(first, last + 1)] == rising
    assert all(b[0] > a[1] + 1 for a, b in zip(spans, spans[1:], strict=False))


def _log(*tracks: tuple[int, str, FilledIn | None]) -> RipLog:
    listed = [
        SimpleNamespace(number=n, filename=name, filled_in=filled)
        for n, name, filled in tracks
    ]
    made: Any = SimpleNamespace(tracks=listed)
    return made  # type: ignore[no-any-return]  # a log of stand-in tracks


def test_both_logs_filled_in_numbers_stand_beside_the_comparison() -> None:
    sounds = {"a": _sound(6), "b": _sound(6, f2=b"\0" * _FRAME)}
    compared, said = two_rips.read_two(
        (_log((17, "/work/a/17.flac", FilledIn(10, 9, 1))), Path("a")),
        (_log((17, "/work/b/17.flac", None)), Path("b")),
        lambda path: sounds[path.parent.name],
    )
    assert compared
    assert "track 17: 1 of 6 frames differ: 2; 1 of them silence in the second" in said
    assert "First rip: 10 frame(s) read once more, 9 used, 1 not filled" in said
    assert "second rip: no Filled in: line" in said


_FAULTS: Final[dict[str, Exception]] = {
    "no decoder": DecoderUnavailable("the `flac` decoder is not installed"),
    "not sound": RuntimeError("flac decode failed on 17.flac"),
    "no file": FileNotFoundError("17.flac"),
}


@pytest.mark.parametrize("why", ["no decoder", "not sound", "no file"])
def test_a_file_that_does_not_decode_is_no_agreement(why: str) -> None:
    """Nothing was compared, and nothing may read as if the two were the same."""

    def decode(path: Path) -> bytes:
        if path.parent.name == "b":
            raise _FAULTS[why]
        return _sound(6)

    one = _log((17, "17.flac", None))
    compared, said = two_rips.read_two((one, Path("a")), (one, Path("b")), decode)
    assert not compared
    assert "not compared, for the second rip" in said and "same" not in said


def test_nothing_in_common_and_no_sound_are_no_agreement_either() -> None:
    one, two = _log((17, "17.flac", None)), _log((18, "18.flac", None))
    compared, said = two_rips.read_two(
        (one, Path("a")), (two, Path("b")), lambda p: b""
    )
    assert not compared and "no track in common" in said
    compared, said = two_rips.read_two(
        (one, Path("a")), (one, Path("b")), lambda p: b""
    )
    assert not compared and "holds no sound" in said
    nameless = _log((17, "", None))
    compared, said = two_rips.read_two(
        (nameless, Path("a")), (one, Path("b")), lambda p: _sound(2)
    )
    assert not compared and "names no file" in said


# --- The step -------------------------------------------------------------------

_LOG = Path(__file__).parent / "fixtures" / "cyanrip_fork_dot42_moved.log"


def _runner(tmp_path: Path) -> Any:
    from test_uiscript_rip_verbs import _window

    from platterpus.uiscript.runner import ScriptRunner

    win = _window()
    win._config.output_dir = str(tmp_path)
    runner = ScriptRunner(win)
    runner._report.started_at = "2026-12-29T18:00:00+00:00"
    return runner


#: That run's start, as a file's time.
_STARTED = 1798567200.0


def _rip(folder: Path, seen: float) -> None:
    folder.mkdir()
    log = folder / "rip.log"
    shutil.copy(_LOG, log)
    os.utime(log, (seen, seen))


def test_the_step_decodes_off_the_window_and_says_what_differs(
    qapp: object, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import threading

    from test_drive_state import _settle

    from platterpus.ctdb import decode

    threads: set[int] = set()

    def sound(path: Path) -> bytes:
        threads.add(threading.get_ident())
        return _sound(9, f4=b"\0" * _FRAME) if path.parent.name == "b2" else _sound(9)

    monkeypatch.setattr(decode, "decode_flac_to_pcm", sound)
    runner = _runner(tmp_path)
    _rip(tmp_path / "b1", _STARTED + 1)
    _rip(tmp_path / "b2", _STARTED + 1)
    runner._execute(parse("compare-rips b1 b2")[0])
    assert not runner._report.steps, "it must wait on its thread"
    record = _settle(runner)
    assert record.outcome is Outcome.INFO, record.detail
    assert record.detail.startswith("b1 against b2: track 1: 1 of 9 frames differ: 4")
    assert threads and threading.get_ident() not in threads


def test_a_rip_that_left_no_log_blocks_the_step_and_a_wrong_name_is_an_error(
    qapp: object, tmp_path: Path
) -> None:
    from test_drive_state import _settle

    runner = _runner(tmp_path)
    _rip(tmp_path / "b1", _STARTED + 1)
    _rip(tmp_path / "old", _STARTED - 3600)  # an earlier run's: not this one's rip
    for missing in ("none", "old"):
        runner._execute(parse(f"compare-rips b1 {missing}")[0])
        record = _settle(runner)
        assert record.outcome is Outcome.BLOCKED, record.detail
        assert "0 cyanrip log(s)" in record.detail
    for wrong, why in (("b1 ../b1", "../b1"), ("b1 b1", "named twice")):
        before = len(runner._report.steps)
        runner._execute(parse(f"compare-rips {wrong}")[0])
        said = runner._report.steps[before:]  # its own record, and at once
        assert [record.outcome for record in said] == [Outcome.ERROR]
        assert why in said[0].detail


def test_the_damaged_track_is_ripped_twice_plainly_and_then_compared() -> None:
    """In the single test and in both blocks cut from it: the same line but for the
    folder, no `-Z`, no `-P`, and the comparison after both."""
    for name in (
        "drivecapdamaged.txt",
        "blocks/damagedtests.txt",
        "blocks/discdamagedcap.txt",
    ):
        steps = parse((packaged_scripts_dir() / name).read_text(encoding="utf-8"))
        lines = [step.joined() for step in steps]
        rips = [i for i, line in enumerate(lines) if "-D dcdamagedplain" in line]
        assert len(rips) == 2, name
        one, two = (lines[i] for i in rips)
        assert one.replace("plain1", "plain2") == two
        assert "-l 17" in one and not {"-Z", "-P"} & set(one.split())
        at = [step.verb for step in steps].index("compare-rips")
        assert at > rips[1]
        assert lines[at] == "dcdamagedplain1 dcdamagedplain2"


@pytest.mark.skipif(shutil.which("flac") is None, reason="needs the flac program")
def test_two_real_files_one_frame_apart(tmp_path: Path) -> None:
    """Through the real decoder: what `flac` wrote is what is compared."""
    from platterpus.ctdb.decode import decode_flac_to_pcm

    for name, sound in (
        ("a", _sound(8)),
        ("b", _sound(8, f5=b"\0" * _FRAME)),
    ):
        (tmp_path / name).mkdir()
        raw = tmp_path / name / "raw"
        raw.write_bytes(sound)
        subprocess.run(
            ["flac", "-s", "--force-raw-format", "--endian=little", "--sign=signed"]
            + ["--channels=2", "--bps=16", "--sample-rate=44100"]
            + ["-o", str(tmp_path / name / "17.flac"), str(raw)],
            check=True,
            timeout=60,
        )
    one = _log((17, "17.flac", None))
    compared, said = two_rips.read_two(
        (one, tmp_path / "a"), (one, tmp_path / "b"), decode_flac_to_pcm
    )
    assert (
        compared and "1 of 8 frames differ: 5; 1 of them silence in the second" in said
    )
