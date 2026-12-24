"""How fast a drive reads, learned from its own rips (TASKS R109, R172, R194).

Every length the app states before the fact, a rip's (``rip_estimate``) and a
test run's (``uiscript.run_estimate``), rests on one figure: the drive's
**reading multiple**, seconds of reading per second of audio. This module holds
it: what is kept of each rip, which figure is taken from them, what stands in
before the first, and the words that say whose speed it is.

**The drive's own rips.** Each finished rip's multiple is kept in the drive's
profile (``drive_profiles.DriveProfile.read_rate``) and the estimate uses the
**middle one** (the median) of the last :data:`RECENT_RIPS`. Until 2026-12-24 it
was a weighted average, and one odd rip moved it: on 2026-12-23 a rip read by two programs at once (291 s of audio in
359 s) took this drive's learned speed from 2.7x to 1.8x. A median ignores it.

**Before the drive has finished a rip**, the rig's measurement stands in, only
for the rig's drive model (:data:`MODEL_SEEDS`); any other drive gets no
estimate for its rip rather than a guess, because drives differ several-fold.
That is also the state after a fresh install or an uninstall, which is how the
stand-in came to be seen (TASKS R194): the owner's screen of 2026-11-23 and the
run of 2026-12-07 were both timed at 1.0x on a drive that reads at 3x.

**Why 1.0x was wrong** (TASKS R172). The first stand-in, 1.05, was measured on
rounds 8 to 32, whose cyanrip builds (to ``platterpus.25``) asked the drive
before every sector whether the disc had been changed. ``platterpus.26`` asks at
most once a second (its upstream ``7dbe56a``), and the same disc on the same
drive has read three times faster since. It was the ripper, not the disc.

Pure; never raises.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final

#: How many of a drive's most recent rips its speed is the middle of. Odd, so
#: the middle is one rip's own figure, and small, so that when the drive's own
#: read-speed cap moves (TASKS R255: 14x to 40x and back) three rips are enough
#: to follow it. Over the first passes filed since `platterpus.26`, taken in the
#: order they were made, the share of 250 whose time fell inside the range was
#: 94 % from the last three rips, 92 % from five, 90 % from nine and 86 % from
#: fifteen. Five and not three, because then two odd rips do not move the middle.
RECENT_RIPS: Final[int] = 5

#: The project's test rig's drive, whose measured speed stands in for a test's
#: length on any drive with no speed of its own (:func:`rig_rate`).
RIG_MODEL: Final[str] = "PIONEER BD-RW BDR-209D"

#: The reading multiple measured on the project's rig, by drive model, used for
#: a drive of that model until it has finished a rip of its own. Keyed by
#: `drive_profiles.normalize_drive_name`. All the audio the filed first passes on
#: `platterpus.26` and later read, over the time it took (0.31 seconds of
#: reading per second of audio, 3.2x); `tests/test_rip_estimate.py` works it out
#: again from their table, `tests/fixtures/rig_first_reads.tsv`.
MODEL_SEEDS: Final[dict[str, float]] = {RIG_MODEL: 0.31}

#: The audio a seed stands for. Any figure does: only the ratio is read.
_SEED_AUDIO_S: Final[float] = 3600.0


@dataclass(frozen=True)
class ReadRate:
    """A drive's measured first reads: how long it takes to read a second of audio.

    ``rips`` is how many of the drive's own rips it has learned from; 0 marks a
    stand-in from :data:`MODEL_SEEDS`, which the drive's first real rip replaces.
    ``audio_seconds`` and ``read_seconds`` are the newest rip's.
    """

    audio_seconds: float
    read_seconds: float
    rips: int
    #: The reading multiple of each of the last :data:`RECENT_RIPS` rips, oldest
    #: first. Empty for a stand-in, and for a profile saved before 2026-12-24,
    #: whose one figure was already an average over its rips.
    recent: tuple[float, ...] = ()
    #: True when another drive model's speed stands in (:func:`rig_rate`).
    borrowed: bool = False

    @property
    def multiple(self) -> float | None:
        """Seconds of reading per second of audio, or None when unmeasurable."""
        if self.recent:
            return statistics.median(self.recent)
        if self.audio_seconds <= 0 or self.read_seconds <= 0:
            return None
        return self.read_seconds / self.audio_seconds

    @property
    def source(self) -> str:
        """Whose speed this is, in the words every estimate uses."""
        if self.borrowed:
            return (
                "the project's test rig's speed: this drive has finished no rip "
                "here yet, and drives differ several-fold"
            )
        if self.rips <= 0:
            return (
                "the speed the project's test rig measured for this drive model, "
                "until this drive has finished a rip here"
            )
        if not self.recent:
            return "this drive's own speed over its earlier rips"
        if len(self.recent) == 1:
            return "this drive's own speed on its last rip"
        return f"this drive's own speed, the middle of its last {len(self.recent)} rips"


def seed_for(model_key: str) -> ReadRate | None:
    """The rig's measurement for this drive model, if it is the rig's model."""
    multiple = MODEL_SEEDS.get(model_key)
    if multiple is None:
        return None
    return ReadRate(_SEED_AUDIO_S, _SEED_AUDIO_S * multiple, 0)


def rig_rate() -> ReadRate:
    """The rig's speed, standing in for a drive with none of its own.

    For the lengths of the pre-built tests only, where a rough length beside the
    words "at the test rig's speed" is more use than none; a rip's own estimate
    never uses another drive's speed.
    """
    multiple = MODEL_SEEDS[RIG_MODEL]
    return ReadRate(_SEED_AUDIO_S, _SEED_AUDIO_S * multiple, 0, borrowed=True)


def fold(rate: ReadRate | None, audio_seconds: float, read_seconds: float) -> ReadRate:
    """Add one rip's first reads to a drive's history.

    A stand-in (``rips == 0``) is replaced, not mixed in: the drive's own rip is
    the better witness. A profile from before the last rips were kept one by one
    starts with its one average as the oldest of them.
    """
    earlier: tuple[float, ...] = ()
    rips = 0
    if rate is not None and rate.rips > 0:
        rips = rate.rips
        before = rate.multiple
        earlier = rate.recent or ((before,) if before is not None else ())
    recent = (*earlier, read_seconds / audio_seconds)[-RECENT_RIPS:]
    return ReadRate(audio_seconds, read_seconds, rips + 1, recent)


def struggled(track: object) -> bool:
    """Whether paranoia skipped on this track's read: the drive struggled.

    **Why such a track teaches nothing about the drive's speed** (the plan of
    record, Appendix H §3). On disc 1 of the 2026-10-21 Full acceptance run track 18 took
    8,548 s over 267 s of audio with 2,076 skips, and folding it in made the
    whole rip read at 0.38x (3,500 s of audio in 9,162 s), so the next estimate
    for that drive was about 2.6 times too long. A skip is the log's own mark of
    a read the drive could not settle, so the time it took measures the disc's
    damage, not the drive. Never raises.
    """
    counts = getattr(track, "paranoia_counts", None)
    skips = counts.get("SKIP", 0) if isinstance(counts, dict) else 0
    return isinstance(skips, int) and not isinstance(skips, bool) and skips > 0


def first_pass_sample(tracks: Iterable[object]) -> tuple[float, float] | None:
    """(audio seconds, reading seconds) over a parsed log's tracks, or None.

    A track counts only when it carries both its sector span and its extraction
    time, so a log cut short contributes the tracks it finished. A track the
    drive :func:`struggled` with is left out. 75 sectors per second (Red Book).
    """
    audio = 0.0
    reading = 0.0
    for track in tracks:
        if struggled(track):
            continue
        start = getattr(track, "start_sector", None)
        end = getattr(track, "end_sector", None)
        elapsed = getattr(track, "extraction_elapsed_seconds", None)
        if not (isinstance(start, int) and isinstance(end, int) and end >= start):
            continue
        if not isinstance(elapsed, int | float) or not math.isfinite(elapsed):
            continue
        if elapsed <= 0:
            continue
        audio += (end - start + 1) / 75
        reading += float(elapsed)
    if audio <= 0 or reading <= 0:
        return None
    return audio, reading
