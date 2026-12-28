"""The roadmap block and the pending parity list are generated, current, and read.

**Why this exists (TASKS R367, the owner, 2026-12-16):** *"can you mke it so
that any update to the base file automatically updates any roadmaps and such?
and looks for any new or missing parity items and add them to a pending
list?"*, and then *"Our records only, every commit"*: a gap one record names and
another does not *"goes to the pending list, and CI fails until it is
triaged"*. ``scripts/emit_roadmap.py`` writes both blocks; the pre-commit hook
runs it; this file is CI's half:

* **current**: ``--check`` passes, so a commit made without the hook fails here;
* **read**: floors on every record the scan reads, because a scan that read
  nothing finds nothing (``CLAUDE.md``: *can this check be satisfied by finding
  nothing?*);
* **empty**: the pending list must be empty. On 2026-12-16, the day the scan
  began, it was not; those items wait for triage in :data:`_AWAITING_TRIAGE`,
  the emptiness test is ``xfail(strict=True)`` until they are all settled, and
  any item NOT in that list fails now;
* **each kind fires, and nothing else does**, on records built to disagree;
* **never raises**, on any text, by ``hypothesis``;
* **the hook stages the blocks** with a commit, and leaves unstaged edits alone.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

_ROOT: Final[Path] = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_ROOT / "scripts"))
import emit_roadmap  # noqa: E402
from roadmapgen.parity_tables import (  # noqa: E402
    ForkRow,
    h7_problems,
    read_f3,
    read_fork_rows,
    read_h7,
)
from roadmapgen.records import read_task_rows, rows_named  # noqa: E402
from roadmapgen.render import (  # noqa: E402
    PENDING_BEGIN,
    PENDING_END,
    ROADMAP_BEGIN,
    ROADMAP_END,
    committed,
    render_pending,
    roadmap_digest,
    stored_counted,
    stored_fork,
    stored_json,
)
from roadmapgen.scan import ForkRead, scan  # noqa: E402
from roadmapgen.steps import STEPS, Step, read_steps, roadmap_section  # noqa: E402

#: Floors, measured 2026-12-16 (34 regards in F3, 18 items in H.7, 188 rows in
#: the R table with 85 not done, 8 rows in the fork's file), set under today's
#: counts. The R table's floors sit under its open rows: a sweep that moves the
#: closed rows to the archive is ordinary work and must not trip them, and nor
#: must closing a row. The not-done floor was 70 until 2026-12-19, when the open
#: rows had come down to exactly 70 and closing R240 and R366 (TASKS R395) took
#: them to 68 with the scan reading every row; it is now 50, well under them,
#: and still far above the zero a broken scan reads.
_MIN_F3: Final[int] = 30
_MIN_H7: Final[int] = 15
_MIN_NOT_DONE: Final[int] = 50
_MIN_FORK: Final[int] = 5

#: What the scan found on 2026-12-16, the day it began, each waiting for the
#: owner's triage (the owner's rule of 2026-12-16): ``{key: why it is pending}``.
#: Never add to this; settle an item in the record it names and remove its entry.
_AWAITING_TRIAGE: Final[dict[str, str]] = {
    # Settled: the owner's triage of 2026-12-16 ("Accept all six (Recommended)")
    # settled the first five, and the fork's row 10 says R44 is done since its
    # round 46 lap 11 S12, read at 794f06fe.
}


def _real(today: str = "2099-01-01") -> emit_roadmap.Built:
    """Both documents regenerated from the committed records, on a day far away."""
    return emit_roadmap.build(
        emit_roadmap.TASKS_PATH.read_text(encoding="utf-8"),
        emit_roadmap.PARITY_PATH.read_text(encoding="utf-8"),
        emit_roadmap.read_archive(),
        today,
    )


def test_both_blocks_are_current(capsys: pytest.CaptureFixture[str]) -> None:
    """CI's ``--check``: a commit made without the hook fails here."""
    assert emit_roadmap.main(["--check"]) == 0, capsys.readouterr().err


def test_the_scan_reads_every_record() -> None:
    built = _real()
    assert not built.problems, built.problems
    result = built.scan
    assert result.f3_rows >= _MIN_F3, result
    assert result.h7_rows >= _MIN_H7, result
    assert result.task_not_done >= _MIN_NOT_DONE, result
    assert result.task_rows >= result.task_not_done, result
    # The fork part is the stored read: CI has no clone, and the read survives.
    assert result.fork_rows >= _MIN_FORK, "the pending block lost the fork's read"


def test_every_roadmap_step_is_found_with_its_rows() -> None:
    tasks = emit_roadmap.TASKS_PATH.read_text(encoding="utf-8")
    rows = read_task_rows(tasks, emit_roadmap.read_archive())
    steps, problems = read_steps(
        roadmap_section(tasks, ROADMAP_BEGIN, ROADMAP_END), rows
    )
    assert not problems, problems
    assert [s.key for s in steps] == [spec.key for spec in STEPS]
    sizes = {s.key: len(s.rows) for s in steps}
    assert sizes["round49-ours"] >= 8 and sizes["round49-owner"] >= 5, sizes
    assert sizes["after-0.9.0"] >= 15 and sizes["round49-fork"] >= 1, sizes


def test_no_parity_item_is_pending() -> None:
    """The owner's rule of 2026-12-16. An expected failure until 2026-12-23, when
    the last of the day-one items was settled (TASKS R367)."""
    items = _real().scan.items
    assert not items, "\n".join(f"{i.key}: {i.found} ({i.where})" for i in items)


def test_no_pending_item_beyond_those_awaiting_triage() -> None:
    """A NEW item fails now, even while the day-one items wait for triage."""
    new = [i for i in _real().scan.items if i.key not in _AWAITING_TRIAGE]
    assert not new, (
        "new pending parity items, settle each in its record:\n"
        + "\n".join(
            f"  {i.key}: {i.found}. Where: {i.where}. Settled by: {i.settle}."
            for i in new
        )
    )


def test_each_item_awaiting_triage_is_still_pending() -> None:
    """The waiting list only shrinks: a settled item's entry must go."""
    keys = {i.key for i in _real().scan.items}
    gone = sorted(set(_AWAITING_TRIAGE) - keys)
    assert not gone, f"settled, so take these entries out of _AWAITING_TRIAGE: {gone}"


def test_every_open_row_is_in_a_step() -> None:
    """The roadmap says how the project finishes, so an open row in no step is work
    nobody planned: 38 of 69 were, found by the review of 2026-12-23. Place a new
    row in the step that takes it, in the same commit."""
    tasks = emit_roadmap.TASKS_PATH.read_text(encoding="utf-8")
    rows = read_task_rows(tasks, emit_roadmap.read_archive())
    steps, _ = read_steps(roadmap_section(tasks, ROADMAP_BEGIN, ROADMAP_END), rows)
    placed = {row for step in steps for row in step.rows}
    open_rows = re.findall(r"^\| (R\d+) \| \[[ ~?]\] ", tasks, re.MULTILINE)
    assert len(open_rows) >= _MIN_NOT_DONE, "the R table was not read"
    assert not [row for row in open_rows if row not in placed]


def test_the_json_is_the_data_the_block_shows() -> None:
    tasks = emit_roadmap.TASKS_PATH.read_text(encoding="utf-8")
    rows = read_task_rows(tasks, emit_roadmap.read_archive())
    steps, _ = read_steps(roadmap_section(tasks, ROADMAP_BEGIN, ROADMAP_END), rows)
    data = stored_json(committed(tasks, ROADMAP_BEGIN, ROADMAP_END))
    assert isinstance(data, dict), "the roadmap block's JSON does not parse"
    assert data["digest"] == roadmap_digest(rows, steps)
    assert [s["key"] for s in data["steps"]] == [s.key for s in steps]
    for shown, step in zip(data["steps"], steps, strict=True):
        assert list(shown["rows"]) == list(step.rows)
        assert shown["counts"]["rows"] == len(step.rows)


def _a_row_in_part(tasks: str) -> str:
    """Any row the block lists as *in part*: what these tests close, to see it move.

    Picked from the file and never named. Both tests named R346, and one R406 beside
    it, until 2026-12-24, when closing R406 turned the suite red for a reason that
    had nothing to do with the generator.
    """
    data = stored_json(committed(tasks, ROADMAP_BEGIN, ROADMAP_END))
    assert isinstance(data, dict), "the roadmap block's JSON does not parse"
    for step in data["steps"]:
        for row, state in step["rows"].items():
            if state == "in part" and tasks.count(f"| {row} | [~]") == 1:
                return str(row)
    pytest.skip("no row is in part: nothing to close")


def test_the_date_moves_only_when_the_numbers_do() -> None:
    """A current block keeps its date (so ``--check`` cannot go stale at midnight);
    a changed row dates the numbers today."""
    tasks = emit_roadmap.TASKS_PATH.read_text(encoding="utf-8")
    assert _real("2099-01-01").tasks == tasks
    row = _a_row_in_part(tasks)
    changed = emit_roadmap.build(
        tasks.replace(f"| {row} | [~]", f"| {row} | [x]"),
        emit_roadmap.PARITY_PATH.read_text(encoding="utf-8"),
        emit_roadmap.read_archive(),
        "2099-01-01",
    )
    block = committed(changed.tasks, ROADMAP_BEGIN, ROADMAP_END)
    assert '"counted": "2099-01-01"' in block
    assert re.search(rf"\b{row} done\b", block), row


# --- Each kind fires, and nothing else does ------------------------------------

_F3_HEAD = "| # | Regard | EAC | Us | Grade | To reach | Whose |\n|---|---|---|---|---|---|---|\n"
_TASKS = (
    "| R1 | [x] done\n| R2 | [ ] open, a gap (parity: EAC has it)\n| R3 | [ ] open\n"
    "| R4 | [ ] open\n| R5 | [x] done\n| R6 | [~] in part\n"
)
_PARITY = (
    "### F3.\n" + _F3_HEAD + "| 1 | One | e | u | Behind | t | The fork |\n"
    "| 2 | Two | e | u | Behind | t | Platterpus (R4) |\n"
    "| 3 | Three | e | u | Behind | t | Platterpus (R5) |\n"
    "| 4 | Four | e | u | Behind | t | Platterpus (R99) |\n"
    "| 5 | Five | e | u | Equal (was Behind) | t | — |\n"
    "### F4.\n### H.7\n| Item | Row | Where it stands |\n|---|---|---|\n"
    "| Cited | R3 | **Open** |\n| Stale | R1 | **Open** |\n| Fine | R6 | **Built** |\n"
    "### H.8\n"
)
_FORK = (
    "| Row | Regard | Where we stand | Tracked in |\n|---|---|---|---|\n"
    "| 2 | Two | x | our R4 |\n| 3 | Three | x | our R1 |\n| 6 | Six | x | our R97 |\n"
    "| 5 | Five | **Done** | our R5 |\n"
)


def _world(tasks: str, parity: str, fork: str | None, steps: list[Step]) -> set[str]:
    rows = read_task_rows(tasks, "")
    read = (
        None
        if fork is None
        else ForkRead(
            "ref", "c0ffee", "2026-12-14", "2026-12-16", tuple(read_fork_rows(fork))
        )
    )
    return {
        i.key for i in scan(rows, read_h7(parity), read_f3(parity), steps, read).items
    }


def test_each_kind_fires_and_nothing_else_does() -> None:
    steps = [Step("s", "Step", ("R4", "R6", "R98"))]
    assert _world(_TASKS, _PARITY, _FORK, steps) == {
        "f3-unhomed:1",
        "f3-closed:3",
        "f3-missing:4:R99",
        "h7:Stale",
        "uncited:R2",
        "unstepped:R3",
        "roadmap-missing:R98",
        "fork-closed:3:R1",
        "fork-missing:6:R97",
        "fork-unknown:6",
        "fork-absent:1",
    }


def test_the_forks_own_item_closed_in_a_row_closes_it() -> None:
    """The fork's row 5 closes our R49 in its own words, *"US-76 closed"*; the scan
    read only a bold status word and *"is done"*, so our R49 waited on a record that
    already agreed (its round 47 lap 1 S3)."""
    fork = _FORK.replace("| Three |", "| Three (point 3; US-76 closed) |")
    assert fork != _FORK, "the fixture's row 3 moved"
    steps = [Step("s", "Step", ("R4", "R6", "R98"))]
    assert "fork-closed:3:R1" not in _world(_TASKS, _PARITY, fork, steps)
    still_open = _FORK.replace("| Three |", "| Three (US-76 not closed) |")
    assert "fork-closed:3:R1" in _world(_TASKS, _PARITY, still_open, steps)


def test_records_that_agree_leave_nothing_pending() -> None:
    tasks = "| R4 | [ ] open (parity: EAC)\n| R5 | [x] done\n"
    parity = (
        "### F3.\n" + _F3_HEAD + "| 2 | Two | e | u | Behind | t | The fork (R4) |\n"
        "| 3 | Three | e | u | Equal | t | Platterpus (R5) |\n### H.7\n"
        "| Item | Row | Where it stands |\n|---|---|---|\n| Two | R4 | **Open** |\n"
    )
    fork = "| Row | Regard | Where | In |\n|---|---|---|---|\n| 2 | Two | x | R4 |\n| 3 | Three | **Done** | R5 |\n"
    assert _world(tasks, parity, fork, [Step("s", "Step", ("R4",))]) == set()
    assert _world(tasks, parity, None, [Step("s", "Step", ("R4",))]) == set()


_ROADMAP = (
    "## 2026-12-09: the roadmap to finished\n\n**The route from here: two steps.**\n\n"
    "1. **Round 49.**\n"
    "   - **The fork:** `.39`, and the fork's half of R10.\n"
    "   - **Ours: one release, with everything:**\n"
    "     - reading (R11) and R12 to R14;\n     - and R15.\n"
    "   - **The owner:**\n     - the run (R16).\n"
    "2. **After: finished, which is 0.9.0.** Housekeeping (R20 to R22, R23).\n\n"
    f"{ROADMAP_BEGIN}\n- **Not read:** R99.\n{ROADMAP_END}\n\n"
    "The owner, 2026-12-09: the plan.\n\n"
    "3. **After: finished, which is 0.9.0** (note). Housekeeping (R20 to R22, R23). "
    "**Out of scope on the owner's word of 2026-12-09:** R30 stays deferred, R11 "
    "stays out, CTDB comes before Discogs (R40). **After 0.9.0, as an enhancement** (R40): the queue.\n\n---\n"
)


@pytest.mark.parametrize(
    ("utc", "said"),
    [
        ("2026-12-27T17:05", "Sunday, December 27, 2026, 12:05 PM EST</b> (17:05 UTC)"),
        ("2027-07-04T13:09", "Sunday, July 4, 2027, 9:09 AM EDT</b> (13:09 UTC)"),
        # After 7 PM in New York the UTC date is the next one, so it is said.
        (
            "2026-12-28T01:30",
            "Sunday, December 27, 2026, 8:30 PM EST</b> (Dec 28, 01:30 UTC)",
        ),
    ],
)
def test_the_page_says_when_it_was_updated(utc: str, said: str) -> None:
    """The owner, 2026-12-27: *"timestamp the road to finish artifact on the next
    update, and all from then forward"* (TASKS R461)."""
    stamp = emit_roadmap.page_stamp(datetime.fromisoformat(utc).replace(tzinfo=UTC))
    assert stamp == f'<p class="note" id="updated"><b>Last updated {said}</p>'


def test_the_stamp_is_read_from_the_clock(capsys: pytest.CaptureFixture[str]) -> None:
    """Printed now and nothing written; the rule for each update is in the release
    procedure, which this reads so the two cannot part."""
    before = datetime.now(UTC)
    assert emit_roadmap.main(["--stamp"]) == 0
    printed = capsys.readouterr().out.strip()
    assert printed in {
        emit_roadmap.page_stamp(at) for at in (before, datetime.now(UTC))
    }
    rule = (_ROOT / "docs" / "architecture.md").read_text(encoding="utf-8")
    assert "emit_roadmap.py --stamp" in rule and 'id="updated"' in rule


def test_the_steps_are_read_from_the_prose() -> None:
    present = "".join(
        f"| R{n} | [ ] x\n" for n in (10, 11, 12, 13, 14, 15, 16, 20, 22, 23, 30, 40)
    )
    rows = read_task_rows(present, "")
    steps, problems = read_steps(
        roadmap_section(_ROADMAP, ROADMAP_BEGIN, ROADMAP_END), rows
    )
    assert not problems, problems
    assert [(s.key, s.title, s.rows) for s in steps] == [
        ("round49-fork", "Round 49: The fork", ("R10",)),
        (
            "round49-ours",
            "Round 49: Ours: one release, with everything",
            ("R11", "R12", "R13", "R14", "R15"),
        ),
        ("round49-owner", "Round 49: The owner", ("R16",)),
        # R21 was never a row, so the range skips it; R40 is past the step's end.
        ("after-0.9.0", "After: finished, which is 0.9.0", ("R20", "R22", "R23")),
        # R11 is round 49's, so the residual step keeps R30 only; the order of
        # work after it (R40) is not something kept out.
        ("kept-out", "Out of scope on the owner's word of 2026-12-09", ("R30",)),
    ]


def test_a_rewritten_roadmap_is_refused_not_shown_empty() -> None:
    text = _ROADMAP.replace("**The owner:**", "**Owner:**")
    steps, problems = read_steps(text, read_task_rows("", ""))
    assert "round49-owner" not in [s.key for s in steps]
    assert any("round49-owner" in p for p in problems), problems
    built = emit_roadmap.build(text, "", "", "2026-12-16")
    assert built.problems, "a missing anchor must stop the generator writing"


def test_the_fork_read_is_kept_and_never_invented() -> None:
    read = ForkRead(
        "origin/platterpus-fork",
        "a" * 40,
        "2026-12-14",
        "2026-12-16",
        (ForkRow("10", "Where a read was unsure", ("R44",), False),),
    )
    result = scan(read_task_rows("", ""), [], [], [], read)
    assert stored_fork(render_pending(result, read)) == read
    empty = render_pending(scan(read_task_rows("", ""), [], [], [], None), None)
    assert stored_fork(empty) is None and "has not been read" in empty


def test_rows_named_expands_a_range_of_rows_that_exist() -> None:
    """``R1 to R6`` names its ends as written and the rows between that exist:
    R5 was never a row, so it is skipped; a backwards pair is two numbers."""
    rows = read_task_rows("| R2 | x\n| R4 | x\n", "an archived R3")
    assert rows_named("R1 to R6, then R2 and R8 to R7", rows) == (
        "R1",
        "R2",
        "R3",
        "R4",
        "R6",
        "R8",
        "R7",
    )


# --- Never raises ----------------------------------------------------------------

_FRAGMENTS = st.sampled_from(
    [
        "| R12 | [x] done",
        "| R13 | [ ] (parity: x)",
        "| R14 | **Triaged** [~]",
        "R1 to R70",
        "R5 to R3",
        "R99999 to R1",
        "### H.7",
        "### H.7a",
        "### F3.",
        "## x",
        "| Item | Row | Where it stands |",
        "|---|---|",
        "| a | R12, R13 | **Open** |",
        "| 5 | r | e | u | Behind (was Equal) | t | The fork (R13) |",
        "| 7 | r | Behind |",
        "| Row | Regard | Where we stand | Tracked in |",
        "| 10 | x | y | R12 **Done** |",
        "**The route from here",
        "1. **Round 46.**",
        "   - **The fork:** R1",
        "   - **Ours: x** R2 to R4",
        "   - **The owner:** R5",
        "The owner, 2026-12-09:",
        "3. **After: finished, which is 0.9.0** R7",
        "**Out of scope on the owner's word** R8",
        "**After 0.9.0, as an enhancement**",
        "## 2026-12-09: the roadmap to finished",
        "---",
        ROADMAP_BEGIN,
        ROADMAP_END,
        PENDING_BEGIN,
        PENDING_END,
        "```json",
        "```",
        '{"digest": "x", "counted": 3}',
        '{"schema": 1, "fork_read": {"commit": "a", "rows": [1]}}',
        '{"fork_read": {"commit": "a", "rows": [{"label": "1", "regard": "r", "rows": [], "says_closed": false}]}}',
        " ",
        "\r",
        "",
        "**",
        "|",
    ]
)
_DOCUMENT = st.lists(st.one_of(_FRAGMENTS, st.text(max_size=30)), max_size=40).map(
    "\n".join
)


#: JSON shaped like what a block stores, so a reader's type checks are exercised.
_STORED_KEYS = st.sampled_from(
    [
        "schema",
        "digest",
        "counted",
        "fork_read",
        "rows",
        "ref",
        "commit",
        "committed",
        "read_on",
        "label",
        "regard",
        "says_closed",
    ]
)
_JSON = st.recursive(
    st.none() | st.booleans() | st.integers() | st.text(max_size=5),
    lambda inner: (
        st.lists(inner, max_size=3) | st.dictionaries(_STORED_KEYS, inner, max_size=5)
    ),
    max_leaves=15,
)


@given(block=st.text(max_size=200), data=_JSON)
def test_the_stored_state_readers_never_raise(block: str, data: object) -> None:
    for text in (
        block,
        f"```json\n{block}\n```",
        f"```json\n{json.dumps(data)}\n```",
        "```json\n" + "[" * 100_000 + "\n```",
    ):
        stored_json(text)
        stored_counted(text, "sha256/16:0")
        stored_fork(text)


#: One table cell: free text without a cell or line break, or a word the
#: readers look for. Table-shaped input, because free text almost never builds
#: a short row under its table's heading (a revert probe of 2026-12-16 showed
#: the generator-wide test above missing exactly that).
_CELL = st.one_of(
    st.text(alphabet=st.characters(blacklist_characters="|\n\r"), max_size=12),
    st.sampled_from(
        [
            "5",
            "21",
            "Behind",
            "Equal (was Behind)",
            "R12",
            "R1 to R9",
            "**Done**",
            "**Open**",
            "The fork",
            "Row",
            "Regard",
            "Item",
            "---",
        ]
    ),
)
_TABLE = st.lists(
    st.lists(_CELL, max_size=9).map(lambda cells: "| " + " | ".join(cells) + " |"),
    max_size=12,
).map("\n".join)


@given(table=_TABLE, tasks=_DOCUMENT)
def test_the_table_readers_never_raise(table: str, tasks: str) -> None:
    rows = read_task_rows(tasks, "")
    for heading in ("### F3.", "### H.7"):
        for regard in read_f3(f"{heading}\n{table}\n"):
            assert isinstance(regard.behind, bool) and isinstance(
                regard.fork_share, bool
            )
        h7_problems(read_h7(f"{heading}\n{table}\n"), rows)
    read_fork_rows("| Row | Regard | Where we stand | Tracked in |\n" + table)


#: A stored fork read with every field any JSON value, so each type check in
#: ``stored_fork`` meets the value it guards against.
_FORK_JSON = st.fixed_dictionaries(
    {
        "schema": _JSON,
        "fork_read": st.fixed_dictionaries(
            {
                "commit": _JSON,
                "rows": st.lists(
                    _JSON
                    | st.fixed_dictionaries(
                        {
                            "label": _JSON,
                            "regard": _JSON,
                            "rows": _JSON,
                            "says_closed": _JSON,
                        }
                    ),
                    max_size=3,
                ),
            },
            optional={"ref": _JSON, "committed": _JSON, "read_on": _JSON},
        ),
    }
)


@given(data=_FORK_JSON)
def test_a_stored_fork_read_of_any_shape_never_raises(data: object) -> None:
    stored_fork(f"```json\n{json.dumps(data)}\n```")


@settings(max_examples=200)
@given(
    tasks=_DOCUMENT,
    archive=_DOCUMENT,
    noise=_DOCUMENT,
    f3=_TABLE,
    h7=_TABLE,
    stored=_FORK_JSON,
    fork=_TABLE,
    fresh=st.booleans(),
)
def test_the_generator_never_raises(
    tasks: str,
    archive: str,
    noise: str,
    f3: str,
    h7: str,
    stored: object,
    fork: str,
    fresh: bool,
) -> None:
    """The whole generator, on documents shaped like the real ones: odd tables
    under the real headings, a stored fork read of any shape, free text around."""
    parity = (
        f"{noise}\n### F3.\n{f3}\n### H.7\n{h7}\n{PENDING_BEGIN}\n"
        f"```json\n{json.dumps(stored)}\n```\n{PENDING_END}\n"
    )
    header = "| Row | Regard | Where we stand | Tracked in |\n"
    read = (
        ForkRead("ref", "c", "d", "e", tuple(read_fork_rows(header + fork)))
        if fresh
        else None
    )
    built = emit_roadmap.build(tasks, parity, archive, "2026-12-16", read)
    assert isinstance(built.scan.items, tuple)
    kept = stored_fork(committed(built.parity, PENDING_BEGIN, PENDING_END))
    assert kept is None or isinstance(kept, ForkRead)


# --- The hook stages the blocks -------------------------------------------------

_HOOK: Final[Path] = _ROOT / ".githooks" / "pre-commit"
_GIT: Final[str | None] = shutil.which("git")
_needs_git = pytest.mark.skipif(_GIT is None, reason="needs git on PATH")


def _git(repo: Path, *args: str) -> str:
    assert _GIT is not None
    done = subprocess.run(
        [_GIT, *args], cwd=repo, check=True, capture_output=True, text=True
    )
    return done.stdout


def _repo(tmp_path: Path, generator: str) -> Path:
    """A repository holding ``generator`` as its emit_roadmap.py, one commit in."""
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    (repo / "docs").mkdir()
    (repo / "scripts" / "emit_roadmap.py").write_text(generator, encoding="utf-8")
    (repo / "TASKS.md").write_text("base\n", encoding="utf-8")
    (repo / "docs" / "eac-parity.md").write_text("parity\n", encoding="utf-8")
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "test@example.invalid")
    _git(repo, "config", "user.name", "test")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "--no-verify", "-m", "base")
    return repo


def _hook(repo: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", str(_HOOK)], cwd=repo, capture_output=True, text=True, timeout=120
    )


_APPENDS = (
    "import pathlib\np = pathlib.Path('TASKS.md')\n"
    "p.write_text(p.read_text() + 'regenerated\\n')\nprint('wrote; 0 pending')\n"
)


@_needs_git
def test_the_hook_stages_the_regenerated_blocks(tmp_path: Path) -> None:
    repo = _repo(tmp_path, _APPENDS)
    (repo / "TASKS.md").write_text("base\nchange\n", encoding="utf-8")
    _git(repo, "add", "TASKS.md")
    result = _hook(repo)
    assert result.returncode == 0, result.stderr
    assert _git(repo, "show", ":TASKS.md") == "base\nchange\nregenerated\n"
    assert _git(repo, "diff", "--name-only") == "", "the work tree and the index differ"


@_needs_git
def test_the_hook_leaves_unstaged_edits_alone(tmp_path: Path) -> None:
    repo = _repo(tmp_path, _APPENDS)
    (repo / "TASKS.md").write_text("base\nchange\n", encoding="utf-8")
    _git(repo, "add", "TASKS.md")
    (repo / "TASKS.md").write_text("base\nchange\nnot staged\n", encoding="utf-8")
    result = _hook(repo)
    assert result.returncode == 0, result.stderr
    assert _git(repo, "show", ":TASKS.md") == "base\nchange\n"
    assert "unstaged changes" in result.stderr


@_needs_git
def test_the_hook_refuses_when_a_record_cannot_be_read(tmp_path: Path) -> None:
    repo = _repo(
        tmp_path, "import sys\nprint('emit_roadmap: no markers')\nsys.exit(2)\n"
    )
    (repo / "TASKS.md").write_text("base\nchange\n", encoding="utf-8")
    _git(repo, "add", "TASKS.md")
    result = _hook(repo)
    assert result.returncode == 1, result.stderr
    assert "no markers" in result.stderr


@_needs_git
def test_the_hook_regenerates_the_real_block_in_the_same_commit(tmp_path: Path) -> None:
    """End to end: a row closed in TASKS.md reaches the roadmap block it is staged with."""
    repo = tmp_path / "real"
    for rel in ("TASKS.md", "docs/eac-parity.md", "scripts/emit_roadmap.py"):
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(_ROOT / rel, repo / rel)
    shutil.copytree(
        _ROOT / "scripts" / "roadmapgen",
        repo / "scripts" / "roadmapgen",
        ignore=shutil.ignore_patterns("__pycache__"),
    )
    (repo / "docs" / "archive").mkdir()
    for path in (_ROOT / "docs" / "archive").glob("tasks-*.md"):
        shutil.copyfile(path, repo / "docs" / "archive" / path.name)
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "test@example.invalid")
    _git(repo, "config", "user.name", "test")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "--no-verify", "-m", "base")
    tasks = (repo / "TASKS.md").read_text(encoding="utf-8")
    row = _a_row_in_part(tasks)
    (repo / "TASKS.md").write_text(
        tasks.replace(f"| {row} | [~]", f"| {row} | [x]"), encoding="utf-8"
    )
    _git(repo, "add", "TASKS.md")
    result = _hook(repo)
    assert result.returncode == 0, result.stderr
    staged = _git(repo, "show", ":TASKS.md")
    assert re.search(rf"\b{row} done\b", staged), f"{row} is not listed as done"
    assert not re.search(rf"\b{row} in part\b", staged), f"{row} is still in part"
