"""The parity record's tables: our Part H.7 and Part F3, and the fork's own table.

``docs/eac-parity.md`` is the single home of EAC parity. Two of its tables say
where each item stands:

* **Part H.7** (*where each item stands*): one line per item, naming the
  ``TASKS.md`` rows that are its home, and a cell saying open, built or done;
* **Part F3** (*every regard, EAC against us*): one line per regard, graded
  Better, Equal, Behind or Not possible, with a *Whose* cell that often names the
  row that would close the gap.

The fork keeps its own rows in its ``docs/eac-parity.md`` on ``platterpus-fork``
(Row, Regard, Where we stand, Tracked in), some naming our rows.

Every reader here is pure and never raises; a line it cannot read is returned
marked unreadable, so the scan reports it instead of dropping it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final

from roadmapgen.records import (
    ROW_ID,
    TaskRows,
    is_separator,
    row_closed,
    section,
    table_cells,
)

#: Words an H.7 cell uses (bold, any case) for an item that is not finished.
_NOT_FINISHED: Final[frozenset[str]] = frozenset(
    {"open", "deferred", "decided", "built", "planned"}
)

#: A bold word in an H.7 cell: the cell's status words.
_BOLD_WORD: Final[re.Pattern[str]] = re.compile(r"\*\*([A-Za-z]+)")

#: A grade's own history, ``(was Behind)``, which is not its grade now.
_WAS: Final[re.Pattern[str]] = re.compile(r"\(was [^)]*\)")

#: The grade that marks a gap. Capitalised on purpose: F3's grades are words with
#: a capital (row 25's *HTOA behind and out of scope by the owner* is a note on
#: a row graded at parity, not a grade).
_BEHIND: Final[re.Pattern[str]] = re.compile(r"\bBehind\b")

#: A *Whose* cell that gives the fork a share of the work.
_FORK_SHARE: Final[re.Pattern[str]] = re.compile(r"\b(?:[Tt]he fork|Both)\b")

#: A fork cell that says its item is finished: a bold status word, or the fork's
#: own plain *"is done"* (its row 10 on our R44, from its round 46 lap 11 S12), or
#: its own item closed in the row (*"US-76 closed"*, its row 5 on our R49, since
#: `cyanrip@24f3533d`; its round 47 lap 1 S3).
_FORK_CLOSED: Final[re.Pattern[str]] = re.compile(
    r"\*\*(?:[Dd]one|DONE|[Cc]losed|CLOSED)\b|(?<!not )\bis done\b"
    r"|\bUS-\d{1,4} closed\b"
)

#: The number of cells an F3 line has: #, Regard, EAC, Us, Grade, To reach, Whose.
_F3_CELLS: Final[int] = 7


@dataclass(frozen=True)
class H7Row:
    """One item of Part H.7: its name, the rows it cites, and its status cell."""

    item: str
    rows: tuple[str, ...]
    cell: str


@dataclass(frozen=True)
class F3Row:
    """One regard of Part F3. ``readable`` is False when the line lacks cells."""

    number: str
    regard: str
    grade: str
    whose: str
    rows: tuple[str, ...]
    readable: bool

    @property
    def behind(self) -> bool:
        """Graded Behind now: the word, outside the grade's own ``(was …)``."""
        return _BEHIND.search(_WAS.sub("", self.grade)) is not None

    @property
    def fork_share(self) -> bool:
        """Whether the *Whose* cell gives the fork a share."""
        return _FORK_SHARE.search(self.whose) is not None


@dataclass(frozen=True)
class ForkRow:
    """One row of the fork's parity table, as the scan needs it."""

    label: str
    regard: str
    rows: tuple[str, ...]
    says_closed: bool


def read_h7(text: str) -> list[H7Row]:
    """Each line of Part H.7's table, from ``### H.7`` to the next heading."""
    found: list[H7Row] = []
    for line in section(text, "### H.7").splitlines():
        cells = table_cells(line)
        if len(cells) < 3 or cells[0] in ("Item", "") or is_separator(cells):
            continue
        found.append(H7Row(cells[0], tuple(ROW_ID.findall(cells[1])), cells[2]))
    return found


def h7_problems(table: list[H7Row], rows: TaskRows) -> list[tuple[str, str]]:
    """``(item, what is wrong)`` for each H.7 cell that disagrees with the task list.

    The R364 rule: a cell may not call an item open when every row it names is
    closed, may not leave out every not-finished word while one of its rows is
    open, and may not cite a row that exists nowhere.
    """
    problems: list[tuple[str, str]] = []
    for line in table:
        if not line.rows:
            continue
        states = {row: row_closed(row, rows) for row in line.rows}
        nowhere = [row for row, state in states.items() if state is None]
        if nowhere:
            problems.append(
                (line.item, f"cites {nowhere}, in neither TASKS.md nor the archive")
            )
            continue
        words = {word.lower() for word in _BOLD_WORD.findall(line.cell)}
        if all(states.values()) and "open" in words:
            problems.append(
                (line.item, f"says open, but {list(line.rows)} are all closed")
            )
        if not all(states.values()) and not words & _NOT_FINISHED:
            still = [row for row, closed in states.items() if not closed]
            problems.append(
                (line.item, f"{still} still open, but the cell says it is finished")
            )
    return problems


def read_f3(text: str) -> list[F3Row]:
    """Each regard of Part F3's table, numbered lines only."""
    found: list[F3Row] = []
    for line in section(text, "### F3.").splitlines():
        cells = table_cells(line)
        if not cells or not cells[0].isdigit() or len(cells[0]) > 3:
            continue
        readable = len(cells) == _F3_CELLS
        padded = cells + [""] * (_F3_CELLS - len(cells))
        found.append(
            F3Row(
                number=cells[0],
                regard=padded[1],
                grade=padded[4],
                whose=padded[6],
                rows=tuple(dict.fromkeys(ROW_ID.findall(line))),
                readable=readable,
            )
        )
    return found


def read_fork_rows(text: str) -> list[ForkRow]:
    """The rows of the fork's table headed ``| Row | Regard | …``, in order."""
    lines = text.splitlines()
    start = next(
        (
            i
            for i, line in enumerate(lines)
            if table_cells(line)[:2] == ["Row", "Regard"]
        ),
        None,
    )
    if start is None:
        return []
    found: list[ForkRow] = []
    for line in lines[start + 1 :]:
        cells = table_cells(line)
        if not cells:
            break
        if is_separator(cells) or len(cells) < 2:
            continue
        found.append(
            ForkRow(
                label=cells[0],
                regard=cells[1],
                rows=tuple(dict.fromkeys(ROW_ID.findall(line))),
                says_closed=_FORK_CLOSED.search(line) is not None,
            )
        )
    return found
