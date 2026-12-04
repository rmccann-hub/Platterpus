"""The words and rules of X7, the tray asked to open under a live lock (R265). Pure.

**Two asks, and why there are two** (the owner's *"Allow, as a measurement
(Recommended)"* of 2026-12-04, then the coordinator's reading of the same day).
cyanrip's ``--lock-tray`` sends PREVENT ALLOW MEDIUM REMOVAL, and what that
guards is the drive's own front-panel eject button. A software eject cannot
reach it while cyanrip has the drive open: as we read the Linux cdrom driver
(``drivers/cdrom/cdrom.c``, ``cdrom_ioctl_eject``; not re-read in this session),
CDROMEJECT returns ``-EBUSY`` whenever another opener holds the device, before
the drive is asked. So:

* ``eject-while-ripping`` keeps the software request, and says honestly when the
  kernel refused it, so the drive's lock was not reached (:func:`request_words`);
* ``press-eject-button`` is the real check: a person presses the drive's own
  button once within a time box, says so in the console, and the step records
  whether the tray moved (:func:`press_words`).

Both run only under a rip this script started with ``--lock-tray`` on a build
that lists it (:func:`precondition_problem`); both are INFO, never FAIL; and a
tray that opened is closed once the rip has ended (:func:`rest_words`).
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from platterpus.drive_tray import TrayCycle

#: The flag whose presence in the live rip's argv both asks need.
LOCK_TRAY_FLAG: Final[str] = "--lock-tray"
#: How long a step waits for the rip to end after its ask: tracks 1 to 3 of the
#: reference disc and a securing pass, with room. Past it, no verdict (INFO).
RIP_WAIT_S: Final[float] = 3 * 3600.0
#: ``press-eject-button``'s time box when the script names none, and its most.
PRESS_DEFAULT_S: Final[int] = 120
PRESS_MAX_S: Final[int] = 600

#: ``eject``'s words for a refusal the kernel made because the device is open:
#: ``EBUSY``'s "Device or resource busy", or util-linux's own "in use".
_KERNEL_BUSY: Final[re.Pattern[str]] = re.compile(r"\bbusy\b|\bin use\b", re.I)

#: What the console shows the person while ``press-eject-button`` waits.
PRESS_PROMPT: Final[str] = (
    ">>> BY HAND, NOW: press the eject button on the FRONT OF THE DRIVE once. A rip "
    "is reading with the tray locked, so the tray should NOT open, and pressing "
    "it is safe. Then click 'I pressed the eject button' below. If you are not "
    "here, nothing is lost: the step records that nobody pressed it."
)


def precondition_problem(
    *, device: str, own_rip: bool, build_lists: bool, rip_argv: tuple[str, ...]
) -> str:
    """Why neither ask may be made now, or ``""`` when it may."""
    if not device:
        return "no drive is selected"
    if not own_rip:
        return "no rip this script started is reading, so there is nothing to ask under"
    if not build_lists:
        return "the installed ripper build does not list --lock-tray, so no lock holds the tray"
    if LOCK_TRAY_FLAG not in rip_argv:
        return "the rip under it was not started with --lock-tray, so no lock holds the tray"
    return ""


def press_seconds(args: tuple[str, ...] | list[str]) -> tuple[int | None, str]:
    """``press-eject-button [seconds]``'s time box, or None and why not."""
    if not args:
        return PRESS_DEFAULT_S, ""
    try:
        seconds = int(args[0])
    except ValueError:
        return None, f"{args[0]!r} is not a whole number of seconds"
    if not 10 <= seconds <= PRESS_MAX_S:
        return None, f"the time box is 10 to {PRESS_MAX_S} seconds, not {seconds}"
    return seconds, ""


def kernel_refused(said: str) -> bool:
    """Whether ``eject``'s words are the kernel's "the device is open" refusal."""
    return bool(_KERNEL_BUSY.search(said or ""))


def request_words(opened: bool, said: str) -> str:
    """The software request's clause: refused by whom, or the tray opened."""
    if opened:
        return (
            "THE TRAY OPENED on a CD-ROM eject request while the rip was reading, "
            "though the rip had asked for --lock-tray"
        )
    if kernel_refused(said):
        return (
            "the eject request was refused by the kernel (the device is open), so "
            f"the drive's lock was not reached ({said})"
        )
    return (
        "the eject request was refused and the tray did not move "
        f"({said or 'eject gave no words'}); whether the kernel or the drive "
        "refused is in those words"
    )


def press_words(answered: bool, seconds: int, tray_open: bool) -> str:
    """The button press's clause, from the person's answer and the tray."""
    if tray_open:
        who = (
            "after the button was pressed"
            if answered
            else "(nobody said they pressed the button)"
        )
        return (
            f"THE TRAY OPENED {who} while the rip held --lock-tray: the drive's "
            "lock did not hold against its own button"
        )
    if answered:
        return (
            "the drive's eject button was pressed and the tray stayed SHUT: the "
            "drive's lock held"
        )
    return f"not measured: nobody pressed the button within {seconds} s (the tray stayed shut)"


def rest_words(
    *, rip_ended: bool, rip_status: str, tray_open: bool, closed: TrayCycle | None
) -> str:
    """How the rip ended, and what became of a tray that opened."""
    if rip_ended:
        parts = [f"the rip then ended: {rip_status or 'its status line was empty'}"]
    else:
        parts = [
            f"the rip was still running {RIP_WAIT_S / 3600:.0f} h after the ask; "
            "this step ends without a verdict on it"
        ]
    if tray_open:
        if closed is None:
            parts.append("the tray was NOT closed (the rip had not ended)")
        elif closed.closed and not closed.problem:
            parts.append(
                f"the tray was closed after the rip ended; disc back after "
                f"{closed.ready_after_s}s"
            )
        else:
            parts.append(f"closing the tray after the rip: {closed.problem}")
    return "; ".join(parts)
