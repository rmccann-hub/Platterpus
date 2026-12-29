# SPDX-License-Identifier: GPL-3.0-only
"""Run drive setup's speed check: a few short timed reads with cyanrip (R457).

``speed_check_rule`` says where to read and what the reads mean; this module makes
them. It is one more route to the ripper, so it obeys what every route does: the
host-exported ``~/.local/bin/cyanrip`` (Critical rule #3), the argv through the one
chokepoint, the child in a killable slot of its own
(:data:`platterpus.adapters.rip_backend.SPEED_PROBE`), which Set up drive's cancel
kills. **Platterpus sends the drive no command itself**: ``-S`` is cyanrip's, the one
a rip's slower passes send.

**The runs, in order:** ``-N -I`` for the track list; a read at the drive's own speed;
the same with ``-S 4``, once more when that was no slower; and, when it was, the same
with ``-S 72``, which asks for the drive's best (a drive takes the nearest it has).

**How a read is ended after 20 s.** By ``--stop-track-file``, the way *Stop this track*
does it: the read stops cleanly, cyanrip closes its files and exits 0. A kill would do
it too, and could leave the drive busy. So a build without that option is not asked at
all, and the answer is *not determined* with that reason.

**Where the audio goes.** ``-I`` reads no audio and cyanrip has no "read and throw
away", so each read writes a FLAC. It goes to a fresh folder in the system's temporary
folder, never the music folder, and the folder is removed when the read ends.

BLOCKING, about a minute and a half, never past :data:`CHECK_TIMEOUT_S`: only the
setup worker's thread, and a script step's, call :func:`check`.
"""

from __future__ import annotations

import logging
import shutil
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

from platterpus import speed_answer, speed_check_place, speed_check_rule
from platterpus.adapters.cyanrip_backend import assert_metadata_lookup_disabled
from platterpus.adapters.disc_look import first_track_is_not_one
from platterpus.adapters.rip_backend import (
    ProbeCancelled,
    RipError,
    ripper_failure_words,
    run_capture,
)
from platterpus.adapters.speed_check_read import (
    Meter,
    SpeedRead,
    outcome,
    read_args,
    toc_args,
)
from platterpus.deps import fork_source
from platterpus.diagnostics import bounded_chars
from platterpus.parsers.cyanrip_info import parse_cyanrip_info
from platterpus.settings_validation import READ_SPEED_MAX
from platterpus.speed_answer import ASKED_X, SpeedAnswer
from platterpus.speed_check_place import Place
from platterpus.speed_check_rule import Verdict
from platterpus.stop_track import create_stop_file, remove_stop_file
from platterpus.submit_url_toc import toc_from_submit_url

log = logging.getLogger(__name__)

#: As long as a disc probe may take on a cold container (the disc probe's bound).
TOC_TIMEOUT_S: Final[float] = 300.0
#: One read: about 8 s for the drive to start, :data:`~.speed_check_rule.READ_S`, and
#: a second for each further track; the rest is room for a drive that struggles.
READ_TIMEOUT_S: Final[float] = 180.0
#: Every run looks at the whole disc before it reads, for as long as the track list took
#: (minutes on a slow drive, issue #738). Longer than this, a read would be killed by
#: its own limit before it began, up to four times, and leave the drive busy.
SLOW_LOOK_S: Final[float] = 90.0
#: The whole check, however its runs share it: what the window says it may take.
CHECK_TIMEOUT_S: Final[float] = 600.0
#: Asking for full speed again reads nothing but the track list, and comes after.
_PUT_BACK_TIMEOUT_S: Final[float] = 60.0
#: What one read can write: 20 s at 52x is 180 MB of audio before FLAC shrinks it.
#: Less free than this and nothing is read, so the check cannot fill the disk.
_LEAST_FREE_BYTES: Final[int] = 300 * 1024 * 1024

#: What each step says while it runs; the setup window shows it with the time left.
STEP_TOC: Final[str] = "finding a place on the disc to read"
STEP_OWN: Final[str] = "reading at the drive's own speed"
STEP_ASKED: Final[str] = f"reading again, asking for {ASKED_X}×"
STEP_AGAIN: Final[str] = f"no slower so far; asking for {ASKED_X}× once more"
STEP_BACK: Final[str] = "it slowed down; reading once more at full speed to be sure"
STEP_PUT_BACK: Final[str] = "asking the drive for its full speed again"


@dataclass(frozen=True)
class SpeedCheckReading:
    """The check's answer, and cyanrip's own words when a run of it failed.

    ``said`` is for the window and the log; the profile keeps the answer alone,
    because the words can name a file in a home folder (``speed_answer``).
    """

    answer: SpeedAnswer
    said: str = ""


class _Stop(Exception):
    """The check ends here with a reason, and cyanrip's words where there are some."""

    def __init__(self, why: str, said: str = "") -> None:
        super().__init__(why)
        self.why: str = why
        self.said: str = said


def _exited(code: int, output: str) -> _Stop:
    """The reason a run that failed ends the check, with cyanrip's own sentence."""
    words = ripper_failure_words(output)
    return _Stop(
        speed_answer.WHY_RIPPER,
        f"cyanrip exited {code}" + (f": {words}" if words else ""),
    )


class _Check:
    """One check: what its runs share, so each step below reads as one sentence."""

    def __init__(
        self,
        binary: str,
        device: str,
        build_tag: str,
        on_step: Callable[[str], None],
        should_stop: Callable[[], bool],
        clock: Callable[[], float],
    ) -> None:
        self._binary: str = binary
        self._device: str = device
        self._tag: str = build_tag
        self._on_step: Callable[[str], None] = on_step
        self._should_stop: Callable[[], bool] = should_stop
        self._clock: Callable[[], float] = clock
        self._ends_at: float = clock() + CHECK_TIMEOUT_S
        #: The disc's first track is not number 1, so a look asks for every track
        #: (``disc_look.py``).
        self._every_track: bool = False
        #: The drive was told 4x and has not been told otherwise since.
        self.left_slow: bool = False

    def _run(
        self,
        words: str,
        args: list[str],
        folder: Path,
        timeout: float,
        on_line: Callable[[str], None] | None = None,
        foreseen: Callable[[str], bool] | None = None,
    ) -> tuple[int, str]:
        """One cyanrip run: its exit code and output. No run at all is a :class:`_Stop`."""
        # Asked BEFORE each run: a cancel kills the run it finds, and one that lands
        # between two runs finds none, so without this the next would start.
        if self._should_stop():
            raise ProbeCancelled("the speed check was stopped")
        self._on_step(words)
        # Critical rule #12: `-N` and the ranges are checked, not assumed.
        assert_metadata_lookup_disabled(["cyanrip", *args])
        try:
            return run_capture(
                "cyanrip",
                self._binary,
                args,
                timeout=timeout,
                stdin_devnull=True,
                cwd=folder,
                slot="speed",
                on_line=on_line,
                foreseen=foreseen,
            )
        except ProbeCancelled:
            raise
        except (RipError, OSError) as exc:
            raise _Stop(speed_answer.WHY_RIPPER, str(exc)) from exc

    def _within(self, limit: float) -> float:
        """``limit``, or what is left of the check's own time when that is less."""
        # A run that uses up what is left is stopped by it, which ends the check, so
        # there is always something left here; the floor is for a clock that says not.
        return max(1.0, min(limit, self._ends_at - self._clock()))

    def place(self) -> Place:
        """Where on the disc to read, from the disc's own track list."""
        began = self._clock()
        with tempfile.TemporaryDirectory(prefix="platterpus-speed-") as folder:
            try:
                code, output = self._run(
                    STEP_TOC,
                    toc_args(self._device, self._tag, every_track=self._every_track),
                    Path(folder),
                    self._within(TOC_TIMEOUT_S),
                    foreseen=None if self._every_track else first_track_is_not_one,
                )
            except _Stop as stop:
                if "timed out" in stop.said:
                    raise _Stop(speed_answer.WHY_SLOW_LOOK, stop.said) from stop
                raise
        if not self._every_track and first_track_is_not_one(output):
            self._every_track = True
            return self.place()
        if code != 0:
            raise _exited(code, output)
        if (took := self._clock() - began) > SLOW_LOOK_S:
            raise _Stop(
                speed_answer.WHY_SLOW_LOOK, f"the look at the disc took {took:.0f} s"
            )
        toc = toc_from_submit_url(parse_cyanrip_info(output).musicbrainz_submit_url)
        if toc is None:
            raise _Stop(speed_answer.WHY_NO_TOC, ripper_failure_words(output))
        place = speed_check_place.choose_place(toc)
        if place is None:
            raise _Stop(speed_answer.WHY_SHORT)
        return place

    def read(self, words: str, place: Place, speed: int = 0) -> SpeedRead:
        """One timed read, in a folder that is gone when it returns or raises."""
        stop_file, problem = create_stop_file()
        if stop_file is None:
            raise _Stop(speed_answer.WHY_NO_FILE, problem)
        try:
            with tempfile.TemporaryDirectory(prefix="platterpus-speed-") as folder:
                if shutil.disk_usage(folder).free < _LEAST_FREE_BYTES:
                    raise _Stop(
                        speed_answer.WHY_NO_FILE,
                        "the temporary folder has less than 300 MB free",
                    )
                meter = Meter(place, stop_file, self._clock)
                args = read_args(
                    self._device,
                    self._tag,
                    tracks=place.tracks,
                    stop_file=str(stop_file),
                    speed=speed,
                )
                # Set before the run: a read that dies has still told the drive.
                self.left_slow = self.left_slow or speed == ASKED_X
                code, output = self._run(
                    words, args, Path(folder), self._within(READ_TIMEOUT_S), meter.hear
                )
        finally:
            remove_stop_file(stop_file)
        got = outcome(meter, output)
        if code != 0:
            # cyanrip exits 1 on a read error too, and that is about the disc.
            raise (
                _Stop(speed_answer.WHY_READ_ERRORS)
                if got.timed.read_errors
                else _exited(code, output)
            )
        if got.refused and speed == ASKED_X:
            self.left_slow = False
        if speed > ASKED_X and got.asked == speed:
            self.left_slow = False
        return got

    def verdict(self) -> Verdict:
        """The reads, as many as the rule needs, and what they show."""
        place = self.place()
        own = self.read(STEP_OWN, place)
        asked = self.read(STEP_ASKED, place, ASKED_X)
        said = self._asked_verdict(own, asked)
        if said is not None and speed_check_rule.ask_again(said):
            asked = self.read(STEP_AGAIN, place, ASKED_X)
            said = self._asked_verdict(own, asked)
        if said is None:
            back = self.read(STEP_BACK, place, READ_SPEED_MAX)
            said = speed_check_rule.judge(own.timed, asked.timed, back.timed)
        # With that read given the rule always answers; this is for the type checker.
        return said or Verdict(speed_answer.NOT_DETERMINED)

    @staticmethod
    def _asked_verdict(own: SpeedRead, asked: SpeedRead) -> Verdict | None:
        """What the 4x read shows, unless cyanrip never said it asked for 4x."""
        if not asked.refused and asked.asked != ASKED_X:
            return Verdict(speed_answer.NOT_DETERMINED, why=speed_answer.WHY_NOT_ASKED)
        return speed_check_rule.judge(own.timed, asked.timed, refused=asked.refused)

    def put_back(self) -> None:
        """Ask for full speed again when a check ended with the drive told 4x.

        cyanrip does this itself from its ``.42``; before it, a drive stays at the last
        speed it was given until its disc is changed, and the next rip would be slow for
        no reason anyone could see. Best effort: the answer stands either way.
        """
        if not self.left_slow:
            return
        try:
            with tempfile.TemporaryDirectory(prefix="platterpus-speed-") as folder:
                self._run(
                    STEP_PUT_BACK,
                    toc_args(
                        self._device,
                        self._tag,
                        READ_SPEED_MAX,
                        every_track=self._every_track,
                    ),
                    Path(folder),
                    _PUT_BACK_TIMEOUT_S,
                )
            self.left_slow = False
        except (_Stop, OSError) as exc:
            log.warning("speed check: could not ask for full speed again: %s", exc)


def check(
    binary: str,
    device: str,
    build_tag: str,
    *,
    on_step: Callable[[str], None] = lambda _words: None,
    should_stop: Callable[[], bool] = lambda: False,
    clock: Callable[[], float] = time.monotonic,
) -> SpeedCheckReading:
    """Measure whether ``device`` reads slower when asked to. Never raises but for a stop.

    A check Platterpus stopped re-raises :class:`ProbeCancelled`, so the caller ends
    and nothing is saved; every other way it can fail comes back as *not determined*
    with its reason. The firmware is left to the caller, which knows the drive.
    """
    moment = datetime.now(UTC).isoformat(timespec="seconds")
    said = ""
    if not fork_source.accepts_stop_track_file(build_tag):
        verdict = Verdict(speed_answer.NOT_DETERMINED, why=speed_answer.WHY_OLD_RIPPER)
    else:
        run = _Check(binary, device, build_tag, on_step, should_stop, clock)
        try:
            verdict = run.verdict()
        except _Stop as stop:
            verdict = Verdict(speed_answer.NOT_DETERMINED, why=stop.why)
            said = bounded_chars(stop.said, head=300, tail=300)
        except OSError as exc:
            verdict = Verdict(speed_answer.NOT_DETERMINED, why=speed_answer.WHY_NO_FILE)
            said = str(exc)
        run.put_back()
    answer = SpeedAnswer(
        state=verdict.state,
        own_x=verdict.own_x,
        at_asked_x=verdict.at_asked_x,
        why=verdict.why,
        measured_at=moment,
        ripper=build_tag,
    )
    log.info(
        "speed check of %s: %s%s",
        device or "(default drive)",
        speed_answer.words(answer),
        f"; {said}" if said else "",
    )
    return SpeedCheckReading(answer, said)


def stamped(reading: SpeedCheckReading, release: str) -> SpeedAnswer:
    """The answer to save, with the firmware the drive reported beside it."""
    return replace(reading.answer, release=release.strip()[:40])
