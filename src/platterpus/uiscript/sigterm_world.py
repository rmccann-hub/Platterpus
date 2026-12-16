"""``sigterm-world``'s reading of the post-cancel rescue: pure, no Qt (TASKS A4, R374).

Split from ``applog_verbs.py`` (the handler stays there, beside ``app-log``,
reading the same session log) when the verb learned to WAIT for the rescue's
last line (the fork's round 46 lap 1 S21), which would have taken that module
past the ~300-line heuristic. Everything here is a function of the log lines
after the cancel and a few numbers, so each rule is tested without a window:

* :func:`rescue_outcome`: what the rescue did, from its own lines;
* :func:`rescue_wait_over`: whether the rescue has finished, so the answer can
  be read yet, and why the wait ended when it has not;
* :func:`sigterm_world`: which SIGTERM world that and the log's footer show.
"""

from __future__ import annotations

import re
from typing import Final

from platterpus.cancel_rescue import (
    ENDED_LINE,
    RELEASED_ON_ITS_OWN_LINE,
    RESCUE_READ_WAIT_S,
    STOPPED,
    UNIDENTIFIED_LINE,
)
from platterpus.drive_control import FORCE_STOP_COUNTDOWN_S, LEFT_ALONE_LINE

#: The rescue's first line (``RipMixin._auto_force_stop``); then, from its
#: thread, the end of its wait (``cancel_rescue``), the outcome
#: ``drive_control.term_unsignalled_holders`` logs, and ``cancel_rescue.ENDED_LINE``.
RESCUE_MARK: Final[str] = "post-cancel rescue: device-scoped SIGTERM"
_FUSER_TERM: Final[re.Pattern[str]] = re.compile(r"fuser -k TERM \S+ rc=(?P<rc>\S+)")
#: In every line the rescue logs: its start, its wait's end, its last line.
RESCUE_LINE: Final[str] = "post-cancel rescue"

#: How long ``sigterm-world`` waits, from its start, for the rescue's LAST line
#: (``cancel_rescue.ENDED_LINE``; TASKS R374, the fork's round 46 lap 1 S21): the
#: cancel's countdown, the rescue's wait for the drive, and its SIGTERM step,
#: whose ``fuser`` calls ``drive_control`` bounds at 20 s each (two at most, so
#: 45 s covers them). Bounded: a rescue that never ends is said, not waited on.
SIGTERM_WORLD_WAIT_S: Final[float] = FORCE_STOP_COUNTDOWN_S + RESCUE_READ_WAIT_S + 45.0
#: How long it waits for a rescue to BEGIN when the window cannot say whether
#: one is armed: the countdown, and a margin for the tick that fires it.
RESCUE_BEGIN_WAIT_S: Final[float] = FORCE_STOP_COUNTDOWN_S + 5.0

#: The rescue outcomes :func:`rescue_outcome` names.
SIGNALLED: Final[str] = "signalled"
RELEASED_ON_ITS_OWN: Final[str] = "let go on its own"  # R357: it waited, sent nothing
NOTHING_HELD: Final[str] = "nothing held it"
REFUSED: Final[str] = "refused"
#: R377: held at the bound only by programs that are not the cancelled rip's
#: reader, each named and left alone; stopped by a new rip; or the cancelled
#: rip named no record, so its reader could not be told from another program.
LEFT_ALONE: Final[str] = "left another program alone"
STOPPED_BY_A_NEW_RIP: Final[str] = "stopped by a new rip"
NOT_IDENTIFIED: Final[str] = "reader not identified"
NOT_LOGGED: Final[str] = "fired, outcome not logged"
NO_RESCUE: Final[str] = "no rescue"


def rescue_outcome(after_cancel: list[str]) -> str:
    """What the post-cancel rescue did, read from the lines after the cancel.

    ``signalled`` when it SIGTERMed a holder (``fuser`` exit 0, or a ``SIGTERM
    sent to pid`` line); ``refused`` when the holder was the process the cancel
    itself had signalled (a native ripper, not the container path);
    ``nothing held it`` when the drive was already free; since R377,
    :data:`LEFT_ALONE`, :data:`STOPPED_BY_A_NEW_RIP` and :data:`NOT_IDENTIFIED`;
    otherwise :data:`NOT_LOGGED` or :data:`NO_RESCUE`, both of which decide nothing.
    """
    if not any(RESCUE_MARK in line for line in after_cancel):
        return NO_RESCUE
    if any(RELEASED_ON_ITS_OWN_LINE in line for line in after_cancel):
        return RELEASED_ON_ITS_OWN
    codes = [m.group("rc") for line in after_cancel if (m := _FUSER_TERM.search(line))]
    if "0" in codes or any("SIGTERM sent to pid" in line for line in after_cancel):
        return SIGNALLED
    if any("not signalling pid" in line for line in after_cancel):
        return REFUSED
    if any(LEFT_ALONE_LINE in line for line in after_cancel):
        return LEFT_ALONE
    if any(f"{ENDED_LINE} {STOPPED}" in line for line in after_cancel):
        return STOPPED_BY_A_NEW_RIP
    if any(UNIDENTIFIED_LINE in line for line in after_cancel):
        return NOT_IDENTIFIED
    if "1" in codes or any(
        "so no process was signalled" in line for line in after_cancel
    ):
        return NOTHING_HELD
    return NOT_LOGGED


def rescue_wait_over(
    after_cancel: list[str], waited: float, armed: bool | None
) -> str | None:
    """Whether ``sigterm-world`` may read the rescue yet; ``None`` means wait. Pure.

    **Why it waits** (TASKS R374, the fork's round 46 lap 1 S21). The Full
    acceptance run of 2026-12-14 read the log too early three times: at Z4
    (L3329) 1.2 s before the rescue's first line, and at I2 and I3 3.6 s and
    3.0 s after the cancel, before the 5 s countdown, whose rescue the next
    rip's Start then disarmed. Each said "no rescue". So the answer waits for
    the rescue's last line (``cancel_rescue.ENDED_LINE``) after its start
    (:data:`RESCUE_MARK`), and otherwise:

    * no rescue has begun and ``armed`` is False (the window's countdown is not
      running): none will, so the wait is over;
    * no rescue has begun and ``armed`` is None (the window cannot say): over
      after :data:`RESCUE_BEGIN_WAIT_S`;
    * over at :data:`SIGTERM_WORLD_WAIT_S` whatever has happened, said.

    Returns ``""`` when the rescue's last line is in, or a note on why the wait
    ended without it. ``waited`` is seconds since the step began.
    """
    starts = [i for i, line in enumerate(after_cancel) if RESCUE_MARK in line]
    if starts and any(ENDED_LINE in line for line in after_cancel[starts[-1] :]):
        return ""
    if waited >= SIGTERM_WORLD_WAIT_S:
        if starts:
            return (
                f"the rescue began but had not logged its last line {waited:.0f}s "
                "after this step began"
            )
        return f"no rescue had begun {waited:.0f}s after this step began"
    if starts:
        return None
    if armed is False:
        return "no rescue was armed: none had begun and the countdown was not running"
    if armed is None and waited >= RESCUE_BEGIN_WAIT_S:
        return (
            f"no rescue had begun {waited:.0f}s after this step began, and the "
            "window does not say whether one is armed"
        )
    return None


def rescue_armed(window: object) -> bool | None:
    """Whether the window's post-cancel countdown is running; None when unknown."""
    is_active = getattr(getattr(window, "_force_stop_timer", None), "isActive", None)
    if not callable(is_active):
        return None
    try:
        return bool(is_active())
    except RuntimeError:  # the timer's C++ object is gone with its window
        return None


def sigterm_world(rescue: str, footer: bool | None) -> str:
    """Which SIGTERM world the rig is in, from the rescue and the log's footer.

    Behind the Distrobox wrapper, Cancel SIGTERMs the wrapper's process group.
    If podman does NOT forward it, the ripper hears nothing until the rescue's
    device-scoped SIGTERM 5 s later: the rescue finds it holding the drive, and
    the log is signed after that, its first signal. If podman DOES forward it,
    the ripper heard the cancel already: on a short read it has let go before the
    rescue fires; on a read longer than 5 s the rescue's SIGTERM is its second,
    and cyanrip ``_exit``s without its footer (``cyanrip@174a134:
    src/cyanrip_main.c`` ``on_quit_signal``; ``drive_control``'s docstring).
    """
    if footer is None:
        return (
            "NOT DETERMINED: the cancelled rip's log could not be read from disk, "
            "so whether it was signed is unknown"
        )
    if rescue == RELEASED_ON_ITS_OWN and footer:
        return (
            "FORWARDED (the cancel's own SIGTERM reached the ripper, TASKS R357): it "
            "finished the read in hand, signed its log and let go of the drive while "
            "the rescue waited, and the rescue sent nothing"
        )
    if rescue == RELEASED_ON_ITS_OWN:
        return (
            "FORWARDED, YET UNSIGNED: the ripper let go of the drive with no signal "
            "of the rescue's, so the cancel's SIGTERM alone ended it, and its log "
            "has no footer: a finding for the fork, not a second signal of ours"
        )
    if rescue == SIGNALLED and footer:
        return (
            "ONE SIGNAL (podman does not forward the wrapper's SIGTERM): the ripper "
            "still held the drive after the rescue's wait, and signed its log after "
            "the rescue's SIGTERM, so that was its first"
        )
    if rescue == SIGNALLED:
        return (
            "SECOND SIGNAL, the hazard: the ripper still held the drive after the "
            "rescue's wait and its log has no footer, which is what a forwarded "
            "SIGTERM followed by the rescue's looks like (a read longer than the wait)"
        )
    if rescue == NOTHING_HELD:
        return (
            "FORWARDED, probably: the ripper had let go of the drive before the "
            "rescue fired 5 s after Cancel, so something stopped it sooner: podman "
            "forwarding the cancel's SIGTERM, or the rip ending on its own. The read "
            "was short enough that the rescue was no second signal"
        )
    if rescue == REFUSED:
        return (
            "NOT THE CONTAINER PATH: the process holding the drive was the one the "
            "cancel signalled itself (a native cyanrip), so the rescue left it alone"
        )
    if rescue == LEFT_ALONE and footer:
        return (
            "FORWARDED, probably (TASKS R377): at the end of the rescue's wait no "
            "process holding the drive was the cancelled rip's reader, which had let "
            "go and signed its log with no signal of the rescue's; what still held "
            "the drive was another program, named in the log and left alone"
        )
    if rescue == LEFT_ALONE:
        return (
            "NOT DETERMINED, UNSIGNED: the cancelled rip's reader was not among the "
            "drive's holders at the end of the rescue's wait and had no signal of "
            "the rescue's, yet its log has no footer; another program held the "
            "drive and was left alone (TASKS R377)"
        )
    if rescue == STOPPED_BY_A_NEW_RIP:
        return (
            "NOT DETERMINED: a new rip started during the rescue's wait, which stops "
            "the rescue (TASKS R377), so it cannot show whether the cancel's SIGTERM "
            "reached the ripper"
        )
    if rescue == NOT_IDENTIFIED:
        return (
            "NOT DETERMINED: the cancelled rip named no --diagnostics record, so the "
            "rescue could not tell its reader from another program and signalled "
            "nothing (TASKS R377)"
        )
    return (
        f"NOT DETERMINED: the rescue's outcome is not in this launch's log ({rescue})"
    )


def signal_lines(after_cancel: list[str]) -> list[str]:
    """The lines of the rescue's SIGTERM step, as ``term_unsignalled_holders`` logs them."""
    return [
        line
        for line in after_cancel
        if _FUSER_TERM.search(line)
        or "SIGTERM sent to pid" in line
        or "not signalling pid" in line
        or LEFT_ALONE_LINE in line
        or UNIDENTIFIED_LINE in line
        or "so no process was signalled" in line
    ]
