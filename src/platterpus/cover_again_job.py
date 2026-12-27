# SPDX-License-Identifier: GPL-3.0-only
"""The second try for a finished rip's cover (TASKS R427): fetch it, then add it.

When it may be asked for, and every sentence said about it, are ``cover_again.py``'s.

**What it may change, and when.** Nothing until a picture has arrived. Then the
tracks, all or none and each proved to hold the same audio (``cover_swap``), and
after them ``cover.jpg`` if this rip was to have one, and the back cover and
booklet if it was to have those. A picture already there, in the tracks or beside
them, is somebody's choice and is never replaced.

**It asks before each of those whether it still may.** The folder is looked at when
the offer is made, again when the job starts, and just before the tracks are
swapped in it asks whether a newer rip has started or Platterpus is closing.

No Qt. It fetches, copies and runs ``metaflac``: never on the GUI thread. A job is
run once.
"""

from __future__ import annotations

import logging
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from platterpus import cover_resize, cover_swap
from platterpus.adapters import cover_art
from platterpus.adapters.cover_art import CoverArtResult
from platterpus.adapters.cover_retry import CoverRetry
from platterpus.adapters.metaflac import MetaflacAdapter
from platterpus.atomic_write import atomic_write_bytes
from platterpus.cover_again import (
    CLOSING,
    HAS_COVER,
    NEWER_RIP,
    Album,
    Outcome,
    added,
    look_at_album,
    no_picture,
    not_added,
)
from platterpus.killable import KillableJob

log = logging.getLogger(__name__)


@dataclass
class CoverAgainJob:
    """One second try, run once on a worker thread and stoppable from another."""

    album: Album
    metaflac: MetaflacAdapter
    fetcher: cover_art.Fetcher | None = None
    #: Ends the waits between requests, and every step after it. The window's own.
    stop: threading.Event = field(default_factory=threading.Event)
    #: What came of it, kept for a closing window, which no signal can reach. Set
    #: as soon as the album has changed, so a close during what is left knows.
    outcome: Outcome | None = field(default=None, init=False)
    #: Set from before the first write in the album until the thread ends. A close
    #: waits only for this: before it there is nothing on the disk to tidy, and the
    #: thread may be in a request that takes half a minute to give up.
    writing: threading.Event = field(default_factory=threading.Event, init=False)
    _commands: KillableJob = field(
        default_factory=lambda: KillableJob("cover again"), init=False
    )
    #: The cover's record once it is in the tracks; None until then.
    _in_tracks: CoverArtResult | None = field(default=None, init=False)

    def cancel(self) -> None:
        """End it: no more waiting, no more commands. Never blocks. Any thread.

        Kills the ``metaflac`` in flight, which only ever writes a copy.
        """
        self.stop.set()
        self._commands.cancel()

    def run(self, newest: Callable[[], bool]) -> Outcome:
        """Do it, and say what came of it. Never raises."""
        try:
            self.outcome = self._run(newest)
        except Exception as exc:  # noqa: BLE001 — a cover must never break a finished rip
            log.exception("asking for the cover again failed unexpectedly")
            self.outcome = self._failed(f"{type(exc).__name__}: {exc}")
        log.info("cover asked for again: %s", self.outcome.text)
        return self.outcome

    def _run(self, newest: Callable[[], bool]) -> Outcome:
        """The steps, in order; each refusal leaves the album as it was."""
        plan, first = self.album.plan, self.album.first
        why, tracks = look_at_album(self.album)
        if why:
            return self._failed(why, ask_again=False)
        retry = CoverRetry(self.stop)
        data, cover = cover_art.fetch_for_rip(
            first.release_id, mode=plan.mode, fetcher=self.fetcher, retry=retry
        )
        # The record is of the rip, so it counts both tries' requests.
        cover.tries += first.tries
        cover.failed_tries = [*first.failed_tries, *cover.failed_tries]
        cover.additional_saved = list(first.additional_saved)
        cover.additional_failed = list(first.additional_failed)
        if data is None:
            return no_picture(cover)

        def refusal() -> str:
            """Why the album may not be changed now, or ""."""
            if self.stop.is_set():
                return CLOSING
            return "" if newest() else NEWER_RIP

        # Set BEFORE the stop is read, as `cancel` sets the stop before a close
        # reads this: whichever comes first, one of the two sees the other.
        self.writing.set()
        try:
            if plan.embed:
                self._embed(data, cover, tracks, refusal)
            elif why := refusal():
                return self._failed(why)
        except cover_swap.CoverNotAdded as exc:
            if not exc.changed:
                return self._failed(exc.reason)
            # Some tracks have it and could not be put back. Said as it is, and
            # recorded, because what was measured from those files is now old.
            cover.embedded_count = len(exc.changed)
            cover.reason, cover.error = "write-failed", exc.reason
            return Outcome(
                f"⚠ The cover was added to {len(exc.changed)} of {len(tracks)} "
                f"tracks only: {exc.reason}. Every track still plays.",
                "warn",
                cover=cover,
                tracks_changed=True,
            )
        not_saved = self._save_file(data, cover) if plan.save_file else ""
        if not (plan.embed or cover.saved_as):
            return self._failed(not_saved or HAS_COVER)
        self.outcome = added(cover, not_saved, plan.embed)
        if not refusal():
            self._fetch_the_others(cover, retry)
        return added(cover, not_saved, plan.embed)

    def _embed(
        self,
        data: bytes,
        cover: CoverArtResult,
        tracks: tuple[Path, ...],
        refusal: Callable[[], str],
    ) -> None:
        """Put the picture in every track, all or none; raises when it is none.

        ``metaflac`` reads the picture from a file, and that file is kept out of
        the album: until the tracks are swapped in, nothing there has changed.
        """
        with tempfile.TemporaryDirectory(prefix="platterpus-cover-") as folder:
            picture = Path(folder) / f"cover.{cover.format}"
            try:
                picture.write_bytes(data)
            except OSError as exc:
                raise cover_swap.CoverNotAdded(exc.strerror or str(exc)) from exc
            source, cover.embed_resized = cover_resize.embed_source(
                picture, data, self.album.plan.max_embed_px
            )
            cover_swap.embed_in_album(
                self.album.folder,
                tracks,
                source,
                self.metaflac.killed_by(self._commands),
                refusal,
            )
            # Here, inside the `with`: removing its folder can fail too, and by
            # now "nothing was changed" would be false.
            cover.embedded_count = len(tracks)
            self._in_tracks = cover

    def _save_file(self, data: bytes, cover: CoverArtResult) -> str:
        """Save ``cover.<ext>`` in the album; why it was not, or ""."""
        there = cover_art.picture_there(self.album.folder, "cover")
        if there is not None:
            log.info("cover asked for again: %s was there already, kept", there)
            return ""
        target = self.album.folder / f"cover.{cover.format}"
        try:
            atomic_write_bytes(target, data)
        except OSError as exc:
            cover.error = f"{target.name} could not be saved: {exc}"
            return f"{target.name} could not be saved ({exc.strerror or exc})"
        cover.saved_as = target.name
        return ""

    def _fetch_the_others(self, cover: CoverArtResult, retry: CoverRetry) -> None:
        """The back cover and booklet the first try got no answer about, if any."""
        if not (self.album.plan.additional and cover.additional_failed):
            return
        asked = len(retry.records)
        cover.additional_saved += cover_art.save_additional_covers(
            self.album.folder,
            cover.release_id,
            fetcher=self.fetcher,
            retry=retry,
            keep_existing=True,
        )
        cover.additional_failed = retry.not_fetched(after=asked)

    def _failed(self, reason: str, *, ask_again: bool = True) -> Outcome:
        """The cover was not added, and nothing in the album is different."""
        if self._in_tracks is not None:  # an unexpected failure after the swap
            return Outcome(
                f"⚠ The cover was added, but a later step failed: {reason}.",
                "warn",
                cover=self._in_tracks,
                tracks_changed=True,
            )
        return not_added(reason, ask_again=ask_again)
