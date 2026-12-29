"""Parse cyanrip's rip log into the shared RipLog record.

cyanrip writes a per-album ``Album name.log`` next to the FLACs (one per
output format). Its content mirrors what cyanrip prints to stdout — the
start report, one block per track, and a finish report. Exact format
strings verified against cyanreg/cyanrip master ``src/cyanrip_log.c``:

    cyanrip 0.9.3.1 (...)
    Drive used:     PIONEER BD-RW   BDR-209D (revision 1.10)
    Offset:         +667 samples
    ...
    Track 5 ripped and encoded successfully!
      Preemphasis:   none detected
        Duration:    03:51.44
      EAC CRC32:     A1B2C3D4 (after 2 rips)
      Accurip:       found in database (max confidence: 3)
        Accurip v1:  12345678 (accurately ripped, confidence 3)
        Accurip v2:  9ABCDEF0 (not found, either a new pressing, or bad rip)
    ...
    Tracks ripped accurately: 15/16
    Ripping errors: 0
    Ripping finished at 2026-06-09 12:34:56

We reuse the shared dataclasses in `parsers/rip_log.py` (`RipLog`, `TrackResult`,
`AccurateRipResult`) so the GUI's results table, disc panel, and fidelity
summary read one shape, whichever log format it came from. Mapping notes:

* cyanrip computes ONE EAC CRC32 per track (no legacy-format test+copy
  dual read) — it lands in ``copy_crc`` and ``test_crc`` stays empty, so
  the fidelity summary can tell the two verification models apart.
* `health_status` is normalized to the legacy format's "No errors occurred"
  phrasing when cyanrip reports 0 ripping errors, so downstream string
  checks behave the same.

Like every parser of external output, this must never raise on arbitrary
text — it degrades to empty fields (institutional rule, docs/testing.md).

**How to read the code below.** The disc-level rows ("Label: value", one line,
no surrounding state) are matched by ORDERED TABLES of (pattern → handler)
entries, so the set of lines we understand is *data* rather than the shape of an
if-chain — see the long comment above ``_RULES_BEFORE_GAPS`` for why that matters
here specifically, and ``_IGNORED_DISC_LINES`` for the rows we skip on purpose.
The section-scoped parsing (the ``Gaps:`` two-liner, ``Paranoia status counts:``,
``Album Loudness Summary:``, the per-track block) stays as explicit control flow,
because those blocks change what the FOLLOWING lines mean.

**Forward compatibility with the maintainer's cyanrip fork (2026-07-31).** Some
lines below exist only in a *future* cyanrip — the ones
``docs/cyanrip-fork.md`` Part C asks upstream for (a per-track sample
peak, a per-track elapsed/speed, the ``-Z`` convergence verdict written into the
log file, and a C2 line that states *use* rather than *capability*). They are
parsed here **before** they exist, on purpose and under one hard rule:

    *absent means absent.* A field no ripper reported stays ``None``, and every
    surface then renders exactly what it renders today.

That rule is not tidiness — AppImage users run the **deployed cyanrip 0.9.3**,
which will never print these lines, so one build has to be correct against both.
Each fork-only pattern is marked ``FORK-ONLY`` with the shape it expects, and
every one of them has a test proving today's real logs are unchanged. The one
line in this group that cyanrip 0.9.3 *does* already print is
``Appended:  N frames of silence``, which we simply discarded until now.
"""

from __future__ import annotations

import logging
import re
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from typing import Final

from platterpus import (
    accurate_stream_measured,
    c2_declaration,
    diagnostics,
    disc_mcn,
    inbound_text,
    kept_read,
    media_change,
    pregap_reread,
    pregap_search,
    reread_limit,
    ripper_error_lines,
    ripper_line_wordings,
    ripping_error_parts,
    secure_rereads_footer,
)
from platterpus import filled_in as _filled_in
from platterpus import moved_track as _moved_track
from platterpus import other_reads as _other
from platterpus import reread_ar_overrule as _ar_overrule
from platterpus import ripper_track_notes as _notes
from platterpus import session_gap as _session_gap
from platterpus.data_tracks import DATA_TRACK_MARKER
from platterpus.diagnostics import bounded_chars
from platterpus.one_frame_match import count_sentence
from platterpus.parsers import cyanrip_disc_blocks as _blocks
from platterpus.parsers import cyanrip_echo_guard as _echo
from platterpus.parsers import cyanrip_final_tags as _final_tags
from platterpus.parsers import cyanrip_run_notes as _run_notes
from platterpus.parsers import pregap_peak as _pregap_peak
from platterpus.parsers.cyanrip_preemphasis import PREEMPHASIS_LABEL, preemphasis_text
from platterpus.parsers.cyanrip_unclaimed import TrackDetail, UnclaimedLines
from platterpus.parsers.rip_log import (
    ACCURATE_STREAM_DECLARED_SUPPORTED,
    ACCURATE_STREAM_DECLARED_UNSUPPORTED,
    ACCURATE_STREAM_UNKNOWN,
    DRIVE_FACT_NOT_PRESENT,
    DRIVE_FACT_UNRECOGNISED,
    RECORDABLE_CDR,
    RECORDABLE_CDROM,
    RECORDABLE_CDRW,
    RECORDABLE_UNKNOWN,
    AccurateRipResult,
    LimitKeptRead,
    RereadAgreement,
    RipLog,
    RippingInfo,
    TrackResult,
    accuraterip_is_match,
)
from platterpus.pregap_reread import PregapReread
from platterpus.pregap_search import PregapSearch
from platterpus.reread_limit import RereadLimitStop

# THE shared "int() that cannot raise" guard. This module used to carry a private
# copy (`_int_or_none`) — it was the module the hole was found in, and the fix was
# applied here and then centralised in `safe_int` for every other parser. Keeping
# a second implementation alive meant the one place the rule was learned was the
# one place that did not follow it, and its warnings could not name the field.
# See safe_int.py's docstring for why the guard exists at all (CPython refuses a
# digit run longer than 4300 characters, and a `\d+` group is unbounded).
from platterpus.safe_int import int_or_none, present_int_or_none
from platterpus.written_whole import PathSample

log = logging.getLogger(__name__)

# First meaningful line of any cyanrip log/output: "cyanrip 0.9.3.1 (tag)".
# The trailing parenthetical is cyanrip's build tag — "(release)", "(fork)", a
# `git describe` string. Captured into its own field rather than folded into
# `log_creator`, which would change both committed reference logs' value. It is
# the ONLY thing that distinguishes a rip by an unreviewed local build from one
# by official 0.9.3.1, and two such logs of the same disc can carry materially
# different pre-gap metadata and peak values (audit, 2026-07-31).
_HEADER = re.compile(r"^cyanrip\s+(?P<version>\S+)(?:\s+\((?P<build>[^)]*)\))?")

#: How many leading non-blank lines this predicate will look at for the banner.
#:
#: **Not 1, and the reason is a change the fork has told us is coming.** Their
#: round-15 lap 14 §5 holds an item for round 16: *"a logfile's first line is not
#: always the fork banner"* when a naming-scheme argument carries invalid UTF-8,
#: because the complaint about the argument is emitted first. Today every cyanrip
#: log opens with its banner, so a one-line predicate is correct at the pin — and
#: the moment that item lands, a perfectly valid cyanrip log gets routed to the
#: **legacy-format** parser and yields **zero tracks from a fourteen-track disc**, with no
#: error anywhere. That exact zero-track parse happened here on 2026-09-05 from a
#: different cause, so this is not a hypothetical failure mode.
#:
#: Bounded rather than unbounded: an unbounded scan would call any document
#: containing a `cyanrip …` line a cyanrip log, and the legacy guard below is a
#: positive check on the other format rather than a bet that ours appears first.
_BANNER_SEARCH_LINES: Final[int] = 5

#: The legacy log format's own first line ("Log created by: <ripper> X.Y.Z …", see
#: `parsers/rip_log.py`). Checked explicitly so widening the window above can never
#: reclassify a legacy-format log, whatever it happens to mention further down.
#: The ripper's name below is the literal text that format writes, so it is the
#: one place in the parsers that has to spell it.
_LEGACY_HEADER: Final[re.Pattern[str]] = re.compile(
    r"^Log created by:\s*whipper\b", re.IGNORECASE
)

# --- How a "Label:   value   " line captures its value -----------------------
#
# Every pattern below whose value runs to the end of the line captures it
# GREEDILY, in one of two shapes, and never with a lazy `.*?` or `.+?` in front
# of the trailing `\s*$`:
#
#   \S(?:.*\S)?            a value that starts and ends with a non-blank character
#   \S(?:.*\S)?|[^\S\n]    the same, where the old form was `.+?`: a line whose
#                          value is ALL blanks still captures one blank, as `.+?`
#                          did, so nothing downstream sees a different answer
#
# A bounded value keeps its bound: `\S.{0,N}?` became `\S(?:.{0,N-1}\S)?`, which
# admits the same N+1 characters (`_INVOKED_AS`, `_PREGAP_SOURCE`).
#
# Why (2026-10-05): a lazy capture followed by `\s*$` re-scans the whole run of
# blanks after every character it adds, so its cost is QUADRATIC in the length of
# a blank run inside the value. `Read stalls:` took 344 ms on one line with 8,000
# spaces inside the value, and `inbound_text.MAX_LINE_CHARS` admits lines of
# 65,536 characters: tens of seconds per line. `parse_rip_log_from_disk` parses
# the saved log on the GUI thread, so that is a frozen window. The greedy shapes
# read the same text in linear time and capture exactly what the lazy ones did
# (same lines matched, same groups): `tests/test_cyanrip_log_reads_values_greedily.py`
# proves it against the old forms, which it keeps as the reference, and
# `tests/test_regex_bounded_time.py` times every pattern behind its own label.
#
# cyanrip 0.9.3 prints "Device model:   PIONEER …"; older and legacy-format logs use
# "Drive used:". Accept both so the archival "which drive" field is never lost
# (real-log bug: 0.9.3's "Device model:" didn't match, so `drive` came out null).
_DRIVE = re.compile(
    r"^(?:Drive used|Device model):\s+(?P<drive>\S(?:.*\S)?|[^\S\n])\s*$"
)
# "Offset:         +667 samples" (sign printed explicitly by cyanrip).
#
# **`samples?`, not `samples`: cyanrip inflects the unit.** An offset of one
# sample either way prints `Offset:         +1 sample` / `-1 sample`
# (`cyanrip@6366c078:src/cyanrip_log.c:1509-1511`, `offs_mag == 1 ? "sample" :
# "samples"`, since the fork's `14bb6a2d` of 2026-08-06). The old pattern
# required the plural, so such a drive's offset came out null, silently, in an
# archival record (the fork's round 45 lap 9 S18). `\b` keeps the singular
# from matching the start of some other word.
_OFFSET = re.compile(r"^Offset:\s+(?P<sign>[+-])(?P<value>\d+)\s+samples?\b")
# "Overread mode:  read in lead-in/lead-out"              → cyanrip `-O` ON  → EAC "Yes"
# "Overread mode:  fill with silence in lead-in/lead-out" → default (no -O)  → EAC "No"
#
# THIS line — not the neighbouring "Overread:  +2 frames" — is the one that says
# whether the drive actually read the disc's outermost samples. The frame COUNT is
# derived from the read offset and is printed IDENTICALLY in both modes: verified
# against two real logs (the committed overread-OFF reference in
# `output_reference/cyanrip_flac/` says "+2 frames / fill with silence…" while the
# 2026-07-26 overread-ON hardware rip says "+2 frames / read in lead-in/lead-out").
# Keying on the count would therefore report Yes for every rip — worse than the
# "(unknown)" this replaces, which is why the mode line is the only discriminator.
#
# **"Under"read, not just "Over"read.** cyanrip switches the label to
# "Underread mode:" whenever the frame count is negative — and the sign comes
# straight from the read offset (`cyanrip_log.c` picks the label on
# `over_under_read_frames < 0`; `cyanrip_main.c` sets that to
# `sign(offset) * ceil(|offset| / 588)`). So a drive with a NEGATIVE read offset
# prints "Underread mode:" and an `^Overread mode:`-only pattern silently misses
# it — the field would fall back to "(unknown)" for exactly those drives. The
# *value* strings are identical in both cases (cyanrip keys them only on whether
# it reads the lead-in/lead-out), so one pattern with both labels is enough.
_OVERREAD_MODE = re.compile(
    r"^(?:Over|Under)read mode:\s+(?P<mode>\S(?:.*\S)?|[^\S\n])\s*$"
)
# "DiscID:         pNtImOkdBm9RMBIalzx0w9cfsYY-" (MusicBrainz Disc ID) and
# "CDDB ID:        E20DFE0E" (freedb/CDDB Disc ID). Both are TOC-derived, so
# they identify the SAME physical disc across re-rips — the key the re-rip
# comparison uses. Values are opaque tokens (no spaces), so \S+ is exact.
# EAC prints the disc as "Artist / Album" under its date line; cyanrip reports
# the same two facts as separate start-report rows.
_ALBUM = re.compile(r"^Album:\s+(?P<value>\S(?:.*\S)?|[^\S\n])\s*$")
_ALBUM_ARTIST = re.compile(r"^Album artist:\s+(?P<value>\S(?:.*\S)?|[^\S\n])\s*$")
# "C2 errors:      unsupported by drive" (BDR-209D) and the other wordings in
# `c2_declaration.py`: what the drive's capabilities page DECLARES, read as a
# state, and EAC's "Make use of C2 pointers" (never an invented Yes).
_C2 = re.compile(r"^C2 errors:\s+(?P<text>\S(?:.*\S)?|[^\S\n])\s*$")
# FORK-ONLY, from `.26`: two drive facts printed directly below `C2 errors:`
# (round 36 lap 1 S4 and S5), at `cyanrip@cef0f629:src/cyanrip_log.c:967` and
# `:969-970`. Upstream prints neither: its `src/` has no such string
# (`cyanrip@b40c1f0`, the fork repository's `master`, which carries upstream's
# history). Every wording comes from
# `cyanrip@cef0f629:src/drive_caps.c:59-97`:
#
#     Accurate stream: declared supported by drive (capabilities page, not measured)
#     Accurate stream: declared unsupported by drive
#     Accurate stream: unknown (capabilities page not readable)
#     Accurate stream: unknown (image)
#     Recordable:     no, CD-ROM (drive's current profile)
#     Recordable:     yes, CD-R (drive's current profile)
#     Recordable:     yes, CD-RW (drive's current profile)
#     Recordable:     unknown (profile 0x%04x is not a CD profile)
#     Recordable:     unknown (profile not readable)
#     Recordable:     unknown (image)
#
# The LINE pattern captures the whole value; the VALUE pattern beside it, applied
# to that capture, decides which state it is (see `accurate_stream_state` and
# `recordable_state`). Split that way so a reworded value still claims its line
# (the completeness sweep stays quiet) while being recorded as `unrecognised`
# rather than squeezed into a state it does not say.
_ACCURATE_STREAM = re.compile(r"^Accurate stream:\s+(?P<value>\S(?:.*\S)?|[^\S\n])\s*$")
_RECORDABLE = re.compile(r"^Recordable:\s+(?P<value>\S(?:.*\S)?|[^\S\n])\s*$")
# The claim, then an optional parenthetical, and nothing else. Bounded: no
# wording the fork prints has a parenthetical near 120 characters.
_ACCURATE_STREAM_VALUE = re.compile(
    r"^(?P<claim>declared supported by drive|declared unsupported by drive|unknown)"
    r"(?:\s\((?P<reason>[^()\n]{1,120})\))?$"
)
# `yes`/`no` with the profile name, or `unknown`; then an optional parenthetical.
# `CD-RW` is listed before `CD-R` only for the reader: the `$` anchor makes the
# order irrelevant to what matches.
_RECORDABLE_VALUE = re.compile(
    r"^(?:(?P<answer>yes|no),\s(?P<profile>CD-ROM|CD-RW|CD-R)|(?P<unknown>unknown))"
    r"(?:\s\((?P<reason>[^()\n]{1,120})\))?$"
)
# FORK-ONLY and PROPOSED (round 36 lap 10 S11, `cyanrip@52501ed:docs/handshake/
# round-36-lap-10.md`; not built): the disc header line printed below `Retry
# limit:` only when `--reread-time-limit` was given,
#     Re-read limit:  600 s a track, checked between whole-track reads
# The LINE pattern claims the whole value, and `reread_limit.time_limit_state`
# reads the seconds from its start, as the `.26` header lines are split: a
# reworded trailer keeps the seconds, and a value with no seconds is
# `unrecognised`, its text kept and logged.
_REREAD_TIME_LIMIT = re.compile(r"^Re-read limit:\s+(?P<value>\S(?:.*\S)?|[^\S\n])\s*$")
# "Paranoia level: max" → EAC's "Read mode" (Secure vs Burst).
_PARANOIA_LEVEL = re.compile(r"^Paranoia level:\s+(?P<text>\S(?:.*\S)?|[^\S\n])\s*$")
# cyanrip's "Gaps:" section, whose single indented line answers EAC's
# "Gap handling" row ("None signalled" on the reference disc). The row was
# rendering "(not reported)" although the ripper does report it (review
# finding, 2026-07-28).
_GAPS_HEADER = re.compile(r"^Gaps:\s*$")
_GAPS_VALUE = re.compile(r"^\s+(?P<value>\S(?:.*\S)?)\s*$")
# Platterpus's own swap addendum, appended after cyanrip's output when the
# per-track auto-fix replaced a track's file. Its text states that these CRCs
# are the SHIPPED file's and supersede the values above — so a re-parse must
# honour it, or anything reading the saved log back (parity.track_copy_crcs,
# the --compare path, a third-party tool) gets CRCs describing bytes that are
# not on disk (review finding, 2026-07-28). The GUI never hit this because it
# patches from live worker state; a re-parse from disk did.
_ADDENDUM_CRC = re.compile(
    r"^\s+Track (?P<number>\d+) \(.*\): CRC (?P<crc>[0-9A-Fa-f]{8})\s*$"
)
_OUTPUTS = re.compile(r"^Outputs:\s+(?P<value>\S(?:.*\S)?|[^\S\n])\s*$")
# `Encoder:        libavformat 62.12.102, libavcodec 62.28.102 (8.1.2)`: the
# libraries cyanrip encoded every track with, in-process. Read from TASKS R220,
# when it got a rendered home (the EAC-layout header's encoder line); the value is
# kept as printed, bounded, because the versions are cyanrip's to state.
# Its last character is asked for (`\S`), so a long gap is read once (TASKS R435).
_ENCODER = re.compile(r"^Encoder:\s+(?P<value>\S(?:.{0,197}\S)?)\s*$")
# `Read libraries: libcdio 2.1.0 x86_64-pc-linux-gnu; libcdio-paranoia 10.2+2.0.0
# x86_64-pc-linux-gnu`, `.39`+, directly below `Encoder:`: the libraries that READ
# the disc, as each reports itself at run time (`cyanrip@598772e6:src/cyanrip_log.c:
# 1575-1587`; the fork's round 46 lap 1 S9). Kept as printed, bounded, as
# `Encoder:` is: the versions are the libraries' to state. Its rendered home is the
# EAC-layout header's `Used interface` row, which named the library and no version
# (our parity table's Part B: "libcdio-paranoia's version is still not printed").
_READ_LIBRARIES = re.compile(r"^Read libraries:\s+(?P<value>\S(?:.{0,397}\S)?)\s*$")
_DISC_ID = re.compile(r"^DiscID:\s+(?P<value>\S+)")
_CDDB_ID = re.compile(r"^CDDB ID:\s+(?P<value>\S+)")
# "Release ID:     d14a7546-815b-43c6-8af6-35cff6cee1d0" — the MusicBrainz RELEASE
# id, echoed back from the `-a musicbrainz_albumid=` tag we sent.
#
# WHY THIS IS WORTH PARSING even though it is our own input reflected, which is the
# reason it sat in the ignored table until now (round 7 lap 27). Two distinct
# claims, and only the weaker one was covered:
#
#   * `Invoked as:` proves what argv cyanrip RECEIVED — a strictly better witness
#     for an argv-versus-log disagreement, which is why the old note preferred it.
#   * This line proves what cyanrip RESOLVED AND USED, which `Invoked as:` cannot
#     show. The gap between the two is a parse: we hand the whole tag set as one
#     colon-delimited `-a` blob, so a value containing a colon splits wrong. That is
#     not hypothetical — the album title on the reference disc carries `∶` (U+2236,
#     a lookalike) *because* a real colon breaks that syntax. A tag that silently
#     lands in the wrong field would be visible here and nowhere else.
#
# It is also the line the fork's cover-art discussion turns on (lap 25 §A1): the
# refusal "No MusicBrainz release ID at cover art lookup" and this header co-occur
# in one file and read as a contradiction, and neither project could cite an
# artifact containing both — the fork's own golden reference runs under `-N` with no
# `-a`, so it has the refusal and no header. Our rig logs have both, 13 lines apart.
_RELEASE_ID = re.compile(r"^Release ID:\s+(?P<value>\S+)")
# "AccurateRip ID: 00000672-0000130b-14000603" — the disc's AccurateRip ID, the
# key cyanrip's AccurateRip request is made under. NEW in upstream 0.9.4-rc3 and so
# in the fork's `+platterpus.23` (their sync analysis §3,
# `cyanrip@aa45b975:docs/upstream/sync-2026-10-12-rc3.md`). Derived from THEIR
# SOURCE, not from the analysis:
#
#     cyanrip_log(ctx, 0, "AccurateRip ID: %08x-%08x-%08x\n", ar_id1, ar_id2, ar_cddb);
#
# at `cyanrip@aa45b975:src/cyanrip_log.c:1007`, printed only when
# `crip_get_accurip_ids()` succeeds (`:1006`), so a disc with no audio track has no
# such line rather than a zero one. Lower-case hex from `%08x`; upper case is
# accepted too, because a reader that refuses a case change would drop the whole
# line over a formatting choice. The real line, from the fork's regenerated golden
# reference (`cyanrip@aa45b975:docs/golden-reference.log:26`):
#
#     AccurateRip ID: 00000672-0000130b-14000603
#
# **Parsed, not ignored.** It is a disc identity like `DiscID:` and `CDDB ID:`:
# two logs of one disc carrying different AccurateRip IDs asked the database about
# different discs, and rc3 changed how the ID is computed for discs with data tracks
# (their §1b), so this line is the only record of which key a rip was checked
# under. Its third word is the CDDB ID, which the log states separately.
#
# Must not be confused with the `AccurateRip:` status row below: that one
# has its colon straight after the word, this one has ` ID:`.
_ACCURATERIP_DISC_ID = re.compile(
    r"^AccurateRip ID:\s+(?P<value>[0-9A-Fa-f]{8}-[0-9A-Fa-f]{8}-[0-9A-Fa-f]{8})\s*$"
)
# `AccurateRip:    found` — the disc-level answer to the database lookup, one of
# `error`, `not found`, `found`, `mismatch` or `disabled`
# (`cyanrip@3861b266:src/cyanrip_log.c:1037-1041`). Read since 2026-10-20 for the
# owner's second-read decision: the per-track `Accurip:` row says `not found` both
# when the lookup failed and when the disc is not in the database
# (`cyanrip@3861b266:src/cyanrip_log.c:669-671`), and only this line tells a
# failed lookup apart. Verbatim; `accuraterip_standing.accuraterip_standing` reads it.
_ACCURATERIP_DISC_STATUS = re.compile(r"^AccurateRip:\s+(?P<value>\S(?:.*\S)?)\s*$")
# "Speed:          default (unchangeable)" / "default (changeable)" / "8x".
# cyanrip's drive banner reports whether the drive can change read speed. When
# it can't, cyanrip ABORTS on `-S` — so the read-speed ladder must read this and
# skip the speed rungs (see RippingInfo.speed_changeable).
#
# **Still our input on `+platterpus.23`, checked at their source.** Upstream rc3
# dropped the parenthetical (`Speed:          default`, their `0be45a3`); the
# fork KEPT its own wording through the merge (their sync analysis §3), and the
# tip prints exactly the two arms this reads —
# `cyanrip@aa45b975:src/cyanrip_log.c:922-926`: `%ix` when `-S` was given,
# otherwise `default (%s)` with `changeable`/`unchangeable` from the drive's
# capability bit. What DID change at that tip: `-S` is now tried even on a drive
# that does not advertise speed selection, and the run aborts only if the drive
# refuses (`cyanrip@aa45b975:src/cyanrip_main.c:336-349`). So `unchangeable` now
# claims more than it establishes; we keep honouring it, which only forgoes a
# speed change the drive might have accepted.
#
# **If upstream's wording ever arrives** (`Speed:          default`, no
# parenthetical), `_take_speed_cap` reads neither word and leaves
# `speed_changeable` at None, "not determined". The speed lock is then ENGAGED
# (`read_speed_lock`, TASKS R95), so no `-S` reaches a drive that may refuse it and
# abort the pass (`Device does not support changing speeds!`, their P5). Pinned by
# `tests/test_cyanrip_rc3_readiness.py`. The fork's `.28` and later do not abort,
# and their `default (drive not asked …)` leaves the lock open (R456).
_SPEED_CAP = re.compile(r"^Speed:\s+(?P<text>\S(?:.*\S)?|[^\S\n])\s*$")
# `.36`'s `Drive speed:` line, under `Speed:` (the fork's round 42 lap 1 S29,
# accepted in our lap 2 S17; TASKS R193): what the drive DECLARES through GET
# PERFORMANCE, never a measurement.
#     Drive speed:    5.7x to 14.0x declared by drive (GET PERFORMANCE), not measured
#     Drive speed:    8x declared by drive (GET PERFORMANCE), not measured
#     Drive speed:    not declared (GET PERFORMANCE not answered)
# The whole value is kept (bounded); the range is read by `_DRIVE_SPEED_RANGE`.
_DRIVE_SPEED = re.compile(r"^Drive speed:\s+(?P<text>\S(?:.{0,240}\S)?)\s*$")
_DRIVE_SPEED_RANGE = re.compile(
    r"^(?P<lo>\d{1,3}(?:\.\d{1,3})?)x(?:\s{1,4}to\s{1,4}(?P<hi>\d{1,3}(?:\.\d{1,3})?)x)?"
    r"\s{1,4}declared by drive\b"
)
# A track block opens with its outcome line.
#
# **BOTH WORDINGS, AND THAT IS THE WHOLE POINT OF THIS PATTERN.** This line is the
# block DELIMITER — every per-track fact we hold (CRCs, AccurateRip, the secure
# re-read verdict, the file list) is attributed to whichever track block it falls
# inside, so a pattern that stops matching does not lose one field, it loses the
# structure. Measured on round 21's real `3952c03` log: with only the old wording,
# the fork's proposed rename takes our parse from **14 tracks to 0** while the
# report still says `rip_completed_tracks: 14` and `"No errors occurred"` — a
# silent zeroing that reads as a clean rip. That measurement is why we re-graded
# their §0.3 from P2 to **P1** in round 22 lap 2, and they accepted it.
#
# The two wordings are the same fact under two spellings, and the ORDERING between
# our release and theirs is what the round agreed (laps 2–5): we ship a parser that
# accepts both FIRST, and only then may a build emit the new one. That way no
# build of theirs can ever meet a parser that cannot read it — which is the
# property, not the courtesy. Until `+platterpus.14` exists, only the old wording
# is emitted by anything, so this arm is inert and cannot regress today's logs.
#
# **`read` is not a relaxation of `ripped and encoded`; it is a different claim.**
# Their §0.3: the old line printed immediately after the flush signal went to the
# encoders and long before any was joined, so *"the fact it asserted did not exist
# when it printed"* — no line printed at T can report a fact that comes into being
# at T+1. The per-track block reports the READ; the footer reports the ENCODE
# (`Encoder errors:`, below). We keep both spellings because logs already written
# carry the old one and are archival records we must never stop being able to read.
#
# **A data track opens its block one of two ways from `+platterpus.23`** (upstream
# rc3's data-track ripper, merged by the fork; `cyanrip@aa45b975:src/cyanrip_main.c:
# 1292-1296`):
#
#     Track %i is data, skipping:     under -X (--no-data-tracks)
#     Track %i is data:               otherwise, and the track is then COPIED
#
# Every earlier build printed only `is data:` (`cyanrip@200530e2:src/cyanrip_main.c:
# 887`) and skipped the track. The `skipping` arm matters for the same reason the
# whole pattern does: it is a block DELIMITER, and an unrecognised one leaves its
# `Preemphasis:` / `Start LSN:` / `End LSN:` rows inside the PREVIOUS block, where a
# trailing data track's geometry would overwrite the last audio track's. What a
# data track's block then says about the copy is read by `_DATA_TRACK_OUTCOME` and
# the two `_DATA_*` rows below.
#
# **`read with no error reported.` is the fork's proposed rename of `read
# successfully!`** (their round 36 lap 8 S26; the line is printed at
# `cyanrip@ca0f097:src/cyanrip_main.c:1966`). It says what the line always meant:
# the READ reported no error (no drive error, no paranoia skip, no `-Z` repeat
# limit). It is NOT a verification claim: it is printed before AccurateRip is
# looked up, and on the fork's damaged-disc run it printed over four tracks
# AccurateRip then rejected (their S9). Read here BEFORE any build prints it,
# because round 20's order is that no build of theirs may emit a line this parser
# cannot read. The old wording is kept for good: every log already filed carries
# it. Whether a read finished cleanly is answered by ONE predicate,
# `read_reported_no_error`, never by a caller matching the wording.
_TRACK_START = re.compile(
    r"^Track (?P<number>\d{1,4}) "
    r"(?P<what>"
    r"ripped and encoded successfully!|ripped and encoded with errors\.|"  # <= .13
    r"read successfully!|read with errors\.|"  # >= .14, their §0.3
    r"read with no error reported\.|"  # their round 36 lap 8 S26, proposed
    r"is data, skipping:|"  # >= .23 under -X
    r"is data:"
    r")"
)

#: Every outcome wording, of an audio track's `_TRACK_START` or a data track's
#: `_DATA_TRACK_OUTCOME`, that says the read reported no error. A wording not in
#: this set (`with errors.` in any of its spellings) says it did.
_NO_ERROR_REPORTED_OUTCOMES: Final[frozenset[str]] = frozenset(
    {
        "ripped and encoded successfully!",  # <= .13
        "read successfully!",  # .14 onward
        "read with no error reported.",  # the proposed rename (lap 8 S26)
        "ripped successfully!",  # a data track's copy, `+platterpus.23` onward
    }
)


def read_reported_no_error(what: str) -> bool:
    """Whether a track's outcome wording says its read reported no error.

    THE one answer for every caller: the block loop's status, the live reader
    (:func:`finished_track`), and through it the rip worker, the progress row and
    the verified-read chase. Five call sites used to ask whether the wording
    ended in ``successfully!``, which would have read the rename (round 36 lap 8
    S26) as a read WITH errors. **Not a verification claim**: it says the
    drive reported no error, which AccurateRip can still contradict. Pure; never
    raises.
    """
    return isinstance(what, str) and what in _NO_ERROR_REPORTED_OUTCOMES


# A data track's own outcome line, inside its block (`+platterpus.23` onward):
#
#     Track %i ripped with errors.        cyanrip@aa45b975:src/cyanrip_main.c:1265
#     Track %i ripped successfully!       cyanrip@aa45b975:src/cyanrip_main.c:1267
#
# printed by the data-track ripper AFTER `Track %i is data:` opened the block and
# BEFORE `cyanrip_log_track_end()` prints its rows (`:1303`, `:1311`). Upstream's
# wording, kept by the fork for data tracks while its audio says `read` (their sync
# analysis §7b: aligning the two is the next round's). **Not a block opener**: it
# names the data track whose block is already open, so the loop files it there
# (`_DATA_TRACK_*` statuses). It cannot collide with the `<= .13` audio wording:
# `ripped and encoded successfully!` has `and encoded` where this has none.
#
# Should the fork align it to `read successfully!`, that line would match
# `_TRACK_START`; the loop reads a read outcome that names the data track already
# open as that track's outcome rather than as a second track with the same number.
_DATA_TRACK_OUTCOME = re.compile(
    r"^Track (?P<number>\d{1,4}) (?P<what>ripped successfully!|ripped with errors\.)"
)
# `.39` rebuilt's `--stop-track-file` (the fork's round 46 lap 3 S7,
# `cyanrip@b01dfff0:src/cyanrip_main.c:3724`): a track the person's stop file
# named before any whole read finished (its first `-Z` read, or its one read
# without `-Z`) is not ripped, which is NOT a ripping error, and the rip goes on.
# One line at column 0, where the verdict line would be:
#
#     Track %i not read whole: stopped on request before a whole read finished
#
# No track block and no `Done;` line; `Partial files:` names the track, `Ripping
# errors:` is unchanged, `Rip completed:  yes (N of M tracks)` does not count it,
# and the exit code is what it would be without it. **Not a block opener**: it
# does not match `_TRACK_START` (`not read whole:` is none of its outcomes), so
# the previous track's block is left as it was. Read whole, from the source's
# format string, and anchored at both ends: a reworded tail falls through as an
# unrecognised line rather than a guess. `.38` and earlier print nothing like it.
_TRACK_NOT_READ_WHOLE = re.compile(
    r"^Track (?P<number>\d{1,4}) not read whole: stopped on request before a "
    r"whole read finished\s*$"
)


def track_not_read_whole(line: str) -> int | None:
    """The track number from `.39`'s *not read whole* line, or ``None``.

    The one reading of that line for the parser and the rip worker, which tells the
    person what their stop did in cyanrip's own words. Pure; never raises.
    """
    if not isinstance(line, str):
        return None
    match = _TRACK_NOT_READ_WHOLE.match(line)
    if match is None:
        return None
    return int_or_none(match.group("number"), field="track not read whole")


# The data-track ripper's per-sector diagnostics, at column 0 inside the data
# track's block (each printed after a `\n`, so on a line of its own):
#
#     Frame read failed at LSN %i!          cyanrip@aa45b975:src/cyanrip_main.c:1215
#     Sector EDC mismatch at LSN %i!        cyanrip@aa45b975:src/cyanrip_main.c:1225
#     Error writing to \"%s\": %s!          cyanrip@aa45b975:src/cyanrip_main.c:1243, :1273
#
# All three are in their P5 inventory, so `ripper_messages` surfaces the sentence;
# this parser's use for them is narrower: each is EVIDENCE that a copy was
# attempted, which is how an `is data:` block with no outcome line is told apart
# from an older build's skip (`DATA_TRACK_COPY_NOT_COMPLETED`). Their counts are
# already in the `Sector EDC:` row and in `Ripping errors:`, which counts every one
# of them (`total_error_count++` at `:1217` and `:1227`). Prefix-matched: the path
# in the third is the user's, and its wording after the path is the OS's.
_DATA_COPY_DIAGNOSTIC = re.compile(
    r"^(?:Frame read failed at LSN -?\d{1,9}!"
    r"|Sector EDC mismatch at LSN -?\d{1,9}!"
    r'|Error writing to ")'
)
# cyanrip's secure re-read (-Z N) verdict for a track, printed on the line JUST
# BEFORE that track's "Track N ripped…" line. Either the reads converged —
#   "Done; (2 out of 2 matches for current checksum ABCD1234)"
# — or the repeat limit was reached BEFORE they converged —
#   "Done; (no matches found, but hit repeat limit of 5)".
# The latter is the reliable per-track read-instability signal (see
# TrackResult.secure_rerip_converged). Absent entirely when -Z is off.
#
# **CORRECTED 2026-09-28: "no matches found" does NOT mean no two reads agreed.**
# This comment used to say the fail line meant cyanrip "gave up without any two
# reads agreeing". The line's words do not depend on the count at all: cyanrip
# prints "no matches found" whenever the limit is hit (cyanrip@e0471f4:
# src/cyanrip_main.c:1012). The round-28 Full acceptance run shows it: track 5 printed
# "Repeating ripping (1 out of 2 matches …)" — two reads DID agree — and then
# "Done; (no matches found, but hit repeat limit of 3)"
# (docs/handshake/artifactsround28/round28fullsecurereread.log lines 381-385).
# So the line means "not enough reads agreed before the limit", never "none
# did". The fork found our comment wrong (round 29 lap 1, S37).
#
# **TWO WORDINGS for the limit-hit line, and both mean NOT converged.** The fork
# proposes (round 29 lap 1, S38) to replace the misleading sentence with
#   "Done; (repeat limit of 3 reads reached; at most 2 reads agreed)".
# We read it BESIDE the old one, in a release of ours that ships FIRST, so no
# build of theirs can emit a line this parser cannot read — round 20's order,
# the same as `_TRACK_START`'s two wordings above. The old wording stays for
# good: every log already filed carries it.
#
# **Why the new arm matches only the PREFIX "repeat limit".** Fail-safe here is
# defined against the claim we protect — "this track's reads were verified".
# If this line fell through as unrecognised, the track would have NO verdict,
# and the EAC-style log infers convergence for an unmeasured track read 2+
# times, so it would print "Test and Copy CRC identical" for reads that never
# converged. A pattern that is too strict fails in exactly that direction. A
# pattern that is too loose could only misread a line beginning "Done; (repeat
# limit", and no such line can mean convergence. So we match the prefix, as the
# old arm matches only "no matches found" and not the rest of its sentence.
#
# **The "at most M reads agreed" count IS stored now** (2026-10-05), as
# `TrackResult.secure_rerip_agreement`, read by `secure_rerip_limit_agreement`
# below. This comment used to say it was not, for three reasons that have all
# expired: `.19` prints it (round 30's 10-05 secure re-read, track 3: "at most 1
# read agreed"); the old wording DOES have a count beside it, in the `Repeating
# ripping` lines before it; and the EAC-layout log now reads the field, because
# its "re-reads did NOT agree" was false of a track whose reads had agreed.
#
# **`\s*`, not `^`, and that leading whitespace is the whole point.** These lines
# are emitted from inside `cyanrip_rip_track()`'s repeat loop, which runs BEFORE
# the "Track N ripped…" opener — so wherever they sit on the line, they describe
# the track that is about to open, and they are buffered for it. The maintainer's
# fork indented them (our own ask, and a mistaken one: see the note at
# `_TRACK_SECURE_VERDICT`), which under an `^`-anchored pattern silently handed
# each verdict to the PREVIOUS track instead. Anchoring on POSITION rather than
# on indentation is what makes one build read stock, master and the fork
# identically (audit, 2026-07-31).
#
# The match form requires at least ONE agreeing read. "0 out of 5 matches" is
# not convergence, and cyanrip demonstrably has that wording in its vocabulary —
# its `Repeating ripping (0 out of 1 matches …)` progress line uses it — so a
# bare `\d+` here would read a total failure as a clean verdict.
_SECURE_DONE_MATCH = re.compile(
    r"^\s*Done;\s+\((?P<agreed>\d{1,6})\s+out of\s+(?P<total>\d{1,6})\s+matches\b"
)
_SECURE_DONE_FAIL = re.compile(
    r"^\s*Done;\s+\("
    r"(?:no matches found"  # every build so far: said whatever the count was
    r"|repeat limit"  # proposed by the fork, round 29 lap 1 S38
    r"|time limit"  # proposed by the fork, round 36 lap 10 S11 (see below)
    r"|stopped on request)\b"  # `.39` rebuilt, round 46 lap 3 S5 (see below)
)

# **The fourth arm, `stopped on request`: `.39` rebuilt's `--stop-track-file`**
# (the fork's round 46 lap 3 S5, `cyanrip@b01dfff0:src/cyanrip_main.c:2472-2503`).
# A `-Z` track the person's stop file names after one or more whole reads keeps a
# read by the repeat limit's rules and ends on one line composed in parts:
#   "Done; (stopped on request between reads, after 1 whole read; at most 1 read
#    agreed; kept B664A115, read 1 time)"
#   "Done; (stopped on request during read 4, after 3 whole reads; at most 2 reads
#    agreed; kept B664A115, read 2 times; last whole read 2FFECF45, not kept)"
# with `; agreement on %08X overruled by AccurateRip` before the kept clause after
# an overrule, and `, which AccurateRip matches at confidence %i` inside it. It is
# NOT convergence, the fail-safe direction again: no agreement chose the read, and
# cyanrip's own verdict for the track is `read with errors.` (S6). WHAT ended the
# reads is the person's request, read by `secure_rerip_limit_stop` as
# `reread_limit.STOPPED_BY_REQUEST`, so no surface words it as a limit or a fault.
# The count is read by `_SECURE_LIMIT_AGREED` and the overrule by
# `reread_ar_overrule.limit_overrule`, as on a limit line. `.38` prints none.

# **The third arm, `time limit`: the fork's PROPOSED `--reread-time-limit
# SECONDS`** (`cyanrip@52501ed:docs/handshake/round-36-lap-10.md`, S11; not
# built, and Platterpus does not send the option). After each whole-track read
# of a `-Z` track that has not converged, once the track's reads have taken
# SECONDS or more, no further read starts, and the loop ends with
#   "Done; (time limit of 600 s reached after 4 reads; at most 2 reads agreed)",
# which can carry the repeat limit's two clauses as they are, `; last read %08X,
# not kept` and the AccurateRip one (`_SECURE_LIMIT_KEPT` reads that one here
# too, and `_SECURE_LIMIT_AGREED` the count). Read BEFORE any build prints it,
# round 20's order. It is NOT convergence, for the same reason and in the same
# fail-safe direction as the `repeat limit` arm: if it fell through as
# unrecognised, the track would have no verdict and the EAC-layout log would
# infer convergence from the read count. So it, too, matches only the prefix.
# Which limit stopped the loop is a separate fact, read by
# `secure_rerip_limit_stop`: a track stopped by our clock must never be
# described as one whose reads disagreed.

# The count inside the fork's limit-hit wording: `... at most 2 reads agreed)`,
# or `at most 1 read agreed` (their `read%s`). Applied only to a line
# `_SECURE_DONE_FAIL` already matched, so it is a FRAGMENT pattern; the line is
# claimed there. Searched rather than anchored, so a rewording of the words
# before it costs us the count and never the verdict.
_SECURE_LIMIT_AGREED = re.compile(r"\bat most (?P<agreed>\d{1,6}) reads? agreed\b")

# cyanrip's progress line, printed after every `-Z` read that neither converged
# nor reached the limit, so after every read but the last:
#   "Repeating ripping (1 out of 2 matches for current checksum 1FFC9968)"
# `matches` is how many EARLIER reads had this read's checksum, counted against
# all of them (cyanrip@e5a4ddf:src/cyanrip_main.c:999-1001), and `target` is the
# `-Z` value. Read since 2026-10-05 for one fact: under the old limit-hit wording,
# which states no count, these lines are the only record of whether any reads
# agreed. Its checksum is read since 2026-10-21 (TASKS R7) for ONE question only,
# *did the drive return more than one value for this track?*
# (`secure_rerip_read_checksum`), and never compared with anything outside the
# loop: before cyanrip 9669d84 it printed the complement of the track block's EAC
# CRC32 (round 29 lap 1 S34), so its meaning depends on the build, but within one
# loop every read is printed the same way, so equal values are equal reads. The fork lists this line as stable (P2 of their round 30
# provider contract). `\s*` for the same reason as the `Done;` lines: these come
# from the repeat loop before the track opens, whatever their indentation.
_SECURE_PROGRESS = re.compile(
    r"^\s*Repeating ripping\s+\((?P<matches>\d{1,6})\s+out of\s+"
    r"(?P<target>\d{1,6})\s+matches\b"
)


def is_secure_rerip_verdict(line: str) -> bool:
    """True for cyanrip's per-track secure-re-read outcome line, either shape.

    **Why this is public, and why it lives here.** The same sentence is consumed
    by two subsystems, and until v0.6.36 they disagreed about what it means. This
    module reads it correctly as the read-stability signal; `rip_worker`'s fatal
    matcher read it as a *fatal error*, because the fork publishes the format
    string `Done; (no matches found, but hit repeat limit of %i)` in the message
    inventory our matcher is built from — and being *in the inventory* is not the
    same claim as being *fatal*.

    Measured, in the 2026-09-03 acceptance bundle: a disc that finished with
    `Ripping errors: 0`, an intact completion footer and 14 of 14 tracks written
    reported **`errors: 13  warnings: 1  info: 0` / `worst: error`** in its own
    diagnostics record. Every one of the 13 was this line. An archival record that
    grades a clean rip as an error run is worse than one that says nothing, and
    the operator reading it after a six-hour night has no way to tell.

    Deliberately a predicate over the *existing* patterns rather than a new
    exclusion list in `rip_worker`. A hand-maintained allowlist at the consumer is
    exactly the shape that hid 16 of the fork's fatal strings behind their
    generator's prefix filter (round 5) — the exclusion has to be derived from the
    classification that already owns the fact, so it cannot drift away from it.
    Both shapes are covered: convergence and non-convergence are the *same* event
    reported two ways, and neither is a failure of the ripper.
    """
    return secure_rerip_verdict_converged(line) is not None


def is_ripper_error_line(line: str) -> bool:
    """True when ``line`` is one of the ripper's diagnostics, as both readers judge it.

    The one definition shared by the rip worker (each streamed line) and this
    parser (each line of a finished log): the published-inventory matcher
    (:data:`~platterpus.ripper_error_lines.RIPPER_ERROR_RE`), minus the secure
    re-read verdicts, which it also matches (``Done; (no matches found, but hit
    repeat limit of 3)``) and which are a fact about the disc, not a ripper
    failure (see :func:`is_secure_rerip_verdict`). Never raises.
    """
    # Read through the module, not imported by name: a compiled pattern in this
    # module's namespace would join the "every pattern here is a parse rule" sweep
    # (`test_rule_tables_are_a_complete_enumeration_of_this_module`), and this one
    # is not a parse rule of ours, it is the shared diagnostic matcher.
    # `.37`'s rewordings decide first, in both forms (`ripper_line_wordings`): its
    # stop notice opens with `Stopping`, and its plain "no entry" is not a failure.
    kind = ripper_line_wordings.kind_of(line)
    if kind:
        return kind == ripper_line_wordings.KIND_DIAGNOSTIC
    matcher = ripper_error_lines.RIPPER_ERROR_RE
    return bool(matcher.match(line)) and not is_secure_rerip_verdict(line)


def secure_rerip_verdict_converged(line: str) -> bool | None:
    """Which way a secure re-read verdict line went. **Tri-state.**

    * ``True``  — the reads converged: ``Done; (2 out of 2 matches …)``.
    * ``False`` — they did not: ``Done; (no matches found, but hit repeat limit
      of 3)``, or the fork's proposed ``Done; (repeat limit of 3 reads reached;
      at most 2 reads agreed)`` (both wordings — see ``_SECURE_DONE_FAIL``), or a
      ``0 out of N matches`` form (a zero numerator is a total failure to
      reproduce, never a clean verdict — see ``_SECURE_DONE_MATCH``).
    * ``None``  — the line is not a verdict at all.

    **Why this exists as a public function (2026-09-28, the round-28 Full acceptance run).**
    Two readers need the *direction* of the verdict, not just whether a line is
    one: the log parser below, which files it on the track, and ``rip_worker``,
    which records it as a diagnostic. The worker used to know only
    :func:`is_secure_rerip_verdict`, so every verdict was filed at ``info`` —
    and the run's diagnostics file read ``warnings: 1 … worst: warning`` with
    that one warning a deliberate negative test, while four tracks that never
    read the same way twice sat at ``info``. A severity that cannot tell a track
    that converged from one that did not is not grading anything.

    The ``agreed >= 1`` rule lives HERE and the parser's own loop calls this
    rather than restating it, so the two readers cannot come to disagree about
    which way one sentence went (two surfaces, one question, one key).

    Pure; never raises (the numerator is bounded to six digits by the pattern).
    """
    match = _SECURE_DONE_MATCH.match(line)
    if match:
        # "N out of M matches" is convergence only when N >= 1. A zero numerator
        # is a total failure to reproduce, and reading it as "verified" is the
        # worst direction for this answer to be wrong in.
        agreed = int_or_none(match.group("agreed"), field="cyanrip -Z agreements")
        return agreed is not None and agreed >= 1
    if _SECURE_DONE_FAIL.match(line):
        return False
    # `.31`'s early end (`reread_ar_overrule.EARLY_END`): AccurateRip matched a
    # read after overruling an agreement. The reads did not converge, as the
    # fork says (their round 39 lap 1 S6), so this is False, the fail-safe
    # side; unread, it was no verdict at all, which the EAC-layout log fills
    # in as convergence for a track read twice or more.
    if _ar_overrule.EARLY_END.match(line):
        return False
    return None


def secure_rerip_progress(line: str) -> tuple[int, int] | None:
    """``(matches, target)`` from a ``Repeating ripping (k out of N matches …)`` line.

    None for any other line. Pure; never raises (both numbers are bounded to six
    digits by ``_SECURE_PROGRESS``).
    """
    match = _SECURE_PROGRESS.match(line)
    if not match:
        return None
    matches = int_or_none(match.group("matches"), field="cyanrip -Z progress matches")
    target = int_or_none(match.group("target"), field="cyanrip -Z progress target")
    if matches is None or target is None:
        return None
    return matches, target


# The checksum at the end of a `-Z` loop line, `… for current checksum 1FFC9968)`,
# on a `Repeating ripping` line or a converged `Done;` line. A FRAGMENT pattern:
# it is searched only in a line `_SECURE_PROGRESS` or `_SECURE_DONE_MATCH` already
# claimed (see `secure_rerip_read_checksum`).
_SECURE_READ_CHECKSUM = re.compile(r"\bcurrent checksum\s+(?P<crc>[0-9A-Fa-f]{8})\b")


def secure_rerip_read_checksum(line: str) -> str | None:
    """The checksum one ``-Z`` read printed, uppercase, or ``None``.

    Only for a line the loop's own patterns claim: a ``Repeating ripping (k out
    of N matches for current checksum X)`` line, or a converged ``Done; (N out of
    N matches for current checksum X)`` line. The limit-hit ``Done;`` line prints
    no checksum in either wording, so the last read of a loop that hit the limit
    has none here; its value is the track block's EAC CRC32.

    **What the value may be used for** (TASKS R7, 2026-10-21): comparing the
    reads of ONE loop with each other, to tell a drive that returned one value
    every time from one that returned several. It is not the track's EAC CRC32 on
    every build (see the note above ``_SECURE_PROGRESS``), so it is never compared
    with a track block's CRC, with AccurateRip, or across logs. Pure; never raises.
    """
    if _SECURE_PROGRESS.match(line) is None and _SECURE_DONE_MATCH.match(line) is None:
        return None
    match = _SECURE_READ_CHECKSUM.search(line)
    return match.group("crc").upper() if match else None


# The fork's PROPOSED kept-read clause on the limit-hit line (round 36 lap 4 S11):
# `…; kept 1FFC9968, read 2 times, which AccurateRip matches at confidence 200`,
# optionally followed by `; last read 0A0B0C0D, not kept`. A FRAGMENT pattern,
# searched only in a line `_SECURE_DONE_FAIL` claimed.
_SECURE_LIMIT_KEPT = re.compile(
    r"\bkept (?P<crc>[0-9A-Fa-f]{8}), read (?P<reads>\d{1,6}) times?, which "
    r"AccurateRip matches at confidence (?P<confidence>\d{1,6})"
    # `.39`'s stop line says `last whole read`, since a read it stopped midway
    # has no checksum (round 46 lap 3 S5); the limit lines say `last read`.
    r"(?:; last (?:whole )?read (?P<last>[0-9A-Fa-f]{8}), not kept)?"
)


def secure_rerip_limit_kept_read(done_line: str) -> LimitKeptRead | None:
    """The read kept on AccurateRip's word, from a limit-hit line, or ``None``.

    Tri-state by construction: ``None`` for a line that is not a limit-hit verdict
    and for one without the clause, which is every build released so far, so no
    absence is read as "AccurateRip matched nothing". A clause with a zero read
    count or a zero confidence is not a match and gives ``None``. Pure; never
    raises (every number is bounded to six digits by the pattern).
    """
    if not _SECURE_DONE_FAIL.match(done_line):
        return None
    match = _SECURE_LIMIT_KEPT.search(done_line)
    if match is None:
        return None
    reads = int_or_none(match.group("reads"), field="cyanrip kept read count")
    confidence = int_or_none(match.group("confidence"), field="cyanrip kept read AR")
    if not reads or not confidence:
        return None
    return LimitKeptRead(
        crc=match.group("crc").upper(),
        reads=reads,
        accuraterip_confidence=confidence,
        last_read_crc=(match.group("last") or "").upper(),
    )


def secure_rerip_limit_agreement(
    done_line: str, progress: Sequence[tuple[int, int]]
) -> RereadAgreement | None:
    """How many reads agreed, for a track whose ``-Z`` re-read hit the limit.

    ``done_line`` is the track's ``Done; (…)`` verdict and ``progress`` holds the
    ``(matches, target)`` pairs of the ``Repeating ripping`` lines printed before
    it (:func:`secure_rerip_progress`). None unless the line is a limit-hit
    verdict, and None when the log does not say.

    Three sources, in the order they are trusted:

    1. **The fork's own count**, ``at most 2 reads agreed``. cyanrip computes it
       over every read, the last one included
       (``cyanrip@8b1581a:src/cyanrip_main.c:1020-1037``), so it is exact.
    2. **The progress lines, under the old wording**, which states no count. Read
       *i* printed *k* matches, so *k* + 1 reads shared its checksum, and the
       largest *k* + 1 is a floor under the answer. The last read printed no
       progress line, so it may have joined a group and made it one bigger.
       **Except when the floor already equals the** ``-Z`` **target N.** The last
       read's own count is below N, because a count of N is convergence and
       prints the other ``Done;`` line. So it cannot have joined a group of N,
       nothing bigger can exist, and the floor is exact. The round-28 Full acceptance run's
       track 5 is that case: ``-Z 2``, ``1 out of 2 matches`` on its second read,
       so exactly two of its three reads agreed, and the third did not.
    3. **Nothing**: no progress lines, so None.

    A floor of 1 below the target is kept as a floor, not shown as "no two reads
    agreed": the last read may have matched one of the others. Round 27's track 3
    is that case, and its last read did match its second (its EAC CRC32,
    ``59D352DD``, is the complement of the second read's printed ``A62CAD22``).

    Pure; never raises.
    """
    if not _SECURE_DONE_FAIL.match(done_line):
        return None
    stated = _SECURE_LIMIT_AGREED.search(done_line)
    if stated:
        agreed = int_or_none(stated.group("agreed"), field="cyanrip -Z reads agreed")
        if agreed is not None and agreed >= 1:
            return RereadAgreement(most_reads_agreed=agreed, exact=True)
    if not progress:
        return None
    floor = max(matches for matches, _target in progress) + 1
    targets = {target for _matches, target in progress}
    exact = len(targets) == 1 and floor == min(targets)
    return RereadAgreement(most_reads_agreed=floor, exact=exact)


def secure_rerip_limit_stop(line: str) -> RereadLimitStop | None:
    """Which limit stopped a ``-Z`` re-read that did not converge, or ``None``.

    ``line`` is a whole log line: a limit-hit ``Done; (…)`` line, either limit and
    any wording, or the track block's ``Secure re-read:`` row when it reads as not
    converged. Any other line is ``None``: the claim is made HERE, by this
    module's own patterns, and :func:`platterpus.reread_limit.limit_stop` reads
    which limit the claimed line names (the repeat limit, or the fork's proposed
    time limit, round 36 lap 10 S11). Pure apart from a logged contradiction;
    never raises.
    """
    if _SECURE_DONE_FAIL.match(line) is None:
        row = _TRACK_SECURE_VERDICT.match(line)
        if row is None or _parse_secure_verdict(row.group("text")) is not False:
            return None
    return reread_limit.limit_stop(line)


def secure_rerip_ar_overrule(line: str) -> _ar_overrule.AccurateRipOverrule | None:
    """`.31`'s overruled agreement from a ``Done;`` line, or ``None``.

    The early end (``cyanrip@e531a33:src/cyanrip_main.c:2140``), or the clause
    in a limit line this module's ``_SECURE_DONE_FAIL`` claimed
    (``cyanrip@e531a33:src/cyanrip_main.c:2183-2242``); read by
    :mod:`platterpus.reread_ar_overrule`. Pure; never raises.
    """
    ended = _ar_overrule.early_end(line)
    if ended is not None:
        return ended
    if _SECURE_DONE_FAIL.match(line) is None:
        return None
    return _ar_overrule.limit_overrule(line)


# "Total time:     00:59:42.354" — the disc's AUDIO duration (start report).
#
# TWO shapes, both real. cyanrip prints `HH:MM:SS.mmm` for a full disc and
# `MM:SS.ff` for a short one, and the original pattern demanded three
# colon-separated fields — so the fork's own golden reference (`00:08.00`) fell
# through as an unrecognised line and the disc's duration was silently absent.
# Found by running the parser over the round-4 fixture rather than by reading
# it: the artifact answers questions the eye does not (docs/testing.md §5.u).
_TOTAL_TIME = re.compile(
    r"^Total time:\s+(?P<time>\d{1,3}:\d{2}(?::\d{2})?(?:\.\d{1,3})?)\s*$"
)

# FORK-ONLY (round 4, our ask A3). "Invoked as:  /path/to/cyanrip -d ... -N ..."
# — the argv cyanrip actually RECEIVED, echoed into the log at column 0.
#
# We already record the argv we *sent* (`outcome.ripper_argv`, read off
# `Popen.args`). This is the other end of the same wire, and the value is
# entirely in the difference: a wrapper script, a shell, or the Distrobox
# host-export mangling an argument is invisible to both halves alone and
# obvious the moment they disagree. Bounded at 4000 chars — a metadata-heavy
# rip's argv is long, and this reaches a report. (4,001 counting the first
# character, as the lazy `\S.{0,4000}?` it replaced counted it; written greedily
# as `\S`, up to 3,999 more, then a last `\S` — see the note above `_DRIVE`.)
_INVOKED_AS = re.compile(r"^Invoked as:\s+(?P<argv>\S(?:.{0,3999}\S)?)\s*$")

# "Rip completed:  yes (3 of 3 tracks)" — the ripper's OWN verdict on whether
# it finished, with its own denominator.
#
# This is the strongest completeness signal in the log and it is the ripper's,
# not ours: the fork confirms (round 4 Q10) that the footer is the only thing
# distinguishing a killed rip from a short one, because the cue "looks
# structurally normal — just short". `\d{1,4}` bounded; the yes/no is captured
# rather than assumed, since "no" is a real answer a completed-but-failed rip
# gives.
# TWO shapes, and the second one is the one that matters:
#
#     Rip completed:  yes (3 of 3 tracks)
#     Rip completed:  no (interrupted by user, 2 of 3 tracks)
#
# The first version of this pattern handled only the `yes` shape, so a
# CANCELLED rip — the entire case this parsing exists for — matched
# `verdict='no'` and silently dropped `2 of 3`. The ripper was telling us its
# own count for the exact scenario where our own count is untrustworthy, and we
# threw it away. Found by reading the fork's generated P2 table
# (`cyanrip_log.c:420`), which is what a provider contract is *for*: their
# golden reference is a *successful* rip and could never have shown this.
#
# The parenthetical's optional leading clause is captured as `reason` rather
# than skipped, so "interrupted by user" reaches the report instead of being
# inferred from `verdict == "no"`.
_RIP_COMPLETED = re.compile(
    r"^Rip completed:\s+(?P<verdict>yes|no)"
    r"(?:\s+\("
    r"(?:(?P<reason>[^,)]{1,64}),\s*)?"
    r"(?P<done>\d{1,4})\s+of\s+(?P<total>\d{1,4})\s+tracks?"
    r"\))?"
)
# FORK-ONLY. The stall watchdog's disc-level verdict, added at the fork's own
# initiative for us: `Read stalls:    none (no read exceeded 10s)`, or a count with
# the longest stall's track and LSN named.
#
# **We asked for the disc-level line and then did not read it** (round 7 lap 9 J3:
# we answered "disc-level is enough" about a line we were not consuming — the
# clearest possible case of answering a contract question from the design rather
# than from the code). Found by running the real parser over their golden reference
# in lap 13, which is exactly the measurement that offer was for.
#
# The VALUE is kept verbatim as text rather than decomposed into a count plus a
# track plus an LSN. We have only ever seen the `none` shape, and inventing a regex
# for the populated one would be a fixture carrying our guess at their wording —
# the mistake that put `merged` in our gap matcher for two rounds. Lap 13 asks them
# for a populated example; the structured form waits for it.
_READ_STALLS = re.compile(r"^Read stalls:\s+(?P<value>\S(?:.*\S)?)\s*$")
# The COUNT inside that value, for the shapes the fork published in round 7 lap 14
# (D1), derived on their side from the code that prints them and each pinned with a
# whole-string `strcmp`:
#
#     none (no read exceeded 10s)
#     unknown (stall reporting disabled with -k 0)
#     2 reads exceeded 10s; longest 187s (track 4, LSN 45231)
#     1 read exceeded 30s; longest 42s (track 1, LSN 0)
#
# Note the singular in the last one — `1 read`, not `1 reads` — which is exactly the
# kind of detail a guessed regex gets wrong, and the reason we asked for the shapes
# instead of inventing them. `reads?` covers both.
#
# **No build has printed a populated line anywhere yet**, on either side. So this is a
# BEST-EFFORT structuring of unobserved wording, and it is deliberately layered under
# the verbatim text rather than replacing it: an unrecognised shape yields `None`
# beside intact text, never `0`.
_READ_STALLS_COUNT = re.compile(r"^(?P<count>\d{1,6})\s+reads?\s+exceeded\b")
_READ_STALLS_NONE = re.compile(r"^none\b")
# The disc's own ISRC for a track, `.24`+ (`cyanrip@dd60143:src/cyanrip_log.c:530-545`,
# P2 rows `Disc ISRC:     %s` and `Disc ISRC:     %s (%s)`, round 35 lap 1 S4): the
# code the disc returned, or `none (<reason>)` where libcdio answered with no usable
# ISRC, or `unknown (<reason>)` where the read was not made or did not finish. The
# reason is the `-j` record's `isrc_disc_reason`, word for word. Bounded: a code is
# twelve characters, and the fork's longest reason is under fifty.
#
# `.25` adds a fourth shape (round 35 lap 5 S2, `cyanrip@72a7a8b`): a code the disc
# returned that is not an ISO 3901 code prints `<code> (not an ISO 3901 code, so not
# used)`, the same P2 row `%s (%s)` with a code where `none`/`unknown` stood. The
# code is kept and read as `not_used`, with the ripper's reason beside it; the
# `none`/`unknown` arm comes first, so those two words are never read as a code.
# That arm admits inner spaces, since a code the ripper refused may hold any bytes
# libcdio returned short of a parenthesis.
_DISC_ISRC = re.compile(
    r"^\s+Disc ISRC:\s+(?:(?P<state>none|unknown) \((?P<reason>[^()\n]{1,120})\)"
    r"|(?P<unused>[^\s()][^()\n]{0,39}?) \((?P<unused_reason>[^()\n]{1,120})\)"
    r"|(?P<code>[^\s()]{1,40}))\s*$"
)
# Absolute disc geometry, from each track's "Properties:" block. EAC's TOC table
# is derived from exactly these (its Start and Length columns reproduce
# bit-for-bit — verified against a real EAC log of the same disc). The
# "(with offset: N)" suffix is IGNORED for the TOC: EAC's TOC reports the disc's
# own geometry, not the offset-shifted read window. It is kept beside it as
# `read_start_sector` (TASKS R44): the read's own first sector, which an error
# position is counted from (the fork's round 36 lap 5 S7).
_START_LSN = re.compile(
    r"^\s+Start LSN:\s+(?P<value>\d+)(?:\s+\(with offset:\s+(?P<read>-?\d{1,9})\))?"
)
_END_LSN = re.compile(r"^\s+End LSN:\s+(?P<value>\d+)")
# Anchored like its two siblings — NOT to end-of-line. cyanrip prints a
# "(with offset: N)" suffix on some geometry rows, and a `$` here would drop a
# real pre-gap value the moment it gained one (review finding, 2026-07-28).
# `unknown` is a THIRD answer, not a missing one. The fork prints
# `unknown (sub-channel unreadable)` / `unknown (sub-channel CRC mismatches)`
# when it tried a Q-subchannel scan and could not tell. The old
# `(\d+|none)` matched neither, so the row fell through entirely and the track
# came out identical to a measured "none" — see TrackResult.pregap_state.
# `(?!\d)(?!\s+or\b)`: `.29` proposes `A or B frames (undecided)` for a pre-gap a
# search narrowed without deciding (their round 38 lap 1 S8); should the LSN row
# ever take that shape, its first number must not read as a known LSN.
_PREGAP_LSN = re.compile(
    r"^\s{1,8}Pregap LSN:\s+(?P<value>\d{1,9}(?!\d)(?!\s+or\b)|none|unknown)"
    r"(?:\s+\((?P<reason>[^)]{0,64})\))?"
)
# Fork-only, and authoritative when present: the only field that can express
# track 1 (lead-in + any declared gap). Bounded per the never-unbounded rule.
_PREGAP_LENGTH = re.compile(r"^\s{1,8}Pregap length:\s+(?P<frames>\d{1,9})\s+frames?\b")
# Fork-only provenance. `sub-channel` is the PR #115 payoff — a gap the TOC does
# not declare. Left as free text after the keyword so a future source name is
# recorded rather than dropped.
#
# **Bound raised from 64 to 200 characters for `.26`.** The fork's two-search form
# (below) is 87 characters of value, and under the old bound it matched NOTHING:
# the line fell out of the track block unread, which is the "recorded rather than
# dropped" promise above broken by its own bound. 200 is the bound the other
# free-text track rows use (`_DATA_SECTOR_EDC`).
_PREGAP_SOURCE = re.compile(
    r"^\s{1,8}Pregap source:\s+(?P<source>\S(?:.{0,198}\S)?)\s*$"
)
# FORK-ONLY, from `.26` (round 36 lap 1 S6): a sub-channel pre-gap is searched a
# second time, and when the two searches DISAGREE the provenance line carries both
# counts (`cyanrip@cef0f629:src/cyanrip_log.c:432-440`, format string
# `Pregap source: sub-channel (not signalled by TOC; two searches read %i and %i
# frames, the first is used)`). Checked BEFORE `_PREGAP_SOURCE`, which would
# otherwise take the whole value as a source name. Spelled out word for word, so a
# reworded trailer (say, a build that used the second search) does not match here
# and falls through to `_PREGAP_SOURCE`, where it is kept verbatim instead of being
# read as "the first is used". `-?`: the counts are `%i` of an LSN difference, and
# a sign the ripper prints is read, not refused.
#
# **`.38` adds a clause between the two (the fork's round 45 lap 9 S9).** Where the
# formatted-Q search left one sector undecided and a raw P-W re-read decided it
# (`pregap_reread.py`), the provenance names that sector, in two forms
# (`cyanrip@6366c078:src/cyanrip_log.c:697-710`):
#
#     sub-channel (not signalled by TOC; formatted Q left LSN %i undecided, a raw
#     P-W re-read decided it)
#     sub-channel (not signalled by TOC; formatted Q left LSN %i undecided, a raw
#     P-W re-read decided it; two searches read %i and %i frames, the first is used)
#
# The first has no counts and is read by `_PREGAP_SOURCE` below, whole, as a source
# starting `sub-channel`, which is what every reader of a sub-channel pre-gap keys
# on (`rip_audit.render`). The second has the two counts after the new clause, so
# the optional `rawpw` group admits that clause here: without it the line fell
# through to `_PREGAP_SOURCE`, kept whole, its two counts not read (their S16).
# **`.40` says apart a sector no passing read decided (their round 47 lap 1 S6)**:
# `raw P-W reads one bit from passing the CRC decided it` in the same two places
# (`cyanrip@9559c6fd:src/cyanrip_log.c:751-757,766-770`), so the clause takes both.
# **From `.41` the sector may be a stretch**, `LSN 21078 to 21079` (their round 48 lap
# 1 S5, `cyanrip@178ed480:src/cyanrip_log.c:771-797`), and is taken in every form.
#
# `provenance` is everything before the counts; with `)` added it is the agreeing
# form's whole value, so a two-search line and the matching one-search line give
# the same `pregap_source`, and only the pair differs.
_PREGAP_SOURCE_TWO_SEARCHES = re.compile(
    r"^\s{1,8}Pregap source:\s+(?P<provenance>sub-channel \(not signalled by TOC"
    r"(?P<rawpw>; formatted Q left LSN -?\d{1,9}(?: to -?\d{1,9})? undecided, "
    r"(?:a raw P-W re-read|"
    r"raw P-W reads one bit from passing the CRC) decided it)?); two searches "
    r"read (?P<first>-?\d{1,9}) and (?P<second>-?\d{1,9}) frames, the first is "
    r"used\)\s*$"
)
# FORK-ONLY, from `.27` (their round 36 lap 8 S21): what the sub-channel search
# saw, one line below `Pregap source:` (or below `Pregap LSN:` when no source is
# printed) for every track a search ran on, found or not
# (`cyanrip@b2ffd42:src/cyanrip_log.c:476-489`, their P2 row
# `cyanrip@b2ffd42:PROVIDER-CONTRACT.md:300`):
#
#     Pregap search: 37 sectors asked; 2 reads failed the CRC; 0 sectors gave no
#     frame passing it; 3 frames were another sector's; 0 had no address; frames
#     answer +0 sectors off[; 200-retry pass ran][; LSN A to B undecided]
#
# The line pattern claims the label and takes the value whole; the value is read
# by `pregap_search.read_search`, whose own pattern is bounded and applied to a
# value capped in length. So a reworded value is still claimed, and kept as
# `unrecognised`, rather than falling into the skimmed residue. Unbounded on the
# value on purpose, and still linear: nothing before `.*` can match what it does.
_PREGAP_SEARCH = re.compile(r"^\s{1,8}Pregap search:\s{1,8}(?P<value>\S.*)$")
#: What `TrackResult.pregap_source` reads when the two-search form was printed:
#: the provenance part of the line, which is the agreeing form's whole value
#: (`cyanrip@cef0f629:src/cyanrip_log.c:443`). The counts go to their own field.
#: (The `.38` form with a raw P-W re-read keeps that clause in the provenance; see
#: `_PREGAP_SOURCE_TWO_SEARCHES`.)
PREGAP_SOURCE_SUB_CHANNEL: Final[str] = "sub-channel (not signalled by TOC)"


# "  EAC CRC32:     A1B2C3D4" with an optional "(after N rips)" suffix — the
# rip-pass count for the track (1 if absent; higher means -Z secure re-reads).
_EAC_CRC = re.compile(
    r"^\s+EAC CRC32:\s+(?P<crc>[0-9A-Fa-f]{8})"
    r"(?:\s+\(after\s+(?P<rips>\d+)\s+rips?\))?"
)
# A DATA track's two rows (`+platterpus.23` onward), printed in its block when its
# sectors were copied (`t->computed_crcs`), from `cyanrip@aa45b975:src/cyanrip_log.c:
# 539-548`:
#
#     "\n  CRC32:         %08X\n"
#     "  Sector EDC:    none to check\n"
#     "  Sector EDC:    %i of %i sectors mismatched\n"
#     "  Sector EDC:    all %i sectors match\n"
#
# `CRC32:` cannot be confused with `EAC CRC32:` above: here the label follows the
# indentation directly. The value goes to `TrackResult.data_crc32` and never to
# `copy_crc`, which is AUDIO's EAC CRC (see the field's note). The EDC value is
# kept verbatim; bounded at 200 characters like every free-text value here.
_DATA_CRC32 = re.compile(r"^\s+CRC32:\s+(?P<crc>[0-9A-Fa-f]{8})\s*$")
_DATA_SECTOR_EDC = re.compile(r"^\s+Sector EDC:\s+(?P<value>\S(?:.{0,198}\S)?)\s*$")
# "    Accurip v1:  12345678 (accurately ripped, confidence 3)" — the
# parenthetical varies ("not found, either a new pressing, or bad rip"). `.37`
# spells the label `AccurateRip` (S25, `cyanrip@a815ed3:src/cyanrip_log.c:1119`,
# its columns shifted); both labels read alike, as here and in the two below.
_ACCURIP_TRACK = re.compile(
    r"^\s+(?:Accurip|AccurateRip) v(?P<version>[12]):\s+(?P<crc>[0-9A-Fa-f]{8})"
    r"(?:\s+\((?P<result>[^)]*)\))?"
)
# "    Accurip 450: BF62B1DA (matches Accurip DB, confidence 200, track is
# partially accurately ripped)" — ONE frame's checksum (see `one_frame_match`).
# `.17` rewords the tail (round 27 lap 4); only `confidence N` is read, so both parse.
_ACCURIP_OFFSET = re.compile(
    r"^\s+(?:Accurip|AccurateRip) 450:\s+(?P<crc>[0-9A-Fa-f]{8})"
    r"(?:\s+\((?P<result>[^)]*)\))?"
)
_ACCURIP_CONFIDENCE = re.compile(r"confidence\s+(?P<value>\d+)")
# "  Accurip:       disc found in database (max confidence: 200)" — the per-track
# line that says WHETHER a database lookup happened at all. Also seen: "disabled"
# (AccurateRip off), "error" (lookup failed), "disc not found in database".
#
# It was on the ignore list, with the written reason that the per-track
# `Accurip vN:` rows only print when the disc was found — so a row's presence was
# taken as proof a comparison occurred. **That is false**: cyanrip prints the
# per-track CRC rows in every state, including `disabled`. The consequence was
# that a disc nobody ever looked up rendered as "in DB, no match", which asserts
# both that the disc is in the database and that our read disagreed with it
# (audit, 2026-07-31).
# Indented, so never the disc-level `AccurateRip:` row (`_ACCURATERIP_DISC_STATUS`).
_TRACK_ACCURIP_STATUS = re.compile(
    r"^\s+(?:Accurip|AccurateRip):\s+(?P<status>\S(?:.*\S)?)\s*$"
)
# Finish report.
_ACCURATE_TOTAL = re.compile(
    r"^Tracks ripped accurately:\s+(?P<hit>\d+)/(?P<total>\d+)"
)
# "Tracks ripped partially accurately: 2/2" — offset-variant matches; from round 31
# "Tracks matched on one frame only: 2/2", the same fraction (the fork's round 30
# lap 11 S16, `cyanrip@a081fcf:src/cyanrip_log.c:1047`). Both read, one meaning.
_PARTIAL_TOTAL = re.compile(
    r"^(?:Tracks ripped partially accurately|Tracks matched on one frame only):"
    r"\s+(?P<hit>\d+)/(?P<total>\d+)"
)
# "Ripping errors: 3", and from the fork's `+platterpus.20`, whenever paranoia
# skipped anywhere on the disc, "Ripping errors: 2589 (including 2586 paranoia
# skips)". The fork prints the suffix with `%llu (including %llu paranoia skip%s)`
# (`cyanrip@0c692ed:src/cyanrip_log.c:1048-1053`), and N there is the drive's and
# encoders' count PLUS the skips (`crip_ripping_errors()`,
# `cyanrip@0c692ed:src/cyanrip_main.h:530-547`). A line with no suffix counts no
# skips, whichever build wrote it, because no earlier build counted them (their
# round 30 lap 9 S11). `count` is unchanged, so every older line parses exactly as
# it did; `skips` is new and optional, bounded at a uint64's twenty digits.
#
# Why we need M at all: the read-speed ladder steps the disc down on what the
# DRIVE failed, and a skip is paranoia giving up on verifying a stretch, which our
# rule handles per track (`read_speed_ladder._instability_explains_arm`). Without
# M, `.20`'s count carries the skips into the ladder (their S12).
#
# `parts` (TASKS R174) is the wording the fork's round 41 lap 1 S16 proposes for
# a build after `.33`, every part of N named: `Ripping errors: 57 (28 frame reads
# failed, 28 paranoia skips, 1 track not finished)`. It starts with a digit, so it
# can never take `including`'s line, and it is bounded at 399 characters with no
# parentheses inside. `ripping_error_parts` reads it; both wordings are read until
# the fork stops printing the old one, which it does only after we read both.
_RIP_ERRORS = re.compile(
    r"^Ripping errors:\s+(?P<count>\d+)"
    r"(?:\s{1,4}\((?:including\s{1,4}(?P<skips>\d{1,20})\s{1,4}paranoia\s{1,4}skips?"
    r"|(?P<parts>\d[^()]{0,398}))\))?"
)
# "Encoder errors: none; 3 tracks encoded" — NEW in +platterpus.14, their §0.3,
# printed directly below `Ripping errors:` at the same value column.
#
# **Why we parse it rather than ignore it as an unknown line.** The rename above
# splits one claim in two: the per-track block now reports the READ and this line
# reports the ENCODE. A parser that took the first half and dropped the second
# would read a disc whose encode failed as a clean rip — which is the exact defect
# their §0.3 exists to fix, inherited by us at the moment they fix it on their
# side. Taking half of a split claim is worse than taking neither.
#
# The whole value is captured and interpreted in the handler rather than being
# pinned arm-by-arm here, because their three arms carry a bounded track list that
# may end `, list truncated` — and a pattern tight enough to enumerate the arms is
# a pattern that stops matching the first time one gains a clause. Parsers of
# external output are best-effort and never raise (`CLAUDE.md`).
_ENCODER_ERRORS = re.compile(r"^Encoder errors:\s+(?P<value>\S(?:.*\S)?)\s*$")
#: How the failure arm states its count: "2 tracks failed (2, 3)", "1 track failed
#: (2)". Singular and plural, because their spec derives the plural from the count
#: rather than spelling `track(s)`.
#:
#: **Every quantifier bounded**, because `tests/test_regex_bounded_time.py` caught
#: the unbounded form as super-linear and it is right to: this runs against
#: external output on a worker thread, and a long line of whitespace would make it
#: backtrack. A CD holds at most 99 tracks, so four digits is already generous.
_ENCODER_FAILED_COUNT = re.compile(r"(?P<failed>\d{1,4})\s{1,4}tracks?\s{1,4}failed")
# `    not written whole: o/2.flac` — the fork's `.27`: one line per file a failed
# encoder left, directly below `Encoder errors:` when that line names a failed
# track (`cyanrip@709337a:src/cyanrip_log.c:327-345`, their P2 at
# `cyanrip@302dba8:PROVIDER-CONTRACT.md:286`). The path is the source's `%s`, so
# it is taken whole, any length (`written_whole.bound_path` bounds it), and only
# after the footer's `Encoder errors:` line: see `_take_not_written_whole`.
_NOT_WRITTEN_WHOLE = re.compile(r"^\s{1,8}not written whole: (?P<path>.+)$")
# "Interrupted at: track 1, mid-read" / "Interrupted at: between tracks, no read
# in progress" — added by the fork in round 13 to answer OUR round-12 ask: which
# track was in progress when a rip was interrupted, which the log could not say.
# Appears if and only if `Rip completed:  no`, so it can never contradict it.
#
# Parsed the day their lap arrived, because the alternative is the pattern we had
# spent that same day apologising for: they build a field at our request and we
# read none of it. Captured VERBATIM rather than split into track and phase — the
# two published forms are prose, a third is cheap for them to add, and a consumer
# that re-derives structure from prose breaks on the third one.
_INTERRUPTED_AT = re.compile(r"^Interrupted at:\s+(?P<where>\S(?:.*\S)?)\s*$")
# The two shapes the verbatim value above can take, applied to the captured VALUE,
# never to a line. The fork publishes exactly these two in its stable P2 section:
# `cyanrip_log.c:1037` `Interrupted at: track %i, mid-read` and `:1040`
# `Interrupted at: between tracks, no read in progress` (round 28 lap 3 provider
# contract, `docs/handshake/inbound/artifacts/round-28-lap-03-provider-contract-
# g74872db.md`, source anchor `7e274be9994d1010`).
#
# Why read structure out of a value this module keeps verbatim on purpose: the
# EAC-compatible log said a track that was interrupted mid-read was "never
# extracted" (the 2026-09-28 Full acceptance run, F5), and the audit graded that track's
# partial file as a clean track (F6). Both need ONE fact — was a read in progress,
# and of which track — so it is read here, once, by `interruption_point`. The
# verbatim text stays the record. A third shape matches neither pattern and reads
# as not determined, so the fork adding one costs us a hedged sentence, never a
# wrong one.
#
# `\d{1,2}`: a CD holds at most 99 tracks, and a bounded quantifier keeps
# `tests/test_regex_bounded_time.py` honest.
_INTERRUPTED_MID_READ = re.compile(r"^track (?P<track>\d{1,2}), mid-read$")
_INTERRUPTED_BETWEEN_TRACKS = re.compile(r"^between tracks, no read in progress$")
# `Tracks to rip:  1, 2, 3` or `Tracks to rip:  all` — which tracks the ripper was
# told to extract, in its own words (`cyanrip_log.c:887` `Tracks to rip:  %s`, each
# element `%i%s` at `:890`, P2 stable, same contract as above). Listed as a
# "candidate: partial-rip marker" in `_IGNORED_DISC_LINES` from 2026-07-31 until
# 2026-09-28, when the cancelled rip of the Full acceptance run showed what dropping it cost:
# a rip asked for 3 of 14 tracks had an EAC-compatible log that counted all 14 as
# "never extracted", because nothing in the parsed log said only 3 were requested.
_TRACKS_TO_RIP = re.compile(r"^Tracks to rip:\s+(?P<value>\S(?:.*\S)?)\s*$")
_FINISHED_AT = re.compile(r"^Ripping finished at\s+(?P<when>\S(?:.*\S)?|[^\S\n])\s*$")
# The "Paranoia status counts:" block header, then indented "KEY:  N" lines.
_PARANOIA_HEADER = re.compile(r"^Paranoia status counts:\s*$")
# The SAME header, indented, inside a track block. The fork emits one per
# track — 14 of them in `output_reference/cyanrip_fork_flac/…police_classics.log`
# against a single disc-level block at column 0 — because we asked for them (W1).
# The column-0 anchor above meant all 14 fell through unread for months, while a
# comment in `parsers/rip_log.py` asserted cyanrip "only emits disc-wide today".
# The artifact was in this repository the whole time (found 2026-08-24).
#
# Why the distinction matters rather than being tidiness: under `-Z` the
# DISC total sums every pass while the per-track figure is the LAST pass, so the
# disc number over-reports distinct events by the re-read factor. The per-track
# counts are the only thing in the log that can separate them.
_TRACK_PARANOIA_HEADER = re.compile(r"^\s+Paranoia status counts:\s*$")
# "    Scope:  the last of 3 reads; the disc totals below sum all of them" — added
# by the fork in round 13 lap 3 as their fix for the over-reporting we reported in
# that same round. Printed only when a track was actually re-read.
#
# **It broke this parser, and their `HANDSHAKE-BREAKING: none` is right for a
# line-reader and wrong for a block-reader.** Every other member of this block is
# `KEY: <int>`; `in_track_paranoia` ended the moment a line stopped matching that
# shape, so `Scope:` terminated the block and the READ/VERIFY/OVERLAP lines after
# it were dropped — silently, on the very feature added to consume them. Found by
# running their new golden reference through the real parser instead of reading
# the delta, which is what their CC-1 asks for.
#
# The general lesson, and it belongs in `docs/seam-rules.md`: **"additive" is
# relative to where you add.** A line appended to a document is additive; a line
# inserted into a block whose members share a shape changes that shape.
_TRACK_PARANOIA_SCOPE = re.compile(r"^\s+Scope:\s+(?P<text>\S(?:.*\S)?)\s*$")
_PARANOIA_LINE = re.compile(r"^\s+(?P<key>[A-Z][A-Z_]*):\s+(?P<count>\d+)\s*$")
# Per-track "File(s):" header; the filename is the next indented line.
_FILES_HEADER = re.compile(r"^\s+File\(s\):\s*$")
# ReplayGain / R128 tags cyanrip writes into the FLAC (in the Metadata block):
#   "    REPLAYGAIN_TRACK_GAIN:         -4.10 dB" / "    R128_TRACK_GAIN:  229"
_REPLAYGAIN = re.compile(
    r"^\s+(?P<key>REPLAYGAIN_[A-Z_]+|R128_TRACK_GAIN):\s+(?P<val>\S(?:.*\S)?|[^\S\n])\s*$"
)
# The album loudness block header (comes after the last track), then indented
# loudness lines shared with the per-track summaries.
#
# **Anchored on cyanrip's words only.** The full line reads
# `Album Loudness Summary:`, but only `Album Loudness` is cyanrip's — their P2
# lists exactly that, from `cyanrip_encode.c:757`; the ` Summary:` tail comes from
# FFmpeg's `ebur128` filter, which their P3 explicitly marks as libavfilter's
# wording that "moves when FFmpeg does". Requiring the tail meant one upstream
# rewording would have emptied `album_loudness` entirely and silently — the whole
# block, not one field. Found by diffing their round-5 P3 against our patterns
# (handshake round 5 §4d's sibling finding).
#
# `\b` rather than `$`: the header must still match with the FFmpeg tail present,
# which is every log we have.
_ALBUM_LOUDNESS_HEADER = re.compile(r"^Album Loudness\b")
_LOUDNESS_I = re.compile(r"^\s+I:\s+(?P<v>-?\d+(?:\.\d+)?)\s+LUFS")
_LOUDNESS_LRA = re.compile(r"^\s+LRA:\s+(?P<v>-?\d+(?:\.\d+)?)\s+LU")
# Bounded like every pattern in the fork block: this one feeds the SAMPLE-peak
# sub-header path, and `float()` has no 4300-digit ceiling — it returns `-inf`,
# which slipped past the "> 0.0" refusal and computed a concrete peak of exactly
# 0.0, i.e. digital silence, from unparseable input (audit, 2026-07-31).
_LOUDNESS_PEAK = re.compile(r"^\s+Peak:\s+(?P<v>-?\d{1,6}(?:\.\d{1,6})?)\s+dBFS")

# --- The album loudness/peak facts, from the rows cyanrip OWNS ---------------
#
# FORK-ONLY, and the reason this block exists: everything above reads the album
# figures out of FFmpeg's `ebur128` summary (the `Integrated loudness:` /
# `Sample peak:` sub-headers and their `I:` / `LRA:` / `Peak:` value lines). The
# fork's provider contract puts that whole block in **P3 — unstable wording**:
# *"Also unstable, and not ours: the loudness block FFmpeg's `ebur128` filter
# prints … That wording belongs to libavfilter and moves when FFmpeg does. Prefer
# the … lines in P2, which are ours."* Meanwhile their **P2 — stable log lines
# (the API)** declares these four at column 0, from `cyanrip_encode.c:847-853`:
#
#     Album integrated loudness (R128): -7.4 LUFS
#     Album loudness range (R128):      3.0 LU (-10.0 to -6.9 LUFS)
#     Album sample peak level:          0.0 dBFS
#     Album true peak level:            0.3 dBFS
#
# We were reading the disclaimed wording and dropping the guaranteed one — and
# dropping it *silently*, with no `_IGNORED_DISC_LINES` entry, which is the exact
# failure shape this file's whole test history is about. Measured on the round-12
# artifacts (`golden-reference.log`, `sample-interrupted.log`): 4 of the 8-9
# unclaimed column-0 lines per log were these rows.
#
# **Precedence is explicit, not positional.** In every log we have the ebur128
# block prints first and these rows print after it, so a plain overwrite would
# happen to work — but "it happens to come second" is not a rule. Each row below
# records its value as STABLE (`_Disc.record_album_loudness(..., stable=True)`),
# and the ebur128 scrape refuses to overwrite a key already marked stable. So the
# order of the two blocks in the file cannot change which source wins.
#
# **The ebur128 path stays as a fallback, and it is needed** — it is not legacy
# dead code. These four rows arrived in the fork at handshake round 8 — their own
# lap 11 §D lists them under "New stable lines (P2)" and adds that they are
# "emitted after libavfilter's `Album Loudness Summary:` block, which is unchanged
# and still there" (`docs/handshake/inbound/round-08-lap-11.md`).
#
# **The range this covers, stated as measured rather than as a snapshot.** Two
# committed logs print the ebur128 block and NONE of these rows, and each is a
# build somebody still runs:
#   * `output_reference/cyanrip_flac/cyanrip_flac_police_classics.log` — banner
#     `cyanrip 0.9.3 (release)`, i.e. the deployed stock package an AppImage user
#     has today.
#   * `output_reference/cyanrip_fork_flac/cyanrip_fork_police_classics.log` —
#     banner `cyanrip 0.9.4-rc1+platterpus.5-beta.1`, a FORK build that prints the
#     `Sample peak:` sub-header and none of these rows.
# Drop the fallback and both of those lose their album loudness entirely. Stock
# 0.9.4 is *expected* to behave like stock 0.9.3 here, since these rows are the
# fork's addition and upstream has not taken them — but no stock 0.9.4 log is
# committed, so that is an inference and is not claimed as measured.
#
# **Matched at column 0 and NOT gated on the album block's header.** The header
# (`Album Loudness Summary:`) is itself half-libavfilter wording, so requiring it
# would re-introduce the dependency this change removes: a build that stops
# printing the ebur128 summary would still print these four rows, and they would
# still have to be read.
#
# Digits bounded like every pattern in this block, for the reason stated above
# `_LOUDNESS_PEAK`: an unbounded run of digits reaches `float()`, which has no
# 4300-digit ceiling and returns `inf` rather than raising.
#
# Named groups, never column splits (CLAUDE.md): the label's internal run of
# spaces is cyanrip's alignment padding and is not a field separator.
_ALBUM_INTEGRATED_LOUDNESS = re.compile(
    r"^Album integrated loudness \(R128\):\s+"
    r"(?:(?P<v>-?\d{1,6}(?:\.\d{1,6})?)\s+LUFS|unknown\s{1,4}\((?P<why>[^()\n]{1,160})\)"
    r")"
)
# `unknown (no audio track finished)` in each of the four rows: the fork's round
# 42 lap 1 S23, accepted in our lap 2 S13, for a run in which no audio track
# finished (then neither the `Album Loudness` header nor libavfilter's block
# prints). Read as the reason, kept in `_Disc.album_loudness_unknown`, and no
# value: the four keys stay absent rather than hold a word where a number goes.
# Only the range itself is captured. The trailing `(low to high LUFS)` is real and
# is deliberately NOT folded in: `album_loudness` has exactly the four keys the
# report schema and the results-pane label already read, and inventing two more
# here would change what the JSON carries for a reason nothing asked for.
_ALBUM_LOUDNESS_RANGE = re.compile(
    r"^Album loudness range \(R128\):\s+"
    r"(?:(?P<v>-?\d{1,6}(?:\.\d{1,6})?)\s+LU\b|unknown\s{1,4}\((?P<why>[^()\n]{1,160})\)"
    r")"
)
# Two peaks, two rows, two keys — the row says which peak it reports, so unlike
# the sub-header form there is no state to arm and nothing to get out of sync.
# That ambiguity (a true peak landing in EAC's sample-peak row) is a whole comment
# block further up this file; these rows make it unrepresentable.
_ALBUM_SAMPLE_PEAK_LEVEL = re.compile(
    r"^Album sample peak level:\s+"
    r"(?:(?P<v>-?\d{1,6}(?:\.\d{1,6})?)\s+dBFS|unknown\s{1,4}\((?P<why>[^()\n]{1,160})\)"
    r")"
)
_ALBUM_TRUE_PEAK_LEVEL = re.compile(
    r"^Album true peak level:\s+"
    r"(?:(?P<v>-?\d{1,6}(?:\.\d{1,6})?)\s+dBFS|unknown\s{1,4}\((?P<why>[^()\n]{1,160})\)"
    r")"
)

# cyanrip's own log signature, the last line: "Log FUN512: <base64>".
#
# **Deliberately permissive, with the shape checked SEPARATELY** — see
# :func:`fun512_signature_is_malformed`. Tightening this pattern would collapse two
# different claims into one: a signature of the wrong shape would stop matching, and
# `has_log_checksum` would then report *"no FUN512 checksum"* about a log that
# plainly has one. `none` and `unknown (reason)` are different claims (seam rules),
# and for a log-integrity line the difference decides whether a reader suspects a
# truncated rip or a wrong digest.
_LOG_CHECKSUM = re.compile(r"^Log FUN512:\s+(?P<sig>\S+)")

#: The exact length of a well-formed FUN512 signature, and it is DERIVED rather
#: than observed: a 512-bit digest in a 64-character alphabet needs
#: ``ceil(512 / 6) == 86`` characters. Measured agreement, on 8 signatures from two
#: separate rig bundles (2026-08-23 and 2026-08-26): every one is exactly 86.
#:
#: **Why we check a length at all.** The fork's own mutation sweep (relayed
#: 2026-08-27) found that `for (int j = 0; j < strlen(digest_str); j++)` in
#: `fun512.c` mutated to `<=` **survived** — an extra iteration over the digest
#: string that no test of theirs noticed. Our side accepted it silently too:
#: `(?P<sig>\S+)` takes any run of non-whitespace of any length, so an 87-character
#: digest would have been recorded, rendered and archived as if it were fine. Their
#: output is external input (seam rules, inbound half) and its *shape* is part of
#: what we validate.
FUN512_SIGNATURE_LENGTH: Final[int] = 86

#: The alphabet, measured over the same 8 signatures: base64url with `.` for `-`.
_FUN512_ALPHABET: re.Pattern[str] = re.compile(r"\A[A-Za-z0-9._]+\Z")


def fun512_signature_is_malformed(signature: str) -> str | None:
    """Why ``signature`` is not a well-formed FUN512 digest, or ``None`` if it is.

    Returns a *reason*, never a bare bool, because the caller has to be able to say
    which of two very different things happened — a log with no signature at all
    (a rip killed before its normal path wrote it) versus a log whose signature is the wrong shape
    (a digest computed wrongly). Reporting the second as the first is the exact
    conflation this project's rules forbid.

    Never raises: it is a parser of external output.
    """
    if not signature:
        return "empty"
    if len(signature) != FUN512_SIGNATURE_LENGTH:
        return (
            f"{len(signature)} characters, expected {FUN512_SIGNATURE_LENGTH} "
            f"(a 512-bit digest in a 64-character alphabet needs exactly that many)"
        )
    if _FUN512_ALPHABET.match(signature) is None:
        bad = sorted({ch for ch in signature if not _FUN512_ALPHABET.match(ch)})
        return f"characters outside the base64url alphabet: {bad!r}"
    return None


# FORK-ONLY (round 7). `Handshake:      round 7 lap 7 OPEN, verdict HOLD -- NOT a
# released build`. Anything after the label, to end of line: see `_take_handshake_note`
# for why this is not decomposed.
_HANDSHAKE_NOTE: re.Pattern[str] = re.compile(r"^Handshake:\s+(?P<note>\S.*)$")
# FORK-ONLY (round 7). `Consumer:       not identified (no --consumer given)`, or the
# `name/version` string we will start passing.
_CONSUMER: re.Pattern[str] = re.compile(r"^Consumer:\s+(?P<consumer>\S.*)$")

#: An indented line consisting of NOTHING BUT a parenthetical — the shape the fork
#: uses to qualify the line above it.
#:
#: **Added 2026-08-17, round 10 lap 3.** Their released rendering is two lines:
#:
#:     Handshake:      round 9 lap 11 closed, verdict GO -- released build
#:                     (declared at build time, not verified by cyanrip)
#:
#: The qualifier is the whole point of their fix — it says who declared the claim and
#: that cyanrip did not verify it. **Every reader here anchored on `^Handshake:`, so we
#: would have captured the confident half and dropped the disclaimer**, surfacing
#: `-- released build` as though it were verified. That is the exact defect they had
#: just repaired, re-created on our side by a line-oriented parser.
#:
#: **Why fold rather than add a continuation rule.** A rule matching "any indented
#: parenthetical after a note" would graft `Consumer:`'s own qualifier —
#: `(reported by the caller, not verified by cyanrip)` — onto the handshake note,
#: because that line intervenes two lines later. Folding is adjacency-correct by
#: construction: a qualifier joins the line it follows, whichever label that is.
#:
#: Deliberately narrow: **indented, one balanced parenthetical, nothing else.**
#: cyanrip's other indented rows (`Peak:`, the `Gaps:` block, track tables) carry a
#: field and do not match, so no existing rule sees different input. Bounded to 200
#: characters like every pattern in this module.
_CONTINUATION: re.Pattern[str] = re.compile(r"^[ \t]+\([^()]{1,200}\)[ \t]*$")


#: Patterns that shape the INPUT before any line rule sees it, rather than
#: recognising a line's content.
#:
#: **Enumerated in the module, not exempted in the test.** The completeness sweep in
#: `tests/test_parsers_cyanrip_log.py` derives its expected set from these groups
#: precisely so a new pattern fails the sweep instead of quietly requiring a test-side
#: allowlist — the shape that hid 16 of the fork's fatal strings behind a prefix filter
#: in round 5. A pre-processing pattern is still something we recognise; it just acts on
#: the line's *shape* rather than its content.
_PREPROCESS_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("continuation", _CONTINUATION),
)

#: Patterns that decide **which format a document is**, not what a line means.
#:
#: A group of its own because the completeness sweep
#: (`test_rule_tables_are_a_complete_enumeration_of_this_module`) requires every
#: compiled pattern in this module to sit in a named, enumerable group, and this one
#: belongs in none of the others: it is not a cyanrip line we recognise, it is the
#: *other* format's header, matched so `looks_like_cyanrip_log` can refuse rather
#: than guess. Filing it under "things we parse" would put a legacy-format line into the
#: generated consumer contract's list of cyanrip output we read, which is a claim
#: about the seam that is not true.
#:
#: Adding the group rather than exempting the pattern in the test is the same
#: reasoning that sweep's own docstring gives for moving its allowlist into the
#: module: a hand-maintained exemption living in the checker is the shape that hid
#: 16 of the fork's fatal strings behind a prefix filter.
_DISCRIMINATOR_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("legacy_header", _LEGACY_HEADER),
)


def has_log_checksum(text: str) -> bool:
    """Whether a cyanrip log carries its own ``Log FUN512:`` signature line.

    Public because a **second** caller needs the same question answered and the
    answer must not be spelled twice: :mod:`platterpus.adapters.ripper_log_verify`
    uses it to tell a log with *no* checksum (a rip stopped part-way — the ripper
    was killed before writing its footer) from a log whose checksum *disagrees*
    with its body (the file was altered after signing). Those are opposite
    findings, and until 2026-08-20 both rendered as "does not match its own
    FUN512 checksum", which was false in kind for every cancelled rip.

    Derived from OUR read of the artifact on purpose. The ripper's own
    "No FUN512 checksum found" wording would be the easy discriminator and is
    the one the fork asked us not to build on (lap-12 J4: that string is
    genopt's, not theirs, and one upstream sync from changing).

    Never raises.
    """
    return any(_LOG_CHECKSUM.match(line) for line in text.splitlines())


def _fold_continuations(text: str) -> list[str]:
    """Lines, with each parenthetical qualifier joined onto the line it qualifies.

    Never raises: an unmatched or leading continuation is emitted unchanged rather
    than dropped, because a line we do not understand is still a line the binary
    wrote (this module's forward-compatibility rule).
    """
    folded: list[str] = []
    for line in text.splitlines():
        if folded and _CONTINUATION.match(line):
            folded[-1] = f"{folded[-1].rstrip()} {line.strip()}"
        else:
            folded.append(line)
    return folded


# ---------------------------------------------------------------------------
# Lines a FORK of cyanrip will print, parsed before they exist
# ---------------------------------------------------------------------------
# Read the "Forward compatibility" paragraph in this module's docstring first.
# Every pattern in this block is bounded (`\d{1,N}`, never `\d+`): an unbounded
# group is both a ReDoS shape (tests/test_regex_bounded_time.py) and the way an
# over-4300-digit run reaches a conversion at all.
#
# --- 1. the per-track SAMPLE peak (docs/cyanrip-fork.md Part C §2.1) ---
#
# THE TRAP THIS BLOCK EXISTS TO AVOID. EAC's per-track `Peak level` row is the
# **sample** peak as a percentage of full scale, and it *cannot exceed 100 %*.
# cyanrip already prints a **true** (4x-oversampled) peak — `True peak:` /
# `Peak: 0.3 dBFS` — which is a DIFFERENT quantity that legitimately goes over
# full scale: all fourteen tracks of the committed reference disc do
# (`REPLAYGAIN_TRACK_PEAK` 1.008499–1.097464, i.e. 100.8 %–109.7 %). So the true
# peak must NEVER reach `TrackResult.peak_level`; rendering it would print a wrong
# number into EAC's row where today we honestly print "(not reported by the
# ripper)". Only a line that says **sample** peak is accepted, and even then a
# value above full scale is refused (see `_sample_peak_fraction`).
#
# FORK-ONLY. Two shapes are accepted because cyanrip's own log has both styles and
# the upstream print site is UNREAD (the doc says so explicitly):
#   inline —   "  Sample peak:  -0.5 dBFS"     (the shape §2.1 proposes)
#   header —   "  Sample peak:" / "    Peak:  -0.5 dBFS"  (how `True peak:`
#              is already printed, so arguably the likelier of the two)
# The unit is REQUIRED. A bare "Sample peak: 0.942" is refused rather than guessed
# at, because dBFS and a linear fraction are indistinguishable in that range and an
# archival peak read in the wrong unit is worse than a labelled gap.
#
# THREE SPELLINGS, and all three must stay. The fork renamed this line twice in
# two rounds — `Peak level:` -> `Sample peak level:` at pin `ad65a24`, because
# once a `True peak level:` row was printed beneath it the old label no longer
# said *which* peak it reported. That reasoning is right, and it means logs on
# users' disks carry every spelling:
#
#   `Peak level:  99.7%`                       0.9.3 and the round-5 fork pins
#   `Sample peak level: 100.0% (0.0 dBFS)`     pin `ad65a24` onward
#   `Sample peak:  0.0 dBFS`                   the sub-header + value form
#
# A parser for an *archival* format cannot drop a spelling when the producer
# renames one: the old logs do not get regenerated. Verified against the round-6
# reference — the two-word form matched and the three-word form did not, so this
# rename would have silently emptied the peak column on every rip made with the
# new pin. That is why §D1's renames were the first thing checked, and it is the
# only thing in that release that could break a working consumer.
#
# The trailing dBFS parenthetical on the new form is deliberately NOT captured
# here — `True peak level:` is its own line and its own field, and folding a
# second value out of this row would recreate the which-peak-is-it ambiguity the
# rename exists to remove.
_SAMPLE_PEAK = re.compile(
    r"^\s+(?:Sample peak level|Sample peak|Peak level):\s+"
    r"(?P<value>-?\d{1,6}(?:\.\d{1,6})?)\s*(?P<unit>dBFS|%)"
)

# NOT PARSED YET, and deliberately not stubbed: the fork's own `True peak level:`
# row (their P2 `cyanrip_log.c:255`) and its `Integrated loudness (R128):` /
# `Loudness range (R128):` siblings. We currently take those values by scraping
# FFmpeg's `ebur128` block, whose wording their P3 explicitly disclaims as
# libavfilter's and liable to move. Migrating to the fork-owned rows is the right
# call and needs a report-schema field per value, so it is queued (TASKS) rather
# than half-landed here — a regex with no field behind it is dead code that reads
# as coverage. *Absent means absent*, which is this module's standing rule.
# The sub-header form of both peaks. Captured together so the ONE piece of state
# it arms ("which peak does the next `Peak:` line report?") cannot get out of sync:
# a `True peak:` header must actively DISARM sample-peak capture, or the existing
# true peak would silently land in EAC's sample-peak row — the exact bug above.
_PEAK_KIND_HEADER = re.compile(r"^\s+(?P<kind>True|Sample) peak:\s*$")

# --- 2. the per-track extraction speed / elapsed (§2.3) ----------------------
#
# FORK-ONLY. EAC prints a per-track `Extraction speed` as a multiple of 1x read
# speed ("1.6 X"); upstream cyanrip prints no per-track timing at all (the fork
# does) — 14 empty cells on a 14-track disc. §2.3's upstream change is "stamp a
# monotonic clock per track and print the elapsed, optionally with the derived
# speed", so BOTH halves are read: the speed multiple fills EAC's row directly,
# the elapsed is recorded on its own field.
#
# `^\s+` matters: cyanrip's *disc* banner already has a column-0 "Speed:" row
# (the drive's speed-changeability), and `_SPEED_CAP` claims that one. These two
# cannot collide because this pattern requires indentation and that one forbids it.
_TRACK_SPEED = re.compile(
    r"^\s+(?:Extraction speed|Rip speed|Read speed|Speed):\s+"
    # `[xX]\b` so "1.6x" and "1.6 X" both match while "1.6xyz" does not.
    r"(?P<value>\d{1,6}(?:\.\d{1,3})?)\s?[xX]\b"
)
# The elapsed wall-clock, as PLAIN SECONDS — the only shape any cyanrip has ever
# emitted for it (`cyanrip_log.c:424`, `Elapsed:            %.2f s`).
#
# **A CLOCK-FORM SIBLING USED TO LIVE HERE AND WAS RETIRED 2026-08-21.** It read
# `Elapsed: (HH:)MM:SS(.mmm)` anchored to end-of-line, written speculatively by
# analogy with cyanrip's *disc-level* `Duration:` style while §2.3 was still an
# upstream ask. Three measurements retired it, and the third is the one that
# matters:
#
#   1. It matched **0 of 19** committed fork logs and 0 of 11 stock logs.
#   2. The fork's own published P2 inventory carries exactly one `Elapsed:`
#      format string, and it is the seconds form above.
#   3. The shape it was *supposed* to cover never matched it either. The fork
#      answered our lap-4 finding by naming the split at their `89eb849`
#      (2026-07-31), from one combined line `Elapsed:  %s (%.1fx)` into
#      `Extraction speed:  %.1fx` + `Elapsed:  %.2f s`. That combined line has a
#      trailing ` (0.9x)`, which the retired pattern's `\s*$` anchor refuses.
#      Measured: `Elapsed:     00:03:34.240 (0.9x)` matched **none** of the three
#      patterns here.
#
# So this was never "a spelling the producer renamed" — the archival-compatibility
# argument that keeps the two `Sample peak` spellings above alive does not apply,
# because no build ever emitted a line the retired rule read. The only things
# producing that shape were two hand-written test fixtures, which is `CLAUDE.md`'s
# *"what does my stand-in do that the real thing does not?"* keeping a dead rule
# alive with a green test.
#
# If a clock form ever does appear, `tests/test_parsers_cyanrip_log.py`
# ::test_every_committed_elapsed_line_is_actually_read fails on it — the retirement
# comes with a hard gate rather than with a hope, because the indented-residue
# sweep is informational and would have skimmed it in silence.
#
# NOT routed through `rip_timing.parse_hms_to_seconds` for the same reason as
# before: that helper requires a clock, and this is a scalar with a unit.
_TRACK_ELAPSED_SECONDS = re.compile(
    r"^\s+(?:Elapsed(?: time)?|Rip time|Extraction time|Time taken):\s+"
    r"(?P<s>\d{1,7}(?:\.\d{1,6})?)\s*(?:s|sec|secs|seconds)\b"
)
# `    Kept read began:    2026-10-21T09:23:27Z` — the fork's `.27`, directly below
# `Elapsed:` in an audio track's block: WHEN the read the track's files carry
# began, in UTC (`cyanrip@709337a:src/cyanrip_log.c:670-679`, their P2 at
# `cyanrip@302dba8:PROVIDER-CONTRACT.md:331`). A data track prints none, and so
# does a track whose time could not be converted. The value is captured whole
# and judged by `kept_read.instant_state`, the one reader the `-j` record's
# reader shares, so a value in any other form is `unrecognised` rather than a
# line that silently falls into the skimmed residue. Unbounded on purpose, and
# still linear (nothing before `.*` can match what it does): a line of any
# length is claimed, and `kept_read` refuses a value over 40 characters.
_KEPT_READ_BEGAN = re.compile(r"^\s{1,8}Kept read began:\s{1,8}(?P<value>\S.*)$")

# --- 3. the -Z convergence verdict as a LABELLED per-track row (§2.4) --------
#
# FORK-ONLY. A purpose-written row inside the track block, which is unambiguous
# about which track it describes and can state all three outcomes by name.
#
# **POSITION is the discriminator, never indentation.** This was got wrong once
# and it cost a whole class of bug, so the reasoning is recorded here rather than
# in a commit message nobody will read again:
#
#   * §2.4 assumed the `Done; (…)` verdict was stdout-only and absent from
#     cyanrip's log file. **That was false at 0.9.3 and at master** —
#     `cyanrip_log()` writes the logfile before stdout, so the line was always in
#     the log; it was merely un-indented. The fork answered the question by
#     reading the source (their §4).
#   * On that false premise we asked for indentation as the signal, and defined
#     "indented ⇒ belongs to the open track". The fork duly indented the string
#     *in place* — still inside the pre-opener repeat loop. Indentation and
#     position now disagreed, and every verdict shifted one track: a converged
#     track inherited the next track's failure and vice versa, producing a false
#     "not confirmed reproducible" AND a false "verified" in the same log.
#
# So `_SECURE_DONE_*` above match at any indentation and always buffer for the
# NEXT track, because that is where cyanrip emits them from. This labelled row is
# the only in-block source, and it wins over a buffered value for the same track
# (it is applied after the block opens) because a row inside the block is the one
# form whose ownership is not in question.
_TRACK_SECURE_VERDICT = re.compile(
    r"^\s+Secure re-?read(?:s)?:\s+(?P<text>\S(?:.*\S)?)\s*$"
)

# --- The ECHO: where a track block starts repeating values it was given ---------
#
# cyanrip prints each track's tags in a `  Metadata:` block and the disc's own
# words for the track in a `  CD-TEXT:` block, both with a bare "%s\n"
# (`cyanrip@eca33dc:src/cyanrip_log.c:58-62`, `:770-776`, `:785-788`). So a value
# holding a line break puts the rest of it on a line of its own, shaped like any
# row cyanrip prints. Our own values cannot carry one (the argv chokepoint refuses
# or replaces it, decision D14), but the disc's CD-TEXT is echoed whatever we send.
#
# **Why the header is a reliable boundary.** Every per-track verdict row (`EAC
# CRC32`, `Secure re-read`, `Accurip:` and its `v1`/`v2`/`450` rows) is printed
# BEFORE the `Metadata:` header in every cyanrip build (`cyanrip@eca33dc:
# src/cyanrip_log.c:648-744` against `:755`; every committed log agrees,
# `tests/test_echoed_field_forgery.py`). One that appears after it in the same
# block can only have come out of an echoed value, so it is not read. Scoped to
# the block, not to the echo's first blank line: a value can carry a blank line
# too. (Peer review 2.4, 2026-10-26; what this cannot close is TASKS R86.)
_TRACK_ECHO_HEADER = re.compile(r"^\s{1,8}(?:Metadata|CD-TEXT):\s*$")

# --- 4. "Appended: N frames of silence" — ALREADY PRINTED by cyanrip 0.9.3 ---
#
# Not fork-only: this is in both committed reference logs (track 14 of each), and
# the parser's own enumerable check flagged it as the best line we still discarded.
# It names the track whose FINAL FRAMES ARE FABRICATED SILENCE rather than disc
# audio — a direct archival-fidelity statement, and the per-track consequence of
# overread being off (the disc's outermost samples were padded, not read).
#
# **What the count means (the fork's round 43 lap 1 S60).** Today's number is
# the FRAMES THE READ OFFSET REACHED past the last audio sector, not the silence
# written: at +667 the silence is 667 samples and the line says `2 frames`, the
# earlier of which still holds 509 samples of disc audio
# (`cyanrip@1280aa4:src/cyanrip_main.c:2744-2765`). So a frames-only line gives
# frames reached and leaves the samples undetermined. `.36` prints the silence
# in samples with the frames in a parenthetical:
# `    Appended:    667 samples of silence (2 frames past the last audio sector, not read)`.
# `Prepended:` is the same before LSN 0, for a negative offset; `.35` already
# prints it (`cyanrip@52bde2d:src/cyanrip_log.c:586`), and it was not read until
# 2026-11-26 (indented, so the completeness sweep never flagged it).
_APPENDED_SILENCE = re.compile(
    r"^\s+Appended:\s+(?P<count>\d{1,9})\s+(?P<unit>frames?|samples?) of silence"
    r"(?:\s+\((?P<reached>\d{1,9}) frames? past[^()\n]{0,120}\))?"
)
_PREPENDED_SILENCE = re.compile(
    r"^\s+Prepended:\s+(?P<count>\d{1,9})\s+(?P<unit>frames?|samples?) of silence"
    r"(?:\s+\((?P<reached>\d{1,9}) frames? before[^()\n]{0,120}\))?"
)


def _edge_silence(match: re.Match[str]) -> tuple[int | None, int | None]:
    """``(frames reached, samples of silence)`` from an `Appended:`/`Prepended:`
    match, each None when the line does not say it. Never raises."""
    count = int_or_none(match.group("count"), field="cyanrip edge silence")
    if match.group("unit").startswith("frame"):
        return count, None
    reached = match.group("reached")
    return (
        int_or_none(reached, field="cyanrip edge frames") if reached else None,
        count,
    )


# --- 5. "Beyond disc: N of M frames refused (written as silence)" — `.24`+ ----
#
# FORK-ONLY, and printed only under `-O` (overread). `.24` (`cyanrip@93afa15`)
# reads a frame that lies outside the disc ONCE, instead of retrying it with no
# limit, and writes a frame the drive refuses as silence rather than failing the
# rip. Each track that read any frame outside the disc then says so in its
# Properties block, after `Appended:` (`cyanrip@93afa15:src/cyanrip_log.c:481`,
# the P2 row `Beyond disc: %i of %i frames refused (written as silence)`, round
# 35 lap 1 S11): N of the M frames it tried were refused.
#
# Why it matters to an archive: those N frames are SILENCE WE DID NOT READ, at the
# very edge of the track, in a rip the user asked to overread. It is the same kind
# of statement as `Appended:` (fabricated, not disc audio), from the other path.
#
# One shape: the format string has no singular form, but `frames?` costs nothing
# and keeps a one-frame wording from going unread. The tail is not anchored, as
# `Appended:` is not, so a reworded parenthetical still yields the two counts —
# the parenthetical restates what the counts already mean. Bounded digits, as
# everywhere here. A count pair that cannot be true (N above M) is refused in the
# handler, never recorded.
_BEYOND_DISC = re.compile(
    r"^\s+Beyond disc:\s+(?P<refused>\d{1,9})\s+of\s+(?P<frames>\d{1,9})"
    r"\s+frames?\s+refused\b"
)


def _parse_overread_mode(mode: str) -> bool | None:
    """Map cyanrip's "Overread mode:" text to EAC's Yes/No, or None if unrecognised.

    EAC's archival field is *"Overread into Lead-In and Lead-Out"* — i.e. did the
    drive actually read the disc's outermost samples? cyanrip states this directly:

      * ``read in lead-in/lead-out``              → it read them        → **True**
      * ``fill with silence in lead-in/lead-out`` → padded, didn't read → **False**

    Both phrasings are confirmed against real logs (see ``_OVERREAD_MODE``). Anything
    else returns ``None`` so the field renders "(unknown)" rather than a guess — a
    wrong "No" would misreport an archival fact just as badly as a wrong "Yes".
    """
    text = mode.strip().casefold()
    if "silence" in text:
        # Padded rather than read: cyanrip's conservative default (no `-O`).
        return False
    if "read in" in text:
        return True
    return None


def _float_or_none(raw: str) -> float | None:
    """``float(raw)`` or None — never raises.

    The float sibling of :func:`platterpus.safe_int.int_or_none`, kept local
    because it has exactly one caller family (the peak / speed / elapsed values
    below) and `safe_int` is the *integer* guard the whole codebase routes
    through. Same contract: unusable text becomes "unknown" and says so in the
    log, rather than raising out of a parser that promises it never will. Only
    ``ValueError`` is possible from the bounded regexes that feed it, but
    ``TypeError`` is caught too so the function is total for any caller.
    """
    try:
        return float(raw)
    except (TypeError, ValueError):
        log.warning(
            "cyanrip log: unusable number %r; recording as unknown",
            diagnostics.bounded_chars(raw, head=16, tail=16),
        )
        return None


def _sample_peak_fraction(value: str, unit: str) -> float | None:
    """A reported sample peak as a linear fraction of full scale, or None.

    ``TrackResult.peak_level`` is a linear fraction (0.0–1.0) because that is what
    ``eac_log_export._track_block`` renders as ``peak_level * 100:.1f %`` — EAC's
    own unit for the row.

    **The refusal is the point.** EAC's ``Peak level`` is a percentage of full
    scale, so it cannot exceed 100 %. A value above full scale therefore is not a
    sample peak — overwhelmingly likely cyanrip's *true* peak, which exceeds it on
    every track of the reference disc — and putting it in EAC's row would print a
    wrong number where today we print an honest "(not reported by the ripper)".
    So an over-scale value is dropped to None *and logged*, which keeps the
    labelled cell rather than inventing a plausible-looking one.

    A note for whoever lands the upstream patch: 0 dBFS is exactly 100 %, and
    docs/cyanrip-fork.md Part C §2.1 warns that cyanrip's currently-dead
    ``ebu_sample_peak`` field probably reads a zero-initialised ``0.0`` — which
    would render as a *plausible* 100.0 %. This function cannot tell that apart
    from a genuinely clipped track, so the filter edit and the print MUST land
    together upstream. Parsing cannot save us from a ripper that prints a zero.
    """
    number = _float_or_none(value)
    if number is None:
        return None
    if unit == "%":
        fraction = number / 100.0
    else:
        # dBFS. Checked BEFORE the exponentiation, which both keeps the refusal
        # exact (> 0 dBFS is > full scale) and avoids an OverflowError on an
        # absurd positive exponent.
        if number > 0.0:
            log.warning(
                "cyanrip log: sample peak %s dBFS is above full scale, so it is "
                "not a sample peak (EAC's Peak level cannot exceed 100%%); "
                "recording as unreported",
                value,
            )
            return None
        fraction = 10.0 ** (number / 20.0)
    if not 0.0 <= fraction <= 1.0:
        log.warning(
            "cyanrip log: sample peak %s %s is outside 0–100%% of full scale; "
            "recording as unreported",
            value,
            unit,
        )
        return None
    return fraction


# Phrases that decide a secure-re-read verdict, in the order they MUST be tested.
# Order is load-bearing: every negative phrasing contains a positive substring
# ("did NOT converge" contains "converge"; "no matches found" contains "matches";
# the fork's proposed "repeat limit … at most 2 reads agreed" contains "agreed"),
# so a positive-first check would read every failure as a success — the one
# direction this project must never get wrong (it would render an EAC-style
# Test/Copy CRC pair for a track whose reads disagreed).
_SECURE_NOT_ATTEMPTED: tuple[str, ...] = (
    "not attempted",
    "not requested",
    "not enabled",
    "not run",
    "disabled",
    "n/a",
)
_SECURE_DID_NOT_CONVERGE: tuple[str, ...] = (
    "no match",
    "not converge",
    "did not",
    "never agreed",
    "repeat limit",
    # The fork's proposed time limit (round 36 lap 10 S11): the track block says
    # `did NOT converge after 4 reads (time limit of 600 s reached)`, which the
    # phrase above already reads; this keeps a reword without it negative.
    "time limit",
    # `.39`'s `did NOT converge after 3 reads (stopped on request)`
    # (`cyanrip@b01dfff0:src/cyanrip_log.c:1107`): the phrase above reads it; this
    # keeps a reword without it negative. The person's choice ended the reads.
    "stopped on request",
    # `.31`'s `matched AccurateRip after 4 reads (agreement on X overruled)`
    # (`cyanrip@e531a33:src/cyanrip_log.c:852`): the reads did not converge, as
    # the fork says (round 39 lap 1 S6); AccurateRip ended them.
    "overruled",
    "gave up",
    "failed",
)
_SECURE_CONVERGED: tuple[str, ...] = (
    "converged",
    "out of",
    "matches",
    "agreed",
    "identical",
)


def _parse_secure_verdict(text: str) -> bool | None:
    """Map a secure-re-read verdict line to True / False / None.

    THREE states, not two, and the middle one is why this exists:

    * **converged** → ``True``. Two or more reads produced the same checksum, which
      is EAC's "Test CRC == Copy CRC" guarantee by a cheaper mechanism.
    * **did NOT converge** → ``False``. The re-read limit was reached before
      enough reads agreed (two may have; see ``secure_rerip_limit_agreement``).
      cyanrip's own health line still says "No errors occurred"
      here, so without this the log cannot tell a non-converging track from a clean
      one (real-hardware finding, 2026-07-01).
    * **not attempted / unrecognised** → ``None``, i.e. no verdict. The caller
      leaves the field alone, so an unfamiliar future wording can never *erase* a
      verdict we already measured, and never invents one.

    Free text on purpose: the upstream wording is unread (§2.4), so the sense is
    matched rather than an exact string — the same approach ``_parse_overread_mode``
    takes for a line whose phrasing has already changed once.
    """
    lowered = text.strip().casefold()
    if not lowered:
        return None
    if any(phrase in lowered for phrase in _SECURE_NOT_ATTEMPTED):
        return None
    if any(phrase in lowered for phrase in _SECURE_DID_NOT_CONVERGE):
        return False
    if any(phrase in lowered for phrase in _SECURE_CONVERGED):
        return True
    log.debug(
        "cyanrip log: unrecognised secure re-read verdict %r",
        diagnostics.bounded_chars(text, head=40, tail=40),
    )
    return None


# ---------------------------------------------------------------------------
# The recognised-line table
# ---------------------------------------------------------------------------
# WHY a table at all. Every bug this file has ever shipped was the same shape:
# *cyanrip prints a line and the parser silently ignores it* — the overread mode
# (twice), the gap section, the "Accurip 450" offset variant, the per-track rip
# count. An if/elif chain hides that failure mode, because "we don't handle this
# line" and "there is no such line" look identical in the source. So the
# disc-level rows — the ones that are a plain "Label: value", one line, no
# section state — live in ORDERED TABLES of (pattern → handler) below.
#
# What that buys, concretely:
#   * a reader can list every row we understand without reading the loop;
#   * a TEST can too — `tests/test_parsers_cyanrip_log.py` walks the committed
#     real logs and fails if a top-level line matches neither the tables nor the
#     explicit `_IGNORED_DISC_LINES` allow-list, so a row a future cyanrip adds
#     cannot slip past unnoticed the way the ones above did;
#   * the parser itself logs (at debug) any top-level line it did not claim, so a
#     user's log file carries the evidence when upstream changes its output.
#
# What deliberately stays as control flow (a table would OBSCURE it): the
# section-scoped blocks — the `Gaps:` two-liner, `Paranoia status counts:`,
# `Album Loudness Summary:`, the per-track block and its "File(s):" lookahead.
# Those aren't "match a line, set a field"; they change what SUBSEQUENT lines
# mean, and the flag that carries that state is the point of them.


@dataclass
class _Disc:
    """Everything the parse learns about the disc as a whole.

    One mutable accumulator instead of ~20 loop locals, so a table handler can
    write its field without the loop having to hand every variable around. It is
    NOT the return type — `parse_cyanrip_log` copies these into the frozen
    `RipLog`/`RippingInfo` at the end, which keeps the public contract unchanged.
    Every field starts at the same empty/None value the old locals did, because
    "cyanrip didn't say" must stay distinguishable from "cyanrip said zero".
    """

    log_creator: str = ""
    ripper_build: str = ""
    # The disc header's guard against rows forged by an echoed value (R86).
    echo_guard: _echo.EchoGuard = field(default_factory=_echo.EchoGuard)
    creation_date: str = ""
    drive: str = ""
    read_offset: int | None = None
    overread_lead_out: bool | None = None
    overread_mode: str = ""
    speed_changeable: bool | None = None
    speed_line: str = ""
    drive_speed_declared: str = ""
    drive_speed_low_x: float | None = None
    drive_speed_high_x: float | None = None
    pregap_searches: list[tuple[int, str]] = field(default_factory=list)
    pregap_rereads: list[tuple[int, str]] = field(default_factory=list)
    names_shortened: list[_blocks.ShortenedName] = field(default_factory=list)
    album: str = ""
    album_artist: str = ""
    c2_pointers: bool | None = None
    # What the `C2 errors:` line says the capabilities page declares
    # (`c2_declaration.py`), as a state and the ripper's parenthetical.
    c2_declared: str = c2_declaration.C2_NOT_PRESENT
    c2_declared_reason: str = ""
    # `.26`'s two drive-header facts, as a state and the ripper's reason. See
    # `accurate_stream_state` / `recordable_state` and the constants in rip_log.
    accurate_stream: str = DRIVE_FACT_NOT_PRESENT
    accurate_stream_reason: str = ""
    # `.38`'s `Accurate stream measured:` line, under `--measure-accurate-stream`
    # only (`accurate_stream_measured.py`); `not_present` without one.
    accurate_stream_measured: accurate_stream_measured.AccurateStreamMeasured = field(
        default_factory=accurate_stream_measured.AccurateStreamMeasured
    )
    recordable: str = DRIVE_FACT_NOT_PRESENT
    recordable_reason: str = ""
    # The fork's proposed `Re-read limit:` header line (`reread_limit.py`).
    reread_time_limit_seconds: int | None = None
    reread_time_limit_state: str = reread_limit.TIME_LIMIT_NOT_PRESENT
    reread_time_limit_text: str = ""
    paranoia_level: str = ""
    gap_detection: str = ""
    output_formats: str = ""
    encoder: str = ""
    read_libraries: str = ""
    disc_id: str = ""
    cddb_id: str = ""
    # `Disc MCN:` (`disc_mcn.py`): the code, or the ripper's reason, or not printed.
    disc_mcn: disc_mcn.DiscMcn = field(default_factory=disc_mcn.DiscMcn)
    # `.37`'s three rows (`parsers/cyanrip_run_notes.py`), not printed before, and
    # `.40`'s `Lock at exit:`.
    output_folders: list[str] = field(default_factory=list)
    tray_lock: _run_notes.TrayLock = field(default_factory=_run_notes.TrayLock)
    lock_at_exit: _run_notes.LockAtExit = field(default_factory=_run_notes.LockAtExit)
    speed_at_exit: str = ""  # `.42`'s row, as printed (TASKS R475).
    final_tags: _final_tags.FinalTags | None = None  # `.42`'s (TASKS R515).
    # What the log says of a disc that left mid-rip (R439).
    media_change: media_change.MediaChange = field(
        default_factory=media_change.MediaChange
    )
    naming_scheme_warnings: list[str] = field(default_factory=list)
    # `AccurateRip ID:` verbatim (see `_ACCURATERIP_DISC_ID`). "" = not printed.
    accuraterip_disc_id: str = ""
    # `AccurateRip:` verbatim (see `_ACCURATERIP_DISC_STATUS`). "" = not printed.
    accuraterip_disc_status: str = ""
    # The MusicBrainz RELEASE id cyanrip resolved and used, from its own header
    # (see _RELEASE_ID). Not the same claim as the id we sent: this is the value
    # that survived its parse of our `-a` blob.
    release_id: str = ""
    accuraterip_summary: str = ""
    partially_accurate_summary: str = ""
    # The ripper's own fraction, VERBATIM, before we render anything from it. Kept
    # because the denominator's *meaning* changed between fork builds (see
    # `render_partially_accurate_summary`) and a rendered sentence cannot be turned
    # back into the number the binary printed. Diagnostic completeness: never
    # discard what the dependency told us.
    partially_accurate_reported: str = ""
    disc_duration: str = ""
    # The argv cyanrip received (fork-only, our A3 ask). The counterpart to the
    # argv we sent; the difference between them is where a wrapper or the
    # host-export mangles an argument, which neither half can show alone.
    invoked_as: str = ""
    # The ripper's own completion verdict + denominator. Tri-state: None means
    # the footer was absent, which is what a KILLED rip looks like and must not
    # be read as "ran to the end and failed".
    rip_completed: bool | None = None
    #: Verbatim text of cyanrip's `Interrupted at:` line, or None. Present only
    #: on a rip that did not complete.
    interrupted_at: str | None = None
    #: Verbatim value of `Tracks to rip:` ("" = the line was absent), and the
    #: track numbers in it when it is a plain list. See `_take_tracks_to_rip`.
    tracks_to_rip: str = ""
    tracks_to_rip_numbers: tuple[int, ...] | None = None
    rip_completed_tracks: int | None = None
    rip_completed_total: int | None = None
    rip_completed_reason: str = ""
    #: `.39`'s `Track N not read whole: stopped on request …` (round 46 lap 3 S7),
    #: each track named once, in log order. See `_TRACK_NOT_READ_WHOLE`.
    tracks_not_read_whole: list[int] = field(default_factory=list)
    #: The fork's disc-level stall verdict, verbatim. "" = the line was absent.
    read_stalls: str = ""
    #: The count inside it, tri-state. See :func:`read_stall_count`.
    read_stalls_count: int | None = None
    health_status: str = ""
    #: The `Encoder errors:` line verbatim, or "" if the build did not print one.
    #: Kept as text because its three arms carry a population count the verdict
    #: does not: "none; 3 tracks encoded" and "not applicable; no track was
    #: encoded" are different facts and only one of them is an absence.
    encoder_errors: str = ""
    log_checksum: str = ""
    # FORK-ONLY, and the strongest provenance line in the file: the binary's own
    # statement of which handshake round it was built from, derived at ITS build time
    # from ITS round files. A build from an open-round tree says so permanently —
    # `round 7 lap 7 OPEN, verdict HOLD -- NOT a released build`.
    #
    # Why this is worth a field rather than an ignore entry: it is a provenance claim
    # **derivable from the artifact's content**, which CLAUDE.md rule 12 asks for
    # explicitly after two golden references arrived carrying build tags for commits
    # three behind their pin. Our own `handshake_approval` check compares the banner
    # against what we believe was approved; this line is what the *other side's build
    # system* recorded. Two independent witnesses, and this one cannot be stale
    # relative to the binary because it is compiled into it.
    handshake_note: str = ""
    # FORK-ONLY: who told cyanrip it was the caller, echoed verbatim. Their log says
    # in as many words that this is "reported by the caller, not verified by cyanrip",
    # so it is recorded as provenance and never as verification. `not identified
    # (no --consumer given)` until we ship the flag — which is itself the fact worth
    # carrying, because a log with no consumer cannot be attributed to us at all.
    consumer: str = ""
    # The `Ripping errors:` line as numbers, beside the `health_status` sentence it
    # also sets. N as printed; M, paranoia's skips inside N (0 when the line has no
    # suffix, None when a suffix is there that we do not recognise); and the
    # failed-track count of `Encoder errors:`, which N also includes. None = the
    # line was absent or its number unreadable. See `RipLog.drive_read_errors`.
    ripping_errors: int | None = None
    ripping_errors_paranoia_skips: int | None = None
    # Every part of N the line names (round 41 lap 1 S16), or None with no line.
    ripping_error_parts: ripping_error_parts.RippingErrorParts | None = None
    encoder_failed_tracks: int | None = None
    # `.27`'s `not written whole:` paths, below `Encoder errors:` (bounded).
    not_written_whole: PathSample = field(default_factory=PathSample)
    # `.29`'s proposed `Secure re-reads:` footer line; None when not printed.
    secure_rereads: secure_rereads_footer.SecureRereads | None = None
    # Track number → CRC of the file that actually shipped, from Platterpus's own
    # swap addendum. Applied over the finished track list at the very end.
    shipped_crcs: dict[int, str] = field(default_factory=dict)
    # Disc-level libcdio-paranoia callback tallies, verbatim from the log's
    # column-0 `Paranoia status counts:` block.
    #
    # **CUMULATIVE ACROSS EVERY `-Z` PASS, and that is not obvious.** Round 5 of
    # the handshake told us the per-track counters "sum exactly to the disc
    # totals" and we verified it — on an artifact ripped without `-Z`, where the
    # claim is arithmetically guaranteed. Read from the fork's source
    # (`cyanrip_main.c`): the per-track baseline is snapshotted *inside* the
    # `repeat_ripping:` loop, so every re-read pass resets it and the per-track
    # figure is the LAST pass only, while this process-global tally keeps
    # counting. Their own round-6 reference shows it: 15+10+5 per track against a
    # disc total of 90, a factor of exactly the three passes `-Z 2` performed.
    #
    # So do not render a value here as a count of distinct events. A `SKIP: 300`
    # on a `-Z 2` rip is three passes' worth of skips, and calling it "300
    # unreadable frames" over-reports by the re-read factor. Pinned by
    # `tests/test_fork_golden_reference_r6b.py`.
    paranoia_counts: dict[str, int] = field(default_factory=dict)
    album_loudness: dict[str, str] = field(default_factory=dict)
    #: Which `album_loudness` keys came from a row cyanrip OWNS (their P2
    #: `Album integrated loudness (R128):` family) rather than from FFmpeg's
    #: `ebur128` summary, whose wording their P3 disclaims.
    #:
    #: Parser-internal provenance — it does NOT reach `RipLog` or the JSON report,
    #: because its only job is to make the precedence rule non-positional. Both
    #: sources produce the same string for the same key on every artifact we have
    #: (verified on the round-12 golden reference: -7.4 / 3.0 / 0.0 / 0.3 from
    #: either), so there is nothing for a consumer to disambiguate — what there IS
    #: is a rule that must not silently depend on which block the binary printed
    #: first. See `record_album_loudness`.
    album_loudness_stable: set[str] = field(default_factory=set)
    #: Why the album rows carry no value, when they say `unknown (…)` (the fork's
    #: round 42 lap 1 S23: no audio track finished); "" otherwise.
    album_loudness_unknown: str = ""
    tracks: list[TrackResult] = field(default_factory=list)

    def record_album_loudness(self, key: str, value: str, *, stable: bool) -> None:
        """Store one album loudness/peak figure, best source wins.

        `stable=True` means the value came off a row cyanrip declares stable in
        its provider contract; those always win and are remembered as such.
        `stable=False` is the FFmpeg `ebur128` scrape, which fills a key only
        while no stable row has claimed it — so the fallback can never overwrite
        the authoritative figure regardless of which block appeared first in the
        file.
        """
        if stable:
            self.album_loudness[key] = value
            self.album_loudness_stable.add(key)
        elif key not in self.album_loudness_stable:
            self.album_loudness[key] = value


#: A data track's ``TrackResult.status``. Every one contains ``"data track"``,
#: because that substring is what ``data_tracks.is_data_track`` keys on, and every
#: consumer asks it to leave a data track out of AccurateRip, the verdict, the
#: EAC-layout log, the read-speed ladder and the artifact grading; a new status
#: that lost it would put a data track into the audio tallies. Four, because from
#: ``+platterpus.23`` a data track is copied by default and the log says how that went:
#:
#: * ``skipped`` — ``Track N is data, skipping:`` (``-X``), or an older build's
#:   ``Track N is data:``, which never copied anything (``cyanrip@200530e2:
#:   src/cyanrip_main.c:886-889``). The value every earlier parse produced.
#: * ``copied`` / ``copied with errors`` — the data ripper's own outcome line.
#: * ``copy not completed`` — ``Track N is data:`` and no outcome, where the log
#:   proves a copy was attempted: a per-sector diagnostic or a ``CRC32:`` /
#:   ``Sector EDC:`` / ``File(s):`` row in the block, or ``Interrupted at: track N,
#:   mid-read`` naming it. Without such evidence the block reads as ``skipped``,
#:   which is what it means on every build before ``.23``. **The residue, stated:**
#:   a ``.23`` copy that failed before printing anything of its own (it could not
#:   open the ``.bin``, whose message is the cue writer's wording too, so it is not
#:   claimed as evidence) also reads as ``skipped``; the footer's ``Rip completed:
#:   no (aborted, …)`` is what says that rip failed.
#:
#: Built from ``data_tracks.DATA_TRACK_MARKER``, the substring
#: :func:`~platterpus.data_tracks.is_data_track` keys on, so a status written
#: here is a data track to every consumer by construction (TASKS R13).
DATA_TRACK_SKIPPED: Final[str] = f"{DATA_TRACK_MARKER} (skipped)"
DATA_TRACK_COPIED: Final[str] = f"{DATA_TRACK_MARKER} (copied)"
DATA_TRACK_COPIED_WITH_ERRORS: Final[str] = f"{DATA_TRACK_MARKER} (copied with errors)"
DATA_TRACK_COPY_NOT_COMPLETED: Final[str] = f"{DATA_TRACK_MARKER} (copy not completed)"
DATA_TRACK_STATUSES: Final[frozenset[str]] = frozenset(
    {
        DATA_TRACK_SKIPPED,
        DATA_TRACK_COPIED,
        DATA_TRACK_COPIED_WITH_ERRORS,
        DATA_TRACK_COPY_NOT_COMPLETED,
    }
)


@dataclass
class _TrackAcc:
    """The track block being read right now, before it becomes a `TrackResult`.

    A track's facts arrive across a dozen lines, so they have to be collected
    somewhere mutable and then frozen. This used to be a bare `dict`, which meant
    a typo in a key ("copy_crc2") was a silent no-op that no type check could see
    — on the very fields that carry the bit-perfection claim. A dataclass makes
    every field a checked name and lists them in one place.

    The field names match `TrackResult`'s so `flush()` is a plain copy; the two
    stay separate because `TrackResult` is frozen and shared with the legacy-format
    parser, and only completed tracks belong in it.
    """

    number: int
    status: str
    # cyanrip prints a track's secure re-read verdict on the line BEFORE the
    # track opens, so the loop buffers it and hands it in at construction.
    secure_rerip_converged: bool | None
    # How many of those reads agreed, buffered the same way (see TrackResult).
    secure_rerip_agreement: RereadAgreement | None = None
    secure_rerip_kept_read: LimitKeptRead | None = None
    # Which limit stopped them, buffered the same way (see TrackResult).
    secure_rerip_limit_stop: RereadLimitStop | None = None
    # `.31`'s overruled agreement, buffered the same way (see TrackResult).
    secure_rerip_ar_overrule: _ar_overrule.AccurateRipOverrule | None = None
    filename: str = ""
    pre_emphasis: bool | None = None
    copy_crc: str = ""
    accuraterip_v1: AccurateRipResult | None = None
    accuraterip_v2: AccurateRipResult | None = None
    accuraterip_offset: AccurateRipResult | None = None
    # The verbatim text of this track's "Accurip:" status row — the only thing in
    # the log that says whether a lookup happened. None = the ripper said nothing.
    accuraterip_lookup: str | None = None
    #: Per-track READ / VERIFY / OVERLAP / FIXUP_ATOM counts, keyed as cyanrip
    #: prints them. Empty for a log that carries no per-track block.
    paranoia_counts: dict[str, int] = field(default_factory=dict)
    #: The fork's `Scope:` note inside that block, verbatim. Present only when the
    #: track was actually re-read.
    paranoia_scope: str = ""
    rip_count: int | None = None
    start_sector: int | None = None
    read_start_sector: int | None = None
    end_sector: int | None = None
    pregap_sectors: int | None = None
    # The RAW value off cyanrip's "Pregap LSN:" row — an ABSOLUTE disc position,
    # not a length. Kept separate from `pregap_sectors` (the derived length)
    # because conflating the two is precisely the bug this field exists to end:
    # see the derivation in `flush()`.
    pregap_start_lsn: int | None = None
    # See TrackResult for what each of these means; `unknown` is not `none`.
    pregap_state: str = ""
    pregap_unknown_reason: str = ""
    pregap_length_frames: int | None = None
    pregap_source: str = ""
    # `.26`'s two disagreeing sub-channel searches, first search first. See
    # TrackResult.pregap_search_frames for why None is not "they agreed".
    pregap_search_frames: tuple[int, int] | None = None
    # `.27`'s `Pregap search:` line, read (see TrackResult.pregap_search).
    pregap_search: PregapSearch | None = None
    # `.38`'s `Pregap re-read:` line, read (see TrackResult.pregap_reread).
    pregap_reread: PregapReread | None = None
    # `.29`'s proposed lines (`ripper_track_notes`, round 38 lap 1 S7 to S9).
    pregap_undecided_frames: tuple[int, int] | None = None
    filtered: _notes.TrackFilter | None = None
    ripper_cover_art: _notes.RipperCoverArt | None = None
    replaygain: dict[str, str] = field(default_factory=dict)
    # The three new per-track facts. All default to None — "the ripper did not say"
    # — which is what the deployed cyanrip 0.9.3 leaves them at for the first two.
    peak_level: float | None = None
    extraction_speed: float | None = None
    extraction_elapsed_seconds: float | None = None
    # `.27`'s `Kept read began:` (see TrackResult): "" with state "" = no line.
    kept_read_began: str = ""
    kept_read_began_state: str = ""
    # The proposed `Pregap sample peak:` row (TASKS R227); None = no row.
    pregap_peak: _pregap_peak.PregapPeak | None = None
    # `.30`'s `Other read:` lines (`other_reads`): each `-Z` value not kept, with its count.
    other_reads: _other.OtherReadsAcc = field(default_factory=_other.OtherReadsAcc)
    appended_silence_frames: int | None = None
    appended_silence_samples: int | None = None
    prepended_silence_frames: int | None = None
    prepended_silence_samples: int | None = None
    # A data track's block. `is_data` for any data opener; `data_awaiting_outcome`
    # only for `Track N is data:`, whose meaning depends on what follows (see
    # `DATA_TRACK_STATUSES`), and it is cleared by the track's outcome line.
    is_data: bool = False
    data_awaiting_outcome: bool = False
    data_copy_evidence: bool = False
    data_crc32: str = ""
    data_sector_edc: str = ""
    # `Disc ISRC:` (`.24`+): the code, or "" with the state `none`/`unknown` and
    # the ripper's reason. All "" when the build prints no such line.
    disc_isrc: str = ""
    disc_isrc_state: str = ""
    disc_isrc_reason: str = ""
    # `Beyond disc:` (`.24`+, `-O` only): frames refused, of frames read outside
    # the disc. Both None when the line is absent: "not stated", never 0.
    beyond_disc_frames_refused: int | None = None
    beyond_disc_frames: int | None = None
    # `Session gap:` (`.35`): the CD-Extra cut made by assumption. None if absent.
    session_gap: _session_gap.SessionGap | None = None
    # `Filled in:` (`.43`+): frames read once more, alone (`filled_in.py`).
    filled_in: _filled_in.FilledIn | None = None
    # True once this block's `Metadata:` or `CD-TEXT:` header has been read: from
    # there on a verdict-shaped row is an echoed value, never cyanrip's own
    # (see `_TRACK_ECHO_HEADER`).
    echo_reached: bool = False


def _is_track_verdict_row(line: str) -> bool:
    """True for a row that, read as cyanrip's own, would set a track's verdict.

    The rows `_TRACK_ECHO_HEADER` explains: each is printed before the echo in
    every build, so after it they are refused, not read. Never raises.
    """
    return any(
        pattern.match(line)
        for pattern in (
            _EAC_CRC,
            _TRACK_SECURE_VERDICT,
            _TRACK_ACCURIP_STATUS,
            _ACCURIP_TRACK,
            _ACCURIP_OFFSET,
            # `.29`: printed after the `Accurip` rows, before `Metadata:`.
            _notes.FILTERED_LINE,
            # `.30`: after `Secure re-read:`, before `Accurip:` (`other_reads`).
            _other.OTHER_READ_LINE,
        )
    )


# A handler takes the accumulator and the successful match, records the fact, and
# returns whether it CLAIMED the line. Returning False means "this row isn't mine
# after all" and the line keeps travelling down the chain exactly as it did when
# the chain was `if match and <guard>:` — the version banner uses that (a second
# banner must not overwrite the first, and must not be swallowed either).
_LineHandler = Callable[[_Disc, re.Match[str]], bool]


@dataclass(frozen=True)
class _LineRule:
    """One recognised disc-level log line: how to spot it, what to do with it.

    `name` exists so failures and debug output can say WHICH row was involved
    ("overread_mode"), rather than printing a regex at the maintainer.
    """

    name: str
    pattern: re.Pattern[str]
    handle: _LineHandler
    # True for rows that only mean something in the disc-level report. cyanrip
    # prints "Album:" both in the start report and inside each track's Metadata
    # block, and the per-track copy must not overwrite the disc's — the old chain
    # spelled this `if match and current is None`.
    disc_level_only: bool = False
    # The disc-header echo guard holding this row (`cyanrip_echo_guard`), or "".
    echo_latch: str = ""
    # For an `ECHO_LATCH_ONCE` row: what to put back when a second copy makes it
    # not determined (the value it held before cyanrip said anything).
    clear: Callable[[_Disc], None] | None = None


def _clear_paranoia_level(disc: _Disc) -> None:
    disc.paranoia_level = ""


def _clear_encoder(disc: _Disc) -> None:
    disc.encoder = ""


def _clear_read_libraries(disc: _Disc) -> None:
    disc.read_libraries = ""


def _clear_outputs(disc: _Disc) -> None:
    disc.output_formats = ""


def _clear_tracks_to_rip(disc: _Disc) -> None:
    disc.tracks_to_rip = ""
    disc.tracks_to_rip_numbers = None


def _clear_disc_id(disc: _Disc) -> None:
    disc.disc_id = ""


def _clear_cddb_id(disc: _Disc) -> None:
    disc.cddb_id = ""


def _clear_disc_mcn(disc: _Disc) -> None:
    disc.disc_mcn = disc_mcn.DiscMcn()


def _take_version(disc: _Disc, match: re.Match[str]) -> bool:
    """First banner wins; a later one is not ours (see `_LineHandler`)."""
    if disc.log_creator:
        return False
    disc.log_creator = f"cyanrip {match.group('version')}"
    # Additive: `log_creator` is byte-identical to before, so both committed
    # reference logs and every assertion over them are untouched.
    disc.ripper_build = (match.group("build") or "").strip()
    return True


def _take_drive(disc: _Disc, match: re.Match[str]) -> bool:
    disc.drive = match.group("drive").strip()
    return True


def _take_offset(disc: _Disc, match: re.Match[str]) -> bool:
    """Signed read offset in samples — cyanrip prints the sign separately."""
    value = int_or_none(match.group("value"), field="cyanrip read offset") or 0
    disc.read_offset = -value if match.group("sign") == "-" else value
    return True


def _take_overread_mode(disc: _Disc, match: re.Match[str]) -> bool:
    """Both the EAC yes/no verdict and cyanrip's own wording (kept verbatim)."""
    disc.overread_lead_out = _parse_overread_mode(match.group("mode"))
    disc.overread_mode = match.group("mode").strip()
    return True


def _take_album(disc: _Disc, match: re.Match[str]) -> bool:
    # `.strip()`: a padded, value-less row backtracks into capturing a single
    # space, which would render the disc line as " / ".
    disc.album = match.group("value").strip()
    return True


def _take_album_artist(disc: _Disc, match: re.Match[str]) -> bool:
    disc.album_artist = match.group("value").strip()
    return True


def _take_c2(disc: _Disc, match: re.Match[str]) -> bool:
    """C2 error pointers: a DECLARATION by the drive's capabilities page, never a
    claim about the rip, and never a fact about what the drive can do.

    Two slots, two questions (`c2_declaration.py` holds every wording):
    ``c2_declared`` is what the page says, as a state with the ripper's
    parenthetical, and ``c2_pointers`` is EAC's question, whether the rip USED C2
    (``False`` = not used, ``None`` = not stated, never ``True``). The fork's
    round 39 lap 3 S14 is why the first is not "unsupported": the BDR-209D's page
    does not declare C2, and the drive returns C2 pointers anyway (their S11).
    ``tests/test_eac_layout_parity.py`` and ``tests/test_c2_declaration.py`` pin
    both.
    """
    text = match.group("text")
    disc.c2_declared, disc.c2_declared_reason = c2_declaration.c2_declaration_state(
        text
    )
    disc.c2_pointers = c2_declaration.c2_used(text)
    return True


#: How much of an unrecognised drive-fact value is kept as its reason: the head
#: and the tail, with the gap counted. A wording we do not know is exactly the
#: case where the ripper's own words are the evidence, so they are kept, bounded.
_UNRECOGNISED_VALUE_HEAD: Final[int] = 100
_UNRECOGNISED_VALUE_TAIL: Final[int] = 60


def _unrecognised_drive_fact(label: str, value: str) -> tuple[str, str]:
    """``(unrecognised, the value bounded)``, and a warning naming the line.

    Shared by the two `.26` header lines so a reword of either is reported the
    same way: to the log file (Code conventions: an unexpected dependency output
    is logged) and into the report, where the state says we could not read it.
    """
    bounded = diagnostics.bounded_chars(
        value, head=_UNRECOGNISED_VALUE_HEAD, tail=_UNRECOGNISED_VALUE_TAIL
    )
    log.warning(
        "cyanrip's %s line reads %r, a wording this build does not recognise; "
        "recorded as unrecognised with the value kept",
        label,
        bounded,
    )
    return DRIVE_FACT_UNRECOGNISED, bounded


def accurate_stream_state(value: str) -> tuple[str, str]:
    """Read the value of `.26`'s `Accurate stream:` line as ``(state, reason)``.

    ``state`` is one of ``rip_log.ACCURATE_STREAM_STATES`` except
    ``not_present`` (that is the absence of the line, decided by the caller), and
    ``reason`` is the ripper's parenthetical verbatim, "" when there is none:

    * ``declared supported by drive (capabilities page, not measured)`` →
      ``declared_supported``, reason ``capabilities page, not measured``. The
      reason is kept because it is the ripper saying this is a declaration and
      not a measurement, which is the honest reading of the state.
    * ``declared unsupported by drive`` → ``declared_unsupported``.
    * ``unknown (capabilities page not readable)`` / ``unknown (image)`` →
      ``unknown`` with that reason. The drive was not asked, or could not answer:
      not a "no".
    * anything else → ``unrecognised``, the value kept (bounded) as the reason.

    Pure and never raises (a parser of external output; the hypothesis test in
    `tests/test_drive_header_and_pregap_searches.py` holds it).
    """
    text = value.strip()
    match = _ACCURATE_STREAM_VALUE.match(text)
    if match is None:
        return _unrecognised_drive_fact("Accurate stream:", text)
    reason = match.group("reason") or ""
    claim = match.group("claim")
    if claim == "declared supported by drive":
        return ACCURATE_STREAM_DECLARED_SUPPORTED, reason
    if claim == "declared unsupported by drive":
        return ACCURATE_STREAM_DECLARED_UNSUPPORTED, reason
    return ACCURATE_STREAM_UNKNOWN, reason


#: `Recordable:`'s profile names → our states, each with the ONLY answer word
#: the fork pairs it with (`cyanrip@cef0f629:src/drive_caps.c:68-76`).
_RECORDABLE_PROFILES: Final[dict[str, tuple[str, str]]] = {
    "CD-ROM": (RECORDABLE_CDROM, "no"),
    "CD-R": (RECORDABLE_CDR, "yes"),
    "CD-RW": (RECORDABLE_CDRW, "yes"),
}


def recordable_state(value: str) -> tuple[str, str]:
    """Read the value of `.26`'s `Recordable:` line as ``(state, reason)``.

    * ``no, CD-ROM (drive's current profile)`` → ``cdrom``;
      ``yes, CD-R (…)`` → ``cdr``; ``yes, CD-RW (…)`` → ``cdrw``; the reason is
      the parenthetical, which says WHERE the answer came from.
    * ``unknown (image)`` / ``unknown (profile not readable)`` / ``unknown
      (profile 0x0010 is not a CD profile)`` → ``unknown`` with that reason.
    * a ``yes``/``no`` that contradicts its profile (``yes, CD-ROM``), or any
      other wording → ``unrecognised``, the value kept. A contradiction is not
      resolved in either direction: picking the answer word or the profile would
      be us deciding what the ripper meant.

    Pure and never raises.
    """
    text = value.strip()
    match = _RECORDABLE_VALUE.match(text)
    if match is None:
        return _unrecognised_drive_fact("Recordable:", text)
    reason = match.group("reason") or ""
    if match.group("unknown"):
        return RECORDABLE_UNKNOWN, reason
    state, answer = _RECORDABLE_PROFILES[match.group("profile")]
    if match.group("answer") != answer:
        return _unrecognised_drive_fact("Recordable:", text)
    return state, reason


def _take_reread_time_limit(disc: _Disc, match: re.Match[str]) -> bool:
    (
        disc.reread_time_limit_state,
        disc.reread_time_limit_seconds,
        disc.reread_time_limit_text,
    ) = reread_limit.time_limit_state(match.group("value"))
    return True


def _take_accurate_stream(disc: _Disc, match: re.Match[str]) -> bool:
    disc.accurate_stream, disc.accurate_stream_reason = accurate_stream_state(
        match.group("value")
    )
    return True


def _take_recordable(disc: _Disc, match: re.Match[str]) -> bool:
    disc.recordable, disc.recordable_reason = recordable_state(match.group("value"))
    return True


def _pregap_search_pair(match: re.Match[str]) -> tuple[int, int] | None:
    """The two counts of `.26`'s two-search `Pregap source:` line, first first.

    None when either count does not convert (`int_or_none` refuses, and says
    so in the log): a pair with one side missing is not a pair, and a half-read
    measurement must not be reported as a disagreement it may not be. Never
    raises.
    """
    first = int_or_none(match.group("first"), field="cyanrip first pregap search")
    second = int_or_none(match.group("second"), field="cyanrip second pregap search")
    if first is None or second is None:
        return None
    return (first, second)


def _take_paranoia_level(disc: _Disc, match: re.Match[str]) -> bool:
    disc.paranoia_level = match.group("text").strip()
    return True


def _take_addendum_crc(disc: _Disc, match: re.Match[str]) -> bool:
    """A shipped-file CRC from Platterpus's swap addendum (supersedes the block)."""
    number = int_or_none(
        match.group("number"), field="cyanrip swap-addendum track number"
    )
    if number is not None:
        disc.shipped_crcs[number] = match.group("crc").upper()
    return True


def _take_read_libraries(disc: _Disc, match: re.Match[str]) -> bool:
    disc.read_libraries = match.group("value").strip()
    return True


def _take_encoder(disc: _Disc, match: re.Match[str]) -> bool:
    disc.encoder = match.group("value").strip()
    return True


def _take_outputs(disc: _Disc, match: re.Match[str]) -> bool:
    disc.output_formats = match.group("value").strip()
    return True


def _take_disc_id(disc: _Disc, match: re.Match[str]) -> bool:
    disc.disc_id = match.group("value")
    return True


def _take_release_id(disc: _Disc, match: re.Match[str]) -> bool:
    disc.release_id = match.group("value")
    return True


def _take_cddb_id(disc: _Disc, match: re.Match[str]) -> bool:
    disc.cddb_id = match.group("value")
    return True


def _take_disc_mcn(disc: _Disc, match: re.Match[str]) -> bool:
    """`Disc MCN:`, read in its own module (`disc_mcn.py`): a 13-digit code, the
    ripper's `none`/`unknown` with its reason (the fork's round 38 lap 3 S17), or
    anything else kept as `unrecognised`. The `-I` parser reads it the same way."""
    disc.disc_mcn = disc_mcn.read_value(match.group("value"))
    return True


def _take_accurate_stream_measured(disc: _Disc, match: re.Match[str]) -> bool:
    """`.38`'s `Accurate stream measured:` header row (`accurate_stream_measured`)."""
    disc.accurate_stream_measured = accurate_stream_measured.read_measured(
        match.group("value")
    )
    return True


def _take_tray_lock(disc: _Disc, match: re.Match[str]) -> bool:
    """`.37`'s `Tray lock:` header row, read in `cyanrip_run_notes`."""
    disc.tray_lock = _run_notes.read_tray_lock(match.group("value"))
    return True


def _take_speed_at_exit(disc: _Disc, match: re.Match[str]) -> bool:
    """`.42`'s `Speed at exit:` closing row, read in `cyanrip_run_notes`."""
    disc.speed_at_exit = _run_notes.read_speed_at_exit(match.group("value"))
    return True


def _take_final_tags(disc: _Disc, match: re.Match[str]) -> bool:
    """`.42`'s `Final tags:` closing row, read in `cyanrip_final_tags`."""
    disc.final_tags = _final_tags.read_final_tags(match.group("value"), disc.final_tags)
    return True


def _take_final_tags_left(disc: _Disc, match: re.Match[str]) -> bool:
    """A file `.42` left as it was, since its owner moved or changed it."""
    disc.final_tags = _final_tags.read_final_tags_left(match.string, disc.final_tags)
    return True


def _take_final_tags_failure(disc: _Disc, match: re.Match[str]) -> bool:
    """A file `.42` could not write again with its final tags, by name."""
    disc.final_tags = _final_tags.read_final_tags_failure(match.string, disc.final_tags)
    return True


def _take_lock_at_exit(disc: _Disc, match: re.Match[str]) -> bool:
    """`.40`'s `Lock at exit:` closing row, read in `cyanrip_run_notes`."""
    disc.lock_at_exit = _run_notes.read_lock_at_exit(match.group("value"))
    return True


def _take_media_line(disc: _Disc, match: re.Match[str]) -> bool:
    """One line of a disc that left mid-rip, added to what the others said (R439)."""
    disc.media_change = media_change.with_line(disc.media_change, match)
    return True


def _take_output_folder(disc: _Disc, match: re.Match[str]) -> bool:
    """`.37`'s `Output folder:` rows after `Rip completed:`, each kept in order."""
    disc.output_folders.append(inbound_text.ripper_name(match.group("path").rstrip()))
    return True


def _take_naming_warning(disc: _Disc, match: re.Match[str]) -> bool:
    """`.37`'s naming-scheme warning; a line that only opens like one is not ours."""
    tag = _run_notes.read_naming_warning(match.string)
    if tag is None:
        return False
    disc.naming_scheme_warnings.append(tag)
    return True


def _take_accuraterip_disc_id(disc: _Disc, match: re.Match[str]) -> bool:
    """The disc's AccurateRip ID, verbatim and lower-cased (cyanrip prints `%08x`)."""
    disc.accuraterip_disc_id = match.group("value").lower()
    return True


def _take_accuraterip_disc_status(disc: _Disc, match: re.Match[str]) -> bool:
    """The disc-level AccurateRip lookup answer, verbatim (``found``, ``error``...)."""
    disc.accuraterip_disc_status = match.group("value")
    return True


def _take_speed_cap(disc: _Disc, match: re.Match[str]) -> bool:
    """The `Speed:` line as printed, and whether the drive can change its speed.

    `8x` alone is a request that no error came back from, so it answers neither
    way (TASKS R456; the fork's round 48 lap 3 S17): it was read as a yes until
    0.7.144, on a drive that takes every speed and changes nothing.
    """
    disc.speed_line = inbound_text.screen_line(match.group("text")).text.strip()
    text = match.group("text").lower()
    # "unchangeable" contains "changeable", so test the negative first.
    if "unchangeable" in text:
        disc.speed_changeable = False
    # `.28`: `default (setting 8x failed)`, -S asked and refused (round 37 lap 1
    # S8); `default (disc image, 8x not applied)` names no drive, so stays None.
    elif "failed" in text:
        disc.speed_changeable = False
    elif "changeable" in text:
        disc.speed_changeable = True
    return True


def _take_drive_speed(disc: _Disc, match: re.Match[str]) -> bool:
    """The speed the drive declares (`.36`, S29): verbatim, and its range in x."""
    text = inbound_text.screen_line(match.group("text")).text
    disc.drive_speed_declared = text
    found = _DRIVE_SPEED_RANGE.match(text)
    if found is None:
        # `not declared (…)`, or a wording we do not know: no numbers, never 0.
        return True
    low = float(found.group("lo"))
    high = float(found.group("hi")) if found.group("hi") else low
    if 0 < low <= high <= 100:
        disc.drive_speed_low_x, disc.drive_speed_high_x = low, high
    return True


def _take_total_time(disc: _Disc, match: re.Match[str]) -> bool:
    disc.disc_duration = match.group("time")
    return True


def _take_invoked_as(disc: _Disc, match: re.Match[str]) -> bool:
    """The argv cyanrip received, verbatim. Compared against what we sent."""
    disc.invoked_as = match.group("argv")
    return True


def _take_rip_completed(disc: _Disc, match: re.Match[str]) -> bool:
    """The ripper's own "did I finish" verdict and its own track denominator.

    Tri-state on purpose. ``None`` means the footer was absent — which is what
    a killed rip looks like — and must never be read as ``False`` ("the ripper
    ran to the end and reported failure"). Those need different messages: one
    says the log stops early, the other says the rip did.
    """
    disc.rip_completed = match.group("verdict") == "yes"
    # `(N of M tracks)` is optional, so both are None on a line without it:
    # absent, not unusable, and silent (TASKS R128 (c), as R116).
    disc.rip_completed_tracks = present_int_or_none(
        match.group("done"), field="rip_completed"
    )
    disc.rip_completed_total = present_int_or_none(
        match.group("total"), field="rip_completed"
    )
    # "interrupted by user" and the like. Kept verbatim rather than inferred
    # from the verdict: the ripper may grow other reasons, and reconstructing
    # its sentence from a boolean would be us inventing wording it never used.
    disc.rip_completed_reason = (match.group("reason") or "").strip()
    return True


def read_stall_count(value: str) -> int | None:
    """The stall count inside a ``Read stalls:`` value. **Tri-state.**

    ``0`` for the ripper's ``none (…)``, ``N`` for a populated line, and ``None`` for
    anything else — an empty value, its ``unknown (stall reporting disabled…)``, or a
    shape we do not recognise. That last case is the one worth being careful about:
    degrading an unrecognised shape to ``0`` would report *"no stalls measured"* about
    a rip whose log might be saying the opposite, which is the tri-state rule broken in
    the direction that loses a real warning.

    Pure and never raises — it reads a dependency's prose. Public because
    ``tests/test_read_stalls.py`` asserts it against the fork's four published shapes,
    and a helper only reachable through a full parse cannot be pinned that way.
    """
    text = (value or "").strip()
    if not text:
        return None
    if _READ_STALLS_NONE.match(text):
        return 0
    hit = _READ_STALLS_COUNT.match(text)
    if hit is None:
        return None
    return int_or_none(hit.group("count"), field="cyanrip read-stall count")


def _take_read_stalls(disc: _Disc, match: re.Match[str]) -> bool:
    """The stall watchdog's disc-level verdict, verbatim.

    ``""`` means the line was absent — stock cyanrip never prints it — which is a
    third state distinct from ``none (no read exceeded 10s)``. *No stalls measured*
    and *stalls not measured* are different claims about different evidence, and
    collapsing them would be the tri-state rule broken in the usual direction.
    """
    disc.read_stalls = match.group("value").strip()
    disc.read_stalls_count = read_stall_count(disc.read_stalls)
    return True


def _take_log_checksum(disc: _Disc, match: re.Match[str]) -> bool:
    disc.log_checksum = match.group("sig")
    return True


def _take_handshake_note(disc: _Disc, match: re.Match[str]) -> bool:
    """The fork's compiled-in handshake state. Kept VERBATIM.

    Deliberately not parsed into round/lap/verdict fields. The sentence is theirs,
    its shape is theirs to change, and a structured parse would either drop the part
    we did not anticipate or raise on it. What a reader needs is exactly what the
    binary said — and the phrase that matters most (`NOT a released build`) is a
    whole clause, not a field.
    """
    disc.handshake_note = (match.group("note") or "").strip()
    return True


def _take_consumer(disc: _Disc, match: re.Match[str]) -> bool:
    """Who the ripper was told its caller was. Provenance, never verification."""
    disc.consumer = (match.group("consumer") or "").strip()
    return True


def _take_accurate_total(disc: _Disc, match: re.Match[str]) -> bool:
    disc.accuraterip_summary = (
        f"{match.group('hit')}/{match.group('total')} tracks "
        "ripped accurately (AccurateRip)"
    )
    return True


def _take_partial_total(disc: _Disc, match: re.Match[str]) -> bool:
    """cyanrip's ``Tracks ripped partially accurately: 1/1``.

    **Records the fraction and renders nothing.** The rendering moved to
    :func:`render_partially_accurate_summary`, called at assembly time where the
    track list is available — because the only build-independent way to describe this
    quantity is to count it ourselves.
    """
    disc.partially_accurate_reported = f"{match.group('hit')}/{match.group('total')}"
    return True


def finished_track(line: str) -> tuple[int, bool] | None:
    """``(track number, read cleanly)`` when ``line`` says a track's read finished.

    **The live reader's view of `_TRACK_START`, so there is one pattern.** The rip
    worker kept its own copy of this line's pattern, matching only the ``<= .13``
    wording, so on every ``.14``+ build the row never turned "Done" and the
    per-track partial report — the one record that survives a SIGKILL — was never
    written (the 2026-09-24 real test: every row still read "Ripping" under "Done —
    all 14 tracks ripped cleanly"). This module had been taught the new wording in
    the change that introduced it; the copy had not. ``is data:`` (and from
    ``+platterpus.23`` ``is data, skipping:``) opens a block but finishes no read,
    so it answers ``None``.

    **A data track's copy finishing is a read finishing** (``+platterpus.23``,
    ``Track N ripped successfully!`` / ``ripped with errors.``,
    ``cyanrip@aa45b975:src/cyanrip_main.c:1265-1267``). Without it the live row of
    a data track stayed "Ripping" after its sectors were all copied, and its slice
    of the progress bar never closed. Never raises.
    """
    match = _TRACK_START.match(line)
    if match is not None:
        if match.group("what").startswith("is data"):
            return None
        number = int_or_none(match.group("number"), field="finished track number")
        if number is None:
            return None
        return number, read_reported_no_error(match.group("what"))
    data = _DATA_TRACK_OUTCOME.match(line)
    if data is None:
        return None
    number = int_or_none(data.group("number"), field="finished data track number")
    if number is None:
        return None
    return number, read_reported_no_error(data.group("what"))


def partial_summary_denominator(
    rip_completed_total: int | None, parsed_tracks: int
) -> int:
    """The disc's track count for the offset-variant sentence. ONE rule, two callers.

    ``len(tracks)`` is the log's list, which a cancel shrinks; the footer's
    ``Rip completed: … N of M tracks`` states the disc total, so it wins when the
    ripper printed one. This was written inline here and restated in the report
    as ``len(tracks)`` alone — so the report said *"0 of 0 tracks"* over a
    cancelled rip of a 14-track disc (the fork read it in round 26 lap 4, on the
    2026-09-24 bundle), while this module said "0 of 14". The correction had been
    made to one copy of the rule.
    """
    return rip_completed_total or parsed_tracks


def render_partially_accurate_summary(
    reported: str,
    offset_variant_tracks: int,
    disc_tracks: int,
    *,
    logged: int | None = None,
) -> str:
    """Describe the offset-variant tally in words, independent of which build ran.

    **THE DENOMINATOR'S MEANING CHANGED UNDER US, AND OUR SENTENCE ASSERTED THE OLD
    ONE.** Up to fork build ``e61e75a`` the line's denominator was
    ``nb_tracks - accurip_verified`` — the tracks *not fully verified* — so a 14-track
    disc with one offset-variant match printed ``1/1``. From ``f5e11ba`` (round 7 lap
    25 §A2) both tallies divide by ``nb_tracks``, so the same disc prints ``1/14``.
    Same numerator, same track in the same bucket, different denominator.

    Our previous rendering hard-coded the old meaning in prose — *"1 of 1 track(s) not
    fully verified matched…"* — so on a ``beta.4`` log it would have read *"1 of 14
    track(s) not fully verified"*, which is false: 14 is the disc, not the unverified
    set. A true sentence about a number whose definition moved is not something a
    string template can carry, and this is the second time a fork-side quantity has
    silently changed what our own prose claims about it (the pre-gap LSN was the
    first).

    So we do not paraphrase their fraction at all. **We count the offset-variant
    tracks ourselves** from the per-track ``Accurip 450:`` results and state the
    disc's own track count as the denominator — both facts we hold directly, neither
    of which depends on which binary wrote the log. Their fraction is preserved
    verbatim in ``partially_accurate_reported`` so the report still carries exactly
    what the ripper said.

    When our count and their numerator disagree, **say so in the sentence**. That
    disagreement means one of the two statements in the same artifact is wrong, which
    is a finding for whoever reads the report — not something to smooth over by
    trusting whichever number we happened to render.

    **But first establish which two statements disagree** (2026-09-26). By default
    ``offset_variant_tracks`` IS the log's own per-track count, which is how the
    parser calls this. The report calls it with the FINAL count, after our re-read
    has replaced tracks, and passes the log's count as ``logged``: a difference
    between those two is our re-read, not the ripper miscounting. The first bundle
    to show it read *"the ripper's own tally reads 2/14, which does not agree with
    the 1 one-frame-only track listed per track in this log"* over a log that lists
    two. The ripper was right; the sentence put our change on them. So:

    * tally agrees with the log, and the final count differs: say the tally counts
      the first pass and our re-read changed it;
    * tally disagrees with the log: the original finding, against the log's count,
      noting any change our re-read then made.
    """
    if not reported:
        return ""
    numerator = reported.split("/", 1)[0].strip()
    # Their numerator is only used to CHECK ours, never to render. A malformed one is
    # a mismatch we report, not an exception we raise (parsers never raise).
    #
    # `int_or_none`, not `int()` behind an `.isdigit()` guard: `.isdigit()` is True for
    # a 5000-digit run and CPython refuses to convert more than 4300 digits, so the
    # guard reads as sufficient and is not. Caught by
    # `tests/test_never_raises_contract.py`, which is why that sweep exists.
    theirs = int_or_none(numerator, field="cyanrip partially-accurate numerator")
    # The words are `one_frame_match`'s, the one wording every surface reads, and
    # its noun agrees with the POPULATION ("1 of 14 tracks"). This sentence said
    # "matched only an offset-variant pressing" until 2026-09-24, which named a
    # cause the `Accurip 450` check cannot establish. The clauses below count
    # different sets (the log's, or ours after a re-read), so each keeps its own
    # noun.
    summary = count_sentence(offset_variant_tracks, disc_tracks)
    if theirs is not None and theirs == offset_variant_tracks:
        return summary
    if logged is not None and theirs == logged:
        # The ripper agrees with its own log. Our re-read changed the count.
        rescued = logged - offset_variant_tracks
        if 0 < rescued == logged:
            which = "that track" if logged == 1 else f"all {logged}"
            change = f"our re-read then matched {which} in full"
        elif rescued > 0:
            change = (
                f"our re-read then matched {rescued} of those {logged} tracks in full"
            )
        else:
            change = (
                f"our re-read then changed the count from {logged} to "
                f"{offset_variant_tracks}"
            )
        return summary + (
            f" — the ripper's own tally, {reported}, counts its first pass; "
            f"{change}, as the addendum beside the ripper's log records"
        )
    # The ripper's fraction does not agree with the per-track detail in its own
    # log: a real disagreement inside one artifact, reported against the log's
    # count rather than ours.
    listed = logged if logged is not None else offset_variant_tracks
    listed_noun = "track" if listed == 1 else "tracks"
    summary += (
        f" — NOTE: the ripper's own tally reads {reported}, which does not "
        f"agree with the {listed} one-frame-only {listed_noun} listed per "
        "track in its log"
    )
    if logged is not None and logged != offset_variant_tracks:
        summary += f"; our re-read then changed the count to {offset_variant_tracks}"
    return summary


def _take_interrupted_at(disc: _Disc, match: re.Match[str]) -> bool:
    """Record WHERE an interrupted rip stopped, verbatim (round 13, §B4)."""
    disc.interrupted_at = match.group("where")
    return True


def _take_tracks_to_rip(disc: _Disc, match: re.Match[str]) -> bool:
    """Record which tracks the ripper was told to extract, verbatim and as numbers.

    The numbers are filled only for a plain comma-separated list of track numbers,
    each 1..99: the one shape the fork prints for a `-l` selection. `all` leaves
    them None, and so does anything we do not recognise, so no caller can mistake
    an unparsed value for an empty selection. The verbatim text is kept either way.
    """
    value = match.group("value")
    disc.tracks_to_rip = value
    numbers: list[int] = []
    for piece in value.split(","):
        text = piece.strip()
        # `isascii` before `isdigit`: `"²".isdigit()` is True, and a superscript
        # is not a track number. Two digits at most, for the same 99-track reason
        # as `_INTERRUPTED_MID_READ`.
        number = (
            int_or_none(text, field="cyanrip tracks-to-rip entry")
            if text.isascii() and text.isdigit() and len(text) <= 2
            else None
        )
        if number is None or not 1 <= number <= 99:
            disc.tracks_to_rip_numbers = None
            # `all` is the whole-disc shape and needs no comment. Anything else is
            # dependency output we could not read, which is logged, never dropped
            # silently; the verbatim value is still kept on the record.
            if value.strip() != "all":
                log.warning(
                    "cyanrip 'Tracks to rip:' value %r is not a list of track "
                    "numbers; kept verbatim, selection not determined",
                    diagnostics.bounded_chars(value, head=100, tail=100),
                )
            return True
        numbers.append(number)
    disc.tracks_to_rip_numbers = tuple(numbers)
    return True


#: `InterruptionPoint.kind` values. Three, because "a read was in progress",
#: "no read was in progress" and "the ripper said something we do not recognise"
#: are three different claims about whether a partial file can exist.
INTERRUPTED_MID_READ: Final[str] = "mid_read"
INTERRUPTED_BETWEEN_TRACKS: Final[str] = "between_tracks"
INTERRUPTED_NOT_DETERMINED: Final[str] = "not_determined"


@dataclass(frozen=True)
class InterruptionPoint:
    """What cyanrip's ``Interrupted at:`` value says about a read in progress.

    ``kind`` is one of the ``INTERRUPTED_*`` constants. ``track`` is the track
    that was being read, and is set only for ``INTERRUPTED_MID_READ``. ``where``
    is the ripper's own text, verbatim, so a caller can quote it.
    """

    kind: str
    where: str
    track: int | None = None


def interruption_point(where: object) -> InterruptionPoint | None:
    """Classify an ``Interrupted at:`` value. ``None`` when there is no value at all.

    The ONE place that reads structure out of that line (see the comment on
    `_INTERRUPTED_MID_READ` for why it is read at all). Every surface that needs to
    know whether a rip stopped mid-read calls this instead of matching the text
    itself, so no two of them can disagree about it.

    Takes ``object`` because the audit hands it a value read out of JSON. Pure;
    never raises.
    """
    if not isinstance(where, str) or not where.strip():
        return None
    text = where.strip()
    mid_read = _INTERRUPTED_MID_READ.match(text)
    if mid_read:
        track = int_or_none(mid_read.group("track"), field="interrupted track")
        if track is not None and track >= 1:
            return InterruptionPoint(INTERRUPTED_MID_READ, text, track)
    if _INTERRUPTED_BETWEEN_TRACKS.match(text):
        return InterruptionPoint(INTERRUPTED_BETWEEN_TRACKS, text)
    return InterruptionPoint(INTERRUPTED_NOT_DETERMINED, text)


#: Above this, a `Ripping errors:` count (or its skips) is not a count of anything
#: on a CD, which has about 360,000 sectors, and is stored as "not determined"
#: rather than as a number. Kept far above any real value so it can only refuse
#: garbage; the structure fuzz test found the unbounded `\d+` storing a 20-digit
#: value once the count became a stored field (2026-10-05).
_MAX_PLAUSIBLE_ERROR_COUNT: Final[int] = ripping_error_parts.MAX_PLAUSIBLE_COUNT


def _plausible_count(value: int | None) -> int | None:
    """``value`` if it could be a count of read errors on a CD, else None."""
    if value is None or not 0 <= value <= _MAX_PLAUSIBLE_ERROR_COUNT:
        return None
    return value


def _take_rip_errors(disc: _Disc, match: re.Match[str]) -> bool:
    raw = int_or_none(match.group("count"), field="cyanrip ripping-error count")
    parsed = _plausible_count(raw)
    if raw is not None and parsed is None:
        log.warning(
            "cyanrip's Ripping errors count %r is not a plausible count; "
            "stored as not determined",
            diagnostics.bounded_chars(match.group("count"), head=20, tail=20),
        )
    disc.ripping_errors = parsed
    # Both wordings, and a part we do not know, are read there (TASKS R174); the
    # skips field is fed from whichever wording the line used, as before.
    parts = ripping_error_parts.from_match(match)
    disc.ripping_error_parts = parts
    disc.ripping_errors_paranoia_skips = (
        None if parsed is None else parts.paranoia_skips
    )
    if parts.unknown_total:
        log.warning(
            "cyanrip's Ripping errors line has %d part(s) we do not recognise, "
            "kept: %s",
            parts.unknown_total,
            ripping_error_parts.unknown_summary(parts),
        )
    if parsed is None:
        # An implausible count is not "no errors": say what the ripper printed.
        disc.health_status = f"{match.group('count')[:40]} ripping errors"
        return True
    count = parsed
    # Same phrasing as the legacy format's healthy verdict so downstream string
    # checks treat both formats alike. N, skips included: from `.20` a rip that
    # skipped reads "N ripping errors" where `.19` read "No errors occurred", and
    # that is the purpose of the fork's change (their round 30 lap 9 S12). Only
    # the ladder subtracts the skips, through `RipLog.drive_read_errors`.
    disc.health_status = (
        "No errors occurred"
        if count == 0
        # One error is "1 ripping error" (TASKS R113: the report, the EAC-layout
        # log and the self-check all printed "1 ripping errors").
        else f"{count} ripping error{'' if count == 1 else 's'}"
    )
    return True


def _take_encoder_errors(disc: _Disc, match: re.Match[str]) -> bool:
    """Fold an encode failure into the health verdict (their §0.3, `.14`+).

    **Runs after `_take_rip_errors` and amends what it wrote**, which is safe
    because `Encoder errors:` is printed directly below `Ripping errors:` — the
    placement is part of their spec, not an accident of this file.

    Three arms, and the third is why this reads the text rather than a count:

    * ``none; N tracks encoded`` — nothing to say, the rip verdict stands.
    * ``N tracks failed (…); M tracks encoded`` — the disc is NOT clean, whatever
      the ripping-error count says.
    * ``not applicable; no track was encoded`` (from `.18`, ``no whole track`` when
      a partial file exists) — **not a failure**, and must not be
      rendered as one. Their spec keeps this arm separate precisely so `none` is
      never asserted over an empty population; collapsing it into either of the
      others would be us undoing that distinction one layer down.

    Never raises: an arm we cannot interpret leaves the verdict exactly as the
    ripping-error line set it, which is the pre-`.14` behaviour.
    """
    value = match.group("value")
    disc.encoder_errors = value
    failed = _ENCODER_FAILED_COUNT.search(value)
    if failed is None:
        # `none`, `not applicable`, or an arm we do not recognise. In all three the
        # honest move is to leave the rip verdict alone rather than invent one.
        # The count is 0 for the two arms that say no encode failed, and stays
        # None ("not determined") for an arm we do not recognise.
        if value.startswith(("none", "not applicable")):
            disc.encoder_failed_tracks = 0
        return True
    count = int_or_none(failed.group("failed"), field="cyanrip encoder-error count")
    disc.encoder_failed_tracks = count
    if not count:
        return True
    note = f"{count} encoder error{'s' if count != 1 else ''}"
    # "No errors occurred" is the string downstream checks treat as clean, so it
    # must not survive an encode failure. A real ripping-error count is kept and
    # the encode note appended: two different failures, both worth reading.
    if disc.health_status in ("", "No errors occurred"):
        disc.health_status = note
    else:
        disc.health_status = f"{disc.health_status}; {note}"
    return True


def _take_not_written_whole(disc: _Disc, match: re.Match[str]) -> bool:
    """Collect one file the footer says a failed encoder did not write whole.

    **Claimed only below an `Encoder errors:` line**, which is where the fork
    prints it and the only place it means "this file on disk is damaged". The
    position is the discriminator, as for every footer row: the same words
    anywhere else describe nothing we can attribute. The arm is not checked:
    a path the ripper names under any arm is still a file it says is damaged, and
    dropping it would be the silent loss this line exists to end.
    """
    if not disc.encoder_errors:
        return False
    disc.not_written_whole.add(inbound_text.ripper_name(match.group("path")))
    return True


def _take_not_written_whole_at_once(disc: _Disc, match: re.Match[str]) -> bool:
    """`.42`'s column-0 line of the same file, printed as it happens (`written_whole`)."""
    disc.not_written_whole.add_at_once(inbound_text.ripper_name(match.group("path")))
    return True


def _take_secure_rereads(disc: _Disc, match: re.Match[str]) -> bool:
    """`.29`'s `Secure re-reads:` (their round 38 lap 1 S5), read in its module."""
    disc.secure_rereads = secure_rereads_footer.read_value(match.group("value"))
    return True


def _take_finished_at(disc: _Disc, match: re.Match[str]) -> bool:
    disc.creation_date = match.group("when").strip()
    return True


# The four album loudness/peak rows cyanrip owns. Same keys and the same string
# values the `ebur128` fallback writes, so nothing downstream sees a new shape —
# only a source that cannot be reworded out from under us. See the pattern block.
def _take_album_integrated_loudness(disc: _Disc, match: re.Match[str]) -> bool:
    return _record_album_row(disc, "integrated_lufs", match)


def _take_album_loudness_range(disc: _Disc, match: re.Match[str]) -> bool:
    return _record_album_row(disc, "lra_lu", match)


def _take_album_sample_peak_level(disc: _Disc, match: re.Match[str]) -> bool:
    return _record_album_row(disc, "sample_peak_dbfs", match)


def _take_album_true_peak_level(disc: _Disc, match: re.Match[str]) -> bool:
    return _record_album_row(disc, "true_peak_dbfs", match)


def _record_album_row(disc: _Disc, key: str, match: re.Match[str]) -> bool:
    """One album row: its value, or the reason it has none (S23, `.36`)."""
    value = match.group("v")
    if value is None:
        disc.album_loudness_unknown = match.group("why") or "unknown"
        return True
    disc.record_album_loudness(key, value, stable=True)
    return True


# --- the tables, and why there are four of them ----------------------------
# Each table is dispatched at the exact point in the loop where the old if-chain
# tested those same lines, and the split points are the section-state blocks.
# That ORDER IS LOAD-BEARING and the tables are not merged for tidiness: the
# section flags are cleared by "a line reached this block", so moving a row from
# after a block to before it changes whether that block's flag survives the line.
# (Concretely: with `Gaps:` armed, a `Total time:` row that the chain claims
# *before* the gaps block leaves the flag armed for the next line, and one
# claimed *after* it does not.) It costs four one-line dispatch calls to keep the
# behaviour provably identical, which is the right trade for the file that turns
# a ripper's text into a bit-perfection claim.
_BEFORE_CDTEXT: Final[str] = _echo.ECHO_LATCH_BEFORE_CDTEXT
_ONCE: Final[str] = _echo.ECHO_LATCH_ONCE
_RULES_BEFORE_GAPS: tuple[_LineRule, ...] = (
    _LineRule("version_banner", _HEADER, _take_version),
    # `echo_latch`: the disc header's echo guards (`cyanrip_echo_guard`, R86).
    _LineRule("invoked_as", _INVOKED_AS, _take_invoked_as, echo_latch=_BEFORE_CDTEXT),
    _LineRule("drive", _DRIVE, _take_drive, echo_latch=_BEFORE_CDTEXT),
    _LineRule("read_offset", _OFFSET, _take_offset, echo_latch=_BEFORE_CDTEXT),
    _LineRule(
        "overread_mode", _OVERREAD_MODE, _take_overread_mode, echo_latch=_BEFORE_CDTEXT
    ),
    _LineRule("album", _ALBUM, _take_album, disc_level_only=True),
    _LineRule("album_artist", _ALBUM_ARTIST, _take_album_artist, disc_level_only=True),
    _LineRule("c2_errors", _C2, _take_c2, echo_latch=_BEFORE_CDTEXT),
    # `.26` onward, directly below `C2 errors:`; absent means `not_present` on
    # every older build. Disc-level only: header rows, never a track's.
    _LineRule(
        "accurate_stream",
        _ACCURATE_STREAM,
        _take_accurate_stream,
        disc_level_only=True,
        echo_latch=_BEFORE_CDTEXT,
    ),
    # `.38`, under `--measure-accurate-stream` only, directly below `Accurate
    # stream:` (the fork's round 45 lap 9 S10): what reading the disc found,
    # beside what the drive declares. `_ACCURATE_STREAM` is anchored on
    # `Accurate stream:` and never takes this line.
    _LineRule(
        "accurate_stream_measured",
        accurate_stream_measured.LINE,
        _take_accurate_stream_measured,
        disc_level_only=True,
        echo_latch=_BEFORE_CDTEXT,
    ),
    _LineRule(
        "recordable",
        _RECORDABLE,
        _take_recordable,
        disc_level_only=True,
        echo_latch=_BEFORE_CDTEXT,
    ),
    # `.37`, under `--lock-tray` only, below `Recordable:` (S18, lap 5 S5).
    _LineRule(
        "tray_lock",
        _run_notes.TRAY_LOCK_LINE,
        _take_tray_lock,
        disc_level_only=True,
        echo_latch=_BEFORE_CDTEXT,
    ),
    # `.37` (S29), at column 0 wherever a name is built: a warning, never a fact.
    _LineRule("naming_warning", _run_notes.NAMING_SCHEME_LINE, _take_naming_warning),
    _LineRule(
        "paranoia_level",
        _PARANOIA_LEVEL,
        _take_paranoia_level,
        echo_latch=_ONCE,
        clear=_clear_paranoia_level,
    ),
    # Printed once, below the disc CD-TEXT row (R220); disc-level only.
    _LineRule(
        "encoder",
        _ENCODER,
        _take_encoder,
        disc_level_only=True,
        echo_latch=_ONCE,
        clear=_clear_encoder,
    ),
    # `.39`, directly below `Encoder:` (round 46 lap 1 S9); disc-level only.
    _LineRule(
        "read_libraries",
        _READ_LIBRARIES,
        _take_read_libraries,
        disc_level_only=True,
        echo_latch=_ONCE,
        clear=_clear_read_libraries,
    ),
    # PROPOSED by the fork (round 36 lap 10 S11), below `Retry limit:`, printed
    # only when `--reread-time-limit` was given. Disc-level only: a header row.
    _LineRule(
        "reread_time_limit",
        _REREAD_TIME_LIMIT,
        _take_reread_time_limit,
        disc_level_only=True,
    ),
)

_RULES_AFTER_GAPS: tuple[_LineRule, ...] = (
    _LineRule("swap_addendum_crc", _ADDENDUM_CRC, _take_addendum_crc),
    _LineRule(
        "outputs",
        _OUTPUTS,
        _take_outputs,
        disc_level_only=True,
        echo_latch=_ONCE,
        clear=_clear_outputs,
    ),
    _LineRule(
        "tracks_to_rip",
        _TRACKS_TO_RIP,
        _take_tracks_to_rip,
        echo_latch=_ONCE,
        clear=_clear_tracks_to_rip,
    ),
    _LineRule(
        "disc_id", _DISC_ID, _take_disc_id, echo_latch=_ONCE, clear=_clear_disc_id
    ),
    _LineRule(
        "cddb_id", _CDDB_ID, _take_cddb_id, echo_latch=_ONCE, clear=_clear_cddb_id
    ),
    # Printed between `CDDB ID:` and `Album:` (`cyanrip@13bec0a:src/cyanrip_log.c:
    # 1367`), so held as the rows beside it are: a second copy is not determined.
    _LineRule(
        "disc_mcn",
        disc_mcn.LINE,
        _take_disc_mcn,
        echo_latch=_ONCE,
        clear=_clear_disc_mcn,
    ),
    # `+platterpus.23` / upstream rc3 onward; absent means absent on every older
    # build. Disc-level only: it is a start-report row, never a track's.
    _LineRule(
        "accuraterip_disc_id",
        _ACCURATERIP_DISC_ID,
        _take_accuraterip_disc_id,
        disc_level_only=True,
    ),
    # The lookup's own answer. Disc-level only: a start-report row.
    _LineRule(
        "accuraterip_disc_status",
        _ACCURATERIP_DISC_STATUS,
        _take_accuraterip_disc_status,
        disc_level_only=True,
    ),
    _LineRule("release_id", _RELEASE_ID, _take_release_id),
    _LineRule(
        "speed_capability", _SPEED_CAP, _take_speed_cap, echo_latch=_BEFORE_CDTEXT
    ),
    # Latched like `Speed:` above it, which it follows (the fork's round 43 lap 1
    # S12): a copy after the CD-TEXT echo can only be an echoed value. No
    # committed log prints it before `.36`, so the forgery guard's corpus test
    # names it in `_NOT_YET_IN_THE_CORPUS` (their S4 asked for the latch in
    # 0.7.131, before any `.36` log exists).
    _LineRule(
        "drive_speed", _DRIVE_SPEED, _take_drive_speed, echo_latch=_BEFORE_CDTEXT
    ),
    _LineRule("total_time", _TOTAL_TIME, _take_total_time),
)

_RULES_BEFORE_TRACKS: tuple[_LineRule, ...] = (
    _LineRule("log_signature", _LOG_CHECKSUM, _take_log_checksum),
    # Both FORK-ONLY and both harmless on stock 0.9.3, which never prints them:
    # absent means absent, and every surface renders exactly what it renders today.
    _LineRule("handshake_note", _HANDSHAKE_NOTE, _take_handshake_note),
    _LineRule("consumer", _CONSUMER, _take_consumer),
)

_RULES_AFTER_TRACKS: tuple[_LineRule, ...] = (
    # FORK-ONLY, harmless on every older build (absent means absent). Placed in
    # THIS table, the last dispatch point, for two reasons: these rows sit in the
    # finish report where the rest of this table's rows live, and reaching the last
    # dispatch means every section block above has already had its chance to end,
    # so claiming one of these cannot leave a section flag armed. They are NOT
    # `disc_level_only` — a build that printed them without the (libavfilter-worded)
    # `Album Loudness Summary:` header would still be inside the last track block,
    # and these are disc facts written to `disc`, never to the track.
    _LineRule(
        "album_integrated_loudness",
        _ALBUM_INTEGRATED_LOUDNESS,
        _take_album_integrated_loudness,
    ),
    _LineRule(
        "album_loudness_range", _ALBUM_LOUDNESS_RANGE, _take_album_loudness_range
    ),
    _LineRule(
        "album_sample_peak_level",
        _ALBUM_SAMPLE_PEAK_LEVEL,
        _take_album_sample_peak_level,
    ),
    _LineRule(
        "album_true_peak_level", _ALBUM_TRUE_PEAK_LEVEL, _take_album_true_peak_level
    ),
    _LineRule("accuraterip_total", _ACCURATE_TOTAL, _take_accurate_total),
    _LineRule("accuraterip_partial_total", _PARTIAL_TOTAL, _take_partial_total),
    # `.29`, above `Ripping errors:` under `-Z`; never a read error (its module).
    _LineRule("secure_rereads", secure_rereads_footer.LINE, _take_secure_rereads),
    _LineRule("ripping_errors", _RIP_ERRORS, _take_rip_errors),
    _LineRule("encoder_errors", _ENCODER_ERRORS, _take_encoder_errors),
    # `.27`: the files a failed encoder left, each below `Encoder errors:`.
    _LineRule("not_written_whole", _NOT_WRITTEN_WHOLE, _take_not_written_whole),
    _LineRule("interrupted_at", _INTERRUPTED_AT, _take_interrupted_at),
    _LineRule("rip_completed", _RIP_COMPLETED, _take_rip_completed),
    _LineRule("read_stalls", _READ_STALLS, _take_read_stalls),
    # `.40`, below `Read stalls:` wherever the lock was held at the open (their
    # round 47 lap 1 S5); a refusal's log can carry it with no `Tray lock:`.
    _LineRule("lock_at_exit", _run_notes.LOCK_AT_EXIT_LINE, _take_lock_at_exit),
    _LineRule("speed_at_exit", _run_notes.SPEED_AT_EXIT_LINE, _take_speed_at_exit),
    _LineRule("final_tags", _final_tags.FINAL_TAGS_LINE, _take_final_tags),
    _LineRule(
        "final_tags_not_written",
        ripper_line_wordings.FINAL_TAGS_NOT_WRITTEN,
        _take_final_tags_failure,
    ),
    _LineRule(
        "final_tags_left", _final_tags.FINAL_TAGS_LEFT_LINE, _take_final_tags_left
    ),
    _LineRule(
        "not_written_whole_at_once",
        ripper_line_wordings.NOT_WRITTEN_WHOLE_AT_ONCE,
        _take_not_written_whole_at_once,
    ),
    # What a disc that leaves mid-rip makes cyanrip and libcdio print (R439).
    *(
        _LineRule(name, line, _take_media_line)
        for name, line in media_change.LINES.items()
    ),
    _LineRule("finished_at", _FINISHED_AT, _take_finished_at),
    # `.37` (S23), after `Rip completed:`: each format's folder, in `-o`'s order.
    _LineRule("output_folder", _run_notes.OUTPUT_FOLDER_LINE, _take_output_folder),
)

# The complete set of disc-level rows we understand, in dispatch order. This is
# the enumerable surface the tests read; nothing else should be added to a table
# without appearing here automatically.
_ALL_LINE_RULES: tuple[_LineRule, ...] = (
    _RULES_BEFORE_GAPS + _RULES_AFTER_GAPS + _RULES_BEFORE_TRACKS + _RULES_AFTER_TRACKS
)

# The section headers the stateful control flow reacts to. They are NOT in the
# tables (matching one changes the parser's mode rather than setting a field),
# but they ARE part of "lines we recognise", so they are listed here for the same
# reason the tables exist: the enumeration must be complete or the test that
# reads it would flag them as unhandled.
_SECTION_LINE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("gaps_section", _GAPS_HEADER),
    ("pregap_searches_section", _blocks.PREGAP_SEARCHES_HEADER),
    ("pregap_rereads_section", _blocks.PREGAP_REREADS_HEADER),
    ("names_shortened_section", _blocks.NAMES_SHORTENED_HEADER),
    ("paranoia_counts_section", _PARANOIA_HEADER),
    ("album_loudness_section", _ALBUM_LOUDNESS_HEADER),
    ("track_block_start", _TRACK_START),
    ("secure_rerip_converged", _SECURE_DONE_MATCH),
    # The key is named after the OLD wording and is kept anyway: it is a row key in
    # the published consumer contract, and the row now covers both wordings.
    ("secure_rerip_no_match", _SECURE_DONE_FAIL),
    # `.31`'s early end, a read AccurateRip matches after an overruled agreement
    # (round 39 lap 1 S4; `cyanrip@e531a33:src/cyanrip_main.c:2140`).
    ("secure_rerip_accuraterip_matched", _ar_overrule.EARLY_END),
    # Read for its match count since 2026-10-05; it was on the ignored list.
    ("secure_rerip_progress", _SECURE_PROGRESS),
    # `+platterpus.23`: a data track's outcome, and the data ripper's per-sector
    # diagnostics. Column 0, inside the data track's block; both change what the
    # loop records about the block that is open, which is why they are here.
    ("data_track_outcome", _DATA_TRACK_OUTCOME),
    ("data_track_copy_diagnostic", _DATA_COPY_DIAGNOSTIC),
    # `.39` rebuilt (round 46 lap 3 S7): a track the person's stop file named
    # before a whole read finished, where its verdict line would be. It ends that
    # track's `-Z` loop with no verdict, so the loop's buffers are cleared here.
    ("track_not_read_whole", _TRACK_NOT_READ_WHOLE),
)

# The INDENTED rows the loop reads inside a section or a track block, listed for
# the same enumeration reason. These are not dispatched from here — the loop
# applies them in the order its section state requires — and the tests assert
# that no line pattern in this module is missing from one of these three groups,
# so the listing cannot silently drift away from the code.
#: Patterns applied to an **already-captured fragment**, never to a whole log line.
#:
#: They exist as a named group so `tests/test_parsers_cyanrip_log`'s completeness sweep
#: can account for every compiled pattern in this module without a **test-side
#: allowlist**. That allowlist is what it used to be — `_ACCURIP_CONFIDENCE` named in
#: the test with a reason — and a hand-maintained exemption list in a checker is the
#: precise shape that hid 16 of the fork's fatal strings behind their own generator's
#: prefix filter (round 5). The enumeration now lives with the code: a new fragment
#: pattern that is not added here fails the sweep instead of quietly needing the test
#: edited.
#:
#: Membership is a real, checkable property — these are `search`ed or `match`ed against
#: a substring a line rule already extracted — not a convenience category.
_FRAGMENT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    # `.36`: the declared range inside the `Drive speed:` row's value (S29).
    ("drive_speed_range", _DRIVE_SPEED_RANGE),
    # The confidence number inside an already-matched AccurateRip result fragment.
    ("accurip_confidence", _ACCURIP_CONFIDENCE),
    # The count, and the "none" case, inside a `Read stalls:` value (see
    # `read_stall_count`). The line itself is claimed by the `read_stalls` rule.
    ("read_stalls_count", _READ_STALLS_COUNT),
    ("read_stalls_none", _READ_STALLS_NONE),
    # The failure count inside an `Encoder errors:` value (their §0.3). The line
    # itself is claimed by the `encoder_errors` rule; this reads the one number
    # that decides whether the disc is clean, out of an arm whose track list is
    # bounded and may end `, list truncated`.
    ("encoder_failed_count", _ENCODER_FAILED_COUNT),
    # The two published shapes of an `Interrupted at:` value, applied by
    # `interruption_point` to the text `_INTERRUPTED_AT` already captured.
    ("interrupted_mid_read", _INTERRUPTED_MID_READ),
    ("interrupted_between_tracks", _INTERRUPTED_BETWEEN_TRACKS),
    # The alphabet a FUN512 signature must be drawn from, applied to the `sig`
    # group captured by `_LOG_CHECKSUM` — a fragment, not a line. Declared here
    # because this module's enumeration is what the generated consumer contract
    # publishes: the fork should be able to read that we check the digest's SHAPE
    # and not only its presence, which is the half their `<=` mutant slipped past.
    ("fun512_alphabet", _FUN512_ALPHABET),
    # The count inside the fork's limit-hit wording, applied by
    # `secure_rerip_limit_agreement` to a line `_SECURE_DONE_FAIL` claimed.
    ("secure_rerip_limit_agreed", _SECURE_LIMIT_AGREED),
    # The value shapes of `.26`'s two drive-header lines, applied by
    # `accurate_stream_state` / `recordable_state` to the `value` group the
    # `accurate_stream` and `recordable` rules captured.
    ("accurate_stream_value", _ACCURATE_STREAM_VALUE),
    ("recordable_value", _RECORDABLE_VALUE),
    # The checksum one `-Z` read printed, applied by `secure_rerip_read_checksum`
    # to a line `_SECURE_PROGRESS` or `_SECURE_DONE_MATCH` claimed (TASKS R7).
    ("secure_rerip_read_checksum", _SECURE_READ_CHECKSUM),
    # The fork's proposed kept-read clause, applied by `secure_rerip_limit_kept_read`
    # to a line `_SECURE_DONE_FAIL` claimed (round 36 lap 4 S11, TASKS R7).
    ("secure_rerip_limit_kept", _SECURE_LIMIT_KEPT),
)

_INDENTED_LINE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("gaps_value", _GAPS_VALUE),
    ("pregap_searches_track", _blocks.PREGAP_SEARCHES_LINE),
    ("pregap_rereads_track", _blocks.PREGAP_REREADS_LINE),
    ("names_shortened_component", _blocks.NAMES_SHORTENED_LINE),
    # The per-track `Paranoia status counts:` header. Indented, unlike the
    # disc-level one at column 0 — which is why fourteen of these per rip went
    # unread until 2026-08-24. Listed here so the generated consumer contract
    # tells the fork we consume the per-track block too, rather than publishing
    # only the column-0 rule and leaving them to infer the rest.
    ("track_paranoia_counts_section", _TRACK_PARANOIA_HEADER),
    # A member of that block, not a terminator — see the pattern's own note.
    ("track_paranoia_scope", _TRACK_PARANOIA_SCOPE),
    ("paranoia_count", _PARANOIA_LINE),
    ("loudness_integrated", _LOUDNESS_I),
    ("loudness_range", _LOUDNESS_LRA),
    ("loudness_true_peak", _LOUDNESS_PEAK),
    ("track_files_header", _FILES_HEADER),
    ("track_replaygain", _REPLAYGAIN),
    ("track_start_lsn", _START_LSN),
    ("track_end_lsn", _END_LSN),
    ("track_pregap_lsn", _PREGAP_LSN),
    ("track_pregap_length", _PREGAP_LENGTH),
    # `.26`: the two-search form, read before the general row below.
    ("track_pregap_source_two_searches", _PREGAP_SOURCE_TWO_SEARCHES),
    ("track_pregap_source", _PREGAP_SOURCE),
    # `.27`: what the sub-channel search saw, below `Pregap source:`.
    ("track_pregap_search", _PREGAP_SEARCH),
    # `.38`: the raw P-W re-read of the sector that search left undecided,
    # directly below `Pregap search:` (`pregap_reread.py`).
    ("track_pregap_reread", pregap_reread.LINE),
    # `.29`, proposed in round 38 lap 1 (S8, S7, S9; `ripper_track_notes`).
    ("track_pregap_length_undecided", _notes.PREGAP_LENGTH_UNDECIDED),
    ("track_filtered", _notes.FILTERED_LINE),
    ("track_embedded_cover_art", _notes.EMBEDDED_COVER_ART_LINE),
    ("track_preemphasis", PREEMPHASIS_LABEL),  # read by `preemphasis_text`
    # `+platterpus.24`: the disc's own ISRC, beside the metadata's (R20).
    ("track_disc_isrc", _DISC_ISRC),
    ("track_eac_crc", _EAC_CRC),
    # `+platterpus.23`: a data track's CRC32 and sector EDC rows, read only inside
    # a data track's block.
    ("track_data_crc32", _DATA_CRC32),
    ("track_data_sector_edc", _DATA_SECTOR_EDC),
    ("track_accurip", _ACCURIP_TRACK),
    ("track_accurip_offset", _ACCURIP_OFFSET),
    # Already printed by cyanrip 0.9.3 and parsed since 2026-07-31 — it moved out
    # of the "skimmed" residue this listing exists to expose, so the test that
    # walks the real logs now requires it to be recognised.
    ("track_appended_silence", _APPENDED_SILENCE),
    ("track_prepended_silence", _PREPENDED_SILENCE),
    # `.24`, under `-O` only (TASKS R26): frames outside the disc the drive
    # refused, written as silence.
    ("track_beyond_disc", _BEYOND_DISC),
    # `.35`: the CD-Extra cut made by assumption (`session_gap.py`).
    ("track_session_gap", _session_gap.SESSION_GAP_LINE),
    # `.43`: frames the library gave no audio for, read once more (`filled_in.py`).
    ("track_filled_in", _filled_in.FILLED_IN_LINE),
    # FORK-ONLY (see the pattern block). Listed so the enumeration stays complete;
    # they match nothing in the committed 0.9.3 logs, which is exactly the point.
    ("track_peak_kind_header", _PEAK_KIND_HEADER),
    ("track_sample_peak", _SAMPLE_PEAK),
    ("track_extraction_speed", _TRACK_SPEED),
    ("track_elapsed_seconds", _TRACK_ELAPSED_SECONDS),
    # `.27`: when the read the track's files carry began, below `Elapsed:`.
    ("track_kept_read_began", _KEPT_READ_BEGAN),
    # The fork's proposed `Pregap sample peak:` (round 36 lap 1 S17; TASKS R227).
    ("track_pregap_sample_peak", _pregap_peak.LINE),
    # `.30`: each `-Z` read not kept, after `Secure re-read:` (`other_reads`).
    ("track_other_read", _other.OTHER_READ_LINE),
    ("track_secure_verdict", _TRACK_SECURE_VERDICT),
    ("track_accurip_status", _TRACK_ACCURIP_STATUS),
    # A boundary, not a fact: after it, a verdict-shaped row is an echoed value.
    ("track_echo_header", _TRACK_ECHO_HEADER),
)

# Lines cyanrip prints at the top level that we KNOWINGLY do not parse. This is
# an allow-list, not a shrug: each entry is a decision with a reason, and the
# test that walks the real logs treats "matches nothing and isn't listed here" as
# a failure. So a row upstream adds shows up as a red test, and silencing it
# requires writing down why — which is exactly the step that never happened for
# the overread mode, the gap section, or "Accurip 450".
#
# CANDIDATES flagged 2026-07-31: several of these are archival facts we arguably
# SHOULD record (they would need new `RippingInfo` fields, so they are a separate
# change, not a silent one): `HDCD decoding:` (an enabled HDCD decode alters
# samples, so it bears directly on "is this a bit-perfect copy"), `Tracks to rip:`
# (anything but "all" means the album on disk is incomplete; GRADUATED 2026-09-28,
# see `_TRACKS_TO_RIP`), `Frame retries:`
# (a rip-effort setting EAC reports as part of its read mode) and `Album Art:`
# (the north star includes cover art).
#
# NOTE for whoever graduates one of those: the sibling candidate flagged in the
# same pass, per-track `Appended:  N frames of silence`, has now BEEN graduated
# (2026-07-31) — but it never appeared in this list, because it is *indented*.
# Indented rows are not allow-listed here; they live in the "skimmed" residue that
# `test_indented_lines_report_what_the_parser_reads_and_what_it_skims` prints, and
# graduating one means adding it to `_INDENTED_LINE_PATTERNS` and to that test's
# `must_read` set. Two different enumerations, one habit: write the decision down.
_IGNORED_DISC_LINES: tuple[tuple[re.Pattern[str], str], ...] = (
    # `Partial files:` (`.18`+, the fork's round 28 lap 3 S6-S8), listed before any
    # `.18` log is committed so the completeness sweep never trips on it (their
    # S12). Ignored, not parsed: its encoder count is about a partial file, and
    # what made the file partial is said elsewhere: `Rip completed: no (...)` for
    # a stop, or, from `.39` rebuilt, `Track N not read whole: stopped on request
    # ...` (`_TRACK_NOT_READ_WHOLE`) beside `Rip completed:  yes (N of M tracks)`
    # (the fork's round 46 lap 3 S7), so "every log that prints it says the rip
    # did not complete", which this comment said until then, is no longer true.
    (
        re.compile(r"^Partial files:\s"),
        "partial-read files (.18+); Rip completed says it",
    ),
    # The device node we ripped from. The GUI already knows which device it
    # asked for, and EAC has no equivalent field.
    (re.compile(r"^System device:\s"), "device node; GUI already knows it"),
    # The overread FRAME COUNT, which is derived from the read offset and is
    # printed identically whether or not the drive read the lead-in/lead-out.
    # `_OVERREAD_MODE` is the only line that answers EAC's question — see the
    # long comment on that pattern before ever wiring this one up.
    # Both labels, for the same reason `_OVERREAD_MODE` accepts both: cyanrip
    # switches to "Underread:" when the read offset is negative.
    (re.compile(r"^(?:Over|Under)read:\s"), "derived from offset; not a verdict"),
    # Rip-effort / feature rows: real facts, no field to put them in yet.
    # (`Repeating ripping (…)` was listed here until 2026-10-05, as carrying "no
    # fact the verdict does not". Under the old limit-hit wording it carries the
    # only count of agreeing reads, so it is parsed now: `_SECURE_PROGRESS`.)
    # BOTH LABELS, for the same reason `_OVERREAD_MODE` accepts both. The fork
    # is renaming this line in round 20 (`Frame retries:` names half of what
    # `-r` does — it caps paranoia's per-frame retries AND the whole-track
    # re-read loop, and their log printed both numbers as a bare `3` with
    # nothing saying they were one knob). We extract nothing from it either
    # way, so the rename is invisible to the PARSE — but this file's
    # completeness sweep fails on any unrecognised disc line, so the new label
    # has to be here BEFORE their build ships or every rip log trips it. A
    # `-j` key can carry a duplicate for a release; a log label cannot.
    (
        re.compile(r"^(?:Frame retries|Retry limit):\s"),
        "candidate: rip-effort setting (renamed Retry limit in round 20)",
    ),
    # The disc/release identifiers cyanrip echoes back from OUR OWN `-a` tags. We
    # already hold them (they came from MusicBrainz through this process), so the
    # log's copy adds no fact — it is our input reflected. Recorded here rather than
    # left unrecognised so the completeness sweep keeps its meaning.
    (re.compile(r"^Disc number:\s"), "our own -a tag echoed back; we hold it"),
    (re.compile(r"^Total discs:\s"), "our own -a tag echoed back; we hold it"),
    # The cover-art lookup warning, in BOTH wordings the fork has used:
    #   up to e61e75a:  "Release ID unavailable, cannot search Cover Art DB!"
    #   from f5e11ba:   "No MusicBrainz release ID at cover art lookup, ..."
    # (Round 7 lap 25 §A1. Their new wording is the better line — it states the
    # observation, that the field is unset at lookup time, instead of the inference
    # that the release has no ID.)
    #
    # EXPECTED ON EVERY RIP WE PRODUCE, and not a problem. cyanrip runs under `-N`
    # with our tags supplied via `-a`, so its own MusicBrainz lookup never runs and
    # the release ID is unset at cover-art time by construction. **We fetch cover art
    # ourselves.** Listed here so the next reader does not have to re-derive why a
    # cover-art warning appears on every log; matched on the shared tail so both
    # wordings land on this row.
    # `.match()` anchors at the start, so this keys on the whole line and not on the
    # tail alone — a tail-anchored pattern here silently matches NOTHING, which is
    # how a table row becomes decoration. `.*` keeps it robust to a third rewording,
    # since the tail is the part they deliberately hold stable.
    (
        re.compile(r"^.*cannot search Cover Art DB!$"),
        "cyanrip's cover-art path is unused under -N; we fetch art ourselves",
    ),
    # `.37`'s wording of the same line (S24, `cyanrip@a815ed3:src/coverart.c:540`).
    (
        re.compile(r"^Cover art not looked up: no MusicBrainz release ID\.$"),
        "cyanrip's cover-art path is unused under -N; we fetch art ourselves",
    ),
    # `Cache model:    1200 sectors (drive cache size not probed)` — added by the
    # fork in round 5 as `Cache defeat:` and RENAMED in round 6 because the old
    # label asserted an outcome the value disclaims.
    #
    # NOT wired to `RippingInfo.defeat_audio_cache`, and that is the whole point
    # of the rename: this is what libcdio-paranoia *models*, with the line itself
    # saying the drive was never probed. Our own row is a **measured** verdict
    # from `cd-paranoia -A`, stored per drive (KDD-29). Filling a measured field
    # from a modelled figure is exactly the fabricated "Yes" KDD-25 forbids, and
    # the honest `(unknown)` in an unprobed EAC-style export is the alternative
    # we chose on purpose.
    (
        re.compile(r"^Cache model:\s"),
        "paranoia's MODELLED cache size; our cache-defeat verdict is measured "
        "(cd-paranoia -A, KDD-29) and must not be filled from a model",
    ),
    # `Cache probe:    2 to 32 sectors (4.6 to 73.5 KiB, uncached read 362.6 ms…)`
    # — the `-x` probe's own result, and the subject of round 14's T3.
    #
    # DELIBERATELY UNPARSED, and the reason is the one this table already gives for
    # `Encoder:`: a field with no rendered home is dead code that reads as coverage.
    # `rig_check.check_parsers_against_the_log` surfaces the line **verbatim** into
    # the manifest the acceptance run sends the fork, which is where T3's evidence
    # is actually wanted, and a verbatim line cannot go stale against a reworded
    # value the way a regex can.
    #
    # And it would have: the fork's round-14 acceptance spec records that
    # `%i sectors measured (…)` **no longer exists in any form**, replaced by a
    # range (`%i to %i sectors`), a lower bound (`at least %i sectors, upper bound
    # unknown`), or one of two `unknown (<reason>)` forms — because the old wording
    # claimed a precision the method does not have. Registered here so the
    # generated consumer contract states that we see this line and choose not to
    # read it, rather than leaving the fork to infer it from our silence.
    (
        re.compile(r"^Cache probe:\s"),
        "the -x probe's own result; surfaced verbatim by rig-check rather than "
        "parsed, because it has no rendered home and its value shape is a range, "
        "a bound, or an explicit unknown (round 14 T3)",
    ),
    # `Encoder:` left this list on 2026-12-03 and is parsed now (`_ENCODER`): the
    # EAC-layout header names the encoder that ran from it (TASKS R220).
    # `CD-TEXT:        none reported by libcdio (absent, or unreadable by this
    # driver)` — a tri-state disc fact (present / absent / unreadable), and the
    # wording is careful about the third case for the same reason our pre-gap
    # state is. EAC logs CD-TEXT presence, so this closes a parity row when it
    # gets a field. Candidate, not dropped.
    (
        re.compile(r"^CD-TEXT:\s"),
        "candidate: tri-state CD-TEXT presence, needs a report field",
    ),
    (re.compile(r"^HDCD decoding:\s"), "candidate: alters samples when enabled"),
    (re.compile(r"^Album Art:\s"), "candidate: cover-art presence"),
    (re.compile(r"^Disc tracks:\s"), "candidate: total tracks on the disc"),
    # `Tracks to rip:` left this list on 2026-09-28 and is parsed now
    # (`_TRACKS_TO_RIP`): the cancelled rip of the Full acceptance run needed it.
    # `AccurateRip:` (the disc-level lookup answer) left this list on 2026-10-20
    # and is parsed now (`_ACCURATERIP_DISC_STATUS`): the per-track `Accurip:`
    # row cannot tell a failed lookup from a disc the database does not hold.
    # `AcoustID:` (upstream rc3, so `+platterpus.23`), in every shape cyanrip prints
    # at column 0 under that label, read at their source:
    #
    #   start report, `cyanrip@aa45b975:src/cyanrip_log.c:1016-1020` —
    #     `AcoustID:       unsupported (built without libchromaprint)`
    #     `AcoustID:       disabled` (-B, --no-acoustid)
    #     `AcoustID:       fingerprinting, submitting accurate rips`
    #     `AcoustID:       fingerprinting, no user API key to submit with`
    #   after the rip, `cyanrip@aa45b975:src/acoustid.c:299` and `:348` —
    #     `AcoustID: submitted %i fingerprint%s, pending import`
    #     `AcoustID: %i fingerprint%s saved to tags, not submitted: %s`
    #
    # Ignored, with the reason: nothing is ever submitted for us. Submission needs
    # every track matched to a MusicBrainz recording and a user key
    # (`cyanrip@aa45b975:src/acoustid.c:160-169`); we run `-N` and never send
    # `--acoustid-key`. What a build with libchromaprint DOES do is write an
    # `ACOUSTID_FINGERPRINT` tag into each file (`:343`), which the file itself
    # records. The golden reference's line is the first shape
    # (`cyanrip@aa45b975:docs/golden-reference.log:28`). A candidate for a report
    # field if we ever want that tag stated beside the rip; the open question of
    # whether to pass `-B` is the handshake's, not the parser's.
    (
        re.compile(r"^AcoustID:\s"),
        "fingerprinting state; under -N with no --acoustid-key nothing is ever "
        "submitted, and a build with libchromaprint writes an ACOUSTID_FINGERPRINT "
        "tag the file itself records",
    ),
    # Upstream rc3's disc-ID guards (`+platterpus.23`), printed before the logfile
    # opens and so replayed in the pre-log block at column 0:
    #   `Disc has no audio tracks, skipping DiscID generation!`  cyanrip@aa45b975:src/discid.c:52
    #   `Disc TOC is invalid, skipping DiscID generation!`       cyanrip@aa45b975:src/discid.c:70
    #   `Disc has no audio tracks, skipping AccuRIP DB!`         cyanrip@aa45b975:src/accurip.c:243
    # Ignored, not parsed: each one's consequence is a line that is then absent
    # (`DiscID:`, `CDDB ID:`, `AccurateRip ID:`), which every reader already treats
    # as "not reported", never as an empty ID. Listed from source before any log
    # carries them, as `Partial files:` was, so the completeness sweep cannot trip
    # on the first such log.
    (
        re.compile(r"^Disc (?:has no audio tracks|TOC is invalid), skipping DiscID"),
        "disc-ID guard; the DiscID:/CDDB ID: lines are then absent, which reads as "
        "not reported",
    ),
    (
        re.compile(r"^Disc has no audio tracks, skipping AccuRIP DB!"),
        "AccurateRip guard; the AccurateRip ID: line is then absent and every "
        "per-track AccurateRip row (`Accurip:` before .37) says what was looked up",
    ),
    # `.37` (S24, S25) words the guard and the lookup's other answers plainly,
    # `cyanrip@a815ed3:src/accurip.c:303-449`; the old lookup lines are listed
    # with them. The disc-level `AccurateRip:` row (parsed) is the answer each
    # states; `ripper_line_wordings` says which are failures, in both forms.
    (
        re.compile(
            r"^(?:AccurateRip not looked up: |AccurateRip has no entry for this "
            r"disc\.$|AccurateRip lookup failed: |Unable to (?:get|read) AccuRIP DB "
            r"data: |AccuRIP DB data error, )"
        ),
        "the AccurateRip lookup's own line in either wording; the disc-level "
        "AccurateRip: row carries its answer",
    ),
    # `.37`'s overwrite refusal (S33, lap 5 S6), exit 64: read as a refusal by
    # `ripper_line_wordings.overwrite_refusal`, surfaced as the ripper's sentence.
    (
        re.compile(r"^.{1,4096}? already exists and this rip would overwrite it; "),
        "overwrite refusal; ripper_line_wordings reads it and the exit is 64",
    ),
    # `.43`'s refusal of two tracks with one file name, exit 64: read and surfaced
    # as the one above (`ripper_line_wordings.is_shared_name_refusal`).
    (
        re.compile(
            r"^(?:Tracks \d{1,3} and \d{1,3} would both be written to |.{1,4096}? is "
            r"the file of a track ripped before this one(?:, by a link)?; )"
        ),
        "shared-name refusal; ripper_line_wordings reads it and the exit is 64",
    ),
    # Pure structure: a section marker with no value of its own.
    (re.compile(r"^Tracks:\s*$"), "section marker, no payload"),
    (re.compile(r"^Summary:\s*$"), "section marker, no payload"),
    # --- the pre-log replay block, and the other rows nothing claimed --------
    #
    # Added 2026-08-21 in the same change as the album loudness rows above, for
    # the reason that change exists: FOUR of the round-12 artifacts' unclaimed
    # column-0 lines were the loudness rows, and the other four/five were these.
    # Fixing only the ones the task named would have left the rest dropping
    # silently, which is the defect, not the symptom.
    #
    # cyanrip buffers everything it says before the logfile exists and replays it
    # into the file between these two delimiters (their P3 legend states the
    # mechanism and both strings). The delimiters carry no fact themselves; the
    # content between them is ARBITRARY — anything cyanrip or libcdio emitted
    # before the open, which is why the two content rows below are listed
    # individually rather than covered by one wildcard. A wildcard spanning the
    # block would swallow whatever a future build prints in there, and this
    # list's whole job is to make a dropped line visible.
    (
        re.compile(r"^--- output before this log was opened ---\s*$"),
        "delimiter of the replayed pre-logfile buffer; no payload",
    ),
    (
        re.compile(r"^--- end of pre-log output ---\s*$"),
        "delimiter of the replayed pre-logfile buffer; no payload",
    ),
    # `Opening drive...` — their P2 `cyanrip_main.c:243`, so a STABLE line, and a
    # pure progress marker: the drive it opened is `Drive used:` (parsed) and the
    # failure to open it is a different string entirely (`Unable to open device!`,
    # in their P5 inventory and matched by `ripper_messages`). Their own contract
    # warns this one "reads as fatal" to a naive scanner because the next
    # statement's if-block returns — it is not.
    (
        re.compile(r"^Opening drive\.\.\.\s*$"),
        "progress marker; the drive is on Drive used: and the failure is its own "
        "P5 string",
    ),
    # `Checking pregap.bin for cdrom...` — libcdio's own probe chatter, replayed
    # inside the pre-log block on an IMAGE rip (`-d file.cue`). NOT in the fork's
    # P1-P6 contract at all, because it is not cyanrip's string: it names the
    # image cyanrip was pointed at, which we already hold (we built the argv) and
    # which `Invoked as:` records verbatim. Listed so the sweep keeps its meaning
    # on image-based artifacts, which is what the round-12 references are.
    (
        re.compile(r"^Checking .{1,200} for cdrom\.\.\.\s*$"),
        "libcdio image-probe chatter; the path is ours and Invoked as: records it",
    ),
    # `Stopping, ripping incomplete!` — their P2 `cyanrip_main.c:815` AND their P5
    # fatal inventory. NOT parsed here on purpose, and the distinction matters:
    # this parser's job is the archival record, and the record of an aborted rip is
    # `Rip completed:  no (interrupted by SIGTERM, 0 of 3 tracks)`, which the
    # `rip_completed` rule already reads into a tri-state plus its reason and
    # denominator. SURFACING the ripper's own sentence to the user is a different
    # subsystem — `ripper_message_inventory` carries this exact string and
    # `ripper_messages` matches it — so ignoring it here drops nothing.
    (
        re.compile(r"^Stopping, ripping incomplete!\s*$"),
        "abort marker; Rip completed: carries the verdict and ripper_messages "
        "surfaces this sentence",
    ),
)

# How many of the ripper's diagnostic lines to keep from each end of a log (head
# and tail), and how long each may be. The full count is kept beside them.
_ERROR_LINE_KEEP: Final[int] = 10
_ERROR_LINE_CHARS: Final[int] = 400


def _apply_line_rules(
    rules: tuple[_LineRule, ...],
    line: str,
    disc: _Disc,
    *,
    in_track: bool,
) -> bool:
    """Try each rule in order; return True if one claimed the line.

    Deliberately mirrors the old if-chain exactly, including the fall-through:
    a rule whose pattern matches but whose guard or handler declines keeps the
    line moving to the NEXT rule (and, when no rule takes it, to the rest of the
    loop), because that is what `if match and <guard>: … continue` did.
    """
    for rule in rules:
        if rule.disc_level_only and in_track:
            continue
        match = rule.pattern.match(line)
        if match is None:
            continue
        # A forged copy is claimed and not read (TASKS R86): claiming keeps the
        # flow the handler's `return True` gave it, minus the write.
        if disc.echo_guard.claims(rule.echo_latch, rule.name, in_track=in_track):
            return True
        if rule.handle(disc, match):
            return True
    return False


def _is_ignored_disc_line(line: str) -> bool:
    """True for a top-level line we knowingly skip (`_IGNORED_DISC_LINES`)."""
    return any(pattern.match(line) for pattern, _reason in _IGNORED_DISC_LINES)


def looks_like_cyanrip_log(text: str) -> bool:
    """True if `text` is cyanrip output (vs the legacy YAML-ish log format).

    A cyanrip log carries its version banner at or near the top; a legacy-format log
    starts with its "Log created by: …" header (`_LEGACY_HEADER`).

    **Near, not at.** This used to read exactly the first non-blank line and return
    its match — so a banner one line down was "not cyanrip". The parser itself never
    had that limitation: `_HEADER` is an ordinary line rule and `_take_version` takes
    the first banner it meets wherever it sits, which is why a shifted-banner log
    parses correctly and was dispatched away from the parser that would have parsed
    it. Two surfaces answering *"is this a cyanrip log?"* with different keys, and
    only the stricter one decided. `test_dispatch_agrees_with_the_parser` holds them
    together now.
    """
    seen = 0
    for line in text.splitlines():
        if not line.strip():
            continue
        if _LEGACY_HEADER.match(line):
            return False
        if _HEADER.match(line):
            return True
        seen += 1
        if seen >= _BANNER_SEARCH_LINES:
            return False
    return False


def _detect_truncation(text: str, tracks: list[TrackResult]) -> tuple[bool, bool]:
    """Was this log cut off mid-write? Returns ``(truncated, last_incomplete)``.

    **Why this is not "did the rip finish".** A cancelled rip and a truncated
    log look identical from the parse alone — both give fewer tracks and no
    finish report — and conflating them is what let a *verified* track vanish
    in silence. On the rig (2026-08-01) cyanrip's logfile was killed at exactly
    4096 bytes, one unflushed stdio block, ending mid-token at
    ``REPLAYGAIN_TRACK_GA``. Track 3 had completed and matched AccurateRip at
    confidence 200. Every artifact Platterpus wrote said 2 tracks, and the
    verdict blamed the user's cancel for 12 tracks that "were never ripped" —
    when the true figure was 11 and the log simply stopped talking.

    Two signals, both specific to *the writer was interrupted*, neither of which
    a cleanly-stopped rip can trip:

    1. **The text does not end in a newline.** Every line cyanrip writes ends
       with one, so a final partial line means the process died mid-write. This
       is the strong signal and it is what the rig artifact shows.
    2. **The last track claims success but never got its filename.** ``File(s):``
       is the last row of a track block, so a track that says "ripped
       successfully" with no filename had its block cut. Scoped to *successful
       audio* tracks deliberately: a data track and an errored track both
       legitimately carry an empty filename, so keying on the empty string alone
       would false-positive on any disc with a data track.

    Deliberately does NOT use "no finish report" as a signal. That is absent
    from every cancelled rip, truncated or not, so it would flag the honest case
    as often as the broken one — a detector that fires on everything says
    nothing. Pure and never raises; the parse itself must not depend on it.
    """
    if not text:
        return False, False
    mid_write = not text.endswith("\n")
    last_incomplete = False
    if tracks:
        last = tracks[-1]
        last_incomplete = getattr(
            last, "status", ""
        ) == "ripped successfully" and not getattr(last, "filename", "")
    return (mid_write or last_incomplete), last_incomplete


def _whole_lines(text: str) -> str:
    """``text`` without a last line that was cut off in the middle.

    Every line cyanrip writes ends in a newline, so a last one without it stops where
    the writer did: ``End LSN:     1`` of 1199, ``READERR:       1`` of 17. Read, each
    is a number the disc never had (measured 2026-12-29 by cutting two real logs at
    every character: 21 kinds of value). That the log stops there is said on its own
    (:func:`_detect_truncation`).
    """
    return text if text.endswith("\n") else text[: text.rfind("\n") + 1]


def parse_cyanrip_log(text: str) -> RipLog:
    """Parse a cyanrip log into the backend-neutral RipLog.

    Missing pieces degrade to empty/None — including a log truncated by a
    crash mid-rip. Never raises on arbitrary input.

    Shape of the loop below: the plain "Label: value" rows are recognised by the
    ordered tables (`_RULES_BEFORE_GAPS` and friends), while the SECTION-scoped
    parsing stays as explicit control flow — those blocks change what the
    FOLLOWING lines mean, and a table would hide that. The four table dispatch
    points sit exactly where those rows sat in the original if-chain, which is
    deliberate: see the comment above `_RULES_BEFORE_GAPS`.
    """
    disc = _Disc()
    # Section / lookahead state. Every one of these means "the next line(s) are
    # inside this block", which is precisely why they can't become table rows.
    expect_gaps = False
    disc_block: str | None = None  # inside one of `cyanrip_disc_blocks`'s blocks
    # Every indented line of the `Gaps:` block, in order.
    gap_lines: list[str] = []
    in_paranoia = False
    in_track_paranoia = False
    in_album_loudness = False
    expect_filename = False
    # cyanrip prints a track's secure re-read verdict ("Done; (…)") on the line
    # just BEFORE that track's "Track N ripped…" opener, so we buffer it here and
    # attach it when the track block opens. None = no verdict seen (no -Z).
    pending_converged: bool | None = None
    # The same buffering for HOW FAR a non-converged re-read got: the
    # `Repeating ripping` counts seen since the last verdict, and the agreement
    # they and the verdict line add up to (`secure_rerip_limit_agreement`).
    pending_progress: list[tuple[int, int]] = []
    pending_agreement: RereadAgreement | None = None
    pending_kept: LimitKeptRead | None = None
    pending_stop: RereadLimitStop | None = None
    pending_overrule: _ar_overrule.AccurateRipOverrule | None = None
    # Which peak the NEXT indented "Peak:  N dBFS" line reports: "true", "sample",
    # or "" for no header seen. cyanrip prints its peaks as a sub-header plus a
    # value line, and a FORK adding the sample peak is likely to do the same — so
    # this one flag is what stops the existing TRUE peak (which legitimately
    # exceeds full scale) from landing in EAC's sample-peak row. See
    # `_PEAK_KIND_HEADER` and `_sample_peak_fraction`.
    pending_peak_kind = ""
    # Set when a track gave us its peak as a direct percentage, so the dBFS
    # sub-header cannot overwrite a more precise value with a rounded one.
    peak_from_percentage = False
    # Top-level rows nothing claimed: a full count and a bounded head-and-tail
    # sample, carried on the RipLog to the report and a diagnostic (TASKS R405).
    unclaimed = UnclaimedLines()
    detail = TrackDetail()
    # The ripper's own diagnostic lines (`is_ripper_error_line`), for `rip_health`
    # to compare with the `Ripping errors:` summary. Head and tail, bounded, with
    # the full count beside them so an elision is visible (CLAUDE.md: a silent
    # truncation reads as completeness).
    error_head: list[str] = []
    error_tail: deque[str] = deque(maxlen=_ERROR_LINE_KEEP)
    error_total = 0
    # Verdict-shaped rows found inside a track's echo and not read (the latch at
    # `_TRACK_ECHO_HEADER`). Counted so the drop reaches the log, never silent.
    echoed_verdict_rows = 0

    # The track block currently being read; flushed into `disc.tracks` when the
    # next block (or the end of input) is reached.
    current: _TrackAcc | None = None
    # Data tracks opened by `Track N is data:` that ended with no outcome line and
    # no evidence of a copy, so they were filed as skipped. One more fact can
    # still overturn that, the footer's `Interrupted at: track N, mid-read`, and it
    # arrives after the block, so the decision is finished after the loop.
    undecided_data_tracks: set[int] = set()

    def flush() -> None:
        nonlocal current
        if current is None:
            return
        # Derive the pre-gap LENGTH from the two absolute positions cyanrip prints,
        # exactly the way cyanrip itself derives the duration it displays:
        #
        #     cyanrip_frames_to_duration(t->start_lsn_sig - t->pregap_lsn, ...)
        #     cyanrip_log(ctx, 0, "    Pregap LSN:  %i (duration: %s)\n",
        #                 t->pregap_lsn, pregap_duration);
        #
        # The number on the row is `pregap_lsn` — where INDEX 00 *begins* — while
        # `Start LSN:` is `start_lsn_sig`, the very variable cyanrip subtracts
        # from. Storing the row's number as a length was an 89x over-claim on a
        # real disc: track 2 of the reference pressing has INDEX 00 at LSN 14327
        # and starts at 14487, a 160-sector (2.13 s) gap, which was archived as
        # 3 m 11 s (audit, 2026-07-31).
        #
        # Subtraction rather than the `(duration: …)` suffix on purpose: that
        # suffix's fractional field is CD frames in some cyanrip formatters and
        # hundredths in others, and we have no reference log that pins which —
        # so parsing it would trade a known-correct computation for a guess.
        #
        # Both operands are required. A log that prints a pregap LSN without a
        # Start LSN leaves the length None ("not reported"), never 0 ("measured
        # none") — absent must stay absent.
        #
        # A ripper that STATES the length outright wins over our subtraction.
        # `Pregap length: N frames` (fork-only) is the only field that can
        # express track 1, whose gap is the 150-frame lead-in PLUS any declared
        # gap: the fork's reference disc reads `Pregap LSN: 0` / `Start LSN: 150`
        # / `Pregap length: 300`, and its `Gaps:` block confirms a 150-frame TOC
        # pre-gap — 150 + 150. Subtracting gets 150 there, and is simply wrong.
        # Deriving remains the path for stock cyanrip, which states nothing.
        #
        # This branch was briefly REMOVED on 2026-08-02 and restored the same
        # day. The fork's handshake §H2 argued EAC's row is the TOC component
        # alone, so 300 would be un-EAC-comparable; I accepted it from memory,
        # having recalled "EAC reports no pre-gap for track 1". Then I opened
        # the committed baseline. EAC's log prints
        #
        #     Track  1 ... Pre-gap length  0:00:02.00
        #
        # 2.00 s == 150 frames == the lead-in, on a disc whose TOC declares no
        # track-1 gap. So EAC's track-1 row IS lead-in + declared gap, i.e.
        # exactly the fork's stated figure; on the fork's fixture EAC would
        # print 0:00:04.00. (That last figure is inferred from the sectors, not
        # read from an EAC log: our one EAC log has no span before track 1, so
        # it measures the lead-in arm alone. Their round 32 lap 3 S10.) The earlier "9 of 14, track 1 not among them" was
        # counting `INDEX 00` lines in the CUE, where track 1 cannot have one
        # (there is no addressable sector before LSN 0) — a different artifact
        # answering a different question. The log says 10 of 14, track 1
        # included. `tests/test_eac_pregap_convention.py` now derives the whole
        # convention from those two committed files so this cannot flip a third
        # time on anyone's recollection.
        if current.pregap_length_frames is not None:
            current.pregap_sectors = current.pregap_length_frames
        elif current.pregap_undecided_frames is not None:
            current.pregap_sectors = None  # a range is not a length (`.29` S8)
        elif current.pregap_start_lsn is not None:
            if current.start_sector is None:
                current.pregap_sectors = None
            else:
                length = current.start_sector - current.pregap_start_lsn
                # A non-positive result cannot be a gap. It happens for real on
                # track 1, where cyanrip reports `Pregap LSN: 0` against
                # `Start LSN: 0`: the Red Book lead-in physically occupies LSN
                # -150..-1, so LSN 0 cannot express it and the ripper has told us
                # nothing machine-readable about the length. We record "not
                # reported" rather than inventing the 150-sector constant — the
                # log is a record of what the ripper measured (audit, 2026-07-31).
                current.pregap_sectors = length if length > 0 else None
        status = current.status
        if current.data_awaiting_outcome:
            # `Track N is data:` and no outcome line. Skipped on every build
            # before `.23`; on `.23` and later, a copy that did not finish. The
            # block itself is the only witness of which, so it is asked: any row
            # only the data ripper prints means a copy was attempted.
            attempted = bool(
                current.data_copy_evidence
                or current.data_crc32
                or current.data_sector_edc
                or current.filename
            )
            if attempted:
                status = DATA_TRACK_COPY_NOT_COMPLETED
            else:
                undecided_data_tracks.add(current.number)
        other_reads, other_reads_not_kept = current.other_reads.result()
        disc.tracks.append(
            TrackResult(
                number=current.number,
                pregap_state=current.pregap_state,
                pregap_unknown_reason=current.pregap_unknown_reason,
                pregap_length_frames=current.pregap_length_frames,
                pregap_source=current.pregap_source,
                pregap_search_frames=current.pregap_search_frames,
                pregap_search=current.pregap_search,
                pregap_reread=current.pregap_reread,
                pregap_undecided_frames=current.pregap_undecided_frames,
                filtered=current.filtered,
                ripper_cover_art=current.ripper_cover_art,
                filename=current.filename,
                pre_emphasis=current.pre_emphasis,
                copy_crc=current.copy_crc,
                status=status,
                accuraterip_v1=current.accuraterip_v1,
                accuraterip_v2=current.accuraterip_v2,
                accuraterip_offset=current.accuraterip_offset,
                accuraterip_lookup=current.accuraterip_lookup,
                paranoia_counts=dict(current.paranoia_counts),
                paranoia_scope=current.paranoia_scope,
                rip_count=current.rip_count,
                secure_rerip_converged=current.secure_rerip_converged,
                secure_rerip_agreement=current.secure_rerip_agreement,
                secure_rerip_kept_read=current.secure_rerip_kept_read,
                secure_rerip_limit_stop=current.secure_rerip_limit_stop,
                secure_rerip_ar_overrule=current.secure_rerip_ar_overrule,
                start_sector=current.start_sector,
                read_start_sector=current.read_start_sector,
                end_sector=current.end_sector,
                pregap_sectors=current.pregap_sectors,
                pregap_start_lsn=current.pregap_start_lsn,
                replaygain=dict(current.replaygain),
                # None for every track of a cyanrip 0.9.3 log except
                # `appended_silence_frames` on a track that ends in padding.
                peak_level=current.peak_level,
                extraction_speed=current.extraction_speed,
                extraction_elapsed_seconds=current.extraction_elapsed_seconds,
                kept_read_began=current.kept_read_began,
                kept_read_began_state=current.kept_read_began_state,
                pregap_peak=current.pregap_peak,
                other_reads=other_reads,
                other_reads_not_kept=other_reads_not_kept,
                appended_silence_frames=current.appended_silence_frames,
                appended_silence_samples=current.appended_silence_samples,
                prepended_silence_frames=current.prepended_silence_frames,
                prepended_silence_samples=current.prepended_silence_samples,
                data_crc32=current.data_crc32,
                data_sector_edc=current.data_sector_edc,
                disc_isrc=current.disc_isrc,
                disc_isrc_state=current.disc_isrc_state,
                disc_isrc_reason=current.disc_isrc_reason,
                beyond_disc_frames_refused=current.beyond_disc_frames_refused,
                beyond_disc_frames=current.beyond_disc_frames,
                session_gap=current.session_gap,
                filled_in=current.filled_in,
            )
        )
        current = None

    for line in _fold_continuations(_whole_lines(text)):
        # Offered to the diagnostic matcher BEFORE any rule, and never consumed:
        # a line can be both a fact a rule reads and a diagnostic, and recording
        # it here changes nothing about how the rest of the loop parses it.
        if is_ripper_error_line(line):
            error_total += 1
            kept = bounded_chars(
                line.rstrip(),
                head=_ERROR_LINE_CHARS // 2,
                tail=_ERROR_LINE_CHARS // 2,
            )
            if len(error_head) < _ERROR_LINE_KEEP:
                error_head.append(kept)
            else:
                error_tail.append(kept)
        # Are we inside a track block? Read once per line, for the rows that only
        # count in the disc-level report. Nothing between here and the last table
        # dispatch can change it without also skipping to the next line, so a
        # single snapshot is honest.
        in_track = current is not None
        disc.echo_guard.note_line(line, in_track=in_track)  # before any rule
        detail.see(line)

        # Disc-level rows the old if-chain tested BEFORE the "Gaps:" block.
        if _apply_line_rules(_RULES_BEFORE_GAPS, line, disc, in_track=in_track):
            continue

        # cyanrip's "Gaps:" section is a header plus one or MORE indented lines.
        # Stock 0.9.3 prints exactly one ("None signalled"); the maintainer's fork
        # enumerates a line per track ("0 frame pregap in track 1, unmerged"), and
        # a one-line lookahead silently kept only the first of those — discarding
        # the gap report for every track but one (audit, 2026-07-31). Collected
        # until the first blank or non-indented line, the same shape as the
        # "Paranoia status counts:" block.
        if expect_gaps:
            if current is None and _GAPS_VALUE.match(line):
                match = _GAPS_VALUE.match(line)
                assert match is not None  # noqa: S101 — narrows for mypy; the same match succeeded on the line above
                gap_lines.append(match.group("value"))
                continue
            # Anything not an indented value ends the block; fall through so the
            # line is still offered to every rule below it.
            expect_gaps = False
            # Joined for the single-string field every consumer already reads. A
            # one-line 0.9.3 block therefore still yields exactly "None signalled".
            disc.gap_detection = "; ".join(gap_lines)

        if _GAPS_HEADER.match(line) and current is None:
            expect_gaps = True
            gap_lines = []
            continue

        # `.28`'s two disc-level blocks and `.40`'s one (`cyanrip_disc_blocks`).
        if disc_block == "searches" and (
            searched := _blocks.parse_pregap_search_line(line)
        ):
            disc.pregap_searches.append(searched)
            continue
        if disc_block == "rereads" and (
            reread_row := _blocks.parse_pregap_reread_line(line)
        ):
            disc.pregap_rereads.append(reread_row)
            continue
        if disc_block == "shortened" and (
            shortened := _blocks.parse_shortened_name_line(line)
        ):
            disc.names_shortened.append(shortened)
            continue
        disc_block = None
        if current is None and _blocks.PREGAP_SEARCHES_HEADER.match(line):
            disc_block = "searches"
            continue
        if current is None and _blocks.PREGAP_REREADS_HEADER.match(line):
            disc_block = "rereads"
            continue
        if current is None and _blocks.NAMES_SHORTENED_HEADER.match(line):
            disc_block = "shortened"
            continue

        # Disc-level rows the old if-chain tested AFTER the "Gaps:" block.
        if _apply_line_rules(_RULES_AFTER_GAPS, line, disc, in_track=in_track):
            continue

        # The Paranoia status counts block: a header then indented "KEY: N"
        # lines. Stay in the block only while lines keep matching, so a later
        # finish line (e.g. "Ripping errors:") cleanly ends it.
        if _PARANOIA_HEADER.match(line):
            in_paranoia = True
            continue
        if in_paranoia:
            match = _PARANOIA_LINE.match(line)
            if match:
                disc.paranoia_counts[match.group("key")] = (
                    int_or_none(
                        match.group("count"),
                        field=f"cyanrip paranoia count {match.group('key')}",
                    )
                    or 0
                )
                continue
            in_paranoia = False  # block ended; fall through to other handlers

        # The album-loudness summary comes after the last track. Flush it so its
        # I:/LRA:/Peak: lines are captured album-wide, not misattributed to the
        # final track (whose own summary looks identical).
        if _ALBUM_LOUDNESS_HEADER.match(line):
            flush()
            in_album_loudness = True
            # Defensive: a track whose "Sample peak:" header had no value line must
            # not let the ALBUM's true peak be recorded as a sample peak.
            pending_peak_kind = ""
            continue
        if in_album_loudness:
            # The block has sub-headers ("Integrated loudness:", "Loudness
            # range:", "True peak:") and blank lines between the value lines, so
            # we DON'T end the block on a non-match — we just capture the I:/LRA:/
            # Peak: values wherever they appear. Nothing after this block carries
            # those lines, so leaving the flag on is safe; the finish handlers
            # below (Tracks ripped…, Paranoia, Log FUN512) still run normally.
            #
            # THE FALLBACK SOURCE, and every write below goes through
            # `record_album_loudness(..., stable=False)` so it can only fill a key
            # the fork's own `Album …` rows have not already claimed. This block's
            # wording is libavfilter's and the fork's P3 disclaims it; it stays
            # because the deployed stock 0.9.3 and every fork build before round 8
            # print this and nothing else — two committed logs prove it. See the
            # `_ALBUM_INTEGRATED_LOUDNESS` block for the measured range and the
            # full precedence argument.
            m_i = _LOUDNESS_I.match(line)
            if m_i:
                disc.record_album_loudness(
                    "integrated_lufs", m_i.group("v"), stable=False
                )
                continue
            m_lra = _LOUDNESS_LRA.match(line)
            if m_lra:
                disc.record_album_loudness("lra_lu", m_lra.group("v"), stable=False)
                continue
            m_pk = _LOUDNESS_PEAK.match(line)
            if m_pk:
                # cyanrip 0.9.3 prints only the TRUE peak here, so the key is
                # unchanged unless a fork's "Sample peak:" header armed the flag —
                # in which case recording it as `true_peak_dbfs` would quietly
                # replace one loudness quantity with a different one.
                key = (
                    "sample_peak_dbfs"
                    if pending_peak_kind == "sample"
                    else "true_peak_dbfs"
                )
                disc.record_album_loudness(key, m_pk.group("v"), stable=False)
                pending_peak_kind = ""
                continue

        # Which peak the next "Peak:" value line reports (FORK-ONLY for "Sample";
        # "True" is cyanrip 0.9.3's own sub-header and its only job here is to
        # DISARM sample capture). Handled once, outside both the album block and
        # the per-track block, because the state is the same state for both.
        peak_kind = _PEAK_KIND_HEADER.match(line)
        if peak_kind:
            pending_peak_kind = peak_kind.group("kind").casefold()
            continue

        # cyanrip's own log signature — the last line of a complete log.
        if _apply_line_rules(_RULES_BEFORE_TRACKS, line, disc, in_track=in_track):
            continue

        # Secure re-read verdict for the NEXT track — buffer it (see above).
        # Checked at ANY indentation, because cyanrip emits these from the repeat
        # loop that runs before the track opener regardless of how the string is
        # formatted. The fork indents them; stock does not; both mean the same
        # thing about the same track. Which WAY it went is decided by
        # `secure_rerip_verdict_converged` — the one home of the "a zero
        # numerator is not convergence" rule, which `rip_worker` asks too.
        verdict = secure_rerip_verdict_converged(line)
        if verdict is not None:
            pending_converged = verdict
            pending_agreement = secure_rerip_limit_agreement(line, pending_progress)
            pending_kept = secure_rerip_limit_kept_read(line)
            pending_stop = secure_rerip_limit_stop(line)
            pending_overrule = secure_rerip_ar_overrule(line)
            pending_progress = []
            continue
        # A progress line from the same repeat loop, buffered for the same track.
        # It never decides the verdict; it only counts how many reads agreed.
        progress = secure_rerip_progress(line)
        if progress is not None:
            pending_progress.append(progress)
            continue

        # `.39`: a track the person stopped before any whole read finished. It
        # opens no block and has no verdict; the reads its loop buffered (a `-Z`
        # read stopped midway prints none) describe no track.
        stopped = track_not_read_whole(line)
        if stopped is not None:
            if stopped not in disc.tracks_not_read_whole:
                disc.tracks_not_read_whole.append(stopped)
            pending_converged = None
            pending_agreement = None
            pending_kept = None
            pending_stop = None
            pending_overrule = None
            pending_progress = []
            continue

        match = _TRACK_START.match(line)
        if match:
            what = match.group("what")
            number = (
                int_or_none(match.group("number"), field="cyanrip track number") or 0
            )
            if (
                current is not None
                and current.data_awaiting_outcome
                and not what.startswith("is data")
                and number == current.number
            ):
                # A read outcome naming the data track whose block is open: that
                # track's outcome in `read` wording, not a second track with the
                # same number (see `_DATA_TRACK_OUTCOME`).
                current.status = (
                    DATA_TRACK_COPIED
                    if read_reported_no_error(what)
                    else DATA_TRACK_COPIED_WITH_ERRORS
                )
                current.data_awaiting_outcome = False
                continue
            flush()
            if what.startswith("is data"):
                # Provisionally skipped: true of `is data, skipping:` and of every
                # build before `.23`; the data track's outcome line, or the
                # evidence `flush()` looks for, revises it (`DATA_TRACK_STATUSES`).
                status = DATA_TRACK_SKIPPED
            elif read_reported_no_error(what):
                status = "ripped successfully"
            else:
                status = "ripped with errors"
            current = _TrackAcc(
                number=number,
                status=status,
                is_data=what.startswith("is data"),
                data_awaiting_outcome=what == "is data:",
                # The verdict buffered from this track's "Done; (…)" line above;
                # consumed so the next track starts fresh (None if -Z was off).
                secure_rerip_converged=pending_converged,
                secure_rerip_agreement=pending_agreement,
                secure_rerip_kept_read=pending_kept,
                secure_rerip_limit_stop=pending_stop,
                secure_rerip_ar_overrule=pending_overrule,
            )
            pending_converged = None
            pending_agreement = None
            pending_kept = None
            pending_stop = None
            pending_overrule = None
            # Progress lines with no verdict after them (a cancelled re-read stops
            # without one) describe nothing this track can claim.
            pending_progress = []
            expect_filename = False
            # A new track's peaks are its own: a dangling header from the previous
            # block must not decide what this track's first "Peak:" line means, and
            # a percentage on the PREVIOUS track must not suppress this track's
            # dBFS reading.
            pending_peak_kind = ""
            peak_from_percentage = False
            continue

        # A data track's own outcome (`+platterpus.23`), filed on the data track
        # whose block is open. Anywhere else it describes no block we hold, so it
        # is recognised and left unattributed rather than guessed onto a track.
        match = _DATA_TRACK_OUTCOME.match(line)
        if match:
            outcome_of = int_or_none(match.group("number"), field="cyanrip data track")
            if current is not None and current.is_data and outcome_of == current.number:
                current.status = (
                    DATA_TRACK_COPIED
                    if read_reported_no_error(match.group("what"))
                    else DATA_TRACK_COPIED_WITH_ERRORS
                )
                current.data_awaiting_outcome = False
            else:
                log.debug(
                    "cyanrip log: data track outcome %r outside that track's block",
                    diagnostics.bounded_chars(line, head=60, tail=60),
                )
            continue

        # The data ripper's per-sector diagnostics: evidence a copy was attempted.
        if _DATA_COPY_DIAGNOSTIC.match(line):
            if current is not None and current.is_data:
                current.data_copy_evidence = True
            continue

        if current is not None:
            # The echo latch (`_TRACK_ECHO_HEADER`). The header itself is only a
            # marker; the rows inside the echo (ReplayGain among them) are still
            # read below. Only a verdict-shaped row after it is set aside, and
            # counted, so the drop is never silent.
            if _TRACK_ECHO_HEADER.match(line):
                current.echo_reached = True
                continue
            if current.echo_reached and _is_track_verdict_row(line):
                echoed_verdict_rows += 1
                continue

            # A data track's CRC32 and EDC rows. Read only inside a data track's
            # block: the CRC32 of a data track is not an audio CRC, and filing it
            # anywhere else would hand it to a track it does not describe.
            if current.is_data:
                match = _DATA_CRC32.match(line)
                if match:
                    current.data_crc32 = match.group("crc").upper()
                    continue
                match = _DATA_SECTOR_EDC.match(line)
                if match:
                    current.data_sector_edc = match.group("value")
                    continue

            # The filename follows the "File(s):" header on the next indented
            # line — capture it so the per-track `filename` isn't null.
            if expect_filename:
                if line.strip():
                    # The file has the character; from `.43` the log can have its code.
                    current.filename = inbound_text.ripper_name(line.strip())
                    expect_filename = False
                continue
            if _FILES_HEADER.match(line):
                expect_filename = True
                continue

            match = _REPLAYGAIN.match(line)
            if match:
                current.replaygain[match.group("key")] = match.group("val")
                continue

            match = _START_LSN.match(line)
            if match:
                current.start_sector = int_or_none(
                    match.group("value"), field="cyanrip Start LSN"
                )
                read = match.group("read")
                current.read_start_sector = (
                    None
                    if read is None
                    else int_or_none(read, field="cyanrip read start")
                )
                continue

            match = _END_LSN.match(line)
            if match:
                current.end_sector = int_or_none(
                    match.group("value"), field="cyanrip End LSN"
                )
                continue

            match = _PREGAP_LSN.match(line)
            if match:
                raw = match.group("value")
                if raw == "none":
                    # "none" is a real answer (no pre-gap), recorded as a measured
                    # 0 length rather than None so "measured: none" stays
                    # distinguishable from "not reported".
                    current.pregap_sectors = 0
                    current.pregap_state = "none"
                elif raw == "unknown":
                    # The ripper TRIED and could not tell. Deliberately leaves
                    # `pregap_sectors` as None rather than 0: a 0 here would be
                    # read downstream as "measured, no gap", which is the false
                    # claim this branch exists to prevent.
                    current.pregap_state = "unknown"
                    current.pregap_unknown_reason = match.group("reason") or ""
                else:
                    current.pregap_state = "known"
                    # An ABSOLUTE LSN, never a length. It is stored raw and the
                    # length is derived in `flush()`, once `Start LSN:` (printed
                    # two rows later) is also known.
                    current.pregap_start_lsn = int_or_none(
                        raw, field="cyanrip Pregap LSN"
                    )
                continue

            match = _PREGAP_LENGTH.match(line)
            if match:
                current.pregap_length_frames = int_or_none(
                    match.group("frames"), field="cyanrip Pregap length"
                )
                continue
            # `.29`: `A or B frames (undecided)` is a range, never A: the pre-gap
            # stays not determined, both bounds kept (`ripper_track_notes`).
            match = _notes.PREGAP_LENGTH_UNDECIDED.match(line)
            if match:
                pair = _notes.read_undecided(match)
                if pair is not None:
                    current.pregap_undecided_frames = pair
                    current.pregap_length_frames = None
                    current.pregap_state = "unknown"
                    current.pregap_unknown_reason = (
                        current.pregap_unknown_reason or "undecided"
                    )
                continue
            # `.29`: which filters changed the audio, after the `Accurip` rows.
            match = _notes.FILTERED_LINE.match(line)
            if match:
                current.filtered = _notes.read_filtered(match.group("value"))
                continue
            # `.29`: what the ripper says the file holds; the later line wins.
            match = _notes.EMBEDDED_COVER_ART_LINE.match(line)
            if match:
                current.ripper_cover_art = _notes.read_cover_art(match.group("value"))
                continue

            # `.26`'s two-search form FIRST: the general row below would take
            # its whole value as a source name.
            match = _PREGAP_SOURCE_TWO_SEARCHES.match(line)
            if match:
                # The provenance before the counts, closed: the plain form gives
                # `PREGAP_SOURCE_SUB_CHANNEL`; `.38`'s re-read form keeps its
                # clause, as its one-search line does whole.
                current.pregap_source = match.group("provenance") + ")"
                current.pregap_search_frames = _pregap_search_pair(match)
                continue

            match = _PREGAP_SOURCE.match(line)
            if match:
                current.pregap_source = match.group("source")
                continue

            # `.27`'s record of the sub-channel search. A wording we do not read is
            # kept, bounded and screened, as `unrecognised`, and logged; no count
            # is invented for it (`pregap_search.py`). One line per track; were
            # there two, the later is the one kept, as for every other row.
            match = _PREGAP_SEARCH.match(line)
            if match:
                search = pregap_search.read_search(match.group("value"))
                current.pregap_search = search
                if search.unrecognised:
                    log.warning(
                        "cyanrip log: track %s: unrecognised Pregap search: %r",
                        current.number,
                        diagnostics.bounded_chars(
                            match.group("value"),
                            head=_UNRECOGNISED_VALUE_HEAD,
                            tail=_UNRECOGNISED_VALUE_TAIL,
                        ),
                    )
                continue

            # `.38`'s raw P-W re-read of the one sector the formatted-Q search
            # left undecided (the fork's round 45 lap 9 S9,
            # `cyanrip@6366c078:src/cyanrip_log.c:768-783`). Read and kept the
            # same way as `Pregap search:` above: a wording we do not know is
            # kept, bounded and screened, as `unrecognised`, and logged; no
            # count is invented for it (`pregap_reread.py`). Before `.38` this
            # line fell into the skimmed residue unread. From `.40` it may end
            # `decided it from N failed reads, …`, and the disc-level `Pregap
            # re-reads:` block above carries the same record for every track.
            match = pregap_reread.LINE.match(line)
            if match:
                reread = pregap_reread.read_reread(match.group("value"))
                current.pregap_reread = reread
                if reread.unrecognised:
                    log.warning(
                        "cyanrip log: track %s: unrecognised Pregap re-read: %r",
                        current.number,
                        diagnostics.bounded_chars(
                            match.group("value"),
                            head=_UNRECOGNISED_VALUE_HEAD,
                            tail=_UNRECOGNISED_VALUE_TAIL,
                        ),
                    )
                continue

            # "Appended:    2 frames of silence" — cyanrip 0.9.3 DOES print this,
            # in the same Properties block as the LSNs above, on a track whose
            # final frames were padded instead of read. Parsed since 2026-07-31;
            # surfaced by eac_log_export's status report, because it is a statement
            # about the archived audio's fidelity, not a rip *setting*.
            match = _APPENDED_SILENCE.match(line)
            if match:
                (
                    current.appended_silence_frames,
                    current.appended_silence_samples,
                ) = _edge_silence(match)
                continue

            match = _PREPENDED_SILENCE.match(line)
            if match:
                (
                    current.prepended_silence_frames,
                    current.prepended_silence_samples,
                ) = _edge_silence(match)
                continue

            # `.35`: "Session gap: not determined (...)" under `End LSN:`, the
            # CD-Extra cut made by assumption (`session_gap.py`). An unread
            # wording is kept as `unrecognised` and logged; never a raise.
            match = _session_gap.SESSION_GAP_LINE.match(line)
            if match:
                current.session_gap = _session_gap.read_session_gap(
                    match.group("value")
                )
                if current.session_gap.state == _session_gap.SESSION_GAP_UNRECOGNISED:
                    log.warning(
                        "cyanrip log: track %s: unrecognised Session gap: %r",
                        current.number,
                        current.session_gap.text,
                    )
                continue

            # "Beyond disc: 2 of 2 frames refused (written as silence)" — `.24`
            # under `-O`, beside `Appended:` in the same block. Recorded as a PAIR
            # or not at all: N refused means nothing without the M it is out of,
            # and N above M is a line we cannot have read right, so it is logged
            # and left unstated rather than recorded as a fact.
            match = _BEYOND_DISC.match(line)
            if match:
                refused = int_or_none(
                    match.group("refused"), field="cyanrip beyond-disc refused"
                )
                tried = int_or_none(
                    match.group("frames"), field="cyanrip beyond-disc frames"
                )
                if refused is not None and tried is not None and refused <= tried:
                    current.beyond_disc_frames_refused = refused
                    current.beyond_disc_frames = tried
                else:
                    log.warning(
                        "cyanrip log: track %s's Beyond disc line does not hold "
                        "together (%r); left unstated",
                        current.number,
                        diagnostics.bounded_chars(line, head=100, tail=100),
                    )
                continue

            # "Filled in:   10 frames read without paranoia: ..." — `.43`, the last
            # row of the same block. Kept whole or not at all, as the pair above.
            if _filled_in.FILLED_IN_LINE.match(line):
                current.filled_in = _filled_in.read_filled_in(line)
                if current.filled_in is None:
                    log.warning(
                        "cyanrip log: track %s's Filled in line does not hold "
                        "together (%r); left unstated",
                        current.number,
                        diagnostics.bounded_chars(line, head=100, tail=100),
                    )
                continue

            # --- the FORK-ONLY per-track rows ------------------------------------
            # Not one of these patterns matches a line in a cyanrip 0.9.3 log
            # (proved against the committed real logs), so every `if` below is dead
            # code today and every field stays None. That is the
            # forward-compatibility contract, not an oversight.

            # The SAMPLE peak, inline form — either label:
            #   "Sample peak:  -0.5 dBFS"   (the shape §2.1 proposed)
            #   "Peak level:   99.7%"       (what the fork actually prints)
            #
            # The fork's own `Peak level:` row is PREFERRED over the dBFS
            # sub-header below, and a flag records that so the sub-header cannot
            # overwrite it. Three reasons, all about accuracy rather than taste:
            # it is already EAC's unit and precision so nothing is re-derived; it
            # is pre-rounding, whereas converting a 1-decimal dBFS print fabricates
            # "exactly 100.0 %" for anything peaking 99.43–100 %; and the fork gates
            # it behind `t->computed_crcs`, so unlike the FFmpeg-printed sub-header
            # it cannot appear when no audio was decoded (their `-I` bug).
            match = _SAMPLE_PEAK.match(line)
            if match:
                current.peak_level = _sample_peak_fraction(
                    match.group("value"), match.group("unit")
                )
                if match.group("unit") == "%":
                    peak_from_percentage = True
                continue

            # The SAMPLE peak, header form: a "Peak:" value line, but ONLY when a
            # "Sample peak:" header armed it. Without that guard this would capture
            # cyanrip's existing TRUE peak — a different quantity that exceeds full
            # scale on all fourteen reference tracks — and print it as EAC's
            # percentage-of-full-scale `Peak level`.
            match = _LOUDNESS_PEAK.match(line)
            if match and pending_peak_kind == "sample":
                if peak_from_percentage:
                    # A direct percentage already gave us the value at EAC's own
                    # precision. Log rather than silently prefer one, because two
                    # peak statements per track that disagree is a contract problem
                    # worth seeing (validate-dependency-output rule).
                    derived = _sample_peak_fraction(match.group("v"), "dBFS")
                    if (
                        derived is not None
                        and current.peak_level is not None
                        and (abs(derived - current.peak_level) > 0.005)
                    ):
                        log.warning(
                            "track %s reports two different sample peaks: %.4f from "
                            "the percentage row and %.4f from the dBFS sub-header — "
                            "keeping the percentage",
                            current.number,
                            current.peak_level,
                            derived,
                        )
                else:
                    current.peak_level = _sample_peak_fraction(match.group("v"), "dBFS")
                pending_peak_kind = ""
                continue

            # The per-track read speed, as a multiple of 1x — EAC's own unit.
            match = _TRACK_SPEED.match(line)
            if match:
                current.extraction_speed = _float_or_none(match.group("value"))
                continue

            # The per-track elapsed wall-clock, in the one shape cyanrip writes it
            # (`Elapsed:  214.24 s`). Recorded as seconds; deliberately NOT
            # converted into a speed multiple (see eac_log_export._track_block for
            # why deriving one would be a guess about what the interval includes).
            # A clock-form arm used to sit above this one and read a shape no build
            # has ever emitted — see the pattern block for the measurements that
            # retired it on 2026-08-21.
            match = _TRACK_ELAPSED_SECONDS.match(line)
            if match:
                current.extraction_elapsed_seconds = _float_or_none(match.group("s"))
                continue

            # When the kept read began (`.27`). Read as an instant or not at all:
            # a value we cannot read is recorded as `unrecognised` and logged,
            # never reported as a time we guessed (`kept_read.py`).
            match = _KEPT_READ_BEGAN.match(line)
            if match:
                state, instant = kept_read.instant_state(match.group("value"))
                current.kept_read_began_state = state
                current.kept_read_began = instant
                if state != kept_read.READ:
                    log.warning(
                        "cyanrip log: track %s: unrecognised Kept read began: %r",
                        current.number,
                        diagnostics.bounded_chars(
                            match.group("value"),
                            head=_UNRECOGNISED_VALUE_HEAD,
                            tail=_UNRECOGNISED_VALUE_TAIL,
                        ),
                    )
                continue

            # `.30`: a `-Z` read that was not kept, one line each, in the order
            # first read. A wording we do not read is kept as `unrecognised` and
            # logged, never half read (`other_reads.py`).
            match = _other.OTHER_READ_LINE.match(line)
            if match:
                other = _other.read_other_read(match.group("value"))
                current.other_reads.add(other)
                if other.state != _other.READ or other.where == _other.UNRECOGNISED:
                    log.warning(
                        "cyanrip log: track %s: unrecognised Other read: %r",
                        current.number,
                        other.text,
                    )
                continue

            # The -Z convergence verdict as a durable, LABELLED per-track row —
            # the only in-block form. A `Done; (…)` line is never read here, at any
            # indentation: cyanrip emits it from the pre-opener repeat loop, so it
            # is buffered for the NEXT track further up. An in-block arm for it
            # used to exist and was reachable ONLY as the misattribution, because
            # no cyanrip has ever written a `Done;` inside a track block.
            match = _TRACK_SECURE_VERDICT.match(line)
            if match:
                verdict = _parse_secure_verdict(match.group("text"))
                # Only a recognised verdict is recorded. "not attempted" and an
                # unfamiliar wording both mean "no verdict here", and neither may
                # ERASE one already measured — including the GUI's own auto-fix
                # verdict, which overrides this field afterwards
                # (`ui/main_window_rip._merge_shipped_track`) and must stay the
                # last word.
                if verdict is not None:
                    current.secure_rerip_converged = verdict
                # `.31`'s row for a track AccurateRip ended: read as not
                # converged above (`overruled`), joined to the buffered early end.
                row_overrule = _ar_overrule.row_overrule(match.group("text"))
                if row_overrule is not None:
                    current.secure_rerip_ar_overrule = _ar_overrule.combined(
                        current.secure_rerip_ar_overrule, row_overrule
                    )
                # Which limit stopped it, from the row's own parenthetical (the
                # fork's proposed `(time limit of 600 s reached)` beside `(repeat
                # limit hit)`). The row wins over the buffered `Done;` line, as
                # its verdict does; a converged row clears it, since a limit only
                # describes reads that did not converge; a row naming no limit
                # leaves the buffered one alone.
                if verdict is True:
                    current.secure_rerip_limit_stop = None
                else:
                    stop = secure_rerip_limit_stop(line)
                    if stop is not None:
                        current.secure_rerip_limit_stop = reread_limit.combined(
                            current.secure_rerip_limit_stop, stop
                        )
                continue

            # The proposed `Pregap sample peak:` row (TASKS R227), track 1's.
            pregap = _pregap_peak.read_line(line)
            if pregap is not None:
                current.pregap_peak = pregap
                continue

            preemphasis = preemphasis_text(line)
            if preemphasis is not None:
                current.pre_emphasis = not preemphasis.startswith("none")
                continue

            match = _DISC_ISRC.match(line)
            if match:
                # `code` when the disc gave one; otherwise the ripper's own word
                # (`none`/`unknown`) and reason, kept apart, never guessed between.
                if match.group("code"):
                    current.disc_isrc = match.group("code")
                    current.disc_isrc_state = "code"
                elif match.group("unused"):
                    # The disc gave a code and the ripper did not use it, for
                    # the reason it states (`.25`: not an ISO 3901 code).
                    current.disc_isrc = match.group("unused")
                    current.disc_isrc_state = "not_used"
                    current.disc_isrc_reason = match.group("unused_reason")
                else:
                    current.disc_isrc_state = match.group("state")
                    current.disc_isrc_reason = match.group("reason")
                continue

            match = _EAC_CRC.match(line)
            if match:
                current.copy_crc = match.group("crc").upper()
                rips = match.group("rips")
                if rips is not None:
                    current.rip_count = int_or_none(rips, field="cyanrip rip count")
                continue

            match = _ACCURIP_TRACK.match(line)
            if match:
                result_text = match.group("result") or ""
                conf_match = _ACCURIP_CONFIDENCE.search(result_text)
                version = (
                    int_or_none(match.group("version"), field="cyanrip Accurip version")
                    or 0
                )
                ar = AccurateRipResult(
                    version=version,
                    result=result_text,
                    confidence=int_or_none(
                        conf_match.group("value"),
                        field="cyanrip Accurip confidence",
                    )
                    if conf_match
                    else None,
                    local_crc=match.group("crc").upper(),
                )
                # The pattern only accepts v1/v2, so these two arms are the whole
                # space — spelled out rather than computed so the field names stay
                # greppable and type-checked.
                if version == 2:
                    current.accuraterip_v2 = ar
                else:
                    current.accuraterip_v1 = ar
                continue

            match = _TRACK_ACCURIP_STATUS.match(line)
            if match:
                current.accuraterip_lookup = match.group("status")
                continue

            # The per-track paranoia block. Handled HERE, inside the track branch,
            # because the disc-level handler further down is anchored at column 0
            # and would never see an indented header — which is exactly why these
            # went unread. `in_track_paranoia` ends the moment a line stops looking
            # like a count, so the block cannot swallow the rows after it.
            if _TRACK_PARANOIA_HEADER.match(line):
                in_track_paranoia = True
                continue
            if in_track_paranoia:
                # `Scope:` FIRST: it is a member of the block, not the end of it.
                match = _TRACK_PARANOIA_SCOPE.match(line)
                if match:
                    current.paranoia_scope = match.group("text")
                    continue
                match = _PARANOIA_LINE.match(line)
                if match:
                    current.paranoia_counts[match.group("key")] = (
                        int_or_none(
                            match.group("count"),
                            field=(
                                f"cyanrip track paranoia count {match.group('key')}"
                            ),
                        )
                        or 0
                    )
                    continue
                in_track_paranoia = False

            match = _ACCURIP_OFFSET.match(line)
            if match:
                result_text = match.group("result") or ""
                # From `.43` the line is there for every track, and says `not looked
                # up: ...` where the whole track was found. One of its two reasons
                # ends `at confidence 0`: the whole track's, and no answer about this
                # frame, so nothing is read from it.
                conf_match = (
                    None
                    if result_text.startswith("not looked up")
                    else _ACCURIP_CONFIDENCE.search(result_text)
                )
                # version=450 is a sentinel for "the frame-450 checksum" — it
                # isn't a real AccurateRip protocol version, just how cyanrip
                # labels this one-frame match (see `one_frame_match`).
                current.accuraterip_offset = AccurateRipResult(
                    version=450,
                    result=result_text,
                    confidence=int_or_none(
                        conf_match.group("value"),
                        field="cyanrip Accurip 450 confidence",
                    )
                    if conf_match
                    else None,
                    local_crc=match.group("crc").upper(),
                )
                continue

        # Disc-level rows the old if-chain tested AFTER the per-track block:
        # cyanrip's finish report.
        if _apply_line_rules(_RULES_AFTER_TRACKS, line, disc, in_track=in_track):
            continue

        # Nothing claimed this line. Indented lines are per-track detail we
        # deliberately skim (metadata, timings, sub-headers), but a line starting
        # in COLUMN 0 is one of cyanrip's structural rows — so an unlisted one
        # means upstream changed its output and we are quietly dropping a fact.
        # That is the exact failure mode every bug in this file had, so it is
        # counted onto the RipLog, which the report and an info diagnostic carry
        # (`unrecognised_output.py`, R405): a measurement, not a rip failure.
        # In a track's block a row we do not know is counted too: `TrackDetail`.
        if line and not line[0].isspace():
            if not _is_ignored_disc_line(line):
                unclaimed.note(line)
        elif in_track and detail.is_new_row(line):
            unclaimed.note(line)

    if expect_gaps and gap_lines:
        # EOF inside the block — a truncated log must not lose what it did say.
        disc.gap_detection = "; ".join(gap_lines)
    flush()
    # The one fact about a data track that arrives after its block: the footer
    # naming it as the track a read was in progress on. A `.23` copy cut off by a
    # signal prints no outcome and no row of its own, and without this it would
    # read as skipped, the claim an older build's log makes.
    point = interruption_point(disc.interrupted_at)
    if (
        point is not None
        and point.kind == INTERRUPTED_MID_READ
        and point.track in undecided_data_tracks
    ):
        disc.tracks = [
            replace(tr, status=DATA_TRACK_COPY_NOT_COMPLETED)
            if tr.number == point.track and tr.status == DATA_TRACK_SKIPPED
            else tr
            for tr in disc.tracks
        ]
    truncated, last_incomplete = _detect_truncation(text, disc.tracks)
    # A ONCE row seen twice is not determined (`cyanrip_echo_guard`), cleared
    # once every copy has been seen; driven by the table, so no row loses its
    # clearer.
    for rule in _ALL_LINE_RULES:
        if rule.name in disc.echo_guard.ambiguous and rule.clear is not None:
            rule.clear(disc)
    disc.echo_guard.report()
    if echoed_verdict_rows:
        # A warning, not debug: cyanrip never prints one of these after the echo,
        # so each is a value that carried a line break (the disc's CD-TEXT, or a
        # tag it filled in), and a reader of the log file should know.
        log.warning(
            "cyanrip log: %d verdict-shaped row(s) inside an echoed Metadata or "
            "CD-TEXT block were NOT read: a value cyanrip echoed carried a line "
            "break, so those rows are not cyanrip's own",
            echoed_verdict_rows,
        )
    if unclaimed.counted():
        log.debug(
            "cyanrip log: %d unrecognised top-level line(s); kept %d: %r",
            unclaimed.counted(),
            len(unclaimed.sample()),
            unclaimed.sample(),
        )
    # Apply the swap addendum last, over the finished track list: it is the only
    # statement in the file about which bytes actually shipped.
    tracks = disc.tracks
    if disc.shipped_crcs:
        tracks = [
            replace(tr, copy_crc=disc.shipped_crcs.get(tr.number, tr.copy_crc))
            for tr in tracks
        ]
    # Which tracks this cyanrip may have put out of place after a spot it could not
    # read (TASKS R528). HERE, because it is one track's counts judged against the
    # tracks before it in the same run, and one log is one run.
    if moved := _moved_track.in_doubt(
        tracks,
        disc.log_creator,
        stopped=disc.tracks_not_read_whole,
        disc_counts=disc.paranoia_counts,
    ):
        tracks = [
            replace(tr, place_in_doubt=True) if place in moved else tr
            for place, tr in enumerate(tracks)
        ]
    # The offset-variant tally is rendered HERE, not where the line was parsed,
    # because describing it truthfully needs the finished track list — see
    # `render_partially_accurate_summary` for why their denominator cannot be
    # paraphrased. Counted off the final `tracks`, after the addendum swap above.
    # A MATCH, not a row: cyanrip prints the checksum of frame 450 whatever came of
    # it, `(not found)` too (TASKS R506).
    offset_variant_tracks = sum(
        1 for tr in tracks if accuraterip_is_match(tr.accuraterip_offset)
    )
    partially_accurate_summary = render_partially_accurate_summary(
        disc.partially_accurate_reported,
        offset_variant_tracks,
        # The disc's own track count, not the log's (possibly cancelled) list.
        partial_summary_denominator(disc.rip_completed_total, len(tracks)),
    )
    return RipLog(
        log_creator=disc.log_creator,
        ripper_build=disc.ripper_build,
        creation_date=disc.creation_date,
        ripping_info=RippingInfo(
            drive=disc.drive,
            extraction_engine=disc.log_creator,
            read_offset_correction=disc.read_offset,
            overread_lead_out=disc.overread_lead_out,
            speed_changeable=disc.speed_changeable,
            speed_line=disc.speed_line,
            drive_speed_declared=disc.drive_speed_declared,
            drive_speed_low_x=disc.drive_speed_low_x,
            drive_speed_high_x=disc.drive_speed_high_x,
            album=disc.album,
            album_artist=disc.album_artist,
            c2_pointers=disc.c2_pointers,
            c2_declared=disc.c2_declared,
            c2_declared_reason=disc.c2_declared_reason,
            paranoia_level=disc.paranoia_level,
            overread_mode=disc.overread_mode,
            gap_detection=disc.gap_detection,
            output_formats=disc.output_formats,
            encoder=disc.encoder,
            read_libraries=disc.read_libraries,
            accurate_stream=disc.accurate_stream,
            accurate_stream_reason=disc.accurate_stream_reason,
            accurate_stream_measured=disc.accurate_stream_measured,
            recordable=disc.recordable,
            recordable_reason=disc.recordable_reason,
            reread_time_limit_seconds=disc.reread_time_limit_seconds,
            reread_time_limit_state=disc.reread_time_limit_state,
            reread_time_limit_text=disc.reread_time_limit_text,
            pregap_searches=tuple(disc.pregap_searches),
            pregap_rereads=tuple(disc.pregap_rereads),
            names_shortened=tuple(disc.names_shortened),
        ),
        tracks=tuple(tracks),
        accuraterip_summary=disc.accuraterip_summary,
        health_status=disc.health_status,
        ripping_errors=disc.ripping_errors,
        ripping_errors_paranoia_skips=disc.ripping_errors_paranoia_skips,
        ripping_error_parts=disc.ripping_error_parts,
        encoder_failed_tracks=disc.encoder_failed_tracks,
        partially_accurate_summary=partially_accurate_summary,
        partially_accurate_reported=disc.partially_accurate_reported,
        # Only meaningful beside the ripper's tally, which counts the same population.
        partially_accurate_logged=(
            offset_variant_tracks if disc.partially_accurate_reported else None
        ),
        disc_duration=disc.disc_duration,
        invoked_as=disc.invoked_as,
        handshake_note=disc.handshake_note,
        consumer=disc.consumer,
        rip_completed=disc.rip_completed,
        interrupted_at=disc.interrupted_at,
        tracks_to_rip=disc.tracks_to_rip,
        tracks_to_rip_numbers=disc.tracks_to_rip_numbers,
        rip_completed_tracks=disc.rip_completed_tracks,
        rip_completed_total=disc.rip_completed_total,
        rip_completed_reason=disc.rip_completed_reason,
        tracks_not_read_whole=tuple(disc.tracks_not_read_whole),
        read_stalls=disc.read_stalls,
        read_stalls_count=disc.read_stalls_count,
        paranoia_counts=disc.paranoia_counts,
        album_loudness=disc.album_loudness,
        album_loudness_unknown=disc.album_loudness_unknown,
        log_checksum=disc.log_checksum,
        disc_id=disc.disc_id,
        cddb_id=disc.cddb_id,
        disc_mcn=disc.disc_mcn,
        output_folders=tuple(disc.output_folders),
        tray_lock=disc.tray_lock,
        lock_at_exit=disc.lock_at_exit,
        speed_at_exit=disc.speed_at_exit,
        final_tags=disc.final_tags,
        media_change=disc.media_change,
        naming_scheme_warnings=tuple(disc.naming_scheme_warnings),
        accuraterip_disc_id=disc.accuraterip_disc_id,
        accuraterip_disc_status=disc.accuraterip_disc_status,
        release_id=disc.release_id,
        log_truncated=truncated,
        last_track_incomplete=last_incomplete,
        ripper_error_lines=(*error_head, *error_tail),
        ripper_error_lines_total=error_total,
        not_written_whole=disc.not_written_whole.paths(),
        not_written_whole_total=disc.not_written_whole.total,
        emptied_for_room=tuple(disc.not_written_whole.emptied),
        secure_rereads=disc.secure_rereads,
        unrecognised_lines=unclaimed.sample(),
        unrecognised_lines_total=unclaimed.counted(),
    )
