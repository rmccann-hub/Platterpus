"""The acceptance run's estimate, read from the live window, and its verb (D6).

The model is :mod:`platterpus.uiscript.run_estimate`, pure. This module reads
what it needs from the window (the settings in force, the track table's lengths,
the drive's measured reading speed) and gives it two callers: the runner, which
logs and shows the estimate when a run starts, and the ``run-estimate`` verb,
which records it again from where it stands. The full script puts that verb right
after section E, because a run usually starts before the disc is identified, and
until then no track has a length.

A mixin :class:`~platterpus.uiscript.runner.ScriptRunner` inherits, like the other
``*_verbs`` modules. Nothing here blocks: it reads attributes and walks the
script's steps once.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Iterable, Sequence
from typing import TYPE_CHECKING

from platterpus.config import Config
from platterpus.time_left import Pacer, TimeLeft, line_now
from platterpus.uiscript import (
    run_lengths,
    run_progress,
    run_timing,
    section_history,
    step_costs,
)
from platterpus.uiscript.report import Outcome, RunReport
from platterpus.uiscript.run_estimate import (
    RunEstimate,
    describe,
    detail,
    estimate_run,
    spread,
)

if TYPE_CHECKING:
    from PySide6.QtWidgets import QWidget

    from platterpus.uiscript.script import Step

log = logging.getLogger(__name__)


def track_lengths_from(tracks: Iterable[object]) -> dict[int, float]:
    """``{track number: seconds}`` from the track table's rows, where known.

    The lengths are MusicBrainz's (``length_ms``), the ones the rip's own up-front
    estimate uses (``RipWorker._make_estimate``); a placeholder row has none.
    """
    lengths: dict[int, float] = {}
    for track in tracks:
        number = getattr(track, "number", None)
        ms = getattr(track, "length_ms", None)
        if isinstance(number, int) and isinstance(ms, int) and ms > 0:
            lengths[number] = ms / 1000
    return lengths


def run_estimate_for_window(
    window: object,
    steps: Sequence[Step],
    *,
    run_size: str,
    tick_s: float,
    wait_cap_s: float,
    start_index: int = 0,
) -> tuple[RunEstimate, bool]:
    """``(estimate, on the reference disc)`` for a run against ``window``.

    The track lengths are the window's disc's; when no disc is identified yet
    (a run usually starts before its first ``pick-release``), the reference
    disc's, which the acceptance tests are run on, and the second value says
    so. The drive's speed is the window's own, or the test rig's for a drive
    with none (`run_lengths.speed_for`, the one rule the list of tests uses
    too), and the sentence says which. May raise; :func:`estimate_for_window`
    is the caller that must not.
    """
    config = getattr(window, "_config", None)
    table = getattr(window, "_track_table", None)
    rate_for = getattr(window, "_read_rate_for_current_drive", None)
    lengths = track_lengths_from(table.tracks()) if table else {}
    assumed = not lengths
    est = estimate_run(
        steps,
        run_size=run_size,
        config=config if isinstance(config, Config) else Config(),
        track_lengths=lengths or step_costs.reference_lengths(),
        rate=run_lengths.speed_for(rate_for() if callable(rate_for) else None),
        tick_s=tick_s,
        wait_cap_s=wait_cap_s,
        start_index=start_index,
        # Real section times fed back: this machine's own runs, else the filed
        # seed (R355). One small local file, read like the drive-speed history.
        section_factors=section_history.factors_for(
            steps, section_history.read_lines(section_history.history_path())
        ),
        # TASKS R388: a rig section is counted only on the disc it runs on.
        disc_id=str(getattr(window, "_current_disc_id", "") or ""),
    )
    return est, assumed


def estimate_for_window(
    window: object,
    steps: Sequence[Step],
    *,
    run_size: str,
    tick_s: float,
    wait_cap_s: float,
    start_index: int = 0,
) -> str:
    """:func:`describe` for a run against ``window``'s disc and drive. Never raises.

    The plain sentence is returned for the console and the record; the log
    gets :func:`detail`, which names every part priced by step or left out
    (TASKS R263: no wall of section codes on screen).
    """
    return estimate_and_figure_for_window(
        window,
        steps,
        run_size=run_size,
        tick_s=tick_s,
        wait_cap_s=wait_cap_s,
        start_index=start_index,
    )[0]


def estimate_and_figure_for_window(
    window: object,
    steps: Sequence[Step],
    *,
    run_size: str,
    tick_s: float,
    wait_cap_s: float,
    start_index: int = 0,
) -> tuple[str, RunEstimate | None]:
    """:func:`estimate_for_window`'s sentence and the estimate behind it.

    The runner keeps the estimate for the console's running line (one walk of
    the script, not two). ``None`` when estimating failed. Never raises.
    """
    try:
        est, assumed = run_estimate_for_window(
            window,
            steps,
            run_size=run_size,
            tick_s=tick_s,
            wait_cap_s=wait_cap_s,
            start_index=start_index,
        )
        log.info("%s", detail(est))
        sentence = describe(est)
        if assumed and (est.rips or est.priced_low_s):
            sentence = sentence[:-1] + (
                ", on the reference disc's track lengths until the disc is identified."
            )
        return sentence, est
    except Exception as exc:  # noqa: BLE001 — an estimate must never stop a run
        log.exception("the acceptance run's estimate failed")
        return f"Run estimate: none, because estimating it failed ({exc!r}).", None


class EstimateVerbsMixin:
    """The ``run-estimate`` handler. Type-only declarations of the runner surface."""

    if TYPE_CHECKING:
        _window: QWidget
        _steps: list[Step]
        _report: RunReport
        _index: int
        _run_size: str

        def _record(
            self,
            step: Step,
            outcome: Outcome,
            detail: str = "",
            *,
            elapsed: float = 0.0,
            artifact: str = "",
            declined_by_size: bool = False,
        ) -> None: ...

    #: The estimate this run started with, for the console's running line
    #: (TASKS R263); None before a run, or when estimating failed.
    _run_figure: RunEstimate | None = None
    #: When the run started, on the monotonic clock.
    _run_started_s: float = 0.0
    #: Paces the line's figure to about one change every ten seconds.
    _run_pacer: Pacer | None = None
    _run_left: TimeLeft | None = None

    def _record_estimate(
        self, figure: RunEstimate | None, *, line: int, sentence: str
    ) -> None:
        """Keep ``figure`` in the report as numbers per section (TASKS R263)."""
        if figure is None:
            return
        self._report.estimates.append(
            run_timing.estimate_block(
                [(s.name, s.seconds, s.uncounted) for s in figure.sections],
                line=line,
                sentence=sentence,
                spread=spread(figure),
            )
        )

    def _begin_progress(self, figure: RunEstimate | None) -> None:
        """Keep ``figure`` and the start time for :meth:`progress_line`."""
        self._run_figure = figure
        self._run_started_s = time.monotonic()
        self._run_pacer = Pacer()
        self._run_left = None

    def progress_line(self) -> str:
        """ "Section 7 of 33 · About 2 h left (finishes about 3:10 AM)". Never raises.

        The console keeps it on show and asks again every second and after each
        step; the figure itself changes about every ten seconds. "" before a run
        or with no estimate. The disc changes still to come are said in words.
        """
        figure = self._run_figure
        if figure is None or not figure.sections:
            return ""
        try:
            # Re-based on the RECORDED time of the steps done, less the time
            # waited on a person, so a slow disc change does not read as a slow
            # drive (TASKS R263); the clock since the start covers a step that
            # is still running.
            recorded = [s for s in self._report.steps if s.ended_at]
            person = sum(
                s.elapsed_s
                for s in recorded
                if s.source.strip().split(maxsplit=1)[:1]
                and s.source.strip().split(maxsplit=1)[0] in run_timing.PERSON_VERBS
            )
            elapsed = max(0.0, time.monotonic() - self._run_started_s - person)
            position, count, left = run_progress.run_progress(
                figure, self._index, elapsed
            )
            pacer = self._run_pacer
            if pacer is not None and (
                pacer.offer(left, time.monotonic()) or self._run_left is None
            ):
                self._run_left = left
            shown = line_now(self._run_left or left)
            if run_progress.waits_on_a_person(figure, self._index):
                shown += ", plus your disc changes"
            return f"Section {position} of {count} · {shown}"
        except Exception:  # noqa: BLE001 — a progress line must never stop a run
            log.exception("the run's progress line failed")
            return ""

    def _record_section_times(self) -> None:
        """Feed this run's real section times back for the next estimate (R355).

        Called as the run is saved (``runner._persist``); the rule for which
        sections are kept is ``section_history.record_run``'s. Never raises.
        """
        section_history.record_run(
            self._run_figure, self._report, self._steps, self._run_size
        )

    def _do_run_estimate(self, step: Step) -> None:
        """``run-estimate``: how long the rest of this run should take. INFO.

        From the step after this one to the end, at the run's chosen size. It
        gathers and never fails: a missing figure is a fact about what is known
        yet, said in the sentence, not a defect of the run.
        """
        from platterpus.uiscript.runner import MAX_WAIT_S, TICK_MS

        _whole, figure = estimate_and_figure_for_window(
            self._window,
            self._steps,
            run_size=self._run_size,
            tick_s=TICK_MS / 1000,
            wait_cap_s=MAX_WAIT_S,
        )
        # Re-estimated with the disc now known: the console's line follows it.
        # The whole script is walked again, so section numbers stay the run's.
        if figure is not None:
            self._run_figure = figure
        text, rest = estimate_and_figure_for_window(
            self._window,
            self._steps,
            run_size=self._run_size,
            tick_s=TICK_MS / 1000,
            wait_cap_s=MAX_WAIT_S,
            start_index=self._index,
        )
        # Kept beside the first, stamped with this step (TASKS R263).
        self._record_estimate(rest, line=step.line_no, sentence=text)
        log.info("ui script L%d: %s", step.line_no, text)
        self._record(step, Outcome.INFO, f"for the rest of this run: {text}")
