# SPDX-License-Identifier: GPL-3.0-only
"""Wait, within a bound, for a cancelled rip's reader to let go of the drive (R251).

**Why this exists.** cyanrip finishes its log (the completion footer and its
checksum) and writes its ``--diagnostics`` record as it EXITS. Behind the
Distrobox wrapper, the process our cancel signals is the host-side wrapper,
which exits at once, while the real reader keeps running inside the container
until its read in hand ends. On 2026-11-29 the securing pass was signalled at
03:14:46 local; our wait for the log's footer gave up at 03:17:00 with none
written, and we then copied the log, looked for the record, and DELETED the
pass's temporary folder while the reader may still have been running. A record
it wrote after that went into a folder that no longer existed (the fork's round
43 lap 5 S13, accepted in our lap 6 S8; TASKS R251).

So before the securing pass's folder is cleared after a cancel, the worker asks
here whether anything still holds the drive. The answer is **tri-state**, as
:func:`platterpus.drive_control.device_is_held` is:

* ``True``: nothing holds the drive any more, so the reader has exited and its
  files are final. Collect them and clear the folder.
* ``False``: something still held the drive when the bound ran out. Collect what
  is there, and KEEP the folder, saying where it is, so a record written late
  is not lost.
* ``None``: the check could not answer (``fuser`` missing, timed out). Not
  knowing is not "released", so the folder is kept, as for ``False``.

The bound (:data:`READER_RELEASE_WAIT_S`) is added to the test session's own
wait for a cancelled rip (:func:`platterpus.test_session.rip_wait_s`), so a
session never packs its bundle while this wait is still running.

Thread-safe and Qt-free: it runs on the rip worker's thread, never the GUI's
(it shells out to ``fuser`` and sleeps). Never raises.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Final

from platterpus import drive_control

log = logging.getLogger(__name__)

#: The longest the worker waits for the drive to be released after a cancel,
#: AFTER the log wait (``cancelled_log_wait_s``) has already run. 20 s: long
#: enough for a reader that is merely finishing a read in hand to let go, short
#: enough not to hold a stopped rip's window; a reader stalled on a damaged
#: sector (57 s reads on 2026-11-29) is not waited for, and its folder is kept
#: instead. ``test_session.rip_wait_s`` adds it to the session's wait.
READER_RELEASE_WAIT_S: Final[float] = 20.0

#: How often the drive is asked. Each ask is one bounded ``fuser`` call.
READER_RELEASE_POLL_S: Final[float] = 2.0

#: What the answers mean, for the log line and the record's fate.
RELEASED: Final[str] = "released"
STILL_HELD: Final[str] = "still held"
NOT_DETERMINED: Final[str] = "not determined"


def await_reader_released(
    device: str,
    *,
    wait_s: float = READER_RELEASE_WAIT_S,
    poll_s: float = READER_RELEASE_POLL_S,
    is_held: Callable[[str], bool | None] = drive_control.device_is_held,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> bool | None:
    """Whether the drive was released within ``wait_s``: True, False, or None.

    ``True`` as soon as one ask says nothing holds ``device``; ``False`` when the
    last ask before the bound still saw a holder; ``None`` when no ask could
    answer, or ``device`` is empty. ``is_held``, ``sleep`` and ``clock`` are
    injected so a test runs it without a drive or a real clock. Never raises.
    """
    if not device:
        return None
    deadline = clock() + max(0.0, wait_s)
    last: bool | None = None
    while True:
        try:
            held = is_held(device)
        except Exception:  # noqa: BLE001 — never raises: an ask that fails is no answer
            log.exception("could not ask whether %s is still held", device)
            held = None
        if held is False:
            return True
        if held is True:
            last = False
        if clock() >= deadline:
            return last
        sleep(min(poll_s, max(0.0, deadline - clock())))


def describe(released: bool | None) -> str:
    """The answer in words, for a log line. Pure."""
    if released is True:
        return RELEASED
    if released is False:
        return STILL_HELD
    return NOT_DETERMINED
