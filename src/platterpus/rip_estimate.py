"""How long a rip should take, said before it starts, from what the drive has done.

**Why.** The live estimate (``RipWorker._album_eta_text``) needs eight seconds of
reading before it says anything, and it can only measure the pass in front of it,
so a rip began with no figure at all and the re-reads after the main pass came as
a surprise. Our operator asked for an overall estimate, in the log as well
(2026-10-05), on the reasoning that we hold a great deal of timing data. We do:
every filed rip report carries each track's extraction time and its length.

**The model, and the data it comes from** (the filed reports of the rig's drive,
``docs/handshake/artifactsround*/*report.json``):

* the first read of a track takes its running time multiplied by one figure,
  the drive's **reading multiple**, seconds of reading per second of audio;
* a rip costs about 6 to 13 seconds beyond its reading (starting the ripper,
  the AccurateRip lookups);
* a secure re-read at ``-Z N`` reads a track N+1 times when the reads agree and
  up to the retry ceiling (``-r``) when they do not; a track AccurateRip still
  does not confirm is then read again singly, up to a time budget of five times
  its length (``chase_budget`` rule 2).

So: first pass = audio × the reading multiple + overhead; uniform ``-Z N``
multiplies the reading by N+1 at least; dynamic mode adds, for each track that
AccurateRip does not confirm, up to those re-reads and that budget. Which
tracks will need it cannot be known before the main read, so that part is stated
as a per-track cost, never folded into a single number that would be wrong.

The multiple is the drive's own, learned from its last rips, or the test rig's
standing in for the same model: ``read_rate`` holds it and says which.

Pure; never raises.
"""

from __future__ import annotations

import math
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Final

from platterpus.chase_budget import (
    CHASE_BUDGET_READ_TIME_MULTIPLE,
    CHASE_BUDGET_REALTIME_MULTIPLE,
)
from platterpus.read_rate import ReadRate
from platterpus.rip_timing import format_duration
from platterpus.time_left import TimeLeft

#: Seconds a rip costs beyond its reading: the ripper starting, the TOC, the
#: AccurateRip lookups. The filed rig rips show 5.3 to 12.8 s (two-track rips,
#: elapsed minus the sum of extraction times); `tests/test_rip_estimate.py` reads
#: them and holds this inside that range.
OVERHEAD_S: Final[float] = 10.0


@dataclass(frozen=True)
class RipEstimate:
    """What a rip should take, before it starts."""

    #: The audio the rip will read, seconds.
    audio_seconds: float
    #: The speed the figure rests on: its multiple, and whose it is.
    rate: ReadRate
    multiple: float
    #: The main pass, including overhead (uniform mode: every track's N+1 reads).
    seconds: float
    #: Uniform mode: the most, if every track needs the retry ceiling.
    seconds_high: float | None
    #: Dynamic mode: the most a re-read track costs, in times its own length.
    reread_high: float | None
    #: Dynamic mode with the second read on: the whole rip, at least, when
    #: AccurateRip can't vouch for the disc and every track is read again (the
    #: owner's word of 2026-10-20). None when that cannot happen.
    unvouched_seconds: float | None = None


def estimate_rip(
    audio_seconds: float,
    rate: ReadRate | None,
    *,
    secure_rerip_matches: int,
    dynamic: bool,
    max_retries: int,
    second_read_without_accuraterip: bool = False,
) -> RipEstimate | None:
    """The estimate for a rip of ``audio_seconds``, or None when it cannot be made."""
    if rate is None or audio_seconds <= 0 or not math.isfinite(audio_seconds):
        return None
    multiple = rate.multiple
    if multiple is None or not math.isfinite(multiple):
        return None
    reading = audio_seconds * multiple
    reads_low = secure_rerip_matches + 1 if secure_rerip_matches > 0 else 1
    reads_high = max(reads_low, max_retries)
    if secure_rerip_matches > 0 and not dynamic:
        return RipEstimate(
            audio_seconds,
            rate,
            multiple,
            reading * reads_low + OVERHEAD_S,
            reading * reads_high + OVERHEAD_S,
            None,
        )
    reread = secure_rerip_matches > 0 and dynamic
    # What a track AccurateRip never confirms costs, in times its own length:
    # the secure re-read to its ceiling, then single reads until their time
    # budget is spent, and the read that was running then (it is not stopped).
    chase = max(
        CHASE_BUDGET_REALTIME_MULTIPLE, CHASE_BUDGET_READ_TIME_MULTIPLE * multiple
    )
    return RipEstimate(
        audio_seconds,
        rate,
        multiple,
        reading + OVERHEAD_S,
        None,
        multiple * reads_high + chase + multiple if reread else None,
        # The main pass, then every track again at N+1 reads: the least a disc
        # AccurateRip can't vouch for takes, and a scratched one takes longer.
        (
            reading + OVERHEAD_S + reading * reads_low + OVERHEAD_S
            if reread and second_read_without_accuraterip
            else None
        ),
    )


#: How far a rip's first pass falls from its estimate, as multiples of it: the
#: range shown before a rip (TASKS R263). At the drive's own speed, 0.7 to 1.4
#: held 231 of the 250 first passes filed since `platterpus.26`, each forecast
#: from the five before it; most of the rest came straight after the drive's own
#: read-speed cap moved (TASKS R255), which nothing before a rip can see. At the
#: stand-in it is wider, because that speed covers the cap's both states: 0.4 to
#: 1.4 held 249 of 251. `tests/test_rip_estimate.py` holds both to the table.
#: The four figures were 0.8 and 1.2 until 2026-12-24, true of the old builds.
OWN_SPREAD: Final[tuple[float, float]] = (0.7, 1.4)
SEED_SPREAD: Final[tuple[float, float]] = (0.4, 1.4)


def forecast_range(estimate: RipEstimate) -> tuple[float, float]:
    """``(low, high)`` seconds: the estimate as the range shown before a rip.

    A disc AccurateRip can't vouch for is read twice when that setting is on, so
    the high end reaches that figure too; which discs those are is not known
    until the lookup, so it widens the range rather than moving it.
    """
    low, high = first_pass_range(estimate)
    if estimate.unvouched_seconds is not None:
        high = max(high, estimate.unvouched_seconds)
    return low, high


def first_pass_range(estimate: RipEstimate) -> tuple[float, float]:
    """``(low, high)`` seconds for the main read alone, before any re-read."""
    low, high = OWN_SPREAD if estimate.rate.rips > 0 else SEED_SPREAD
    return estimate.seconds * low, estimate.seconds * high


def forecast_left(estimate: RipEstimate | None, *, known: bool = True) -> TimeLeft:
    """The time left before a rip starts, for the progress bar. Never raises.

    The same two reasons for no figure as :func:`describe`, in a few words.
    """
    if estimate is None:
        if not known:
            return TimeLeft.unknown(
                "the disc is not identified, so its length is not known"
            )
        return TimeLeft.unknown("this drive has not finished a rip here yet")
    low, high = forecast_range(estimate)
    return TimeLeft.between(low, high)


def securing_left(
    *,
    left_in_read_s: float,
    read_s: float,
    current_length_s: float | None,
    reads_started: int,
    reads_needed: int,
    reads_ceiling: int,
    later_lengths_s: Iterable[float | None],
) -> TimeLeft:
    """The securing pass's whole time left, as a range (TASKS R263). Never raises.

    **The basis.** The read running now measures how fast this drive reads
    this disc: ``read_s`` seconds for one read of a track ``current_length_s``
    long. A ``-Z N`` re-read reads a track at least N+1 times (``reads_needed``)
    and at most up to the retry ceiling (``reads_ceiling``), and how many it will
    take is not known until the reads agree: so the low end is the reads still
    needed at N+1 each, the high end every read to the ceiling. This read is
    ``reads_started`` (1 for the first), with ``left_in_read_s`` to go; each
    later track of the pass costs its own length at the same reading multiple.
    A later track with no stated length leaves the pass with no figure.
    """
    try:
        if not (
            current_length_s
            and current_length_s > 0
            and math.isfinite(read_s)
            and read_s > 0
            and math.isfinite(left_in_read_s)
            and left_in_read_s >= 0
        ):
            return TimeLeft.unknown("re-reading until the reads agree")
        multiple = read_s / current_length_s
        low_reads = max(1, reads_needed)
        high_reads = max(low_reads, reads_ceiling)
        low = left_in_read_s + max(0, low_reads - reads_started) * read_s
        high = left_in_read_s + max(0, high_reads - reads_started) * read_s
        for length in later_lengths_s:
            if length is None or not math.isfinite(length) or length <= 0:
                return TimeLeft.unknown("a track's length is not known")
            low += low_reads * length * multiple
            high += high_reads * length * multiple
        return TimeLeft.between(low, high)
    except (ArithmeticError, TypeError, ValueError):
        return TimeLeft.unknown("re-reading until the reads agree")


def rough(seconds: float) -> str:
    """A duration as an estimate is said: to the minute, or five past an hour.

    "about 1h 5m", not "1h 4m 37s": the figure is a projection, and digits it
    cannot support read as a measurement. Under two minutes it keeps seconds.
    """
    if not math.isfinite(seconds) or seconds < 0:
        return "unknown"
    if seconds < 120:
        return format_duration(seconds)
    step = 300 if seconds >= 3600 else 60
    rounded = int(round(seconds / step) * step)
    hours, rem = divmod(rounded, 3600)
    minutes = rem // 60
    if hours:
        return f"{hours}h {minutes}m" if minutes else f"{hours}h"
    return f"{minutes}m"


def describe(estimate: RipEstimate | None, *, known: bool = True) -> str:
    """One sentence for the plan and the log.

    ``known`` False means the selected tracks' lengths are not all known (an
    unknown disc), which is a different reason for having no estimate.
    """
    if estimate is None:
        if not known:
            return (
                "Time estimate: none, because the length of every track to rip "
                "is not known (the disc is not identified)."
            )
        return (
            "Time estimate: none yet. This drive has finished no rip in "
            "Platterpus, so how fast it reads is not known; the live estimate "
            "appears once reading starts, and later rips get one up front."
        )
    low, high = first_pass_range(estimate)
    sentence = (
        f"Time estimate: about {rough(low)} to {rough(high)} for "
        f"{rough(estimate.audio_seconds)} of audio, at {1 / estimate.multiple:.1f}x "
        f"({estimate.rate.source})"
    )
    if estimate.seconds_high is not None:
        sentence += (
            f"; up to {rough(estimate.seconds_high)} if reads disagree "
            "and tracks need the retry ceiling"
        )
    sentence += "."
    if estimate.reread_high is not None:
        sentence += (
            " Any track AccurateRip does not confirm is then re-read, which "
            f"takes up to {estimate.reread_high:.0f} times that track's own length."
        )
    if estimate.unvouched_seconds is not None:
        sentence += (
            " A disc AccurateRip doesn't know, or can't be looked up, is read "
            f"twice: at least {rough(estimate.unvouched_seconds)}, and longer on "
            "a scratched disc."
        )
    return sentence
