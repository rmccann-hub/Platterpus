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

**And only when the rip's own banner says the lock HELD** (TASKS R267). Asking
for the lock is not holding it: in the owner's Full acceptance run of 2026-12-04
every one of 445 banner lines read ``Tray lock:      not held: libcdio returned
"driver operation not permitted", with no sense data`` (the fork's round 44 lap
7 S7; their reading, not verified by us: libcdio opens a Linux drive read-only,
and Linux allows PREVENT ALLOW MEDIUM REMOVAL without CAP_SYS_RAWIO only on a
device opened for writing). Telling a person "the tray should NOT open" over a
lock that is not held would be false, and the button would end the rip. So both
steps first wait (up to :data:`LOCK_LINE_WAIT_S`) for the live rip's ``Tray
lock:`` row, read by the rip log's own reader
(``parsers.cyanrip_run_notes.read_tray_lock``), and :func:`lock_gate` lets only
``held`` through: ``not held``, an unknown wording, or no row at all is "not
measured", in the line's own words, with nothing sent and nobody asked.

**A press is read from the drive and the rip, not only the console's button**
(TASKS R397): on 2026-12-19 the owner pressed it and clicked nothing, cyanrip
stopped on *Drive media changed* at 16:25:43Z, the app read the tray open 2 s
after the rip ended, and the step said *nobody pressed the button*. So
:func:`press_words` weighs cyanrip's line (:func:`disc_stop_line`) and the app's
media poll after the rip, and says what neither can tell; and since TASKS R402
the rip's own record (``locked_eject_record``) says what the drive reported. From
``.41`` that line may itself carry the drive's word that its tray is open (R452).

**And what the drive's lock read at the end** (the fork's round 47 lap 1 S5 and
S20, their PP-21): from ``.40`` cyanrip's closing block says it in one line, ``Lock
at exit:``, read before cyanrip lets its own lock go (:func:`lock_at_exit`). On this
rig's host a press makes udev unlock the drive, so a press should leave ``NOT held``
there; but the line says only that the lock was gone, not what let it go nor that
the tray moved, and :func:`exit_lock_clause` says no more than that. An older build
prints no line, and the words are then what they were.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import TYPE_CHECKING, Final

from platterpus.parsers.cyanrip_run_notes import (
    LOCK_AT_EXIT_HELD,
    LOCK_AT_EXIT_LINE,
    LOCK_AT_EXIT_NOT_HELD,
    LOCK_AT_EXIT_NOT_PRESENT,
    LOCK_AT_EXIT_NOT_READ,
    TRAY_LOCK_HELD,
    TRAY_LOCK_LINE,
    TRAY_LOCK_NOT_HELD,
    LockAtExit,
    read_lock_at_exit,
    read_tray_lock,
)
from platterpus.uiscript import locked_eject_record as ler

if TYPE_CHECKING:
    from platterpus.drive_tray import TrayCycle
    from platterpus.uiscript.locked_eject_record import TrayLockRecord

#: The flag whose presence in the live rip's argv both asks need.
LOCK_TRAY_FLAG: Final[str] = "--lock-tray"
#: How long a step waits for the rip to end after its ask: tracks 1 to 3 of the
#: reference disc and a securing pass, with room. Past it, no verdict (INFO).
RIP_WAIT_S: Final[float] = 3 * 3600.0
#: How long a step waits for the live rip's ``Tray lock:`` row before it says
#: none came: the row is in the header cyanrip prints once the drive is open,
#: which on this rig has taken up to 110 s (the fork's HW-20).
LOCK_LINE_WAIT_S: Final[float] = 300.0
#: The most of a line kept in the step's words.
_MAX_LINE_CHARS: Final[int] = 400

#: cyanrip's own words when the drive reports a media change mid-read: its audio
#: read loop asks ``get_media_changed`` (libcdio's ``cdio_get_media_changed``, at
#: most once a second) before each frame and stops the rip on a change
#: (cyanrip@b01dfff:src/cyanrip_main.c:3123-3128, :196-205; exit 74, I/O error).
MEDIA_CHANGED_WORDS: Final[str] = "Drive media changed, stopping!"
#: The two ways cyanrip says a rip ended over its disc: the words above and, from
#: ``.41`` (the fork's round 48 lap 1 S6, TASKS R452), *Drive answered a read with no
#: disc present (…, tray open), stopping!*, printed when a read meets the open tray
#: before the check between frames does. A press can end a rip on either, so this
#: step looks for both (``media_change.py`` reads the same two in a finished log).
_DISC_STOP: Final[re.Pattern[str]] = re.compile(
    r"^\s*(?:Drive media changed|Drive answered a read with no disc present)\b"
)
#: How the second says that the drive itself reported its tray open.
_TRAY_OPEN_SAID: Final[str] = ", tray open)"

#: How long ``press-eject-button`` watches the tray after its rip ends, before it
#: asks the drive: on 2026-12-19 the tray opened about 2 s after the rip let go
#: (TASKS R397), and the app's media poll reads every 2.5 s.
AFTER_RIP_WATCH_S: Final[float] = 10.0
#: ``press-eject-button``'s time box when the script names none, and its most.
PRESS_DEFAULT_S: Final[int] = 120
PRESS_MAX_S: Final[int] = 600

#: ``eject``'s words for a refusal the kernel made because the device is open:
#: ``EBUSY``'s "Device or resource busy", or util-linux's own "in use".
_KERNEL_BUSY: Final[re.Pattern[str]] = re.compile(r"\bbusy\b|\bin use\b", re.I)

#: The console's own button, clicked once the drive's has been pressed.
PRESSED_BUTTON: Final[str] = "I &pressed the eject button"
#: What the console shows the person while ``press-eject-button`` waits.
PRESS_PROMPT: Final[str] = (
    ">>> BY HAND, NOW: press the eject button on the FRONT OF THE DRIVE once. A rip "
    "is reading with the tray locked, so the tray should NOT open, though some "
    "drives open it all the same; pressing it is safe. If it does open, LEAVE THE "
    "SAME DISC IN IT, and leave it open: the test looks for that, closes it itself, "
    "and reads this disc again. Then click 'I pressed the eject button' below. If "
    "you are not here, nothing is lost: the step records that nobody pressed it."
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


def lock_line(lines: Iterable[object]) -> str | None:
    """The first ``Tray lock:`` row in a rip's output, or None. Never raises."""
    try:
        for line in lines:
            if not isinstance(line, str):
                continue
            text = line.rstrip("\r\n")
            if len(text) <= 8192 and TRAY_LOCK_LINE.match(text):
                return text[:_MAX_LINE_CHARS]
    except (TypeError, RuntimeError):  # a list another thread changed: next tick
        return None
    return None


def lock_at_exit(lines: Iterable[object]) -> LockAtExit:
    """The LAST ``Lock at exit:`` row in a rip's output (``.40``). Never raises.

    The last, because each of a rip's passes ends with its own closing block, and
    the newest is the one read after the press. ``not_present`` with no row.
    """
    found = LockAtExit()
    try:
        for line in lines:
            if isinstance(line, str) and len(line) <= 8192:
                match = LOCK_AT_EXIT_LINE.match(line.rstrip("\r\n"))
                if match is not None:
                    found = read_lock_at_exit(match.group("value"))
    except (TypeError, RuntimeError):  # a list another thread changed: as read so far
        return found
    return found


def exit_lock_clause(lock: LockAtExit | None) -> str:
    """What cyanrip's ``Lock at exit:`` says, in words, or ``""`` for no line."""
    if lock is None or lock.state == LOCK_AT_EXIT_NOT_PRESENT:
        return ""
    if lock.state == LOCK_AT_EXIT_HELD:
        return (
            "cyanrip's Lock at exit: says the drive's lock state still read held at "
            "the end, before cyanrip released its own lock (the drive's state, not "
            "whose lock it is)"
        )
    if lock.state == LOCK_AT_EXIT_NOT_HELD:
        return (
            "cyanrip's Lock at exit: says the drive's lock state read NOT held at the "
            "end, before cyanrip released its own lock, so something let the lock go "
            "during the rip; the line does not say what, nor that the tray moved"
        )
    if lock.state == LOCK_AT_EXIT_NOT_READ:
        return (
            "cyanrip's Lock at exit: says the lock was not read at the end "
            f"({lock.reason or 'no reason given'})"
        )
    return (
        "cyanrip's Lock at exit: is in a wording this build does not read "
        f"({lock.reason or 'an empty value'})"
    )


def disc_stop_line(lines: Iterable[object]) -> str:
    """The line on which cyanrip ended a rip over its disc, or ``""``. Never raises."""
    try:
        for line in lines:
            if isinstance(line, str) and len(line) <= 8192 and _DISC_STOP.match(line):
                return line.strip()[:_MAX_LINE_CHARS]
    except (TypeError, RuntimeError):  # a list another thread changed: not seen
        return ""
    return ""


def lock_gate(line: str | None, *, rip_reading: bool) -> tuple[bool, str]:
    """``(go, why not)``: only a row that says the lock is held lets a step ask.

    Never raises. ``line`` is :func:`lock_line`'s answer once the wait is over
    (or the rip ended); ``why not`` starts "not measured:" and quotes the line.
    """
    if line is None:
        if not rip_reading:
            return False, (
                "not measured: the rip ended before it printed its Tray lock: line, "
                "so no lock is known to have held"
            )
        return False, (
            f"not measured: the rip printed no Tray lock: line within "
            f"{LOCK_LINE_WAIT_S:.0f} s, so no lock is known to hold"
        )
    match = TRAY_LOCK_LINE.match(line)
    lock = read_tray_lock(match.group("value") if match else None)
    if lock.state == TRAY_LOCK_HELD:
        return True, ""
    if lock.state == TRAY_LOCK_NOT_HELD:
        return False, f"not measured: the drive's lock was not held ({line.strip()})"
    return False, (
        "not measured: the drive's lock was not shown to hold; cyanrip's line is "
        f"in a wording this build does not read ({line.strip()})"
    )


def eject_answer(value: object) -> tuple[bool, str]:
    """``request_eject``'s ``(opened, said)``, or a refusal saying it gave none."""
    if (
        isinstance(value, tuple)
        and len(value) == 2
        and isinstance(value[0], bool)
        and isinstance(value[1], str)
    ):
        return value[0], value[1]
    return False, "the eject request gave no answer"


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


def press_words(
    answered: bool,
    seconds: int,
    tray_open: bool,
    *,
    stopped: str = "",
    opened_after_s: float | None = None,
    record: TrayLockRecord | None = None,
    exit_lock: LockAtExit | None = None,
) -> str:
    """:func:`_press_clause`, then what the drive's lock read at the end, where
    the build prints it (``.40``; the fork's round 47 lap 1 S20)."""
    words = _press_clause(
        answered,
        seconds,
        tray_open,
        stopped=stopped,
        opened_after_s=opened_after_s,
        record=record,
    )
    return "; ".join(part for part in (words, exit_lock_clause(exit_lock)) if part)


def _press_clause(
    answered: bool,
    seconds: int,
    tray_open: bool,
    *,
    stopped: str,
    opened_after_s: float | None,
    record: TrayLockRecord | None,
) -> str:
    """The press's clause (R397). ``tray_open``: found open after the rip;
    ``stopped``: :func:`disc_stop_line` of its output; ``opened_after_s``:
    when, after the rip ended, the app's media poll first read the tray open. The
    poll sleeps while a rip holds the drive, so neither says when it opened;
    ``record``, the rip's own record (R402, ``locked_eject_record``), can."""
    said = (
        "you said you pressed it" if answered else "nobody clicked the console's button"
    )
    opened = opened_after_s is not None or tray_open
    reported = record is not None and record.tray_open_reported is True
    when = (
        f"the tray was first read open {opened_after_s:.0f} s after the rip ended"
        if opened_after_s is not None
        else "the tray was found open after the rip ended"
    )
    seen = [when, ler.record_clause(record)] if opened else [ler.record_clause(record)]
    # Nothing in a rip shows the tray shut or the lock held (fork R46 lap 11 S10).
    unseen = "; ".join(["the tray was not seen open", *seen])
    if stopped:
        what = (
            "the drive's media-change report"
            if stopped.startswith("Drive media changed")
            else "the drive's answer to a read"
        )
        report = f"{what} ('{stopped}') after the press was asked for ({said})"
        if (
            opened or reported or _TRAY_OPEN_SAID in stopped
        ):  # the tray shown open shows the press too
            head = f"a press reached the drive under the lock: cyanrip stopped the rip on {report}"
            return "; ".join([head, *seen])
        # A media change has more causes than a press (the fork's R46 lap 9 S9).
        return (
            f"cyanrip stopped the rip on {report}; what made the drive report it is "
            "not shown, since neither the rip's record nor the app's tray check shows "
            f"the tray open; {'; '.join(seen)}"
        )
    if opened or reported:
        lead = f"THE TRAY WAS OPEN {'after' if opened else 'during'} the rip"
        return "; ".join([f"{lead} ({said}; the rip reported no media change)", *seen])
    if answered:
        return f"you said you pressed the drive's eject button; {unseen}"
    return (
        f"not measured: nobody said they pressed the button within {seconds} s, the "
        f"rip reported no media change, and {unseen}"
    )


def rest_words(
    *,
    rip_ended: bool,
    rip_status: str,
    tray_open: bool,
    closed: TrayCycle | None,
    shut_again: bool = False,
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
    elif shut_again:
        parts.append("the tray was shut again by the time the step looked")
    return "; ".join(parts)
