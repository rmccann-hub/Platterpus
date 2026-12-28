# SPDX-License-Identifier: GPL-3.0-only
"""Ask, during a rip, whether a CTDB repair would do instead of reading again.

The rule and the arithmetic are ``ctdb/repair_first.py``'s; this gathers what they
need while the disc is still in the drive: the files as they are now, the CTDB
check of them (the same one that runs after the rip, ``ctdb_worker.verify_rip_dir``)
and AccurateRip's answer. It runs on the rip worker's thread, never the GUI's.

**One per rip, and it can be stopped.** ``RipWorker.cancel()`` calls
:meth:`RepairFirstCheck.cancel`, which kills the ``flac`` or ``metaflac`` it is
waiting for and refuses every later one (:class:`~platterpus.killable.KillableJob`).
What a cancel cannot interrupt is a database's reply on its way, 15 seconds at the
most: neither database is asked again once the rip is stopped (TASKS R479).
"""

from __future__ import annotations

import dataclasses
import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from platterpus import rip_files
from platterpus.adapters.accuraterip_db import AccurateRipDbClient
from platterpus.adapters.ctdb_client import CTDBClient
from platterpus.adapters.flac_rewrite import FlacRewriter, killable_runner
from platterpus.ctdb import decode
from platterpus.ctdb.repair_accuraterip import lookup_for_repair
from platterpus.ctdb.repair_first import RepairForecast, forecast_repair
from platterpus.ctdb.repair_run import accuraterip_answers, differs_from_strongest
from platterpus.data_tracks import is_data_track
from platterpus.killable import KillableJob
from platterpus.workers.ctdb_worker import verify_rip_dir

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class _KeptReads:
    """The rip's tracks as the album holds them now, shaped as a parsed log."""

    tracks: tuple[object, ...]


def _silent() -> None:
    """The default ``working``: nobody is waiting to hear."""


class RepairFirstCheck:
    """One rip's question to CTDB and AccurateRip (module docstring)."""

    def __init__(
        self,
        ctdb: CTDBClient,
        accuraterip: AccurateRipDbClient,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ctdb: CTDBClient = ctdb
        self._accuraterip: AccurateRipDbClient = accuraterip
        self._clock: Callable[[], float] = clock
        self._job: KillableJob = KillableJob("CTDB repair check")

    def cancel(self) -> None:
        """Kill the child in flight and refuse every later one. Non-blocking."""
        self._job.cancel()

    def forecast(
        self,
        rip_dir: Path,
        album_log: object,
        kept: Mapping[int, object],
        *,
        disc_tracks_hint: int | None = None,
        working: Callable[[], None] = _silent,
    ) -> RepairForecast:
        """What a repair of ``rip_dir`` would give, as its files are now.

        ``working`` is called as each file is about to be read, and before each try at
        a database, so the window can tell a check that is going on from a drive that
        has stopped: it says "the drive may be stuck" after 45 seconds without a word
        from the rip.

        ``album_log`` is the album pass's parsed log and ``kept`` the parsed
        records of the reads swapped in since, by track number: AccurateRip's
        answer for a track must be about the read the album holds. Never raises.
        """
        started = self._clock()
        try:
            found = self._forecast(rip_dir, album_log, kept, disc_tracks_hint, working)
        except Exception as exc:  # noqa: BLE001 — no answer means the track is read again
            log.exception("the repair check before re-reading failed")
            found = RepairForecast(reason=f"the check failed ({exc})")
        if self._job.cancelled:
            found = RepairForecast(reason="the rip was stopped during the check")
        return dataclasses.replace(found, seconds=self._clock() - started)

    def _forecast(
        self,
        rip_dir: Path,
        album_log: object,
        kept: Mapping[int, object],
        disc_tracks_hint: int | None,
        working: Callable[[], None],
    ) -> RepairForecast:
        audio = [
            track
            for track in (getattr(album_log, "tracks", ()) or ())
            if not is_data_track(track)
        ]
        numbers = [getattr(track, "number", None) for track in audio]
        paths = list(rip_files.rip_master_files(rip_dir, rip_log=album_log).files)
        reads = _KeptReads(
            tuple(
                kept.get(number, track) if isinstance(number, int) else track
                for number, track in zip(numbers, audio, strict=True)
            )
        )
        answers = accuraterip_answers(reads, len(paths))
        known = [n for n in numbers if isinstance(n, int)]
        if answers is None or len(known) != len(paths):
            return RepairForecast(
                reason="the rip's log could not be matched track for track with its files"
            )

        def decoder(path: Path) -> bytes:
            working()
            return self._decoder(path)

        def go_on() -> bool:
            working()
            return not self._job.cancelled

        result = verify_rip_dir(
            self._ctdb.watched(go_on),
            rip_dir,
            rip_log=album_log,
            disc_tracks_hint=disc_tracks_hint,
            decoder=decoder,
            samples_probe=self._probe,
        )
        if result is None or not differs_from_strongest(result):
            said = "" if result is None else result.message
            return RepairForecast(
                reason=f"CTDB gives no repair to make ({said})"
                if said
                else "CTDB gives no repair to make"
            )
        return forecast_repair(
            paths,
            known,
            result,
            track_frames=[self._probe(path) for path in paths],
            accuraterip_verified=answers,
            accuraterip_lookup=lambda count: lookup_for_repair(
                self._accuraterip.watched(go_on),
                album_log,
                count,
                self._job.cancelled,
            ),
            decoder=decoder,
            missing_tool=FlacRewriter(runner=killable_runner(self._job)).missing(),
        )

    def _decoder(self, path: Path) -> bytes:
        return decode.decode_flac_to_pcm(path, runner=decode.killable_runner(self._job))

    def _probe(self, path: Path) -> int:
        return decode.total_samples(
            path, runner=decode.killable_probe_runner(self._job)
        )


__all__ = ["RepairFirstCheck"]
