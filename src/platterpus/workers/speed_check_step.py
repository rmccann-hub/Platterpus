# SPDX-License-Identifier: GPL-3.0-only
"""Drive setup's speed check as one step of its worker (TASKS R457).

``DriveSetupWorker`` runs the drive's checks in turn on its own thread. This is the
last one: does the drive read slower when it is asked to? The reads themselves are
``adapters.speed_check_probe``'s; this file only runs them through the backend, says
each part as it starts with the time the whole check may still take, and turns what
came back, or what went wrong, into one value the window can show.

**Last, on purpose.** It is the check a rip can do without, so whatever stops a run
partway costs the others nothing.

Blocking: only the setup worker's thread calls it. A cancel ends the read that is
running (``RipBackend.cancel_setup``) and is seen between two of them.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING

from platterpus.adapters.rip_backend import ProbeCancelled, RipBackend, RipError

if TYPE_CHECKING:
    from platterpus.adapters.speed_check_probe import SpeedCheckReading

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class SpeedStep:
    """What the step came to: a reading, an error, a stop, or none (it did not run).

    A reading whose answer is *not determined* is not a failure: the disc may be too
    short, or read at too uneven a speed, and saying so is the check doing its job.
    ``error`` is for a run that never got that far.
    """

    reading: SpeedCheckReading | None = None
    error: str | None = None
    #: It was asked for and stopped, by *Skip check* or by the window closing.
    stopped: bool = False


def run_speed_step(
    backend: RipBackend,
    device: str,
    *,
    say: Callable[[str, float], None],
    cancelled: Callable[[], bool],
    clock: Callable[[], float] = time.monotonic,
) -> SpeedStep:
    """Run the check. ``say`` gets what is happening now and the seconds gone so far."""
    if cancelled():
        return SpeedStep(stopped=True)
    began = clock()

    def on_step(words: str) -> None:
        say(f"Checking the drive's reading speed: {words}", clock() - began)

    try:
        return SpeedStep(
            reading=backend.check_read_speed(
                device, on_step=on_step, should_stop=cancelled
            )
        )
    except ProbeCancelled:
        return SpeedStep(stopped=True)  # our own cancel
    except NotImplementedError:
        return SpeedStep(error="this ripper has no way to check it")
    except RipError as exc:
        log.warning("the reading-speed check failed: %s", exc)
        return SpeedStep(error=str(exc))
