"""cyanrip backend — the ripping engine behind the RipBackend ABC.

Why (KDD-18, docs/cyanrip-fork.md): cyanrip is the sole backend
because it's better in essentially every situation. It's actively maintained
(C/FFmpeg), applies the read offset itself via ``-s`` with its own paranoia (so
it has *no* >587 cd-paranoia bug — exactly the range the tested Pioneer
BDR-209D needs at +667, which the previous backend failed on hardware), maxes
FLAC compression, offers ``-Z`` re-rip-until-match, and does AccurateRip v1/v2 +
EAC CRC. It sits behind the RipBackend ABC and ripping routes through a
host-exported binary (Critical Rule #3).

**Implemented:** the rip argv builder, version, a backend-independent drive
scan, and `disc_info` via ``-I -N`` (parsed by `parsers/cyanrip_info.py` — the
DiscID/CDDB ID are computed locally from the TOC, so identification needs no
network), plus `analyze_drive` — cyanrip itself has no cache-analysis command, but
its read engine IS libcdio-paranoia, so we measure the cache verdict with the
standalone ``cd-paranoia -A`` via `adapters/cache_probe.py` (KDD-29), the drive's
declarations (R152), and, since 2026-11-25, `find_offset` (``-N -d <device> -f``, TASKS
R150, KDD-50): kept only when two or more tracks agree, never over an offset the user
typed or one confirmed (`drive_profiles.reconcile_offset`). The drive-model list and
manual entry are the other sources; a matching rip re-confirms the offset (KDD-31).

cyanrip CLI (from its README): ``-d`` device, ``-s`` sample offset, ``-o``
codec list (flac default), ``-r`` retries, ``-N`` disable MusicBrainz
(always passed — the GUI feeds the tags instead), ``-a``/``-t`` album/track
metadata, ``-D``/``-F`` dir/file naming schemes (``{key}`` substitution),
``-G`` disable cover-art embed, ``-U`` disable the Cover Art DB query, ``-I``
info-only, and the version flag — which is ``-V`` on 0.9.3.x but
``-v``/``--version`` from 0.9.4-rc1 on, so we try both (see
`platterpus.cyanrip_cli`). ``-O`` is cyanrip's overread; ``-f`` is its drive-offset
finder (``--find-offset``), which a rip never sends. (This line said ``-f`` was
force-overread until 2026-09-30; the fork's provider contract, P1, says otherwise.)
"""

from __future__ import annotations

import logging
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Final

from platterpus import naming
from platterpus.adapters.disc_look import first_track_is_not_one, look_args
from platterpus.adapters.drive_flags_args import (
    assert_no_measure_accurate_stream,
    assert_no_read_c2,
    assert_no_stop_disc_at_exit,
    lock_tray_args,
    overwrite_existing_args,
)
from platterpus.adapters.reread_time_limit_args import reread_time_limit_args
from platterpus.adapters.reread_until_accuraterip_args import (
    reread_until_accuraterip_args,
)
from platterpus.adapters.rip_backend import (
    ProbeCancelled,
    ProbeSlot,
    RipBackend,
    RipError,
    RipHandle,
    RipMetadata,
    cancels_of,
    first_own_line,
    ripper_failure_words,
    run_capture,
    stop_if_cancelled_since,
)
from platterpus.adapters.ripper_log_verify import LogVerification, verify_rip_log
from platterpus.adapters.stop_track_file_args import stop_track_file_args_for_build
from platterpus.cyanrip_cli import (
    VERSION_FLAGS,
    retries_flag_value,
    secure_reread_problem,
    split_on_unescaped,
)
from platterpus.diagnostics import bounded_chars
from platterpus.diagnostics_record import DIAGNOSTICS_FLAG
from platterpus.parsers.cd_info import DiscInfo
from platterpus.parsers.cyanrip_info import parse_cyanrip_info
from platterpus.parsers.drive_list import DriveDescriptor
from platterpus.ripper_identity import (
    RipperIdentity,
    banner_line,
    identify_from_banner,
)
from platterpus.ripper_path_names import cuts_long_names
from platterpus.still_moving import DISC_SCAN, OFFSET_SEARCH, StillMoving

if TYPE_CHECKING:
    from collections.abc import Callable

    from platterpus.adapters.speed_check_probe import SpeedCheckReading
    from platterpus.drive_declarations import DeclarationsReading

log = logging.getLogger(__name__)

#: For a call that reads no disc. One that does is judged by whether the drive still
#: answers (`still_moving.py`): a disc scan, and `cyanrip -f` (TASKS R150), which took
#: 32 s on the reference drive on 2026-11-25 and longer on a slow one.
_INFO_TIMEOUT_S: float = 300.0  # was 120 s (2026-11-06; see CHANGELOG)

#: The filename-sanitation mode we pin with `-T` on every rip. cyanrip offers
#: `simple`, `os_simple`, `unicode` and `os_unicode`. Public so the naming preview
#: and the argv-surface agreement test can name the same value the rip uses,
#: rather than each carrying its own copy.
#:
#: **`unicode`, and the first version of this said `os_unicode` on reasoning that
#: ran backwards** (corrected 2026-08-24 by the fork's round-13 lap 1, §B1, from a
#: measurement of all four modes on our own rig's album string). `os_` does NOT
#: mean "prefer the OS-appropriate substitution". It means *substitute only the
#: characters this OS forbids* — so a character being **legal** on ext4 is exactly
#: why an `os_` mode leaves it alone. On a non-Windows build the `os_` modes
#: substitute one character, `/`, and pass the other eight through.
#:
#: So `os_unicode` would have written `full acceptance: angle<bracket …` — a
#: literal colon and angle bracket on disk — where the rig actually wrote
#: `full acceptance∶ angle‹bracket …`. That is the `unicode` default, confirmed as
#: the default at `cyanrip_main.c:1488` and byte-identical between `ddf7ac3` (the
#: build on the rig) and their round-13 pin. Pinning `unicode` is therefore a true
#: no-op against what we already ship, which is what pinning a default is for; the
#: mode I first chose would have renamed every folder Platterpus has ever written
#: and stopped matching the ones already on users' disks.
#:
#: Full per-mode, per-character table: their `PROVIDER-CONTRACT.md` P7, generated
#: from `naming.c`'s `crip_char_replacement[]`.
SANITISE_MODE: str = "unicode"


class CyanripImpl(RipBackend):
    """Ripping backend that drives the `cyanrip` CLI."""

    def __init__(
        self,
        binary_path: Path | str = "cyanrip",
        dev_root: Path = Path("/dev"),
        sys_block: Path = Path("/sys/block"),
    ) -> None:
        self._binary: str = str(binary_path)
        # Injectable so list_drives() is testable without a real /dev or /sys.
        self._dev_root: Path = dev_root
        self._sys_block: Path = sys_block

    # --- Drive listing (backend-independent: scan /dev + /sys) ---

    def list_drives(self) -> list[DriveDescriptor]:
        """Enumerate optical drives by scanning ``/dev/sr*`` and reading the
        vendor/model/revision from sysfs. cyanrip has no list-drives command,
        and this is generic enough to not need one."""
        drives: list[DriveDescriptor] = []
        try:
            nodes = sorted(self._dev_root.glob("sr*"))
        except OSError:
            return drives
        for node in nodes:
            info = self._sys_block / node.name / "device"
            drives.append(
                DriveDescriptor(
                    device=str(node),
                    vendor=_read_sysfs(info / "vendor"),
                    model=_read_sysfs(info / "model"),
                    release=_read_sysfs(info / "rev"),
                )
            )
        return drives

    # --- Disc info ---

    def disc_info(
        self,
        drive: str,
        *,
        every_track: bool = False,
        on_words: Callable[[str], None] | None = None,
    ) -> DiscInfo:
        """Identify the inserted disc via `cyanrip -I` (info-only mode).

        `-N` disables cyanrip's own MusicBrainz lookup: the DiscID and CDDB
        ID are computed locally from the TOC (cyanrip's discid.c), so disc
        identification needs no network — the GUI then does its own
        host-side MusicBrainz lookup with the returned disc ID (Critical
        Rule #5).

        One track's block is asked for unless ``every_track`` (``disc_look.py`` says
        why), and the scan ends when the drive stops answering, not at a fixed length
        (``still_moving.py``; TASKS R532, issue #738).

        A failed run (no disc, bad device, dead container) now **raises**
        :class:`RipError` rather than degrading to an empty ``DiscInfo``. It used to
        degrade, and that was wrong in a way that actively misled: an empty
        ``DiscInfo`` is indistinguishable from a real disc MusicBrainz has never
        seen, so the GUI announced *"not in MusicBrainz"* and offered an
        unknown-album rip when the real problem was, say, the user's account not
        being in the `cdrom` group — with nothing in the log to say otherwise.
        Raising routes it to the disc-probe failure handler, which has specific,
        actionable text for each case.

        **Hardware-gated caveat:** this assumes `cyanrip -I -N` exits 0 for every
        disc the app should treat as readable. If a real disc is found that reports
        useful info on a *non-zero* exit, the fix is to keep the raise for empty
        output only — not to go back to swallowing the code. See the hardware round
        in TASKS.md.
        """

        # strict=True: a failed probe must NOT degrade to an empty DiscInfo. That
        # path is indistinguishable from "a real disc that MusicBrainz doesn't know",
        # so the GUI told the user the disc wasn't in MusicBrainz when the actual
        # problem was e.g. their account not being in the `cdrom` group. Raising
        # routes it to `_on_disc_info_failed`, which already has specific, actionable
        # messaging for exactly this.
        def look(every: bool) -> str:
            return self._run(
                look_args(drive, every_track=every),
                DISC_SCAN.whole_run_s,
                strict=True,
                moving=StillMoving(DISC_SCAN, on_words=on_words),
                foreseen=None if every else first_track_is_not_one,
            )

        cancels = cancels_of("info")
        try:
            out = look(every_track)
        except ProbeCancelled:
            raise
        except RipError as exc:
            if every_track or not first_track_is_not_one(str(exc)):
                raise
            stop_if_cancelled_since("info", cancels)
            log.info("this disc's first track is not number 1; reading every track")
            out = look(True)
        return parse_cyanrip_info(out)

    # --- Rip ---

    def _build_rip_argv(
        self,
        drive: str,
        *,
        unknown: bool,
        cover_art: str,
        max_retries: int,
        read_offset_override: int | None,
        release_id: str = "",
        track_template: str = "",
        metadata: RipMetadata | None = None,
        secure_rerip_matches: int = 0,
        force_overread: bool = False,
        read_speed: int = 0,
        only_tracks: tuple[int, ...] = (),
        disc_track_total: int | None = None,
        prefer_disc_isrc: bool = False,
        reread_time_limit_s: int | None = None,
        reread_until_accuraterip: int | None = None,
        # `.37`'s two sends (round 44 lap 4 S10; `drive_flags_args.py` says which
        # routes ask for each): consent to replace files, and the tray lock.
        overwrite_existing: bool = False,
        lock_tray: bool = False,
        # `.39` rebuilt's per-track stop (the fork's round 46 lap 3 S4): the rip's
        # own stop file, an absolute path in no home folder, or "" for none.
        stop_track_file: str = "",
        # The build tag of the ripper we are about to run, when known. Empty means
        # "unknown", and an unknown build gets NO capability-gated flags — see
        # `consumer_tag_for_build`. Defaulting to empty is what makes the safe
        # behaviour the default rather than something a caller must remember.
        ripper_build_tag: str = "",
        # Does this build cut a name over 255 bytes (`.28` and later)? False for an
        # unknown one: an over-long folder name is then refused, as it always was.
        ripper_cuts_names: bool = False,
    ) -> list[str]:
        """Build the cyanrip rip argv (pure — unit-tested).

        Maps the backend-neutral params to cyanrip flags. cyanrip needs the
        read offset every run (it reads no config file of its own), so we always pass
        ``-s`` when we have one — its own paranoia applies it without the
        >587 cd-paranoia bug.

        **Metadata model (KDD-18, decided 2026-06-09):** MusicBrainz is
        ALWAYS disabled (``-N``) and the GUI's already-fetched tags are fed
        in via ``-a``/``-t`` instead. The GUI looked the release up
        host-side and let the user pick + edit it; feeding that in keeps
        the rip deterministic (no wrong-release re-lookup), needs no
        in-container network (the known flaky spot on the target machine),
        and honours Critical Rule #5 — cyanrip never does its own lookup.
        """
        argv: list[str] = [self._binary]
        if drive:
            argv += ["-d", drive]
        if read_offset_override is not None:
            argv += ["-s", str(read_offset_override)]
        argv += ["-o", "flac"]
        # `-T <mode>`: which filename-sanitation scheme cyanrip applies to tag
        # values before they become path segments. PINNED, not defaulted.
        #
        # We passed nothing here until 2026-08-23, so every rip since the cyanrip
        # switch used whatever default that build happened to ship — while the
        # Settings naming preview and the overwrite guard both predicted a
        # substitution table written from two observed glyphs. A rip titled
        # `full acceptance: angle<bracket …` landed as `…∶ angle‹bracket …`; the
        # `<` mapping was not in our table, the guard probed a folder that did
        # not exist, and a finished 14-track archival rip was overwritten with no
        # prompt. A default is not a contract, and this one had been selectable
        # since the fork's round-4 flag table said so.
        #
        # The mode is `unicode` (`SANITISE_MODE`, whose comment has the measurement).
        # This comment once argued for `os_unicode`, on reasoning the fork's round-13
        # lap 1 §B1 corrected: an `os_` mode substitutes only what the OS FORBIDS, so
        # on ext4 it would have written a literal `:` and `<`, where the rig wrote the
        # look-alike glyphs. Pinning `unicode` is a no-op against the build we ship on
        # and a fence against the default moving underneath us. What it does not buy
        # is a library that copies cleanly to NTFS/exFAT: `unicode` substitutes the
        # look-alikes it knows, and the residual limitation
        # `docs/dependency-contracts.md` has carried since the 2026-07-08 naming audit
        # still stands. (Stale-comment finding, 2026-09-27, while fuzzing P7b.)
        argv += ["-T", SANITISE_MODE]
        # `-r`: omitted for a setting of 0, so cyanrip applies its own default.
        # The mapping is `retries_flag_value`, not an inline `if`, because two
        # other places must predict exactly this -r: the settings validator and
        # the rip worker's recovery re-read, which both need to know how many
        # whole-track reads a `-Z` pass will be allowed (see `cyanrip_cli`).
        retries = retries_flag_value(max_retries)
        if retries is not None:
            argv += ["-r", str(retries)]
        # `-Z N`: re-read each track until N+1 reads are identical, for
        # marginal/damaged discs (EAC-parity item 1; see config.py). Only
        # passed when the user enabled it (> 0) — on a clean disc it just
        # costs time, so the default rip omits it entirely.
        # A NEGATIVE IS A CALLER ERROR, NOT "AUTO". `0` means auto and is a
        # documented convention; `-1` meant nothing, emitted no flag, and produced
        # no complaint — so a caller that computed a negative got a silent default
        # and never learned. Found by `scripts/probe_argv_surface.py`.
        if secure_rerip_matches < 0:
            raise RipError(
                f"refusing secure_rerip_matches={secure_rerip_matches}: a negative "
                "is not 'auto' (0 is). Dropping the flag silently would hide a "
                "caller bug behind a default that looks deliberate"
            )
        if read_speed < 0:
            raise RipError(
                f"refusing read_speed={read_speed}: a negative is not 'auto' "
                "(0 means drive maximum). Dropping the flag silently would hide a "
                "caller bug behind a default that looks deliberate"
            )
        if secure_rerip_matches > 0:
            argv += ["-Z", str(secure_rerip_matches)]
        # `-O`: read into the disc's lead-in/lead-out instead of zero-padding
        # the offset-shifted edge samples. Opt-in (Settings "Overread") and
        # drive-dependent — cyanrip's own help warns it "may freeze if
        # unsupported by drive". Flag verified against BOTH the deployed
        # 0.9.3.1 and master (2026-07-21): the letter is `-O`; the `-x` that
        # older project notes named does not exist in cyanrip's getopt at all,
        # so passing it would abort every rip.
        if force_overread:
            argv.append("-O")
        # `-S <speed>`: cap the drive's read speed for this pass. Only passed when
        # a positive speed is requested (> 0); 0 means "let the drive pick" (its
        # maximum), so the default fast rip omits `-S` entirely. The adaptive
        # ladder (read_speed_ladder.py) feeds progressively slower values here on
        # a re-rip of a marginal disc. Up to the fork's `.27` a drive that refused
        # `-S` made cyanrip ABORT the rip (EINVAL; the BDR-209D, 2026-07-01), so the
        # ladder sends one only where the log shows that it is safe, and stops once
        # a pass shows it did nothing (`read_speed_lock`, TASKS R456).
        if read_speed > 0:
            argv += ["-S", str(read_speed)]
        # `-l <comma-list>`: rip ONLY these (1-based) track numbers. Used by the
        # per-track auto-fix re-rip, which re-reads just the unstable track(s) with
        # a harder `-Z` instead of re-ripping the whole disc (cheap, and needs no
        # speed change — the lever that works on a speed-locked drive). Empty =
        # rip the whole disc, so a normal rip omits `-l` entirely.
        if only_tracks:
            wanted = _tracks_on_disc(only_tracks, disc_track_total)
            argv += ["-l", ",".join(str(n) for n in wanted)]
        # Always -N: the GUI is the single metadata source (see docstring).
        # `unknown` just means the GUI has placeholder tags instead of MB
        # ones — either way cyanrip itself stays offline.
        del unknown
        argv.append("-N")
        # `--consumer <name>/<version>`: who drove the rip, recorded verbatim in
        # cyanrip's logfile with their own note that they *cannot verify* the claim
        # (round 7 lap 4 §7). Together with their `Handshake:` line it lets anyone
        # holding only the log answer "which pair produced this, and had they
        # agreed?" without either repository.
        #
        # **Sent only to a build known to accept it**, and that gate is not
        # cosmetic. cyanrip exits non-zero on an unrecognised option, and every
        # availability probe in this codebase reads a non-zero exit as *"the tool is
        # not installed"* — so sending it to the pinned r2 build would make the app
        # report a working ripper missing. That is the round-5 `-V` blocker in the
        # opposite direction: there we sent a flag upstream had removed, here we
        # would send one the approved build has not gained.
        #
        # Caught before shipping by `tests/test_argv_surface_agreement.py`, which
        # diffed it against the newest published flag table and refused it. The
        # capability lives in `fork_source.accepts_consumer_flag`, keyed on the
        # BUILD TAG rather than the version string — the fork's version is
        # deliberately upstream's plus build metadata, so it cannot be ordered.
        argv += consumer_args_for_build(ripper_build_tag)
        # `--prefer-disc-isrc` (`.24`, round 35, TASKS R20): the disc's own ISRC,
        # where it has one, over the MusicBrainz code `-t` passes below. Under the
        # SAME gate as `--consumer` and for the same reason: cyanrip refuses an
        # option it does not know, so a build that lacks it would read as a
        # ripper that is missing. Sent only when the setting asks for it AND the
        # build's contract lists it; withheld for an unknown build.
        if prefer_disc_isrc:
            argv += prefer_disc_isrc_args_for_build(ripper_build_tag)
        # `--prefer-accuraterip-match` (`.27`): at the `-Z` repeat limit, keep the
        # read AccurateRip matches, on every rip whose build lists it (no setting;
        # it changes nothing before the limit). `--reread-time-limit` (`.28`, round
        # 39): the securing pass's time budget; its range, `-Z` rule and gate are
        # `reread_time_limit_args.py`. The verified-read chase covers the rest.
        argv += prefer_accuraterip_match_args_for_build(ripper_build_tag)
        argv += reread_time_limit_args(
            ripper_build_tag, reread_time_limit_s, secure_rerip_matches
        )
        # `.31`'s rule (round 39): the securing pass reads on past an agreement
        # AccurateRip rejects; range, `-Z` rule and gate in its own module.
        argv += reread_until_accuraterip_args(
            ripper_build_tag, reread_until_accuraterip, secure_rerip_matches
        )
        # `.37` (round 44): `--overwrite-existing` only with our guard's consent or
        # on our own re-read, and `--lock-tray` on every app rip; each only to a
        # build that lists it. The routes and gates: `drive_flags_args.py`.
        argv += overwrite_existing_args(ripper_build_tag, overwrite_existing)
        argv += lock_tray_args(ripper_build_tag, lock_tray)
        # `.39` rebuilt (round 46 lap 3 S4): the rip's stop file, so *Stop this
        # track* can end one track's reads and the rip goes on. Its checks (an
        # absolute path in no home folder, the log is signed: R392) and gate:
        # `stop_track_file_args.py`; a build that does not list it gets nothing.
        argv += stop_track_file_args_for_build(ripper_build_tag, stop_track_file)
        # Checked once: `-c` and the %N/%M template tokens below read the same
        # position, so a folder name cannot disagree with the disc tags.
        position = _disc_position(metadata)
        if position is not None:
            argv += ["-c", f"{position[0]}/{position[1]}"]
        argv += _metadata_args(metadata, release_id, disc_track_total)
        # Naming: translate Platterpus's %-token templates to cyanrip schemes.
        # The directory part (before the last "/") becomes -D, the filename
        # part -F — cyanrip renders {tokens} from the -a/-t tags above and
        # sanitizes tag values, so a "/" typed IN a template still nests
        # while a "/" inside an album title doesn't.
        # The split and the pre-expansion live in `_path_schemes`, which the
        # overwrite guard reaches through `album_folder_scheme`: the folder it
        # checks before a rip is the `-D` computed here, by the same code, rather
        # than a second prediction that could drift from it (it did, twice: it
        # read the disc template, since removed, and it assumed disc 1 of 1).
        folder_scheme, file_scheme = _path_schemes(
            track_template, metadata, position, disc_track_total
        )
        if folder_scheme is not None:
            argv += ["-D", folder_scheme]
        if file_scheme is not None:
            argv += ["-F", file_scheme]
        # NAME_MAX (TASKS R88): refuse a rip whose folder, log or track file name
        # would be too long. A build before `.28` does not cut one, so the track was
        # read in full and then could not be created; a later one does, and then only
        # the names we add an ending to, or no cut can help, are refused. The track
        # table says this to the person before Start; this is the backstop for every
        # other route to the ripper, rendered from the schemes just computed.
        from platterpus.adapters.cyanrip_name_lengths import (
            assert_names_fit,  # imports this module, so it is imported here
        )
        from platterpus.adapters.cyanrip_shared_names import assert_no_shared_name

        assert_names_fit(
            track_template,
            metadata,
            disc_track_total=disc_track_total,
            only_tracks=only_tracks,
            ripper_cuts_names=ripper_cuts_names,
        )
        # And a rip that would put two tracks in one file: cyanrip says so in a
        # warning, overwrites one with the other, and ends "yes (2 of 2 tracks)".
        assert_no_shared_name(
            track_template,
            metadata,
            disc_track_total=disc_track_total,
            only_tracks=only_tracks,
        )
        # `-G` UNCONDITIONALLY. It used to be `if not cover_art`, which read as
        # "let the ripper embed art when the user wants art" — but nothing else in
        # the program agrees with that reading. `main_window_rip` calls
        # `cover_art.plan_actions(ripper_fetches_art=False)` with the constant
        # hardcoded, and the GUI does the whole job itself: fetch from the Cover
        # Art Archive, embed via metaflac, save the folder copy, pull the back
        # cover and booklet. So with art turned ON we were suppressing nothing and
        # asking cyanrip to attempt a lookup whose result we would overwrite.
        #
        # `-G` turns off cyanrip's EMBEDDING and nothing else (read from the fork,
        # not its name: cyanrip@174a134:src/cyanrip_encode.c:1293). We embed
        # ourselves, so it is always right. It does NOT silence the log's
        #   "No MusicBrainz release ID at cover art lookup, cannot search Cover Art DB!"
        # (still at line 41 of the round-29 `.18` whole-disc log, `-G` in its argv):
        # that line is the Cover Art DB query's, gated by `-U`
        # (cyanrip@174a134:src/coverart.c:382-392). `cover_art` stays in the
        # signature — it is recorded in the rip plan the log prints — but it does
        # not gate this.
        argv.append("-G")  # we always do cover art ourselves; never the ripper
        # `-U` UNCONDITIONALLY too, from 2026-09-30: it turns off the Cover Art DB
        # query and nothing else. Under `-N` that query cannot succeed (the release
        # ID it needs comes only from cyanrip's own lookup), so every archival log
        # carried its "cannot search Cover Art DB!" line as noise. The fork
        # measured it (their round 30 lap 5 S15): an image rip with `-N -G` and one
        # with `-U` added differ by that one line, every checksum identical, and
        # art given with `-C` still loads. Declared to them in our round 30 lap 6.
        argv.append("-U")
        # `-W` UNCONDITIONALLY, from 0.7.102 (the maintainer, 2026-10-07): keep a
        # pre-emphasised disc's own samples. cyanrip de-emphasises any track the TOC
        # flags unless told not to (cyanrip@ca3f3ea:src/cyanrip_main.c:1816, -W at
        # :1910-1911), altering audio AccurateRip could then never verify; with -W
        # the cue says FLAGS PRE instead (src/cue_writer.c:187-188). Stock 0.9.3
        # accepts -W too, and a disc without the flag is unaffected.
        argv.append("-W")
        # `-j`: cyanrip's own machine-readable diagnostics record, written beside
        # the rip (the child runs with `cwd=output_dir`).
        #
        # **This is the only artifact for one entire failure class, and we shipped
        # without it.** The fork's `PROVIDER-CONTRACT.md` P4: a run refused during
        # ARGUMENT VALIDATION *"opens no logfile at all"*, and for that class the
        # `-j` record is the sole evidence. That is the 2026-08-02 shape, where a
        # `-t 17=` for a 16-track disc made cyanrip refuse a whole rip in two
        # seconds — and until now the only trace on our side was our own capture
        # of its stdout, which is our transcription of their words rather than
        # their record.
        #
        # Added deliberately AFTER the 2026-09-05 acceptance run rather than
        # before it: introducing an argv flag that could not be exercised in this
        # container, hours before an eight-hour unattended run, risks the night for
        # a diagnostic that only helps once something else has failed. Told to the
        # fork in round 15 lap 13 §C7 so it was a decision on the record.
        #
        # Verified before adding, both ways, because `-V` is what happens when a
        # flag is assumed: it is published in their contract (round-15 lap-08
        # artifact, `-j`/`--diagnostics`) AND present in their source at the pin
        # (`cyanrip_main.c:1581`, `GEN_OPT_ONE(... diagnostics, "j" ...)`).
        # `tests/test_argv_surface_agreement.py` keeps that honest from here.
        #
        # A RELATIVE path still, but a UNIQUE one, and the reason the old comment
        # gave was wrong on both halves. It said the child's cwd "is the rip's
        # output directory, so the record lands with the other artifacts and the
        # evidence bundle collects it". The cwd is `output_dir`, the rips ROOT;
        # cyanrip creates the album folder itself from `-D`, one or two levels
        # below. So the record landed above every album folder, the bundler never
        # saw it (0 occurrences in the 2026-09-07 bundle's MANIFEST), and all
        # eight rips of that run wrote the same file in turn.
        #
        # Relative is still right — the album folder is only knowable after the
        # rip, and predicting it is the mistake that cost a finished 14-track rip
        # (CLAUDE.md, the `‹` substitution). What changes is that the name can no
        # longer collide: see `diagnostics_record_name`.
        #
        # Spelled `--diagnostics` since 2026-10-13, from the one home of the
        # spelling: the fork's next build refuses `-j` outright, and every build
        # that takes `-j` takes `--diagnostics` (see `DIAGNOSTICS_FLAG`).
        # Gated since 2026-10-19 (TASKS R30): stock cyanrip refuses every long
        # option, so sending this to it refused every rip. Which builds get it,
        # and why an unread banner still does: `diagnostics_args_for_build`.
        argv += diagnostics_args_for_build(ripper_build_tag)
        # Chokepoint assertion for Critical rule #5. `-N` disables cyanrip's own
        # MusicBrainz lookup, and it is not a preference: without it, a disc the
        # GUI has already resolved sends cyanrip to the network from inside the
        # container (flaky on the target machine) and, on an ambiguous disc,
        # into an INTERACTIVE PROMPT — with no controlling terminal, which hangs
        # the rip until the user cancels.
        #
        # The flag is appended unconditionally above, so this can only fire if
        # someone later makes it conditional. That is exactly when it is worth
        # having: the rule is written in CLAUDE.md and in this method's
        # docstring, and this project has now twice shipped a rule that was
        # stated everywhere and enforced nowhere. Cheap, and it fails at the
        # argv chokepoint rather than as a hung GUI on a user's machine.
        assert_metadata_lookup_disabled(argv)
        assert_no_read_c2(argv)  # the drive scripts' alone (round 44 lap 2 S19)
        # `.38`'s measurement re-reads the disc before the rip; never an app
        # rip's (the fork's round 45 lap 9 S10).
        assert_no_measure_accurate_stream(argv)
        assert_no_stop_disc_at_exit(argv)  # a drive test's start line (R4), not a rip's
        return argv

    def rip(
        self,
        drive: str,
        release_id: str,
        output_dir: Path,
        track_template: str,
        unknown: bool = False,
        cover_art: str = "",
        max_retries: int = 5,
        secure_rerip_matches: int = 0,
        force_overread: bool = False,
        read_offset_override: int | None = None,
        metadata: RipMetadata | None = None,
        disc_track_total: int | None = None,
        read_speed: int = 0,
        only_tracks: tuple[int, ...] = (),
        prefer_disc_isrc: bool = False,
        reread_time_limit_s: int | None = None,
        reread_until_accuraterip: int | None = None,
        overwrite_existing: bool = False,
        lock_tray: bool = False,
        stop_track_file: str = "",
    ) -> RipHandle:
        # cyanrip puts the log and cue in the -D folder, which comes from
        # track_template, so no second template exists for them (TASKS R431).
        # cyanrip rips CD-Rs without a flag and continues past bad tracks by
        # design.
        # Read ONCE and used three times: to gate the argv's flags, to say whether a
        # long folder name is cut, and, on the handle, to read the exit code by the
        # build that ran (`ripper_exit_class`).
        identity = self._observed_identity()
        build_tag = identity.build_tag
        argv = self._build_rip_argv(
            drive,
            unknown=unknown,
            cover_art=cover_art,
            max_retries=max_retries,
            read_offset_override=read_offset_override,
            release_id=release_id,
            track_template=track_template,
            metadata=metadata,
            secure_rerip_matches=secure_rerip_matches,
            force_overread=force_overread,
            read_speed=read_speed,
            only_tracks=only_tracks,
            disc_track_total=disc_track_total,
            prefer_disc_isrc=prefer_disc_isrc,
            reread_time_limit_s=reread_time_limit_s,
            reread_until_accuraterip=reread_until_accuraterip,
            overwrite_existing=overwrite_existing,
            lock_tray=lock_tray,
            stop_track_file=stop_track_file,
            # WITHOUT THIS, `--consumer` IS NEVER SENT — ON ANY BUILD.
            #
            # `_build_rip_argv` gates the flag on `consumer_tag_for_build(ripper_build_tag)`
            # and defaults that tag to `""`, so an unknown build gets no gated flags, the
            # safe default "rather than something a caller must remember", and then **no
            # caller remembered**: the feature was dead from the argv's point of view.
            # `consumer_tag_for_build`, `accepts_consumer_flag`, the build allowlist and
            # `assert_consumer_tag_is_sane` were all built and tested around a value nothing
            # supplied. Every rip in the project's history logged `Consumer: not identified
            # (no --consumer given)`; the 2026-08-04 rig artifact is where that became
            # visible, because the fork prints the field.
            #
            # `_observed_build_tag()` is best-effort: an unreadable banner yields `""`,
            # which withholds it. It runs on the worker's thread, never the GUI's.
            ripper_build_tag=build_tag,
            ripper_cuts_names=cuts_long_names(identity.version),
        )
        # cyanrip writes under the current directory (its -D/-F schemes are
        # relative), so run it from the output dir.
        output_dir.mkdir(parents=True, exist_ok=True)
        log.info("cyanrip rip starting: %s (cwd=%s)", " ".join(argv), output_dir)
        process = subprocess.Popen(  # noqa: S603 — argv from the chokepoint builder, a list, no shell
            argv,
            cwd=str(output_dir),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            start_new_session=True,
        )
        return RipHandle(process=process, build_tag=build_tag)

    # --- Misc ---

    def version(self) -> str:
        """cyanrip's version banner, e.g. ``cyanrip 0.9.3.1 (release)``.

        ``strict=True`` — a non-zero exit must NOT come back as a string. The only
        consumer is the ``--doctor`` backend-routing check (`preflight.
        check_backend_routing`), which treats a returned string as proof that the
        host → Distrobox → cyanrip chain works and prints it as "the version". A
        broken chain that exits non-zero while printing an error therefore
        *passed* that check, which is a false PASS on the most failure-prone link
        in the app; only the adapter can see the exit code, so only the adapter
        can close that hole.

        **Which flag prints the version is version-dependent, so we try both.**
        0.9.3.x has a hand-rolled ``case 'V':``; 0.9.4-rc1 and the Platterpus fork
        use the generic ``genopt`` parser, which special-cases only
        ``-v``/``--version`` and rejects ``-V`` as an unparseable argument with
        exit 1. Sending only ``-V`` therefore made a perfectly working fork build
        look like a broken container to this method and to ``--doctor``. Order and
        rationale live in :mod:`platterpus.cyanrip_cli`.

        A non-zero exit from the LAST flag still raises, which is the hole this
        method was written to close: a broken wrapper/container that exits
        non-zero while printing an error must not come back as "the version".
        The raised `RipError` carries cyanrip's own first output line, and
        ``_run`` has already logged the full output.
        """
        last_error: RipError | None = None
        for flag in VERSION_FLAGS:
            try:
                # Its own slot (`rip_backend.RIPPER_VERSION_PROBE`), not the disc
                # probe's: a rescan's cancel must not kill a rip's build-tag read,
                # and an overlapping version probe must not hide a disc probe
                # from that cancel (the rig, 2026-11-05).
                return self._run([flag], strict=True, slot="version").strip()
            except ProbeCancelled:
                # OUR cancel ended this flag's run: stop, do not try the next
                # flag. Trying it spawned a fresh child the cancel did not cover
                # (its watermark scopes it to runs already issued), so a cancelled
                # version probe carried on as if nothing had happened, which is
                # the cancel-that-does-not-stop CLAUDE.md rule 9 forbids. Found
                # 2026-11-05 by revert-probing the version probe's own slot.
                raise
            except RipError as exc:
                last_error = exc
        assert last_error is not None  # noqa: S101 — narrows for mypy; VERSION_FLAGS is a non-empty constant
        raise last_error

    def verify_log(
        self, log_path: str | Path, *, writer_finished: bool = True
    ) -> LogVerification:
        """Run ``cyanrip --verify-log`` over a log cyanrip wrote.

        Delegates to the `ripper_log_verify` adapter so the classification (and its
        tri-state) lives in one testable place rather than inside this class, which
        needs a real binary to exercise. BLOCKING; the rip worker calls it off the
        GUI thread and the verdict travels into the report as data.

        ``writer_finished`` is passed straight through — this class does not get to
        decide it, because the fact belongs to whoever watched the ripper's output
        end. Forwarding rather than re-deriving is the one-predicate-many-callers
        rule; a second guess at it here is a second thing to drift.
        """
        # The build tag is what decides whether a non-zero exit is evidence against
        # the LOG or evidence the flag was rejected (lap 12 J4). Taken from the
        # ripper's own banner rather than from anything we remember about the install
        # — provenance derivable from the artifact, rule 12.
        return verify_rip_log(
            log_path,
            self._binary,
            build_tag=self._observed_build_tag(),
            writer_finished=writer_finished,
        )

    def _observed_identity(self) -> RipperIdentity:
        """What this binary's version banner says it is, its number and build tag.

        Best-effort and never raises: an unreadable banner yields the unknown build,
        with ``""`` for both, which every reader takes as *unknown support* and
        therefore as `not_determined`, which is the fail-safe direction.
        """
        try:
            banner = self.version()
        except Exception:  # noqa: BLE001 — a probe must not break a rip's report
            banner = ""
        return identify_from_banner(banner_line(banner))

    def _observed_build_tag(self) -> str:
        """The parenthetical build tag from this binary's version banner, or ``""``."""
        return self._observed_identity().build_tag

    def native_output_formats(self) -> frozenset[str]:
        # cyanrip CAN emit WAV/MP3/WavPack (among others) natively via `-o`. We
        # advertise just the formats the GUI offers; cyanrip supports more
        # (opus/alac/…), out of scope here. Reserved seam (KDD-22): the shipped
        # feature transcodes from cyanrip's FLAC instead (best-practice
        # VBR MP3 + FLAC master), so this isn't consumed for the rip today.
        return frozenset({"flac", "wav", "mp3", "wavpack"})

    def supports_cache_analysis(self) -> bool:
        # cyanrip prints no cache line, but its read engine IS libcdio-paranoia —
        # the same code the standalone `cd-paranoia -A` self-test exercises. So we
        # CAN measure this drive's cache behaviour honestly (KDD-29).
        return True

    def supports_offset_detection(self) -> bool:
        # cyanrip's `-f` finds the drive's offset against AccurateRip (TASKS
        # R150, PLANNING KDD-50); `find_offset` below runs it.
        return True

    def find_offset(self, device: str) -> int:
        """Measure ``device``'s read offset with ``cyanrip -N -d <device> -f``.

        Needs an audio CD that is in AccurateRip. Returns the offset only when the
        search FINISHED and at least two of the disc's tracks agreed
        (`parsers.cyanrip_offset_search.accept`, PLANNING KDD-50); raises
        :class:`RipError` with a sentence for the user otherwise. Blocks for as
        long as the search reads (minutes), so it runs on the setup worker's
        thread, in its own killable slot, which :meth:`cancel_setup` stops.

        **Why it was not implemented until 2026-11-25.** An earlier version
        scraped ``offset…N`` from the output, latched onto the wrong line and
        returned 0, which overrode the drive list's correct +667. The reader now
        takes cyanrip's own summary line only, the one section O of the
        acceptance run has graded against +667 since 2026-10-07, and the ledger
        (`drive_profiles.reconcile_offset`) never lets a found value replace one
        the user typed or one already confirmed.
        """
        from platterpus.parsers import cyanrip_offset_search

        args = offset_search_args(device)
        # The rip chokepoint's metadata rule holds for this route too (Critical
        # rule #12): `-N` is in the argv, checked rather than assumed.
        assert_metadata_lookup_disabled(["cyanrip", *args])
        rc, combined = run_capture(
            "cyanrip",
            self._binary,
            args,
            timeout=OFFSET_SEARCH.whole_run_s,
            stdin_devnull=True,
            slot="offset",
            moving=StillMoving(OFFSET_SEARCH),
        )
        found = cyanrip_offset_search.parse_found_offset(combined)
        decision = cyanrip_offset_search.accept(found)
        log.info(
            "cyanrip -f on %s: exit %d, offset %s, %d track(s) agreed, saved: %s",
            device or "(default drive)",
            rc,
            found.offset,
            found.confidence,
            decision.offset is not None,
        )
        self._offset_detail: str = (
            f"{decision.agreeing_tracks} of this disc's tracks agreed"
            if decision.offset is not None
            else ""
        )
        if decision.offset is None:
            raise RipError(decision.reason)
        return decision.offset

    def read_drive_declarations(self, device: str) -> DeclarationsReading:
        """The drive's declarations, read by ``adapters/drive_declarations_probe`` (R152)."""
        from platterpus.adapters import drive_declarations_probe

        return drive_declarations_probe.probe(
            self._binary, device, self._observed_build_tag()
        )

    def supports_speed_check(self) -> bool:
        return True  # `-S`, and `--stop-track-file` from `.39`; the probe asks which

    def check_read_speed(
        self,
        device: str,
        on_step: Callable[[str], None],
        should_stop: Callable[[], bool],
    ) -> SpeedCheckReading:
        """Timed reads by ``adapters/speed_check_probe`` (TASKS R457)."""
        from platterpus.adapters import speed_check_probe

        return speed_check_probe.check(
            self._binary,
            device,
            self._observed_build_tag(),
            on_step=on_step,
            should_stop=should_stop,
        )

    def cache_analysis_probe(self) -> str:
        # Setup keeps `cd-paranoia -A`'s verdict as the cache-defeat source (R151).
        return "cd-paranoia -A"

    def offset_search_detail(self) -> str:
        """How many tracks agreed in the last :meth:`find_offset` that succeeded."""
        return getattr(self, "_offset_detail", "")

    def analyze_drive(self, device: str) -> bool | None:
        """Measure whether ``device`` defeats its audio cache, via cd-paranoia.

        Delegates to the ``cache_probe`` adapter (``cd-paranoia -A``), whose read
        engine is the same libcdio-paranoia cyanrip uses — so its verdict speaks
        for cyanrip's own reads (KDD-25/KDD-29). Returns True (cache defeated /
        absent), False (explicitly cannot be defeated), or None (couldn't tell —
        rendered "(unknown)", never forged). Never raises: a missing cd-paranoia
        or a probe error is a None verdict, not a crash. Runs off the GUI thread
        (the setup worker calls it); the probe is timeout-bounded, and cd-paranoia
        is already in the force-stop reader list so a wedged probe is killable.
        """
        from platterpus.adapters import cache_probe

        result = cache_probe.probe_cache_defeat(device)
        # Keep WHY an unknown verdict happened so the wizard can tell the user
        # which problem it was (missing tool / timeout / unrecognised report)
        # instead of one undiagnosable "could not be determined". Stored rather
        # than returned so `analyze_drive`'s `bool | None` ABC contract is
        # untouched; read back via `cache_analysis_detail()` on the same worker
        # thread, and only one setup run happens at a time.
        self._cache_detail: str = cache_probe.describe(result)
        return result.defeat

    def cache_analysis_detail(self) -> str:
        """Why the last :meth:`analyze_drive` returned ``None`` (``""`` if it didn't)."""
        return getattr(self, "_cache_detail", "")

    def cancel_setup(self) -> None:
        """Stop an in-progress :meth:`analyze_drive`. Non-blocking (GUI thread).

        This override is the fix for a three-way documentation lie: the base class's
        ``cancel_setup`` is a concrete **no-op**, this backend never overrode it,
        and yet ``DriveSetupWorker.cancel`` called it while both that worker's
        docstring and ``drive_setup_dialog`` claimed it "SIGTERM/SIGKILLs the
        subprocess". So closing the drive-setup dialog left ``cd-paranoia -A``
        running — up to its 600 s ceiling — with the disc spinning and the drive's
        physical eject button ignored, because a read holds the device.

        It stops :meth:`find_offset` too (2026-11-25): ``cyanrip -f`` runs in its
        own slot, and its child is killed with its process group.
        """
        from platterpus.adapters import cache_probe
        from platterpus.adapters.rip_backend import (
            DECLARATIONS_PROBE,
            OFFSET_SEARCH_PROBE,
            SPEED_PROBE,
        )

        cache_probe.cancel_active_probe()
        OFFSET_SEARCH_PROBE.cancel()
        DECLARATIONS_PROBE.cancel()
        SPEED_PROBE.cancel()

    def _run(
        self,
        args: list[str],
        timeout: float = _INFO_TIMEOUT_S,
        *,
        strict: bool = False,
        slot: ProbeSlot = "info",
        moving: StillMoving | None = None,
        foreseen: Callable[[str], bool] | None = None,
    ) -> str:
        """Run a cyanrip info/version probe and return its combined output.

        **The exit code and the error text used to be discarded entirely**, and that
        was the single worst diagnostic hole in the app (audit, 2026-07-29): a
        non-zero `cyanrip -I` — permission denied on the device, a dead `ripping`
        container, a broken host export — produced an empty ``DiscInfo``, which the
        GUI renders as *"this disc isn't in MusicBrainz"* and follows with the
        unknown-album dialog. The user is told the wrong thing about the wrong
        subsystem, and **nothing is written to the log**, so a bug report contains no
        evidence at all. That directly violates the project's own convention: capture
        a dependency's stderr/stdout and log it, never swallow it.

        So a non-zero exit is now always logged with the tool's own words. ``strict``
        additionally raises :class:`RipError`, which is what a caller wants when
        degrading silently would mislead. **Both** of this class's probes ask for it:
        the disc probe (an empty ``DiscInfo`` reads as "unknown disc") and the
        version probe (a returned string reads as "the ripper works" — see
        :meth:`version`). The lenient default remains for a caller that genuinely
        wants best-effort text, but note that no such caller exists today, and the
        two that did mislead the user both got here by taking it: swallowing a
        failure is the easy mistake, so ask for ``strict=False`` by name and say why.

        Note ``stderr`` is folded into the returned text by ``run_capture``, so a
        build that prints its banner there is unaffected by the strictness — what is
        checked is the exit *code*, not which stream spoke.

        ``slot`` is the killable slot the child runs in (``run_capture``): the
        disc probe takes the default, the version probe passes ``"version"``.
        ``moving`` judges the run by whether the drive answers, and ``foreseen`` knows
        a refusal the caller has an answer to (both ``run_capture``).
        """
        rc, combined = run_capture(
            "cyanrip",
            self._binary,
            args,
            timeout=timeout,
            stdin_devnull=True,
            slot=slot,
            moving=moving,
            foreseen=foreseen,
        )
        if rc != 0:
            # Bounded: cyanrip can dump a lot on a bad disc, and the log is a
            # rotating file a bug report has to stay readable. More of the end than
            # of the start, because what stopped it is what it printed last (until
            # 2026-12-28 this kept the first 600 characters alone, TASKS R473).
            detail = (
                bounded_chars(combined.strip(), head=300, tail=900) or "(no output)"
            )
            log.warning(
                "cyanrip exited %d for args %s — its output was: %s",
                rc,
                " ".join(args),
                detail,
            )
            if strict:
                # Its own failure sentence with the next step it gave, when it gave
                # one we recognise; else its first line, as always.
                said = (
                    ripper_failure_words(combined) or first_own_line(detail) or detail
                )
                raise RipError(
                    f"cyanrip failed (exit {rc}). It said: {said}"
                    if detail != "(no output)"
                    else f"cyanrip failed (exit {rc}) with no output"
                )
        return combined


def _read_sysfs(path: Path) -> str:
    """Read a one-line sysfs attribute, stripped; "" if unreadable."""
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return ""


# --- Metadata feed (-a / -t) -------------------------------------------------


#: Prefix for cyanrip's `-j` diagnostics record. The full name carries a
#: per-rip stamp — see :func:`diagnostics_record_name`.
#:
#: **This was a FIXED name until 2026-09-07, on a reason that was wrong twice.**
#: The old comment said *"the directory is already per-rip"*. It is not: cyanrip
#: is spawned with ``cwd=output_dir`` (the rips ROOT) and creates the album
#: folder itself from ``-D``, so a relative path lands in the root, ABOVE every
#: album folder. Derived from the rig run of 2026-09-07, whose own app log
#: records ``cwd=~/Music/rips`` for all eight rips.
#:
#: Two consequences, both measured in that run's bundle:
#:
#: * **Every rip overwrote the previous one's record.** Eight rips, one file.
#:   The name was chosen for predictability and produced a single mutable slot.
#: * **The evidence bundle never collected it.** The other half of that comment
#:   claimed the record *"lands with the other artifacts and the evidence bundle
#:   collects it under the existing .json allowlist"*. `cyanrip-diagnostics`
#:   appears **0 times** in that bundle's ``MANIFEST.txt`` — not collected, and
#:   not refused either, because it was never in a directory the bundler reads.
#:
#: A stamp fixes the overwrite and, with it, a race the same run made real: F1
#: below left an abandoned reader running for 15 minutes alongside later rips, so
#: two live cyanrips shared one output root and would have shared one record.
#:
#: It does NOT put the record with the artifacts, and nothing moves it there: a
#: rip leaves only its .log, .cue and .platterpus.json in the album folder (the
#: maintainer, 2026-09-27). Each rip's report bundle collects it from the rips
#: root by name (`diagnostics_record`); embedding it in the report is next.
DIAGNOSTICS_RECORD_PREFIX: Final[str] = "cyanrip-diagnostics"


def diagnostics_record_name(moment: datetime | None = None) -> str:
    """``cyanrip-diagnostics-<UTC stamp>.json`` — unique per rip.

    The stamp is passed in (or taken as UTC now) rather than read from a clock
    deep inside the argv builder, so a test can pin the name.
    """
    when = moment or datetime.now(UTC)
    return f"{DIAGNOSTICS_RECORD_PREFIX}-{when.strftime('%Y%m%dT%H%M%SZ')}.json"


def _escape_meta_value(value: str) -> str:
    """Make a tag value safe for cyanrip's ``key=value:key=value`` strings.

    **A literal ``:`` is escaped as ``\\:`` — it is NOT replaced any more.**
    (Changed round 7 lap 31, after the fork measured the escape and we verified
    why our old reason for distrusting it had expired.)

    The history matters, because the workaround this replaces was correct when it
    was written. cyanrip runs the blob through ``append_missing_keys()`` *before*
    ``av_dict_parse_string()``, and that pre-splitter **used to split on ``:``
    naively** — so a backslash-escaped colon did not survive it, and a real user's
    album came out as the folder ``Every Breath You Take∶album_artist= The
    Classics`` (2026-06-27). We substituted U+2236 RATIO instead and repaired the
    real colon afterwards in a post-rip ``metaflac`` pass. That pass stayed as a net
    until 2026-12-28 (TASKS R338), when four Full acceptance runs on the test drive
    (0.6.66b1 to 0.7.104) had read ``:`` back from every file of an album with one in
    its title, and the net had changed none of them.

    **What changed is their code, not our opinion of it.** ``append_missing_keys``
    is now escape-aware, in *both* trees — verified by reading them, not by taking
    the claim:

        /* ... minding "\\:" and "\\=" escapes, which the dictionary parser
         * will consume later */
        if (esc) { esc = 0; }
        else if (c == '\\') { esc = 1; }

    That appears in ``src/naming.c`` on the fork **and on upstream ``master``**,
    and ``av_dict_parse_string(&ctx->meta, copy, "=", ":", 0)`` — whose backslash
    handling is FFmpeg's, via ``av_get_token`` — is identical in both. So the
    escape is not a fork feature and this is safe across the whole cyanrip line,
    which is the fact that decided it: a capability only the fork had would have
    needed gating on the build tag.

    **What this fixes.** The substitute leaked into two artifacts we do not write:
    cyanrip's ``.cue`` ``TITLE`` and its log's ``album:`` field both carried
    ``∶`` where the real title has ``:``. We repaired the FLAC tags and our own
    EAC-style log and could never repair those two. Now nothing needs repairing —
    the real colon goes in and comes back out.

    **The folder name does not change**, because cyanrip still sanitises ``:`` out
    of *paths* itself, which is where U+2236 came from in the first place.

    Other tokenizer-special characters (``\\ = '``) keep their backslash, which
    ``av_get_token`` honours and the pre-splitter now also respects.
    """
    out: list[str] = []
    for ch in value:
        if ch in "\\='" or ch == ":":
            out.append("\\")
        out.append(ch)
    return "".join(out)


def _reject_path_reference_values(meta: RipMetadata) -> None:
    """Refuse metadata that cyanrip would turn into a ``.``/``..`` path segment.

    **Output-to-dependency validation** (CLAUDE.md: check the arguments against
    the tool's contract before invoking it). Four of these values are not only
    tags — cyanrip substitutes them into the naming schemes we pass as ``-D`` /
    ``-F``, so each becomes one folder or file name. cyanrip sanitises the
    characters that are *illegal* in a Linux path segment (``/`` → ``∕``, ``:``
    → ``∶`` — docs/dependency-contracts.md) but nothing maps ``.`` or ``..``,
    which POSIX reserves to mean *this* and *the parent* directory. An album
    titled ``..`` therefore made ``-D`` resolve above the output directory and
    the rip landed outside the folder the user chose.

    This is the backstop, not the user-facing check: the track table refuses
    these values with a specific message before Start (``TrackTable.validate``).
    Raising here rather than silently rewriting the value keeps the documented
    contract that an unusable name **fails the rip loudly** — and matches the
    project's refusal to re-sanitise cyanrip's names behind its back (Critical
    rule #3). Values that aren't path-bearing (genre, barcode, ISRC…) are not
    checked: they only ever become tags.
    """
    from platterpus.settings_validation import path_reference_issue, path_segment_issue

    # The year reaches a path through `%y` (cyanrip's `{date}`) but is a tag first,
    # so only its directory-reference half is refused here; its control
    # characters are replaced below, as D14 rules for tags.
    year_problem = path_reference_issue("Year", meta.year)
    if year_problem:
        log.error("refusing to start a rip: %s (value=%r)", year_problem, meta.year)
        raise RipError(year_problem)
    checks: list[tuple[str, str]] = [
        ("Album artist", meta.album_artist),
        ("Album title", meta.album_title),
    ]
    for track in meta.tracks:
        checks.append((f"Track {track.number} title", track.title))
        checks.append((f"Track {track.number} artist", track.artist))
    for label, value in checks:
        problem = path_segment_issue(label, value)
        if problem:
            log.error("refusing to start a rip: %s (value=%r)", problem, value)
            raise RipError(problem)


def _tracks_on_disc(
    only_tracks: tuple[int, ...], disc_track_total: int | None
) -> tuple[int, ...]:
    """The ``-l`` track list, range-checked against the disc being ripped.

    cyanrip validates ``-l N`` against the disc's real track count and refuses
    the WHOLE rip on one out of range (provider contract,
    ``round-26-lap-01-provider-contract-g37f946b.md:115``) — the ``-t 17=``
    failure of 2026-08-02 in a different flag. The numbers come from the track
    table, whose rows come from the MusicBrainz release, not from the disc, so a
    medium listing more tracks than the disc has put an unrippable ``-l`` one
    tick away (TASKS ``conv.argv-range``).

    Surplus numbers are dropped with a warning, as ``-t`` drops surplus tags:
    they name tracks the disc does not have. If NONE is on the disc the rip is
    refused, because dropping ``-l`` entirely would mean "rip the whole disc",
    which is not what was asked.
    """
    if not disc_track_total:
        log.warning(
            "the -l track range check did NOT run: the disc's track total is "
            "unknown, so the track list %s goes to cyanrip unchecked",
            list(only_tracks),
        )
        return only_tracks
    on_disc = tuple(n for n in only_tracks if 1 <= n <= disc_track_total)
    dropped = [n for n in only_tracks if not 1 <= n <= disc_track_total]
    if dropped:
        log.warning(
            "not asking cyanrip for track(s) %s: the disc has %d track(s), and "
            "cyanrip refuses the whole rip on an out-of-range -l",
            dropped,
            disc_track_total,
        )
    if not on_disc:
        raise RipError(
            f"None of the selected tracks ({', '.join(map(str, only_tracks))}) is on "
            f"this disc, which has {disc_track_total} track(s). Rescan the disc, or "
            f"choose tracks from 1 to {disc_track_total}."
        )
    return on_disc


def _disc_position(metadata: RipMetadata | None) -> tuple[int, int] | None:
    """The disc's ``(number, total)`` when usable, else ``None`` (logged).

    It feeds cyanrip's ``-c <disc>/<totaldiscs>`` and the ``%N``/``%M`` template
    tokens, from one check, so a folder name cannot disagree with the disc tags.

    **Why a dedicated flag instead of an ``-a disc=…`` tag.** Platterpus used to
    fold the disc number into the album tag string as ``disc=2/3``. cyanrip
    passes an ``-a`` value through verbatim, and ffmpeg's Vorbis-comment writer
    maps the key ``disc`` to ``DISCNUMBER`` — so the FLAC ended up carrying the
    single tag ``DISCNUMBER=2/3``. That is the **ID3** convention, not the
    Vorbis one: a strict reader wants an integer in ``DISCNUMBER`` and the total
    in its own field, so "2/3" reads as either a malformed number or the literal
    string, and ``totaldiscs`` was lost outright.

    cyanrip already has the right seam for this — ``-c disc/totaldiscs``
    (``cyanrip_main.c``: ``GEN_OPT_ONE(… disc, "c" …)``) — which parses the slash
    itself and sets **two separate integer keys**, ``disc`` and ``totaldiscs``
    (``av_dict_set_int(&ctx->meta, "disc", discnumber, 0)`` /
    ``… "totaldiscs", totaldiscs …``). That produces the Vorbis-correct shape,
    and it also feeds cyanrip's ``{if #totaldiscs# > #1# CD|disc|}`` log/cue name
    schemes, so two discs of a set ripped into one folder no longer both try to
    write ``Album.log``. (Safe for us: the rip worker finds the ripper's log by
    globbing ``*.log`` in the rip folder, not by reconstructing its name.)

    Single-disc releases get ``-c 1/1`` rather than nothing. EAC and Picard both
    write ``DISCNUMBER``/``TOTALDISCS`` on a one-disc album, so emitting them
    keeps a library uniform instead of having the field appear only on box sets —
    and cyanrip's name schemes are guarded on ``totaldiscs > 1``, so no filename
    changes for the common case.

    **Range-checked here, at the argv chokepoint.** cyanrip *refuses the whole
    rip* on a bad value — ``Invalid discnumber``, ``Invalid totaldiscs``, and
    ``discnumber %i is larger than totaldiscs %i`` all ``return 1`` before a
    single sector is read. These numbers come from a metadata service, i.e. from
    something other than the disc in the drive, which is exactly the category
    CLAUDE.md requires be range-checked before it becomes an argument. This is
    the same defect shape as the ``-t 17=`` on a 16-track disc that killed a real
    rip in two seconds (docs/testing.md §5.m): an out-of-range value we could
    have caught, handed to a tool that treats it as fatal. When the numbers are
    not usable ``-c`` is dropped and the reason logged — losing a disc tag is survivable,
    losing the rip is not.
    """
    meta = metadata or RipMetadata()
    number = meta.disc_number
    total = meta.total_discs
    if not isinstance(number, int) or not isinstance(total, int):
        log.warning(
            "not passing -c: disc position is not a pair of integers (%r/%r)",
            number,
            total,
        )
        return None
    if number < 1 or total < 1 or number > total:
        log.warning(
            "not passing -c: disc %r of %r is not a usable disc position "
            "(cyanrip refuses the entire rip on an out-of-range -c)",
            number,
            total,
        )
        return None
    return number, total


def _metadata_args(
    metadata: RipMetadata | None,
    release_id: str,
    disc_track_total: int | None = None,
) -> list[str]:
    """Build the ``-a``/``-t`` arguments from the GUI's metadata.

    Empty fields are skipped; with no usable metadata at all this returns
    [] and cyanrip just rips untagged (the unknown-disc post-tagging path
    still applies). The release MBID is recorded as a plain tag so the rip
    is traceable to the release the user picked.
    """
    args: list[str] = []
    album_pairs: list[str] = []
    meta = metadata or RipMetadata()
    # Before anything is turned into argv: no value that becomes a path segment
    # may be a directory reference. See _reject_path_reference_values.
    _reject_path_reference_values(meta)
    # The seven tag-only values (genre, label, ISRC…) come from MusicBrainz and
    # cannot be edited, so a control character in one is REPLACED with a space
    # rather than refused (maintainer decision D14). Done here, at the chokepoint,
    # so nothing reaches cyanrip unreplaced; the rip-finish path records the same
    # fixes in the report (`disc.tag_control_characters_replaced`).
    from platterpus import tag_hygiene

    cleaned = tag_hygiene.clean_tag_only_fields(meta, release_id)
    meta, release_id = cleaned.metadata, cleaned.release_id
    for fixed in cleaned.fixes:
        log.warning(
            "replaced %d control character(s) with a space in the %s tag "
            "(MusicBrainz data; not editable, so not refused)",
            fixed.replaced,
            fixed.field,
        )
    if meta.album_title:
        album_pairs.append(f"album={_escape_meta_value(meta.album_title)}")
    if meta.album_artist:
        album_pairs.append(f"album_artist={_escape_meta_value(meta.album_artist)}")
    if meta.year:
        album_pairs.append(f"date={_escape_meta_value(meta.year)}")
    if meta.genre:
        album_pairs.append(f"genre={_escape_meta_value(meta.genre)}")
    # NOTE: the disc number is deliberately NOT in `-a`. It goes through
    # cyanrip's own `-c` flag — see `_disc_position`, which explains why.
    # Release identifiers, Picard-style Vorbis keys, so the archived files carry
    # the disc's canonical IDs. Escaped like every other value (the -a colon-split
    # trap — a catalog number can contain a colon).
    if meta.catalog_number:
        album_pairs.append(f"catalognumber={_escape_meta_value(meta.catalog_number)}")
    if meta.barcode:
        album_pairs.append(f"barcode={_escape_meta_value(meta.barcode)}")
    if meta.label:
        album_pairs.append(f"label={_escape_meta_value(meta.label)}")
    if release_id:
        album_pairs.append(f"musicbrainz_albumid={_escape_meta_value(release_id)}")
    if album_pairs:
        args += ["-a", ":".join(album_pairs)]
    # **WHEN THE GUARD BELOW CANNOT RUN, SAY SO.** It is conditional on
    # `disc_track_total`, and two UI callers pass
    # `getattr(self, "_current_num_tracks", 0) or None` — so an unknown count
    # makes the range check silently not happen, on the one path where an
    # out-of-range `-t` costs the whole rip. That is *can this check be satisfied
    # by finding nothing?* applied to a guard rather than a test: a skipped check
    # and a passed check look identical in the log.
    #
    # Deliberately a LOG LINE and not a refusal. Dropping tags or failing the rip
    # because we do not know the track count would trade a rare defect for a
    # common one, and this file already records the reasoning for not touching
    # the argv path before an unattended run. What the log gains is the ability to
    # tell "the numbers were checked" from "the numbers were never checkable".
    if not disc_track_total and any(
        isinstance(track.number, int) for track in meta.tracks
    ):
        log.warning(
            "the -t track-number range check did NOT run: the disc's track total "
            "is unknown, so %d track tag(s) go to cyanrip unchecked. An "
            "out-of-range -t makes it refuse the whole rip (docs/testing.md §5.m)",
            sum(1 for track in meta.tracks if isinstance(track.number, int)),
        )

    for track in meta.tracks:
        # cyanrip REFUSES a -t for a track the disc does not have, and refuses
        # the whole rip with it: "Invalid track number 17, list has 16 tracks!",
        # exit 1, nothing ripped. That happened on real hardware (2026-08-02) —
        # a 4-disc set whose MusicBrainz medium listed 18 tracks against a
        # 16-track disc, so the rip died two seconds in having read nothing.
        #
        # The metadata should never contain those tracks (that root cause is a
        # medium-selection bug upstream of here), but this is the boundary where
        # we hand argv to another program, and CLAUDE.md requires validating
        # against the tool's contract at exactly this point. Dropping the
        # surplus costs a few tags on tracks that do not exist; passing it costs
        # the entire rip.
        if (
            disc_track_total
            and isinstance(track.number, int)
            and track.number > disc_track_total
        ):
            log.warning(
                "dropping metadata for track %s: the disc has only %d track(s), "
                "and cyanrip rejects the whole rip on an out-of-range -t",
                track.number,
                disc_track_total,
            )
            continue
        track_pairs: list[str] = []
        if track.title:
            track_pairs.append(f"title={_escape_meta_value(track.title)}")
        if track.artist:
            track_pairs.append(f"artist={_escape_meta_value(track.artist)}")
        if track.isrc:
            track_pairs.append(f"isrc={_escape_meta_value(track.isrc)}")
        # Classical work and movement tags (TASKS R213): MusicBrainz-only, like
        # the ISRC, already cleaned by `tag_hygiene`. cyanrip puts any key into
        # the track's dictionary (`av_dict_parse_string`,
        # cyanrip@582d50a2:src/cyanrip_main.c:5612-5613) and upper-cases it on
        # the way to the file (`crip_output_tags`, src/utils.h:71-80), so these
        # land as WORK, MOVEMENTNAME, MOVEMENT, MOVEMENTTOTAL and COMPOSER.
        for key, value in track.classical.tag_pairs():
            track_pairs.append(f"{key}={_escape_meta_value(value)}")
        if track_pairs:
            args += ["-t", f"{track.number}={':'.join(track_pairs)}"]
    return args


# --- Platterpus %-token template → cyanrip scheme ----------------------------

# Platterpus's %-tokens → cyanrip's {metadata_key} scheme tokens.
# (cyanrip zero-pads {track} to the disc's width itself, matching %t.)
_TOKEN_MAP: dict[str, str] = {
    "%A": "{album_artist}",
    "%a": "{artist}",
    "%d": "{album}",
    "%n": "{title}",
    "%t": "{track}",
    "%y": "{date}",
}


#: The numeric flags whose ARGUMENT has a real range, and where that range lives.
#: Imported from `settings_validation` rather than restated, because a second copy
#: of a bound is a second thing to drift — and the Settings dialog and the argv
#: must not be able to disagree about what is acceptable.
#:
#: Found 2026-08-06 by `scripts/probe_argv_surface.py`, the black-box self-probe
#: S-9 asks each side to run on its own surface. It measured six unvalidated
#: values reaching the argv: `-r -1`, `-r 2147483648`, `-S 999`, `-S 2147483648`,
#: `-s 2147483648` and `-Z 1000`. Every one is out of the range the Settings
#: dialog enforces, and every one was reachable because **the range was checked at
#: the Settings boundary and nowhere else** — so a hand-edited `config.toml`, a
#: value carried over from a previous disc, or any future caller bypassing Settings
#: sent it straight to a C program. CLAUDE.md says this in as many words: range
#: "must be enforced by code at the argv chokepoint — not merely stated here".
_ARG_RANGES: dict[str, tuple[int, int, str]] = {}


def _load_arg_ranges() -> dict[str, tuple[int, int, str]]:
    """Build the flag→range map lazily, to avoid an import cycle at module load."""
    if not _ARG_RANGES:
        from platterpus.settings_validation import (
            MAX_RETRIES_MAX,
            MAX_RETRIES_MIN,
            OFFSET_MAX,
            OFFSET_MIN,
            READ_SPEED_MAX,
            READ_SPEED_MIN,
            SECURE_REREP_MAX,
            SECURE_REREP_MIN,
        )

        _ARG_RANGES.update(
            {
                "-r": (MAX_RETRIES_MIN, MAX_RETRIES_MAX, "per-track retries"),
                "-S": (READ_SPEED_MIN, READ_SPEED_MAX, "fixed read speed"),
                "-Z": (SECURE_REREP_MIN, SECURE_REREP_MAX, "secure re-read matches"),
                "-s": (OFFSET_MIN, OFFSET_MAX, "read offset correction"),
            }
        )
    return _ARG_RANGES


def assert_output_paths_stay_put(argv: list[str]) -> None:
    """Refuse an argv whose ``-D``/``-F`` scheme writes outside the output folder.

    A leading ``/`` makes cyanrip's output path **absolute** — the rip lands at the
    filesystem root instead of under the chosen folder — and a ``..`` segment climbs
    above it. Both exit 0 and look like a successful rip that has simply gone
    missing.

    **Nothing invalid can reach here today, and that is the point.**
    `settings_validation` refuses such a template at the Settings boundary, a
    hand-edited config is reset to the default on load, and the script runner
    validates its candidate config — three input routes, all guarded, measured
    2026-09-06. `CLAUDE.md` nonetheless requires the *output* half to be "enforced
    by code at the argv chokepoint — not merely stated", and the seam rules add
    that a new route to the ripper re-establishes the guard by **delegating** to
    the chokepoint rather than restating it. This is the edit that adds a fourth
    route and forgets.

    **The decision is not spelled out here.** `naming.path_escape_reason` is the
    one implementation; `settings_validation` calls the same function and phrases
    its own message for a person editing Settings. A second copy of a safety check
    is a second thing to drift.

    Sharpened by the cyanrip fork's round-15 lap 14 §5 item 4, held for round 16:
    an empty path component makes their `-D` absolute and a rip landed in
    `/Some Album`, exit 0. Their change makes the consequence concrete; the argv
    has always been ours to police.

    Separate from :func:`assert_metadata_lookup_disabled` so each failure names one
    cause (S-12). A dangling ``-D`` with no value after it is a *different*
    malformation and deliberately not this function's finding.
    """
    for flag, value in zip(argv, argv[1:], strict=False):
        if flag not in ("-D", "-F"):
            continue
        reasons = naming.path_escape_reasons(value)
        if not reasons:
            continue
        # EVERY reason, because `/..` is both and naming one would send the caller
        # round the loop twice.
        details = {
            "absolute": (
                "is an absolute path, so the rip would be written at the "
                "filesystem root instead of under the output folder"
            ),
            "traversal": (
                "contains a '..' segment, so the rip would be written above the "
                "output folder"
            ),
        }
        detail = " and it ".join(details[r] for r in reasons)
        raise RipError(
            f"refusing to run cyanrip: the {flag} naming scheme {value!r} {detail}"
        )


def assert_numeric_args_in_range(argv: list[str]) -> None:
    """Refuse an argv whose numeric arguments are outside their real range.

    Separate from :func:`assert_metadata_lookup_disabled` so each failure names
    one cause — S-12: a code or message that does not distinguish *which* thing
    was wrong tells a caller only that something was, which it already knew.

    A non-numeric value is refused too. `-r abc` would otherwise be handed to a C
    program to interpret, and "whatever the other side does with it" is not a
    contract.
    """
    ranges = _load_arg_ranges()
    for flag, (low, high, what) in ranges.items():
        if flag not in argv:
            continue
        index = argv.index(flag)
        if index + 1 >= len(argv):
            raise RipError(f"{flag} ({what}) was passed with no value")
        raw = argv[index + 1]
        try:
            value = int(raw)
        except ValueError:
            raise RipError(
                f"refusing {flag} {raw!r} ({what}): not an integer. Every value we "
                "hand the ripper is validated here, at the argv chokepoint, because "
                "a widget's own limit is a convenience and not the validation"
            ) from None
        if not low <= value <= high:
            raise RipError(
                f"refusing {flag} {value} ({what}): outside the accepted range "
                f"{low}..{high}. This is the same range the Settings dialog "
                "enforces; a value arriving from a hand-edited config, a previous "
                "disc, or a future caller that skips Settings is checked here too"
            )


def _last_int_value(argv: list[str], flag: str) -> int | None:
    """The integer after the LAST ``flag`` in ``argv``, or None if absent or not one.

    The LAST, because that is the one cyanrip applies: genopt makes a repeated
    single-value option replace the previous one
    (``cyanrip@faec4a8:src/genopt.h:582``). A value that is not an integer is not
    this helper's finding — :func:`assert_numeric_args_in_range` refuses it, and
    runs first at the chokepoint — so it reads as absent here.
    """
    value: int | None = None
    for index, item in enumerate(argv[:-1]):
        if item != flag:
            continue
        try:
            value = int(argv[index + 1])
        except ValueError:
            value = None
    return value


def assert_secure_reread_can_converge(argv: list[str]) -> None:
    """Refuse an argv whose ``-Z`` can never be satisfied under its ``-r``.

    cyanrip's secure re-read ``-Z N`` converges only when N+1 whole-track reads
    are identical, and it stops re-reading after ``-r`` of them
    (``cyanrip@faec4a8:src/cyanrip_main.c:997-1012``). So ``-Z N`` with ``-r`` <=
    N reads every track ``-r`` times and can never verify one — on a clean disc
    as surely as a scratched one. Each value is in range on its own, which is
    why :func:`assert_numeric_args_in_range` could not see it: the defect is the
    PAIR. With no ``-r`` on the argv cyanrip applies its own default (10), and
    this reads it that way rather than as "no limit".

    Found 2026-09-28, in our own rig check: its reference argv was ``-r 3 -Z 3``,
    and the Full acceptance run's secure re-reads were all ``-r 3 -Z 2`` (convergeable, but
    with no room for a single read that disagrees). Nothing refused either.

    Separate from the range check so each failure names one cause (S-12). The
    rule is :func:`platterpus.cyanrip_cli.secure_reread_problem`, which the
    settings validator and the rip worker's recovery re-read also use; this
    function reads the argv and delegates, rather than restating it.
    """
    repeat_rips = _last_int_value(argv, "-Z")
    if repeat_rips is None:
        return
    retries = _last_int_value(argv, "-r") if "-r" in argv else None
    problem = secure_reread_problem(repeat_rips=repeat_rips, retries=retries)
    if problem:
        raise RipError(
            f"refusing to run cyanrip: {problem}. Raise Max retries above "
            f"{repeat_rips}, or lower the secure re-read"
        )


#: Flags that make cyanrip print a version and exit, doing nothing else.
#:
#: **Derived from :data:`cyanrip_cli.VERSION_FLAGS`, never retyped.** The first
#: version of this set spelled the flags out and
#: `tests/test_cyanrip_version_flag.py` refused it — correctly: those flags live
#: in one module precisely so a future rename is one edit, and a hand-written
#: copy inside a *safety carve-out* is the worst place to keep a second one. It
#: also caught me widening the set on my own authority: that copy included
#: ``-v``, which is not in the canonical tuple. Nothing here sends ``-v``, and
#: widening a guard's exemption to cover a flag no caller uses is the wrong
#: direction for a guard — so ``-v`` is absent and an argv carrying it still
#: needs ``-N``.
#:
#: Deliberately **not** including ``-I``: info-only mode still queries
#: MusicBrainz without ``-N``, so it is a rip-adjacent path, not a probe. That
#: exclusion is the whole reason this is its own named set rather than "any flag
#: that looks informational".
_PURE_VERSION_FLAGS: frozenset[str] = frozenset(VERSION_FLAGS)


def _is_pure_version_probe(argv: list[str]) -> bool:
    """Is ``argv`` nothing but a binary and one flag that prints a version?

    The whole argv is examined, not just the presence of a flag: ``[bin,
    --version]`` is a probe, ``[bin, --version, -d, /dev/sr0, ...]`` is not, and
    the difference is what stops this carve-out being a way to smuggle a rip
    past the ``-N`` requirement by prefixing it with a harmless flag.
    """
    return len(argv) == 2 and argv[1] in _PURE_VERSION_FLAGS


def assert_metadata_lookup_disabled(argv: list[str]) -> None:
    """Refuse an argv that would let cyanrip do its own MusicBrainz lookup.

    ``-N`` is not a preference. Without it cyanrip goes to the network from
    inside the container — the known-flaky spot on the target machine — and on
    an ambiguous disc it opens an **interactive prompt**. Platterpus runs it
    with no controlling terminal, so that prompt does not appear anywhere: the
    rip simply hangs until the user cancels. The cyanrip fork reported the same
    shape (``Multiple releases found...`` wedging pipelines).

    The flag is appended unconditionally by :meth:`CyanripImpl._build_rip_argv`,
    so in a correct build this can never fire — which is the point. It exists
    for the edit that makes the append conditional. Critical rule #5 is written
    in CLAUDE.md, in the backend docstring, and in the dependency contract, and
    this project has twice shipped a rule that was stated everywhere and
    enforced nowhere (``docs/testing.md`` §5.m). A guard costs one comparison
    and fails at argv construction instead of as a frozen window.

    Separated from the method so something can actually *call* it with a bad
    argv — a guard that cannot be exercised is a guard nobody has tested.
    """
    # The consumer tag, checked here too: this function is the one place every rip
    # argv passes through, and a tag validated at construction but not at the
    # chokepoint is the "stated everywhere, enforced nowhere" shape again.
    if "--consumer" in argv:
        index = argv.index("--consumer")
        if index + 1 >= len(argv):
            raise RipError("--consumer was passed with no value")
        assert_consumer_tag_is_sane(argv[index + 1])

    # **THE VERSION-PROBE CARVE-OUT, and it is narrow by construction.**
    #
    # A bare `--version` invocation cannot do a metadata lookup: cyanrip handles
    # it inside `GEN_OPT_PARSE`, which prints and returns `-EAGAIN`, and
    # `cyanrip_main.c:1656` turns that into `return 0` — 65 lines before anything
    # is initialised (the fork's round-15 lap 1 §2(a), read from their source at
    # `978f9b0`). So requiring `-N` there would refuse an argv that is provably
    # safe, and every caller that needs one would grow its own exemption. That is
    # how the script-verb passthrough became a hole: a second copy of a safety
    # rule is a second thing to drift.
    #
    # The carve-out is therefore keyed on the argv being *nothing but* the binary
    # and one pure-output flag. One extra argument and the full rules apply.
    #
    # **`-I` IS DELIBERATELY NOT IN THIS SET**, and that is the trap worth naming:
    # it reads like a harmless "just print info" flag, but info-only mode DOES
    # query MusicBrainz unless `-N` is given — which is exactly the interactive
    # prompt this guard exists to prevent. Only flags that print a version and
    # exit qualify.
    if not _is_pure_version_probe(argv) and "-N" not in argv:
        raise RipError(
            "refusing to run cyanrip without -N: the GUI is the single metadata "
            "source (Critical rule #5), and cyanrip's own lookup can block on an "
            "interactive prompt with no terminal attached"
        )

    # RANGE, not just syntax. Delegated rather than inlined so there is exactly one
    # implementation, and called from HERE so every existing route to the ripper
    # picks it up without a second thing for a caller to remember — the same reason
    # the scripted `cyanrip` verb delegates to this function instead of restating it.
    assert_numeric_args_in_range(argv)

    # And the PAIR: `-Z N` with `-r` <= N is two in-range values that together
    # can never converge. After the range check, so a malformed value is refused
    # for what it is before anything reasons about it.
    assert_secure_reread_can_converge(argv)

    # And the SHAPE of the metadata blobs, for the same reason: `_escape_meta_value`
    # is applied at a dozen call sites, and a thirteenth that forgets it loses the
    # user's text *silently* (measured — see the docstring below).
    assert_meta_args_are_parseable(argv)

    # And WHERE the output lands. Same reason again: an absolute or traversing
    # `-D` writes a whole rip outside the folder the user chose, with exit 0.
    assert_output_paths_stay_put(argv)


# --- Metadata blob shape (the outbound half of the -a / -t seam) -------------


#: A tag key cyanrip will accept on the left of an ``=``. Deliberately narrow:
#: we only ever emit keys from our own fixed list, so anything else in this
#: position means the blob has been mis-assembled, not that a new key appeared.
_META_KEY_RE: re.Pattern[str] = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _ends_in_a_dangling_escape(blob: str) -> bool:
    """Does ``blob`` end with a backslash that has nothing left to escape?

    A trailing lone backslash would consume the separator cyanrip's own splitter
    puts after it, welding two tags together. Counted rather than checked with
    ``endswith`` because ``"a\\\\"`` (an escaped backslash) is fine and
    ``"a\\"`` is not.
    """
    trailing = len(blob) - len(blob.rstrip("\\"))
    return trailing % 2 == 1


def assert_meta_args_are_parseable(argv: list[str]) -> None:
    """Refuse a ``-a``/``-t`` blob cyanrip would parse into the wrong thing.

    **Why this is a guard and not a comment.** cyanrip parses a metadata blob in
    two stages — ``append_missing_keys()``, then FFmpeg's
    ``av_dict_parse_string(..., "=", ":", 0)`` — and an unescaped ``:`` inside a
    *value* does not fail. It **silently truncates the user's text.** Measured
    against the real functions compiled out of the pinned tree
    (``9048082``) and the real libavutil:

        album=Every Breath You Take: The Classics:album_artist=The Police
          -> [album] = [Every Breath You Take]          <-- " The Classics" gone
          -> [album_artist] = [The Police]

    versus the escaped form we now emit:

        album=Every Breath You Take\\: The Classics:album_artist=The Police
          -> [album] = [Every Breath You Take: The Classics]

    Silent loss is the failure mode this project treats as worst, because the rip
    succeeds and the library entry is quietly wrong — nothing in the log, nothing
    in the report, and the user finds out months later.

    **Why at the chokepoint.** `_escape_meta_value` is correct and is applied at
    every one of the twelve places that build a pair today. That is exactly the
    shape CLAUDE.md warns about: a rule enforced by everyone remembering it. One
    new tag field appended without the call, and the value is truncated with no
    diagnostic. Here it cannot be forgotten, because every route to the ripper
    passes through :func:`assert_metadata_lookup_disabled`.

    What is checked, per blob:

    * ``-t`` carries a leading ``<number>=`` — cyanrip does ``strtol`` then
      ``end += 1`` to step over the ``=``, **without checking one is there**, so
      a bare ``-t 12`` walks its parser past the end of the string.
    * every field splits into exactly one ``key`` and one ``value`` on an
      unescaped ``=``;
    * the key is a plain identifier;
    * no field ends in a dangling backslash, which would eat the next separator.

    Values themselves are not inspected beyond that: a value may legitimately
    contain any character, escaped. This validates *structure*, which is the part
    a caller can get wrong without noticing.
    """
    for index, token in enumerate(argv):
        if token not in ("-a", "-t") or index + 1 >= len(argv):
            continue
        flag = token
        blob = argv[index + 1]
        if flag == "-t":
            number, _, rest = blob.partition("=")
            if not number.isdigit() or not _:
                raise RipError(
                    f"refusing to run cyanrip: the {flag} argument {blob!r} is not "
                    "'<track number>=<tags>'. The approved build rejects it; a cyanrip "
                    "without the fork's round-7 fix reads past the end of the string"
                )
            blob = rest
        for field in split_on_unescaped(blob, ":"):
            if _ends_in_a_dangling_escape(field):
                raise RipError(
                    f"refusing to run cyanrip: the {flag} field {field!r} ends in a "
                    "lone backslash, which would escape the ':' separating it from "
                    "the next tag and weld the two together"
                )
            halves = split_on_unescaped(field, "=")
            if len(halves) != 2:
                raise RipError(
                    f"refusing to run cyanrip: the {flag} field {field!r} has "
                    f"{len(halves) - 1} unescaped '=' where exactly one is expected. "
                    "An unescaped separator inside a tag value does not fail — it "
                    "silently truncates the value (see assert_meta_args_are_parseable)"
                )
            key, _value = halves
            if not _META_KEY_RE.match(key):
                raise RipError(
                    f"refusing to run cyanrip: {key!r} is not a usable tag key in the "
                    f"{flag} field {field!r}. This normally means an unescaped ':' in "
                    "an earlier value split the blob in the wrong place"
                )


#: What we call ourselves to cyanrip. One place, so the log, the contract and
#: the tests cannot disagree about our own name.
CONSUMER_NAME: str = "platterpus"


def consumer_tag_for_build(build_tag: str) -> str:
    """Our consumer tag if this ripper build accepts ``--consumer``, else ``""``.

    One place, so the argv builder, the tests and any future caller cannot disagree
    about when the flag is safe. Empty means *do not send it* — never "send it and
    hope".
    """
    from platterpus.deps import fork_source

    return consumer_tag() if fork_source.accepts_consumer_flag(build_tag) else ""


#: cyanrip's long-only option, as P1 of `.24`'s provider contract spells it
#: (`round-35-lap-01-provider-contract-g16b9469.md:60`).
PREFER_DISC_ISRC_FLAG: str = "--prefer-disc-isrc"


def prefer_disc_isrc_args_for_build(build_tag: str) -> list[str]:
    """``["--prefer-disc-isrc"]`` for a build that lists it, else ``[]``.

    The argv words and their gate in one place, as for ``--consumer``, so no route
    to the ripper spells the flag or re-decides when it is safe.
    """
    from platterpus.deps import fork_source

    return (
        [PREFER_DISC_ISRC_FLAG]
        if fork_source.accepts_prefer_disc_isrc(build_tag)
        else []
    )


#: cyanrip's long-only option, as P1 of `.27`'s provider contract spells it
#: (`round-36-lap-10-provider-contract-g580c46c.md:61`; `.27` released 2026-10-26).
PREFER_ACCURATERIP_MATCH_FLAG: str = "--prefer-accuraterip-match"


def prefer_accuraterip_match_args_for_build(build_tag: str) -> list[str]:
    """``["--prefer-accuraterip-match"]`` for a build that lists it, else ``[]``.

    One home for the words and their gate, as for ``--prefer-disc-isrc``. Sent to
    every build from `.27` (``5aeefc4``) to `.39` (``b01dfff``) today, the tags in
    ``fork_source.BUILD_TAGS_ACCEPTING_PREFER_ACCURATERIP_MATCH``.
    """
    from platterpus.deps import fork_source

    return (
        [PREFER_ACCURATERIP_MATCH_FLAG]
        if fork_source.accepts_prefer_accuraterip_match(build_tag)
        else []
    )


def consumer_args_for_build(build_tag: str) -> list[str]:
    """``["--consumer", <tag>]`` for a build that accepts it, else ``[]``.

    The argv words themselves, so every route to the ripper — the rip argv builder
    and a script's ``(consumer)`` placeholder — sends the SAME words under the SAME
    gate, rather than each spelling the flag and re-deciding when it is safe.
    """
    tag = consumer_tag_for_build(build_tag)
    return ["--consumer", tag] if tag else []


def offset_search_args(device: str) -> list[str]:
    """The offset search's argv after the binary: ``-N [-d <device>] -f`` (R150).

    One home, read by :meth:`CyanripImpl.find_offset` and by the consumer
    contract's emitter, so the flags we publish are the ones drive setup sends.
    """
    return ["-N", "-d", device, "-f"] if device else ["-N", "-f"]


def diagnostics_args(moment: datetime | None = None) -> list[str]:
    """``[<diagnostics flag>, <unique record name>]``, the words every rip sends.

    One home for the pair, for the reason :func:`consumer_args_for_build` gives:
    the rip argv builder and a script's ``(diagnostics)`` placeholder must not be
    able to spell the flag, or name the record, two different ways.
    """
    return [DIAGNOSTICS_FLAG, diagnostics_record_name(moment)]


def diagnostics_args_for_build(build_tag: str) -> list[str]:
    """:func:`diagnostics_args` for a build that will accept them, else ``[]``.

    **Sent when the banner names the fork, or when no banner was read; withheld
    when a banner WAS read and does not name the fork** — stock cyanrip's
    ``(release)``, and any tag we read but do not recognise.

    Why not the ``--consumer`` allow-set of commits: that set is a table of the
    fork's builds shipped inside our release, so it cannot know a build agreed
    after it, and a fork build missing from it would lose the one record a
    refused run leaves (provider contract P4). Every fork build since round 15
    takes the flag, so the fork's ID is the right key, the same one
    :mod:`platterpus.ripper_identity` classifies on.

    Why an unread banner (``""``) still gets it: the binary in ``~/.local/bin`` is
    the one our wizard installed, a failed version probe says more about the
    probe than the binary, and dropping the record there loses evidence on the
    run most likely to need it. A stock build always prints a parenthetical, so
    ``""`` is not how stock cyanrip reaches this function.

    The two costs are not equal, which is why a read, unrecognised tag is
    withheld: sending to a build that refuses it fails the rip, while withholding
    from one that would accept it costs a diagnostic record and nothing else.
    """
    from platterpus.ripper_identity import identify_ripper

    if (build_tag or "").strip() and identify_ripper("", build_tag).kind != "fork":
        return []
    return diagnostics_args()


def consumer_tag() -> str:
    """``platterpus/<version>`` — what we tell cyanrip we are.

    Built from ``__version__`` rather than hardcoded, so it cannot name a release
    we are not. Shape fixed by the shared protocol (``docs/handshake-protocol.md``
    §7): ``<name>/<version>``.
    """
    from platterpus import __version__  # avoids an import cycle

    return f"{CONSUMER_NAME}/{__version__}"


def assert_consumer_tag_is_sane(tag: str) -> None:
    """Refuse a consumer tag cyanrip would record as something misleading.

    **Why this is validated rather than trusted.** It is a value we hand a
    dependency, so the argv-chokepoint rule applies (CLAUDE.md: *validate every
    input and every dependency output*, including **range**, enforced by code and
    not merely stated). And the failure mode is specific: this string is written
    verbatim into an archival log as the identity of the program that produced the
    rip. A tag carrying whitespace would split into two argv words and cyanrip
    would record only the first; one carrying a newline could forge a second log
    line entirely.

    Raises :class:`RipError` at construction rather than shipping a log that
    misidentifies its own producer.
    """
    if not tag or tag != tag.strip():
        raise RipError(
            f"refusing to send cyanrip a consumer tag with leading/trailing "
            f"whitespace or none at all: {tag!r}"
        )
    if any(ch.isspace() for ch in tag):
        raise RipError(
            f"refusing to send cyanrip a consumer tag containing whitespace: "
            f"{tag!r} — it would split into two argv words and the log would "
            "record only the first, misidentifying the program that ripped the disc"
        )
    if "/" not in tag:
        raise RipError(
            f"consumer tag {tag!r} is not <name>/<version> "
            "(docs/handshake-protocol.md §7)"
        )
    name, _, version = tag.partition("/")
    if name != CONSUMER_NAME:
        raise RipError(
            f"consumer tag names {name!r}, but this program is {CONSUMER_NAME!r}"
        )
    if not version:
        raise RipError(f"consumer tag {tag!r} carries no version")
    # A tag long enough to be a paste accident is refused rather than truncated:
    # a silently shortened identity is worse than a loud refusal.
    if len(tag) > 64:
        raise RipError(f"consumer tag is {len(tag)} chars, refusing (max 64): {tag!r}")


def _year_token(raw: str) -> str:
    """The leading run of digits (max 4) from a release date — nothing else.

    ``%Y`` is the only naming token **Platterpus** substitutes; every other one
    is rendered by cyanrip, which sanitises path-illegal characters inside a tag
    value. So this token was the single hole in that guarantee: it was formerly
    ``(metadata.year or "")[:4]``, i.e. whatever the user typed in the Year box
    above the track table, verbatim. A year of ``../.`` therefore reached
    ``cyanrip -D`` as a real path component and the album was written **outside**
    the output directory — while the Settings preview, which *does* sanitise,
    showed the safe string. Preview and reality disagreed in the dangerous
    direction (audit finding, 2026-07-28).

    A year is digits. Taking only the leading digits keeps every real input
    working (``1971``, ``1971-11-08`` → ``1971``) and makes escape impossible by
    construction rather than by blocklist. A date that starts with anything else
    yields ``""``, which is exactly how a dateless disc already behaved.
    """
    digits: list[str] = []
    for ch in (raw or "").strip():
        if not ch.isdigit() or len(digits) == 4:
            break
        digits.append(ch)
    return "".join(digits)


def scheme_from_template(
    template: str,
    *,
    year: str = "",
    disc: str = "",
    discs: str = "",
    track_zero: str = "",
) -> str:
    """Translate a Platterpus %-token path template into a cyanrip -D/-F scheme.

    Known %x tokens map per _TOKEN_MAP; an unrecognized %x is kept
    literally (visible in the filename beats silently vanishing). Literal
    braces are flattened to parentheses because ``{...}`` is cyanrip's own
    substitution syntax — a stray brace would otherwise be parsed as a
    (missing) tag key.

    ``%Y`` is the one Platterpus-only token: cyanrip has no year-only field, so
    we substitute the literal 4-char ``year`` right here (the caller passes the
    release year). Doing the substitution inside this single scanner — rather
    than a blind ``str.replace("%Y", …)`` upstream — keeps ``%%`` escapes intact
    (``%%Y`` stays a literal percent + "Y", never a stray year).

    ``%N`` / ``%M`` (disc number / total discs) are substituted the same way, from
    ``disc`` / ``discs``: the caller passes the position it sends as ``-c``, and ""
    when that position was unusable (the token then drops out, as ``%Y`` does on a
    dateless disc). cyanrip's own ``{disc}`` is not used because a missing key
    renders as the word "disc".

    ``track_zero`` is the ``0`` to write before ``%t``, or "": see
    :func:`_path_schemes`, which knows how many tracks the disc has.
    """
    out: list[str] = []
    i = 0
    while i < len(template):
        ch = template[i]
        if ch == "%" and i + 1 < len(template):
            token = template[i : i + 2]
            if token == "%%":
                # Escaped literal percent: "%%" → a single "%". This matches the
                # live preview (naming.render_preview collapses "%%"→"%") and the
                # %-token template semantics the templates follow. cyanrip
                # treats "%" as an ordinary character (its substitution syntax is
                # "{tag}"), so one "%" here yields exactly one "%" in the
                # filename. Without this branch "%%" fell through to the
                # unknown-token path: kept as "%%" (so the real filename had TWO
                # percents while the preview showed one) AND it logged a bogus
                # "no cyanrip mapping" warning for a perfectly valid escape.
                out.append("%")
                i += 2
                continue
            if token == "%Y":
                # Literal year (e.g. "1995"); "" on a dateless disc → drops out.
                out.append(year)
                i += 2
                continue
            if token in ("%N", "%M"):
                out.append(disc if token == "%N" else discs)
                i += 2
                continue
            mapped = _TOKEN_MAP.get(token)
            if mapped is not None:
                out.append(track_zero + mapped if token == "%t" else mapped)
                i += 2
                continue
            log.warning("no cyanrip mapping for template token %r — kept", token)
            # Kept, but a brace in it is still a brace: "%{album}" used to reach
            # cyanrip as "%{album)", an unterminated "{" that refuses the rip.
            out.append(token.replace("{", "(").replace("}", ")"))
            i += 2
            continue
        if ch == "{":
            out.append("(")
        elif ch == "}":
            out.append(")")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


# --- Where a rip lands: one computation, for the argv and the overwrite guard ---


def _path_schemes(
    track_template: str,
    metadata: RipMetadata | None,
    position: tuple[int, int] | None,
    disc_track_total: int | None = None,
) -> tuple[str | None, str | None]:
    """``(-D, -F)``: the cyanrip schemes a rip of ``track_template`` sends.

    The directory part (before the last ``/``) becomes ``-D``, the filename part
    ``-F``; ``None`` for a part the template does not have, and that flag is then
    not sent. ``position`` is :func:`_disc_position`'s answer for ``metadata``,
    passed in so the argv builder checks it once for ``-c`` and for this.

    Platterpus-only ``%Y`` (year-only) has no cyanrip equivalent, so it is
    pre-expanded to the literal year here (from the release date the GUI
    fetched) before the template reaches cyanrip; empty when there is no year.
    ``%N`` / ``%M`` are filled in here too, from the same checked position ``-c``
    sends, not left to cyanrip's ``{disc}``: at the pins we ship, a key with no
    value falls back to its own NAME (``cyanrip@221a1df:src/naming.c:253`` and
    ``:398``, same at ``df91ae7``), so a disc whose ``-c`` was dropped would get
    a folder called "disc".

    **A track number has two digits on every disc** (TASKS R524). cyanrip writes
    ``01`` only when the disc has more than nine tracks
    (``cyanrip@132256ae:src/naming.c:269-278``), so a shorter disc's files were
    ``1 - Title.flac`` while the presets, the help and the README promise
    ``01 - Title``, as EAC names them. So we write the ``0`` ourselves there. The
    count is cyanrip's own (``Disc tracks:``, which its padding also reads, since we
    never send ``-p N=track``); not known, nothing is added, because a ``0`` in front
    of a number cyanrip had padded too would be ``001``. The file name only: a
    folder has no track to number.
    """
    year = _year_token(metadata.year if metadata else "")
    zero = "0" if 0 < (disc_track_total or 0) <= 9 else ""
    disc, discs = (str(position[0]), str(position[1])) if position else ("", "")
    dir_part, _, file_part = track_template.rpartition("/")
    folder = (
        scheme_from_template(dir_part, year=year, disc=disc, discs=discs)
        if dir_part
        else None
    )
    file = (
        scheme_from_template(
            file_part, year=year, disc=disc, discs=discs, track_zero=zero
        )
        if file_part
        else None
    )
    return folder, file


def album_folder_scheme(
    track_template: str, metadata: RipMetadata | None
) -> str | None:
    """The ``-D`` a rip of ``track_template`` with ``metadata`` sends, or ``None``.

    **One computation, two callers.** The argv builder sends this; the overwrite
    guard (``ui.main_window_helpers.known_album_folders``) checks the folder it
    names before the rip starts. The guard used to make its own prediction, and it
    drifted twice: it rendered the DISC template, which cyanrip never saw (removed,
    TASKS R431), and it assumed disc 1 of 1, so a ``%N`` folder on disc 2 was never
    checked. Both let a re-rip overwrite a finished rip without asking.
    """
    return _path_schemes(track_template, metadata, _disc_position(metadata))[0]


def _album_level_tags(meta: RipMetadata) -> dict[str, str]:
    """The value cyanrip has for each key a ``-D`` we build can hold.

    cyanrip renders the FOLDER from the album's metadata, not a track's
    (``process_cond(ctx, &buf, ctx->meta, …, folder_name_scheme)``,
    ``cyanrip@f8ebf48:src/naming.c:392``, read in the fork repository's
    ``master``). So ``{track}`` has no value there and renders as its name, and
    ``{title}`` is always the placeholder every build sets for the album
    (``cyanrip@9559c6fd:src/cyanrip_main.c:5526``). This said ``title`` until
    2026-12-28, so a pattern with ``%n`` in a folder was looked for in a folder
    that is never made, and the question before an overwrite was not asked (TASKS
    R524). ``{artist}`` has a value: we never send an album-level ``artist``,
    and cyanrip fills an absent one from ``album_artist``
    (``cyanrip@f8ebf48:src/cyanrip_main.c:1724``). A value we would not send
    (``_metadata_args`` skips an empty field) is left out, so it renders as its
    name too.
    """
    tags = {
        "album_artist": meta.album_artist,
        "artist": meta.album_artist,
        "album": meta.album_title,
        "date": meta.year,
        "title": naming.FOLDER_TITLE,
    }
    return {key: value for key, value in tags.items() if value}


#: cyanrip's own ``-D`` default, word for word as its provider contract states it
#: (the ``-D`` row of the newest filed contract;
#: ``cyanrip@221a1df:src/cyanrip_main.c:1503``, the same at ``e0471f4``).
#: ``tests/test_cyanrip_backend.py`` holds this to the filed contract, so a fork
#: build that changes its default turns a test red instead of moving our rips.
CYANRIP_DEFAULT_FOLDER_SCHEME: Final[str] = (
    "{album}{if #releasecomment# > #0# (|releasecomment|)} [{format}]"
)

#: That default as it renders for OUR rip, which is what cyanrip writes when a
#: track template has no folder part and so no ``-D`` is sent. We never send a
#: ``releasecomment`` tag, so its conditional is false; and every rip is
#: ``-o flac``, whose folder suffix is ``FLAC``
#: (``cyanrip@e0471f4:src/cyanrip_main.c:101``, the struct's second field).
DEFAULT_FOLDER_FOR_OUR_RIP: Final[str] = "{album} [FLAC]"


def predicted_album_folder(
    track_template: str, metadata: RipMetadata | None, *, name_rules: bool = True
) -> str:
    """The album folder, relative to the output directory, this rip would write.

    :func:`album_folder_scheme` rendered with the tags cyanrip is handed, cleaned
    exactly as ``_metadata_args`` cleans them. When no ``-D`` is sent (a track
    template with no folder part) cyanrip uses its own default, which for our
    rip renders as :data:`DEFAULT_FOLDER_FOR_OUR_RIP`, so that is predicted. It
    returned ``None`` there until 2026-09-28, and the overwrite guard skipped the
    check with only a log line while the rip overwrote ``<album> [FLAC]``.

    ``name_rules``: with what fork builds from `.28` do to a name, the cut at 255
    bytes among it (:mod:`platterpus.ripper_path_names`). False is the folder an
    older build or stock cyanrip writes.

    **A prediction, never the answer.** The look-alike table cannot say which of
    two glyphs a ``"`` becomes (P7d), so the overwrite guard resolves this against
    what is on disk (``ui.main_window_helpers.resolve_sanitised_paths``).
    """
    from platterpus import ripper_path_names, tag_hygiene

    scheme = album_folder_scheme(track_template, metadata) or DEFAULT_FOLDER_FOR_OUR_RIP
    tags = _album_level_tags(tag_hygiene.clean_tag_only_fields(metadata).metadata)
    names = ripper_path_names.path_names(scheme, tags, rules=name_rules)
    return "/".join(item.name for item in names)
