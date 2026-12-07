# SPDX-License-Identifier: GPL-3.0-only
"""Check an old rip's three jobs on a worker thread, with a real ``cancel()`` (R204).

Tools → Check an old rip… (``ui/old_rip_dialog.py``) starts one of three jobs
here, never on the GUI thread (``CLAUDE.md``: every decode, hash and network
wait takes far longer than a few milliseconds):

* ``check``: read the folder's files, compute AccurateRip and CTDB checksums and
  look them up (``old_rip/check.run_check``);
* ``fix``: write offset-corrected copies into a new folder and verify each
  (``old_rip/fix_offset.write_corrected``);
* ``repair``: copy the rip into a new folder and run the existing CTDB repair
  on the copies (``old_rip/repair_copy.repair_into``).

**Why a ``QThread`` worker with a cancel.** ``fix`` and ``repair`` WRITE files,
and every job runs ``flac`` and ``metaflac`` many times over. Every child goes
through ONE :class:`~platterpus.killable.KillableJob`, so :meth:`OldRipWorker.cancel`
SIGKILLs the child in flight and refuses every later one (Critical rule 9: a
flag the blocked call never checks would be a false promise). The loops check the
same job's flag between files. What a cancel cannot interrupt: one AccurateRip
or CTDB lookup, each an HTTP GET bounded by its adapter's own timeout.

**Progress** is ``progress(done, total, what)``: decodes finished out of decodes
planned, with the step's words; the window turns it into the house time-left
line (``time_left.from_progress``, R263).

numpy is asked of the dependency subsystem before anything imports it (Critical
rule 6), and the numpy-using modules are imported only then. Never raises;
always emits :attr:`OldRipWorker.done` then ``finished``.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Final

from PySide6.QtCore import QObject, Signal, Slot

from platterpus.adapters.accuraterip_db import AccurateRipDbClient
from platterpus.adapters.ctdb_client import CTDBClient
from platterpus.adapters.flac_rewrite import FlacRewriter, killable_runner
from platterpus.ctdb import decode
from platterpus.deps.registry import probe_dependency
from platterpus.killable import KillableJob

log = logging.getLogger(__name__)

#: The three jobs.
CHECK: Final[str] = "check"
FIX: Final[str] = "fix"
REPAIR: Final[str] = "repair"
JOBS: Final[frozenset[str]] = frozenset({CHECK, FIX, REPAIR})


class OldRipWorker(QObject):
    """Run one Check-an-old-rip job; ``done`` carries its outcome object."""

    progress = Signal(int, int, str)  # done, total, what
    # The outcome: OldRipCheck, FixOutcome or RepairCopyOutcome, or a str saying
    # why the job could not start.
    done = Signal(object)  # OldRipCheck | FixOutcome | RepairCopyOutcome | str
    finished = Signal()

    def __init__(
        self,
        job: str,
        subject: object,
        *,
        accuraterip: AccurateRipDbClient,
        ctdb: CTDBClient,
        destination: Path | None = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._job_name: str = job
        # The folder (a Path) for a check; the finished OldRipCheck for a fix or repair.
        self._subject: object = subject
        self._accuraterip: AccurateRipDbClient = accuraterip
        self._ctdb: CTDBClient = ctdb
        self._destination: Path | None = destination
        self._job: KillableJob = KillableJob("Check an old rip")

    # --- the killable seams ------------------------------------------------------

    def _decode_span(self, path: Path, skip: int, until: int) -> bytes:
        return decode.decode_flac_span_to_pcm(
            path, skip, until, runner=decode.killable_runner(self._job)
        )

    def _decode_file(self, path: Path) -> bytes:
        return decode.decode_flac_to_pcm(path, runner=decode.killable_runner(self._job))

    def _probe(self, path: Path) -> int:
        return decode.total_samples(
            path, runner=decode.killable_probe_runner(self._job)
        )

    def _rewriter(self) -> FlacRewriter:
        return FlacRewriter(runner=killable_runner(self._job))

    def _destination_problem(self, check: object) -> str | None:
        """The new folder's input check (``old_rip/shift.destination_problem``).

        The two looks at the disk happen here, on this thread, and the decision
        over what they found is the pure function's.
        """
        from platterpus.old_rip.shift import destination_problem

        dest = self._destination
        source = getattr(getattr(check, "plan", None), "folder", None)
        if dest is None or not isinstance(source, Path):
            return "no folder was given to write to"
        try:
            exists, parent_is_dir = dest.exists(), dest.parent.is_dir()
        except OSError as exc:
            return f"{dest} could not be looked at: {exc}"
        return destination_problem(
            dest, source, exists=exists, parent_is_dir=parent_is_dir
        )

    def _report(self, done: int, total: int, what: str) -> None:
        self.progress.emit(done, total, what)

    def _cancelled(self) -> bool:
        return self._job.cancelled

    # --- the public surface ------------------------------------------------------

    def cancel(self) -> None:
        """SIGKILL the child in flight and refuse every later one. Non-blocking."""
        self._job.cancel()

    @Slot()
    def run(self) -> None:
        """Do the job; always emit ``done`` and then ``finished``. Never raises."""
        try:
            outcome = self._run()
        except Exception as exc:  # noqa: BLE001 — a worker must always finish
            log.exception("Check an old rip crashed")
            outcome = f"The {self._job_name} stopped on an error ({type(exc).__name__}: {exc})."
        self.done.emit(outcome)
        self.finished.emit()

    def _run(self) -> object:
        numpy = probe_dependency("numpy")
        if numpy is None or not numpy.present:
            return "numpy is not installed, and the checksums need it. Reinstall Platterpus."
        jobs: dict[str, Callable[[], object]] = {
            CHECK: self._check,
            FIX: self._fix,
            REPAIR: self._repair,
        }
        run = jobs.get(self._job_name)
        return run() if run is not None else f"unknown job {self._job_name!r}"

    def _check(self) -> object:
        from platterpus.old_rip.check import CheckTools, run_check
        from platterpus.old_rip.folder import FolderProblem, plan_folder, read_folder

        folder = self._subject
        if not isinstance(folder, Path):
            return "no folder was given to check"
        # The input check, here and not in the window: listing a folder on a
        # stalled network share would freeze the GUI thread.
        plan = plan_folder(read_folder(folder))
        if isinstance(plan, FolderProblem):
            log.info("Check an old rip refused %s: %s", folder, plan.message)
            return plan.message
        tools = CheckTools(
            total_samples=self._probe,
            stream_shape=self._rewriter().stream_shape,
            decode_span=self._decode_span,
            accuraterip=self._accuraterip,
            ctdb=self._ctdb,
            progress=self._report,
            cancelled=self._cancelled,
        )
        return run_check(plan, tools)

    def _fix(self) -> object:
        from platterpus.old_rip.check import OldRipCheck
        from platterpus.old_rip.fix_offset import write_corrected

        check = self._subject
        if not isinstance(check, OldRipCheck) or self._destination is None:
            return "no check result or no folder was given to write to"
        refused = self._destination_problem(check)
        if refused:
            return refused
        return write_corrected(
            check,
            self._destination,
            decode_span=self._decode_span,
            rewriter=self._rewriter(),
            cancelled=self._cancelled,
            progress=self._report,
        )

    def _repair(self) -> object:
        from platterpus.old_rip.check import OldRipCheck
        from platterpus.old_rip.repair_copy import repair_into

        check = self._subject
        if not isinstance(check, OldRipCheck) or self._destination is None:
            return "no check result or no folder was given to write to"
        refused = self._destination_problem(check)
        if refused:
            return refused
        return repair_into(
            check,
            self._destination,
            client=self._ctdb,
            decoder=self._decode_file,
            probe=self._probe,
            rewriter=self._rewriter(),
            cancelled=self._cancelled,
            progress=self._report,
        )
