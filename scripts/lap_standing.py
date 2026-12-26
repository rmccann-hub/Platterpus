"""Every lap of ours lists every open item, and asks the other side to agree (R449).

**Why.** The owner, 2026-12-26: does a lap, *"in addition to saying what to do and
questions, make sure that both sides update documentation, landmarks, whats open,
closed, pending, why, on whom, etc?"* It did not. Then: *"every lap should check
for open items, where they are, who is responcible, and how we close them, and get
an agreement from the other side, every time, for all open items."*

So a lap of ours carries the parts of :data:`PARTS`, each a heading of its own,
`## Where everything stands: Open` and so on, over at least one statement (the lap
language both checkers read has `## ` headings and no smaller ones). Under *Pending*
and *Open* each statement names the items it is about and answers four questions,
:data:`ANSWERS`. `handshake.py --check` and `--announce` refuse a lap without them.

**Every item, checked at the release** (:func:`missing_items`): the ids are read
from our `TASKS.md` and the peer's `docs/OPEN-ITEMS.md`, and `--announce` refuses
a lap that leaves one out. Not in `--check`, which a sent lap goes on answering to
after new items have opened.

What this cannot check is that an answer is true, or that the other side agrees:
`Agreed:` says what is known, and the lap that answers it is the agreement.

    python3 scripts/lap_standing.py docs/handshake/outbound/<lap>.md --peer <clone>
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path
from typing import Final

_REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[1]

#: The first lap of ours held to it. Sent laps are never edited (protocol §4a).
STANDING_FROM: Final[tuple[int, int]] = (47, 6)

#: What each part's heading begins with, compared without regard to case.
HEADING: Final[str] = "Where everything stands"

#: The parts whose statements are about items, so each answers :data:`ANSWERS`.
ITEM_PARTS: Final[tuple[str, ...]] = ("Pending", "Open")

#: Each part's heading, and what the skeleton says goes there.
PARTS: Final[tuple[tuple[str, str], ...]] = (
    ("Landmarks", "what was reached since our last lap, when, and what is next"),
    ("Closed", "each item closed since our last lap, by id, and what closed it"),
    ("Pending", "each item built and waiting to be seen"),
    ("Open", "each item not built or not decided, and the ASK to agree to all of them"),
    (
        "Documents",
        "what each side brought up to date, by path, and what is still to do",
    ),
)

#: What a statement about an item says, each as `Word: …`.
ANSWERS: Final[tuple[str, ...]] = ("Where", "On", "Closes when", "Agreed")

#: Their open list, on their branch of record.
PEER_LIST: Final[str] = "origin/platterpus-fork:docs/OPEN-ITEMS.md"

_HEADING_LINE: Final[re.Pattern[str]] = re.compile(r"^#{2,6}[ \t]+(?P<text>\S.*)$")
_STATEMENT: Final[re.Pattern[str]] = re.compile(r"^S(?P<number>\d+) (?P<kind>[A-Z]+)")
_AGREED: Final[re.Pattern[str]] = re.compile(r"\bAgreed: (?:yes|no|asked here)\b")
_OUR_OPEN_ROW: Final[re.Pattern[str]] = re.compile(
    r"^\| (?P<id>R\d+) \| \[[ ~]\] ", re.M
)
_THEIR_ROW: Final[re.Pattern[str]] = re.compile(r"^\| (?P<id>[A-Z]+\d*-\d+) \| ", re.M)
_ID: Final[re.Pattern[str]] = re.compile(r"\b(?:R\d+|[A-Z]+\d*-\d+)\b")


def heading_of(part: str) -> str:
    """The heading a part stands under, as a lap spells it."""
    return f"## {HEADING}: {part}"


def parts_of(text: str) -> dict[str, list[str]]:
    """Each part's lines by its name, casefolded; empty with no such heading."""
    parts: dict[str, list[str]] = {}
    part: str | None = None
    prefix = f"{HEADING.casefold()}:"
    for line in text.splitlines():
        heading = _HEADING_LINE.match(line)
        if heading is not None:
            title = heading.group("text").strip().casefold()
            part = (
                title.removeprefix(prefix).strip() if title.startswith(prefix) else None
            )
            if part is not None:
                parts.setdefault(part, [])
        elif part is not None:
            parts[part].append(line)
    return parts


def standing_problems(text: str, place: tuple[int, int], where: str) -> list[str]:
    """What is missing from the section, for a lap of ours at ``(round, lap)``."""
    if place < STANDING_FROM:
        return []
    parts = parts_of(text)
    if not parts:
        return [
            f"{where}: no '## {HEADING}: …' section; a lap of ours from round "
            f"{STANDING_FROM[0]} lap {STANDING_FROM[1]} on carries one (TASKS R449)"
        ]
    problems: list[str] = []
    for name, why in PARTS:
        lines = parts.get(name.casefold(), [])
        statements = [line for line in lines if _STATEMENT.match(line)]
        if not statements:
            problems.append(
                f"{where}: no '{heading_of(name)}' with a statement under it: "
                f"{why} (TASKS R449); write 'none' where there is nothing"
            )
        if name in ITEM_PARTS:
            problems.extend(_unanswered(statements, where))
        if (
            name == "Open"
            and statements
            and not any(" ASK" in s[:9] for s in statements)
        ):
            problems.append(
                f"{where}: '{heading_of(name)}' asks for no agreement: an ASK there covers every "
                "item listed, every time (TASKS R449)"
            )
    return problems


def _unanswered(statements: list[str], where: str) -> list[str]:
    """Each statement that names an item and leaves one of the four answers out."""
    problems: list[str] = []
    for line in statements:
        found = _STATEMENT.match(line)
        if found is None or found.group("kind") == "ASK" or not _ID.search(line):
            continue
        missing = [word for word in ANSWERS if f"{word}: " not in line]
        if not missing and not _AGREED.search(line):
            missing = ["Agreed: yes, no or asked here"]
        if missing:
            problems.append(
                f"{where}: S{found.group('number')} names an open item and does not say "
                f"{', '.join(missing)} (TASKS R449)"
            )
    return problems


def our_open_items(tasks: str) -> list[str]:
    """The ids of our open and part-done rows, in the table's order."""
    return [m.group("id") for m in _OUR_OPEN_ROW.finditer(tasks)]


def their_open_items(peer: Path) -> list[str] | None:
    """The ids on the peer's list, or ``None`` when it cannot be read."""
    try:
        asked = subprocess.run(
            ["git", "-C", str(peer), "show", PEER_LIST],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if asked.returncode != 0:
        return None
    return [m.group("id") for m in _THEIR_ROW.finditer(asked.stdout)]


def missing_items(text: str, wanted: list[str]) -> list[str]:
    """The ids in ``wanted`` that neither *Pending* nor *Open* names."""
    parts = parts_of(text)
    named: set[str] = set()
    for name in ITEM_PARTS:
        named.update(_ID.findall("\n".join(parts.get(name.casefold(), []))))
    return [item for item in wanted if item not in named]


def release_problems(
    text: str, place: tuple[int, int], where: str, peer: Path
) -> list[str]:
    """What stops a lap's release: an open item, on either list, it does not name.

    Fails closed: a list that cannot be read, or that reads as empty, is not a list
    with nothing open.
    """
    if place < STANDING_FROM:
        return []
    ours = our_open_items((_REPO_ROOT / "TASKS.md").read_text(encoding="utf-8"))
    theirs = their_open_items(peer)
    problems: list[str] = []
    if not ours:
        problems.append(
            f"{where}: no open row could be read from TASKS.md (TASKS R449)"
        )
    if theirs is None:
        problems.append(
            f"{where}: the fork's open list was not read ({peer}, {PEER_LIST}), so the "
            "lap cannot be said to name every item on it (TASKS R449)"
        )
    for side, wanted in (("our TASKS.md", ours), ("the fork's list", theirs or [])):
        missing = missing_items(text, wanted)
        if missing:
            problems.append(
                f"{where}: open in {side} and not in '{HEADING}': "
                f"{', '.join(missing)} (TASKS R449)"
            )
    return problems


def skeleton_section(first: int) -> tuple[str, int]:
    """The section as `--emit` writes it, and the next free statement number."""
    lines: list[str] = []
    number = first
    for name, why in PARTS:
        lines.append(f"{heading_of(name)}\n\nS{number} NOTE: TODO: {why}.\n")
        number += 1
        if name == "Open":
            lines.append(
                f"S{number} ASK: For each item under Pending and Open: do you agree with "
                "where it is, who it is on and what closes it? Say *agreed*, or what you "
                "would change.\n  target: NEXT-ROUND\n"
            )
            number += 1
    return "\n".join(lines), number


def main(argv: list[str] | None = None) -> int:
    """Check one lap's section, every open item on both lists included."""
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("lap", type=Path)
    parser.add_argument("--peer", type=Path, required=True, help="a clone of the fork")
    args = parser.parse_args(argv)
    text = args.lap.read_text(encoding="utf-8")
    where = args.lap.name
    problems = standing_problems(text, STANDING_FROM, where)
    problems += release_problems(text, STANDING_FROM, where, args.peer)
    for problem in problems:
        print(f"  - {problem}")
    print(f"{where}: {len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
