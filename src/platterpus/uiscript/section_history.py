"""Real section times fed back into the run estimate (R355's quick fix, 2026-12-14).

**Why** (the owner's list for 0.7.137, *"the Run tests time estimate fed from
real section times"*). The estimate prices each rip from the drive's measured
speed (``rip_estimate``), and that model is the album pass's: on the one-disc
Full acceptance run of 2026-12-10 section R, five default whole-disc rips, took
4 to 5 hours against an estimate of 1.5 to 2. The difference is what a default
rip does after its album pass: the tracks AccurateRip does not verify (on the
reference disc, tracks 3 and 5, the fork's HW-25) are read again and chased up
to sixteen reads each, and the post-rip checks run. Which tracks those are is
not known before the rip, so no per-rip figure can price it; what a section
took last time can.

**How.** At the end of every run (``runner._persist``) each section that ran
and had a figure is recorded as the ratio of what it took to what the MODEL
said, before any correction (so a correction never feeds on itself), in
``run-section-times.jsonl`` in the app's data folder, beside the drive-speed
history. The next estimate multiplies each section's figure by the median of
its last :data:`RUNS_READ` ratios, clamped to :data:`FACTOR_FLOOR` to
:data:`FACTOR_CEILING`, and says so in the log. A section is matched by its
code AND its title, because the single tests reuse the Full run's codes for
other work (Drive mode's C is not the Full run's C).

**Before this machine has run a section**, the test rig's own runs stand in
(:data:`SEEDS`): the median of what its five runs took over the model, for the
four long sections that took well over it. Each applies only to its section by its title, and the first real run of it on
this machine replaces it. That is also the state after the app's data folder has
been cleared, which is what the run of 2026-12-23 met.

**Used wherever a test is timed**: the run's own estimate and the Run tests list
(TASKS R194, R413). Until 2026-12-24 the list left them out when it used the
rig's speed, because that speed was then three times too slow and already made
up for them; it no longer is.

Pure except :func:`read_lines` and :func:`append_line`, which read and append
one small local file (never raise).
"""

from __future__ import annotations

import json
import logging
import statistics
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final

from platterpus.uiscript.script import Step

if TYPE_CHECKING:
    from platterpus.uiscript.report import RunReport
    from platterpus.uiscript.run_estimate import RunEstimate

log = logging.getLogger(__name__)

#: The history's file name, in the app's data folder (``paths.LOG_DIR``).
HISTORY_FILE_NAME: Final[str] = "run-section-times.jsonl"

#: How many of a section's most recent runs its factor is the median of.
RUNS_READ: Final[int] = 5

#: The factor's bounds. A section that took a twentieth of its figure, or
#: twenty times it, is a run that ended early or a disc that hung, not a model
#: to learn from; the bounds keep one such run from moving every later estimate.
FACTOR_FLOOR: Final[float] = 0.5
FACTOR_CEILING: Final[float] = 5.0

#: The least a section's model figure and its actual time must be for its ratio
#: to be kept: a ratio of two seconds' noise is not a measurement.
MIN_SECONDS: Final[float] = 60.0

#: The most lines read back from the history (it is appended to on every run).
MAX_LINES: Final[int] = 400


@dataclass(frozen=True)
class SectionKey:
    """A section as the history knows it: its code and its title."""

    code: str
    title: str


#: The test rig's own ratios, until this machine has its own (the module
#: docstring): each the median over the rig's five runs of 2026-12-16 to
#: 2026-12-23, of what the section took over the model. These four are the long
#: sections (15 minutes of model or more) that took at least 1.4 times it, and
#: each re-reads the reference disc's hard tracks. Worked out again by
#: `tests/test_section_times_fed_back.py` from the filed histories.
SEEDS: Final[dict[SectionKey, float]] = {
    SectionKey(
        "F", "the main event: full-disc rip, all tracks, every post-rip check on"
    ): 2.23,
    SectionKey(
        "N", "T1: uniform secure re-read, WHOLE DISC, so the counters actually move"
    ): 1.51,
    SectionKey("R", "five default whole-disc rips in a row"): 2.27,
    SectionKey(
        "Z9",
        "Read-speed cap J: BY HAND: close this console while the rip reads (PP-13)",
    ): 2.57,
}

#: The sections that do one of those four's work under another heading, by how
#: the heading ends: most are a single test's, one is the Full run's damaged
#: disc's. Without this the Repeat rips test was listed at under half of what
#: the same five rips take in the Full acceptance run (TASKS R194).
SAME_WORK: Final[dict[str, str]] = {
    "one default whole-disc rip": "R",
    "the rip: every track, read at least twice": "N",
    "BY HAND: close this console while the rip reads (PP-13)": "Z9",
}


def stand_in_key(key: SectionKey) -> SectionKey | None:
    """The section of :data:`SEEDS` whose time ``key`` can be judged by, if any.

    Itself, or the one that does the same work (:data:`SAME_WORK`).
    """
    if key in SEEDS:
        return key
    heading = key.title or key.code
    code = next((c for end, c in SAME_WORK.items() if heading.endswith(end)), None)
    return next((seed for seed in SEEDS if seed.code == code), None)


def section_keys(steps: Sequence[Step]) -> list[SectionKey]:
    """Every section header in ``steps``, in order. Pure; never raises."""
    keys: list[SectionKey] = []
    for step in steps:
        if step.verb != "log":
            continue
        text = step.joined()
        if not text.startswith("--- "):
            continue
        code, _, rest = text.strip("- ").partition(".")
        keys.append(SectionKey(code.strip(), rest.strip(" -").strip()))
    return keys


def _clamped(value: float) -> float:
    return min(FACTOR_CEILING, max(FACTOR_FLOOR, value))


def _ratios(
    history: Sequence[Mapping[str, object]], key: SectionKey, parts: int = 1
) -> list[float]:
    """Each run's ratio for ``key``'s section, oldest first.

    ``parts`` is how many headings of the script share its code. A row kept for
    another number of them is not of the same work: until 2026-12-28 a shared
    code's row held both sections' time over ONE's figure (TASKS R467), and it
    names no ``parts``, so it is passed over.
    """
    ratios: list[float] = []
    for line in history:
        rows = line.get("sections")
        for row in rows if isinstance(rows, list) else ():
            if not isinstance(row, Mapping):
                continue
            ratio = row.get("ratio")
            if (
                row.get("code") == key.code
                and row.get("title") == key.title
                and row.get("parts", 1) == parts
                and isinstance(ratio, int | float)
                and not isinstance(ratio, bool)
                and ratio > 0
            ):
                ratios.append(float(ratio))
    return ratios


def factors_for(
    steps: Sequence[Step], history: Sequence[Mapping[str, object]] = ()
) -> dict[str, float]:
    """``{section code: factor}`` for the sections of ``steps``. Never raises.

    The learned factor (the median of the section's last :data:`RUNS_READ`
    ratios in ``history``, newest last) where there is one, else that of the
    Full run's section that does the same work (:data:`SAME_WORK`), else the
    seed; a section with none gets no entry (a factor of 1).
    """
    out: dict[str, float] = {}
    try:
        keys = section_keys(steps)
        parts = Counter(key.code for key in keys)
        for key in keys:
            stand_in = stand_in_key(key)
            ratios = _ratios(history, key, parts[key.code])
            if not ratios and stand_in is not None:
                ratios = _ratios(history, stand_in)
            if ratios:
                out[key.code] = _clamped(statistics.median(ratios[-RUNS_READ:]))
            elif stand_in is not None:
                out[key.code] = _clamped(SEEDS[stand_in])
    except Exception:  # noqa: BLE001 — an estimate must never stop a run
        log.exception("could not read the run's learned section factors")
    return out


def history_rows(
    keys: Sequence[SectionKey],
    model_s: Mapping[str, float],
    actual_s: Mapping[str, float],
) -> list[dict[str, object]]:
    """The rows one run adds: each section's actual time over its model figure.

    ``model_s`` is each section's figure BEFORE any factor; ``actual_s`` what it
    took, without a person's time. A section missing either, or under
    :data:`MIN_SECONDS` in either, adds nothing. Both are by code, so sections
    that share one make one row, which says how many (``parts``). Pure; never
    raises.
    """
    rows: list[dict[str, object]] = []
    parts = Counter(key.code for key in keys)
    seen: set[str] = set()
    for key in keys:
        if key.code in seen:
            continue
        seen.add(key.code)
        model = model_s.get(key.code)
        actual = actual_s.get(key.code)
        if model is None or actual is None:
            continue
        if model < MIN_SECONDS or actual < MIN_SECONDS:
            continue
        row: dict[str, object] = {
            "code": key.code,
            "title": key.title,
            "ratio": round(actual / model, 3),
            "model_s": round(model, 1),
            "actual_s": round(actual, 1),
        }
        if parts[key.code] > 1:
            row["parts"] = parts[key.code]
        rows.append(row)
    return rows


def read_lines(path: Path) -> list[dict[str, object]]:
    """The history's last :data:`MAX_LINES` lines, oldest first. Never raises."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return []
    out: list[dict[str, object]] = []
    for raw in text.splitlines()[-MAX_LINES:]:
        try:
            loaded = json.loads(raw)
        except ValueError:
            continue
        if isinstance(loaded, dict):
            out.append(loaded)
    return out


def append_line(path: Path, line: Mapping[str, object]) -> bool:
    """Append one run's line; True when written. Never raises."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(dict(line), sort_keys=True) + "\n")
        return True
    except (OSError, TypeError, ValueError) as exc:
        log.warning("could not record this run's section times in %s: %r", path, exc)
        return False


def history_path() -> Path:
    """Where the history lives: the app's data folder."""
    from platterpus import paths

    return paths.LOG_DIR / HISTORY_FILE_NAME


def _model_by_code(figure: RunEstimate) -> dict[str, float]:
    """Each section code's figure before any factor, over every section with it.

    The actual times are added up by code, so the figures are too: section P3 is
    two sections, and both their times over the second's figure alone made a run
    of 3 minutes be estimated at 11 to 17 (the owner's run of 2026-12-27, TASKS
    R467). A code with a part that has no whole figure, or that waits on a
    person, has none.
    """
    model: dict[str, float] = {}
    left_out: set[str] = set()
    for s in figure.sections:
        if s.uncounted or s.waits_on_a_person or s.factor <= 0:
            left_out.add(s.name)
            continue
        model[s.name] = model.get(s.name, 0.0) + s.seconds / s.factor
    return {code: value for code, value in model.items() if code not in left_out}


def record_run(
    figure: RunEstimate | None,
    report: RunReport,
    steps: Sequence[Step],
    run_size: str,
    path: Path | None = None,
) -> int:
    """Append one finished run's section times; how many were kept. Never raises.

    ``figure`` is the run's estimate (the one after ``run-estimate``, with the
    disc known). Each section that ran to its end, had a whole figure and waited
    on nobody is kept as what it took over the MODEL's figure (its seconds over
    the factor it carried), so a correction never feeds on itself. The section
    a run ended early in is left out: it did not finish. A census's sections
    wait on a person, and how long they take is how many discs there are.
    """
    if figure is None:
        return 0
    try:
        from datetime import UTC, datetime

        from platterpus.uiscript import run_timing

        actuals = run_timing.section_actuals([step.as_dict() for step in report.steps])
        ran = [a for a in actuals if a.ran]
        if report.ended_reason and ran:
            ran = ran[:-1]
        actual = {a.name: a.run_s for a in ran}
        model = _model_by_code(figure)
        rows = history_rows(section_keys(steps), model, actual)
        if not rows:
            return 0
        written = append_line(
            path if path is not None else history_path(),
            {
                "recorded_at": datetime.now(UTC).isoformat(timespec="seconds"),
                "test": report.test_name,
                "run_size": run_size,
                "sections": rows,
            },
        )
        if written:
            log.info("recorded %d section time(s) for the next estimate", len(rows))
        return len(rows) if written else 0
    except Exception:  # noqa: BLE001 — recording a time must never stop a save
        log.exception("could not record this run's section times")
        return 0
