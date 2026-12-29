"""Several files worked on at once, and nothing else changed by it (TASKS R469).

The copies of a rip used to be made one after another. These hold the three
things that could go wrong when they are not: results in the wrong order, work
that goes on after it should have stopped, and a file differing from the one made
alone.
"""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import threading
from pathlib import Path

import pytest

from platterpus.adapters import at_once, transcode
from platterpus.adapters.at_once import MOST_AT_ONCE, files_at_once, run_at_once
from platterpus.adapters.tool_run import ToolRun
from platterpus.adapters.transcode import transcode_files

_FFMPEG = shutil.which("ffmpeg")


def test_results_come_back_in_item_order_whichever_finishes_first() -> None:
    first_may_end = threading.Event()

    def work(item: int) -> int:
        if item == 0:
            assert first_may_end.wait(10), "the others never ran beside the first"
        if item == 3:
            first_may_end.set()
        return item * 10

    assert run_at_once(work, range(4), limit=3) == [0, 10, 20, 30]


def test_never_more_at_once_than_the_limit() -> None:
    lock = threading.Lock()
    running, most = 0, 0

    def work(_item: int) -> None:
        nonlocal running, most
        with lock:
            running += 1
            most = max(most, running)
        threading.Event().wait(0.01)
        with lock:
            running -= 1

    run_at_once(work, range(20), limit=3)
    assert 1 < most <= 3


def test_a_stop_starts_nothing_more_and_says_what_never_ran() -> None:
    seen: list[int] = []

    def work(item: int) -> int:
        seen.append(item)
        return item

    results = run_at_once(work, range(6), limit=1, stop_after=lambda r: r == 2)
    assert results == [0, 1, 2, None, None, None]
    assert seen == [0, 1, 2]


def test_the_first_files_exception_is_raised_after_every_started_one_ended() -> None:
    both_in = threading.Barrier(2, timeout=10)

    def work(item: int) -> int:
        both_in.wait()
        raise ValueError(f"item {item}")

    with pytest.raises(ValueError, match="item 0"):
        run_at_once(work, range(2), limit=2)


def test_no_thread_to_be_had_still_does_every_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(_self: threading.Thread) -> None:
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(threading.Thread, "start", refuse)
    assert run_at_once(str, range(5), limit=4) == ["0", "1", "2", "3", "4"]


def test_the_helpers_never_hold_the_program_open() -> None:
    """Closing the window must not wait for a copy: every helper is a daemon."""
    daemons: list[bool] = []
    both_in = threading.Barrier(2, timeout=10)

    def work(_item: int) -> None:
        both_in.wait()
        if threading.current_thread() is not caller:
            daemons.append(threading.current_thread().daemon)

    caller = threading.current_thread()
    run_at_once(work, range(2), limit=2)
    assert daemons == [True]


def test_steps_beside_each_other_share_one_allowance_of_helpers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two steps at once: each its own thread, and the helpers between them.

    With four files at once allowed there are three helpers in the program, so two
    steps have at most five files in hand, where a set of helpers each made eight.
    """
    monkeypatch.setattr(at_once, "files_at_once", lambda: 4)
    lock = threading.Lock()
    running, most = 0, 0

    def work(item: int) -> int:
        nonlocal running, most
        with lock:
            running += 1
            most = max(most, running)
        threading.Event().wait(0.01)
        with lock:
            running -= 1
        return item

    answers: dict[int, list[int | None]] = {}
    steps = [
        threading.Thread(
            target=lambda n=n: answers.update({n: run_at_once(work, range(30))})
        )
        for n in (1, 2)
    ]
    for step in steps:
        step.start()
    for step in steps:
        step.join(30)
    assert answers == {1: list(range(30)), 2: list(range(30))}
    assert 2 < most <= 5


def test_a_step_alone_has_every_helper_and_gives_every_turn_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Four files in hand together, twice over, and once more after a failure."""
    monkeypatch.setattr(at_once, "files_at_once", lambda: 4)
    for _ in range(2):
        together = threading.Barrier(4, timeout=10)
        assert len(run_at_once(lambda _item, b=together: b.wait(), range(8))) == 8

        def fails(item: int) -> None:
            raise OSError(f"file {item}")

        with pytest.raises(OSError, match="file 0"):
            run_at_once(fails, range(8))
    assert threading.active_count() == 1 or not [
        t for t in threading.enumerate() if t.name.startswith("platterpus-file")
    ]


@pytest.mark.parametrize(
    ("usable", "expected"), [(1, 1), (2, 1), (4, 3), (5, 4), (64, MOST_AT_ONCE)]
)
def test_one_core_is_left_for_the_window(
    monkeypatch: pytest.MonkeyPatch, usable: int, expected: int
) -> None:
    monkeypatch.setattr(
        at_once.os, "sched_getaffinity", lambda _pid: set(range(usable)), raising=False
    )
    assert files_at_once() == expected


def test_the_copies_really_are_made_at_the_same_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Three encodes must be in progress together, or the barrier times out."""
    monkeypatch.setattr(at_once, "files_at_once", lambda: 3)
    together = threading.Barrier(3, timeout=10)

    def runner(argv: list[str]) -> ToolRun:
        together.wait()
        Path(argv[-1]).write_bytes(b"copy")
        return ToolRun(exit_code=0, output="", argv=tuple(argv))

    flacs = [tmp_path / f"{n:02d}.flac" for n in range(1, 4)]
    result = transcode_files(flacs, fmt="wav", runner=runner)
    assert result.transcoded == 3 and result.ok
    assert Path(result.encoder_argv[-1]).name.startswith("01.wav"), (
        "the argv on the record is the first file's, whichever finished first"
    )


def test_ffmpeg_missing_stops_the_pass_and_counts_only_what_was_made(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(at_once, "files_at_once", lambda: 1)
    tried: list[str] = []

    def runner(argv: list[str]) -> ToolRun:
        tried.append(argv[-1])
        if len(tried) == 2:
            return ToolRun.failed_to_run("'ffmpeg' not found", tuple(argv))
        Path(argv[-1]).write_bytes(b"copy")
        return ToolRun(exit_code=0, output="", argv=tuple(argv))

    flacs = [tmp_path / f"{n:02d}.flac" for n in range(1, 6)]
    result = transcode_files(flacs, fmt="wav", runner=runner)
    assert result.transcoded == 1 and len(tried) == 2
    assert "'ffmpeg' not found" in (result.error or "")


@pytest.mark.skipif(_FFMPEG is None, reason="ffmpeg is not installed")
@pytest.mark.parametrize("fmt", ["mp3", "opus", "wavpack"])
def test_a_copy_made_beside_others_is_the_copy_made_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fmt: str
) -> None:
    """Real ffmpeg, both ways: the same bytes, loudness tags and all.

    Opus is compared as decoded audio and tags, because every Ogg file carries a
    random serial number of its own.
    """
    assert _FFMPEG is not None
    made: dict[int, list[str]] = {}
    for at_a_time in (1, 4):
        monkeypatch.setattr(at_once, "files_at_once", lambda n=at_a_time: n)
        folder = tmp_path / str(at_a_time)
        folder.mkdir()
        flacs = [folder / f"{n:02d}.flac" for n in range(1, 6)]
        for n, flac in enumerate(flacs, start=1):
            subprocess.run(
                [_FFMPEG, "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i",
                 f"sine=frequency={200 * n}:sample_rate=44100:duration={n / 2}",
                 "-ac", "2", "-sample_fmt", "s16", "-metadata", f"title=Tone {n}",
                 str(flac)],
                check=True,
            )  # fmt: skip
        result = transcode_files(flacs, fmt=fmt, binary=_FFMPEG)
        assert result.ok and result.transcoded == 5, result
        ext = transcode.extension_for(fmt)
        made[at_a_time] = [
            _fingerprint(flac.with_suffix(f".{ext}"), fmt) for flac in flacs
        ]
    assert made[1] == made[4]
    assert len(set(made[1])) == 5, "five different tones must give five fingerprints"


def _fingerprint(path: Path, fmt: str) -> str:
    if fmt != "opus":
        return hashlib.sha256(path.read_bytes()).hexdigest()
    assert _FFMPEG is not None
    argv = [_FFMPEG, "-nostdin", "-loglevel", "error", "-i", str(path)]
    pcm = subprocess.run(
        [*argv, "-f", "s16le", "-"], check=True, capture_output=True
    ).stdout
    tags = subprocess.run(
        [*argv, "-f", "ffmetadata", "-"], check=True, capture_output=True
    ).stdout
    # ffmetadata leaves out the audio stream's tags, where Ogg keeps them.
    raw = path.read_bytes()
    gain = raw[raw.find(b"R128_TRACK_GAIN") :][:24]
    return hashlib.sha256(pcm + tags + gain).hexdigest()
