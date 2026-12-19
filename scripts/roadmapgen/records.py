"""The task list's rows, and the state of each, read one way for every reader.

**Why one reader.** Before TASKS R367 the only reader of a row's state was a
private function in ``tests/test_eac_parity_is_current.py`` (TASKS R364). The
roadmap block and the pending parity list need the same answer, and two readers
of one fact drift (``docs/testing.md`` §5.al, *do two surfaces answer this
question, and do they use the same key?*). So the reader moved here, and that
test reads through it.

**What a row's state is.** ``TASKS.md``'s R table opens each row with its status.
Most rows open with a checkbox: ``[x]`` done, ``[~]`` in part, ``[ ]`` open (and
``[?]`` blocked, which counts as open). Some open with a dated note in prose
instead (*Triaged 2026-11-16 …*, *Decided …*, *Built …*, *Audit …*), and a
checkbox may follow it. Those are **triaged but open**: their live state is in
words, which is why the roadmap counted them apart (its hand count of 2026-12-16
read 54 open, 12 in part, 19 triaged but open). A row whose first checkbox is
``[x]`` is done wherever that checkbox stands, as the R364 check always read it.
**From TASKS R373 (2026-12-19) every row opens with its marker**, each of the 15
triaged rows read by hand and given the one its text says, and
``tests/test_tasks_rows_are_unique.py`` holds every row to it; so *triaged* now
reads none, and stays as this reader's answer for a row that loses its marker,
which that test refuses. The fork's ``tools/items-delta.py`` reads our rows by
this same rule.

A row that is not in the table any more was moved to the archive of closed rows
(``TASKS.md``'s header), so a number the archive names is **archived**, which is
closed. A number named nowhere is **missing**: a typo must not pass for an
archived row (``CLAUDE.md``: *can it be satisfied by the wrong thing?*).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Final, Literal

#: Every state a row can be read as. ``archived`` and ``missing`` are for numbers
#: the live table does not hold.
RowState = Literal["done", "in part", "open", "triaged", "archived", "missing"]

#: The states that mean finished.
CLOSED: Final[frozenset[str]] = frozenset({"done", "archived"})

#: How each state reads to a person, in both generated blocks.
LABEL: Final[dict[RowState, str]] = {
    "done": "done",
    "archived": "done (archived)",
    "in part": "in part",
    "open": "open",
    "triaged": "triaged but open",
    "missing": "not found",
}

#: One line of the R table: ``| R123 | the row's text …``. Digits are bounded so
#: a reader converting one with ``int()`` can never meet CPython's 4300-digit
#: limit (``tests/test_never_raises_contract.py``).
_ROW_LINE: Final[re.Pattern[str]] = re.compile(r"^\| (R\d{1,5}) \| (.*)$", re.MULTILINE)

#: A row number named in running text.
ROW_ID: Final[re.Pattern[str]] = re.compile(r"\bR\d{1,5}\b")

#: A row number, or a range of them written ``R232 to R242``.
_ROW_OR_RANGE: Final[re.Pattern[str]] = re.compile(r"\bR(\d{1,5})(?: to R(\d{1,5}))?\b")

#: A status checkbox.
_MARKER: Final[re.Pattern[str]] = re.compile(r"\[( |~|x|\?)\]")

#: How far into a row its status is looked for. A checkbox deeper than this is
#: inside the row's history, not its status (the R364 check's window).
STATUS_WINDOW: Final[int] = 400

#: The widest ``R<a> to R<b>`` read as a range. Wider is more likely a sentence
#: that happens to join two numbers than a list written short.
_MAX_RANGE: Final[int] = 60


@dataclass(frozen=True)
class TaskRows:
    """The R table as read: each live row's text, and every number the archive names."""

    live: Mapping[str, str]
    archived: frozenset[str]

    def exists(self, row: str) -> bool:
        """Whether ``row`` is in the table or the archive."""
        return row in self.live or row in self.archived


def read_task_rows(tasks: str, archive: str) -> TaskRows:
    """Read ``TASKS.md``'s rows and the archive's numbers. Never raises.

    The first line for a number wins; two lines under one number are
    ``tests/test_tasks_rows_are_unique.py``'s to refuse, not this reader's.
    """
    live: dict[str, str] = {}
    for match in _ROW_LINE.finditer(tasks):
        live.setdefault(match.group(1), match.group(2))
    return TaskRows(live=live, archived=frozenset(ROW_ID.findall(archive)))


def row_state(row: str, rows: TaskRows) -> RowState:
    """The state of ``row``, read as the module docstring says. Never raises."""
    text = rows.live.get(row)
    if text is None:
        return "archived" if row in rows.archived else "missing"
    head = text[:STATUS_WINDOW]
    marker = _MARKER.search(head)
    if marker is not None and marker.group(1) == "x":
        return "done"
    # Anything before the first checkbox other than bold markers is a note in
    # prose, and the row's state is in its words.
    before = head if marker is None else head[: marker.start()]
    if marker is None or before.strip(" *"):
        return "triaged"
    return "in part" if marker.group(1) == "~" else "open"


def row_closed(row: str, rows: TaskRows) -> bool | None:
    """True when ``row`` is finished, False when not, None when it exists nowhere.

    The R364 check's question, answered from :func:`row_state` so both readers
    give one answer.
    """
    state = row_state(row, rows)
    if state == "missing":
        return None
    return state in CLOSED


def rows_named(text: str, rows: TaskRows) -> tuple[str, ...]:
    """The row numbers ``text`` names, in order, each once. Never raises.

    ``R314 to R316`` names R314, R315 and R316. The two ends count however they
    stand, as a number written out does; a number between them counts only if
    it exists, because a range is shorthand for the rows it spans, not a claim
    that each number was handed out.
    """
    found: dict[str, None] = {}
    for match in _ROW_OR_RANGE.finditer(text):
        first, last = match.group(1), match.group(2)
        found.setdefault(f"R{first}")
        if last is None:
            continue
        low, high = int(first), int(last)
        if 0 < high - low <= _MAX_RANGE:
            for number in range(low + 1, high):
                if rows.exists(f"R{number}"):
                    found.setdefault(f"R{number}")
        found.setdefault(f"R{last}")
    return tuple(found)


def section(text: str, heading: str) -> str:
    """The lines from the line starting ``heading`` to the next ``##``/``###`` heading.

    Empty when no line starts with ``heading``. Never raises.
    """
    lines = text.splitlines()
    start = next((i for i, line in enumerate(lines) if line.startswith(heading)), None)
    if start is None:
        return ""
    body = [lines[start]]
    for line in lines[start + 1 :]:
        if line.startswith(("## ", "### ")):
            break
        body.append(line)
    return "\n".join(body)


def table_cells(line: str) -> list[str]:
    """The cells of one Markdown table line, stripped; ``[]`` for a non-table line."""
    stripped = line.strip()
    if not stripped.startswith("|"):
        return []
    return [cell.strip() for cell in stripped.strip("|").split("|")]


def is_separator(cells: list[str]) -> bool:
    """Whether ``cells`` is a table's ``|---|---|`` line."""
    return bool(cells) and all(set(cell) <= set("-: ") for cell in cells)
