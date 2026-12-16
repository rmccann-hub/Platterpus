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
marker is `[x]` (read by `scripts/roadmapgen/records.py`, the one reader since
TASKS R367). A row that is no longer in the table is closed only if the
archive of closed rows names it; a row cited in the table that exists nowhere
fails, so a typo cannot pass for an archived row (`CLAUDE.md`: *can it be
satisfied by the wrong thing?*). Rows whose status lives in prose (*Triaged*,
*Decided*, *Kept deferred*) count as not closed, which is the safe side: the
check that can fire on them is "a cell with an open row says nothing open", and
those cells say *Open*, *Deferred*, *Decided* or *Built*.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Final

_ROOT: Final[Path] = Path(__file__).resolve().parents[1]
_PARITY: Final[Path] = _ROOT / "docs" / "eac-parity.md"
_TASKS: Final[Path] = _ROOT / "TASKS.md"
_ARCHIVE: Final[Path] = _ROOT / "docs" / "archive"

# The one reader of a row's state and of Part H.7 (TASKS R367 moved it to
# `scripts/roadmapgen/` so the roadmap block and the pending parity list read
# rows exactly as this check does; `docs/testing.md` §5.al).
sys.path.insert(0, str(_ROOT / "scripts"))
from roadmapgen.parity_tables import H7Row, h7_problems, read_h7  # noqa: E402
from roadmapgen.records import read_task_rows, row_closed  # noqa: E402

#: The fewest rows the table must yield, so the check cannot pass on nothing.
_FLOOR: Final[int] = 15


def _problems(table: list[H7Row], tasks: str, archive: str) -> list[str]:
    """Each H.7 cell that disagrees with the task list, in words."""
    rows = read_task_rows(tasks, archive)
    return [f"{item}: {problem}" for item, problem in h7_problems(table, rows)]


def test_part_h7_agrees_with_the_task_list() -> None:
    text = _PARITY.read_text(encoding="utf-8")
    tasks = _TASKS.read_text(encoding="utf-8")
    archive = "\n".join(
        p.read_text(encoding="utf-8") for p in sorted(_ARCHIVE.glob("tasks-*.md"))
    )
    table = read_h7(text)
    cited = [r for line in table for r in line.rows]
    assert len(cited) >= _FLOOR, f"floor: H.7 named only {len(cited)} task rows"
    problems = _problems(table, tasks, archive)
    assert not problems, (
        "docs/eac-parity.md Part H.7 has fallen behind TASKS.md (TASKS R364); "
        "bring each cell up to date:\n  " + "\n  ".join(problems)
    )


def test_the_check_fires_on_a_stale_cell() -> None:
    """The check above can fail, both ways, on a table built to be stale."""
    tasks = "| R900 | [x] closed\n| R901 | [ ] open\n"
    rows = read_task_rows(tasks, "")
    assert row_closed("R900", rows) is True
    assert row_closed("R901", rows) is False
    assert row_closed("R902", rows) is None
    assert row_closed("R902", read_task_rows(tasks, "an archived R902 row")) is True
    table = read_h7(
        "### H.7\n| Item | Row | Where it stands |\n|---|---|---|\n"
        "| Closed but open | R900 | **Open** |\n| Open but done | R901 | **Done** |\n"
        "### H.8\n"
    )
    assert [(line.item, list(line.rows)) for line in table] == [
        ("Closed but open", ["R900"]),
        ("Open but done", ["R901"]),
    ]
    found = _problems(table, tasks, "")
    assert len(found) == 2, found
    assert "says open" in found[0] and "still open" in found[1], found
    assert _problems([H7Row("Typo", ("R902",), "**Done**")], tasks, "") == [
        "Typo: cites ['R902'], in neither TASKS.md nor the archive"
    ]


def test_h7_ends_at_the_next_heading() -> None:
    """The table is read up to the next heading, so the generated pending list
    under *H.7a*, which names rows too, is never read as H.7's own cells."""
    table = read_h7(
        "### H.7\n| Item | Row | Where it stands |\n|---|---|---|\n"
        "| Real | R900 | **Open** |\n### H.7a Pending\n| Not H.7 | R901 | x |\n"
    )
    assert [line.item for line in table] == ["Real"]
