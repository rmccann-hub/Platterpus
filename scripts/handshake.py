#!/usr/bin/env python3
"""Emit our outbound handshake file, and validate cyanrip's inbound one.

The handshake (``docs/cyanrip-handshake.md``) is bidirectional: a round is a run of
laps, each side's own declaration, and it closes when both newest declarations are
``GO`` (``docs/handshake-protocol.md`` §5b). Before this script that was **prose**, and this project's own rule is that *a rule
nothing executes is not a rule* (``docs/testing.md`` §5.m). Twice a round has
come back missing a required section, and both times it was noticed by luck.

So this script makes the protocol executable in both directions:

* ``--emit`` writes a skeleton **outbound** file with every section §3 of the
  protocol requires, so no round can be sent missing one. The skeleton includes
  the inbound spec inline, because the fork does not have this repo.
* ``--check FILE`` validates a received **inbound** file against §4's required
  sections and exits non-zero listing what is absent. It also flags the two
  failure modes that are *worse* than a missing section: a section present but
  empty, and §D ("log-format delta") left silent when silence is ambiguous.
* ``--status`` reports where the current round stands — what we sent, what came
  back, and **what our verification decided** — read off ``docs/handshake/``.

Neither direction is optional and neither is the default: a round is open until
both sides **declare GO**. The verdict, not a file's existence, is what closes a round — round 7's verification is a
deliberate mid-round ``**HOLD**`` and a presence-only check reported it CLOSED,
which would have let a release through with the round open.

Usage::

    python scripts/handshake.py --emit 48                # a skeleton lap of ours
    python scripts/handshake.py --check docs/handshake/inbound/round-48-lap-01.md
    python scripts/handshake.py --status
    python scripts/handshake.py --announce <lap> --peer <clone> --word "<theirs>"
    python scripts/handshake.py --help                   # every other flag
"""

from __future__ import annotations

import argparse
import functools
import hashlib
import importlib.util
import re
import subprocess
import sys
from collections.abc import Container, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Final

_REPO_ROOT: Path = Path(__file__).resolve().parents[1]
HANDSHAKE_DIR: Path = _REPO_ROOT / "docs" / "handshake"
OUTBOUND_DIR: Path = HANDSHAKE_DIR / "outbound"
INBOUND_DIR: Path = HANDSHAKE_DIR / "inbound"
VERIFIED_DIR: Path = HANDSHAKE_DIR / "verified"
PROTOCOL_DOC: Path = _REPO_ROOT / "docs" / "cyanrip-handshake.md"
#: The SHARED wire-format specification — the same document in both repositories,
#: adopted verbatim from the fork in round 7 lap 4. Neither project owns it, and a
#: change to it is a protocol version bump both sides must ship before the next
#: close. Our gate is measured against *this* file, not against our own paraphrase
#: of it: checking a copy against a copy is how two vocabularies happen.
PROTOCOL_SPEC: Path = _REPO_ROOT / "docs" / "handshake-protocol.md"

# Minimum characters of real content under a heading before it counts as
# answered. A heading with "TODO" or a single word under it is the failure mode
# that motivated the checker — a section that is *present but empty* passes a
# naive "is the heading there" test while telling the reader nothing.
MIN_SECTION_CHARS: int = 40


@dataclass(frozen=True)
class Section:
    """One required section of a handshake file."""

    key: str
    title: str
    why: str
    #: True when silence in this section is ambiguous rather than simply
    #: absent — these get the strictest check, because "I didn't mention it"
    #: and "nothing changed" are different answers and only one is safe.
    must_be_explicit: bool = False
    #: Heading keywords that count as this section being present. Used for the
    #: OUTBOUND sections, whose headings are human prose rather than a letter.
    #: Empty for inbound sections, which match on their letter key.
    keywords: tuple[str, ...] = ()
    #: An LSL statement that also counts: a ``TERM set`` IS a close condition (A1).
    statement: re.Pattern[str] | None = None


# What cyanrip must send us (protocol §4). The letters are the section keys the
# fork writes as `## A`, `## §A`, `## A.` etc. — the matcher is lenient about
# the decoration and strict about the content.
#
# EVERY INBOUND SECTION CARRIES `keywords`, AND THAT IS NOT DECORATION. A
# single-letter key matched positionally validates the *label*, not the subject,
# and it failed in both directions on round 6:
#
#   * §I ("Provider contract") passed because a line of their prose began
#     "I wrote, of your continuation-line sweep:". The provider contract was in
#     that file — as Appendix 2 — so the check reported the right answer for the
#     wrong reason and would have passed with the appendix deleted.
#   * §G ("Revert-proof") passed because they lettered an unrelated section
#     "## G. Asks back". The word "revert" appears **zero** times in the whole
#     file. The checker reported 1 problem; there were 2.
#
# So the letter now has to be a real heading, and the section's *subject* has to
# appear somewhere in the document. The letter answers "did they label it", the
# keywords answer "did they write it", and only the pair is a check. This is the
# "can it be satisfied by finding nothing?" question applied to our own gate —
# which is the one place it had never been asked.
INBOUND_SECTIONS: tuple[Section, ...] = (
    Section(
        "A",
        "Pin",
        "repo, branch, commit SHA, exact --version output",
        keywords=("pin", "commit"),
    ),
    Section(
        "B",
        "Answers",
        "every question, each marked measured / read-from-source / unverified",
        keywords=("measured", "read from source", "read-from-source"),
    ),
    Section(
        "C",
        "Changes",
        "one row per commit, flagging any that alter log text",
        keywords=("commit", "release contains", "changes"),
    ),
    Section(
        "D",
        "Log-format delta",
        '"no changes" must be written out — silence is ambiguous',
        must_be_explicit=True,
        keywords=("log-format", "log format"),
    ),
    Section(
        "E",
        "Golden log",
        "regenerated + the command, if D changed",
        keywords=("golden",),
    ),
    Section(
        "F",
        "Verification",
        "proven (with how) vs not proven (with what it takes)",
        # `proven` IS THE SUBJECT WORD, AND OMITTING IT REJECTED A CONFORMING LAP.
        # This entry's own description says "proven (with how) vs not proven (with
        # what it takes)" and the keyword list then required a *different* word.
        # Round 16 lap 1 headed the section "Proven, and not" and wrote exactly
        # what the description asks for — "**Proven here**, each with the method"
        # against "**Not proven, and no green suite implies otherwise**" — and
        # `--check` reported §F ABSENT. The section letters are OURS, not the
        # shared protocol's (`docs/handshake-protocol.md` defines no A–J table),
        # so this was our expectation failing to recognise its own subject.
        #
        # Round 6's lesson was that a check can pass for the wrong reason. This is
        # its mirror: a check can FAIL for the wrong reason, and that is the more
        # expensive direction here, because the peer is then asked to change a
        # conforming file. `proven` is precise rather than loose — it is not a
        # prefix of §G's "revert-proof"/"revert-proved", so widening to it does
        # not let §G stand in for §F.
        keywords=("verif", "proven"),
    ),
    Section(
        "G",
        "Revert-proof",
        "per behavioural fix; a 'no' is fine, a blank is not",
        keywords=("revert",),
    ),
    Section(
        "H",
        "Found in our output",
        '"nothing found" must be written out',
        must_be_explicit=True,
        keywords=("found in", "nothing found", "your output", "our output"),
    ),
    Section(
        "I",
        "Provider contract",
        "the mirror of our consumer contract",
        # `provider-contract` is the hyphenated spelling of the artifact's own
        # FILENAME, and leaving it out made this check report ABSENT on a lap whose
        # §4 was *entirely about* the provider contract and found a defect in it
        # (round 15 lap 1, `PROVIDER-CONTRACT.md` at `978f9b0`). A subject floor
        # that cannot recognise the subject when it is named by its filename is the
        # false-positive twin of §G's "Asks back": that one passed for the wrong
        # reason, this one failed for the wrong reason, and a gate that cries wolf
        # gets an allowlist and stops meaning anything.
        keywords=("provider contract", "provider-contract"),
    ),
    Section(
        "J",
        "Questions back",
        "their open questions to us",
        keywords=("question", "ask"),
    ),
)

# WHAT AN INBOUND **OPENER** MUST CARRY — WHICH IS NOT THE A–J TABLE ABOVE.
#
# The A–J table describes a RETURN FILE: the fork's reply to a round file of
# ours, answering our questions (§B), reporting on a new build (§C/§D/§E/§G) and
# on what they found in our output (§H). Since `handshake-protocol.md` §1a went
# normative in v3, **the provider opens**, so their lap 1 is not a reply at all —
# it is the document that mints the round. Applying a reply's table to an opener
# is a category error, and it was one we made on every opener but one:
#
#     round 15 lap 1: 9 problems      round 17 lap 1: 10 problems
#     round 16 lap 1: 0 problems      round 18 lap 1: 10 problems
#                                     round 19 lap 1:  9 problems
#
# Nine of the thirteen inbound lap-1 files on disk fail our own checker, and all
# of the last five but one. Round 16 is the lone pass because it happened to
# letter its sections `## A`…`## J`; the others number theirs `## 0.`…`## 7.`,
# which is what an opener has looked like since round 15. Every one of those
# complaints is ours, not theirs.
#
# WHAT THIS DELIBERATELY GIVES UP, SAID OUT LOUD RATHER THAN QUIETLY (the
# "scoping a sweep is fine, scoping it silently is the defect" rule): the §D
# log-format and §H found-in-your-output EXPLICITNESS floors no longer run on an
# opener. Re-adding them by keyword was tried against the artifacts and refused:
# round 17 lap 1 carries the log-format delta in full — a three-row table of
# exactly which lines moved, with `git show` citations — and the phrase "log
# format" appears nowhere in it. A keyword floor would have reported ABSENT on a
# MODEL section, which is the expensive direction of wrong (the peer is then
# asked to change a conforming file; see §F's note above). The replacement is a
# FIELD, not a phrase — `HANDSHAKE-BREAKING`, which both sides already emit and
# which round 17 lap 1 used correctly — and it is proposed to them rather than
# imposed, because the opener's shape is theirs to declare.
#
# The floor is small on purpose, but it is a floor: an opener that fixes no close
# condition is the failure S-13/R1 exists to prevent, and it is the one property
# a lap 1 cannot be a lap 1 without. `HANDSHAKE-PIN` is already required of every
# file by `REQUIRED_WIRE_FIELDS`, so the round's subject is checked without a
# second, letter-shaped copy of the same requirement here.
#: An LSL close condition, stated as a statement rather than in prose.
_TERM_SET_STATEMENT: Final[re.Pattern[str]] = re.compile(r"^S\d{1,3} TERM set:", re.M)

OPENER_SUBJECTS: tuple[Section, ...] = (
    Section(
        "R1",
        "Close conditions",
        "fixed in lap 1 and cannot grow (handshake-protocol.md §6a-bis R1 / S-13) "
        "— a round with no closing condition is round 7 again",
        keywords=("close condition", "close-condition", "acceptance criteri"),
        statement=_TERM_SET_STATEMENT,  # round 36 lap 1's S18, without the phrase
    ),
)


# What we must send them (protocol §3).
#
# Outbound headings are prose written by a human ("## §3 · What I fixed on my
# side — drop these from your list"), not single letters, so these are matched
# by KEYWORD rather than by the anchored letter pattern the inbound sections
# use. Each entry's `keywords` are the alternatives that count as that section
# being present; matching is case-insensitive and looks only at heading lines,
# so a passing mention in body prose cannot satisfy a section.
#
# The first version of this checker matched on the internal key and rejected our
# own skeleton *and* the real round-4 file — a validator can be wrong in the
# direction of over-strictness too, and that direction is worse, because the fix
# people reach for is switching it off.
OUTBOUND_SECTIONS: tuple[Section, ...] = (
    Section(
        "Corrections",
        "Corrections",
        "anything we sent that was wrong, stated early",
        keywords=("correction",),
    ),
    Section(
        "Confirmations",
        "Confirmations",
        "their claims we checked, and how",
        # `re-derived`, `reproduced` and `verified` ARE the subject, and omitting
        # them rejected a conforming lap of our own. Round 19 lap 2 headed this
        # section *"Your claims, re-derived rather than accepted"* and did exactly
        # what the description asks — three of the peer's claims run against their
        # own tree, with the commands — and `--check` reported it missing. Same
        # failure as §F on the inbound side, in the same file, one direction over:
        # a check can fail for the wrong reason, and that is the expensive
        # direction because the output is an instruction to rewrite a file that
        # was already right.
        keywords=(
            "confirmation",
            "confirmed",
            "re-derived",
            "rederived",
            "reproduced",
            "verified",
        ),
    ),
    Section(
        "Fixed",
        "What we fixed",
        "so they can drop it from their list",
        keywords=("what i fixed", "what we fixed", "fixed on"),
    ),
    Section(
        "Requirements",
        "Requirements",
        "binding terms for the pin",
        keywords=("requirement",),
    ),
    Section(
        "Asks",
        "Behaviour asks",
        "separated from questions",
        keywords=("ask",),
    ),
    Section(
        "Questions",
        "Questions",
        "numbered, so they can answer numbered",
        keywords=("question",),
    ),
    Section(
        "NotAsking",
        "Explicitly not asking",
        "so they do not spend effort",
        keywords=("not asking",),
    ),
    Section(
        "ReturnSpec",
        "The return-file spec",
        "inline — they do not have this repo",
        keywords=("return file", "return-file"),
    ),
    Section(
        "Rigour",
        "The shared rigour bar",
        "both sides hold to it",
        keywords=("rigour", "rigor"),
    ),
)


def _heading_pattern(key: str) -> re.Pattern[str]:
    """Match a markdown heading introducing section ``key``.

    Lenient about decoration — ``## A``, ``### §A —``, ``## A. Pin``, ``**A**``
    all count — because the fork is a different project with its own habits and
    rejecting a complete file over a heading style would be theatre. Bounded
    quantifiers throughout, per the project rule.

    **A heading marker is now REQUIRED** (``#``, ``**`` or ``§``). The first
    version accepted a bare letter at the start of a line, which meant an
    ordinary English sentence satisfied a required section: their round-6 file's
    §I was credited to the line *"I wrote, of your continuation-line sweep:"*.
    Prose beginning with "A ", "I " or "We " is normal writing, and a validator
    that reads it as structure launders a missing section as a present one.
    """
    esc = re.escape(key)
    return re.compile(
        rf"^\s{{0,3}}(?:#{{1,6}}\s*(?:§\s*)?|\*\*\s*(?:§\s*)?|§\s*)"
        rf"{esc}\b[.):\s—-]{{0,4}}",
        re.MULTILINE | re.IGNORECASE,
    )


def _section_body(text: str, key: str, all_keys: tuple[str, ...]) -> str | None:
    """Text under section ``key``, up to the next section heading. None if absent."""
    match = _heading_pattern(key).search(text)
    if match is None:
        return None
    start = match.end()
    end = len(text)
    for other in all_keys:
        if other == key:
            continue
        nxt = _heading_pattern(other).search(text, start)
        if nxt is not None:
            end = min(end, nxt.start())
    return text[start:end].strip()


# Phrases that make a "nothing to report" section explicit rather than silent.
_EXPLICIT_NOTHING = (
    "no change",
    "no changes",
    "unchanged",
    "nothing found",
    "nothing to report",
    "none found",
    "no issues",
    "identical",
)


def _safe_read(path: Path) -> str:
    """File text, or ``""``. Used by probes that run *before* the real read, whose
    job is to report an unreadable file properly."""
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def check_opener(*paths: Path) -> list[str]:
    """Return a list of problems with an inbound **opener** (a lap 1).

    Separate from :func:`check_inbound`'s A–J sweep because an opener is a
    different document — see ``OPENER_SUBJECTS``. Checks subjects only, never
    section letters: how an opener numbers itself is the fork's to decide, and
    round 15 lap 1 headed its close conditions ``## H.`` while round 19 lap 1
    headed the same subject ``## 0.``. Both are conforming; a letter-keyed check
    would have called one of them missing and the other the wrong section.

    Never raises: a malformed file produces a report, not a traceback.
    """
    problems: list[str] = []
    if not paths:
        return ["no opener file given"]
    text = "\n\n".join(_safe_read(path) for path in paths)
    if not text.strip():
        return [f"{paths[0]} is empty"]
    lowered = text.casefold()
    for subject in OPENER_SUBJECTS:
        stated = subject.statement is not None and bool(subject.statement.search(text))
        if not stated and not any(k in lowered for k in subject.keywords):
            problems.append(
                f"opener is missing its {subject.title} — none of "
                f"{list(subject.keywords)} appears anywhere in the file "
                f"— {subject.why}"
            )
    return problems


def check_inbound(*paths: Path) -> list[str]:
    """Return a list of problems with a received cyanrip handshake round.

    Empty list means it satisfies the protocol. Never raises on content — a
    malformed file must produce a *report*, not a traceback, or the checker
    becomes something people stop running.

    Several paths are treated as **one round delivered in parts**, which round 6
    was: the return file, then an amendment hours later that moved the pin
    because the first pin returned silence on disc images. Requiring the
    amendment to restate all ten sections would make the honest thing (send the
    correction immediately) score worse than the dangerous thing (fold it into
    the next round). Sections are satisfied by any file in the set; the *newest*
    file wins where both speak, which is what "supersedes" means.
    """
    problems: list[str] = []
    if not paths:
        return ["no inbound file given"]
    # The shared wire header (protocol §8.2), required from round 7 on. Checked
    # per-file rather than across the set: a header is per-document metadata, not
    # a section a later amendment can supply on an earlier file's behalf.
    for path in paths:
        num = round_number(path)
        if num is not None and num not in THEIR_PRE_HEADER_ROUNDS:
            problems.extend(check_wire_header(path, expect_from="cyanrip-fork"))
        problems.extend(pre_commit_problems(_safe_read(path), path.name))
        problems.extend(shared_version_problems(path, ours=False))  # R382, R387
    # A MID-ROUND LAP IS NOT A FULL ROUND FILE, and demanding all ten sections of
    # one is the over-strictness this checker's own notes warn about — the failure
    # whose fix people reach for is switching the checker off. A round opens with a
    # complete file (lap 1) and then both sides exchange *replies*, each scoped to
    # what it answers; round 7 lap 2 legitimately has no golden log and no §C
    # commit table because nothing about those changed in that exchange.
    #
    # `HANDSHAKE-LAP` is what makes this decidable rather than a judgement, which
    # is the field earning its place: if every file in the set declares a lap above
    # 1, the section sweep does not apply. A set containing a lap-1 file is a full
    # round and is swept as before.
    laps = [wire_fields(_safe_read(path)).get("HANDSHAKE-LAP") for path in paths]
    if laps and all(lap and lap.strip().isdigit() and int(lap) > 1 for lap in laps):
        if not problems:
            return []
        return problems
    # A SET CONTAINING A LAP 1 IS AN **OPENER**, NOT A FULL ROUND FILE — see
    # `OPENER_SUBJECTS` for the measurement that says so and for what this
    # deliberately stops checking. The opener floor runs instead of the A–J
    # sweep, never as well as it: two tables applied to one document would
    # reproduce the phantom complaints this branch exists to remove.
    if any(lap and lap.strip().isdigit() and int(lap) == 1 for lap in laps):
        problems.extend(check_opener(*paths))
        return problems
    texts: list[str] = []
    for path in paths:
        try:
            texts.append(path.read_text(encoding="utf-8", errors="replace"))
        except OSError as exc:
            return [f"cannot read {path}: {exc}"]
        if not texts[-1].strip():
            return [f"{path} is empty"]
    text = "\n\n".join(texts)

    keys = tuple(s.key for s in INBOUND_SECTIONS)
    lowered_all = text.casefold()
    for section in INBOUND_SECTIONS:
        body = _section_body(text, section.key, keys)
        # The SUBJECT floor, checked against the whole document rather than the
        # section body. A round may reletter its sections — the fork's round 6
        # ran A–H with the provider contract as an appendix — and rejecting a
        # complete file over its numbering would be theatre. What may not happen
        # is a required subject going unwritten while a same-lettered section
        # covers something else. "revert" appearing zero times in a file whose
        # §G is headed "Asks back" is a missing section, not a naming quibble.
        subject_written = not section.keywords or any(
            k in lowered_all for k in section.keywords
        )
        if not subject_written:
            problems.append(
                f"§{section.key} ({section.title}) is ABSENT — none of "
                f"{list(section.keywords)} appears anywhere in the file"
                + (
                    f", though a section is lettered {section.key}"
                    if body is not None
                    else ""
                )
                + f" — {section.why}"
            )
            continue
        if body is None:
            problems.append(
                f"§{section.key} ({section.title}) is MISSING — {section.why}"
            )
            continue
        if len(body) < MIN_SECTION_CHARS:
            problems.append(
                f"§{section.key} ({section.title}) is present but has "
                f"{len(body)} chars of content — {section.why}"
            )
            continue
        if section.must_be_explicit:
            lowered = body.casefold()
            # Either it reports something substantial, or it explicitly says
            # there is nothing. What it may not do is trail off.
            says_nothing_explicitly = any(p in lowered for p in _EXPLICIT_NOTHING)
            if len(body) < 200 and not says_nothing_explicitly:
                problems.append(
                    f"§{section.key} ({section.title}) is short and does not "
                    f"explicitly state the null case — {section.why}"
                )
    return problems


_HEADING_LINE = re.compile(r"^\s{0,3}#{1,6}\s+(?P<text>.{1,200})$", re.MULTILINE)


def _headings(text: str) -> list[str]:
    """Every markdown heading's text, lower-cased.

    Only headings — a section is "present" when it has a heading, not when the
    word appears somewhere in a paragraph. Otherwise an outbound file that
    merely *mentions* corrections would pass the corrections check.
    """
    return [m.group("text").casefold() for m in _HEADING_LINE.finditer(text)]


#: The sections a lap of OURS must carry when it is a **reply** — which, since
#: `handshake-protocol.md` §1a went normative, is every lap we send.
#:
#: `OUTBOUND_SECTIONS` above describes the document we used to send when **we**
#: opened rounds: it asks for a return file (*"inline — they do not have this
#: repo"*), states *Requirements* — *"binding terms for the pin"* — and sets out
#: a *shared rigour bar*. All three are an opener's work, and §1a gave the
#: opening to the provider. Applying that list to a reply is the mirror of the
#: defect `OPENER_SUBJECTS` documents on the inbound side, and it is measured the
#: same way: **9 of our 32 committed outbound laps fail our own outbound
#: checker**, every one of them for sections a reply has no business carrying.
#:
#: Two of those three are not merely misplaced, they are FALSE. *"They do not
#: have this repo"* was wrong for the entire life of this protocol — both repos
#: are public and either side can read the other, which cost round 12 a whole
#: round to a mechanism we could simply have read. And the *shared rigour bar* now
#: lives in `docs/seam-rules.md` and `docs/OWNERSHIP.md`, jointly owned, where
#: restating it in each lap would be a second copy that can drift.
#:
#: WHAT THE NARROWING GIVES UP, SAID OUT LOUD: *What we fixed* is no longer
#: required. A lap that fixed nothing is legitimate and demanding the section
#: makes claiming a fix mandatory — R5's objection to a spec that requires
#: questions, applied to a spec that requires repairs. The honesty obligation it
#: was standing in for is *Corrections*, which stays and which a reply genuinely
#: always owes.
REPLY_SECTIONS: tuple[Section, ...] = tuple(
    section
    for section in OUTBOUND_SECTIONS
    if section.key in {"Corrections", "Confirmations", "Questions", "NotAsking"}
)


def check_outbound(text: str) -> list[str]:
    """Return a list of problems with an outbound file we are about to send.

    Matched by heading keyword, not by exact title: the real files carry
    numbered, em-dashed headings written for a reader, and a checker that
    demanded an exact string would reject every genuine round. Strictness is
    spent on *presence of the section*, not on its wording.
    """
    problems: list[str] = []
    headings = _headings(text)
    # A LAP OF OURS IS A REPLY, and is held to the reply floor. The full list is
    # kept for a lap 1 of ours — §1a's E3 lets the operator hand us the opening in
    # writing, and an opener really does owe all of it — and for a file whose lap
    # cannot be read, which fails closed to the stricter spec.
    lap = wire_fields(text).get("HANDSHAKE-LAP", "")
    is_reply = lap.strip().isdigit() and int(lap) > 1
    sections = REPLY_SECTIONS if is_reply else OUTBOUND_SECTIONS
    for section in sections:
        needles = section.keywords or (section.title.casefold(),)
        if not any(n in heading for heading in headings for n in needles):
            problems.append(f"outbound is missing '{section.title}' — {section.why}")
    return problems


#: Which checker a file belongs to, decided by the directory it lives in.
#: Direction is a property of *where the file is*, not of what it says, because
#: the wire header is exactly the thing a malformed file gets wrong — routing on
#: `HANDSHAKE-FROM` would send a file with a mistyped header to the checker that
#: cannot see the mistake. The header is still checked, just not trusted to route.
_DIRECTION_BY_DIR: Final[dict[str, str]] = {
    "outbound": "outbound",
    "inbound": "inbound",
    "verified": "verified",
}


def direction_of(path: Path) -> str:
    """Whether ``path`` is a file we sent, one we received, or a verification.

    Falls back to ``HANDSHAKE-FROM`` only when the file is not in one of the three
    known directories — someone checking a draft in a scratch folder should still
    get the right spec rather than a confusing wall of inbound-only complaints.
    """
    by_dir = _DIRECTION_BY_DIR.get(path.parent.name)
    if by_dir is not None:
        return by_dir
    sender = wire_fields(_safe_read(path)).get("HANDSHAKE-FROM", "").strip()
    return "inbound" if sender == "cyanrip-fork" else "outbound"


def check_outbound_paths(*paths: Path) -> list[str]:
    """Validate files **we** are about to send, against the outbound spec.

    This exists because :func:`check_outbound` had no caller. It was written,
    tested as a function, and never wired to the command line, so ``--check`` ran
    the *inbound* spec against everything — and an outbound file checked that way
    reports six sections "missing" that the outbound spec never asks for, plus a
    wrong-sender complaint. A reviewer seeing seven problems on a correct file
    learns to distrust the checker, which is worse than having no checker.

    The same shape as the ``RipHandle.cancel`` that was fully implemented and
    called from nowhere: grep for a call site before believing a capability is
    reachable.
    """
    problems: list[str] = []
    if not paths:
        return ["no outbound file given"]
    for path in paths:
        num = round_number(path)
        # Rounds 1-6 predate the shared wire header; requiring it of them would
        # fail files that were correct when sent.
        if num is not None and num not in OUR_PRE_HEADER_ROUNDS:
            problems.extend(check_wire_header(path, expect_from="platterpus"))
        text = _safe_read(path)
        if not text.strip():
            problems.append(f"{path} is empty")
            continue
        problems.extend(check_outbound(text))
        if num is not None and num >= PIN_ROLL_TRIGGER_FROM_ROUND:
            problems.extend(pin_policy_problems(text, path.name))
        problems.extend(pre_commit_problems(text, path.name))
        problems.extend(next_round_opener_problems(text, path.name))
        # TASKS R381 and R382, each from its own floor: well-formed LSL, and the
        # shared-file versions the protocol the lap declares names (R387).
        problems.extend(lsl_gate_problems(path))
        problems.extend(shared_version_problems(path, ours=True))
        problems.extend(standing_gate_problems(path))
    return problems


def standing_gate_problems(path: Path) -> list[str]:
    """A lap of ours says where everything stands (TASKS R449; `lap_standing.py`), and
    is laid out as the shared format says (R463; `lap_sections.py`)."""
    _laplang_on_path()
    from lap_sections import section_problems
    from lap_standing import standing_problems

    asked = (_safe_read(path), _gate_place(path), path.name)
    return standing_problems(*asked) + section_problems(*asked)


def next_round_opener_problems(text: str, where: str) -> list[str]:
    """§1a: a lap of ours may not hand the next round's opening to us or "either"
    side without the operator's E3 override (TASKS R171; the rule and its narrowing
    are `next_round_opener.py`'s). Given every declaration, duplicates kept."""
    _laplang_on_path()
    from next_round_opener import opener_problems

    declared = [
        (m.group("key"), m.group("value"))
        for m in _WIRE_FIELD.finditer(_strip_fences(text))
    ]
    return opener_problems(declared, where)


def check_verification_paths(*paths: Path) -> list[str]:
    """Validate a verification file — the one that actually closes a round.

    A verification's job is narrower than a round file's: declare a verdict, and
    declare it in the bolded form the gate reads. The failure this catches is the
    one the protocol calls out as worse than a missing section — a file that reads
    like a close to a human and carries no verdict a gate can find.
    """
    problems: list[str] = []
    if not paths:
        return ["no verification file given"]
    for path in paths:
        num = round_number(path)
        if num is not None and num not in OUR_PRE_HEADER_ROUNDS:
            problems.extend(check_wire_header(path, expect_from="platterpus"))
        text = _safe_read(path)
        if not text.strip():
            problems.append(f"{path} is empty")
            continue
        if verification_verdict(text) is None:
            problems.append(
                f"{path.name}: no verdict — a verification file must state a "
                "bolded '**GO on <pin>' or '**HOLD on <pin>' at a line start. "
                "A missing verdict fails closed and leaves the round OPEN."
            )
    return problems


def _fork_pin() -> str:
    """The fork commit this round is ABOUT, read from the product, never retyped.

    A skeleton that names a pin the code does not build is the drift this whole
    protocol exists to prevent, so the value comes from `deps/fork_source.py`.

    **Which constant, and why it is not always `FORK_PIN`.** `HANDSHAKE-PIN` is
    the pin *under review for the round* — the fork's own lap 1 of round 15 puts
    `978f9b0` there while their production history holds others. This function
    returned `FORK_PIN` unconditionally, which is the same value **only while no
    round is open**, because closing a round is the act of making them equal. So
    the field was right for fourteen rounds by coincidence of timing and would
    have gone out naming `d9c058c` into a round whose entire subject is
    `978f9b0` — our own skeleton contradicting the lap it was written to answer.

    Same defect class as the acceptance header's (`tests/test_rig_scripts.py`,
    2026-09-01): two surfaces answering *"which build is this about?"* from two
    constants that agree until the day they do not. `CLAUDE.md`: *do two surfaces
    answer this question, and do they use the same key?*
    """
    from platterpus.deps import fork_source

    if fork_source.a_round_is_reviewing_a_build():
        return fork_source.PIN_UNDER_REVIEW
    return fork_source.FORK_PIN


def _fork_banner() -> str:
    """The exact banner the ROUND'S build prints. Same reason as :func:`_fork_pin`.

    Branches on the same predicate, and it has to: `HANDSHAKE-RIPPER-VERSION` and
    `HANDSHAKE-PIN` are two halves of one statement, so one following the round
    and the other following production would have emitted
    `+platterpus.10 (…gd9c058c)` beside `HANDSHAKE-PIN: 978f9b0` — a banner and a
    pin that no single binary has ever printed together. Composed from
    `UNDER_REVIEW_TARGET`, whose `pin` and `version` are held to the newest
    inbound lap as a pair rather than separately.
    """
    from platterpus.deps import fork_source

    if fork_source.a_round_is_reviewing_a_build():
        target = fork_source.UNDER_REVIEW_TARGET
        return f"cyanrip {target.version} ({fork_source.FORK_BRANCH}-g{target.pin})"
    return fork_source.FORK_EXPECTED_BANNER


def _fork_approved_version() -> str:
    """The cyanrip release a lap is addressed to: the one the two sides last approved.

    Not the build under review, which is what ``HANDSHAKE-RIPPER-VERSION`` names and
    which the fork may not have released yet (round 47 lap 2 was written for `.40`
    and addressed to `.39` for that reason).
    """
    from platterpus.deps import fork_source

    return fork_source.FORK_EXPECTED_BANNER.split(" (")[0]


def our_pin() -> str:
    """The Platterpus commit that made this tree ``__version__`` — our `OUR-PIN`.

    **This function exists because the field was filled by copying the previous
    lap, and the value being copied was the wrong project's.** `HANDSHAKE-OUR-PIN`
    pairs with `HANDSHAKE-OUR-VERSION` (§5): it disambiguates *which build* of a
    version string, so it is a commit in **this** repository. Nine of our sent laps
    declared `ddf7ac3` there — the fork's `0.9.4-rc1+platterpus.5`, i.e. the cyanrip
    build we pin *to*, which belongs in `HANDSHAKE-PIN`. The fork found it in round
    14 lap 17 §H2a. `_fork_pin()` above has been read from the product since the day
    it was written for exactly this reason; the field naming *us* had no such
    source, so it drifted while the field naming *them* could not.

    Derived by pickaxe on the version literal rather than by "the last commit that
    touched `__init__.py`", which answers a different question and would name an
    ordinary export change. The pickaxe is self-checking: it can only return a
    commit that introduced *this* version string.

    Returns a 7-character sha, matching the width already on the wire. Raises
    rather than guessing: a wrong pin is the defect this replaces, and a skeleton
    that refuses to emit is cheaper than one that emits a plausible lie.
    """
    from platterpus import __version__ as _app_version

    # **THE PUBLISHED HISTORY IS SEARCHED FIRST, and that ordering is the whole
    # point.** Until 2026-09-26 this repository squash-merged, so every commit on
    # a session branch was DISCARDED at merge and replaced by one new commit on
    # the default branch. Session branches now merge with a merge commit, but a
    # branch commit is still not on `main` until that merge happens, and the peer
    # reads `main`. A pin taken from the branch names a commit only the
    # author's clone can be sure of: `git cat-file -e` passes locally and the value is unfetchable
    # for the peer, which is the opposite of what a pin is for.
    #
    # Measured, not reasoned: lap 18 went out declaring `ed4f300`, taken from the
    # branch by the first version of this function. After the squash-merge that sha
    # was unreachable from `main`, CI's own pin check failed on all four matrix
    # legs, and the commit that actually carries `0.6.28` is `b524936`. Same defect
    # class as the one this function was written to fix — a value that is correct
    # about the wrong scope.
    #
    # `origin/main` before `main` because a local `main` can lag the remote; the
    # unrestricted search is last and is only reached before a bump is merged, when
    # a branch sha is the only answer that exists.
    for scope in (["origin/main"], ["main"], []):
        found = subprocess.run(
            [
                "git",
                "log",
                "-1",
                "--format=%h",
                # `-S<literal>` counts occurrences of the string; `--pickaxe-regex`
                # is deliberately off so a dotted version matches literally. `-1` in
                # reverse-chronological order gives the most recent introduction,
                # which is the right one if a version were ever re-cut.
                f"-S{_app_version}",
                *scope,
                "--",
                "src/platterpus/__init__.py",
            ],
            cwd=_REPO_ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
        sha = found.stdout.strip()
        if found.returncode == 0 and sha:
            return sha[:7]

    raise RuntimeError(
        f"cannot resolve HANDSHAKE-OUR-PIN: no commit in this repository "
        f"introduces __version__ = {_app_version!r} into src/platterpus/"
        f"__init__.py. If the bump is staged but not committed, commit it "
        f"first — the field names a commit, and an uncommitted tree has none."
    )


#: **What our code does with a round's approval, said ONCE, so no lap of ours can
#: promise something else.** Round 24 lap 2 wrote, by hand, that our `FORK_PIN` would
#: roll *"when round 24 closes on BOTH gates — on your pre-committed next lap"*. Our
#: suite does something different and says so in its own failure text:
#: :data:`PIN_ROLL_ENFORCED_BY` binds the constant to OUR gate's CLOSED and forbids
#: waiting, because a closed round whose pin has not rolled stamps the approved build
#: `unapproved`. Under v5 the two gates close on different laps (see
#: :data:`CLOSED_ONE_LAP_EARLY_NOTE`), so the promise and the code parted by one lap
#: and the lap — already sent, and immutable — was the half that was wrong.
#:
#: So the trigger is a constant the emitter writes into every lap, and
#: :func:`pin_policy_problems` refuses an outbound lap from
#: :data:`PIN_ROLL_TRIGGER_FROM_ROUND` on that does not carry it. The rest of the field
#: stays prose — WHEN the release that ships the pin goes out is a judgement per round,
#: and the placeholder asks for it — but the trigger is not ours to restate by hand.
PIN_ROLL_TRIGGER: Final[str] = (
    "Our `FORK_PIN` rolls to the pin a round approves when OUR gate reads that "
    "round CLOSED"
)
#: The check that implements :data:`PIN_ROLL_TRIGGER`, named so the sentence carries
#: its own citation; a test asserts the named function exists.
PIN_ROLL_ENFORCED_BY: Final[str] = (
    "tests/test_fork_source.py::"
    "test_the_pin_is_the_one_the_newest_closed_handshake_round_verified"
)
#: The first round whose outbound laps must carry :data:`PIN_ROLL_TRIGGER`. Round 24's
#: lap 2 is sent and immutable, and is corrected in prose in our next lap instead.
PIN_ROLL_TRIGGER_FROM_ROUND: Final[int] = 25


def pin_policy_problems(text: str, where: str) -> list[str]:
    """Why an outbound lap's ``HANDSHAKE-PIN-POLICY`` does not state our real trigger.

    Empty when the field carries :data:`PIN_ROLL_TRIGGER` verbatim. Reports rather than
    raises, like every other check here.
    """
    value = wire_fields(text).get("HANDSHAKE-PIN-POLICY")
    if value is None:
        return [
            f"{where}: declares no HANDSHAKE-PIN-POLICY — from round "
            f"{PIN_ROLL_TRIGGER_FROM_ROUND} our laps state the roll trigger our code "
            f"enforces ({PIN_ROLL_ENFORCED_BY})"
        ]
    if value == AMBIGUOUS:
        return [f"{where}: HANDSHAKE-PIN-POLICY is declared more than once"]
    if PIN_ROLL_TRIGGER not in value:
        return [
            f"{where}: HANDSHAKE-PIN-POLICY does not state the roll trigger our code "
            f"enforces — it must carry {PIN_ROLL_TRIGGER!r} verbatim "
            f"({PIN_ROLL_ENFORCED_BY}). Round 24 lap 2 promised a different trigger "
            "by hand, and the code did what the code does."
        ]
    return []


#: The first round whose laps our gate holds to R6 (`handshake-protocol.md`, R6: a
#: pre-commit is mandatory from lap 5, and it names an EVENT, never a lap number).
#: TASKS row C5: nothing refused either half before, and the record shows why it
#: mattered — most laps from the fifth carry no pre-commit in R6's form at all.
#: From the NEXT round rather than retroactively: a gate that starts refusing sent
#: laps changes what they meant when they were sent.
R6_GATE_FROM_ROUND: Final[int] = 29

#: The lap from which R6 requires a pre-commit.
R6_FROM_LAP: Final[int] = 5

#: One character of a pre-commit's subject: anything but a line end or a
#: sentence end. A dot followed directly by a letter or digit ends no sentence —
#: "v0.6.62", "e.g", "round-28-lap-05.md" — so it may stand in the subject (review
#: finding R15, 2026-09-28: "Our next lap after v0.6.62 ships is `GO` unless the
#: run fails" was read as carrying no pre-commit, because the dots stopped it).
_SUBJECT_CHAR: Final[str] = r"(?:[^.\n]|\.(?=\w))"

#: A pre-commit in R6's form, in prose, anywhere in a lap (an LSL `WILL`'s
#: sentence included): some lap of the writer's "is `GO` unless" something. The
#: subject may be long — our round 28 lap 4 wrote "Our lap after the Full acceptance run's
#: bundle is committed to our tree is `GO` unless …" — so it is allowed up to one
#: sentence. The structured form, a `WILL` with `verdict: GO` and `unless:`, is
#: read by LSL's own parser instead (:func:`_lsl_structured_wills`).
_PRE_COMMIT: Final[re.Pattern[str]] = re.compile(
    rf"\blap\b{_SUBJECT_CHAR}{{0,200}}?\bis\s+[`*_]*GO[`*_]*\s+unless\b",
    re.IGNORECASE,
)

#: The shape R6 forbids by name: the bound lap given as a NUMBER ("our lap 15 is
#: `GO` unless"), which the writer's own later choices can overtake. A peer's lap
#: number inside the event ("the first lap we send after receiving your lap 10")
#: is R6's own example of the right form, and does not match.
#:
#: **"Our lap N" must be the SUBJECT of "is GO unless", not merely come before it.**
#: So nothing between them may be another lap, a quotation mark, a colon or a
#: semicolon, each of which starts a new clause with its own subject. Without that,
#: a lap RECALLING a correct pre-commit was refused for it: the fork's round 21 lap
#: 5 reads *Our lap 3 bound us: "our next lap is `GO` unless …"*, whose subject is
#: "our next lap", R6's own form (review finding R12, 2026-09-28). The price, said
#: out loud: "our lap 15, after your lap 10, is `GO` unless" is not refused, because
#: a regular expression cannot tell that clause from the recall.
_PRE_COMMIT_BY_NUMBER: Final[re.Pattern[str]] = re.compile(
    r"\bour\s+lap\s+\d+\b(?:(?!\blap\b)(?![\"“”:;])"
    rf"{_SUBJECT_CHAR}){{0,120}}?"
    r"\bis\s+[`*_]*GO[`*_]*\s+unless\b",
    re.IGNORECASE,
)

#: "Our lap 15" in a structured pre-commit's `when:` — the numbered form, said in
#: a field instead of a sentence.
_OUR_LAP_NUMBER: Final[re.Pattern[str]] = re.compile(
    r"\bour\s+lap\s+\d+\b", re.IGNORECASE
)

#: A QUOTATION in a lap's prose, for :func:`_unquoted`: a span between straight
#: double quotes, or between curly ones. What is NOT a quotation mark, on purpose:
#: a backtick, which marks code and is how R6's own form writes `GO`; a single
#: quote, which is also an apostrophe ("the Full acceptance run's bundle"); and a `>`
#: blockquote, which the fork uses to set out its OWN pre-commit (their round 21
#: lap 3: "> **Our next lap is `GO` unless the hardware session fails …"). A code
#: span is matched first and kept as it is, so a `"` inside backticks opens no
#: quotation.
#: Each span is bounded at 4000 characters (2026-10-21): unbounded, a `“` that
#: never closes made every search attempt scan to the end of the paragraph, which
#: `tests/test_regex_bounded_time.py` measured growing faster than the input. A
#: real quotation in a lap is a few hundred characters; the paragraph split below
#: already ends every span at a blank line.
_QUOTATION_OR_CODE: Final[re.Pattern[str]] = re.compile(
    r"(?P<code>`[^`\n]{0,4000}`)|\"[^\"]{0,4000}\"|“[^”]{0,4000}”"
)

#: A blank line: where a paragraph ends. No quotation runs past one, so a stray
#: `"` (an inch mark, a typo) can hide at most the rest of its own paragraph.
_PARAGRAPH_BREAK: Final[re.Pattern[str]] = re.compile(r"(\n[ \t]*\n)")


def _unquoted(body: str) -> str:
    """``body`` with every quotation replaced by a space, paragraph by paragraph.

    For the presence half of R6 (review finding Q7, 2026-09-28): a lap that
    QUOTES an earlier lap's pre-commit, *Our lap 3 bound us: "our next lap is
    `GO` unless the run fails."*, has made no promise about its own next lap,
    and it is the lap R6 most needs one from, since it is typically the lap after
    X happened. Before, the quotation satisfied the search, so a HOLD lap whose
    only pre-commit text was someone else's passed. A lap that means a quoted
    pre-commit as its own states it unquoted. Quotations may wrap across lines,
    as the record's do (our round 25 lap 2), so they are paired within a
    paragraph rather than within a line.
    """

    def keep_code(match: re.Match[str]) -> str:
        return match.group("code") or " "

    return "".join(
        _QUOTATION_OR_CODE.sub(keep_code, part) for part in _PARAGRAPH_BREAK.split(body)
    )


#: Where `laplang`, LSL's own reader, lives: beside this file.
_SCRIPTS_DIR: Final[Path] = Path(__file__).resolve().parent


@dataclass(frozen=True)
class LslPreCommit:
    """One LSL `WILL` that pre-commits `GO`: its tag, and what its `when:` says."""

    tag: str
    when: tuple[str, ...]


@dataclass(frozen=True)
class LslWills:
    """What LSL's own parser found in a lap, for R6.

    `found` is every `WILL` written in amendment A2's structured pre-commit form
    (:func:`_lsl_structured_wills`), whatever the lap's version; `a2_in_force`
    says whether the lap's `LSL: N` line switches A2 on. Only :attr:`counted`
    is a pre-commit. `found` is kept apart so R6's refusal can name a `WILL` that
    did not count, and say why, instead of only saying there is none.
    """

    version: int
    a2_in_force: bool
    found: tuple[LslPreCommit, ...]

    @property
    def counted(self) -> tuple[LslPreCommit, ...]:
        """The structured pre-commits R6 counts: those in a lap with A2 in force.

        **Only where A2 is in force** (review finding Q6, 2026-09-28). LSL 1's
        fields are a closed list without `verdict:` or `unless:`, so
        `lap_language.py` refuses an LSL 1 `WILL` that carries them as
        malformed. Counted in any lap, as it was, the gate passed a pre-commit
        the lap's own language refuses: the disagreement R15 was fixed for, from
        the other side. `lap_language.py --amend A2` can switch A2 on for an
        LSL 1 lap, but a lap's `LSL: N` line is all a reader of the sent file
        has, so this reads that line alone.
        """
        return self.found if self.a2_in_force else ()


def _laplang_on_path() -> None:
    """Put `laplang`, LSL's own reader, where an import can find it.

    `laplang` is a package beside this script, which `python3
    scripts/handshake.py` finds on its own and a test that loads this file by
    path does not, so the directory is put on the path first. The imports stay
    inside the functions that use them, not at the top of this file.
    """
    if str(_SCRIPTS_DIR) not in sys.path:
        sys.path.append(str(_SCRIPTS_DIR))


def _a2_versions() -> str:
    """`LSL 2 or 3`: every version whose `LSL: N` line switches amendment A2 on,
    read from LSL's own table, so R6's refusal cannot name a version at which
    the structured pre-commit is not one, or leave out one at which it is."""
    _laplang_on_path()
    from laplang.tables import LSL_VERSIONS

    known = [str(v) for v in sorted(LSL_VERSIONS) if "A2" in LSL_VERSIONS[v]]
    if not known:
        return "no LSL version"
    if len(known) == 1:
        return f"LSL {known[0]}"
    return f"LSL {', '.join(known[:-1])} or {known[-1]}"


def _lsl_structured_wills(text: str) -> LslWills:
    """Every pre-commit in LSL's structured form (amendment A2): a `WILL` whose
    `owner:` is `us`, with `verdict: GO` and an `unless:` naming X, and whether
    the lap's version has A2 in force (:attr:`LslWills.counted`).

    That is R6's "our next lap is `GO` unless X", said in fields: A2 binds the
    author's NEXT lap by construction, and `unless:` is the X. Review finding
    R15 (2026-09-28): this gate read only the prose sentence, so a lap that
    `lap_language.py` accepted, and would hold its author to, was refused here as
    carrying no pre-commit — two checkers of one seam disagreeing about one
    statement. **Read by LSL's own parser, and against LSL's own table of
    versions, not by a second pattern of ours**, so the two cannot disagree about
    what a statement and its fields are, or about which version defines them. A
    lap that is not LSL, or declares a version the parser does not implement,
    has no statements, and only the prose form counts for it. Never raises: the
    parser does not.
    """
    _laplang_on_path()
    from laplang.grammar import parse_lap
    from laplang.tables import LSL_VERSIONS

    lap = parse_lap(text, Path("lap.md"))
    # `lsl_version` is 0 for a prose lap, and for one whose `LSL: N` names a
    # version the parser does not implement; neither has A2 in force.
    in_force = lap.lsl and "A2" in LSL_VERSIONS.get(lap.lsl_version, frozenset())
    found: list[LslPreCommit] = []
    for stmt in lap.statements:
        if stmt.kind != "WILL":
            continue
        if [f.value for f in stmt.values("owner")] != ["us"]:
            continue  # only the author can pre-commit its own verdict (A2)
        if [f.value for f in stmt.values("verdict")] != ["GO"]:
            continue
        if not any(f.value.strip() for f in stmt.values("unless")):
            continue  # R6 names X
        found.append(
            LslPreCommit(stmt.tag, tuple(f.value for f in stmt.values("when")))
        )
    return LslWills(lap.lsl_version, bool(in_force), tuple(found))


def pre_commit_problems(text: str, where: str) -> list[str]:
    """Why a lap does not meet R6. Empty when it does, or when R6 does not apply.

    Applies from :data:`R6_GATE_FROM_ROUND`, to laps numbered
    :data:`R6_FROM_LAP` and above. **One exemption, our gate's reading and said out
    loud:** a lap whose own verdict is `GO` is exempt from R6, from both of its
    halves, because it has already declared what a pre-commit would promise. That
    is what the CHANGELOG told contributors (0.6.62), and until review finding R12
    (2026-09-28) the code exempted such a lap only from NEEDING a pre-commit and
    still refused its wording — and a `GO` lap is the one most likely to recall
    the pre-commit it is honouring (the fork's round 21 lap 5 does). Fenced blocks
    are skipped, so a lap QUOTING a bad pre-commit (this docstring's kind of text)
    is not refused for it.
    """
    fields = wire_fields(text)
    try:
        round_no = int(fields.get("HANDSHAKE-ROUND", "").split()[0])
        lap_no = int(fields.get("HANDSHAKE-LAP", "").split()[0])
    except (IndexError, ValueError):
        return []  # an unreadable header is check_wire_header's to report
    if round_no < R6_GATE_FROM_ROUND or lap_no < R6_FROM_LAP:
        return []
    verdict = fields.get("HANDSHAKE-VERDICT", "").split()
    if verdict[:1] == ["GO"]:
        return []
    body = _unfenced_body(text)
    problems: list[str] = []
    numbered = [repr(m.group(0)) for m in _PRE_COMMIT_BY_NUMBER.finditer(body)]
    wills = _lsl_structured_wills(body)
    structured = wills.counted
    for will in structured:
        numbered.extend(
            f"{will.tag}'s when: {value!r}"
            for value in will.when
            if _OUR_LAP_NUMBER.search(value)
        )
    for shape in numbered:
        problems.append(
            f"{where}: R6: a pre-commit names a lap NUMBER, not an event: "
            f"{shape}. Name what happens, as R6's own example does: "
            '"the first lap we send after receiving your lap 10", not "our lap 15"'
        )
    # The presence half reads the lap's own words, not its quotations of another
    # lap's (Q7). The numbered half above still reads the whole unfenced body,
    # unchanged: a recall of a CORRECT pre-commit already escapes it (R12, the
    # quotation mark ends its subject), while a lap that quotes a NUMBERED one
    # outside a fence is still refused for it, and fencing the quotation is how
    # to show it is quoted.
    if not problems and not _PRE_COMMIT.search(_unquoted(body)) and not structured:
        # A structured `WILL` that did not count is named, with the reason, so
        # an author who wrote one in LSL 1 is not left wondering why (Q6).
        uncounted = ""
        if wills.found:
            tags = ", ".join(will.tag for will in wills.found)
            uncounted = (
                f". {tags} states verdict: GO and unless:, but this lap declares "
                f"LSL {wills.version}, which does not define those fields"
            )
        problems.append(
            f"{where}: R6: lap {lap_no} carries no pre-commit — from lap "
            f'{R6_FROM_LAP} every lap states "our next lap is `GO` unless X", '
            f"naming X, in a sentence or, in {_a2_versions()}, as a WILL with "
            f"verdict: GO and unless:{uncounted}"
        )
    return problems


def _unfenced_body(text: str) -> str:
    """``text`` without its fenced code blocks, by :func:`_fenced_lines`' rule.

    It toggled on any line opening with three backticks or tildes until
    2026-10-06, so a ```` ``` ```` line inside a ``~~~`` block, or a ```` ```text ````
    line inside a block, flipped it out of the fence; the same rule as the wire
    fields now decides, so a quotation is a quotation to both.
    """
    lines = text.splitlines()
    return "\n".join(
        line
        for line, fenced in zip(lines, _fenced_lines(lines), strict=True)
        if not fenced
    )


# --- The lap language and the shared-file versions, held at the gate -----------

#: The first lap of ours that `--check` passes and `--announce` releases only when
#: our own LSL checker (`scripts/laplang`) refuses nothing in it (TASKS R381).
#: Until then NOTHING on our release path ran that checker on a lap of ours:
#: `--check` held an outbound lap to its sections, wire header, pin policy,
#: pre-commits and opener; `--announce` to its held prose and K1; and
#: `tests/test_lap_language.py` swept only the fork's laps. So our round 46 lap 2
#: declared `LSL: 4` and went out with 49 refusals, which the fork's round 46 lap
#: 3 S11 counted with their checker and ours.
LSL_GATE_FROM: Final[tuple[int, int]] = (46, 4)

#: Our laps before :data:`LSL_GATE_FROM` that the checker refuses, and why. Sent
#: laps are never edited (§4a), so each is a record; every other lap of ours with an
#: `LSL:` line is well formed (`tests/test_every_outbound_lap_passes_check.py`
#: checks each lap against this list, so it cannot go stale either way).
LSL_REFUSED_RECORDS: Final[dict[str, str]] = {
    "round-30-lap-06.md": (
        "1 refusal, A3: S15 is a FINDING ours that neither travels nor blocks; the "
        "fork's round 30 lap 7 S2 found it after the lap was sent, and the check "
        "was built then"
    ),
    "round-46-lap-02.md": (
        "49 refusals: nine `ANSWER`, a kind LSL does not define; the required "
        "field missing from seven `DID`, four `ACCEPT`, two `ASK`, three `FACT "
        "read` and the `VERDICT` (and A4's `holds:` from the three); and S34's "
        "sample in a fenced block of 20 lines. Released before this gate (the "
        "fork's round 46 lap 3 S11)"
    ),
}

#: The shared files whose versions a lap declares, as `SEAM-RULES-VERSION: N` and
#: `OWNERSHIP-VERSION: N`, each beside the file that number is the version of.
SHARED_VERSION_FILES: Final[tuple[tuple[str, str], ...]] = (
    ("SEAM-RULES-VERSION", "docs/seam-rules.md"),
    ("OWNERSHIP-VERSION", "docs/OWNERSHIP.md"),
)

#: The first lap, either side's, whose declared versions the gate checks (TASKS
#: R382): the fork's `VERSION_VALUES_FROM`
#: (`cyanrip@97f59878:tools/seam-check.py:113`), so both gates start at one lap.
#: No gate on either side read the number before it, only that the line was there.
#: Every earlier lap is read by the same rule in
#: `tests/test_handshake_tooling.py`, and the ones it refuses are
#: :data:`VERSION_REFUSED_RECORDS`.
SHARED_VERSIONS_FROM: Final[tuple[int, int]] = (46, 3)

#: Laps before :data:`SHARED_VERSIONS_FROM` whose versions are not the ones their
#: declared protocol names, by folder and name, and why. Sent laps are never edited
#: (§4a), so each is a record; the sweep holds every other lap that declares a
#: protocol naming versions to them, so this list can go stale in neither direction.
#: Our round 46 lap 2 is not here: it declared protocol 12 and 10 and 4, which v12
#: names, so it passes; it is a record only of `LSL_REFUSED_RECORDS`.
VERSION_REFUSED_RECORDS: Final[dict[str, str]] = {
    "inbound/round-44-lap-01.md": (
        "declares protocol 10, which names `seam-rules.md` v9, and "
        "SEAM-RULES-VERSION 10, the number the file gave itself once v11 had landed "
        "with it, as `seam-rules.md`'s history says of round 44 (v10 *binds from "
        "round 44*); no gate read the number then"
    ),
    "outbound/round-44-lap-02.md": (
        "the fork's lap 1's case: protocol 10, which names `seam-rules.md` v9, and "
        "SEAM-RULES-VERSION 10, beside shared hashes of the v11 protocol file, "
        "which names 10; no gate read the number then"
    ),
}

#: The sentence each "Changes in vN" section of the protocol carries from v10 on,
#: *"**The versions vN names**: `seam-rules.md` vA … `OWNERSHIP.md` vB"*, read as
#: the fork's gate reads it (`cyanrip@97f59878:tools/seam-check.py:115-135`), so
#: both gates take one number off one sentence: the first sentence naming vN, then
#: the first naming of each file in the 400 characters after its colon. Literals
#: naming both files, so the regex timing sweep can time them;
#: `tests/test_handshake_tooling.py` holds the names to :data:`SHARED_VERSION_FILES`.
_PROTOCOL_NAMES: Final[re.Pattern[str]] = re.compile(
    r"\*\*The versions v(\d+) names\*\*:(.{0,400})", re.DOTALL
)
_NAMED_FILE: Final[re.Pattern[str]] = re.compile(r"`(seam-rules|OWNERSHIP)\.md` v(\d+)")

#: A version line in a lap: once, at column 0. A literal naming both fields, held
#: to :data:`SHARED_VERSION_FILES` by the same test.
_VERSION_IN_LAP: Final[re.Pattern[str]] = re.compile(
    r"^(SEAM-RULES-VERSION|OWNERSHIP-VERSION):[ \t]*(\d+)[ \t]*$", re.MULTILINE
)


@dataclass(frozen=True)
class NamedVersion:
    """The version one protocol names for one shared file, and where it says so."""

    field: str
    path: str
    #: None when the protocol names no version for the file: every protocol before
    #: v10, and one our protocol file does not have.
    version: int | None
    #: The protocol file's line holding the sentence; 0 when it names none.
    line: int


def _whole_number(digits: str) -> int | None:
    """``digits`` as a number, or None past the interpreter's limit on digits.

    The gate reports what it reads and never raises on content
    (:func:`check_inbound`), and ``int`` raises on a run of digits longer than that
    limit, which ``\\d+`` matches.
    """
    try:
        return int(digits)
    except ValueError:
        return None


def protocol_named_versions(
    protocol: int, spec: Path = PROTOCOL_SPEC
) -> tuple[NamedVersion, ...]:
    """The version ``protocol`` names for each shared file, from its own sentence.

    THE NUMBER A LAP DECLARES IS THE ONE ITS DECLARED PROTOCOL NAMES (TASKS R387,
    the fork's round 46 lap 5 S5). Our round 46 lap 4 S13 showed what the rule
    before it, the file's own number, does across a version that lands inside a
    round: our round 45 laps 8, 10 and 12 declared `seam-rules.md` 10 under
    protocol 12, which names 10, while our file already said 11, and it would have
    refused them. Every version's sentence stays in the protocol file as later
    versions land, so a lap's own header fixes the numbers it is checked against,
    and no later step turns it red.
    """
    text = _safe_read(spec)
    sentence = next(
        (
            match
            for match in _PROTOCOL_NAMES.finditer(text)
            if _whole_number(match.group(1)) == protocol
        ),
        None,
    )
    named: dict[str, int | None] = {}
    line = 0
    if sentence is not None:
        line = text.count("\n", 0, sentence.start()) + 1
        for match in _NAMED_FILE.finditer(sentence.group(2)):
            named.setdefault(f"{match.group(1)}.md", _whole_number(match.group(2)))
    found: list[NamedVersion] = []
    for field, rel in SHARED_VERSION_FILES:
        name = Path(rel).name
        found.append(
            NamedVersion(field, rel, named.get(name), line if name in named else 0)
        )
    return tuple(found)


def _gate_place(path: Path) -> tuple[int, int]:
    """``(round, lap)`` for a gate's floor, header first and name second.

    A lap declared twice with two numbers sorts after every floor, so it is held to
    every gate (fail closed). A file that declares no round and is not named as a
    lap is not one any gate reads, and :func:`check_outbound_paths` skips its wire
    header for the same reason, so it sorts before every floor.
    """
    return (_round_of(path), _lap_of(path))


def lsl_gate_problems(
    path: Path, *, floor: tuple[int, int] = LSL_GATE_FROM
) -> list[str]:
    """Our LSL checker's refusals of a lap of ours from ``floor`` on.

    The same call `scripts/lap_language.py check` makes, with one difference:
    our own commits are read against ``HEAD``, the tree that publishes the lap. A
    lap is checked before its branch reaches `main`, often before it is pushed,
    and the checker's default ref, `origin/main`, would refuse each commit of its
    own branch as on no branch. That a cited commit reaches `main` is
    `tests/test_cited_commits_are_reachable.py`'s check. ``floor`` is a parameter
    only so the sweep of our records makes this same call on every lap.
    """
    if _gate_place(path) < floor:
        return []
    _laplang_on_path()
    from laplang.cli import check_path

    lap = check_path(path, at="HEAD")
    floor_text = f"round {LSL_GATE_FROM[0]} lap {LSL_GATE_FROM[1]}"
    cannot = [p.message for p in lap.problems if p.severity == "CANNOT"]
    if not lap.lsl or cannot:
        why = "; ".join(cannot) or "it has no 'LSL: N' line"
        return [
            f"{path.name}: not an LSL lap our checker can read ({why}); a lap of "
            f"ours from {floor_text} on is written in LSL (TASKS R381)"
        ]
    refused = sorted(lap.refused(), key=lambda problem: problem.line)
    if not refused:
        return []
    return [
        f"{path.name}: our LSL checker refuses it {len(refused)} time(s), and a lap "
        f"of ours from {floor_text} on is released only with none (`python3 "
        f"scripts/lap_language.py check {path}`; TASKS R381)",
        *(f"{path.name}:{p.line}: [{p.rule}] {p.message}" for p in refused),
    ]


def shared_version_problems(
    path: Path,
    *,
    ours: bool,
    spec: Path = PROTOCOL_SPEC,
    floor: tuple[int, int] = SHARED_VERSIONS_FROM,
) -> list[str]:
    """Each shared-file version a lap declares that its declared protocol does not name.

    From ``floor`` on, a lap declares each field of :data:`SHARED_VERSION_FILES`
    once, at column 0 and outside a fence (TASKS R382), as the number the protocol
    it declares names for that file (:func:`protocol_named_versions`, TASKS R387).
    A lap of ours that declares another number is refused; one of theirs is
    reported, never excused as a version step (the fork's round 46 lap 3 S13). A lap
    whose protocol names no version for a file, v9 or earlier, is reported as not
    determined and never passed, as the fork's gate reports it `UNPROBED`
    (`cyanrip@97f59878:tools/seam-check.py:323-329`). ``floor`` is a parameter
    only so the sweep of the records makes this same call on every lap.

    The tree a lap was written in is no longer read (it was until R387): it was
    there so the next version step left every earlier lap green, and the
    sentence of the protocol a lap declares does that from the lap's own header.
    """
    if _gate_place(path) < floor:
        return []
    raw = _safe_read(path)
    text = _strip_fences(raw)
    protocol = declared_protocol(raw)
    expected = {
        named.field: named
        for named in (
            protocol_named_versions(protocol, spec) if protocol is not None else ()
        )
    }
    under = f"protocol {protocol}" if protocol is not None else "no usable protocol"
    problems: list[str] = []
    for field, rel in SHARED_VERSION_FILES:
        name = Path(rel).name
        declared = [
            number for key, number in _VERSION_IN_LAP.findall(text) if key == field
        ]
        want = expected.get(field)
        if len(declared) != 1:
            problems.append(
                f"{path.name}: declares {field} {len(declared)} time(s); a lap "
                "declares it once, at column 0 (TASKS R382)"
            )
        elif want is None or want.version is None:
            problems.append(
                f"{path.name}: declares {field}: {declared[0]} under {under}, and "
                f"our {spec.name} names no `{name}` version for it, so the number "
                "is not determined: not checked, and never passed (TASKS R387)"
            )
        # Compared as written, as the fork's gate compares them
        # (`cyanrip@97f59878:tools/seam-check.py:137-145`): `011` is refused.
        elif declared[0] != str(want.version):
            whose = (
                "a lap of ours declares the version the protocol it declares names"
                if ours
                else "the lap names another version than its protocol does, and "
                "that is reported, never excused as a version step"
            )
            problems.append(
                f"{path.name}: declares {field}: {declared[0]}, and protocol "
                f"{protocol}, which it declares, names `{name}` v{want.version} "
                f"({spec.name}:{want.line}): {whose} (the fork's round 46 lap 5 "
                "S5; TASKS R387)"
            )
    return problems


#: The maintainer's standing objective, which round 8 lap 10 §A says to carry into
#: every round after it, in their words (TASKS row G12: rounds 20-24 carried it
#: once). The skeleton states it so a lap started from `--emit` cannot drop it.
LEAVING_BETA_WORDS: Final[tuple[str, str]] = (
    "our goal is to get us out of beta and into a user release testable release, "
    "if possible, as soon as we can, make sure that is clear in all handshakes and "
    "objectives.",
    "but not at the expense of quality, functionality, or reducing bugs.",
)
LEAVING_BETA_OBJECTIVE: Final[str] = (
    f'The maintainer\'s objective, in their words: *"{LEAVING_BETA_WORDS[0]}"* '
    f'and *"{LEAVING_BETA_WORDS[1]}"* (round 8 lap 10 §A)'
)


def _emitted_body(round_number: int, protocol: int) -> str:
    """The skeleton's body, in LSL, which our checker passes as it stands (R381).

    It was prose, HTML comments and a table, and had no `LSL:` line at all, so
    from :data:`LSL_GATE_FROM` on our own gate would have refused every skeleton
    `--emit` wrote. Each section is now a `## ` heading over a `NOTE` saying what
    goes there, and the one claim the skeleton can make and check is S3: the
    shared-file versions it declares, the ones ``protocol`` (the one its header
    declares) names, cited at that protocol's sentence at `HEAD` (R387; the
    files' own numbers until then, R382). The VERDICT rests on it; the author
    replaces the rest. The `LSL:` version and both numbers are read, never typed.
    The headings and their order are the shared lap format's (TASKS R463).
    """
    _laplang_on_path()
    from lap_form import the_format
    from lap_standing import skeleton_parts
    from laplang.gitio import run_git
    from laplang.tables import LSL_VERSIONS

    asked = run_git(_REPO_ROOT, "rev-parse", "HEAD")
    head = asked.stdout.strip() if asked is not None and asked.returncode == 0 else ""
    head = head or "<commit>"  # which the checker refuses: fail closed
    named = protocol_named_versions(protocol)
    # A protocol naming none writes a value the gate refuses: fail closed.
    declared = "\n".join(
        f"{v.field}: {v.version if v.version is not None else '<not determined>'}"
        for v in named
    )
    names = " and ".join(f"`{Path(v.path).name}` v{v.version}" for v in named)
    spec = PROTOCOL_SPEC.relative_to(_REPO_ROOT).as_posix()
    line = min(v.line for v in named)  # one sentence names both; 0 when none
    todo = {s.title: [f"NOTE: TODO: {s.why}."] for s in OUTBOUND_SECTIONS}
    todo |= {
        "The objective": [f"NOTE: {LEAVING_BETA_OBJECTIVE}."],
        # The inbound spec, generated from `INBOUND_SECTIONS` rather than retyped, so
        # the spec we ask them to satisfy is by construction the one our checker
        # enforces: asking for a section we do not check, or checking one we never
        # asked for, is the asymmetry that makes a protocol rot. A table until R381,
        # and a table is not LSL, so one NOTE per section.
        "The return-file spec": [
            f"NOTE: **{s.key}** {s.title}: {s.why}."
            + " Must be stated explicitly; silence is ambiguous." * s.must_be_explicit
            for s in INBOUND_SECTIONS
        ]
        + [
            "NOTE: Then we owe you a verification. If we go quiet after your lap, that "
            "is a bug in us: chase it, since silence leaves you unable to tell verified "
            "from not looked at yet."
        ],
    }
    form = the_format()
    keys = form.keys if form is not None else ()
    fixed: dict[str, list[str]] = {
        "What this lap carries": [
            "NOTE: TODO: what the reader has to know and do.",
            f"FACT read: This lap declares protocol {protocol}, which names {names}, the "
            f"versions it declares.\n  evidence: platterpus@{head}:{spec}:{line}\n"
            f"  holds: platterpus@{head}",
        ],
        **dict(skeleton_parts()),
        "The run and the close": ["VERDICT: OPEN\n  basis: S2"],
        "Questions": ["NOTE: TODO: every ASK of this lap by its number: <asks>."],
        "Diagnostics": [f"NOTE: {key}: TODO: what there is, or none." for key in keys],
    }
    due = [name for name, _when in form.sections] if form is not None else [None]
    due = [name for name in due if name != "Round summary"]
    own = ["The objective", *(title for title in todo if title not in due)]
    lines, number, asks = [f"{declared}\n\nLSL: {max(LSL_VERSIONS)}"], 1, []
    for name in [n for d in due for n in (dict.fromkeys(own) if d is None else [d])]:
        said = []
        for statement in fixed.get(name) or todo[name]:
            if statement.startswith("ASK"):
                asks.append(f"S{number}")
            said.append(f"S{number} {statement}")
            number += 1
        lines.append("\n\n".join([f"## {name}", *said]))
    body = "\n\n".join(lines).replace("<asks>", ", ".join(asks))
    return f"# Platterpus → cyanrip fork · Round {round_number}\n\n{body}\n"


def _in_the_formats_order(header: list[str]) -> str:
    """Header lines as the shared lap format orders them, and what it asks of every lap
    that none of them gives (TASKS R463). A field it does not name goes last."""
    _laplang_on_path()
    from lap_form import is_due, the_format

    form = the_format()
    order = [name for name, _when in form.fields] if form is not None else []
    given = {line.partition(":")[0]: line for line in header}
    due = [n for n, when in form.fields if is_due(when, 1)] if form is not None else []
    for name in due:  # but for the three after the header, which `_emitted_body` writes
        if name.startswith("HANDSHAKE-"):
            given.setdefault(name, f"{name}: <TODO>")
    return "\n".join(given[n] for n in sorted(given, key=[*order, *given].index))


def emit_outbound(round_number: int) -> str:
    """Build a skeleton outbound handshake file for ``round_number``."""
    from platterpus import __version__ as _app_version

    # THE GENERATOR MUST EMIT A FILE THE CHECKER ACCEPTS, and it did not: this line
    # was absent, so `--emit N | --check` reported "missing required field
    # HANDSHAKE-PROTOCOL (§3)" against our own skeleton. `handshake_filename` exists
    # because a hand-typed name is a third description of a fact — and the header the
    # same instruction points at was hand-maintained here and had drifted from
    # `REQUIRED_WIRE_FIELDS` in the same file. Found in lap 21 by running the emitter
    # through the checker; `test_the_emitted_skeleton_satisfies_our_own_checker` is
    # the standing version of that, derived from the required-field tuple rather than
    # from this list, so the next added field cannot go missing here quietly.
    # One read for the header and the versions S3 declares, so the two cannot
    # name different protocols (TASKS R387).
    protocol = protocol_to_declare(round_number)
    header = _in_the_formats_order(
        [
            # What we DECLARE, not what we implement: v6 §14 separates the two.
            f"HANDSHAKE-PROTOCOL: {protocol}",
            f"HANDSHAKE-ROUND: {round_number}",
            "HANDSHAKE-LAP: 1",
            "HANDSHAKE-FROM: platterpus",
            # WHO IT CAME FROM AND WHO IT GOES TO, on the wire, always.
            # Added 2026-09-07 on the maintainer's instruction: *"i need handshake
            # files to tell me who they came from, and who they go to"*. They are
            # the one party who handles these files by hand, across two
            # repositories and a chat client, and `HANDSHAKE-FROM` alone answers
            # half the question. The fork has emitted the repo pair since round 14;
            # we had not, so a Platterpus lap was the harder of the two to place.
            # Not a protocol change we can make alone — `docs/handshake-protocol.md`
            # is jointly owned — so these are emitted, not required of them, and
            # the proposal to make them normative goes in the lap.
            "HANDSHAKE-TO: cyanrip-fork",
            f"HANDSHAKE-FROM-REPO: {OUR_REPO_URL}",
            # Row C25 asks for all four on every file from round 9. The skeleton gave
            # two, and the other two were typed from the previous lap each time.
            "HANDSHAKE-FROM-COMMIT: <the commit on our `main` this lap answers from>",
            f"HANDSHAKE-TO-REPO: {FORK_REPO_URL}",
            "HANDSHAKE-OPENER: platterpus",  # a skeleton is always a lap 1 of ours
            f"HANDSHAKE-TO-VERSION: {_fork_approved_version()}",
            # A LAP IS NOT LIVE BECAUSE IT IS COMMITTED. Maintainer directive,
            # 2026-09-14: *"a lap should not be seen as ready to read and use until
            # I am told to do so and let the other repo know. And it should confirm
            # that in the file as well."*
            #
            # This corrects a rule written ONE DAY earlier. When transport moved to
            # git, *"publishing IS sending"* looked obviously true — and it makes the
            # act of committing indistinguishable from the act of handing over. A lap
            # can be committed mid-draft, committed and then found wrong, or committed
            # correctly and not yet weighed by the one person who can weigh it. Under
            # hand transport the operator WAS the transport, so an unwanted lap simply
            # never moved; under git, nothing stops a peer reading a file we have not
            # stood behind.
            #
            # So the two acts are separate again, and **the file says which state it
            # is in** rather than leaving the peer to infer it from a commit date.
            # Default `no`: a lap is born unannounced and stays that way until the
            # operator says otherwise (`--announce`). Protocol §2 rule 4 — an absent
            # required field fails closed — with a round-19 grandfather, because every
            # earlier lap was hand-carried and delivery WAS the announcement.
            f"HANDSHAKE-READY-TO-READ: {READY_TO_READ_NO}",
            "HANDSHAKE-VERDICT: OPEN",
            # Row C41: a file declaring 5 carries both, on any verdict. `OPEN` is the
            # honest default — the peer's answer does not exist when a lap is born —
            # and the source names where it will be transcribed from once it does.
            "HANDSHAKE-PEER-VERDICT: OPEN",
            f"{PEER_VERDICT_SOURCE_FIELD}: <the peer lap this was transcribed from, "
            "e.g. round-NN-lap-LL.md, and the commit it was read at — or `none` "
            "if no lap of theirs exists for this round>",
            f"HANDSHAKE-APP-VERSION: platterpus {_app_version}",
            f"HANDSHAKE-RIPPER-VERSION: {_fork_banner()}",
            f"HANDSHAKE-PIN: {_fork_pin()}",
            f"HANDSHAKE-PIN-POLICY: {PIN_ROLL_TRIGGER} (`{PIN_ROLL_ENFORCED_BY}` "
            "binds it there and forbids waiting). The RELEASE that ships it to "
            "users is a separate act: <when we will dispatch it, and what it waits "
            "for>",
            # Not a §3 wire field — emitted anyway, because the *close* fields are
            # the ones that get filled by copying the previous lap, which is how
            # `OUR-PIN` carried the fork's commit for nine of them. A value already
            # on the page cannot be transcribed from the wrong project.
            f"HANDSHAKE-OUR-VERSION: platterpus/{_app_version}",
            f"HANDSHAKE-OUR-PIN: {our_pin()}",
            # BARE SHA, and the provenance goes in the companion field. The
            # skeleton is where a lap's shape is decided, so a generator that
            # emitted the prose form would keep reintroducing the divergence the
            # fork found in round 16 lap 17 §1a however many times we swept for it.
            f"HANDSHAKE-PEER-PIN: {_fork_pin()}",
            "HANDSHAKE-PEER-PIN-SOURCE: <where you read it, and whether you "
            "RESOLVED it in their tree or merely transcribed it>",
            # THE FIELDS WE HAD BEEN TYPING BY HAND. Every lap since round 9 has
            # carried the first, and every lap since round 22 the other two, written
            # from memory because the skeleton did not emit them — so a lap's shape
            # depended on which earlier lap its author copied. Row C23 (HELD on a
            # round >= 9 file), v6 K2 (OBSERVED beside it) and row C44 (the ledger
            # on a GO file declaring 6) are now enforced by `--check`, so the
            # skeleton must carry them or it fails its own checker.
            f"{INBOUND_HELD_FIELD}: <each RELEASED peer lap of this round you hold: "
            "its filename, its declared verdict, its sha256 and byte count — or "
            "`none`>",
            f"{INBOUND_OBSERVED_FIELD}: <each peer lap of this round you can see "
            "that is NOT released: its filename and the commit you read it at, and "
            "no hash — or `none`>",
            f"{AGREED_CHANGES_FIELD}: <every change this round agreed, and every "
            "`not landed` entry an earlier round's ledger carried: the commit that "
            "landed it, or `not landed` and whose it is — or `none`>",
            # v7 row C46: every lap of a file declaring 7 says which lap comes
            # next and whose. Emitted from the day DECLARED_PROTOCOL reached 7
            # (2026-10-07), because a skeleton missing it fails its own checker.
            # The skeleton is always lap 1, so the next lap is the peer's lap 2.
            "HANDSHAKE-NEXT-LAP: 2 (yours): <what their lap 2 should carry>",
            "CONSUMER-CONTRACT: docs/cyanrip-consumer-contract.md @ <commit>",
        ]
    )
    # The objective (TASKS row G12: stated in EVERY lap we write, by the
    # maintainer's instruction in round 8, `verified/round-08-lap-10.md` §A) and
    # every section §3 requires are now statements: `_emitted_body`.
    return f"{header}\n\n{_emitted_body(round_number, protocol)}"


# --- The file naming convention -----------------------------------------------
#
# **Why this needed fixing (maintainer directive, 2026-08-04: "agree on a naming
# convention for the handshake files and both use it").**
#
# The old scheme was `round-N` plus the next free letter, and the letter encoded
# nothing. What that produced:
#
#   * `inbound/round-7f.md` is **lap 12** while `verified/round-7f.md` is **lap 10** —
#     the same suffix means different laps depending on the directory;
#   * `inbound/round-7d.md` and `verified/round-7d.md` are *both* lap 7, by coincidence;
#   * filing a received file means finding "the next free letter", and doing that
#     wrong **overwrites a previous lap**. It happened in this session: lap 12 was
#     copied over `round-7c.md`, which was lap 4, and had to be restored from git.
#
# The fix is that the name states the two facts the wire header already declares, so
# the filename and the header are two descriptions of one thing — and a test asserts
# they agree, which is the only reason a second description is safe to have.
#
# ``round-07-lap-16.md``
#
#   * zero-padded to two digits so a lexical sort is chronological. At round or lap
#     100 the width goes to three **everywhere**, as one deliberate migration; the
#     conformance test fails on mixed widths rather than letting the sort rot;
#   * direction comes from the directory (``inbound`` / ``outbound`` / ``verified``),
#     not the name, and ``HANDSHAKE-FROM`` must agree with it;
#   * **no amendment letters.** An amendment is a new lap. Both projects already
#     work that way — the fork has issued sixteen laps in one round — and a lap
#     number is a fact both sides can state, where "the next letter" is a fact only
#     the filer knows.
#
# Files that predate the lap header keep their old names and are grandfathered by
# the same round-number rule as ``OUR_PRE_HEADER_ROUNDS``: the convention binds a
# file **that declares a lap**, which is derivable rather than a list to maintain.

#: The canonical form: ``round-07-lap-16``.
_LAP_NAME = re.compile(r"^round-(?P<round>\d{2,4})-lap-(?P<lap>\d{2,4})$")

#: The grandfathered form: ``round-6``, or ``round-6b`` for an amendment sent after
#: the round's main file. Retained for the pre-lap-header files only — see above.
_ROUND_NAME = re.compile(r"^round-(?P<number>\d{1,4})(?P<amendment>[a-z]{0,2})$")

#: Zero-pad width. Bump to 3 only as a whole-directory migration.
NAME_PAD: int = 2


def handshake_filename(round_number_: int, lap: int) -> str:
    """The canonical file name for a round and lap. **Generate, never hand-type.**

    A name typed by hand is a third description of a fact the header already states
    twice, and the whole point of the convention is that there are two and they are
    checked against each other.
    """
    return f"round-{round_number_:0{NAME_PAD}d}-lap-{lap:0{NAME_PAD}d}.md"


def name_round_and_lap(path: Path) -> tuple[int, int] | None:
    """``(round, lap)`` from a canonical name, or None if it is not one.

    None covers both "a grandfathered name" and "not a handshake file at all"; the
    caller decides which matters. Never raises — an unrelated file dropped in the
    directory must not take the status report down with it.
    """
    match = _LAP_NAME.match(path.stem)
    if match is None:
        return None
    return int(match.group("round")), int(match.group("lap"))


def round_number(path: Path) -> int | None:
    """The round a handshake file belongs to, or None if the name is not one.

    Accepts the canonical ``round-07-lap-16`` form and the grandfathered
    ``round-6`` / ``round-6b``. Returning None rather than raising matters: an
    unrelated file dropped in the directory must not take the status report down
    with it.
    """
    canonical = name_round_and_lap(path)
    if canonical is not None:
        return canonical[0]
    match = _ROUND_NAME.match(path.stem)
    return int(match.group("number")) if match else None


#: The verdict a verification file declares, as a bolded marker at the start of
#: a line: ``**GO on pin `abc1234`.**`` or ``**HOLD on `abc1234`.``. Anchored to
#: the line start (with the optional ``**``) on purpose — a `GO`/`HOLD` appearing
#: mid-sentence is *prose about* the verdict, not the verdict. Round 7's file
#: says "not a closing GO" in its second paragraph and declares **HOLD** on line
#: 7; a pattern that scanned anywhere in the text would read that file as GO.
_VERDICT_LINE = re.compile(r"^[ \t]*(?:\*\*)?(?P<verdict>GO|HOLD)\b", re.MULTILINE)

#: Rounds whose verification file predates the ``**GO``/``**HOLD`` convention.
#: Rounds 1–3 were *reconstructed retrospectively* in one sitting (2026-08-02)
#: while backfilling the correspondence record — they were closed long before
#: there was a marker to write. Grandfathered by number, explicitly, rather than
#: by "treat a missing verdict as GO", because that fallback is the whole defect
#: this constant exists to avoid: it would silently close any future round whose
#: verification forgot to state a verdict. This set may shrink, never grow — a
#: test asserts exactly that.
RETROSPECTIVE_ROUNDS: frozenset[int] = frozenset({1, 2, 3})


#: The round currently in flight. **The release gate's floor** — it is counted as
#: a round whether or not any file for it has been committed yet.
#:
#: **Why a constant and not "whatever files exist".** Round 8 ran for seven laps
#: with its files uncommitted, so ``round-*.md`` found nothing for it and the
#: gate reported every *filed* round CLOSED — release allowed. Four releases went
#: out during an open round, and the gate was not wrong about anything it could
#: see. The empty-record branch above did not fire either: it only triggers when
#: there are **no** rounds at all, and rounds 1-7 were sitting right there.
#:
#: So this is the same defect the empty-record branch already exists to prevent,
#: arriving one level up: *an in-flight round with no files is indistinguishable
#: from no round*. A committed number cannot be forgotten the way a commit can,
#: and ``--emit`` refuses a round above it so opening one forces the bump.
#:
#: Staleness fails in the SAFE direction: a value left behind reports a closed
#: round as open and blocks a release, which is a conversation. The other
#: direction ships.
#: The two repositories the seam joins, emitted on every outbound lap so a file
#: states its own direction. A person holding the file in a chat client has no
#: other way to tell, and that is the one place this protocol has always been
#: read by a human rather than a checker.
OUR_REPO_URL: Final[str] = "https://github.com/rmccann-hub/Platterpus"
FORK_REPO_URL: Final[str] = "https://github.com/rmccann-hub/cyanrip"

CURRENT_ROUND: Final[int] = 49  # 2026-12-29: the fork's lap 1 opens round 49


# --- The shared wire format (protocol §8) -----------------------------------
#
# ONE language, both repos. The fork introduced a machine-readable header block in
# round 7 lap 2 alongside their own release gate; we had bolded prose. Two gates,
# two vocabularies, one protocol — each able to read only its own files, which is
# exactly what `CLAUDE.md` rule 12's "this rule lives in both repos" exists to
# prevent, arriving in the tooling instead of the prose. Their form wins on the
# merits (machine-readable, survives rewording, a round number *in* the file
# cannot silently disagree with the filename) and is adopted here.
#
# Specified in `docs/cyanrip-handshake.md` §8 and reproduced verbatim in every
# round file from round 7 lap 3 on, so a reader of either repo has the spec.

#: Any ``KEY: value`` field at column 0. Deliberately generic: unknown fields are
#: *ignored* by both parsers, so either side can add one without breaking the
#: other. Column-0 anchored because a round file legitimately quotes ``GO`` in
#: prose and block-quotes example headers — their lap-2 file does both, on purpose,
#: as its own first test. ``value`` runs to the line's last non-blank character,
#: written greedily: the lazy ``\S.*?`` it replaced read the same text in time
#: quadratic in a run of blanks (2026-10-05, `tests/test_regex_bounded_time.py`).
_WIRE_FIELD = re.compile(
    r"^(?P<key>[A-Z][A-Z0-9-]*):[ \t]*(?P<value>\S(?:[^\n]*[^ \t\n])?)[ \t]*$",
    re.MULTILINE,
)


def _fenced_lines(lines: list[str]) -> list[bool]:
    """For each line, whether it lies in a fenced code block, fences included.

    **The one answer to "is this line quoted?"**, and since protocol v8 (E10) it is
    one answer for every reader of a lap, not only for this gate: `_strip_fences`
    (every wire field) and `_unfenced_body` (the R6 pre-commit search) ask it here,
    and the round digest and the lap-language checker ask the same function. It
    lives in ``round_digest.py`` because that file depends on nothing and this
    module already loads it (:func:`_round_digest`); the rule, its CommonMark
    reading and where it departs from CommonMark are documented there, on
    ``fenced_lines``.
    """
    result: list[bool] = _round_digest().fenced_lines(lines)
    return result


#: The protocol version this gate implements (`PROTOCOL.md`). A file declaring a
#: **higher** number is refused rather than guessed at: we cannot know which of
#: that version's rules we are silently not applying.
#:
#: **5 since 2026-09-22** (§5b, §5c, `HANDSHAKE-PEER-VERDICT-SOURCE`, rows C37–C42),
#: the day the shared text became byte-identical in both trees — v5's own condition
#: for either gate to implement it (§13). Raised before round 24's lap 1 arrived
#: because the round-24 rehearsal measured what staying at 4 would do: a peer lap
#: declaring 5 was refused by ``--check``, and — worse — closed a round anyway on the
#: gate path, which never asked the version question. See :func:`round_status`.
#:
#: **6 since 2026-09-25** (§5e and rows C43–C45, the amended C13a, the K2 field
#: split). Both of v6 §14's conditions for *implementing* it hold: the shared file is
#: byte-identical in both trees (sha256 ``05abdfde…``, compared against
#: ``cyanrip@3ad160f:docs/handshake/PROTOCOL.md``), and the fork's gate implements 6
#: from ``cyanrip@643631b``, which their round 25 lap 5 said in a lap. Implementing
#: is not *declaring* — see :data:`DECLARED_PROTOCOL`.
#:
#: **7 since 2026-10-05** (v7 §3's ``HANDSHAKE-NEXT-LAP`` and row C46, the one gate
#: row v7 adds). v7 §15's condition for *implementing* it holds: the shared file is
#: byte-identical in both trees (sha256 ``b9611d3b…``, compared against
#: ``cyanrip@872b4156:docs/handshake/PROTOCOL.md``). The fork's gate carries C46
#: inert at 6 (``cyanrip@872b4156:tools/release-gate.py:106`` and ``:177``). Our
#: round 30 lap 8 S41 promised this before our round 31 lap 1. Round 30's laps
#: declare 6 and C46 is keyed on the declared version, so nothing in round 30 is
#: read differently.
#:
#: **8 since 2026-10-11** (v8: E9's release rule, C19 amended, C47 to C49). v8 §16's
#: condition for *implementing* it holds: the shared file is byte-identical in both
#: trees (sha256 ``72216c06…``, compared against
#: ``cyanrip@5cadca3:docs/handshake/PROTOCOL.md``), landed in the commit that files
#: their round 31 lap 4. What it changed here: ``--release-gate`` no longer refuses a
#: release while a round is open, it prints every open round (C19 as v8 amends it,
#: E1, E9); ``HANDSHAKE-INBOUND-OBSERVED`` is required from a declared 8, as both
#: gates now check it (C47, E11); and every reader of a lap strips fences by one
#: CommonMark rule (C48, C49, E10). Round 31's laps declare 7 and it closes under
#: v7; v8 governs from round 32 (v8 §16).
#:
#: **9 since 2026-10-14** (v9, HR-2 and HR-2.1): the shared file byte-identical in
#: both trees (``c0539096…``, ``cyanrip@8f847271``). v9 adds no gate row; its lap rule
#: is the lap checker's, so 9 means reading a file that declares 9 (HR-2 order C).
#:
#: **10 since 2026-11-23** (v10: K1 in §4a, the transport rule, the stale shared
#: text corrected). v10 §18's condition for *implementing* it holds: the shared file
#: is byte-identical in both trees (sha256 ``a8496960…``, the ``protocol(v10)`` hash
#: of the fork's round 42 lap 1 ``HANDSHAKE-SHARED-HASHES``, recomputed here). v10
#: adds no field and no conformance row (§18, *What v10 does not do*), so the step
#: is this constant; a lap declaring 9, every lap of round 41 and the fork's round
#: 42 lap 1 among them, stays readable, since the gate refuses only a version above
#: its own. The fork's gate implements 10 from ``cyanrip@05b24623``, which their
#: round 42 lap 1 S9 says. Implementing is not *declaring*: see
#: :data:`DECLARED_PROTOCOL`.
#:
#: **11 since 2026-11-30** (v11: the change history moved under an appendix, the
#: README rule, R1 amended, R11, the released-build qualifiers). v11 §19's
#: condition for implementing it holds: the shared file is byte-identical in both
#: trees (sha256 ``31057b3c…``, the ``protocol(v11)`` hash of the fork's round 43
#: lap 7, recomputed here), and v11 governs from round 44. v11 adds no field and no
#: conformance row, so the step is this constant; every lap declaring 10 or 9 stays
#: readable. Declaring 11 waits, as 10 did, on both sides' laps saying their gates
#: implement it: see :data:`DECLARED_PROTOCOL`.
#:
#: **12 from 2026-12-08** (v12 §20): v12 adds §5b step 5 and its rows C50 and C51
#: (:func:`_step_five`, applied to a closing file declaring 12 or more), the
#: six-field manifest of HR-2.2, which ``scripts/laplang/evidence.py`` reads in both
#: shapes as HR-2.2 f orders, and wordings. Declaring 12 waits, as every step has, on
#: both sides' laps saying their gates implement it (:data:`DECLARED_PROTOCOL`): the
#: fork's round 45 lap 1 S25 says theirs does, and our round 45 lap 2 says ours does.
#:
#: **13 from 2026-12-16** (v13 §21): v13 is v12 with two names corrected (*build
#: under test*, *trial build*) and nothing else: no field, no rule, no check, no
#: row of §8, so the step is this constant. Its precondition holds: the file is
#: byte-identical in both trees (``docs/handshake-protocol.md`` here,
#: ``docs/handshake/PROTOCOL.md`` there, compared at the fork's ``598772e6``), as are
#: ``seam-rules.md`` and ``OWNERSHIP.md``. The fork's round 46 lap 1 S26 says
#: theirs implements it, and our round 46 lap 2 says ours does; declaring 13 then
#: follows from round 46's later laps (:data:`DECLARED_PROTOCOL`).
#:
#: **14 from 2026-12-27** (v14 §22, TASKS R429). Its two rows were implemented before
#: the number moved: C52 and C53, two `GO`s on two builds, by :func:`two_builds_problem`
#: from round 47. Its precondition holds: ``docs/handshake-protocol.md`` here and
#: ``docs/handshake/PROTOCOL.md`` at the fork's ``14753562`` are byte for byte the same,
#: and their round 48 lap 1 S2 says theirs implements it. The number was moved only
#: once every row of §8 had been fed to this gate as a pair, a round that closes and
#: the same round with the row's one difference
#: (``tests/test_every_row_changes_the_gates_answer.py``), which found that C29 was
#: asked by ``--check`` and never where a round closes. Our round 48 lap 2 says ours
#: implements 14; :data:`DECLARED_PROTOCOL` stays 13 in it (v14 §22).
#:
#: **15 from 2026-12-29** (v15 §23, TASKS R463). Its one new row, C54, was asked of
#: every lap declaring 15 before the number moved (:func:`_unplaced_source`). Its
#: precondition holds: ``docs/handshake-protocol.md`` here and
#: ``docs/handshake/PROTOCOL.md`` at the fork's ``df5318a2`` are byte for byte the same
#: (sha256 ``abcbc105…``), and ``tools/release-gate.py`` there implements it.
#: Declaring 15 waits, as every step has, on a lap of each side saying so.
PROTOCOL_VERSION: int = 15

#: The protocol version OUR laps declare, which may trail :data:`PROTOCOL_VERSION`.
#:
#: v6 §14: *"Neither side declares 6 until both have said, in a lap, that their gate
#: implements it."* The fork said it in round 25 lap 5 (*"Our gate implements
#: protocol 6, from 643631b … This is our half"*), and **6 since 2026-09-28**: their
#: round 28 lap 5 declared 6 on the operator's choice, and under C29 a later lap of the
#: same record declaring 5 would refuse the round, so our round 28 lap 6 both says our
#: gate implements 6 and declares it. That is one step shorter than the order this
#: comment planned (say it in a lap declaring 5, then declare 6), and C29 is why.
#: Held apart from :data:`PROTOCOL_VERSION` because the two answer different
#: questions: what this gate can read, and what we have told the other side it can
#: read.
#:
#: **7 since 2026-10-07**, by v7 §15's own condition: both gates implement it and both
#: have said so in a lap (their round 30 lap 9 S5, our round 30 lap 10 S8, which says
#: *"round 31's laps may declare it"*). Round 30's laps kept declaring 6. Their round
#: 31 lap 1 declares 7, so our lap 2 does, and under C29 it could not declare less.
#:
#: **8 since 2026-10-13**, by v8 §16's condition: both gates implement 8 and both have
#: said so in a lap (our round 31 lap 5 S5, their round 32 lap 1 S1). **It should have
#: moved before our round 32 lap 4**, which declared 7 after their lap 3 declared 8,
#: and C29 refuses that file. Nothing here stopped it: this constant was the only
#: input to `--emit`, and our gate did not implement C29 at all. Their round 32 lap 5
#: S7 found it. Both halves are fixed: :func:`protocol_to_declare` never emits less
#: than the round's record holds, and :func:`c29_problem` refuses the file.
#:
#: **9 since 2026-10-15**, by v9 §17's condition: both gates implement 9 and both
#: have said so in a lap (their round 33 lap 1 S1, our round 33 lap 2 S6). Their lap
#: 3 declares 9, so our lap 4 does, and under C29 it could not declare less.
#:
#: **Still 9 on 2026-11-23, with the gate at 10.** v10 §18: neither side declares
#: 10 until both have said, in a lap, that their gate implements it. The fork said
#: it in round 42 lap 1 S9, which declares 9 and says their next lap declares 10
#: once ours says ours implements it; our round 42 lap 2 says it. So our lap 2
#: declares 9, their lap 3 may declare 10, and from then :func:`protocol_to_declare`
#: emits 10 for our next lap, the record holding a lap declaring it; this constant
#: moves to 10 in that commit, or
#: ``test_we_declare_no_protocol_we_have_not_told_the_fork_our_gate_implements``
#: refuses our lap.
#:
#: **11 from 2026-12-02.** v11 §19: our round 44 lap 2 S3 said our gate implements
#: 11, the fork's lap 3 S7 accepted it and declares 11, so our lap 4 declares 11.
#:
#: **12 from 2026-12-08.** v12 §20: our round 45 lap 2 S4 said our gate implements
#: 12, the fork's lap 3 S3 read it at its artifact and declares 12, so our lap 4
#: declares 12.
#:
#: **13 from 2026-12-16.** v13 §21: our round 46 lap 2 S17 said our gate implements
#: 13, the fork's lap 3 S16 read it (`PROTOCOL_VERSION`) and declares 13, so our
#: lap 4 declares 13.
#:
#: **14 from 2026-12-27.** v14 §22: neither side declares 14 until both have said, in
#: a lap, that their gate implements it. The fork's round 48 lap 1 S2 said so, and our
#: lap 2 S4, declaring 13 still; their lap 3 S3 read ours and is the first to declare
#: 14, so our lap 4 declares 14.
DECLARED_PROTOCOL: int = 14

#: Sentinel for a field declared more than once with conflicting values. A real
#: value can never equal it, and every consumer treats it as "not closed".
#: PROTOCOL.md §2 rule 3 — do not take the first, do not take the last, refuse.
AMBIGUOUS: str = "<ambiguous: declared more than once>"

#: `GO` is the only closing value, and on its own it is still not a close.
AFFIRMATIVE: str = "GO"

#: The closed verdict vocabulary (§4). Anything outside it is "not closed" — an
#: unrecognised value is not agreement and not an error to skip past.
VERDICT_VOCABULARY: frozenset[str] = frozenset({"OPEN", "HOLD", "GO", "WITHDRAWN"})

#: The verdict that ends a round without agreement (protocol §4b, rows C27 and C28).
#: It is terminal and it approves nothing, so the pin never moves on it.
WITHDRAWN: Final[str] = "WITHDRAWN"
WITHDRAWN_REASON_FIELD: Final[str] = "HANDSHAKE-WITHDRAWN-REASON"

#: The verdict token meaning **"the other side had not declared when I wrote this"**.
#: Distinct from ``HOLD``, which means "they declared, and they objected". The
#: difference decides whether a transcribed peer verdict blocks a close — see
#: :func:`close_blockers`.
NOT_YET_SPOKEN: Final[str] = "OPEN"

#: The blocker :func:`close_blockers` returns for a file transcribing the peer's
#: verdict as ``OPEN``. Named, not formatted, so the round-level caller can
#: recognise and discharge exactly this one without pattern-matching on prose.
PEER_VERDICT_NOT_YET_SPOKEN: Final[str] = (
    "peer verdict is 'OPEN' — the peer had not declared when this file was written"
)

#: The fields every file must declare, either side (§3).
REQUIRED_WIRE_FIELDS: tuple[str, ...] = (
    "HANDSHAKE-PROTOCOL",
    "HANDSHAKE-ROUND",
    "HANDSHAKE-LAP",
    "HANDSHAKE-FROM",
    "HANDSHAKE-VERDICT",
    "HANDSHAKE-APP-VERSION",
    "HANDSHAKE-RIPPER-VERSION",
    "HANDSHAKE-PIN",
)

#: The additional fields a **closing** file must carry (§5). A `GO` without these
#: is not a close: an agreement that does not name its parties cannot be quoted
#: later, and a round that closed with nothing tested is a release nobody checked.
REQUIRED_CLOSE_FIELDS: tuple[str, ...] = (
    "HANDSHAKE-PEER-VERDICT",
    "HANDSHAKE-OUR-VERSION",
    "HANDSHAKE-OUR-PIN",
    "HANDSHAKE-PEER-VERSION",
    "HANDSHAKE-PEER-PIN",
    "HANDSHAKE-TESTED",
)

#: Fields whose value is drawn from §4's **closed** verdict vocabulary. Anything
#: after the token is prose, and prose in a closed-set field is not decoration.
CLOSED_SET_FIELDS: tuple[str, ...] = (
    "HANDSHAKE-VERDICT",
    "HANDSHAKE-PEER-VERDICT",
)

#: Fields whose value is a **commit SHA and nothing else** (`handshake-protocol.md`
#: §5: ``HANDSHAKE-PEER-PIN: <commit sha>``).
#:
#: **Added 2026-09-12, on the fork's round-16 lap 17 §1a, and they were right.**
#: Their `PEER_PIN_RE` is ``^HANDSHAKE-PEER-PIN:[ \t]*(\S+)[ \t]*$`` — anchored to
#: end of line — so our ``62d0d260 — your lap 15's HANDSHAKE-FROM-COMMIT…`` reads
#: to their gate as the field being ABSENT, and it refused their own closing lap
#: over it. They asked us to check whether ours accepts the prose form. It did.
#:
#: **The sharp part is that we had already built this exact guard and aimed it one
#: field family away.** `closed_set_prose` has said since round 12 that prose after
#: a token makes *"the peer's gate read this field as ABSENT — declare the bare
#: token and move the provenance to <FIELD>-SOURCE"*, which is precisely the defect
#: and precisely the remedy. It covered the verdicts and not the pins, so four laps
#: of ours went out with prose in `HANDSHAKE-PEER-PIN` and nothing objected. A rule
#: enforced at the place it was learned rather than across the surface it governs
#: is `docs/testing.md` §5.o, arriving inside the checker written for §5.o.
#:
#: `HANDSHAKE-PIN` is deliberately NOT here: it names the ripper build under test
#: and several laps legitimately qualify it (`a9aedf0`, `cyanrip 0.9.4-rc2…`), which
#: no anchored pattern on either side reads as a pin field.
PIN_FIELDS: tuple[str, ...] = (
    "HANDSHAKE-OUR-PIN",
    "HANDSHAKE-PEER-PIN",
)

#: A bare vocabulary token: `GO`, `HOLD`, `OPEN`, `WITHDRAWN`.
_BARE_TOKEN: re.Pattern[str] = re.compile(r"^[A-Z][A-Z-]*$")
#: A pin value: hex, 7-40 characters, nothing after it. Deliberately not
#: `_BARE_TOKEN`, which matches SCREAMING-CASE verdicts and would accept none of
#: these — two field families with two vocabularies need two patterns, and sharing
#: one would have to be loosened until it checked neither.
_BARE_SHA: re.Pattern[str] = re.compile(r"^[0-9a-f]{7,40}$")


#: Values that are *present* in `HANDSHAKE-TESTED` and say nothing. Not an attempt at
#: judging prose — just the handful of ways a field gets filled in to satisfy a checker.
_CONTENT_FREE_EVIDENCE: frozenset[str] = frozenset(
    {
        "",
        "-",
        "--",
        "n/a",
        "na",
        "none",
        "nothing",
        "tbd",
        "todo",
        "see above",
        "see below",
        "as above",
        "unchanged",
        "same",
        "ok",
        "yes",
        "done",
        ".",
    }
)

#: Shortest `HANDSHAKE-TESTED` we will accept as evidence. Round 11's real one runs to
#: 900 characters; the shortest honest one still has to name *what ran*, which does not
#: happen in under this. A floor, not a quality bar — see :func:`evidence_blockers`.
_MIN_EVIDENCE_CHARS: int = 40


def evidence_blockers(fields: dict[str, str]) -> list[str]:
    """`HANDSHAKE-TESTED` must carry evidence, not merely exist.

    **The gap this closes.** The close check asked only whether the field was present
    and unambiguous — the *label*, never the *subject*. So a round could close, and a
    release could go out, on ``HANDSHAKE-TESTED: n/a``. That is the shape `CLAUDE.md`
    names twice over: a check satisfied by finding nothing, and a check satisfied by the
    wrong thing. This module's own docstring already warned about a section that is
    "present but empty" passing — the warning was written for sections and never applied
    to the one field whose entire purpose is content. Found by the 2026-08-18
    enforcement audit.

    Three refusals, in the order a lazy fill-in tends to take:

    * **empty or whitespace** — the field exists and says nothing;
    * **a content-free placeholder** — ``n/a``, ``none``, ``see above``, ``ok``;
    * **too short to name what ran** — under :data:`_MIN_EVIDENCE_CHARS`.

    **What this deliberately does NOT do** is judge whether the evidence is *good*. No
    check can, and pretending otherwise would be worse than this: it would let a reader
    treat a pass as a statement about the testing rather than about the field. The claim
    here is exactly *"somebody wrote down what they ran"*, which is the minimum a later
    reader needs in order to disagree.

    Also refuses a **negative** dressed as evidence — a round that closes while stating
    nothing was tested is precisely the release nobody checked, and §5's own comment on
    `REQUIRED_CLOSE_FIELDS` says so.
    """
    value = fields.get("HANDSHAKE-TESTED")
    if value is None or value == AMBIGUOUS:
        return []  # already reported by the presence check; do not double-report
    text = value.strip()
    normalised = text.casefold().rstrip(".").strip()
    if not text:
        return [
            "HANDSHAKE-TESTED is present but EMPTY (§5). A round cannot close on a "
            "field that names no evidence — that is a release nobody checked."
        ]
    if normalised in _CONTENT_FREE_EVIDENCE:
        return [
            f"HANDSHAKE-TESTED says {text!r}, which names no evidence (§5). Write what "
            "actually ran — the suite, the artifacts consumed, the digests re-derived — "
            "and say plainly what was NOT tested."
        ]
    if len(text) < _MIN_EVIDENCE_CHARS:
        return [
            f"HANDSHAKE-TESTED is {len(text)} characters ({text!r}), too short to name "
            f"what ran (§5 wants at least {_MIN_EVIDENCE_CHARS}). A close cites its "
            "evidence so a later reader can disagree with it."
        ]
    return []


def closed_set_prose(text: str) -> list[str]:
    """Closed-set fields in ``text`` that carry prose after the verdict token.

    **Tolerant on input, strict on output — and the asymmetry is the whole point.**
    Our own reader takes the first whitespace-delimited token (see the peer-verdict
    check in :func:`close_blockers`), so a trailing clause is harmless *to us*. The
    cyanrip fork's gate anchors its verdict pattern to end-of-line, so the same line
    matches **nothing** and the field reads as **absent** — their round-9 lap 7 §F2
    measured that against our laps 4 and 6 and reported *"our verdict GO, but no
    peer verdict declared"* on files that declared one.

    That is the CLAUDE.md argv-chokepoint rule arriving on the handshake seam: a
    value we hand the peer must satisfy *their* documented contract, not merely
    ours. A closing `GO` their gate reads as verdict-less would refuse a close that
    both sides agreed to — indistinguishable, from their side, from us never having
    declared it.

    So this is checked on what we **emit**, never used to refuse what we receive:
    being strict about their files would turn their pre-fix laps into errors we
    cannot act on, and §2 rule 6's *"an unrecognised value is not agreement"*
    already fails those closed.

    Fenced blocks are stripped first (§2 rule 2). **That is not a detail** — the
    first version of this sweep omitted it and flagged the fork's lap 7, which is
    conforming and merely *quotes* the bad shape inside a fence to explain it. A
    compliance checker that reads a document's example as a violation is the
    "satisfied by the wrong thing" failure, in the checker.
    """
    return _bare_value_prose(text, CLOSED_SET_FIELDS, _BARE_TOKEN, "verdict token")


def pin_field_prose(text: str) -> list[str]:
    """Pin fields in ``text`` that carry prose after the SHA.

    Same failure and same remedy as :func:`closed_set_prose`, one field family
    over — see :data:`PIN_FIELDS` for why this exists and what it cost.

    Shares that function's implementation rather than copying it: two spellings of
    one safety check is two things to drift, and this whole defect is what happens
    when one surface enforces a rule the other does not.
    """
    return _bare_value_prose(text, PIN_FIELDS, _BARE_SHA, "commit SHA")


def _bare_value_prose(
    text: str, fields: tuple[str, ...], bare: re.Pattern[str], what: str
) -> list[str]:
    """The shared body. ``what`` names the vocabulary in the message."""
    stripped = _strip_fences(text)
    problems: list[str] = []
    for field in fields:
        for match in re.finditer(
            rf"^{re.escape(field)}:[ \t]*(?P<v>.*)$", stripped, re.MULTILINE
        ):
            value = match.group("v").strip()
            if value and not bare.match(value):
                token = value.split()[0]
                problems.append(
                    f"{field} carries prose after {token!r}; the peer's gate anchors "
                    f"its pattern to end-of-line and will read this field as "
                    f"ABSENT. Declare the bare {what} and move the provenance to "
                    f"{field}-SOURCE."
                )
    return problems


#: The optional field that names a build designated to *gather* the evidence a
#: close needs (§6a). It is **not** a pin agreement and must never be read as one.
#:
#: Why the protocol needed it: our own rules deadlocked. A close requires
#: `HANDSHAKE-TESTED`; hardware evidence only comes from the rig; the rig installs
#: the approved build; neither side may move the pin while a round is open — so the
#: rig always runs the build *without* the changes under review, and the round can
#: never close. Every step is a rule both projects hold and together they are
#: unsatisfiable. The fix is to stop conflating "the build we agreed on" with "the
#: build we are testing".
#:
#: Consequence for this gate, and the whole reason the constant exists here rather
#: than being ignored as an unknown field: a file carrying a test pin must be no
#: closer to closing a round than the same file without one (rows C17/C18).
TEST_PIN_FIELD: str = "HANDSHAKE-TEST-PIN"


def declares_no_test_pin(value: str) -> bool:
    """Whether a ``HANDSHAKE-TEST-PIN`` value is a declared ABSENCE, not a build.

    Both projects write ``HANDSHAKE-TEST-PIN: none.`` — *"we considered a test pin
    and there is not one"*, which is a different claim from a missing field and is
    the distinction this protocol makes everywhere else. A reader that cannot make
    it treats the string ``none.`` as a build identifier.

    The fork found it in their gate first and asked us to check ours (round 14
    lap 11 §F2). **We had it too.** Ours never fired only because the one blocker
    that consults the field also requires ``HANDSHAKE-PIN``, which both sides
    always declare — so the latent output was a blocker complaining that a test
    pin was declared, naming a value that disclaims itself. Nothing was
    mis-decided; the message would have been false.

    **Only an exact ``none`` reads as an absence.** Trailing periods and case are
    tolerated because both sides write it as a sentence; ``nonesuch`` stays a pin.
    A gate that *guesses* at absence is the failure this whole file exists to
    prevent — an unrecognised value must read as a build, never as nothing.
    """
    return value.strip().rstrip(".").strip().casefold() == "none"


#: Rounds recorded before the header existed, exempted **by number** — never by a
#: rule like "a missing verdict is fine for old rounds", which is the fallback that
#: lets any new round close by omission. Both sets may shrink, never grow.
THEIR_PRE_HEADER_ROUNDS: frozenset[int] = frozenset({1, 2, 3, 4, 5, 6, 7})
OUR_PRE_HEADER_ROUNDS: frozenset[int] = frozenset({1, 2, 3, 4, 5, 6, 7})


def _strip_fences(text: str) -> str:
    """Remove fenced code blocks, so an *illustrated* field is not a declaration.

    **The third bait shape, and neither project had it.** A declaration is a
    statement the file *makes*, not one it *quotes* — and examples, templates and
    conformance tables legitimately carry field lines at column 0. The fork's gate
    read the example block in our own lap-3 §1 and compiled an illustrated
    ``HANDSHAKE-PEER-VERSION`` into their binary as a fact about us.

    **Ours had the same hole and it did not fire only by luck:** our lap-3 file
    illustrates ``HANDSHAKE-VERDICT: HOLD`` inside a fence *and* declares ``HOLD``
    for real, so the duplicate resolved to the right answer for no good reason. Our
    suite even asserted the **wrong** behaviour — that a fenced field should match
    — with a confident comment about not parsing markdown. It was wrong.

    **What a fence is** is :func:`_fenced_lines`' answer, CommonMark's: indented up
    to three spaces, closed only by a run of the same character at least as long,
    and running to the end of the file when nothing closes it. Until 2026-10-06
    this used a regex that needed a column-0 closing fence of the same length, so
    a field in an unterminated or indented fence was read as declared (TASKS C6).

    Newlines are preserved so nothing that depends on line numbers shifts: each
    fenced line becomes an empty line. Lines are split on ``\\n`` alone, as the
    ``re.MULTILINE`` field patterns that read the result split them.
    """
    lines = text.split("\n")
    return "\n".join(
        "" if fenced else line
        for line, fenced in zip(lines, _fenced_lines(lines), strict=True)
    )


def wire_fields(text: str) -> dict[str, str]:
    """Every column-0 ``KEY: value`` declaration, fenced examples excluded.

    A key declared twice with *different* values maps to :data:`AMBIGUOUS`.

    **Cached by text, and a fresh dict every call.** ``--status`` grades every
    round against every lap, and measured on 2026-09-26 it parsed each of the
    record's files about 30 times: 9,389 calls, 3.3 s per ``round_status()``,
    paid again by every test and every release gate that asks. The answer depends
    on the text alone, so it is parsed once. A copy is returned so a caller that
    edits its result cannot change what the next caller reads.
    """
    return dict(_parse_wire_fields(text))


@functools.lru_cache(maxsize=4096)
def _parse_wire_fields(text: str) -> tuple[tuple[str, str], ...]:
    """The parse behind :func:`wire_fields`, as an immutable value it can cache."""
    seen: dict[str, str] = {}
    for match in _WIRE_FIELD.finditer(_strip_fences(text)):
        key, value = match.group("key"), match.group("value")
        if key in seen and seen[key] != value:
            seen[key] = AMBIGUOUS
        elif key not in seen:
            seen[key] = value
    return tuple(seen.items())


def wire_verdict(text: str) -> str | None:
    """The declared verdict, or None if the file states none.

    ``GO`` is the only affirmative. ``OPEN``, ``HOLD``, an unrecognised value and
    an ambiguous double declaration all mean *not closed*.
    """
    value = wire_fields(text).get("HANDSHAKE-VERDICT")
    if value is None:
        return None
    if value == AMBIGUOUS:
        return "HOLD"
    token = value.split()[0] if value.split() else ""
    if token == AFFIRMATIVE:
        return AFFIRMATIVE
    return token if token in VERDICT_VOCABULARY else "HOLD"


#: The value ``--emit`` writes, and the one a lap keeps until the operator releases it.
#: Spelled as a sentence rather than a bare ``no`` so a human opening the file in a
#: chat client or a file manager — the two places these are actually read — gets the
#: instruction and not just a token to look up.
READY_TO_READ_NO: str = "no — not announced; do not read or act on this lap yet"

#: First round the field is REQUIRED on. Every lap up to and including 18 was
#: hand-carried, so delivery *was* the announcement and there is nothing to record
#: retroactively. Pinned as a constant, and asserted in a test, for the same reason
#: the protocol pins its own round-8 boundary: widening an exemption must be a
#: visible edit rather than a side effect.
READY_TO_READ_REQUIRED_FROM_ROUND: int = 19


def ready_to_read(text: str, *, round_hint: int | None = None) -> bool | None:
    """Has the operator released this lap for the peer to read? **Tri-state.**

    ``True`` released, ``False`` explicitly held, ``None`` *not determined* — the
    field is absent.

    **Why a lap is not live merely because it is committed.** Maintainer directive,
    2026-09-14: *"a lap should not be seen as ready to read and use until I am told
    to do so and let the other repo know."* When transport moved to git the day
    before, this project wrote *"publishing IS sending"* — which collapses two acts
    that had been separate for eighteen rounds. Under hand transport the operator
    **was** the transport, so a lap they had not weighed simply never moved. Under
    git nothing stops a peer reading a draft, a lap found wrong ten minutes later, or
    one the operator has not yet stood behind.

    **Tri-state, never a boolean, and never a permissive default.** ``None`` is a
    real answer and it is not a yes: §2 rule 4 of the shared protocol says an absent
    required field fails closed, and this module's own history is full of the other
    mistake — *an unrecognised build tag is never reported as unapproved*, the same
    shape from the other side. A caller that wants a decision asks
    :func:`is_released_for_reading`, which resolves ``None`` against the round.
    """
    value = wire_fields(text).get("HANDSHAKE-READY-TO-READ")
    if value is None:
        return None
    if value == AMBIGUOUS:
        # Declared twice with different values. §2 rule 3: do not take the first, do
        # not take the last — refuse. A held lap and a released lap in one file is
        # exactly the case where guessing is worst.
        return False
    token = value.split()[0].strip().lower() if value.split() else ""
    return token in {"yes", "released", "announced"}


def is_released_for_reading(text: str, *, round_hint: int | None = None) -> bool:
    """Resolve :func:`ready_to_read`'s tri-state against the grandfather boundary.

    A lap from a round before :data:`READY_TO_READ_REQUIRED_FROM_ROUND` that says
    nothing is treated as released — those were hand-carried and the hand-over was
    the announcement. From that round on, silence is **not** consent.
    """
    state = ready_to_read(text, round_hint=round_hint)
    if state is not None:
        return state
    number = round_hint if round_hint is not None else declared_round(text)
    if number is None:
        # No round to resolve against and no declaration. Fail closed: a file we
        # cannot place is not one we act on.
        return False
    return number < READY_TO_READ_REQUIRED_FROM_ROUND


#: Prose that asserts a lap is HELD. Matched on the BODY at release time, because
#: `--announce` rewrites the declaration and cannot rewrite a sentence about it.
#:
#: Deliberately narrow: it looks for a claim ABOUT THE FIELD or a bolded "this lap
#: is HELD", not for the word "held" anywhere — a lap legitimately discusses held
#: laps (its own `-OBSERVED` cell, the peer's drafts), and a pattern that fired on
#: those would be refused wholesale rather than obeyed.
_BODY_CLAIMS_HELD: re.Pattern[str] = re.compile(
    r"(?:this lap is\s+\**HELD)"
    r"|(?:HANDSHAKE-READY-TO-READ`?\s+reads\s+`?no)"
    r"|(?:`?HANDSHAKE-READY-TO-READ`?:\s*no\b(?!\s*—\s*not))",
    re.IGNORECASE,
)


def _without_quoted_spans(line: str) -> str:
    """``line`` with quoted material removed, so a REPORT is not read as a CLAIM.

    Backticked code, ``*"…"*`` emphasis-quotes and a leading ``>`` blockquote are
    how this correspondence cites the other side — and how a lap cites its own
    earlier wording when reporting a defect in it. Matching inside them makes the
    lap that explains a problem indistinguishable from the lap that has it.
    """
    if line.lstrip().startswith(">"):
        return ""
    without_code = re.sub(r"`[^`]*`", " ", line)
    return re.sub(r'\*"[^"]*"\*|"[^"]*"', " ", without_code)


def closing_pin_problem(text: str, approves: str) -> str:
    """Why a ``GO`` lap's ``HANDSHAKE-PIN`` is wrong, or ``""``. Pure (TASKS R412).

    ``approves`` is the build this round's ``GO`` approves: the build under review
    while a round reviews one, else the approved pin. A lap that is not ``GO``
    approves nothing, so its header is left alone.
    """
    if not re.search(r"^HANDSHAKE-VERDICT:[ \t]*GO\b", text, re.MULTILINE):
        return ""
    found = re.search(
        r"^HANDSHAKE-PIN:[ \t]*`?(?P<pin>[0-9a-f]{7,40})\b", text, re.MULTILINE
    )
    if found is None:
        return "it says GO and declares no HANDSHAKE-PIN, so it approves no build"
    pin = found.group("pin")
    if pin.startswith(approves) or approves.startswith(pin):
        return ""
    return (
        f"it says GO, and its HANDSHAKE-PIN is {pin}, but the build this round's GO "
        f"approves is {approves}. Correct the header before releasing it: a sent lap "
        "is never edited"
    )


#: From this round, two closing laps must name one build (their round 47 lap 3 S5).
#: Round 46 closed on `6366c07` (ours, a header carried over) and `b01dfff`; both
#: texts approve `b01dfff`, a sent lap is never edited, and it is the only one of the
#: 39 rounds closed `GO`/`GO` where the two differ, so the rule starts after it.
PINS_AGREE_FROM_ROUND: Final[int] = 47


def two_builds_problem(ours: Path, theirs: Path, round_num: int) -> str:
    """Why two closing laps do not approve one build, or ``""`` (TASKS R422).

    ``HANDSHAKE-PIN`` is *the agreed build* (protocol §6a), read here from each lap
    itself. Two hashes agree where one begins with the other. A pin that is absent,
    doubled or no hash cannot be compared, and that refuses: fail closed.
    """
    if round_num < PINS_AGREE_FROM_ROUND:
        return ""
    pins: list[str] = []
    for lap in (ours, theirs):
        value = wire_fields(_safe_read(lap)).get("HANDSHAKE-PIN", "")
        found = re.match(r"`?(?P<pin>[0-9a-f]{7,40})\b", value)
        if found is None:
            return f"{lap.name} declares no one HANDSHAKE-PIN to compare"
        pins.append(found.group("pin"))
    if pins[0].startswith(pins[1]) or pins[1].startswith(pins[0]):
        return ""
    return (
        f"both sides say GO, on two builds: our {ours.name} declares HANDSHAKE-PIN "
        f"{pins[0]} and their {theirs.name} declares {pins[1]}"
    )


def announce_lap(
    path: Path,
    *,
    on: str | None = None,
    peer: Path | None = None,
    word: str | None = None,
) -> int:
    """Flip one lap to released. **Only ever on the operator's instruction.**

    Editing a file after it exists is normally forbidden — protocol §3, *"never edit
    a file already sent"* — and this is not an exception to that rule, it is the
    rule's precondition made explicit. **An unannounced lap has not been sent**,
    which is the entire point of the field: before the flip the peer has been told
    not to read it, so its bytes are not yet anything anyone relies on. After the
    flip they are frozen exactly as before, and ``tests/test_sent_laps_are_immutable``
    pins them.

    Refuses rather than guesses in four cases, because every one of them is a way to
    release something nobody meant to:

    * the file does not exist;
    * it is **inbound** — the peer's operator releases their laps, not ours;
    * it is already released — a second announcement would restamp the date and
      quietly rewrite when we stood behind it;
    * it declares no ``HANDSHAKE-READY-TO-READ`` line at all, which means it predates
      the field or was hand-written; adding one here would be inventing a declaration
      rather than changing one.
    """
    import datetime

    if not path.is_file():
        sys.stderr.write(f"no such lap: {path}\n")
        return 2
    text = path.read_text(encoding="utf-8")
    if "inbound" in path.parts:
        sys.stderr.write(
            f"{path.name} is INBOUND — it is the peer's lap and theirs to release. "
            "Announcing it here would record our operator standing behind their "
            "file.\n"
        )
        return 2
    state = ready_to_read(text)
    if state is None:
        sys.stderr.write(
            f"{path.name} declares no HANDSHAKE-READY-TO-READ line, so there is "
            "nothing to flip. Adding one now would invent a declaration rather than "
            "change one — regenerate the lap with --emit, or add the field by hand "
            "and say why in the commit.\n"
        )
        return 2
    if state:
        sys.stderr.write(
            f"{path.name} is already released. Re-announcing would restamp the date "
            "and rewrite when we stood behind it.\n"
        )
        return 2

    # REFUSE A LAP WHOSE BODY STILL SAYS IT IS HELD, and refuse at the moment of
    # release, which is the one moment the prose can still be fixed.
    #
    # **The fork found this in our round-22 lap 2 (their §H1).** Line 9 declared
    # `yes`; line 283 — our §F, the section a reader opens *to find out whether they
    # may read it* — still read *"This lap is HELD: HANDSHAKE-READY-TO-READ reads
    # `no`"*. The field is authoritative and both gates read the field, so nothing
    # mis-parsed. **The exposure is the human**, and the half a human reads was the
    # stale one.
    #
    # The cause is this function: it rewrites the DECLARATION and leaves the PROSE,
    # so an automated release necessarily leaves any lap that restates the field
    # asserting both states at once. That is not a mistake a careful author avoids —
    # it is a thing the tool does, so the tool is where it gets caught. Fail closed:
    # the operator fixes one sentence and re-runs, rather than discovering it in a
    # peer's lap.
    # **Scanned from the BODY only, and the first version of this check did not
    # do that** — it flagged the declaration line `HANDSHAKE-READY-TO-READ: no`,
    # which is the one line `--announce` exists to rewrite. A guard that refuses
    # every held lap refuses every announce, which is the check being satisfied by
    # its own subject rather than by the defect.
    # **A CLAIM IS WHAT A FILE STATES, NEVER WHAT IT QUOTES** — the rule this
    # project already holds for wire fields (`_strip_fences`), applied to prose.
    #
    # The first version of this check had no such exclusion and **refused the very
    # lap that reports the defect**: round 22 lap 4 quotes lap 2's offending
    # sentence three times while explaining the fix, and every quotation looked
    # like a claim. That is `CLAUDE.md`'s *"a format's own documentation is the
    # likeliest place to trip its parser"*, arriving inside the parser written that
    # hour — and it is the false-alarm case the narrowness test was supposed to
    # cover and did not, because that test only covered discussing OTHER laps.
    #
    # So: fences out, then markdown-quoted spans out. A sentence inside `*"…"*`,
    # inside backticks, or on a `>` blockquote line is being reported, not asserted.
    body_text = _strip_fences(text)
    all_lines = body_text.splitlines()
    body_starts_at = next(
        (i + 1 for i, line in enumerate(all_lines) if line.rstrip() == "---"),
        0,  # no separator: treat the whole file as body rather than skipping it
    )
    stale = [
        (number, line.strip())
        for number, line in enumerate(
            all_lines[body_starts_at:], start=body_starts_at + 1
        )
        # The column-0 declaration itself is not prose, whatever its value: it is
        # the line this function rewrites. Skipping it only by the `---` separator
        # failed for every lap without one (all of ours from round 25), and a held
        # value written as a bare `no` then refused its own announce (2026-10-11,
        # our round 31 lap 5); only the skeleton's `no — not announced` slipped
        # past, through the pattern's lookahead.
        if not line.startswith("HANDSHAKE-READY-TO-READ:")
        and _BODY_CLAIMS_HELD.search(_without_quoted_spans(line))
    ]
    if stale:
        sys.stderr.write(
            f"{path.name} declares itself HELD in its own body, so releasing it "
            "would leave the document asserting both states — and the half a human "
            "reads is the one that would be wrong:\n"
        )
        for number, line in stale:
            sys.stderr.write(f"  line {number}: {line[:100]}\n")
        sys.stderr.write(
            "Rewrite those sentences to CITE the HANDSHAKE-READY-TO-READ field "
            "rather than restate its value, then re-run --announce. Nothing was "
            "announced.\n"
        )
        return 2

    # REFUSE A NUMBER THE PEER HAS ALREADY CLAIMED — K1, agreed in round 22 and
    # written into v6 §4a: *"a lap is SENT when it is released, and its number is
    # claimed then … a held lap whose number has been taken is renumbered before it
    # is released."*
    #
    # **Round 25 is why this is here.** The fork released their lap 2 at 04:56 UTC;
    # we released a lap 2 of our own about eight hours later, because nothing looked
    # at their record before the flip. Two released laps with one number are
    # ambiguous (§2 rule 3). This check reads only what we have FILED, so it cannot
    # see a lap we have not fetched — fetching and filing the peer's branch before an
    # announce is the runbook's step, and this is the backstop for when the file is
    # here and the renumbering was forgotten.
    ours_round = round_number(path)
    ours_lap = _lap_of(path)
    inbound = path.parent.parent / "inbound"
    if ours_round is not None and ours_lap not in (None, AMBIGUOUS_LAP):
        claimed = sorted(
            (_lap_of(peer), peer.name)
            for peer in inbound.glob("round-*-lap-*.md")
            if round_number(peer) == ours_round
            and _lap_of(peer) not in (None, AMBIGUOUS_LAP)
            # The SAME number, as K1 says (§4a): "the number belongs to whichever
            # is released first". A higher peer number takes nothing from ours;
            # until 2026-10-21 this read `>=` and refused round 36's lap 3, which
            # both operators had numbered to come after the fork's lap 4.
            and _lap_of(peer) == ours_lap
            and ready_to_read(_safe_read(peer)) is True
        )
        if claimed:
            highest = max(number for number, _ in claimed)
            sys.stderr.write(
                f"{path.name} is lap {ours_lap}, but the peer has already RELEASED "
                f"{', '.join(name for _, name in claimed)} in round {ours_round}. "
                "Under K1 a lap number is claimed when it is released, so this one "
                f"is taken: renumber this lap to {highest + 1} (and its "
                "HANDSHAKE-LAP line), answer what their lap said, then re-run "
                "--announce. Nothing was announced.\n"
            )
            return 2

    # REFUSE A LAP OUR OWN LSL CHECKER REFUSES, OR ONE NAMING SHARED-FILE VERSIONS
    # ITS DECLARED PROTOCOL DOES NOT NAME (TASKS R381, R382, R387). Our round 46
    # lap 2 was announced with 49 refusals, because nothing here asked; the fork's
    # round 46 lap 3 S11 to S14 found it. Asked here, at the release, as well as by
    # `--check`, because the release is the act that can no longer be taken back.
    unreleasable = lsl_gate_problems(path) + shared_version_problems(path, ours=True)
    # And one that leaves an open item out, on our list or the fork's (TASKS R449).
    # Read here only: a sent lap is not answerable to what opened after it.
    from lap_form import FORM_FROM
    from lap_lists import release_problems
    from lap_sections import sent_line
    from peer_reader import reader_problems

    peer = peer or _REPO_ROOT.parent / "cyanrip"
    place = _gate_place(path)
    unreleasable += standing_gate_problems(path)
    unreleasable += release_problems(text, place, path.name, peer)
    if place >= FORM_FROM:  # TASKS R463: the reader that will judge it, first
        unreleasable += reader_problems(path.resolve(), peer)
        if sent_line("", word) is None:
            unreleasable.append(
                f"{path.name}: give the owner's words that send it, with --word "
                "(TASKS R463)"
            )
    # And a `GO` without the §5e ledger (TASKS R327, row C44): `--check` asks it,
    # through `check_wire_header`'s close blockers, and this did not, so a held
    # `GO` lap nobody had checked could be released and refused only at the close.
    unreleasable += [f"{path.name}: {b}" for b in agreed_changes_blockers(text)]
    # And one that does not end in exactly one line end: the envelope keeps one, so
    # it unpacks to other bytes than the lap's (round 48 lap 2, found in its tests).
    raw = path.read_bytes()
    if not raw.endswith(b"\n") or raw.endswith(b"\n\n"):
        unreleasable.append(f"{path.name}: it must end in exactly one line end")
    # And a `GO` whose header names another build than it approves (TASKS R412):
    # round 46 lap 12 approved `.39` in its text over `.38`'s pin in its header.
    pin_problem = closing_pin_problem(text, _fork_pin())
    if pin_problem:
        unreleasable.append(f"{path.name}: {pin_problem}")
    if unreleasable:
        sys.stderr.write(
            f"{path.name} is not released: fix these in the held lap, then re-run "
            "--announce. Nothing was announced.\n"
        )
        for problem in unreleasable:
            sys.stderr.write(f"  - {problem}\n")
        return 2

    # The UTC date, like every stamp on a lap (`CLAUDE.md`, *Times*): the local
    # date is a day off in the evening in New York (ruff DTZ011, external
    # review of 2026-10-27, item 3.4).
    when = on or datetime.datetime.now(datetime.UTC).date().isoformat()
    # From round 48 lap 6 the line gives the owner's words, as the fork's laps do.
    line_new = sent_line(when, word) or (
        f"HANDSHAKE-READY-TO-READ: yes — released by the operator on {when}; "
        "the peer has been told it is ready to read"
    )
    # Rewrite the whole declaration LINE rather than a substring of the emitted
    # default, so a reworded `no` still flips — and assert the edit LANDED below,
    # because a replace whose anchor has moved is this project's recorded way to get
    # a confident no-op. (Measured again on 2026-09-14, in the probe written to test
    # this very function.)
    updated = re.sub(
        # A function, because a backslash in the words is a letter and not an escape.
        r"^HANDSHAKE-READY-TO-READ:.*$",
        lambda _line: line_new,
        text,
        count=1,
        flags=re.MULTILINE,
    )
    if updated == text:
        sys.stderr.write(
            f"the HANDSHAKE-READY-TO-READ line in {path.name} was not rewritten — "
            "the edit did not land, so nothing was announced.\n"
        )
        return 2
    path.write_text(updated, encoding="utf-8")
    # Read it back and re-derive, rather than trusting the write. A tool that reports
    # success without changing the answer is the failure this field exists to
    # prevent, arriving through the tool that sets it.
    if not ready_to_read(path.read_text(encoding="utf-8")):
        sys.stderr.write(
            f"{path.name} still does not read as released after the edit.\n"
        )
        return 2
    sys.stdout.write(
        f"{path.name}: released to read, {when}.\n"
        "Commit and push it, then tell the operator which commit it is on.\n"
    )
    return 0


def declared_round(text: str) -> int | None:
    """The round a file *declares*, or None. Independent of its filename.

    `round_number()` reads the name; this reads the header. Both exist because §3
    requires them to agree and a check needs each separately to say so.
    """
    value = wire_fields(text).get("HANDSHAKE-ROUND")
    if value is None or value == AMBIGUOUS:
        return None
    try:
        return int(value.split()[0])
    except (ValueError, IndexError):
        return None


def close_blockers(text: str, round_hint: int | None = None) -> list[str]:
    """Why this file does not close a round. Empty list means it does.

    Separate from :func:`wire_verdict` because "did they say GO" and "is that GO
    sufficient" are different questions, and §5 makes the second the operative
    test. The gate must name **which** field is absent rather than refusing
    without a reason.
    """
    fields = wire_fields(text)
    verdict = fields.get("HANDSHAKE-VERDICT")
    if verdict is None:
        return ["no HANDSHAKE-VERDICT declared (§2 rule 4)"]
    if verdict == AMBIGUOUS:
        return ["HANDSHAKE-VERDICT declared more than once (§2 rule 3)"]
    token = verdict.split()[0] if verdict.split() else ""
    if token != AFFIRMATIVE:
        if token not in VERDICT_VOCABULARY:
            return [f"unrecognised verdict {token!r} (§4)"]
        return [f"verdict is {token}, not GO"]

    blockers: list[str] = []
    # THE IDENTITY FIELDS ARE PART OF A CLOSE, and this is where they were missing.
    #
    # `check_inbound` validated them; the *gate* never did. So a round-8 file
    # declaring GO with every §5 close field and **none** of `HANDSHAKE-FROM` /
    # `-APP-VERSION` / `-RIPPER-VERSION` / `-PIN` closed the round. Our lap-5 reply
    # told the fork "all four of our v1 additions required — yes", which was true of
    # one function and false of the one that decides releases: one half of a
    # two-half check, again.
    #
    # Found because the fork had the identical gap — *"our gate parsed all four and
    # enforced none"* — reported it in their lap 4, and in lap 6 said plainly that
    # our claim was a code-reading claim with no conformance row behind it. It was.
    # Rows C9/C10 now exercise it (`tests/test_handshake_conformance.py`).
    #
    # Round-gated: rounds in the grandfather set predate the header entirely, and
    # demanding fields of a file written before the spec would refuse history.
    # `round_hint` is the round the CALLER knows this file belongs to — from its
    # directory and filename. It matters because the pre-header rounds have no
    # header at all, so reading the round out of the text returns None for exactly
    # the files the exemption exists for. Without the hint this over-fired and
    # reported rounds 1-6 as OPEN: a grandfather clause keyed on a field the
    # grandfathered files do not have. An unknown round is treated as exempt —
    # a file we cannot place is not a file we can hold to a later spec.
    num = round_hint if round_hint is not None else declared_round(text)
    grandfathered = num is None or num in (
        OUR_PRE_HEADER_ROUNDS | THEIR_PRE_HEADER_ROUNDS
    )
    if not grandfathered:
        for key in REQUIRED_WIRE_FIELDS:
            value = fields.get(key)
            if value is None:
                blockers.append(
                    f"a closing file must declare {key} (§3) — an agreement that "
                    "does not name its parties cannot be quoted later"
                )
            elif value == AMBIGUOUS:
                blockers.append(f"{key} declared more than once (§2 rule 3)")
    for key in REQUIRED_CLOSE_FIELDS:
        value = fields.get(key)
        if value is None:
            blockers.append(f"a closing file must declare {key} (§5)")
        elif value == AMBIGUOUS:
            blockers.append(f"{key} declared more than once (§2 rule 3)")
    blockers.extend(evidence_blockers(fields))
    # Rows C23 and K2 (what the lap says it holds) and C44 (the §5e ledger). C23 is a
    # v3/v4 row and binds on a closing file exactly as C9's identity fields do; the
    # grandfathered rounds predate it. C45 is the other half of C44 and is why the
    # ledger's CONTENT is never read here.
    if not grandfathered:
        blockers.extend(inbound_field_problems(text, num))
        blockers.extend(lap_rule_problems(text, num))
    blockers.extend(agreed_changes_blockers(text))
    # Row C46 (v7 §3): keyed on the declared version, so it is silent on every
    # file declaring 6 or less, grandfathered rounds included.
    blockers.extend(next_lap_problems(text))
    peer = fields.get("HANDSHAKE-PEER-VERDICT")
    if peer is not None and peer != AMBIGUOUS and peer.split()[:1] != [AFFIRMATIVE]:
        # "They did not object" is never "they agreed" — and the peer verdict is
        # TRANSCRIBED, not judged, so a peer HOLD written down honestly must block.
        #
        # **BUT `OPEN` IS NOT AN OBJECTION, AND TREATING IT AS ONE MADE A CORRECTLY
        # CLOSED ROUND IMPOSSIBLE TO CLOSE.** `HANDSHAKE-PEER-VERDICT` is this
        # file's author transcribing what the OTHER side had declared *at the moment
        # they wrote*. On the last lap of a round, one side necessarily speaks last
        # — and the side that speaks first can only ever transcribe `OPEN`, because
        # the closing verdict does not exist yet. So this check could be satisfied
        # only by a round in which the PEER writes the final lap.
        #
        # Invisible for three rounds because the peer did write last in every one of
        # them (19, 20, 21 all carry `HANDSHAKE-PEER-VERDICT: GO` in their newest
        # inbound file). Round 22 is the first where we close: their lap 3 declared
        # GO with a **pre-commit** — *"if your lap declares GO this round closes at
        # four"* — so by design there is no lap 5 of theirs to record our GO, and
        # their honest `OPEN` would have held the round open permanently. The gate
        # printed its own contradiction: `we-verified=yes (GO) they-verified=yes
        # (GO)  -> OPEN`.
        #
        # The pre-commit is the mechanism this project ADOPTED to make rounds
        # terminate (CLAUDE.md Critical rule #12, round 7's convergence proposal —
        # *"the one that actually ends rounds"*). A close gate that no pre-commit
        # close can satisfy defeats the only mechanism that ends rounds.
        #
        # Returned as a DISTINCT, named blocker rather than silently dropped: it is
        # a real blocker on this file alone, and only the round-level caller holds
        # the evidence that discharges it (our own first-hand verdict, and the lap
        # ordering that makes the transcription stale rather than wrong). A
        # per-file check must not guess at a round-level fact.
        if peer.split()[:1] == [NOT_YET_SPOKEN]:
            blockers.append(PEER_VERDICT_NOT_YET_SPOKEN)
        else:
            blockers.append(f"peer verdict is {peer!r}, not GO (§5)")
    # A TEST PIN IS NOT A PIN AGREEMENT (§6a, row C18). A test pin may accompany a
    # valid close — that is the normal sequence, since the evidence a close cites
    # was gathered on it — but it must never *substitute* for `HANDSHAKE-PIN`. The
    # failure this refuses is a file that names only the build it tested and closes
    # the round on it, moving the production pin to something never agreed.
    #
    # Deliberately checked here rather than left to the required-field sweep above:
    # that sweep is round-gated by the grandfather clause, and a test pin is a v2
    # addition that can only appear on files written after it existed.
    test_pin = fields.get(TEST_PIN_FIELD)
    if (
        test_pin is not None
        and test_pin != AMBIGUOUS
        and not declares_no_test_pin(test_pin)
    ):
        agreed = fields.get("HANDSHAKE-PIN")
        if agreed is None or agreed == AMBIGUOUS:
            blockers.append(
                f"{TEST_PIN_FIELD} is declared but HANDSHAKE-PIN is not (§6a) — a "
                "test pin names the build that gathered the evidence, never the "
                "build being agreed to, and it must not be read as one"
            )
    return blockers


def protocol_refusal(text: str) -> str | None:
    """A reason to refuse the file on protocol-version grounds, or None."""
    declared = wire_fields(text).get("HANDSHAKE-PROTOCOL")
    if declared is None:
        return None
    if declared == AMBIGUOUS:
        return "HANDSHAKE-PROTOCOL declared more than once"
    try:
        version = int(declared.split()[0])
    except (ValueError, IndexError):
        return f"HANDSHAKE-PROTOCOL: {declared!r} is not an integer"
    if version > PROTOCOL_VERSION:
        return (
            f"file declares protocol v{version}; this gate implements "
            f"v{PROTOCOL_VERSION} — refusing rather than guessing which rules it "
            "is not applying (§3)"
        )
    return None


def refused_round_files(paths: Iterable[Path]) -> list[str]:
    """Every file in a round this gate must refuse on version grounds (row C15).

    **THE SAME PREDICATE ``--check`` USES, ON THE PATH THAT DECIDES A CLOSE.** Until
    2026-09-22 :func:`protocol_refusal` had exactly one caller, :func:`check_wire_header`,
    so the validation path refused a file one version ahead while :func:`round_status`
    and ``--release-gate`` read its verdict anyway. Measured in the round-24 rehearsal:
    our v4 ``GO`` plus a peer v5 ``GO`` read **CLOSED** and ``--release-gate`` exited
    **0**, while ``--check`` refused the peer lap. One gate, two answers to *may I
    trust this file* — and the conformance row that should have caught it asserted
    the helper's return value, never the gate's behaviour.

    **Any file in the round, not only the newest.** A round containing a lap written
    under rules we do not implement is a round we cannot grade, whichever lap governs
    its verdict: the newer lap may lean on a clause of the older one's version.
    """
    refused: list[str] = []
    for path in paths:
        reason = protocol_refusal(_safe_read(path))
        if reason is not None:
            refused.append(f"{path.parent.name}/{path.name}: {reason}")
    return refused


# --- Protocol v5: where a transcribed peer verdict may be resolved from --------
#
# §5 requires every closing file to TRANSCRIBE the peer's verdict. Under v4 that
# made one lap per round unavoidable: the side that speaks first writes before the
# answer it must transcribe exists, so somebody always owed a lap whose only content
# was a copy. v5 §5b lets a gate resolve the peer verdict from the peer's own newest
# lap instead, and §5c makes that safe by refusing any lap its operator has not
# released. The field `HANDSHAKE-PEER-VERDICT-SOURCE` is ours — introduced in round
# 23 lap 2 before the clause existed, adopted verbatim by the spec.

#: The field naming where ``HANDSHAKE-PEER-VERDICT`` was transcribed from (§5b).
PEER_VERDICT_SOURCE_FIELD: Final[str] = "HANDSHAKE-PEER-VERDICT-SOURCE"

#: The first protocol version whose files must declare both peer-verdict fields
#: (row C41), and whose closes are resolved under §5b. **Files declaring less are
#: graded by the rules they declare** — the reasoning row C29 gives for refusing an
#: under-declared file: a file's version is a request to be read by that version's
#: rules. So v4 rounds keep their v4 close semantics, byte for byte, under this gate.
PEER_VERDICT_SOURCE_FROM_PROTOCOL: Final[int] = 5

#: Prefix of every status line about a §5b resolution. Printed on every path that
#: reports a round's state, including a release the gate ALLOWS — row C42: a close
#: resting on a file in the peer's tree must say which file, or it cannot be
#: audited later. Deliberately never ends a line with ``OPEN``: the release gate
#: counts lines ending in ``OPEN`` as open rounds.
SOURCE_LINE_PREFIX: Final[str] = "  §5b "

#: Prefix of each line naming a blocker that holds a round's close open, one per
#: blocker per newest file (see the end of `_grade_round`). Indented two spaces
#: by the caller, and every such line ends in ``(§5)``, never in ``OPEN``.
BLOCKS_CLOSE_PREFIX: Final[str] = "blocks the close: "

#: Printed under a round this gate reads CLOSED only because §5b step 3 resolved the
#: PEER's closing file from a newer lap of OURS that the peer's file does not list.
#:
#: **Why it exists (round 24, 2026-09-23).** Round 24 closed on our gate the moment our
#: lap 2 was released, while the fork's gate — which reads "enumerated" literally
#: until v6 — needed their lap 3. So "the round is closed" named two different laps on
#: the two sides, and this output was silent about it. The cost was concrete: our lap 2
#: promised the pin would roll "when round 24 closes on BOTH gates", our suite rolled it
#: on ours, and nothing on screen said the two differed. Not a blocker — both sides HAVE
#: declared GO, which is the protocol's close — but a gate that prints a bare CLOSED
#: while the peer's gate prints OPEN is two surfaces answering one question
#: differently. Retired by v6, which makes both gates close on the same lap (TASKS.md,
#: round 25). Ends in ")" so the release gate never counts it as an OPEN round.
#:
#: **Printed only for a peer closing file below
#: :data:`ENUMERATION_NOT_REQUIRED_FROM_PROTOCOL`.** Until 2026-09-30 it printed for
#: every §5b step-3 close whatever the peer declared, so rounds 28 and 29, both at
#: protocol 6, each told us to *"hold a release for that lap"*, a lap of the fork's that
#: never came and was never needed: their `STATUS.md` records round 28 *"CLOSED
#: `GO`/`GO` … on Platterpus's lap 9 by v6 §5b step 3, with no lap 10 of ours"*
#: (`cyanrip@18f79dc5:docs/handshake/STATUS.md:65`). The docstring said "retired by
#: v6"; nothing in the code asked which protocol the peer was on.
CLOSED_ONE_LAP_EARLY_NOTE: Final[str] = (
    "{name} is CLOSED on this gate one lap before a gate that reads 'enumerated' "
    "literally: {peer_file} does not list {our_file}, so the fork's gate (literal "
    "until v6) closes this round on their next lap — hold a release for that lap "
    "(round-25 item: one close lap for both gates)"
)

#: The protocol from which §5b step 1 no longer requires the candidate lap to be
#: enumerated in the closing file's own ``HANDSHAKE-INBOUND-HELD`` (v6's amendment to
#: step 1). A peer gate that closes a file declaring this or later closes on the same
#: lap ours does, so :data:`CLOSED_ONE_LAP_EARLY_NOTE` has nothing to warn about.
#: Named apart from :data:`V6_FIELDS_FROM_PROTOCOL`: the two moved in the same version,
#: and are separate rules.
ENUMERATION_NOT_REQUIRED_FROM_PROTOCOL: Final[int] = 6


def peer_gate_needs_enumeration(text: str) -> bool:
    """Whether a gate closing this file still reads "enumerated" in §5b step 1
    literally, so it closes one lap later than a gate resolving by step 3 alone.

    Keyed on the protocol the file declares, because that is the version its gate
    grades it under. A file with no readable declaration answers ``True``: the note
    it gates is a warning, and a warning printed in doubt costs one line.
    """
    version = declared_protocol(text)
    return version is None or version < ENUMERATION_NOT_REQUIRED_FROM_PROTOCOL


_ROUND_DIGEST_SCRIPT: Final[Path] = (
    Path(__file__).resolve().with_name("round_digest.py")
)
_round_digest_module: ModuleType | None = None


def _round_digest() -> ModuleType:
    """``scripts/round_digest.py``, loaded by path — it is a CLI, not a package.

    Loaded rather than re-implemented because §5b reads only an **enumerated** lap
    (row C37), and "what counts as one lap" already has one implementation here,
    the one the digest uses (§5a). Two predicates for one rule is how the two
    halves of one gate come to disagree; they already would have — ``wire_fields``
    tolerates a field repeated with the same value, and §5a's lap test does not.
    """
    global _round_digest_module
    if _round_digest_module is None:
        name = "_handshake_round_digest"
        spec = importlib.util.spec_from_file_location(name, _ROUND_DIGEST_SCRIPT)
        if spec is None or spec.loader is None:
            raise RuntimeError(f"cannot load {_ROUND_DIGEST_SCRIPT}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module  # @dataclass resolves its module by name
        spec.loader.exec_module(module)
        _round_digest_module = module
    return _round_digest_module


def counts_as_one_lap(text: str) -> bool:
    """§5a's lap test — the digest's own function, not a copy of it."""
    result: bool = _round_digest().counts_as_one_lap(text)
    return result


def declared_protocol(text: str) -> int | None:
    """The protocol version a file declares, or None if it declares no usable one."""
    value = wire_fields(text).get("HANDSHAKE-PROTOCOL")
    if value is None or value == AMBIGUOUS:
        return None
    try:
        return int(value.split()[0])
    except (ValueError, IndexError):
        return None


def _record_files(round_number: int) -> list[Path]:
    """Every file of round ``round_number`` in our record, in all three directories."""
    return [
        path
        for directory in (OUTBOUND_DIR, INBOUND_DIR, VERIFIED_DIR)
        for path in _round_files(directory, round_number)
    ]


def protocol_to_declare(round_number: int) -> int:
    """The protocol our next lap of ``round_number`` declares: never less than the record.

    Row C29 refuses a lap declaring a lower protocol than an earlier lap of the same
    record. Our round 32 lap 4 did exactly that: `--emit` read :data:`DECLARED_PROTOCOL`
    alone, which said 7, while the fork's lap 3 had declared 8. So the value is the
    higher of the constant and the highest version any lap of the round declares.
    """
    declared = [declared_protocol(_safe_read(p)) for p in _record_files(round_number)]
    return max([DECLARED_PROTOCOL, *(v for v in declared if v is not None)])


#: The first round C29 binds. The fork's gate uses the same number
#: (`cyanrip@5c564042:tools/release-gate.py:136`), and for its reason: round 8's laps
#: 3 to 15 of the fork's declared 1 after our lap 2 declared 2, that round is
#: closed, and a rule that reached back would rewrite it. The two gates must agree
#: on where the rule starts or they refuse different files.
C29_FROM_ROUND: Final[int] = 25


def c29_problem(
    path: Path, text: str, record: Iterable[Path] | None = None
) -> str | None:
    """Row C29: why this file declares less than an earlier lap of its round, or None.

    ``record`` is the round's files, where the caller has them: ``_grade_round`` passes
    the ones it is grading. Without it the round's files are read from the record.

    **The FILE is refused, not the round.** That is the reading we proposed in our
    round 32 lap 6: a lap that under-declares is not graded, and the round can still
    close on later laps that declare at least the record's highest version. The
    fork's gate, as of their round 32 lap 5, attaches the refusal to every lap of
    the round instead, which no later lap can lift once the refused lap is
    immutable. The two gates agree on which file is refused; the round-level
    consequence is the open question.

    Earlier means a lower declared lap number. A copy of the same lap filed in two
    places is not "earlier" than itself.
    """
    number = declared_round(text)
    mine = declared_protocol(text)
    if number is None or mine is None or number < C29_FROM_ROUND:
        return None
    lap = _declared_lap(path, wire_fields(text), number)
    highest: tuple[int, str] | None = None
    for other in _record_files(number) if record is None else record:
        other_text = _safe_read(other)
        other_lap = _declared_lap(other, wire_fields(other_text), number)
        version = declared_protocol(other_text)
        if version is None or other_lap >= lap:
            continue
        if highest is None or version > highest[0]:
            highest = (version, other.name)
    if highest is not None and mine < highest[0]:
        return (
            f"declares HANDSHAKE-PROTOCOL: {mine}, lower than {highest[1]}'s "
            f"{highest[0]} (C29: a lap may not under-declare the rules it is read by)"
        )
    return None


def is_v5_file(text: str) -> bool:
    """Whether this file asks to be graded under §5b (it declares 5 or more)."""
    version = declared_protocol(text)
    return version is not None and version >= PEER_VERDICT_SOURCE_FROM_PROTOCOL


def v5_field_problems(text: str) -> list[str]:
    """Row C41: a file declaring 5 must carry both peer-verdict fields.

    Any verdict, not only ``GO``: §5b changes *where* the field is resolved from,
    never *whether* it is required, and a lap that omits it is a lap whose later
    close would rest on nothing written down.
    """
    if not is_v5_file(text):
        return []
    fields = wire_fields(text)
    version = declared_protocol(text)
    problems: list[str] = []
    for key in ("HANDSHAKE-PEER-VERDICT", PEER_VERDICT_SOURCE_FIELD):
        value = fields.get(key)
        if value is None:
            problems.append(
                f"a file declaring HANDSHAKE-PROTOCOL: {version} must declare {key} "
                "(§5b, row C41 — §5b changes where the peer verdict is resolved "
                "from, not whether it is required)"
            )
        elif value == AMBIGUOUS:
            problems.append(f"{key} declared more than once (§2 rule 3)")
    return problems


# --- Protocol v6: what a lap says it holds, and what the round agreed ---------
#
# Three fields both sides have written into every lap for rounds, and which this gate
# never read: `HANDSHAKE-INBOUND-HELD` (row C23, a v3/v4 row, binding since round 9),
# its v6 companion `HANDSHAKE-INBOUND-OBSERVED` (K2), and v6's
# `HANDSHAKE-AGREED-CHANGES` (§5e, rows C44/C45). The first went unenforced for
# eighteen rounds because the coverage check exempted every v3/v4 row as "pending"
# unconditionally (see `tests/test_handshake_conformance.py`); the fields were
# carried by habit, and a habit is what the §5e paragraph says does not survive a
# round boundary.

#: §5a, row C23: every RELEASED peer lap of this round the writer holds.
INBOUND_HELD_FIELD: Final[str] = "HANDSHAKE-INBOUND-HELD"
#: v6 K2: peer laps the writer can see that are NOT released — a commit, and no hash.
INBOUND_OBSERVED_FIELD: Final[str] = "HANDSHAKE-INBOUND-OBSERVED"
#: v6 §5e: the agreed-change ledger.
AGREED_CHANGES_FIELD: Final[str] = "HANDSHAKE-AGREED-CHANGES"

#: Row C23: *"`HANDSHAKE-INBOUND-HELD` absent on a round ≥ 9 file → refuse"*.
INBOUND_HELD_FROM_ROUND: Final[int] = 9

#: The first protocol version whose files owe, on a `GO`, the ledger (C44). Keyed
#: on the file's DECLARED version, the C29 reasoning: a file's version is a request
#: to be read by that version's rules, so a lap declaring 5 is not failed for a v6
#: field.
V6_FIELDS_FROM_PROTOCOL: Final[int] = 6

#: The first protocol version whose files owe `-OBSERVED`: **8, row C47 (v8 §5a,
#: E11)**. Until 2026-10-11 this gate required it from 6 (v6 K2) and the fork's
#: never read it, so a lap declaring 6 or 7 without it would have been refused here
#: and closed there: the divergence our round 30 lap 14 S6 raised. v8 settles it as
#: *"required on every lap of a file declaring 8 or later, and both gates check
#: it"*, so this gate keys on 8 too. Every file on the record declaring 6 or 7
#: carries the field anyway, so nothing filed reads differently.
INBOUND_OBSERVED_FROM_PROTOCOL: Final[int] = 8

#: Sent files that break row C23, pinned by sha256 of their exact bytes. **A ratchet:
#: it may shrink and never grow**, and `tests/test_handshake_conformance.py` asserts
#: each entry still exists and still lacks the field. A sent file is never edited
#: (§4a: `SENT` is irreversible), so a historical miss is recorded, not repaired.
#:
#: ``verified/round-13-lap-03.md`` — our round-13 verification, which declares
#: protocol 4 and omits the field. Found 2026-09-25 by the first run of this check
#: over the record: the only file in rounds 9–27, on either side, without it.
INBOUND_HELD_EXEMPT_SHA256: frozenset[str] = frozenset(
    {"4c5dd6966ddf133ba7809326c80a59c1caf1434ffa4a4559f92814a4f6e8d4cd"}
)


def _declares(fields: dict[str, str], key: str) -> str | None:
    """Why ``key`` is not usably declared, or None if it is.

    Written out by the caller, so the refusal names the field (C44: *"refuse,
    naming the field"*). An empty value is absent: `_WIRE_FIELD` needs a
    non-space character, the same reading as the fork's ``(.+?)``.
    """
    value = fields.get(key)
    if value is None:
        return "absent"
    if value == AMBIGUOUS:
        return "declared more than once (§2 rule 3)"
    return None


#: Rows C25 to C33 bind from round 9, like C23: they arrived with protocol 4.
LAP_RULES_FROM_ROUND: Final[int] = 9

#: Row C25: who a lap is from and who it is to. Four separate fields, because "from
#: Platterpus" does not say which repository, at which commit, or for which version.
ADDRESSING_FIELDS: Final[tuple[str, ...]] = (
    "HANDSHAKE-FROM-REPO",
    "HANDSHAKE-FROM-COMMIT",
    "HANDSHAKE-TO-REPO",
    "HANDSHAKE-TO-VERSION",
)

#: Sent files that break row C25, pinned by the sha256 of their exact bytes, for the
#: reason :data:`INBOUND_HELD_EXEMPT_SHA256` gives: a sent file is never edited, so a
#: miss is recorded and not repaired. **A ratchet: it may shrink and never grow.**
#: Found 2026-12-24, when this gate first read the four fields (TASKS R158): 18 files
#: of rounds 13 to 18, and none on either side since.
ADDRESSING_EXEMPT_SHA256: frozenset[str] = frozenset(
    {
        "75bae407cb28dfeb6997f2c66bdfe1699553d87b7524e8cf9c24b5abf8d01f20",  # outbound/round-13-lap-02.md
        "aaa764a5dc77c1498af85ae74141b59a220efb5b3105ca58b1c3bc858c3e79c9",  # outbound/round-13-lap-05.md
        "25b187c969f449c143c2f867f8f95da82da60d1bf82391d6649eace0786b288b",  # outbound/round-14-lap-02.md
        "5f9bda218273fdda4cb9d6cd4d28ae1f04f5cd86301500ed3738dcffc5ded01e",  # outbound/round-14-lap-06.md
        "8bfef77d61c956dfa30b07f5279082e0d95353cd563609ce93144a662f8eb98b",  # outbound/round-14-lap-08.md
        "96c5546864c6e749d9eafe006405dffece2441be940a6cd7bc8d4a24da063525",  # outbound/round-14-lap-10.md
        "e7343272f72caf81f2a0fc3183eb8f75bd0c58403e9c62ffff609c2d5de393cd",  # outbound/round-14-lap-12.md
        "eecafaf7057e5c5594994207eab95a3e93e947d05767dbfe3905c24549e5e1d7",  # outbound/round-14-lap-13.md
        "de58b0dce37bdd35e8eb254a6300d9ce37fa2e438f9e0915f26b1fb74b345319",  # outbound/round-14-lap-16.md
        "74635eff8f350bb1d43218d6372ea6d513aeaccce6382a6a7b11d842fe67bfe6",  # outbound/round-14-lap-18.md
        "6bb4ae474ccfcfd8d317ef6f91862111989044651d98f5238b7e71e8ac2baf5a",  # outbound/round-16-lap-03.md
        "fe5234a09a36192414d5f2a9aa92b1eff4f83efacd34c7469b276856ba72a513",  # inbound/round-14-lap-03.md
        "1ff464b7d948322b090bff464b8415005df106555ee45c0fdf40a5651da03b4d",  # inbound/round-14-lap-05.md
        "8c3c44c4bbd626bd44ec5f530ec8f040a1345c4822c114902ffaad215ab95103",  # inbound/round-14-lap-07.md
        "68b0f0e16f258af9dfa8fd22e1e74b1e33cedffb3b5ab478b604c3b82d53f3c5",  # inbound/round-14-lap-09.md
        "4c5dd6966ddf133ba7809326c80a59c1caf1434ffa4a4559f92814a4f6e8d4cd",  # verified/round-13-lap-03.md
        "2eaa9b83c6f1c04ab7f82a4af6f819e89ef9ed39c8fec529fe765ed837d59276",  # verified/round-13-lap-07.md
        "4cd96056c2bf426e8a4201d7c6e2aafa6f324329c6894dfb935c0894b4d24ffc",  # verified/round-18-lap-04.md
    }
)

#: Row C26: which repository a lap from each side must be addressed to. Compared
#: without case and without a trailing ``/`` or ``.git``, which name the same place.
_ADDRESSEE: Final[dict[str, str]] = {
    "platterpus": FORK_REPO_URL,
    "cyanrip-fork": OUR_REPO_URL,
}

#: Row C30: the last lap a round may have without a recorded override (§6a-bis R7).
LAP_CEILING: Final[int] = 21

OVERRIDE_FIELD: Final[str] = "HANDSHAKE-OVERRIDE"

#: Row C33: the digest rule, named by its section or by its word. No reason waives it.
_NAMES_THE_DIGEST_RULE: Final[re.Pattern[str]] = re.compile(
    r"§\s*5a(?![-\w])|\bdigest rule\b", re.IGNORECASE
)
_NAMES_THE_LAP_CEILING: Final[re.Pattern[str]] = re.compile(r"\bR7\b")


def _same_repository(a: str, b: str) -> bool:
    def plain(url: str) -> str:
        return url.strip().rstrip("/").removesuffix(".git").casefold()

    return plain(a) == plain(b)


def lap_rule_problems(text: str, round_hint: int | None = None) -> list[str]:
    """Rows C25, C26, C28, C30, C31 and C33, on any verdict.

    **They bound this gate from round 9 and it read none of them until 2026-12-24**
    (TASKS R158). They sat in a list of rows "without a named test", which reads as a
    gap in the tests; running each row's case showed the gate accepting all of them.
    Both sides carried the fields by habit, so no lap was ever graded wrongly.

    On any verdict, like C23 and C41: a lap that does not say who it is for, or an
    override nobody can weigh, is as useless on a HOLD as on a GO.
    """
    num = round_hint if round_hint is not None else declared_round(text)
    if num is None or num < LAP_RULES_FROM_ROUND:
        return []
    fields = wire_fields(text)
    problems: list[str] = []
    exempt = (
        hashlib.sha256(text.encode("utf-8")).hexdigest() in ADDRESSING_EXEMPT_SHA256
    )
    if not exempt:
        for key in ADDRESSING_FIELDS:
            why = _declares(fields, key)
            if why is not None:
                problems.append(f"{key} is {why} on a round {num} file (row C25)")
    addressed_to = fields.get("HANDSHAKE-TO-REPO")
    expected = _ADDRESSEE.get(fields.get("HANDSHAKE-FROM", ""))
    if (
        addressed_to is not None
        and addressed_to != AMBIGUOUS
        and expected is not None
        and not _same_repository(addressed_to.split()[0], expected)
    ):
        problems.append(
            f"HANDSHAKE-TO-REPO is {addressed_to!r}, not {expected} (row C26): it may "
            "be read and stored, and nothing may act on it"
        )
    if (wire_verdict(text) or "") == WITHDRAWN:
        why = _declares(fields, WITHDRAWN_REASON_FIELD)
        if why is not None:
            problems.append(
                f"{WITHDRAWN_REASON_FIELD} is {why} on a WITHDRAWN lap (§4b, row C28)"
            )
    override = fields.get(OVERRIDE_FIELD)
    if override is not None:
        for part in ("", "-BY", "-WHY"):
            why = _declares(fields, f"{OVERRIDE_FIELD}{part}")
            if why is not None:
                problems.append(
                    f"{OVERRIDE_FIELD}{part} is {why} (§6a-ter, row C31): an override "
                    "nobody can weigh is not recorded, so it did not happen"
                )
        if _NAMES_THE_DIGEST_RULE.search(override):
            problems.append(
                f"{OVERRIDE_FIELD} names §5a's digest rule, which is not overridable "
                "(row C33): two sides holding different records agree on nothing"
            )
    lap = _whole_number(fields.get("HANDSHAKE-LAP", ""))
    if (
        lap is not None
        and lap > LAP_CEILING
        and not (override and _NAMES_THE_LAP_CEILING.search(override))
    ):
        problems.append(
            f"lap {lap} is past lap {LAP_CEILING}, the last a round may have without "
            f"an {OVERRIDE_FIELD} naming R7 (§6a-bis R7, row C30)"
        )
    return problems


def recorded_overrides(
    root: Path | None, round_numbers: Iterable[int]
) -> list[tuple[int, str]]:
    """Row C32: every override recorded in these rounds, as ``(round, line)``.

    **Printed wherever the state of a round is printed, not once**: *"an override that
    becomes invisible after the session that made it is indistinguishable from the
    rule never existing"* (§6a-ter). A side repeats its override on each of its laps,
    so one is printed once, against the first released lap that carries it. An
    incomplete one is not honoured (C31), so it is not printed here as if it were.
    """
    base = root if root is not None else HANDSHAKE_DIR
    wanted = set(round_numbers)
    found: list[tuple[int, str]] = []
    seen: set[tuple[int, str]] = set()
    for directory in ("outbound", "inbound", "verified"):
        for path in sorted((base / directory).glob("round-*.md"), key=sort_key):
            num = round_number(path)
            if num is None or num not in wanted:
                continue
            text = _safe_read(path)
            fields = wire_fields(text)
            rule = fields.get(OVERRIDE_FIELD)
            if rule is None or not is_released_for_reading(text, round_hint=num):
                continue
            if any("(§6a-ter" in p for p in lap_rule_problems(text, num)):
                continue
            if (num, rule) in seen:
                continue
            seen.add((num, rule))
            by, why = (fields[f"{OVERRIDE_FIELD}{part}"] for part in ("-BY", "-WHY"))
            where = f"round {num} ({directory}/{path.name})"
            found.append((num, f"  OVERRIDE {where}: {rule} | by {by} | why {why}"))
    return found


def override_report(status_lines: Sequence[str], root: Path | None) -> list[str]:
    """Row C32 for ``--status``: open rounds' overrides in full, the others counted.

    Counted and named by round rather than printed, the way the close-by report treats
    a finished round: thirty lines about rounds that are over would bury the one that
    says which rule is set aside today.
    """
    states = {
        int(m.group(1)): ln.rsplit("-> ", 1)[-1]
        for ln in status_lines
        if (m := _ROUND_LINE.match(ln))
    }
    found = recorded_overrides(root, states)
    lines = [line for num, line in found if states[num] == "OPEN"]
    finished = [num for num, _ in found if states[num] != "OPEN"]
    if finished:
        rounds = ", ".join(str(num) for num in sorted(set(finished)))
        lines.append(
            f"  overrides: {len(finished)} more, recorded in finished round(s) "
            f"{rounds}; each is in the lap that made it"
        )
    return lines


#: The first round whose close is graded on its digests. **20, though the row binds from
#: 9**, because this gate first read a digest on 2026-12-24 and two rounds closed
#: before that on digests that do not reproduce: 14, whose last two laps declare the
#: digest of a record that then grew, and 19, whose closing lap did not count one that
#: crossed it. Both closes were agreed by both sides and approved builds that shipped,
#: so the rule does not reach back to reopen them. ``tests/test_round_digest.py`` names
#: each mismatch and its reason, and every closing lap since round 20 reproduces.
DIGEST_GATED_FROM_ROUND: Final[int] = 20


def digest_blocker(path: Path, files: Iterable[Path]) -> str | None:
    """Rows C21 and C22: this closing lap's record is not ours, naming both digests.

    A lap's digest covers the laps it does not include itself in, so two laps never
    declare the same value, and comparing the two declarations proves nothing. What
    §5a means is that each reproduces from the record: a lap whose declared digest
    cannot be recomputed from the laps we hold was written over a different record.
    ``scripts/round_digest.py`` owns the method, here as everywhere.
    """
    for result in _round_digest().check_laps(list(files)):
        if result.declaration.path == path and result.failed:
            return (
                f"RECONCILE: {result.render()} (§5a, rows C21 and C22). The two sides "
                "hold different records, and no override closes that"
            )
    return None


def inbound_field_problems(text: str, round_hint: int | None = None) -> list[str]:
    """Rows C23 and K2, on any verdict: what a lap must say it holds.

    Any verdict, like C41: a lap that does not say what it holds cannot be
    reconciled later, whatever it decided, and an opener's honest answer is
    ``none``, which is a value.
    """
    fields = wire_fields(text)
    problems: list[str] = []
    num = round_hint if round_hint is not None else declared_round(text)
    exempt = (
        hashlib.sha256(text.encode("utf-8")).hexdigest() in INBOUND_HELD_EXEMPT_SHA256
    )
    if num is not None and num >= INBOUND_HELD_FROM_ROUND and not exempt:
        why = _declares(fields, INBOUND_HELD_FIELD)
        if why is not None:
            problems.append(
                f"{INBOUND_HELD_FIELD} is {why} on a round {num} file (row C23) — "
                "`none` is a legal value and is written out; silence about what you "
                "hold is the failure this field exists for"
            )
    version = declared_protocol(text)
    if version is not None and version >= INBOUND_OBSERVED_FROM_PROTOCOL:
        why = _declares(fields, INBOUND_OBSERVED_FIELD)
        if why is not None:
            problems.append(
                f"{INBOUND_OBSERVED_FIELD} is {why} on a file declaring "
                f"HANDSHAKE-PROTOCOL: {version} (v8 §5a, row C47) — a peer lap you "
                "can see but that is not released goes here, with the commit and no "
                "hash, and `none` is written out"
            )
    return problems


def agreed_changes_blockers(text: str) -> list[str]:
    """Row C44: a GO file declaring 6 or later must carry the §5e ledger.

    **Presence only, never content — row C45.** `none` closes, and so does a ledger
    full of ``not landed`` entries: *"the ledger records delivery and does not gate
    the close"*. A check that read the entries would turn a record of what is still
    owed into a reason a correct round cannot close, which is the opposite of what
    §5e was written for — K1–K3 went unbuilt because nothing carried them forward,
    not because anything refused a close over them.
    """
    version = declared_protocol(text)
    if version is None or version < V6_FIELDS_FROM_PROTOCOL:
        return []
    fields = wire_fields(text)
    if (fields.get("HANDSHAKE-VERDICT") or "").split()[:1] != [AFFIRMATIVE]:
        return []
    why = _declares(fields, AGREED_CHANGES_FIELD)
    if why is None:
        return []
    return [
        f"a GO file declaring HANDSHAKE-PROTOCOL: {version} must declare "
        f"{AGREED_CHANGES_FIELD}, and it is {why} (§5e, row C44) — `none` is "
        "legal and is written out"
    ]


# --- Protocol v7: where the round is going ------------------------------------
#
# v7 §3 (D7, agreed in round 30): every lap of a file declaring 7 says, in its
# header, which lap comes next and whose it is, so a reader learns where the round
# is going without reading the body. Row C46 is the only gate row v7 adds; §6c's
# status block and §6d's short reading lap are checked by each side's own suite,
# not by the gate (v7 §15, "What v7 does not do").

#: The header field v7 §3 adds.
NEXT_LAP_FIELD: Final[str] = "HANDSHAKE-NEXT-LAP"

#: The first protocol version whose files owe :data:`NEXT_LAP_FIELD`. Keyed on the
#: file's DECLARED version, as the v5 and v6 fields are (the C29 reasoning): a file
#: declaring 6 asked to be read by v6's rules, which do not have the field.
V7_FIELDS_FROM_PROTOCOL: Final[int] = 7

#: What the value must open with: ``<n> (ours):``, ``<n> (yours):`` or ``none``.
#: The rest is prose for the reader and is not graded. ``none`` must be a whole
#: word, so ``nonesuch`` and ``none-of-the-above`` are refused. The same pattern
#: as the fork's ``NEXT_LAP_VALUE_RE``
#: (``cyanrip@872b4156:tools/release-gate.py:173``) except that the lap number is
#: bounded to four digits (the regex-timing sweep measured the unbounded ``\d+``
#: growing quadratically under ``.search``; R7 caps a round at lap 21), and the same cases are pinned
#: in ``tests/test_handshake_conformance.py``. Two implementations agreeing is not
#: either one being correct, so the test reads its cases from the spec's wording,
#: not from their file.
_NEXT_LAP_VALUE: Final[re.Pattern[str]] = re.compile(
    r"(?:\d{1,4} \((?:ours|yours)\):|none(?![\w-]))"
)


def next_lap_problems(text: str) -> list[str]:
    """Row C46: a file declaring 7 or later must say where the round goes next.

    Any verdict, like C41 and C23: §3 puts the field on *every* lap of a file
    declaring 7, and the lap a v7 gate closes on by §5b step 3 is the peer's, so
    this is called on both sides' files.

    **Counted, not looked up, for the duplicate case.** :func:`wire_fields` reads
    a field declared twice with the *same* value as one declaration, which is
    looser than §2 rule 3 (*"A field appearing twice is ambiguous … refuse"*).
    For this field we count the declarations instead, so two identical lines are
    refused here as they are by the fork's gate, rather than carrying our looser
    reading into a row that has only just been written.
    """
    version = declared_protocol(text)
    if version is None or version < V7_FIELDS_FROM_PROTOCOL:
        return []
    values = [
        match.group("value")
        for match in _WIRE_FIELD.finditer(_strip_fences(text))
        if match.group("key") == NEXT_LAP_FIELD
    ]
    if not values:
        return [
            f"{NEXT_LAP_FIELD} is absent on a file declaring HANDSHAKE-PROTOCOL: "
            f"{version} (v7 §3, row C46) — every lap of a v7 file says which lap "
            "comes next and whose, as `<n> (ours): …`, `<n> (yours): …` or "
            "`none — <why>`"
        ]
    if len(values) > 1:
        return [f"{NEXT_LAP_FIELD} declared more than once (§2 rule 3, row C46)"]
    if not _NEXT_LAP_VALUE.match(values[0]):
        return [
            f"{NEXT_LAP_FIELD}: {values[0][:40]!r} opens with neither `<n> (ours):`, "
            "`<n> (yours):` nor `none` (v7 §3, row C46) — `(ours)` and `(yours)` "
            "are from the writer's side"
        ]
    return []


#: `round-\d+-` reads the same text `round-0*\d+-` did (any run of digits) without
#: splitting a run of zeros every way first, which was quadratic (2026-10-06).
_SOURCE_NAMED_LAP: Final[re.Pattern[str]] = re.compile(r"round-\d+-lap-0*(\d+)")
_SOURCE_BARE_LAP: Final[re.Pattern[str]] = re.compile(r"\blap[\s-]*0*(\d+)", re.I)


@dataclass(frozen=True)
class SourceRef:
    """What a ``HANDSHAKE-PEER-VERDICT-SOURCE`` value names.

    ``none_declared`` — the writer says no peer lap existed to transcribe (the
    opener's honest value). ``lap`` — the peer lap it names, read as a committed
    filename (``round-24-lap-03.md``) first and ``lap N`` second; the first match
    wins, so the convention is that the value names its source before any prose.
    Neither — the value names nothing a gate can place, and a close cannot rest on it.
    """

    lap: int | None
    none_declared: bool
    raw: str


def parse_source(value: str) -> SourceRef:
    """Read a ``HANDSHAKE-PEER-VERDICT-SOURCE`` value. Never raises."""
    head = value.strip().lstrip("*`_ ").split()[:1]
    if head and head[0].strip("*`_:.,;—-").lower() == "none":
        return SourceRef(lap=None, none_declared=True, raw=value)
    for pattern in (_SOURCE_NAMED_LAP, _SOURCE_BARE_LAP):
        match = pattern.search(value)
        if match:
            return SourceRef(lap=int(match.group(1)), none_declared=False, raw=value)
    return SourceRef(lap=None, none_declared=False, raw=value)


@dataclass(frozen=True)
class PeerVerdictResolution:
    """The outcome of resolving one closing file's peer verdict under §5b.

    ``verdict`` is the resolved token, or None when §5b could not resolve one.
    ``notes`` are status lines naming the file it came from (row C42) and any
    transcription it superseded (row C40). ``blockers`` say why it does not close.
    """

    verdict: str | None
    source: Path | None
    notes: tuple[str, ...]
    blockers: tuple[str, ...]
    #: True when step 3 / row C40 decided it: the closing file transcribed ``none``
    #: or an older lap, and this gate resolved a NEWER peer lap the file does not
    #: list. Under the reading of "enumerated" this gate uses, that is a close; under
    #: the literal reading (the fork's gate until v6) it is not yet one. Carried as a
    #: field so `round_status` can say which close it is — see
    #: :data:`CLOSED_ONE_LAP_EARLY_NOTE`.
    superseded: bool = False


#: The protocol from which §5b step 5 applies (v12, rows C50 and C51): a gate
#: implementing 12 checks the peer's transcription of its own verdict too. Applied
#: to a closing file that declares 12 or more, so a record written under 11 is read
#: under the rules its laps declared (§8: *"A gate implementing 11 must not be failed
#: for missing them"*).
STEP_FIVE_FROM_PROTOCOL: Final[int] = 12

#: The protocol from which a closing lap that names no lap it answers closes nothing
#: (v15, row C54), read from that lap's own declared version for the same reason.
SOURCE_PLACED_FROM_PROTOCOL: Final[int] = 15


def _unplaced_source(lap: Path, held: Container[int]) -> str | None:
    """Row C54: why ``lap`` closes nothing, or None where the row does not refuse it.

    ``held`` is every lap of the other side this gate can place for the round. A
    closing lap that answers none of them cannot be audited, whether its source is
    missing, says ``none``, is prose, or names a lap that is not in the record.
    """
    text = _safe_read(lap)
    if (declared_protocol(text) or 0) < SOURCE_PLACED_FROM_PROTOCOL:
        return None
    if wire_verdict(text) != AFFIRMATIVE:
        return None  # not a closing lap, and it holds the round open by its verdict
    value = wire_fields(text).get(PEER_VERDICT_SOURCE_FIELD)
    if value is not None and value != AMBIGUOUS:
        named = parse_source(value).lap
        if named is not None and named in held:
            return None
    shown = "is absent" if value is None else f"says {value[:80]!r}"
    return (
        f"{lap.parent.name}/{lap.name} closes nothing: its "
        f"{PEER_VERDICT_SOURCE_FIELD} {shown}, which names no lap of the other "
        "side's that this gate can place (§5b step 5, row C54)"
    )


def _step_five(
    candidate: Path,
    own_files: Sequence[Path],
    *,
    own_from: str,
    round_num: int,
) -> tuple[str | None, str | None]:
    """§5b step 5 (v12): the candidate's transcription of the closing side's verdict.

    Returns ``(blocker, note)``. The blocker is set on a mismatch (row C50), naming
    both values and both files; the note when the candidate's source names no lap
    of the closing side this gate can place, which leaves the step unchecked and
    is said so (row C51), or refused where the candidate declares v15 (row C54).
    Both ``None`` when the transcription agrees. The lap is
    identified as step 2 identifies one: an enumerated lap of the closing side,
    for this round, whose ``HANDSHAKE-LAP`` is the lap the source names.
    """
    cand_text = _safe_read(candidate)
    cand_fields = wire_fields(cand_text)
    cand_where = f"{candidate.parent.name}/{candidate.name}"
    unchecked = (
        f"{SOURCE_LINE_PREFIX}{cand_where}'s transcription of {own_from}'s verdict "
        "was not checked: its "
        f"{PEER_VERDICT_SOURCE_FIELD} names no lap of {own_from}'s this gate can "
        "place (§5b step 5, row C51)"
    )
    ours: dict[int, Path] = {}
    for path in own_files:
        text = _safe_read(path)
        if not counts_as_one_lap(text):
            continue
        if wire_fields(text).get("HANDSHAKE-FROM") != own_from:
            continue
        if declared_round(text) == round_num:
            ours[_lap_of(path)] = path
    unplaced = _unplaced_source(candidate, ours)
    if unplaced is not None:
        return unplaced, None
    source_value = cand_fields.get(PEER_VERDICT_SOURCE_FIELD)
    if source_value is None or source_value == AMBIGUOUS:
        return None, unchecked
    lap = parse_source(source_value).lap
    named = None if lap is None else ours.get(lap)
    if named is None:
        return None, unchecked
    raw = cand_fields.get("HANDSHAKE-PEER-VERDICT") or ""
    transcribed = raw.split()[0] if raw and raw != AMBIGUOUS and raw.split() else raw
    own_verdict = wire_verdict(_safe_read(named))
    if transcribed != own_verdict:
        named_where = f"{named.parent.name}/{named.name}"
        return (
            f"the peer's transcription of {own_from}'s verdict disagrees with its "
            f"source: {cand_where} declares HANDSHAKE-PEER-VERDICT: "
            f"{transcribed or '(none)'} while {named_where} declares "
            f"HANDSHAKE-VERDICT: {own_verdict} (§5b step 5, row C50)"
        ), None
    return None, None


def resolve_peer_verdict(
    closing: Path,
    peer_files: Sequence[Path],
    *,
    peer_from: str,
    round_num: int,
    own_files: Sequence[Path] = (),
    own_from: str = "",
) -> PeerVerdictResolution:
    """§5b's five steps, for one closing file against the peer's files for its round.

    ``own_files`` and ``own_from`` are the closing file's own side, which step 5
    (v12) reads: the candidate's transcription of that side's verdict is checked
    against the lap it names. Step 5 applies only to a closing file that declares
    :data:`STEP_FIVE_FROM_PROTOCOL` or more.

    **"Enumerated" means enumerated by THIS gate when it decides**, and that reading is
    derived from the spec rather than chosen. Step 3 / row C40 allows a close on a peer
    lap *newer than the one the source field names*. The source is, by construction,
    the newest peer lap the writer held when writing — so a lap newer than it cannot
    appear in the writer's own ``HANDSHAKE-INBOUND-HELD``, which was written at the
    same moment. Read as "listed in the closing lap's INBOUND-HELD", C40 is
    unreachable and §5b saves nothing, which contradicts §13's statement of its
    purpose. So the enumeration is this gate's: the peer's files for the round that
    §5a's lap test counts (:func:`counts_as_one_lap`), that declare the peer as
    ``HANDSHAKE-FROM`` and this round as ``HANDSHAKE-ROUND``. Row C37's point
    survives intact — a file that is not a lap, or not the peer's, is never read for
    a verdict. Raised with the fork as a round-24 question so both gates are
    confirmed to read it the same way.

    **The candidate is the newest enumerated lap, and §5c is checked on IT** — never
    by falling back to an older released lap. A held draft that is newer than every
    released lap may say ``HOLD``; resolving from the older one would close on a
    verdict the peer has already moved past. Fail closed and name the held lap.
    """
    text = _safe_read(closing)
    fields = wire_fields(text)
    declared_raw = fields.get("HANDSHAKE-PEER-VERDICT") or ""
    declared = (
        declared_raw.split()[0]
        if declared_raw and declared_raw != AMBIGUOUS and declared_raw.split()
        else declared_raw
    )
    where = f"{closing.parent.name}/{closing.name}"

    def refuse(reason: str) -> PeerVerdictResolution:
        return PeerVerdictResolution(
            verdict=None, source=None, notes=(), blockers=(reason,)
        )

    enumerated: list[Path] = []
    for path in peer_files:
        peer_text = _safe_read(path)
        peer_fields = wire_fields(peer_text)
        if not counts_as_one_lap(peer_text):
            continue
        if peer_fields.get("HANDSHAKE-FROM") != peer_from:
            continue
        if declared_round(peer_text) != round_num:
            continue
        if _lap_of(path) == AMBIGUOUS_LAP:
            continue
        enumerated.append(path)
    if not enumerated:
        if peer_files:
            return refuse(
                f"peer verdict for {where} cannot be resolved: this gate holds "
                f"{len(peer_files)} file(s) of {peer_from}'s for round {round_num} "
                "and none is an enumerated lap (§5b step 4, row C37)"
            )
        return refuse(
            f"peer verdict for {where} cannot be resolved: this gate holds no lap of "
            f"{peer_from}'s for round {round_num} (§5b step 4)"
        )
    candidate = max(enumerated, key=_lap_of)
    cand_where = f"{candidate.parent.name}/{candidate.name}"
    cand_text = _safe_read(candidate)
    if ready_to_read(cand_text) is not True:
        read = wire_fields(cand_text).get("HANDSHAKE-READY-TO-READ")
        shown = "absent" if read is None else repr(read)
        return refuse(
            f"peer verdict for {where} cannot be resolved: the newest enumerated "
            f"peer lap {cand_where} is not released for reading "
            f"(HANDSHAKE-READY-TO-READ {shown}; §5c, row C38)"
        )
    cand_verdict = wire_verdict(cand_text)
    cand_lap = _lap_of(candidate)
    unplaced = _unplaced_source(closing, {_lap_of(path) for path in enumerated})
    if unplaced is not None:
        return refuse(unplaced)
    source_value = fields.get(PEER_VERDICT_SOURCE_FIELD)
    if source_value is None or source_value == AMBIGUOUS:
        return refuse(
            f"{where} declares no usable {PEER_VERDICT_SOURCE_FIELD} (§5b, row C41)"
        )
    source = parse_source(source_value)
    notes: list[str] = []
    superseded = False
    if source.none_declared or (source.lap is not None and cand_lap > source.lap):
        # Step 3 / row C40: the peer spoke after the transcription was written. Their
        # own declaration is authoritative — and BOTH are printed, because a close
        # resting on a value no file on the closing side states is exactly what §5
        # exists to prevent unless it is visible.
        resolved = cand_verdict
        superseded = True
        named = "none" if source.none_declared else f"lap {source.lap}"
        notes.append(
            f"{SOURCE_LINE_PREFIX}{where} transcribed HANDSHAKE-PEER-VERDICT: "
            f"{declared or '(none)'} from {named}, superseded by the newer {cand_where} "
            f"declaring {cand_verdict} (row C40)"
        )
    elif source.lap is None:
        return refuse(
            f"{where}'s {PEER_VERDICT_SOURCE_FIELD} names no lap this gate can place "
            f"({source.raw[:80]!r}) — a close resting on an unplaceable source "
            "cannot be audited (§5b)"
        )
    elif cand_lap == source.lap:
        # Step 2 / row C39: the transcription and its source must agree. Either value
        # alone is citable; two that disagree let each side cite one.
        if declared != cand_verdict:
            return refuse(
                f"the transcription disagrees with its source: {where} declares "
                f"HANDSHAKE-PEER-VERDICT: {declared or '(none)'} while {cand_where} "
                f"declares HANDSHAKE-VERDICT: {cand_verdict} (§5b step 2, row C39)"
            )
        resolved = cand_verdict
    else:
        return refuse(
            f"{where}'s {PEER_VERDICT_SOURCE_FIELD} names lap {source.lap}, but the "
            f"newest enumerated peer lap this gate holds is {cand_where} (lap "
            f"{cand_lap}) — the transcription's source is not in this record "
            "(§5b step 1)"
        )
    # Step 5 (v12): step 2 from the other side. Without it, the peer's gate refuses
    # this record under its step 2 while this gate closes it under step 3.
    step_five_blocker: str | None = None
    if own_from and (declared_protocol(text) or 0) >= STEP_FIVE_FROM_PROTOCOL:
        step_five_blocker, step_five_note = _step_five(
            candidate, own_files, own_from=own_from, round_num=round_num
        )
        if step_five_note is not None:
            notes.append(step_five_note)
    notes.append(
        f"{SOURCE_LINE_PREFIX}peer verdict for {where} resolved from {cand_where} "
        f"({resolved}) (row C42)"
    )
    blockers: tuple[str, ...] = ()
    if step_five_blocker is not None:
        blockers = (step_five_blocker,)
    if resolved != AFFIRMATIVE:
        blockers = (
            *blockers,
            f"peer verdict resolved from {cand_where} is {resolved}, not GO (§5)",
        )
    return PeerVerdictResolution(
        verdict=resolved,
        source=candidate,
        notes=tuple(notes),
        blockers=blockers,
        superseded=superseded,
    )


def check_wire_header(path: Path, *, expect_from: str | None = None) -> list[str]:
    """Validate a handshake file's header against §2/§3. Returns problems.

    Reports rather than raises: a validator that crashes is one people stop
    running.
    """
    problems: list[str] = []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return [f"{path.name}: unreadable ({exc})"]

    # A version we do not implement is refused first and alone: reporting field
    # problems against rules we may be applying wrongly would be noise.
    refusal = protocol_refusal(text)
    if refusal:
        return [f"{path.name}: {refusal}"]
    under_declared = c29_problem(path, text)
    if under_declared:
        problems.append(f"{path.name}: {under_declared}")

    fields = wire_fields(text)
    for key in REQUIRED_WIRE_FIELDS:
        value = fields.get(key)
        if value is None:
            problems.append(f"{path.name}: missing required field {key} (§3)")
        elif value == AMBIGUOUS:
            problems.append(f"{path.name}: {key} declared more than once (§2 rule 3)")

    verdict = fields.get("HANDSHAKE-VERDICT")
    if verdict is not None and verdict != AMBIGUOUS:
        token = verdict.split()[0] if verdict.split() else ""
        if token not in VERDICT_VOCABULARY:
            problems.append(
                f"{path.name}: verdict {token!r} is outside the vocabulary "
                f"{sorted(VERDICT_VOCABULARY)} (§4) — an unrecognised value is "
                "not agreement"
            )

    # The declared round must match the filename's: a bookkeeping error, not a
    # reinterpretation (§3). The one check a filename convention cannot self-make.
    declared = fields.get("HANDSHAKE-ROUND", "")
    named = round_number(path)
    if declared and declared != AMBIGUOUS and named is not None:
        try:
            if int(declared) != named:
                problems.append(
                    f"{path.name}: declares HANDSHAKE-ROUND: {declared} but its "
                    f"name says round {named} (§3)"
                )
        except ValueError:
            problems.append(
                f"{path.name}: HANDSHAKE-ROUND: {declared!r} is not an integer"
            )

    # Row C41, on any verdict: a file declaring 5 carries both peer-verdict fields.
    problems.extend(f"{path.name}: {p}" for p in v5_field_problems(text))
    # Rows C23 and v6 K2, on any verdict: what the lap says it holds. The round comes
    # from the filename, the same hint the close check uses for the grandfather.
    problems.extend(
        f"{path.name}: {p}" for p in inbound_field_problems(text, round_number(path))
    )
    # Rows C25 to C33, on any verdict: who it is for, and any override it records.
    problems.extend(
        f"{path.name}: {p}" for p in lap_rule_problems(text, round_number(path))
    )
    # Row C46, on any verdict: a file declaring 7 says where the round goes next.
    problems.extend(f"{path.name}: {p}" for p in next_lap_problems(text))

    if expect_from and fields.get("HANDSHAKE-FROM") not in (None, expect_from):
        problems.append(
            f"{path.name}: HANDSHAKE-FROM is {fields['HANDSHAKE-FROM']!r}, expected "
            f"{expect_from!r} for a file in this directory"
        )

    # A `GO` that cannot close is worth saying at check time, not only at gate
    # time: the author of a closing file should learn what is missing while they
    # are still writing it.
    if verdict is not None and verdict != AMBIGUOUS:
        if verdict.split()[:1] == [AFFIRMATIVE]:
            problems.extend(
                f"{path.name}: declares GO but {b}"
                for b in close_blockers(text)
                if not _is_peer_verdict_blocker(b)
            )
    return problems


#: The one close-blocker that is NOT the author's to fix, and folding it into
#: `check_wire_header`'s problems made a first GO unexpressible.
#:
#: **THE GO-FIRST DEADLOCK, and it was ours.** Lap 23 was written with
#: ``HANDSHAKE-VERDICT: GO`` and `test_our_own_committed_files_satisfy_the_format_we_publish`
#: refused it: *"declares GO but peer verdict is 'HOLD', not GO (§5)"*. We reported that as a
#: hole in the shared spec. The fork tested **their** loader against the same case in their
#: lap 24 §B1 — accepted as well-formed, correctly refused as a close — and they were right:
#: our *gate* was never wrong (`round_status` requires both verdicts and `--release-gate`
#: exits 1), only this checker was, because it conflated **well-formed** with **closable**.
#:
#: Both sides need a closable GO; a GO is closable only once the peer has GO'd; so under the
#: strict reading neither side can go first and **a round that reaches agreement has no way to
#: record it.** Round 6 closed before the wire header existed, so round 7 was the first to
#: reach a close attempt under v2 and the first to hit this.
#:
#: The fix is narrow on purpose. **Every other blocker stays a problem**, because every other
#: blocker is the author's own gap — a missing identity field, no ``HANDSHAKE-TESTED``. The
#: peer's verdict is the one thing the author cannot fix by editing their own file, so
#: reporting it as a defect in that file is a category error. §5's intent survives intact:
#: `close_blockers` still names it, `--status` still shows it, and the round still does not
#: close.
#:
#: Agreed for the round-8 spec bump in preference to a new ``READY`` token (their §B2): a new
#: verdict word would meet gates that have not shipped the new spec, which correctly treat an
#: unrecognised verdict as *not agreement* — so a ``READY`` file would silently fail to close
#: against an older peer. This wording changes only whether a **checker** errors, and leaves
#: both gates' closing behaviour byte-identical.
_PEER_VERDICT_BLOCKER: Final[str] = "peer verdict is "


def _is_peer_verdict_blocker(blocker: str) -> bool:
    """Whether this close-blocker is the peer's verdict rather than the author's gap."""
    return blocker.startswith(_PEER_VERDICT_BLOCKER)


def verification_verdict(text: str) -> str | None:
    """The verdict our verification file declares: ``"GO"``, ``"HOLD"``, or None.

    None means *no verdict was stated*, which callers must treat as **not
    closed** — a verification that does not say whether the pin may move has not
    answered the question the protocol asks.

    Conflicting markers also return ``"HOLD"``. A file that says both is a file
    whose author changed their mind mid-draft, and the safe reading of "GO and
    HOLD" is HOLD: a release wrongly blocked is a delay, a release wrongly
    allowed is a shipped unverified pin.
    """
    found = {m.group("verdict") for m in _VERDICT_LINE.finditer(text)}
    if not found:
        return None
    return "GO" if found == {"GO"} else "HOLD"


#: The lap of a file that declares none. **1, not 0** — the fork's rule, adopted in
#: lap 19 after their lap 18 revealed we had picked different numbers for the same
#: convention.
#:
#: Theirs is the more correct one and the reason is semantic rather than aesthetic: a
#: round's pre-lap-header file **is** that round's first lap. Round 7's `round-7.md` is
#: lap 1; calling it lap 0 invents a lap that never existed. Both choices order our
#: tree identically today, which is exactly why it needed catching by comparison rather
#: than by a failing test.
DEFAULT_LAP: int = 1

#: The lap of a file whose ``HANDSHAKE-LAP`` is declared more than once with different
#: values. **It sorts LAST, on purpose** — also the fork's rule, and it closes a real
#: hole on our side rather than merely aligning us.
#:
#: We used to fall back to the *filename* for an ambiguous declaration. So a file named
#: `lap-09` declaring both 9 and 20 sorted at 9, a later valid file was read as the
#: newest, and **the ambiguity was never examined by the gate at all** — the protocol's
#: own "present-but-ambiguous is worse than absent" principle broken in the direction
#: that hides it. Sorting it last makes it the file the verdict is read from, at which
#: point ``check_wire_header`` refuses it by name.
#:
#: A sentinel rather than ``None`` because the sort key is typed ``int``; the value only
#: has to exceed any real lap, and a lap count that reaches nine figures is a different
#: problem.
AMBIGUOUS_LAP: int = 1_000_000_000


def _lap_of(path: Path) -> int:
    """The lap a file belongs to, for ordering. **From the header, never the name.**

    Three answers, and each is a rule in the shared spec rather than a local choice:
    the declared integer; :data:`DEFAULT_LAP` when nothing is declared (§3 — *"absent
    means lap 1"*); :data:`AMBIGUOUS_LAP` when two different laps are declared, so the
    ambiguity sorts to where it must be examined.

    **There used to be a filename fallback between the second and third, and removing
    it is the round-7-lap-21 fix.** Reading the name when the header is silent is the
    thing §3 forbids in the same sentence that sets the default — *"by declared number,
    never by filename or mtime"* — and it made the two implementations of one agreed
    convention differ invisibly for the whole life of the convention: on today's trees
    the name and the default agree everywhere (our only no-lap files are named
    ``round-07-lap-01`` and the grandfathered ``round-N``, which has no lap to read), so
    no test on either side could see it.

    **What the fallback was accidentally protecting, and what protects it now.** A file
    that carries a v2 wire header but omits its required ``HANDSHAKE-LAP`` sorts at lap
    1 under the rule, i.e. *oldest* — so a later ``GO`` could be read as a round's
    newest word while this file's ``HOLD`` sorted underneath it. That is fail-open, and
    the name fallback happened to cover it. The fix is not the fallback (which would
    re-break §3) but §2 rule 4: **an absent required field fails closed.** A header-
    bearing file with no lap is refused outright by :func:`ordering_blockers`, so it
    never reaches the question of where it sorts.
    """
    try:
        declared = wire_fields(path.read_text(encoding="utf-8", errors="replace")).get(
            "HANDSHAKE-LAP", ""
        )
    except OSError:
        declared = ""
    if declared == AMBIGUOUS:
        return AMBIGUOUS_LAP
    if declared and declared.strip().isdigit():
        return int(declared.strip())
    return DEFAULT_LAP


def _round_of(path: Path) -> int:
    """The round a file belongs to, for ordering. **Header first, name second.**

    The mirror of :func:`_lap_of`, and it exists because ours did not have one: the
    round half of the sort key read :func:`round_number`, which is name-only, while the
    lap half already read the header. One key, two different notions of where the fact
    lives — the second divergence lap 21's diff found, and the spec had already ruled on
    it (§3: *"never by filename or mtime"*).

    **The name fallback here is required, not a lapse**, and this is the qualification
    the rule as worded needs: the v2 wire header begins at round 7 lap 2, so 27 of the
    41 committed correspondence files declare no ``HANDSHAKE-ROUND`` at all. For those
    the name is the only fact in existence. "Never the filename" has to mean *never in
    preference to the header* — a spec that meant it literally would be unimplementable
    against its own record.

    :func:`round_number` stays name-only on purpose: §3 requires the two to agree, and
    a check needs each separately in order to say so.
    """
    try:
        declared = declared_round(path.read_text(encoding="utf-8", errors="replace"))
    except OSError:
        declared = None
    if declared is not None:
        return declared
    return round_number(path) or 0


#: The files our half of the seam is actually made of — the argv we send and the
#: text we parse back. `HANDSHAKE-SOURCE-ANCHOR` is a hash over exactly these, so
#: a `file:line` citation in a lap stays checkable against a named tree.
#:
#: **Mirrors the fork's definition rather than inventing one.** Theirs covers
#: `src/*.c` and `src/*.h` — *their* source. Ours covers ours.
SOURCE_ANCHOR_FILES: tuple[str, ...] = (
    "src/platterpus/adapters/cyanrip_backend.py",
    "src/platterpus/cyanrip_cli.py",
    "src/platterpus/cue_validate.py",
    "src/platterpus/parsers/cyanrip_info.py",
    "src/platterpus/parsers/cyanrip_log.py",
    "src/platterpus/parsers/rip_log.py",
    "src/platterpus/ripper_messages.py",
)


def source_anchor(root: Path | None = None) -> str:
    """The 16-hex `HANDSHAKE-SOURCE-ANCHOR` for our seam source.

    **This exists because the field was hand-typed and was wrong.** Round 7's
    laps carried `sha256/16 = 7dc313815850eb60`, which is character-for-character
    the first 16 hex of the `seam-commands` hash declared two lines below it in
    the same header. The anchor was a copy of a *shared file's* hash — a file
    neither project owns — so it pinned nothing about our source, in every lap
    that declared it. The fork found it; we confirmed it by recomputing.

    The lesson is the mechanism, not the typo: **a field whose value is typed by
    hand beside a similar-looking value will eventually be the other one.** It is
    computed now, and `tests/test_handshake_source_anchor.py` refuses a lap whose
    declared anchor is any shared file's prefix.

    Hashes `path\0content\0` per file in sorted order, so a rename is a change
    and two files cannot swap contents unnoticed. A missing file hashes as absent
    rather than raising — this is called while rendering a document, and a
    traceback there is worse than a value that visibly differs.
    """
    base = root or _REPO_ROOT
    digest = hashlib.sha256()
    for rel in sorted(SOURCE_ANCHOR_FILES):
        digest.update(rel.encode("utf-8"))
        digest.update(b"\0")
        path = base / rel
        try:
            digest.update(path.read_bytes())
        except OSError:
            digest.update(b"<absent>")
        digest.update(b"\0")
    return digest.hexdigest()[:16]


def sort_key(path: Path) -> tuple[int, int, str]:
    """**The** ordering for handshake files: ``(round, lap, stem)``.

    Public and single because "which file is newer" was answered by a plain stem sort
    in **three** independent places, and all three were wrong the moment the naming
    migration mixed `round-7.md` with `round-07-lap-16.md` — lexically
    ``"round-07-lap-16" < "round-7"``. One of the three decides `--status`, and it
    reported an OPEN round as closed.

    Three copies of an ordering is three chances to get it wrong; a sort key is exactly
    the kind of thing that looks too small to share until it decides a release gate.
    Callers pass this to ``sorted(key=...)`` and no longer spell it themselves.

    ``stem`` is a third component the fork's three ordering rules do not mention. It is
    only a tiebreak for two files at the same ``(round, lap)`` — a state the naming
    convention forbids and ``--check`` refuses — kept so the sort is *total*, because a
    non-total key makes "the newest file" depend on directory iteration order, which is
    the class of thing that decides a release gate differently on two machines. Named
    here so it is agreed rather than merely present on one side.

    Never raises: an unreadable or oddly-named file sorts first rather than exploding
    the caller.
    """
    return (_round_of(path), _lap_of(path), path.stem)


#: Filename marker for a lap file the SENDER later revised and re-sent. Protocol §2
#: says *"Each lap is a new file. Never edit a file already sent."* — but it happened
#: (cyanrip fork, round 7 lap 25, 2026-08-05: a second, larger lap-25 with substantive
#: corrections). Deleting the first would destroy the record of what was actually sent
#: and quoted; keeping it unmarked creates a duplicate `(round, lap)` that the gate
#: resolves by FILENAME — and measured, it resolved BACKWARDS, treating the superseded
#: file as newest. So a marked file is archival: preserved, and out of the sequence.
SUPERSEDED_MARKER: Final[str] = "-as-first-sent"


def is_superseded_archive(path: Path) -> bool:
    """True for a preserved earlier copy of a lap the sender revised and re-sent.

    Deliberately keyed on the FILENAME rather than on content: the whole point is that
    the file's content is what was sent and must not be edited to add a marker.
    """
    return SUPERSEDED_MARKER in path.stem


def ordering_blockers(paths: Iterable[Path]) -> list[str]:
    """Why the files of a round cannot be *ordered* — which is a refusal, not a warning.

    Two states, both of which ordering alone can only hide, and both already normative
    in the shared spec. They are checked at the **gate** rather than only in ``--check``
    because ``--check`` validates one inbound delivery while the gate is what decides
    whether a round is closed, and it was reading these files without ever asking
    whether they were coherent.

    * **A v2 file with no ``HANDSHAKE-LAP``** — §2 rule 4, an absent required field
      fails closed. Under §3's "absent means lap 1" such a file sorts *oldest*, so a
      later ``GO`` would be read as the round's newest word while this file's verdict
      sorted underneath it. Fail-open, so it is refused instead.
    * **A file whose declared round is not its named round** — §3, and §8's tenth
      conformance row. ``check_wire_header`` has always reported it; the gate never
      asked, so a file declaring round 8 could sit in round 7's set, sort last on the
      strength of its declaration, and have its verdict read as round 7's.

    Grandfathering is derived, not listed: a file with no ``HANDSHAKE-PROTOCOL`` line
    predates the header and neither rule applies to it. That is the same
    already-in-the-file test the section sweep uses, and it cannot go stale the way a
    frozenset of round numbers does.
    """
    problems: list[str] = []
    for path in paths:
        fields = wire_fields(_safe_read(path))
        if "HANDSHAKE-PROTOCOL" not in fields:
            continue  # predates the wire header; §9 grandfathers it wholesale
        lap = fields.get("HANDSHAKE-LAP")
        if lap is None:
            problems.append(
                f"{path.name}: carries a wire header but declares no HANDSHAKE-LAP "
                "(§2 rule 4) — an absent required field fails closed, and under §3 "
                "it would otherwise sort as lap 1 and be superseded by anything later"
            )
        named = round_number(path)
        declared = fields.get("HANDSHAKE-ROUND")
        if (
            named is not None
            and declared is not None
            and declared != AMBIGUOUS
            and declared.strip().isdigit()
            and int(declared) != named
        ):
            problems.append(
                f"{path.name}: declares HANDSHAKE-ROUND: {declared} but is filed as "
                f"round {named} (§3, §8 row 10) — it cannot be ordered within either "
                "round without the gate choosing which declaration to believe"
            )
    # A DUPLICATE (round, lap, sender) IS UNORDERABLE, AND IT FAILED OPEN.
    #
    # `sort_key` is `(round, lap, stem)`, so two files at the same round and lap fall
    # through to the filename — which is arbitrary with respect to which was sent
    # later. MEASURED on the real case: `round-07-lap-25.md` (the revision) sorted
    # BEFORE `round-07-lap-25-as-first-sent.md`, so the gate would have read the
    # SUPERSEDED file's verdict as the round's newest word. Both happened to declare
    # HOLD, so nothing broke — which is exactly how this class of bug survives.
    #
    # This is the third fail-open ordering hole in this function's own subject matter,
    # and the first two are the two blockers above it. The lesson is the same each
    # time: whenever "the newest file" is not a well-defined question, the permissive
    # answer is the wrong one.
    # SCOPED PER DIRECTORY, which is the correct scope and not a loosening.
    # `_round_files` sorts within ONE directory and the verdict is read from that
    # directory's last file (`done[-1]` ours, `back[-1]` theirs) — so two files only
    # ever compete for "newest" inside the same directory. An outbound round file and
    # our verification of it can legitimately share a lap: different roles, neither
    # superseding the other.
    seen: dict[tuple[str, int | None, int, str], str] = {}
    for path in paths:
        if is_superseded_archive(path):
            continue  # archival by name: preserved, deliberately out of the sequence
        fields = wire_fields(_safe_read(path))
        if "HANDSHAKE-PROTOCOL" not in fields:
            continue  # predates the wire header; §9 grandfathers it wholesale
        key = (
            path.parent.name,
            _round_of(path),
            _lap_of(path),
            (fields.get("HANDSHAKE-FROM") or "").strip(),
        )
        if key in seen:
            problems.append(
                f"{path.name}: declares the same round/lap/sender as {seen[key]} "
                f"(round {key[1]}, lap {key[2]}, from {key[3] or '?'}) — §2 says each "
                "lap is a new file and a sent file is never edited, so two of them "
                "cannot be ordered: the gate would pick by filename, which is "
                f"arbitrary. Rename the earlier copy with '{SUPERSEDED_MARKER}' to "
                "archive it out of the sequence, or give the revision its own lap."
            )
        else:
            seen[key] = path.name
    return problems


def _round_files(directory: Path, number: int) -> list[Path]:
    """Every file in ``directory`` belonging to round ``number``, oldest first.

    **Ordered by (lap, stem), NOT by stem alone**, and that distinction was a live bug
    for the length of one commit. The 2026-08-04 rename to ``round-07-lap-LL.md`` left
    the pre-lap-header ``round-7.md`` in place beside it, and lexically
    ``"round-07-lap-16" < "round-7"`` — ``'0' < '7'`` at the seventh character. So the
    fork's **lap 1** file sorted last and was read as the newest, which flipped
    ``--status`` for round 7 from ``they-verified=HOLD`` to ``GO``.

    That is the worst class of regression this file can have: a **release gate** whose
    answer changed because of a filename. Ordering by the declared lap makes the sort
    a function of the facts rather than of the string, so mixing naming schemes cannot
    reorder anything. ``stem`` stays as the tiebreak for two files at the same lap.
    """
    if not directory.is_dir():
        return []
    return sorted(
        (p for p in directory.glob("round-*.md") if round_number(p) == number),
        key=sort_key,
    )


def _grade_round(
    name: str, num: int, sent: list[Path], back: list[Path], done: list[Path]
) -> tuple[str, list[str]]:
    """One round's state and its status lines, from exactly these files.

    Extracted from :func:`round_status` unchanged (2026-09-25) so row C13a can grade
    the round as it stood at an earlier lap by passing that lap's files, rather than
    by a second implementation of what a close is — two readings of one rule is how
    the two halves of one gate come to disagree.
    """
    lines: list[str] = []
    # A ROUND WHOSE FILES CANNOT BE ORDERED IS OPEN, and the reason is named.
    #
    # Both blockers are states in which "the newest file" is not a well-defined
    # question (`ordering_blockers`), and in both the wrong answer is the
    # permissive one — a file that sorts oldest by omission, or one that sorts
    # last on the strength of a round it does not belong to. Reported before the
    # verdicts are read, because the verdicts are read *off the ordering*.
    unorderable = ordering_blockers([*sent, *back, *done])

    # The verdict comes from the NEWEST verification file for the round —
    # `_round_files` sorts by `sort_key`, so a later lap supersedes the file it
    # corrects. Reading the oldest would let a since-withdrawn GO keep a round
    # closed.
    # OUR NEWEST LAP SPANS BOTH OF OUR DIRECTORIES.
    #
    # **The fork's round-9 lap 11 §B corrected our diagnosis of the bug below and
    # the correction opened a second hole.** We had said the outbound requirement
    # hid for eight rounds "because we opened all eight"; every one of their nine
    # round-8 laps declares `HANDSHAKE-OPENER: cyanrip`, and round-08-lap-01 is
    # theirs. **They opened round 8 too.** What actually differs between rounds 8
    # and 9 is where *our* reply was filed: round 8's went to `outbound/`, round
    # 9's to `verified/`. Their words: *"a fix reasoned from it may not cover the
    # case that actually fires."*
    #
    # They were right, and reading it made the symmetric hole visible: `verdict`
    # came from `done` — `verified/` only — so a round whose newest lap of ours
    # sits in `outbound/` reads its verdict from an older file, or from none at
    # all, and can never close. Same coupling, other directory, and the first fix
    # would not have caught it because it only removed the requirement without
    # making the *reading* filing-agnostic.
    #
    # So: our contribution is every lap of ours in the round, `outbound/` and
    # `verified/` alike, ordered by declared lap number. Where a lap is filed is
    # local bookkeeping; it must not decide whether a round can close.
    # **Tie-break on "declares a verdict", because merging the two directories
    # created key collisions that did not exist when each was read alone.**
    # `outbound/round-9.md` and `verified/round-9.md` have the SAME sort key —
    # same round, both header-less so both `DEFAULT_LAP`, and identical stems —
    # so which one landed last was arbitrary. A header-less legacy file winning
    # the tie became "our newest lap" and reported no verdict, turning a closed
    # round OPEN. Caught by `test_the_release_gate_blocks_a_release_while_a_round
    # _is_open`, whose final assertion is the floor that the gate can still say
    # yes — the reason that floor exists.
    #
    # A file that declares no verdict is not our latest *word*, so it loses a tie
    # to one that does. Ordering is still by (round, lap) first; this only decides
    # between files the primary key cannot separate.
    def _states_a_verdict(path: Path) -> int:
        text = _safe_read(path)
        return 1 if (wire_verdict(text) or verification_verdict(text)) else 0

    ours = sorted([*sent, *done], key=lambda p: (sort_key(p), _states_a_verdict(p)))
    # Names of laps that DECLARE a verdict the operator has not released. Kept so
    # the status line can distinguish "said nothing" from "said something we have
    # not stood behind" — see the comment at the assignment below.
    our_held: str | None = None
    their_held: str | None = None
    verdict: str | None = None
    if ours:
        our_text = ours[-1].read_text(encoding="utf-8")
        # The shared header is authoritative (protocol §8). Our own bolded
        # prose form is the fallback, and only for rounds that predate the
        # format — otherwise the two representations could disagree and the
        # older, looser one would win.
        verdict = wire_verdict(our_text)
        # A LAP THE OPERATOR HAS NOT RELEASED DOES NOT SPEAK FOR US.
        #
        # Writing a verdict and standing behind it are two acts (maintainer
        # directive, 2026-09-14). A lap sitting in the tree marked
        # `HANDSHAKE-READY-TO-READ: no` is a draft, and a draft must not close a
        # round — otherwise committing a file is enough to release, which is the
        # whole thing the directive separates.
        #
        # Recorded on `our_held` rather than silently dropped, because the status
        # line has to say WHICH reason it is reporting: "no verdict" and "a
        # verdict we have not released" are different states, and a gate that
        # renders them identically sends the reader looking for a missing file.
        if verdict is not None and not is_released_for_reading(
            our_text, round_hint=num
        ):
            our_held = ours[-1].name
            verdict = None
        if verdict is None and num in OUR_PRE_HEADER_ROUNDS:
            verdict = verification_verdict(our_text)
        if verdict is None and num in RETROSPECTIVE_ROUNDS:
            verdict = "GO"
    # THEIR verdict, read from the newest inbound file for the round.
    #
    # **The handshake is affirmative and BILATERAL** (maintainer directive,
    # 2026-08-04): *"Both of you should not make a new release until you are
    # both happy with the handshake files."* Reading only our own verdict made
    # their HOLD unable to block our release — which is the same
    # one-half-of-a-two-half-contract error §7 of the protocol already records
    # twice, arriving a third time. Their lap-2 file declares
    # `HANDSHAKE-VERDICT: HOLD` at column 0; nothing here was reading it.
    theirs: str | None = None
    if back:
        their_text = back[-1].read_text(encoding="utf-8")
        theirs = wire_verdict(their_text)
        # THE SAME RULE IN THE DIRECTION IT MATTERS MOST. Under git transport we
        # can read their tree before their operator has released a lap, so a file
        # we *can* fetch is not automatically one we may act on. Reading a held
        # lap and closing a round on it would make their draft our decision.
        if theirs is not None and not is_released_for_reading(
            their_text, round_hint=num
        ):
            their_held = back[-1].name
            theirs = None
        if theirs is None and num in THEIR_PRE_HEADER_ROUNDS:
            theirs = "GO"
    # A round closes on BOTH VERDICTS, not on the files existing. Round 7 is
    # the case that proved the first half matters: its verification is a
    # deliberate mid-round HOLD ("your §15 asked us to hold"), and a
    # presence-only check reported it CLOSED and let `--release-gate` pass —
    # while the deviation policy forbids releasing or moving the pin with a
    # round open. A gate that a HOLD satisfies is not a gate (CLAUDE.md: *can
    # this check be satisfied by the wrong thing?*).
    # A GO that cannot close is not a close (§5). Reading only the verdict is
    # what let a round-8 file with no identity fields close — see
    # `close_blockers`. Checked on BOTH sides' newest file.
    # `close_blockers` is a check on a §5 *header*, so it only applies to rounds
    # that have one. The pre-header rounds state their verdict in prose, and
    # running the header check over them reported "no HANDSHAKE-VERDICT
    # declared" for every closed round in the record — the grandfather clause
    # defeated by the very absence it exists to permit. Second time in one
    # change: the first was keying the exemption on a field those files lack.
    pre_header = num in (OUR_PRE_HEADER_ROUNDS | THEIR_PRE_HEADER_ROUNDS)
    our_blockers: list[str] = []
    their_blockers: list[str] = []
    if not pre_header:
        if ours:
            our_blockers = close_blockers(
                ours[-1].read_text(encoding="utf-8"), round_hint=num
            )
        if back:
            their_blockers = close_blockers(
                back[-1].read_text(encoding="utf-8"), round_hint=num
            )
    # DISCHARGE A STALE PEER TRANSCRIPTION — the ONE blocker that a correct
    # round can be unable to clear. See `close_blockers` for why `OPEN` is not
    # an objection. Two conditions, both required, and each one is the reason
    # the other is not enough on its own:
    #
    #   * **Our own verdict is GO** — read first-hand from our own newest file,
    #     not from their copy of it. A stale mirror must never outrank the
    #     original it is a mirror of; that is the whole defect.
    #   * **Our closing lap came AFTER theirs.** This is what makes their
    #     `OPEN` *stale* rather than *wrong*. If our GO predated their file and
    #     they still transcribed `OPEN`, the two sides disagree about what we
    #     said — a real discrepancy, and it must still block.
    #
    # Laps are read from `HANDSHAKE-LAP` via `_lap_of`, header-first, so this
    # cannot be steered by a filename. An undeterminable lap on either side
    # leaves the blocker standing: the discharge needs positive evidence of the
    # ordering, and "I could not tell" is not that. Fail-closed, as everywhere
    # else in this gate.
    # PROTOCOL v5 — a closing file that declares 5 has its peer verdict RESOLVED
    # under §5b instead of taken from its transcription alone. Only a file whose
    # own verdict is GO is attempting a close; resolving a peer verdict for an
    # OPEN or HOLD lap answers a question nobody asked, and printing "cannot be
    # resolved" under an opener reads as a fault (it did, in the rehearsal). The v4
    # transcription blocker is replaced, not added to: §5b is the rule that
    # decides it for such a file. Files declaring 4 or less keep v4 semantics,
    # including the stale-transcription discharge just below.
    v5_notes: list[str] = []
    # (peer's closing file, our newer lap it does not list) — set only when the
    # peer's close was decided by §5b step 3. See CLOSED_ONE_LAP_EARLY_NOTE.
    closes_early_on: tuple[Path, Path] | None = None
    if not pre_header:
        # A file refused on version grounds is refused first and alone — the
        # same rule `check_wire_header` applies: grading it under v5 would report
        # problems against rules we may be applying wrongly, and would let the
        # version refusal hide behind a v5 blocker (it did, in the first version
        # of the C15 gate test — the revert probe caught it).
        if (
            ours
            and protocol_refusal(_safe_read(ours[-1])) is None
            and is_v5_file(_safe_read(ours[-1]))
            and wire_verdict(_safe_read(ours[-1])) == AFFIRMATIVE
        ):
            resolution = resolve_peer_verdict(
                ours[-1],
                back,
                peer_from="cyanrip-fork",
                round_num=num,
                own_files=[*sent, *done],
                own_from="platterpus",
            )
            our_blockers = [b for b in our_blockers if not _is_peer_verdict_blocker(b)]
            our_blockers += v5_field_problems(_safe_read(ours[-1]))
            our_blockers += list(resolution.blockers)
            v5_notes += list(resolution.notes)
            v5_notes += [f"{SOURCE_LINE_PREFIX}{b}" for b in resolution.blockers]
        if (
            back
            and protocol_refusal(_safe_read(back[-1])) is None
            and is_v5_file(_safe_read(back[-1]))
            and wire_verdict(_safe_read(back[-1])) == AFFIRMATIVE
        ):
            resolution = resolve_peer_verdict(
                back[-1],
                [*sent, *done],
                peer_from="platterpus",
                round_num=num,
                own_files=back,
                own_from="cyanrip-fork",
            )
            their_blockers = [
                b for b in their_blockers if not _is_peer_verdict_blocker(b)
            ]
            their_blockers += v5_field_problems(_safe_read(back[-1]))
            their_blockers += list(resolution.blockers)
            v5_notes += list(resolution.notes)
            v5_notes += [f"{SOURCE_LINE_PREFIX}{b}" for b in resolution.blockers]
            if (
                resolution.superseded
                and resolution.source is not None
                and peer_gate_needs_enumeration(_safe_read(back[-1]))
            ):
                closes_early_on = (back[-1], resolution.source)
    # Each side's resolution reads both closing laps, so one fault is found by both.
    v5_notes = list(dict.fromkeys(v5_notes))
    # ROW C15 ON THE GATE PATH — see `refused_round_files`.
    refused = refused_round_files([*sent, *back, *done])
    our_lap = _lap_of(ours[-1]) if ours else None
    their_lap = _lap_of(back[-1]) if back else None
    if (
        PEER_VERDICT_NOT_YET_SPOKEN in their_blockers
        and verdict == AFFIRMATIVE
        and our_lap not in (None, AMBIGUOUS_LAP)
        and their_lap not in (None, AMBIGUOUS_LAP)
        and our_lap > their_lap
    ):
        their_blockers = [b for b in their_blockers if b != PEER_VERDICT_NOT_YET_SPOKEN]
    # TWO `GO`s ON TWO BUILDS ARE NOT AN AGREEMENT (TASKS R422). Asked only when both
    # say GO: before that there is no close for the two pins to agree on.
    if ours and back and verdict == theirs == AFFIRMATIVE:
        two_builds = two_builds_problem(ours[-1], back[-1], num)
        if two_builds:
            their_blockers.append(two_builds)
    # ROW C29 ON THE PATH THAT DECIDES A CLOSE (2026-12-27). Until then only `--check`
    # asked it, so a round closed on a lap declaring 13 after one declaring 14. The FILE
    # is refused, not the round: a later lap declaring enough can still close it. Found
    # by feeding each row's case to the gate, which the fork asked for in its round 48
    # lap 1 S3 (`tests/test_every_row_changes_the_gates_answer.py`).
    # ROW C28 is named here too: a reasonless WITHDRAWN never ended a round, and the
    # refusal said only that the verdict was not GO.
    for newest, blockers in (
        (ours[-1] if ours else None, our_blockers),
        (back[-1] if back else None, their_blockers),
    ):
        if newest is None:
            continue
        newest_text = _safe_read(newest)
        under_declared = c29_problem(newest, newest_text, [*sent, *back, *done])
        if under_declared is not None:
            blockers.append(under_declared)
        if (
            wire_verdict(newest_text) == WITHDRAWN
            and _declares(wire_fields(newest_text), WITHDRAWN_REASON_FIELD) is not None
        ):
            blockers.append(
                f"declares WITHDRAWN with no {WITHDRAWN_REASON_FIELD}, so it ends "
                "nothing (row C28)"
            )
    both_go = (
        verdict == "GO"
        and theirs == "GO"
        and not our_blockers
        and not their_blockers
        and not unorderable
        and not refused
    )
    # OUR CONTRIBUTION IS A LAP OF OURS, WHEREVER IT LIVES — not an outbound file.
    #
    # **This condition could not be satisfied by a round the PEER opened, and
    # round 9 is the first one.** Protocol v4 §1a — adopted in round 9 itself —
    # says *the provider opens, because only the provider can mint the unit of
    # work*. When they open, we never write an opening file: every lap of ours is
    # a verification, and verifications live in `verified/`. So `sent` was empty
    # for the whole round, and `--status` reported round 9 `OPEN` with **both
    # sides declaring GO** — a gate condition no correctly-shaped peer-opened
    # round can ever meet, which would have blocked every release indefinitely.
    #
    # Invisible for eight rounds because we opened all eight, so `outbound/` was
    # always non-empty and the coupling never showed. The same shape the fork
    # found in their own gate one lap earlier (round 9 lap 7 §C): a gate reading
    # the wrong directory. Theirs failed **open** and permitted a release it
    # should have refused; ours failed **closed** and refused one it should have
    # permitted. Fail-closed is the right direction to be wrong in, and it is
    # still wrong.
    #
    # `done` rather than `sent or done`: `both_go` already requires `verdict`,
    # which is read from `done[-1]`, so a round cannot reach here with our GO and
    # no verification file. Naming `done` states the real requirement instead of
    # accepting either.
    # ROWS C21 AND C22: read last, and only for a round about to close, because it
    # hashes every lap of the round. Pre-header rounds declared no digest.
    if ours and back and both_go and num >= DIGEST_GATED_FROM_ROUND:
        for closing, blockers in (
            (ours[-1], our_blockers),
            (back[-1], their_blockers),
        ):
            different = digest_blocker(closing, [*sent, *back, *done])
            if different is not None:
                blockers.append(different)
                both_go = False
    state = "CLOSED" if (ours and back and both_go) else "OPEN"
    # ROWS C27 AND C28 (§4b): either side may end a round without agreement, with a
    # reason. That is terminal, so the round stops being OPEN, and it approves
    # nothing, so it is never CLOSED: every reader that asks "did this round approve
    # a pair?" asks for CLOSED.
    withdrawn: tuple[Path, str] | None = None
    if not pre_header and not unorderable and not refused:
        for newest, said in (
            (ours[-1] if ours else None, verdict),
            (back[-1] if back else None, theirs),
        ):
            if newest is None or said != WITHDRAWN:
                continue
            text = _safe_read(newest)
            # The reason is asked for by name as well as by the rules, because the
            # rules are silent on a round before 9 and a reasonless withdrawal must
            # not end one of those either (a round 8 lap declares exactly that).
            fields = wire_fields(text)
            if _declares(
                fields, WITHDRAWN_REASON_FIELD
            ) is None and not lap_rule_problems(text, num):
                withdrawn = (newest, fields[WITHDRAWN_REASON_FIELD])
    if withdrawn is not None:
        state = WITHDRAWN

    def shown_verdict(value: str | None, held: str | None = None) -> str:
        if value is None:
            # HELD IS NOT SILENCE. Without this the line reads `we-verified=NO`
            # for a lap that plainly declares GO, and the next reader goes looking
            # for a missing file. Name the lap, so the fix (`--announce`) is
            # obvious from the output rather than from reading this function.
            if held is not None:
                return f"NO (written in {held}, NOT released to read)"
            return "NO"
        return "yes (GO)" if value == "GO" else f"yes ({value} — not closed)"

    lines.append(
        f"{name}: sent={'yes' if sent else 'NO'} "
        f"returned={'yes' if back else 'NO'} "
        f"we-verified={shown_verdict(verdict, our_held)} "
        f"they-verified={shown_verdict(theirs, their_held)}  -> {state}"
    )
    # Named, not merely counted: a gate that refuses without saying which file
    # and which rule is a gate people route around.
    if withdrawn is not None:
        ender, reason = withdrawn
        lines.append(f"  §4b withdrawn in {ender.parent.name}/{ender.name}: {reason}")
    lines.extend(f"  cannot order {problem}" for problem in unorderable)
    # Ends in ")" by construction — `protocol_refusal` ends "(§3)" — so a
    # refusal line is never itself counted as an open round by the gate.
    lines.extend(f"  refused {problem}" for problem in refused)
    # WHAT HOLDS A CLOSE OPEN, BY FILE. `our_blockers` and `their_blockers` decide
    # `both_go`, and until 2026-10-06 neither was printed: round 30 read
    # `GO`/`GO -> OPEN` with no reason when the fork's lap 15 declared GO without
    # HANDSHAKE-AGREED-CHANGES (row C44), and the only way to learn why was to
    # call `close_blockers` by hand. Each line ends in ")" so it is never itself
    # read as an open round by the line-ending test above.
    for path, blockers in (
        (ours[-1] if ours else None, our_blockers),
        (back[-1] if back else None, their_blockers),
    ):
        if path is None:
            continue
        # A §5b resolution blocker is already printed among `v5_notes`, with its
        # own prefix; naming it twice would read as two problems.
        lines.extend(
            f"  {BLOCKS_CLOSE_PREFIX}{path.parent.name}/{path.name}: {b} (§5)"
            for b in blockers
            if f"{SOURCE_LINE_PREFIX}{b}" not in v5_notes
        )
    lines.extend(v5_notes)
    if state == "CLOSED" and closes_early_on is not None:
        peer_file, our_file = closes_early_on
        lines.append(
            SOURCE_LINE_PREFIX
            + CLOSED_ONE_LAP_EARLY_NOTE.format(
                name=name,
                peer_file=f"{peer_file.parent.name}/{peer_file.name}",
                our_file=f"{our_file.parent.name}/{our_file.name}",
            )
        )
    return state, lines


#: Prefix of the line naming the lap at which a round became terminal (row C13a).
#: Informational; never ends in ``OPEN``.
TERMINAL_NOTE_PREFIX: Final[str] = "  §4a "

#: Prefix of every row-C13a refusal: a later lap that declared a different verdict
#: after the round closed. :func:`illegal_transition_blockers` reads these.
ILLEGAL_TRANSITION_PREFIX: Final[str] = "  §4a illegal transition refused: "

_ROUND_LINE: Final[re.Pattern[str]] = re.compile(r"^round-(\d+): ")
_ILLEGAL_ROUND: Final[re.Pattern[str]] = re.compile(
    re.escape(ILLEGAL_TRANSITION_PREFIX) + r"round-(\d+): "
)


def _terminal_at(
    name: str,
    num: int,
    sent: list[Path],
    back: list[Path],
    done: list[Path],
    full_state: str,
) -> list[str] | None:
    """Row C13a: once a round is CLOSED it stays CLOSED. None when that changes nothing.

    §4a: *"any terminal → (nothing) — a terminal state is final"*, and C13a: a later
    lap after the round reached a terminal state, *"declaring a verdict other than
    the one that made it terminal"*, is refused **as a file**, and the round stays
    in its terminal state. *"A later lap declaring the same verdict is not a
    transition"* — under §5b the second side's closing lap follows the close on the
    first side's gate, which is the amendment v6 made after the fork's replay found
    six such laps in their record.

    **Graded lap by lap, from the grading the gate already has.** The round is
    graded as it stood at each lap in turn (:func:`_grade_round` on that lap's
    files) until a lap closes it; everything after that lap is a candidate
    transition. Until 2026-09-25 this gate read only the newest file on each side,
    so a lap after a close became the round's new state — v2's reopen, which v3
    removed — and C13a sat in the conformance suite's known-divergence list.

    Returns None — the caller's full grading stands — when the round never closed
    before its newest lap, when it closed and nothing after the close disagrees
    (the output is then identical to what it was before this row existed), and
    when the round cannot be graded lap by lap at all: pre-header rounds (graded by
    their prose), unorderable files, and any file refused on version grounds (row
    C43 refuses the whole round, and a closed prefix must not outrank it).
    """
    if num in (OUR_PRE_HEADER_ROUNDS | THEIR_PRE_HEADER_ROUNDS):
        return None
    files = [*sent, *back, *done]
    if ordering_blockers(files) or refused_round_files(files):
        return None
    laps = {path: _lap_of(path) for path in files}
    if AMBIGUOUS_LAP in laps.values():
        return None
    ordered = sorted(set(laps.values()))
    # The newest lap's prefix is the full grading, which the caller already has.
    for lap in ordered[:-1]:

        def upto(paths: list[Path], lap: int = lap) -> list[Path]:
            return [path for path in paths if laps[path] <= lap]

        state, closed_lines = _grade_round(
            name, num, upto(sent), upto(back), upto(done)
        )
        if state not in ("CLOSED", WITHDRAWN):
            continue
        terminal_verdict = AFFIRMATIVE if state == "CLOSED" else WITHDRAWN
        refusals: list[str] = []
        for path in sorted((p for p in files if laps[p] > lap), key=sort_key):
            text = _safe_read(path)
            # A lap its operator has not released is a draft (§4a, K1): it was never
            # sent, so it is not a transition. Nothing to refuse.
            if not is_released_for_reading(text, round_hint=num):
                continue
            declared = wire_verdict(text)
            if declared == terminal_verdict:
                continue  # the same verdict: not a transition
            refusals.append(
                f"{ILLEGAL_TRANSITION_PREFIX}{name}: {path.parent.name}/{path.name} "
                f"declares {declared or 'no verdict'} after the round closed at lap "
                f"{lap} (row C13a). The round stays {state}. New evidence opens a new "
                "round, and a release waits until one exists (v6 leaves the release "
                "effect to v7; this gate fails closed)"
            )
        if full_state == state and not refusals:
            return None
        return [
            *closed_lines,
            f"{TERMINAL_NOTE_PREFIX}{name} reached {state} at lap {lap}, and a terminal "
            "state is final: graded as it stood then (row C13a)",
            *refusals,
        ]
    return None


def illegal_transition_blockers(lines: Sequence[str]) -> list[str]:
    """The row-C13a refusals that hold a release: those with no later round yet.

    **Why a later round releases the hold.** C13a keeps a closed round closed and
    refuses the lap that tried to reopen it, so the objection has nowhere to live
    until the next round opens — *"new evidence opens a new round"* (§4a). Until
    then a release would ship past an objection the record carries, so it waits.
    Once a later round exists, that round's own state governs a release, which is
    where the objection belongs.

    **Why not permanently.** The refused lap is sent, and a sent lap is never
    edited, so a hold with no way out would be a wall on every future release.
    v6 §14 leaves *"C13a's effect on a release"* to v7; this is our reading,
    proposed to the fork in a lap, and it fails closed in the only window where
    the objection is not already carried by an open round.
    """
    rounds = [int(m.group(1)) for ln in lines if (m := _ROUND_LINE.match(ln))]
    newest = max(rounds, default=0)
    return [
        ln
        for ln in lines
        if (m := _ILLEGAL_ROUND.match(ln)) is not None and int(m.group(1)) >= newest
    ]


def round_status(root: Path | None = None, *, floor: int | None = None) -> list[str]:
    """Describe the state of every round found under ``docs/handshake/``.

    ``root`` overrides that directory so the OPEN and CLOSED branches can be
    exercised against a constructed state. Without it a test could only assert
    whatever the repo happens to contain today — which is exactly how the first
    version of this test broke: it pinned "round 4 is OPEN", and round 4 closed.
    A test that asserts today's state is a test that fails on progress.

    ``floor`` is the round counted even with no files (see :data:`CURRENT_ROUND`).
    It defaults to ``CURRENT_ROUND`` **only for the real record**: a constructed
    ``root`` is a synthetic world, and injecting the real in-flight round into it
    would make every such world contain a round its author never wrote. Pass it
    explicitly to exercise the floor itself.
    """
    if floor is None and root is None:
        floor = CURRENT_ROUND
    base = root if root is not None else HANDSHAKE_DIR
    outbound, inbound, verified = (
        base / "outbound",
        base / "inbound",
        base / "verified",
    )
    lines: list[str] = []
    rounds: set[int] = set()
    for directory in (outbound, inbound, verified):
        if directory.is_dir():
            for path in directory.glob("round-*.md"):
                num = round_number(path)
                if num is not None:
                    rounds.add(num)
    # The floor, and ONLY when it is newer than everything filed. Its whole job is
    # "an in-flight round with no files is invisible"; a floor at or below the
    # newest round on disk answers a question nobody asked, and — measured — it
    # injects a phantom round into any constructed world whose rounds run past it,
    # which is how it first broke sixteen tests that build their own record.
    if floor is not None and (not rounds or floor > max(rounds)):
        rounds.add(floor)
    if not rounds:
        # AN EMPTY RECORD IS A REFUSAL, NOT AGREEMENT (PROTOCOL.md §8 row 12).
        #
        # This used to return a bare "no handshake rounds" line, which does not end
        # in "OPEN" — so `--release-gate` read it as "nothing is open" and printed
        # *"every round is closed — release allowed"*. A gate satisfied by finding
        # nothing, in the gate whose whole job is not being satisfied by nothing.
        # Found by running the fork's own conformance table against ours (T15),
        # which is the entire argument for having a shared table.
        return [
            "no handshake rounds recorded under docs/handshake/ -> OPEN",
            "",
            "An empty record is not agreement: do not switch the pin. (A release "
            "does not wait on a round from protocol v8, §6b.)",
        ]
    for num in sorted(rounds):
        name = f"round-{num}"
        # An AMENDMENT (`round-6b.md`) belongs to its round, it is not a round of
        # its own. Round 6 was amended hours after it was sent because the pin it
        # asked for returned silence on disc images; counting that as "round 6b,
        # OPEN" would report two open rounds where one was corrected, and would
        # make sending a correction immediately look worse in the record than
        # sitting on it.
        sent = _round_files(outbound, num)
        back = _round_files(inbound, num)
        done = _round_files(verified, num)
        state, round_lines = _grade_round(name, num, sent, back, done)
        # ROW C13a: a terminal state is final. Graded lap by lap, because the newest
        # lap is not the round's state once an earlier one closed it.
        terminal = _terminal_at(name, num, sent, back, done, state)
        lines.extend(terminal if terminal is not None else round_lines)
    if any(line.endswith("OPEN") for line in lines):
        lines.append("")
        lines.append(
            "A round is OPEN: do not switch the pin until it closes. A release may "
            "go ahead (protocol v8 §6b); it claims its own side's testing only."
        )
    elif illegal_transition_blockers(lines):
        lines.append("")
        lines.append(
            "A closed round carries a refused later lap (row C13a): the round stays "
            "closed, and nothing the refused lap declares moves the pin."
        )
    return lines


#: The first round whose laps are expected to carry `HANDSHAKE-CLOSE-BY`.
#:
#: Named in a constant rather than buried in a comparison, the way
#: `CLOSE_BY_FROM_ROUND` is on the fork's side and `ADDRESSING_FROM_ROUND` is here,
#: so widening it is a visible act in a diff rather than a number someone nudged.
#: Rounds 5-7 predate the field and are grandfathered.
CLOSE_BY_FROM_ROUND: Final[int] = 8


def close_by_lines(root: Path | None = None) -> list[str]:
    """Report each round's `HANDSHAKE-CLOSE-BY`. **Advisory. Never a verdict.**

    Round 20 §0.1: both sides answered *enforce* in R2's own sense of the word —
    **print, never block** — and both built it rather than proposing it, because
    what our round-19 §E actually measured was not a disagreement about the rule.
    It was that *neither gate had ever implemented it*, so the rule had no
    observable consequence and drifted out of practice on both sides at once. Four
    rounds declared nothing and one set it in lap 3.

    **This function is deliberately NOT called by :func:`round_status` or by the
    release gate, and that placement is the enforcement mechanism.** R2 forbids
    `CLOSE-BY` from affecting a verdict; a rule that must not reach the verdict is
    safest when it *cannot* reach the code that forms one, rather than reaching it
    behind a guard somebody can later "simplify". Adopted from the fork's own
    reasoning in their §2, which is better than the guard we would have written.
    `test_close_by_never_reaches_a_verdict` asserts the separation directly.

    **A bare date is reported as unknown, not assumed to mean midnight.** R2
    forbids that form by name because it gave two defensible answers to *has it
    passed?* on the same afternoon, and the lap that did it is still in the record.
    """
    base = root if root is not None else HANDSHAKE_DIR
    rounds: set[int] = set()
    for directory in ("outbound", "inbound", "verified"):
        if (base / directory).is_dir():
            for path in (base / directory).glob("round-*.md"):
                num = round_number(path)
                if num is not None:
                    rounds.add(num)
    out: list[str] = []
    for num in sorted(rounds):
        if num < CLOSE_BY_FROM_ROUND:
            continue  # grandfathered: the field did not exist yet
        # ORDERED BY DECLARED LAP, ACROSS ALL THREE DIRECTORIES AT ONCE.
        #
        # **The first version built this list directory-major** — every
        # `outbound/` lap, then every `inbound/` one — with `sorted()` *inside*
        # each directory. `declared[0]` was then not the earliest lap but the
        # earliest lap in the first directory that had one, and
        # `("outbound", "inbound", "verified")` is a fixed order with nothing to do
        # with laps. Rounds 13 and 14 were reported as "set in lap 2" when their
        # lap 1 — theirs, in `inbound/` — declares the field. Rounds 8 and 19 came
        # out right only because no outbound lap of ours declared it at all: the
        # uncomfortable kind of agreement, where the output matches wherever our own
        # side happened to stay silent.
        #
        # Found by the cyanrip fork in round 20 lap 3 §1 within hours of this code
        # shipping, by printing their reporter's output beside ours on files that
        # are byte-identical in both trees. Two implementations of one spec
        # disagreeing on identical input is the thing the seam exists to surface.
        #
        # **And the lap number comes from the DECLARATION, not the filename.** The
        # filename is a second description of the same fact, and this project's rule
        # is that two descriptions need a check or one of them is decoration.
        # `PROTOCOL.md` says lap order comes from the declared number; theirs reads
        # the declared field and pins it with a test, and now so does this.
        laps = sorted(
            (
                (path, fields, _declared_lap(path, fields, num))
                for directory in ("outbound", "inbound", "verified")
                if (base / directory).is_dir()
                for path in (base / directory).glob("round-*.md")
                if round_number(path) == num
                for fields in (wire_fields(path.read_text(encoding="utf-8")),)
            ),
            key=lambda row: row[2],
        )
        declared = [
            (path, fields["HANDSHAKE-CLOSE-BY"], lap)
            for path, fields, lap in laps
            if fields.get("HANDSHAKE-CLOSE-BY")
        ]
        if not declared:
            out.append(
                f"round {num:2d} close-by: none declared -- R2 requires one in "
                "lap 1 (advisory; this gate never enforces it)"
            )
            continue
        _path, raw, lap = declared[0]
        value = raw.split()[0] if raw.split() else raw
        out.append(f"round {num:2d} close-by: {_close_by_verdict(value)}")
        if lap != DEFAULT_LAP:
            out.append(
                f"round {num:2d} close-by: set in lap {lap}, not lap 1 -- R2 says lap 1"
            )
        # EVERY LATER LAP, EITHER SIDE'S, AGAINST THE FIRST (2026-10-21). R2 sets
        # the field in lap 1 and never extends it, so a later lap declaring another
        # instant is reported. Until now only the first declaration was read, and
        # our own round 36 laps 2 and 3 declared 2026-11-30 against the fork's
        # lap 1's 2026-11-20 unremarked; the fork found it (their round 36 lap 5
        # S15) after finding the same blindness in their own gate (S16, a check
        # across both sides' laps that read one side's). Advisory, like the rest.
        for path, other, other_lap in declared[1:]:
            other_value = other.split()[0] if other.split() else other
            if other_value != value:
                out.append(
                    f"round {num:2d} close-by: lap {other_lap} ({path.name}) "
                    f"declares {other_value}, not the {value} lap {lap} set -- R2: "
                    "set once, never extended"
                )
    return out


#: A round's own line in `round_status`'s output, `round-28: … -> OPEN`, read back
#: at the PRINT SITE only. `close_by_lines` never sees it (see below).
_STATUS_ROUND_RE: Final[re.Pattern[str]] = re.compile(
    r"^round-(?P<num>\d+): .* -> (?P<state>[A-Z][A-Z-]*)"
)

#: A line of `close_by_lines`'s output, `round 19 close-by: …`.
_CLOSE_BY_ROUND_RE: Final[re.Pattern[str]] = re.compile(
    r"^round\s+(?P<num>\d+) close-by:"
)


def close_by_lines_to_print(close_by: list[str], status_lines: list[str]) -> list[str]:
    """The close-by lines worth printing: those of rounds that are not CLOSED.

    TASKS row *handshake.py --status prints close-by countdowns for CLOSED rounds* (docs/archive/tasks-closed-to-2026-11-16.md). `--status` printed a countdown or a "has PASSED" line for every
    round since 8, and all but one of those rounds were finished: ten lines of
    deadline on rounds nobody can act on, above the one that mattered. The fix is
    HERE, where the two outputs are printed side by side, and not inside
    `close_by_lines`: that function is kept unable to reach a verdict, and teaching
    it the round state would be the first step towards letting it form one.

    A round is dropped only when its own status line says `CLOSED`. A round with
    no status line, or any other state, keeps its lines, so a round this cannot
    read stays visible. And **the drop is counted and named** on a line of its own:
    a list that silently shrank would read as "no other round declared a close-by".
    """
    closed: set[int] = set()
    for line in status_lines:
        match = _STATUS_ROUND_RE.match(line)
        if match is not None and match.group("state") == "CLOSED":
            closed.add(int(match.group("num")))
    kept: list[str] = []
    omitted: list[int] = []
    for line in close_by:
        match = _CLOSE_BY_ROUND_RE.match(line)
        if match is not None and int(match.group("num")) in closed:
            num = int(match.group("num"))
            if num not in omitted:
                omitted.append(num)
            continue
        kept.append(line)
    if omitted:
        kept.append(
            f"close-by: not shown for {len(omitted)} CLOSED round(s) "
            f"({', '.join(str(n) for n in omitted)}): a deadline on a finished "
            "round has nothing left to bound"
        )
    return kept


#: How much of one `HANDSHAKE-VERDICT-SOURCE` `--status` prints. Longer values are
#: cut with the count of characters left out, never silently.
VERDICT_SOURCE_PRINT_CHARS: Final[int] = 400


def verdict_source_lines(
    status_lines: list[str], root: Path | None = None
) -> list[str]:
    """What each side's newest lap says its verdict RESTS ON, for the rounds worth
    reading: every round not CLOSED, and the newest CLOSED one. **Printed, never
    graded.**

    TASKS row ROUND-24 (`--status` cannot see a premature GO): the gate closes a
    round on two GO verdicts, which is the spec, so when one GO rested on an unmet
    condition our gate read CLOSED while the fork's correctly held OPEN. Teaching
    the gate to grade a stated condition would couple it to the verdict's prose.
    Printing the stated basis beside the verdict makes the gap readable instead,
    and, like the close-by report, this is called only at the print site, after the
    exit status is already decided from ``status_lines``.
    """
    base = root if root is not None else HANDSHAKE_DIR
    states: dict[int, str] = {}
    for line in status_lines:
        match = _STATUS_ROUND_RE.match(line)
        if match is not None:
            states[int(match.group("num"))] = match.group("state")
    closed = [n for n, s in states.items() if s == "CLOSED"]
    newest_closed = {max(closed)} if closed else set()
    wanted = sorted({n for n, s in states.items() if s != "CLOSED"} | newest_closed)
    out: list[str] = []
    for num in wanted:
        for directory, side in (("outbound", "ours"), ("inbound", "theirs")):
            folder = base / directory
            if not folder.is_dir():
                continue
            laps = [
                (path, fields, _declared_lap(path, fields, num))
                for path in folder.glob("round-*.md")
                if round_number(path) == num
                for fields in (wire_fields(_safe_read(path)),)
            ]
            if not laps:
                # SAID, not skipped (2026-09-28). A round the peer has opened and we
                # have not yet answered printed ONE line, theirs, and nothing for
                # ours, so a reader could not tell "our lap says nothing" from "our
                # lap does not exist" without listing the folder. An absence in a
                # report is a fact about the reporter first (`CLAUDE.md`), so the
                # missing side gets its line, which says so in plain words.
                out.append(f"round {num:2d} {side}, no lap yet, so nothing rests on it")
                continue
            path, fields, lap = max(laps, key=lambda row: row[2])
            source = " ".join(fields.get("HANDSHAKE-VERDICT-SOURCE", "").split())
            verdict = fields.get("HANDSHAKE-VERDICT", "none declared").split()[:1]
            released = is_released_for_reading(_safe_read(path), round_hint=num)
            if len(source) > VERDICT_SOURCE_PRINT_CHARS:
                cut = len(source) - VERDICT_SOURCE_PRINT_CHARS
                source = (
                    f"{source[:VERDICT_SOURCE_PRINT_CHARS]} [... {cut} more characters]"
                )
            out.append(
                f"round {num:2d} {side}, lap {lap} "
                f"({'released' if released else 'NOT released'}), "
                f"{' '.join(verdict) or 'none declared'}, rests on: "
                f"{source or '(no HANDSHAKE-VERDICT-SOURCE)'}"
            )
    return out


def _declared_lap(path: Path, fields: dict[str, str], num: int) -> int:
    """A lap's number, from its OWN declaration — the filename is the fallback.

    `docs/handshake-protocol.md` orders laps by the declared number, and a filename
    is a *second* description of that fact. Reading the second one is safe only with
    a check, so this reads the declaration and falls back to the name (then to lap 1)
    only when the file has none, which is the pre-header rounds.
    """
    raw = fields.get("HANDSHAKE-LAP", "")
    token = raw.split()[0] if raw.split() else ""
    if token.isdigit():
        return int(token)
    named = name_round_and_lap(path)
    return named[1] if named is not None else DEFAULT_LAP


def _close_by_verdict(value: str) -> str:
    """Render one `CLOSE-BY` value: passed, remaining, or why it cannot be read."""
    from datetime import UTC, datetime

    try:
        when = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return f"unknown (not an ISO-8601 instant: {value!r})"
    if when.tzinfo is None:
        # THE BARE-DATE CASE, refused rather than defaulted. `fromisoformat`
        # happily parses `2026-08-14` and hands back a NAIVE datetime, so the
        # only thing standing between that and a confident wrong answer is this
        # branch. R2 forbids the form because it names no timezone.
        return f"unknown (a bare date names no timezone; R2 requires an instant) -- {value}"
    remaining = (when - datetime.now(UTC)).days
    if remaining < 0:
        return f"{value} has PASSED (advisory only; nothing here acts on it)"
    return f"{value}, {remaining} day(s) remaining"


#: The rule an operator named, until protocol v8, to release while a round was open:
#: v7 §6b's *"stable release — permitted with a round open? no"*, overridden in
#: writing under §6a-ter, naming the tag it released so one recorded reason could
#: never excuse a release it was not written for. v8 retired that row (E1), so no
#: release waits on one; the overrides our laps of rounds 26 to 31 recorded are still
#: read, and printed beside an open round's state (rows C31 and C32).
RELEASE_OVERRIDE_RULE: Final[str] = "§6b"


def _names_tag(text: str, tag: str) -> bool:
    """Whether ``text`` names ``tag`` exactly — ``v0.6.54`` never matches ``v0.6.5``."""
    bare = tag[1:] if tag.startswith("v") else tag
    return re.search(rf"(?<![\w.])v?{re.escape(bare)}(?![\w.])", text) is not None


def release_overrides(
    root: Path | None, round_numbers: Iterable[int], tag: str
) -> tuple[list[str], list[str]]:
    """``(honoured, problems)``: recorded §6b overrides for releasing ``tag``.

    An override counts only if it is **recorded in a released lap of ours for that
    round** (§6a-ter: *"an unrecorded override did not happen"*) and carries all
    three lines — rule, `-BY`, `-WHY` (row C31). A held lap does not count: the
    point of an override is that it leaves a mark the peer can read. Each honoured
    one is returned as the lines to print, every time (row C32).
    """
    root = root if root is not None else HANDSHAKE_DIR  # same default as round_status
    honoured: list[str] = []
    problems: list[str] = []
    wanted = set(round_numbers)
    for directory in ("outbound", "verified"):
        for path in sorted((root / directory).glob("round-*.md"), key=sort_key):
            if round_number(path) not in wanted:
                continue
            text = _safe_read(path)
            fields = wire_fields(text)
            rule = fields.get("HANDSHAKE-OVERRIDE")
            if rule is None or rule == AMBIGUOUS:
                continue
            if RELEASE_OVERRIDE_RULE not in rule or not _names_tag(rule, tag):
                continue
            where = f"{directory}/{path.name}"
            by = fields.get("HANDSHAKE-OVERRIDE-BY")
            why = fields.get("HANDSHAKE-OVERRIDE-WHY")
            missing = [
                name
                for name, value in (("-BY", by), ("-WHY", why))
                if value is None or value == AMBIGUOUS or not value.strip()
            ]
            if missing:
                problems.append(
                    f"{where} records a §6b override for {tag} without "
                    f"HANDSHAKE-OVERRIDE{' / '.join(missing)} — an override without a "
                    "weighable reason is not recorded (row C31)"
                )
                continue
            if ready_to_read(text) is not True:
                problems.append(
                    f"{where} records a §6b override for {tag} in a lap that is not "
                    "released for reading — an override the peer cannot read has "
                    "left no mark (§6a-ter)"
                )
                continue
            honoured.append(
                f"  OVERRIDE round {round_number(path)} ({where}): {rule} | by {by} "
                f"| why {why}"
            )
    return honoured, problems


def release_gate(record_root: Path | None, *, tag: str | None = None) -> int:
    """``--release-gate``: print the handshake record before a release, and permit it.

    **Protocol v8 §6b (E1), and E9 on our side, from 2026-10-11.** *"Either side may
    release, on any channel, whenever its whole suite passes on the release commit
    from a clean checkout, whether a round is open or not. Its gate prints every open
    round first, so a release while one is open is never quiet."* Row C19 as v8
    amends it: a stable release requested with a round open is **allowed**, after
    the open rounds are printed. The suite half is not here: it is `release.yml`'s CI
    gate, which refuses a tag unless `main`'s own CI passed on that commit, from a
    clean checkout.

    **What still protects a user is the pin, not this step.** A release claims its
    own side's testing and nothing more (§6b); joint verification is claimed by our
    approved build, `FORK_PIN`, which moves only when a round closes, and only to the
    provider build of the pair that round reviewed (R8 point 1, E2). That is what
    decides which cyanrip build a user installs by default while a round is open.

    **What this replaced.** From round 7 until v8 this refused a stable release while
    any round was open, permitted a pre-release after printing them (C20), held a
    tag our updater offers on the stable channel to the stable rule (N4, 2026-09-23,
    which every `v0.*` tag is), and let one through only under a `§6b`
    ``HANDSHAKE-OVERRIDE`` recorded in a released lap of ours. Every release from
    0.6.54 to 0.7.102 went out under such an override, which is the paperwork E9
    retired: the operator's *"without so much paperwork that does so little"*.

    What it still prints, every time (rows C32 and C42):

    * every open round, on stderr so a captured stdout cannot swallow it;
    * a closed round carrying a refused later lap (C13a), with the open ones. Under
      v7 that held a release until the next round existed; under v8 a round can no
      more hold a release than authorise one (§16), so it is printed, not obeyed;
    * which peer file each close rests on (C42);
    * any ``HANDSHAKE-OVERRIDE`` a released lap of ours records for ``tag`` in an
      open round, honoured or refused by C31's rule. Nothing waits on one any more,
      but an override that becomes invisible is indistinguishable from the rule
      never having existed (C32), and those laps stay on the record.

    Returns 0: no handshake state refuses a release. The release workflow's other
    gates (CI on the commit, the changelog, the built version, the bundled verifier,
    the attestation) are where a release is refused.
    """
    lines = round_status(record_root)
    open_rounds = [ln for ln in lines if ln.endswith("OPEN")]
    illegal = illegal_transition_blockers(lines)
    # ROW C42: a close resolved under §5b rests on a file in the peer's tree, so the
    # release must say which file, every time, not only when something is wrong.
    for line in lines:
        if line.startswith(SOURCE_LINE_PREFIX):
            sys.stdout.write(f"{line}\n")
    if not open_rounds and not illegal:
        sys.stdout.write("handshake: every round is closed — release allowed\n")
        return 0
    sys.stderr.write(
        "handshake: release allowed with a round OPEN (protocol v8 §6b, E1): a "
        "release claims its own side's testing only; joint verification is claimed "
        "by FORK_PIN, which moves only when a round closes. Open now:\n"
    )
    for line in open_rounds:
        sys.stderr.write(f"  - {line}\n")
    if illegal:
        sys.stderr.write(
            "handshake: a closed round carries a refused later lap (row C13a); under "
            "v8 it does not hold a release, and it is shown so it is not missed:\n"
        )
        for line in illegal:
            sys.stderr.write(f"  - {line.strip()}\n")
    if tag is not None and open_rounds:
        numbers = [
            int(m.group(1))
            for ln in open_rounds
            if (m := re.match(r"round-(\d+):", ln)) is not None
        ]
        honoured, problems = release_overrides(record_root, numbers, tag)
        # ROW C32: printed every time, never once, beside the rounds it names.
        for line in honoured:
            sys.stdout.write(f"{line}\n")
        # ROW C31: an override without -BY/-WHY, or in a held lap, is not recorded.
        for problem in problems:
            sys.stderr.write(f"  refused override: {problem}\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument(
        "--emit", type=int, metavar="ROUND", help="print an outbound skeleton"
    )
    group.add_argument(
        "--check",
        type=Path,
        nargs="+",
        metavar="FILE",
        help="validate an inbound file. Pass several to validate a round "
        "delivered as a file plus an amendment (round 6 + round 6b) — the "
        "sections are looked for across the set, because an amendment that "
        "only changes the pin should not be required to restate all ten",
    )
    group.add_argument("--status", action="store_true", help="report the round state")
    parser.add_argument(
        "--handshake-dir",
        metavar="DIR",
        default=None,
        help="read the round record from DIR instead of docs/handshake. Exposes "
        "what `round_status()` already accepted: the gate's own conformance rows "
        "(C19/C20) need a record with an OPEN round, and once every real round is "
        "closed the only honest way to assert a refusal is against a fixture "
        "rather than against the empty set",
    )
    parser.add_argument(
        "--prerelease",
        action="store_true",
        help="with --release-gate: accepted and ignored. Until protocol v8 it "
        "permitted a pre-release while a round was open; from v8 every release is "
        "permitted and the open rounds are printed either way (§6b, E1). Kept so a "
        "workflow passing it does not fail, as v8 §6b says both gates keep it.",
    )
    parser.add_argument(
        "--tag",
        default=None,
        help="with --release-gate: the tag being released, so any HANDSHAKE-OVERRIDE "
        "a released lap of ours records for it in an open round is printed "
        "(rows C31, C32). Nothing waits on one from protocol v8.",
    )
    group.add_argument(
        "--release-gate",
        action="store_true",
        help="print every open round, and the peer file each close rests on, before "
        "a release (for the release workflow). From protocol v8 no round state "
        "refuses a release (§6b, E1, E9); the workflow's CI gate is what does.",
    )
    group.add_argument(
        "--announce",
        metavar="FILE",
        default=None,
        help="mark a lap released for the peer to read, ON THE OPERATOR'S "
        "INSTRUCTION and never on your own. Flips HANDSHAKE-READY-TO-READ from "
        "no to yes and stamps the date. Committing a lap does not release it "
        "(maintainer directive, 2026-09-14); this is the act that does.",
    )
    parser.add_argument(
        "--on",
        metavar="YYYY-MM-DD",
        default=None,
        help="with --announce: the release date. Defaults to today.",
    )
    parser.add_argument(
        "--peer",
        metavar="CLONE",
        default=None,
        help="with --announce: a clone of the fork, whose open list the lap must "
        "name whole (TASKS R449). Defaults to `cyanrip` beside this repository.",
    )
    parser.add_argument(
        "--word",
        metavar="WORDS",
        default=None,
        help="with --announce: the owner's own words that send this lap, which the lap "
        "then gives beside the date (TASKS R463).",
    )
    args = parser.parse_args(argv)

    if args.announce is not None:
        peer = Path(args.peer) if args.peer else None
        return announce_lap(Path(args.announce), on=args.on, peer=peer, word=args.word)
    if args.emit is not None:
        sys.stdout.write(emit_outbound(args.emit))
        return 0
    record_root = Path(args.handshake_dir) if args.handshake_dir else None
    if args.status:
        status_lines = round_status(record_root)
        for line in status_lines:
            sys.stdout.write(line + "\n")
        # THE CLOSE-BY REPORT IS PRINTED AFTER THE VERDICT IS ALREADY DECIDED, and
        # from a separate function that `round_status` never calls. Round 20 §0.1:
        # advisory, print-never-block. The exit status below is computed from
        # `status_lines` alone, so no arrangement of close-by output can change it.
        close_by = close_by_lines_to_print(close_by_lines(record_root), status_lines)
        if close_by:
            sys.stdout.write("\n")
            for line in close_by:
                sys.stdout.write(line + "\n")
        # WHAT EACH VERDICT RESTS ON, printed beside it and never graded (the
        # ROUND-24 row): the same print-site placement as the close-by report.
        rests_on = verdict_source_lines(status_lines, record_root)
        if rests_on:
            sys.stdout.write("\n")
            for line in rests_on:
                sys.stdout.write(line + "\n")
        # ROW C32: the overrides of every round whose state was just printed.
        overrides = override_report(status_lines, record_root)
        if overrides:
            sys.stdout.write("\n")
            for line in overrides:
                sys.stdout.write(line + "\n")
        held = any(ln.endswith("OPEN") for ln in status_lines)
        return 1 if held or illegal_transition_blockers(status_lines) else 0
    if args.release_gate:
        return release_gate(record_root, tag=args.tag)

    label = " + ".join(str(p) for p in args.check)
    # ROUTE BY DIRECTION. Before this, `--check` ran the *inbound* spec against
    # every file it was given, so checking one of our own outbound files reported
    # six sections "missing" that the outbound spec never asks for. Seven bogus
    # problems on a correct file is how a checker gets switched off.
    #
    # Files are grouped rather than checked one at a time because `check_inbound`
    # deliberately treats several inbound paths as ONE round delivered in parts
    # (round 6 was exactly that), and splitting them would reintroduce the
    # over-strictness its docstring warns about.
    grouped: dict[str, list[Path]] = {"outbound": [], "inbound": [], "verified": []}
    for path in args.check:
        grouped[direction_of(path)].append(path)
    problems = []
    if grouped["inbound"]:
        problems.extend(check_inbound(*grouped["inbound"]))
    if grouped["outbound"]:
        problems.extend(check_outbound_paths(*grouped["outbound"]))
    if grouped["verified"]:
        problems.extend(check_verification_paths(*grouped["verified"]))
    if not problems:
        sys.stdout.write(f"{label}: satisfies the protocol (all sections present)\n")
        return 0
    sys.stderr.write(f"{label}: {len(problems)} problem(s)\n")
    for problem in problems:
        sys.stderr.write(f"  - {problem}\n")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
