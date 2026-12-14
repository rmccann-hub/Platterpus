# SPDX-License-Identifier: GPL-3.0-only
"""Rip → Find the release by hand…: open the search, and load what it finds (TASKS R207).

A mixin ``MainWindow`` inherits (``docs/architecture.md`` §3.6), so its methods
stay reachable as ``window._x``. The search window itself is
``ui/find_release_dialog.py``; this file is the window's half: when it may open,
and what happens to the release it returns.

**Loaded exactly as a disc-ID match is.** The chosen release's detail was
fetched for THIS disc (its disc ID and track count, so a multi-disc set resolves
to its medium the same way), and it goes through the same slot a disc-ID match
does, ``MainWindow._on_mb_release_detail``: the track list, the album fields,
the rip controls' release ID and the disc panel's MusicBrainz line. Every cell
stays editable. Unknown-album mode is cleared first, since the disc now has a
release, as it is cleared for each new disc.

**Held to the disc it was found for.** The window is modal and runs a nested
event loop, so the disc could leave the drive while it is open. The disc ID is
read when it opens, and the release is loaded only if the same disc is on screen
when it is chosen; otherwise nothing is loaded, and the person is told.

**The hand pick stands.** The disc is marked answered (``_mb_release_chosen_for``),
so a disc-ID lookup still in flight does not open the picker over it, and a
release detail from such a lookup landing after it is dropped, logged, by
:meth:`FindReleaseMixin._release_pick_overrules`, which
``MainWindow._on_mb_release_detail`` asks first. A Rescan is a new question, as
it always was.

**The report says how the release was found** (``disc.release_found_by``, report
schema 50): ``text_search``, ``pasted_link`` or ``barcode`` for a release found
here, ``disc_id_lookup`` for one MusicBrainz matched by the disc's ID (the
picker included), ``no_release`` for an unknown-album rip. Read at Start
(:meth:`FindReleaseMixin._release_found_by_now`) onto the rip's own record, like
``tags_from_cd_text``, so a Rescan before the report is written cannot change it.

**Not the R211 link.** Submitting this disc's ID to MusicBrainz, so the next
person's disc matches by itself, is a separate entry point (TASKS R211) and
lives elsewhere; this one only finds a release that is already there.
"""

from __future__ import annotations

import logging
from typing import Final

from PySide6.QtWidgets import QDialog

from platterpus.adapters.musicbrainz_client import ReleaseDetail
from platterpus.submit_url_toc import toc_from_submit_url
from platterpus.ui import message_boxes
from platterpus.ui.find_release_dialog import ChosenRelease, FindReleaseDialog
from platterpus.ui.main_window_disc_facts import DiscFactsMixin
from platterpus.ui.window_modality import run_window_modal

log = logging.getLogger(__name__)

#: ``disc.release_found_by`` for a release MusicBrainz matched by the disc's ID.
FOUND_BY_DISC_ID: Final[str] = "disc_id_lookup"
#: ``disc.release_found_by`` for a rip with no MusicBrainz release.
FOUND_BY_NONE: Final[str] = "no_release"

#: The title of each message this mixin shows.
FIND_RELEASE_TITLE: Final[str] = "Find the release by hand"


class FindReleaseMixin(DiscFactsMixin):
    """Open *Find the release by hand*, and load the release it returns."""

    #: The release last found by hand: ``(disc ID, release MBID, how found)``.
    #: A class default, so `MainWindow.__init__` (at its size cap) needs no line.
    _manual_release_pick: tuple[str, str, str] | None = None
    #: The search window while it is open, so a closing main window closes it
    #: first (`_close_find_release`); None otherwise.
    _find_release_dialog: FindReleaseDialog | None = None

    def open_find_release(self) -> None:
        """Rip → Find the release by hand…: search for this disc's release."""
        if self._rip_worker is not None:
            message_boxes.information(
                self,
                FIND_RELEASE_TITLE,
                "A rip is running. Find the release after it ends.",
            )
            return
        disc_id = self._current_disc_id
        facts = self._disc_facts_now()
        if not disc_id or facts is None:
            log.info(
                "find the release by hand: refused, no disc read (disc ID %r)", disc_id
            )
            message_boxes.information(
                self,
                FIND_RELEASE_TITLE,
                "Insert a disc and wait until Platterpus has read it, then find "
                "its release. The search compares each release with the disc's "
                "own tracks, so it needs the disc first.",
            )
            return
        toc = toc_from_submit_url(facts.musicbrainz_submit_url)
        log.info(
            "find the release by hand: opened for disc %r (%d tracks; its own "
            "lengths %s)",
            disc_id,
            self._current_num_tracks,
            "read" if toc is not None else "not read",
        )
        dialog = FindReleaseDialog(
            self._mb_client,
            disc_id=disc_id,
            disc_track_count=self._current_num_tracks,
            disc_toc=toc,
            parent=self,
        )
        self._find_release_dialog = dialog
        try:
            accepted = run_window_modal(dialog) == QDialog.DialogCode.Accepted
        finally:
            self._find_release_dialog = None
        chosen = dialog.chosen() if accepted else None
        # Parented to the window: hand it back to Qt once read (as the picker).
        dialog.deleteLater()
        if chosen is None:
            log.info("find the release by hand: closed with no release chosen")
            return
        self._use_release_found_by_hand(chosen, disc_id)

    def _use_release_found_by_hand(self, chosen: ChosenRelease, disc_id: str) -> None:
        """Load ``chosen`` for disc ``disc_id``, if that disc is still on screen."""
        detail = chosen.detail
        if self._current_disc_id != disc_id:
            log.info(
                "find the release by hand: %s was chosen for disc %r, but disc %r "
                "is on screen now; not loaded",
                detail.summary.mbid,
                disc_id,
                self._current_disc_id,
            )
            message_boxes.information(
                self,
                FIND_RELEASE_TITLE,
                "The disc in the drive changed while you were finding its release, "
                "so the release was not loaded. Find it again for this disc.",
            )
            return
        if self._rip_worker is not None:
            # A running rip owns the track table (`_rip_holds_the_track_table`);
            # the window is modal, so this is a rip started from a script.
            log.info(
                "find the release by hand: %s chosen while a rip runs; not loaded",
                detail.summary.mbid,
            )
            return
        self._manual_release_pick = (disc_id, detail.summary.mbid, chosen.found_by)
        # Answered: no picker for this disc opens over the person's choice.
        self._mb_release_chosen_for = disc_id
        self._rip_controls.set_unknown_mode(False)
        self._on_mb_release_detail(disc_id, detail)
        if self._current_release_id != detail.summary.mbid:
            log.warning(
                "find the release by hand: %s was not loaded (the window declined "
                "it; see the lines above)",
                detail.summary.mbid,
            )
            return
        # The panel's MusicBrainz line says how it was found, and, when it does
        # not fit the disc, says so until the next disc: the warning stays in
        # view up to the moment the rip starts.
        note = "found by hand"
        if chosen.fit.needs_warning:
            note += f"; {chosen.fit.short}"
        self._disc_info_panel.set_mb_applied(
            detail.summary.artist_credit, f"{detail.summary.title} ({note})"
        )
        log.info(
            "find the release by hand: loaded %s (%s) for disc %r; fit: %s",
            detail.summary.mbid,
            chosen.found_by,
            disc_id,
            chosen.fit.words,
        )

    def _release_pick_overrules(self, context: str, detail: ReleaseDetail) -> bool:
        """True, and logged, when a lookup's detail would replace the hand pick.

        Asked first by ``MainWindow._on_mb_release_detail``. Only while the
        release found by hand for disc ``context`` is the one loaded; a Rescan
        or another disc clears that, and the lookup's answer is used as before.
        """
        pick = self._manual_release_pick
        if pick is None or pick[0] != context or detail.summary.mbid == pick[1]:
            return False
        if self._current_release_id != pick[1]:
            return False
        log.info(
            "a MusicBrainz release (%s) for disc %r arrived after the release found "
            "by hand (%s) was loaded; the one found by hand stays",
            detail.summary.mbid,
            context,
            pick[1],
        )
        return True

    def _release_found_by_now(self, unknown: bool, release_id: str) -> str:
        """How the release a rip starting now is tagged from was found (report field).

        Read at Start (``_start_rip_worker``). ``release_id`` is the one the rip
        was handed; the hand pick counts only for that release on that disc.
        """
        if unknown or not release_id:
            return FOUND_BY_NONE
        pick = self._manual_release_pick
        if (
            pick is not None
            and pick[1] == release_id
            and pick[0] == self._current_disc_id
        ):
            return pick[2]
        return FOUND_BY_DISC_ID

    def _close_find_release(self, why: str) -> None:
        """Close an open search window first, so its thread is stopped (rule 9)."""
        dialog = self._find_release_dialog
        if dialog is None:
            return
        log.info("closing the find-the-release window: %s", why)
        dialog.reject()
