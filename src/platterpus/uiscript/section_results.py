"""A test run's results by section, and which sections a release needs to pass.

**Why** (TASKS R165). What a version needs is written in sections: no failure in
an ARCHIVAL one, while a failure in a UX one is recorded and blocks nothing
(`docs/testing.md`, *Acceptance severity*). A run's own files said neither, so
reading one meant finding each failed line's section, and that section's row in the
table, by hand, among some 1,700 steps.

**The severity is the table's, never this run's.** It is fixed for a section
before the section first runs, so that nobody decides after a failure whether it
mattered. The words below are the table's, copied for the program to read, and
``tests/test_section_results.py`` holds the two to each other in both directions.

**A section is known by its code AND its title.** The single tests use the same
codes for other sections, so a code alone would lend one's severity to another. The
titles are read from the packaged scripts; a section none of them has is "not
graded", which is neither a pass nor a failure.

:func:`section_results` reads the report's own JSON shapes, as
:mod:`~platterpus.uiscript.run_timing` does, so a filed run can be read back with it.
It treats them as outside input and never raises.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Final

from platterpus.uiscript.run_timing import section_of
from platterpus.uiscript.step_label import verb_of, without_label

log = logging.getLogger(__name__)

#: Bumped when a field of :meth:`SectionResults.as_dict` changes meaning.
SECTION_RESULTS_VERSION: Final[int] = 1

ARCHIVAL: Final[str] = "ARCHIVAL"
UX: Final[str] = "UX"

#: The Full acceptance run's sections, and the one-disc run's.
FULL_SEVERITY: Final[Mapping[str, str]] = {
    **dict.fromkeys(
        "A B C E E2 F G H H2 H3 I J J2 K1 K2 K3 K5 K6 K7 K8 K9 L N O P P2 P3 P4 R "
        "T1 T2 Z5 Z20 Z11 Z12 Z13".split(),
        ARCHIVAL,
    ),
    **dict.fromkeys(
        "D D2 I1 I2 I3 J3 K4 M P5 P6 S U U2 U3 V Q W1 W2 W3 T3 T4 T5 T6 Y1 Y2 Y3 Y4 "
        "Y5 Y6 Y7 X1 X2 X3 X4 X5 X6 X7 Y8 R1 R2 R3 R4 Z2 Z3 Z15 Z16 Z22 Z4 Z6 N2 N3 "
        "N6 N4 Z18 N5 Z7 Z8 Z19 Z14 Z17 Z21 Z9 X8".split(),
        UX,
    ),
}

#: The Unknown-disc acceptance test's, whose E, F and G are other sections.
UNKNOWN_DISC_SEVERITY: Final[Mapping[str, str]] = {
    **dict.fromkeys("A B E F G".split(), ARCHIVAL),
    **dict.fromkeys(["Q"], UX),
}

#: The packaged script each table is about; the titles are read from these.
GRADED_SCRIPTS: Final[tuple[tuple[str, Mapping[str, str]], ...]] = (
    ("fullacceptance.txt", FULL_SEVERITY),
    ("fullacceptanceonedisc.txt", FULL_SEVERITY),
    ("unknowndiscacceptance.txt", UNKNOWN_DISC_SEVERITY),
)

#: Steps that describe a section and test nothing: where only these ran, it did not run.
_DESCRIBING: Final[frozenset[str]] = frozenset({"log", "run-size", "tier", "needs"})

#: Where the steps before the first section are counted.
BEFORE: Final[str] = "before the first section"

#: The most line numbers one row prints; the count beside them is of all.
_MOST_LINES: Final[int] = 8


def section_heading(source: object) -> tuple[str, str] | None:
    """``(code, title)`` of a ``log --- X. title ---`` line, else ``None``."""
    code = section_of(source)
    if not code:
        return None
    body = without_label(source)[len("log --- ") :].strip("- ")
    return code, body.partition(".")[2].strip()


@lru_cache(maxsize=1)
def declared() -> Mapping[tuple[str, str], str]:
    """Every graded section's severity, by code and title. Never raises: a packaged
    script that cannot be read leaves its sections not graded, and is logged."""
    from platterpus.uiscript.find_script import packaged_scripts_dir
    from platterpus.uiscript.run_block import expand_run_blocks
    from platterpus.uiscript.script import parse

    found: dict[tuple[str, str], str] = {}
    for name, severities in GRADED_SCRIPTS:
        try:
            text = (packaged_scripts_dir() / name).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            log.warning("section results: %s cannot be read: %s", name, exc)
            continue
        for step in expand_run_blocks(parse(text)).steps:
            heading = section_heading(step.source)
            if heading is not None and heading[0] in severities:
                found.setdefault(heading, severities[heading[0]])
    return found


@dataclass
class SectionResult:
    """What one section's steps came to."""

    code: str
    title: str
    #: :data:`ARCHIVAL`, :data:`UX`, or ``None``: no table names this section.
    severity: str | None
    steps: int = 0
    passed: int = 0
    gathered: int = 0
    #: The script lines of the steps that failed, and of those that never ran
    #: because something before them stopped the run.
    failed_lines: list[int] = field(default_factory=list)
    prevented_lines: list[int] = field(default_factory=list)
    #: Steps left out on purpose (a smaller run size), or that this equipment cannot run.
    left_out: int = 0

    @property
    def verdict(self) -> str:
        """``failed``, ``unfinished``, ``passed``, or ``not_run``."""
        if self.failed_lines:
            return "failed"
        if self.prevented_lines:
            return "unfinished"
        return "passed" if self.passed or self.gathered else "not_run"

    def add(self, raw: Mapping[object, object], describing: bool) -> None:
        self.steps += 1
        outcome = raw.get("outcome")
        line = raw.get("line_no")
        number = line if isinstance(line, int) else 0
        declined = raw.get("declined_by_size") or raw.get("declined_by_census")
        if outcome in ("fail", "error"):
            self.failed_lines.append(number)
        elif outcome == "blocked" or (outcome == "skipped" and not declined):
            self.prevented_lines.append(number)
        elif outcome in ("skipped", "unreachable"):
            self.left_out += 1
        elif outcome == "pass" and not describing:
            self.passed += 1
        elif outcome == "info" and not describing:
            self.gathered += 1

    def as_dict(self) -> dict[str, object]:
        return {
            "section": self.code or None,
            "title": self.title,
            "severity": self.severity,
            "verdict": self.verdict,
            "steps": self.steps,
            "passed": self.passed,
            "gathered": self.gathered,
            "left_out": self.left_out,
            "failed_lines": list(self.failed_lines),
            "prevented_lines": list(self.prevented_lines),
        }


@dataclass(frozen=True)
class SectionResults:
    """Every section of one run, in the order it ran them."""

    rows: tuple[SectionResult, ...] = ()

    def of(self, severity: str | None) -> list[SectionResult]:
        return [row for row in self.rows if row.severity == severity]

    def as_dict(self) -> dict[str, object]:
        return {
            "version": SECTION_RESULTS_VERSION,
            "summary": self.sentence() or None,
            "sections": [row.as_dict() for row in self.rows],
        }

    def sentence(self) -> str:
        """The two counts in words; ``""`` for a run with no graded section."""
        said = [
            f"{words}: {_counts(self.of(severity))}"
            for severity, words in (
                (ARCHIVAL, "Sections a release must pass"),
                (UX, "Sections that are only recorded"),
            )
            if self.of(severity)
        ]
        return ". ".join(said) + "." if said else ""

    def table(self) -> list[str]:
        """The transcript's lines; ``[]`` for a run that has no sections."""
        if not any(row.code for row in self.rows):
            return []
        lines = ["RESULTS BY SECTION"]
        if self.sentence():
            lines.append(
                "(which sections a release must pass was decided before the run)"
            )
        for severity, title in (
            (ARCHIVAL, "A RELEASE MUST PASS THESE (archival)"),
            (UX, "THESE ARE ONLY RECORDED (interface and measurements)"),
            (None, "NOT GRADED (no severity was decided for these)"),
        ):
            rows = self.of(severity)
            if severity is None:
                # Steps before the first section are named only if they went wrong.
                rows = [r for r in rows if r.code or r.verdict != "passed"]
            if rows:
                lines.append(f"{title}: {_counts(rows)}")
                lines += _group_lines(rows)
        if {ARCHIVAL, UX} <= {r.severity for r in self.rows if r.failed_lines}:
            lines.append(
                "A failure that is only recorded still counts when its cause is that "
                "of one a release must pass."
            )
        return lines


def section_results(steps: Sequence[object]) -> SectionResults:
    """Group a report's step records by section and severity. Never raises.

    A section that a run repeats (a census, once per disc) is one row. So are a graded
    section's two headings (P3 and its control): the table grades the code once. A
    code nobody graded is told apart by its title too.
    """
    severities = declared()
    rows: dict[tuple[str, str], SectionResult] = {}
    code, title = "", BEFORE
    for raw in steps if isinstance(steps, Sequence) else ():
        if not isinstance(raw, Mapping):
            continue
        source = raw.get("source")
        code, title = section_heading(source) or (code, title)
        severity = severities.get((code, title))
        row = rows.setdefault(
            (code, "" if severity else title), SectionResult(code, title, severity)
        )
        row.add(raw, verb_of(source) in _DESCRIBING)
    return SectionResults(tuple(rows.values()))


def summary_of(report: object) -> str:
    """:meth:`SectionResults.sentence` of a run's report, or ``""``: the closing box
    and the bundle's manifest are handed a report they only describe."""
    results = getattr(report, "section_results", None)
    found = results() if callable(results) else None
    return found.sentence() if isinstance(found, SectionResults) else ""


def _counts(rows: list[SectionResult]) -> str:
    """``2 of 36 failed (F, K1), 1 not finished (N)``."""
    failed = [r.code or r.title for r in rows if r.verdict == "failed"]
    text = f"{len(failed)} of {len(rows)} failed"
    if failed:
        text += f" ({', '.join(failed)})"
    unfinished = [r.code or r.title for r in rows if r.verdict == "unfinished"]
    if unfinished:
        text += f", {len(unfinished)} not finished ({', '.join(unfinished)})"
    absent = sum(r.verdict == "not_run" for r in rows)
    if absent:
        text += f", {absent} not run"
    return text


def _lines_text(numbers: list[int]) -> str:
    shown = ", ".join(f"L{n}" for n in numbers[:_MOST_LINES])
    more = len(numbers) - _MOST_LINES
    return shown + (f" and {more} more" if more > 0 else "")


def _group_lines(rows: list[SectionResult]) -> list[str]:
    """What went wrong, one line each; then the rest, by code."""
    lines: list[str] = []
    for row in rows:
        name = f"{row.code}. {row.title}".lstrip(". ")  # no code before the first
        if row.verdict == "failed":
            lines.append(
                f"  ✖ {name}: {len(row.failed_lines)} of {row.steps} step(s) "
                f"failed ({_lines_text(row.failed_lines)})"
            )
        elif row.verdict == "unfinished":
            lines.append(
                f"  ⚠ {name}: not finished, {len(row.prevented_lines)} of "
                f"{row.steps} step(s) never ran ({_lines_text(row.prevented_lines)})"
            )
    for verdict, words in (("passed", "✓ passed"), ("not_run", "- not run")):
        named = [row.code or row.title for row in rows if row.verdict == verdict]
        if named:
            lines.append(f"  {words}: {', '.join(named)}")
    return lines
