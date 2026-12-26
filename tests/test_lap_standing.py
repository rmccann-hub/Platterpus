"""Every lap of ours lists every open item and asks for agreement (TASKS R449).

The owner, 2026-12-26: *"every lap should check for open items, where they are, who
is responcible, and how we close them, and get an agreement from the other side,
every time, for all open items."* `scripts/lap_standing.py` holds a lap to it.
"""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Final

import pytest

_REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[1]
_PLACE: Final[tuple[int, int]] = (47, 6)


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

## Where everything stands: Pending

S3 {_ITEM}

## Where everything stands: Open

S4 {_ITEM}

S5 ASK: Do you agree with each?
  target: NEXT-ROUND

## Where everything stands: Documents

S6 NOTE: none

## Diagnostics
"""


def test_a_lap_with_every_part_and_answer_passes() -> None:
    """The control: without it, a check that always refuses would pass below."""
    assert _STANDING.standing_problems(_GOOD, _PLACE, "lap") == []


def test_the_parts_and_answers_tested_here_are_all_there_are() -> None:
    """The two lists below are spelled out, so a new part or answer must join them."""
    parts = ("Landmarks", "Closed", "Pending", "Open", "Documents")
    assert tuple(name for name, _why in _STANDING.PARTS) == parts
    assert _STANDING.ANSWERS == ("Where", "On", "Closes when", "Agreed")


def test_a_lap_without_the_section_is_refused_from_the_floor_on() -> None:
    """And not before it: a sent lap is a record, never edited (protocol §4a)."""
    assert _STANDING.standing_problems("# A lap\n", _PLACE, "lap")
    assert _STANDING.standing_problems("# A lap\n", (47, 4), "lap") == []


@pytest.mark.parametrize(
    "part", ["Landmarks", "Closed", "Pending", "Open", "Documents"]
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
    problems = _STANDING.standing_problems("\n".join(lines), _PLACE, "lap")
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


def test_the_open_part_asks_for_agreement_every_time() -> None:
    """Listing an item is not asking about it."""
    text = _GOOD.replace("S5 ASK: Do you agree with each?", "S5 NOTE: That is all.")
    assert (
        "asks for no agreement" in _STANDING.standing_problems(text, _PLACE, "lap")[0]
    )


def test_an_open_item_left_out_is_named() -> None:
    """The release reads both lists; an id named elsewhere in the lap is not listed."""
    text = _GOOD.replace("# A lap", "# A lap\n\nS0 NOTE: R9 is elsewhere.")
    assert _STANDING.missing_items(text, ["R1", "US-2", "R9"]) == ["R9"]


def test_the_ids_are_read_from_our_real_table_and_a_list_shaped_like_theirs() -> None:
    """With floors, since a reader that finds nothing would refuse nothing."""
    tasks = (_REPO_ROOT / "TASKS.md").read_text(encoding="utf-8")
    ours = _STANDING.our_open_items(tasks)
    assert len(ours) >= 5 and len(set(ours)) == len(ours)
    table = "| Id | Item |\n|---|---|\n| US-86 | **Read** | x |\n| — | None open | |\n"
    assert _STANDING._THEIR_ROW.findall(table) == ["US-86"]


def _peer(folder: Path, body: str) -> Path:
    """A repository holding the fork's open list on its branch of record."""
    (folder / "docs").mkdir(parents=True)
    (folder / "docs" / "OPEN-ITEMS.md").write_text(body, encoding="utf-8")
    who = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    for args in (
        ["init", "-q"],
        ["add", "."],
        [*who, "commit", "-q", "--no-verify", "-m", "x"],
        ["update-ref", "refs/remotes/origin/platterpus-fork", "HEAD"],
    ):
        subprocess.run(["git", "-C", str(folder), *args], check=True, timeout=60)
    return folder


def test_a_release_names_every_item_on_both_lists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Ours and theirs, each missing id said by name, and nothing when all are there."""
    monkeypatch.setattr(_STANDING, "_REPO_ROOT", tmp_path)
    (tmp_path / "TASKS.md").write_text(
        "| R1 | [~] x |\n| R3 | [x] y |\n", encoding="utf-8"
    )
    peer = _peer(tmp_path / "peer", "| US-2 | x |\n")
    assert _STANDING.release_problems(_GOOD, _PLACE, "lap", peer) == []

    (tmp_path / "TASKS.md").write_text(
        "| R1 | [~] x |\n| R7 | [ ] y |\n", encoding="utf-8"
    )
    wider = _peer(tmp_path / "wider", "| US-2 | x |\n| HW-8 | y |\n")
    problems = _STANDING.release_problems(_GOOD, _PLACE, "lap", wider)
    assert [p.rsplit("': ", 1)[1] for p in problems] == [
        "R7 (TASKS R449)",
        "HW-8 (TASKS R449)",
    ]


def test_a_list_that_cannot_be_read_stops_the_release(tmp_path: Path) -> None:
    """Fails closed: not read is not *nothing open*."""
    problems = _STANDING.release_problems(_GOOD, _PLACE, "lap", tmp_path / "nowhere")
    assert any("was not read" in problem for problem in problems)


def test_the_skeleton_carries_the_section_the_check_asks_for() -> None:
    """What `--emit` writes is what `--check` reads, part by part."""
    text, following = _STANDING.skeleton_section(4)
    assert _STANDING.standing_problems(text, _PLACE, "lap") == []
    assert following == 4 + len(_STANDING.PARTS) + 1
