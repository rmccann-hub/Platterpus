"""A disc that leaves the drive and comes back keeps the release the user chose.

A mixin ``MainWindow`` inherits (``docs/architecture.md`` §3.6), so its methods
stay reachable as ``window._x`` while this one concern lives in its own file.

**Why it exists** (the owner's Full acceptance run A on 0.7.112, app log of bundle
``platterpusbundle20261021t113505z`` lines 649-705). Forty-one seconds after a
rip finished, the drive reported ``disc → open → unavailable → disc`` within
2.5 s with nobody touching it. The app took the ``open`` reading as an eject,
cleared the disc view (the chosen release with it), re-read the disc, asked
MusicBrainz again and opened the release picker over the unattended script.
Fifty-seven of that run's sixty failures descend from that one reading.

A disc MusicBrainz does not know has no release to keep, and its titles are what the
person typed or accepted: they come back with the disc too (2026-12-30). The lookup is
made and the unknown album offered again, over rows that are kept.

Two halves, in two places:

* the media watcher no longer believes an empty tray until it has lasted
  (:data:`platterpus.drive_media.REMOVAL_CONFIRM_S`); a disc read again before
  then is :data:`~platterpus.drive_media.RETURNED`, not an insertion;
* this file: before the view is cleared, or before a returned disc is re-read,
  the disc's state is **parked**. When the next read of the drive finds the
  SAME MusicBrainz disc ID, the parked release and the user's edits come back
  and no lookup runs. A different disc ID is a different disc, and gets the
  full treatment. The disc ID is read, never predicted: a quick swap looks
  exactly like a flicker from the tray's side.

A deliberate Rescan or a drive change drops the parked state, so asking again
still asks (``_on_drive_changed``).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from platterpus.adapters.musicbrainz_client import ReleaseDetail, TrackSummary
from platterpus.parsers.cd_info import DiscInfo
from platterpus.ui.main_window_shared import MainWindowShared
from platterpus.ui.track_table import AlbumMetadata

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ParkedDisc:
    """What the window held for one disc, taken just before it was cleared.

    Only the facts the user chose or edited: the release (and the disc it was
    chosen for), a hand-picked cover, and the track table as typed. Anything the
    next read of the drive will report again (track count, TOC) is re-read.
    """

    disc_id: str
    release_id: str
    release_detail: ReleaseDetail | None
    release_chosen_for: str
    manual_cover_path: str | None
    album: AlbumMetadata
    tracks: tuple[TrackSummary, ...]
    selected: tuple[int, ...]
    #: The rows were filled from the disc's own CD-TEXT, which the rip's report says.
    from_cd_text: bool = False


class DiscReturnMixin(MainWindowShared):
    """Park a disc's state when it may be leaving, restore it when it comes back."""

    #: The disc whose numbered rows are in the list: its scan, disc ID and track count.
    _numbered_rows_for: tuple[int, str, int] | None = None

    def _park_disc(self) -> None:
        """Remember the disc on screen before its view is cleared or re-read.

        Overwrites any older parked disc: only the most recent one can come back.
        """
        table = self._track_table
        self._parked_disc = ParkedDisc(
            disc_id=self._current_disc_id,
            release_id=self._current_release_id,
            release_detail=self._current_release_detail,
            release_chosen_for=self._mb_release_chosen_for,
            manual_cover_path=self._manual_cover_path,
            album=table.album_metadata(),
            tracks=tuple(table.tracks()),
            selected=tuple(table.selected_track_numbers()),
            from_cd_text=self._cd_text_applied_for == self._disc_retries.request,
        )

    def _on_disc_returned(self, device: str, status: str, gap_s: float) -> None:
        """The tray read empty for less than the removal bound, then a disc again.

        The view was never cleared. Re-read the disc to learn whether it is the
        same one; :meth:`_restore_parked_disc` settles it when the read lands.
        """
        log.info(
            "drive %s reported no disc for %.1fs, then %s again: too short to be "
            "a removal, so the disc view is kept and the disc is re-read to check "
            "it is the same one",
            device,
            gap_s,
            status,
        )
        self._park_disc()
        self._disc_info_panel.set_disc_info_loading()
        self._start_disc_info(device)

    def _restore_parked_disc(self, info: DiscInfo) -> bool:
        """Settle a parked disc against the disc just read. True when restored.

        Called by ``_on_disc_info_ready`` before it shows the read. The parked
        state is consumed either way: it describes one departure.

        * Same MusicBrainz disc ID, and a release had been chosen for it: put the
          release, the chosen marker, the cover and (when the view was cleared)
          the user's edits back, and say so. The caller then skips the lookup.
        * A different disc: if the view still shows the old one (the RETURNED
          path keeps it), clear it now, so the new disc's lookup starts clean.
        """
        parked = self._parked_disc
        self._parked_disc = None
        if parked is None:
            return False
        same_disc = bool(info.musicbrainz_disc_id) and (
            info.musicbrainz_disc_id == parked.disc_id
        )
        if not same_disc:
            if self._current_release_id or self._track_table.tracks():
                log.info(
                    "the disc now in the drive (disc ID %r) is not the one shown "
                    "(disc ID %r): clearing the old disc's view",
                    info.musicbrainz_disc_id,
                    parked.disc_id,
                )
                self._reset_disc_view()
            return False
        if not parked.release_id or parked.release_detail is None:
            self._keep_rows_with_no_release(parked, info)
            return False  # nothing was chosen for it; the lookup asks as before
        self._current_disc_id = parked.disc_id
        self._current_release_id = parked.release_id
        self._current_release_detail = parked.release_detail
        self._mb_release_chosen_for = parked.release_chosen_for or parked.disc_id
        self._manual_cover_path = parked.manual_cover_path
        # The RETURNED path never cleared the table, and the user may have typed
        # into it since: what is on screen is newer than the parked copy.
        if not self._track_table.tracks():
            self._track_table.set_release(parked.release_detail)
            self._track_table.restore_edits(
                parked.album, parked.tracks, parked.selected
            )
        self._rip_controls.set_release_id(parked.release_id)
        summary = parked.release_detail.summary
        self._disc_info_panel.set_mb_applied(summary.artist_credit, summary.title)
        self._refresh_cover_preview()  # its cover, or its chosen file, back too
        log.info(
            "the disc back in the drive is the one shown (disc ID %r): keeping "
            "release %s and the edits made to it; no new MusicBrainz lookup",
            parked.disc_id,
            parked.release_id,
        )
        return True

    # --- A disc with no release: its rows are the person's own work ------------

    def _show_numbered_rows(self) -> None:
        """Numbered blank rows for a disc with no release, written once for each scan.

        MusicBrainz can answer one scan twice (a Rescan while the first lookup is out),
        with "none" or with an error, and the second answer wiped what was typed since.
        """
        tracks = self._current_num_tracks
        if tracks <= 0:
            return
        rows_for = (self._disc_retries.request, self._current_disc_id, tracks)
        if self._numbered_rows_for == rows_for and self._track_table.tracks():
            return
        self._track_table.set_placeholder_tracks(tracks)
        self._numbered_rows_for = rows_for

    def _no_release_is_known(self, context: str, what: str) -> bool:
        """True, and logged, when this scan was told "no release" already."""
        if self._mb_found_no_release_for != self._disc_retries.request:
            return False
        log.info(
            "a second MusicBrainz lookup for disc %r %s; the first found no release "
            "for this scan, and that answer stands",
            context,
            what,
        )
        return True

    def _keep_rows_with_no_release(self, parked: ParkedDisc, info: DiscInfo) -> None:
        """The same disc is back, and MusicBrainz had no release: keep what was typed.

        Marks the rows as this scan's, so its own "no release" does not write blank ones
        over them (`_show_numbered_rows`). A release found this time still replaces them.
        """
        if not parked.tracks or len(parked.tracks) != info.num_tracks:
            return  # it left before its rows were shown
        table = self._track_table
        if not table.tracks():  # its view was cleared; else what is on screen is newer
            table.set_placeholder_tracks(info.num_tracks)
            table.restore_edits(parked.album, parked.tracks, parked.selected)
        scan = self._disc_retries.request
        self._numbered_rows_for = (scan, parked.disc_id, info.num_tracks)
        if parked.from_cd_text:
            self._cd_text_applied_for = scan
        log.info("the disc back in the drive (%r) keeps its rows", parked.disc_id)
