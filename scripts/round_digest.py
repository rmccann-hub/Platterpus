#!/usr/bin/env python3
# LSL-RERUN: commit-only
# That line is LSL 3's B1 marker: our word that this tool's output depends only
# on the commit it runs in, so a lap checker given `--rerun` may repeat a `run:`
# of it at the commit the lap names. It holds because the tool reads nothing but
# the lap files under `docs/handshake/` of the checkout it runs from (`_REPO_ROOT`
# is this file's own grandparent) and hashes their bytes: it asks git nothing,
# and reads no network, drive, clock or ref. Remove the marker if that changes.
"""Compute `HANDSHAKE-ROUND-DIGEST` — the cyanrip fork's method, adopted whole.

**Why theirs and not ours.** Our round-15 lap 2 declared a digest computed by
hand: `sha256` over the concatenated bytes of `docs/handshake/inbound/round-NN-lap-*.md`.
Their lap 3 §3 reproduced that number exactly — so the *construction* was
understood on both sides — and then named the part that actually matters:

    "A digest over only our own outbox would agree with itself forever, which is
    the defect this replaces."

Ours had the mirror of that property. **An inbox-only digest can never disagree
about anything we sent**, so it cannot detect the case the field exists for. That
is a defect of population, not of algorithm, and it survives any amount of care
about hashing. Their offer was "adopt ours or tell us to adopt yours; we are not
attached" — and theirs is strictly better, so this is theirs.

**The construction, from their lap 3 §3(a), implemented rather than paraphrased:**

1. one row per lap: ``<lap number>\\t<HANDSHAKE-FROM value>\\t<sha256 hex of the
   file's bytes>``
2. sort the rows **as strings**
3. join with ``\\n``, then append a trailing ``\\n``
4. ``sha256`` the UTF-8 bytes, truncate to 16 hex

The empty record therefore hashes ``"\\n"`` and gives ``01ba4719c80b6fe9`` — which
is what their lap 1 declared over zero laps, and is the first fixture in
`tests/test_round_digest.py`.

**Population: the whole record.** Every lap of the round, ours *and* theirs.

**The two `--exclude` refusals are not polish.** Both cost a real defect, one on
each side:

* an `--exclude` matching **nothing** must refuse rather than silently exclude
  nothing — we found that in round 9, they had it too;
* an `--exclude` matching **more than one** file must also refuse. That is the
  mirror and neither side had asked it. It became reachable the moment two laps
  crossed at one number — round 14 crossed four times — and
  ``--exclude round-14-lap-18.md`` then dropped *both* sides' laps, producing a
  confident digest over a population nobody asked for, **at the same count**.

**And a THIRD refusal, found 2026-09-07 while re-deriving a peer's older digest.**
`--exclude` was a single-value option, so ``--exclude A.md --exclude B.md``
silently kept A: argparse takes the last value and nothing complained. The
command printed a digest, an exit code of 0, and a lap count — over a population
that still contained a lap the caller had explicitly named. Exactly the failure
the two refusals above exist to prevent, arriving through the *interface* rather
than through the matching, and it is reachable whenever a peer's digest predates
laps that now exist: reproducing their lap-4 number needs both lap 4 and lap 5
left out. `--exclude` now accumulates, and every name is still held to matching
exactly one file.

A digest that is wrong is recoverable. A digest that is wrong *and reports the
expected number of laps* is the one that gets believed.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

_REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[1]
_HANDSHAKE: Final[Path] = _REPO_ROOT / "docs" / "handshake"

#: Where a round's laps live. Both directions, which is the point.
_DIRECTIONS: Final[tuple[str, ...]] = ("inbound", "outbound")

#: One row of the redaction ledger in `docs/handshake/README.md` → *The one edit*:
#: a record's path under `docs/handshake/`, its sha256 before the edit, its sha256
#: after, and how many paths were replaced. Read by `redactions`.
_LEDGER_ROW: Final[re.Pattern[str]] = re.compile(
    r"^\| `(?P<path>[A-Za-z0-9._/-]+)` \| `(?P<before>[0-9a-f]{64})` \| "
    r"`(?P<after>[0-9a-f]{64})` \| \d+ \|$"
)


def redactions(handshake: Path | None = None) -> dict[str, tuple[str, str]]:
    """Each record the 2026-12-19 home-folder redaction edited: path -> (before, after).

    **Why a digest reads it.** On the owner's word of 2026-12-19 (TASKS R394) every
    handshake record that named the owner's home folder was edited once, the folder
    becoming ``~``. A round digest names the record AS EXCHANGED, and both sides
    declared theirs over the bytes before the edit, so a record listed here is
    digested by its hash before, while (and only while) it still hashes to its
    hash after. Any other edit changes the digest exactly as it always did.

    The ledger is the table in ``docs/handshake/README.md``, the one place both
    this tool and ``tests/test_sent_laps_are_immutable.py`` read it from. Under
    ``docs/handshake/``, so the LSL-RERUN marker above still holds. Never raises:
    no README, or no table, is an empty ledger.
    """
    root = _HANDSHAKE if handshake is None else handshake
    try:
        text = (root / "README.md").read_text(encoding="utf-8")
    except OSError:
        return {}
    found: dict[str, tuple[str, str]] = {}
    for line in text.splitlines():
        match = _LEDGER_ROW.match(line)
        if match is not None:
            found[match["path"]] = (match["before"], match["after"])
    return found


#: `HANDSHAKE-FROM: <value>` at column 0. Anchored to the exact key so
#: `HANDSHAKE-FROM-COMMIT:` and `HANDSHAKE-FROM-REPO:` cannot satisfy it — they
#: share the prefix and mean something else entirely.
_FROM: Final[re.Pattern[str]] = re.compile(
    r"^HANDSHAKE-FROM:[ \t]*(?P<value>\S+)", re.MULTILINE
)

#: `round-NN-lap-LL.md`, the committed lap spelling (`CLAUDE.md` → *Artifact
#: filenames*: the hand-carried envelope uses a different convention on purpose).
#: Each number starts at a digit other than `0`, or is one `0`: the old `0*\d+`
#: read the same, but tried every split of a run of zeros (TASKS R329).
_LAP_NAME: Final[re.Pattern[str]] = re.compile(
    r"^round-0*(?P<round>[^\D0]\d*|0)-lap-0*(?P<lap>[^\D0]\d*|0)\.md$"
)


#: The three fields §5a's "what counts as one lap" test keys on. **A file is one
#: lap only if it declares each of these EXACTLY ONCE**, after fenced code blocks
#: are stripped. Anything else is a file *containing* laps, and its exclusion is
#: not an error.
_LAP_IDENTITY_FIELDS: Final[tuple[str, ...]] = (
    "HANDSHAKE-ROUND",
    "HANDSHAKE-LAP",
    "HANDSHAKE-FROM",
)

#: Why fences are stripped before the count: a lap that QUOTES another lap's
#: header — which the protocol's own documentation does constantly — would
#: otherwise disqualify itself. A declaration is what a file *states*, never what
#: it *quotes*; the same rule `handshake.py` applies to the wire header, for the
#: same reason, and since protocol v8 by the same function (below).
#: A line that OPENS a fenced code block, as CommonMark (0.31, §4.5) defines one:
#: up to three spaces of indentation, then three or more backticks or tildes. A
#: tab is not one of the three spaces (CommonMark expands it to the next multiple
#: of four columns, which makes the line indented code, not a fence). A backtick
#: fence's info string may not contain a backtick, so `` ```a`b `` is prose.
#: `handshake-protocol.md` §2 rule 2 says, from v8 (E10), that a fence is what
#: CommonMark calls one, for every reader of a lap.
_FENCE_OPEN: Final[re.Pattern[str]] = re.compile(r"^ {0,3}(?P<run>`{3,}(?!.*`)|~{3,})")

#: A line that CLOSES one: up to three spaces, a run of the opening character at
#: least as long as the opening run, and nothing after it but spaces and tabs.
_FENCE_CLOSE: Final[re.Pattern[str]] = re.compile(r"^ {0,3}(?P<run>`{3,}|~{3,})[ \t]*$")


def fenced_lines(lines: list[str]) -> list[bool]:
    """For each line, whether it lies in a fenced code block, fences included.

    **The one answer to "is this line quoted?" for every reader of a lap**, as
    protocol v8 §2 rule 2 requires (E10): this digest, the gate (`handshake.py`'s
    `_strip_fences` and `_unfenced_body` both delegate here) and the lap-language
    checker (`laplang.grammar`). Until v8 the three toggled on different lines: this
    digest on any line opening with three backticks or tildes, so a ``~~~`` line
    inside a backtick block closed it; the lap checker on column-0 backticks only;
    the gate by CommonMark. Moved here 2026-10-11 so they cannot drift again. On
    the 303 handshake files filed that day, this rule and the digest's old toggle
    stripped identical text from every one, so no digest on record moves.

    The gate's history: until 2026-10-06 its two callers answered with two
    different rules, neither of them CommonMark's. The regex `_strip_fences` used needed a closing fence at column
    0 of exactly the opening's length, so a field inside an UNTERMINATED fence, an
    INDENTED one, or one closed by a longer run counted as a declaration (TASKS C6).

    The CommonMark rules, applied to the document as one flat sequence of lines:

    * an opening fence may be indented up to three spaces;
    * the block ends at the first line that is a run of the SAME character, at
      least as long as the opening run, indented up to three spaces, with nothing
      after it but blanks (so a ```` ``` ```` line inside a ``~~~`` block is content);
    * a block with no closing fence runs to the end of the document.

    **Where it departs from CommonMark.** It does not track block quotes or list
    items. A fence inside a block quote (a ``>``, then a fence) is not recognised,
    but every line of such a block starts with ``>`` (a fenced block takes no lazy
    continuation, so the first line without one ends the quote and the fence), and
    no such line is a column-0 field: the two agree on every field. A fence
    indented under a list item is read as a document-level fence; where CommonMark
    would end it with the item, this strips more, which fails closed (§2 rule 4,
    an absent field). The one shape where it strips LESS: a list item's indented
    fence followed by a column-0 fence line, which this pairs as open-and-close
    and CommonMark reads as the item ending and a new fence opening, so a field
    between the second and third fence lines reads as declared here and as quoted
    there. Checked 2026-10-06 against markdown-it-py's CommonMark parser (not a
    project dependency, run once): 0 differences on 20,000 generated documents
    without containers, and on the 333 filed files 11 differ, every one on a block
    quote's fence and none on a field. A trailing carriage return is read as part
    of the line ending, so a lap saved with CRLF endings fences as it renders.
    """
    fenced = [False] * len(lines)
    opening: str | None = None  # the open block's fence run, while inside one
    for index, raw in enumerate(lines):
        line = raw.removesuffix("\r")
        if opening is None:
            match = _FENCE_OPEN.match(line)
            if match:
                opening = match.group("run")
                fenced[index] = True
            continue
        fenced[index] = True
        close = _FENCE_CLOSE.match(line)
        if (
            close is not None
            and close.group("run")[0] == opening[0]
            and len(close.group("run")) >= len(opening)
        ):
            opening = None
    return fenced


def _unfenced(text: str) -> str:
    """``text`` with its fenced code blocks removed, fences included, by
    :func:`fenced_lines`. Lines are split by :meth:`str.splitlines`, as the digest
    always split them, so only which lines count as fenced changed in v8."""
    lines = text.splitlines()
    return "\n".join(
        line
        for line, fenced in zip(lines, fenced_lines(lines), strict=True)
        if not fenced
    )


def counts_as_one_lap(text: str) -> bool:
    """§5a's test, derived from the CONTENT — never from the filename.

    **This is the rule we proposed and did not implement.** `handshake-protocol.md`
    §5a: *"A file is one lap, for digest purposes, only if — after fenced code
    blocks are stripped — it declares `HANDSHAKE-ROUND`, `HANDSHAKE-LAP` and
    `HANDSHAKE-FROM` exactly once each."* It exists because Platterpus built a
    transport envelope carrying three laps verbatim and our first enumerator read
    the first `HANDSHAKE-LAP` in its body and counted the envelope as a fourth
    lap — a digest that was stable, reproducible, and described a record neither
    side held.

    **We then excluded the envelope by its FILENAME**, which the same section
    forbids in the next paragraph: *"a filename exclusion… only ever excludes the
    container someone has already met. This test excludes the next one too.
    Neither project maintains a list."* The agreement between the two gates was a
    coincidence of naming, not conformance — the envelope happens to use the
    hand-carried spelling. A committed lap that quotes another lap's header
    outside a fence would have been counted, and the digest would have been wrong
    in the one way §5a says puts a round into a state exchanging files cannot
    exit.
    """
    body = _unfenced(text)
    return all(
        len(re.findall(rf"^{field}:", body, re.MULTILINE)) == 1
        for field in _LAP_IDENTITY_FIELDS
    )


class DigestError(RuntimeError):
    """A refusal. Raised rather than returned so no caller can ignore it."""


@dataclass(frozen=True)
class Row:
    """One lap's contribution, before it becomes a line of text."""

    lap: int
    sender: str
    sha256: str
    path: Path

    def render(self) -> str:
        """Their exact row format. Tabs, not spaces — a separator that cannot
        occur inside any of the three fields."""
        return f"{self.lap}\t{self.sender}\t{self.sha256}"


def _laps_for_round(round_number: int) -> list[Path]:
    """Every committed lap of ``round_number``, both directions, sorted by name."""
    found: list[Path] = []
    for direction in _DIRECTIONS:
        directory = _HANDSHAKE / direction
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("round-*-lap-*.md")):
            match = _LAP_NAME.match(path.name)
            if not match or int(match.group("round")) != round_number:
                continue
            # THE FILENAME SELECTS THE CANDIDATE; THE CONTENT DECIDES. §5a's test
            # is *derived, not listed*, and it has to run even on a file whose
            # name is right — a committed lap that quotes another lap's header
            # outside a fence is a container wearing a lap's name, and that is the
            # container this project has not met yet.
            if not counts_as_one_lap(
                path.read_text(encoding="utf-8", errors="replace")
            ):
                continue
            found.append(path)
    return sorted(found, key=lambda p: (p.name, p.parent.name))


def _row_for(path: Path) -> Row:
    """Build one row, refusing a lap that declares no sender.

    A lap with no `HANDSHAKE-FROM` cannot be placed in the record — and guessing
    from the directory it sits in would make the digest depend on our filing
    rather than on the document, which is the same class of error as reading a
    pin from a covering message instead of the artifact.
    """
    raw = path.read_bytes()
    # `search` takes the FIRST match, which §2 rule 3 forbids as a way of
    # resolving a doubly-declared field. It is safe here only because
    # `counts_as_one_lap` has already refused any file declaring it twice — the
    # population guarantees the ambiguity cannot reach this line. Said out loud
    # because the guarantee lives in a different function, and a reader of this
    # one would be right to flag it otherwise.
    match = _FROM.search(raw.decode("utf-8", errors="replace"))
    if match is None:
        raise DigestError(
            f"{path.name} declares no `HANDSHAKE-FROM:`, so it cannot be placed "
            f"in the record. A row keyed on the directory would describe our "
            f"filing rather than the document."
        )
    name_match = _LAP_NAME.match(path.name)
    if name_match is None:  # pragma: no cover — the glob already constrains this
        raise DigestError(f"{path.name} is not a lap filename")
    sha = hashlib.sha256(raw).hexdigest()
    # The record as exchanged: a lap the 2026-12-19 redaction edited is digested by
    # its hash before the edit, but only while it is still exactly the edited file.
    before, after = redactions().get(f"{path.parent.name}/{path.name}", ("", ""))
    return Row(
        lap=int(name_match.group("lap")),
        sender=match.group("value"),
        sha256=before if sha == after else sha,
        path=path,
    )


def digest_of(rows: list[Row]) -> str:
    """Steps 2–4 of their construction. Pure, so the fixtures can drive it."""
    lines = sorted(row.render() for row in rows)
    joined = "\n".join(lines) + "\n"
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:16]


def _exclusion_names(exclude: str | Sequence[str] | None) -> tuple[str, ...]:
    """Normalise ``exclude`` to a tuple of names, refusing to iterate a string.

    A bare `str` IS a `Sequence[str]`, so ``exclude="round-16-lap-05.md"`` would
    otherwise iterate 22 single characters, none of which matches a lap — and the
    first one raises the "matched NO lap" refusal, which is a confusing message
    for a correct call. One name is the common case and must keep working; this is
    the only place that decides which shape it got.
    """
    if exclude is None:
        return ()
    if isinstance(exclude, str):
        return (exclude,)
    return tuple(exclude)


def laps_after_exclusions(
    round_number: int, exclude: str | Sequence[str] | None = None
) -> list[Path]:
    """The population a digest is computed over, after honouring ``exclude``.

    **Extracted so `--show-rows` and the digest cannot disagree about it.** They
    did: `--show-rows` filtered the list inline with a bare name comparison and no
    refusals, so a typo'd or ambiguous exclude printed a full set of rows and only
    then hit the error — rows that describe a population the digest refused to
    compute. Two implementations of one filter, which is the defect this project
    keeps finding in other shapes.

    Every name in ``exclude`` must match **exactly one** file. See the module
    docstring for what each of the three refusals cost.
    """
    laps = _laps_for_round(round_number)
    for name in _exclusion_names(exclude):
        matches = [p for p in laps if p.name == name]
        if not matches:
            raise DigestError(
                f"--exclude {name!r} matched NO lap of round {round_number}. "
                f"Refusing rather than excluding nothing: a typo would otherwise "
                f"produce a confident digest over the wrong population. "
                f"Laps present: {[p.name for p in laps]}"
            )
        if len(matches) > 1:
            raise DigestError(
                f"--exclude {name!r} matched {len(matches)} laps "
                f"({[str(p.relative_to(_HANDSHAKE)) for p in matches]}). Refusing: "
                f"two laps crossing at one number is exactly when this fires, and "
                f"dropping both produces a digest over a population nobody asked "
                f"for AT THE SAME COUNT — which is the version that gets believed."
            )
        laps = [p for p in laps if p.name != name]
    return laps


def round_digest(
    round_number: int, *, exclude: str | Sequence[str] | None = None
) -> tuple[str, int]:
    """``(digest, lap count)`` for ``round_number``.

    ``exclude`` names laps to leave out — usually *this* lap, which does not exist
    yet when its own header is written, and sometimes two, when reproducing a
    peer's digest that predates a lap now in the tree.
    """
    rows = [_row_for(p) for p in laps_after_exclusions(round_number, exclude)]
    return digest_of(rows), len(rows)


#: `HANDSHAKE-ROUND-DIGEST: <value>` at column 0, in the unfenced text.
_DIGEST_FIELD: Final[re.Pattern[str]] = re.compile(
    r"^HANDSHAKE-ROUND-DIGEST:[ \t]*(?P<value>.*)$", re.MULTILINE
)

#: The declaration's HEAD, after inline markup is stripped from it: the value is
#: the leading token sequence, and prose after it is ignored. Both spellings in the
#: record read here: ``sha256/16 = `<hex>` over N lap(s)`` and the emphasised
#: ``sha256/16 `<hex>` **over N lap(s)**`` that both sides used from round 21.
_DECLARED_HEAD: Final[re.Pattern[str]] = re.compile(
    r"^sha256/16\s+(?:=\s+)?(?P<value>[0-9a-f]{16})\s+over\s+(?P<count>\d+)\s+"
    r"laps?(?:\(s\))?(?![\w(])"
)

#: How many leading whitespace tokens make the head. Six is the longest spelling
#: (``sha256/16``, ``=``, the hex, ``over``, the count, ``lap(s)``); a shorter
#: spelling's sixth token is prose, which the anchored pattern above ignores.
_HEAD_TOKENS: Final[int] = 6

#: Something shaped like a digest: eight or more hex characters in a row.
_HEX_RUN: Final[re.Pattern[str]] = re.compile(r"\b[0-9a-fA-F]{8,}\b")

#: The inline markup stripped from the head, and only from the head.
_INLINE_MARKUP: Final[re.Pattern[str]] = re.compile(r"[*`_]")


@dataclass(frozen=True)
class Declaration:
    """What one lap's `HANDSHAKE-ROUND-DIGEST` says, read head-first.

    ``state`` is one of four, and the THIRD is the reason this exists. The fork's
    own `--check` once printed the same sentence for "declares no digest" and
    "declares one I could not read", and so skipped every declaration in round 22
    and exited 0 (their round 22 lap 5 §H2):

    * ``absent``: no such field;
    * ``none``: the field is there and declares no machine-readable value, as
      ``not computable in the file it covers`` does, and means;
    * ``unparsed``: its head names ``sha256/16`` and no digest can be read from
      it. **This fails**, so any future drift in the spelling is loud;
    * ``parsed``: ``value`` and ``count`` are set.
    """

    path: Path
    state: str
    value: str | None
    count: int | None
    raw: str


def read_declaration(path: Path) -> Declaration:
    """Read ``path``'s declared digest. Never raises on the file's content."""
    text = _unfenced(path.read_text(encoding="utf-8", errors="replace"))
    match = _DIGEST_FIELD.search(text)
    if match is None:
        return Declaration(path, "absent", None, None, "")
    raw = match.group("value").strip()
    head = " ".join(
        _INLINE_MARKUP.sub("", token) for token in raw.split()[:_HEAD_TOKENS]
    )
    parsed = _DECLARED_HEAD.match(head)
    if parsed is not None:
        return Declaration(
            path, "parsed", parsed.group("value"), int(parsed.group("count")), raw
        )
    # UNPARSED needs a head that names the construction AND shows something shaped
    # like a digest. A head of prose alone, such as round 13 lap 8's "sha256/16
    # recomputed after this file lands", declares nothing and says so in words,
    # which is `none`, the way "not computable in the file it covers" is.
    if head.startswith("sha256/16") and _HEX_RUN.search(head):
        return Declaration(path, "unparsed", None, None, raw)
    return Declaration(path, "none", None, None, raw)


@dataclass(frozen=True)
class CheckResult:
    """One declaration compared against the digest recomputed from the record."""

    declaration: Declaration
    #: ``match``, ``MISMATCH``, ``UNPARSED``, ``none`` or ``absent``.
    verdict: str
    computed: str | None
    computed_count: int | None

    @property
    def failed(self) -> bool:
        return self.verdict in ("MISMATCH", "UNPARSED")

    def render(self) -> str:
        where = f"{self.declaration.path.parent.name}/{self.declaration.path.name}"
        d = self.declaration
        if d.state == "parsed":
            return (
                f"{where}: declared {d.value} over {d.count}, computed "
                f"{self.computed} over {self.computed_count}: {self.verdict}"
            )
        if d.state == "unparsed":
            return f"{where}: UNPARSED, a sha256/16 head with no readable digest: {d.raw!r}"
        if d.state == "none":
            return f"{where}: declares no digest value ({d.raw[:60]!r})"
        return f"{where}: no HANDSHAKE-ROUND-DIGEST field"


def check_round(round_number: int) -> list[CheckResult]:
    """Compare every declared digest in ``round_number`` with the record's.

    **Whose population.** A declaration covers every lap its writer held except
    itself, so reproducing it drops the lap that made it and every lap filed after
    it, which is every lap whose number is not lower (the fork's rule, their round
    22 lap 5 line 28). Where two laps crossed at one number, the writer may or may
    not have held the other one, so that population is tried as a second reading,
    and the result says which one matched.
    """
    return check_laps(_laps_for_round(round_number))


def check_laps(laps: list[Path]) -> list[CheckResult]:
    """:func:`check_round` over exactly these files, for a record held elsewhere.

    ``scripts/handshake.py`` grades a round from the files it was given, and its
    tests build whole records in a temporary folder. A file that is not one lap (a
    legacy name, or a container declaring its headers twice, row C34) is left out, as
    :func:`_laps_for_round` leaves it out.
    """
    rows = [
        _row_for(p)
        for p in laps
        if _LAP_NAME.match(p.name)
        and counts_as_one_lap(p.read_text(encoding="utf-8", errors="replace"))
    ]
    results: list[CheckResult] = []
    for row in rows:
        declaration = read_declaration(row.path)
        if declaration.state == "unparsed":
            results.append(CheckResult(declaration, "UNPARSED", None, None))
            continue
        if declaration.state != "parsed":
            results.append(CheckResult(declaration, declaration.state, None, None))
            continue
        earlier = [r for r in rows if r.lap < row.lap]
        crossed = [r for r in rows if r.lap == row.lap and r.path != row.path]
        readings = [earlier] + ([earlier + crossed] if crossed else [])
        best: tuple[str, int] | None = None
        verdict = "MISMATCH"
        for population in readings:
            value, count = digest_of(population), len(population)
            if best is None:
                best = (value, count)
            if value == declaration.value and count == declaration.count:
                best, verdict = (value, count), "match"
                break
        assert best is not None  # readings always holds at least `earlier`
        results.append(CheckResult(declaration, verdict, best[0], best[1]))
    return results


#: `--check`'s exit statuses. 0 is only ever "at least one declaration was read
#: and every one reproduced": a gate that found nothing to compare must not read
#: as one that passed (review finding R17, 2026-09-28: a round with no laps, a
#: typo'd round number, or a record whose declarations no longer parse all
#: exited 0). 2 is the tool's refusal status, as for a `DigestError`.
CHECK_PASSED: Final[int] = 0
CHECK_FAILED: Final[int] = 1
CHECK_NO_LAPS: Final[int] = 2
CHECK_NOTHING_DECLARED: Final[int] = 3


def _report_check(round_number: int, results: list[CheckResult]) -> int:
    """Print `--check`'s lines and summary, and return its exit status.

    A failure outranks an empty check: a declaration that names sha256/16 and
    cannot be read is a failure even when nothing else was declared. The summary
    names the population whatever happens, and says NOTHING CHECKED rather than
    "0 failed" when no declaration was compared, so neither a script reading the
    status nor a person quoting the line can take an empty check for a pass.
    """
    if not results:
        # Named relative to the checkout, never by absolute path: B1's marker
        # at the top of this file promises output that depends on the commit
        # alone, and an absolute path depends on where the checkout sits.
        where = " or ".join(f"docs/handshake/{d}/" for d in _DIRECTIONS)
        print(
            f"round-digest: round {round_number} has no laps in {where}, so "
            "--check compared nothing",
            file=sys.stderr,
        )
        return CHECK_NO_LAPS
    for result in results:
        print(result.render())
    parsed = sum(1 for r in results if r.declaration.state == "parsed")
    failed = [r for r in results if r.failed]
    population = (
        f"round {round_number}: {len(results)} lap(s), {parsed} declared a digest"
    )
    if failed:
        print(f"{population}, {len(failed)} failed")
        return CHECK_FAILED
    if parsed == 0:
        print(f"{population}: NOTHING CHECKED, so this is not a pass")
        return CHECK_NOTHING_DECLARED
    print(f"{population}, 0 failed")
    return CHECK_PASSED


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("round", type=int, help="round number")
    parser.add_argument(
        "--exclude",
        metavar="LAP.md",
        action="append",
        help="a lap filename to leave out (usually the lap being written). Repeat "
        "to exclude more than one — it ACCUMULATES rather than overwriting, "
        "because the single-value form silently kept the first name",
    )
    parser.add_argument(
        "--show-rows",
        action="store_true",
        help="print the rows the digest is computed over, so a disagreement is "
        "diagnosable rather than just visible",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="read every lap's declared HANDSHAKE-ROUND-DIGEST in the round and "
        "compare it with the value recomputed from the record; exit 0 only when "
        "at least one was compared and every one reproduced, 1 on a mismatch or "
        "on a declaration that names sha256/16 and cannot be read, 2 when the "
        "round has no laps, and 3 when no lap of it declares a digest",
    )
    args = parser.parse_args(argv)
    if args.check:
        if args.exclude or args.show_rows:
            parser.error("--check takes no --exclude or --show-rows")
        try:
            results = check_round(args.round)
        except DigestError as exc:
            print(f"round-digest: {exc}", file=sys.stderr)
            return 2
        return _report_check(args.round, results)
    try:
        if args.show_rows:
            laps = laps_after_exclusions(args.round, args.exclude)
            for row in sorted((_row_for(p) for p in laps), key=lambda r: r.render()):
                print(row.render())
        value, count = round_digest(args.round, exclude=args.exclude)
    except DigestError as exc:
        print(f"round-digest: {exc}", file=sys.stderr)
        return 2
    print(f"sha256/16 = {value} over {count} lap(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
