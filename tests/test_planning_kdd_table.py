"""``PLANNING.md`` §8's KDD status table must name every KDD, once, as its heading does.

**Why this exists.** §8 is fifty-odd decisions, and a reader who opens it to learn
whether a decision still holds had to read the decision, its amendments and every
later KDD that might have replaced it: KDD-15's heading still says the drive setup
wizard writes the old ripper's config file, which nothing has written since KDD-18,
and only the note under the heading says so. TASKS R234 put a
table at the head of §8 that gives each KDD's status (in force, amended or
superseded) and what changed it, read from the bodies on 2026-12-20.

A table like that goes wrong by omission: the next KDD is added below and the table
never hears of it, or a heading is reworded and its row keeps the old words. Both
are invisible in a diff of either half alone, so this file holds the two halves to
each other. It cannot judge whether a status is RIGHT; that is a reading of the
decision, and the table's own paragraph says when it was made.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Final

_PLANNING: Final[Path] = Path(__file__).resolve().parents[1] / "PLANNING.md"

#: The three statuses the table's paragraph defines, and nothing else.
_STATUSES: Final[frozenset[str]] = frozenset({"in force", "amended", "superseded"})

#: A KDD heading in §8: its number and its title, as written.
_HEADING: Final[re.Pattern[str]] = re.compile(
    r"^### KDD-(\d{2,3}) — (.+)$", re.MULTILINE
)

#: A row of the status table: number, title, status, what changed it.
_ROW: Final[re.Pattern[str]] = re.compile(
    r"^\| KDD-(?P<num>\d{2,3}) \| (?P<title>.+?) \| (?P<status>[a-z ]+) \| (?P<by>.+) \|$",
    re.MULTILINE,
)

#: A KDD named in a row's last cell.
_NAMED: Final[re.Pattern[str]] = re.compile(r"\bKDD-(\d{2,3})\b")


def _section_8() -> str:
    """§8, sliced by its heading and §9's, so a new KDD cannot move the window."""
    text = _PLANNING.read_text(encoding="utf-8")
    start = text.index("\n## 8. ")
    end = text.index("\n## 9. ", start)
    return text[start:end]


def _table(section: str) -> str:
    """The *KDD status* table: from its heading to the first KDD heading."""
    start = section.index("\n### KDD status\n")
    end = section.index("\n### KDD-", start)
    return section[start:end]


def _headings() -> dict[int, str]:
    return {int(n): title for n, title in _HEADING.findall(_section_8())}


def _rows() -> list[re.Match[str]]:
    return list(_ROW.finditer(_table(_section_8())))


def test_the_table_names_every_kdd_heading_exactly_once() -> None:
    headings = _headings()
    numbers = [int(row.group("num")) for row in _rows()]
    # FLOORS: a heading pattern or a row pattern that stopped matching would make
    # "nothing is missing" true of nothing. §8 held 52 KDDs when the table was made.
    assert len(headings) >= 52, f"only {len(headings)} KDD headings found in §8"
    assert len(numbers) >= 52, f"only {len(numbers)} rows parsed from the KDD table"

    twice = sorted({n for n in numbers if numbers.count(n) > 1})
    assert not twice, f"the KDD table names these more than once: {twice}"
    missing = sorted(set(headings) - set(numbers))
    assert not missing, (
        f"§8 has headings the KDD table does not name: {missing}. Add a row for "
        "each, with its status read from the decision."
    )
    extra = sorted(set(numbers) - set(headings))
    assert not extra, f"the KDD table names KDDs §8 has no heading for: {extra}"
    assert numbers == sorted(numbers), "the KDD table is out of order"


def test_each_row_carries_its_heading_word_for_word() -> None:
    headings = _headings()
    differ = [
        f"KDD-{row.group('num')}: the table says {row.group('title')!r}, "
        f"the heading {headings[int(row.group('num'))]!r}"
        for row in _rows()
        if int(row.group("num")) in headings
        and row.group("title") != headings[int(row.group("num"))]
    ]
    assert not differ, "rows whose title is not the heading's:\n  " + "\n  ".join(
        differ
    )


def test_each_status_is_one_the_table_defines_and_says_what_changed_it() -> None:
    """In force names nothing; amended and superseded name what changed them."""
    headings = _headings()
    problems: list[str] = []
    counted = dict.fromkeys(_STATUSES, 0)
    for row in _rows():
        where, status, by = (
            f"KDD-{row.group('num')}",
            row.group("status"),
            row.group("by"),
        )
        if status not in _STATUSES:
            problems.append(f"{where}: {status!r} is not one of {sorted(_STATUSES)}")
            continue
        counted[status] += 1
        named = {int(n) for n in _NAMED.findall(by)}
        unknown = sorted(n for n in named if n not in headings)
        if unknown:
            problems.append(f"{where} names KDDs §8 does not have: {unknown}")
        if status == "in force" and not by.startswith("—"):
            problems.append(f"{where} is in force, so its last cell starts with —")
        if status == "superseded" and not named:
            problems.append(f"{where} is superseded and names no KDD that replaced it")
        if status == "amended" and not (named or by.startswith("its own")):
            problems.append(
                f"{where} is amended and names neither a KDD nor its own amendment"
            )
    assert not problems, "\n  ".join(["KDD table rows that do not hold:", *problems])
    # Every status in use, or the definitions above are not being tested at all.
    assert all(counted.values()), f"a status no row uses: {counted}"
