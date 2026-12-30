# Dependency contracts — allowable arguments, syntax & expected output

**What this is:** the single reference for *how Platterpus talks to each external
dependency* — the exact arguments/flags we pass, the syntax those tools expect,
and the output shape we rely on. It's the counterpart to the *"validate every
input and every dependency output"* rule in `CLAUDE.md` (Code conventions): input
validation checks what the **user** typed; this doc is the contract the **code**
must satisfy when it hands work to a dependency, and what it must be ready to
parse (and log) back.

**Why it exists:** external CLIs change their flags and output between versions.
When they do, this is the place to confirm what we assumed and what changed —
paired with the never-raises parsers (`docs/testing.md`) that absorb *minor*
drift and the `RipBackend`/adapter seams (Critical rule #1) that isolate a
*major* change. If you're adding a dependency call or a new flag, record it here
in the same change (Critical rule #7 — documentation currency).

**Ground truth:** every entry below is what the code in `src/platterpus/` actually
invokes today (file references given), not a copy of the upstream man page. When
in doubt, the adapter is authoritative; this doc must be kept in step with it.

**Scope note:** parsers of dependency output **never raise** — they return a
best-effort dataclass (`docs/testing.md`). So "expected output" here is the
*happy-path shape we parse*, not a guarantee; a mismatch degrades gracefully and,
for a hard failure, the dependency's stderr is captured to the log.

**Deliberately not covered here** (so the absence isn't read as a gap): the
one-shot *provisioning and integration* command surfaces — the host-setup /
teardown engines and the dependency registry's install commands (`distrobox`,
`dnf`, `flatpak`, `pkexec`, `distrobox-export`, … — see `deps/host_setup.py`,
`deps/host_teardown.py`, and `deps/registry.py`), the AppImage
desktop-integration calls (`kbuildsycoca6`, `gio` — `appimage_integration.py`),
the kernel log a test run reads (`journalctl -k`, `kernel_log.py`) and the lock that keeps
the computer awake (`systemd-inhibit`, `sleep_inhibit.py`),
and the GitHub releases API used by the update check/installer
(`update_check.py` / `update_install.py`). Those invocations are owned,
documented, and tested alongside their engines; this doc covers the
**rip/verify/metadata path** — the tools whose arguments and parsed output a
rip's correctness depends on. If one of the excluded surfaces ever grows a
parsed-output contract of its own, it gains a section here like the rest.

---

## cyanrip — the ripping backend (sole backend, KDD-18)

Invoked as the host-exported `~/.local/bin/cyanrip` (Distrobox routing, Critical
rule #3). Argv is built in `adapters/cyanrip_backend.py::_build_rip_argv`.

![What a rip's arguments pass before cyanrip runs, top to bottom; any refusal is a RipError and the rip does not start. CyanripImpl._build_rip_argv builds every rip's arguments from the settings and your tags, -N always, and refuses a value the disc or cyanrip cannot take: _tracks_on_disc, _disc_position, _reject_path_reference_values, assert_names_fit. assert_metadata_lookup_disabled, the argv chokepoint, refuses a rip without -N, then runs, in order, assert_consumer_tag_is_sane, assert_numeric_args_in_range, assert_secure_reread_can_converge, assert_meta_args_are_parseable and assert_output_paths_stay_put; a script's cyanrip step goes through it too. Then three flags only a drive test may send are refused in a rip: assert_no_read_c2, assert_no_measure_accurate_stream and assert_no_stop_disc_at_exit. Then subprocess.Popen with the argument list and no shell, to ~/.local/bin/cyanrip, which enters the container; the route is architecture.md section 1's picture.](diagrams/rip-argv-checks.svg)

*Generated, never drawn by hand: `python3 scripts/emit_diagrams.py`
(`scripts/diagramgen/contracts.py`); every check is read in order from the source of
`_build_rip_argv` and `assert_metadata_lookup_disabled`, so a check added, renamed
or removed redraws the picture or stops the generator, and `tests/test_diagrams.py`
fails while the committed file is stale.*

*In words:* every rip's arguments are built in one place and checked there before
anything runs. The builder refuses a value the disc cannot take; the chokepoint,
`assert_metadata_lookup_disabled`, refuses a rip without `-N` and then runs the
range, pair, shape and path checks named above; and three more asserts keep the
drive tests' flags out of a rip. The checked list goes to the wrapper in
`~/.local/bin`, which the setup wizard made with `distrobox-export --bin
/usr/local/bin/cyanrip` (`deps/fork_source.export_command`); the wrapper enters the
`ripping` container and runs the fork's build there, which reads the drive. That
route, with the one approved exception (`drive_control.py`'s rescue on a cancel
that will not let go, Critical rule 3), is the picture *How Platterpus reaches cyanrip* in
`docs/architecture.md` §1.

**Flags we pass (rip):**

| Flag | Meaning | When Platterpus passes it |
|------|---------|---------------------------|
| `-d <dev>` | drive device | always, when a device is known; a script's `cyanrip` step sends it as `-d (device)`, the selected drive, and is refused when none is selected |
| `-s <int>` | read offset (samples, signed) | when `override_read_offset` is on (cyanrip has no config file — it needs the offset every run) |
| `-o flac` | output codec | always (FLAC is the archival master, Critical rule #4) |
| `-r <int>` | **two limits in one flag**: libcdio-paranoia's per-frame retries (rounded up to a multiple of 5 by the fork's `crip_frame_retry_limit()`) **and** the ceiling on whole-track reads in a `-Z` secure re-read, which keeps the value as given (`cyanrip@faec4a8:src/cyanrip_main.c:1010`) | when `max_retries > 0`. For 0 **no `-r` is sent** and cyanrip applies its own default of **10** (`cyanrip@faec4a8:src/cyanrip_main.c:1593`), not zero — `cyanrip_cli.retries_flag_value` is that mapping, and everything that predicts the argv's `-r` calls it |
| `-Z <int>` | re-read a track until one read's checksum equals **N earlier reads** — so **N+1 identical reads** (`docs/handshake/artifactsround27/round27fullsecurereread.log`, invoked `-r 3 -Z 2`: *"converged after 3 reads"* on 13 tracks) | only when `secure_rerip_matches > 0`. **`-Z N` needs `-r` > N, and the argv chokepoint refuses anything else** (`assert_secure_reread_can_converge`, rule in `cyanrip_cli.secure_reread_problem`): each whole-track read increments `total_repeats`, a read converges when it matches N earlier ones, and the loop stops at `-r` reads (`cyanrip@faec4a8:src/cyanrip_main.c:997-1012`), so with `-r` <= N no disc, however clean, can converge. With no `-r` the check uses cyanrip's default of 10; with a repeated flag it reads the last one, which is what genopt applies (`cyanrip@faec4a8:src/genopt.h:582`). `-r` == N+1 converges only if every read agrees; each read beyond N+1 is room for one that does not. The settings validator refuses the same pair at the input boundary, and the rip worker caps its own fallback recovery `-Z` below the user's `-r`. **N is the required AGREEMENT count, not a ceiling** — the fork's provider contract defines it as `--repeat-rips`, *"rip tracks until checksums match N times"*, and the ceiling is `-r` (hence cyanrip's "no matches found, but hit repeat limit of 5"). The wrong gloss here was the origin of a Settings label reading "Max reads…", corrected 2026-09-21. Dynamic mode applies it only to AccurateRip-failing tracks |
| `-O` | overread into the lead-in/lead-out (upstream help: "may freeze if unsupported by drive") | only when the Settings "Overread" toggle (`force_overread`) is on — off by default, matching EAC's baseline "overread: No". **Flag verified against 0.9.3.1 + master (2026-07-21); `-x` did not exist in cyanrip at that date — it did later, in the fork, as the *cache probe* and not overread, and from `.23` the fork retired the letter: the probe is the long-only `--cache-probe` (see the `-x` block quote below).** **⚠ CONFIRMED to stall a rip on the Pioneer BDR-209D (real-hardware finding, 2026-07-22, reproduced 2026-07-23, stock cyanrip 0.9.3): 13 of 14 tracks ripped perfectly, then cyanrip sat ~23 min reading the last track's lead-out with the progress bar frozen near 100 %, exactly the upstream-warned failure. Overread should stay OFF on this drive; the GUI default is off.** *Whose stall (2026-10-07):* not ours. Platterpus only passes the flag, and the read that stalled is cyanrip's: `-O` reads past the disc's last sector (`cyanrip@ca3f3ea:src/cyanrip_main.c:1484-1494`). Not yet settled is the split between the drive (how long it takes to refuse a read past the end) and cyanrip / libcdio-paranoia (how many times it retries a refused read). **On the fork's builds it has been tried, and holds on this drive** (corrected 2026-12-21; this cell said *"Never tried on the fork's builds; asked in our round 31 lap 4"* until then). From `.24` the fork bounds `-O` and prints `Beyond disc: N of M frames refused (written as silence)` (the fork-only table below; `.39`'s provider contract P2 at `cyanrip_log.c:853`). Our owner ran `overreadprobe.txt` on `.34` through 0.7.127 on 2026-11-17, with the reference disc (our round 41 lap 6 S11, evidence `977d78fa` and `f63869fe`): the last track at +667 with `-O` read in 62.75 s and track 1 at a deliberately wrong -667 in 75.58 s, no read stalled, both printed `Beyond disc: 2 of 2 frames refused (written as silence)`, and track 14's EAC CRC equalled the whole-disc rip's without `-O`. So on the BDR-209D and that build `-O` neither hangs nor gains a sample; the stall above was stock 0.9.3. The probe is the *Over-read probe* test and the Full acceptance run's T4 and T5. The default stays off |
| `-S <int>` | cap read speed (× multiplier) | only when a positive fixed speed is requested, on the slower passes of a disc with read errors, and by drive setup's speed check (*Set up drive's probes*, below). **A speed the drive refuses no longer stops the rip, since round 37:** cyanrip reads on at the drive's own speed, as without `-S`, and the header's `Speed:` line says the setting failed (`cyanrip@6366c078:src/cyanrip_main.c:1095-1100`; corrected 2026-12-09 from the fork's round 45 lap 9 S19). *The record before that:* **⚠ it ABORTED the rip (`EINVAL`) on a drive that reports speed as "unchangeable"** (the Pioneer BDR-209D does) — so the ladder parses `speed_changeable` and never sends `-S` to a speed-locked drive (real-hardware finding, 2026-07-01). **What that finding measured was cyanrip, not the drive:** cyanrip refused `-S` when the drive did not *advertise* speed selection; upstream `0be45a36` (2026-10-10, in `.29`) tries it anyway and aborted only if the drive refused, and from round 37 not even then. On the BDR-209D no set speed took effect: round 38's drive test (`rig_scripts/drivespeed.txt`, 2026-11-09 and 10) read every rip at about 3x whatever `-S` asked (our round 38 lap 17 S5). **When the ladder sends it** (`read_speed_lock.py`, TASKS R456, 2026-12-27): after a pass whose `Speed:` line says *changeable*, or `default (drive not asked whether it can change speed)`, which only a build that reads on after a refusal prints; any other wording locks (R95). `Speed: 8x` is what was asked, not what happened, so each slower pass is judged by its tracks' `Extraction speed:` against the pass before, and where the middle one has not fallen to 0.85 of it no speed is sent again |
| `-l <n,n,…>` | rip only these 1-based track numbers | **two producers:** the user's per-track "Rip?" checkboxes (a deliberate partial rip, since v0.5.7) and the per-track auto-fix re-rip (a cheap targeted re-read). Empty = whole disc, which is also what "every track ticked" sends. |
| `-N` | disable cyanrip's own MusicBrainz lookup | **always** (Critical rule #5 — the GUI feeds tags via `-a`/`-t`, so cyanrip stays offline and never shows its interactive prompt) |
| `-a <k=v:k=v…>` | album-level tags | from the GUI's fetched+edited metadata |
| `-t <n=k=v:…>` | per-track tags (1-based) | from the GUI's metadata |
| `-D <scheme>` / `-F <scheme>` | directory / filename naming scheme | translated from the Settings path template (`%A`/`%d`/`%t`-style tokens; `scheme_from_template`). **`%t` in the file name is sent as `0{track}` for a disc of nine tracks or fewer** (TASKS R524): cyanrip pads only when the disc has more (`cyanrip@458667a0:src/naming.c:269-278`), and a track number has two digits on every disc here, as EAC writes it. **In `-D` there is no track**: `{track}` renders as the word `track` and `{title}` as `Unknown track`. **Two tracks whose `-F` gives one name are one file**: cyanrip prints *"WARNING: tracks 1 and 2 resolve to the same file … one will overwrite the other!"*, keeps the second and ends `Rip completed:  yes (2 of 2 tracks)` at exit 0 (`cyanrip@458667a0:src/cyanrip_main.c:6252-6274`), so the argv builder refuses such a rip (`adapters/cyanrip_shared_names.py`) |
| `-G` | disable cover-art embedding | **always** — the GUI does all cover art itself (`cover_art.plan_actions(ripper_fetches_art=False)`: fetch from the Cover Art Archive, embed via metaflac, folder copy), so the ripper is never asked to. It was sent only when art was off until 2026-08-23 (`_build_rip_argv` in `adapters/cyanrip_backend.py`). **It turns off embedding only**: the log's *"No MusicBrainz release ID at cover art lookup"* line belongs to the Cover Art DB query, which is `-U` (cyanrip@174a134:src/coverart.c:382-392). We send `-U` too, from 2026-09-30 (next row), so that line is gone from logs written since; logs from before still carry it |
| `-U` | disable the Cover Art DB query | **always**, from 2026-09-30 (`_build_rip_argv`). Under `-N` the query cannot succeed (its release ID comes only from cyanrip's own lookup), so it only ever wrote *"cannot search Cover Art DB!"* into the log. The fork measured the change (their round 30 lap 5 S15): with and without `-U`, every checksum identical and that one line the only difference. The flag is upstream's as well as the fork's (`cyanrip@891c79e:src/cyanrip_main.c:2412`) |
| `-W` | keep a pre-emphasised disc's samples (no automatic de-emphasis) | **always**, from 0.7.102. The contract and its history are the *De-emphasis* paragraph below the `cd-paranoia` section |
| `--diagnostics <file>` | write cyanrip's machine-readable diagnostics record | **always**, a unique relative name per rip (`diagnostics_args`, `diagnostics_record.DIAGNOSTICS_FLAG`). It is the only record of a run refused during argument validation, which opens no logfile. Spelled `-j` until 2026-10-13: the fork retired its four short options (`-j`, `-k`, `-u`, `-x`) for `.23`, and every build that takes `-j` also takes `--diagnostics` (their round 32 lap 5 S10). Long-only at the pin (`cyanrip@891c79e:src/cyanrip_main.c:2343`). **Not gated on the build, unlike `--consumer`**: it is fork-only, and stock 0.9.3.x, the COPR fallback, parses options with `getopt` and no long options, so it exits 1 on this flag as it did on `-j` (0.9.3.1's option string at `cyanrip@063d848:src/cyanrip_main.c:1461`, `case '?': return 1;` at `:1797-1798`; 0.9.3's is the same string, at `cyanrip@6f7f238:src/cyanrip_main.c:1460`). Found by the 2026-10-19 documentation audit; not yet triaged |
| `--prefer-accuraterip-match` | at the `-Z` repeat limit, keep the read AccurateRip matches (v1 or v2, confidence ≥ 1, the higher confidence winning) over the read most reads agreed on; nothing changes when none matches | on every rip whose build is known to accept it (`prefer_accuraterip_match_args_for_build` → `fork_source.accepts_prefer_accuraterip_match`, keyed on the build tag, the same gate as `--consumer`). The fork's `.27` added it (`cyanrip@709337a:src/cyanrip_main.c:1809-1834`, P1 at `cyanrip@302dba8:PROVIDER-CONTRACT.md:61`); **the set lists every build from `.27` (added 2026-10-26, when the fork's round 36 lap 10 was filed) to `.41`** (`fork_source.BUILD_TAGS_ACCEPTING_PREFER_ACCURATERIP_MATCH`), so every rip on the approved build and the build under test sends it. *Until `.27` was listed this row read "No build is listed yet", and the verified-read chase (TASKS R7) kept such a read; it still does on an older build* |
| `--reread-time-limit <seconds>` | after each whole-track `-Z` read of a track that has not converged, once its reads have taken that long, no further read starts (checked between reads, so the first always runs) | **on the securing pass, from round 39** (2026-11-11), and from 0.7.138 on an album pass that reads with `-Z` (TASKS R49), to a build whose contract lists it (`adapters/reread_time_limit_args.py` → `fork_source.accepts_reread_time_limit`: `.28` `3f288fb`, `.29` `8d2ca72`, `.30` `5cc1c6b`, each its contract's P1 line 62, and every build since, to `.41`, as `fork_source.BUILD_TAGS_ACCEPTING_REREAD_TIME_LIMIT` lists them). The seconds are the largest of the pass's tracks' budgets, each max(5 × length, 2 × album-pass read time) (`securing_time_limit.securing_pass_time_limit`), and for the album pass 5 × the longest track's length from the disc's table of contents (`album_pass_time_limit`); none is sent when a track's length is not stated. Range-checked at the chokepoint, 1 to INT32_MAX as the option's own table bounds it (`cyanrip@5cc1c6b:src/cyanrip_main.c:3214`), and refused without `-Z`, which cyanrip refuses too (exit 64, `:3414-3417`). Never on a verified-read chase read, which has no `-Z`: the chase checks the same budget itself |
| `--reread-until-accuraterip <conf>` | under `-Z`, an agreement on a read AccurateRip does not match, on a track it holds at confidence `conf` or more, does not end the track: it reads on until a read AccurateRip matches at `conf` or more, or a limit (`.31`, their round 39 lap 1 S4) | **`2`, on every pass that reads with `-Z`, from round 39**: the securing pass from 2026-11-11, and the album pass when it reads with `-Z` (Archival Exact's uniform secure re-read, the rig sheet's section N, or a read-speed ladder pass that escalated `-Z`) from 2026-11-12, after the fork's round 39 lap 3 S15 found that pass sending `-Z 2` alone (`reread_until_accuraterip_args.confidence_for_pass`, the one decision; never on a pass without `-Z`, so never on a verified-read chase read). Sent to a build whose contract lists it (`adapters/reread_until_accuraterip_args.py` → `fork_source.accepts_reread_until_accuraterip`: `.31`, `round-39-lap-01-provider-contract-g6eacb8b.md` P1 line 63, and every build since, to `.41`, as `fork_source.BUILD_TAGS_ACCEPTING_REREAD_UNTIL_ACCURATERIP` lists them). Range 1 to INT32_MAX (`cyanrip@e531a33:src/cyanrip_main.c:3345`), refused without `-Z` by us as by cyanrip (exit 64, `:3553-3556`). Its lines (the early end, the clause in the limit lines, the `Secure re-read:` row) are read by `reread_ar_overrule.py` |
| `--overwrite-existing` | replace files this rip would write that already exist; without it `.37` refuses such a rip at exit 64 with a sentence naming the file (the fork's round 44 lap 3 S33, lap 5 S6); `.36` takes it as a no-op | **only** on a rip our overwrite guard cleared (the person's or a script's Replace in `_confirm_known_overwrite`, carried as `RipParameters.overwrite_existing`) and on our own re-read of a rip we started (a read-speed ladder retry, the securing pass, a verified-read chase read), from round 44 (`adapters/drive_flags_args.py`). Every other route sends nothing, so `.37`'s refusal is the backstop. **One drive test checks that backstop on the rig** (from 0.7.137, the fork's O): the Full acceptance run's H3 rips one track three times into one folder by `cyanrip` steps, the third through the `(overwrite-existing)` placeholder (`uiscript/gated_flags.py`, the same gate), and judges the refusal and the replacement by the files' hashes (`compare-folder-files`). Sent to a build whose contract lists it (`fork_source.accepts_overwrite_existing`: `.36`, P1 line 88 of `round-43-lap-05-provider-contract-g93422c9.md`; `.37`, P1 line 91 of `round-44-lap-05-provider-contract-g01fbb78.md`; and every build since, to `.41`, `fork_source.BUILD_TAGS_ACCEPTING_OVERWRITE_EXISTING`) |
| `--lock-tray` | hold the drive's tray shut from its open to cyanrip's exit (PREVENT ALLOW MEDIUM REMOVAL), released on every exit cyanrip runs, not on SIGKILL; the header's `Tray lock:` row says whether the drive held it (the fork's round 44 lap 3 S18, lap 5 S5) | **every pass of every app rip**, from round 44 (our R223, EAC's tray lock), to a build whose contract lists it (`fork_source.accepts_lock_tray`: `.37`, P1 line 67, and every build since, to `.41`, `fork_source.BUILD_TAGS_ACCEPTING_LOCK_TRAY`). A drive that refuses it is said in the report (`rip.tray_lock`) as a measurement, never a failure |
| `--stop-track-file <path>` | read the file at most once a second while a track is read and at each `-Z` read boundary, and stop reading a track once the file holds its number; the rip goes on to the next track. An empty name is refused at exit 64 (`.39` rebuilt, the fork's round 46 lap 3 S4; `cyanrip@b01dfff0:src/cyanrip_main.c:2318-2366`, the refusal `:4981-4984`) | **every pass of every app rip** (the album pass and each read-speed ladder retry, the securing pass, each verified-read chase read), from 0.7.138 (TASKS R49), the rip's one stop file, to a build whose contract lists it (`fork_source.accepts_stop_track_file`: `.39` rebuilt, P1 line 71, `.40` and `.41`). *Stop this track* adds the track's number to it. **The path is absolute and names no home folder** (TASKS R392; the next paragraph says why): `stop_track.create_stop_file` makes it with `mkstemp` in the system's temporary folder (`tempfile.gettempdir()`), the folder the securing pass and the chase already run in, and the argv chokepoint checks it with `stop_track_file_args.stop_track_file_problem`: absolute, in no home folder (`export_redaction.names_a_home`, the export's own test of one, with this machine's home), no control character, at most 4,096 bytes; a bad path is raised as `RipError`, never dropped. A temporary folder that is itself in a home gives no stop file: the rip goes on, the live log says why and the control is greyed out. 0.7.138 made the file in the rips folder, so every log it signed names the home folder |
| `--read-c2` | read each sector with its C2 error pointers, into the `--diagnostics` record; refused without `--diagnostics` (exit 64, `cyanrip@a815ed3:src/cyanrip_main.c:4432`) | **never from an app rip** (the argv chokepoint refuses it, `drive_flags_args.assert_no_read_c2`). Only the drive scripts `drivecap.txt`, `drivespeed.txt` and, from 0.7.137, `drivecapdamaged.txt` (its D and D2, the Full acceptance run's Z3 and Z15: the fork's K1 and K2, read by `compare-c2-positions`) send it, as the `(read-c2)` placeholder, which expands only for a build whose contract lists it (`.37`, P1 line 66, and every build since, to `.41`) and only beside `(diagnostics)` (our round 44 lap 2 S19). **What the drive answered is kept in its profile** (TASKS R322, `c2_result.py`): *flagged*, *refused* or *nothing flagged*, from the record's `c2_reads`, `c2_reads_dropped` and `c2_refused_reads`, and null, *not asked*, for a drive no drive test has asked |
| `--measure-accurate-stream` | from `.38`: before the rip, read one 25-sector span of the longest audio track five times, each after reading 1200 sectors past it, and print `Accurate stream measured:` with how many re-reads lined up byte for byte with the first (`cyanrip@6366c078:PROVIDER-CONTRACT.md:58`; the line's forms, `cyanrip@6366c078:src/drive_caps.c:420-475`) | **never from an app rip** (the argv chokepoint refuses it, `drive_flags_args.assert_no_measure_accurate_stream`). **From 0.7.137 one drive step sends it** (TASKS R342, the fork's HW-30): the Full acceptance run's U3, `cyanrip -N -d (device) -I (measure-accurate-stream) (consumer) (diagnostics)`, whose placeholder expands only for a build in `fork_source.BUILD_TAGS_ACCEPTING_MEASURE_ACCURATE_STREAM` (`.38` to `.41`, held to the filed provider contracts by `tests/test_measure_accurate_stream_step.py`) and whose line passes the scripted sanitiser and the chokepoint as every scripted argv does; `record-accurate-stream` then reads the line it printed. A log that carries the line is read into `rip.accurate_stream_measured` (`accurate_stream_measured.py`) |
| `--stop-disc-at-exit` | from `.38`: ask the drive to stop the disc spinning as cyanrip exits (P1 line 69 of `round-45-lap-09-provider-contract-g43349d5.md`; the fork's round 45 lap 1 S11, HW-27) | **never from an app rip** (the argv chokepoint refuses it, `drive_flags_args.assert_no_stop_disc_at_exit`). **From 0.7.137 one drive step sends it** (the fork's T3, our round 45 lap 2 S25): the Full acceptance run's R4 opens its hour of cooling with `cyanrip -N -d (device) -I (stop-disc-at-exit) (consumer) (diagnostics)`, whose placeholder expands only for a build in `fork_source.BUILD_TAGS_ACCEPTING_STOP_DISC_AT_EXIT` (`.38` to `.41`, held to the filed provider contracts by `tests/test_thermal_cooling_step.py`); on another build the line sends nothing and says so |
| `--prefer-disc-isrc` | **accepted and ignored since `.35`**: the disc's own ISRC is used by default wherever the disc returned a valid ISO 3901 code, over the one `-t` or CD-TEXT gave, track by track (`cyanrip@6366c078:src/cyanrip_main.c:2117-2130`; corrected 2026-12-09 from the fork's round 45 lap 9 S19). Through `.34` it chose the disc's ISRC over the MusicBrainz code passed in `-t` | sent only when the setting (`Config.prefer_disc_isrc`, on by default) asks for it **and** the build is known to accept it (`prefer_disc_isrc_args_for_build` → `fork_source.accepts_prefer_disc_isrc`, keyed on the build tag, the same gate as `--consumer`). Fork-only, from `.24` (`93afa15`, round 35's build under test; `cyanrip@93afa15:src/cyanrip_main.c:2415`); `.23`, the pin then, does not list it, so it is withheld from `.23` and every build before it; every build from `.24` to `.41` is in `fork_source.BUILD_TAGS_ACCEPTING_PREFER_DISC_ISRC` |
| `-T <mode>` | filename-sanitation scheme applied to tag values before they become path segments | **always, pinned to `unicode`** (`SANITISE_MODE`). Never defaulted: we passed nothing here until 2026-08-23, so every rip inherited whatever default the build shipped while the naming preview and the overwrite guard predicted a two-glyph table — an unpredicted `<` → `‹` silently overwrote a finished 14-track rip. `unicode` is the fork's own default, so the pin is a no-op today and a fence tomorrow; the `os_*` modes substitute *fewer* characters (only those the build's OS forbids), so they are not a way to ask for the look-alikes |
| `-c <n>/<m>` | disc number / total discs | whenever the release carries a usable disc position, including `-c 1/1` on a single disc. Range-checked in `_disc_position` before it becomes argv — cyanrip refuses the whole rip on a bad value |
| `--consumer <name>/<version>` | who drove the rip, recorded verbatim in cyanrip's logfile | only when the ripper build is known to accept it (`consumer_tag_for_build` → `fork_source.accepts_consumer_flag`, keyed on the build tag, not the version). Fork-only; the tag is validated at the argv chokepoint |

**No word of a rip's argv names a home folder (TASKS R392).** cyanrip copies its
argv into the `Invoked as:` line of the log it signs (`Log FUN512:`), and a signed log
cannot be redacted without failing `--verify-log`, so every bundle
(`export_redaction.redact_member` keeps a signed log as written, by design) and every
evidence filing carries whatever that line names. argv[0] is not forwarded: the
host-exported wrapper's own path never reaches the container, whose logs name its
binary (`Invoked as:     /usr/local/bin/cyanrip` in every rig log, e.g. the round 32
Full acceptance run's app log, `tests/fixtures/evidence/docs/handshake/artifactsround32/round32fullplatterpusapplog.txt:317`,
beside the host argv at `:310`). Every path we pass is relative to the folder the pass
runs in (`-D`, `-F`, `--diagnostics`) or, for the stop file, absolute in the system's
temporary folder. Each pass's working folder is its `Popen(cwd=…)`
(`adapters/cyanrip_backend.py:598`):

| pass | working folder | where it is chosen |
|------|----------------|--------------------|
| album pass, and each read-speed ladder retry | the rips folder, `RipParameters.output_dir` | `workers/rip_worker.py:2503` (`out_dir = output_dir or self._params.output_dir`; the album call at `:2070` names none) |
| securing pass | `tempfile.mkdtemp(prefix="platterpus-refix-")` | `workers/rip_worker.py:3464` |
| verified-read chase, one folder per read | `tempfile.mkdtemp(prefix="platterpus-verified-read-")` | `workers/verified_read_run.py:159` |

So no one relative name serves every pass: the album pass's folder is usually in the
home and the others are not, and a name relative to one climbs out through the home
from the other. Moving the temporary folders into the rips folder would make one
work, at the price of putting re-reads' logs under the root `_find_log_path` searches
for the album's log (the #20 shape). The system's temporary folder is the one the
container is known to see at the same path: the securing pass's `--diagnostics` record,
a name relative to its temporary working folder, was written by cyanrip in the
container and kept by the host (`securing_pass_record` `kept` in the 2026-10-22 and
2026-11-14 Full acceptance runs' reports, `tests/fixtures/evidence/docs/handshake/artifactsround36/round36full1022asecurerereadreport.json`
and `…/artifactsround40/round40fullrepeatrip1report.json`), and the 2026-10-13 app log
records that pass starting with `cwd=/tmp/platterpus-refix-…` (`:310` above). Whether
cyanrip *reads* the stop file there while it rips is shown only by hardware: the Full
acceptance run's Z18, *Stop this track* on the damaged disc. The one probe that names
an absolute path, `--verify-log <log>` after each rip, reads a log and signs nothing,
and its output reaches only the report, which the export redacts.
`tests/test_stop_this_track.py` holds both halves: every pass, run by a real program in
its own folder, resolves the one file, and no word of any argv a rip builds names a
home.

**Gap/pregap handling (`-p`) — deliberately never passed.** cyanrip's default
gap behaviour already matches EAC's, so we pass **no `-p`**. Verified against
upstream README §"Pregap handling" (0.9.3.1 + master): *"By default, track 1
pregap is ignored, while any other track's pregap is merged into the previous
track. This is identical to EAC's default behaviour."* The contract, for the
record: `-p` is a **per-track** override — `-p track_number=action`, repeated
separately for each track (track index 1–197) — with actions `default` (merge
into previous, drop on track 1), `merge` (into current track), `drop` (delete
the pregap — **breaks cyanrip's no-discontinuities guarantee; not archival**),
and `track` (split into a new track, which **renumbers all following tracks**
and would desync our per-track `-t`/`-l`/progress/AccurateRip alignment). There
is no global form: a bare `-p default` parses as track 0 and aborts the rip.
Only the default (no flag) is archival-safe, which is why it's the only mode we
use. See `docs/eac-parity.md` Part A (pre-gaps in the cue) for the `INDEX 00`
cue-metadata question (separate, decision-gated).

**Tag string syntax (`-a`/`-t`) — a real trap, now escaped rather than substituted:**
the value list is `key=value:key=value`, parsed by FFmpeg's `av_dict_parse_string`
after cyanrip's `append_missing_keys()` pre-splitter. That pre-splitter used to
split on `:` naïvely, so until round 7 lap 31 we swapped a literal `:` for the
look-alike `∶` (U+2236) and repaired it post-rip. It is escape-aware in both the
fork and upstream (verified in their `src/naming.c`), so every tokenizer-special
character (`: \ = '`) is now **backslash-escaped** and the real colon goes in and
comes back out (`_escape_meta_value`; this paragraph said "substitute" until
2026-09-25, a year-old description of code that had changed).

**Control characters in tag values** (maintainer decision D14, 2026-09-25). The
four values that become folder and file names (album artist, album title, track
title, track artist) **refuse** a C0 control character or DEL before the rip
starts. The seven that only ever become tags (genre, label, catalog number,
barcode, year, ISRC, release id) come from MusicBrainz and cannot be edited, so
each such character is **replaced with a space** at the argv chokepoint
(`tag_hygiene`, applied in `_metadata_args`), logged, and recorded in the
report's `disc.tag_control_characters_replaced`. One definition of "control
character" serves both rules (`settings_validation.is_control_char`), and a
property test holds that no control character reaches `-a`/`-t` from any field.

**Filename / path cross-filesystem safety (the `-D`/`-F` output on disk).**
cyanrip builds each folder/file segment from the naming template with the fetched
tag values substituted in, and sanitises them with the scheme `-T` selects: we
pin `unicode`, which swaps the ten characters of `crip_char_replacement[]` for
Unicode look-alikes (full table in the cross-filesystem paragraph below, and in
`naming._VALUE_SANITISE`). The two that matter most on the primary Linux target:
`:` → `∶` (U+2236) and a `/` *inside a value* → `∕` (U+2215) (a `/` in the
template itself stays a real separator). On ext4/btrfs — the Bazzite target — the
only truly-illegal filename bytes are `/` and NUL, and both are covered: `/` is
mapped, and NUL can't reach here because MB values are text and the
Settings/config boundary rejects every control character
(`settings_validation._has_control_char`). So on the target filesystem the output
is always writable, and any genuinely-unwritable name fails the rip **loudly**
(captured stderr + log), never silently.

**A name over 255 BYTES** (TASKS R88). Linux limits each path component to 255 bytes
(`NAME_MAX`). A build before `.28` does not shorten a longer one (no `NAME_MAX`
handling in `cyanrip@eca33dc:src/naming.c`): a track title of 90 Japanese characters
(270 bytes) read the whole track and then failed at file creation. **Since `.28` cyanrip
cuts it** (`CRIP_NAME_MAX`, `cyanrip@9559c6fd:src/naming.c:663-828`, the same in every
build to `.42`) and prints a `Names shortened:` block, which our parser reads. Its rules,
which `ripper_path_names.py` follows and `tests/fixtures/ripper_path_names.json` holds to
the C code's own answers:

- bytes come off the end of the **longest tag** in the name, the later of two as long, and
  never inside a character, so the name can end up to three bytes under 255;
- the track number and the scheme's own text are never cut, so a name these alone keep
  over 255 bytes is left whole and cannot be made;
- the same step (their round 36 lap 12 S10) writes a name that is only `.` or `..` with
  look-alike dots, and puts a `_` after a Windows device name: the album `CON` is the
  folder `CON_`;
- and every build reads a tag with the spaces at its ends taken off (`av_get_token`), so
  `Alb ` in `%d (%Y)` is `Alb (1999)`.

**What we do with it (2026-12-28).** The overwrite guard looks for the cut folder, and for
the one an older build made (`main_window_helpers.known_album_folders`). A long FOLDER name
is refused before Start only when the installed ripper does not cut (older, stock, or its
version could not be read), or when no cut can help. **A track's file and the rip log are
held to 255 bytes less the longest ending we add, whatever the ripper**: Platterpus writes
files beside cyanrip's, named by adding an ending to its name (the securing pass's
`….flac.platterpus-refix.tmp`, the ` (EAC-compatible).log`, the `.platterpus.json` report),
and beside a name cut to exactly 255 bytes those fail (`ENAMETOOLONG`). Every such ending is
defined in `sibling_names.py` and every writer builds its name there, so the margin is
derived, not typed: 234 bytes for a track's FLAC and 230 for the rip log today.
`adapters/cyanrip_name_lengths.py` decides; the track table says it before Start
(*"Track 7’s file name would be 280 bytes; the limit is 234 — shorten its title."*, the
rest counted), and `_build_rip_argv` raises `RipError` on the same finding for any other
route. A refused track or log name still shortens the TAG with the name.

**`.` and `..` are *ours* to reject, not cyanrip's to map** (audit, 2026-07-31).
"Writable" was doing too much work in the paragraph above: the two segments POSIX
reserves for *this* and *the parent* directory are not illegal **characters**, so
nothing in cyanrip's sanitiser touches them — an album titled `..` made `-D`
resolve one level **above** the output directory and the rip landed outside the
folder the user chose. Identical to the `%Y` escape fixed 2026-07-28, which was
closed only for the one token Platterpus substitutes itself. So the four
path-bearing values we pass — `album_artist`, `album`, per-track `title` and
`artist` — are validated **before** the argv is built:
`settings_validation.path_segment_issue` refuses a value whose stripped form is
`.` or `..` (and any control character), the track table shows that message
before Start, and `cyanrip_backend._reject_path_reference_values` raises
`RipError` rather than build the rip. Deliberately *only* those two names: `...`,
`..and Justice for All` and a trailing dot are ordinary Linux directory names and
are left alone, because re-sanitising cyanrip's naming is exactly what Critical
Rule #3 forbids. Values that only ever become tags (genre, barcode, catalog
number, ISRC, label) are not path-bearing and are not checked.

**Not sanitised — a documented cross-filesystem limitation, not a silent bug**
(naming audit, 2026-07-08; the character half corrected 2026-08-23). cyanrip
*does* remap the other Windows/NTFS/exFAT-reserved characters. Under
`-T unicode` — the mode `cyanrip_backend.SANITISE_MODE` pins —
`crip_char_replacement[]` substitutes `<` → `‹` (U+2039), `>` → `›` (U+203A),
`|` → `│` (U+2502), `?` → `？` (U+FF1F), `*` → `∗` (U+2217), `\` → `⧹` (U+29F9)
and `"` → `“`/`”` (U+201C/U+201D, chosen by a parity flag no lookup table can
express), alongside the `:` and `/` above. That table is read out of the fork's
generated provider contract P7b and mirrored in `naming._VALUE_SANITISE`, never
observed one glyph at a time — the two-entry guess it replaced is what let an
unpredicted `<` → `‹` silently overwrite a finished 14-track rip on 2026-08-23.
What genuinely is *not* remapped: the reserved device
names (`CON`, `PRN`, `AUX`, `NUL`, `COM1`–`9`, `LPT1`–`9`), trailing
dots/spaces, and case collisions (two titles differing
only in case collide on those case-insensitive filesystems). All of these are
legal on Linux, so a rip to the native
library succeeds; they bite only when the output directory is on a mounted
NTFS/exFAT volume or the library is later copied to Windows/macOS. Platterpus
deliberately does **not** re-sanitise the names cyanrip produces — Critical Rule
#3 (the ripper owns naming; overriding it would duplicate cyanrip's logic and
break the Settings naming preview↔reality round-trip). The non-overriding
mitigation shipped 2026-07-21 (maintainer-approved): a **non-blocking Settings
warning** (`settings_validation.cross_fs_hazards`) flags a naming template whose
*literal* text is Windows-unsafe (reserved chars/device names, trailing
dots/spaces). Hazards inside tag **values** remain out of reach by design — they
are produced at rip time by cyanrip's own sanitiser — so this paragraph stays
the honest record of that residual limitation.

**Info / probe flags:** `-I -N -l 1` (info-only, computes DiscID/CDDB locally, no
network — `disc_info`; one track's block, because each block costs the drive a search
of that track's sub-code for an ISRC which nothing of ours reads, and the header is the
same without them. In full, without `-l 1`, when the disc has no track 1, which cyanrip
refuses before its header with `Invalid rip index 1, list has N tracks!` and exit 64, and
when the disc's text is wanted for every track: `adapters/disc_look.py`, TASKS R532,
measured with `.42` and `.43` on disc images); `-V` then `--version` (version — `cyanrip_cli.VERSION_FLAGS`,
and the probe table below says why two); and `--verify-log <log>` after every rip
(`cyanrip_cli.VERIFY_LOG_FLAG`, run by `adapters/ripper_log_verify.py` off the GUI
thread), which checks the log's `Log FUN512:` signature and lands in the report as
`ripper_log_verification`, tri-state, with a non-zero exit read against the build
tag so a build that lacks the flag is *not determined* rather than a failed log. **The info and version probes are strict about the exit
code** (`CyanripImpl._run(strict=True)`): a non-zero exit is logged with
cyanrip's own output *and* raised as `RipError`, never returned as text. A
recognised version flag prints `cyanrip <version> (<vcstag>)` and returns **0**
(0.9.3.1's `case 'V':` logs the banner and returns 0), so a run in which *every*
flag failed points at the host export / container — but a single non-zero exit
does not, because stock builds after 0.9.3 reject `-V` themselves. The
`--doctor` routing check additionally requires a *recognisable version* in that
output (`preflight.version_banner`, which reuses the dependency subsystem's
`parse_version`) — output with no version means the check FAILS, because the
check exists to prove the chain reaches cyanrip and any-string-accepted is not
proof. It scans for the versioned **line** rather than line 1: a cold Distrobox
container prints its own startup chatter first, and stderr is folded into stdout
by `run_capture`. **cyanrip's offset-finder is used
from 2026-11-25** (TASKS R150, `PLANNING.md` KDD-50): its `-f` is a "find drive
offset" mode (verified against 0.9.3.1 + master getopt/help, 2026-07-21: `-f
Find drive offset (requires a disc with an AccuRip DB entry)`). An earlier build
that ran it regex-scraped "offset…N", read a default 0, and silently overrode the
correct list value, so it was removed until the re-vetted integration described
under *The offset search* below: `CyanripImpl.find_offset` reads cyanrip's own
summary line only (`parsers/cyanrip_offset_search.py`), keeps a value only when
two or more of the disc's tracks agreed, and the drive ledger never lets it
replace an offset the user typed or one already confirmed. The bundled
AccurateRip drive-model list (`adapters/accuraterip_offsets.py`) and manual entry
remain the first sources. *(This corrects an earlier version of this paragraph
that mis-described `-f` as "force-overread" — overread is `-O`, now the
Settings "Overread" toggle.)*

**Expected output we parse** (`parsers/cyanrip_log.py`, `parsers/cyanrip_info.py`):
the finish log's banner (`Drive:`, `Disc tracks: N`, `Speed: default
(unchangeable)` → `speed_changeable`, offset → `read_offset`, `DiscID:` →
`disc_id` and `CDDB ID:` → `cddb_id` — both TOC-derived, used as the "same
physical disc" key by the re-rip comparison), per-track blocks (`Track N
ripped and encoded …`, `EAC CRC32:`, `Accurip v1/v2: … (accurately ripped,
confidence N)`, `Accurip 450:` → the offset-variant match, `(after N rips)` →
`rip_count`, extraction speed/quality,
`Done; (M out of N matches …)` / `(no matches found, but hit repeat limit of N)`
→ `secure_rerip_converged`; for a limit hit, the fork's `at most M reads agreed`
or, under the old wording, the counts on the `Repeating ripping (k out of N
matches …)` lines before it → `secure_rerip_agreement`, a count that is exact or a
floor, never read for its checksum), the AccurateRip summary, album loudness, and the
`Log FUN512:` signature. cyanrip writes its own `.log` + `.cue`; a **cancelled**
rip on stock 0.9.3 wrote neither, and on the fork its log says how it stopped and is
signed (*"Rip completed: no (interrupted by SIGTERM, 2 of 14 tracks)"*, the
console closed mid-rip on 2026-12-22). **Note:** the banner block yields `drive`,
`read_offset`, `disc_id`, `cddb_id`, `speed_changeable`, the disc duration,
and — added with the v0.5.12 EAC-layout work — `album`, `album_artist`,
`c2_pointers` (from `C2 errors:`; whether the rip *used* C2, never True) and
`c2_declared` (what the drive's capabilities page *declares*, never what the
drive can do: `c2_declaration.py`, round 39 lap 3 S14), `paranoia_level`, `overread_mode`, `gap_detection` (the `Gaps:`
block) and `output_formats`. Per-track, the parser also yields `start_sector`
/ `end_sector` (`Start LSN:` / `End LSN:`, which build the EAC-layout TOC
table) and `pregap_sectors` (`Pregap LSN:`). cyanrip prints **two cache lines,
and neither is a cache-defeat verdict** — which is why there is no `cache` field
to parse: `Cache model:` is libcdio-paranoia's *modelled* size, and
`Cache probe:` is the fork's cache probe's own measured readback result (`-x`, `--cache-probe` from `.23`). Both are
in `parsers/cyanrip_log.py`'s `_IGNORED_DISC_LINES` with a reason (see the
cache-handling note below; this corrects two earlier versions of this doc — one
that implied a `cache` field, one that said cyanrip prints no cache line at all).

Two corrections to the paragraph above, both from the 2026-07-31 pass:

- "extraction speed/quality" described the **legacy log format**'s fields, not
  cyanrip's. **Stock** cyanrip 0.9.3 prints **no per-track speed, elapsed time or
  quality** at all (that is the §2.3 gap below), so `extraction_speed` /
  `extraction_quality` are `None` on every track of a stock log. The fork prints
  `Extraction speed:` and `Elapsed:`, so fork logs carry a value (round 29's Full
  run on `.18`, `docs/handshake/artifactsround29/`: `Extraction speed:  0.9x`).
- `Appended:    N frames of silence` **is** parsed now, into
  `TrackResult.appended_silence_frames` (see the graduation note below).

**Lines a FORK of cyanrip will print, which we already parse — *fork-only, NOT in
0.9.3*.** The maintainer is fixing cyanrip in their own fork, and Platterpus reads
the new rows so one build serves both. **The default install is the fork at
`FORK_PIN`** (`deps/fork_source.py`, built over the stock COPR package), **which
prints them**; stock **cyanrip 0.9.3 is only the COPR fallback** left when the fork
build fails, and on it every field below stays `None` and every surface behaves
exactly as it did (for a log it wrote; a rip on it today is refused at argument
parsing, see `--diagnostics` in the flag table). Full specification and evidence
per row: [`cyanrip-fork.md`](cyanrip-fork.md) Part C.

| Fork-only line (indented, per-track) | → field | EAC row it fills | Ask |
|---|---|---|---|
| `Sample peak:  -0.5 dBFS` — or a `Sample peak:` sub-header followed by `Peak:  -0.5 dBFS`, cyanrip's existing style for `True peak:`. Unit (`dBFS` or `%`) **required**; a value above full scale is refused and logged | `peak_level` (linear fraction) | `Peak level` | §2.1 |
| `Speed:  1.6x` / `Extraction speed: 1.6 X` (indented — the column-0 `Speed:` row is the drive's speed-changeability and is unaffected) | `extraction_speed` | `Extraction speed` | §2.3 |
| `Elapsed:  161.00 s` (also `Elapsed time:`, `Rip time:`, `Extraction time:`, `Time taken:`; unit `s`/`sec`/`secs`/`seconds`) — **a scalar with a unit, not a clock.** The `(HH:)MM:SS` sibling rule was retired 2026-08-21: it matched 0 of 19 committed fork logs and 0 of 11 stock logs, and the fork's pre-split combined line `Elapsed:  %s (%.1fx)` was refused by its end-of-line anchor anyway. The shipped build emits `Elapsed:  %.2f s`, split from that combined form at their `89eb849` | `extraction_elapsed_seconds` | *none* — rendered as an extra `Extraction time` row, never converted into a speed | §2.3 |
| `Secure re-read: converged (2 out of 2 matches)` / `did NOT converge (…)` / `not attempted`; or the existing `Done; (…)` text routed through the log so it arrives **indented** | `secure_rerip_converged` (True / False / left alone) | drives the `Test CRC`/`Copy CRC` pair vs the "not confirmed reproducible" caveat (worded by `secure_rerip_agreement` since 2026-10-05) | §2.4 |
| `C2 errors:  supported by drive, not used` (column 0) | `c2_pointers` = `False` | `Make use of C2 pointers` | §2.5 |
| `C2 errors:      not declared by drive (capabilities page, not measured)` / `declared supported by drive (capabilities page), not used` / from `.41` `declared supported by drive (CD Read feature, not the capabilities page), not used`, where the CD Read feature declares it and the page does not (`cyanrip@178ed480:src/drive_caps.c`, round 48 lap 1 S7) (column 0; proposed in the fork's round 39 lap 3 S14 and built in `.32`, with `unknown (image)` for a disc image and the failed-query form unchanged, `cyanrip@edb73dd:src/drive_caps.c:117-125`, their round 40 lap 1 S4), read beside `.31`'s and earlier builds' `unsupported by drive` / `supported by drive, not used` / `unknown (capabilities query failed)` (`cyanrip@54d66666:src/drive_caps.c:117-122`) and upstream's `supported by drive` / `unsupported by drive`. Each branch's old and new spelling give one state; any other wording is `unrecognised`, the value kept and logged | `RippingInfo.c2_declared` (`declared_supported` / `not_declared` / `unknown` / `unrecognised`, or `not_present` when absent) and `c2_declared_reason` (report `rip.*`, schema v46); `c2_pointers` = `False` for both not-declared spellings and both "not used" lines | `Make use of C2 pointers` (`No`; never "the drive cannot") | round 39 lap 3 S14; round 40 lap 1 S4 |
| `Beyond disc: N of M frames refused (written as silence)` (`.24`+, printed only under `-O`, after `Appended:`; `cyanrip@93afa15:src/cyanrip_log.c:481`). Read as a pair or not at all; N above M is logged and left unstated | `beyond_disc_frames_refused` / `beyond_disc_frames` (report schema v37; a positive N raises the `beyond_disc_frames_refused` info issue) | *none* | round 35 lap 1 S11, TASKS R26 |
| `Filled in:   10 frames read without paranoia: 9 used, unverified; 1 not filled` (indented, `.43`, the last row of the track's Properties block, only where there were any; `cyanrip@af55cdef:src/cyanrip_log.c:996`; the fork's US-97). Frames libcdio-paranoia gave no audio for, each read once more by itself. Read as three numbers that add up, or not at all: a line that does not is logged and left unstated | `TrackResult.filled_in` = `FilledIn(frames, used, not_filled)` (`filled_in.py`); the report's per-track `filled_in` (schema v62) and the info issue `frames_filled_in`, which says whether AccurateRip, CTDB or a CTDB repair proves them, and otherwise that a database match of the whole track would | *none* | TASKS R527 |
| `AccurateRip 450: XXXXXXXX (not looked up: the whole track matched)` or `(not looked up: AccurateRip lists the whole track at confidence 0)` (indented, `.43`; `cyanrip@af55cdef:src/cyanrip_log.c:1465`, `:1468`; the fork's US-101). Until `.42` a track found whole had no such row. The checksum is kept, and nothing is read from the words: the confidence in the second is the whole track's | `accuraterip_offset`, with no confidence | *none* | TASKS R527 |
| `Tracks 1 and 2 would both be written to F; no track was read. …` or `F is the file of a track ripped before this one; the rip stops at this track. …` (column 0, `.43`, exit 64; `cyanrip@af55cdef:src/cyanrip_main.c:709`, `src/cyanrip_encode.c:2027`; the fork's US-114, our round 48 lap 10 S18), or, from `cyanrip@0f99de9d:src/cyanrip_encode.c:2031`, `F is the file of a track ripped before this one, by a link; the rip stops at this track. Remove the link, …` (its round 49 lap 1 S19). Until `.42` a warning, and the second track written over the first | `ripper_line_wordings.is_shared_name_refusal` and `is_linked_name_refusal`; the exit's own sentence in the hint, with ours after it. Platterpus refuses such a rip before Start (`adapters/cyanrip_shared_names.py`) | *none* | TASKS R527 |
| `<U+202B>` in any name the log prints (`.43`; `cyanrip@af55cdef:src/log_escape.c`): the nine characters that change the order text is shown in, U+202A to U+202E and U+2066 to U+2069, written as codes. The file on the disk has the character | `inbound_text.ripper_name` puts it back in a track's file, a file not written whole and the output folder; every other code in brackets stays as printed | *none* | TASKS R527 |
| `Accurate stream: declared supported by drive (capabilities page, not measured)` / `declared unsupported by drive` / `unknown (capabilities page not readable)` / `unknown (image)` (column 0, below `C2 errors:`, `.26`+; `cyanrip@cef0f629:src/cyanrip_log.c:967`, wordings `src/drive_caps.c:85-97`). Any other wording is `unrecognised`, the value kept and logged | `RippingInfo.accurate_stream` (`declared_supported` / `declared_unsupported` / `unknown` / `unrecognised`, or `not_present` when absent) and `accurate_stream_reason` (report `rip.*`, schema v39) | *none* | round 36 lap 1 S4 (read from their draft, to be confirmed against the lap) |
| `Recordable:     no, CD-ROM` / `yes, CD-R` / `yes, CD-RW`, each `(drive's current profile)`, or `unknown (image)` / `unknown (profile not readable)` / `unknown (profile 0x%04x is not a CD profile)` (column 0, below `Accurate stream:`, `.26`+; `cyanrip@cef0f629:src/cyanrip_log.c:969-970`, wordings `src/drive_caps.c:59-83`). An answer that contradicts its profile is `unrecognised` | `RippingInfo.recordable` (`cdrom` / `cdr` / `cdrw` / `unknown` / `unrecognised` / `not_present`) and `recordable_reason` (report `rip.*`, schema v39; CD-R or CD-RW raises the `recordable_disc` info issue). Not `cd_r_detected`, which is the legacy format's own verdict | *none* | round 36 lap 1 S5 (our F9) |
| `Kept read began:    2026-10-21T09:23:27Z` (indented, directly below `Elapsed:`, `.27`+, audio tracks only; UTC, `strftime("%Y-%m-%dT%H:%M:%SZ")`; `cyanrip@709337a:src/cyanrip_log.c:670-679`, `src/utils.h:278-284`). Read as an instant or not at all: any other value is `unrecognised` and logged | `kept_read_began` (the instant) and `kept_read_began_state` (`read` / `unrecognised`; report `not_present` when absent: an older build, a data track, or a time the ripper could not convert; report schema v40) | *none* | round 36 lap 7 S5 (their lap 4 S13, our lap 3 S6) |
| `    not written whole: o/2.flac` (indented, `.27`+, one per file a failed encoder left, directly below an `Encoder errors:` line that names a failed track; the path as `File(s):` builds it; `cyanrip@709337a:src/cyanrip_log.c:327-345`). Claimed only below `Encoder errors:`; the path is taken whole and bounded at 4,096 characters, the list at its first and last 100, every cut counted. **From `.42`** the same file is named as it happens too, at column 0 above the next track's block: `Not written whole: o/2.flac`, with ` (emptied, to leave room for the log)` where the disk was full (`cyanrip@132256ae:src/cyanrip_encode.c:1562`; TASKS R525); a file named twice is one file | `RipLog.not_written_whole` / `not_written_whole_total`; report `rip.not_written_whole` (screened, null when none named) and `rip.not_written_whole_not_kept` (schema v40); each raises the `file_not_written_whole` warning naming the file, and the status line names them; `RipLog.emptied_for_room` turns the words to a full disk and what to do | *none* | round 36 lap 7 S6 (their lap 4 S12, our lap 3 S5; their KNOWN-ISSUES item 22) |
| `Pregap source: sub-channel (not signalled by TOC; two searches read N and M frames, the first is used)` (indented, `.26`+, only when two searches disagree; `cyanrip@cef0f629:src/cyanrip_log.c:432-440`) | `pregap_search_frames` = `(N, M)`, and `pregap_source` = `sub-channel (not signalled by TOC)` (report schema v39; raises the `pregap_searches_disagree` info issue). A reworded trailer is kept whole as `pregap_source`, with no pair | *none* | round 36 lap 1 S6 (`subchannel-pregap-varies`) |
| `Pregap search: 37 sectors asked; 2 reads failed the CRC; 0 sectors gave no frame passing it; 3 frames were another sector's; 0 had no address; frames answer +0 sectors off`, then `; 200-retry pass ran` when the harder pass ran and `; LSN A to B undecided` when the search ended without an answer (indented, `.27`+, below `Pregap source:` or, when none is printed, below `Pregap LSN:`; one per track a sub-channel search ran on, found or not; `cyanrip@b2ffd42:src/cyanrip_log.c:476-489`, their P2 `cyanrip@b2ffd42:PROVIDER-CONTRACT.md:300`). The value is read whole by a bounded pattern; any other wording is `unrecognised`, kept (bounded, screened) and logged, with no count invented | `pregap_search` (`pregap_search.PregapSearch`: `asked`, `crc_failed`, `no_frame`, `elsewhere`, `no_address`, `shift`, `harder_pass_ran`, `undecided_from`/`undecided_to`, or `unrecognised`; report schema v40, per track, with a `summary`; null when no line: an older build, an image rip, a TOC or lead-in pre-gap). The rip audit names the counts beside an `unknown` pre-gap | *none* | round 36 lap 8 S21 (their S5) |
| `Track N read with no error reported.` (column 0, the track block's opener; the fork's PROPOSED rename of `Track N read successfully!`, their round 36 lap 8 S26, printed at `cyanrip@ca0f097:src/cyanrip_main.c:1966` in the old wording). Read before any build prints it; the old wording stays read for good, since every filed log carries it | the track's status, through the one predicate `cyanrip_log.read_reported_no_error` that every caller asks (the block loop, `finished_track`, the rip worker, the verified-read chase). It says the READ reported no error (no drive error, no paranoia skip, no `-Z` repeat limit); it is NOT a verification claim, and AccurateRip can still reject the track | *none* | round 36 lap 8 S26 |
| `Re-read limit:  600 s a track, checked between whole-track reads` (column 0, below `Retry limit:`, only when `--reread-time-limit SECONDS` is given; their round 36 lap 10 S11, built in `.28`, and **sent on our securing pass from round 39**, the flag's row above). Read before any build prints it: the seconds from the value's start, so a reworded trailer keeps them; a value without a whole number of seconds from 1 is `unrecognised`, kept and logged (`reread_limit.time_limit_state`) | `RippingInfo.reread_time_limit_seconds` / `reread_time_limit_state` (`read` / `unrecognised` / `not_present`) / `reread_time_limit_text` (report `rip.*`, schema v41) | *none* | round 36 lap 10 S11 |
| `Done; (time limit of 600 s reached after 4 reads; at most 2 reads agreed)`, which can carry the repeat limit's two clauses as they are (`; last read %08X, not kept` and `; kept %08X, read %i time%s, which AccurateRip matches at confidence %i`), and the track block's `  Secure re-read:  did NOT converge after 4 reads (time limit of 600 s reached)` beside `(repeat limit hit)`; the track then prints `Track N read with errors.` (same S11, same build). The `Done;` line is a third arm of `_SECURE_DONE_FAIL`, matched on the prefix `time limit` so it can never fall through as unrecognised: an unread limit line leaves the track with no verdict, and the EAC-layout log infers convergence for an unmeasured track | `secure_rerip_converged = False` (never convergence); the count and the kept read through the existing `secure_rerip_agreement` / `secure_rerip_kept_read`; and **which limit** stopped it, `TrackResult.secure_rerip_limit_stop` (`repeat_limit` or `time_limit`, with the seconds, the `-r` count where named, and the reads made; `reread_limit.py`; report `tracks[].secure_rerip_limit_stop`, schema v41). The row wins over the buffered line, and fills in a count it leaves unstated | the `Copy CRC` caveat and the verdict line say `re-reads stopped at our time limit … before they converged`, and a `Read stability` line of its own says it is *a limit we set, not a finding about the disc*; never `did NOT agree` | round 36 lap 10 S11 |
| *(not a log line: the `--diagnostics` record, `cyanrip-diagnostics/11`, each `rip.track_state[]` row)* `"isrc_disc_read": "disc image"`, the fork's PROPOSED fourth word beside `read sub-channel`, `q frames` and `read sub-channel, again` (their round 36 lap 10 S12, `cyanrip@52501ed:docs/handshake/round-36-lap-10.md`; not built): on a disc image libcdio answers from the image's own file (a cue sheet, a cdrdao `.toc` or an NRG) and sends no command. Read as a known word before any build writes it; any other word stays `unrecognised`, kept screened and bounded, with no meaning | `record_track_v11.TrackRecordV11.isrc_disc_read` (`read`); report `disc.isrc_provenance.tracks[].disc_read` with `disc_read_meaning`, the word's meaning from `record_track_v11.ISRC_DISC_READ_MEANINGS` (schema v41; null unless `read`) | *none* | round 36 lap 10 S12 |
| `Secure re-reads: every track converged` / `Secure re-reads: N track(s) did not converge (track(s) T)` (column 0, directly above `Ripping errors:`, under `-Z` only; the fork's PROPOSED `.29` line, their round 38 lap 1 S5, `cyanrip@f1bcb683:docs/handshake/round-38-lap-01.md`). `track`, `tracks` and the literal `track(s)` are read; `T` as numbers joined by commas, spaces or `and`, optionally ending `, list truncated`; a count the list contradicts, or any other wording, is `unrecognised`, kept | `RipLog.secure_rereads` (`secure_rereads_footer.SecureRereads`; report schema v43 `rip.secure_rereads`, with `agrees_with_track_blocks` and the `secure_rereads_footer_disagrees` info issue). **Never a read error**: the speed ladder keys on `Ripping errors:`, whose count does not change | *none* | round 38 lap 1 S5 |
| `Ripping errors: 57 (28 frame reads failed, 28 paranoia skips, 1 track not finished)` (column 0; the fork's PROPOSED wording for a build after `.33`, their round 41 lap 1 S16, `cyanrip@c9154758:docs/handshake/round-41-lap-01.md`, answering our round 38 lap 4 S12): the leading count unchanged, then each part that is not zero, in the order `frame reads failed`, `sectors failing EDC`, `paranoia skips`, `tracks not finished`, `disc lookups failed`, and from `.42` last of all `final tag writes failed`, replacing `.20`'s `(including N paranoia skips)`, which the fork stops printing only after a release of ours reads both. Both wordings are read; each label singular or plural whatever its number (the lap spells only `1 track not finished`); a part out of the promised order is read by its label; a part printed twice, or one we do not know, is kept verbatim (screened, bounded, at most 8, the rest counted) and logged as a warning, never dropped, and while one is on the line every known part not printed is not determined rather than 0 | `RipLog.ripping_error_parts` (`ripping_error_parts.RippingErrorParts`, each part tri-state), and `RipLog.ripping_errors_paranoia_skips` fed from either wording, so the speed ladder's `drive_read_errors` (N less the skips less failed encodes) is unchanged | *none* (`Ripping errors:` itself is quoted as its count) | round 41 lap 1 S16 |
| `Disc MCN:       none (libcdio returned none)` / `unknown (the driver does not report reading MCN)` / `unknown (capabilities query failed)` (column 0, between `CDDB ID:` and `Album:` in the start report a rip and `-I` both print; the fork's PROPOSAL to print the row always, their round 38 lap 3 S17, accepted in our round 38 lap 4 S11 and printed from the first build after a release of ours that reads it, their round 41 lap 1 S18). Today every build prints `Disc MCN:       %s` only when the value is set (`CLOG`, `cyanrip@13bec0a:src/cyanrip_log.c:1367`), the fork only for a drive declaring it reads MCN and a code not all zeroes (`cyanrip@13bec0a:src/cyanrip_main.c:819-838`), upstream also for `0000000000000`. A code is 13 ASCII digits; any other shape, and any reason the lap does not list, is kept (bounded, screened) and logged, never dropped; a second copy is an echoed value, so the row is not determined (the ONCE echo guard) | `RipLog.disc_mcn` and `DiscInfo.disc_mcn` (`disc_mcn.DiscMcn`: `read`, `all_zero`, `none`, `unknown`, `unrecognised`, `not_present`; report v47 `rip.disc_mcn`). No screen shows it yet (TASKS R176) | *none* | round 38 lap 3 S17 |
| `Filtered:      hdcd; the checksums and AccurateRip verdicts above are of the read, before the filter` (indented, after the track's `Accurip` rows and before `Metadata:`, only when a filter ran; `hdcd`, `de-emphasis` or both; the fork's PROPOSED `.29` line, their S7, `cyanrip@f1bcb683:docs/handshake/round-38-lap-01.md`). Joins `, `, ` and ` and `+` are read; any other name or a missing tail is `unrecognised`, kept. Refused after the echo header, like the verdict rows | `TrackResult.filtered` (`ripper_track_notes.TrackFilter`; report v43 per track `filtered`, the `track_audio_filtered` warning, and a `Filtered:` row in the EAC-layout log). Never printed for our rips: we send no `-H` and always `-W` | *none* | round 38 lap 1 S7 |
| `    Pregap sample peak: 12.3% (-18.2 dBFS), not ripped` / `unknown (<reason>)` (indented, in track 1's block; the fork's PROPOSAL, their round 36 lap 1 S17, `docs/handshake/inbound/round-36-lap-01.md:120`, offered for our accept in their round 43 lap 1 S43; printed only after a release of ours that reads it). Read before any build prints it: the percent as ASCII digits, 0 to 100, the dBFS beside it where it is a number (`-inf` kept as text), the clause after the comma kept; any other shape kept, bounded and screened, as `unrecognised` | `TrackResult.pregap_peak` (`parsers/pregap_peak.py`), the report's `tracks[].pregap_peak` (schema 48) |
| `Pregap length: A or B frames (undecided)` (indented, A the shorter, B the longer; the fork's PROPOSED `.29` value where the track read `unknown (sub-channel search bounds did not meet)`, their S8, `cyanrip@f1bcb683:docs/handshake/round-38-lap-01.md`). A range, never A: `_PREGAP_LENGTH` cannot match it, and `_PREGAP_LSN` refuses an `A or B` value too | `TrackResult.pregap_undecided_frames` = `(A, B)`, `pregap_state` `unknown`, no length derived (report v43 per track `pregap_undecided_frames`; the EAC-layout log's not-determined row names the range; `expect-pregaps-agree` notes it and compares no number; the cue audit judges no `INDEX 00` against it) | *none* | round 38 lap 1 S8 |
| `Embedded cover art: none (the output cannot hold a <codec> picture; saved as <file>)` (indented, near the track block's end; the fork's PROPOSED `.29` line, their S9, `cyanrip@f1bcb683:docs/handshake/round-38-lap-01.md`); also the existing two-line form's header `Embedded cover art:` (`cyanrip@3f288fb:src/cyanrip_log.c:932-936`). Neither reaches our logs: we always send `-G` | `TrackResult.ripper_cover_art` (`ripper_track_notes.RipperCoverArt`: `none` with `codec` and `saved_as`, `stated_embedded`, or `unrecognised`; report v43 per track `ripper_cover_art`). Never our own embedding, which is the report's `cover_art`, graded on the files | *none* | round 38 lap 1 S9 |
| *(not a log line: the `--diagnostics` record, PROPOSED `cyanrip-diagnostics/12`, each `rip.track_state[]` row)* `"block_crcs": [...]`, a CRC32 per 75 frames of the kept read (their S10, `cyanrip@f1bcb683:docs/handshake/round-38-lap-01.md`). Each entry read as eight hex digits or a number 0 to 2^32-1; an unreadable one stays in place as null and is counted; past 6,000 the list is cut at the end and counted. The record is recognised by its schema prefix, so `/12` is never refused and `/11` reads `not_present` | report v43 per `disc.error_positions` row `block_crcs`, `block_crcs_state`, `block_crcs_not_read`, `block_crcs_not_kept` (`record_block_crcs.py`) | *none* | round 38 lap 1 S10 |
| `  Other read:      2FFECF45, read 1 time, differs from the kept read in second 1 (00:01); saved as reads/01-2FFECF45.wav` (indented, `.30`+, one per `-Z` read not kept, in the order first read, after `Secure re-read:` and before `Accurip:`, so inside the echo boundary; `cyanrip@40dc64d7:src/cyanrip_log.c:856-896`, their P2 row `PROVIDER-CONTRACT.md:375`). The middle is one of `differs from the kept read; which seconds is not known (per-second CRCs not kept)`, `differs from the kept read in second(s) N (MM:SS)`, up to 8 named then `, and N more`, or empty; `; saved as <path>` only under `--keep-every-read`, which we do not send. Each named second must carry its own `mm:ss`, in order; `time`/`second` singular exactly when one; anything else is `unrecognised`, kept and screened. Refused after `Metadata:` | report v44 per track `other_reads` (`reads`, `not_kept`), null when no line (`other_reads.py`) | *none* | round 38 lap 8 S16 |
| *(not a log line: the `--diagnostics` record, `cyanrip-diagnostics/13`, each `rip.track_state[]` row)* `"reads": [...]`, every distinct `-Z` read in the order first read, each `eac_crc`, `count`, `last_read` (from 1), `kept`, `accurip_v1`, `accurip_v2`, `block_crcs` (null when not had) and `file` (null when not saved); null for a track read without `-Z` (`cyanrip@40dc64d7:src/diagnostics.c:553-590`). Bounded at the first and last 32 entries, the middle counted; a mistyped field is null and the entry not `complete` | report v44 per `disc.error_positions` row `distinct_reads` (with `differs_from_kept_in_seconds` derived from the CRCs), `distinct_reads_state`, `_not_kept`, `_not_read` (`record_reads.py`) | *none* | round 38 lap 8 S16 |
| *(not a log line: the `--diagnostics` record, `cyanrip-diagnostics/13`, top level)* `"drive_declared"`: INQUIRY, GET CONFIGURATION, the CD Read feature's `current`/`dap`/`c2_flags`/`cd_text` (null whenever its bytes are), and MODE SENSE (10) under `current`/`changeable`/`default`/`saved`, each reply `answered`, `length`, `truncated`, `bytes` in hex; null on a disc image (`cyanrip@40dc64d7:src/diagnostics.c:345-410`, `:1010-1014`). `truncated` and the four bits are checked against the bytes in the same record | report v44 `disc.drive_declared` (`record_drive_declared.py`) | *none* | round 38 lap 8 S17 |
| `Lock at exit:   held (…)`, `NOT held (…)` or `not read (<reason>)` (column 0, `.40`, in the closing block after `Read stalls:` and `Disc stop:`, last under `-I`, and in a refusal's log that has no `Tray lock:`; `cyanrip@9559c6fd:src/cyanrip_log.c:1949`, `src/drive_caps.c:84-101`; the fork's round 47 lap 1 S5). The drive's lock state before cyanrip released its own, not whose lock it is | `RipLog.lock_at_exit` = `LockAtExit(state, reason)` (`parsers/cyanrip_run_notes.py`), another wording kept as `unrecognised`; the report's `rip.lock_at_exit` (schema v58) and the info issue `lock_not_held_at_exit`; the X7 step's words, which say the lock was let go and never that the tray moved |
| `Speed at exit:  best speed asked of the drive again, which reported no error` or `asking the drive for its best speed again failed` (column 0, `.42`, in the closing block, only where the rip sent `-S` and the drive took it; `cyanrip@132256ae:src/cyanrip_log.c:2028`, `src/drive_caps.c:182-186`; the fork's US-91). What was asked, not what the drive did | `RipLog.speed_at_exit`, the words as printed (`parsers/cyanrip_run_notes.py`), "" where there is no row; the report's `rip.speed_at_exit` (schema v61) and, for a failure alone, the info issue `drive_speed_not_put_back` |
| `Final tags:     given to 14 of 14 files` (column 0, `.42`, in the closing block below `Encoder errors:`; followed by ` (2 more cannot hold them)` where files of a format with no such tag were written too; none where no file can hold them, none under `-K`, and none in the log of a rip that was killed), a file it left as it was because the file had been moved or changed meanwhile, `Not written again with its final tags: F (no longer there)` or `(changed since it was written)`, which is no error, and, where the last step fails, `Unable to write F again with its final tags: E; it is whole without them` or `; it may not be whole` (`cyanrip@132256ae:src/cyanrip_log.c:567-593`, `src/cyanrip_encode.c:1816-1836`; the fork's round 48 lap 9 S7, and its `STATUS.md` of 2026-12-29; TASKS R515, R525). From `.42` each file is written when its track is done, and again at the end with the album's ReplayGain | `RipLog.final_tags` = `FinalTags(given, files, text, failures, cannot_hold, left)` (`parsers/cyanrip_final_tags.py`), None where the log states neither; the report's `rip.final_tags` (schema v61) and the issue `album_replaygain_missing`, info, or a warning where a file may not be whole; also read from a log with finished tracks and no closing block, from such a build |
| `Drive media changed, stopping!`; `Drive media change query failed (libcdio error N): the drive stopped answering, so nothing more is read; stopping!` (the fork's); `Error ripping: <reason>`; and libcdio-paranoia's `007: Unknown, unrecoverable error reading data` and `010: Unable to access sector N: skipping...`, the first of a run after `cdio error: ` (column 0; `cyanrip@9559c6fd:src/cyanrip_main.c:3168`, `:3173`, `:6205`, `:1830`; TASKS R439). What a rip prints when the disc leaves under it; the library's two also come from a damaged disc, and are counted as messages, never as reads and never as a disc that left. From `.41` a track's read the drive answers with no disc present stops the rip there, `Drive answered a read with no disc present (sense key 2h, ASC 3Ah, ASCQ XXh, tray open), stopping!` (`tray closed` for 01h, nothing after any other ASCQ; `cyanrip@178ed480:src/cyanrip_main.c:3214`, round 48 lap 1 S6, TASKS R452) | `RipLog.media_change` = `MediaChange` (`media_change.py`): `changed`, `query_failed`, `no_disc` or `not_printed`, which is never *the disc stayed*, and from `.41`'s line `tray` (`open`, `closed` or null); the report's `rip.media_change` (schema v60) and the warning `disc_changed_during_rip` |
| `Pregap re-read: raw P-W of LSN A: …` (indented, `.38`+), and from `.40` a decision from reads one bit short of the CRC, with its own count, and the `Pregap source:` clause that goes with it in one-search and two-search forms (the fork's round 47 lap 1 S6). From `.40` the search's own `; LSN A to B undecided` stays where the re-read then decided it (S7). From `.41` the line re-reads a stretch, `raw P-W of LSN A to B: …`, one frame reads as `.40`'s, and a fifth ending says what is left, `left LSN C to D undecided` (`cyanrip@178ed480:src/pregap.c`, round 48 lap 1 S5) | `TrackResult.pregap_reread`, read by `pregap_reread.py`: outcome `decided_one_bit` with `one_bit_reads`, never folded into a read that passed; `lsn_to` for a stretch, `undecided_from` and `undecided_to` for what is left. The pre-gap's verdict is `pregap_state`; the search's clause is the search's record alone |
| `Pregap re-reads:` (column 0, `.40`), then `    track N: raw P-W of LSN A: …` for each track not ripped (`cyanrip@9559c6fd:src/cyanrip_log.c:984`, S7) | `RippingInfo.pregap_rereads`, a row whose words are not known kept as unrecognised; the report's `rip.pregap_rereads` (schema v58) |
| *(not a log line: the `--diagnostics` record, `cyanrip-diagnostics/18`, top level)* `"system"`: `os`, `release`, `machine`, `libcdio`, `libcdio_paranoia`, each a string or null; and `drive_declared` where the run failed before the disc was set up (`cyanrip@9559c6fd:src/diagnostics.c:1466-1492`, S8) | `record_system.py`, tri-state: an older record is `not_present`; the report's `disc.ripper_system` (schema v58). `drive_declarations_probe.py` keeps such a record but never saves a failed start as a reading of the drive |

The examples above are the shapes we proposed. The fork pinned when this was
written (`.23`, October 2026) printed all four, in these words: `    Sample peak level: %.1f%% (%.1f dBFS)`, which the
first row's pattern reads (`cyanrip@891c79e:src/cyanrip_log.c:574`);
`    Extraction speed:  %.*fx` (`:610`); `  Secure re-read:  converged after %i
reads`, `did NOT converge after %i reads (repeat limit hit)` or `not attempted`
(`:629-637`); and `C2 errors:      supported by drive, not used` or `unsupported
by drive` (`:927-928`). *2026-12-21:* the first three read the same in `.39`'s
provider contract (`round-46-lap-03-provider-contract-g8e710b4.md`, its P2), which
adds `Secure re-read:` forms for a time limit, a stop on request and an AccurateRip
match; the `C2 errors:` row reads as the table's `.32` row above says. The patterns in force are the generated
[`cyanrip-consumer-contract.md`](cyanrip-consumer-contract.md) §1.

*2026-12-21: what became of the rows marked PROPOSED.* Each was read before any
build printed it, and keeps the words of the lap that proposed it. `.39`'s provider
contract (`docs/handshake/inbound/artifacts/round-46-lap-03-provider-contract-g8e710b4.md`,
P2) prints `Track N read with no error reported.`, the `Secure re-reads:` footer,
`Filtered:`, `Pregap length: A or B frames (undecided)`, `Embedded cover art: none
(…)`, `Pregap sample peak:` and `Disc MCN:` with a reason in brackets, and its record
carries `block_crcs` per track. Two did not land as the rows say: `Ripping errors:`
names its parts from `.36` as `frame reads with errors` where the row says `frame
reads failed`, with eight more parts beside the row's five, every one read by
`ripping_error_parts._LABELS`; and no record that contract describes carries
`isrc_disc_read: "disc image"`.

Three properties of that table are load-bearing, not incidental:

- **cyanrip's `True peak:` must never fill `peak_level`.** EAC's `Peak level` is
  the **sample** peak as a percentage of full scale and cannot exceed 100 %; the
  true (4x-oversampled) peak is a different quantity that legitimately does — all
  fourteen reference tracks are 100.8 %–109.7 %. Only a line that says *sample*
  peak is accepted, and any value over full scale is refused.
- **Indentation disambiguates the `-Z` verdict.** A column-0 `Done; (…)` is the
  stdout form and belongs to the **next** track (0.9.3 prints it before the
  `Track N ripped…` opener); an indented one was written by
  `cyanrip_log_track_end()` and belongs to the track already open.
- **A bare `supported by drive` still means unknown.** It states a drive
  *capability*; EAC's row asks what the rip *did*. Only the wording that states
  usage may answer it.

**Album loudness and peaks: two sources for the same four facts, and only one of
them is cyanrip's.** Fixed 2026-08-21; the previous version of this doc said only
"album loudness" and named no line, which is how the wrong source went unnoticed.
cyanrip prints the whole-disc figures **twice**:

| Source | Shape | Owned by | Status |
|---|---|---|---|
| FFmpeg's `ebur128` summary | `Album Loudness Summary:` then indented `Integrated loudness:` / `Loudness range:` / `Sample peak:` / `True peak:` sub-headers, each with an `I:` / `LRA:` / `Peak:` value line | **libavfilter** | Fork's **P3 — unstable wording**: "moves when FFmpeg does. Prefer the … lines in P2, which are ours" |
| cyanrip's own rows, at **column 0** | `Album integrated loudness (R128): %.1f LUFS`, `Album loudness range (R128): %.1f LU (%.1f to %.1f LUFS)`, `Album sample peak level: %.1f dBFS`, `Album true peak level: %.1f dBFS` (`cyanrip_encode.c:847-853`) | **cyanrip (fork, round 8+)** | Fork's **P2 — stable log lines (the API)** |

Both fill the same four `album_loudness` keys — `integrated_lufs`, `lra_lu`,
`sample_peak_dbfs`, `true_peak_dbfs`, all `str`, dBFS for both peaks. Three
properties of how they are read:

- **The P2 rows win, and the precedence is recorded per key rather than
  positional.** Every artifact prints the `ebur128` block first, so an overwrite
  would happen to be right; `_Disc.record_album_loudness(..., stable=)` makes it
  right on purpose, so a build that reordered the two blocks could not invert it.
- **The `ebur128` scrape stays as a fallback and is still load-bearing.** Stock
  `cyanrip 0.9.3` — what a user is left on when the wizard's fork build fails,
  reported as "you are on stock cyanrip"; the successful path builds the fork at
  `FORK_PIN` (`deps/fork_source.py`) — and every
  fork build before round 8 print it and none of the four rows. Both cases are
  committed logs (`output_reference/cyanrip_flac/…` and
  `output_reference/cyanrip_fork_flac/…`), so this is measured, not assumed.
- **The `(R128)` qualifier is not decoration.** An unqualified
  `Album integrated loudness:` would collide with libavfilter's own unqualified
  heading in the same log; the fork added the qualifier for exactly that reason.
- **Range, not snapshot:** the rows exist from the fork's round-8 builds onward.
  `output_reference/cyanrip_fork_flac/cyanrip_fork_police_classics.log` is a fork
  log *without* them, which is why the fallback cannot be deleted.

**Lines cyanrip prints that we knowingly do NOT parse.** Recorded because the
alternative is what actually kept happening: a row went unparsed by accident and
nobody could tell the difference (the overread mode twice, the `Gaps:` block, the
`Accurip 450` variant). The disc-level rows the parser recognises are now an
enumerable table in `parsers/cyanrip_log.py`, and everything at column 0 that the
table does not claim must appear in that module's `_IGNORED_DISC_LINES`
allow-list **with a reason** — `tests/test_parsers_cyanrip_log.py` walks the
committed real logs and fails otherwise, so a row a future cyanrip adds shows up
as a red test rather than a silent omission. Deliberately skipped today:
`System device:` (the device node — the GUI already knows it), `Overread:` /
`Underread:` (the *frame count*, which is derived from the read offset and is
printed identically whether or not the drive read the lead-in/lead-out — only
`Overread mode:` answers EAC's question), `AccurateRip:` (whether the *disc* was
in the database; the per-track lines and the finish summary carry the verdict),
the `Tracks:` / `Summary:` section markers, and — added 2026-08-21 in the same
pass as the album loudness rows above — the two pre-log replay delimiters
(`--- output before this log was opened ---` / `--- end of pre-log output ---`),
`Opening drive...`, libcdio's `Checking <path> for cdrom...` and
`Stopping, ripping incomplete!` (the `Rip completed:` row carries that verdict,
and `ripper_messages` is what surfaces the sentence). Those five were being
dropped **with no allow-list entry** in 16 committed logs, invisible to the sweep
because its corpus was only `output_reference/cyanrip_*/*.log`; the round-12
artifacts under `docs/handshake/inbound/artifacts/` are now swept too.
**Candidates that arguably should
become `RippingInfo` / `TrackResult` fields** (each needs a new field, so it is a
deliberate change, not a silent one): `HDCD decoding:` — an enabled HDCD decode
*alters samples*, so it bears directly on "is this a bit-perfect copy";
`Tracks to rip:` — anything but `all` means the album on disk is incomplete
(graduated 2026-09-28, below);
`Frame retries:` — the rip-effort setting EAC reports as part of its read mode;
`Album Art:`; and `Disc tracks:` (the disc's track total, so "did we get them
all?" is answerable from the log alone).

**GRADUATED 2026-07-31 — `Appended:    N frames of silence`.** It was listed above
as the strongest of those candidates and is now parsed into
`TrackResult.appended_silence_frames`: printed on the last track of both committed
reference rips, it names the track whose final frames are **fabricated silence
rather than disc audio** — the per-track consequence of overread being off, and an
archival-fidelity statement rather than a rip *setting*. It is surfaced as an
`Appended silence    :` line in the EAC-layout log's **status report**, beside the
read-stability caveat: EAC has no such row, and the per-track blocks are the
section that gets diffed line-by-line against a real EAC log. Note it never
appeared in `_IGNORED_DISC_LINES` — that allow-list is for **column-0** rows, and
this one is indented; graduating an indented row means adding it to
`_INDENTED_LINE_PATTERNS` and to the `must_read` set in
`tests/test_parsers_cyanrip_log.py`. Two enumerations, one habit: write the
decision down.

**GRADUATED 2026-09-28 — `Tracks to rip:`, and the two `Interrupted at:` shapes.**
The cancelled rip of the round 28 Full acceptance run asked for tracks 1-3 of 14 and was
stopped mid-read in track 1; its EAC-compatible log said *"The remaining 14 track(s)
were never extracted"*. `Tracks to rip:` is now parsed into
`RipLog.tracks_to_rip` (verbatim) and `RipLog.tracks_to_rip_numbers` (a plain list
of track numbers 1..99, else `None`, so `all`, an absent line and an unrecognised
value never read as an empty selection). `parsers/cyanrip_log.interruption_point`
classifies the verbatim `Interrupted at:` value against the fork's two published P2
shapes, `track %i, mid-read` and `between tracks, no read in progress`; a third
shape reads as *not determined*. The EAC-compatible log's incomplete-rip banner
and the rip audit's audio-file check both read that one classifier.

**A line nothing reads is counted, kept and said** (TASKS R405, PLANNING KDD-53,
2026-12-21). A column-0 line that no line rule, section header or
`_IGNORED_DISC_LINES` entry claims goes to `RipLog.unrecognised_lines_total`, with
its first and last ten lines kept, bounded and screened, in
`RipLog.unrecognised_lines` (`parsers/cyanrip_unclaimed.py`); the report carries
them as `log_parse.unrecognised_lines` and `unrecognised_sample` (schema v57), and
the finish handler records one info diagnostic, `ripper.parse_degraded`, per rip
(`unrecognised_output.py`). It is a measurement, not a failure: a drive we never
tested can make cyanrip print a row we do not read, and this is how we learn of
it. Platterpus's own auto-fix addendum, appended when a log is read back, is not
counted. Indented lines are not counted either: the tag echo's keys are whatever
tags were supplied, so no list of them can be complete.

**Cache handling — attempted by cyanrip, measured by `cd-paranoia -A` (KDD-29).**
cyanrip has no cache-defeat flag and emits no cache-defeat verdict in its log.
Its engine, **libcdio-paranoia**, *attempts* cache defeat on every rip (readahead
cache-exhaustion reads, plus FUA where the drive advertises support) — best-effort
and drive-dependent, with no runtime signal in cyanrip's output. So cyanrip's log
alone yields `(unknown)`. We now obtain a *measured* verdict separately with the
standalone **`cd-paranoia -A`** self-test (see the cd-paranoia contract below) and
fold it into `RippingInfo.defeat_audio_cache`. The honesty rule is unchanged
(PLANNING.md KDD-25): `eac_log_export.py`'s `Defeat audio cache` line renders the
measured `Yes`/`No` when we have one, and `(unknown)` otherwise — **never a
fabricated `Yes`**. The independent correctness guarantee (AccurateRip/CTDB
consensus + `-Z N` secure re-reads) still stands on its own.

### ⚠️ Argument RANGE constraints cyanrip enforces — violating one kills the rip

Not every contract is about syntax. cyanrip **validates some argument values
against the disc** and exits rather than degrading, so an out-of-range value is
not a cosmetic problem — it is a total rip failure before any audio is read.

| Flag | Constraint | What cyanrip does when violated |
|---|---|---|
| `-t N=…` | `1 <= N <= disc tracks` | `Invalid track number N, list has M tracks!` → **exit 1, nothing ripped** |
| `-l N,…` | `1 <= N <= disc tracks` | `Invalid rip index N, list has M tracks!` → exit 1 |
| `-P N` | `0 <= N <= max` | `Invalid paranoia level …` → exit 1 |
| `-m N` | one of `250, 500, 1200, -1` | `Invalid max coverart size …` → exit 1 |
| `-c N/M` | positive ints | `Invalid discnumber` / `Invalid totaldiscs` → exit 1 |
| `-p N=…` | valid track idx + known action | `Invalid track idx for pregap` / `Invalid pregap action` → exit 1 |
| `-J` | never together with `-I` | exit 1 |

**Measured, not read from docs:** the `-t` row cost a real rip on the rig
(2026-08-02). Disc 1 of a 4-disc set has 16 tracks; the MusicBrainz medium we
used listed 18; we passed `-t 17=` and `-t 18=`; cyanrip refused the whole rip
in two seconds. Guarded now in `_metadata_args` and pinned by
`tests/test_dependency_arg_contract.py`.

**The `-l` row sat in this table with no guard behind it until 2026-09-25**,
the same shape one flag over: the track numbers come from the track table,
whose rows come from the MusicBrainz release. `_tracks_on_disc` now drops a
number the disc does not have and refuses the rip if none is left (dropping
`-l` itself would mean "rip everything"). So that a table row cannot outrun its
guard again, `tests/test_cyanrip_backend.py::test_every_NUMERIC_flag_the_builder_sends_has_a_range_check`
drives the builder with every option on and fails on any numeric flag that is
not range-checked at the chokepoint or in the builder.

**The rule this implies for any new flag:** if a value is derived from
*anything other than the disc we are about to rip* — a metadata service, a
config file, a previous disc — it needs a range check against the disc before
it becomes argv. Being right *usually* is what makes this class of bug rare
enough to ship.

### When a run that reads the disc is stopped (TASKS R532)

A disc scan, the declarations and the offset search are not stopped at one length: a
person's healthy but slow USB drive (issue #738) needed longer than the 300 s a scan had,
and was cut off at track 10 to 14 of 19 every time. `still_moving.py` reads the run's own
lines and stops it for one of five reasons, which the error names. Its clock starts with
the ripper, not with the wait for the container before it:

| Limit | Seconds | Why that long |
|---|---|---|
| nothing printed at all | 300 | a cold container; 120 was too short (2026-11-06) |
| one request to the drive unanswered | 300 | the fork says so every 10 s: `Still waiting: <what> has not returned after <N>s` and `Still reading track <n> - the read for LSN <l> has not returned after <N>s` (`cyanrip@178ed48:src/stall_watchdog.c`). A build that prints neither is held by the others |
| one search unfinished | 900 | the ripper names a whole search in those same words (`the pregap search for track 3`, `cyanrip@178ed48:src/cyanrip_main.c:1308`), and it is hundreds of requests, each answered: a scratch or a slow drive, not a stuck one |
| nothing more printed | 2100 | before its header cyanrip searches for each track's pregap, up to twice a track, and prints nothing while each search takes under 10 s: 1,980 s for a disc of 99 tracks |
| the whole run | 3600 | a last bound |

The last three are not tried again by themselves (`disc_probe_retry.py`). What a stopped
run had printed is kept, also when something it started holds its output open.

**When the scan left the disc's own titles unread** (the header counts more tracks with
text than were printed) and MusicBrainz has no release, the disc is read once more with no
`-l` (`ui/main_window_disc_text.py`), under the same limits. That read is a help and never
a condition: stopped or failed, the no-match offer is made with what the header gave.
After one that failed, the disc is read once more the short way (`-l 1`), because the tray
is not watched while the drive is read: another disc is scanned from the start, and a disc
that cannot be read any more is an ordinary failed scan. An exit 64 for a disc with no
track 1 is an answer Platterpus expects, so the session's problem list has it as
information.

### Set up drive's probes: the declarations, the offset search and the speed check

All three run on the setup worker's thread (`workers/drive_setup_worker.py`), each in
its own killable slot that Set up drive's cancel stops (`CyanripImpl.cancel_setup`).

- **The drive's declarations** (TASKS R152, `adapters/drive_declarations_probe.py`):
  **`cyanrip -I -N -l 1 -d <dev> --read-vendor-settings --consumer <tag> --diagnostics
  <record>`** on a fork build (gated by `diagnostics_args_for_build`, as a rip is);
  **`cyanrip -I -N -l 1 -d <dev>`** alone on a stock build. `-N` is checked by
  `assert_metadata_lookup_disabled`. The child runs in a fresh temporary folder,
  where `--diagnostics` writes its record; the folder is removed after the read.
  Read from the output: `Accurate stream:` and `C2 errors:` (the rip log's own
  parsers) and `AccurateRip ID:` (the disc's, for the offset record, R250); from
  the record: page 2Ah's read speeds (`drive_speed_state.cap_from_record`) and
  byte 6 bits 0 and 1, *Lock* and *Lock State* (`drive_declarations.lock_bits`).
  A run that declares nothing is reported with cyanrip's own sentence. Stopped as a disc
  scan is, below, and after 900 s at the most. These flags are in the generated consumer contract §3.
- **The offset search** (TASKS R150, `CyanripImpl.find_offset`): **`cyanrip -N
  -d <dev> -f`**, read by `parsers/cyanrip_offset_search.py` (KDD-50, 2026-11-25).
  From `.42` it ends with exit 74 on the three lines a rip stops on when its disc is
  gone (the fork's US-95, `cyanrip@132256ae:src/cyanrip_main.c:2130`; TASKS R475); a
  build before it reads an empty drive until it is stopped or its time runs out. The
  window then says that the disc left, and nothing is saved. Stopped as a disc scan is,
  below, and after 1200 s at the most.
- **The speed check** (TASKS R457, `adapters/speed_check_probe.py`; one read's argv is
  `speed_check_read.read_args`): does this drive
  read slower when it is asked to? First **`cyanrip -I -N -l 1 -d <dev>`**, for the disc's
  track list (from its `MusicBrainz URL:`). Then the same tracks near the disc's end,
  read for 20 s each time: **`cyanrip -N -A -U -G -W -K -P 0 -d <dev> -s 0 -o flac -l
  <tracks> [-S 4] --consumer <tag> --stop-track-file <file>`**, at the drive's own speed
  (no `-S`), with `-S 4`, once more with `-S 4` when that was no slower, and with
  `-S 72` when it was. A drive whose track list alone takes over 90 s is not read: each
  read begins with the same look, and would be stopped before it had begun. `-S 72` asks for the drive's best, and is how the speed is put
  back: before `.42` a drive keeps the last speed it was given until its disc is
  changed. When a check ends with the drive told 4x and no such read, **`cyanrip -I -N
  -l 1 -d <dev> -S 72`** asks for it.
  What is read: when each `Ripping and encoding track N, progress - P%` line came
  (their 250 ms redraw), its `errors - n`, the header's `Speed:` line (`4x`: asked for;
  `… failed)`: refused; anything else: not known to have been asked) and `Ripping
  errors:`. The progress says how much audio was read, so the speed is worked out from
  it and never taken from `Speed:`, which is what was asked. The rule and its margins
  are `speed_check_rule.py`.
  **Ended by the stop file, not a kill**, so cyanrip closes its files and exits 0; a
  build that does not list `--stop-track-file` is not asked at all. Each read has a
  temporary folder of its own, removed with the audio in it. Time limits: 180 s a read,
  600 s in all.

### `cd-paranoia` — drive cache-defeat probe (optional; KDD-29)

Adapter: `adapters/cache_probe.py`. Routed like cyanrip — the host-exported
`~/.local/bin/cd-paranoia` (libcdio's build, the same read engine cyanrip links),
run inside the `ripping` container against the mapped device (Critical Rule #3).

| Invocation | Meaning |
|---|---|
| `cd-paranoia -A -d <device>` | **Analyze-drive**: run the drive's cache/timing self-test and print a report; extract no audio. `-d` targets the specific drive (never the wrong one on a multi-drive rig). A blank device omits `-d`. Needs an audio disc in the drive. |
| `cd-paranoia --version` | Presence/version probe (`check_cdparanoia`). |

Output parsing (`parse_cache_analysis`) is **best-effort and never raises**
(parser-grade): it returns `defeat=True` only on a clear "cache managed / no
cache / drive tests OK" signal, `defeat=False` only on an explicit "cannot defeat
cache", and **`None` (unknown) otherwise** — the honesty gate, never a guessed
`Yes`. A reported cache size (sectors) is recorded as evidence. The exact signal
phrases are centralized constants, **hardware-tuned** against the first real `-A`
capture on the BDR-209D (until confirmed, the parser stays conservative). The
probe is timeout-bounded (a wedged drive can't hang the worker) and `cd-paranoia`
is already in the force-stop reader-name list (`drive_control.py`), so a hung
probe is killable via Cancel.

**De-emphasis: `-W` is passed on every rip from 0.7.102; `-E` never is.**
cyanrip's own default is to de-emphasise a disc whose TOC flags pre-emphasis
(`settings.deemphasis = 1`, cyanrip@ca3f3ea:src/cyanrip_main.c:1816;
`crip_deemphasis_active`, src/cyanrip_main.h:502-507), and only `-W` turns that
off. Up to 0.7.101 we did not pass it, so such a disc's FLAC held de-emphasised
samples, which AccurateRip cannot verify, though this paragraph said we preserved
them (corrected 2026-10-07). With `-W` the FLAC holds the disc's samples and the
cue says `FLAGS PRE` (src/cue_writer.c:187-188). Stock 0.9.3 accepts `-W` too (its
getopt string includes `W`), so no build we run refuses it. `-E` forces
de-emphasis and contradicts `-W`; it is used only by the acceptance script's own
probe. Untested on hardware: no pre-emphasised disc has been ripped. *(Overread moved out of this
list 2026-07-21: it's now the opt-in Settings "Overread" toggle → `-O` in the
table above. Note the flag-letter correction made the same day: earlier
versions of this doc called overread `-x` rather than `-O`, but `-x` did not exist in
cyanrip's getopt at all — verified against the deployed 0.9.3.1 and
upstream master **as of 2026-07-21**; the flag in the ripper Platterpus used
before cyanrip really was `-x/--force-overread`, which is likely where the
mix-up came from.)*

> **⚠ `-x` EXISTS AGAIN, AND IT IS A DIFFERENT FLAG. Do not read the paragraph
> above as current** (corrected 2026-08-07). The claim *"`-x` does not exist"* was
> true when measured and went stale two weeks later: the **fork** added
> `-x` / `--cache-probe` in round 7 lap 1, at our own round-5 request, and it is
> the **drive cache probe** — it measures readback cache. It is
> **not** overread. Overread is `-O`, and `-O` is the flag **confirmed to hang the
> Pioneer BDR-209D for ~23 minutes** (2026-07-22).
>
> **⚠ And this correction needed a correction of its own (2026-08-19).** Its first
> version said the probe "costs seconds". **Measured false**, on the BDR-209D with
> fork `platterpus-fork-gddf7ac3`: `cyanrip -x -N -s 0` printed
> `Cache probe: 32 sectors, 73.5 KiB, uncached read 362.6 ms` **and then went on to
> rip the entire disc** — ETA 1h 3m, killed by the script verb's ceiling at 300 s,
> and the child could not be reaped (`exit: null`), so the drive stayed held for
> everything that followed in that session. `-s 0` is required to get that far:
> without an offset cyanrip refuses to open the drive and exits 1 in two seconds
> having measured nothing.
>
> So bare `-x` is **not a cheap probe** — it is a whole-disc rip with a measurement
> printed at the front, and treating it as a quick check costs a hardware session.
> **Answered 2026-08-25, and the answer is a flag rather than a fork change:** `-x`
> is a *modifier*, and `cyanrip -N -x -I` is the probe-only invocation — it measures
> and exits without writing audio (the fork states this in round 13 lap 5 and round
> 14 lap 1 §T3; it returned in 15.9 s with the drive alive on the BDR-209D at round
> 14 lap 16). That is §P of `src/platterpus/rig_scripts/fullacceptance.txt`, placed after
> sections N and O because the fork could not promise the drive comes back.
> No script here runs bare `-x`. **From `.23` the letter is gone** (the fork retired
> its short options; their round 32 lap 5 S10), so §P has sent
> `cyanrip -N --cache-probe -I` since 2026-10-13, and a bare `-x` now exits 1 with
> `Unable to parse command line argument`.
>
> The instructive part is *how* the wrong claim got in: the 2026-08-18 correction was
> right about the flag identity (which it had measured) and guessed about the cost
> (which it had not), and both halves arrived carrying the authority of a correction.
> `CLAUDE.md`'s *did a correction get less scrutiny than a claim?*, second instance
> in two weeks — `docs/testing.md` §5.aq.
>
> Getting these two confused is a hardware hazard rather than a documentation
> nit, which is why this correction is a block quote and not an edit in place:
> anyone who reads "the previously-documented `-x`" and reaches for the overread flag `-O`
> toggle on that drive loses the session.
>
> This is `CLAUDE.md`'s *"state the range a contract claim covers, not the
> snapshot"* rule, caught in our own document rather than theirs. The original
> sentence named its evidence honestly ("verified against 0.9.3.1 and master")
> and still misled, because it was written as a fact about cyanrip rather than a
> fact about **two builds on one date** — and the binary in front of a user today
> is neither of them.
>
> | flag | what it does | who has it |
> |---|---|---|
> | `-x` / `--cache-probe` | measure the drive's readback cache (prints `Cache probe:` lines) **and then rip the whole disc** — measured 2026-08-19; needs `-s 0` or it refuses to open the drive | the **fork**, from round 7 lap 1; long-only `--cache-probe` from `.23` (`cyanrip@891c79e:src/cyanrip_main.c:2339`) |
> | `-O` | overread into lead-in/lead-out | upstream + fork; **hung the BDR-209D** on a build that did not bound it, and the fork bounds it from `.24` |
> | `-x` / `--force-overread` | overread | **the ripper used before cyanrip only** — never cyanrip |
>
> `Cache probe:` states are deliberately distinct, none of them means "the
> cache was defeated", and they are **alternatives — exactly one is emitted**
> (arms of a switch, each `snprintf` writing the whole buffer). Nine of them, from
> the fork's generated provider contract at `cache_probe.c:232`: a range
> `%i to %i sectors (…)`; a bound `at least %i sectors, upper bound unknown (…)`;
> `no readback cache measured (uncached read %.1f ms…)`, a measurement that found
> nothing; five `unknown (<reason>)` forms, a measurement that could not be taken;
> and `not run (disc image has no drive cache)`, whose *absence* is the first sign
> the probe ran on metal. The `N sectors measured (…)` wording was **removed** by
> the fork for claiming a precision the method lacks, so a script asserts the
> field name and never one value. **`-x` first executed on a real drive on
> 2026-08-19** — never having run on any drive by anyone before that — and reported
> `32 sectors measured`. That is one drive, one build, one disc: the other states
> remain unverified, and whether 32 sectors is this drive's true cache is not
> something the probe's own output can settle.

**Non-zero exit / errors:** streamed stdout+stderr is captured line-by-line
(`RipHandle.log_lines`); a start failure raises `RipError` carrying the output.

## flac — FLAC integrity verify (`adapters/flac_verify.py`)

- **`flac --test <file>`** per output FLAC — decodes and checks the
  stored MD5. Exit 0 = clean. `--silent` is deliberately not passed: it would
  suppress the message that explains a failure, which is kept per file. A
  missing `flac` binary aborts the pass with `error` set (reported, never
  raised, and never read as a corrupt file). Bounded by a timeout. A few files
  at a time (`adapters/at_once.py`), the result and the record in the files' order.

*(A `flac -8` re-compression adapter was listed here. It was removed on
2026-10-07 with the "Re-compress FLACs" setting: cyanrip already writes FLAC at
maximum compression, so we never re-encode a master after the rip.)*

## flac / metaflac — CTDB decode path (`ctdb/decode.py`)

- **`flac -d -s --force-raw-format --endian=little --sign=signed -c <file>`** —
  decode a rip's FLAC to raw little-endian signed PCM on stdout for the CTDB
  whole-disc CRC. `flac` missing/failing degrades to `DecoderUnavailable`
  (a verdict, never a raise). The next tracks are decoded while one is read, at
  most 256 MiB of audio at once (`ctdb/decode_ahead.py`).
- **`metaflac --show-total-samples <file>`** — the per-file sample-count probe
  used to build the disc TOC from files. Same best-effort degrade.

## metaflac — tag / picture editing (`adapters/metaflac.py`)

- Read tags: **`metaflac --export-tags-to=- <file>`** (stdout `KEY=value` lines;
  a value holding a line break, as `LYRICS` does, goes on over the next lines with
  no `KEY=` in front).
- Length: **`metaflac --show-sample-rate --show-total-samples <file>`** prints the
  two numbers on two lines, in that order (metaflac 1.4.3, 2026-12-16); the lyrics
  lookup asks by their quotient (`stream_seconds`, `parse_stream_seconds`).
- Write tags: **`metaflac --remove-tag=KEY --set-tag=KEY=value … <file>`**.
- Cover art: **`metaflac --remove --block-type=PICTURE <file>`** then
  **`metaflac --import-picture-from=<image> <file>`**.
- Non-zero exit → `MetaflacError` carrying the last stderr line + full output.
  Binary is `config.metaflac_path` (default bare `metaflac`, resolved on PATH).

## ffmpeg — transcode FLAC → MP3, WavPack, WAV, ALAC, AIFF, AAC, Opus, Vorbis (`adapters/transcode.py`)

Base: **`ffmpeg -nostdin -y -i <src.flac> … -f <fmt> <tmp>`** (writes to a
`.transcode.tmp`, then atomic `os.replace`). Per format:

- **MP3:** `-map_metadata 0 -id3v2_version 3 -c:v copy -c:a libmp3lame -q:a <N> -f mp3`
  (`-q:a 0` == LAME `-V0`, best VBR; `-c:v copy` carries the embedded cover → APIC).
  The encode also passes `-metadata KEY=` (empty, which deletes; key matched without
  regard to case) for each of cyanrip's nine loudness tags, and the MP3's ReplayGain is
  then measured on the MP3 (`adapters/mp3_replaygain.py`, 2026-10-21):
  - **Measure:** `ffmpeg -nostdin -hide_banner -i <mp3> -map 0:a -af
    ebur128=peak=true:framelog=quiet -f null /dev/null`; for the album, every MP3 as an
    input joined by `-filter_complex "[0:a]…[n-1:a]concat=n=<n>:v=0:a=1,ebur128=…"`.
    Read: the last `Summary:` block's `I: <x> LUFS`, `LRA: <x> LU`, `Peak: <x|-inf>
    dBFS`, printed to 0.1 (ffmpeg 6.1, Lavf60.16.100). `framelog=quiet` matters: without
    it the filter prints a line per 100 ms (about 44,000 for a disc).
  - **Retag:** `ffmpeg -nostdin -y -i <mp3> -map 0 -c copy -map_metadata 0
    -id3v2_version 3 -metadata REPLAYGAIN_…=<v> … -f mp3 <tmp>`, then `os.replace`. A
    stream copy: measured to decode to the same PCM and sample count, so the LAME
    gapless header survives.
- **Lyrics** (TASKS R352, measured with ffmpeg 6.1.1 on 2026-12-16): the
  master's `LYRICS` reaches an MP3 as a `TXXX` frame described `USLT`, which no
  player reads as lyrics; after the retag, `adapters/id3_lyrics.py` turns it into a
  real `USLT` frame (language `XXX`, empty descriptor, ISO-8859-1 or UTF-16 with a
  byte-order mark), every other frame byte for byte, through a `.lyrics.tmp`
  sibling and `os.replace`. `SYNCEDLYRICS` stays a `TXXX` frame. Opus and Vorbis
  carry both as Vorbis comments; ALAC and AAC carry `LYRICS` as the `©lyr` atom and
  drop `SYNCEDLYRICS`; WavPack carries both as APEv2 items; WAV keeps neither; AIFF
  keeps ffmpeg's `TXXX` "USLT" frame as it is.
- **WavPack:** `-map_metadata 0 -map 0:a -c:a wavpack -f wv` — the **muxer is `wv`**,
  not `wavpack` (passing `-f wavpack` aborts ffmpeg); audio-only (its muxer rejects
  a second stream, so no embedded cover).
- **WAV:** `-map 0:a -c:a pcm_s16le -f wav` — 16-bit LE PCM, audio-only, so no
  cover. No `-map_metadata`, but ffmpeg copies the global tags by default and the RIFF
  INFO chunk keeps the six it has a field for: title, artist, album, track number,
  year and genre (measured with ffmpeg 6.1.1; the code's comment). *This line said
  "RIFF carries neither cover nor tags" until 2026-12-21.*
- **ALAC, AIFF, AAC** (TASKS R217, R318): `-map 0:a -map 0:v? -map_metadata 0 -c:v
  copy -disposition:v attached_pic`, then `-c:a alac -f ipod` (ALAC), `-c:a pcm_s16be
  -write_id3v2 1 -id3v2_version 3 -f aiff` (AIFF, its tags in an ID3v2 chunk) or `-c:a
  aac -b:a <N>k -f ipod` (AAC, ffmpeg's own encoder, 96 to 320 kbit/s, 256 by
  default). All three carry the cover; `0:v?` makes a FLAC without one fine.
- **Opus, Vorbis** (TASKS R217): `-map 0:a -map_metadata 0`, the same nine
  `-metadata KEY=` deletions as MP3, then `-c:a libopus -b:a <N>k -f opus` (64 to 256
  kbit/s, 160 by default) or `-c:a libvorbis -q:a <N> -f ogg` (0 to 10, 6 by
  default). Audio only, so the cover goes in the album folder. Their loudness is
  measured on the copy as MP3's is (`transcode.REMEASURED_FORMATS`,
  `mp3_replaygain.MUXERS`), and Opus takes it as `R128_*` tags, Vorbis as
  `REPLAYGAIN_*`.

Every encoder setting is range-checked before it becomes argv
(`transcode.quality_problem`, the argv chokepoint for ffmpeg), with the bounds
Settings' spin boxes read.

**Output validation:** the runner captures ffmpeg's **stderr** and logs its tail
on any non-zero exit (so a failed transcode is diagnosable from the log file); a
per-file failure leaves the source FLAC untouched (the master is never at risk).

## musicbrainzngs — release lookup (`adapters/musicbrainz_client.py`)

- `set_useragent(app, version, contact)` once (MB requires a UA).
- `get_releases_by_discid(discid, includes=[…], cdstubs=False)` — disc ID →
  candidate releases (CD stubs excluded on every lookup).
- TOC-lookup variant: `get_releases_by_discid("-", toc=<query>, cdstubs=False)`
  — the documented `"-"` placeholder disc ID when only `toc=` is meaningful.
- `get_release_by_id(mbid, includes=[…])` — full release detail (tracks, ISRCs,
  tags for genre).
- **Find the release by hand (TASKS R207):** `search_releases(limit=N,
  artist=…, release=…)` — field search; musicbrainzngs escapes Lucene's special
  characters in each value and lower-cases it, an empty field is left out; and
  `search_releases(query="barcode:<digits> OR barcode:<digits>", limit=N)` for a
  barcode, the one raw query, built only from 8 to 14 ASCII digits and refused at
  the call otherwise (`_BARCODE_FORM`). `N` is held to 1..`MAX_SEARCH_RESULTS`
  (25). The answer is `{"release-list": [...]}`, read by the same coercing reader
  as a disc-ID answer; a release with no id is dropped and logged. What is typed
  is checked before any of this in `release_query.py`.
- **One call at a time:** every call above runs under `_MB_CALL_LOCK`, because
  two threads now call (the window's lookup worker and the find window's
  worker), the socket timeout below is process-wide, and the library's 1-request-
  a-second limiter keeps no lock.
- All wrapped so `musicbrainzngs.WebServiceError`/`ResponseError` surface as our
  own error type; the adapter is the seam for this unmaintained dependency
  (Critical rule #1).
- **Host:** `set_hostname(MB_HOST, use_https=True)` in the adapter's constructor,
  `MB_HOST = "musicbrainz.org"`. Stated by us rather than inherited, because the
  library's own `set_hostname` defaults to plain HTTP, and the read below is
  accepted only for this host over TLS.
- **The response body is read whole, with no size cap (decided 2026-11-03, TASKS
  R89).** musicbrainzngs 0.7.1 opens its own urllib opener and returns
  `f.read()` (`musicbrainzngs/musicbrainz.py`, `_safe_read`), with no hook to bound
  it short of monkey-patching, which the code conventions forbid. Every
  other fetcher (Cover Art Archive, CTDB and its album details, AccurateRip,
  LRCLIB, the ripper manifest, the update check, the attestation bundle) caps its
  body; this one is accepted unbounded, for these reasons, each held by a
  test in `tests/test_server_answers_never_raise.py`:
  - only MusicBrainz can answer: the request goes to `MB_HOST` over HTTPS with
    urllib's default certificate check, checked at the URL the library opens;
  - XML entity expansion is refused, not expanded (expat's amplification limit,
    expat 2.6.1 measured with Python 3.12), and reaches us as
    `MusicBrainzQueryError`;
  - every call runs on a MusicBrainz worker thread (the lookup worker's or the
    find window's), never the GUI thread.

  **What is NOT bounded, said rather than implied:** the body's size in memory,
  and the call's total time. `_MB_TIMEOUT_S` (30 s) is a *per-read* socket
  timeout, so a server trickling a byte at a time never trips it, and
  `_safe_read` retries up to 8 times with growing sleeps. If this ever matters,
  the exit is the adapter seam: a second `MusicBrainzClient` that fetches with a
  capped read and parses with `musicbrainzngs.mbxml.parse_message`, with its own
  1-request-per-second limit, since it would bypass the library's.

## flac / metaflac — writing a CTDB repair back (`adapters/flac_rewrite.py`)

- `metaflac --show-sample-rate --show-bps --show-channels <file>`: the stream's shape;
  anything but 44,100 Hz, 16 bits and 2 channels is refused.
- `flac -8 -s --force-raw-format --endian=little --sign=signed --channels=2 --bps=16
  --sample-rate=44100 -o <new file> -`: the repaired samples, on stdin.
- `metaflac --list --data-format=binary --except-block-type=…` from the old file, then on
  the new one `metaflac --remove --block-type=VORBIS_COMMENT --dont-use-padding` and
  `metaflac --append --block-number=0`, so every tag and picture is carried byte for byte.
  `--append` needs metaflac 1.4.0 or later, and the error says so. A step that fails leaves
  the old file as it was.
- **A track rebuilt from several reads** (TASKS R448, `workers/track_rebuild.py`) is
  written by the same calls, during the rip, into the read's own temporary folder; it is
  decoded again and compared before the album's swap takes it.

## ffmpeg — is it HDCD? (`adapters/hdcd_detect.py`)

- `ffmpeg -nostdin -hide_banner -nostats -i <flac> -map 0:a -af <hdcd filter> -f null -`
  writes nothing; the `hdcd` filter's own summary line on stderr is read, and never raises.
- A few files at a time (`adapters/at_once.py`), the answers in the files' order. The line
  begins with the filter's address in memory (`[Parsed_hdcd_1 @ 0x55ddbbb0f440]`), which is
  new at every start of ffmpeg: two looks at one file differ there, and nowhere else.

## ffmpeg — derived-file verification (`adapters/derived_verify.py`)

- **`ffmpeg -nostdin -v error -i <file> -map 0:a -f s16le -`** — decode a
  derived WavPack, WAV, ALAC or AIFF (and the FLAC master) to canonical CD PCM
  (s16le) on stdout and hash it, proving the derived file bit-identical to the
  master; MP3, AAC, Opus and Vorbis are checked as decoding cleanly to the end
  (lossy by design — Critical rule #4). Watchdog timeout; never raises. A few
  files at a time (`adapters/at_once.py`), each derived file with its master.

## sigstore — release build-attestation check (`update_attestation.py`)

- **Input:** the release asset `platterpus-x86_64.AppImage.sigstore.json`, read
  capped at `MAX_BUNDLE_BYTES` (256 KiB; the v0.6.60 bundle is 10,887 bytes). One
  Sigstore bundle (`application/vnd.dev.sigstore.bundle.v0.3+json`), or JSON Lines
  of them, which is what `actions/attest` writes: it appends one bundle per line
  (`actions/attest@a1948c3:src/main.ts:94-110`). Each line is tried; any that
  verifies is enough.
- **Calls:** `Bundle.from_json(text)`, then `Verifier.verify_dsse(bundle, policy)`
  with `Verifier.production(offline=…)`. It returns `(payload_type, payload)` and
  does **not** check either, by its own docstring, so we do: payload type
  `application/vnd.in-toto+json`, `_type` `https://in-toto.io/Statement/v1`,
  `predicateType` `https://slsa.dev/provenance/v1`, and a `subject` whose
  `digest.sha256` equals the downloaded file's.
- **Identity policy (the certificate's Fulcio extensions):** issuer (`…57264.1.8`)
  `https://token.actions.githubusercontent.com`; source repository URI (`…1.12`)
  `https://github.com/rmccann-hub/Platterpus`; build signer URI (`…1.9`)
  `…/.github/workflows/release.yml@refs/heads/main` **or**
  `…@refs/tags/v<version>`. Measured on v0.6.60: a dispatched release signs as
  `refs/heads/main`, trigger `workflow_dispatch`, commit = the tag's commit.
- **Errors we map:** `sigstore.errors.Error` (and its `VerificationError`,
  `InvalidBundle`, `TUFError`) become a `refused` result; anything else becomes
  `not_checked`, logged with its traceback. Nothing raises to the updater.
- **Network:** a TUF refresh of the trust root from `tuf-repo-cdn.sigstore.dev`
  (honours `HTTPS_PROXY`; 30 s socket timeout with retries, so a stalled network
  takes 120 s to fail, measured). The updater bounds its wait and falls back to the
  cached root, which is `~/.cache/sigstore-python/` after a refresh or the copy
  inside the package before one. `verify_dsse` itself makes no network call: the
  inclusion proof and timestamps are inside the bundle.

## Cover Art Archive (`adapters/cover_art.py`)

- HTTPS GET **`https://coverartarchive.org/release/{mbid}/front`** — the front
  cover image. Best-effort (a missing cover is not an error).
- HTTPS GET **`https://coverartarchive.org/release/{mbid}`** — the typed-image
  JSON manifest; Back/Booklet full-size image URLs from it are downloaded and
  saved as `back.<ext>` / `booklet-NN.<ext>`. Best-effort, size-capped, never
  fatal.
- **One image by a link another service named** (`fetch_archive_image`, TASKS
  R209): CTDB's album details name Cover Art Archive images
  (`https://coverartarchive.org/release/{mbid}/{n}.jpg`); the link is refused
  before any request unless it is `http(s)` on the archive's own hosts
  (`image_url_is_ours`), and the answer gets the same checks as the front cover's.
- **When:** the front cover and the additional images are asked for from the moment a
  rip starts, while the disc is read (TASKS R512, `adapters/cover_ahead.py`): one
  request at a time, nothing written before the rip has ended, at most 128 MB kept.
  The step after the rip then uses each answer, and asks for what has none.
  - *Still under way when the rip ends:* waited for as its first request.
  - *Failed on the network while the disc was read:* asked for afresh after the rip,
    by the rules below, and every failed try counted in the report.
  - *A 404:* an answer, and not asked again.
  - *Rip cancelled or failed, or a cover file of the user's own:* no further request
    is made, and what came is let go.
  - *Window closed:* likewise, and the exit waits for no request.
- **A failed connection is asked again; an answer is not** (TASKS R425,
  `adapters/cover_retry.py`, `tests/test_cover_retry.py`), for the requests made
  for a rip. The preview before the rip and CTDB's link are asked for once.
  - *Again:* no connection, a timeout, a certificate that does not match, a body
    shorter than its `Content-Length`, and HTTP 408, 425, 429, 500, 502, 503, 504.
  - *Never again:* 404 (the archive has no such picture) and every other status.
  - Three requests at most, 2 and then 8 seconds apart. All the waits and repeats
    of one rip, for all its pictures together, share 20 seconds: the checks that
    read the FLACs wait only 60 s for the cover step, and a silent first request
    takes 30 s of that.
  - A `Retry-After` (seconds or a date) longer than our wait is obeyed when it fits
    those 20 seconds; when it does not, we stop asking.
  - The certificate is checked in every request.
  - The report's `cover_art` holds `tries`, `failed_tries` and `additional_failed`.
  - *Get the cover* on a finished rip (TASKS R427, `cover_again_job.py`) is the same
    request with the same rules and its own 20 seconds; the report then counts
    both. A back cover or booklet page already in the folder is not asked for.

## CTDB — CUETools Database (`adapters/ctdb_client.py`)

- HTTP GET to the CTDB lookup endpoint (plain HTTP — the server serves no valid
  TLS cert; KDD-16) with params `version=3, ctdb=1, fuzzy=0,
  metadata=none, toc=<toc>`; response is MMD XML
  (`<ctdb xmlns="…mmd-1.0#"><entry …/></ctdb>`). The audio-CRC is
  **hardware-validated** (KDD-16 gate passed 2026-07-07 via `--ctdb-calibrate`),
  so a MATCH renders as **verified**; the "experimental" labelling survives in
  code only as the defensive fallback if `crc.CRC_VALIDATED` is ever re-opened —
  the verdict can only ever under-claim, never fabricate a "verified".
- **`toc=` must be the WHOLE disc's TOC — enforced before the request, not
  inferred from the answer.** CTDB keys a disc by every track's offset plus the
  lead-out, and we build the TOC from the ripped FLACs
  (`ctdb/toc.py::disc_toc_from_files`), so it is the disc's TOC only when every
  track was ripped. A partial rip (`-l 1,2` of a 14-track disc) would send a
  two-track disc that does not exist and get HTTP 404, which reads exactly like a
  real "not in the database": the 2026-09-28 Full acceptance run's five 2-of-14 rips all
  reported `not_in_db` for a disc its whole-disc rips found with 102 entries.
  `ctdb/verify.py::verify_rip` therefore returns `not_whole_disc` without any
  lookup when the files cover fewer tracks than the disc has. The disc's count
  comes from `ctdb/coverage.py::disc_track_count`: the ripper's own `Rip
  completed: … N of M tracks` footer (fork builds, every rip), else the `Disc
  tracks:` count from the disc probe. With neither, the lookup runs as before,
  because an unknown count is not evidence of a partial rip. The report's
  `verification.gates.ctdb` then reads `rip_report.NOT_WHOLE_DISC_GATE`, never
  `"ran"`, and `ctdb.trustworthy` is `null` (no claim was made).
- **Output we parse, per `<entry>`** (`parse_lookup_response`): `crc32` (hex,
  the whole-disc CRC), `confidence`, `npar`, `id`, `hasparity` (a URL), and
  `trackcrcs`, space-separated 32-bit hex, one per track
  (`parse_track_crcs`). **`trackcrcs` is all or nothing**: one token that is not
  1 to 8 hex digits drops the whole list, because the list is lined up with our
  tracks by position and skipping a token would put every later CRC on the wrong
  track. A list whose length is not the disc's track count is ignored for
  per-track purposes (`ctdb/matching.py`), as CUETools' `DBEntry` ignores it. The
  live answer for the reference disc is committed as
  `tests/fixtures/ctdb_lookup_police_classics.xml` (2026-10-21). `syndrome` (base64
  of 16-bit words, `adapters/ctdb_parity.parse_syndrome`) and `stride` are read too,
  for the localisation and repair built since (TASKS R43, `PLANNING.md` KDD-47); *this
  line said "not read … not built" until 2026-12-21.*
- **The parity record** (`adapters/ctdb_parity.py`, `CTDBClient.fetch_parity`): an
  HTTP GET of the entry's `hasparity` URL with a `Range: bytes=0-<n>` header, for the
  first 4, 8 or 16 rows of `stride` little-endian 16-bit words, as CUETools fetches
  them (`MAX_NPAR` 16). The URL comes from the answer, so `parity_url` refuses any
  that is not http(s) on `cuetools.net` or a subdomain, with a bounded path; the body
  is read to the size asked for plus one byte; a server that ignores `Range` and
  answers 200 is allowed for. Never raises: a failure is a `ParityFetch` whose
  `error` the localisation reports as not determined. Checked against the live
  server on 2026-10-26 (the module's docstring).

## CTDB — album details and cover links (`adapters/ctdb_metadata.py`)

TASKS R209, 2026-12-16: a second opinion when MusicBrainz has no release for the
disc, or the Cover Art Archive has no cover for the one chosen. Asked only after
MusicBrainz (Critical rule 5), once per disc scan, off the GUI thread.

- **Request:** plain-HTTP GET `lookup2.php` with `version=3, ctdb=0, fuzzy=0,
  metadata=default, toc=<toc>`. `ctdb=0` asks for no checksum entries and
  `metadata=default` is CUETools' and the EAC plugin's default level; the EAC
  plugin's own metadata request is these four values
  (`gchudov/cuetools.net@f2ec334:CUETools.CTDB.EACPlugin/FormMetadata.cs:67-68`
  with `CUETools.CTDB/CUEToolsDB.cs:77-83`). The levels are `fast`, `default`,
  `extensive` (`CUETools.CTDB/CTDBMetadataSearch.cs:5-8`); any other value is
  refused before the request (`metadata_level_issue`). The `toc=` is the
  checksum lookup's, built from the MusicBrainz address `cyanrip -I` prints
  (`submit_url_toc.py`), so the disc is not read again.
- **What the server does with it** (the `cuetools-database` source the CTDB wiki
  names, LGPL, as Google Code's archive keeps it, dated 2016-03-18):
  MusicBrainz by the exact TOC first, then by a near TOC, Discogs, freedb and
  MusicBrainz CD stubs, stopping at the first that answers
  (`lookup2.php:14-19,62-77`); a 404 when there is neither an entry nor an album
  (`lookup2.php:98-104`).
- **Output we parse** (`ctdb/metadata.py::parse_metadata`): each `<metadata>`
  element's `source` (`musicbrainz`, `discogs`, `cdstub`, `freedb`), `id`,
  `artist`, `album`, `year`, `barcode`, `relevance`, its `<track name artist>`
  children in order, and its `<coverart uri uri150 primary>` children
  (`CUETools.CTDB.Types/CTDBResponseMeta.cs:56-87`; `lookup2.php:149-187`). A
  track's `artist` is absent when it is the album's (`lookup2.php:145-146`).
  Checked at the boundary (`ctdb/metadata_checks.py`): text with a control
  character or over 300 characters is refused, a year must be four digits, a
  barcode 8 to 14 digits, and only Cover Art Archive image links are kept. The
  live answers for the reference disc are committed
  (`tests/fixtures/ctdb_metadata_police_classics_{default,extensive}.xml`,
  2026-12-16 03:21 UTC): every one of their 26 cover links was the Cover Art
  Archive's, and the Discogs and freedb albums carried none; three Discogs
  barcodes were junk (`314540380201%F`, `none`, `D103515`).
- **Answers:** a 404 is "no album" (an answer); another 4xx is a refusal; a 5xx,
  a timeout or no network is "not asked", retried once after 1.5 s. Each is a
  `CtdbMetadata` with its reason; nothing raises.

## CTDB — submission (`adapters/ctdb_submit.py`), built but never sent

TASKS R43, 2026-12-16. **Nothing is sent**: `ctdb/submission_gate.SUBMISSION_ALLOWED`
is `False`, pinned by `tests/test_ctdb_submit.py`, and opens only on the owner's
word after R43's acceptance. The contract is recorded so the builder and the dry
run can be held to it now.

- **Request** (`gchudov/cuetools.net@f2ec334:CUETools.CTDB/CUEToolsDB.cs:337-400`):
  a plain-HTTP multipart POST to `submit2.php`, fields in this order: `parityfile=1`
  (second POST only), `parity` (base64 of the first column's 8 parity words,
  `Syndrome2Parity`, ported in `ctdb/syndrome_parity.py`), `syndrome` (base64 of the
  first column's `npar` syndromes, little-endian words), `confirmid` (a
  confirmation only), `ctdb=2`, `npar`, `maxid` (the newest entry id the lookup
  returned), `toc`, `crc32` (signed decimal), `trackcrcs` (8 lower-case hex digits
  each, spaces between), `confidence=1`, `userid`, `quality` (0 to 100), then
  `drivename`, `barcode`, `artist`, `title` when not empty. The body is CUETools'
  upload helper's (`UploadHelper/HttpUploadHelper.cs:34-111`), CRLF line ends; our
  boundary is a hash of the content rather than the clock, so one rip builds one
  body (`ctdb/submission.py`). Checked before it is built (`submission.check`):
  32-bit CRCs, 8 to 16 syndromes of 16 bits, quality 0 to 100, a valid random
  `userid` (`ctdb_user_id.py`), and texts with no control character and at most
  300 characters, the rule CTDB's own answers meet on the way in.
- **What the server keeps and refuses** (the `cuetools-database` source, 2016-03-18):
  the IP address, `userid`, `drivename` and User-Agent of every submission
  (`submit2.php:100-107`); refused: quality below 50 for a new entry (`:152`), a
  client that has not seen the newest entry (`:168-171`), the same entry from the
  same user ID or IP with the same drive (`:175-177`), a duplicate (`:180-183`), a
  drive not in its list (`:186-190`), and a confirmation whose CRC, track CRCs,
  parity or syndrome differ from the entry's (`:133-147`). `parity needed` asks for
  a second POST with the whole syndrome record (`:115-131,192-193`).
- **Answer we parse** (`ctdb_submit.parse_submit_answer`, never raises): the root
  element's `status` (`success`, `error`, `parity needed`), `message` and `npar`
  (`submit2.php:23-46`); version 1's plain text is read as the message.
- **Measured 2026-12-16, read-only:** the live `lookup2.php` answers `Invalid
  version` to `version=1`, the only version that returns an entry's stored
  `parity`, and `lookup.php` is gone (404), so the stored value cannot be compared
  before a real submission; the CTDB TOCID we compute for the reference disc equals
  EAC's (`rbv6HzZ9MTKJWoGvgrfulbDjYqI-`, `output_reference/EAC_flac/…log:257`).

## AccurateRip — submission: what it would hold, and no sender (`accuraterip_submission.py`)

TASKS R459, 2026-12-27. **There is no contract to hold**: AccurateRip publishes no form for
a submission, and its maintainer accepts them from EAC and dBpoweramp alone (`PLANNING.md`
KDD-12). So nothing here is a request, and no code sends one; a test refuses any request to
AccurateRip's address that carries a body (`tests/test_accuraterip_submission.py`).

What the rip report's `accuraterip_submission` keeps is what the database is known to hold,
from what it serves back (the next section): the three words of the disc's ID, and per audio
track a checksum (v1 and v2) and the checksum of frame 450; with the drive and its read
offset, which AccurateRip's public list is kept by. cyanrip computes frame 450's checksum for
every track and prints it only for one AccurateRip did not match
(`cyanrip@178ed480:src/cyanrip_log.c:1345-1348`), so the record gives it there and says which
tracks lack it.

**What would be fit to send**, to AccurateRip or to CTDB, is a reading of the disc made without
looking at the answer (`PLANNING.md` KDD-55). So neither takes a track repaired from CTDB, nor
one kept because a database matched it: cyanrip's own keep at the read limit
(`--prefer-accuraterip-match`) and its early end (`--reread-until-accuraterip`) both choose that
way, and so do our single re-reads (`read_choice.py`, TASKS R472).

## AccurateRip database — one disc's dBAR file (`adapters/accuraterip_db.py`)

Asked once, after a CTDB repair commits, about the repaired audio (TASKS R138,
round 39's gate G2, 2026-11-11). The rip's own AccurateRip answer still comes
from cyanrip's log; this is the database's answer for a track whose read did not
match, which the log does not print.

- **Request:** plain-HTTP GET (as the drive-offset snapshot uses; trust comes
  from comparing checksums) of
  `http://www.accuraterip.com/accuraterip/<a>/<b>/<c>/dBAR-<NNN>-<id1>-<id2>-<cddb>.bin`,
  with our `platterpus/<version>` User-Agent, a 15 s timeout per try and three
  tries for transient failures (timeouts, 5xx). `<a>/<b>/<c>` are id1's
  **lowest**, second-lowest and third-lowest hex digits (id1 `001d420f` gives
  `f/0/2`; another order is a 404 HTML page, checked by hand 2026-11-11). `NNN`
  is the album's audio track count, three digits; ids are 8 lower-case hex digits.
- **Validated before the request:** the AccurateRip ID is cyanrip's
  `AccurateRip ID:` value, exactly `%08x-%08x-%08x` (`parse_disc_id`; none, and no
  request is made), and the track count must be 1 to 99 (`dbar_url` raises,
  `lookup` returns `failed`).
- **Reply we parse** (`parsers/accuraterip_dbar.py`): a sequence of responses,
  each a 13-byte header (track count byte; id1, id2, CDDB id as little-endian
  uint32) then 9 bytes per track (confidence byte; CRC uint32 LE; frame-450 CRC
  uint32 LE). The reference disc's file is 1,807 bytes: 13 responses of 14
  tracks. A response does not say whether its CRCs are v1 or v2, so both of ours
  are compared against every response's entry for the track.
- **Accepted only as dBAR about the disc asked:** at most 1 MiB; every response
  must name the same id1, id2, CDDB id and track count, or the lookup is
  `failed` ("names disc …"). A page (HTML 404) is `failed`; an HTTP 404 status is
  `not_in_database`. A reply cut short keeps the whole responses it held, counts
  the bytes after them, and a checksum not found in it is `not determined`, never
  "not in the database".

## LRCLIB — lyrics after a rip (`adapters/lrclib.py`, `adapters/lrclib_query.py`)

TASKS R352 (the owner, 2026-12-12: lyrics, off by default, opt in; the outside
service approved that day under the deviation policy). Asked only with Settings'
*Lyrics* on and a disc MusicBrainz identified, off the GUI thread, after the cover
is embedded and before the copies are made. Every fact below is from LRCLIB's own
documentation, read 2026-12-16 at <https://lrclib.net/docs> (its Markdown copy,
<https://lrclib.net/docs.md>).

- **Request:** HTTPS GET **`https://lrclib.net/api/get`** with `track_name`,
  `artist_name`, `album_name` and `duration` (whole seconds, rounded), all four
  every time, from the FLAC's own `TITLE`, `ARTIST`, `ALBUM` and its length
  (`metaflac --show-sample-rate --show-total-samples`). LRCLIB requires the first
  two, recommends the other two, accepts a `duration` from 1 to 3600 and answers
  only within ±2 seconds of it. A query missing a field or outside that range is
  refused before any request (`query_problem`; `build_get_url` raises).
- **Client rules it states, and how they are kept:** a `User-Agent` naming the
  application, its version and its home page (`Platterpus <version>
  (https://github.com/rmccann-hub/Platterpus)`); one request at a time with a
  200 to 500 ms pause (0.3 s); a 429 or 503 carries `Retry-After`, which must be
  honoured with up to 30 % jitter: a wait of 10 s or less is waited out once, a
  longer one (or none, or a second busy answer) ends the asking for that rip. A
  network failure ends it too: the rest are "not asked". No key; registration is
  optional and not used.
- **Reply we parse** (`parsers/lrclib_reply.py`, never raises, property-tested):
  the record's `id`, `trackName`, `artistName`, `albumName`, `duration` (a finite
  number), `instrumental`, `plainLyrics` and `syncedLyrics` (LRC, a timestamp per
  line); `null` is "none". Values are screened: line endings become `\n`, other
  control characters are removed, and a value over 64 KiB (UTF-8) is dropped
  whole. An error body's `name` and `message` (or the first line of a plain-text
  rejection) are quoted in the log. At most 1 MiB is read.
- **Written only on an exact match** (`match_problem`): the record's title, artist
  and album equal ours without regard to letter case, Unicode form or runs of
  spaces, and its length is within 2 seconds. An instrumental record, a 404
  (`TrackNotFound`), a record with no words and anything else write nothing.
  `LYRICS` (plain) and `SYNCEDLYRICS` (timed) go into the FLAC through
  `MetaflacAdapter.write_tags`, each value refused at the argv if it holds a NUL
  or passes 64 KiB.
- **`--doctor`** (`preflight.check_lrclib`) asks the base URL `https://lrclib.net/`
  once through the adapter's `probe`, only with the setting on (a SKIP row says
  so when it is off); any HTTP answer is "reachable".

## Version probes — the "is it installed?" contract (`deps/checks.py`)

Separate from the working invocations above: the *presence/version* probe each
dependency answers at launch (`_run_version_command`, one call per tool). The
contract has three parts.

**1. The flag.** Not uniform, and each one is deliberate:

| Tool | Probe invocation | Notes |
|---|---|---|
| cyanrip | `cyanrip -V`, then `cyanrip --version` | **two flags, in that order** (`cyanrip_cli.VERSION_FLAGS`, the single home both this probe and the wizard's shell snippet read). 0.9.3.x has `case 'V':` and no long options; upstream's genopt replacement after 0.9.3 deleted `-V`; the fork restored it as an alias from pin `e1d800e`. The loop reports absence only when *every* flag fails — on a 0.9.4 build the first failure is expected and is not the reason |
| cd-paranoia | `cd-paranoia --version` | banner goes to **stderr** |
| metaflac | `metaflac --version` | |
| flac | `flac --version` | |
| ffmpeg | `ffmpeg -version` | single dash, unlike the GNU tools |
| Picard | `flatpak info --user org.musicbrainz.Picard`, then `flatpak info --system org.musicbrainz.Picard` | not a version flag — a record lookup; **both installations, in that order** (`checks.FLATPAK_INSTALLATIONS`, R385): the user's is where Platterpus installs Picard, the system's is where an app store (Discover, on Bazzite) puts it, and `flatpak run` starts either. The first record with a `Version:` line counts, its version read from that line only, and `location` names the installation (`flatpak (system): org.musicbrainz.Picard`). Absence is logged once, with both answers |

**2. Both streams are read.** The version banner is not reliably on stdout —
`cd-paranoia` prints its to stderr — so stdout+stderr are concatenated before
parsing.

**3. A zero exit is required, and that is load-bearing.** The version parser
returns the first `N.N` in the text, and *error* text is full of numbers that
belong to other programs (podman's version in a Distrobox start failure;
`libcdio.so.19.0` in a linker error). Accepting any completed run therefore
reported a broken tool as installed *and* as meeting its minimum version — fixed
2026-07-31; a non-zero exit (including a negative one, i.e. a probe we
SIGKILLed on cancel) now means **absent**, and the exit code plus the tool's
captured output is logged.

Each tool's version-flag exit code was checked against upstream source before
that rule was made a hard failure — the evidence, so a future maintainer doesn't
have to re-derive it:

| Tool | Exit on version flag | Source evidence |
|---|---|---|
| cyanrip | **0** on every build, from three different mechanisms — say which | 0.9.3.x: `src/cyanrip_main.c` `case 'V': cyanrip_log(…); return 0;`. Stock after 0.9.3: genopt special-cases `-v`/`--version` (upstream `master`, `cyanrip@b40c1f0:src/genopt.h:506`), and **`-V` exits 1**. The fork from `e1d800e` accepts all three spellings and exits 0 (read at `.23`, `cyanrip@891c79e:src/genopt.h:518-519`; `.40`'s provider contract, the build `FORK_PIN` names, says the same) |
| cd-paranoia | **0** | libcdio-paranoia `src/cd-paranoia.c`: `case 'V': fprintf(stderr, PARANOIA_VERSION); … exit(0);` |
| flac | **0** | flac `src/flac/main.c` → `do_it()`: `if(option_values.show_version) { show_version(); return 0; }` |
| metaflac | **0** | flac `src/metaflac/operations.c` → `do_operations()` prints the banner and returns success |
| ffmpeg | **0** | FFmpeg `fftools/opt_common.c`: `show_version()` returns 0 |
| flatpak | **0** when the app is installed | non-zero means "not installed", which is exactly the answer we want |

**The near-miss worth knowing about:** libcdio's *other* tools (`cd-info`,
`cd-drive`) print a perfectly good banner and then exit **100** — their shared
`print_version()` ends in `exit(EXIT_INFO)`, and `EXIT_INFO` is 100
(`libcdio/src/util.h`). `cd-paranoia` has its own `main` and does not do this,
but the convention is real, so `_run_version_command` takes an
`accept_exit_codes` allow-list. No caller passes it today. If a tool ever needs
it, allow-list **that tool's** documented code and record the evidence here —
never widen it to "any exit code", which is the bug this section exists for.

## System drive/reader control (`drive_control.py`) — force-stop / free

Kill an orphaned rip that podman won't forward a signal into (see the module's
hard-won notes). Tools resolved to absolute paths (minimal PATH under a desktop
launcher):

Ordered sequence (device-scoped first since 0.4.9 — a multi-drive box must
never have a rip on another drive killed by a broad name match, #23):

1. **Device-scoped**: `force_stop_drive` (since 2026-12-27, TASKS R428) and
   `free_drive` (a stuck scan, and the shutdown stop's escalation) list the
   holders with **`fuser <device>`** and
   `kill(2)` each one with SIGKILL, naming it in the log from
   `/proc/<pid>/comm` (TASKS R245, 2026-12-05). It never signals this app's own
   PID, nor a holder in a process group of a reader Platterpus started on purpose
   (the cache check's, `cache_probe.active_probe_groups`), and the window does
   not free a drive the Set up drive check is reading at all. If every holder
   was spared, steps 2 and 3 do not run (they match by name and would reach it);
   if fuser cannot list the holders while a check of ours runs, nothing is
   killed and the log says NOT DETERMINED.
   `force_stop_drive` falls back to the blind **`fuser -s -k <device>`** only
   when fuser says the drive is held and names no process it can read.
2. **Only if that caught nothing**, the name-matched host pkill:
   `pkill -KILL 'cdparanoia|cd-paranoia|cdrdao|cyanrip'` — the readers, by
   process **name** (never `-f` — that would self-match). **cyanrip is its own
   reader** (libcdio, no child), so it must be killed by its own name. (A
   second, `-f`-anchored pattern for the ripper older versions drove sat here
   as an inert seam until 2026-09-24, when it was removed: it matched a program
   Platterpus no longer launches.)
3. **In-container fallback** (only if the host saw nothing at all):
   **`distrobox enter ripping -- pkill …`** — the one user-approved exception
   to Critical rule #3, scoped strictly to force-stopping a cancelled rip.
4. **`eject [<device>]`** — only *after* the holder is killed (a busy device
   ignores eject).

**Post-cancel rescue (`term_unsignalled_holders`):** 5 s after a Cancel, the
cancelled rip's reader gets **SIGTERM**, never SIGKILL (cyanrip writes its
log's footer and `Log FUN512:` at the end of its normal path, which SIGKILL
never reaches), and never eject. It must be the ripper's **first** signal:
cyanrip `_exit(1)`s on a second with no footer
(`cyanrip@174a134:src/cyanrip_main.c:1216-1221`). The rescue lists the holders
with **`fuser <device>`** (exit 0 held, 1 not held; PIDs on stdout, the name and
access letters on stderr, merged here as `/dev/sr0:   4321`, psmisc 23.7) and
`kill(2)`s with SIGTERM only the holder that is the cancelled rip's own reader
(below, TASKS R377) and that `second_signal_refusal` allows: not the process or
process group the cancel reached, until `READER_TERM_GRACE_S` (108 s) after it.
A native cyanrip on `PATH` (the `composition.build_backend` fallback) *is* what
the cancel signalled; behind the Distrobox wrapper the cancel's SIGTERM ends the
wrapper, and the reader in the container is not in its group. If fuser names no
PID it can read, nothing is signalled and the log says NOT DETERMINED. (The
fork's round 30 lap 9 S28; a native install has not been run on hardware.)

**It waits first, and names what it finds** (`cancel_rescue.py`; TASKS R357,
R376). The SIGTERM comes only if the drive is still held
`RESCUE_READ_WAIT_S` (120 s) after the countdown, asked with
**`fuser -s <device>`** once a second. While it is held, **`fuser <device>`**
(no `-k`) lists the holders and the log names each by its
`/proc/<pid>/cmdline`, during the wait and again at the bound, so a holder that
is not the cancelled rip's reader is named as what it is: on the Full acceptance
run of 2026-12-14 (Z4) it was the test script's own
`cyanrip -N -d /dev/sr0 -I --read-vendor-settings`, for 35 s of the wait. The
naming only reads.

**Which holder the rescue signals: the cancelled rip's own reader, and no
other** (TASKS R377, the owner's decision of 2026-12-16, *"Only the cancelled
rip"*; the fork agreed in its round 46 lap 3 S18). Until 0.7.138 the rescue's
SIGTERM was `fuser -s -k -TERM <device>`, which signals every process that has
the drive's node open, and since R357 that instant is up to 125 s after the
cancel: on the Full acceptance run of 2026-12-14 (Z4) the script's own probe
held the drive for 35 s of the wait, and a rip started inside the wait was not
guarded. That reach had been accepted in review B9 (2026-11-03). Now:

1. **Only the holder whose command line names the cancelled rip's own record.**
   Every pass of a rip hands cyanrip `--diagnostics cyanrip-diagnostics-<UTC
   stamp>.json`, a name built afresh for each pass
   (`cyanrip_backend.diagnostics_record_name`). The window notes it off the argv
   the worker spawned (`RipMixin._note_cancelled_rips_record`), and the rescue
   signals a holder only when its `/proc/<pid>/cmdline` names that record
   (`cancel_rescue.cancelled_reader_only`, the `spare` of
   `term_unsignalled_holders`). Every other holder is named by its command line
   with why, *"was left alone, never signalled"*, and the outcome is
   `left alone`; a command line that cannot be read is not the reader's
   (`tests/test_drive_control.py::test_a_holder_that_is_not_the_cancelled_rips_reader_is_never_signalled`,
   `::test_the_cancelled_rips_own_reader_is_signalled_and_no_other_holder`).
2. **A new rip stops it.** The Start sets the rescue's stop event
   (`RipMixin._stop_post_cancel_rescue`); the rescue sees it at its next ask, at
   most a second later, or per holder before it signals, signals nothing, and
   ends `stopped: a new rip started`
   (`tests/test_ui_main_window.py::test_a_new_rip_stops_a_post_cancel_rescue_still_waiting`,
   `tests/test_drive_control.py::test_a_new_rip_stops_the_rescue_and_nothing_is_signalled`).
3. **No record, no signal.** A build that withholds `--diagnostics` (stock
   cyanrip, `diagnostics_args_for_build`) leaves no way to tell its reader from
   another program, so nothing is signalled and the log says NOT DETERMINED;
   Force stop still ends it
   (`tests/test_drive_control.py::test_with_no_record_the_reader_cannot_be_told_apart_and_nothing_is_signalled`).
4. **Device-scoped, SIGTERM only, once per Cancel**, as before: the node of the
   drive whose rip was cancelled
   (`tests/test_ui_main_window.py::test_auto_force_stop_frees_the_DEVICE_and_never_ejects`),
   5 s after it, after the status line has said the drive will be stopped
   (`tests/test_ui_main_window.py::test_auto_force_stop_is_noop_when_already_done`).
   **Host only**: the rescue signals by PID from the host and has no container
   step, within Critical rule #3's exception (device-scoped on the host first,
   the container only if the host saw nothing).
5. **Platterpus itself is not a holder while a force-stop runs, and is not
   signalled if it is.** The app opens the node only for the media-status ioctl
   (`drive_media.probe_disc_status`), and both callers skip it while a force-stop
   thread is alive (`DriveMixin._drive_being_freed`;
   `tests/test_ui_main_window.py::test_the_app_never_opens_the_drive_while_a_device_wide_signal_is_out`).
   Since 2026-12-27 (TASKS R428) that question is asked on a thread, so one can be
   out when a force-stop starts: the force-stop's own thread then waits up to
   `tray_reading.WAIT_BEFORE_FREEING_S` (5 s) for it to let go. One stuck in the
   kernel is still out after that, so no kill may reach this app: the rescue
   signals only the cancelled rip's reader, and `kill_holders_by_name` refuses
   this app's own PID
   (`tests/test_drive_control.py::test_force_stop_never_signals_this_app`).

**On hardware, 2026-12-19** (the Full acceptance run of 0.7.138, evidence
`d7911853`, five cancels). In the two where the reader still held the drive, the host
read its `/proc/<pid>/cmdline` with the record in it and named it *the cancelled rip's
own reader*; every reader let go within 9 s, so the rescue signalled nothing. A reader
still holding at the bound, and a holder that is not the rip's reader, have not been
met since. The shutdown stop is unchanged: it passes
no `spare`, so with nothing the cancel reached still running it is still
`fuser -s -k -TERM <device>`
(`tests/test_drive_control.py::test_the_shutdown_stop_still_signals_every_holder_as_before`).

**Shutdown contract:** closing the app during a rip stops the reader
(`stop_reader_gracefully`, no eject) as exit work that `app.main` joins
before the process exits, so the window closes at once and the in-container
reader can't outlive the process: SIGTERM through the same
`term_unsignalled_holders` (skipped if the rescue already signalled, and
refusing a native cyanrip the close's own cancel reached), then up to
`READER_TERM_GRACE_S` polling **`fuser -s <device>`**, then `free_drive`'s
SIGKILL only if the drive is still held or fuser cannot say — see
`ui/main_window_rip.py::_stop_rip_on_shutdown`.

**After a cancel, the securing pass's files wait for the drive** (TASKS R251,
2026-11-30; the fork's round 43 lap 5 S13). cyanrip finishes its log and writes
its `--diagnostics` record as it exits, and behind the wrapper the reader can
outlive the process our cancel reaped. So the securing pass's `finally` asks
`reader_release.await_reader_released` (up to `READER_RELEASE_WAIT_S`, 20 s,
polling the same **`fuser -s <device>`**, tri-state) before it collects the log
and record and clears the pass's temporary folder. Released: collect and clear.
Still held, or fuser cannot say: collect what is there, KEEP the folder, and
name it in the record's fate, so a record written late is not lost. A test
session adds those 20 s to its own wait (`test_session.rip_wait_s`).

**A bundle waits for a stopped `cyanrip` step's reader too** (TASKS R258,
2026-12-03). A script's `cyanrip` step stopped mid-read has its host group
killed and its reader stopped in the background (SIGTERM, grace, SIGKILL). The
script run's bundle and the acceptance session's are packed only after
`reader_release.await_readers_before_packing` has joined that stop and asked the
same **`fuser -s <device>`**, under one bound for every drive (`PACK_WAIT_S`,
118 s); past it they are packed anyway and the bundle's facts name the drive as
STILL HELD or NOT DETERMINED.

---

*Last updated for Platterpus v0.7.144.*
