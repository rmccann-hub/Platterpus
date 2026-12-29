"""Which notice a test run shows now: the drive is moving, or it is your turn (R353).

**Why** (the owner, 2026-12-12: *"when you are opening and closing the drive you
have a text box saying not to touch anything ... and when you actually want a
disk change you have a different one saying waiting on me to change the disk to
X"*). A run asks a person for two opposite things, and one line in the console
said both the same way:

* **the drive is moving by itself** (``cycle-tray``, ``eject-while-ripping``,
  ``record-search-stopped``): hands off; a tray pushed or a disc pulled then is a measurement spoiled;
* **your turn** (``swap-disc`` waiting for a disc, ``press-eject-button``
  waiting for the drive's own button, or a drive that has gone and needs its
  cable looked at, TASKS R419): the run waits for the person, and says
  for what, by the script's own words, and for how long.

This module decides which, from the runner's own state, once a second when the
console asks (:meth:`RunNoticeMixin.current_notice`); the window that shows it
is ``ui/dialogs/run_notice_window.py``. Pure, no Qt; never raises.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

from platterpus.uiscript import search_eject

if TYPE_CHECKING:
    from platterpus.uiscript.script import Step

#: The two kinds, which the window shows visibly differently.
DRIVE_MOVING: Final[str] = "drive moving"
YOUR_TURN: Final[str] = "your turn"

#: The steps that move the tray by themselves while they run.
TRAY_MOVING_VERBS: Final[frozenset[str]] = frozenset(
    {
        "cycle-tray",
        "eject-while-ripping",
        "record-search-stopped",
        "force-stop-rip",
        "record-kept-tracks",
    }
)

DRIVE_MOVING_TITLE: Final[str] = "Drive test in progress: don't touch the tray"


@dataclass(frozen=True)
class Notice:
    """One notice: its kind, its title, the line under it, and its identity.

    ``key`` changes when the notice is a new one (another disc asked for, another
    step), so the console sends one desktop notification per your-turn notice and
    not one a second.
    """

    kind: str
    title: str
    body: str
    key: str


def drive_moving(step: Step) -> Notice:
    """The hands-off notice for a step that moves the tray by itself."""
    what = {
        "cycle-tray": "opening and closing the tray with the disc in",
        "record-search-stopped": "closing the tray you opened",
        "force-stop-rip": "stopping a rip by force, which opens the tray",
        "record-kept-tracks": "closing the tray the Force stop opened",
    }.get(step.verb, "asking the tray to open while a rip holds it locked")
    return Notice(
        DRIVE_MOVING,
        DRIVE_MOVING_TITLE,
        f"The test is {what} by itself (L{step.line_no}, {step.verb}). Leave the "
        "drive alone; this closes when the step ends.",
        f"drive:{step.line_no}",
    )


def disc_wanted(words: str, countdown: str, line_no: int) -> Notice:
    """The your-turn notice for a disc swap: the script's words name the disc.

    ``countdown`` is the console's own line (``"Waiting for <words>: 11 min left
    (until 9:26 PM)"``); the title already names the disc, so only the time is
    kept from it.
    """
    left = countdown.removeprefix(f"Waiting for {words}: ")
    return Notice(
        YOUR_TURN,
        f"Your turn: put in {words}",
        (f"Time left: {left}. " if left else "")
        + "Then close the tray and leave the disc in: the test carries on by itself "
        "once the drive has read it.",
        f"disc:{line_no}:{words}",
    )


def button_wanted(prompt: str, line_no: int) -> Notice:
    """The your-turn notice for the drive's own eject button (the BY HAND press)."""
    coming = prompt == search_eject.READY_PROMPT  # the drive first, the button later
    return Notice(
        YOUR_TURN,
        search_eject.READY_TITLE
        if coming
        else "Your turn: press the drive's eject button once",
        prompt,
        f"button:{line_no}",
    )


def drive_wanted(drive: str, left_s: float, since: float) -> Notice:
    """The your-turn notice for a drive that has gone (``drive_gone_stop``)."""
    minutes = max(1, round(left_s / 60))
    return Notice(
        YOUR_TURN,
        "Your turn: check the drive's power and cable",
        f"{drive} is not answering: Linux has lost contact with it. Leave the disc "
        "in the drive and this window open: the test carries on by itself when the "
        f"drive is back, and stops in {minutes} min if it is not.",
        f"drive-gone:{since}",
    )


class RunNoticeMixin:
    """``current_notice()`` for the console, read from the runner's own state."""

    if TYPE_CHECKING:
        _deadline_step: Step | None
        _index: int
        _swap_countdown: tuple[str, float, int] | None

        def swap_countdown_line(self) -> str: ...
        def hand_prompt_line(self) -> str: ...
        def drive_gone_notice(self) -> Notice | None: ...

    def current_notice(self) -> Notice | None:
        """The notice the console shows now, or None. GUI thread; never raises.

        Your turn wins over the drive moving: a step that asks a person is
        waiting for that person, whatever else it does.
        """
        try:
            gone = self.drive_gone_notice()
            if gone is not None:
                return gone  # nothing else can be asked for without a drive
            hand = self.hand_prompt_line()
            step = self._deadline_step
            if hand:
                return button_wanted(hand, step.line_no if step is not None else 0)
            waiting = self._swap_countdown
            if waiting is not None and waiting[2] == getattr(self, "_index", -1):
                line = step.line_no if step is not None else 0
                return disc_wanted(waiting[0], self.swap_countdown_line(), line)
            if step is not None and step.verb in TRAY_MOVING_VERBS:
                return drive_moving(step)
        except (AttributeError, TypeError, ValueError, IndexError):
            return None
        return None
