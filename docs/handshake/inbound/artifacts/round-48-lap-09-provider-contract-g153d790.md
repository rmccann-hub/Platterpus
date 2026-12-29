# cyanrip provider contract

**Generated** by `tools/gen-provider-contract.py` from the source tree and the
built binary. Do not edit by hand -- regenerate. A hand-written contract goes
stale silently, which is the failure this file exists to prevent.

Build: `cyanrip 0.9.4-rc3+platterpus.42 (platterpus-fork-g153d790)`

That is the build that GENERATED this file, which is always the commit
*before* the one containing it -- a generated artifact cannot carry the hash
of a commit that adds it. `--check` normalises this field for exactly that
reason; everything else in the file is compared byte for byte. **It is the
weaker provenance handle**: a build tag names a commit, not what was built.
The source anchor below is content-derived, survives committing this file,
and is the one to recompute.

**Source anchor:** `sha256/16 = fa29dc91534d4f3e` over `src/*.c` and
`src/*.h`. **Every `file:line` below refers to exactly that source.** Line
numbers move between commits, so a citation without an anchor is not
checkable -- recompute this hash before quoting one back.

**Fork identifier:** `platterpus-fork`. This is `PROJECT_FORK_ID`, and it is
**the only reliable answer to "is this the fork?"** -- it appears in the
version banner, in the first line of every logfile, and as `cyanrip.fork_id`
in the `--diagnostics` record. **Match on it. Never match on the leading version
number**, which is upstream's string copied verbatim and which upstream can
mint identically; and never on the `-g<tag>` suffix, which names a commit
rather than a build. Derived here from the banner, so it cannot drift from
the binary.

This is the provider half of the seam. Platterpus generates the consumer half
(`docs/cyanrip-consumer-contract.md`) from its parser tables. Neither side
describes behaviour it does not have.

## P1 - Inputs: every command line flag

From the binary's own `--help`, so it cannot drift from what the build accepts.


### General options

| Short | Long | Meaning |
|---|---|---|
| `-h` | `--help` | Print this text |
| `-v` | `--version` | Print the version number (-V accepted as an alias) |

### Ripping options

| Short | Long | Meaning |
|---|---|---|
| `-d` | `--device` | Set device path (can be a TOC file) |
| `-s` | `--offset` | Drive read offset in samples (find it with -f; images need none) |
| `-r` | `--retries` | Maximum number of retries for frames and repeated rips (default: 10) |
| `-Z` | `--repeat-rips` | Rip tracks until checksums match N times (for damaged CDs) (default: 0) |
| `-S` | `--speed` | Set drive speed |
| none | `--stall-secs` | Report a frame read stalled this many seconds (0 disables) (default: 10) |
| none | `--cache-probe` | Measure the drive's cache first (-I to measure without ripping) |
| none | `--measure-accurate-stream` | Measure accurate stream first, by reading one span from several starts |
| none | `--consumer` | Name the calling program in the log, verbatim and unverified |
| none | `--diagnostics` | Write a machine-readable diagnostics record to this path (JSON) |
| none | `--prefer-disc-isrc` | Ignored since .35: the disc's ISRC is used where it is valid ISO 3901 |
| none | `--prefer-accuraterip-match` | At -Z's limit, keep the read AccurateRip matches with most confidence |
| none | `--reread-time-limit` | Seconds a -Z track's reads may take before none starts |
| none | `--reread-until-accuraterip` | Under -Z, read on until AccurateRip matches at this confidence |
| none | `--read-vendor-settings` | Read a Pioneer drive's settings into the --diagnostics record |
| none | `--no-progress` | Print no progress line while reading; every other line as before |
| none | `--read-c2` | Read each sector with its C2 error pointers, into --diagnostics |
| none | `--lock-tray` | Ask the drive to hold its tray shut until exit (see Tray lock:) |
| none | `--stop-disc-at-exit` | Ask the drive to stop the disc spinning as cyanrip exits |
| none | `--keep-every-read` | Save each distinct -Z read, the kept one too, as WAV here |
| none | `--stop-track-file` | Stop reading a track once this file holds its number |
| none | `--encoder-option` | Pass key=value to every encoder, in FFmpeg's names (repeatable) |
| `-p` | `--pregap` | Track pregap handling: N=default|drop|merge|track (repeatable) |
| `-P` | `--paranoia` | Paranoia level (0..max, or 'none'/'max') |
| `-O` | `--overread` | Enable overreading into lead-in and lead-out |
| `-H` | `--hdcd` | Enable HDCD decoding; a disc without HDCD comes out 6.02 dB quieter |
| `-E` | `--force-deemphasis` | Force CD deemphasis |
| `-W` | `--no-deemphasis` | Disable automatic CD deemphasis |
| `-K` | `--no-replaygain` | Disable ReplayGain tagging |
| `-X` | `--no-data-tracks` | Skip data tracks instead of ripping them to raw binaries |

### Output options

| Short | Long | Meaning |
|---|---|---|
| `-o` | `--outputs` | Comma separated list of output formats ('help' lists all) |
| `-b` | `--bitrate` | Bitrate of lossy files in kbps (default: 256) |
| `-D` | `--folder-scheme` | Directory naming scheme (default: {album}{if #releasecomment# > #0# (|releasecomment|)} [{format}]) |
| `-F` | `--track-scheme` | Track naming scheme (default: {if #totaldiscs# > #1#|disc|.}{track} - {title}) |
| `-L` | `--log-scheme` | Log file name scheme (default: {album}{if #totaldiscs# > #1# CD|disc|}) |
| `-M` | `--cue-scheme` | CUE file name scheme (default: {album}{if #totaldiscs# > #1# CD|disc|}) |
| `-l` | `--tracks` | Comma separated list of tracks to rip (default: all) |
| `-T` | `--sanitize` | Filename sanitation: simple, os_simple, unicode, os_unicode |
| none | `--overwrite-existing` | Overwrite files this rip would write that already exist |

### Metadata options

| Short | Long | Meaning |
|---|---|---|
| `-I` | `--info` | Only print CD and track info |
| `-J` | `--cue-only` | Write only the CUE sheet, to the output folder; rip nothing |
| `-a` | `--album-meta` | Album metadata, key=value:key=value |
| `-t` | `--track-meta` | Track metadata as N=key=value:key=value (repeatable) |
| `-R` | `--release` | MusicBrainz release: 1-based index or ID string |
| `-c` | `--disc` | Multi-disc tag: disc/totaldiscs |
| `-C` | `--cover` | Cover art: title=path (or N=path per-track, repeatable) |
| `-N` | `--no-musicbrainz` | Disable MusicBrainz lookup |
| `-A` | `--no-accurip` | Disable AccurateRip database query and validation |
| `-B` | `--no-acoustid` | Disable AcoustID fingerprinting |
| none | `--acoustid-key` | AcoustID user API key, to submit fingerprints of verified rips; or set CYANRIP_ACOUSTID_KEY, which keeps the key out of the process list |
| `-U` | `--no-coverart-db` | Disable Cover art DB query and retrieval |
| `-m` | `--cover-size` | Cover art max size: 250, 500, 1200, or -1 for original (default: -1) |
| `-G` | `--no-coverart-embed` | Disable embedding of cover art images |

### Misc. options

| Short | Long | Meaning |
|---|---|---|
| `-Q` | `--eject` | Eject tray once successfully done |
| `-f` | `--find-offset` | Find drive offset (requires a disc with an AccurateRip entry) |
| `-Y` | `--verify-log` | Verify a rip log's FUN512 checksum |

**58 flags total.** Notes that are not derivable from `--help`:

- `-O` is **overread**, not an options passthrough. Never repurpose it.
- `-v`, `-V` and `--version` all print the version banner and exit 0 **on
  this fork**. Across the stock line they are not interchangeable and there
  is no single spelling that works everywhere -- see P6.
- `-J` and `-I` are mutually exclusive; combining them exits 64, an argument refused.
- `-d` accepts a device path **or** a TOC/CUE/NRG image file.
- `-a`/`-t` values are `:`-separated; a literal colon must be escaped `\:`.
- Since `.37` (round 44 lap 3 S28): a value may follow `--name=` as well as
  its flag; single-letter switches may be grouped, `-NAI` as `-N -A -I`, and a
  letter that takes a value may not be; `--` ends the options, and any
  argument after it, or any not starting with `-`, is refused at 64.
- `-t N=` and `-l N` are 1-based and validated against the disc's real track
  count; out of range exits 64 with a message naming both numbers.
- Multiple `-o` formats produce **one logfile and one cue per format**.

**Units that are not obvious from the line itself:**

- `Total time:` and every `duration:` is **`MM:SS.FF`, where FF is CD frames
  (1/75 s, range 0-74)** - not centiseconds and not milliseconds. There is
  **no hours field** and minutes are **not** modulo 60: a 125-minute disc
  prints `125:00.00`. Real seconds are `mm*60 + ss + ff/75`. Reading `.26` as
  hundredths is wrong by up to 0.98 s. Upstream changed this shape from
  `HH:MM:SS.mmm` between 0.9.3 and 0.9.4-rc1 (upstream PR #130), so a
  consumer that has seen both must discriminate on the colon count: three
  fields is the legacy form, two is frames.
- `Pregap length:` is in **frames**, stated in the line. For **track 1** it
  counts from the start of the disc: the 150-frame lead-in, LSN -150..-1,
  plus any span from LSN 0 to the track's start, so an ordinary disc reads
  150 and a disc with two seconds before track 1 reads 300 (round 32). The
  `Gaps:` row and the cue sheet state the span alone.
- `Pregap search:`'s counts are those of a search that reads formatted Q
  (READ CD sub-channel selection `010b`), and its last clause is the
  stretch that search left undecided. Since `.38`, where that is one sector,
  the sector is read again as raw P-W (`001b`), and the track block prints
  `Pregap re-read:` directly below `Pregap search:`, with the reads sent,
  those whose Q failed its CRC and the frames placed at another sector,
  ending `decided it`, `left it undecided` or `ended by a read the drive
  refused`. Decided, `Pregap source:` reads `sub-channel (not signalled by
  TOC; formatted Q left LSN N undecided, a raw P-W re-read decided it)`,
  with the two-search clause after it where the second search disagreed,
  and `Pregap LSN:`, `Pregap length:`, the `Gaps:` row and the cue sheet
  give the length it decided. No raw read is sent for any other outcome.
- **Since `.40`, a sector whose every raw P-W read failed its CRC can still
  be decided**, and the lines say so apart: `Pregap re-read:` ends `decided
  it from N failed reads, each one bit from passing the CRC`, and `Pregap
  source:` has `raw P-W reads one bit from passing the CRC decided it`. N
  reads' Q each became, with one bit inverted, a frame that passes and
  carries that sector's own address; at most one bit can do that. At least
  three must agree on the track and none may disagree, or the sector stays
  undecided as before. The length is then what those corrected frames say,
  not what any frame said as read.
- **Since `.40` the search's undecided stretch is printed whatever the
  re-read came to**; `.38` and `.39` dropped it where the re-read decided,
  so a record with a `Pregap re-read:` can lack it there. And a `Pregap
  re-reads:` block follows `Pregap searches:` where any re-read ran, one row
  a track, ripped or not, each the track block's line word for word; before
  it a track not ripped had no record of its re-read.
- **Since `.41` a stretch of two to four undecided sectors is read again
  too**, where `.38` to `.40` read again only a single one. The re-read's
  lines, and the clause of `Pregap source:`, then give it as `LSN A to B`,
  and one sector as `LSN A`, as before. Where the raw reads decide some of
  it and not where the pregap starts, the re-read ends `left LSN C
  undecided`, or `left LSN C to D undecided`, and where that is one sector
  `Pregap LSN:`, `Pregap length:`, the `Gaps:` row and the cue sheet give
  the two lengths left. `Pregap search:` keeps the stretch as the search
  left it.
- `Sample peak level:` is a percentage of full scale **and** dBFS;
  `True peak level:` is dBFS only.
- Paranoia counters are **raw callback counts**, not rates or scores, and are
  only comparable between tracks of the same disc on the same drive.
- **Paranoia counter scope (A8).** A per-track `Paranoia status counts:`
  block covers **the final `-Z` pass for that track only**; the disc-level
  block is **cumulative across every pass the invocation performed**. They
  are therefore equal only at `-Z 0`, where there is exactly one pass -
  confirmed on real hardware by Platterpus (round 7: 22055/1600/54/468,
  summing exactly across 14 tracks). Under `-Z N` the per-track figures sum
  to **less** than the disc block by the reads the earlier passes did. A
  consumer cross-checking the two blocks must condition on `-Z`.
- **Paranoia counter denominator under `-l` (Q10).** The disc-level block
  counts only what **this invocation** read, not the whole disc. Under
  `-l 3,5` it covers tracks 3 and 5 and nothing else, and `Rip completed:`
  says `yes (2 of 14 tracks)`. The denominator is the invocation, never the
  TOC.
- **`Elapsed:` and `Extraction speed:` - what the interval covers.** Both
  are fork-only lines, so there is no upstream documentation to fall back
  on, and the interval is not derivable from the number. Read from the
  source rather than described: the clock starts at `cyanrip_main.c`'s
  `track_start_time`, **before** the `repeat_ripping:` label, and is read
  at the `end:` label. Therefore it **includes** the paranoia seek and any
  drive spin-up it triggers, the read, the filter graph, and sending PCM to
  the encoders including the flush signal; it **includes every `-Z` pass**,
  not only the final one; it **excludes** `cyanrip_finalize_encoding()`,
  which joins and muxes after the clock is read; and it **excludes any
  AccurateRip network request** - the only AccurateRip call inside the
  bracket is `crip_find_ar()`, a lookup in an already-populated table.
  Without `-Z`, `Extraction speed:` is the track's audio duration divided
  by that same `Elapsed:`. **Under `-Z` it is the kept read's alone**: the
  audio duration divided by the time of the one pass the files carry, from
  the `repeat_ripping:` label to the end of its frame loop, excluding the
  other passes and the encode, while `Elapsed:` stays the track's time;
  until round 36 it divided by `Elapsed:` there too, and five reads at
  about 7x read 1.4x. Either way it is **not** a drive-speed multiple and
  is not directly comparable to EAC's row of the same name, which brackets
  a different interval. Asked by Platterpus in round 8; the four
  sub-questions they posed are each answered above. **Its precision
  varies**: one decimal
  from 1x up, two decimals from 0.1x, three below that, so a slow read
  keeps two significant figures. Below 0.0005x it prints `0.000x`. Before
  round 30 it was one decimal throughout, and 0.033x printed `0.0x`.
- **`Track N read with no error reported.` / `read with errors.` - what
  decides the arm.** `read with errors.` when, **over the track's last
  read**, the drive reported an error or returned no data, **or** paranoia
  skipped (`SKIP` in that track's block, which the drive does not report),
  **or** `-Z` hit
  its repeat limit (`Secure re-read:  did NOT converge`), which no count
  records. So the per-track arm can say `with errors` beside `Ripping
  errors: 0`, for a track at the repeat limit. The last two count from
  round 30; before it, the first arm was printed over both. The first
  arm read `read successfully!` until round 36, which renamed it because
  it printed over tracks AccurateRip then rejected: it says only that
  no error was reported, and whether the audio is right is what
  AccurateRip reports. Logs written before `.27` carry the old wording.
- **`Ripping errors:` - what it counts.** Reads the drive failed or
  returned no data for, encoder failures, and operational errors, over
  every read of the run, **and from round 30 paranoia's skips** - the
  disc block's `SKIP:` directly above it, every `-Z` read included.
  **From `.36` the line names every part of N that is not zero**, after
  the count, in one order, plural, and singular at 1 (our round 43 lap 1
  S7): `frame reads with errors`, `sectors failing EDC`, `paranoia
  skips`, `tracks not finished`, `disc lookups failed`, `disc IDs not
  computed`, `arguments refused`, `allocations failed`, `cover art loads
  failed`, `cover art writes failed`, `decoder setups failed`, `encoder
  setups failed` and `encoders failed`; so `Ripping errors: 0`, and
  `Ripping errors: 2614 (28 frame reads with errors, 2586 paranoia
  skips)`. The parts sum to N, since every error is counted with its
  cause. Nothing feeds `disc lookups failed` yet, so it never prints.
  Builds `.30` to `.35` named the skips alone, `Ripping errors: N
  (including M paranoia skips)`, and builds before them no part. A
  MusicBrainz lookup that stops the run is not counted from `.36` (UX
  F2), and one encoder failure under `-K` counts once, as `encoders
  failed` (US-41). The `--diagnostics` record's `rip.ripping_errors` is
  the same N and `rip.paranoia_skips` is M, the skips part. **The exit
  code does not follow the skips**: it is `1` when N less M is non-zero
  or the run aborted, so a rip whose only errors are skips prints a
  non-zero count and exits `0`, which no build before round 30 did. The
  progress line's `errors - N` counts the same things for the read in
  progress.

## P2 - Outputs: stable log lines (the API)

Every line below is written by `cyanrip_log()`: to stdout, and to the logfile
when the run opens one, which replays what was printed before it opened. **A
run that ends before a logfile opens prints them to stdout only**, and every
`-I`, `-J` and `-f` run is one: `-I` and `-J` skip the logfile by design, and
`-f` ends after its search, before the logfile would open
(`sc_probe_runs_open_no_logfile`). Changing the text, indentation, field order
or units of any of them is a breaking change and requires a handshake round.

**Every `%s` is written escaped** (`src/log_escape.c`), so no value can start
a line of its own. A control character other than the tab, U+0000 to U+001F,
U+007F and U+0080 to U+009F, and the separators U+2028 and U+2029 are each
written `<U+XXXX>`; a byte that is not well-formed UTF-8 is written `<0xHH>`.
These are every character Python's `str.splitlines()` ends a line on, and the
log is always valid UTF-8. A value without them is written byte for byte. The
escape is the log's: a file's tags keep the value as it came. The one kept
newline is in paranoia's own multi-line messages, written a line at a time,
where a device path or drive string carrying one would still start a line
(`sc_log_values_cannot_forge_a_line`, `tests/logescape.c`).

| File:line | Line |
|---|---|
| `accurip.c:303` | `AccurateRip not looked up: the disc has no audio tracks.` |
| `accurip.c:312` | `AccurateRip lookup failed: %s` |
| `accurip.c:368` | `AccurateRip lookup failed: the response is larger than %i MiB` |
| `accurip.c:376` | `AccurateRip has no entry for this disc.` |
| `accurip.c:445` | `AccurateRip lookup failed: the response has an unexpected number of bytes` |
| `acoustid.c:278` | `AcoustID submission failed: %s` |
| `acoustid.c:296` | `AcoustID: submitted %i fingerprint%s, pending import` |
| `acoustid.c:307` | `AcoustID submission failed: unexpected reply (HTTP %li)` |
| `acoustid.c:348` | `AcoustID: %i fingerprint%s saved to tags, not submitted: %s` |
| `cache_probe.c:309` | `Cache probe:    %s` |
| `coverart.c:45` | `Cover art has no packet!` |
| `coverart.c:62` | `Unable to init lavf context: %s!` |
| `coverart.c:68` | `Unable to alloc stream!` |
| `coverart.c:77` | `Unable to copy cover art parameters: %s!` |
| `coverart.c:88` | `%s already exists and this rip would overwrite it; the rip stops here. Pass --overwrite-existing to replace it, or choose another folder with -D.` |
| `coverart.c:98` | `Couldn't open %s for writing: %s!` |
| `coverart.c:110` | `Couldn't write header: %s!` |
| `coverart.c:117` | `Error writing picture packet: %s!` |
| `coverart.c:132` | `Error writing trailer: %s!` |
| `coverart.c:258` | `Downloading %s cover art...` |
| `coverart.c:266` | `Unable to get cover art \"%s\": the image is larger than %i MiB!` |
| `coverart.c:274` | `Unable to get cover art \"%s\": not found!` |
| `coverart.c:288` | `Unable to get cover art \"%s\": %s\n!` |
| `coverart.c:340` | `Unable to get cover art \"%s\": %s!` |
| `coverart.c:377` | `Unable to open \"%s\": %s!` |
| `coverart.c:384` | `Unable to get cover image info: %s!` |
| `coverart.c:400` | `Unable to copy cover image parameters: %s!` |
| `coverart.c:442` | `Error demuxing cover image: %s!` |
| `coverart.c:498` | `Unsupported cover image: %s, which this build cannot save as a file!` |
| `coverart.c:544` | `Cover art not looked up: no MusicBrainz release ID.` |
| `coverart.c:551` | `Cover Art DB's front cover not fetched: a rip holds at most %i cover arts!` |
| `coverart.c:563` | `Cover Art DB's back cover not fetched: a rip holds at most %i cover arts!` |
| `cue_writer.c:44` | `Couldn't open path \"%s\" for writing: %s!\nInvalid folder name? Try -D <folder>.` |
| `cue_writer.c:198` | `Refusing an INDEX 00 of %i frames into a %i frame file for track %i, writing none` |
| `cue_writer.c:347` | `Unable to write the CUE sheet \"%s\": %s!` |
| `cyanrip_encode.c:511` | `Error creating filter source: %s!` |
| `cyanrip_encode.c:522` | `Error creating filter sink: %s!` |
| `cyanrip_encode.c:536` | `Error setting filter sample format: %s!` |
| `cyanrip_encode.c:544` | `Error setting filter channel layout: %s!` |
| `cyanrip_encode.c:553` | `Error setting filter sample rate: %s!` |
| `cyanrip_encode.c:587` | `Error initializing filter sink: %s!` |
| `cyanrip_encode.c:670` | `Error parsing filter graph: %s!` |
| `cyanrip_encode.c:676` | `Error configuring filter graph: %s!` |
| `cyanrip_encode.c:738` | `Error pushing frame to FIFO: %s!` |
| `cyanrip_encode.c:866` | `Error filtering frame: %s!` |
| `cyanrip_encode.c:993` | `Error allocating frame!` |
| `cyanrip_encode.c:1005` | `Error allocating frame: %s!` |
| `cyanrip_encode.c:1100` | `Album integrated loudness (R128): unknown (no audio track finished)` |
| `cyanrip_encode.c:1101` | `Album loudness range (R128):      unknown (no audio track finished)` |
| `cyanrip_encode.c:1102` | `Album sample peak level:          unknown (no audio track finished)` |
| `cyanrip_encode.c:1103` | `Album true peak level:            unknown (no audio track finished)` |
| `cyanrip_encode.c:1130` | `Album Loudness` |
| `cyanrip_encode.c:1157` | `Album integrated loudness (R128): %.1f LUFS` |
| `cyanrip_encode.c:1159` | `Album loudness range (R128):      %.1f LU (%.1f to %.1f LUFS)` |
| `cyanrip_encode.c:1161` | `Album sample peak level:          %.1f dBFS` |
| `cyanrip_encode.c:1163` | `Album true peak level:            %.1f dBFS` |
| `cyanrip_encode.c:1178` | `Could not alloc swr context!` |
| `cyanrip_encode.c:1196` | `Could not init swr context!` |
| `cyanrip_encode.c:1354` | `Error writing to file: %s!` |
| `cyanrip_encode.c:1382` | `Couldn't set metadata: %s!` |
| `cyanrip_encode.c:1562` | `Not written whole: %s%s` |
| `cyanrip_encode.c:1579` | `Error pushing packet to FIFO: %s!` |
| `cyanrip_encode.c:1588` | `Error writing packet: %s!` |
| `cyanrip_encode.c:1825` | `Not written again with its final tags: %s (%s)` |
| `cyanrip_encode.c:1830` | `Unable to write %s again with its final tags: %s; it is whole without them` |
| `cyanrip_encode.c:1833` | `Unable to write %s again with its final tags: %s; it may not be whole` |
| `cyanrip_encode.c:1856` | `Error while encoding: %s!` |
| `cyanrip_encode.c:1878` | `Error encoding: %s!` |
| `cyanrip_encode.c:2046` | `Codec not found (not compiled in lavc?)!` |
| `cyanrip_encode.c:2055` | `Unable to init output avctx!` |
| `cyanrip_encode.c:2071` | `Could not open output codec context!` |
| `cyanrip_encode.c:2078` | `Couldn't copy codec params!` |
| `cyanrip_encode.c:2097` | `%s already exists and this rip would overwrite it; the rip stops at this track. Pass --overwrite-existing to replace it, or choose another folder with -D.` |
| `cyanrip_encode.c:2107` | `Couldn't open %s: %s! Invalid folder name? Try -D <folder>.` |
| `cyanrip_log.c:2247` | `Log FUN512: %s` |
| `cyanrip_log.c:2357` | `--- %zu earlier message(s) dropped: buffer full ---` |
| `cyanrip_log.c:63` | `%s%s:` |
| `cyanrip_log.c:66` | `%s` |
| `cyanrip_log.c:76` | `CD-TEXT:        none reported by libcdio (absent, or unreadable by this driver)` |
| `cyanrip_log.c:81` | `CD-TEXT:        present (%s, %i disc %s, %i of %i tracks tagged)` |
| `cyanrip_log.c:102` | `Cache model:    not in use (paranoia disabled)` |
| `cyanrip_log.c:132` | `Cache model:    %i sector%s (disc image, no drive cache)` |
| `cyanrip_log.c:137` | `Cache model:    %i sector%s (drive cache probed separately, see \"Cache probe:\")` |
| `cyanrip_log.c:143` | `Cache model:    %i sector%s (drive cache size not probed)` |
| `cyanrip_log.c:177` | `%sSample peak disagreement: ebur128 %.2f dBFS, direct scan %.2f dBFS (%.2f dB apart)` |
| `cyanrip_log.c:215` | `%sRead-path peak disagreement: direct scan %.2f dBFS, read-buffer scan %.2f dBFS (%.2f dB apart)` |
| `cyanrip_log.c:241` | `Read stalls:    %s` |
| `cyanrip_log.c:352` | `Secure re-reads: %i track%s did not converge (track%s %s%s)` |
| `cyanrip_log.c:358` | `Secure re-reads: every track converged or matched AccurateRip` |
| `cyanrip_log.c:360` | `Secure re-reads: every track converged` |
| `cyanrip_log.c:409` | `Encoder errors: not applicable; no %strack was encoded` |
| `cyanrip_log.c:412` | `Encoder errors: none; %i track%s encoded` |
| `cyanrip_log.c:415` | `Encoder errors: %i track%s failed (%s%s); %i track%s encoded` |
| `cyanrip_log.c:421` | `Encoder errors: %i track%s failed (%s%s), read not completed; no whole track was encoded` |
| `cyanrip_log.c:426` | `Encoder errors: %i track%s failed (%s%s), read not completed; %i track%s encoded` |
| `cyanrip_log.c:434` | `Encoder errors: %i track%s failed (%s%s), read not completed for track%s %s%s; %i track%s encoded` |
| `cyanrip_log.c:459` | `not written whole: %s` |
| `cyanrip_log.c:472` | `Partial files:  %i track%s (%s%s), read not completed; encoder failures: %i` |
| `cyanrip_log.c:477` | `Partial files:  %i track%s (%s%s), read not completed; encoder failures: none` |
| `cyanrip_log.c:564` | `Ripping errors: %s` |
| `cyanrip_log.c:593` | `Final tags:     given to %i of %i file%s%s` |
| `cyanrip_log.c:605` | `%s%s` |
| `cyanrip_log.c:609` | `%llu` |
| `cyanrip_log.c:754` | `Pregap LSN:  %i (duration: %s)` |
| `cyanrip_log.c:756` | `Pregap length: %i frames` |
| `cyanrip_log.c:758` | `Pregap LSN:  unknown (sub-channel unreadable)` |
| `cyanrip_log.c:770` | `Pregap LSN:  unknown (sub-channel search bounds did not meet)` |
| `cyanrip_log.c:780` | `Pregap LSN:  %i or %i (undecided)` |
| `cyanrip_log.c:782` | `Pregap length: %i or %i frames (undecided)` |
| `cyanrip_log.c:786` | `Pregap LSN:  none` |
| `cyanrip_log.c:807` | `Pregap source: sub-channel (not signalled by TOC; formatted Q left LSN %i%s undecided, a raw P-W re-read decided it; two searches read %i and %i frames, the first is used)` |
| `cyanrip_log.c:813` | `Pregap source: sub-channel (not signalled by TOC; formatted Q left LSN %i%s undecided, raw P-W reads one bit from passing the CRC decided it; two searches read %i and %i frames, the first is used)` |
| `cyanrip_log.c:820` | `Pregap source: sub-channel (not signalled by TOC; two searches read %i and %i frames, the first is used)` |
| `cyanrip_log.c:824` | `Pregap source: sub-channel (not signalled by TOC; formatted Q left LSN %i%s undecided, a raw P-W re-read decided it)` |
| `cyanrip_log.c:828` | `Pregap source: sub-channel (not signalled by TOC; formatted Q left LSN %i%s undecided, raw P-W reads one bit from passing the CRC decided it)` |
| `cyanrip_log.c:833` | `Pregap source: sub-channel (not signalled by TOC)` |
| `cyanrip_log.c:835` | `Pregap source: lead-in` |
| `cyanrip_log.c:837` | `Pregap source: TOC` |
| `cyanrip_log.c:848` | `Pregap sample peak: %.1f%% (%.1f dBFS), not ripped` |
| `cyanrip_log.c:852` | `Pregap sample peak: unknown (%s)` |
| `cyanrip_log.c:866` | `Pregap search: %i sectors asked; %i reads failed the CRC; %i sectors gave no frame passing it; %i frames were another sector's; %i had no address; frames answer %+i sectors off%s%s` |
| `cyanrip_log.c:885` | `Pregap re-read: raw P-W of LSN %i%s: %i reads; %i failed the CRC; %i frames were another sector's; decided it` |
| `cyanrip_log.c:890` | `Pregap re-read: raw P-W of LSN %i%s: %i reads; %i failed the CRC; %i frames were another sector's; decided it from %i failed reads, each one bit from passing the CRC` |
| `cyanrip_log.c:897` | `Pregap re-read: raw P-W of LSN %i%s: %i reads; %i failed the CRC; %i frames were another sector's; left LSN %i%s undecided` |
| `cyanrip_log.c:903` | `Pregap re-read: raw P-W of LSN %i%s: %i reads; %i failed the CRC; %i frames were another sector's; left it undecided` |
| `cyanrip_log.c:908` | `Pregap re-read: raw P-W of LSN %i%s: %i reads; %i failed the CRC; %i frames were another sector's; ended by a read the drive refused` |
| `cyanrip_log.c:918` | `Prepended:   %li %s of silence (%i %s before LSN 0, not read)` |
| `cyanrip_log.c:922` | `Start LSN:   %i` |
| `cyanrip_log.c:924` | `(with offset: %i)` |
| `cyanrip_log.c:945` | `End LSN:     %i` |
| `cyanrip_log.c:949` | `(less %i frame CD-Extra session gap, read to: %i)` |
| `cyanrip_log.c:960` | `Session gap: not determined (the last-session query failed; %i frames cut by assumption)` |
| `cyanrip_log.c:966` | `Appended:    %li %s of silence (%i %s past the last audio sector, not read)` |
| `cyanrip_log.c:976` | `Beyond disc: %i of %i frames refused (written as silence)` |
| `cyanrip_log.c:997` | `pregap of track %i: %i or %i frames (undecided)` |
| `cyanrip_log.c:1001` | `pregap of track %i unknown (%s)` |
| `cyanrip_log.c:1029` | `Pregap searches:` |
| `cyanrip_log.c:1036` | `track %i: %i sectors asked; %i reads failed the CRC; %i sectors gave no frame passing it; %i frames were another sector's; %i had no address; frames answer %+i sectors off%s%s` |
| `cyanrip_log.c:1053` | `Pregap re-reads:` |
| `cyanrip_log.c:1059` | `track %i: raw P-W of LSN %i%s: %i reads; %i failed the CRC; %i frames were another sector's; %s` |
| `cyanrip_log.c:1110` | `Preemphasis:` |
| `cyanrip_log.c:1113` | `none detected` |
| `cyanrip_log.c:1115` | `none detected (TOC; subcode not read)` |
| `cyanrip_log.c:1118` | `(deemphasis forced)` |
| `cyanrip_log.c:1123` | `present (TOC and subcode)` |
| `cyanrip_log.c:1125` | `present (TOC; subcode says none)` |
| `cyanrip_log.c:1127` | `present (TOC; subcode not read)` |
| `cyanrip_log.c:1129` | `present (subcode; TOC says none)` |
| `cyanrip_log.c:1132` | `(deemphasis applied)` |
| `cyanrip_log.c:1148` | `Disc ISRC:     %s` |
| `cyanrip_log.c:1150` | `Disc ISRC:     %s (%s)` |
| `cyanrip_log.c:1157` | `Properties:` |
| `cyanrip_log.c:1160` | `Data bytes:  %i (%.2f Mib)` |
| `cyanrip_log.c:1163` | `Frames:      %u` |
| `cyanrip_log.c:1167` | `CRC32:         %08X` |
| `cyanrip_log.c:1169` | `Sector EDC:    none to check` |
| `cyanrip_log.c:1171` | `Sector EDC:    %i of %i sectors mismatched` |
| `cyanrip_log.c:1174` | `Sector EDC:    all %i sectors match` |
| `cyanrip_log.c:1178` | `File(s):` |
| `cyanrip_log.c:1192` | `Duration:    %s` |
| `cyanrip_log.c:1193` | `Samples:     %zu` |
| `cyanrip_log.c:1201` | `Sample peak level: %.1f%% (%.1f dBFS)` |
| `cyanrip_log.c:1204` | `True peak level:   %.1f dBFS` |
| `cyanrip_log.c:1225` | `Integrated loudness (R128): %.1f LUFS` |
| `cyanrip_log.c:1227` | `Loudness range (R128):      %.1f LU (%.1f to %.1f LUFS)` |
| `cyanrip_log.c:1250` | `Extraction speed:  %.*fx` |
| `cyanrip_log.c:1253` | `Elapsed:            %.2f s` |
| `cyanrip_log.c:1263` | `Kept read began:    %s` |
| `cyanrip_log.c:1271` | `EAC CRC32:     %08X` |
| `cyanrip_log.c:1273` | `(after %i rips)` |
| `cyanrip_log.c:1280` | `Secure re-read:  converged after %i reads` |
| `cyanrip_log.c:1283` | `Secure re-read:  did NOT converge after %i reads (repeat limit hit)` |
| `cyanrip_log.c:1287` | `Secure re-read:  did NOT converge after %i read%s (time limit of %i s reached)` |
| `cyanrip_log.c:1294` | `Secure re-read:  did NOT converge after %i read%s (stopped on request)` |
| `cyanrip_log.c:1299` | `Secure re-read:  matched AccurateRip after %i reads (agreement on %08X overruled)` |
| `cyanrip_log.c:1304` | `Secure re-read:  not attempted` |
| `cyanrip_log.c:1343` | `Other read:      %08X, read %i time%s, %s%s%s` |
| `cyanrip_log.c:1350` | `AccurateRip:   %s` |
| `cyanrip_log.c:1354` | `(max confidence: %i)` |
| `cyanrip_log.c:1362` | `AccurateRip v1:  %08X` |
| `cyanrip_log.c:1364` | `(accurately ripped, confidence %i)` |
| `cyanrip_log.c:1366` | `(not found, either a new pressing, or bad rip)` |
| `cyanrip_log.c:1370` | `AccurateRip v2:  %08X` |
| `cyanrip_log.c:1382` | `AccurateRip 450: %08X` |
| `cyanrip_log.c:1403` | `(no comparison possible, a checksum of 0 is meaningless)` |
| `cyanrip_log.c:1413` | `(matches AccurateRip, confidence %i, one frame only; whole-track checksums not found)` |
| `cyanrip_log.c:1425` | `(found in AccurateRip with a confidence of %i, not above %i, the threshold for a one-frame match; whole-track checksums not found)` |
| `cyanrip_log.c:1429` | `(not found)` |
| `cyanrip_log.c:1448` | `Filtered:      %s%s%s; the checksums and AccurateRip verdicts above are of the read, before the filter` |
| `cyanrip_log.c:1454` | `Metadata:` |
| `cyanrip_log.c:1461` | `(not listed: out of memory)` |
| `cyanrip_log.c:1472` | `%s:` |
| `cyanrip_log.c:1485` | `CD-TEXT:` |
| `cyanrip_log.c:1510` | `Paranoia status counts:` |
| `cyanrip_log.c:1512` | `Scope:         the last of %i reads; the disc totals below sum all of them` |
| `cyanrip_log.c:1516` | `none` |
| `cyanrip_log.c:1558` | `Embedded cover art:\n    %s: %s` |
| `cyanrip_log.c:1564` | `Embedded cover art: none (the output cannot hold %s %s picture)` |
| `cyanrip_log.c:1577` | `Embedded cover art: none (the output cannot hold %s %s picture; saved as %s)` |
| `cyanrip_log.c:1581` | `Embedded cover art:\n    %s: %ix%i %s` |
| `cyanrip_log.c:1586` | `not in the %s file: the output cannot hold %s %s picture` |
| `cyanrip_log.c:1624` | `cyanrip %s (%s-g%s)` |
| `cyanrip_log.c:1627` | `Invoked as:     %s` |
| `cyanrip_log.c:1650` | `Handshake:      %s%s` |
| `cyanrip_log.c:1661` | `(declared at build time, not verified by cyanrip)` |
| `cyanrip_log.c:1663` | `(declared at build time, withdrawn: git reported changes in the tree)` |
| `cyanrip_log.c:1665` | `(not declared at build time; whether this commit was published is not checked by cyanrip)` |
| `cyanrip_log.c:1670` | `Consumer:       %s` |
| `cyanrip_log.c:1674` | `(reported by the caller, not verified by cyanrip)` |
| `cyanrip_log.c:1691` | `Drive used:     error retrieving drive info` |
| `cyanrip_log.c:1693` | `Drive used:     none (disc image, read by libcdio's %s driver, revision %s)` |
| `cyanrip_log.c:1696` | `Drive used:     %s %s (revision %s)` |
| `cyanrip_log.c:1697` | `System device:  %s` |
| `cyanrip_log.c:1699` | `Device model:   %s` |
| `cyanrip_log.c:1708` | `Offset:         %c%u %s` |
| `cyanrip_log.c:1711` | `Underread:      %c%i %s` |
| `cyanrip_log.c:1711` | `Overread:       %c%i %s` |
| `cyanrip_log.c:1716` | `Underread mode: %s` |
| `cyanrip_log.c:1716` | `Overread mode:  %s` |
| `cyanrip_log.c:1726` | `Speed:          %s` |
| `cyanrip_log.c:1733` | `Drive speed:    %s` |
| `cyanrip_log.c:1736` | `C2 errors:      %s` |
| `cyanrip_log.c:1742` | `Accurate stream: %s` |
| `cyanrip_log.c:1749` | `Accurate stream measured: %s` |
| `cyanrip_log.c:1754` | `Recordable:     %s` |
| `cyanrip_log.c:1762` | `Tray lock:      %s` |
| `cyanrip_log.c:1774` | `Encoder:        libavformat %i.%i.%i, libavcodec %i.%i.%i (%s)` |
| `cyanrip_log.c:1786` | `Read libraries: libcdio %s; libcdio-paranoia %s` |
| `cyanrip_log.c:1789` | `Paranoia level: %s` |
| `cyanrip_log.c:1793` | `Paranoia level: %i` |
| `cyanrip_log.c:1807` | `Retry limit:    %i (per frame, and per whole-track re-read)` |
| `cyanrip_log.c:1810` | `Retry limit:    %i (per whole-track re-read; %i per frame, rounded up to a multiple of 5, the only values libcdio-paranoia checks)` |
| `cyanrip_log.c:1817` | `Re-read limit:  %i s a track, checked between whole-track reads` |
| `cyanrip_log.c:1820` | `HDCD decoding:  %s` |
| `cyanrip_log.c:1822` | `Album Art:      %s` |
| `cyanrip_log.c:1826` | `%s%s%s%s%s` |
| `cyanrip_log.c:1834` | `Outputs:` |
| `cyanrip_log.c:1840` | `Disc tracks:    %i` |
| `cyanrip_log.c:1841` | `Tracks to rip:  %s` |
| `cyanrip_log.c:1844` | `%i%s` |
| `cyanrip_log.c:1858` | `Disc MCN:       %s` |
| `cyanrip_log.c:1860` | `Disc MCN:       %s (%s)` |
| `cyanrip_log.c:1868` | `AccurateRip ID: %08x-%08x-%08x` |
| `cyanrip_log.c:1870` | `AccurateRip:    %s` |
| `cyanrip_log.c:1877` | `AcoustID:       %s` |
| `cyanrip_log.c:1881` | `AcoustID:       unsupported (built without libchromaprint)` |
| `cyanrip_log.c:1884` | `Total time:     %s` |
| `cyanrip_log.c:1986` | `Tracks ripped accurately: %i/%i` |
| `cyanrip_log.c:1988` | `Tracks matched on one frame only: %i/%i` |
| `cyanrip_log.c:2020` | `Disc stop:      %s` |
| `cyanrip_log.c:2024` | `Lock at exit:   %s` |
| `cyanrip_log.c:2028` | `Speed at exit:  %s` |
| `cyanrip_log.c:2049` | `Rip completed:  no (interrupted by %s, %i of %i tracks)` |
| `cyanrip_log.c:2052` | `Rip completed:  no (interrupted by signal %i, %i of %i tracks)` |
| `cyanrip_log.c:2070` | `Interrupted at: track %i, mid-read` |
| `cyanrip_log.c:2073` | `Interrupted at: between tracks, no read in progress` |
| `cyanrip_log.c:2087` | `Rip completed:  no (cue sheet only, %i of %i tracks)` |
| `cyanrip_log.c:2090` | `Rip completed:  no (offset search only, %i of %i tracks)` |
| `cyanrip_log.c:2093` | `Rip completed:  no (aborted, %i of %i tracks)` |
| `cyanrip_log.c:2096` | `Rip completed:  yes (%i of %i tracks)` |
| `cyanrip_log.c:2115` | `Output folder:  %s` |
| `cyanrip_log.c:2119` | `Ripping finished at %s` |
| `cyanrip_log.c:2276` | `Unable to write the log \"%s\": %s!` |
| `cyanrip_log.c:1838` | `Disc number:    %s` |
| `cyanrip_log.c:1839` | `Total discs:    %s` |
| `cyanrip_log.c:1851` | `DiscID:         %s` |
| `cyanrip_log.c:1852` | `Release ID:     %s` |
| `cyanrip_log.c:1853` | `CDDB ID:        %s` |
| `cyanrip_log.c:1863` | `Album:          %s` |
| `cyanrip_log.c:1864` | `Album artist:   %s` |
| `cyanrip_main.c:584` | `open(2) of %s: succeeded, so the refusal is libcdio's (any lines above are its own)` |
| `cyanrip_main.c:589` | `open(2) of %s: %s` |
| `cyanrip_main.c:609` | `%s belongs to group %s, and this user is not in it.` |
| `cyanrip_main.c:612` | `%s belongs to group %u, and this user is not in it.` |
| `cyanrip_main.c:644` | `%s already exists and this rip would overwrite it; %s. Pass --overwrite-existing to replace it, or choose another folder with -D.` |
| `cyanrip_main.c:800` | `libcdio opens the files a .toc names relative to the current folder, not the .toc's own: change to %s, then run cyanrip again with -d %s.` |
| `cyanrip_main.c:915` | `%.*s` |
| `cyanrip_main.c:1049` | `To report this, run the same command again with --diagnostics FILE added: the file records what the drive answered.` |
| `cyanrip_main.c:1116` | `No device specified and unable to get default device!` |
| `cyanrip_main.c:1118` | `libcdio found no CD drive; connect one, or name it with -d, for example -d /dev/sr0.` |
| `cyanrip_main.c:1157` | `Unable to open device: %s` |
| `cyanrip_main.c:1202` | `Unable to init cddap context!` |
| `cyanrip_main.c:1204` | `libcdio-paranoia does not take this for a CD drive it can read audio from: check that -d names the CD drive, for example -d /dev/sr0, then run cyanrip again.` |
| `cyanrip_main.c:1210` | `cdio: \"%s\"` |
| `cyanrip_main.c:1227` | `Opening drive...` |
| `cyanrip_main.c:1239` | `Unable to open device!` |
| `cyanrip_main.c:1242` | `libcdio-paranoia could not open the disc for reading: check that a disc is in the drive and has finished loading, then run cyanrip again.` |
| `cyanrip_main.c:1284` | `cdio error: %s` |
| `cyanrip_main.c:1319` | `Unable to init paranoia!` |
| `cyanrip_main.c:1321` | `libcdio-paranoia could not be set up to read this disc: run cyanrip again, and if this repeats, try the disc in another drive.` |
| `cyanrip_main.c:1402` | `Invalid number of tracks: %i!` |
| `cyanrip_main.c:1404` | `An audio CD lists 1 to 99 tracks: check that the disc is an audio CD and has finished loading, then run cyanrip again.` |
| `cyanrip_main.c:1457` | `CDIO returned invalid track %i end LSN` |
| `cyanrip_main.c:1471` | `Invalid TOC: track %i starts at LSN %i, not after track %i at LSN %i!` |
| `cyanrip_main.c:1489` | `Invalid pregap: track %i's pregap starts at LSN %i, after the track itself at LSN %i!` |
| `cyanrip_main.c:1496` | `Invalid pregap: track %i's pregap starts at LSN %i, not after track %i at LSN %i!` |
| `cyanrip_main.c:1551` | `Track %i is data and last, but track %i is %i frames and the %i frame CD-Extra session gap does not fit; TOC left unadjusted` |
| `cyanrip_main.c:1665` | `Unable to start the loudness measurement: %s; no track was read` |
| `cyanrip_main.c:2115` | `Frame read failed!` |
| `cyanrip_main.c:2133` | `Drive answered a read with no disc present (sense key 2h, ASC 3Ah, ASCQ %02Xh%s), stopping!` |
| `cyanrip_main.c:2140` | `Drive media changed, stopping!` |
| `cyanrip_main.c:2142` | `Drive media change query failed (libcdio error %i): the drive stopped answering, so nothing more is read; stopping!` |
| `cyanrip_main.c:2243` | `Loading data for track %i...` |
| `cyanrip_main.c:2255` | `Stopping, offset finding incomplete!` |
| `cyanrip_main.c:2264` | `Data loaded, searching for offsets...` |
| `cyanrip_main.c:2273` | `Nothing found for track %i%s` |
| `cyanrip_main.c:2278` | `Offset of %c%i found in track %i%s` |
| `cyanrip_main.c:2283` | `Offset of %c%i confirmed (confidence: %i) in track %i%s` |
| `cyanrip_main.c:2287` | `New offset of %c%i found at track %i, scrapping old offset of %c%i%s` |
| `cyanrip_main.c:2328` | `No track has an AccurateRip entry, so the offset cannot be found.` |
| `cyanrip_main.c:2333` | `No track was long enough, unable to find drive offset!` |
| `cyanrip_main.c:2336` | `Was not able to find drive offset with a radius of %i frames, trying again with a larger radius...` |
| `cyanrip_main.c:2344` | `Drive offset of %c%i found (confidence: %i)!` |
| `cyanrip_main.c:2511` | `Unable to read track %i subchannel info!` |
| `cyanrip_main.c:2772` | `Error writing the -Z spool: %s!` |
| `cyanrip_main.c:2852` | `Done; (stopped on request %s` |
| `cyanrip_main.c:2909` | `Error saving read %08X of track %i: %s!` |
| `cyanrip_main.c:3088` | `Frame read failed at LSN %i!` |
| `cyanrip_main.c:3098` | `Sector EDC mismatch at LSN %i!` |
| `cyanrip_main.c:3110` | `Stopping, ripping incomplete!` |
| `cyanrip_main.c:3120` | `Error writing to \"%s\": %s!` |
| `cyanrip_main.c:3144` | `Track %i ripped with errors.` |
| `cyanrip_main.c:3146` | `Track %i ripped successfully!` |
| `cyanrip_main.c:3298` | `Track %i is data, skipping:` |
| `cyanrip_main.c:3300` | `Track %i is data:` |
| `cyanrip_main.c:3416` | `Error creating the -Z spool: %s!` |
| `cyanrip_main.c:3428` | `Error initializing fingerprinting: %s` |
| `cyanrip_main.c:3455` | `Error in decoding/sending frame: %s` |
| `cyanrip_main.c:3758` | `Done; (%i out of %i matches for current checksum %08X)` |
| `cyanrip_main.c:3772` | `Done; (read %i matches AccurateRip at confidence %i; agreement on %08X overruled by AccurateRip; kept %08X, read %i time%s)` |
| `cyanrip_main.c:3824` | `Done; (time limit of %i s reached after %u read%s; at most %i read%s agreed; agreement on %08X overruled by AccurateRip; kept %08X, read %i time%s, which AccurateRip matches at confidence %i; last read %08X, not kept)` |
| `cyanrip_main.c:3833` | `Done; (time limit of %i s reached after %u read%s; at most %i read%s agreed; agreement on %08X overruled by AccurateRip; kept %08X, read %i time%s, which AccurateRip matches at confidence %i)` |
| `cyanrip_main.c:3842` | `Done; (time limit of %i s reached after %u read%s; at most %i read%s agreed; agreement on %08X overruled by AccurateRip; last read %08X, not kept)` |
| `cyanrip_main.c:3850` | `Done; (time limit of %i s reached after %u read%s; at most %i read%s agreed; agreement on %08X overruled by AccurateRip)` |
| `cyanrip_main.c:3857` | `Done; (repeat limit of %i read%s reached; at most %i read%s agreed; agreement on %08X overruled by AccurateRip; kept %08X, read %i time%s, which AccurateRip matches at confidence %i; last read %08X, not kept)` |
| `cyanrip_main.c:3866` | `Done; (repeat limit of %i read%s reached; at most %i read%s agreed; agreement on %08X overruled by AccurateRip; kept %08X, read %i time%s, which AccurateRip matches at confidence %i)` |
| `cyanrip_main.c:3875` | `Done; (repeat limit of %i read%s reached; at most %i read%s agreed; agreement on %08X overruled by AccurateRip; last read %08X, not kept)` |
| `cyanrip_main.c:3883` | `Done; (repeat limit of %i read%s reached; at most %i read%s agreed; agreement on %08X overruled by AccurateRip)` |
| `cyanrip_main.c:3894` | `Done; (time limit of %i s reached after %u read%s; at most %i read%s agreed; kept %08X, read %i time%s, which AccurateRip matches at confidence %i; last read %08X, not kept)` |
| `cyanrip_main.c:3903` | `Done; (time limit of %i s reached after %u read%s; at most %i read%s agreed; kept %08X, read %i time%s, which AccurateRip matches at confidence %i)` |
| `cyanrip_main.c:3912` | `Done; (time limit of %i s reached after %u read%s; at most %i read%s agreed; last read %08X, not kept)` |
| `cyanrip_main.c:3919` | `Done; (time limit of %i s reached after %u read%s; at most %i read%s agreed)` |
| `cyanrip_main.c:3926` | `Done; (repeat limit of %i read%s reached; at most %i read%s agreed; kept %08X, read %i time%s, which AccurateRip matches at confidence %i; last read %08X, not kept)` |
| `cyanrip_main.c:3935` | `Done; (repeat limit of %i read%s reached; at most %i read%s agreed; kept %08X, read %i time%s, which AccurateRip matches at confidence %i)` |
| `cyanrip_main.c:3951` | `Done; (repeat limit of %i read%s reached; at most %i read%s agreed; last read %08X, not kept)` |
| `cyanrip_main.c:3957` | `Done; (repeat limit of %i read%s reached; at most %i read%s agreed)` |
| `cyanrip_main.c:3964` | `Repeating ripping (%i out of %i matches for current checksum %08X)` |
| `cyanrip_main.c:4036` | `Error reading the -Z spool: %s!` |
| `cyanrip_main.c:4042` | `Error verifying the -Z spool: it does not match the read it was kept for!` |
| `cyanrip_main.c:4060` | `Error sending flush signal to encoders: %s` |
| `cyanrip_main.c:4092` | `Track %i not read whole: stopped on request before a whole read finished` |
| `cyanrip_main.c:4149` | `Track %i read with errors.` |
| `cyanrip_main.c:4151` | `Track %i read with no error reported.` |
| `cyanrip_main.c:4379` | `Cover art \"%s\": the %s output cannot hold %s %s picture!` |
| `cyanrip_main.c:4382` | `Cover art of track %i: the %s output cannot hold %s %s picture!` |
| `cyanrip_main.c:4469` | `Names shortened:` |
| `cyanrip_main.c:4473` | `%s: %s (%zu bytes as rendered)` |
| `cyanrip_main.c:4488` | `Gaps:` |
| `cyanrip_main.c:4493` | `%i frame gap between lead-in and track 1 pregap, merging into pregap` |
| `cyanrip_main.c:4500` | `%i frame unmarked gap between lead-in and track 1, marking as a pregap` |
| `cyanrip_main.c:4531` | `%i frame pregap in track %i,` |
| `cyanrip_main.c:4538` | `unmerged` |
| `cyanrip_main.c:4540` | `merging into track %i` |
| `cyanrip_main.c:4546` | `dropping` |
| `cyanrip_main.c:4552` | `merging` |
| `cyanrip_main.c:4559` | `splitting off into a new track, number %i` |
| `cyanrip_main.c:4603` | `%i frame discontinuity between tracks %i and %i,` |
| `cyanrip_main.c:4608` | `padding track %i` |
| `cyanrip_main.c:4611` | `ignoring` |
| `cyanrip_main.c:4619` | `%i frame gap between last track and lead-out, padding track` |
| `cyanrip_main.c:4659` | `None signalled` |
| `cyanrip_main.c:4933` | `Can't init %s handler!` |
| `cyanrip_main.c:5292` | `--reread-time-limit needs -Z: it limits -Z's re-reads, and without -Z there are none!` |
| `cyanrip_main.c:5299` | `--reread-until-accuraterip needs -Z: it tests -Z's agreement against AccurateRip, and without -Z there is none!` |
| `cyanrip_main.c:5307` | `--keep-every-read needs -Z: it saves -Z's reads, and without -Z there is one read, the output!` |
| `cyanrip_main.c:5311` | `--keep-every-read needs a folder name, and was given an empty one!` |
| `cyanrip_main.c:5318` | `--stop-track-file needs a file name, and was given an empty one!` |
| `cyanrip_main.c:5326` | `--read-c2 needs --diagnostics: the C2 pointers are kept only in the record!` |
| `cyanrip_main.c:5331` | `--read-vendor-settings needs --diagnostics: the drive's answer is kept only in the record!` |
| `cyanrip_main.c:5358` | `%s: \"%s\" is not a whole number. See cyanrip --help.` |
| `cyanrip_main.c:5363` | `%s: %s is outside 0 to %i. See cyanrip --help.` |
| `cyanrip_main.c:5376` | `Invalid max coverart size %i (must be 250, 500, 1200 or -1)` |
| `cyanrip_main.c:5390` | `Invalid sanitation method %s (simple, os_simple, unicode or os_unicode). See cyanrip --help.` |
| `cyanrip_main.c:5403` | `Invalid release index %lli!` |
| `cyanrip_main.c:5412` | `Invalid release index %s!` |
| `cyanrip_main.c:5427` | `Missing discnumber` |
| `cyanrip_main.c:5433` | `Invalid discnumber %lli` |
| `cyanrip_main.c:5437` | `Invalid discnumber %s` |
| `cyanrip_main.c:5445` | `Invalid totaldiscs %lli` |
| `cyanrip_main.c:5449` | `Invalid totaldiscs %s` |
| `cyanrip_main.c:5454` | `discnumber %i is larger than totaldiscs %i` |
| `cyanrip_main.c:5467` | `Supported output codecs:` |
| `cyanrip_main.c:5475` | `%s: \"%s\" is not a format cyanrip writes; -o help lists them. See cyanrip --help.` |
| `cyanrip_main.c:5483` | `Duplicated format \"%s\"` |
| `cyanrip_main.c:5498` | `Duplicated rip idx %i` |
| `cyanrip_main.c:5532` | `Missing track idx for pregap` |
| `cyanrip_main.c:5538` | `Invalid track idx for pregap: %lli` |
| `cyanrip_main.c:5542` | `Invalid track idx for pregap: %s` |
| `cyanrip_main.c:5549` | `Missing pregap action` |
| `cyanrip_main.c:5558` | `Invalid pregap action %s (default, drop, merge or track). See cyanrip --help.` |
| `cyanrip_main.c:5591` | `No cover art location specified for \"%s\"` |
| `cyanrip_main.c:5600` | `Invalid track idx for cover art: %lli` |
| `cyanrip_main.c:5607` | `Cover art already specified for track idx %i!` |
| `cyanrip_main.c:5619` | `Cover art \"%s\" already specified!` |
| `cyanrip_main.c:5625` | `Too many cover arts specified!` |
| `cyanrip_main.c:5635` | `Directory name scheme must contain {format} with multiple output formats!` |
| `cyanrip_main.c:5640` | `-J (only generate a CUE sheet) cannot be used with -I (only print info)!` |
| `cyanrip_main.c:5657` | `-Z %i can never converge with -r %i: it needs %lli reads to agree, and -r %i never allows that many. Use -r %lli or more!` |
| `cyanrip_main.c:5663` | `-Z %i can never converge with -r %i: it needs %lli reads to agree, more than any -r allows. Use a smaller -Z!` |
| `cyanrip_main.c:5681` | `Searching for the drive offset, with AccurateRip on and MusicBrainz and cover art off...` |
| `cyanrip_main.c:5703` | `Invalid encoder option \"%s\", must be key=value!` |
| `cyanrip_main.c:5711` | `Unable to store encoder option \"%s\"!` |
| `cyanrip_main.c:5734` | `Couldn't open diagnostics path \"%s\" for writing: %s! Nothing was read; name a writable path, or leave out --diagnostics.` |
| `cyanrip_main.c:5757` | `Invalid %s naming scheme \"%s\"!` |
| `cyanrip_main.c:5771` | `Offset is unset! To continue with an offset of 0, run with -s 0!` |
| `cyanrip_main.c:5774` | `Find this drive's offset with -f, on a disc AccurateRip knows, then pass it with -s.` |
| `cyanrip_main.c:5876` | `MusicBrainz URL:\n%s` |
| `cyanrip_main.c:5929` | `Error reading album tags: %s` |
| `cyanrip_main.c:5976` | `Invalid rip index %i, list has %i tracks!` |
| `cyanrip_main.c:6031` | `Log(s) will be written to:` |
| `cyanrip_main.c:6039` | `CUE files will be written to:` |
| `cyanrip_main.c:6103` | `Invalid track number %i for pregap, list has %i tracks!` |
| `cyanrip_main.c:6125` | `Invalid track number %lli, list has %i tracks!` |
| `cyanrip_main.c:6134` | `Invalid track number %.*s, list has %i tracks!` |
| `cyanrip_main.c:6149` | `Missing \"=\" in track metadata \"%s\"` |
| `cyanrip_main.c:6163` | `Error reading track tags: %s` |
| `cyanrip_main.c:6232` | `Invalid track number %i, list has %i tracks!` |
| `cyanrip_main.c:6256` | `Cover art destination(s):` |
| `cyanrip_main.c:6298` | `WARNING: tracks %i and %i resolve to the same file \"%s\", one will overwrite the other!` |
| `cyanrip_main.c:6309` | `Tracks:` |
| `cyanrip_main.c:6326` | `Track %i info:` |
| `cyanrip_main.c:6350` | `Error initializing decoder: %s` |
| `cyanrip_main.c:6364` | `Error initializing encoder: %s` |
| `cyanrip_main.c:6385` | `Error ripping: %s` |
| `discid.c:52` | `Disc has no audio tracks, skipping DiscID generation!` |
| `discid.c:70` | `Disc TOC is invalid, skipping DiscID generation!` |
| `discid.c:77` | `Unable to init SHA for DiscID: %s!` |
| `genopt.h:315` | `%s: \"%s\" is not a number. See cyanrip --help.` |
| `genopt.h:324` | `%s: %s is outside %g to %g. See cyanrip --help.` |
| `genopt.h:344` | `%s: %s is outside %lli to %lli. See cyanrip --help.` |
| `genopt.h:366` | `%s: %s is outside %llu to %llu. See cyanrip --help.` |
| `genopt.h:410` | `%s: \"%s\" is not a ratio such as 1/2. See cyanrip --help.` |
| `genopt.h:420` | `%s: \"%s/%s\" is not a ratio such as 1/2. See cyanrip --help.` |
| `genopt.h:430` | `%s: %s/%s is outside %g to %g. See cyanrip --help.` |
| `genopt.h:634` | `Unknown option %.*s[withheld].%s See cyanrip --help.` |
| `genopt.h:640` | `Unknown option %s.%s See cyanrip --help.` |
| `genopt.h:665` | `Unexpected argument \"%.*s[withheld]\": cyanrip takes no file arguments. See cyanrip --help.` |
| `genopt.h:672` | `Unexpected argument \"%s\": cyanrip takes no file arguments. See cyanrip --help.` |
| `genopt.h:766` | `%s: %s takes a value, so it cannot be grouped. See cyanrip --help.` |
| `genopt.h:788` | `Programming error, incorrect type for: %s` |
| `genopt.h:794` | `%s takes no value. See cyanrip --help.` |
| `genopt.h:804` | `%s needs a value. See cyanrip --help.` |
| `genopt.h:826` | `%s takes at most %i values. See cyanrip --help.` |
| `musicbrainz.c:130` | `Invalid disc number %i, release only has %i CDs` |
| `musicbrainz.c:135` | `Got empty medium list.` |
| `musicbrainz.c:174` | `Several of the release's discs could be this one, pick one via -c!` |
| `musicbrainz.c:183` | `The release lists no discs to take the tracks from!` |
| `musicbrainz.c:186` | `None of the release's discs has %i tracks, pick one via -c!` |
| `musicbrainz.c:193` | `The release's disc has %i tracks, this one %i!` |
| `musicbrainz.c:202` | `Medium has no track list.` |
| `musicbrainz.c:279` | `MusicBrainz query failed: %s` |
| `musicbrainz.c:294` | `Retrying in %i seconds (attempt %i of %i; -N skips MusicBrainz)...` |
| `musicbrainz.c:330` | `Found MusicBrainz release: %s - %s` |
| `musicbrainz.c:347` | `Release ID %s not found on MusicBrainz!` |
| `musicbrainz.c:356` | `Using release %s as given, its tracks matched to the disc's in order` |
| `musicbrainz.c:374` | `Could not connect to MusicBrainz.` |
| `musicbrainz.c:383` | `Missing DiscID!` |
| `musicbrainz.c:393` | `MusicBrainz lookup failed, try again later, or disable it via -N` |
| `musicbrainz.c:411` | `MusicBrainz lookup failed: DiscID has no associated releases.` |
| `musicbrainz.c:419` | `MusicBrainz lookup failed: no releases found for DiscID.` |
| `musicbrainz.c:423` | `Multiple releases found in database for DiscID %s:` |
| `musicbrainz.c:444` | `%i (ID: %s): %s%s%s%s%s%s%s%s%s%s%s%s%s%s%s%s%s` |
| `musicbrainz.c:457` | `Please specify which release to use by adding the -R argument with an index or ID.` |
| `musicbrainz.c:462` | `Invalid release index %i specified, only have %i releases!` |
| `musicbrainz.c:481` | `Release ID %s not found in release list for DiscID %s, looking it up` |
| `musicbrainz.c:503` | `The disc isn't on MusicBrainz yet, consider attaching it to the release via the following URL%s` |
| `musicbrainz.c:522` | `MusicBrainz lookup failed, but DiscID has a matching stub, consider verifying the data and creating a release here:` |
| `musicbrainz.c:526` | `Unable to find release info for this CD, and metadata hasn't been manually added!` |
| `musicbrainz.c:530` | `Unable to find metadata for this CD, but metadata has been manually specified, continuing.` |
| `musicbrainz.c:536` | `Please help improve the MusicBrainz DB by submitting the disc info via the following URL:` |
| `musicbrainz.c:545` | `To continue add metadata via -a or -t, or ignore via -N!` |
| `naming.c:347` | `Naming scheme: {%s} has no value in this rip's tags, so it is written as \"%s\".` |
| `naming.c:377` | `Invalid scheme syntax, unterminated \"{\"!` |
| `naming.c:385` | `Invalid scheme syntax, \"{\" inside \"{\", tags in conditions are written as \|tag\|!` |
| `naming.c:397` | `Invalid scheme syntax, no \"#\"!` |
| `naming.c:411` | `Invalid scheme syntax, no terminating \"#\"!` |
| `naming.c:427` | `Invalid condition syntax!` |

**487 distinct stable lines.**

**A line written by consecutive calls is one row**, at its first call's site:
`cyanrip_main.c:1210`, `cyanrip_main.c:1284` and `cyanrip_main.c:2101`, whose
`%s` is what `crip_log_library_text()` writes, which can run over several
lines. The call that ends the line has no row of its own.

Field order within a block is fixed and is part of the contract. The golden
reference log in the handshake package is the authoritative example.

### P2a - Composed lines

Lines assembled into a buffer and emitted through a trailing `%s`. The
emitting call site shows a consumer nothing, so the pieces are reconstructed
here from the `snprintf` formats that build the buffer, in source order.
Segments after the first are conditional.

The buffer is either filled in the emitting function, or filled by a helper
the emitting function calls as `helper(buf, sizeof(buf), ...)` -- one hop, and
only through the helper's first parameter. `Cache probe:` is the second shape,
and until this generator could follow that hop the contract published it as a
bare `%s` with none of its wordings, in the document whose whole purpose is
that the contract cannot describe behaviour we do not have.

**`cache_probe.c:309`** - reaches logfile: yes

Fixed prefix: `Cache probe:    `

| # | Segment |
|---|---|
| 0 | `not run (disc image has no drive cache)` |
| 1 | `unknown (out of memory)` |
| 2 | `unknown (disc too short to probe)` |
| 3 | `unknown (read failed while calibrating)` |
| 4 | `unknown (drive returned reads too fast to time)` |
| 5 | `unknown (%s at %i sector%s, before any cache hit)` |
| 6 | `no readback cache measured (uncached read %.1f ms%s)` |
| 7 | `%i to %i sectors (%.1f to %.1f KiB, uncached read %.1f ms%s)` |
| 8 | `at least %i sectors, upper bound unknown (%.1f KiB or more, %s, uncached read %.1f ms%s)` |

**These segments ALTERNATE - exactly one is emitted.** Every
write above targets the whole buffer (`snprintf(buf, ...)`),
which writes from the start and NUL-terminates, so each
replaces the last rather than extending it. **Match them as
alternatives, never as a concatenation.**

**`cyanrip_log.c:564`** - reaches logfile: yes

Fixed prefix: `Ripping errors: `

| # | Segment |
|---|---|
| 0 | `%llu` |
| 1 | `%s%i frame read%s with errors` |
| 2 | `%s%i sector%s failing EDC` |
| 3 | `%s%llu paranoia skip%s` |
| 4 | `%s%i track%s not finished` |
| 5 | `%s%i disc lookup%s failed` |
| 6 | `%s%i disc ID%s not computed` |
| 7 | `%s%i argument%s refused` |
| 8 | `%s%i allocation%s failed` |
| 9 | `%s%i cover art load%s failed` |
| 10 | `%s%i cover art write%s failed` |
| 11 | `%s%i decoder setup%s failed` |
| 12 | `%s%i encoder setup%s failed` |
| 13 | `%s%i encoder%s failed` |
| 14 | `%s%i final tag write%s failed` |
| 15 | `)` |

**Mixed: segment(s) 0 replace the buffer, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15 extend it.**
A whole-buffer `snprintf(buf, ...)` writes from the start, so
it resets the line; a `snprintf(buf + n, ...)` appends to
whatever is already there. So a rendered line is one of the
replacing segments followed by zero or more of the extending
ones, in source order.

**Which of them actually appear needs a run to settle** - that
is control flow, and this generator reports the writes it can
see rather than guessing at the branches around them. In
particular it does NOT claim any segment is unconditional.

**`cyanrip_main.c:2626`** - reaches logfile: **not directly** - see legend

| # | Segment |
|---|---|
| 0 | `%s track %i, progress - %0.2f%%` |
| 1 | `, rest of rip read once - %ih %im` |
| 2 | `, rest of rip read once - %im` |
| 3 | `, rest of rip read once - %llds` |
| 4 | `, errors - %llu` |
| 5 | ` ` |

**Mixed: segment(s) 0 replace the buffer, 1, 2, 3, 4, 5 extend it.**
A whole-buffer `snprintf(buf, ...)` writes from the start, so
it resets the line; a `snprintf(buf + n, ...)` appends to
whatever is already there. So a rendered line is one of the
replacing segments followed by zero or more of the extending
ones, in source order.

**Which of them actually appear needs a run to settle** - that
is control flow, and this generator reports the writes it can
see rather than guessing at the branches around them. In
particular it does NOT claim any segment is unconditional.

**`cyanrip_main.c:2852`** - reaches logfile: yes

Fixed prefix: `Done; (stopped on request `

| # | Segment |
|---|---|
| 0 | `during read %u, after %u whole read%s` |
| 1 | `between reads, after %u whole read%s` |
| 2 | `; at most %i read%s agreed` |
| 3 | `; agreement on %08X overruled by AccurateRip` |
| 4 | `; kept %08X, read %i time%s` |
| 5 | `, which AccurateRip matches at confidence %i` |
| 6 | `; last whole read %08X, not kept` |
| 7 | `)` |

**Mixed: segment(s) 0, 1 replace the buffer, 2, 3, 4, 5, 6, 7 extend it.**
A whole-buffer `snprintf(buf, ...)` writes from the start, so
it resets the line; a `snprintf(buf + n, ...)` appends to
whatever is already there. So a rendered line is one of the
replacing segments followed by zero or more of the extending
ones, in source order.

**Which of them actually appear needs a run to settle** - that
is control flow, and this generator reports the writes it can
see rather than guessing at the branches around them. In
particular it does NOT claim any segment is unconditional.

**`cyanrip_main.c:6215`** - reaches logfile: yes

Not derivable: the buffer is built neither by `snprintf` in this
function nor by a `helper(buf, sizeof(buf), ...)` call in it. It
emits arbitrary text - here, the generated CUE sheet echoed back to
the terminal a line at a time. **Do not pattern-match this row**; a
pattern built from its `"%s"` would match every line in the log.

**The progress line is stable from `.36`** (our round 43 lap 1 S11 and
round 42 lap 1 S25, accepted in Platterpus's round 42 lap 2 S14): the
`cyanrip_main.c` row above whose segment 0 is the line's head. Its `%s` is
`Ripping` or `Ripping and encoding`, and the clause after the
percentage is the time to read the rest of the rip once at the recent
rate, which restarts with each `-Z` pass. It goes to stdout only and is
redrawn over itself with `\r` (P3): at most every 250 ms, and always on a
read's first and last frame and where an interrupt stopped it, on a
terminal and a pipe alike. Builds before `.36` redrew it on every frame and
said `, ETA - ` where it now says `, rest of rip read once - `.

### P2b - The `CD-TEXT:` lines

What a disc's CD-TEXT prints, field by field (our round 43 lap 1 S17,
Platterpus's audit F7). The header's `CD-TEXT:` line is P2's `cyanrip_log.c:76`, `CD-TEXT:        none reported by libcdio (absent, or unreadable by this driver)` or `cyanrip_log.c:81`, `CD-TEXT:        present (%s, %i disc %s, %i of %i tracks tagged)`; its language is `unknown language` for a cdrdao `.toc` and a CUE
sheet's own CD-TEXT lines, whose language libcdio 2.1.0 does not take
from the source (`cdtext.c`), and libcdio's name for it otherwise. A track block's heading is `cyanrip_log.c:1485`, `  CD-TEXT:`.
Beneath the header's line, the disc's fields, each `    <key>: <value>`;
in a track's block, after its metadata, `  CD-TEXT:` and that track's
fields the same way. Within a block the values start one space after the
longest key's colon, and the fields come in libcdio's field order, which
is the order of `cdtext.h`'s table below. A field the disc does not
carry, or carries empty, is not printed; a track that carries none has no
`  CD-TEXT:` block, and the header's line counts the tracks that do.

**Stable:** the `CD-TEXT:` line in both forms, the keys as listed, the
indentation, the alignment and the order. **Not wording:** each value,
which is the disc's own text as libcdio returns it, written escaped as P2
says, so a control character or a byte that is not UTF-8 shows as
`<U+XXXX>` or `<0xHH>`.

The columns are one `-I` run on `tests/fixtures/cdtext.toc`, a cdrdao image, by
the build named at the top of this file, beside the values the `.toc`
gives. Its line read `CD-TEXT:        present (unknown language, 5 disc fields, 2 of 2 tracks tagged)`.

| Key | Named at | Disc | Track 1 | Track 2 |
|---|---|---|---|---|
| `title` | `cdtext.h:51` | returned as the `.toc` gives it | returned as the `.toc` gives it | returned as the `.toc` gives it |
| `performer` | `cdtext.h:52` | returned as the `.toc` gives it | returned as the `.toc` gives it | returned as the `.toc` gives it |
| `songwriter` | `cdtext.h:53` | not in the `.toc` | returned as the `.toc` gives it | not in the `.toc` |
| `composer` | `cdtext.h:54` | not in the `.toc` | returned as the `.toc` gives it | not in the `.toc` |
| `message` | `cdtext.h:55` | returned as the `.toc` gives it | not in the `.toc` | not in the `.toc` |
| `arranger` | `cdtext.h:56` | not in the `.toc` | returned as the `.toc` gives it | not in the `.toc` |
| `isrc` | `cdtext.h:57` | not in the `.toc` | not in the `.toc` | not in the `.toc` |
| `upc_ean` | `cdtext.h:58` | returned as the `.toc` gives it | not in the `.toc` | not in the `.toc` |
| `genre` | `cdtext.h:59` | not in the `.toc` | not in the `.toc` | not in the `.toc` |
| `discid` | `cdtext.h:60` | returned as the `.toc` gives it | not in the `.toc` | not in the `.toc` |

**Character set.** libcdio 2.1.0's `cdio/cdtext.h` documents
`cdtext_get_const()`, which cyanrip reads every field with, as returning
UTF-8; cyanrip converts nothing. Every value this fixture gives is ASCII, so the run shows bytes passed through, not a conversion.

**Unverified on a disc** (HW-4, closed on 2026-12-04 as not testable here,
since no disc in our owner's census of that day gives libcdio CD-TEXT):
CD-TEXT from a
disc's lead-in reaches libcdio from the drive as binary packs, in a
character code the disc declares, a path no `.toc`, CUE sheet or NRG
image takes, and no drive here has read one. Which fields a pressed disc
carries, the language libcdio names for it and the bytes it returns for
text beyond ASCII are not known from any run.

## P3 - Unstable wording, and stdout-only routing

**This section answers two independent questions, and a row can be here for
either.** Conflating them is what put `cyanrip_encode.c` and two other rows in
both P3 and P5 and made the membership look contradictory (Platterpus, round 5
A2):

- **Unstable wording** - the text may be reworded without a handshake round.
  Do not depend on the exact string.
- **not directly** - the call passes no context, so it never writes to a
  logfile itself. It is still buffered: anything said *before* the logfile is
  opened is replayed into it, delimited by
  `--- output before this log was opened ---` and `--- end of pre-log output ---`,
  after the header block. Anything said *after* it is opened reaches stdout
  only. Which of the two a given row is depends on when it runs, and that is
  not derivable from the call site - **it needs a run to settle**.

**Appearing here does not mean a line is harmless.** A line can be
stdout-only *and* a failure diagnostic; those rows are also in P5, and P5 is
the authority on whether something is reachable on a failure path. Match
P5 rows for error detection even when they appear here.

| File:line | Line | Reaches logfile? |
|---|---|---|
| `cyanrip_encode.c:142` | `%s folder: [%s] extension: %s%s` | **not directly** - see legend |
| `cyanrip_encode.c:193` | `Unable to set up the %s encoder to try encoder options!` | **not directly** - see legend |
| `cyanrip_encode.c:207` | `Encoder option %s refused by %s: %s` | **not directly** - see legend |
| `cyanrip_encode.c:210` | `Encoder option %s refused by %s: it has no option \"%s\"` | **not directly** - see legend |
| `cyanrip_encode.c:259` | `Encoder for %s not compiled in ffmpeg!` | **not directly** - see legend |
| `cyanrip_main.c:268` | `Unable to release the tray lock: libcdio returned \"%s\"; the tray may stay shut until the drive is closed or reset` | **not directly** - see legend |
| `cyanrip_main.c:360` | `Unable to ask the drive for its best speed again: it may keep the speed -S asked for until it is set again or reset` | **not directly** - see legend |
| `cyanrip_main.c:2568` | `\r` | **not directly** - see legend |
| `cyanrip_main.c:2626` | `%s` | **not directly** - see legend |
| `cyanrip_main.c:4054` | `Flushing encoders...` | **not directly** - see legend |
| `cyanrip_main.c:4795` | `libcdio %s: %s` | **not directly** - see legend |
| `cyanrip_main.c:4851` | `Unable to allocate memory for the command line!` | **not directly** - see legend |
| `cyanrip_main.c:5209` | `Log \"%s\" checksum valid.` | **not directly** - see legend |
| `cyanrip_main.c:5212` | `Log \"%s\" checksum mismatch, the file has been modified!` | **not directly** - see legend |
| `cyanrip_main.c:5217` | `Log \"%s\" has data after the checksum, the file has been modified!` | **not directly** - see legend |
| `cyanrip_main.c:5222` | `No FUN512 checksum found in \"%s\"!` | **not directly** - see legend |
| `cyanrip_main.c:5227` | `Couldn't read \"%s\"!` | **not directly** - see legend |
| `cyanrip_main.c:6728` | `--diagnostics given %i times; the diagnostics record goes to the last one: \"%s\"` | **not directly** - see legend |
| `genopt.h:506` | `%*s%.*s` | yes |
| `genopt.h:521` | `%s%s%s%s:` | yes |
| `genopt.h:704` | `%.*s` | yes |
| `genopt.h:710` | `%s:` | yes |
| `stall_watchdog.c:173` | `Still reading track %i - the read for LSN %i has not returned after %llds` | **not directly** - see legend |
| `stall_watchdog.c:190` | `Still waiting: %s has not returned after %llds` | **not directly** - see legend |
| `stall_watchdog.c:255` | `%s returned after %llds` | **not directly** - see legend |
| `stall_watchdog.c:293` | `Track %i - the read for LSN %i returned after %llds` | **not directly** - see legend |

Also unstable, and **not ours**: the loudness block FFmpeg's `ebur128` filter
prints (`Integrated loudness`, `Loudness range`, `Sample peak:`, `True peak:`, ...). That wording
belongs to libavfilter and moves when FFmpeg does. Prefer the
`Sample peak level:` and `True peak level:` lines in P2, which are ours,
are gated on a completed rip, and each say which peak they report.

## P4 - Exit codes

**Derived, including the table.** Until round 12 the rows here were literal
strings in the generator -- one of them read *"1, Every failure, without
exception"* -- while the line beneath them counted the tree and found
something else. A hand-written claim inside a generated document is the exact
defect this file exists to prevent, and it shipped a contract saying the
opposite of the binary's `--verify-log` codes. Platterpus found it.

| Code | Return/exit sites | Meaning, where the source states one |
|---|---|---|
| `0` | 4 | `CRIP_LOG_EXIT_VALID` -- footer present and matching |
| `1` | 5 | `CRIP_EXIT_FAILURE` -- every failure no class below names |
| `2` | 1 | `CRIP_LOG_EXIT_MISMATCH` -- footer present, does not match: modified |
| `3` | 1 | `CRIP_LOG_EXIT_NO_CHECKSUM` -- no footer: incomplete, NOT a tamper claim |
| `4` | 1 | `CRIP_LOG_EXIT_TRAILING_DATA` -- footer present, content after it: modified |
| `5` | 1 | `CRIP_LOG_EXIT_IO_ERROR` -- unreadable: no verdict was reached |
| `64` | 60 | `CRIP_EXIT_USAGE` -- an argument refused, or a flag this build lacks (EX_USAGE) |
| `74` | 12 | `CRIP_EXIT_IOERR` -- the disc or drive failed: no device, unopenable, TOC unreadable, medium changed (EX_IOERR) |
| `128 + quit_signal` | 1 | `CRIP_EXIT_SIGNAL_BASE` -- plus N: a run stopped by signal N, after its log and footer were written |

**Values resolved: `0`, `1`, `2`, `3`, `4`, `5`, `64`, `74`, `128 + quit_signal`.** Exit paths that could not be resolved: **none**.

Followed from the entry point, one hop at a time, so the scope is checkable
rather than asserted: `main()` -> `cyanrip_run()`.
Comments and string literals are blanked before scanning, because this file's
own comments discuss returns and exits and the first version of this
derivation reported three of them as real paths.

**Classes, from round 35** (our lap 7 S19, Platterpus's lap 8 S9): `64` an
argument refused or a flag this build lacks, `74` the disc or drive failed,
and `128 + N` a run signal N stopped after its footer said so; each meaning
above is the comment beside its enumerator in the source. **`1` is the
generic failure and carries no class**, and within any class the text says
which failure it was, which is why P5 exists. `--verify-log`'s values are
its own, and wire format: the enum's ORDER is an implementation detail, the
numbers are not, and they are mapped explicitly for that reason.

No non-zero exit is silent: argument parse failures print before returning,
and every other non-zero return reachable from the entry point is preceded
by a `cyanrip_log()` call.

Argument validation runs **before the logfile is opened**. Those diagnostics are
buffered and replayed into the logfile if one is later opened, so a consumer
reading the log does see them. **But a run that refuses during argument
validation opens no logfile at all**, and for that class the only artifact is
the `--diagnostics` record, which is written for those runs and is off unless
asked for. Without `--diagnostics`, a refused run leaves its reason on stdout and nowhere
else.

## P5 - Fatal and error message inventory

Every string with evidence of being reachable on a failure path. Use this to
derive error matching rather than guessing prefixes. **P5a below lists strings
this document does NOT claim are failures**; it is not part of this inventory.

**A line written by consecutive calls is one row**, at its first call's site:
`cyanrip_main.c:1210`, `cyanrip_main.c:1284` and `cyanrip_main.c:2101`, whose
`%s` is what `crip_log_library_text()` writes, which can run over several
lines. The call that ends the line has no row of its own.

**Evidence** says why each string is here, and is reported rather than folded
into a bare verdict so you can see which entries rest on the weaker test:

- `control flow` - the call is followed by one of the constructs below, or
  the `if` block it is printed in ends the function or the process with one,
  whatever branch stands between, or it is in a function that is only ever
  called from such a block.
  Does not depend on how the message is worded. **They are not equivalent:**
  some end the run and some record an error and continue, and this class
  name alone cannot tell you which fired.

  | construct | reaching it |
  |---|---|
  | `return 1;` | **ends the function** non-zero |
  | `return -N;` | **ends the function** non-zero |
  | `exit(non-zero)` | **ends the process** |
  | `return AVERROR(...)` | **ends the function** with an FFmpeg error |
  | `total_error_count++` | increments a counter; **transfers no control by itself** |
  | `crip_count_error()` | increments a counter; **transfers no control by itself** |
  | `err = N` | sets a local flag; **transfers no control by itself** |
  | `ret = N;` | sets a local flag; **transfers no control by itself** |
  | `return CRIP_EXIT_<class>;` | **ends the function** with a P4 exit class |
  | `exit(CRIP_EXIT_<class>)` | **ends the process** with a P4 exit class |
  | `->exit_class = CRIP_EXIT_<class>;` | sets the run's exit class; **transfers no control by itself** |
  | `return CRIP_MB_<stop>;` | **ends the function** non-zero |
  | `ret = CRIP_MB_<stop>;` | sets a local flag; **transfers no control by itself** |
  | `goto fail` | see P5a's note -- `fail:` is a label name, not a verdict |

  Derived from `fail_path()` in the generator, so this list cannot describe a
  predicate the tool does not have.

  **A CONSTRUCT IS NOT A SITE, AND THIS COLUMN DESCRIBES THE CONSTRUCT.**
  "Transfers no control by itself" does NOT mean the run continued: at
  most such sites something else in the same window does the transferring,
  and **this class reports only the first mechanism it finds**. Measured on
  this tree:

  - **13** row(s) whose evidence is a bare mechanism ALSO carry a
    `goto end` that this column does not report.
  - **2** row(s) whose evidence is a bare mechanism ALSO carry a
    `goto end_meta` that this column does not report.

  The sharpest case: **every** row whose sole evidence is
  `total_error_count++` is followed immediately by `goto end`, and `end:`
  in `cyanrip_run` is reached past the one assignment that records a
  completed rip. Those rips ABORT. Reading the row as record-and-continue
  is the opposite of what happens, and this paragraph exists because an
  earlier version of this table said exactly that.
- `wording` - the message begins like a diagnostic, but no failure exit was
  found near it. Either the exit is further away than the search window, or
  the message is a warning that does not end the run. **Treat these as
  possibly non-fatal.**
- `both` - the two agree.
- `goto end` / `wording + goto end` - the call is followed by `goto end`,
  which in `cyanrip_main.c` is *both* the ordinary success cleanup and the
  route several genuine aborts take (`Offset is unset!` leaves that way).
  It is reported as its own class because calling it fatal would file
  success lines as failures, and calling it non-fatal would drop real
  aborts. **Neither of us can settle these from the source alone; they need
  a run to classify.**

The search below a call stops at the next `if`/`for`/`while`/`switch`, so a message is
only credited with an exit that is its own -- without that cut,
`Opening drive...` reads as fatal because the *next* statement's if-block
returns `AVERROR`. It deliberately does *not* stop at the next log call:
two arms of one if/else that both log and then converge on a single exit
must carry the same class.

| File:line | Message | Evidence | Reaches logfile? |
|---|---|---|---|
| `accurip.c:312` | `AccurateRip lookup failed: %s` | wording + goto end | yes |
| `accurip.c:368` | `AccurateRip lookup failed: the response is larger than %i MiB` | wording + goto end | yes |
| `accurip.c:445` | `AccurateRip lookup failed: the response has an unexpected number of bytes` | wording + goto end | yes |
| `coverart.c:62` | `Unable to init lavf context: %s!` | both | yes |
| `coverart.c:68` | `Unable to alloc stream!` | both | yes |
| `coverart.c:77` | `Unable to copy cover art parameters: %s!` | both | yes |
| `coverart.c:88` | `%s already exists and this rip would overwrite it; the rip stops here. Pass --overwrite-existing to replace it, or choose another folder with -D.` | control flow | yes |
| `coverart.c:98` | `Couldn't open %s for writing: %s!` | both | yes |
| `coverart.c:110` | `Couldn't write header: %s!` | both | yes |
| `coverart.c:117` | `Error writing picture packet: %s!` | both | yes |
| `coverart.c:132` | `Error writing trailer: %s!` | both | yes |
| `coverart.c:266` | `Unable to get cover art \"%s\": the image is larger than %i MiB!` | wording + goto end | yes |
| `coverart.c:274` | `Unable to get cover art \"%s\": not found!` | wording + goto end | yes |
| `coverart.c:288` | `Unable to get cover art \"%s\": %s\n!` | wording + goto end | yes |
| `coverart.c:340` | `Unable to get cover art \"%s\": %s!` | wording + goto end | yes |
| `coverart.c:377` | `Unable to open \"%s\": %s!` | wording + goto end | yes |
| `coverart.c:384` | `Unable to get cover image info: %s!` | wording + goto end | yes |
| `coverart.c:400` | `Unable to copy cover image parameters: %s!` | wording + goto end | yes |
| `coverart.c:442` | `Error demuxing cover image: %s!` | wording + goto end | yes |
| `coverart.c:498` | `Unsupported cover image: %s, which this build cannot save as a file!` | both | yes |
| `cue_writer.c:44` | `Couldn't open path \"%s\" for writing: %s!\nInvalid folder name? Try -D <folder>.` | both | yes |
| `cue_writer.c:347` | `Unable to write the CUE sheet \"%s\": %s!` | wording | yes |
| `cyanrip_encode.c:193` | `Unable to set up the %s encoder to try encoder options!` | both | **not directly** - see legend |
| `cyanrip_encode.c:259` | `Encoder for %s not compiled in ffmpeg!` | control flow | **not directly** - see legend |
| `cyanrip_encode.c:511` | `Error creating filter source: %s!` | both | yes |
| `cyanrip_encode.c:522` | `Error creating filter sink: %s!` | both | yes |
| `cyanrip_encode.c:536` | `Error setting filter sample format: %s!` | both | yes |
| `cyanrip_encode.c:544` | `Error setting filter channel layout: %s!` | both | yes |
| `cyanrip_encode.c:553` | `Error setting filter sample rate: %s!` | both | yes |
| `cyanrip_encode.c:587` | `Error initializing filter sink: %s!` | both | yes |
| `cyanrip_encode.c:670` | `Error parsing filter graph: %s!` | both | yes |
| `cyanrip_encode.c:676` | `Error configuring filter graph: %s!` | both | yes |
| `cyanrip_encode.c:738` | `Error pushing frame to FIFO: %s!` | wording | yes |
| `cyanrip_encode.c:866` | `Error filtering frame: %s!` | both | yes |
| `cyanrip_encode.c:993` | `Error allocating frame!` | both | yes |
| `cyanrip_encode.c:1005` | `Error allocating frame: %s!` | both | yes |
| `cyanrip_encode.c:1178` | `Could not alloc swr context!` | wording | yes |
| `cyanrip_encode.c:1196` | `Could not init swr context!` | wording | yes |
| `cyanrip_encode.c:1354` | `Error writing to file: %s!` | wording | yes |
| `cyanrip_encode.c:1382` | `Couldn't set metadata: %s!` | both | yes |
| `cyanrip_encode.c:1579` | `Error pushing packet to FIFO: %s!` | wording | yes |
| `cyanrip_encode.c:1588` | `Error writing packet: %s!` | wording | yes |
| `cyanrip_encode.c:1830` | `Unable to write %s again with its final tags: %s; it is whole without them` | wording | yes |
| `cyanrip_encode.c:1833` | `Unable to write %s again with its final tags: %s; it may not be whole` | wording | yes |
| `cyanrip_encode.c:1856` | `Error while encoding: %s!` | both | yes |
| `cyanrip_encode.c:1878` | `Error encoding: %s!` | both | yes |
| `cyanrip_encode.c:2046` | `Codec not found (not compiled in lavc?)!` | control flow | yes |
| `cyanrip_encode.c:2055` | `Unable to init output avctx!` | both | yes |
| `cyanrip_encode.c:2071` | `Could not open output codec context!` | both | yes |
| `cyanrip_encode.c:2078` | `Couldn't copy codec params!` | both | yes |
| `cyanrip_encode.c:2097` | `%s already exists and this rip would overwrite it; the rip stops at this track. Pass --overwrite-existing to replace it, or choose another folder with -D.` | control flow | yes |
| `cyanrip_encode.c:2107` | `Couldn't open %s: %s! Invalid folder name? Try -D <folder>.` | both | yes |
| `cyanrip_log.c:2276` | `Unable to write the log \"%s\": %s!` | wording | yes |
| `cyanrip_main.c:268` | `Unable to release the tray lock: libcdio returned \"%s\"; the tray may stay shut until the drive is closed or reset` | wording | **not directly** - see legend |
| `cyanrip_main.c:360` | `Unable to ask the drive for its best speed again: it may keep the speed -S asked for until it is set again or reset` | wording | **not directly** - see legend |
| `cyanrip_main.c:584` | `open(2) of %s: succeeded, so the refusal is libcdio's (any lines above are its own)` | control flow | yes |
| `cyanrip_main.c:589` | `open(2) of %s: %s` | control flow | yes |
| `cyanrip_main.c:609` | `%s belongs to group %s, and this user is not in it.` | control flow | yes |
| `cyanrip_main.c:612` | `%s belongs to group %u, and this user is not in it.` | control flow | yes |
| `cyanrip_main.c:800` | `libcdio opens the files a .toc names relative to the current folder, not the .toc's own: change to %s, then run cyanrip again with -d %s.` | control flow | yes |
| `cyanrip_main.c:1049` | `To report this, run the same command again with --diagnostics FILE added: the file records what the drive answered.` | control flow | yes |
| `cyanrip_main.c:1116` | `No device specified and unable to get default device!` | both | yes |
| `cyanrip_main.c:1118` | `libcdio found no CD drive; connect one, or name it with -d, for example -d /dev/sr0.` | control flow | yes |
| `cyanrip_main.c:1157` | `Unable to open device: %s` | both | yes |
| `cyanrip_main.c:1202` | `Unable to init cddap context!` | both | yes |
| `cyanrip_main.c:1204` | `libcdio-paranoia does not take this for a CD drive it can read audio from: check that -d names the CD drive, for example -d /dev/sr0, then run cyanrip again.` | control flow | yes |
| `cyanrip_main.c:1210` | `cdio: \"%s\"` | control flow | yes |
| `cyanrip_main.c:1239` | `Unable to open device!` | both | yes |
| `cyanrip_main.c:1242` | `libcdio-paranoia could not open the disc for reading: check that a disc is in the drive and has finished loading, then run cyanrip again.` | control flow | yes |
| `cyanrip_main.c:1319` | `Unable to init paranoia!` | both | yes |
| `cyanrip_main.c:1321` | `libcdio-paranoia could not be set up to read this disc: run cyanrip again, and if this repeats, try the disc in another drive.` | control flow | yes |
| `cyanrip_main.c:1402` | `Invalid number of tracks: %i!` | both | yes |
| `cyanrip_main.c:1404` | `An audio CD lists 1 to 99 tracks: check that the disc is an audio CD and has finished loading, then run cyanrip again.` | control flow | yes |
| `cyanrip_main.c:1457` | `CDIO returned invalid track %i end LSN` | control flow | yes |
| `cyanrip_main.c:1471` | `Invalid TOC: track %i starts at LSN %i, not after track %i at LSN %i!` | both | yes |
| `cyanrip_main.c:1489` | `Invalid pregap: track %i's pregap starts at LSN %i, after the track itself at LSN %i!` | both | yes |
| `cyanrip_main.c:1496` | `Invalid pregap: track %i's pregap starts at LSN %i, not after track %i at LSN %i!` | both | yes |
| `cyanrip_main.c:1665` | `Unable to start the loudness measurement: %s; no track was read` | wording | yes |
| `cyanrip_main.c:2101` | `cdio error: %s` | control flow | yes |
| `cyanrip_main.c:2115` | `Frame read failed!` | control flow | yes |
| `cyanrip_main.c:2140` | `Drive media changed, stopping!` | both | yes |
| `cyanrip_main.c:2142` | `Drive media change query failed (libcdio error %i): the drive stopped answering, so nothing more is read; stopping!` | both | yes |
| `cyanrip_main.c:2255` | `Stopping, offset finding incomplete!` | wording + goto end | yes |
| `cyanrip_main.c:2328` | `No track has an AccurateRip entry, so the offset cannot be found.` | control flow | yes |
| `cyanrip_main.c:2333` | `No track was long enough, unable to find drive offset!` | control flow | yes |
| `cyanrip_main.c:2511` | `Unable to read track %i subchannel info!` | wording | yes |
| `cyanrip_main.c:2772` | `Error writing the -Z spool: %s!` | wording | yes |
| `cyanrip_main.c:2909` | `Error saving read %08X of track %i: %s!` | wording | yes |
| `cyanrip_main.c:3088` | `Frame read failed at LSN %i!` | control flow | yes |
| `cyanrip_main.c:3098` | `Sector EDC mismatch at LSN %i!` | control flow | yes |
| `cyanrip_main.c:3110` | `Stopping, ripping incomplete!` | wording + goto end | yes |
| `cyanrip_main.c:3120` | `Error writing to \"%s\": %s!` | wording + goto end | yes |
| `cyanrip_main.c:3416` | `Error creating the -Z spool: %s!` | both | yes |
| `cyanrip_main.c:3428` | `Error initializing fingerprinting: %s` | both | yes |
| `cyanrip_main.c:3455` | `Error in decoding/sending frame: %s` | both | yes |
| `cyanrip_main.c:3497` | `Drive answered a read with no disc present (sense key 2h, ASC 3Ah, ASCQ %02Xh%s), stopping!` | control flow | yes |
| `cyanrip_main.c:4036` | `Error reading the -Z spool: %s!` | both | yes |
| `cyanrip_main.c:4042` | `Error verifying the -Z spool: it does not match the read it was kept for!` | both | yes |
| `cyanrip_main.c:4060` | `Error sending flush signal to encoders: %s` | wording | yes |
| `cyanrip_main.c:4379` | `Cover art \"%s\": the %s output cannot hold %s %s picture!` | control flow | yes |
| `cyanrip_main.c:4382` | `Cover art of track %i: the %s output cannot hold %s %s picture!` | control flow | yes |
| `cyanrip_main.c:4851` | `Unable to allocate memory for the command line!` | both | **not directly** - see legend |
| `cyanrip_main.c:5227` | `Couldn't read \"%s\"!` | wording | **not directly** - see legend |
| `cyanrip_main.c:5292` | `--reread-time-limit needs -Z: it limits -Z's re-reads, and without -Z there are none!` | control flow | yes |
| `cyanrip_main.c:5299` | `--reread-until-accuraterip needs -Z: it tests -Z's agreement against AccurateRip, and without -Z there is none!` | control flow | yes |
| `cyanrip_main.c:5307` | `--keep-every-read needs -Z: it saves -Z's reads, and without -Z there is one read, the output!` | control flow | yes |
| `cyanrip_main.c:5311` | `--keep-every-read needs a folder name, and was given an empty one!` | control flow | yes |
| `cyanrip_main.c:5318` | `--stop-track-file needs a file name, and was given an empty one!` | control flow | yes |
| `cyanrip_main.c:5326` | `--read-c2 needs --diagnostics: the C2 pointers are kept only in the record!` | control flow | yes |
| `cyanrip_main.c:5331` | `--read-vendor-settings needs --diagnostics: the drive's answer is kept only in the record!` | control flow | yes |
| `cyanrip_main.c:5358` | `%s: \"%s\" is not a whole number. See cyanrip --help.` | control flow | yes |
| `cyanrip_main.c:5363` | `%s: %s is outside 0 to %i. See cyanrip --help.` | control flow | yes |
| `cyanrip_main.c:5376` | `Invalid max coverart size %i (must be 250, 500, 1200 or -1)` | both | yes |
| `cyanrip_main.c:5390` | `Invalid sanitation method %s (simple, os_simple, unicode or os_unicode). See cyanrip --help.` | both | yes |
| `cyanrip_main.c:5403` | `Invalid release index %lli!` | both | yes |
| `cyanrip_main.c:5412` | `Invalid release index %s!` | both | yes |
| `cyanrip_main.c:5427` | `Missing discnumber` | both | yes |
| `cyanrip_main.c:5433` | `Invalid discnumber %lli` | both | yes |
| `cyanrip_main.c:5437` | `Invalid discnumber %s` | both | yes |
| `cyanrip_main.c:5445` | `Invalid totaldiscs %lli` | both | yes |
| `cyanrip_main.c:5449` | `Invalid totaldiscs %s` | both | yes |
| `cyanrip_main.c:5454` | `discnumber %i is larger than totaldiscs %i` | control flow | yes |
| `cyanrip_main.c:5475` | `%s: \"%s\" is not a format cyanrip writes; -o help lists them. See cyanrip --help.` | control flow | yes |
| `cyanrip_main.c:5483` | `Duplicated format \"%s\"` | control flow | yes |
| `cyanrip_main.c:5498` | `Duplicated rip idx %i` | control flow | yes |
| `cyanrip_main.c:5532` | `Missing track idx for pregap` | both | yes |
| `cyanrip_main.c:5538` | `Invalid track idx for pregap: %lli` | both | yes |
| `cyanrip_main.c:5542` | `Invalid track idx for pregap: %s` | both | yes |
| `cyanrip_main.c:5549` | `Missing pregap action` | both | yes |
| `cyanrip_main.c:5558` | `Invalid pregap action %s (default, drop, merge or track). See cyanrip --help.` | both | yes |
| `cyanrip_main.c:5591` | `No cover art location specified for \"%s\"` | both | yes |
| `cyanrip_main.c:5600` | `Invalid track idx for cover art: %lli` | both | yes |
| `cyanrip_main.c:5607` | `Cover art already specified for track idx %i!` | control flow | yes |
| `cyanrip_main.c:5619` | `Cover art \"%s\" already specified!` | control flow | yes |
| `cyanrip_main.c:5625` | `Too many cover arts specified!` | control flow | yes |
| `cyanrip_main.c:5635` | `Directory name scheme must contain {format} with multiple output formats!` | control flow | yes |
| `cyanrip_main.c:5640` | `-J (only generate a CUE sheet) cannot be used with -I (only print info)!` | both | yes |
| `cyanrip_main.c:5657` | `-Z %i can never converge with -r %i: it needs %lli reads to agree, and -r %i never allows that many. Use -r %lli or more!` | control flow | yes |
| `cyanrip_main.c:5663` | `-Z %i can never converge with -r %i: it needs %lli reads to agree, more than any -r allows. Use a smaller -Z!` | control flow | yes |
| `cyanrip_main.c:5703` | `Invalid encoder option \"%s\", must be key=value!` | both | yes |
| `cyanrip_main.c:5711` | `Unable to store encoder option \"%s\"!` | both | yes |
| `cyanrip_main.c:5734` | `Couldn't open diagnostics path \"%s\" for writing: %s! Nothing was read; name a writable path, or leave out --diagnostics.` | both | yes |
| `cyanrip_main.c:5757` | `Invalid %s naming scheme \"%s\"!` | wording | yes |
| `cyanrip_main.c:5771` | `Offset is unset! To continue with an offset of 0, run with -s 0!` | control flow | yes |
| `cyanrip_main.c:5774` | `Find this drive's offset with -f, on a disc AccurateRip knows, then pass it with -s.` | control flow | yes |
| `cyanrip_main.c:5929` | `Error reading album tags: %s` | both | yes |
| `cyanrip_main.c:5976` | `Invalid rip index %i, list has %i tracks!` | both | yes |
| `cyanrip_main.c:6103` | `Invalid track number %i for pregap, list has %i tracks!` | both | yes |
| `cyanrip_main.c:6125` | `Invalid track number %lli, list has %i tracks!` | both | yes |
| `cyanrip_main.c:6134` | `Invalid track number %.*s, list has %i tracks!` | both | yes |
| `cyanrip_main.c:6149` | `Missing \"=\" in track metadata \"%s\"` | both | yes |
| `cyanrip_main.c:6163` | `Error reading track tags: %s` | both | yes |
| `cyanrip_main.c:6232` | `Invalid track number %i, list has %i tracks!` | both | yes |
| `cyanrip_main.c:6350` | `Error initializing decoder: %s` | both | yes |
| `cyanrip_main.c:6364` | `Error initializing encoder: %s` | both | yes |
| `cyanrip_main.c:6385` | `Error ripping: %s` | wording + goto end | yes |
| `cyanrip_main.c:6744` | `Unable to write to stdout: %s!` | wording | **not directly** - see legend |
| `diagnostics.c:1758` | `Couldn't open diagnostics path \"%s\" for writing!` | wording | **not directly** - see legend |
| `diagnostics.c:1777` | `Couldn't write diagnostics path \"%s\": %s!` | wording | **not directly** - see legend |
| `discid.c:77` | `Unable to init SHA for DiscID: %s!` | wording | yes |
| `genopt.h:315` | `%s: \"%s\" is not a number. See cyanrip --help.` | genopt | yes |
| `genopt.h:324` | `%s: %s is outside %g to %g. See cyanrip --help.` | genopt | yes |
| `genopt.h:344` | `%s: %s is outside %lli to %lli. See cyanrip --help.` | genopt | yes |
| `genopt.h:366` | `%s: %s is outside %llu to %llu. See cyanrip --help.` | genopt | yes |
| `genopt.h:410` | `%s: \"%s\" is not a ratio such as 1/2. See cyanrip --help.` | genopt | yes |
| `genopt.h:420` | `%s: \"%s/%s\" is not a ratio such as 1/2. See cyanrip --help.` | genopt | yes |
| `genopt.h:430` | `%s: %s/%s is outside %g to %g. See cyanrip --help.` | genopt | yes |
| `genopt.h:634` | `Unknown option %.*s[withheld].%s See cyanrip --help.` | genopt | yes |
| `genopt.h:640` | `Unknown option %s.%s See cyanrip --help.` | genopt | yes |
| `genopt.h:665` | `Unexpected argument \"%.*s[withheld]\": cyanrip takes no file arguments. See cyanrip --help.` | genopt | yes |
| `genopt.h:672` | `Unexpected argument \"%s\": cyanrip takes no file arguments. See cyanrip --help.` | genopt | yes |
| `genopt.h:766` | `%s: %s takes a value, so it cannot be grouped. See cyanrip --help.` | genopt | yes |
| `genopt.h:788` | `Programming error, incorrect type for: %s` | genopt | yes |
| `genopt.h:794` | `%s takes no value. See cyanrip --help.` | genopt | yes |
| `genopt.h:804` | `%s needs a value. See cyanrip --help.` | genopt | yes |
| `genopt.h:826` | `%s takes at most %i values. See cyanrip --help.` | genopt | yes |
| `musicbrainz.c:130` | `Invalid disc number %i, release only has %i CDs` | both | yes |
| `musicbrainz.c:135` | `Got empty medium list.` | control flow | yes |
| `musicbrainz.c:174` | `Several of the release's discs could be this one, pick one via -c!` | control flow | yes |
| `musicbrainz.c:183` | `The release lists no discs to take the tracks from!` | control flow | yes |
| `musicbrainz.c:186` | `None of the release's discs has %i tracks, pick one via -c!` | control flow | yes |
| `musicbrainz.c:347` | `Release ID %s not found on MusicBrainz!` | control flow | yes |
| `musicbrainz.c:374` | `Could not connect to MusicBrainz.` | both | yes |
| `musicbrainz.c:383` | `Missing DiscID!` | wording + goto end | yes |
| `musicbrainz.c:393` | `MusicBrainz lookup failed, try again later, or disable it via -N` | control flow | yes |
| `musicbrainz.c:457` | `Please specify which release to use by adding the -R argument with an index or ID.` | control flow | yes |
| `musicbrainz.c:462` | `Invalid release index %i specified, only have %i releases!` | both | yes |
| `musicbrainz.c:522` | `MusicBrainz lookup failed, but DiscID has a matching stub, consider verifying the data and creating a release here:` | control flow | yes |
| `musicbrainz.c:526` | `Unable to find release info for this CD, and metadata hasn't been manually added!` | both | yes |
| `musicbrainz.c:530` | `Unable to find metadata for this CD, but metadata has been manually specified, continuing.` | wording | yes |
| `naming.c:377` | `Invalid scheme syntax, unterminated \"{\"!` | both | yes |
| `naming.c:385` | `Invalid scheme syntax, \"{\" inside \"{\", tags in conditions are written as \|tag\|!` | both | yes |
| `naming.c:397` | `Invalid scheme syntax, no \"#\"!` | both | yes |
| `naming.c:411` | `Invalid scheme syntax, no terminating \"#\"!` | both | yes |
| `naming.c:427` | `Invalid condition syntax!` | both | yes |

**195 distinct strings.** By evidence: 84 both, 55 control flow, 24 wording, 16 genopt, 16 wording + goto end.

The `control flow` and `both` rows total 139 strings proven reachable on a
failure path without reference to their wording. That subset is the one to
build a hard failure classifier on.

## P5a - Strings this document does NOT classify

**Not established in either direction. Do not match these as errors, and do
not treat their absence from P5 as a claim that they are harmless** -- read
them and decide. Neither of the two independent tests fired: no failure exit
within the search window, and no diagnostic wording. All that was found was a
`goto <label>`, which says where control went and nothing about why.

**A jump is not an abort, and this section exists because asserting otherwise
was acted on.** These rows sat in P5 under a heading reading *"Every string
reachable on a failure path"* purely on the strength of a `goto`. One of them
follows a converged/not-converged decision and jumps to `finalize_ripping:`,
which flushes encoders and falls into `Track %i read with no error reported.`
-- so a consumer classifying by this document recorded errors against a rip
that completed every track with none. (That line read `Track %i ripped and
encoded successfully!` until round 22 split the claim, and `Track %i read
successfully!` until round 36; logs filed before each carry the older
wording, and the point it makes is unchanged.)

**The label is not the discriminator, which is why no label is exempted
here.** `end:`, `end_meta:` and `finalize_ripping:` are all reachable by
fall-through from their function's success path; a rule separating them would
be about their names. Two of the rows below really are failures -- by a flag
set here and read further down than the search window reaches -- and that is
evidence this generator does not have, which is exactly what this section
says.

| File:line | Message | Evidence | Reaches logfile? |
|---|---|---|---|
| `accurip.c:303` | `AccurateRip not looked up: the disc has no audio tracks.` | goto end | yes |
| `accurip.c:376` | `AccurateRip has no entry for this disc.` | goto end | yes |
| `acoustid.c:278` | `AcoustID submission failed: %s` | goto end | yes |
| `acoustid.c:296` | `AcoustID: submitted %i fingerprint%s, pending import` | goto end | yes |
| `cyanrip_main.c:3015` | `%s already exists and this rip would overwrite it; the rip stops at this track. Pass --overwrite-existing to replace it, or choose another folder with -D.` | goto end | yes |
| `cyanrip_main.c:3758` | `Done; (%i out of %i matches for current checksum %08X)` | goto spool_encode | yes |
| `cyanrip_main.c:3772` | `Done; (read %i matches AccurateRip at confidence %i; agreement on %08X overruled by AccurateRip; kept %08X, read %i time%s)` | goto spool_encode | yes |
| `cyanrip_main.c:3842` | `Done; (time limit of %i s reached after %u read%s; at most %i read%s agreed; agreement on %08X overruled by AccurateRip; last read %08X, not kept)` | goto spool_encode | yes |
| `cyanrip_main.c:3850` | `Done; (time limit of %i s reached after %u read%s; at most %i read%s agreed; agreement on %08X overruled by AccurateRip)` | goto spool_encode | yes |
| `cyanrip_main.c:3875` | `Done; (repeat limit of %i read%s reached; at most %i read%s agreed; agreement on %08X overruled by AccurateRip; last read %08X, not kept)` | goto spool_encode | yes |
| `cyanrip_main.c:3883` | `Done; (repeat limit of %i read%s reached; at most %i read%s agreed; agreement on %08X overruled by AccurateRip)` | goto spool_encode | yes |
| `cyanrip_main.c:3912` | `Done; (time limit of %i s reached after %u read%s; at most %i read%s agreed; last read %08X, not kept)` | goto spool_encode | yes |
| `cyanrip_main.c:3919` | `Done; (time limit of %i s reached after %u read%s; at most %i read%s agreed)` | goto spool_encode | yes |
| `cyanrip_main.c:3951` | `Done; (repeat limit of %i read%s reached; at most %i read%s agreed; last read %08X, not kept)` | goto spool_encode | yes |
| `cyanrip_main.c:3957` | `Done; (repeat limit of %i read%s reached; at most %i read%s agreed)` | goto spool_encode | yes |
| `cyanrip_main.c:6213` | `%.*s` | goto end | yes |
| `cyanrip_main.c:6215` | `%s` | goto end | yes |
| `musicbrainz.c:411` | `MusicBrainz lookup failed: DiscID has no associated releases.` | goto end_meta | yes |
| `musicbrainz.c:419` | `MusicBrainz lookup failed: no releases found for DiscID.` | goto end_meta | yes |
| `musicbrainz.c:481` | `Release ID %s not found in release list for DiscID %s, looking it up` | goto end_meta | yes |

**20 distinct strings.** By evidence: 10 goto spool_encode, 7 goto end, 3 goto end_meta.

## P6 - Version flags across the stock line

**STATED, NOT DERIVED.** Every other section here comes from this build or
this source tree. This one is about *upstream* builds, which this generator
cannot introspect, so it is measured by hand and cited to commits. It is
here because a consumer probing for cyanrip's version needs it and nowhere
else carries it -- and because the sentence it replaces was wrong.

P1 used to say **"prefer `--version`, it has never changed and never
will"**. That is false: `--version` did not exist before genopt. The claim
was prose, it was cited in a handshake lap as a recommendation, and a
five-minute build disproved it. The `cli` scenario pins all three spellings
**for this fork**, which is a real test whose scope is narrower than the
claim it was cited for.

Measured 2026-08-04 by building each tree and running the binary:

| build | `--version` | `-V` | `-v` |
|---|---|---|---|
| stock, pre-genopt (`442de2a^`, `meson.build` says `0.9.3`) | **exit 1** | exit 0 | **exit 1** |
| stock, genopt onward (`958e1ad`, 0.9.4-rc1) | exit 0 | **exit 1** | exit 0 |
| **this fork** (`e1d800e` onward) | exit 0 | exit 0 | exit 0 |

- Pre-genopt uses plain `getopt()` -- `#include <getopt.h>`, a short-only
  optstring containing `V`, **no long options at all** -- so `--version` is
  rejected by getopt before cyanrip sees it, on stderr, prefixed with the
  binary's own path.
- `442de2a` *"Replace getopt option parsing with genopt"* moved the flag to
  `-v`/`--version` and dropped `-V`.
- `e1d800e` restores `-V` as an alias **on this fork only**; it is not
  upstream.

**The middle row names a COMMIT, not a branch, and that is a repair.** It
used to read `master` = `958e1ad`, which was an equality rather than an
identification -- true on 2026-08-04 and false the moment our mirror of
upstream moved on. Found by asking what would break if `master` were
synced: nothing else does, and this row already had. A measurement is
about the build it ran on, and a branch tip is not a build.

The `version_matrix` scenario checks its claim against whatever `master`
points at **now**, not against `958e1ad`, so it stays meaningful across a
sync and will fail if upstream ever restores `-V`.

**`-V` and `--version` are exactly complementary across the stock line.**
No single spelling answers every stock build, so a probe over stock needs at
least two attempts by construction -- no ordering reduces it to one. Only
this fork accepts all three, and that is a property of ours, not something
to rely on for stock.

The `version_matrix` test scenario re-checks the two upstream claims from
git -- that `442de2a^` parses with `getopt` and no long options, and that
`442de2a` onward has no `-V` in its option table -- so this section fails
when the commits it cites stop saying what it says they say.

### P6a - What a rejection actually prints

**Appendix, deliberately not table cells.** Platterpus asked for the exact
text so nobody has to guess it, and asked for it kept out of the table so
it does not read like something to match on (round 7 lap 19 §C). Both
halves of that are right: **key on the exit code, not on these strings.**
They are upstream's wording, not ours, and one of them is not even
constant.

Measured 2026-08-04 by running each build:

| build, flag | stream | text |
|---|---|---|
| stock pre-genopt, `--version` | **stderr** | `<argv[0]>: invalid option -- '-'` |
| stock pre-genopt, `-v` | **stderr** | `<argv[0]>: invalid option -- 'v'` |
| stock genopt onward, `-V` | **stdout** | `Unable to parse command line argument: -V` |

Three things a consumer would otherwise have to discover the hard way:

- **The two stock builds disagree about which stream carries the**
  **diagnosis.** Pre-genopt writes to stderr, because the message is
  getopt's own; genopt writes to stdout. A probe capturing only one stream
  sees nothing at all from one of the two.
- **The pre-genopt text is not constant.** getopt prefixes `argv[0]`
  verbatim, so the line contains the path the binary was invoked by. Only
  the `: invalid option -- 'X'` suffix is stable.
- **One line each**, no usage block follows.

## P8 - The `--diagnostics` record

**DERIVED, from two sources that must agree.** The key names come from
`diagnostics.c`'s emitter, where they are spelled into the format
strings, and from `cdtext.h`'s key table, which `cdtext` writes in full
on every record; the types and nullability come from real records. Neither half
is sufficient alone, and the failure mode each one covers is the other's
blind spot: a record-only derivation lists whatever the samples happened
to exercise and calls it a schema, and a source-only derivation cannot
say which fields are ever null. Anything the two disagree about is
reported below rather than reconciled.

Platterpus asked for this in round 12 §F1 and carried it into round 13.

### P8a - The schema string, and what a consumer should do with it

This build emits `"schema": "cyanrip-diagnostics/18"` (`diagnostics.c:1428`).

The number after the slash is not a version to compare, it is an
identity to recognise. A field ADDED to this record is harmless to a
reader that ignores unknown keys, and most changes have been additions,
`/8` among them; `/5` renamed one key and `/7` replaced one, each said in
`diagnostics.c` where the schema string is. So a consumer that rejects an
unrecognised schema string rejects records it could have read. Gate on
the prefix, read the keys you know, and widen the accepted set rather
than pinning one value.

### P8b - Every field

Derived from 7 records, named rather than globbed so that
a shape which stops being covered is a visible act:

- **a completed rip** -- `docs/golden-reference.diagnostics.json`
- **a rip stopped by a signal** -- `docs/sample-interrupted.diagnostics.json`
- **a run refused during argument validation** -- produced by -J -I --diagnostics
- **a run with stall reporting off (--stall-secs 0)** -- produced by -J -I --stall-secs 0 --diagnostics
- **an -I run on a disc image carrying CD-TEXT** -- produced by -d cdtext.toc -I -N -A --diagnostics
- **an -f run whose AccurateRip lookup is refused offline** -- produced by -d cdtext.toc -f -N --diagnostics
- **a -Z rip of one track saving its reads** -- produced by -d cdtext.toc -N -A -U -l 1 -Z 1 -o pcm -D zrip -F {track} -L log --keep-every-read zreads --diagnostics

`null` in the table means **observed null in at least one record**, which
is a stronger claim than "the type allows it" and a weaker one than
"it is the only way it can be null". A field marked `--` was never
observed null by any record here; that is not a guarantee it cannot be.

| field | type | observed null | in every record |
|---|---|---|---|
| `cache_probe` | object | -- | yes |
| `cache_probe.ran` | bool | -- | yes |
| `cdtext` | object | **yes** | yes |
| `cdtext.disc` | object | -- | **no** |
| `cdtext.disc.arranger` | string | **yes** | **no** |
| `cdtext.disc.composer` | string | **yes** | **no** |
| `cdtext.disc.discid` | string | **yes** | **no** |
| `cdtext.disc.genre` | string | **yes** | **no** |
| `cdtext.disc.isrc` | *(null in every record here)* | **yes** | **no** |
| `cdtext.disc.message` | string | **yes** | **no** |
| `cdtext.disc.performer` | string | **yes** | **no** |
| `cdtext.disc.songwriter` | string | **yes** | **no** |
| `cdtext.disc.title` | string | **yes** | **no** |
| `cdtext.disc.upc_ean` | string | **yes** | **no** |
| `cdtext.language` | *(null in every record here)* | **yes** | **no** |
| `cdtext.status` | string | -- | **no** |
| `cdtext.tracks` | array | -- | **no** |
| `cdtext.tracks[]` | object | -- | **no** |
| `cdtext.tracks[].arranger` | string | **yes** | **no** |
| `cdtext.tracks[].composer` | string | **yes** | **no** |
| `cdtext.tracks[].discid` | string | **yes** | **no** |
| `cdtext.tracks[].genre` | string | **yes** | **no** |
| `cdtext.tracks[].isrc` | *(null in every record here)* | **yes** | **no** |
| `cdtext.tracks[].message` | string | **yes** | **no** |
| `cdtext.tracks[].number` | int | -- | **no** |
| `cdtext.tracks[].performer` | string | **yes** | **no** |
| `cdtext.tracks[].songwriter` | string | **yes** | **no** |
| `cdtext.tracks[].title` | string | **yes** | **no** |
| `cdtext.tracks[].upc_ean` | string | **yes** | **no** |
| `cyanrip` | object | -- | yes |
| `cyanrip.fork_id` | string | -- | yes |
| `cyanrip.handshake` | string | -- | yes |
| `cyanrip.released_build_declared` | bool | -- | yes |
| `cyanrip.vcs` | string | -- | yes |
| `cyanrip.version` | string | -- | yes |
| `drive_declared` | *(null in every record here)* | **yes** | yes |
| `drive_opened_at` | string | **yes** | yes |
| `exit_code` | int | -- | yes |
| `finished_at` | string | -- | yes |
| `first_cdda_read` | object | **yes** | yes |
| `first_cdda_read.lsn` | int | -- | **no** |
| `first_cdda_read.ms_since_open` | int | -- | **no** |
| `first_cdda_read.utc` | string | -- | **no** |
| `invocation` | string | -- | yes |
| `messages` | array | -- | yes |
| `messages[]` | string | -- | yes |
| `messages_are_classified` | bool | -- | yes |
| `messages_complete_within_scope` | bool | -- | yes |
| `messages_dropped` | int | -- | yes |
| `messages_note` | string | -- | yes |
| `messages_scope` | string | -- | yes |
| `messages_tail` | array | -- | yes |
| `offset_search` | object | **yes** | yes |
| `offset_search.confidence` | *(null in every record here)* | **yes** | **no** |
| `offset_search.offset_samples` | *(null in every record here)* | **yes** | **no** |
| `offset_search.result` | string | -- | **no** |
| `read_stalls` | object | -- | yes |
| `read_stalls.count` | int | **yes** | yes |
| `read_stalls.longest_lsn` | *(null in every record here)* | **yes** | yes |
| `read_stalls.longest_seconds` | int | **yes** | yes |
| `read_stalls.longest_track` | *(null in every record here)* | **yes** | yes |
| `read_stalls.reason` | string | -- | **no** |
| `read_stalls.threshold_seconds` | int | -- | **no** |
| `read_stalls.watched` | bool | -- | yes |
| `rip` | object | **yes** | yes |
| `rip.cd_tracks` | int | -- | **no** |
| `rip.consumer` | string | **yes** | **no** |
| `rip.consumer_verified` | bool | -- | **no** |
| `rip.device` | string | -- | **no** |
| `rip.interrupted` | bool | -- | **no** |
| `rip.interrupted_by` | string | **yes** | **no** |
| `rip.offset_samples` | int | -- | **no** |
| `rip.paranoia_level` | int | -- | **no** |
| `rip.paranoia_skips` | int | -- | **no** |
| `rip.retry_limit` | int | -- | **no** |
| `rip.rip_repeats` | int | -- | **no** |
| `rip.ripping_errors` | int | -- | **no** |
| `rip.track_state` | array | -- | **no** |
| `rip.track_state[]` | object | -- | **no** |
| `rip.track_state[].audio_ripped` | bool | -- | **no** |
| `rip.track_state[].block_crcs` | array | **yes** | **no** |
| `rip.track_state[].block_crcs[]` | string | -- | **no** |
| `rip.track_state[].c2_reads` | *(null in every record here)* | **yes** | **no** |
| `rip.track_state[].c2_reads_dropped` | *(null in every record here)* | **yes** | **no** |
| `rip.track_state[].c2_refusals` | *(null in every record here)* | **yes** | **no** |
| `rip.track_state[].c2_refused_reads` | *(null in every record here)* | **yes** | **no** |
| `rip.track_state[].cd_track` | int | -- | **no** |
| `rip.track_state[].crcs_computed` | bool | -- | **no** |
| `rip.track_state[].data_ripped` | bool | -- | **no** |
| `rip.track_state[].deemphasis_applied` | bool | **yes** | **no** |
| `rip.track_state[].eac_crc` | string | **yes** | **no** |
| `rip.track_state[].encode_failures` | int | -- | **no** |
| `rip.track_state[].error_positions` | array | **yes** | **no** |
| `rip.track_state[].error_positions_dropped` | int | **yes** | **no** |
| `rip.track_state[].failed_reads` | array | **yes** | **no** |
| `rip.track_state[].failed_reads_dropped` | int | **yes** | **no** |
| `rip.track_state[].isrc_disc` | *(null in every record here)* | **yes** | **no** |
| `rip.track_state[].isrc_disc_read` | *(null in every record here)* | **yes** | **no** |
| `rip.track_state[].isrc_disc_reason` | string | -- | **no** |
| `rip.track_state[].isrc_written` | string | **yes** | **no** |
| `rip.track_state[].kept_read_began` | string | **yes** | **no** |
| `rip.track_state[].number` | int | -- | **no** |
| `rip.track_state[].paranoia_all_reads` | object | **yes** | **no** |
| `rip.track_state[].paranoia_all_reads.BACKOFF` | int | -- | **no** |
| `rip.track_state[].paranoia_all_reads.CACHEERR` | int | -- | **no** |
| `rip.track_state[].paranoia_all_reads.DRIFT` | int | -- | **no** |
| `rip.track_state[].paranoia_all_reads.FINISHED` | int | -- | **no** |
| `rip.track_state[].paranoia_all_reads.FIXUP_ATOM` | int | -- | **no** |
| `rip.track_state[].paranoia_all_reads.FIXUP_DROPPED` | int | -- | **no** |
| `rip.track_state[].paranoia_all_reads.FIXUP_DUPED` | int | -- | **no** |
| `rip.track_state[].paranoia_all_reads.FIXUP_EDGE` | int | -- | **no** |
| `rip.track_state[].paranoia_all_reads.OVERLAP` | int | -- | **no** |
| `rip.track_state[].paranoia_all_reads.READ` | int | -- | **no** |
| `rip.track_state[].paranoia_all_reads.READERR` | int | -- | **no** |
| `rip.track_state[].paranoia_all_reads.REPAIR` | int | -- | **no** |
| `rip.track_state[].paranoia_all_reads.SCRATCH` | int | -- | **no** |
| `rip.track_state[].paranoia_all_reads.SKIP` | int | -- | **no** |
| `rip.track_state[].paranoia_all_reads.VERIFY` | int | -- | **no** |
| `rip.track_state[].paranoia_all_reads.WROTE` | int | -- | **no** |
| `rip.track_state[].preemphasis` | string | **yes** | **no** |
| `rip.track_state[].reads` | array | **yes** | **no** |
| `rip.track_state[].reads[]` | object | -- | **no** |
| `rip.track_state[].reads[].accurip_v1` | string | -- | **no** |
| `rip.track_state[].reads[].accurip_v2` | string | -- | **no** |
| `rip.track_state[].reads[].block_crcs` | array | -- | **no** |
| `rip.track_state[].reads[].block_crcs[]` | string | -- | **no** |
| `rip.track_state[].reads[].count` | int | -- | **no** |
| `rip.track_state[].reads[].eac_crc` | string | -- | **no** |
| `rip.track_state[].reads[].file` | string | **yes** | **no** |
| `rip.track_state[].reads[].kept` | bool | -- | **no** |
| `rip.track_state[].reads[].last_read` | int | -- | **no** |
| `rip.track_state[].reads[].times` | array | -- | **no** |
| `rip.track_state[].reads[].times[]` | object | -- | **no** |
| `rip.track_state[].reads[].times[].began` | string | -- | **no** |
| `rip.track_state[].reads[].times[].read` | int | -- | **no** |
| `rip.track_state[].reads[].times[].us` | int | -- | **no** |
| `rip.track_state[].repeats` | int | -- | **no** |
| `rip.track_state[].rip_time_us` | int | -- | **no** |
| `rip.track_state[].stopped_on_request` | *(null in every record here)* | **yes** | **no** |
| `rip.track_state[].stopped_read` | *(null in every record here)* | **yes** | **no** |
| `rip.tracks` | int | -- | **no** |
| `rip.tracks_completed` | int | -- | **no** |
| `schema` | string | -- | yes |
| `started_at` | string | -- | yes |
| `stop_disc_at_exit` | *(null in every record here)* | **yes** | yes |
| `system` | object | -- | yes |
| `system.libcdio` | string | -- | yes |
| `system.libcdio_paranoia` | string | -- | yes |
| `system.machine` | string | -- | yes |
| `system.os` | string | -- | yes |
| `system.release` | string | -- | yes |

**Where the two derivations disagree.** Reported rather than
reconciled: a difference here is either a field no record reaches or
a field this generator cannot read out of the source, and those need
different fixes.

Emitted by `diagnostics.c` and absent from every record read here -- so reachable only under conditions none of them met:

- `accepted` (`diagnostics.c:844`)
- `answered` (`diagnostics.c:583`)
- `asc` (`diagnostics.c:537`)
- `ascq` (`diagnostics.c:537`)
- `at_exit` (`diagnostics.c:811`)
- `at_open` (`diagnostics.c:809`)
- `atip` (`diagnostics.c:807`)
- `block_valid` (`diagnostics.c:638`)
- `bytes` (`diagnostics.c:585`)
- `c2_flags` (`diagnostics.c:779`)
- `calibration_us` (`diagnostics.c:1531`)
- `capabilities_page` (`diagnostics.c:825`)
- `cd_read_feature` (`diagnostics.c:773`)
- `cd_text` (`diagnostics.c:779`)
- `cdb` (`diagnostics.c:618`)
- `celsius` (`diagnostics.c:730`)
- `configuration` (`diagnostics.c:771`)
- `current` (`diagnostics.c:779`)
- `dap` (`diagnostics.c:779`)
- `declared_at_exit` (`diagnostics.c:821`)
- `descriptors` (`diagnostics.c:666`)
- `disc_type` (`diagnostics.c:707`)
- `end_kb_per_s` (`diagnostics.c:672`)
- `end_lba` (`diagnostics.c:672`)
- `flagged` (`diagnostics.c:1179`)
- `flagged_total` (`diagnostics.c:1182`)
- `found` (`diagnostics.c:773`)
- `hit_below_us` (`diagnostics.c:1535`)
- `inquiry` (`diagnostics.c:769`)
- `kind` (`diagnostics.c:544`)
- `last_lead_out_start` (`diagnostics.c:709`)
- `lead_in_start` (`diagnostics.c:707`)
- `length` (`diagnostics.c:585`)
- `libcdio_returned` (`diagnostics.c:844`)
- `log_pages_supported` (`diagnostics.c:809`)
- `miss_cost_us` (`diagnostics.c:1534`)
- `mode` (`diagnostics.c:638`)
- `mode_sense_all_pages` (`diagnostics.c:788`)
- `page_control` (`diagnostics.c:790`)
- `power_state` (`diagnostics.c:817`)
- `pureread` (`diagnostics.c:620`)
- `query` (`diagnostics.c:618`)
- `read_performance` (`diagnostics.c:795`)
- `requested` (`diagnostics.c:615`)
- `reread_us` (`diagnostics.c:1538`)
- `run_sectors` (`diagnostics.c:1538`)
- `scored_hit` (`diagnostics.c:1539`)
- `sectors` (`diagnostics.c:518`)
- `sense` (`diagnostics.c:521`)
- `sense_key` (`diagnostics.c:537`)
- `sense_reason` (`diagnostics.c:523`)
- `sent` (`diagnostics.c:844`)
- `source` (`diagnostics.c:618`)
- `start_kb_per_s` (`diagnostics.c:671`)
- `start_lba` (`diagnostics.c:671`)
- `steps` (`diagnostics.c:1536`)
- `support` (`diagnostics.c:638`)
- `temperature` (`diagnostics.c:813`)
- `truncated` (`diagnostics.c:585`)
- `vendor_settings` (`diagnostics.c:797`)

Present in a record and not found in the source scan -- this
generator's key extraction is incomplete for these:

- `BACKOFF`
- `CACHEERR`
- `DRIFT`
- `FINISHED`
- `FIXUP_ATOM`
- `FIXUP_DROPPED`
- `FIXUP_DUPED`
- `FIXUP_EDGE`
- `OVERLAP`
- `READ`
- `READERR`
- `REPAIR`
- `SCRATCH`
- `SKIP`
- `VERIFY`
- `WROTE`

### P8c - Two absences that are deliberate

Both would be easy to add and both would be wrong, so they are stated
here rather than left to look like oversights.

- **No severity on any message.** `cyanrip_log()` carries none, so
  attaching one here would be this program guessing at its own output.
  The record says so in its own `messages_note` field rather than only
  in this document.
- **No `success` flag.** A record is written for runs that produce no
  logfile at all, which is the reason `--diagnostics` exists; a boolean verdict
  would be cyanrip making a judgement, and judgements are the
  consumer's. `exit_code`, `ripping_errors`, `interrupted` and the
  per-track `audio_ripped` are the measurements a verdict would be
  built from, and they are all present.

`exit_code` is **tri-state and `null` is not `0`.** A record written from
`atexit` before the exit status is known reports `null`, and a consumer
that coerces that to zero reports a crashed run as a clean one.

On **this fork** the genopt message is routed through `cyanrip_log()`, so
it reaches stdout, the logfile if one is open, and the `--diagnostics` record. That
is a fork property; stock does neither.

## P7 - Filename sanitisation (`-T`)

**DERIVED.** From `src/naming.c`'s substitution table and the branch that
writes each glyph, `src/cyanrip_main.c`'s option handling, and
`src/os_compat.h`'s per-OS availability macros. Nothing here is
transcribed; a hand-copied second copy of the table inside a generated
document is the failure this generator exists to prevent.

**Why it is here.** Platterpus asked for it in round 13 (`[ASK A]`,
BLOCKING). P1 documented the flag and its four spellings and documented
**none of their substitutions**, so the path a rip lands on -- a value
that crosses the seam -- was described by neither contract. The concrete
cost was a completed 14-track rip silently overwritten by a 2-track one,
because a downstream guard predicted the directory name from a two-entry
copy of this table and probed a directory that did not exist.

This section is not advice about which mode to use. It is what the
program does.

### P7a - The default, and the four spellings

**The default is `unicode`.** `cyanrip_main.c:4948` assigns `CRIP_SANITIZE_UNICODE`, and it
is the only assignment to `settings.sanitize_method` that is not
guarded by a `-T` value -- which is how this generator identifies it,
and why a second unguarded one would be reported here as ambiguous
rather than resolved to the first.

| `-T` value | enum constant | glyph field | limited to characters unavailable on the build's OS |
|---|---|---|---|
| `simple` | `CRIP_SANITIZE_SIMPLE` | `to` | no |
| `os_simple` | `CRIP_SANITIZE_OS_SIMPLE` | `to` | **yes** |
| `unicode` *(default)* | `CRIP_SANITIZE_UNICODE` | `to_u` | no |
| `os_unicode` | `CRIP_SANITIZE_OS_UNICODE` | `to_u` | **yes** |

`-T` takes a value; there is no bare form. An unrecognised value is
refused before any disc is touched -- P5 carries the string and the
`return 1` that follows it.

### P7b - The substitution table

`crip_char_replacement[]`, in source order. The order matters for one
thing only, and P7d is about that thing.

| # | character | codepoint | `simple` writes | `unicode` writes | codepoint | availability macro |
|---|---|---|---|---|---|---|
| 0 | `<` | `U+003C` | `_` | `‹` | `U+2039` | `HAS_CH_LESS` |
| 1 | `>` | `U+003E` | `_` | `›` | `U+203A` | `HAS_CH_MORE` |
| 2 | `:` | `U+003A` | `_` | `∶` | `U+2236` | `HAS_CH_COLUMN` |
| 3 | `\|` | `U+007C` | `_` | `│` | `U+2502` | `HAS_CH_OR` |
| 4 | `?` | `U+003F` | `_` | `？` | `U+FF1F` | `HAS_CH_Q` |
| 5 | `*` | `U+002A` | `_` | `∗` | `U+2217` | `HAS_CH_ANY` |
| 6 | `/` | `U+002F` | `_` | `∕` | `U+2215` | `HAS_CH_FWDSLASH` |
| 7 | `\` | `U+005C` | `_` | `⧹` | `U+29F9` | `HAS_CH_BWDSLASH` |
| 8 | `"` | `U+0022` | `'` | `“` | `U+201C` | `HAS_CH_QUOTES` |
| 9 | `"` | `U+0022` | `'` | `”` | `U+201D` | `HAS_CH_QUOTES` |

**Anything not in the `character` column is passed through unchanged
by this table.** What else changes a name is P7f's, for a path
component a tag value is part of, and the trimming of spaces at a
component's edges and before the extension; there is no case folding
and no whitespace collapsing. That is an absence, so here is what it rests on
rather than an assurance: these are every call in
`crip_bprint_sanitize()` that writes to the output buffer, enumerated
from the function body. A transformation this table does not describe
would have to appear as a call here.

| line | call | writes |
|---|---|---|
| `naming.c:195` | `av_bprint_append_data` | the input, verbatim |
| `naming.c:196` | `av_bprint_append_data` | `U+FFFD`, in place of a byte that is not UTF-8 |
| `naming.c:217` | `av_bprint_chars` | `_` for a value's control character, P7f's rule 2 |
| `naming.c:219` | `av_bprint_append_data` | a value's control character's Control Picture, P7f's rule 2 |
| `naming.c:239` | `av_bprint_append_data` | the input, verbatim |
| `naming.c:244` | `av_bprint_chars` | the `simple` glyph, from the table |
| `naming.c:247` | `av_bprint_append_data` | the `unicode` glyph, from the table |

### P7c - What each mode does to each character

The two `os_` modes substitute a character **only when it is unavailable
on the build's OS**. Note which way that runs: a character being *legal*
on the target filesystem is why an `os_` mode leaves it **alone**. On any
given build an `os_` mode is therefore the **least** substituting of the
four, never the most, and `-T os_unicode` is not a way to ask for the
unicode glyphs -- it is a way to ask for fewer of them.

Availability is a **compile-time** property (P7e). `os_compat.h` has
**3 states** for these macros, so 6 columns cover the
`os_` modes: one per `#if defined()` block that sets any of them -- `HAVE_WMAIN`, `__MACH__` --
and *elsewhere*, a build in none of them. They are exclusive in
practice. `HAVE_WMAIN` is set by `src/meson.build` when the compiler
links `wmain` with `-municode`, so it means a Windows/MinGW build;
`__MACH__` is defined by the compiler on macOS. The build that
generated this document is named in the banner at the top; which
branch **your** build took is a property of your build, not of this
file.

| character | `simple` | `unicode` | `os_simple` elsewhere | `os_unicode` elsewhere | `os_simple` `HAVE_WMAIN` | `os_unicode` `HAVE_WMAIN` | `os_simple` `__MACH__` | `os_unicode` `__MACH__` |
|---|---|---|---|---|---|---|---|---|
| `<` | `_` | `‹` | unchanged | unchanged | `_` | `‹` | unchanged | unchanged |
| `>` | `_` | `›` | unchanged | unchanged | `_` | `›` | unchanged | unchanged |
| `:` | `_` | `∶` | unchanged | unchanged | `_` | `∶` | `_` | `∶` |
| `\|` | `_` | `│` | unchanged | unchanged | `_` | `│` | unchanged | unchanged |
| `?` | `_` | `？` | unchanged | unchanged | `_` | `？` | unchanged | unchanged |
| `*` | `_` | `∗` | unchanged | unchanged | `_` | `∗` | unchanged | unchanged |
| `/` † | `_` | `∕` | `_` | `∕` | `_` | `∕` | `_` | `∕` |
| `\` | `_` | `⧹` | unchanged | unchanged | `_` | `⧹` | unchanged | unchanged |
| `"` | `'` | `“` | unchanged | unchanged | `'` | `“` | unchanged | unchanged |
| `"` | `'` | `”` | unchanged | unchanged | `'` | `”` | unchanged | unchanged |

On a build in none of those blocks, **8 of the 9 distinct characters** are left
unchanged by both `os_` modes: `<`, `>`, `:`, `\|`, `?`, `*`, `\`, `"`.

On a build under `__MACH__`, **7 of the 9 distinct characters** are left
unchanged by both `os_` modes: `<`, `>`, `\|`, `?`, `*`, `\`, `"`.

Read the columns for your build before treating an `os_` mode as a
safe substitute for a plain one.

**† `/` is the exception, and it is not a property of the mode.** See
P7d.

### P7d - Two behaviours the table cannot express

Both are read from the control flow of `crip_bprint_sanitize()`, not from
the table, and both change the resulting filename. A consumer predicting
a path from metadata gets the wrong answer without them.

**1. `/` depends on where the text came from, not on the mode.**
`crip_bprint_sanitize()` takes a `sanitize_fwdslash` argument; when it is
0, a `/` is emitted verbatim -- which is how a naming scheme spells a
subdirectory. Every call site, and what each one passes:

| call site | `sanitize_fwdslash` | meaning |
|---|---|---|
| `naming.c:366` | `0` | literal text, never a tag value -- `/` is a directory separator here |
| `naming.c:488` | `origin_is_tag` | `origin_is_tag`: 1 when the token resolved to a metadata tag, 0 when it fell back to literal scheme text |
| `naming.c:511` | `origin_is_tag` | `origin_is_tag`: 1 when the token resolved to a metadata tag, 0 when it fell back to literal scheme text |
| `naming.c:923` | `0` | literal text, never a tag value -- `/` is a directory separator here |

So a `/` **inside a metadata value** is substituted, and a `/` **in the
scheme itself** creates a directory. The pass-through is checked after
the OS-availability test, so it applies in all four modes.

**2. The two quote glyphs alternate on a counter that every substituted
character advances -- not only quotes.** The table holds two rows for
`"`; which one is used is chosen by a parity flag, and that flag is
toggled by **every** character the table matches, including characters
that are then left unchanged by an `os_` mode or by the `/` pass-through.
The flag is a local, so it resets at every call -- and `process_cond()`
calls once per literal run and once per `{tag}`, which means a `{tag}`
boundary between two quotes resets the parity.

Two consequences, both observable in a filename:

- an odd number of other substitutable characters between two quotes
  flips which glyph the closing quote gets;
- the same rendered text produces different filenames depending on where
  the scheme's `{}` boundaries fall.

The `sanitize_quotes` scenario in `tests/rip_images.py` rips with each
mode and asserts the resulting names, so this section fails when the
behaviour moves.

### P7e - Availability macros, and where they come from

| macro | default | set under | value there |
|---|---|---|---|
| `HAS_CH_LESS` | `1` (`os_compat.h:279`) | `HAVE_WMAIN` | `0` (`os_compat.h:265`) |
| `HAS_CH_MORE` | `1` (`os_compat.h:282`) | `HAVE_WMAIN` | `0` (`os_compat.h:266`) |
| `HAS_CH_COLUMN` | `1` (`os_compat.h:285`) | `HAVE_WMAIN`; `__MACH__` | `0` (`os_compat.h:267`); `0` (`os_compat.h:261`) |
| `HAS_CH_OR` | `1` (`os_compat.h:288`) | `HAVE_WMAIN` | `0` (`os_compat.h:268`) |
| `HAS_CH_Q` | `1` (`os_compat.h:291`) | `HAVE_WMAIN` | `0` (`os_compat.h:269`) |
| `HAS_CH_ANY` | `1` (`os_compat.h:294`) | `HAVE_WMAIN` | `0` (`os_compat.h:270`) |
| `HAS_CH_FWDSLASH` | `0` (`os_compat.h:297`, *default should be 0 here*) | `HAVE_WMAIN` | `0` (`os_compat.h:271`) |
| `HAS_CH_BWDSLASH` | `1` (`os_compat.h:300`) | `HAVE_WMAIN` | `0` (`os_compat.h:272`) |
| `HAS_CH_QUOTES` | `1` (`os_compat.h:303`) | `HAVE_WMAIN` | `0` (`os_compat.h:273`) |

A macro appears once per row of P7b, so `HAS_CH_QUOTES` governs both
quote rows together.

### P7f - Rules for a path component a tag value is part of

**From our round 36 lap 12 S10, which Platterpus's lap 13 S4
accepted.** A component is the text between two separators. It is a
**component a tag value is part of** when any byte of it came from a
`{tag}` that resolved to a value: `crip_render_mark()` records each
byte's origin as the path is rendered, and a byte of the scheme's own
text, or of what `crip_get_path()` adds itself, is not a value's. The
rules apply to such a component after P7b's substitutions and the
trimming of spaces, and a component only the scheme's own text makes is
left as the caller wrote it, as `-D ../x` or `-D CON` is. A tag that
does not resolve is the scheme's text (P7d). The cover art's file name is
its title, rendered as the scheme's text, so these rules leave it alone.

| rule | applies to | `simple` | `unicode` | `os_simple` elsewhere | `os_unicode` elsewhere | `os_simple` `HAVE_WMAIN` | `os_unicode` `HAVE_WMAIN` | `os_simple` `__MACH__` | `os_unicode` `__MACH__` | read at |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | a component that is `.` or `..` | each dot as `_` | each dot as `․` (`U+2024`) | each dot as `_` | each dot as `․` (`U+2024`) | each dot as `_` | each dot as `․` (`U+2024`) | each dot as `_` | each dot as `․` (`U+2024`) | `naming.c:583` |
| 2 | a value's `U+0001` to `U+001F` | each as `_` | each as its Control Picture, `␁` (`U+2401`) to `␟` (`U+241F`) | unchanged | unchanged | each as `_` | each as its Control Picture, `␁` (`U+2401`) to `␟` (`U+241F`) | unchanged | unchanged | `naming.c:212` |
| 3 | a component whose name before its first dot is a device name below, in any case | `_` after the name | `_` after the name | unchanged | unchanged | `_` after the name | `_` after the name | unchanged | unchanged | `naming.c:589` |
| 4 | a component over 255 bytes | shortened to 255 bytes, as below | shortened to 255 bytes, as below | shortened to 255 bytes, as below | shortened to 255 bytes, as below | shortened to 255 bytes, as below | shortened to 255 bytes, as below | shortened to 255 bytes, as below | shortened to 255 bytes, as below | `naming.c:665` |

Rule 1 reads no availability macro, so it applies in every
mode on every system.

Rule 2's `os_` columns follow `HAS_CH_CONTROL`: `1` by default (`os_compat.h:306`); set under `HAVE_WMAIN`, where it is `0` (`os_compat.h:274`).

Rule 3's `os_` columns follow `HAS_NAME_DEVICES`: `1` by default (`os_compat.h:309`); set under `HAVE_WMAIN`, where it is `0` (`os_compat.h:275`).

Rule 4 reads no availability macro, so it applies in every
mode on every system.

**The 28 device names**, from `crip_device_names[]`, compared
without regard to ASCII case: `CON`, `PRN`, `AUX`, `NUL`, `COM1`, `COM2`, `COM3`, `COM4`, `COM5`, `COM6`, `COM7`, `COM8`, `COM9`, `COM¹`, `COM²`, `COM³`, `LPT1`, `LPT2`, `LPT3`, `LPT4`, `LPT5`, `LPT6`, `LPT7`, `LPT8`, `LPT9`, `LPT¹`, `LPT²`, `LPT³`. `_` goes after the name and before the first dot, so `nul.txt`
is written `nul_.txt`.

**How a component over 255 bytes is shortened**, by
`crip_name_apply()`, which runs rules 1 and 3 again after each cut,
and `crip_name_cut()`. Rule 4 is our round 36 lap 12 S10 with
Platterpus's lap 13 S4's fourth rule. The longest value in the
component loses bytes from its end, the later of two values as long;
a cut that falls inside a UTF-8 character moves back to its start, so
up to three more bytes go. A value shorter than what remains to take
goes whole, and the next longest gives the rest. The track number,
`{track}`'s value, is never cut, and the scheme's own text, the
extension with it, never is either. Spaces a cut leaves at the
component's end or before its extension are trimmed, as P7b's
trimming does. A component that the scheme's own text and the track
number keep over 255 bytes is left whole, for the write to refuse.
The tags written into the files keep every value whole. Each
shortened component is listed in the log's `Names shortened:` block,
with the length it had as rendered.

**Kept, as the lap that gave the rules said:** a leading dot, which is
a title's own text, and a name ending in a space or a dot. A value's
tab is `U+0009`, so where rule 2 applies a tab is written as `_` or
`␉` and is no longer trimmed at a component's edge.

