"""A lap of ours is laid out as the other side's are, from its header to its end.

**Why.** The owner, 2026-12-27: *"both sides to to align on lap/round testing,
formatting, language, etc. so make sure you work through that as well before closing
the round"* (TASKS R463). These were asked of every lap on both sides in words alone,
or were done two ways, and no check held either side to them:

* **who sent it**: the owner's own words beside the date, as the fork's laps have it;
* **what we got wrong**: a CORRECT statement for each, or that there is nothing. The
  headings *Corrections*, *Confirmations*, *Questions* and *Not asking* are no longer
  asked for: the lap language's own kinds say those things, wherever they stand;
* **Diagnostics**: eight lines, D1 to D8, at the end of every lap;
* **Round summary**: seven headings before them, in the lap that says ``GO``;
* **an owner for what a lap raises**: each FINDING and each ASK of the lap named,
  by its statement number, under *Pending* or *Open*, where it gets a party and a
  close. This one is the fork's rule, from its own checker
  (`cyanrip@f1866865:tools/items-delta.py`), and is ours now too.

It reads the lap alone, so `handshake.py --check` asks it of every lap for ever.
"""

from __future__ import annotations

import re
from typing import Final

from lap_standing import HEADING, ITEM_PARTS, PARTS, statements_of

#: The first lap of ours held to it. Sent laps are never edited (protocol §4a).
SECTIONS_FROM: Final[tuple[int, int]] = (48, 6)

#: Each Diagnostics line, D1 first (`docs/cyanrip-handshake.md` §7.7n).
DIAGNOSTICS: Final[tuple[str, ...]] = (
    "Instructions",
    "Defects",
    "Environment",
    "CI",
    "Sizes",
    "Time",
    "Versions",
    "Questions",
)

#: What each Round summary heading begins with, `## 1. Timeline` first (the same).
SUMMARY: Final[tuple[str, ...]] = (
    "Timeline",
    "Instructions",
    "Defects",
    "Measurements",
    "Environment",
    "What should become a general rule",
    "What we would do differently",
)

_HEADING: Final[re.Pattern[str]] = re.compile(r"^## (?P<title>\S.*)$")
_STATEMENT: Final[re.Pattern[str]] = re.compile(
    r"^S(?P<number>\d+) (?P<kind>[A-Z]+)(?: [a-z]+)?: ?(?P<text>.*)$"
)
_READY: Final[re.Pattern[str]] = re.compile(
    r"^HANDSHAKE-READY-TO-READ:[ \t]*(?P<value>.*)$", re.M
)
#: The owner, the day, and the words that sent it.
_SENT_BY: Final[re.Pattern[str]] = re.compile(
    r"yes — operator, \d{4}-\d{2}-\d{2}, \"[^\"\s][^\"]*\""
)
_NOTHING_WRONG: Final[re.Pattern[str]] = re.compile(r"\bnothing to correct\b", re.I)
_GO: Final[re.Pattern[str]] = re.compile(r"^HANDSHAKE-VERDICT:[ \t]*GO\b", re.M)
#: `S7`, or `S16 to S27`: a statement of this lap. `your S7` is one of the reader's.
_NAMED: Final[re.Pattern[str]] = re.compile(
    r"(?<!your )(?<![\w.])S(?P<first>\d+)(?: to S(?P<last>\d+))?\b"
)


def _sections(text: str) -> list[tuple[str, list[re.Match[str]]]]:
    """Every `## ` heading with the statements under it, in the lap's order."""
    found: list[tuple[str, list[re.Match[str]]]] = []
    for line in text.splitlines():
        heading = _HEADING.match(line)
        if heading is not None:
            found.append((heading.group("title").strip(), []))
        elif found and (statement := _STATEMENT.match(line)) is not None:
            found[-1][1].append(statement)
    return found


def sent_line(when: str, word: str | None) -> str | None:
    """The line that marks a lap as sent, or ``None`` where no words are given for it.

    A quotation mark inside the words becomes a single one, so the value still ends
    where it says it does, and it stays one line.
    """
    said = " ".join((word or "").split()).replace('"', "'")
    return (
        f'HANDSHAKE-READY-TO-READ: yes — operator, {when}, "{said}"' if said else None
    )


def section_problems(text: str, place: tuple[int, int], where: str) -> list[str]:
    """What is missing from the layout of a lap of ours, and what has no owner in it."""
    if place < SECTIONS_FROM:
        return []
    sections = _sections(text)
    problems = _diagnostics(sections, where)
    ready = _READY.search(text)
    value = ready.group("value") if ready else ""
    if value.startswith("yes") and _SENT_BY.match(value) is None:
        problems.append(
            f"{where}: HANDSHAKE-READY-TO-READ does not give the owner's words that sent "
            'it: yes — operator, <date>, "<words>" (TASKS R463)'
        )
    said = [s for _title, statements in sections for s in statements]
    if not any(
        s.group("kind") == "CORRECT" or _NOTHING_WRONG.search(s.group("text"))
        for s in said
    ):
        problems.append(
            f"{where}: it has no CORRECT statement and does not say there is nothing to "
            "correct, so a reader cannot tell which (TASKS R463)"
        )
    if _GO.search(text):
        problems += _summary(sections, where)
    return problems + _unplaced(text, sections, where)


def _diagnostics(
    sections: list[tuple[str, list[re.Match[str]]]], where: str
) -> list[str]:
    if not sections or sections[-1][0] != "Diagnostics":
        return [f"{where}: it does not end with '## Diagnostics' (TASKS R463)"]
    said = [s.group("text") for s in sections[-1][1] if s.group("kind") == "NOTE"]
    wanted = [f"D{n} {name}: " for n, name in enumerate(DIAGNOSTICS, start=1)]
    if len(said) == len(wanted) and all(map(str.startswith, said, wanted)):
        return []
    return [
        f"{where}: '## Diagnostics' is one NOTE each for "
        f"{', '.join(w.rstrip(': ') for w in wanted)}, in that order, with 'none' "
        "where nothing applies (TASKS R463)"
    ]


def _summary(sections: list[tuple[str, list[re.Match[str]]]], where: str) -> list[str]:
    titles = [title for title, _statements in sections]
    if "Round summary" not in titles:
        return [
            f"{where}: it says GO, so it is our last lap of the round, and has no "
            "'## Round summary' (TASKS R463)"
        ]
    at = titles.index("Round summary") + 1
    under = sections[at : at + len(SUMMARY)]
    missing = [
        f"'## {n}. {name}'"
        for n, name in enumerate(SUMMARY, start=1)
        if len(under) < n
        or not under[n - 1][0].startswith(f"{n}. {name}")
        or not under[n - 1][1]
    ]
    if not missing:
        return []
    return [
        f"{where}: after '## Round summary', in this order and with a statement under "
        f"each: {', '.join(missing)} (TASKS R463)"
    ]


def _unplaced(
    text: str, sections: list[tuple[str, list[re.Match[str]]]], where: str
) -> list[str]:
    """Each FINDING and ASK that no statement under Pending or Open names."""
    standing = {f"{HEADING}: {name}" for name, _why in PARTS}
    named: set[int] = set()
    for part in ITEM_PARTS:
        for line in statements_of(text, part):
            body = line.partition(": ")[2]
            for found in _NAMED.finditer(body):
                first = int(found.group("first"))
                last = int(found.group("last") or first)
                named |= set(range(first, last + 1))
    raised = [
        (int(s.group("number")), s.group("kind"))
        for title, statements in sections
        if title not in standing
        for s in statements
        if s.group("kind") in ("FINDING", "ASK")
    ]
    return [
        f"{where}: S{number} is {'an ASK' if kind == 'ASK' else 'a FINDING'}, and no "
        f"statement under '{HEADING}: Pending' or 'Open' says whom it is on and what "
        "closes it (TASKS R463)"
        for number, kind in raised
        if number not in named
    ]


def skeleton(first: int) -> str:
    """What we got wrong, and Diagnostics, as `--emit` writes them from ``first`` on."""
    lines = [
        f"S{first + 1 + n} NOTE: D{n + 1} {name}: TODO: what there is, or none.\n"
        for n, name in enumerate(DIAGNOSTICS)
    ]
    wrong = (
        "## What we got wrong\n\n"
        f"S{first} NOTE: TODO: a CORRECT statement for each thing an earlier lap of "
        "ours had wrong, or that there is nothing to correct.\n\n"
    )
    return wrong + "## Diagnostics\n\n" + "\n".join(lines)
