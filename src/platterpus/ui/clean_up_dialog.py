# SPDX-License-Identifier: GPL-3.0-only
"""Tools → Clean up old files…: clears old test runs, bundles, logs and leftovers.

The owner's request (2026-12-26, TASKS R446): *"platterpus should also have a
"cleanup" option to remove all old and unused files"*, for *"generated files and
logs, not the app, dependencies, or music files"*. What is listed and why is
`old_files`'s; this is the window.

**The list is the preview.** On opening, a worker looks and the window lists every
file and folder that could go, by kind, with its size and when it last changed. The
choice of age narrows the list; a tick box on each row, and on each heading, decides.
**What it recognises and does not offer is at the end of the list, with the reason**
(TASKS R509): a folder that is only missing from a list looks like a fault.

**No "are you sure" box.** Everything goes to the desktop's Trash, where it can be
restored from, so a second question would only teach people to click past questions.
The exception is what a crash left in the temporary folder, which the heading says
is deleted: nothing in it can be used again.

Looking and clearing both run on a worker thread, and closing the window stops them
(`workers/old_files_worker.py`).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from pathlib import Path
from typing import Final

from PySide6.QtCore import Qt, QThread
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QProgressBar,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from platterpus import old_files
from platterpus.old_files import (
    ClearResult,
    FoundFiles,
    Group,
    LeftOut,
    OldFile,
    Places,
)
from platterpus.ui import local_time
from platterpus.ui.accessibility import COMMIT_HEIGHT_PX, announce
from platterpus.ui.dialogs.centering import CenteredDialog
from platterpus.ui.failure_text import LOG_POINTER
from platterpus.ui.plain_text import plain_tooltip
from platterpus.ui.scroll_guards import protect_value_widgets
from platterpus.workers import start_worker_thread, stop_thread
from platterpus.workers.old_files_worker import OldFilesWorker

log = logging.getLogger(__name__)

#: The ages offered, as (words, days). The first is the one chosen on opening.
AGES: Final[tuple[tuple[str, float], ...]] = (
    ("Not changed for a week", 7),
    ("Not changed for a month", 30),
    ("Everything Platterpus does not need", 0),
)

#: Builds the worker for one job, given the files to clear (none for a look).
WorkerFactory = Callable[[tuple[OldFile, ...]], OldFilesWorker]

_CHECKED: Final = Qt.CheckState.Checked
_UNCHECKED: Final = Qt.CheckState.Unchecked


def _shown(path: Path) -> str:
    """``path`` as a person reads it, the home folder as ``~``."""
    home = Path.home()
    return f"~/{path.relative_to(home)}" if path.is_relative_to(home) else str(path)


class CleanUpDialog(CenteredDialog):
    """The list of old files with tick boxes, an age, and one button."""

    def __init__(
        self,
        parent: QWidget | None = None,
        build_worker: WorkerFactory | None = None,
        scan_on_open: bool = True,
        now: Callable[[], float] = time.time,
    ) -> None:
        """``build_worker`` is injectable for tests; ``scan_on_open=False`` leaves
        the look to the test."""
        super().__init__(parent)
        self._build_worker: WorkerFactory = build_worker or _default_build_worker
        self._now: Callable[[], float] = now
        self._files: tuple[OldFile, ...] = ()
        #: What the look recognised and does not offer, with the reasons.
        self._left_out: tuple[LeftOut, ...] = ()
        #: Every box the person changed, so narrowing the age and widening it
        #: again gives them their own ticks back and not the suggested ones.
        self._ticks: dict[Path, bool] = {}
        #: Why each one that could not be cleared is still there, for its row.
        self._why: dict[Path, str] = {}
        self._thread: QThread | None = None
        self._worker: OldFilesWorker | None = None
        self._closing: bool = False

        self.setWindowTitle("Clean up old files")
        self.resize(860, 600)  # a test's path and its note, whole
        self.setMinimumSize(560, 420)
        root = QVBoxLayout(self)

        intro = QLabel(
            "Old test runs, files to send and logs, which Platterpus made and no "
            "longer uses. Ticked ones go to the Trash, except temporary files a crash "
            "left behind, which are deleted. Your music, your settings, the app itself "
            "and what it still uses (the log in use, its rip times and each drive's "
            "newest setup result) are never listed.",
            self,
        )
        intro.setTextFormat(Qt.TextFormat.PlainText)
        intro.setWordWrap(True)
        root.addWidget(intro)

        age_row = QHBoxLayout()
        self._age: QComboBox = QComboBox(self)
        for words, days in AGES:
            self._age.addItem(words, days)
        age_label = QLabel("&List:", self)
        age_label.setBuddy(self._age)
        age_row.addWidget(age_label)
        age_row.addWidget(self._age)
        age_row.addStretch(1)
        root.addLayout(age_row)
        self._age.currentIndexChanged.connect(self._fill)
        protect_value_widgets(self)

        self._tree: QTreeWidget = QTreeWidget(self)
        self._tree.setHeaderLabels(["File or folder", "Size", "Last changed"])
        self._tree.setAccessibleName("Old files")
        self._tree.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._tree.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        header = self._tree.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        for column in (1, 2):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self._tree.itemChanged.connect(self._on_item_changed)
        root.addWidget(self._tree, stretch=1)

        self._progress: QProgressBar = QProgressBar(self)
        self._progress.setRange(0, 0)
        self._progress.setVisible(False)
        root.addWidget(self._progress)

        self._status_label: QLabel = QLabel("", self)
        self._status_label.setTextFormat(Qt.TextFormat.PlainText)
        self._status_label.setWordWrap(True)
        self._status_label.setAccessibleName("Clean-up status")
        root.addWidget(self._status_label)

        self._clear_button: QPushButton = QPushButton("Move to the &Trash", self)
        self._clear_button.setMinimumHeight(COMMIT_HEIGHT_PX)
        self._clear_button.setEnabled(False)
        self._clear_button.clicked.connect(self._on_clear_clicked)
        self._button_box: QDialogButtonBox = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Close, self
        )
        self._button_box.addButton(
            self._clear_button, QDialogButtonBox.ButtonRole.ActionRole
        )
        self._button_box.rejected.connect(self.reject)
        root.addWidget(self._button_box)

        if scan_on_open:
            self._look()

    # --- The list -------------------------------------------------------------

    def _listed(self) -> list[OldFile]:
        return old_files.older_than(self._files, self._age.currentData(), self._now())

    def _fill(self) -> None:
        """Rebuild the rows for the chosen age."""
        self._tree.blockSignals(True)
        self._tree.clear()
        listed = self._listed()
        for group in Group:
            files = [f for f in listed if f.group is group]
            if not files:
                continue
            total = old_files.size_text(sum(f.size for f in files))
            head = QTreeWidgetItem([f"{group.value} ({len(files)})", total, ""])
            head.setFlags(
                head.flags()
                | Qt.ItemFlag.ItemIsUserCheckable
                | Qt.ItemFlag.ItemIsAutoTristate
            )
            self._tree.addTopLevelItem(head)
            for file in files:
                head.addChild(self._row(file))
            head.setExpanded(True)
        self._add_left_out()
        self._tree.blockSignals(False)
        self._say_total()

    def _add_left_out(self) -> None:
        """What is not offered and why, at the end: rows with no box to tick."""
        if not self._left_out:
            return
        head = QTreeWidgetItem([f"Not offered now ({len(self._left_out)})", "", ""])
        self._tree.addTopLevelItem(head)
        for thing in self._left_out:
            shown = f"{_shown(thing.path)}\n{thing.why}"
            row = QTreeWidgetItem([shown, "", ""])
            row.setToolTip(0, plain_tooltip(shown))
            row.setFlags(row.flags() & ~Qt.ItemFlag.ItemIsUserCheckable)
            head.addChild(row)
        head.setExpanded(True)

    def _row(self, file: OldFile) -> QTreeWidgetItem:
        shown = _shown(file.path)
        # A reason has a line of its own: behind a long path it was the part cut out.
        if file.note:
            shown = f"{shown}\n{file.note}"
        if file.path in self._why:
            shown = f"⚠ {shown}\n{self._why[file.path]}"
        # A disk can hold a date that no calendar here can; the file is still listed.
        day = local_time.day(file.changed) or "unknown"
        row = QTreeWidgetItem([shown, old_files.size_text(file.size), day])
        row.setToolTip(0, plain_tooltip(shown))
        row.setData(0, Qt.ItemDataRole.UserRole, file)
        row.setFlags(row.flags() | Qt.ItemFlag.ItemIsUserCheckable)
        ticked = self._ticks.get(file.path, file.suggested)
        row.setCheckState(0, _CHECKED if ticked else _UNCHECKED)
        return row

    def _rows(self) -> list[tuple[QTreeWidgetItem, OldFile]]:
        rows: list[tuple[QTreeWidgetItem, OldFile]] = []
        for i in range(self._tree.topLevelItemCount()):
            head = self._tree.topLevelItem(i)
            for j in range(head.childCount() if head is not None else 0):
                row = head.child(j) if head is not None else None
                file = (
                    row.data(0, Qt.ItemDataRole.UserRole) if row is not None else None
                )
                if row is not None and file is not None:  # not one that is left out
                    rows.append((row, file))
        return rows

    def ticked(self) -> tuple[OldFile, ...]:
        """The files whose box is ticked, in the order shown."""
        return tuple(f for row, f in self._rows() if row.checkState(0) == _CHECKED)

    def _on_item_changed(self, item: QTreeWidgetItem, _column: int) -> None:
        file = item.data(0, Qt.ItemDataRole.UserRole)
        if file is not None:  # a heading's own change arrives as its rows' changes
            self._ticks[file.path] = item.checkState(0) == _CHECKED
        self._say_total()

    def _say_total(self) -> None:
        """How much is ticked, and what the chosen age left out."""
        if self._worker is not None:
            return
        ticked = self.ticked()
        self._clear_button.setEnabled(bool(ticked))
        newer = len(self._files) - len(self._listed())
        if not self._files:
            text = "✓ There is nothing old to clean up."
        elif not self._listed():
            text = "✓ Nothing that old to clean up."
        else:
            size = old_files.size_text(sum(f.size for f in ticked))
            text = f"ⓘ {len(ticked)} ticked, {size}."
            kept = len(self._listed()) - len(ticked)
            if kept:
                text += f" {kept} {'is' if kept == 1 else 'are'} not ticked."
        if newer:
            text += (
                f" {newer} newer {'one is' if newer == 1 else 'ones are'} not listed."
            )
        if count := len(self._left_out):
            text += (
                f" {count} {'is' if count == 1 else 'are'} not offered now; the end of "
                "the list says why."
            )
        self._status_label.setText(text)

    # --- Looking and clearing ---------------------------------------------------

    def _look(self) -> None:
        worker = self._build_worker(())
        worker.scanned.connect(self._on_scanned)
        worker.finished.connect(self._on_look_finished)
        self._status_label.setText("Looking for old files…")
        self._start(worker, worker.scan)

    def _on_clear_clicked(self) -> None:
        files = self.ticked()
        if self._worker is not None or not files:  # a job is running
            return
        worker = self._build_worker(files)
        worker.clearing.connect(self._on_clearing)
        worker.finished.connect(self._on_cleared)
        self._start(worker, worker.clear)

    def _start(self, worker: OldFilesWorker, job: Callable[[], None]) -> None:
        self._worker = worker
        for widget in (self._clear_button, self._age, self._tree):
            widget.setEnabled(False)
        self._progress.setVisible(True)
        stop_thread(self._thread)  # the last job's, ended: see `_stop`
        self._thread = QThread(self)
        start_worker_thread(worker, self._thread, job)

    def _job_ended(self) -> None:
        self._worker = None
        self._progress.setVisible(False)
        self._age.setEnabled(True)
        self._tree.setEnabled(True)

    def _on_scanned(self, found: FoundFiles) -> None:
        if not self._closing:
            self._files = found.files
            self._left_out = found.left_out

    def _on_look_finished(self, _nothing: object) -> None:
        if self._closing:
            return
        self._job_ended()
        self._fill()
        announce(self._status_label, self._status_label.text())

    def _on_clearing(self, file: OldFile) -> None:
        if not self._closing:
            self._status_label.setText(f"⏳ Clearing {_shown(file.path)}…")

    def _on_cleared(self, done: ClearResult | None) -> None:
        if self._closing:
            return
        self._job_ended()
        if done is None:
            self._fill()
            self._status_label.setText(f"⚠ The clean-up stopped. {LOG_POINTER}")
            announce(self._status_label, self._status_label.text())
            return
        gone = {f.path for f in done.gone}
        self._why = {f.path: reason for f, reason in done.left}
        self._files = tuple(f for f in self._files if f.path not in gone)
        self._fill()
        self._status_label.setText(old_files.summary(done))
        announce(self._status_label, self._status_label.text())

    # --- Lifecycle --------------------------------------------------------------

    def _stop(self) -> None:
        # The worker asks its flag before every file, so this ends in moments; a
        # thread that still does not is ABANDONED with its reference kept (rule 9).
        # A finished job keeps `_thread` to here: dropped sooner, SIGABRT (R196).
        stop_thread(self._thread, self._worker)
        self._worker = None
        self._thread = None

    def reject(self) -> None:  # Qt override (Close / Esc)
        self._closing = True
        self._stop()
        super().reject()

    def closeEvent(self, event: object) -> None:  # noqa: N802 — Qt API
        self._closing = True
        self._stop()
        super().closeEvent(event)  # type: ignore[arg-type]


def _default_build_worker(files: tuple[OldFile, ...]) -> OldFilesWorker:
    """The real folders, with the music folder the settings name."""
    from platterpus.deps.user_locations import music_folder, rips_setting
    from platterpus.paths import CONFIG_PATH

    places = Places.current(music_folder(rips_setting(CONFIG_PATH)))
    return OldFilesWorker(places, files)
