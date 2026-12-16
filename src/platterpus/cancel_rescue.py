# SPDX-License-Identifier: GPL-3.0-only
"""The post-cancel rescue: wait past a read in flight, then signal (TASKS R357).

Split from ``drive_control.py``, which holds the signalling itself (Critical rule
#3's one scoped exception) and is held at its size by a ratchet: this module only
WAITS, asking ``drive_control.device_is_held`` once a second, and then hands a
reader still holding the drive to ``drive_control.term_unsignalled_holders``,
the same device-scoped SIGTERM the rescue always sent. The window's rescue runs
:func:`rescue_after_cancel` on its daemon thread (``RipMixin._auto_force_stop``).

**It names what holds the drive by its command line, never as "the reader"**
(TASKS R376, the fork's round 46 lap 1 S20). On the Full acceptance run of
2026-12-14 (Z4) the rescue logged that *"the reader holding /dev/sr0 let go of
it on its own ... 36s into the rescue's wait"*; the cancelled rip's reader had
ended, signed, at 10:18:28Z, and what held the drive from 10:18:31Z was the
test script's own probe, ``cyanrip -N -d /dev/sr0 -I --read-vendor-settings``.
Naming is read-only (``fuser`` without ``-k``, then ``/proc/<pid>/cmdline``):
it changes nothing the rescue signals, or when.
"""

from __future__ import annotations

import logging
import shlex
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Final

from platterpus import diagnostics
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

#: The rescue's LAST line, logged on every path with what it did (TASKS R374).
#: `sigterm-world` waits for it: on the Full acceptance run of 2026-12-14 that
#: verb read the log 1.2 s before the rescue's first line (Z4, L3329), and at I2
#: and I3 the next rip's Start disarmed a rescue nobody had waited for, so all
#: three said "no rescue" (the fork's round 46 lap 1 S21).
ENDED_LINE: Final[str] = "post-cancel rescue ended:"


#: How much of a holder's command line a log line keeps: the program and the
#: flags that say what it is doing, and the tail, with the gap counted.
_COMMAND_HEAD_CHARS: Final[int] = 200
_COMMAND_TAIL_CHARS: Final[int] = 80
#: The most holders one line names; any more are counted.
_HOLDERS_NAMED: Final[int] = 8


def _ended(outcome: str) -> str:
    """Log the rescue's last line (:data:`ENDED_LINE`) and return ``outcome``."""
    log.info("%s %s", ENDED_LINE, outcome)
    return outcome


def command_line_of(pid: int, proc_root: Path = Path("/proc")) -> str:
    """``pid 4321: cyanrip -N -d /dev/sr0 -I``: a process named by what it runs.

    Read from ``/proc/<pid>/cmdline``, quoted as a shell would, any character
    that does not print shown as ``?`` (it is another program's text), and kept
    to its head and tail with the gap counted. An empty one (a kernel thread, or
    a process already exiting) falls back to the kernel's short name; one that
    cannot be read says so. Never raises.
    """
    try:
        raw = (proc_root / str(pid) / "cmdline").read_bytes()
    except OSError:
        return f"pid {pid} (its command line could not be read; it may have exited)"
    args = [part.decode("utf-8", errors="replace") for part in raw.split(b"\0")]
    args = [arg for arg in args if arg]
    if not args:
        return f"{dc.describe_process(pid, proc_root)}, with no command line"
    text = "".join(ch if ch.isprintable() else "?" for ch in shlex.join(args))
    bounded = diagnostics.bounded_chars(
        text, head=_COMMAND_HEAD_CHARS, tail=_COMMAND_TAIL_CHARS
    )
    return f"pid {pid}: {bounded}"


def _listed(names: Sequence[str]) -> str:
    """Holders for one log line, the ones past :data:`_HOLDERS_NAMED` counted."""
    shown = "; ".join(names[:_HOLDERS_NAMED])
    more = len(names) - _HOLDERS_NAMED
    return shown + (f"; and {more} more" if more > 0 else "")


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
    holders: Callable[[str, dc.Runner | None], tuple[int, ...] | None] | None = None,
    describe: Callable[[int], str] = command_line_of,
) -> str:
    """The post-cancel rescue: wait past a read in flight, and only then signal.

    **Wait first, because the host cannot tell the two readers apart** (TASKS
    R357). A reader the cancel's SIGTERM reached and one it never reached look
    the same from here while each is inside a read: both hold the drive, both
    are quiet. (A SIGTERM still pending in ``/proc/<pid>/status`` would prove
    the first only while the read blocks; once the handler has run it shows
    nothing, so it cannot prove the second.) So the rescue asks, once a second,
    whether anything still holds ``device``, for up to ``wait_s``:

    * let go inside the wait: nothing is signalled, and the log says so
      (:data:`RELEASED_ON_ITS_OWN_LINE`), naming by its command line each
      process that held the drive meanwhile: the cancelled rip's reader, or, as
      on 2026-12-14, something else (R376). Returns ``"released on its own"``.
    * still held (or never answered) at the bound: the log names what holds it
      now, and :func:`term_unsignalled_holders` sends the SIGTERM, still
      refusing a process our cancel reached inside its own grace. Returns what
      that did.

    ``holders`` (``drive_control.device_holders``: ``fuser`` without ``-k``) and
    ``describe`` (:func:`command_line_of`) only NAME; neither signals anything.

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
    who = holders or dc.device_holders
    seen: dict[int, str] = {}  # every holder named so far, in the order first seen

    def holding_now() -> list[str] | None:
        """Name each process holding ``device`` now (read-only); None: unknown."""
        try:
            pids = who(device, runner)
            for pid in pids or ():
                if pid not in seen:
                    seen[pid] = describe(pid)
        except Exception:  # noqa: BLE001 — naming never stops the rescue
            log.exception("post-cancel rescue: could not name what holds %s", device)
            return None
        return None if pids is None else [seen[pid] for pid in pids]

    started = clock()
    answered = False
    asks = 0
    while True:
        try:
            held = ask(device, runner)
        except Exception:  # noqa: BLE001 — never raises: an ask that fails is no answer
            log.exception(
                "post-cancel rescue: could not ask whether %s is held", device
            )
            held = None
        asks += 1
        waited = clock() - started
        if held is True:
            holding_now()
        if held is False:
            if seen:
                during = _listed(list(seen.values()))
            elif answered:
                during = "not determined (fuser named no process this could read)"
            elif asks > 1:
                during = "not determined (fuser gave no answer until it was free)"
            else:
                during = "nothing: it was free when the rescue first asked"
            log.info(
                "post-cancel rescue: whatever held %s %s %.0fs into the rescue's "
                "wait, and no process was signalled. What held it during the wait, "
                "by command line: %s",
                device,
                RELEASED_ON_ITS_OWN_LINE,
                waited,
                during,
            )
            return _ended("released on its own")
        answered = answered or held is True
        if waited >= wait_s:
            break
        sleep(min(_RESCUE_POLL_S, max(0.0, wait_s - waited)))
    now = holding_now() if answered else None
    if now:
        holding = _listed(now)
    elif now == []:
        holding = "nothing, when it asked again just now"
    else:
        holding = "not determined (fuser named no process)"
    log.warning(
        "post-cancel rescue: %s %s %.0fs after the rescue began to wait; what holds "
        "it now, by command line: %s. If that is the cancelled rip's reader, the "
        "cancel's SIGTERM did not reach it or it is inside a read longer than that; "
        "sending SIGTERM now",
        device,
        "is still held"
        if answered
        else "could not be asked about (fuser gave no answer)",
        wait_s,
        holding,
    )
    send = term or dc.term_unsignalled_holders
    try:
        outcome: str = send(device, reached, runner)
    except Exception:  # noqa: BLE001 — never raises, and the last line is always logged
        log.exception("post-cancel rescue: the SIGTERM step failed")
        outcome = "not determined"
    return _ended(outcome)
