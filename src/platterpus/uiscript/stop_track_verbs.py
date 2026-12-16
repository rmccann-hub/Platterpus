# SPDX-License-Identifier: GPL-3.0-only
"""*Stop this track* as script verbs (TASKS R49; cyanrip ``.39``'s ``--stop-track-file``).

A mixin :class:`~platterpus.uiscript.runner.ScriptRunner` inherits, like
:mod:`platterpus.uiscript.ctdb_submission_verbs`, so each handler is reachable as
``runner._do_<verb>`` while the runner file does not grow. CLAUDE.md: *a new
testing capability is a SCRIPT VERB*.

* ``stop-track [seconds]``: press *Stop this track* for the rip this script's
  last ``rip`` started, through the window's own handler, exactly as a person
  does; then wait, up to ``seconds`` (600 by default), for cyanrip to say what
  the stop did (S5's ``Done; (stopped on request …)`` or S7's ``Track N not read
  whole: …``), and pass with cyanrip's own line. **Bounded on purpose**: the
  disc this is run on has a track whose one read takes hours (track 18 of the
  damaged disc, 11 h 39 min a re-read round on 2026-12-14), so when the control
  cannot work (a build without the option: BLOCKED) or cyanrip does not say it
  stopped within the bound (FAIL), the step cancels the rip through the window's
  Cancel, and says so, so the run never waits hours on it.
* ``expect-stopped-on-request <track>``: read the finished rip's log FROM DISK
  (the runner's ``_rip_log_from_disk``, never the window's snapshot) and pass
  when the rip finished (its footer says completed, no interruption) and the log
  says a stop on request ended that track's reads, in either form: not read
  whole (S7), or its ``-Z`` reads stopped with a read kept (S5, S6). It is the
  section's completion assertion: ``expect-rip-complete`` would refuse a rip whose
  one selected track a stop left unripped, as it must refuse an empty rip.

What this proves, and what only a drive can (the fork's US-76, *"needs a
drive"*): that a person's stop reaches cyanrip inside the container through the
file, ends a long read on a real damaged disc within the time the step allows,
and leaves a log and records that call it the person's choice, never a failure.
The fork's image tests (``sc_stop_track_file``) prove the lines; this proves the
path.

Nothing here blocks the GUI thread: the window's handler starts the file's write
on a daemon thread, and the deadline polls two values the window keeps.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TYPE_CHECKING, Final

from PySide6.QtCore import QTimer

from platterpus import reread_limit, stop_track
from platterpus.cancel_cause import BY_SCRIPT_STEP, CancelCause
from platterpus.uiscript.report import Outcome

if TYPE_CHECKING:
    from PySide6.QtWidgets import QWidget

    from platterpus.parsers.rip_log import RipLog
    from platterpus.uiscript.script import Step

log = logging.getLogger(__name__)

#: How long ``stop-track`` waits for cyanrip to say what the stop did, by default.
STOP_WAIT_S: Final[float] = 600.0
#: The longest it may be asked to wait: a step that could wait hours would be the
#: wait this verb exists to bound.
STOP_WAIT_MAX_S: Final[float] = 1800.0


class StopTrackVerbsMixin:
    """The ``stop-track`` and ``expect-stopped-on-request`` handlers."""

    if TYPE_CHECKING:
        _window: QWidget
        _deadline_outcome: Outcome
        _deadline_detail: str
        _deadline_timeout_detail: str
        _deadline_cancel: Callable[[], None] | None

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

        def _arm_deadline(
            self,
            step: Step,
            seconds: float,
            predicate: Callable[[], bool] | None = None,
        ) -> None: ...

        def _own_rip_running(self) -> bool: ...
        def _rip_log_from_disk(self, step: Step) -> RipLog | None: ...

    def _do_stop_track(self, step: Step) -> None:
        """Press *Stop this track*; wait, bounded, for cyanrip to say it stopped."""
        seconds = STOP_WAIT_S
        if step.args:
            try:
                seconds = float(step.args[0])
            except ValueError:
                seconds = -1.0
            if not 1.0 <= seconds <= STOP_WAIT_MAX_S:
                self._record(
                    step,
                    Outcome.ERROR,
                    f"{step.args[0]!r} is not a number of seconds from 1 to "
                    f"{STOP_WAIT_MAX_S:.0f}",
                )
                return
        if not self._own_rip_running():
            self._record(
                step,
                Outcome.FAIL,
                "no rip this script's last `rip` step started is running, so there "
                "is no track to stop",
            )
            return
        window = self._window
        controls = getattr(window, "_rip_controls", None)
        handler = getattr(window, "_on_stop_track_requested", None)
        if controls is None or handler is None:
            self._record(step, Outcome.ERROR, "the window has no Stop this track")
            return
        track = controls.stop_track_number()
        if not track:
            why = controls.stop_track_why_not() or "the control is greyed out"
            blocked = why == stop_track.NOT_THIS_BUILD
            self._cancel_for(step, "Stop this track was not available")
            self._record(
                step,
                Outcome.BLOCKED if blocked else Outcome.FAIL,
                f"Stop this track is greyed out: {why} The rip is cancelled, so the "
                "run does not wait hours on this track.",
            )
            return
        handler()

        def answered() -> bool:
            written = getattr(window, "_stop_track_written_last", None)
            if written is not None and written[0] == track and written[1]:
                self._deadline_outcome = Outcome.FAIL
                self._deadline_detail = (
                    f"could not ask cyanrip to stop track {track}: {written[1]}"
                )
                self._cancel_for(step, "the stop request could not be written")
                return True
            said = (getattr(window, "_stop_track_said", None) or {}).get(track)
            if said:
                self._deadline_outcome = Outcome.PASS
                self._deadline_detail = f"track {track}: cyanrip says “{said}”"
                return True
            return False

        self._arm_deadline(step, seconds, answered)
        self._deadline_timeout_detail = (
            f"cyanrip did not say it stopped reading track {track} within "
            f"{seconds:.0f} s of the request (the read it was waiting on had not "
            "returned); the rip is cancelled, so the run does not wait hours on it"
        )
        # The timeout's own cancel: the runner calls it only when the deadline
        # expires (or the run stops), never when cyanrip said it stopped.
        self._deadline_cancel = lambda: self._cancel_for(
            step, "cyanrip did not say it stopped the track in time"
        )

    def _cancel_for(self, step: Step, why: str) -> None:
        """Cancel this script's rip through the window's Cancel, as `cancel-rip` does."""
        handler = getattr(self._window, "_on_rip_cancel", None)
        if handler is None or not self._own_rip_running():
            return
        cause = CancelCause(BY_SCRIPT_STEP, f"`{step.source}` (L{step.line_no}): {why}")
        QTimer.singleShot(0, lambda: handler(cause))

    def _do_expect_stopped_on_request(self, step: Step) -> None:
        """Pass when the rip's own log says a stop on request ended the track."""
        try:
            track = int(step.args[0])
        except ValueError:
            self._record(step, Outcome.ERROR, f"{step.args[0]!r} is not a track number")
            return
        parsed = self._rip_log_from_disk(step)
        if parsed is None:
            return  # `_rip_log_from_disk` has recorded why
        # The rip must have FINISHED, as `expect-rip-complete` asks, so this step
        # is the section's completion assertion too: a stop on request ends one
        # track and the rip goes on to its footer (S7: `Rip completed:  yes (N of
        # M tracks)`, the stopped track not counted). A log a kill cut short could
        # name the stop and still be an unfinished record.
        if parsed.rip_completed is not True or parsed.interrupted_at:
            said = (
                "carries no completion footer"
                if parsed.rip_completed is None
                else f"says the rip did not complete ({parsed.rip_completed_reason})"
                if parsed.rip_completed is False
                else f"records an interruption at {parsed.interrupted_at!r}"
            )
            self._record(
                step,
                Outcome.FAIL,
                f"the rip did not finish: its log {said}, so a stop on request "
                "cannot be told from a rip that was cut short",
            )
            return
        if track in parsed.tracks_not_read_whole:
            self._record(
                step,
                Outcome.PASS,
                f"track {track} not read whole: stopped on request before a whole "
                "read finished (not ripped, and not counted as an error)",
            )
            return
        row = next((t for t in parsed.tracks if t.number == track), None)
        stop = getattr(row, "secure_rerip_limit_stop", None)
        if row is not None and reread_limit.stopped_on_request(stop):
            self._record(
                step,
                Outcome.PASS,
                f"track {track}: re-reads {reread_limit.request_words(stop)}; the "
                "read kept is the one its block names",
            )
            return
        how = (
            "its log has no block for it and does not name it not read whole"
            if row is None
            else f"its block says {row.status!r}, with no stop on request"
        )
        self._record(
            step,
            Outcome.FAIL,
            f"track {track} shows no stop on request: {how}",
        )
