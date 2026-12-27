"""A lap of ours is laid out as the other side's are (TASKS R463).

The owner, 2026-12-27: *"both sides to to align on lap/round testing, formatting,
language, etc. so make sure you work through that as well before closing the round"*.
What the two sides agreed is in `docs/cyanrip-handshake.md` §7.7p; what holds ours to
it is `scripts/lap_sections.py`, and these show it refusing each thing in turn.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Final

import pytest

_REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_REPO_ROOT / "scripts"))

import lap_sections as sections  # noqa: E402
from lap_standing import heading_of  # noqa: E402

_PLACE: Final[tuple[int, int]] = (48, 6)
_SENT: Final[str] = 'HANDSHAKE-READY-TO-READ: yes — operator, 2026-12-28, "send it"'
_ENDING: Final[str] = "## Diagnostics\n\n" + "\n\n".join(
    f"S{40 + n} NOTE: D{n} {name}: none."
    for n, name in enumerate(sections.DIAGNOSTICS, start=1)
)
_SUMMARY: Final[str] = "## Round summary\n\n" + "\n\n".join(
    f"## {n}. {name}, and more\n\nS{30 + n} NOTE: This."
    for n, name in enumerate(sections.SUMMARY, start=1)
)
_LAP: Final[str] = f"""{_SENT}
HANDSHAKE-VERDICT: OPEN

## What we found

S1 NOTE: There is nothing to correct in our lap 4.

S2 FINDING minor: A thing.

S3 ASK: Will you?

{heading_of("Open")}

S20 NOTE: R1, from S2 and S3. Where: x.

{_ENDING}
"""


def _problems(text: str) -> list[str]:
    return sections.section_problems(text, _PLACE, "lap")


def test_a_lap_with_all_of_it_passes_and_an_earlier_one_is_not_asked() -> None:
    """The control, and the floor: a sent lap is a record (protocol §4a)."""
    assert _problems(_LAP) == []
    assert _problems("# A lap\n")
    assert sections.section_problems("# A lap\n", (48, 4), "lap") == []


@pytest.mark.parametrize("number", [1, 2, 3, 4, 5, 6, 7, 8])
def test_each_diagnostics_line_is_there_and_in_its_place(number: int) -> None:
    name = sections.DIAGNOSTICS[number - 1]
    line = f"S{40 + number} NOTE: D{number} {name}: none."
    assert _LAP.count(line) == 1
    for broken in ("", line.replace(name, "Other"), line.replace("NOTE", "FACT read")):
        (problem,) = _problems(_LAP.replace(line, broken))
        assert "D1 Instructions" in problem and "D8 Questions" in problem


def test_nothing_comes_after_diagnostics() -> None:
    (problem,) = _problems(_LAP + "\n## One more thing\n\nS60 NOTE: This.\n")
    assert "does not end with '## Diagnostics'" in problem


def test_the_lap_that_says_go_has_the_summary_with_all_seven_parts() -> None:
    go = _LAP.replace("VERDICT: OPEN", "VERDICT: GO")
    (none,) = _problems(go)
    assert "no '## Round summary'" in none
    whole = go.replace(_ENDING, f"{_SUMMARY}\n\n{_ENDING}")
    assert _problems(whole) == []
    for n, name in enumerate(sections.SUMMARY, start=1):
        heading = f"## {n}. {name}, and more"
        assert whole.count(heading) == 1
        assert any(
            f"'## {n}. {name}'" in p for p in _problems(whole.replace(heading, ""))
        )
        empty = whole.replace(f"S{30 + n} NOTE: This.", "")
        assert any(f"'## {n}. {name}'" in p for p in _problems(empty))


@pytest.mark.parametrize(("number", "kind"), [(2, "a FINDING"), (3, "an ASK")])
def test_what_a_lap_raises_is_placed_where_somebody_owns_it(
    number: int, kind: str
) -> None:
    left = "S3" if number == 2 else "S2"
    (problem,) = _problems(_LAP.replace("S2 and S3", left))
    assert f"S{number} is {kind}" in problem


@pytest.mark.parametrize("said", ["S2 to S3", "S1 to S9", "S2, S3"])
def test_a_range_names_everything_in_it(said: str) -> None:
    assert _problems(_LAP.replace("S2 and S3", said)) == []


def test_a_statement_of_the_other_sides_does_not_place_ours() -> None:
    """*Your S2* is in their lap; reading it as ours would place a finding nobody did."""
    (problem,) = _problems(_LAP.replace("S2 and S3", "your S2 and S3"))
    assert "S2 is a FINDING" in problem


def test_what_we_got_wrong_is_said_or_that_there_is_nothing() -> None:
    silent = _LAP.replace("nothing to correct in our lap 4", "news")
    (problem,) = _problems(silent)
    assert "no CORRECT statement" in problem
    wrong = silent.replace("S2 FINDING minor:", "S9 CORRECT:")
    assert _problems(wrong) == []


@pytest.mark.parametrize(
    ("line", "passes"),
    [
        (_SENT, True),
        (f"{_SENT}, their answer to our question", True),
        ("HANDSHAKE-READY-TO-READ: no — not announced", True),
        (
            "HANDSHAKE-READY-TO-READ: yes — released by the operator on 2026-12-28",
            False,
        ),
        ('HANDSHAKE-READY-TO-READ: yes — operator, 2026-12-28, ""', False),
        ('HANDSHAKE-READY-TO-READ: yes — operator, today, "send it"', False),
        ("HANDSHAKE-READY-TO-READ: yes", False),
    ],
)
def test_a_sent_lap_gives_the_words_that_sent_it(line: str, passes: bool) -> None:
    problems = _problems(_LAP.replace(_SENT, line))
    assert [("owner's words" in p) for p in problems] == ([] if passes else [True])


@pytest.mark.parametrize(
    "word",
    ["send it", 'he said "send it"', "two\nlines", r"a \1 and a \g<0>", "  spaced  "],
)
def test_the_line_that_is_written_is_the_line_that_is_asked_for(word: str) -> None:
    line = sections.sent_line("2026-12-28", word)
    assert line is not None and "\n" not in line
    assert _problems(_LAP.replace(_SENT, line)) == []


@pytest.mark.parametrize("word", [None, "", "   ", "\n"])
def test_no_words_is_no_line(word: str | None) -> None:
    assert sections.sent_line("2026-12-28", word) is None


def test_the_skeleton_asks_for_each_of_them() -> None:
    text = sections.skeleton(20)
    numbers = [int(n) for n in re.findall(r"^S(\d+) ", text, re.M)]
    assert numbers == list(range(20, 29))
    assert _problems(text) == [], "what --emit writes is what --check reads"
    assert text.count("TODO: ") == 9


def test_the_real_laps_both_sides_sent_already_end_this_way() -> None:
    """So the check asks for what is done, by both, and invents nothing: every lap of
    either side since round 46 has the eight Diagnostics lines, and each of ours that
    said GO the seven headings."""
    folder = _REPO_ROOT / "docs" / "handshake"
    asked = 0
    for path in sorted(folder.glob("*bound/round-4[678]-lap-*.md")):
        found = sections._sections(path.read_text(encoding="utf-8"))
        assert sections._diagnostics(found, path.name) == [], path.name
        if path.parent.name == "outbound" and path.stem in (
            "round-46-lap-12",
            "round-47-lap-04",
        ):
            assert sections._summary(found, path.name) == [], path.name
        asked += 1
    assert asked >= 20
