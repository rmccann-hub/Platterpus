"""The CTDB submission dry run and its check, as script verbs (TASKS R43's acceptance).

A mixin :class:`~platterpus.uiscript.runner.ScriptRunner` inherits, like
:mod:`platterpus.uiscript.artifact_verbs`, so each handler is reachable as
``runner._do_<verb>`` while the runner file does not grow. CLAUDE.md: *a new
testing capability is a SCRIPT VERB*.

* ``ctdb-submission-dry-run <eligible|refused|compare>``: build, for the
  section's rip, exactly the CTDB submission a sender would POST, and NEVER send
  it (``ctdb/submission_dry_run.py``); write it into the run's folder as
  ``ctdbsubmission<line>.json`` so the bundle carries it. ``eligible`` passes when
  the rip qualifies and every submission was built; ``refused`` passes when the
  rule refuses the rip, and its reason is the detail (the damaged disc, step 2);
  ``compare`` builds it whether or not the rule would send it, for the check
  below, and passes once built, saying which (the reference disc, step 1: its
  track 5 is usually repaired from CTDB on this rig, which the rule refuses).
* ``expect-ctdb-submission <entry>``: compare the last dry run with what CTDB holds
  for that entry, read-only (the lookup every rip makes, and the entry's parity
  record from its ``hasparity`` link): TOC, CRCs, syndrome, parity and the whole
  record byte for byte (``ctdb/submission_check.py``; step 1).

**Nothing here can send.** The dry run never calls the sender
(``adapters/ctdb_submit.py``), and the sender's gate is shut anyway
(``ctdb/submission_gate.py``). The only network use is the two read-only GETs
the CTDB check already makes.

**Nothing here blocks the GUI thread.** The decode, the syndromes and the two
GETs run on a daemon thread that touches no Qt object; the runner's deadline
polls for its answer, as ``probe_verbs`` does. Each verb first waits for the
rip's report to settle, since the CTDB check and any repair land after
``wait-for-rip`` returns, and the rule reads that report.
"""

from __future__ import annotations

import json
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from platterpus.uiscript import artifact_grading as grading
from platterpus.uiscript.ctdb_submission_grading import (
    compare_dry_run,
    dry_run_path,
    grade_dry_run,
)
from platterpus.uiscript.report import Outcome
from platterpus.uiscript.tag_grading import ripped_masters

if TYPE_CHECKING:
    from PySide6.QtWidgets import QWidget

    from platterpus.adapters.ctdb_client import CTDBClient
    from platterpus.uiscript.script import Step

log = logging.getLogger(__name__)

#: The report settling, the decode, the syndromes and the lookup together. The
#: reference disc's decode and syndromes took about 30 s on the 2026-10-26 box.
DRY_RUN_WAIT_S: Final[float] = 1200.0
#: The lookup and one parity record (376 KB), each bounded by its adapter.
CHECK_WAIT_S: Final[float] = 180.0


@dataclass
class _Job:
    """One helper thread's answer. ``done`` is set LAST, after every field."""

    done: threading.Event = field(default_factory=threading.Event)
    value: object = None
    error: str = ""


def _start(work: Callable[[], object], name: str) -> _Job:
    job = _Job()

    def run() -> None:
        try:
            job.value = work()
        except Exception as exc:  # noqa: BLE001 — a helper thread must not die silently
            log.exception("ui script helper %s failed", name)
            job.error = repr(exc)
        finally:
            job.done.set()

    threading.Thread(target=run, name=f"uiscript-{name}", daemon=True).start()
    return job


class CtdbSubmissionVerbsMixin:
    """The ``ctdb-submission-dry-run`` and ``expect-ctdb-submission`` handlers."""

    if TYPE_CHECKING:
        _window: QWidget
        _deadline_outcome: Outcome
        _deadline_detail: str
        _deadline_timeout_detail: str
        _last_ctdb_dry_run: Path | None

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

        def _rip_album_dir(self, step: Step) -> Path | None: ...

        def _ensure_artifact_dir(self) -> Path | None: ...

    def _ctdb_client_for_script(self) -> CTDBClient:
        """The window's CTDB adapter: the one every rip's check uses."""
        from platterpus.adapters.ctdb_client import CTDBClient, CtdbHttpImpl

        client = getattr(self._window, "_ctdb_client", None)
        if isinstance(client, CTDBClient):
            return client
        return CtdbHttpImpl()  # pragma: no cover — the window always has one

    def _album_tags(self, folder: Path) -> tuple[str, str]:
        """The album artist and title this rip was handed, by its own record."""
        records = getattr(self._window, "_post_rip_records", None) or {}
        for generation in sorted(records, reverse=True):
            record = records[generation]
            metadata = getattr(record, "metadata", None)
            log_file = getattr(record, "log_file", None)
            if (
                metadata is not None
                and log_file is not None
                and Path(log_file).parent == folder
            ):
                return str(metadata.album_artist or ""), str(metadata.album_title or "")
        return "", ""

    def _do_ctdb_submission_dry_run(self, step: Step) -> None:
        """Build the section's rip's submission, write it, never send it."""
        expect = step.args[0]
        if expect not in ("eligible", "refused", "compare"):
            self._record(
                step,
                Outcome.ERROR,
                f"{expect!r} is not `eligible`, `refused` or `compare`",
            )
            return
        folder = self._rip_album_dir(step)
        if folder is None:
            return
        directory = self._ensure_artifact_dir()
        if directory is None:
            self._record(step, Outcome.ERROR, "the run's folder could not be made")
            return
        client = self._ctdb_client_for_script()
        artist, title = self._album_tags(folder)
        jobs: list[_Job] = []

        def work(report: dict[str, Any]) -> object:
            from platterpus import ctdb_user_id
            from platterpus.ctdb.submission_dry_run import build_dry_run

            masters = [path for _n, path in sorted(ripped_masters(report, folder))]
            user = ctdb_user_id.load_or_create()
            record = build_dry_run(
                masters, report, client, user, artist=artist, title=title,
                build_when_refused=expect == "compare",
            )  # fmt: skip
            path = dry_run_path(directory, step.line_no)
            path.write_text(
                json.dumps(record, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            return record, path

        def answered() -> bool:
            if not jobs:
                report_file = grading.report_path(folder)
                report = grading.read_report(report_file) if report_file else None
                if (
                    report is None
                    or grading.settle_state(report) == grading.SETTLE_PENDING
                ):
                    return False
                jobs.append(_start(lambda: work(report), "ctdb-dry-run"))
                return False
            job = jobs[0]
            if not job.done.is_set():
                return False
            if job.error or not isinstance(job.value, tuple):
                self._deadline_outcome = Outcome.ERROR
                self._deadline_detail = (
                    f"the dry run could not be made: {job.error or 'no answer'}"
                )
                return True
            record, path = job.value
            self._last_ctdb_dry_run = path
            self._deadline_outcome, detail = grade_dry_run(record, expect)
            self._deadline_detail = (
                f"{detail} (written to {path.name}; nothing was sent)"
            )
            return True

        self._arm_deadline(step, DRY_RUN_WAIT_S, answered)
        self._deadline_timeout_detail = (
            f"the dry run for {folder.name} did not finish within {DRY_RUN_WAIT_S:.0f}s"
        )

    def _do_expect_ctdb_submission(self, step: Step) -> None:
        """The last dry run equals what CTDB holds for ``entry``, read-only."""
        entry_id = step.args[0]
        if not (entry_id.isascii() and entry_id.isdigit()):
            self._record(
                step, Outcome.ERROR, f"{entry_id!r} is not a CTDB entry number"
            )
            return
        path = getattr(self, "_last_ctdb_dry_run", None)
        if path is None:
            self._record(
                step, Outcome.FAIL, "no dry run before this step, so nothing to compare"
            )
            return
        client = self._ctdb_client_for_script()
        job = _start(
            lambda: compare_dry_run(Path(path), entry_id, client), "ctdb-check"
        )

        def answered() -> bool:
            if not job.done.is_set():
                return False
            if job.error or not isinstance(job.value, tuple):
                self._deadline_outcome = Outcome.BLOCKED
                self._deadline_detail = f"not determined: {job.error or 'no answer'}"
                return True
            self._deadline_outcome, self._deadline_detail = job.value
            return True

        self._arm_deadline(step, CHECK_WAIT_S, answered)
        self._deadline_timeout_detail = (
            f"CTDB did not answer within {CHECK_WAIT_S:.0f}s, so the comparison is "
            "not determined"
        )
