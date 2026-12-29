"""The `.platterpus.json` rip-report shape, as TypedDicts.

Single source of truth for the structure `rip_report` WRITES and `rip_compare`
READS. Derived from what the code actually emits (schema v9).
"""

from __future__ import annotations

from typing import NotRequired, TypedDict

from platterpus.accurate_stream_measured import AccurateStreamMeasuredBlock
from platterpus.cancel_cause import CancelledByBlock
from platterpus.derived_extras_blocks import DerivedExtrasBlock
from platterpus.disc_identity import DiscIdentityBlock
from platterpus.disc_mcn import DiscMcnBlock
from platterpus.failed_reads_report import TrackDriveReadsFields
from platterpus.filled_in import FilledInBlock
from platterpus.kept_tracks import KeptTracksBlock
from platterpus.media_change import MediaChangeBlock
from platterpus.other_reads import OtherReadsBlock
from platterpus.parsers.cyanrip_final_tags import FinalTagsBlock
from platterpus.parsers.pregap_peak import PregapPeakBlock
from platterpus.pregap_reread import PregapRereadBlock
from platterpus.pregap_search import PregapSearchBlock
from platterpus.read_offset_check import ReadOffsetCheckBlock
from platterpus.record_drive_declared import DriveDeclaredBlock
from platterpus.record_embed import RipperDiagnosticsBlock
from platterpus.record_encode_failures import EncodeFailuresBlock
from platterpus.record_fate import SecuringRecordBlock
from platterpus.record_system import RipperSystemBlock
from platterpus.ripper_exit_class import ExitClass
from platterpus.ripper_track_notes import RipperCoverArtBlock, TrackFilterBlock
from platterpus.secure_rereads_footer import SecureRereadsBlock
from platterpus.securing_exit import SecuringExitsBlock
from platterpus.session_gap import SessionGapBlock
from platterpus.tray_lock_report import LockAtExitBlock, TrayLockBlock
from platterpus.unreadable_words import UnreadableBlock


class GeneratorBlock(TypedDict):
    name: str
    version: str
    build_fingerprint: str


class VerdictBlock(TypedDict):
    level: str
    message: str | None
    # What the verdict rests on when it is not AccurateRip: "reads_agree"
    # (`verdict.VERDICT_BASIS_READS_AGREE`), else None. Report schema 39.
    basis: str | None


class PregapSearchesEntry(TypedDict):
    """One line of `.28`'s `Pregap searches:` block (schema v42)."""

    track: int
    search: PregapSearchBlock | None


class PregapRereadsEntry(TypedDict):
    """One line of `.40`'s `Pregap re-reads:` block (schema v58)."""

    track: int
    reread: PregapRereadBlock | None


class NameShortenedEntry(TypedDict):
    """One line of `.28`'s `Names shortened:` block (schema v42)."""

    #: `folder`, `track N, <format>`, `cue sheet` or `log`, the ripper's word.
    what: str
    name: str
    rendered_bytes: int | None


class EarlierDiagnosticsBlock(TypedDict):
    """The session's diagnostics before this rip, counted once (schema v42)."""

    count: int
    codes: list[str]
    worst_severity: str | None


class RipBlock(TypedDict):
    drive: str | None
    extraction_engine: str | None
    read_offset_correction: int | None
    #: v39: that offset against the AccurateRip drive list, and KDD-31's
    #: re-confirmation by this rip's matches (`read_offset_check.py`).
    read_offset_check: ReadOffsetCheckBlock
    defeat_audio_cache: bool | None
    overread_lead_out: bool | None
    gap_detection: str | None
    cd_r_detected: bool | None
    speed_changeable: bool | None
    #: v61 (R456): the `Speed:` line as printed: what was asked, not what happened.
    speed_line: str | None
    c2_pointers: bool | None
    #: v46: what the `C2 errors:` line says the capabilities page declares
    #: (`c2_declaration.C2_DECLARED_STATES`) and the ripper's parenthetical.
    c2_declared: str
    c2_declared_reason: str | None
    #: v39: the fork's `.26` `Accurate stream:` and `Recordable:` lines, each a
    #: state (`parsers.rip_log.ACCURATE_STREAM_STATES` / `RECORDABLE_STATES`,
    #: `"not_present"` when the line was not printed) and the ripper's reason.
    accurate_stream: str
    accurate_stream_reason: str | None
    #: v51: `.38`'s `Accurate stream measured:` line under
    #: `--measure-accurate-stream` (`accurate_stream_measured.py`).
    accurate_stream_measured: AccurateStreamMeasuredBlock
    recordable: str
    recordable_reason: str | None
    #: v41: the fork's proposed `Re-read limit:` line (round 36 lap 10 S11): the
    #: seconds, the state (`reread_limit.TIME_LIMIT_STATES`) and, for
    #: `unrecognised`, the line's value.
    reread_time_limit_seconds: int | None
    reread_time_limit_state: str
    reread_time_limit_text: str | None
    #: v42 (TASKS R117): `.28`'s disc-level blocks; null when none was printed.
    pregap_searches: list[PregapSearchesEntry] | None
    #: v58: `.40`'s, every re-read's record, ripped track or not; null when none.
    pregap_rereads: list[PregapRereadsEntry] | None
    names_shortened: list[NameShortenedEntry] | None
    #: v43: `.29`'s proposed footer line `Secure re-reads:`; null when not
    #: printed (an older build, or no `-Z`), never "every track converged".
    secure_rereads: SecureRereadsBlock | None
    paranoia_level: str | None
    overread_mode: str | None
    ripper_build: str | None
    creation_date: str | None
    musicbrainz_disc_id: str | None
    cddb_id: str | None
    #: v47: cyanrip's `Disc MCN:` row (`disc_mcn.py`): the 13-digit code, the
    #: ripper's `none`/`unknown` with its reason, or `not_present`.
    disc_mcn: DiscMcnBlock
    #: v49: which tracks' encoders failed, from cyanrip's record, beside the log's
    #: `Encoder errors:` count (`record_encode_failures.py`, TASKS R160).
    encode_failures: EncodeFailuresBlock
    #: v49 (R223): `.37`'s `Tray lock:` row under `--lock-tray`
    #: (`tray_lock_report.py`); `not_present` when no row was printed.
    tray_lock: TrayLockBlock
    #: v58: `.40`'s `Lock at exit:` row, the drive's lock state at the end;
    #: `not_present` when no row was printed (`tray_lock_report.py`).
    lock_at_exit: LockAtExitBlock
    #: v61 (R475): `.42`'s `Speed at exit:` as printed; null when it was not.
    speed_at_exit: str | None
    #: v61 (R515): `.42`'s `Final tags:` and the files its last step failed on;
    #: null where the log states neither, never "every file has them".
    final_tags: FinalTagsBlock | None
    #: v60 (R439): what the log says of a disc that left the drive under the rip
    #: (`media_change.py`); `not_printed` is never "the disc stayed".
    media_change: MediaChangeBlock
    # The release id the ripper resolved and used, off its own header — a
    # different claim from the argv it received. `issues` compares it against
    # `disc.musicbrainz_release_id`.
    ripper_release_id: str | None
    #: v34: the disc's AccurateRip ID verbatim (`id1-id2-cddb`, lower-case hex),
    #: from the ripper's `AccurateRip ID:` line. None before the fork's `.23`.
    accuraterip_disc_id: str | None
    #: v40: the files `.27`'s footer says a failed encoder did not write whole,
    #: screened; None when the log names none (never "all written whole"), and
    #: the count of any past the parse's bound.
    not_written_whole: list[str] | None
    not_written_whole_not_kept: int
    # v14: the ripper's own completion footer, tri-state. `rip_completed` is
    # `None` when the log was cut off or predates the fork pin — which is a
    # different fact from `False`, and must not render as one.
    rip_completed: bool | None
    #: Where an interrupted rip stopped, verbatim (`track 1, mid-read`).
    #: None on every completed rip and on every log written before the fork
    #: added the line in round 13, answering our round-12 ask.
    interrupted_at: str | None
    rip_completed_tracks: int | None
    rip_completed_total: int | None
    rip_completed_reason: str | None
    #: v55 (`.39` rebuilt, the fork's round 46 lap 3 S7): the tracks the person's
    #: stop file named before a whole read finished, from `Track N not read
    #: whole: …`. Not ripped, not a ripping error, not counted by `Rip
    #: completed:`. `[]` on every earlier build, which prints no such line.
    tracks_not_read_whole: list[int]
    # v14: the ripper's own `Invoked as:` line — what it says it RECEIVED, as
    # against `outcome.ripper_argv`, which is what we SENT.
    invoked_as: str | None
    #: v19. FORK-ONLY stall watchdog verdict, verbatim (e.g. `none (no read
    #: exceeded 10s)`). `None` on stock cyanrip, which never prints the line — a
    #: third state, not a synonym for "none".
    read_stalls: str | None
    #: v19. The count inside `read_stalls`, tri-state: `0` measured none, `N` that
    #: many stalled, `None` not measured / unrecognised shape. Never a substitute for
    #: the verbatim text.
    read_stalls_count: int | None
    #: v17, both FORK-ONLY and both verbatim. `ripper_handshake_note` is the
    #: binary's own compiled-in statement of the round it was built from — a
    #: second, independent witness beside `ripper_handshake_approval`, which is
    #: *our* verdict on the banner. `ripper_consumer` is who it was told the
    #: caller was, which its own log says is unverified.
    ripper_handshake_note: str | None
    ripper_consumer: str | None
    # v13: which cyanrip binary produced this. Tri-state: `null` is "not
    # determined" and must never be read as `false`, because an unrecognised
    # build tag is absence of evidence, not evidence of a stock binary.
    ripper_is_platterpus_fork: bool | None
    ripper_identity: str | None
    ripper_identity_detail: str | None
    # v15: whether that binary is the build BOTH projects affirmatively verified
    # — a different question from `ripper_identity`, checked at rip time rather
    # than only by CI. `"not_determined"` is not a pass.
    ripper_handshake_approval: str | None
    ripper_handshake_approval_detail: str | None
    ripper_handshake_approved_build: str | None
    ripper_handshake_approved_for_platterpus: str | None
    ripper_handshake_approved_by_round: int | None


class TimingBlock(TypedDict):
    elapsed_seconds: int | None
    elapsed_human: str | None
    started_at: str | None
    finished_at: str | None
    # Only present when BOTH elapsed and a positive disc duration are known.
    disc_seconds: NotRequired[int]
    #: `float | None`, and the `None` is deliberate, not sloppiness. A rip that did
    #: NOT finish writes `null` here plus a `realtime_multiplier_basis` sentence
    #: saying why — because `elapsed / disc_length` on a cancelled rip is the
    #: fraction of the disc covered, not a rate, and the rig logged `0.21` for a
    #: 2-of-14 cancel whose real throughput was ~0.93x. A plausible wrong number is
    #: worse than none. This was declared `NotRequired[float]` while `build_timing`
    #: had been writing `None` into it since that fix landed: the type described
    #: what we wished the field were, and nothing compared the two until this
    #: module's opt-out was retired (2026-08-20).
    realtime_multiplier: NotRequired[float | None]
    #: WHICH duration the multiplier is measured against — "audio actually
    #: extracted" whenever the log's track geometry gives it, finished or not; the
    #: whole disc otherwise, and then the key is absent. Always elapsed ÷ that
    #: duration (until 2026-10-05 a rip that did not finish divided the other
    #: way, and a finished 2-track rip divided by the whole disc). Written by
    #: `rip_report._enrich_timing` and undeclared here until 2026-08-04, so a
    #: consumer reading this type had no idea the ratio's denominator could change
    #: meaning between two reports. `NotRequired` because it only appears alongside
    #: `realtime_multiplier`.
    realtime_multiplier_basis: NotRequired[str]


class AutoUnknownRetryBlock(TypedDict):
    fired: bool
    reason: str | None


class RipperRecordBlock(TypedDict):
    """v32 `outcome.ripper_record`: cyanrip's own `-j` record of the album pass.

    Every field but `describes`, `state` and `disagreements` is `None` unless
    `state` is `"read"`; `None` is "not determined", never false or 0.
    """

    describes: str
    state: str
    detail: str | None
    exit_code: int | None
    interrupted: bool | None
    interrupted_by: str | None
    disagreements: list[str]


class OutcomeBlock(TypedDict):
    status: str
    #: v42 (TASKS R62): who cancelled a cancelled rip; `None` otherwise.
    cancelled_by: CancelledByBlock | None
    failure_hint: str | None
    auto_unknown_retry: AutoUnknownRetryBlock
    # v13: the two facts that make a failure reproducible, and both were being
    # computed and discarded before it. `ripper_exit_code` is tri-state — `None`
    # means the child was never reaped (wedged in a drive ioctl where even
    # SIGKILL does not land) and must never be written as `0`.
    #: v31: the ALBUM pass's exit status (the pass `status` describes). Until then
    #: it was whichever pass ran last, so a securing pass overwrote it.
    ripper_exit_code: int | None
    #: v39 (round 35, the fork's exit classes from release 36): the class of
    #: `ripper_exit_code` for the build that ran, one of
    #: `ripper_exit_class.EXIT_CLASSES` (`ok`, `refused`, `disc_or_drive`,
    #: `signal`, `container_tool`, `failure`, `unclassified`, `not_determined`),
    #: and the build tag it was read against (`None` when no banner was read).
    ripper_exit_class: ExitClass
    ripper_exit_build_tag: str | None
    #: v31: whether a securing pass's ripper was spawned, and its own exit status
    #: (`None` = never reaped when started, did not run otherwise). Kept apart from
    #: the album pass's, which ruling C1 (KDD-41) made necessary.
    securing_pass_started: bool
    securing_pass_exit_code: int | None
    #: v32 (W6): cyanrip's own record of how the album pass ended.
    ripper_record: RipperRecordBlock
    #: v34 (TASKS R9): what became of the securing pass's own `--diagnostics`
    #: record, which runs in a temporary folder deleted afterwards: `kept` (copied
    #: into the rips root, `path` names the copy), `missing` (`detail` says why)
    #: or `not_run` (no securing pass ripper was spawned, so none was due).
    securing_pass_record: SecuringRecordBlock
    #: v42 (TASKS R64): the securing pass's exit status as the wrapper we reaped
    #: and as cyanrip's own record, each named; `None` when it never ran.
    securing_pass_exit_codes: SecuringExitsBlock | None
    #: v42 (B4): the securing pass's own disc paranoia block, from its kept log.
    securing_pass_paranoia_counts: dict[str, int] | None
    ripper_argv: list[str] | None
    # The FIRST invocation's argv when the rip took more than one pass, `None`
    # when it took one. The distinction is load-bearing: the archival log's
    # `Invoked as:` line comes from the first pass, so comparing it against
    # `ripper_argv` (the last) accused clean multi-pass rips of tampering.
    ripper_argv_first_pass: list[str] | None
    #: The argv rendered as a copy-pasteable command line, for a bug report.
    ripper_command_display: str | None


class ReadOffsetBlock(TypedDict):
    configured: int | None
    applied: bool
    effective: int | None


class SettingsBlock(TypedDict):
    output_format: str | None
    cover_art: str | None
    read_speed_mode: str | None
    read_speed: int | None
    secure_rerip_dynamic: bool | None
    secure_rerip_matches: int | None
    max_retries: int | None
    ctdb_verify_after_rip: bool | None
    # v44 (TASKS R133): the automatic CTDB repair's switch, frozen at Start.
    ctdb_repair_after_rip: bool | None
    # v54 (TASKS R43): the Send to CTDB row, frozen at Start; off by default.
    ctdb_submit_after_rip: bool | None
    verify_flac_after_rip: bool | None
    #: DERIVED from the six preset fields by `goal_presets.detect_goal`, not read
    #: back from `config.rip_goal` — the stored label is only a name for those
    #: fields and nothing kept the two in step (schema v23).
    rip_goal: str | None
    #: The stored `config.rip_goal`, present ONLY when it disagreed with the
    #: derived value above. Its absence means the config file's label was
    #: truthful about its own settings; its presence is a finding.
    rip_goal_stored: NotRequired[str]
    read_offset: ReadOffsetBlock
    # Written only when output_format == "mp3".
    mp3_vbr_quality: NotRequired[int | None]


class TagFixEntry(TypedDict):
    """One tag-only field whose control characters were replaced (v28, D14)."""

    field: str
    replaced: int


class ErrorPositionEntry(TypedDict):
    """One position paranoia reported (v39, R44): a disc sector and its kind."""

    lsn: int
    #: ``read_error`` or ``skip`` (``cyanrip@5f1d036:src/diagnostics.c:306``).
    kind: str


class ReadTimeEntry(TypedDict):
    """One whole read's own time (v55, the record's ``/17`` ``times``)."""

    #: The read's number, counting from 1; null where the record's was unreadable.
    read: int | None
    #: When it began, in UTC; null where unreadable.
    began: str | None
    #: How long its frames took to read, in microseconds; null where unreadable.
    us: int | None


class DistinctReadEntry(TypedDict):
    """One entry of a row's ``distinct_reads`` (v44, ``record_reads``): one ``-Z`` read."""

    eac_crc: str | None
    #: How many whole-track reads gave it, and the newest of them from 1.
    count: int | None
    last_read: int | None
    #: Whether it is the read the files carry.
    kept: bool | None
    accurip_v1: str | None
    accurip_v2: str | None
    #: Its own per-second CRCs, position-aligned; null unless the state is `read`.
    block_crcs: list[str | None] | None
    block_crcs_state: str
    #: Where `--keep-every-read` saved it, as cyanrip wrote it; null when not saved.
    file: str | None
    #: False when a field was missing or mistyped (that field is then null).
    complete: bool
    #: For a read not kept, the seconds (from 0) its `block_crcs` differ from the
    #: kept read's in, derived here; null for the kept read, or not comparable.
    differs_from_kept_in_seconds: list[int] | None
    #: v55 (`/17`): each whole read that gave this value, in read order, with its
    #: own time; null unless `times_state` is `read`.
    times: list[ReadTimeEntry] | None
    #: `read`, `not_present` (before `/17`), `not_stated` (null), `unrecognised`.
    times_state: str
    #: False when an item or a field of one could not be read.
    times_complete: bool


class StoppedReadEntry(TypedDict):
    """The read the person's stop ended midway (v55, the record's ``/17``)."""

    #: Its number, counting from 1; when it began, in UTC; how long it had run,
    #: in microseconds. Each null where the record's was unreadable.
    read: int | None
    began: str | None
    us: int | None


class TrackErrorPositionsBlock(TrackDriveReadsFields):
    """One track's row of ``disc.error_positions`` (v39, ``error_positions``)."""

    number: int
    audio_ripped: bool | None
    #: ``read`` / ``track_not_read`` / ``not_present`` / ``not_determined``.
    state: str
    #: Null unless ``state`` is ``read``: ``[]`` is the claim "none reported".
    positions: list[ErrorPositionEntry] | None
    #: Paranoia's ``READERR`` and ``SKIP`` counters over every read when the row
    #: read them, else the list's own counts (v53, TASKS R44; ``counts_from``).
    read_errors: int | None
    skips: int | None
    #: v53: ``counters`` or ``list``; null with no list.
    counts_from: str | None
    #: v53: how many distinct sectors the list names (a sector is listed once per
    #: report); null with no list.
    sectors_listed: int | None
    #: The fork's own count of positions it did not keep; null when unread.
    error_positions_dropped: int | None
    #: Positions WE did not keep: past our bound, or unreadable entries.
    error_positions_not_kept: int
    complete: bool | None
    count_agrees_with_counters: bool | None
    paranoia_all_reads_state: str
    paranoia_all_reads: dict[str, int] | None
    paranoia_all_reads_not_read: int
    #: v40 (`cyanrip-diagnostics/11`): the record's `kept_read_began` in UTC, and
    #: its state (`record_track_v11.STATES`); `not_present` on `/10` and earlier.
    kept_read_began: str | None
    kept_read_began_state: str
    #: v43 (`cyanrip-diagnostics/12`, proposed): a CRC32 per 75 frames of the
    #: kept read, position-aligned (null where an entry was unreadable); null
    #: unless `block_crcs_state` is `read`. `_not_read` counts the unreadable
    #: entries and `_not_kept` those cut past `record_block_crcs.MAX_BLOCKS`.
    block_crcs: list[str | None] | None
    block_crcs_state: str
    block_crcs_not_read: int
    block_crcs_not_kept: int
    #: v44 (`cyanrip-diagnostics/13`): every distinct `-Z` read of the track, in
    #: the order first read, null unless `distinct_reads_state` is `read`
    #: (`not_stated` is a track read without `-Z`; `not_present` a `/12` or
    #: earlier record). `_not_kept` counts entries cut from the middle past the
    #: bound, `_not_read` entries that were not objects.
    distinct_reads: list[DistinctReadEntry] | None
    distinct_reads_state: str
    distinct_reads_not_kept: int
    distinct_reads_not_read: int
    #: v49 (TASKS R131): whether a later pass re-read the track, and which read
    #: its files hold (`retried_tracks[].kept_read`'s spelling). Anything but
    #: `first_read` means this row (positions, block CRCs) is the album pass's
    #: read and not the file's. Both null when the report had no such record.
    reread_by_later_pass: bool | None
    kept_read: str | None
    #: v55 (`cyanrip-diagnostics/17`, `.39` rebuilt): where the person's stop file
    #: ended the track's reads (`between_reads`, `during_read` or
    #: `before_a_whole_read`; null when none did), and the read it stopped midway.
    #: Each with its state (`record_track_v17.STATES`).
    stopped_on_request: str | None
    stopped_on_request_state: str
    stopped_read: StoppedReadEntry | None
    stopped_read_state: str
    #: v49 (`cyanrip-diagnostics/15`): the `failed_reads` and C2 keys, inherited
    #: from `failed_reads_report.TrackDriveReadsFields`, which defines them.


class ErrorPositionsBlock(TypedDict):
    """``disc.error_positions`` (v39, TASKS R44), from the album pass's ``-j`` record."""

    describes: str
    #: The record's reading state (``ripper_ending.STATE_*``).
    state: str
    detail: str | None
    #: Says what an empty list does not mean.
    note: str
    tracks: list[TrackErrorPositionsBlock]
    rows_not_read: int
    #: v53 (TASKS R44): the securing pass's own record, the same shape, its rows
    #: only for the tracks that pass read; absent when no securing pass record
    #: was read.
    securing_pass: NotRequired[ErrorPositionsBlock]


class DiscBlock(TypedDict):
    unknown: bool | None
    #: v49 (R206): an unknown rip's track list was filled from the disc's CD-TEXT.
    tags_from_cd_text: NotRequired[bool | None]
    #: v50 (R207): how the release was found: searched, pasted link, barcode,
    #: the disc-ID lookup, or no release (an unknown rip); null when unknown.
    release_found_by: NotRequired[str | None]
    musicbrainz_release_id: str | None
    catalog_number: str | None
    barcode: str | None
    label: str | None
    #: WHICH disc of a multi-disc release these tags came from, and how we decided
    #: (`medium_select.py`). Written since v0.6.1 and undeclared here until
    #: 2026-08-04 — which matters more than most drift: a rip whose medium could not
    #: be resolved is still a rip, but its titles may belong to another disc, and
    #: `medium_undetermined` is the only field that says so. A consumer typed against
    #: this block could not see it existed.
    medium_basis: str | None
    medium_detail: str | None
    medium_undetermined: bool
    #: v28: tag-only fields whose control characters were replaced with a space
    #: before the rip (maintainer decision D14, `tag_hygiene`). Empty when none
    #: were: a positive statement, not an absence.
    tag_control_characters_replaced: list[TagFixEntry]
    #: Lines of the EAC-layout log that a metadata value had shaped like a log
    #: signature, as rewritten (`====` to `----`) so the log cannot read as
    #: EAC-signed (D16, KDD-38). Empty on almost every rip; v29.
    eac_log_signature_lines_defused: list[str]
    #: v34: the disc ID the tags were looked up for — the pre-rip scan's, the one
    #: the MusicBrainz lookup used. None when the scan gave none.
    lookup_disc_id: NotRequired[str | None]
    #: v34: that ID compared with the rip log's own (`disc_identity`), tri-state.
    #: Written by the report builder, so absent from the block the window hands it.
    identity_check: NotRequired[DiscIdentityBlock]
    #: v39: where paranoia reported read errors and skips, per track, with the
    #: drop counts beside each list (`error_positions`, TASKS R44).
    error_positions: NotRequired[ErrorPositionsBlock]
    #: v44: what the drive declares, asked in full, from the `-j` record's `/13`
    #: `drive_declared` (`record_drive_declared`); declarations, not measurements.
    drive_declared: NotRequired[DriveDeclaredBlock]
    #: v58: the operating system and libraries cyanrip read with, from the `-j`
    #: record's `/18` `system` (`record_system`).
    ripper_system: NotRequired[RipperSystemBlock]


class DependencyEntry(TypedDict):
    present: bool
    version: str | None
    location: str | None
    min_version_met: bool


class EnvironmentBlock(TypedDict):
    python: str | None
    platform: str | None
    pyside6: str | None
    install_channel: str
    # Filled by the GUI from the launch-time dependency probe; absent when the
    # pure builder produced the block itself (build_info.environment_report) — and
    # NULLABLE because the GUI emits a literal `null` when the probe produced no
    # report. Typing it non-optional would silently change the wire format that
    # `rip_compare` and any external consumer already read.
    dependencies: NotRequired[dict[str, DependencyEntry] | None]
    # v27: when those versions were measured (ISO-8601 UTC). The dependency probe
    # runs at launch and on request, so a long session's versions can be hours
    # old, and a tool updated in between would otherwise read as current.
    dependencies_measured_at: NotRequired[str | None]


class ComponentEntry(DependencyEntry):
    """A `DependencyEntry` plus the tool's own version text, for the inventory.

    ``version`` stays the parsed ``"0.9.4"``, which cannot tell the fork from
    upstream or ``.17`` from ``.18``. ``version_text`` is what the tool printed
    (``"0.9.4-rc2+platterpus.18"``, `BuildNote.version_text`), or ``None``
    (JSON ``null``) for *not determined*: never omitted, never ``""``. Its own
    type because `DependencyEntry` is also the rip report's row, and this key
    was declared to the fork for ``COMPONENTS.json`` only (round 30 lap 4, S43).
    """

    version_text: str | None


class ComponentInventory(TypedDict):
    """Every component a rip depends on, with its version and when it was measured.

    One shape for Help → About and the acceptance bundle's ``COMPONENTS.json``
    (`build_info.component_inventory`); Diagnostics and the rip report read the
    summariser under it (`build_info.dependency_summary`).
    """

    app: str
    build: str
    python: str | None
    qt: str | None
    pyside6: str | None
    platform: str | None
    dependencies: dict[str, ComponentEntry] | None
    dependencies_measured_at: str | None


class GatesBlock(TypedDict):
    ctdb: str
    flac_integrity: str
    derived: str


class FlacIntegrityBlock(TypedDict):
    ran: bool
    ok: bool
    checked: int
    failures: list[str]
    error: str | None


class Mp3ReplayGainBlock(TypedDict):
    """v39: ReplayGain measured on the derived MP3s (``adapters/mp3_replaygain.py``)."""

    measured_on: str
    tracks_tagged: int
    tracks_total: int
    album_tagged: bool
    reasons: list[str]


class TranscodeBlock(TypedDict):
    ran: bool
    ok: bool
    transcoded: int
    failures: list[str]
    error: str | None
    #: v39: MP3 only; null for the other formats.
    replaygain: Mp3ReplayGainBlock | None
    #: v42: the ffmpeg argv the first derived file was encoded with; null if none.
    encoder_argv: list[str] | None


class DerivedBlock(TypedDict):
    format: str | None
    lossless: bool
    proof: str
    ran: bool
    ok: bool
    complete: bool
    checked: int
    expected: int
    failures: list[str]
    mismatches: list[str]
    error: str | None
    # The verify gave up waiting for the transcode to finish, so `error` says
    # that rather than "no files found" (run C, 2026-10-22). Schema 40.
    timed_out_waiting_for_transcode: NotRequired[bool]


class VerificationBlock(TypedDict):
    gates: GatesBlock | None
    flac_integrity: FlacIntegrityBlock | None
    transcode: TranscodeBlock | None
    derived: DerivedBlock | None


class CtdbDifferenceBlock(TypedDict):
    """One row of ``ctdb.tracks[].differences`` (v40, TASKS R43; ``ctdb/differences.py``)."""

    entry_id: str | None
    confidence: int | None
    samples: int | None
    places: list[str]
    places_elided: int
    text: str | None


class CtdbLocalisationEntryBlock(TypedDict):
    """One row of ``ctdb.localisation.entries_tried`` (v40)."""

    entry_id: str | None
    confidence: int | None
    status: str | None
    offset: int | None
    samples_located: int
    reason: str | None


class CtdbLocalisationBlock(TypedDict):
    """``ctdb.localisation`` (v40, TASKS R43; ``ctdb/localise.py``)."""

    status: str | None
    reason: str | None
    entries_tried: list[CtdbLocalisationEntryBlock]


class CtdbRepairWordBlock(TypedDict):
    """One row of ``ctdb.repair.words`` (v44, TASKS R43; ``repair_types.SampleFix``)."""

    track: int | None
    frame: int | None
    channel: int | None
    disc_word: int | None
    value: str


class CtdbRepairTrackBlock(TypedDict):
    """One row of ``ctdb.repair.tracks`` (v44; ``repair_types.RepairedTrack``)."""

    track: int | None
    path: str | None
    original_kept_as: str | None
    samples_corrected: int | None
    pcm_crc32_before: str | None
    pcm_crc32_after: str | None
    ctdb_crc_expected: str | None
    ctdb_crc_before: str | None
    ctdb_crc_after: str | None
    accuraterip_v1_before: str | None
    accuraterip_v2_before: str | None
    accuraterip_v1_after: str | None
    accuraterip_v2_after: str | None
    # v45 (TASKS R138): AccurateRip's database about the two `_after` checksums.
    accuraterip_v1_database: AccurateRipDatabaseAnswerBlock | None
    accuraterip_v2_database: AccurateRipDatabaseAnswerBlock | None


class AccurateRipDatabaseAnswerBlock(TypedDict):
    """One version's database answer (v45, R138; ``accuraterip_db_answer``)."""

    answer: str | None  # matched / not_in_database / not_determined
    confidence: int | None
    reason: str | None


class AccurateRipLookupBlock(TypedDict):
    """``ctdb.repair.accuraterip_lookup`` (v45, R138): the disc's one lookup."""

    state: str | None  # found / not_in_database / failed / not_made
    url: str | None
    responses_read: int | None
    complete: bool | None
    trailing_bytes: int | None
    reason: str | None


class CtdbRepairBlock(TypedDict):
    """``ctdb.repair`` (v44, TASKS R43; ``ctdb/repair_types.RepairRecord``)."""

    status: str | None
    reason: str | None
    entry_id: str | None
    confidence: int | None
    offset: int | None
    cuetools_offset: int | None
    disc_crc_expected: str | None
    disc_crc_before: str | None
    disc_crc_after: str | None
    words: list[CtdbRepairWordBlock]
    words_elided: int
    tracks: list[CtdbRepairTrackBlock]
    encoder_argv: list[str] | None
    untouched: list[str]
    accuraterip_lookup: AccurateRipLookupBlock | None  # v45, TASKS R138


class CtdbTrackBlock(TypedDict):
    """One row of ``ctdb.tracks`` (v39, TASKS R43; ``ctdb/matching.py``)."""

    track: int | None
    verdict: str | None
    confidence: int | None
    disagreeing_confidence: int | None
    strongest_disagreeing: int | None
    outvoted: bool | None
    our_crc: str | None
    offset: int | None
    reason: str | None
    # v40 (TASKS R43): where the parity located this track's difference.
    differences: list[CtdbDifferenceBlock]


class CtdbAfterRepairBlock(TypedDict):
    """``ctdb.after_repair`` (v44, TASKS R133): the verify run on the repaired files."""

    verdict: str | None
    confidence: int | None
    trustworthy: bool | None
    best_confidence: int | None
    total_confidence: int | None
    outvoted: bool | None
    matched_offset: int | None
    our_crc: str | None
    matched_crc: str | None
    message: str | None
    tracks: list[CtdbTrackBlock] | None


class CtdbSubmissionRefusalBlock(TypedDict):
    """One rule a rip fails for a submission: CTDB's (v54, TASKS R43) or
    AccurateRip's (v61, TASKS R459)."""

    code: str
    sentence: str


class CtdbSubmissionBlock(TypedDict):
    """``ctdb.submission`` (v54, TASKS R43), built by ``ctdb/submission_record.py``."""

    eligible: bool
    reason: str
    refusals: list[CtdbSubmissionRefusalBlock]
    built: bool
    sent: bool
    not_sent_because: str
    gate: str
    setting: bool | None


class AccurateRipSubmissionDiscIdBlock(TypedDict):
    """The three words of the disc's AccurateRip ID, lower-case hex."""

    id1: str
    id2: str
    cddb: str


class AccurateRipSubmissionTrackBlock(TypedDict):
    """One audio track of ``accuraterip_submission`` (v61, TASKS R459)."""

    number: int
    crc_v1: str | None
    crc_v2: str | None
    #: Null where cyanrip did not print it; ``not_known`` says which and why.
    crc_frame_450: str | None
    #: What confirms the read: one of ``track_proof.PROOF_KINDS``.
    witness: str | None


class AccurateRipSubmissionBlock(TypedDict):
    """``accuraterip_submission`` (v61, TASKS R459), built by ``accuraterip_submission.py``.

    What we would send to AccurateRip. ``sent`` is always false: there is no sender.
    """

    sent: bool
    not_sent_because: str
    eligible: bool
    reason: str
    refusals: list[CtdbSubmissionRefusalBlock]
    disc_id: AccurateRipSubmissionDiscIdBlock | None
    audio_tracks: int
    drive: str | None
    read_offset: int | None
    tracks: list[AccurateRipSubmissionTrackBlock]
    not_known: list[str]


class CtdbBlock(TypedDict):
    verdict: str | None
    confidence: int | None
    trustworthy: bool | None
    # v38: the weight behind the verdict (TASKS R34). Written since v38 and
    # declared here from 2026-10-21, when this block joined the completeness sweep.
    best_confidence: int | None
    total_confidence: int | None
    outvoted: bool | None
    # v39 (TASKS R43): the whole-disc offset sweep.
    offset_range: int | None
    matched_offset: int | None
    crc_validated: bool | None
    our_crc: str | None
    matched_crc: str | None
    entry_count: int
    db_crcs: list[str | None]
    message: str | None
    tracks: list[CtdbTrackBlock] | None
    # v40 (TASKS R43): the parity-based localisation's outcome.
    localisation: CtdbLocalisationBlock | None
    # v44 (TASKS R43): the repair, or why it was refused; null when none asked.
    repair: CtdbRepairBlock | None
    # v44 (TASKS R133): the verify run again after a repair; the fields above stay
    # the read's. Null unless a repair changed a file.
    after_repair: CtdbAfterRepairBlock | None
    # v54 (TASKS R43): whether this rip could be sent to CTDB, and why it was not.
    # Added after the block is built, from the whole report (`rip_report._build`).
    submission: NotRequired[CtdbSubmissionBlock]


class CoverArtBlock(TypedDict):
    mode: str | None
    found: bool | None
    reason: str | None
    embedded_count: int | None
    saved_as: str | None
    release_id: str | None
    bytes: int | None
    format: str | None
    error: str | None
    additional_saved: list[str] | None
    embed_resized: str | None
    #: v59 (TASKS R425): requests for the front cover, those that brought none, and
    #: the back-cover and booklet requests we got no answer to.
    tries: int | None
    failed_tries: list[str] | None
    additional_failed: list[str] | None


class LogParseBlock(TypedDict):
    ok: bool
    note: str | None
    #: v57 (TASKS R405): the log's lines no rule read, and those kept.
    unrecognised_lines: int | None
    unrecognised_sample: list[str]


class IssueBlock(TypedDict):
    severity: str
    code: str
    message: str


class ArResultBlock(TypedDict):
    result: str | None
    confidence: int | None
    local_crc: str | None
    remote_crc: str | None


class TrackAccurateRipBlock(TypedDict):
    v1: ArResultBlock | None
    v2: ArResultBlock | None
    offset_450: ArResultBlock | None


class KeptReadBlock(TypedDict):
    """The read cyanrip kept at the limit on AccurateRip's word (TASKS R7)."""

    crc: str
    reads: int
    accuraterip_confidence: int
    # The last read's value when it was not the one kept; None when it was.
    last_read_crc: str | None


class LimitStopBlock(TypedDict):
    """Which limit stopped a `-Z` re-read that did not converge (schema 41)."""

    #: `repeat_limit`, `time_limit`, or from v55 `request`, the person's stop
    #: (`.39`'s `--stop-track-file`; `reread_limit.STOPPED_BY`).
    stopped_by: str
    #: The time limit the line names, for `time_limit`; else None.
    time_limit_seconds: int | None
    #: The `-r` count the repeat-limit line names; None where it names none.
    repeat_limit_reads: int | None
    #: How many reads were made, where the line says `after N reads`.
    reads: int | None
    #: v55, for `request` only: `between_reads` or `during_read` where the
    #: `Done;` line says (the record's words for the same fact), else null; and
    #: the read stopped midway, counting from 1, or null.
    request_point: str | None
    during_read: int | None


class FirstPassRereadBlock(TypedDict):
    """The album pass's own `-Z` facts for a track a securing read replaced (v42)."""

    #: Its read count and re-read verdict, as the album pass's log printed them.
    rip_count: int | None
    secure_rerip_converged: bool | None
    #: How many of its reads agreed, and whether the log proves it (else a floor).
    most_reads_agreed: int | None
    most_reads_agreed_exact: bool | None
    secure_rerip_kept_read: KeptReadBlock | None
    secure_rerip_limit_stop: LimitStopBlock | None


class TrackProofBlock(TypedDict):
    #: v40: one of `track_proof.PROOF_KINDS` ("accuraterip", "verified_reread",
    #: "ctdb", "reads_agree", "none") and the line the EAC-layout log prints.
    kind: str
    line: str


class TrackRecordBlock(TypedDict):
    #: v45 (G3, 2026-11-11): how the copy was verified (`track_record.RECORD_KINDS`:
    #: "first_read", "reread", "kept_at_limit_for_accuraterip",
    #: "accuraterip_guided_convergence", "chase_attempt", "repaired_from_ctdb",
    #: "not_verified") and the line the EAC-layout log's `Record:` row prints.
    kind: str
    line: str
    #: Tri-state: whether the track's reads gave more than one value.
    reads_disagree: bool | None
    #: True when a CTDB repair rewrote the track's file after the read.
    repaired: bool


class TrackBlock(TypedDict):
    number: int | None
    filename: str | None
    test_crc: str | None
    copy_crc: str | None
    status: str | None
    rip_count: int | None
    secure_rerip_converged: bool | None
    # Schema 39 (TASKS R7): the fork's proposed kept-read clause on the limit
    # line, "kept X, read N times, which AccurateRip matches at confidence C".
    # None on every build so far.
    secure_rerip_kept_read: KeptReadBlock | None
    #: Schema 41: which limit stopped a re-read that did not converge.
    secure_rerip_limit_stop: LimitStopBlock | None
    #: v44: `.30`'s `Other read:` lines, one per -Z value not kept (`other_reads`);
    #: None when none was printed, which is never "no other read".
    other_reads: OtherReadsBlock | None
    #: v42 (TASKS R114): the album pass's own facts for a track a securing read
    #: replaced; None when nothing replaced them.
    first_pass_reread: FirstPassRereadBlock | None
    extraction_speed: float | None
    extraction_quality: float | None
    pre_emphasis: bool | None
    peak_level: float | None
    extraction_elapsed_seconds: float | None
    #: v40: the UTC instant the read this track's files carry began (`.27`'s
    #: `Kept read began:`), null unless `kept_read_began_state` is `read`; the
    #: state is `read`, `unrecognised` or `not_present` (`kept_read.STATES`).
    kept_read_began: str | None
    kept_read_began_state: str
    #: v48: the fork's proposed `Pregap sample peak:` row (`parsers/pregap_peak.py`,
    #: TASKS R227), on track 1; `state` is `not_present` on every build so far.
    pregap_peak: PregapPeakBlock
    appended_silence_frames: int | None
    #: v48: the silence in samples, when the ripper states it (`.36`), and the
    #: same two before LSN 0 (`Prepended:`).
    appended_silence_samples: int | None
    prepended_silence_frames: int | None
    prepended_silence_samples: int | None
    #: v34: a data track's CRC32 and `Sector EDC:` verdict, verbatim (`.23`+).
    #: Kept apart from `copy_crc`, which is an audio track's EAC CRC.
    data_crc32: str | None
    data_sector_edc: str | None
    #: v35: the disc's own ISRC from the `Disc ISRC:` line (`.24`+): the code, its
    #: state (`code` / `not_used` / `none` / `unknown`) and the ripper's reason. None on any
    #: earlier build, which prints no such line.
    disc_isrc: str | None
    disc_isrc_state: str | None
    disc_isrc_reason: str | None
    #: v37: the `Beyond disc:` line (`.24`+, `-O` only): of the frames this track
    #: read outside the disc, how many the drive refused (written as silence).
    #: None when the line is absent, never 0.
    beyond_disc_frames_refused: int | None
    beyond_disc_frames: int | None
    start_sector: int | None
    end_sector: int | None
    #: v49: `.35`'s `Session gap:` line, saying `end_sector` is cyanrip's
    #: assumption (`session_gap.py`, TASKS R192); None when not printed.
    session_gap: SessionGapBlock | None
    #: v62: `.43`'s `Filled in:` line: frames read once more, alone, and how many of
    #: them are in the file (`filled_in.py`); None when not printed.
    filled_in: FilledInBlock | None
    #: v62: this cyanrip may have put the track out of place after a spot it could
    #: not read in an earlier one (`moved_track.py`). True is a doubt, no finding.
    place_in_doubt: bool
    #: ... what proves its place all the same (`track_place.py`): "accuraterip", "ctdb",
    #: "ctdb_repair", or None for nothing, and where there is no doubt.
    place_settled_by: str | None
    #: ... and how far, in samples, CTDB has such a track from the disc's other tracks:
    #: 0 in its place, None not known or not asked.
    place_ctdb_samples_away: int | None
    pregap_sectors: int | None
    pregap_start_lsn: int | None
    #: The pre-gap's *provenance and state*, not just its number. Tri-state by
    #: design — `pregap_state` distinguishes a measured zero from "we could not
    #: determine it", which is the distinction the whole pre-gap investigation
    #: turned on — and all four shipped undeclared here.
    pregap_length_frames: int | None
    pregap_source: str | None
    #: v39: `.26`'s two disagreeing sub-channel searches of the pre-gap, first
    #: first; None when the log printed no disagreement.
    pregap_search_frames: list[int] | None
    #: v40: `.27`'s `Pregap search:` line, what the sub-channel search saw (the
    #: counts, read or `unrecognised` with the line kept, and a summary); None
    #: when the log printed none: an older build, an image rip, a TOC or
    #: lead-in pre-gap (`pregap_search.py`).
    pregap_search: PregapSearchBlock | None
    #: v51: `.38`'s `Pregap re-read:` line, the raw P-W re-read of the sector, or
    #: from `.41` the two to four, that search left undecided (`pregap_reread.py`);
    #: None when the log printed none.
    pregap_reread: PregapRereadBlock | None
    pregap_state: str | None
    pregap_unknown_reason: str | None
    #: v43: `.29`'s proposed `Pregap length: A or B frames (undecided)`, as
    #: `[shorter, longer]`: a range, so `pregap_state` stays `unknown` and
    #: `pregap_sectors` null; None when the log printed no such line.
    pregap_undecided_frames: list[int] | None
    #: v43: `.29`'s proposed `Filtered:` line (`ripper_track_notes`): the
    #: filters that changed the audio written, so the CRCs and AccurateRip
    #: results are of the read and not the file; None when none ran.
    filtered: TrackFilterBlock | None
    #: v43: what the RIPPER's log says the file holds (`Embedded cover art:`),
    #: never our own embedding, which is the top-level `cover_art`.
    ripper_cover_art: RipperCoverArtBlock | None
    replaygain: dict[str, str] | None
    accuraterip_lookup: str | None
    #: cyanrip's per-track paranoia status counts (READ / VERIFY / OVERLAP /
    #: FIXUP_ATOM). Empty for a log that carries none — every legacy-format log, and
    #: every cyanrip log this project parsed before 2026-08-24, when the
    #: fourteen blocks the fork emits per disc were found to be falling through
    #: a column-0-anchored header pattern. Recorded per track because under `-Z`
    #: the DISC total sums every pass while a track's figure is the last pass:
    #: the disc number alone over-reports distinct events by the re-read factor,
    #: and these are the only values that can separate them.
    paranoia_counts: dict[str, int]
    accuraterip_verified: bool
    #: v40: `verdict.track_accuraterip_contradiction`: "wrong" (frame 450 matched,
    #: the whole track did not), "differs" (compared, nothing matched), or None.
    accuraterip_contradiction: str | None
    #: v40: which proof this copy has (`track_proof.track_proof`), CTDB included.
    proof: TrackProofBlock
    #: v45: how this copy was verified (`track_record.track_record`).
    record: TrackRecordBlock
    #: v53 (TASKS R49): "Not verified: unreadable on this drive", every pass's
    #: reads and paranoia's counts (`unreadable_words.UnreadableBlock`); null
    #: when the verdict does not apply.
    unreadable_on_this_drive: UnreadableBlock | None
    #: v49: how many of the track's encoders failed, from cyanrip's record; None
    #: unless the record was embedded and its row carries a count (TASKS R160).
    encode_failures: int | None
    accuraterip: TrackAccurateRipBlock


class SpeedPassBlock(TypedDict):
    attempt: int
    speed: int
    speed_label: str
    secure_rerip_matches: int
    clean: bool
    #: v61 (R456): the middle of the clean tracks' `Extraction speed:`; `speed` is
    #: what was asked for. None where the ripper prints no such line.
    measured_speed_x: float | None
    #: v61: whether it read more slowly than the pass before, by those speeds. None:
    #: no speed was asked for, there was nothing to compare, or the fall was too small
    #: to say. Never from `speed`.
    slowed_down: bool | None


class ChaseAttemptBlock(TypedDict):
    """One single re-read of the verified-read chase (TASKS R7, schema 39)."""

    attempt: int
    # The read's EAC CRC32, from its own log's track block; None when it had none.
    eac_crc: str | None
    # `parsers.rip_log.track_accuraterip_verified` of this read: either version
    # matched at confidence >= 1, the one definition of verified.
    accuraterip_verified: bool
    accuraterip_v1_confidence: int | None
    accuraterip_v2_confidence: int | None
    # The read's exit status; None when it was never reaped.
    exit_code: int | None
    kept: bool
    # Schema 45 (round 39, G1): what another surface needs to print "chase
    # attempt k" with its time. `seconds`: this attempt's wall-clock time, from
    # the moment the read was asked for to the moment its result was judged
    # (container start included); `chase_elapsed_seconds`: the chase's total
    # when this attempt ended, the figure the time budget is checked against;
    # `read_seconds`: the read's own `Elapsed:` from its log, None where the
    # build prints none. Each None when not measured, never 0.
    seconds: NotRequired[float | None]
    chase_elapsed_seconds: NotRequired[float | None]
    read_seconds: NotRequired[float | None]


class RepairCheckTrackBlock(TypedDict):
    """One track as the CTDB repair would leave it (`ctdb/repair_first.py`)."""

    track: int
    samples_corrected: int
    pcm_crc32_after: str
    # The confidence AccurateRip holds the corrected track at; None: not matched.
    accuraterip_v1_confidence: int | None
    accuraterip_v2_confidence: int | None


class RepairCheckBlock(TypedDict):
    """Whether a CTDB repair would do instead of re-reads, asked before them.

    A forecast, worked out in memory: what the repair DID is `ctdb.repair`.
    """

    confirmed: bool
    # Why the tracks were read again all the same; None when `confirmed`.
    reason: str | None
    entry_id: str | None
    entry_confidence: int | None
    # The check's own wall-clock time, both database lookups included.
    seconds: float | None
    tracks: list[RepairCheckTrackBlock]


class RebuiltSecondBlock(TypedDict):
    """One second the reads disputed, and the reads it was taken from."""

    second: int  # counted from 0, as the ripper's log counts
    ways: int
    reads: list[str]


class RebuildBlock(TypedDict):
    """Schema 61: a track put together from its wrong reads (TASKS R448).

    ``found`` is True only when the album's file is that track. ``reads`` and
    ``mixes`` are how many reads were compared and how many tracks their seconds
    make; ``left_out`` names each read that could not be, with why.
    """

    found: bool
    reads: int
    mixes: int
    reason: str  # why there is none; "" when found
    seconds: list[RebuiltSecondBlock]
    accuraterip_v1: str | None
    accuraterip_v2: str | None
    left_out: list[str]


class VerifiedReadChaseBlock(TypedDict):
    """The verified-read chase of one track (`verified_read_chase.py`, TASKS R7)."""

    # `verified_read_chase.CHASE_*`: kept a verified read, none verified, stopped,
    # or skipped because the reads did not vary (or could not be compared), or
    # because a CTDB repair both databases confirm was found first (schema 61);
    # or a track put together from the reads (`rebuild`, schema 61).
    outcome: str
    attempt_limit: int
    # How many different values the drive returned for this track, as far as
    # the logs show (a floor); None when no two values could be compared.
    distinct_reads_seen: int | None
    attempts: list[ChaseAttemptBlock]
    # The attempt whose read was kept; for a rebuilt track, the attempt after which
    # its reads made it, 0 when the reads made before the chase already did.
    kept_attempt: int | None
    # Schema 45 (round 39, G1; `chase_budget.py` rules 1 to 3). Every producer
    # since writes all of them; a record from before has none.
    # `verified_read_chase.CHASE_AFTER_*`: the pass whose kept read the chase
    # tried to better, `securing_pass` or `album_pass` (Archival Exact).
    after: NotRequired[str]
    # `chase_budget.LIMIT_FROM_*`: `repeat_limit` (the user's -r, at most 5) or
    # `high_confidence` (16, for a top entry at confidence 10 or more).
    attempt_limit_reason: NotRequired[str]
    # AccurateRip's top-entry confidence for the track (`max confidence:`).
    accuraterip_top_confidence: NotRequired[int | None]
    # Rule 2's inputs and result, in seconds: the track's length, the album
    # pass's read time, and the budget, max(5 x length, 2 x read time). The
    # budget is None when the length is not stated (the count alone bounds).
    track_seconds: NotRequired[float | None]
    album_read_seconds: NotRequired[float | None]
    time_budget_seconds: NotRequired[float | None]
    # The chase's whole wall-clock time; None for a skipped chase.
    elapsed_seconds: NotRequired[float | None]
    # `verified_read_chase.STOPPED_*`: what ended a chase that kept nothing
    # (`attempt_limit`, `time_budget`, `cancelled`, `read_did_not_start`); None
    # when a read was kept, and for a skipped chase.
    stopped_reason: NotRequired[str | None]
    # `chase_budget.CACHE_*`: whether each read flushes the drive's cache left
    # by the read before it (`whole_track_read`), cannot be assured to
    # (`not_assured`, a track under 567 sectors), or the length is not stated.
    cache_defeat: NotRequired[str]
    # Schema 61 (TASKS R468): what the check for a repair said. Absent when none
    # was made: Archival exact, a setting off, or a record from before it.
    repair_check: NotRequired[RepairCheckBlock]
    # Schema 61 (TASKS R448): the track put together from its wrong reads, tried
    # after each read. Absent when no read was made, and before it was built.
    rebuild: NotRequired[RebuildBlock]


class RetriedTrackBlock(TypedDict):
    track: int
    # Why the track was re-read: "accuraterip" or "instability"
    # (securing_pass.TRIGGER_*). None when the record predates schema v36, whose
    # reports dropped it in the copy (v0.6.19 to v0.7.109). Schema v36.
    trigger: str | None
    reripped_z: int
    converged: bool
    replaced: bool
    # Why the re-read was kept, when it was: "accuraterip" or "converged"
    # (verdict.REREAD_KEPT_FOR_*). None when it was not kept. Schema v30.
    replaced_because: str | None
    # Which read the album keeps: "first_read", "securing_pass" or
    # "verified_reread" (`verified_read_chase.kept_read`). The worker's record
    # leaves it out; the report always carries it. Schema 39 (TASKS R7).
    kept_read: NotRequired[str]
    # The verified-read chase, when it applied to this track (the kept read was
    # not verified and the disc is in AccurateRip); absent or None otherwise.
    verified_read_chase: NotRequired[VerifiedReadChaseBlock | None]
    # True when this verdict came from a securing pass that was stopped before
    # it finished; such a track's re-read is swapped in only when AccurateRip
    # verified it and its file was written whole (`unfinished_refix.py`). The
    # report always carries it; False for a pass that finished. Schema 40.
    pass_unfinished: NotRequired[bool]
    # Why a stopped pass's finished re-read was NOT swapped in
    # (`unfinished_refix.NOT_REPLACED_*`); None when it was, and for a pass
    # that finished (whose reason is `converged` and `replaced_because`).
    # Schema 40.
    not_replaced_because: NotRequired[str | None]


class SecureReripBlock(TypedDict):
    mode: str
    engaged: bool
    disc_in_accuraterip: bool | None
    skipped_reason: str | None
    interrupted: bool
    # What AccurateRip could say about the disc (`accuraterip_standing.AR_STANDING_*`):
    # in the database, not in it, the lookup failed, or not determined. None when
    # it was not asked (uniform mode, or a refused pass). Report schema 39.
    accuraterip_standing: str | None
    # The tracks whose file is a verified re-read the chase kept (TASKS R7,
    # schema 39), for the EAC-layout log's status line. Empty when none.
    verified_rereads: NotRequired[list[int]]


class ReportReadSpeedBlock(TypedDict, total=False):
    """The report's `read_speed` field.

    This is also what `read_speed_ladder.attempts_to_report` returns — ONE shape,
    not two. An earlier draft had a `total=True` ladder block plus this one, but the
    two are the same field at different moments of being filled in, and keeping both
    meant every producer had to pick.

    EVERY key is optional, which is not laziness: `rip_report._build` folds
    `secure_rerip` into this block, so when the ladder never ran but the
    secure-re-rip provenance exists the value is legitimately
    `{"secure_rerip": {...}}` with no ladder keys at all.
    """

    attempts: list[SpeedPassBlock]
    final_speed: int
    final_speed_label: str
    final_secure_rerip_matches: int
    #: v61 (R456): why the ladder stopped asking for slower passes
    #: (`read_speed_lock`); null while it was free to ask.
    speed_lock_reason: str | None
    escalated: bool
    unresolved: bool
    unstable_tracks: list[int]
    retried_tracks: list[RetriedTrackBlock]
    secure_rerip: SecureReripBlock


class EtaSampleBlock(TypedDict):
    at: str
    elapsed_seconds: int
    overall_percent: float
    read_speed: int
    our_eta_seconds: int | None
    # Which branch of the estimator produced this sample: "computed",
    # "held_no_rate", "held_over_ceiling", "rereading" or "stalled". Read together
    # with `our_eta_seconds` — a held value is a re-shown older measurement, not a
    # fresh one, and without this field the two are indistinguishable in the trace.
    state: str
    # Which kind of cyanrip run produced the sample: "album" or "refix" (the
    # securing re-rip). Written since 0.6.4b13; declared here 2026-10-19.
    pass_kind: str
    # Restart count for the current track's read (0 = first read). Non-zero means a
    # secure re-read is running, which pins the album bar.
    reread_pass: int
    cyanrip_eta: str | None
    track: int | None
    activity: str | None
    # Backfilled by `_eta_trace_block`; omitted when `at`/finish is unparseable.
    actual_remaining_seconds: NotRequired[int]


class EtaTraceBlock(TypedDict):
    note: str
    samples: list[EtaSampleBlock]


class DebugBlock(TypedDict):
    scope: str
    truncated: bool
    lines: list[str]


class DiagnosticItemBlock(TypedDict):
    """One entry in the report's `diagnostics.items` list.

    Mirrors :class:`platterpus.diagnostics.Diagnostic` exactly — one shape, not two.
    The dataclass is the producer and this is its consumed contract; a completeness
    test asserts the field sets match so they cannot drift.
    """

    severity: str
    code: str
    subsystem: str
    message: str
    detail: str | None
    tool: str | None
    argv: list[str] | None
    #: Tri-state: `null` means no child was reaped, which is NOT `0`.
    exit_code: int | None
    at: str | None
    where: str | None
    track: int | None


class DiagnosticsBlock(TypedDict):
    """The report's `diagnostics` block (schema v16) — *"did anything go wrong?"*

    Added on a maintainer directive: *"I want full error and reporting to the output
    log file (JSON) as possible for future debugging… make finding errors easy."*
    Before it, diagnostics were scattered across `outcome.failure_hint`,
    `log_parse.note`, `ctdb.error`, per-track `issues` and the verification blocks —
    each a different shape, none enumerated, so answering the first question a
    support thread asks required knowing where to look.

    The counts and `codes` come FIRST on purpose: a reader who checks only
    `error_count` still learns the thing that matters.
    """

    error_count: int
    warning_count: int
    info_count: int
    #: The most severe severity recorded, or `null` when nothing was.
    worst_severity: str | None
    #: Every distinct code, first-seen order — what *kinds* of thing went wrong.
    codes: list[str]
    #: What period the items cover. The collector is process-wide, so a setup
    #: failure earlier in the same session appears here — useful (it explains an
    #: unapproved ripper) but only if the reader is told, hence this field.
    scope: str
    #: Stated, never implied. A capped list that does not say so reads as complete.
    truncated: bool
    dropped_count: int
    #: The one command that finds every diagnostic in the text log.
    log_grep_hint: str
    items: list[DiagnosticItemBlock]
    #: v42 (TASKS R117): present when the block is scoped to this rip.
    earlier_in_session: NotRequired[EarlierDiagnosticsBlock]


class RipperLogVerificationBlock(TypedDict):
    """The report's `ripper_log_verification` block (schema v18).

    **The one block in this report whose verdict is not ours.** Every other claim
    here is our measurement of our own work; this is the ripper checking its own
    log with its own checksum and its own code. The cyanrip fork found why that
    distinction is load-bearing (round 7 lap 10, H1/J3): our `self_check`'s
    `log_integrity` verified the EAC-style log *we* wrote against a footer *we*
    computed and reported it fine — on a rip that shipped a cyanrip log cyanrip
    itself would reject, because we had appended the auto-fix addendum past its
    `Log FUN512:` line. A closed loop agrees with itself no matter what.

    `verdict` is tri-state: `verified`, `failed`, `not_determined`. The BLOCK
    itself being `None` is a fourth state — the verification never ran at all —
    and none of the three non-`verified` states is a pass.

    `exit_code` is `null` for a child never reaped, never `0`; `argv` is the
    command as spawned; `output` is the verifier's complete output with stderr
    merged. Those three are what make a `failed` verdict checkable rather than an
    accusation the user has to take on trust.
    """

    verdict: str | None
    detail: str | None
    log: str | None
    exit_code: int | None
    argv: list[str]
    output: str | None


class AlbumLoudnessCoverage(TypedDict):
    """What the ripper's album loudness rows were measured over (v26).

    ``state`` is ``whole_disc``, ``part_of_disc`` or ``not_determined``; the
    counts come off cyanrip's ``Rip completed:`` footer and ``interrupted_at`` off
    its ``Interrupted at:`` line. See :mod:`platterpus.album_loudness`.
    """

    state: str
    tracks_finished: int | None
    disc_tracks: int | None
    interrupted_at: str | None


class KernelLinkLine(TypedDict):
    """One kernel line about the drive's SATA link, as the journal gave it."""

    at: str
    message: str


class KernelLinkBlock(TypedDict):
    """v52 (TASKS R254): the kernel's SATA link errors during this rip's window.

    Written by ``kernel_link.link_report_block`` once the post-rip read lands;
    ``state`` says whether the journal was read, so "no errors" is never said of
    a log that was not read. A measurement: it feeds no verification gate.
    """

    state: str
    errors: int
    lines: list[KernelLinkLine]
    lines_elided: int
    since: str | None
    until: str | None
    port: str | None
    problem: str | None
    sentence: str


class RipReport(TypedDict):
    """A complete `.platterpus.json`, schema v18.

    Every key is required: `rip_report._build` returns one fixed dict literal,
    so a successfully-built report always carries all of them (many as None).
    """

    schema_version: int
    generator: GeneratorBlock
    generated_at: str | None
    #: Every problem this rip noticed, in one place (schema v16). Deliberately
    #: near the top of the report: it is the first thing a debugger should read.
    diagnostics: DiagnosticsBlock
    outcome: OutcomeBlock | None
    timing: TimingBlock | None
    environment: EnvironmentBlock | None
    settings: SettingsBlock | None
    disc: DiscBlock | None
    log_creator: str | None
    verdict: VerdictBlock
    rip: RipBlock
    accuraterip_summary: str | None
    partially_accurate_summary: str | None
    #: v20: the ripper's own offset-variant fraction, verbatim. Its denominator means
    #: different things on different fork builds, which is why our sentence above is
    #: derived from the per-track results instead of paraphrasing this.
    partially_accurate_reported: str | None
    disc_duration: str | None
    paranoia_counts: dict[str, int] | None
    read_speed: ReportReadSpeedBlock | None
    eta_trace: EtaTraceBlock | None
    album_loudness: dict[str, str] | None
    #: v26: what `album_loudness` was measured over. cyanrip's "Album" rows cover
    #: whatever audio was read, which is the album only on a whole-disc rip.
    album_loudness_covers: AlbumLoudnessCoverage | None
    health_status: str | None
    #: v42: the ripper's own health sentence for the album pass, verbatim;
    #: `health_status` describes the reads the album keeps.
    ripper_health_status: str | None
    sha256_hash: str | None
    log_checksum: str | None
    log_parse: LogParseBlock
    tracks: list[TrackBlock]
    ctdb: CtdbBlock | None
    #: v61: what an AccurateRip submission would hold; nothing sends it (R459).
    accuraterip_submission: AccurateRipSubmissionBlock
    verification: VerificationBlock
    cover_art: CoverArtBlock | None
    #: v49: HDCD, the de-emphasised copy and the disc image (TASKS R201-R203).
    derived_extras: DerivedExtrasBlock | None
    issues: list[IssueBlock]
    checksums: dict[str, str] | None
    #: relpath -> MD5 of the DECODED audio, read from each FLAC's own
    #: STREAMINFO (schema v24). Distinct from `checksums`, which digests the
    #: container and is therefore invalidated by a legitimate retag. Absent
    #: for non-FLAC outputs and for a file whose value is the spec's all-zero
    #: "not computed" — a missing key means *not determined*, never a
    #: mismatch.
    audio_md5: dict[str, str] | None
    debug: DebugBlock | None
    #: The verdict's DENOMINATOR as a number (schema v12) and the verbatim text of
    #: the companion files written beside the report. Both shipped four schema
    #: versions before they were declared here, which is the same defect this
    #: module's own docstring calls out: a `TypedDict` that under-describes a dict
    #: literal is not a type error, because the emit site is not annotated as the
    #: `TypedDict`, so there is nothing for mypy to compare.
    completeness: CompletenessBlock
    artifacts: ArtifactsBlock | None
    #: v18. `None` when the verification never ran (a cancelled rip, or a report
    #: from a build before it existed) — a distinct state from its `not_determined`
    #: verdict, which means it ran and could not answer.
    ripper_log_verification: RipperLogVerificationBlock | None
    #: v49: cyanrip's own --diagnostics records of the rip, each whole
    #: (`record_embed.py`, TASKS R160); None when no reading was handed over.
    ripper_diagnostics: RipperDiagnosticsBlock | None
    #: v52 (TASKS R254): the kernel's SATA link errors during the rip's window;
    #: None until the post-rip read lands (`kernel_link.py`).
    kernel_link: KernelLinkBlock | None
    #: v56 (TASKS R334, D13 A): a cancelled rip's kept tracks and their checksums
    #: (`kept_tracks.py`); None for a rip that was not cancelled.
    kept_tracks: KeptTracksBlock | None
    #: Added by `write_report` after `_build`, so it is absent from an in-memory
    #: report and present in every written one. See :class:`SelfCheckBlock`.
    self_check: NotRequired[SelfCheckBlock]


class MinimalRipReport(TypedDict):
    """The never-raises fallback envelope `build_report` emits if `_build` throws.

    A DIFFERENT shape from `RipReport` — only three keys — so `build_report`
    returns `RipReport | MinimalRipReport` rather than making 26 keys optional.
    """

    schema_version: int
    generator: GeneratorBlock
    error: str


class ArtifactEntry(TypedDict):
    """One companion text file, embedded verbatim in the report (schema v12).

    Always answers the same questions in the same shape so a reader never has
    to distinguish "key missing" from "file missing". ``sha256`` digests the
    BYTES ON DISK, not the possibly-truncated ``text`` — a digest of something
    no file ever contained would be worse than none. ``error`` appears only on
    a failure (unreadable, or a suffix the embedder refuses).
    """

    path: str | None
    exists: bool
    source: NotRequired[str]
    bytes: NotRequired[int]
    sha256: NotRequired[str]
    truncated: NotRequired[bool]
    text: NotRequired[str]
    error: NotRequired[str]
    #: True when ``error`` is simply "the file is not there", as opposed to
    #: unreadable or a refused suffix. Added 2026-09-15: the embedder already drew
    #: this distinction for its own log line and recorded it nowhere, so every
    #: reader downstream would have had to match errno text to tell an OPTIONAL
    #: artifact's healthy absence from a real failure — and none did.
    missing: NotRequired[bool]


class ArtifactsBlock(TypedDict):
    """The files written beside the report, so one upload is enough."""

    note: str
    rip_log: ArtifactEntry
    ripper_stdout: ArtifactEntry
    eac_log: ArtifactEntry
    cue: ArtifactEntry
    #: The auto-fix addendum, which SUPERSEDES part of `rip_log` — added 2026-08-05
    #: after it turned out to be the one companion file this block omitted, while
    #: its own note promised the report was enough on its own.
    addendum: ArtifactEntry


class SelfCheckFindingBlock(TypedDict):
    """One finding from the post-rip self-audit (`rip_audit.CHECKS`)."""

    check: str
    level: str
    message: str


class SelfCheckBlock(TypedDict):
    """The app auditing its own work at the moment the rip finishes.

    **Added by `write_report`, not by `_build`** — one of its checks stats the audio
    files, and `_build` is pure by contract. That is a legitimate split and it is also
    why this block went undeclared: the completeness sweep in
    `tests/test_report_types_completeness.py` built a report through `build_report` and
    compared *that* against :class:`RipReport`, so a key the **writer** adds was
    invisible to it. Found by reading a real rig artifact (2026-08-04), which had 32
    top-level keys where the builder produces 31 — *"am I verifying the behaviour, or
    my stand-in's behaviour?"*, answered by the artifact. The sweep now reads a written
    file.
    """

    schema: int
    checks_run: list[str]
    checks_skipped: list[str]
    worst: str
    findings: list[SelfCheckFindingBlock]


class VerificationCompletenessBlock(TypedDict):
    """Did every post-rip check the rip asked for leave a result (schema v39)?

    Built by :func:`platterpus.verification_gates.verification_completeness` from
    the corrected gates and the result blocks, never from the settings. Added for
    the unattended give-up, whose report read complete while its CTDB, FLAC and
    cover-art steps were still running when the process ended (TASKS.md P2 #5).
    """

    complete: bool | None
    not_run: list[str]
    without_result: list[str]
    cut_short: bool
    cut_short_steps: list[str]
    note: str


class CompletenessBlock(TypedDict):
    """The verdict's denominator, as a number rather than English prose.

    ``tracks_expected`` is what the rip was ASKED for — the disc's track count,
    or fewer when the user ticked a subset. ``None`` means it was not known to
    the writer; that is explicitly NOT a claim that the rip was whole, which is
    why ``complete`` is tri-state rather than defaulting to True.
    """

    tracks_expected: int | None
    tracks_in_report: int
    complete: bool | None
    note: str
    #: The post-rip checks, beside the tracks: ``complete`` above is about tracks
    #: only, and a reader of this block needs both answers in one place.
    verification: VerificationCompletenessBlock
