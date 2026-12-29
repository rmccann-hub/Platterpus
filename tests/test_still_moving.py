"""TASKS R532 (issue #738): a slow disc scan is let finish, a stuck one is stopped.

The person's six scans were each killed at 300 s on track 10 to 14 of 19, each still
reading, and the message blamed the container's start. The scan now asks for one
track's block (``adapters/disc_look.py``) and ends when the drive stops answering
(``still_moving.py``). The whole-run tests here run a real child process.
"""

from __future__ import annotations

import stat
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from platterpus import still_moving
from platterpus.adapters import cyanrip_backend, disc_look
from platterpus.adapters.cyanrip_backend import CyanripImpl
from platterpus.adapters.disc_look import first_track_is_not_one
from platterpus.adapters.rip_backend import ProbeCancelled, RipError, first_own_line
from platterpus.killable import KillableCommand
from platterpus.still_moving import (
    DISC_SCAN,
    ONE_REQUEST,
    SAID_NOTHING,
    STILL_WORKING,
    WENT_QUIET,
    StillMoving,
    progress_words,
    unanswered_request,
)
from platterpus.ui.main_window_helpers import friendly_disc_scan_error

#: Two lines from the person's own log, one of each kind the ripper prints.
_WAITING = "Still waiting: the pregap search for track 3 has not returned after 10s"
_RETURNED = "the pregap search for track 3 returned after 12s"
_READING = "Still reading track 17 - the read for LSN 203412 has not returned after 40s"


class _Clock:
    """A clock the test sets."""

    def __init__(self) -> None:
        self.now: float = 1000.0

    def __call__(self) -> float:
        return self.now


def _watch() -> tuple[StillMoving, _Clock, list[str]]:
    clock, said = _Clock(), []
    return StillMoving(DISC_SCAN, on_words=said.append, clock=clock), clock, said


def _ask_each_second(watch: StillMoving, clock: _Clock, seconds: float) -> bool:
    """Ask as the waiting thread does; True as soon as the run would be stopped."""
    end = clock.now + seconds
    while clock.now < end:
        clock.now += 1.0
        if watch.check():
            return True
    return False


# ---- when a run is stopped ----------------------------------------------------


def test_the_persons_slow_scan_is_let_finish() -> None:
    """28 s a track for 19 tracks: 532 s in all, killed at 300 s until now."""
    watch, clock, _said = _watch()
    for track in range(1, 20):
        assert not _ask_each_second(watch, clock, 28.0), (track, watch.why)
        watch.hear(f"Track {track} info:\n")
    assert clock.now - 1000.0 > 500.0 and watch.why == ""


def test_a_quiet_look_before_the_header_is_let_finish() -> None:
    """One line, then nine minutes of searches the ripper says nothing about."""
    watch, clock, _said = _watch()
    watch.hear("Opening drive /dev/sr0...\n")
    assert not _ask_each_second(watch, clock, 540.0)


@pytest.mark.parametrize(
    ("line", "seconds", "why"),
    [
        ("", DISC_SCAN.first_line_s, SAID_NOTHING),
        ("ripping", DISC_SCAN.first_line_s, SAID_NOTHING),  # the container's name
        ("Opening drive...", DISC_SCAN.quiet_s, WENT_QUIET),
        # The line says 10 s had gone by when it was printed, so 290 are left.
        (_WAITING, DISC_SCAN.one_request_s - 10.0, ONE_REQUEST),
        (_READING, DISC_SCAN.one_request_s - 40.0, ONE_REQUEST),
    ],
)
def test_a_run_that_does_not_move_is_stopped_and_says_why(
    line: str, seconds: float, why: str
) -> None:
    watch, clock, _said = _watch()
    if line:
        watch.hear(line)
    assert not _ask_each_second(watch, clock, seconds - 2.0)
    assert _ask_each_second(watch, clock, 3.0)
    assert watch.why.startswith(why)


def test_a_stuck_drive_that_keeps_saying_so_is_still_stopped() -> None:
    """The ripper repeats its line every 10 s. Those lines are not progress."""
    watch, clock, _said = _watch()
    watch.hear("Opening drive...")
    for waited in range(10, 600, 10):
        if _ask_each_second(watch, clock, 10.0):
            break
        watch.hear(
            f"Still waiting: the pregap search for track 3 has not returned "
            f"after {waited}s"
        )
    assert watch.why.startswith(ONE_REQUEST)
    assert "pregap search for track 3" in watch.why
    assert 300.0 <= clock.now - 1000.0 <= 320.0


def test_a_request_that_was_answered_no_longer_counts() -> None:
    watch, clock, _said = _watch()
    watch.hear(_WAITING)
    clock.now += 2.0
    watch.hear(_RETURNED)
    assert not _ask_each_second(watch, clock, 500.0)


# ---- reading the ripper's two lines -------------------------------------------


def test_both_of_the_rippers_lines_are_read() -> None:
    assert unanswered_request(_WAITING + "\n") == (
        "the pregap search for track 3",
        10.0,
    )
    assert unanswered_request(_READING) == ("reading track 17", 40.0)


@pytest.mark.parametrize(
    "line",
    ["", _RETURNED, "Still waiting:", f"x {_WAITING}", f"{_WAITING} or so", "ripping"],
)
def test_near_misses_are_not_read(line: str) -> None:
    assert unanswered_request(line) is None


@given(st.text(max_size=400))
def test_reading_any_line_never_raises(line: str) -> None:
    unanswered_request(line)
    watch, clock, _said = _watch()
    watch.hear(line)
    clock.now += 5000.0
    assert watch.check() is True  # and every silence ends


# ---- what the person is told meanwhile ----------------------------------------


def test_the_words_change_once_a_minute_and_name_an_unanswered_drive() -> None:
    watch, clock, said = _watch()
    watch.hear("Opening drive...")
    _ask_each_second(watch, clock, 185.0)
    assert [words.split(" so far")[0] for words in said] == [
        "reading disc… 20 s",
        "reading disc… 1 min",
        "reading disc… 2 min",
        "reading disc… 3 min",
    ]
    assert "slow drive" in said[-1]
    watch.hear(_WAITING)
    _ask_each_second(watch, clock, 25.0)
    assert "has not answered for 30 s" in said[-1] and "Force stop" in said[-1]


@given(st.floats(min_value=0, max_value=4000), st.floats(min_value=0, max_value=4000))
def test_the_words_are_one_short_line_or_none(gone: float, waited: float) -> None:
    words = progress_words(gone, waited)
    assert "\n" not in words and len(words) < 120
    assert (words == "") is (gone < 20.0)


@pytest.mark.parametrize(
    ("why", "says", "not_says"),
    [
        (f"{ONE_REQUEST} for 300s (reading track 3)", "wipe it", "container"),
        (f"{WENT_QUIET} for 600s", "after a long wait", "container"),
        (STILL_WORKING, "after a long wait", "container"),
        (SAID_NOTHING, "ripping container", "wipe it"),
    ],
)
def test_the_advice_fits_the_reason(why: str, says: str, not_says: str) -> None:
    """The person was told five times that the first scan starts the container."""
    text = friendly_disc_scan_error(f"cyanrip timed out after 300s: {why}")
    assert says in text and not_says not in text
    assert "Rescan disc" in text


# ---- the runner ----------------------------------------------------------------


def test_the_runner_stops_a_child_its_caller_gives_up_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Asked on the waiting thread; what the child had said is kept."""
    import subprocess

    from platterpus import killable

    monkeypatch.setattr(killable, "STOP_EARLY_ASKED_EVERY_S", 0.05)
    heard = threading.Event()
    code = "print('one line', flush=True)\nimport time\ntime.sleep(60)\n"
    began = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired) as caught:
        KillableCommand("early").run(
            [sys.executable, "-u", "-c", code],
            timeout=50,
            on_line=lambda _line: heard.set(),
            stop_early=heard.is_set,
        )
    assert time.monotonic() - began < 20.0
    assert "one line" in str(caught.value.output)


# ---- the scan, against a stand-in ripper that is a real process ----------------

_RIPPER = """#!{python} -u
import sys, time
args = sys.argv[1:]
open({log!r}, "a", encoding="utf-8").write(" ".join(args) + "\\n")
{body}
"""

_HEADER = """
print("cyanrip 0.9.4 (platterpus-fork-g178ed48)")
print("DiscID:        abcdefghijklmnopqrstuvwxyz1-")
print("Disc tracks:    3")
"""


def _ripper(tmp_path: Path, body: str) -> tuple[CyanripImpl, Callable[[], str]]:
    log = tmp_path / "asked.txt"
    script = tmp_path / "cyanrip"
    script.write_text(
        _RIPPER.format(python=sys.executable, log=str(log), body=body),
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return CyanripImpl(str(script)), lambda: log.read_text(encoding="utf-8")


@pytest.fixture
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    """The same rules with every limit a hundredth or less, asked 20 times a second."""
    from platterpus import killable

    monkeypatch.setattr(killable, "STOP_EARLY_ASKED_EVERY_S", 0.05)
    monkeypatch.setattr(
        cyanrip_backend,
        "DISC_SCAN",
        replace(DISC_SCAN, first_line_s=20.0, one_request_s=12.0, quiet_s=1.0),
    )


def test_a_scan_asks_for_one_track_and_reads_the_header(tmp_path: Path) -> None:
    backend, asked = _ripper(tmp_path, _HEADER)
    info = backend.disc_info("/dev/sr0")
    assert info.num_tracks == 3
    assert asked() == "-I -N -l 1 -d /dev/sr0\n"
    backend.disc_info("/dev/sr0", every_track=True)
    assert asked().splitlines()[-1] == "-I -N -d /dev/sr0"


@pytest.mark.parametrize("count", ["2 tracks", "1 track", "1 tracks"])
def test_the_refusal_is_known_for_any_number_of_tracks(count: str) -> None:
    assert first_track_is_not_one(
        f"Opening drive...\nInvalid rip index 1, list has {count}!"
    )


def test_a_disc_whose_first_track_is_not_one_is_read_in_full(tmp_path: Path) -> None:
    """cyanrip refuses `-l 1` there, before its header (measured with `.42`)."""
    backend, asked = _ripper(
        tmp_path,
        'if "-l" in args:\n'
        '    print("ripping\\nChecking /dev/sr0 for cdrom...\\n\\nOpening drive...")\n'
        '    print("AccurateRip has no entry for this disc.")\n'
        '    print("Invalid rip index 1, list has 2 tracks!")\n'
        "    sys.exit(64)\n" + _HEADER,
    )
    assert backend.disc_info("/dev/sr0").num_tracks == 3
    assert asked().splitlines() == ["-I -N -l 1 -d /dev/sr0", "-I -N -d /dev/sr0"]


def test_another_failure_is_not_tried_twice(tmp_path: Path) -> None:
    backend, asked = _ripper(
        tmp_path, 'print("Unable to init cddap context!")\nsys.exit(1)\n'
    )
    with pytest.raises(RipError, match="Unable to init cddap context"):
        backend.disc_info("/dev/sr0")
    assert len(asked().splitlines()) == 1


def test_a_scan_that_goes_on_moving_outlasts_every_limit_but_the_last(
    tmp_path: Path, quick: None
) -> None:
    """Twice the quiet limit in all, with a line every quarter of it."""
    backend, _asked = _ripper(
        tmp_path,
        "for n in range(8):\n    print('Track', n)\n    time.sleep(0.25)\n" + _HEADER,
    )
    assert backend.disc_info("/dev/sr0").num_tracks == 3


def test_a_scan_that_stops_moving_is_ended_and_says_which_limit(
    tmp_path: Path, quick: None
) -> None:
    backend, _asked = _ripper(tmp_path, "print('Opening drive')\ntime.sleep(60)\n")
    with pytest.raises(RipError, match="timed out after") as caught:
        backend.disc_info("/dev/sr0")
    assert WENT_QUIET in str(caught.value)


def test_a_scan_still_at_work_at_the_last_bound_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, quick: None
) -> None:
    monkeypatch.setattr(
        cyanrip_backend, "DISC_SCAN", replace(DISC_SCAN, whole_run_s=1.0)
    )
    backend, _asked = _ripper(
        tmp_path, "while True:\n    print('Track')\n    time.sleep(0.1)\n"
    )
    with pytest.raises(RipError, match=STILL_WORKING):
        backend.disc_info("/dev/sr0")


def test_a_drive_that_does_not_answer_is_named(tmp_path: Path, quick: None) -> None:
    backend, _asked = _ripper(
        tmp_path, f"print({_WAITING.replace('10s', '15s')!r})\ntime.sleep(60)\n"
    )
    with pytest.raises(RipError) as caught:
        backend.disc_info("/dev/sr0")
    assert ONE_REQUEST in str(caught.value)
    assert "the pregap search for track 3" in str(caught.value)


def test_a_cancelled_scan_is_not_run_again(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[list[str]] = []

    def _cancelled(_self: object, args: list[str], *_a: object, **_k: object) -> str:
        asked.append(args)
        raise ProbeCancelled("Invalid rip index 1, list has 2 tracks!")

    monkeypatch.setattr(CyanripImpl, "_run", _cancelled)
    with pytest.raises(ProbeCancelled):
        CyanripImpl("cyanrip").disc_info("/dev/sr0")
    assert len(asked) == 1


# ---- the family: every other look at the disc ----------------------------------


def test_every_look_at_the_disc_asks_for_one_track() -> None:
    from platterpus.adapters.drive_declarations_probe import probe_args
    from platterpus.adapters.speed_check_read import toc_args

    for tag in ("platterpus-fork-g178ed48", "release"):
        for args in (
            disc_look.look_args("/dev/sr0"),
            probe_args("/dev/sr0", tag),
            toc_args("/dev/sr0", tag),
        ):
            assert args[args.index("-l") + 1] == "1" and "-N" in args and "-I" in args
        assert "-l" not in probe_args("/dev/sr0", tag, every_track=True)
        assert "-l" not in toc_args("/dev/sr0", tag, every_track=True)


def test_an_hour_long_scan_is_not_started_again() -> None:
    from platterpus.disc_probe_retry import failure_is_retryable

    assert not failure_is_retryable(f"cyanrip timed out after 3600s: {STILL_WORKING}")
    assert failure_is_retryable(f"cyanrip timed out after 300s: {ONE_REQUEST}")


def test_drive_setups_two_looks_keep_the_rules_with_a_nearer_end() -> None:
    for limits in (still_moving.SETUP_LOOK, still_moving.OFFSET_SEARCH):
        assert limits.whole_run_s < DISC_SCAN.whole_run_s
        assert replace(limits, whole_run_s=DISC_SCAN.whole_run_s) == DISC_SCAN


# ---- R533: the container's name is not the ripper's words -----------------------


def test_a_failure_does_not_say_the_containers_name() -> None:
    assert first_own_line("ripping\nError: no such device\n") == "Error: no such device"
    assert first_own_line("ripping\n") == ""
