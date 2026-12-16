"""The window's half of the cover preview: what to load, off the GUI thread.

TASKS R350 (the owner, 2026-12-12): the disc panel shows the front cover as soon
as the release loads. A mixin of ``MainWindow`` (``docs/architecture.md`` §3.6),
so its methods run with ``self`` being the window, and the window's slots call
:meth:`CoverPreviewMixin._refresh_cover_preview` wherever the disc's release or
its chosen cover file changes.

**Pull, not push.** The refresh reads the window's state as it is NOW (the
release on screen, the file chosen, the Settings mode) and works out what the
panel should show. So any number of calls, in any order, end in the same
picture, and a late answer is recognised by its key: a fetch for a release the
person has since moved away from lands, finds its key is not the current one,
and is dropped (the wrong-album guard the MusicBrainz lookups use, applied here).

**Never on the GUI thread.** The archive fetch is a network request and both
routes decode an image, so each runs on a daemon thread (`threading.Thread`)
which hands its :class:`cover_preview.CoverImage` back through a queued signal
on :class:`CoverPreviewLoader`. Nothing waits for it: closing the window while a
fetch is out leaves the thread to finish on its own, and the signal it emits on
a deleted loader is caught. A loaded picture is kept (:data:`_CACHE_SIZE` of
them), so re-showing a release the person returns to costs nothing.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import Final

from PySide6.QtCore import QObject, Signal

from platterpus import cover_preview
from platterpus.cover_preview import CoverImage
from platterpus.ui.main_window_shared import MainWindowShared

log = logging.getLogger(__name__)

#: How many loaded covers are kept. A person flips between two or three releases
#: of one disc at most; each kept cover is two scaled images, under 5 MB.
_CACHE_SIZE: Final[int] = 4

#: What a cover is loaded for: the release on screen and the file chosen ("" for
#: none). The Settings mode is not in it: it changes the words, not the picture.
CoverKey = tuple[str, str]


class CoverPreviewLoader(QObject):
    """Runs one load on a daemon thread and hands the answer back, queued.

    ``ready`` carries ``(key, CoverImage)``; it is emitted from the worker
    thread, so Qt queues it to the GUI thread where the window's slot runs.
    """

    ready = Signal(object, object)  # (CoverKey, cover_preview.CoverImage)

    def start(self, key: CoverKey, work: Callable[[], CoverImage]) -> threading.Thread:
        """Run ``work`` off the GUI thread; emit :attr:`ready` with its answer."""

        def run() -> None:
            try:
                image = work()
            except Exception:  # noqa: BLE001 — a preview must never crash the app
                log.exception("the cover preview for %r failed", key)
                image = CoverImage(
                    cover_preview.SOURCE_NONE,
                    False,
                    "⚠ The cover could not be loaded (the app log says why).",
                )
            try:
                self.ready.emit(key, image)
            except RuntimeError:  # the window closed and took the loader with it
                pass

        thread = threading.Thread(target=run, name="cover-preview", daemon=True)
        thread.start()
        return thread


class CoverPreviewMixin(MainWindowShared):
    """Show the disc's front cover in the panel, loaded off the GUI thread."""

    _cover_loader: CoverPreviewLoader
    #: Loaded covers by key, oldest first; at most :data:`_CACHE_SIZE`.
    _cover_cache: dict[CoverKey, CoverImage]
    #: Keys with a load out, so a second refresh does not start a second one.
    _cover_pending: set[CoverKey]
    #: The newest load's thread, kept so the test harness can join it as it joins
    #: the window's other daemon threads (`tests/conftest.stop_window_threads`).
    _cover_thread: threading.Thread | None

    def _init_cover_preview(self) -> None:
        """Make the loader and wire the panel's button; ``__init__`` calls this."""
        self._cover_loader = CoverPreviewLoader(self)
        self._cover_loader.ready.connect(self._on_cover_preview_ready)
        self._cover_cache = {}
        self._cover_pending = set()
        self._cover_thread = None
        # The button beside the cover line runs the album menu's own slot, so the
        # two ways to choose a file are one implementation.
        self._disc_info_panel.cover_from_file_requested.connect(
            self._on_set_cover_art_from_file
        )
        # CTDB's cover, offered when the archive has none (R209).
        self._disc_info_panel.ctdb_cover_requested.connect(self._on_use_ctdb_cover)

    def _cover_key(self) -> CoverKey:
        """What the panel should show a cover for, read from the window now."""
        return (
            (self._current_release_id or "").strip(),
            self._manual_cover_path or "",
        )

    def _refresh_cover_preview(self) -> None:
        """Bring the panel's cover in line with the window's state (GUI thread).

        Cheap when nothing changed: a cached cover is shown at once, and a load
        already out for this key is not started twice.
        """
        release_id, manual = key = self._cover_key()
        mode = self._config.cover_art
        ctdb_line = self._ctdb_cover_line()  # also shows or hides its button
        if not manual and not release_id:
            self._disc_info_panel.set_cover(
                None, None, cover_preview.no_release_sentence() + ctdb_line
            )
            return
        if not manual and not mode:
            self._disc_info_panel.set_cover(
                None, None, cover_preview.cover_off_sentence()
            )
            return
        cached = self._cover_cache.get(key)
        if cached is not None:
            self._show_cover(cached)
            return
        self._disc_info_panel.set_cover(None, None, "Looking up the front cover…")
        if key in self._cover_pending:
            return
        self._cover_pending.add(key)
        if manual:
            ctdb_source = self._ctdb_cover_source(manual)
            self._cover_thread = self._cover_loader.start(
                key, lambda: cover_preview.load_from_file(manual, ctdb_source)
            )
        else:
            self._cover_thread = self._cover_loader.start(
                key, lambda: cover_preview.load_from_archive(release_id)
            )

    def _on_cover_preview_ready(self, key: object, image: object) -> None:
        """A load finished (GUI thread): keep it, and show it if still current."""
        if not isinstance(image, CoverImage) or not isinstance(key, tuple):
            return
        self._cover_pending.discard(key)
        self._cover_cache[key] = image
        while len(self._cover_cache) > _CACHE_SIZE:
            del self._cover_cache[next(iter(self._cover_cache))]
        if key != self._cover_key():
            log.debug("dropping the cover preview for %r: the disc moved on", key)
            return
        if image.archive_has_none and key[0]:
            # The archive has no cover for this release: CTDB may (R209).
            self._archive_has_none_for = (*self._archive_has_none_for[-7:], key[0])
            self._ask_ctdb_for_album()
        self._show_cover(image)

    def _show_cover(self, image: CoverImage) -> None:
        """Put ``image`` and its line, with the rip's plan for it, in the panel."""
        release_id, manual = self._cover_key()
        embed, save_file = cover_preview.planned_actions(
            self._config.cover_art, release_id, manual
        )
        self._disc_info_panel.set_cover(
            image.thumbnail,
            image.large,
            cover_preview.caption(image, embed, save_file) + self._ctdb_cover_line(),
        )
