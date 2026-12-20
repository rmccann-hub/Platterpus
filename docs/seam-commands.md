# Seam commands — THE table

**One file. This is its only purpose.** Every command, flag, argument, type,
range and meaning that crosses the Platterpus↔cyanrip seam, in one place, at the
same path in both repos.

**Exchanged every handshake round, in both directions, with any updates.** Not
"published by each side and diffed" — *one artifact both sides carry, and both
sides update*. A round that changes nothing here says so explicitly; a round that
changes something ships the new version both ways. Either way it moves, so
"nobody sent it" is never confusable with "nothing changed".

**Both sides can call and test every variable in it.** That is the acceptance
test for this file: if a row exists, each side can exercise that flag with that
argument type and check the result. A row nobody can test is a row that is
documentation rather than contract.

## What every row must carry (seam-rules S-8 / S-9)

Beyond the status columns below, each row is only complete when it states — **for
every argument, whether or not either side uses it**:

| column | established how |
|---|---|
| **type** | the declared type |
| **valid range** | the **real accepted** min and max, by running the binary. The type is not the range: `int` says nothing about whether `-1` is taken |
| **boundary** | behaviour at min, at max, and **one past each**. Off-by-one at a boundary is the commonest argument defect and is invisible in a type |
| **on a bad value** | exit code, message, and **whether the operation dies or the flag is ignored** — the difference between a bad tag and a lost rip. `-t 17=` on a 16-track disc killed a rip in two seconds and the *type* was fine |
| **interactions** | mutual exclusions, ordering, silent overrides |
| **zero / empty / absent** | `0` usually means "auto", never stated in a signature |

**Each side probes its own binary. Neither probes the other's.** A limit we
derived from reading their docs is a claim about behaviour we never measured.

Where a limit cannot be probed without specific hardware or a specific disc, the
cell reads **`not-probed: <reason>`** — a recorded finding. **A blank reads as
"tested and fine"**, which is the failure this file exists to prevent.

**Nothing is out of scope for being unused.** *We may have to use or fix it in
the future*, and at that moment an undocumented argument is something a person
rediscovers under time pressure. The tables below were incomplete by
construction until round 35: they covered the flags we send and not the rest of
cyanrip's. **That gap was the work, not an oversight**, and §1b closes it: every
flag cyanrip's `--help` lists has a row in §1, §1b or §2, each one we do not
send reading `NO: <reason>` or `?`, and `tools/probe-argv-surface.py --check`
fails when one has none.

## How to read the two status columns

Every row carries a status from **each** side, because the interesting
information is where they disagree:

| status | means |
|---|---|
| **HAVE** | I send / accept this today |
| **EXPECT** | I rely on this behaviour; if it changes I break |
| **NEED** | blocking — without it I cannot ship what depends on it |
| **WANT** | non-blocking ask |
| **NO** | deliberately not used, with a reason |
| **?** | not yet stated by that side — **an open row, not a passing one** |

`-V` is why the two columns exist. Their table said `-v`/`--version` with **no
`-V`** for a full round, while every version probe we shipped sent `-V`. A
rejected flag exits non-zero, and every probe here reads non-zero as *"the tool
is not installed"* — so the app would have reported the ripper missing
immediately after the wizard built it. One side's correct document did not stop
the other side's wrong code, because nothing put them in the same row.

> **Provenance warning, now partly discharged.** §1's *type* and *range* columns
> are still **hand-transcribed from the argv builder**, and a hand-maintained
> description of behaviour goes stale invisibly — so treat §1 as a draft for
> review. **§1a is different: it is measured and generated**, by
> `scripts/probe_argv_surface.py`, and it is a CI gate rather than a document
> (`tests/test_cyanrip_backend.py::test_the_self_probe_reports_no_silently_dropped_values`).
> Where §1 and §1a disagree, **§1a wins** — it ran.
>
> The remaining work is the same in kind: extend
> `scripts/emit_dependency_contract.py` so §1's columns come out of the builder's
> own signatures too, and widen §1a's grid past the four numeric flags to the
> string and path arguments.
>
> **The cyanrip column was `?` throughout below when this was written**, not
> because we assumed nothing but because we had not asked yet. Their half arrived
> from the round-8 return file on, and all 24 rows of §1 now read `HAVE` in it —
> counted by reading the column in round 41, not from this sentence.

---

## 1. Rip-path flags

Twenty-seven flags reach the argv builder's rip path (`adapters/cyanrip_backend.py`), one row each below; the three before the last moved here from §1b in round 44, since every app rip sends `--lock-tray` and the securing pass `--reread-time-limit`, and the last, `--stop-track-file`, moved here in round 46, since every app rip to `.39` sends it. `-I`, sent only by our probes, has a row here too. The generated contract's §3 lists thirty-four because it also counts the probes' own flags, which §2 tables separately, and the flags drive setup and our drive scripts send (`-f`, `--read-c2`, `--read-vendor-settings`), which §1b tables.

| flag | argument | type | range / shape enforced | meaning | **PP** | **CR** |
|---|---|---|---|---|---|---|
| `-N` | — | flag | **always present, unconditionally** | disable cyanrip's own MusicBrainz lookup. Critical rule #5; its interactive prompt would hang a GUI rip with no terminal | HAVE |  HAVE |
| `-d` | device | `str`, absolute path | must exist, must be a block device | the drive | HAVE |  HAVE |
| `-o` | format | `str` enum | **always `flac`** | archival master; every other format is transcoded host-side, so the ripper is never asked for a lossy encode | HAVE |  HAVE |
| `-D` | folder_scheme | `str`, a naming scheme | expanded per album by `src/naming.c` | **"Directory naming scheme"** (`src/cyanrip_main.c` option table), not a plain output directory: a scheme whose components are expanded per album, continued per track by `-F`. An empty leading component once made a multi-component scheme resolve **absolute**, which a reader of the old wording here would not have looked for | HAVE |  HAVE |
| `-a` | tag blob | `str`, colon-delimited, **backslash-escaped** | no newline, no NUL, bounded. Every `:` `=` `\` `'` in a *value* is escaped; the blob's structure (one `key=value` per unescaped `:`, exactly one unescaped `=` per field, no dangling escape) is refused at our argv chokepoint. Measured: an **unescaped** `:` does not fail, it silently truncates the value | the whole tag set as one argument | HAVE — escape shipped lap 31 |  HAVE — **and there IS an escape: `\\:`. See §7.** |
| `-t` | track metadata | `str`, `n=<escaped blob>` | **range-checked against the disc's real track count**, and the leading `<number>=` is required. Your reading was right and understated: it did not only read past the string, it **published** what it read as track metadata. **Refused since `3923dee`** — `Missing "=" in track metadata "%s"`, exit 64 (1 until round 35's exit classes) | a track's metadata, as cyanrip's `--help` says: `Track metadata as N=key=value:key=value (repeatable)`; which tracks are ripped is `-l`'s. A `-t 17=` on a 16-track disc killed a rip in two seconds | HAVE — same escape, same chokepoint |  HAVE — fixed `3923dee`, measured in §7, regression test in `sc_cli` |
| `-c` | disc position | `int/int` | both ints, `number <= total`, else the flag is dropped | `DISCNUMBER` / `TOTALDISCS` | HAVE |  HAVE |
| `-s` | offset | `int`, samples | drive-plausible range | read offset correction | HAVE |  HAVE — **now bounded ±1048576**, §7 |
| `-S` | speed | `int` multiplier | bounded; `0` = drive max | read speed, fixed mode only | HAVE |  HAVE |
| `-r` | retries | `int` | bounded | per-track retry count | HAVE |  HAVE |
| `-Z` | matches | `int` | `0` disables | secure re-read consensus — the Test & Copy equivalent. **Measured with `-Z 2`**: track 5 converged after 3 reads, and the per-track paranoia counters then report the *last* pass while the disc totals report *every* pass (§3) | HAVE |  HAVE |
| `-l` | track number(s) | `int` list | must name tracks that exist on the disc | rip only these tracks. **Also how the auto-fix re-rip runs** — a second invocation with `-l <n>`, which is the structural signal that a pass is a subset rather than the whole album (it is what our progress model now keys on) | HAVE |  HAVE |
| `-G` | — | flag | conditional | disable cover-art embedding; we embed host-side | HAVE |  HAVE |
| `-O` | — | flag | **opt-in only** | overread into lead-in/lead-out. Their own help says it *"may freeze if unsupported by drive"*, so it is never on by default | HAVE |  HAVE |
| `-F` | track_scheme | `str`, a naming scheme | conditional | **"Track naming scheme"** (`src/cyanrip_main.c` option table), continuing `-D`'s scheme per track | HAVE |  HAVE — track naming scheme, §7 |
| `-I` | — | flag | **never with `-J`** | Only print CD and track info | HAVE — sent only by our disc-info probe, as `-I -N` (`adapters/cyanrip_backend.py:170`), never with `-J`, which you refuse |  HAVE — refuses with `-J`, §7 |
| `--consumer` | tag | `str`, `<name>/<version>` | no whitespace, contains `/` | who we tell them we are. Validated because it is written verbatim into an archival log as the identity of the producing program | HAVE |  HAVE |
| `--prefer-disc-isrc` | — | flag | sent only to a build whose provider contract lists it in P1, and only with the `Disc ISRC` setting on | none from `.35`, which accepts it and ignores it: there a code the disc returned is what the files and the `Metadata:` block's `ISRC:` carry by default, over the one `-t` or CD-TEXT gave, track by track, as this flag asked for through `.34`; a track whose disc gave none keeps ours, a code that is not an ISO 3901 code is written to no file, from `.25`, and the one we gave stays in `Invoked as:` | HAVE |  HAVE — .24, 93afa15; accepted and ignored from `.35` (`cyanrip@1280aa4:src/cyanrip_main.c:1356-1373`) |
| `-T` | mode | `str` enum | always `unicode` | how cyanrip replaces characters a file name cannot hold; pinned to cyanrip's default so a moved default cannot rename files | HAVE |  HAVE |
| `-U` | — | flag | always present | turns off the Cover Art DB query, which cannot succeed under `-N`; the log loses only that query's line (your round 30 lap 5 S15) | HAVE |  HAVE |
| `-W` | — | flag | always present | keeps a pre-emphasised disc's own samples, and the cue says `FLAGS PRE`, instead of de-emphasising | HAVE |  HAVE |
| `--diagnostics` | file | `str`, a file name | `cyanrip-diagnostics-<stamp>.json`, unique per rip, in the rips folder | cyanrip's machine-readable record of the rip, the one artifact of a run refused before its log opens | HAVE |  HAVE |
| `--prefer-accuraterip-match` | — | flag | sent only to a build that lists it (`.27` and later; `fork_source.BUILD_TAGS_ACCEPTING_PREFER_ACCURATERIP_MATCH`) | At the -Z repeat limit, keep the read AccurateRip matches at the highest confidence, where one does (default: false) | YES, on every rip, to `.27` and later |  HAVE |
| `--reread-until-accuraterip` | an AccurateRip confidence | `int` | a whole number from 1 to INT32_MAX, checked before it is sent; we send only `2`, only with `-Z`, only to a build that lists it (`adapters/reread_until_accuraterip_args.py`) | Under -Z, read on past an agreement AccurateRip does not match, on a track it holds at this confidence or more, until a read it matches at this confidence or a limit (default: 0) | YES: `2`, on every pass we send with `-Z`, to `.31` and builds whose contract lists it; never without `-Z`. |  HAVE |
| `--reread-time-limit` | seconds | `int` | a whole number from 1 to INT32_MAX, and only with `-Z`, both checked before it is sent; sent only to a build that lists it (`adapters/reread_time_limit_args.py`) | Seconds a -Z track's reads may take before none starts | YES: on the securing pass only, to `.28` and later: the largest of the re-read tracks' budgets, each the greater of 5 × the track's length and 2 × its album-pass read time, in seconds; not sent when any track's budget cannot be computed. | HAVE |
| `--overwrite-existing` | — | flag | sent only on a consent that is a yes or no, never read from anything else, and only to a build that lists it (`.36` and later; `adapters/drive_flags_args.py`) | Overwrite files this rip would write that already exist; from `.37`, a rip without it refuses at 64 to overwrite one | YES, on two routes only: a rip our overwrite guard has cleared (Replace, pressed by the person or a script's `answer-dialog`), and our own re-reads (a read-speed ladder retry, the securing pass, the verified-read chase). Every other rip omits it, so `.37`'s refusal stays the backstop | HAVE from `.36`; the refusal without it from `.37` |
| `--lock-tray` | — | flag | sent only to a build that lists it (`.37`; `adapters/drive_flags_args.py`) | Ask the drive to hold its tray shut until exit (see Tray lock:) | YES: on every pass of every app rip, to `.37`; a script's `cyanrip` step only through `(lock-tray)`. Its `Tray lock:` row is a measurement in our report, never a failure | HAVE from `.37` |
| `--stop-track-file` | file | `str`, an absolute path | absolute, no control character or newline, at most 4,096 bytes, never empty (cyanrip refuses an empty name, exit 64), all checked before it is sent; sent only to a build that lists it (`.39`; `adapters/stop_track_file_args.py`) | Stop reading a track once this file holds its number | YES: on every pass of every app rip, to `.39`, the album pass, the securing pass and each read of the chase, one path for all of them (from our 0.7.138, our R49): one empty file per rip, made before the rip and removed after it, in the system's temporary folder (`mkstemp`) and never in a home folder, which our chokepoint refuses (from our 0.7.139, our R392; 0.7.138 made it in the rips folder); our *Stop this track* appends the number of the track being read. The securing pass and the chase leave a track stopped on request out | HAVE from `.39` |

## 1b. Flags of ours the rip path does not send

Every other flag cyanrip accepts, one row each, so §1, this table and §2 list
them all between them (Platterpus's F8, landed in round 35). The meaning is
cyanrip's own `--help` line, word for word, a pipe in it escaped. **PP** says
why the rip path does not send it, `NO: <reason>`, or `?` until that is
stated; a flag sent by another call, a rig script or a probe, can say so
there. **CR** is cyanrip's. `--version`, `-v`, `-V` and `--verify-log`, `-Y`
are §2's. `tools/probe-argv-surface.py --check` fails when a flag in `--help`
has no row in §1, §1b or §2.

| flag | meaning (cyanrip's `--help`) | **PP** | **CR** |
|---|---|---|---|
| `-h`, `--help` | Print this text | NO: we never print help; our probes read --version (§2) | HAVE |
| `--stall-secs` | Report a frame read stalled this many seconds (0 disables) (default: 10) | NO: your default is kept | HAVE |
| `--cache-probe` | Measure the drive's cache first (-I to measure without ripping) | NO: not in a rip; our acceptance script's section P and --rig-check send it with -I, probe-only | HAVE |
| `--measure-accurate-stream` | Measure accurate stream first, by reading one span from several starts | NO from the rip path and from every app rip. YES from the Full acceptance run only (from our 0.7.137, our R342): one drive step sends it, to a build that lists it, the read your HW-30 asks for | HAVE from `.38` |
| `--keep-every-read` | Save each distinct -Z read, the kept one too, as WAV here | NO: not sent yet; our rebuild of a disputed second from several reads (TASKS R134) is what will send it; your `.30` and later carry it | HAVE |
| `--read-vendor-settings` | Read a Pioneer drive's settings into the --diagnostics record | YES: our round 38 drive-test scripts send it on their first rip (`drivemode.txt`, `drivespeed.txt`); no app rip sends it yet (TASKS R137) | HAVE |
| `--encoder-option` | Pass key=value to every encoder, in FFmpeg's names (repeatable) | NO: our rips write FLAC at your encoder's defaults; other formats are derived from the FLAC master by our own transcoder | HAVE |
| `--read-c2` | Read each sector with its C2 error pointers, into --diagnostics | NO from the rip path, whose argv chokepoint refuses it (`adapters/drive_flags_args.py`, `assert_no_read_c2`). YES from our drive scripts only: `drivecap.txt` and `drivespeed.txt` send it with `--diagnostics`, through `(read-c2)`, to a build that lists it | HAVE from `.37` |
| `--no-progress` | Print no progress line while reading; every other line as before | NO: never sent; our progress bar and time left are read from the progress line it turns off (`workers/rip_worker.py`, `_CYANRIP_TRACK_PROGRESS`) | HAVE from `.37` |
| `--stop-disc-at-exit` | Ask the drive to stop the disc spinning as cyanrip exits | NO from the rip path and from every app rip. YES from the Full acceptance run's cooling step only (T3, from our 0.7.137): one `cyanrip -I --stop-disc-at-exit` between steps, to a build that lists it, so a cooling period starts at a known time | HAVE from `.38` |
| `-p`, `--pregap` | Track pregap handling: N=default\|drop\|merge\|track (repeatable) | NO: your default pregap handling is kept; a per-track choice is not offered | HAVE |
| `-P`, `--paranoia` | Paranoia level (0..max, or 'none'/'max') | NO: your default level is kept; a lower level is not offered | HAVE |
| `-H`, `--hdcd` | Enable HDCD decoding; a disc without HDCD comes out 6.02 dB quieter | NO: not in a rip; our acceptance script's section P3 sends it with -E and with -W | HAVE |
| `-E`, `--force-deemphasis` | Force CD deemphasis | NO: a rip keeps the disc's own samples with -W (§1); section P3 sends -E once, to test the other side | HAVE |
| `-K`, `--no-replaygain` | Disable ReplayGain tagging | NO: we keep and read your ReplayGain tags | HAVE |
| `-X`, `--no-data-tracks` | Skip data tracks instead of ripping them to raw binaries | NO: your default is kept; a data track is copied to its `.bin`, and our report records its CRC32 and sector-EDC verdict as fields of its own (`rip_report.py`, the data-track fields) | HAVE |
| `-b`, `--bitrate` | Bitrate of lossy files in kbps (default: 256) | NO: lossy files are derived from the FLAC master by our own transcoder | HAVE |
| `-L`, `--log-scheme` | Log file name scheme (default: {album}{if #totaldiscs# > #1# CD\|disc\|}) | NO: your default names are kept; the album folder comes from -D (§1) | HAVE |
| `-M`, `--cue-scheme` | CUE file name scheme (default: {album}{if #totaldiscs# > #1# CD\|disc\|}) | NO: your default names are kept; the album folder comes from -D (§1) | HAVE |
| `-J`, `--cue-only` | Write only the CUE sheet, to the output folder; rip nothing | NO: we never ask for a cue without a rip | HAVE |
| `-R`, `--release` | MusicBrainz release: 1-based index or ID string | NO: our MusicBrainz lookup chooses the release, and its tags reach you with -a and -t under -N | HAVE |
| `-C`, `--cover` | Cover art: title=path (or N=path per-track, repeatable) | NO: we fetch the cover from the Cover Art Archive and embed it ourselves after the rip, and send `-G` so you embed none (`adapters/cyanrip_backend.py`, the `-G` comment) | HAVE |
| `-A`, `--no-accurip` | Disable AccurateRip database query and validation | NO: AccurateRip is the verification we read | HAVE |
| `-B`, `--no-acoustid` | Disable AcoustID fingerprinting | NO: fingerprinting stays on the machine, and a submission needs `--acoustid-key`, which we never send (`cyanrip@fb28088:src/acoustid.c:168-169`) | HAVE |
| `--acoustid-key` | AcoustID user API key, to submit fingerprints of verified rips; or set CYANRIP_ACOUSTID_KEY, which keeps the key out of the process list | NO: we submit nothing to AcoustID | HAVE |
| `-m`, `--cover-size` | Cover art max size: 250, 500, 1200, or -1 for original (default: -1) | NO: under -N and -U you fetch no cover art | HAVE |
| `-Q`, `--eject` | Eject tray once successfully done | NO: the app ejects after it has read the results | HAVE |
| `-f`, `--find-offset` | Find drive offset (requires a disc with an AccurateRip entry) | NO: not in a rip; our acceptance script's section O runs cyanrip -N -f against the reference drive's +667 | HAVE |

## 2. Probe-path flags, which is a separate call and a separate risk

| flag | why it is separate | the lesson attached to it |
|---|---|---|
| `--version` | a probe, not a rip. Does not pass the rip chokepoint | **this is where the `-V` blocker lived.** Their table said `-v`/`--version` with no `-V` for a full round while every probe we shipped sent `-V`; a rejected flag exits non-zero, and every probe here reads non-zero as *"the tool is not installed"* |
| `--verify-log` | asks the ripper to verify **its own** log with its own checksum | the one verdict in our report that is not ours, which is the entire reason it exists |

**A probe invocation and a rip invocation are different contracts**, and the
merged table must say which each flag belongs to. It does, since round 35 (§4,
NEED 3).

## 1a. Measured limits — our own half, black-box (S-9)

**This section is GENERATED.** Run `python scripts/probe_argv_surface.py`
and paste; never hand-edit. S-9 asks each side to establish its limits by
probing its own surface, and a hand-transcribed range is a claim about
behaviour nobody ran — which is what the type/range columns in §1 still are.

It found six unvalidated values reaching the argv on first run: `-r -1`,
`-r 2147483648`, `-S 999`, `-S 2147483648`, `-s 2147483648` and `-Z 1000`.
Every one was outside the range the Settings dialog enforces, and every one
was reachable because **the range was checked at the Settings boundary and
nowhere else** — so a hand-edited `config.toml` sent it straight to a C
program. Now refused at the argv chokepoint, with the flag, the value and
the acceptable range named in the message (S-12 `usable`, not `generic`).

<!-- GENERATED by scripts/probe_argv_surface.py — do not hand-edit. -->

### Measured outbound behaviour (black-box, our own surface)

Each row is one probe of `_build_rip_argv`: one parameter changed against a
known-good baseline, and what actually reached the argv. `dropped` means the
call succeeded and the flag is **absent** — a silently ignored argument,
which is the outcome S-9 most wants written down.

| parameter | value | outcome | what happened |
|---|---|---|---|
| `max_retries` | `-1` | **raised** | RipError: refusing -r -1 (per-track retries): outside the accepted range 0..100. This is the same range the Settings dialog enforces; a value arriving from a hand-edited config, a previous disc, or a future caller that skips Settings is checked here too |
| `max_retries` | `0` | **dropped** | -r absent from argv |
| `max_retries` | `1` | **emitted** | -r 1 · chokepoint ok |
| `max_retries` | `5` | **emitted** | -r 5 · chokepoint ok |
| `max_retries` | `100` | **emitted** | -r 100 · chokepoint ok |
| `max_retries` | `10000` | **raised** | RipError: refusing -r 10000 (per-track retries): outside the accepted range 0..100. This is the same range the Settings dialog enforces; a value arriving from a hand-edited config, a previous disc, or a future caller that skips Settings is checked here too |
| `max_retries` | `2147483648` | **raised** | RipError: refusing -r 2147483648 (per-track retries): outside the accepted range 0..100. This is the same range the Settings dialog enforces; a value arriving from a hand-edited config, a previous disc, or a future caller that skips Settings is checked here too |
| `read_speed` | `-1` | **raised** | RipError: refusing read_speed=-1: a negative is not 'auto' (0 means drive maximum). Dropping the flag silently would hide a caller bug behind a default that looks deliberate |
| `read_speed` | `0` | **dropped** | -S absent from argv |
| `read_speed` | `1` | **emitted** | -S 1 · chokepoint ok |
| `read_speed` | `4` | **emitted** | -S 4 · chokepoint ok |
| `read_speed` | `48` | **emitted** | -S 48 · chokepoint ok |
| `read_speed` | `999` | **raised** | RipError: refusing -S 999 (fixed read speed): outside the accepted range 0..72. This is the same range the Settings dialog enforces; a value arriving from a hand-edited config, a previous disc, or a future caller that skips Settings is checked here too |
| `read_speed` | `2147483648` | **raised** | RipError: refusing -S 2147483648 (fixed read speed): outside the accepted range 0..72. This is the same range the Settings dialog enforces; a value arriving from a hand-edited config, a previous disc, or a future caller that skips Settings is checked here too |
| `secure_rerip_matches` | `-1` | **raised** | RipError: refusing secure_rerip_matches=-1: a negative is not 'auto' (0 is). Dropping the flag silently would hide a caller bug behind a default that looks deliberate |
| `secure_rerip_matches` | `0` | **dropped** | -Z absent from argv |
| `secure_rerip_matches` | `1` | **emitted** | -Z 1 · chokepoint ok |
| `secure_rerip_matches` | `2` | **emitted** | -Z 2 · chokepoint ok |
| `secure_rerip_matches` | `10` | **raised** | RipError: refusing to run cyanrip: -Z 10 can never converge with -r 5: -Z 10 is satisfied only when 11 reads are identical (the latest read matching 10 earlier ones), and cyanrip stops re-reading a track after 5 whole-track reads (cyanrip_main.c:997-1012 at faec4a8). Every such track would be left unverified after the full 5 reads, whatever the disc is like. Raise Max retries above 10, or lower the secure re-read |
| `secure_rerip_matches` | `1000` | **raised** | RipError: refusing -Z 1000 (secure re-read matches): outside the accepted range 0..10. This is the same range the Settings dialog enforces; a value arriving from a hand-edited config, a previous disc, or a future caller that skips Settings is checked here too |
| `read_offset_override` | `-2000` | **emitted** | -s -2000 · chokepoint ok |
| `read_offset_override` | `-667` | **emitted** | -s -667 · chokepoint ok |
| `read_offset_override` | `0` | **emitted** | -s 0 · chokepoint ok |
| `read_offset_override` | `667` | **emitted** | -s 667 · chokepoint ok |
| `read_offset_override` | `5000` | **emitted** | -s 5000 · chokepoint ok |
| `read_offset_override` | `2147483648` | **raised** | RipError: refusing -s 2147483648 (read offset correction): outside the accepted range -5000..5000. This is the same range the Settings dialog enforces; a value arriving from a hand-edited config, a previous disc, or a future caller that skips Settings is checked here too |
| `album_title` | `'A: colon, unescaped'` | **emitted** | round-tripped through 'album=A\\: colon, unescaped' |
| `album_title` | `'trailing backslash \\'` | **emitted** | round-tripped through 'album=trailing backslash \\\\' |
| `album_title` | `'A=equals, unescaped'` | **emitted** | round-tripped through 'album=A\\=equals, unescaped' |
| `album_title` | `':'` | **emitted** | round-tripped through 'album=\\:' |
| `album_title` | `'='` | **emitted** | round-tripped through 'album=\\=' |
| `album_title` | `'::'` | **emitted** | round-tripped through 'album=\\:\\:' |
| `album_title` | `'=='` | **emitted** | round-tripped through 'album=\\=\\=' |
| `album_title` | `'a:=b'` | **emitted** | round-tripped through 'album=a\\:\\=b' |
| `album_artist` | `'B: colon, unescaped'` | **emitted** | round-tripped through 'album=Probe Album:album_artist=B\\: colon, unescaped' |
| `track_title` | `'T: colon, unescaped'` | **emitted** | round-tripped through '1=title=T\\: colon, unescaped' |
| `track_title` | `':'` | **emitted** | round-tripped through '1=title=\\:' |
| `track_isrc` | `'IS:RC'` | **emitted** | round-tripped through '1=title=T:isrc=IS\\:RC' |

**38 probes: 25 emitted, 3 dropped, 10 raised.**

**Range axis — 26 probes. Silently-dropped non-zero values (findings): 0** — none. Every value a caller set either reached the argv or was refused.

**Shape axis — 12 probes, 12 round-tripped intact, 0 mangled, 0 wrongly refused. Findings: 0** — none. Every structurally awkward value came back out of the blob byte-for-byte, and none was refused for being awkward.

*Two axes with opposite expectations: on the range axis a refusal is the desired outcome, on the shape axis it is a defect. Reported separately because one total cannot mean both.*

**Chokepoint refusals across every probe: 0** — none, so no probe value can smuggle an argv past the `-N` guard.

## 2a. Return-path artifacts — the ripper's OUTPUT is contract surface too

**Added round 7 lap 29, and the reason it was missing is the finding.** This table
had an outbound half and no inbound half, so the `.cue` the ripper writes — which
we ship to the user unread — was governed by nothing. A rip on pin `9048082` lost
**9 of its 14 ISRCs** and nothing noticed, because nothing here looked.

Every row is `verified` (a test asserts it) or `documented-untested`, per S-11.

| artifact / field | type | what it must satisfy | how it is checked | status | **PP** | **CR** |
|---|---|---|---|---|---|---|
| `.cue` → `ISRC` per track | `str`, 12 chars `[A-Z0-9]` | **every ISRC we sent must come back** on its track. We send N, the log records N, the cue must carry N | `cue_validate.validate_cue` ISRC round-trip; `tests/test_cue_validate.py` | verified | HAVE | HAVE — fixed `e7f6a97`, regression test in `sc_cue_isrc` |
| `.cue` → `INDEX 00` presence | marker | present iff the log's per-track `Pregap length` is non-zero; **track 1 exempt** (its lead-in gap cannot append to a previous track) | same validator, pregap agreement | verified | HAVE | HAVE |
| `.cue` → `INDEX 00` value | `MM:SS:FF` | an offset **within its own `FILE`**, not an absolute disc position. Resolve against that file's start LSN before comparing — a naive absolute comparison reports 8 false mismatches of 9 | lap-29 §A, checked on all 9 markers | verified | HAVE | HAVE |
| `.cue` → `TITLE` / `PERFORMER` | `str`, arbitrary Unicode | must be the **real** metadata, compared **character for character** against the text we sent — which catches substitution, truncation and any other mangling with one assertion. Should carry a real colon from beta.6 + app 0.6.4b13 on; **unconfirmed until a rig rip** | title-fidelity check, tri-state; `FILE` lines deliberately exempt | verified | HAVE | HAVE |
| `.cue` → track numbering | `int` | contiguous from 1, every track has `INDEX 01`, count matches the disc | structural sanity check | verified | HAVE | HAVE on a whole-disc rip in which every track finishes, with no `-X` and no `-p N=track` past track 1: one `TRACK` per track, numbered as the TOC numbers it from libcdio's first track (`cyanrip@1280aa4:src/cyanrip_main.c:626`, `:642`), each with its `INDEX 01`, and a hidden track split off by `-p 1=track` written as track 1's `INDEX 00`, never as a track 0 (`sc_pregap`). Not otherwise: `-l` writes only the tracks it names (`-l 1,3` gives `TRACK 01` and `TRACK 03`); a track that does not finish gets no `TRACK` (`:2623-2628`); `-p N=track` past track 1 adds a track and numbers the rest up (`:2980`, `:2993`), four on a three-track image; and under `-X` a data track keeps its `TRACK`, with a `FILE` naming a `.bin` that is not written (`:1872-1891`). Measured on a build of `.35`'s source, on `pregap.cue` and `mixed.cue` |
| `.log` → `album:` field | `str` | same U+2236 issue as the cue's `TITLE` | — | documented-untested | read, not compared: our parser reads `Album:` (`parsers/cyanrip_log.py` `_ALBUM`); nothing of ours compares it with the album we sent (TASKS R228) | HAVE: `Album:` prints the `album` tag (`cyanrip@1280aa4:src/cyanrip_log.c:1385`), which is `-a`'s value after FFmpeg's unescape, so `album=A\: B` prints `Album:          A: B`; without `-a`, MusicBrainz's, CD-TEXT's, or `Unknown disc` with four characters of an id where one is known (`src/cyanrip_main.c:4133-4187`, `:4250-4264`). Nothing is substituted, so a U+2236 sent prints as U+2236; a line break, or a control character other than a tab, prints as `<U+XXXX>` (`src/log_escape.c`). Measured on a build of `.35`'s source; `sc_cdtext` holds the `-a` and CD-TEXT values, and no test holds the colon |
| `.log` → its own FUN512 checksum | `str` | `--verify-log` exits 0 with *"checksum valid"* on an unmodified log | `rip_audit`, every rip | verified | HAVE | HAVE |

**Why `FILE` lines are exempt from the colon check, and why that exemption is
load-bearing.** `FILE` names a real path on disk, and the substitute character is
genuinely *in* that filename. "Repairing" it there would name a file that does not
exist. A validator that flagged it would be worse than none, because the false
positive teaches people to ignore the true ones.

## 3. EXPECT — behaviours we rely on that are not flags

| we expect | if it changes |
|---|---|
| the version banner carries `platterpus-fork` in its parenthetical | our fork/stock/**not-determined** classification collapses to not-determined for every rip |
| a `-dirty` marker when built from a dirty tree | a build tag names a commit, not what was built — round 6 shipped two golden references whose banners named commits three behind the pin |
| durations as `MM:SS.FF` in CD frames | we parse them as frames. This shape changed **upstream** and we misattributed it to the fork for a round |
| per-track paranoia counters sum to the disc totals **without `-Z`** | under `-Z` the per-track figure is the *last pass* and the disc total is *every* pass, so a consumer rendering the disc tally as a count of distinct events over-reports by the re-read factor |
| fatal messages match their published format strings | we build the matcher from those strings rather than a hand-kept list, precisely so this expectation is mechanical |
| exit codes are meaningful and documented | we record them tri-state; `null` for a child never reaped is a real answer and must never be written `0` |

## 4. NEED — blocking

1. **ANSWERED in round 44, and kept as the record of the ask:** `PROVIDER-CONTRACT.json`, from `.37`, gives each option's argument type and range (our round 44 lap 3 S15). **Types and argument shapes in their published table.** Their §P1 gives flags
   and spellings. It does not give argument *types*, so a flag whose argument
   changed from an int to a string would pass our agreement test silently. We
   cannot close the type half of the contract without this.
2. **A statement on the `-a` blob.** We hand the entire tag set as **one
   colon-delimited argument** carrying user-edited and MusicBrainz-sourced text.
   We sanitise it outbound; we do not know what they do with it inbound, and a
   value that survives our check and breaks theirs is the exact gap the
   double-check rule exists for.
3. **ANSWERED in round 35, and kept as the record of the ask:** which of
   their flags are rip-path and which are probe-path, so §2's distinction can
   be mechanical rather than ours to infer. §1 rows the rip path's, §2 the
   probes', and §1b every other flag cyanrip accepts.
4. **ANSWERED in round 7 lap 31, and kept as the record of the ask:** `\:`
   escapes a colon in both flags (§7, *Answers to §4.4*), and Platterpus sends it.
   The U+2236 substitution described below ended then; what still reads the
   substitute is a safety net that repairs any tag carrying it
   (`platterpus@bd508bf1:src/platterpus/adapters/cyanrip_backend.py:825-835`).

   **An escape mechanism in the `-a` / `-t` grammar — or a written statement that
   there is none.** Both flags are `key=value` pairs joined by `:`, and there is
   no documented way to express a value that *contains* a colon. Album and track
   titles contain them constantly; the reference disc is literally *"Every Breath
   You Take: The Classics"*.

   We work around it by substituting **U+2236 RATIO** (`∶`), which is visually
   identical and does not break their parser, then repairing it afterwards — but
   only in the two artifacts we own (the FLAC tags, via `metaflac`; and our
   EAC-style log). **Their cue and their log keep the substitute**, so a user
   importing that cue sees a ratio character in their album title.

   This is the oldest live defect at this seam and neither side had written it
   down. Three things are needed and all three are cheap: the escape syntax, a
   row in their contract stating what the parser does with a literal colon
   *today* (split / error / last-wins — **we have never sent one, so we do not
   know, and S-9 says we do not probe their binary to find out**), and until
   then, the limitation recorded rather than passed around as folklore.

## 5. WANT — non-blocking

1. **ANSWERED in round 44, and kept as the record of the ask:** `PROVIDER-CONTRACT.json`, beside the Markdown from `.37`. **A machine-readable form of their table** (JSON or TSV beside the Markdown).
   We currently parse their Markdown, which is a contract we did not agree to.
2. **ANSWERED in §1's cyanrip column, and kept as the record of the ask:**
   confirmation of `-F` and the `-I`/`-J` exclusion, both in our builder and
   our hand-written contract with no recorded *reason*. `-F` is cyanrip's track
   naming scheme, and cyanrip refuses `-I` with `-J` (§7, *Interactions*).
3. **ANSWERED in round 35, and kept as the record of the ask:** their view on
   the 41-versus-18 gap — for each flag we do not send, whether we are declining
   it, cannot use it, or have not noticed it. §1b records which, `NO: <reason>`
   for each; `-X`, `-C` and `-B`, the last three, were filled in round 41.

## 6. What we owe next

- Extend `scripts/emit_dependency_contract.py` to emit the **type**, **range** and
  **path** (rip vs probe) columns from the builder's own signatures and range
  checks, so §1 and §2 stop being hand-transcribed.
- Build the merge into `docs/seam-commands.md`, with a status from **each** side
  per row, so a `we-send` / `they-accept` disagreement is a visible row rather
  than a broken release.
- Propose it in the round-8 outbound alongside `docs/seam-rules.md`.

---

## 7. cyanrip's half — MEASURED, black-box, on our own binary (S-9)

**This section is GENERATED** by `tools/probe-argv-surface.py --markdown` and is
a CI gate in `--gate` mode (`meson test -C build 'Argv surface probe'`), so a
value that starts vanishing without a refusal fails the build rather than
waiting for a round. Never hand-edit it.

Method: `-I` on a disc image, so this probes argument handling and not the
drive, and `-N -A -U` keep it off the network. Each row is one invocation of
the real binary. **`ignored` means exit 0 and the value gone** — the outcome
S-9 most wants recorded, and there are none.

### What it found in us

- **`-s` was unbounded and reached undefined behaviour.** The option table took
  the full int32 range; UBSAN reports three distinct UB sites on `INT32_MIN` —
  a negation in `cyanrip_run()`, the `abs()` in the `Offset:` log line (which
  printed `Offset:  --2147483648 samples`, a doubled sign in a contract line),
  and `offset*4` in `setup_track_lsn()`. **Now bounded to ±1048576 samples**
  (~23.8 s, three orders of magnitude past any real drive), refused by genopt
  with the flag, the value and the range named. Regression test in `sc_cli`.
- **Two bugs in the probe itself**, found by disbelieving its own output: it
  called `-s 0` silently-ignored because the header prints a sign and the
  comparison was textual, and it called `-J` alone refused-by-`-I` because the
  interaction probes inherited `-I` from the base invocation. Same shape as the
  false alarm you hit resolving `INDEX 00` against absolute LSNs.

### What it did NOT find, and why that is the more useful half

**`-t` without its `=` published adjacent process memory, and this probe walked
straight past it for a whole round.** You found it by reading the source (lap 31
J3), not us by running the binary — so S-9's "limits are established by running
the binary" bought nothing here, and it is worth being precise about why rather
than filing it as a win for source review.

Every `-t` value in the grid above was **well-formed**: `1=title=x`,
`1=title=a:b`, `0=title=x`, `99=title=x`. The grid varied the *track number* and
the *value*, and never once varied the **shape**. The defect lived in the shape.
A probe that only feeds well-formed arguments measures how the happy path
handles bad data, which is not the same thing and reads identically in a summary
— "82 probes, 0 silently ignored" was true, and the interesting input was not
among the 82.

So we added the missing axis — separator absent, doubled, empty on either side,
trailing — to **every** argument with internal structure (`-t`, `-a`, `-p`,
`-c`, `-C`), not just to the one you reported. The grid went 82 probes → 111.

### What the new axis found on its first run: four segfaults

**`-c /`, `-c //`, `-p =` and `-p ==` killed cyanrip with SIGSEGV.** Exit 139,
and **not one line of output** — the undiagnosable non-zero exit our shared
rules call the one failure a consumer cannot explain to a user. ASAN puts it at
`cyanrip_main.c:1575`:

```
ERROR: AddressSanitizer: SEGV on unknown address 0x000000000000
    #0 __GI_____strtol_l_internal ../stdlib/strtol_l.c:304
    #3 cyanrip_run ../src/cyanrip_main.c:1575
```

An argument consisting only of its own separator tokenises to **no token at
all**, so `av_strtok()` returns `NULL` and `strtol()` dereferences it. The
second `av_strtok()` in both functions was always `NULL`-checked; the first
never was, because a non-empty string was assumed to yield at least one token.
Both fixed, each revert-proved on its own, and `'/'`, `'//'`, `'='`, `'=='` are
rows in §7 now.

Three things worth carrying across the seam, because none of them is about `-t`:

- **Our own gate graded a segfault as a clean refusal.** `probe()` mapped every
  non-zero exit to `refused`, and Python reports signal death as a *negative*
  returncode, so `-11` was filed as a successful refusal and the gate printed
  `0 silently ignored` and exited **0** while the binary was crashing. Measured,
  not inferred: with the guard removed and the pre-lap-32 gate restored, it
  still exits 0. `crashed` is now its own outcome class, checked first so it
  cannot be masked, and a non-zero exit with no message is now a gate failure
  in its own right. **If your probe classifies by exit code, check the sign.**
- **A summary that counts only the failure mode you thought of reads as
  all-clear.** `82 probes, 0 silently ignored` was true and complete about
  silent-ignores, and said nothing about crashes because nothing looked.
- **Neither sanitizer covers the `-t` class**, so a green ASAN/UBSAN run is not
  evidence there. argv and environ strings share the initial stack block, so an
  overread out of one and into the next crosses no redzone either tool
  maintains. Confirmed by running the pre-fix binary under both: it leaked the
  environment variable into the FLAC tags and exited 0, silently, with no
  sanitizer diagnostic. The crashes above *are* caught by ASAN — the two
  classes differ, and "we run sanitizers" covers one and not the other.

### Answers to §4.4 and your Q3/Q4 — **an escape exists and always has**

`-a` and `-t` are split by `av_dict_parse_string(dict, str, "=", ":", 0)`,
which is **FFmpeg's** parser, and it implements a backslash escape. Measured,
all four on the real binary:

| input | result | exit |
|---|---|---|
| `-a 'album=A: B'` | `album=A` — **splits, and the fragment with no `=` is silently discarded** | 0 |
| `-a 'album=A\: B'` | `album=A: B` | 0 |
| `-a 'album=A\=B'` | `album=A=B` | 0 |
| `-a 'album=A\\B'` | `album=A\B` | 0 |
| `-t '1=title=A\: B'` | `title=A: B` — same grammar | 0 |

**So `\:` is the escape, it works in both flags, and your U+2236 substitution is
not needed.** Verified end to end: `-a 'album=Every Breath You Take\: The
Classics'` produces `TITLE "Every Breath You Take: The Classics"` in the cue.

This was never documented — by upstream or by us — which is why it was folklore
on both sides. It is now in `PROVIDER-CONTRACT.md`. **Ask (C-1) is answered by
measurement rather than by new work; ask (C-3) is answered above: split, tail
dropped, no message, exit 0.** That last is an S-12 **`absent`** grade and we
are recording it as a defect row of ours, not as documented behaviour.

Single and double quotes do **not** work as delimiters and produce garbage
rather than an error — also an `absent` row.

<!-- BEGIN GENERATED probe-argv-surface -->

*Generated by `tools/probe-argv-surface.py --markdown` from `cyanrip 0.9.4-rc3+platterpus.38 (platterpus-fork-gd9c16aa)`. Do not hand-edit; `--check` verifies it.*

### Measured argument behaviour (black-box, our own binary)

| flag | meaning | value | outcome | exit | message / observed |
|---|---|---|---|---|---|
| `-s` | read offset, samples | `-2147483648` | **refused** | 64 | -s: -2147483648 is outside -1048576 to 1048576. See cyanrip --help. |
| `-s` | read offset, samples | `-5000` | **accepted** | 0 | -5000 |
| `-s` | read offset, samples | `-667` | **accepted** | 0 | -667 |
| `-s` | read offset, samples | `0` | **accepted** | 0 | +0 |
| `-s` | read offset, samples | `667` | **accepted** | 0 | +667 |
| `-s` | read offset, samples | `5000` | **accepted** | 0 | +5000 |
| `-s` | read offset, samples | `2147483647` | **refused** | 64 | -s: 2147483647 is outside -1048576 to 1048576. See cyanrip --help. |
| `-r` | frame/rip retries | `-1` | **refused** | 64 | -r: -1 is outside 0 to 2147483647. See cyanrip --help. |
| `-r` | frame/rip retries | `0` | **accepted** | 0 | 0 |
| `-r` | frame/rip retries | `1` | **accepted** | 0 | 1 |
| `-r` | frame/rip retries | `10` | **accepted** | 0 | 10 |
| `-r` | frame/rip retries | `2147483647` | **accepted** | 0 | 2147483647 |
| `-r` | frame/rip retries | `2147483648` | **refused** | 64 | -r: 2147483648 is outside 0 to 2147483647. See cyanrip --help. |
| `-Z` | repeat rips until N matches | `-1` | **refused** | 64 | -Z: -1 is outside 0 to 2147483647. See cyanrip --help. |
| `-Z` | repeat rips until N matches | `0` | **unobservable** | 0 | (no header field exposes this) |
| `-Z` | repeat rips until N matches | `1` | **unobservable** | 0 | (no header field exposes this) |
| `-Z` | repeat rips until N matches | `2` | **unobservable** | 0 | (no header field exposes this) |
| `-Z` | repeat rips until N matches | `10` | **refused** | 64 | -Z 10 can never converge with -r 10: it needs 11 reads to agree, and -r 10 never allows that many. Use -r 11 or more! |
| `-Z` | repeat rips until N matches | `2147483647` | **refused** | 64 | -Z 2147483647 can never converge with -r 10: it needs 2147483648 reads to agree, more than any -r allows. Use a smaller -Z! |
| `-S` | drive speed multiplier | `-1` | **refused** | 64 | -S: -1 is outside 0 to 2147483647. See cyanrip --help. |
| `-S` | drive speed multiplier | `0` | **accepted** | 0 | default (drive not asked whether it can change speed) |
| `-S` | drive speed multiplier | `1` | **accepted** | 0 | default (disc image, 1x not applied) |
| `-S` | drive speed multiplier | `48` | **accepted** | 0 | default (disc image, 48x not applied) |
| `-S` | drive speed multiplier | `2147483647` | **accepted** | 0 | default (disc image, 2147483647x not applied) |
| `--stall-secs` | stall threshold, seconds | `-1` | **refused** | 64 | --stall-secs: -1 is outside 0 to 2147483647. See cyanrip --help. |
| `--stall-secs` | stall threshold, seconds | `0` | **unobservable** | 0 | (no header field exposes this) |
| `--stall-secs` | stall threshold, seconds | `1` | **unobservable** | 0 | (no header field exposes this) |
| `--stall-secs` | stall threshold, seconds | `10` | **unobservable** | 0 | (no header field exposes this) |
| `--stall-secs` | stall threshold, seconds | `2147483647` | **unobservable** | 0 | (no header field exposes this) |
| `-P` | paranoia level | `-1` | **refused** | 64 | -P: -1 is outside 0 to 3. See cyanrip --help. |
| `-P` | paranoia level | `0` | **accepted** | 0 | none |
| `-P` | paranoia level | `1` | **accepted** | 0 | 1 |
| `-P` | paranoia level | `3` | **accepted** | 0 | max |
| `-P` | paranoia level | `4` | **refused** | 64 | -P: 4 is outside 0 to 3. See cyanrip --help. |
| `-P` | paranoia level | `999` | **refused** | 64 | -P: 999 is outside 0 to 3. See cyanrip --help. |
| `-P` | paranoia level | `4294967296` | **refused** | 64 | -P: 4294967296 is outside 0 to 3. See cyanrip --help. |
| `-P` | paranoia level | `4294967297` | **refused** | 64 | -P: 4294967297 is outside 0 to 3. See cyanrip --help. |
| `-m` | cover art max size | `-2` | **refused** | 64 | -m: -2 is outside -1 to 1200. See cyanrip --help. |
| `-m` | cover art max size | `-1` | **unobservable** | 0 | (no header field exposes this) |
| `-m` | cover art max size | `250` | **unobservable** | 0 | (no header field exposes this) |
| `-m` | cover art max size | `500` | **unobservable** | 0 | (no header field exposes this) |
| `-m` | cover art max size | `1200` | **unobservable** | 0 | (no header field exposes this) |
| `-m` | cover art max size | `999` | **refused** | 64 | Invalid max coverart size 999 (must be 250, 500, 1200 or -1) |
| `-b` | lossy bitrate, kbps | `-1` | **refused** | 64 | -b: -1 is outside 0 to 10000. See cyanrip --help. |
| `-b` | lossy bitrate, kbps | `0` | **unobservable** | 0 | (no header field exposes this) |
| `-b` | lossy bitrate, kbps | `1` | **unobservable** | 0 | (no header field exposes this) |
| `-b` | lossy bitrate, kbps | `256` | **unobservable** | 0 | (no header field exposes this) |
| `-b` | lossy bitrate, kbps | `100000` | **refused** | 64 | -b: 100000 is outside 0 to 10000. See cyanrip --help. |
| `-l` | track list | `0` | **refused** | 64 | Invalid rip index 0, list has 2 tracks! |
| `-l` | track list | `1` | **unobservable** | 0 | (no header field exposes this) |
| `-l` | track list | `2` | **unobservable** | 0 | (no header field exposes this) |
| `-l` | track list | `3` | **refused** | 64 | Invalid rip index 3, list has 2 tracks! |
| `-l` | track list | `99` | **refused** | 64 | Invalid rip index 99, list has 2 tracks! |
| `-c` | disc/totaldiscs | `'0/0'` | **refused** | 64 | Invalid discnumber 0 |
| `-c` | disc/totaldiscs | `'1/1'` | **accepted** | 0 | 1 |
| `-c` | disc/totaldiscs | `'2/1'` | **refused** | 64 | discnumber 2 is larger than totaldiscs 1 |
| `-c` | disc/totaldiscs | `'1/2'` | **accepted** | 0 | 1 |
| `-c` | disc/totaldiscs | `'2147483647/2147483647'` | **accepted** | 0 | 2147483647 |
| `-c` | disc/totaldiscs | `'2147483648/2147483648'` | **refused** | 64 | Invalid discnumber 2147483648 |
| `-c` | disc/totaldiscs | `'1/2147483648'` | **refused** | 64 | Invalid totaldiscs 2147483648 |
| `-c` | disc/totaldiscs | `'4294967297/4294967297'` | **refused** | 64 | Invalid discnumber 4294967297 |
| `-c` | disc/totaldiscs | `'1/4294967298'` | **refused** | 64 | Invalid totaldiscs 4294967298 |
| `-c` | disc/totaldiscs | `'1'` | **accepted** | 0 | 1 |
| `-c` | disc/totaldiscs | `'1/'` | **accepted** | 0 | 1 |
| `-c` | disc/totaldiscs | `'/2'` | **refused** | 64 | Missing discnumber |
| `-c` | disc/totaldiscs | `'1//2'` | **accepted** | 0 | 1 |
| `-c` | disc/totaldiscs | `'/'` | **refused** | 64 | Missing discnumber |
| `-c` | disc/totaldiscs | `'//'` | **refused** | 64 | Missing discnumber |
| `-d` | disc image or drive | `'basic.cue'` | **unobservable** | 0 | (no header field exposes this) |
| `-d` | disc image or drive | `'basic.bin'` | **unobservable** | 0 | (no header field exposes this) |
| `-d` | disc image or drive | `'/nonexistent'` | **refused** | 74 | open(2) of /nonexistent: No such file or directory |
| `-d` | disc image or drive | `'/nonexistent.toc'` | **refused** | 74 | open(2) of /nonexistent.toc: No such file or directory |
| `-d` | disc image or drive | `'/nonexistent.nrg'` | **refused** | 74 | open(2) of /nonexistent.nrg: No such file or directory |
| `--consumer` | consumer tag | `''` | **accepted** | 0 | (reported |
| `--consumer` | consumer tag | `'x'` | **accepted** | 0 | x |
| `--consumer` | consumer tag | `'platterpus/0.6.4b12'` | **accepted** | 0 | platterpus/0.6.4b12 |
| `--consumer` | consumer tag | `'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'` | **accepted** | 0 | aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa |
| `-a` | album metadata blob | `''` | **unobservable** | 0 | (no header field exposes this) |
| `-a` | album metadata blob | `'album=x'` | **unobservable** | 0 | (no header field exposes this) |
| `-a` | album metadata blob | `'album=a:b'` | **unobservable** | 0 | (no header field exposes this) |
| `-a` | album metadata blob | `'album=zzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzz'` | **unobservable** | 0 | (no header field exposes this) |
| `-a` | album metadata blob | `'album'` | **unobservable** | 0 | (no header field exposes this) |
| `-a` | album metadata blob | `'=x'` | **refused** | 64 | Error reading album tags: Invalid argument |
| `-a` | album metadata blob | `'album='` | **refused** | 64 | Error reading album tags: Invalid argument |
| `-a` | album metadata blob | `'a=b:'` | **unobservable** | 0 | (no header field exposes this) |
| `-a` | album metadata blob | `'a=b::c=d'` | **unobservable** | 0 | (no header field exposes this) |
| `-a` | album metadata blob | `'a==b'` | **unobservable** | 0 | (no header field exposes this) |
| `-a` | album metadata blob | `'album=x\\'` | **unobservable** | 0 | (no header field exposes this) |
| `-t` | track metadata | `'1=title=x'` | **unobservable** | 0 | (no header field exposes this) |
| `-t` | track metadata | `'1=title=a:b'` | **unobservable** | 0 | (no header field exposes this) |
| `-t` | track metadata | `'0=title=x'` | **refused** | 64 | Invalid track number 0, list has 2 tracks! |
| `-t` | track metadata | `'2=title=x'` | **unobservable** | 0 | (no header field exposes this) |
| `-t` | track metadata | `'3=title=x'` | **refused** | 64 | Invalid track number 3, list has 2 tracks! |
| `-t` | track metadata | `'99=title=x'` | **refused** | 64 | Invalid track number 99, list has 2 tracks! |
| `-t` | track metadata | `'4294967297=title=x'` | **refused** | 64 | Invalid track number 4294967297, list has 2 tracks! |
| `-t` | track metadata | `'1'` | **refused** | 64 | Missing "=" in track metadata "1" |
| `-t` | track metadata | `'99'` | **refused** | 64 | Invalid track number 99, list has 2 tracks! |
| `-t` | track metadata | `'1='` | **unobservable** | 0 | (no header field exposes this) |
| `-o` | output formats | `'flac'` | **unobservable** | 0 | (no header field exposes this) |
| `-o` | output formats | `''` | **refused** | 64 | -o: "" is not a format cyanrip writes; -o help lists them. See cyanrip --help. |
| `-o` | output formats | `'nosuchformat'` | **refused** | 64 | -o: "nosuchformat" is not a format cyanrip writes; -o help lists them. See cyanrip --help. |
| `-o` | output formats | `'flac,flac'` | **refused** | 64 | Duplicated format "flac" |
| `-T` | filename sanitation | `'simple'` | **unobservable** | 0 | (no header field exposes this) |
| `-T` | filename sanitation | `'os_simple'` | **unobservable** | 0 | (no header field exposes this) |
| `-T` | filename sanitation | `'unicode'` | **unobservable** | 0 | (no header field exposes this) |
| `-T` | filename sanitation | `'os_unicode'` | **unobservable** | 0 | (no header field exposes this) |
| `-T` | filename sanitation | `'bogus'` | **refused** | 64 | Invalid sanitation method bogus (simple, os_simple, unicode or os_unicode). See cyanrip --help. |
| `-p` | pregap action | `'1=default'` | **unobservable** | 0 | (no header field exposes this) |
| `-p` | pregap action | `'1=drop'` | **unobservable** | 0 | (no header field exposes this) |
| `-p` | pregap action | `'1=merge'` | **unobservable** | 0 | (no header field exposes this) |
| `-p` | pregap action | `'1=track'` | **unobservable** | 0 | (no header field exposes this) |
| `-p` | pregap action | `'1=bogus'` | **refused** | 64 | Invalid pregap action bogus (default, drop, merge or track). See cyanrip --help. |
| `-p` | pregap action | `'99=drop'` | **refused** | 64 | Invalid track number 99 for pregap, list has 2 tracks! |
| `-p` | pregap action | `'197=drop'` | **refused** | 64 | Invalid track number 197 for pregap, list has 2 tracks! |
| `-p` | pregap action | `'198=drop'` | **refused** | 64 | Invalid track idx for pregap: 198 |
| `-p` | pregap action | `'4294967297=drop'` | **refused** | 64 | Invalid track idx for pregap: 4294967297 |
| `-p` | pregap action | `'1'` | **refused** | 64 | Missing pregap action |
| `-p` | pregap action | `'=drop'` | **refused** | 64 | Invalid track idx for pregap: 0 |
| `-p` | pregap action | `'1='` | **refused** | 64 | Missing pregap action |
| `-p` | pregap action | `'1==drop'` | **unobservable** | 0 | (no header field exposes this) |
| `-p` | pregap action | `'1=drop='` | **unobservable** | 0 | (no header field exposes this) |
| `-p` | pregap action | `'='` | **refused** | 64 | Missing track idx for pregap |
| `-p` | pregap action | `'=='` | **refused** | 64 | Missing track idx for pregap |
| `-C` | cover art location | `'Front=/nonexistent.png'` | **refused** | 1 | Unable to open "/nonexistent.png": No such file or directory! |
| `-C` | cover art location | `'Front='` | **refused** | 1 | Unable to open "": No such file or directory! |
| `-C` | cover art location | `'=/nonexistent.png'` | **refused** | 1 | Unable to open "/nonexistent.png": No such file or directory! |
| `-C` | cover art location | `'Front'` | **refused** | 1 | Unable to open "Front": No such file or directory! |
| `-C` | cover art location | `'1='` | **refused** | 1 | Unable to open "": No such file or directory! |
| `-C` | cover art location | `'='` | **refused** | 1 | Unable to open "": No such file or directory! |
| `--diagnostics` | diagnostics record path | `'rec.json'` | **accepted** | 0 | record written |
| `--diagnostics` | diagnostics record path | `'/nonexistent/rec.json'` | **refused** | 64 | Couldn't open diagnostics path "/nonexistent/rec.json" for writing: No such file or directory! Nothing was read; name a writable path, or leave out --diagnostics. |
| `--diagnostics` | diagnostics record path | `''` | **refused** | 64 | Couldn't open diagnostics path "" for writing: No such file or directory! Nothing was read; name a writable path, or leave out --diagnostics. |
| `--diagnostics` | diagnostics record path | `'.'` | **refused** | 64 | Couldn't open diagnostics path "." for writing: Is a directory! Nothing was read; name a writable path, or leave out --diagnostics. |

### Interactions

| flags | meaning | outcome | exit | message |
|---|---|---|---|---|
| `-I -J` | info-only with cue-only | **refused** | 64 | -J (only generate a CUE sheet) cannot be used with -I (only print info)! |
| `-J` | cue-only alone | **unobservable** | 0 |  |
| `-E -W` | force deemphasis with no-deemphasis | **unobservable** | 0 |  |
| `--cache-probe` | cache probe on an image | **unobservable** | 0 |  |
| `-f` | find-offset on an image | **refused** | 1 | No track has an AccurateRip entry, so the offset cannot be found. |

**133 probes: 27 accepted, 42 unobservable, 64 refused, 0 exited 0 with no record and a line saying why, 0 silently ignored.**

<!-- END GENERATED probe-argv-surface -->

**Silently-ignored values: none.** Every value was seen to take effect, was refused with a message, or could not be observed, which is not the same as taking effect; the count of each is the generated line above.

**A `--diagnostics` record that opens and cannot be written**, a row the probe cannot generate on every platform, since the file it needs, `/dev/full`, is not on macOS. Measured on Linux at `.28`'s build with `--diagnostics /dev/full`: the rip completes and exits 0, and stderr carries `Couldn't write diagnostics path "/dev/full": No space left on device!`, the reason being the system's. Unlike a record that cannot be opened, which `.36` refuses before anything is read (above; our round 42 lap 1 S19, Platterpus's lap 2 S11), the exit code stays at 0 and the stderr line is what says the record was lost: our round 36 lap 14 S9 asked, and Platterpus's lap 15 S7 answered keep exit 0 and print the line.

| flag | value | outcome | exit | message |
|---|---|---|---|---|
| `--diagnostics` | `'/dev/full'` | **no record** | 0 | Couldn't write diagnostics path "/dev/full": No space left on device! |

### Exit codes, graded (S-12)

| grade | count | which |
|---|---|---|
| **usable** | most refusals | every range refusal names the flag, the value and the accepted range; every enum refusal names the invalid value. The message distinguishes, the code does not |
| **generic** | **the refusals that still exit `1`** | **a defect row of ours.** Until round 35 every refusal exited `1`. From `.25` an argument refused exits `64` and a failed disc or drive `74` (`PROVIDER-CONTRACT.md` P4), so a caller tells a bad `-s` from a missing device by code; `1` is left to every failure no class names, such as `-C`'s and `-f`'s above, told apart only by message, which S-12 then makes contract surface |
| **absent** | `-a`/`-t` colon split; `-E -W` together; quotes in `-a` | no code and no message. The colon case silently drops data, which is the worst of the three |

**Distinct exit codes were not proposed when this was written**, because the
numbers would become contract surface and that round was already carrying a cue
change. They shipped in `.25`, in round 35, and the `generic` row stands for `1`
alone, per S-12.

---
