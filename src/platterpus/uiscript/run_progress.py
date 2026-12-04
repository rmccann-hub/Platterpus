"""The console's running line for a test run: "Section 7 of 33 · About 2 h left".

**Why** (TASKS R263, the owner's 2026-12-04 design). The Run tests console
printed the run's estimate once, at the top, and then nothing: no "section N of
M", no time left, through a run of many hours. This works out the line the
console keeps on show, from the run estimate's own figure for each section
(:attr:`run_estimate.RunEstimate.sections`), re-based on the time the run has
taken so far, so a drive faster or slower than its figure corrects the line as
the sections finish. Pure; never raises.
"""

from __future__ import annotations

import math
from typing import Final

from platterpus import rip_estimate
from platterpus.time_left import TimeLeft
from platterpus.uiscript.run_estimate import RunEstimate

#: Seconds of figured work done before the time gone re-bases the rest. Under
#: it the rest is shown as the forecast's range.
REBASE_FROM_S: Final[float] = 300.0

#: The bounds on the re-basing ratio, so one odd section cannot run away with it.
RATIO_LOW: Final[float] = 0.25
RATIO_HIGH: Final[float] = 4.0


def run_progress(
    est: RunEstimate, step_index: int, elapsed_s: float
) -> tuple[int, int, TimeLeft]:
    """``(section number, sections, time left)`` at step ``step_index``. Never raises.

    The sections still to come, plus the rest of the current one, at their own
    figures; **re-based on the time gone** once there is enough of it: the
    sections already done took ``elapsed_s`` against their figure's total, and
    the rest is scaled by the same ratio (bounded to a quarter and four times,
    so one odd section cannot run away with it). Before five minutes of
    figured work is done, the rest is shown as the forecast's range.
    """
    sections = est.sections
    if not sections:
        return 0, 0, TimeLeft.unknown("the test has no sections")
    position = 0
    for number, section in enumerate(sections, start=1):
        if section.first_step <= step_index:
            position = number
    position = max(position, 1)
    current = sections[position - 1]
    later = sections[position:]
    # The current section counts as half done: the step index says which
    # section is running, not how far into it the run is.
    done_figure = sum(s.seconds for s in sections[: position - 1]) + current.seconds / 2
    rest = current.seconds / 2 + sum(s.seconds for s in later)
    if not math.isfinite(elapsed_s) or elapsed_s < 0:
        elapsed_s = 0.0
    if done_figure >= REBASE_FROM_S and elapsed_s > 0:
        ratio = min(RATIO_HIGH, max(RATIO_LOW, elapsed_s / done_figure))
        left = TimeLeft.point(rest * ratio)
    else:
        left = TimeLeft.between(
            rest * rip_estimate.FORECAST_LOW, rest * rip_estimate.FORECAST_HIGH
        )
    return position, len(sections), left


def waits_on_a_person(est: RunEstimate, step_index: int) -> bool:
    """Whether a section from ``step_index`` on waits on a person (a disc change)."""
    return any(s.waits_on_a_person for s in est.sections if s.first_step >= step_index)
