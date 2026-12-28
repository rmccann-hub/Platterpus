# SPDX-License-Identifier: GPL-3.0-only
"""One name per thing, in the app, in our documents and in the fork's.

**Why this exists (the owner, 2026-12-04).** *"again, be consistent on your
wording vs what is in the app vs what is in cyanrip fork, it should all align for
everything. and if needed, give this in a lap or round document to the fork"*.
The build users get by default was "Tested build" in Setup & Updates, "Default
build" in About, "approved build" and "pinned build" in our docs and "the pin" in
the fork's laps; the build a round is testing was "Build under test" on screen
and "build under review" in 43 places; the main test was "Full acceptance" in the
Run tests list and "Full run" everywhere else. Each name was right somewhere,
and together they made a reader ask whether they were one thing or several.

**The glossary is the source.** `docs/ux-design-principles.md` → *Terms both
projects use* names each thing once, with the words to avoid. This test parses
that table, so adding a row there is how a new rule starts being enforced; there
is no second list here to keep in step (the test of the rule that the word means
writing a disc is the model, and still holds that word on its own).

**What it reads.** The words a user reads: every string literal in the package
that is not a docstring (labels, buttons, dialogs, tooltips, status lines, log
lines, the rip report's sentences), and the live documents: every tracked
Markdown, shell and rig-script text file outside `tests/` and the records.

**What it does not read, and why.**

* **Records**, which keep what was written when it was written: sent and
  received laps and their artifacts (`docs/handshake/`), `docs/archive/`,
  `docs/session-log.md`, the evidence manifest, and `CHANGELOG.md`'s released
  sections. **Our own laps are read from round 48 lap 6 on**, before one is sent
  and for ever after: the format both sides share asks each to hold its laps to
  this list (`lap-format.md` §4 and L6, TASKS R463).
* **Quotes**: inline code (a flag, a field name such as `HANDSHAKE-TEST-PIN`, or
  a line a ripper build prints) and words in double quotes in a document (the
  owner's words, or the fork's, quoted as they were said).
* **Identifiers** (`PIN_UNDER_REVIEW`, `drivecap.txt`): a name a program uses is
  not a word a reader is told; the matcher needs a space between the words.
* **The ripper's own words**: regular expressions, and the modules that hold
  what a cyanrip build prints (an older build still prints `Accurip:`).
* **Held files**, each with its reason in :data:`_HELD`: shared with the fork
  (changed only by both sides), or locked. Each entry must still need its fix,
  so it goes the day the fix lands.
"""

from __future__ import annotations

import ast
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import pytest

_REPO: Final[Path] = Path(__file__).resolve().parents[1]
_GLOSSARY: Final[Path] = _REPO / "docs" / "ux-design-principles.md"
_HEADING: Final[str] = "## Terms both projects use"
_PACKAGE: Final[str] = "src/platterpus/"

#: Files and folders not yet held to the glossary: ``{path or folder/: why}``.
#: A folder entry ends in ``/``. Every entry must still contain an avoided word
#: (:func:`test_every_held_file_still_needs_its_fix`), so an entry cannot outlive
#: its reason.
_HELD: Final[dict[str, str]] = {
    # Shared with the fork, byte for byte: changed only in a round, by both
    # sides. The words they would change are proposed in our next lap.
    "docs/handshake-protocol.md": "shared with the fork; proposed to it in our next lap",
    "docs/seam-rules.md": "shared with the fork; proposed to it in our next lap",
    "docs/OWNERSHIP.md": "shared with the fork; proposed to it in our next lap",
    # CLAUDE.md's rules section is locked: "S-15 a fixed test pin" names seam
    # rule S-15, and changes with it, on the owner's confirmation.
    "CLAUDE.md": "locked rules section; changes with seam rule S-15's own words",
}

#: Lines kept as written although they use an avoided word: ``{path: ((text on
#: the line, why), ...)}``. Each is a verbatim copy or a record inside a live
#: document; each text must still be on a line of its file
#: (:func:`test_every_quote_is_still_on_its_line`).
_QUOTES: Final[dict[str, tuple[tuple[str, str], ...]]] = {
    "docs/cyanrip-handshake.md": (
        ("10 test pins and 8 pre-releases", "§7.7h's verbatim copies of CLAUDE.md"),
        ("in the pin under review", "S-13 in §7.7h's verbatim copy of CLAUDE.md"),
        (
            "an agreed test pin does not move",
            "S-15 in §7.7h's verbatim copies of CLAUDE.md (2026-09-30 and 2026-11-16)",
        ),
        ("10 test pins and 8 pre-releases", "the Challenge ledger's row 7, a record"),
    ),
    "docs/architecture.md": (
        (
            "Autonomous releases are expected",
            "the verbatim release-hold bullet and the record of each word the owner "
            "gave through it",
        ),
    ),
}

#: Modules whose strings are the words a ripper build prints, kept as printed.
_RIPPER_WORDS: Final[tuple[str, ...]] = (
    "src/platterpus/parsers/",
    "src/platterpus/ripper_line_wordings.py",
    "src/platterpus/ripper_message_inventory.py",
)

#: A string literal that is a pattern, not a sentence.
_REGEX: Final[re.Pattern[str]] = re.compile(r"\(\?|^\^|\\s|\\d")
#: Inline code, in a document or a string: a quote of a flag, a field or output.
_CODE: Final[re.Pattern[str]] = re.compile(r"`[^`\n]*`")
#: A fenced code block's opening or closing line.
_FENCE: Final[re.Pattern[str]] = re.compile(r"^[ \t]*```[^\n]*$", re.MULTILINE)
#: The same across one line break, never across a blank line (a paragraph).
_CODE_SPAN: Final[re.Pattern[str]] = re.compile(r"`(?:[^`\n]|\n(?![ \t]*\n))*`")
#: A span opened by two backticks, as CommonMark lets one quote a backtick inside
#: it (``grep `x` file``). Blanked BEFORE the one-backtick pattern, which would
#: read the opening pair as an empty span and the words after it as prose: the
#: fork's round 45 lap 7 S8 found this here, and in their own test first.
_DOUBLE_SPAN: Final[re.Pattern[str]] = re.compile(
    r"``(?:[^`\n]|`(?!`)|\n(?![ \t]*\n))+?``"
)
#: A lap of ours, by its round and its number.
_OUR_LAP: Final[re.Pattern[str]] = re.compile(
    r"docs/handshake/outbound/round-(\d+)-lap-(\d+)\.md"
)
#: Words in double quotes in a document: someone's words, quoted as said.
_QUOTED: Final[re.Pattern[str]] = re.compile(r"[\"“][^\"”\n]*[\"”]")
#: In a string, only curly quotes mark a quotation (a straight one is syntax).
_CURLY: Final[re.Pattern[str]] = re.compile(r"“[^”\n]*”")


@dataclass(frozen=True)
class Term:
    """One glossary row: the name, and the words it retires."""

    name: str
    avoid: tuple[str, ...]


def glossary() -> list[Term]:
    """The rows of *Terms both projects use*, parsed from the document."""
    text = _GLOSSARY.read_text(encoding="utf-8")
    start = text.index(_HEADING)
    end = text.find("\n## ", start + len(_HEADING))
    section = text[start : end if end != -1 else len(text)]
    terms: list[Term] = []
    for line in section.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if not line.startswith("|") or len(cells) != 5 or set(cells[0]) <= {"-", " "}:
            continue
        if cells[0] == "Term":
            continue
        name = cells[0].strip("*")
        terms.append(Term(name, tuple(re.findall(r"`([^`]+)`", cells[3]))))
    return terms


def _pattern(phrase: str) -> re.Pattern[str]:
    """``phrase`` as a whole phrase, any case, each word optionally plural.

    Not inside a longer word or after a hyphen, so `speed cap` passes
    "read-speed cap" and `drive cap` passes ``drivecap``; not before ``.c``, so a
    source file name (``accurip.c``) is not a word.
    """
    words = [re.escape(w) for w in phrase.split()]
    body = r"\s+".join(f"{w}(?:e?s)?" for w in words)
    return re.compile(rf"(?<![\w-]){body}(?!\w|\.c\b)", re.IGNORECASE)


def _held(path: str) -> bool:
    return any(
        path == key or (key.endswith("/") and path.startswith(key)) for key in _HELD
    )


def _is_lap_held_to_it(path: str) -> bool:
    """A lap of ours written after both sides agreed to read laps for these words."""
    found = _OUR_LAP.fullmatch(path)
    return found is not None and (int(found[1]), int(found[2])) >= (48, 6)


def _is_record(path: str) -> bool:
    """A file that keeps what was written when it was written."""
    if _is_lap_held_to_it(path):
        return False
    return path.startswith(("docs/handshake/", "docs/archive/")) or path in (
        "docs/session-log.md",
        "docs/evidence-manifest.tsv",
    )


def _unreleased(text: str) -> str:
    """CHANGELOG's ``[Unreleased]`` section: released sections are records."""
    start = text.index("## [Unreleased]")
    end = text.index("\n## [", start + 1)
    return text[start:end]


def _literals(source: str) -> list[tuple[int, str]]:
    """``(line, text)`` of every non-docstring string literal in ``source``."""
    tree = ast.parse(source)
    docstrings: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(
            node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef
        ):
            body = node.body
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
            ):
                docstrings.add(id(body[0].value))
    return [
        (node.lineno, node.value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant)
        and isinstance(node.value, str)
        and id(node) not in docstrings
        and not _REGEX.search(node.value)
    ]


def _files(repo: Path) -> list[str]:
    """Every file of ours, a new one too that git is not yet told of. A lap is
    checked before it is committed: our round 48 lap 6 passed here and failed in CI."""
    return subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()


def readable_texts(*, include_held: bool = False) -> list[tuple[str, int, str]]:
    """``(path, line, text)`` for every string and document line a reader sees."""
    listed = _files(_REPO)
    out: list[tuple[str, int, str]] = []
    for path in listed:
        if _is_record(path) or (not include_held and _held(path)):
            continue
        if path.startswith(_PACKAGE) and path.endswith(".py"):
            if path.startswith(_RIPPER_WORDS):
                continue
            source = (_REPO / path).read_text(encoding="utf-8")
            out += [
                (path, n, _CURLY.sub(" ", _CODE.sub(" ", t)))
                for n, t in _literals(source)
            ]
            continue
        if path.startswith("tests/") or not path.endswith((".md", ".sh", ".txt")):
            continue
        if path.startswith(_PACKAGE) and "/rig_scripts/" not in path:
            continue
        text = (_REPO / path).read_text(encoding="utf-8")
        offset = 0
        if path == "CHANGELOG.md":
            section = _unreleased(text)
            offset = text[: text.index(section)].count("\n")
            text = section
        # A fence line is markup, not a span: drop its backticks first. Then a
        # code span may wrap onto the next line; blank it out, keeping the line
        # breaks so every line keeps its number.
        text = _FENCE.sub("", text)
        text = _DOUBLE_SPAN.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), text)
        text = _CODE_SPAN.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), text)
        kept = [text for text, _why in _QUOTES.get(path, ())]
        for number, line in enumerate(text.splitlines(), start=1 + offset):
            if any(k in line for k in kept):
                continue
            out.append((path, number, _QUOTED.sub(" ", line)))
    return out


def offences(*, include_held: bool = False) -> list[str]:
    """Every avoided word a reader would see, as ``path:line: word → term``."""
    rules = [(_pattern(a), a, t.name) for t in glossary() for a in t.avoid]
    found: list[str] = []
    for path, number, text in readable_texts(include_held=include_held):
        for pattern, avoid, name in rules:
            for match in pattern.finditer(text):
                found.append(
                    f"{path}:{number}: {match.group(0)!r} (say {name!r}, not {avoid!r})"
                )
    return found


def test_the_glossary_is_there_and_retires_words() -> None:
    terms = glossary()
    names = {t.name for t in terms}
    # Floors: a parse that found no table, or no words to avoid, proves nothing.
    assert len(terms) >= 12, f"only {len(terms)} glossary rows parsed"
    assert sum(len(t.avoid) for t in terms) >= 15, "too few avoided words parsed"
    for must in ("approved build", "build under test", "Full acceptance run"):
        assert must in names, f"{must!r} is not a glossary term: {sorted(names)}"


def test_no_reader_sees_an_avoided_word() -> None:
    texts = readable_texts()
    assert len({p for p, _, _ in texts}) >= 300, "the sweep read too few files"
    bad = offences()
    assert not bad, (
        "One name per thing (docs/ux-design-principles.md → Terms both projects "
        "use; the owner, 2026-12-04). Reword these:\n" + "\n".join(bad)
    )


def test_the_matcher_finds_each_shape_it_must() -> None:
    """The phrase matcher's edges, so a loosened pattern cannot pass by finding nothing."""
    assert _pattern("build under review").search("two builds under review")
    assert _pattern("full run").search("the Full runs of 2026-11-30")
    assert _pattern("Accurip").search("its Accurip line")
    assert not _pattern("Accurip").search("accurip.c:312, track_accurip")
    assert not _pattern("speed cap").search("the drive's read-speed cap")
    assert not _pattern("drive cap").search("drivecap.txt")
    assert not _CODE.sub(" ", "the `HANDSHAKE-TEST-PIN` field").count("TEST-PIN")


@pytest.mark.parametrize(
    ("path", "record"),
    [
        ("outbound/round-48-lap-04.md", True),
        ("outbound/round-48-lap-06.md", False),
        ("outbound/round-49-lap-02.md", False),
        ("inbound/round-49-lap-01.md", True),
        ("outbound/round-49-lap-02-notes.md", True),
    ],
)
def test_our_laps_are_read_from_the_one_that_says_so(path: str, record: bool) -> None:
    """The fork's are its own to check, and a sent lap of before is a record."""
    assert _is_record(f"docs/handshake/{path}") is record
    assert not _is_record("docs/handshake-protocol.md"), "a living text"


def test_a_file_git_is_not_yet_told_of_is_read(tmp_path: Path) -> None:
    """Else a new lap passes on the machine that writes it and fails after the push."""
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / ".gitignore").write_text("left-out.md\n", encoding="utf-8")
    for name in ("new-lap.md", "left-out.md"):
        (tmp_path / name).write_text("words\n", encoding="utf-8")
    assert sorted(_files(tmp_path)) == [".gitignore", "new-lap.md"]


def test_every_held_file_still_needs_its_fix() -> None:
    """A held entry whose file is clean would excuse the next drift there."""
    rules = [_pattern(a) for t in glossary() for a in t.avoid]
    held_texts = [(p, t) for p, _, t in readable_texts(include_held=True) if _held(p)]
    for key, why in _HELD.items():
        assert len(why) >= 20, f"{key}: the reason is not a reason"
        mine = [t for p, t in held_texts if p == key or p.startswith(key)]
        assert mine, f"{key}: nothing read under it; drop the entry"
        assert any(r.search(t) for r in rules for t in mine), (
            f"{key} no longer uses an avoided word: drop it from _HELD"
        )


def test_every_quote_is_still_on_its_line() -> None:
    """A stale quote entry would excuse the next misuse on whatever line holds it."""
    for path, entries in _QUOTES.items():
        content = (_REPO / path).read_text(encoding="utf-8")
        for text, why in entries:
            assert len(why) >= 20, f"{path}: the reason is not a reason"
            assert text in content, f"{path}: {text!r} is gone; drop the entry"


def test_a_two_backtick_span_is_code_as_a_whole() -> None:
    """The fork's round 45 lap 7 S8: ``grep `test pin` file`` is one code span.
    Read with the one-backtick pattern alone, the opening and closing pairs are
    empty spans and `grep` and `file` are prose; blanked first, nothing is left."""

    def blank(text: str) -> str:
        text = _DOUBLE_SPAN.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), text)
        return _CODE_SPAN.sub(lambda m: re.sub(r"[^\n]", " ", m.group(0)), text)

    assert blank("run ``grep `test pin` file`` here").split() == ["run", "here"]
    # The one-backtick pattern alone leaves the words between the pairs as prose,
    # which is the gap this closes.
    alone = _CODE_SPAN.sub(" ", "``grep `test pin` file``")
    assert "grep" in alone and "file" in alone
    # A plain span and a word after it are read as before.
    assert blank("the `HANDSHAKE-TEST-PIN` field, a test pin").split() == [
        "the",
        "field,",
        "a",
        "test",
        "pin",
    ]
