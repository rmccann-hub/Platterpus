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
* :data:`VERB_COST_S`: the verbs that wait on something slow (the cache probe,
  the offset finder, MusicBrainz's answer, the post-rip checks), at their mean;
* any other step: :data:`PER_STEP_S`, the mean of every other step on the
  2026-10-05 run.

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

#: Seconds an ordinary step takes: the mean of every step on the 2026-10-05 run
#: that was not a rip, a wait, a ``cyanrip`` read or a section heading.
PER_STEP_S: Final[float] = 0.5

#: Seconds the verbs that wait on something slow take, at their filed mean.
VERB_COST_S: Final[dict[str, float]] = {
    # The median of the last 20 filed checks (2026-12-24, TASKS R172), of 46 that
    # took 60.8 to 128.4 s: about 75 s or about 125 s, and since 0.7.110 34 of 40
    # the longer; why is not known. It was 71.5 until then, one check of 2026-10-13.
    "cache-probe": 125.0,
    "pick-release": 8.0,  # MusicBrainz's answer: 7.9 to 8.5 s median
    "expect-verification": 9.0,  # waits for the post-rip checks: 64 s over 7
    "expect-derived-output": 5.0,  # waits for the format copy: 15 s over 3
}

#: A ``cyanrip`` probe that finds the drive's offset (``-f``): 34 s on 2026-10-13.
OFFSET_FINDER_S: Final[float] = 34.0

#: A ``cyanrip -I``, which reads the disc's contents and searches its gaps and rips
#: nothing: the median of the 48 filed on 2026-12-28, of 11.7 to 25.6 s (TASKS R471).
LOOK_S: Final[float] = 14.0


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
    that asks the drive nothing (``--version``) at :data:`PER_STEP_S`.
    """
    if "-f" in args or "--find-drive-offset" in args:
        return OFFSET_FINDER_S, OFFSET_FINDER_S
    if "-I" in args:
        return LOOK_S, LOOK_S
    spec = _flag_value(args, "-l")
    if spec is None:
        return PER_STEP_S, PER_STEP_S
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
