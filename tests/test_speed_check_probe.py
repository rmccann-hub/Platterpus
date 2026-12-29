# SPDX-License-Identifier: GPL-3.0-only
"""The speed check against pretend drives, and one real child (TASKS R457).

The drives: one that obeys, one that takes the request and reads as before, one that
is slow to change, one that dies, and the ways a disc or the drive's own habits could
be taken for an answer. ``pretend_speed_drive`` says what it copies from cyanrip.
"""

from __future__ import annotations

import stat
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from pretend_speed_drive import PretendDrive, info_output

from platterpus import speed_answer
from platterpus.adapters import rip_backend, speed_check_probe
from platterpus.deps import fork_source
from platterpus.speed_answer import IGNORES, NOT_DETERMINED, OBEYS

TAG = fork_source.FORK_EXPECTED_BUILD_TAG


def _check(
    monkeypatch: pytest.MonkeyPatch, drive: PretendDrive, tag: str = TAG
) -> speed_check_probe.SpeedCheckReading:
    monkeypatch.setattr(speed_check_probe, "run_capture", drive.run_capture)
    return speed_check_probe.check("/x/cyanrip", "/dev/sr0", tag, clock=drive.clock)


def _speeds_asked(drive: PretendDrive) -> list[int]:
    """The ``-S`` of each run, 0 where none was sent, in order."""
    return [int(a[a.index("-S") + 1]) if "-S" in a else 0 for a in drive.argvs]


def test_a_disc_with_no_track_1_is_checked_all_the_same(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The track list is asked for with ``-l 1``, which cyanrip refuses on a disc whose
    first track is not number 1; it is asked again in full, once (TASKS R532)."""
    drive = PretendDrive(own_x=40.0)
    refused: list[list[str]] = []

    def run(tool: str, binary: str, args: list[str], **kw: Any) -> tuple[int, str]:
        if "-I" in args and "-l" in args:
            refused.append(list(args))
            return 64, "Invalid rip index 1, list has 14 tracks!\n"
        return drive.run_capture(tool, binary, args, **kw)

    monkeypatch.setattr(speed_check_probe, "run_capture", run)
    got = speed_check_probe.check("/x/cyanrip", "/dev/sr0", TAG, clock=drive.clock)
    assert got.answer.state == OBEYS, got
    assert len(refused) == 1, "the put-back asked for a track the disc does not have"


def test_a_drive_that_obeys_is_found_out(monkeypatch: pytest.MonkeyPatch) -> None:
    drive = PretendDrive(own_x=40.0)
    got = _check(monkeypatch, drive)
    assert got.answer.state == OBEYS, got
    assert got.answer.at_asked_x == pytest.approx(4.0, abs=0.3)
    assert got.answer.own_x is not None and 25 < got.answer.own_x < 40
    # The track list, its own speed, 4x, and back up: the drive is not left at 4x.
    assert _speeds_asked(drive) == [0, 0, 4, 72]
    assert drive.asked_x == 72
    assert got.answer.ripper == TAG and got.answer.measured_at.endswith("+00:00")
    assert speed_answer.drive_obeys(got.answer, "") is True


def test_a_drive_that_ignores_the_request_is_found_out(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The BDR-209D: takes 4x, reports no error, reads as before. It is asked
    twice, and told to go back up in case it is only very slow to change."""
    drive = PretendDrive(own_x=17.0, obeys=False)
    got = _check(monkeypatch, drive)
    assert got.answer.state == IGNORES, got
    assert _speeds_asked(drive) == [0, 0, 4, 4, 72]
    assert speed_answer.drive_obeys(got.answer, "") is False


def test_a_drive_that_is_slow_to_change_still_obeys(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """It changes 12 s after the request, some 4 s into the read. Only the last ten
    seconds count, so the fast start decides nothing."""
    drive = PretendDrive(lag_s=12.0)
    assert _check(monkeypatch, drive).answer.state == OBEYS


@pytest.mark.parametrize("lag_s", [18.0, 23.0, 27.0, 35.0])
def test_a_drive_that_takes_half_a_minute_to_change_is_never_said_to_ignore(
    monkeypatch: pytest.MonkeyPatch, lag_s: float
) -> None:
    """It reads the whole 4x read, or the start of its window, as fast as before. That
    is why 4x is asked for twice before "no slower" is believed (sweep of 2026-12-28:
    19 of 288 pretend drives that obeyed were called deaf with one request)."""
    drive = PretendDrive(own_x=17.0, lag_s=lag_s)
    got = _check(monkeypatch, drive)
    assert got.answer.state != IGNORES, got
    if lag_s > 25:  # nothing of it is in the first 4x read, so the second is needed
        assert _speeds_asked(drive)[:4] == [0, 0, 4, 4]


def test_a_drive_that_speeds_up_as_slowly_is_told_to_all_the_same(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nothing to save, and still it is not left at 4x: full speed was its last order."""
    drive = PretendDrive(lag_s=23.0)
    got = _check(monkeypatch, drive)
    assert got.answer.why == speed_answer.WHY_NOT_BACK
    assert _speeds_asked(drive) == [0, 0, 4, 4, 72]


def test_a_check_with_no_answer_puts_the_speed_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A small fall both times: the drive was told 4x and no read asked it back, so a
    run that reads nothing does (cyanrip does this itself only from `.42`)."""
    drive = PretendDrive(own_x=12.0, lowest_x=8.0)
    got = _check(monkeypatch, drive)
    assert got.answer.why == speed_answer.WHY_SMALL_FALL
    assert _speeds_asked(drive) == [0, 0, 4, 4, 72]
    assert "-I" in drive.argvs[-1]


def test_the_whole_check_has_one_time_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """A drive that takes 150 s to start each read: the last one gets what is left of
    ten minutes, and the put-back after it a minute of its own."""
    drive = PretendDrive(start_s=speed_check_probe.SLOW_LOOK_S)
    limits: list[float] = []

    def run_capture(*args: object, **kwargs: object) -> tuple[int, str]:
        limits.append(float(str(kwargs["timeout"])))
        drive.start_s = 150.0 if len(limits) > 1 else drive.start_s
        return drive.run_capture(*args, **kwargs)  # type: ignore[arg-type]  # as is

    monkeypatch.setattr(speed_check_probe, "run_capture", run_capture)
    got = speed_check_probe.check("/x/cyanrip", "/dev/sr0", TAG, clock=drive.clock)
    assert got.answer.why == speed_answer.WHY_RIPPER
    assert "timed out" in got.said
    assert limits == [300.0, 180.0, 180.0, pytest.approx(165, abs=8), 60.0]


@pytest.mark.parametrize("start_s", [speed_check_probe.SLOW_LOOK_S + 1, 299.0, 400.0])
def test_a_drive_slow_to_look_at_a_disc_is_not_read_for_the_check(
    monkeypatch: pytest.MonkeyPatch, start_s: float
) -> None:
    """Issue #738's drive takes minutes to look at a disc, and every run looks before it
    reads. Each read was killed at 180 s before it began, and up to four were tried."""
    drive = PretendDrive(start_s=start_s)
    got = _check(monkeypatch, drive)
    assert (got.answer.state, got.answer.why) == (
        NOT_DETERMINED,
        speed_answer.WHY_SLOW_LOOK,
    )
    assert len(drive.argvs) == 1, "it was read all the same"
    assert speed_answer.drive_obeys(got.answer, "") is None
    assert got.said


def test_a_drive_that_dies_partway_is_not_determined_and_says_why(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    drive = PretendDrive(fails_on=2)
    got = _check(monkeypatch, drive)
    assert (got.answer.state, got.answer.why) == (
        NOT_DETERMINED,
        speed_answer.WHY_RIPPER,
    )
    assert "exited 1" in got.said
    assert _speeds_asked(drive)[-1] == 72  # and it is not left at 4x


@pytest.mark.parametrize("run", [0, 1, 3])
def test_a_failure_in_any_other_run_is_not_determined(
    monkeypatch: pytest.MonkeyPatch, run: int
) -> None:
    got = _check(monkeypatch, PretendDrive(fails_on=run))
    assert got.answer.state == NOT_DETERMINED
    assert got.answer.why == speed_answer.WHY_RIPPER
    assert got.said


def test_a_missing_ripper_is_said_in_its_own_words(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    got = _check(monkeypatch, PretendDrive(fails_on=0, failure="missing"))
    assert got.answer.why == speed_answer.WHY_RIPPER
    assert "not found" in got.said


def test_a_drive_that_rounds_up_to_its_own_lowest_speed_obeyed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Asked for 4x it goes to 8x. It obeys, but nobody may be sent for 4x and 2x on
    a disc it reads at 8x already: that is what `drive_obeys` None says."""
    got = _check(monkeypatch, PretendDrive(own_x=40.0, lowest_x=8.0))
    assert got.answer.state == OBEYS
    assert got.answer.at_asked_x == pytest.approx(8.0, abs=0.5)
    assert speed_answer.drive_obeys(got.answer, "") is None


def test_a_drive_that_answers_with_an_error_and_reads_on_ignores(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    drive = PretendDrive(own_x=17.0, speed_line="refused")
    got = _check(monkeypatch, drive)
    assert (got.answer.state, got.answer.why) == (IGNORES, speed_answer.WHY_REFUSED)
    assert _speeds_asked(drive) == [0, 0, 4]


def test_a_speed_line_nobody_knows_is_not_an_answer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    got = _check(monkeypatch, PretendDrive(speed_line="somewhat slower, perhaps"))
    assert got.answer.why == speed_answer.WHY_NOT_ASKED


def test_a_drive_that_slowed_by_itself_does_not_pass_for_one_that_obeys(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The rig's drive has moved between 40x and 14x by itself (R255). A drive that
    ignores requests and happens to slow before the second read stays slow at the
    third, and that is what the third read is for."""
    drive = PretendDrive(own_x=40.0, obeys=False, changes_on=2, own_after_x=14.0)
    got = _check(monkeypatch, drive)
    assert (got.answer.state, got.answer.why) == (
        NOT_DETERMINED,
        speed_answer.WHY_NOT_BACK,
    )


@pytest.mark.parametrize("own", [8.0, 10.0, 17.0, 40.0, 48.0])
@pytest.mark.parametrize("obeys", [True, False])
def test_the_drives_memory_never_makes_a_wrong_answer(
    monkeypatch: pytest.MonkeyPatch, own: float, obeys: bool
) -> None:
    """95 s of audio handed over at once, whatever the speed: never the wrong one."""
    got = _check(monkeypatch, PretendDrive(own_x=own, obeys=obeys, cache_s=95.0))
    assert got.answer.state in ((OBEYS if obeys else IGNORES), NOT_DETERMINED), got


def test_a_disc_read_slowly_by_itself_says_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A drive at 4x of its own accord cannot be seen to obey 4x."""
    got = _check(monkeypatch, PretendDrive(own_x=4.5, obeys=False))
    assert (got.answer.state, got.answer.why) == (
        NOT_DETERMINED,
        speed_answer.WHY_ALREADY_SLOW,
    )


def test_a_scratched_disc_says_nothing_about_the_drive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    disc_s = 14 * 270.0
    scratches = tuple(disc_s - 1080 + n * 20 for n in range(40))
    got = _check(monkeypatch, PretendDrive(scratches=scratches))
    assert (got.answer.state, got.answer.why) == (
        NOT_DETERMINED,
        speed_answer.WHY_READ_ERRORS,
    )


@pytest.mark.parametrize(
    ("lengths", "why"),
    [
        ((180.0,), speed_answer.WHY_SHORT),
        ((), speed_answer.WHY_NO_TOC),
        ((60.0, 90.0, 100.0), speed_answer.WHY_SHORT),
    ],
)
def test_a_short_disc_or_none_is_not_read(
    monkeypatch: pytest.MonkeyPatch, lengths: tuple[float, ...], why: str
) -> None:
    drive = PretendDrive(lengths=lengths)
    got = _check(monkeypatch, drive)
    assert (got.answer.state, got.answer.why) == (NOT_DETERMINED, why)
    assert len(drive.argvs) == 1  # the track list, and no audio at all


def test_a_build_that_cannot_stop_a_read_is_never_started(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    drive = PretendDrive()
    got = _check(monkeypatch, drive, tag="release")
    assert got.answer.why == speed_answer.WHY_OLD_RIPPER
    assert drive.argvs == []


def test_nothing_is_left_behind_and_nothing_goes_near_the_music(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Every read had a folder of its own in the temporary folder, gone afterwards,
    and so are the stop files."""
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    drive = PretendDrive()
    assert _check(monkeypatch, drive).answer.state == OBEYS
    assert drive.folder_seen == [True] * 4
    assert len(set(drive.folders)) == 4
    assert all(folder.parent == tmp_path for folder in drive.folders)
    assert list(tmp_path.iterdir()) == []


def test_a_full_disk_stops_it_before_anything_is_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    drive = PretendDrive()
    monkeypatch.setattr(
        speed_check_probe.shutil,
        "disk_usage",
        lambda _path: SimpleNamespace(free=1000),
    )
    got = _check(monkeypatch, drive)
    assert got.answer.why == speed_answer.WHY_NO_FILE
    assert len(drive.argvs) == 1


def test_every_run_passes_the_chokepoint_and_none_ejects(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    checked: list[list[str]] = []
    real = speed_check_probe.assert_metadata_lookup_disabled
    monkeypatch.setattr(
        speed_check_probe,
        "assert_metadata_lookup_disabled",
        lambda argv: (checked.append(argv), real(argv))[1],
    )
    drive = PretendDrive()
    _check(monkeypatch, drive)
    assert [argv[1:] for argv in checked] == drive.argvs
    for argv in drive.argvs:
        assert "-N" in argv and "-Q" not in argv
        assert argv[argv.index("-d") + 1] == "/dev/sr0"
    for argv in drive.argvs[1:]:
        assert argv[argv.index("-P") + 1] == "0"
        assert argv[argv.index("-s") + 1] == "0"


def test_a_stop_between_two_runs_starts_no_other(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    drive = PretendDrive()
    monkeypatch.setattr(speed_check_probe, "run_capture", drive.run_capture)
    with pytest.raises(rip_backend.ProbeCancelled):
        speed_check_probe.check(
            "/x/cyanrip",
            "/dev/sr0",
            TAG,
            should_stop=lambda: len(drive.argvs) >= 2,
            clock=drive.clock,
        )
    assert len(drive.argvs) == 2


def test_a_stop_during_a_run_is_passed_on_not_saved_as_an_answer(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    with pytest.raises(rip_backend.ProbeCancelled):
        _check(monkeypatch, PretendDrive(fails_on=2, failure="cancelled"))
    assert list(tmp_path.iterdir()) == []


def test_it_says_which_read_it_is_on(monkeypatch: pytest.MonkeyPatch) -> None:
    drive = PretendDrive()
    said: list[str] = []
    monkeypatch.setattr(speed_check_probe, "run_capture", drive.run_capture)
    speed_check_probe.check(
        "/x/cyanrip", "/dev/sr0", TAG, on_step=said.append, clock=drive.clock
    )
    assert said == [
        speed_check_probe.STEP_TOC,
        speed_check_probe.STEP_OWN,
        speed_check_probe.STEP_ASKED,
        speed_check_probe.STEP_BACK,
    ]


def test_the_stop_really_kills_a_real_child(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Through the real runner: a ripper that hangs is gone when setup is stopped."""
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    ripper = tmp_path / "bin" / "cyanrip"
    ripper.parent.mkdir()
    ripper.write_text(
        "#!/bin/sh\n"
        'case " $* " in *" -I "*)\n'
        f"cat <<'EOT'\n{info_output((270.0,) * 14)}EOT\n"
        "exit 0;;\nesac\n"
        f"touch {tmp_path}/bin/reading\n"
        "exec sleep 60\n"
    )
    ripper.chmod(ripper.stat().st_mode | stat.S_IXUSR)
    ended: list[object] = []

    def run() -> None:
        try:
            ended.append(speed_check_probe.check(str(ripper), "/dev/sr0", TAG))
        except rip_backend.ProbeCancelled as exc:
            ended.append(exc)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 30
    while not (tmp_path / "bin" / "reading").exists():
        assert time.monotonic() < deadline and thread.is_alive()
        time.sleep(0.02)
    rip_backend.SPEED_PROBE.cancel()
    thread.join(timeout=20)
    assert not thread.is_alive()
    assert isinstance(ended[0], rip_backend.ProbeCancelled)
    assert [p.name for p in tmp_path.iterdir()] == ["bin"]


def test_the_backends_cancel_reaches_this_check(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from platterpus.adapters.cyanrip_backend import CyanripImpl

    stopped: list[bool] = []
    monkeypatch.setattr(rip_backend.SPEED_PROBE, "cancel", lambda: stopped.append(True))
    CyanripImpl().cancel_setup()
    assert stopped == [True]
