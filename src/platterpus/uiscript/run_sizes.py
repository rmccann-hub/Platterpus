"""Run sizes: Quick, Standard and Full, cut from ONE acceptance script.

**Why sizes exist.** The Full acceptance run takes hours (the Run tests list
works each test's length out from its script: TASKS R263; then disc changes) and rips the disc twice, which is the right price for evidence and the wrong one for "does it still
work after an update?". The maintainer asked for three levels (2026-09-24). Each
level answers one question:

* **Quick** (the shortest): identity, settings, validation, dialogs, identify
  the disc, one short rip with its transcode and seam check, the preset and
  template round-trips, and the restore. *Does it still work?*
* **Standard** (an hour or two): Quick plus the whole-disc rip on the defaults with
  every post-rip check, the overwrite prompt, a cancel and the recovery rip, and
  the two short ripper probes. *Is a normal rip right?*
* **Full** (overnight, then disc changes; TASKS R260): everything, including
  every other pre-built test that uses the reference disc, and at the end the
  damaged disc and the Disc census of every other disc, each asked for in the
  console. **The only size that counts as evidence** toward a version gate or a
  handshake close.

**Why "size" and not "tier".** ``tier`` is already a word in this language, shared
with the cyanrip fork (round 18): it groups steps for dependency pruning. A second
meaning for it would be the collision round 18 was about.

**Nested by construction.** A section declares the SMALLEST size it belongs to, so
it runs in that size and every larger one. Quick is inside Standard and Standard
inside Full, and no script can make it otherwise, because there is nothing to
write that would express a section in Quick but not in Standard. Free per-section
checkboxes were considered and refused: each combination would be a new test
nobody had run before, and a pass on it would be evidence of nothing.

**A step left out by the size is DECLINED, not prevented** — ``SKIPPED`` in round
18's vocabulary, because the operator chose the smaller run. It is recorded, never
silently dropped, so a Quick transcript still shows every section it did not run.

Pure; no Qt.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Final

QUICK: Final[str] = "quick"
STANDARD: Final[str] = "standard"
FULL: Final[str] = "full"

#: Smallest first. A size includes every section declared at its position or
#: before it.
ORDER: Final[tuple[str, ...]] = (QUICK, STANDARD, FULL)

#: What a run is when nobody chose: every step runs, as before sizes existed. A
#: hand-driven console run and ``--run-script`` both get this.
DEFAULT: Final[str] = FULL

#: The one size whose result may be counted toward a version gate or a handshake
#: close (`docs/testing.md` §5B).
EVIDENCE: Final[str] = FULL

#: The pre-built test whose Full-size run is evidence (`uiscript/prebuilt.py`).
#: A run started from the Run tests screen names its test; a hand run in the
#: console names none, and is judged by its size alone, as before (TASKS R188).
FULL_TEST_NAME: Final[str] = "full"

#: The test names whose Full-size run counts: the Full test, and an unnamed run.
EVIDENCE_TESTS: Final[frozenset[str]] = frozenset({"", FULL_TEST_NAME})

#: The chooser's words for each size, in ORDER: its name and the question it
#: answers. Its length is NOT written here: the chooser asks the run estimate
#: (`uiscript/run_lengths.py`, TASKS R263), so the size question, the Run
#: tests list and the console's estimate say one figure.
QUESTIONS: Final[tuple[tuple[str, str, str], ...]] = (
    (QUICK, "Quick", "does it still work?"),
    (STANDARD, "Standard", "is a normal rip right?"),
    (FULL, "Full", "the only run that counts as evidence"),
)


def choices(lengths: Mapping[str, str]) -> tuple[tuple[str, str], ...]:
    """``(size, label)`` for the chooser: "Quick — about 10–15 min: does it…".

    ``lengths`` maps a size to its worked-out length; a size it lacks is labelled
    without one rather than with a figure typed here.
    """
    labels: list[tuple[str, str]] = []
    for size, name, question in QUESTIONS:
        length = lengths.get(size, "")
        labels.append(
            (
                size,
                f"{name} — {length}: {question}" if length else f"{name} — {question}",
            )
        )
    return tuple(labels)


#: The chooser's wording with no lengths, for a reader with no estimate to hand.
CHOICES: Final[tuple[tuple[str, str], ...]] = choices({})


def parse_size(text: str) -> str | None:
    """The size named by ``text`` (case-insensitive), or ``None`` if it names none."""
    value = text.strip().lower()
    return value if value in ORDER else None


def includes(chosen: str, declared: str | None) -> bool:
    """Does a ``chosen`` run include a step declared for size ``declared``?

    ``None`` (a step before any ``run-size`` line) is in every size: the parts of a
    script that set it up must run whichever size was picked. An unknown value on
    either side is treated as FULL, the conservative reading: an unknown ``chosen``
    runs everything, and an unknown ``declared`` runs only in a full run.
    """
    if declared is None:
        return True
    chosen_rank = ORDER.index(chosen) if chosen in ORDER else len(ORDER) - 1
    declared_rank = ORDER.index(declared) if declared in ORDER else len(ORDER) - 1
    return declared_rank <= chosen_rank


def counts_as_evidence(chosen: str, test_name: str = "") -> bool:
    """Only a Full run may be counted toward a version gate or a handshake close.

    And only of the Full test, or of a run that names no test (a hand run in the
    console, judged by its size as it always was). A Full-size run of the Quick
    check or of a combination ran every step it HAS, which is not the Full run.
    """
    return chosen == EVIDENCE and test_name in EVIDENCE_TESTS
