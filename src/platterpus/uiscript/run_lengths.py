"""How long each pre-built test takes, worked out by the run estimate (TASKS R263).

**Why.** The Run tests list carried a hand-written length for every test
("about 10 minutes", "5 to 12 hours"), separate from the run estimate the
console prints at the start, so the two disagreed: the Full acceptance run had
three figures (5 to 12 h in the app, 4 to 6 h in the glossary, and the
estimate's). The owner asked for one source. Each test's length is now
:func:`run_estimate.estimate_run` of the test's own script, on the reference
disc's track lengths (``step_costs.REFERENCE_DISC_S``: the tests are run on it)
and the drive's reading speed, shown as the same range the estimate gives; a
hand-written note is kept only for what the estimate cannot count
(``PrebuiltTest.uncounted``: a damaged disc's hard tracks), and the time a
person takes to change a disc is said in words.

**Whose speed.** The selected drive's own, when the window has one; otherwise
the speed the project's test rig measured, and the words say so ("at the test
rig's speed"), because drives differ several-fold.

Pure; never raises.
"""

from __future__ import annotations

import functools
import logging
from typing import Final

from platterpus import rip_estimate
from platterpus.config import Config
from platterpus.rip_estimate import ReadRate
from platterpus.time_left import span_text
from platterpus.uiscript import run_estimate, step_costs
from platterpus.uiscript.run_block import expand_run_blocks
from platterpus.uiscript.script import parse

log = logging.getLogger(__name__)

#: The drive model whose measured speed stands in when the window has none.
RIG_MODEL: Final[str] = "PIONEER BD-RW BDR-209D"

#: The runner's pause between steps and its longest wait, as the estimate uses
#: them (``runner.TICK_MS`` / ``runner.MAX_WAIT_S``; held equal by a test, and
#: not imported, because the runner imports this package's every verb).
TICK_S: Final[float] = 0.12
MAX_WAIT_S: Final[float] = 600.0


def estimate_text(
    text: str, size: str, rate: ReadRate | None
) -> run_estimate.RunEstimate:
    """The run estimate of a script's text at ``size``, on the reference disc."""
    steps = expand_run_blocks(parse(text)).steps
    return run_estimate.estimate_run(
        steps,
        run_size=size,
        config=Config(),
        track_lengths=step_costs.reference_lengths(),
        rate=rate,
        tick_s=TICK_S,
        wait_cap_s=MAX_WAIT_S,
    )


def duration_words(
    est: run_estimate.RunEstimate, *, uncounted: str = "", rig_speed: bool = False
) -> str:
    """A test's length as the list says it: "about 14–21 h, plus your disc changes"."""
    if est.rips and not est.rips_estimated and not uncounted:
        return f"time not known yet ({est.rip_unknown_reason})"
    low, high = run_estimate.figure_range(est)
    words = f"about {span_text(low, high)}"
    if est.swaps:
        words += ", plus your disc changes"
    if uncounted:
        words += f", plus {uncounted}"
    elif est.rips_estimated < est.rips or est.reads_unpriced:
        words += ", plus parts not timed yet"
    if rig_speed:
        words += " (at the test rig's speed)"
    return words


@functools.lru_cache(maxsize=128)
def duration_for(
    text: str, size: str, rate: ReadRate | None, uncounted: str = ""
) -> str:
    """:func:`duration_words` for a script, at the drive's speed or the rig's. Never raises.

    Remembered per script, size and speed: the Full acceptance test's script is
    some forty blocks joined, about 0.1 s to read and walk, and the Run tests
    list asks for every test's length each time it opens.
    """
    rig_speed = rate is None
    use = rate if rate is not None else rip_estimate.seed_for(RIG_MODEL)
    try:
        est = estimate_text(text, size, use)
    except Exception:  # noqa: BLE001 — a list's length must never stop the list
        log.exception("could not work out a test's length")
        return "time not known yet (it could not be worked out)"
    return duration_words(est, uncounted=uncounted, rig_speed=rig_speed)
