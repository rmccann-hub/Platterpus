"""What a test step costs, for a section no filed run measured (TASKS R263).

**Why.** The run estimate (``run_estimate.py``) timed each section's non-rip
steps from the filed 2026-10-05 Full acceptance run, and named every section
that run never had as "NOT counted". Since R260 the Full acceptance run carries
some forty such sections (the drive tests, Disc ISRC, the over-read probe, the
damaged disc), so the estimate a person read was "no total yet … NOT counted:
section(s) D2, E2 … Z9". The owner asked for one figure, in plain words, from
one source; this module gives a section nobody measured a cost from the steps
it holds, each priced from what the filed runs show.

**The prices, each with its source** (the filed Full acceptance runs of
2026-10-05 and 2026-10-13, ``round30oct05fullscriptreport.json`` and
``round32fullscriptreport.json``; ``tests/test_uiscript_step_costs.py``
re-derives each):

* a ``cyanrip`` step that reads tracks (``-l``): the tracks' audio at the
  drive's reading multiple, ``-Z N``'s N+1 reads (up to ``-r``, the high end),
  plus the per-rip overhead. On the filed runs a one-track ``cyanrip -l 1`` of
  the reference disc's 193 s first track took 177 to 186 s, which is 193 s at
  the rig's measured multiple; ``(lasttrack)`` is the disc's last track;
* :data:`VERB_COST_S`: the verbs that wait on something slow (the drive starting a
  disc, a tray, MusicBrainz's answer, the post-rip checks), each at what the runs
  filed since round 45 took;
* any other step: :data:`PER_STEP_S`, next to nothing.

**The reference disc** (:data:`REFERENCE_DISC_S`). The acceptance tests are run
on it, so the pre-built tests' durations, said before any disc is in the drive,
are timed on its track lengths: the filed whole-disc rip's sector spans.

Pure; never raises.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from typing import Final

from platterpus.rip_estimate import OVERHEAD_S
from platterpus.uiscript.script import LAST_TRACK_PLACEHOLDER
from platterpus.uiscript.script_values import parse_track_spec

#: The reference disc's tracks, in seconds of audio: the 2026-10-05 Full
#: acceptance run's whole-disc rip, sector spans over 75
#: (``round30oct05fullwholediscreport.json``; 14 tracks, 59 min 43 s).
REFERENCE_DISC_S: Final[tuple[float, ...]] = (
    193.16,
    181.07,
    291.37,
    302.0,
    240.96,
    247.11,
    261.09,
    225.4,
    181.0,
    254.6,
    300.4,
    315.31,
    293.56,
    295.73,
)

#: Seconds an ordinary step takes: one that sets, checks or writes something here.
#: The mean of the 9,300 filed since round 45. It was 0.5 until 2026-12-28, the mean of
#: every step of one run, the slow ones below among them, and every slow step nobody
#: had named was charged that too (TASKS R473).
PER_STEP_S: Final[float] = 0.02

#: Seconds the steps that wait on something slow take: the mean of each one's filed
#: times since round 45, its single longest left out, because one hang (a release
#: that never came, 600 s) is not what the step takes.
#: ``tests/fixtures/rig_step_times.tsv`` holds the times and
#: ``tests/test_uiscript_step_costs.py`` holds each price to them; a slow step with no
#: price here fails it, and so does a run filed without its times.
VERB_COST_S: Final[dict[str, float]] = {
    # The median of the last 20 filed checks (2026-12-24, TASKS R172), of 46 that
    # took 60.8 to 128.4 s: about 75 s or about 125 s, and since 0.7.110 34 of 40
    # the longer; why is not known. It was 71.5 until then, one check of 2026-10-13.
    "cache-probe": 125.0,
    "rescan": 27.5,  # the drive starts the disc and reads its contents again
    # The post-rip checks: about 6 s after a rip of a track or two, 90 after a whole
    # disc's.
    "expect-verification": 22.5,
    "cycle-tray": 18.0,  # the tray out and in, and the disc started again
    "ctdb-submission-dry-run": 17.5,
    "expect-derived-output": 8.5,  # waits for the copies in other formats
    "install-ripper": 8.0,
    "expect-library-move": 5.5,
    "pick-release": 2.5,  # MusicBrainz's answer, where it is not there yet
    "expect-drive-free": 1.8,
    "expect-rip-argv": 1.7,
    "rig-check": 1.3,
    "probe-ripper-wrapper": 1.1,
    # Not measured: no run has carried it (TASKS R457). Three reads of 20 s, 8 s for the
    # drive to start before each, and the disc's contents read before and after.
    "speed-check": 100.0,
    # Not measured: no run has carried these three (TASKS R507). The person's way to
    # the drive is taken as a minute; the search as any other that finds the offset
    # (`OFFSET_FINDER_S`), though a press ends it early; and the tray is closed and the
    # disc started again as in `cycle-tray`, after a look at it. The first five filed
    # runs replace them.
    "ready-to-press": 60.0,
    "press-eject-in-search": 59.5,
    "record-search-stopped": 20.0,
    # Not measured: no run has carried these two (TASKS R523). The kill and the wait for
    # the log to settle, as after a cancel; then the tray as in the step above, and two
    # tracks decoded. The first five filed runs replace them.
    "force-stop-rip": 20.0,
    "record-kept-tracks": 25.0,
    # Not measured: no run has carried it (TASKS R530). Two files of a four-minute track
    # decoded and compared.
    "compare-rips": 3.0,
}

#: A ``cyanrip`` probe that finds the drive's offset (``-f``), the same mean of the
#: ones filed since round 45 (34 s until 2026-12-28: one of 2026-10-13).
OFFSET_FINDER_S: Final[float] = 59.5

#: A ``cyanrip -I``, which reads the disc's contents and searches its gaps and rips
#: nothing: the same mean, of 243 (TASKS R471, R473).
LOOK_S: Final[float] = 16.5

#: A ``cyanrip`` that asks the drive nothing (``--version``): entering the container.
ASKS_NOTHING_S: Final[float] = 0.4


def reference_lengths() -> dict[int, float]:
    """``{track: seconds}`` for the reference disc."""
    return {number: s for number, s in enumerate(REFERENCE_DISC_S, start=1)}


def _flag_value(args: Sequence[str], flag: str) -> str | None:
    """The word after ``flag`` in ``args``, or None."""
    for index, arg in enumerate(args[:-1]):
        if arg == flag:
            return args[index + 1]
    return None


def _int_flag(args: Sequence[str], flag: str) -> int | None:
    value = _flag_value(args, flag)
    try:
        return int(value) if value is not None else None
    except ValueError:
        return None


def cyanrip_cost(
    args: Sequence[str],
    lengths: Mapping[int, float],
    multiple: float | None,
) -> tuple[float, float] | str:
    """``(low, high)`` seconds for a ``cyanrip`` step, or why it has none.

    A step that reads no tracks is a probe: the offset finder (``-f``) at
    :data:`OFFSET_FINDER_S`, a look at the disc (``-I``) at :data:`LOOK_S`, and one
    that asks the drive nothing (``--version``) at :data:`ASKS_NOTHING_S`.
    """
    if "-f" in args or "--find-drive-offset" in args:
        return OFFSET_FINDER_S, OFFSET_FINDER_S
    if "-I" in args:
        return LOOK_S, LOOK_S
    spec = _flag_value(args, "-l")
    if spec is None:
        return ASKS_NOTHING_S, ASKS_NOTHING_S
    if multiple is None or not math.isfinite(multiple) or multiple <= 0:
        return "this drive's reading speed is not known"
    if lengths:
        spec = spec.replace(LAST_TRACK_PLACEHOLDER, str(max(lengths)))
    numbers, problem = parse_track_spec(spec)
    missing = [n for n in numbers if n not in lengths]
    if problem or not numbers or missing:
        return f"no length is known for track(s) {missing or spec}"
    audio = sum(lengths[n] for n in numbers)
    matches = _int_flag(args, "-Z") or 0
    retries = _int_flag(args, "-r") or 0
    low_reads = matches + 1 if matches > 0 else 1
    high_reads = max(low_reads, retries) if matches > 0 else 1
    reading = audio * multiple
    return reading * low_reads + OVERHEAD_S, reading * high_reads + OVERHEAD_S


def step_cost(verb: str) -> float:
    """Seconds for a step that is not a rip, a wait or a ``cyanrip`` call."""
    return VERB_COST_S.get(verb, PER_STEP_S)
