"""Two verbs that read this launch's own log, for checks only a drive can settle.

A mixin :class:`~platterpus.uiscript.runner.ScriptRunner` inherits, like the
other ``*_verbs`` modules, so the runner file does not grow.

**Why.** Several open TASKS rows are settled only by what the app logged during
a drive run, and the closing Full run is the next drive run (TASKS *"Fold the
hardware-only checks into the closing run"*, 2026-10-05). A row a person must
close by reading a multi-megabyte log is a row nobody closes, so the run reads
the log itself and puts the answer in its transcript:

* ``app-log <text>`` — every line this launch logged that contains the text,
  as INFO. Section A uses it for *"Cold-container start"*: the first container
  command runs alone (``container_gate.FIRST_ENTRY``), and a probe that waited
  for it logs a line saying so.
* ``sigterm-world`` — after a ``cancel-rip``, which world the rig is in: does a
  cancel's SIGTERM reach the ripper inside the container, or only the host
  wrapper? (TASKS *"If a podman ever forwards the wrapper's SIGTERM"*.) Read
  from the post-cancel rescue's outcome in the log and the cancelled rip's log
  footer. It waits for the rescue's last line first (TASKS R374), on the
  runner's deadline; the reading itself is ``uiscript/sigterm_world.py``.

Both GATHER (``INFO``) and never fail a run: they measure what a rig does, which
is not a verdict about the program. **Tri-state**, as everywhere here: a log that
did not keep the line, or a rescue that logged no outcome, is *not determined*,
never the answer either way. They read the in-memory session log
(``log_buffer``), which holds every line since launch, head and tail, and every
answer says how much of the launch it could see. A list copy and a substring scan
over at most 50,000 strings: milliseconds, on the GUI thread like ``snapshot``.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Final

from platterpus.uiscript.report import Outcome
from platterpus.uiscript.sigterm_world import (
    RESCUE_LINE,
    SIGTERM_WORLD_WAIT_S,
    rescue_armed,
    rescue_outcome,
    rescue_wait_over,
    signal_lines,
    sigterm_world,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from PySide6.QtWidgets import QWidget

    from platterpus.uiscript.script import Step

#: How many matching lines ``app-log`` copies into the transcript: the first and
#: the last halves, with what was left out counted between them.
APP_LOG_LINES_SHOWN: Final[int] = 12

#: The line ``RipMixin._on_rip_cancel`` logs on every cancel, followed by WHO
#: (``cancel_cause.who``, TASKS R62). Only lines after the LAST one belong to the
#: cancel ``sigterm-world`` is asked about.
CANCEL_MARK: Final[str] = "rip cancel requested by"

#: How often ``sigterm-world``'s wait reads the log again, at most.
_REREAD_S: Final[float] = 1.0

#: What the script runner writes into the app log for every step that does not
#: pass (``ScriptRunner._record``: ``ui script L<n> <outcome>: <detail>``), and for
#: its own notes. **Not the app's evidence, and it carries the app's words**: an
#: ``app-log rip cancel requested by`` step's detail COPIES the cancel line, so
#: on the 2026-12-13 rerun (L2994, the fork's round 45 lap 11 S18) the last line
#: holding the cancel mark was that echo, every line after it was the script's,
#: and ``sigterm-world`` read "no rescue" over a log that records the rescue's
#: SIGTERM. Both verbs leave these lines out.
RUNNER_ECHO: Final[str] = "ui script L"


def matching_lines(lines: list[str], needle: str) -> list[str]:
    """The lines containing ``needle`` (case-insensitive), head and tail kept.

    Bounded at :data:`APP_LOG_LINES_SHOWN`, with the elision counted in place:
    a silent cut would read as the whole answer.
    """
    folded = needle.casefold()
    hits = [line for line in lines if folded in line.casefold()]
    if len(hits) <= APP_LOG_LINES_SHOWN:
        return hits
    half = APP_LOG_LINES_SHOWN // 2
    return [*hits[:half], f"… [{len(hits) - 2 * half} more line(s)] …", *hits[-half:]]


def app_lines(lines: list[str]) -> list[str]:
    """``lines`` without the script runner's own records (:data:`RUNNER_ECHO`)."""
    return [line for line in lines if RUNNER_ECHO not in line]


def lines_after_last(lines: list[str], mark: str) -> list[str] | None:
    """The lines after the last one containing ``mark``; ``None`` if none does."""
    for index in range(len(lines) - 1, -1, -1):
        if mark in lines[index]:
            return lines[index + 1 :]
    return None


class AppLogVerbsMixin:
    """The ``app-log`` and ``sigterm-world`` handlers. Type-only declarations of
    the runner surface they use."""

    if TYPE_CHECKING:
        _window: QWidget
        _deadline_outcome: Outcome
        _deadline_detail: str
        _deadline_timeout_detail: str

        def _arm_deadline(
            self,
            step: Step,
            seconds: float,
            predicate: Callable[[], bool] | None = None,
        ) -> None: ...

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

    def _session_log(self) -> tuple[list[str] | None, str]:
        """This launch's log lines, and a sentence on how much of it was kept."""
        from platterpus import log_buffer

        buffer = log_buffer.get_session_buffer()
        if buffer is None:
            return None, "no in-memory log is installed, so this launch's log is unread"
        snap = buffer.snapshot_excluding([])
        kept = f"{snap.received} line(s) logged since launch"
        if snap.dropped:
            kept += (
                f"; {snap.dropped} dropped between {snap.dropped_between}, so an "
                "absence from that span is not evidence"
            )
        own = len(snap.lines) - len(app_lines(snap.lines))
        if own:
            kept += f"; {own} of them the script's own step lines, left out"
        return app_lines(snap.lines), kept + ", every other line kept"

    def _do_app_log(self, step: Step) -> None:
        """``app-log <text>``: what this launch logged about it. INFO."""
        needle = step.joined().strip()
        lines, kept = self._session_log()
        if lines is None:
            self._record(step, Outcome.INFO, f"not determined: {kept}")
            return
        hits = matching_lines(lines, needle)
        if not hits:
            self._record(
                step,
                Outcome.INFO,
                f"no line of this launch's log contains {needle!r} ({kept})",
            )
            return
        self._record(
            step,
            Outcome.INFO,
            f"lines containing {needle!r} ({kept}):\n" + "\n".join(hits),
        )

    def _do_sigterm_world(self, step: Step) -> None:
        """``sigterm-world``: which world the last cancel showed. INFO.

        Answers once the rescue has logged its last line (:func:`rescue_wait_over`),
        waiting on the runner's deadline, which polls on the GUI thread's tick
        and never blocks it; the log is read again at most once a second.
        """
        lines, kept = self._session_log()
        if lines is None:
            self._record(step, Outcome.INFO, f"NOT DETERMINED: {kept}")
            return
        if lines_after_last(lines, CANCEL_MARK) is None:
            self._record(
                step,
                Outcome.INFO,
                f"NOT DETERMINED: no cancel is in this launch's log ({kept}); put "
                "this after a `cancel-rip` and the wait for its log",
            )
            return
        started = time.monotonic()
        read_at = [started]

        def answer() -> str | None:
            now_lines, _kept = self._session_log()
            after = lines_after_last(now_lines or [], CANCEL_MARK) or []
            note = rescue_wait_over(
                after, time.monotonic() - started, rescue_armed(self._window)
            )
            return None if note is None else self._sigterm_world_detail(after, note)

        first = answer()
        if first is not None:
            self._record(step, Outcome.INFO, first)
            return

        def answered() -> bool:
            now = time.monotonic()
            if now - read_at[0] < _REREAD_S:
                return False
            read_at[0] = now
            detail = answer()
            if detail is None:
                return False
            self._deadline_outcome, self._deadline_detail = Outcome.INFO, detail
            return True

        # The predicate ends the wait itself at SIGTERM_WORLD_WAIT_S; the
        # deadline sits past it so a verb that only measures never FAILs.
        self._arm_deadline(step, SIGTERM_WORLD_WAIT_S + 10.0, answered)
        self._deadline_timeout_detail = (
            "NOT DETERMINED: the wait for the rescue ran out"
        )

    def _sigterm_world_detail(self, after: list[str], note: str) -> str:
        """The step's detail: the world, the rescue, why the wait ended, the lines."""
        rescue = rescue_outcome(after)
        evidence = matching_lines(after, RESCUE_LINE) + signal_lines(after)
        world = sigterm_world(rescue, self._cancelled_log_signed())
        said = f" ({note})" if note else ""
        return f"{world}. Rescue: {rescue}{said}.\n" + "\n".join(
            evidence[:APP_LOG_LINES_SHOWN]
        )

    def _cancelled_log_signed(self) -> bool | None:
        """Whether the last rip's log on disk carries its completion footer.

        ``None`` when it cannot be read, or when no rip has finished since the
        section's ``rip`` (the same freshness rule the log verbs keep). Read
        without recording anything: this verb gathers, and a FAIL from the
        shared reader would grade what it only measures.
        """
        from platterpus.parsers.rip_log import RipLog

        window = self._window
        parsed = getattr(window, "_last_rip_log", None)
        if parsed is getattr(self, "_rip_log_when_requested", None):
            return None
        log_file = getattr(window, "_last_rip_log_file", None)
        reparse = getattr(window, "parse_rip_log_from_disk", None)
        if not isinstance(parsed, RipLog) or log_file is None or reparse is None:
            return None
        try:
            fresh = reparse(log_file)
        except (OSError, ValueError):
            return None
        if not isinstance(fresh, RipLog):
            return None
        return fresh.rip_completed is not None
