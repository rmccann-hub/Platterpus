"""``record-drive-speed`` and ``compare-drive-speed``: what moves the drive's speed cap (R255).

The owner, 2026-12-01: *"nothing changed on the rig, if read speed is changing,
it is either hardware or your software related. can you make a test to determine
how this happens?"* The drive declares a read-speed cap of its own, and it was 14x in
some runs and 40x in others (`platterpus.drive_speed_state` has the measurement, `platterpus.drive_speed_compare` the comparison).
These two verbs make every Full acceptance run say where it changed:

* ``record-drive-speed <label>`` reads the ``-j`` record the step before it wrote
  (a ``cyanrip … -I --read-vendor-settings (diagnostics)`` probe that rips
  nothing), and adds this boot's ID, the disc, and the drive's SATA link from
  sysfs. INFO always: it is a measurement, and a probe that read no record says
  why. It runs at the run's start, before the first rip, and again at its end.
* ``compare-drive-speed`` reads every rip's ``-j`` record this run wrote, in
  start order, with the probes, and the most recent earlier probe from the
  history, whatever script wrote it (``drive-speed-history.jsonl`` in the app's data folder), and says
  where the cap changed: within the run after a named step, or between runs,
  across a restart, with another disc, or with nothing in between that we can
  see. Then it adds this run's probes to the history, so the next run can
  compare its start with this run's end. INFO, except one floor: a run that read
  the cap fewer than twice cannot compare anything, and that is a FAIL
  (`CLAUDE.md`: can this check be satisfied by finding nothing?).

Small local file reads only (the record, sysfs, ``/proc``, the history): no
process is started, so both run on the GUI thread in milliseconds. The section's
severity is declared before any run (`docs/testing.md`, *Acceptance severity*,
U and U2).
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING

from platterpus import drive_speed_compare as dsc
from platterpus import drive_speed_state as dss
from platterpus.uiscript import probe_grading
from platterpus.uiscript.report import Outcome

if TYPE_CHECKING:
    from PySide6.QtWidgets import QWidget

    from platterpus.uiscript.report import RunReport
    from platterpus.uiscript.script import Step

log = logging.getLogger(__name__)

#: The fewest times a run must read the cap for a comparison to mean anything.
MIN_CAPS_TO_COMPARE: int = 2


def history_path() -> Path:
    """Where the probes are kept between runs: the app's data folder."""
    from platterpus import paths

    return paths.LOG_DIR / dsc.HISTORY_FILE_NAME


def _diagnostics_name(argv: list[str]) -> str:
    """The record name a ``--diagnostics <name>`` in ``argv`` asked for, or ``""``."""
    from platterpus.diagnostics_record import DIAGNOSTICS_FLAG

    for index, word in enumerate(argv[:-1]):
        if word == DIAGNOSTICS_FLAG:
            return argv[index + 1]
    return ""


class DriveSpeedVerbsMixin:
    """``record-drive-speed <label>`` and ``compare-drive-speed``."""

    if TYPE_CHECKING:
        _window: QWidget
        _report: RunReport
        _last_cyanrip_argv: list[str]
        _last_cyanrip_output: str
        _ripper_build_number: int | None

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

    #: This run's probes, in order; reset by ``start``.
    _drive_speed_probes: list[dsc.Probe]
    #: The run the two fields below belong to (its ``started_at``): a Full acceptance run
    #: compares the cap in several sections (TASKS R260), and each comparison
    #: must save only the probes not saved yet, and compare with the run BEFORE
    #: this one, never with this run's own earlier probes.
    _drive_speed_run: str
    _drive_speed_saved: int
    _drive_speed_previous: dsc.Probe | None

    def _rips_folder(self) -> tuple[Path | None, str]:
        from platterpus.uiscript.runner import _ripper_workdir

        return _ripper_workdir(self._window)

    def _do_record_drive_speed(self, step: Step) -> None:
        from platterpus.uiscript.offset_grading import selected_device

        label = step.args[0]
        device = selected_device(self._window) or ""
        name = _diagnostics_name(self._last_cyanrip_argv)
        folder, why = self._rips_folder()
        cap = dss.SpeedCap()
        note = ""
        if not self._last_cyanrip_argv:
            note = (
                "no `cyanrip` step ran before this one, so there is no record to read"
            )
        elif not name:
            note = (
                "the `cyanrip` step before this one sent no --diagnostics, so it "
                "wrote no record (its build refused it, or the line has no "
                "(diagnostics))"
            )
        elif folder is None:
            note = f"the rips folder is not known: {why}"
        else:
            record = dss.record_cap(folder / name)
            if record is None:
                note = f"the record {name} was not found or not readable in {folder}"
            else:
                cap = record.cap
        probe = dsc.Probe(
            label=label,
            at=datetime.now(tz=UTC).isoformat(timespec="seconds"),
            line=step.line_no,
            boot_id=dss.boot_id(),
            disc_id=str(getattr(self._window, "_current_disc_id", "") or ""),
            cap=cap,
            link=dss.link_state(device),
            source=name,
            run=self._report.started_at,
        )
        if not hasattr(self, "_drive_speed_probes"):
            self._drive_speed_probes = []
        self._drive_speed_probes.append(probe)
        boot = (probe.boot_id or "not read")[:8]
        detail = (
            f"{label}: {cap.describe()}; {probe.link.describe()}; boot {boot}; "
            f"disc {probe.disc_id or 'not identified'}"
        )
        if note:
            detail += f" ({note})"
        log.info("drive speed %s", detail)
        self._record(step, Outcome.INFO, detail)

    def _do_record_speed_at_exit(self, step: Step) -> None:
        """What `.42` says came of asking for the drive's best speed again (R507)."""
        self._record(
            step,
            Outcome.INFO,
            probe_grading.speed_at_exit_words(
                self._last_cyanrip_argv,
                self._last_cyanrip_output,
                self._ripper_build_number,
            ),
        )

    def _do_compare_drive_speed(self, step: Step) -> None:
        probes = list(getattr(self, "_drive_speed_probes", []))
        folder, why = self._rips_folder()
        records: list[dss.RecordCap] = []
        started = dsc.utc(self._report.started_at)
        if folder is not None:
            for path in sorted(folder.glob("cyanrip-diagnostics-*.json")):
                record = dss.record_cap(path)
                if record is not None and dsc.utc(record.started_at) >= started:
                    records.append(record)
        history = history_path()
        if getattr(self, "_drive_speed_run", None) != self._report.started_at:
            # The first comparison of this run reads the history as the run
            # found it. The most recent probe of ANY run, Full or not: a
            # drive-speed script run in between may be what moved the cap, so it
            # must not be skipped.
            earlier = dsc.load_history(history)
            self._drive_speed_run = self._report.started_at
            self._drive_speed_saved = 0
            self._drive_speed_previous = earlier[-1] if earlier else None
        previous = self._drive_speed_previous
        findings = dsc.classify(probes, records, previous)
        caps = [p.cap.cap_x() for p in probes] + [r.cap.cap_x() for r in records]
        read = sum(1 for cap in caps if cap is not None)
        unsaved = probes[self._drive_speed_saved :]
        saved = dsc.append_history(history, unsaved) if unsaved else ""
        if not saved:
            self._drive_speed_saved = len(probes)
        detail = "; ".join(findings)
        if folder is None:
            detail += (
                f"; the rips folder is not known ({why}), so no rip record was read"
            )
        if saved:
            detail += f"; {saved}"
        outcome = Outcome.INFO
        if read < MIN_CAPS_TO_COMPARE:
            outcome = Outcome.FAIL
            detail = (
                f"the drive's read-speed cap was read {read} time(s) in this run, fewer "
                f"than the {MIN_CAPS_TO_COMPARE} a comparison needs: {detail}"
            )
        log.info("drive speed comparison: %s", detail)
        self._record(step, outcome, detail)
