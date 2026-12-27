"""What a lap of ours says of itself: its form, who sent it, who read it, who owns it.

**Why.** The owner, 2026-12-27: *"both sides to to align on lap/round testing,
formatting, language, etc. so make sure you work through that as well before closing
the round"* (TASKS R463). The layout is the shared format's, read by `lap_form.py`;
three more things are asked here, each of our own laps:

* **who sent it**: the owner's own words beside the date, as the fork's laps have it;
* **who read it**: the Diagnostics' D7 names the commit of the fork's checker that found
  nothing in the lap, which `peer_reader.py` runs before it is sent;
* **an owner for what it raises**: each FINDING and each ASK of the lap named, by its
  statement number, under *Pending* or *Open*, where it gets a party and a close.

It reads the lap alone, so `handshake.py --check` asks it of every lap for ever.
"""

from __future__ import annotations

import re
from typing import Final

from lap_form import FORM_FROM, form_problems, numbers_named, the_format
from lap_standing import HEADING, ITEM_PARTS, PARTS, statements_of

_READY: Final[re.Pattern[str]] = re.compile(
    r"^HANDSHAKE-READY-TO-READ:[ \t]*(?P<value>.*)$", re.M
)
#: The owner, the day, and the words that sent it.
_SENT_BY: Final[re.Pattern[str]] = re.compile(
    r"yes — operator, \d{4}-\d{2}-\d{2}, \"[^\"\s][^\"]*\""
)
_VERSIONS: Final[re.Pattern[str]] = re.compile(r"^S\d+ NOTE: D7 Versions: .*$", re.M)
_THEIR_CHECKER: Final[re.Pattern[str]] = re.compile(
    r"\bcyanrip@(?P<commit>[0-9a-f]{40})\b"
)
_RAISED: Final[re.Pattern[str]] = re.compile(
    r"^S(?P<number>\d+) (?P<kind>FINDING|ASK)\b"
)


def sent_line(when: str, word: str | None) -> str | None:
    """The line that marks a lap as sent, or ``None`` where no words are given for it.

    A quotation mark inside the words becomes a single one, so the value still ends
    where it says it does, and it stays one line.
    """
    said = " ".join((word or "").split()).replace('"', "'")
    return (
        f'HANDSHAKE-READY-TO-READ: yes — operator, {when}, "{said}"' if said else None
    )


def checker_named(text: str) -> str | None:
    """The commit of the fork's checker that a lap's D7 says read it."""
    versions = _VERSIONS.search(text)
    named = _THEIR_CHECKER.search(versions.group(0)) if versions else None
    return named.group("commit") if named else None


def section_problems(text: str, place: tuple[int, int], where: str) -> list[str]:
    """What is missing from the layout of a lap of ours, and what has no owner in it."""
    if place < FORM_FROM:
        return []
    problems = form_problems(text, the_format(), where)
    ready = _READY.search(text)
    value = ready.group("value") if ready else ""
    if value.startswith("yes") and _SENT_BY.match(value) is None:
        problems.append(
            f"{where}: HANDSHAKE-READY-TO-READ does not give the owner's words that sent "
            'it: yes — operator, <date>, "<words>" (TASKS R463)'
        )
    if checker_named(text) is None:
        problems.append(
            f"{where}: D7 does not name the commit of the fork's checker that read this "
            "lap, as cyanrip@ and all 40 digits (TASKS R463)"
        )
    return problems + _unplaced(text, where)


def _unplaced(text: str, where: str) -> list[str]:
    """Each FINDING and ASK that no statement under Pending or Open names."""
    standing = {line for name, _why in PARTS for line in statements_of(text, name)}
    said = [
        line.partition(": ")[2] for p in ITEM_PARTS for line in statements_of(text, p)
    ]
    named = numbers_named("\n".join(said))
    raised = [
        m
        for line in text.splitlines()
        if line not in standing and (m := _RAISED.match(line)) is not None
    ]
    return [
        f"{where}: S{m.group('number')} is "
        f"{'an ASK' if m.group('kind') == 'ASK' else 'a FINDING'}, and no statement "
        f"under '{HEADING}: Pending' or 'Open' says whom it is on and what closes it "
        "(TASKS R463)"
        for m in raised
        if int(m.group("number")) not in named
    ]
