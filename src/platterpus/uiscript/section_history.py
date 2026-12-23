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

**Before this machine has run a section**, the one filed measurement stands in
(:data:`SEEDS`): section R at 2.6 times the model, the middle of 4 to 5 hours
over 1.5 to 2. It applies only to that section by that title, and the first
real run of R on this machine replaces it.

**Only in the run's own estimate**, which prices rips at THIS drive's measured
speed, as the run of 2026-12-10 did (its 1.5 to 2 h), and in the Run tests list
when it is priced at that same speed (TASKS R413). With no speed of the drive's
own, the list prices every test at the speed the rig's drive model was first
measured at (``run_lengths``, about 1x), where R's model figure is already about
5 hours, so a factor learned against the drive's own speed would overshoot
there; that list takes none.

Pure except :func:`read_lines` and :func:`append_line`, which read and append
one small local file (never raise).
"""

from __future__ import annotations

import json
import logging
import statistics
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


#: The filed measurement, until this machine has its own (the module docstring):
#: section R of the one-disc Full acceptance run of 2026-12-10, 4 to 5 h against
#: an estimate of 1.5 to 2 h, so 4.5 / 1.75, about 2.6 times the model.
SEEDS: Final[dict[SectionKey, float]] = {
    SectionKey("R", "five default whole-disc rips in a row"): 2.6,
}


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


def factors_for(
    steps: Sequence[Step], history: Sequence[Mapping[str, object]] = ()
) -> dict[str, float]:
    """``{section code: factor}`` for the sections of ``steps``. Never raises.

    The learned factor (the median of the section's last :data:`RUNS_READ`
    ratios in ``history``, newest last) where there is one, else the seed; a
    section with neither gets no entry (a factor of 1).
    """
    out: dict[str, float] = {}
    try:
        for key in section_keys(steps):
            ratios: list[float] = []
            for line in history:
                rows = line.get("sections")
                if not isinstance(rows, list):
                    continue
                for row in rows:
                    if not isinstance(row, Mapping):
                        continue
                    ratio = row.get("ratio")
                    if (
                        row.get("code") == key.code
                        and row.get("title") == key.title
                        and isinstance(ratio, int | float)
                        and not isinstance(ratio, bool)
                        and ratio > 0
                    ):
                        ratios.append(float(ratio))
            if ratios:
                out[key.code] = _clamped(statistics.median(ratios[-RUNS_READ:]))
            elif key in SEEDS:
                out[key.code] = _clamped(SEEDS[key])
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
    :data:`MIN_SECONDS` in either, adds nothing. Pure; never raises.
    """
    rows: list[dict[str, object]] = []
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
        rows.append(
            {
                "code": key.code,
                "title": key.title,
                "ratio": round(actual / model, 3),
                "model_s": round(model, 1),
                "actual_s": round(actual, 1),
            }
        )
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
        model = {
            s.name: s.seconds / s.factor
            for s in figure.sections
            if not s.uncounted and not s.waits_on_a_person and s.factor > 0
        }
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
