"""Each TASKS.md row number names one row, and each row says its status first.

**One row per number (2026-11-04).** Merging parallel branches by cherry-pick
left R117, R119 and R120 twice: an open copy beside the done one, so the
open-task audit read three finished rows as still to do (and R119 had two done
copies). A row number is how laps, the CHANGELOG and commits cite a task; two
rows under one number make every such citation ambiguous.

**A status marker first (TASKS R373, the fork's round 46 lap 1 S40 and S41).**
The fork's `tools/items-delta.py` reads our R table, and only our R table, to
report our items in every lap (it reads `TASKS.md` alone,
`cyanrip@49cabfc8:tools/items-delta.py:144-146`, and in it the lines
`| R<n> | …`, `:30`), and so does our roadmap generator
(`scripts/roadmapgen/records.py`). On 2026-12-19, 33 rows opened with a note in
prose (15, which our generator counted *triaged but open*) or with their marker
inside bold (18); the fork's tool, reading only a marker at the head of the
cell, counted 34 such rows at our `f119141b`. Each was read by hand and opens
with the marker its text says; this holds every row to it.
"""

from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path
from typing import Final

_ROOT: Final[Path] = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / "scripts"))
from roadmapgen.records import read_task_rows, row_state  # noqa: E402

_TASKS = _ROOT / "TASKS.md"
#: Closed rows move here (2026-11-16, and the R table's on 2026-11-25, TASKS
#: R233); a number used there is used, so it is never handed out again.
_ARCHIVE = (
    Path(__file__).resolve().parents[1]
    / "docs"
    / "archive"
    / "tasks-closed-to-2026-11-16.md"
)
_ROW = re.compile(r"^\| (R\d+) \|", re.MULTILINE)


def test_every_r_row_number_appears_once() -> None:
    live = _ROW.findall(_TASKS.read_text(encoding="utf-8"))
    archived = _ROW.findall(_ARCHIVE.read_text(encoding="utf-8"))
    numbers = live + archived
    # Floors: both files hold rows, so this cannot pass by reading none.
    assert len(live) >= 50, len(live)
    assert len(numbers) >= 200, len(numbers)
    repeated = sorted(n for n, count in Counter(numbers).items() if count > 1)
    assert not repeated, (
        f"TASKS.md and its archive hold more than one row for {repeated}: keep "
        "the current one, delete the rest, and never reuse a retired number"
    )


#: A status marker, the four the file's own header defines: `[ ]` open, `[~]`
#: in part, `[x]` done and `[?]` blocked. Both readers (the fork's `MARK` and
#: our `records._MARKER`) read the same four; `[?]` is allowed because the
#: header defines it, though no row uses it today (`:31` and `:44` there).
_STATUS_FIRST: Final[re.Pattern[str]] = re.compile(r"\[( |~|x|\?)\] ")

#: One row of the R table as both readers read it: the fork's `THEIRS`
#: (`cyanrip@49cabfc8:tools/items-delta.py:30`) and our `records._ROW_LINE`.
_READ_ROW: Final[re.Pattern[str]] = re.compile(r"^\| (R\d{1,5}) \| (.*)$")

#: The heading of the one table in this file whose rows carry a status.
_R_TABLE: Final[str] = "## Every open numbered row (the R table)"


def _r_table_lines(text: str) -> list[str]:
    """Every table line of the R table's section, header and separator included."""
    lines = text.splitlines()
    start = next(i for i, line in enumerate(lines) if line.startswith(_R_TABLE))
    end = next(
        (i for i in range(start + 1, len(lines)) if lines[i].startswith("## ")),
        len(lines),
    )
    return [line for line in lines[start:end] if line.startswith("|")]


def test_every_r_row_opens_with_a_status_marker() -> None:
    text = _TASKS.read_text(encoding="utf-8")
    rows = [m for line in text.splitlines() if (m := _READ_ROW.match(line))]
    # Floor: 211 rows on 2026-12-19; a broken pattern must not pass by reading none.
    assert len(rows) >= 150, len(rows)
    unmarked = [m.group(1) for m in rows if not _STATUS_FIRST.match(m.group(2))]
    assert not unmarked, (
        f"TASKS.md row(s) {unmarked} do not open with `[ ]`, `[~]`, `[x]` or `[?]`, "
        "so the fork's items-delta.py and our roadmap generator cannot classify "
        "them (TASKS R373): put the marker the row's text says first, before any "
        "bold or dated note"
    )


def test_no_line_of_the_r_table_escapes_the_readers() -> None:
    """A row written so the readers' pattern misses it (`|R12|`, `| r12 |`) would
    have no status for either tool and pass the test above by being unseen."""
    lines = _r_table_lines(_TASKS.read_text(encoding="utf-8"))
    assert len(lines) >= 150, len(lines)
    header, separator, *body = lines
    assert header.startswith("| # |") and set(separator) <= set("|-"), lines[:2]
    unread = [line[:60] for line in body if not _READ_ROW.match(line)]
    assert not unread, f"R table line(s) neither reader reads: {unread}"


def test_our_generator_reads_no_row_as_status_in_prose() -> None:
    """The other reader's answer to the same question: with a marker first,
    `row_state` never falls back to *triaged*, the class for a row whose status
    is only in its words."""
    rows = read_task_rows(
        _TASKS.read_text(encoding="utf-8"), _ARCHIVE.read_text(encoding="utf-8")
    )
    assert len(rows.live) >= 150, len(rows.live)
    triaged = sorted(r for r in rows.live if row_state(r, rows) == "triaged")
    assert not triaged, triaged
