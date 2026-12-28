"""The exit check: did Platterpus let go of the drive when it closed?

Asked for by our operator (2026-10-05). A bundle is written while Platterpus runs,
so nothing in it can show that a close let go of the drive. This says so in the
log at the moment of exit, where the next session's log, and its bundle, carry it.

It reports; it does not kill. Stopping the ripper is exit work (``exit_work``),
which is joined before this looks, so what it shows is what was left after the
drive was freed. **It looks again before it says something was left** (TASKS
R466): a killed reader ends only once the read it is waiting on returns, and on
the rig (2026-12-27) one look, 0.15 s after a kill that had worked, warned that
the drive was still held. **It says how long a leftover reader has run**, because
that is what tells whose it is.

Qt-free. Never raises.
"""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Final

from platterpus import drive_control, exit_work

log = logging.getLogger(__name__)

#: The exit audit's whole budget: two quick host probes, asked again while the
#: answer is "still held" (:data:`AUDIT_SETTLE_S`), run when the window has gone
#: and nothing waits on the process but its own exit.
AUDIT_BUDGET_S: Final[float] = 10.0

#: How long the audit goes on asking while something still holds the drive or a
#: ripper still runs. A killed reader ends only once the read it is waiting on
#: returns, so the host shows it a moment longer.
AUDIT_SETTLE_S: Final[float] = 5.0
_AUDIT_EVERY_S: Final[float] = 0.5


@dataclass(frozen=True)
class ExitAudit:
    """What the host saw of the drive and the ripper as Platterpus left.

    Both fields are tri-state: ``None`` is "no answer", never "all clear".
    """

    device: str
    #: Whether anything still holds ``device`` (``fuser``).
    device_held: bool | None
    #: The reader processes still running, as ``"<pid> <name>"`` (``pgrep``),
    #: with how long each has run where ``/proc`` says (:func:`_with_age`).
    readers: tuple[str, ...] | None
    #: Seconds this answer took to settle: 0.0 when the first look settled it.
    looked_for_s: float = 0.0

    @property
    def clean(self) -> bool | None:
        """True when the drive is free and no reader runs; None when unknown."""
        if self.device_held is True or self.readers:
            return False
        if self.device_held is False and self.readers == ():
            return True
        return None

    def sentence(self) -> str:
        """One line for the log, naming what was seen and what could not be."""
        drive = self.device or "the drive"
        if self.device_held is True:
            held = f"{drive} is STILL HELD"
        elif self.device_held is False:
            held = f"nothing holds {drive}"
        elif self.device:
            held = f"whether {drive} is held is not known (fuser gave no answer)"
        else:
            held = "no drive was in use, so none was checked"
        if self.readers:
            procs = "a ripper is STILL RUNNING (" + ", ".join(self.readers) + ")"
        elif self.readers == ():
            procs = "no ripper process is running"
        else:
            procs = "whether a ripper is running is not known (pgrep gave no answer)"
        verdict = {
            True: "Platterpus left nothing behind",
            False: "Platterpus has closed but left this behind",
            None: "so it is not known whether Platterpus left anything behind",
        }[self.clean]
        took = f", after {self.looked_for_s:.1f} s" if self.looked_for_s else ""
        return f"exit check: {held}; {procs}, as the host sees them{took} — {verdict}"


def _with_age(reader: str, proc: Path = Path("/proc")) -> str:
    """``"14487 cyanrip"`` as ``"14487 cyanrip, running 113 s, waiting on the drive"``.

    Which copy of the app a leftover reader belongs to is a question of when it
    began, and pgrep does not say (TASKS R466). Read from ``/proc/<pid>/stat``:
    the state (``D`` is a process waiting on a device) and the start time. A
    reader that has gone, or a line of another form, is returned as it came.
    """
    try:
        # Everything after the last ")": the name before it may hold spaces.
        stat = (proc / reader.split()[0] / "stat").read_text(encoding="utf-8")
        fields = stat.rpartition(")")[2].split()
        uptime = float((proc / "uptime").read_text(encoding="utf-8").split()[0])
        age = uptime - int(fields[19]) / os.sysconf("SC_CLK_TCK")
    except (OSError, ValueError, IndexError):
        return reader
    waiting = ", waiting on the drive" if fields[0] == "D" else ""
    return f"{reader}, running {max(age, 0.0):.0f} s{waiting}"


def finish(device: str) -> ExitAudit:
    """The end of every way out: join the exit work, then say what is left."""
    exit_work.wait()
    return audit(device)


def audit(
    device: str,
    *,
    runner: drive_control.Runner | None = None,
    settle_s: float = AUDIT_SETTLE_S,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> ExitAudit:
    """Check, once the exit work is done, that the drive and the ripper are free.

    Run once the exit work is joined (``exit_work.wait``). A straggler it shows is
    a fact to read, not to act on silently. It asks again for up to ``settle_s``
    while the answer is "still there", because a killed reader takes a moment to
    go. Bounded by :data:`AUDIT_BUDGET_S`. Never raises.

    "As the host sees them": a reader in the ripping container is normally
    visible on the host, which is why the force-stop asks the host first. If a
    host ever cannot see it, this reads "nothing", and the sentence says whose
    view it is so that reading is not taken for more than it is.
    """
    run = runner or drive_control.budgeted_runner(AUDIT_BUDGET_S)
    began = clock()
    looked_for = 0.0
    try:
        while True:
            held = drive_control.device_is_held(device, run) if device else None
            readers = drive_control.running_readers(run)
            result = ExitAudit(device, held, readers, looked_for)
            # Only "still there" can change by waiting; "no answer" is an answer.
            if result.clean is not False or clock() - began >= settle_s:
                break
            sleep(_AUDIT_EVERY_S)
            looked_for = clock() - began
        if result.readers:
            named = tuple(_with_age(reader) for reader in result.readers)
            result = replace(result, readers=named)
    except Exception:  # noqa: BLE001 — an audit must never stop the exit
        log.exception("exit check could not run")
        result = ExitAudit(device=device, device_held=None, readers=None)
    if result.clean is True:
        log.info(result.sentence())
    else:
        log.warning(result.sentence())
    return result
