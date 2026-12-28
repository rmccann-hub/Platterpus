# SPDX-License-Identifier: GPL-3.0-only
"""What one rip's track rebuilds work with, and the one way to stop them (TASKS R448).

``track_rebuild`` does the work, on the rip worker's thread. ``RipWorker.cancel()``
calls :meth:`TrackRebuilder.cancel` from the GUI's: it kills the ``flac`` in flight and
refuses every later one.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from platterpus.accuraterip_db_answer import summarize
from platterpus.adapters.accuraterip_db import AccurateRipDbClient, DbarLookup
from platterpus.adapters.flac_rewrite import FlacRewriter, killable_runner
from platterpus.ctdb import decode
from platterpus.ctdb.repair_accuraterip import lookup_for_repair
from platterpus.data_tracks import is_data_track
from platterpus.killable import KillableJob

#: ``path`` in, the file's PCM out; an empty answer or an ``OSError`` is no audio.
PcmDecoder = Callable[[Path], bytes]


class TrackRebuilder:
    """One rip's rebuilds: the database, the tools, and the one way to stop them."""

    def __init__(
        self,
        accuraterip: AccurateRipDbClient,
        *,
        decoder: PcmDecoder | None = None,
        writer: FlacRewriter | None = None,
    ) -> None:
        self._accuraterip: AccurateRipDbClient = accuraterip
        self._job: KillableJob = KillableJob("track rebuild")
        self._decoder: PcmDecoder = decoder or (
            lambda path: decode.decode_flac_to_pcm(
                path, runner=decode.killable_runner(self._job)
            )
        )
        self._writer: FlacRewriter = writer or FlacRewriter(
            runner=killable_runner(self._job)
        )
        self._lookup: DbarLookup | None = None

    def cancel(self) -> None:
        """Kill the child in flight and refuse every later one. Non-blocking."""
        self._job.cancel()

    @property
    def cancelled(self) -> bool:
        return self._job.cancelled

    def lookup(self, album_log: object, tracks: int) -> DbarLookup:
        """AccurateRip's answer for the disc: asked once a rip, unless it failed."""
        if self._lookup is None or summarize(self._lookup).state == "failed":
            self._lookup = lookup_for_repair(
                self._accuraterip.watched(lambda: not self._job.cancelled),
                album_log,
                tracks,
                self._job.cancelled,
            )
        return self._lookup

    def decoded(self, path: Path) -> bytes:
        return self._decoder(path)

    @property
    def writer(self) -> FlacRewriter:
        return self._writer


def place_on_the_disc(
    album_log: object, number: int, disc_tracks: int | None
) -> tuple[int, int] | str:
    """Track ``number``'s place among the disc's audio tracks and their count, or why not.

    Both decide the checksums (the disc's first and last five sectors are left out)
    and which entry of the database is the track's. A rip of every track has them in
    its log; a rip of some has only the numbers, so the disc's own count is used. A
    wrong count cannot pass: the read's checksums would then not be the ones its log
    gives, or the database would not know the disc.
    """
    audio = [
        getattr(track, "number", None)
        for track in (getattr(album_log, "tracks", ()) or ())
        if not is_data_track(track)
    ]
    if audio.count(number) != 1:
        return "the album's log does not name the track once"
    whole = audio == list(range(1, len(audio) + 1))
    if whole and (disc_tracks or 0) <= len(audio) + 1:
        return number, len(audio)
    if not disc_tracks or number > disc_tracks:
        return "how many tracks the disc has is not known"
    return number, disc_tracks
