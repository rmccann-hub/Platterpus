# SPDX-License-Identifier: GPL-3.0-only
"""When a finished rip's FLACs are replaced: make everything made from them again.

Two things replace them after the rip: the automatic CTDB repair (TASKS R133), which
changes the audio, and a cover asked for again (TASKS R427), which adds a picture.
Either way the copies in other formats, the checksums and the checks were made from
files that are no longer there. This is the one place that makes them again, moved
out of ``main_window_ctdb_repair`` when the cover became its second caller, with
what both need to know of the rip (:class:`FinishedRip`).

A mixin under the two that use it (``docs/architecture.md`` §3.6), so the window's
class list has no line for it.
"""

from __future__ import annotations

import dataclasses
import logging
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Final

from platterpus import derived_extras, diagnostics, rip_files
from platterpus.adapters import transcode
from platterpus.adapters.transcode import TranscodeResult, transcode_files
from platterpus.copies_made import copies_of
from platterpus.cover_again import CoverPlan
from platterpus.ctdb.repair_promise import copies_left_text
from platterpus.ui.main_window_shared import MainWindowShared

if TYPE_CHECKING:
    from platterpus.ui.post_rip_record import PostRipRecord

log = logging.getLogger(__name__)

#: How many finished rips are remembered. A repair starts within seconds of its
#: rip and a cover is asked for only of the newest one, so a handful is plenty.
_RIPS_KEPT: Final[int] = 4

#: What the copies are made again from, as the lines about it say.
REPAIRED_FLAC: Final[str] = "the repaired FLAC"
FLAC_WITH_COVER: Final[str] = "the FLAC with its cover"


@dataclass(frozen=True)
class FinishedRip:
    """What later work on a rip needs to know of it, frozen at the rip's finish.

    Read on the GUI thread when the rip finishes, because by the time a CTDB
    repair or a second try for the cover starts, the window may describe another
    disc and Settings may have changed: the format re-made must be the one this
    rip made, not the one chosen since.
    """

    rip_dir: Path
    rip_log: object | None
    disc_tracks_hint: int | None
    transcode_fmt: str
    mp3_vbr_quality: int
    flac_verify: bool
    #: Opus's bitrate and Vorbis's quality as this rip made them (the owner's
    #: "Do all" of 2026-12-05), so a re-made copy matches the first.
    opus_bitrate_kbps: int = transcode.OPUS_BITRATE_KBPS_DEFAULT
    vorbis_quality: int = transcode.VORBIS_QUALITY_DEFAULT
    #: AAC's bitrate as this rip made it (TASKS R318), for the same reason.
    aac_bitrate_kbps: int = transcode.AAC_BITRATE_KBPS_DEFAULT
    #: The image and the de-emphasised copy are made from the FLACs too, so a
    #: repair makes them again (TASKS R201, R203); None when none was asked.
    extras_plan: derived_extras.ExtrasPlan | None = None
    log_file: Path | None = None
    #: What this rip was to do with its cover, for a second try (TASKS R427).
    cover_plan: CoverPlan | None = None


def forget_replaced_files(record: PostRipRecord) -> None:
    """Clear what was measured from FLACs that have since been replaced.

    Cleared, not kept: a claim about a file that is no longer there is not a result.
    """
    record.checksums = None
    record.audio_md5 = None
    record.flac_verify = None
    record.derived_verify = None  # it said the copies match those FLACs


class RemakeMixin(MainWindowShared):
    """The re-make of what was made from a rip's FLACs (see the module docstring)."""

    # A class default, so `MainWindow.__init__` (at its size cap) needs no line.
    # Replaced and never changed in place: a class default is shared.
    _finished_rips: dict[int, FinishedRip] = {}

    def _note_finished_rip(self, rip: FinishedRip) -> None:
        """Keep what later work on THIS rip would need, under its generation."""
        kept = {**self._finished_rips, self._rip_generation: rip}
        self._finished_rips = {n: kept[n] for n in sorted(kept)[-_RIPS_KEPT:]}

    def _rerun_after_masters_changed(
        self, generation: int, masters: str, *, closing: bool = False
    ) -> None:
        """Re-make the derived copies and re-check what is on disk now.

        ``masters`` names what the copies are made from, for the lines the person
        reads (:data:`REPAIRED_FLAC`, :data:`FLAC_WITH_COVER`).

        Only for the album on screen: every launcher below registers against the
        current rip (``_launch_post_rip_daemon``), so for an album the window has
        moved on from the copies are left, and that is said (`_tell_copies_left`). A
        window that is ``closing`` starts nothing either.
        """
        context = self._finished_rips.get(generation)
        record = self._post_rip_record(generation)
        if context is None:
            return
        if closing or generation != self._rip_generation:
            log.warning(
                "%s first: the derived copies and checksums of %s were not made "
                "again from %s",
                "the window closed" if closing else "a newer rip started",
                context.rip_dir,
                masters,
            )
            self._tell_copies_left(generation, masters, closing=closing)
            return
        if record is None:
            return
        if record.log_file is not None:
            # Where the album is NOW. A cover can be asked for after the move to the
            # library, which updates the record and not what was frozen at the finish.
            context = dataclasses.replace(
                context, rip_dir=record.log_file.parent, log_file=record.log_file
            )
        forget_replaced_files(record)
        rederive: threading.Thread | None = None
        if context.transcode_fmt:
            record.transcode = None
            record.derived_verify = None
            rederive = self._start_rederive(context, masters)
            self._start_derived_verify(
                context.rip_dir, context.transcode_fmt, wait_for=rederive
            )
        rederive = self._start_reextras(context, record, masters) or rederive
        self._start_checksums(context.rip_dir, wait_for=rederive)
        if context.flac_verify:
            self._start_flac_verify(context.rip_dir, wait_for=None)

    def _copies_beside(
        self, generation: int, *, with_cover: bool = False
    ) -> tuple[str, ...]:
        """The copies this rip has, by name: made, not only asked for (TASKS R492).

        ``with_cover``: only those that can hold the album's cover (R503).
        """
        rip = self._finished_rips.get(generation)
        if rip is None:
            return ()
        record = self._post_rip_record(generation)
        return copies_of(
            rip.transcode_fmt,
            rip.extras_plan,
            rip.rip_log,
            transcoded=record.transcode if record is not None else None,
            extras=record.derived_extras if record is not None else None,
            with_cover=with_cover,
        )

    def _tell_copies_left(
        self, generation: int, masters: str, *, closing: bool
    ) -> None:
        """Say which copies still come from the files that were replaced (R490).

        Until 0.7.144 only the log file knew: the album read as repaired, and its
        MP3s held the track as it was first read.
        """
        only_the_cover = masters == FLAC_WITH_COVER
        text = copies_left_text(
            self._finished_rips[generation].rip_dir.name,
            ", ".join(self._copies_beside(generation, with_cover=only_the_cover)),
            masters,
            closing=closing,
        )
        if not text:
            return
        diagnostics.record(
            diagnostics.WARNING,
            "copies.not_made_again",
            text,
            where="ui.main_window_remake",
        )
        self._rip_progress.append_log_line(text)

    def _start_rederive(self, context: FinishedRip, masters: str) -> threading.Thread:
        """Transcode the whole album again from the FLACs on disk now, on a daemon.

        The same function and the same settings as the first transcode
        (``adapters/transcode.transcode_files``), so the copies are made the same
        way; its result replaces the first one in the report.
        """
        fmt = context.transcode_fmt
        self._rip_progress.append_log_line(
            f"ⓘ Making the {fmt.upper()} copies again from {masters}…"
        )

        def compute(_still_current: Callable[[], bool]) -> object:
            paths = list(
                rip_files.rip_master_files(
                    context.rip_dir, rip_log=context.rip_log
                ).files
            )
            try:
                return transcode_files(
                    paths,
                    fmt=fmt,
                    mp3_vbr_quality=context.mp3_vbr_quality,
                    opus_bitrate_kbps=context.opus_bitrate_kbps,
                    vorbis_quality=context.vorbis_quality,
                    aac_bitrate_kbps=context.aac_bitrate_kbps,
                )
            except Exception:  # noqa: BLE001 — must never crash the GUI
                log.exception("re-making the copies failed unexpectedly")
                return TranscodeResult(error="failed unexpectedly")

        return self._launch_post_rip_daemon(
            compute=compute,
            signal=self.transcode_done,
            thread_attr="_post_rip_thread",
        )

    def _start_reextras(
        self, context: FinishedRip, record: PostRipRecord, masters: str
    ) -> threading.Thread | None:
        """Make the image and the extra copies again from the FLACs on disk now.

        Each was made from the files that were replaced, so they are made again the
        way they were first made (`derived_extras.run_extras`); the HDCD answer is
        asked again too, of the files now on disk. None when none was asked. The
        formats ticked under *Also make* count (TASKS R427): until then a rip with
        only those kept the copies of the tracks as they were before.
        Runs on the post-rip thread's slot, after the format copy if there is one
        (the launcher waits on the thread it replaces).
        """
        plan = context.extras_plan
        if plan is None or not (
            plan.disc_image or plan.deemphasised_copy or plan.formats
        ):
            return None
        record.derived_extras = None
        self._rip_progress.append_log_line(
            f"ⓘ Making any disc image and extra copies again from {masters}…"
        )
        before = self._post_rip_thread

        def compute(_still_current: Callable[[], bool]) -> object:
            if before is not None:
                before.join()  # the re-made format copy reads the same files
            paths = list(
                rip_files.rip_master_files(
                    context.rip_dir, rip_log=context.rip_log
                ).files
            )
            return derived_extras.run_extras_guarded(
                plan, paths, context.rip_log, context.log_file
            )

        return self._launch_post_rip_daemon(
            compute=compute,
            signal=self.derived_extras_done,
            thread_attr="_post_rip_thread",
        )
