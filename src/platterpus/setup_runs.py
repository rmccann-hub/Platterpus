"""How long each run of setup took, kept so a test run can say it (TASKS R292, R293).

**Why this exists.** The app, the README and the guide say first-run setup takes
"up to twenty minutes"; the test plan said "~20–40 min"; nobody had measured it
(TASKS R293, gap G20). The setup window counts the time while it runs and logged
the total once, as a line in the app log, which rotates and which nobody should
have to search. The owner's uninstall-and-reinstall procedure (TASKS R292,
`docs/test-plan.md` Part A) times a real first run, so the figure has to come out
of the machine by itself: the setup window adds one line here when a run ends,
and the Full acceptance run's section S reads the newest back into its
transcript (`expect-installed setup`), whichever launch the setup was in.

**What a line says.** When the run ended (UTC), how long it took, and how it
ended: ``installed`` (it ran at least one step), ``already set up`` (every step
was already done, so the time is not a first run's), or ``stopped at <step>``.
Only an ``installed`` run is a first-run time; the description says so.

A JSON line per run in the app's data folder, beside the drive-speed history,
the newest :data:`HISTORY_LIMIT` kept. Pure but for that one small file; every
function returns, none raises.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

from platterpus.deps.step_engine import StepResult, StepStatus

log = logging.getLogger(__name__)

#: How long the app says setup, or a build of cyanrip, takes: the one wording, so no
#: two places differ. Four of them said "a few minutes" for the same wait that two
#: others called twenty (TASKS R518).
HOW_LONG: Final[str] = "up to twenty minutes"

#: The file's name in the app's data folder (``paths.LOG_DIR``).
HISTORY_FILE_NAME: Final[str] = "setup-runs.jsonl"

#: How many runs are kept. Setup runs a handful of times in a machine's life.
HISTORY_LIMIT: Final[int] = 20

#: Which window ran: first-run setup (and Run setup again), or a cyanrip build
#: installed through the same engine (Change cyanrip build…, an update). Only a
#: setup run answers R293; an update's time is kept but not reported as one.
SETUP_KIND: Final[str] = "setup"
UPDATE_KIND: Final[str] = "ripper update"

#: How a run ended. Only ``installed`` timed a real install.
INSTALLED: Final[str] = "installed"
ALREADY: Final[str] = "already set up"
STOPPED: Final[str] = "stopped at"


@dataclass(frozen=True)
class SetupRun:
    """One run of setup: when it ended, how long it took, how it ended."""

    ended_utc: str
    took_s: float
    outcome: str
    kind: str = SETUP_KIND


def history_path() -> Path:
    """Where the runs are kept: the app's data folder."""
    from platterpus import paths

    return paths.LOG_DIR / HISTORY_FILE_NAME


def outcome_of(results: Sequence[StepResult]) -> str:
    """How a run ended, from its steps' results."""
    failed = [r for r in results if r.status is StepStatus.FAILED]
    if failed:
        return f"{STOPPED} {failed[0].title}"
    if results and all(r.status is StepStatus.DONE for r in results):
        return ALREADY
    return INSTALLED


def format_took(seconds: float) -> str:
    """``14 min 32 s``, or ``1 h 3 min`` past an hour."""
    whole = max(0, round(seconds))
    hours, rest = divmod(whole, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours} h {minutes} min"
    return f"{minutes} min {secs} s"


def to_json(run: SetupRun) -> str:
    return json.dumps(
        {
            "ended_utc": run.ended_utc,
            "took_s": run.took_s,
            "outcome": run.outcome,
            "kind": run.kind,
        },
        sort_keys=True,
    )


def from_json(line: str) -> SetupRun | None:
    """One line back, or ``None`` for a line that is not one. Never raises."""
    try:
        data = json.loads(line)
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    ended, took, outcome = (
        data.get("ended_utc"),
        data.get("took_s"),
        data.get("outcome"),
    )
    kind = data.get("kind", SETUP_KIND)
    if not isinstance(ended, str) or not isinstance(outcome, str):
        return None
    if not isinstance(kind, str):
        return None
    if isinstance(took, bool) or not isinstance(took, int | float) or took < 0:
        return None
    return SetupRun(ended, float(took), outcome, kind)


def load(path: Path) -> list[SetupRun]:
    """Every run the file holds, oldest first; ``[]`` if none. Never raises."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return []
    return [run for run in (from_json(line) for line in lines) if run is not None]


def record(
    path: Path,
    took_s: float,
    results: Sequence[StepResult],
    *,
    kind: str = SETUP_KIND,
    now: datetime | None = None,
) -> SetupRun | None:
    """Add one run to the file; return it, or ``None`` if it could not be written.

    A failure to write is logged, never raised: a setup that worked must not be
    reported as broken because its timing could not be kept.
    """
    ended = (now or datetime.now(UTC)).strftime("%Y-%m-%dT%H:%M:%SZ")
    run = SetupRun(ended, round(max(0.0, took_s), 1), outcome_of(results), kind)
    try:
        kept = [*load(path), run][-HISTORY_LIMIT:]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(to_json(r) + "\n" for r in kept), encoding="utf-8")
    except OSError as exc:
        log.warning("setup runs: could not record this run in %s: %s", path, exc)
        return None
    log.info(
        "setup runs: recorded a %s run of %s (%s, ended %s)",
        run.kind,
        format_took(run.took_s),
        run.outcome,
        run.ended_utc,
    )
    return run


def describe(runs: Sequence[SetupRun]) -> str:
    """The newest SETUP run in words, for a transcript; says when there is none.

    A cyanrip build installed through the same window (an update) is not a
    setup: it is left out, and counted, so a build installed after setup cannot
    stand in for setup's time.
    """
    setups = [run for run in runs if run.kind == SETUP_KIND]
    others = len(runs) - len(setups)
    if not setups:
        return (
            "not determined: no run of setup has been recorded on this machine "
            f"(none in {HISTORY_FILE_NAME}; setup records each run from this "
            f"version on; {others} cyanrip build install(s) recorded)"
        )
    last = setups[-1]
    took = format_took(last.took_s)
    if last.outcome == INSTALLED:
        what = f"took {took}: a run that installed, so a first-run time"
    elif last.outcome == ALREADY:
        what = f"took {took}, but everything was already set up: not a first-run time"
    else:
        what = f"took {took} and {last.outcome}: not a first-run time"
    return (
        f"the last setup ended {last.ended_utc} and {what} ({len(setups)} setup "
        f"run(s) recorded; {others} cyanrip build install(s) not counted)"
    )
