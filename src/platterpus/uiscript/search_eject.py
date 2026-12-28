"""The words and rules of X8: the drive's button pressed under ``cyanrip -f`` (R507). Pure.

**What it asks** (the fork's round 48 lap 7 S23, their HW-36). Until ``.42`` a search
for the drive's offset whose disc went away read on from an empty drive until it was
killed. ``.42`` asks the drive as a rip does, says which of a rip's own three lines
ended it, and exits 74 (``cyanrip@aae8b160:src/cyanrip_main.c:2042``,
``crip_search_lost_disc``). No fixture can show it: it needs a drive, and a hand on
the drive's button.

**Why a person is asked twice.** The search lasts half a minute to a little over one
minute (31 to 66 s in the twenty filed runs), too short for somebody to notice it,
come over and press. So ``ready-to-press`` first waits for the person to say they are
at the drive, and only then does ``press-eject-in-search`` start the search. A press
while cyanrip is still opening the drive would measure the opening and not the
search, so the words to press appear only once cyanrip has said it is reading a
track (:func:`reading`).

**When it is not measured.** Nobody came, nobody pressed, or a build before
:data:`FIRST_BUILD`, which would read an empty drive for minutes and has nothing to
show. Each says so.

**What can fail** (declared in ``docs/testing.md``, X8, before any run carried it).
Only what the output settles by itself: cyanrip said the disc had gone and did not
exit 74, or the search had to be killed with the tray found open. Everything else is
information, since a person's press is not something a run can be marked on.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, Final

from platterpus.parsers.cyanrip_offset_search import parse_found_offset

if TYPE_CHECKING:
    from platterpus.drive_tray import TrayCycle

#: The verb that starts the search, whose output is read as it comes.
PRESS_VERB: Final[str] = "press-eject-in-search"
#: The search, as section O runs it.
SEARCH_ARGS: Final[tuple[str, ...]] = ("-N", "-d", "(device)", "-f")
#: The first fork build that ends a search whose disc went (its US-95).
FIRST_BUILD: Final[int] = 42
#: ``CRIP_EXIT_IOERR``: what a rip exits with when its disc goes, and now a search.
DISC_GONE_EXIT: Final[int] = 74
#: What cyanrip prints as each track's reads begin.
_READING: Final[str] = "Loading data for track "

#: ``ready-to-press``'s own time box when the script names none.
READY_DEFAULT_S: Final[int] = 180
#: How long ``record-search-stopped`` looks for a tray that is still opening.
TRAY_LOOK_S: Final[int] = 10

READY_TITLE: Final[str] = "Your turn: come to the drive"
READY_BUTTON: Final[str] = "I am at the &drive"
READY_PROMPT: Final[str] = (
    ">>> BY HAND, SOON: come to the drive. This test asks you to press the eject "
    "button on the FRONT OF THE DRIVE once, but only when it says so. Click 'I am at "
    "the drive' below when you are there. The search then starts, and the words to "
    "press come within a minute. If you are not here, nothing is lost: the step "
    "records that nobody came."
)
#: Said in the transcript when the search starts, before it reads.
WAIT_WORDS: Final[str] = (
    ">>> The search has started. DO NOT PRESS YET: wait for the words that say to."
)
PRESS_PROMPT: Final[str] = (
    ">>> BY HAND, NOW: press the eject button on the FRONT OF THE DRIVE once. cyanrip "
    "is reading the disc to find the drive's offset and does not lock the tray, so "
    "the tray SHOULD OPEN; pressing it is safe. LEAVE THE SAME DISC IN IT, and leave "
    "it open: the test closes it itself and reads this disc again. There is nothing "
    "to click: the test sees the press by itself."
)


def build_problem(build: int | None) -> str:
    """Why this build is not asked, or ``""``. ``build`` is the fork's own number."""
    if build is None:
        return (
            "not measured: which fork build is installed has not been read, and one "
            f"before .{FIRST_BUILD} would search an empty drive for minutes"
        )
    if build < FIRST_BUILD:
        return (
            f"not measured: the installed ripper is .{build}, and stopping a search "
            f"when the disc goes came with .{FIRST_BUILD}; nobody was asked"
        )
    return ""


def reading(lines: Iterable[object]) -> bool:
    """Whether the search has begun to read a track. Never raises."""
    try:
        return any(isinstance(line, str) and _READING in line for line in lines)
    except (TypeError, RuntimeError):  # a list another thread changed: next tick
        return False


def search_verdict(
    *, exit_code: int | None, output: str, tray_open: bool
) -> tuple[bool, str]:
    """``(may stand, words)``: False only where the output alone shows a fault.

    ``exit_code`` is None for a search that was killed or never reaped, which is not
    an exit of 0. The person is not asked whether they pressed: a search that ends
    takes the question away with it, and its ending is the better witness. Never
    raises.
    """
    tray = "the tray was found open" if tray_open else "the tray was not found open"
    found = parse_found_offset(output)
    if found.disc_gone:
        head = f"cyanrip ended the search on '{found.disc_gone}'"
        if exit_code == DISC_GONE_EXIT:
            return True, (
                f"{head} and exit {exit_code}, as it should when the disc goes; {tray}"
            )
        ended = "no exit code" if exit_code is None else f"exit {exit_code}"
        return False, f"{head}, but with {ended}, not {DISC_GONE_EXIT}; {tray}"
    if exit_code is None:
        words = "the search did not end by itself and was stopped at its limit"
        return not tray_open, f"{words}; {tray}"
    if found.summarised:
        return True, (
            f"not measured: the search ran to its end (exit {exit_code}) and found "
            f"{found.offset:+d}, so its disc did not go: the button was not pressed "
            f"while it read, or pressing it did nothing; {tray}"
        )
    why = f": '{found.gave_up}'" if found.gave_up else ""
    return True, (
        f"not measured: the search ended in exit {exit_code}{why}, and not on a disc "
        f"that went; {tray}"
    )


def tray_words(closed: TrayCycle | None) -> str:
    """What became of a tray found open, or ``""`` where none was."""
    if closed is None:
        return ""
    if closed.closed and not closed.problem:
        return f"; the tray was closed; disc back after {closed.ready_after_s}s"
    return f"; closing the tray: {closed.problem}"
