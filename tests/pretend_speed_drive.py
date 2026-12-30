# SPDX-License-Identifier: GPL-3.0-only
"""A pretend drive and cyanrip for the speed check's tests (TASKS R457).

It stands in for ``run_capture`` and moves a clock of its own, so 20 s of reading
takes no time. What it copies from the real thing, because the check rests on it:

* a CD reads faster toward its end (``own_x`` is the speed at the outer edge, and the
  inner edge has 0.4 of it), unless a lower speed than that is in force;
* cyanrip reads 2 s of audio at a time, and draws its progress every 250 ms, in
  hundredths of a percent of the TRACK it is on;
* it looks at the stop file once a second, and goes on to the next listed track when
  the one it is on is named there;
* the speed asked for stays in force after the run that asked for it, as before `.42`.

What it does NOT do that a real one does: retry, spin down, or share the disc.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from platterpus.adapters.rip_backend import ProbeCancelled, RipError

SECTORS = 75
CHUNK_S = 2.0
#: 14 tracks of about 4.5 minutes: a disc of 63 minutes.
FULL_DISC: tuple[float, ...] = (270.0,) * 14


def info_output(lengths: tuple[float, ...]) -> str:
    """What ``cyanrip -N -I`` prints, as far as the check reads it."""
    offsets = [150]
    for length in lengths:
        offsets.append(offsets[-1] + round(length * SECTORS))
    toc = "+".join(str(n) for n in (1, len(lengths), offsets[-1], *offsets[:-1]))
    return (
        f"Disc tracks:    {len(lengths)}\n"
        "DiscID:         AbCdEfGhIjKlMnOpQrStUvWxYz0-\n"
        "MusicBrainz URL:\n"
        f"https://musicbrainz.org/cdtoc/attach?toc={toc}&tracks={len(lengths)}"
        "&id=AbCdEfGhIjKlMnOpQrStUvWxYz0-\n"
    )


@dataclass
class PretendDrive:
    """One drive with one disc in it; call it as ``run_capture`` is called."""

    lengths: tuple[float, ...] = FULL_DISC
    own_x: float = 40.0
    #: Does it read slower when asked; and the slowest it goes when it does.
    obeys: bool = True
    lowest_x: float = 0.5
    #: How long after the request it changes, in seconds of its clock.
    lag_s: float = 0.0
    #: The first line comes this long after the start (spinning up), and the reading
    #: starts at this share of full speed, reaching it over ``ramp_s``.
    start_s: float = 8.0
    ramp_s: float = 5.0
    #: Its reply to a request: takes it, answers with an error, or says nothing known.
    speed_line: str = "taken"
    #: The run (0: the track list, 1: own speed, 2: asked for 4x, 3: asked back) that
    #: ends badly, and how.
    fails_on: int = -1
    failure: str = "dies"
    #: Audio positions from the disc's start whose reads fail; each costs 3 s.
    scratches: tuple[float, ...] = ()
    #: From this run on the drive's own speed is ``own_after_x`` instead: it slowed by
    #: itself, as the test rig's cap does (TASKS R255).
    changes_on: int = -1
    own_after_x: float = 0.0
    #: The most audio it can hand over from memory at any speed (95 s is 16 MB). What
    #: it reads anew takes the place of the oldest, as in a real drive's ring.
    cache_s: float = 0.0

    now: float = 1000.0
    asked_x: int = 0
    asked_at: float = 0.0
    before_x: int = 0
    argvs: list[list[str]] = field(default_factory=list)
    folders: list[Path] = field(default_factory=list)
    #: Whether each run's folder was there while it ran.
    folder_seen: list[bool] = field(default_factory=list)
    _held: tuple[float, float] = (0.0, 0.0)

    def clock(self) -> float:
        return self.now

    @property
    def total_s(self) -> float:
        return sum(self.lengths)

    def _speed_at(self, position_s: float, run: int) -> float:
        own = self.own_x
        if 0 <= self.changes_on <= run:
            own = self.own_after_x
        natural = own * (0.4 + 0.6 * position_s / self.total_s)
        in_force = (
            self.asked_x if self.now - self.asked_at >= self.lag_s else self.before_x
        )
        if not self.obeys or in_force <= 0:
            return natural
        return min(natural, max(float(in_force), self.lowest_x))

    def run_capture(
        self,
        tool: str,
        binary: str,
        args: list[str],
        *,
        timeout: float,
        stdin_devnull: bool = False,
        cwd: Path | None = None,
        slot: str = "info",
        on_line: Callable[[str], None] | None = None,
        foreseen: Callable[[str], bool] | None = None,
    ) -> tuple[int, str]:
        run = len(self.argvs)
        self.argvs.append(list(args))
        assert cwd is not None
        self.folders.append(cwd)
        self.folder_seen.append(cwd.is_dir())
        assert slot == "speed"
        header = (
            "Speed:          default (drive not asked whether it can change speed)\n"
        )
        if "-S" in args:
            speed = int(args[args.index("-S") + 1])
            if self.speed_line == "taken":
                self.before_x, self.asked_x, self.asked_at = (
                    self.asked_x,
                    speed,
                    self.now,
                )
                header = f"Speed:          {speed}x\n"
            elif self.speed_line == "refused":
                header = f"Speed:          default (setting {speed}x failed)\n"
            else:
                header = f"Speed:          {self.speed_line}\n"
        if run == self.fails_on:
            if self.failure == "cancelled":
                raise ProbeCancelled("the ripper speed check was stopped by Platterpus")
            if self.failure == "missing":
                raise RipError("cyanrip binary not found at /x/cyanrip")
        if "-I" in args:
            if self.start_s > timeout:
                self.now += timeout
                raise RipError(f"cyanrip timed out after {timeout:.0f}s")
            self.now += self.start_s
            if run == self.fails_on:
                return 1, "Unable to open /dev/sr0: No medium found\n"
            return 0, header + info_output(self.lengths)
        (cwd / "speedcheck.flac").write_bytes(b"\0" * 64)
        lines = [header]
        spawned = self.now
        code = self._read(args, run, on_line, lines)
        if self.now - spawned > timeout:
            self.now = spawned + timeout
            raise RipError(f"cyanrip timed out after {timeout:.0f}s")
        return code, "".join(lines)

    def _read(
        self,
        args: list[str],
        run: int,
        on_line: Callable[[str], None] | None,
        lines: list[str],
    ) -> int:
        def say(line: str) -> None:
            lines.append(line + "\n")
            if on_line is not None:
                on_line(line)

        tracks = [int(n) for n in args[args.index("-l") + 1].split(",")]
        stop_file = Path(args[args.index("--stop-track-file") + 1])
        self.now += self.start_s
        began = self.now
        errors = 0
        drawn = looked = self.now
        held_from, held_to = self._held
        first_position = sum(self.lengths[: tracks[0] - 1])
        position = first_position
        for track in tracks:
            start = sum(self.lengths[: track - 1])
            length = self.lengths[track - 1]
            done = 0.0
            looked = self.now
            while done < length:
                step = min(CHUNK_S, length - done)
                position = start + done
                speed = self._speed_at(position, run)
                since = self.now - began
                if self.ramp_s and since < self.ramp_s:
                    speed *= 0.3 + 0.7 * since / self.ramp_s
                if held_from <= position < held_to:
                    speed = 200.0
                else:
                    held_from += step
                if any(position <= s < position + step for s in self.scratches):
                    self.now += 3.0
                    errors += 1
                self.now += step / speed
                done += step
                if self.now - drawn >= 0.25 or done >= length:
                    drawn = self.now
                    more = f", errors - {errors}" if errors else ""
                    say(
                        f"Ripping and encoding track {track}, progress - "
                        f"{done / length * 100:.2f}%, rest of rip read once - 3m{more}"
                    )
                if run == self.fails_on and self.now - began > 6.0:
                    say("cdio error: the device went away")
                    return 1
                if self.now - looked >= 1.0:
                    looked = self.now
                    if str(track) in stop_file.read_text().split():
                        say(
                            f"Track {track} not read whole: stopped on request before "
                            "a whole read finished"
                        )
                        break
        self._held = (max(first_position, position - self.cache_s), position)
        lines.append(f"Ripping errors: {errors}\n")
        return 1 if errors else 0
