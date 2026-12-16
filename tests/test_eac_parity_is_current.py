"""Hold the EAC parity record's status table to the task list, every commit.

**Why this exists (TASKS R364, the owner, 2026-12-16):** *"make sure parity data
on both sides is updated as a rule on new releases"*. `docs/eac-parity.md` is the
single home of EAC parity, and its Part H.7 table says where each parity item
stands, row by row, each naming the `TASKS.md` row that is its home. The table
is prose written by hand, so it goes stale the moment a row closes or reopens and
nobody re-reads it. Two checks keep it honest:

* **here**, on every commit: a table cell may not call an item *open* when every
  row it names is closed, and may not leave out every open-like word when one of
  its rows is still open;
* **at each release**, `tests/test_no_stale_version_claims.py` refuses the version
  bump until the file's *Checked for release* line names the new version, so
  somebody has read the record for that release.

**What counts as closed.** A `TASKS.md` row is closed only when its first status
marker is `[x]`. A row that is no longer in the table is closed only if the
archive of closed rows names it; a row cited in the table that exists nowhere
fails, so a typo cannot pass for an archived row (`CLAUDE.md`: *can it be
satisfied by the wrong thing?*). Rows whose status lives in prose (*Triaged*,
*Decided*, *Kept deferred*) count as not closed, which is the safe side: the
check that can fire on them is "a cell with an open row says nothing open", and
those cells say *Open*, *Deferred*, *Decided* or *Built*.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Final

_ROOT: Final[Path] = Path(__file__).resolve().parents[1]
_PARITY: Final[Path] = _ROOT / "docs" / "eac-parity.md"
_TASKS: Final[Path] = _ROOT / "TASKS.md"
_ARCHIVE: Final[Path] = _ROOT / "docs" / "archive"

#: Words a cell uses for an item that is not finished (bold, any case).
_NOT_FINISHED: Final[frozenset[str]] = frozenset(
    {"open", "deferred", "decided", "built", "planned"}
)

#: The fewest rows the table must yield, so the check cannot pass on nothing.
_FLOOR: Final[int] = 15


def _row_closed(row: str, tasks: str, archive: str) -> bool | None:
    """True when ``row`` is closed, False when open, None when it exists nowhere."""
    found = re.search(rf"^\| {row} \| (.*)$", tasks, re.MULTILINE)
    if found is None:
        # Archived rows were closed when they were moved (`TASKS.md`'s header).
        return True if re.search(rf"\b{row}\b", archive) else None
    marker = re.search(r"\[( |~|x)\]", found.group(1)[:400])
    return marker is not None and marker.group(1) == "x"


def _h7_rows(text: str) -> list[tuple[str, list[str], str]]:
    """``(item, cited rows, cell)`` for each line of Part H.7's table."""
    start = text.index("### H.7")
    end = text.index("### H.8", start)
    rows: list[tuple[str, list[str], str]] = []
    for line in text[start:end].splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 3 or cells[0] in ("Item", "") or set(cells[0]) <= {"-"}:
            continue
        rows.append((cells[0], re.findall(r"\bR\d+\b", cells[1]), cells[2]))
    return rows


def _problems(
    table: list[tuple[str, list[str], str]], tasks: str, archive: str
) -> list[str]:
    """Each H.7 cell that disagrees with the task list, in words."""
    problems: list[str] = []
    for item, rows, cell in table:
        if not rows:
            continue
        states = {row: _row_closed(row, tasks, archive) for row in rows}
        nowhere = [row for row, state in states.items() if state is None]
        if nowhere:
            problems.append(
                f"{item}: cites {nowhere}, in neither TASKS.md nor the archive"
            )
            continue
        words = {w.lower() for w in re.findall(r"\*\*([A-Za-z]+)", cell)}
        if all(states.values()) and "open" in words:
            problems.append(f"{item}: says open, but {rows} are all closed")
        if not all(states.values()) and not words & _NOT_FINISHED:
            still = [row for row, closed in states.items() if not closed]
            problems.append(
                f"{item}: {still} still open, but the cell says it is finished"
            )
    return problems


def test_part_h7_agrees_with_the_task_list() -> None:
    text = _PARITY.read_text(encoding="utf-8")
    tasks = _TASKS.read_text(encoding="utf-8")
    archive = "\n".join(
        p.read_text(encoding="utf-8") for p in sorted(_ARCHIVE.glob("tasks-*.md"))
    )
    table = _h7_rows(text)
    cited = [r for _item, rows, _cell in table for r in rows]
    assert len(cited) >= _FLOOR, f"floor: H.7 named only {len(cited)} task rows"
    problems = _problems(table, tasks, archive)
    assert not problems, (
        "docs/eac-parity.md Part H.7 has fallen behind TASKS.md (TASKS R364); "
        "bring each cell up to date:\n  " + "\n  ".join(problems)
    )


def test_the_check_fires_on_a_stale_cell() -> None:
    """The check above can fail, both ways, on a table built to be stale."""
    tasks = "| R900 | [x] closed\n| R901 | [ ] open\n"
    assert _row_closed("R900", tasks, "") is True
    assert _row_closed("R901", tasks, "") is False
    assert _row_closed("R902", tasks, "") is None
    assert _row_closed("R902", tasks, "an archived R902 row") is True
    table = _h7_rows(
        "### H.7\n| Item | Row | Where it stands |\n|---|---|---|\n"
        "| Closed but open | R900 | **Open** |\n| Open but done | R901 | **Done** |\n"
        "### H.8\n"
    )
    assert [(i, r) for i, r, _c in table] == [
        ("Closed but open", ["R900"]),
        ("Open but done", ["R901"]),
    ]
    found = _problems(table, tasks, "")
    assert len(found) == 2, found
    assert "says open" in found[0] and "still open" in found[1], found
    assert _problems([("Typo", ["R902"], "**Done**")], tasks, "") == [
        "Typo: cites ['R902'], in neither TASKS.md nor the archive"
    ]
