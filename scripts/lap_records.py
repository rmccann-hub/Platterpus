"""What a lap of ours says of our records, beside the open items (TASKS R463).

The fork's checker asked these of its own laps before ours did, and ours asked things
that one did not (`cyanrip@f1866865:tools/items-delta.py`, read 2026-12-27). The owner,
that day: *"both sides to to align on lap/round testing, formatting, language, etc."*
So both sides ask all of them, and these are the ones that came from the fork:

* a **regard of the parity table** that is not settled is an open item, by its row;
* a row of ours that finished is in the **changelog** or the session log;
* every **ASK of the other side's newest lap** is answered, by its reference;
* every **living document** of ours that changed since our last lap is named, with
  what is still to do on our side (*Ours*) and on theirs (*Yours*);
* before a round's first lap of ours, both of our lists have been **read again**, each
  claim beside the code it rests on, and say for which round.

Everything here takes text and gives back problems; `scripts/lap_lists.py` reads the
text, at the commit that sent the lap or as it is now.
"""

from __future__ import annotations

import re
from typing import Final

from lap_standing import HEADING, ITEM_ID, ITEM_PARTS, statements_of

#: Where the parity table is, and the heading it stands under.
PARITY_PATH: Final[str] = "docs/eac-parity.md"
_PARITY_TABLE: Final[re.Pattern[str]] = re.compile(
    r"^### F3\..*?(?=^### |\Z)", re.M | re.S
)
#: Rows and columns that table has had since it was written: fewer means the reader
#: has lost it, and a table that cannot be read is not one with nothing unsettled.
_PARITY_ROWS: Final[int] = 30
_PARITY_COLUMNS: Final[int] = 7
_GRADE_COLUMN: Final[int] = 4
#: A grade that is behind, or true of one drive, rig or disc, or not shown yet. The
#: fork's words, unchanged, so that both sides read one table to one list.
_UNSETTLED: Final[re.Pattern[str]] = re.compile(
    r"\bbehind\b|\bno data\b|\buntested\b|\bnot proven\b|\bonce\b"
    r"|\bon this (?:drive|rig|disc)\b",
    re.I,
)
#: What a grade *was*, which says nothing of what it is.
_WAS: Final[re.Pattern[str]] = re.compile(r"\(was [^()]*(?:\([^()]*\)[^()]*)*\)")
_ROW_NAMED: Final[re.Pattern[str]] = re.compile(r"\brows? (\d+(?:(?:,? and |, )\d+)*)")

#: Where a finished row is written down for a reader.
LOGS: Final[tuple[str, ...]] = ("CHANGELOG.md", "docs/session-log.md")

#: What a reader is told about now. Left out: laps and other records, `TASKS.md`,
#: which the lap gives whole, the two logs, and what a script writes.
_LIVING: Final[re.Pattern[str]] = re.compile(
    r"(?:README|SECURITY|CLAUDE|PLANNING|DEPENDENCIES)\.md"
    r"|docs/(?!session-log|script-language|cyanrip-consumer-contract)[^/]+\.md"
    r"|docs/handshake/README\.md|\.claude/skills/.+\.md"
)
_ASK: Final[re.Pattern[str]] = re.compile(r"^S(\d+) ASK\b", re.M)
#: A statement of a lap of theirs, as a lap of ours cites it.
_CITED: Final[re.Pattern[str]] = re.compile(r"\bcyanrip:R\d+\.L\d+\.S\d+")
_PATH: Final[re.Pattern[str]] = re.compile(r"[\w./-]+")
_READ_AGAIN: Final[re.Pattern[str]] = re.compile(r"\bRead again for round (\d+)")


#: The first round whose laps ask that both lists were read again for it.
READ_FROM: Final[int] = 49


def unread_problems(round_: int, lists: dict[str, str], where: str) -> list[str]:
    """Each list of ours, by its path, that does not say it was read for this round."""
    unread = [
        path
        for path, text in lists.items()
        if str(round_) not in _READ_AGAIN.findall(text)
    ]
    if round_ < READ_FROM or not unread:
        return []
    return [
        f"{where}: not read again for this round: {', '.join(unread)}. Read each open "
        "item and each claim beside what it rests on, correct it, and only then write "
        f"'Read again for round {round_}' and the day in it (TASKS R463)"
    ]


def living_documents(changed: set[str]) -> list[str]:
    """The living documents among some paths, sorted."""
    return sorted(path for path in changed if _LIVING.fullmatch(path))


def unsettled_regards(parity: str) -> list[int] | None:
    """The rows of the parity table whose grade is not settled; ``None`` when the
    table could not be read."""
    table = _PARITY_TABLE.search(parity)
    rows = [
        [cell.strip() for cell in line.strip().strip("|").split(" | ")]
        for line in (table.group(0) if table else "").splitlines()
        if re.match(r"\| \d+ \| ", line)
    ]
    if len(rows) < _PARITY_ROWS or any(len(row) != _PARITY_COLUMNS for row in rows):
        return None
    return [
        int(row[0])
        for row in rows
        if _UNSETTLED.search(_WAS.sub("", row[_GRADE_COLUMN]))
    ]


def parity_problems(text: str, parity: str, where: str) -> list[str]:
    """Each regard that is not settled and has no `row N` under Pending or Open."""
    regards = unsettled_regards(parity)
    if regards is None:
        return [
            f"{where}: the parity table (Part F3 of {PARITY_PATH}) could not be read, "
            "so what is behind there cannot be asked for (TASKS R463)"
        ]
    said = "\n".join(line for part in ITEM_PARTS for line in statements_of(text, part))
    named = {
        int(number)
        for rows in _ROW_NAMED.finditer(said)
        for number in re.findall(r"\d+", rows.group(1))
    }
    missing = [str(n) for n in regards if n not in named]
    if not missing:
        return []
    return [
        f"{where}: the parity table grades these as behind, shown on one drive or disc "
        f"only, or not shown yet, and neither '{HEADING}: Pending' nor 'Open' has "
        f"`row` and the number: {', '.join(missing)} (TASKS R463)"
    ]


def unlogged_problems(finished: list[str], added: str, where: str) -> list[str]:
    """Each row of ours that finished and that no log line since our last lap names."""
    logged = set(ITEM_ID.findall(added))
    missing = [item for item in finished if item not in logged]
    if not missing:
        return []
    return [
        f"{where}: finished since our last lap, and in no line added since to "
        f"{' or '.join(LOGS)}: {', '.join(missing)} (TASKS R463)"
    ]


def unanswered_problems(text: str, name: str, theirs: str, where: str) -> list[str]:
    """Each ASK of the other side's newest lap that this one never cites."""
    found = re.fullmatch(r"round-(\d+)-lap-(\d+)\.md", name)
    if found is None:
        return [f"{where}: {name} is no lap of theirs to answer (TASKS R463)"]
    lap = f"cyanrip:R{int(found.group(1))}.L{int(found.group(2))}"
    cited = set(_CITED.findall(text))
    missing = [
        f"S{number}"
        for number in _ASK.findall(theirs)
        if f"{lap}.S{number}" not in cited
    ]
    if not missing:
        return []
    return [
        f"{where}: {name} asks, and no `re: {lap}.S…` here answers: "
        f"{', '.join(missing)} (TASKS R463)"
    ]


def undocumented_problems(text: str, changed: set[str], where: str) -> list[str]:
    """Each living document changed since our last lap and not under Documents.

    By its path, or by its file name where only one living document has that name.
    """
    said = "\n".join(statements_of(text, "Documents"))
    named = {word.rstrip(".") for word in _PATH.findall(said)}
    missing = []
    for path in living_documents(changed):
        name = path.rsplit("/", 1)[-1]
        names = (path,) if name == "README.md" else (path, name)
        if named.isdisjoint(names):
            missing.append(path)
    if not missing:
        return []
    return [
        f"{where}: changed since our last lap and not under '{HEADING}: Documents': "
        f"{', '.join(missing)} (TASKS R463)"
    ]
