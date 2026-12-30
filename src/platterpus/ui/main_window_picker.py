"""The MusicBrainz release picker, and the no-match offer: when each opens.

A mixin ``MainWindow`` inherits (``docs/architecture.md`` §3.6), so its methods
stay reachable as ``window._x`` while this one concern lives in its own file. The
slot that decides a picker is needed, ``_on_mb_releases``, stays in
``main_window.py`` with the other MusicBrainz slots; this file is the picker it
asks for.

**Why the picker waits (TASKS R96, the owner's report of 2026-10-29).** On
0.7.114 the picker opened by itself while the owner was in Tools → Setup &
Updates…, over the window they were using. Nothing is waiting on its answer, so
it is a dialog that *can hold* (`ui.hold_for_user`): it waits until the main
window is the one in use, then opens, if it is still wanted. "Still wanted" is
checked when it is about to open, not when it was queued: the same disc, no
release chosen for it since, no picker for it open, and no rip running (a rip
owns the track table, `_rip_holds_the_track_table`).

**The no-match offer waits the same way** (`_hold_unknown_album_offer`): when a
lookup finds nothing, the offer to rip the disc as an unknown album can hold too.
It is keyed on the disc scan rather than the disc, one offer per scan, and a
newer scan drops it while it waits and closes it once it is open
(`_close_superseded_unknown_offer`, TASKS R400), as it closes the picker.

**So do CTDB's albums (TASKS R209)**, under CD-TEXT's conditions (below).

**The disc's CD-TEXT rides along (TASKS R206).** The no-match offer proposes
the disc's own text as tags, when `DiscFactsMixin._cd_text_offer`
(`ui/main_window_disc_facts.py`) says it may: MusicBrainz asked and found no
release for this scan, and none is loaded (Critical rule 5). The picker is handed
the disc's MCN (`_disc_mcn_for`) and lists first a release whose barcode is it
(`release_ranking.py`, TASKS R208); the user still picks.

**One held picker per disc.** `_mb_picker_held_for` names the disc a picker is
waiting for, so a second lookup's candidates for that disc are declined while it
waits, as they are while it is open (`_mb_picker_open_for`). It is cleared when
the picker opens or is dropped.
"""

from __future__ import annotations

import logging
import time

from PySide6.QtWidgets import QDialog

from platterpus.adapters.musicbrainz_client import ReleaseSummary
from platterpus.ui.hold_for_user import hold_until_free
from platterpus.ui.main_window_disc_text import DiscTextMixin
from platterpus.ui.release_picker import ReleasePickerDialog
from platterpus.ui.unknown_album import UnknownAlbumDialog
from platterpus.ui.window_modality import run_window_modal

log = logging.getLogger(__name__)


class ReleasePickerMixin(DiscTextMixin):
    """Open the release picker when the main window is free, and act on its answer.

    Built on :class:`CtdbCoverMixin` (on :class:`CtdbMetadataMixin`, on
    :class:`DiscFactsMixin`), so the window's class list needs no line for the disc
    facts or CTDB's second opinion.
    """

    #: The disc scan whose "no match" offer is waiting for the main window, or is
    #: open on it; None when neither. A class default, so `MainWindow.__init__`
    #: (at its size cap) needs no line for it.
    _unknown_offer_held_for: int | None = None
    #: The no-match offer on screen now, so a newer disc scan can close it
    #: (`_close_superseded_unknown_offer`); None when none is open. A class
    #: default for the same reason as the line above.
    _open_unknown_offer: UnknownAlbumDialog | None = None

    def open_unknown_album_dialog(self) -> bool:
        """Show the Unknown Album confirmation. Returns True if accepted.

        Exposed publicly so a future "Rip as unknown" button or menu action can
        drive it. After the dialog accepts, this sets unknown mode on the rip
        controls and stashes the user's Picard preference for after the rip.

        **The disc's CD-TEXT is offered here, never applied unasked (R206).**
        When the disc carries some, the dialog shows what it says and a box,
        ticked, to fill the track list from it; only an accepted dialog with the
        box ticked writes it, and every cell stays editable before the rip.
        """
        offer = self._cd_text_offer()
        ctdb_offer, ctdb_sentence = self._ctdb_album_state()
        dialog = UnknownAlbumDialog(
            auto_launch_picard_default=self._config.auto_launch_picard,
            cd_text_offer=offer,
            parent=self,
            # The disc's MusicBrainz submit page (R211); "" offers no button.
            submit_url=self._mb_submit_url(),
            ctdb_offer=ctdb_offer,
            ctdb_sentence=ctdb_sentence,
        )
        dialog.scan_request = self._disc_retries.request
        # A late CTDB answer reaches the section while the dialog is open (R209);
        # asked of the dialog only when it has one, as `use_cd_text` is below.
        offers_ctdb = ctdb_offer is not None or bool(ctdb_sentence)
        self._ctdb_open_section = dialog.ctdb_section() if offers_ctdb else None
        waited_from = time.monotonic()
        # Restored, not cleared, as the picker's is (`_ask_release_picker`).
        outer_offer = self._open_unknown_offer
        self._open_unknown_offer = dialog
        try:
            accepted = run_window_modal(dialog) == QDialog.DialogCode.Accepted
        finally:
            self._ctdb_open_section = None
            self._open_unknown_offer = outer_offer
        if dialog.superseded:
            # Nobody answered it, so it is not the person's Cancel, and nothing
            # of it is applied: the disc in the drive now is the newer scan's.
            log.info(
                "unknown-album offer for scan %d closed unanswered after %.1fs: a "
                "newer disc scan superseded it, or its disc was taken out",
                dialog.scan_request,
                time.monotonic() - waited_from,
            )
            return False
        if not accepted:
            return False
        self._rip_controls.set_unknown_mode(True)
        # Stash the user's Picard preference until after the rip finishes.
        self._pending_picard_launch = dialog.auto_launch_picard()
        ctdb_choice = dialog.ctdb_choice() if offers_ctdb else None
        if offer is not None and dialog.use_cd_text():
            # Asked again: more titles can have been read while the question was open.
            self._apply_cd_text_offer(self._cd_text_offer() or offer)
            return True
        if offer is not None:
            self._cd_text_declined_for = self._disc_retries.request
        if ctdb_choice is not None:
            self._apply_ctdb_album(ctdb_choice)
        elif offer is not None:
            log.info("the user declined the disc's CD-TEXT; placeholder tags stay")
        return True

    def _hold_unknown_album_offer(self) -> None:
        """Offer the unknown-album rip once the main window is free (TASKS R96).

        The picker's sibling for a lookup with no match: nothing waits on the
        answer, so it can hold. It is keyed on the disc SCAN that found nothing
        (`_disc_retries.request`), not on a disc ID, because a disc with no
        MusicBrainz ID at all comes here too. A newer scan drops a held offer, and
        that scan's own result asks again.

        **One offer per scan, waiting or open.** The key is cleared when the
        dialog CLOSES, not when it opens: the dialog is modal, so a duplicate
        no-match result for the same scan that lands while it is open would
        otherwise be held behind it and ask the same question again the moment
        the user answered it.

        **Recorded before anything returns**: this is the one door the no-match
        path enters by, so it is where "MusicBrainz found no release for this
        scan" is written, which the CD-TEXT offer requires (R206).
        """
        self._mb_found_no_release_for = self._disc_retries.request
        self._ask_ctdb_for_album()  # MusicBrainz first, then CTDB (R209)
        if self._rip_controls.is_unknown_mode():
            return  # accepted already this session; never re-prompt
        scan = self._disc_retries.request
        if self._unknown_offer_held_for == scan:
            log.info(
                "the unknown-album offer for scan %d is already waiting or open; "
                "not holding a second one",
                scan,
            )
            return
        self._unknown_offer_held_for = scan

        def forget() -> None:
            if self._unknown_offer_held_for == scan:
                self._unknown_offer_held_for = None

        def show() -> None:
            try:
                self.open_unknown_album_dialog()
            finally:
                forget()

        hold_until_free(
            self,
            show,
            # Not once a release is loaded: one found by hand while the offer
            # waited behind that window answers the disc (TASKS R207).
            still_wanted=lambda: (
                not self._window_is_closing
                and self._disc_retries.request == scan
                and not self._rip_controls.is_unknown_mode()
                and self._rip_worker is None
                and not self._current_release_id
            ),
            what=f"unknown-album offer for scan {scan}",
            on_drop=forget,
        )

    def _hold_release_picker(
        self, releases: list[ReleaseSummary], context: str
    ) -> None:
        """Ask the user to choose among ``releases`` for disc ``context``, once free."""
        self._mb_picker_held_for = context

        def forget() -> None:
            if self._mb_picker_held_for == context:
                self._mb_picker_held_for = ""

        def show() -> None:
            forget()
            self._ask_release_picker(releases, context)

        hold_until_free(
            self,
            show,
            still_wanted=lambda: self._release_picker_still_wanted(context),
            what=f"release picker for disc {context!r}",
            on_drop=forget,
        )

    def _release_picker_still_wanted(self, context: str) -> bool:
        """True while a held picker for ``context`` should still open."""
        return (
            not self._window_is_closing
            and not self._is_stale_mb_result(context)
            and self._mb_release_chosen_for != context
            and self._mb_picker_open_for != context
            and self._rip_worker is None
        )

    def _ask_release_picker(self, releases: list[ReleaseSummary], context: str) -> None:
        """Open the picker for disc ``context`` and wait for the user's answer.

        The picker is modal and runs a nested event loop, so the disc could change
        while it is open; ``context`` is captured here and threaded into the fetch,
        so the fetch stays tagged to *this* disc.

        LOGGED ON EVERY BRANCH, deliberately. This path used to log nothing at all,
        so a user sitting in front of the picker and a genuinely wedged app produced
        byte-identical logs — a 96-second silence, which is what made the maintainer
        close the window (2026-08-05). The base `CenteredDialog` records that the
        dialog was *presented*; these lines record how long the wait lasted and what
        came out of it, which is the half that identifies a user who walked away
        versus one who cancelled.
        """
        log.info(
            "MusicBrainz returned %d candidates for disc %r — opening the "
            "release picker; the app will WAIT here until the user chooses "
            "(this is not a hang)",
            len(releases),
            context,
        )
        # Ranked by the disc's MCN against each barcode where it was read (R208);
        # the user still picks.
        dialog = ReleasePickerDialog(
            releases, self, disc_mcn=self._disc_mcn_for(context)
        )
        dialog.scan_request = self._disc_retries.request
        waited_from = time.monotonic()
        # Restored, not cleared, when the picker closes: pickers for two
        # discs can nest, and the outer one is still open.
        outer_picker = self._mb_picker_open_for
        outer_dialog = self._open_release_picker
        self._mb_picker_open_for = context
        self._open_release_picker = dialog
        settled = False

        def forget() -> None:
            if self._open_release_picker is dialog:
                still_open = outer_dialog is not None and outer_dialog.isVisible()
                self._mb_picker_open_for = outer_picker if still_open else ""
                self._open_release_picker = outer_dialog if still_open else None

        def settle(code: int) -> None:
            """The picker has closed: forget it, and act on its answer. Once.

            WHEN IT CLOSES, NOT WHEN ``exec()`` RETURNS (TASKS R432). A window
            opened after this one runs its own event loop inside this one's, and
            ``exec()`` returns here only once that window has closed too. In the
            owner's run of 2026-12-25 the picker closed at 23:53:48 and *Settings*
            stayed up until 23:55:25: for those 97 s the disc was still "being
            asked about", so the rescan's answer for it was declined and nothing
            asked again.
            """
            nonlocal settled
            if settled:
                return
            settled = True
            forget()
            self._act_on_picker_answer(
                dialog,
                context,
                accepted=code == QDialog.DialogCode.Accepted,
                waited=time.monotonic() - waited_from,
            )

        dialog.finished.connect(settle)
        try:
            code = run_window_modal(dialog)
        finally:
            forget()  # even if `exec()` raised, or every later answer is declined
        settle(code)
        # Parented to the window, so dropping the name frees nothing: each
        # lookup left one more hidden picker alive (four by the end of the
        # 2026-09-24 run). Its answer has been read, so hand it back to Qt.
        dialog.deleteLater()

    def _act_on_picker_answer(
        self,
        dialog: ReleasePickerDialog,
        context: str,
        *,
        accepted: bool,
        waited: float,
    ) -> None:
        """Fetch the release chosen, or log why there is none to fetch."""
        if dialog.superseded:
            log.info(
                "release picker for disc %r closed unanswered after %.1fs: a "
                "newer disc scan superseded it, or its disc was taken out",
                context,
                waited,
            )
        elif accepted:
            mbid = dialog.selected_mbid()
            if mbid:
                log.info("release picker: user chose %s after %.1fs", mbid, waited)
                # Same ordering as the single-candidate branch of
                # `_on_mb_releases`: mark before the emit, because the modal ran a
                # nested event loop and a second lookup's result may already be
                # queued behind it.
                self._mb_release_chosen_for = context
                self._fetch_release_detail(mbid, context)
            else:
                # Accepted with nothing selected shouldn't happen (the OK
                # button is gated on a selection) — say so rather than
                # returning silently, because a silent return here is
                # indistinguishable from the cancel below.
                log.warning(
                    "release picker was accepted after %.1fs but reported no "
                    "selected release; nothing to fetch",
                    waited,
                )
        else:
            log.info(
                "release picker: cancelled after %.1fs — the disc stays unidentified",
                waited,
            )

    def _close_superseded_picker(self) -> None:
        """A new disc scan was asked for, or the disc was taken out: close a release
        picker an older scan left open, unanswered.

        Its question belongs to a scan nobody is waiting for, and while it is
        open the new scan's own candidates are declined for the same disc (the
        one-picker rule in `_on_mb_releases`), so the new scan could never ask.
        Run A on 0.7.112 (app log lines 690-705): a picker from a scan the drive
        flicker started stayed open 338 s, and the script's `pick-release` after
        a `rescan` answered it instead of the rescan's question.
        """
        dialog = self._open_release_picker
        if dialog is None or not dialog.isVisible():
            return
        log.info(
            "closing the release picker for disc %r unanswered: a new disc scan, or "
            "the disc being taken out, supersedes it",
            self._mb_picker_open_for,
        )
        dialog.superseded = True
        dialog.reject()

    def _close_superseded_unknown_offer(self) -> None:
        """A new disc scan was asked for, or the disc was taken out: close the "Rip as
        unknown album" offer an older scan left open, unanswered (TASKS R400).

        The picker's sibling, closed at the same point for the same reason. The
        offer is about the disc the older scan read. Left open, a Yes given after
        the newer disc went in set unknown-album mode on the NEWER disc, which
        `_start_disc_info` had just cleared for it. In the owner's Full acceptance
        run of 2026-12-19, disc PKt4…'s offer opened at 13:20:59Z and stayed open
        after the damaged disc went in, until the run's unanswered-dialog guard
        closed it at 13:22:29Z; a person at the window would have faced it.

        Only an offer still on screen is closed. One the person has answered is
        hidden, and their answer stands. `superseded` tells
        `open_unknown_album_dialog` that this close was not the person's Cancel.
        """
        dialog = self._open_unknown_offer
        if dialog is None or not dialog.isVisible():
            return
        log.info(
            "closing the unknown-album offer for scan %d unanswered: a new disc "
            "scan, or the disc being taken out, supersedes it",
            dialog.scan_request,
        )
        dialog.superseded = True
        dialog.reject()
