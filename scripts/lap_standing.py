"""Every lap of ours says where everything stands, and asks the other side to agree.

**Why.** The owner, 2026-12-26: does a lap, *"in addition to saying what to do and
questions, make sure that both sides update documentation, landmarks, whats open,
closed, pending, why, on whom, etc?"* It did not. Then: *"every lap should check
for open items, where they are, who is responcible, and how we close them, and get
an agreement from the other side, every time, for all open items."* And on
2026-12-27: *"enforce all on our end (and add anything we can that is not enforced
yet) we can, and make sure laps ask they be enforced on the other end as well"*
(TASKS R449, R460). And: *"both sides to to align on lap/round testing, formatting,
language, etc."* (R463), so the parts and the checks here are both sides' together.

So a lap of ours carries the parts of :data:`PARTS`, each a heading of its own,
`## Where everything stands: Open` and so on, over at least one statement (the lap
language both checkers read has `## ` headings and no smaller ones). Under *Pending*
and *Open* each statement names the items it is about and answers four questions,
:data:`ANSWERS`. :data:`CHECKS` is every check there is, by the name a lap calls it.

**Which file asks what.** This one and `scripts/lap_sections.py` read the lap alone,
so `handshake.py --check` asks them of every lap for ever. `scripts/lap_lists.py`
compares the lap with both sides' lists and `scripts/lap_records.py` with our records,
as it is sent: a sent lap is not answerable to what opened after it.

What neither can check is that an answer is true, or that the other side agrees:
`Agreed:` says what is known, and the lap that answers it is the agreement.

    python3 scripts/lap_standing.py docs/handshake/outbound/<lap>.md --peer <clone>

One command for everything that would stop its sending: `handshake.py --check <lap>`,
then this.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from typing import Final

#: The first lap of ours held to it. Sent laps are never edited (protocol §4a).
STANDING_FROM: Final[tuple[int, int]] = (47, 6)

#: The first held to what R460 and R463 added.
ENFORCED_FROM: Final[tuple[int, int]] = (48, 6)

#: What each part's heading begins with, compared without regard to case.
HEADING: Final[str] = "Where everything stands"

#: The parts whose statements are about items, so each answers :data:`ANSWERS`.
ITEM_PARTS: Final[tuple[str, ...]] = ("Pending", "Open")

#: Each part's heading, and what the skeleton says goes there.
PARTS: Final[tuple[tuple[str, str], ...]] = (
    ("Landmarks", "what was reached since our last lap, when, and what is next"),
    (
        "Closed",
        "each item closed since our last lap, by id, what closed it, and "
        "`Documents:` with the path of each document changed for it, or none and why",
    ),
    ("New", "each item found since our last lap, by id, already a row of its list"),
    ("Pending", "each item built and waiting to be seen"),
    ("Open", "each item not built or not decided, and the ASK to agree to all of them"),
    (
        "Documents",
        "*Ours:* each living document changed since our last lap, by path, and what is "
        "still to do; *Yours:* what is still to do on the other side",
    ),
)

#: The parts a lap before :data:`ENFORCED_FROM` need not have.
_LATER_PARTS: Final[frozenset[str]] = frozenset({"New"})

#: Each part that must ask, what it must ask, and the words the skeleton asks it in.
ASKS: Final[dict[str, tuple[str, str]]] = {
    "Open": (
        "asks for no agreement: an ASK there covers every item listed",
        "For each item under Pending and Open: do you agree with where it is, who it "
        "is on and what closes it? Say *agreed*, or what you would change, close or add.",
    ),
    "Documents": (
        "does not ask the other side to bring its documents and its list `up to date` "
        "and to have its own tool `enforce` the same",
        "Bring your documents and your list up to date for each item closed or found on "
        "your side, and name them. And does your own tool enforce each check above on a "
        "lap of yours? Name its file and line, and say when any other will be.",
    ),
}

#: The words an ASK of a part must hold, where being an ASK is not enough.
_ASK_WORDS: Final[dict[str, tuple[str, ...]]] = {"Documents": ("up to date", "enforce")}

#: Every check, by the name a lap calls it. `scripts/lap_lists.py` holds a lap to
#: naming each, so the other side is asked about all of them and not a selection.
CHECKS: Final[tuple[tuple[str, str], ...]] = (
    ("every-item", "every item open on either side's list is under Pending or Open"),
    ("four-answers", "each says where it is, on whom, what closes it and if agreed"),
    ("on-whom", "the one it is on is a side, an owner, upstream or GitHub, by name"),
    ("a-row-each", "each item there is a row of a list: what is found becomes a row"),
    ("new", "each item opened since the sender's last lap is under New"),
    (
        "closed",
        "each one finished on either list since is under Closed, ours with the "
        "documents changed for it",
    ),
    ("logged", "each row of ours finished since is in the changelog or session log"),
    ("parity", "each regard of the parity table not settled is there by its `row`"),
    (
        "read-again",
        "from round 49, both lists were read again for the round and say so",
    ),
    ("raised", "each FINDING and ASK of the lap is there too, by its number"),
    ("answered", "each ASK of the other side's newest lap is cited by an answer"),
    ("documents", "each living document changed since is named, *Ours* and *Yours*"),
    ("agreement", "the other side is asked to agree to every item"),
    ("fresh", "the other side's list is read from its branch as it is at the sending"),
    ("read-back", "an item the other side's last lap left out is named to it"),
    ("corrected", "each thing an earlier lap had wrong is a CORRECT, or none is said"),
    ("sent-by", "the line that sends it gives the day and its owner's own words"),
    ("ending", "Diagnostics D1 to D8 end it, after a Round summary where it says GO"),
    (
        "their-reader",
        "the other side's own checkers, of a lap's language and of "
        "personal details, find nothing in it",
    ),
    ("enforced", "the other side is asked to enforce each of these on its own laps"),
)

#: What a statement about an item says, each as `Word: …`.
ANSWERS: Final[tuple[str, ...]] = ("Where", "On", "Closes when", "Agreed")

_HEADING_LINE: Final[re.Pattern[str]] = re.compile(r"^#{2,6}[ \t]+(?P<text>\S.*)$")
_STATEMENT: Final[re.Pattern[str]] = re.compile(r"^S(?P<number>\d+) (?P<kind>[A-Z]+)")
_AGREED: Final[re.Pattern[str]] = re.compile(r"\bAgreed: (?:yes|no|asked here)\b")
_ON: Final[re.Pattern[str]] = re.compile(
    r"\bOn: (?:us|you|both|neither|our owner|your owner|upstream|GitHub)\b"
)

_SIDE: Final[re.Pattern[str]] = re.compile(r"\b(?:Ours|Yours)\b")

#: An item's id, as either side writes one.
ITEM_ID: Final[re.Pattern[str]] = re.compile(r"\b(?:R\d+|[A-Z]+\d*-\d+)\b")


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


def statements_of(text: str, part: str) -> list[str]:
    """The statements under a part, each by its first line."""
    lines = parts_of(text).get(part.casefold(), [])
    return [line for line in lines if _STATEMENT.match(line)]


def is_ask(statement: str) -> bool:
    """Whether a statement asks: only that obliges the other side to answer."""
    found = _STATEMENT.match(statement)
    return found is not None and found.group("kind") == "ASK"


def standing_problems(text: str, place: tuple[int, int], where: str) -> list[str]:
    """What is missing from the section, for a lap of ours at ``(round, lap)``."""
    if place < STANDING_FROM:
        return []
    if not parts_of(text):
        return [
            f"{where}: no '## {HEADING}: …' section; a lap of ours from round "
            f"{STANDING_FROM[0]} lap {STANDING_FROM[1]} on carries one (TASKS R449)"
        ]
    problems: list[str] = []
    for name, why in PARTS:
        if name in _LATER_PARTS and place < ENFORCED_FROM:
            continue
        statements = statements_of(text, name)
        if not statements:
            problems.append(
                f"{where}: no '{heading_of(name)}' with a statement under it: "
                f"{why} (TASKS R449); write 'none' where there is nothing"
            )
        if name in ITEM_PARTS:
            problems.extend(_unanswered(statements, place, where))
        asks = name in ASKS and (name == "Open" or place >= ENFORCED_FROM)
        words = _ASK_WORDS.get(name, ())
        asked = any(is_ask(s) and all(w in s for w in words) for s in statements)
        if asks and statements and not asked:
            problems.append(
                f"{where}: '{heading_of(name)}' {ASKS[name][0]}, every time (TASKS R449)"
            )
    if place >= ENFORCED_FROM:
        said = "\n".join(statements_of(text, "Documents"))
        problems.extend(
            f"{where}: '{heading_of('Documents')}' does not say `{side}`: what is up to "
            "date on that side and what is still to do (TASKS R463)"
            for side in ("Ours", "Yours")
            if said and side not in _SIDE.findall(said)
        )
    return problems


def _unanswered(statements: list[str], place: tuple[int, int], where: str) -> list[str]:
    """Each statement that names an item and leaves one of the four answers out."""
    problems: list[str] = []
    for line in statements:
        found = _STATEMENT.match(line)
        if found is None or is_ask(line) or not ITEM_ID.search(line):
            continue
        missing = [word for word in ANSWERS if f"{word}: " not in line]
        if not missing and not _AGREED.search(line):
            missing = ["Agreed: yes, no or asked here"]
        if not missing and place >= ENFORCED_FROM and not _ON.search(line):
            missing = [
                "On: us, you, both, neither, our owner, your owner, upstream or GitHub"
            ]
        if missing:
            problems.append(
                f"{where}: S{found.group('number')} names an open item and does not say "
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
        if name == "Documents":
            # Written from the table and not a TODO: it is the same in every lap.
            checks = "; ".join(f"`{check}`, {what}" for check, what in CHECKS)
            lines.append(
                f"S{number} NOTE: Our tool refuses a lap of ours unless: {checks}.\n"
            )
            number += 1
        if name in ASKS:
            lines.append(f"S{number} ASK: {ASKS[name][1]}\n  target: NEXT-ROUND\n")
            number += 1
    return "\n".join(lines), number


def main(argv: list[str] | None = None) -> int:
    """Check one lap's section, every open item on both lists included."""
    from lap_lists import place_of, release_problems
    from lap_sections import section_problems
    from peer_reader import reader_problems

    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("lap", type=Path)
    parser.add_argument("--peer", type=Path, required=True, help="a clone of the fork")
    args = parser.parse_args(argv)
    text = args.lap.read_text(encoding="utf-8")
    where = args.lap.name
    place = place_of(where) or ENFORCED_FROM
    problems = standing_problems(text, place, where)
    problems += section_problems(text, place, where)
    problems += release_problems(text, place, where, args.peer)
    if place >= ENFORCED_FROM:
        problems += reader_problems(args.lap.resolve(), args.peer)
    for problem in problems:
        print(f"  - {problem}")
    print(f"{where}: {len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
