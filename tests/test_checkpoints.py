"""The checkpoint record keeps its shape (KDD-52, `docs/architecture.md` §6.3a).

A checkpoint is a release proven good and frozen on `checkpoint/vX.Y.Z`. Its row in
the record is what a later reader trusts, so each row must name the things that
make it checkable: the release commit, the fork's commit, the AppImage's hash, the
evidence run, the date and the owner's word. And no release before 0.8.1 can be
one, since every earlier release has known bugs (the owner, 2026-12-12).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Final

ROOT: Final[Path] = Path(__file__).resolve().parents[1]
ARCHITECTURE: Final[Path] = ROOT / "docs" / "architecture.md"

#: The record's header, exactly: a column added or renamed is a decision, not drift.
HEADER: Final[str] = (
    "| Version | Release commit | Fork commit | AppImage sha256 | Evidence run | Made | Owner's word |"
)

#: The first release that can be a checkpoint (KDD-35's ladder, KDD-52).
FIRST_CANDIDATE: Final[tuple[int, int, int]] = (0, 8, 1)

_ROW: Final[re.Pattern[str]] = re.compile(
    r"^\| `?v(?P<version>\d+\.\d+\.\d+)`? "
    r"\| `?(?P<commit>[0-9a-f]{40})`? "
    r"\| `?(?P<fork>[0-9a-f]{7,40})`? "
    r"\| `?(?P<sha>[0-9a-f]{64})`? "
    r"\| `?(?P<evidence>[0-9a-f]{8,40})`? "
    r"\| (?P<made>\d{4}-\d{2}-\d{2}) "
    r"\| (?P<word>.+?) \|$"
)


def _section() -> list[str]:
    """The lines of §6.3a, up to the next heading."""
    lines = ARCHITECTURE.read_text(encoding="utf-8").splitlines()
    start = next(
        (i for i, line in enumerate(lines) if line.startswith("### 6.3a Checkpoints")),
        None,
    )
    assert start is not None, "docs/architecture.md has no §6.3a Checkpoints section"
    end = next(
        (i for i in range(start + 1, len(lines)) if lines[i].startswith("### ")),
        len(lines),
    )
    return lines[start:end]


def _rows(section: list[str]) -> list[str]:
    """The record's data rows: the table lines after the header and its rule."""
    assert HEADER in section, "the checkpoint record's header is missing or changed"
    at = section.index(HEADER)
    rows: list[str] = []
    for line in section[at + 2 :]:
        if not line.startswith("|"):
            break
        rows.append(line)
    return rows


def test_the_record_exists_with_its_header() -> None:
    """The section and its table are there, so an empty record is a fact, not a gap."""
    section = _section()
    rows = _rows(section)
    if not rows:
        assert any(line.startswith("None yet") for line in section), (
            "an empty checkpoint record must say so in a 'None yet' line"
        )


def test_every_row_names_what_makes_it_checkable() -> None:
    """Each row has a full commit, the fork's commit, a sha256, a run, a date, a word."""
    bad = [row for row in _rows(_section()) if not _ROW.match(row)]
    assert not bad, (
        "checkpoint rows that do not have the record's shape:\n" + "\n".join(bad)
    )


def test_no_checkpoint_predates_the_first_candidate() -> None:
    """No release before 0.8.1 is a checkpoint: each has known bugs (KDD-52)."""
    early = []
    for row in _rows(_section()):
        match = _ROW.match(row)
        if match is None:
            continue
        version = tuple(int(part) for part in match["version"].split("."))
        if version < FIRST_CANDIDATE:
            early.append(match["version"])
    assert not early, f"checkpoints before 0.8.1: {early}"


def test_the_row_check_can_fail() -> None:
    """The row pattern refuses a row missing its hash, so the check above is not vacuous."""
    good = (
        "| v0.8.1 | "
        + "a" * 40
        + " | 6366c07 | "
        + "b" * 64
        + " | 917714a0 | 2027-01-31 | "
        '"Checkpoint 0.8.1" |'
    )
    assert _ROW.match(good)
    assert not _ROW.match(good.replace("b" * 64, "b" * 63))
