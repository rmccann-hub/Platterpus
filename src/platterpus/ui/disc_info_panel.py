"""Read-only panel showing the currently-loaded disc's identification.

The panel is a pure view — it doesn't fetch anything itself. The main
window observes `drive_changed` from the DrivePicker, runs
`RipBackend.disc_info()` and `MusicBrainzClient.releases_by_disc_id()`
on workers, and pushes results into this panel via the `set_*` methods.

Why a pure view: the orchestration of "fetch disc info, then look up
MusicBrainz" is two-step async work. Keeping that logic in the main
window (or a controller) means this widget stays trivially testable
and re-usable.

Fields displayed, always visible (what the task needs):
  Drive               — the device path of the currently-selected drive
  MusicBrainz match   — outcome of the MB lookup (or a status message)
  Read offset         — where the drive's read offset came from, and how sure
  Cover art           — where the front cover comes from, or why there is none,
                        and what the rip does with it; the cover itself is the
                        thumbnail at the panel's right (TASKS R350), and
                        *Set cover art from file…* sits beside the line

and folded into a collapsible **Disc details** row, closed by default (UX review
of 0.7.127, M1: seven rows of reference data sat above the editable track table,
which then showed 4 of 11 tracks at the default window size):
  MusicBrainz disc ID — from the ripper's disc probe (`cyanrip -I`)
  CDDB disc ID        — same source
  Catalogue number    — the 13-digit number stored on the disc itself, a row that
                        is there only while a disc that has one is in (TASKS R176)
  AccurateRip         — blank until a rip finishes, then the real outcome
                        (how many tracks the AccurateRip database confirmed).
                        Per-track detail is in the track table's Verified column.
  Cache defeat        — the drive's measured cache-defeat verdict
  Slower when asked   — whether the drive reads slower when asked (R457)

A folded row is never a place a warning hides: when one of them carries a ``⚠``
the Disc details toggle carries it too (:meth:`DiscInfoPanel._refresh_details_marker`).

Right-click anywhere on the panel opens the album's menu — Copy / Select All for
the value under the pointer, then the per-album actions the window hands over
with `set_album_actions` (`ui/album_menu.py` says why it replaces the labels' own
menu).
"""

from __future__ import annotations

from collections.abc import Sequence

from PySide6.QtCore import QEvent, QPoint, Qt, Signal
from PySide6.QtGui import QAction, QImage
from PySide6.QtWidgets import (
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QToolButton,
    QWidget,
)

from platterpus.adapters.musicbrainz_client import ReleaseSummary
from platterpus.data_tracks import audio_track_totals, is_data_track
from platterpus.disc_mcn import MCN_READ, DiscMcn
from platterpus.parsers.cd_info import DiscInfo
from platterpus.parsers.drive_list import DriveDescriptor
from platterpus.parsers.rip_log import track_accuraterip_verified
from platterpus.still_moving import READING_DISC
from platterpus.track_proof import contradicted_tracks_sentence
from platterpus.ui.accessibility import announce
from platterpus.ui.album_menu import build_album_menu, popup_album_menu
from platterpus.ui.cover_thumbnail import CoverThumbnail
from platterpus.ui.plain_text import plain_tooltip
from platterpus.ui.status_colours import SECONDARY_STYLE
from platterpus.verdict import accuraterip_contradictions

# Placeholder shown in fields we don't have data for yet.
_PLACEHOLDER: str = "—"

#: The Disc details toggle's caption. Alt+A is its mnemonic: every other letter
#: of "Disc details" is already a main-window mnemonic (Start, Rip menu, Cancel,
#: Rescan, Tools, Open rip folder, Live log), and an ambiguous mnemonic only
#: cycles focus instead of acting (`tests/test_ui_accessibility.py`).
DETAILS_TOGGLE_TEXT: str = "Disc det&ails"
#: What the folded rows hold, said beside the toggle so a reader looking for a
#: disc ID knows where it went without opening anything.
DETAILS_HINT: str = "disc IDs, AccurateRip result, cache defeat, drive speed"
#: The marker the toggle carries while a folded row holds a warning. The same
#: glyph the rows themselves use, so the toggle says "there is a ⚠ in here".
_WARNING_MARK: str = "⚠"
#: The catalogue-number row's text. It says what the number usually is, because
#: the release picker's *Catalog #* column is a different number (the record
#: label's own), and digits alone do not say which of the two these are.
_CATALOGUE_TEXT: str = "{number} (stored on the disc, usually the case's barcode)"


def format_drive_summary(
    drive: DriveDescriptor | None, device: str | None = None
) -> str:
    """Build the human-readable drive line for the disc panel.

    The picker dropdown already shows make + model; this is the *detail* line,
    so it adds the firmware revision — the identifier real-hardware bug reports
    actually need ("PIONEER BD-RW BDR-209D 1.51" in cyanrip's own log header) —
    and the device node. Pure and testable (no Qt), so the exact string is
    asserted in tests rather than eyeballed.

    Falls back to the bare device (or "(no drive)") when no descriptor is
    available — e.g. a placeholder selection or a drive-list error. sysfs
    sometimes double-spaces the vendor/model ("BD-RW  BDR-209D"), so internal
    whitespace is collapsed for display.
    """
    if drive is None:
        return device or "(no drive)"
    name = " ".join(f"{drive.vendor} {drive.model}".split())
    parts: list[str] = [name] if name else []
    firmware = drive.release.strip()
    if firmware:
        parts.append(f"firmware {firmware}")
    node = (drive.device or device or "").strip()
    if node:
        parts.append(node)
    # " · " reads as a compact "field · field · field" detail line; if we somehow
    # have nothing, fall back rather than showing an empty label.
    return " · ".join(parts) if parts else (device or "(no drive)")


class DiscInfoPanel(QWidget):
    """Read-only panel. Pure view; no data fetching here."""

    #: Emitted with the new state whenever Disc details opens or closes, after
    #: the rows are shown or hidden. The window listens so it can give the
    #: panel the height its rows now need (it sits in a splitter, which does not
    #: grow a pane by itself).
    details_toggled = Signal(bool)
    #: The button beside the cover line was pressed: the window asks for a file
    #: (`_on_set_cover_art_from_file`, the slot the album menu's action runs).
    cover_from_file_requested = Signal()
    #: *Use CTDB's cover* was pressed (TASKS R209).
    ctdb_cover_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        # The per-album actions a right-click offers; the window supplies them.
        self._album_actions: list[QAction] = []
        # Actions added after those (the tag views, TASKS R351), kept apart so
        # `set_album_actions` replacing the window's list cannot drop them.
        self._more_album_actions: list[QAction] = []

        # Use TextSelectableByMouse on the value labels so the user
        # can copy a disc ID into Picard or a browser.
        self._drive_value: QLabel = self._value_label("(no drive)", "Selected drive")
        self._mb_id_value: QLabel = self._value_label(
            _PLACEHOLDER, "MusicBrainz disc ID"
        )
        self._cddb_id_value: QLabel = self._value_label(_PLACEHOLDER, "CDDB disc ID")
        self._catalogue_value: QLabel = self._value_label(
            _PLACEHOLDER, "Catalogue number"
        )
        self._mb_match_value: QLabel = self._value_label(
            _PLACEHOLDER, "MusicBrainz match"
        )
        # AccurateRip status is a *post-rip* fact — we can't know it until the
        # rip log lands. Start blank rather than claiming "verified" (the old
        # static text), which was misleading for any disc not in the database
        # (a CD-R, say): every track comes back "not present", which is the
        # opposite of verified. set_accuraterip_result() fills this in.
        self._accuraterip_value: QLabel = self._value_label(
            _PLACEHOLDER, "AccurateRip result"
        )
        # Read-offset provenance: where this drive's offset came from and how
        # much to trust it (drive_profiles ledger). It's a trust line, not a
        # setting — the offset cyanrip actually uses is the GUI's own --offset
        # override, passed as `-s` (offset_config.py). A guard warning
        # (collision/disagreement) shows here in text, never colour alone
        # (accessibility principle #10).
        self._offset_value: QLabel = self._value_label(
            _PLACEHOLDER, "Read offset provenance"
        )
        self._offset_value.setWordWrap(True)
        # Cache-defeat verdict: whether this drive's audio cache is defeated
        # (so re-reads reach the disc, not a stale cache), MEASURED by the
        # cd-paranoia -A probe and recorded per drive (KDD-29). Drive-derived
        # like the offset line, and shown as the same trust-line style. It's the
        # measured fact behind the EAC-compatible log's "Defeat audio cache".
        self._cache_value: QLabel = self._value_label(
            _PLACEHOLDER, "Audio cache-defeat verdict"
        )
        self._cache_value.setWordWrap(True)

        # Whether the drive reads slower when asked (TASKS R457): measured once by
        # drive setup, saved per drive, and what a rip's slower passes go by.
        self._speed_value: QLabel = self._value_label(
            _PLACEHOLDER, "Whether the drive reads slower when asked"
        )
        self._speed_value.setWordWrap(True)

        # --- What stays visible: the rows the task needs -----------------------
        # The drive, what MusicBrainz made of the disc, and the read offset (a
        # trust line whose ⚠ guard must never be folded away). Everything else
        # is reference data and folds into Disc details below (UX review M1).
        # ONE form for every row, so the folded rows line up with the visible
        # ones when they open; the fold hides form rows (`setRowVisible`) rather
        # than a second form whose captions would sit at another width.
        # The rows on the left, the cover thumbnail on the right, top-aligned:
        # beside the rows rather than as a row of its own, so the cover adds no
        # height above the track list (UX review M1 is why the panel folds).
        outer = QHBoxLayout(self)
        form = QFormLayout()
        self._form: QFormLayout = form
        outer.addLayout(form, stretch=1)
        self._cover_thumbnail: CoverThumbnail = CoverThumbnail(self)
        outer.addWidget(self._cover_thumbnail, 0, Qt.AlignmentFlag.AlignTop)
        form.addRow("Drive:", self._drive_value)
        form.addRow("MusicBrainz match:", self._mb_match_value)
        form.addRow("Read offset:", self._offset_value)
        # The cover's line (TASKS R350): where the cover is from, or why there is
        # none, and what the rip will do with it. *Set cover art from file…* sits
        # beside it, and its result shows in the thumbnail.
        self._cover_value: QLabel = self._value_label(_PLACEHOLDER, "Cover art")
        self._cover_button: QPushButton = QPushButton("Set cover art from file…", self)
        self._cover_button.setToolTip(
            plain_tooltip(
                "Use an image of your own as this disc's front cover at the next rip."
            )
        )
        self._cover_button.clicked.connect(self.cover_from_file_requested)
        # Shown only while CTDB offers a cover the archive lacks (R209).
        self._ctdb_cover_button: QPushButton = QPushButton("Use CTDB's cover", self)
        self._ctdb_cover_button.setToolTip(
            plain_tooltip(
                "Fetch the front cover the line names and use it at the next rip."
            )
        )
        self._ctdb_cover_button.clicked.connect(self.ctdb_cover_requested)
        self._ctdb_cover_button.setVisible(False)
        cover_row = QHBoxLayout()
        cover_row.setContentsMargins(0, 0, 0, 0)
        cover_row.addWidget(self._cover_value, stretch=1)
        cover_row.addWidget(self._ctdb_cover_button, 0, Qt.AlignmentFlag.AlignTop)
        cover_row.addWidget(self._cover_button, 0, Qt.AlignmentFlag.AlignTop)
        form.addRow("Cover art:", cover_row)

        # --- The Disc details toggle -----------------------------------------
        # A tool button with an arrow, the platform's disclosure idiom (KDE's
        # own "Details" sections look the same). Closed by default: the IDs are
        # for copying into Picard or a bug report, not for reading every rip.
        # Checkable, so its state IS the open/closed state, and a screen reader
        # announces "toggle button, checked/unchecked" with no extra wiring.
        self._details_toggle: QToolButton = QToolButton(self)
        self._details_toggle.setText(DETAILS_TOGGLE_TEXT)
        self._details_toggle.setCheckable(True)
        self._details_toggle.setChecked(False)
        self._details_toggle.setAutoRaise(True)
        self._details_toggle.setArrowType(Qt.ArrowType.RightArrow)
        self._details_toggle.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonTextBesideIcon
        )
        # No explicit height: the style's own (28 px in Breeze, measured) is the
        # target size, and an explicit 24 px floor let a short window squeeze
        # the toggle below the style's height (`tests/test_ui_conformance.py`,
        # button_floor). WCAG 2.5.8's 24 px floor is the style's to meet here.
        self._details_toggle.setAccessibleName("Disc details")
        self._details_toggle.setAccessibleDescription(
            "Show or hide the disc IDs, the last rip's AccurateRip result and the "
            "drive's cache-defeat and speed verdicts"
        )
        self._details_toggle.toggled.connect(self.set_details_expanded)
        self._details_hint: QLabel = QLabel(DETAILS_HINT, self)
        self._details_hint.setTextFormat(Qt.TextFormat.PlainText)
        self._details_hint.setStyleSheet(SECONDARY_STYLE)
        toggle_row = QHBoxLayout()
        toggle_row.setContentsMargins(0, 0, 0, 0)
        toggle_row.addWidget(self._details_toggle)
        toggle_row.addWidget(self._details_hint, stretch=1)
        form.addRow(toggle_row)

        # --- The folded rows ---------------------------------------------------
        # Hidden as form rows, all together (`set_details_expanded`). The
        # labels keep their names and their text while hidden: the script
        # runner's `snapshot` and every test read them by attribute, so folding
        # them changes what a person sees and nothing a reader reads.
        self._detail_rows: tuple[int, ...] = tuple(
            form.rowCount() + offset for offset in range(5)
        )
        form.addRow("MusicBrainz disc ID:", self._mb_id_value)
        form.addRow("CDDB disc ID:", self._cddb_id_value)
        # The one row that can be absent while the others are open: most discs
        # have no catalogue number, and a dash there would read as a fact that
        # is missing rather than one the disc never had.
        self._catalogue_row: int = form.rowCount()
        form.addRow("Catalogue number:", self._catalogue_value)
        form.addRow("AccurateRip:", self._accuraterip_value)
        form.addRow("Cache defeat:", self._cache_value)
        form.addRow("Slower when asked:", self._speed_value)
        for row in self._detail_rows:
            form.setRowVisible(row, False)

        # A right-click on the panel AROUND the values — a row caption, which is
        # not selectable so its click falls through to here, or a gap — opens the
        # album's menu too. Each value label wires its own in `_value_label`.
        # A GUI-thread signal, so the lambda is safe (architecture.md §3.2's
        # no-lambda rule is about cross-thread signals).
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(
            lambda pos: self._show_album_menu(None, pos)
        )

    def event(self, event: QEvent) -> bool:
        """Keep the minimum height what the rows need at the current width.

        The panel sits in the window's splitter with a share of 0 (it takes its
        own height and no more), so its MINIMUM is what the splitter honours when
        the window is short. A word-wrapped label's minimum is one line, so the
        layout's own minimum understated the rows, and measured on a Steam Deck
        at 150% text the splitter squeezed the Disc details toggle below the
        style's height (`tests/test_ui_conformance.py`, button_floor). The same
        fix as the rip pane's (`RipProgress._fit_minimum_height`): the minimum
        is the height-for-width, recomputed whenever a row's text, a fold or
        the width changes.
        """
        handled = super().event(event)
        if event.type() in (QEvent.Type.LayoutRequest, QEvent.Type.Resize):
            self._fit_minimum_height()
        return handled

    def _fit_minimum_height(self) -> None:
        """Set the minimum height to the rows' height-for-width, when it changed."""
        width = self.width()
        needed = self.heightForWidth(width) if width > 0 else -1
        if needed > 0 and needed != self.minimumHeight():
            self.setMinimumHeight(needed)

    # --- Drive selection -----------------------------------------------------

    def set_drive(
        self, device: str | None, descriptor: DriveDescriptor | None = None
    ) -> None:
        """Set the drive shown at the top of the panel.

        When the selected drive's full ``descriptor`` is available (the normal
        path — the picker holds it), show make + model + firmware + device so
        the panel identifies the exact drive; otherwise fall back to the bare
        device path. The value stays a copy-selectable label either way, so the
        firmware/model can be pasted straight into a bug report.

        Clears the disc-derived fields — when the user picks a new
        drive, the disc that was loaded is no longer the relevant one.
        """
        self._drive_value.setText(format_drive_summary(descriptor, device))
        self.clear_disc_state()

    def set_drive_line(self, text: str) -> None:
        """Replace the Drive row's text, and nothing else on the panel.

        For a drive that stopped answering (`ui/main_window_drive_gone.py`): the
        disc shown below it is still the one the user was working on, so unlike
        :meth:`set_drive` this clears nothing.
        """
        self._drive_value.setText(text)

    def clear_disc_state(self, *, keep_drive_rows: bool = False) -> None:
        """Reset every disc-derived field, and the drive rows unless told not to.

        ``keep_drive_rows`` is for a disc leaving the drive: the drive has not
        changed, so its offset and cache-defeat rows are still true, and nothing
        refills them until the next drive change or Rescan. Clearing them there
        made the 2026-10-04 rig runs that followed a disc swap show "—" for both.
        """
        self._mb_id_value.setText(_PLACEHOLDER)
        self._cddb_id_value.setText(_PLACEHOLDER)
        self._show_catalogue_number(None)
        self._mb_match_value.setText(_PLACEHOLDER)
        self._accuraterip_value.setText(_PLACEHOLDER)
        # The cover belonged to the disc that went: never leave it beside the next.
        self.set_cover(None, None, _PLACEHOLDER)
        self._refresh_details_marker()
        if keep_drive_rows:
            return
        # The offset row is drive-derived (not disc-derived), but it's cleared
        # here too so a stale value never lingers under a freshly-picked drive;
        # the main window repopulates it from the drive profile right after.
        self._offset_value.setText(_PLACEHOLDER)
        # Same story for the cache-defeat row (drive-derived; repopulated from
        # the drive profile right after a drive change).
        self._cache_value.setText(_PLACEHOLDER)
        self._speed_value.setText(_PLACEHOLDER)
        self._refresh_details_marker()

    def set_drive_speed_answer(self, text: str) -> None:
        """Show whether the selected drive reads slower when asked (R457); pushed by
        the main window from the drive's profile, like the cache verdict."""
        self._speed_value.setText(text or _PLACEHOLDER)

    def set_drive_cache_defeat(self, text: str) -> None:
        """Show the selected drive's MEASURED cache-defeat verdict.

        `text` is ready-to-display (e.g. "Yes — measured (cd-paranoia)" or
        "not measured yet"). Pushed by the main window from the drive profile;
        this stays a pure view. Mirrors :meth:`set_drive_offset_provenance`.
        """
        self._cache_value.setText(text or _PLACEHOLDER)
        self._refresh_details_marker()

    def set_drive_offset_provenance(self, text: str) -> None:
        """Show where the selected drive's read offset came from + how sure.

        `text` is ready-to-display (e.g. "+667 — AccurateRip list (medium)" or
        a "⚠ …" guard line). Pushed by the main window from the drive profile;
        this stays a pure view. A guard *warning* (the "⚠ …" case — a possible
        wrong-offset rip) is additionally announced to assistive technology:
        it's a trust-critical line a screen-reader user must not miss (gap #4).
        """
        self._offset_value.setText(text or _PLACEHOLDER)
        if "⚠" in text:
            announce(self._offset_value, text)

    # --- AccurateRip outcome (from the parsed rip log) ----------------------

    def set_accuraterip_result(
        self, rip_log: object, *, disc_track_total: int | None = None
    ) -> None:
        """Show the real AccurateRip outcome after a rip finishes.

        AccurateRip can only *verify* a track when that exact pressing is in
        the database. For a CD-R — or any disc nobody has submitted — every
        track comes back "not present", which is NOT a verification. We report
        what actually happened instead of a blanket "verified".

        "Verified" uses the one shared rule (``track_accuraterip_verified``,
        confidence ≥ 1) that the results-pane verdict banner uses, so the two
        surfaces never disagree about how many tracks matched — a string check
        here would silently miss every cyanrip match ("accurately ripped,
        confidence N" has no "exact match" substring).

        ``disc_track_total`` is the DISC's track count. A rip of fewer tracks is
        named as the last rip's, never as the disc's: on the 2026-11-03 Full acceptance run
        a one-track rip left this row reading "verified — all 1 tracks matched"
        on a disc whose track 5 AccurateRip had just called wrong (TASKS R113).
        """
        # Audio tracks only, the banner's population (TASKS R13): a data track has
        # no AccurateRip result, so counting it made a mixed disc whose every audio
        # track verified read "2 of 3 tracks matched".
        tracks = [
            t for t in getattr(rip_log, "tracks", ()) or () if not is_data_track(t)
        ]
        total = len(tracks)
        if total == 0:
            self._accuraterip_value.setText(_PLACEHOLDER)
            self._refresh_details_marker()
            return
        on_disc, _logged = audio_track_totals(rip_log, disc_track_total)
        matched = sum(1 for track in tracks if track_accuraterip_verified(track))
        if total < on_disc:
            found = "not in database" if matched == 0 else f"{matched} matched"
            text = f"last rip, {total} of {on_disc} tracks: {found}"
        elif matched == 0:
            text = "not in database"
        elif total == 1:  # one track, said in English (R113: "all 1 tracks")
            text = "verified — 1 of 1 track matched"
        elif matched == total:
            text = f"verified — all {total} tracks matched"
        else:
            text = f"{matched} of {total} tracks matched"
        # A track AccurateRip contradicts is named, by the verdict's one predicate,
        # so this row never reads as a tally the WRONG track merely missed
        # (review A2 of the 2026-11-03 Full acceptance run: "13 of 14 tracks matched").
        wrong = contradicted_tracks_sentence(accuraterip_contradictions(rip_log))
        self._accuraterip_value.setText(f"{text} · ⚠ {wrong}" if wrong else text)
        self._refresh_details_marker()

    def clear_accuraterip_result(self) -> None:
        """Blank the AccurateRip row: a rip has started, so the last one's is stale.

        Review B1 of the 2026-11-03 Full acceptance run: the row kept the previous rip's
        result for the whole of the next rip.
        """
        self._accuraterip_value.setText(_PLACEHOLDER)
        self._refresh_details_marker()

    # --- Disc info (from the ripper's disc probe, `cyanrip -I`) -------------

    def set_disc_info_loading(self) -> None:
        """Show 'reading disc…' while the disc_info subprocess runs."""
        self._mb_id_value.setText("…")
        self._cddb_id_value.setText("…")
        self._show_catalogue_number(None)
        self._mb_match_value.setText(READING_DISC)

    def set_disc_info_words(self, words: str) -> None:
        """What a read that takes long is doing (``still_moving.py``, TASKS R532).

        Not announced: it changes once a minute, and only outcomes are news.
        """
        self._mb_match_value.setText(words)

    def set_disc_info(self, info: DiscInfo) -> None:
        """Populate the MB/CDDB disc-ID fields and the catalogue number."""
        self._mb_id_value.setText(info.musicbrainz_disc_id or _PLACEHOLDER)
        self._cddb_id_value.setText(info.cddb_disc_id or _PLACEHOLDER)
        self._show_catalogue_number(info.disc_mcn)

    def _show_catalogue_number(self, mcn: DiscMcn | None) -> None:
        """Show the disc's catalogue number, or take its row away.

        Only a number the ripper really read (:data:`MCN_READ`: 13 digits, not
        all zero) gets a row. "None", "not known", an all-zero code and a value
        with a shape nobody expects are in the log and the rip report; none of
        them is a number a person can look up. Every reset comes through here
        with ``None``, so one disc's number is never left beside the next disc.
        """
        shown = mcn is not None and mcn.state == MCN_READ
        self._catalogue_value.setText(
            _CATALOGUE_TEXT.format(number=mcn.value) if mcn and shown else _PLACEHOLDER
        )
        self._form.setRowVisible(self._catalogue_row, shown and self.details_expanded())

    def set_no_disc(self) -> None:
        """The drive reported the disc gone: say so, and what happens next.

        Worded as what the DRIVE reports, because that is all the app knows: a
        drive can say "tray open" with the disc still in (whether the rig's
        removals of 2026-09-25 were real is unsettled), and then the Rescan
        hint is the way back. Before this the panel showed only dashes.
        """
        text = (
            "the drive reports no disc — insert one and it is read automatically "
            "(disc still in? click “Rescan disc”)"
        )
        self._mb_match_value.setText(text)
        announce(self._mb_match_value, text)

    def set_disc_info_retrying(self, message: str) -> None:
        """A read failed and an automatic retry is pending: say so, and why.

        Not prefixed "error:" — the app is still working on it — but announced
        like an error, because it is news a screen-reader user is waiting on.
        """
        self._mb_id_value.setText("…")
        self._cddb_id_value.setText("…")
        self._show_catalogue_number(None)
        self._mb_match_value.setText(message)
        announce(self._mb_match_value, message)

    def set_disc_info_error(self, message: str) -> None:
        """Mark the disc fields as failed and show a short error."""
        self._mb_id_value.setText(_PLACEHOLDER)
        self._cddb_id_value.setText(_PLACEHOLDER)
        self._show_catalogue_number(None)
        error_text = f"error: {message}"
        self._mb_match_value.setText(error_text)
        # A failed disc scan otherwise updates a passive label a screen-reader
        # user never hears — announce it focus-safely (gap #4).
        announce(self._mb_match_value, error_text)

    # --- MusicBrainz match (from MusicBrainzClient) --------------------------

    def set_mb_loading(self) -> None:
        """Status while a MB lookup is in flight."""
        self._mb_match_value.setText("querying MusicBrainz…")

    def set_mb_matches(self, releases: list[ReleaseSummary]) -> None:
        """Render the count and (when unique) the matched release.

        The outcome is also announced to assistive technology: identification
        is the async status a user is actually waiting on after inserting a
        disc, and it lands in a passive label that never takes focus (gap #4).
        The transient "querying…" state is deliberately NOT announced — only
        outcomes are news.
        """
        if not releases:
            text = "not in MusicBrainz"
        elif len(releases) == 1:
            release = releases[0]
            artist = release.artist_credit or "Unknown Artist"
            title = release.title or "Unknown Title"
            text = f"1 match: {artist} — {title}"
        else:
            text = f"{len(releases)} matches found — pick one"
        self._mb_match_value.setText(text)
        announce(self._mb_match_value, f"MusicBrainz: {text}")

    def set_mb_applied(self, artist: str, title: str) -> None:
        """The release whose tags are now loaded — the end of the lookup story.

        **Why this exists (0.6.17).** `set_mb_matches` renders the ambiguous
        case as *"4 matches found — pick one"*, and nothing replaced it once the
        user *had* picked one: the panel kept instructing the user to do a thing
        they had already done, indefinitely, while the track table beside it was
        full and "Start rip" was enabled. Every word of that label was true when
        written and the sentence was wrong by the time it was read — the same
        shape as the dependency dialog that reported `0 missing` about a build it
        had not checked.

        It is the *outcome* of the identification, so it is announced; the
        matched-count state it replaces is only ever an intermediate step.
        """
        text = f"using: {artist or 'Unknown Artist'} — {title or 'Unknown Title'}"
        self._mb_match_value.setText(text)
        announce(self._mb_match_value, f"MusicBrainz: {text}")

    def set_mb_error(self, message: str) -> None:
        error_text = f"MusicBrainz error: {message}"
        self._mb_match_value.setText(error_text)
        announce(self._mb_match_value, error_text)

    # --- The front cover (TASKS R350) ----------------------------------------

    def set_cover(
        self, thumbnail: QImage | None, large: QImage | None, caption: str
    ) -> None:
        """Show the front cover and its line; ``thumbnail`` None shows none.

        The images arrive decoded and scaled (a worker did that, never this
        thread); ``caption`` says where the cover came from or why there is none,
        and what the rip does with it (`cover_preview.caption`).
        """
        self._cover_value.setText(caption or _PLACEHOLDER)
        self._cover_thumbnail.set_cover(
            thumbnail, large, "" if caption == _PLACEHOLDER else caption
        )

    def set_ctdb_cover_offer(self, offered: bool) -> None:
        """Show *Use CTDB's cover* while CTDB offers one (R209)."""
        self._ctdb_cover_button.setVisible(offered)

    def ctdb_cover_button(self) -> QPushButton:
        """The button (the window's tests press it)."""
        return self._ctdb_cover_button

    def cover_caption(self) -> str:
        """The cover line as shown (for the window's checks and for tests)."""
        return self._cover_value.text()

    def cover_thumbnail(self) -> CoverThumbnail:
        """The thumbnail button (the window's tests press it)."""
        return self._cover_thumbnail

    # --- Disc details (the folded rows) --------------------------------------

    def set_details_expanded(self, expanded: bool) -> None:
        """Open (``True``) or close the Disc details rows.

        The toggle's own ``toggled`` signal lands here, and so can a caller
        (a test, or a later "remember it open" setting): either way the button,
        its arrow and the rows agree, and :attr:`details_toggled` is emitted
        once the rows have changed, so a listener measures the new layout.
        """
        if self._details_toggle.isChecked() != expanded:
            # Re-enters here through `toggled` with the button already moved;
            # the second pass does the work, so return after starting it.
            self._details_toggle.setChecked(expanded)
            return
        self._details_toggle.setArrowType(
            Qt.ArrowType.DownArrow if expanded else Qt.ArrowType.RightArrow
        )
        has_number = self._catalogue_value.text() != _PLACEHOLDER
        for row in self._detail_rows:
            wanted = has_number if row == self._catalogue_row else True
            self._form.setRowVisible(row, expanded and wanted)
        # Now, not at the next layout pass: a listener resizing the splitter in
        # its slot would otherwise meet the old minimum, and closing the rows
        # could not give their height back.
        self._fit_minimum_height()
        self.details_toggled.emit(expanded)

    def details_expanded(self) -> bool:
        """True while the Disc details rows are open."""
        return self._details_toggle.isChecked()

    def _refresh_details_marker(self) -> None:
        """Put a ``⚠`` on the closed toggle when a folded row holds a warning.

        Folding is how this panel gave the track table its room, and a fold is a
        bad place to keep a warning: nothing behind it is seen until it is
        opened. So the toggle carries the signal itself, the way the results
        pane's Details tab does. The AccurateRip row says "⚠ AccurateRip says
        track 5 is WRONG …" after such a rip, and the cache-defeat row can carry
        a ⚠ verdict; either one marks the toggle, and its tooltip names which.
        """
        flagged = [
            name
            for name, label in (
                ("AccurateRip", self._accuraterip_value),
                ("Cache defeat", self._cache_value),
            )
            if _WARNING_MARK in label.text()
        ]
        text = (
            f"{DETAILS_TOGGLE_TEXT}  {_WARNING_MARK}"
            if flagged
            else DETAILS_TOGGLE_TEXT
        )
        if self._details_toggle.text() != text:
            self._details_toggle.setText(text)
        self._details_toggle.setToolTip(
            plain_tooltip(
                f"{_WARNING_MARK} A warning is in here: {', '.join(flagged)}."
                if flagged
                else "Show or hide the disc IDs, the AccurateRip result and the "
                "cache-defeat and speed verdicts."
            )
        )

    # --- The album's right-click menu ---------------------------------------

    def set_album_actions(self, actions: Sequence[QAction]) -> None:
        """The per-album actions the window owns, shown on right-click.

        The same ``QAction`` objects, not copies, so an action's slot, label and
        enabled state are the window's wherever it appears.
        """
        self._album_actions = list(actions)

    def add_album_action(self, action: QAction) -> None:
        """One more window-owned action for the menu, after the window's list.

        For an action whose window code lives in a mixin (the tag view, TASKS
        R351): kept in its own list so `set_album_actions` cannot drop it.
        """
        self._more_album_actions.append(action)

    def album_menu(self, source: QLabel | None = None) -> QMenu:
        """The menu a right-click on ``source`` (or the background) opens."""
        return build_album_menu(
            self,
            source,
            [*self._album_actions, *self._more_album_actions],
            empty_value=_PLACEHOLDER,
        )

    def _show_album_menu(self, source: QLabel | None, pos: QPoint) -> None:
        popup_album_menu(self.album_menu(source), source or self, pos)

    # --- Internals ---------------------------------------------------------

    def _value_label(self, text: str, accessible_name: str = "") -> QLabel:
        """A monospaced-by-context value label that supports copy-on-select.

        `accessible_name` names the value for a screen reader; the visible
        QFormLayout label beside it is purely cosmetic and isn't a programmatic
        buddy, so a value label without a name reads as anonymous text
        (ux-design-principles.md #10).
        """
        label = QLabel(text)
        # PlainText: these labels carry the ripper's own sentences (a failed
        # read's error, verbatim), and Qt's default AutoText would read a `<` in
        # them as markup and drop what follows (Critical rule #12, inbound).
        label.setTextFormat(Qt.TextFormat.PlainText)
        # Word-wrapped, because these labels hold *dynamic* values and an
        # un-wrapped QLabel's minimum width is its whole single line — a minimum
        # that propagates all the way up to the window. With the values a real
        # post-rip panel shows ("+667 — confirmed — two independent sources
        # agree (high confidence)", an album title with year and label), this
        # panel's minimum width went from 208 px to 575 px, so the window could
        # not be made narrow without the layout overflowing and text landing on
        # top of other text (real-hardware report, 2026-07-28; the results pane
        # had the same defect via its status line).
        #
        # Wrapping does not spoil the IDs: a disc ID is a single token with no
        # spaces, so it still reserves its own width and is never broken across
        # lines — only genuine sentences wrap, which is what we want.
        label.setWordWrap(True)
        # Selecting with the mouse + Ctrl+C is the easiest way to grab
        # a disc ID into something else (Picard, a web search).
        label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        # Qt sets only ClickFocus for keyboard-selectable labels, which makes
        # the "select by keyboard" flag above unreachable without a mouse click
        # first — so Tab could never land here and a keyboard-only user could
        # not copy a disc ID at all (gap #4 sweep finding). StrongFocus adds
        # TabFocus while keeping click-to-focus.
        label.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        # Right-click (or the Menu key once Tab has landed here) opens the
        # album's menu, which keeps this label's own Copy and Select All. Wired
        # here so a value row added later gets it by construction.
        label.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        label.customContextMenuRequested.connect(
            lambda pos: self._show_album_menu(label, pos)
        )
        if accessible_name:
            label.setAccessibleName(accessible_name)
        return label
