"""A test run's time, recorded per section and set against its estimate (TASKS R263).

**Why** (the owner, 2026-12-04: *"we need to record timing for all our tests
when we run them otherwise, to at least compare to the estimate"*). Each step
already carried its own ``elapsed_s``, but the run's estimate was one sentence,
nothing added the steps up by section, and nothing set what a run took against
what it was estimated at. The per-section figures the estimate rests on
(``run_estimate.MEASURED_OTHER_S``) were copied by hand from one filed run.

**What this records**, for every run, pre-built or typed, Full or single, and
one that stopped early:

* the estimate as numbers, per section (:func:`estimate_block`): its low and
  high seconds, or "not counted" with the reason; a later ``run-estimate`` step
  adds another, stamped with its line;
* what each section took (:func:`section_actuals`): its wall-clock start and
  end (UTC), the sum of its steps' time, and the time spent waiting on a person
  (a disc change, ``swap-disc``) counted apart, so a slow swap is not read as a
  slow drive; a section none of whose steps ran says so, and is never 0 s;
* the comparison (:func:`compare`): per section, estimated, actual, actual over
  estimate and inside the range or not, and one line for the whole run
  ("Estimated 5 h 10 min – 7 h 40 min; took 6 h 2 min (inside), plus 14 min of
  your disc changes").

:func:`compare` reads the report's own JSON shapes, the same way a filed
bundle is read back (``scripts/refresh_run_estimate.py``), so it treats them as
external input: pure, and **never raises** (a hypothesis property holds that).
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Final

from platterpus.time_left import span_text
from platterpus.uiscript.step_label import verb_of, without_label

#: Bumped when a field below changes meaning; a reader checks it before it reads.
TIMING_VERSION: Final[int] = 1

#: Verbs whose time is a person's, not the drive's or the app's.
PERSON_VERBS: Final[frozenset[str]] = frozenset({"swap-disc", "next-disc"})

#: Outcomes of a step that did not run (declined, prevented, cannot run here).
NOT_RUN: Final[frozenset[str]] = frozenset({"skipped", "blocked", "unreachable"})

#: How far a whole test run falls from its estimate's main figure, as multiples
#: of it: a run is many rips, so its error is smaller than one rip's
#: (``rip_estimate.OWN_SPREAD``). The four one-disc Full acceptance runs the rig
#: finished from 2026-12-10 to 2026-12-23 took 0.91 to 1.05 times what the
#: estimate gives for them now (``tests/test_uiscript_run_estimate.py``). Here,
#: and imported by the estimate, so this module reads a filed bundle with
#: nothing but the standard library and `time_left`.
SPREAD_LOW: Final[float] = 0.8
SPREAD_HIGH: Final[float] = 1.2


def section_of(source: object) -> str | None:
    """The section code a ``log --- X. title ---`` line opens, else None.

    With or without its run's label: ``[disc3] log --- Z8. … ---`` opens Z8.
    """
    text = without_label(source)
    if not text.startswith("log --- "):
        return None
    return text[len("log --- ") :].strip("- ").split(".", 1)[0].strip()


def _num(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) else None


def _when(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


@dataclass(frozen=True)
class SectionActual:
    """What one section took, from its recorded steps."""

    name: str
    ran: bool
    started_at: str = ""
    ended_at: str = ""
    run_s: float = 0.0
    person_s: float = 0.0
    steps: int = 0

    def as_dict(self) -> dict[str, object]:
        if not self.ran:
            return {"section": self.name, "ran": False, "steps": self.steps}
        return {
            "section": self.name,
            "ran": True,
            "started_at": self.started_at or None,
            "ended_at": self.ended_at or None,
            "run_s": round(self.run_s, 1),
            "person_s": round(self.person_s, 1),
            "steps": self.steps,
        }


@dataclass
class _Acc:
    """One section's running tally while the steps are read."""

    ran: bool = False
    run_s: float = 0.0
    person_s: float = 0.0
    steps: int = 0
    start: datetime | None = None
    end: datetime | None = None

    def add(self, raw: Mapping[object, object], source: object) -> None:
        elapsed = max(0.0, _num(raw.get("elapsed_s")) or 0.0)
        self.ran = True
        if verb_of(source) in PERSON_VERBS:
            self.person_s += elapsed
        else:
            self.run_s += elapsed
        ended = _when(raw.get("ended_at"))
        if ended is None:
            return
        began = ended - timedelta(seconds=elapsed)
        if self.start is None or began < self.start:
            self.start = began
        if self.end is None or ended > self.end:
            self.end = ended


def section_actuals(steps: Sequence[object]) -> list[SectionActual]:
    """Each section's actual time, from the report's step dicts. Never raises.

    A section that repeats (a census, once per disc) is one row, its runs added.
    A step that did not run (declined, prevented, cannot run here) adds nothing,
    so a section of only those says it did not run.
    """
    accs: dict[str, _Acc] = {}
    current = ""
    for raw in steps if isinstance(steps, Sequence) else ():
        if not isinstance(raw, Mapping):
            continue
        source = raw.get("source")
        opened = section_of(source)
        if opened is not None:
            current = opened
        acc = accs.setdefault(current, _Acc())
        acc.steps += 1
        if opened is None and raw.get("outcome") not in NOT_RUN:
            acc.add(raw, source)
    out: list[SectionActual] = []
    for name, acc in accs.items():
        try:
            started = acc.start.isoformat(timespec="seconds") if acc.start else ""
            ended = acc.end.isoformat(timespec="seconds") if acc.end else ""
        except (ValueError, OverflowError):
            started = ended = ""
        out.append(
            SectionActual(
                name, acc.ran, started, ended, acc.run_s, acc.person_s, acc.steps
            )
        )
    return out


def estimate_block(
    sections: Sequence[tuple[str, float, str]],
    *,
    line: int,
    sentence: str,
    spread: tuple[float, float] = (SPREAD_LOW, SPREAD_HIGH),
) -> dict[str, object]:
    """The estimate as numbers: ``(section, main figure s, reason not counted)``.

    ``line`` is the step it came from (0: the run's start). A section with a
    reason was left out of the figure in part, and says so. ``spread`` is the
    whole estimate's (``run_estimate.spread``), so the sections add up to the
    range its sentence gave.
    """
    rows: list[dict[str, object]] = []
    for name, seconds, reason in sections:
        row: dict[str, object] = {
            "section": name,
            "low_s": round(seconds * spread[0], 1),
            "high_s": round(seconds * spread[1], 1),
        }
        if reason:
            row["not_counted"] = reason
        rows.append(row)
    return {"from_line": line, "sentence": sentence, "sections": rows}


@dataclass(frozen=True)
class Row:
    """One section of the comparison."""

    name: str
    low_s: float | None
    high_s: float | None
    actual: SectionActual | None
    not_counted: str = ""

    @property
    def ratio(self) -> float | None:
        """Actual over the estimate's middle, or None when either is missing."""
        if self.actual is None or not self.actual.ran:
            return None
        if self.low_s is None or self.high_s is None:
            return None
        middle = (self.low_s + self.high_s) / 2
        return self.actual.run_s / middle if middle > 0 else None

    @property
    def inside(self) -> bool | None:
        """Inside the estimate's range; None when it cannot be said."""
        if self.actual is None or not self.actual.ran or self.not_counted:
            return None
        if self.low_s is None or self.high_s is None:
            return None
        return self.low_s <= self.actual.run_s <= self.high_s


@dataclass(frozen=True)
class Comparison:
    """The run's time against its estimate."""

    rows: tuple[Row, ...] = ()
    low_s: float | None = None
    high_s: float | None = None
    run_s: float = 0.0
    person_s: float = 0.0
    ran: bool = False
    problems: tuple[str, ...] = field(default_factory=tuple)
    #: Estimated sections that did not run, left out of the whole-run figure.
    not_run: int = 0

    def summary(self) -> str:
        """The whole-run line, e.g. "Estimated 5–7 h; took 6 h (inside), plus …"."""
        took = (
            span_text(self.run_s, self.run_s) if self.run_s >= 1 else "under a second"
        )
        if not self.ran:
            said = "No step ran, so there is no time to compare."
        elif self.low_s is None or self.high_s is None:
            said = f"No estimate was recorded; took {took}."
        else:
            inside = self.low_s <= self.run_s <= self.high_s
            verdict = (
                "inside" if inside else ("under" if self.run_s < self.low_s else "over")
            )
            said = f"Estimated {span_text(self.low_s, self.high_s)}; took {took} ({verdict})"
            if self.not_run:
                said += (
                    f", for the sections that ran ({self.not_run} estimated "
                    "section(s) did not)"
                )
        if self.person_s >= 1:
            said = (
                said.rstrip(".")
                + f", plus {span_text(self.person_s, self.person_s)} of your disc changes"
            )
        return said if said.endswith(".") else said + "."

    def as_dict(self) -> dict[str, object]:
        return {
            "timing_version": TIMING_VERSION,
            "summary": self.summary(),
            "estimated_low_s": None if self.low_s is None else round(self.low_s, 1),
            "estimated_high_s": None if self.high_s is None else round(self.high_s, 1),
            "run_s": round(self.run_s, 1),
            "person_s": round(self.person_s, 1),
            "sections": [
                {
                    "section": row.name,
                    "estimated_low_s": row.low_s,
                    "estimated_high_s": row.high_s,
                    "not_counted": row.not_counted or None,
                    "actual": row.actual.as_dict() if row.actual else None,
                    "ratio": None if row.ratio is None else round(row.ratio, 2),
                    "inside": row.inside,
                }
                for row in self.rows
            ],
            "problems": list(self.problems),
        }

    def table(self) -> list[str]:
        """The comparison as plain-text rows for the transcript."""
        lines = ["TIMING (estimate against what each section took):", self.summary()]
        lines.append(
            "  section   estimated            actual        actual/est  inside?"
        )
        for row in self.rows:
            est = (
                span_text(row.low_s, row.high_s)
                if row.low_s is not None and row.high_s is not None
                else "none"
            )
            if row.not_counted:
                est += " (part not counted)"
            if row.actual is None or not row.actual.ran:
                actual = "did not run"
            else:
                actual = (
                    span_text(row.actual.run_s, row.actual.run_s)
                    if row.actual.run_s >= 1
                    else "0 s"
                )
                if row.actual.person_s >= 1:
                    actual += f" + {span_text(row.actual.person_s, row.actual.person_s)} yours"
            ratio = "—" if row.ratio is None else f"{row.ratio:.2f}"
            inside = {True: "yes", False: "NO", None: "—"}[row.inside]
            lines.append(
                f"  {row.name or '(start)':<8}  {est:<20} {actual:<13} {ratio:<10}  {inside}"
            )
        return lines


def compare(estimate: object, steps: object) -> Comparison:
    """Set a run's recorded steps against its recorded estimate. Never raises.

    ``estimate`` is one :func:`estimate_block` dict (or anything, read
    defensively); ``steps`` is the report's list of step dicts.
    """
    try:
        return _compare(estimate, steps)
    except Exception as exc:  # noqa: BLE001 — a filed bundle is external input
        return Comparison(problems=(f"the timing could not be compared: {exc!r}",))


def _compare(estimate: object, steps: object) -> Comparison:
    actuals = section_actuals(steps if isinstance(steps, Sequence) else ())
    by_name = {a.name: a for a in actuals}
    rows: list[Row] = []
    seen: set[str] = set()
    low_total = high_total = 0.0
    any_estimate = False
    skipped = 0
    problems: list[str] = []
    raw_rows = estimate.get("sections") if isinstance(estimate, Mapping) else None
    for raw in raw_rows if isinstance(raw_rows, Sequence) else ():
        if not isinstance(raw, Mapping):
            problems.append("an estimate row was not a mapping")
            continue
        name = raw.get("section")
        name = name if isinstance(name, str) else ""
        low, high = _num(raw.get("low_s")), _num(raw.get("high_s"))
        reason = raw.get("not_counted")
        if name in seen:
            continue
        seen.add(name)
        actual = by_name.get(name)
        if low is not None and high is not None:
            any_estimate = True
            # The whole-run figure is the estimate of the sections that RAN: a
            # run that stopped early is not "under" for the part it never did.
            if actual is not None and actual.ran:
                low_total += low
                high_total += high
            else:
                skipped += 1
        rows.append(
            Row(
                name,
                low,
                high,
                by_name.get(name),
                reason if isinstance(reason, str) else "",
            )
        )
    for actual in actuals:
        if actual.name not in seen:
            rows.append(Row(actual.name, None, None, actual))
    return Comparison(
        tuple(rows),
        low_total if any_estimate else None,
        high_total if any_estimate else None,
        sum(a.run_s for a in actuals),
        sum(a.person_s for a in actuals),
        any(a.ran for a in actuals),
        tuple(problems),
        skipped,
    )
