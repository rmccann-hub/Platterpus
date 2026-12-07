# SPDX-License-Identifier: GPL-3.0-only
"""Tools → Check an old rip…: verify, and fix, a rip already on disk (TASKS R204).

Only the window (the owner's word of 2026-12-05): **Choose a folder…**, **Check**,
the findings as plain text (``old_rip/wording.py``, the saved report's words),
and the two offers, **Write corrected copies…** and **Repair into a new
folder…**, which write only into a new folder. Nothing here blocks the GUI
thread: listing the folder (maybe a stalled share), decoding, hashing and the
lookups run in ``workers/old_rip_worker.py`` on a ``QThread``, whose progress
becomes the house time-left line (R263). **Stop**, and every way of closing
(:meth:`OldRipDialog.done`), cancel the job and stop the thread with
``stop_thread`` (Critical rule 9). Non-modal; one at a time, deleted on close.
"""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime
from pathlib import Path

from PySide6.QtCore import Qt, QThread
from PySide6.QtWidgets import (
    QDialogButtonBox,
    QFileDialog,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from platterpus import __version__, time_left
from platterpus.adapters.accuraterip_db import AccurateRipDbClient, AccurateRipHttpImpl
from platterpus.adapters.ctdb_client import CTDBClient
from platterpus.old_rip import report_file
from platterpus.old_rip.shift import corrected_folder_name, repaired_folder_name
from platterpus.ui.accessibility import announce
from platterpus.ui.dialogs.centering import CenteredDialog
from platterpus.workers import start_worker_thread, stop_thread
from platterpus.workers.old_rip_worker import CHECK, FIX, REPAIR, OldRipWorker

log = logging.getLogger(__name__)

#: The window's title, and the menu entry's words without the mnemonic.
TITLE: str = "Check an old rip"

_INTRO: str = (
    "Checks a rip that is already on disk, by Platterpus or by another ripper, "
    "against AccurateRip and CTDB: per track, verified, wrong, or not in the "
    "database. Choose the folder that holds its FLAC files (and its cue sheet, if "
    "it is one whole-disc file). Nothing in that folder is changed."
)


class OldRipDialog(CenteredDialog):
    """The folder picker, the findings, and the two offers."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        ctdb: CTDBClient,
        accuraterip: AccurateRipDbClient | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(TITLE)
        self._ctdb: CTDBClient = ctdb
        self._accuraterip: AccurateRipDbClient = accuraterip or AccurateRipHttpImpl()
        self._folder: Path | None = None
        #: The last finished check (an ``old_rip.check.OldRipCheck``), for the offers.
        self._check: object | None = None
        self._report_text: str = ""
        self._report_path: Path | None = None
        self._thread: QThread | None = None
        self._worker: OldRipWorker | None = None
        self._job_started: float = 0.0
        self._pacer: time_left.Pacer = time_left.Pacer()

        layout = QVBoxLayout(self)
        intro = QLabel(_INTRO, self)
        intro.setTextFormat(Qt.TextFormat.PlainText)
        intro.setWordWrap(True)
        layout.addWidget(intro)
        self._folder_label: QLabel = QLabel("Folder: none chosen yet.", self)
        self._folder_label.setTextFormat(Qt.TextFormat.PlainText)
        self._folder_label.setWordWrap(True)
        layout.addWidget(self._folder_label)
        self._progress: QProgressBar = QProgressBar(self)
        self._progress.setAccessibleName("Check progress")
        layout.addWidget(self._progress)
        self._status: QLabel = QLabel("", self)
        self._status.setTextFormat(Qt.TextFormat.PlainText)
        self._status.setWordWrap(True)
        layout.addWidget(self._status)
        self._time_left: QLabel = QLabel("", self)  # also says where the report is
        self._time_left.setTextFormat(Qt.TextFormat.PlainText)
        self._time_left.setWordWrap(True)
        layout.addWidget(self._time_left)
        self._findings: QPlainTextEdit = QPlainTextEdit(self)
        self._findings.setReadOnly(True)
        self._findings.setAccessibleName("What the check found")
        self._findings.setPlaceholderText("The findings appear here.")
        layout.addWidget(self._findings, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        self._choose_button: QPushButton = QPushButton("&Choose a folder…", self)
        self._choose_button.setAccessibleName("Choose the folder of the rip to check")
        self._choose_button.clicked.connect(self._on_choose)
        self._check_button: QPushButton = QPushButton("C&heck", self)
        self._check_button.setAccessibleName("Check the chosen rip")
        self._check_button.clicked.connect(self.start_check)
        self._fix_button: QPushButton = QPushButton("&Write corrected copies…", self)
        self._fix_button.setAccessibleName(
            "Write offset-corrected copies into a new folder"
        )
        self._fix_button.clicked.connect(lambda: self._offer(FIX))
        self._repair_button: QPushButton = QPushButton(
            "&Repair into a new folder…", self
        )
        self._repair_button.setAccessibleName(
            "Try the CTDB repair on copies in a new folder"
        )
        self._repair_button.clicked.connect(lambda: self._offer(REPAIR))
        self._stop_button: QPushButton = QPushButton("&Stop", self)
        self._stop_button.setAccessibleName("Stop the check or the copy")
        self._stop_button.clicked.connect(self.stop_job)
        for button in (
            self._choose_button,
            self._check_button,
            self._fix_button,
            self._repair_button,
            self._stop_button,
        ):
            buttons.addButton(button, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.resize(760, 560)
        self._update_buttons()

    # --- state -------------------------------------------------------------------

    def busy(self) -> bool:
        """Whether a job is running."""
        return self._thread is not None

    def _update_buttons(self) -> None:
        check = self._check
        busy = self.busy()
        self._choose_button.setEnabled(not busy)
        self._check_button.setEnabled(not busy and self._folder is not None)
        self._fix_button.setVisible(bool(getattr(check, "can_fix_offset", False)))
        self._repair_button.setVisible(bool(getattr(check, "can_repair", False)))
        for offer in (self._fix_button, self._repair_button):
            offer.setEnabled(not busy)
        self._stop_button.setVisible(busy)
        self._progress.setVisible(busy)

    def _say(self, text: str) -> None:
        self._status.setText(text)
        announce(self._status, text)

    # --- choosing and checking -----------------------------------------------------

    def _on_choose(self) -> None:
        start = str(self._folder) if self._folder else str(Path.home())
        chosen = QFileDialog.getExistingDirectory(
            self, "Choose the rip's folder", start
        )
        if chosen:
            self.set_folder(Path(chosen))

    def set_folder(self, folder: Path) -> None:
        """Take ``folder`` as the rip to check; the check validates it, off this thread."""
        self._folder = folder
        self._check = None
        self._folder_label.setText(f"Folder: {folder}")
        self._findings.clear()
        self._say("ⓘ Press Check to check this rip.")
        self._update_buttons()

    def start_check(self) -> None:
        """Check the chosen folder on the worker."""
        if self._folder is None or self.busy():
            return
        self._check = None
        self._report_text = ""
        self._report_path = None  # a new check is a new report
        self._findings.clear()
        self._start(CHECK, self._folder)

    def _offer(self, job: str) -> None:
        """Ask where the new folder goes (its parent), then write into it."""
        check = self._check
        folder = getattr(getattr(check, "plan", None), "folder", None)
        if check is None or not isinstance(folder, Path) or self.busy():
            return
        offset = getattr(getattr(check, "offset", None), "offset", 0)
        name = (
            corrected_folder_name(folder.name, offset)
            if job == FIX
            else repaired_folder_name(folder.name)
        )
        parent = QFileDialog.getExistingDirectory(
            self, f"Where should the new folder {name!r} go?", str(folder.parent)
        )
        if parent:
            self._start(job, check, Path(parent) / name)

    # --- the worker ---------------------------------------------------------------------

    def _start(
        self, job: str, subject: object, destination: Path | None = None
    ) -> None:
        worker = OldRipWorker(
            job,
            subject,
            accuraterip=self._accuraterip,
            ctdb=self._ctdb,
            destination=destination,
        )
        thread = QThread(self)
        self._worker = worker
        self._thread = thread
        worker.progress.connect(self._on_progress)
        worker.done.connect(self._on_done)
        thread.finished.connect(self._on_thread_finished)
        self._job_started = time.monotonic()
        self._pacer.reset()
        self._progress.setRange(0, 0)  # busy until the first count arrives
        self._time_left.setText(
            time_left.line_now(time_left.TimeLeft.unknown("starting"))
        )
        self._say(
            "ⓘ Reading the folder…"
            if job == CHECK
            else f"ⓘ Writing into {destination}…"
        )
        log.info("Check an old rip: starting %s (%s)", job, destination or subject)
        self._update_buttons()
        start_worker_thread(worker, thread, worker.run)

    def _on_progress(self, done: int, total: int, what: str) -> None:
        if total > 0:
            self._progress.setRange(0, total)
            self._progress.setValue(min(done, total))
        self._status.setText(f"ⓘ {what}…" if what != "Done" else "ⓘ Done.")
        left = time_left.from_progress(
            done, total, time.monotonic() - self._job_started, unit="file"
        )
        if self._pacer.offer(left, time.monotonic()):
            self._time_left.setText(time_left.line_now(left))

    def _on_done(self, outcome: object) -> None:
        """A job finished (queued to the GUI thread): show it, save the report.

        Imported here: the outcome module reaches the numpy-using modules, which
        load only after the worker asked the dependency subsystem (rule 6).
        """
        from platterpus.old_rip.outcome import outcome_text

        when = datetime.now(UTC)
        shown = outcome_text(outcome, self._report_text, version=__version__, when=when)
        if shown.check is not None:
            self._check = shown.check
        self._report_text = shown.text
        self._findings.setPlainText(shown.text)
        self._say(shown.summary)
        self._save_report(when)
        self._update_buttons()

    def _save_report(self, when: datetime) -> None:
        """Save the findings as text (one file per checked rip, fixes appended)."""
        if self._report_path is None:
            self._report_path = report_file.reports_dir() / report_file.report_name(
                when
            )
        problem = report_file.write_report(self._report_text, self._report_path)
        self._time_left.setText(
            problem or f"ⓘ The report is saved as {self._report_path}."
        )

    def _on_thread_finished(self) -> None:
        """The thread stopped: drop the slots (Qt deletes it later)."""
        self._thread = None
        self._worker = None
        self._update_buttons()

    def stop_job(self) -> None:
        """Stop the running job: kill its child, then a bounded wait (never a freeze)."""
        if self._thread is None:
            return
        log.info("Check an old rip: stopping the running job")
        stop_thread(self._thread, self._worker)

    def done(self, result: int) -> None:
        """Every way of closing comes here: stop the job first (Critical rule 9)."""
        self.stop_job()
        super().done(result)
