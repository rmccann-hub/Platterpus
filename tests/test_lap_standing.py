"""A lap of ours says where everything stands, and asks (TASKS R449, R460).

The owner, 2026-12-26: *"every lap should check for open items, where they are, who
is responcible, and how we close them, and get an agreement from the other side,
every time, for all open items."* And 2026-12-27: *"enforce all on our end [...]
and make sure laps ask they be enforced on the other end as well."*

`scripts/lap_standing.py` holds a lap's text to it, which is this file. The lap
beside both sides' lists is `scripts/lap_lists.py`'s, and `tests/test_lap_lists.py`.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Final

import pytest

_REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[1]
_PLACE: Final[tuple[int, int]] = (47, 6)
#: The first lap held to what R460 added.
_LATER: Final[tuple[int, int]] = (48, 6)


def _load(name: str) -> ModuleType:
    """A script of `scripts/`, loaded by path as the other gate tests load theirs."""
    spec = importlib.util.spec_from_file_location(
        name, _REPO_ROOT / "scripts" / f"{name}.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


_STANDING: ModuleType = _load("lap_standing")

_ITEM: Final[str] = (
    "NOTE: R1 and US-2, the thing. Where: `TASKS.md`. On: us. Closes when: it is "
    "built. Agreed: asked here."
)
_GOOD: Final[str] = f"""# A lap

## Where everything stands: Landmarks

S1 NOTE: none

## Where everything stands: Closed

S2 NOTE: none

## Where everything stands: New

S7 NOTE: none

## Where everything stands: Pending

S3 {_ITEM}

## Where everything stands: Open

S4 {_ITEM}

S5 ASK: Do you agree with each?
  target: NEXT-ROUND

## Where everything stands: Documents

S6 NOTE: Ours: none. Yours: none.

S8 ASK: Are your documents up to date?
  target: NEXT-ROUND

## Where everything stands: Enforced

S9 NOTE: Every check.

S10 ASK: Does your tool refuse the same?
  target: NEXT-ROUND

## Diagnostics
"""


def test_a_lap_with_every_part_and_answer_passes() -> None:
    """The control: without it, a check that always refuses would pass below."""
    assert _STANDING.standing_problems(_GOOD, _PLACE, "lap") == []
    assert _STANDING.standing_problems(_GOOD, _LATER, "lap") == []


def test_the_parts_and_answers_tested_here_are_all_there_are() -> None:
    """The two lists below are spelled out, so a new part or answer must join them."""
    parts = (
        "Landmarks",
        "Closed",
        "New",
        "Pending",
        "Open",
        "Documents",
        "Enforced",
    )
    assert tuple(name for name, _why in _STANDING.PARTS) == parts
    assert _STANDING.ANSWERS == ("Where", "On", "Closes when", "Agreed")


def test_a_lap_without_the_section_is_refused_from_the_floor_on() -> None:
    """And not before it: a sent lap is a record, never edited (protocol §4a)."""
    assert _STANDING.standing_problems("# A lap\n", _PLACE, "lap")
    assert _STANDING.standing_problems("# A lap\n", (47, 4), "lap") == []


@pytest.mark.parametrize(
    "part",
    ["Landmarks", "Closed", "New", "Pending", "Open", "Documents", "Enforced"],
)
def test_each_part_needs_a_statement(part: str) -> None:
    """A heading alone says nothing, so each part is emptied in turn."""
    lines, skipping = [], False
    for line in _GOOD.splitlines():
        if line.startswith("#"):
            skipping = line == _STANDING.heading_of(part)
            lines.append(line)
        elif not skipping:
            lines.append(line)
    problems = _STANDING.standing_problems("\n".join(lines), _LATER, "lap")
    assert any(
        f"no '{_STANDING.heading_of(part)}'" in problem for problem in problems
    ), problems


@pytest.mark.parametrize("answer", ["Where", "On", "Closes when", "Agreed"])
@pytest.mark.parametrize("number", [3, 4])
def test_an_item_that_leaves_one_answer_out_is_refused(
    answer: str, number: int
) -> None:
    """Where, who, how it closes, and whether it is agreed: each one, in each part."""
    lines = [
        line.replace(f"{answer}: ", "", 1) if line.startswith(f"S{number} ") else line
        for line in _GOOD.splitlines()
    ]
    (problem,) = _STANDING.standing_problems("\n".join(lines), _PLACE, "lap")
    assert f"S{number} " in problem and answer in problem


def test_agreed_is_one_of_three_answers() -> None:
    """*Agreed: probably* is not an agreement and must not read as one."""
    text = _GOOD.replace("Agreed: asked here", "Agreed: probably", 1)
    assert "S3 " in _STANDING.standing_problems(text, _PLACE, "lap")[0]


@pytest.mark.parametrize("who", ["whoever is free", "the other side", ""])
def test_an_item_is_on_somebody_by_name(who: str) -> None:
    """Who is responsible is a party both sides know, and not a manner of speaking."""
    text = _GOOD.replace("On: us.", f"On: {who}.", 1)
    (problem,) = _STANDING.standing_problems(text, _LATER, "lap")
    assert "S3 " in problem and "On: us, you" in problem


@pytest.mark.parametrize(
    "who",
    ["you", "both", "neither", "our owner", "your owner", "upstream", "GitHub"],
)
def test_every_party_an_item_can_be_on_is_accepted(who: str) -> None:
    """The other way round: a check that refused every name would pass above."""
    text = _GOOD.replace("On: us.", f"On: {who}, once the run is read.")
    assert _STANDING.standing_problems(text, _LATER, "lap") == []


@pytest.mark.parametrize(
    ("asked", "part", "said"),
    [
        ("S5", "Open", "asks for no agreement"),
        ("S8", "Documents", "documents and its list"),
        ("S10", "Enforced", "refuse its own laps"),
    ],
)
def test_three_parts_ask_every_time(asked: str, part: str, said: str) -> None:
    """Listing an item is not asking about it, and saying what we updated or enforce
    does not ask them to. Each ASK is turned into a NOTE in turn."""
    text = _GOOD.replace(f"\n{asked} ASK:", f"\n{asked} NOTE:")
    assert text != _GOOD
    (problem,) = _STANDING.standing_problems(text, _LATER, "lap")
    assert _STANDING.heading_of(part) in problem and said in problem


@pytest.mark.parametrize("side", ["Ours", "Yours"])
def test_documents_speaks_of_both_sides(side: str) -> None:
    text = _GOOD.replace(f"{side}: none.", "None.")
    (problem,) = _STANDING.standing_problems(text, _LATER, "lap")
    assert f"does not say `{side}`" in problem


def test_a_lap_sent_before_the_newer_checks_is_not_held_to_them() -> None:
    """Lap 4 of round 48 has no *New* and no *Enforced*, and asks nothing of
    documents."""
    text = _GOOD.replace(_STANDING.heading_of("New"), "## Other")
    text = text.replace(_STANDING.heading_of("Enforced"), "## Another")
    text = text.replace("S8 ASK:", "S8 NOTE:").replace("On: us.", "On: whoever.")
    text = text.replace("Ours: none.", "None.")
    assert _STANDING.standing_problems(text, (48, 4), "lap") == []
    assert len(_STANDING.standing_problems(text, _LATER, "lap")) == 6


def _skeleton() -> str:
    """The parts as `--emit` writes them, numbered from S1."""
    lines, number = [], 1
    for title, statements in _STANDING.skeleton_parts():
        lines.append(f"## {title}")
        for said in statements:
            lines.append(f"S{number} {said}")
            number += 1
    return "\n\n".join(lines)


def test_the_skeleton_carries_the_section_the_check_asks_for() -> None:
    """What `--emit` writes is what `--check` reads, part by part."""
    assert _STANDING.standing_problems(_skeleton(), _LATER, "lap") == []


def test_the_page_that_explains_the_checks_has_a_row_for_each() -> None:
    """A lap names a check and the fork looks it up in one table."""
    page = (_REPO_ROOT / "docs" / "cyanrip-handshake.md").read_text(encoding="utf-8")
    table = page.split("**What refuses a lap of ours", 1)[1].split("\n\n", 2)[1]
    first = "\n".join(line.split("|")[1] for line in table.splitlines())
    rows = [part for part in first.split("`")[1::2]]
    assert sorted(rows) == sorted(name for name, _what in _STANDING.CHECKS)


def test_the_skeleton_names_every_check_and_asks_for_each() -> None:
    """The list is written from the table, so a check added joins the next lap."""
    enforced = "\n".join(_STANDING.statements_of(_skeleton(), "Enforced"))
    names = [name for name, _what in _STANDING.CHECKS]
    assert len(names) == len(set(names)) == 21
    assert [name for name in names if f"`{name}`" not in enforced] == []
    assert "for each check above" in enforced and "file and line" in enforced


def test_the_checks_are_the_shared_texts_first_and_by_its_names() -> None:
    """So both sides call one check one thing (the fork's round 48 lap 5 S41). Ours
    after them are offered to it, and none may be left out for being the fork's."""
    form = _load("lap_form").the_format()
    assert form is not None
    ours = [name for name, _what in _STANDING.CHECKS]
    assert ours[: len(form.checks)] == list(form.checks)
    assert ours[len(form.checks) :] == [
        "logged",
        "living",
        "read-again",
        "sent-by",
        "details",
    ]


def test_the_parties_an_item_can_be_on_are_the_shared_texts() -> None:
    form = _load("lap_form").the_format()
    assert form is not None
    for who in form.parties:
        text = _GOOD.replace("On: us.", f"On: {who}.")
        assert _STANDING.standing_problems(text, _LATER, "lap") == [], who


def test_the_parts_are_the_shared_texts_in_its_order() -> None:
    form = _load("lap_form").the_format()
    assert form is not None
    named = [str(name) for name, _when in form.sections]
    stands = [f"## {name}" for name in named if name.startswith(_STANDING.HEADING)]
    assert stands == [_STANDING.heading_of(name) for name, _why in _STANDING.PARTS]
