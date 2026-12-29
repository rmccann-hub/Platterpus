# SPDX-License-Identifier: GPL-3.0-only
"""A closing window ends the programs it started, and leaves no half-made file (R522)."""

from __future__ import annotations

import ast
import dataclasses
import functools
import os
import subprocess
import threading
import time
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Final

import pytest
from hypothesis import given
from hypothesis import strategies as st
from test_ctdb_repair_auto import repair_window  # noqa: F401  # a fixture
from test_promised_repair import _Rip, rip  # noqa: F401  # a fixture

from platterpus import after_rip_programs, diagnostics, leftover_temporaries
from platterpus import sibling_names as names
from platterpus.adapters import derived_verify, flac_verify, hdcd_detect, transcode
from platterpus.adapters.tool_run import NOT_REAPED, ToolRun, run_tool
from platterpus.ctdb import decode
from platterpus.killable import KillableJob
from platterpus.ui import main_window_remake, main_window_rip

_SRC: Final[Path] = Path(after_rip_programs.__file__).parent
_WAIT_S: Final[float] = 15.0


def _program(folder: Path, body: str, name: str = "tool") -> Path:
    """A real program. Each start of it adds its process number to ``started``."""
    script = folder / name
    script.write_text(
        f'#!/bin/sh\necho $$ >> "{folder}/started"\n{body}\n', encoding="utf-8"
    )
    script.chmod(0o755)
    return script


def _started(folder: Path) -> list[int]:
    try:
        return [int(n) for n in (folder / "started").read_text().split()]
    except FileNotFoundError:
        return []


def _until(true: Callable[[], bool]) -> None:
    end = time.monotonic() + _WAIT_S
    while not true():
        assert time.monotonic() < end, "it did not happen in time"
        time.sleep(0.01)


def _gone(pid: int) -> bool:
    """Whether no such program is left running (one that is only unreaped has ended)."""
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
    except (FileNotFoundError, ProcessLookupError):
        return True
    return state == "Z"


@pytest.fixture
def bin_dir(tmp_path: Path) -> Path:
    folder = tmp_path / "bin"
    folder.mkdir()
    return folder


#: Writes something under the last name it is given, then works for a minute.
_SLOW_ENCODER: Final[str] = 'for last; do :; done\necho half > "$last"\nsleep 60 & wait'


def test_a_program_that_runs_is_ended_and_blamed_on_no_one(bin_dir: Path) -> None:
    tool = _program(bin_dir, "echo so far\nsleep 60 & wait")
    ended: list[int] = []

    def end() -> None:
        _until(lambda: len(_started(bin_dir)) == 1)
        ended.append(after_rip_programs.end_all())

    ender = threading.Thread(target=end)
    ender.start()
    began = time.monotonic()
    diagnostics.default_log().clear()
    run = run_tool([str(tool)], timeout_s=50, tool="tool", code="x.failed")
    ender.join()
    assert time.monotonic() - began < _WAIT_S
    assert ended == [1]
    assert run.ended_by_close and run.ends_the_pass and not run.ok
    assert run.summary == after_rip_programs.ENDED_BY_CLOSE
    assert diagnostics.default_log().items() == (), "a close is no tool's failure"
    assert all(_gone(pid) for pid in _started(bin_dir))


def test_the_child_of_a_program_ends_with_it(bin_dir: Path) -> None:
    """A wrapper starts the real tool, so the whole group has to go."""
    tool = _program(bin_dir, f'sleep 60 &\necho $! >> "{bin_dir}/started"\nwait')
    runner = threading.Thread(
        target=lambda: run_tool([str(tool)], timeout_s=50, tool="t", code="x.failed")
    )
    runner.start()
    _until(lambda: len(_started(bin_dir)) == 2)
    after_rip_programs.end_all()
    runner.join(_WAIT_S)
    _until(lambda: all(_gone(pid) for pid in _started(bin_dir)))


def test_nothing_more_is_started_and_no_file_is_called_bad(
    bin_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every check and copy the window starts after a rip, each asked of a closing one."""
    tool = _program(bin_dir, "exit 1")
    # The decoder is looked up by name, and a machine without `flac` (CI's) would
    # answer for another reason than the close.
    monkeypatch.setattr(decode, "_which", lambda _name: str(tool))
    files = [tmp_path / f"{n}.flac" for n in range(1, 4)]
    for path in files:
        path.write_bytes(b"")
    after_rip_programs.end_all()
    diagnostics.default_log().clear()

    tested = flac_verify.verify_flac_files(files, binary=str(tool))
    assert tested.failures == () and "closed" in (tested.error or "")
    hdcd = hdcd_detect.detect_hdcd(files, binary=str(tool))
    assert hdcd.tracks == () and "closed" in hdcd.error
    made = transcode.transcode_files(files, fmt="mp3", binary=str(tool))
    assert made.failures == () and "closed" in (made.error or "")
    image = transcode.derive_disc_image(files, tmp_path / "x.flac", binary=str(tool))
    assert "closed" in image.error
    assert derived_verify._default_hasher(files[0], binary=str(tool)) is None
    with pytest.raises(RuntimeError, match="was stopped"):
        decode.decode_flac_to_pcm(files[0])

    assert _started(bin_dir) == []
    assert diagnostics.default_log().items() == ()


def test_a_copy_being_checked_is_ended_too(bin_dir: Path, tmp_path: Path) -> None:
    """Its check reads the program's output as it comes, by a way of its own."""
    tool = _program(bin_dir, "echo pcm\nsleep 60 & wait")
    answer: list[object] = []
    reader = threading.Thread(
        target=lambda: answer.append(
            derived_verify._default_hasher(tmp_path / "1.wav", binary=str(tool))
        )
    )
    reader.start()
    _until(lambda: after_rip_programs.job().live_count() == 1)
    assert after_rip_programs.end_all() == 1
    reader.join(_WAIT_S)
    assert answer == [None]
    assert after_rip_programs.job().live_count() == 0


def test_a_run_in_our_own_group_never_ends_us(bin_dir: Path) -> None:
    """``watching`` takes a program its caller started. One started without a session of
    its own is in OUR process group, and a signal to that group would end the app."""
    tool = _program(bin_dir, "exec sleep 60")
    proc = subprocess.Popen([str(tool)], stdout=subprocess.PIPE)
    job = KillableJob("test")
    assert proc.stdout is not None
    with job.watching(proc):
        assert os.getpgid(proc.pid) == os.getpgrp(), "floor: it is in our group"
        job.cancel()
        assert proc.wait(_WAIT_S) < 0
    proc.stdout.close()


def test_both_streams_come_back_in_the_order_they_were_written(bin_dir: Path) -> None:
    tool = _program(bin_dir, "echo one\necho two >&2\necho three")
    run = run_tool([str(tool)], timeout_s=50, tool="t", code="x.failed")
    assert run.output.split() == ["one", "two", "three"] and run.ok


def test_a_run_that_was_not_ended_is_judged_as_before() -> None:
    """``ended_by_close`` is said only of a run the close ended."""
    for run in (
        ToolRun.of(0),
        ToolRun.of(-9),
        ToolRun.of(127),
        ToolRun.failed_to_run("no", ("x",)),
        ToolRun.timed_out("slow"),
    ):
        assert not run.ended_by_close
        assert run.ends_the_pass == run.binary_missing
    assert NOT_REAPED is None


def test_a_real_close_during_the_copies_leaves_nothing_behind(
    rip: _Rip,  # noqa: F811
    bin_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The reviewer's case: a real encode of the album, and a real close."""
    encoder = _program(bin_dir, _SLOW_ENCODER, "ffmpeg")
    monkeypatch.setattr(
        main_window_remake,
        "transcode_files",
        functools.partial(transcode.transcode_files, binary=str(encoder)),
    )
    window = rip.window
    window._finished_rips[rip.generation] = dataclasses.replace(
        window._finished_rips[rip.generation], transcode_fmt="mp3", flac_verify=False
    )
    rip.record.ctdb = rip.disc.result
    album = rip.disc.paths[0].parent
    masters = sorted(path.name for path in album.iterdir())
    window._rerun_after_masters_changed(rip.generation, "the repaired FLAC")
    _until(lambda: any(p.name.endswith(".transcode.tmp") for p in album.iterdir()))

    began = time.monotonic()
    window.close()
    took = time.monotonic() - began

    assert took < _WAIT_S
    assert [p.name for p in album.iterdir() if p.name.endswith(".tmp")] == []
    assert not list(album.glob("*.mp3"))
    assert set(masters) <= {path.name for path in album.iterdir()}
    pids = _started(bin_dir)
    assert pids and all(_gone(pid) for pid in pids)
    assert rip.recorded.count("copies.cut_short") == 1
    assert not [code for code in rip.recorded if code.startswith("transcode")]
    window._post_rip_thread.join(_WAIT_S)
    assert _started(bin_dir) == pids, "and none was started for the other tracks"


@pytest.mark.parametrize(
    ("running", "waits"),
    [
        (0, 0),  # a cover still being fetched has no file to tidy up
        (2, 1),  # the process ends next, and the thread's own clean-up with it
    ],
)
def test_a_close_waits_for_the_copies_only_when_it_ended_a_program(
    rip: _Rip,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    running: int,
    waits: int,
) -> None:
    waited: list[float] = []
    monkeypatch.setattr(after_rip_programs, "end_all", lambda: running)
    rip.window._post_rip_thread = SimpleNamespace(
        is_alive=lambda: True, join=waited.append
    )
    try:
        rip.window.close()
    finally:
        rip.window._post_rip_thread = None
    assert len(waited) == waits
    assert all(0 < seconds <= 2.0 for seconds in waited)


# --- Files an earlier run was killed over -------------------------------------

_OURS: Final[tuple[str, ...]] = (
    "01.mp3.transcode.tmp",
    "01.mp3.replaygain.tmp",
    "01.mp3.lyrics.tmp",
    "01.flac.platterpus-refix.tmp",
)
_NOT_OURS: Final[tuple[str, ...]] = (
    "01.flac",
    "01.mp3",
    "notes.tmp",
    "cyanrip-track01-abcdefgh.flac.part",
    ".01.flac.ctdb-repair.flac",
    "01.flac.before-ctdb-repair",
    "Album.platterpus.json.tmp",
    ".transcode.tmp.flac",
)


def _album(folder: Path) -> None:
    for name in (*_OURS, *_NOT_OURS):
        (folder / name).write_text("x")


def test_the_four_names_are_the_ones_we_write() -> None:
    assert _OURS == (
        names.transcode_temp_name("01.mp3"),
        names.replaygain_temp_name("01.mp3"),
        names.lyrics_temp_name("01.mp3"),
        names.refix_temp_name("01.flac"),
    )


def test_old_leftovers_go_and_nothing_else_does(tmp_path: Path) -> None:
    _album(tmp_path)
    later = time.time() + leftover_temporaries.OLD_AFTER_S + 60
    gone = leftover_temporaries.remove_beside(
        [tmp_path / "01.flac", tmp_path / "02.flac"]
    )
    assert gone == (), "all are new, so another rip may still be writing them"
    gone = leftover_temporaries.remove_from([tmp_path, tmp_path], later)
    assert sorted(path.name for path in gone) == sorted(_OURS)
    assert sorted(path.name for path in tmp_path.iterdir()) == sorted(_NOT_OURS)


def test_a_date_that_was_set_does_not_make_a_new_file_old(tmp_path: Path) -> None:
    """A re-read track is copied with its first file's date, and swapped in at once."""
    path = tmp_path / _OURS[3]
    path.write_text("x")
    os.utime(path, (1, 1))
    assert leftover_temporaries.remove_from([tmp_path]) == ()
    assert path.exists()


def test_a_link_or_a_folder_of_that_name_is_left(tmp_path: Path) -> None:
    target = tmp_path / "music.flac"
    target.write_text("x")
    (tmp_path / _OURS[0]).symlink_to(target)
    (tmp_path / _OURS[1]).mkdir()
    assert leftover_temporaries.remove_from([tmp_path], time.time() + 10**6) == ()
    assert target.read_text() == "x" and (tmp_path / _OURS[1]).is_dir()


@pytest.mark.parametrize("fmt", ["", "mp3"])
def test_the_next_rip_into_the_folder_removes_them(
    rip: _Rip,  # noqa: F811
    bin_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
    fmt: str,
) -> None:
    """By the window itself, before it makes anything of its own."""
    album = rip.disc.paths[0].parent
    _album(album)
    monkeypatch.setattr(leftover_temporaries, "OLD_AFTER_S", -1.0)
    monkeypatch.setattr(main_window_rip, "transcode_files", _nothing_made)
    window = rip.window
    window._start_post_rip_processing(
        album,
        tag=False,
        launch_picard=False,
        release_id="",
        embed=False,
        save_file=False,
        transcode_fmt=fmt,
    )
    window._post_rip_thread.join(_WAIT_S)
    left = {path.name for path in album.iterdir()}
    assert not left & set(_OURS) and set(_NOT_OURS) <= left


def _nothing_made(*_args: object, **_named: object) -> transcode.TranscodeResult:
    return transcode.TranscodeResult()


@given(
    paths=st.lists(
        st.text(
            st.characters(exclude_characters="\0", exclude_categories=("Cs",)),
            max_size=300,
        ),
        max_size=5,
    ),
    now=st.floats(allow_nan=True, allow_infinity=True),
)
def test_looking_for_leftovers_never_raises(paths: list[str], now: float) -> None:
    folders = [Path("/nonexistent-platterpus", *p.split("/")) for p in paths]
    assert leftover_temporaries.remove_from(folders, now) == ()


# --- The family ----------------------------------------------------------------

#: Every module that checks or copies an album and starts a program outside the one
#: job, with why a close need not end it there.
_OUTSIDE: Final[dict[str, str]] = {
    "adapters/cyanrip_backend.py": "the rip, which the close stops by its own handle",
    "adapters/derived_verify.py": "streams the audio, and is watched by the job",
    "adapters/flac_rewrite.py": "writes a FLAC in place: it is let finish",
    "adapters/metaflac.py": "writes a FLAC's tags in place: it is let finish",
}


def _starts_a_program(path: Path) -> bool:
    return any(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "subprocess"
        and node.func.attr in {"run", "Popen", "call", "check_call", "check_output"}
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8")))
    )


def test_every_check_and_copy_of_an_album_is_one_a_close_can_end() -> None:
    found = {
        str(path.relative_to(_SRC))
        for folder in ("adapters", "ctdb", "workers")
        for path in sorted((_SRC / folder).glob("*.py"))
        if _starts_a_program(path)
    }
    assert found == set(_OUTSIDE), (
        "a program started here outlives the window: use `tool_run.run_tool` or "
        "`after_rip_programs.job()`, or say here why it may"
    )
