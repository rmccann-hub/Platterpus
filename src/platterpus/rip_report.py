"""Machine-readable (JSON) rip report — the structured companion to the log.

Deep-research lesson (docs/ux-design-principles.md #2, "two outputs every
time"): a trustworthy tool should emit both a human-readable narrative *and* a
machine-readable structure, so the result can be re-verified, fed to QA/repair
tooling, or attached to a support thread later. Platterpus already has the human
log (the backend's `.log`); this adds the JSON.

`build_report` is pure and **never raises** (mirrors the parser/renderer
discipline): a malformed or partial ``RipLog`` yields a best-effort report with
a valid envelope rather than blowing up the post-rip path. The whole-disc
verdict reuses :func:`platterpus.verdict.accuraterip_verdict` and the per-track
flag reuses :func:`track_accuraterip_verified`, so the JSON can never disagree
with the on-screen banner about what "verified" means.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Collection, Sequence
from pathlib import Path
from typing import Final

from platterpus import (
    __version__,
    album_loudness,
    build_info,
    diagnostics,
    disc_mcn,
    filled_in,
    kept_tracks,
    media_change,
    moved_track,
    secure_rereads_footer,
    sibling_names,
    track_place,
    unrecognised_output,
    written_whole,
)
from platterpus import other_reads as other_reads_line
from platterpus import ripper_track_notes as track_notes
from platterpus.accurate_stream_measured import (
    report_block as accurate_stream_measured_block,
)
from platterpus.accuraterip_submission import accuraterip_submission_block
from platterpus.atomic_write import atomic_write_text
from platterpus.cancel_cause import outcome_block as cancel_outcome_block
from platterpus.cancel_cause import sentence_from_outcome
from platterpus.ctdb.coverage import NOT_WHOLE_DISC_VERDICT
from platterpus.ctdb.submission_record import submission_block
from platterpus.derived_extras_blocks import extra_format_findings
from platterpus.diagnostics_scope import scoped_to_rip
from platterpus.disc_identity import IDENTITY_MISMATCH, check_disc_identity
from platterpus.error_positions import ISSUE_REPORTED as ERROR_POSITIONS_REPORTED
from platterpus.error_positions import findings as error_position_findings
from platterpus.failed_reads_report import findings as failed_read_findings
from platterpus.first_pass_reread import FirstPassReread
from platterpus.first_pass_reread import sentences as first_pass_sentences
from platterpus.handshake_approval import (
    RipperApproval,
    approve_rip_log,
    cross_check_note,
)
from platterpus.isrc_provenance import findings as isrc_findings
from platterpus.kept_read import NOT_PRESENT as KEPT_READ_NOT_PRESENT
from platterpus.kernel_link import link_report_block
from platterpus.paranoia_scope import counts_block
from platterpus.parsers import pregap_peak
from platterpus.parsers.cyanrip_final_tags import (
    final_tags_block,
    final_tags_findings,
)
from platterpus.parsers.cyanrip_run_notes import speed_at_exit_findings
from platterpus.parsers.rip_log import (
    DRIVE_FACT_NOT_PRESENT,
    RECORDABLE_CDRW,
    RECORDABLE_DISC_STATES,
    track_accuraterip_verified,
    tracks_needing_heavy_reread,
)
from platterpus.pregap_reread import read_reread as read_pregap_reread
from platterpus.pregap_reread import report_block as pregap_reread_block
from platterpus.pregap_search import read_search as read_pregap_search
from platterpus.pregap_search import report_block as pregap_search_block
from platterpus.read_offset_check import OffsetLookup, check_read_offset
from platterpus.read_offset_check import issue_for as read_offset_issue
from platterpus.record_embed import EmbeddedRecord, album_record
from platterpus.record_embed import report_block as ripper_diagnostics_block
from platterpus.record_encode_failures import (
    count_for,
    encode_failures,
    encode_failures_block,
)
from platterpus.record_fate import RecordFate, missing_issue, outcome_block
from platterpus.replaced_read_errors import errors_in_replaced_reads_of
from platterpus.report_types import (
    ArtifactsBlock,
    DebugBlock,
    EnvironmentBlock,
    FirstPassRereadBlock,
    KeptReadBlock,
    LimitStopBlock,
    NameShortenedEntry,
    PregapRereadsEntry,
    PregapSearchesEntry,
    ReportReadSpeedBlock,
    SecureReripBlock,
    TimingBlock,
    TrackRecordBlock,
)
from platterpus.reread_limit import STOPPED_BY as REREAD_STOPPED_BY
from platterpus.reread_limit import TIME_LIMIT_NOT_PRESENT
from platterpus.rip_health import effective_health_status, health_findings
from platterpus.rip_pass_exit import SECURING_EXIT_KEY, SECURING_STARTED_KEY
from platterpus.ripper_ending import RipperEnding, report_block
from platterpus.ripper_exit_class import classify_exit
from platterpus.ripper_identity import RipperIdentity, identify_ripper
from platterpus.securing_exit import exits_block
from platterpus.session_gap import report_block as session_gap_block
from platterpus.track_proof import (
    PROOF_CTDB,
    TrackProof,
    ctdb_tracks_by_number,
    track_proof,
    track_proof_among,
    verified_reread_numbers,
)
from platterpus.track_record import (
    RECORD_REPAIRED,
    record_block,
    track_record,
    track_record_among,
)
from platterpus.track_record_sources import (
    chase_attempts_by_track,
    keeps_finished_tracks,
    repaired_tracks_by_number,
)
from platterpus.tray_lock_report import findings as tray_lock_findings
from platterpus.tray_lock_report import (
    lock_at_exit_block,
    lock_at_exit_findings,
)
from platterpus.tray_lock_report import report_block as tray_lock_block
from platterpus.unreadable_track import unreadable_tracks
from platterpus.unreadable_words import UnreadableBlock
from platterpus.unreadable_words import block_for as unreadable_block
from platterpus.unreadable_words import findings as unreadable_findings
from platterpus.user_settings import user_settings
from platterpus.verdict import (
    VERDICT_BASIS_READS_AGREE,
    accuraterip_verdict,
    apply_downgrades,
    reads_agree_without_accuraterip,
    track_accuraterip_contradiction,
)
from platterpus.verification_gates import (
    CUT_SHORT_GATE,
    ISSUE_VERIFICATION_CUT_SHORT,
    cut_short_issue_message,
    gates_from_results,
    verification_completeness,
)

log = logging.getLogger(__name__)


def _atomic_write_text(target: Path, text: str) -> None:
    """Write ``text`` to ``target`` atomically AND durably.

    Crash-safety (it.12): the report is re-written repeatedly as post-rip checks
    finish, so a torn/truncated ``.platterpus.json`` would be easy to hit on a
    crash or power loss. Delegates to ``atomic_write`` (temp → fsync →
    ``os.replace`` → parent-dir fsync), so a reader ever sees either the complete
    old file or the complete new file. Raises ``OSError`` on failure; the callers
    keep the best-effort/never-raise contract by catching it, and a stray temp
    from a failed write is cleaned up here.
    """
    try:
        atomic_write_text(target, text)
    except OSError:
        # Don't leave a stray temp behind on a failed write.
        try:
            target.with_name(sibling_names.atomic_temp_name(target.name)).unlink()
        except OSError:
            pass
        raise


# Bump when the JSON shape changes in a way a consumer must notice.
# v2 (0.4.5): added the `verification` block (FLAC-integrity + transcode outcomes
# beside CTDB) and per-file `checksums` — the maintainer's "one debug file" rule
# means everything extra lives here, not in extra sidecars.
# v3 (0.4.6): added `verification.derived` — the per-format proof of the derived
# MP3/WavPack/WAV files (bit-identity for lossless, decode-clean+complete for
# lossy MP3) alongside the FLAC-master checks; and `read_speed` — the adaptive
# read-speed ladder's per-pass history.
# v4 (0.4.7): added `eta_trace` (PC-clock-stamped samples of our ETA + cyanrip's,
# for future ETA modelling) and `read_speed.unstable_tracks` — the tracks whose
# secure re-read never converged (read instability, flagged not auto-re-ripped).
# v5 (0.4.8): added `read_speed.retried_tracks` — the per-track auto-fix history
# (each unstable track re-ripped alone with a harder -Z; whether it then converged
# and whether the improved FLAC replaced the original). `unstable_tracks` now
# lists only tracks the auto-fix could NOT rescue.
# v6 (0.4.9): richer diagnostics for the maintainer's hardware analysis — `rip`
# now carries `speed_changeable` (whether the drive can change read speed; the
# field behind the `-S`-abort fix), and each track carries the extraction metrics
# cyanrip logs: `extraction_speed` (×), `extraction_quality` (%), `pre_emphasis`,
# and `peak_level`. All were already parsed; v6 just surfaces them so a re-rip's
# JSON reports back everything the log reveals.
# v7 (0.4.10): "one file explains a rip" — the report now records the *process*
# result and everything a triager asks for, all additive keys:
#   * `outcome` — success/cancelled/failed + a failure hint + whether the
#     auto-heal (re-rip as unknown) fired (the actual process result; the older
#     `verdict`/`health_status` are AccurateRip/log-derived, not that).
#   * `settings` — what the GUI *asked for* (output format, cover-art mode, the
#     secure-re-rip config, and the read offset {configured, applied, effective}
#     — the log shows `0` whether the offset was truly 0 or configured-but-off).
#   * `disc` — provenance: unknown-mode + the MusicBrainz release id.
#   * `environment` — Python / OS / PySide6 / install channel (+ per-dependency
#     versions & paths, filled by the GUI from the launch-time dependency probe).
#   * `generator.build_fingerprint` — the build's git short-SHA (or "source"),
#     so a report is traceable to an exact build (debug only; NOT EAC parity).
#   * `verification.gates` — turns an ambiguous `null` sub-block into an explicit
#     "ran"/"disabled"/"backend self-verifies"/"flac-only" so a missing check is
#     never confused with a failed one.
#   * `cover_art` — the structured front-cover result (found / why-not / embedded).
#   * `read_speed.secure_rerip` — why the dynamic secure re-rip did or didn't run.
#   * `log_parse` — whether the human log parsed cleanly (flags a degraded read).
#   * `issues` — one consolidated, severity-tagged "what went wrong" list a
#     triager opens first (empty on a clean rip).
# v9 (0.4.24): re-rip trust support, all additive:
#   * `rip.musicbrainz_disc_id` / `rip.cddb_id` — the TOC-derived disc IDs, the
#     truest "same physical disc" key (stable across re-rips, independent of any
#     MusicBrainz *release* edit). The re-rip comparison (rip_compare) keys on
#     them, so a report is self-sufficient for that diff.
#   * each track now serializes `secure_rerip_converged` (was parsed but dropped)
#     beside `rip_count`, so the read-effort signal is in the machine record.
#   * `issues` can now carry a `heavy_reread` warning — tracks that needed
#     unusually heavy re-reading (or a -Z that never converged) even when they
#     ultimately matched AccurateRip: the earliest in-rip "this may not be
#     reproducible" hint (see parsers.rip_log.tracks_needing_heavy_reread).
#
# NOT a version bump: `issues` gained a `tagging_failed` code (2026-07-31). A new
# code inside an existing, already-declared list shape is additive in a way no
# consumer can trip over — every reader iterates `issues` — whereas a new
# top-level or `verification` key changes a key set that consumers and tests pin
# exactly. Bump the version for a shape change, not for a new value in one.
# v10 (0.5.20): five per-track facts the parser already read and this file
# dropped, so the JSON stops being less complete than the human-readable log it
# sits beside:
#   * `appended_silence_frames` — frames of *fabricated silence* the ripper
#     appended because it could not read that far. The important one: deployed
#     cyanrip 0.9.3 prints it (last track, overread off) and both committed
#     reference rips contain it, so this was a live omission, not fork
#     preparation. It reached the EAC-layout log and never the machine record.
#   * `start_sector` / `end_sector` / `pregap_sectors` — absolute disc geometry.
#     EAC's "TOC of the extracted CD" is derived from these exactly; without
#     them the JSON could not rebuild a table the `.log` already shows.
#   * `extraction_elapsed_seconds` — fork-only, None on 0.9.3. Serialized now so
#     the fork's output lands in the report the day the fork ships, rather than
#     being parsed into a field nothing writes down.
# v11 (0.5.21): two corrections to v10, both found by running the maintainer's
# cyanrip fork's real output through the parser:
#   * `pregap_start_lsn` added, and `pregap_sectors` now means what its name says.
#     v10 serialized cyanrip's "Pregap LSN:" row — an ABSOLUTE position — under
#     `pregap_sectors`, and every consumer rendered it as a length. On the
#     reference pressing that is an 89x over-claim in the EAC "Pre-gap length"
#     row. The length is now derived as `start_sector - pregap_start_lsn`, which
#     is exactly how cyanrip computes the duration it prints itself.
#   * the disc-level `c2_pointers`, `paranoia_level` and `overread_mode` — read
#     from the log and rendered into the EAC-layout artifact, but absent from the
#     machine record, so an automated consumer could not see what the rip did.
# v12 (0.5.22): make the JSON genuinely the only file worth uploading. The
# maintainer's instruction, after a hardware round in which every diagnosis
# began by asking for a second file: "just assume I can only upload the json
# file, put all [the tests] in there that you need" (2026-08-01).
#   * `artifacts` — the verbatim text of the three companion files written
#     beside the report (cyanrip's own `.log`, our EAC-layout render, the
#     `.cue`), each with its size and a SHA-256 of the bytes on disk. Text only,
#     enforced by an extension allowlist — never audio (critical rule #8). A
#     file that is absent says so rather than being omitted: "cyanrip wrote no
#     cue" and "we didn't look" are different findings, and a zero-byte cue
#     after a cancelled rip is invisible in a summary and obvious in a byte
#     count (both were real, 2026-08-01).
#   * `completeness` — `tracks_expected` / `tracks_in_report` / `complete`. The
#     disc's track count reached this builder already, but only to *feed* the
#     verdict; it was never written down, so the JSON's only track count was
#     `len(tracks)` — the log's own list, which a cancel shrinks. A reader had
#     to parse English out of `verdict.message` to learn that a 2-track report
#     described a 14-track disc. This is the same missing denominator that has
#     now been corrected on four surfaces; recording it as a number is what
#     stops a fifth.
# v20: `partially_accurate_reported` — the ripper's own offset-variant fraction,
#     verbatim, beside our own derived sentence about it. Added because the fraction's
#     DENOMINATOR changed meaning between fork builds (`1/1` up to `e61e75a`, `1/14`
#     from `f5e11ba`, same disc, same track) while our sentence asserted the old
#     meaning in prose. The sentence is now counted from the per-track results, and
#     this field preserves what the binary actually printed — two logs of one disc
#     from two builds are not comparable without it.
# v21: `eta_trace.samples[].state` and `.reread_pass`. Before this, only the branch
#     that made a FRESH rate measurement recorded a sample, so the trace went silent
#     on the hold and stall paths — the b8 rig trace has a 541-second and a
#     400-second hole, both landing exactly on the minutes the estimator was
#     misbehaving, which is how the peak reading became un-analysable from the
#     artifact. Every branch records now, and `state` is what keeps that honest: a
#     re-shown older estimate is labelled `held_*`, a pinned album bar during a
#     secure re-read is `rereading`, and only `computed` is a measurement.
# v15: `ripper_handshake_approval` / `_detail` / `_approved_build` /
# `_approved_for_platterpus` / `_approved_by_round` — whether the ripper that
# produced THIS rip is the build both projects affirmatively verified, checked at
# rip time rather than only by CI. Tri-state; `not_determined` is not a pass.
# v14: `rip_completed` / `_tracks` / `_total` / `_reason` and `invoked_as` —
#     the ripper's own completion verdict and the argv it reports receiving.
#     Both were being PARSED and then not serialized, which the embedded
#     self-check caught the first time it ran: it reported "footer absent" for
#     a log that plainly had one. Also adds the `self_check` block itself.
# v13: `ripper_is_platterpus_fork` / `ripper_identity` / `ripper_identity_detail`.
#     `ripper_build` was already recorded, but it is a raw tag — a consumer had
#     to know which strings mean "the Platterpus fork" to use it, and nothing
#     said so. The classified answer is tri-state (`true` / `false` / `null`)
#     because "we could not tell which binary" is a real and common outcome, and
#     collapsing it to `false` would assert an unmodified upstream build we have
#     no evidence for — the exact shape of bug this project has now shipped three
#     times (`Accurip: disabled`, the all-zero CRC, `Pregap LSN: unknown`).
# v23: `settings.rip_goal` becomes DERIVED from the six preset fields instead of
#     read back from `config.rip_goal`, and `settings.rip_goal_stored` appears only
#     when the stored label disagreed. `rip_goal` is a *label for a bundle of
#     fields* and nothing kept the two in step — a hand-edited config.toml, a field
#     changed outside `apply_preset`, or a config written before the field existed
#     all leave a stale label. The Settings dialog had always re-derived (so the
#     screen was right); the report wrote the stored string, so a rip's permanent
#     record could name a goal its own settings never matched. Both values are now
#     present when they differ, because the disagreement is itself the finding.
# v22: `rip.ripper_release_id` — the MusicBrainz release id the ripper RESOLVED AND
#     USED, off its own header, plus the `issues` comparison against the id we sent.
#     Previously in the ignored table with a recorded reason ("our own input reflected;
#     `Invoked as:` is a better witness for an argv disagreement"), which was true of
#     the argv question and did not cover a different one: we hand the whole tag set as
#     ONE colon-delimited `-a` blob, so what the ripper received and what it parsed are
#     separate claims and only the first was recorded. The comparison is what makes
#     either number more than a record — it also checks `-N` really suppressed the
#     ripper's own lookup (Critical rule #5) at the artifact instead of on trust.
# v25: `settings.every_setting` — EVERY user setting the rip ran under, derived from
#     the `Config` dataclass (all fields but the app's own bookkeeping), not listed
#     by hand. The block above it names the dozen fields that shape the rip; this one
#     is the double check the maintainer asked for (2026-09-23: *"the test should
#     report all to you moving forward… with all setting flag possible"*). A setting
#     added tomorrow appears here tomorrow, instead of whenever somebody remembers to
#     add it to a list — the hand-kept list is exactly what let `library_dir`,
#     `notify_on_completion` and eleven others go unrecorded.
# v26: `album_loudness_covers` — what the album loudness figures were measured
#     over (`whole_disc` / `part_of_disc` / `not_determined`), off the log's own
#     `Rip completed:` footer and `Interrupted at:` line. cyanrip's "Album" rows
#     cover whatever audio was read, and an interrupted rip printed an "Album
#     integrated loudness" for 40% of one track (the fork, round 26 lap 4). The
#     figures are unchanged; the key says what they describe.
# v27: `environment.dependencies_measured_at` — when the dependency versions in
#     `environment.dependencies` were measured. The probe runs at launch and on
#     request, so in a long session they can be hours old, and a tool updated in
#     between would otherwise read as the version that ripped the disc.
# v28: `disc.tag_control_characters_replaced` — the tag-only fields (genre, label,
#     catalog number, barcode, year, ISRC, release id) whose control characters were
#     replaced with a space before the rip, with a count each. Maintainer decision
#     D14: those values come from MusicBrainz and cannot be edited, so a stray
#     newline is replaced rather than refused, and the record says so.
# v29: `disc.eac_log_signature_lines_defused` — lines of the EAC-layout log a
#      metadata value had shaped like a log signature, as rewritten so the log
#      cannot read as EAC-signed (D16, KDD-38), with an `info` issue beside it.
#      Same field, same type, from 2026-10-07 also a line shaped like EAC's or
#      XLD's first line (`EAC extraction logfile from`), which a logchecker reads
#      to accept a log as theirs; no schema bump, as no reader's parsing changes.
# v30: `read_speed.retried_tracks[].replaced_because` — why the auto-fix kept a
#      re-read (`accuraterip` or `converged`), or null. A re-read is now kept when
#      it matches AccurateRip and the first read did not, even if it did not
#      converge (verdict.reread_supersedes), so `converged: false, replaced: true`
#      is a real record and needs its reason beside it (2026-09-28 Full acceptance run,
#      track 3).
# v31: `outcome.ripper_exit_code` is the ALBUM pass's exit status, and
#      `outcome.securing_pass_started` / `outcome.securing_pass_exit_code` carry the
#      securing pass's. The key held whichever pass ran last, while `status`
#      described the album pass; since ruling C1 (KDD-41) the securing pass also
#      follows an album pass that exited 1, so one report routinely holds both
#      codes and has to say which is which (`rip_pass_exit`).
# v32: `outcome.ripper_record` — cyanrip's own `-j` record of how the album pass
#      ended (`exit_code`, `interrupted`, `interrupted_by`), tri-state, with the
#      record's `state` and every disagreement with our own reading, and the
#      `ripper_record_disagrees` issue. The records reached the report bundle in
#      `a7a631b9` and nothing read them; the handshake register's W6.
# v33: REMOVED, not added — `settings.recompress_flac_after_rip`,
#      `verification.gates.recompress`, the `verification.recompress` block and
#      the `recompress_failed` issue code. They described the "Re-compress
#      FLACs" setting, which the maintainer ruled removed on 2026-10-07: cyanrip
#      already writes FLAC at maximum compression, so the post-rip `flac -8`
#      re-encode could never run, and every report since KDD-18 carried
#      `"disabled"` or `"backend already maxes compression"` beside a null block.
#      A shape change by this file's own rule (a key set consumers and
#      `tests/test_rip_report_completeness.py` pin exactly lost members), so the
#      number moves even though nothing was added. `settings.every_setting` loses
#      the key by itself, being derived from `Config`. Readers in this repo
#      (`uiscript/artifact_grading.settle_state`, the `expect-verification`
#      floor) iterate the gates they find rather than naming them, so a v32
#      report that still carries the keys reads exactly as before.
# v34: `rip.accuraterip_disc_id` and, per track, `data_crc32` and
#      `data_sector_edc` — three facts the cyanrip fork's `.23` (upstream
#      0.9.4-rc3) prints and the parser now reads. The disc's AccurateRip ID is
#      the key its AccurateRip lookup was made under (`AccurateRip ID:`,
#      `cyanrip@aa45b975:src/cyanrip_log.c:1007`), and rc3 changed how it is
#      computed for a disc with a data track, so two reports of one disc can
#      only be compared on AccurateRip if each says which key it asked under. A
#      data track is copied to a `.bin` from `.23`, and its CRC32 and sector-EDC
#      verdict (`:539-548`) are its own fields, never `copy_crc`, which is
#      audio's EAC CRC and feeds the AccurateRip tally. All three are null on
#      every earlier build and every legacy-format log. Also
#      `outcome.securing_pass_record` — what became of the securing pass's own
#      `--diagnostics` record (`state` kept / missing / not_run, `path`, `detail`),
#      and the `securing_pass_record_missing` info issue. The pass runs in a
#      temporary folder deleted when it ends, and until this version its record
#      went with it unsaid: two of the 2026-10-13 Full acceptance run's eleven invocations
#      left none and the bundle's MANIFEST was silent (TASKS R9). The worker now
#      copies it into the rips root, and this block is how the session bundle,
#      which reads reports rather than the worker, names any that is missing.
#      Also `disc.lookup_disc_id` — the disc ID the tags were looked up for (the
#      pre-rip scan's, the one the MusicBrainz lookup used) — and
#      `disc.identity_check` ({status, expected, ripped, detail}), comparing it
#      with the rip log's `rip.musicbrainz_disc_id` (`disc_identity`), tri-state:
#      `match`, `mismatch` or `not_determined`. On a mismatch the `verdict` is
#      downgraded with the reason and the `disc_identity_mismatch` issue (error)
#      is raised; a scan ID with no comparable log ID raises
#      `disc_identity_not_determined` (info). TASKS P1 #1: a disc swapped after
#      the scan was archived under the scanned disc's tags with nothing saying so.
#      All three sets of keys landed in the same unreleased version. Additions only.
# v35: `disc.isrc_provenance` — each track's ISRC as the files carry it beside the
#      disc's own sub-channel reading, from cyanrip's `-j` record of the album
#      pass (`rip.track_state[].isrc_written` / `isrc_disc` / `isrc_disc_reason`,
#      `cyanrip@891c79e:src/diagnostics.c:359-371`): per track `number`,
#      `audio_ripped`, `written`, `disc`, `disc_reason`, `disc_well_formed` (ISO 3901, null with
#      no disc value) and `agreement` (`agree` / `differ` / `disc_only` /
#      `written_only` / `neither` / `not_ripped` / `not_determined`), with the record's `state`
#      and a count of rows not read. Two info issues read it:
#      `isrc_disc_differs` and `isrc_disc_malformed`. The log and the tags carry
#      only the value we pass with `-t`, so the disc's reading reached nothing a
#      user could see (TASKS R20, `isrc_provenance`). Additions only.
#      Same unreleased version, round 35 (R20 part 2, `.24`'s `Disc ISRC:` line
#      and `--prefer-disc-isrc`): per track `disc_isrc`, `disc_isrc_state`
#      (`code` / `none` / `unknown`, empty for a build without the line) and
#      `disc_isrc_reason` from the log; per `isrc_provenance` row `passed` (the
#      code we sent with `-t`, null when not known), and on the block
#      `prefer_disc_isrc_sent` (from the argv as spawned; null with no argv). With
#      `passed` known, `agreement` compares the disc with what we passed, since
#      under the option the files carry the disc's code. Additions only.
# v36: `read_speed.retried_tracks[].trigger` RESTORED — why each track was re-read
#      (`accuraterip` / `instability`, `securing_pass.TRIGGER_*`), or null. The
#      worker always wrote it (v23 reports carry it), but the field-by-field copy
#      in `read_speed_ladder.attempts_to_report` (v0.6.19) did not name it, so
#      every report since dropped it, and a supersede rebuilt from the report
#      said "did not read consistently" of a track re-read for AccurateRip. Found
#      2026-10-19 by typing the worker's record as `RetriedTrackBlock`. Additions only.
# v37: per track `beyond_disc_frames_refused` and `beyond_disc_frames`, from the
#      log's `Beyond disc: N of M frames refused (written as silence)` line
#      (`.24`+, printed only under `-O`, `cyanrip@93afa15:src/cyanrip_log.c:481`,
#      TASKS R26): of the M frames the track read from outside the disc, the N
#      the drive refused and the ripper wrote as silence. Both null when the line
#      is absent (an earlier build, `-O` off, a track that read nothing outside
#      the disc), never 0. A positive N raises the `beyond_disc_frames_refused`
#      info issue: the track's edge holds silence that is not disc audio, in a
#      rip that asked to read it. v35 shipped in 0.7.108, so this is a new
#      number. Additions only.
# v38: `ctdb.best_confidence`, `ctdb.total_confidence` and `ctdb.outvoted`. A
#      MATCH whose entry is weaker than the strongest entry for the TOC is
#      `outvoted`, and is no longer `trustworthy`, so its message and the results
#      pane say "matched N of M submissions; K disagree" in amber instead of a
#      green "verified" (the claude-code-skills audit check of 2026-10-19, P1:
#      8 of 26 reference-disc rips matched a confidence-1 entry against one of
#      about 1,405). v37 shipped in 0.7.109, so this is a new number. Additions
#      only, and one field's meaning narrowed: `trustworthy` is false for an
#      outvoted match.
# v39: the second read of a disc AccurateRip can't vouch for (the owner's word
#      of 2026-10-20). v38 shipped in 0.7.110, so this is a new number. `verdict.basis` names the evidence the verdict rests on:
#      `"reads_agree"` when nothing matched AccurateRip and every track's repeated
#      reads agreed, else null. `read_speed.secure_rerip.accuraterip_standing`
#      records what AccurateRip could say (`in_database`, `not_in_database`,
#      `lookup_failed`, `not_determined`), and `retried_tracks[].trigger` gains
#      `"second_read"`. Additions only.
#      Same unreleased version, round 35 (the fork's exit classes from `.25`,
#      release 36, provider contract P4): `outcome.ripper_exit_class` reads the
#      album pass's exit code by the build that ran (`ok`, `refused` for 64,
#      `disc_or_drive` for 74, `signal`, `container_tool` for podman's 125,
#      `failure`, `unclassified` on a build before the classes, `not_determined`
#      with no exit or an unplaceable build; `ripper_exit_class.py`), and
#      `outcome.ripper_exit_build_tag` names the build tag it was read against,
#      from the banner read at spawn, null when none was read. Additions only.
#      Also in v39, still unreleased, so still additions only: the three lines
#      the fork's `.26` adds (round 36 lap 1 S4 to S6, read from their draft at
#      `cyanrip@cef0f629`, confirmed word for word against their lap 1 at `cyanrip@088557c`). `rip.accurate_stream`
#      and `rip.recordable`, each a state with `..._reason` beside it, from the
#      `Accurate stream:` and `Recordable:` header lines
#      (`cyanrip@cef0f629:src/cyanrip_log.c:967-970`); `"not_present"` when the
#      line was not printed, never a negative. Per track `pregap_search_frames`,
#      the two counts when two sub-channel searches of one pre-gap disagreed
#      (`:432-440`), else null. A CD-R or CD-RW raises the `recordable_disc`
#      info issue, and a disagreement the `pregap_searches_disagree` info issue.
#      Also in v39, additions only: `transcode.replaygain`, for a derived MP3, the
#      ReplayGain tags measured on the MP3s themselves (`tracks_tagged`,
#      `tracks_total`, `album_tagged`, `reasons`), because the FLAC's figures were
#      measured before the lossy encode and are no longer copied; null otherwise.
#      Also in v39, still unreleased, so additions only (TASKS R44, the fork's
#      `.25`, `cyanrip-diagnostics/10`): `disc.error_positions`, read from the
#      album pass's `-j` record by the same reader as `isrc_provenance`. Per
#      track: `state` (`read` / `track_not_read` / `not_present` on a build
#      before `/10` / `not_determined`), `positions` ([{`lsn`, `kind`}], disc
#      sectors where paranoia reported a `read_error` or a `skip`,
#      `cyanrip@5f1d036:src/diagnostics.c:302-307`; null unless read),
#      `read_errors`, `skips`, `error_positions_dropped` (the fork's count of the
#      middle it did not keep past its first and last 500) and
#      `error_positions_not_kept` (ours) BESIDE the list, `complete`,
#      `count_agrees_with_counters` (the list against READERR + SKIP), and
#      `paranoia_all_reads` with its `_state`, the counters over every read. A
#      track with any position raises the `error_positions_reported` warning, and
#      a list that disagrees with its counters `error_positions_count_disagrees`
#      (info). The EAC-layout log is unchanged: its wording goes through the
#      handshake (`error_positions`).
#      Same unreleased version (TASKS P2 #6, the owner's known-fixes item 11):
#      `rip.read_offset_check` says whether the offset the log applied is the
#      AccurateRip drive list's for the drive the log names (`matches`,
#      `differs`, `drive_not_listed`, `not_determined`), names the list's row and
#      value, and records whether this rip's AccurateRip matches re-confirm the
#      offset (KDD-31). `differs` raises the `read_offset_differs_from_accuraterip`
#      warning and `drive_not_listed` the `read_offset_drive_not_listed` info
#      issue (`read_offset_check.py`). Additions only.
#      Same unreleased version, 2026-10-21 (the owner's known-fixes list, items 3
#      and 12): `issues` gains `unverified_paranoia_skips` (a track paranoia
#      skipped on that AccurateRip did not confirm) and
#      `ripper_error_lines_under_zero_summary` (an error line the ripper printed
#      under `Ripping errors: 0`), both warnings; `health_status` names that
#      disagreement instead of reading "No errors occurred"; and
#      `verdict.message` names a track that differs from AccurateRip's entry for
#      a disc in the database, where it said "aren't in the database or didn't
#      match". Additions only.
#      Same unreleased version, TASKS R7 (the verified-read chase,
#      `verified_read_chase.py`): `read_speed.retried_tracks[].kept_read` says
#      which read the album keeps (`first_read`, `securing_pass`,
#      `verified_reread`), and `retried_tracks[].verified_read_chase` records the
#      single reads taken when the kept read failed AccurateRip on a disc it
#      holds (`outcome`, `attempt_limit`, `distinct_reads_seen`, `attempts[]`
#      with each read's `eac_crc`, `accuraterip_verified`, v1/v2 confidence,
#      `exit_code` and `kept`, and `kept_attempt`), null when it did not apply.
#      `read_speed.secure_rerip.verified_rereads` lists the tracks whose file is
#      such a read, present only when there is one; a kept read's
#      `replaced_because` is `accuraterip`. Per track, `secure_rerip_kept_read`
#      (`crc`, `reads`, `accuraterip_confidence`, `last_read_crc`) reads the
#      fork's PROPOSED limit-line clause "kept X, read N times, which AccurateRip
#      matches at confidence C" (round 36 lap 4 S11), null without it, which is
#      every released build. Additions only.
#      Same unreleased version (TASKS R43, 2026-10-21): `ctdb.tracks`, one row per
#      track from CTDB's per-track CRCs (`ctdb/matching.py`): `verdict` (`match`,
#      `differs`, `not_determined`), `confidence` (submissions agreeing),
#      `disagreeing_confidence` and `strongest_disagreeing`, `outvoted`, `our_crc`
#      (the track's CTDB CRC at offset 0), `offset` (where the strongest agreeing
#      entry agreed) and `reason` (why a track is not determined). Null when no
#      CRC of ours was computed. And `ctdb.offset_range` (how far either side
#      the whole-disc CRC was compared; 0 for the aligned CRC alone) with
#      `ctdb.matched_offset` (where the strongest matched entry's pressing sits,
#      0 aligned, null without a match); a MATCH's `confidence` now sums every
#      entry matched at any offset, as CUETools' `Confidence` does. Additions only,
#      and `confidence` widened from one entry to the matched entries.
#      Same unreleased version (TASKS P2 #4 and #5, the owner's known-fixes list
#      of 2026-10-21, item 5: "the record says checks ran that didn't"). **One
#      field's meaning NARROWS:** `verification.gates.*` is now read from the
#      result wherever a result block exists (`verification_gates.py`).
#      `flac_integrity` and `derived` say `"ran — passed"`, `"ran — failed"` or
#      `"not run — <the checker's reason>"` (e.g. `flac` not found) instead of a
#      settings-derived `"ran"`; `ctdb` says `"not run — <message>"` for the
#      `no_decoder` and `lookup_error` verdicts and keeps `"ran"` for a lookup
#      that compared something. A bare `"ran"` now means only "asked for, no
#      result recorded", which the backstop files as
#      `verification_result_missing`. Additions: the gate state
#      `"cut short — the app quit before this check finished"`;
#      `completeness.verification` (`complete` tri-state, `not_run`,
#      `without_result`, `cut_short`, `cut_short_steps`, `note`), computed from
#      the gates and the result blocks; and the `verification_cut_short` warning,
#      written by the unattended quit before the process ends.
# v40: what the fork's `.27` adds (their round 36 lap 7 S5 to S6, read from
#      their source at `cyanrip@709337a`). v39 shipped in 0.7.111 and 0.7.112, so
#      this is a new number. Additions only. Per track `kept_read_began`, the UTC
#      instant the read the track's files carry began, from the `Kept read
#      began:` line below `Elapsed:` (`cyanrip@709337a:src/cyanrip_log.c:
#      670-679`), null unless read, with `kept_read_began_state` beside it
#      (`read`, `unrecognised`, `not_present`; `kept_read.py`). `not_present` is
#      an older build, a data track or a time the ripper could not convert, never
#      "no read".
#      Also v40, the `-j` record's schema `cyanrip-diagnostics/11` (their lap 7
#      S15, proposed in their lap 4 S12; not built yet): per
#      `disc.isrc_provenance` row `disc_read` (which read found the disc's code:
#      `read sub-channel`, `q frames`, `read sub-channel, again`) and
#      `disc_read_state`, and per `disc.error_positions` row `kept_read_began`
#      and `kept_read_began_state`, the record's copy of the log line above
#      (`record_track_v11.py`). States `read`, `not_stated` (null),
#      `unrecognised`, `not_present` (a `/10` record, which reads as before).
#      Also v40: `rip.not_written_whole`, the files `.27`'s footer names below
#      `Encoder errors:` as not written whole by a failed encoder
#      (`cyanrip@709337a:src/cyanrip_log.c:327-345`), screened, null when the
#      log names none, with `rip.not_written_whole_not_kept` counting any past
#      the parse's bound; each raises the `file_not_written_whole` warning,
#      naming the file (`written_whole.py`).
#      Also v40, the fixes from the four Full acceptance runs on 0.7.112 (2026-10-21/22). Additions
#      only. A securing pass that was stopped no longer throws away a re-read
#      AccurateRip verified (run B, track 11, `unfinished_refix.py`):
#      `read_speed.retried_tracks[]` gains `pass_unfinished` (the verdict came
#      from a pass stopped before it finished; False otherwise) and
#      `not_replaced_because` (`block_incomplete`, `accuraterip_did_not_verify`,
#      `file_not_whole`, `copy_failed`; null when swapped in, and for a pass
#      that finished). Such a track's `replaced` is true with
#      `replaced_because: accuraterip`, and `kept_read` says `securing_pass`.
#      Same version (run C): `verification.derived.timed_out_waiting_for_transcode`
#      says the derived-file verify gave up waiting for the transcode, whose
#      `error` then reads "timed out waiting for the transcode to finish" where a
#      fixed 60 s wait used to record "no mp3 files found to verify".
#      Also v40, where a rip differs from CTDB (TASKS R43, the owner's word on
#      numpy of 2026-10-26). Additions only. Per track,
#      `ctdb.tracks[].differences`: one row per entry the parity located a
#      difference against, strongest first, with `entry_id`, `confidence`,
#      `samples` (16-bit values that differ in the track, CUETools' count),
#      `places` (track-relative `mm:ss:ff` or `mm:ss:ff-mm:ss:ff`, EAC's layout),
#      `places_elided` (places beyond the twelve shown, counted) and `text`
#      ("differs in 16 samples @04:04:68,04:05:17,04:11:32"); empty when none.
#      `ctdb.localisation`: `status` (`located`, `not_determined`, `not_needed`),
#      `reason` (why not, e.g. "numpy is not installed") and `entries_tried`
#      (`entry_id`, `confidence`, `status`, `offset`, `samples_located`,
#      `reason`); null when the check never computed our CRCs.
#      Also v40 (the owner's EAC-parity plan of record, 2026-10-26, row 8) per track,
#      `accuraterip_contradiction`: "wrong" when frame 450 matched AccurateRip
#      and the whole track did not, "differs" when it was compared and nothing
#      matched, null otherwise (`verdict.track_accuraterip_contradiction`).
#      Additions only.
#      Also in v40 (row 9): per track, `proof` (`kind`, `line`): which proof the
#      copy has, one of `accuraterip`, `verified_reread`, `ctdb`, `reads_agree`
#      or `none`, in the line the EAC-layout log prints (`track_proof.py`), with
#      CTDB's per-track result, which that log is written before. Additions only.
#      Also in v40 (plan Appendix I, defect 3), a meaning that NARROWS: for a
#      track whose file is a re-read, `extraction_speed`,
#      `extraction_elapsed_seconds`, `paranoia_counts` and `paranoia_scope` are
#      that read's own, null or empty where its log printed none, never the
#      superseded read's.
#      Also v40, additions only: per track `pregap_search`, what `.27`'s
#      sub-channel search saw, from the `Pregap search:` line below `Pregap
#      source:` (their round 36 lap 8 S21; `cyanrip@b2ffd42:src/cyanrip_log.c:
#      476-489`): `state` (`read`, or `unrecognised` with the line's value kept,
#      bounded and screened, in `unrecognised` and every count null), the
#      counts `asked`, `crc_failed`, `no_frame`, `elsewhere`, `no_address`,
#      `shift`, `harder_pass_ran`, `undecided_from`/`undecided_to`, and
#      `summary`, the sentence that names them (`pregap_search.py`). Null when
#      the log printed no line: an older build, an image rip, or a pre-gap the
#      TOC or the lead-in gave, never "no search".
# v41: the fork's PROPOSED `-Z` time limit, `--reread-time-limit SECONDS` (their
#      round 36 lap 10 S11, `cyanrip@52501ed:docs/handshake/round-36-lap-10.md`;
#      not built, and we do not send it), read before any build prints it. v40
#      shipped in 0.7.113, so this is a new number. Additions only. Per track
#      `secure_rerip_limit_stop`: WHICH limit stopped a re-read that did not
#      converge, `stopped_by` (`repeat_limit` or `time_limit`), with
#      `time_limit_seconds`, `repeat_limit_reads` (the `-r` count where the line
#      names it) and `reads` (where it says `after N reads`); null for a track
#      that converged, was never re-read, or whose log names no limit. A track
#      stopped by our clock is a limit we set, never a finding about the disc.
#      And `rip.reread_time_limit_seconds` with `rip.reread_time_limit_state`
#      (`read`, `unrecognised` with the line's value in
#      `rip.reread_time_limit_text`, or `not_present`: no `Re-read limit:` line,
#      which is every rip that did not set the limit).
#      Also v41, still unreleased, so additions only: the `-j` record's
#      `isrc_disc_read` takes a fourth word, `disc image` (the fork's round 36
#      lap 10 S12; not built): the code came from the image's own file through
#      libcdio, and no command reached a drive. Each `disc.isrc_provenance` row
#      gains `disc_read_meaning`, that word's meaning in a sentence
#      (`record_track_v11.ISRC_DISC_READ_MEANINGS`), null unless
#      `disc_read_state` is `read`; an unknown word stays `unrecognised`.
# v42: `outcome.securing_pass_exit_codes` (TASKS R64; the plan of record,
#      Appendix H §3). v41 shipped in 0.7.117, so this is a new number.
#      Additions only. The securing pass's exit status twice, each named for
#      the process it describes: `wrapper` (what we reaped from the host-exported
#      `~/.local/bin/cyanrip`, the same number as `securing_pass_exit_code`) and
#      `reader` (cyanrip's own, from its kept `--diagnostics` record), with
#      `wrapper_is` / `reader_is` saying which is which, `reader_record_state`,
#      `agree` (null unless both are known) and `sentence`. Null when no
#      securing pass ripper was spawned. Disc 1 of 2026-10-21 had 1 and 143
#      (SIGTERM) and neither field said which process each came from
#      (`securing_exit.py`).
#      Also v42, a meaning that WIDENS (TASKS R66): `verified_read_chase.
#      distinct_reads_seen` counts the read a limit-hit loop prints no value
#      for, where the fork's `at most M reads agreed` line proves it (N reads,
#      at most M agreeing, hold at least ceil(N / M) values).
#      Also v42, still unreleased, so additions only (TASKS R62):
#      `outcome.cancelled_by`, who cancelled a cancelled rip, as the caller of
#      the window's one Cancel named itself (`cancel_cause.py`): `by` (`user`,
#      `time_limit`, `run_ended`, `script_step`, or `not_recorded`), `detail`
#      (the script step or the run's reason) and `sentence`. Null unless
#      `status` is `cancelled`. The `rip_cancelled` issue carries the sentence.
#      Disc 1 of 2026-10-21 was cancelled by the run's six-hour limit and said
#      "you cancelled the rip".
#      Also v42, still unreleased (TASKS R59): `ripper_health_status`, the
#      ripper's own health sentence for the album
#      pass, verbatim from the parser ("2 ripping errors"); and `health_status`
#      NARROWS to the reads the album keeps (TASKS R59, run C of 2026-10-22):
#      when every counted error was in a first read the album replaced with a
#      read AccurateRip verified, and each replacement printed no READERR or
#      SKIP of its own, it reads "No errors occurred in the reads kept; the
#      ripper's N ripping error(s) were all in the first read of track(s) …"
#      (`replaced_read_errors.py`). Otherwise both say the same. v41 shipped in
#      0.7.114, so this is a new number.
#      Also v42, still unreleased, so additions only (TASKS R114): per track
#      `first_pass_reread`, the album pass's own `rip_count`,
#      `secure_rerip_converged`, `most_reads_agreed` (with `_exact`),
#      `secure_rerip_kept_read` and `secure_rerip_limit_stop` for a track a
#      securing read replaced; null when nothing replaced them. The track's own
#      fields stay the shipped read's. The 2026-11-03 Full acceptance run's track 3 did not
#      converge after 5 reads and its record kept only the securing pass's 3.
#      Also v42, additions only (TASKS R117): `rip.pregap_searches`, `.28`'s
#      `Pregap searches:` block, one `{track, search}` per searched track, ripped
#      or not, `search` shaped as a track's `pregap_search`; and
#      `rip.names_shortened`, its `Names shortened:` block, `{what, name,
#      rendered_bytes}` per path component shortened to 255 bytes. Null when no
#      block was printed: an older build, or (`.28`) nothing searched or
#      shortened. And `diagnostics` NARROWS to this rip when `timing.started_at`
#      is known: `items` and the counts, `codes` and `worst_severity` hold what
#      was recorded from the rip's start, and `earlier_in_session` (`count`,
#      `codes`, `worst_severity`) counts the session's earlier ones once instead
#      of repeating them (`diagnostics_scope.py`; `scope` says which).
#      Also v42, still unreleased, additions only (review B4, 2026-11-03):
#      `outcome.securing_pass_paranoia_counts`, the securing pass's own disc
#      paranoia block from its kept log, null when none was read; the top-level
#      `paranoia_counts` is the album pass's and left out that second run.
#      Also v42, still unreleased, so additions only (review C4 of the 2026-11-03
#      Full acceptance run): `verification.transcode.encoder_argv`, the ffmpeg argv the first
#      derived file was encoded with, as spawned (null when none encoded), so the
#      encoder and the MP3 quality that reached it are on the record.
# v43: what the fork's `.29` proposes (their round 38 lap 1, S5 and S7 to S10,
#      `cyanrip@f1bcb683:docs/handshake/round-38-lap-01.md`; none built at their
#      pin `3f288fb`), read before any build prints it. v42 shipped in 0.7.118
#      and 0.7.119, so this is a new number. Additions only. `rip.secure_rereads`,
#      the `Secure re-reads:` footer line above `Ripping errors:` under `-Z`
#      (`state` `all_converged` / `some_did_not_converge` / `unrecognised`,
#      `did_not_converge_count`, `did_not_converge_tracks`, `tracks_truncated`,
#      `agrees_with_track_blocks`, `text`), null when not printed; a footer that
#      names other tracks than the track rows raises the
#      `secure_rereads_footer_disagrees` info issue (`secure_rereads_footer.py`).
#      It is never a read error: the speed ladder keys on the drive's count. Per
#      track `pregap_undecided_frames`, `[shorter, longer]` from `Pregap length:
#      A or B frames (undecided)`: a range, with `pregap_state` `unknown` and no
#      length; `filtered` (`state`, `filters`, `text`): the filters that changed
#      the audio after its checksums, raising the `track_audio_filtered` warning;
#      `ripper_cover_art` (`state` `stated_embedded` / `none` / `unrecognised`,
#      `codec`, `saved_as`, `text`): what the ripper's log says the file holds,
#      never our own embedding (`ripper_track_notes.py`). Each null when the log
#      printed no such line. Per `disc.error_positions` row, the `-j` record's
#      `/12` `block_crcs`, a CRC32 per 75 frames of the kept read,
#      position-aligned with null for an unreadable entry, `block_crcs_state`
#      (`read`, `not_stated`, `unrecognised`, `not_present` for `/11` and
#      earlier), `block_crcs_not_read` and `block_crcs_not_kept`
#      (`record_block_crcs.py`).
# v44: `ctdb.repair` (TASKS R43, the CTDB repair built 2026-11-04 on the owner's
#      word). v43 shipped in 0.7.120, so this is a new number. Additions only.
#      Null unless a repair was asked for (`ctdb/repair_run.py`). `status`
#      (`repaired`, `refused`, `failed`: only `repaired` means a file changed) and
#      `reason`; the entry repaired toward (`entry_id`, `confidence`), `offset`
#      in our sign and `cuetools_offset` in CUETools' (the opposite); the whole-
#      disc CTDB CRC at that offset `disc_crc_expected` / `_before` / `_after`;
#      `words`, each correction (`track`, `frame` in the file, `channel` 0 left 1
#      right, `disc_word`, `value` the 16-bit XOR in hex), at most 1,000 with the
#      rest counted in `words_elided`; `tracks`, per rewritten file its `path`,
#      `original_kept_as`, `samples_corrected`, whole-file `pcm_crc32_before` /
#      `_after` (EAC's Copy CRC), the track's CTDB CRC `ctdb_crc_expected` /
#      `_before` (null unless measured) / `_after`, and our own AccurateRip
#      `accuraterip_v1_before` / `v2_before` / `v1_after` / `v2_after`;
#      `encoder_argv` as spawned; `untouched`, what the repair never changes.
#      Also v44, still unreleased, additions only (TASKS R133, 2026-11-05, the
#      automatic repair: no button): `ctdb.after_repair`, the CTDB verify run again
#      on the repaired files after a `repaired` repair (`verdict`, `confidence`,
#      `trustworthy`, `best_confidence`, `total_confidence`, `outvoted`,
#      `matched_offset`, `our_crc`, `matched_crc`, `message`, `tracks` shaped as
#      `ctdb.tracks`), null otherwise. Every other `ctdb` field stays the READ's
#      verdict, measured before the repair. And `settings.ctdb_repair_after_rip`,
#      the repair's switch, frozen at Start.
#      Also v44, still unreleased, additions only (the fork's `.30`, their round
#      38 lap 8 S16 and S17, our lap 9 S10): per track `other_reads`, `.30`'s
#      `Other read:` lines (`reads`, each `state`, `crc`, `count`, `differs`
#      (`seconds` / `not_known` / `not_stated` / `unrecognised`),
#      `differing_seconds` named from 0, `differing_seconds_not_named`,
#      `differing_seconds_total`, `file`, `text`; and `not_kept`), null when no
#      line was printed (`other_reads.py`). Per `disc.error_positions` row the
#      `/13` record's `distinct_reads` (each `eac_crc`, `count`, `last_read`,
#      `kept`, `accurip_v1`, `accurip_v2`, `block_crcs` with its state, `file`,
#      `complete`, `differs_from_kept_in_seconds`), `distinct_reads_state`
#      (`read`, `not_stated` for a track read without -Z, `unrecognised`,
#      `not_present` for `/12` and earlier), `distinct_reads_not_kept` and
#      `distinct_reads_not_read` (`record_reads.py`). And `disc.drive_declared`,
#      the record's `drive_declared` (`record_drive_declared.py`): INQUIRY, GET
#      CONFIGURATION and the four MODE SENSE (10) replies, each `answered`,
#      `length`, `truncated`, `bytes` in hex and `agrees`, and the CD Read
#      feature's bits with `bits_agree_with_bytes`, and `vendor_settings`
#      (`record_vendor_settings.py`); declarations, not measurements.
# v45: per track `record` (round 39's gate G3, "the record", 2026-11-11). v44
#      shipped in 0.7.121, so this is a new number. Additions only. How the
#      copy was verified (`track_record.py`): `kind`, one of `first_read`,
#      `reread`, `kept_at_limit_for_accuraterip`, `accuraterip_guided_convergence`
#      (the fork's `.31` rule: a seam, never written until that build is read),
#      `chase_attempt`, `repaired_from_ctdb` or `not_verified`; `line`, the words
#      the EAC-layout log's `Record:` row prints; `reads_disagree`, tri-state,
#      whether the track's reads gave more than one value; and `repaired`, true
#      when a CTDB repair rewrote the track's file after the read.
#      Also v45, still unreleased (round 39's gate G1, the owner's plan of
#      2026-11-11), additions only and a meaning that WIDENS.
#      Each `read_speed.retried_tracks[].verified_read_chase` gains `after`
#      (`securing_pass`, or `album_pass` for Archival Exact's `-Z` album pass),
#      `attempt_limit_reason` (`repeat_limit`, the user's -r at most 5, or
#      `high_confidence`, 16 for a top AccurateRip entry at confidence 10 or
#      more), `accuraterip_top_confidence`, the time budget's `track_seconds`,
#      `album_read_seconds` and `time_budget_seconds` (max of 5 x the length and
#      2 x the album-pass read time; null without a stated length),
#      `elapsed_seconds`, `stopped_reason` (`attempt_limit`, `time_budget`,
#      `cancelled`, `read_did_not_start`; null when a read was kept or the chase
#      skipped) and `cache_defeat` (`whole_track_read`, `not_assured`,
#      `not_determined`); each attempt gains `seconds`, `chase_elapsed_seconds`
#      and `read_seconds`, so another surface can print "chase attempt k" with
#      its time (`chase_budget.py`). The widening: `outcome: no_read_verified`
#      used to mean every attempt ran; it now means no attempt was verified, and
#      `stopped_reason` says whether the count or the time budget ended it.
#      Also v45, still unreleased, additions only (TASKS R138, round 39's gate G2):
#      each `ctdb.repair.tracks[]` gains `accuraterip_v1_database` and
#      `accuraterip_v2_database`, what AccurateRip's database says of the row's
#      `accuraterip_v*_after` (`answer`: `matched`, `not_in_database` or
#      `not_determined`; `confidence` when matched; `reason` otherwise), null when
#      no lookup was recorded; and `ctdb.repair.accuraterip_lookup`, the one
#      lookup of the disc made after the commit (`state`: `found`,
#      `not_in_database`, `failed` or `not_made`; `url`; `responses_read`;
#      `complete`; `trailing_bytes`, counted, never dropped; `reason`), null when
#      none was attempted (`ctdb/repair_accuraterip.py`). Also v45 (round 39,
#      `.31`): `rip.secure_rereads.state` gains `all_converged_or_matched_accuraterip`.
# v46: `rip.c2_declared` and `rip.c2_declared_reason` (the fork's round 39 lap 3
#      S14). v45 shipped in 0.7.122, so this is a new number. Additions only. What
#      the `C2 errors:` line says the drive's capabilities page DECLARES:
#      `declared_supported`, `not_declared` (the page's silence, never "the drive
#      cannot": the BDR-209D returns C2 pointers its page does not declare, their
#      S11), `unknown` (the query failed), `unrecognised` (the value kept) or
#      `not_present`; read from today's wordings and from both proposed ones,
#      which no build prints yet (`c2_declaration.py`). `c2_pointers` is unchanged.
# v47: `rip.disc_mcn` (TASKS R176; the fork's round 38 lap 3 S17, accepted in
#      our round 38 lap 4 S11). v46 shipped in 0.7.126, so this is a new number.
#      Additions only. cyanrip's `Disc MCN:` row, the disc's catalogue number
#      (`disc_mcn.py`): `state` (`read`, 13 ASCII digits in `value`; `all_zero`,
#      upstream's `0000000000000`, never a catalogue number; `none` or `unknown`,
#      the ripper's word with its parenthetical in `reason`; `unrecognised`, any
#      other shape, kept bounded and screened in `value`; `not_present`, no
#      line), with `value` and `reason` null where empty. Today's builds print
#      the row only when the disc has an MCN; the fork prints it always, with a
#      reason, from the first build after a release of ours that reads it.
# v48: `tracks[].pregap_peak` (TASKS R227; the fork's round 36 lap 1 S17, its
#      wording offered again in its round 43 lap 1 S43). v47 shipped in 0.7.130,
#      so this is a new number. Additions only. How loud the span before track 1
#      is, which cyanrip does not rip (`parsers/pregap_peak.py`): `state` (`read`, with
#      `percent` 0 to 100, `dbfs` where it is a number and `dbfs_text` as given,
#      `note` such as `not ripped`; `unknown`, the ripper's `reason`;
#      `unrecognised`, the kept `value`; `not_present`, no row, every build so
#      far), nulls where empty. Present on every track; only track 1 can carry it.
#      Also `tracks[].appended_silence_samples` (the silence in samples, which
#      only `.36`'s line states; today's counts frames reached) and
#      `prepended_silence_frames`/`_samples`, the same before LSN 0.
# v49: `ripper_diagnostics` (TASKS R160; our status line `j-record-embedded`).
#      v48 shipped in 0.7.132, so this is a new number. Additions only.
#      cyanrip's own --diagnostics records of the rip, each whole: `note`, the
#      sentence saying what a reader may rely on, and `records`, one per pass
#      (`describes`: `album pass`, the last one, and `securing pass`, its kept
#      copy, when one ran), each with `state` (`embedded`, `not_requested`,
#      `absent`, `unreadable`, `unrecognised` or `too_large`), `detail`, the
#      file's name, `bytes` and `sha256` as written, `utf8_valid`, `schema`, and
#      `record`, the parsed record kept whole (every key, value and order; only
#      the whitespace is ours), null unless embedded (`record_embed.py`; at most
#      4 MiB each; chase reads' records stay in the bundle only). Serialised
#      near the end with the other bulk blocks. And `rip.encode_failures`, read
#      from the album pass's record (`record_encode_failures.py`): `state`
#      (`read`, `not_present` before `/8`, `not_determined` with no record),
#      `tracks` (`track`, `encode_failures`), `tracks_failed`, `failures_total`,
#      `log_encoder_failed_tracks` (the footer's `Encoder errors:` count),
#      `agrees_with_log` and `sentence`; per track `encode_failures`, null
#      unless read. Issues `encode_failures_disagree` (the record and the log
#      disagree) and `encode_failures_in_record` (only the record names them).
#      Also v49, still unreleased, additions only (TASKS R192): per track
#      `session_gap`, `.35`'s `Session gap: not determined (...)` line under
#      `End LSN:` (`session_gap.py`): `state` (`not_determined`, or
#      `unrecognised` with the line kept in `text`), `frames_cut`, `reason`,
#      `text`, `end_assumed` (true: `end_sector` is cyanrip's assumption, not a
#      measurement) and `sentence`; null when no line was printed. The
#      `track_end_assumed` info issue, and `record.line` ends with the sentence.
#      Also v49, still unreleased, additions only (TASKS R131): each
#      `disc.error_positions.tracks[]` row gains `reread_by_later_pass`
#      and `kept_read`. The row is the album pass's record, so when a
#      securing pass or a verified-read chase replaced the track's read
#      (`kept_read` `securing_pass` or `verified_reread`), its positions and
#      block CRCs describe a read the file does not hold; `first_read` is the
#      album pass's read in the file. Both null without the worker's record.
#      Also v49, still unreleased, additions only: each
#      `disc.error_positions.tracks[]` row gains `.37`'s
#      `cyanrip-diagnostics/15` keys (the fork's round 44 lap 3 S16 as lap 5 S9
#      amends it, and S17; `record_failed_reads.py`). `failed_reads_state` (`read`,
#      `not_stated` for a track never read, `not_present` for a `/14` or older
#      record, `unrecognised`), `failed_reads` (each read the drive failed: `lsn`,
#      `sectors`, `sense` in hex or null, `sense_key`/`asc`/`ascq` where SPC's
#      form gives them, `sense_reason` where no sense came back, `complete`; null
#      unless read), `failed_reads_dropped` (the fork's count of reads past its
#      64), `failed_reads_not_kept` and `_not_read` (ours); and, under
#      `--read-c2`, `c2_reads_state`, `c2_reads` (`lsn`, `sectors`,
#      `flagged_listed`, `flagged_total`, `complete`; the offsets are counted,
#      not copied), `c2_reads_dropped` and `c2_refused_reads`, null for a track
#      not read with C2. A track whose drive failed a read raises the info issue
#      `drive_failed_reads_reported`. Also `rip.c2_declared` gains the state
#      `read_with_each_sector`, `.37`'s `C2 errors:` line under `--read-c2`.
#      Also v49, still unreleased, additions only: `derived_extras` (TASKS
#      R201, R202, R203). The post-rip step after the format
#      copy, each part null when not asked: `hdcd` (`state` `detected`,
#      `not_detected` or `not_determined`; `decoded` always false, the master is
#      never HDCD-decoded; `detected_tracks`; per track `state`, `peak_extend`,
#      `max_gain_adjustment_db`, `transient_filter`, `detectable_errors`, the
#      filter's `line`, `reason` and, without an answer, the ffmpeg `run`;
#      `adapters/hdcd_detect.py`); `deemphasis` (`outcome` `made`,
#      `no_preemphasis`, `master_already_deemphasised`, `not_determined` or
#      `failed`; `folder`, `flagged`, `copied_unchanged`,
#      `preemphasis_not_stated`, the ffmpeg `filter`, `reason`, failed `files`;
#      `derived_extras.py`); `disc_image` (`style`, `outcome` `built`,
#      `refused`, `failed` or `mismatch`, `reason`, `image`, `cue`, `folder`,
#      `tracks`, `total_frames`, `log_disagrees`, `pcm_matches_tracks`,
#      `verdicts_carry_over`, `encode`, `notes`; `disc_image.py`); and `failed`,
#      a defect in the step itself.
#      Also v49, still unreleased, additions only (R223, our round 44 lap 4
#      S10): `rip.tray_lock`, `.37`'s `Tray lock:` row under `--lock-tray`,
#      which every app rip now sends (`tray_lock_report.py`): `state` (`held`,
#      `not_held`, `unrecognised`, `not_present`), `reason` (cyanrip's words),
#      `sense_key`/`asc`/`ascq` where SPC's form gives them, and `sentence`. A
#      lock not held raises the info issue `tray_lock_not_held`: a measurement
#      of the drive, never a failure. And `disc.tags_from_cd_text` (R206): true
#      when an unknown rip's track list was filled from the disc's CD-TEXT at the
#      user's choice (cells stay editable); false otherwise; null when unknown.
# v50 (TASKS R207, after 0.7.133 shipped v49): `disc.release_found_by`, how the
#      release the rip is tagged from was found, read at Start: `text_search`,
#      `pasted_link` or `barcode` (Rip → Find the release by hand…),
#      `disc_id_lookup` (MusicBrainz matched the disc's ID, the picker included)
#      or `no_release` (an unknown-album rip); null when Start did not read it.
#      Also v50, still unreleased, additions only (TASKS R310):
#      `settings.drive_setup`, frozen at Start like
#      the rest of `settings`: whether the drive's measurements (its
#      declarations, cache verdict and offset search) were taken with what is
#      installed now. `state` (`current`, `stale`, `not_stamped` for a profile
#      measured before stamps existed, `nothing_measured`, `not_determined`),
#      `measured_with_older_setup` (true, false, or null when not determined),
#      `changes` (`what`, `before`, `now` per field that differs: Platterpus,
#      the cyanrip build, the ripping container, the drive's firmware, the Linux
#      kernel), `not_compared` (fields one side did not know), `measured_at` and
#      `last_review_at` (`drive_review.report_block`). A stale profile never
#      blocks a rip; this is how its report says so. Null for a report written
#      outside a rip with no drive (the `--compare` CLI, a test).
#      Also v50, still unreleased, additions only (TASKS R210):
#      `cover_art.embed_resized`, the embedded copy's resize under Settings' size
#      limit (`"3000×3000 to 1000×1000"`), null when embedded as found; the saved
#      cover file is never resized.
#      Also v50, unreleased, additions only: `derived_extras.formats` (TASKS
#      R216), one row per format made beside the Output format's in the same
#      rip: `format`, `extension`,
#      `transcoded`, `error`, `failures` (ffmpeg's words), `encoder_argv`,
#      `lossless`, `verify_checked`, `verify_expected`, `verify_failures`,
#      `verify_mismatches`, `verify_error`, `ok`; null when none was asked
#      for (`extra_formats.py`). A row's failures raise the same `issues` codes the
#      Output format's copy does (`derived_mismatch`,
#      `derived_verify_failed`, `transcode_failed`), naming the format. Each
#      row's `replaygain` (MP3, Opus, Vorbis; null otherwise) and
#      `verification.transcode.replaygain` gain `container` and `tag_set`
#      (`REPLAYGAIN_*`, or `R128_*` for Opus): an Opus or Vorbis copy's
#      loudness is measured on itself since the owner's "Do all" of 2026-12-05.
#      Also v50, unreleased, additions only: `derived_extras.playlists` (TASKS
#      R218), each M3U written beside the tracks: `format` (`flac` or the
#      derived format it lists), `path`, `entries`, `missing` (tracks with no
#      file in that format), `error`; null when not asked for (`playlist.py`).
# v51 (after 0.7.134 shipped v50; the fork's round 45 lap 9 S9): per track
#      `pregap_reread`, `.38`'s `Pregap re-read:` line, printed directly below
#      `Pregap search:` where the formatted-Q search narrowed the pre-gap to
#      one sector without deciding it and cyanrip read that sector again as
#      raw P-W (`pregap_reread.py`): `state` (`read` or `unrecognised`),
#      `lsn`, `reads`, `crc_failed`, `other_sector` (frames that passed the CRC
#      and named another sector), `outcome` (`decided`, `undecided` or
#      `refused`, the drive having refused a read), `unrecognised` (the line's
#      value, bounded and screened, for a wording this build does not read)
#      and `summary`. Null when the log printed no line: an older build, or a
#      search that decided by itself. Additions only.
#      Also v51, still unreleased, additions only (the fork's round 45 lap 9
#      S10): `rip.accurate_stream_measured`, `.38`'s `Accurate stream measured:`
#      header line, printed only under `--measure-accurate-stream`, which the
#      app's rips do not send (`accurate_stream_measured.py`): `state`
#      (`measured`, `not_measured`, `unrecognised`, `not_present`), `lined_up`
#      and `total` (re-reads that lined up byte for byte with the first, of
#      those compared), `clauses` (cyanrip's own clauses after that sentence:
#      shifts, no match, cannot be placed, cached), `reason` (after `not
#      measured:`), `span_lsn`, `flush_sectors`, `flush_lsn` (from the closing
#      parenthesis), `unrecognised` and `sentence`.
# v52 (after 0.7.136 shipped v51; TASKS R254, the owner's word of 2026-12-13
#      after two link resets that day): `kernel_link`, the kernel's SATA link
#      errors about the drive during this rip's own window (`kernel_link.py`,
#      `journalctl -k`, read on a post-rip daemon): `state` (`read` or
#      `not_read`), `errors` (how many lines were link errors), `lines` (each
#      `at` and `message`, head and tail when many), `lines_elided`, `since`
#      and `until` (the window, UTC), `port` (the drive's ATA port), `problem`
#      (why not read) and `sentence`. Null until the check lands. Additions only.
# v53 (after 0.7.137 shipped v52; TASKS R44, the damaged disc of 2026-10-21 and
#      2026-12-14): in each `disc.error_positions` row, `read_errors` and
#      `skips` are paranoia's `READERR` and `SKIP` counters over every read
#      when the row read them, and the list's own counts only otherwise, said
#      by the new `counts_from` (`counters` or `list`): the list is capped at
#      its first and last 500 entries, so track 18's said 1,000 where paranoia
#      counted 2,076. `sectors_listed` counts the distinct sectors the list
#      names (a sector is listed once per report: track 17's 28 entries on 16
#      sectors), and the `error_positions_reported` sentence states the
#      counters and names distinct sectors. And `disc.error_positions.
#      securing_pass`: the same block from the securing pass's own `-j`
#      record, its rows only for the tracks that pass read, each with
#      `kept_read` saying whether the file holds that pass's read; absent when
#      no securing pass record was kept. Its positions raise the same issues,
#      worded as the securing pass's.
#      Also v53, still unreleased, additions only (TASKS R49): per track
#      `unreadable_on_this_drive`, "Not verified: unreadable on this drive",
#      for a track nothing verifies whose re-reads ended at a bound (the repeat
#      limit, our time limit, the securing pass's unverified re-read, or the
#      chase's limits) after paranoia counted a skip or a hard read error
#      (`unreadable_track.py`): `verdict`, `sentence`, `stopped` (`by`, `words`)
#      and `passes`, one per pass that read the track (`name`, `reads`,
#      `seconds` for all its reads together, or per read for the chase,
#      `skips`, `read_errors`, `counted` (`every_read` or `one_read`),
#      `finished`, and `seen`: each value read with `crc`, `times`, `kept`,
#      `seconds`). Null otherwise. Each raises the warning
#      `track_unreadable_on_this_drive`.
# v54 (after 0.7.137 shipped v52; TASKS R43, the owner's answers of 2026-12-16):
#      `ctdb.submission`, whether this rip could be sent to CTDB and why it was
#      not (`ctdb/submission_record.py`): `eligible` and `reason` (the one rule,
#      `ctdb/submission_eligibility.py`: a finished whole disc, every track
#      AccurateRip-verified and none rejected, no read errors, not repaired from
#      CTDB, CTDB answered), `refusals` (`code`, `sentence`), `built` and `sent`
#      (false in this release: the gate is closed), `not_sent_because`, `gate`
#      (`closed` until `ctdb/submission_gate.SUBMISSION_ALLOWED` opens on the
#      owner's word) and `setting`. And `settings.ctdb_submit_after_rip`, the
#      Settings row, off by default. Additions only; null `ctdb` keeps no block.
# v55 (2026-12-16, after v54, both unreleased; TASKS R49 and R372, cyanrip `.39`
#      rebuilt's per-track stop and per-read times, the fork's round 46 lap 3 S5
#      to S8): `rip.tracks_not_read_whole`, the tracks the person's stop file
#      named before a whole read finished (`Track N not read whole: …`, S7; `[]`
#      before `.39`); per track `secure_rerip_limit_stop.stopped_by` may be
#      `request`, the person's stop (S5, S6), with `request_point`
#      (`between_reads` / `during_read`) and `during_read`, null for the limits.
#      Additions only.
# v56 (2026-12-19, after 0.7.138 shipped v55; TASKS R334, D13 A of 2026-09-25):
#      `kept_tracks`, a cancelled rip's kept tracks and their checksums, in the
#      JSON report only (`kept_tracks.py`): `state` (`read`, or `not_determined`
#      when the log could not be read for it), `tracks` (one row per track the
#      ripper's log gives a block: `number`, `file` as the log names it, `crc32`
#      the ripper's CRC of the kept read, `sha256` and `audio_md5` of the file
#      after the cancel, each null until the checksum step answers),
#      `interrupted_at` (the log's `Interrupted at:`, verbatim), `partial_track`
#      (the track it names, whose partial file is not kept), `checksums`
#      (`recorded` / `not_recorded`) and `sentence`. Null for a rip that was not
#      cancelled. And the checksum step (`checksums`, `audio_md5`) now runs after
#      a cancelled rip whose log was found, as after a finished one. Additions
#      only.
# v57 (2026-12-21, after v56, both unreleased; TASKS R405, KDD-53): `log_parse`
#      gains `unrecognised_lines`, the column-0 lines of the ripper's log no rule
#      read (null when the log's parser does not count them), and
#      `unrecognised_sample`, those lines head and tail, each bounded and
#      screened, with a counted elision mark (`unrecognised_output.py`). Indented
#      lines are not counted (`parsers/cyanrip_unclaimed.py` says why). Additions
#      only.
# v58 (2026-12-23, after 0.7.140 shipped v57; the fork's round 47 lap 1 S5 to S8,
#      cyanrip `.40`): `rip.lock_at_exit`, `.40`'s `Lock at exit:` row, what the
#      drive's lock state read just before cyanrip released its own lock
#      (`tray_lock_report.py`): `state` (`held`, `not_held`, `not_read`,
#      `unrecognised`, `not_present`), `reason` and `sentence`; a lock gone by
#      then raises the info issue `lock_not_held_at_exit`. Per track,
#      `pregap_reread.outcome` may be `decided_one_bit`: no raw read passed its
#      CRC and `one_bit_reads` of them, each one bit from passing, decided the
#      sector (null for every other outcome). `rip.pregap_rereads`, `.40`'s
#      `Pregap re-reads:` block: one row per track re-read, ripped or not,
#      `reread` shaped as a track's `pregap_reread`; null when none was printed.
#      `pregap_search.undecided_from`/`undecided_to` are now also set where that
#      re-read then decided the sector: they are the search's record, and
#      `pregap_state` says whether the pre-gap is known. And
#      `disc.ripper_system`, the `-j` record's `system` from
#      `cyanrip-diagnostics/18` (`record_system.py`): `state`, `detail`,
#      `system_state`, `os`, `release`, `machine`, `libcdio`,
#      `libcdio_paranoia`. Additions only.
# v59 (2026-12-24, after 0.7.141 shipped v58; TASKS R425): the cover is asked for
#      again when the connection fails (`adapters/cover_retry.py`). `cover_art`
#      gains `tries` (requests made for the front cover, null when none was),
#      `failed_tries` (each that brought no answer or no picture, in the
#      dependency's own words, oldest first, kept when a later one worked) and
#      `additional_failed` (one line per back-cover, booklet or picture-list
#      request we got no answer to; before, only the app log had it). An
#      `additional_failed` raises the info issue `additional_cover_art_missing`.
#      `reason` and `error` mean what they did, for the last request. Additions
#      only.
# v60 (2026-12-26, after 0.7.142 shipped v59; TASKS R439): `rip.media_change`, what
#      the log says of a disc that left the drive under a rip (`media_change.py`):
#      `state` (`changed`, `no_disc`, `query_failed`, `not_printed`), `tray` (`open`
#      or `closed`, as `.41`'s `no_disc` line says; else null), `rip_error` (cyanrip's
#      `Error ripping:` reason), `unreadable_messages` and
#      `sector_skipped_messages` (the reading library's two lines, counted; those
#      six shapes no longer count in `log_parse.unrecognised_lines`), `sentence`.
#      Any state but `not_printed` raises the warning `disc_changed_during_rip`.
#      `.41`'s re-read of two to four sectors (R452): `pregap_reread` and each
#      `rip.pregap_rereads` row gain `lsn_to` (the last sector read again, `lsn`'s
#      equal for one) and `undecided_from`/`undecided_to` (what an `undecided` one
#      left open, all of the stretch or less; else null). `rip.c2_declared` reads
#      `.41`'s `CD Read feature` wording as `declared_supported`, that phrase its
#      reason. Additions only.
# v61 (2026-12-27, after 0.7.143 shipped v60; TASKS R456): `rip.speed_line`, the
#      `Speed:` line as printed, and `rip.speed_changeable` is null where that line
#      is a speed alone (`8x`): it says what was asked and that no error came back,
#      and it read as true until now. `read_speed.speed_lock_reason`, why the ladder
#      stopped asking for slower passes (null while it was free to); and in each
#      `read_speed.attempts` row `measured_speed_x`, the middle of the clean tracks'
#      `Extraction speed:` beside the `speed` asked for, and `slowed_down`, whether
#      that fell from the pass before (null: not asked, or nothing says either way).
#      Also v61, unreleased, an addition (TASKS R459): `accuraterip_submission`,
#      what a submission to AccurateRip would hold (`accuraterip_submission.py`).
#      Nothing sends it: `sent` is always false.
#      Also v61, unreleased (TASKS R475): `rip.speed_at_exit`, `.42`'s `Speed at
#      exit:` line as printed, and the info issue `drive_speed_not_put_back`.
#      Also v61, unreleased (TASKS R515): `rip.final_tags`, `.42`'s count of the
#      files given the tags only a rip's end knows and the files that failed, the
#      issue `album_replaygain_missing`, and `final_tag_writes_failed`. For `.42` as
#      built again (TASKS R525) it also has `cannot_hold`, `left_as_they_were` and
#      `left_as_they_were_total`.
#      Also v61, unreleased (TASKS R473): an `artifacts` text over 512 KB keeps its
#      start AND its end, a line between them counting the bytes left out; it kept
#      the first 512 KB alone until now. `truncated`, `bytes` and `sha256` mean what
#      they did.
#      Also v61, unreleased (TASKS R472): two more `refusals` codes in
#      `ctdb.submission` and `accuraterip_submission`, `read_chosen_by_a_database`
#      and `read_choice_not_determined` (`read_choice.py`, KDD-55). A rip that had
#      such a read was `eligible: true` until now.
#      Also v61, unreleased (TASKS R457): `settings.drive_setup.speed_check`, whether
#      this drive reads slower when asked, as drive setup measured it before the rip
#      (`speed_answer.report_block`; null with no drive selected). `answer` is `obeys`,
#      `ignores`, `not_determined`, `not_checked`, or `firmware_changed` where the
#      answer is another firmware's; the ladder acts on the first two alone, and
#      `read_speed.speed_lock_reason` says it where `ignores` kept it from asking.
#      Also v61, unreleased (TASKS R468, KDD-55): `verified_read_chase.outcome` can
#      be `skipped_repair_confirmed` (the track was not read again, because a CTDB
#      repair puts it right and AccurateRip confirms the result), and the block can
#      carry `repair_check`: whether the repair was confirmed, why not, the entry,
#      the seconds it took, and per track the checksum the repair leaves and
#      AccurateRip's confidence in it. Absent where the rip did not ask. The repair
#      itself is `ctdb.repair`, as before.
#      Also v61, unreleased (TASKS R448): `verified_read_chase.outcome` can be
#      `kept_rebuilt_track` (no read matched whole, and the file is the one mix of
#      their seconds AccurateRip confirms), with `kept_attempt` the attempt after
#      which the reads made it (0: the reads before the chase did); the block's
#      `rebuild` says how many reads and mixes, where each disputed second came
#      from, or why there is none; and a track's `record.kind` can be
#      `rebuilt_from_reads`.
#      Also v61, unreleased, an addition (TASKS R165): `ui_script.section_results`, a
#      test run's results by section, each with the severity `docs/testing.md` fixed.
# v62 (2026-12-29, after 0.7.144 shipped v61; TASKS R527): per track `filled_in`,
#      `.43`'s `Filled in:` line: `frames` the library gave no audio for, how many
#      came back when read once more alone (`used`, in the file and unchecked), and
#      how many did not (`not_filled`); null where the line is not printed. The info
#      issue `frames_filled_in` says it. And `accuraterip.offset_450.confidence` is
#      null where that line says `not looked up`, which `.43` prints for a track
#      whose whole read was found: one of its wordings ends `at confidence 0`.
#      `log_parse.unrecognised_lines` counts a row of a track's own block that
#      nobody read, too (`parsers/cyanrip_unclaimed.TrackDetail`).
#      Also v62, unreleased, an addition (TASKS R528): per track `place_in_doubt`, true
#      where a cyanrip before `.43` may have moved the track by a few milliseconds after
#      a spot it could not read in an earlier one; `place_settled_by`, what proves its
#      place all the same (`accuraterip`, `ctdb` or `ctdb_repair`, null for nothing, and
#      where there is no doubt); `place_ctdb_samples_away`, how far CTDB has such a
#      track from the disc's other tracks (0 in its place, null not known); and the
#      warning `track_place_in_doubt` for each one nothing settles.
REPORT_SCHEMA_VERSION: int = 62


def _limit_stop_block(stop: object) -> LimitStopBlock | None:
    """A track's `secure_rerip_limit_stop` for the report, or None. Never raises."""
    kind = getattr(stop, "kind", None)
    if kind not in REREAD_STOPPED_BY:  # `reread_limit.STOPPED_BY`
        return None

    def _count(name: str) -> int | None:
        value = getattr(stop, name, None)
        return value if isinstance(value, int) else None

    return {
        "stopped_by": str(kind),
        "time_limit_seconds": _count("time_limit_seconds"),
        "repeat_limit_reads": _count("repeat_limit_reads"),
        "reads": _count("reads"),
        "request_point": getattr(stop, "request_point", "") or None,
        "during_read": _count("during_read"),
    }


def _first_pass_block(first: object) -> FirstPassRereadBlock | None:
    """A track's `first_pass_reread` for the report, or None. Never raises."""
    if not isinstance(first, FirstPassReread):
        return None
    agreement = first.agreement
    agreed = getattr(agreement, "most_reads_agreed", None)
    return {
        "rip_count": first.rip_count,
        "secure_rerip_converged": first.converged,
        "most_reads_agreed": agreed if isinstance(agreed, int) else None,
        "most_reads_agreed_exact": getattr(agreement, "exact", None)
        if isinstance(agreed, int)
        else None,
        "secure_rerip_kept_read": _kept_read_block(first.kept_read),
        "secure_rerip_limit_stop": _limit_stop_block(first.limit_stop),
    }


def _pregap_searches_block(info: object) -> list[PregapSearchesEntry] | None:
    """`rip.pregap_searches`: each searched track's record, read. Never raises."""
    rows = getattr(info, "pregap_searches", ()) or ()
    out: list[PregapSearchesEntry] = []
    for row in rows if isinstance(rows, tuple) else ():
        if isinstance(row, tuple) and len(row) == 2 and isinstance(row[0], int):
            read = pregap_search_block(read_pregap_search(row[1]))
            out.append({"track": row[0], "search": read})
    return out or None


def _pregap_rereads_block(info: object) -> list[PregapRereadsEntry] | None:
    """`rip.pregap_rereads`: each re-read track's record, read. Never raises."""
    rows = getattr(info, "pregap_rereads", ()) or ()
    out: list[PregapRereadsEntry] = []
    for row in rows if isinstance(rows, tuple) else ():
        if isinstance(row, tuple) and len(row) == 2 and isinstance(row[0], int):
            read = pregap_reread_block(read_pregap_reread(row[1]))
            out.append({"track": row[0], "reread": read})
    return out or None


def _names_shortened_block(info: object) -> list[NameShortenedEntry] | None:
    """`rip.names_shortened`: what the ripper shortened to 255 bytes. Never raises."""
    rows = getattr(info, "names_shortened", ()) or ()
    out: list[NameShortenedEntry] = [
        {
            "what": str(getattr(row, "what", "")),
            "name": str(getattr(row, "name", "")),
            "rendered_bytes": getattr(row, "rendered_bytes", None),
        }
        for row in (rows if isinstance(rows, tuple) else ())
    ]
    return out or None


def _kept_read_block(kept: object) -> KeptReadBlock | None:
    """A track's `secure_rerip_kept_read` for the report, or None. Never raises."""
    crc = getattr(kept, "crc", None)
    reads = getattr(kept, "reads", None)
    confidence = getattr(kept, "accuraterip_confidence", None)
    if not (
        isinstance(crc, str) and isinstance(reads, int) and isinstance(confidence, int)
    ):
        return None
    return {
        "crc": crc,
        "reads": reads,
        "accuraterip_confidence": confidence,
        "last_read_crc": str(getattr(kept, "last_read_crc", "") or "") or None,
    }


# Cap on how many session-log lines the report embeds. The JSON is now the SINGLE
# per-album debug artifact (no `.platterpus.log` sidecar), so it should hold
# *everything* for this album's rip — verbose enough to debug from alone. A
# single album's log is a few hundred lines at INFO, low thousands at DEBUG, so
# 10k comfortably captures a whole verbose rip while still bounding a pathological
# case (the write is atomic + debounced, off the critical path). Lines are scoped
# to THIS rip already; if the in-memory buffer's own bound ever truncated older
# lines, `truncated` is set and the full history is still in log.txt.
# ALSO A BACKSTOP, for the same reason as the byte budget below — raised from 10,000
# after that number turned out to be the binding constraint on a real verbose rip
# (20k lines), which is not what a "cap a pathological case" limit should ever be.
# Bytes are the meaningful bound; this is the cheap sanity guard in front of them.
_MAX_EMBEDDED_LOG_LINES: int = 200_000

# Byte budget for the embedded log — the bound that actually matters, added after a
# real 14-track rip produced a **1.5 MB** report of which **1.23 MB (81%)** was this
# one block. The line cap above was set from an estimate ("a few hundred lines at
# INFO, low thousands at DEBUG") that was never measured against a rip, and a line
# cap cannot bound a file anyway because a line has no fixed length.
#
# **THIS IS A RUNAWAY BACKSTOP, NOT A ROUTINE CAP — DO NOT LOWER IT TO SAVE SPACE.**
# The first version of this constant was 256 KiB, chosen to bring that 1.5 MB report
# "back under control", and the maintainer corrected it on the spot: *"I did tell you
# to capture more error data than you think you need."* He is right, and the
# arithmetic says so — 1.5 MB of diagnostics sits beside ~400 MB of FLAC for the same
# album, so the report is 0.4% of what the rip already wrote. Trading a diagnosis for
# 0.4% is the wrong trade, and it is the exact trade CLAUDE.md's diagnostic-
# completeness rule forbids: a fact we had and discarded is worse than one we never
# obtained, because the artifact looks complete either way.
#
# 8 MiB therefore bounds only a pathological case (a log loop, a runaway retry) where
# the report would otherwise grow without limit and become unopenable. A normal
# verbose rip — measured at 1.23 MB for 14 tracks at DEBUG — is nowhere near it and
# is embedded whole.
_MAX_EMBEDDED_LOG_BYTES: int = 8 * 1024 * 1024


def build_report(
    rip_log: object,
    *,
    ctdb_result: object | None = None,
    flac_verify_result: object | None = None,
    transcode_result: object | None = None,
    derived_verify_result: object | None = None,
    cover_art_result: object | None = None,
    tagging_result: object | None = None,
    read_speed: ReportReadSpeedBlock | None = None,
    secure_rerip: SecureReripBlock | None = None,
    eta_trace: list | None = None,
    checksums: dict | None = None,
    audio_md5: dict | None = None,
    generated_at: str = "",
    timing: TimingBlock | None = None,
    debug_log: DebugBlock | None = None,
    outcome: dict | None = None,
    settings: dict | None = None,
    disc: dict | None = None,
    environment: EnvironmentBlock | None = None,
    gates: dict | None = None,
    log_parse: dict | None = None,
    disc_track_total: int | None = None,
    artifacts: ArtifactsBlock | None = None,
    #: v18: the RIPPER's verdict on its own log, from `adapters.ripper_log_verify`
    #: — an independent witness, unlike our own SHA-256 footer check. Typed
    #: `object` because this pure builder must not import an adapter.
    ripper_log_verification: object | None = None,
    #: v39 (an addition): the AccurateRip drive-offset list, so the report can
    #: say whether the applied read offset is the list's (`read_offset_check`).
    #: A Protocol, because this pure builder must not import an adapter.
    offset_lookup: OffsetLookup | None = None,
    #: v39: the post-rip steps still running when the unattended quit gave up
    #: waiting and ended the process (`app._arm_unattended_quit`). Empty or None
    #: on every other write. See `verification_gates`.
    verification_cut_short: Sequence[str] | None = None,
    #: v49 (TASKS R160): cyanrip's own --diagnostics records of this rip, read
    #: whole on the rip worker's thread (`record_embed.read_embedded`). None when
    #: no reading was handed over (the `--compare` CLI, a test).
    ripper_diagnostics: Sequence[EmbeddedRecord] | None = None,
    #: v49: HDCD, the de-emphasised copy and the disc image (TASKS R201-R203), a
    #: `derived_extras.ExtrasResult`; `object` because this builder stays pure.
    derived_extras_result: object | None = None,
    #: v52 (TASKS R254): the kernel's link errors about the drive during this
    #: rip, a `kernel_link.LinkCheck`; None until the post-rip check lands.
    kernel_link: object | None = None,
) -> dict:
    """Return a structured, versioned summary of a rip as a plain dict.

    ``generated_at`` is supplied by the caller (an ISO-8601 timestamp) so this
    stays pure and deterministic. ``ctdb_result`` is an optional
    :class:`~platterpus.ctdb.verify.CtdbVerifyResult`. ``flac_verify_result`` is
    an optional :class:`~platterpus.adapters.flac_verify.FlacVerifyResult` and
    ``transcode_result`` an optional
    :class:`~platterpus.adapters.transcode.TranscodeResult` — together they form
    the report's ``verification`` block alongside CTDB. ``checksums`` is an
    optional ``{relpath: sha256}`` map (see :mod:`platterpus.checksums`).
    ``timing`` / ``debug_log`` are as in :func:`build_timing` /
    :func:`build_debug_log`.

    The v7 (0.4.10) blocks are assembled by the caller (they depend on live
    config / rip params / the launch-time dependency probe, which this pure
    builder can't reach) and passed in: ``outcome`` (see :func:`build_outcome`),
    ``settings`` (:func:`build_settings`), ``disc``, ``environment``
    (defaults to :func:`build_info.environment_report` when omitted), ``gates``
    (:func:`build_gates`), ``cover_art_result``, ``secure_rerip`` (folded into
    the ``read_speed`` block) and ``log_parse``. The ``issues`` list is
    derived here from the assembled blocks. Never raises.
    """
    try:
        return _build(
            rip_log,
            ctdb_result,
            generated_at,
            timing,
            debug_log,
            flac_verify_result,
            transcode_result,
            checksums,
            derived_verify_result,
            read_speed,
            eta_trace,
            audio_md5=audio_md5,
            cover_art_result=cover_art_result,
            tagging_result=tagging_result,
            secure_rerip=secure_rerip,
            outcome=outcome,
            settings=settings,
            disc=disc,
            environment=environment,
            gates=gates,
            log_parse=log_parse,
            disc_track_total=disc_track_total,
            artifacts=artifacts,
            ripper_log_verification=ripper_log_verification,
            offset_lookup=offset_lookup,
            verification_cut_short=verification_cut_short,
            ripper_diagnostics=ripper_diagnostics,
            derived_extras_result=derived_extras_result,
            kernel_link=kernel_link,
        )
    except Exception:  # noqa: BLE001 — a report builder must never crash a rip
        log.exception("rip-report build failed; emitting minimal envelope")
        return {
            "schema_version": REPORT_SCHEMA_VERSION,
            "generator": {
                "name": "platterpus",
                "version": __version__,
                "build_fingerprint": build_info.build_fingerprint(),
            },
            "error": "report could not be built",
        }


def build_timing(
    elapsed_seconds: float | None,
    *,
    disc_seconds: float | None = None,
    started_at: str = "",
    finished_at: str = "",
    audio_seconds_ripped: float | None = None,
    completed: bool | None = None,
) -> TimingBlock:
    """Build the ``timing`` section: actual elapsed + how it compares to the disc.

    Pure and never raises. ``elapsed_seconds`` is the GUI-measured wall-clock
    (cyanrip logs the disc's audio length and a finish timestamp, but never its
    own run time). ``disc_seconds`` is the disc's audio duration; when given, we
    record a **realtime multiplier** (elapsed ÷ audio length) — a meaningful,
    honest archival metric ("this rip took 2.6× the disc's runtime") that
    replaces cyanrip's first-tick ETA, which was wildly wrong (it logged "822h"
    at 0.01% on a real disc — see rip_worker).
    """
    from platterpus.rip_timing import format_duration

    timing: TimingBlock = {
        "elapsed_seconds": (
            round(elapsed_seconds) if isinstance(elapsed_seconds, int | float) else None
        ),
        "elapsed_human": format_duration(elapsed_seconds),
        "started_at": started_at or None,
        "finished_at": finished_at or None,
    }
    if (
        isinstance(elapsed_seconds, int | float)
        and isinstance(disc_seconds, int | float)
        and disc_seconds > 0
    ):
        timing["disc_seconds"] = round(disc_seconds)
    # ONE QUANTITY UNDER ONE NAME: elapsed ÷ the audio the rip read, "this rip
    # took N times that audio's running time". Two mistakes lived here, both in
    # the denominator's reach (2026-10-05, from the filed reports):
    #
    #   * a rip that did not finish divided the other way, audio ÷ elapsed (the
    #     drive's throughput), so `0.93` meant "faster than real time" in one
    #     report and `1.01` meant "slower" in the next, under the same key;
    #   * a rip that finished on purpose with 2 of 14 tracks divided by the
    #     WHOLE disc: every 2-track rip filed since round 26 reads `0.12`, when
    #     413 s over its two tracks is about 1.0.
    #
    # So the audio actually extracted is the denominator whenever it is known,
    # finished or not. Without it, the disc's length is used only for a rip not
    # known to have stopped early, which is the old behaviour for a caller with no
    # geometry; a rip known to have stopped early gets null, because elapsed over
    # the disc is then the fraction covered, not a rate (the rig's 2-of-14 cancel
    # logged `0.21` that way, 2026-08-01).
    if not isinstance(elapsed_seconds, int | float) or elapsed_seconds <= 0:
        return timing
    if isinstance(audio_seconds_ripped, int | float) and audio_seconds_ripped > 0:
        timing["realtime_multiplier"] = round(elapsed_seconds / audio_seconds_ripped, 2)
        timing["realtime_multiplier_basis"] = "audio actually extracted"
        return timing
    if completed is False:
        timing["realtime_multiplier"] = None
        timing["realtime_multiplier_basis"] = (
            "not computed — the rip did not finish, so elapsed over the "
            "disc's length would be the fraction covered, not a rate"
        )
        return timing
    if isinstance(disc_seconds, int | float) and disc_seconds > 0:
        timing["realtime_multiplier"] = round(elapsed_seconds / disc_seconds, 2)
    return timing


def build_debug_log(
    lines: list[str],
    *,
    truncated: bool = False,
    buffer_dropped: int = 0,
    buffer_dropped_between: str = "",
) -> DebugBlock:
    """Wrap captured session log lines for the report's ``debug`` section.

    ``lines`` is this session's log (everything since launch) with other albums'
    rips already filtered out by the caller; ``truncated`` is True if the
    in-memory buffer already dropped lines. ``buffer_dropped`` /
    ``buffer_dropped_between`` say how many and when, as the buffer counted them
    (:class:`~platterpus.log_buffer.BufferedLines`) — the buffer keeps its head
    and tail and marks the gap in ``lines`` itself. Embeds at most
    ``_MAX_EMBEDDED_LOG_LINES`` (head and tail, the gap counted), so the report
    stays bounded no matter how long the session ran; the full history is always
    in log.txt. Pure; never raises.

    **The scope says what the lines ARE, not what they were meant to be
    (2026-09-28, the round-28 Full acceptance run).** It said "this session since launch"
    unconditionally, on a report whose lines began at 01:17:49 for a rip that
    started at 23:52:41 — a completeness claim describing the request, read as a
    description of the result. It now names the buffer's drop, with its count
    and span, and any elision this report made to fit its own budget.
    """
    embedded = list(lines)
    capped = len(embedded) > _MAX_EMBEDDED_LOG_LINES
    if capped:
        embedded = _head_and_tail(embedded, _MAX_EMBEDDED_LOG_LINES)
    # THEN the byte budget, which is the constraint that actually bit. The line cap
    # alone let a real 14-track rip's report reach 1.23 MB of `debug` — 81% of a
    # 1.5 MB file — because the comment above estimated "a few hundred lines at
    # INFO, low thousands at DEBUG" and never checked. Lines are a proxy; bytes are
    # the thing the user waits on and the disk holds.
    budget = _MAX_EMBEDDED_LOG_BYTES
    if sum(len(line) + 1 for line in embedded) > budget:
        capped = True
        embedded = _head_and_tail_by_bytes(embedded, budget)
    return {
        "scope": _debug_scope(
            buffer_dropped=buffer_dropped,
            buffer_dropped_between=buffer_dropped_between,
            buffer_truncated=bool(truncated),
            capped_here=capped,
        ),
        # True if EITHER the in-memory buffer dropped lines OR we capped here;
        # in both cases log.txt has the complete record.
        "truncated": bool(truncated) or capped,
        "lines": embedded,
    }


def _debug_scope(
    *,
    buffer_dropped: int,
    buffer_dropped_between: str,
    buffer_truncated: bool,
    capped_here: bool,
) -> str:
    """The ``debug.scope`` sentence, true of the lines it heads. Pure.

    Three facts, each stated only when it holds: what the lines are drawn from,
    what the in-memory buffer dropped (counted, with when), and whether this
    report elided more to fit its own size budget. A truncation the caller
    reports without a count is still said, as not counted, rather than dropped.
    """
    scope = "this session since launch, excluding other albums' rips"
    gaps: list[str] = []
    if buffer_dropped > 0:
        when = (
            f", logged between {buffer_dropped_between}"
            if buffer_dropped_between
            else ""
        )
        gaps.append(
            f"{buffer_dropped} line(s) of the session{when}, which the in-memory log "
            "dropped to bound its size"
        )
    elif buffer_truncated:
        gaps.append("lines the in-memory log dropped to bound its size (not counted)")
    if capped_here:
        gaps.append("lines elided to fit this report's size budget")
    if not gaps:
        return scope
    return (
        f"{scope} — INCOMPLETE: missing {'; and '.join(gaps)}. Each gap is marked "
        "in place in `lines` with its count; log.txt has every line"
    )


def _final_partial_summary(rip_log: object) -> str | None:
    """The offset-variant sentence, counted from the **final** per-track results.

    The parser renders this sentence while reading the whole-disc log, which is
    correct for that log and wrong for the report: the auto-fix re-rips tracks
    that missed AccurateRip, and the addendum supersedes their AR results. A
    track that was offset-variant-only on the first pass can be fully verified by
    the time the report is written.

    That is not hypothetical — it is what the first disc through this path did.
    See the call site for the measured case.

    Counts via :func:`~platterpus.verdict.accuraterip_counts`, the module that
    documents itself as the single source the banner and the JSON both read, then
    hands the number to the parser's own renderer so the careful denominator
    reasoning there is reused rather than restated (a fork build once changed
    what that denominator *meant*, and a second copy of the wording would have
    missed the correction).

    Returns ``None`` when there is nothing to say, which is how every other
    optional field in the report spells absent. Never raises — a report must be
    written even when a summary line cannot be.
    """
    parsed = getattr(rip_log, "partially_accurate_summary", "") or None
    try:
        from platterpus.parsers.cyanrip_log import (
            partial_summary_denominator,
            render_partially_accurate_summary,
        )
        from platterpus.verdict import accuraterip_counts

        reported = str(getattr(rip_log, "partially_accurate_reported", "") or "")
        if not reported:
            # Nothing to anchor a recomputation to — the ripper never printed its
            # fraction, which is every legacy-format log and any shape the parser did
            # not fill in. FALL BACK to what the parser rendered rather than
            # returning nothing: the footnote vanishing is a worse answer than a
            # footnote that predates the addendum, and the whole point of this
            # function is to stop a *wrong* number, not to start suppressing a
            # right one. (The first version returned None here and silently removed
            # the footnote for those logs; `tests/test_ui_rip_progress.py` caught it.)
            return parsed
        _total, _verified, partial = accuraterip_counts(rip_log)
        # The parser's own rule for the disc's track count — a cancel shrinks the
        # track list, so `len(tracks)` alone gave "0 of 0" on a 14-track disc.
        total = getattr(rip_log, "rip_completed_total", None)
        disc_tracks = partial_summary_denominator(
            total if isinstance(total, int) else None,
            len(getattr(rip_log, "tracks", ()) or ()),
        )
        # The log's own count goes with it, so a difference our re-read made is
        # described as ours rather than as the ripper disagreeing with its log.
        logged = getattr(rip_log, "partially_accurate_logged", None)
        recomputed = render_partially_accurate_summary(
            reported,
            partial,
            disc_tracks,
            logged=logged if isinstance(logged, int) else None,
        )
        # An empty render means the renderer declined (a malformed fraction). Keep
        # the parser's sentence rather than dropping the line.
        return recomputed or parsed
    except Exception:  # noqa: BLE001 — a summary line must never block the report
        log.exception("could not recompute the offset-variant summary")
        return parsed


def _elision(dropped: int) -> str:
    """The marker that makes a truncation VISIBLE and COUNTED.

    CLAUDE.md: *"A silent truncation reads as completeness."* A reader who sees a
    gap marked with its size knows to open log.txt; a reader who sees a seamless
    join believes they have the whole record.
    """
    return f"… [{dropped} line(s) elided by Platterpus — the full record is in log.txt]"


def _head_and_tail(lines: list[str], limit: int) -> list[str]:
    """Keep the FIRST and LAST portions, not just the last.

    **Tail-only was the bug here.** The old cap kept `lines[-N:]`, which for a rip
    drops exactly the opening: the argv we spawned, the drive and disc detection,
    the settings in force. A failure's explanation is usually last, but a rip's
    *context* is always first, and a bounded record needs both ends (CLAUDE.md,
    diagnostic completeness). Two-thirds to the tail, because that is where a
    fatal message lands.
    """
    if len(lines) <= limit:
        return lines
    tail_n = max(1, (limit * 2) // 3)
    head_n = max(1, limit - tail_n - 1)  # -1 leaves room for the marker itself
    dropped = len(lines) - head_n - tail_n
    return [*lines[:head_n], _elision(dropped), *lines[-tail_n:]]


def _head_and_tail_by_bytes(lines: list[str], budget: int) -> list[str]:
    """The same head+tail shape, bounded by BYTES rather than line count.

    A line can be any length, so a line cap does not bound a file. Fills the tail
    first (a fatal message is the last thing printed), then the head with whatever
    budget remains, and always emits the counted marker.
    """
    tail: list[str] = []
    used = 0
    tail_budget = (budget * 2) // 3
    for line in reversed(lines):
        cost = len(line) + 1
        if used + cost > tail_budget:
            break
        tail.append(line)
        used += cost
    tail.reverse()
    head: list[str] = []
    for line in lines[: len(lines) - len(tail)]:
        cost = len(line) + 1
        if used + cost > budget:
            break
        head.append(line)
        used += cost
    dropped = len(lines) - len(head) - len(tail)
    if dropped <= 0:
        return lines
    return [*head, _elision(dropped), *tail]


def build_outcome(
    *,
    status: str,
    failure_hint: str | None = None,
    auto_unknown_retry_fired: bool = False,
    auto_unknown_retry_reason: str | None = None,
    ripper_exit_code: int | None = None,
    ripper_build_tag: str | None = None,
    ripper_argv: tuple[str, ...] | list[str] | None = None,
    ripper_argv_first_pass: tuple[str, ...] | list[str] | None = None,
    securing_pass_started: bool = False,
    securing_pass_exit_code: int | None = None,
    ripper_record: RipperEnding | None = None,
    securing_pass_record: RecordFate | None = None,
    cancelled_by: object = None,
    securing_pass_paranoia_counts: object = None,
) -> dict:
    """Build the ``outcome`` block: the PROCESS result of the rip.

    This is the single most-requested support datum and was previously absent —
    ``verdict``/``health_status`` describe AccurateRip / the rip log, not whether
    the *run* succeeded. ``status`` is one of ``"success"`` / ``"cancelled"`` /
    ``"failed"``; ``failure_hint`` is an actionable one-liner when we have one;
    ``auto_unknown_retry`` records whether the self-heal (re-rip as unknown when
    the ripper couldn't reach MusicBrainz) fired. Pure; never raises.

    ``ripper_exit_code`` and ``ripper_argv`` (v13) are the two facts that make a
    failure reproducible, and both were being computed and discarded:

    * The exit code separates outcomes that rendered identically. ``1`` is the
      ripper refusing an argument, ``0`` with a cancel is the user stopping a
      healthy run, and a negative value is a signal — ``-9`` meaning we had to
      SIGKILL the process group. ``None`` is its own answer: the child was never
      reaped, which happens when it is wedged in a drive ioctl where even
      SIGKILL does not land.
    * The argv is what lets someone re-run the exact failing command. The one
      argument defect that has killed a whole rip (``-t 17=`` on a 16-track
      disc) was diagnosed from files the maintainer uploaded, because our own
      report did not carry the command line.

    ``ripper_exit_code`` is the ALBUM pass's (v31): the pass ``status`` describes.
    The securing pass's is ``securing_pass_exit_code``, read beside
    ``securing_pass_started`` (see :mod:`~platterpus.rip_pass_exit`).

    ``ripper_build_tag`` is the album pass's build tag as its banner read at spawn.
    The exit code's class depends on it (:mod:`~platterpus.ripper_exit_class`), so
    the two are recorded together; a non-string (a stand-in worker's) is no tag.

    ``ripper_record`` is cyanrip's own ``-j`` record of how the album pass ended
    (v32, W6), compared here with ``status`` and the exit code we reaped, because
    this is the one place that holds all three (:mod:`~platterpus.ripper_ending`).

    ``securing_pass_record`` is what became of the securing pass's own record
    (v34, TASKS R9), written by :func:`~platterpus.record_fate.outcome_block`.

    ``cancelled_by`` is the :class:`~platterpus.cancel_cause.CancelCause` the
    caller of the Cancel named (v42, TASKS R62); null unless ``status`` is
    ``cancelled``, and ``not_recorded`` when a cancelled rip's cause was not said.
    """
    argv = tuple(ripper_argv or ())
    # The FIRST invocation, when the rip took more than one.
    #
    # A rip can spawn the ripper twice: the whole-disc pass, then an auto-fix pass
    # (`-Z N -l <tracks>`) over only the tracks AccurateRip did not verify.
    # `ripper_argv` is the LAST one — right for "re-run what finished" — but the
    # archival log's `Invoked as:` line comes from the *first* pass (the auto-fix
    # addendum says so in as many words). Comparing those two is comparing
    # different commands, and the argv-agreement check did exactly that: on a real
    # 14-track rip where auto-fix re-ripped 2 tracks it reported *"the command line
    # changed in transit … Something between us altered it"*, naming `-Z` and `-l`
    # as injected. Nothing had altered anything. A cross-check that accuses the
    # user's system of tampering whenever the product's own self-heal fires is
    # worse than no cross-check, because the false alarm fires on precisely the
    # rips a user looks at closely.
    #
    # None when there was only one pass, so "single-pass" and "first of several"
    # stay distinguishable rather than both rendering as a bare argv.
    first = tuple(ripper_argv_first_pass or ())
    build_tag = ripper_build_tag.strip() if isinstance(ripper_build_tag, str) else ""
    return {
        "status": status,
        "cancelled_by": cancel_outcome_block(cancelled_by, status=status),
        "failure_hint": failure_hint or None,
        "auto_unknown_retry": {
            "fired": bool(auto_unknown_retry_fired),
            "reason": auto_unknown_retry_reason or None,
        },
        # Distinct keys rather than one nested object, because a support reader
        # greps this file and a flat key is findable.
        "ripper_exit_code": ripper_exit_code,
        # WHICH KIND of failure that code names, for the build that ran: from fork
        # release 36, 64 is a refused argument and 74 the disc or drive; before
        # it every failure is 1, so no class is claimed (`unclassified`), and an
        # unplaceable build is `not_determined`. The tag it was read against sits
        # beside it, because a refused run writes no log to carry one.
        "ripper_exit_class": classify_exit(ripper_exit_code, build_tag),
        "ripper_exit_build_tag": build_tag or None,
        # The securing pass's own exit status, never folded into the album
        # pass's above (v31, ruling C1). `null` with `started` false is "did not
        # run"; with `started` true it is "never reaped".
        SECURING_STARTED_KEY: bool(securing_pass_started),
        SECURING_EXIT_KEY: securing_pass_exit_code,
        # cyanrip's OWN account of how the album pass ended, tri-state, with every
        # place it disagrees with ours said rather than one quietly preferred.
        "ripper_record": report_block(
            ripper_record,
            status=status,
            our_exit_code=ripper_exit_code,
            securing_pass_started=securing_pass_started,
        ),
        # The securing pass's own record, kept or missing and why (v34, R9): its
        # temp folder is deleted, so without this a missing one was silent.
        "securing_pass_record": outcome_block(
            securing_pass_record, started=securing_pass_started
        ),
        # v42 (TASKS R64): the securing pass's exit status as the wrapper we
        # reaped and as cyanrip's own record, each named; null when it never ran.
        "securing_pass_exit_codes": exits_block(
            started=securing_pass_started,
            wrapper_code=securing_pass_exit_code,
            ending=getattr(securing_pass_record, "ending", None),
        ),
        # v42 (B4): the securing pass's own disc paranoia block, from its kept
        # log; never summed into the album pass's top-level `paranoia_counts`.
        "securing_pass_paranoia_counts": counts_block(securing_pass_paranoia_counts),
        # A list (JSON has no tuples) of the argv as spawned. Empty argv is
        # serialized as null, not [], so "we never launched it" and "we launched
        # it with no arguments" stay distinguishable.
        "ripper_argv": list(argv) or None,
        "ripper_argv_first_pass": list(first) or None,
        # Pre-joined for the human reading the JSON. Not shell-quoted: it is a
        # record of an `execve` argument vector, and quoting it would suggest it
        # is safe to paste, which for a vector containing user-entered metadata
        # it is not. `ripper_argv` above is the machine-readable form.
        "ripper_command_display": " ".join(argv) or None,
    }


def _derived_rip_goal(config: object) -> str | None:
    """The goal the config's *fields* describe, not the label stored beside them.

    ``goal_presets.detect_goal`` reads the six preset fields directly, so it
    needs a real :class:`~platterpus.config.Config`-shaped object; this module is
    handed duck-typed stand-ins by tests and by the minimal-failure path, and it
    must never raise. On anything it cannot classify we fall back to the stored
    label rather than to ``None``, because a possibly-stale label still carries
    more than a blank.

    Imported inside the function on purpose: :mod:`platterpus.goal_presets`
    imports :class:`Config`, and pulling it in at module scope here drags the
    settings-preset layer into the report writer's import graph for one lookup.
    """
    from platterpus import goal_presets

    try:
        return goal_presets.detect_goal(config)  # type: ignore[arg-type]  # duck-typed
    except (AttributeError, TypeError):
        stored = getattr(config, "rip_goal", None)
        return stored if isinstance(stored, str) else None


#: The (stored, derived) goal pairs this launch has already logged.
_STALE_GOALS_SAID: Final[set[tuple[str, str]]] = set()


def _stale_rip_goal(config: object) -> dict[str, str]:
    """``{"rip_goal_stored": <label>}`` when the stored label disagrees, else ``{}``.

    A disagreement means the label no longer names the settings beside it: a
    test script that set one of them, or a ``config.toml`` edited by hand. The
    rip follows the settings and the report names the goal they make, so nothing
    is wrong with the rip; every report keeps the stored label, and the log says
    each pair once a launch. It said it on all 22 such rips of one test run, as
    a warning (2026-12-23).
    """
    stored = getattr(config, "rip_goal", None)
    if not isinstance(stored, str) or not stored:
        return {}
    derived = _derived_rip_goal(config)
    if derived is None or derived == stored:
        return {}
    if (stored, derived) not in _STALE_GOALS_SAID:
        _STALE_GOALS_SAID.add((stored, derived))
        log.info(
            "the saved rip goal is %r, but the settings make it %r, which is what "
            "this rip did; the report keeps both (settings.rip_goal_stored)",
            stored,
            derived,
        )
    return {"rip_goal_stored": stored}


class _FromConfig:
    """The `build_settings` default that means "read the offset from config".

    A class rather than None, because None is a real answer there: the drive
    had no offset.
    """


_FROM_CONFIG: Final[_FromConfig] = _FromConfig()


def build_settings(
    config: object,
    *,
    read_offset_effective: int | None = None,
    read_offset_configured: int | None | _FromConfig = _FROM_CONFIG,
    drive_setup: dict[str, object] | None = None,
) -> dict:
    """Build the ``settings`` block: what the GUI *asked the ripper for*.

    The rip log only ever shows what the drive *did*; this records the user's
    configured intent so a support reader can tell, e.g., a genuine 0 read offset
    from one that was configured but never applied. Reads a
    :class:`~platterpus.config.Config` via ``getattr`` so it's pure and tolerant
    of a partial/duck-typed object; ``read_offset_effective`` is the value
    actually handed to cyanrip for this rip (``-s``), passed by the caller from
    the rip params. Never raises.

    ``read_offset_configured`` is the offset saved for the DRIVE the rip used
    (``offset_config.offset_for_drive``, one per drive since 2026-11-12), passed
    by the window. Left out, ``configured`` falls back to ``config.read_offset``,
    which is only the value most recently saved for any drive — right for a
    caller with no drive, and the reason the window always passes it.

    ``drive_setup`` (v50, TASKS R310) is `drive_review.report_block` for the
    rip's drive, taken at Start; ``None`` records null.
    """
    fmt = getattr(config, "output_format", None)
    configured_offset = (
        getattr(config, "read_offset", None)
        if isinstance(read_offset_configured, _FromConfig)
        else read_offset_configured
    )
    applied = bool(getattr(config, "override_read_offset", False))
    if read_offset_effective is None:
        read_offset_effective = (configured_offset or 0) if applied else 0
    settings: dict = {
        "output_format": fmt,
        "cover_art": getattr(config, "cover_art", "") or None,
        "read_speed_mode": getattr(config, "read_speed_mode", None),
        "read_speed": getattr(config, "read_speed", None),
        "secure_rerip_dynamic": getattr(config, "secure_rerip_dynamic", None),
        "secure_rerip_matches": getattr(config, "secure_rerip_matches", None),
        "max_retries": getattr(config, "max_retries", None),
        "ctdb_verify_after_rip": getattr(config, "ctdb_verify_after_rip", None),
        # v44, still unreleased (TASKS R133): whether the automatic CTDB repair was
        # on for this rip, frozen at Start like the rest of this block; the window
        # reads it from the record, so the report and the decision cannot differ.
        "ctdb_repair_after_rip": getattr(config, "ctdb_repair_after_rip", None),
        # v54 (TASKS R43): whether sending to CTDB was asked for, frozen at Start;
        # `ctdb.submission` reads it from here.
        "ctdb_submit_after_rip": getattr(config, "ctdb_submit_after_rip", None),
        "verify_flac_after_rip": getattr(config, "verify_flac_after_rip", None),
        # DERIVED, not read back. `rip_goal` in the config file is a label for a
        # bundle of the six fields above it, and nothing keeps the two in step:
        # a hand-edited config.toml, a field changed by any path that does not go
        # through `apply_preset`, or a config written before the field existed all
        # leave a stale label behind. The Settings dialog already ignores it and
        # re-derives (which is why the maintainer's `Archival exact` display was
        # correct while `Debug logging` was on) — but the REPORT was writing the
        # stored string, so a rip's permanent record could name a goal the
        # settings it ran under never matched. Found while checking the rig
        # findings of 2026-08-05.
        #
        # The fields are authoritative; the label is a view of them. `detect_goal`
        # is the same function the dialog uses, so the record and the screen
        # cannot disagree.
        "rip_goal": _derived_rip_goal(config),
        # And we do not DISCARD the stored value: if it disagreed, that fact is
        # part of the diagnosis (CLAUDE.md — capture everything, never silently).
        # Absent when it agrees, so a normal report is not noisier for it.
        **_stale_rip_goal(config),
        "read_offset": {
            "configured": configured_offset,
            "applied": applied,
            "effective": read_offset_effective,
        },
        # v25: every user setting, derived rather than listed — see the schema
        # history above `REPORT_SCHEMA_VERSION`. The fields above are the rip's
        # shape, interpreted; this is the whole configuration, verbatim, so a
        # reader never has to ask which settings a rip ran under.
        "every_setting": user_settings(config),
        # v50: were the drive's measurements taken with what is installed now?
        "drive_setup": drive_setup,
    }
    # MP3's VBR quality is only meaningful when MP3 is the chosen output.
    if fmt == "mp3":
        settings["mp3_vbr_quality"] = getattr(config, "mp3_vbr_quality", None)
    return settings


#: The gate value for a check whose work was dropped because the user started
#: another rip before it finished. **Added 2026-09-15**, and the reason is the
#: one this whole vocabulary exists for: every other state here is derived from
#: *config*, i.e. from what was ASKED FOR, so none of them can describe work that
#: was asked for, begun, and then abandoned. On the 2026-09-15 acceptance run
#: five of eight rips lost their post-rip chain to the next Start — including
#: both derived-format transcodes, so no `.mp3` and no `.wv` was ever written —
#: and every one of those reports said `"ran"`.
SUPERSEDED_GATE: Final[str] = "superseded — a newer rip started before this finished"

#: The state of a requested check on a rip that did not finish and never began
#: it. Every post-rip check starts only after the album pass succeeded
#: (`_on_rip_finished` gates the whole chain on `success`), so on a failed rip
#: none of them was begun, and `"ran"` there is a statement about the settings
#: describing the work. **A cancelled rip is not always that case:** a cancel
#: during the securing pass leaves the album pass finished, and the chain starts
#: (2026-10-04, 19:07:11: CTDB and FLAC verify began, and a newer rip superseded
#: them 46 s later, while this said they never ran). So it is applied only to a
#: check the caller's ledger says was not launched.
#:
#: Measured, not reasoned: the 2026-09-24 acceptance run's section F rip was
#: killed 95 s in, and its report carried `gates.ctdb: "ran"` and
#: `gates.flac_integrity: "ran"` over two null blocks. The backstop then filed
#: two `verification_result_missing` warnings — true, and about the wrong thing:
#: nothing was dropped, nothing was ever started — and the acceptance step that
#: grades those codes waited its full 600 s for results that could not arrive.
RIP_DID_NOT_FINISH_GATE: Final[str] = (
    "not run — the rip did not finish, and post-rip checks only run on a finished rip"
)

#: The CTDB gate when the verify declined to look the rip up because its files
#: are not the whole disc (`ctdb.verify.Verdict.NOT_WHOLE_DISC`). Derived from the
#: RESULT in `_build`, like `SUPERSEDED_GATE` wins over config: the 2026-09-28 Full
#: run's five 2-of-14 rips each said `gates.ctdb: "ran"` beside a "this disc is
#: not in CTDB" that the whole-disc rips of the same disc contradicted with 102
#: entries. A skipped check must not read as one that ran and cleared.
NOT_WHOLE_DISC_GATE: Final[str] = (
    "not run — CTDB verifies whole discs, and this rip is not the whole disc"
)

#: The `outcome.status` values that mean the post-rip chain was never started.
#: One set, shared with the acceptance runner's `expect-verification`, so the two
#: cannot disagree about which rips owe a result.
UNFINISHED_RIP_STATUSES: Final[frozenset[str]] = frozenset({"failed", "cancelled"})

#: The two ways a gate can end up claiming work whose result the report does not
#: hold: the caller told us a newer rip took over, or nobody told us anything and
#: the backstop below found the gate and its block disagreeing. Named constants
#: because the acceptance script's `expect-verification` grades on exactly these
#: codes — one predicate, two callers, rather than a copy of the vocabulary in
#: the runner that drifts the first time a word here changes.
ISSUE_VERIFICATION_SUPERSEDED: Final[str] = "verification_superseded"
ISSUE_VERIFICATION_RESULT_MISSING: Final[str] = "verification_result_missing"
#: Both of the above, for a caller that treats them the same — an absent result,
#: however it came to be absent, is not a passed one. **And the third way (v39):**
#: the unattended quit ended the process with checks still running
#: (`verification_gates.ISSUE_VERIFICATION_CUT_SHORT`). Its record is final but
#: incomplete, so `artifact_grading.settle_state` never reads it as settled.
VERIFICATION_DROPPED_CODES: Final[frozenset[str]] = frozenset(
    {
        ISSUE_VERIFICATION_SUPERSEDED,
        ISSUE_VERIFICATION_RESULT_MISSING,
        ISSUE_VERIFICATION_CUT_SHORT,
    }
)

#: Report companions whose ABSENCE is the healthy answer, so a reader is not told
#: about it. Today: the auto-fix swap addendum, written only when a track was
#: actually replaced by a re-rip (`rip_addendum.write_addendum` returns early on
#: an empty swap list), which is the uncommon case by design.
#:
#: Kept as a named set rather than a condition at each call site because the
#: question — *is this companion required?* — belongs to the artifact, not to
#: whoever happens to be reading the block.
OPTIONAL_ARTIFACTS: Final[frozenset[str]] = frozenset({"addendum"})


def build_gates(
    *,
    ctdb_enabled: bool,
    flac_verify_enabled: bool,
    backend_self_verifies: bool,
    transcode_requested: bool,
    superseded: Collection[str] = (),
    rip_status: str | None = None,
    launched: Collection[str] | None = None,
    cut_short: Collection[str] = (),
) -> dict:
    """Build ``verification.gates``: WHY each verification sub-block is or isn't
    populated.

    A `null` result sub-block (``flac_integrity``, ``transcode``, ``derived``…)
    is ambiguous on its own — did the check fail to run, or was it never meant to?
    This turns each into an explicit state the report is self-describing about, so
    "didn't run" is never misread as "passed" (or "failed"). Pure; never raises.

    ``superseded`` names the gate keys (``"ctdb"``, ``"flac_integrity"``,
    ``"derived"``) whose work was dropped because a newer rip
    started. Those win over every config-derived state below, because they are a
    fact about what HAPPENED and the rest are facts about what was REQUESTED —
    and when those two disagree the second one is the one that lies.

    ``rip_status`` is the rip's ``outcome.status``. On a rip that did not finish
    (:data:`UNFINISHED_RIP_STATUSES`) every gate that would claim ``"ran"`` reads
    :data:`RIP_DID_NOT_FINISH_GATE` instead — the same move as ``superseded``, one
    step earlier: there the work was begun and dropped, here it was never begun.
    ``None`` (unknown) changes nothing, so a caller that has no outcome yet gets
    the request-derived states it always got.

    ``launched`` names the gate keys whose check was actually started. A
    launched check is never "not run", whatever the rip's status: it ran, or a
    newer rip cut it short (``superseded``, which is applied first for that
    reason). ``None`` means the caller keeps no ledger, and every claimed
    ``"ran"`` on an unfinished rip is replaced, as before.

    ``cut_short`` names the gate keys whose check was still running when the
    unattended quit gave up waiting and ended the process (v39). Like
    ``superseded`` it is a fact about what happened, so it replaces a claimed
    ``"ran"`` with :data:`~platterpus.verification_gates.CUT_SHORT_GATE`.

    Every state built here is still derived from the request or the ledger.
    The result-derived correction (``"ran"`` to passed, failed or not run) is
    made in :func:`_build`, where the result is in hand
    (:func:`~platterpus.verification_gates.gates_from_results`).
    """
    if not flac_verify_enabled:
        flac_gate = "disabled"
    elif backend_self_verifies:
        flac_gate = "backend self-verifies"
    else:
        flac_gate = "ran"
    # No `recompress` gate since schema v33: the setting and the step it gated
    # were removed (see the schema history above `REPORT_SCHEMA_VERSION`).
    gates = {
        "ctdb": "ran" if ctdb_enabled else "disabled",
        "flac_integrity": flac_gate,
        "derived": "ran" if transcode_requested else "flac-only",
    }
    # Only over a gate that claims the work RAN. A `disabled`/`flac-only` gate is
    # already an accurate account of a null block, and overwriting it would say a
    # check was interrupted when it was never scheduled.
    # What happened before what was requested: a superseded check was begun, so
    # it is never relabelled as one that never ran.
    for key in superseded:
        if gates.get(key) == "ran":
            gates[key] = SUPERSEDED_GATE
    for key in cut_short:
        if gates.get(key) == "ran":
            gates[key] = CUT_SHORT_GATE
    if rip_status in UNFINISHED_RIP_STATUSES:
        began = set(launched) if launched is not None else set()
        for key, state in gates.items():
            if state == "ran" and key not in began:
                gates[key] = RIP_DID_NOT_FINISH_GATE
    return gates


def _eta_trace_block(eta_trace: list | None, timing: TimingBlock | None) -> dict | None:
    """Assemble the report's ``eta_trace`` block from the recorded samples.

    Backfills each sample with ``actual_remaining_seconds`` — the time that
    ACTUALLY remained at that moment, computed from the rip's real finish
    (``timing.finished_at``) minus the sample's ``at``. That turns the trace into
    a direct predicted-vs-actual record (our ``our_eta_seconds`` vs the truth) the
    maintainer can eyeball or mine for a better model later. Pure; never raises —
    a sample with an unparseable/absent timestamp simply omits the actual field.
    """
    if not eta_trace:
        return None
    from datetime import datetime

    finish_dt = None
    finished_at = timing.get("finished_at") if timing else None
    if isinstance(finished_at, str) and finished_at:
        try:
            finish_dt = datetime.fromisoformat(finished_at)
        except ValueError:
            finish_dt = None

    samples: list[dict] = []
    for raw in eta_trace:
        sample = dict(raw)
        at = sample.get("at")
        if finish_dt is not None and isinstance(at, str) and at:
            try:
                remaining = (finish_dt - datetime.fromisoformat(at)).total_seconds()
                sample["actual_remaining_seconds"] = max(0, round(remaining))
            except (ValueError, TypeError):
                pass
        samples.append(sample)
    return {
        "note": (
            "Per-sample ETA record for analysis, not display. "
            "'our_eta_seconds' is Platterpus's smoothed album estimate; "
            "'actual_remaining_seconds' is what really remained (finish − 'at') "
            "so estimate-vs-actual is directly visible; 'cyanrip_eta' is cyanrip's "
            "own per-op estimate (untrusted); 'read_speed' is the -S value in "
            "effect (0 = drive max); 'track'/'activity' are the event context for "
            "a jump; 'at' is the PC wall-clock time. 'state' names the branch that "
            "produced the sample — computed (a fresh rate measurement), "
            "held_no_rate / held_over_ceiling (the previous estimate re-shown), "
            "rereading (a secure re-read has the album bar pinned) or stalled "
            "(neither liveness signal moved) — so a held value is never mistaken "
            "for a measurement; 'reread_pass' counts restarts of the current "
            "track's read (0 = first read). Compare against 'timing'."
        ),
        "samples": samples,
    }


def _derived_extras(result: object | None) -> dict | None:
    """``derived_extras`` (v49): the result's own JSON, or None when not run.

    Duck-typed on ``to_json`` because this pure builder must not import the
    module that runs ffmpeg; anything else is recorded as not run.
    """
    to_json = getattr(result, "to_json", None)
    if result is None or not callable(to_json):
        return None
    block = to_json()
    return block if isinstance(block, dict) else None


def _ripper_log_verify_block(verification: object | None) -> dict | None:
    """Serialize the ripper's verdict on its own log. ``None`` when never attempted.

    Reads attributes defensively (``getattr``) for the same reason every serializer
    here does: this builder is pure and must never raise, and it is handed a value
    the GUI assembled from a worker.

    ``None`` is a THIRD state and is deliberately distinguishable from
    ``not_determined``: a rip that never reached the verification step (cancelled
    before a log existed, or a report written by an older build) is not a rip whose
    log could not be verified. Both are non-passes and neither is a failure.
    """
    if verification is None:
        return None
    argv = getattr(verification, "argv", ()) or ()
    return {
        # `verified` / `failed` / `not_determined`. Tri-state as always: an absent
        # verifier is not a failed verification.
        "verdict": str(getattr(verification, "verdict", "") or "") or None,
        "detail": str(getattr(verification, "detail", "") or "") or None,
        "log": str(getattr(verification, "log_path", "") or "") or None,
        # The full diagnostic set for an external call, so a `failed` verdict is an
        # accusation the user can check rather than one they must take on trust.
        # Tri-state exit code — `null` for a child never reaped, never written as 0.
        "exit_code": getattr(verification, "exit_code", None),
        "argv": [str(part) for part in argv],
        "output": str(getattr(verification, "output", "") or "") or None,
    }


def _ripper_approval(rip_log: object) -> RipperApproval:
    """Whether this rip's ripper is the build both projects verified. Never raises.

    Separate from :func:`_ripper_identity` on purpose: "is it our fork" and "is it
    the build a closed round approved" are different questions, and answering the
    second with the first is how an unapproved fork build would have read as fine.
    """
    return approve_rip_log(rip_log)


def _ripper_identity(rip_log: object) -> RipperIdentity:
    """Classify the ripper binary behind this rip.

    A thin pass-through to the shared classifier so the report, the EAC-style
    log and the live rip panel cannot describe the same binary differently.
    ``getattr`` because a caller may hand us a stand-in ``RipLog`` from an older
    parse that predates these fields.
    """
    return identify_ripper(
        getattr(rip_log, "log_creator", "") or "",
        getattr(rip_log, "ripper_build", "") or "",
    )


def _build(
    rip_log: object,
    ctdb_result: object | None,
    generated_at: str,
    timing: TimingBlock | None = None,
    debug_log: DebugBlock | None = None,
    flac_verify_result: object | None = None,
    transcode_result: object | None = None,
    checksums: dict | None = None,
    derived_verify_result: object | None = None,
    read_speed: ReportReadSpeedBlock | None = None,
    eta_trace: list | None = None,
    *,
    # KEYWORD-ONLY DELIBERATELY. `build_report` calls this positionally up to
    # `eta_trace`, so a new parameter inserted among those silently re-binds every
    # argument after it — `derived_verify_result` would have arrived as `audio_md5`.
    # Past the `*` that cannot happen.
    audio_md5: dict | None = None,
    cover_art_result: object | None = None,
    tagging_result: object | None = None,
    secure_rerip: SecureReripBlock | None = None,
    outcome: dict | None = None,
    settings: dict | None = None,
    disc: dict | None = None,
    environment: EnvironmentBlock | None = None,
    gates: dict | None = None,
    log_parse: dict | None = None,
    disc_track_total: int | None = None,
    artifacts: ArtifactsBlock | None = None,
    #: v18: the RIPPER's verdict on its own log, from `adapters.ripper_log_verify`
    #: — an independent witness, unlike our own SHA-256 footer check. Typed
    #: `object` because this pure builder must not import an adapter.
    ripper_log_verification: object | None = None,
    offset_lookup: OffsetLookup | None = None,  # v39; see `build_report`
    verification_cut_short: Sequence[str] | None = None,
    ripper_diagnostics: Sequence[EmbeddedRecord] | None = None,  # v49; `build_report`
    derived_extras_result: object | None = None,  # v49; see `build_report`
    kernel_link: object | None = None,  # v52; see `build_report`
) -> dict:
    # The JSON's verdict must be the SAME claim the window makes, so it is given
    # the same two extra facts: the disc's own track count (the only denominator a
    # stopped rip cannot shrink) and the rip's outcome. Without them a cancelled
    # 2-of-14 rip serialised `{"level": "ok", "message": "Bit-perfect: all 2
    # tracks verified against AccurateRip"}` (found on the rig, 2026-07-30).
    message, level = accuraterip_verdict(
        rip_log,
        disc_track_total=disc_track_total,
        outcome_status=(
            str(outcome.get("status") or "") if isinstance(outcome, dict) else ""
        ),
    )
    info = getattr(rip_log, "ripping_info", None)
    # Serialized once, into a local, so the block the report shows and the `issues`
    # entry derived from it cannot describe the same verdict two ways — the same
    # reason `rip_block` and `log_parse_block` are hoisted below.
    verify_block = _ripper_log_verify_block(ripper_log_verification)
    # Serialize the verification sub-blocks once, into locals, so both the
    # `verification` block below and the derived `issues` list read the SAME
    # values (they can never disagree). The read-speed block carries the dynamic
    # secure-re-rip provenance (why the targeted re-rip did/didn't run) when the
    # GUI supplied it.
    flac_integrity = _flac_verify(flac_verify_result)
    transcode = _transcode(transcode_result)
    derived = _derived_verify(derived_verify_result)
    ctdb = _ctdb(ctdb_result)
    # The gate is built from the SETTINGS ("ran" because CTDB was switched on);
    # the verdict says whether the check actually ran. Corrected here, where both
    # meet, so no caller has to remember to — and before `issues` and the
    # `verification` block read it, so neither sees the settings' version.
    if (
        ctdb is not None
        and ctdb.get("verdict") == NOT_WHOLE_DISC_VERDICT
        and gates is not None
        and gates.get("ctdb") == "ran"
    ):
        gates = {**gates, "ctdb": NOT_WHOLE_DISC_GATE}
    # The same correction for every gate with a result block, and the reason the
    # FLAC one exists: `flac` missing aborted the checker with "not found" and the
    # gate still said "ran" (TASKS P2 #4). Each "ran" with a block beside it now
    # says what the block says — passed, failed, or not run and why. Here, before
    # `issues` and the `verification` block read the gates, for the same reason
    # as the CTDB correction above. See `verification_gates`.
    gates = gates_from_results(
        gates, flac_integrity=flac_integrity, derived=derived, ctdb=ctdb
    )
    cut_short_steps = [str(step) for step in (verification_cut_short or ())]
    cover_art = _cover_art(cover_art_result)
    # Tagging feeds `issues` ONLY — it deliberately gets no block of its own. The
    # severity-tagged `issues` list is already the report's declared home for
    # "what went wrong" (report_types.IssueBlock), and every `verification`
    # sub-block is part of a key set consumers and tests pin exactly, so a new one
    # would be a wire-format change for a fact that fits an existing field.
    tagging = _tagging(tagging_result)
    read_speed_block = dict(read_speed) if read_speed else None
    if secure_rerip is not None:
        read_speed_block = read_speed_block or {}
        read_speed_block["secure_rerip"] = secure_rerip
    # The environment defaults to a live probe (Python/OS/PySide6/channel) when
    # the caller didn't supply one — so a report always carries it — but a test
    # can inject a fixed dict for determinism.
    if environment is None:
        environment = build_info.environment_report()
    # How many tracks this rip was supposed to produce, recorded rather than
    # merely used. `disc_track_total` reached this builder only to feed the
    # verdict, so the JSON's ONLY track count was `len(tracks)` — the log's own
    # list, which a cancel shrinks. That is the same missing denominator that
    # has now been fixed on four surfaces, and a reader of the JSON alone had
    # to parse it out of the English in `verdict.message` to know a 2-track
    # report described a 14-track disc. State it as a number.
    tracks_in_report = len(getattr(rip_log, "tracks", ()) or ())
    completeness = {
        "tracks_expected": disc_track_total,
        "tracks_in_report": tracks_in_report,
        # `==`, not `>=`. With `>=`, a report carrying MORE tracks than the rip was
        # asked for read as "complete" — but a track count that exceeds the request
        # means the report and the request disagree, which is a fact to surface, not
        # to round up into success. `tracks_in_report` is right there for a reader
        # who wants to see which way it differs.
        "complete": (
            None if not disc_track_total else tracks_in_report == disc_track_total
        ),
        "note": (
            "tracks_expected is what the rip was ASKED for — the disc's track "
            "count, or fewer when the user ticked a subset in the Rip? column. "
            "null means it wasn't known to this writer (an in-progress write, "
            "or a log parsed offline); it is NOT a claim that the rip was whole. "
            "`complete` is about TRACKS; whether the post-rip checks finished is "
            "`verification`, beside it."
        ),
        # v39: the post-rip checks, computed from the corrected gates and the
        # result blocks. The give-up path's report read `complete: true` here
        # with three checks still running when the process ended (TASKS P2 #5).
        "verification": verification_completeness(
            gates,
            blocks={"ctdb": ctdb, "flac_integrity": flac_integrity, "derived": derived},
            cut_short_steps=cut_short_steps,
        ),
    }
    # The `rip` and `log_parse` blocks are built HERE, into locals, for the same
    # reason the verification sub-blocks above are: `issues` derives from them, and
    # a second construction site would let the enumerated "what went wrong" list
    # and the block it claims to summarise disagree. They are serialised into the
    # returned dict below by name, never rebuilt.
    log_parse_block = _log_parse(rip_log, log_parse)
    rip_block = _rip_block(rip_log, info, offset_lookup, ripper_diagnostics)
    # WAS THE DISC RIPPED THE DISC THE TAGS WERE LOOKED UP FOR (v34)? Written into
    # the `disc` block, which `issues` then reads, so the list and the block it
    # summarises cannot disagree. Only when a disc block was supplied: a report
    # with no record of what was looked up has nothing to compare with.
    identity = check_disc_identity(
        (disc or {}).get("lookup_disc_id"), rip_block.get("musicbrainz_disc_id")
    )
    if disc is not None:
        disc = {**disc, "identity_check": identity.block()}
    # The AccurateRip verdict with any downgrade applied, by the SAME assembly the
    # window's banner uses. Kept apart from `level`, which `issues` reads, so a
    # wrong disc does not also read as "not bit-perfect".
    verdict_message, verdict_level = apply_downgrades(
        message, level, [identity.downgrade_reason]
    )
    # The per-track blocks, built ONCE: `issues` reads them (the `Beyond disc:`
    # finding) and the same list is serialised as `tracks`, so the finding and
    # the row it summarises cannot disagree.
    # Each track's proof needs two facts the parsed log does not hold: which
    # files are verified-read chase reads, and CTDB's per-track answer.
    chased = verified_reread_numbers(secure_rerip)
    ctdb_rows = ctdb_tracks_by_number(ctdb_result, rip_log)
    # And how each copy was verified (v45, G3): which chase attempt was kept and
    # what a CTDB repair rewrote are facts only the report's inputs hold.
    chase_attempts = chase_attempts_by_track(
        (read_speed_block or {}).get("retried_tracks")
    )
    repairs = repaired_tracks_by_number(ctdb_result)
    ripper_version = str(getattr(rip_log, "log_creator", "") or "")
    # v49 (TASKS R160): each track's failed encoders, from cyanrip's own record;
    # empty unless the record was embedded and carries them, so every track then
    # reads null ("not determined"), never 0.
    _encode_state, encode_counts = encode_failures(album_record(ripper_diagnostics))
    # v53 (TASKS R49): which tracks no re-read could secure, by the one decision
    # the EAC-layout log and the track table ask (`unreadable_track.py`).
    unreadable = unreadable_tracks(
        rip_log,
        error_positions=(disc or {}).get("error_positions"),
        retried_tracks=(read_speed_block or {}).get("retried_tracks"),
        chased=chased,
        ctdb_rows=ctdb_rows,
        repaired=set(repairs),
    )
    track_blocks = [
        _track(
            t,
            track_proof_among(t, chased=chased, ctdb_rows=ctdb_rows),
            record_block(
                track_record_among(
                    t,
                    chased=chased,
                    chase_attempts=chase_attempts,
                    repairs=repairs,
                    ctdb_rows=ctdb_rows,
                    ripper_version=ripper_version,
                )
            ),
            # Empty unless the state is `read`, so None otherwise.
            encode_failures=count_for(encode_counts, getattr(t, "number", None)),
            unreadable=unreadable_block(unreadable, getattr(t, "number", None)),
            ctdb_row=ctdb_rows.get(getattr(t, "number", 0)),
        )
        for t in (getattr(rip_log, "tracks", ()) or ())
    ]
    issues = _issues(
        outcome=outcome,
        verdict_level=level,
        ctdb=ctdb,
        flac_integrity=flac_integrity,
        derived=derived,
        transcode=transcode,
        cover_art=cover_art,
        tagging=tagging,
        read_speed=read_speed_block,
        heavy_reread_tracks=tracks_needing_heavy_reread(rip_log),
        heavy_reread_first_pass=first_pass_sentences(rip_log),
        health_findings=(
            health_findings(rip_log)
            + unreadable_findings(unreadable)
            + written_whole.findings(rip_log)
            # `.42`: files without the album's ReplayGain (R515). A log with finished
            # tracks and no end is a killed rip's, and only such a build keeps them.
            + final_tags_findings(
                getattr(rip_log, "final_tags", None),
                killed_with_finished_tracks=bool(getattr(rip_log, "tracks", ()))
                and getattr(rip_log, "rip_completed", None) is None
                and keeps_finished_tracks(getattr(rip_log, "log_creator", "") or ""),
            )
            # A second format's failure is as visible as the first's (R216).
            + extra_format_findings(_derived_extras(derived_extras_result))
        ),
        log_truncated=bool(getattr(rip_log, "log_truncated", False)),
        log_parse=log_parse_block,
        completeness=completeness,
        rip=rip_block,
        disc=disc,
        tracks=track_blocks,
        artifacts=artifacts,
        ripper_log_verification=verify_block,
        dependencies=(environment or {}).get("dependencies"),
        gates=gates,
        cut_short_steps=cut_short_steps,
        eac_log_requested=_setting_was_on(settings, "write_eac_log_after_rip"),
        # Only a log that parsed and was not cut off can say it holds no track: a
        # missing log, one we could not read, or a truncated one (whose track list
        # is a floor) says nothing about what was ripped.
        tracks_in_log=(
            len(getattr(rip_log, "tracks", None) or ())
            if rip_log is not None
            and log_parse_block.get("ok")
            and not getattr(rip_log, "log_truncated", False)
            else None
        ),
    )
    built: dict = {
        "schema_version": REPORT_SCHEMA_VERSION,
        "generator": {
            "name": "platterpus",
            "version": __version__,
            # Ties this report to an exact build (git short-SHA, or "source" on a
            # checkout). Debug aid only — NOT part of any EAC-parity/bit-perfection
            # claim (maintainer's ask, 0.4.10).
            "build_fingerprint": build_info.build_fingerprint(),
        },
        "generated_at": generated_at or None,
        # EVERY PROBLEM THIS RIP NOTICED, IN ONE PLACE (schema v16).
        #
        # Placed third — before `outcome`, before the verdict, before the tracks —
        # because it is the first thing anyone debugging a rip should read, and
        # burying it would recreate the situation it was added to fix: diagnostics
        # spread across `outcome.failure_hint`, `log_parse.note`, `ctdb.error`, the
        # per-track `issues` and the verification blocks, none of them enumerated,
        # so answering "did anything go wrong?" required knowing where to look.
        #
        # Read from the process-wide collector, which also wrote every one of these
        # to the text log as it happened — one call site, two sinks, so the two
        # artifacts cannot describe the same event differently.
        # v42 (TASKS R117): scoped to this rip from its start; the session's
        # earlier diagnostics are counted once, not repeated (`diagnostics_scope`).
        "diagnostics": scoped_to_rip(
            diagnostics.to_report_block(), timing.get("started_at") if timing else None
        ),
        # v18: THE RIPPER'S OWN VERDICT ON ITS OWN LOG.
        #
        # An independent witness. Everything else here is our measurement of our
        # work; this is the dependency checking its own artifact with its own
        # checksum and its own code. The cyanrip fork found why that matters (round
        # 7 lap 10, H1/J3): our `log_integrity` self-check reported *"the EAC-style
        # log matches its own SHA-256 footer"* on a rip that shipped a cyanrip log
        # cyanrip itself would reject, because we had appended the auto-fix addendum
        # past its `Log FUN512:` line. A closed loop agrees with itself.
        #
        # `null` means the verification never ran (a cancelled rip, an old report);
        # `not_determined` means it ran and could not answer. Neither is a pass.
        "ripper_log_verification": verify_block,
        # The PROCESS result (success/cancelled/failed + hint + auto-heal). The
        # single most-requested support datum; distinct from `verdict`/
        # `health_status`, which describe AccurateRip / the rip log, not the run.
        "outcome": outcome,
        "timing": timing,
        # What the host ran it on + which exact build (first bug-report question).
        "environment": environment,
        # What the GUI ASKED the ripper for (vs. what the log says the drive did).
        "settings": settings,
        # Provenance: unknown-mode + the MusicBrainz release id this rip used.
        "disc": disc,
        "log_creator": getattr(rip_log, "log_creator", "") or None,
        # The AccurateRip verdict with any downgrade applied (`verdict_level`,
        # assembled above as the window's banner assembles it).
        "verdict": {
            "level": verdict_level,
            "message": verdict_message or None,
            # What the verdict rests on, when it is not AccurateRip (schema 39).
            "basis": (
                VERDICT_BASIS_READS_AGREE
                if reads_agree_without_accuraterip(
                    rip_log, disc_track_total=disc_track_total
                )
                else None
            ),
        },
        # Immediately after the verdict, because it is the verdict's denominator
        # — the number the sentence above is measured against, in machine-readable
        # form so no consumer has to re-derive it from `len(tracks)`.
        "completeness": completeness,
        "rip": rip_block,
        "accuraterip_summary": getattr(rip_log, "accuraterip_summary", "") or None,
        # RECOMPUTED from the final per-track data, not read off the parse.
        #
        # The parse-time string describes the WHOLE-DISC PASS. When the auto-fix
        # re-rips a track that missed AccurateRip, the addendum supersedes that
        # track's AR result — and on the first real disc to exercise it (the
        # Police re-rip, 2026-08-07) track 3 went from offset-variant-only to
        # fully verified while track 5 stayed partial. The parse-time sentence
        # still said **"2 of 14 tracks matched only an offset-variant pressing"**
        # while the verdict directly above it said **"the other 1"**, and both
        # were rendered into the same report and the same results pane.
        #
        # `accuraterip_counts` documents itself as "the single source both
        # `accuraterip_verdict` and `reconcile_ar_ctdb` read, so the banner, the
        # JSON, and the reconciliation line can never disagree on the tally" —
        # this field was the one that bypassed it. Routing it through the same
        # function is what makes that sentence true rather than aspirational.
        #
        # `partially_accurate_reported` below is deliberately NOT recomputed: it
        # is the ripper's own fraction, verbatim, and its whole value is being
        # what the ripper said rather than what we concluded.
        "partially_accurate_summary": _final_partial_summary(rip_log),
        # v20: the ripper's own fraction, verbatim, beside our sentence about it.
        "partially_accurate_reported": (
            getattr(rip_log, "partially_accurate_reported", "") or None
        ),
        "disc_duration": getattr(rip_log, "disc_duration", "") or None,
        "paranoia_counts": dict(getattr(rip_log, "paranoia_counts", {}) or {}) or None,
        # Adaptive read-speed ladder history: the speed / -Z each pass used and
        # whether it read clean (see read_speed_ladder.attempts_to_report). None
        # on a normal single-pass rip. `retried_tracks` records the per-track
        # auto-fix (each unstable track re-ripped alone with a harder -Z; whether
        # it converged and whether the better FLAC replaced the original).
        # `unstable_tracks` lists tracks the auto-fix could NOT rescue, and
        # `unresolved: true` FLAGS the disc when any remain (or a pass never read
        # clean) — surfaced, never papered over. In dynamic mode this also carries
        # a `secure_rerip` sub-block explaining why the targeted secure re-rip did
        # or didn't run (e.g. skipped because the disc isn't in AccurateRip).
        "read_speed": read_speed_block,
        # ETA trace kept "for posterity": a throttled series of samples pairing
        # the PC wall-clock time with our smoothed estimate, cyanrip's own ETA, the
        # read speed, and the event context (track + phase). Each sample is
        # backfilled with the ACTUAL time that remained (from the real finish) so
        # predicted-vs-actual is directly visible. None on a rip too short to
        # sample. NOT the estimate shown live.
        "eta_trace": _eta_trace_block(eta_trace, timing),
        # v49 (TASKS R160): cyanrip's own --diagnostics records of this rip, each
        # whole, with the sentence saying what a reader may rely on. Bulky, so it
        # is serialised near the end (`_BULK_KEYS_LAST`).
        "ripper_diagnostics": ripper_diagnostics_block(ripper_diagnostics),
        # Whole-disc loudness (integrated LUFS / LRA / true peak) from cyanrip's
        # "Album Loudness Summary"; per-track loudness lives in each track's
        # `replaygain`. None when absent (e.g. legacy-format logs).
        "album_loudness": dict(getattr(rip_log, "album_loudness", {}) or {}) or None,
        # v26: what those figures were measured over. cyanrip's "Album" rows cover
        # whatever audio was read, so on a `-l` or interrupted rip they are not the
        # album's (the fork, round 26 lap 4). Derived from the log's own footer.
        "album_loudness_covers": album_loudness.coverage(rip_log),
        # Never "No errors occurred" over an error line the ripper's own zero
        # count leaves out (`rip_health`, 2026-10-21); the same function the
        # window's status line asks. About the reads KEPT (v42, TASKS R59): when
        # every counted error was in a read the album replaced, it says so and
        # names them; the ripper's own sentence stays in `ripper_health_status`.
        "health_status": effective_health_status(
            rip_log,
            errors_in_replaced_reads_of(
                rip_log,
                (disc or {}).get("error_positions"),
                (read_speed_block or {}).get("retried_tracks"),
            ),
        )
        or None,
        "ripper_health_status": getattr(rip_log, "health_status", "") or None,
        "sha256_hash": getattr(rip_log, "sha256_hash", "") or None,
        # cyanrip's own log signature ("Log FUN512:") — its analogue to EAC's
        # signed log checksum, the one archival-forensic field we were dropping.
        "log_checksum": getattr(rip_log, "log_checksum", "") or None,
        # Whether the human ``.log`` parsed cleanly. A degraded read (a stray
        # non-UTF-8 byte forced ``errors="replace"``, or nothing parsed) is flagged
        # here so a thin/empty report isn't mistaken for a clean rip.
        "log_parse": log_parse_block,
        "tracks": track_blocks,
        "ctdb": ctdb,
        # The full post-rip verification suite in one place: AccurateRip lives in
        # `verdict`/`tracks`, CTDB stays at `ctdb` (back-compat), and this block
        # adds the FLAC-integrity decode + the transcode outcomes so a reader sees
        # every check the master (and any derived files) passed.
        # `gates` says WHY each result is or isn't populated ("ran" / "disabled" /
        # "backend self-verifies" / "flac-only"), so a null is never ambiguous.
        "verification": {
            "gates": gates,
            "flac_integrity": flac_integrity,
            "transcode": transcode,
            "derived": derived,
        },
        # The front-cover result — hits "good cover image" directly: found / why
        # not / how many files it was embedded in. None on a FLAC-only rip with no
        # art requested (see _cover_art).
        "cover_art": cover_art,
        # v49 (TASKS R201-R203): HDCD asked of the finished FLACs (never decoded),
        # the de-emphasised playback copy and the whole-disc image, each with what
        # became of it. None when the step was not run (nothing asked, an old rip).
        "derived_extras": _derived_extras(derived_extras_result),
        # v52 (TASKS R254): the kernel's SATA link errors about the drive during
        # this rip, so a cable, port or power fault is not read as the disc's.
        # Null until the post-rip check lands; `state: not_read` when the
        # kernel's log could not be read, which is not "no error".
        "kernel_link": link_report_block(kernel_link),
        # One consolidated, severity-tagged "what went wrong" list, derived from
        # the blocks above — the first thing a triager opens. Empty on a clean rip.
        "issues": issues,
        # Per-file SHA256 for long-term integrity checking (bit-rot). Embedded
        # here rather than a separate checksums.sha256 sidecar — one debug file.
        "checksums": (dict(checksums) if checksums else None),
        # The retag-surviving audio identity (schema v24). Kept as its own key
        # rather than folded into `checksums` because the two answer different
        # questions and a reader must not mistake one for the other: a SHA256
        # mismatch after a retag is expected, an audio-MD5 mismatch never is.
        "audio_md5": (dict(audio_md5) if audio_md5 else None),
        # v56 (TASKS R334, D13 A): a CANCELLED rip's kept tracks and their
        # checksums, here and nowhere else (cyanrip's signed log is left exact,
        # and no sidecar is written). Built from the same two digest maps as the
        # keys above, so a kept file's SHA-256 here is the one `checksums` holds.
        # Null for every rip that was not cancelled.
        "kept_tracks": kept_tracks.block(
            rip_log,
            str(outcome.get("status") or "") if isinstance(outcome, dict) else "",
            checksums,
            audio_md5,
        ),
        # Bulky, so it sits last: the embedded session log that makes this
        # report a self-contained debug record (None when not captured), and
        # the verbatim text of the companion files written beside it (None when
        # the caller supplied no paths — e.g. the `--compare` CLI).
        "debug": debug_log,
        "artifacts": artifacts,
    }
    # v54 (TASKS R43): built, eligible, sent, and why not, from the blocks above.
    if isinstance(built.get("ctdb"), dict):
        built["ctdb"]["submission"] = submission_block(built)
    # v61 (TASKS R459): what an AccurateRip submission would hold; nothing sends it.
    built["accuraterip_submission"] = accuraterip_submission_block(built)
    return _ordered_for_reading(built)


# The three blocks that dwarf everything else, biggest LAST. Measured on a real
# 14-track rip: `debug` 1.23 MB, `artifacts` 100 KB, `eta_trace` 103 KB — together
# 95% of a 1.5 MB report.
_BULK_KEYS_LAST: Final[tuple[str, ...]] = (
    "eta_trace",
    "ripper_diagnostics",  # v49: cyanrip's records, whole (tens of KB each)
    "artifacts",
    "debug",
)

# What a reader wants FIRST: is this report trustworthy, what happened, what went
# wrong. Anything not named here keeps its existing relative position in the middle.
_LEAD_KEYS_FIRST: Final[tuple[str, ...]] = (
    "schema_version",
    "generator",
    "generated_at",
    "self_check",
    "outcome",
    "verdict",
    "completeness",
    "diagnostics",
    "issues",
    "health_status",
    "ripper_health_status",
    "accuraterip_summary",
    "partially_accurate_summary",
    "partially_accurate_reported",
    "ripper_log_verification",
)


def _ordered_for_reading(report: dict) -> dict:
    """Reorder the top-level keys so a PARTIAL read answers the useful questions.

    **THE ONLY CONSUMER OF THIS FILE IS AN ANALYST READING IT** (the maintainer's
    framing: *"You're the only one reading the JSON file; make it efficient for
    you."*). JSON objects are order-preserving on the wire, so key order decides
    what a `head -c 40000` can see — and the measured order was hostile:

    * `self_check`, which says whether the report itself is *trustworthy*, sat at
      byte **1,515,002 of 1,516,421** — dead last, behind 1.23 MB of `debug`;
    * `tracks`, `issues` and `checksums` all sat past byte 147,000, pushed there by
      a 103 KB `eta_trace` wedged in at 14 KB.

    So: the decisive small blocks first, the three bulk blocks last, everything else
    keeps its relative order. **No key is added or removed** — this is purely the
    order they serialize in, so every existing consumer and every key-set test is
    unaffected. Pure; never raises.
    """
    lead = [k for k in _LEAD_KEYS_FIRST if k in report]
    bulk = [k for k in _BULK_KEYS_LAST if k in report]
    spoken_for = {*lead, *bulk}
    middle = [k for k in report if k not in spoken_for]
    return {k: report[k] for k in (*lead, *middle, *bulk)}


def _rip_block(
    rip_log: object,
    info: object,
    offset_lookup: OffsetLookup | None = None,
    ripper_diagnostics: Sequence[EmbeddedRecord] | None = None,
) -> dict:
    """The ``rip`` block: what the drive and the ripper binary actually did.

    Built by its own function rather than inline in :func:`_build`'s dict literal
    because ``issues`` derives from it — a second construction site would let the
    enumerated "what went wrong" list and the block it summarises disagree.
    """
    identity = _ripper_identity(rip_log)
    approval = _ripper_approval(rip_log)
    return {
        "drive": getattr(info, "drive", "") or None,
        "extraction_engine": getattr(info, "extraction_engine", "") or None,
        "read_offset_correction": getattr(info, "read_offset_correction", None),
        # v39 (an addition): whether that offset is the AccurateRip list's for
        # the drive the log names, and whether this rip's AccurateRip matches
        # re-confirm it (KDD-31): the two pieces of evidence side by side.
        "read_offset_check": check_read_offset(
            drive_banner=getattr(info, "drive", ""),
            applied=getattr(info, "read_offset_correction", None),
            lookup=offset_lookup,
            tracks=getattr(rip_log, "tracks", None),
        ),
        "defeat_audio_cache": getattr(info, "defeat_audio_cache", None),
        "overread_lead_out": getattr(info, "overread_lead_out", None),
        "gap_detection": getattr(info, "gap_detection", "") or None,
        "cd_r_detected": getattr(info, "cd_r_detected", None),
        # Whether the drive reports it can change read speed. False: it said it
        # cannot, or refused the speed it was asked for. None when the log didn't
        # say, a speed alone (`8x`) included, which is a request (v61).
        "speed_changeable": getattr(info, "speed_changeable", None),
        "speed_line": getattr(info, "speed_line", "") or None,
        # v11: three facts that reach the human-readable EAC-layout log and were
        # absent from the machine record, so an automated consumer could not see
        # what the rip actually did. `c2_pointers` is the field the fork's §2.5
        # change exists to fill: None = capability only / nothing stated, False =
        # explicitly not used, which is EAC's "No".
        "c2_pointers": getattr(info, "c2_pointers", None),
        # v46: what the same line says the capabilities page declares, as a state,
        # `"not_present"` included (another ripper's log has told us nothing).
        "c2_declared": getattr(info, "c2_declared", DRIVE_FACT_NOT_PRESENT),
        "c2_declared_reason": getattr(info, "c2_declared_reason", "") or None,
        # v39: the fork's `.26` drive-header lines, as a STATE each, never a
        # boolean. Copied as the parser left them, `"not_present"` included: a
        # build that printed no line has told us nothing about the drive, and
        # the report says so in a word rather than with a null a reader could
        # take for "no". The reason is the ripper's own parenthetical
        # (`capabilities page, not measured`, `drive's current profile`, `image`).
        "accurate_stream": getattr(info, "accurate_stream", DRIVE_FACT_NOT_PRESENT),
        "accurate_stream_reason": getattr(info, "accurate_stream_reason", "") or None,
        # v51: `.38`'s `Accurate stream measured:` line, under
        # `--measure-accurate-stream` only: what re-reading one span found,
        # beside the declaration above (`accurate_stream_measured.py`);
        # `not_present` for every app rip, which does not send the flag.
        "accurate_stream_measured": accurate_stream_measured_block(
            getattr(info, "accurate_stream_measured", None)
        ),
        "recordable": getattr(info, "recordable", DRIVE_FACT_NOT_PRESENT),
        "recordable_reason": getattr(info, "recordable_reason", "") or None,
        # v41: the fork's proposed `Re-read limit:` header line (round 36 lap 10
        # S11): the seconds a `-Z` track's reads may take, as a state, so a rip
        # that set no limit reads `not_present` in a word.
        "reread_time_limit_seconds": getattr(info, "reread_time_limit_seconds", None),
        "reread_time_limit_state": getattr(
            info, "reread_time_limit_state", TIME_LIMIT_NOT_PRESENT
        ),
        "reread_time_limit_text": getattr(info, "reread_time_limit_text", "") or None,
        # v42 (TASKS R117): `.28`'s disc-level `Pregap searches:` and `Names
        # shortened:` blocks, which reached nothing; null when no block was printed.
        "pregap_searches": _pregap_searches_block(info),
        # v58: `.40`'s `Pregap re-reads:` block, the re-reads the same way.
        "pregap_rereads": _pregap_rereads_block(info),
        "names_shortened": _names_shortened_block(info),
        # v43: `.29`'s `Secure re-reads:` footer, checked against the track rows.
        "secure_rereads": secure_rereads_footer.report_block(
            getattr(rip_log, "secure_rereads", None),
            getattr(rip_log, "tracks", ()) or (),
        ),
        "paranoia_level": getattr(info, "paranoia_level", "") or None,
        "overread_mode": getattr(info, "overread_mode", "") or None,
        # Which cyanrip BINARY produced this rip ("release", "fork", a git
        # describe). The only provenance separating an official build from a local
        # one, and they can differ in pre-gap metadata and peak values.
        "ripper_build": getattr(rip_log, "ripper_build", "") or None,
        # v14: the ripper's OWN completion verdict, counts and reason —
        # not our count of how many tracks its log happened to mention.
        # Tri-state: `null` means the footer was absent, which is what a
        # killed rip looks like, and must never be read as `false`
        # ("finished, and reported failure"). Per the fork (handshake
        # round 4, Q10) this footer is the only structural difference
        # between a truncated log and a short one — the cue cannot tell.
        "rip_completed": getattr(rip_log, "rip_completed", None),
        "interrupted_at": getattr(rip_log, "interrupted_at", None),
        "rip_completed_tracks": getattr(rip_log, "rip_completed_tracks", None),
        "rip_completed_total": getattr(rip_log, "rip_completed_total", None),
        "rip_completed_reason": getattr(rip_log, "rip_completed_reason", "") or None,
        # v55: `.39`'s tracks the person stopped before a whole read finished.
        "tracks_not_read_whole": [
            n
            for n in getattr(rip_log, "tracks_not_read_whole", ()) or ()
            if isinstance(n, int) and not isinstance(n, bool)
        ],
        # The argv the ripper reports RECEIVING (fork-only). We separately
        # record the argv we spawned it with in `outcome.ripper_argv`; when
        # those two disagree, something between us mangled an argument, and
        # that gap is invisible from either end alone.
        "invoked_as": getattr(rip_log, "invoked_as", "") or None,
        # v17: the ripper's OWN statement of what it was built from, and who it was
        # told the caller was. Both fork-only, both verbatim, both `null` on stock.
        #
        # `ripper_handshake_note` is a second, INDEPENDENT witness to provenance:
        # `ripper_handshake_approval` (v15) is *our* verdict on the banner, while this
        # is what the fork's build system compiled into the binary. When the two
        # disagree, the disagreement is the finding — and a build from an open round
        # says so here permanently, which no banner can.
        # v19: the fork's stall watchdog verdict, verbatim. `null` on stock, which
        # never prints the line — a THIRD state beside "none" and a count, because
        # "no stalls measured" and "stalls not measured" are different claims.
        "read_stalls": getattr(rip_log, "read_stalls", "") or None,
        # The count inside it, tri-state: 0 = measured none, N = that many stalled,
        # null = not measured / not reported / a shape we did not recognise. Never
        # replaces the verbatim text above — an unrecognised shape must leave the
        # ripper's own sentence intact rather than reduce it to a wrong number.
        "read_stalls_count": getattr(rip_log, "read_stalls_count", None),
        "ripper_handshake_note": getattr(rip_log, "handshake_note", "") or None,
        "ripper_consumer": getattr(rip_log, "consumer", "") or None,
        # v13: the *classified* answer, so a consumer does not have to know
        # which tags mean "our fork". Tri-state on purpose — `null` is "not
        # determined", and must never be read as `false`. An unrecognised
        # tag is an absence of evidence, not evidence of a stock binary.
        "ripper_is_platterpus_fork": identity.is_fork,
        "ripper_identity": identity.kind,
        "ripper_identity_detail": identity.detail,
        # v15: is this the build BOTH projects affirmatively verified?
        #
        # A different question from `ripper_identity`, which answers "fork,
        # stock, or undetermined". This answers "the build a closed handshake
        # round approved" — and it is checked HERE, at rip time, because a
        # release gate runs once on a machine that never rips a disc. Tri-state
        # like everything else about provenance: `not_determined` for an absent
        # or unreadable build tag is a real answer, and never a pass.
        "ripper_handshake_approval": approval.verdict,
        "ripper_handshake_approval_detail": approval.detail,
        "ripper_handshake_approved_build": approval.approved_banner,
        "ripper_handshake_approved_for_platterpus": approval.approved_for_platterpus,
        "ripper_handshake_approved_by_round": approval.approved_by_round,
        "creation_date": getattr(rip_log, "creation_date", "") or None,
        # TOC-derived disc identity (cyanrip's "DiscID:"/"CDDB ID:" lines).
        # The truest "same physical disc" key — stable across re-rips and
        # independent of any MusicBrainz release edit — so the re-rip
        # comparison (rip_compare) keys on the MB Disc ID first. None on a
        # legacy-format log / when cyanrip didn't print them.
        "musicbrainz_disc_id": getattr(rip_log, "disc_id", "") or None,
        "cddb_id": getattr(rip_log, "cddb_id", "") or None,
        # v47: the `Disc MCN:` row as a state (`disc_mcn.py`), always present.
        "disc_mcn": disc_mcn.report_block(getattr(rip_log, "disc_mcn", None)),
        # v49 (TASKS R160): which tracks' encoders failed, from cyanrip's own
        # record (`encode_failures`, per track since `/8`), beside the footer's
        # `Encoder errors:` count, compared (`record_encode_failures.py`).
        "encode_failures": encode_failures_block(
            ripper_diagnostics,
            log_failed_tracks=getattr(rip_log, "encoder_failed_tracks", None),
        ),
        # v49 (R223): `.37`'s `Tray lock:` row, whether the drive held the tray
        # for the rip we asked to lock it; a refusal is a measurement.
        "tray_lock": tray_lock_block(getattr(rip_log, "tray_lock", None)),
        # v58: `.40`'s `Lock at exit:` row, the drive's lock state at the end.
        "lock_at_exit": lock_at_exit_block(getattr(rip_log, "lock_at_exit", None)),
        # v61 (R475): what came of asking for the drive's best speed again.
        "speed_at_exit": getattr(rip_log, "speed_at_exit", "") or None,
        # v61 (R515): which files got the tags cyanrip adds at the end.
        "final_tags": final_tags_block(getattr(rip_log, "final_tags", None)),
        # v60 (R439): the lines a disc that leaves the drive mid-rip brings.
        "media_change": media_change.report_block(
            getattr(rip_log, "media_change", None)
        ),
        # The release id the RIPPER resolved and used, off its own header — the
        # witness that its parse of our single colon-delimited `-a` blob put our
        # release id where we meant it to. `outcome.ripper_argv` shows what it
        # received; only this shows what it used. `issues` compares the two.
        "ripper_release_id": getattr(rip_log, "release_id", "") or None,
        # v34: the disc's AccurateRip ID as the ripper printed it (`.23`+), the
        # key its AccurateRip lookup was made under. None on any earlier build.
        "accuraterip_disc_id": getattr(rip_log, "accuraterip_disc_id", "") or None,
        # v40: the files `.27`'s footer says a failed encoder did not write whole,
        # screened; null when the log names none (an older build says nothing),
        # with the count of any the parse did not keep beside it.
        "not_written_whole": written_whole.report_list(rip_log),
        "not_written_whole_not_kept": written_whole.not_kept(rip_log),
    }


def _search_pair(value: object) -> list[int] | None:
    """A track's two pre-gap search counts as a JSON list, or None.

    Only a real pair of ints passes: the report is read by other tools, and a
    malformed value is written as "not stated" rather than as something that
    looks like a measurement.
    """
    if (
        isinstance(value, tuple)
        and len(value) == 2
        and all(isinstance(v, int) and not isinstance(v, bool) for v in value)
    ):
        return [value[0], value[1]]
    return None


def _sound_confirmed_by(row: dict) -> str | None:
    """What confirms the sound of a track's file, for ``filled_in.finding``."""
    if row.get("accuraterip_verified") is True:
        return "accuraterip"
    if (row.get("record") or {}).get("kind") == RECORD_REPAIRED:
        return "ctdb_repair"
    return "ctdb" if (row.get("proof") or {}).get("kind") == PROOF_CTDB else None


def _track(
    track: object,
    proof: TrackProof | None = None,
    record: TrackRecordBlock | None = None,
    *,
    encode_failures: int | None = None,
    unreadable: UnreadableBlock | None = None,
    ctdb_row: object | None = None,
) -> dict:
    """One track's block. ``proof`` is from :func:`track_proof.track_proof`, with
    the chase and CTDB facts only the report holds; without it (a caller that has
    neither) the track's own fields decide it. ``record`` is
    :func:`track_record.record_block` (v45), likewise from the track's own fields
    when not given."""
    if proof is None:
        proof = track_proof(track)
    if record is None:
        record = record_block(track_record(track))
    return {
        "number": getattr(track, "number", None),
        "filename": getattr(track, "filename", "") or None,
        "test_crc": getattr(track, "test_crc", "") or None,
        "copy_crc": getattr(track, "copy_crc", "") or None,
        "status": getattr(track, "status", "") or None,
        # How many read passes cyanrip needed (its "(after N rips)"); None for
        # legacy-format logs / a clean single-pass cyanrip track.
        "rip_count": getattr(track, "rip_count", None),
        # cyanrip's -Z secure re-read verdict: True = N+1 reads were identical;
        # False = it hit the repeat limit first, which at -Z 2 and up can follow
        # two reads that did agree (the reliable
        # per-track read-instability flag); None = -Z off / older log. Was parsed
        # but not serialized before v9 — the read-effort signal in machine form.
        "secure_rerip_converged": getattr(track, "secure_rerip_converged", None),
        # Schema 39 (TASKS R7): the read kept at the limit on AccurateRip's word,
        # from the fork's proposed clause; None on every build released so far.
        "secure_rerip_kept_read": _kept_read_block(
            getattr(track, "secure_rerip_kept_read", None)
        ),
        # Schema 41: WHICH limit stopped a re-read that did not converge, the
        # repeat limit or the fork's proposed time limit (round 36 lap 10 S11).
        "secure_rerip_limit_stop": _limit_stop_block(
            getattr(track, "secure_rerip_limit_stop", None)
        ),
        # Schema 44: `.30`'s `Other read:` lines, each -Z read NOT kept, beside
        # the kept read's own facts above; null when none was printed.
        "other_reads": other_reads_line.block(
            getattr(track, "other_reads", ()),
            getattr(track, "other_reads_not_kept", 0),
        ),
        # Schema 42 (TASKS R114): the album pass's own -Z facts for a track a
        # securing read replaced; the fields above describe the shipped read.
        "first_pass_reread": _first_pass_block(
            getattr(track, "first_pass_reread", None)
        ),
        # Per-track extraction diagnostics cyanrip logs (None on legacy-format logs):
        # the drive speed this track read at (×), the extraction quality (%),
        # whether pre-emphasis was flagged, and the sample peak level. Surfaced
        # so a marginal track's read conditions are visible in the report.
        "extraction_speed": getattr(track, "extraction_speed", None),
        "extraction_quality": getattr(track, "extraction_quality", None),
        "pre_emphasis": getattr(track, "pre_emphasis", None),
        "peak_level": getattr(track, "peak_level", None),
        # v10. Five facts the parser has been reading and the machine record
        # dropped — the JSON is meant to be the one file that explains a rip, so
        # a field that reaches the human-readable EAC log and not this file is a
        # hole in that promise.
        #
        # How long extraction took (seconds). Fork-only — deployed cyanrip 0.9.3
        # does not print it, so it stays None there. Deliberately NOT converted
        # into `extraction_speed`: what the fork's interval covers is unknown,
        # and a derived multiple would be a guess wearing EAC's label.
        "extraction_elapsed_seconds": getattr(
            track, "extraction_elapsed_seconds", None
        ),
        # v40: when the read the files carry began (`.27`'s `Kept read began:`),
        # and the state beside it, so an absent line reads `not_present` in a
        # word rather than as a null a reader could take for "never read".
        "kept_read_began": getattr(track, "kept_read_began", "") or None,
        "kept_read_began_state": (
            getattr(track, "kept_read_began_state", "") or KEPT_READ_NOT_PRESENT
        ),
        # v48 (TASKS R227): the fork's proposed `Pregap sample peak:` row, how
        # loud the span before track 1 is; `not_present` on every build so far.
        "pregap_peak": pregap_peak.report_block(getattr(track, "pregap_peak", None)),
        # Frames of SILENCE the ripper appended because it could not read the
        # disc that far. This one is NOT fork-only — 0.9.3 prints it, on the last
        # track, whenever overread is off, and both committed reference rips
        # contain it. It says the track's final frames are fabricated rather than
        # disc audio, which is the most archival-relevant per-track fact we hold,
        # and it reached the EAC-layout log but never the JSON.
        "appended_silence_frames": getattr(track, "appended_silence_frames", None),
        # v48: the silence in samples, when stated (`.36`); and `Prepended:`.
        "appended_silence_samples": getattr(track, "appended_silence_samples", None),
        "prepended_silence_frames": getattr(track, "prepended_silence_frames", None),
        "prepended_silence_samples": getattr(track, "prepended_silence_samples", None),
        # v34: a DATA track's own CRC32 and sector-EDC verdict (`.23`+, which
        # copies a data track to a `.bin`). Never in `copy_crc`, which is audio's
        # EAC CRC and what the AccurateRip tally counts. None on audio tracks.
        "data_crc32": getattr(track, "data_crc32", "") or None,
        "data_sector_edc": getattr(track, "data_sector_edc", "") or None,
        # v35: the disc's own ISRC as the log's `Disc ISRC:` line states it (`.24`+),
        # beside the tag's `isrc`. None on an earlier build: not stated, not "none".
        "disc_isrc": getattr(track, "disc_isrc", "") or None,
        "disc_isrc_state": getattr(track, "disc_isrc_state", "") or None,
        "disc_isrc_reason": getattr(track, "disc_isrc_reason", "") or None,
        # v37: the `Beyond disc:` line (`.24`+, `-O` only): frames read from
        # outside the disc, and how many of them the drive refused, which the
        # ripper wrote as silence. Copied as-is: None is "not stated", and an `or
        # None` here would turn a measured 0 refused into "not stated".
        "beyond_disc_frames_refused": getattr(
            track, "beyond_disc_frames_refused", None
        ),
        "beyond_disc_frames": getattr(track, "beyond_disc_frames", None),
        # Absolute disc geometry (sectors). EAC's "TOC of the extracted CD" is
        # derived from these exactly, so without them the JSON could not
        # reconstruct a table the .log already shows.
        "start_sector": getattr(track, "start_sector", None),
        "end_sector": getattr(track, "end_sector", None),
        # v49 (TASKS R192): `.35`'s `Session gap:` line, which says `end_sector`
        # is cyanrip's assumption (the CD-Extra gap cut with no answer from the
        # drive), with the frames cut and the sentence every surface prints; null
        # when the log printed no such line (`session_gap.py`).
        "session_gap": session_gap_block(getattr(track, "session_gap", None)),
        # v62: `.43`'s `Filled in:` line, None when not printed (`filled_in.py`).
        "filled_in": filled_in.report_block(getattr(track, "filled_in", None)),
        # v62: whether this cyanrip may have moved the track (`moved_track.py`).
        "place_in_doubt": track_place.in_doubt(track),
        # ... what proves its place all the same, and where CTDB has it.
        "place_settled_by": track_place.settled_by(
            track, ctdb_row, repaired=record["kind"] == RECORD_REPAIRED
        ),
        "place_ctdb_samples_away": track_place.samples_away(ctdb_row),
        # The pre-gap's LENGTH (0 = the ripper measured none; None = it reported
        # nothing usable) and, separately, the absolute position its INDEX 00
        # begins at. Both, because they are different quantities and v10 shipped
        # the position under the length's name — an 89x over-claim in the EAC row
        # on a real disc (see parsers.rip_log.TrackResult for the numbers).
        "pregap_sectors": getattr(track, "pregap_sectors", None),
        "pregap_start_lsn": getattr(track, "pregap_start_lsn", None),
        # Three states, never two. "unknown" (the ripper tried and could not
        # tell) must not serialize as a 0-length gap — see TrackResult.
        "pregap_state": getattr(track, "pregap_state", "") or None,
        "pregap_unknown_reason": getattr(track, "pregap_unknown_reason", "") or None,
        "pregap_length_frames": getattr(track, "pregap_length_frames", None),
        "pregap_source": getattr(track, "pregap_source", "") or None,
        # v39: `.26`'s two sub-channel searches of this pre-gap, first first, when
        # they DISAGREED; null otherwise (an older build, agreement, or a second
        # search that did not complete, which the log does not tell apart). A list
        # because that is what JSON makes of a pair.
        "pregap_search_frames": _search_pair(
            getattr(track, "pregap_search_frames", None)
        ),
        # v40: what `.27`'s sub-channel search saw (`Pregap search:`), so a reader
        # of an `unknown` pre-gap can tell reads that failed the CRC from frames
        # that answered for another sector; null when the log printed no line.
        "pregap_search": pregap_search_block(getattr(track, "pregap_search", None)),
        # v51: what `.38`'s raw P-W re-read of the sector that search left
        # undecided came to (`Pregap re-read:`, `pregap_reread.py`); null when
        # the log printed no line, never "no re-read was needed".
        "pregap_reread": pregap_reread_block(getattr(track, "pregap_reread", None)),
        # v43: `.29`'s proposed lines (`ripper_track_notes`), each null unless
        # printed: an undecided pre-gap's two bounds, the filters that changed
        # the audio after its checksums, and what the ripper says the file holds.
        "pregap_undecided_frames": _search_pair(
            getattr(track, "pregap_undecided_frames", None)
        ),
        "filtered": track_notes.filter_block(getattr(track, "filtered", None)),
        "ripper_cover_art": track_notes.cover_art_block(
            getattr(track, "ripper_cover_art", None)
        ),
        # ReplayGain / loudness tags cyanrip wrote into the FLAC (raw strings) —
        # the machine-readable record of what was tagged. None when absent.
        "replaygain": (dict(getattr(track, "replaygain", {})) or None),
        # The shared confidence>=1 rule — same as the banner and disc panel.
        "accuraterip_verified": track_accuraterip_verified(track),
        # v40 (plan of record 2026-10-26, row 8): how AccurateRip contradicts
        # this copy, from the one predicate the EAC-layout log and the results
        # table ask: "wrong" (frame 450 matched, the whole track did not),
        # "differs" (compared, nothing matched), or None. `status` above stays
        # the ripper's own word ("ripped successfully"), so this is the field
        # that says a track is not fine.
        "accuraterip_contradiction": track_accuraterip_contradiction(track),
        # v40 (plan of record row 9): which proof this copy has, in the line the
        # EAC-layout log prints, plus CTDB's per-track result, which that log is
        # written too early to hold.
        "proof": {"kind": proof.kind, "line": proof.line},
        # v45 (G3, 2026-11-11): HOW this copy was verified (first read, re-read n
        # of m, kept at the -Z limit for AccurateRip, chase attempt k, repaired
        # from CTDB, or not verified), in the line the EAC-layout log's Record:
        # row prints, with whether its reads disagreed and whether a repair
        # rewrote it (`track_record.py`).
        "record": record,
        # v53 (TASKS R49): "Not verified: unreadable on this drive", with every
        # pass's reads, their time and paranoia's counts, and the bound that
        # ended the re-reads (`unreadable_words.UnreadableBlock`); null when the
        # verdict does not apply.
        "unreadable_on_this_drive": unreadable,
        # v49 (TASKS R160): how many of this track's encoders failed, from
        # cyanrip's own record; null when the record was not embedded, is older
        # than `/8`, or its row carries no count. Never 0 for "not known".
        "encode_failures": encode_failures,
        # cyanrip's per-track "Accurip:" status text — the only thing that says
        # whether a lookup happened. Without it a consumer cannot tell "compared
        # and disagreed" from "never asked", which is the distinction the on-screen
        # cell and the EAC row were both getting wrong.
        "accuraterip_lookup": getattr(track, "accuraterip_lookup", None),
        "paranoia_counts": dict(getattr(track, "paranoia_counts", {}) or {}),
        "accuraterip": {
            "v1": _ar(getattr(track, "accuraterip_v1", None)),
            "v2": _ar(getattr(track, "accuraterip_v2", None)),
            # cyanrip's "Accurip 450": one frame's checksum ("partially
            # accurately ripped"; the key name is historical, see
            # `one_frame_match`). Surfaced as data; NOT counted as verified.
            "offset_450": _ar(getattr(track, "accuraterip_offset", None)),
        },
    }


def _ar(ar: object) -> dict | None:
    if ar is None:
        return None
    return {
        "result": getattr(ar, "result", "") or None,
        "confidence": getattr(ar, "confidence", None),
        "local_crc": getattr(ar, "local_crc", None),
        "remote_crc": getattr(ar, "remote_crc", None),
    }


def _hex_crc(value: object) -> str | None:
    """Render a CTDB integer CRC as 8-digit uppercase hex (matches the
    AccurateRip CRC style elsewhere in the report); None passes through."""
    if isinstance(value, int):
        return f"{value:08X}"
    return None


def _failure_details(result: object | None) -> list[dict] | None:
    """Serialize a result's ``failure_details`` — the tool's own words per file.

    Every post-rip adapter that runs an external tool now carries, per failed file,
    that tool's exit code, exact argv and complete output. This lifts them into the
    JSON so a report says *why* a file failed rather than only *that* it did.

    ``None`` (not ``[]``) when the adapter predates the field, so a reader can tell
    "no failures" from "this writer could not say". Never raises: reads defensively
    and skips anything that will not serialize.
    """
    details = getattr(result, "failure_details", None)
    if not details:
        return None
    out: list[dict] = []
    for detail in details:
        to_json = getattr(detail, "to_json", None)
        if callable(to_json):
            try:
                block = to_json()
            except Exception:  # noqa: BLE001 — a report must never fail to build
                log.exception("rip_report: could not serialize a failure detail")
                continue
            if isinstance(block, dict):
                out.append(block)
    return out or None


def _flac_verify(result: object | None) -> dict | None:
    """Serialize a FlacVerifyResult (decode==stored-MD5 test of the masters).

    ``ran`` distinguishes "verified and passed/failed" from "couldn't run"
    (e.g. the ``flac`` binary is absent); ``failures`` lists any files that
    failed the decode test. None when no verify was attempted.
    """
    if result is None:
        return None
    failures = getattr(result, "failures", ()) or ()
    return {
        "ran": bool(getattr(result, "ran", False)),
        "ok": bool(getattr(result, "ok", False)),
        "checked": getattr(result, "checked", 0),
        "failures": [str(p) for p in failures],
        # What `flac --test` ACTUALLY SAID about each failed file. Before this the
        # report named the files and could not name the reason, so "3 file(s) failed"
        # was the whole diagnosis — see `adapters.tool_run`.
        "failure_details": _failure_details(result),
        "error": getattr(result, "error", "") or None,
    }


def _transcode(result: object | None) -> dict | None:
    """Serialize a TranscodeResult (deriving MP3/WavPack/WAV from the master).

    None when the rip was FLAC-only (no transcode happened)."""
    if result is None:
        return None
    failures = getattr(result, "failures", ()) or ()
    return {
        "ran": bool(getattr(result, "ran", False)),
        "ok": bool(getattr(result, "ok", False)),
        "transcoded": getattr(result, "transcoded", 0),
        "failures": [str(p) for p in failures],
        # ffmpeg's own exit code, argv and output per failed file.
        "failure_details": _failure_details(result),
        "error": getattr(result, "error", "") or None,
        # v39: MP3 only, the ReplayGain measured on the MP3s; null otherwise.
        "replaygain": _transcode_replaygain(result),
        # v42: the argv the first file that encoded was encoded with, as spawned;
        # null when none encoded. Which encoder and quality reached ffmpeg.
        "encoder_argv": list(getattr(result, "encoder_argv", ()) or ()) or None,
    }


def _transcode_replaygain(result: object) -> dict[str, object] | None:
    """The MP3s' re-measured ReplayGain block, or None (not MP3, or nothing written)."""
    replaygain = getattr(result, "replaygain", None)
    to_json = getattr(replaygain, "to_json", None)
    return to_json() if callable(to_json) else None


def _derived_verify(result: object | None) -> dict | None:
    """Serialize a DerivedVerifyResult (proof of the MP3/WavPack/WAV outputs).

    ``lossless`` records which proof was applied so a reader is never misled:
    for WAV/WavPack ``ok`` means bit-identical to the FLAC master; for MP3 it
    means every file decoded cleanly and the set is complete — explicitly NOT
    bit-identity (a lossy file can't match). ``mismatches`` (lossless only) are
    derived files whose PCM differs from the master — a real defect. None when
    the rip was FLAC-only (nothing derived)."""
    if result is None:
        return None
    failures = getattr(result, "failures", ()) or ()
    mismatches = getattr(result, "mismatches", ()) or ()
    lossless = bool(getattr(result, "lossless", False))
    return {
        "format": getattr(result, "fmt", "") or None,
        "lossless": lossless,
        # What "ok" attests, spelled out so the JSON is self-describing.
        "proof": (
            "bit-identical PCM vs FLAC master"
            if lossless
            else "decodes cleanly + complete (lossy; NOT bit-identical)"
        ),
        "ran": bool(getattr(result, "ran", False)),
        "ok": bool(getattr(result, "ok", False)),
        "complete": bool(getattr(result, "complete", False)),
        "checked": getattr(result, "checked", 0),
        "expected": getattr(result, "expected", 0),
        "failures": [str(p) for p in failures],
        "mismatches": [str(p) for p in mismatches],
        "error": getattr(result, "error", "") or None,
        # Schema 40: the verify gave up waiting for the transcode (run C).
        "timed_out_waiting_for_transcode": bool(
            getattr(result, "timed_out_waiting_for_transcode", False)
        ),
    }


def _ctdb(result: object | None) -> dict | None:
    if result is None:
        return None
    verdict = getattr(getattr(result, "verdict", None), "value", None)
    db_crcs = getattr(result, "db_crcs", ()) or ()
    return {
        "verdict": verdict,
        "confidence": getattr(result, "confidence", None),
        "trustworthy": getattr(result, "trustworthy", None),
        # The weight behind the verdict (v38): the strongest entry's confidence,
        # all entries' confidence summed, and whether the entry we matched is
        # outvoted by a stronger one. A match at confidence 1 beside an entry of
        # 1,405 is a minority agreement, not corroboration.
        "best_confidence": getattr(result, "best_confidence", None),
        "total_confidence": getattr(result, "total_confidence", None),
        "outvoted": getattr(result, "outvoted", None),
        # The offset sweep (v39, TASKS R43): how far either side our whole-disc
        # CRC was compared (0: aligned only), and where the strongest matched
        # entry's pressing sits from ours (0 aligned, null without a match).
        "offset_range": getattr(result, "offset_range", None),
        "matched_offset": getattr(result, "matched_offset", None),
        "crc_validated": getattr(result, "crc_validated", None),
        # Include the CRCs + message so a consumer can audit a match, not just
        # see the verdict (hex to match the per-track AccurateRip CRC style).
        "our_crc": _hex_crc(getattr(result, "our_crc", None)),
        "matched_crc": _hex_crc(getattr(result, "matched_crc", None)),
        # The database's CRC(s) for this TOC + how many entries it had. With
        # `our_crc` this makes a no_match self-diagnosing: a reader (or the
        # KDD-16 calibration) sees exactly what we computed vs what the DB
        # expected, without a second live lookup.
        "entry_count": len(db_crcs),
        "db_crcs": [_hex_crc(c) for c in db_crcs],
        "message": getattr(result, "message", "") or None,
        # Per track (v39, TASKS R43): what CTDB's per-track CRCs say about each
        # track. Null when the check never computed our CRCs.
        "tracks": _ctdb_tracks(getattr(result, "tracks", ())),
        # Where it differs (v40, R43): the parity-based localisation's outcome.
        "localisation": _ctdb_localisation(getattr(result, "localisation", None)),
        # The repair (v44, R43): what was rewritten toward which entry, and the
        # CRCs that proved it, or why it was refused. Null when none was asked.
        "repair": _ctdb_repair(getattr(result, "repair", None)),
        # The verify run again on the repaired files (v44, still unreleased, R133).
        # BESIDE the read's verdict above, never in its place: those fields are the
        # record of the read (KDD-24) and what an acceptance step grades.
        "after_repair": _ctdb_after_repair(getattr(result, "after_repair", None)),
    }


#: The fields of ``ctdb.after_repair`` (v44, R133): ``report_types.
#: CtdbAfterRepairBlock``, held equal to it by ``tests/test_ctdb_repair_auto.py``.
AFTER_REPAIR_KEYS: tuple[str, ...] = (
    "verdict",
    "confidence",
    "trustworthy",
    "best_confidence",
    "total_confidence",
    "outvoted",
    "matched_offset",
    "our_crc",
    "matched_crc",
    "message",
    "tracks",
)


def _ctdb_after_repair(result: object | None) -> dict[str, object] | None:
    """Serialize ``CtdbVerifyResult.after_repair`` (v44): the fresh verify, in brief.

    The verdict and its weight, the CRCs and the per-track rows, taken from
    :func:`_ctdb` itself so each field is serialised one way only; no
    localisation, repair or nested re-verify, which a check of already-repaired
    files has no business carrying.
    """
    full = _ctdb(result)
    if full is None:
        return None
    return {key: full.get(key) for key in AFTER_REPAIR_KEYS}


def _ctdb_localisation(found: object | None) -> dict[str, object] | None:
    """Serialize ``CtdbVerifyResult.localisation`` (``ctdb/differences.py``)."""
    if found is None:
        return None
    rows = getattr(found, "entries", ()) or ()
    return {
        "status": getattr(getattr(found, "status", None), "value", None),
        "reason": getattr(found, "reason", "") or None,
        "entries_tried": [
            {
                "entry_id": getattr(row, "entry_id", None),
                "confidence": getattr(row, "confidence", None),
                "status": getattr(getattr(row, "status", None), "value", None),
                "offset": getattr(row, "offset", None),
                "samples_located": len(getattr(row, "words", ()) or ()),
                "reason": getattr(row, "reason", "") or None,
            }
            for row in rows
        ],
    }


#: The most corrected words ``ctdb.repair.words`` lists; the rest are counted in
#: ``words_elided``, never dropped silently (a disc's worst case is ~94,000).
_MAX_REPAIR_WORDS: int = 1000


def _ctdb_repair(record: object | None) -> dict[str, object] | None:
    """Serialize ``CtdbVerifyResult.repair`` (v44; ``ctdb/repair_types.py``)."""
    if record is None:
        return None
    words = getattr(record, "words", ()) or ()
    words = words if isinstance(words, tuple | list) else ()

    def _crc(owner: object, name: str) -> str | None:
        return _hex_crc(getattr(owner, name, None))

    return {
        "status": getattr(getattr(record, "status", None), "value", None),
        "reason": getattr(record, "reason", "") or None,
        "entry_id": getattr(record, "entry_id", "") or None,
        "confidence": getattr(record, "confidence", None),
        "offset": getattr(record, "offset", None),
        "cuetools_offset": getattr(record, "cuetools_offset", None),
        "disc_crc_expected": _crc(record, "disc_crc_expected"),
        "disc_crc_before": _crc(record, "disc_crc_before"),
        "disc_crc_after": _crc(record, "disc_crc_after"),
        "words": [
            {
                "track": getattr(w, "track", None),
                "frame": getattr(w, "frame", None),
                "channel": getattr(w, "channel", None),
                "disc_word": getattr(w, "disc_word", None),
                "value": f"{getattr(w, 'value', 0):04X}",
            }
            for w in words[:_MAX_REPAIR_WORDS]
        ],
        "words_elided": max(0, len(words) - _MAX_REPAIR_WORDS),
        "tracks": [
            {
                "track": getattr(t, "track", None),
                "path": getattr(t, "path", None),
                "original_kept_as": getattr(t, "original_kept_as", None),
                "samples_corrected": getattr(t, "samples_corrected", None),
                "pcm_crc32_before": _crc(t, "pcm_crc32_before"),
                "pcm_crc32_after": _crc(t, "pcm_crc32_after"),
                "ctdb_crc_expected": _crc(t, "ctdb_crc_expected"),
                "ctdb_crc_before": _crc(t, "ctdb_crc_before"),
                "ctdb_crc_after": _crc(t, "ctdb_crc_after"),
                "accuraterip_v1_before": _crc(t, "accuraterip_v1_before"),
                "accuraterip_v2_before": _crc(t, "accuraterip_v2_before"),
                "accuraterip_v1_after": _crc(t, "accuraterip_v1_after"),
                "accuraterip_v2_after": _crc(t, "accuraterip_v2_after"),
                # v45 (TASKS R138, G2): AccurateRip's database about the two above.
                "accuraterip_v1_database": _ar_answer(t, "accuraterip_v1_database"),
                "accuraterip_v2_database": _ar_answer(t, "accuraterip_v2_database"),
            }
            for t in (getattr(record, "tracks", ()) or ())
        ],
        "encoder_argv": list(getattr(record, "encoder_argv", ()) or ()) or None,
        "untouched": list(getattr(record, "untouched", ()) or ()),
        "accuraterip_lookup": _ar_lookup(getattr(record, "accuraterip_lookup", None)),
    }


def _ar_answer(row: object, name: str) -> dict[str, object] | None:
    """``ctdb.repair.tracks[].accuraterip_v*_database`` (v45, TASKS R138), or None."""
    answer = getattr(row, name, None)
    if answer is None:
        return None
    return {
        "answer": getattr(answer, "answer", None),
        "confidence": getattr(answer, "confidence", None),
        "reason": getattr(answer, "reason", "") or None,
    }


def _ar_lookup(summary: object | None) -> dict[str, object] | None:
    """``ctdb.repair.accuraterip_lookup`` (v45, TASKS R138), or None."""
    if summary is None:
        return None
    return {
        "state": getattr(summary, "state", None),
        "url": getattr(summary, "url", "") or None,
        "responses_read": getattr(summary, "responses", None),
        "complete": getattr(summary, "complete", None),
        "trailing_bytes": getattr(summary, "trailing_bytes", None),
        "reason": getattr(summary, "reason", "") or None,
    }


def _ctdb_differences(differences: object) -> list[dict[str, object]]:
    """Serialize a track's ``differences`` (v40): EAC's "differs in N samples @..."."""
    return [
        {
            "entry_id": getattr(d, "entry_id", None),
            "confidence": getattr(d, "confidence", None),
            "samples": getattr(d, "samples", None),
            "places": list(getattr(d, "places", ()) or ()),
            "places_elided": getattr(d, "elided", 0),
            "text": getattr(d, "text", None),
        }
        for d in (differences if isinstance(differences, (list, tuple)) else ())
    ]


def _ctdb_tracks(tracks: object) -> list[dict[str, object]] | None:
    """Serialize ``CtdbVerifyResult.tracks`` (``ctdb/matching.py``); never raises.

    Duck-typed like the rest of this module, so the builder stays free of the
    adapter types. ``offset`` is where the strongest agreeing entry agreed (0 is
    aligned); ``reason`` is set only for a track that is not determined.
    """
    rows: list[dict[str, object]] = []
    for track in tracks if isinstance(tracks, (list, tuple)) else ():
        rows.append(
            {
                "track": getattr(track, "track", None),
                "verdict": getattr(getattr(track, "verdict", None), "value", None),
                "confidence": getattr(track, "confidence", None),
                "disagreeing_confidence": getattr(
                    track, "disagreeing_confidence", None
                ),
                "strongest_disagreeing": getattr(track, "strongest_disagreeing", None),
                "outvoted": getattr(track, "outvoted", None),
                "our_crc": _hex_crc(getattr(track, "our_crc", None)),
                "offset": getattr(track, "offset", None),
                "reason": getattr(track, "reason", "") or None,
                "differences": _ctdb_differences(getattr(track, "differences", ())),
            }
        )
    return rows or None


def _cover_art(result: object | None) -> dict | None:
    """Serialize a CoverArtResult (the front-cover fetch/embed outcome).

    Duck-typed via ``getattr`` (like every other serializer here) so it tolerates
    a partial/None object and never raises — the biggest previously-unstructured
    field, and the one that answers "did I get a good cover image?". ``found`` is
    True/False once art was attempted, None when it wasn't; ``reason`` is a short
    machine code (``"ok"``/``"404"``/``"oversize"``/``"not-image"``/
    ``"network"``…). None on a rip that neither embedded nor saved art."""
    if result is None:
        return None
    saved_as = getattr(result, "saved_as", None)
    return {
        "mode": getattr(result, "mode", "") or None,
        "found": getattr(result, "found", None),
        "reason": getattr(result, "reason", "") or None,
        "embedded_count": getattr(result, "embedded_count", None),
        "saved_as": str(saved_as) if saved_as else None,
        "release_id": getattr(result, "release_id", "") or None,
        "bytes": getattr(result, "bytes", None),
        "format": getattr(result, "format", "") or None,
        "error": getattr(result, "error", "") or None,
        "additional_saved": list(getattr(result, "additional_saved", []) or []) or None,
        # v50, still unreleased (TASKS R210): the embedded copy's resize under the
        # size limit, "3000×3000 to 1000×1000"; null when embedded as found.
        "embed_resized": getattr(result, "embed_resized", "") or None,
        # v59 (TASKS R425): how often the front cover was asked for, null when it
        # was not; each request that brought none, in the dependency's own words;
        # and the back cover or booklet requests we got no answer to.
        "tries": getattr(result, "tries", 0) or None,
        "failed_tries": list(getattr(result, "failed_tries", []) or []) or None,
        "additional_failed": list(getattr(result, "additional_failed", []) or [])
        or None,
    }


def _tagging(result: object | None) -> dict | None:
    """Serialize the post-rip tagging outcome for the ``issues`` derivation.

    Unlike its siblings this does NOT become a report block: a tagging failure is
    recorded as an ``issues`` entry (``tagging_failed``), because that list is the
    report's declared home for "what went wrong" and it can grow a new code
    without changing any key set a consumer pins. This helper exists so the issue
    text is derived from ONE duck-typed read of the result (the house pattern),
    not from getattr calls scattered through :func:`_issues`.

    Duck-typed via ``getattr`` like every serializer here, so a partial object
    never raises. None when tagging didn't run (an identified disc is tagged by
    the ripper itself, so this is the common case). Never raises.
    """
    if result is None or not getattr(result, "ran", False):
        return None
    failures = [str(name) for name in (getattr(result, "failures", ()) or ())]
    error = getattr(result, "error", "") or None
    return {
        "ran": True,
        "ok": (not failures) and (error is None),
        "attempted": getattr(result, "attempted", 0),
        "tagged": getattr(result, "tagged", 0),
        "failures": failures,
        "error": error,
    }


def _log_parse(rip_log: object, override: dict | None) -> dict:
    """The ``log_parse`` block: did the human ``.log`` parse into real content?

    The GUI can pass an explicit ``{ok, note}`` (e.g. it caught a decode that
    needed ``errors="replace"``); otherwise we infer ``ok`` from whether the
    parse produced any tracks or a creator line. A False here explains a thin
    report without implying the *rip* failed. Every form carries the lines of the
    log no rule read (v57, `unrecognised_output.report_fields`). Pure; never
    raises."""
    unrecognised = unrecognised_output.report_fields(rip_log)
    if isinstance(override, dict):
        return {**unrecognised, **override}
    tracks = getattr(rip_log, "tracks", ()) or ()
    ok = bool(tracks) or bool(getattr(rip_log, "log_creator", ""))
    # A truncated log parses "fine" — that was the whole problem. cyanrip's
    # logfile is block-buffered, so killing it loses the tail of a 4 KiB block;
    # on the rig a track that had completed and matched AccurateRip at
    # confidence 200 was simply absent, and nothing said so. `ok` stays True
    # (the parse really did succeed on what was there); the note is what stops a
    # reader treating the shortfall as fact.
    if getattr(rip_log, "log_truncated", False):
        return {
            "ok": ok,
            "note": (
                "the ripper's log was cut off mid-write (it was killed before "
                "flushing), so tracks it does not mention may still have been "
                "ripped and verified — this report's track list is a floor, not "
                "a complete account"
            ),
            **unrecognised,
        }
    return {"ok": ok, "note": None, **unrecognised}


def _setting_was_on(settings: dict | None, key: str) -> bool | None:
    """``settings.every_setting[key]`` as a bool, or None when it is not recorded."""
    every = (settings or {}).get("every_setting")
    value = every.get(key) if isinstance(every, dict) else None
    return value if isinstance(value, bool) else None


def _issues(
    *,
    outcome: dict | None,
    verdict_level: str,
    ctdb: dict | None,
    flac_integrity: dict | None,
    derived: dict | None,
    transcode: dict | None,
    cover_art: dict | None,
    read_speed: dict | None,
    tagging: dict | None = None,
    heavy_reread_tracks: list[int] | None = None,
    # `first_pass_reread.sentences`: what a securing read replaced (TASKS R114).
    heavy_reread_first_pass: list[str] | None = None,
    # `rip_health.health_findings`: a skipped track AccurateRip did not confirm,
    # and error lines under a zero summary. Computed there, added here as-is.
    health_findings: list[tuple[str, str, str]] | None = None,
    log_truncated: bool = False,
    # ADDED after an audit found each of these could be true while `issues` stayed
    # empty — i.e. the one list a triager opens first said "nothing to flag" about a
    # rip that had demonstrably gone wrong. Each is a separate `if` below.
    log_parse: dict | None = None,
    completeness: dict | None = None,
    rip: dict | None = None,
    # The disc as WE resolved it, so the ripper's echoed release id can be compared
    # against the one we sent. Two blocks, one question, and the comparison is the
    # only thing that makes either number more than a record.
    disc: dict | None = None,
    # The serialised per-track blocks (`tracks`), for the findings that are a
    # per-track fact: the same list the report writes, never a second build.
    tracks: list[dict] | None = None,
    # The real type, not a widened one: this is the SAME block the report
    # serializes, and typing it `dict` here would let a future rename of an
    # artifact key pass the checker while silently matching nothing.
    artifacts: ArtifactsBlock | None = None,
    dependencies: dict | None = None,
    # Whether this rip's own settings asked for the EAC-layout log: True, False,
    # or None when the report cannot say. Only False makes its absence healthy.
    eac_log_requested: bool | None = None,
    # The already-serialized v18 block, so this list and the block it summarises
    # read the same verdict.
    ripper_log_verification: dict | None = None,
    # `verification.gates`, so this list can compare what the report CLAIMS was
    # checked against what it actually holds. Passed as the serialized dict for
    # the same reason as every other block here: read what the report shows.
    gates: dict | None = None,
    # v39: the post-rip steps still running when the unattended quit ended the
    # process. Non-empty only on that path.
    cut_short_steps: Sequence[str] = (),
    # How many tracks the log records, so "nothing matched AccurateRip" is never
    # said of a rip that read nothing: there, nothing was there to match.
    tracks_in_log: int | None = None,
) -> list[dict]:
    """Derive the consolidated ``issues`` list from the already-assembled blocks.

    One severity-tagged list a triager opens first, instead of cross-reading five
    sub-blocks. Reads the SERIALIZED dicts (not the raw results) so it can never
    disagree with what the report shows. Pure; never raises.

    Empty means "nothing to flag" — which is **not** the same as "verified". A
    rip nothing could be checked against (no AccurateRip match at all) now says
    so explicitly at ``info`` severity, because an empty list read as a clean
    bill of health for a rip that had never been corroborated.
    """
    issues: list[dict] = []

    def add(severity: str, code: str, message: str) -> None:
        issues.append({"severity": severity, "code": code, "message": message})

    replaced = (disc or {}).get("tag_control_characters_replaced")
    if isinstance(replaced, list) and replaced:
        fields = ", ".join(
            f"{entry.get('field')} ({entry.get('replaced')})"
            for entry in replaced
            if isinstance(entry, dict)
        )
        add(
            "info",
            "tag_control_characters_replaced",
            "control characters in MusicBrainz data were replaced with a space "
            f"before tagging: {fields}. These tags differ from MusicBrainz by that "
            "character only.",
        )

    defused = (disc or {}).get("eac_log_signature_lines_defused")
    if isinstance(defused, list) and defused:
        add(
            "info",
            "eac_log_signature_line_defused",
            f"{len(defused)} line(s) of the EAC-layout log came from metadata shaped "
            "like a log signature or like EAC's own first line, and were rewritten "
            "('====' to '----', or 'logfile' to 'log file') so the log cannot be read "
            "as EAC's. The tags and file names are unchanged.",
        )

    status = (outcome or {}).get("status")
    if status == "failed":
        add(
            "error",
            "rip_failed",
            (outcome or {}).get("failure_hint")
            or "the rip did not complete successfully",
        )
    elif status == "cancelled":
        who = sentence_from_outcome(outcome)
        add(
            "warning",
            "rip_cancelled",
            "the rip was cancelled before it finished" + (f": {who}" if who else ""),
        )

    # Ranked as an ERROR, above the cancel it usually accompanies, because it
    # invalidates the other entries rather than adding to them: a truncated log
    # makes "N tracks were never ripped" unfalsifiable, and the rig's own case
    # had a track that WAS ripped and verified reported as never ripped.
    if log_truncated:
        add(
            "error",
            "ripper_log_truncated",
            "the ripper's log was cut off mid-write, so this report's track "
            "list is a floor — tracks it omits may have been ripped and "
            "verified",
        )

    # THE READ OFFSET AGAINST THE ACCURATERIP LIST (v39): a `warning` when it
    # differs, an `info` when the drive is not listed, nothing when it could not
    # be checked. Worded by `read_offset_check`, which built the block.
    offset_issue = read_offset_issue((rip or {}).get("read_offset_check"))
    if offset_issue is not None:
        add(*offset_issue)

    # The RIPPER's own verdict on its own log (v18). Ranked ERROR alongside the
    # truncation check and for the same reason: it does not add to the other
    # entries, it undermines them. Every archival claim in this report is read out
    # of that log, so a log the ripper rejects makes the rest unfalsifiable.
    #
    # This is the entry the fork asked for in round 7 lap 10 J3 — *"it would have
    # caught this on the first rip"* — and it is the check our own `log_integrity`
    # could not be, because that one verifies a file we wrote against a checksum we
    # computed. Only `failed` fires: `not_determined` and a `null` block are
    # non-passes, not faults, and raising an issue for them would train a reader to
    # ignore the entry on every stock-cyanrip rip.
    # A DRIVE THAT STALLED. The fork's watchdog is the only thing that can tell us a
    # read took minutes rather than milliseconds, and a rip that needed that is one the
    # user should know about even when every checksum came out right — a stalling drive
    # is how a disc goes from readable to unreadable.
    #
    # Only a POSITIVE count fires. `0` is a clean measurement and `null` is no
    # measurement; raising an entry for either would put a line in every stock rip's
    # report and train a reader to skip the entry.
    stall_count = (rip or {}).get("read_stalls_count")
    if isinstance(stall_count, int) and stall_count > 0:
        add(
            "warning",
            "ripper_read_stalls",
            f"{stall_count} read(s) took long enough for the ripper's watchdog to "
            f"report a stall: {(rip or {}).get('read_stalls') or 'no detail'}. The "
            "audio may still be bit-perfect, but a drive or disc that stalls is worth "
            "knowing about before the next rip.",
        )

    # DID THE RIPPER USE THE RELEASE WE SENT IT? Tags, filenames and the .cue are all
    # written from the metadata WE resolved, but the ripper writes them from what it
    # parsed out of a single colon-delimited `-a` blob. A value that split wrong lands
    # in the wrong field silently, and the album title on the reference disc carries a
    # U+2236 lookalike precisely because a real colon breaks that syntax.
    #
    # Tri-state, and each state is a different claim:
    #   * ripper echoed nothing -> no claim (an unknown-disc rip sends no release id,
    #     and neither does a legacy-format log or a build older than this row). NOT a
    #     finding.
    #   * we sent nothing, ripper reports one -> it ran its OWN lookup, so `-N` did not
    #     take. That is Critical rule #5, checked at the artifact rather than trusted.
    #   * both present and different -> the tags on disk may describe another release.
    # THE DISC RIPPED AGAINST THE DISC THE TAGS WERE LOOKED UP FOR (v34). The
    # comparison was made once, into `disc.identity_check`; this reads it. A
    # mismatch is an error: one album's audio filed under another's tags.
    identity_check = (disc or {}).get("identity_check") or {}
    if identity_check.get("status") == IDENTITY_MISMATCH:
        add("error", "disc_identity_mismatch", str(identity_check.get("detail")))
    elif (
        identity_check.get("status") is not None
        and identity_check.get("expected")
        and not identity_check.get("ripped")
    ):
        # A scan ID with nothing comparable in the log: the check could not run.
        # Info, not a warning — the rip may be right — but said, because a
        # `not_determined` nobody sees reads as a pass.
        add("info", "disc_identity_not_determined", str(identity_check.get("detail")))

    # EACH TRACK'S ISRC: THE FILES' AGAINST THE DISC'S OWN (v35, TASKS R20).
    # Information, never a warning: the round-34 agreement with the fork is that
    # a disc whose code differs from MusicBrainz's is worth knowing, not a
    # failed rip. Both values are named in the sentence.
    for isrc_code, sentence in isrc_findings((disc or {}).get("isrc_provenance")):
        add("info", isrc_code, sentence)

    # WHERE PARANOIA REPORTED READ ERRORS AND SKIPS (v39, TASKS R44). A warning:
    # it is what EAC calls a suspicious position, and the sentence says that
    # AccurateRip and CTDB, not this list, say whether the audio is right. A
    # list that disagrees with its own counters is the record contradicting
    # itself, said as information. Wording lives in `error_positions`.
    for found_code, sentence in secure_rereads_footer.findings(
        (rip or {}).get("secure_rereads")
    ):
        add("info", found_code, sentence)
    for found_code, sentence in track_notes.filter_findings(tracks):
        add("warning", found_code, sentence)
    for found_code, sentence in error_position_findings(
        (disc or {}).get("error_positions")
    ):
        add(
            "warning" if found_code == ERROR_POSITIONS_REPORTED else "info",
            found_code,
            sentence,
        )
    # THE READS THE DRIVE FAILED (v49, `.37`'s `cyanrip-diagnostics/15`), beside
    # paranoia's positions above: information, since each is one failed read after
    # the cdda layer's retries and the verdict is AccurateRip's and CTDB's.
    for found_code, sentence in failed_read_findings(
        ((disc or {}).get("error_positions") or {}).get("tracks")
    ):
        add("info", found_code, sentence)
    # THE TRAY LOCK THE DRIVE DID NOT HOLD (v49, R223): every app rip asks `.37`
    # for `--lock-tray`; a drive that refuses is information about the drive,
    # never a failure of the rip, whose reads the lock does not change.
    for found_code, sentence in tray_lock_findings((rip or {}).get("tray_lock")):
        add("info", found_code, sentence)
    # AND A LOCK GONE BY THE END (v58, `.40`): information too, about the drive.
    for found_code, sentence in lock_at_exit_findings((rip or {}).get("lock_at_exit")):
        add("info", found_code, sentence)
    # A DRIVE THAT MAY STILL BE SLOW (v61, R475): cyanrip could not ask it back.
    for found_code, sentence in speed_at_exit_findings(
        (rip or {}).get("speed_at_exit")
    ):
        add("info", found_code, sentence)
    # THE DISC LEFT, OR THE DRIVE STOPPED ANSWERING (v60, R439): why the rip ended.
    for found_code, sentence in media_change.findings((rip or {}).get("media_change")):
        add("warning", found_code, sentence)

    # FRAMES OUTSIDE THE DISC THE DRIVE REFUSED (v37, TASKS R26). Under `-O`,
    # `.24` reads each frame past the disc's edge once and writes a refused one
    # as silence, saying so per track (`Beyond disc: N of M frames refused`).
    # Information, not a warning: the ripper did what it says, and the audio
    # inside the disc is untouched. But the track's edge now holds silence that
    # is not disc audio, in a rip that asked to read it, and a reader of the
    # report should not have to open the log to learn that. Only a POSITIVE N
    # fires: 0 refused is a clean measurement and null is no measurement.
    for row in tracks or ():
        refused = row.get("beyond_disc_frames_refused")
        if isinstance(refused, int) and not isinstance(refused, bool) and refused:
            add(
                "info",
                "beyond_disc_frames_refused",
                f"track {row.get('number')}: the drive refused {refused} of the "
                f"{row.get('beyond_disc_frames')} frames read from outside the "
                "disc, and the ripper wrote them as silence: the track's edge "
                "holds silence that is not disc audio",
            )

    # FRAMES READ ONCE MORE, ALONE (v62, the fork's `.43`, its US-97). Information:
    # the read errors behind it are counted, and warned of, on their own.
    for row in tracks or ():
        said = filled_in.finding(
            row.get("number"),
            row.get("filled_in"),
            confirmed_by=_sound_confirmed_by(row),
        )
        if said is not None:
            add("info", filled_in.FILLED_IN_CODE, said)

    # A TRACK THAT MAY BE OUT OF PLACE (v62, the fork's US-113, TASKS R528). A
    # warning, because the ripper's own log calls such a track clean, so nothing
    # else would say it. What settles it is `track_place.settled_by`'s.
    for row in tracks or ():
        said = moved_track.finding(
            row.get("number"),
            row.get("place_in_doubt"),
            settled=row.get("place_settled_by") is not None,
            samples_away=row.get("place_ctdb_samples_away"),
        )
        if said is not None:
            add("warning", moved_track.MOVED_CODE, said)

    # A RECORDABLE DISC (v39, the fork's `.26`, round 36 lap 1 S5). The drive's
    # current profile says CD-R or CD-RW: a burned disc, not a pressing, so it
    # may be a copy. Information, not a warning: nothing about the rip is wrong.
    # But a copy can differ from the pressings whose rips AccurateRip and CTDB
    # hold, so a reader weighing a "not in database" result should know this
    # disc is a burn, and should not have to open the log to find out. Only the two recordable
    # states fire; `unknown`, `unrecognised` and `not_present` say nothing.
    recordable = (rip or {}).get("recordable")
    if recordable in RECORDABLE_DISC_STATES:
        name = "CD-RW" if recordable == RECORDABLE_CDRW else "CD-R"
        add(
            "info",
            "recordable_disc",
            f"the drive reports a recordable disc ({name}, from its current "
            "profile): a burned disc, not a pressing, so it may be a copy, and "
            "a copy can differ from the pressings AccurateRip and CTDB hold",
        )

    # TWO PRE-GAP SEARCHES DISAGREED (v39, `.26`, round 36 lap 1 S6). The
    # sub-channel search was run twice and read two lengths; the first is the
    # one ripped, cued and listed in `Gaps:`. Information: the audio is the
    # same either way, but the pre-gap the cue states is one reading of a
    # measurement that varied, and the report says so per track.
    for row in tracks or ():
        pair = row.get("pregap_search_frames")
        if isinstance(pair, list) and len(pair) == 2 and pair[0] != pair[1]:
            add(
                "info",
                "pregap_searches_disagree",
                f"track {row.get('number')}: two sub-channel searches of the "
                f"pre-gap read {pair[0]} and {pair[1]} frames; the first is the "
                "one the rip and the cue sheet use",
            )

    theirs = (rip or {}).get("ripper_release_id")
    ours = (disc or {}).get("musicbrainz_release_id")
    # "Sent none" is a claim, made only by a caller that says what it sent. The
    # record written while a rip runs has no `disc` block, and accused cyanrip of
    # its own lookup in every rip that had a release (TASKS R437).
    sent_is_known = "musicbrainz_release_id" in (disc or {})
    if theirs and not ours and sent_is_known:
        add(
            "warning",
            "ripper_release_id_unexpected",
            f"the ripper reported release id {theirs} although this rip sent it none "
            "— it appears to have run its own MusicBrainz lookup, which -N is supposed "
            "to prevent.",
        )
    elif theirs and ours and theirs != ours:
        add(
            "error",
            "ripper_release_id_mismatch",
            f"the ripper used release id {theirs} but this rip resolved {ours} — the "
            "tags, filenames and cue sheet on disk may describe a different release "
            "than the one shown here. Check the -a argument in outcome.ripper_argv.",
        )

    verify_verdict = (ripper_log_verification or {}).get("verdict")
    if verify_verdict == "failed":
        add(
            "error",
            "ripper_log_verification_failed",
            (ripper_log_verification or {}).get("detail")
            or (
                "the ripper rejected its own log's checksum, so this report's "
                "archival claims cannot be traced to a faithful record of the rip"
            ),
        )

    if verdict_level == "warn":
        add(
            "warning",
            "not_bit_perfect",
            "not every track verified exactly against AccurateRip — "
            "see verdict and the per-track table",
        )
    elif verdict_level == "neutral":
        # "neutral" means NOTHING matched AccurateRip — a CD-R, an obscure
        # pressing, an unreachable database, or a wrong read offset. The rip may
        # be perfect, but it is not independently verified, and an empty issues
        # list beside a docstring reading "empty on a clean rip" told a triager
        # the opposite (audit finding, 2026-07-28). Informational, not a warning:
        # we are recording an absence of evidence, not evidence of a fault.
        if tracks_in_log == 0:
            # A rip that stopped before its first track (the ripper failing on its
            # arguments, or on opening the drive) has nothing to verify, and its
            # log, which parsed and was not cut off, says so. The line
            # below would blame the pressing, the database or the offset for a
            # read that never happened, in the record a user keeps. Found
            # answering the fork's round 27 lap 6 S16, 2026-09-26.
            add(
                "info",
                "unverified",
                "the ripper's log records no ripped track, so nothing was "
                "checked against AccurateRip",
            )
        else:
            add(
                "info",
                "unverified",
                "no track matched AccurateRip — this rip is not independently "
                "verified (an unsubmitted pressing, an unreachable database, or a "
                "wrong read offset all look like this)",
            )

    # CTDB is the whole-disc cross-check. Every other verification sub-block
    # contributes an issue; this one was passed in and then never read, so a
    # validated no-match — which CTDB's own wording calls "this rip differs from
    # the database" — reached the report and left `issues` empty.
    if ctdb:
        ctdb_verdict = ctdb.get("verdict")
        swept = ctdb.get("offset_range")
        if ctdb_verdict == "no_match" and ctdb.get("crc_validated") and swept:
            add(
                "warning",
                "ctdb_no_match",
                "the whole-disc CTDB checksum matched no database entry at any "
                f"alignment within ±{swept:,} samples, so the audio differs from "
                "every entry CTDB holds (`ctdb.tracks` says which tracks); "
                "AccurateRip remains the primary proof",
            )
        elif ctdb_verdict == "no_match" and ctdb.get("crc_validated"):
            add(
                "warning",
                "ctdb_no_match",
                "the whole-disc CTDB checksum matched no database entry at the "
                "standard alignment — AccurateRip is the per-track authority, "
                "and an offset-shifted pressing looks like this too",
            )
        elif ctdb_verdict == "lookup_error":
            # **This branch tested `"error"`, which no verdict has ever been.**
            # `Verdict.LOOKUP_ERROR.value` is `"lookup_error"` (ctdb/verify.py:58),
            # so from v0.5.12 until 2026-08-18 a failed CTDB check added nothing to
            # `issues[]` — while `gates.ctdb` said `"ran"` beside it. A gate
            # claiming a check ran, and an issue list silently agreeing there was
            # nothing wrong with it.
            #
            # Found by comparing the enum's values against the strings compared to
            # them, after the 404 investigation showed this branch was where a real
            # CTDB failure was supposed to surface. The lesson is the one this file
            # keeps relearning: a string compared against an enum is a join nothing
            # type-checks, so it must be derived or tested, never spelled twice.
            add(
                "info",
                "ctdb_unavailable",
                ctdb.get("message") or "the CTDB check could not be completed",
            )

    # NOT on a rip that never finished with no track measured unstable. The ladder
    # marks a failed pass `unresolved` on purpose (a hard failure is not a clean
    # read), but "instability remained after the automatic re-rip" is then a claim
    # about a re-rip that never ran over reads nobody measured: the 2026-09-24
    # section F rip was killed 95 s in and its report said exactly that. The
    # failure is already `rip_failed`; this line would only mislead.
    unfinished = (outcome or {}).get("status") in UNFINISHED_RIP_STATUSES
    if read_speed and read_speed.get("unresolved"):
        unstable = read_speed.get("unstable_tracks") or []
        tail = f" (track(s) {', '.join(str(t) for t in unstable)})" if unstable else ""
        if unstable or not unfinished:
            add(
                "warning",
                "read_unstable",
                f"read instability remained after the automatic re-rip{tail}",
            )

    # Read-effort early warning: tracks that needed unusually heavy re-reading
    # (or a -Z secure re-read that never converged) even if they ultimately
    # matched AccurateRip. The earliest in-rip hint that a track's audio may not
    # be reproducible — worth a look before trusting it as an archival master.
    # Distinct from `read_unstable` above (which is the ladder's post-auto-fix
    # verdict); this reads straight from the per-track log signals so it fires
    # even when the ladder never ran.
    if heavy_reread_tracks:
        listed = ", ".join(str(t) for t in heavy_reread_tracks)
        first_pass = "; ".join(heavy_reread_first_pass or ())
        add(
            "warning",
            "heavy_reread",
            f"track(s) {listed} needed unusually heavy re-reading — a sign the "
            "read may not be reproducible; consider re-ripping to confirm"
            + (f" ({first_pass})" if first_pass else ""),
        )

    # THE TWO WAYS "No errors occurred" COULD SIT OVER A RIP THAT WAS NOT CLEAN
    # (the owner's known-fixes list, 2026-10-21, item 3): a track paranoia skipped
    # on that AccurateRip did not confirm, and a ripper error line under its own
    # summary of zero. Both are `rip_health`'s, worded there.
    for finding_severity, finding_code, finding_message in health_findings or ():
        add(finding_severity, finding_code, finding_message)

    if flac_integrity and flac_integrity.get("ran") and not flac_integrity.get("ok"):
        add(
            "error",
            "flac_integrity_failed",
            "one or more FLAC masters failed the decode/MD5 integrity test",
        )

    if derived:
        if derived.get("mismatches"):
            add(
                "error",
                "derived_mismatch",
                "a lossless derived file is NOT bit-identical to the FLAC master",
            )
        elif derived.get("failures"):
            add(
                "warning",
                "derived_verify_failed",
                "a derived file could not be decoded/verified",
            )

    if transcode and (transcode.get("error") or transcode.get("failures")):
        add(
            "warning",
            "transcode_failed",
            "one or more derived files could not be produced "
            "(the FLAC master was kept)",
        )

    if cover_art and cover_art.get("mode") and cover_art.get("found") is False:
        add(
            "warning",
            "cover_art_missing",
            cover_art.get("reason")
            or "the front cover could not be fetched or embedded",
        )
    if cover_art and cover_art.get("additional_failed"):
        add(
            "info",
            "additional_cover_art_missing",
            "the back cover or booklet could not be fetched, so the release may "
            "have more pictures than were saved: "
            + "; ".join(cover_art["additional_failed"][:3]),
        )

    # Tagging. `apply_track_tags` logged each per-file failure and returned the
    # successes, and its caller discarded them — so an album that shipped with no
    # tags at all produced a report that mentioned tagging nowhere and a window
    # that said "Done." The audio is untouched either way, hence `warning` and the
    # explicit "the audio is unaffected": this is a metadata problem, not a rip
    # problem, and conflating the two is how a triager wastes an hour.
    if tagging and tagging.get("ran") and not tagging.get("ok"):
        whole_pass_error = tagging.get("error")
        if whole_pass_error:
            detail = f"the tagging pass failed outright ({whole_pass_error})"
        else:
            failed = tagging.get("failures") or []
            attempted = tagging.get("attempted") or 0
            detail = (
                f"tags could not be written to {len(failed)} of {attempted} "
                f"file(s): {', '.join(str(name) for name in failed[:10])}"
                + (", …" if len(failed) > 10 else "")
            )
        add(
            "warning",
            "tagging_failed",
            f"{detail} — the audio is unaffected; the files can be tagged with Picard",
        )

    # --- Gaps closed after the 2026-08-04 error-reporting audit ---------------
    #
    # Every block below could be a plain statement of failure in the report while
    # `issues` stayed EMPTY. An empty issues list is read as "nothing to flag", so
    # each of these was a silent failure with its evidence sitting two blocks away.

    # A VERIFICATION STEP THAT COULD NOT RUN was silent: `ran: false` skipped every
    # check above, while `verification.gates` still said "ran" (the gate was derived
    # from config, not from the result). "We did not check" is not "it passed".
    # Since v39 the gate itself reads "not run — <reason>" here too
    # (`verification_gates.gates_from_results`); this issue stays, because
    # `issues` is the list a triager opens first.
    for label, block in (
        ("FLAC integrity", flac_integrity),
        ("derived-format verification", derived),
    ):
        if block is not None and not block.get("ran") and block.get("error"):
            add(
                "warning",
                "verification_step_did_not_run",
                f"{label} was requested but could not run ({block['error']}) — "
                f"this rip carries no {label} result either way",
            )

    # THE SAME CLAIM, CHECKED THE ONLY WAY THAT CANNOT BE SATISFIED BY FINDING
    # NOTHING. The loop above needs `block is not None`, so it sweeps a population
    # that EXCLUDES the commonest way a check fails to produce a result: the work
    # being dropped when the user starts another rip, which leaves the block `None`
    # rather than `{"ran": false}`. A check written to catch "we did not check is
    # not it passed" could not see it, and on the 2026-09-15 acceptance run it did
    # not see it five times out of eight — including on the 14-track rip, whose
    # CTDB, FLAC-integrity and checksum results were all dropped 13 seconds in
    # while `gates` said `"ran"` beside three nulls.
    #
    # So this compares the two things the report actually holds — what the gate
    # CLAIMS and what the block CONTAINS — and needs no cooperation from whoever
    # dropped the work. `SUPERSEDED_GATE` is the caller telling us why; this is the
    # backstop for every reason nobody thought to pass down.
    for gate_key, label, block in (
        ("ctdb", "the CTDB check", ctdb),
        ("flac_integrity", "FLAC integrity", flac_integrity),
        ("derived", "derived-format verification", derived),
    ):
        state = (gates or {}).get(gate_key)
        if block is not None:
            continue
        if state == SUPERSEDED_GATE:
            add(
                "warning",
                ISSUE_VERIFICATION_SUPERSEDED,
                f"{label} was started for this rip and dropped unfinished because "
                f"a newer rip began — this record carries no {label} result, and "
                f"an absent result is not a passed one",
            )
        elif state == CUT_SHORT_GATE:
            # Filed once, below, with every step that was cut short — not once
            # per gate, which would split one event into several findings.
            continue
        elif state == "ran":
            add(
                "warning",
                ISSUE_VERIFICATION_RESULT_MISSING,
                f"{label} is recorded as having run but this report carries no "
                f"result for it — the two disagree, and the gate is the weaker "
                f"evidence because it is derived from the settings, not the work",
            )

    # POST-RIP VERIFICATION CUT SHORT BY THE UNATTENDED QUIT (v39). The process
    # ended with these steps still running, so the record is final and
    # incomplete: the report used to read "No errors occurred" with
    # `completeness.complete: true` and `cover_art: null` (TASKS P2 #5). Read from
    # BOTH the steps the window named and the gates it sealed, so either one alone
    # still files it — a caller that passed one and forgot the other is not a
    # record that reads complete.
    cut_gates = [key for key, state in (gates or {}).items() if state == CUT_SHORT_GATE]
    if cut_short_steps or cut_gates:
        add(
            "warning",
            ISSUE_VERIFICATION_CUT_SHORT,
            cut_short_issue_message(list(cut_short_steps), cut_gates),
        )

    # DERIVED INCOMPLETE with no per-file failure: fewer derived files than masters
    # slipped past the mismatch/failure checks entirely.
    if derived and derived.get("ran") and derived.get("complete") is False:
        checked = derived.get("checked")
        expected = derived.get("expected")
        if not (derived.get("mismatches") or derived.get("failures")):
            add(
                "warning",
                "derived_incomplete",
                f"only {checked} of {expected} derived file(s) were verified — the "
                f"rest were neither confirmed nor reported as failures",
            )

    # THE RIPPER'S LOG DID NOT PARSE. Every track fact in this report comes from
    # that log, so a parse failure undermines the whole document — and said nothing.
    if log_parse is not None and log_parse.get("ok") is False:
        note = log_parse.get("note") or "no reason recorded"
        add(
            "warning",
            "ripper_log_unparsed",
            f"the ripper's log could not be parsed ({note}) — track-level facts in "
            f"this report may be incomplete",
        )

    # FEWER (OR MORE) TRACKS THAN ASKED FOR. Only ever appeared as prose inside
    # `verdict.message`, which nothing aggregates.
    if completeness is not None and completeness.get("complete") is False:
        got = completeness.get("tracks_in_report")
        want = completeness.get("tracks_expected")
        add(
            "warning",
            "track_count_mismatch",
            f"this report describes {got} track(s) but the rip was asked for "
            f"{want} — it is not a complete account of the request",
        )

    if rip:
        # AN UNAPPROVED RIPPER BUILD. The entire v15 handshake block was read by
        # nothing: a rip produced by a binary no closed round verified looked
        # identical, in `issues`, to one produced by the approved build.
        approval = rip.get("ripper_handshake_approval")
        if approval and approval != "approved":
            detail = rip.get("ripper_handshake_approval_detail") or ""
            severity = "warning" if approval == "unapproved" else "info"
            add(
                severity,
                f"ripper_handshake_{approval}",
                f"the ripper that produced this rip is {approval}: {detail}".strip(),
            )

        # THE TWO WITNESSES, COMPARED. `ripper_handshake_approval` is OUR verdict on
        # the build tag; `ripper_handshake_note` is what the fork's build system
        # compiled into the binary about the round it came from. Neither is derived
        # from the other, which is the only reason the comparison means anything.
        #
        # Our own round-7 lap-10 file told the fork *"when the two disagree, the
        # disagreement is the finding"* — and nothing compared them. That is
        # capture-without-surfacing one layer up: we parsed the note at v17, stored
        # it, published the claim, and did nothing with it. Exactly the defect the
        # approval block itself had until the fork found it was read by nothing.
        #
        # ERROR when we approved a build that says it is not a release: one of the
        # two must be wrong, and both possibilities are serious (a wrong pin, or a
        # build tag naming a tree that is not what was built — rule 12).
        conflict = cross_check_note(
            str(approval or ""), rip.get("ripper_handshake_note")
        )
        if conflict:
            add(
                "error" if approval == "approved" else "info",
                "ripper_provenance_witnesses_disagree"
                if approval == "approved"
                else "ripper_provenance_self_reported_only",
                conflict,
            )

    # A NON-ZERO EXIT ON A "SUCCESS". These two facts disagree, and only one of
    # them was flagged. Tri-state: `None` (never reaped) is its own case. The code
    # is the ALBUM pass's, the pass `status` describes (v31); until then it was
    # the last pass's, so a securing pass that exited 1 raised this over a rip
    # whose album pass exited 0.
    if outcome and outcome.get("status") == "success":
        code = outcome.get("ripper_exit_code")
        if code is None:
            add(
                "warning",
                "ripper_exit_unknown",
                "the rip is recorded as successful but the album pass's exit status "
                "was never collected — the child was not reaped, so 'success' here "
                "rests on the log alone",
            )
        elif code != 0:
            add(
                "warning",
                "ripper_nonzero_exit_on_success",
                f"the rip is recorded as successful but the album pass's ripper "
                f"exited {code} — those two facts disagree and the exit code is the "
                f"harder evidence",
            )

    # CYANRIP'S OWN RECORD DISAGREES WITH OURS (v32, W6). Each disagreement is
    # already a sentence naming both answers; it is raised so that a reader of
    # `issues` alone sees it, because silently preferring either side is the bug.
    record = outcome.get("ripper_record") if outcome else None
    for sentence in (record or {}).get("disagreements") or ():
        add("warning", "ripper_record_disagrees", str(sentence))

    # THE SECURING PASS'S RECORD IS MISSING (v34, R9). Info, not a warning: the
    # audio is unaffected, and what is lost is evidence about how that pass ended.
    lost = missing_issue(outcome.get("securing_pass_record") if outcome else None)
    if lost:
        add("info", "securing_pass_record_missing", lost)

    # A TRACK'S END IS CYANRIP'S ASSUMPTION (v49, TASKS R192). Info: the cut is
    # cyanrip's normal CD-Extra handling and AccurateRip still checks the track,
    # but its end sector was not measured, which a reader of `issues` should see.
    for row in tracks or ():
        gap = row.get("session_gap") if isinstance(row, dict) else None
        if isinstance(gap, dict) and gap.get("sentence"):
            add(
                "info",
                "track_end_assumed",
                f"track {row.get('number')}: {gap['sentence']}",
            )

    # CYANRIP'S RECORD SAYS AN ENCODER FAILED (v49, TASKS R160). A warning when
    # the record and the log's `Encoder errors:` line disagree (both said, neither
    # preferred), and when the record names failed encoders the log cannot: a log
    # cut off before its footer says nothing, and the record is then the only
    # witness that a file may be incomplete.
    encoded = (rip or {}).get("encode_failures") or {}
    if encoded.get("agrees_with_log") is False:
        add("warning", "encode_failures_disagree", str(encoded.get("sentence")))
    elif (
        encoded.get("log_encoder_failed_tracks") is None
        and isinstance(encoded.get("tracks_failed"), int)
        and encoded["tracks_failed"] > 0
    ):
        add(
            "warning",
            "encode_failures_in_record",
            f"{encoded.get('sentence')} The log states no `Encoder errors:` count, "
            "so only cyanrip's record says so; rip those tracks again.",
        )

    # AN ARTIFACT WE COULD NOT EMBED. The report's own attachments failing is
    # exactly the case where a reader most needs to be told.
    #
    # **Except where absence is the healthy answer.** `OPTIONAL_ARTIFACTS` names
    # the companions that are written only under a condition, so "not there" is
    # what a good rip looks like: the auto-fix addendum exists only when a track
    # was actually swapped (`rip_addendum.write_addendum` returns early on an
    # empty swap list). Warning about it unconditionally put a `warning` on every
    # clean rip — 7 of the 8 in the 2026-09-15 bundle, and both reports in the
    # round-08 artifacts — and the cost is not the noise: it is that a reader
    # learns to skim `artifact_unavailable`, and the round-08 `eac_log` entry
    # sitting beside it was real.
    #
    # Narrow on purpose, in two ways. Only the artifacts NAMED here are exempt,
    # and only when the file is simply absent: a permission error or a refused
    # suffix still warns, because those mean something went wrong reading a file
    # that may well be there. `missing` is a field the embedder sets rather than
    # errno text this end matches, so the two cannot drift.
    for name, entry in (artifacts or {}).items():
        if not isinstance(entry, dict) or not entry.get("error"):
            continue
        if name in OPTIONAL_ARTIFACTS and entry.get("missing"):
            continue
        # The EAC-layout log is written only when its setting is on, so a rip
        # that turned it off has no such file and that is the healthy answer
        # (the maintainer's quick run of 2026-09-26 turned it off and got a
        # warning anyway). Still a warning whenever the setting was on or cannot
        # be read: the round-08 `eac_log` entry was a real failure.
        if name == "eac_log" and entry.get("missing") and eac_log_requested is False:
            continue
        add(
            "warning",
            "artifact_unavailable",
            f"the {name} artifact could not be embedded in this report "
            f"({entry['error']}) — it may still exist on disk",
        )

    # A DEPENDENCY BELOW ITS MINIMUM. `min_version_met: false` was the only
    # per-tool failure signal in the whole report and nothing surfaced it.
    for tool, info in (dependencies or {}).items():
        if not isinstance(info, dict):
            continue
        if info.get("present") and info.get("min_version_met") is False:
            add(
                "warning",
                "dependency_below_minimum",
                f"{tool} {info.get('version') or '(unknown version)'} is older than "
                f"this Platterpus requires — its results in this rip are suspect",
            )

    return issues


def report_to_json(report: dict) -> str:
    """Serialize a report dict to pretty UTF-8 JSON (trailing newline).

    ``default=str`` is a belt for the never-raises contract: any stray
    non-JSON-native value (a Path/enum a future field might carry) degrades to
    its string form instead of raising ``TypeError`` mid-rip.
    """
    return (
        json.dumps(report, indent=2, ensure_ascii=False, sort_keys=False, default=str)
        + "\n"
    )


def report_path_for(log_file: Path) -> Path:
    """The JSON report path that sits beside a rip log (`X.log` → `X.platterpus.json`)."""
    return log_file.parent / sibling_names.report_name(log_file.name)


# NOTE: there is deliberately NO separate ``.platterpus.log`` sidecar. The
# session log for a rip is EMBEDDED in the JSON report under ``debug.lines``
# (see build_debug_log), making the ``.platterpus.json`` the single, complete,
# self-contained per-album debug artifact (maintainer's call, 2026-07-01). Humans
# read cyanrip's own ``.log``/``.cue``; the app's own log
# (`paths.LOG_PATH`) remains the cross-session catch-all for program-level failures.


def write_report(
    rip_log: object,
    log_file: Path,
    *,
    ctdb_result: object | None = None,
    flac_verify_result: object | None = None,
    transcode_result: object | None = None,
    derived_verify_result: object | None = None,
    cover_art_result: object | None = None,
    tagging_result: object | None = None,
    read_speed: ReportReadSpeedBlock | None = None,
    secure_rerip: SecureReripBlock | None = None,
    eta_trace: list | None = None,
    checksums: dict | None = None,
    audio_md5: dict | None = None,
    generated_at: str = "",
    timing: TimingBlock | None = None,
    debug_log: DebugBlock | None = None,
    outcome: dict | None = None,
    settings: dict | None = None,
    disc: dict | None = None,
    environment: EnvironmentBlock | None = None,
    gates: dict | None = None,
    log_parse: dict | None = None,
    disc_track_total: int | None = None,
    artifacts: ArtifactsBlock | None = None,
    #: v18: the RIPPER's verdict on its own log, from `adapters.ripper_log_verify`
    #: — an independent witness, unlike our own SHA-256 footer check. Typed
    #: `object` because this pure builder must not import an adapter.
    ripper_log_verification: object | None = None,
    offset_lookup: OffsetLookup | None = None,  # v39; see `build_report`
    verification_cut_short: Sequence[str] | None = None,
    ripper_diagnostics: Sequence[EmbeddedRecord] | None = None,  # v49; `build_report`
    derived_extras_result: object | None = None,  # v49; see `build_report`
    kernel_link: object | None = None,  # v52; see `build_report`
) -> Path | None:
    """Build and write the JSON report beside ``log_file``. Best-effort.

    Returns the path written, or None on any failure (the report is a nice-to-
    have; it must never break the post-rip flow).

    **DO NOT CALL THIS ON THE GUI THREAD.** This docstring used to say the
    opposite — *"writing a small JSON file is cheap, so this is safe to call on
    the GUI thread"* — and that sentence is why nobody measured it for six
    releases. It is not a small file: the ``debug`` block alone is budgeted
    :data:`_MAX_EMBEDDED_LOG_BYTES` (8 MiB), and real reports measure **5.2 MB /
    46,594 lines**. Serialising one is ~46 ms, the atomic write with its two
    ``fsync``s is another 15-40 ms on local SSD and **206 ms** into a directory
    holding fresh FLAC writeback — six to eight times per rip. Route it through
    :mod:`platterpus.report_writer`, which the window does.

    (Computing ``checksums`` is likewise off-thread, done by the caller and
    passed in here.)
    """
    target = report_path_for(log_file)
    try:
        report = build_report(
            rip_log,
            ctdb_result=ctdb_result,
            flac_verify_result=flac_verify_result,
            transcode_result=transcode_result,
            derived_verify_result=derived_verify_result,
            derived_extras_result=derived_extras_result,
            cover_art_result=cover_art_result,
            tagging_result=tagging_result,
            read_speed=read_speed,
            secure_rerip=secure_rerip,
            eta_trace=eta_trace,
            checksums=checksums,
            # FORWARDED, which it was not (fixed 2026-08-19). `write_report`
            # accepted `audio_md5` and dropped it on the floor here, so every
            # report ever written carried `audio_md5: null` while the caller had
            # the value and the GUI logged reading it. A parameter that is
            # accepted and ignored is the worst shape available: the call site
            # looks correct, the type checker is satisfied, and the only symptom
            # is a null in an archival record that reads as "not computed".
            # Caught on the 2026-08-19 rig, where the app log said "1 FLAC audio
            # MD5(s) read" two seconds before the report that says it has none.
            # FORWARDED, which it was not (fixed 2026-08-19). `write_report`
            # accepted `audio_md5` and dropped it on the floor here, so every
            # report ever written carried `audio_md5: null` while the caller had
            # the value and the GUI logged reading it. A parameter that is
            # accepted and ignored is the worst shape available: the call site
            # looks correct, the type checker is satisfied, and the only symptom
            # is a null in an archival record that reads as "not computed".
            # Caught on the 2026-08-19 rig, where the app log said "1 FLAC audio
            # MD5(s) read" two seconds before the report that says it has none.
            audio_md5=audio_md5,
            generated_at=generated_at,
            timing=timing,
            debug_log=debug_log,
            outcome=outcome,
            settings=settings,
            disc=disc,
            environment=environment,
            gates=gates,
            log_parse=log_parse,
            disc_track_total=disc_track_total,
            artifacts=artifacts,
            ripper_log_verification=ripper_log_verification,
            offset_lookup=offset_lookup,
            verification_cut_short=verification_cut_short,
            ripper_diagnostics=ripper_diagnostics,
            kernel_link=kernel_link,
        )
        # Run the audit over the report we just built and embed the result, so
        # EVERY rip carries its own verdict and nobody has to remember to run
        # anything. `--audit-rips` runs the same registry over a whole library
        # later; both go through `rip_audit.CHECKS`, so the per-rip block and
        # the bulk report cannot word the same finding two different ways.
        #
        # Done HERE rather than in `build_report` because one of the checks
        # stats the audio files, and `build_report` is pure by contract. This
        # function already writes to disk, so the folder is legitimately in
        # scope — and it is `target.parent`, the album folder.
        #
        # Best-effort like the rest of the report: a broken self-check must
        # never cost the user their report.
        try:
            from platterpus import rip_audit

            report["self_check"] = rip_audit.self_check_block(report, target.parent)
            # RE-ORDER AFTER THE LATE ASSIGNMENT. `self_check` is set here, after
            # `_build` returned, so plain insertion appends it — which is precisely
            # how the block that says whether the report is TRUSTWORTHY ended up at
            # byte 1,515,002 of a 1,516,421-byte file, behind 1.23 MB of `debug`.
            # Re-running the ordering puts it back at the front where a partial read
            # finds it.
            report = _ordered_for_reading(report)
        except Exception:  # noqa: BLE001 — diagnostics must not break the artifact
            log.exception("self-check failed; report written without it")
        # Catch serialization errors (TypeError/ValueError from json.dumps on an
        # exotic future value) as well as write errors (OSError) — the report is
        # best-effort and must never break the post-rip flow. report_to_json
        # also uses default=str as a second line of defence. The write is atomic
        # (temp + os.replace) so a crash mid-write can't leave a torn JSON — it's
        # re-written repeatedly as post-rip checks finish, so that window matters.
        _atomic_write_text(target, report_to_json(report))
        return target
    except (OSError, TypeError, ValueError):
        # A vanished album folder is benign and expected — the rip was
        # cancelled/cleaned and its directory removed before this best-effort
        # (and debounced/incremental) write ran. Real-hardware log: a cancelled
        # rip's folder was gone 8 minutes later, and this logged a full
        # FileNotFoundError traceback at WARNING, which reads like a crash. Note
        # that case concisely without a traceback; keep the full diagnostics for
        # any genuine write failure (a real permissions/disk error).
        if not target.parent.exists():
            log.info(
                "skipped rip report; album folder no longer exists: %s",
                target.parent,
            )
        else:
            log.warning("could not write rip report to %s", target, exc_info=True)
        return None
