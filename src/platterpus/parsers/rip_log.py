"""The shared rip-log dataclasses, and a parser for the LEGACY log format.

**Two jobs, and the first is the one everything uses.** `RipLog`, `TrackResult`
and the rest are the one shape every rip log becomes, whichever ripper wrote it;
the cyanrip parser (`parsers/cyanrip_log.py`) fills them too.

**The legacy log format** is the one written by the ripper Platterpus drove
before cyanrip (KDD-18, 2026-06-30). Platterpus rips nothing in it any more,
and still reads it so a library's older rips stay readable by the report,
parity and audit tools. Verified against a real log in that format
(`tests/fixtures/rip_log_legacy_format.log`; its source and attribution are in
`tests/fixtures/README.md`).

Structure (YAML-style indented mapping):

    Log created by: <ripper> X.Y.Z (...)
    Log creation date: YYYY-MM-DDThh:mm:ssZ

    Ripping phase information:
      Drive: <vendor> <model> (revision <rev>)
      Extraction engine: ...
      Defeat audio cache: true|false
      Read offset correction: <int>
      Overread into lead-out: true|false
      Gap detection: ...
      CD-R detected: true|false

    CD metadata:
      Release:
        Artist: ...
        Title: ...
      CDDB Disc ID: ...
      MusicBrainz Disc ID: ...
      MusicBrainz lookup URL: ...

    TOC:
      1:
        Start: ...
        Length: ...
        Start sector: ...
        End sector: ...

    Tracks:
      1:
        Filename: <path>
        Peak level: 0.xxxxxx
        Pre-emphasis: <empty>|yes|no
        Extraction speed: N.N X
        Extraction quality: NN.NN %
        Test CRC: XXXXXXXX
        Copy CRC: XXXXXXXX
        AccurateRip v1:
          Result: Found, exact match | Track not present in AccurateRip database | ...
          Confidence: N
          Local CRC: XXXXXXXX
          Remote CRC: XXXXXXXX
        AccurateRip v2:
          (same fields)
        Status: Copy OK

    Conclusive status report:
      AccurateRip summary: ...
      Health status: ...
      EOF: End of status report

    SHA-256 hash: <hex>

We don't pull in a YAML parser — the format is regular enough that a
state-machine with named-group regexes handles it cleanly. Per
CLAUDE.md, the parser degrades gracefully on unexpected input rather
than crashing.

The captured `RippingInfo` block intentionally mirrors what EAC's log
captures (drive, read offset, cache defeat, gap detection) so the GUI
can surface an archival summary comparable to EAC's. See
docs/eac-parity.md.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Final

from platterpus.accurate_stream_measured import AccurateStreamMeasured
from platterpus.disc_mcn import DiscMcn
from platterpus.filled_in import FilledIn
from platterpus.first_pass_reread import FirstPassReread, did_not_converge
from platterpus.media_change import MediaChange
from platterpus.other_reads import OtherRead
from platterpus.parsers.cyanrip_disc_blocks import ShortenedName
from platterpus.parsers.cyanrip_final_tags import FinalTags
from platterpus.parsers.cyanrip_run_notes import LockAtExit, TrayLock
from platterpus.parsers.pregap_peak import PregapPeak
from platterpus.pregap_reread import PregapReread
from platterpus.pregap_search import PregapSearch
from platterpus.rebuilt_track import RebuiltFrom
from platterpus.reread_ar_overrule import AccurateRipOverrule
from platterpus.reread_limit import TIME_LIMIT_NOT_PRESENT, RereadLimitStop
from platterpus.ripper_track_notes import RipperCoverArt, TrackFilter
from platterpus.ripping_error_parts import (
    FORM_NAMED,
    NOT_DRIVE_PARTS,
    RippingErrorParts,
)
from platterpus.safe_int import int_or_none
from platterpus.secure_rereads_footer import SecureRereads
from platterpus.session_gap import SessionGap

# --- the two drive facts in cyanrip's disc header, from the fork's `.26` ------
#
# `Accurate stream:` and `Recordable:` are printed below `C2 errors:` by the
# fork's `.26` (round 36 lap 1 S4 and S5; `cyanrip@cef0f629:src/cyanrip_log.c:967`
# and `:969-970`, worded by `src/drive_caps.c:59-97`). Each becomes a STATE, one
# of the short words below, plus the ripper's own parenthetical kept as a reason.
#
# Two of the states are about OUR reading, not about the drive, and they are why
# these are words and not booleans:
#
# * ``not_present`` — the ripper printed no such line. Every build before `.26`,
#   every legacy-format log and every EAC log. It says nothing about the drive,
#   so it must never be read as "unsupported" or "not recordable".
# * ``unrecognised`` — the line is there, in a wording this build of Platterpus
#   does not know. The ripper's whole value is kept as the reason, so a reword
#   is visible in the report instead of quietly becoming one of the known states.

#: The ripper printed no line for this fact (an older build, or another format).
DRIVE_FACT_NOT_PRESENT: Final[str] = "not_present"
#: The line is there, in a wording this build does not recognise.
DRIVE_FACT_UNRECOGNISED: Final[str] = "unrecognised"

#: `Accurate stream: declared supported by drive (capabilities page, not
#: measured)`. A DECLARATION read off MODE SENSE page 2Ah, byte 5 bit 1; the
#: ripper says in the line itself that it did not measure it.
ACCURATE_STREAM_DECLARED_SUPPORTED: Final[str] = "declared_supported"
#: `Accurate stream: declared unsupported by drive`.
ACCURATE_STREAM_DECLARED_UNSUPPORTED: Final[str] = "declared_unsupported"
#: `Accurate stream: unknown (<reason>)`: `capabilities page not readable`, or
#: `image` for a rip of a disc image, where there is no drive to ask.
ACCURATE_STREAM_UNKNOWN: Final[str] = "unknown"
#: Every state `RippingInfo.accurate_stream` can hold.
ACCURATE_STREAM_STATES: Final[frozenset[str]] = frozenset(
    {
        ACCURATE_STREAM_DECLARED_SUPPORTED,
        ACCURATE_STREAM_DECLARED_UNSUPPORTED,
        ACCURATE_STREAM_UNKNOWN,
        DRIVE_FACT_UNRECOGNISED,
        DRIVE_FACT_NOT_PRESENT,
    }
)

#: `Recordable: no, CD-ROM (drive's current profile)`: a pressed disc, by the
#: profile the drive reports for the disc in it (GET CONFIGURATION, 0x0008).
RECORDABLE_CDROM: Final[str] = "cdrom"
#: `Recordable: yes, CD-R (drive's current profile)` (profile 0x0009).
RECORDABLE_CDR: Final[str] = "cdr"
#: `Recordable: yes, CD-RW (drive's current profile)` (profile 0x000a).
RECORDABLE_CDRW: Final[str] = "cdrw"
#: `Recordable: unknown (<reason>)`: `image`, `profile not readable`, or
#: `profile 0x%04x is not a CD profile`.
RECORDABLE_UNKNOWN: Final[str] = "unknown"
#: Every state `RippingInfo.recordable` can hold.
RECORDABLE_STATES: Final[frozenset[str]] = frozenset(
    {
        RECORDABLE_CDROM,
        RECORDABLE_CDR,
        RECORDABLE_CDRW,
        RECORDABLE_UNKNOWN,
        DRIVE_FACT_UNRECOGNISED,
        DRIVE_FACT_NOT_PRESENT,
    }
)
#: The states that say the disc is a RECORDABLE one, burned rather than pressed.
#: The report raises an info issue for these: a burned disc may be a copy, and a
#: copy can differ from the pressings whose rips AccurateRip and CTDB hold.
RECORDABLE_DISC_STATES: Final[frozenset[str]] = frozenset(
    {RECORDABLE_CDR, RECORDABLE_CDRW}
)


@dataclass(frozen=True)
class RippingInfo:
    """Drive and rip-engine settings captured at the time of rip.

    Mirrors EAC's "Used drive" / "Read offset correction" / "Defeat
    audio cache" archival block — the fields most relevant to whether
    a rip is bit-perfect and reproducible.
    """

    drive: str = ""
    extraction_engine: str = ""
    defeat_audio_cache: bool | None = None
    # Which probe measured it and when, from the drive profile (R163), e.g.
    # "cd-paranoia -A on 2026-12-03 02:24 UTC"; "" when not recorded.
    defeat_audio_cache_source: str = ""
    read_offset_correction: int | None = None
    overread_lead_out: bool | None = None
    gap_detection: str = ""
    cd_r_detected: bool | None = None
    # Whether the drive can change its read speed (cyanrip's "Speed:" banner
    # line). False = the drive reported speed as "unchangeable", or refused the
    # one it was asked for. True = reported "changeable". None = not said: no
    # line, a drive not asked, or `8x`, which says what was ASKED and that no
    # error came back; the BDR-209D answers so and reads as before (R456).
    speed_changeable: bool | None = None
    # That line's value as printed, screened, "" with no line. The ladder's lock
    # reads it (`read_speed_lock`), and the report carries it (schema v61).
    speed_line: str = ""
    # The read speed the drive DECLARES (GET PERFORMANCE), from `.36`'s
    # `Drive speed:` line under `Speed:` (the fork's round 42 lap 1 S29, accepted
    # in our lap 2 S17; TASKS R193). Verbatim, screened, "" with no line. The two
    # numbers are its range in units of 1x (176.4 kB/s): both equal for a single
    # value, both None for `not declared (…)` or a line we cannot read. Declared,
    # never measured: not evidence of the speed a read achieved.
    drive_speed_declared: str = ""
    drive_speed_low_x: float | None = None
    drive_speed_high_x: float | None = None
    # --- fields EAC prints in its archival header, which cyanrip also reports
    # under different names. Captured so the EAC-layout export can fill EAC's
    # own rows from measured data instead of omitting them (2026-07-27).
    #
    # The disc's artist and title, for EAC's "Artist / Album" header line.
    album: str = ""
    album_artist: str = ""
    # cyanrip's "C2 errors:" line, two facts in two slots (`c2_declaration.py`).
    # `c2_pointers` → EAC's "Make use of C2 pointers": False = the rip did not use
    # C2 (a not-declared page, or the line says "not used"), None = not stated;
    # never True. `c2_declared` is what the drive's capabilities page DECLARES
    # (`declared_supported` / `not_declared` / `unknown` / `unrecognised` /
    # `not_present`), never what the drive can do: the BDR-209D's page is silent
    # and it returns C2 anyway (the fork's round 39 lap 3 S11). The reason is the
    # ripper's parenthetical, or an unrecognised line's value, bounded.
    c2_pointers: bool | None = None
    c2_declared: str = DRIVE_FACT_NOT_PRESENT
    c2_declared_reason: str = ""
    # cyanrip's "Paranoia level:" → EAC's "Read mode" (Secure vs Burst). Kept as
    # the raw level text so the renderer decides the wording, not the parser.
    paranoia_level: str = ""
    # cyanrip's "Overread mode:" text verbatim (e.g. "fill with silence in
    # lead-in/lead-out"). EAC asks two INDEPENDENT questions — whether it
    # overread, and whether it padded missing offset samples with silence — and
    # this one line answers both. Deriving the second as the complement of the
    # first happened to work for cyanrip and is not generally true, so the text
    # is kept (review finding, 2026-07-28).
    overread_mode: str = ""
    # cyanrip's "Outputs:" row (e.g. "flac", or "flac,mp3"). EAC's "Used output
    # format" was hardcoded to FLAC, which is a false statement in a
    # checksum-attested document for a WavPack/MP3/WAV rip — Platterpus supports
    # all four (review finding, 2026-07-28).
    output_formats: str = ""
    #: cyanrip's `Encoder:` header row as printed, e.g. `libavformat 62.12.102,
    #: libavcodec 62.28.102 (8.1.2)`: what encoded every track, in-process (R220).
    #: "" when the log has no such row (a legacy-format log, an older build).
    encoder: str = ""
    #: cyanrip `.39`'s `Read libraries:` header row as printed, e.g. `libcdio 2.1.0
    #: x86_64-pc-linux-gnu; libcdio-paranoia 10.2+2.0.0 x86_64-pc-linux-gnu`: what
    #: READ the disc, as the libraries report themselves at run time. "" when the
    #: log has no such row (a build before `.39`).
    read_libraries: str = ""
    # The fork's `.26` disc-header lines `Accurate stream:` and `Recordable:`
    # (see the constants at the top of this module for every state and why
    # `not_present` and `unrecognised` exist). The reason is the ripper's own
    # parenthetical, verbatim: `capabilities page, not measured`, `image`,
    # `drive's current profile`, `profile not readable` and so on; for an
    # `unrecognised` line it is the line's whole value, bounded. "" when the
    # line had no parenthetical or was not printed.
    #
    # `Recordable:` deliberately does NOT fill `cd_r_detected`. That field is the
    # legacy format's own "CD-R detected" verdict; this line names the PROFILE
    # the drive reported and, in the fork's words, "judges nothing about the
    # disc" (round 36 lap 1 S5). Two facts, two slots.
    accurate_stream: str = DRIVE_FACT_NOT_PRESENT
    accurate_stream_reason: str = ""
    # `.38`'s `Accurate stream measured:` line (the fork's round 45 lap 9 S10),
    # printed only under `--measure-accurate-stream`, which the app's rips do not
    # send: what re-reading one span found, beside the declaration above. Its
    # own module reads it (`accurate_stream_measured.py`); `not_present` when no
    # line was printed, never "the drive failed".
    accurate_stream_measured: AccurateStreamMeasured = field(
        default_factory=AccurateStreamMeasured
    )
    recordable: str = DRIVE_FACT_NOT_PRESENT
    recordable_reason: str = ""
    # The fork's PROPOSED disc-header line `Re-read limit:  600 s a track, checked
    # between whole-track reads` (round 36 lap 10 S11), printed below `Retry
    # limit:` only when `--reread-time-limit` was given. The seconds when the
    # state is `read` (`reread_limit.TIME_LIMIT_STATES`); for `unrecognised`,
    # the line's value is kept, bounded, in `reread_time_limit_text`.
    reread_time_limit_seconds: int | None = None
    reread_time_limit_state: str = TIME_LIMIT_NOT_PRESENT
    reread_time_limit_text: str = ""
    # `.28`'s disc-level blocks (`parsers.cyanrip_disc_blocks`): each searched
    # track's `Pregap search:` record, ripped or not, and each shortened name.
    pregap_searches: tuple[tuple[int, str], ...] = ()
    # `.40`'s `Pregap re-reads:` block (their round 47 lap 1 S7), the same way:
    # each re-read's record, ripped or not. Until it, a track not ripped had none.
    pregap_rereads: tuple[tuple[int, str], ...] = ()
    names_shortened: tuple[ShortenedName, ...] = ()


@dataclass(frozen=True)
class AccurateRipResult:
    """One of the two AccurateRip checks per track (v1 or v2)."""

    version: int
    result: str = ""  # "Found, exact match" / etc.
    confidence: int | None = None
    local_crc: str | None = None  # uppercase hex
    remote_crc: str | None = None  # uppercase hex


@dataclass(frozen=True)
class RereadAgreement:
    """How far a secure re-read (``-Z N``) got when it hit the repeat limit.

    ``most_reads_agreed`` is the size of the largest group of this track's reads
    that produced one checksum. cyanrip counts a read's matches against EVERY
    earlier read, not only the previous one (``cyanrip@e5a4ddf:src/cyanrip_main.c:999-1001``),
    so this is "how many reads were identical", whatever order they came in.

    ``exact`` says whether the log PROVES that number or only a floor under it:

    * the fork's own wording, ``Done; (repeat limit of 3 reads reached; at most
      2 reads agreed)``, states it outright (``cyanrip@8b1581a:src/cyanrip_main.c:1020-1037``),
      so it is exact;
    * the older wording, ``Done; (no matches found, but hit repeat limit of 3)``,
      states nothing, and the count comes from the ``Repeating ripping (k out
      of N matches …)`` line printed after every read but the last. The last
      read's own count is never printed, so the number is a floor — exact only
      when the floor already equals N, because the last read cannot have joined
      a group that size without converging (see
      ``cyanrip_log.secure_rerip_limit_agreement``).

    Why it exists: the EAC-layout log used to say "re-reads did NOT agree" for
    every track that hit the limit, which was false of the round-28 Full acceptance run's
    track 5, where two of three reads agreed (``TASKS.md``, *Found while
    integrating*, item 1).
    """

    most_reads_agreed: int
    exact: bool


@dataclass(frozen=True)
class LimitKeptRead:
    """The read cyanrip kept at the repeat limit because AccurateRip matches it.

    PROPOSED by the fork (round 36 lap 4 S11, ``cyanrip@32d17db:docs/handshake/
    round-36-lap-04.md``), behind a long-only ``--prefer-accuraterip-match`` that no
    released build accepts yet: at the limit, on a disc in AccurateRip, cyanrip
    keeps the highest-confidence read whose v1/v2 checksum matches, and says so on
    the limit line. ``crc`` is that read's value as the line prints it, ``reads``
    how many reads gave it, ``accuraterip_confidence`` the match's confidence, and
    ``last_read_crc`` the last read's value when it was not the one kept ("" when
    it was). Read so a release of ours can take the line before a build emits it
    (TASKS R7); Platterpus does not send the option.
    """

    crc: str
    reads: int
    accuraterip_confidence: int
    last_read_crc: str = ""


@dataclass(frozen=True)
class TrackResult:
    """One track's results from the rip log."""

    number: int
    filename: str = ""
    peak_level: float | None = None
    pre_emphasis: bool | None = None
    extraction_speed: float | None = None  # in X (drive multiplier)
    extraction_quality: float | None = None  # percentage 0..100
    test_crc: str = ""
    copy_crc: str = ""
    status: str = ""
    accuraterip_v1: AccurateRipResult | None = None
    accuraterip_v2: AccurateRipResult | None = None
    # cyanrip's "Accurip 450:" result: the checksum of ONE frame (frame 450),
    # printed after both whole-track checksums missed. cyanrip words a match
    # "partially accurately ripped" up to +platterpus.16 and "one frame only;
    # whole-track checksums not found" from .17. The field name says "offset" for historical
    # reasons and it is not a pressing (see `platterpus.one_frame_match`). It's
    # surfaced as data (not folded into the verified rule) so the verdict never
    # over-claims a plain match; see docs/architecture.md.
    accuraterip_offset: AccurateRipResult | None = None
    # The verbatim text of cyanrip's per-track "Accurip:" status row — e.g.
    # "disc found in database (max confidence: 200)", "disabled", "error". The ONLY
    # thing in the log that says whether a database lookup happened at all; without
    # it, a disc nobody looked up was reported as "in DB, no match" (audit,
    # 2026-07-31). None for legacy-format logs and any log that omits the row.
    accuraterip_lookup: str | None = None
    #: cyanrip's per-track paranoia status counts (READ / VERIFY / OVERLAP /
    #: FIXUP_ATOM), empty when the log carries none. The fork added these at our
    #: request; our parser dropped them for months because its header pattern was
    #: anchored at column 0 and theirs are indented inside the track block.
    paranoia_counts: dict[str, int] = field(default_factory=dict)
    #: cyanrip's `Scope:` note for those counts, verbatim — it says which reads the
    #: numbers cover when a track was re-read. "" when the log carries none, which
    #: is every rip that converged on its first read.
    paranoia_scope: str = ""
    # How many read passes cyanrip needed for this track (its "(after N rips)"
    # suffix). 1 = clean single pass; higher means secure re-reads (-Z N) were
    # needed — the clearest per-track signal of a marginal read region.
    rip_count: int | None = None
    # cyanrip's secure re-read (-Z N) verdict for this track: True when N+1 reads'
    # checksums agreed ("Done; (N out of N matches)"); False when it hit the repeat
    # limit first, which can follow two reads that DID agree ("no matches found, but
    # hit repeat limit of N", or the fork's proposed "repeat limit of N reads
    # reached; at most M reads agreed"). The RELIABLE per-track read-instability
    # signal — cyanrip's whole-disc "Ripping errors" count stays 0 even when a track
    # never converges (real-hardware finding, 2026-07-01). None when -Z was off
    # or the log predates this field. NOTE it is orthogonal to
    # `accuraterip_offset`: a fully-converged (stable) read can still match only
    # the offset-variant pressing — that's a pressing difference, NOT instability
    # — so the two are recorded separately and never conflated.
    secure_rerip_converged: bool | None = None
    # For a track whose secure re-read hit the repeat limit
    # (`secure_rerip_converged is False`): how many of its reads agreed, and
    # whether the log proves that number or only a floor under it. None when the
    # log does not say, which is the honest reading of an old-wording log whose
    # reads never matched before the last one. Describes the SAME reads as
    # `secure_rerip_converged`, so anything that replaces that verdict must
    # replace this too (`ui/main_window_rip._merge_shipped_track`).
    secure_rerip_agreement: RereadAgreement | None = None
    # The read cyanrip kept at the limit on AccurateRip's word, from the fork's
    # PROPOSED limit-line clause (`LimitKeptRead`); None when the line has none,
    # which is every build so far. Describes the same reads as the two above.
    secure_rerip_kept_read: LimitKeptRead | None = None
    # WHICH limit stopped a re-read that did not converge (`reread_limit.py`
    # says why it matters): the repeat limit, or the fork's proposed time limit
    # with its seconds. None for a converged track, a track never re-read, and a
    # log that names no limit. Describes the same reads as the three above.
    secure_rerip_limit_stop: RereadLimitStop | None = None
    # `.31`'s `--reread-until-accuraterip`: an agreement AccurateRip overruled,
    # and whether a read it matches then ended the track (`reread_ar_overrule`).
    # None for every build before `.31` and every track it did not overrule.
    # Describes the same reads as the four above.
    secure_rerip_ar_overrule: AccurateRipOverrule | None = None
    # The album pass's own values of the four fields above and `rip_count`, kept
    # by the merge when a securing re-read replaced them (TASKS R114); None when
    # nothing replaced them. Two facts, two slots: see `first_pass_reread.py`.
    first_pass_reread: FirstPassReread | None = None
    # WHICH pass's read the track's files carry, when a later pass re-read the
    # track (TASKS R156). Written only by the merge
    # (`ui/main_window_rip._merge_shipped_track`), never by a parser, in the
    # spelling of `verified_read_chase.KEPT_*`: `first_read` (a later pass ran
    # and its read was NOT kept, so the file still holds the album pass's read
    # while the `secure_rerip_*` fields above describe the later pass's reads),
    # `securing_pass` or `verified_reread` (a later read replaced the file, and
    # the fields above describe it). "" when no later pass touched the track:
    # then the whole record is the album pass's own, as the log printed it.
    # Needed because "the reads the record describes" and "the read the file
    # holds" are two facts that only coincide when the later read was kept.
    kept_read_pass: str = ""
    # The reads this track was put together from, when no one read of it matched
    # AccurateRip and a mix of them did (TASKS R448, `rebuilt_track.py`). Written
    # only by the rebuild, never by a parser: no log of the ripper's describes the
    # file. None for every track that is one read.
    rebuilt: RebuiltFrom | None = None
    # ReplayGain / loudness tags cyanrip computed and wrote into the FLAC (a
    # dict of the raw "REPLAYGAIN_*"/"R128_TRACK_GAIN" values, as strings). The
    # JSON report is the only machine-readable record of what was tagged without
    # re-reading every file. Empty for legacy-format logs / when not present.
    replaygain: dict[str, str] = field(default_factory=dict)
    # --- absolute disc geometry, for EAC's "TOC of the extracted CD" table.
    # cyanrip prints these per track as "Start LSN:" / "End LSN:" / "Pregap LSN:"
    # (LSN == sector). EAC's Start and Length columns are derived from them
    # exactly — verified against a real EAC log of the same disc (2026-07-27).
    # None when the log didn't report them (a legacy-format or partial log).
    start_sector: int | None = None
    end_sector: int | None = None
    # The `(with offset: N)` beside `Start LSN:`: the sector this track's read
    # began at once the read offset moved it, which an error position is counted
    # from (TASKS R44, `eac_error_positions`). None where the line has no suffix:
    # the read then began at `start_sector`.
    read_start_sector: int | None = None
    # The pre-gap's LENGTH in sectors, for EAC's "Pre-gap length" row. This is a
    # DERIVED value, not a number cyanrip prints: see `pregap_start_lsn` below.
    # 0 means the ripper measured "none"; None means it reported nothing usable.
    pregap_sectors: int | None = None
    # The pre-gap's absolute START position — the number on cyanrip's
    # "Pregap LSN:" row, which is where INDEX 00 begins and is NOT a length.
    # Recorded separately because reading that row's number as a length is a real
    # shipped bug: on the reference pressing, track 2's INDEX 00 sits at LSN 14327
    # against a Start LSN of 14487, so the true gap is 160 sectors (2.13 s) and the
    # EAC-layout log archived 3 m 11 s — an 89x over-claim, and one that scales
    # with the track's position on the disc (audit, 2026-07-31). `pregap_sectors`
    # above is `start_sector - pregap_start_lsn`, which is exactly how cyanrip
    # computes the duration it prints in its own `(duration: …)` suffix.
    pregap_start_lsn: int | None = None
    # Which of the three things the ripper actually said about this track's
    # pre-gap. **`unknown` is not `none`.**
    #
    #   ""        the ripper printed no Pregap row at all
    #   "known"   a position was reported → `pregap_start_lsn` is set
    #   "none"    measured, and there is no pre-gap
    #   "unknown" the ripper TRIED and could not tell (sub-channel unreadable,
    #             or CRC mismatches) — `pregap_unknown_reason` says which
    #
    # Before this existed, `unknown` did not match the LSN pattern at all, so it
    # fell through to `pregap_start_lsn=None, pregap_sectors=None` — byte-identical
    # to a genuine "none". "We could not determine whether this track has a
    # pre-gap" and "this track has no pre-gap" are different archival claims, and
    # collapsing them is the same class of error as `Accurip: disabled` rendering
    # as "in DB, no match". Third instance of that class (2026-08-02).
    pregap_state: str = ""
    pregap_unknown_reason: str = ""
    # The pre-gap length the ripper states OUTRIGHT ("Pregap length: N frames"),
    # as opposed to the one we derive. Fork-only, and **authoritative when
    # present** — it is the only field that can express track 1, whose pre-gap is
    # the 150-frame lead-in PLUS any TOC-declared gap. On the fork's reference
    # disc track 1 reads `Pregap LSN: 0` / `Start LSN: 150` / `Pregap length: 300`,
    # and the `Gaps:` block confirms a 150-frame TOC pre-gap: 150 + 150 = 300. A
    # derivation of `start - lsn` gets 150 there and is simply wrong.
    pregap_length_frames: int | None = None
    # How the ripper found it: "TOC" (declared), "lead-in" (track 1's standard
    # two seconds), or "sub-channel" (a Q-subchannel scan found a gap the TOC does
    # NOT declare — the EAC-parity case, and the whole point of upstream PR #115).
    # Provenance we previously had to infer; empty on stock cyanrip.
    pregap_source: str = ""
    # The two counts, in frames, when the fork's `.26` searched a sub-channel
    # pre-gap twice and the searches DISAGREED: `Pregap source: sub-channel (not
    # signalled by TOC; two searches read 94 and 95 frames, the first is used)`
    # (`cyanrip@cef0f629:src/cyanrip_log.c:432-440`). First search first; the
    # first is the one ripped, cued and listed in `Gaps:`. `pregap_source` then
    # still reads `sub-channel (not signalled by TOC)`, because the provenance is
    # the same and the disagreement is a second fact in its own slot. (`.38`'s
    # form with `formatted Q left LSN N undecided, a raw P-W re-read decided it`
    # before the counts keeps that clause in `pregap_source`, as its one-search
    # line does; the counts come here the same way.)
    #
    # None is "the ripper printed no disagreement", which is three cases the log
    # cannot tell apart and we must not either: an older build that searched
    # once; the two searches agreed; or the second search did not complete. The
    # fork prints nothing in the last two (round 36 lap 1 S6), so None is never
    # "the searches agreed".
    pregap_search_frames: tuple[int, int] | None = None
    # What the sub-channel search saw, from the fork's `.27` line `Pregap search:`
    # (`pregap_search.py` says why it exists): the sectors it asked for, reads
    # that failed the CRC, frames that answered for another sector, and the
    # stretch it left undecided. It is what tells the causes of an `unknown`
    # apart. **From `.40` that stretch is printed where `pregap_reread` then
    # decided the sector too** (their round 47 lap 1 S7), so `undecided_from` is
    # the search's own record and never says the pre-gap is undecided:
    # `pregap_state` does. None is NO LINE: an older build, an image rip, a pre-gap the TOC or
    # the lead-in gave; never "no search", and never "the search was clean".
    pregap_search: PregapSearch | None = None
    # What `.38`'s raw P-W re-read of the one sector (from `.41` up to four) left
    # undecided came to (`pregap_reread.py`; the fork's round 45 lap 9 S9): the LSN, the
    # reads, how many failed the CRC or named another sector, and whether it
    # decided the sector, from `.40` also from reads one bit short of passing. None is NO LINE: an older build, or a search that
    # decided by itself; never "no re-read was needed" as a measured fact.
    pregap_reread: PregapReread | None = None
    # `.29`'s proposed lines (their round 38 lap 1; `ripper_track_notes`), each
    # None when not printed. `pregap_undecided_frames` is `Pregap length: A or B
    # frames (undecided)` as (shorter, longer): a RANGE, so `pregap_state` stays
    # `unknown` and no length is derived. `filtered`: the filters that changed
    # the audio written, so the checksums above it are of the read, not the
    # file. `ripper_cover_art`: what the ripper's log says the file holds, never
    # our own embedding (the report's `cover_art`).
    pregap_undecided_frames: tuple[int, int] | None = None
    filtered: TrackFilter | None = None
    ripper_cover_art: RipperCoverArt | None = None
    # `.30`'s `Other read:` lines (`other_reads`): each value this track's `-Z`
    # reads gave that was not kept, with how many reads gave it, in the order
    # first read, with where it differs from the kept one. Empty is NO LINE: an older build, a track read without `-Z`, or
    # reads that all agreed, never "no other read". `other_reads_not_kept` counts
    # lines past the bound, from the middle.
    other_reads: tuple[OtherRead, ...] = ()
    other_reads_not_kept: int = 0
    # --- fields that only a FORK of cyanrip fills (see the "fork-only" block in
    # parsers/cyanrip_log.py, and docs/cyanrip-fork.md Part C §2.1/§2.3).
    # The deployed cyanrip 0.9.3 prints none of these, so they stay None there and
    # every surface must behave exactly as it does today — that is the whole
    # contract: ONE Platterpus build reads both the deployed ripper and the fork.
    #
    # How long the ripper spent extracting this track, in seconds. NOT the same
    # thing as `extraction_speed` (a multiple of 1x read speed): a wall-clock
    # elapsed is what cyanrip is most likely to print, and the speed multiple is
    # what EAC's row wants. We deliberately do NOT derive one from the other —
    # see `_track_block` in eac_log_export for why that would be a guess.
    extraction_elapsed_seconds: float | None = None
    # WHEN the read this track's files carry began, from the fork's `.27` line
    # `Kept read began:    2026-10-21T09:23:27Z` (`kept_read.py` says why it
    # exists). The instant in UTC, `YYYY-MM-DDTHH:MM:SSZ`, when the state is
    # `read`. `kept_read_began_state` is `read`, `unrecognised` (a line whose
    # value is not an instant; the value is not kept as a time), or "" for NO
    # LINE: an older build, a data track, or a time the ripper could not convert.
    # "" is "not stated", never "no read", as everywhere in this dataclass.
    kept_read_began: str = ""
    kept_read_began_state: str = ""
    # The fork's proposed `Pregap sample peak:` row in track 1's block (TASKS
    # R227, `parsers/pregap_peak.py`): how loud the span before track 1 is, never ripped.
    # None when the row is absent, which is every build released so far.
    pregap_peak: PregapPeak | None = None
    # Frames of SILENCE the ripper appended to this track because it could not
    # read the disc that far ("Appended:    2 frames of silence"). cyanrip 0.9.3
    # DOES print this — on the last track, when overread is off — and we simply
    # discarded it until 2026-07-31. It is an archival-fidelity statement of the
    # first order: those final frames are fabricated, not disc audio. 0 and None
    # are different answers ("measured: none" vs "not reported"), as everywhere
    # else in this dataclass.
    appended_silence_frames: int | None = None
    # The silence in samples, which only `.36`'s form states; today's line
    # gives frames REACHED, not samples written (the fork's round 43 lap 1 S60).
    appended_silence_samples: int | None = None
    # The same before LSN 0, for a negative offset (`Prepended:`).
    prepended_silence_frames: int | None = None
    prepended_silence_samples: int | None = None
    # --- a DATA track's own facts (cyanrip 0.9.4-rc3 / fork `+platterpus.23`
    # onward, which copy a data track to a `.bin` instead of skipping it).
    #
    # The data track's CRC32, from its `CRC32:` row
    # (`cyanrip@aa45b975:src/cyanrip_log.c:540`). **Deliberately NOT
    # `copy_crc`.** `copy_crc` is the EAC CRC32 of AUDIO, and every surface
    # that reads it (the AccurateRip tally, EAC parity, the EAC-layout log's
    # Copy CRC row) would then count a data track as an audio track with a
    # checksum: the verdict's denominator, the parity comparison and the
    # logchecker's view of the disc would all move. A different quantity
    # gets a different field. "" when the log has no such row, which is every
    # audio track and every data track an older build skipped.
    data_crc32: str = ""
    # The `Sector EDC:` row's value, verbatim: `all N sectors match`, `M of N
    # sectors mismatched` or `none to check`
    # (`cyanrip@aa45b975:src/cyanrip_log.c:541-547`). Kept as the ripper's own
    # words rather than counts, because nothing here acts on the number yet and a
    # structured field with no reader is dead code that reads as coverage. ""
    # when the row is absent.
    data_sector_edc: str = ""
    # The disc's own ISRC from the `Disc ISRC:` line (`.24`+, round 35, TASKS R20):
    # the code, and `disc_isrc_state` `code`; a code the ripper did not use, `not_used`
    # with its reason (`.25`); or `none`/`unknown` with the ripper's
    # reason (the `-j` record's `isrc_disc_reason`, word for word). All "" on an
    # earlier build, which prints no such line: "not stated", never "no ISRC".
    disc_isrc: str = ""
    disc_isrc_state: str = ""
    disc_isrc_reason: str = ""
    # The `Beyond disc: N of M frames refused (written as silence)` line (`.24`+,
    # printed only under `-O`, round 35, TASKS R26): of the M frames this track
    # read from outside the disc, the N the drive refused, which the ripper wrote
    # as SILENCE. N > 0 means the track's edge holds silence that is not disc
    # audio, like `appended_silence_frames` by another path. Both None when the
    # line is absent (an earlier build, `-O` off, or a track that read nothing
    # outside the disc): "not stated", never 0.
    beyond_disc_frames_refused: int | None = None
    beyond_disc_frames: int | None = None
    # The `Session gap:` line under `End LSN:` (`.35`, the fork's round 42 lap 1
    # S7; `session_gap.read_session_gap`): the CD-Extra cut was made by
    # assumption, the last-session query having failed, so this track's End LSN
    # is not a measured session layout. None when the line is absent: an earlier
    # build, a one-session disc, or a drive that answered the query.
    session_gap: SessionGap | None = None
    # The `Filled in:` line (`.43`, the fork's US-97; `filled_in.read_filled_in`):
    # frames the library gave no audio for, read once more alone, and how many of
    # them are in the file unchecked. None when the line is absent: an earlier
    # build, or a track where nothing was filled in.
    filled_in: FilledIn | None = None
    # Every track may be out of place by a few milliseconds here, by its own counts
    # and an earlier track's in the same run (`moved_track.in_doubt`, TASKS R528).
    place_in_doubt: bool = False


@dataclass(frozen=True)
class RipLog:
    """The full parsed log."""

    log_creator: str = ""
    # cyanrip's build tag from its version banner — "release", "fork", a
    # `git describe` string. Kept out of `log_creator` deliberately: it is the ONLY
    # thing that tells an archival log which BINARY produced the rip, and two logs
    # of the same disc from an official build and a local fork can differ in
    # pre-gap metadata and peak values while both claiming "cyanrip 0.9.3.1"
    # (audit, 2026-07-31). Empty when the banner carries no parenthetical.
    ripper_build: str = ""
    creation_date: str = ""
    ripping_info: RippingInfo = field(default_factory=RippingInfo)
    tracks: tuple[TrackResult, ...] = ()
    accuraterip_summary: str = ""
    health_status: str = ""
    #: cyanrip's `Ripping errors:` count as printed (N), or None when the line
    #: was absent or its number unreadable. From the fork's `+platterpus.20` N
    #: includes paranoia's skips; see :attr:`drive_read_errors`.
    ripping_errors: int | None = None
    #: How many of N are paranoia's skips: the `(including M paranoia skips)`
    #: suffix `.20` prints, 0 for a line with no suffix (no earlier build counted
    #: skips), None for a suffix we do not recognise or no line at all.
    ripping_errors_paranoia_skips: int | None = None
    #: Every part of N the line names, each tri-state, under either wording
    #: (`ripping_error_parts`, the fork's round 41 lap 1 S16); None with no line.
    #: A part we do not recognise is kept in its ``unknown``, never dropped.
    ripping_error_parts: RippingErrorParts | None = None
    #: The failed-track count of cyanrip's `Encoder errors:` line (`.14`+): 0 for
    #: its `none` and `not applicable` arms, None when absent or unrecognised.
    encoder_failed_tracks: int | None = None
    sha256_hash: str = ""
    # cyanrip-only finish-report extras (empty/absent for legacy-format logs):
    # "Tracks ripped partially accurately: X/Y" — tracks that matched only the
    # offset-variant (see TrackResult.accuraterip_offset). This is OUR sentence,
    # derived from the per-track results rather than paraphrased from the ripper's
    # fraction, because the fraction's denominator changed meaning between fork
    # builds (cyanrip_log.render_partially_accurate_summary).
    partially_accurate_summary: str = ""
    # The ripper's own fraction, verbatim — "1/1" on builds up to e61e75a, "1/14" on
    # f5e11ba and later for the same disc. Kept alongside our sentence because a
    # rendered sentence cannot be turned back into the number the binary printed, and
    # a reader comparing two logs of one disc needs to see the raw values.
    partially_accurate_reported: str = ""
    # How many one-frame-only tracks the whole-disc LOG itself lists, per track —
    # the population the ripper's own tally above counts. A re-read can change the
    # final count afterwards, and the report must not then say the ripper's tally
    # "does not agree with this log" when it agrees exactly (2026-09-26 bundle).
    # None when the log shape does not carry per-track one-frame results.
    partially_accurate_logged: int | None = None
    # "Total time: HH:MM:SS.mmm" from the start report — the disc's AUDIO length,
    # not the rip's wall-clock (which only the GUI measures; see rip_timing).
    disc_duration: str = ""
    # cyanrip fork only: the command line the ripper itself reports receiving.
    # We separately record the argv we spawned it with; when those two disagree
    # something between us mangled an argument, and that gap was previously
    # invisible from either end.
    invoked_as: str = ""
    #: FORK-ONLY provenance, verbatim from the binary: which handshake round it
    #: was BUILT from, derived at its build time from its own round files. A build
    #: from an open-round tree says so permanently. Independent of our
    #: `handshake_approval` check, which compares banners against what *we*
    #: believe was approved — this is what their build system recorded, and it
    #: cannot be stale relative to the binary because it is compiled into it.
    handshake_note: str = ""
    #: FORK-ONLY: who the ripper was TOLD its caller was. Their log states in as
    #: many words that this is reported by the caller and not verified, so it is
    #: provenance, never verification. `not identified (no --consumer given)`
    #: until we ship the flag — itself the fact worth carrying, since a log with
    #: no consumer cannot be attributed to us at all.
    consumer: str = ""
    # The ripper's own "Rip completed:" footer. **Tri-state.** None = the footer
    # is absent, which is exactly what a killed rip's log looks like — never
    # read it as False ("finished, and reported failure"). The fork confirms
    # (handshake round 4, Q10) this footer is the only structural difference
    # between a truncated log and a short one, because the cue cannot tell.
    rip_completed: bool | None = None
    #: Where an interrupted rip stopped, verbatim — e.g. `track 1, mid-read` or
    #: `between tracks, no read in progress`. None when the log carries no such
    #: line, which is every completed rip and every log written before the fork
    #: added it (round 13, answering our round-12 ask).
    interrupted_at: str | None = None
    #: Which tracks the ripper was TOLD to extract, from its own `Tracks to rip:`
    #: line: verbatim (`all`, `1, 2, 3`; "" when the line is absent), and as numbers
    #: when it is a plain list. The numbers are None for `all`, for an absent line
    #: and for a value we do not recognise, so "no selection known" never reads as
    #: "an empty selection". This is what lets a cancelled 3-of-14 rip say 2 tracks
    #: were never extracted rather than 14 (the 2026-09-28 Full acceptance run).
    tracks_to_rip: str = ""
    tracks_to_rip_numbers: tuple[int, ...] | None = None
    rip_completed_tracks: int | None = None
    rip_completed_total: int | None = None
    #: Why it did not complete, in the ripper's own words ("interrupted by
    #: user"). Empty on a completed rip and when the footer is absent.
    rip_completed_reason: str = ""
    #: `.39` rebuilt: the tracks the person's stop file named before a whole read
    #: finished (`Track N not read whole: stopped on request …`, the fork's round
    #: 46 lap 3 S7). Not ripped, not a ripping error, and not counted by `Rip
    #: completed:`. Empty for every earlier build, which prints no such line.
    tracks_not_read_whole: tuple[int, ...] = ()
    #: FORK-ONLY. The stall watchdog's disc-level verdict, verbatim — e.g.
    #: ``none (no read exceeded 10s)``. ``""`` means the ripper did not print the
    #: line at all (stock cyanrip never does), which is a THIRD state: "no stalls
    #: measured" and "stalls not measured" are different claims and must not render
    #: the same way.
    #:
    #: Text, not a parsed count, on purpose: we have only ever seen the ``none``
    #: shape, and a regex for the populated one would encode our guess at the fork's
    #: wording. That guess is what put ``merged`` in the gap matcher for two rounds.
    read_stalls: str = ""
    #: FORK-ONLY. How many reads exceeded the stall threshold, parsed out of
    #: :attr:`read_stalls`. **Tri-state**, and all three states are real answers:
    #:
    #: * ``0`` the ripper measured and found none;
    #: * ``N > 0`` that many reads stalled — the disc needed exceptional effort, and
    #:   this is the value that raises an enumerated ``issues[]`` entry;
    #: * ``None`` not measured, not reported, or a shape we did not recognise. Stock
    #:   cyanrip lands here (it prints no line), and so does the fork's own
    #:   ``unknown (stall reporting disabled with -k 0)``.
    #:
    #: The verbatim :attr:`read_stalls` text is the authoritative record and is never
    #: replaced by this. The fork published these shapes derived from the code that
    #: prints them and pinned each with ``strcmp`` (round 7 lap 14, D1), but **no
    #: build has yet printed a populated one anywhere** — so an unrecognised shape
    #: must degrade to ``None`` beside intact text, never to ``0``.
    read_stalls_count: int | None = None
    # cyanrip's "Paranoia status counts" block (READ/VERIFY/FIXUP_ATOM/OVERLAP/…)
    # — error-correction activity. High counts explain a slow, re-read-heavy rip.
    paranoia_counts: dict[str, int] = field(default_factory=dict)
    # cyanrip's "Album Loudness Summary" block (integrated LUFS, LRA, true peak)
    # — the whole-disc loudness, as a dict of strings. Empty when absent.
    album_loudness: dict[str, str] = field(default_factory=dict)
    #: Why the album loudness rows hold no value: their `unknown (…)` reason (the
    #: fork's round 42 lap 1 S23, a run in which no audio track finished); "" if
    #: they hold values or are absent.
    album_loudness_unknown: str = ""
    # cyanrip's own log signature ("Log FUN512: <base64>") — its analogue to
    # EAC's signed log checksum. A different algorithm from `sha256_hash`, so
    # kept as its own field. Empty for legacy-format logs.
    log_checksum: str = ""
    # The MusicBrainz Disc ID (cyanrip's "DiscID:" line) and the freedb/CDDB
    # Disc ID ("CDDB ID:"). BOTH are computed purely from the disc's Table Of
    # Contents, so they are the truest "is this the SAME physical disc?" key —
    # stable across re-rips and independent of any MusicBrainz *release* edit
    # (which the release id is not). The re-rip comparison (rip_compare) keys on
    # the MB Disc ID first, so these are surfaced into the JSON report's `rip`
    # block. Empty for legacy-format logs / when cyanrip didn't print them.
    disc_id: str = ""
    cddb_id: str = ""
    # The disc's MCN (catalogue number) from cyanrip's `Disc MCN:` row, as a state:
    # the 13 digits, the ripper's `none`/`unknown` with its reason, a shape kept as
    # `unrecognised`, or `not_present` (`disc_mcn.py`). Not a TOC fact: a disc
    # identity the pressing carries, printed by both a rip and `-I`.
    disc_mcn: DiscMcn = field(default_factory=DiscMcn)
    # `.37`'s rows (`parsers/cyanrip_run_notes.py`): `Output folder:`, the folder
    # each output format wrote, in `-o`'s order (empty on every older build);
    # `Tray lock:`, under `--lock-tray` only (`not_present` without it); and the
    # tags a naming-scheme warning named, a warning the rip went on through.
    output_folders: tuple[str, ...] = ()
    tray_lock: TrayLock = field(default_factory=TrayLock)
    # `.40`'s `Lock at exit:`, the drive's lock state at the end, wherever the lock
    # was held at the open; `not_present` without one, never "not held".
    lock_at_exit: LockAtExit = field(default_factory=LockAtExit)
    # `.42`'s `Speed at exit:` as printed (TASKS R475); "" where it was not.
    speed_at_exit: str = ""
    # `.42`'s `Final tags:` and the files its last step failed on (TASKS R515);
    # None where the log states neither, never "every file has them".
    final_tags: FinalTags | None = None
    # The lines a disc that leaves mid-rip brings (`media_change.py`, TASKS R439).
    media_change: MediaChange = field(default_factory=MediaChange)
    naming_scheme_warnings: tuple[str, ...] = ()
    # The disc's AccurateRip ID, verbatim from cyanrip's `AccurateRip ID:` row:
    # three 8-digit hex words, `id1-id2-cddb`
    # (`cyanrip@aa45b975:src/cyanrip_log.c:1007`, format `%08x-%08x-%08x`). The
    # key the ripper's AccurateRip request was made under, so two logs of one disc
    # that disagree here asked the database about different discs, whatever their
    # per-track results say. Printed from cyanrip 0.9.4-rc3 / the fork's
    # `+platterpus.23`; "" for every earlier build and every legacy-format log.
    accuraterip_disc_id: str = ""
    # The disc-level AccurateRip lookup answer, verbatim: `found`, `not found`,
    # `mismatch`, `error` or `disabled` (`cyanrip@3861b266:src/cyanrip_log.c:1037-1041`).
    # "" when the line was not printed (a legacy-format log). The per-track
    # `Accurip:` row cannot tell `error` from `not found`; this line can.
    accuraterip_disc_status: str = ""
    # The MusicBrainz RELEASE id the ripper resolved and USED, read off its own
    # header — NOT the id we sent, which is the point. We hand the whole tag set as
    # one colon-delimited `-a` blob, so this is the witness that its parse of that
    # blob put our release id where we meant it to go; `Invoked as:` can only show
    # what it received. A disagreement with `disc.musicbrainz_release_id` is a
    # finding, and the report raises it as one. Empty for legacy-format logs, and empty
    # whenever no release id reached the ripper (an unknown-disc rip).
    release_id: str = ""
    # True when the log text itself is evidence that the ripper was killed while
    # still writing it — NOT merely that the rip was cancelled.
    #
    # cyanrip opens its logfile block-buffered, so a completed track's record
    # only reaches disk when a 4 KiB stdio block fills or the process exits
    # cleanly. Kill it and the tail of the buffer is lost. On the rig
    # (2026-08-01) that produced a file of exactly 4096 bytes ending mid-token at
    # `REPLAYGAIN_TRACK_GA`: track 3 had completed and verified against
    # AccurateRip at confidence 200, and was absent from every artifact
    # Platterpus wrote. The data was never lost — it was in our captured stdout
    # the whole time — but the report was built from the file.
    #
    # This flag exists because the *silence* was the real defect. A truncated
    # log is indistinguishable, from the parse alone, from a rip that simply
    # stopped earlier: both yield fewer tracks and no finish report. Saying so
    # turns "12 tracks were never ripped" (wrong, and unfalsifiable) into "this
    # log was cut off, so what it does NOT say proves nothing".
    log_truncated: bool = False
    # Set when the LAST track block was the one cut off — its record claims a
    # status and a CRC but never reached its `File(s):` line. That track's data
    # is present but incomplete, which is a different problem from a track that
    # is missing outright, and a consumer counting "verified" tracks should know.
    last_track_incomplete: bool = False
    # Every line of the log the ripper's diagnostic matcher recognises
    # (`ripper_error_lines.RIPPER_ERROR_RE`, secure re-read verdicts excluded),
    # verbatim: head and tail kept when there are many, `ripper_error_lines_total`
    # counting all of them so an elision is never silent. Read by `rip_health`,
    # which compares them with the `Ripping errors:` summary (2026-10-21).
    ripper_error_lines: tuple[str, ...] = ()
    ripper_error_lines_total: int = 0
    # The files the fork's `.27` footer says a failed encoder did not write
    # whole (`    not written whole: <path>`, below `Encoder errors:`;
    # `written_whole.py`). Verbatim paths, each bounded, head and tail kept, with
    # `not_written_whole_total` counting every file so an elision is never
    # silent. Empty on a build that prints no such line: "not stated", never
    # "every file written whole".
    not_written_whole: tuple[str, ...] = ()
    not_written_whole_total: int = 0
    # Those of them `.42` says it emptied because the disk was full (TASKS R525).
    emptied_for_room: tuple[str, ...] = ()
    # `.29`'s proposed `Secure re-reads:` footer line (`secure_rereads_footer`);
    # None when not printed, never "every track converged". Not a read error.
    secure_rereads: SecureRereads | None = None
    # Lines of cyanrip's log that no rule read, counted and sampled (head
    # and tail, bounded, screened; `parsers/cyanrip_unclaimed.py`, TASKS R405).
    # Total None = not counted (another parser), never "every line was read".
    unrecognised_lines: tuple[str, ...] = ()
    unrecognised_lines_total: int | None = None

    @property
    def drive_read_errors(self) -> int | None:
        """The reads the DRIVE failed, as far as the log can say. None = not stated.

        cyanrip's `Ripping errors:` count is not only the drive's. On the fork it is
        ``total_error_count`` plus paranoia's skips (`crip_ripping_errors()`,
        ``cyanrip@0c692ed:src/cyanrip_main.h:530-547``), and ``total_error_count``
        holds reads the drive failed or returned nothing for
        (``cyanrip@0c692ed:src/cyanrip_main.c:600-617``), each failed encoder
        (``:3054-3055``, since their round 21), and, only on a run that aborted,
        the operational error that aborted it. So this is N minus the skips minus
        the failed encodes, floored at 0: on a completed rip, exactly the drive's.

        None when the log has no `Ripping errors:` line, or a skip suffix we cannot
        read, because subtracting an unknown would state a number we do not have.
        An unrecognised `Encoder errors:` arm counts as no failed encodes; the
        read-speed ladder refuses a pass with a failed encode on its own account.
        One output per rip (`-o flac`), so one failed encode per failed track.
        """
        if self.ripping_errors is None or self.ripping_errors_paranoia_skips is None:
            return None
        encoder = self.encoder_failed_tracks or 0
        parts = self.ripping_error_parts
        if parts is not None and parts.form == FORM_NAMED and parts.unknown_total == 0:
            # `.36` names every part (the fork's round 42 lap 1 S12), and most are
            # not the drive's: a cover-art write, a refused argument, an encoder.
            # Counted as drive errors they would step the read-speed ladder down
            # and re-rip a disc slower for a fault no read caused (TASKS R193).
            # The encoder failure is named once in the parts and once on the
            # `Encoder errors:` line, so the larger of the two is taken, never both.
            not_drive = sum(getattr(parts, name) or 0 for name in NOT_DRIVE_PARTS)
            encoder = max(encoder, parts.encoders_failed or 0)
            return max(
                0,
                self.ripping_errors
                - self.ripping_errors_paranoia_skips
                - not_drive
                - encoder,
            )
        return max(
            0, self.ripping_errors - self.ripping_errors_paranoia_skips - encoder
        )


# --- AccurateRip "is this track verified?" — the ONE shared definition -------
#
# Every UI surface that reports trust (the verdict banner, the disc-info panel,
# the status-line fidelity summary) MUST agree on what "verified" means, or two
# panes on the same screen can contradict each other — which destroys the
# "prove it" promise. These two pure, Qt-free helpers are that single source of
# truth; they live here because this module owns the AR dataclasses.


def accuraterip_is_match(ar: object) -> bool:
    """True when one AccurateRip result is a positive database match.

    AccurateRip *confidence* is how many submitted rips share this track's CRC,
    so a genuine match is always ``>= 1``; a "not present"/"no match" track has
    confidence ``None`` (or, in some logs, ``0``). Keying on ``confidence >= 1``
    is therefore **format-agnostic and honest**: it counts the legacy format's
    "Found, exact match" and cyanrip's "accurately ripped, confidence N" the
    same way (cyanrip's text has no "exact match" substring — a string check
    would silently miss every cyanrip verification), and it can only ever
    under-claim, never fabricate a match. Reads via ``getattr`` so it accepts
    any AR-result shape and never raises.

    **An all-zero local CRC can never be a match, whatever the confidence says.**
    cyanrip prints a caveat on that line and without this guard it parsed as a
    confidence-200 positive. It matters most on the offset-variant row, where a
    silent or absent track yields `Accurip 450: 00000000` and the cell then
    announced a partially-accurate match for audio nothing was compared against.
    Keying on the zero CRC rather than on cyanrip's wording is the stronger
    invariant: it also covers a backend that omits the caveat (audit, 2026-07-31).

    **That choice has now been paid off, and the wording it avoided has already
    moved.** This docstring used to quote the caveat as *"match found, confidence
    200, but a checksum of 0 is meaningless"*; the fork's round-14 acceptance spec
    reports it reworded to *"no comparison possible, a checksum of 0 is
    meaningless"*, because the old text asserted a match it could not have
    established. A string check written in July would have broken in August. The
    example is dropped rather than updated: quoting a producer's exact wording
    inside a function that deliberately does not depend on it is how the next
    reader concludes it does.
    """
    if ar is None:
        return False
    local_crc = getattr(ar, "local_crc", None)
    # All zeros (any width, with or without a `0x` prefix). The `strip()` must be
    # guarded by a non-empty check: `"".strip("0Xx")` is also `""`, and an EMPTY
    # CRC means "not reported" — a legacy-format log can carry a real match without one,
    # so treating empty as zero would silently discard genuine verifications. This
    # is under-claiming, which is the direction that costs the user trust in a
    # correct rip, so it is as much a bug as the over-claim above.
    if isinstance(local_crc, str) and local_crc and local_crc.strip("0Xx") == "":
        return False
    confidence = getattr(ar, "confidence", None)
    return confidence is not None and confidence >= 1


def track_accuraterip_verified(track: object) -> bool:
    """True when either of a track's AccurateRip checks is a positive match."""
    return accuraterip_is_match(
        getattr(track, "accuraterip_v1", None)
    ) or accuraterip_is_match(getattr(track, "accuraterip_v2", None))


# --- Per-track read-effort ("this track was hard to read") -------------------
#
# A rip can be reported with zero *hard* errors yet still have needed heavy
# re-reading on a marginal region — the earliest in-rip hint that a track's
# audio may not be reproducible. cyanrip exposes two per-track signals we can
# read from the log today:
#
#   * ``rip_count`` — how many passes the drive took ("(after N rips)"). 1 is a
#     clean single pass; a higher number means the paranoia layer had to re-read.
#   * ``secure_rerip_converged`` — for a ``-Z N`` secure re-read, whether N+1
#     reads' checksums ever agreed. False = it hit the repeat limit before they
#     did (two reads MAY have matched) — the reliable "this region isn't reading
#     stably" flag (cyanrip's whole-disc "Ripping errors" stays 0 even then).
#
# NOTE this is a *complement* to, not a replacement for, the cross-rip
# comparison (rip_compare): a disc whose paranoia settles on ONE (wrong) answer
# per pass — no re-reads, no -Z — shows rip_count 1 and converged None, so this
# helper won't flag it. Kept honest in the docs so nobody reads a clean
# read-effort result as "provably reproducible".
#
# **CORRECTED 2026-08-24.** This note used to end "...or per-track paranoia
# counts, which cyanrip only emits disc-wide today (a tracked upstream
# JSON-output ask)". That was false, and the artifact refuting it was committed
# in this repository: the fork's own reference log carries **fourteen** per-track
# `Paranoia status counts:` blocks against one disc-level block, because we asked
# for them (W1) and they built them. Our parser dropped all fourteen — its header
# pattern was anchored at column 0 and theirs are indented — so nobody looking at
# a parsed log could see they existed, and this comment then explained the
# absence as an upstream gap. A missing feature and a dropped field read
# identically from inside the parser; only the artifact tells them apart
# (`CLAUDE.md`: am I answering from the artifact, or from my memory of it?).
#
# They are parsed now and land on `TrackResult.paranoia_counts`. Using them to
# strengthen the flag above is deliberately NOT done here: it needs a threshold,
# a threshold needs evidence from more than one disc, and inventing one would
# swap a documented gap for an undocumented guess. `TASKS.md` carries the
# follow-up now that the data is actually available.

# A track needing this many passes (or more) is called out as "unusually heavy
# re-reading" WHEN NOTHING ELSE ESTABLISHES WHAT A NORMAL PASS COUNT IS. 2
# passes (one re-read) is common and benign on real hardware, so the floor is 3
# to flag genuinely stubborn regions, not ordinary paranoia.
#
# **That reasoning only holds where a re-read is EXCEPTIONAL** — dynamic mode,
# where cyanrip reads once and re-reads only what looks shaky. Under a UNIFORM
# secure re-read (``-Z N``, our ``archival`` goal) re-reading is what was
# ORDERED, and the arithmetic makes this constant useless: ``-Z 2`` counts
# matches AGAINST an established checksum, so the cheapest possible track costs
# **three** reads —
#
#     Repeating ripping (0 out of 2 matches for current checksum 4F2EDD18)
#     Repeating ripping (1 out of 2 matches for current checksum 4F2EDD18)
#     Done; (2 out of 2 matches for current checksum 4F2EDD18)
#
# — and ``-r 3`` caps it at three, so *every* track reads exactly three times no
# matter how clean the disc is. Measured on the 2026-09-22 acceptance run: all
# 14 tracks logged ``(after 3 rips)`` and 12 of them converged, and all 14 were
# reported as needing "unusually heavy re-reading" in the archival record. The
# flag was not mis-tuned; in that mode it could not discriminate at all, and
# the 14-of-14 was decided before the disc went in.
#
# So the floor is taken FROM THE RIP where the rip establishes one. "Unusually"
# is a comparative word and this used to implement it as an absolute.
HEAVY_REREAD_THRESHOLD: int = 3


def uniform_reread_baseline(rip_log: object) -> int | None:
    """How many reads this rip cost on a track that gave no trouble at all.

    Under a uniform ``-Z N`` re-read every track pays a fixed toll, so the
    cheapest CONVERGED track measures that toll — read off the artifact rather
    than re-derived from our config, which is the same reason
    ``rip.invoked_as`` is taken from the log. None when no track converged
    (nothing to measure), which puts ``track_read_effort_flag`` back on the
    absolute floor. Pure; never raises.
    """
    counts = [
        count
        for track in getattr(rip_log, "tracks", ()) or ()
        if getattr(track, "secure_rerip_converged", None) is True
        and isinstance(count := getattr(track, "rip_count", None), int)
    ]
    return min(counts) if counts else None


def track_read_effort_flag(track: object, *, baseline_reads: int | None = None) -> bool:
    """True when a track shows a read-effort warning sign.

    Either its secure re-read never converged (``secure_rerip_converged`` is
    False, or the first pass's was, kept on ``first_pass_reread`` when a
    securing read replaced it) — the reliable signal, the only one under a
    uniform re-read — or it needed more passes than this rip's own floor.

    ``baseline_reads`` is what a trouble-free track cost in the same rip (see
    :func:`uniform_reread_baseline`); a track only counts as heavy when it went
    PAST that. Left None, the absolute ``HEAVY_REREAD_THRESHOLD`` applies, which
    is right for a dynamic rip where the floor is one read. Reads via
    ``getattr`` so it accepts any track shape and never raises.
    """
    if getattr(track, "secure_rerip_converged", None) is False:
        return True
    if did_not_converge(track):  # a first pass a securing read replaced (R114)
        return True
    rip_count = getattr(track, "rip_count", None)
    if not isinstance(rip_count, int):
        return False
    if baseline_reads is None:
        return rip_count >= HEAVY_REREAD_THRESHOLD
    return rip_count > baseline_reads


def tracks_needing_heavy_reread(rip_log: object) -> list[int]:
    """Return the 1-based numbers of tracks that showed a read-effort warning.

    The results-pane footnote and the report's ``read_effort`` issue both read
    this, so they can never disagree. Pure; never raises."""
    baseline = uniform_reread_baseline(rip_log)
    flagged: list[int] = []
    for track in getattr(rip_log, "tracks", ()) or ():
        if track_read_effort_flag(track, baseline_reads=baseline):
            number = getattr(track, "number", None)
            if isinstance(number, int):
                flagged.append(number)
    return flagged


# --- Line-level regexes -----------------------------------------------------

# Top-level section line, e.g. "Tracks:" or "Conclusive status report:".
_TOP_LEVEL_SECTION = re.compile(r"^(?P<name>\w[\w\s]*?):\s*$")

# A track header is JUST a number and a colon, indented. The colon must
# be followed by nothing but whitespace — that's how it differs from a
# normal field line.
_TRACK_HEADER = re.compile(r"^\s+(?P<number>\d+):\s*$")

# AccurateRip v1/v2 sub-section header. Same "nothing after the colon"
# discipline.
_AR_HEADER = re.compile(r"^\s+AccurateRip v(?P<version>\d+):\s*$")

# A general "Key: value" line. `value` may be empty (some fields like
# Pre-emphasis are emitted with an empty value). Captured greedily, as
# `(?:\S(?:.*\S)?)?`, not as a lazy `.*?` before `\s*$`, which re-scanned a blank
# run once per character and was quadratic in it (2026-10-06); both read every
# line the same way (`tests/test_regex_rewrites_read_the_same.py`).
_FIELD = re.compile(
    r"^(?P<indent>\s+)(?P<key>[\w][\w\s\-]*?):\s*(?P<value>(?:\S(?:.*\S)?)?)\s*$"
)

_SPEED = re.compile(r"^(?P<value>-?\d+(?:\.\d+)?)\s*X\s*$")
_QUALITY = re.compile(r"^(?P<value>-?\d+(?:\.\d+)?)\s*%\s*$")

# Mapping from section name (as it appears in the log) to internal state.
_SECTION_NAMES: dict[str, str] = {
    "Ripping phase information": "ripping",
    "CD metadata": "metadata",
    "TOC": "toc",
    "Tracks": "tracks",
    "Conclusive status report": "status",
}


def parse_rip_log(text: str) -> RipLog:
    """Parse the full text of a legacy-format `.log` file.

    Tolerates absent fields and unexpected lines. Returns a RipLog with
    whatever could be extracted; never raises on malformed input.
    """
    log_creator = ""
    creation_date = ""
    sha256 = ""

    ripping_data: dict[str, str] = {}
    status_data: dict[str, str] = {}

    tracks: list[TrackResult] = []
    current_track: _MutableTrack | None = None
    current_ar: int | None = None

    section: str | None = None  # one of _SECTION_NAMES values, or None.

    for line in text.splitlines():
        # Top-of-file metadata: simple "Key: value" lines at column 0.
        if line.startswith("Log created by:"):
            log_creator = line.split(":", 1)[1].strip()
            continue
        if line.startswith("Log creation date:"):
            creation_date = line.split(":", 1)[1].strip()
            continue
        if line.startswith("SHA-256 hash:"):
            sha256 = line.split(":", 1)[1].strip()
            continue

        # Top-level section header switches state. Note: track headers
        # like "  1:" are indented and won't match this column-0 regex.
        top = _TOP_LEVEL_SECTION.match(line)
        if top and not line.startswith(" "):
            name = top.group("name").strip()
            # Flush in-flight track when leaving the tracks section.
            if section == "tracks" and current_track is not None:
                tracks.append(current_track.build())
                current_track = None
            section = _SECTION_NAMES.get(name)
            current_ar = None
            continue

        if section == "ripping":
            field_match = _FIELD.match(line)
            if field_match:
                ripping_data[field_match.group("key").strip()] = field_match.group(
                    "value"
                ).strip()
            continue

        if section == "status":
            field_match = _FIELD.match(line)
            if field_match:
                status_data[field_match.group("key").strip()] = field_match.group(
                    "value"
                ).strip()
            continue

        if section == "tracks":
            # Track header is just "  N:" with nothing after.
            header = _TRACK_HEADER.match(line)
            if header:
                if current_track is not None:
                    tracks.append(current_track.build())
                # An unusable track number drops the block entirely rather than
                # opening one under a guessed number: `TrackResult.number` is the
                # key every consumer joins on (the verdict, the report, the
                # per-track CRC comparison), so a fabricated number would file
                # this track's results against a different track.
                number = int_or_none(header.group("number"), field="rip-log track")
                current_track = None if number is None else _MutableTrack(number=number)
                current_ar = None
                continue

            ar = _AR_HEADER.match(line)
            if ar and current_track is not None:
                # Same reasoning one level down: the version keys this track's AR
                # sub-dict, so an unusable one skips the sub-section instead of
                # merging v1 and v2 results under a made-up key.
                current_ar = int_or_none(
                    ar.group("version"), field="rip-log AccurateRip version"
                )
                if current_ar is None:
                    continue
                current_track.ar[current_ar] = {}
                continue

            field_match = _FIELD.match(line)
            if field_match and current_track is not None:
                key = field_match.group("key").strip()
                value = field_match.group("value").strip()
                indent = len(field_match.group("indent"))
                # AR sub-fields are indented further than track-level
                # ones (6 spaces vs 4). Once we see a 4-indent field
                # after AR fields, we've left the AR block.
                if current_ar is not None and indent >= 6:
                    current_track.ar[current_ar][key] = value
                else:
                    current_track.fields[key] = value
                    current_ar = None
                continue

        # CD metadata and TOC sections are not used by the GUI; ignore.

    # Flush a track that wasn't followed by a status section.
    if current_track is not None:
        tracks.append(current_track.build())

    return RipLog(
        log_creator=log_creator,
        creation_date=creation_date,
        ripping_info=_build_ripping_info(ripping_data),
        tracks=tuple(tracks),
        accuraterip_summary=status_data.get("AccurateRip summary", ""),
        health_status=status_data.get("Health status", ""),
        sha256_hash=sha256,
    )


# --- In-flight track accumulator -------------------------------------------


class _MutableTrack:
    """Mutable scratch struct used while a track section is being parsed.

    Lives only inside parse_rip_log(); the final immutable record is
    produced by .build() at flush time.
    """

    def __init__(self, number: int) -> None:
        self.number: int = number
        self.fields: dict[str, str] = {}
        # ar[version] -> {Result, Confidence, Local CRC, Remote CRC}
        self.ar: dict[int, dict[str, str]] = {}

    def build(self) -> TrackResult:
        return TrackResult(
            number=self.number,
            filename=self.fields.get("Filename", ""),
            peak_level=_parse_float(self.fields.get("Peak level")),
            pre_emphasis=_parse_yes_no(self.fields.get("Pre-emphasis")),
            extraction_speed=_parse_with_pattern(
                self.fields.get("Extraction speed"), _SPEED
            ),
            extraction_quality=_parse_with_pattern(
                self.fields.get("Extraction quality"), _QUALITY
            ),
            test_crc=self.fields.get("Test CRC", ""),
            copy_crc=self.fields.get("Copy CRC", ""),
            status=self.fields.get("Status", ""),
            accuraterip_v1=_build_ar(1, self.ar.get(1)),
            accuraterip_v2=_build_ar(2, self.ar.get(2)),
        )


def _build_ar(version: int, raw: dict[str, str] | None) -> AccurateRipResult | None:
    if raw is None:
        return None
    return AccurateRipResult(
        version=version,
        result=raw.get("Result", ""),
        confidence=_parse_int(raw.get("Confidence")),
        local_crc=raw.get("Local CRC") or None,
        remote_crc=raw.get("Remote CRC") or None,
    )


def _build_ripping_info(data: dict[str, str]) -> RippingInfo:
    return RippingInfo(
        drive=data.get("Drive", ""),
        extraction_engine=data.get("Extraction engine", ""),
        defeat_audio_cache=_parse_yes_no(data.get("Defeat audio cache")),
        read_offset_correction=_parse_int(data.get("Read offset correction")),
        overread_lead_out=_parse_yes_no(data.get("Overread into lead-out")),
        gap_detection=data.get("Gap detection", ""),
        cd_r_detected=_parse_yes_no(data.get("CD-R detected")),
    )


# --- Tiny value parsers -----------------------------------------------------


def _parse_int(s: str | None) -> int | None:
    if s is None or not s.strip():
        return None
    try:
        return int(s)
    except ValueError:
        return None


def _parse_float(s: str | None) -> float | None:
    if s is None or not s.strip():
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _parse_yes_no(s: str | None) -> bool | None:
    """Recognize Yes/No, True/False, true/false. Empty/unknown → None."""
    if s is None:
        return None
    normalized = s.strip().lower()
    if normalized in ("yes", "true"):
        return True
    if normalized in ("no", "false"):
        return False
    return None


def _parse_with_pattern(s: str | None, pattern: re.Pattern[str]) -> float | None:
    """Extract the float `value` named-group from `pattern` applied to `s`."""
    if s is None:
        return None
    match = pattern.match(s.strip())
    if not match:
        return None
    return float(match.group("value"))


def secure_rerip_tracks_scoped(parsed: RipLog) -> int:
    """How many track blocks carry cyanrip's ``Scope:`` line.

    **The single predicate for "was the secure re-read GENUINELY exercised?", and
    it exists because two surfaces were about to answer it with two keys.**
    ``rig_check._report_paranoia_scope`` renders *"secure re-read genuinely
    exercised: YES"* off this count, and section N of the acceptance script
    declares that line to be its pass criterion — but that row is ``INFO``, so
    **nothing graded it**: a rip where ``-Z`` did nothing passed §N (2026-09-05).

    The fix is a graded verb, and the trap in writing one is to re-derive the
    answer from a different field — ``rip_count``, or ``secure_rerip_converged``
    — which is how two surfaces come to disagree about one question while both
    tests pass. `CLAUDE.md`: *one predicate, N callers, where the caller
    delegates rather than restating.* So the report and the assertion read the
    same number from the same place.

    Why ``Scope:`` and not a counter: a paranoia counter can be non-zero on an
    ordinary single-pass read, so it answers *"did the reader retry?"*. The
    ``Scope:`` line is emitted per track when a re-read pass actually ran, which
    is the question ``-Z`` is being tested for.

    Returns a count rather than a bool so a caller can report *how many of how
    many* — "1 of 14" and "14 of 14" are different facts about a disc, and
    collapsing them to ``True`` throws away the one a reader wants.
    """
    return sum(1 for track in parsed.tracks if track.paranoia_scope)
