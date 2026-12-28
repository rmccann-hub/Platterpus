# SPDX-License-Identifier: GPL-3.0-only
"""Rebuild a track from its wrong reads, while it is read again (TASKS R448).

The verified-read chase (``verified_read_run``) reads one track again and again until
one whole read matches AccurateRip. Each read that did not was thrown away, although
its other seconds may have been right. This keeps what each read gave, and after each
one asks whether the reads so far hold one track AccurateRip confirms
(``rebuild_from_reads``, which says what "confirms" takes). So a chase ends as soon as
every second has been read right once, and need not wait for one read that is right in
all of them.

**What a rebuild must pass before it replaces the album's file:**

* our own AccurateRip sums of each read's file equal the ones the ripper printed for
  it, or the read is left out: the file is then the read its log describes, and our
  arithmetic is the ripper's;
* exactly one mix has both checksums, and both are in the database;
* the new file, decoded again, is that mix byte for byte;
* ``verdict.reread_supersedes`` and the album's own atomic swap, both the chase's, as
  for any read it keeps.

The new file has the tags, the cover and every other block of the album's file it
replaces, so only the audio is new.

It runs on the rip worker's thread, never the GUI's, and ``RipWorker.cancel()`` stops
it: the ``flac`` in flight is killed and none starts after it. A failure of any kind
costs the rebuild and never the chase.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import TYPE_CHECKING

from platterpus.accuraterip_db_answer import summarize
from platterpus.adapters.flac_rewrite import CD_SHAPE
from platterpus.deps.registry import probe_dependency
from platterpus.parsers.accuraterip_dbar import entries_for_track
from platterpus.parsers.rip_log import TrackResult
from platterpus.rebuilt_record import matched_result, rebuilt_record
from platterpus.rebuilt_track import RebuiltFrom
from platterpus.report_types import RebuildBlock, RetriedTrackBlock
from platterpus.workers.rebuild_tools import TrackRebuilder, place_on_the_disc

if TYPE_CHECKING:  # numpy comes with it, so it is imported once numpy is there
    from platterpus.rebuild_from_reads import ReadPool

log = logging.getLogger(__name__)


class _NoRebuild(Exception):
    """This track cannot be rebuilt; the message is the reason the record gives."""


class TrackRebuild:
    """The reads of one track so far, and the track they make once they do."""

    def __init__(
        self,
        rip: TrackRebuilder,
        number: int,
        *,
        album_log: object,
        kept: object | None,
        album_file: Path,
        disc_tracks: int | None = None,
    ) -> None:
        """Track ``number``, whose file the album holds now as ``kept`` describes.

        ``disc_tracks`` is how many tracks the disc has, when the rip was told: the
        album's log names only the ones that were ripped.
        """
        self._disc_tracks: int | None = disc_tracks
        self._rip: TrackRebuilder = rip
        self._number: int = number
        self._album_log: object = album_log
        self._kept: object | None = kept
        self._album_file: Path = album_file
        self._pool: ReadPool | None = None
        self._place: int = 0
        self._tracks: int = 0
        self._database: frozenset[int] = frozenset()
        self._left_out: list[str] = []
        self._reason: str = ""
        self._ended: bool = False
        self._found: RebuiltFrom | None = None
        self._crcs: tuple[str, str] | None = None

    def begin(self, others: Sequence[tuple[str, object, Path]] = ()) -> bool:
        """Take in the album's own read, and any other already made. Never raises.

        ``others`` are reads whose files still exist (the securing pass's, when its
        read was not kept): name, parsed record, file. True when reading on can help;
        :attr:`block` has the reason when it cannot.
        """
        try:
            self._begin()
            self._take("the album's read", self._kept, self._album_file)
            for name, track, path in others:
                self._take(name, track, path)
        except _NoRebuild as exc:
            self._end(str(exc))
        except Exception as exc:  # noqa: BLE001 — a rebuild must never stop the reads
            log.exception("track %s: the rebuild could not begin", self._number)
            self._end(f"it failed ({exc})")
        return not self._ended

    def offer(self, name: str, track: object, path: Path) -> None:
        """Take in one more read that AccurateRip did not match. Never raises."""
        if self._ended:
            return
        try:
            self._take(name, track, path)
        except Exception as exc:  # noqa: BLE001 — as above
            log.exception("track %s: a read could not be taken in", self._number)
            self._left_out.append(f"{name}: {exc}")

    def build(self, folder: Path) -> TrackResult | None:
        """The rebuilt track's record, its file written under ``folder``; or None.

        ``folder`` is laid out as a read's own folder is, so the album's one swap
        (``RipWorker._swap_in_reripped_track``) takes the file from it. Never raises.
        """
        if self._ended:
            return None
        try:
            return self._build(folder)
        except _NoRebuild as exc:
            self._end(str(exc))
        except Exception as exc:  # noqa: BLE001 — as above
            log.exception("track %s: the rebuild failed", self._number)
            self._end(f"it failed ({exc})")
        return None

    @property
    def block(self) -> RebuildBlock:
        """What was tried and what came of it, for the report."""
        pool, found = self._pool, self._found
        return {
            "found": found is not None,
            "reads": found.reads if found else pool.reads if pool else 0,
            "mixes": found.mixes if found else pool.mixes if pool else 0,
            "reason": "" if found else self._reason,
            "seconds": [
                {"second": s.second, "ways": s.ways, "reads": list(s.reads)}
                for s in (found.seconds if found else ())
            ],
            "accuraterip_v1": self._crcs[0] if self._crcs else None,
            "accuraterip_v2": self._crcs[1] if self._crcs else None,
            "left_out": list(self._left_out),
        }

    def _end(self, reason: str) -> None:
        self._ended = True
        self._reason = "the rip was stopped" if self._rip.cancelled else reason

    def _begin(self) -> None:
        """Everything that must hold before any read is worth keeping."""
        probe = probe_dependency("numpy")
        if probe is None or not probe.present:
            raise _NoRebuild("numpy is not installed")
        missing = self._rip.writer.missing()
        if missing:
            raise _NoRebuild(missing)
        place = place_on_the_disc(self._album_log, self._number, self._disc_tracks)
        if isinstance(place, str):
            raise _NoRebuild(place)
        self._place, self._tracks = place
        shape = self._rip.writer.stream_shape(self._album_file)
        if shape != CD_SHAPE:
            raise _NoRebuild(f"the album's file is not CD audio ({shape})")
        lookup = self._rip.lookup(self._album_log, self._tracks)
        self._database = frozenset(
            crc for crc, _confidence in entries_for_track(lookup.responses, self._place)
        )
        if not self._database:
            said = summarize(lookup).reason
            raise _NoRebuild(
                "AccurateRip gave no checksum for this track"
                + (f" ({said})" if said else "")
            )
        from platterpus.rebuild_from_reads import ReadPool

        self._pool = ReadPool(self._place, self._tracks)

    def _take(self, name: str, track: object, path: Path) -> None:
        """One read into the pool, or into ``left_out`` with the reason."""
        from platterpus.accuraterip_crc import accuraterip_crcs

        if self._pool is None:
            return
        try:
            pcm = self._rip.decoded(path)
        except OSError as exc:
            self._left_out.append(f"{name}: its file could not be read ({exc})")
            return
        ours = accuraterip_crcs(pcm, self._place, self._tracks)
        theirs = tuple(
            str(getattr(getattr(track, version, None), "local_crc", "") or "").upper()
            for version in ("accuraterip_v1", "accuraterip_v2")
        )
        if ours is None or (ours.v1_hex, ours.v2_hex) != theirs:
            self._left_out.append(
                f"{name}: its file does not have the AccurateRip checksums its log gives"
            )
            return
        reason = self._pool.add(name, pcm)
        if reason is not None:
            self._left_out.append(f"{name}: {reason}")

    def _build(self, folder: Path) -> TrackResult | None:
        from platterpus.rebuild_from_reads import NotRebuilt

        if self._pool is None:
            return None
        answer = self._pool.find(self._database)
        if isinstance(answer, NotRebuilt):
            self._reason = answer.reason
            return None
        kept = self._kept
        if not isinstance(kept, TrackResult) or not kept.filename:
            raise _NoRebuild("the album's record of the track names no file")
        target = folder / kept.filename
        target.parent.mkdir(parents=True, exist_ok=True)
        new = target.with_name(target.name + ".rebuilt")
        writer = self._rip.writer
        for problem in (
            writer.encode(answer.pcm, new),
            writer.copy_metadata(self._album_file, new),
        ):
            if problem:
                raise _NoRebuild(problem)
        if self._rip.decoded(new) != answer.pcm:
            raise _NoRebuild("the new file does not decode to the rebuilt audio")
        os.replace(new, target)
        lookup, crcs = self._rip.lookup(self._album_log, self._tracks), answer.crcs
        v1 = matched_result(1, lookup, self._place, crcs.v1, crcs.v1_hex)
        v2 = matched_result(2, lookup, self._place, crcs.v2, crcs.v2_hex)
        if v1 is None or v2 is None:
            raise _NoRebuild("AccurateRip does not hold both checksums after all")
        self._found = answer.source
        self._crcs = (answer.crcs.v1_hex, answer.crcs.v2_hex)
        self._ended = True
        return rebuilt_record(kept, answer.pcm, v1=v1, v2=v2, source=answer.source)


def rebuilds_for(
    rebuilder: TrackRebuilder | None,
    entries: Sequence[RetriedTrackBlock],
    *,
    read_album_log: Callable[[], object | None],
    album_folder: Path,
    securing_log: object,
    securing_folder: Path | None,
    disc_tracks: int | None,
    status: Callable[[str], None],
) -> Callable[[int, object | None], TrackRebuild | None] | None:
    """How a chase gets a track's rebuild, the reads already made taken in.

    None when this rip makes none, or its album's log cannot be read back. ``kept``,
    given with the track's number, describes the file the album holds when the chase of
    the track begins. ``securing_folder`` still has the securing pass's files: a read
    it did not keep is one more read. One it kept IS the album's, and counts once.
    """
    album_log = read_album_log() if rebuilder is not None else None
    if rebuilder is None or album_log is None:
        return None
    made = {
        getattr(track, "number", None): track
        for track in getattr(securing_log, "tracks", ()) or ()
    }
    not_kept = {entry["track"] for entry in entries if not entry["replaced"]}

    def rebuild_for(number: int, kept: object | None) -> TrackRebuild | None:
        name = str(getattr(kept, "filename", "") or "")
        if not name:
            return None
        others: list[tuple[str, object, Path]] = []
        track = made.get(number)
        if securing_folder is not None and track is not None and number in not_kept:
            file = securing_folder / str(getattr(track, "filename", "") or "")
            others.append(("the securing pass's read", track, file))
        rebuild = TrackRebuild(
            rebuilder,
            number,
            album_log=album_log,
            kept=kept,
            album_file=album_folder / name,
            disc_tracks=disc_tracks,
        )
        status(f"Comparing the reads of track {number}…")
        rebuild.begin(others)
        return rebuild

    return rebuild_for
