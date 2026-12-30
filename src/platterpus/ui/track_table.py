"""Editable track table for pre-rip metadata.

Composite widget — album-level fields above a QTableView of per-track
data, backed by a custom QAbstractTableModel. The main window populates
the table from a ReleaseDetail and reads back the user-edited metadata
before kicking off a rip.

Layout:
  Album artist:  [_____________]
  Album title:   [_____________]
  Year:          [____]

  ┌─#─┬─Title──────────────┬─Artist──────────┬─Length─┐
  │ 1 │ Speak to Me        │ Pink Floyd      │  1:07  │
  │ 2 │ Breathe            │ Pink Floyd      │  2:45  │
  ...

Editable columns: Title, Artist. Track number and length are read-only.

**It is the window's only track list** (UX review of 0.7.127, M2; TASKS R179).
After a rip it gains a **Verified** column (``✓ 200 matching rips``,
``⚠ Mismatch``) and three detail columns that stay hidden until asked for
(AccurateRip v1, AccurateRip v2, EAC CRC: a right-click on the column headings,
or on a row, shows them), and its Status column takes the rip's per-track
verdict. Every one of those cells is rendered by ``ui/track_results.py``; this
widget only shows them (:meth:`TrackTable.set_results`). Before, a second results
table in the rip pane listed the same tracks with different status words.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, replace

from PySide6.QtCore import (
    QAbstractTableModel,
    QModelIndex,
    QPersistentModelIndex,
    QPoint,
    Qt,
    Signal,
)
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFormLayout,
    QHeaderView,
    QLineEdit,
    QMenu,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from platterpus.adapters import cyanrip_shared_names
from platterpus.adapters.cyanrip_name_lengths import (
    RipNaming,
    describe,
    log_overlong,
    overlong_names_for,
)
from platterpus.adapters.musicbrainz_client import ReleaseDetail, TrackSummary
from platterpus.finish_wording import RIP_ONLY_THESE
from platterpus.settings_validation import path_reference_issue, path_segment_issue
from platterpus.ui.plain_text import plain_tooltip
from platterpus.ui.track_results import Cell, TrackResultCells

# Qt's model/view API types every index/parent argument as this union, so our
# QAbstractTableModel overrides must annotate it the same way or mypy flags an
# LSP (Liskov) violation. Both member types expose the .isValid()/.row()/
# .column() we actually call, so widening the annotation is a pure signature
# match — no behaviour change (Qt still passes a plain QModelIndex at runtime).
# The explicit alias is load-bearing: mypy 2.3 stopped inferring a bare
# ``X | Y`` assignment of these Qt wrapper types as a type alias and started
# rejecting it wherever it was used as an annotation. A `type` statement since
# Python 3.12 became the floor (2026-11-02); it was a `TypeAlias` annotation.
type _Index = QModelIndex | QPersistentModelIndex

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class AlbumMetadata:
    """Album-level fields edited above the track table."""

    artist: str = ""
    title: str = ""
    year: str = ""


# Column layout. Defined once so the model + view + tests share it. The leading
# "Rip?" column is a per-track checkbox (which tracks to rip → cyanrip `-l`).
# The four after Status are the rip's results (R179/R181): hidden until a rip
# has given them something, and the last three hidden until asked for.
_COLUMNS: list[str] = [
    "Rip?",
    "#",
    "Title",
    "Artist",
    "Length",
    "Status",
    "Verified",
    "AccurateRip v1",
    "AccurateRip v2",
    "EAC CRC",
]
_COL_RIP: int = 0
_COL_NUMBER: int = 1
_COL_TITLE: int = 2
_COL_ARTIST: int = 3
_COL_LENGTH: int = 4
_COL_STATUS: int = 5
_COL_VERIFIED: int = 6
_COL_AR_V1: int = 7
_COL_AR_V2: int = 8
_COL_CRC: int = 9
_EDITABLE_COLS: set[int] = {_COL_TITLE, _COL_ARTIST}
#: The columns only a finished rip fills: Verified, then the detail columns.
RESULT_COLUMNS: tuple[int, ...] = (_COL_VERIFIED, _COL_AR_V1, _COL_AR_V2, _COL_CRC)
#: The detail columns, hidden by default (UX review V3: "AR v1", "one frame only
#: (200)" and a hex CRC with "~" were the databases' internals on the main
#: screen). The EAC-style view a person asks for, and every word is in the
#: Verified cell's tooltip either way.
DETAIL_COLUMNS: tuple[int, ...] = (_COL_AR_V1, _COL_AR_V2, _COL_CRC)
#: The headers' tooltips: what each results column holds.
_HEADER_TIPS: dict[int, str] = {
    _COL_VERIFIED: (
        "Whether the track is verified: AccurateRip's answer, or CTDB's where "
        "AccurateRip has none. Point at a cell for the detail; right-click a "
        "column heading to show the AccurateRip and CRC columns."
    ),
    _COL_AR_V1: "AccurateRip's version 1 checksum result: its confidence of the "
    "database's best for this track.",
    _COL_AR_V2: "AccurateRip's version 2 checksum result.",
    _COL_CRC: "The track's CRC32 as EAC computes it (its Copy CRC), to compare "
    "with an EAC log. ✓ verified and copy OK; ~ only one frame matched.",
}
#: The action, in the header's and the rows' right-click menus, that shows or
#: hides the detail columns.
SHOW_DETAIL_TEXT: str = "Show AccurateRip and CRC columns"
#: The rows' right-click item that opens the tag view (TASKS R351).
TAGS_MENU_TEXT: str = "Show the tags…"

# Per-track live rip status, shown in the Status column as it advances. Symbol
# AND text (not colour alone) per docs/ux-design-principles.md #10; pending shows
# nothing so a not-yet-ripping list stays uncluttered.
STATUS_PENDING: str = "pending"
STATUS_RIPPING: str = "ripping"
STATUS_DONE: str = "done"
#: A track the rip was reading when it ended without finishing it (a cancel, a
#: failure). Its row kept "⟳ Ripping" after the rip had stopped (TASKS R113).
STATUS_STOPPED: str = "stopped"
#: A track whose reads the person stopped with *Stop this track* (TASKS R49): their
#: choice, so ⓘ, never ⚠. cyanrip then prints its outcome line, which must not
#: turn it back into "✓ Done" (`mark_track_done`).
STATUS_STOPPED_ON_REQUEST: str = "stopped_on_request"
_STATUS_DISPLAY: dict[str, str] = {
    STATUS_RIPPING: "⟳ Ripping",
    STATUS_DONE: "✓ Done",
    STATUS_STOPPED: "⚠ Stopped",
    STATUS_STOPPED_ON_REQUEST: "ⓘ Stopped on request",
}

# --- Column widths: measured once per disc, never during a rip -------------------
#
# WHY THIS IS NOT `ResizeToContents`, which is what it used to be. That mode
# re-measures whenever the data changes, and the Status column's data changes on
# EVERY track transition — so the whole table re-laid-out mid-rip. Measured on the
# 14-track reference disc at a 900 px window (2026-08-05, after the maintainer
# reported the columns "eating the width"):
#
#     pending   Rip?=33  #=26  Title=370  Artist=369  Length=52  Status=48
#     ripping   Rip?=33  #=26  Title=360  Artist=360  Length=52  Status=67
#     done      Rip?=33  #=26  Title=367  Artist=367  Length=52  Status=53
#
# Status swings 48 -> 67 -> 53 as one track advances, and the two stretch columns
# give and take to absorb it — so the Title text the user is reading shifts sideways
# roughly **twice per track**, 28 times over a disc. Nothing is broken; it just
# never sits still, which reads as the layout being unstable rather than as a bar
# advancing.
#
# So: every column except Title gets a width computed from the widest string it can
# ever hold, and only Title stretches. The widths are derived from the SAME tables
# the cells render from (`_STATUS_DISPLAY.values()`, `_COLUMNS`), so a new status
# string widens the column automatically — a hand-maintained list of specimen
# strings would be a second copy to keep in sync, and it would go stale silently.
#
# Padding for the cell's own margins plus the frame; measured empirically rather
# than derived, because the exact figure is style-dependent and only needs to be
# generous enough that no text is clipped.
_COL_PAD_PX: int = 16
# The widest track number a Red Book CD can carry is 99, so sizing to "99" makes a
# 9-track disc and a 14-track disc render identically — otherwise the `#` column
# changes width between discs for no reason the user can see.
_WIDEST_TRACK_NUMBER: str = "99"
# The widest length string: a CD tops out near 80 minutes, so two digits of minutes
# is the ceiling. "00:00" is wider than "9:99" in any proportional font.
_WIDEST_LENGTH: str = "00:00"
# Artist starts sized to its content but never takes more than this share of the
# table, so a compilation with long artist credits cannot squeeze Title out. The
# user can still drag it — Artist is Interactive, not Fixed.
_ARTIST_MAX_FRACTION: float = 0.32


def status_column_width(measure: Callable[[str], int], pad: int = _COL_PAD_PX) -> int:
    """Width the Status column needs to hold ANY status it can ever show.

    ``measure`` is a text-width function (in practice ``QFontMetrics
    .horizontalAdvance``); injected so this is a pure, directly testable function
    rather than something only observable through a laid-out widget.

    Derived from ``_STATUS_DISPLAY`` itself, so adding a status string cannot leave
    this width behind. Pure; never raises.
    """
    candidates = [_COLUMNS[_COL_STATUS], *_STATUS_DISPLAY.values()]
    return max(measure(text) for text in candidates) + pad


def fixed_column_widths(
    measure: Callable[[str], int], pad: int = _COL_PAD_PX
) -> dict[int, int]:
    """Width for every column that must NOT resize itself, keyed by column index.

    Excludes Title (which stretches) and Artist (whose width depends on the disc's
    own data — see `artist_column_width`). Pure; never raises.
    """
    return {
        _COL_RIP: measure(_COLUMNS[_COL_RIP]) + pad,
        _COL_NUMBER: max(measure(_COLUMNS[_COL_NUMBER]), measure(_WIDEST_TRACK_NUMBER))
        + pad,
        _COL_LENGTH: max(measure(_COLUMNS[_COL_LENGTH]), measure(_WIDEST_LENGTH)) + pad,
        _COL_STATUS: status_column_width(measure, pad),
    }


def artist_column_width(
    measure: Callable[[str], int],
    artists: Iterable[str],
    available_px: int,
    pad: int = _COL_PAD_PX,
) -> int:
    """Initial width for the Artist column: what its content needs, capped.

    An album where every row reads "The Police" needs ~70 px and used to be handed
    half the table, because two `Stretch` columns split the remainder evenly and
    Title is the column with the varied, long text. Sized to content instead, with
    a ceiling of `_ARTIST_MAX_FRACTION` of the table so a compilation's long artist
    credits still cannot crowd Title out.

    `available_px` <= 0 (a widget not laid out yet) means "no ceiling known", so the
    content width stands. Pure; never raises.
    """
    needed = max(
        [measure(_COLUMNS[_COL_ARTIST]), *(measure(a) for a in artists if a)] or [0]
    )
    needed += pad
    if available_px > 0:
        return min(needed, int(available_px * _ARTIST_MAX_FRACTION))
    return needed


def designed_column_widths(
    measure: Callable[[str], int], artists: Iterable[str], viewport_px: int
) -> dict[int, int]:
    """Every column's width as this design sets it, keyed by index; Title absent.

    The one place the parts above are put together: the fixed columns first,
    then Artist, capped at its share of what the fixed columns leave of a
    ``viewport_px``-wide table. :meth:`TrackTable._apply_column_widths` applies
    it, and the conformance matrix reads it to tell a cell the design chose to
    cut (Artist at its cap) from one a layout fault cut, so the two cannot
    disagree about what the design is. Title is absent because it stretches
    over whatever is left. Pure; never raises.
    """
    widths = fixed_column_widths(measure)
    remaining = max(0, viewport_px - sum(widths.values()))
    widths[_COL_ARTIST] = artist_column_width(measure, artists, remaining)
    return widths


def _format_length(ms: int | None) -> str:
    """Render a track length in milliseconds as MM:SS."""
    if ms is None or ms < 0:
        return ""
    total_seconds = round(ms / 1000)
    minutes, seconds = divmod(total_seconds, 60)
    return f"{minutes:d}:{seconds:02d}"


class TrackTableModel(QAbstractTableModel):
    """QAbstractTableModel backing the track table.

    Holds a list of TrackSummary; allows editing of Title and Artist.
    TrackSummary is frozen, so edits go through dataclasses.replace.
    """

    # Emitted whenever the "Rip?" checkbox selection changes: (selected, total).
    # The main window uses it to reflect "Rip N of M" and block a zero-selection
    # start. Defined at class scope so it's a real Qt signal on the model.
    selection_changed = Signal(int, int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._tracks: list[TrackSummary] = []
        # Read-only lock, set while a rip is in flight. Blocks editing and the
        # Rip? checkbox WITHOUT disabling the widget — see `flags`.
        self._locked: bool = False
        # Live per-track rip status keyed by 1-based track number; absent = pending.
        self._status: dict[int, str] = {}
        # Which tracks the user wants ripped, keyed by 1-based track number.
        # Every track starts ticked (the common "rip the whole disc" case);
        # unticking a row drops it from the rip (cyanrip `-l`). A number absent
        # from this map is treated as selected (so a freshly-set list is all-on).
        self._selected: dict[int, bool] = {}
        # The last rip's per-track results, keyed by track number (R179/R181).
        # Empty until a rip finishes; cleared with the tracks and at a rip's
        # start, so a result never describes another disc or another rip.
        self._results: dict[int, TrackResultCells] = {}

    # --- Public surface ---

    def artist_credits(self) -> list[str]:
        """Every row's Artist text, for sizing that column to its real content.

        Reads the model rather than the ReleaseDetail so it reflects the user's
        edits and any album-artist propagation, not just what MusicBrainz sent.
        """
        return [t.artist_credit for t in self._tracks]

    def set_tracks(self, tracks: Sequence[TrackSummary]) -> None:
        """Replace the current track list. Resets the view, rip status, and
        selection (every track ticked)."""
        self.beginResetModel()
        self._tracks = list(tracks)
        self._status = {}
        self._selected = {t.number: True for t in self._tracks}
        self._results = {}
        self.endResetModel()
        self.selection_changed.emit(self.selected_count(), len(self._tracks))

    # --- Rip selection ("Rip?" checkboxes) ---

    def _is_selected(self, track_number: int) -> bool:
        """True if `track_number` is ticked (absent = ticked by default)."""
        return self._selected.get(track_number, True)

    def selected_track_numbers(self) -> list[int]:
        """The 1-based track numbers currently ticked, in track order."""
        return [t.number for t in self._tracks if self._is_selected(t.number)]

    def selected_count(self) -> int:
        """How many tracks are ticked."""
        return sum(1 for t in self._tracks if self._is_selected(t.number))

    def set_all_selected(self, selected: bool) -> None:
        """Tick (or untick) every track at once."""
        if not self._tracks:
            return
        self._selected = {t.number: selected for t in self._tracks}
        self._emit_selection_column_changed()

    def set_only_selected(self, track_numbers: Sequence[int]) -> None:
        """Tick exactly `track_numbers` (a set) and untick the rest.

        Backs the right-click "Rip only these" action: the highlighted rows
        become the whole rip selection.
        """
        if not self._tracks:
            return
        wanted = set(track_numbers)
        self._selected = {t.number: (t.number in wanted) for t in self._tracks}
        self._emit_selection_column_changed()

    def set_selected(self, track_numbers: Sequence[int], selected: bool) -> None:
        """Tick or untick a specific set of tracks, leaving the others as-is."""
        if not self._tracks:
            return
        for n in track_numbers:
            self._selected[n] = selected
        self._emit_selection_column_changed()

    def _emit_selection_column_changed(self) -> None:
        """Repaint the whole Rip? column and announce the new count."""
        if self._tracks:
            top = self.index(0, _COL_RIP)
            bottom = self.index(len(self._tracks) - 1, _COL_RIP)
            self.dataChanged.emit(top, bottom, [Qt.ItemDataRole.CheckStateRole])
        self.selection_changed.emit(self.selected_count(), len(self._tracks))

    def set_track_status(self, track_number: int, status: str) -> None:
        """Set the live rip status for a 1-based `track_number` and refresh its
        Status cell. Out-of-range numbers are ignored (never raises)."""
        row = track_number - 1
        if row < 0 or row >= len(self._tracks):
            return
        self._status[track_number] = status
        cell = self.index(row, _COL_STATUS)
        self.dataChanged.emit(cell, cell, [Qt.ItemDataRole.DisplayRole])

    def track_status(self, track_number: int) -> str:
        """The live rip status of `track_number`; pending when none was set."""
        return self._status.get(track_number, STATUS_PENDING)

    def stop_unfinished(self) -> None:
        """Mark every track still "ripping" as stopped: the rip has ended."""
        for number, status in list(self._status.items()):
            if status == STATUS_RIPPING:
                self.set_track_status(number, STATUS_STOPPED)

    def reset_statuses(self) -> None:
        """Clear every track's rip status back to pending (called at rip start)."""
        if not self._status:
            return
        self._status = {}
        if self._tracks:
            top = self.index(0, _COL_STATUS)
            bottom = self.index(len(self._tracks) - 1, _COL_STATUS)
            self.dataChanged.emit(top, bottom, [Qt.ItemDataRole.DisplayRole])

    def tracks(self) -> list[TrackSummary]:
        """Return the current track list (with any user edits applied)."""
        return list(self._tracks)

    def set_results(self, results: Mapping[int, TrackResultCells]) -> None:
        """Show a rip's per-track results (empty clears them).

        Display only: never a tag, never a selection, so it is allowed while a
        rip holds the table (the results land as the rip ends). A number with no
        row (a track the table does not list) is ignored.
        """
        self._results = dict(results)
        if self._tracks:
            top = self.index(0, _COL_STATUS)
            bottom = self.index(len(self._tracks) - 1, _COL_CRC)
            self.dataChanged.emit(
                top,
                bottom,
                [Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole],
            )

    def has_results(self) -> bool:
        """True while some listed track carries a rip result."""
        return any(t.number in self._results for t in self._tracks)

    def result_for(self, track_number: int) -> TrackResultCells | None:
        """The result cells shown for ``track_number``, or None."""
        return self._results.get(track_number)

    def _result_cell(self, track_number: int, col: int) -> Cell | None:
        """The results cell at ``col`` for a track, or None when there is none."""
        result = self._results.get(track_number)
        if result is None:
            return None
        return {
            _COL_STATUS: result.status,
            _COL_VERIFIED: result.verified,
            _COL_AR_V1: result.ar_v1,
            _COL_AR_V2: result.ar_v2,
            _COL_CRC: result.crc,
        }.get(col)

    def set_all_artists(self, artist: str) -> None:
        """Set every track's artist to `artist` (album-artist propagation).

        Overwrites per-track artists in place and refreshes the Artist
        column. Callers invoke this when the album-artist field changes;
        the user can then still edit individual rows afterward.
        """
        if not self._tracks:
            return
        self._tracks = [replace(track, artist_credit=artist) for track in self._tracks]
        top = self.index(0, _COL_ARTIST)
        bottom = self.index(len(self._tracks) - 1, _COL_ARTIST)
        self.dataChanged.emit(top, bottom, [Qt.ItemDataRole.DisplayRole])

    # --- QAbstractTableModel overrides ---

    def rowCount(self, parent: _Index = QModelIndex()) -> int:  # noqa: N802 — Qt override
        return 0 if parent.isValid() else len(self._tracks)

    def columnCount(self, parent: _Index = QModelIndex()) -> int:  # noqa: N802 — Qt override
        return 0 if parent.isValid() else len(_COLUMNS)

    def headerData(  # noqa: N802 — QAbstractTableModel override
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> object:
        if orientation != Qt.Orientation.Horizontal:
            return None
        if role == Qt.ItemDataRole.DisplayRole:
            return _COLUMNS[section]
        if role == Qt.ItemDataRole.ToolTipRole and section in _HEADER_TIPS:
            return _HEADER_TIPS[section]
        return None

    def data(
        self,
        index: _Index,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> object:
        if not index.isValid():
            return None
        col = index.column()
        # The Rip? column is a checkbox — its state lives in CheckStateRole, and
        # it shows no text (DisplayRole falls through to None below).
        if col == _COL_RIP and role == Qt.ItemDataRole.CheckStateRole:
            track = self._tracks[index.row()]
            return (
                Qt.CheckState.Checked
                if self._is_selected(track.number)
                else Qt.CheckState.Unchecked
            )
        if role == Qt.ItemDataRole.ToolTipRole:
            # The ripper's and the databases' words can hold a `<`, so every
            # tooltip goes through `plain_tooltip` (Critical rule #12, inbound).
            cell = self._result_cell(self._tracks[index.row()].number, col)
            return plain_tooltip(cell.tip) if cell is not None and cell.tip else None
        if role not in (
            Qt.ItemDataRole.DisplayRole,
            Qt.ItemDataRole.EditRole,
        ):
            return None
        track = self._tracks[index.row()]
        result = self._result_cell(track.number, col)
        if result is not None:
            # After a rip the Status column shows the rip's per-track verdict
            # (which may be ⚠ over a track the live column called done), and
            # the results columns their cells.
            return result.text
        if col in RESULT_COLUMNS:
            return None
        if col == _COL_RIP:
            return None  # checkbox only — no text beside it
        if col == _COL_NUMBER:
            return str(track.number)
        if col == _COL_TITLE:
            return track.title
        if col == _COL_ARTIST:
            return track.artist_credit
        if col == _COL_LENGTH:
            return _format_length(track.length_ms)
        if col == _COL_STATUS:
            return _STATUS_DISPLAY.get(
                self._status.get(track.number, STATUS_PENDING), ""
            )
        return None

    def setData(  # noqa: N802 — QAbstractTableModel override
        self,
        index: _Index,
        value: object,
        role: int = Qt.ItemDataRole.EditRole,
    ) -> bool:
        if not index.isValid():
            return False
        col = index.column()
        # Toggling the Rip? checkbox (Qt sends CheckStateRole with a CheckState).
        if col == _COL_RIP and role == Qt.ItemDataRole.CheckStateRole:
            track = self._tracks[index.row()]
            self._selected[track.number] = Qt.CheckState(value) == Qt.CheckState.Checked
            self.dataChanged.emit(index, index, [Qt.ItemDataRole.CheckStateRole])
            self.selection_changed.emit(self.selected_count(), len(self._tracks))
            return True
        if role != Qt.ItemDataRole.EditRole:
            return False
        if col not in _EDITABLE_COLS:
            return False
        text = str(value) if value is not None else ""
        row = index.row()
        existing = self._tracks[row]
        if col == _COL_TITLE:
            self._tracks[row] = replace(existing, title=text)
        elif col == _COL_ARTIST:
            self._tracks[row] = replace(existing, artist_credit=text)
        self.dataChanged.emit(index, index, [role])
        return True

    def flags(self, index: _Index) -> Qt.ItemFlag:
        base = super().flags(index)
        # A locked model grants no editing and no checkbox — but stays ENABLED
        # and selectable, so the view still scrolls and the user can still read
        # and select rows. Disabling the widget instead is what made the track
        # list unscrollable during a rip, which is precisely when it is the most
        # interesting thing on screen (user report, 2026-08-02).
        if self._locked:
            return base
        col = index.column()
        if col == _COL_RIP:
            # A user-checkable cell — the checkbox toggles the track's rip
            # selection. Still selectable/enabled so keyboard Space toggles it.
            return base | Qt.ItemFlag.ItemIsUserCheckable
        if col in _EDITABLE_COLS:
            return base | Qt.ItemFlag.ItemIsEditable
        return base

    def set_locked(self, locked: bool) -> None:
        """Make every cell read-only (or editable again) without disabling it.

        Emits ``layoutChanged`` so open editors close and the view re-queries
        ``flags``; a plain attribute set would leave a mid-edit cell editable.
        """
        if self._locked == locked:
            return
        self._locked = locked
        self.layoutChanged.emit()

    def is_locked(self) -> bool:
        """True while a rip holds the table (see ``TrackTable.set_locked``)."""
        return self._locked


class TrackTable(QWidget):
    """Composite widget: album-level fields + track table."""

    # Re-emitted from the model: (selected, total) whenever the Rip? checkboxes
    # change. The main window connects this to reflect "Rip N of M" on the Start
    # button and to block a start when nothing's ticked.
    selection_changed = Signal(int, int)
    #: The right-click menu's *Show the tags…* (TASKS R351), with the track
    #: numbers highlighted, or every track's when none is. The window opens the
    #: tag view; this table only knows which rows were asked about.
    tags_requested = Signal(object)  # list[int]

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        #: What the app last put in the cells (:meth:`_remember_fill`).
        self._filled_album: AlbumMetadata = AlbumMetadata()
        self._filled_rows: dict[int, tuple[str, str]] = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)

        # Album-level fields.
        album_form = QFormLayout()
        self._album_artist_edit: QLineEdit = QLineEdit(self)
        self._album_title_edit: QLineEdit = QLineEdit(self)
        self._album_year_edit: QLineEdit = QLineEdit(self)
        # Accessible names so a screen reader announces each field by what it
        # holds — a QFormLayout label is purely visual and is NOT a programmatic
        # buddy, so without these the fields read as anonymous text boxes
        # (ux-design-principles.md #10).
        self._album_artist_edit.setAccessibleName("Album artist")
        self._album_title_edit.setAccessibleName("Album title")
        self._album_year_edit.setAccessibleName("Album year")
        # Explain the album-artist field's dual role: it's the album-level
        # artist AND it fills every track's Artist column (the common
        # single-artist case), but each row stays editable for compilations
        # and featured guests. Without this the "global field that also
        # overwrites a column" behaviour looks inconsistent.
        self._album_artist_edit.setToolTip(
            "Sets the album artist and fills every track's Artist below. "
            "Edit a row to override it (e.g. a compilation or a featured guest)."
        )
        album_form.addRow("Album artist:", self._album_artist_edit)
        album_form.addRow("Album title:", self._album_title_edit)
        album_form.addRow("Year:", self._album_year_edit)
        root.addLayout(album_form)

        # Typing an album artist fills the per-track Artist column with it
        # (then individual rows can still be overridden). editingFinished —
        # not textChanged — so it fires once on focus-out/Enter, not on
        # every keystroke, and programmatic setText() (set_release /
        # set_placeholder_tracks) does NOT trigger it.
        self._album_artist_edit.editingFinished.connect(self._on_album_artist_left)

        # Track table.
        self._model: TrackTableModel = TrackTableModel(self)
        self._view: QTableView = QTableView(self)
        # A small minimum so the vertical splitter in the main window can shrink
        # the track list to give room to other panes (it scrolls). Without it
        # the stacked panels' minimums fill the whole window and the splitter
        # has no slack to redistribute at the default size (0.4.4 resize fix).
        self._view.setMinimumHeight(64)
        self._view.setAccessibleName("Track list")
        self._view.setModel(self._model)
        self._view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._view.verticalHeader().setVisible(False)
        self._view.setAlternatingRowColors(True)
        # The Status column shows plain text ("⟳ Ripping" / "✓ Done"). It used
        # to also paint a per-track progress bar, but that duplicated the current-
        # task bar in the progress pane below — same percent, two places — so it
        # was removed (real-user feedback, 2026-07-22). Live progress lives in the
        # one two-tier bar (overall + current task); the grid just says which
        # track is active.
        # ONLY Title stretches. Everything else is Interactive at a width computed
        # from the widest string it can hold — see the `_COL_PAD_PX` block above for
        # the measurements that motivated this. `Interactive`, not `Fixed`, so the
        # user can still drag any boundary; what they cannot get is the table
        # re-laying itself out under them while a rip advances.
        header = self._view.horizontalHeader()
        for col in range(len(_COLUMNS)):
            mode = (
                QHeaderView.ResizeMode.Stretch
                if col == _COL_TITLE
                else QHeaderView.ResizeMode.Interactive
            )
            header.setSectionResizeMode(col, mode)
        # The results columns: hidden until a rip fills them, and the detail
        # ones until asked for (`set_detail_columns_visible`). The header's
        # right-click menu holds the switch, the EAC-style view toggle the UX
        # review's V3 asked for; the rows' right-click menu repeats it.
        self._detail_columns_wanted: bool = False
        self._show_detail_action: QAction = QAction(SHOW_DETAIL_TEXT, self)
        self._show_detail_action.setCheckable(True)
        self._show_detail_action.toggled.connect(self.set_detail_columns_visible)
        header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        header.customContextMenuRequested.connect(self._show_header_menu)
        self._refresh_result_columns()
        self._apply_column_widths()
        # Right-click a row (or several highlighted rows) for quick rip-selection
        # actions — the second half of the "checkbox column + right-click" model.
        self._view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._view.customContextMenuRequested.connect(self._show_track_menu)
        # Surface the model's selection changes as our own signal so the main
        # window can watch one object (the widget), not the inner model.
        self._model.selection_changed.connect(self.selection_changed)
        # A new disc (or none) drops the last rip's results, and with them the
        # Verified column; re-hide the columns whenever the rows are replaced.
        self._model.modelReset.connect(self._refresh_result_columns)
        root.addWidget(self._view, stretch=1)

    # --- The results columns (R179/R181) -------------------------------------

    def set_results(self, results: Mapping[int, TrackResultCells]) -> None:
        """Show a finished rip's per-track results; an empty mapping clears them.

        Connected to ``RipProgress.track_results_changed``, which emits the cells
        it rendered whenever the rip log, CTDB's answer or the repair lands, and
        emits an empty mapping when it is cleared for the next rip. The Verified
        column appears with the first results and goes with them.
        """
        self._model.set_results(results)
        self._refresh_result_columns()
        if self._model.has_results():
            # Sized once per result set, never during a rip: results change only
            # when a check lands, so this cannot re-lay the table out under a
            # reader the way a per-track resize did (see `_COL_PAD_PX`).
            for col in (_COL_STATUS, *RESULT_COLUMNS):
                if not self._view.isColumnHidden(col):
                    self._view.resizeColumnToContents(col)

    def has_results(self) -> bool:
        """True while the table shows a rip's results (the Verified column)."""
        return self._model.has_results()

    def result_for(self, track_number: int) -> TrackResultCells | None:
        """The result cells shown for ``track_number``, or None."""
        return self._model.result_for(track_number)

    def set_detail_columns_visible(self, visible: bool) -> None:
        """Show or hide the AccurateRip v1, v2 and EAC CRC columns.

        Remembered for the session: a person who asked for the EAC-style view
        keeps it for the next rip. The columns show only while there are results
        to fill them, so asking before a rip changes nothing visible yet.
        """
        self._detail_columns_wanted = visible
        if self._show_detail_action.isChecked() != visible:
            self._show_detail_action.setChecked(visible)
        self._refresh_result_columns()
        if visible and self._model.has_results():
            for col in DETAIL_COLUMNS:
                self._view.resizeColumnToContents(col)

    def detail_columns_visible(self) -> bool:
        """True while the detail columns are on screen."""
        return not self._view.isColumnHidden(_COL_AR_V1)

    def _refresh_result_columns(self) -> None:
        """Hide every results column the current state has nothing for."""
        has = self._model.has_results()
        self._view.setColumnHidden(_COL_VERIFIED, not has)
        for col in DETAIL_COLUMNS:
            self._view.setColumnHidden(col, not (has and self._detail_columns_wanted))

    def _show_header_menu(self, pos: QPoint) -> None:
        """Right-click on a column heading: the detail columns' switch."""
        menu = QMenu(self._view)
        menu.addAction(self._show_detail_action)
        menu.exec(self._view.horizontalHeader().mapToGlobal(pos))

    def _apply_column_widths(self) -> None:
        """Size every non-stretching column from the widest text it can hold.

        Called when the DISC changes (a new release, placeholder rows, an
        album-artist propagation) — deliberately NOT when a track's status changes,
        which is what `ResizeToContents` used to do and is what made the table shift
        under the user roughly twice per track. Best-effort: a geometry helper must
        never take a rip down, so a Qt failure is logged and swallowed.
        """
        try:
            from PySide6.QtGui import QFontMetrics

            header = self._view.horizontalHeader()
            measure = QFontMetrics(self._view.font()).horizontalAdvance
            # Artist's ceiling is a share of what is left after the fixed
            # columns, not of the whole table, or a narrow window would let it
            # take a third of the space Title needs.
            widths = designed_column_widths(
                measure, self._model.artist_credits(), self._view.viewport().width()
            )
            for col, width in widths.items():
                header.resizeSection(col, width)
        except Exception:  # noqa: BLE001 — layout polish must never break a rip
            log.exception("column-width sizing failed; leaving Qt's defaults")

    # --- Public surface -----------------------------------------------------

    def height_for_rows(self, rows: int) -> int:
        """The height this whole widget needs to show ``rows`` whole track rows.

        Read from the live layout: what the album form, the header and the frame
        take (this widget's height less the grid's viewport), plus ``rows`` at
        the grid's row height. The main window uses it as a floor on its first
        split, so giving the rip pane more room never shrinks this list back to
        the two rows of fourteen it once opened on. 0 when the layout is not
        there yet, which the caller reads as "no floor".
        """
        row = self._view.verticalHeader().defaultSectionSize()
        chrome = self.height() - self._view.viewport().height()
        if rows <= 0 or row <= 0 or chrome <= 0:
            return 0
        return chrome + rows * row

    def _refuses_rewrite(self, what: str) -> bool:
        """True, and logged, when a rip holds the table.

        The lock stops the USER editing; this stops the CODE. An unknown-album rip
        is tagged from a snapshot of this table taken when it finishes, so any
        rewrite mid-rip changes what that rip is tagged with. The window already
        holds MusicBrainz answers back during a rip
        (``MainWindow._rip_holds_the_track_table``); this is the belt, so a
        caller nobody has written yet cannot do it either.
        """
        if not self._model.is_locked():
            return False
        log.warning(
            "track table: refused to %s while a rip is running; the rip keeps "
            "the tags it started with",
            what,
        )
        return True

    def set_release(self, detail: ReleaseDetail) -> None:
        """Populate from a MusicBrainz ReleaseDetail."""
        if self._refuses_rewrite("load a release"):
            return
        self._album_artist_edit.setText(detail.summary.artist_credit)
        self._album_title_edit.setText(detail.summary.title)
        self._album_year_edit.setText(detail.summary.date)
        self._model.set_tracks(detail.tracks)
        self._remember_fill(self.album_metadata(), detail.tracks)
        self._apply_column_widths()

    def restore_edits(
        self,
        album: AlbumMetadata,
        tracks: Sequence[TrackSummary],
        selected: Sequence[int],
    ) -> None:
        """Put back what :meth:`album_metadata`, :meth:`tracks` and
        :meth:`selected_track_numbers` returned earlier, edits and ticks included.

        For a disc that left the drive and came back: the user's typing is kept
        rather than replaced by a fresh MusicBrainz answer (the disc-return path
        in ``ui/main_window_disc_return.py``).
        """
        if self._refuses_rewrite("restore a disc's edits"):
            return
        self._album_artist_edit.setText(album.artist)
        self._album_title_edit.setText(album.title)
        self._album_year_edit.setText(album.year)
        self._model.set_tracks(tracks)
        self._model.set_only_selected(selected)
        self._apply_column_widths()

    def fill_keeping_typed(
        self,
        album: AlbumMetadata,
        tracks: Sequence[TrackSummary],
        *,
        offers_year: bool = True,
    ) -> None:
        """Fill the list from an offer the person accepted, but for what they typed.

        A cell counts as typed when it no longer holds what the last fill put in it. The
        disc's own titles can take minutes to read (issue #738), and what was typed
        meanwhile was overwritten by the offer that followed. The ticks are kept too.

        Two things look typed and are not: a cell that was emptied (to make room), and
        the album artist copied into every row (:meth:`_propagate_album_artist`), which
        gives way to a performer the disc names for that one track. Without the second,
        typing *Various Artists* threw away every artist of a compilation.
        ``offers_year`` False: the offer has no year of its own, so the cell stays.
        """
        if self._refuses_rewrite("fill the track list from an offer"):
            return
        now, was = self.album_metadata(), self._filled_album
        here = {track.number: track for track in self.tracks()}

        def cell(offered: str, shown: str, filled: str) -> str:
            return offered if shown == filled or not shown.strip() else shown

        def credit(row: TrackSummary, shown: str, filled: str) -> str:
            its_own = row.artist_credit != album.artist
            if its_own and shown == now.artist:
                return row.artist_credit
            return cell(row.artist_credit, shown, filled)

        rows = []
        for row in tracks:
            shown, filled = here.get(row.number), self._filled_rows.get(row.number)
            if shown is not None and filled is not None:
                row = replace(
                    row,
                    title=cell(row.title, shown.title, filled[0]),
                    artist_credit=credit(row, shown.artist_credit, filled[1]),
                )
            rows.append(row)
        kept = AlbumMetadata(
            artist=cell(album.artist, now.artist, was.artist),
            title=cell(album.title, now.title, was.title),
            year=cell(album.year, now.year, was.year) if offers_year else now.year,
        )
        self.restore_edits(kept, rows, self.selected_track_numbers())
        # What was OFFERED, not what was kept: a typed year noted as the app's own was
        # replaced by the next offer's.
        self._remember_fill(
            album if offers_year else replace(album, year=was.year), tracks
        )

    def _remember_fill(
        self, album: AlbumMetadata, tracks: Sequence[TrackSummary]
    ) -> None:
        """What the app put in the cells, so :meth:`fill_keeping_typed` can tell."""
        self._filled_album = album
        self._filled_rows = {t.number: (t.title, t.artist_credit) for t in tracks}

    def set_placeholder_tracks(self, count: int) -> None:
        """Pre-fill placeholder metadata for a disc MusicBrainz can't ID.

        Album fields become "Unknown Artist" / "Unknown Album"; each of
        the `count` track rows gets a "Track NN" title and an "Unknown
        Artist" credit. This mirrors the placeholder tags the
        unknown-album rip actually writes (see
        `ui.unknown_album.apply_placeholder_tags`), so the table shows
        the user what will land on disk instead of empty rows.

        Editing these rows DOES feed the rip: an unknown-album rip is tagged
        from this table when it finishes (``run_unknown_post_processing``),
        which is why a running rip locks it against rewrites too.
        """
        if self._refuses_rewrite("write placeholder rows"):
            return
        self._album_artist_edit.setText("Unknown Artist")
        self._album_title_edit.setText("Unknown Album")
        self._album_year_edit.clear()
        self._remember_fill(self.album_metadata(), [])
        if count <= 0:
            self._model.set_tracks([])
            self._apply_column_widths()
            return
        rows = [
            TrackSummary(
                number=n,
                title=f"Track {n:02d}",
                artist_credit="Unknown Artist",
            )
            for n in range(1, count + 1)
        ]
        self._model.set_tracks(rows)
        self._remember_fill(self.album_metadata(), rows)
        self._apply_column_widths()

    def set_locked(self, locked: bool) -> None:
        """Lock the table read-only for the duration of a rip.

        Replaces a ``setEnabled(False)`` that also killed scrolling: a disabled
        QTableView ignores the wheel and the arrow keys, so during a rip the
        user could not look at the very list that was updating (report,
        2026-08-02). Read-only keeps every cell legible, selectable and
        scrollable while refusing edits and Rip? toggles.
        """
        self._model.set_locked(locked)
        self._view.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
            if locked
            else QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed
        )

    def highlight_track(self, track_number: int) -> None:
        """Select and scroll to the row for `track_number` (1-based).

        Called as a rip progresses so the table follows the ripper track by
        track instead of staying wherever the user last clicked. The track
        rows are laid out 1..N in order, so row index == track_number - 1.
        Out-of-range numbers (e.g. a stray 0 before the first track, or a
        track beyond the loaded rows) are ignored rather than raising.
        """
        row = track_number - 1
        if row < 0 or row >= self._model.rowCount():
            return
        self._view.selectRow(row)
        self._view.scrollTo(
            self._model.index(row, _COL_NUMBER),
            QAbstractItemView.ScrollHint.EnsureVisible,
        )

    def mark_track_ripping(self, track_number: int) -> None:
        """Show `track_number` (1-based) as the one currently being ripped."""
        self._model.set_track_status(track_number, STATUS_RIPPING)

    def mark_track_done(self, track_number: int) -> None:
        """Show `track_number` (1-based) as finished ripping.

        A track the person stopped keeps saying so: cyanrip prints its `Track N
        read with errors.` after the stop's `Done;` line, and "✓ Done" over it
        would hide the choice that ended its reads.
        """
        if self._model.track_status(track_number) == STATUS_STOPPED_ON_REQUEST:
            return
        self._model.set_track_status(track_number, STATUS_DONE)

    def mark_track_stopped_on_request(self, track_number: int) -> None:
        """Show `track_number` (1-based) as stopped on the person's request."""
        self._model.set_track_status(track_number, STATUS_STOPPED_ON_REQUEST)

    def end_track_status(self) -> None:
        """The rip has ended: a track still shown as ripping is shown as stopped."""
        self._model.stop_unfinished()

    def reset_track_status(self) -> None:
        """Clear the live Status column back to pending (called at rip start)."""
        self._model.reset_statuses()

    def clear(self) -> None:
        """Reset to the empty state (no album metadata, no tracks)."""
        if self._refuses_rewrite("clear"):
            return
        self._album_artist_edit.clear()
        self._album_title_edit.clear()
        self._album_year_edit.clear()
        self._model.set_tracks([])
        self._remember_fill(AlbumMetadata(), [])

    def _on_album_artist_left(self) -> None:
        """Enter, or the focus left the field: copy it to the rows if it was edited.

        Qt says ``editingFinished`` of a field nobody touched, too. Tabbing past the
        Album artist of a compilation then replaced every track's own artist with it.
        """
        if not self._album_artist_edit.isModified():
            return
        self._album_artist_edit.setModified(False)  # once an edit: rows may change next
        self._propagate_album_artist()

    def _propagate_album_artist(self) -> None:
        """Push the album-artist field into every track row's Artist cell."""
        self._model.set_all_artists(self._album_artist_edit.text())
        self._apply_column_widths()

    def album_metadata(self) -> AlbumMetadata:
        """Return the user's current album-level edits."""
        return AlbumMetadata(
            artist=self._album_artist_edit.text(),
            title=self._album_title_edit.text(),
            year=self._album_year_edit.text(),
        )

    def tracks(self) -> list[TrackSummary]:
        """Return the user's current track edits."""
        return self._model.tracks()

    def selected_track_numbers(self) -> list[int]:
        """The 1-based track numbers the user ticked in the Rip? column.

        The main window passes this to the rip as ``only_tracks``. When every
        track is ticked it returns them all; the caller treats "all ticked" as
        "rip the whole disc" (empty ``-l``).
        """
        return self._model.selected_track_numbers()

    def all_tracks_selected(self) -> bool:
        """True when every track is ticked (the whole-disc case)."""
        return self._model.selected_count() == len(self._model.tracks())

    def set_all_selected(self, selected: bool) -> None:
        """Tick or untick every track's Rip? box.

        A delegation, like :meth:`tracks` and :meth:`selected_track_numbers` above.
        Added 2026-08-07 because the widget exposed every *read* of the selection
        and none of the *writes*: the right-click menu reached
        ``self._model.set_all_selected`` directly, so nothing outside the widget
        could change the selection at all. The ``select-tracks`` script verb was
        written against the widget — the obvious surface — and would have raised
        ``AttributeError`` on the first real disc, recorded as ERROR by the
        runner's fault guard. Caught before it shipped by
        ``tests/test_uiscript_rip_verbs.py``'s floor, which checks every name a
        verb calls against the real class rather than against its own stub.
        """
        self._model.set_all_selected(selected)

    def set_only_selected(self, track_numbers: Sequence[int]) -> None:
        """Tick exactly ``track_numbers`` and untick everything else.

        The write behind "Rip only these" — and behind ``select-tracks 1,3,5-7``,
        which is what reaches cyanrip's ``-l``. See :meth:`set_all_selected` for
        why these two delegations did not exist until now.
        """
        self._model.set_only_selected(track_numbers)

    def edit_track_title(self, number: int, title: str) -> str:
        """Set track ``number``'s title as a typed edit would. ``""`` on success.

        The write behind the script's ``track-title``, so the acceptance run can
        rip a title carrying the characters cyanrip's ``-t`` escaping exists for
        (``\\ = ' :``) and then read the FLAC back. It goes through the model's
        own ``flags``/``setData``, the path the view's editor takes, so a locked
        table (a rip running) refuses it exactly as it refuses a user.
        """
        for row, track in enumerate(self._model.tracks()):
            if track.number != number:
                continue
            index = self._model.index(row, _COL_TITLE)
            if not self._model.flags(index) & Qt.ItemFlag.ItemIsEditable:
                return "the track list is locked (a rip is running)"
            if not self._model.setData(index, title, Qt.ItemDataRole.EditRole):
                return "the table refused the edit"
            return ""
        return f"there is no track {number} in the list"

    def _highlighted_track_numbers(self) -> list[int]:
        """1-based track numbers of the rows the user has highlighted (selected
        in the view), for the right-click actions. Row index == number - 1."""
        rows = {idx.row() for idx in self._view.selectionModel().selectedRows()}
        tracks = self._model.tracks()
        return [tracks[r].number for r in sorted(rows) if 0 <= r < len(tracks)]

    def _show_track_menu(self, pos: QPoint) -> None:
        """Right-click menu: quick rip-selection actions on the highlighted rows.

        These just set the Rip? checkboxes (the single source of truth for what
        Start rips) — nothing rips immediately. "Rip only these" is the headline:
        tick just the highlighted rows and untick the rest.
        """
        menu = self.track_menu()
        if menu is not None:
            menu.exec(self._view.viewport().mapToGlobal(pos))

    def track_menu(self) -> QMenu | None:
        """Build (not show) the rows' right-click menu; None with no rows.

        Split from showing it so a test can read and press its items without
        the nested event loop ``exec`` runs.
        """
        if not self._model.tracks():
            return None
        highlighted = self._highlighted_track_numbers()
        menu = QMenu(self._view)
        if highlighted:
            # The label the verdict banner's next step names (`finish_wording`).
            only = menu.addAction(RIP_ONLY_THESE)
            only.triggered.connect(lambda: self._model.set_only_selected(highlighted))
            inc = menu.addAction("Include these in the rip")
            inc.triggered.connect(lambda: self._model.set_selected(highlighted, True))
            exc = menu.addAction("Exclude these from the rip")
            exc.triggered.connect(lambda: self._model.set_selected(highlighted, False))
            menu.addSeparator()
        all_on = menu.addAction("Select all")
        all_on.triggered.connect(lambda: self._model.set_all_selected(True))
        all_off = menu.addAction("Select none")
        all_off.triggered.connect(lambda: self._model.set_all_selected(False))
        # Every tag these tracks will get, and after a rip every tag their files
        # hold (R351); the highlighted rows, or the whole disc with none.
        menu.addSeparator()
        numbers = highlighted or [t.number for t in self._model.tracks()]
        tags = menu.addAction(TAGS_MENU_TEXT)
        tags.triggered.connect(lambda: self.tags_requested.emit(list(numbers)))
        if self._model.has_results():
            menu.addSeparator()
            menu.addAction(self._show_detail_action)
        return menu

    def validate(
        self, naming: RipNaming | None = None, *, blanks_are_filled: bool = False
    ) -> tuple[bool, str]:
        """Validate that nothing required is blank and at least one track is
        selected, and, given ``naming``, that every name the rip needs fits.

        Returns (True, "") when everything's filled in; (False, message)
        with the first failure when not. The main window uses this
        before kicking off a rip.

        These fields are not just tags — cyanrip substitutes them into the rip's
        folder and file names (``-D "{album_artist}/{album}"``,
        ``-F "{track} - {title}"``), so they are also *path* input and get the
        path-segment check every other path input gets (audit, 2026-07-31). The check
        itself lives in ``settings_validation.path_segment_issue`` so it is
        asserted against a pure function, not through this widget.

        **Name length (TASKS R88).** With ``naming`` (the template, the tag
        snapshot and the disc the rip will be built from), every folder, log and
        track file name is rendered as cyanrip will write it and refused when it
        cannot be made or leaves no room for our own endings, naming the track, the
        byte count and what to shorten. Which name is refused, and for which build
        of the ripper, is decided in ``adapters.cyanrip_name_lengths``, which the
        argv chokepoint also calls; nothing about it is restated here. Without
        ``naming`` (a caller that has no rip to describe) that one check is skipped
        and the rest still run.

        **Blanks (TASKS R430).** ``blanks_are_filled`` is for an unknown disc: each
        blank field, and a table with no rows at all, stands as its placeholder
        (``tag_preview.unknown_album_metadata``), so neither is refused.
        """
        if not blanks_are_filled:
            if not self._album_artist_edit.text().strip():
                return False, "Album artist is required."
            if not self._album_title_edit.text().strip():
                return False, "Album title is required."
        problem = path_segment_issue("Album artist", self._album_artist_edit.text())
        if problem:
            return False, problem
        problem = path_segment_issue("Album title", self._album_title_edit.text())
        if problem:
            return False, problem
        # `%y` puts the year in the path verbatim (peer review 2.7).
        problem = path_reference_issue("Year", self._album_year_edit.text())
        if problem:
            return False, problem
        tracks = self._model.tracks()
        if not tracks and not blanks_are_filled:
            return False, "No tracks loaded."
        for track in tracks:
            if not track.title.strip() and not blanks_are_filled:
                return False, f"Track {track.number} is missing a title."
            problem = path_segment_issue(f"Track {track.number}’s title", track.title)
            if problem:
                return False, problem
            problem = path_segment_issue(
                f"Track {track.number}’s artist", track.artist_credit
            )
            if problem:
                return False, problem
        # At least one track must be ticked in the Rip? column, or there's
        # nothing to rip.
        if tracks and self._model.selected_count() == 0:
            return False, "No tracks selected to rip (tick at least one in Rip?)."
        if naming is not None:
            overlong = overlong_names_for(naming)
            if overlong:
                log_overlong(overlong, "cannot start the rip")
                return False, describe(overlong)
            # Two tracks in one file would lose one of them (TASKS R524).
            shared = cyanrip_shared_names.shared_names_for(naming)
            if shared:
                cyanrip_shared_names.log_shared(shared, "cannot start the rip")
                return False, cyanrip_shared_names.describe(shared)
        return True, ""
