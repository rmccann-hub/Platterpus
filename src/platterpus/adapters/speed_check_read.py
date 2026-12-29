# SPDX-License-Identifier: GPL-3.0-only
"""One timed read of the speed check: its words, its timing and its ending (R457).

``speed_check_probe`` runs a few of these and ``speed_check_rule`` says what they mean.
Here is what one of them is: the argv cyanrip is given, :class:`Meter`, which hears its
progress as it reads and ends it after 20 s, and :func:`outcome`, which reads its log.

**The words, and why:** ``-P 0`` reads each place once, so the rate is the drive's own
and not that of checking; ``-s 0`` because without an offset cyanrip refuses a drive;
``-A -U -G`` because nothing here is looked up or gets a cover; ``-W -K`` because
nothing here is processed.

Never raises, but for a stop file whose path cyanrip may not be given.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Final

from platterpus.adapters.cyanrip_backend import consumer_args_for_build
from platterpus.adapters.disc_look import look_args
from platterpus.adapters.stop_track_file_args import stop_track_file_args_for_build
from platterpus.parsers.cyanrip_log import parse_cyanrip_log
from platterpus.speed_check_place import Place
from platterpus.speed_check_rule import (
    READ_S,
    Sample,
    TimedRead,
    halves,
    last_window,
)
from platterpus.stop_track import request_stop

log = logging.getLogger(__name__)

#: cyanrip's progress line: which track, how far, and any read errors so far. The
#: second half of ``rip_worker``'s pattern is about the time left, which is not wanted.
_PROGRESS: Final[re.Pattern[str]] = re.compile(
    r"Ripping(?: and encoding)? track (?P<track>\d{1,3}), "
    r"progress - (?P<percent>\d{1,3}(?:\.\d{1,4})?)%"
)
_PROGRESS_ERRORS: Final[re.Pattern[str]] = re.compile(r", errors - (?P<count>\d{1,12})")
#: ``Speed: 4x``: the speed cyanrip asked the drive for, as a number.
_ASKED: Final[re.Pattern[str]] = re.compile(r"(?P<speed>\d{1,4})x\b")


def toc_args(
    device: str, build_tag: str, speed: int = 0, *, every_track: bool = False
) -> list[str]:
    """The track-list run's argv after the binary; with ``speed``, the put-back's."""
    args = look_args(device, every_track=every_track)
    if speed > 0:
        args += ["-S", str(speed)]
    return args + consumer_args_for_build(build_tag)


def read_args(
    device: str,
    build_tag: str,
    *,
    tracks: Sequence[int],
    stop_file: str,
    speed: int = 0,
) -> list[str]:
    """One timed read's argv after the binary. Pure but for the stop file's check.

    Public so the generated consumer contract lists every flag this route sends
    (``scripts/emit_dependency_contract.py``).
    """
    args = ["-N", "-A", "-U", "-G", "-W", "-K", "-P", "0"]
    if device:
        args += ["-d", device]
    args += ["-s", "0", "-o", "flac", "-l", ",".join(str(n) for n in tracks)]
    if speed > 0:
        args += ["-S", str(speed)]
    return [
        *args,
        *consumer_args_for_build(build_tag),
        *stop_track_file_args_for_build(build_tag, stop_file),
    ]


@dataclass
class Meter:
    """Hears one read's lines: times its progress, and ends it when it has enough.

    Called on the reading thread, so it is quick and raises nothing. A line reaches it
    when the next one is drawn, a quarter of a second late every time, which moves
    every sample alike and so changes no speed.
    """

    place: Place
    stop_file: Path
    clock: Callable[[], float]
    samples: list[Sample] = field(default_factory=list)
    read_errors: bool = False
    stopped: bool = False

    def hear(self, line: str) -> None:
        if self.stopped:
            return
        match = _PROGRESS.search(line)
        if match is None:
            return
        errors = _PROGRESS_ERRORS.search(line)
        if errors is not None and int(errors.group("count")) > 0:
            self.read_errors = True
        audio_s = self.place.position_s(
            int(match.group("track")), float(match.group("percent"))
        )
        if audio_s is None:
            return
        now = self.clock()
        self.samples.append(Sample(now, audio_s))
        if now - self.samples[0].at_s < READ_S:
            return
        self.stopped = True
        # Every track, not only the one being read: cyanrip goes on to the next.
        for track in self.place.tracks:
            problem = request_stop(self.stop_file, track)
            if problem:
                log.warning("speed check: the read could not be stopped: %s", problem)
                return


@dataclass(frozen=True)
class SpeedRead:
    """One finished read: its times, and what cyanrip said it asked the drive for."""

    timed: TimedRead
    asked: int | None = None
    refused: bool = False


def outcome(meter: Meter, output: str) -> SpeedRead:
    """What a finished read's meter and log say. The log's parser never raises."""
    parsed = parse_cyanrip_log(output)
    line = (parsed.ripping_info.speed_line or "").strip().lower()
    asked = _ASKED.match(line)
    # The two halves are what "steady" is judged by, so a log can say how near it was.
    window = last_window(meter.samples)
    both = halves(window) if window else None
    log.info(
        "speed check: %d progress lines over %.1f s, its end at %s; Speed: %s",
        len(meter.samples),
        meter.samples[-1].at_s - meter.samples[0].at_s if meter.samples else 0.0,
        f"{both[0]:.1f}x then {both[1]:.1f}x" if both else "(too short to time)",
        line or "(no such line)",
    )
    return SpeedRead(
        TimedRead(
            tuple(meter.samples),
            meter.read_errors or (parsed.drive_read_errors or 0) > 0,
        ),
        asked=int(asked.group("speed")) if asked else None,
        refused="failed" in line,
    )
