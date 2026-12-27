"""A lap of ours, compared with both sides' lists of open items as it is sent.

`scripts/lap_standing.py` reads the lap alone; this reads it beside our `TASKS.md`,
the fork's `docs/OPEN-ITEMS.md`, our last sent lap and the fork's last one, and says
what it leaves out (TASKS R449, R460), with what `lap_records.py` asks of our records
and `peer_reader.py` of the fork's own reader (R463). `handshake.py --announce` asks it before a lap
is sent, and `tests/test_lap_lists.py` asks what needs no clone of the fork
(:func:`our_side_problems`) of every sent lap again, in CI, at the commit that sent
it, so a lap marked as sent by hand is held to it too.

**Fails closed.** A list that cannot be read, that reads as empty, or that is not the
one on the fork's branch now, is not a list with nothing open.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Final

from lap_records import (
    LOGS,
    PARITY_PATH,
    parity_problems,
    unanswered_problems,
    undocumented_problems,
    unlogged_problems,
    unread_problems,
)
from lap_standing import (
    CHECKS,
    ENFORCED_FROM,
    HEADING,
    ITEM_ID,
    ITEM_PARTS,
    STANDING_FROM,
    heading_of,
    is_ask,
    statements_of,
)

_REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[1]

#: The fork's branch of record, and its open list there.
PEER_BRANCH: Final[str] = "platterpus-fork"
PEER_LIST: Final[str] = f"origin/{PEER_BRANCH}:docs/OPEN-ITEMS.md"

#: A row of our table. Any mark that is not `x` is open: until 2026-12-27 only `[ ]`
#: and `[~]` counted, and R230, `[?]`, waiting to be decided, was asked of no lap.
_OUR_ROW: Final[re.Pattern[str]] = re.compile(
    r"^\| (?P<id>R\d+) \| (?:\[(?P<mark>.)\])?", re.M
)
_THEIR_ROW: Final[re.Pattern[str]] = re.compile(r"^\| (?P<id>[A-Z]+\d*-\d+) \| ", re.M)
_LAP_NAME: Final[re.Pattern[str]] = re.compile(r"round-(\d+)-lap-(\d+)\.md")
_SENT: Final[re.Pattern[str]] = re.compile(r"^HANDSHAKE-READY-TO-READ: yes\b", re.M)
_DOCUMENTS: Final[re.Pattern[str]] = re.compile(r"\bDocuments: (?P<said>.+)$")
_PATH: Final[re.Pattern[str]] = re.compile(r"`(?P<path>[\w./-]+(?:/|\.\w+))`")
#: A line of the skeleton that nobody has written yet, wherever it stands.
_TODO: Final[re.Pattern[str]] = re.compile(r"^S\d+ [A-Z]+(?: [a-z]+)?: .*\bTODO: ")
#: "None", in either of the ways a statement says it.
_NONE: Final[re.Pattern[str]] = re.compile(r"\bnone\b", re.I)


def git(repo: Path, *args: str) -> str | None:
    """What git printed, or ``None`` when it could not be asked."""
    try:
        asked = subprocess.run(
            ["git", "-C", str(repo), *args],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return asked.stdout if asked.returncode == 0 else None


def place_of(name: str) -> tuple[int, int] | None:
    """``(round, lap)`` of a lap's file name, or ``None`` for another file."""
    found = _LAP_NAME.fullmatch(name)
    return (int(found.group(1)), int(found.group(2))) if found else None


def our_rows(tasks: str) -> dict[str, bool]:
    """Every row of our table, and whether it is done, in the table's order."""
    return {m.group("id"): m.group("mark") == "x" for m in _OUR_ROW.finditer(tasks)}


def our_open_items(tasks: str) -> list[str]:
    """The ids of our rows that are not done: open, part done or to be decided."""
    return [item for item, done in our_rows(tasks).items() if not done]


def their_open_items(peer: Path) -> list[str] | None:
    """The ids on the peer's list, or ``None`` when it cannot be read."""
    text = git(peer, "show", PEER_LIST)
    if text is None:
        return None
    return [m.group("id") for m in _THEIR_ROW.finditer(text)]


def stale_clone_problem(peer: Path, where: str) -> str | None:
    """Why the clone's copy of the fork's branch cannot be relied on, if it cannot."""
    here = (git(peer, "rev-parse", f"origin/{PEER_BRANCH}") or "").strip()
    asked = git(peer, "ls-remote", "--exit-code", "origin", f"refs/heads/{PEER_BRANCH}")
    there = (asked or "").split("\t")[0].strip()
    if here and here == there:
        return None
    fix = f"git -C {peer} fetch origin {PEER_BRANCH}"
    if not here or not there:
        return (
            f"{where}: the fork's branch could not be asked whether its list here is the "
            f"newest; run `{fix}` (TASKS R460)"
        )
    return (
        f"{where}: the fork's list here is of {here[:8]}, and its branch is at "
        f"{there[:8]}; run `{fix}`, then read what moved (TASKS R460)"
    )


def named_under(text: str, *names: str) -> set[str]:
    """Every item id the statements under these parts name on their first line."""
    lines = [line for name in names for line in statements_of(text, name)]
    return set(ITEM_ID.findall("\n".join(lines)))


def missing_items(text: str, wanted: list[str]) -> list[str]:
    """The ids in ``wanted`` that neither *Pending* nor *Open* names."""
    named = named_under(text, *ITEM_PARTS)
    return [item for item in wanted if item not in named]


def last_sent(folder: str, place: tuple[int, int]) -> Path | None:
    """The newest released lap before ``place`` in one of the two lap folders."""
    sent = [
        (at, path)
        for path in (_REPO_ROOT / "docs" / "handshake" / folder).glob("round-*.md")
        if (at := place_of(path.name)) is not None
        and at < place
        and _SENT.search(path.read_text(encoding="utf-8", errors="replace"))
    ]
    return max(sent)[1] if sent else None


def commit_of(lap: Path) -> str | None:
    """The commit that last changed a lap, which for a sent one is the one that
    sent it; ``None`` when it is in no commit."""
    path = lap.relative_to(_REPO_ROOT).as_posix()
    commit = git(_REPO_ROOT, "log", "-1", "--format=%H", "--", path)
    return (commit or "").strip() or None


def our_side_problems(
    text: str, place: tuple[int, int], where: str, at: str | None = None
) -> list[str]:
    """What the lap leaves out of our own list, read at commit ``at`` or as it is now."""
    if place < STANDING_FROM:
        return []
    tasks = _as_of(at, "TASKS.md")
    ours = our_open_items(tasks)
    if not ours:
        return [f"{where}: no open row could be read from TASKS.md (TASKS R449)"]
    problems = _left_out(text, "our TASKS.md", ours, where)
    if place < ENFORCED_FROM:
        return problems
    problems += _rowless(text, set(our_rows(tasks)), where)
    parity = _as_of(at, PARITY_PATH)
    problems += parity_problems(text, parity, where)
    lists = {"TASKS.md": tasks, PARITY_PATH: parity}
    problems += unread_problems(place[0], lists, where)
    theirs = last_sent("inbound", place)
    if theirs is not None:
        asked = theirs.read_text(encoding="utf-8", errors="replace")
        problems += unanswered_problems(text, theirs.name, asked, where)
    since = sent_at(place)
    before = our_rows(git(_REPO_ROOT, "show", f"{since}:TASKS.md") or "")
    span = [since or "", *([at] if at else [])]
    changed = git(_REPO_ROOT, "diff", "--name-only", *span)
    logged = git(_REPO_ROOT, "diff", "--unified=0", *span, "--", *LOGS)
    if since is None or not before or changed is None or logged is None:
        problems.append(
            f"{where}: TASKS.md as our last lap was sent could not be read, so what is "
            "new or finished since cannot be checked (TASKS R460)"
        )
        return problems
    now = our_rows(tasks)
    paths = set(changed.split("\n"))
    added = "\n".join(line for line in logged.splitlines() if line.startswith("+"))
    problems += moved_problems(text, before, now, where)
    problems += unlogged_problems(finished_since(before, now), added, where)
    problems += undocumented_problems(text, paths, where)
    return problems + document_problems(text, paths, where)


def _as_of(at: str | None, path: str) -> str:
    """A file of ours at commit ``at``, or as it is now; empty where it is not."""
    if at is not None:
        return git(_REPO_ROOT, "show", f"{at}:{path}") or ""
    here = _REPO_ROOT / path
    return here.read_text(encoding="utf-8") if here.is_file() else ""


def sent_at(place: tuple[int, int]) -> str | None:
    """The commit that sent our last lap before ``place``."""
    last = last_sent("outbound", place)
    return commit_of(last) if last else None


def _left_out(text: str, side: str, wanted: list[str], where: str) -> list[str]:
    missing = missing_items(text, wanted)
    if not missing:
        return []
    return [
        f"{where}: open in {side} and not in '{HEADING}': "
        f"{', '.join(missing)} (TASKS R449)"
    ]


def _rowless(text: str, rows: set[str], where: str) -> list[str]:
    """A statement about items that names none, or an id of ours that is no row."""
    problems: list[str] = []
    for part in ("New", *ITEM_PARTS):
        for line in statements_of(text, part):
            if is_ask(line):
                continue
            ids = set(ITEM_ID.findall(line))
            unknown = sorted(i for i in ids if i.startswith("R") and i not in rows)
            if not ids and not _NONE.search(line):
                problems.append(
                    f"{where}: {line.split()[0]} under '{heading_of(part)}' names no "
                    "item: give what it is about a row, or say none (TASKS R460)"
                )
            if unknown:
                problems.append(
                    f"{where}: {', '.join(unknown)} under '{heading_of(part)}' is no row "
                    "of TASKS.md (TASKS R460)"
                )
    return problems


def finished_since(before: dict[str, bool], now: dict[str, bool]) -> list[str]:
    """Our rows done since, and any that was open and is no longer a row at all."""
    done = [i for i, finished in now.items() if finished and not before.get(i, False)]
    return done + [i for i, was in before.items() if not was and i not in now]


def moved_problems(
    text: str, before: dict[str, bool], now: dict[str, bool], where: str
) -> list[str]:
    """Our rows opened, and finished, since our last lap that this one does not say."""
    opened = [item for item in now if item not in before]
    return _unsaid(text, "New", opened, where) + _unsaid(
        text, "Closed", finished_since(before, now), where
    )


def _unsaid(text: str, part: str, items: list[str], where: str) -> list[str]:
    named = named_under(text, part)
    left_out = [item for item in items if item not in named]
    if not left_out:
        return []
    return [
        f"{where}: since our last lap and not under '{heading_of(part)}': "
        f"{', '.join(left_out)} (TASKS R460)"
    ]


def closed_by_them_problems(
    text: str, place: tuple[int, int], where: str, peer: Path, now: list[str]
) -> list[str]:
    """Each row that left the fork's list since our last lap, and is not in Closed.

    Their list then is the newest one on their branch at the time our lap was sent.
    """
    since = sent_at(place)
    when = git(_REPO_ROOT, "log", "-1", "--format=%cI", since) if since else None
    then = f"--before={when.strip()}" if when else ""
    ref = f"origin/{PEER_BRANCH}"
    tip = git(peer, "rev-list", "-1", then, ref) if then else None
    path = PEER_LIST.partition(":")[2]
    was = git(peer, "show", f"{tip.strip()}:{path}") if tip and tip.strip() else None
    if was is None:
        return [
            f"{where}: the fork's list as our last lap was sent could not be read, so "
            "what it has closed since cannot be checked (TASKS R463)"
        ]
    gone = [m.group("id") for m in _THEIR_ROW.finditer(was) if m.group("id") not in now]
    return _unsaid(text, "Closed", gone, where)


def document_problems(text: str, changed: set[str], where: str) -> list[str]:
    """A closed item of ours whose statement does not say which documents changed.

    A path given must be one that did change since our last lap: what is wanted is
    the change, not the promise. `TASKS.md` alone is no answer, because closing the
    row changed it.
    """
    problems: list[str] = []
    for line in statements_of(text, "Closed"):
        if not any(item.startswith("R") for item in ITEM_ID.findall(line)):
            continue
        number = line.split()[0]
        found = _DOCUMENTS.search(line)
        said = found.group("said") if found else ""
        paths = [p for p in _PATH.findall(said) if p != "TASKS.md"]
        if not paths and not said.casefold().startswith("none"):
            problems.append(
                f"{where}: {number} closes an item and does not say `Documents: ` with "
                "the path of each one changed for it, or none and why (TASKS R460)"
            )
        unchanged = [
            p
            for p in paths
            if p not in changed
            and not (p.endswith("/") and any(c.startswith(p) for c in changed))
        ]
        if unchanged:
            problems.append(
                f"{where}: {number} names as changed what has not changed since our last "
                f"lap: {', '.join(unchanged)} (TASKS R460)"
            )
    return problems


def left_out_by_them(place: tuple[int, int]) -> tuple[str, list[str]] | None:
    """The fork's last lap before ``place``, and our rows it left out.

    Ours only, and only those open both when our lap before it was sent and now: it
    could not know of a later one, and need not list one closed since. ``None``
    where there is no such pair of laps to compare.
    """
    theirs = last_sent("inbound", place)
    at = place_of(theirs.name) if theirs else None
    ours = last_sent("outbound", at) if at else None
    since = commit_of(ours) if ours else None
    if theirs is None or since is None:
        return None
    was = our_open_items(git(_REPO_ROOT, "show", f"{since}:TASKS.md") or "")
    now = our_open_items((_REPO_ROOT / "TASKS.md").read_text(encoding="utf-8"))
    named = set(ITEM_ID.findall(theirs.read_text(encoding="utf-8", errors="replace")))
    return theirs.name, [i for i in was if i in now and i not in named]


def release_problems(
    text: str, place: tuple[int, int], where: str, peer: Path
) -> list[str]:
    """What stops a lap's release: whatever it leaves out of either side's list."""
    if place < STANDING_FROM:
        return []
    problems = our_side_problems(text, place, where)
    theirs = their_open_items(peer)
    if theirs is None:
        problems.append(
            f"{where}: the fork's open list was not read ({peer}, {PEER_LIST}), so the "
            "lap cannot be said to name every item on it (TASKS R449)"
        )
    problems += _left_out(text, "the fork's list", theirs or [], where)
    if place < ENFORCED_FROM:
        return problems
    if theirs is not None:
        problems += closed_by_them_problems(text, place, where, peer, theirs)
    stale = stale_clone_problem(peer, where)
    problems += [stale] if stale else []
    documents = "\n".join(statements_of(text, "Documents"))
    unnamed = [name for name, _what in CHECKS if f"`{name}`" not in documents]
    if unnamed:
        problems.append(
            f"{where}: '{heading_of('Documents')}' does not name the check "
            f"{', '.join(unnamed)}, so the other side is not asked for it (TASKS R460)"
        )
    left = [line.split()[0] for line in text.splitlines() if _TODO.match(line)]
    if left:
        problems.append(f"{where}: a TODO is left in {', '.join(left)} (TASKS R460)")
    behind = left_out_by_them(place)
    if behind is not None:
        told = named_under(text, "Documents")
        untold = [item for item in behind[1] if item not in told]
        if untold:
            problems.append(
                f"{where}: {behind[0]} left out {', '.join(untold)}, and "
                f"'{heading_of('Documents')}' does not tell them so (TASKS R460)"
            )
    return problems
