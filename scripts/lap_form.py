"""A lap is laid out as the format both sides share says, on either side's laps.

**Why.** The owner, 2026-12-27: *"both sides to to align on lap/round testing,
formatting, language, etc."* (TASKS R463). `lap-format.md`, from the fork's round 48
lap 5, is that one form for both trees. This is our own reading of it, since *"each side
builds that check itself, so that two readings of one text can disagree"*; theirs is
`tools/lap-form.py`. Every name and limit is read from the text's own tables, never
listed here. It is a draft beside the laps until version 15 of the shared texts lands.
`--check` asks it of every lap of ours from :data:`FORM_FROM`, `take_in_lap.py` of theirs.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Final

_DOCS: Final[Path] = Path(__file__).resolve().parents[1] / "docs"

#: The first lap of ours held to it. Sent laps are never edited (protocol §4a).
FORM_FROM: Final[tuple[int, int]] = (48, 6)

#: Where the text is: the shared path, or its draft until both trees hold it.
_PLACES: Final[tuple[str, ...]] = (
    "lap-format.md",
    "handshake/draft-shared-v15/lap-format.md",
)

#: Fewer than these read from the text means the text was not read.
_FEWEST: Final[dict[str, int]] = {
    **{"fields": 35, "sections": 15, "parties": 8, "keys": 8, "summary": 7},
    "checks": 16,
}

_FIELD: Final[re.Pattern[str]] = re.compile(r"^(?P<name>[A-Z][A-Z-]+): ?(?P<value>.*)$")
_STATEMENT: Final[re.Pattern[str]] = re.compile(
    r"^S(?P<number>\d+) (?P<kind>[A-Z]+)(?: [a-z]+)?: (?P<said>.*)$"
)
_CODE: Final[re.Pattern[str]] = re.compile(r"`([^`]+)`")
_LIMIT: Final[re.Pattern[str]] = re.compile(r"\bin at most (\d+) words\b")
#: `S7`, or `S16 to S27`: a statement of this lap. `your S7` is one of the reader's.
_NAMED: Final[re.Pattern[str]] = re.compile(
    r"(?<!your )(?<![\w.])S(?P<first>\d+)(?: to S(?P<last>\d+))?\b"
)
#: The headings of the protocol's short reading lap (§6d), in place of the run's own.
_SHORT_LAP: Final[frozenset[str]] = frozenset(
    {"The run", "Close conditions", "Verdict"}
)


@dataclass(frozen=True)
class LapFormat:
    """What the shared text asks of a lap's form, as its tables give it."""

    fields: tuple[tuple[str, str], ...]  # each in order, and when it is due
    sections: tuple[tuple[str | None, str], ...]  # None: the lap's own subjects
    parties: tuple[str, ...]  # what the answer to `On:` may open with
    keys: tuple[str, ...]  # `D1 Instructions` to `D8 Questions`
    summary: tuple[str, ...]  # the Round summary's headings
    words: int  # the most one statement may have
    checks: tuple[str, ...]  # the name of each check that refuses a lap


@dataclass(frozen=True)
class Statement:
    """One statement of a lap; ``said`` is its first line."""

    number: int
    kind: str
    said: str


def _table(text: str, *header: str) -> list[list[str]]:
    """The rows of the first table whose header row begins with these cells."""
    rows: list[list[str]] = []
    inside = False
    for line in text.splitlines():
        cells = [cell.strip() for cell in line.strip().strip("|").split(" | ")]
        if not line.startswith("|"):
            if inside:
                break
        elif inside:
            rows.append(cells)
        else:
            inside = cells[: len(header)] == list(header)
    return [row for row in rows if not row[0].startswith("--")]


def read_format(text: str) -> LapFormat | None:
    """The format's own tables, or ``None`` when they could not be read whole."""
    headings = {
        row[0].strip("`"): row
        for row in _table(text, "Heading", "When")
        if len(row) > 2
    }
    answers = {row[0]: row[-1] for row in _table(text, "Answer")}
    limit = _LIMIT.search(text)
    found = LapFormat(
        fields=tuple(
            (row[0].strip("`"), row[1])
            for row in _table(text, "Field", "When")
            if len(row) > 1
        ),
        sections=tuple(
            (None if name.startswith("*") else name, row[1])
            for name, row in headings.items()
        ),
        parties=tuple(_CODE.findall(answers.get("`On:`", ""))),
        keys=tuple(
            key
            for key in _CODE.findall(headings.get("Diagnostics", [""])[-1])
            if key.startswith("D")
        ),
        summary=tuple(_CODE.findall(headings.get("Round summary", [""])[-1])),
        words=int(limit.group(1)) if limit else 0,
        checks=tuple(row[0].strip("`") for row in _table(text, "Check")),
    )
    whole = all(len(getattr(found, name)) >= n for name, n in _FEWEST.items())
    return found if whole and found.words > 0 else None


def the_format() -> LapFormat | None:
    """The shared text as our tree holds it."""
    held = [path for p in _PLACES if (path := _DOCS / p).is_file()]
    return read_format(held[0].read_text(encoding="utf-8")) if held else None


def statements_in(lines: list[str]) -> list[Statement]:
    """The statements among some lines of a lap."""
    return [
        Statement(int(m.group("number")), m.group("kind"), m.group("said"))
        for m in map(_STATEMENT.match, lines)
        if m is not None
    ]


def numbers_named(said: str) -> set[int]:
    """Every statement of the lap itself that some words name, `S3 to S9` whole."""
    named: set[int] = set()
    for found in _NAMED.finditer(said):
        first = int(found.group("first"))
        named |= set(range(first, int(found.group("last") or first) + 1))
    return named


def form_problems(text: str, form: LapFormat | None, where: str) -> list[str]:
    """Everything about a lap's form that the shared text does not allow."""
    if form is None:
        return [f"{where}: the shared lap format could not be read (TASKS R463)"]
    lines = text.splitlines()
    mark = next((n for n, line in enumerate(lines) if line.startswith("LSL: ")), None)
    if mark is None:
        return [f"{where}: no `LSL:` line, so it has no body to read (TASKS R463)"]
    header = [m for m in map(_FIELD.match, lines[: mark + 1]) if m is not None]
    fields = {m.group("name"): m.group("value").strip() for m in header}
    said = fields.get("HANDSHAKE-LAP", "")
    lap = (
        int(said) if said.isdigit() and said.isascii() else 0
    )  # 0 owes what a reply does
    go = fields.get("HANDSHAKE-VERDICT", "").startswith("GO")
    sections: list[tuple[str, list[str]]] = []
    for line in lines[mark + 1 :]:
        if line.startswith("## "):
            sections.append((line[3:].strip(), []))
        elif sections:
            sections[-1][1].append(line)
    problems = _header([m.group("name") for m in header], form, lap)
    problems += _sections(sections, form, lap, go)
    problems += [
        f"S{s.number} has {len(s.said.split())} words, and {form.words} is the most"
        for s in statements_in(lines[mark + 1 :])
        if len(s.said.split()) > form.words
    ]
    return [f"{where}: {problem} (TASKS R463)" for problem in problems]


def is_due(when: str, lap: int, *, go: bool = False) -> bool:
    """Whether a field or a section is asked of this lap; an unknown rule is not."""
    return (
        when == "always"
        or (when == "from lap 2" and lap != 1)
        # The two sides take turns, so the side that sent lap 1 sends every odd one.
        or (when == "the opener's laps" and lap % 2 == 1)
        or (when.startswith("a lap that declares") and go)
    )


def _out_of_order(have: list[str], order: list[str]) -> str | None:
    """The first of ``have`` that is not where ``order`` puts it, said in words."""
    for got, wanted in zip(have, [n for n in order if n in have], strict=False):
        if got != wanted:
            return f"{got} stands where the format has {wanted}"
    return None


def _header(names: list[str], form: LapFormat, lap: int) -> list[str]:
    order = [name for name, _when in form.fields]
    known = [name for name in dict.fromkeys(names) if name in order]
    problems = [
        f"{name} is declared {names.count(name)} times"
        for name in known
        if names.count(name) > 1
    ]
    problems += [
        f"{name} is not declared"
        for name, when in form.fields
        if name not in names and is_due(when, lap)
    ]
    moved = _out_of_order(known, order)
    problems += [f"in its header, {moved}"] if moved else []
    overrides = [n for n, when in form.fields if when.startswith("when a rule")]
    missing = [name for name in overrides if name not in names]
    if missing and missing != overrides:
        problems.append(f"it declares an override without {', '.join(missing)}")
    return problems


def _called(heading: str, names: list[str]) -> str | None:
    """The format's name for a heading, which may go on after a colon."""
    whole = [n for n in names if heading == n or heading.startswith(f"{n}:")]
    return max(whole, key=len) if whole else None


def _sections(
    sections: list[tuple[str, list[str]]], form: LapFormat, lap: int, go: bool
) -> list[str]:
    names = [name for name, _when in form.sections if name is not None]
    titles = [title for title, _lines in sections]
    called = [_called(title, names) for title in titles]
    under = {
        name: statements_in(lines)
        for name, (_title, lines) in zip(called, sections, strict=True)
        if name is not None
    }
    problems = [
        f"'## {name}' stands {called.count(name)} times"
        for name in under
        if called.count(name) > 1
    ]
    short = set(titles) >= _SHORT_LAP
    problems += [
        f"no '## {name}' with a statement under it"
        for name, when in form.sections
        if name is not None
        and name != "Round summary"
        and not under.get(name)
        and (name in under or is_due(when, lap, go=go))
        and not (short and name == "The run and the close")
    ]
    if go and titles[-len(form.summary) - 2 : -1] != ["Round summary", *form.summary]:
        problems.append(
            "it says GO, so '## Round summary' and its headings stand before the "
            f"Diagnostics: {'; '.join(form.summary)}"
        )
    moved = _out_of_order(list(under), names)
    problems += [f"among its sections, {moved}"] if moved else []
    for at, name, word in ((0, names[0], "begin"), (-1, names[-1], "end")):
        if not titles or called[at] != name:
            problems.append(f"it does not {word} with '## {name}'")
    problems += _misplaced(titles, called, form)
    problems += _unnamed_asks(sections, under.get("Questions", []))
    said = [s.said for s in under.get("Diagnostics", [])]
    if len(said) != len(form.keys) or not all(
        text.startswith(f"{key}: ") for text, key in zip(said, form.keys, strict=True)
    ):
        problems.append(
            f"'## Diagnostics' is one statement each for {', '.join(form.keys)}, in "
            "that order, with 'none' where nothing applies"
        )
    return problems


def _misplaced(
    titles: list[str], called: list[str | None], form: LapFormat
) -> list[str]:
    """Each subject of the lap's own that is not in the one place for them."""
    first = called.index("Confirmations") if "Confirmations" in called else 0
    last = called.index("Corrections") if "Corrections" in called else len(titles)
    return [
        f"'## {title}' is a subject, and belongs before Corrections and after "
        "Confirmations"
        for n, title in enumerate(titles)
        if called[n] is None
        and title not in (*form.summary, "Where everything stands")
        and not first < n < last
    ]


def _unnamed_asks(
    sections: list[tuple[str, list[str]]], questions: list[Statement]
) -> list[str]:
    named = numbers_named(" ".join(s.said for s in questions))
    asks = [
        f"S{s.number}"
        for _title, lines in sections
        for s in statements_in(lines)
        if s.kind == "ASK" and s.number not in named
    ]
    return [f"'## Questions' does not name every ASK: {', '.join(asks)}"] * bool(asks)
