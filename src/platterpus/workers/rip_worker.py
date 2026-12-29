"""RipWorker — drives a RipBackend rip off the GUI thread.

The main thread constructs a RipWorker, moves it to a QThread, and
connects QThread.started to RipWorker.start_rip. The worker streams the
backend's stdout (cyanrip — the sole backend, KDD-18) via Qt signals so
the GUI can update without blocking.

Signals:
  log_line(str)               — one line of rip output
  progress(int, float)        — (track_number, percent_complete) when
                                parseable from the output stream
  finished(bool, str)         — (success, log_file_path); log path is
                                "" when no .log file was located
  error(str)                  — short human-readable error message

Cancel:
  Call cancel() from the GUI thread. It sets a flag and forwards to
  RipHandle.cancel(), which SIGTERMs (then SIGKILLs) the subprocess.
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
import statistics
import subprocess
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, Signal, Slot

from platterpus import (
    cancel_rescue,
    diagnostics,
    diagnostics_record,
    disk_space,
    drive_control,
    extra_formats,
    inbound_text,
    kept_read,
    output_writable,
    reader_release,
    record_fate,
    rip_estimate,
    rip_failure_evidence,
    ripper_exit,
    ripper_exit_class,
    ripper_line_wordings,
    stop_track,
)
from platterpus.accuraterip_line import accuraterip_text
from platterpus.accuraterip_standing import unvouched_sentence
from platterpus.adapters.drive_flags_args import overwrite_on_album_pass
from platterpus.adapters.reread_until_accuraterip_args import confidence_for_pass
from platterpus.adapters.rip_backend import (
    RipBackend,
    RipError,
    RipHandle,
    RipMetadata,
)
from platterpus.adapters.ripper_log_verify import FAILED as RIPPER_LOG_FAILED
from platterpus.adapters.ripper_log_verify import LogVerification
from platterpus.chase_record import CHASE_AFTER_ALBUM_PASS, CHASE_AFTER_SECURING_PASS
from platterpus.chase_record_keep import keep_chase_record
from platterpus.config import DEFAULT_RERIP_OFFSET_VARIANT
from platterpus.ctdb.repair_first import RepairForecast
from platterpus.folder_watch import FolderFate, FolderWatch, left_sentence
from platterpus.isrc_provenance import IsrcReading, read_isrcs
from platterpus.ladder_trigger import judge_step_down
from platterpus.parsers import cyanrip_log
from platterpus.parsers.rip_log import RereadAgreement
from platterpus.read_rate import ReadRate
from platterpus.read_speed_ladder import (
    MAX_ATTEMPTS,
    SpeedAttempt,
    next_step,
    read_errors_present,
    recovery_secure_rerip_ceiling,
    slowest_taken,
    unstable_tracks,
)
from platterpus.read_speed_lock import OPEN as SPEED_LOCK_OPEN
from platterpus.read_speed_lock import (
    SpeedLock,
    clean_track_speeds,
    judge_speed_lock,
    lock_at_start,
)
from platterpus.rebuilt_track import rebuilt_of, rebuilt_words
from platterpus.record_embed import (
    DESCRIBES_ALBUM,
    DESCRIBES_SECURING,
    EmbeddedRecord,
    read_embedded,
)
from platterpus.redraw_run import LoggedRun, RedrawRun
from platterpus.report_types import EtaSampleBlock, RetriedTrackBlock, SecureReripBlock
from platterpus.rip_addendum import (
    SupersededTrack,
    merged_rows,
    read_log_with_addendum,
    securing_pass_log_path_for,
    write_addendum,
)
from platterpus.rip_plan import describe_rip_plan
from platterpus.ripper_ending import RipperEnding, read_ending
from platterpus.ripper_log_settle import (
    NOT_SETTLED,
    LogSettle,
    await_ripper_log_settled,
    event_abandoner,
)
from platterpus.safe_int import int_or_none
from platterpus.securing_pass import (
    SKIPPED_ACCURATERIP_LOOKUP_FAILED,
    SKIPPED_ACCURATERIP_NOT_DETERMINED,
    SKIPPED_DISC_NOT_IN_ACCURATERIP,
    TRIGGER_ACCURATERIP,
    TRIGGER_SECOND_READ,
    SecuringPlan,
    first_pass_records,
    plan_securing_pass,
    why_no_securing_pass,
)
from platterpus.securing_time_limit import (
    album_pass_time_limit,
    securing_pass_time_limit,
)
from platterpus.sibling_names import refix_temp_name
from platterpus.time_left import TimeLeft
from platterpus.unfinished_refix import (
    NOT_REPLACED_COPY_FAILED,
    salvage_decision,
    stopped_pass_sentence,
)
from platterpus.verdict import (
    REREAD_KEPT_FOR_ACCURATERIP,
    REREAD_KEPT_FOR_CONVERGENCE,
    reread_supersedes,
    track_accuraterip_contradiction,
)
from platterpus.workers.chase_passes import (
    RepairCheck,
    album_pass_entries,
    chase_tracks,
    keep_chase_logs,
)
from platterpus.workers.rebuild_tools import TrackRebuilder
from platterpus.workers.repair_first_check import RepairFirstCheck
from platterpus.workers.track_rebuild import rebuilds_for
from platterpus.workers.verified_read_run import SingleRead

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class RipParameters:
    """Everything the worker needs to start a rip.

    Keep this typed and frozen so the caller's intent is locked in
    before crossing thread boundaries — a `dict[str, Any]` would let
    typos slip through silently.
    """

    drive: str
    release_id: str
    output_dir: Path
    track_template: str
    unknown: bool = False
    # EAC bit-perfect parity gap (KDD-13). cover_art "" = don't fetch art;
    # otherwise the front cover is embedded after the rip.
    cover_art: str = ""
    max_retries: int = 5
    # cyanrip's `-Z N` (re-read until N+1 reads are identical) for marginal
    # discs. 0 = off.
    secure_rerip_matches: int = 0
    # cyanrip's `-O`: read into the disc's lead-in/lead-out instead of
    # zero-padding the offset-shifted edge samples. Opt-in and
    # drive-dependent (upstream: "may freeze if unsupported by drive").
    force_overread: bool = False
    # cyanrip's `--prefer-disc-isrc`, sent only to a build that lists it
    # (`fork_source.accepts_prefer_disc_isrc`). Both passes send it, so a securing
    # pass cannot tag a track differently from the album pass.
    prefer_disc_isrc: bool = True
    # Dynamic secure-rerip (0.4.9): when True (and secure_rerip_matches > 0),
    # DON'T apply `-Z` to every track. Rip once fast (no `-Z`), then secure-re-rip
    # only the tracks that didn't match AccurateRip (a DB match on the first read
    # is already proof of bit-perfection). False = today's behaviour (`-Z` on
    # every track). Default False here so a bare worker keeps the simple path.
    secure_rerip_dynamic: bool = False
    # Adaptive read-speed ladder (0.4.6). `read_speed_mode` is "auto_ladder"
    # (start fast, re-rip slower on read errors) or "fixed"; `read_speed` is the
    # fixed/starting `-S` value (0 = drive max). Defaults are conservative here
    # ("fixed" / 0 == today's behaviour) so a worker constructed without them —
    # e.g. in a unit test — never enters the escalation loop; the GUI passes the
    # user's config values (auto_ladder by default) explicitly.
    read_speed_mode: str = "fixed"
    read_speed: int = 0
    # Whether this drive reads slower when asked, as drive setup found it (TASKS R457):
    # False, the ladder asks for no speed; None, it finds out from its passes.
    drive_obeys_speed: bool | None = None
    # When set, applied as the read offset for the rip (cyanrip's `-s`).
    read_offset_override: int | None = None
    # How many tracks the DISC's TOC reports. Handed to the backend so it can
    # refuse to pass cyanrip a `-t` for a track that does not exist: cyanrip
    # rejects the entire rip on an out-of-range track number, which cost a real
    # rip on the rig (2026-08-02). None means "unknown", and the guard then
    # stays out of the way rather than guessing a ceiling.
    disc_track_total: int | None = None
    # Each track's length in seconds by track number minus one, from the scanned
    # TOC (`securing_time_limit.toc_track_seconds`): the album pass's `-Z` time
    # limit (2026-12-16, TASKS R49). Empty means unknown, and then the count alone
    # bounds the album pass, as before.
    disc_track_seconds: tuple[float, ...] = ()
    # The GUI's already-fetched album/track tags (track table content),
    # fed to cyanrip via -a/-t so the rip needs no in-container network.
    metadata: RipMetadata | None = None
    # User-chosen subset of 1-based track numbers to rip (the track table's
    # "Rip?" checkboxes). Empty = rip the whole disc (the common case); a
    # non-empty tuple becomes cyanrip's `-l` so only those tracks are read.
    only_tracks: tuple[int, ...] = ()
    # In dynamic secure-rerip mode, also re-read tracks that only got an
    # offset-variant ("partially accurate") AccurateRip match, until `-Z` reads
    # agree. On by default: `Config`'s own named default, so a worker built from
    # defaults rips the way a user's does. False accepts the match on the fast read.
    rerip_offset_variant: bool = DEFAULT_RERIP_OFFSET_VARIANT
    # In dynamic mode, re-read every track of a disc AccurateRip cannot vouch for
    # (not in the database, or the lookup failed). On by default, as `Config`.
    second_read_without_accuraterip: bool = True
    # The drive's measured reading speed (or the rig's for its model), for the
    # up-front time estimate (`rip_estimate`). None: no estimate up front.
    read_rate: ReadRate | None = None
    # The MusicBrainz disc ID of the disc that was scanned before this rip, the
    # one its MusicBrainz lookup was made with. Snapshotted at Start, so the rip's
    # own log can be compared with it afterwards (`disc_identity`): a disc swapped
    # after the scan would otherwise be filed under the scanned disc's tags.
    # "" = no scan ID to compare against, which reads as "not determined".
    lookup_disc_id: str = ""
    # Settings' output format, for the free-space floor before the rip (C10).
    output_format: str = "flac"
    # Settings' Also make (TASKS R216), the formats made beside it: their copies
    # take space too, so the floor counts them.
    extra_output_formats: str = ""
    # The person's consent to replace the rip already in this album's folder: True
    # only when they (or a script's `answer-dialog`) pressed Replace in the
    # overwrite guard (`_confirm_known_overwrite`). Sent as cyanrip `.37`'s
    # `--overwrite-existing` on the album pass; without it `.37` refuses to
    # overwrite, which is the backstop (`adapters/drive_flags_args.py`).
    overwrite_existing: bool = False


# Human-readable phase descriptions for the status line. Without these
# the GUI sat on "Starting rip…" for the whole pre-track disc scan
# (which can run a minute or more) and looked frozen — T32 feedback.
# The current backend is cyanrip (KDD-18) — its progress lines are matched by
# the _CYANRIP_* patterns further down. The patterns just below match the
# previous backend's progress-line format and are kept only as an inert seam
# (harmless if that output is ever re-fed); its progress lines looked like:
#   "Reading TOC  50 %"
#   "Reading table  50 %"
#   "Reading track 3 of 16 (1 of 9) ...  42 %"
#   "Verifying track 3 of 16 (3 of 9) ... 42 %"
#   "Encoding track to FLAC (5 of 9) ...   0 %"
#   "Getting length of audio track (1 of 16) ... 100 %"
_DISC_SCAN_PATTERN = re.compile(r"Reading (?P<what>TOC|table)\s+(?P<pct>\d{1,3})\s*%")
_TRACK_PHASE_PATTERN = re.compile(
    r"(?P<verb>Reading|Verifying) track (?P<track>\d{1,4}) of (?P<total>\d{1,4})"
    r".*?(?P<pct>\d{1,3})\s*%"
)
_LENGTH_PHASE_PATTERN = re.compile(
    r"Getting length of audio track \((?P<track>\d{1,4}) of (?P<total>\d{1,4})\)"
)
# Per-track sub-phases that carry no track number on their own line.
_NAMED_PHASES: dict[str, str] = {
    "Encoding track to FLAC": "Encoding to FLAC…",
    "Calculating peak level": "Calculating peak level…",
    "Writing tags to FLAC": "Writing tags…",
    "Embed picture to FLAC": "Finalizing track…",
}

# --- cyanrip progress lines (KDD-18) ---------------------------------------
# cyanrip redraws ONE progress line with `\r` (cyanrip_main.c):
#   "Ripping track 5, progress - 42.37%, ETA - 3m, errors - 0"
#   "Ripping and encoding track 5, progress - 42.37%"
#   "Ripping and encoding track 3, progress - 42.00%, rest of rip read once - 3m, errors - 2"
# The last is `.36`'s, saying what its ETA covers (the fork's round 42 lap 1 S25,
# accepted in our lap 2 S14; TASKS R193): the same value, under a new name, read
# into the same `eta` group, and `eta_clause` says which name it came under.
# Popen(text=True) reads in universal-newlines mode, which translates every
# bare `\r` to `\n` — so each redraw reaches log_lines() as its own line and
# these regexes see them one at a time, no extra plumbing.
_CYANRIP_TRACK_PROGRESS = re.compile(
    r"Ripping(?P<encoding> and encoding)? track (?P<track>\d{1,4}), progress - "
    r"(?P<pct>\d{1,3}(?:\.\d{1,4})?)%"
    r"(?:, (?P<eta_clause>ETA|rest of rip read once) - (?P<eta>[^,]+))?"
)
# Per-track completion ("Track 5 ripped and encoded successfully!" / "with
# errors.") — pegs that track's slice of the overall bar.
# A finished track is recognised by the PARSER's pattern, `cyanrip_log.finished_track`:
# this module's own copy knew only the `<= .13` wording and silently stopped matching
# on `.14`, the build we pin.
# The start report carries the track total ("Disc tracks:    16") — cyanrip's
# progress lines don't repeat it, so we capture it here for the overall bar.
_CYANRIP_DISC_TRACKS = re.compile(r"^Disc tracks:\s+(?P<total>\d{1,4})\s*$")

# Every shape of IN-PLACE PROGRESS REDRAW: a line the ripper overwrites with `\r`
# many times a second, each one superseding the last. cyanrip's is the first; the
# other three are the previous backend's, each a task line its runner redrew with
# a trailing percentage (see the examples above), inert under cyanrip (KDD-18).
# A track's OUTCOME line is not here: it is printed once and never redrawn.
_REDRAW_PATTERNS: tuple[re.Pattern[str], ...] = (
    _CYANRIP_TRACK_PROGRESS,
    _DISC_SCAN_PATTERN,
    _TRACK_PHASE_PATTERN,
    _LENGTH_PHASE_PATTERN,
)


def _is_progress_redraw(line: str) -> bool:
    """Whether ``line`` is a progress redraw. THE one answer; never raises.

    It decides which lines the capture thins and which the log pane throttles. It
    is not ``_progress_for(line) is not None``, which answered it until 2026-10-05:
    that asks whether a line moves the bar, and a track's outcome line does (it pegs
    the track's slice), so every ``Track N read successfully!`` was treated as a
    redraw and left out of the capture (the fork's round 30 lap 9 S29). From
    cyanrip ``.20`` that line is the one that says a track read with errors.

    A line the outcome predicate (``cyanrip_log.finished_track``) accepts is never a
    redraw, whatever else it contains: calling a redraw a line costs one line in a
    bounded capture, and calling a line a redraw can cost a verdict.
    """
    if cyanrip_log.finished_track(line) is not None:
        return False
    return any(pattern.search(line) for pattern in _REDRAW_PATTERNS)


# A ripper can abort when it can't fetch online metadata (e.g. the container
# has no network) and wasn't told the disc is "unknown". We detect that so the
# GUI can auto-retry as an unknown-album rip — which needs no network — and tag
# locally afterward from the metadata it already has. These are the previous
# backend's abort strings; cyanrip is always run with `-N` and fed the GUI's
# tags (Critical Rule #5), so it never does an online lookup and never hits
# this — the heal path is currently inert, kept as the seam for any future
# networked backend.
_NO_METADATA_MARKERS: tuple[str, ...] = (
    "--unknown argument not passed",
    "unable to retrieve disc metadata",
)

# The diagnosable-line matcher (`RIPPER_ERROR_RE`, the published inventory plus
# the forward-tolerance prefixes) lives in `platterpus.ripper_error_lines`, so
# the log parser can ask the same question of a finished log that this worker
# asks of each streamed line: one matcher, two callers (2026-10-21).

# A ripper can exhaust its retries on a track it can't read consistently (a
# scratched/dirty disc). We turn that into an actionable message instead of a
# bare "Rip failed". This matches the previous backend's "giving up on track N"
# wording; cyanrip instead rips the track "with errors" and keeps going, so it
# doesn't trip this — the hint stays as an inert seam and is harmless.
_TRACK_GIVEUP_RE = re.compile(r"giving up on track (?P<track>\d+)")

# Minimum wall-clock gap between forwarding consecutive *progress redraw* lines
# to the GUI. cyanrip redraws its progress many times a second (each `\r` becomes
# its own line — see above), and forwarding every one floods the GUI's event loop
# with queued signals: the window can't service paint events and goes black when
# another window is dragged over it (real-user report, 2026-06-27). Coalescing to
# ~10 updates/second keeps the bar and ETA feeling live while leaving the event
# loop plenty of room to repaint. Only progress lines are throttled — phase
# changes, errors, and end-of-rip markers always go through immediately.
# Cap on retained ripper output lines (see RipWorker._stdout_lines). A 14-track
# album is a few hundred lines once redraws are thinned, so this is ~30x
# headroom while still bounding a pathological ripper.
#
# HEAD **AND TAIL**, not head-only. This was a plain stop at the cap, reasoned as
# "the head holds the header and the earliest tracks, which is what a report
# needs". That is true of a *successful* rip and exactly wrong for a failing one:
# a ripper's fatal message is the LAST thing it prints, so the one capture a
# 20000-line runaway most needs to keep was the one guaranteed to be dropped —
# and dropped silently, since nothing recorded that a drop had happened. The
# retained text is now the first `_MAX_STDOUT_LINES` lines plus the last
# `_STDOUT_TAIL_LINES`, with an explicit elision marker in between naming how
# many lines were discarded (audit prompted by the maintainer, 2026-08-02:
# "is there any output or error the log file does not capture?").
_MAX_STDOUT_LINES: int = 20000

# How much of the END of a runaway ripper's output to keep. Small relative to the
# head cap because the diagnostic value is concentrated in the last handful of
# lines (the error, and the few lines of context before it), while the head is
# where the header, argv echo and per-track results live.
_STDOUT_TAIL_LINES: int = 2000

# How many lines the cancel path may pull off the pipe *after* the cancel flag is
# seen, to recover the ripper's own account of why it is stopping. Small on
# purpose: this is a bound on a read that `_retain_last_words` argues cannot
# block, not a drain budget. Two is the shape cyanrip actually produces (a
# progress-redraw terminator, then the message); the rest is headroom.
_CANCEL_LAST_WORDS_LINES: int = 4

# Marker written into the captured stdout in place of the discarded middle. It is
# a line the *ripper* could not have produced, so a reader (or a parser) can tell
# an elision from real output — an unmarked gap would read as a rip that simply
# went quiet.
_STDOUT_ELISION = "[platterpus] … {count} lines of ripper output elided here …"

_PROGRESS_MIN_INTERVAL_S: float = 0.1

# Slack subtracted from a pass's start time when deciding whether a .log is
# "this pass's" (see _find_log_path). Absorbs coarse filesystem mtime resolution
# and minor clock jitter; a real just-written log is many seconds newer than the
# pass start, so this only ever needs to be generous, never precise.
_LOG_MTIME_SLACK_S: float = 2.0

# Don't show an album ETA until at least this much wall-clock has elapsed —
# before that, elapsed÷fraction projects wild/"0s" values off almost no data.
_MIN_ELAPSED_FOR_ETA_S: float = 8.0

# EMA weight for the new raw ETA sample each tick (0<α≤1). Small = heavy
# smoothing. 0.15 damps the encode-phase sawtooth while still tracking real
# slowdowns within a few seconds.
_ETA_SMOOTHING_ALPHA: float = 0.15

# Trailing window (seconds) for the ETA's *rate* estimate. The remaining time is
# projected from the read rate over the last this-many seconds, NOT from the
# cumulative average since the pass began. Why: the disc-scan phase (the first
# ~5%) and the disc's inner tracks read far faster than the bulk, so averaging
# from zero let that fast start dominate and the early ETA came out absurdly low
# (real hardware: at 5% done / 14s in it said "~4m left" with 58m to go). A
# trailing window tracks the CURRENT rate and self-corrects as the rip proceeds.
_ETA_RATE_WINDOW_S: float = 90.0

# MINIMUM progress across the window before its rate is believed, as a FRACTION
# (0.002 = 0.2 percentage points).
#
# **THIS IS THE 62-HOUR BUG.** The rate projection divides by the progress made
# across the window, and the guard used to be nothing but `window_dfrac > 0`. A
# movement of 0.01 percentage points is greater than zero, so it passed — and
# dividing an hour of remaining work by a rounding-level delta produced, measured
# on real hardware from this rip's own `eta_trace`: 51 → 59 → 70 → 85 → 115 → 175
# → 335 → **3715 minutes**, eight consecutive samples, then a snap back to 11
# minutes when the delta finally reached exactly zero and the fallback branch took
# over. The maintainer saw it as *"track 5 went from hours to minutes"*.
#
# A floor, not a cap, is the right fix here: below this much movement we have no
# rate measurement at all, so the honest answer is to keep the previous estimate
# rather than to invent a number from noise. `_ETA_MAX_REMAINING_S` is the belt to
# this braces, because a floor cannot catch every way a model can be wrong.
#
# WHERE THIS FLOOR BITES, measured rather than assumed. Progress across a 90 s
# window is `90 / total_rip_seconds`, so the floor is reached when a rip's total
# length passes roughly **12.5 hours**:
#
#     1 h rip -> 2.500 pp per window     8 h  -> 0.312 pp     believed
#     4 h rip -> 0.625 pp per window    12 h  -> 0.208 pp     believed
#                                       16 h  -> 0.156 pp     HELD
#                                       24 h  -> 0.104 pp     HELD
#
# Past that the estimate is held rather than refreshed. That is the safe direction
# (a stale plausible number beats a fresh implausible one) and a 12-hour CD rip is
# already pathological — genuine wedges are the stall detector's job, and it reports
# "stalled" instead of a countdown. Documented because an undocumented boundary is
# the kind of thing that gets rediscovered as a bug.
_ETA_MIN_WINDOW_DFRAC: float = 0.002

# A drop in progress this large (fraction) means the bar RESTARTED rather than
# regressed by rounding — a second cyanrip invocation for an auto-fix re-rip,
# which reports its own progress from 0 and resets the elapsed baseline.
#
# Measured: 0.9479 → 0.2935 in one sample when track 5's re-rip began. Blending
# that into an album-scale rate estimate is meaningless, so the estimator is reset
# and the phase is recorded; a sub-pass gets its own clean measurement instead of
# corrupting the album's.
_ETA_PROGRESS_RESET_DROP: float = 0.05

# Hard sanity ceiling on the estimate (seconds). Above this the model has failed
# and we show NOTHING, because "about 62 hours left" is worse than no estimate —
# the user cannot tell a bug from a genuinely slow disc.
#
# WHY AN ABSOLUTE BOUND AND NOT A DISC-RELATIVE ONE. The first draft scaled this to
# the disc's own audio length, which reads better — but the worker does not know
# that length (cyanrip prints `Total time:` in its start report; nothing plumbs it
# here), and inventing plumbing so a *safety net* can be more elegant is backwards:
# a net that depends on a field being populated fails open exactly when the field
# is missing. Red Book caps an audio CD near 80 minutes, so 24 hours is ~18x the
# whole disc — generous enough that it can never fire on a real rip, including a
# damaged disc grinding at 0.5x with heavy re-reads. Genuine wedges are the stall
# detector's job (`_ETA_STALL_THRESHOLD_S`), which reports "stalled" instead of a
# countdown, so this does not have to model them.
_ETA_MAX_REMAINING_S: float = 24 * 60 * 60

# The "for posterity" ETA trace: sample at most this often (seconds) and cap the
# number of samples, so a long rip yields a compact comparable curve, not a
# per-tick flood. ~10s over even a 5-hour rip stays well under the cap.
_ETA_SAMPLE_INTERVAL_S: float = 10.0
_ETA_TRACE_MAX: int = 2000

# Stall detection for the ETA (real-hardware lesson: the Roots track-18 read that
# hung for HOURS while the on-screen ETA still counted down "~4h left"). When the
# album fraction hasn't advanced by a MEANINGFUL step for this long, the drive is
# stuck on a hard-to-read spot (a scratch/smudge); the plain projection would just
# show a misleading — and eventually absurd — countdown, so we say "stalled"
# instead. Keyed on meaningful progress, not zero movement, so a barely-crawling
# read (the disc showed 72.00→72.02% over minutes) is still caught.
#   * MIN_PROGRESS is what a HEALTHY read clears in a second or two (a track is a
#     several-percent slice of the album), so a normal rip never trips this; a
#     stuck/crawling read takes many minutes to clear it.
#   * THRESHOLD is deliberately generous (3 min) so a merely-slow-but-advancing
#     drive is never mislabelled — only a genuine hang crosses it.
#   * The album fraction is NOT the only liveness signal, and on its own it is
#     wrong: see `_TASK_LIVENESS_MIN_PCT` below. A secure re-read replays a track
#     the album bar has already counted, so the album fraction freezes for the
#     whole re-read while the drive reads perfectly — measured twice in one rip
#     (2026-08-05 b8): "no forward progress for 3m 2s at 21.7% (track 3)" while
#     cyanrip's own line climbed 52% -> 55% at a steady 1x. We told the user their
#     disc was scratched while nothing was wrong with it.
_ETA_STALL_MIN_PROGRESS: float = 0.005  # 0.5% of the whole album
_ETA_STALL_THRESHOLD_S: float = 180.0

# A meaningful forward step in the CURRENT OPERATION's own percentage (0-100), used
# as a second, independent liveness signal for the stall detector.
#
# WHY A SECOND SIGNAL. The album fraction is a lossy projection: `_overall_from_track`
# maps (track, task%) into the album's 5-95% band and `_bump_overall` refuses to let
# it regress, so ANY work that revisits ground the bar has already covered leaves it
# frozen. The secure re-read (`-Z`) is exactly that — cyanrip re-reads the same track
# from 0% again — so a healthy, converging re-read looks identical to a wedged drive
# if you only watch the album bar. cyanrip's per-operation percentage does not have
# that blind spot: it advances whenever the drive is actually reading, on a re-read
# as much as a first read. So the drive is "stalled" only when NEITHER signal has
# moved for the threshold, which makes the detector strictly more sensitive (a truly
# stuck drive freezes both) and stops it crying scratch on ordinary verification.
_TASK_LIVENESS_MIN_PCT: float = 1.0

# A drop this large (percentage points) in the CURRENT OPERATION's percentage, while
# the track number is unchanged, means that track's read RESTARTED — a secure re-read
# pass (`-Z`), not a regression.
#
# Measured (2026-08-05, b8, track 3): "Ripping track 3, progress - 100%" then
# "…progress - 5%", twice, as it re-read to convergence. 20pp is far above cyanrip's
# redraw granularity (~0.05pp per line) and far below a real restart's ~100pp drop,
# so it cannot be tripped by jitter and cannot miss a restart.
_REREAD_TASK_DROP_PCT: float = 20.0

# --- WHAT KIND of cyanrip invocation a pass is ------------------------------
#
# A rip can spawn cyanrip more than once, and the invocations are NOT the same
# kind of thing. Which kind we are in is decided STRUCTURALLY — from the
# arguments this app itself chose when it launched the pass (see
# ``RipWorker._rip_once``, the single writer) — never by watching the numbers
# and guessing. A "did the progress bar go backwards?" heuristic would read our
# own output as its input, which is exactly the trap CLAUDE.md names as *"what
# pins my input?"*; it also cannot tell the two cases below apart, because both
# of them make the bar stop advancing.
#
#   * ALBUM — a whole-disc pass, or a read-speed-ladder retry of one. The album
#     progress bar and the album ETA mean what they say: N tracks to read, this
#     fraction of them done.
#   * REFIX — the post-rip auto-fix ("securing") pass. It is a SECOND cyanrip
#     run, started AFTER every track has already been ripped, re-reading a
#     SUBSET of tracks (cyanrip ``-l 5``) into a throwaway temp dir so the
#     album's own log/cue stay intact. Here the album model is a *category
#     error*: there is no "track 5 of 14" left to do, there is one track being
#     re-verified, and the album's remaining read work is zero.
#
# MEASURED COST of not distinguishing them — 2026-08-05 rig rip (Police, "Every
# Breath You Take: The Classics", 14 tracks, app v0.6.4b11), read straight off
# that rip's own `eta_trace`: during track 5's auto-fix re-rip the app showed,
# for 47 consecutive samples, a FROZEN "about 43m 0s left" while the true
# remaining time was FOUR SECONDS; the album bar REGRESSED 94.77% -> 35.45% and
# relabelled itself "Ripping track 5 of 14…" after all 14 tracks were already on
# disk; and one sentence carried two contradictory percentages (a 99% track-local
# figure beside a 35.45% album bar). cyanrip's own per-op ETA read "3s" — and it
# was right.
_PASS_ALBUM: str = "album"
_PASS_REFIX: str = "refix"

# Where the overall bar's reserved post-rip band begins (see `_progress_for`'s
# docstring: 0-5% disc scan, 5-95% per-track read, 95-100% post-rip work). The
# securing pass is post-rip work by definition, so this is the floor the bar is
# lifted to when that pass starts — a step FORWARD, never a rewind.
_POST_RIP_BAND_START: float = 95.0

# --- The securing pass's own estimate model ---------------------------------
#
# WHAT CAN HONESTLY BE ESTIMATED HERE, and what deliberately is not.
#
# A `-Z N` re-rip reads one track over and over until N+1 reads are identical. **How many
# more reads that will take is unknowable** — that is the whole point of the
# b8 lesson (`_album_eta_text`): "the extra time the re-read costs is unknowable
# until it converges". So we do NOT invent a total for the securing pass.
#
# What IS measurable, every second, is the time left in the read that is running
# right now: cyanrip's per-operation percentage climbs steadily from 0 to 100
# for each read, and we can measure its rate ourselves. So the securing phase
# estimates *this read* and says so in words ("about 20s left in re-read 3").
# That number genuinely counts down instead of freezing, and it never implies
# knowledge of how many reads remain.
#
# The windows are much shorter than the album model's because the thing being
# measured is much shorter: a single track read is seconds to minutes, where an
# album pass is an hour. A 90-second window and an alpha-0.15 filter would still
# be catching up when the read ended.
_REFIX_MIN_ELAPSED_FOR_ETA_S: float = 3.0
_REFIX_ETA_WINDOW_S: float = 20.0
# Minimum movement (percentage points of the CURRENT READ) across that window
# before its rate is believed. Same shape, and the same reason, as
# `_ETA_MIN_WINDOW_DFRAC`: below this we have no rate measurement at all, and
# dividing by a rounding-level delta is how the 62-hour bug happened.
_REFIX_ETA_MIN_WINDOW_DPCT: float = 0.5
_REFIX_ETA_SMOOTHING_ALPHA: float = 0.4
# Sanity ceiling for a SINGLE read of a SINGLE track. Red Book caps one track at
# ~80 minutes of audio, so even a 0.25x crawl finishes inside ~5.5 hours; 6 hours
# can therefore never fire on a real read, while still refusing the kind of
# nonsense cyanrip's own estimator has been seen to print (it said "822h" at
# 0.01%). Above it we show nothing rather than a number the user cannot tell
# from a bug.
_REFIX_ETA_MAX_S: float = 6 * 60 * 60

# cyanrip's own per-operation ETA, as a value we can compare against ours.
#
# The three shapes come from the FORK'S PUBLISHED PROVIDER CONTRACT, not from
# guesswork — `docs/handshake/inbound/artifacts/round-07-lap-25-provider-contract-g9048082.md`
# §P2a, `cyanrip_main.c:868`, lists the ETA segment as exactly one of
# `, ETA - %ih %im` / `, ETA - %im` / `, ETA - %llds`. Deriving the parser from
# the dependency's own format strings rather than from a hand-kept list of
# examples is the same discipline `ripper_messages.py` follows.
#
# Bounded quantifiers throughout (never-unbounded rule), and every group is
# optional so a shape we have not seen degrades to "unparseable" rather than to
# a wrong number. The blanks after `m` sit INSIDE its group (2026-10-06): with
# the minutes absent, two `\s*` side by side split one run of blanks every
# possible way, which was quadratic in a run between `h` and a stray character.
# Same lines, same groups (`tests/test_regex_rewrites_read_the_same.py`).
_CYANRIP_ETA_VALUE = re.compile(
    r"^(?:(?P<h>\d{1,4})\s*h)?\s*(?:(?P<m>\d{1,4})\s*m\s*)?(?:(?P<s>\d{1,7})\s*s)?$"
)

# cyanrip appends its OWN per-op ETA to each progress redraw
# ("…, progress - 42%, ETA - 3m"). We distrust it (it printed "822h" at 0.01%)
# and show our own smoothed album ETA instead — so strip cyanrip's trailing
# ETA clause from the lines we forward to the log view, or the two would
# contradict each other on screen (real-user report). Only the ETA clause goes:
# `, errors - N` follows it (cyanrip@1280aa4:src/cyanrip_main.c:1423-1483).
# `.36` names the same clause `rest of rip read once` (round 42 lap 1 S25).
_CYANRIP_ETA_CLAUSE = re.compile(r",\s*(?:ETA|rest of rip read once)\s*-[^,]*")

# How long to wait for the ripper to exit on its own once we have stopped reading
# its output, before escalating to the SIGTERM→SIGKILL group kill.
#
# Generous on purpose: a *normal* finish reaches this having already closed stdout,
# so it returns instantly; the wait only elapses on the abnormal paths (cancel, a
# stream error), where the alternative was hanging forever. cyanrip's own shutdown
# after a SIGTERM includes flushing and closing the current FLAC, which on a slow
# target filesystem is seconds, not milliseconds.
_RIPPER_EXIT_GRACE_S: float = 15.0
# Handed to RipHandle.cancel() for the escalation itself: SIGTERM, wait, SIGKILL,
# wait. Bounded at both steps so a wedged drive cannot make the reap unbounded.
_RIPPER_TERM_GRACE_S: float = 5.0
_RIPPER_KILL_GRACE_S: float = 5.0


def cancelled_log_wait_s() -> float:
    """How long a cancelled rip waits for the ripper to sign its log.

    The rescue's countdown, then its wait for a reader the cancel reached to let
    go by itself (TASKS R357), then the read in hand when the rescue's own
    SIGTERM lands on a reader the cancel never reached, then the flush;
    :meth:`RipWorker._await_ripper_log` says why each term is there.
    A function rather than a constant so the acceptance script's cancel section
    can be held to the same number (``tests/test_rig_scripts.py``) and both
    follow either constant when it moves.
    """
    return (
        drive_control.FORCE_STOP_COUNTDOWN_S
        + cancel_rescue.RESCUE_READ_WAIT_S
        + drive_control.READER_TERM_GRACE_S
        + _RIPPER_EXIT_GRACE_S
    )


def _coarsen_eta_seconds(seconds: float) -> int:
    """Round an ETA to a bucket sized to its magnitude, so the displayed number
    is steady instead of ticking every second (a 1-hour ETA doesn't need
    5-second precision). Bigger ETA → bigger bucket."""
    if seconds >= 3600:  # ≥ 1 h → nearest 5 min
        step = 300
    elif seconds >= 600:  # ≥ 10 min → nearest 1 min
        step = 60
    elif seconds >= 120:  # ≥ 2 min → nearest 30 s
        step = 30
    else:  # < 2 min → nearest 10 s
        step = 10
    # `seconds` is already a float we computed, not external text — but this file
    # is on the never-raises roster and `int()` on a non-finite float raises, so
    # the guard is the cheap way to keep that promise unconditional.
    rounded = int_or_none(round(seconds / step) * step, field="rounded ETA seconds")
    return rounded if rounded is not None else 0


def _cyanrip_eta_seconds(raw: str | None) -> int | None:
    """cyanrip's own per-operation ETA string as whole seconds, or ``None``.

    Parses the three shapes the fork's provider contract publishes — ``"1h 5m"``,
    ``"3m"``, ``"3s"`` — and returns ``None`` for anything else, including the
    empty string. **Never raises**: this is external text, and the read loop that
    ultimately reaches it terminates the rip on an exception.

    WHY WE PARSE A NUMBER WE DO NOT TRUST. cyanrip's estimate is *not* promoted
    to the primary source anywhere — it resets every phase and has printed "822h"
    at 0.01% done, which is why the app strips it from the forwarded log lines and
    shows its own instead. But during the securing pass it is a **second,
    independent witness of exactly the quantity we are estimating** (the current
    read), and on the 2026-08-05 rig rip it read "3s" while our album model read
    43 minutes. CLAUDE.md's lesson is *"the fix for a signal going quiet is a
    second signal, not an exemption"*, so it is used in the one place our own
    measurement genuinely does not exist yet — the first seconds after a read
    restarts, before a rate window has formed — and never to override a
    measurement we do have. Every sample that came from it is labelled as such in
    the trace (``state="securing_from_ripper"``), so a borrowed number can never
    be mistaken for one we measured.
    """
    if not raw:
        return None
    match = _CYANRIP_ETA_VALUE.match(raw.strip())
    if match is None:
        return None
    hours, minutes, seconds = match.group("h"), match.group("m"), match.group("s")
    # All three groups are optional, so the pattern also matches the empty string
    # and any run of whitespace. Requiring at least one unit is what stops that
    # from being reported as a confident "0 seconds remaining".
    if hours is None and minutes is None and seconds is None:
        return None
    total = 0
    for value, scale in ((hours, 3600), (minutes, 60), (seconds, 1)):
        if value is None:
            continue
        parsed = int_or_none(value, field="cyanrip ETA field")
        if parsed is None:  # pragma: no cover — the pattern already bounds these
            return None
        total += parsed * scale
    return total


def _percent_or_none(raw: str) -> float | None:
    """A percentage from external text as a finite float, or ``None``. Never raises.

    `float()` is the trap here and it is a quieter one than `int()`: on a long run
    of digits it does **not** raise, it silently returns `inf`. That `inf` then
    travels through the progress signal into `RipProgress.set_progress`, where
    `int(inf)` raises `OverflowError` — on the GUI thread, inside a queued slot,
    for a progress bar. (`nan` does the same with `ValueError`.)

    So the conversion is done once, here, and anything not finite is refused. The
    producing patterns are bounded now too; this is the second layer, because a
    pattern is one edit away from being unbounded again and the read loop that
    calls this terminates the rip on an exception (audit, 2026-07-31).
    """
    try:
        value = float(raw)
    except (TypeError, ValueError):
        log.warning(
            "unusable percentage in ripper output: %r",
            diagnostics.bounded_chars(raw, head=16, tail=16),
        )
        return None
    if not math.isfinite(value):
        log.warning(
            "non-finite percentage in ripper output: %r",
            diagnostics.bounded_chars(raw, head=16, tail=16),
        )
        return None
    return value


def _log_fingerprint(log_path_str: str) -> str | None:
    """The ripper log's content digest, or None when there is no log to read.

    How the ladder tells a log this pass wrote from one an earlier pass left on
    disk. Content, not mtime: two passes can finish inside one timestamp tick, and
    two real passes never write the same bytes (each log carries its own start and
    finish times, and a step changes the argv it prints). Runs on the worker
    thread. Never raises.
    """
    if not log_path_str:
        return None
    try:
        return hashlib.sha256(Path(log_path_str).read_bytes()).hexdigest()
    except OSError as exc:
        log.warning("could not read %s to fingerprint it: %s", log_path_str, exc)
        return None


class RipWorker(QObject):
    """QObject worker that owns a rip subprocess for its lifetime.

    Construct on the GUI thread, then move to a QThread:

        worker = RipWorker(backend, params)
        thread = QThread()
        start_worker_thread(worker, thread, worker.start_rip)

    That helper (``platterpus.workers``) wires the whole life of the pair. No
    ``worker.deleteLater`` beside it: the window's reference already owns the
    worker, and two owners can delete it on two threads at once (TASKS R443).
    """

    log_line = Signal(str)
    # Two-tier progress so the GUI can show an overall bar (whole rip) and
    # a task bar (current operation). Overall is monotonic; task resets per
    # operation (read → verify → encode each sweep 0-100%).
    progress = Signal(float, float)  # overall_percent, task_percent
    status = Signal(str)  # human-readable current phase
    # Emitted with the 1-based track number whenever the ripper starts working
    # on a new track, so the GUI can follow along by highlighting that row.
    current_track = Signal(int)
    # Emitted with the 1-based track number each time the ripper finishes a track
    # (from cyanrip's "Track N ripped…" line), so the GUI can mark that row done
    # in the live per-track Status column.
    track_completed = Signal(int)
    finished = Signal(bool, str)  # success, log_path
    error = Signal(str)
    # How long is left, for the progress bar's time-left line (TASKS R263): a
    # range before the rip starts, the smoothed figure while it runs, or unknown
    # with its reason. The GUI writes the line (`time_left.line`), because the
    # finish clock is the GUI's local time in the person's own clock form.
    time_left = Signal(object)  # time_left.TimeLeft
    # *Stop this track* (TASKS R49; cyanrip `.39` rebuilt's `--stop-track-file`):
    # after each pass spawns, the rip's stop file as the ripper was handed it, or
    # "" with the sentence saying why the control cannot work on this pass.
    stop_track_ready = Signal(str, str)  # path or "", why not
    # A stop on request ended a track's reads: its number and cyanrip's own line
    # saying what it did (the read kept, or the track not read whole).
    track_stopped_on_request = Signal(int, str)

    def __init__(
        self,
        backend: RipBackend,
        params: RipParameters,
        parent: QObject | None = None,
        *,
        repair_first: RepairFirstCheck | None = None,
        rebuilder: TrackRebuilder | None = None,
    ) -> None:
        super().__init__(parent)
        self._backend: RipBackend = backend
        #: Asks, before the long single re-reads, whether a CTDB repair would do
        #: (KDD-55). None: this rip reads again without asking.
        self._repair_first: RepairFirstCheck | None = repair_first
        #: Puts a track together from its wrong reads as it is read again (TASKS
        #: R448). None: this rip only keeps a read that is right in every second.
        self._rebuilder: TrackRebuilder | None = rebuilder
        #: The ripper's verdict on its own log. None until the verification step
        #: runs — a third state, not a failure (see `ripper_log_verification`).
        self._ripper_log_verification: LogVerification | None = None
        self._params: RipParameters = params
        self._handle: RipHandle | None = None
        # Last status text emitted, so we don't re-emit identical phases
        # on every progress tick (cyanrip redraws its progress many times a sec).
        self._last_status: str = ""
        # Progress state. `_overall` only ever moves forward (see
        # _bump_overall); `_total_tracks`/`_current_track` are learned from
        # the ripper's per-track progress lines (cyanrip's "Ripping track N";
        # the previous backend's "track N of M" form is still matched as an
        # inert seam).
        self._overall: float = 0.0
        self._total_tracks: int = 0
        self._current_track: int = 0
        # Per-track MusicBrainz durations (ms), for weighting the overall bar by
        # each track's real length so the ETA tracks wall-clock instead of
        # oscillating (a 5-minute track is a bigger slice than a 3-minute one).
        # Built ONLY when the metadata gives a positive length for every track,
        # numbered 1..N contiguously; otherwise stays empty and the bar falls back
        # to today's equal-per-track slices (unknown discs, partial metadata). See
        # _overall_from_track. `_track_ms_prefix[n]` = ms before track n starts.
        self._track_ms: dict[int, int] = {}
        self._track_ms_total: int = 0
        self._track_ms_prefix: dict[int, int] = {}
        meta = getattr(params, "metadata", None)
        meta_tracks = list(getattr(meta, "tracks", ()) or ()) if meta else []
        if meta_tracks:
            lengths: dict[int, int] = {}
            usable = True
            for t in meta_tracks:
                n = getattr(t, "number", None)
                length = getattr(t, "length_ms", None)
                if not isinstance(n, int) or not isinstance(length, int) or length <= 0:
                    usable = False
                    break
                lengths[n] = length
            # Require a contiguous 1..N with no gaps/dupes — anything else and we
            # can't trust the weighting, so we don't use it.
            if usable and lengths and set(lengths) == set(range(1, len(lengths) + 1)):
                self._track_ms = lengths
                self._track_ms_total = sum(lengths.values())
                running = 0
                for n in range(1, len(lengths) + 1):
                    self._track_ms_prefix[n] = running
                    running += lengths[n]
        # Last track number we emitted `current_track` for, so we signal
        # once per track instead of on every per-percent progress line.
        self._emitted_track: int = 0
        # Monotonic timestamp of the last progress redraw we forwarded to the
        # GUI, for rate-limiting the flood (see _PROGRESS_MIN_INTERVAL_S). 0.0
        # means "none yet" → the first progress line always goes through.
        self._last_progress_emit: float = 0.0
        # Flag is a plain Python bool — assignment is atomic under the
        # GIL, so reading it from the worker thread while the GUI thread
        # sets it is safe without locks.
        self._cancelled: bool = False
        # WHICH handle we have already sent a stop signal to — not a bool. "Have
        # we signalled?" is a fact about a *subprocess*, and this worker spawns one
        # per pass (the read-speed ladder and the per-track auto-fix each start a
        # fresh ripper). A bool would need resetting somewhere, and every place to
        # put that reset has a window in which a cancel either double-signals the
        # old process or fails to signal the new one. Comparing identity has no
        # such window: a new handle is a different object and is therefore
        # un-signalled, automatically.
        #
        # The lock makes the compare-and-set atomic across this worker's two
        # callers — `cancel()` on the GUI thread and `_reap_ripper()` on the
        # worker's. It is held only across a `killpg` syscall (microseconds), so it
        # does not engage the never-block-the-GUI rule.
        self._sigterm_sent_for: RipHandle | None = None
        self._sigterm_lock: threading.Lock = threading.Lock()
        #: WHAT that signal reached (the pid, the group, when), set with
        #: `_sigterm_sent_for` under the lock and only meaningful while that field
        #: names the current handle. The window's post-cancel rescue and shutdown
        #: stop read it (`stop_signal_reach`) so they never send the same cyanrip a
        #: second signal; `_reap_ripper` reads it to wait out the grace instead of
        #: sending one itself (the fork's round 30 lap 9 S28).
        self._sigterm_reach: drive_control.SignalledRipper | None = None
        #: WHICH handle `_reap_ripper` had to escalate against (SIGKILL on the
        #: group, after a SIGTERM if `_signal_stop` had sent none) — the one stop
        #: this worker sends that does not go through `_signal_stop`. Kept for the
        #: same identity reason as the field
        #: above, and read by `_we_stopped_ripper` so a death we caused is never
        #: described to the user as one that came from outside.
        self._escalated_for: RipHandle | None = None
        #: Set by `abandon_log_wait` to interrupt the bounded wait for the
        #: ripper's log footer. Its own event rather than a reuse of the cancel
        #: flag: a cancel is what STARTS that wait, so keying the interrupt on the
        #: same fact would make the wait unreachable. `CLAUDE.md`'s note on a flag
        #: with no correct place to be reset applies — this one is per-worker and
        #: a worker serves one rip.
        self._abandon_log_wait: threading.Event = threading.Event()
        # Every NON-progress line the ripper printed, kept verbatim.
        #
        # This is the one artifact that survives a kill. cyanrip's logfile is
        # block-buffered, so killing it loses the tail of a 4 KiB block — twice
        # on the rig now (2026-08-01: a 4096-byte cut that lost a track verified
        # at AccurateRip confidence 200, and a 20480-byte cut that lost a
        # track's filename). Its stdout is a pipe we are already draining, so
        # whatever it *said* is ours the moment it says it, regardless of what
        # reaches disk.
        #
        # Progress redraws are THINNED, not kept whole: they are ~98% of the
        # stream (900+ lines of "progress - 41.65%" for one album). Each run of
        # them keeps its first and last line with a counted marker between
        # (`redraw_run`), so what is left is every other line in order, each
        # read's start and end, and the count of what was not kept.
        self._stdout_lines: list[str] = []
        # The rolling tail kept once `_stdout_lines` hits its cap, so a runaway
        # ripper's FINAL lines — where its fatal message is — survive. See
        # `_MAX_STDOUT_LINES`.
        self._stdout_tail: list[str] = []
        # How many lines fell out of that rolling window. Reported in the
        # captured text rather than leaving an unexplained gap.
        self._stdout_elided: int = 0
        # The run of progress redraws not yet written to the capture. It is
        # written, thinned, when any other line is retained, and shown by
        # `captured_stdout` while still open, so no exit path can lose it.
        self._redraw_run: RedrawRun = RedrawRun()
        # The same runs as the app log (and so the report's `debug.lines`) writes
        # them: first, a checkpoint every 10 s, last, and a counted marker for the
        # rest (`redraw_run.LoggedRun`, TASKS R14).
        self._logged_run: LoggedRun = LoggedRun()
        # What screening changed in the ripper's output (Critical rule #12, the
        # inbound half — `inbound_text`). Reported at the end of `captured_stdout`
        # so a reader knows an escape was ours, not the ripper's.
        self._inbound: inbound_text.Tally = inbound_text.Tally()
        # The ripper's exit status, and the exact argv we invoked it with. Both
        # were computed (or built) and then discarded, so the report could say a
        # rip failed but not *how*: exit 1 (the ripper refused an argument),
        # exit 0 with cancel (the user stopped it), and -9 (we SIGKILLed a wedged
        # child) are three different failures that all rendered identically. The
        # argv is the other half — the `-t 17=` defect that killed a whole rip
        # was diagnosed from the maintainer's uploaded files because our own
        # report did not carry the command line (2026-08-02).
        self._ripper_exit_code: int | None = None
        # The securing pass's own exit status, kept apart from the album pass's
        # above (ruling C1, KDD-41). `None` is "not reaped" only when
        # `_securing_pass_started`; otherwise the pass never ran.
        self._securing_pass_started: bool = False
        self._securing_pass_exit_code: int | None = None
        # The kept securing pass log's disc paranoia block (B4); None until read.
        self._securing_pass_paranoia_counts: dict[str, int] | None = None
        # The last verified-read chase read's exit status (TASKS R7), its own
        # field so a chase read is never reported as the securing pass's.
        self._chase_exit_code: int | None = None
        # The tracks whose file is a chase read (`secure_rerip_report`).
        self._verified_rereads: list[int] = []
        # Archival Exact can chase twice in one rip (round 39): whether this rip
        # already wrote a chase log, and the swap rows and trigger its sidecar
        # addendum holds, so a second write adds rather than erases.
        self._chase_log_written: bool = False
        self._addendum_rows: list[SupersededTrack] = []
        self._addendum_trigger: str | None = None
        # The build tag of the ALBUM pass's ripper, as its banner read at spawn
        # (`RipHandle.build_tag`). What its exit code means depends on it: from fork
        # release 36 a 64 is a refused argument and a 74 the disc or drive, before
        # it both are 1 (`ripper_exit_class`). "" until an album pass is reaped.
        self._ripper_build_tag: str = ""
        self._ripper_argv: tuple[str, ...] = ()
        # The FIRST pass's argv, kept separately because only the first pass
        # writes the whole-disc log whose `Invoked as:` line we cross-check
        # against (see the assignment site for the false alarm this fixes).
        self._ripper_argv_first_pass: tuple[str, ...] = ()
        # Where each album pass told cyanrip to write its `-j` record. The record
        # stays there, in the rips root; the report bundle collects it by name
        # (`diagnostics_record` says why it is not moved).
        self._diagnostics_records: list[Path] = []
        # The securing pass's record: where its argv told cyanrip to write it
        # (inside the pass's temp folder; None until that pass is spawned, and
        # None if its argv named none), and what became of it once the folder
        # was cleared (TASKS R9). `not_run` until a securing pass is spawned.
        self._securing_record_source: Path | None = None
        self._securing_record: record_fate.RecordFate = record_fate.RecordFate()
        # The last album pass's record, and what it says about how that pass
        # ended (`ripper_ending`, W6). None until read, at the end of the rip.
        self._album_record: Path | None = None
        self._ripper_ending: RipperEnding | None = None
        # What the same record says about each track's ISRC: the one the files
        # carry and the disc's own (`isrc_provenance`, TASKS R20).
        self._isrc_reading: IsrcReading | None = None
        # The securing pass's own record, read the same way once it is kept, for
        # that pass's error positions (TASKS R44); None until then.
        self._securing_reading: IsrcReading | None = None
        # The same record read whole for the report (TASKS R160), and the securing
        # pass's kept copy beside it once that pass is over; None until read.
        self._album_record_embedded: EmbeddedRecord | None = None
        self._securing_record_embedded: EmbeddedRecord | None = None
        # Set true if the ripper aborts for lack of online metadata, so the GUI
        # can heal by retrying as an unknown-album rip. An inert pre-cyanrip seam:
        # cyanrip runs with -N and is fed the GUI's tags, so it never hits this.
        # Only meaningful when this rip wasn't already unknown.
        self._needs_unknown_retry: bool = False
        # A user-facing explanation set when a known fatal pattern is seen
        # (e.g. the ripper giving up on an unreadable track). "" if none.
        self._failure_hint: str = ""
        # Wall-clock start of the rip, stamped when the stream loop begins. Used
        # to compute our OWN album-level ETA (elapsed × (1-frac)/frac) — stable
        # and self-correcting, unlike cyanrip's per-operation ETA which resets
        # every phase and is wildly wrong early (it printed "822h" at 0.01% on a
        # real disc). None until the loop starts.
        self._started_monotonic: float | None = None
        # The up-front time estimate (`rip_estimate`), made when the plan is
        # logged; None when there is none. `_estimate_known` is False when the
        # reason is that a selected track's length is not known.
        self._estimate: rip_estimate.RipEstimate | None = None
        self._estimate_known: bool = True
        # Epoch wall-clock start of this rip (0.0 = unset → log discovery is
        # unfiltered). Set in start_rip; used to ignore a previous album's log.
        self._rip_started_at: float = 0.0
        # Smoothed album-ETA state (an exponential moving average of the raw
        # elapsed÷fraction projection). The raw projection sawtooths — it creeps
        # UP during a track's encode pass (overall bar frozen while time passes)
        # then drops when the next read advances the bar — so we damp it here and
        # round coarsely for display, per real-user feedback ("smooth it out").
        self._smoothed_remaining_s: float | None = None
        # ETA baseline for the CURRENT pass. The album-ETA divides elapsed by the
        # `overall` fraction — but `overall` resets to 0 at the start of every
        # pass, so using the whole-rip start as the baseline on pass 2+ divided a
        # large elapsed by a tiny fresh fraction and projected a wildly inflated
        # remaining time (#21). Reset per pass (in _reset_pass_progress) so each
        # pass estimates its own remaining time; falls back to the rip start.
        self._eta_pass_started: float | None = None
        # Trailing (elapsed_s, fraction) samples for the windowed rate estimate
        # (see _album_eta_text / _ETA_RATE_WINDOW_S). Pruned to the window and
        # cleared per pass so each pass's rate is measured on its own progress.
        self._eta_rate_window: list[tuple[float, float]] = []
        # The previous album fraction, so a RESTART (a second cyanrip invocation
        # for an auto-fix re-rip, which reports progress from zero) can be told
        # from ordinary forward movement and reset the rate estimate instead of
        # blending two different scales. See _ETA_PROGRESS_RESET_DROP.
        self._eta_last_frac: float | None = None
        # Stall detection (see _album_eta_text / _ETA_STALL_THRESHOLD_S): the album
        # fraction at the last MEANINGFUL forward step, and the monotonic time it
        # was reached. When the fraction hasn't cleared another step for the
        # threshold, the read is stalled on a hard-to-read spot and we say so
        # instead of a misleading countdown. Reset per pass.
        self._eta_stall_frac: float | None = None
        self._eta_stall_since: float | None = None
        # SECOND liveness signal, independent of the album bar: the current
        # operation's own percentage at its last meaningful forward step, and when
        # that happened. See _TASK_LIVENESS_MIN_PCT — during a secure re-read the
        # album fraction is frozen by construction, so watching it alone reported a
        # perfectly healthy drive as stuck on a scratch. Maintained in
        # _note_task_progress, consumed by the stall check in _album_eta_text.
        self._task_forward_pct: float | None = None
        self._task_forward_at: float | None = None
        # Secure-re-read tracking (see _REREAD_TASK_DROP_PCT). `_reread_track` is the
        # track whose task percentage we're following; `_reread_pass` counts how many
        # times its read has RESTARTED (0 = still the first read). While it is >0 the
        # album fraction cannot advance, so the ETA holds and says what's happening
        # rather than dividing a huge remaining fraction by a frozen window.
        self._reread_track: int | None = None
        self._reread_pass: int = 0
        self._task_pct_seen: float | None = None
        # WHICH KIND OF PASS is running, and which tracks it was asked for. See
        # `_PASS_ALBUM` / `_PASS_REFIX` for what turns on this and why it is
        # declared rather than inferred. `_rip_once` is the ONLY writer — it sets
        # both from its own arguments on every invocation, so the pair can never
        # be stale for the pass that is actually running.
        self._pass_kind: str = _PASS_ALBUM
        self._pass_tracks: tuple[int, ...] = ()
        # The securing pass's own rate window and smoothed estimate, measured on
        # the CURRENT READ's percentage rather than on the album fraction. Kept
        # separate from `_eta_rate_window` / `_smoothed_remaining_s` on purpose:
        # the two are measurements of different things on different scales, and
        # mixing them is the defect this state exists to prevent. Emptied whenever
        # a read restarts (`_note_task_progress`) so no window ever spans two
        # different reads.
        self._refix_rate_window: list[tuple[float, float]] = []
        self._refix_smoothed_s: float | None = None
        # Which refused times left this pass has already named (`_note_refused_eta`).
        self._refused_etas_said: set[str] = set()
        # The time left the progress bar shows (TASKS R263), and the status
        # line's tail that is NOT the time. `_album_eta_text` writes both on every
        # tick; the stream loop sends the figure to the BAR (`time_left`) and
        # keeps the tail (a stall, "verifying track 3", "re-read 3") on the status
        # line, so the time is said in one place, in one form.
        self._left: TimeLeft = TimeLeft.unknown("the rip has not started")
        self._emitted_left: TimeLeft | None = None
        self._status_tail: str = ""
        # The current pass's `-Z` (0 for single reads), for the securing pass's
        # whole-pass figure. Written by `_rip_once` beside the pass kind.
        self._pass_matches: int = 0
        # True once we've LOGGED that this pass is stalled, so the warning is
        # written to the record (log.txt + the report's embedded debug log) exactly
        # once per stall — on entry — not on every progress tick while it's stuck.
        # Flipped back off (with a recovery line) when real progress resumes.
        self._eta_stalled: bool = False
        # ETA trace kept "for posterity" (maintainer's ask): a throttled series of
        # samples, each pairing the PC wall-clock time with BOTH estimates —
        # cyanrip's own per-op ETA and our smoothed album ETA — so the report can
        # be compared against reality (the real elapsed/finish live in `timing`).
        # `_last_cyanrip_eta` is the most recent cyanrip reading (updated as its
        # progress lines stream); the trace is sampled in `_album_eta_text`.
        self._last_cyanrip_eta: str | None = None
        self._eta_trace: list[EtaSampleBlock] = []
        self._last_eta_sample_monotonic: float = 0.0
        # The read speed (`-S`) in effect for the current pass (0 = drive max),
        # stamped into each ETA sample so the recorded curve is correlated with
        # speed — the raw material for a better ETA model later (maintainer's ask).
        self._current_read_speed: int = 0
        # The adaptive read-speed ladder's history: one SpeedAttempt per rip pass
        # (speed + -Z + whether it read clean). The GUI reads this at finish and
        # folds it into the report, so a disc that needed a slow re-read — or that
        # never read clean even at the floor — is recorded honestly, not hidden.
        self._speed_attempts: list[SpeedAttempt] = []
        # Track numbers whose secure re-read (-Z) never converged on the FINAL
        # pass — read instability we FLAG but (per policy) do not auto-re-rip. The
        # GUI reads this at finish for the report + results-pane caveat. Empty on
        # a clean disc.
        self._last_unstable_tracks: list[int] = []
        # Closed once a pass shows that asking for a speed is unsafe, was refused
        # or changed nothing (`read_speed_lock`). Once closed it stays closed: the
        # ladder escalates via `-Z` only and sends no `-S` again this rip.
        self._speed_lock: SpeedLock = SPEED_LOCK_OPEN
        # Per-track auto-fix history: one dict per unstable track we re-ripped
        # alone with a harder -Z ({track, reripped_z, converged, replaced}). The
        # GUI folds this into the report and results pane. Empty when nothing was
        # re-ripped.
        self._retried_tracks: list[RetriedTrackBlock] = []
        # *Stop this track* (TASKS R49): the rip's own stop file, made before the
        # first pass and removed when the rip ends (`stop_track.py`); why it
        # could not be made; and the tracks a stop on request ended, which no
        # later pass re-reads (the person gave up on them, EAC's way).
        self._stop_file: Path | None = None
        # The output folder, held while cyanrip runs in it, and what became of it
        # when no log was found there (TASKS R436).
        self._output_watch: FolderWatch | None = None
        self._output_fate: FolderFate | None = None
        self._stop_file_problem: str = ""
        self._stopped_on_request: set[int] = set()
        # The PARSED per-track record of every re-rip we actually swapped into the
        # album, keyed by track number. This is the shipped file's own read — its
        # CRC and AccurateRip results — which the whole-disc first-pass log cannot
        # know (real-hardware bug, 2026-07-26: the log kept describing the
        # DISCARDED bytes). The GUI folds these over the parsed log before any
        # rendering, so every surface describes the audio actually on disk.
        self._swapped_track_records: dict[int, object] = {}
        # How many reads agreed, from the RE-RIP's own log, for every re-read
        # track whose verdict `_retried_tracks` records, swapped in or not. The
        # GUI gives such a track the re-rip's verdict, so the count beside it
        # must be the re-rip's too, or the EAC-layout log would describe one
        # pass's reads under another's verdict (2026-10-05).
        self._reread_agreements: dict[int, RereadAgreement] = {}
        # Why the dynamic secure re-rip did or didn't run (report's
        # read_speed.secure_rerip), so "why wasn't my shaky track re-ripped?" is
        # answerable from the JSON. `mode` is dynamic / uniform / off; `engaged`
        # is whether a secure re-rip actually happened (dynamic: a targeted
        # re-rip ran; uniform: -Z was applied to every track); `disc_in_ar` is
        # whether the disc was in AccurateRip (dynamic only); `skipped_reason`
        # explains a dynamic skip (e.g. the disc isn't in AccurateRip so a
        # targeted re-rip can't converge on a consensus). Set in start_rip.
        self._secure_rerip_mode: str = "off"
        self._secure_rerip_engaged: bool = False
        # Set the moment the securing pass actually starts, and cleared when it
        # finishes recording its per-track results. If it is still True at the
        # end, the pass was cut short (app shutdown, cancel, a re-rip that never
        # produced a log) — real-hardware finding 2026-07-28, where closing the
        # window mid-securing produced `engaged: true` with an EMPTY
        # `retried_tracks` and no other trace. The audio is unaffected (the
        # re-rip works in a temp dir and only swaps on success), but the record
        # must not imply a securing pass that did not complete.
        self._secure_rerip_interrupted: bool = False
        self._disc_in_accuraterip: bool | None = None
        # `accuraterip_standing.AR_STANDING_*`, when the securing plan asked it.
        self._accuraterip_standing: str | None = None
        self._secure_rerip_skipped_reason: str | None = None

    def _write_refusal(self) -> str:
        """Why this rip cannot write into its output folder, or "" (`output_writable`)."""
        result = output_writable.check_output_writable(self._params.output_dir)
        self.log_line.emit(f"[plan]   {result.message}")
        return result.message if result.refuse else ""

    def _space_refusal(self) -> str:
        """Why this rip cannot fit in its output folder, or "" (`disk_space`)."""
        params = self._params
        result = disk_space.check_output_space(
            params.output_dir,
            params.metadata.tracks if params.metadata is not None else (),
            params.only_tracks,
            params.output_format,
            extra_formats.formats_to_make(
                params.output_format, params.extra_output_formats
            ),
        )
        self.log_line.emit(f"[plan]   {result.message}")
        return result.message if result.refuse else ""

    def _make_estimate(self) -> rip_estimate.RipEstimate | None:
        """The up-front estimate for this rip, from its tracks' lengths. Never raises.

        The lengths are MusicBrainz's, carried on ``params.metadata``; every
        selected track must have one, or the figure would be for a different
        rip. Sets ``_estimate_known`` to say which reason a None has.
        """
        try:
            params = self._params
            metadata = params.metadata
            wanted = set(params.only_tracks)
            lengths = [
                t.length_ms
                for t in (metadata.tracks if metadata is not None else ())
                if not wanted or t.number in wanted
            ]
            if not lengths or any(not isinstance(ms, int) or ms <= 0 for ms in lengths):
                self._estimate_known = False
                return None
            self._estimate_known = True
            return rip_estimate.estimate_rip(
                sum(ms for ms in lengths if isinstance(ms, int)) / 1000,
                params.read_rate,
                secure_rerip_matches=params.secure_rerip_matches,
                dynamic=params.secure_rerip_dynamic,
                max_retries=params.max_retries,
                second_read_without_accuraterip=params.second_read_without_accuraterip,
            )
        except Exception:  # noqa: BLE001 — an estimate must never stop a rip
            log.exception("could not estimate the rip's time")
            return None

    @property
    def estimate_seconds(self) -> float | None:
        """The up-front estimate's main figure, for the finish line's comparison."""
        return self._estimate.seconds if self._estimate is not None else None

    def _early_estimate_text(self, elapsed: float) -> str:
        """The up-front estimate as an ETA suffix, while the live one warms up.

        The live estimate needs eight seconds and the first 5% of the album; for
        that stretch the status said nothing about time at all. Album pass only.
        """
        if self._pass_kind == _PASS_REFIX:
            return ""
        # The bar's line: the forecast range made before the rip, less the time
        # gone; with no forecast, said as unknown while the speed is measured.
        self._left = (
            rip_estimate.forecast_left(self._estimate).rebased(elapsed)
            if self._estimate is not None
            else TimeLeft.unknown("measuring how fast the drive reads")
        )
        if self._estimate is None:
            return ""
        left = self._estimate.seconds - elapsed
        if left <= 0:
            return ""
        return f" · about {rip_estimate.rough(left)} left (estimated)"

    def _album_eta_text(self, overall_pct: float, task_pct: float | None = None) -> str:
        """A smoothed, self-correcting album ETA suffix (" · about 25m left").

        Computed from actual elapsed and the album fraction done — so it absorbs
        secure re-read slowdowns instead of jumping like cyanrip's per-operation
        ETA. The raw projection is then **smoothed** (an EMA) and **coarsely
        rounded** (bigger buckets for bigger ETAs) so it reads as a steady
        estimate rather than a second-by-second jitter (real-user feedback). It's
        also the ONLY ETA the user sees — cyanrip's per-op "ETA - …" is stripped
        from the forwarded log lines (see the stream loop), so nothing contradicts
        this number. Returns "" during the ≤5% disc scan, before a few seconds
        have elapsed (any projection is noise then), and once effectively done.
        Never raises.

        ``task_pct`` is the CURRENT OPERATION's own percentage from the same
        progress line (``_progress_for``'s second return value). It is only used
        by the securing pass, whose estimate is scoped to the read that is running
        rather than to the album; passing it explicitly keeps that input pinned to
        the tick it belongs to instead of to whatever bookkeeping happens to hold
        last. Falls back to the bookkeeping (``_task_pct_seen``) when a caller
        does not supply it.
        """
        from platterpus.rip_timing import format_duration

        # The status line's tail starts empty each tick; a branch below that has
        # words for it (a stall, a re-read) sets it. See `_status_tail`.
        self._status_tail = ""
        # Use the CURRENT pass's baseline (see _reset_pass_progress / #21): the
        # `overall` fraction resets each pass, so elapsed must be measured from
        # this pass's start, not the whole rip's. Fall back to the rip start.
        started = self._eta_pass_started or self._started_monotonic
        if started is None:
            return ""
        frac = overall_pct / 100.0
        # WHICH KIND OF PASS is this? Declared by `_rip_once`, never inferred —
        # see `_PASS_ALBUM` / `_PASS_REFIX`. Everything below that reads the ALBUM
        # fraction is meaningless during a securing pass, because the album's read
        # work is already finished.
        securing = self._pass_kind == _PASS_REFIX
        # Skip the disc-scan band (0-5%) and the very end; both give noise. These
        # are guards on the ALBUM fraction, so they do not apply to the securing
        # pass — there the album bar is deliberately parked at the top of its
        # range (`_POST_RIP_BAND_START`), which would trip the "effectively done"
        # test on every single tick and silence the phase's own estimate.
        if not securing and frac >= 0.999:
            return ""
        now = time.monotonic()
        elapsed = now - started
        if not securing and frac <= 0.05:
            return self._early_estimate_text(now - (self._started_monotonic or now))
        # A securing pass warms up faster because it is measuring a much shorter
        # thing: 8 seconds of silence out of a 30-second re-read is most of it.
        min_elapsed = (
            _REFIX_MIN_ELAPSED_FOR_ETA_S if securing else _MIN_ELAPSED_FOR_ETA_S
        )
        if elapsed < min_elapsed:
            if securing:
                self._left = TimeLeft.unknown("measuring how fast the re-read goes")
                return ""
            return self._early_estimate_text(now - (self._started_monotonic or now))
        # Stall detection FIRST — before any projection. Track when the drive last
        # proved itself alive; if it hasn't for the threshold, it's stuck on a
        # hard-to-read spot (real hardware: a track that hung for hours while the
        # projection still counted down "~4h left"). Say so plainly instead — honest
        # and far more useful than a misleading, ever-growing number. A tiny per-tick
        # crawl doesn't reset the timer (the step is what a healthy read clears in a
        # second or two), so a barely-moving read is caught, while a
        # merely-slow-but-advancing one is not. Note `frac > 0.05` already here (scan
        # band skipped above).
        #
        # TWO signals, not one, and the second is not optional — a secure re-read
        # pins the album fraction by construction, and watching only that told a
        # maintainer twice in one rip that a perfectly good disc was scratched.
        album_moved = (
            self._eta_stall_frac is None
            or frac >= self._eta_stall_frac + _ETA_STALL_MIN_PROGRESS
        )
        if album_moved:
            self._eta_stall_frac = frac
            self._eta_stall_since = now
        # SECOND SIGNAL. The album fraction freezes for the whole of a secure
        # re-read, so it cannot be the only witness — see _TASK_LIVENESS_MIN_PCT.
        # "Stalled" requires that NEITHER signal has moved for the threshold, so
        # take the more recent of the two as the last time the drive proved itself
        # alive. This makes the detector stricter, not laxer: a wedged drive stops
        # printing progress lines at all, so both signals go quiet together.
        last_alive = self._eta_stall_since
        if self._task_forward_at is not None and (
            last_alive is None or self._task_forward_at > last_alive
        ):
            last_alive = self._task_forward_at
        if last_alive is None or now - last_alive < _ETA_STALL_THRESHOLD_S:
            # The drive proved itself alive recently enough. If we were stalled, note
            # the recovery in the record (the transient status line can't be one).
            if self._eta_stalled:
                log.info(
                    "rip recovered from stall at %.1f%% (track %s)",
                    overall_pct,
                    self._current_track,
                )
                self._eta_stalled = False
        else:
            stalled_for = now - last_alive
            # Record the stall ONCE (on entry) at WARNING, so it lands in both
            # log.txt (INFO+) and the report's embedded debug log regardless of the
            # Debug-logging setting — the status line alone is not a durable record
            # (maintainer's ask: "show up in either the log or json file").
            if not self._eta_stalled:
                self._eta_stalled = True
                log.warning(
                    "rip stalled: no forward progress for %s at %.1f%% (track %s) "
                    "— the drive is stuck on a hard-to-read spot",
                    format_duration(stalled_for),
                    overall_pct,
                    self._current_track,
                )
            self._record_eta_sample(overall_pct, elapsed, None, state="stalled")
            self._left = TimeLeft.unknown("the drive is stuck on a hard-to-read spot")
            self._status_tail = (
                f" · stalled {format_duration(stalled_for)} — the drive is stuck "
                "on a hard-to-read spot (a scratch or smudge)"
            )
            return self._status_tail
        # THE SECURING PASS GETS ITS OWN MODEL, because the album model has nothing
        # left to describe: every track is already on disk, so "remaining album
        # work" is zero and the album fraction is a constant. Note this branch is
        # AFTER the stall check on purpose — a drive that wedges during a re-rip is
        # still a wedged drive, and the two-signal stall detector is the only thing
        # that reports it. See `_securing_eta_text`.
        if securing:
            # The read's own words stay on the status line; the bar's figure is
            # the whole pass's, which `_securing_eta_text` sets where it has one.
            self._left = TimeLeft.unknown("re-reading until the reads agree")
            text = self._securing_eta_text(now, elapsed, overall_pct, task_pct)
            # The status line names the read ("re-read 3"); the time is the
            # whole pass's, on the bar (TASKS R263).
            self._status_tail = self._securing_label()
            return text
        # A SECURE RE-READ IS RUNNING, so the album fraction is pinned and there is
        # nothing here to project from: `_overall_from_track` maps this track's
        # progress into a span of the album the bar has already covered, and
        # `_bump_overall` refuses to regress. Any rate computed below would be
        # (1 - a big constant) ÷ (whatever noise is left in the window) — measured
        # climbing 54m -> 1h5m -> 2h15m -> 5h40m in 70 seconds (2026-08-05, b8,
        # track 3), which is the SAME divide-by-a-frozen-bar shape as the 62-hour
        # bug arriving through a door the floor below does not cover: the window
        # still held real pre-freeze movement, so the floor was legitimately met.
        #
        # So hold the estimate and SAY WHY. "About 54m left · verifying track 3" is
        # the truth: the remaining album work hasn't changed, and the extra time the
        # re-read costs is unknowable until it converges (this one took two more
        # passes; the next disc may take five). A number that stops moving with a
        # reason beside it is honest; a number that triples in a minute is not.
        if self._reread_pass > 0:
            self._record_eta_sample(
                overall_pct,
                elapsed,
                _coarsen_eta_seconds(self._smoothed_remaining_s)
                if self._smoothed_remaining_s is not None
                else None,
                state="rereading",
            )
            verifying = (
                f" · verifying track {self._current_track} "
                f"(re-read {self._reread_pass + 1})"
                if self._current_track
                else " · verifying this track by re-reading it"
            )
            held = self._eta_hold_text()
            self._status_tail = verifying
            return f"{held}{verifying}"
        # Project the remaining time from the RECENT read rate (a trailing
        # window), not the cumulative average since the pass began. The fast
        # disc-scan phase and the disc's inner tracks read much faster than the
        # bulk, so a from-zero average let that fast start dominate and the early
        # ETA came out absurdly low. Collect (elapsed, frac) points — only past
        # the scan band, so the scan never enters the window — prune to the
        # window, and measure the rate over it.
        # A RESTART, not a regression: the auto-fix re-rip is a SECOND cyanrip
        # invocation that reports its own progress from zero and resets the elapsed
        # baseline. Measured: 94.79% → 29.35% in one sample. Carrying the album's
        # rate window across that boundary mixes two different scales, so throw the
        # window away and measure the new phase on its own terms.
        if (
            self._eta_last_frac is not None
            and frac < self._eta_last_frac - _ETA_PROGRESS_RESET_DROP
        ):
            log.info(
                "ETA: progress restarted (%.1f%% -> %.1f%%) — a new pass is running, "
                "resetting the rate estimate rather than blending two scales",
                self._eta_last_frac * 100.0,
                frac * 100.0,
            )
            self._eta_rate_window = []
            self._smoothed_remaining_s = None
        self._eta_last_frac = frac
        self._eta_rate_window.append((elapsed, frac))
        cutoff = elapsed - _ETA_RATE_WINDOW_S
        self._eta_rate_window = [p for p in self._eta_rate_window if p[0] >= cutoff]
        base_elapsed, base_frac = self._eta_rate_window[0]
        window_dt = elapsed - base_elapsed
        window_dfrac = frac - base_frac
        if window_dt > 0 and window_dfrac >= _ETA_MIN_WINDOW_DFRAC:
            # remaining = remaining_fraction ÷ recent_rate (frac per second).
            raw_remaining = (1.0 - frac) * window_dt / window_dfrac
        elif self._smoothed_remaining_s is not None:
            # THE WINDOW HAS NO USABLE RATE — and we already have an estimate, so
            # KEEP IT rather than divide by noise. This is the 62-hour bug's fix:
            # the old code's only guard was `> 0`, so a 0.01pp rounding wobble
            # became the divisor and the estimate ran to 3715 minutes across eight
            # consecutive samples. A frozen progress bar means "we cannot measure
            # the rate right now", and the honest response is to hold the last
            # measurement, not to invent one.
            self._record_eta_sample(
                overall_pct,
                elapsed,
                _coarsen_eta_seconds(self._smoothed_remaining_s),
                state="held_no_rate",
            )
            return self._eta_hold_text()
        else:
            # No usable rate AND no previous estimate (first post-scan tick):
            # the cumulative projection is all we have. Bounded below by the same
            # sanity check as every other branch.
            raw_remaining = elapsed * (1.0 - frac) / frac
        if not raw_remaining >= 1:  # guards NaN/inf and sub-second "0s left"
            return ""
        # PHYSICAL SANITY BOUND. A floor on the divisor stops the failure we
        # measured; this stops the ones we have not. Scaled to the disc's own audio
        # length rather than a magic hour count, so a 25-minute EP and a 74-minute
        # disc get proportionate ceilings. Beyond it the model has failed, and the
        # right output is NO estimate — "about 62 hours left" is worse than silence
        # because the user cannot tell it is a bug.
        if raw_remaining > _ETA_MAX_REMAINING_S:
            log.warning(
                "ETA: computed %s remaining, past the %s sanity ceiling — the model "
                "has failed, so no estimate is shown (progress %.2f%%, "
                "window dt=%.1fs dfrac=%.5f, elapsed %.0fs)",
                format_duration(raw_remaining),
                format_duration(_ETA_MAX_REMAINING_S),
                frac * 100.0,
                window_dt,
                window_dfrac,
                elapsed,
            )
            self._record_eta_sample(
                overall_pct,
                elapsed,
                _coarsen_eta_seconds(self._smoothed_remaining_s)
                if self._smoothed_remaining_s is not None
                else None,
                state="held_over_ceiling",
            )
            return self._eta_hold_text()
        # EMA-smooth so a per-tick swing doesn't yank the number around.
        if self._smoothed_remaining_s is None:
            self._smoothed_remaining_s = raw_remaining
        else:
            self._smoothed_remaining_s = (
                _ETA_SMOOTHING_ALPHA * raw_remaining
                + (1.0 - _ETA_SMOOTHING_ALPHA) * self._smoothed_remaining_s
            )
        display = _coarsen_eta_seconds(self._smoothed_remaining_s)
        if display < 1:
            return ""
        # Record a throttled trace sample (PC clock + both estimates) for the
        # report — this is the point where both are freshest. Best-effort.
        self._record_eta_sample(overall_pct, elapsed, display)
        self._left = TimeLeft.point(display)
        return f" · about {format_duration(display)} left"

    def _securing_label(self) -> str:
        """The " · re-read 3" / "" tail that names which read is running.

        Kept separate so every return path of :meth:`_securing_eta_text` — the one
        with an estimate and the several without — carries the same phase wording.
        A phase that names itself only when it also has a number is a phase the
        user cannot recognise on the ticks where the number is missing.
        """
        if self._reread_pass > 0:
            # +1 because `_reread_pass` counts RESTARTS: the first restart is the
            # second read of that track.
            return f" · re-read {self._reread_pass + 1}"
        return ""

    def _securing_eta_text(
        self,
        now: float,
        elapsed: float,
        overall_pct: float,
        task_pct: float | None,
    ) -> str:
        """The status-line suffix during a securing (auto-fix) re-rip. Never raises.

        **What this estimates, and what it refuses to.** It estimates the time left
        in the read that is running right now, measured from that read's own
        percentage over a short trailing window. It does NOT estimate the securing
        pass as a whole, because a ``-Z N`` re-rip runs until N+1 reads are identical and the
        number of reads that will take is genuinely unknowable — inventing a total
        for it is the same class of mistake as the album estimate this replaces,
        just with a smaller denominator. So the wording is scoped too: "about 20s
        left in re-read 3", never "about 20s left".

        **Why not simply hold the album estimate here (the b8 behaviour)?** Because
        the two cases the hold conflates are different. Holding is honest for a
        secure re-read *inside* the whole-disc pass: the album's remaining work
        really has not changed, so the last album estimate is still the best answer.
        It is dishonest here: the album has no remaining work at all, and the number
        being held is a projection of album-scale work that no longer exists. On the
        rig it held "43m" with four seconds to go.

        Falls back to cyanrip's own per-op ETA only where we have no measurement
        yet, and labels those samples so the trace never passes a dependency's
        claim off as ours — see :func:`_cyanrip_eta_seconds` for that reasoning.
        """
        from platterpus.rip_timing import format_duration

        label = self._securing_label()
        pct = task_pct if task_pct is not None else self._task_pct_seen
        if pct is None:
            # No per-operation percentage has arrived yet (e.g. cyanrip is still
            # printing its start report). Say what is happening; claim no number.
            self._record_eta_sample(overall_pct, elapsed, None, state="securing_held")
            return label

        # Measure THIS read's rate over a short trailing window. The window is
        # emptied whenever a read restarts (`_note_task_progress`), so it can never
        # span two reads — the same rule the album window learned the hard way.
        self._refix_rate_window.append((now, pct))
        cutoff = now - _REFIX_ETA_WINDOW_S
        self._refix_rate_window = [p for p in self._refix_rate_window if p[0] >= cutoff]
        base_at, base_pct = self._refix_rate_window[0]
        window_dt = now - base_at
        window_dpct = pct - base_pct

        raw_remaining: float | None = None
        state = "securing"
        if window_dt > 0 and window_dpct >= _REFIX_ETA_MIN_WINDOW_DPCT:
            # remaining = percentage left ÷ recent rate (percentage points/second).
            raw_remaining = (100.0 - pct) * window_dt / window_dpct
        else:
            # No rate of our own yet. This is the one hole a second signal is for
            # (CLAUDE.md: "the fix for a signal going quiet is a second signal, not
            # an exemption"), and cyanrip's per-op ETA measures exactly the thing we
            # are missing. Borrowed, bounded, and LABELLED — never promoted.
            borrowed = _cyanrip_eta_seconds(self._last_cyanrip_eta)
            if borrowed is not None:
                raw_remaining = float(borrowed)
                state = "securing_from_ripper"

        if (
            raw_remaining is None
            or not math.isfinite(raw_remaining)
            or raw_remaining < 0.0
            or raw_remaining > _REFIX_ETA_MAX_S
        ):
            # Nothing believable to show. Unlike the album path there is no held
            # value worth re-showing: a stale per-read estimate describes a read
            # that may already have finished and restarted. Name the phase and stop.
            if raw_remaining is not None:
                self._note_refused_eta(state, raw_remaining, pct, window_dt)
            self._record_eta_sample(overall_pct, elapsed, None, state="securing_held")
            return label

        # Light EMA. Lighter than the album's alpha (0.15) because a read lasts
        # seconds to minutes: a heavy filter would still be catching up when the
        # read ended, which would make the number look frozen — the exact symptom
        # this whole change exists to remove. A borrowed value replaces the state
        # outright rather than being blended, because it is a different kind of
        # measurement and averaging the two would produce a third thing that is
        # neither.
        if self._refix_smoothed_s is None or state == "securing_from_ripper":
            self._refix_smoothed_s = raw_remaining
        else:
            self._refix_smoothed_s = (
                _REFIX_ETA_SMOOTHING_ALPHA * raw_remaining
                + (1.0 - _REFIX_ETA_SMOOTHING_ALPHA) * self._refix_smoothed_s
            )
        display = _coarsen_eta_seconds(self._refix_smoothed_s)
        self._record_eta_sample(overall_pct, elapsed, display, state=state)
        self._left = self._securing_whole_pass_left(float(display), pct)
        if display < 1:
            # Under the display floor: the read is about to finish. The phase label
            # still goes out so the line does not silently lose its context.
            return label
        where = (
            f"re-read {self._reread_pass + 1}" if self._reread_pass > 0 else "this read"
        )
        return f" · about {format_duration(display)} left in {where}"

    def _note_refused_eta(
        self, state: str, seconds: float, pct: float, window_dt: float
    ) -> None:
        """Log, once per pass and kind, that a read's time left was not shown.

        Whose figure it was decides how loudly. cyanrip's own, borrowed until we
        have measured the read, is far out at nearly every start: it divides by
        the hundredth of a percent just read ("52h 42m" at 0.00 %). That is how
        its estimator opens, not a fault, so it is a debug line; the run of
        2026-12-23 logged it as 116 warnings. Ours needs half a percent of the
        read inside 20 s, 4000 s for the whole read at the slowest, so out of
        range it means a percentage past 100 or a mistake here: a warning.
        """
        if state in self._refused_etas_said:
            return
        self._refused_etas_said.add(state)
        ours = state == "securing"
        log.log(
            logging.WARNING if ours else logging.DEBUG,
            "securing pass: %s %.0fs left in the current read, outside the 0-%.0fs "
            "it can be, so no time is shown (read at %.2f%%, measured over %.1fs; "
            "said once per pass)",
            "we computed" if ours else "cyanrip's own opening estimate is",
            seconds,
            _REFIX_ETA_MAX_S,
            pct,
            window_dt,
        )

    def _securing_whole_pass_left(self, left_in_read_s: float, pct: float) -> TimeLeft:
        """The whole securing pass's time left, from the read running now.

        The read's length comes from its own time left and how far it is
        (``left ÷ (1 − pct)``); the tracks still to come are this pass's after
        the current one. See :func:`rip_estimate.securing_left` for the model.
        """
        if not 0.0 <= pct < 99.5:
            return TimeLeft.unknown("re-reading until the reads agree")
        read_s = left_in_read_s * 100.0 / (100.0 - pct)
        current = self._current_track
        tracks = self._pass_tracks
        later = tracks[tracks.index(current) + 1 :] if current in tracks else ()
        current_ms = self._track_ms.get(current)
        return rip_estimate.securing_left(
            left_in_read_s=left_in_read_s,
            read_s=read_s,
            current_length_s=current_ms / 1000 if current_ms else None,
            reads_started=self._reread_pass + 1,
            reads_needed=self._pass_matches + 1,
            reads_ceiling=self._params.max_retries,
            later_lengths_s=[
                self._track_ms[n] / 1000 if n in self._track_ms else None for n in later
            ],
        )

    def _eta_hold_text(self) -> str:
        """The last believed estimate, re-rendered — or nothing if there is none.

        Used when the rate is unmeasurable (a frozen progress bar) or when the
        computed value failed the sanity ceiling. **Holding a stale-but-plausible
        number beats printing a fresh implausible one**: the 62-hour reading came
        from recomputing on noise, and a user reads every number we print as a
        claim. Deliberately does NOT record a trace sample — the trace exists to
        show what we *computed*, and holding is the absence of a computation.
        """
        from platterpus.rip_timing import format_duration

        if self._smoothed_remaining_s is None:
            self._left = TimeLeft.unknown("no steady reading speed yet")
            return ""
        display = _coarsen_eta_seconds(self._smoothed_remaining_s)
        if display < 1:
            return ""
        self._left = TimeLeft.point(display)
        return f" · about {format_duration(display)} left"

    def _emit_time_left(self) -> None:
        """Send the bar's time left when it has changed (TASKS R263).

        The GUI paces what it shows (about every ten seconds, `time_left.Pacer`);
        this only spares the queue a repeat of the same value.
        """
        if self._left != self._emitted_left:
            self._emitted_left = self._left
            self.time_left.emit(self._left)

    def _record_cyanrip_eta(self, eta: str | None) -> None:
        """Remember cyanrip's most recent per-op ETA reading (raw string), for the
        posterity trace. A no-op when cyanrip's line carried no ETA."""
        if eta:
            self._last_cyanrip_eta = eta.strip()

    def _record_eta_sample(
        self,
        overall_pct: float,
        elapsed_s: float,
        our_eta_s: int | None,
        state: str = "computed",
    ) -> None:
        """Append a throttled ETA-trace sample: PC wall-clock time + both
        estimates + progress + WHICH BRANCH produced it, for the report's
        ``eta_trace``. Never raises.

        ``state`` names the path: ``computed`` (a fresh rate measurement),
        ``held_no_rate`` / ``held_over_ceiling`` (the previous estimate re-shown
        because the window had no usable rate, or the computed value failed the
        sanity ceiling), ``rereading`` (a secure re-read has the album bar pinned),
        ``stalled`` (neither liveness signal moved), and — during the post-rip
        securing pass, which estimates the CURRENT READ rather than the album —
        ``securing`` (measured by us), ``securing_from_ripper`` (borrowed from
        cyanrip's own per-op ETA because we had no measurement yet) and
        ``securing_held`` (nothing believable to show). ``our_eta_seconds`` is None
        where there was no estimate to show.

        ``pass_kind`` records WHICH KIND of cyanrip invocation the sample came
        from (``album`` / ``refix``). Its absence is why the 2026-08-05 trace could
        not be read at a glance: 47 samples labelled "Ripping track 5 of 14" with a
        frozen 43-minute estimate were, in fact, a separate one-track re-rip that
        ran after the album finished, and nothing in the record said so.

        **EVERY branch records.** The first version recorded only ``computed``,
        with a comment arguing that "holding is the absence of a computation" — and
        that argument cost the analysis of this very bug: the 2026-08-05 b8 trace
        has a 541-second hole and a 400-second hole, both landing exactly on the
        minutes the model was misbehaving, because the hold and stall paths returned
        without sampling. A trace that goes quiet during the interesting part is not
        a trace, and the maintainer's standing instruction is to capture more than
        we think we need. `state` is what keeps the samples honest instead: a held
        value is labelled as held rather than passed off as a measurement.
        """
        try:
            now = time.monotonic()
            if self._eta_trace and (
                now - self._last_eta_sample_monotonic < _ETA_SAMPLE_INTERVAL_S
            ):
                return
            if len(self._eta_trace) >= _ETA_TRACE_MAX:
                return
            from datetime import datetime

            self._last_eta_sample_monotonic = now
            self._eta_trace.append(
                {
                    # The actual PC clock time of this sample (maintainer's ask).
                    "at": datetime.now().astimezone().isoformat(timespec="seconds"),
                    "elapsed_seconds": round(elapsed_s),
                    "overall_percent": round(overall_pct, 2),
                    # The read speed (`-S`) in effect (0 = drive max) — recorded
                    # so a future ETA model can correlate rate with speed.
                    "read_speed": self._current_read_speed,
                    # Our smoothed album estimate (seconds remaining), or None when
                    # there was nothing to show. `state` says how it was arrived at
                    # — read the two together or a held value reads as a fresh one.
                    "our_eta_seconds": our_eta_s,
                    "state": state,
                    # Which KIND of cyanrip invocation produced this sample:
                    # "album" (a whole-disc pass or a ladder retry) or "refix"
                    # (the post-rip securing re-rip of a track subset). Two
                    # samples with the same `overall_percent` mean entirely
                    # different things depending on this field.
                    "pass_kind": self._pass_kind,
                    # How many times the current track's read has restarted (0 =
                    # first read). Non-zero means the album bar is pinned by a
                    # secure re-read, which is why `state` is "rereading".
                    "reread_pass": self._reread_pass,
                    # cyanrip's own per-op ETA at this moment (its raw string), or
                    # None if it hasn't printed one yet.
                    "cyanrip_eta": self._last_cyanrip_eta,
                    # The EVENT context, so a jump in the estimate can be tied to
                    # its cause (maintainer's ask): the track being worked on and
                    # the current phase text (e.g. "Reading track 2… 40%" vs
                    # "Encoding track 1…" vs a re-rip). This is why the estimate
                    # rose — e.g. finishing a fast track 1 and hitting a slow,
                    # re-read-heavy track 2.
                    "track": self._current_track or None,
                    "activity": self._last_status or None,
                }
            )
        except Exception:  # noqa: BLE001 — a diagnostic trace must never crash a rip
            log.exception("ETA-trace sample failed; skipping")

    @property
    def needs_unknown_retry(self) -> bool:
        """True if the rip failed because the ripper couldn't fetch online
        metadata (and this wasn't already an unknown-album rip). Inert with
        cyanrip, which never does its own lookup — kept for a networked backend."""
        return self._needs_unknown_retry

    @property
    def failure_hint(self) -> str:
        """An actionable failure explanation, or "" if the failure was generic.
        Set when the ripper gives up on an unreadable track."""
        return self._failure_hint

    @property
    def output_fate(self) -> FolderFate | None:
        """What became of the output folder, once a log was looked for in it and
        not found; None otherwise. The GUI reads this at finish (TASKS R436)."""
        return self._output_fate

    @property
    def speed_attempts(self) -> list[SpeedAttempt]:
        """The adaptive read-speed ladder's per-pass history (empty on a normal
        single-pass rip). The GUI reads this at finish for the report."""
        return list(self._speed_attempts)

    @property
    def unstable_tracks(self) -> list[int]:
        """Track numbers still unstable after any auto-fix (their secure re-read
        never converged, and a per-track re-rip didn't fix them either). Flagged
        in the report + results pane. The GUI reads this at finish. Empty when the
        disc read clean or every unstable track was auto-fixed."""
        return list(self._last_unstable_tracks)

    @property
    def retried_tracks(self) -> list[RetriedTrackBlock]:
        """Per-track auto-fix history: which unstable tracks were re-ripped alone
        with a harder -Z, whether they then converged, and whether the improved
        FLAC replaced the original. The GUI folds this into the report + results
        pane. Empty when no track was re-ripped."""
        return list(self._retried_tracks)

    @property
    def swapped_track_records(self) -> dict[int, object]:
        """Parsed per-track records of the re-rips actually swapped into the album.

        Keyed by track number; each value is the ``TrackResult`` from the *re-rip's*
        own log, i.e. the read that produced the file now on disk. The whole-disc
        log records only the first pass, so without this the report and the
        EAC-layout log describe the discarded bytes — a CRC that doesn't match the
        file it names (real-hardware bug, 2026-07-26). Empty when nothing was
        swapped."""
        return dict(self._swapped_track_records)

    @property
    def reread_agreements(self) -> dict[int, RereadAgreement]:
        """How many reads agreed in each re-read that hit the repeat limit.

        Keyed by track number, from the re-rip's own log, for every track
        ``retried_tracks`` records a verdict for, whether or not its read was
        swapped in. A track whose log stated no count is absent. Read by the GUI
        so the agreement count always sits beside the verdict it belongs to."""
        return dict(self._reread_agreements)

    @property
    def eta_trace(self) -> list[EtaSampleBlock]:
        """The "for posterity" ETA trace: throttled samples pairing the PC clock
        time with cyanrip's ETA and our smoothed album ETA. The GUI reads this at
        finish for the report. NOT the estimate shown live (that's the status)."""
        return list(self._eta_trace)

    @property
    def secure_rerip_report(self) -> SecureReripBlock | None:
        """Why the dynamic secure re-rip did/didn't run — the report's
        ``read_speed.secure_rerip``. None in plain ``off`` mode (nothing to
        explain); otherwise ``{mode, engaged, disc_in_accuraterip,
        skipped_reason}``. The GUI reads this at finish."""
        if self._secure_rerip_mode == "off":
            return None
        block: SecureReripBlock = {
            "mode": self._secure_rerip_mode,
            "engaged": self._secure_rerip_engaged,
            "disc_in_accuraterip": self._disc_in_accuraterip,
            "skipped_reason": self._secure_rerip_skipped_reason,
            "interrupted": self._secure_rerip_interrupted,
            "accuraterip_standing": self._accuraterip_standing,
        }
        # Only when a chase kept a read (TASKS R7), so a rip without one is
        # unchanged. A chase needs a -Z pass first, so the mode is never "off".
        if self._verified_rereads:
            block["verified_rereads"] = list(self._verified_rereads)
        return block

    # --- Slots ---

    @Slot()
    def start_rip(self) -> None:
        """Begin the rip (QThread.started slot).

        BUG-2 belt: delegates to ``_run_rip`` inside a last-resort try/except so
        ANY unexpected error still emits ``finished(False, "")``. ``_run_rip``
        already emits ``finished`` on all of its own paths; this only fires if an
        exception escapes it (e.g. a filesystem race in log discovery). Without
        it, an un-emitted ``finished`` leaves the GUI's rip lock on forever —
        the drive keeps spinning and the UI is dead until an app restart.
        """
        try:
            self._run_rip()
        except Exception as exc:  # noqa: BLE001 — never leave the rip hung
            log.exception("rip aborted by an unexpected error")
            try:
                self.error.emit(f"rip aborted unexpectedly: {exc}")
            except Exception:  # noqa: BLE001 — even the error signal is best-effort
                log.exception("error signal emit failed during abort")
            self.finished.emit(False, "")
        finally:
            # The stop file is ours and lives only as long as the rip: a number
            # left in it would name nothing of the next rip, which has its own.
            stop_track.remove_stop_file(self._stop_file)
            self._stop_file = None
            if self._output_watch is not None:
                self._output_watch.close()

    def _run_rip(self) -> None:
        """The rip's main body: run the adaptive read-speed ladder — rip once,
        and — in ``auto_ladder`` mode — if the pass finished with unrecoverable
        read errors (whatever cyanrip's exit code; ``judge_step_down``), re-rip
        the disc a rung slower (and, at the floor, with a
        higher ``-Z``), until it reads clean or the ladder is exhausted (then the
        disc is FLAGGED via the recorded attempts). A clean disc, or ``fixed``
        mode, is a single pass exactly as before — no regression. Each pass's
        speed/``-Z``/outcome is recorded in ``_speed_attempts`` for honest
        reporting. Emits ``finished`` on every normal path; ``start_rip`` wraps
        this so an unexpected escape still emits it (BUG-2).
        """
        # BEFORE anything spawns: say what this rip is about to do. The app builds
        # the ripper's argv, so which flags a rip carries is our decision — and
        # until now the only way to learn it was to read the finished artifact
        # (`Invoked as:` in cyanrip's log, `ripper_argv` in our JSON). Both are
        # post-mortem, which is the wrong end of a 70-minute rip to discover that
        # `-Z` ran in dynamic mode when you wanted it on every track. Pure
        # function, no I/O, so it cannot fail the rip; see `rip_plan`.
        for planned in describe_rip_plan(
            secure_rerip_matches=self._params.secure_rerip_matches,
            secure_rerip_dynamic=self._params.secure_rerip_dynamic,
            rerip_offset_variant=self._params.rerip_offset_variant,
            second_read_without_accuraterip=self._params.second_read_without_accuraterip,
            max_retries=self._params.max_retries,
            read_speed_mode=self._params.read_speed_mode,
            read_speed=self._params.read_speed,
            drive_obeys_speed=self._params.drive_obeys_speed,
            force_overread=self._params.force_overread,
            prefer_disc_isrc=self._params.prefer_disc_isrc,
            read_offset_override=self._params.read_offset_override,
            only_tracks=self._params.only_tracks,
            disc_track_total=self._params.disc_track_total,
            cover_art=self._params.cover_art,
        ):
            # Both surfaces: the app's log file (so a returned bug report carries
            # it) and the on-screen live log (so the person at the drive can read
            # it while the disc is still spinning up).
            log.info("%s", planned)
            self.log_line.emit(planned)
        # The time estimate, beside the plan and in the same two places.
        self._estimate = self._make_estimate()
        estimate_line = f"[plan]   {rip_estimate.describe(self._estimate, known=self._estimate_known)}"
        log.info("%s", estimate_line)
        self.log_line.emit(estimate_line)
        # …and on the progress bar, as a range, before anything is read (TASKS
        # R263): the Live log is not the tab on screen during a rip.
        self._left = rip_estimate.forecast_left(
            self._estimate, known=self._estimate_known
        )
        self._emit_time_left()
        # Before anything spawns, on this thread (never the GUI's): a rip whose
        # output folder cannot be written (0.7.119), or clearly has too little
        # room (C10), is refused with a sentence naming the folder. Writability
        # first: free space on a folder we cannot write to is not the problem.
        refusal = self._write_refusal() or self._space_refusal()
        if refusal:
            self.error.emit(refusal)
            self.finished.emit(False, "")
            return
        # Held until the rip ends: cyanrip runs IN this folder, so it goes on
        # writing there wherever somebody moves it to (TASKS R436).
        self._output_watch = FolderWatch(self._params.output_dir)
        # *Stop this track*'s file, in the system's temporary folder, never the
        # rips folder (its path lands in cyanrip's signed log, R392). A rip goes
        # on without it; the live log says why and the control greys out.
        self._stop_file, self._stop_file_problem = stop_track.create_stop_file()
        if self._stop_file_problem:
            self.log_line.emit(f"[stop this track] {self._stop_file_problem}")

        # Stamp the wall-clock start once (album-ETA baseline spans all passes).
        self._started_monotonic = time.monotonic()
        # Real (epoch) start, used to scope log discovery to THIS rip: the output
        # dir is the shared music root, so a rip that fails before writing its own
        # log must not adopt a *previous album's* log sitting in a sibling folder
        # (#20). Every log this rip writes is newer than this instant.
        self._rip_started_at = time.time()

        auto_ladder = self._params.read_speed_mode == "auto_ladder"
        if auto_ladder:
            self._speed_lock = lock_at_start(self._params.drive_obeys_speed)
        # Dynamic secure-rerip: rip the FIRST pass fast (no `-Z`) and secure only
        # the tracks that don't match AccurateRip afterwards (below). Only active
        # when the user both enabled it AND set a `-Z` level to use for the
        # targeted re-rip.
        dynamic_secure = (
            self._params.secure_rerip_dynamic and self._params.secure_rerip_matches > 0
        )
        # Record the secure-re-rip mode up front for the report (see
        # secure_rerip_report). Uniform mode applies `-Z` to every track on every
        # pass, so it's "engaged" the moment it starts; dynamic mode's engagement
        # is decided later (only if some track needs the targeted re-rip).
        if dynamic_secure:
            self._secure_rerip_mode = "dynamic"
        elif self._params.secure_rerip_matches > 0:
            self._secure_rerip_mode = "uniform"
            self._secure_rerip_engaged = True
        else:
            self._secure_rerip_mode = "off"
        # Starting rung: the ladder starts at the drive's max (0); a fixed mode
        # uses the configured speed for its single pass.
        speed = 0 if auto_ladder else self._params.read_speed
        # Pass 1's `-Z`: none in dynamic mode (fast single read — securing is done
        # selectively afterwards); otherwise the configured value on every track.
        secure_rerip = 0 if dynamic_secure else self._params.secure_rerip_matches
        # The album pass's -Z reads get the securing pass's time limit (the owner,
        # 2026-12-16: "Same limit on the album pass"). Computed once; each pass
        # sends it only while it reads with -Z, since cyanrip refuses the limit
        # without -Z and the ladder can change -Z between passes.
        album_time_limit = self._album_pass_time_limit()
        if album_time_limit is not None and secure_rerip > 0:
            self.log_line.emit(
                f"[plan]   each track's -Z re-reads stop starting after "
                f"{album_time_limit} s (5x the longest track's length), where the "
                "ripper build takes a time limit"
            )

        success = False
        log_path_str = ""
        parsed_log: object | None = None
        # The logs the passes so far wrote, by content. A pass that fails before
        # cyanrip opens its log leaves the previous pass's log on disk, and the
        # ladder must not judge it by that one (see `judge_step_down`).
        logs_seen: set[str] = set()
        log_is_this_passes = False
        # What the pass before was asked for and how fast its tracks were read,
        # which this one is held against.
        speeds_before: dict[int, float] = {}
        speed_before = 0
        attempt = 0
        while True:
            attempt += 1
            # Whether THIS pass's log is its own: reset every pass, so a cancel
            # that leaves the loop before judging its log never inherits the
            # previous pass's answer (the securing pass's gate reads it after).
            log_is_this_passes = False
            # Remember this pass's speed so ETA samples are tagged with it.
            # (`_rip_once` resets the per-pass progress state itself — it is the
            # single writer of the pass phase; see its docstring.)
            self._current_read_speed = speed
            outcome = self._rip_once(
                read_speed=speed,
                secure_rerip_matches=secure_rerip,
                only_tracks=self._params.only_tracks,
                pass_kind=_PASS_ALBUM,
                reread_time_limit_s=album_time_limit if secure_rerip > 0 else None,
                # The person's Replace on the first pass; a ladder retry reads
                # into the folder the pass before it wrote (a step needs that
                # pass's own finished log), so it is our own re-read.
                overwrite_existing=overwrite_on_album_pass(
                    consented=self._params.overwrite_existing, attempt=attempt
                ),
            )
            if outcome is None:
                # A hard start/stream error already emitted `error`; stop here.
                self._ripper_ending = read_ending(self._album_record)
                self._isrc_reading = read_isrcs(self._album_record)
                self._album_record_embedded = read_embedded(
                    self._album_record, describes=DESCRIBES_ALBUM
                )
                self.finished.emit(False, "")
                return
            success, log_path_str = outcome
            if self._cancelled:
                break
            parsed_log = self._parse_log(log_path_str)
            fingerprint = _log_fingerprint(log_path_str)
            log_is_this_passes = (
                fingerprint is not None and fingerprint not in logs_seen
            )
            if fingerprint is not None:
                logs_seen.add(fingerprint)
            # Whether this pass's log shows unrecoverable read errors — the ONLY
            # signal that triggers a step-down (below), and only on a pass that
            # finished.
            had_read_errors = read_errors_present(parsed_log)
            # Read instability: tracks whose secure re-read (-Z) never converged.
            # These do NOT trigger the whole-disc step-down (escalation below keys
            # ONLY on `had_read_errors` — cyanrip's whole-disc error count stays 0
            # here). Instead they're handled AFTER the loop by the per-track
            # auto-fix (re-rip the track alone with a harder -Z; see
            # `_auto_fix_unstable_tracks`), and whatever it can't rescue is flagged
            # via the report's `unstable_tracks`.
            self._last_unstable_tracks = unstable_tracks(parsed_log)
            # May the next pass be asked for a slower speed, and did this one slow
            # down (`read_speed_lock`)? Pass 1 always runs at max (no `-S`), so a
            # drive or a build that cannot take a speed is known before one is sent
            # (real-hardware finding, 2026-07-01). A closed lock is never reopened:
            # the next pass sends no speed, and its log would read as free to ask.
            slowed: bool | None = None
            if not self._speed_lock.locked:
                self._speed_lock = judge_speed_lock(
                    parsed_log,
                    asked_speed=speed,
                    before=speeds_before,
                    asked_before=speed_before,
                    drive_obeys=self._params.drive_obeys_speed,
                )
                slowed = self._speed_lock.slowed
            speeds_now = clean_track_speeds(parsed_log)
            speeds_before, speed_before = speeds_now, speed
            # "Clean" means the pass completed (exit 0) and read without
            # unrecoverable errors. It deliberately does NOT fold in read
            # instability: an unstable track is handled separately (auto-fix, then
            # flagged via the report's `unstable_tracks`), so `unresolved` is
            # computed from the POST-auto-fix unstable set — otherwise a track the
            # auto-fix rescued would still read as unresolved. A hard failure
            # (non-zero exit) is NOT clean even if its log shows no read-error line
            # (review-confirmed bug).
            clean = success and not had_read_errors
            self._speed_attempts.append(
                SpeedAttempt(
                    attempt,
                    speed,
                    secure_rerip,
                    clean=clean,
                    measured_x=(
                        round(statistics.median(speeds_now.values()), 2)
                        if speeds_now
                        else None
                    ),
                    slowed=slowed,
                    speed_lock=self._speed_lock.reason,
                )
            )
            # Escalate only in auto_ladder mode, only on a pass that FINISHED with
            # unrecoverable read errors, and only while the ladder + hard cap
            # allow. NOT keyed on `success`: cyanrip exits 1 whenever the drive
            # failed a read, so a gate on exit 0 ended the ladder on the one pass
            # it exists for (the fork's round 30 lap 9 S27). `judge_step_down` is
            # the one predicate; it reads completion from the log, refuses a
            # cancel, a kill, an encoder failure and a log this pass did not
            # write, and leaves instability and `.20`'s skips to the per-track
            # handling below.
            if not auto_ladder or attempt >= MAX_ATTEMPTS:
                break
            verdict = judge_step_down(
                parsed_log,
                exit_code=self._ripper_exit_code,
                stopped_by_us=self._we_stopped_ripper(),
                log_is_this_passes=log_is_this_passes,
                only_tracks=self._params.only_tracks,
                disc_track_total=self._params.disc_track_total,
            )
            if not verdict.warranted:
                # Said in the app log, so a returned report shows why a pass that
                # read badly did not step (the line the fork found missing).
                log.info(
                    "read-speed ladder: no step after pass %d: %s",
                    attempt,
                    verdict.reason,
                )
                break
            step = next_step(
                current_speed=speed,
                current_secure_rerip=secure_rerip,
                speed_locked=self._speed_lock.locked,
                lock_reason=self._speed_lock.reason,
                slowest=slowest_taken(self._speed_attempts),
                # The user's -Z is the ceiling when they set one — the ladder never
                # escalates beyond the number they picked. When they left it at 0
                # (no secure re-rip requested), the read-error recovery still needs
                # SOME -Z to try, so it falls back to the small internal bound
                # (MAX_SECURE_REREP), CAPPED at what their -r lets converge: a -Z
                # the -r ceiling cannot satisfy reads every track -r times and
                # verifies none of them. One function for this and the auto-fix.
                max_secure_rerip=recovery_secure_rerip_ceiling(
                    secure_rerip_matches=self._params.secure_rerip_matches,
                    max_retries=self._params.max_retries,
                ),
            )
            if step is None:
                # Floor + -Z exhausted — stop and leave the disc FLAGGED
                # (unresolved in the report). Quality never went DOWN.
                log.warning("read-speed ladder exhausted; disc still has read errors")
                break
            speed, secure_rerip = step.speed, step.secure_rerip_matches
            self.status.emit(f"Read errors — {step.reason}…")
            ladder_line = f"[read-speed ladder] {verdict.reason}; {step.reason}"
            log.info("%s", ladder_line)
            self.log_line.emit(ladder_line)

        # The securing pass: re-read just the track(s) that need it, alone, into a
        # temp dir (the album's log and cue stay intact; only a better FLAC is
        # copied in). Which tracks, and why, is `securing_pass.plan_securing_pass`.
        #
        # It runs after a clean exit 0, as it always did, and now also after an
        # exit 1 whose log shows the pass FINISHED (ruling C1, KDD-41): cyanrip
        # exits 1 whenever the drive failed a read, so keying it on exit 0 alone
        # skipped the pass whose tracks most need a second read. The gate is
        # `why_no_securing_pass`, asked HERE, where the pass starts, and not
        # earlier: a cancel that lands after it is still caught by `_rip_once`'s
        # startup-window check. The album pass's exit status stays in
        # `_ripper_exit_code`; the securing pass's goes to its own field
        # (`_rip_once`), so the report never states one pass's code as the other's.
        refusal = why_no_securing_pass(
            parsed_log,
            exit_code=self._ripper_exit_code,
            stopped_by_us=self._we_stopped_ripper(),
            log_is_this_passes=log_is_this_passes,
            only_tracks=self._params.only_tracks,
            disc_track_total=self._params.disc_track_total,
        )
        self._run_securing_pass(
            self._without_stopped_tracks(
                plan_securing_pass(
                    parsed_log,
                    refusal=refusal,
                    dynamic=dynamic_secure,
                    auto_ladder=auto_ladder,
                    secure_rerip_matches=self._params.secure_rerip_matches,
                    max_retries=self._params.max_retries,
                    include_offset_variant=self._params.rerip_offset_variant,
                    unstable=self._last_unstable_tracks,
                    second_read_without_accuraterip=(
                        self._params.second_read_without_accuraterip
                    ),
                ),
                parsed_log,
            ),
            parsed_log,
            log_path_str,
        )
        # Archival Exact's album pass read every track with -Z, so no securing
        # pass looks at a track whose reads CONVERGED on a value AccurateRip
        # rejects (the 2026-10-21 track 3, `3D8FCF0C` kept after the verified
        # `59D352DD` was read first). The chase runs there too (TASKS R7's open
        # item, round 39), behind the same gate as the securing pass.
        if self._secure_rerip_mode == "uniform" and not refusal:
            self._chase_after_album_pass(parsed_log, log_path_str)

        # Ask the RIPPER whether the log it wrote still matches its own checksum.
        # Deliberately the LAST thing before finishing: every step that could touch
        # that file (the speed ladder, the auto-fix and its addendum) has run, so a
        # pass here is a statement about the artifact the user keeps.
        #
        # An INDEPENDENT witness — not our file, not our checksum, not our checking
        # code — which is the whole point (round 7 lap 10, J3). Our own footer check
        # reported "the log matches its own SHA-256 footer" on a rip that shipped a
        # cyanrip log cyanrip itself would reject.
        #
        # Runs HERE, on the worker thread, because it spawns a container exec. The
        # report's audit check reads the recorded verdict instead of probing, so no
        # subprocess ever lands in a GUI slot.
        #
        # FIRST, THOUGH: make sure the ripper has finished WRITING that file.
        #
        # On a cancel we stop reading its output at the cancel flag rather than at
        # EOF, and the process we signalled is the host-side Distrobox wrapper —
        # not the in-container reader that writes this log. So the wrapper's exit
        # is not evidence the log is finished, and reading it here caught it
        # mid-write on the 2026-09-09 rig run: we published `verdict "failed"`,
        # `health_status: null` and an EAC log reading "Conclusive status report :
        # absent" at 22:02:08.9, and the ripper wrote a valid footer, a health line
        # and a six-line end-of-rip summary at 22:02:15. One race, three false
        # statements in the record the user keeps. See `ripper_log_settle`.
        #
        # Placed before BOTH readers on purpose — the verification below and the
        # GUI's own parse, which `finished` triggers — because fixing it at either
        # reader would leave the other one reading a half-written file.
        settle = self._await_ripper_log(log_path_str)
        self._verify_ripper_log(log_path_str, writer_finished=settle.is_settled)
        # cyanrip's own record of how the album pass ended (W6), read HERE, on the
        # worker thread and after the log wait, the last moment before `finished`.
        # On a cancel the in-container ripper may write it later still; then it
        # reads "absent", which is "not determined", never "not interrupted".
        self._ripper_ending = read_ending(self._album_record)
        self._isrc_reading = read_isrcs(self._album_record)
        self._album_record_embedded = read_embedded(
            self._album_record, describes=DESCRIBES_ALBUM
        )

        if success:
            # Peg both bars at 100% so a finished rip never leaves the
            # overall bar short of full (the post-rip AccurateRip phase
            # has no reliable percentage of its own).
            self.progress.emit(100.0, 100.0)
        # `success` is the last ALBUM pass's exit 0, unchanged by the ladder fix
        # and by the securing pass: the window's outcome ("failed"), status line
        # and report read it as the ripper's own verdict on the album, and a
        # ladder that ends on a pass the drive could not read cleanly reports that
        # pass as cyanrip did. Whether exit 1 over a finished rip should read as
        # failed is the fork's open round 30 lap 9 S13 and the maintainer's
        # verdict, so it is not ours to soften here.
        self.finished.emit(success, log_path_str)

    def _await_ripper_log(self, log_path_str: str) -> LogSettle:
        """Wait, bounded, for the ripper to finish writing ``log_path_str``.

        Free on the normal path: a rip whose output we read to EOF already has its
        footer, so this is one file read. The wait only elapses after a cancel,
        where the in-container reader outlives the wrapper we signalled.

        The budget is derived, not chosen. The cancel's own SIGTERM reaches the
        in-container reader through the wrapper, which signs its log once the
        read in hand returns (TASKS R357: N3's cancelled log of 2026-12-13, after
        reads of up to 81 s); the GUI's rescue then waits for it
        (``cancel_rescue.RESCUE_READ_WAIT_S``) and signals only a reader still
        holding the drive after that, one the cancel never reached. So the wait
        must outlast the rescue's countdown
        (``drive_control.FORCE_STOP_COUNTDOWN_S``) and its wait, then the read in
        hand when the rescue's SIGTERM arrives (cyanrip acts on it only once that read
        returns, so ``drive_control.READER_TERM_GRACE_S``, twice the longest read
        filed), plus the flush allowance ``_RIPPER_EXIT_GRACE_S`` already budgets
        for cyanrip closing the FLAC it was writing. Measured on the run that
        produced this method: rescue at +4.9 s, footer at +6.6 s, on a disc that
        read quickly. The read in hand joined the budget after the 2026-10-04 run,
        whose damaged disc took 54 s over one read: the countdown plus the flush
        gives up at +20 s, before a reader in such a read can write a footer, and
        the log is then archived as unsigned. It polls, so a quick disc still
        costs seconds.

        Interruptible: ``abandon_log_wait`` sets an event this polls, so window
        close is not held up by it. That is a real interrupt rather than a flag the
        blocked call never reads — the requirement `CLAUDE.md` puts on any
        ``cancel()``.
        """
        if not log_path_str:
            return LogSettle(
                NOT_SETTLED,
                "this rip produced no ripper log, so there was nothing to wait for",
            )
        # `_cancelled` is the discriminator because it is the ONLY path that
        # reaches here having stopped reading before EOF — the read loop's other
        # early exit (a stream error) returns before any verification. Read to
        # EOF means the writer closed its stdout, which it does at exit.
        writer_exit_observed = not self._cancelled
        if writer_exit_observed:
            deadline = 0.0
        else:
            deadline = cancelled_log_wait_s()
            self.log_line.emit(
                "[verify] the rip was cancelled, so the ripper may still be "
                "writing its log. Waiting up to "
                f"{deadline:.0f}s for it to finish before checking it — reading it "
                "now would archive a complete log as unsigned."
            )
        settle = await_ripper_log_settled(
            log_path_str,
            deadline_s=deadline,
            should_abandon=event_abandoner(self._abandon_log_wait),
        )
        if not settle.is_settled:
            # Surfaced, not merely captured: the reason is what tells a reader why
            # the verdict below is `not_determined` rather than a pass or a fail.
            self.log_line.emit(f"[verify] {settle.reason}")
            log.warning("ripper log never settled: %s", settle.reason)
        elif settle.waited_s:
            self.log_line.emit(f"[verify] {settle.reason}")
        return settle

    @Slot()
    def abandon_log_wait(self) -> None:
        """Stop waiting for the ripper's log footer — safe from the GUI thread.

        Called from the window's shutdown path, where the in-container reader is
        about to be killed synchronously anyway: there is no footer coming, and
        holding teardown for a deadline that cannot be met is the frozen-window
        bug. Setting an ``Event`` is thread-safe and the wait polls it, so this
        interrupts a real block rather than promising to.
        """
        self._abandon_log_wait.set()

    def _verify_ripper_log(
        self, log_path_str: str, *, writer_finished: bool = True
    ) -> None:
        """Record the ripper's verdict on its own log. Best-effort; never raises.

        ``writer_finished`` is forwarded, never re-derived: an absent footer means
        opposite things depending on it, and a second opinion about it here is a
        second thing to drift.
        """
        if not log_path_str:
            return
        try:
            verification = self._backend.verify_log(
                log_path_str, writer_finished=writer_finished
            )
        except Exception as exc:  # noqa: BLE001 — a probe must not cost a finished rip
            log.exception("ripper log verification raised")
            diagnostics.exception(
                "ripper.log_verify_failed",
                "could not ask the ripper to verify its own log; the rip itself is "
                "unaffected, but this rip carries no independent check of that log",
                exc,
            )
            return
        self._ripper_log_verification = verification
        if verification.is_verified:
            self.log_line.emit(f"[verify] {verification.detail}")
            return
        # Both remaining states are surfaced, not just the negative: a
        # `not_determined` that says nothing is the "capture without surfacing"
        # bug, and it is the state a user on a stock build will actually hit.
        self.log_line.emit(f"[verify] {verification.detail}")
        if verification.verdict == RIPPER_LOG_FAILED:
            diagnostics.error(
                "ripper.log_verify_failed",
                verification.detail,
                argv=verification.argv,
                exit_code=verification.exit_code,
                detail=verification.output,
            )
        else:
            log.info("ripper log not verified: %s", verification.detail)

    @property
    def ripper_log_verification(self) -> LogVerification | None:
        """The ripper's verdict on its own log, or ``None`` if never attempted.

        ``None`` is a third state and is reported as such: a rip that never reached
        the verification step (cancelled before a log existed) is not a rip whose
        log failed.
        """
        return self._ripper_log_verification

    def _album_pass_time_limit(self) -> int | None:
        """The album pass's ``-Z`` time limit, or None (TASKS R49, 2026-12-16).

        Rule 2 with what the album pass knows: 5 x the longest track it reads,
        from the scanned TOC (``securing_time_limit.album_pass_time_limit``); None
        without every length, as before. The backend sends it only to a build
        whose contract lists the option.
        """
        seconds = self._params.disc_track_seconds
        tracks = self._params.only_tracks or tuple(range(1, len(seconds) + 1))
        return album_pass_time_limit(tracks, seconds)

    def _rip_once(
        self,
        *,
        read_speed: int,
        secure_rerip_matches: int,
        output_dir: Path | None = None,
        only_tracks: tuple[int, ...] = (),
        pass_kind: str = _PASS_ALBUM,
        verified_reread: bool = False,
        reread_time_limit_s: int | None = None,
        overwrite_existing: bool = False,
    ) -> tuple[bool, str] | None:
        """Run ONE rip pass at the given speed/``-Z``; stream its output.

        Returns ``(success, log_path_str)`` for a completed pass, or None on a
        hard start/stream error (having already emitted ``error``) so the caller
        stops the whole rip. Emits log/progress/status/current_track exactly as
        the single-pass rip always did.

        ``output_dir`` overrides where the rip writes (defaults to the params'
        dir); ``only_tracks`` re-rips just those tracks (cyanrip ``-l``). Both are
        used by the per-track auto-fix, which re-rips an unstable track into a
        temp dir so the album's whole-disc log/cue are left intact.

        ``pass_kind`` is the caller DECLARING what this invocation is —
        ``_PASS_ALBUM`` for a whole-disc pass (or a ladder retry of one),
        ``_PASS_REFIX`` for the post-rip securing re-rip. The progress bar, the
        status wording and the ETA model all key off it, and it is a parameter
        rather than something inferred from the numbers for the reason spelled out
        at ``_PASS_ALBUM``: every heuristic that could tell the two apart is
        downstream of the very display we are trying to fix.

        **This method is the single writer of the pass-phase state.** It resets the
        per-pass progress bookkeeping itself (callers used to do it just before
        calling in), so a new call site cannot start a pass that never declared
        what kind it is — it would simply inherit the previous pass's model, which
        is precisely the bug.

        ``verified_reread`` marks a ``_PASS_REFIX`` read that is one read of the
        verified-read chase (TASKS R7), not the securing pass: it is shown like
        the securing pass, but its exit status and ``-j`` record are not that
        pass's, so it writes neither of the securing pass's fields.

        ``reread_time_limit_s`` is the pass's ``-Z`` time budget: the securing
        pass's (round 39, `securing_time_limit.securing_pass_time_limit`) or, from
        2026-12-16, the album pass's (`album_pass_time_limit`), handed to the
        backend, which range-checks it and sends it only to a build that lists the
        option.

        ``overwrite_existing`` is the caller's consent to replace files already in
        the folder this pass writes: the person's Replace on the first album pass,
        and our own re-read after it (round 44 lap 4 S10). Every pass asks for the
        tray lock (``--lock-tray``, R223); the backend sends each only to a build
        that lists it.
        """
        self._reset_pass_progress(kind=pass_kind, tracks=tuple(only_tracks))
        self._pass_matches = secure_rerip_matches
        # An error the securing pass hits says so: the window keeps the last error
        # as the reason a FAILED rip failed, and since ruling C1 a failed album
        # pass can be followed by a securing pass.
        said_by = "the securing pass: " if pass_kind == _PASS_REFIX else ""
        if verified_reread:
            said_by = "the verified re-read: "
        securing = pass_kind == _PASS_REFIX and not verified_reread
        out_dir = output_dir or self._params.output_dir
        # Only the MAIN rip passes snapshot an incremental report — never the
        # throwaway auto-fix temp rip (output_dir set). See _write_incremental_report.
        incremental = output_dir is None
        try:
            self._handle = self._backend.rip(
                drive=self._params.drive,
                release_id=self._params.release_id,
                output_dir=out_dir,
                track_template=self._params.track_template,
                unknown=self._params.unknown,
                cover_art=self._params.cover_art,
                max_retries=self._params.max_retries,
                secure_rerip_matches=secure_rerip_matches,
                force_overread=self._params.force_overread,
                prefer_disc_isrc=self._params.prefer_disc_isrc,
                read_offset_override=self._params.read_offset_override,
                metadata=self._params.metadata,
                disc_track_total=self._params.disc_track_total,
                read_speed=read_speed,
                only_tracks=only_tracks,
                reread_time_limit_s=reread_time_limit_s,
                # `.31`'s rule on EVERY -Z pass, album or securing, never without
                # -Z (`reread_until_accuraterip_args.py` says why, and why 2).
                reread_until_accuraterip=confidence_for_pass(secure_rerip_matches),
                overwrite_existing=overwrite_existing,
                # EAC's tray lock on every pass of an app rip (R223, `.37`).
                lock_tray=True,
                # The rip's one stop file, on every pass, so *Stop this track*
                # reaches whichever pass is reading (`stop_track.py`).
                stop_track_file=str(self._stop_file) if self._stop_file else "",
            )
            # Snapshot the command line as soon as we have a handle, BEFORE the
            # read loop — so a rip that dies in its first second still carries
            # the argv that caused it. `getattr` because a backend stand-in may
            # not expose it; an absent argv stays empty rather than raising here,
            # since failing to record diagnostics must never fail the rip.
            self._ripper_argv = tuple(getattr(self._handle, "argv", ()) or ())
            # Whether this pass took the rip's stop file, read off that argv.
            self._say_stop_track_ready()
            # Keep the FIRST pass's argv as well as the latest.
            #
            # A rip can spawn the ripper more than once — a speed-ladder retry, or
            # (dynamic secure-rerip) a whole-disc pass followed by a targeted
            # `-Z N -l <tracks>` pass over just the tracks AccurateRip did not
            # verify. Only the first pass writes the whole-disc log, so its
            # `Invoked as:` line is the only one the argv-agreement check can
            # compare against. Overwriting this on every pass is what made that
            # check report the auto-fix pass's `-Z`/`-l` as arguments something
            # had injected in transit (real-hardware false alarm, 2026-08-03).
            if not self._ripper_argv_first_pass:
                self._ripper_argv_first_pass = self._ripper_argv
            # The securing pass ran from here on: its process exists. Its exit
            # status, `None` until reaped, is only meaningful beside this.
            if securing:
                self._securing_pass_started = True
            # Where this pass's `-j` record goes, read off the argv as spawned and
            # the directory it ran in. An album pass's stays where cyanrip wrote
            # it, in the rips root, and is named for the bundle below. The
            # securing pass runs in a temp folder deleted afterwards, so its
            # record is only REMEMBERED here; `_keep_securing_pass_record` copies
            # it into the rips root before that folder goes (TASKS R9).
            record = diagnostics_record.record_path_from_argv(
                self._ripper_argv, out_dir
            )
            if securing:
                self._securing_record_source = record
            if incremental:
                # The LAST album pass's record is the one whose ending the rip's
                # status describes (W6); None when its argv named no record.
                self._album_record = record
            if (
                incremental
                and record is not None
                and record not in self._diagnostics_records
            ):
                self._diagnostics_records.append(record)
        except RipError as exc:
            log.exception("rip failed to start")
            # RECORD IT with the argv. A rip that never started produces no ripper
            # log and no stdout, so this exception is the *entire* evidence — and it
            # went only to a traceback in a file that is INFO-only by default plus a
            # one-line signal. It now lands in the enumerated diagnostics too, which
            # the report carries whether or not anyone reads the text log.
            diagnostics.exception(
                "ripper.nonzero_exit",
                f"the ripper could not be started: {exc}",
                exc,
                tool="cyanrip",
                argv=self._ripper_argv,
                where="workers.rip_worker.RipWorker._run_rip",
            )
            self.error.emit(f"{said_by}{exc}")
            return None
        except Exception as exc:  # noqa: BLE001 — last-resort guard
            log.exception("unexpected error starting rip")
            diagnostics.exception(
                "internal.unexpected_exception",
                f"an unexpected error stopped the rip before it started: {exc}",
                exc,
                tool="cyanrip",
                argv=self._ripper_argv,
                where="workers.rip_worker.RipWorker._run_rip",
            )
            self.error.emit(f"{said_by}unexpected error: {exc}")
            return None

        # Close the startup-window cancel race: if cancel() arrived while
        # backend.rip() was still spawning the subprocess — before _handle was
        # assigned — it could only flip the flag (it found _handle is None).
        # Now that we hold the handle, honour the pending cancel by stopping the
        # subprocess; otherwise the loop below would break on the flag but
        # self._handle.wait() would block on a still-running rip ("Cancel did
        # nothing" until the 5s force-stop backstop fired).
        if self._cancelled:
            self._signal_stop("cancel arrived during the startup window")

        # Stream output. Iteration ends when the ripper closes its stdout
        # (i.e. exits) or when cancel() flips the flag.
        try:
            # A run of redraws never spans two passes: write the last pass's here,
            # so this pass's first line is not counted into it.
            self._flush_redraw_run()
            # Held as an explicit iterator, not just a `for` target, so the cancel
            # branch below can pull the ripper's last words off the pipe.
            lines = iter(self._handle.log_lines())
            for line in lines:
                # SCREENED ONCE, HERE: what a person sees and what the report keeps.
                # Parsing below still reads the raw `line`, so what the program
                # concludes is exactly what the ripper wrote.
                shown = self._screen(line)
                if self._cancelled:
                    # KEEP THIS LINE, THEN LEAVE. It was already read off the pipe
                    # by the iterator above, and it is the ripper's FIRST output
                    # after our signal — i.e. its answer to being cancelled. The
                    # old `break` discarded it, silently, every single time: the
                    # one line most worth having was the one line guaranteed to be
                    # dropped. Measured, not reasoned — a stand-in ripper's
                    # "Trying to quit" was handed to this loop and was absent from
                    # `captured_stdout` (`docs/testing.md` §5.ay), which is how a
                    # handshake round came to conclude the ripper's signal handler
                    # had never run.
                    #
                    # Retained WITHOUT the redraw thinning the rest of the loop
                    # applies, deliberately: at a cancel, even a bare progress
                    # redraw is the diagnostic — it says how far the rip had got
                    # when the user stopped it. One line, and the buffer is
                    # head+tail bounded anyway.
                    self._retain_stdout_line(shown)
                    self._retain_last_words(lines, line)
                    break
                # `_progress_for` gives the bar's values for this line AND updates
                # `_current_track` as a side effect, so call it once up front. It
                # does NOT say whether the line is a redraw: an outcome line moves
                # the bar too, and is the line a report most needs.
                prog = self._progress_for(line)
                # Retain the stream (see `_stdout_lines`): every line, except that
                # a run of redraws is thinned to its first and last line and a
                # count. Bounded head + tail, so a runaway ripper cannot grow this.
                is_redraw = self._capture_line(line, shown)
                # Forward the line to the GUI's log pane — but RATE-LIMIT the
                # high-frequency progress redraws. Appending to the log widget
                # (text layout + repaint) is the expensive per-tick work; at
                # cyanrip's redraw rate it floods the event loop and starves
                # repaints, so the window goes black when overlapped (real-user
                # report, 2026-06-27). The bar/status/track signals below are
                # cheap and stay unthrottled, so the progress bar still moves
                # smoothly even when the log pane updates only ~10×/second.
                now = time.monotonic()
                if is_redraw:
                    # Strip cyanrip's own trailing "ETA - …" so the log pane
                    # never shows an ETA that contradicts our smoothed album
                    # ETA in the status line (real-user report). Detection
                    # below still uses the raw `line`.
                    forwarded = _CYANRIP_ETA_CLAUSE.sub("", shown)
                    if now - self._last_progress_emit >= _PROGRESS_MIN_INTERVAL_S:
                        self._last_progress_emit = now
                        self.log_line.emit(forwarded)
                    # Persist the run to log.txt as it happens (DEBUG-gated: the
                    # bug-report setting), so a freeze or force-kill still leaves
                    # where the drive stopped on disk. Collapsed, and counted:
                    # first line, a checkpoint every 10 s, last line (R14). As the
                    # ripper wrote it, not as the pane shows it: the ETA strip also
                    # takes the redraw's error count, which the ripper's own log
                    # does not carry and a run's last line is where it matters.
                    for kept in self._logged_run.note(shown, now):
                        log.debug("cyanrip │ %s", kept)
                else:
                    self._flush_logged_run()
                    self.log_line.emit(shown)
                    log.debug("cyanrip │ %s", shown)
                # Watch for the "no online metadata" abort so the GUI can heal
                # by re-ripping as unknown (only worth it if this rip wasn't
                # already unknown). Inert pre-cyanrip seam — cyanrip runs -N and
                # never emits these markers. Detection runs on EVERY line.
                if not self._params.unknown and any(
                    m in line for m in _NO_METADATA_MARKERS
                ):
                    self._needs_unknown_retry = True
                # The ripper's OWN error text, kept as the hint when we have
                # nothing better. cyanrip said "Invalid track number 17, list
                # has 16 tracks!" and the user was shown "Rip failed." — the
                # tool had already diagnosed it and we threw the diagnosis away
                # (rig, 2026-08-02). CLAUDE.md requires capturing a dependency's
                # error output rather than swallowing it; this is that, on the
                # path the user actually reads.
                #
                # `if not self._failure_hint` so the specific, actionable hints
                # below always outrank a raw line: first error wins, and a
                # tailored message beats a verbatim one.
                # The secure re-read's own verdict is IN the fork's published
                # message inventory, so the matcher built from that inventory
                # matches it — but "cyanrip publishes this string" and "cyanrip
                # failed" are different claims, and `RIPPER_ERROR_RE` can only
                # ever answer the first. `Done; (no matches found, but hit repeat limit
                # of 3)`, or the fork's proposed `Done; (repeat limit of 3 reads
                # reached; …)` (the predicate reads both), is a track that did not
                # converge: a fact about the DISC, already parsed, already rendered as
                # read stability, and already carried in the report. Grading it as a
                # fatal made the 2026-09-03 bundle report `errors: 13 / worst: error`
                # for a rip that finished `Ripping errors: 0` with all 14 tracks
                # written.
                #
                # Recorded rather than dropped: a deliberate reclassify is not a
                # licence to lose the line, and a silent drop reads as
                # completeness. The predicate lives in the parser that owns the
                # fact (`cyanrip_log.secure_rerip_verdict_converged`) so this
                # cannot become a second, drifting opinion about the same sentence.
                #
                # **Graded by which way it went (2026-09-28, the round-28 Full
                # run).** Every verdict used to be filed at `info`, converged or
                # not, and none named its track — so that run's diagnostics file
                # read `warnings: 1 … worst: warning` with its one warning a
                # deliberate negative test, while four verdicts that hit the repeat
                # limit sat at `info` among thirteen that converged. A track
                # whose reads did not converge is a real degradation of the rip's
                # evidence (the module's own definition of WARNING: "something
                # degraded … the rip may be fine"); a converged one is not. Not
                # ERROR, for the reason above: it is a fact about the disc, and
                # the rip finished.
                converged = cyanrip_log.secure_rerip_verdict_converged(line)
                if converged is not None:
                    # A stop on request (`.39` rebuilt, S5) is the person's
                    # choice, not a degradation the rip suffered: info.
                    asked = stop_track.stop_said(line, 1) is not None
                    grade = (
                        diagnostics.info if converged or asked else diagnostics.warning
                    )
                    grade(
                        "ripper.secure_rerip_verdict",
                        line.strip(),
                        tool="cyanrip",
                        where="workers.rip_worker.RipWorker._run_rip",
                        # WHICH track. cyanrip prints the verdict at the end of
                        # the track's repeat loop, after that track's own
                        # "Ripping (and encoding) track N, progress" lines and
                        # before its block opens — so the track the progress
                        # lines last named IS the track the verdict is about.
                        # That is the parser's buffering rule seen from the
                        # stream: it holds the verdict for the block that opens
                        # next, which is the same track. `0` means no progress
                        # line has named a track in this pass, and then we say
                        # nothing (disc-level) rather than guess one.
                        track=self._current_track or None,
                    )
                # The same predicate the parser applies to a finished log
                # (`cyanrip_log.is_ripper_error_line`), so a line is a fatal on
                # both paths or on neither.
                elif cyanrip_log.is_ripper_error_line(line):
                    # The hint is SHOWN (the status line, the failure banner) and
                    # stored (the report's `failure_hint`), so it is the screened
                    # line, `shown`, as the log pane's is; the predicates above
                    # still read the raw `line`. Taken raw, a control character in
                    # the sentence (a disc's CD-TEXT in a folder name) reached the
                    # status line as an invisible byte while the pane showed its
                    # escape (TASKS R332, `tests/test_ripper_sentence_reaches_the_user.py`).
                    if not self._failure_hint:
                        self._failure_hint = shown.strip()
                    elif ripper_line_wordings.is_open_failure_cause(line):
                        # `.37`'s cause and next step after a failed open (S20),
                        # in its own words after the line it explains.
                        self._failure_hint = f"{self._failure_hint} — {shown.strip()}"
                    # EVERY matched fatal is recorded, not only the first. The hint is
                    # deliberately "first error wins" because a status label holds one
                    # sentence — but the *report* should carry all of them: a rip that
                    # printed four diagnostics and showed one is three facts short, and
                    # the later ones are often the consequence that explains the first.
                    diagnostics.error(
                        "ripper.fatal_message",
                        shown.strip(),
                        tool="cyanrip",
                        where="workers.rip_worker.RipWorker._run_rip",
                    )
                elif (
                    ripper_line_wordings.kind_of(line)
                    == ripper_line_wordings.KIND_WARNING
                ):
                    # `.37`'s warnings, the rip going on (S29's naming tag, the tray
                    # lock not released): shown with the rip's messages, never fatal.
                    diagnostics.warning(
                        "ripper.warning",
                        shown.strip(),
                        tool="cyanrip",
                        where="workers.rip_worker.RipWorker._run_rip",
                    )
                giveup = _TRACK_GIVEUP_RE.search(line)
                if giveup:
                    track = giveup.group("track")
                    tailored = (
                        f"Track {track} couldn't be read after repeated tries. "
                        "The disc may be scratched or dirty — clean it and try "
                        "again."
                    )
                    # KEEP THE RIPPER'S OWN SENTENCE when we already have one. This
                    # assigned unconditionally, so a verbatim fatal matched *one line
                    # earlier* — by the branch directly above, whose comment says
                    # "first error wins" — was overwritten by this canned advice. The
                    # comment described a rule the code did not implement for this
                    # branch. When both exist the tool's words lead and the advice
                    # follows, so nothing is lost either way.
                    if self._failure_hint:
                        self._failure_hint = f"{self._failure_hint} — {tailored}"
                    else:
                        self._failure_hint = tailored
                # Status text first (covers the pre-track disc scan and
                # the encode/tag sub-phases), then the numeric progress
                # that drives the bar.
                # Prefer the metadata track count (known from __init__, so the
                # label is right from the very first progress line) and fall back
                # to the count parsed from cyanrip's disc banner.
                desc = _describe_activity(
                    line,
                    len(self._track_ms) or self._total_tracks,
                    # The pass DECLARED its kind when it started (`_rip_once`), so
                    # the label follows from the invocation rather than from a
                    # guess about what the numbers mean.
                    securing=self._pass_kind == _PASS_REFIX,
                )
                # Append our own estimate to a progress phase (never cyanrip's
                # per-op ETA as the headline figure — see _album_eta_text /
                # _describe_activity). `prog[1]` is the CURRENT OPERATION's own
                # percentage, which is what the securing pass estimates from;
                # handing it over explicitly keeps that input pinned to this tick.
                # The estimate's figure goes to the progress bar (`time_left`,
                # TASKS R263); only the words that are not the time (a stall, a
                # re-read) stay on the status line, so it is said once.
                if desc is not None and prog is not None:
                    self._album_eta_text(prog[0], prog[1])
                    desc += self._status_tail
                    self._emit_time_left()
                if desc is not None and desc != self._last_status:
                    self._last_status = desc
                    self.status.emit(desc)
                if prog is not None:
                    self.progress.emit(prog[0], prog[1])
                # _progress_for updates _current_track as a side effect when
                # it sees a per-track progress line. Emit once per new track so
                # the GUI can highlight the row the ripper is on.
                if self._current_track and self._current_track != self._emitted_track:
                    self._emitted_track = self._current_track
                    self.current_track.emit(self._current_track)
                # Each time cyanrip finishes a track it emits a "Track N ripped…"
                # line: tell the GUI so it can mark that row done in the live
                # Status column, AND (incremental report snapshot) re-parse the
                # .log into a PARTIAL .platterpus.json beside it. The snapshot
                # closes the last durability gap — a HARD stop (power loss,
                # SIGKILL, an OS crash) that never reaches the GUI's finish handler
                # still leaves the tracks completed so far on disk. A clean
                # cancel/finish is still written by the GUI afterward, superseding
                # these partials.
                finished = cyanrip_log.finished_track(line)
                if finished is not None:
                    self.track_completed.emit(finished[0])
                    if incremental:
                        self._write_incremental_report(out_dir)
                # A stop on request ended a track's reads (`.39` rebuilt, S5 and
                # S7): the window says so in cyanrip's own line.
                stopped = stop_track.stop_said(line, self._current_track)
                if stopped is not None:
                    self._stopped_on_request.add(stopped[0])
                    self.track_stopped_on_request.emit(*stopped)
        except Exception as exc:  # noqa: BLE001 — logged with its trace; the worker must always finish and hand over what it captured
            log.exception("error reading ripper stdout")
            # The stdout we DID capture before the break is the only account of how
            # far the rip got; hand it over rather than letting the traceback stand
            # alone. (`captured_stdout` is already head+elision+tail bounded.)
            diagnostics.exception(
                "internal.unexpected_exception",
                f"reading the ripper's output failed mid-rip: {exc}",
                exc,
                tool="cyanrip",
                argv=self._ripper_argv,
                detail=self.captured_stdout,
                where="workers.rip_worker.RipWorker._run_rip",
            )
            # The subprocess is still running (we broke out of the read loop
            # abnormally, before wait()). Stop it so it doesn't keep holding the
            # drive and contend with a retry — best-effort, non-blocking.
            self._signal_stop("stdout stream error")
            self.error.emit(f"{said_by}rip stream error: {exc}")
            return None
        finally:
            # However the stream ended, the log gets the open run's last line and
            # its count, so the log never stops on a run's middle.
            self._flush_logged_run()

        exit_code = self._reap_ripper()
        # ONE FIELD PER PASS. `_ripper_exit_code` is the album pass's (the last
        # whole-disc or `-l` pass, the one the rip's status describes); the
        # securing pass, which since ruling C1 also follows an album pass that
        # exited 1, has its own, so neither is reported as the other's; and a
        # verified-read chase read has its own again (TASKS R7).
        # The build that ran, read off the handle (`getattr`: a stand-in handle
        # without the attribute reads as "no banner", i.e. not determined).
        build_tag = str(getattr(self._handle, "build_tag", "") or "")
        if verified_reread:
            self._chase_exit_code = exit_code
        elif securing:
            self._securing_pass_exit_code = exit_code
        else:
            self._ripper_exit_code = exit_code
            self._ripper_build_tag = build_tag
        success = (exit_code == 0) and not self._cancelled
        if exit_code not in (0, None) and not self._cancelled:
            # SAY WHO ENDED IT when the exit status can tell us. A ripper that is
            # killed prints no diagnosis of its own, so `_failure_hint` was empty
            # and the user read "no diagnosis was captured" over an exit 137 that
            # WAS the diagnosis (2026-09-24 acceptance run: the ripping container
            # was stopped under a whole-disc rip 95 s in). Appended rather than
            # replacing, so a fatal line the ripper did print still leads.
            # And SAY WHICH KIND OF FAILURE when the build names one: from fork
            # release 36, 74 is the disc or drive and 64 a refused argument, which
            # the status line ignored, so a 74 read exactly like a 1.
            explained = ripper_exit_class.explain_failed_exit(
                exit_code,
                build_tag,
                we_stopped_it=self._we_stopped_ripper(),
                said_quit_notice=bool(notice := self._said_quit_notice()),
                quit_notice=notice or ripper_exit.QUIT_NOTICE,
                overwrite_refused=self._said_overwrite_refusal(),
                shared_name_refused=self._said(
                    ripper_line_wordings.is_shared_name_refusal
                ),
                linked_name_refused=self._said(
                    ripper_line_wordings.is_linked_name_refusal
                ),
            )
            if explained:
                self._failure_hint = (
                    f"{self._failure_hint} — {explained}"
                    if self._failure_hint
                    else explained
                )
            # The ripper's OWN verdict on the rip, with its argv and everything it
            # said. Recorded here rather than left to the GUI: this is the one place
            # that holds all three at once, and the report used to carry the exit code
            # in `outcome` with nothing enumerating it as a problem.
            diagnostics.record_command_failure(
                "ripper.nonzero_exit",
                "cyanrip",
                self._ripper_argv,
                exit_code,
                self.captured_stdout,
                message=(
                    f"{said_by.removesuffix(': ') or 'the album pass'}'s ripper "
                    f"exited {exit_code}"
                    + (f" — {self._failure_hint}" if self._failure_hint else "")
                ),
                where="workers.rip_worker.RipWorker._run_rip",
            )
        elif self._cancelled:
            # A CANCEL KEEPS WHAT THE RIPPER SAID (TASKS R403). Every ripper line
            # goes to the log at DEBUG, so a rip cancelled before cyanrip opened its
            # log left an INFO app log with none of them and no record of the stop.
            rip_failure_evidence.record_cancelled_rip(
                pass_name=said_by.removesuffix(": ") or "the album pass",
                argv=self._ripper_argv,
                exit_code=exit_code,
                output=self.captured_stdout,
                where="workers.rip_worker.RipWorker._rip_once",
            )
        log_path = self._find_log_path(out_dir, since=self._rip_started_at)
        return success, str(log_path) if log_path else ""

    def _retain_last_words(self, lines: Iterator[str], first: str) -> None:
        """Pull the ripper's cancel message off the pipe, if it is already there.

        **Why this is not just "read one more line".** cyanrip's signal handler
        emits ``"\\r\\nTrying to quit\\n"`` in a *single* ``write(2)`` (``.37``'s
        ``Stopping after this read; ...``, 97 bytes, the same way). The leading
        ``\\r\\n`` terminates whatever progress redraw was mid-line, so the first
        line we read after our signal is that **terminator — blank** — and the
        message we actually want is the one after it. Retaining "one more line"
        therefore keeps a bare ``\\r`` and still loses the sentence.

        **Why it cannot block.** We read on only while the line we just took is
        blank. A blank line is itself proof the ripper just completed a write, and
        that write was atomic — 17 bytes (97 on ``.37``), far below ``PIPE_BUF``
        (4096), so a pipe write of that size is indivisible — which means the remainder of it is
        **already sitting in the pipe buffer** and the next read is satisfied
        without waiting on the ripper. A silent ripper produces no blank line and
        so gets no extra read at all: the cancel stays fast, which is the property
        the original `break` was protecting.

        Bounded anyway (``_CANCEL_LAST_WORDS_LINES``), because "cannot block"
        should not be the only thing standing between a cancel and a wedged GUI.
        """
        line = first
        for _ in range(_CANCEL_LAST_WORDS_LINES):
            if line.strip():
                # Not a redraw terminator — we already have real text, stop.
                return
            nxt = next(lines, None)
            if nxt is None:  # the ripper exited; nothing more to take
                return
            self._retain_stdout_line(self._screen(nxt))
            line = nxt

    def _we_stopped_ripper(self) -> bool:
        """Whether THIS rip's ripper was ended by Platterpus — a cancel, or a signal
        this worker sent to the current handle.

        Identity, not a flag, for the reason given at `_sigterm_sent_for`: a rip can
        run the ripper more than once, and a stop sent to an earlier pass says
        nothing about how the current one ended.
        """
        handle = self._handle
        if self._cancelled:
            return True
        return handle is not None and (
            self._sigterm_sent_for is handle or self._escalated_for is handle
        )

    def _said_quit_notice(self) -> str:
        """The ripper's stop notice as its retained output carries it, or "".

        Read from the head AND the tail: the notice is the last thing a signalled
        ripper prints, so on a long rip it is in the tail, past the head's cap.
        Either form (``.35``'s ``Trying to quit``, ``.37``'s ``Stopping after this
        read; ...``), returned as printed so the hint quotes what the person saw.
        """
        for line in (*self._stdout_lines, *self._stdout_tail):
            if ripper_line_wordings.is_quit_notice(line):
                return line.strip()
        return ""

    def _said_overwrite_refusal(self) -> bool:
        """Whether the retained output carries ``.37``'s overwrite refusal (S33)."""
        return any(
            ripper_line_wordings.overwrite_refusal(line) is not None
            for line in (*self._stdout_lines, *self._stdout_tail)
        )

    def _said(self, is_line: Callable[[object], bool]) -> bool:
        """Whether it carries a line that ``is_line`` knows, such as ``.43``'s refusals
        of two tracks with one file."""
        return any(is_line(line) for line in (*self._stdout_lines, *self._stdout_tail))

    def _screen(self, line: str) -> str:
        """One line off the pipe, screened for display and the record, and tallied.

        Called exactly once per line read, so the tally counts each line once. The
        first line that needs screening is logged at WARNING, bounded, so a bug
        report carries what arrived without the log repeating it every line.
        """
        screened = inbound_text.screen_line(line)
        if screened.flagged and not self._inbound.lines_flagged:
            log.warning(
                "ripper output needed screening (control characters, bytes that were "
                "not UTF-8, or an over-long line); first such line, screened: %.300s",
                screened.text,
            )
        self._inbound.add(screened)
        return screened.text

    def _retain_stdout_line(self, line: str) -> None:
        """Keep one line of the ripper's output in the diagnostic record.

        Bounded head + rolling tail, because the head is where the header and the
        early tracks are and the tail is where a dying message is — a head-only
        cap drops precisely the line that explains a failure. Whatever falls out
        of the middle is *counted* into ``_stdout_elided`` and reported by
        ``captured_stdout``, never silently dropped: a silent truncation reads as
        completeness.

        One method rather than two call sites doing it inline, so the cancel path
        (which has its own reason to retain a line) cannot drift from the main
        loop's bookkeeping. It writes any open run of redraws first, so every path
        that retains a line keeps the stream's order.
        """
        self._flush_redraw_run()
        self._store_line(line)

    def _store_line(self, line: str) -> None:
        """Append one line to the bounded head, or to the rolling tail once it is full."""
        if len(self._stdout_lines) < _MAX_STDOUT_LINES:
            self._stdout_lines.append(line)
            return
        self._stdout_tail.append(line)
        if len(self._stdout_tail) > _STDOUT_TAIL_LINES:
            self._stdout_tail.pop(0)
            self._stdout_elided += 1

    def _capture_line(self, line: str, shown: str) -> bool:
        """Keep one line in the capture; True when it was a progress redraw.

        ``line`` is what the ripper wrote, which the predicate reads; ``shown`` is
        its screened form, which the capture keeps. A redraw joins the open run and
        any other line is retained as it is. The caller's log-pane throttle reads
        the answer, so the capture and the throttle cannot disagree about a line.
        """
        if _is_progress_redraw(line):
            self._redraw_run.note(shown)
            return True
        self._retain_stdout_line(shown)
        return False

    def _flush_logged_run(self) -> None:
        """Write the open run's marker and last line to the app log, and end it."""
        for kept in self._logged_run.close():
            log.debug("cyanrip │ %s", kept)

    def _flush_redraw_run(self) -> None:
        """Write the open run of redraws into the capture, thinned, and end it."""
        for kept in self._redraw_run.close():
            self._store_line(kept)

    def _reap_ripper(self) -> int | None:
        """Reap the ripper process, bounded. Returns its exit code, or ``None``.

        **This replaced a bare ``self._handle.wait()``, which was a textbook
        pipe deadlock.** The read loop above does not always run to EOF: on cancel
        it `break`s, and on a stream error it bails out. Either way the ripper's
        stdout pipe stops being drained while the ripper may still be writing to it.
        A pipe holds ~64 KiB; once it is full the child blocks in ``write()``, so it
        never exits, so an unbounded ``wait()`` never returns — and it is waiting on
        the rip worker's own thread, which then never finishes, which then gets
        abandoned at shutdown. Python's own docs warn about exactly this shape
        (``Popen.wait`` + a live ``PIPE``); we had it.

        The escalation is ``RipHandle.cancel()``, which sends SIGTERM then SIGKILL
        to the process *group*. That method already existed, fully implemented and
        documented — and was **called from nowhere in the codebase**, so the
        escalation the cancel path's docstring promised did not exist. It does now,
        and this is the only correct place for it: it blocks, so it must run off the
        GUI thread, and this method always does.

        SIGKILL ends the writer, which is what unblocks the pipe — so the deadlock
        is broken by the escalation, not merely timed out of. ``None`` comes back
        only when even SIGKILL could not reap it (a reader wedged in an
        uninterruptible drive ioctl), and the caller treats that as "not a clean
        exit" rather than hanging.

        **After our own SIGTERM, the escalation waits out the grace and sends no
        second one** (the fork's round 30 lap 9 S28, and the door it did not name).
        ``RipHandle.cancel()`` starts with a SIGTERM. On a native install the
        process we signalled is cyanrip itself, whose handler prints its stop
        notice at once (so the read loop above breaks) but which stops only when
        the read in hand returns: 54 s on 2026-10-04. Fifteen seconds later this
        sent its second signal, and cyanrip ``_exit()``ed with no footer
        (``cyanrip@174a134:src/cyanrip_main.c:1216-1221``), on the same rip the
        rescue's fix protects. So when our one SIGTERM reached this handle, the
        wait runs to ``drive_control.READER_TERM_GRACE_S`` after it, the grace the
        shutdown stop and the rescue's predicate allow, and then goes straight to
        SIGKILL (``RipHandle.kill``). Behind the Distrobox wrapper the process we
        signalled is the wrapper, which exits within a second, so nothing changes
        there; a wrapper that did not would now be SIGKILLed at the grace, not at
        20 s, while the rescue still signals the reader inside the container.
        The pipe stays undrained for that wait; what a signalled cyanrip still
        writes is its stop lines and footer, a few KB, against a 64 KiB pipe, and
        the bound still ends it if that were ever wrong.
        """
        handle = self._handle
        if handle is None:  # pragma: no cover — callers hold a handle
            return None
        # Make sure the ripper has been told to stop before we wait on it. This
        # used to call `handle.terminate()` directly on the reasoning that "asking
        # again is free and idempotent" — true of `Popen`, FALSE of cyanrip, whose
        # second signal is `_exit(1)` with no log footer and no checksum. It goes
        # through `_signal_stop`, which sends at most one per rip; on a cancel the
        # signal has already gone and this is a no-op.
        if self._cancelled:
            self._signal_stop("before reaping a cancelled rip")
        reach = self._reach_for(handle)
        first_wait = _RIPPER_EXIT_GRACE_S
        if reach is not None:
            first_wait = max(
                _RIPPER_EXIT_GRACE_S,
                reach.sent_at + drive_control.READER_TERM_GRACE_S - time.monotonic(),
            )
        try:
            return handle.wait(timeout=first_wait)
        except subprocess.TimeoutExpired:
            self._escalated_for = handle
            log.warning(
                "ripper still running %.1fs after we stopped reading its output — "
                "escalating to %s on the process group. Its stdout "
                "pipe is no longer drained, so it may be blocked writing to a full "
                "pipe rather than doing work.",
                first_wait,
                "SIGTERM/SIGKILL"
                if reach is None
                else "SIGKILL, with no second SIGTERM (it already had ours, and "
                "the grace is spent)",
            )
        if reach is not None:
            exit_code = handle.kill(timeout=_RIPPER_KILL_GRACE_S)
        else:
            exit_code = handle.cancel(
                term_timeout=_RIPPER_TERM_GRACE_S, kill_timeout=_RIPPER_KILL_GRACE_S
            )
        if exit_code is None:
            log.error(
                "could not reap the ripper even after SIGKILL; treating the rip as "
                "not cleanly finished. The drive may still be held — a force stop "
                "or a drive reset is the remaining recovery."
            )
            # Tri-state, made explicit in the report: `null` here means the child was
            # never reaped, which is a different and more serious fact than exit 0,
            # and the report must never let the two look the same.
            diagnostics.error(
                "ripper.unreapable_child",
                "the ripper could not be reaped even after SIGKILL — it is probably "
                "stuck in an uninterruptible drive ioctl, so the drive may still be "
                "held. This rip has NO exit status; success or failure rests on the "
                "log alone.",
                tool="cyanrip",
                argv=self._ripper_argv,
                exit_code=None,
                where="workers.rip_worker.RipWorker._reap_ripper",
            )
        return exit_code

    def _write_incremental_report(self, out_dir: Path) -> None:
        """Snapshot a PARTIAL ``.platterpus.json`` after a track completes.

        The FULL report is written by the GUI at finish (success or cancel). This
        fills the one remaining durability gap — a hard stop that never reaches
        that handler (power loss, SIGKILL, an OS crash) — by re-writing the report
        beside the growing cyanrip ``.log`` as each track lands, so whatever
        completed is always on disk. Its ``outcome.status`` is ``"in_progress"``;
        the GUI overwrites it with the real status when the rip actually ends.

        Runs on the WORKER thread (never the GUI thread — it does file I/O), is
        atomic (temp + ``os.replace``, inside ``write_report``), and is
        best-effort: a diagnostic snapshot must never crash the rip. No-op until
        cyanrip has written its log (nothing to snapshot yet).
        """
        from datetime import datetime

        from platterpus.rip_report import build_outcome, build_timing, write_report

        try:
            log_path = self._find_log_path(out_dir, since=self._rip_started_at)
            if log_path is None:
                return  # cyanrip hasn't written its .log yet — nothing to snapshot
            parsed = self._parse_log(str(log_path))
            if parsed is None:
                return
            elapsed = (
                time.monotonic() - self._started_monotonic
                if self._started_monotonic is not None
                else None
            )
            started_iso = (
                datetime.fromtimestamp(self._rip_started_at)
                .astimezone()
                .isoformat(timespec="seconds")
                if self._rip_started_at
                else ""
            )
            write_report(
                parsed,
                log_path,
                outcome=build_outcome(status="in_progress"),
                timing=build_timing(elapsed, started_at=started_iso),
                eta_trace=self.eta_trace,
                secure_rerip=self.secure_rerip_report,
                generated_at=datetime.now().astimezone().isoformat(timespec="seconds"),
            )
        except Exception:  # noqa: BLE001 — a partial snapshot must never crash a rip
            log.exception("incremental report snapshot failed; continuing rip")

    def _reset_pass_progress(
        self, *, kind: str = _PASS_ALBUM, tracks: tuple[int, ...] = ()
    ) -> None:
        """Reset the per-pass progress state before a (re-)rip pass, so a re-rip's
        bar sweeps fresh from 0 instead of inheriting the previous pass's value.

        ``kind`` / ``tracks`` declare what the pass about to run *is* — see
        ``_PASS_ALBUM`` / ``_PASS_REFIX``. Called only by :meth:`_rip_once`, which
        passes its own arguments straight through; the default keeps a direct call
        (tests) behaving as it always did.
        """
        self._pass_kind = kind
        self._pass_tracks = tracks
        # THE OVERALL BAR IS NOT REWOUND FOR A SECURING PASS. A whole-disc pass
        # legitimately sweeps from zero again — it is re-reading the whole disc. A
        # securing pass is not: every track is already ripped, so zeroing the album
        # bar would be claiming the album got un-ripped. On the rig it did exactly
        # that, 94.77% -> 35.45%, and a progress bar that goes backwards is read as
        # "something went wrong" by every user who has ever seen one.
        if kind != _PASS_REFIX:
            self._overall = 0.0
        self._current_track = 0
        self._emitted_track = 0
        self._last_status = ""
        self._last_progress_emit = 0.0
        # Re-baseline the ETA to THIS pass and drop the previous pass's smoothed
        # value: `overall` just reset to 0, so an ETA built from the whole-rip
        # elapsed would project a wildly inflated remaining time on pass 2+ (#21).
        self._eta_pass_started = time.monotonic()
        self._smoothed_remaining_s = None
        self._eta_rate_window = []
        # Also clear the restart detector's memory: the fraction is about to drop to
        # 0 legitimately, and that is not the anomaly the detector exists to catch.
        self._eta_last_frac = None
        self._eta_stall_frac = None
        self._eta_stall_since = None
        self._eta_stalled = False
        # And the task-level liveness / re-read state: a new pass re-reads tracks
        # this rip has already read, so carrying the previous pass's percentage in
        # would look like a restart-within-a-track and mislabel the first line of
        # the new pass as a secure re-read.
        self._task_forward_pct = None
        self._task_forward_at = None
        self._reread_track = None
        self._reread_pass = 0
        self._task_pct_seen = None
        # The securing pass's per-read estimate state. Cleared unconditionally:
        # it is scoped to one read of one track, and nothing about it survives a
        # pass boundary in either direction.
        self._refix_rate_window = []
        self._refix_smoothed_s = None
        self._refused_etas_said = set()

    def _run_securing_pass(
        self, plan: SecuringPlan, album_log: object, album_log_path: str
    ) -> None:
        """Run the securing pass ``plan`` describes, or record why it did not run.

        The plan is :func:`~platterpus.securing_pass.plan_securing_pass`'s. This
        records its answers for the report (``secure_rerip_report``), says a
        refusal in both logs, and runs :meth:`_auto_fix_tracks` over the tracks.

        **The rip's failure hint stays the album pass's.** The hint is "first
        error wins" across the whole worker, and the window shows it as why a rip
        FAILED. Since ruling C1 a failed (exit 1) album pass can be followed by a
        securing pass, whose own give-up line would otherwise be appended to the
        album's hint and read as the reason the rip failed. What the securing pass
        said is kept in both logs, labelled, and its diagnostics name it.
        """
        if not plan.applies:
            return
        if plan.skipped_reason is not None:
            self._secure_rerip_skipped_reason = plan.skipped_reason
        if plan.disc_in_accuraterip is not None:
            self._disc_in_accuraterip = plan.disc_in_accuraterip
        if plan.accuraterip_standing:
            self._accuraterip_standing = plan.accuraterip_standing
        if plan.refused:
            log.info("securing pass not run: %s", plan.refused)
            self.log_line.emit(f"[secure re-rip] not run: {plan.refused}")
            return
        unvouched = unvouched_sentence(plan.accuraterip_standing)
        if plan.skipped_reason in (
            SKIPPED_DISC_NOT_IN_ACCURATERIP,
            SKIPPED_ACCURATERIP_LOOKUP_FAILED,
            SKIPPED_ACCURATERIP_NOT_DETERMINED,
        ):
            # The user turned the second read off in Settings.
            self.log_line.emit(
                f"[secure re-rip] {unvouched} — keeping the single fast read, "
                "because 'Read every track twice when AccurateRip can't vouch "
                "for the disc' is off in Settings."
            )
            log.info("second read skipped (setting off): %s", unvouched)
        if plan.trigger == TRIGGER_SECOND_READ:
            # The owner's word of 2026-10-20: read twice by default.
            self._secure_rerip_engaged = bool(plan.tracks)
            if plan.tracks:
                self.log_line.emit(
                    f"[secure re-rip] {unvouched} — reading every track again "
                    f"(-Z {plan.rerip_z}) and comparing the reads. Matching reads "
                    "show the drive returned the same audio twice; they are not "
                    "an AccurateRip verification."
                )
                log.info(
                    "second read: %s; re-reading tracks %s",
                    unvouched,
                    list(plan.tracks),
                )
        if plan.trigger == TRIGGER_ACCURATERIP:
            # Engaged only when a track needed securing: every track matching
            # AccurateRip on the fast read is already proven.
            self._secure_rerip_engaged = bool(plan.tracks)
        if not plan.tracks:
            return
        crcs, records = first_pass_records(album_log)
        album_hint = self._failure_hint
        try:
            self._auto_fix_tracks(
                list(plan.tracks),
                plan.rerip_z,
                plan.trigger,
                album_log_path=album_log_path,
                first_pass_crcs=crcs,
                first_pass_tracks=records,
            )
        finally:
            said = self._failure_hint
            self._failure_hint = album_hint
            if said != album_hint:
                added = said.removeprefix(album_hint).lstrip(" —")
                log.info("the securing pass said: %s", added)
                self.log_line.emit(f"[auto-fix] the securing pass said: {added}")

    def _auto_fix_tracks(
        self,
        tracks: list[int],
        rerip_z: int,
        trigger: str,
        album_log_path: str = "",
        first_pass_crcs: dict[int, str] | None = None,
        first_pass_tracks: dict[int, object] | None = None,
    ) -> None:
        """Re-rip the given track(s) ALONE with ``-Z rerip_z``, keeping a re-read
        when AccurateRip or convergence says it is the better read.

        Which read is kept is `verdict.reread_supersedes`: AccurateRip first, in
        both directions, then convergence. Until 2026-09-28 only convergence was
        asked, and a re-read that matched AccurateRip but was one agreeing read
        short of converging was deleted while an unverified first pass was kept
        (the Full acceptance run's track 3). ``first_pass_tracks`` is the first pass's parsed
        record per track, which that decision needs; None counts every first pass
        as unverified.

        ``trigger`` records WHY each track was re-ripped, for the report:
        ``"instability"`` (a -Z pass never converged) or ``"accuraterip"`` (dynamic
        mode — the fast first pass didn't match the AccurateRip database).

        ``album_log_path`` is the whole-disc log from the first pass. When a
        re-rip is swapped in, that log's recorded CRC for the track is now the
        *old* bytes' — so we append a truthful swap addendum with the shipped
        file's CRC, keeping the committed "durable proof" text consistent with
        the audio actually on disk (#19). The original log content is preserved
        verbatim; we only append.

        Cheap (cyanrip's ``-l`` rips just the listed tracks), needs no speed change
        (so it works on a speed-locked drive), and **can never make a track worse**
        — a verified first pass is never replaced by an unverified re-read, an
        unverified one is replaced only by a verified or a converged re-read, and
        on any failure or uncertainty the original is left untouched. The re-rip runs in a throwaway
        temp dir so the album's whole-disc ``.log`` / ``.cue`` stay intact; only an
        improved FLAC is copied into the album. Whatever couldn't be made to
        converge is left as ``unstable_tracks`` (flagged, never papered over).

        **On the rig:** the 2026-10-04 Full acceptance run exercised this path on a damaged
        disc (tracks 12 to 18), and no track converged, so nothing was swapped.
        It is safe by construction (no swap unless
        the re-read is the better read by the rule above and the file copies
        cleanly). Best-effort: never raises (would abort the rip).
        """
        import shutil
        import tempfile

        tracks = list(tracks)
        if not tracks or rerip_z <= 0:
            return
        listed = ", ".join(str(n) for n in tracks)
        why = (
            "didn't match AccurateRip"
            if trigger == "accuraterip"
            else "didn't read consistently"
        )
        self.status.emit(f"Re-ripping track(s) {listed} ({why}) to secure them…")
        self.log_line.emit(
            f"[auto-fix] re-ripping track(s) {listed} at -Z {rerip_z} — they "
            f"{why} (the rest of the album is kept as-is)"
        )
        tmp_root: Path | None = None
        self._secure_rerip_interrupted = True
        try:
            tmp_root = Path(tempfile.mkdtemp(prefix="platterpus-refix-"))
            # Never send -S: the speed lever is unreliable / aborts on some drives,
            # and -Z at max speed is the mechanism that actually helps here.
            self._current_read_speed = 0
            # Round 39 (TASKS R49): each track's -Z reads bounded by time as well
            # as by -r, through the fork's --reread-time-limit where the build
            # lists it. None (a track with no stated length) keeps the count alone.
            time_limit = securing_pass_time_limit(tracks, first_pass_tracks or {})
            if time_limit is not None:
                self.log_line.emit(
                    f"[auto-fix] each track's re-reads stop starting after "
                    f"{time_limit} s (5x its length or 2x its first read, the "
                    "larger), where the ripper build takes a time limit"
                )
            outcome = self._rip_once(
                read_speed=0,
                secure_rerip_matches=rerip_z,
                output_dir=tmp_root,
                only_tracks=tuple(tracks),
                reread_time_limit_s=time_limit,
                # THE DECLARATION. This is the one call site that runs after the
                # album is already on disk, and saying so here is what stops the
                # album progress model — bar, label and ETA — from being applied
                # to a one-track re-read. See `_PASS_REFIX`.
                pass_kind=_PASS_REFIX,
                # Our own re-read, into our own fresh temporary folder.
                overwrite_existing=True,
            )
            if outcome is None:
                return  # re-rip failed to start/stream — originals untouched
            success, rerip_log_path = outcome
            if not success or not rerip_log_path:
                # The pass as a whole did not finish. But the tracks it DID
                # finish re-reading carry a verdict, and that verdict is the work
                # (and since run B of 2026-10-21, a track whose finished re-read
                # AccurateRip verified is swapped in: `unfinished_refix.py`): on the 2026-10-04 rig run a cancel during track 18
                # discarded 90 minutes of re-reads of tracks 12 to 17, each read
                # five times without two reads agreeing, so their EAC-layout log
                # said "Copy OK" with no caveat. The guard drops the swap, never
                # the record.
                if rerip_log_path:
                    self._record_unfinished_refix(
                        rerip_log_path,
                        tracks,
                        trigger,
                        rerip_z,
                        tmp_root=tmp_root,
                        album_log_path=album_log_path,
                        first_pass_crcs=first_pass_crcs or {},
                        first_pass_tracks=first_pass_tracks or {},
                    )
                return
            rerip_log = self._parse_log(rerip_log_path)
            fixed: list[int] = []
            # Why each fixed track's re-read was kept (verdict.REREAD_KEPT_FOR_*).
            kept_for: dict[int, str] = {}
            # One record per track actually swapped — used to write the addendum
            # sidecar, so the folder's text still describes the audio on disk.
            swapped: list[SupersededTrack] = []
            # A re-rip we asked for ONE track must come back describing exactly
            # that track. This is defence against a verdict-attribution bug, not
            # against cyanrip: the -Z verdict has already been mis-attributed once
            # by a whole track (the fork indented its `Done;` line and every
            # verdict shifted, 2026-07-31), and the consequence *here* is the worst
            # one in the program — copying a read that never reproduced over audio
            # that was fine, and recording the wrong verdict as the last word.
            #
            # So the swap requires positive attribution, and a surprise degrades to
            # "don't swap" rather than to a coin flip. Hardware-gated code the
            # suite cannot reach is exactly where a cheap guard earns its keep.
            rerip_numbers = {
                getattr(t, "number", None)
                for t in getattr(rerip_log, "tracks", ()) or ()
            }
            unexpected = rerip_numbers - set(tracks)
            if unexpected:
                log.warning(
                    "re-rip of track(s) %s returned a log describing track(s) %s — "
                    "refusing to swap any file, because the verdict cannot be "
                    "attributed with confidence",
                    sorted(tracks),
                    sorted(n for n in unexpected if n is not None),
                )
                # Bare return: the enclosing `try` has a `finally` that removes
                # `tmp_root`, and every other early exit here leaves the same way.
                return
            pass_start = len(self._retried_tracks)
            for track in getattr(rerip_log, "tracks", ()) or ():
                number = getattr(track, "number", None)
                if number not in tracks:
                    continue
                converged = getattr(track, "secure_rerip_converged", None) is True
                agreement = getattr(track, "secure_rerip_agreement", None)
                if isinstance(number, int) and isinstance(agreement, RereadAgreement):
                    self._reread_agreements[number] = agreement
                reason = reread_supersedes((first_pass_tracks or {}).get(number), track)
                replaced = False
                if reason is not None:
                    replaced = self._swap_in_reripped_track(track, tmp_root)
                    if replaced:
                        fixed.append(number)
                        kept_for[number] = reason
                        # The WHOLE per-track record, not just the CRC. Round 7
                        # lap 10 H5: the CRC-only addendum left the archived
                        # AccurateRip v1/v2 and the "not attempted" re-read verdict
                        # describing bytes we had deleted.
                        swapped.append(
                            self._superseded_record(
                                track, (first_pass_crcs or {}).get(number, ""), reason
                            )
                        )
                        # Keep the re-rip's parsed record: it is the SHIPPED file's
                        # read, so it — not the first pass — is what the report and
                        # the EAC-layout log must describe.
                        self._swapped_track_records[number] = track
                self._retried_tracks.append(
                    {
                        "track": number,
                        "trigger": trigger,
                        "reripped_z": rerip_z,
                        "converged": converged,
                        "replaced": replaced,
                        # Why the re-read was kept, when it was: a re-read kept on
                        # AccurateRip's word may not have converged, and without
                        # this the report reads as a non-reproducible read swapped
                        # in blindly.
                        "replaced_because": reason if replaced else None,
                    }
                )
            # TASKS R7: a track whose kept read AccurateRip did not verify, on a
            # disc it holds, is read again singly until a read it verifies comes
            # (`verified_read_chase.py`). Before the unstable list and the
            # addendum below, so both describe the file the chase leaves.
            for number in self._chase_verified_reads(
                self._retried_tracks[pass_start:],
                rerip_log,
                rerip_log_path,
                first_pass_crcs or {},
                first_pass_tracks or {},
                swapped,
                album_log_path,
                securing_folder=tmp_root,
            ):
                if number not in fixed:
                    fixed.append(number)
                kept_for[number] = REREAD_KEPT_FOR_ACCURATERIP
            # Whatever we kept no better read for stays flagged as unstable (a
            # genuinely unreadable-consistently track — dynamic mode adds these,
            # the -Z path narrows its set). A converged read — even one that still
            # doesn't match the DB (a rare pressing) — is the best possible and is
            # NOT called unstable; nor is a read AccurateRip verified, because the
            # file on disk is then bit-perfect however unevenly the drive read it.
            # Every requested track now has a recorded outcome, so the pass ran
            # to completion — whatever its verdicts were.
            self._secure_rerip_interrupted = False
            self._last_unstable_tracks = [t for t in tracks if t not in fixed]
            if fixed:
                names = ", ".join(str(n) for n in fixed)
                # Two sentences, because the two reasons claim different things: a
                # read kept on AccurateRip's word may not have read consistently.
                converged_names = ", ".join(
                    str(n) for n in fixed if kept_for[n] == REREAD_KEPT_FOR_CONVERGENCE
                )
                verified_names = ", ".join(
                    str(n) for n in fixed if kept_for[n] == REREAD_KEPT_FOR_ACCURATERIP
                )
                if converged_names:
                    self.log_line.emit(
                        f"[auto-fix] track(s) {converged_names} now read consistently "
                        "— kept the re-rip."
                    )
                if verified_names:
                    self.log_line.emit(
                        f"[auto-fix] track(s) {verified_names}: the re-rip matches "
                        "AccurateRip and the first read did not — kept the re-rip."
                    )
                # A second read confirms or replaces a read nothing checked; it
                # does not fix a known fault, so it is not called a fix.
                self.status.emit(
                    f"Read again: track(s) {names} read consistently."
                    if trigger == TRIGGER_SECOND_READ
                    else f"Auto-fixed track(s) {names}."
                )
                # Keep the durable-proof log honest: the swapped-in files no longer
                # match the CRCs the first-pass log recorded for them.
                self._append_swap_addendum(album_log_path, trigger, swapped)
        except Exception:  # noqa: BLE001 — auto-fix must never crash the rip
            log.exception("auto-fix re-rip failed; originals kept")
        finally:
            if tmp_root is not None:
                # After a cancel the in-container reader may still be stopping, and
                # it finishes its log and writes its record as it exits: collect
                # only once the drive is released, else keep the folder (R251).
                released: bool | None = True
                if self._cancelled:
                    released = reader_release.await_reader_released(self._params.drive)
                    self.log_line.emit(
                        "[auto-fix] after the cancel, the drive is "
                        f"{reader_release.describe(released)}"
                    )
                kept = None if released is True else tmp_root
                self._keep_securing_pass_log(tmp_root, album_log_path)
                # Before the folder goes, on every path out of here: swapped,
                # nothing swapped, stopped, or failed (TASKS R9).
                self._keep_securing_pass_record(kept_folder=kept)
                if kept is None:
                    shutil.rmtree(tmp_root, ignore_errors=True)
                else:
                    self.log_line.emit(
                        f"[auto-fix] securing-pass folder kept at {kept}"
                    )

    def _chase_verified_reads(
        self,
        entries: list[RetriedTrackBlock],
        rerip_log: object,
        rerip_log_path: str,
        first_pass_crcs: dict[int, str],
        first_pass_tracks: dict[int, object],
        swapped: list[SupersededTrack],
        album_log_path: str,
        after: str = CHASE_AFTER_SECURING_PASS,
        securing_folder: Path | None = None,
    ) -> list[int]:
        """Run the verified-read chase over the securing pass's tracks (TASKS R7).

        ``after`` is :data:`CHASE_AFTER_ALBUM_PASS` when ``rerip_log`` is
        Archival Exact's album pass itself (``_chase_after_album_pass``).
        ``securing_folder`` still holds the securing pass's files, so a read it did
        not keep is one more read a track can be rebuilt from.

        A track a stop on request ended is not chased: the person gave up on it
        (TASKS R49, EAC's way), and its reads stop again at once if read.

        The loop is ``verified_read_run.chase_tracks``; this applies what it kept:
        a kept read replaces the track's row in ``swapped`` (the addendum
        describes the file on disk) and its record in ``_swapped_track_records``,
        and every attempt's own log is kept beside the album's. Returns the
        tracks whose file is now a chase read. Never raises.
        """
        entries = [e for e in entries if e.get("track") not in self._stopped_on_request]
        kept, sections = chase_tracks(
            entries,
            rerip_log=rerip_log,
            rerip_log_text=read_log_with_addendum(rerip_log_path),
            first_pass_tracks=first_pass_tracks,
            shipped=self._swapped_track_records,
            max_retries=self._params.max_retries,
            read_once=self._read_once_for_chase,
            parse_log=self._parse_log,
            swap_in=self._swap_in_reripped_track,
            cancelled=lambda: self._cancelled,
            say=self.log_line.emit,
            status=self.status.emit,
            after=after,
            repair_check=self._repair_check_for(album_log_path),
            rebuild_for=rebuilds_for(
                self._rebuilder,
                entries,
                read_album_log=lambda: self._parse_log(album_log_path),
                album_folder=Path(self._params.output_dir),
                securing_log=rerip_log,
                securing_folder=securing_folder,
                disc_tracks=self._params.disc_track_total,
                status=self.status.emit,
            ),
        )
        for number, track in kept.items():
            self._swapped_track_records[number] = track
            swapped[:] = [row for row in swapped if row.number != number]
            swapped.append(
                self._superseded_record(
                    track, first_pass_crcs.get(number, ""), REREAD_KEPT_FOR_ACCURATERIP
                )
            )
            self._verified_rereads.append(number)
        target = keep_chase_logs(
            album_log_path, sections, append=self._chase_log_written
        )
        if target is not None:
            self._chase_log_written = True
            self.log_line.emit(
                f"[verified read] each single read's own ripper log is kept as "
                f"{target.name}"
            )
        return list(kept)

    def _repair_check_for(self, album_log_path: str) -> RepairCheck | None:
        """The question the chase asks first, about this rip's album (KDD-55).

        None when this rip reads again without asking. The album's log is read
        back when the question is asked: it names the files the album holds.

        None too when the album pass did not end with exit 0, as it does when the
        drive failed a read: ``finished`` then says the rip failed, and nothing runs
        after it, the repair included (TASKS R476).
        """
        check = self._repair_first
        if check is None or not album_log_path or self._ripper_exit_code != 0:
            return None
        folder = Path(album_log_path).parent

        def ask(
            kept: Mapping[int, object], working: Callable[[], None]
        ) -> RepairForecast:
            return check.forecast(
                folder,
                self._parse_log(album_log_path),
                kept,
                disc_tracks_hint=self._params.disc_track_total,
                working=working,
            )

        return ask

    def _say_stop_track_ready(self) -> None:
        """Tell the window whether the pass just spawned took the stop file."""
        self.stop_track_ready.emit(
            *stop_track.ready_for(self._ripper_argv, self._stop_file is not None)
        )

    def _without_stopped_tracks(
        self, plan: SecuringPlan, album_log: object
    ) -> SecuringPlan:
        """``plan`` less every track a stop on request ended (``stop_track``)."""
        narrowed, left = stop_track.without_stopped(
            plan, self._stopped_on_request, album_log
        )
        if left:
            self.log_line.emit(stop_track.not_rereading_line(left))
        return narrowed

    def _chase_after_album_pass(self, album_log: object, album_log_path: str) -> None:
        """The chase after Archival Exact's ``-Z`` album pass (round 39). Never raises.

        Over each track AccurateRip did not verify that no securing pass has
        recorded (`verified_read_run.album_pass_entries`), with the album pass
        as both the read kept and the reads compared. The same loop, rules and
        records as after a securing pass; a track it applied to joins
        ``retried_tracks`` with its chase block, ``after: album_pass``.
        """
        if self._cancelled:
            return
        try:
            handled = {entry["track"] for entry in self._retried_tracks}
            entries = album_pass_entries(album_log, handled)
            if not entries:
                return
            crcs, records = first_pass_records(album_log)
            swapped: list[SupersededTrack] = []
            kept = self._chase_verified_reads(
                entries,
                album_log,
                album_log_path,
                crcs,
                records,
                swapped,
                album_log_path,
                after=CHASE_AFTER_ALBUM_PASS,
            )
            self._retried_tracks.extend(
                entry for entry in entries if entry.get("verified_read_chase")
            )
            self._last_unstable_tracks = [
                n for n in self._last_unstable_tracks if n not in kept
            ]
            if kept:
                self._append_swap_addendum(album_log_path, TRIGGER_ACCURATERIP, swapped)
        except Exception:  # noqa: BLE001 — the chase must never crash the rip
            log.exception("the album pass's verified-read chase failed")

    def _read_once_for_chase(self, number: int, folder: Path) -> SingleRead | None:
        """One single read of ``number`` into ``folder``, for the chase (TASKS R7).

        No ``-Z`` (``secure_rerip_matches=0``), no speed change, through
        ``_rip_once`` like every other pass, so the backend's argv chokepoint and
        ``cancel()`` cover it. None when the read could not start.
        """
        outcome = self._rip_once(
            read_speed=0,
            secure_rerip_matches=0,
            output_dir=folder,
            only_tracks=(number,),
            pass_kind=_PASS_REFIX,
            verified_reread=True,
            overwrite_existing=True,  # our own re-read, into our own folder
        )
        if outcome is None:
            return None
        # Its `-j` record leaves the temporary folder before the chase deletes it,
        # for the bundle (the fork's round 39 lap 1 S10; `chase_record_keep.py`).
        kept = keep_chase_record(
            diagnostics_record.record_path_from_argv(self._ripper_argv, folder),
            Path(self._params.output_dir),
            number,
        )
        if kept is not None and kept not in self._diagnostics_records:
            self._diagnostics_records.append(kept)
        success, log_path = outcome
        return SingleRead(success, log_path, self._chase_exit_code, self._ripper_argv)

    def _keep_securing_pass_record(self, kept_folder: Path | None = None) -> None:
        """Keep the securing pass's ``--diagnostics`` record, or say why not.

        Called from :meth:`_auto_fix_tracks`'s ``finally``, before the pass's
        temporary folder is deleted; until 2026-10-14 the record went with it,
        unsaid (TASKS R9). The copy goes into the rips root beside the album
        passes' records, never the album folder (a rip leaves only its log, cue
        and report there), and joins :attr:`diagnostics_records` so the rip's
        bundle carries it. What became of it is :attr:`securing_pass_record`,
        which the report writes and the session bundle reads back
        (:mod:`platterpus.record_fate`). Never raises.
        """
        try:
            fate = record_fate.keep_securing_record(
                self._securing_record_source,
                Path(self._params.output_dir),
                started=self._securing_pass_started,
                cancelled=self._cancelled,
                kept_folder=kept_folder,
            )
        except Exception:  # noqa: BLE001 — runs in a `finally`; must not abort the rip
            log.exception("could not keep the securing pass's -j record")
            fate = record_fate.RecordFate(
                record_fate.STATE_MISSING,
                self._securing_record_source,
                "an unexpected error stopped the copy; the app log has the traceback",
            )
        self._securing_record = fate
        if fate.state == record_fate.STATE_KEPT and fate.path is not None:
            # Read whole for the report, here on the worker thread (TASKS R160),
            # and per track for its own error positions (TASKS R44).
            self._securing_record_embedded = read_embedded(
                fate.path, describes=DESCRIBES_SECURING
            )
            self._securing_reading = read_isrcs(fate.path)
            if fate.path not in self._diagnostics_records:
                self._diagnostics_records.append(fate.path)
            self.log_line.emit(
                f"[auto-fix] the securing pass's own -j record is kept as "
                f"{fate.path.name}"
            )
        elif fate.state == record_fate.STATE_MISSING:
            self.log_line.emit(
                f"[auto-fix] no securing-pass record kept: {fate.detail}"
            )

    def _keep_securing_pass_log(self, tmp_root: Path, album_log_path: str) -> None:
        """Keep the securing pass's own ripper log beside the album's. Never raises.

        Whatever the pass did: swapped, swapped nothing, or was stopped. Its log
        is the per-read record (every re-read's checksum, the repeat counts), and
        the album keeps only the verdicts. Copied as it stands, so a pass stopped
        before its ripper signed the log keeps an unsigned one, which is itself a
        fact (``TASKS.md``: whether a cancel's SIGTERM was the reader's first).
        """
        import shutil

        if not album_log_path:
            return
        try:
            logs = [p for p in tmp_root.rglob("*.log") if p.is_file()]
            if not logs:
                return
            source = max(logs, key=lambda p: p.stat().st_mtime)
            target = securing_pass_log_path_for(album_log_path)
            shutil.copyfile(source, target)
            parsed = self._parse_log(str(target))
            counts = getattr(parsed, "paranoia_counts", None)
            self._securing_pass_paranoia_counts = dict(counts or {})
        except Exception:  # noqa: BLE001 — runs in a `finally`; must not abort the rip
            log.exception("could not keep the securing pass's own log")
            return
        self.log_line.emit(
            f"[auto-fix] the securing pass's own ripper log is kept as {target.name}"
        )

    def _record_unfinished_refix(
        self,
        rerip_log_path: str,
        tracks: list[int],
        trigger: str,
        rerip_z: int,
        *,
        tmp_root: Path | None = None,
        album_log_path: str = "",
        first_pass_crcs: dict[int, str] | None = None,
        first_pass_tracks: dict[int, object] | None = None,
    ) -> None:
        """Record what a stopped securing pass reached, and keep what it proved.

        Called when the re-rip was cancelled or failed. Each track the ripper
        finished re-reading has its verdict line in the log. Each is decided on
        its own (:func:`unfinished_refix.salvage_decision`: block complete,
        AccurateRip verifying it by :func:`verdict.reread_supersedes`, FLAC
        written whole) and a proven read is swapped in as a finished pass's is.
        **Until run B of 2026-10-21 nothing was swapped from a stopped pass**,
        and track 11's re-read, verified at confidence 29, was thrown away. A
        track with no verdict (the one being read when the pass stopped) is left
        out, so the report keeps saying the pass was interrupted for it.

        On a cancel the in-container reader writes its log after we stop reading
        it, so the log is waited for first (:meth:`_await_ripper_log`): the track
        in hand may then finish too. **A log that never settles is still read**,
        and that is safe for this field in particular. A log is written by
        appending, so it can only be cut short at its end. A track's verdict is
        its ``Done; (…)`` line, which the parser attaches only when the track's own
        ``Track N …`` line follows it whole, both printed after that track's reads
        ended; the block's ``Secure re-read:`` row can then restate it, and every
        cut-short form of that row reads as no verdict or the same one
        (``cyanrip@174a134:src/cyanrip_log.c:593-601``). So a short log loses the
        last verdict and never alters an earlier one. Until
        2026-10-05 a log with no footer recorded nothing, and that was the
        2026-10-04 run's case: a reader in a 54 s read cannot sign its log inside
        any wait we can afford, so six verdicts would have been discarded again.
        Never raises.
        """
        try:
            settled = True
            if self._cancelled:
                settled = self._await_ripper_log(rerip_log_path).is_settled
            rerip_log = self._parse_log(rerip_log_path)
            recorded: list[int] = []
            swapped: list[SupersededTrack] = []
            for track in getattr(rerip_log, "tracks", ()) or ():
                number = getattr(track, "number", None)
                verdict = getattr(track, "secure_rerip_converged", None)
                if number not in tracks or verdict is None:
                    continue
                recorded.append(number)
                agreement = getattr(track, "secure_rerip_agreement", None)
                if isinstance(number, int) and isinstance(agreement, RereadAgreement):
                    self._reread_agreements[number] = agreement
                name = getattr(track, "filename", "") or ""
                decision = salvage_decision(
                    (first_pass_tracks or {}).get(number),
                    track,
                    tmp_root / name if tmp_root is not None and name else None,
                )
                why_not = decision.not_replaced_because
                replaced = False
                if decision.swap and tmp_root is not None:
                    replaced = self._swap_in_reripped_track(track, tmp_root)
                    why_not = None if replaced else NOT_REPLACED_COPY_FAILED
                log.info(
                    "stopped securing pass, track %s: %s",
                    number,
                    why_not or decision.detail,
                )
                if replaced and isinstance(number, int):
                    crc = (first_pass_crcs or {}).get(number, "")
                    reason = decision.replaced_because
                    swapped.append(self._superseded_record(track, crc, reason))
                    self._swapped_track_records[number] = track
                self._retried_tracks.append(
                    {
                        "track": number,
                        "trigger": trigger,
                        "reripped_z": rerip_z,
                        "converged": verdict is True,
                        "replaced": replaced,
                        "replaced_because": decision.replaced_because
                        if replaced
                        else None,
                        "pass_unfinished": True,
                        "not_replaced_because": why_not,
                    }
                )
            kept = [row.number for row in swapped]
            # A finished re-read that did not converge, and was not replaced, is
            # unstable whichever trigger ran the pass. Only the album pass's list
            # was kept, so after the AccurateRip trigger (no `-Z` on that pass)
            # `unstable_tracks` read `[]` beside a verdict naming tracks 11 to 17
            # (2026-10-21, the plan of record, Appendix H §3; TASKS R65).
            settled_unstable = {
                number
                for track in getattr(rerip_log, "tracks", ()) or ()
                if getattr(track, "secure_rerip_converged", None) is False
                and (number := getattr(track, "number", None)) in recorded
            }
            unstable = set(self._last_unstable_tracks) | settled_unstable
            self._last_unstable_tracks = sorted(unstable - set(kept))
            if kept:
                self._append_swap_addendum(album_log_path, trigger, swapped)
            if recorded:
                self.log_line.emit(stopped_pass_sentence(recorded, kept, settled))
        except Exception:  # noqa: BLE001 — a record must never crash the rip
            log.exception("could not record the stopped securing pass's verdicts")

    def _append_swap_addendum(
        self,
        album_log_path: str,
        trigger: str,
        swapped: list[SupersededTrack],
    ) -> None:
        """Write the swap addendum to a **sidecar** beside the album ``.log``.

        After the auto-fix replaces a track's FLAC with a converged re-read, the
        first-pass log's record for that track describes the *discarded* bytes,
        not the file now on disk — so the folder's proof text would misrepresent
        the shipped audio (#19). The addendum says which rows are superseded.

        **It used to be appended to the ripper's log, and that was a real defect**
        (round 7 lap 10, H1): cyanrip's log ends with its own ``Log FUN512:``
        self-checksum and ``cyanrip --verify-log`` rejects trailing content, so
        every auto-fixed disc shipped a log the ripper called modified. The
        ripper's log is now left byte-exact; see :mod:`platterpus.rip_addendum`
        for the reasoning and for the read path that keeps the supersede visible.

        The method name is kept (tests and the call site above reference it) even
        though it no longer appends; the docstring is the honest description.
        Best-effort: a write failure is recorded to diagnostics and swallowed —
        it must never abort a rip whose audio is already correct, and the
        ``.platterpus.json`` report's ``retried_tracks`` is the structured record
        regardless.
        """
        if not album_log_path or not swapped:
            return
        # THE SIDECAR STAYS, and the reason is an ORDERING one that a file count
        # does not outweigh. `main_window_rip`'s post-rip finish handler re-parses
        # this log through `read_log_with_addendum` BEFORE `write_report` has run,
        # so at that moment the `.platterpus.json` does not exist yet. Retiring the
        # file made that re-parse read the DISCARDED pass's CRC — reintroducing the
        # exact defect the addendum was created to prevent (#19), and the trap this
        # module's docstring names: fixing one problem by making the supersede
        # invisible.
        #
        # `rip_addendum.addendum_text` now ALSO rebuilds the block from the report
        # when no sidecar is present, which covers a folder written by an older
        # build and any offline re-parse of a folder whose sidecar was lost. That is
        # added robustness, not a replacement.
        #
        # Still never appended to the ripper's own log: it ends with cyanrip's
        # `Log FUN512:` checksum and `--verify-log` rejects trailing content by
        # design (round 7 lap 10).
        # One sidecar per rip, rewritten whole: a second swap in the same rip
        # (Archival Exact's album-pass chase after its securing pass, round 39)
        # carries the first one's rows, `rip_addendum.merged_rows`.
        rows, trigger = merged_rows(
            self._addendum_rows, self._addendum_trigger, swapped, trigger
        )
        self._addendum_rows, self._addendum_trigger = rows, trigger
        written = write_addendum(album_log_path, trigger, rows)
        if written is not None:
            self.log_line.emit(
                f"[auto-fix] wrote the supersede record to {written.name} — the "
                "ripper's own log is left unmodified so it still verifies."
            )

    @staticmethod
    def _superseded_record(
        track: object, previous_crc: str = "", reason: str | None = None
    ) -> SupersededTrack:
        """Build the sidecar's row for one swapped track, from the re-rip's log.

        Every value comes from the **re-rip's** parsed record, which is the read
        that shipped. Reaching for the first pass here is the H5 bug: the archived
        block's AccurateRip v1/v2 and its ``not attempted`` re-read verdict belong
        to bytes we deleted.

        ``previous_crc`` is the one deliberate exception, and it is a *comparison*
        rather than a description: it is the first pass's CRC, carried so the
        addendum can state whether the re-read **confirmed** that read or
        **replaced** it. Empty means not determined, which is a real answer and is
        rendered as one.

        ``reason`` is why the re-read was kept (``verdict.REREAD_KEPT_FOR_*``). It
        matters for a re-read that did not converge: until 2026-09-28 this row said
        such a read was *"kept anyway only if it read cleanly"*, a rule no code
        applied, and after that date a re-read is kept without converging only
        because AccurateRip matched it, which the row now says.
        """

        def _ar(name: str) -> str:
            result = getattr(track, name, None)
            if result is None:
                return ""
            return accuraterip_text(
                getattr(result, "local_crc", None),
                getattr(result, "result", None),
                getattr(result, "confidence", None),
            )

        converged = getattr(track, "secure_rerip_converged", None)
        reads = getattr(track, "rip_count", None)
        if converged is True:
            reread = (
                f"converged after {reads} reads"
                if isinstance(reads, int) and reads > 0
                else "converged"
            )
        elif converged is False:
            reread = (
                "did not converge; kept because it matches AccurateRip and the "
                "first read did not"
                if reason == REREAD_KEPT_FOR_ACCURATERIP
                else "did not converge"
            )
        elif (rebuilt := rebuilt_of(track)) is not None:
            reread = rebuilt_words(rebuilt)
        elif reason == REREAD_KEPT_FOR_ACCURATERIP:
            # The verified-read chase's single read (TASKS R7): no -Z ran on it.
            reread = (
                "a single read with no -Z; kept because it matches AccurateRip "
                "and the read it replaces did not"
            )
        else:
            reread = ""
        return SupersededTrack(
            # int_or_none, not int(): the never-raises contract covers this module,
            # and a track number reaches us from parsed external text.
            number=int_or_none(getattr(track, "number", None)) or 0,
            filename=str(getattr(track, "filename", "") or ""),
            crc=str(
                getattr(track, "copy_crc", "") or getattr(track, "test_crc", "") or ""
            ),
            accuraterip_v1=_ar("accuraterip_v1"),
            accuraterip_v2=_ar("accuraterip_v2"),
            accuraterip_offset=_ar("accuraterip_offset"),
            secure_reread=reread,
            previous_crc=previous_crc,
            # The verdict's one predicate, on the read that shipped (TASKS R112).
            contradiction=track_accuraterip_contradiction(track) or "",
            # `.27`'s `Kept read began:` on the re-rip's log (TASKS R226).
            read_began=(
                str(getattr(track, "kept_read_began", "") or "")
                if getattr(track, "kept_read_began_state", "") == kept_read.READ
                else ""
            ),
        )

    def _swap_in_reripped_track(self, track: object, tmp_root: Path) -> bool:
        """Atomically replace the album's original FLAC with a converged re-rip.

        The re-rip used the SAME naming templates + metadata, so its per-track
        filename (relative, from the re-rip log) maps to the same relative path
        under the album's output dir. The copy goes to a sibling temp file which
        is then ``os.replace``d into place — an ATOMIC swap, so a crash or
        disk-full mid-copy can never leave a truncated (corrupt) archival master
        where a good one was. Returns True on success; False (no change, temp
        cleaned up) if the source is missing or the copy fails — never raises.
        """
        import os
        import shutil

        filename = getattr(track, "filename", "") or ""
        if not filename:
            return False
        src = tmp_root / filename
        dst = self._params.output_dir / filename
        if not src.exists():
            return False
        tmp = dst.with_name(refix_temp_name(dst.name))
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, tmp)
            os.replace(tmp, dst)  # atomic: dst is never a partial file
            return True
        except OSError:
            log.exception("auto-fix: could not swap in re-ripped %s", filename)
            # Best-effort cleanup of a partial temp so a failed swap leaves
            # nothing behind (the original master is untouched either way).
            try:
                tmp.unlink()
            except OSError:
                pass
            return False

    def _parse_log(self, log_path_str: str) -> object | None:
        """Parse a rip log for the escalation decision. Never raises (parsers
        don't, and a missing/unreadable file just yields None → 'no errors')."""
        if not log_path_str:
            return None
        from platterpus.parsers.cyanrip_log import (
            looks_like_cyanrip_log,
            parse_cyanrip_log,
        )
        from platterpus.parsers.rip_log import parse_rip_log

        # read_log_with_addendum, not read_text: a re-parse that reads the ripper's
        # log alone gets the checksums of bytes the auto-fix deleted. The addendum
        # lives in a sidecar (round 7 lap 10 H1) precisely so the ripper's log stays
        # verifiable, which means the reader is now the only thing keeping the
        # supersede visible.
        text = read_log_with_addendum(log_path_str)
        if not text:
            return None
        return (
            parse_cyanrip_log(text)
            if looks_like_cyanrip_log(text)
            else parse_rip_log(text)
        )

    @property
    def captured_stdout(self) -> str:
        """What the ripper printed, as one text blob.

        The recovery source when the logfile is truncated, and the artifact the
        cyanrip project cannot produce for itself (it has no physical drive).
        Empty until the rip starts. Safe to read from the GUI thread after
        ``finished`` — the worker no longer touches the lists by then.

        On a rip that overran the retention cap this is the head, an explicit
        elision marker naming the number of discarded lines, and the tail. The
        marker matters as much as the tail does: an unmarked jump would read as
        a ripper that fell silent, which is a different (and alarming) fact.

        Every line the ripper printed is here in order except the middle of each
        run of progress redraws, which a marker counts (`redraw_run`). A run still
        open, the ripper's last output, is shown as if it had been closed.
        """
        note = [self._inbound.note()] if self._inbound.lines_flagged else []
        open_run = self._redraw_run.lines()
        if not self._stdout_tail:
            return "\n".join([*self._stdout_lines, *open_run, *note])
        middle = (
            [_STDOUT_ELISION.format(count=self._stdout_elided)]
            if self._stdout_elided
            else []
        )
        return "\n".join(
            [*self._stdout_lines, *middle, *self._stdout_tail, *open_run, *note]
        )

    @property
    def ripper_exit_code(self) -> int | None:
        """The ALBUM pass's exit status, or ``None`` if it was never reaped.

        The album pass is the last whole-disc (or ``-l``) pass, the one whose log
        is the album's and whose result the rip's status describes. Until
        2026-10-05 this held the LAST pass's code, so a securing pass overwrote
        it; the securing pass's is :attr:`securing_pass_exit_code`.

        ``None`` is a real outcome, not a placeholder: a child wedged in a drive
        ioctl is in uninterruptible sleep where even SIGKILL does not land, and
        :meth:`_reap_ripper` bounds its wait rather than blocking forever. A
        negative value is a signal number (``-9`` = we SIGKILLed the group).
        """
        return self._ripper_exit_code

    @property
    def ripper_build_tag(self) -> str:
        """The album pass's build tag, read at spawn; ``""`` if none was read.

        The report reads it beside :attr:`ripper_exit_code` to record the exit's
        class (`ripper_exit_class`), which depends on the build that ran.
        """
        return self._ripper_build_tag

    @property
    def ripper_ending(self) -> RipperEnding | None:
        """cyanrip's own record of how the album pass ended, or ``None`` if unread.

        Tri-state inside: an absent or unreadable record reads "not determined"
        for every field (`ripper_ending`). Read on this thread before `finished`.
        """
        return self._ripper_ending

    @property
    def isrc_reading(self) -> IsrcReading | None:
        """Each track's two ISRCs from the album pass's record, or ``None`` if unread.

        Read beside :attr:`ripper_ending`, from the same file, on this thread.
        """
        return self._isrc_reading

    @property
    def securing_pass_reading(self) -> IsrcReading | None:
        """The securing pass's kept record per track, or ``None`` if none was kept.

        Read on this thread when the record is kept (TASKS R44), so the window
        never reads a file.
        """
        return self._securing_reading

    @property
    def ripper_diagnostics(self) -> tuple[EmbeddedRecord, ...] | None:
        """This rip's cyanrip records read whole for the report, or None if unread.

        The album pass's, then the securing pass's kept copy when one was kept
        (TASKS R160). Read on this thread, at the moments :attr:`ripper_ending`
        and :attr:`securing_pass_record` are, so the window never reads a file.
        """
        if self._album_record_embedded is None:
            return None
        found = [self._album_record_embedded]
        if self._securing_record_embedded is not None:
            found.append(self._securing_record_embedded)
        return tuple(found)

    @property
    def securing_pass_started(self) -> bool:
        """Whether this rip's securing pass started (its ripper was spawned)."""
        return self._securing_pass_started

    @property
    def securing_pass_paranoia_counts(self) -> dict[str, int] | None:
        """The kept securing pass log's own disc paranoia block, or None (B4)."""
        return self._securing_pass_paranoia_counts

    @property
    def securing_pass_exit_code(self) -> int | None:
        """The securing pass's exit status: ``None`` if never reaped, or never run.

        Read it beside :attr:`securing_pass_started`, which tells those two apart.
        Kept out of :attr:`ripper_exit_code` so the report cannot state one pass's
        exit as the other's.
        """
        return self._securing_pass_exit_code

    @property
    def ripper_argv(self) -> tuple[str, ...]:
        """The exact command line handed to the ripper, for the report.

        Empty until the rip starts. This is the single most useful thing for
        reproducing a failure by hand, and it is recorded verbatim — including
        the metadata arguments, since an out-of-range ``-t`` is precisely the
        kind of defect that reads as an unexplained "Rip failed."
        """
        return self._ripper_argv

    @property
    def ripper_argv_first_pass(self) -> tuple[str, ...]:
        """The argv of the FIRST pass, when the rip ran the ripper more than once.

        Equal to :attr:`ripper_argv` on a single-pass rip. It differs when a
        speed-ladder retry or a dynamic secure-rerip spawns the ripper again —
        and only the first pass writes the whole-disc log, so this is the one
        that can be compared against that log's ``Invoked as:`` line. Comparing
        the *last* pass instead reported the auto-fix pass's ``-Z``/``-l`` as
        arguments injected in transit.
        """
        return self._ripper_argv_first_pass

    @property
    def securing_pass_record(self) -> record_fate.RecordFate:
        """What became of the securing pass's own ``--diagnostics`` record (R9).

        ``not_run`` when no securing pass ripper was spawned; otherwise ``kept``
        (copied into the rips root) or ``missing`` with the reason.
        """
        return self._securing_record

    @property
    def diagnostics_records(self) -> tuple[Path, ...]:
        """Where each album pass's `-j` record is, and the securing pass's kept
        copy (R9), for the report bundle.

        Where cyanrip was TOLD to write it, not proof that it did: a refused or
        cancelled run may leave nothing there, and the bundle names that absence
        in its manifest rather than this list guessing at it.
        """
        return tuple(self._diagnostics_records)

    @Slot()
    def cancel(self) -> None:
        """Cancel an in-progress rip — NON-BLOCKING (safe from the GUI thread).

        Sets the cancel flag (read by the worker's iteration loop) and sends a
        non-blocking SIGTERM via ``terminate()`` — it never waits, so a wedged
        drive can't freeze the caller. Both the flag write and ``terminate()`` are
        thread-safe (atomic bool; subprocess signalling is), so this is safe to call
        from the GUI thread.

        Reaping happens on the worker thread in :meth:`_reap_ripper`, which is
        bounded and escalates to SIGKILL on the process group. An earlier version of
        this docstring said the *GUI's force-stop timer* provided that escalation.
        It does not: ``drive_control`` kills whatever holds the **device**, which is
        a different and coarser thing, and the process-group escalation it described
        (``RipHandle.cancel``) was called from nowhere. Fixed 2026-07-29 — the claim
        is now true, but it was documentation describing an intention.
        """
        self._cancelled = True
        if self._repair_first is not None:
            self._repair_first.cancel()  # kills the `flac` it may be waiting for
        if self._rebuilder is not None:
            self._rebuilder.cancel()  # the same, for a rebuild
        self._signal_stop("user cancel")

    def _signal_stop(self, why: str) -> None:
        """SIGTERM the ripper's process group — **at most once per rip**.

        The single chokepoint for every stop signal this worker sends. It exists
        because **a second signal is not a free repeat of the first.**

        ``Popen.terminate()`` is idempotent, and three call sites here reasoned
        from that: cancel, the startup-window race, and ``_reap_ripper``'s
        pre-reap "asking again is free" nudge. It is idempotent *for us*. It is
        not idempotent for **cyanrip**, whose handler is::

            if (quit_now) { SIG_WRITE_LIT("Force quitting\\n"); _exit(1); }

        — an escape hatch for a user hammering Ctrl-C. ``_exit(1)`` ends it at
        once, before the end of its normal path where it writes the **completion
        footer and the FUN512 checksum**, so the log it leaves behind is an
        unverifiable fragment.

        We were sending two, and not 50 ms apart as a human would: measured at
        **0.445 ms** on this code path (`docs/testing.md` §5.ay). That destroyed
        the cancelled rip's log on the 2026-08-24 rig run — exit 1, no footer, no
        checksum — and we spent a handshake round attributing it to the ripper.

        Suppressing the repeat costs nothing, because the guarantee the pre-reap
        nudge was there to provide ("the process has been told to stop before we
        wait on it") is already satisfied by the signal that was actually sent —
        and the real escalation is kept: ``_reap_ripper`` still bounds its wait,
        and after this signal escalates to SIGKILL alone, once the grace is spent.
        What the signal reached is recorded (``_sigterm_reach``) so nothing else
        in the app sends that process a second one either (``stop_signal_reach``).
        """
        with self._sigterm_lock:
            handle = self._handle
            if handle is None:
                # A cancel during the startup window, before the subprocess exists.
                # Nothing to signal and nothing recorded, so the startup-window
                # re-check in `_rip_once` still delivers the first signal.
                return
            if self._sigterm_sent_for is handle:
                log.debug(
                    "ripper stop already signalled — NOT sending a second SIGTERM "
                    "(%s). A second signal makes cyanrip _exit(1) without writing "
                    "its log's completion footer or checksum.",
                    why,
                )
                return
            self._sigterm_sent_for = handle
            log.info("signalling the ripper to stop (SIGTERM, %s)", why)
            group: int | None = None
            try:
                group = handle.terminate()
            except Exception:  # noqa: BLE001 — best-effort, must not mask caller
                log.exception("terminate() raised; ignored (%s)", why)
            # Recorded even if terminate() raised: whether the signal left is then
            # unknown, and assuming it did only delays a signal, never doubles one.
            self._sigterm_reach = drive_control.SignalledRipper(
                pid=handle.pid, pgid=group, sent_at=time.monotonic()
            )

    def _reach_for(self, handle: RipHandle) -> drive_control.SignalledRipper | None:
        """What our one SIGTERM reached, if it was sent to ``handle``; else None."""
        with self._sigterm_lock:
            if self._sigterm_sent_for is handle:
                return self._sigterm_reach
        return None

    def stop_signal_reach(self) -> drive_control.SignalledRipper | None:
        """The process this rip's stop SIGTERM reached, while it is still running.

        Safe from the GUI thread (one lock held for a few attribute reads). The
        window reads it where its post-cancel rescue fires and where its shutdown
        stop starts, and hands it to `drive_control.term_unsignalled_holders`, so a
        process our SIGTERM already reached is not sent a second one inside the
        grace. On a native install that process is cyanrip itself; behind the
        Distrobox wrapper it is the wrapper, which exits at once, so by the time
        the rescue fires this is usually ``None``. ``None`` too once the process
        has been reaped, so the PID it names cannot have been reused.
        """
        handle = self._handle
        if handle is None:
            return None
        reach = self._reach_for(handle)
        if reach is None or handle.returncode is not None:
            return None
        return reach

    # --- Internals ---

    def _progress_for(self, line: str) -> tuple[float, float] | None:
        """Map a ripper stdout line to (overall, task) percentages.

        Handles cyanrip's progress lines (the live backend) and, as an inert
        seam, the previous backend's progress-line format.

        The rip is split into three overall bands so the overall bar
        advances smoothly start-to-finish instead of resetting per track:
          * disc scan (Reading TOC/table)        → 0–5%
          * per-track read/verify (N of M)       → 5–95%
          * post-rip length/AccurateRip checks   → 95–100%
        The task percentage is the current operation's own 0–100%.
        Returns None for lines with no usable percentage (e.g. the
        encode/tag sub-phases) — the status label covers those, and the
        task bar simply holds its last value.
        """
        match = _DISC_SCAN_PATTERN.search(line)
        if match:
            task = _percent_or_none(match.group("pct"))
            if task is None:
                return None
            return self._bump_overall(task * 0.05), task

        match = _TRACK_PHASE_PATTERN.search(line)
        if match:
            track = int_or_none(match.group("track"), field="progress track number")
            total = int_or_none(match.group("total"), field="progress track total")
            if track is None or total is None:
                return None
            self._current_track = track
            self._total_tracks = total
            task = _percent_or_none(match.group("pct"))
            if task is None:
                return None
            self._note_task_progress(self._current_track, task)
            return self._overall_for_pass(self._current_track, task), task

        match = _LENGTH_PHASE_PATTERN.search(line)
        if match:
            done = int_or_none(match.group("track"), field="length-phase track")
            total = int_or_none(match.group("total"), field="length-phase total")
            if done is None or total is None:
                return None
            frac = done / total if total else 1.0
            return self._bump_overall(95.0 + frac * 5.0), 100.0

        # --- cyanrip lines (mutually exclusive with the previous backend's) ---

        match = _CYANRIP_DISC_TRACKS.search(line)
        if match:
            # Total learned from the start report; no bar movement yet.
            total = int_or_none(match.group("total"), field="disc track total")
            if total is not None:
                self._total_tracks = total
            return None

        match = _CYANRIP_TRACK_PROGRESS.search(line)
        if match:
            track = int_or_none(match.group("track"), field="cyanrip track number")
            if track is None:
                return None
            self._current_track = track
            self._record_cyanrip_eta(match.group("eta"))
            task = _percent_or_none(match.group("pct"))
            if task is None:
                return None
            self._note_task_progress(self._current_track, task)
            return self._overall_for_pass(self._current_track, task), task

        finished = cyanrip_log.finished_track(line)
        if finished is not None:
            done = finished[0]
            # task=100 → the end of this track's slice (its full length consumed).
            return self._overall_for_pass(done, 100.0), 100.0

        return None

    def _overall_for_pass(self, current_track: int, task_pct: float) -> float:
        """The overall bar's value for this progress line, for the pass we are in.

        ALBUM pass → the usual "(track, within-track %) mapped into the 5-95% read
        band" model, monotonic via :meth:`_bump_overall`.

        SECURING pass → **the bar does not move.** It is lifted once to the floor of
        the reserved post-rip band (``_POST_RIP_BAND_START``) — a step forward that
        marks "the reading you asked for is finished, this is the checking phase" —
        and then holds there for the whole pass. Three alternatives were considered
        and rejected, and the reasoning is recorded because a frozen bar looks like
        an oversight to the next reader:

        * **Recomputing the album position from the re-ripped track** is what shipped
          and is the bug: track 5 of 14 maps to ~35%, so the bar rewound 94.77% ->
          35.45% and told the user the album had un-ripped itself.
        * **Advancing it to 100%** would claim the rip is finished while a file may
          still be swapped in — and the last thing this phase can do is decide the
          original was better and change nothing.
        * **Sweeping it through the 95-100% band with the securing pass's own
          progress** was the tempting one. It fails on the common case: the pass
          usually re-rips ONE track, so its first read alone fills the whole band,
          the bar sits at ~100% for every subsequent re-read, and the `>= 99.9%`
          "effectively done" guard silences the estimate. A bar that reaches the end
          and then waits is a worse lie than one that visibly holds.

        The phase's real motion lives where it is measurable and honest instead: the
        **task** bar (the current read's own 0-100%, still returned unchanged beside
        this value) and the **status line**, which names the track, the re-read
        number, and a countdown scoped to the read that is running. A dedicated
        third bar would be the nicest answer and is a GUI change, not a worker one —
        recorded here as the extension point rather than half-built.
        """
        if self._pass_kind == _PASS_REFIX:
            return self._bump_overall(_POST_RIP_BAND_START)
        return self._bump_overall(self._overall_from_track(current_track, task_pct))

    def _note_task_progress(self, track: int, task_pct: float) -> None:
        """Follow the CURRENT OPERATION's own percentage, to tell a secure re-read
        apart from a stalled drive.

        Called for every per-track progress line, before the album bar is computed.
        Maintains two things the album bar cannot express:

        * **Liveness.** ``_task_forward_at`` is stamped whenever this percentage
          makes a real forward step (or restarts). The album bar freezes during a
          re-read; this does not, so the stall detector gets a signal that means
          "the drive is reading" rather than "the bar moved".
        * **Re-read passes.** A big drop with the track number unchanged is cyanrip
          starting that track's read over (``-Z``). We count the passes, because
          while one is running the album fraction is pinned and any ETA computed
          from it is arithmetic on a constant — measured climbing 54m -> 5h40m in
          70 seconds (2026-08-05, b8, track 3).

        Pure bookkeeping; never raises, emits nothing, touches no widgets.
        """
        now = time.monotonic()
        if track != self._reread_track:
            # A different track: a genuinely new operation. Record how many extra
            # passes the one we're leaving needed — that is the honest measure of how
            # hard the disc was to read there, and it is nowhere else in the record.
            #
            # No window reset is needed HERE even though the fraction is about to
            # jump forward to catch up on everything the freeze hid: the window was
            # emptied when the re-read STARTED (below), and the hold path
            # `_album_eta_text` takes during a re-read returns before appending, so
            # by now it holds nothing that predates the freeze. Stated rather than
            # re-cleared defensively, because a guard no test can distinguish from
            # its absence is a claim of protection, not protection.
            if self._reread_pass:
                log.info(
                    "secure re-read of track %s finished after %d extra pass(es); "
                    "resuming the album ETA on a fresh rate window",
                    self._reread_track,
                    self._reread_pass,
                )
            self._reread_track = track
            self._reread_pass = 0
            self._task_pct_seen = task_pct
            self._task_forward_pct = task_pct
            self._task_forward_at = now
            # A different track is a different read, so the securing pass's
            # per-read estimate starts over. Keeping the old window would measure
            # the new track's rate against the previous track's percentages.
            self._refix_rate_window = []
            self._refix_smoothed_s = None
            return
        previous = self._task_pct_seen
        if previous is not None and task_pct < previous - _REREAD_TASK_DROP_PCT:
            # Same track, percentage restarted: another secure re-read pass.
            self._reread_pass += 1
            log.info(
                "track %s is being re-read to verify it (pass %d) — its progress "
                "restarted at %.0f%%; the album bar cannot advance during a "
                "re-read, so the ETA holds instead of projecting from a frozen "
                "fraction",
                track,
                self._reread_pass + 1,
                task_pct,
            )
            # The window's older points are from BEFORE the freeze. Left in place
            # they keep the divisor alive just long enough to inflate the estimate
            # (measured: 0.22pp of pre-freeze movement still in a 90 s window,
            # yielding 498 minutes). Drop them; the hold path takes over.
            self._eta_rate_window = []
            # Same rule for the securing pass's per-read window, for the same
            # reason one level down: its points describe the read that just ended,
            # and a window spanning the restart measures a rate no drive achieved.
            # The smoothed value goes too — a read that has just restarted has ALL
            # of its time ahead of it, and an EMA seeded with "nearly finished"
            # would spend the next several seconds insisting so.
            self._refix_rate_window = []
            self._refix_smoothed_s = None
            self._task_forward_pct = task_pct
            self._task_forward_at = now
        elif (
            self._task_forward_pct is None
            or task_pct >= self._task_forward_pct + _TASK_LIVENESS_MIN_PCT
        ):
            self._task_forward_pct = task_pct
            self._task_forward_at = now
        self._task_pct_seen = task_pct

    def _overall_from_track(self, current_track: int, task_pct: float) -> float:
        """Map (track, within-track %) to an overall 0-100 bar value in the 5-95%
        read band.

        When per-track MusicBrainz durations are known for the whole disc
        (``self._track_ms``), each track's slice of the band is proportional to
        its real length, so the bar advances with *audio position* — which, at a
        steady read speed, is ~linear with wall-clock, so the elapsed÷fraction ETA
        stops oscillating between long and short tracks. Without usable durations
        (unknown disc, partial metadata), falls back to today's equal-per-track
        slices. Pure; never raises (guards a zero total)."""
        total = self._total_tracks
        weighted_ok = (
            self._track_ms_total > 0
            and total > 0
            and len(self._track_ms) == total
            and 1 <= current_track <= total
        )
        if weighted_ok:
            before = self._track_ms_prefix[current_track]
            cur = self._track_ms[current_track]
            frac = (before + (task_pct / 100.0) * cur) / self._track_ms_total
        elif total:
            frac = ((current_track - 1) + task_pct / 100.0) / total
        else:
            frac = 0.0
        return 5.0 + frac * 90.0

    def _bump_overall(self, value: float) -> float:
        """Clamp `value` to [0, 100] and never let the overall bar regress."""
        self._overall = max(self._overall, min(value, 100.0))
        return self._overall

    def _find_log_path(
        self, output_dir: Path | None = None, since: float | None = None
    ) -> Path | None:
        """Locate the .log the ripper just wrote under `output_dir`.

        The ripper drops the rip log next to the FLACs. We search the given root
        (defaults to the params' output dir; the auto-fix re-rip passes its temp
        dir) recursively for the most recent .log. Returns None if nothing was
        written (e.g. rip failed before any output).

        `since` (a wall-clock time from just before the pass started) scopes the
        search to logs this pass could have written: the params' output dir is
        the *shared* music root, so a rip that fails before writing its own log
        would otherwise pick up a **previous album's** log sitting in a sibling
        folder and parse it as this rip's (#20). We keep only logs modified at or
        after `since` (minus a small slack for coarse mtime resolution); a
        genuine just-written log is always many seconds newer, an older album's
        log is filtered out. Without `since`, behaviour is unchanged.
        """
        output_dir = output_dir or self._params.output_dir
        found = self._newest_log(output_dir, since)
        watch = self._output_watch
        if found is None and watch is not None and output_dir == watch.path:
            # Not there. If the folder was moved while cyanrip read, the album is
            # where the folder is now (TASKS R436; the rip of 2026-12-26 01:16).
            fate = watch.fate()
            if fate.left and fate != self._output_fate:
                said = left_sentence(output_dir, fate)
                log.warning("%s", said)
                self.log_line.emit(f"[folder] {said}")
            self._output_fate = fate
            if fate.where is not None:
                found = self._newest_log(fate.where, since)
                record = self._album_record
                if record is not None and record.is_relative_to(output_dir):
                    # cyanrip's own record went with it, by the same handle.
                    self._album_record = fate.where / record.relative_to(output_dir)
        return found

    @staticmethod
    def _newest_log(output_dir: Path, since: float | None) -> Path | None:
        """The newest ``.log`` under ``output_dir`` not older than ``since``."""
        if not output_dir.exists():
            return None

        # BUG-2: stat EACH candidate exactly once, guarded — a `.log` can vanish
        # between the rglob and the read (a concurrent cleanup, a temp-dir sweep).
        # Both the `since` filter AND the recency sort need the mtime; doing the
        # stat once in a guarded pass means a file that disappears mid-scan is
        # simply skipped, never a `FileNotFoundError` escaping into start_rip's
        # loop (which would leave `finished` un-emitted and the rip lock stuck).
        cutoff = None if since is None else since - _LOG_MTIME_SLACK_S
        scored: list[tuple[float, Path]] = []
        for path in output_dir.rglob("*.log"):
            try:
                mtime = path.stat().st_mtime
            except OSError:
                continue  # vanished / unreadable mid-scan — skip it
            if cutoff is not None and mtime < cutoff:
                continue
            scored.append((mtime, path))
        if not scored:
            return None
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return scored[0][1]


def _describe_activity(
    line: str, total_tracks: int = 0, *, securing: bool = False
) -> str | None:
    """Return a short human status for a ripper progress line, or None.

    Matches cyanrip's progress lines (and the inert pre-cyanrip seam). Used
    to keep the status label live across every phase — especially the pre-track
    disc scan, which otherwise left the GUI on "Starting rip…" for a minute-plus
    and looked hung.

    `total_tracks` is the disc's track count when the caller knows it (the worker
    learns it from cyanrip's "Disc tracks: N" banner and independently from the
    MusicBrainz metadata). When it's > 0 the cyanrip progress line reads
    "Ripping track N of M…" so the user can see position at a glance; when it's
    still unknown (0) we omit "of M" rather than show a wrong total.

    `securing` says this line came from the POST-RIP auto-fix pass — a second
    cyanrip run re-reading a couple of tracks after the album is already on disk
    (see `_PASS_REFIX`). There, "of M" is not merely unhelpful but false: the disc
    has 14 tracks and this pass is not working through them, so "Ripping track 5
    of 14…" told a user with a finished album that ten tracks were still to come.
    The securing wording names what is actually happening instead.
    """
    match = _DISC_SCAN_PATTERN.search(line)
    if match:
        what = "disc TOC" if match.group("what") == "TOC" else "disc table"
        return f"Reading {what}… {match.group('pct')}%"

    match = _TRACK_PHASE_PATTERN.search(line)
    if match:
        return (
            f"{match.group('verb')} track {match.group('track')} "
            f"of {match.group('total')}… {match.group('pct')}%"
        )

    match = _LENGTH_PHASE_PATTERN.search(line)
    if match:
        return f"Checking track {match.group('track')} of {match.group('total')}…"

    match = _CYANRIP_TRACK_PROGRESS.search(line)
    if match:
        pct = float(match.group("pct"))
        # Always "Ripping" — cyanrip's own verb, and the app's. cyanrip reads AND
        # encodes a track in ONE pass ("Ripping and encoding track N"), so calling
        # that "Encoding" was actively misleading: encoding FLAC is near-instant,
        # the minutes are the disc READ, yet a real user watched "Encoding
        # track 1… 7%" crawl for a whole ~1× secure read and reasonably wondered
        # why encoding was so slow (real-hardware finding — the Police rip's trace
        # showed "Encoding track N" for all 59 minutes). Using one honest verb for
        # BOTH progress forms also stops the label flickering between
        # "Reading"/"Encoding" as cyanrip interleaves the read and read+encode
        # lines. cyanrip's own per-op ETA is still dropped here (it resets every
        # phase and is wildly wrong early — it once printed "822h"); the run loop
        # appends our own smoothed album ETA instead.
        if securing:
            # No "of M": this pass is re-reading a track, not working through the
            # disc. The verb says WHY the drive is still spinning after the album
            # finished, which is the question a user actually has at that moment.
            return f"Re-ripping track {match.group('track')} to secure it… {pct:.0f}%"
        # "of M" appears once we know the disc's track count (see the docstring);
        # it turns "Ripping track 12…" into "Ripping track 12 of 17…".
        of_total = f" of {total_tracks}" if total_tracks > 0 else ""
        return f"Ripping track {match.group('track')}{of_total}… {pct:.0f}%"

    finished = cyanrip_log.finished_track(line)
    if finished is not None:
        number, clean = finished
        outcome = "✓" if clean else "with errors"
        if securing:
            return f"Track {number} re-ripped {outcome}"
        return f"Track {number} done {outcome}"

    for phrase, friendly in _NAMED_PHASES.items():
        if phrase in line:
            return friendly
    return None
