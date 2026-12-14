# SPDX-License-Identifier: GPL-3.0-only
"""``cyanrip-alongside``: one ``cyanrip -I`` on the drive while a rip reads (Q).

**Why** (the fork's round 45 lap 1 S28, their Q; our lap 2 S23). Two readers of
one drive is a case a person makes by accident (a second program, a second
window), and nobody had measured what cyanrip does in it: how the second fails,
and whether the first's result changes. The ``cyanrip`` verb refuses to run
while a rip reads, for good reason (``ScriptRunner._do_cyanrip``: a probe that
opened ``/dev/sr0`` 1.2 s into a whole-disc rip, 2026-08-24). This verb is the
one deliberate exception, and it is narrow:

* only while an app rip IS reading (else there is nothing to measure);
* only a probe-only ``-I`` line (a second RIP would write files beside the
  first; a probe reads the TOC and the drive's pages and writes nothing but its
  ``-j`` record);
* through ``_do_cyanrip`` itself, so the line passes the same sanitiser and the
  rip argv chokepoint every scripted argv passes, runs in the rips folder, and
  is recorded with its argv, exit code and whole output;
* a kill at its time limit never frees the drive (``_CyanripJob.alongside``):
  the drive's reader is the app rip's, the one being measured.

**Graded as information, never as a failure of either build** (S23): the step
records the second reader's exit and output like any ``cyanrip`` step; the
first's result is read afterwards by ``record-accuracy``, as information.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from platterpus.uiscript.report import Outcome

if TYPE_CHECKING:
    from PySide6.QtWidgets import QWidget

    from platterpus.uiscript.script import Step

#: The one cyanrip option the line must carry: probe-only, nothing ripped.
PROBE_ONLY: Final[str] = "-I"


def alongside_problem(args: list[str], rip_reading: bool) -> str:
    """Why ``cyanrip-alongside <args>`` must not run, or ``""``. Pure."""
    if not rip_reading:
        return (
            "no rip is reading, so there is no first reader to run beside; put this "
            "after a `rip` step, while it reads"
        )
    if PROBE_ONLY not in args:
        return (
            "only a probe-only line runs beside a rip (`-I`): a second rip would "
            "write files beside the first"
        )
    return ""


class AlongsideVerbsMixin:
    """``cyanrip-alongside <args…>``."""

    if TYPE_CHECKING:
        _window: QWidget
        _cyanrip_alongside: bool

        def _record(
            self,
            step: Step,
            outcome: Outcome,
            detail: str = "",
            *,
            elapsed: float = 0.0,
            artifact: str = "",
        ) -> None: ...

        def _do_cyanrip(self, step: Step) -> None: ...

    def _do_cyanrip_alongside(self, step: Step) -> None:
        rip_reading = getattr(self._window, "_rip_worker", None) is not None
        problem = alongside_problem(list(step.args), rip_reading)
        if problem:
            self._record(step, Outcome.ERROR, problem)
            return
        # The flag lives only for this one call; `_do_cyanrip` reads it at its
        # guard and stamps it on the job, then it is down again.
        self._cyanrip_alongside = True
        try:
            self._do_cyanrip(step)
        finally:
            self._cyanrip_alongside = False
