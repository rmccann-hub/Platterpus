# SPDX-License-Identifier: GPL-3.0-only
"""The post-cancel rescue: wait past a read in flight, then signal (TASKS R357).

Split from ``drive_control.py``, which holds the signalling itself (Critical rule
#3's one scoped exception) and is held at its size by a ratchet: this module only
WAITS, asking ``drive_control.device_is_held`` once a second, and then hands a
reader still holding the drive to ``drive_control.term_unsignalled_holders``,
the same device-scoped SIGTERM the rescue always sent. The window's rescue runs
:func:`rescue_after_cancel` on its daemon thread (``RipMixin._auto_force_stop``).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from typing import Final

from platterpus import drive_control as dc

log = logging.getLogger(__name__)

#: How long the post-cancel rescue waits for the drive to be let go of by
#: itself before it sends ANY signal (TASKS R357; the fork's round 45 lap 11 S10
#: and S12, checked in our lap 12 S2 to S4). **The cancel's own SIGTERM reaches
#: the reader through the Distrobox wrapper** (N3's cancelled log of 2026-12-13
#: is signed), and cyanrip acts on it only when the read in hand returns; the
#: damaged disc's reads took up to **81 s** that night. A rescue that SIGTERMed
#: the holder 5 s after the cancel was therefore the reader's SECOND signal, and
#: under `.38`'s `signal()` handler (`sigaction` from `.39`) the second ends it
#: before it writes its footer: HW-22's two unsigned logs (Z5, 2026-12-12 and
#: 2026-12-13). 120 s is the longest read measured plus half again: long enough
#: that a reader the cancel reached finishes the read in hand and lets go first,
#: short enough that a reader it never reached (a podman that does not forward,
#: the 2026-10-05 rig) reads on for two minutes, not more, before its first.
RESCUE_READ_WAIT_S: Final[float] = 120.0

#: How often the rescue's wait asks whether the drive is still held.
_RESCUE_POLL_S: Final[float] = 1.0

#: The rescue's log line when the reader let go with no signal of the rescue's;
#: `uiscript/applog_verbs.py` reads it (`sigterm-world`).
RELEASED_ON_ITS_OWN_LINE: Final[str] = (
    "let go of it on its own, with no signal of the rescue's"
)

#: The rescue's LAST line, logged on every path with what it did (TASKS R372).
#: `sigterm-world` waits for it: on the Full acceptance run of 2026-12-14 that
#: verb read the log 1.2 s before the rescue's first line (Z4, L3329), and at I2
#: and I3 the next rip's Start disarmed a rescue nobody had waited for, so all
#: three said "no rescue" (the fork's round 46 lap 1 S21).
ENDED_LINE: Final[str] = "post-cancel rescue ended:"


def _ended(outcome: str) -> str:
    """Log the rescue's last line (:data:`ENDED_LINE`) and return ``outcome``."""
    log.info("%s %s", ENDED_LINE, outcome)
    return outcome


def rescue_after_cancel(
    device: str,
    reached: dc.SignalledRipper | None,
    runner: dc.Runner | None = None,
    *,
    wait_s: float = RESCUE_READ_WAIT_S,
    is_held: Callable[[str, dc.Runner | None], bool | None] | None = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    term: Callable[[str, dc.SignalledRipper | None, dc.Runner | None], dc.HolderOutcome]
    | None = None,
) -> str:
    """The post-cancel rescue: wait past a read in flight, and only then signal.

    **Wait first, because the host cannot tell the two readers apart** (TASKS
    R357). A reader the cancel's SIGTERM reached and one it never reached look
    the same from here while each is inside a read: both hold the drive, both
    are quiet. (A SIGTERM still pending in ``/proc/<pid>/status`` would prove
    the first only while the read blocks; once the handler has run it shows
    nothing, so it cannot prove the second.) So the rescue asks, once a second,
    whether anything still holds ``device``, for up to ``wait_s``:

    * let go inside the wait: the cancel's signal reached the reader, which
      finished its read and stopped. Nothing is signalled, and the log says so
      (:data:`RELEASED_ON_ITS_OWN_LINE`). Returns ``"released on its own"``.
    * still held (or never answered) at the bound: either the cancel never
      reached the reader, or it is inside a read longer than the longest
      measured. The log says which it saw, and :func:`term_unsignalled_holders`
      sends the SIGTERM, still refusing a process our cancel reached inside its
      own grace. Returns what that did.

    **Fail-safe direction, against the archival record**: a second signal inside
    a read destroys the log's footer, which nothing restores; waiting costs a
    reader the cancel never reached up to ``wait_s`` more reading, which the
    shutdown stop and Force stop can still end. Synchronous; run it off the GUI
    thread (the rescue's daemon). Every path ends with :data:`ENDED_LINE`, the
    line ``sigterm-world`` waits for. Never raises.
    """
    if not device:
        return _ended("not determined")
    # Looked up on the module at call time, so one stand-in serves every caller.
    ask = is_held or dc.device_is_held
    started = clock()
    answered = False
    while True:
        try:
            held = ask(device, runner)
        except Exception:  # noqa: BLE001 — never raises: an ask that fails is no answer
            log.exception(
                "post-cancel rescue: could not ask whether %s is held", device
            )
            held = None
        waited = clock() - started
        if held is False:
            log.info(
                "post-cancel rescue: the reader holding %s %s %.0fs into the "
                "rescue's wait: the cancel's own SIGTERM reached it, it finished "
                "the read in hand, and no process was signalled",
                device,
                RELEASED_ON_ITS_OWN_LINE,
                waited,
            )
            return _ended("released on its own")
        answered = answered or held is True
        if waited >= wait_s:
            break
        sleep(min(_RESCUE_POLL_S, max(0.0, wait_s - waited)))
    log.warning(
        "post-cancel rescue: %s %s %.0fs after the rescue began to wait: the "
        "cancel's SIGTERM did not reach the reader, or the reader is inside a read "
        "longer than that; sending SIGTERM now",
        device,
        "is still held"
        if answered
        else "could not be asked about (fuser gave no answer)",
        wait_s,
    )
    send = term or dc.term_unsignalled_holders
    try:
        outcome: str = send(device, reached, runner)
    except Exception:  # noqa: BLE001 — never raises, and the last line is always logged
        log.exception("post-cancel rescue: the SIGTERM step failed")
        outcome = "not determined"
    return _ended(outcome)
