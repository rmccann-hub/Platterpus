"""TOML config persistence for the GUI.

Reads `~/.config/platterpus/config.toml` via stdlib `tomllib`; writes
via the `tomli-w` package (stdlib is read-only). Uses a typed dataclass
so callers see attribute access (`cfg.output_dir`) instead of dict
lookups, and so the schema lives in one place.

- The first `load()` call creates the file with defaults if missing.
- `save()` writes atomically AND durably (temp + fsync + rename + dir fsync,
  via `atomic_write`) so neither a crash nor a power loss can corrupt or
  truncate the user's settings.
- Unknown keys from a NEWER binary are ignored on load but PRESERVED on save
  (re-merged from disk), so a downgrade round-trip never silently drops a newer
  version's settings.
"""

from __future__ import annotations

import io
import logging
import os
import tomllib
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

import tomli_w

from platterpus.atomic_write import atomic_write_bytes
from platterpus.paths import CONFIG_DIR, CONFIG_PATH, DEFAULT_OUTPUT_DIR

if TYPE_CHECKING:
    # Type-only: settings_validation imports Config, so a runtime import here
    # would be circular. The real import stays inside _sanitized().
    from platterpus.settings_validation import ResetRecord

# Bump this when the schema grows new keys or changes defaults that we
# want to migrate. Migration logic lives in _migrate() below.
SCHEMA_VERSION: int = 10

# Whether an offset-variant ("partially accurate") AccurateRip match is re-read
# until reads agree, rather than accepted on the fast first read. Named once here
# because three places carry a default for it — `Config`, the rip worker's
# `RipParameters` and the rip plan — and a stand-in whose default differs from the
# product's tests a configuration no user has.
#
# **ON, and it was OFF until the release after 0.6.56** (maintainer decision,
# 2026-09-24). KDD-27 made it opt-in in 2026-07-23 to keep compilations fast. The
# evidence that turned it: an offset-variant match rests on cyanrip's `Accurip
# 450` checksum, which covers ONE frame (`cyanrip@df91ae7:src/checksums.h:74-78`),
# so it can pass wrong audio. It did, twice: on 2026-09-24 section J's track 1
# read `0E91CD1A` while the five other reads of that track gave `B0D122E7`, an
# exact AccurateRip match, and the same wrong read happened on 2026-09-11. Both
# were kept as "partially accurate" because this setting was off. The cost is
# re-read time on offset-variant tracks only; the setting protects the archive.
DEFAULT_RERIP_OFFSET_VARIANT: Final[bool] = True

# Computed once at import time, in `paths` (the uninstaller reads it too). If the
# user's HOME changes mid-process, the GUI needs a restart — like any XDG app.
_DEFAULT_OUTPUT_DIR: Path = DEFAULT_OUTPUT_DIR

# Path templates — Platterpus's %-token templates (the syntax the GUI exposes),
# translated to cyanrip's own naming scheme at rip time (see cyanrip_backend).
# Format codes:
#   %A = release artist   %d = release title (album)   %a = track artist
#   %t = track number      %n = track title             %y = release year
#   %N = disc number        %M = total discs
#
# We keep TWO template pairs and pick per rip (see ui/rip_controls):
#
#   * Known disc  → the clean "Artist/Album/## - Title" layout (the
#     `naming.DEFAULT_PRESET`; matches Picard/beets/Plex). The old v2 default
#     repeated the album and artist in every filename and put the full date
#     on the end — replaced in v3 (see migrate(); a real-user report, 0.4.4).
#     The Settings dialog offers more presets (year-in-folder, compilation)
#     and a live preview — see `naming.py`. A multi-disc set can put %N (disc
#     number) and %M (total discs) in a folder or file name; the backend fills
#     them in from the disc position it sends as `-c` (see cyanrip_backend).
#   * Unknown disc → the same clean layout, filled from what the track table
#     shows: the names you typed, and "Unknown Artist" / "Unknown Album" /
#     "Track NN" for the ones you did not (TASKS R430). A setting of its own
#     because a scheme with the year in it suits a listed release and not a disc
#     that has none. It was a literal "Unknown Artist/Unknown Album/## - Track NN"
#     until v10, which no rip ever used.
_DEFAULT_TRACK_TEMPLATE: str = "%A/%d/%t - %n"
_DEFAULT_DISC_TEMPLATE: str = "%A/%d/%d"
_DEFAULT_TRACK_TEMPLATE_UNKNOWN: str = "%A/%d/%t - %n"

# The v9 default for an unknown disc, kept so the v9→v10 migration can recognise it.
_V9_TRACK_TEMPLATE_UNKNOWN: str = "Unknown Artist/Unknown Album/%t - Track %t"

# The v1 defaults, kept so the v1→v2 migration can recognise an
# untouched template and upgrade it without clobbering a custom one.
_V1_TRACK_TEMPLATE: str = "%A - %d/%t. %a - %n"
_V1_DISC_TEMPLATE: str = "%A - %d/%A - %d"

# The v2 defaults (the cluttered "## - Title - Album - Artist - Year" layout),
# kept so the v2→v3 migration can recognise an untouched template and upgrade
# it to the clean v3 default without clobbering a hand-edited one.
_V2_TRACK_TEMPLATE: str = "%A/%d/%t - %n - %d - %A - %y"
_V2_DISC_TEMPLATE: str = "%A/%d/%d"

# The v3 "year in the folder" preset templates, which used %y (the FULL release
# date, e.g. "1995-09-12"). v4 introduced the year-only %Y token and switched
# these presets to it, so the v3→v4 migration carries an untouched year-preset
# config forward to the cleaner 4-digit-year form. Keyed old→new; a hand-edited
# template matches nothing here and is left untouched. Order pairs each track
# template with its disc template so both migrate together.
_V3_TO_V4_TEMPLATES: dict[str, str] = {
    "%A/%d (%y)/%t - %n": "%A/%d (%Y)/%t - %n",  # "Artist / Album (Year) / …"
    "%A/%d (%y)/%d": "%A/%d (%Y)/%d",
    "%A/%y - %d/%t - %n": "%A/%Y - %d/%t - %n",  # "Artist / Year - Album / …"
    "%A/%y - %d/%d": "%A/%Y - %d/%d",
}

log = logging.getLogger(__name__)


#: Fields the APP writes for itself — the "have we already asked you?" flags and
#: the schema version — which no Settings row edits and the user never sets.
#:
#: Named once because two things must leave them alone, and each got it wrong or
#: nearly did on 2026-09-23. `SettingsDialog.to_config` carries exactly these
#: over from the live config rather than from a widget. And restoring a user's
#: settings after an acceptance run must NOT restore these: the first version
#: did, and put `host_setup_prompted` back to False, so the first-run setup offer
#: would have reappeared after every run. `tests/test_ui_settings_dialog.py`
#: holds the dialog's carry-over list to this set.
APP_STATE_FIELDS: Final[frozenset[str]] = frozenset(
    {
        "drive_setup_prompted",
        "host_setup_prompted",
        "host_setup_declined",
        "appimage_integration_prompted",
        "integration_declined_path",
        "integration_declined_version",
        "schema_version",
    }
)


@dataclass
class Config:
    """The persisted user configuration. Attributes mirror TOML keys 1:1."""

    # --- Output locations ---
    output_dir: str = field(default_factory=lambda: str(_DEFAULT_OUTPUT_DIR))
    # `working_dir` lived here until 2026-08-24. It was a pre-cyanrip scratch
    # directory (the previous backend took one; cyanrip has no working-directory
    # flag and the rip runs with `cwd=output_dir`), carried into the cyanrip
    # backend by KDD-18 and stored on an attribute nothing ever read — while its
    # Settings tooltip and the User Guide told users to change it if their disk
    # was short on space. An old config carrying the key still loads: unknown
    # keys warn, they do not fail.

    # --- Rip path templates ---
    # Used for discs MusicBrainz identifies (rich, tag-driven names).
    track_template: str = _DEFAULT_TRACK_TEMPLATE
    disc_template: str = _DEFAULT_DISC_TEMPLATE
    # Used for a disc nobody has listed, over the names in the track table.
    track_template_unknown: str = _DEFAULT_TRACK_TEMPLATE_UNKNOWN

    # --- Tool paths (overrides for the dependency subsystem) ---
    # User can re-point this in Settings if the default is wrong.
    metaflac_path: str = "metaflac"  # relies on PATH by default

    # --- Rip parameters ---
    # read_offset is in samples, signed. cyanrip (the sole backend) is fed this
    # value as `-s` for every rip when override_read_offset is on; it does not
    # read any external config file.
    read_offset: int = 0
    # When True, the GUI applies `read_offset` to each rip (cyanrip's `-s`).
    # The drive-setup wizard turns this on when it detects or you enter an
    # offset. This value is the only source a rip reads (offset_config.py) —
    # no other program's config file is consulted.
    override_read_offset: bool = False

    # --- UI toggles ---
    auto_launch_picard: bool = False

    # Eject the disc automatically when a rip finishes successfully. Off by
    # default — some users rip several discs in a row from the same tray and
    # an auto-eject would be in the way. Purely a convenience; the manual
    # Eject button works regardless of this setting.
    auto_eject_after_rip: bool = False

    # Show a desktop notification when a rip finishes (success or failure) so an
    # unattended rip alerts you even when Platterpus isn't the focused window. On
    # by default; it's a courtesy — a Qt system-tray message (no external tool,
    # so nothing extra to install) that fails safe if the desktop has no
    # notification support. A user-cancelled rip is NOT announced (you just
    # clicked Cancel, so you already know).
    notify_on_completion: bool = True

    # Set once we've auto-offered the drive-setup wizard on first run (when no
    # read offset was configured). Keeps the offer to a single, dismissible
    # prompt — afterwards the user runs it from Settings → Set up drive…. Pure UI
    # bookkeeping, not a rip parameter.
    drive_setup_prompted: bool = False

    # Set once we've auto-offered the host-setup wizard on first run (when the
    # ripper binary isn't present — the container stack isn't installed yet).
    # Same one-time, dismissible model as drive_setup_prompted; afterwards it
    # lives on Settings → Run setup again….
    host_setup_prompted: bool = False

    # Set when the user answers No to that first-run offer, so a LATER launch's
    # dependency check shows the "not installed yet" strip instead of opening the
    # setup wizard unasked (UX review of 0.7.127, F1). Cleared when setup runs and
    # leaves the ripper ready, or a complete check finds the tools. A check the
    # user starts is not affected.
    host_setup_declined: bool = False

    # Set once we've offered (on first AppImage run) to add Platterpus to the
    # applications menu. One-time + dismissible; no-op on source/pipx installs.
    # NOTE (2026-06-10): no longer consulted by the offer logic — it suppressed
    # the offer FOREVER, so a freshly downloaded update never re-offered its
    # menu entry (real-user report). Kept so old configs load cleanly.
    appimage_integration_prompted: bool = False

    # The exact AppImage path the user declined to integrate ("" = never
    # declined). Replaces the boolean above for offer decisions: declining
    # silences the offer for THAT file only, so a new download/version offers
    # again — exactly the update case where re-offering is wanted.
    #
    # **AND THAT PREMISE WAS FALSE FOR THE ORDINARY UPDATE PATH, which is how
    # this field reproduced the exact bug it was written to fix** (real-user
    # report, 2026-09-18 — the same reporter as 2026-06-10). The boolean above
    # was retired because it "suppressed the offer FOREVER"; keying on the path
    # fixes that only if an update CHANGES the path, and ours does not:
    # `update_install.install_update` writes `dest_dir / CANONICAL_APPIMAGE_NAME`
    # and calls `part.replace(target)`, so every in-place update lands on the
    # byte-identical path. One "No" therefore silenced the offer for every
    # version that followed — and Settings deliberately PRESERVES this field, so
    # there was no route back through the UI either.
    #
    # **The key changed and the LIFETIME did not.** That is the whole lesson: a
    # suppression needs to be scoped to something that actually moves when the
    # thing being offered moves. So the decision is now keyed on the pair below,
    # and BOTH must match to stay silent.
    integration_declined_path: str = ""

    # The Platterpus version that was running when the user declined ("" = never
    # declined, and also what every pre-2026-09-18 config loads as).
    #
    # **Paired with `integration_declined_path`, and the pair is the point.** A
    # decline silences the offer for *this file at this version*; the next
    # update changes the version, so the offer comes back exactly once per
    # release rather than never. A fresh download to a different folder changes
    # the path, so that case still works as it was designed to.
    #
    # **Old configs un-stick themselves on load**, which is deliberate: they
    # carry a declined path and no version, so the pair cannot match and the
    # offer returns on the next launch. Anyone silenced by the 2026-09-18 defect
    # is released by upgrading, with nothing to edit by hand.
    integration_declined_version: str = ""

    # Library folder for finished rips ("" = off, the default). When set, a
    # SUCCESSFUL rip's album folder is moved here — but only after every
    # post-rip check has settled (tagging, cover art, transcode, the whole
    # verification suite, checksums, the report write), so nothing ever
    # verifies or hashes a file mid-move. The rip itself always lands in
    # output_dir first; this is the "then file it in my library" step.
    library_dir: str = ""

    # Debug logging: when True, the log file at ~/.local/share/platterpus/
    # log.txt records verbose DEBUG detail (every probe, subprocess argv,
    # parser step) instead of the default INFO. Off by default — a tester
    # turns it on in Settings to capture a full log for a bug report, then
    # reproduces the issue. Applied at startup and immediately on toggle.
    debug_logging: bool = False

    # --- EAC bit-perfect parity gaps (KDD-13) ---
    #
    # Cover art: empty string means "don't fetch art". We default to "embed"
    # for parity with EAC, which embeds by default. With cyanrip the GUI
    # fetches the front cover from the Cover Art Archive after the rip and
    # embeds it (cyanrip itself is run offline).
    cover_art: str = "embed"
    # Also save any BACK cover and BOOKLET scans the Cover Art Archive has for the
    # release (as back.jpg / booklet-NN.jpg beside the audio) — "good cover image"
    # means the whole package, not just the front. On by default; only fires when
    # front-cover fetching is on (cover_art set) and the disc was identified.
    # These can't be embedded in FLAC, so they're saved as files.
    save_additional_art: bool = True
    # The most pixels on either side of the cover art EMBEDDED in each track
    # (TASKS R210); 0, the default, embeds it as found. A larger image's embedded
    # copy is scaled down (`cover_resize.py`); the saved cover file never is.
    # 0 or COVER_ART_MAX_PX_MIN..COVER_ART_MAX_PX_MAX (`settings_validation`).
    cover_art_max_px: int = 0
    # Lyrics (TASKS R352): after the rip, ask LRCLIB for each track's lyrics and
    # write them only on an exact match. OFF by default, the owner's word of
    # 2026-12-12 ("Off by default, opt in"): it sends each track's title, artist,
    # album and length to an outside service (`lyrics.py`, `adapters/lrclib.py`).
    fetch_lyrics: bool = False
    # Rip on insert (TASKS R214): start the rip by itself, after a 10 s countdown
    # with a Cancel button, when a disc goes in while the app is open and
    # MusicBrainz matches it. OFF by default: a rip that starts unasked is the
    # person's choice to make (`ui/main_window_rip_on_insert.py`).
    rip_on_insert: bool = False
    # cyanrip's `-r`: per-frame retries AND the most whole-track reads a `-Z`
    # secure re-read may take, so it must be more than `secure_rerip_matches`.
    max_retries: int = 5
    # Read into the disc's lead-in/lead-out (cyanrip's `-O`). With a read
    # offset applied, a disc's very first/last samples sit in the lead-in/out;
    # off (the default) leaves them zero-padded — the same as EAC's
    # "overread: No", which is exactly how the committed parity baseline
    # matched (T1/T14 byte-identical). On asks the drive to actually read
    # them. Advanced + drive-dependent: upstream warns it "may freeze if
    # unsupported by drive", so this stays opt-in. (Flag verified against
    # cyanrip 0.9.3.1 and master, 2026-07-21 — it is `-O`; the `-x` some
    # older project notes named does not exist in cyanrip.)
    force_overread: bool = False
    # cyanrip's `--prefer-disc-isrc` (the fork's `.24`, round 35, TASKS R20): tag
    # each track with the ISRC its disc carries, where it carries one, over the
    # MusicBrainz code we pass with `-t`. On by default, the route the operator
    # chose on 2026-10-16: a disc ISRC is a measurement of this pressing, a
    # MusicBrainz ISRC names a recording, which can carry several. Sent only to a
    # build whose contract lists the option; both values land in the report either
    # way. A setting rather than a constant so the acceptance run can rip with it
    # off as well as on.
    prefer_disc_isrc: bool = True

    # --- Marginal-disc convergence (cyanrip -Z N, EAC-parity item 1) ---
    # cyanrip's `-Z <int>`: "rip tracks until checksums match N times" — N reads
    # matching one more, so N+1 identical reads — for a track whose read doesn't
    # match the AccurateRip consensus. An AGREEMENT count, not a ceiling: the
    # ceiling is `max_retries` (`-r`), which must be more than this or the re-read
    # can never converge. 0 = OFF (accept the fast read even if it doesn't
    # verify). The default is **2** — combined with `secure_rerip_dynamic`
    # (below, default True), a fresh install rips fast and then secures ONLY the
    # AccurateRip-failing tracks until 3 reads are identical,
    # so "verification is paramount" holds out of the box (the dynamic path is
    # inert at 0). An existing config keeps whatever value it saved. **cyanrip
    # ONLY** — the previous backend had no equivalent.
    secure_rerip_matches: int = 2

    # Dynamic secure re-rip (default True — the behaviour, not a toggle): rip the
    # disc once FAST (no `-Z`), then secure-re-rip ONLY the tracks that don't match
    # AccurateRip, up to `secure_rerip_matches` reads. A track that matched the DB
    # on its first read is already proven bit-perfect, so re-reading it is wasted
    # time. Settings shows it inverted, as "Verify every track with a second read":
    # ticking that sets this to false, which forces `-Z` on *every* track.
    secure_rerip_dynamic: bool = True

    # Re-read offset-variant tracks too (default ON since the release after
    # 0.6.56 — see DEFAULT_RERIP_OFFSET_VARIANT for why). An offset-variant
    # ("partially accurate") AccurateRip match is not accepted on the fast first
    # read: such a track is secure-re-ripped (`-Z`) until reads agree, exactly as
    # an AccurateRip miss is. False restores the old fast path, which accepts the
    # match on one read. Dynamic mode only, and no effect unless a disc actually
    # has offset-variant tracks.
    rerip_offset_variant: bool = DEFAULT_RERIP_OFFSET_VARIANT

    # Read every track a second time when AccurateRip cannot vouch for the disc
    # (default ON, the owner's word of 2026-10-20: "yes, read twice by default").
    # In dynamic mode a disc the database does not hold, or whose lookup failed,
    # used to get one fast read and nothing else, and single reads go wrong
    # without saying so (track 3 of the reference disc read wrong in 11 of 12
    # whole-disc rips, each with `Ripping errors: 0`). On: every track of such a
    # disc is re-read with `-Z` and the reads are compared. The verdict says
    # "reads agree", never "verified": two reads agreeing show the drive gave the
    # same bytes twice, not that they are right. Off: the old one-read path.
    second_read_without_accuraterip: bool = True

    # --- Adaptive read-speed ladder (headline, 0.4.6) ---
    # How the read speed is chosen for a rip:
    #   "auto_ladder" (default) — start at the drive's max speed; on a pass with
    #      unrecoverable read errors, re-rip the disc down a slower ladder
    #      (max → 8× → 4× → 2×) and, at the floor, escalate `-Z`. Behaves like a
    #      careful EAC user: fast on a clean disc, careful only when needed —
    #      quality can only go UP (see read_speed_ladder.py).
    #   "fixed" — always rip at `read_speed` (below), no escalation. This is the
    #      "advanced fixed speed" / "disable the ladder" option.
    # NOTE: whether the drive honours `-S` at all is hardware-gated (the tested
    # BDR-209D is unverified); if it's ignored the ladder degrades to plain
    # re-reads at the drive's speed — no regression.
    read_speed_mode: str = "auto_ladder"
    # The fixed drive read speed (cyanrip's `-S N`) when read_speed_mode ==
    # "fixed". 0 = let the drive pick its maximum (also the ladder's first rung).
    read_speed: int = 0

    # --- CTDB verification (KDD-14 Phase 1) ---
    # After a successful rip, verify the result against the CUETools Database
    # (a second, TOC-keyed verification path alongside AccurateRip). Off by
    # default: it's a network call. The audio-CRC algorithm is now confirmed
    # bit-exact on real hardware (KDD-16, crc.CRC_VALIDATED=True), so a match
    # reads as "verified"; either way the verify fails *safe* — a wrong CRC can
    # only ever under-claim (NO_MATCH), never fabricate a "verified".
    # On by default (0.4.5): the maintainer's bar is "verification is paramount
    # for every format", so a fresh install runs the full verification suite
    # (AccurateRip + CTDB + FLAC-integrity) on the master before any transcode.
    # The cost is a network lookup + a FLAC decode per rip; it fails safe and
    # off-thread, and the user can still turn it off. (An existing config keeps
    # whatever value it saved — defaults only fill an absent field.)
    ctdb_verify_after_rip: bool = True

    # --- CTDB repair (KDD-47, amended 2026-11-05: no button) ---
    # When the CTDB check finds the rip differs from CTDB's strongest entry, repair
    # the damaged track(s) from that entry's parity, on its own, IF AND ONLY IF
    # every proof passes (the new file decodes to the original plus exactly the
    # planned corrections; the whole disc's CTDB checksum then equals the entry's).
    # The original is kept beside it as `<name>.flac.before-ctdb-repair`, and the
    # logs are never edited. When it cannot repair, the rip's result says why and
    # what to do. On by default, on the owner's word ("Should ripping to a good file
    # need a button?"); needs `ctdb_verify_after_rip`, whose result it reads. A new
    # key that fills from this default on load, so no schema bump.
    ctdb_repair_after_rip: bool = True

    # --- CTDB submission (TASKS R43, the owner's answers of 2026-12-16) ---
    # Send each eligible rip's checksums and recovery sample to CTDB, as EAC's plugin
    # does after every whole-disc rip (`ctdb/submission.py`). OFF by default, on the
    # owner's word: "Off until the proof passes (Recommended)". And nothing is sent
    # whatever this says while `ctdb/submission_gate.SUBMISSION_ALLOWED` is False;
    # the Settings row is greyed and says so. A new key that fills from this
    # default on load, so no schema bump.
    ctdb_submit_after_rip: bool = False

    # --- FLAC encode-verify ---
    # After a successful rip, run `flac --test` on each output FLAC to confirm it
    # decodes back to its stored MD5 (catches encode/disk corruption). On by
    # default. It only runs for a backend that doesn't self-verify during the
    # rip; cyanrip (the sole backend) doesn't, so this is a real check.
    # Best-effort, off the GUI thread, surfaces only a one-line outcome (loud
    # on failure).
    verify_flac_after_rip: bool = True

    # `recompress_flac_after_rip` (a post-rip `flac -8`) lived here until
    # 2026-10-07; see its entry in `RETIRED_CONFIG_KEYS` for why it went.

    # Write an EAC-*layout* text log beside each successful rip (honest and clearly
    # attributed, never a signed/forged EAC log, KDD-11/13). ON by default since
    # 2026-11-12, as EAC writes its log on every rip. A saved `false` is kept: no
    # migration flips it, though `save()` writes every field, so every older config
    # says `false`. See eac_log_export.py and goal_presets.turns_on_eac_log.
    write_eac_log_after_rip: bool = True

    # --- Files made from, or questions asked of, the kept FLACs after the rip ---
    # (`derived_extras.py`; none of them writes the master, Critical rule #4.)
    # A whole-disc image with its single-file cue (TASKS R201), as one of
    # `disc_image_cue.CUE_STYLES`: "off" for none (the default), "separate" for
    # a .cue beside the image, "embedded" for the cue inside it, "both". Off by
    # default: an image doubles the album's size on disk.
    disc_image: str = "off"
    # A de-emphasised playback copy of a pre-emphasised disc (TASKS R203), in
    # `De-emphasised/`. On by default; does nothing on a disc with no
    # pre-emphasised track, which is nearly every disc.
    deemphasised_copy: bool = True
    # Ask the finished FLACs whether the disc carries HDCD (TASKS R202), never
    # decoding it. On by default: about a second per track.
    hdcd_check_after_rip: bool = True

    # --- Output format (Settings → Output format) ---
    # Which audio format the rip delivers. "flac" (default, the lossless
    # archival master) | "wavpack" (.wv, lossless, with tags) | "mp3" (lossy,
    # best-practice VBR, with tags + cover) | "wav" (raw PCM, basic tags only, no art).
    # cyanrip always rips to FLAC; for a non-FLAC choice the GUI keeps that
    # FLAC as the master and derives the chosen format with a post-rip ffmpeg
    # transcode (adapters/transcode.py). Design of record:
    # docs/archive/mp3-wav-support-2026-06.md.
    output_format: str = "flac"
    # MP3 VBR quality for libmp3lame when output_format == "mp3": ffmpeg
    # `-q:a N` == lame `-V N` (0 = best/~245kbps, 9 = smallest). Default 0
    # (best-practice VBR); Settings exposes it as "MP3 VBR quality". The
    # LAME `-q4` noise-shaping bug is CBR/ABR-only, so VBR is
    # unaffected (docs/archive/mp3-wav-support-2026-06.md §3). Ignored unless
    # MP3 is selected.
    mp3_vbr_quality: int = 0
    # More formats made in the same rip (TASKS R216, Settings → "Also make"):
    # a comma-separated list of the derived formats above (``"opus,alac"``), each
    # made from the FLAC master and checked against it, beside the Output format.
    # "" (the default) makes none. Text rather than a TOML list so every tool
    # that sets one setting (the script verb ``set``, the Settings reset) handles
    # it like any other; ``settings_validation`` checks each name.
    extra_output_formats: str = ""
    # Opus's bitrate in kbit/s and Vorbis's quality (libvorbis -q:a), for every
    # Opus or Vorbis copy, the Output format's or one under Also make (the
    # owner's "Do all" of 2026-12-05). Ranges and defaults are the transcode
    # adapter's (`OPUS_BITRATE_KBPS_*`, `VORBIS_QUALITY_*`): 64 to 256, 160; 0 to
    # 10, 6.
    opus_bitrate_kbps: int = 160
    vorbis_quality: int = 6
    # AAC's bitrate in kbit/s, for every AAC copy (TASKS R318): ffmpeg's own
    # `aac` encoder, 96 to 320, 256 by default (`transcode.AAC_BITRATE_KBPS_*`).
    aac_bitrate_kbps: int = 256
    # An M3U playlist beside the tracks, one for the FLACs and one for each other
    # format the rip made (TASKS R218, `playlist.py`). Off by default: it is a
    # file in every album folder nobody asked for, and a music library imports
    # each one as a playlist of its own.
    m3u_playlist: bool = False

    # --- Goal preset (Settings → Goal) ---
    # Which goal preset the rip settings correspond to: "fast_verified"
    # (default; == the shipping field defaults), "archival", "portable", or
    # "custom" (hand-tuned). It's a convenience anchor — the rip reads the
    # individual fields, not this. See goal_presets.py.
    rip_goal: str = "fast_verified"

    # --- Update channel (Settings → Configure Platterpus… → Advanced; ui/setting_homes.py) ---
    # Which releases "Check for updates" will offer: "stable" (default — never a
    # pre-release) or "beta" (whichever is newest, including a beta/rc).
    #
    # DEFAULT STABLE, deliberately. Before this field existed the check took the
    # newest entry of the releases list unconditionally, so a user who wanted an
    # update was handed a *tester* build with nothing saying so — every `v0.*` tag
    # is published as a GitHub pre-release, but a `0.6.4b1` is a different promise
    # from a `0.6.4`. Opting in is a choice; being opted in silently is not.
    #
    # The beta channel exists because testing needs it: a joint hardware session
    # with the cyanrip fork puts both projects on a pre-release build at the same
    # time, and a tester who cannot get the next beta in-app has to hand-download
    # every one. Turning it on shows a warning first, and the offer for a
    # pre-release names it as one (ui/main_window_update.py).
    update_channel: str = "stable"

    # Which cyanrip fork builds "Change cyanrip build…" lists and the update check offers: "stable"
    # (default) or "beta". Separate from `update_channel` above because they are
    # separate decisions with different consequences — a user can reasonably want
    # app betas and a released ripper, or the reverse during a hardware session.
    #
    # NOTHING IS EVER INSTALLED FROM THIS SETTING. It only decides which row of the
    # fork's release manifest a check reads. Taking a newer ripper is a handshake
    # event (CLAUDE.md deviation policy) and makes every subsequent rip report its
    # ripper as `unapproved` until a round verifies it, so the offer states that and
    # a person decides. See `deps/ripper_offer.py`.
    ripper_channel: str = "stable"

    # --- Unattended testing (Tools → Run tests…) ---
    # Path to a Platterpus UI script (`docs/architecture.md` §3.9) that the
    # test-script console loads by default, and that `--run-script` runs headlessly.
    # Empty means "no saved script" — the console then starts blank.
    #
    # WHY A PATH AND NOT THE SCRIPT TEXT. The maintainer's ask was for a batch he
    # could leave running *in his absence*, which means the script outlives one
    # paste into one dialog. A path is editable in his own editor, survives a
    # config rewrite, and can be version-controlled beside the rig sheet; a blob
    # inside `config.toml` is none of those. The file is read at run time, so
    # editing it needs no restart.
    test_script_path: str = ""
    # Run `test_script_path` automatically once the main window is up.
    #
    # OFF BY DEFAULT, and it stays off for anyone who never sets a path: a build
    # that runs a script at launch because a config file said so is a surprising
    # thing to ship, so BOTH the path and this flag must be set deliberately.
    # With it on, launching the app *is* the test run — which is what "so I don't
    # need to be present" requires.
    test_script_autorun: bool = False

    # --- Schema bookkeeping ---
    schema_version: int = SCHEMA_VERSION


def load() -> Config:
    """Return the current config, creating it with defaults if missing.

    On first run this writes the defaults file before returning so the
    user has something to edit in Settings.

    Anything this call has to reset (or discard wholesale) is recorded for
    display — see :func:`take_load_resets`. The stash is cleared here so it
    always describes *this* load and can't accumulate across repeated loads.
    """
    _LOAD_RESETS.clear()
    if not CONFIG_PATH.exists():
        log.info("config file missing; creating defaults at %s", CONFIG_PATH)
        cfg = Config()
        save(cfg)
        return cfg

    # NEVER raise: load() runs at startup BEFORE the QApplication, the fatal-error
    # excepthook, and the guarded startup dialog exist, so a corrupt or
    # hand-broken config.toml (bad TOML, a non-numeric schema_version, a wrong
    # value type) must not crash the app and lock the user out. On any parse
    # failure, back the bad file up and start from defaults (mirroring
    # drive_profile_store's never-raise load).
    try:
        with CONFIG_PATH.open("rb") as f:
            raw = tomllib.load(f)
        raw = _migrate(raw)
        # Drop unknown keys so an older binary reading a newer file doesn't
        # crash. Log so we know it happened — silent drops would be worse.
        known = {f.name for f in Config.__dataclass_fields__.values()}
        unknown = set(raw) - known
        # A KEY *WE* RETIRED IS NOT AN UNKNOWN KEY, and warning about it every
        # launch is noise that trains a reader to skim warnings.
        #
        # Measured on the 2026-08-25 rig bundle: `unknown config keys ignored:
        # ['working_dir']` appears **11 times in one session's log** — once per
        # process, forever, for every user who upgraded past 0.6.24. `working_dir`
        # was a pre-cyanrip field this project deliberately removed; the config on
        # disk still carries it because nothing rewrites the file until a setting
        # changes. So the warning is about our own decision, aimed at a user who
        # can do nothing with it, in the log we ask them to send us.
        #
        # Reported once at DEBUG instead, and named separately from a genuinely
        # unknown key — which is still a WARNING, because that one means an older
        # binary is reading a newer file and a setting is being silently ignored.
        # Two different facts; the old code said the same sentence about both.
        retired = unknown & RETIRED_CONFIG_KEYS
        genuinely_unknown = unknown - RETIRED_CONFIG_KEYS
        if retired:
            log.debug(
                "config carries setting(s) this version retired, ignored: %s",
                sorted(retired),
            )
        if genuinely_unknown:
            log.warning("unknown config keys ignored: %s", sorted(genuinely_unknown))
        filtered = {k: v for k, v in raw.items() if k in known}
        cfg = Config(**filtered)
    except (tomllib.TOMLDecodeError, ValueError, TypeError, OSError) as exc:
        log.error(
            "config at %s is unreadable (%s); backing it up and using defaults",
            CONFIG_PATH,
            exc,
        )
        _backup_bad_config()
        # This is the *loudest* case — EVERY setting just reverted — so it must be
        # shown, not only logged. Recorded through the same channel as a per-field
        # reset so there's one display path (and one test surface).
        from platterpus.settings_validation import ResetRecord

        _LOAD_RESETS.append(
            ResetRecord(
                field="(whole file)",
                message=(
                    f"Your settings file couldn’t be read ({exc}), so every "
                    "setting is back to its default. The unreadable file was "
                    f"kept as {CONFIG_PATH.with_suffix('.bad')}."
                ),
                old_value=str(CONFIG_PATH),
                new_value="all defaults",
            )
        )
        return Config()

    return _sanitized(cfg)


def _backup_bad_config() -> None:
    """Rename an unreadable config aside so the user can inspect it — best-effort."""
    try:
        backup = CONFIG_PATH.with_suffix(".bad")
        os.replace(CONFIG_PATH, backup)
        log.warning("saved the unreadable config as %s", backup)
    except OSError:
        log.exception("could not back up the unreadable config; leaving it in place")


# Fields the most recent `load()` had to reset, waiting to be SHOWN to the user.
#
# Why a module-level stash rather than a return value: `load()`'s single-Config
# return is depended on by the app, `--doctor`, preflight and a lot of tests, and
# `Config` maps 1:1 to TOML keys (a "what got reset" field would be persisted and
# would break the validator-completeness meta-test). So the resets are parked here
# and collected by whichever front end is running — see `take_load_resets()`.
_LOAD_RESETS: list[ResetRecord] = []


def take_load_resets() -> list[ResetRecord]:
    """Return (and clear) the fields the last :func:`load` reset to defaults.

    The caller is expected to SHOW these: a reset that is only logged is the
    "silent reset" the *validate every input* convention forbids, and for
    ``read_offset`` it silently rips the next disc at the wrong offset. The GUI
    surfaces them in a dialog once the window is up; ``--doctor`` prints them.
    Consuming (rather than peeking) keeps a second front end from showing the
    same notice twice.
    """
    resets = list(_LOAD_RESETS)
    _LOAD_RESETS.clear()
    return resets


def _sanitized(cfg: Config) -> Config:
    """Reset any field with an ERROR-level validation issue to its default.

    A hand-edited ``config.toml`` bypasses the Settings dialog's validators, so a
    loaded value could be out of range or exploit-shaped (a ``..`` traversal
    template, an absolute template, a control char) and would otherwise flow
    straight into a rip. Validate here — the same boundary the dialog uses — log
    every issue, and drop any *error*-level field back to its default so an
    invalid value can never reach the ripper. Warnings are logged only (the value
    is legal, just probably unintended). Never raises.

    **Every reset is also recorded for display** (``_LOAD_RESETS``). Resetting is
    the right safety behaviour; doing it *invisibly* was not. The hazard was
    already written down — ``main_window_drive._set_read_offset_override``'s
    docstring names "silently reset to 0 by the next startup's ``_sanitized()``
    … ripping at the wrong offset with only a log line" — but was only ever
    closed on the *write* path, so a hand-edited file still reached it
    (audit, 2026-07-31).
    """
    try:
        from platterpus import settings_validation

        issues = settings_validation.validate_config(cfg)
        if not issues:
            return cfg
        # With `cfg`, so a hand-edited value that is about to be reset is logged
        # WITH the value the file held — the one thing the reset destroys.
        settings_validation.log_issues(issues, cfg)
        errors = settings_validation.errors_only(issues)
        if not errors:
            return cfg
        defaults = Config()
        resets = {issue.field: getattr(defaults, issue.field) for issue in errors}
        log.warning("resetting invalid config field(s) to defaults: %s", sorted(resets))
        # One record per *field* (an error list can name a field twice); keep the
        # first message, which is the one the validator considered decisive.
        seen: set[str] = set()
        for issue in errors:
            if issue.field in seen:
                continue
            seen.add(issue.field)
            _LOAD_RESETS.append(
                settings_validation.ResetRecord(
                    field=issue.field,
                    message=issue.message,
                    old_value=repr(getattr(cfg, issue.field)),
                    new_value=repr(resets[issue.field]),
                )
            )
        return replace(cfg, **resets)
    except Exception:  # noqa: BLE001 — sanitisation must never crash startup
        log.exception("config sanitisation failed; using the loaded values as-is")
        return cfg


def save(cfg: Config) -> None:
    """Atomically and durably write `cfg` to CONFIG_PATH.

    Durability matters: a SIGKILL or a power loss mid-write must never leave a
    half-written or truncated TOML. `atomic_write_bytes` writes a sibling temp
    file, fsyncs it, `os.replace`s it over the real file (atomic on POSIX), then
    fsyncs the parent directory so the rename itself survives a power loss.

    Forward-compatibility: any keys a NEWER Platterpus wrote that this binary
    doesn't recognise are preserved (re-merged from the on-disk file), so saving
    from an older binary can't silently drop a newer version's settings.
    """
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    payload = {**asdict(cfg), **_forward_compat_extra()}
    buf = io.BytesIO()
    tomli_w.dump(payload, buf)
    atomic_write_bytes(CONFIG_PATH, buf.getvalue())
    log.debug("config saved to %s", CONFIG_PATH)


# `dict[str, Any]`, not `dict[str, object]`, and the difference is a claim about
# reality rather than a concession to the checker. `tomllib.load` returns
# unchecked values by construction, so `object` would be STRICTER THAN THE TRUTH:
# it forces a cast at every use, and a cast is an unchecked assertion wearing a
# type annotation — noise that reads as safety. The values genuinely are validated,
# just not here: `settings_validation.py` is this project's stated input boundary
# (the "validate every input" rule), and `load()` filters to known dataclass
# fields. Same call as the `musicbrainz_client` opt-out, which the mypy override
# list already labels "genuine raw-JSON boundary".
#
# The win is not these two annotations — it is that naming them let the whole
# module leave the `disallow_any_generics` opt-out list, so every OTHER generic in
# `config.py` is now checked instead of none of them.
def _forward_compat_extra() -> dict[str, Any]:
    """Keys on disk this binary doesn't recognise, to preserve on save.

    An older Platterpus loading a config written by a NEWER one drops the newer
    keys in memory (``load()`` filters to known fields). Without this, the next
    ``save()`` would write them away for good — silently resetting the newer
    version's settings on a downgrade. So we re-read the current file and carry
    forward any unknown keys, plus a higher ``schema_version`` (so a downgrade
    save doesn't relabel a newer file as older). Best-effort: a missing/corrupt
    file just yields no extras, and known keys are never overridden.
    """
    try:
        with CONFIG_PATH.open("rb") as f:
            raw = tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError):
        return {}
    known = {field.name for field in Config.__dataclass_fields__.values()}
    extra = {k: v for k, v in raw.items() if k not in known}
    try:
        disk_version = int(raw.get("schema_version", 0))
        if disk_version > SCHEMA_VERSION:
            extra["schema_version"] = disk_version
    except (TypeError, ValueError):
        pass
    return extra


#: Settings this project has REMOVED. A config file written by an older version
#: still carries them, and nothing rewrites the file until the user changes
#: something — so without this list every launch warns about a decision we made.
#:
#: Additive only: a name goes in when the field comes out, and never comes back
#: out, because an old config can arrive at any time. A retired key is dropped
#: exactly as an unknown one is; the difference is only what the log calls it.
RETIRED_CONFIG_KEYS: frozenset[str] = frozenset(
    {
        # Removed in 0.6.24. A pre-cyanrip scratch directory: the previous backend
        # took one, cyanrip has no working-directory flag, and the rip runs with
        # `cwd=output_dir`. It was stored on an attribute nothing ever read while
        # the Settings tooltip told users it was "a scratch folder used while a
        # rip is in progress".
        "working_dir",
        # Removed on 2026-09-30 (after 0.6.65), on the maintainer's ruling. It
        # allowed the script language's `eval` and `call`, which were reserved
        # and never built, so it enabled nothing; the verbs, this setting and its
        # box went together. An older saved file carries it, usually as `false`.
        "test_script_allow_unsafe",
        # Removed on 2026-10-07 (after 0.7.100), on the maintainer's ruling: the
        # re-compress it switched on could never run, as cyanrip already writes
        # FLAC at maximum compression. Saved configs carry it, `true` if the
        # Archival goal was ever picked.
        "recompress_flac_after_rip",
        # Removed on 2026-12-24 (after 0.7.141, TASKS R430), on the maintainer's
        # word. No rip ever read it: the log and cue are named after the album,
        # in the folder the tracks go to.
        "disc_template_unknown",
    }
)


def _migrate(raw: dict[str, Any]) -> dict[str, Any]:
    """Apply schema migrations in-place, returning the upgraded dict.

    Each step reads `raw["schema_version"]`, transforms `raw`, and bumps
    the version. Keep individual steps small so they're easy to review.
    """
    version = int(raw.get("schema_version", 1))

    if version < 2:
        # v1→v2: the default path templates changed to an Artist/Album
        # folder layout with "## - Title" filenames. Only rewrite a
        # template the user never customized (still the v1 default) so we
        # never clobber a hand-edited one. A template that's absent stays
        # absent — load() will fall back to the v2 default.
        # Upgrade to the *v2* default here; the v2→v3 step below then carries it
        # forward to the current clean default. (Stepwise so each migration is
        # self-consistent and an untouched template rides the whole chain.)
        if raw.get("track_template") == _V1_TRACK_TEMPLATE:
            raw["track_template"] = _V2_TRACK_TEMPLATE
        if raw.get("disc_template") == _V1_DISC_TEMPLATE:
            raw["disc_template"] = _V2_DISC_TEMPLATE
        raw["schema_version"] = 2
        version = 2

    if version < 3:
        # v2→v3: the cluttered default template ("## - Title - Album - Artist -
        # Year", which repeated the album/artist and tacked the full date on the
        # end) was replaced by the clean "Artist/Album/## - Title". Only upgrade a
        # template the user never customized (still the exact v2 default) so a
        # hand-edited one is never clobbered. Absent stays absent → load() falls
        # back to the v3 default.
        if raw.get("track_template") == _V2_TRACK_TEMPLATE:
            raw["track_template"] = _DEFAULT_TRACK_TEMPLATE
        if raw.get("disc_template") == _V2_DISC_TEMPLATE:
            raw["disc_template"] = _DEFAULT_DISC_TEMPLATE
        raw["schema_version"] = 3
        version = 3

    if version < 4:
        # v3→v4: the year-in-folder presets switched from %y (the full release
        # date) to the new year-only %Y token. Upgrade a config still holding an
        # untouched v3 year-preset template to its %Y form so "Album (1995-09-12)"
        # becomes "Album (1995)". A hand-edited template matches nothing in the
        # map and is left alone. Only the "known disc" templates carry a year
        # preset; the unknown-disc templates never do.
        for field_name in ("track_template", "disc_template"):
            current = raw.get(field_name)
            # Only a string template can match the upgrade map; a missing or
            # hand-edited (non-string) value is left untouched.
            upgraded = (
                _V3_TO_V4_TEMPLATES.get(current) if isinstance(current, str) else None
            )
            if upgraded is not None:
                raw[field_name] = upgraded
        raw["schema_version"] = 4
        version = 4

    if version < 5:
        # v4→v5: added the adaptive read-speed ladder fields (read_speed_mode /
        # read_speed). No value transform is needed — an absent field fills in
        # from the dataclass defaults on load (auto_ladder / 0), which is exactly
        # the intended behaviour for an upgrading config. We still bump the
        # version so the record is explicit and the chain stays honest.
        raw["schema_version"] = 5
        version = 5

    if version < 6:
        # v5→v6: dynamic secure re-rip is now how ripping works (secure only the
        # tracks that don't match AccurateRip, not every track). A fresh install's
        # `-Z` default is 2 (see the dataclass), so the dynamic path is active out
        # of the box. An upgrading config KEEPS its saved `secure_rerip_matches`
        # (a user who deliberately set a value — including 0/off — stays there);
        # the new `secure_rerip_dynamic` field fills its default (True) on load.
        # No value transform needed; bump the version so the record stays explicit.
        raw["schema_version"] = 6
        version = 6

    if version < 7:
        # v6→v7: one-time correction for upgraders whose dynamic secure re-rip
        # was silently OFF. v6 preserved a saved `secure_rerip_matches` of 0 — but
        # 0 was 0.4.8's *default*, so anyone who upgraded without touching the
        # setting inherited `-Z 0` and the 0.4.9 headline feature never ran (real
        # hardware confirmed it: a rip with `secure_rerip_matches: 0` and no `-Z`).
        # A fresh install defaults to 2, so upgraders were the only ones left
        # inert. Bump a saved 0 to 2 ONCE here so the feature they read about
        # actually engages. This runs a single time (the version then becomes 7),
        # so a user who genuinely wants it off can set 0 again afterward and it
        # sticks — this corrects the inherited default, it is not a permanent floor.
        if raw.get("secure_rerip_matches") == 0:
            raw["secure_rerip_matches"] = 2
        raw["schema_version"] = 7
        version = 7

    if version < 8:
        # v7→v8: added several post-rip convenience fields (notify_on_completion,
        # write_eac_log_after_rip, save_additional_art). All are new keys that
        # fill from the dataclass defaults on load, so no value transform is
        # needed — bump the version so the record stays explicit and honest.
        raw["schema_version"] = 8
        version = 8

    if version < 9:
        # v8→v9: offset-variant re-reads became the default (see
        # DEFAULT_RERIP_OFFSET_VARIANT). `save()` writes every field, so every v8
        # config on disk carries an explicit `rerip_offset_variant`, and a saved
        # False cannot say whether the user chose it or inherited 0.6.56's
        # default. Flip it ONCE, the same one-time correction v6→v7 made for an
        # inherited `-Z 0`. Two reasons it is the right direction. First, the
        # setting protects the archive: leaving it off keeps wrong audio that
        # passed a one-frame check, and turning it on costs re-read time on
        # offset-variant tracks only. Second, without it, a config still on the
        # Fast Verified or Portable preset would stop matching that preset and
        # Settings would show it as "Custom". The version then becomes 9, so a
        # user who wants it off can untick it and it stays off.
        # Logged, not shown in a dialog: "Some settings were reset" is the
        # dialog for INVALID values put back to a default, and this value was
        # valid. The CHANGELOG entry is where an upgrader reads about it.
        if raw.get("rerip_offset_variant") is False:
            raw["rerip_offset_variant"] = True
            log.info(
                "config v8→v9: re-reads of 'partially accurate' tracks turned on "
                "(the new default); untick 'Also re-read tracks where only one "
                "frame matched AccurateRip' in Settings to turn them off"
            )
        raw["schema_version"] = 9
        version = 9

    if version < 10:
        # v9→v10: *Track template (unknown)* works (TASKS R430). Until now no rip
        # read it, and `save()` writes every field, so every config on disk carries
        # the old default, whose folder is the literal words "Unknown Album".
        # Left alone it would now put a disc whose album you typed in that folder.
        # A pattern somebody typed is kept, and from here on it is used.
        if raw.get("track_template_unknown") == _V9_TRACK_TEMPLATE_UNKNOWN:
            raw["track_template_unknown"] = _DEFAULT_TRACK_TEMPLATE_UNKNOWN
        raw["schema_version"] = 10
        version = 10

    if version == SCHEMA_VERSION:
        return raw

    # Unknown future versions get a warning and current-version
    # treatment — better than crashing the GUI.
    log.warning("unknown schema_version=%s; treating as v%s", version, SCHEMA_VERSION)
    return raw
