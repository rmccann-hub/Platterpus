"""What a lap of ours says of our records, beside the open items (TASKS R463).

The owner, 2026-12-27: *"both sides to to align on lap/round testing, formatting,
language, etc."* The fork's checker asked these first; `scripts/lap_records.py` is ours.
Each is shown refusing what it is for and letting through what answers it.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Final

import pytest

_REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_REPO_ROOT / "scripts"))

import lap_records as records  # noqa: E402
from lap_standing import heading_of  # noqa: E402


def _table(*grades: str) -> str:
    """Part F3, its first rows graded as given and the rest settled."""
    padded = grades + ("**match**",) * (34 - len(grades))
    rows = [f"| {n} | a | b | c | {g} | d | e |" for n, g in enumerate(padded, 1)]
    return "### F3. The table\n\n" + "\n".join(rows) + "\n\n### F4. After\n"


def _open(said: str) -> str:
    return f"{heading_of('Open')}\n\nS5 NOTE: {said}"


@pytest.mark.parametrize(
    ("grade", "settled"),
    [
        ("**match**", True),
        ("**behind**", False),
        ("**match, on this drive**", False),
        ("**beyond**, untested", False),
        ("**no data**", False),
        ("seen once", False),
        ("**match** (was behind (until R12) for a year)", True),
        ("**behind** (was match)", False),
    ],
)
def test_a_grade_is_read_as_it_is_and_not_as_it_was(grade: str, settled: bool) -> None:
    assert records.unsettled_regards(_table(grade)) == ([] if settled else [1])


@pytest.mark.parametrize(
    "said", ["row 1 and row 3", "rows 1 and 3", "rows 1, 2 and 3", "rows 3, 1"]
)
def test_each_unsettled_regard_is_named_by_its_row(said: str) -> None:
    table = _table("**behind**", "**match**", "**no data**")
    assert records.parity_problems(_open(said), table, "lap") == []
    (problem,) = records.parity_problems(_open("row 3 alone"), table, "lap")
    assert problem.endswith(": 1 (TASKS R463)")


def test_a_regard_named_in_another_part_is_not_asked_about() -> None:
    text = f"{heading_of('Landmarks')}\n\nS1 NOTE: row 1."
    assert records.parity_problems(text, _table("**behind**"), "lap")


@pytest.mark.parametrize("why", ["no table", "too short", "a column lost"])
def test_a_parity_table_that_cannot_be_read_is_not_a_settled_one(why: str) -> None:
    table = {
        "no table": "",
        "too short": "### F3. x\n\n| 1 | a | b | c | **behind** | d | e |\n",
        "a column lost": _table().replace(" | d | e |", " | d |", 1),
    }[why]
    (problem,) = records.parity_problems(_open("row 1"), table, "lap")
    assert "could not be read" in problem


def test_the_real_parity_table_is_read_and_has_unsettled_regards() -> None:
    """With a floor: R450's row 1 and row 34 are open until a drive answers them. A
    table whose every row is settled would mean the work is over; look before
    lowering this."""
    text = (_REPO_ROOT / records.PARITY_PATH).read_text(encoding="utf-8")
    assert records.unsettled_regards(text), "none unsettled, or not read"


def test_each_round_starts_from_lists_read_again_for_it() -> None:
    """A list only ever added to goes on saying what was true when it was written."""
    lists = {
        "TASKS.md": "Read again for round 49, 2027-01-02.",
        "parity.md": "Nothing.",
    }
    assert records.unread_problems(48, lists, "lap") == []
    (problem,) = records.unread_problems(49, lists, "lap")
    assert "this round: parity.md." in problem
    (problem,) = records.unread_problems(50, lists, "lap")
    assert "this round: TASKS.md, parity.md." in problem
    lists["parity.md"] = "Read again for round 49, 2027-01-02."
    assert records.unread_problems(49, lists, "lap") == []


def test_a_finished_row_is_in_a_log() -> None:
    assert records.unlogged_problems(["R1"], "+- Done (R1).", "lap") == []
    (problem,) = records.unlogged_problems(["R1", "R2"], "+- Done (R2, R11).", "lap")
    assert ": R1 (" in problem, "R11 is not R1"


def test_each_ask_of_their_newest_lap_is_answered_by_its_reference() -> None:
    name = "round-48-lap-05.md"
    theirs = "S3 ASK: One?\nS4 NOTE: Not one.\nS18 ASK: Two?\n"
    answer = "S1 ACCEPT: Yes.\n  re: cyanrip:R48.L5.S3, cyanrip:R48.L5.S18\n"
    assert records.unanswered_problems(answer, name, theirs, "lap") == []
    partly = answer.replace("cyanrip:R48.L5.S18", "cyanrip:R48.L3.S18")
    (problem,) = records.unanswered_problems(partly, name, theirs, "lap")
    assert problem.endswith("answers: S18 (TASKS R463)")
    # S3 does not answer S31, and S31 does not answer S3.
    theirs = "S3 ASK: One?\n"
    text = "re: cyanrip:R48.L5.S31"
    assert records.unanswered_problems(text, name, theirs, "lap")
    assert records.unanswered_problems(answer, "notes.md", theirs, "lap")


@pytest.mark.parametrize(
    ("path", "living"),
    [
        ("README.md", True),
        ("CLAUDE.md", True),
        ("docs/architecture.md", True),
        ("docs/handshake/README.md", True),
        (".claude/skills/steward/SKILL.md", True),
        ("CHANGELOG.md", False),
        ("TASKS.md", False),
        ("docs/session-log.md", False),
        ("docs/script-language.md", False),
        ("docs/cyanrip-consumer-contract.md", False),
        ("docs/handshake/outbound/round-48-lap-04.md", False),
        ("docs/archive/README.md", False),
        ("src/platterpus/app.py", False),
    ],
)
def test_a_living_document_is_one_a_reader_is_told_about_now(
    path: str, living: bool
) -> None:
    assert records.living_documents({path}) == ([path] if living else [])


def test_the_living_documents_are_there_to_be_read() -> None:
    """The pattern names files, so a file renamed would leave it without a word."""
    named = ("README.md", "SECURITY.md", "CLAUDE.md", "PLANNING.md", "DEPENDENCIES.md")
    there = [path for path in named if (_REPO_ROOT / path).is_file()]
    assert tuple(there) == named == tuple(p for p in named if records._LIVING.match(p))


def test_each_living_document_that_changed_is_named_under_documents() -> None:
    changed = {"README.md", "docs/testing.md", "docs/handshake/README.md", "src/a.py"}
    text = (
        f"{heading_of('Documents')}\n\n"
        "S7 NOTE: Ours: `testing.md`, `docs/handshake/README.md`. Yours: none."
    )
    (problem,) = records.undocumented_problems(text, changed, "lap")
    assert ": README.md (" in problem, "another README is not this one"
    whole = text.replace("Ours: ", "Ours: `README.md`, ")
    assert records.undocumented_problems(whole, changed, "lap") == []
    bare = whole.replace("`docs/handshake/README.md`", "`TASKS.md`")
    (problem,) = records.undocumented_problems(bare, changed, "lap")
    assert ": docs/handshake/README.md (" in problem, "nor this one the other"
