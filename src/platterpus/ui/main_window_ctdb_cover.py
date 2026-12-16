# SPDX-License-Identifier: GPL-3.0-only
"""CTDB's front cover when the Cover Art Archive has none (TASKS R209).

The cover half of CTDB's second opinion; the album half, and the one lookup per
disc scan both halves read, is ``ui/main_window_ctdb_metadata.py``. A mixin under
``ReleasePickerMixin`` like that one (``docs/architecture.md`` §3.6).

**When a cover is offered.** Cover art is on in Settings, no cover file is chosen,
CTDB has answered for this scan, and either no MusicBrainz release is chosen or
the Cover Art Archive said it has no cover for the one chosen
(``CoverPreviewMixin._on_cover_preview_ready`` records that, and asks CTDB). The
cover is ``ctdb_metadata_offer.cover_offer``'s: the applied album's own first,
else the first album fitting the disc that has one, a primary cover first.

**What the person sees and decides.** The panel's cover line gains one sentence
naming where CTDB's cover is from, and *Use CTDB's cover* appears beside *Set
cover art from file…*. Nothing is fetched until it is pressed. Then the image is
fetched through the Cover Art Archive adapter, which refuses any link that is not
the archive's (``cover_art.fetch_archive_image``), on a daemon thread; saved to a
private temporary folder; and made the disc's chosen cover file, the route *Set
cover art from file…* takes, so the rip embeds it as it would a file of the
person's own. The panel then shows it with where it came from.
"""

from __future__ import annotations

import logging
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from platterpus.adapters import cover_art
from platterpus.ctdb_metadata_offer import CtdbCoverOffer, cover_offer
from platterpus.ui.main_window_ctdb_metadata import CtdbMetadataMixin

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class CtdbCoverFetch:
    """A fetched CTDB cover: the file it was saved to, or why there is none."""

    offer: CtdbCoverOffer
    path: str = ""
    error: str = ""


def _save_cover(data: bytes) -> str:
    """Write ``data`` to a new private temporary folder; its path (WORKER THREAD).

    A temporary folder, not the settings or cache folders: the file is only the
    next rip's input, the same as a file the person picks, and nothing else
    reads it. ``mkdtemp`` makes the folder readable by this user only.
    """
    folder = Path(tempfile.mkdtemp(prefix="platterpus-ctdb-cover-"))
    path = folder / f"ctdb-front-cover{cover_art.image_extension(data) or '.jpg'}"
    path.write_bytes(data)
    return str(path)


class CtdbCoverLoader(QObject):
    """Fetches CTDB's cover on a daemon thread and hands the result back, queued."""

    cover_ready = Signal(int, object)  # (scan, CtdbCoverFetch)

    def start(self, name: str, work: Callable[[], None]) -> threading.Thread:
        """Run ``work`` on a daemon thread; it emits :attr:`cover_ready`."""
        thread = threading.Thread(target=work, name=name, daemon=True)
        thread.start()
        return thread


class CtdbCoverMixin(CtdbMetadataMixin):
    """Offer CTDB's front cover on the disc panel (see the docstring)."""

    # Class defaults, so `MainWindow.__init__` (at its size cap) needs no line.
    _ctdb_cover_loader_obj: CtdbCoverLoader | None = None
    #: The newest fetch's thread, kept so the test harness joins it.
    _ctdb_cover_thread: threading.Thread | None = None
    #: The releases (the last eight) whose Cover Art Archive answer was "none".
    #: A tuple, replaced and never changed in place: a class default is shared.
    _archive_has_none_for: tuple[str, ...] = ()
    #: The CTDB cover the person chose: its file, and where it came from.
    _ctdb_cover_file: tuple[str, str] | None = None

    def _ctdb_cover_loader(self) -> CtdbCoverLoader:
        """The loader, made and wired on first use."""
        if self._ctdb_cover_loader_obj is None:
            loader = CtdbCoverLoader(self)
            loader.cover_ready.connect(self._on_ctdb_cover_ready)
            self._ctdb_cover_loader_obj = loader
        return self._ctdb_cover_loader_obj

    def _ctdb_cover_offer_now(self) -> CtdbCoverOffer | None:
        """The cover to offer on the panel now, or None (see the docstring)."""
        if not self._config.cover_art or self._manual_cover_path:
            return None
        release = (self._current_release_id or "").strip()
        if release and release not in self._archive_has_none_for:
            return None
        answer = self._ctdb_answer_now()
        if answer is None:
            return None
        applied = self._ctdb_applied
        scan = self._disc_retries.request
        album = applied[1] if applied is not None and applied[0] == scan else None
        return cover_offer(answer, self._current_num_tracks, applied=album)

    def _ctdb_cover_line(self) -> str:
        """The panel's sentence about CTDB's cover ("" for none); shows the button."""
        offer = self._ctdb_cover_offer_now()
        self._disc_info_panel.set_ctdb_cover_offer(offer is not None)
        if offer is None:
            return ""
        return (
            f" CTDB has a front cover for this disc, from {offer.describe()}: "
            "Use CTDB's cover takes it."
        )

    def _on_use_ctdb_cover(self) -> None:
        """The person pressed *Use CTDB's cover*: fetch it off the GUI thread."""
        offer = self._ctdb_cover_offer_now()
        if offer is None:
            self._rip_progress.set_status(
                "ⓘ CTDB has no cover on offer for this disc now."
            )
            return
        scan = self._disc_retries.request
        loader = self._ctdb_cover_loader()

        def work() -> None:
            data, reason, detail = cover_art.fetch_archive_image(offer.cover.url)
            if data is None:
                fetched = CtdbCoverFetch(
                    offer, error=f"{reason}: {detail or 'no detail'}"
                )
            else:
                try:
                    fetched = CtdbCoverFetch(offer, path=_save_cover(data))
                except OSError as exc:
                    fetched = CtdbCoverFetch(offer, error=f"could not be saved: {exc}")
            try:
                loader.cover_ready.emit(scan, fetched)
            except RuntimeError:  # the window closed and took the loader with it
                pass

        log.info("fetching CTDB's cover at the user's click: %s", offer.cover.url)
        self._rip_progress.set_status("Fetching CTDB's front cover…")
        self._ctdb_cover_thread = loader.start("ctdb-cover", work)

    def _on_ctdb_cover_ready(self, scan: int, fetched: object) -> None:
        """The cover was fetched or not (GUI thread): use it, or say why not."""
        if not isinstance(fetched, CtdbCoverFetch):
            return
        if scan != self._disc_retries.request:
            log.info("dropping CTDB's cover for scan %d: a newer scan", scan)
            return
        if not fetched.path:
            log.warning("CTDB's cover could not be fetched: %s", fetched.error)
            self._rip_progress.set_status(
                f"⚠ CTDB's cover could not be fetched ({fetched.error})."
            )
            return
        source = fetched.offer.describe()
        self._manual_cover_path = fetched.path
        self._ctdb_cover_file = (fetched.path, source)
        log.info(
            "the disc's cover is CTDB's, from %s, saved to %s", source, fetched.path
        )
        self._refresh_cover_preview()
        self._rip_progress.set_status(
            f"Cover art set from CTDB ({source}); it will be used on the next rip "
            "of this disc."
        )

    def _ctdb_cover_source(self, path: str) -> str:
        """Where ``path`` came from when it is CTDB's cover the person chose, else ""."""
        chosen = self._ctdb_cover_file
        return chosen[1] if chosen is not None and chosen[0] == path else ""
