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

**Before a bundle is packed** (:func:`await_readers_before_packing`, TASKS
R258, found 2026-12-03). A ``cyanrip`` script step stopped mid-read (the console
closed, or the step timed out) has its host process group killed and its
in-container reader stopped in the background (``exit_work.free_drive_after_cancel``:
SIGTERM, a grace for the log's footer, then SIGKILL). The run's bundle used to
be packed at once, beside a reader still writing its log, the 2026-10-04 shape
again. Now the bundle thread first waits, under one bound for every drive, for
that stop to finish and for the drive to be let go, and the bundle's facts say
what was waited for and what was not (:func:`pack_fact`).

Thread-safe and Qt-free: it runs on the rip worker's or a bundle's thread, never
the GUI's (it shells out to ``fuser`` and sleeps). Never raises.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Final

from platterpus import drive_control, exit_work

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


# --- Before a bundle is packed (TASKS R258) -----------------------------------

#: The longest a bundle waits, in all, for the readers of stopped ripper calls
#: before it is packed. The background stop's own budget (SIGTERM, the 108 s
#: grace cyanrip may need to finish a read in hand and write its footer, then
#: SIGKILL) plus the exit-work join margin: past that the stop has done all it
#: will, so waiting longer would only hide a hang. One bound for every drive,
#: as one ``ShutdownDeadline`` bounds a whole close (Critical rule #9).
PACK_WAIT_S: Final[float] = exit_work.RIP_FREE_BUDGET_S + exit_work.JOIN_MARGIN_S

#: The bundle fact's name, the same in a script run's bundle and a session's.
PACK_FACT_KEY: Final[str] = "stopped cyanrip calls' readers at packing"


@dataclass(frozen=True)
class PackWait:
    """What one drive's wait before packing found.

    ``device`` is "" when the stopped call named no drive and none was selected,
    so nothing could be asked. ``released`` is tri-state, as
    :func:`await_reader_released` answers. ``waited_s`` is how long this drive's
    wait took.
    """

    device: str
    released: bool | None
    waited_s: float


def await_readers_before_packing(
    devices: Sequence[str],
    *,
    wait_s: float = PACK_WAIT_S,
    join_free: Callable[[str, float], bool] | None = None,
    ask: Callable[..., bool | None] | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> tuple[PackWait, ...]:
    """Wait, under ONE bound for all of ``devices``, for each to be let go.

    For each drive: first the background stop started for it
    (``exit_work.join_free``), since that stop is what makes the reader exit
    and write its footer; then the drive itself is asked, through
    :func:`await_reader_released`, the same tri-state ask R251's securing pass
    uses, for whatever of the bound is left (at most
    :data:`READER_RELEASE_WAIT_S`; one ask when nothing is left). ``join_free``,
    ``ask`` and ``clock`` are injected so a test needs no drive and no real
    clock; ``ask`` defaults to this module's :func:`await_reader_released`,
    looked up when called. Blocks: call off the GUI thread. Never raises.
    """
    join = join_free if join_free is not None else exit_work.join_free
    deadline = clock() + max(0.0, wait_s)
    waits: list[PackWait] = []
    for device in devices:
        started = clock()
        if not device:
            log.warning("a stopped cyanrip call named no drive; packing without a wait")
            waits.append(PackWait("", None, 0.0))
            continue
        log.info(
            "before packing: waiting up to %.0fs for the stopped reader on %s to "
            "let go of the drive",
            max(0.0, deadline - clock()),
            device,
        )
        try:
            join(device, max(0.0, deadline - clock()))
        except Exception:  # noqa: BLE001 — never raises: a failed join still asks the drive
            log.exception("could not wait for the stop of %s's reader", device)
        left = min(max(0.0, deadline - clock()), READER_RELEASE_WAIT_S)
        asker = ask if ask is not None else await_reader_released
        try:
            released = asker(device, wait_s=left)
        except Exception:  # noqa: BLE001 — never raises: an ask that fails is no answer
            log.exception("could not ask whether %s was let go", device)
            released = None
        log.info("before packing: %s is %s", device, describe(released))
        waits.append(PackWait(device, released, clock() - started))
    return tuple(waits)


def pack_fact(waits: Sequence[PackWait], *, wait_s: float = PACK_WAIT_S) -> str:
    """The bundle fact: what was waited for before packing, and what was not. Pure.

    Says plainly when the bundle was packed with a reader still on the drive or
    its state unknown, because a log packed then may lack its footer, and that
    must not be read as a log cyanrip finished.
    """
    if not waits:
        return "no cyanrip call was stopped with a drive open, so none was waited for"
    parts: list[str] = []
    for wait in waits:
        if not wait.device:
            parts.append(
                "a stopped cyanrip call named no drive, so its reader was NOT "
                "waited for (not determined); its log may lack its footer"
            )
        elif wait.released is True:
            parts.append(
                f"{wait.device}: let go after {wait.waited_s:.0f}s; packed after "
                "that, so its log is as cyanrip left it"
            )
        elif wait.released is False:
            parts.append(
                f"{wait.device}: STILL HELD when the {wait_s:.0f}s wait ran out; "
                "packed anyway, so its log may lack its footer and a reader may "
                "still be on the drive"
            )
        else:
            parts.append(
                f"{wait.device}: whether its reader let go is NOT DETERMINED (the "
                "drive check gave no answer); packed anyway, so its log may lack "
                "its footer"
            )
    return "; ".join(parts)
