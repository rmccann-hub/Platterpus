"""The gap list and `TASKS.md` agree, row for row, and neither can drift alone.

**Why this file exists.** The owner, 2026-12-05: *"if you have gaps, ui, ux, help
files, documentation, procedures, readme, anything, get this done and on a list to
keep updated."* The list is `docs/ux-design-principles.md` → *Gap backlog*: one row
per user-facing gap, each with an area, a status and the `TASKS.md` row that carries
the work. A list like that decays in two directions, and both have happened here
before: a gap gets fixed and its row still says *open* (the old six-row table said
"only #3 is untouched" for months after #3's parser half shipped), or a new UI task
is filed in `TASKS.md` and never reaches the list, so the list stops being the one
place to look. A sentence in the Definition of Done asks for the update; this test
is what notices when nobody made it.

**What it refuses**, each one a function below with a synthetic case that proves
the check can fail:

* a gap row without an area from the fixed set, a status from the fixed set, or a
  TASKS row number;
* a gap row whose TASKS row does not exist, or carries no status box;
* a gap row marked *fixed* whose TASKS row is not ``[x]``, and an unfixed gap row
  whose TASKS row is ``[x]`` (the two places disagree about whether it is done);
* an open TASKS row whose area cell (the third column of the R table) starts with
  UI, UX, Doc, Help, User Guide, README, procedure, accessibility or packaging, and
  that no gap row names: that is a user-facing gap the list does not know about;
* a TASKS row tagged ``(gap G<n>)`` whose gap row is missing or names another row.

**Floors.** Every count this reads has a floor (`_MIN_GAP_ROWS` and the rest), so the
test cannot pass by finding nothing: a renamed heading, a reflowed table or a moved
file reads as zero rows and fails, rather than as "no problems".

**Homes rejected for this check** (Critical rule #7, a new file is the last resort):
`tests/test_tasks_rows_are_unique.py` reads the same R table, but its one job is
that a number appears once, and folding a second, unrelated contract into it would
hide either failure behind the other; `tests/test_terms_both_projects_use.py` parses
a table in the same document, but it holds the glossary's words across the package,
a different population; `tests/test_accessibility_standards.py` holds code, not
documents. A file of its own, named for the one question it answers.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Final

REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[1]
GAP_DOC: Final[Path] = REPO_ROOT / "docs" / "ux-design-principles.md"
TASKS_FILE: Final[Path] = REPO_ROOT / "TASKS.md"
#: Closed rows moved out of `TASKS.md` on 2026-11-25 (R233). A gap row marked
#: *fixed* may name a row that has since moved here; an open one may not, because
#: an open row lives in the active file.
TASKS_ARCHIVE: Final[Path] = (
    REPO_ROOT / "docs" / "archive" / "tasks-closed-to-2026-11-16.md"
)

#: The heading the list lives under. Matched by its start, so the rest of the
#: heading can be reworded without breaking the test; renaming the start breaks it
#: on purpose, through the floor.
GAP_HEADING: Final[str] = "## Gap backlog"

#: The areas a gap row may name (the list's own legend says the same).
AREAS: Final[frozenset[str]] = frozenset(
    {
        "UI",
        "UX",
        "User Guide",
        "README",
        "docs",
        "procedure",
        "accessibility",
        "packaging",
    }
)

#: A gap row's status STARTS with one of these; the rest of the cell is free text
#: (the branch, the commit, what the owner is asked).
STATUSES: Final[tuple[str, ...]] = (
    "open",
    "in progress",
    "fixed",
    "needs the owner",
    "hardware-gated",
)

#: An R-table row's area cell that marks a user-facing gap. Case-insensitive, and
#: anchored at the start of the cell, so "UX, after 0.7.133" counts and "Wording
#: and its test" does not. `Docs?` takes the older rows' "Doc".
_TASK_AREA: Final[re.Pattern[str]] = re.compile(
    r"^(UI|UX|Docs?|Help|User Guide|README|procedure|accessibility|packaging)\b",
    re.IGNORECASE,
)
#: An R-table row: ``| R123 | …``.
_TASK_ROW: Final[re.Pattern[str]] = re.compile(r"^\| (R\d+) \|")
#: The first status box in a row: ``[ ]``, ``[x]``, ``[~]`` or ``[?]``.
_BOX: Final[re.Pattern[str]] = re.compile(r"\[( |x|~|\?)\]")
#: ``(gap G12)`` in a TASKS row: the row says which gap it carries.
_GAP_TAG: Final[re.Pattern[str]] = re.compile(r"\(gap (G\d+)\)")
_GAP_ID: Final[re.Pattern[str]] = re.compile(r"^G\d+$")
_TASK_ID: Final[re.Pattern[str]] = re.compile(r"^R\d+$")

#: Floors, so a parse that finds nothing fails instead of passing. Raise them as
#: the list grows; never lower one to make a run pass.
_MIN_GAP_ROWS: Final[int] = 30
_MIN_TASK_ROWS: Final[int] = 150
_MIN_TAGGED_TASK_ROWS: Final[int] = 25


@dataclass(frozen=True)
class GapRow:
    """One row of the gap list, as written."""

    gap_id: str
    area: str
    status: str
    tasks_row: str


@dataclass(frozen=True)
class TaskRow:
    """One row of the R table: its number, first status box and area cell.

    ``box`` is the character inside the first ``[ ]`` in the row (``" "``, ``"x"``,
    ``"~"`` or ``"?"``), or ``None`` when the row carries none. ``area`` is the
    third cell of a four-cell row (*Ours to*), or ``None`` for the older two-cell
    rows, which have no such column.
    """

    number: str
    box: str | None
    area: str | None
    gap_tags: tuple[str, ...]


def gap_section(text: str) -> str:
    """The text from the gap list's heading to the next ``## `` heading, or ``""``."""
    start = text.find(f"\n{GAP_HEADING}")
    if start < 0:
        return ""
    end = text.find("\n## ", start + 1)
    return text[start : end if end >= 0 else len(text)]


def parse_gap_rows(section: str) -> list[GapRow]:
    """Every ``| G<n> | …`` row of the gap table, its eight cells read in order.

    A row with the wrong number of cells is returned with empty fields rather than
    dropped, so the checks below report it instead of the parse hiding it.
    """
    rows: list[GapRow] = []
    for line in section.splitlines():
        if not line.startswith("| G"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) != 8:
            rows.append(GapRow(cells[0], "", "", ""))
            continue
        gap_id, area, _gap, _why, _where, _size, status, tasks_row = cells
        rows.append(GapRow(gap_id, area, status, tasks_row))
    return rows


def parse_task_rows(text: str) -> dict[str, TaskRow]:
    """Every R-table row in ``text``, keyed by its number."""
    rows: dict[str, TaskRow] = {}
    for line in text.splitlines():
        match = _TASK_ROW.match(line)
        if match is None:
            continue
        box_match = _BOX.search(line)
        cells = line.split("|")
        # ['', ' R1 ', what, ours, theirs, ''] for a four-cell row; the area is
        # third from the end, which stays right even when the text cell holds a
        # literal pipe.
        area = cells[-3].strip() if len(cells) >= 6 else None
        rows[match.group(1)] = TaskRow(
            number=match.group(1),
            box=box_match.group(1) if box_match else None,
            area=area,
            gap_tags=tuple(_GAP_TAG.findall(line)),
        )
    return rows


def _is_fixed(status: str) -> bool:
    return status.startswith("fixed")


def problems(
    gaps: list[GapRow],
    tasks: dict[str, TaskRow],
    archived: dict[str, TaskRow],
) -> list[str]:
    """Every disagreement between the gap list and the task files, as sentences."""
    found: list[str] = []
    seen: dict[str, GapRow] = {}
    for gap in gaps:
        where = f"gap row {gap.gap_id or '(no id)'}"
        if not _GAP_ID.match(gap.gap_id):
            found.append(
                f"{where}: the id is not G<number>, or the row is not eight cells"
            )
            continue
        if gap.gap_id in seen:
            found.append(f"{where}: the id is used twice")
        seen[gap.gap_id] = gap
        if gap.area not in AREAS:
            found.append(f"{where}: area {gap.area!r} is not one of {sorted(AREAS)}")
        if not gap.status.startswith(STATUSES):
            found.append(
                f"{where}: status {gap.status!r} does not start with one of {STATUSES}"
            )
        if not _TASK_ID.match(gap.tasks_row):
            found.append(
                f"{where}: TASKS cell {gap.tasks_row!r} is not one R row number"
            )
            continue
        row = tasks.get(gap.tasks_row)
        if row is None and _is_fixed(gap.status):
            row = archived.get(gap.tasks_row)
        if row is None:
            found.append(
                f"{where}: TASKS row {gap.tasks_row} does not exist in TASKS.md"
            )
            continue
        if row.box is None:
            found.append(
                f"{where}: TASKS row {gap.tasks_row} carries no [ ] / [x] status box"
            )
        elif _is_fixed(gap.status) and row.box != "x":
            found.append(
                f"{where}: says fixed, but TASKS row {gap.tasks_row} is [{row.box}]"
            )
        elif not _is_fixed(gap.status) and row.box == "x":
            found.append(
                f"{where}: says {gap.status!r}, but TASKS row {gap.tasks_row} is [x]"
            )
    named = {gap.tasks_row for gap in gaps}
    for row in tasks.values():
        tagged = row.area is not None and _TASK_AREA.match(row.area) is not None
        if tagged and row.box != "x" and row.number not in named:
            found.append(
                f"TASKS row {row.number} is an open {row.area!r} row and no gap row names it"
            )
        for tag in row.gap_tags:
            gap = seen.get(tag)
            if gap is None:
                found.append(
                    f"TASKS row {row.number} says (gap {tag}), and there is no {tag}"
                )
            elif gap.tasks_row != row.number:
                found.append(
                    f"TASKS row {row.number} says (gap {tag}), and {tag} names {gap.tasks_row}"
                )
    return found


def _tagged_count(tasks: dict[str, TaskRow]) -> int:
    return sum(
        1
        for row in tasks.values()
        if row.area is not None and _TASK_AREA.match(row.area)
    )


# --- the live files ---------------------------------------------------------------


def test_the_gap_list_and_tasks_agree() -> None:
    """The real list against the real TASKS.md, with floors on everything read."""
    gaps = parse_gap_rows(gap_section(GAP_DOC.read_text(encoding="utf-8")))
    tasks = parse_task_rows(TASKS_FILE.read_text(encoding="utf-8"))
    archived = parse_task_rows(TASKS_ARCHIVE.read_text(encoding="utf-8"))
    assert len(gaps) >= _MIN_GAP_ROWS, (
        f"read {len(gaps)} gap rows under {GAP_HEADING!r} in {GAP_DOC.name}; "
        f"the floor is {_MIN_GAP_ROWS}. The heading or the table moved, or rows were lost."
    )
    assert len(tasks) >= _MIN_TASK_ROWS, f"read only {len(tasks)} R rows from TASKS.md"
    assert _tagged_count(tasks) >= _MIN_TAGGED_TASK_ROWS, (
        "the area sweep found too few UI/UX/doc rows in TASKS.md: the column moved"
    )
    found = problems(gaps, tasks, archived)
    assert not found, "the gap list and TASKS.md disagree:\n" + "\n".join(found)


# --- each check can fail ----------------------------------------------------------

_TASKS_TEXT: Final[str] = "\n".join(
    (
        "| R1 | [ ] **Gap G1: a.** text | UI (gap G1) | ours |",
        "| R2 | [x] **Gap G2: b.** text | UX (gap G2) | ours |",
        "| R3 | a row with no box | Doc | ours |",
        "| R4 | [ ] **Not a gap.** text | Test | ours |",
        "| R5 | [~] a two-cell row |",
    )
)


def _section(*rows: str) -> str:
    header = "| ID | Area | Gap | Why | Where | Size | Status | TASKS |\n|---|---|---|---|---|---|---|---|"
    return f"\n{GAP_HEADING} — test\n\n{header}\n" + "\n".join(rows) + "\n\n## Next\n"


def _row(gap: str, area: str, status: str, tasks: str) -> str:
    return f"| {gap} | {area} | gap | why | `x.py:1` | S | {status} | {tasks} |"


def _check(*rows: str) -> list[str]:
    return problems(
        parse_gap_rows(gap_section(_section(*rows))), parse_task_rows(_TASKS_TEXT), {}
    )


_GOOD: Final[tuple[str, ...]] = (
    _row("G1", "UI", "open", "R1"),
    _row("G2", "UX", "fixed in commit abc1234", "R2"),
    _row("G3", "docs", "needs the owner", "R3"),
)


def test_a_consistent_list_has_no_problems_except_a_missing_box() -> None:
    # R3 has no box: that is the one complaint, which proves the box check reads.
    assert _check(*_GOOD) == [
        "gap row G3: TASKS row R3 carries no [ ] / [x] status box"
    ]


def test_a_row_without_a_status_fails() -> None:
    found = _check(_row("G1", "UI", "", "R1"), *_GOOD[1:])
    assert any("G1: status ''" in line for line in found)


def test_a_row_with_an_unknown_area_fails() -> None:
    found = _check(_row("G1", "Marketing", "open", "R1"), *_GOOD[1:])
    assert any("G1: area 'Marketing'" in line for line in found)


def test_a_row_without_a_tasks_row_fails() -> None:
    found = _check(_row("G1", "UI", "open", ""), *_GOOD[1:])
    assert any("G1: TASKS cell ''" in line for line in found)


def test_a_tasks_row_that_does_not_exist_fails() -> None:
    found = _check(_row("G1", "UI", "open", "R99"), *_GOOD[1:])
    assert any("TASKS row R99 does not exist" in line for line in found)


def test_an_open_gap_whose_tasks_row_is_done_fails() -> None:
    found = _check(_GOOD[0], _row("G2", "UX", "open", "R2"), _GOOD[2])
    assert any("G2: says 'open', but TASKS row R2 is [x]" in line for line in found)


def test_a_fixed_gap_whose_tasks_row_is_open_fails() -> None:
    found = _check(_row("G1", "UI", "fixed in commit abc1234", "R1"), *_GOOD[1:])
    assert any("G1: says fixed, but TASKS row R1 is [ ]" in line for line in found)


def test_an_open_ui_tasks_row_missing_from_the_list_fails() -> None:
    # Drop G3: R3 is an open "Doc" row, and nothing names it any more.
    found = _check(*_GOOD[:2])
    assert "TASKS row R3 is an open 'Doc' row and no gap row names it" in found
    # R4's area is "Test" and R5 has no area column: neither is swept.
    assert not any("R4" in line or "R5" in line for line in found)


def test_a_tasks_tag_naming_a_missing_gap_fails() -> None:
    found = _check(_row("G3", "docs", "needs the owner", "R3"))
    assert "TASKS row R1 says (gap G1), and there is no G1" in found


def test_a_tasks_tag_naming_the_wrong_gap_fails() -> None:
    found = _check(_row("G1", "UI", "open", "R4"), *_GOOD[1:])
    assert "TASKS row R1 says (gap G1), and G1 names R4" in found


def test_a_fixed_gap_may_name_an_archived_row() -> None:
    archived = parse_task_rows("| R7 | [x] **Done.** text | UX | ours |")
    gaps = parse_gap_rows(
        gap_section(_section(_row("G7", "UX", "fixed in commit abc", "R7")))
    )
    assert problems(gaps, {}, archived) == []
    # An OPEN gap may not: an open row lives in the active file.
    gaps = parse_gap_rows(gap_section(_section(_row("G7", "UX", "open", "R7"))))
    assert problems(gaps, {}, archived) == [
        "gap row G7: TASKS row R7 does not exist in TASKS.md"
    ]


def test_a_moved_heading_reads_as_no_rows() -> None:
    # The floor in the live test is what turns this into a failure.
    assert (
        parse_gap_rows(
            gap_section("## Something else\n" + _row("G1", "UI", "open", "R1"))
        )
        == []
    )
