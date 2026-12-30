# The Platterpus test-script language

**Generated — do not hand-edit.** Regenerate with
`python scripts/emit_script_language.py`. Every fact below is read out of
the code that runs it: the verb table, the runner's live limit constants,
and `Config`'s own fields. A hand-written version of this page would be a
second description of the grammar, and would drift the week after it was
written.

Two audiences, one file: prose for a person, and the same facts as JSON at
the bottom for a machine. They are emitted from one pass over one set of
objects, so they cannot disagree with each other either.

## Syntax

One statement per line. `#` starts a comment; blank lines are ignored.
Arguments are separated by whitespace. Verb names are matched
case-insensitively.

Most values need no quoting: the verbs that take free text swallow the
rest of the line, which is why `album Synchronicity (rig pass 1)` works
as typed. **Double quotes group one value** when a verb takes a fixed
number of arguments and one of them contains spaces — a `--verify-log`
path under `~/Music/The Police/…` being the case that keeps arising. A
`#` inside quotes is part of the value, not a comment; an unterminated
quote is reported against its own line.

**A leading `~/` is expanded to your home directory** in the arguments
of the path-taking verbs (`set`, `cyanrip`, `rig-check`) — quoted or not.

That last part is a deliberate difference from a shell, where `"~/x"`
stays literal. The path that needs quoting is usually the same path that
needs expanding, so following the shell here would mean losing one to
gain the other, and both losses are silent. Free-text verbs such as
`log` and `expect-cyanrip` are left alone — those carry messages and
match patterns, and rewriting a pattern changes what an assertion
asserts. `~user/` is not supported.

A step that fails is recorded and the batch **continues**; only `abort`
stops it. That is deliberate for an unattended run: stopping at the first
failure throws away every later measurement, and the later ones are often
the ones that explain the first.

Every step ends in one of: `PASS`, `FAIL`, `ERROR`, `BLOCKED`, `SKIPPED`.

## Verbs

`args` is the accepted argument count; `rest of line` means the remaining
text is taken verbatim as one value.

| verb | args | status | what it does |
|---|---|---|---|
| `log` | 1+ (rest of line) | ready | log <text> — write a line into the transcript |
| `wait` | 1 | ready | wait <seconds> — pause (fractions allowed, max 600) |
| `abort` | 0+ (rest of line) | ready | abort [reason] — stop the batch here. Two other verbs can end a run: `abort-if-failed`, on a failure in its own section, and a `wait-for-rip` that runs out with the rip still reading. So can the drive: a run whose drive has gone waits ten minutes for it, then stops |
| `abort-if-failed` | 0+ (rest of line) | ready | abort-if-failed [reason] — stop ONLY if a step has already failed. For a PRECONDITION (am I on the right build?), where continuing gathers hours of evidence about the wrong subject. A finding must never use this. |
| `screenshot` | 1 | ready | screenshot <name> — save a PNG of the whole app, dialogs included |
| `snapshot` | 1 | ready | snapshot <name> — record the visible state as text in the transcript |
| `callout` | 2+ (rest of line) | ready | callout <n> <label…> — mark the one visible button or label reading <label> with the number <n> on the next screenshot (a trailing * matches a prefix); fails unless exactly one widget reads it |
| `record` | 3 | ready | record <name> <seconds> <fps> — a burst of main-window frames, <name>-0001.png onward, with a manifest; 0.5 to 20 s at 1 to 15 fps, and a lost frame fails the step |
| `open` | 1 | ready | open <settings|dependencies|about|diagnostics|guide|getting-started|setup|drive> — open a dialog |
| `ok` | 0 | ready | ok — accept the dialog on top |
| `cancel` | 0 | ready | cancel — dismiss the dialog on top |
| `answer-dialog` | 3+ (rest of line) | ready | answer-dialog <ok|cancel|click=<label-substring>> <seconds> <title-substring> — wait up to <seconds> for a dialog whose title contains <title-substring>, then accept it, dismiss it, or click the one button whose label contains <label-substring>; fails if a different dialog is up at the deadline, or if the named button is absent, ambiguous or disabled |
| `expect-dialog` | 1 | ready | expect-dialog <title-or-none> — assert which dialog is on screen |
| `set` | 2+ (rest of line) | ready | set <config-field> <value> — change a setting (validated, then saved); booleans take on/off |
| `expect` | 2+ (rest of line) | ready | expect <config-field> <value> — assert a setting equals a value |
| `expect-contains` | 2+ (rest of line) | ready | expect-contains <config-field> <text> — assert a setting contains text |
| `expect-config-saved` | 0–1 | ready | expect-config-saved [seconds] — the settings file on disk holds every running setting, read back without repairing it; with <seconds>, it was also written within that many seconds (up to 600) |
| `rescan` | 0 | ready | rescan — re-read the disc in the drive, and wait (up to 660 s) until the read has identified it or its own release picker is open |
| `settle-scan` | 0 | ready | settle-scan — wait (up to 660 s) for the disc scan the app started by itself, and close what it asked with Cancel (a later `rescan` asks again) |
| `pick-release` | 1+ (rest of line) | ready | pick-release <mbid|prefix|N|started> [or <mbid|prefix|N>]… [seconds] — answer the MusicBrainz release picker when a disc has more than one candidate, so an unattended run does not stop at a modal. Each `or` alternative is tried in turn; `started` is the release start-disc read (the disc the run started with), or else the first release this run picked. Passes without choosing only if no picker appears AND tracks are loaded (the disc was unambiguous). Never answers a picker an older, superseded scan left open |
| `album` | 1+ (rest of line) | ready | album <title> — set the album title, so repeat rips land in separate folders |
| `album-artist` | 1+ (rest of line) | ready | album-artist <name> — set the album artist for this rip |
| `select-tracks` | 1 | ready | select-tracks <all|none|1,3,5-7> — choose which tracks the rip covers (this is cyanrip's -l) |
| `rip` | 0 | ready | rip — start the rip (needs an identified disc); a disc scan, or an earlier stop, that is still running is waited for first |
| `wait-for-rip` | 1–2 | ready | wait-for-rip <seconds> [overnight] — wait for the rip to finish; <seconds> is what the script expects, and past it the wait goes on (the step says so) up to a 10-hour ceiling, which ends the run and cancels that rip. `overnight` raises that ceiling to 16 hours for this step alone (TASKS R356); no pre-built test asks for it since the damaged disc's re-read rips tracks 1 to 17 (TASKS R360) |
| `cancel-rip` | 0 | ready | cancel-rip — cancel the rip this script's last `rip` step started. A run that ends early (`abort`, Stop, a `wait-for-rip` that runs out) cancels that rip too |
| `force-stop-rip` | 0 | ready | force-stop-rip — on the rip this script's last `rip` step started: press Cancel, then the Force stop button that a cancel brings up. It kills the reader and opens the drive's tray; the step ends when the rip has, and fails if it has not within five minutes |
| `record-kept-tracks` | 0 | ready | record-kept-tracks — after force-stop-rip: close the tray, wait for the disc, and say which of the tracks the log finished still hold the sound their log says, each file decoded and its checksum compared. Fails only where the installed build is the fork's `.42` or later, which promises to keep them, and one was lost; on an older build it is a measurement (info) |
| `stop-track` | 0–1 | ready | stop-track [seconds] — press Stop this track for the rip this script's last `rip` step started, then wait up to <seconds> (600 by default, at most 1800) for cyanrip to say what the stop did: the read it kept, or the track not read whole. BLOCKED, with the rip cancelled, on a ripper build without --stop-track-file; FAIL, with the rip cancelled, if cyanrip does not say it stopped in time |
| `expect-stopped-on-request` | 1 | ready | expect-stopped-on-request <track> — the finished rip's own log, read from disk, says a stop on request ended that track's reads: not read whole, or its -Z re-reads stopped with a read kept (cyanrip .39; TASKS R49) |
| `expect-status` | 1+ (rest of line) | ready | expect-status <text> — assert the rip status line (the one under the Overall progress bar) contains text, case-insensitively |
| `wait-for-status` | 2+ (rest of line) | ready | wait-for-status <seconds> <text> — wait (up to 3 hours) until the rip status line contains text, case-insensitively, to act at a phase of a rip; fails if the rip it watched ends first |
| `expect-no-rip` | 0 | ready | expect-no-rip — assert no rip is running: the answer before this step (an overwrite prompt's Cancel) started nothing |
| `expect-rip-complete` | 0 | ready | expect-rip-complete — assert the last rip FINISHED, read from the ripper's own log (completion footer, track tally, no truncation) rather than from the status line; read instability is reported, not graded |
| `expect-log-well-formed` | 0 | ready | expect-log-well-formed — assert the ripper's log is an intact, attested record (completion footer present with EITHER verdict, not truncated, FUN512 signature well-formed); use where a rip was cancelled and `expect-rip-complete` cannot state the claim |
| `expect-derived-output` | 1–2 | ready | expect-derived-output <mp3|wavpack|wav> [seconds] — assert the derived files the chosen output format calls for exist beside the FLAC masters, one per master, and that the report's derived-file verification ran. Waits (default 600s) because the transcode runs after `wait-for-rip` returns; the format is named here rather than read from Settings, so the step cannot check a setting against itself |
| `expect-verification` | 0–1 | ready | expect-verification [seconds] — assert this rip's post-rip checks (CTDB, FLAC integrity, derived-format) finished and left a result, rather than being dropped when the next rip started. Waits (default 600s) because the checks run after `wait-for-rip` returns; at least one gate must have run, so the step cannot pass over a rip that checked nothing, and a check that ran and failed, or a derived one that did not run, FAILs |
| `expect-album-audit` | 0+ (rest of line) | ready | expect-album-audit [check…] — re-run the rip's own self-audit against the files on disk: every check (or only those named) must run, raise no warning and reach ok — among them cyanrip's -Y verdict on its own log, the cue sheet, the EAC log's checksum and CRCs, and the audio files. Two warnings are expected rather than failed: the build under test saying it is an unreleased build, when the report shows it is that build; and a ripping-error tally that is the completion check's only finding and that the record places entirely on first reads replaced by a read AccurateRip verified |
| `expect-accuraterip` | 0 | ready | expect-accuraterip — every ripped track has an AccurateRip answer (accurate, one frame, mismatch or not in the database all count; no lookup does not), and the report agrees with the log on disk |
| `expect-ctdb` | 1 | ready | expect-ctdb <whole|partial> — CTDB reached the verdict this rip calls for: compared for a whole disc (a match CTDB outvotes fails), declined if partial |
| `ctdb-submission-dry-run` | 1 | ready | ctdb-submission-dry-run <eligible|refused|compare> — build the CTDB submission this rip would send, write it to the run's folder, and never send it; eligible: the rip qualifies and it was built; refused: the rule refuses the rip, and the reason is given; compare: built whether or not the rule would send it, for expect-ctdb-submission, saying which |
| `expect-ctdb-submission` | 1 | ready | expect-ctdb-submission <entry> — the last dry run equals what CTDB holds for that entry, read-only: TOC, CRCs, syndrome, parity, and the whole recovery record byte for byte |
| `expect-read-offset` | 0 | ready | expect-read-offset — the read offset the rip applied is right: the AccurateRip drive list agrees, or AccurateRip confirmed it on this disc, and the -s we sent is what the log applied (not determined never passes) |
| `expect-track-records` | 0 | ready | expect-track-records — every track of the last rip says how it was verified, in the report and the EAC-layout log; fails on Accurately ripped for a track repaired from CTDB, or any OK over reads that disagree; and each repaired track must be verified by AccurateRip v2 (not determined is blocked) |
| `expect-derived-files` | 1–2 | ready | expect-derived-files <mp3|wavpack|wav> [quality] — open each derived file: its master's length, its tags and cover (MP3, WavPack), and the encoder and MP3 -q:a that ran, from the report; MP3 names the quality the script set |
| `expect-tags` | 0 | ready | expect-tags — every ripped FLAC's album, album artist, title, artist and track number are exactly what the track table held when the rip started, read from the file |
| `expect-file-names` | 0 | ready | expect-file-names — every ripped FLAC is in the folders, and has the name, that the preview in Settings promises for this rip's tags and the naming pattern in force. Not for a rip to a new numbered folder, whose pattern differs; blocked where a tag the pattern uses is empty |
| `expect-cover-art` | 0 | ready | expect-cover-art — the FLACs hold the cover art the cover_art setting asks for (embedded in every one, or none), matching the report's count |
| `track-title` | 2+ (rest of line) | ready | track-title <n> <title…> — set track n's title as a typed edit would (refused while a rip runs) |
| `set-library-scratch` | 0 | ready | set-library-scratch — point library_dir at a scratch folder inside the rips folder (the output directory), so a finished rip is filed there and never in your library; `set library_dir ""` turns the move off again |
| `expect-library-move` | 0 | ready | expect-library-move — the last rip's album folder was filed in the library folder, with its log and report, and nothing left behind; waits (600s), because a rip is filed only after its post-rip checks finish |
| `expect-rip-argv` | 2 | ready | expect-rip-argv <with|without> <flag> — the last rip's whole-disc pass sent this cyanrip flag, or left it out, read from the argv as spawned |
| `expect-pregaps-agree` | 0 | ready | expect-pregaps-agree — every rip of one disc in this run lists the same pregaps (cyanrip's Gaps: block), naming each track that differs; info either way, blocked when fewer than two logs of one disc could be compared |
| `expect-newest-pair` | 0 | ready | expect-newest-pair — the build this app reviews is the fork's newest release and this app is our newest release; a pair that cannot be shown newest fails too (D3; `expect-ripper-under-test` checks the installed ripper is that build) |
| `expect-found-offset` | 0 | ready | expect-found-offset — the previous `cyanrip -f` found the offset set-drive-offset set for this drive |
| `cache-probe` | 0 | ready | cache-probe — run cd-paranoia -A on the selected drive and record what it measures (info; its output is saved beside the transcript) |
| `speed-check` | 0 | ready | speed-check — run Set up drive's reading-speed check on the selected drive: a few short timed reads at its own speed and at 4x, and whether it read slower when asked (info, up to about two minutes; writes no music and saves nothing with the drive) |
| `expect-secure-rerip` | 0 | ready | expect-secure-rerip — assert the secure re-read actually RAN on this rip (at least one track block carries cyanrip's Scope: line), the graded form of rig-check's 'genuinely exercised' row |
| `expect-identified` | 0 | ready | expect-identified — assert the disc was identified against MusicBrainz (a well-formed release MBID is held), not merely that the track table has rows, which placeholder rows also satisfy |
| `expect-unidentified` | 0 | ready | expect-unidentified — assert the disc was NOT identified and will rip as an unknown album: no release id, placeholder rows loaded, the 'Rip as unknown album' confirmation accepted, Picard not set to launch |
| `expect-unknown-record` | 0 | ready | expect-unknown-record — the last rip's report records an unknown-album rip with no release id and no failed tagging pass (waits for it to settle) |
| `expect-refused` | 2+ (rest of line) | ready | expect-refused <setting> <value> — assert the validator REFUSES this value and leaves the setting unchanged (the pass condition is a refusal) |
| `keep` | 1 | ready | keep <config-field> — leave this setting as it is for the run, on purpose, and record its value (the baseline sets or keeps every setting) |
| `expect-kept` | 1 | ready | expect-kept <config-field> — assert the setting still has the value the last `keep` of it recorded (fails when it changed; an error with no keep) |
| `set-drive-offset` | 0 | ready | set-drive-offset — set the read offset for the drive in THIS machine: the one it is already set to, or else the AccurateRip drive list's (fails if neither is known) |
| `expect-drive-offset` | 0–1 | ready | expect-drive-offset [<offset>] — assert the selected drive's read offset is still the one set-drive-offset set, with the override on; with <offset>, also that it is that number (a script written for one drive) |
| `expect-offset-refusal` | 0 | ready | expect-offset-refusal — turn the read-offset override off and press Start: a drive the AccurateRip list does not carry must be refused ('Set up your drive first') with no rip; the wizard is declined and the override put back. On a listed drive the app would apply the list's offset and rip, so the step records unreachable and changes nothing |
| `expect-ripper-under-test` | 0 | ready | expect-ripper-under-test — assert the installed cyanrip is the build the handshake record names: the build under test while a round is open, and the approved build between rounds (run a `cyanrip --version` first) |
| `expect-ripper-bounds-overread` | 0 | ready | expect-ripper-bounds-overread — assert the installed cyanrip bounds -O (reads each frame outside the disc once and says so in a `Beyond disc:` line): fails on a build known not to, and is not determined (an error) on one Platterpus cannot place (run a `cyanrip --version` first) |
| `probe-ripper-wrapper` | 0 | ready | probe-ripper-wrapper — time the host-exported ripper wrapper, the container entry and the in-container binary to find which one fails to exit. Records the verdict; never fails the run |
| `expect-tracks` | 1 | ready | expect-tracks <count|count+> — assert how many track rows are loaded; a trailing '+' means 'at least this many', which is what a script that must work on any disc actually wants |
| `expect-drive-free` | 0–1 | ready | expect-drive-free [seconds] — nothing holds the drive (fuser), waiting up to seconds (default 20) for a reader finishing its read; info if not determined |
| `record-kernel-log` | 1 | ready | record-kernel-log <label> — this boot's kernel messages about the drive since the run began (journalctl), into the run folder (info) |
| `record-accurate-stream` | 1 | ready | record-accurate-stream <label> — the `Accurate stream measured:` line the `cyanrip` step before printed (`.38`'s --measure-accurate-stream: one span read five times from different starts), read and recorded (info); fails only when that step was sent the flag and printed no such line |
| `compare-c2-positions` | 0 | ready | compare-c2-positions — the diagnostics record the `cyanrip` step before wrote, read off the GUI thread: per track, the reads whose C2 pointers flagged a byte, how many of paranoia's error positions fall inside them, the reads refused C2, and the failed reads (info, a measurement); fails only when that step was sent --read-c2 and its record, read, has no track with C2 pointers |
| `compare-rips` | 2 | ready | compare-rips <folder> <folder> — the tracks that two `cyanrip … -D <folder>` steps of this run both wrote, each file decoded and the two compared one CD frame at a time: how many frames differ, which, and how many are silence in one rip only, beside each log's `Filled in:` numbers (info, a measurement: two rips that agree are two reads that agree, never proof that they are right). BLOCKED where a rip left no log, or no file that decodes |
| `cyanrip-alongside` | 1+ (rest of line) | ready | cyanrip-alongside <args…> — while a rip this script started reads, run one probe-only `cyanrip … -I` line on the drive anyway, through the `cyanrip` verb's own checks, recording how the second reader fares (the `cyanrip` verb refuses this; here it is the measurement). Errors with no rip reading or without `-I`; a kill at its limit never frees the rip's drive |
| `record-folder-files` | 2 | ready | record-folder-files <label> <folder> — keep every file under <folder> (inside the rips folder, where the `cyanrip` verb runs): its SHA-256, size and modification time, read off the GUI thread (info) |
| `compare-folder-files` | 3 | ready | compare-folder-files <before> <after> <same|replaced> — two record-folder-files labels: `same` passes when no file was added, removed or written; `replaced` when every file was written again (new content, or the same content with a new time); errors when <before> holds no file |
| `record-read-stalls` | 1 | ready | record-read-stalls <label> — the `read_stalls` block of the diagnostics record the `cyanrip` step before wrote (how many reads stalled past --stall-secs, and the longest by seconds, track and sector), read off the GUI thread and recorded (info) |
| `cycle-tray` | 0–2 | ready | cycle-tray [times] [held-is-measured] — open and close the tray with the disc in and wait for the disc, 1 to 5 times (default 1); fails if the tray will not move, except that with held-is-measured a tray that will not open is recorded as a measurement (after a SIGKILLed --lock-tray rip) |
| `eject-while-ripping` | 0 | ready | eject-while-ripping — once, while a rip this script started reads with --lock-tray on a build that lists it, and only once that rip's own Tray lock: row says held (waited for up to 300 s): ask the tray to open (eject's CD-ROM request only), and say whether the tray moved and how the rip ended; a tray that opened is closed after it (info, never fails; a lock not held, or anything else, is 'not measured') |
| `press-eject-button` | 0–1 | ready | press-eject-button [seconds] — under the same locked rip, once its Tray lock: row says held: ask the person, in the console, to press the drive's own eject button once within the time box (default 120, 10 to 600), then wait for the rip and say whether the tray moved, and what the rip's own record shows of the tray and the lock; a lock not held asks nobody, and nobody pressing is 'not measured' (info, never fails) |
| `ready-to-press` | 0–1 | ready | ready-to-press [seconds] — before press-eject-in-search: ask the person, in the console, to come to the drive and say so within the time box (default 180, 10 to 600); a build that would search an empty drive asks nobody (info, never fails) |
| `press-eject-in-search` | 0 | ready | press-eject-in-search — where ready-to-press found somebody at the drive: run `cyanrip -N -d (device) -f` and, once it reads a track, show the words to press the drive's own eject button; it is recorded as any cyanrip step is. With nobody there no search runs, and it is 'not measured' (info) |
| `record-search-stopped` | 0 | ready | record-search-stopped — how that search ended: on the disc going and exit 74, as `.42` should; to its end, where nobody pressed ('not measured'); a tray found open is closed and its disc waited for. Fails only where cyanrip said the disc had gone and exited with anything else, or the search read on from an open drive until it was killed |
| `swap-disc` | 1+ (rest of line) | ready | swap-disc [minutes] [until-none | optional | back | again] <which disc, in words> — open the tray, say in the console which disc to put in, and wait (default 240 minutes, at most 1440) for the drive to read a disc other than the one taken out; fails when none comes, and every step to the next swap-disc is then prevented. With until-none (a census) it may instead end the census: the tray closed empty, a disc this run already read put back, or no new disc in time; the rest of its run-block is then not run. With optional it ends the same ways and the rest of its run-block (outside one, its section) is declined, not failed. A disc already read that ends either has its release picker or unknown-album offer closed with Cancel, said in the row. With back it asks for the disc the run began with, passes at once if that disc is in, and only that disc ends the wait. With again it asks, the same way, for the last disc a census counted in this run (the fork's A); with none counted, the rest of its section is declined |
| `start-disc` | 0 | ready | start-disc — after the disc is read and identified: record it as the disc the run started with, and pass when the run can start on it (MusicBrainz knows it, at least 5 tracks), saying whether it is one of this rig's own discs; fails otherwise. Its release is what `pick-release started` picks again |
| `next-disc` | 0–1 | ready | next-disc [minutes] — the disc loop's ask: say in plain words what the run still wants, open the tray and take any disc this run has not read (default 240 minutes, at most 1440), then ready it to rip (a release picker answered with the release of the disc before it if offered, else its first row; the unknown-album offer accepted). The tray closed empty, a disc already read put back, or no new disc in time ends the loop: the rest of its run-block is not run and every optional need still open is declined, not failed; a disc put back has its picker answered with the release this run read for it (else Cancel) and its unknown-album offer closed with Cancel, said in the row. While it waits the console offers 'This disc is damaged' |
| `classify-disc` | 1 | ready | classify-disc <label> — after the loop's cyanrip -I probe: say which open needs the disc in the drive fills (one disc fills every need it meets), each fact with how it is known: measured, offered by you, recognised as this rig's own disc, or not determined (info) |
| `if-disc` | 2+ (rest of line) | ready | if-disc fills <need> | is <disc id>[,<disc id>] | not <disc id>[,<disc id>] [reason] — decline the rest of this section, not failed, unless the disc in the drive is the one it is for: the disc classify-disc gave <need> (unknown, cdr, damaged or set), one of these MusicBrainz disc IDs (a section written for this rig's own disc), or none of them |
| `disc-needs` | 0 | ready | disc-needs — after the disc loop: every need, filled by which disc or declined and why, and which parts ran on each disc; a required need still open fails (info otherwise) |
| `expect-recordable-disc` | 0 | ready | expect-recordable-disc — the last rip's report says the drive read a CD-R or CD-RW and carries its recordable_disc note (waits for it to settle) |
| `expect-disc-set` | 0 | ready | expect-disc-set — after a set disc's rip: its FLAC's DISCNUMBER is its position in the release, its total the release's disc count, and it has an ALBUM tag; on the second disc of a pair, also that the two numbers differ and the album names agree (waits for the report) |
| `skip-rest-if-failed` | 0+ (rest of line) | ready | skip-rest-if-failed [reason] — if a step in this section has failed, the rest of the SECTION is prevented and the run carries on at the next one (abort-if-failed's smaller sibling, for a block inside a long run) |
| `record-drive-speed` | 1 | ready | record-drive-speed <label> — the drive's read-speed cap from the -j record the cyanrip step before wrote, with this boot, the disc and the SATA link (info) |
| `record-speed-at-exit` | 0 | ready | record-speed-at-exit — what the cyanrip step before, a rip with -S, said came of asking for the drive's best speed again when it finished (`.42`'s `Speed at exit:` line); a build without the line is 'not measured' (info) |
| `compare-drive-speed` | 0 | ready | compare-drive-speed — where the drive's read-speed cap changed: in this run after a named step, or since the last run (fails if read under twice) |
| `record-drive-declared` | 1 | ready | record-drive-declared <label> — what the drive declares in the -j record the cyanrip step before wrote: its firmware revision, features and mode pages, with its read retry count, read cache switch, spin-down and standby timers, tray lock and read speed (info) |
| `compare-drive-declared` | 2 | ready | compare-drive-declared <before> <after> — what the drive declares that changed between two record-drive-declared labels, by feature and by mode page byte; `first` is this run's earliest other reading (info; fails if either was not read) |
| `expect-installed` | 1 | ready | expect-installed <shortcuts|tools|drive|drive-setup|log|diagnostics|setup|dependencies> — one fact about the installation: the menu, uninstaller and Desktop entries launch the installed app; the exported tools are there; the drive has a saved offset and cache verdict; (info) its measurements are current, and its last review; no traceback was logged; (info) the errors and warnings recorded; (info) when setup last ended, how long it took and whether it installed anything; or the last dependency check (what `open dependencies` shows) finished with each one at its minimum, Picard only reported |
| `app-log` | 1+ (rest of line) | ready | app-log <text> — record every line this launch's log holds containing <text> (case-insensitive), as info; never fails, and says how much of the launch the log kept |
| `sigterm-world` | 0 | ready | sigterm-world — after a cancel-rip: wait for the post-cancel rescue's last line (up to 170 s), then record whether the cancel's own SIGTERM reached the ripper in the container, from the rescue's outcome in this launch's log and the cancelled rip's log footer (info; never fails) |
| `run-estimate` | 0 | ready | run-estimate — record how long the rest of this run should take: each rip from this drive's measured speed and the disc's track lengths, the other steps as measured on a filed Full acceptance run; anything unknown is named, never counted as zero (info) |
| `tier` | 2+ (rest of line) | ready | tier <0-4> <label> — the steps after this belong to tier N, in a block named <label> that later steps can declare a dependency on |
| `needs` | 1+ (rest of line) | ready | needs <label…> — the steps after this are PREVENTED (not skipped) if any named block already failed; the record names the prerequisite |
| `run-size` | 1 | ready | run-size <quick|standard|full> — the steps after this run in that size and every larger one; a smaller run DECLINES them (recorded, never dropped) |
| `install-ripper` | 1 | ready | install-ripper <commit|(pin)|(under-test)|(fork-pin)> — build and install that cyanrip fork build with the step engine --install-ripper uses, then read the host export's banner back; only a build our record knows (a numbered fork release, the approved build, the build under test). (pin) is the build section A accepts |
| `skip-if-same-build` | 2 | ready | skip-if-same-build <A> <B> — when A and B (as install-ripper reads them) name one build, say 'nothing to compare' (info) and mark the rest of this section N/A instead of running it |
| `record-timing` | 1 | ready | record-timing <label> — record the last rip's per-track Elapsed: seconds, AccurateRip results and log-named build, under <label> (info; an untimed track or an unnamed build is an error, not determined) |
| `compare-timings` | 2–4 | ready | compare-timings <base> <candidate> [<base2> <candidate2>] — the ratio of candidate's summed Elapsed: to base's over the same tracks; with four labels, both ratios and whether they agree within 0.05; names each timed read AccurateRip did not verify (info, a measurement; not determined when the tracks, read counts or builds do not allow it) |
| `record-accuracy` | 1–2 | ready | record-accuracy <label> [<folder>] — record the last rip's per-track AccurateRip result (verified at confidence N, frame 450 only, mismatch, not in database, no lookup), CRC32, extraction speed and FIXUP_ATOM, the log's Cache probe: line, and the build its log names, under <label>; with <folder>, the rip is the one cyanrip log a `cyanrip ... -D <folder>` step wrote this run in the rips folder (info; a log naming no build or holding no audio track is prevented, not determined; not exactly one log is an error) |
| `compare-accuracy` | 2–16 | ready | compare-accuracy <label> <label>… — per build and per track, right in N of M rips, with the distinct CRC32s each build read (info, a measurement; refused as not determined when a log names no build, the tracks differ, only one build is named, or AccurateRip gave no answer) |
| `compare-conditions` | 3–17 | ready | compare-conditions <track> <label> <label>… — per condition (the label without its trailing digits: pair1 and pair2 are `pair`), right in N of M rips of that track, its CRC32s, FIXUP_ATOM and cache probe per rip (info, a measurement; refused as not determined when a log names no build, the rips came from more than one build, a rip lacks the track, only one condition is named, or AccurateRip gave no answer) |
| `run-block` | 4 | ready | run-block <name> ×<N> as <label> — run the built-in block <name> N times (1 to 20), the runs labelled <label>1 to <label>N; expanded when the run starts, so the estimate counts every step (xN is accepted for ×N) |
| `expect-repeats` | 2–5 | ready | expect-repeats <label> same-crc|verified|at-least K of N — across the runs of <label>: every track's CRC32 the same, every track verified in every run, or verified in at least K of the N; a fail names the run and the track, and a run with no record is not determined |
| `cyanrip` | 1+ (rest of line) | ready | cyanrip <args…> — run the host-exported ripper for real, IN THE RIPS FOLDER (the output directory; an acceptance session's own rips folder), so a relative -D lands beside the app's rips; capture its exit code, exact argv, that folder and complete output. A file it is to read (--verify-log, --cover) that is not there as typed is looked for by the same name with other spaces, punctuation or case; with none, or more than one, the ripper is not run. (offset) expands to the drive's read offset, (device) to the selected drive (as -d, refused when none is selected), (lasttrack) to the loaded disc's last track number; (consumer) and (diagnostics) to the --consumer and --diagnostics words an app rip sends; (lock-tray), (read-c2) and (measure-accurate-stream) to --lock-tray, --read-c2 and --measure-accurate-stream for a build whose contract lists each (read-c2 only beside a --diagnostics record), else to nothing |
| `cyanrip-timeout` | 1–2 | ready | cyanrip-timeout <seconds> [planned] — how long each later `cyanrip` step in this run may take before it is killed (default 300; over the rip cap of 36000 is clamped to it and said); for a scripted rip, not a probe. `planned` says the next `cyanrip` step's kill IS the test (X4): it is recorded as info, naming the ripper's own record, where an unplanned timeout is an error |
| `expect-cyanrip` | 1+ (rest of line) | ready | expect-cyanrip <text> — assert the last cyanrip output contains text |
| `expect-exit` | 1 | ready | expect-exit <code|refused> — assert the last cyanrip exit code; `refused` is the build's own code for refusing to start (1, or 64 from .25) |
| `expect-deemphasis-pair` | 2 | ready | expect-deemphasis-pair <forced-folder> <disabled-folder> — read this run's cyanrip log in each -D folder (de-emphasis forced first): pass when every EAC CRC32 agrees and the integrated loudness differs by at least 0.3 LU; fail when either does not hold; blocked (not determined) when a log or value is missing or the build measures loudness before the filter or cannot be placed; a build our record lacks is placed by the fork's manifest an earlier expect-newest-pair read |
| `rig-check` | 0+ (rest of line) | ready | rig-check [album-folder] — run the seam check the cyanrip fork asked for: compose a real rip's argv, read it back out of the ripper's own -j record, classify the build, and parse the album's log. Read-only. With no folder it grades the rip this script made, and FAILs when that rip left no log; in a script that made none, the newest rip on the computer |

A verb marked **NOT IMPLEMENTED** is listed on purpose rather than
omitted: a documented capability that is not a capability fails at *run*
time, in front of an unattended batch, which is the worst moment to
discover it. Listing it with the mark is how the gap stays visible.

## Dialogs `open` accepts

`about`, `dependencies`, `diagnostics`, `drive`, `getting-started`, `guide`, `settings`, `setup`

## Limits

Read off the live constants. Every one of these exists so a typo or a
paste accident cannot strand an unattended run.

| limit | value |
|---|---|
| `max_script_lines` | 4000 |
| `max_line_characters` | 4000 |
| `max_wait_seconds` | 600.0 |
| `max_wait_for_rip_seconds` | 36000 |
| `max_overnight_wait_for_rip_seconds` | 57600 |
| `cyanrip_timeout_seconds` | 300.0 |
| `cyanrip_unreapable_grace_seconds` | 20.0 |
| `max_captured_output_characters` | 32000 |
| `step_interval_ms` | 120 |
| `max_track_range_span` | 200 |
| `max_cyanrip_arguments` | 64 |
| `max_cyanrip_argument_characters` | 4000 |

## The cyanrip passthrough

`cyanrip <args…>` runs the **host-exported binary for real**, through the
same seam the application's own probes use. It is guarded: a rip
invocation missing `-N` is refused, by delegating to the same chokepoint
every application-built rip argv passes — not by restating its rule.
Without `-N` cyanrip runs its own metadata lookup and can block on an
interactive prompt with no terminal attached, so an unattended batch would
hang forever.

These flags are exempt, because they print something and exit without
touching metadata or the drive's audio:

`--help`, `--version`, `-V`, `-h`, `-v`

Arguments containing a control character or a line break are refused:
NUL, newline and every other C0 control, DEL, the C1 range (which holds NEL)
and U+2028/U+2029. That is not injection — no shell is involved — it is
**log forgery**: cyanrip writes its argv into an archival log, and any of
these could fabricate a line in a document whose whole purpose is being
trustworthy evidence.

## Settings `set` and `expect` accept

Keyed on the **`config.toml` field name**, not the dialog's row label — a
row label is display text and a script keyed on it breaks for reasons
unrelated to the setting. Every `set` is checked by the same validator the
Settings dialog uses, so a script can never persist a value the dialog
would have refused; a *warning*-severity issue does not block, because the
dialog lets a person proceed past one and a script must not be stricter
than the UI it stands in for.

| field | value type |
|---|---|
| `output_dir` | text |
| `track_template` | text |
| `track_template_unknown` | text |
| `metaflac_path` | text |
| `read_offset` | integer |
| `override_read_offset` | boolean (on/off) |
| `auto_launch_picard` | boolean (on/off) |
| `auto_eject_after_rip` | boolean (on/off) |
| `notify_on_completion` | boolean (on/off) |
| `drive_setup_prompted` | boolean (on/off) |
| `host_setup_prompted` | boolean (on/off) |
| `host_setup_declined` | boolean (on/off) |
| `appimage_integration_prompted` | boolean (on/off) |
| `integration_declined_path` | text |
| `integration_declined_version` | text |
| `library_dir` | text |
| `debug_logging` | boolean (on/off) |
| `cover_art` | text |
| `save_additional_art` | boolean (on/off) |
| `cover_art_max_px` | integer |
| `fetch_lyrics` | boolean (on/off) |
| `rip_on_insert` | boolean (on/off) |
| `max_retries` | integer |
| `force_overread` | boolean (on/off) |
| `prefer_disc_isrc` | boolean (on/off) |
| `secure_rerip_matches` | integer |
| `secure_rerip_dynamic` | boolean (on/off) |
| `rerip_offset_variant` | boolean (on/off) |
| `second_read_without_accuraterip` | boolean (on/off) |
| `read_speed_mode` | text |
| `read_speed` | integer |
| `ctdb_verify_after_rip` | boolean (on/off) |
| `ctdb_repair_after_rip` | boolean (on/off) |
| `ctdb_submit_after_rip` | boolean (on/off) |
| `verify_flac_after_rip` | boolean (on/off) |
| `write_eac_log_after_rip` | boolean (on/off) |
| `disc_image` | text |
| `deemphasised_copy` | boolean (on/off) |
| `hdcd_check_after_rip` | boolean (on/off) |
| `output_format` | text |
| `mp3_vbr_quality` | integer |
| `extra_output_formats` | text |
| `opus_bitrate_kbps` | integer |
| `vorbis_quality` | integer |
| `aac_bitrate_kbps` | integer |
| `m3u_playlist` | boolean (on/off) |
| `rip_goal` | text |
| `update_channel` | text |
| `ripper_channel` | text |
| `test_script_path` | text |
| `test_script_autorun` | boolean (on/off) |
| `schema_version` | integer |

## Rules for writing a test that is worth running

These are not style preferences. Every one was paid for by a green test
that was measuring nothing, here or in the cyanrip fork. The general
versions live in `docs/testing.md`; what follows is how each one lands in
a *script*, which is where they are easiest to get wrong because a script
runs unattended and nobody watches it pass.

**1. Every script needs a floor — an assertion that fails when nothing
happened.** `rip` on a disc that was never identified rips zero tracks and
reports success exactly like a real rip. `expect-tracks <n>` before the
rip is the floor, and it is why the shipped example carries one with a
comment telling you not to delete it. *A check that can be satisfied by
finding nothing is decoration.*

**2. Assert the subject, not just the shape.** `expect-cyanrip 0.9.4` is
satisfied by stock upstream. `expect-cyanrip platterpus-fork-g<sha>` is
satisfied only by the build you meant. Where a check matches on a label,
make it also require the content — the label answers *did they name it*,
the content answers *did they do it*, and only the pair is a check.

**3. Pin your input, not only your logic.** A script that sets nothing
inherits whatever the config happened to hold from the last run, so a
passing result describes a configuration you cannot reconstruct. `expect`
the settings the outcome depends on *before* the step that depends on
them, even the ones you did not change.

**4. A failure is data. Do not abort on it.** The batch continues past a
failed step on purpose: the later measurements are often what explain the
earlier failure, and a rig session is the scarce resource. Reach for
`abort` only when continuing would be unsafe or meaningless — for example
when the wrong ripper is installed, because every artifact after that
point describes the wrong binary.

**5. Give every pass its own name.** `album <title>` decides the output
folder. Two passes with one title means the second overwrites the first,
and a session that destroys its own evidence has destroyed the thing it
was run to produce.

**6. Bound everything that waits.** `wait-for-rip` takes a timeout because
an unattended run that hangs is indistinguishable from one still working.
The caps in the table above are backstops for typos, not a substitute for
choosing a real number.

**7. Say which build produced the artifact.** Start with `cyanrip
--version` and assert the build tag. A version number cannot separate the
fork from upstream — the fork deliberately carries upstream's — and two
logs of one disc from two binaries are not interchangeable evidence.

**8. Record what you could not test.** A transcript that omits a step
reads like a transcript that passed it. If something needs a person, put
a `log` line saying so, in the script, at the point it would have run.

## Worked example, annotated

The smallest script that is actually worth running. Every line is one of
the rules above.

```
log ===== identity first =====
cyanrip --version                       # rule 7: which binary is this?
expect-exit 0
expect-cyanrip platterpus-fork-gddf7ac3 # rule 2: the tag, not the version

log ===== pin the inputs =====
expect output_format flac               # rule 3: state what you rely on
set force_overread off                  # -O hangs the BDR-209D
expect force_overread off               # and prove the set took

log ===== the disc =====
rescan
wait 20
expect-tracks 14                        # rule 1: THE FLOOR
select-tracks all
album Synchronicity (pass 1)            # rule 5: its own folder

log ===== rip =====
rip
wait-for-rip 5400                       # rule 6: bounded
screenshot after-rip
```

A fuller one, kept current and runnable, is
`src/platterpus/rig_scripts/police-rerip.txt`.

## Recipes

| you want to… | write |
|---|---|
| re-rip only the tracks that failed | `select-tracks 3,7,11-13` |
| prove a probe refuses on a disc image | `cyanrip --cache-probe -N` then `expect-cyanrip not run` |
| check a setting without changing it | `expect <field> <value>` |
| test the cancel path | `rip`, `wait 30`, `cancel-rip`, `wait-for-rip 180` |
| capture the whole window, dialogs included | `screenshot <name>` |
| record visible state as text | `snapshot <name>` |
| run any ripper invocation for real | `cyanrip <args…>` |

## Adding a verb

Two edits, and the order matters because the second is what makes the
first real:

1. Add a `Verb(...)` row to `src/platterpus/uiscript/verbs.py`. That table
   **is the security boundary** — the parser refuses anything not listed,
   so a new capability is a deliberate edit rather than a side effect of
   implementing something else.
2. Add a `_do_<name>` method to `src/platterpus/uiscript/runner.py`
   (hyphens become underscores).

`tests/test_uiscript.py` sweeps the table against the runner's real
handlers in both directions, so an advertised verb with no implementation
— or an implementation nobody can reach — fails CI rather than failing at
run time in front of an unattended batch. Regenerate this page afterwards:
`python scripts/emit_script_language.py`.

**Drive the real widget.** A handler should reach the same slot a click
reaches, not build its own version of the action. A harness that is safer
or simpler than the product makes the product's gap invisible, which is
the same reason the `cyanrip` verb is a real passthrough rather than a
simulation.

**What must never become a verb:** ejecting, deleting, uninstalling,
installing a dependency, launching an external application. The failure
mode of an unattended destructive action is unbounded, and every one of
those is reachable from a GUI a person is driving. A script that needs one
of them is a script that needs a person.

## Outcomes, and what each one means

| outcome | meaning |
|---|---|
| `PASS` | the step did what it said |
| `FAIL` | the step ran and the assertion did not hold — **the batch continues** |
| `ERROR` | the step could not run at all: a bad argument, a missing widget, a runner fault |
| `SKIPPED` | declined: the chosen run size leaves this step's section out (recorded, never dropped) |
| `BLOCKED` | prevented: the batch was stopped before it (`abort`, a stop from the console), or a block it `needs` had already failed; the record says which |
| `UNREACHABLE` | cannot run on this equipment at all, which is not a choice that could be reversed |
| `INFO` | the step gathered a fact and asserted nothing (the wrapper probe, or a screenshot rendered while the display was not showing the app) |

`ERROR` and `FAIL` are different on purpose. `FAIL` is a measurement —
the product did something you did not expect. `ERROR` is the script or the
harness being wrong, and it means the measurement never happened. Reading
them as the same thing turns *a test that could not run* into *a test that
found nothing wrong*.

## The same thing, as data

```json
{
  "language": "platterpus-uiscript",
  "grammar_version": 1,
  "platterpus_version": "0.7.144",
  "syntax": {
    "one_statement_per_line": true,
    "comment_prefix": "#",
    "blank_lines_ignored": true,
    "argument_separator": "whitespace",
    "quoting": false,
    "case_sensitive_verbs": false,
    "trailing_free_text_verbs": [
      "log",
      "abort",
      "abort-if-failed",
      "callout",
      "answer-dialog",
      "set",
      "expect",
      "expect-contains",
      "pick-release",
      "album",
      "album-artist",
      "expect-status",
      "wait-for-status",
      "expect-album-audit",
      "track-title",
      "expect-refused",
      "cyanrip-alongside",
      "swap-disc",
      "if-disc",
      "skip-rest-if-failed",
      "app-log",
      "tier",
      "needs",
      "cyanrip",
      "expect-cyanrip",
      "rig-check"
    ]
  },
  "verbs": [
    {
      "name": "log",
      "min_args": 1,
      "max_args": null,
      "takes_paths": false,
      "implemented": true,
      "help": "log <text> \u2014 write a line into the transcript"
    },
    {
      "name": "wait",
      "min_args": 1,
      "max_args": 1,
      "takes_paths": false,
      "implemented": true,
      "help": "wait <seconds> \u2014 pause (fractions allowed, max 600)"
    },
    {
      "name": "abort",
      "min_args": 0,
      "max_args": null,
      "takes_paths": false,
      "implemented": true,
      "help": "abort [reason] \u2014 stop the batch here. Two other verbs can end a run: `abort-if-failed`, on a failure in its own section, and a `wait-for-rip` that runs out with the rip still reading. So can the drive: a run whose drive has gone waits ten minutes for it, then stops"
    },
    {
      "name": "abort-if-failed",
      "min_args": 0,
      "max_args": null,
      "takes_paths": false,
      "implemented": true,
      "help": "abort-if-failed [reason] \u2014 stop ONLY if a step has already failed. For a PRECONDITION (am I on the right build?), where continuing gathers hours of evidence about the wrong subject. A finding must never use this."
    },
    {
      "name": "screenshot",
      "min_args": 1,
      "max_args": 1,
      "takes_paths": false,
      "implemented": true,
      "help": "screenshot <name> \u2014 save a PNG of the whole app, dialogs included"
    },
    {
      "name": "snapshot",
      "min_args": 1,
      "max_args": 1,
      "takes_paths": false,
      "implemented": true,
      "help": "snapshot <name> \u2014 record the visible state as text in the transcript"
    },
    {
      "name": "callout",
      "min_args": 2,
      "max_args": null,
      "takes_paths": false,
      "implemented": true,
      "help": "callout <n> <label\u2026> \u2014 mark the one visible button or label reading <label> with the number <n> on the next screenshot (a trailing * matches a prefix); fails unless exactly one widget reads it"
    },
    {
      "name": "record",
      "min_args": 3,
      "max_args": 3,
      "takes_paths": false,
      "implemented": true,
      "help": "record <name> <seconds> <fps> \u2014 a burst of main-window frames, <name>-0001.png onward, with a manifest; 0.5 to 20 s at 1 to 15 fps, and a lost frame fails the step"
    },
    {
      "name": "open",
      "min_args": 1,
      "max_args": 1,
      "takes_paths": false,
      "implemented": true,
      "help": "open <settings|dependencies|about|diagnostics|guide|getting-started|setup|drive> \u2014 open a dialog"
    },
    {
      "name": "ok",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "ok \u2014 accept the dialog on top"
    },
    {
      "name": "cancel",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "cancel \u2014 dismiss the dialog on top"
    },
    {
      "name": "answer-dialog",
      "min_args": 3,
      "max_args": null,
      "takes_paths": false,
      "implemented": true,
      "help": "answer-dialog <ok|cancel|click=<label-substring>> <seconds> <title-substring> \u2014 wait up to <seconds> for a dialog whose title contains <title-substring>, then accept it, dismiss it, or click the one button whose label contains <label-substring>; fails if a different dialog is up at the deadline, or if the named button is absent, ambiguous or disabled"
    },
    {
      "name": "expect-dialog",
      "min_args": 1,
      "max_args": 1,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-dialog <title-or-none> \u2014 assert which dialog is on screen"
    },
    {
      "name": "set",
      "min_args": 2,
      "max_args": null,
      "takes_paths": true,
      "implemented": true,
      "help": "set <config-field> <value> \u2014 change a setting (validated, then saved); booleans take on/off"
    },
    {
      "name": "expect",
      "min_args": 2,
      "max_args": null,
      "takes_paths": false,
      "implemented": true,
      "help": "expect <config-field> <value> \u2014 assert a setting equals a value"
    },
    {
      "name": "expect-contains",
      "min_args": 2,
      "max_args": null,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-contains <config-field> <text> \u2014 assert a setting contains text"
    },
    {
      "name": "expect-config-saved",
      "min_args": 0,
      "max_args": 1,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-config-saved [seconds] \u2014 the settings file on disk holds every running setting, read back without repairing it; with <seconds>, it was also written within that many seconds (up to 600)"
    },
    {
      "name": "rescan",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "rescan \u2014 re-read the disc in the drive, and wait (up to 660 s) until the read has identified it or its own release picker is open"
    },
    {
      "name": "settle-scan",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "settle-scan \u2014 wait (up to 660 s) for the disc scan the app started by itself, and close what it asked with Cancel (a later `rescan` asks again)"
    },
    {
      "name": "pick-release",
      "min_args": 1,
      "max_args": null,
      "takes_paths": false,
      "implemented": true,
      "help": "pick-release <mbid|prefix|N|started> [or <mbid|prefix|N>]\u2026 [seconds] \u2014 answer the MusicBrainz release picker when a disc has more than one candidate, so an unattended run does not stop at a modal. Each `or` alternative is tried in turn; `started` is the release start-disc read (the disc the run started with), or else the first release this run picked. Passes without choosing only if no picker appears AND tracks are loaded (the disc was unambiguous). Never answers a picker an older, superseded scan left open"
    },
    {
      "name": "album",
      "min_args": 1,
      "max_args": null,
      "takes_paths": false,
      "implemented": true,
      "help": "album <title> \u2014 set the album title, so repeat rips land in separate folders"
    },
    {
      "name": "album-artist",
      "min_args": 1,
      "max_args": null,
      "takes_paths": false,
      "implemented": true,
      "help": "album-artist <name> \u2014 set the album artist for this rip"
    },
    {
      "name": "select-tracks",
      "min_args": 1,
      "max_args": 1,
      "takes_paths": false,
      "implemented": true,
      "help": "select-tracks <all|none|1,3,5-7> \u2014 choose which tracks the rip covers (this is cyanrip's -l)"
    },
    {
      "name": "rip",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "rip \u2014 start the rip (needs an identified disc); a disc scan, or an earlier stop, that is still running is waited for first"
    },
    {
      "name": "wait-for-rip",
      "min_args": 1,
      "max_args": 2,
      "takes_paths": false,
      "implemented": true,
      "help": "wait-for-rip <seconds> [overnight] \u2014 wait for the rip to finish; <seconds> is what the script expects, and past it the wait goes on (the step says so) up to a 10-hour ceiling, which ends the run and cancels that rip. `overnight` raises that ceiling to 16 hours for this step alone (TASKS R356); no pre-built test asks for it since the damaged disc's re-read rips tracks 1 to 17 (TASKS R360)"
    },
    {
      "name": "cancel-rip",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "cancel-rip \u2014 cancel the rip this script's last `rip` step started. A run that ends early (`abort`, Stop, a `wait-for-rip` that runs out) cancels that rip too"
    },
    {
      "name": "force-stop-rip",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "force-stop-rip \u2014 on the rip this script's last `rip` step started: press Cancel, then the Force stop button that a cancel brings up. It kills the reader and opens the drive's tray; the step ends when the rip has, and fails if it has not within five minutes"
    },
    {
      "name": "record-kept-tracks",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "record-kept-tracks \u2014 after force-stop-rip: close the tray, wait for the disc, and say which of the tracks the log finished still hold the sound their log says, each file decoded and its checksum compared. Fails only where the installed build is the fork's `.42` or later, which promises to keep them, and one was lost; on an older build it is a measurement (info)"
    },
    {
      "name": "stop-track",
      "min_args": 0,
      "max_args": 1,
      "takes_paths": false,
      "implemented": true,
      "help": "stop-track [seconds] \u2014 press Stop this track for the rip this script's last `rip` step started, then wait up to <seconds> (600 by default, at most 1800) for cyanrip to say what the stop did: the read it kept, or the track not read whole. BLOCKED, with the rip cancelled, on a ripper build without --stop-track-file; FAIL, with the rip cancelled, if cyanrip does not say it stopped in time"
    },
    {
      "name": "expect-stopped-on-request",
      "min_args": 1,
      "max_args": 1,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-stopped-on-request <track> \u2014 the finished rip's own log, read from disk, says a stop on request ended that track's reads: not read whole, or its -Z re-reads stopped with a read kept (cyanrip .39; TASKS R49)"
    },
    {
      "name": "expect-status",
      "min_args": 1,
      "max_args": null,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-status <text> \u2014 assert the rip status line (the one under the Overall progress bar) contains text, case-insensitively"
    },
    {
      "name": "wait-for-status",
      "min_args": 2,
      "max_args": null,
      "takes_paths": false,
      "implemented": true,
      "help": "wait-for-status <seconds> <text> \u2014 wait (up to 3 hours) until the rip status line contains text, case-insensitively, to act at a phase of a rip; fails if the rip it watched ends first"
    },
    {
      "name": "expect-no-rip",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-no-rip \u2014 assert no rip is running: the answer before this step (an overwrite prompt's Cancel) started nothing"
    },
    {
      "name": "expect-rip-complete",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-rip-complete \u2014 assert the last rip FINISHED, read from the ripper's own log (completion footer, track tally, no truncation) rather than from the status line; read instability is reported, not graded"
    },
    {
      "name": "expect-log-well-formed",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-log-well-formed \u2014 assert the ripper's log is an intact, attested record (completion footer present with EITHER verdict, not truncated, FUN512 signature well-formed); use where a rip was cancelled and `expect-rip-complete` cannot state the claim"
    },
    {
      "name": "expect-derived-output",
      "min_args": 1,
      "max_args": 2,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-derived-output <mp3|wavpack|wav> [seconds] \u2014 assert the derived files the chosen output format calls for exist beside the FLAC masters, one per master, and that the report's derived-file verification ran. Waits (default 600s) because the transcode runs after `wait-for-rip` returns; the format is named here rather than read from Settings, so the step cannot check a setting against itself"
    },
    {
      "name": "expect-verification",
      "min_args": 0,
      "max_args": 1,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-verification [seconds] \u2014 assert this rip's post-rip checks (CTDB, FLAC integrity, derived-format) finished and left a result, rather than being dropped when the next rip started. Waits (default 600s) because the checks run after `wait-for-rip` returns; at least one gate must have run, so the step cannot pass over a rip that checked nothing, and a check that ran and failed, or a derived one that did not run, FAILs"
    },
    {
      "name": "expect-album-audit",
      "min_args": 0,
      "max_args": null,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-album-audit [check\u2026] \u2014 re-run the rip's own self-audit against the files on disk: every check (or only those named) must run, raise no warning and reach ok \u2014 among them cyanrip's -Y verdict on its own log, the cue sheet, the EAC log's checksum and CRCs, and the audio files. Two warnings are expected rather than failed: the build under test saying it is an unreleased build, when the report shows it is that build; and a ripping-error tally that is the completion check's only finding and that the record places entirely on first reads replaced by a read AccurateRip verified"
    },
    {
      "name": "expect-accuraterip",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-accuraterip \u2014 every ripped track has an AccurateRip answer (accurate, one frame, mismatch or not in the database all count; no lookup does not), and the report agrees with the log on disk"
    },
    {
      "name": "expect-ctdb",
      "min_args": 1,
      "max_args": 1,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-ctdb <whole|partial> \u2014 CTDB reached the verdict this rip calls for: compared for a whole disc (a match CTDB outvotes fails), declined if partial"
    },
    {
      "name": "ctdb-submission-dry-run",
      "min_args": 1,
      "max_args": 1,
      "takes_paths": false,
      "implemented": true,
      "help": "ctdb-submission-dry-run <eligible|refused|compare> \u2014 build the CTDB submission this rip would send, write it to the run's folder, and never send it; eligible: the rip qualifies and it was built; refused: the rule refuses the rip, and the reason is given; compare: built whether or not the rule would send it, for expect-ctdb-submission, saying which"
    },
    {
      "name": "expect-ctdb-submission",
      "min_args": 1,
      "max_args": 1,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-ctdb-submission <entry> \u2014 the last dry run equals what CTDB holds for that entry, read-only: TOC, CRCs, syndrome, parity, and the whole recovery record byte for byte"
    },
    {
      "name": "expect-read-offset",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-read-offset \u2014 the read offset the rip applied is right: the AccurateRip drive list agrees, or AccurateRip confirmed it on this disc, and the -s we sent is what the log applied (not determined never passes)"
    },
    {
      "name": "expect-track-records",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-track-records \u2014 every track of the last rip says how it was verified, in the report and the EAC-layout log; fails on Accurately ripped for a track repaired from CTDB, or any OK over reads that disagree; and each repaired track must be verified by AccurateRip v2 (not determined is blocked)"
    },
    {
      "name": "expect-derived-files",
      "min_args": 1,
      "max_args": 2,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-derived-files <mp3|wavpack|wav> [quality] \u2014 open each derived file: its master's length, its tags and cover (MP3, WavPack), and the encoder and MP3 -q:a that ran, from the report; MP3 names the quality the script set"
    },
    {
      "name": "expect-tags",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-tags \u2014 every ripped FLAC's album, album artist, title, artist and track number are exactly what the track table held when the rip started, read from the file"
    },
    {
      "name": "expect-file-names",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-file-names \u2014 every ripped FLAC is in the folders, and has the name, that the preview in Settings promises for this rip's tags and the naming pattern in force. Not for a rip to a new numbered folder, whose pattern differs; blocked where a tag the pattern uses is empty"
    },
    {
      "name": "expect-cover-art",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-cover-art \u2014 the FLACs hold the cover art the cover_art setting asks for (embedded in every one, or none), matching the report's count"
    },
    {
      "name": "track-title",
      "min_args": 2,
      "max_args": null,
      "takes_paths": false,
      "implemented": true,
      "help": "track-title <n> <title\u2026> \u2014 set track n's title as a typed edit would (refused while a rip runs)"
    },
    {
      "name": "set-library-scratch",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "set-library-scratch \u2014 point library_dir at a scratch folder inside the rips folder (the output directory), so a finished rip is filed there and never in your library; `set library_dir \"\"` turns the move off again"
    },
    {
      "name": "expect-library-move",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-library-move \u2014 the last rip's album folder was filed in the library folder, with its log and report, and nothing left behind; waits (600s), because a rip is filed only after its post-rip checks finish"
    },
    {
      "name": "expect-rip-argv",
      "min_args": 2,
      "max_args": 2,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-rip-argv <with|without> <flag> \u2014 the last rip's whole-disc pass sent this cyanrip flag, or left it out, read from the argv as spawned"
    },
    {
      "name": "expect-pregaps-agree",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-pregaps-agree \u2014 every rip of one disc in this run lists the same pregaps (cyanrip's Gaps: block), naming each track that differs; info either way, blocked when fewer than two logs of one disc could be compared"
    },
    {
      "name": "expect-newest-pair",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-newest-pair \u2014 the build this app reviews is the fork's newest release and this app is our newest release; a pair that cannot be shown newest fails too (D3; `expect-ripper-under-test` checks the installed ripper is that build)"
    },
    {
      "name": "expect-found-offset",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-found-offset \u2014 the previous `cyanrip -f` found the offset set-drive-offset set for this drive"
    },
    {
      "name": "cache-probe",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "cache-probe \u2014 run cd-paranoia -A on the selected drive and record what it measures (info; its output is saved beside the transcript)"
    },
    {
      "name": "speed-check",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "speed-check \u2014 run Set up drive's reading-speed check on the selected drive: a few short timed reads at its own speed and at 4x, and whether it read slower when asked (info, up to about two minutes; writes no music and saves nothing with the drive)"
    },
    {
      "name": "expect-secure-rerip",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-secure-rerip \u2014 assert the secure re-read actually RAN on this rip (at least one track block carries cyanrip's Scope: line), the graded form of rig-check's 'genuinely exercised' row"
    },
    {
      "name": "expect-identified",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-identified \u2014 assert the disc was identified against MusicBrainz (a well-formed release MBID is held), not merely that the track table has rows, which placeholder rows also satisfy"
    },
    {
      "name": "expect-unidentified",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-unidentified \u2014 assert the disc was NOT identified and will rip as an unknown album: no release id, placeholder rows loaded, the 'Rip as unknown album' confirmation accepted, Picard not set to launch"
    },
    {
      "name": "expect-unknown-record",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-unknown-record \u2014 the last rip's report records an unknown-album rip with no release id and no failed tagging pass (waits for it to settle)"
    },
    {
      "name": "expect-refused",
      "min_args": 2,
      "max_args": null,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-refused <setting> <value> \u2014 assert the validator REFUSES this value and leaves the setting unchanged (the pass condition is a refusal)"
    },
    {
      "name": "keep",
      "min_args": 1,
      "max_args": 1,
      "takes_paths": false,
      "implemented": true,
      "help": "keep <config-field> \u2014 leave this setting as it is for the run, on purpose, and record its value (the baseline sets or keeps every setting)"
    },
    {
      "name": "expect-kept",
      "min_args": 1,
      "max_args": 1,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-kept <config-field> \u2014 assert the setting still has the value the last `keep` of it recorded (fails when it changed; an error with no keep)"
    },
    {
      "name": "set-drive-offset",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "set-drive-offset \u2014 set the read offset for the drive in THIS machine: the one it is already set to, or else the AccurateRip drive list's (fails if neither is known)"
    },
    {
      "name": "expect-drive-offset",
      "min_args": 0,
      "max_args": 1,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-drive-offset [<offset>] \u2014 assert the selected drive's read offset is still the one set-drive-offset set, with the override on; with <offset>, also that it is that number (a script written for one drive)"
    },
    {
      "name": "expect-offset-refusal",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-offset-refusal \u2014 turn the read-offset override off and press Start: a drive the AccurateRip list does not carry must be refused ('Set up your drive first') with no rip; the wizard is declined and the override put back. On a listed drive the app would apply the list's offset and rip, so the step records unreachable and changes nothing"
    },
    {
      "name": "expect-ripper-under-test",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-ripper-under-test \u2014 assert the installed cyanrip is the build the handshake record names: the build under test while a round is open, and the approved build between rounds (run a `cyanrip --version` first)"
    },
    {
      "name": "expect-ripper-bounds-overread",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-ripper-bounds-overread \u2014 assert the installed cyanrip bounds -O (reads each frame outside the disc once and says so in a `Beyond disc:` line): fails on a build known not to, and is not determined (an error) on one Platterpus cannot place (run a `cyanrip --version` first)"
    },
    {
      "name": "probe-ripper-wrapper",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "probe-ripper-wrapper \u2014 time the host-exported ripper wrapper, the container entry and the in-container binary to find which one fails to exit. Records the verdict; never fails the run"
    },
    {
      "name": "expect-tracks",
      "min_args": 1,
      "max_args": 1,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-tracks <count|count+> \u2014 assert how many track rows are loaded; a trailing '+' means 'at least this many', which is what a script that must work on any disc actually wants"
    },
    {
      "name": "expect-drive-free",
      "min_args": 0,
      "max_args": 1,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-drive-free [seconds] \u2014 nothing holds the drive (fuser), waiting up to seconds (default 20) for a reader finishing its read; info if not determined"
    },
    {
      "name": "record-kernel-log",
      "min_args": 1,
      "max_args": 1,
      "takes_paths": false,
      "implemented": true,
      "help": "record-kernel-log <label> \u2014 this boot's kernel messages about the drive since the run began (journalctl), into the run folder (info)"
    },
    {
      "name": "record-accurate-stream",
      "min_args": 1,
      "max_args": 1,
      "takes_paths": false,
      "implemented": true,
      "help": "record-accurate-stream <label> \u2014 the `Accurate stream measured:` line the `cyanrip` step before printed (`.38`'s --measure-accurate-stream: one span read five times from different starts), read and recorded (info); fails only when that step was sent the flag and printed no such line"
    },
    {
      "name": "compare-c2-positions",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "compare-c2-positions \u2014 the diagnostics record the `cyanrip` step before wrote, read off the GUI thread: per track, the reads whose C2 pointers flagged a byte, how many of paranoia's error positions fall inside them, the reads refused C2, and the failed reads (info, a measurement); fails only when that step was sent --read-c2 and its record, read, has no track with C2 pointers"
    },
    {
      "name": "compare-rips",
      "min_args": 2,
      "max_args": 2,
      "takes_paths": false,
      "implemented": true,
      "help": "compare-rips <folder> <folder> \u2014 the tracks that two `cyanrip \u2026 -D <folder>` steps of this run both wrote, each file decoded and the two compared one CD frame at a time: how many frames differ, which, and how many are silence in one rip only, beside each log's `Filled in:` numbers (info, a measurement: two rips that agree are two reads that agree, never proof that they are right). BLOCKED where a rip left no log, or no file that decodes"
    },
    {
      "name": "cyanrip-alongside",
      "min_args": 1,
      "max_args": null,
      "takes_paths": false,
      "implemented": true,
      "help": "cyanrip-alongside <args\u2026> \u2014 while a rip this script started reads, run one probe-only `cyanrip \u2026 -I` line on the drive anyway, through the `cyanrip` verb's own checks, recording how the second reader fares (the `cyanrip` verb refuses this; here it is the measurement). Errors with no rip reading or without `-I`; a kill at its limit never frees the rip's drive"
    },
    {
      "name": "record-folder-files",
      "min_args": 2,
      "max_args": 2,
      "takes_paths": false,
      "implemented": true,
      "help": "record-folder-files <label> <folder> \u2014 keep every file under <folder> (inside the rips folder, where the `cyanrip` verb runs): its SHA-256, size and modification time, read off the GUI thread (info)"
    },
    {
      "name": "compare-folder-files",
      "min_args": 3,
      "max_args": 3,
      "takes_paths": false,
      "implemented": true,
      "help": "compare-folder-files <before> <after> <same|replaced> \u2014 two record-folder-files labels: `same` passes when no file was added, removed or written; `replaced` when every file was written again (new content, or the same content with a new time); errors when <before> holds no file"
    },
    {
      "name": "record-read-stalls",
      "min_args": 1,
      "max_args": 1,
      "takes_paths": false,
      "implemented": true,
      "help": "record-read-stalls <label> \u2014 the `read_stalls` block of the diagnostics record the `cyanrip` step before wrote (how many reads stalled past --stall-secs, and the longest by seconds, track and sector), read off the GUI thread and recorded (info)"
    },
    {
      "name": "cycle-tray",
      "min_args": 0,
      "max_args": 2,
      "takes_paths": false,
      "implemented": true,
      "help": "cycle-tray [times] [held-is-measured] \u2014 open and close the tray with the disc in and wait for the disc, 1 to 5 times (default 1); fails if the tray will not move, except that with held-is-measured a tray that will not open is recorded as a measurement (after a SIGKILLed --lock-tray rip)"
    },
    {
      "name": "eject-while-ripping",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "eject-while-ripping \u2014 once, while a rip this script started reads with --lock-tray on a build that lists it, and only once that rip's own Tray lock: row says held (waited for up to 300 s): ask the tray to open (eject's CD-ROM request only), and say whether the tray moved and how the rip ended; a tray that opened is closed after it (info, never fails; a lock not held, or anything else, is 'not measured')"
    },
    {
      "name": "press-eject-button",
      "min_args": 0,
      "max_args": 1,
      "takes_paths": false,
      "implemented": true,
      "help": "press-eject-button [seconds] \u2014 under the same locked rip, once its Tray lock: row says held: ask the person, in the console, to press the drive's own eject button once within the time box (default 120, 10 to 600), then wait for the rip and say whether the tray moved, and what the rip's own record shows of the tray and the lock; a lock not held asks nobody, and nobody pressing is 'not measured' (info, never fails)"
    },
    {
      "name": "ready-to-press",
      "min_args": 0,
      "max_args": 1,
      "takes_paths": false,
      "implemented": true,
      "help": "ready-to-press [seconds] \u2014 before press-eject-in-search: ask the person, in the console, to come to the drive and say so within the time box (default 180, 10 to 600); a build that would search an empty drive asks nobody (info, never fails)"
    },
    {
      "name": "press-eject-in-search",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "press-eject-in-search \u2014 where ready-to-press found somebody at the drive: run `cyanrip -N -d (device) -f` and, once it reads a track, show the words to press the drive's own eject button; it is recorded as any cyanrip step is. With nobody there no search runs, and it is 'not measured' (info)"
    },
    {
      "name": "record-search-stopped",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "record-search-stopped \u2014 how that search ended: on the disc going and exit 74, as `.42` should; to its end, where nobody pressed ('not measured'); a tray found open is closed and its disc waited for. Fails only where cyanrip said the disc had gone and exited with anything else, or the search read on from an open drive until it was killed"
    },
    {
      "name": "swap-disc",
      "min_args": 1,
      "max_args": null,
      "takes_paths": false,
      "implemented": true,
      "help": "swap-disc [minutes] [until-none | optional | back | again] <which disc, in words> \u2014 open the tray, say in the console which disc to put in, and wait (default 240 minutes, at most 1440) for the drive to read a disc other than the one taken out; fails when none comes, and every step to the next swap-disc is then prevented. With until-none (a census) it may instead end the census: the tray closed empty, a disc this run already read put back, or no new disc in time; the rest of its run-block is then not run. With optional it ends the same ways and the rest of its run-block (outside one, its section) is declined, not failed. A disc already read that ends either has its release picker or unknown-album offer closed with Cancel, said in the row. With back it asks for the disc the run began with, passes at once if that disc is in, and only that disc ends the wait. With again it asks, the same way, for the last disc a census counted in this run (the fork's A); with none counted, the rest of its section is declined"
    },
    {
      "name": "start-disc",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "start-disc \u2014 after the disc is read and identified: record it as the disc the run started with, and pass when the run can start on it (MusicBrainz knows it, at least 5 tracks), saying whether it is one of this rig's own discs; fails otherwise. Its release is what `pick-release started` picks again"
    },
    {
      "name": "next-disc",
      "min_args": 0,
      "max_args": 1,
      "takes_paths": false,
      "implemented": true,
      "help": "next-disc [minutes] \u2014 the disc loop's ask: say in plain words what the run still wants, open the tray and take any disc this run has not read (default 240 minutes, at most 1440), then ready it to rip (a release picker answered with the release of the disc before it if offered, else its first row; the unknown-album offer accepted). The tray closed empty, a disc already read put back, or no new disc in time ends the loop: the rest of its run-block is not run and every optional need still open is declined, not failed; a disc put back has its picker answered with the release this run read for it (else Cancel) and its unknown-album offer closed with Cancel, said in the row. While it waits the console offers 'This disc is damaged'"
    },
    {
      "name": "classify-disc",
      "min_args": 1,
      "max_args": 1,
      "takes_paths": false,
      "implemented": true,
      "help": "classify-disc <label> \u2014 after the loop's cyanrip -I probe: say which open needs the disc in the drive fills (one disc fills every need it meets), each fact with how it is known: measured, offered by you, recognised as this rig's own disc, or not determined (info)"
    },
    {
      "name": "if-disc",
      "min_args": 2,
      "max_args": null,
      "takes_paths": false,
      "implemented": true,
      "help": "if-disc fills <need> | is <disc id>[,<disc id>] | not <disc id>[,<disc id>] [reason] \u2014 decline the rest of this section, not failed, unless the disc in the drive is the one it is for: the disc classify-disc gave <need> (unknown, cdr, damaged or set), one of these MusicBrainz disc IDs (a section written for this rig's own disc), or none of them"
    },
    {
      "name": "disc-needs",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "disc-needs \u2014 after the disc loop: every need, filled by which disc or declined and why, and which parts ran on each disc; a required need still open fails (info otherwise)"
    },
    {
      "name": "expect-recordable-disc",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-recordable-disc \u2014 the last rip's report says the drive read a CD-R or CD-RW and carries its recordable_disc note (waits for it to settle)"
    },
    {
      "name": "expect-disc-set",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-disc-set \u2014 after a set disc's rip: its FLAC's DISCNUMBER is its position in the release, its total the release's disc count, and it has an ALBUM tag; on the second disc of a pair, also that the two numbers differ and the album names agree (waits for the report)"
    },
    {
      "name": "skip-rest-if-failed",
      "min_args": 0,
      "max_args": null,
      "takes_paths": false,
      "implemented": true,
      "help": "skip-rest-if-failed [reason] \u2014 if a step in this section has failed, the rest of the SECTION is prevented and the run carries on at the next one (abort-if-failed's smaller sibling, for a block inside a long run)"
    },
    {
      "name": "record-drive-speed",
      "min_args": 1,
      "max_args": 1,
      "takes_paths": false,
      "implemented": true,
      "help": "record-drive-speed <label> \u2014 the drive's read-speed cap from the -j record the cyanrip step before wrote, with this boot, the disc and the SATA link (info)"
    },
    {
      "name": "record-speed-at-exit",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "record-speed-at-exit \u2014 what the cyanrip step before, a rip with -S, said came of asking for the drive's best speed again when it finished (`.42`'s `Speed at exit:` line); a build without the line is 'not measured' (info)"
    },
    {
      "name": "compare-drive-speed",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "compare-drive-speed \u2014 where the drive's read-speed cap changed: in this run after a named step, or since the last run (fails if read under twice)"
    },
    {
      "name": "record-drive-declared",
      "min_args": 1,
      "max_args": 1,
      "takes_paths": false,
      "implemented": true,
      "help": "record-drive-declared <label> \u2014 what the drive declares in the -j record the cyanrip step before wrote: its firmware revision, features and mode pages, with its read retry count, read cache switch, spin-down and standby timers, tray lock and read speed (info)"
    },
    {
      "name": "compare-drive-declared",
      "min_args": 2,
      "max_args": 2,
      "takes_paths": false,
      "implemented": true,
      "help": "compare-drive-declared <before> <after> \u2014 what the drive declares that changed between two record-drive-declared labels, by feature and by mode page byte; `first` is this run's earliest other reading (info; fails if either was not read)"
    },
    {
      "name": "expect-installed",
      "min_args": 1,
      "max_args": 1,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-installed <shortcuts|tools|drive|drive-setup|log|diagnostics|setup|dependencies> \u2014 one fact about the installation: the menu, uninstaller and Desktop entries launch the installed app; the exported tools are there; the drive has a saved offset and cache verdict; (info) its measurements are current, and its last review; no traceback was logged; (info) the errors and warnings recorded; (info) when setup last ended, how long it took and whether it installed anything; or the last dependency check (what `open dependencies` shows) finished with each one at its minimum, Picard only reported"
    },
    {
      "name": "app-log",
      "min_args": 1,
      "max_args": null,
      "takes_paths": false,
      "implemented": true,
      "help": "app-log <text> \u2014 record every line this launch's log holds containing <text> (case-insensitive), as info; never fails, and says how much of the launch the log kept"
    },
    {
      "name": "sigterm-world",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "sigterm-world \u2014 after a cancel-rip: wait for the post-cancel rescue's last line (up to 170 s), then record whether the cancel's own SIGTERM reached the ripper in the container, from the rescue's outcome in this launch's log and the cancelled rip's log footer (info; never fails)"
    },
    {
      "name": "run-estimate",
      "min_args": 0,
      "max_args": 0,
      "takes_paths": false,
      "implemented": true,
      "help": "run-estimate \u2014 record how long the rest of this run should take: each rip from this drive's measured speed and the disc's track lengths, the other steps as measured on a filed Full acceptance run; anything unknown is named, never counted as zero (info)"
    },
    {
      "name": "tier",
      "min_args": 2,
      "max_args": null,
      "takes_paths": false,
      "implemented": true,
      "help": "tier <0-4> <label> \u2014 the steps after this belong to tier N, in a block named <label> that later steps can declare a dependency on"
    },
    {
      "name": "needs",
      "min_args": 1,
      "max_args": null,
      "takes_paths": false,
      "implemented": true,
      "help": "needs <label\u2026> \u2014 the steps after this are PREVENTED (not skipped) if any named block already failed; the record names the prerequisite"
    },
    {
      "name": "run-size",
      "min_args": 1,
      "max_args": 1,
      "takes_paths": false,
      "implemented": true,
      "help": "run-size <quick|standard|full> \u2014 the steps after this run in that size and every larger one; a smaller run DECLINES them (recorded, never dropped)"
    },
    {
      "name": "install-ripper",
      "min_args": 1,
      "max_args": 1,
      "takes_paths": false,
      "implemented": true,
      "help": "install-ripper <commit|(pin)|(under-test)|(fork-pin)> \u2014 build and install that cyanrip fork build with the step engine --install-ripper uses, then read the host export's banner back; only a build our record knows (a numbered fork release, the approved build, the build under test). (pin) is the build section A accepts"
    },
    {
      "name": "skip-if-same-build",
      "min_args": 2,
      "max_args": 2,
      "takes_paths": false,
      "implemented": true,
      "help": "skip-if-same-build <A> <B> \u2014 when A and B (as install-ripper reads them) name one build, say 'nothing to compare' (info) and mark the rest of this section N/A instead of running it"
    },
    {
      "name": "record-timing",
      "min_args": 1,
      "max_args": 1,
      "takes_paths": false,
      "implemented": true,
      "help": "record-timing <label> \u2014 record the last rip's per-track Elapsed: seconds, AccurateRip results and log-named build, under <label> (info; an untimed track or an unnamed build is an error, not determined)"
    },
    {
      "name": "compare-timings",
      "min_args": 2,
      "max_args": 4,
      "takes_paths": false,
      "implemented": true,
      "help": "compare-timings <base> <candidate> [<base2> <candidate2>] \u2014 the ratio of candidate's summed Elapsed: to base's over the same tracks; with four labels, both ratios and whether they agree within 0.05; names each timed read AccurateRip did not verify (info, a measurement; not determined when the tracks, read counts or builds do not allow it)"
    },
    {
      "name": "record-accuracy",
      "min_args": 1,
      "max_args": 2,
      "takes_paths": false,
      "implemented": true,
      "help": "record-accuracy <label> [<folder>] \u2014 record the last rip's per-track AccurateRip result (verified at confidence N, frame 450 only, mismatch, not in database, no lookup), CRC32, extraction speed and FIXUP_ATOM, the log's Cache probe: line, and the build its log names, under <label>; with <folder>, the rip is the one cyanrip log a `cyanrip ... -D <folder>` step wrote this run in the rips folder (info; a log naming no build or holding no audio track is prevented, not determined; not exactly one log is an error)"
    },
    {
      "name": "compare-accuracy",
      "min_args": 2,
      "max_args": 16,
      "takes_paths": false,
      "implemented": true,
      "help": "compare-accuracy <label> <label>\u2026 \u2014 per build and per track, right in N of M rips, with the distinct CRC32s each build read (info, a measurement; refused as not determined when a log names no build, the tracks differ, only one build is named, or AccurateRip gave no answer)"
    },
    {
      "name": "compare-conditions",
      "min_args": 3,
      "max_args": 17,
      "takes_paths": false,
      "implemented": true,
      "help": "compare-conditions <track> <label> <label>\u2026 \u2014 per condition (the label without its trailing digits: pair1 and pair2 are `pair`), right in N of M rips of that track, its CRC32s, FIXUP_ATOM and cache probe per rip (info, a measurement; refused as not determined when a log names no build, the rips came from more than one build, a rip lacks the track, only one condition is named, or AccurateRip gave no answer)"
    },
    {
      "name": "run-block",
      "min_args": 4,
      "max_args": 4,
      "takes_paths": false,
      "implemented": true,
      "help": "run-block <name> \u00d7<N> as <label> \u2014 run the built-in block <name> N times (1 to 20), the runs labelled <label>1 to <label>N; expanded when the run starts, so the estimate counts every step (xN is accepted for \u00d7N)"
    },
    {
      "name": "expect-repeats",
      "min_args": 2,
      "max_args": 5,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-repeats <label> same-crc|verified|at-least K of N \u2014 across the runs of <label>: every track's CRC32 the same, every track verified in every run, or verified in at least K of the N; a fail names the run and the track, and a run with no record is not determined"
    },
    {
      "name": "cyanrip",
      "min_args": 1,
      "max_args": null,
      "takes_paths": true,
      "implemented": true,
      "help": "cyanrip <args\u2026> \u2014 run the host-exported ripper for real, IN THE RIPS FOLDER (the output directory; an acceptance session's own rips folder), so a relative -D lands beside the app's rips; capture its exit code, exact argv, that folder and complete output. A file it is to read (--verify-log, --cover) that is not there as typed is looked for by the same name with other spaces, punctuation or case; with none, or more than one, the ripper is not run. (offset) expands to the drive's read offset, (device) to the selected drive (as -d, refused when none is selected), (lasttrack) to the loaded disc's last track number; (consumer) and (diagnostics) to the --consumer and --diagnostics words an app rip sends; (lock-tray), (read-c2) and (measure-accurate-stream) to --lock-tray, --read-c2 and --measure-accurate-stream for a build whose contract lists each (read-c2 only beside a --diagnostics record), else to nothing"
    },
    {
      "name": "cyanrip-timeout",
      "min_args": 1,
      "max_args": 2,
      "takes_paths": false,
      "implemented": true,
      "help": "cyanrip-timeout <seconds> [planned] \u2014 how long each later `cyanrip` step in this run may take before it is killed (default 300; over the rip cap of 36000 is clamped to it and said); for a scripted rip, not a probe. `planned` says the next `cyanrip` step's kill IS the test (X4): it is recorded as info, naming the ripper's own record, where an unplanned timeout is an error"
    },
    {
      "name": "expect-cyanrip",
      "min_args": 1,
      "max_args": null,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-cyanrip <text> \u2014 assert the last cyanrip output contains text"
    },
    {
      "name": "expect-exit",
      "min_args": 1,
      "max_args": 1,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-exit <code|refused> \u2014 assert the last cyanrip exit code; `refused` is the build's own code for refusing to start (1, or 64 from .25)"
    },
    {
      "name": "expect-deemphasis-pair",
      "min_args": 2,
      "max_args": 2,
      "takes_paths": false,
      "implemented": true,
      "help": "expect-deemphasis-pair <forced-folder> <disabled-folder> \u2014 read this run's cyanrip log in each -D folder (de-emphasis forced first): pass when every EAC CRC32 agrees and the integrated loudness differs by at least 0.3 LU; fail when either does not hold; blocked (not determined) when a log or value is missing or the build measures loudness before the filter or cannot be placed; a build our record lacks is placed by the fork's manifest an earlier expect-newest-pair read"
    },
    {
      "name": "rig-check",
      "min_args": 0,
      "max_args": null,
      "takes_paths": true,
      "implemented": true,
      "help": "rig-check [album-folder] \u2014 run the seam check the cyanrip fork asked for: compose a real rip's argv, read it back out of the ripper's own -j record, classify the build, and parse the album's log. Read-only. With no folder it grades the rip this script made, and FAILs when that rip left no log; in a script that made none, the newest rip on the computer"
    }
  ],
  "openable_dialogs": [
    "about",
    "dependencies",
    "diagnostics",
    "drive",
    "getting-started",
    "guide",
    "settings",
    "setup"
  ],
  "cyanrip_probe_flags": [
    "--help",
    "--version",
    "-V",
    "-h",
    "-v"
  ],
  "limits": {
    "max_script_lines": 4000,
    "max_line_characters": 4000,
    "max_wait_seconds": 600.0,
    "max_wait_for_rip_seconds": 36000,
    "max_overnight_wait_for_rip_seconds": 57600,
    "cyanrip_timeout_seconds": 300.0,
    "cyanrip_unreapable_grace_seconds": 20.0,
    "max_captured_output_characters": 32000,
    "step_interval_ms": 120,
    "max_track_range_span": 200,
    "max_cyanrip_arguments": 64,
    "max_cyanrip_argument_characters": 4000
  },
  "settable_fields": [
    {
      "field": "output_dir",
      "type": "text"
    },
    {
      "field": "track_template",
      "type": "text"
    },
    {
      "field": "track_template_unknown",
      "type": "text"
    },
    {
      "field": "metaflac_path",
      "type": "text"
    },
    {
      "field": "read_offset",
      "type": "integer"
    },
    {
      "field": "override_read_offset",
      "type": "boolean (on/off)"
    },
    {
      "field": "auto_launch_picard",
      "type": "boolean (on/off)"
    },
    {
      "field": "auto_eject_after_rip",
      "type": "boolean (on/off)"
    },
    {
      "field": "notify_on_completion",
      "type": "boolean (on/off)"
    },
    {
      "field": "drive_setup_prompted",
      "type": "boolean (on/off)"
    },
    {
      "field": "host_setup_prompted",
      "type": "boolean (on/off)"
    },
    {
      "field": "host_setup_declined",
      "type": "boolean (on/off)"
    },
    {
      "field": "appimage_integration_prompted",
      "type": "boolean (on/off)"
    },
    {
      "field": "integration_declined_path",
      "type": "text"
    },
    {
      "field": "integration_declined_version",
      "type": "text"
    },
    {
      "field": "library_dir",
      "type": "text"
    },
    {
      "field": "debug_logging",
      "type": "boolean (on/off)"
    },
    {
      "field": "cover_art",
      "type": "text"
    },
    {
      "field": "save_additional_art",
      "type": "boolean (on/off)"
    },
    {
      "field": "cover_art_max_px",
      "type": "integer"
    },
    {
      "field": "fetch_lyrics",
      "type": "boolean (on/off)"
    },
    {
      "field": "rip_on_insert",
      "type": "boolean (on/off)"
    },
    {
      "field": "max_retries",
      "type": "integer"
    },
    {
      "field": "force_overread",
      "type": "boolean (on/off)"
    },
    {
      "field": "prefer_disc_isrc",
      "type": "boolean (on/off)"
    },
    {
      "field": "secure_rerip_matches",
      "type": "integer"
    },
    {
      "field": "secure_rerip_dynamic",
      "type": "boolean (on/off)"
    },
    {
      "field": "rerip_offset_variant",
      "type": "boolean (on/off)"
    },
    {
      "field": "second_read_without_accuraterip",
      "type": "boolean (on/off)"
    },
    {
      "field": "read_speed_mode",
      "type": "text"
    },
    {
      "field": "read_speed",
      "type": "integer"
    },
    {
      "field": "ctdb_verify_after_rip",
      "type": "boolean (on/off)"
    },
    {
      "field": "ctdb_repair_after_rip",
      "type": "boolean (on/off)"
    },
    {
      "field": "ctdb_submit_after_rip",
      "type": "boolean (on/off)"
    },
    {
      "field": "verify_flac_after_rip",
      "type": "boolean (on/off)"
    },
    {
      "field": "write_eac_log_after_rip",
      "type": "boolean (on/off)"
    },
    {
      "field": "disc_image",
      "type": "text"
    },
    {
      "field": "deemphasised_copy",
      "type": "boolean (on/off)"
    },
    {
      "field": "hdcd_check_after_rip",
      "type": "boolean (on/off)"
    },
    {
      "field": "output_format",
      "type": "text"
    },
    {
      "field": "mp3_vbr_quality",
      "type": "integer"
    },
    {
      "field": "extra_output_formats",
      "type": "text"
    },
    {
      "field": "opus_bitrate_kbps",
      "type": "integer"
    },
    {
      "field": "vorbis_quality",
      "type": "integer"
    },
    {
      "field": "aac_bitrate_kbps",
      "type": "integer"
    },
    {
      "field": "m3u_playlist",
      "type": "boolean (on/off)"
    },
    {
      "field": "rip_goal",
      "type": "text"
    },
    {
      "field": "update_channel",
      "type": "text"
    },
    {
      "field": "ripper_channel",
      "type": "text"
    },
    {
      "field": "test_script_path",
      "type": "text"
    },
    {
      "field": "test_script_autorun",
      "type": "boolean (on/off)"
    },
    {
      "field": "schema_version",
      "type": "integer"
    }
  ],
  "outcomes": [
    "PASS",
    "FAIL",
    "ERROR",
    "BLOCKED",
    "SKIPPED"
  ]
}
```

*Last updated for Platterpus v0.7.144.*
