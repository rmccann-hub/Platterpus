# SPDX-License-Identifier: GPL-3.0-only
"""The last disc probe's facts, kept for the offers that read them (TASKS R206, R208).

A mixin ``ReleasePickerMixin`` builds on (``docs/architecture.md`` §3.6), so its
methods stay reachable as ``window._x`` and ``MainWindow``'s class list, at its
size cap, needs no line for it.

**What is kept, and why it is keyed on the scan.** ``_on_disc_info_ready`` hands
every probe's ``DiscInfo`` to :meth:`DiscFactsMixin._remember_disc_facts`, with
the scan that read it (``_disc_retries.request``). A fact read for an older scan
is never answered for the current one, and none is answered while no track rows
describe a disc (``_current_num_tracks`` is zeroed when the disc leaves the drive
or the drive changes), so a removed disc's text is never offered for the next.

**The CD-TEXT offer, and the order it keeps (Critical rule 5).** The disc's own
text (``parsers/cyanrip_cd_text.py``) becomes an offer (``cd_text_offer.py``)
only when all of these hold:

* MusicBrainz was asked and found no release for THIS scan (or the disc had no
  disc ID to ask with): ``_mb_found_no_release_for``, written where the no-match
  path enters, ``ReleasePickerMixin._hold_unknown_album_offer``. A lookup that
  FAILED is not proof the disc is unknown, so it offers none, the same reason a
  failure does not open the unknown-album dialog on its own;
* no MusicBrainz release is loaded: CD-TEXT never replaces one;
* the facts are this scan's (above).

**The MCN for the release picker (TASKS R208).** :meth:`DiscFactsMixin._disc_mcn_for`
answers the disc's MCN only for the disc a picker is about: the facts' MusicBrainz
disc ID must be the picker's. Otherwise it is "not read", and the list stays in
MusicBrainz's order.

**The disc-ID submission (TASKS R211)** is offered under the same three
conditions (:meth:`DiscFactsMixin._mb_submit_url`), and only for an address
that passes ``parsers.cd_info.submittable_url``.

**Every track's text is read only when it is needed (TASKS R532).** A scan asks
cyanrip for one track's block, because on a slow drive each further one costs 15 to 25
seconds (``adapters/disc_look.py``). The disc's header still says how many tracks carry
text. So when MusicBrainz has no release and some of that text was left out,
:meth:`DiscFactsMixin._read_all_disc_text_first` reads the disc once more, in full,
before the offer is made. It is asked at most once a scan, and never while a rip or
another read has the drive; then the offer carries what the header gave.

The offer is shown, never applied unasked: the unknown-album dialog carries it,
and :meth:`DiscFactsMixin._apply_cd_text_offer` runs only for an accepted dialog
with its box ticked.
"""

from __future__ import annotations

import logging

from platterpus import drive_media
from platterpus.adapters.disc_look import text_was_left_out
from platterpus.cd_text_offer import CdTextOffer, offer_from_cd_text
from platterpus.disc_mcn import DiscMcn
from platterpus.disc_probe_retry import retry_blocker
from platterpus.parsers.cd_info import DiscInfo, submittable_url
from platterpus.submit_url_toc import DiscToc, toc_from_submit_url
from platterpus.ui.main_window_shared import MainWindowShared
from platterpus.ui.track_table import AlbumMetadata

log = logging.getLogger(__name__)


class DiscFactsMixin(MainWindowShared):
    """Keep the last probe's ``DiscInfo`` per scan, and answer the offers from it."""

    #: The last disc probe's facts and the scan that read them: `(scan, info)`.
    #: A class default, so `MainWindow.__init__` (at its size cap) needs no line.
    _disc_facts: tuple[int, DiscInfo] | None = None
    #: The scan for which MusicBrainz was asked and found no release (or which
    #: had no disc ID to ask with); None until a no-match result arrives.
    _mb_found_no_release_for: int | None = None
    #: The scan whose track list was filled from the disc's CD-TEXT at the user's
    #: choice (:meth:`_apply_cd_text_offer`); None until then. Read by
    #: :meth:`_tags_came_from_cd_text` for the report (`disc.tags_from_cd_text`).
    _cd_text_applied_for: int | None = None
    #: The scan whose every track's text was asked for; None until then.
    _all_disc_text_asked_for: int | None = None

    def _on_disc_info_words(self, device: str, words: str) -> None:
        """A disc read that takes long says how it is going (TASKS R532)."""
        if self._disc_info_worker is None or self._is_stale_disc_result(device):
            return  # it has ended since, or is another drive's
        self._disc_info_panel.set_disc_info_words(words)

    def _read_all_disc_text_first(self) -> bool:
        """Read every track's text before the no-match offer; True when it is started.

        See the module docstring. The read goes on as this scan's own (an automatic
        one), so a script or a held offer waiting for the scan waits for it too.
        """
        info = self._disc_facts_now()
        scan = self._disc_retries.request
        device = self._drive_picker.current_device()
        if info is None or not device or not text_was_left_out(info.cd_text):
            return False
        if self._all_disc_text_asked_for == scan:
            return False
        self._all_disc_text_asked_for = scan
        now = self._disc_retry_conditions(device, scan, drive_media.UNAVAILABLE)
        if busy := retry_blocker(now):
            log.info("the disc's text for every track is not read: %s", busy)
            return False
        log.info("no MusicBrainz release: reading the disc's own text for every track")
        self._disc_info_panel.set_disc_info_loading()
        self._start_disc_info(device, automatic_retry=True, every_track=True)
        return True

    def _remember_disc_facts(self, info: DiscInfo) -> None:
        """Keep ``info`` for this scan, so the offers can read it (R206)."""
        self._disc_facts = (self._disc_retries.request, info)

    def _disc_facts_now(self) -> DiscInfo | None:
        """The current scan's disc facts, or None when they belong to an older one.

        Also None while no track rows describe a disc (``_current_num_tracks`` is
        zeroed when the disc leaves the drive or the drive changes), so a removed
        disc's text is never offered for whatever comes next.
        """
        facts = self._disc_facts
        if facts is None or facts[0] != self._disc_retries.request:
            return None
        if self._current_num_tracks <= 0:
            return None
        return facts[1]

    def _disc_toc_now(self) -> DiscToc | None:
        """The current scan's whole TOC, read from the MusicBrainz address
        ``cyanrip -I`` printed, or None (no scan, an older scan, or no address).

        For CTDB's lookup and for a partial rip's EAC-layout log (TASKS R369),
        which checks it against the rip's own disc ID before printing it.
        """
        info = self._disc_facts_now()
        return toc_from_submit_url(info.musicbrainz_submit_url) if info else None

    def _cd_text_offer(self) -> CdTextOffer | None:
        """The disc's CD-TEXT as an offer, when it may be offered; see the docstring."""
        if self._current_release_id:
            return None  # a MusicBrainz release is loaded; CD-TEXT never replaces it
        if self._mb_found_no_release_for != self._disc_retries.request:
            return None  # MusicBrainz has not said "no release" for this scan
        info = self._disc_facts_now()
        if info is None:
            return None
        return offer_from_cd_text(info.cd_text, info.num_tracks)

    def _mb_submit_url(self) -> str:
        """The disc's MusicBrainz submit address, when it may be offered (R211).

        The same conditions as the CD-TEXT offer: MusicBrainz was asked and
        found no release for THIS scan, none is loaded, and the facts are this
        scan's. A lookup that FAILED proves nothing about the disc, so it offers
        none. The address itself must pass `parsers.cd_info.submittable_url`,
        because it is the ripper's output and a click hands it to the browser.
        """
        if self._current_release_id:
            return ""
        if self._mb_found_no_release_for != self._disc_retries.request:
            return ""
        info = self._disc_facts_now()
        if info is None:
            return ""
        return submittable_url(info.musicbrainz_submit_url)

    def _apply_cd_text_offer(self, offer: CdTextOffer) -> None:
        """Fill the track list from the disc's CD-TEXT, keeping the ticks and year.

        Through ``restore_edits``, the table's one write of album fields and rows
        together, which a running rip refuses like any other rewrite.
        """
        table = self._track_table
        album = AlbumMetadata(
            artist=offer.album_artist,
            title=offer.album_title,
            year=table.album_metadata().year,
        )
        table.restore_edits(album, offer.tracks, table.selected_track_numbers())
        self._cd_text_applied_for = self._disc_retries.request
        log.info(
            "filled the track list from the disc's CD-TEXT at the user's choice: "
            "album %r by %r, %d of %d track titles from the disc",
            offer.album_title,
            offer.album_artist,
            offer.titled,
            len(offer.tracks),
        )

    def _tags_came_from_cd_text(self, unknown: bool) -> bool:
        """Whether an unknown rip started now has tags the disc's CD-TEXT filled (R206).

        True only for an unknown-album rip, with no MusicBrainz release loaded,
        of the disc whose scan the user filled the track list for. The cells stay
        editable after, so the report says where the list came FROM, not that no
        cell was typed over. Read at Start (``_start_rip_worker``), when it is true.
        """
        return (
            unknown is True
            and not self._current_release_id
            and self._cd_text_applied_for is not None
            and self._cd_text_applied_for == self._disc_retries.request
            and self._disc_facts_now() is not None
        )

    def _disc_mcn_for(self, context: str) -> DiscMcn:
        """The disc's MCN when the facts are for disc ``context``; else not read (R208)."""
        facts = self._disc_facts
        if facts is None or not context or facts[1].musicbrainz_disc_id != context:
            return DiscMcn()
        return facts[1].disc_mcn
