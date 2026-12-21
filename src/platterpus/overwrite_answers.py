"""What the overwrite prompt's answers did to a test run's app rips (TASKS R401).

**Why.** The owner's Full acceptance run of 2026-12-19 (0.7.138 with ``.39``)
carried a ``RIPLOGS.txt`` that said *"SHORT BY 2: the run's record names 94 rip
folder(s) and 92 log(s) are carried"*, and every log there was, was there. The
two were section H2's, by design: L1576 rips the title *overwrite answers*,
L1581's ``answer-dialog click=cancel`` on *Album already ripped* starts nothing,
and L1585's ``click=replace`` rips into L1576's folder. Three ``rip`` steps, one
folder, and the count (``rip_log_tally``) expected a folder per ``rip`` step, so
the fork's careful reading of the run asked which two, and why.

**What this reads, and from where.** The run's OWN record: the ``answer-dialog``
step after a ``rip``, and the button its detail says it pressed. Never the
title alone, which cannot tell a designed Cancel from a rip that wrote nothing,
and never the script's words, which say what was ASKED (``click=cancel``), not
what HAPPENED (the label the step says it clicked).

**Which direction is safe.** The thing protected is a missing rip log being
named. So only the answers this can read for certain change what a rip owes;
anything else, ``answer-dialog ok`` included (see :data:`_ANSWERED`), leaves the
rip owing its folder, and the worst that does is a SHORT line a reader clears
by reading.

Pure; no Qt; never raises.
"""

from __future__ import annotations

import ast
import re
from typing import Final

#: The overwrite prompt's title when a folder of the album holds a rip
#: (``main_window_rip._confirm_known_overwrite``): the one prompt with Replace.
#: Its other title, *Which album folder?*, offers no Replace, and its Cancel is
#: not read here (no committed script answers that prompt).
OVERWRITE_PROMPT: Final[str] = "Album already ripped"

#: The two buttons whose answer leaves no folder of a rip's own, as
#: ``answer-dialog`` records the label it clicked, casefolded.
CANCEL_BUTTON: Final[str] = "cancel"
REPLACE_BUTTON: Final[str] = "replace"

#: What an answer did to the rip it answered: started no rip at all, or ripped
#: into the folder an earlier rip of the run made. "" is neither: the rip owes a
#: folder of its own.
CANCELLED: Final[str] = "cancelled"
REPLACED: Final[str] = "replaced"

#: RIPLOGS.txt's heading over the steps :func:`by_design_line` names.
BY_DESIGN_HEADING: Final[str] = (
    "By design, these `rip` steps owe no folder of their own (the overwrite "
    "prompt's answers, as the run recorded them, TASKS R401):"
)

#: What ``answer-dialog`` records once it answered a dialog
#: (``runner._do_answer_dialog``): ``clicked 'Cancel' on 'Album already ripped'
#: (matched '…')`` for ``click=``, and ``dismissed 'Album already ripped'
#: (matched '…')`` for ``cancel`` (``reject()``, which the prompt reads as
#: Cancel). The Full acceptance runs of rounds 40 to 43 recorded exactly the
#: first shape at L900 (Cancel) and L904 (Replace).
#:
#: NOT ``accepted …``: ``ok`` on this box leaves no button clicked, so the
#: product reads it as Cancel too (``tests/test_uiscript_rip_verbs.py``,
#: ``test_answer_dialog_ok_does_not_choose_a_button_on_this_dialog_shape``),
#: but the record says "accepted", and a count that second-guessed its record
#: could stop asking for a log that is really missing.
#:
#: Each label and title is a Python ``repr`` (``!r``), single- or double-quoted,
#: read back by :func:`_literal`; each is bounded, so a long detail cannot stall
#: the match (``tests/test_regex_bounded_time.py`` times this literal).
_ANSWERED: Final[re.Pattern[str]] = re.compile(
    r"""^(?:clicked (?P<button>'(?:[^'\\]|\\.){0,400}'|"(?:[^"\\]|\\.){0,400}") on"""
    r"""|(?P<dismissed>dismissed)) """
    r"""(?P<title>'(?:[^'\\]|\\.){0,400}'|"(?:[^"\\]|\\.){0,400}") \(matched """
)


def _literal(text: str) -> str | None:
    """A string's ``repr`` read back, or None when it is not one."""
    try:
        value = ast.literal_eval(text)
    except (ValueError, SyntaxError, MemoryError, RecursionError):
        return None
    return value if isinstance(value, str) else None


def prompt_answer(detail: str) -> str | None:
    """The button an ``answer-dialog`` step says it pressed on the overwrite
    prompt, casefolded (``"cancel"``, ``"replace"``, ``"rip to a new folder"``),
    or None for another dialog or a detail this cannot read. Never raises."""
    match = _ANSWERED.match(detail.strip())
    if match is None or _literal(match.group("title")) != OVERWRITE_PROMPT:
        return None
    if match.group("dismissed"):
        return CANCEL_BUTTON
    button = _literal(match.group("button") or "")
    return button.casefold() if button else None


def effect(answer: str, *, earlier_rip_of_title: bool) -> str:
    """What ``answer`` did to the rip it answered: :data:`CANCELLED`,
    :data:`REPLACED` or "".

    A Cancel started no rip. A Replace ripped into the folder an earlier rip of
    the same title made IN THIS RUN, when the record has one
    (``earlier_rip_of_title``); with none, the folder it replaced was there
    before the run, and the rip owes it as any rip does. Every other answer
    ("Rip to a new folder" makes a folder of its own) owes one too.
    """
    if answer == CANCEL_BUTTON:
        return CANCELLED
    if answer == REPLACE_BUTTON and earlier_rip_of_title:
        return REPLACED
    return ""


def by_design_line(where: str, name: str, done: str, into: int | None) -> str:
    """One step that owes no folder of its own, said as the design it is, or ""
    for a rip that owes one."""
    what = f"{where}: app rip of " + (
        repr(name) if name else "an album the record does not name"
    )
    if done == CANCELLED:
        return f"{what}: the overwrite prompt's Cancel started no rip, so no folder"
    if done == REPLACED:
        folder = f"L{into}" if into is not None else "an earlier step"
        return (
            f"{what}: the overwrite prompt's Replace ripped into {folder}'s "
            "folder, so no folder of its own"
        )
    return ""


def summary(cancelled: int, replaced: int) -> str:
    """The clause the count of rips made ends with ("" with neither answer)."""
    if not (cancelled or replaced):
        return ""
    return (
        f"; by design, {replaced} app rip(s) went into an earlier step's folder "
        f"(the overwrite prompt's Replace) and {cancelled} rip step(s) started "
        "no rip (its Cancel)"
    )
