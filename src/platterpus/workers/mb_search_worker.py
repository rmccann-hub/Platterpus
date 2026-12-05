# SPDX-License-Identifier: GPL-3.0-only
"""ReleaseSearchWorker: finding a release by hand, off the GUI thread (TASKS R207).

*Find the release by hand* (``ui/find_release_dialog.py``) asks MusicBrainz by
artist and album words, by a release link or by a barcode, then fetches each
plausible candidate's track list so it can say how well it fits the disc in the
drive (``release_fit.py``). Every one of those is an HTTP request of up to the
adapter's 30-second timeout, so none may run on the GUI thread (CLAUDE.md:
never block the GUI thread). They run here, on the dialog's own ``QThread``,
through the ``MusicBrainzClient`` adapter only (Critical rules 1 and 5), whose
lock serialises them with the window's disc lookups and keeps MusicBrainz's one
request a second.

**How it is driven.** The dialog emits :attr:`ReleaseSearchWorker.search_requested`;
the worker lives on its own thread, so the connection is queued and
:meth:`run_search` runs there. A search answers with the candidates at once,
then fetches their track lists ONE PER EVENT-LOOP TURN: each fetch re-posts the
next through :attr:`_step_requested`, a queued call to itself. Between two
fetches the thread is back in its event loop, so a newer search, a
:meth:`prioritise` and ``QThread.quit()`` all reach it there.

**Generations.** Each search carries a number, echoed on every result, and the
dialog drops a result from an older search, the same reason the window's
MusicBrainz worker echoes the disc ID.

**What cancel() can and cannot do, said plainly.** It empties the queue and
sets a flag the next step tests, so no request starts after it and no result is
emitted after it. The one request already in flight cannot be interrupted:
musicbrainzngs opens its own socket and runs no child process to kill. So a
shutdown that lands mid-request waits out its share of the budget and abandons
the thread (``workers.stop_thread``), which finishes that one request and
exits; abandonment keeps the reference, and exit takes the ``hard_exit`` path
(CLAUDE.md rule 9). Recorded in ``tests/test_qthread_ownership.py``'s
``_FLAG_ONLY_CANCELS``, with this reason.
"""

from __future__ import annotations

import logging
import threading
from collections import deque

from PySide6.QtCore import QObject, Qt, Signal, Slot

from platterpus.adapters.musicbrainz_client import (
    MusicBrainzClient,
    MusicBrainzQueryError,
    ReleaseSummary,
)
from platterpus.release_query import Barcode, ReleaseLink, ReleaseQuery, TextSearch

log = logging.getLogger(__name__)

#: How many results one search asks MusicBrainz for.
SEARCH_LIMIT: int = 25

#: How many candidates' track lists are fetched on their own, in list order, to
#: check their lengths. At one request a second this is about ten seconds; any
#: other candidate is fetched when the person selects it (:meth:`prioritise`).
FIT_FETCHES: int = 10


class ReleaseSearchWorker(QObject):
    """Searches MusicBrainz and fetches candidates' track lists, one at a time."""

    # --- Requests, emitted by the GUI thread; queued to this worker's thread ---
    search_requested = Signal(int, object)  # (generation, ReleaseQuery)
    # A fetch step, posted by the worker to itself so each fetch is one turn of
    # its event loop (see the module docstring).
    _step_requested = Signal()

    # --- Results, each with the generation of the search it belongs to --------
    candidates_found = Signal(int, list)  # (generation, list[ReleaseSummary])
    detail_found = Signal(int, str, object)  # (generation, mbid, ReleaseDetail)
    detail_failed = Signal(int, str, str)  # (generation, mbid, message)
    search_failed = Signal(int, str)  # (generation, MusicBrainz's own sentence)

    def __init__(
        self,
        client: MusicBrainzClient,
        disc_id: str,
        disc_track_count: int,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._client: MusicBrainzClient = client
        # The disc in the drive: each fetch passes both, so a multi-disc set
        # resolves to the medium that fits this disc (`medium_select`), exactly
        # as the disc-ID path's fetch does.
        self._disc_id: str = disc_id
        self._disc_track_count: int = disc_track_count
        # Guarded by `_lock`: the GUI thread reorders and empties the queue
        # (`prioritise`, `cancel`) while this thread pops from it.
        self._lock: threading.Lock = threading.Lock()
        self._queue: deque[str] = deque()
        self._generation: int = 0
        self._fetched: set[str] = set()
        self._cancelled: bool = False
        # Explicitly queued: the step must go back through the event loop even
        # though sender and receiver are the same object on the same thread.
        self._step_requested.connect(
            self._fetch_next, Qt.ConnectionType.QueuedConnection
        )
        self.search_requested.connect(self.run_search)

    # --- GUI-thread calls (thread-safe) ---------------------------------------

    def prioritise(self, generation: int, mbid: str) -> None:
        """Fetch ``mbid``'s track list next, if this is still the current search.

        Called from the GUI thread when the person selects or chooses a
        candidate whose track list has not arrived. A no-op once it has.
        """
        with self._lock:
            if generation != self._generation or mbid in self._fetched:
                return
            if mbid in self._queue:
                self._queue.remove(mbid)
            self._queue.appendleft(mbid)
            idle = len(self._queue) == 1
        if idle:
            self._step_requested.emit()

    def cancel(self) -> None:
        """Stop: no request starts after this, and no result is emitted after it.

        See the module docstring for the one request it cannot interrupt.
        """
        with self._lock:
            self._cancelled = True
            self._queue.clear()

    # --- Worker-thread slots -------------------------------------------------

    @Slot(int, object)
    def run_search(self, generation: int, query: ReleaseQuery) -> None:
        """Ask MusicBrainz for ``query``; emit the candidates, then queue their fetches."""
        with self._lock:
            if self._cancelled:
                return
            self._generation = generation
            self._queue.clear()
            self._fetched = set()
        try:
            if isinstance(query, ReleaseLink):
                self._fetch_one(generation, query.mbid, as_candidate=True)
                return
            if isinstance(query, Barcode):
                found = self._client.releases_by_barcode(
                    query.search_forms, limit=SEARCH_LIMIT
                )
            elif isinstance(query, TextSearch):
                found = self._client.search_releases(
                    artist=query.artist, title=query.title, limit=SEARCH_LIMIT
                )
            else:
                log.warning("release search: unknown query %r; not sent", query)
                self.search_failed.emit(generation, "That search could not be sent.")
                return
        except MusicBrainzQueryError as exc:
            log.warning("release search failed: %s", exc)
            if not self._is_stale(generation):
                self.search_failed.emit(generation, str(exc))
            return
        if self._is_stale(generation):
            return
        log.info(
            "release search %d: MusicBrainz returned %d candidate(s)",
            generation,
            len(found),
        )
        self.candidates_found.emit(generation, found)
        self._queue_fits(generation, found)

    @Slot()
    def _fetch_next(self) -> None:
        """Fetch the next queued track list, then post the step after it."""
        with self._lock:
            if self._cancelled or not self._queue:
                return
            generation = self._generation
            mbid = self._queue.popleft()
        self._fetch_one(generation, mbid, as_candidate=False)
        with self._lock:
            more = bool(self._queue) and not self._cancelled
        if more:
            self._step_requested.emit()

    # --- Internals -----------------------------------------------------------

    def _is_stale(self, generation: int) -> bool:
        with self._lock:
            return self._cancelled or generation != self._generation

    def _queue_fits(self, generation: int, found: list[ReleaseSummary]) -> None:
        """Queue the track-list fetches the fit needs: plausible candidates first.

        A single-disc release whose track count already differs from the disc's
        is known not to fit, so it is not fetched unless selected; a multi-disc
        set or an unknown count is, since only its track lists can say.
        """
        plausible = [
            s.mbid
            for s in found
            if s.total_discs > 1
            or s.track_count is None
            or self._disc_track_count <= 0
            or s.track_count == self._disc_track_count
        ][:FIT_FETCHES]
        with self._lock:
            if generation != self._generation or self._cancelled:
                return
            self._queue.extend(m for m in plausible if m not in self._queue)
            start = bool(self._queue)
        if start:
            self._step_requested.emit()

    def _fetch_one(self, generation: int, mbid: str, *, as_candidate: bool) -> None:
        """Fetch one release for this disc; emit it (and as the only candidate)."""
        try:
            detail = self._client.release_by_mbid(
                mbid,
                disc_id=self._disc_id,
                disc_track_count=self._disc_track_count or None,
            )
        except MusicBrainzQueryError as exc:
            log.warning("release fetch for %s failed: %s", mbid, exc)
            if self._is_stale(generation):
                return
            if as_candidate:
                self.search_failed.emit(generation, str(exc))
            else:
                self.detail_failed.emit(generation, mbid, str(exc))
            return
        with self._lock:
            self._fetched.add(mbid)
        if self._is_stale(generation):
            return
        if as_candidate:
            self.candidates_found.emit(generation, [detail.summary])
        self.detail_found.emit(generation, mbid, detail)
