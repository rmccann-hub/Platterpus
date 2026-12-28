"""A count of one is read whether the word after it is ``read`` or ``reads``.

TASKS R486. The cyanrip fork's US-98 (`docs/OPEN-ITEMS.md` in their repository,
2026-12-28) wants ``1 reads`` in a pregap line to become ``1 read``, and waits until
a release of ours reads both, because our pattern took the plural only: the whole
line would have been kept as "unrecognised", and its counts lost. That line is one
of a family, every pattern that takes a number and then a plural word, so the
sweep below holds all of them, whichever program printed the line.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path
from typing import Final

import pytest

from platterpus.pregap_reread import read_reread
from platterpus.pregap_search import read_search

_SOURCE: Final[Path] = Path(__file__).parent.parent / "src" / "platterpus"

#: A number in a pattern, then at most a word or two, then a word that counts
#: things. ``mark`` is what lets the singular through; empty means it is refused.
_COUNTED: Final[re.Pattern[str]] = re.compile(
    r"\\d(?:\{[\d,]+\}|[+*])\)*(?:\\s[+*]?| )(?:[a-z]+(?:\\s[+*]?| )){0,2}?"
    r"(?P<noun>read|sector|frame|error|track|time|second|sample|disc|field|pass|"
    r"attempt|repeat|file|byte|line|value|setting|title|result|offset)"
    r"(?:e?s)(?![a-z])(?P<mark>\?|\)\?|\|\(s\)\)\?)?"
)

#: The two numbers before the word make it plural whatever they are.
_TWO_NUMBERS: Final[dict[str, str]] = {
    "eac_header_rows.py": "`93 or 94 frames (undecided)`",
    "ripper_track_notes.py": "`93 or 94 frames (undecided)`",
    "uiscript/pregap_grading.py": "`93 or 94 frames (undecided)`",
    "parsers/cyanrip_log.py": "`two searches read 93 and 94 frames`",
}


def _patterns(path: Path) -> list[str]:
    """Every pattern a file compiles, joined as Python joins it."""
    found: list[str] = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "compile"
            and node.args
        ):
            continue
        first = node.args[0]
        if isinstance(first, ast.Constant) and isinstance(first.value, str):
            found.append(first.value)
        elif isinstance(first, ast.JoinedStr):
            found.append(
                "".join(
                    part.value
                    if isinstance(part, ast.Constant) and isinstance(part.value, str)
                    else "\x00"
                    for part in first.values
                )
            )
    return found


def test_every_pattern_that_counts_something_reads_one_of_it() -> None:
    plural_only: list[str] = []
    both = 0
    for path in sorted(_SOURCE.rglob("*.py")):
        for pattern in _patterns(path):
            for match in _COUNTED.finditer(pattern):
                if match["mark"]:
                    both += 1
                else:
                    plural_only.append(path.relative_to(_SOURCE).as_posix())
    assert both >= 20, f"floor: only {both} counted words found, so the sweep is blind"
    assert sorted(plural_only) == sorted(_TWO_NUMBERS), (
        "a pattern takes the plural only, so a count of one spelled properly would "
        "lose its line: write `reads?`, or say above why two numbers precede it"
    )


@pytest.mark.parametrize(
    ("as_printed", "said_properly"),
    [
        (
            "raw P-W of LSN 21078: 1 reads; 1 failed the CRC; 1 frames were "
            "another sector's; decided it from 1 failed reads, each one bit from "
            "passing the CRC",
            "raw P-W of LSN 21078: 1 read; 1 failed the CRC; 1 frame was "
            "another sector's; decided it from 1 failed read, each one bit from "
            "passing the CRC",
        ),
        (
            "raw P-W of LSN 21078 to 21079: 1 reads; 0 failed the CRC; 0 frames "
            "were another sector's; decided it",
            "raw P-W of LSN 21078 to 21079: 1 read; 0 failed the CRC; 0 frames "
            "were another sector's; decided it",
        ),
    ],
)
def test_a_pregap_reread_of_one_read_is_read_alike(
    as_printed: str, said_properly: str
) -> None:
    now, later = read_reread(as_printed), read_reread(said_properly)
    assert now.reads == later.reads == 1, "floor: both were read, not both refused"
    assert now == later


def test_a_pregap_search_of_ones_is_read_alike() -> None:
    now = read_search(
        "1 sectors asked; 1 reads failed the CRC; 1 sectors gave no frame passing "
        "it; 1 frames were another sector's; 1 had no address; frames answer +1 "
        "sectors off"
    )
    later = read_search(
        "1 sector asked; 1 read failed the CRC; 1 sector gave no frame passing "
        "it; 1 frame was another sector's; 1 had no address; frames answer +1 "
        "sector off"
    )
    assert now.asked == later.asked == 1, "floor: both were read, not both refused"
    assert now == later
