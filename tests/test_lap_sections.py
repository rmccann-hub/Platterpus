"""A lap of ours says who sent it, who read it and who owns what it raises (R463).

The owner, 2026-12-27: *"both sides to to align on lap/round testing, formatting,
language, etc. so make sure you work through that as well before closing the round"*.
Its layout is the shared format's, and `tests/test_lap_form.py`'s; what is asked of our
own laps beside that is `scripts/lap_sections.py`, refused here one thing at a time.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Final

import pytest

_REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_REPO_ROOT / "scripts"))

import handshake  # noqa: E402
import lap_sections as sections  # noqa: E402
from lap_standing import heading_of  # noqa: E402

_PLACE: Final[tuple[int, int]] = (48, 6)
_HELD: Final[str] = (
    "HANDSHAKE-READY-TO-READ: no — not announced; do not read or act on this lap yet"
)
_SENT: Final[str] = 'HANDSHAKE-READY-TO-READ: yes — operator, 2026-12-28, "send it"'
_CHECKER: Final[str] = f"cyanrip@{'a1' * 20}"


def _good() -> str:
    """The skeleton `--emit` writes, sent, read by the fork's checker, with a FINDING
    and an ASK of its own that somebody owns: S91 and S92."""
    text = handshake.emit_outbound(49)
    for old, new in (
        (_HELD, _SENT),
        ("D7 Versions: TODO", f"D7 Versions: {_CHECKER} found nothing in it. TODO"),
        (
            "## Corrections\n",
            "## Found\n\nS91 FINDING minor: A thing.\n\nS92 ASK: Will you?\n\n"
            "## Corrections\n",
        ),
        ("each item built and waiting", "R1, from S91 and S92; each item built"),
        ("by its number: ", "by its number: S92, "),
    ):
        assert text.count(old) == 1, old
        text = text.replace(old, new)
    return text


_LAP: Final[str] = _good()


def _problems(text: str) -> list[str]:
    return sections.section_problems(text, _PLACE, "lap")


def test_a_lap_with_all_of_it_passes_and_an_earlier_one_is_not_asked() -> None:
    """The control, and the floor: a sent lap is a record (protocol §4a)."""
    assert _problems(_LAP) == []
    assert _problems("# A lap\n")
    assert sections.section_problems("# A lap\n", (48, 4), "lap") == []


def test_the_shared_form_is_asked_of_it_too() -> None:
    """One fault of the form, so the two files cannot come apart unseen."""
    (problem,) = _problems(_LAP.replace("## Questions\n", "## Questions, all\n"))[:1]
    assert "Questions" in problem


@pytest.mark.parametrize(
    "said", ["", "cyanrip@a1a1a1a", f"platterpus@{'a1' * 20}", "the fork's checker"]
)
def test_the_lap_names_the_checker_that_read_it(said: str) -> None:
    """The fork's own, by all forty digits, in D7 and nowhere else."""
    (problem,) = _problems(_LAP.replace(_CHECKER, said))
    assert "D7 does not name the commit" in problem
    moved = _LAP.replace(_CHECKER, "").replace("A thing.", f"A thing. {_CHECKER}")
    assert any("D7 does not name the commit" in p for p in _problems(moved))


@pytest.mark.parametrize(("number", "kind"), [(91, "a FINDING"), (92, "an ASK")])
def test_what_a_lap_raises_is_placed_where_somebody_owns_it(
    number: int, kind: str
) -> None:
    left = "S92" if number == 91 else "S91"
    (problem,) = _problems(_LAP.replace("S91 and S92", left))
    assert f"S{number} is {kind}" in problem


@pytest.mark.parametrize("said", ["S91 to S92", "S1 to S95", "S91, S92"])
def test_a_range_names_everything_in_it(said: str) -> None:
    assert _problems(_LAP.replace("S91 and S92", said)) == []


def test_a_statement_of_the_other_sides_does_not_place_ours() -> None:
    """*Your S91* is in their lap; reading it as ours would place a finding nobody
    did."""
    (problem,) = _problems(_LAP.replace("S91 and S92", "your S91 and S92"))
    assert "S91 is a FINDING" in problem


@pytest.mark.parametrize("part", ["Pending", "Open"])
def test_the_standing_asks_are_not_asked_to_own_themselves(part: str) -> None:
    """The three ASKs every lap makes stand in the parts themselves."""
    assert heading_of(part) in _LAP
    assert " ASK: For each item under Pending and Open" in _LAP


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
