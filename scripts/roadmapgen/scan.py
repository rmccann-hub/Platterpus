"""The pending parity items: a gap one record names and another does not.

The owner chose (2026-12-16) *"Our records only, every commit"*: *"a check
compares the parity record, the task list, the roadmap and the fork's parity
file; any gap named in one but missing from another (or a closed row still
called open) goes to the pending list, and CI fails until it is triaged."*

An item is pending when (each kind's key prefix in brackets):

* **[f3-unhomed]** a Part F3 regard graded Behind names no ``TASKS.md`` row;
  **[f3-missing]** it names one that exists nowhere; **[f3-closed]** every row it
  names is closed, so the gap it still grades has no open home;
* **[h7]** a Part H.7 cell disagrees with the task list (the R364 rule);
* **[uncited]** an open row that calls itself parity is cited by neither H.7 nor
  F3;
* **[unstepped]** an open row H.7 or F3 cites is in no step of the roadmap;
* **[roadmap-missing]** the roadmap names a row that exists nowhere;
* from the fork's parity file, as last read: **[fork-closed]** a fork row names
  one of our rows that is closed while the fork's row does not say so;
  **[fork-missing]** it names a row that exists nowhere; **[fork-absent]** an F3
  regard graded Behind gives the fork a share and the fork's file has no row for
  it; **[fork-unknown]** a fork row's number is not a regard of our F3.

Each item says what was found, where, and which record would settle it. Nothing
here edits a record: the list is for triage, never a fix.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final

from roadmapgen.parity_tables import F3Row, ForkRow, H7Row, h7_problems
from roadmapgen.records import CLOSED, LABEL, TaskRows, row_state
from roadmapgen.steps import Step

#: How a row says it is a parity row: a parity kind in a triage note
#: (``(OPEN-OURS, parity)``), a gap introduced as parity (``(parity: EAC, …``),
#: or a Part F regard named by number. Each shape is a phrase rows use today
#: (2026-12-16). A mention of the parity *file*, or R319's list of kinds
#: (``(parity, win, bug, …``), is not one.
_CALLS_ITSELF_PARITY: Final[re.Pattern[str]] = re.compile(
    r"\(parity[:)]|, parity\)|\bparity gap\b|\b[Pp]arity with EAC\b"
    r"|\bengine parity\b|\bPart F row \d{1,3}\b"
)


@dataclass(frozen=True)
class Pending:
    """One pending item: a stable key, what was found, where, and what settles it."""

    key: str
    found: str
    where: str
    settle: str


@dataclass(frozen=True)
class ForkRead:
    """The fork's parity file as last read: which commit, when, and its rows."""

    ref: str
    commit: str
    committed: str
    read_on: str
    rows: tuple[ForkRow, ...]


@dataclass(frozen=True)
class Scan:
    """The pending items, and how much of each record the scan read."""

    items: tuple[Pending, ...]
    f3_rows: int
    h7_rows: int
    task_rows: int
    task_not_done: int
    fork_rows: int


def _f3_items(f3: list[F3Row], rows: TaskRows) -> list[Pending]:
    items: list[Pending] = []
    for regard in f3:
        where = f"docs/eac-parity.md Part F3, row {regard.number} ({regard.regard})"
        if not regard.readable:
            items.append(
                Pending(
                    f"f3-unreadable:{regard.number}",
                    "the row does not have the table's seven cells, so its grade cannot be read",
                    where,
                    "the row rewritten with seven cells",
                )
            )
            continue
        if not regard.behind:
            continue
        if not regard.rows:
            items.append(
                Pending(
                    f"f3-unhomed:{regard.number}",
                    "graded Behind, and it names no TASKS.md row",
                    where,
                    "a row that takes the gap, named in the regard's Whose cell, or a new grade",
                )
            )
            continue
        states = {row: row_state(row, rows) for row in regard.rows}
        for row in (r for r, state in states.items() if state == "missing"):
            items.append(
                Pending(
                    f"f3-missing:{regard.number}:{row}",
                    f"graded Behind, and it names {row}, which is in neither TASKS.md nor the archive",
                    where,
                    "the right row number in the regard",
                )
            )
        if all(state in CLOSED for state in states.values()):
            items.append(
                Pending(
                    f"f3-closed:{regard.number}",
                    f"graded Behind, and every row it names ({', '.join(states)}) is closed, so the gap has no open home",
                    where,
                    "the open row that now holds the gap, named in the regard, or a new grade",
                )
            )
    return items


def _row_items(
    rows: TaskRows, h7: list[H7Row], f3: list[F3Row], steps: list[Step]
) -> list[Pending]:
    """The kinds that read rows across the records: uncited, unstepped, roadmap-missing."""
    items: list[Pending] = []
    cited: dict[str, list[str]] = {}
    for line in h7:
        for row in line.rows:
            cited.setdefault(row, []).append(f"Part H.7 ({line.item})")
    for regard in f3:
        for row in regard.rows:
            cited.setdefault(row, []).append(f"Part F3 row {regard.number}")
    for row, text in rows.live.items():
        phrase = _CALLS_ITSELF_PARITY.search(text)
        if phrase is None or row in cited or row_state(row, rows) in CLOSED:
            continue
        items.append(
            Pending(
                f"uncited:{row}",
                f"an open row that calls itself parity ({phrase.group(0)!r}), cited by neither Part H.7 nor Part F3",
                f"TASKS.md {row}",
                "the row cited in H.7 or F3, or its wording changed if it is not a parity gap",
            )
        )
    stepped = {row for step in steps for row in step.rows}
    for row, places in cited.items():
        state = row_state(row, rows)
        if state in CLOSED or state == "missing" or row in stepped:
            continue
        items.append(
            Pending(
                f"unstepped:{row}",
                f"an open parity row ({LABEL[state]}) in no step of the roadmap",
                f"TASKS.md {row}, cited by {'; '.join(places)}",
                "the row placed in a step of TASKS.md's roadmap section, or closed",
            )
        )
    for step in steps:
        for row in step.rows:
            if row_state(row, rows) == "missing":
                items.append(
                    Pending(
                        f"roadmap-missing:{row}",
                        f"the roadmap names {row}, which is in neither TASKS.md nor the archive",
                        f"TASKS.md roadmap, step {step.title}",
                        "the right row number in the roadmap's prose",
                    )
                )
    return items


def _fork_items(fork: ForkRead, f3: list[F3Row], rows: TaskRows) -> list[Pending]:
    items: list[Pending] = []
    at = f"the fork's docs/eac-parity.md at {fork.commit[:8]}"
    for line in fork.rows:
        where = f"{at}, row {line.label} ({line.regard})"
        for row in line.rows:
            state = row_state(row, rows)
            if state == "missing":
                items.append(
                    Pending(
                        f"fork-missing:{line.label}:{row}",
                        f"names our {row}, which is in neither TASKS.md nor the archive",
                        where,
                        "the right row number in the fork's file (sent in a lap), or our row restored",
                    )
                )
            elif state in CLOSED and not line.says_closed:
                items.append(
                    Pending(
                        f"fork-closed:{line.label}:{row}",
                        f"names our {row}, which is closed, and does not say it is done",
                        where,
                        "the fork's row brought up to date (asked in a lap), or our row reopened",
                    )
                )
    numbers = {regard.number for regard in f3}
    theirs = {line.label for line in fork.rows}
    for regard in f3:
        if regard.behind and regard.fork_share and regard.number not in theirs:
            items.append(
                Pending(
                    f"fork-absent:{regard.number}",
                    "graded Behind with a share for the fork, and the fork's file has no row for it",
                    f"docs/eac-parity.md Part F3, row {regard.number} ({regard.regard}); {at}",
                    "a row in the fork's file (asked in a lap), or the Whose cell corrected",
                )
            )
    for line in fork.rows:
        if line.label.isdigit() and line.label not in numbers:
            items.append(
                Pending(
                    f"fork-unknown:{line.label}",
                    "a fork row numbered as a regard our Part F3 does not have",
                    f"{at}, row {line.label} ({line.regard})",
                    "the fork's row renumbered (asked in a lap), or the regard added to F3",
                )
            )
    return items


def scan(
    rows: TaskRows,
    h7: list[H7Row],
    f3: list[F3Row],
    steps: list[Step],
    fork: ForkRead | None,
) -> Scan:
    """Every pending item, in a fixed order, each key once. Never raises."""
    items = _f3_items(f3, rows)
    items += [
        Pending(
            f"h7:{item}",
            problem,
            f"docs/eac-parity.md Part H.7, {item}",
            "the H.7 cell brought up to date with TASKS.md, or the row's status corrected",
        )
        for item, problem in h7_problems(h7, rows)
    ]
    items += _row_items(rows, h7, f3, steps)
    if fork is not None:
        items += _fork_items(fork, f3, rows)
    unique = tuple({item.key: item for item in items}.values())
    not_done = sum(1 for row in rows.live if row_state(row, rows) not in CLOSED)
    return Scan(
        items=unique,
        f3_rows=len(f3),
        h7_rows=len(h7),
        task_rows=len(rows.live),
        task_not_done=not_done,
        fork_rows=0 if fork is None else len(fork.rows),
    )
