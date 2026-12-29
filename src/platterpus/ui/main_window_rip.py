"""Rip lifecycle for the main window.

Extracted from ``main_window`` (2026-06-13 modularization) as a mixin —
the single largest concern: starting a rip, the cancel → force-stop
escalation, eject, the finish handler (fidelity verdict, auto-heal,
auto-eject), the unknown-album flow, post-rip tagging, and backend-
independent cover art. ``MainWindow`` inherits this, so its methods stay
reachable as ``window._on_rip_finished`` etc. (which the test suite and Qt
signal connections depend on).

Contract this mixin expects from the host window (all set in
``MainWindow.__init__``): the widgets ``self._track_table``,
``self._rip_progress``, ``self._rip_controls``, ``self._drive_picker``,
``self._disc_info_panel``; the adapters ``self._backend``,
``self._metaflac``; ``self._config``; the rip-state attributes
``self._rip_worker``/``_rip_thread``/``_active_rip_params``/
``_rip_cancelled``/``_auto_retry_done``/``_force_stop_done``/
``_force_stop_timer``/``_force_stop_thread``/``_eject_thread``/
``_post_rip_thread``/``_cover_art_fetcher``/``_pending_picard_launch``/
``_current_release_id``/``_current_release_detail``/``_ctdb_client``/``_ctdb_thread``/
``_flac_verify_thread``/``_derived_verify_thread``;
the ``rip_post_processing_done``, ``cover_art_done``,
``ctdb_verify_done``, ``flac_verify_done``, ``transcode_done`` and
``derived_verify_done`` signals;
and the cross-mixin methods
``self._auto_apply_known_offset`` / ``self._on_drive_setup`` (DriveMixin).

Future contributors: the rip itself runs in ``workers/rip_worker.py`` via a
backend behind the ``RipBackend`` ABC — this file is GUI orchestration
only. To support a new backend's log, extend the sniff/parse block in
``_on_rip_finished`` and ``fidelity_summary`` (see ``docs/architecture.md``).
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from time import monotonic as _monotonic
from typing import TYPE_CHECKING, Final

from PySide6.QtCore import Qt, QThread, QTimer
from PySide6.QtWidgets import QMessageBox

if TYPE_CHECKING:
    from PySide6.QtWidgets import QPushButton, QSystemTrayIcon

    from platterpus.adapters.musicbrainz_client import ReleaseDetail, TrackSummary
    from platterpus.ui.track_table import AlbumMetadata
    from platterpus.workers import ShutdownDeadline

# `report_writer` is imported HERE, at load, and never inside a method (R118).
# The close path flushes through it, and a close can come from a session logout
# that has already taken the AppImage's mount away: on 0.7.115 the first import
# of this module happened inside `closeEvent` after SIGTERM, found no file, and
# raised `ImportError` out of the close. A module the window holds from start-up
# needs no file system on the way out.
from platterpus import (
    cancel_cause,
    cancel_rescue,
    cue_emphasis,
    derived_extras,
    drive_control,
    exit_work,
    leftover_temporaries,
    lyrics,
    report_writer,
    rip_addendum,
    rip_failure_evidence,
    rip_files,
    tag_hygiene,
    unrecognised_output,
)
from platterpus.adapters import cover_art
from platterpus.adapters.accuraterip_db import AccurateRipHttpImpl
from platterpus.adapters.cache_probe import active_probe_groups
from platterpus.adapters.cover_retry import CoverRetry
from platterpus.adapters.cyanrip_name_lengths import RipNaming
from platterpus.adapters.derived_verify import DerivedVerifyResult
from platterpus.adapters.flac_verify import DEFAULT_RUNNER as FLAC_RUNNER
from platterpus.adapters.flac_verify import FlacVerifyResult, verify_flac_files
from platterpus.adapters.rip_backend import RipMetadata, TrackTag
from platterpus.adapters.transcode import DEFAULT_RUNNER as TRANSCODE_RUNNER
from platterpus.adapters.transcode import (
    EMBEDS_COVER_ART,
    TranscodeResult,
    transcode_files,
)
from platterpus.adapters.transcode import (
    SUPPORTED_FORMATS as TRANSCODE_FORMATS,
)
from platterpus.adapters.transcode import extension_for as transcode_extension_for
from platterpus.cancel_cause import CancelCause
from platterpus.classical_tags import ClassicalTags
from platterpus.cover_again import CoverPlan
from platterpus.ctdb.decode import decode_flac_to_pcm
from platterpus.ctdb.repair_first import why_not_repair_first
from platterpus.disc_identity import IDENTITY_MISMATCH, check_disc_identity
from platterpus.drive_profiles import OffsetSource
from platterpus.error_positions import report_block as error_positions_block
from platterpus.finish_wording import (
    NO_DIAGNOSIS,
    cancelled_folder,
    cancelled_status,
    failure_banner_text,
    force_stop_cost,
    stall_next_step,
)
from platterpus.first_pass_reread import snapshot as first_pass_snapshot
from platterpus.folder_watch import left_sentence
from platterpus.isrc_provenance import report_block as isrc_report_block
from platterpus.offset_config import is_offset_configured
from platterpus.parsers.cyanrip_log import looks_like_cyanrip_log, parse_cyanrip_log
from platterpus.parsers.rip_log import (
    RereadAgreement,
    RipLog,
    TrackResult,
    parse_rip_log,
)
from platterpus.paths import LOG_PATH
from platterpus.record_drive_declared import report_block as drive_declared_block
from platterpus.record_embed import EmbeddedRecord
from platterpus.record_system import report_block as ripper_system_block
from platterpus.replaced_read_errors import (
    ErrorsInReplacedReads,
    errors_in_replaced_reads_of,
)
from platterpus.report_types import ArtifactsBlock, DebugBlock, TimingBlock
from platterpus.rip_addendum import read_log_with_addendum
from platterpus.rip_pass_exit import PassExits, securing_fact
from platterpus.ripper_ending import status_suffix
from platterpus.securing_time_limit import toc_track_seconds
from platterpus.sibling_names import eac_log_name
from platterpus.tag_preview import track_of_each_file, unknown_album_metadata
from platterpus.track_record_sources import keeps_finished_tracks
from platterpus.tray_reading import once_closed
from platterpus.ui import message_boxes
from platterpus.ui.drive_setup_dialog import offset_button_label
from platterpus.ui.main_window_helpers import (
    NO_DRIVE_TITLE,
    FinishedLine,
    _dir_has_audio,
    ambiguous_overwrite_text,
    fidelity_summary,
    free_album_folder_template,
    known_album_folders,
)
from platterpus.ui.main_window_one_start import OneStartMixin
from platterpus.ui.main_window_remake import FinishedRip
from platterpus.ui.post_rip_record import EacLogRender, PostRipRecord
from platterpus.ui.unknown_album import (
    apply_track_tags,
    launch_picard_for,
)
from platterpus.ui.window_modality import run_window_modal
from platterpus.unreadable_track import unreadable_tracks
from platterpus.verdict import expected_track_total, recount_accuraterip_summary
from platterpus.verified_read_chase import (
    KEPT_FIRST_READ,
    KEPT_SECURING_PASS,
    KEPT_VERIFIED_REREAD,
    kept_read,
)
from platterpus.work_progress import WorkCounter
from platterpus.workers import start_worker_thread
from platterpus.workers.ctdb_worker import verify_rip_dir
from platterpus.workers.derived_verify_worker import (
    verify_rip_dir as verify_derived_dir,
)
from platterpus.workers.flac_verify_worker import verify_rip_dir as verify_flac_dir
from platterpus.workers.rebuild_tools import TrackRebuilder
from platterpus.workers.repair_first_check import RepairFirstCheck
from platterpus.workers.rip_worker import RipParameters, RipWorker

log = logging.getLogger(__name__)

# How long after Cancel to wait before auto-force-stopping the drive (the
# in-container reader can keep it spinning). The user can hit Force stop to
# escalate sooner.
_FORCE_STOP_COUNTDOWN_MS: int = int(drive_control.FORCE_STOP_COUNTDOWN_S * 1000)
"""The cancel rescue countdown, in Qt's milliseconds.

Derived from `drive_control.FORCE_STOP_COUNTDOWN_S` rather than spelled again:
the rip worker's wait for the ripper's log footer is budgeted against that
same number, and a countdown raised here while the wait stayed put would put
the two back out of step — which is the shape that produced the defect the
wait exists to fix.
"""

# How long stopping the in-container reader may take after a window close, in
# total: the reader's SIGTERM grace, so a slow read can finish and the log keep its
# footer (2026-09-30), plus 5 s for the SIGKILL escalation. The escalation's share
# was chosen against what the fast path costs: on rootless podman the in-container
# processes are host-visible, so `fuser -k` is effectively instant (measured at
# 0.12 s on the rig), and 5 s caps the pathological case, where every step misses
# and the `distrobox enter` fallback would otherwise be waited out. It no longer
# holds the window: the stop runs as exit work (`exit_work`), so the window closes
# at once and the process, windowless, lingers at most this long plus the join's
# margin. A close without a rip in flight is untouched.
_SHUTDOWN_DRIVE_FREE_BUDGET_S: float = drive_control.READER_TERM_GRACE_S + 5.0

# How long the rip may go with NO signal from the worker (no progress line, no
# status, no log output) before the liveness watchdog calls it a stall and shows
# the notice. cyanrip streams several lines a second while healthy, so tens of
# seconds of total silence means it's blocked in a read — almost always a wedged
# drive (e.g. an unsupported lead-out overread on the last track). Generous
# enough not to false-alarm on a slow re-read burst; short enough to reassure
# quickly that the freeze is *seen*.
_RIP_STALL_THRESHOLD_S: float = 45.0

# Bound on how long the checksum step waits for in-flight tagging/transcode to
# settle before hashing (mirrors the CTDB/FLAC-verify settle bound), so a wedged
# post-rip step can't hang the digest thread forever.
_CHECKSUM_SETTLE_TIMEOUT_S: float = 120.0

# Guards the lazily-created ``_post_rip_failures`` record. Module-level rather
# than per-window because the record is created by whichever post-rip daemon
# fails FIRST, and two of them can die in the same instant — a read-modify-write
# race there would drop one of the two failures we are adding the record to
# capture. Held only for a dict write, so contention is nil.
_POST_RIP_FAILURE_LOCK: threading.Lock = threading.Lock()

#: Every step that may still touch a finished rip's files or its records, by the
#: attribute its thread is kept in. One list, read by "is it all over?" and by "what
#: is still running?", so the two cannot differ. The SATA link's check is one: it
#: writes the report and the EAC-layout log again when it lands (TASKS R455).
_POST_RIP_STEPS: Final[tuple[str, ...]] = (
    "_post_rip_thread",
    "_ctdb_thread",
    "_flac_verify_thread",
    "_derived_verify_thread",
    "_checksums_thread",
    "_comparison_thread",
    "_kernel_link_thread",
)


class OffGuiThreadWidgetRead(RuntimeError):
    """A method that reads Qt widgets was called off the GUI thread.

    Raised, not asserted: an ``assert`` is removed by ``python -O``, and this
    check guards a data race on the track table's widgets (BUG-1), which is
    exactly the behaviour that must not vanish with an interpreter flag
    (external review of 2026-10-27, item 3.2).
    """


@dataclass(frozen=True)
class TaggingResult:
    """Outcome of the post-rip unknown-album tagging pass.

    Why this type exists (2026-07-31): ``apply_track_tags`` logs each per-file
    ``MetaflacError`` at WARNING and returns the files that *succeeded* — and the
    caller threw that return value away. So a total tagging failure (the disk
    filled during the metaflac pass; ``metaflac`` vanished; every filename lacked
    a leading track number) shipped a whole album of untagged FLACs while the
    window said "Done." and the JSON report said nothing at all. This carries the
    facts back to the GUI thread so the user and the report both learn about it.

    ``attempted`` counts the masters we tried to tag; ``tagged`` how many took
    their tags. ``failures`` are the basenames that did not (kept as names, not
    paths, because that is what a user reads and what the report shows).
    ``error`` is a whole-pass failure — the step raised or never ran — as opposed
    to per-file failures.
    """

    ran: bool = False
    attempted: int = 0
    tagged: int = 0
    failures: tuple[str, ...] = ()
    error: str = ""

    @property
    def ok(self) -> bool:
        """True when the pass ran and every file we attempted took its tags.

        A pass with nothing to tag (``attempted == 0``) is *not* a failure — an
        empty album folder is the caller's problem to report, not this pass's.
        """
        return not self.failures and not self.error


def _rip_master_paths(rip_dir: Path, rip_log: object | None) -> list[Path]:
    """The FLAC masters **this rip** wrote, for a step that is about to change them.

    Every post-rip step below (tagging, colon-restore, transcode, and the FLAC
    re-compress removed on 2026-10-07) used to answer this with
    ``rip_dir.rglob("*.flac")``. Unlike the verification steps — which only
    *read* — these **mutate or derive from** whatever they find, and "the FLACs
    in the album folder" is not "the FLACs this rip wrote".
    One ordinary sequence puts a stranger's file there: cancel a rip (partial
    files remain, one of them a truncated FLAC), fix a track title, re-rip and
    choose *Replace* — the new titles produce new filenames, so the new files land
    *beside* the old ones. The raw glob then wrote this disc's metadata into the
    leftover, re-compressed it, and transcoded it into the user's library.

    :mod:`platterpus.rip_files` is the single shared answer to "which files are
    mine?" (CLAUDE.md Critical rule #6): it reads the rip's own log — which names
    one file per track — and degrades to a folder scan, logged at WARNING, when
    there is no usable log. ``rip_log`` is the already-parsed log the finish
    handler is holding, passed in so the log is not read a second time.
    """
    file_set = rip_files.rip_master_files(rip_dir, rip_log=rip_log)
    if not file_set.files:
        # Not an error we can act on here (every caller is best-effort), but it
        # must never be silent: a post-rip step that quietly did nothing is
        # indistinguishable from one that succeeded.
        log.warning(
            "no FLAC master from this rip could be identified in %s — the post-rip "
            "step has nothing to work on",
            rip_dir,
        )
    return list(file_set.files)


def _metadata_contains_colon(metadata: RipMetadata | None, release_id: str) -> bool:
    """Whether any tag value handed to cyanrip carries a literal ``:``.

    Drives the post-rip colon-restore (KDD-22). Since round 7 lap 31 such a value
    is fed **backslash-escaped** rather than substituted, so what this arms is a
    net rather than a repair — see :meth:`_metadata_has_colon` for why it is still
    armed and what would retire it. This must cover EVERY field the
    backend's ``_escape_meta_value`` touches — album artist/title, year, genre,
    the ``musicbrainz_albumid`` (``release_id``), and each track's title, artist,
    and ISRC. It previously checked only album/track title+artist, so a colon in
    year/genre/isrc/albumid kept its U+2236 in the tag forever (#29). Pure and
    testable; reads the assembled ``RipMetadata`` so it can't drift from what was
    actually sent.
    """
    if ":" in (release_id or ""):
        return True
    if metadata is None:
        return False
    for value in (
        metadata.album_artist,
        metadata.album_title,
        metadata.year,
        metadata.genre,
    ):
        if ":" in (value or ""):
            return True
    return any(
        ":" in (track.title or "")
        or ":" in (track.artist or "")
        or ":" in (track.isrc or "")
        # The classical tags are escaped too (TASKS R213); a work title holds a
        # colon more often than not.
        or any(":" in value for _key, value in track.classical.tag_pairs())
        for track in metadata.tracks
    )


# Field-preserving merge below: one type parameter, `T`, so the "keep what we
# had" rule is checked against each field's real type instead of collapsing to
# Any (a module-level TypeVar until Python 3.12 became the floor, 2026-11-02).


def _reported[T](new: T, current: T) -> T:
    """``new`` when the re-rip's log actually reported it, else ``current``.

    The re-rip log is external output, so a field it didn't print parses as None /
    empty. Letting that overwrite a real first-pass value would *delete* known
    facts about the shipped file — worse than the stale value we're fixing. So an
    unreported field keeps what we had.
    """
    return current if new is None or new == "" or new == {} else new


def _verified_by_this_read[T](new: T, current: T, *, track: int, field: str) -> T:
    """A verification claim the SHIPPED read must earn for itself. No fallback.

    This is the sibling of :func:`_reported` and it deliberately does the opposite
    thing, because a *description* and a *claim of proof* fail in opposite
    directions.

    `_reported` keeps the first pass's value when the re-rip didn't print one, on
    the reasoning that discarding a known fact is worse than keeping a stale one.
    That reasoning holds for a descriptive field. It **inverts** for an
    AccurateRip result, because an AccurateRip verdict is not a description of a
    track — it is the assertion *"a shared database confirmed these exact bytes"*.
    The first pass's verdict confirmed the bytes we THREW AWAY. Carrying it onto
    the replacement means the banner, the JSON report, the per-track table and the
    EAC log all state a verification that never happened for the audio on disk.

    So an unreported verification becomes **unknown**, not inherited. Unknown is
    honest and the UI already renders it ("not in DB" / no checkmark); a stale
    "verified" is the single worst thing this program can say, and it is the exact
    class of failure KDD-30 exists to prevent.

    Dropping a value is a fact worth recording, so it is logged: a track that
    silently lost its verdict would otherwise look like a disc that AccurateRip
    simply doesn't know.
    """
    if new is None or new == "" or new == {}:
        if current is not None and current != "" and current != {}:
            log.info(
                "track %d: dropping the first pass's %s — its file was replaced by "
                "a re-rip whose log reported no %s, so the shipped bytes were never "
                "checked against AccurateRip and must not inherit that verdict",
                track,
                field,
                field,
            )
        return new
    return new


def _merge_shipped_track(
    track: TrackResult,
    shipped: TrackResult | None,
    verdicts: dict[int, bool],
    agreements: dict[int, RereadAgreement] | None = None,
    single_read: bool = False,
) -> TrackResult:
    """One track's first-pass record, corrected to describe the shipped file.

    Pure and module-level so the merge rule is readable and directly testable
    (same reason ``_format_cache_defeat`` lives outside its mixin). ``shipped`` is
    the re-rip's parsed record for this track, or None when nothing was swapped in.

    Every field is named explicitly rather than looped over: this is the rule that
    decides what a CRC and an AccurateRip verdict are *about*, so it should be
    readable line by line — and naming them lets the type checker verify each one,
    which a ``**dict`` splat cannot. ``number`` and ``filename`` are deliberately
    absent: the re-rip ran in a throwaway directory under the same track number,
    so its identity fields are either irrelevant or wrong.

    ``agreements`` is the worker's ``reread_agreements``: how many reads agreed in
    each re-read, from the re-rip's own log, swapped in or not. It is applied
    with the verdict, never without it.

    ``single_read`` is True when ``shipped`` is a verified-read chase read
    (TASKS R7): one read with no ``-Z``. No re-read verdict, agreement or read
    count describes it, so all three are its own, even when unreported; the
    first pass's ``(after 3 rips)`` would render a Test/Copy pair for one read.
    """
    from dataclasses import replace

    # The album pass's own -Z facts, kept in their own slot before anything below
    # replaces them (TASKS R114; `first_pass_reread.py` says why).
    if shipped is not None or track.number in verdicts:
        track = replace(track, first_pass_reread=first_pass_snapshot(track))
    # Which pass's read the file now holds (TASKS R156), said once, here, where
    # the decision is made: a shipped record means a later read replaced the
    # file; a verdict without one means a later pass re-read the track and the
    # album pass's read stayed, under that later pass's verdict (below). A
    # CTDB repair's record names the read it started from by this.
    if shipped is not None:
        track = replace(
            track,
            kept_read_pass=KEPT_VERIFIED_REREAD if single_read else KEPT_SECURING_PASS,
        )
    elif track.number in verdicts:
        track = replace(track, kept_read_pass=KEPT_FIRST_READ)
    if shipped is not None:
        track = replace(
            track,
            copy_crc=_reported(shipped.copy_crc, track.copy_crc),
            status=_reported(shipped.status, track.status),
            # NOT `_reported`: see `_verified_by_this_read`. These three are
            # claims that a shared database confirmed specific bytes, and the
            # bytes the first pass confirmed were discarded. Inheriting them let a
            # re-ripped track read "AccurateRip verified" when the audio actually
            # shipped had never been checked at all.
            accuraterip_v1=_verified_by_this_read(
                shipped.accuraterip_v1,
                track.accuraterip_v1,
                track=track.number,
                field="AccurateRip v1 result",
            ),
            accuraterip_v2=_verified_by_this_read(
                shipped.accuraterip_v2,
                track.accuraterip_v2,
                track=track.number,
                field="AccurateRip v2 result",
            ),
            accuraterip_offset=_verified_by_this_read(
                shipped.accuraterip_offset,
                track.accuraterip_offset,
                track=track.number,
                field="AccurateRip frame-450 result",
            ),
            # `test_crc` is the other proof-shaped field: it is half of a
            # two-reads-agree pair, and pairing the first pass's Test CRC with the
            # replacement's Copy CRC would render a convergence that never
            # happened. Same rule, same reason.
            test_crc=_verified_by_this_read(
                shipped.test_crc,
                track.test_crc,
                track=track.number,
                field="Test CRC",
            ),
            rip_count=_reported(shipped.rip_count, track.rip_count),
            peak_level=_reported(shipped.peak_level, track.peak_level),
            extraction_quality=_reported(
                shipped.extraction_quality, track.extraction_quality
            ),
            replaygain=_reported(shipped.replaygain, track.replaygain),
            # HOW the shipped read went: its own speed, time and paranoia
            # counters, or none. Not `_reported`, because these describe a READ,
            # not the track, and the first pass's values describe the read that
            # was thrown away. Run C's secure re-read (2026-10-22, plan of record
            # Appendix I, defect 3) shipped track 16 from chase read 5 (4.8x,
            # 41.53 s, no skip) and both the report and the EAC-layout log printed
            # the superseded -Z read's 0.55x, 362.25 s and SKIP 1 beside its CRC.
            # A read whose log printed none of these gets none: unknown is true,
            # another read's numbers are not.
            extraction_speed=shipped.extraction_speed,
            extraction_elapsed_seconds=shipped.extraction_elapsed_seconds,
            paranoia_counts=dict(shipped.paranoia_counts),
            paranoia_scope=shipped.paranoia_scope,
            # WHEN the shipped read began (the fork's `Kept read began:`), from
            # the shipped read's own log, for the reason the four above are its
            # own (TASKS R155, the fork's round 40 lap 3 S13): the album pass's
            # instant describes the read that was thrown away. Rip 1 of the
            # 2026-11-14 run gave track 3 the album read's 05:02:54Z beside the
            # securing pass's 59D352DD, a read begun at 05:21:02Z. A
            # shipped log with no line gives "", which the report states as
            # `not_present`: unknown, never another read's time.
            kept_read_began=shipped.kept_read_began,
            kept_read_began_state=shipped.kept_read_began_state,
            # The `Other read:` lines describe the reads `rip_count` counts, so
            # they are the shipped pass's, never the album pass's beside the
            # shipped read count. The record counts agreeing reads from them
            # (`track_record_reads._converged_agreement`): round 41's secure
            # re-read gave track 3 the securing pass's 4 reads and the album
            # pass's empty lines (its 5 reads all agreed), which on a `.34` the
            # record reads would say "4 agreeing of 4" where one read of the
            # four was 061D2412 (the fork's round 41 lap 5 S18).
            other_reads=shipped.other_reads,
            other_reads_not_kept=shipped.other_reads_not_kept,
            # And whether it is one read at all (TASKS R448).
            rebuilt=shipped.rebuilt,
        )
    if single_read and shipped is not None:
        return replace(
            track,
            rip_count=shipped.rip_count,
            secure_rerip_converged=None,
            secure_rerip_agreement=None,
            secure_rerip_kept_read=None,
            secure_rerip_limit_stop=None,
            secure_rerip_ar_overrule=None,
        )
    verdict = verdicts.get(track.number)
    if verdict is not None:
        # The convergence verdict is ours, from the auto-fix history — it wins
        # over whatever the re-rip's own log did or didn't say.
        #
        # The agreement count travels WITH it, because it describes the same
        # reads: the re-rip's, from the worker's record or the swapped-in read's
        # own, else nothing. Keeping the first pass's count under the re-rip's
        # verdict would let the EAC-layout log say "at most 2 of 3 reads agreed"
        # about reads the re-rip never made.
        reread = (agreements or {}).get(track.number)
        if reread is None and shipped is not None:
            reread = shipped.secure_rerip_agreement
        track = replace(
            track,
            secure_rerip_converged=verdict,
            secure_rerip_agreement=reread,
            # The kept-read clause describes the same reads (TASKS R7): the
            # shipped read's own, never the first pass's under the re-rip's verdict.
            secure_rerip_kept_read=(
                shipped.secure_rerip_kept_read if shipped is not None else None
            ),
            # So does which limit stopped them (the fork's round 36 lap 10 S11):
            # a first-pass "stopped at our time limit" under the re-rip's verdict
            # would describe reads that are no longer the file's.
            secure_rerip_limit_stop=(
                shipped.secure_rerip_limit_stop if shipped is not None else None
            ),
            # And `.31`'s overruled agreement (their round 39 lap 1 S4): the
            # shipped read's, so the record says AccurateRip ended THESE reads.
            secure_rerip_ar_overrule=(
                shipped.secure_rerip_ar_overrule if shipped is not None else None
            ),
        )
    return track


def _ripped_audio_seconds(rip_log: object) -> float | None:
    """How much audio the rip ACTUALLY extracted, in seconds. Never raises.

    Summed from each track's sector span, which is the only figure that means
    "we read this much" on a rip that stopped early — the disc's own length says
    what was *available*, not what was taken. Returns None when the log carries
    no usable geometry, which callers read as "cannot say" rather than zero.
    """
    total = 0
    for track in getattr(rip_log, "tracks", ()) or ():
        start = getattr(track, "start_sector", None)
        end = getattr(track, "end_sector", None)
        if isinstance(start, int) and isinstance(end, int) and end >= start:
            total += end - start + 1
    # 75 sectors per second (Red Book), the same constant the TOC table uses.
    return total / 75 if total else None


@dataclass(frozen=True)
class _PendingBundle:
    """The GUI-thread snapshot of a rip, waiting for post-rip work to settle.

    A dataclass rather than a dict because `CLAUDE.md` rule #10 forbids an
    untyped dict as a pseudo-struct — and because the first version of this was a
    `dict[str, object]` that mypy could not check the field types of at all.
    """

    stamp: str
    app_version: str
    outcome: str
    album_dir: Path | None
    diagnostics: str
    generation: int
    deadline: float
    facts: dict[str, str]
    #: The rip's `-j` records, in the rips root, by archive name.
    diagnostics_files: dict[str, Path] = field(default_factory=dict)
    #: Those records again, to leave the music folder once the bundle is written
    #: (`rip_records_folder`); empty for a rip a test or a script started, whose
    #: own bundle still has to find them there.
    records_to_file: tuple[Path, ...] = ()


#: How many finished albums' records to keep addressable at once.
#:
#: Two: the album being finished and the one before it. A post-rip result that
#: arrives late arrives within seconds — the longest measured gap is the transcode
#: at ~8 s — so a deeper history would be memory held against a case that cannot
#: happen, while one would drop exactly the late result this exists to catch.
_POST_RIP_RECORDS_KEPT: Final[int] = 2


class RipMixin(OneStartMixin):
    """Start/cancel/finish a rip, plus eject, unknown-album, and cover art."""

    # State only this mixin touches, so it is declared here rather than on the
    # shared seam (``main_window_shared``), which is the map of what the window
    # exposes to *all* its mixins. Bare annotations, like every declaration on
    # that seam: they add no runtime attribute, so both are read with a
    # ``getattr`` default until the first Start assigns them (the same pattern
    # the ``_last_*`` report snapshots use).
    #
    # ``_last_tagging_result`` — the post-rip tagging outcome, folded into the
    # rip report. ``_post_rip_failures`` — ``{thread attribute: error text}`` for
    # every post-rip daemon that died instead of returning a result (see
    # ``_record_post_rip_failure``); written from those daemon threads, read on
    # the GUI thread.
    _last_tagging_result: TaggingResult | None
    _post_rip_failures: dict[str, str]
    #: The ripper's substantive stdout, snapshotted at finish. The report is
    #: written repeatedly and `_rip_worker` is None for every write after the
    #: first, so the writer must read this rather than the worker.
    _last_ripper_stdout: str
    #: The ripper's verdict on its own log, or None if the step never ran. `object`
    #: rather than the adapter's dataclass so this UI mixin does not import an
    #: adapter for a type it only forwards.
    _last_ripper_log_verification: object | None
    #: cyanrip's own records of the rip, read whole by the worker (TASKS R160).
    _last_ripper_diagnostics: tuple[EmbeddedRecord, ...] | None
    #: The post-cancel rescue's (R377, set in ``MainWindow.__init__``): the record
    #: the cancelled rip's reader names, and the event a new rip's Start sets.
    _force_stop_record: str
    _rescue_stop: threading.Event | None
    #: TASKS R403: the report a rip with no log wrote (for its bundle; reset at
    #: Start), and the last-signal time of the stall last recorded (once each).
    _rip_failure_report: Path | None
    _rip_stall_recorded_for: float
    #: The rip each step was last started for. A newer one can have begun while a
    #: step still works for the last (TASKS R500). Replaced, never changed in place.
    _post_rip_step_rip: dict[str, int] = {}

    # --- Slots: rip flow ----------------------------------------------------

    def _ask_and_start_rip(self, params: RipParameters) -> None:
        """Validate and ask, then start the worker thread (`_on_rip_requested`)."""
        # A read offset is mandatory: an accurate offset is what makes the rip
        # bit-perfect. It is the SELECTED drive's own (`_selected_drive_offset`,
        # one per drive since 2026-11-12): a drive with none gets its
        # AccurateRip-list value, else the user is pointed at the drive-setup
        # wizard — never another drive's value, which is how a second drive once
        # ripped silently at the first one's offset.
        offset_known = is_offset_configured(self._selected_drive_offset())
        if not offset_known and self._auto_apply_known_offset():
            if not self._start_still_stands():
                return  # it said so in a box, and time passed (TASKS R499)
        elif not offset_known:
            # No offset for THIS drive AND its model is not in the list →
            # the only case that still needs the wizard.
            answer = message_boxes.warning(
                self,
                "Set up your drive first",
                "No read offset is saved for this drive, so ripping can't "
                "start — an accurate read offset is what makes the rip "
                "bit-perfect, and each drive has its own.\n\n"
                "Your drive is not in AccurateRip's drive list, so its offset is not "
                "known. Settings → Set up drive… can find it from an audio CD that "
                "AccurateRip knows: it searches by itself when one is in the drive, "
                f"or press {offset_button_label(saved=False).replace('&', '')}. Or "
                "type the offset into Read offset (samples) there and click Save "
                "offset.\n\n"
                "Open the drive-setup wizard now?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if answer == QMessageBox.StandardButton.Yes:
                self._on_drive_setup()
            return

        drive = self._drive_picker.current_drive()
        if drive is not None and params.drive and drive.device != params.drive:
            # The offset is looked up for the selected drive and the rip reads
            # `params.drive`; they are set together on a drive change, so a
            # difference means one was missed, and ripping would pair one drive's
            # offset with the other's audio.
            log.error(
                "refusing to rip: the rip is for %s but %s is selected",
                params.drive,
                drive.device,
            )
            message_boxes.warning(
                self,
                "Drive changed",
                f"The rip was set up for {params.drive}, but {drive.device} is "
                "selected now, and each drive has its own read offset. Select "
                "the drive again, then press Start.",
            )
            return
        # Self-heal a stale/wrong SAVED offset before it silently ruins the rip.
        # If this drive's offset disagrees with the AccurateRip drive-list value
        # for its model (e.g. a 0 left by the old, since-removed cyanrip "offset
        # detection"), surface it and offer the list value.
        #
        # BUT respect a *deliberate* per-unit offset: if the stored provenance is
        # MANUAL (the user typed it on purpose) or CONFIRMED (two independent
        # sources already agreed), we do NOT offer to overwrite it — that would
        # re-introduce the very silent-wrong-offset the ledger's own rule
        # (`reconcile_offset`) forbids, e.g. clobbering a measured +691 on one of
        # two same-model drives with the model-list +667. Only an untrusted/
        # leftover value (a stale OFFSET_FIND, LEGACY_CONFIG, the carried-over
        # GLOBAL_CONFIG) gets the offer.
        current = self._selected_drive_offset()
        if current.value is not None and drive is not None:
            listed = self._offset_db.lookup(drive.vendor, drive.model)
            stored_source = current.record.source if current.record else None
            deliberate = stored_source in (OffsetSource.MANUAL, OffsetSource.CONFIRMED)
            if listed is not None and listed != current.value and not deliberate:
                label = f"{drive.vendor.strip()} {drive.model.strip()}".strip()
                answer = message_boxes.warning(
                    self,
                    "Read offset disagreement",
                    f"The saved read offset is {current.value:+d}, "
                    f"but the AccurateRip drive list says {listed:+d} for "
                    f"{label or 'this drive'}.\n\n"
                    "A wrong read offset makes the rip NOT bit-perfect — it "
                    f"won't match AccurateRip. Use the AccurateRip value "
                    f"({listed:+d}) instead?\n\n"
                    "Choose No only if you deliberately measured a different "
                    "offset for this exact drive.",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.Yes,
                )
                if not self._start_still_stands():
                    return  # before the write: it is for the SELECTED drive (R499)
                if answer == QMessageBox.StandardButton.Yes:
                    # Recorded as MANUAL because accepting this prompt IS a
                    # deliberate user choice — and MANUAL is the one source that
                    # always wins `reconcile_offset`, so it actually replaces the
                    # stale record (an ACCURATERIP_LIST write would tie the
                    # incumbent's confidence and be kept out). The writer also
                    # refreshes the trust line, so it stops showing a now-false
                    # disagreement.
                    self._set_read_offset_override(listed, OffsetSource.MANUAL)

        # `params` was built by the rip controls, which know nothing of drives;
        # the offset cyanrip gets (`-s`) is THIS drive's, read here, after any
        # auto-apply or correction above. None only when the gate above was
        # passed without an offset (a test stub), and then no `-s` is sent.
        params = replace(
            params, read_offset_override=self._selected_drive_offset().value
        )

        # The DISC's own track count, from the scanned TOC. The backend needs it
        # to refuse an out-of-range `-t`: cyanrip rejects the whole rip on one
        # ("Invalid track number 17, list has 16 tracks!", exit 1, nothing
        # ripped), which is exactly what happened to disc 1 of a 4-disc set
        # whose MusicBrainz medium listed 18 tracks against a 16-track disc
        # (2026-08-02). Built here rather than in the rip controls because this
        # is where the scanned disc is known; 0/None stays None so the guard
        # never invents a ceiling it cannot justify.
        params = replace(
            params, disc_track_total=getattr(self, "_current_num_tracks", 0) or None
        )
        # The drive's measured reading speed, for the up-front time estimate.
        params = replace(params, read_rate=self._read_rate_for_current_drive())
        # Whether it reads slower when asked, for the slower passes (TASKS R457).
        params = replace(params, drive_obeys_speed=self._drive_obeys_speed())
        # WHICH DISC THE TAGS BELONG TO, snapshotted now: the disc ID the scan read
        # and the MusicBrainz lookup used. Compared with the rip log's own disc ID
        # when the rip ends (`disc_identity`), because a swap the poller missed
        # would otherwise archive one album's audio under another's tags.
        params = replace(
            params, lookup_disc_id=getattr(self, "_current_disc_id", "") or ""
        )
        # Each track's length from the scanned TOC: the album pass's -Z time limit
        # (TASKS R49, the owner's word of 2026-12-16). () when the scan left none.
        toc = self._ctdb_disc_toc()
        if toc is not None:
            lengths = toc_track_seconds(toc.track_offsets, toc.leadout)
            params = replace(params, disc_track_seconds=lengths)

        if params.unknown:
            # Names from Settings and the track table, in a folder of its own.
            params = self._as_unknown_params(params)
        # With the names the rip will need (TASKS R88): a folder, log or track
        # file name over 255 bytes is refused HERE, before any read time is
        # spent, rather than by cyanrip after it has read the track. An unknown
        # disc is checked too since its typed titles name its files (R430); its
        # blanks are not faults, because each stands as its placeholder.
        ok, message = self._track_table.validate(
            self._rip_naming_for(params), blanks_are_filled=params.unknown
        )
        if not ok:
            message_boxes.warning(self, "Cannot start rip", message)
            return
        if not self._a_new_rip_may_start():
            return  # the last album's repair first (TASKS R477)
        if not params.unknown:
            # Known-disc overwrite guard (2026-07-08 trust audit): a re-rip of an
            # ALREADY-identified album to the same folder used to overwrite the
            # existing rip silently. (The unknown-disc collision case auto-suffixes
            # — v0.4.22 — but a known re-rip is often deliberate, so it gets a
            # confirm instead of silent behaviour either way.) If the target folder
            # already holds audio, ask before touching it.
            confirmed = self._confirm_known_overwrite(params)
            if confirmed is None:
                return  # user cancelled
            params = confirmed
        if not self._start_still_stands():
            return  # something changed while a question was open (TASKS R487)

        self._rip_progress.clear()
        self._work_end_all()  # the last rip's post-rip jobs (TASKS R263)
        self._rip_progress.set_status("Starting rip…")
        # A drive with no audio-cache verdict rips anyway; the user is told,
        # without a box and without a probe (TASKS R53, `cache_check_plan`).
        self._note_cache_check_at_rip_start()
        # Cleared here, set in _on_rip_cancel — so the finish handler can
        # say "cancelled" instead of "failed".
        self._rip_cancelled = False
        self._rip_cancel_cause = None
        # Stamp the rip's start for the elapsed-time record. Set here (the
        # user-perceived Start), NOT in _start_rip_worker, so an auto-heal retry
        # is included in the total — the user waited for the whole thing. cyanrip
        # logs neither its start time nor its run time, so this is the only place
        # the actual wall-clock can be measured (real-disc lesson: 2h45m actual
        # vs cyanrip's "~35m" ETA — see rip_timing.py).
        import time as _time
        from datetime import datetime as _datetime

        self._rip_started_monotonic = _time.monotonic()
        self._rip_started_at = (
            _datetime.now().astimezone().isoformat(timespec="seconds")
        )
        # Epoch start (wall time, comparable to LogRecord.created) bounds this
        # rip's slice of the session log so other albums' reports can exclude it.
        self._rip_epoch_start = _time.time()
        # SEAL THE OUTGOING RIP'S RECORD BEFORE ANY OF IT IS RESET.
        #
        # Everything below this line wipes the previous rip's state, and the lines
        # further down bump `_rip_generation`, which is what makes its in-flight
        # post-rip checks drop their results. That combination is correct — a late
        # CTDB verdict must not land in the next album's report — but for the whole
        # life of this code it was also SILENT: the checks vanished and the report
        # they left behind still said `gates: {"ctdb": "ran"}` beside a null block,
        # because a gate is derived from config and config still said the check was
        # enabled.
        #
        # Measured on the 2026-09-15 acceptance run: five of eight rips lost their
        # post-rip chain this way, the 14-track section-F rip among them (CTDB,
        # FLAC-integrity and checksums, all dropped 13 seconds in), and all five
        # reports claimed the checks ran. So the last thing we do for the outgoing
        # rip is write down what it did NOT get, while its log path and results are
        # still ours to write.
        self._seal_superseded_post_rip_work()
        # Drop the previous rip's parsed-log/report state, so a CTDB verify that
        # finishes late can never re-write THIS rip's report against the old one.
        self._last_rip_log = None
        self._last_rip_log_file = None
        self._last_rip_timing = None
        self._current_rip_window = None
        # THE POST-RIP RESULTS ARE NOT RESET HERE ANY MORE, because they no
        # longer live here. Nine `_last_*` fields used to hold them — the CTDB and
        # FLAC-integrity verdicts, the transcode and its verification, the cover
        # art, the tagging, the re-compress, and the two digest maps — and every
        # one had to be cleared at this line so a late result from the previous
        # album could not be read as this one's. That reset is what *discarded*
        # them: a check that finished 655 ms before this Start had its result
        # computed correctly and then wiped, because the field it lived in
        # belonged to "the current rip" rather than to an album. They are now
        # attributes of `ui/post_rip_record.py`'s per-album record, which is
        # created below and stays addressable afterwards, so there is nothing to
        # clear and a late result has somewhere to land.
        #
        # The `audio_md5` lesson that lived here survives the move and is worth
        # restating, because it is the reason the record holds both digests as
        # plain sibling fields: it and `checksums` are written by one handler in
        # one instant and answer one question together, and for a while only one
        # of the two was being cleared — so a rip whose digests step failed
        # inherited the previous rip's audio identity into its archival record,
        # under the schema key whose entire purpose is "is this the same audio".
        # One lifetime, because one fact.
        # v7 report snapshots (0.4.10): the PROCESS outcome, disc provenance, the
        # effective read offset, and the cover-art / secure-re-rip results. Reset
        # per rip so a debounced re-write for a NEW rip can never carry the
        # previous rip's values (the report is re-written after each async check
        # finishes; see _schedule_rip_report_write / #20-style guard).
        self._last_outcome = None
        self._last_disc = None
        self._last_read_offset_effective = None
        self._last_secure_rerip = None
        #: The ripper's substantive stdout, snapshotted at finish so the report's
        #: re-writes still carry it after the worker is torn down. See `_finish_rip`.
        self._last_ripper_stdout = ""
        self._last_ripper_log_verification = None
        self._last_ripper_diagnostics = None
        self._last_rip_error = None
        self._rip_failure_report = None
        # Post-rip daemons that died instead of returning a result. Cleared per
        # Start for the same reason as the results above: a crash recorded against
        # the previous album must not be reported against this one.
        self._post_rip_failures = {}
        # THE SETTINGS THIS RIP IS ABOUT TO RUN UNDER, frozen here rather than read
        # back when the report is written. `build_settings` and `build_gates` both
        # read `self._config`, and the report is re-written every time a post-rip
        # check lands — so a check that finishes after the user has changed a
        # setting produced a report describing a configuration the rip never had.
        # It is the same lifetime mistake as the `_last_*` fields above, in the one
        # block that looked immune because "the settings" sounds like a constant.
        #
        # `read_offset_effective` is deliberately left for the write: it is the
        # value actually handed to cyanrip, a fact about THIS rip that is not known
        # until the worker builds the argv, so it cannot drift under us. The
        # CONFIGURED offset is this drive's, as Start resolved it into `params`;
        # the config's own field is no longer what a rip reads (2026-11-12).
        from platterpus import rip_report as _rr

        self._rip_settings_snapshot = _rr.build_settings(
            self._config,
            read_offset_configured=params.read_offset_override,
            # Were this drive's measurements taken with what is installed now?
            # A stale profile never blocks the rip; its report says so (R310).
            drive_setup=self._drive_setup_report_block(),
        )
        self._rip_gate_inputs = {
            "ctdb_enabled": self._config.ctdb_verify_after_rip,
            "flac_verify_enabled": self._config.verify_flac_after_rip,
            "backend_self_verifies": self._backend.self_verifies_encode(),
            "transcode_requested": self._config.output_format in TRANSCODE_FORMATS,
        }
        # Rip generation, bumped every Start. It is the identity of this album's
        # record: every post-rip check carries the generation it launched under,
        # so its result can find its own album even after the window has moved on.
        self._rip_generation += 1
        # OPEN THE RECORD HERE, not at finish. A result has somewhere to land from
        # the moment the rip exists, so "which album is this?" has one answer
        # rather than a create-if-missing branch at each caller — and the two facts
        # frozen at Start (what the rip was ASKED to do) are written down at the
        # moment they are true rather than re-read later, which is defect #1 in
        # `ui/post_rip_record.py`.
        self._open_post_rip_record()
        # Allow exactly one auto-heal retry (rip-as-unknown) per Start, so a
        # persistent failure can't loop.
        self._auto_retry_done = False
        # Disarm any pending auto-force-stop from a previous cancel, so its
        # countdown can't fire into this fresh rip, and stop a rescue already
        # waiting (TASKS R377): it is the cancelled rip's, not this one's.
        self._force_stop_timer.stop()
        self._stop_post_cancel_rescue()
        self._force_stop_done = False
        self._rip_force_stopped = False
        self._force_stop_device = ""
        self._force_stop_record = ""

        self._start_rip_worker(params)
        self._ask_for_cover_ahead()  # beside the reading, not after it (R512)

    def _confirm_known_overwrite(self, params: RipParameters) -> RipParameters | None:
        """Guard a known-disc rip against silently overwriting an existing rip.

        Returns the params to rip with (possibly rewritten to a fresh numbered
        folder), or ``None`` if the user cancelled. If no folder the rip could land
        in holds audio, returns ``params`` unchanged (no dialog). Finding the folders
        and probing them are cheap local operations, and the dialog only waits on the
        user — nothing here blocks the GUI thread on I/O.
        """
        # The metadata the rip itself will be handed (`_start_rip_worker` builds it
        # with this same method), so the folder checked is the folder written:
        # the same track template, the same year, the same disc position.
        metadata = self._rip_metadata_for(params)
        candidates = known_album_folders(
            Path(params.output_dir), params.track_template, metadata
        )
        # Decided on the folders that EXIST. The resolver also returns a path for
        # each look-alike branch that holds no such album (an `AC-DC` artist
        # folder from an unknown-disc rip beside cyanrip's `AC∕DC`), and those
        # counted as a tie until 2026-09-28: a first rip was asked "which folder?"
        # with no Replace, over two folders neither of which existed.
        existing = tuple(f for f in candidates if f.is_dir())
        occupied = frozenset(f for f in existing if _dir_has_audio(f))
        # Several look-alike folders (`a“b`, `a”b`) and cyanrip picks one by a
        # parity we cannot see (P7d). This used to stand down; it asks now, naming
        # them all (maintainer, 2026-09-27), and it asks even when NONE holds a rip
        # (maintainer, 2026-09-28: "fix all"): the rip would still land in a folder
        # nobody chose, beside a look-alike of it.
        ambiguous = len(existing) > 1
        if not occupied and not ambiguous:
            return params  # nothing here to overwrite → proceed silently
        if ambiguous:
            log.warning(
                "%d folders could each be this album's, %d holding a rip: %s",
                len(existing),
                len(occupied),
                "; ".join(str(f) for f in existing),
            )

        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        # PlainText: the folder names below are built from the album's ARTIST, TITLE
        # and YEAR — MusicBrainz data, not ours. Critical rule #12 names this exact
        # case: under Qt's default `AutoText` a title containing `<` is swallowed as
        # an unknown tag and the user never learns text went missing. Here that would
        # mean a destructive-overwrite prompt naming the wrong folder, or a truncated
        # one, while the Replace button still does the full thing. Every name goes in
        # `setText`; the informative text below is literal in both branches.
        box.setTextFormat(Qt.TextFormat.PlainText)
        # The title rig scripts answer (`answer-dialog … Album already ripped`) for
        # every case where it is TRUE. A tie with no rip in either folder gets a
        # title that does not claim one.
        box.setWindowTitle(
            "Album already ripped" if occupied else "Which album folder?"
        )
        replace_btn: QPushButton | None = None
        if ambiguous:
            box.setText(ambiguous_overwrite_text(existing, occupied))
            # NO Replace. It means "overwrite THE existing folder", and here there is
            # no single one: consent to it would be consent to overwriting whichever
            # rip cyanrip happens to pick. Both remaining choices are safe for every
            # candidate — a new folder is free only if free under all of them.
            box.setInformativeText(
                "Rip to a new numbered folder, or cancel? Replace is not offered, "
                "because there is no single folder it would replace. To replace one, "
                "remove or rename the others and start the rip again."
            )
        else:
            target = existing[0]
            # Definite only when the one folder there IS the predicted one. A
            # look-alike of it may or may not be where cyanrip writes (P7d), so the
            # prompt must not promise an overwrite it cannot predict.
            from platterpus.adapters.cyanrip_backend import predicted_album_folder

            predicted = Path(params.output_dir) / predicted_album_folder(
                params.track_template, metadata
            )
            box.setText(
                f"“{target.name}” already contains a rip:\n{target}\n\n"
                + (
                    "Ripping here will overwrite the existing files."
                    if target == predicted
                    else "This rip may write into it and overwrite the existing "
                    "files: its name differs from the one Platterpus predicts only "
                    "where cyanrip swaps a character for a look-alike."
                )
            )
            box.setInformativeText(
                "Replace them, rip to a new numbered folder, or cancel?"
            )
            # DestructiveRole flags the overwrite; AcceptRole is the safe keep-both.
            replace_btn = box.addButton(
                "Replace", QMessageBox.ButtonRole.DestructiveRole
            )
        new_folder_btn = box.addButton(
            "Rip to a new folder", QMessageBox.ButtonRole.AcceptRole
        )
        cancel_btn = box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(cancel_btn)  # safest default: do nothing
        run_window_modal(box)
        clicked = box.clickedButton()
        # `is not None` FIRST: a dismissed box reports no clicked button (None), and
        # with Replace withheld `None is replace_btn` would be True — a closed prompt
        # read as consent to overwrite.
        if replace_btn is not None and clicked is replace_btn:
            # The consent cyanrip `.37` needs to replace those files
            # (`--overwrite-existing`); no other answer gives it.
            return replace(params, overwrite_existing=True)
        if clicked is new_folder_btn:
            track_template = free_album_folder_template(
                Path(params.output_dir),
                params.track_template,
                metadata,
            )
            return replace(
                params,
                track_template=track_template,
                overwrite_existing=False,  # a free folder: nothing to replace
            )
        return None  # Cancel (or the dialog was dismissed)

    def _as_unknown_params(self, params: RipParameters) -> RipParameters:
        """Return ``params`` rewritten for an unknown-album rip.

        No release ID (so the ripper needs no network), and the names come from
        Settings' *Track template (unknown)* over what the track table shows, a
        blank standing as its placeholder (`_rip_metadata_for`). Until 2026-12-24
        this wrote a fixed ``<artist>/<album>/%t - Track %t``: the titles you typed
        reached the tags and never the file names, and the setting did nothing
        (TASKS R430).
        """
        params = replace(
            params,
            unknown=True,
            # A different folder from the one a Replace consented to.
            overwrite_existing=False,
            release_id="",
            track_template=self._config.track_template_unknown,
        )
        # Never silently overwrite a previous unknown disc's master: two different
        # discs left at "Unknown Album" name the same folder, so one that already
        # holds audio sends this rip to a fresh "(N)" beside it. Without asking,
        # unlike a listed disc: nothing here says the two are the same album.
        output_dir = Path(params.output_dir)
        metadata = self._rip_metadata_for(params)
        folders = known_album_folders(output_dir, params.track_template, metadata)
        if not any(_dir_has_audio(folder) for folder in folders):
            return params
        track_template = free_album_folder_template(
            output_dir, params.track_template, metadata
        )
        return replace(params, track_template=track_template)

    def _rip_metadata_for(self, params: RipParameters) -> RipMetadata:
        """The tags a rip of ``params`` is handed: the track table plus the release.

        Snapshots the track table (MB lookup result + user edits). cyanrip is fed
        these tags directly so it never needs its own MusicBrainz lookup (Critical
        Rule #5, KDD-18 metadata model).

        **One snapshot, two readers**: `_start_rip_worker` hands it to the rip and
        `_confirm_known_overwrite` predicts the album folder from it, so the folder
        the guard checks is built from the tags, year and disc position the rip is
        built from. The guard used to rebuild a subset itself, without the disc
        position, and checked disc 1's folder for every disc of a set.
        """
        album = self._track_table.album_metadata()
        # Genre / disc number / per-track ISRC are MusicBrainz-only silent
        # passthroughs (not editable in the table), so they come from the stored
        # release — and only when it matches THIS rip (guards a stale detail from
        # a previous disc, and unknown-album rips where release_id is "").
        detail = self._release_detail_for(params.release_id)
        if detail is not None:
            genre = detail.summary.genre
            disc_number = detail.summary.disc_number
            total_discs = detail.summary.total_discs
            catalog_number = detail.summary.catalog_number
            barcode = detail.summary.barcode
            label = detail.summary.label
            isrc_by_number = {t.number: t.isrc for t in detail.tracks}
            # The work and movement tags (TASKS R213): the same number-keyed,
            # MusicBrainz-only passthrough as the ISRC.
            classical_by_number = {t.number: t.classical for t in detail.tracks}
            # Per-track MusicBrainz durations (ms), same number-keyed passthrough
            # as ISRC. The worker uses these to weight the overall progress bar by
            # each track's real length so the ETA tracks wall-clock (a long track
            # is a bigger slice) instead of oscillating. Absent → equal-slice.
            length_ms_by_number = {t.number: t.length_ms for t in detail.tracks}
        else:
            genre, disc_number, total_discs, isrc_by_number = "", 1, 1, {}
            classical_by_number = {}
            catalog_number, barcode, label = "", "", ""
            length_ms_by_number = {}
        metadata = RipMetadata(
            album_artist=album.artist,
            album_title=album.title,
            year=album.year,
            genre=genre,
            disc_number=disc_number,
            total_discs=total_discs,
            catalog_number=catalog_number,
            barcode=barcode,
            label=label,
            tracks=tuple(
                TrackTag(
                    number=t.number,
                    title=t.title,
                    artist=t.artist_credit,
                    isrc=isrc_by_number.get(t.number, ""),
                    length_ms=length_ms_by_number.get(t.number),
                    classical=classical_by_number.get(t.number, ClassicalTags()),
                )
                for t in self._track_table.tracks()
            ),
        )
        if params.unknown:
            return unknown_album_metadata(metadata, params.disc_track_total)
        return metadata

    def _only_tracks_for_rip(self) -> tuple[int, ...]:
        """Which tracks to rip, from the "Rip?" checkboxes.

        All ticked → rip the whole disc (empty tuple, no `-l`); a subset → just
        those track numbers (cyanrip `-l`). The table's validate() already blocked
        a zero-selection start, so a non-empty selection here is guaranteed for a
        real rip. One answer for the rip and for the name-length check before it.
        """
        if self._track_table.all_tracks_selected():
            return ()
        return tuple(self._track_table.selected_track_numbers())

    def _rip_naming_for(self, params: RipParameters) -> RipNaming:
        """What the track table needs to check the rip's names before Start.

        Built from the same snapshot the rip is handed (`_rip_metadata_for`), the
        same track selection (`_only_tracks_for_rip`) and the disc's own track
        count, so the names it checks are the names the argv will produce. The
        derived format's extension is included because the transcoder writes that
        file beside each FLAC under the same name.
        """
        output_format = str(getattr(self._config, "output_format", "flac"))
        derived = (
            transcode_extension_for(output_format) or ""
            if output_format in TRANSCODE_FORMATS
            else ""
        )
        return RipNaming(
            track_template=params.track_template,
            metadata=self._rip_metadata_for(params),
            disc_track_total=params.disc_track_total,
            only_tracks=self._only_tracks_for_rip(),
            derived_extension=derived,
        )

    def _start_rip_worker(self, params: RipParameters) -> None:
        """Spin up the rip worker thread for `params`. Shared by the initial
        Start and the auto-heal retry, so both wire signals identically."""
        params = replace(
            params,
            only_tracks=self._only_tracks_for_rip(),
            metadata=self._rip_metadata_for(params),
        )
        started = self._post_rip_record()
        if started is not None:  # the tags it was handed, kept with its record
            started.metadata = params.metadata
            started.tags_from_cd_text = self._tags_came_from_cd_text(params.unknown)
            started.release_found_by = self._release_found_by_now(
                params.unknown, params.release_id
            )
        self._rip_controls.set_rip_active(True)
        self._set_rip_lock(True)  # grey out everything that would conflict mid-rip
        # Keep the window repainting during the rip (Plasma 6 Wayland black-window
        # belt — see MainWindow.__init__ / app.py XWayland preference).
        self._repaint_timer.start()
        # Remember the params so the finish handler knows the mode + output dir.
        self._active_rip_params = params

        # Before a track is read again and again, CTDB is asked whether its repair
        # would do (KDD-55), when this rip's settings let it. Read once, at Start.
        why_not = why_not_repair_first(self._config)
        if why_not is not None:
            log.info("this rip will not ask CTDB for a repair first: %s", why_not)
        self._rip_worker = RipWorker(
            self._backend,
            params,
            repair_first=(
                RepairFirstCheck(self._ctdb_client, AccurateRipHttpImpl())
                if why_not is None
                else None
            ),
            rebuilder=TrackRebuilder(AccurateRipHttpImpl()),
        )
        self._rip_thread = QThread(self)

        # Fresh rip → clear any leftover per-track status from a previous run so
        # the live Status column starts all-pending.
        self._track_table.reset_track_status()
        # And the disc panel's AccurateRip row, which described the LAST rip
        # (review B1, 2026-11-03 Full acceptance run); the finish handler refills it.
        self._disc_info_panel.clear_accuraterip_result()

        # Make the in-progress rip reachable from the moment it starts: Open rip
        # folder → the output directory (the album subfolder appears inside as
        # cyanrip works), View log → the real-time app log. So a frozen or
        # cancelled rip is never a dead end (the "Open rip folder did nothing
        # after I force-cancelled" report). set_log_path refines these to the
        # backend's own .log / folder at finish.
        # The tracks this rip reads, for the one bar's "Track 5 of 14": the
        # ticked ones, or every row when the whole disc is ripped (an empty
        # `only_tracks` is cyanrip's "all").
        rip_tracks = params.only_tracks or tuple(
            track.number for track in self._track_table.tracks()
        )
        self._rip_progress.begin_rip(
            Path(params.output_dir), LOG_PATH, tracks=rip_tracks
        )
        # Arm the liveness watchdog: record "now" as the last-signal time and
        # start the timer. Any worker signal below refreshes it via
        # _note_rip_signal; the timer flags a stall when it goes quiet.
        import time as _time

        self._last_rip_signal_at = _time.monotonic()
        self._rip_liveness_timer.start()

        self._rip_worker.log_line.connect(self._rip_progress.append_log_line)
        self._rip_worker.progress.connect(self._rip_progress.set_progress)
        self._rip_worker.status.connect(self._rip_progress.set_status)
        # The time left, inside the one bar, in the one form (TASKS R263).
        self._rip_worker.time_left.connect(self._rip_progress.set_time_left)
        # Feed the liveness watchdog: every worker signal is proof the rip is
        # alive, so refresh the last-signal timestamp (and clear any stall notice)
        # on each. Connected to the high-frequency signals — progress, status,
        # and raw log lines — so even a phase with no percent movement (encode,
        # verify) still counts as alive as long as output flows.
        self._rip_worker.log_line.connect(self._note_rip_signal)
        self._rip_worker.progress.connect(self._note_rip_signal)
        self._rip_worker.status.connect(self._note_rip_signal)
        # Follow the rip in the track table — highlight the row the ripper is on
        # and advance the live Status column (current row → ripping, each finished
        # track → done).
        self._rip_worker.current_track.connect(self._track_table.highlight_track)
        # …and name the track in the one progress bar ("Track 5 of 14").
        self._rip_worker.current_track.connect(self._rip_progress.set_current_track)
        self._rip_worker.current_track.connect(self._track_table.mark_track_ripping)
        self._rip_worker.track_completed.connect(self._track_table.mark_track_done)
        self._rip_worker.error.connect(self._on_rip_error)
        self._rip_worker.finished.connect(self._on_rip_finished)
        # *Stop this track* follows this rip (`main_window_stop_track.py`).
        self._wire_stop_track(self._rip_worker)

        # Standard one-shot teardown + start (finished → quit → deleteLater,
        # rip begins on start_rip when the thread spins up).
        start_worker_thread(
            self._rip_worker, self._rip_thread, self._rip_worker.start_rip
        )

    def _note_rip_signal(self, *_args: object) -> None:
        """Refresh the liveness clock — the rip just proved it's alive.

        Connected to every high-frequency worker signal. Also clears a showing
        stall notice the instant output resumes, so a brief slow patch that
        tripped the watchdog vanishes as soon as the drive gets going again.
        Ignores its signal args (it's wired to several differently-typed signals).
        """
        import time as _time

        now = _time.monotonic()
        if getattr(self, "_rip_stall_recorded_for", None) == self._last_rip_signal_at:
            rip_failure_evidence.note_resumed(now - self._last_rip_signal_at)
        self._last_rip_signal_at = now
        self._rip_progress.set_stall_notice(None)

    def _check_rip_liveness(self) -> None:
        """Timer slot: surface a stall notice when the worker has gone quiet.

        Runs on the GUI thread and only reads a timestamp — never blocks. When
        the drive wedges, the worker parks in a blocking read and stops emitting,
        so `_last_rip_signal_at` stops advancing while this keeps ticking; once
        the gap crosses the threshold we show the notice (and keep the elapsed
        time fresh each tick). Guarded on a rip actually being in flight.
        """
        if self._rip_thread is None or self._last_rip_signal_at == 0.0:
            return
        import time as _time

        from platterpus.rip_timing import format_duration

        idle = _time.monotonic() - self._last_rip_signal_at
        if idle < _RIP_STALL_THRESHOLD_S:
            return
        # Name the most likely culprit when it applies: overread on the last
        # track is the confirmed lead-out-hang cause on some drives (BDR-209D).
        overread_hint = ""
        if (
            self._active_rip_params is not None
            and self._active_rip_params.force_overread
        ):
            overread_hint = (
                " Overread is on, which can hang some drives while reading the "
                "last track's lead-out — turn it off in Settings if this keeps "
                "happening."
            )
        next_step = stall_next_step(
            self._rip_cancelled, keeps_finished=self._ripper_keeps_finished()
        )
        self._rip_progress.set_stall_notice(
            f"⚠ No progress for {format_duration(idle)} — the drive may be stuck. "
            f"{next_step}{overread_hint}"
        )
        # RECORDED, once per stall (TASKS R403): the banner was all a stall left,
        # so a bundle never said the drive had hung. One stall is one value of
        # the last-signal clock, which only output moves on.
        if getattr(self, "_rip_stall_recorded_for", None) != self._last_rip_signal_at:
            self._rip_stall_recorded_for = self._last_rip_signal_at
            rip_failure_evidence.record_stall(
                idle_s=idle,
                threshold_s=_RIP_STALL_THRESHOLD_S,
                track=self._rip_progress.current_track(),
                overread=bool(overread_hint),
                cancelled=self._rip_cancelled,
            )

    def _on_rip_cancel(self, cause: CancelCause | None = None) -> None:
        """Cancel the rip. ``cause`` names the caller; ``None`` is the button.

        Every route that stops a rip comes through here, so the cause is said by
        the caller and never assumed (TASKS R62, `cancel_cause.py`).
        """
        if self._rip_worker is None:
            return
        self._rip_cancel_cause = cause or cancel_cause.USER
        # Cancel is the single most consequential thing a user can press during a
        # rip, and until now it wrote NOTHING to the log — so a report about a
        # cancel that misbehaved (a drive left spinning, a rip recorded as failed)
        # arrived with no record of when, or whether, it was even pressed. The
        # rescue deadline goes in the same line so the log carries the window a
        # reader has to reason about (rig session, 2026-07-30).
        log.info(
            "rip cancel requested by %s; arming the %ds force-stop rescue",
            cancel_cause.who(self._rip_cancel_cause),
            _FORCE_STOP_COUNTDOWN_MS // 1000,
        )
        self._rip_cancelled = True
        self._drop_cover_ahead()
        self._force_stop_done = False
        self._note_cancelled_rips_record()
        # Capture the device NOW, not when the timer fires. Prefer the drive this
        # rip is actually using (`params.drive`) over whatever the picker happens
        # to show — the picker is a UI control the user can change during the five
        # seconds, and the rescue must target the drive that is still spinning.
        # Same precedence the auto-eject path already uses.
        active = getattr(self, "_active_rip_params", None)
        self._force_stop_device = (
            getattr(active, "drive", "") or self._drive_picker.current_device() or ""
        )
        # What happens next, as it happens: cyanrip stops once the read in hand
        # returns (up to 81 s measured on a damaged disc), and only then, or two
        # minutes on, does the rescue armed below act, without ejecting
        # (`cancel_rescue.RESCUE_READ_WAIT_S`). Until 2026-12-27 this promised a
        # force-stop in 5 seconds, which nothing had done since R357.
        self._rip_progress.set_status(
            "Cancelling rip… the drive finishes the read in progress first, up to a "
            f"minute or two on a damaged disc. {force_stop_cost(self._ripper_keeps_finished())}"
        )
        self._rip_worker.cancel()
        self._rescue_outcome = []  # this cancel's rescue has not answered yet
        self._force_stop_timer.start(_FORCE_STOP_COUNTDOWN_MS)
        # The status above names Force stop, so it is shown from now (UX review
        # M4; `RipControls._refresh_button_state` says why not before).
        self._rip_controls.set_force_stop_keeps(self._ripper_keeps_finished())
        self._rip_controls.set_cancel_requested(True)

    def _ripper_keeps_finished(self) -> bool:
        """Does the ripper in use keep the finished tracks of a killed rip (R513)?

        The banner the newest dependency check captured, as Help → About shows it: held
        in memory, so nothing waits. No check yet, or no banner: False, the greater cost.
        """
        from platterpus.deps import build_notes
        from platterpus.deps import manager as dep_manager

        report = dep_manager.latest_report()
        banner = build_notes.ripper_banner(report) if report is not None else None
        return keeps_finished_tracks(banner or "")

    def _auto_force_stop(self) -> None:
        """Countdown elapsed after Cancel — free the DEVICE, and never eject.

        **This used to call `_do_force_stop`, which ejects, and the difference is
        the whole reason the rescue can now stay armed.**

        The history is two bugs pulling in opposite directions. Until 2026-08-18
        the rescue fired after every cancel including the ones that worked, so a
        disc came out of a drive nobody asked to open; the fix disarmed the rescue
        the moment the child was reaped. That fix was right about the symptom and
        wrong about the premise — the reaped child is the host wrapper, not the
        in-container reader — and on 2026-09-07 it let a cancelled rip run 15
        minutes longer than the cancel, alongside two later rips on the same
        drive.

        Both directions are satisfied by making the ACTION conditional instead of
        the arming. It is device-scoped and, since R377, signals only the holder
        whose command line names the cancelled rip's own record, so it finds
        nothing to do when the cancel already worked. No eject, so the disc
        stays in and §J's "can we rip again?" proof still means something — an
        empty tray reads as a failure that is not real.

        Deliberately NOT `drive_control.free_drive`, which escalates to a broad
        host `pkill` and then into the container: those are not device-scoped, so
        on a machine with two drives they could kill a healthy rip on the other
        one. The narrow step is the one that is safe to run unattended.

        **And never a ripper's second signal (the fork's round 30 lap 9 S28).**
        Behind the Distrobox wrapper the cancel's SIGTERM ends the wrapper, so the
        reader this finds has had no signal. A native cyanrip (`composition` falls
        back to one on `PATH`) IS what the cancel signalled, and it can still hold
        the drive at +5 s, mid-read; a second SIGTERM `_exit()`s it with no
        footer. Which world this is gets decided HERE, where the rescue fires, not
        when the cancel armed it: the worker says which process its signal
        reached (`stop_signal_reach`, ``None`` once that process is reaped), and
        `drive_control.second_signal_refusal` refuses that process, for the grace,
        at the moment each holder would be signalled.
        """
        if self._force_stop_done:
            return
        self._force_stop_done = True
        device = self._force_stop_device or self._drive_picker.current_device() or ""
        if not device:
            # No device to scope to. `fuser -k` with no path is a no-op that
            # returns False, so this would be a silent nothing — say so instead.
            log.warning(
                "post-cancel rescue: no device to scope the check to, so whether "
                "the reader is still holding a drive is NOT DETERMINED"
            )
            return
        # SIGTERM, NOT SIGKILL, and this is the half of the fix that is easy to
        # get backwards. `fuser -k` defaults to SIGKILL, which cannot be caught,
        # so cyanrip never reaches the end of its normal path, which is where it
        # writes the log's completion footer and `Log FUN512:` signature after a
        # first SIGTERM (its `atexit` only unlocks the tray: cyanrip@6366c078:
        # src/cyanrip_main.c:291 and :6083). Stopping the drive by destroying the
        # archival record trades §I's failure for a worse one.
        #
        # AND NOT AT ONCE (TASKS R357, the fork's round 45 lap 11 S10 and S12):
        # the cancel's own SIGTERM reaches the in-container reader through the
        # wrapper, and on a damaged disc the read in hand can last 81 s; a SIGTERM
        # here, 5 s after the cancel, was its SECOND, which `.38` dies of before
        # its footer. So the rescue waits for the drive to be let go of first
        # (`cancel_rescue.rescue_after_cancel`, up to RESCUE_READ_WAIT_S) and
        # signals only a reader still holding it after that, saying which.
        # AND ONLY THE CANCELLED RIP'S OWN READER (TASKS R377, the owner's word of
        # 2026-12-16): the holder whose command line names this rip's record.
        self._note_cancelled_rips_record()
        record = self._force_stop_record
        log.info(
            "post-cancel rescue: device-scoped SIGTERM to the cancelled rip's own "
            "reader on %s (its command line names %s), only if it still holds the "
            "drive after %.0fs; any other holder is left alone (no eject, no SIGKILL: "
            "a reader the cancel reached signs its log once the read in hand "
            "returns, and a second signal inside that read would end it first)",
            device,
            record or "no record, so it cannot be told apart",
            cancel_rescue.RESCUE_READ_WAIT_S,
        )
        # The countdown the status promised has run out, and on a damaged disc the
        # ripper can take a minute or two more to finish the read in hand and sign
        # its log (2026-10-04: one read took 54 s). Only while the rip is still
        # ours to report: once it has finished, its own final line stands.
        if self._rip_worker is not None:
            self._rip_progress.set_status(
                "Stopping the ripper… on a slow or damaged disc it finishes the "
                "read in progress first, which can take a minute or two. "
                f"{force_stop_cost(self._ripper_keeps_finished())}"
            )
        # Read where the rescue fires and handed over as a value: the thread must
        # touch no attribute a slot might change. The predicate itself runs on the
        # thread, per holder, at the moment it would signal.
        reached = (
            self._rip_worker.stop_signal_reach()
            if self._rip_worker is not None
            else None
        )
        stop = threading.Event()
        self._rescue_stop = stop
        # Its own list, handed over as a value: the thread appends its answer and
        # touches nothing else of the window's (TASKS R409).
        outcome: list[str] = []
        self._rescue_outcome = outcome
        rescue = cancel_rescue.rescue_after_cancel

        def run() -> None:
            outcome.append(
                rescue(device=device, reached=reached, record_name=record, stop=stop)
            )

        # Not while this app has the drive open itself (`tray_reading`, R428).
        thread = threading.Thread(
            target=once_closed(self._tray_reader.threads(), run), daemon=True
        )
        self._force_stop_thread = thread
        thread.start()

    def _note_cancelled_rips_record(self) -> None:
        """Note the ``--diagnostics`` record the cancelled rip's reader names (R377).

        The latest pass's (each pass names its own), off the argv its worker
        spawned; noted at the cancel, at the finish (the worker is gone before the
        rescue fires) and where it fires. Read with a default: the cancel path
        must never fail over the rescue's bookkeeping. None named keeps the last.
        """
        argv: tuple[str, ...] = tuple(getattr(self._rip_worker, "ripper_argv", ()))
        name = cancel_rescue.record_name_in(argv)
        self._force_stop_record = name or self._force_stop_record

    def post_cancel_rescue_running(self) -> bool:
        """Whether a cancelled rip's rescue has still to answer (TASKS R409).

        True from the cancel (its countdown is armed) until its thread has said
        what it found: a bundle packed before then cannot say whether anything
        still held the drive.
        """
        if self._force_stop_timer.isActive():
            return True
        thread = self._force_stop_thread
        return thread is not None and thread.is_alive()

    def _stop_post_cancel_rescue(self) -> None:
        """Tell a post-cancel rescue still waiting to stop: a new rip starts (R377).

        The owner's decision of 2026-12-16. Sets the event and never waits for the
        thread (the GUI thread): the rescue sees it within a second, or before it
        signals, and logs that it stopped.
        """
        stop, self._rescue_stop = self._rescue_stop, None
        if stop is not None and not stop.is_set():
            stop.set()
            log.info(
                "a new rip is starting: the post-cancel rescue of the cancelled rip "
                "is told to stop, and signals nothing from here"
            )

    def _on_force_stop_button(self) -> None:
        """User pressed Force stop — escalate immediately.

        Force-stop is enabled during a rip AND during a disc scan. With a rip
        in flight it's the rip escalation (kill + eject). With only a scan in
        flight (no rip), it's a stuck TOC read holding the drive — free it
        WITHOUT ejecting, so the disc stays in for a Rescan.
        """
        self._force_stop_timer.stop()
        rip_in_flight = self._rip_thread is not None
        scan_in_flight = (
            self._disc_info_thread is not None and self._disc_info_thread.isRunning()
        )
        if scan_in_flight and not rip_in_flight:
            self._scan_force_stopped = True
            self._free_drive_for_scan("manual")
        else:
            self._do_force_stop("manual")

    def _do_force_stop(self, trigger: str) -> None:
        """Eject + kill the in-container reader so the drive stops spinning.

        Runs on a daemon thread because `eject` and `distrobox enter` can each
        block for their timeout — we must not freeze the GUI. We don't touch
        widgets from the thread; the status is set here on the GUI thread
        first. See drive_control for the (user-approved) Rule #3 exception.
        """
        self._force_stop_done = True
        self._rip_force_stopped = True
        # Force stop is the user deliberately stopping the rip, so record it as a
        # CANCELLATION. Without this, only `_on_rip_cancel` set the flag, so
        # pressing Force stop on its own (the button is enabled for the whole rip)
        # produced status "Rip failed.", an `outcome.status = "failed"` in the JSON
        # report, an `*** INCOMPLETE RIP (failed) ***` banner in the durable log,
        # AND a failure notification — permanently recording a user's own choice as
        # a malfunction. Found by a rip-path audit, 2026-07-29; the honesty rule
        # this breaks is the same one the rest of the reporting code is built on.
        self._rip_cancelled = True
        if self._rip_cancel_cause is None:
            self._rip_cancel_cause = cancel_cause.USER  # a hand-pressed Force stop
        # The armed device wins whenever we have one — for the auto trigger it is
        # the whole point (see `_force_stop_device`), and for a manual press during
        # a rip it is still the right target: "Force stop" means stop the thing
        # that is running, not whatever the picker is now pointing at.
        device = self._force_stop_device or self._drive_picker.current_device() or ""
        log.info(
            "force-stopping drive (%s trigger), device=%s armed=%s",
            trigger,
            device or "(default)",
            self._force_stop_device or "(none)",
        )
        self._rip_progress.set_status(
            "Force-stopping the drive (eject + stopping the reader)…"
        )
        stop_drive = partial(drive_control.force_stop_drive, device=device)
        # Not while this app has the drive open itself (`tray_reading`, R428).
        thread = threading.Thread(
            target=once_closed(self._tray_reader.threads(), stop_drive), daemon=True
        )
        self._force_stop_thread = thread
        thread.start()

    def _free_drive_for_scan(self, trigger: str) -> None:
        """Free a drive wedged by a stuck disc scan: kill the reader, no eject.

        Runs on a daemon thread because the kill + `distrobox enter` fallback
        can each block for their timeout — we never touch widgets from the
        thread. Unlike `_do_force_stop` it does NOT eject: the disc stays in so
        the user can Rescan. Used by the Force-stop button during a scan and
        automatically on a scan timeout (the in-container reader can keep
        holding the drive after the host-side subprocess gives up). See
        drive_control.free_drive for the user-approved Rule #3 exception.
        """
        device = self._drive_picker.current_device() or ""
        # NOT WHILE SET UP DRIVE'S CHECK READS THIS DRIVE (TASKS R245). The check
        # is a reader we started on purpose, and behind the Distrobox wrapper its
        # cd-paranoia is not in any process group of ours, so the kill below
        # could not tell it from a wedged scan. The insert path already waits
        # for the check (`_disc_read_waits_for_setup_check`); this is the belt
        # for any path that reaches a free while it runs.
        dialog = getattr(self, "_drive_setup_dialog", None)
        if dialog is not None and device and dialog.check_holds_drive() == device:
            log.info(
                "not freeing %s after the scan (%s trigger): drive setup's check "
                "is reading it",
                device,
                trigger,
            )
            return
        log.info(
            "freeing drive after scan (%s trigger), device=%s",
            trigger,
            device or "(default)",
        )
        # A cache check's own process group is spared and named, never killed
        # (`drive_control.kill_holders_by_name`).
        free = partial(
            drive_control.free_drive, device=device, spare_groups=active_probe_groups()
        )
        # Not while this app has the drive open itself (`tray_reading`, R428).
        thread = threading.Thread(
            target=once_closed(self._tray_reader.threads(), free), daemon=True
        )
        self._force_stop_thread = thread
        thread.start()

    def _stop_rip_on_shutdown(self) -> None:
        """Stop an in-flight rip when the window is closing, without holding it.

        This is the belt for a real-user bug (2026-07-01): closing the app while
        a rip ran left the drive spinning and the *next* track kept ripping until
        the disc was ejected by hand. ``closeEvent`` did call
        ``self._rip_worker.cancel()``, but that only kills the HOST-side wrapper's
        process group — on rootless podman/Distrobox the in-container reader
        (cyanrip) is a separate process tree that podman does **not** forward the
        signal into, so it keeps holding the drive (same fact the Force-stop path
        was built around — see ``drive_control``).

        The normal in-app Cancel copes by arming ``_force_stop_timer`` and
        escalating to ``force_stop_drive`` after a countdown. On window close that
        safety net is gone: the app tears down before any QTimer fires. A plain
        daemon thread is not enough either, because the interpreter exits and
        kills it mid-``pkill``, and the reader is never stopped.

        **So the stop is exit work** (`exit_work`), since 2026-09-30. It runs on a
        helper thread that ``app.main`` joins, bounded, after ``app.exec()``
        returns and before the process exits. Until then it ran here,
        synchronously, as this file's one sanctioned block of the GUI thread. That
        was fine while the grace was short, and wrong once the fork found a single
        read of 11 s on the rig's drive (their round 30 lap 5 S17); the filed
        logs now hold one of 54 s, and a grace long enough to outlast that would
        freeze the window for minutes at the moment the user asked it to go. Now
        the window closes at once, and the process lingers, windowless, while the
        reader writes its log.

        Best-effort and gated on a rip actually being in flight (``_rip_thread``
        set) so a normal close never touches the drive. Does NOT eject — closing
        the app shouldn't pop the tray; it just has to stop the reader.
        """
        # A rip in flight is the obvious case, but not the only one. On Cancel the
        # host wrapper dies immediately (podman does not forward the signal into
        # the container), so the pipe EOFs, `_on_rip_finished` clears
        # `_rip_thread`, and the *only* thing left that would kill the in-container
        # reader is the 5-second `_force_stop_timer` rescue. Quit inside that
        # window and the old guard returned here, leaving the reader ripping with
        # no in-app recovery — and the drive's physical eject button is ignored
        # while a read holds the device, so no hardware recovery either. That is
        # the 2026-07-01 real-user bug reachable through a different door (found by
        # a rip-path audit, 2026-07-29). So: also stop when a force-stop is still
        # pending. `closeEvent` disarms that timer, which is why it must disarm it
        # AFTER calling us, not before.
        force_stop_pending = self._force_stop_timer.isActive()
        if self._rip_thread is None and not force_stop_pending:
            return
        log.info(
            "window closing with the drive possibly still reading "
            "(rip in flight: %s, force-stop pending: %s) — stopping the "
            "in-container reader",
            self._rip_thread is not None,
            force_stop_pending,
        )
        if self._rip_worker is not None:
            # Host-side: set the cancel flag + killpg the wrapper group.
            self._rip_worker.cancel()
        # The armed device, for the same reason the rescue timer captures it: the
        # picker is a live UI control and by the time we are closing it may point
        # at a drive that was never involved in this rip.
        device = self._force_stop_device or self._drive_picker.current_device() or ""
        # Read HERE, on the GUI thread, and handed over as values: the helper
        # below must touch no widget and no attribute a slot might change.
        already_signalled = self._force_stop_done
        worker = self._rip_worker
        # Which process the `cancel()` above (or the user's earlier Cancel) reached.
        # A native cyanrip is that process, and the graceful stop must only wait
        # for it; the reader behind the Distrobox wrapper is not, and is signalled.
        reached = worker.stop_signal_reach() if worker is not None else None

        def stop_the_reader() -> None:
            # SIGTERM the reader, give it a grace to write its log's footer, and
            # SIGKILL only if it still holds the drive (2026-09-30, the fork's round
            # 30 S25: this used to SIGKILL 191 ms after the wrapper's SIGTERM, and a
            # round-29 rip was left with no footer and no `Log FUN512:`). No eject.
            # A reader the post-cancel rescue already signalled is not signalled
            # again, nor is a native cyanrip our cancel reached: cyanrip's second
            # SIGTERM force-exits without the footer.
            #
            # BOUNDED: one budget covers the grace and the escalation, and a spent
            # budget skips the remaining steps and says so in the log.
            try:
                drive_control.stop_reader_gracefully(
                    device=device,
                    already_signalled=already_signalled,
                    reached=reached,
                    runner=drive_control.budgeted_runner(_SHUTDOWN_DRIVE_FREE_BUDGET_S),
                )
            finally:
                if worker is not None:
                    # Release the worker from its bounded wait for the log's footer
                    # only now, AFTER the grace, so its own check of the log can
                    # see a footer written inside it. Past this point the footer is
                    # not coming, and the verdict degrades to `not_determined`, the
                    # honest one. Setting an Event: safe from this thread.
                    worker.abandon_log_wait()

        # Exit work, joined by `app.main` before the process exits (see the
        # docstring). `abandon_log_wait()` is called inside it, above.
        exit_work.start(
            stop_the_reader, name="stop-reader", budget_s=_SHUTDOWN_DRIVE_FREE_BUDGET_S
        )

    def exit_audit_device(self) -> str:
        """The drive the exit check asks about (``exit_audit.audit``).

        The one a rip last armed for a force-stop, else the picker's. Read by
        ``app.main`` on the GUI thread after the event loop has returned.
        """
        return self._force_stop_device or self._drive_picker.current_device() or ""

    def _on_eject_requested(self, device: str) -> None:
        """User clicked Eject — eject the selected disc."""
        self._eject_async(device, status="Ejecting the disc…")

    def _eject_async(self, device: str, status: str) -> None:
        """Eject `device` off a daemon thread, and say so when it does not work.

        `eject` can block for its subprocess timeout, so — like the force-stop — we
        never call it on the GUI thread. Still best-effort: a stuck tray does not
        deserve a modal dialog. But it does deserve to be *said*.

        **The bool used to be discarded.** `eject_drive`'s return value went
        nowhere, and its message was already destroyed at the source by a
        `stderr=DEVNULL`, so a tray that never opened left the status line reading
        "Ejecting the disc…" forever — an on-screen statement that was simply
        untrue, with nothing above INFO in the log to contradict it. The worker now
        reports back through a queued signal (never touching a widget off the GUI
        thread) and the status line is corrected. `drive_control.eject_drive` records
        the full diagnostic — argv, exit code, `eject`'s own words — either way.
        """
        log.info("ejecting device=%s", device or "(default)")
        self._rip_progress.set_status(status)

        def _eject_and_report() -> None:
            ok = False
            try:
                ok = drive_control.eject_drive(device=device)
            except Exception:  # noqa: BLE001 — a daemon thread must never crash
                log.exception("eject failed unexpectedly on %s", device or "(default)")
            # A QUEUED emit: this runs on a daemon thread and must not touch a
            # widget. `eject_finished` is connected to a GUI-thread slot.
            self.eject_finished.emit(bool(ok), device)

        thread = threading.Thread(target=_eject_and_report, daemon=True)
        self._eject_thread = thread
        thread.start()

    def _on_eject_finished(self, ok: bool, device: str) -> None:
        """Correct the status line once the eject actually finished (GUI thread).

        Only speaks on failure: a successful eject is self-evident — the tray is
        open — and overwriting a "Rip complete" headline with "ejected" would bury
        the result the user cares about.
        """
        if ok:
            return
        where = device or "the drive"
        message = (
            f"Could not eject {where} — it may still be in use. "
            f"The rip itself is unaffected; see the log for what eject reported "
            f"({LOG_PATH})."
        )
        log.warning("%s", message)
        self._rip_progress.set_status(message)
        self._rip_progress.append_log_line(message)

    def _notify_rip_complete(self, success: bool, detail: str) -> None:
        """Show a desktop notification that the rip finished (best-effort).

        Gated by the ``notify_on_completion`` setting. A user-cancelled rip is
        NOT announced (you just clicked Cancel). Uses a lazily-created
        ``QSystemTrayIcon`` message — pure PySide6, no external tool (so no
        dependency check, Critical rule #6) and no work on any slow path. Guarded
        so a missing tray / notification daemon degrades to a silent no-op and a
        courtesy notification can never crash the finish handler.
        """
        # Every branch below logs its outcome at INFO, and that is deliberate.
        # A toast is gone in eight seconds and nobody can prove afterwards
        # whether it appeared: the maintainer's first test of the v0.5.13 fix was
        # inconclusive purely because they were away from the screen when the rip
        # finished, and the log had nothing to say either way. A courtesy feature
        # still has to be *diagnosable* — "did it fire?" must be answerable from
        # log.txt alone, exactly like every other outcome we record.
        if not self._config.notify_on_completion:
            log.info("completion notification skipped: turned off in Settings")
            return
        if self._rip_cancelled:
            log.info("completion notification skipped: the rip was cancelled")
            return
        try:
            from PySide6.QtWidgets import QSystemTrayIcon

            from platterpus.notify import build_completion_message

            title, body = build_completion_message(success, self._rip_cancelled, detail)
            icon = self._ensure_tray_icon()
            if icon is None:
                log.info(
                    "completion notification skipped: this desktop reports no "
                    "usable system tray, so there is nowhere to post it"
                )
                return
            icon.showMessage(title, body, QSystemTrayIcon.MessageIcon.Information, 8000)
            log.info("completion notification posted: %s — %s", title, body)
        except Exception:  # noqa: BLE001 — a courtesy notification is never load-bearing
            # Kept at exception level (not debug): the v0.5.12 regression that
            # killed notifications outright hid in a swallowed AttributeError,
            # and a swallow nobody can see is how that shipped.
            log.exception("completion notification failed (best-effort)")

    def _ensure_tray_icon(self) -> QSystemTrayIcon | None:
        """Return the shared QSystemTrayIcon used for notifications, or None.

        Created lazily on first use (so users who turn notifications off never
        get a tray presence) and kept for the app's lifetime — ``showMessage``
        needs a visible tray icon. Returns None when the desktop has no usable
        system tray, so the caller simply skips the notification.
        """
        from PySide6.QtWidgets import QSystemTrayIcon

        # Declared on the shared seam (`main_window_shared`), so read it as an
        # attribute — a `getattr` here returned `Any` and silently defeated the
        # return-type check on this very method.
        existing = self._tray_icon
        if existing is not None:
            return existing
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return None
        icon = QSystemTrayIcon(self.windowIcon(), self)
        icon.setToolTip("Platterpus")
        icon.show()
        self._tray_icon = icon
        return icon

    def _on_set_cover_art_from_file(self) -> None:
        """Pick a local image to use as the front cover for the disc on screen.

        Stored on ``self._manual_cover_path`` and used by the next rip's cover-art
        step instead of the archive fetch (cleared when the disc changes). The
        file is validated to be a real JPEG/PNG/GIF at pick time so a wrong file
        is caught here, not silently at rip end.
        """
        from PySide6.QtWidgets import QFileDialog

        from platterpus.adapters.cover_art import image_extension

        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "Choose cover art image",
            "",
            "Images (*.jpg *.jpeg *.png *.gif);;All files (*)",
        )
        if not path_str:
            return  # cancelled
        try:
            head = Path(path_str).read_bytes()[:16]
        except OSError as exc:
            message_boxes.warning(self, "Cover art", f"Couldn't read that file:\n{exc}")
            return
        if not image_extension(head):
            message_boxes.warning(
                self, "Cover art", "That file isn't a JPEG, PNG, or GIF image."
            )
            return
        self._manual_cover_path = path_str
        self._refresh_cover_preview()  # the panel's thumbnail shows it (R350)
        self._rip_progress.set_status(
            f"Cover art set from “{Path(path_str).name}” — it will be used on the "
            "next rip of this disc."
        )

    def _on_rip_error(self, message: str) -> None:
        log.warning("rip error: %s", message)
        # Remember the last hard error so a no-log failure's minimal report can
        # carry it as the outcome's failure hint (see _write_minimal_failure_report).
        self._last_rip_error = message
        # A failure is shown at the error level, with its ✖ and the
        # dependency's own sentence first, on the verdict banner beside an
        # Open log button (UX review E1); the status line carries the mark too.
        # `_on_rip_finished` words it again with the worker's hint, if any.
        self._rip_progress.set_status(f"✖ Error: {message}")
        self._rip_progress.show_failure(
            failure_banner_text(message, "", LOG_PATH), LOG_PATH
        )

    def _on_rip_finished(self, success: bool, log_path: str) -> None:
        """The rip subprocess exited."""
        log.info("rip finished: success=%s log=%s", success, log_path)
        # Nothing is left to time: the bar's time-left line goes (TASKS R263).
        self._rip_progress.set_time_left(None)
        # Nothing is being read any more, whatever the outcome: a track still
        # shown as "⟳ Ripping" (a cancel, a failure) is shown as stopped (R113).
        self._track_table.end_track_status()

        # **DISARM THE FORCE-STOP RESCUE — the reader is already gone.**
        #
        # `_on_rip_cancel` arms `_force_stop_timer` for 5s "in case it doesn't stop
        # on its own". When it DOES stop on its own — the normal case, often in
        # under two seconds — nothing here disarmed it, so `_auto_force_stop` fired
        # anyway and ran `_do_force_stop("auto")`, whose job is *"Eject + kill the
        # in-container reader"*. The disc came out of a drive nobody asked to open,
        # seconds after a cancel that had already worked.
        #
        # The timer was stopped in exactly two places — the *start* of the next rip
        # (which is far too late) and inside the rescue itself — so every completed
        # cancel ejected. Found 2026-08-18 while auditing the rig script, and it is
        # the reason that script could not prove what it exists to prove: the only
        # honest test of "did cancelling release the drive?" is ripping again
        # afterwards, and an unconditional eject-and-kill makes that unanswerable in
        # BOTH directions — an empty tray reads as a failure that is not real, and a
        # reader freed by the rescue reads as a success that the cancel did not earn.
        #
        # `_force_stop_done` is set too, not just the timer stopped: the manual
        # Force-stop button is enabled for the whole rip, and pressing it after the
        # rip has already finished would otherwise still eject.
        #
        # **BUT ONLY WHEN THE RIP WAS NOT CANCELLED, AND THAT EXCEPTION COST A
        # HARDWARE RUN.** This docstring says "the rip subprocess exited" and the
        # heading above concluded "the reader is already gone". Across the
        # Distrobox seam that inference is false: what we signal and reap is the
        # host-exported wrapper in `~/.local/bin/`, while the reader runs inside
        # the `ripping` container under a different process tree.
        # `drive_control.free_drive` has said why for a long time — *"podman
        # doesn't forward the kill signal into the container"* — but it said it
        # about a stuck disc SCAN, and the same fact was never applied here.
        #
        # Measured on the rig, 2026-09-07: cancel at 00:04:52 sent one SIGTERM,
        # the wrapper exited 498 ms later, this method ran and disarmed the
        # rescue — and the reader kept going until 00:20:25, FIFTEEN AND A HALF
        # MINUTES, ripping all three requested tracks and writing a complete,
        # FUN512-signed log. The run had already started the next rip at 00:05:39,
        # so two cyanrips read /dev/sr0 concurrently for eleven minutes. The
        # rip's own report says `status: cancelled, tracks: []` while its log says
        # `Rip completed: yes (3 of 14 tracks)` — two artifacts of one rip
        # disagreeing, which is the archival failure this project exists to avoid.
        #
        # So a cancelled rip keeps its rescue armed. The rescue itself is what
        # changed to make that safe — see `_auto_force_stop`: it is now
        # device-scoped and never ejects, so it cannot reintroduce the 2026-08-18
        # bug this disarm was added to fix.
        if not self._rip_cancelled:
            self._force_stop_timer.stop()
            self._force_stop_done = True
        else:
            # The worker is cleared below, before the rescue fires (R377).
            self._note_cancelled_rips_record()
            log.info(
                "rip reported finished after a cancel — LEAVING the force-stop "
                "rescue armed, because the reaped process is the host wrapper "
                "and the in-container reader may still hold the drive"
            )

        # Autonomous heal (an inert pre-cyanrip seam): a ripper that does its own
        # online lookup can abort when it can't fetch metadata. cyanrip runs -N
        # and never does, so this never fires today, but the GUI already has the
        # metadata (its own host-side MusicBrainz lookup), so re-rip as unknown —
        # which needs no network — and tag locally afterward. Once per Start.
        needs_retry = bool(self._rip_worker and self._rip_worker.needs_unknown_retry)
        params = self._active_rip_params
        if (
            not success
            and not self._rip_cancelled
            and needs_retry
            and params is not None
            and not params.unknown
            and not self._auto_retry_done
        ):
            self._auto_retry_done = True
            log.info("rip lacked online metadata — auto-retrying as unknown-album")
            self._rip_progress.set_status(
                "The ripper couldn't reach MusicBrainz — re-ripping without "
                "online metadata and tagging from what's on screen…"
            )
            unknown_params = self._as_unknown_params(params)
            # Defer so the just-finished thread fully unwinds before we start
            # a new worker/thread.
            QTimer.singleShot(0, lambda: self._start_rip_worker(unknown_params))
            return

        try:
            self._finish_rip(success, log_path)
        except Exception:  # noqa: BLE001 — a finish-handler slot must never crash
            log.exception("finish handler failed; rip state cleared in finally")
        finally:
            # BUG-5: ALWAYS release the rip lock + clear the rip-state references,
            # even if _finish_rip raised partway. These used to be linear at the
            # end of the handler, so an exception anywhere above left _rip_thread
            # set — and shutdown then treats a finished rip as still live (the
            # drive is left spinning, the UI stays disabled until an app restart).
            self._rip_controls.set_rip_active(False)
            self._set_rip_lock(False)  # rip over — re-enable the locked-down UI
            self._repaint_timer.stop()  # rip over — stop the Wayland repaint belt
            self._rip_liveness_timer.stop()  # rip over — disarm the stall watchdog
            self._rip_progress.set_stall_notice(None)  # clear any stall banner
            self._last_rip_signal_at = 0.0
            # ONE call site, and it is inside the `finally`, so it runs for every
            # way a rip can end — verified, partial, cancelled, failed, and the
            # path where `_finish_rip` itself raised. That placement is the whole
            # design: the outcomes somebody actually needs to send are the ones a
            # "write it when we finish nicely" hook would skip.
            #
            # BEFORE the three clears below, not after: arming reads
            # `_active_rip_params.only_tracks` to learn how many tracks the user
            # actually asked for, and v0.6.17 read the disc's track count instead
            # — which labelled a deliberate one-track rip "partial" in the same
            # manifest whose UI said "all 1 tracks ripped cleanly" (rig,
            # 2026-08-19). Arming only snapshots values; the build happens later.
            self._arm_evidence_bundle(success, log_path)
            self._drop_cover_ahead()  # still here: no after-rip work took it
            self._rip_worker = None
            self._rip_thread = None
            self._active_rip_params = None
            # Hook for tests to know that finish-time post-processing is done.
            self.rip_post_processing_done.emit()

    def _release_detail_for(self, release_id: str) -> ReleaseDetail | None:
        """The stored MusicBrainz detail, only if it is THIS rip's release.

        The detail outlives the disc it came from, so every reader must check it
        belongs to the rip in hand. One predicate, used by the rip-start snapshot
        and the report alike: the report once skipped the check and recorded a
        previous disc's medium provenance for an unknown-album rip.
        """
        detail = self._current_release_detail
        if detail is None or not release_id or detail.summary.mbid != release_id:
            return None
        return detail

    def _finish_rip(self, success: bool, log_path: str) -> None:
        """Body of the finish handler, after the auto-heal decision.

        Snapshots the worker's results, renders + reports the log, and spawns the
        off-thread post-rip work. ``_on_rip_finished`` wraps this in try/finally
        so the rip lock and rip-state references are ALWAYS cleared even if
        something here raises (BUG-5) — otherwise a finished rip looks live to
        shutdown and the drive is left spinning.
        """
        params = self._active_rip_params
        # Measure the actual wall-clock elapsed and record it against cyanrip's
        # own estimate. This is the ONLY place the real run time exists — cyanrip
        # logs the disc's audio length and a finish timestamp but never how long
        # the rip took. Captured here (worker still alive) before it's cleared.
        self._last_rip_timing = self._build_rip_timing()
        # Capture the read-speed ladder's per-pass history now, while the worker
        # is still alive (it's cleared below), so the report can record which
        # speed / -Z the disc needed — or that it never read clean at the floor.
        self._last_speed_attempts = getattr(self._rip_worker, "speed_attempts", [])
        # Tracks still unstable after the per-track auto-fix (couldn't be rescued)
        # — flagged in the report + results pane.
        self._last_unstable_tracks = getattr(self._rip_worker, "unstable_tracks", [])
        # The per-track auto-fix history (which unstable tracks were re-ripped and
        # whether the re-read converged / replaced the original).
        self._last_retried_tracks = getattr(self._rip_worker, "retried_tracks", [])
        # The parsed record of each re-rip that was swapped into the album — the
        # SHIPPED file's own read. Captured here (worker still alive) because the
        # whole-disc log only knows the first pass.
        self._last_swapped_tracks = getattr(
            self._rip_worker, "swapped_track_records", {}
        )
        # How many reads agreed in each re-read, swapped in or not: the count that
        # belongs beside the re-read's verdict in the EAC-layout log.
        self._last_reread_agreements = getattr(
            self._rip_worker, "reread_agreements", {}
        )
        # The "for posterity" ETA trace (PC clock + cyanrip's ETA + our ETA),
        # captured while the worker is alive; folded into the report below.
        self._last_eta_trace = getattr(self._rip_worker, "eta_trace", [])
        # v7 report (0.4.10): snapshot the PROCESS outcome + disc provenance +
        # the effective read offset NOW, while the worker and `params` are still
        # alive — both are cleared at the end of this handler, and the report is
        # re-written (debounced) afterwards, so these must be captured here and
        # read from self._last_* by _write_rip_report (never off the worker/params).
        from platterpus import rip_report as _rip_report

        # THE CANCEL IS CHECKED FIRST, and the order is the whole point.
        #
        # `success` and `_rip_cancelled` are NOT mutually exclusive, which the old
        # `if success: ... elif self._rip_cancelled:` assumed. Measured on real
        # hardware (2026-08-05): the whole-disc pass completed all 14 tracks — so
        # `success` was True — and the user then cancelled the *securing* pass that
        # runs afterwards. Both were true, `success` won, and the report said
        #
        #     outcome.status = "success"        (the user had cancelled it)
        #     ripper_exit_code = 1              (the SECURING pass, killed; schema
        #                                        v31 keeps it apart from the album's)
        #     failure_hint = None
        #
        # — three statements that contradict each other inside one block, and the
        # word "cancel" appeared NOWHERE in the report outside the embedded debug
        # log, even though the app log records it at INFO. Captured and not
        # surfaced, which CLAUDE.md counts as the same bug from the user's side.
        # The maintainer's report was simply: *"I cancelled it early. It should be
        # easy to tell that."* It was not.
        #
        # A run the user stopped is a CANCELLED run even if every track happened to
        # land first. That does not hide the good news: `completeness` separately
        # records 14 of 14 tracks present, so a consumer sees both facts —
        # "cancelled" describes the RUN, "complete" describes the OUTPUT.
        if self._rip_cancelled:
            _status = "cancelled"
        elif success:
            _status = "success"
        else:
            _status = "failed"
        self._last_outcome = _rip_report.build_outcome(
            status=_status,
            # ONLY on a non-success outcome. The worker's hint is scraped from the
            # ripper's output, and on a *successful* rip that output can legitimately
            # contain a diagnostic about one track — a dynamic secure-rerip that did
            # not converge prints `Done; (no matches found, but hit repeat limit of
            # N)` (or the fork's proposed `Done; (repeat limit of N reads reached;
            # …)`). Storing that under `failure_hint` on a rip whose status is
            # "success" and whose exit code is 0 tells every consumer, and
            # `--audit-rips`, that this is why the rip failed. It did not fail. The
            # fact still reaches the user, through the read-stability line in the
            # EAC-style log and the warn banner, which is where it belongs
            # (real-hardware finding, 2026-08-03).
            failure_hint=(
                (
                    (self._rip_worker.failure_hint if self._rip_worker else "")
                    or getattr(self, "_last_rip_error", None)
                    or None
                )
                if _status != "success"
                else None
            ),
            # `_auto_retry_done` is set True when the "re-rip as unknown" self-heal
            # fired earlier this Start; the healed rip's report should say so.
            auto_unknown_retry_fired=self._auto_retry_done,
            auto_unknown_retry_reason=(
                "ripper could not reach MusicBrainz" if self._auto_retry_done else None
            ),
            # How the ripper actually ended, and what we told it to do. Read off
            # the worker here — this runs at finish, while `_rip_worker` is still
            # alive; the outcome dict is then snapshotted and survives the
            # worker being cleared. `getattr` so an older/stand-in worker without
            # these properties degrades to "not recorded" rather than raising in
            # the finish handler.
            ripper_exit_code=getattr(self._rip_worker, "ripper_exit_code", None)
            if self._rip_worker
            else None,
            # The build the album pass ran, so the report reads its exit code by
            # that build's classes (v40, `ripper_exit_class`).
            # `build_outcome` refuses a non-string (a stand-in worker's) as no tag.
            ripper_build_tag=getattr(self._rip_worker, "ripper_build_tag", None),
            ripper_argv=getattr(self._rip_worker, "ripper_argv", ())
            if self._rip_worker
            else (),
            ripper_argv_first_pass=getattr(
                self._rip_worker, "ripper_argv_first_pass", ()
            )
            if self._rip_worker
            else (),
            # The securing pass's own exit, apart from the album pass's above (v31).
            securing_pass_started=bool(
                getattr(self._rip_worker, "securing_pass_started", False)
            ),
            securing_pass_exit_code=getattr(
                self._rip_worker, "securing_pass_exit_code", None
            ),
            # cyanrip's own record of how the album pass ended (v32, W6).
            ripper_record=getattr(self._rip_worker, "ripper_ending", None),
            # What became of the securing pass's own record (v34, TASKS R9).
            securing_pass_record=getattr(
                self._rip_worker, "securing_pass_record", None
            ),
            # Who cancelled it, as the caller of the Cancel said (v42, R62).
            cancelled_by=self._rip_cancel_cause,
            securing_pass_paranoia_counts=getattr(
                self._rip_worker, "securing_pass_paranoia_counts", None
            ),
        )
        _meta = params.metadata if params is not None else None
        # The release summary this rip's tags came from, for the medium
        # provenance below. None on an unknown-album rip, which has no
        # MusicBrainz release and so no medium to have resolved — and None when
        # the stored detail is a PREVIOUS disc's. It used to be read with no
        # check, so an unknown-album rip made after a MusicBrainz one recorded
        # that earlier disc's medium basis as its own (found 2026-09-25).
        _detail = self._release_detail_for(params.release_id) if params else None
        _summary = _detail.summary if _detail is not None else None
        self._last_disc = {
            "unknown": bool(params.unknown) if params is not None else None,
            # v49 (R206): the unknown rip's tags came from the disc's CD-TEXT.
            "tags_from_cd_text": getattr(
                self._post_rip_record(), "tags_from_cd_text", None
            ),
            # v50 (R207): how the release was found, read at Start.
            "release_found_by": getattr(
                self._post_rip_record(), "release_found_by", None
            ),
            "musicbrainz_release_id": (self._current_release_id or None),
            # The disc ID the tags were looked up for (v34); the report compares
            # it with the log's own (`disc.identity_check`).
            "lookup_disc_id": (params.lookup_disc_id or None) if params else None,
            # Release identifiers written as tags this rip (Picard-style), echoed
            # into the report so the one-file record carries the disc's canonical
            # IDs. None when MB had none / an unknown-album rip.
            "catalog_number": (getattr(_meta, "catalog_number", "") or None),
            "barcode": (getattr(_meta, "barcode", "") or None),
            "label": (getattr(_meta, "label", "") or None),
            # WHICH disc of a multi-disc release these tags came from, and how
            # we decided. A rip we could not resolve is still a rip, but the
            # report must say the titles may belong to another disc rather
            # than presenting them as settled (medium_select.py).
            "medium_basis": (getattr(_summary, "medium_basis", "") or None),
            "medium_detail": (getattr(_summary, "medium_detail", "") or None),
            "medium_undetermined": bool(
                getattr(_summary, "medium_undetermined", False)
            ),
            # What the argv chokepoint replaced in the tag-only fields (D14),
            # recomputed from the metadata that was sent, with the same function.
            "tag_control_characters_replaced": (
                tag_hygiene.fixes_block(
                    tag_hygiene.clean_tag_only_fields(_meta, params.release_id).fixes
                )
                if params is not None
                else []
            ),
            # Filled in when the EAC-layout log is written, at the end of the rip
            # (D16): lines a metadata value had shaped like a log signature.
            "eac_log_signature_lines_defused": [],
            # Each track's ISRC as the files carry it beside the disc's own, from
            # cyanrip's -j record (v35, TASKS R20). Read off the worker while it
            # still exists, like the record's ending above.
            "isrc_provenance": isrc_report_block(
                getattr(self._rip_worker, "isrc_reading", None),
                # What we sent with -t, so the disc's code is compared with
                # MusicBrainz's even when --prefer-disc-isrc put the disc's in
                # the files (round 35). None with no metadata: not known.
                passed=(
                    {t.number: t.isrc for t in _meta.tracks if t.isrc}
                    if _meta is not None
                    else None
                ),
                argv=tuple(
                    getattr(self._rip_worker, "ripper_argv_first_pass", ())
                    or getattr(self._rip_worker, "ripper_argv", ())
                    or ()
                ),
            ),
            # Where paranoia reported read errors and skips, per track, from the
            # same reading of the same record (v39, TASKS R44), and from the
            # securing pass's own record when one was kept (v53, R44).
            "error_positions": error_positions_block(
                getattr(self._rip_worker, "isrc_reading", None),
                getattr(self._rip_worker, "retried_tracks", None),  # R131
                securing=getattr(self._rip_worker, "securing_pass_reading", None),
            ),
            # What the drive declares, asked in full, from the same reading
            # (v44, the record's `/13` `drive_declared`).
            "drive_declared": drive_declared_block(
                getattr(self._rip_worker, "isrc_reading", None)
            ),
            # The system and libraries that read it (v58, the record's `/18`).
            "ripper_system": ripper_system_block(
                getattr(self._rip_worker, "isrc_reading", None)
            ),
        }
        # The read offset ACTUALLY handed to cyanrip (`-s`) for this rip — so the
        # report's settings.read_offset.effective is the truth, not just config.
        self._last_read_offset_effective = (
            params.read_offset_override if params is not None else None
        )
        # Why the dynamic secure re-rip did/didn't run (mode/engaged/skip reason).
        # getattr so this is None until the worker grows the property (wired next).
        self._last_secure_rerip = getattr(self._rip_worker, "secure_rerip_report", None)
        # SNAPSHOT THE RIPPER'S OUTPUT WHILE THE WORKER STILL EXISTS.
        #
        # The report is written MORE THAN ONCE — the first write happens here, then
        # every post-rip step (FLAC verify, transcode, CTDB, the self-check) triggers
        # a debounced re-write. `_on_rip_finished`'s `finally` sets `_rip_worker =
        # None` in between, and the writer read `getattr(self._rip_worker,
        # "captured_stdout", "")`. So the first write carried the ripper's output and
        # every later one REPLACED it with nothing — and since FLAC verify is on by
        # default and the self-check always runs, the file left on disk always had an
        # empty `ripper_stdout`.
        #
        # Found by reading a real rig artifact (2026-08-04): a clean 14/14 rip whose
        # `artifacts.ripper_stdout` was `{"path": null, "exists": false}` while its
        # `source` string still promised "complete even when the ripper was killed".
        # Accurate about the mechanism, false about the file — and it is the
        # kill-proof recovery source, the one artifact the cyanrip project cannot
        # produce for itself, and the thing round 7 lap 10 tells them we capture.
        #
        # A `_last_*` snapshot, like every other fact the report needs after the
        # worker is gone.
        self._last_ripper_stdout = (
            getattr(self._rip_worker, "captured_stdout", "") or ""
        )
        # The ripper's verdict on its own log (schema v18). Snapshotted for exactly
        # the same reason as the stdout above — the worker is cleared before the
        # debounced report re-writes, and a guard that emitted nothing rather than
        # keeping the value is what left `ripper_stdout` empty on every completed
        # rip. Same trap, so the same answer: keep the value.
        self._last_ripper_log_verification = getattr(
            self._rip_worker, "ripper_log_verification", None
        )
        # cyanrip's own records, whole (v49, TASKS R160), kept for the same reason.
        self._last_ripper_diagnostics = getattr(
            self._rip_worker, "ripper_diagnostics", None
        )

        # (The rip lock + repaint belt are released in _on_rip_finished's finally,
        # so they're reset even if anything below raises — BUG-5.)
        # Default status; replaced with a fidelity summary below if the
        # rip succeeded and we can parse its log. Distinguish a user
        # cancellation from a genuine failure (both report success=False).
        if success and self._rip_cancelled:
            # Cancelled after the album pass finished (the securing pass was
            # stopped). The fidelity line below says the same at length once the
            # log is read; until then, and if it cannot be read, the run is still
            # called cancelled, never "Finished".
            status = "Rip cancelled after the read finished."
        elif success:
            # "Finished", with no mark: the verdict is not known yet, and the
            # fidelity line below replaces this with one carrying the verdict's
            # mark once the log is read (UX review V1). Not "Done.", which read
            # as "fine" over an amber banner.
            status = "Finished."
        elif self._rip_cancelled:
            # Say WHERE, and offer the folder (UX review E2): "Partial files may
            # remain." was honest and left the user to find them.
            output_dir = params.output_dir if params is not None else None
            status = cancelled_status(
                log_path,
                output_dir,
                forced=self._rip_force_stopped,
                keeps_finished=self._ripper_keeps_finished(),
            )
            self._rip_progress.offer_cancelled_folder(
                cancelled_folder(log_path, output_dir)
            )
        else:
            # Prefer an actionable sentence over the bare "Rip failed", so the user
            # knows what to do next — and read BOTH sources, in the same order the
            # report already does (see `failure_hint=` in `_last_outcome` above).
            #
            # THIS READ ONLY `failure_hint`. On every start/stream failure — the
            # backend never launched, the pipe died, the child was unreapable — the
            # ripper produced no stdout, so `failure_hint` is empty, so the last
            # thing the user saw was the generic sentence. Meanwhile the *specific*
            # one had been put on screen by `_on_rip_error` seconds earlier and
            # stashed in `_last_rip_error`, where the report reads it and the status
            # line did not: the one surface a user actually looks at was the only
            # one that threw the diagnosis away.
            #
            # Falls back to a sentence that at least names the log, rather than four
            # words that name nothing.
            hint = (self._rip_worker.failure_hint if self._rip_worker else "") or ""
            error = (getattr(self, "_last_rip_error", "") or "").strip()
            status = hint.strip() or error or f"{NO_DIAGNOSIS} {LOG_PATH}"
            # The banner says it at the error level, the error's own words first
            # and the hint after, beside an Open log button (UX review E1).
            banner = failure_banner_text(error, hint, LOG_PATH)
            # Since ruling C1 a securing pass can follow a failed album pass: say
            # which pass exited how, so the securing pass's code is not read as
            # the reason the album pass failed (`rip_pass_exit`).
            exits = PassExits.from_outcome(self._last_outcome)
            if exits.securing_started:
                status = f"{status} ({exits.phrase()})"
                banner = f"{banner} ({exits.phrase()})"
            status = f"✖ {status}"
            self._rip_progress.show_failure(banner, LOG_PATH)
        # What cyanrip's own record says, and where it disagrees with us (W6).
        record_says = status_suffix(self._last_outcome)
        self._rip_progress.set_status(status + record_says)

        if log_path:
            log_file = Path(log_path)
            self._rip_progress.set_log_path(log_file)
            # Parse and render AR results if the file exists.
            try:
                # ONE parse (`parse_rip_log_from_disk`), so a re-read cannot answer
                # differently; the lines no rule read are recorded once, here.
                rip_log = self.parse_rip_log_from_disk(log_file)
                unrecognised_output.record(rip_log, log_path=log_file)  # R405
                # The disc's own track count and the rip's outcome, both already
                # known here (`_last_outcome` is built above, at build_outcome).
                # Without them the trust headline's denominator is the number of
                # tracks *in the log*, which shrinks with a cancelled rip — so
                # "all N tracks verified" went green over 2 of 14 (found on the
                # rig, 2026-07-30). Same two values the EAC exporter is given.
                finished_outcome = getattr(self, "_last_outcome", None)
                finished_status = (
                    str(finished_outcome.get("status") or "")
                    if isinstance(finished_outcome, dict)
                    else ""
                )
                # ONE number, handed to EVERY surface. `_current_num_tracks` is
                # always the DISC's count, so on its own it made a *deliberate*
                # partial rip (the Rip? column exists for exactly that) report "12
                # tracks were never ripped" — the user's own choice rendered as a
                # fault. `expected_track_total` folds in the selection, and the
                # reason it is computed here rather than inside each renderer is
                # that this bug has shipped four times by being fixed one renderer
                # at a time (audit finding, 2026-07-30).
                expected_total = expected_track_total(
                    getattr(self, "_current_num_tracks", 0) or None,
                    getattr(params, "only_tracks", ()) if params is not None else (),
                )
                # The report is re-written later (after CTDB, after the library
                # move) by which point `_active_rip_params` is cleared, so snapshot
                # the number rather than recomputing it from state that has moved.
                self._last_expected_track_total = expected_total
                # The record's positions and the worker's retried tracks decide
                # which tracks are unreadable on this drive (TASKS R49), for the
                # track table and, below, the status line.
                positions = (getattr(self, "_last_disc", None) or {}).get(
                    "error_positions"
                )
                retried = getattr(self._rip_worker, "retried_tracks", None)
                self._rip_progress.set_rip_log(
                    rip_log,
                    disc_track_total=expected_total,
                    outcome_status=finished_status,
                    error_positions=positions,
                    retried_tracks=retried,
                )
                # Replace the disc panel's blank AccurateRip field with the
                # real outcome (e.g. "not in database" for a CD-R) instead of
                # the old misleading static "verified during rip".
                # The DISC's count, so a subset rip is named as one (TASKS R113).
                self._disc_info_panel.set_accuraterip_result(
                    rip_log,
                    disc_track_total=getattr(self, "_current_num_tracks", 0) or None,
                )
                if success:
                    replaced_reads = self._replaced_reads_of(rip_log)
                    unreadable = tuple(
                        unreadable_tracks(
                            rip_log, error_positions=positions, retried_tracks=retried
                        )
                    )
                    status = fidelity_summary(
                        rip_log,
                        expected_track_total=expected_total,
                        cancelled=finished_status == "cancelled",
                        replaced_reads=replaced_reads,
                        # The banner's level, set by `set_rip_log` just above, so
                        # the line leads with the banner's own mark (V1).
                        verdict_level=self._rip_progress.verdict_level(),
                        unreadable=unreadable,
                    )
                    self._rip_progress.set_status(status + record_says)
                    # Kept so a confirmed CTDB repair can rebuild this line
                    # (`_refresh_finished_line`, R181).
                    self._finished_line = FinishedLine(
                        rip_log,
                        expected_total,
                        finished_status == "cancelled",
                        replaced_reads,
                        record_says,
                        status + record_says,
                        unreadable,
                    )
                    # A rip that MATCHED AccurateRip confirms the applied read
                    # offset is correct on THIS drive (KDD-31 — our equal-or-
                    # stronger analogue of EAC's Key-Disc offset check). Record
                    # that so the offset's provenance is promoted to CONFIRMED.
                    self._confirm_offset_from_accuraterip(rip_log)
                    # And SAY whether the applied offset is the AccurateRip list's,
                    # by the report's own check (`read_offset_check`), so the
                    # results pane and `.platterpus.json` cannot disagree.
                    self._announce_read_offset_check(rip_log)
                # WAS THIS THE DISC THE TAGS WERE LOOKED UP FOR? Asked of the one
                # predicate the report and the audit use (`disc_identity`), and
                # said on every surface a user reads: the banner, the status line
                # and the log. Last, so no later status line hides it.
                identity = check_disc_identity(
                    params.lookup_disc_id if params is not None else "",
                    getattr(rip_log, "disc_id", ""),
                )
                if identity.status == IDENTITY_MISMATCH:
                    log.error("%s", identity.detail)
                    self._rip_progress.downgrade_verdict(identity.downgrade_reason)
                    self._rip_progress.set_status(f"⚠ {identity.detail}")
                    self._rip_progress.append_log_line(f"⚠ {identity.detail}")
                else:
                    log.info("disc identity: %s", identity.detail)
                # Write the machine-readable JSON rip report beside the log
                # (the "two outputs every time" rule, docs/ux-design-principles
                # #2). Kept for the CTDB handler to re-write with the CTDB
                # verdict once that async check finishes.
                self._last_rip_log = rip_log
                self._last_rip_log_file = log_file
                # Now that the log is parsed, enrich the timing with the realtime
                # multiplier (elapsed ÷ the disc's audio length) — a meaningful
                # metric that replaces cyanrip's bogus ETA. Best-effort.
                self._enrich_timing_with_disc_duration(rip_log)
                self._learn_read_rate(rip_log, success=success)
                self._write_rip_report(self._capture_post_rip_record(rip_log, log_file))
                # If a prior rip of THIS disc exists in the library, compare them
                # and surface a banner — the "you've ripped this before" catch for
                # a track that silently changed on a re-rip. Off-thread (it scans
                # the library); only meaningful on a successful, identified rip.
                if success:
                    self._start_rip_comparison(log_file)
                # EAC-layout companion log beside the JSON report (on by default).
                self._write_eac_log(rip_log, log_file)
                # The kernel's SATA link errors during this rip, off-thread; the
                # report and the EAC-layout log say so when it lands (R254).
                self._start_kernel_link_check(self._rip_device_for_link_check())
                # An approved build compiled without the release option (R249).
                self._offer_ripper_rebuild(rip_log)
                # Surface the adaptive read-speed ladder's outcome in the results
                # pane when it actually did something — so a user who wasn't
                # watching the live log still sees that a disc needed a slow
                # re-read, or (loudly) that it never read clean at the floor.
                self._append_read_speed_summary()
                # The overall bar is driven from per-track progress, which caps
                # at 95% by design (the last 5% was reserved for a "length" phase
                # that only the previous backend emitted). On the sole supported
                # backend it therefore froze at 95% under a status line reading
                # "Done" — the textbook "works but feels broken" (audit finding,
                # 2026-07-28). Only on success: a cancelled or failed rip SHOULD
                # leave the bar where it stopped, because that is the truth.
                if success:
                    self._rip_progress.set_progress(100.0, 100.0)
            except OSError as exc:
                log.warning("could not read rip log %s: %s", log_file, exc)
            except Exception:  # noqa: BLE001 — GUI-thread finish handler: a
                # malformed log or a parser/report edge must never crash the
                # finish handler (which would abort the whole post-rip chain and
                # leave the rip state uncleared). Log and continue; the rest of
                # the chain (tagging, cover art, verify, eject, state clear) runs.
                log.exception("rendering rip results failed for %s", log_file)
        elif not success or self._rip_cancelled:
            # No .log at all, from a failure (the backend never started, the stream
            # died) OR A CANCEL (TASKS R403: a drive hung before cyanrip opened its
            # log, so the person pressed Cancel, and this skipped them). Leave a
            # minimal report (outcome, which says which; settings; environment) in
            # the rips folder, for the bundle. Best-effort; never raises.
            self._write_minimal_failure_report(params)

        # Desktop notification so an unattended rip announces itself even when
        # Platterpus isn't the focused window. Read the status back off the
        # widget rather than using the local `status`: that local was assigned
        # before `_append_read_speed_summary()` ran, so the notification — whose
        # entire audience is the user who walked away — said "all tracks ripped
        # cleanly" while the window said a track never read reproducibly (audit
        # finding, 2026-07-28). Best-effort; a user cancel is not announced.
        self._notify_rip_complete(
            success, self._rip_progress.current_status() or status
        )

        # Post-rip processing: unknown-mode tagging + backend-independent
        # cover art. Both shell out to metaflac on the SAME FLAC files, so
        # they run SEQUENTIALLY on ONE daemon thread (tag first, then embed
        # art) — never concurrently (two metaflac processes mutating one file
        # race → corrupted/lost tags or artwork). The whole block is off the
        # GUI thread because each step is a subprocess-per-file (~1-2s each):
        # on a 16-track album it would otherwise freeze the window for 15-30s
        # right when the rip finishes (CLAUDE.md "never block the GUI thread";
        # docs/architecture.md §3.2). Only on a successful rip.
        # The album folder the ripper just wrote: the .log lands next to the FLACs,
        # so its parent is that folder. Computed once — every post-rip step below
        # scopes to it (TD-5: this used to be recomputed 5×).
        #
        # **No log means no known album folder, and there is NO safe fallback.** This
        # used to fall back to `params.output_dir`, which is the configured output
        # ROOT — the whole music library. Every step below walks `rip_dir`
        # recursively, so that pointed tagging, colon-restore, the (since removed)
        # FLAC re-compress, transcode and the checksum manifest at every album the
        # user had ever ripped: MP3s derived from the entire library, and a report
        # that hashed it. The library-move step already refused this case, which
        # is evidence the hazard was understood and simply not applied to its five
        # siblings (audit, 2026-07-29).
        #
        # It is reachable: `_find_log_path` filters by wall-clock mtime, so a backward
        # clock step (NTP) during a long rip drops the log it just wrote.
        rip_dir = Path(log_path).parent if log_path else None
        if success and params is not None and rip_dir is None:
            log.error(
                "rip reported success but no .log was found, so the album folder is "
                "unknown — skipping every post-rip step. Refusing to scope them to "
                "the output root (%s): that would sweep the whole library.",
                params.output_dir,
            )
            # A folder that left mid-read is why, and says where the audio is or
            # that there is none (TASKS R436); else it is where it should be.
            fate = getattr(self._rip_worker, "output_fate", None)
            where = left_sentence(Path(params.output_dir), fate) if fate else ""
            self._rip_progress.set_status(
                "Rip finished, but Platterpus could not find the rip log, so the "
                "post-rip checks were skipped. "
                f"{where or 'Your audio is in the output folder.'} "
                # WHICH log? The one it just said it could not find is the ripper's;
                # the one that explains why is the app's, and it was never named.
                f"The app log explains what it looked for: {LOG_PATH}"
            )
        if success and params is not None and rip_dir is not None:
            # Tagging — only when the rip we started was unknown-mode (an
            # identified disc is tagged by cyanrip itself, fed the GUI's -a/-t
            # tags). Scoping to `rip_dir` (not the configured output root) is what
            # keeps this from re-tagging every previously ripped album in the
            # library with THIS disc's metadata.
            tag = params.unknown
            # BUG-1: snapshot the track table HERE (on the GUI thread) — the
            # post-rip daemon must NOT read QWidgets. album_metadata()/tracks()
            # call into Qt models/QLineEdits, which aren't thread-safe; reading
            # them from the daemon was an undefined-behaviour data race on every
            # unknown-album rip. We pass the plain dataclasses into the thread.
            album_snapshot = self._track_table.album_metadata() if tag else None
            tracks_snapshot = list(self._track_table.tracks()) if tag else None
            # Output format: cyanrip always rips to FLAC, so a non-FLAC choice
            # means a post-rip transcode (FLAC kept as the master). "flac" (or
            # any value we don't transcode) leaves transcode_fmt empty = no-op.
            transcode_fmt = (
                self._config.output_format
                if self._config.output_format in TRANSCODE_FORMATS
                else ""
            )
            # Cover art (2026-06-13): the ripper itself never fetches art —
            # cyanrip is fed tags and bypasses its own MusicBrainz lookup — so
            # the GUI fetches the front cover from the Cover Art Archive using
            # the release the user picked, and embeds/saves it per the cover-art
            # setting. A disc that was never identified has no release ID, so
            # plan_actions() makes this a no-op.
            embed, save_file = cover_art.plan_actions(
                mode=self._config.cover_art,
                ripper_fetches_art=False,
                release_id=self._current_release_id,
            )
            # HDCD, the copies, the image and the extra formats (TASKS R201-R203,
            # R216), frozen now with what this rip told cyanrip about emphasis
            # (`-W`/`-E`). Planned BEFORE the cover, because an extra format that
            # cannot embed a cover needs the folder copy too (just below).
            extras_plan = derived_extras.plan_from_config(
                self._config, self._rip_emphasis_handling()
            )
            # WavPack/WAV can't carry an embedded cover (the transcode drops it —
            # FLAC/MP3 keep theirs), so for those formats make sure the front
            # cover still lands in the album folder as cover.<ext> — the only way
            # they get a visible cover. Force the folder save whenever art is
            # wanted (cover_art mode set) and the disc was identified, so a
            # folder copy always exists alongside any embedded one. The formats
            # ticked under Also make count too (R216): an Opus copy needs it.
            made_formats = [f for f in (transcode_fmt, *extras_plan.formats) if f]
            if (
                any(f not in EMBEDS_COVER_ART for f in made_formats)
                and self._config.cover_art
                and (self._current_release_id or "").strip()
            ):
                save_file = True
            # cyanrip can't take a literal ':' in its tag args, so we fed it the
            # ∶ lookalike; restore the real ':' in the written tags afterward
            # (KDD-22 colon handling). Only on the cyanrip path, and only when
            # the metadata actually contains a colon — so a colon-free album
            # (the common case) doesn't spin up the post-rip thread for nothing.
            restore_colons = self._metadata_has_colon()
            # Lyrics (TASKS R352): only with Settings' Lyrics on and a disc
            # MusicBrainz identified, decided here on the GUI thread. An
            # unknown-album rip sends no release (as the tag view says).
            fetch_lyrics = lyrics.wanted(
                self._config.fetch_lyrics, "" if tag else self._current_release_id
            )
            # A user-chosen cover image (Set cover art from file…) overrides the
            # archive fetch for THIS disc. Ensure it's at least embedded even if
            # auto cover-art is off, so an explicit choice is always honoured.
            local_cover = getattr(self, "_manual_cover_path", None)
            if local_cover and not (embed or save_file):
                embed = True
            if (
                tag
                or embed
                or save_file
                or transcode_fmt
                or restore_colons
                or local_cover
                or extras_plan.any
                or fetch_lyrics
            ):
                self._start_post_rip_processing(
                    rip_dir,
                    tag=tag,
                    launch_picard=self._pending_picard_launch,
                    release_id=self._current_release_id,
                    embed=embed,
                    save_file=save_file,
                    transcode_fmt=transcode_fmt,
                    mp3_vbr_quality=self._config.mp3_vbr_quality,
                    opus_bitrate_kbps=self._config.opus_bitrate_kbps,
                    vorbis_quality=self._config.vorbis_quality,
                    aac_bitrate_kbps=self._config.aac_bitrate_kbps,
                    restore_colons=restore_colons,
                    fetch_lyrics=fetch_lyrics,
                    album_metadata=album_snapshot,
                    track_rows=tracks_snapshot,
                    local_cover_path=local_cover,
                    # The rip's own record of which files it wrote. Already parsed
                    # above (`self._last_rip_log`), so hand it over rather than
                    # making each post-rip step re-read the log off disk — and so
                    # every step scopes to the same set of files. None when the log
                    # could not be parsed, in which case rip_files falls back to a
                    # folder scan and says so at WARNING.
                    rip_log=self._last_rip_log,
                    track_template=params.track_template,
                    extras_plan=extras_plan,
                    log_file=Path(log_path),
                )
                post_rip_thread = self._post_rip_thread
            else:
                post_rip_thread = None

            # What later work on THIS rip would need, frozen now: an automatic CTDB
            # repair (TASKS R133) and a second try for its cover (R427) both come
            # later, when the window may show another disc and Settings may have
            # changed, and the copies re-made then must be the format this rip made.
            self._note_finished_rip(
                FinishedRip(
                    rip_dir=Path(rip_dir),
                    rip_log=self._last_rip_log,
                    disc_tracks_hint=(
                        int(getattr(self, "_current_num_tracks", 0) or 0) or None
                    ),
                    transcode_fmt=transcode_fmt,
                    mp3_vbr_quality=self._config.mp3_vbr_quality,
                    opus_bitrate_kbps=self._config.opus_bitrate_kbps,
                    vorbis_quality=self._config.vorbis_quality,
                    aac_bitrate_kbps=self._config.aac_bitrate_kbps,
                    extras_plan=extras_plan,
                    log_file=Path(log_path),
                    flac_verify=bool(
                        self._config.verify_flac_after_rip
                        and not self._backend.self_verifies_encode()
                    ),
                    cover_plan=CoverPlan(
                        mode=self._config.cover_art,
                        embed=embed,
                        save_file=save_file,
                        max_embed_px=self._config.cover_art_max_px,
                        additional=self._config.save_additional_art,
                    ),
                )
            )

            # Opt-in CTDB verify (KDD-14 Phase 1): a second, TOC-keyed
            # verification path alongside AccurateRip. Runs off the GUI thread
            # (network lookup + local FLAC decode), AFTER any post-rip metaflac
            # work settles (passed as wait_for) so it never decodes a file
            # mid-rewrite. Works for known and unknown discs (CTDB is keyed by
            # TOC, not MBID).
            if self._config.ctdb_verify_after_rip:
                self._start_ctdb_verify(rip_dir, wait_for=post_rip_thread)

            # Opt-in (default on) FLAC encode-verify — only for a backend that
            # doesn't already self-verify. cyanrip (FFmpeg) doesn't, so this gives
            # its rips the decode==PCM guarantee the previous backend got from
            # `flac --verify` during the rip. Off-thread, after any metaflac
            # rewrites settle (wait_for), like CTDB.
            if (
                self._config.verify_flac_after_rip
                and not self._backend.self_verifies_encode()
            ):
                self._start_flac_verify(rip_dir, wait_for=post_rip_thread)

            # Derived-file verify: when a non-FLAC output was produced, prove the
            # derived MP3/WavPack/WAV are good too — bit-identical to the FLAC
            # master for the lossless formats, decode-clean + complete for lossy
            # MP3 (honest per Critical Rule #4). Runs off-thread AFTER the
            # transcode (post_rip_thread) so it never reads a file mid-write.
            if transcode_fmt:
                self._start_derived_verify(
                    rip_dir, transcode_fmt, wait_for=post_rip_thread
                )

            # Per-file SHA256 digests for the report's integrity section. Always
            # on a successful rip (every format), after the post-rip thread so it
            # hashes the final masters + any derived files. Off-thread; folded
            # into the one debug report via checksums_done.
            self._start_checksums(rip_dir, wait_for=post_rip_thread)

            # Auto-move to the library (Settings "Move finished rips to", "" =
            # off): armed here, executed only once EVERY post-rip worker above
            # has settled — nothing may verify/hash/rewrite a file mid-move.
            self._maybe_schedule_library_move(rip_dir, params)
        elif self._rip_cancelled and params is not None and rip_dir is not None:
            # A CANCELLED RIP'S KEPT TRACKS GET THEIR CHECKSUMS TOO (TASKS R334,
            # D13 A: "which tracks were kept, and their checksums", in the JSON
            # report only). The tracks cyanrip finished before the cancel stay in
            # the album folder and the person keeps them, and the SHA-256 step ran
            # only after a rip that succeeded, so a kept file had nothing to be
            # checked against later (the Full acceptance run of 2026-12-18:
            # `cancel me …` held track 1 with `checksums: null`). Only this step:
            # nothing here tags, converts, verifies or moves a cancelled rip's
            # files. Scoped to the album folder the log names, never the output
            # root (`rip_dir` is None without a log, so this does not run); the
            # report's `kept_tracks` reads the digests when they land.
            self._start_checksums(rip_dir, wait_for=None)
        self._give_up_without_a_check()  # a repair the rip counted on (R476)

        # Auto-eject on a clean finish if the user opted in. Only on success —
        # a failed/cancelled rip leaves the disc in so the user can retry, and
        # ejecting mid-failure could fight the force-stop path.
        if success and self._config.auto_eject_after_rip:
            device = (
                params.drive
                if params is not None
                else self._drive_picker.current_device() or ""
            )
            self._eject_async(device, status="Rip complete — ejecting the disc…")

    # --- Convenience for the Unknown Album flow ----------------------------

    def _on_rip_as_unknown(self) -> None:
        """Rip → Rip as unknown album… menu action.

        Validates that a drive is selected, then opens the Unknown Album
        dialog. Sets unknown mode on the rip controls so the user can
        click Start without needing a MusicBrainz release ID.
        """
        if not self._drive_picker.current_device():
            message_boxes.warning(self, NO_DRIVE_TITLE, "Select a drive first.")
            return
        self.open_unknown_album_dialog()

    # `open_unknown_album_dialog` lives in `ui/main_window_picker.py` beside the
    # no-match offer that opens it, since it now carries the disc's CD-TEXT (R206).

    # --- Hook used by tests + the unknown flow -----------------------------

    def run_unknown_post_processing(
        self,
        rip_output_dir: Path,
        launch_picard: bool,
        album: AlbumMetadata | None = None,
        tracks: Sequence[TrackSummary] | None = None,
        rip_log: object | None = None,
        track_template: str = "",
    ) -> TaggingResult:
        """Tag the FLACs from the track table + optionally launch Picard.

        Called after an unknown-mode rip finishes. The track table holds the
        placeholder rows the user saw before ripping — including any edits they
        made to the titles/artist/album/year — so we write those through to the
        FLAC tags (blank fields fall back to the "Unknown" placeholders).

        ``album`` / ``tracks`` are the track-table snapshot taken on the GUI
        thread by the caller (BUG-1): this method runs on the post-rip DAEMON
        thread, where reading the Qt widgets directly is a data race. When they
        are omitted (a direct test/manual call), we read the table here — which
        is only safe on the GUI thread, so we refuse anything else with
        :class:`OffGuiThreadWidgetRead`. Public so it can be exercised from
        tests.

        ``rip_log`` is this rip's already-parsed log, used to scope the tagging to
        the files THIS rip wrote (see :func:`_rip_master_paths`) and to say which
        track each is. ``track_template`` is the pattern the rip was named by, asked
        only when the log cannot say (``tag_preview.track_of_each_file``).

        Returns a :class:`TaggingResult` describing what actually happened.
        Returning it (rather than nothing) is the fix for a silent failure mode:
        ``apply_track_tags`` reports per-file failures only to the log file, so an
        album that shipped entirely untagged still ended with the window saying
        "Done." The caller hands this to the GUI thread, which tells the user and
        records it in the rip report.
        """
        if album is None or tracks is None:
            # Only reachable on a direct (test/GUI-thread) call — reading the
            # widgets off the GUI thread is the exact bug this signature exists
            # to prevent, so make the misuse loud rather than silently racy.
            # A raise, not an `assert`: `python -O` strips asserts, and this
            # one guarded behaviour, not a type. Logged too, because the
            # production caller's broad handler turns the raise into a
            # TaggingResult error and the log is where a developer looks.
            if threading.current_thread() is not threading.main_thread():
                message = (
                    "run_unknown_post_processing read the track table off the GUI "
                    "thread — snapshot it on the GUI thread and pass album/tracks in"
                )
                log.error("%s", message)
                raise OffGuiThreadWidgetRead(message)
            album = self._track_table.album_metadata()
            tracks = self._track_table.tracks()
        flac_files = _rip_master_paths(rip_output_dir, rip_log)
        pattern = track_template or self._config.track_template_unknown
        numbers = track_of_each_file(rip_log, rip_output_dir, flac_files, pattern)
        tagged = apply_track_tags(
            self._metaflac, flac_files, album, tracks, numbers=numbers
        )
        # Whatever we tried to tag and did NOT get back is a failure. Deriving the
        # failures by difference (rather than trusting a count) covers BOTH of
        # apply_track_tags' ways of not tagging a file: a metaflac error, and a
        # file whose track it cannot tell (which it skips deliberately, because
        # guessing a TRACKNUMBER is worse than leaving it alone).
        succeeded = set(tagged)
        failures = tuple(p.name for p in flac_files if p not in succeeded)
        if launch_picard and flac_files:
            launch_picard_for(rip_output_dir)
        return TaggingResult(
            ran=True,
            attempted=len(flac_files),
            tagged=len(tagged),
            failures=failures,
        )

    def _metadata_has_colon(self) -> bool:
        """True if any metadata value fed to cyanrip contains a ``:``.

        Drives the cyanrip colon-restore (KDD-22). **Since round 7 lap 31 this
        gates a safety net rather than a repair**: values now go out
        backslash-escaped (``\\:``) instead of substituted, so in a correct build
        there is no U+2236 left in the tags and the pass finds nothing to fix.

        It is deliberately still armed. Our side can prove we *emit* the escape
        and that both cyanrip source trees parse it; only a real rip can prove it
        survives all the way into the written tags. Dropping the escape and the
        net in one unverified release is the "each fix introduces the next"
        pattern this project has paid for three times — so the net stays until a
        rig rip says otherwise, at which point this becomes dead code and should
        go. We
        check the assembled ``RipMetadata`` that was actually sent (album fields,
        year, genre, the release id, and every track's title/artist/isrc) rather
        than re-deriving from the track table — the table exposes only
        title/artist, so a colon in year/genre/isrc/albumid used to be missed and
        left un-restored (#29). Falls back to the current release id if no rip
        params are recorded (e.g. exercised directly in a test).
        """
        params = self._active_rip_params
        metadata = params.metadata if params is not None else None
        release_id = (
            params.release_id if params is not None else self._current_release_id
        )
        return _metadata_contains_colon(metadata, release_id)

    # --- Post-rip processing: tagging + cover art (one off-GUI thread) -------

    def _start_post_rip_processing(
        self,
        rip_dir: Path,
        *,
        tag: bool,
        launch_picard: bool,
        release_id: str,
        embed: bool,
        save_file: bool,
        transcode_fmt: str = "",
        mp3_vbr_quality: int = 0,
        opus_bitrate_kbps: int = 160,
        vorbis_quality: int = 6,
        aac_bitrate_kbps: int = 256,
        restore_colons: bool = False,
        fetch_lyrics: bool = False,
        album_metadata: AlbumMetadata | None = None,
        track_rows: Sequence[TrackSummary] | None = None,
        local_cover_path: object | None = None,
        rip_log: object | None = None,
        track_template: str = "",
        extras_plan: derived_extras.ExtrasPlan | None = None,
        log_file: Path | None = None,
    ) -> None:
        """Run unknown-mode tagging, then cover art, then lyrics (when asked for),
        then an optional transcode, on ONE daemon thread; then the step after it
        (``derived_extras``).

        ``local_cover_path`` (when set) is a user-chosen image file used as the
        front cover *instead of* fetching from the Cover Art Archive — the "load
        cover art from a file" path.

        ``rip_log`` is the finish handler's already-parsed rip log. Every step
        below mutates or derives from the album's FLACs, so each is scoped to the
        files THIS rip wrote rather than to whatever is in the folder — see
        :func:`_rip_master_paths` for the leftover-file hazard. Passing the parsed
        log (instead of letting each step re-read it) means one parse, and one
        answer every step agrees on.

        ``album_metadata`` / ``track_rows`` are the track-table snapshot taken on
        the GUI thread (BUG-1) and handed to the daemon's tagging step — the
        daemon must never read the Qt widgets itself.

        Why one thread, in this order: the first two steps shell out to
        ``metaflac`` on the SAME FLAC files, so they MUST run sequentially: tag
        first, then embed/save the front cover. Two processes mutating one FLAC
        at the same time race each other and corrupt or lose the tags or
        artwork. The transcode runs **last**, so it reads the final FLACs
        (tagged and arted) and derives the chosen output format from them; it
        writes *sibling* files and never touches the FLAC, so it can't race the
        earlier steps. Running them on one worker (rather than several) is what
        guarantees the ordering. (A FLAC re-compress step ran between cover art
        and the transcode until 2026-10-07; it was removed with its setting
        because cyanrip already writes FLAC at maximum compression.)

        Why off the GUI thread at all: each step is a subprocess per file
        (~1-2s), so a multi-track album would freeze the event loop for tens of
        seconds right when the rip finishes — exactly the "Not Responding"
        class of bug CLAUDE.md forbids (docs/architecture.md §3.2). The
        cover-art fetch is also a network call, which never belongs on the GUI
        thread either.

        Best-effort end to end: tagging, ``apply_cover_art`` and
        ``transcode_files`` each guard their own failures so a stray bug here
        can't take down the app. The outcomes are reported back through
        ``tagging_done`` / ``cover_art_done`` / ``transcode_done`` (queued
        cross-thread signals, so the slots run on the GUI thread); each emit is
        guarded because the window may have been closed while the work ran.

        Not joined in ``closeEvent``: it's a daemon thread that guards its own
        emit (the same pattern the cover-art fetch always used). Tests join the
        handle on ``self._post_rip_thread`` for determinism.
        """
        gen = self._rip_generation  # the album these results belong to, forever
        # The pictures asked for while the disc was read (R512). A cover of the
        # person's own is used instead of them, and then they are dropped.
        ahead = None if local_cover_path else self._take_cover_ahead()
        # The embedded cover's size limit (R210), read here on the GUI thread so
        # a Settings save during the post-rip work cannot change it halfway.
        max_embed_px = self._config.cover_art_max_px
        # The format copy's time left: each file ffmpeg finishes, counted on the
        # daemon (TASKS R263). Shown from when this thread starts.
        transcode_counter = WorkCounter("Format copy", "file")

        def emit_if_current(signal: object, payload: object) -> None:
            """Publish a post-rip step's result, unless a newer rip has started.

            **This gates the EMIT. It used to gate the WORK, and those are very
            different things.** Each of the steps below ended with
            ``if self._rip_generation != gen: return`` — which suppressed the
            result, correctly, and *also* skipped every remaining step, which was
            never the point. The transcode is the last step, so it was the first
            thing lost and the last thing anyone would notice.

            What that cost, measured on the 2026-09-15 acceptance run: the MP3 and
            WavPack rips each finished, had their daemon cut short ~3 seconds later
            by the next Start, and **wrote no `.mp3` and no `.wv` at all** — while
            reporting ``✓ Bit-perfect`` and ``gates: {"derived": "ran"}``. A user
            who picks MP3 and starts the next disc gets a folder with no MP3 in it.

            The steps are safe to finish: they read and write files in the
            *previous* album's folder, named from that rip's own log. The one case
            where those files are not ours any more is the user choosing
            **Overwrite** on the already-ripped prompt — and there the old output
            is being deliberately replaced, so losing its derived copies is the
            outcome that was asked for.

            The guard that does still stop work is the checksum sweep's, and its
            reason is different and measured (2026-08-23): hashing a folder the
            next rip may be writing into describes neither album. Verification of
            somebody else's bytes is worth abandoning; producing the user's chosen
            output is not.
            """
            # ALWAYS EMIT, and let the slot route by generation. This used to
            # return here when the generation had moved, logging that the result
            # had "nowhere to go" — which was true only because the result was
            # addressed to *the window* rather than to an album. It has somewhere
            # to go now: `_record_post_rip_result` writes it against the record for
            # `gen` and rewrites that album's report. What the slot still suppresses
            # is the UI half, which does belong to whatever disc is on screen.
            try:
                signal.emit(gen, payload)  # type: ignore[attr-defined]
            except RuntimeError:  # window destroyed — nothing to update
                pass

        def work() -> None:
            # Half-made files an earlier run was killed over (TASKS R522).
            leftover_temporaries.remove_beside(_rip_master_paths(rip_dir, rip_log))
            # 0) Safety net: restore the real ':' in cyanrip's tags if any ∶
            #    lookalike is still there. Since lap 31 we escape the colon
            #    instead of substituting it, so this should now find nothing —
            #    it is kept armed until a rig rip confirms the escape survives
            #    into the written tags (see `_metadata_has_colon`). Runs FIRST so
            #    cover-art and the transcode see corrected tags either way.
            #    Never raises; a no-op for colon-free albums.
            if restore_colons:
                from platterpus.adapters.cyanrip_backend import (
                    restore_substituted_colons,
                )

                fixed = restore_substituted_colons(
                    self._metaflac, _rip_master_paths(rip_dir, rip_log)
                )
                if fixed:
                    log.info("colon-restore: fixed tags in %d file(s)", fixed)
            # 1) Tagging next. run_unknown_post_processing is the synchronous
            #    worker body (tests call it directly); we just invoke it here,
            #    off the GUI thread, instead of inline in _on_rip_finished.
            if tag:
                try:
                    # Pass the GUI-thread snapshot in — the daemon must not read
                    # the track-table widgets itself (BUG-1).
                    tag_result = self.run_unknown_post_processing(
                        rip_dir,
                        launch_picard,
                        album=album_metadata,
                        tracks=track_rows,
                        rip_log=rip_log,
                        track_template=track_template,
                    )
                except Exception as exc:  # noqa: BLE001 — must never crash the GUI
                    log.exception("unknown-album post-processing failed")
                    # A crash mid-pass is still a tagging outcome the user has to
                    # hear about: some files may carry tags, the rest do not, and
                    # before this the whole thing vanished into the log file.
                    tag_result = TaggingResult(
                        ran=True, error=f"{type(exc).__name__}: {exc}"
                    )
                emit_if_current(self.tagging_done, tag_result)
            # 2) Cover art second, only after tagging has fully finished so the
            #    two never touch a FLAC at the same time.
            if embed or save_file:
                # A dropped connection is asked again, within one allowance for all
                # of this rip's pictures (R425). What was heard early is not.
                cover_retry = CoverRetry(
                    self._cover_fetch_stop, early=ahead.early if ahead else None
                )
                try:
                    if local_cover_path:
                        # User-chosen image wins over the archive fetch.
                        art_result = cover_art.apply_local_cover_art(
                            rip_dir,
                            Path(str(local_cover_path)),
                            embed=embed,
                            save_file=save_file,
                            metaflac=self._metaflac,
                            # Scope the embed to the files THIS rip wrote, so a
                            # leftover from an earlier rip isn't given this
                            # album's cover (and isn't counted in "embedded in
                            # N track(s)").
                            rip_log=rip_log,
                            max_embed_px=max_embed_px,
                        )
                    else:
                        art_result = cover_art.apply_cover_art(
                            rip_dir,
                            release_id,
                            embed=embed,
                            save_file=save_file,
                            metaflac=self._metaflac,
                            fetcher=self._cover_art_fetcher,
                            # The config mode is recorded in the report so it knows
                            # art was *requested* (a plain attribute read — no Qt).
                            mode=self._config.cover_art,
                            rip_log=rip_log,  # this rip's files only
                            max_embed_px=max_embed_px,
                            retry=cover_retry,
                        )
                except Exception:  # noqa: BLE001 — art must never crash the GUI
                    log.exception("cover art post-processing failed")
                    art_result = cover_art.CoverArtResult(
                        mode=self._config.cover_art,
                        found=False,
                        reason="error",
                        error="failed unexpectedly",
                        message="Cover art: failed unexpectedly (rip unaffected).",
                    )
                # Also grab the back cover + booklet scans, saved as files (they
                # can't be embedded in FLAC). Only when front art was fetched from
                # the archive (a local override has no manifest to consult).
                # Recorded on the result so the report captures the whole package.
                if (
                    self._config.save_additional_art
                    and not local_cover_path
                    and (release_id or "").strip()
                ):
                    front_requests = len(cover_retry.records)
                    try:
                        art_result.additional_saved = cover_art.save_additional_covers(
                            rip_dir,
                            release_id,
                            fetcher=self._cover_art_fetcher,
                            retry=cover_retry,
                        )
                    except Exception:  # noqa: BLE001 — extra art must never crash
                        log.exception("additional cover art fetch failed")
                    art_result.additional_failed = cover_retry.not_fetched(
                        after=front_requests
                    )
                    if art_result.additional_failed:
                        art_result.message += (
                            " Some of the back cover or booklet could not be fetched."
                        )
                # Same generation guard the transcode step below carries: the
                # cover fetch is the SLOWEST post-rip step (a Cover Art Archive
                # HTTP GET with a 30 s timeout), so it is the one most likely to
                # land after the user has already started the next rip — and
                # `_on_cover_art_done` writes straight into whatever album's
                # report is current, naming a release that album never used
                # (audit finding, 2026-07-28).
                emit_if_current(self.cover_art_done, art_result)
            # 2b) Lyrics (TASKS R352), when asked for: after the cover, so the two
            #     never rewrite a FLAC at once, and before the transcode, so every
            #     copy takes them from its FLAC. A network step; never raises.
            if fetch_lyrics:
                emit_if_current(
                    self.lyrics_done,
                    lyrics.run_guarded(
                        _rip_master_paths(rip_dir, rip_log), self._metaflac
                    ),
                )
            # 3) Transcode LAST, reading the final FLACs (tagged and arted) to
            #    derive the chosen non-FLAC output.
            #    Writes sibling files and keeps the FLAC as the master; never
            #    raises. Outcome reported via transcode_done.
            if transcode_fmt:
                try:
                    masters = _rip_master_paths(rip_dir, rip_log)
                    transcode_counter.set_total(len(masters))
                    tresult = transcode_files(
                        masters,
                        fmt=transcode_fmt,
                        mp3_vbr_quality=mp3_vbr_quality,
                        opus_bitrate_kbps=opus_bitrate_kbps,
                        vorbis_quality=vorbis_quality,
                        aac_bitrate_kbps=aac_bitrate_kbps,
                        runner=transcode_counter.counting(TRANSCODE_RUNNER),
                    )
                except Exception:  # noqa: BLE001 — must never crash the GUI
                    log.exception("transcode failed unexpectedly")
                    tresult = TranscodeResult(error="failed unexpectedly")
                emit_if_current(self.transcode_done, tresult)
            # 4) HDCD, the de-emphasised copy and the image, last of all, so they
            #    read the final FLACs (TASKS R201-R203). Never writes a master.
            if extras_plan is not None and extras_plan.any:
                emit_if_current(
                    self.derived_extras_done,
                    derived_extras.run_extras_guarded(
                        extras_plan,
                        _rip_master_paths(rip_dir, rip_log),
                        rip_log,
                        log_file,
                    ),
                )

        if transcode_fmt:
            self._work_begin("transcode", transcode_counter)
        if extras_plan is not None and extras_plan.disc_image:
            self._work_begin(
                "image",
                WorkCounter("Disc image", no_basis="it is written in one step"),
            )
        log.info(
            "post-rip processing in %s "
            "(tag=%s, cover-art embed=%s save=%s, lyrics=%s, transcode=%s)",
            rip_dir,
            tag,
            embed,
            save_file,
            fetch_lyrics,
            transcode_fmt or "no",
        )

        def work_and_say_so() -> None:
            try:
                work()
            finally:
                self._post_rip_step_ended("_post_rip_thread")

        thread = threading.Thread(target=work_and_say_so, daemon=True)
        self._post_rip_step_started("_post_rip_thread")
        self._post_rip_thread = thread
        thread.start()

    def _on_cover_art_done(self, generation: int, result: object) -> None:
        """Cover-art thread finished — record the outcome (runs on the GUI thread).

        Carries a :class:`~platterpus.adapters.cover_art.CoverArtResult` (folded
        into the report's ``cover_art`` block); a bare string is still accepted
        for back-compat (older callers / tests). The human line goes to the log
        view either way.
        """
        if isinstance(result, cover_art.CoverArtResult):
            self._record_post_rip_result(generation, "cover_art", result)
            if generation != self._rip_generation:
                return  # recorded against its own album; the UI shows another
            message = result.message or "Cover art applied."
        elif isinstance(result, str):
            message = result
        else:
            return
        log.info("%s", message)
        self._rip_progress.append_log_line(message)
        self._watch_for_cover_again(generation)  # offered again if unanswered (R427)

    def _on_lyrics_done(self, generation: int, result: object) -> None:
        """The lyrics step finished (GUI thread): its lines, a summary and each
        track not written, to the log; to the log view only while its album is
        on screen."""
        if not isinstance(result, lyrics.LyricsResult):
            return
        for line in result.lines():
            log.info("%s", line)
            if generation == self._rip_generation:
                self._rip_progress.append_log_line(line)

    def _rip_emphasis_handling(self) -> str:
        """What the finished rip's argv(s) did to emphasis (``cue_emphasis``)."""
        worker = self._rip_worker
        return cue_emphasis.handling_of_passes(
            [
                list(getattr(worker, "ripper_argv_first_pass", ()) or ()),
                list(getattr(worker, "ripper_argv", ()) or ()),
            ]
        )

    def _on_derived_extras_done(self, generation: int, result: object) -> None:
        """HDCD, the de-emphasised copy and the image landed (GUI thread).

        Recorded against its own album (``derived_extras`` in its report); the
        lines go to the log view only while that album is on screen.
        """
        if generation == self._rip_generation:
            self._work_end("image")
        if not isinstance(result, derived_extras.ExtrasResult):
            return
        self._record_post_rip_result(generation, "derived_extras", result)
        if generation != self._rip_generation:
            return
        for line in result.lines():
            log.info("%s", line)
            self._rip_progress.append_log_line(line)

    def _on_tagging_done(self, generation: int, result: object) -> None:
        """Post-rip tagging finished — surface + record it (runs on the GUI thread).

        Why this slot exists (2026-07-31): ``apply_track_tags`` writes a WARNING
        per failed file and returns the successes, and the caller discarded that
        return value. Nothing else looked at it: no signal, no status line, no
        report field. So the failure mode "the disk filled during the metaflac
        pass, so every FLAC shipped untagged" ended with the window saying "Done."
        and a rip report that mentioned tagging nowhere. This makes it visible in
        all three places the project treats as the record — the status line, the
        rip log view, and the JSON report.

        The trust banner is downgraded too. The audio claim it makes ("these bytes
        matched AccurateRip") is still true — untagged FLACs are still bit-perfect
        — but a green ✓ over an album that carries none of its metadata is exactly
        the silent-success this codebase keeps having to fix, and the north star is
        a complete library entry, not just correct bytes.
        """
        if not isinstance(result, TaggingResult):
            return
        # Recorded even when it went fine, so the report can state positively that
        # tagging ran (an absent field is the ambiguity `verification.gates` was
        # invented to remove).
        self._record_post_rip_result(generation, "tagging", result)
        if generation != self._rip_generation:
            return
        if result.error:
            # A whole-pass failure: we cannot say which files got tags.
            message = (
                f"⚠ Tagging FAILED — the tags from the track table could not be "
                f"written ({result.error}). The audio is unaffected; you can tag "
                "the files with Picard."
            )
        elif result.failures:
            names = ", ".join(result.failures)
            message = (
                f"⚠ Tagging FAILED for {len(result.failures)} of "
                f"{result.attempted} file(s): {names}. The audio is unaffected; "
                "see the app log for each failure."
            )
        else:
            message = f"Tagging: {result.tagged} file(s) tagged from the track table."
        if result.ok:
            log.info("%s", message)
        else:
            log.warning("%s", message)
            # Loud: the status line is the one surface a user who walked away will
            # read, and "Done." over an untagged album is a lie of omission.
            self._rip_progress.set_status(message)
            failed_count = len(result.failures) or result.attempted
            self._rip_progress.downgrade_verdict(
                f"tags could not be written to {failed_count} file(s)"
                if failed_count
                else "the tagging step failed"
            )
        self._rip_progress.append_log_line(message)

    # --- Shared post-rip daemon launcher -----------------------------------

    def _launch_post_rip_daemon(
        self,
        compute: Callable[[Callable[[], bool]], object],
        signal: object,
        thread_attr: str,
        gate: str | None = None,
    ) -> threading.Thread:
        """Run a post-rip check on a daemon thread, guarded by the rip generation.

        ``compute`` takes ONE argument — a ``still_current()`` predicate — does the
        off-thread work (a network lookup + FLAC decode, a hash sweep, …) and
        returns its result, or ``None`` to signal "skip, don't emit" (e.g. the
        checksum step when the post-rip work didn't settle in time). If a NEWER rip
        has started since this was launched, the result is dropped; otherwise it's
        delivered via ``signal`` (a queued Qt signal), guarded against a destroyed
        window. The thread is stored on ``self.<thread_attr>`` so tests can join it.

        **Why ``compute`` is handed the predicate rather than just checked after
        it** (2026-08-23, measured). The post-hoc check below stops a stale result
        being *reported*; it does nothing about the work being *done*. On the
        acceptance run the next rip started **2.4 s** after the previous one
        finished, into the same folder (the overwrite guard had missed — a separate
        fix), and for the next ten seconds this rip's FLAC verify, CTDB verify and
        checksum sweep kept reading files the new rip was overwriting. The evidence
        bundle abandoned itself correctly at +0.1 s and said so; these four did
        not, and the FLAC verify logged
        ``flac.verify_failed: 01 - Roxanne.flac: ERROR checking for ID3v2 tag`` at
        ERROR into the user's own diagnostics — a claim that their archival master
        is corrupt, about a file that was simply mid-write. Discarding the result
        afterwards does not unsay that.

        This is `CLAUDE.md`'s *"did I check the preconditions where the thing
        HAPPENS, or where it was scheduled?"* The guard was read at reporting time
        only. The predicate is *passed in* rather than left for each call site to
        remember, for the same reason this launcher exists at all: a new check must
        not be able to omit the guard by not knowing about it.

        TD-2: this is the ONE place the rip-generation staleness guard lives —
        the correctness property that stops a slow verify from album A writing
        its verdict into album B's report/UI. Extracting it means a new post-rip
        check can't accidentally omit the guard by copy-pasting a launcher.

        Daemon + guarded emit (not a QThread) is deliberate: a full-album decode
        can outlast any reasonable ``closeEvent`` wait, and destroying a running
        QThread aborts the app (docs/architecture.md §3.2). The daemon dies with
        the process and never touches a widget except through the queued signal.

        ``compute`` is guarded: an exception escaping it used to kill the daemon
        thread with no signal emitted and nothing recorded, and a dead thread reads
        as "settled" to :meth:`_post_rip_work_settled` — so the library move went
        ahead exactly as if the check had passed. See
        :meth:`_record_post_rip_failure`.
        """
        gen = self._rip_generation  # the album this result belongs to, forever
        # `gate` names the `verification.gates` key this check feeds. Registering
        # it HERE — at the one chokepoint every post-rip check goes through — is
        # what makes "this check was started" a fact rather than a list somebody
        # has to remember to update. A check with no gate (checksums, the library
        # move) simply does not register.
        record = self._post_rip_record()
        if gate is not None and record is not None:
            record.pending.add(gate)
            record.launched.add(gate)

        def still_current() -> bool:
            """False once a newer rip has started. Read from the worker thread;
            an int attribute read is atomic under CPython and a stale-by-one read
            only costs one more unit of work, never a wrong answer."""
            return self._rip_generation == gen

        def runner() -> None:
            try:
                _run()
            finally:
                # Whatever happened — a result, a crash, an opt-out — this check
                # is no longer in flight, so it must leave the pending ledger or
                # the NEXT rip's Start would seal it as superseded. Cleared in a
                # `finally` for the reason `_record_post_rip_failure` exists: a
                # crashed check that stayed "pending" would be indistinguishable
                # from one still working.
                if gate is not None and record is not None:
                    record.pending.discard(gate)
                self._post_rip_step_ended(thread_attr)

        def _run() -> None:
            try:
                result = compute(still_current)
            except Exception as exc:  # noqa: BLE001 — see below
                # A crashed check must not be INDISTINGUISHABLE from a passed one.
                # Two things happen here and both matter: it is logged (so the
                # failure is diagnosable at all), and it is *recorded on the
                # window*, which is what lets the settlement logic — the gate in
                # front of the library move — tell "every check finished" apart
                # from "a check died on its way to finishing". `threading`'s
                # default excepthook logs an escaping exception since v0.5.18, but
                # a log line no code reads cannot change a decision.
                log.exception("post-rip step %s failed", thread_attr)
                self._record_post_rip_failure(
                    thread_attr, f"{type(exc).__name__}: {exc}"
                )
                return
            if result is None:
                return  # the work opted out (e.g. didn't settle) — nothing to emit
            # EMIT UNCONDITIONALLY, carrying the generation. This used to be
            # `if self._rip_generation != gen: return`, whose own comment — "this
            # result is for the old album" — states the reason it was wrong: the
            # old album is exactly who wants it, and since the record refactor it
            # is still addressable. Dropping here is what cost the 2026-09-15 MP3
            # rip a complete, successful post-rip chain that landed 655 ms before
            # the next Start. The slot routes by generation and suppresses only
            # the *UI* text for an album the user is no longer looking at.
            try:
                signal.emit(gen, result)  # type: ignore[attr-defined]
            except RuntimeError:  # window already destroyed — nothing to update
                pass

        thread = threading.Thread(target=runner, daemon=True)
        self._post_rip_step_started(thread_attr)
        setattr(self, thread_attr, thread)
        thread.start()
        return thread

    # --- Whether a step's answer has LANDED, not only whether its thread is over -

    def _post_rip_step_started(self, step: str) -> None:
        """Count a post-rip step as under way (GUI thread, before its thread runs).

        ``step`` is the attribute its thread is kept under.
        """
        self._post_rip_landing[step] = self._post_rip_landing.get(step, 0) + 1
        self._post_rip_step_rip = {
            **self._post_rip_step_rip,
            step: self._rip_generation,
        }

    def _post_rip_step_ended(self, step: str) -> None:
        """Say a step is over (its own thread, as the last thing it does).

        A thread ends a moment before the window hears its answer: the answer is
        queued, and the window may be busy. A poll that asked only the thread could
        therefore pack or move an album between the two (TASKS R455): the library
        move had ended and the record still named the folder it left. This signal is
        queued behind the answer, from the same thread to the same window, so Qt
        delivers it after, and by then the answer has been dealt with.
        """
        try:
            self.post_rip_step_landed.emit(step)
        except RuntimeError:  # the window is gone, and with it whoever would ask
            pass

    def _on_post_rip_step_landed(self, step: str) -> None:
        """A step's answer has been dealt with (GUI thread, queued)."""
        left = self._post_rip_landing[step] = max(
            0, self._post_rip_landing.get(step, 0) - 1
        )
        if step == "_ctdb_thread" and not left:
            self._give_up_without_an_answer()  # a repair it counted on (R477)
        # The report's write waits a moment, for the answers of other steps to go in
        # with it. The last one has landed: written now (TASKS R512).
        if self._rip_report_timer.isActive() and not (
            getattr(self, "_ctdb_repair_busy", False)
            or any(self._post_rip_step_busy(name) for name in _POST_RIP_STEPS)
        ):
            self._flush_rip_report()

    def _post_rip_step_busy(self, step: str) -> bool:
        """True while a step's thread runs or its answer has not landed."""
        thread = getattr(self, step, None)
        if thread is not None and thread.is_alive():
            return True
        return self._post_rip_landing.get(step, 0) > 0

    def _record_post_rip_failure(self, step: str, detail: str) -> None:
        """Record that a post-rip daemon died instead of producing a result.

        Called from the failing daemon thread, so it must touch no widget — it only
        writes a plain dict, which the GUI thread reads later (in
        :meth:`_poll_library_move`). ``step`` is the thread attribute the check was
        stored under (``"_ctdb_thread"``, ``"_checksums_thread"``, …), which is the
        one name that identifies the check uniquely.

        The dict is created on first failure rather than in ``__init__`` because
        the failure path is (and should stay) rare; the lock is there because two
        checks can die in the same instant and a lost record defeats the purpose.
        """
        with _POST_RIP_FAILURE_LOCK:
            failures: dict[str, str] | None = getattr(self, "_post_rip_failures", None)
            if failures is None:
                failures = {}
                self._post_rip_failures = failures
            failures[step] = detail

    # --- The one file to send (evidence bundle) -----------------------------

    #: How long to wait for post-rip work to settle before archiving anyway.
    #: Generous, because a 14-track transcode plus hashing is minutes of work;
    #: bounded, because an unbounded wait on a wedged step would leave the bundle
    #: permanently unwritten — and the rip it describes is already over, so a late
    #: bundle beats no bundle. The manifest records which of the two happened, and
    #: names the steps that were still alive when it gave up.
    _BUNDLE_POST_RIP_WAIT_S: Final[float] = 900.0

    def _arm_evidence_bundle(self, success: bool, log_path: str) -> None:
        """Snapshot this rip and queue its single-file report bundle.

        **Why it exists.** Maintainer, 2026-08-19: *"why make me bundle it into
        one compressed file? … this should be on a successful rip, a partial, a
        canceled, a failed, etc. so i only need to upload 1 file here."* Every
        manual step in a reporting procedure is a thing the software should have
        done — the same rule that produced `--rig-session`, applied to the
        ordinary rip that had never had it.

        **Why off-thread.** It gzips the app log, which is routinely megabytes
        (4.4 MB in one uploaded session) plus its rotations. That is not a
        few-milliseconds operation, and the GUI-thread rule has no exception for
        "it is usually fast" (`CLAUDE.md`). A plain daemon thread, not a
        ``QThread``: it owns no Qt object, it guards its own emit, and it adds no
        ``closeEvent`` teardown obligation — the same pattern the cover-art and
        post-rip workers already use.

        **Why it waits, and why the FIRST version of this waited for the wrong
        thing (fixed 0.6.18, found on the rig).** v0.6.17 joined a single handle,
        ``_post_rip_thread`` — tagging/cover-art/transcode — and then wrote
        ``waited for post-rip: yes — post-rip processing finished first`` into the
        manifest. But CTDB verify, the FLAC encode-verify, the derived-format
        verify and the checksums are five *separate* daemons that all block on
        that same handle, so they *start* at the instant the bundle thread woke.
        Their results then cross three further deferrals: a queued signal to the
        GUI thread, ``_schedule_rip_report_write``'s 750 ms debounce, and the
        report writer thread.

        Measured on the maintainer's rig (2026-08-19): bundle sealed at
        ``22:20:02.314``, FLAC verify finished ``22:20:02.680``, CTDB verdict
        ``22:20:03.106``. The archived report carried ``checksums: null``,
        ``ctdb: null``, ``audio_md5: null`` — the exact fidelity evidence a rip
        report exists to hold — under a manifest line asserting the pipeline had
        finished. Every field true, the sentence false; the same shape as a
        dependency dialog reporting ``0 missing`` about a build it never checked.

        So this no longer joins anything itself. It **arms** a settlement poll on
        the GUI thread and returns; ``_poll_evidence_bundle`` waits for
        :meth:`_post_rip_work_settled` — the predicate that already enumerates all
        six threads *and* the debounced report timer, and which the library move
        has always used — then flushes the report and launches the daemon. One
        predicate, two callers, rather than a second opinion about what "settled"
        means (`CLAUDE.md`: two surfaces answering one question by different keys
        will disagree).
        """
        from platterpus import __version__, diagnostics_record, record_fate

        # Everything Qt-touching is read HERE, on the GUI thread. The daemon
        # below closes over plain values only — a worker that reaches back into a
        # widget is the bug this codebase has fixed before (BUG-1).
        log_file = Path(log_path) if log_path else None
        album_dir = log_file.parent if log_file is not None else None
        cancelled = bool(self._rip_cancelled)
        # `_last_rip_log` is cleared at the START of every rip (see
        # `_begin_rip`), precisely so a late-finishing check cannot grade this
        # rip against the previous one's log. That reset is what makes `None`
        # here mean "this rip produced no parsed log", not "we forgot to look".
        rip_log = self._last_rip_log
        parsed_a_log = rip_log is not None
        tracks_done = len(getattr(rip_log, "tracks", []) or [])
        disc_tracks = int(getattr(self, "_current_num_tracks", 0) or 0)
        # **The denominator is what the USER ASKED FOR, not what the disc holds.**
        # v0.6.17 compared against the disc's track count, so a deliberate
        # single-track selection came out as `partial` — the maintainer's rig
        # labelled a rip its own UI called *"Done — all 1 tracks ripped cleanly,
        # no read errors. AccurateRip: all 1 verified"* as a partial rip, in the
        # manifest, on the same rip (2026-08-19). `only_tracks` is empty when the
        # whole disc is selected, which is why the fallback is the disc total.
        requested = getattr(self._active_rip_params, "only_tracks", ()) or ()
        expected = len(requested) or disc_tracks
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        app_version = __version__
        generation = self._rip_generation

        # The label, and — beside it — the fields it was computed from. A label
        # can be wrong; the fields are what a reader can re-derive from, which is
        # the same reason the report keeps raw counts next to its verdict.
        #
        # **Tri-state, as everywhere else in this project.** `_finish_rip` is
        # wrapped in a try/except, so it can raise before it ever parses the
        # ripper's log — and this hook still runs, from the `finally`. Without
        # the middle case that rip is labelled "success" on the strength of an
        # exit code alone, with `tracks in log 0` sitting in the facts block
        # contradicting it. Every field true, the sentence false. A rip whose log
        # we never read is not a success and not a failure; it is not determined,
        # and that is a real answer.
        if cancelled:
            outcome = "cancelled"
        elif not parsed_a_log:
            outcome = "not determined (no ripper log was parsed)"
        elif success and expected and tracks_done < expected:
            outcome = "partial"
        elif success:
            outcome = "success"
        else:
            outcome = "failed"

        try:
            from platterpus.ui.dialogs.diagnostics_dialog import build_diagnostics_text

            diagnostics = build_diagnostics_text()
        except Exception as exc:  # noqa: BLE001 — the bundle must survive this
            log.exception("could not render diagnostics for the bundle")
            diagnostics = f"(diagnostics could not be rendered: {exc!r})"

        records = tuple(getattr(self._rip_worker, "diagnostics_records", ()))
        console = getattr(self, "_script_console", None)
        runner = console.runner if console is not None else None
        scripted = getattr(self, "_acceptance_layout", None) is not None or (
            runner is not None and runner.running
        )
        self._pending_evidence_bundle = _PendingBundle(
            records_to_file=() if scripted else records,
            stamp=stamp,
            app_version=app_version,
            outcome=outcome,
            album_dir=album_dir,
            diagnostics=diagnostics,
            generation=generation,
            deadline=_monotonic() + self._BUNDLE_POST_RIP_WAIT_S,
            # Read from the worker here, before `finally` drops it. The records are
            # in the rips root, which the bundle does not walk, so they go by name;
            # and so does the report of a rip that wrote no log (TASKS R403).
            diagnostics_files=diagnostics_record.bundle_members(records)
            | rip_failure_evidence.failure_report_member(
                getattr(self, "_rip_failure_report", None)
            ),
            facts={
                # The ALBUM pass's, which `success` describes; the securing
                # pass's beside it (schema v31, `rip_pass_exit`).
                "album pass exit ok": str(success),
                "securing pass exit": securing_fact(
                    bool(getattr(self._rip_worker, "securing_pass_started", False)),
                    getattr(self._rip_worker, "securing_pass_exit_code", None),
                ),
                # The securing pass's record is copied out of its temp folder
                # into the rips root, or is named missing here with why (R9).
                "securing pass -j record": record_fate.describe_fate(
                    getattr(self._rip_worker, "securing_pass_record", None)
                ),
                "cancel requested": str(cancelled),
                "cancelled by": cancel_cause.who(self._rip_cancel_cause)
                if cancelled
                else "(not cancelled)",
                "ripper log parsed": str(parsed_a_log),
                "tracks in log": str(tracks_done),
                "tracks requested": str(expected) if expected else "(unknown)",
                "tracks on disc": str(disc_tracks) if disc_tracks else "(unknown)",
                "ripper log path": log_path or "(none written)",
            },
        )
        self._evidence_bundle_timer.start()

    def _drop_pending_evidence_bundle(self) -> None:
        """At close: stop the bundle's wait, and say in the log whose it was (R403)."""
        self._evidence_bundle_timer.stop()
        rip_failure_evidence.note_dropped_bundle(self._pending_evidence_bundle)
        self._pending_evidence_bundle = None

    def _poll_evidence_bundle(self) -> None:
        """Settlement-poll slot: build the bundle once every check has landed.

        Runs on the GUI thread every 500 ms while a bundle is queued — the same
        shape as :meth:`_poll_library_move`, and gated on the same predicate, so
        the two cannot disagree about what "post-rip is finished" means.

        Three exits, and each one is recorded rather than inferred:

        * **settled** — everything finished; flush the debounced report so the
          archive gets the FINAL revision, then build.
        * **deadline** — a step is wedged. Build anyway and name the steps that
          were still alive, because a late bundle beats no bundle and a silent
          early bundle is what this replaced.
        * **superseded** — a newer rip started, so this snapshot describes a
          folder the new rip is already writing into. Drop it; the new rip arms
          its own. (Same generation guard as the library move.)
        """
        pending = self._pending_evidence_bundle
        if pending is None:
            self._evidence_bundle_timer.stop()
            return
        if pending.generation != self._rip_generation:
            self._pending_evidence_bundle = None
            self._evidence_bundle_timer.stop()
            log.info("report bundle abandoned: a newer rip started")
            return

        settled = self._album_folder_settled()
        expired = _monotonic() >= pending.deadline
        if not settled and not expired:
            return  # keep polling

        self._pending_evidence_bundle = None
        self._evidence_bundle_timer.stop()
        if settled:
            # **"had finished" only. The flush has NOT happened yet** — it is five
            # lines below — and this sentence used to claim it had.
            #
            # The fork found the consequence in our own 2026-09-19 bundle (round 23
            # lap 1 §H1): the stamp reads twelve seconds BEFORE the `generated_at`
            # of the report it bundles. So the archive asserted a state that came
            # into being after it was written, about a revision of the report that
            # did not exist yet.
            #
            # It is the shape their own §0.3 is built on, arriving in our tooling:
            # *no line printed at time T can report a fact that comes into being at
            # T+1.* Their per-track line claimed an encode that had not been joined;
            # ours claimed a flush that had not been called. The flush's outcome is
            # appended below, from what actually happened.
            waited = "yes — every post-rip check had finished"
        else:
            waited = (
                f"NO — gave up after {self._BUNDLE_POST_RIP_WAIT_S:.0f}s. Still "
                f"running: {self._post_rip_still_running() or '(the report write)'}. "
                "Results from those steps are absent from the report in this archive."
            )
        crashed = self._post_rip_failure_summary()
        if crashed:
            waited += f" A post-rip check DIED rather than finishing: {crashed}."
        # Flush the debounced report so the archive carries the final revision
        # rather than the one written before any verification landed.
        try:
            self._flush_rip_report()
        except Exception:  # noqa: BLE001 — the bundle must survive this
            log.exception("could not flush the rip report before bundling")
            waited += " The final report write could not be flushed."
        else:
            # Stated here, after the act, rather than predicted above. The symmetry
            # is the point: both outcomes of the flush are now reported from the
            # same place, so neither can be asserted before it is known.
            waited += " The report was then flushed, so the archived revision is"
            waited += " the final one."
        facts = dict(pending.facts)
        facts["waited for post-rip"] = waited
        # **READ THE ALBUM'S CURRENT HOME, NOT THE ONE IT HAD AT FINISH.** The
        # auto-move-to-library step relocates the whole folder, and it is gated on
        # the same predicate this poll is, so on a configured library the two fire
        # in the same 500 ms tick — undefined order. `_on_library_moved` is the
        # code that already answers "where is it now" (it repoints
        # `_last_rip_log_file` for the View log / Open folder buttons), so this
        # asks that rather than keeping a second, older answer. `CLAUDE.md`: two
        # surfaces answering one question by different keys will disagree.
        pending = self._album_dir_at_bundle_time(pending, facts)
        self._launch_evidence_bundle(pending, facts)

    def _album_folder_settled(self) -> bool:
        """True when nothing is still touching *or moving* the album folder.

        :meth:`_post_rip_work_settled` answers "have the post-rip checks
        finished", which is the gate the library move waits on — so it is
        deliberately True at the instant the move is armed and again while the
        move's own daemon is running. The bundle needs the stronger claim: the
        folder it is about to read has stopped changing *location*.

        Without this the two polls share a predicate and a 500 ms cadence, so on
        any machine with a library folder configured they fire in the same tick in
        an order Qt does not define — and the bundle's reader would race a
        `shutil.move` of the directory it is walking. The failure would be a
        bundle silently missing the album's log, report and cue: no exception, no
        manifest line, just fewer files. That is the shape this whole change
        exists to stop, so it gets closed here rather than left to timer order.
        """
        if not self._post_rip_work_settled():
            return False
        if self._pending_library_move is not None:
            return False
        return not self._post_rip_step_busy("_library_move_thread")

    def _album_dir_at_bundle_time(
        self, pending: _PendingBundle, facts: dict[str, str]
    ) -> _PendingBundle:
        """Re-resolve the album folder just before the archive is built.

        Returns ``pending`` unchanged unless the folder has moved, in which case
        it returns a copy pointing at the new home **and records both paths in the
        facts** — a bundle that quietly read a different directory than the one
        its manifest names is exactly the "every field true, the sentence false"
        failure this method exists to prevent.
        """
        current = self._last_rip_log_file
        if current is None:
            return pending
        new_dir = current.parent
        if pending.album_dir is None or new_dir == pending.album_dir:
            return pending
        facts["album folder moved after the rip"] = (
            f"{pending.album_dir} → {new_dir} (filed in your library; the bundle "
            "read the new location)"
        )
        return replace(pending, album_dir=new_dir)

    def _post_rip_still_running(self) -> str:
        """:meth:`_post_rip_steps_running`, comma-joined for a log line."""
        return ", ".join(self._post_rip_steps_running())

    def _record_post_rip_cut_short(self) -> str:
        """The unattended quit is giving up: say so in the album's report FIRST.

        Returns what was still running, comma-joined, for the give-up log line.

        Before this the process ended with checks outstanding and the
        ``.platterpus.json`` read complete — ``"No errors occurred"``,
        ``completeness.complete: true``, ``cover_art: null`` (TASKS.md P2 #5). The
        record is sealed (:meth:`PostRipRecord.seal_cut_short`) and the report is
        written with a bounded wait, the same one ``closeEvent`` makes, because
        the next thing that happens is ``app.quit()``. Bounded, on an unattended
        exit path: nobody is clicking, and a wedged disk costs 5 s, not a hang.
        """
        steps = tuple(self._post_rip_steps_running())
        record = self._post_rip_record()
        if record is not None and record.log_file is not None:
            gates = record.seal_cut_short(steps)
            log.warning(
                "unattended quit: recording post-rip verification as cut short "
                "in the report (steps: %s; checks: %s)",
                ", ".join(record.cut_short_steps) or "none",
                ", ".join(sorted(gates)) or "none",
            )
            self._flush_rip_report(wait=True)
        return ", ".join(steps)

    def _post_rip_steps_running(self) -> list[str]:
        """Names of the post-rip steps still running, or not yet heard from.

        Derived from the same list :meth:`_post_rip_work_settled` walks,
        so the manifest can say *which* step it gave up on instead of "something".
        A bound that cannot say what it hit is a bound nobody can act on.
        """
        alive: list[str] = []
        for attr in (
            *_POST_RIP_STEPS,
            # Not in `_post_rip_work_settled`'s list — the move is *launched*
            # after that predicate goes True — but it IS one of the things
            # `_album_folder_settled` waits for, so a bound that hit the move must
            # be able to say so.
            "_library_move_thread",
        ):
            if self._post_rip_step_busy(attr):
                alive.append(attr.strip("_").removesuffix("_thread"))
        # A QThread worker, not a daemon, so it is asked by its own flag: the same
        # one `_post_rip_work_settled` reads, so the two cannot disagree.
        if getattr(self, "_ctdb_repair_busy", False):
            alive.append("ctdb_repair")
        if self._pending_library_move is not None:
            alive.append("library move (queued)")
        return alive

    def _launch_evidence_bundle(
        self, pending: _PendingBundle, facts: dict[str, str]
    ) -> None:
        """Build the archive on a daemon thread. Every Qt read already happened.

        Off-thread because it gzips the app log and its rotations — routinely tens
        of megabytes — and the GUI-thread rule has no exception for "usually
        fast". A plain daemon rather than a ``QThread``: it owns no Qt object and
        guards its own emit, so it adds no ``closeEvent`` teardown obligation.
        """
        from platterpus import evidence_bundle, log_copies, rip_records_folder
        from platterpus.paths import LOG_DIR, SEND_DIR

        album_dir = pending.album_dir
        stamp = pending.stamp
        app_version = pending.app_version
        outcome = pending.outcome
        diagnostics = pending.diagnostics
        diagnostics_files = dict(pending.diagnostics_files)
        # THE ONE FOLDER OF FILES TO SEND (the owner, 2026-12-05, TASKS R270):
        # every report bundle goes there, beside every test bundle. Only while a
        # test session runs does it stay among that session's working files
        # (`test_session.SessionLayout.rip_bundles`): the test bundle carries the
        # same, and a Full acceptance run's sixty-odd report bundles would bury
        # the one file to send. Read on the GUI thread, before the daemon starts,
        # because the session can end meanwhile.
        session = getattr(self, "_acceptance_layout", None)
        dest_dir = getattr(session, "rip_bundles", None) or SEND_DIR

        def work() -> None:
            result = evidence_bundle.build_bundle(
                dest_dir=dest_dir,
                stamp=stamp,
                app_version=app_version,
                outcome=outcome,
                facts=facts,
                album_dir=album_dir,
                log_dir=LOG_DIR,
                extra_text={"diagnostics.txt": diagnostics},
                files=diagnostics_files,
            )
            if not result.error:  # the bundle has them: out of the music folder
                rip_records_folder.file_away(pending.records_to_file)
            log_copies.refresh()
            try:
                self.evidence_bundle_done.emit(result)
            except RuntimeError:  # window destroyed while we worked
                pass

        threading.Thread(target=work, daemon=True).start()

    def _on_evidence_bundle_done(self, result: object) -> None:
        """The bundle thread finished — runs on the GUI thread.

        A failure is reported, not swallowed: the button stays disabled (a button
        that opens nothing is the silent no-op this codebase keeps finding) and
        the reason reaches the rip log view, where the user is already looking.
        """
        path = getattr(result, "path", None)
        error = getattr(result, "error", "")
        self._rip_progress.set_bundle_path(path if not error else None)
        if error:
            self._rip_progress.append_log_line(
                f"⚠ Could not build the single-file report bundle: {error}"
            )
            return
        if path is not None:
            from platterpus.bundle_integrity import bundle_summary
            from platterpus.help_content import WHERE_TO_SEND
            from platterpus.paths import SEND_DIR

            # The folder is named with the file, the same way every route names
            # it (TASKS R270), so the person never has to look for it, and then
            # where it goes (R294). Inside a test run the report bundle is a
            # working file of the run, and the line says the test bundle is the
            # one to send instead.
            what_to_send = (
                "This is the one file to send if you are reporting a problem. It "
                f"is in {path.parent}; Help → Report a problem → Open the folder of files to send "
                f"opens that folder at any time. {WHERE_TO_SEND}"
                if path.parent == SEND_DIR
                else "This rip is part of a test run, whose test bundle carries "
                "the same: send that one when the run ends."
            )
            self._rip_progress.append_log_line(
                f"ⓘ Report bundle written — {path} ({bundle_summary(result)}). "
                f"{what_to_send}"
            )

    # --- Post-rip CTDB verify (opt-in, KDD-14 Phase 1) ----------------------

    def _start_ctdb_verify(
        self, rip_dir: Path, wait_for: threading.Thread | None
    ) -> None:
        """Verify the just-finished rip against CTDB on a daemon thread.

        The lookup (network) and the local FLAC decode (a `flac` subprocess per
        track) must not run on the GUI thread. ``wait_for`` is the post-rip
        metaflac thread (or None): we join it first so we never decode a FLAC
        mid-rewrite. The verdict is reported via ``ctdb_verify_done`` (queued to
        the GUI thread). Threading/generation guard: see
        :meth:`_launch_post_rip_daemon`.
        """
        log.info("starting CTDB verify for %s", rip_dir)
        self._rip_progress.set_ctdb_status("Verifying against CTDB…")
        # What the worker needs to tell a whole disc from a partial rip, read NOW
        # on the GUI thread: the lambda runs later on a daemon thread, and by then
        # `_last_rip_log` / `_current_num_tracks` can belong to the next rip. The
        # log's own `Rip completed: … N of M` footer is the primary witness; the
        # probe's `Disc tracks:` count only covers a build that prints no footer.
        rip_log = self._last_rip_log
        disc_tracks_hint = int(getattr(self, "_current_num_tracks", 0) or 0) or None
        generation = self._rip_generation
        # Its time left, from the tracks decoded over the time since the first
        # (TASKS R263): the decoder is counted, on this daemon, as it finishes each.
        counter = WorkCounter("CTDB check")
        self._work_begin("ctdb", counter)

        def compute(still_current: Callable[[], bool]) -> object:
            counter.set_total(
                len(rip_files.rip_master_files(rip_dir, rip_log=rip_log).files)
            )
            result = verify_rip_dir(
                self._ctdb_client,
                rip_dir,
                rip_log=rip_log,
                disc_tracks_hint=disc_tracks_hint,
                decoder=counter.counting(decode_flac_to_pcm),
                wait_for=wait_for,
                still_current=still_current,
            )
            # HOLD THE LIBRARY MOVE before this result is emitted, when a repair
            # may follow it (TASKS R133). Set here, on this daemon, because the
            # settlement poll would otherwise see every check finished in the gap
            # between this thread ending and `_on_ctdb_verified` running.
            if result is not None:
                self._arm_ctdb_repair(generation, result)
            return result

        self._launch_post_rip_daemon(
            compute=compute,
            signal=self.ctdb_verify_done,
            thread_attr="_ctdb_thread",
            gate="ctdb",
        )

    def _on_ctdb_verified(self, generation: int, result: object) -> None:
        """CTDB verify finished — render the verdict under the AR table.

        Its time-left line goes first (TASKS R263), whatever the result.

        Runs on the GUI thread (ctdb_verify_done is queued there). `result` is
        a ctdb.verify.CtdbVerifyResult; rip_progress labels an unvalidated
        match "experimental" (KDD-16).
        """
        if generation == self._rip_generation:  # the pane may show a newer rip (R477)
            self._work_end("ctdb")
            self._rip_progress.set_ctdb_result(result)  # type: ignore[arg-type]
        verdict = getattr(getattr(result, "verdict", None), "value", "?")
        log.info("CTDB verify verdict: %s", verdict)
        # The EAC-layout log first, so the report write below embeds the copy
        # whose Proof: rows name CTDB (TASKS R51). The READ's verdict: a repair
        # that follows renders it once more when it lands, keeping every row of
        # the read and adding the repair in its tracks' Record: rows (G3,
        # `CtdbRepairMixin._land_ctdb_repair`); the ripper's own log is never
        # touched (KDD-24).
        self._rewrite_eac_log_with_ctdb(generation, result)
        # The automatic CTDB repair (TASKS R133) decides here. When it starts, it
        # records this verdict itself once it lands, with the repair beside it, so
        # the report's CTDB gate stays pending while the files may still change.
        routed = self._route_ctdb_result(generation, result)
        if routed is None:
            return
        # Record + schedule a (debounced) re-write so the report picks up the
        # CTDB verdict alongside whatever else has finished.
        self._record_post_rip_result(generation, "ctdb", routed)

    def _rewrite_eac_log_with_ctdb(self, generation: int, result: object) -> None:
        """Write this album's EAC-layout log again, naming CTDB in its Proof: rows.

        TASKS R51: the log is written when the rip finishes and CTDB answers
        later, so a track whose only proof is CTDB per track read ``Proof: none``
        in the log while the report said CTDB. Rendered from the inputs the first
        write kept on the album's record (:class:`EacLogRender`), so a late
        answer still describes its own album, and written to that record's
        folder, which follows a library move. Only over a log the first write
        made, never into a folder a newer rip has claimed, and only when the
        text changed: a disc AccurateRip holds renders the same either way.

        Called twice when CTDB repairs the album: when CTDB answers, and when the
        repair lands with ``result.repair`` set (G3, 2026-11-11), so each repaired
        track's ``Record:`` row and status line say it was repaired. Every row of
        the read stays as it was (the same ``RipLog``, rendered the same way):
        what the log is the record of does not change, and the file on disk is
        no longer left described only by a read it does not hold.

        On the GUI thread, like the first write: one render and one small file.
        Never raises; a companion log is a courtesy, never load-bearing.
        """
        record = self._post_rip_records.get(generation)
        render = record.eac_log if record is not None else None
        if record is None or render is None or record.log_file is None:
            return
        if self._folder_reclaimed_by_a_newer_rip(record):
            return
        target = record.log_file.with_name(eac_log_name(record.log_file.name))
        try:
            text, _defused = render.render(
                ctdb_result=result, kernel_link=record.kernel_link
            )
            if not target.is_file() or target.read_text(encoding="utf-8") == text:
                return
            target.write_text(text, encoding="utf-8")
            log.info("rewrote the EAC-layout log with CTDB's answer: %s", target)
        except (OSError, ValueError):
            log.warning(
                "could not rewrite the EAC-layout log %s", target, exc_info=True
            )

    # --- Re-rip comparison ("you've ripped this disc before") ---------------

    def _start_rip_comparison(self, log_file: Path) -> None:
        """Compare this rip against a prior rip of the same disc, off-thread.

        Scans the configured output library for a ``.platterpus.json`` with the
        same disc identity as the rip that just finished; if one is found, builds
        the track-by-track comparison and surfaces it via ``rip_comparison_done``
        (queued to the GUI thread). Returns nothing to emit — so no banner — when
        there's no prior rip (the common case) or the reports can't be read.

        The scan is filesystem I/O over the whole library, so it runs on a daemon
        (never the GUI thread), guarded by the rip generation like every other
        post-rip check (see :meth:`_launch_post_rip_daemon`). Best-effort: the
        pure ``rip_compare`` helpers never raise.
        """
        from platterpus import rip_compare, rip_report

        report_path = rip_report.report_path_for(log_file)
        output_root = Path(self._config.output_dir)
        # With auto-move on, prior rips live in the LIBRARY folder, not the
        # output workspace — scan it too (snapshotted here, on the GUI thread).
        library_text = (self._config.library_dir or "").strip()
        extra_roots = (Path(library_text),) if library_text else ()

        def compute(still_current: Callable[[], bool]) -> object:
            # WAIT FOR THE REPORT WRITE TO LAND BEFORE READING IT.
            #
            # `_write_rip_report` above SUBMITS the write to the report-writer
            # thread and returns; it does not perform it. So the caller's
            # ordering —
            #
            #     self._write_rip_report(rip_log, log_file)
            #     if success: self._start_rip_comparison(log_file)
            #
            # requests the write before the comparison but does not complete it,
            # and this function then read the PREVIOUS revision off disk: the
            # mid-rip snapshot, whose `outcome.status` is still `in_progress`.
            #
            # Measured on the rig, 2026-08-21: a rip that finished at 21:46:36.080
            # with `success=True` produced the banner *"this rip never finished —
            # its report is an unfinalised mid-rip snapshot"* at 21:46:36.153, 73 ms
            # later. The report on disk afterwards says `status: 'success'`, so the
            # contradiction proves the read happened before the write. That phrase
            # is `_stopped_phrase(OUTCOME_IN_PROGRESS)` — a false "never finished"
            # claim about a completed, AccurateRip-verified rip, in a banner a user
            # reads.
            #
            # This is `docs/testing.md` §5.ap: asking for a thing is not having it.
            # Blocking is safe HERE and only here — `compute` runs on the post-rip
            # daemon thread (`_launch_post_rip_daemon`), never the GUI thread.
            if not report_writer.writer().flush():
                # Tri-state: the writer did not go idle, so we do not know which
                # revision is on disk. Show NO banner rather than a possibly false
                # one — an absent comparison is honest, a wrong one is not.
                log.warning(
                    "re-rip comparison skipped: the rip report was still being "
                    "written, so any comparison would be against a stale revision"
                )
                return None
            current = rip_compare.load_report(report_path)
            if current is None or not current.get("tracks"):
                return None  # nothing to compare against
            prior = rip_compare.find_prior_report(
                report_path,
                output_root,
                current_report=current,
                extra_roots=extra_roots,
            )
            if prior is None:
                return None  # no earlier rip of this disc → no banner
            other = rip_compare.load_report(prior)
            if other is None:
                return None
            # `other` is the earlier rip (A); `current` is this one (B).
            return rip_compare.compare_reports(
                other,
                current,
                label_a=rip_compare.report_label(other, fallback=str(prior)),
                label_b=rip_compare.report_label(current, fallback=str(report_path)),
            )

        self._launch_post_rip_daemon(
            compute=compute,
            signal=self.rip_comparison_done,
            thread_attr="_comparison_thread",
        )

    def _on_rip_comparison_done(self, generation: int, comparison: object) -> None:
        """Render the re-rip comparison banner (queued to the GUI thread).

        The banner describes the disc on screen, so a comparison that lands after
        the next Start is logged and not shown — unlike a verification result,
        there is nothing to file against the old album: the banner IS the output.
        """
        log.info("re-rip comparison: %s", getattr(comparison, "summary", ""))
        if generation != self._rip_generation:
            return
        self._rip_progress.set_comparison(comparison)

    # --- Auto-move finished rips to the library ------------------------------

    def _maybe_schedule_library_move(
        self, rip_dir: Path, params: RipParameters
    ) -> None:
        """Arm the library move for a just-finished successful rip.

        The move itself must wait for every post-rip worker (tag/cover/
        transcode, the verification suite, checksums, the comparison scan) and
        the debounced report write — moving the folder under a live verify
        would hand it a vanished path mid-decode. So this only records the
        intent and starts the settlement poll; :meth:`_poll_library_move` fires
        the actual move once everything has wound down. No-op when the feature
        is off (empty ``library_dir``).
        """
        library_text = (self._config.library_dir or "").strip()
        if not library_text:
            return
        # Only ever move a real per-album folder. When no rip log was found,
        # the caller's rip_dir FELL BACK to the output root — "moving" that
        # would relocate the user's whole workspace into the library. Refuse.
        try:
            is_output_root = (
                Path(rip_dir).resolve() == Path(params.output_dir).resolve()
            )
        except OSError:
            is_output_root = rip_dir == params.output_dir
        if is_output_root:
            log.warning(
                "library move skipped: the album folder could not be identified "
                "(no rip log), so there is nothing safe to move"
            )
            return
        self._pending_library_move = (
            Path(rip_dir),
            Path(library_text),
            self._rip_generation,
        )
        self._library_move_timer.start()

    def _post_rip_work_settled(self) -> bool:
        """True when every post-rip step is over, heard from, and written down.

        The settlement gate for the library move: every step the finish handler
        may have started (:data:`_POST_RIP_STEPS`), its answer landed on this
        thread (:meth:`_post_rip_step_ended`), and the debounced report timer.

        Deliberately answers "is anything still touching the files?", NOT "did
        every check pass" — a check that *crashed* is finished, and blocking the
        move on it would strand the album in the workspace forever. What the crash
        must not do is pass unmentioned, so the caller reads
        :meth:`_post_rip_failure_summary` before it moves anything.
        """
        if any(self._post_rip_step_busy(step) for step in _POST_RIP_STEPS):
            return False
        # The automatic CTDB repair REWRITES the album's files (TASKS R133): from
        # the moment one may start until its re-runs are launched, nothing settles.
        if getattr(self, "_ctdb_repair_busy", False):
            return False
        return not self._rip_report_timer.isActive()

    def _post_rip_failure_summary(self) -> str:
        """One line naming every post-rip check that died, or ``""`` if none did.

        The readable half of :meth:`_record_post_rip_failure`: it turns the
        ``{thread attribute: error}`` record into something a human can act on. The
        leading ``_`` and trailing ``_thread`` are stripped because the attribute
        name is an implementation detail — "ctdb", "checksums" is what the user
        recognises.
        """
        failures: dict[str, str] = getattr(self, "_post_rip_failures", {}) or {}
        if not failures:
            return ""
        named = ", ".join(
            f"{attr.strip('_').removesuffix('_thread')} ({detail})"
            for attr, detail in sorted(failures.items())
        )
        return named

    def _poll_library_move(self) -> None:
        """Settlement-poll slot: fire the armed library move once it's safe.

        Runs on the GUI thread every 500ms while a move is pending. Abandons
        the move if a newer rip has started (its folder stays in the output
        directory — moving it then would race the new rip's post-rip state);
        otherwise waits for :meth:`_post_rip_work_settled`, flushes the report
        (so the finished JSON travels WITH the folder), and hands the actual
        filesystem move to a daemon thread via the shared generation-guarded
        launcher.

        A post-rip check that CRASHED still lets the move proceed — the audio is
        fine and stranding it in the workspace would be the worse outcome — but it
        is announced first. Before this, a crashed daemon was indistinguishable
        from a passed one here, so the album was filed away with the user having
        been told nothing at all (see :meth:`_record_post_rip_failure`).
        """
        pending = self._pending_library_move
        if pending is None:
            self._library_move_timer.stop()
            return
        rip_dir, library, generation = pending
        if generation != self._rip_generation:
            self._pending_library_move = None
            self._library_move_timer.stop()
            log.info("library move of %s abandoned: a newer rip started", rip_dir)
            return
        if not self._post_rip_work_settled():
            return  # keep polling
        self._pending_library_move = None
        self._library_move_timer.stop()
        crashed = self._post_rip_failure_summary()
        if crashed:
            message = (
                "⚠ A post-rip check did not finish, so its result is missing from "
                f"this rip's record: {crashed}. Filing the rip anyway — the audio "
                "itself is unaffected."
            )
            log.warning("%s", message)
            self._rip_progress.append_log_line(message)
        # The debounced report write targets the CURRENT path — flush it now so
        # the complete report moves with the folder instead of being written
        # into a folder that no longer exists.
        self._flush_rip_report()
        self._rip_progress.append_log_line(
            f"Filing the rip in your library: {library} …"
        )
        from platterpus import library_move

        self._launch_post_rip_daemon(
            # The move already has its own generation check, at the timer that
            # schedules it, so it ignores the predicate.
            compute=lambda _still_current: library_move.move_album_folder(
                rip_dir, library, stop=self._library_move_stop.is_set
            ),
            signal=self.library_move_done,
            thread_attr="_library_move_thread",
        )

    def _on_library_moved(self, generation: int, result: object) -> None:
        """The library move finished (queued to the GUI thread).

        On success, repoint everything that references the album's old home —
        the View log / View report / Open rip folder buttons and the cached
        report path (so any defensive late report write lands in the folder's
        NEW location, never resurrects the old one). On failure the rip simply
        stays in the output directory: the rip itself already succeeded, so
        this reports, it never alarms.

        ``generation`` names the album that moved. Its record's ``log_file`` is
        repointed unconditionally — a late report write for that album must land
        in the folder's new home whether or not the user is still looking at it —
        while the buttons and status line, which describe the disc on screen, are
        only touched when it is still that album's.
        """
        message = str(getattr(result, "message", ""))
        destination = getattr(result, "destination", None)
        if not bool(getattr(result, "ok", False)) or destination is None:
            log.warning("library move failed: %s", message)
            self._rip_progress.append_log_line(
                f"⚠ Library move failed — the rip stayed in the output folder "
                f"({message})."
            )
            return
        new_dir = Path(destination)
        record = self._post_rip_record(generation)
        if record is not None and record.log_file is not None:
            record.log_file = new_dir / record.log_file.name
        if generation != self._rip_generation:
            log.info("library move complete for an earlier album: %s", new_dir)
            return
        if self._last_rip_log_file is not None:
            new_log = new_dir / self._last_rip_log_file.name
            self._last_rip_log_file = new_log
            self._rip_progress.set_log_path(new_log)
        self._rip_progress.append_log_line(f"✓ Rip filed in your library: {new_dir}")
        if left := str(getattr(result, "left", "")):
            self._rip_progress.append_log_line(
                f"⚠ The copy in your library is whole, and part of the original is "
                f"still in the output folder: {left}."
            )
        log.info("library move complete: %s", new_dir)

    def _build_rip_timing(self) -> TimingBlock | None:
        """Build the timing dict for the just-finished rip and log it.

        Returns None when no start was stamped (e.g. a finish with no matching
        request, as some tests drive). The realtime multiplier (elapsed ÷ disc
        length) is added later, once the log is parsed for the disc duration
        (see the enrichment in ``_on_rip_finished``); cyanrip's own ETA is no
        longer recorded — it was wildly wrong (it logged "822h" on a real disc).
        """
        import time as _time
        from datetime import datetime as _datetime

        from platterpus import rip_report
        from platterpus.rip_timing import format_duration

        if self._rip_started_monotonic is None:
            return None
        elapsed = _time.monotonic() - self._rip_started_monotonic
        finished_at = _datetime.now().astimezone().isoformat(timespec="seconds")
        timing = rip_report.build_timing(
            elapsed,
            started_at=self._rip_started_at,
            finished_at=finished_at,
        )
        estimated = getattr(self._rip_worker, "estimate_seconds", None)
        if isinstance(estimated, int | float) and estimated > 0:
            # Beside the actual, so every rip records how far off it was.
            log.info(
                "rip elapsed (actual): %s; estimated before it began: %s",
                format_duration(elapsed),
                format_duration(estimated),
            )
        else:
            log.info("rip elapsed (actual): %s", format_duration(elapsed))
        # Record this rip's epoch window for the debug-log filtering. It's kept
        # in `_rip_windows` (so a LATER album's report excludes these lines) AND
        # remembered as the current window (so THIS report never excludes its
        # own lines — see _write_rip_report). The end is "now"; post-rip steps
        # (CTDB/FLAC verify) that log a little later are this rip's own lines and
        # stay included in this report anyway.
        if self._rip_epoch_start is not None:
            window = (self._rip_epoch_start, _time.time())
            self._rip_windows.append(window)
            self._current_rip_window = window
            self._rip_epoch_start = None
        # The start clock is one-shot per rip — clear it so a stray later finish
        # can't reuse it.
        self._rip_started_monotonic = None
        return timing

    def _enrich_timing_with_disc_duration(self, rip_log: object) -> None:
        """Add ``disc_seconds`` + ``realtime_multiplier`` to the stored timing.

        Called once the log is parsed (the disc's audio length lives in cyanrip's
        ``Total time:`` line → ``rip_log.disc_duration``). Best-effort: a missing
        or unparseable duration just leaves the multiplier off. The report is
        (re)written after this, so the enriched timing lands in the JSON.
        """
        from platterpus import rip_report
        from platterpus.rip_timing import parse_hms_to_seconds

        timing = self._last_rip_timing
        if not isinstance(timing, dict):
            return
        elapsed = timing.get("elapsed_seconds")
        if not isinstance(elapsed, int | float):
            return
        disc_seconds = parse_hms_to_seconds(getattr(rip_log, "disc_duration", ""))
        # Delegate rather than recompute. This used to divide elapsed by the
        # DISC's length regardless of whether the rip finished, so a cancelled
        # 2-of-14 rip reported `realtime_multiplier: 0.21` — the fraction of the
        # disc covered, dressed as a speed, when real throughput was ~0.93x.
        # `build_timing` owns that reasoning (and the fallback to audio actually
        # extracted); a second copy of the arithmetic here is exactly how the
        # two got to disagree in the first place.
        enriched = rip_report.build_timing(
            elapsed,
            disc_seconds=disc_seconds or None,
            started_at=timing.get("started_at") or "",
            finished_at=timing.get("finished_at") or "",
            audio_seconds_ripped=_ripped_audio_seconds(rip_log),
            # A rip is "completed" only when it neither was cancelled NOR
            # failed. Gating on the cancel flag alone left the failure case
            # wide open, and the rig found it immediately: the Roots Music
            # rip died after 2 seconds on a bad argument and archived
            # `realtime_multiplier: 0.0` — 2 s over a 3467 s disc, a rate for
            # a rip that read nothing at all (2026-08-02).
            completed=(
                not getattr(self, "_rip_cancelled", False)
                and str(
                    (getattr(self, "_last_outcome", None) or {}).get("status") or ""
                ).casefold()
                not in {"failed", "cancelled"}
            ),
        )
        timing.update(enriched)

    def _build_rip_debug_log(
        self, rip_window: tuple[float, float] | None = None
    ) -> DebugBlock | None:
        """Capture this session's log for the report, minus other albums' rips.

        Returns a ``{"scope", "truncated", "lines"}`` dict (see
        ``rip_report.build_debug_log``) or None if no buffer is installed. The
        excluded windows are every OTHER rip this session — the current rip's own
        window is kept, so its lines (including the post-rip verify steps that
        land after this is first called) are never filtered out of its own
        report. Recomputed on each write so the CTDB re-write picks up the lines
        logged since the first write.
        """
        from platterpus.log_buffer import get_session_buffer
        from platterpus.rip_report import build_debug_log

        buffer = get_session_buffer()
        if buffer is None:
            return None
        # The album's OWN window, not the window's idea of the current one — a
        # rewrite of a previous album's report must still keep its own lines and
        # exclude every other rip's, and `_current_rip_window` has moved on by
        # then. Falls back to the live value for callers with no record.
        mine = rip_window if rip_window is not None else self._current_rip_window
        others = [w for w in self._rip_windows if w is not mine]
        # ONE read of the buffer: the lines and the count of what it dropped come
        # from the same moment, so the scope's number is the marker's number.
        snapshot = buffer.snapshot_excluding(others)
        return build_debug_log(
            snapshot.lines,
            truncated=snapshot.dropped > 0,
            buffer_dropped=snapshot.dropped,
            buffer_dropped_between=snapshot.dropped_between,
        )

    def _confirm_offset_from_accuraterip(self, rip_log: object) -> None:
        """Promote the applied read offset to CONFIRMED when a rip matched AR.

        The honest, equal-or-stronger analogue of EAC's Key-Disc offset finder
        (KDD-31): if ≥1 track verified against the AccurateRip global consensus,
        the offset that produced it is empirically correct on *this* drive — a
        stronger confirmation than one key disc, and it re-earns itself on every
        matching rip. We record it as an independent ``ACCURATERIP_CONFIRMED``
        fact; when it agrees with the drive-list value already stored,
        ``reconcile_offset`` promotes the offset to CONFIRMED/HIGH. Only records
        a real match and only when an offset was actually handed to cyanrip, and
        records THAT value — the rip's own `-s`, set by `_finish_rip` before this
        runs — never a setting read back now. Best-effort, never raises — a
        provenance touch-up must never break the finish handler.
        """
        try:
            from platterpus.drive_profiles import OffsetSource
            from platterpus.parsers.rip_log import track_accuraterip_verified

            applied = getattr(self, "_last_read_offset_effective", None)
            if applied is None:
                return  # no explicit offset applied → nothing to attribute
            tracks = getattr(rip_log, "tracks", ()) or ()
            if not any(track_accuraterip_verified(t) for t in tracks):
                return  # nothing matched AccurateRip → no confirmation to record
            drive = self._drive_picker.current_drive()
            if drive is None:
                return
            self._record_drive_fact(
                drive,
                offset_value=applied,
                source=OffsetSource.ACCURATERIP_CONFIRMED,
            )
            self._refresh_drive_profile_display()
        except Exception:  # noqa: BLE001 — provenance is a courtesy, never load-bearing
            log.warning("could not confirm offset from AccurateRip", exc_info=True)

    def _announce_read_offset_check(self, rip_log: object) -> None:
        """Show and log the applied read offset against the AccurateRip list.

        The same block the report writes (``read_offset_check``), worded by the
        same module, so the window and the record cannot say different things.
        Best-effort, never raises: a sentence must not break the finish handler.
        """
        try:
            from platterpus import read_offset_check

            info = getattr(rip_log, "ripping_info", None)
            block = read_offset_check.check_read_offset(
                drive_banner=getattr(info, "drive", ""),
                applied=getattr(info, "read_offset_correction", None),
                lookup=self._offset_db,
                tracks=getattr(rip_log, "tracks", None),
            )
            line = read_offset_check.results_line(block)
            differs = block["state"] == read_offset_check.OFFSET_DIFFERS
            (log.warning if differs else log.info)("read offset check: %s", line)
            self._rip_progress.append_log_line(line)
        except Exception:  # noqa: BLE001 — a status sentence is never load-bearing
            log.warning("could not check the read offset", exc_info=True)

    def _inject_measured_cache_defeat(self, rip_log: RipLog) -> RipLog:
        """Fold a MEASURED cache-defeat verdict into a parsed ``RipLog``.

        cyanrip reports no cache line, so ``ripping_info.defeat_audio_cache`` is
        parsed as None. When the selected drive has a *measured* verdict recorded
        (the cd-paranoia ``-A`` probe, stored per drive — KDD-25/KDD-29), inject it
        so the EAC-compatible log and JSON report carry the real Yes/No, honestly
        sourced from our own measurement. Only fills a *missing* value — a log
        that already carried the fact is left exactly as parsed (never overwrite
        real data). Best-effort and never raises: any failure leaves ``rip_log``
        untouched, so the log still renders "(unknown)" rather than crashing the
        finish handler.
        """
        try:
            from dataclasses import replace

            from platterpus.drive_report import cache_defeat_provenance

            info = getattr(rip_log, "ripping_info", None)
            if info is None or info.defeat_audio_cache is not None:
                return rip_log  # nothing to fill, or the log already had it
            drive = self._drive_picker.current_drive()
            if drive is None:
                return rip_log
            fingerprint, _serial, _wwn = self._fingerprint_for(drive)
            profile = self._drive_profiles.get(fingerprint)
            if profile is None or profile.cache_defeat is None:
                return rip_log
            return replace(
                rip_log,
                ripping_info=replace(
                    info,
                    defeat_audio_cache=profile.cache_defeat,
                    defeat_audio_cache_source=cache_defeat_provenance(profile),  # R163
                ),
            )
        except Exception:  # noqa: BLE001 — enrichment must never break finish
            log.warning("could not inject measured cache-defeat verdict", exc_info=True)
            return rip_log

    def parse_rip_log_from_disk(self, log_file: Path) -> RipLog:
        """Read and parse a ripper log FROM DISK — the one implementation.

        Extracted from the rip-finish handler so a second reader cannot become a
        second parse. The acceptance script's ``expect-log-well-formed`` grades
        the ripper's log, and it used to grade ``_last_rip_log`` — the snapshot
        this window happened to hold. That is *my memory of the artifact* rather
        than the artifact, and the two diverged on the 2026-09-09 rig run: the
        snapshot was parsed 6.1 s before the ripper finished writing its footer,
        so a complete, signed log was graded as unsigned and the section that
        exists to prove the record survived a cancel reported that it had not.

        Everything the finish handler folds in is folded in here, because it IS
        the finish handler's code: the format sniff (a folder can hold logs from
        either ripper), the measured cache-defeat verdict, and the auto-fix
        supersede. A re-parse that skipped any of them would answer a different
        question while looking like the same one.

        Raises whatever reading or parsing raises — the finish handler's own
        ``try`` already handles that, and so must any new caller."""
        # errors="replace" (matching the worker's own _parse_log): a rip
        # log with a stray non-UTF-8 byte must NOT raise here — this runs
        # on the GUI thread, and a UnicodeDecodeError (a ValueError, which
        # the old `except OSError` didn't catch) would crash the finish
        # handler and abort the entire post-rip chain (no report, no
        # tagging, no cover art, no eject, and the rip state left uncleared
        # so shutdown thinks a rip is still live).
        # read_log_with_addendum folds in the auto-fix sidecar, which
        # supersedes the first pass's per-track record for any swapped
        # track (see platterpus.rip_addendum).
        text = read_log_with_addendum(log_file)
        # Sniff the format instead of trusting the configured
        # backend: a folder can hold logs from either ripper, and
        # the auto-heal path can change mid-session.
        if looks_like_cyanrip_log(text):
            rip_log = parse_cyanrip_log(text)
        else:
            rip_log = parse_rip_log(text)
        # cyanrip's log has no cache line, so its parsed
        # ``defeat_audio_cache`` is None. If we've MEASURED this drive's
        # cache-defeat verdict (cd-paranoia -A, stored in the drive
        # profile — KDD-29), fold it in so the EAC-compatible log and the
        # JSON report show the real Yes/No instead of "(unknown)".
        rip_log = self._inject_measured_cache_defeat(rip_log)
        # The whole-disc log records the FIRST pass only, so a track the
        # per-track auto-fix re-read and swapped in is still described by
        # the read we THREW AWAY. Fold the shipped read's own record (and
        # its convergence) in, so every surface below describes the audio
        # actually on disk (KDD-30).
        rip_log = self._apply_auto_fix_results(rip_log)
        return rip_log

    def _apply_auto_fix_results(self, rip_log: RipLog) -> RipLog:
        """Make the parsed ``RipLog`` describe the files actually on disk.

        The album's whole-disc ``.log`` records the **first** read pass. When the
        auto-fix afterwards re-rips a track and swaps the improved read into the
        album, that first-pass record is describing bytes that no longer exist —
        so anything rendered from it is about the *discarded* read. Real-hardware
        bug, 2026-07-26 (tracks 3 and 5 of the Police disc): the EAC-compatible
        log and the JSON report both printed the first pass's CRC beside the
        shipped file's name. cyanrip's own log carries a written addendum saying
        the shipped CRC supersedes it; our own renderings had no such mechanism.

        Two distinct facts therefore get folded in, both measured:

        1. **The shipped read itself.** For every track the auto-fix swapped in we
           kept the *re-rip's* parsed record, and its measured fields — CRC,
           AccurateRip results, read counts, status — replace the first pass's.
           Identity fields (track number, filename) stay as the album knows them:
           the re-rip ran in a throwaway directory, and it is the same track.
        2. **Whether the re-reads agreed.** ``-Z N`` convergence is the same
           two-reads-agree proof EAC prints as a Test/Copy pair (KDD-30), and the
           first-pass log cannot know it:

           * converged **and** swapped in → ``True`` (the shipped file *is* the
             corroborated read);
           * re-read but never converged → ``False`` (measured non-reproducibility
             — the log must not let it pass as clean, since cyanrip's health line
             stays "No errors occurred" for it);
           * converged but **not** swapped in → left unknown. The shipped bytes
             are still the first pass, so neither claim is earned — under-claim in
             both directions rather than guess.

        Best-effort — never raises, because an enrichment must not abort the
        post-rip chain.
        """
        try:
            from dataclasses import replace

            # `_last_retried_tracks` is the worker's own record of what it
            # re-ripped (mirrored into the report as read_speed.retried_tracks).
            verdicts: dict[int, bool] = {}
            # Tracks whose file is a verified-read chase read (TASKS R7): the
            # securing pass's verdict is about reads that did not ship.
            single: set[int] = set()
            for entry in getattr(self, "_last_retried_tracks", []) or []:
                number = entry.get("track")
                if not isinstance(number, int):
                    continue
                if kept_read(entry) == KEPT_VERIFIED_REREAD:
                    single.add(number)
                elif entry.get("converged"):
                    # Only a re-read that actually replaced the album's file
                    # proves anything about the file that's there now.
                    if entry.get("replaced"):
                        verdicts[number] = True
                else:
                    verdicts[number] = False
            # The worker keeps these parser-agnostically (its own log handling is
            # typed `object`), but both parsers produce TrackResult and the merge
            # only ever reads TrackResult fields — so narrow here, where the values
            # are used, rather than weakening the merge rule's signature to `object`.
            shipped: dict[int, TrackResult] = (
                getattr(self, "_last_swapped_tracks", {}) or {}
            )
            if not verdicts and not shipped:
                return rip_log
            agreements: dict[int, RereadAgreement] = (
                getattr(self, "_last_reread_agreements", {}) or {}
            )
            tracks = tuple(
                _merge_shipped_track(
                    track,
                    shipped.get(track.number),
                    verdicts,
                    agreements,
                    single_read=track.number in single,
                )
                for track in rip_log.tracks
            )
            # The ripper's "N/M tracks ripped accurately" line is the first
            # pass's; recount N from the tracks now shipped (P4, 2026-10-19).
            return replace(
                rip_log,
                tracks=tracks,
                accuraterip_summary=recount_accuraterip_summary(
                    rip_log.accuraterip_summary, tracks
                )
                or "",
            )
        except Exception:  # noqa: BLE001 — enrichment must never break finish
            log.warning("could not apply auto-fix results", exc_info=True)
            return rip_log

    def _replaced_reads_of(self, rip_log: object) -> ErrorsInReplacedReads | None:
        """Where this rip's counted errors were (TASKS R59), from what the report reads.

        The same two inputs the report builder hands the same function: the
        ``-j`` record's per-track counts in ``_last_disc`` and the worker's
        ``_last_retried_tracks``, both snapshotted at finish.
        """
        disc = getattr(self, "_last_disc", None)
        return errors_in_replaced_reads_of(
            rip_log,
            disc.get("error_positions") if isinstance(disc, dict) else None,
            getattr(self, "_last_retried_tracks", None),
        )

    def _write_eac_log(self, rip_log: RipLog, log_file: Path) -> None:
        """Write an EAC-layout companion log beside ``log_file`` (best-effort).

        Gated by ``write_eac_log_after_rip`` (on by default). The rendering is
        the honest, clearly-attributed EAC-*layout* text (never a signed/forged
        EAC log — KDD-11/13); it goes next to cyanrip's own ``.log`` as
        ``<name> (EAC-compatible).log`` so the two are never confused. A small
        text write — safe on the GUI thread, same as the JSON report beside it —
        and never raises (a companion log is a courtesy, never load-bearing).
        """
        if not self._config.write_eac_log_after_rip:
            return
        try:
            from platterpus import __version__, build_info

            # Software provenance for the archival text artifact, all from
            # already-resolved state (never a fresh probe — that would enter the
            # container and freeze the GUI): our own version+build, and the FLAC
            # encoder versions from the launch-time dependency report. ffmpeg is
            # named only when a derived (non-FLAC) format was produced.
            dep_report = getattr(self, "_last_dependency_report", None)
            wanted = ["flac", "metaflac"]
            if getattr(self._config, "output_format", "flac") != "flac":
                wanted.append("ffmpeg")
            # Tell the renderer the rip's OUTCOME and the disc's true track total,
            # so an interrupted rip can't produce a checksum-attested log that
            # reads as a clean, complete one (real-hardware finding, 2026-07-26: a
            # force-stopped 14-track rip rendered as 13 tidy "Copy OK" blocks).
            # Both come from state we already recorded — `_last_outcome.status`
            # (the same value the JSON report carries) and the scanned TOC's track
            # count — so nothing here is invented.
            # `_last_outcome` is the DICT that `rip_report.build_outcome()`
            # returns — a dict does not expose its keys as attributes, so the
            # `getattr(outcome, "status", "")` this used to do always yielded the
            # default and the INCOMPLETE RIP banner could never render on a real
            # rip (audit finding, 2026-07-28 — the feature shipped broken in
            # v0.5.11). Subscript it, and guard the type so a future shape change
            # degrades to "no banner" instead of raising in the finish path.
            outcome = getattr(self, "_last_outcome", None)
            outcome_status = (
                str(outcome.get("status") or "") if isinstance(outcome, dict) else ""
            )
            disc_block = getattr(self, "_last_disc", None)
            render = EacLogRender(
                rip_log,
                platterpus_version=__version__,
                build_fingerprint=build_info.build_fingerprint(),
                encoder_versions=build_info.encoder_versions(dep_report, wanted),
                outcome_status=outcome_status,
                disc_track_total=getattr(self, "_current_num_tracks", 0) or None,
                # An interrupted securing pass reached the JSON report and not
                # the durable log, so the archival artifact was the more
                # reassuring of the two (audit finding, 2026-07-28).
                secure_rerip=getattr(self, "_last_secure_rerip", None),
                # Who cancelled it, as the report says (R62).
                cancelled_by=cancel_cause.sentence_from_outcome(outcome),
                # Where the ripper's counted errors were, so the health line is
                # about the reads kept (TASKS R59), as the report's is.
                replaced_reads=self._replaced_reads_of(rip_log),
                # Which chase attempt each verified-read chase kept, for the
                # Record: rows (G3), as the report's `read_speed` says.
                retried_tracks=list(getattr(self, "_last_retried_tracks", None) or []),
                # Where each read was unsure, for EAC's Suspicious position lines
                # (R44), from the report's own block.
                error_positions=(
                    disc_block.get("error_positions")
                    if isinstance(disc_block, dict)
                    else None
                ),
                # The whole disc's TOC, so a partial rip's table is the whole
                # disc's, as EAC prints it (TASKS R369).
                disc_toc=self._disc_toc_now(),
            )
            text, defused = render.render()
            target = log_file.with_name(eac_log_name(log_file.name))
            target.write_text(text, encoding="utf-8")
            # Kept on the album's record, so CTDB's answer can be written into
            # each track's Proof: row when it lands (TASKS R51).
            record = self._post_rip_records.get(self._rip_generation)
            if record is not None:
                record.eac_log = render
            # D16: a metadata value shaped like a log signature, or like EAC's own
            # first line, was rewritten so the log cannot read as EAC's. Say so in
            # the log and the report.
            # AFTER the write, and read with getattr: this bookkeeping must never
            # be the reason the log itself is not written.
            for line in defused:
                log.warning(
                    "EAC-layout log: rewrote a line shaped like EAC's own: %r", line
                )
            disc_block = getattr(self, "_last_disc", None)
            if isinstance(disc_block, dict):
                disc_block["eac_log_signature_lines_defused"] = list(defused)
            log.info("wrote EAC-layout companion log: %s", target)
            # The JSON report embeds this file's text (v12 `artifacts`), and it
            # is written AFTER the report's first write — so without this the
            # one file the user uploads would carry `eac_log.exists: false` for
            # a log sitting right beside it. Re-arm the debounced write; it
            # coalesces with the async verifies' re-writes, so this costs
            # nothing when they are also pending.
            self._schedule_rip_report_write()
        except Exception:  # noqa: BLE001 — a companion log must never crash finish
            log.warning("could not write EAC-layout log", exc_info=True)

    # --- the per-album record: creation, lookup, retirement -----------------

    def _open_post_rip_record(self) -> PostRipRecord:
        """Start this rip's record, at Start, holding what it was ASKED to do.

        The two blocks frozen here — ``settings`` and ``gate_inputs`` — are the
        rip's *request*, and both are already snapshotted on the window one screen
        up; copying them onto the album's own object is what stops a report
        written an hour later describing a configuration the rip never ran under.

        Registered under the rip generation, which is what lets a post-rip result
        that lands *after* the next Start still find its own album. Older records
        are pruned to a small window — a late result arrives within seconds, so
        keeping more would hold memory against a case that cannot happen.
        """
        record = PostRipRecord(
            generation=self._rip_generation,
            settings=self._rip_settings_block(),
            gate_inputs=dict(getattr(self, "_rip_gate_inputs", None) or {}),
        )
        self._post_rip_records[record.generation] = record
        for stale in sorted(self._post_rip_records)[:-_POST_RIP_RECORDS_KEPT]:
            del self._post_rip_records[stale]
        return record

    def _capture_post_rip_record(
        self, rip_log: object, log_file: Path
    ) -> PostRipRecord:
        """Fill in this album's record with what the rip actually DID, at finish.

        Called from the finish handler after the `_last_*` fields are set and
        before the first report write. From here on the report is built from the
        record, so the window is free to move on to the next rip without taking
        this album's facts with it.

        **Fills in rather than replaces.** The record was opened at Start, and a
        result can already be sitting on it — a rip that fails, or a check that
        somehow lands early, would otherwise have its result silently dropped by
        its own album's finish handler. ``settings`` is re-read here for the one
        value that is not knowable at Start: the read offset cyanrip was actually
        handed.
        """
        record = self._post_rip_records.get(self._rip_generation)
        if record is None:  # no Start ran — a report written outside a rip
            record = self._open_post_rip_record()
        updates: dict[str, object] = dict(
            log_file=log_file,
            rip_log=rip_log,
            settings=self._rip_settings_block(),
            gate_inputs=dict(getattr(self, "_rip_gate_inputs", None) or {}),
            outcome=getattr(self, "_last_outcome", None),
            disc=getattr(self, "_last_disc", None),
            timing=self._last_rip_timing,
            secure_rerip=getattr(self, "_last_secure_rerip", None),
            eta_trace=getattr(self, "_last_eta_trace", None),
            ripper_stdout=getattr(self, "_last_ripper_stdout", "") or "",
            ripper_log_verification=getattr(
                self, "_last_ripper_log_verification", None
            ),
            ripper_diagnostics=getattr(self, "_last_ripper_diagnostics", None),
            disc_track_total=(
                getattr(self, "_last_expected_track_total", None)
                or expected_track_total(
                    getattr(self, "_current_num_tracks", 0) or None,
                    getattr(self._active_rip_params, "only_tracks", ())
                    if getattr(self, "_active_rip_params", None) is not None
                    else (),
                )
            ),
            speed_attempts=list(getattr(self, "_last_speed_attempts", []) or []),
            unstable_tracks=list(getattr(self, "_last_unstable_tracks", []) or []),
            retried_tracks=list(getattr(self, "_last_retried_tracks", []) or []),
            rip_window=getattr(self, "_current_rip_window", None),
        )
        for attribute, value in updates.items():
            setattr(record, attribute, value)
        return record

    def _post_rip_record(self, generation: int | None = None) -> PostRipRecord | None:
        """The record for ``generation``, or for the album being finished now."""
        if generation is None:
            generation = self._rip_generation
        return self._post_rip_records.get(generation)

    def _gates_for(self, record: PostRipRecord) -> dict[str, object]:
        """``verification.gates`` for one album, from that album's own inputs.

        Folds in the record's superseded set, so a gate can never claim a check
        ran when its result was dropped — the ambiguity the block exists to
        remove, and the one it re-created by deriving every state from config.
        """
        from platterpus import rip_report

        inputs = record.gate_inputs or {
            "ctdb_enabled": self._config.ctdb_verify_after_rip,
            "flac_verify_enabled": self._config.verify_flac_after_rip,
            "backend_self_verifies": self._backend.self_verifies_encode(),
            "transcode_requested": self._config.output_format in TRANSCODE_FORMATS,
        }
        # On a failed rip the post-rip chain never starts, so a gate that reads
        # "ran" there is the settings talking (2026-09-24 section F). A cancelled
        # one may have started it: a cancel during the securing pass leaves the
        # album pass finished. So the record's own ledger of launched checks says
        # which began, and the outcome only says the rip did not finish.
        outcome = record.outcome if isinstance(record.outcome, dict) else {}
        status = outcome.get("status")
        return rip_report.build_gates(
            **inputs,
            superseded=sorted(record.superseded),
            rip_status=status if isinstance(status, str) else None,
            launched=sorted(record.launched),
            # Only while the result is still missing: one landing during the
            # exit flush is a result, not a cut-short check.
            cut_short=sorted(record.cut_short_without_result()),
        )

    def _record_post_rip_result(
        self, generation: int, attribute: str, value: object
    ) -> None:
        """Store one post-rip result against the album it belongs to.

        **The routing is the point.** A result used to be written to
        ``self._last_<x>`` — the window's slot for "the current rip" — so a result
        that arrived after the next Start either overwrote the wrong album's
        record or, once that was guarded against, was thrown away. Both happened:
        the guard was added, and then the MP3 rip's entire chain succeeded 655 ms
        before the next Start and every value was discarded anyway.

        With the generation carried alongside the result there is no such choice
        to get wrong. A late result lands on its own record and that album's report
        is rewritten — which is safe precisely because the record holds everything
        the report needs, so nothing is read from a window that has moved on.
        """
        record = self._post_rip_records.get(generation)
        if record is None:
            if generation != self._rip_generation:
                return  # a past album's record, already pruned
            # The CURRENT album always has somewhere to put a result. Start opens
            # the record, so reaching here means no Start ran — a report written
            # outside a rip. One construction site, so a record can never exist in
            # two shapes.
            record = self._open_post_rip_record()
        setattr(record, attribute, value)
        if generation == self._rip_generation:
            self._schedule_rip_report_write()
            return
        # A LATE RESULT, for an album the window is no longer showing. Written
        # immediately rather than debounced: the debounce exists to coalesce a
        # burst of writes for the *current* rip, and there is no burst coming for
        # this one — only the risk that the next Start prunes it first.
        if self._folder_reclaimed_by_a_newer_rip(record):
            # The result stays on the record and the gate still describes what
            # happened; what does not happen is the write. See the method.
            log.warning(
                "a late %s result for %s is not being written: a newer rip has "
                "claimed that folder, so the report there is no longer this "
                "album's to rewrite",
                attribute,
                record.log_file.parent.name if record.log_file else "(unknown)",
            )
            return
        log.info(
            "recording a late %s result against %s, the album it belongs to",
            attribute,
            record.log_file.parent.name if record.log_file else "(no album on disk)",
        )
        self._write_rip_report(record)

    def _folder_reclaimed_by_a_newer_rip(self, record: PostRipRecord) -> bool:
        """True when a NEWER album's record points at this one's folder.

        **A hazard this refactor created, so it gets its own guard and its own
        test.** Routing a late result back into its own album's report is the
        whole point of the record — but "its own album's report" is a *path*, and
        a path is only that album's while it still holds that album. Choosing
        **Overwrite** on the already-ripped prompt sends the next rip into the
        same folder, and from that moment the `.platterpus.json` there describes
        whichever rip finishes last. A late result arriving after the new rip has
        written its own report would replace a live album's record with a
        finished one's — the exact contamination the generation guard exists to
        prevent, re-entering by the door the fix opened.

        So this asks the only question that settles it: *does a record with a
        newer generation name this folder?* If one does, the folder was handed
        over deliberately and its report belongs to the newer rip. We keep the
        result on the record (nothing is lost that we had) and decline the write.

        Answered from our own records rather than from the disk, because the
        question is about **ownership**, not contents: a file's presence cannot
        distinguish "this album's report, still correct" from "the next album's
        report, already written".
        """
        if record.log_file is None:
            return False
        folder = record.log_file.parent
        return any(
            other.generation > record.generation
            and other.log_file is not None
            and other.log_file.parent == folder
            for other in self._post_rip_records.values()
        )

    def _write_rip_report(self, record: PostRipRecord) -> None:
        """Write one album's JSON rip report, from that album's own record.

        **Takes a record rather than reading the window**, which is the whole
        point of `ui/post_rip_record.py`: every value below used to be a
        `self._last_*` attribute, and the window's lifetime is "the current rip",
        so each of them moved under this function the moment the next rip began.
        Three measured defects came out of that in two days — a report describing
        a configuration its rip never used, two derived formats never written, and
        a set of results computed correctly 655 ms too late to be kept. The record
        is addressable after the next rip starts, so this can be called for an
        album the window is no longer showing.

        Pulls every accumulated post-rip result from the record (CTDB, FLAC-verify,
        transcode, checksums) so the file always reflects whatever has finished
        so far. The first write (from ``_on_rip_finished``) calls this directly
        so the report exists the instant the rip ends; the later async verifies
        route through ``_schedule_rip_report_write`` so their re-writes coalesce
        onto the debounce timer instead of serializing the whole JSON per check.
        Since every write passes *all* results, a coalesced write is never lossy
        — the final file holds everything regardless of completion order. A small
        JSON write — safe on the GUI thread (computing the checksums, which is
        NOT, happens off-thread and is passed in via ``self._last_checksums``).
        Never raises (write_report swallows OSError).

        The report is the SINGLE self-contained per-album debug artifact (the
        maintainer's call, 2026-07-01): it EMBEDS this rip's session log under
        ``debug.lines`` (scoped to this album, other rips filtered out), so there
        is no separate ``.platterpus.log`` sidecar. Humans read cyanrip's own
        ``.log``/``.cue``; the app's own log (``paths.LOG_PATH``) stays
        the cross-session catch-all for program-level failures.
        """
        from datetime import datetime

        from platterpus import (
            build_info,
            read_speed_ladder,
            report_artifacts,
            rip_report,
        )

        # environment: the live Python/OS/PySide6/channel probe, plus the
        # per-dependency versions + locations from the LAUNCH-TIME dependency
        # check (never a fresh probe here — that enters the container and would
        # freeze the GUI). None dependencies until the launch check has landed.
        environment = build_info.environment_report()
        dep_report = getattr(self, "_last_dependency_report", None)
        environment["dependencies"] = (
            build_info.dependency_summary(dep_report)
            if dep_report is not None
            else None
        )
        # And WHEN those versions were measured: the probe runs at launch and on
        # request, so a long session's versions can be hours old (schema v27).
        environment["dependencies_measured_at"] = (
            getattr(dep_report, "measured_at", "") or None
            if dep_report is not None
            else None
        )

        # HAND THE WRITE TO THE WRITER THREAD, do not perform it here.
        #
        # `partial` evaluates its arguments EAGERLY, which is the whole trick:
        # every value below is snapshotted on the GUI thread — cheap attribute
        # reads and three small file reads — and the expensive half runs
        # elsewhere. What moves off is `build_report` + the self-check (which
        # stats the audio files), `json.dumps` of a **5.2 MB** document (~46 ms
        # measured on a real 14-track artifact) and the atomic write with its two
        # `fsync`s (15-40 ms on local SSD, **206 ms** into a directory holding
        # 400 MB of fresh FLAC writeback). Six to eight times per rip.
        #
        # `write_report`'s own docstring claimed this was safe on the GUI thread
        # "because writing a small JSON file is cheap". It is not a small file —
        # the `debug` block alone is budgeted 8 MiB — and that sentence is why
        # nobody looked. Corrected there too.
        from functools import partial

        if record.log_file is None:
            # A record whose rip never reached the finish handler has no album on
            # disk to describe. Both callers already check; this is the floor, so a
            # third caller cannot write a report for nothing.
            return
        job = partial(
            rip_report.write_report,
            record.rip_log,
            record.log_file,
            ctdb_result=record.ctdb,
            flac_verify_result=record.flac_verify,
            transcode_result=record.transcode,
            derived_extras_result=record.derived_extras,
            derived_verify_result=record.derived_verify,
            cover_art_result=record.cover_art,
            # The post-rip tagging outcome. Recorded as an `issues` entry rather
            # than a block of its own — see rip_report._tagging.
            tagging_result=record.tagging,
            read_speed=read_speed_ladder.attempts_to_report(
                record.speed_attempts,
                record.unstable_tracks,
                record.retried_tracks,
            ),
            secure_rerip=record.secure_rerip,
            eta_trace=record.eta_trace or None,
            checksums=record.checksums,
            audio_md5=record.audio_md5,
            generated_at=datetime.now().astimezone().isoformat(timespec="seconds"),
            timing=record.timing,
            debug_log=self._build_rip_debug_log(record.rip_window),
            # The verbatim text of the three files written beside this report
            # (v12). Derived from `log_file`, so a library move — which re-calls
            # this with the new path — re-reads them from their new home rather
            # than embedding a stale copy. Reading three small text files is
            # microseconds; this is already off the rip's critical path (the
            # write is debounced), so it does not warrant a worker thread.
            artifacts=report_artifacts.build_artifacts(
                rip_log=record.log_file,
                eac_log=record.log_file.with_name(eac_log_name(record.log_file.name)),
                cue=record.log_file.with_suffix(".cue"),
                # The auto-fix addendum, derived through the one helper that owns the
                # naming convention rather than re-spelling the suffix here. This is
                # the companion that SUPERSEDES `rip_log` for a re-ripped track, and
                # it was the only one this call omitted.
                addendum=rip_addendum.addendum_path_for(record.log_file),
                # The ripper's own stdout, which survives a kill when its
                # block-buffered logfile does not — the capture that would have
                # shown the track a truncated log lost. There is no file to read
                # it from; it lives in memory.
                #
                # THE SNAPSHOT, UNCONDITIONALLY. This read the live worker, guarded
                # by `if self._rip_worker is not None else ""` — a conditional whose
                # only effect was to send an EMPTY string on every write after the
                # first, because `_on_rip_finished`'s `finally` clears the worker and
                # every post-rip step (FLAC verify, transcode, CTDB, the self-check)
                # triggers a debounced re-write. The guard was not wrong about the
                # lifetime; it drew the wrong conclusion from it — the answer to "the
                # worker is gone" is to have kept the value, not to emit nothing.
                #
                # Found by reading a real rig artifact (2026-08-04): a clean 14/14
                # rip whose `ripper_stdout` block was `{"path": null, "exists":
                # false}` with a `source` string still promising "complete even when
                # the ripper was killed". Accurate about the mechanism, false about
                # the file — and this is the one artifact the cyanrip project cannot
                # produce for itself, which round 7 lap 10 tells them we capture.
                ripper_stdout=record.ripper_stdout,
            ),
            # The one verdict in the report that is not ours (round 7 lap 10, J3).
            ripper_log_verification=record.ripper_log_verification,
            # cyanrip's own records, whole (v49, TASKS R160), read by the worker.
            ripper_diagnostics=record.ripper_diagnostics,
            # The kernel's SATA link errors during the rip (v52, TASKS R254).
            kernel_link=record.kernel_link,
            # The AccurateRip drive list, read-only, so the report can check the
            # applied offset against it (v39, `read_offset_check`).
            offset_lookup=getattr(self, "_offset_db", None),
            # v7 process/settings/provenance blocks — ALL of them off the record.
            #
            # This comment used to say `settings`/`gates` "come from the persistent
            # config + backend, so they're rebuilt here each write (pure + cheap)".
            # Pure and cheap and wrong: rebuilding them each write is what let a
            # report finalized six seconds late describe a configuration its rip
            # never ran under (2026-09-14). They are frozen at Start, carried on the
            # record, and never re-read.
            outcome=record.outcome,
            # The disc's own track count, so the JSON's verdict and the window's
            # agree about the denominator on a rip that stopped early.
            #
            # The snapshot is only taken at finish, so it is None for every
            # re-write DURING a rip — and with no denominator the verdict said
            # "✓ Bit-perfect: all 2 tracks verified" over a 2-of-14 rip that was
            # still running (found on the rig, 2026-08-01). The EAC-layout log
            # beside it used the live count and said "2 of 14", so our two
            # archival artifacts disagreed. Falling back to the same computation
            # the finish path uses keeps them in step, and folds in the Rip?
            # selection so a *deliberate* subset is not reported as 12 missing
            # tracks — the false alarm the finish-time fix already had to solve.
            disc_track_total=record.disc_track_total,
            settings=record.settings,
            disc=record.disc,
            environment=environment,
            gates=self._gates_for(record),
            # Set only by the unattended quit's give-up (`_record_post_rip_cut_short`).
            verification_cut_short=record.cut_short_steps or None,
        )
        # Newest-wins: a job still sitting unstarted is replaced, which is
        # lossless because every write carries ALL accumulated results — the same
        # property the 750 ms debounce above already depends on.
        report_writer.writer().submit(job)

    def _seal_superseded_post_rip_work(self) -> None:
        """Record which of the outgoing rip's post-rip checks never came back.

        Called from the Start path, before any of that rip's state is cleared and
        before ``_rip_generation`` moves — so this is the last moment at which the
        outgoing album's log path, results and report are all still addressable.

        A check counts as superseded only when BOTH are true: it was actually
        launched for that rip (``_post_rip_pending``), and no result ever arrived
        (the attribute is still ``None``). Requiring both matters in each
        direction — the first stops a rip that never reached its post-rip phase
        from reporting checks as "interrupted", and the second stops a check that
        landed microseconds before Start from being labelled dropped when its
        result is sitting in the report.

        Best-effort and never raises: this runs on the path to starting a rip, and
        failing to annotate the previous report must never cost the user the next
        one.
        """
        try:
            record = self._post_rip_record()
            if record is None:
                return  # the first rip of the session has nothing behind it
            self._give_up_for_a_newer_rip()  # a repair it counted on (R477)
            dropped = record.seal_superseded()
            if dropped:
                log.info(
                    "post-rip checks superseded by a new rip and recorded as such: %s",
                    ", ".join(sorted(dropped)),
                )
            # FLUSH UNCONDITIONALLY — dropped or not, and while `_last_rip_log`
            # and `_last_rip_log_file` still point at the outgoing album.
            #
            # This used to sit behind an `if not dropped: return`, and that guard
            # threw away the case it was most needed for.
            # `_schedule_rip_report_write` is **debounced by 750 ms**, so a result
            # arriving in the last three-quarters of a second before the next Start
            # is sitting in `self._last_*` with a timer armed and nothing on disk —
            # and the lines after this call wipe exactly those fields. The checks
            # that *finish* are therefore the ones at risk, which is the opposite of
            # what an early return keyed on "was anything dropped" assumes.
            #
            # Measured on the 2026-09-15 12:01 acceptance run — the run that proved
            # the transcode fix worked. The MP3 rip's whole chain succeeded:
            # transcode 12:15:26.160, digests .225, MP3 verify .801, CTDB .949,
            # FLAC verify 12:15:27.074 — and the next rip started at 12:15:27.729.
            # **655 ms against a 750 ms debounce.** Every result was correct, on
            # time, and lost; the report then carried `gates: {"derived": "ran"}`
            # over three null blocks.
            #
            # Found by the `verification_result_missing` backstop added in the same
            # change as the early return it caught — which is the argument for a
            # check that needs no cooperation from the code that broke.
            #
            # `_flush_rip_report` writes the record looked up above, so calling it
            # every Start costs nothing when there is nothing to write.
            self._flush_rip_report()
        except Exception:  # noqa: BLE001 — must never block a Start
            log.exception("could not record superseded post-rip checks")

    def _rip_settings_block(self) -> dict[str, object]:
        """This rip's ``settings``, from the START-time snapshot where there is one.

        The snapshot is what stops a late re-write describing a configuration the
        rip never ran under (see ``_rip_settings_snapshot``). The live-config
        fallback is deliberate rather than defensive: a report written outside a
        rip — the minimal-failure path, and every test that calls the writer
        directly — has no snapshot, and a *stale-proof* block is not worth an
        *absent* one.

        ``read_offset.effective`` is always taken from the live per-rip value: it
        is what was actually handed to cyanrip, so it is a fact about this rip
        rather than a setting that can drift.
        """
        from platterpus import rip_report

        effective = getattr(self, "_last_read_offset_effective", None)
        snapshot = getattr(self, "_rip_settings_snapshot", None)
        if snapshot is None:
            # The offset a rip ran under is its drive's, which `effective` is;
            # with no rip there is none, and the block says what the config holds.
            return rip_report.build_settings(
                self._config,
                read_offset_effective=effective,
                **({} if effective is None else {"read_offset_configured": effective}),
            )
        settings = dict(snapshot)
        if effective is not None:
            offset = dict(settings.get("read_offset") or {})
            offset["effective"] = effective
            settings["read_offset"] = offset
        return settings

    def _write_minimal_failure_report(self, params: RipParameters | None) -> None:
        """Write a report for a rip that produced NO log at all.

        A hard failure before any output (the backend never started, or the
        stream died before a file was written) used to write nothing — so the
        most-broken rips were the *least* diagnosable. This drops a
        ``platterpus-rip-failure.platterpus.json`` beside the intended output dir.

        **It carries the ripper's captured stdout and the session DEBUG log**, and
        that is the whole point rather than a nicety. It did not, and the
        consequence was the exact inversion this function exists to fix:

        * the worker's ``captured_stdout`` — built with a head, a counted elision
          and a tail *specifically to survive a kill* — was **discarded**;
        * the always-DEBUG session buffer was **not embedded**, because
          ``debug_log=`` was omitted;
        * and ``log.txt`` is **INFO by default** while every ripper line is written
          with ``log.debug("cyanrip │ …")``, so it was not on disk either.

        So on a hard failure with default settings the ripper's entire output
        existed in memory, in a variable the code already knew how to serialise,
        and reached neither the screen, nor the log file, nor the one artifact
        written. Only the one-line ``failure_hint`` survived. The full-report path
        passed both of these all along; only this path — the one for the rips that
        need them most — did not.

        Best-effort and never raises (a failing rip must not be made worse by a
        report write). Each embed is guarded separately, so one that cannot be
        produced cannot cost us the other, or the report.

        **Off the GUI thread, and into the bundle (TASKS R403).** A cancel now
        comes here too, and the write (megabytes of debug log, two ``fsync``s,
        into a rips folder that may be a network share) was done in this slot.
        It goes to the report writer like every other report; the path is kept
        for this rip's report bundle, which until now never carried the file.
        """
        if params is None:
            return
        from datetime import datetime
        from functools import partial

        from platterpus import rip_report
        from platterpus.parsers.rip_log import RipLog

        try:
            out_dir = Path(params.output_dir)
            # write_report derives the JSON path from a .log path but never reads
            # it, so a synthetic name is fine — no real log exists for this rip.
            synthetic_log = out_dir / "platterpus-rip-failure.log"
            outcome = getattr(self, "_last_outcome", None)
            status = (
                str(outcome.get("status") or "") if isinstance(outcome, dict) else ""
            )
            write = partial(
                rip_report.write_report,
                RipLog(),
                synthetic_log,
                outcome=outcome,
                settings=rip_report.build_settings(
                    self._config,
                    read_offset_effective=getattr(
                        self, "_last_read_offset_effective", None
                    ),
                    # This rip's drive's offset, as Start resolved it.
                    read_offset_configured=getattr(
                        params, "read_offset_override", None
                    ),
                ),
                disc=getattr(self, "_last_disc", None),
                # The two embeds. Guarded individually, below.
                artifacts=self._failure_artifacts(),
                debug_log=self._build_rip_debug_log(),
                generated_at=datetime.now().astimezone().isoformat(timespec="seconds"),
                offset_lookup=getattr(self, "_offset_db", None),
                # A run refused before it opened a log leaves only its record.
                ripper_diagnostics=getattr(self, "_last_ripper_diagnostics", None),
            )
            # The writer logs the outcome at WARNING, with the path, once it lands.
            report_writer.writer().submit(
                partial(
                    rip_failure_evidence.write_failure_report,
                    write,
                    folder=out_dir,
                    status=status,
                )
            )
            self._rip_failure_report = rip_report.report_path_for(synthetic_log)
            self._rip_progress.append_log_line(
                f"A report of this {status or 'unfinished'} rip is being written to "
                f"{self._rip_failure_report}. It embeds the ripper's captured output "
                "and this session's debug log, and the rip's report bundle carries it."
            )
        except Exception:  # noqa: BLE001 — a failure report must never crash close
            log.exception("could not write the minimal failure report")

    def _failure_artifacts(self) -> ArtifactsBlock | None:
        """The ``artifacts`` block for a no-log failure: the ripper's own output.

        Separate and individually guarded so a stdout capture that cannot be built
        cannot cost us the report it was meant to explain. Returns ``None`` when
        there is genuinely nothing captured — which is itself distinguishable in
        the JSON from "we had it and dropped it".
        """
        try:
            from platterpus import report_artifacts

            # Snapshot first, live worker second. A hard failure can land BEFORE
            # `_finish_rip` takes the snapshot, so the worker is the primary source
            # here — but a *re-write* after teardown has no worker, so the snapshot
            # has to be consulted too. Neither alone covers both cases.
            captured = getattr(self, "_last_ripper_stdout", "") or getattr(
                self._rip_worker, "captured_stdout", ""
            )
            if not captured:
                return None
            # No rip_log/eac_log/cue: by definition this path ran because none were
            # written. `build_artifacts` records each absent one explicitly, so the
            # reader is told they are missing rather than left to infer it.
            return report_artifacts.build_artifacts(ripper_stdout=captured)
        except Exception:  # noqa: BLE001 — never cost the report
            log.exception("could not build the failure report's artifacts block")
            return None

    def _append_read_speed_summary(self) -> None:
        """Note the read-speed ladder's outcome in the results log, if it acted.

        A silent single-pass rip (the common, clean case) says nothing — no
        clutter. Otherwise it reports what happened: a slow re-read escalation, an
        auto-fixed unstable track (re-ripped alone and now reading consistently —
        a WIN, said plainly), and — loudly — any track still unstable after the
        auto-fix (a real "may not be bit-perfect" caveat). Best-effort.
        """
        from platterpus.read_speed_ladder import attempts_to_report, slowest_taken

        attempts = getattr(self, "_last_speed_attempts", []) or []
        summary = attempts_to_report(
            attempts,
            getattr(self, "_last_unstable_tracks", []) or [],
            getattr(self, "_last_retried_tracks", []) or [],
        )
        if not summary:
            return
        unstable = summary.get("unstable_tracks") or []
        escalated = summary.get("escalated")
        fixed = [
            r.get("track")
            for r in (summary.get("retried_tracks") or [])
            if r.get("replaced")
        ]
        # The subset kept because the re-read matched AccurateRip: those may not
        # have read consistently, so they must not be told they now do.
        verified = [
            r.get("track")
            for r in (summary.get("retried_tracks") or [])
            if r.get("replaced") and r.get("replaced_because") == "accuraterip"
        ]
        if not escalated and not unstable and not fixed:
            return  # clean single-pass rip — no clutter
        if escalated:
            final = summary.get("final_speed_label", "?")
            # Slower only where a pass measured slower, or could not be compared; a
            # drive that refuses or ignores the speed was read again, not slower
            # (TASKS R456), and the person is told which.
            held = summary.get("speed_lock_reason")
            if held and (slowest := slowest_taken(attempts)):
                # It did slow down, and then would go no slower (TASKS R480).
                how = f"slowing to {slowest}×, its slowest ({held})"
                needed = f"needed a slower re-read (down to {slowest}×, its slowest)"
            elif held:
                how = f"being read again without slowing down ({held})"
                needed = f"was read again without slowing down ({held})"
            else:
                how = f"slowing to {final}"
                needed = f"needed a slower re-read (down to {final})"
            if summary.get("unresolved"):
                message = (
                    f"⚠ Read-speed ladder: the disc still had read errors after {how} "
                    "— some tracks may not be bit-perfect (see the report)."
                )
                log.warning("%s", message)
                self._rip_progress.set_status(message)
            else:
                message = f"Read-speed ladder: the disc {needed}; it then read clean."
                log.info("%s", message)
            self._rip_progress.append_log_line(message)
        consistent = [n for n in fixed if n not in verified]
        if consistent:
            # A track re-ripped ALONE with a harder -Z that now reads consistently
            # — the audio was auto-improved. Say so plainly (a win). The sentence
            # names no trigger: a re-read also runs when the first read missed
            # AccurateRip, and "read inconsistently" was false of those.
            plural = "s" if len(consistent) > 1 else ""
            listed = ", ".join(str(n) for n in consistent)
            message = (
                f"✓ Auto-fix: track{plural} {listed} re-ripped on its own and now "
                "read consistently — the re-read was kept."
            )
            log.info("%s", message)
            self._rip_progress.append_log_line(message)
        if verified:
            # Kept because the re-read matches AccurateRip and the first read did
            # not (verdict.reread_supersedes). It may NOT have read consistently,
            # so this sentence claims the database match and nothing else.
            plural = "s" if len(verified) > 1 else ""
            listed = ", ".join(str(n) for n in verified)
            message = (
                f"✓ Auto-fix: track{plural} {listed} re-ripped on its own; the "
                "re-read matches AccurateRip and the first read did not, so the "
                "re-read was kept."
            )
            log.info("%s", message)
            self._rip_progress.append_log_line(message)
        if unstable:
            # Still couldn't get a consistent read even after re-ripping the track
            # alone — a genuine "may not be bit-perfect" caveat, said loudly.
            plural = "s" if len(unstable) > 1 else ""
            listed = ", ".join(str(n) for n in unstable)
            message = (
                f"⚠ Read stability: track{plural} {listed} still didn't read "
                "identically even after an automatic re-rip — the album keeps the "
                "whole-disc pass's read, which may not be bit-perfect. Clean the "
                "disc and try again for a verified copy. See the report."
            )
            log.warning("%s", message)
            self._rip_progress.set_status(message)
            self._rip_progress.append_log_line(message)
            self._rip_progress.downgrade_verdict(
                f"track{plural} {listed} did not read reproducibly"
            )

    def _schedule_rip_report_write(self) -> None:
        """Coalesce a rip-report re-write onto the debounce timer.

        The post-rip async checks (CTDB / FLAC-verify / checksums / transcode)
        each finish independently and each wants the report refreshed with its
        result. Instead of every handler serializing the whole JSON itself (up
        to ~5×/rip), they call this: a single-shot timer (re)armed here writes
        once when the burst settles. Because every write pulls *all* accumulated
        results from ``self`` (see ``_write_rip_report``), a coalesced write is
        never lossy — the file still ends up holding every finished check. A
        no-op until a rip log exists; flushed on window close so nothing pending
        is dropped.
        """
        record = self._post_rip_record()
        if record is None or record.log_file is None:
            return  # nothing on disk to describe yet
        self._rip_report_timer.start()  # (re)arm; single-shot, so it coalesces

    def _flush_rip_report(
        self, *, wait: bool = False, deadline: ShutdownDeadline | None = None
    ) -> None:
        """Write any pending debounced rip report (timer slot + close).

        Stops the debounce timer and submits now, so a queued write is never
        left unwritten when the window closes mid-verify. Safe to call when
        nothing is pending (no rip log yet, or the timer already fired).

        ``wait`` is for the CLOSE path only. The submit itself is asynchronous —
        that is the point of the writer thread — so on shutdown someone has to
        wait for the bytes to reach disk or the last report is lost to process
        exit. It is a **bounded** wait (`report_writer.FLUSH_TIMEOUT_S`), because
        the output folder is allowed to be a network share and an unbounded one
        would put the freeze back at the moment the user is trying to leave.

        ``deadline`` is the close's shared ``ShutdownDeadline``: the wait takes
        what is LEFT of it, not a bound of its own (Critical rule 9, TASKS R128).
        With its own 5 s it ran after the workers had spent the budget, so a
        close could take the budget plus 5.5 s. A report write still running
        when the budget is spent is said in the log, below; the write is atomic,
        so the file on disk is the previous complete report, never a torn one.
        """
        self._rip_report_timer.stop()
        record = self._post_rip_record()
        if record is not None and record.log_file is not None:
            self._write_rip_report(record)
        if wait:
            # No import here: the close path (see the import block, R118).
            timeout_s = (
                report_writer.FLUSH_TIMEOUT_S
                if deadline is None
                else deadline.remaining_ms() / 1000.0
            )
            if not report_writer.writer().stop(timeout_s):
                # Said, not swallowed. The report on disk may be one revision
                # behind, and a silent return here would be indistinguishable
                # from a complete write — the shape CLAUDE.md calls a silent
                # truncation reading as completeness.
                log.warning(
                    "closed before the rip report finished writing; the file may "
                    "be one post-rip check behind"
                )

    # --- Per-file SHA256 digests (embedded in the report) -------------------

    def _start_checksums(
        self, rip_dir: Path, wait_for: threading.Thread | None
    ) -> None:
        """Compute a SHA256 for every audio file, on a daemon thread.

        Runs after ``wait_for`` (the post-rip metaflac/transcode thread) so it
        hashes the FINAL files — the tagged FLAC masters *and* any
        derived MP3/WavPack/WAV. Hashing does real disk I/O across a whole album,
        so it must never touch the GUI thread (§3.2); the result is delivered via
        ``checksums_done`` (queued to the GUI thread), which folds it into the
        one debug report. Daemon + guarded emit, like the CTDB/FLAC-verify steps.
        """
        from platterpus import checksums

        def compute(still_current: Callable[[], bool]) -> object | None:
            if wait_for is not None:
                wait_for.join(timeout=_CHECKSUM_SETTLE_TIMEOUT_S)
                # `join(timeout)` returns whether or not the thread finished. If
                # the post-rip tagging/transcode is STILL running, the FLAC/derived
                # files are mid-rewrite — hashing them now would record a SHA256
                # that doesn't match the final file, i.e. a false "integrity truth".
                # Better to record no checksums than wrong ones: skip this run
                # (returning None → the shared launcher emits nothing; the report
                # simply omits checksums; the fidelity verdict is unaffected).
                if wait_for.is_alive():
                    log.warning(
                        "post-rip work did not settle within %.0fs — skipping "
                        "checksums so a mid-rewrite file isn't hashed as final",
                        _CHECKSUM_SETTLE_TIMEOUT_S,
                    )
                    return None
            # A NEWER RIP MEANS THESE FILES ARE NO LONGER OURS TO HASH. The same
            # reasoning as the settle check above, one step further out: if the
            # next rip has started it may be writing into this very folder (it did,
            # 2.4s after the previous rip, on 2026-08-23), so a digest taken now
            # describes neither album. The launcher would discard the result
            # anyway — this just declines to spend a full-album hash sweep reading
            # files mid-write to produce it.
            if not still_current():
                log.info("checksums for %s abandoned: a newer rip started", rip_dir)
                return None
            # BOTH digests, in one pass off the GUI thread. The SHA256 answers
            # "has this file changed on disk"; the FLAC's own unencoded-audio MD5
            # answers "is this the same audio", and only the second survives a
            # legitimate retag. Recording just the first meant a retagged album
            # looked as suspect as a corrupted one.
            return {
                "sha256": checksums.compute_digests(rip_dir),
                "audio_md5": checksums.unencoded_audio_digests(rip_dir),
            }

        log.info("computing SHA256 digests for %s", rip_dir)
        self._launch_post_rip_daemon(
            compute=compute,
            signal=self.checksums_done,
            thread_attr="_checksums_thread",
        )

    def _on_checksums_done(self, generation: int, digests: object) -> None:
        """Digests computed — record + re-write the report (on the GUI thread).

        Accepts the two-map form and, for safety, the bare ``{path: sha256}`` map
        an older worker would have sent: this slot is reached by a queued signal,
        so during an in-place upgrade a payload built by the previous shape can
        still arrive. Recording nothing would silently drop a rip's integrity
        record, which is worse than the branch.
        """
        if not isinstance(digests, dict):
            return
        if "sha256" in digests and isinstance(digests.get("sha256"), dict):
            checksums = digests["sha256"]
            audio_md5 = digests.get("audio_md5") or {}
        else:
            checksums = digests
            audio_md5 = {}
        log.info(
            "digests: %d file(s) hashed (SHA256), %d FLAC audio MD5(s) read",
            len(checksums),
            len(audio_md5),
        )
        # BOTH, against the same album, for the reason the reset block gives: they
        # are one fact in two halves and a rip that inherited the previous album's
        # `audio_md5` would carry a stale answer to "is this the same audio".
        self._record_post_rip_result(generation, "checksums", checksums)
        self._record_post_rip_result(generation, "audio_md5", audio_md5)

    # --- Post-rip FLAC encode-verify (opt-in, default on) -------------------

    def _start_flac_verify(
        self, rip_dir: Path, wait_for: threading.Thread | None
    ) -> None:
        """Verify the just-finished rip's FLACs decode cleanly, on a daemon
        thread (same rationale as CTDB: a per-file decode can outlast any
        ``closeEvent`` wait, and destroying a running ``QThread`` aborts the app
        — §3.2). Joins the post-rip metaflac thread first (``wait_for``) so it
        never tests a file mid-rewrite. Result reported via ``flac_verify_done``
        (queued to the GUI thread). Threading/generation guard: see
        :meth:`_launch_post_rip_daemon`."""
        log.info("starting FLAC verify for %s", rip_dir)
        self._rip_progress.append_log_line("Verifying FLAC integrity…")
        # Its time left, from files checked over time gone (TASKS R263).
        counter = WorkCounter("FLAC check", "file")
        self._work_begin("flac", counter)

        def check(paths: list[Path]) -> FlacVerifyResult:
            counter.set_total(len(paths))
            return verify_flac_files(paths, runner=counter.counting(FLAC_RUNNER))

        self._launch_post_rip_daemon(
            compute=lambda still_current: verify_flac_dir(
                rip_dir, wait_for=wait_for, still_current=still_current, verifier=check
            ),
            signal=self.flac_verify_done,
            thread_attr="_flac_verify_thread",
            gate="flac_integrity",
        )

    def _on_flac_verified(self, generation: int, result: object) -> None:
        """FLAC verify finished — record the outcome (runs on the GUI thread).

        Loud on failure (a corrupt archival file is a real problem): the message
        also replaces the status line. A clean pass or a "couldn't run" skip is
        noted only in the log view.
        """
        if not isinstance(result, FlacVerifyResult):
            return
        # Record + schedule a re-write so the FLAC-integrity outcome lands in the
        # one debug file alongside the other checks (debounced/coalesced).
        self._record_post_rip_result(generation, "flac_verify", result)
        if generation != self._rip_generation:
            return
        self._work_end("flac")
        if result.error:
            message = f"FLAC verify: skipped — {result.error}"
        elif result.failures:
            # NAME WHAT `flac` SAID, not only which files. "FAILED for 3 file(s):
            # a, b, c" was accurate and useless — a reader could not tell an
            # unreadable file from a corrupt one from a tool that timed out. The
            # reason now travels on the result (see `adapters.tool_run`), so quote
            # it; fall back to bare names if an older result carries no details.
            detail = "; ".join(result.reasons()) or ", ".join(
                p.name for p in result.failures
            )
            message = (
                f"⚠ FLAC verify FAILED for {len(result.failures)} file(s): {detail}"
            )
        else:
            message = f"FLAC verify: all {result.checked} file(s) decode cleanly."
        if result.failures:
            log.warning("%s", message)
            self._rip_progress.set_status(message)
            # The verdict banner was set from the AccurateRip parse minutes ago
            # and knows nothing about this. A green "Bit-perfect" headline over a
            # master that will not decode is the worst thing this screen can say.
            self._rip_progress.downgrade_verdict(
                f"{len(result.failures)} FLAC master(s) failed the decode check"
            )
        else:
            log.info("%s", message)
        self._rip_progress.append_log_line(message)

    # --- Post-rip transcode (when a non-FLAC output format is selected) -------

    def _on_transcoded(self, generation: int, result: object) -> None:
        """Transcode finished — record the outcome (runs on the GUI thread).

        The FLAC master is always kept, so a transcode failure never costs the
        user their lossless rip — it's informational, not alarming. A per-file
        failure is noted (the FLAC is still there to retry from); a "couldn't run
        at all" (e.g. ``ffmpeg`` missing) is a skip; a clean pass notes how many
        files were written.
        """
        if generation == self._rip_generation:
            self._work_end("transcode")
        if not isinstance(result, TranscodeResult):
            return
        # Record + schedule a (debounced) re-write so the transcode outcome is
        # in the report too.
        self._record_post_rip_result(generation, "transcode", result)
        if generation != self._rip_generation:
            return
        if result.error:
            message = f"Transcode: skipped — {result.error} (FLAC master kept)"
        elif result.failures:
            detail = "; ".join(result.reasons()) or ", ".join(
                p.name for p in result.failures
            )
            message = (
                f"Transcode: {result.transcoded} file(s) written; "
                f"{len(result.failures)} failed (FLAC master kept): {detail}"
            )
        else:
            message = f"Transcode: {result.transcoded} file(s) written."
        if result.failures or result.error:
            log.warning("%s", message)
        else:
            log.info("%s", message)
        self._rip_progress.append_log_line(message)

    # --- Post-transcode derived-file verify (MP3/WavPack/WAV) ----------------

    def _start_derived_verify(
        self, rip_dir: Path, fmt: str, wait_for: threading.Thread | None
    ) -> None:
        """Verify the derived ``fmt`` files on a daemon thread (same rationale as
        CTDB/FLAC-verify: a full-album decode can outlast any ``closeEvent`` wait,
        and destroying a running ``QThread`` aborts the app — §3.2). Joins the
        post-rip transcode thread first (``wait_for``) so it never reads a derived
        file mid-write. Result reported via ``derived_verify_done`` (queued to the
        GUI thread). Threading/generation guard: see
        :meth:`_launch_post_rip_daemon`."""
        log.info("starting derived-file verify (%s) for %s", fmt, rip_dir)
        self._rip_progress.append_log_line(f"Verifying derived {fmt.upper()} files…")
        self._launch_post_rip_daemon(
            compute=lambda still_current: verify_derived_dir(
                rip_dir, fmt, wait_for=wait_for, still_current=still_current
            ),
            signal=self.derived_verify_done,
            thread_attr="_derived_verify_thread",
            gate="derived",
        )

    def _on_derived_verified(self, generation: int, result: object) -> None:
        """Derived-file verify finished — record + surface the outcome.

        Runs on the GUI thread (``derived_verify_done`` is queued there). The
        FLAC master is always the archival copy, so a derived-file problem is
        never catastrophic — but a LOSSLESS mismatch (a WavPack/WAV that isn't
        bit-identical to the master) is a real defect, so it's surfaced loudly;
        a lossy-MP3 pass is stated honestly as "decode-clean", never as
        bit-perfect. A "couldn't run" is a neutral skip.
        """
        if not isinstance(result, DerivedVerifyResult):
            return
        self._record_post_rip_result(generation, "derived_verify", result)
        if generation != self._rip_generation:
            return
        fmt = (result.fmt or "").upper()
        if result.error:
            message = f"{fmt} verify: skipped — {result.error} (FLAC master kept)"
        elif result.mismatches:
            names = ", ".join(p.name for p in result.mismatches)
            message = (
                f"⚠ {fmt} verify FAILED — {len(result.mismatches)} file(s) are NOT "
                f"bit-identical to the FLAC master: {names}"
            )
        elif result.failures:
            names = ", ".join(p.name for p in result.failures)
            message = (
                f"⚠ {fmt} verify: {len(result.failures)} file(s) could not be "
                f"decoded/verified: {names}"
            )
        elif not result.complete:
            message = (
                f"{fmt} verify: only {result.checked}/{result.expected} file(s) "
                "were derived (transcode incomplete; FLAC master kept)"
            )
        elif result.lossless:
            message = (
                f"{fmt} verify: all {result.checked} file(s) are bit-identical to "
                "the FLAC master."
            )
        else:
            message = (
                f"{fmt} verify: all {result.checked} file(s) decode cleanly "
                "(lossy — decodability + completeness, not bit-identity)."
            )
        if result.mismatches or result.failures:
            log.warning("%s", message)
            self._rip_progress.set_status(message)
            # Only a LOSSLESS mismatch contradicts the trust headline; a lossy
            # MP3 that differs from its master is expected by definition.
            if result.mismatches and result.lossless:
                self._rip_progress.downgrade_verdict(
                    f"{len(result.mismatches)} derived {fmt} file(s) are not "
                    "bit-identical to the FLAC master"
                )
        elif not result.complete:
            # An incomplete transcode used to appear ONLY in the scrolling log
            # pane: a user who chose MP3 for their phone and got 9 of 14 found
            # out by scrolling (audit finding, 2026-07-28).
            log.warning("%s", message)
            self._rip_progress.set_status(message)
        else:
            log.info("%s", message)
        self._rip_progress.append_log_line(message)
