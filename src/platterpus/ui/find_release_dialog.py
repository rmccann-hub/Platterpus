# SPDX-License-Identifier: GPL-3.0-only
"""Find the release by hand: search MusicBrainz, paste a link, or type a barcode (TASKS R207).

**What it is for (the owner's word of 2026-12-05, "Find the release by hand";
parity with dBpoweramp, XLD and Sound Juicer).** When MusicBrainz cannot match
the disc by its disc ID, the release can often still be found: a pressing whose
disc ID nobody attached, a release entered from its case. This window, opened
from Rip → *Find the release by hand…*, offers three ways to name it:

* **By words**: artist and album, either or both;
* **By link**: the address of the release's MusicBrainz page, or its ID;
* **By barcode**: the digits under the bars on the case.

What is typed is checked first, in ``release_query.py``, and a refusal is shown
here in words (and logged there) before anything is sent.

**Every request goes through the adapter, off the GUI thread.** The search and
each candidate's track list are fetched by ``ReleaseSearchWorker``
(``workers/mb_search_worker.py``) on this window's own ``QThread``, through the
``MusicBrainzClient`` adapter only (Critical rules 1 and 5). The thread is
stopped in :meth:`done` and :meth:`closeEvent`, the teardown hooks
``tests/test_qthread_ownership.py`` sweeps (CLAUDE.md rule 9); the main window
closes an open one first when it closes (``FindReleaseMixin``).

**How well each candidate fits the disc in hand, in words.** The *Fit with this
disc* column says, with a mark and words (``✓``, ``⚠``, ``ⓘ``, never colour
alone), how the candidate's track count and lengths compare with the disc's own
TOC (``release_fit.py``); the line under the list says it in full for the
selected one. The first ten plausible candidates' track lists are fetched by
themselves; selecting any other fetches it next.

**A release that does not fit is asked about before it is used.** *Use this
release* on a candidate whose lengths or count do not fit the disc opens a
question that says how, with *No* as the default; only *Yes* uses it. The
release is then loaded into the track list exactly as a disc-ID match is, every
cell still editable, and the rip report records how it was found
(``disc.release_found_by``).

All text that comes from MusicBrainz goes into table cells, which show text as
written, or into PlainText labels (Critical rule 12).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Final

from PySide6.QtCore import Qt, QThread
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QButtonGroup,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from platterpus.adapters.musicbrainz_client import (
    MusicBrainzClient,
    ReleaseDetail,
    ReleaseSummary,
)
from platterpus.release_fit import ReleaseFit, fit_of
from platterpus.release_query import (
    Barcode,
    ReleaseLink,
    ReleaseQuery,
    TextSearch,
    read_barcode,
    read_release_link,
    read_text_search,
)
from platterpus.submit_url_toc import DiscToc
from platterpus.ui import message_boxes
from platterpus.ui.dialogs.centering import CenteredDialog
from platterpus.workers.mb_search_worker import ReleaseSearchWorker

log = logging.getLogger(__name__)

#: How the release was found, as the rip report records it
#: (``disc.release_found_by``). The disc-ID path's own value is
#: ``FOUND_BY_DISC_ID`` (``ui/main_window_find_release.py``).
FOUND_BY_TEXT: Final[str] = "text_search"
FOUND_BY_LINK: Final[str] = "pasted_link"
FOUND_BY_BARCODE: Final[str] = "barcode"

#: The candidates table: (heading, ReleaseSummary attribute). The last column is
#: the fit, which is not an attribute; it is filled from `release_fit`.
_COLUMNS: Final[tuple[tuple[str, str], ...]] = (
    ("Title", "title"),
    ("Artist", "artist_credit"),
    ("Year", "date"),
    ("Country", "country"),
    ("Label", "label"),
    ("Catalog #", "catalog_number"),
    ("Barcode", "barcode"),
    ("Format", "medium_format"),
    ("Tracks", "track_count"),
    ("Fit with this disc", ""),
)
FIT_COLUMN: Final[int] = len(_COLUMNS) - 1


@dataclass(frozen=True)
class ChosenRelease:
    """What the window loads when the dialog is accepted."""

    detail: ReleaseDetail
    #: One of the ``FOUND_BY_*`` values.
    found_by: str
    fit: ReleaseFit


def _plain_label(text: str, parent: QWidget) -> QLabel:
    """A wrapping label that shows its text as written (Critical rule 12)."""
    label = QLabel(parent)
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setWordWrap(True)
    label.setText(text)
    return label


class FindReleaseDialog(CenteredDialog):
    """Modal window to find a release on MusicBrainz by words, link or barcode."""

    def __init__(
        self,
        client: MusicBrainzClient,
        *,
        disc_id: str,
        disc_track_count: int,
        disc_toc: DiscToc | None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Find the release by hand")
        self.setModal(True)
        self.resize(960, 520)
        # The disc in the drive, for the fit: its own lengths when its TOC was
        # read, else just the count the scan gave.
        self._disc_lengths: tuple[int, ...] | None = (
            disc_toc.track_lengths_ms() if disc_toc is not None else None
        )
        self._disc_count: int = (
            disc_toc.track_count if disc_toc is not None else disc_track_count
        )
        # The current search: its number, how it was asked, what it found.
        self._generation: int = 0
        self._found_by: str = ""
        self._candidates: list[ReleaseSummary] = []
        self._details: dict[str, ReleaseDetail] = {}
        # The candidate the person chose before its track list had arrived.
        self._waiting_to_use: str = ""
        self._chosen: ChosenRelease | None = None

        self._build_widgets()

        # The worker and its thread, made at the first search and kept for the
        # window's life (module docstring). Not at construction: a window
        # opened and closed without searching never starts a thread.
        self._client: MusicBrainzClient = client
        self._disc_id: str = disc_id
        self._closed: bool = False
        self._search_worker: ReleaseSearchWorker | None = None
        self._search_thread: QThread | None = None

    def _ensure_search_thread(self) -> ReleaseSearchWorker | None:
        """The running worker, started now if this is the first search."""
        if self._closed:
            return None
        if self._search_worker is not None:
            return self._search_worker
        worker = ReleaseSearchWorker(self._client, self._disc_id, self._disc_count)
        self._search_thread = QThread(self)
        self._search_thread.setObjectName("ReleaseSearchWorker")
        worker.moveToThread(self._search_thread)
        worker.candidates_found.connect(self._on_candidates)
        worker.detail_found.connect(self._on_detail)
        worker.detail_failed.connect(self._on_detail_failed)
        worker.search_failed.connect(self._on_search_failed)
        self._search_worker = worker
        self._search_thread.start()
        return worker

    # --- Construction ----------------------------------------------------------

    def _build_widgets(self) -> None:
        root = QVBoxLayout(self)
        tracks = f"{self._disc_count} tracks" if self._disc_count > 0 else "its tracks"
        root.addWidget(
            _plain_label(
                "Find this disc's release on MusicBrainz when it was not matched by "
                f"its disc ID. The disc in the drive has {tracks}; each release "
                "found says how well it fits them.",
                self,
            )
        )
        # Three ways to name the release. Radio buttons: a scroll over them
        # cannot change the choice (CLAUDE.md: a gesture never changes a value).
        modes = QHBoxLayout()
        self._mode_group: QButtonGroup = QButtonGroup(self)
        self._pages: QStackedWidget = QStackedWidget(self)
        self._artist_edit: QLineEdit = QLineEdit(self)
        self._album_edit: QLineEdit = QLineEdit(self)
        self._link_edit: QLineEdit = QLineEdit(self)
        self._barcode_edit: QLineEdit = QLineEdit(self)
        self._link_edit.setPlaceholderText("https://musicbrainz.org/release/…")
        self._barcode_edit.setPlaceholderText("the 12 or 13 digits under the bars")
        pages: tuple[tuple[str, tuple[tuple[str, QLineEdit], ...]], ...] = (
            (
                "By &words",
                (("Artist:", self._artist_edit), ("Album:", self._album_edit)),
            ),
            ("By &link", (("Release link or ID:", self._link_edit),)),
            ("By bar&code", (("Barcode:", self._barcode_edit),)),
        )
        for index, (title, fields) in enumerate(pages):
            button = QRadioButton(title, self)
            self._mode_group.addButton(button, index)
            modes.addWidget(button)
            page = QWidget(self._pages)
            form = QFormLayout(page)
            form.setContentsMargins(0, 0, 0, 0)
            for caption, edit in fields:
                label = _plain_label(caption, page)
                label.setBuddy(edit)
                edit.setAccessibleName(caption.rstrip(":"))
                edit.returnPressed.connect(self._on_search)
                form.addRow(label, edit)
            self._pages.addWidget(page)
        modes.addStretch(1)
        self._search_button: QPushButton = QPushButton("&Search", self)
        self._search_button.clicked.connect(self._on_search)
        modes.addWidget(self._search_button)
        root.addLayout(modes)
        root.addWidget(self._pages)
        self._mode_group.idToggled.connect(self._on_mode_toggled)
        first = self._mode_group.button(0)
        if first is not None:
            first.setChecked(True)

        # What happened: a refused input, a search under way, MusicBrainz's own
        # failure sentence. Always words with a mark, PlainText.
        self._status: QLabel = _plain_label("", self)
        self._status.setObjectName("findReleaseStatus")
        root.addWidget(self._status)

        self._table: QTableWidget = QTableWidget(0, len(_COLUMNS), self)
        self._table.setAccessibleName("Releases found on MusicBrainz")
        self._table.setHorizontalHeaderLabels([heading for heading, _ in _COLUMNS])
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setWordWrap(True)
        self._table.verticalHeader().setVisible(False)
        header = self._table.horizontalHeader()
        for column in range(len(_COLUMNS)):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self._table.itemSelectionChanged.connect(self._on_selection_changed)
        root.addWidget(self._table, stretch=1)

        # The selected candidate's fit, in full.
        self._fit_line: QLabel = _plain_label("", self)
        self._fit_line.setObjectName("findReleaseFit")
        root.addWidget(self._fit_line)

        self._buttons: QDialogButtonBox = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        self._use_button: QPushButton = self._buttons.button(
            QDialogButtonBox.StandardButton.Ok
        )
        self._use_button.setText("&Use this release")
        # Enter in a field searches; it must never use a release by accident.
        self._use_button.setAutoDefault(False)
        self._use_button.setDefault(False)
        self._use_button.setEnabled(False)
        self._search_button.setDefault(True)
        self._buttons.accepted.connect(self._on_use)
        self._buttons.rejected.connect(self.reject)
        root.addWidget(self._buttons)

    # --- Public surface ----------------------------------------------------------

    def chosen(self) -> ChosenRelease | None:
        """The release to load, once accepted; None otherwise."""
        return self._chosen

    def set_mode(self, mode: int) -> None:
        """Choose words (0), link (1) or barcode (2), as the radio buttons do."""
        button = self._mode_group.button(mode)
        if button is not None:
            button.setChecked(True)

    def fit_for(self, row: int) -> ReleaseFit | None:
        """Row ``row``'s fit as the table shows it; None past the end."""
        if not 0 <= row < len(self._candidates):
            return None
        summary = self._candidates[row]
        detail = self._details.get(summary.mbid)
        return fit_of(
            detail.summary if detail is not None else summary,
            detail.tracks if detail is not None else None,
            self._disc_lengths,
            self._disc_count,
        )

    # --- Teardown (CLAUDE.md rule 9) ----------------------------------------------

    def done(self, result: int) -> None:
        """Stop the search thread on every way out: accept, reject, Esc."""
        self._stop_search()
        super().done(result)

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 — Qt API
        """Stop the search thread when the window is closed from outside."""
        self._stop_search()
        super().closeEvent(event)

    def _stop_search(self) -> None:
        """Cancel the worker, quit its thread, wait briefly, else abandon it.

        ``stop_thread`` calls the worker's ``cancel()`` (no request starts after
        it), quits the thread's event loop, where the worker waits between
        fetches, and abandons the thread if one request is still in flight.
        """
        from platterpus.workers import stop_thread

        self._closed = True  # no search starts a thread after this
        if self._search_thread is None:
            return
        stop_thread(self._search_thread, self._search_worker)
        self._search_thread = None
        self._search_worker = None

    # --- Searching ------------------------------------------------------------------

    def _on_mode_toggled(self, mode: int, checked: bool) -> None:
        if not checked:
            return
        self._pages.setCurrentIndex(mode)
        focus = (self._artist_edit, self._link_edit, self._barcode_edit)[mode]
        focus.setFocus()

    def _read_query(self) -> tuple[ReleaseQuery, str] | str:
        """The query the current mode's fields make, and how; or the refusal."""
        mode = self._mode_group.checkedId()
        result: ReleaseQuery | object
        if mode == 1:
            result, found_by = read_release_link(self._link_edit.text()), FOUND_BY_LINK
        elif mode == 2:
            result, found_by = read_barcode(self._barcode_edit.text()), FOUND_BY_BARCODE
        else:
            result = read_text_search(self._artist_edit.text(), self._album_edit.text())
            found_by = FOUND_BY_TEXT
        if isinstance(result, TextSearch | ReleaseLink | Barcode):
            return result, found_by
        return str(getattr(result, "reason", "That cannot be searched."))

    def _on_search(self) -> None:
        """Check what was typed and, if it is good, send it to the worker."""
        read = self._read_query()
        if isinstance(read, str):
            self._status.setText(f"⚠ {read}")
            return
        query, found_by = read
        worker = self._ensure_search_thread()
        if worker is None:
            return
        self._generation += 1
        self._found_by = found_by
        self._candidates = []
        self._details = {}
        self._waiting_to_use = ""
        self._table.setRowCount(0)
        self._fit_line.setText("")
        self._use_button.setEnabled(False)
        self._status.setText("ⓘ Asking MusicBrainz…")
        log.info(
            "find the release by hand: search %d (%s) sent", self._generation, found_by
        )
        worker.search_requested.emit(self._generation, query)

    # --- Results (queued from the worker's thread) -------------------------------------

    def _on_candidates(self, generation: int, found: list[ReleaseSummary]) -> None:
        if generation != self._generation:
            return
        self._candidates = list(found)
        self._table.setRowCount(len(self._candidates))
        for row, summary in enumerate(self._candidates):
            for column, (_, attribute) in enumerate(_COLUMNS[:FIT_COLUMN]):
                value = getattr(summary, attribute, "")
                self._set_cell(row, column, "" if value is None else str(value))
            self._refresh_fit(row)
        if not self._candidates:
            self._status.setText(
                "ⓘ MusicBrainz found no release for that. Try fewer or other "
                "words, the barcode, or a link to the release's page."
            )
            return
        self._status.setText(
            f"ⓘ MusicBrainz found {len(self._candidates)} "
            f"release{'s' if len(self._candidates) != 1 else ''}. Select one to "
            "see how it fits the disc, then choose Use this release."
        )
        self._table.selectRow(0)

    def _on_detail(self, generation: int, mbid: str, detail: ReleaseDetail) -> None:
        if generation != self._generation:
            return
        self._details[mbid] = detail
        for row, summary in enumerate(self._candidates):
            if summary.mbid == mbid:
                self._refresh_fit(row)
        self._on_selection_changed()
        if self._waiting_to_use == mbid:
            self._waiting_to_use = ""
            self._use(detail)

    def _on_detail_failed(self, generation: int, mbid: str, message: str) -> None:
        if generation != self._generation:
            return
        if self._waiting_to_use == mbid:
            self._waiting_to_use = ""
            self._status.setText(
                "⚠ The release's track list could not be fetched, so it "
                f"cannot be checked or used. MusicBrainz said: {message}"
            )
            self._on_selection_changed()

    def _on_search_failed(self, generation: int, message: str) -> None:
        if generation != self._generation:
            return
        self._status.setText(
            f"⚠ The search did not complete. MusicBrainz said: {message}"
        )

    # --- Choosing -------------------------------------------------------------------------

    def _selected_row(self) -> int:
        row = self._table.currentRow()
        return row if 0 <= row < len(self._candidates) else -1

    def _on_selection_changed(self) -> None:
        row = self._selected_row()
        fit = self.fit_for(row)
        self._fit_line.setText(fit.words if fit is not None else "")
        self._use_button.setEnabled(row >= 0 and not self._waiting_to_use)
        if row >= 0 and self._search_worker is not None:
            # Its track list next, if it has not come: the fit needs it.
            self._search_worker.prioritise(self._generation, self._candidates[row].mbid)

    def _on_use(self) -> None:
        """Use the selected release: fetch its track list first if need be."""
        row = self._selected_row()
        if row < 0:
            return
        mbid = self._candidates[row].mbid
        detail = self._details.get(mbid)
        if detail is not None:
            self._use(detail)
            return
        self._waiting_to_use = mbid
        self._use_button.setEnabled(False)
        self._status.setText(
            "ⓘ Fetching this release's track list, to check it against the "
            "disc before it is used…"
        )
        if self._search_worker is not None:
            self._search_worker.prioritise(self._generation, mbid)

    def _use(self, detail: ReleaseDetail) -> None:
        """Ask first if it does not fit the disc; then accept with it."""
        fit = fit_of(
            detail.summary, detail.tracks, self._disc_lengths, self._disc_count
        )
        if fit.needs_warning:
            answer = message_boxes.question(
                self,
                "Use a release that does not fit the disc?",
                f"{fit.words}\n\nIts titles may belong to another pressing, and "
                "the rip would be tagged with them. You can edit every title "
                "before ripping.\n\nUse this release anyway?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                log.info(
                    "find the release by hand: %s does not fit (%s); not used",
                    detail.summary.mbid,
                    fit.state,
                )
                self._on_selection_changed()
                return
            log.info(
                "find the release by hand: %s does not fit (%s); used at the "
                "person's word",
                detail.summary.mbid,
                fit.state,
            )
        self._chosen = ChosenRelease(detail=detail, found_by=self._found_by, fit=fit)
        self.accept()

    # --- Internals ---------------------------------------------------------------------------

    def _set_cell(self, row: int, column: int, text: str) -> None:
        item = QTableWidgetItem(text)
        item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        self._table.setItem(row, column, item)

    def _refresh_fit(self, row: int) -> None:
        fit = self.fit_for(row)
        if fit is not None:
            self._set_cell(row, FIT_COLUMN, fit.short)
