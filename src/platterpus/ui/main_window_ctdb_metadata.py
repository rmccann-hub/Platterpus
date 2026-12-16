# SPDX-License-Identifier: GPL-3.0-only
"""CTDB as a second opinion: its albums when MusicBrainz has none, its cover when
the Cover Art Archive has none (TASKS R209).

A mixin under ``ReleasePickerMixin`` (``docs/architecture.md`` §3.6), on top of
:class:`DiscFactsMixin`, so ``MainWindow``'s class list (at its size cap) needs no
line for it and its methods stay reachable as ``window._x``.

**When CTDB is asked: once per disc scan, and only after MusicBrainz** (Critical
rule 5). :meth:`CtdbMetadataMixin._ask_ctdb_for_album` is called where the window
learns MusicBrainz has no release for the scan (``_hold_unknown_album_offer``)
and where the Cover Art Archive says it has no cover for the release chosen
(``CoverPreviewMixin._on_cover_preview_ready``). It needs the disc's TOC, read
from the MusicBrainz address ``cyanrip -I`` printed (``submit_url_toc.py``, the
same TOC *Find the release by hand* fits candidates against), so no second read
of the disc. The request runs on a daemon thread (``adapters/ctdb_metadata.py``)
and its answer comes back through a queued signal, keyed on the scan: an answer
for an older scan is dropped.

**What is offered, and what the person decides.**

* **Albums**, in the unknown-album offer (``ui/ctdb_album_offer.py``), under the
  CD-TEXT offer's three conditions (``DiscFactsMixin._cd_text_offer``): MusicBrainz
  said "no release" for THIS scan, none is loaded, and the facts are this scan's.
  The offer may open before CTDB answers; its line says CTDB is being asked, and
  :meth:`_on_ctdb_metadata_ready` hands it the answer while it is open. Nothing
  is applied unless the person ticks the box and accepts.
* **A cover**, on the disc panel, when the Cover Art Archive has none:
  ``ui/main_window_ctdb_cover.py``, the mixin built on this one.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable

from PySide6.QtCore import QObject, Signal

from platterpus.adapters import ctdb_metadata
from platterpus.ctdb.metadata import CtdbAlbum, CtdbMetadata
from platterpus.ctdb.toc import DiscToc
from platterpus.ctdb_metadata_offer import (
    CtdbAlbumChoice,
    CtdbMetadataOffer,
    offer_from_ctdb,
)
from platterpus.submit_url_toc import toc_from_submit_url
from platterpus.ui.ctdb_album_offer import CtdbAlbumOffer
from platterpus.ui.main_window_disc_facts import DiscFactsMixin
from platterpus.ui.track_table import AlbumMetadata

log = logging.getLogger(__name__)

#: The line while CTDB's answer is out.
ASKING_CTDB: str = "Asking the CUETools database (CTDB) for this disc's album details…"


class CtdbMetadataLoader(QObject):
    """Runs a CTDB lookup on a daemon thread and hands the answer back, queued."""

    metadata_ready = Signal(int, object)  # (scan, CtdbMetadata)

    def start(self, name: str, work: Callable[[], None]) -> threading.Thread:
        """Run ``work`` on a daemon thread; it emits its own signal."""
        thread = threading.Thread(target=work, name=name, daemon=True)
        thread.start()
        return thread


class CtdbMetadataMixin(DiscFactsMixin):
    """Ask CTDB once per scan, and offer its albums and cover (see the docstring)."""

    # Class defaults, so `MainWindow.__init__` (at its size cap) needs no line.
    _ctdb_loader_obj: CtdbMetadataLoader | None = None
    #: The scan CTDB was asked for, and its answer once it lands.
    _ctdb_asked_for: int | None = None
    _ctdb_answer: tuple[int, CtdbMetadata] | None = None
    #: The newest lookup's thread, kept so the test harness joins it.
    _ctdb_meta_thread: threading.Thread | None = None
    #: The open unknown-album offer's CTDB section, so a late answer reaches it.
    _ctdb_open_section: CtdbAlbumOffer | None = None
    #: The album the person filled the table from, and its scan.
    _ctdb_applied: tuple[int, CtdbAlbum] | None = None

    def _ctdb_loader(self) -> CtdbMetadataLoader:
        """The loader, made and wired on first use."""
        if self._ctdb_loader_obj is None:
            loader = CtdbMetadataLoader(self)
            loader.metadata_ready.connect(self._on_ctdb_metadata_ready)
            self._ctdb_loader_obj = loader
        return self._ctdb_loader_obj

    def _ctdb_disc_toc(self) -> DiscToc | None:
        """This scan's TOC for CTDB, from the address ``cyanrip -I`` printed."""
        info = self._disc_facts_now()
        toc = toc_from_submit_url(info.musicbrainz_submit_url) if info else None
        if toc is None:
            return None
        try:
            return DiscToc(track_offsets=toc.offsets, leadout=toc.lead_out)
        except ValueError as exc:  # its own checks, which submit_url_toc made too
            log.info("CTDB not asked: the disc's TOC was refused (%s)", exc)
            return None

    def _ask_ctdb_for_album(self) -> None:
        """Ask CTDB for this scan's album details, once (see the docstring)."""
        scan = self._disc_retries.request
        if self._ctdb_asked_for == scan:
            return
        toc = self._ctdb_disc_toc()
        if toc is None:
            log.info("CTDB not asked for scan %d: the disc's TOC was not read", scan)
            return
        self._ctdb_asked_for = scan
        loader = self._ctdb_loader()

        def work() -> None:
            answer = ctdb_metadata.lookup_metadata(toc)
            try:
                loader.metadata_ready.emit(scan, answer)
            except RuntimeError:  # the window closed and took the loader with it
                pass

        log.info("asking CTDB for scan %d's album details", scan)
        self._ctdb_meta_thread = loader.start("ctdb-album-details", work)

    def _on_ctdb_metadata_ready(self, scan: int, answer: object) -> None:
        """CTDB answered (GUI thread): keep it, and refresh what reads it."""
        if not isinstance(answer, CtdbMetadata):
            return
        if scan != self._disc_retries.request:
            log.info("dropping CTDB's album details for scan %d: a newer scan", scan)
            return
        self._ctdb_answer = (scan, answer)
        section = self._ctdb_open_section
        if section is not None:
            section.set_state(*self._ctdb_album_state())
        self._refresh_cover_preview()

    def _ctdb_answer_now(self) -> CtdbMetadata | None:
        """CTDB's answer for this scan, or None (not asked, out, or another scan's)."""
        held = self._ctdb_answer
        if held is None or held[0] != self._disc_retries.request:
            return None
        return held[1]

    def _ctdb_album_state(self) -> tuple[CtdbMetadataOffer | None, str]:
        """``(offer, line)`` for the unknown-album offer; ``(None, "")`` shows none.

        The CD-TEXT offer's conditions (Critical rule 5), then CTDB's own state.
        """
        if self._current_release_id:
            return None, ""
        scan = self._disc_retries.request
        if self._mb_found_no_release_for != scan or self._disc_facts_now() is None:
            return None, ""
        if self._ctdb_asked_for != scan:
            return (
                None,
                "ⓘ CTDB was not asked: the disc's table of contents was not read.",
            )
        answer = self._ctdb_answer_now()
        if answer is None:
            return None, ASKING_CTDB
        if not answer.answered:
            return None, f"ⓘ CTDB could not be asked for album details: {answer.error}."
        offer = offer_from_ctdb(answer, self._current_num_tracks)
        if offer is None:
            return (
                None,
                "ⓘ The CUETools database (CTDB) has no album for this disc either.",
            )
        return offer, ""

    def _apply_ctdb_album(self, choice: CtdbAlbumChoice) -> None:
        """Fill the track list from CTDB's ``choice``, keeping the ticks.

        Through ``restore_edits``, the table's one write of album fields and rows,
        which a running rip refuses like any other rewrite. The album's year is
        used when it has one; otherwise the year typed stays.
        """
        table = self._track_table
        album = AlbumMetadata(
            artist=choice.album_artist,
            title=choice.album_title,
            year=choice.year or table.album_metadata().year,
        )
        table.restore_edits(album, choice.tracks, table.selected_track_numbers())
        self._ctdb_applied = (self._disc_retries.request, choice.album)
        log.info(
            "filled the track list from CTDB at the user's choice: %s, %d of %d "
            "track titles from CTDB",
            choice.label(),
            choice.titled,
            len(choice.tracks),
        )
        self._refresh_cover_preview()  # the album's own cover comes first now
