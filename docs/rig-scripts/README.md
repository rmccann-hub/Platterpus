# Rig scripts — how to run a hardware session without babysitting it

Scripts here drive the **real** GUI: the same slots a click reaches, the same
argv the app builds, the same ripper binary. There is no simulation layer, which
is deliberate — a harness that is safer or simpler than the product makes the
product's gap invisible.

> **Read this first (v0.6.32).** The full acceptance run is now
> **Tools → Run tests…** inside the app (directly under
> **Tools** on v0.6.61 and earlier), and that is the route to use. It makes the
> session folder, holds off sleep, runs the batch, releases the lock and packs
> one `.tar.gz` into the one folder of files to send,
> `~/Downloads/output-platterpus/bundles/` (`paths.SEND_DIR`; it was
> `~/platterpus-rig/bundles/` until TASKS R442, 2026-12-26) — then names it, with a button that opens the folder. **There is nothing to download and no second command in the morning.**
> Every pre-built test, with what it is for and when to run it, is listed in the
> app's User Guide under *What each test is for*, generated from
> `uiscript/prebuilt.py`; this page covers the scripts that need more than a line.
>
> Check the ripper first. **Settings → Change cyanrip build…** opens with the
> build the run needs already selected (`fork_source.pin_the_rig_should_install`):
> press **Install**. Through **Help → Check for updates…** instead, *which*
> offer to take depends on whether a handshake round is open, which is the thing
> this note got backwards until v0.6.35.
>
> * **No round open.** Take the offer only if it is a plain one-click install.
> * **A round IS open** (Help → About Platterpus shows a *Build under test* line while
>   one is; the round's lap 1 names any trial build). Section A asserts the
>   installed build is the **build under test**, and a build under test is by
>   definition one no closed round has approved — so its offer is the *warned*
>   one, **"Install it anyway"**, with the consequence stated and *Not now* as
>   the default button. Take it. Declining it is what makes section A's
>   `abort-if-failed` stop the run four seconds into a run of many hours.
>
> The old wording said to refuse exactly the offer the run requires. It was true
> when written — between rounds the approved build and the build under test are
> the same commit — and it stopped being true the moment a round opened, which is
> the only time anybody reads it. `platterpus --doctor` names the installed build
> if you want to check without opening the menu.
>
> **The `.txt` scripts moved into the package** (`src/platterpus/rig_scripts/`)
> so the app ships them; an AppImage user used to have no copy of the acceptance
> test at all. **`--run-script` finds them there with nothing downloaded** —
> `--run-script fullacceptance` or `--run-script securereread` just works. The
> packaged copy is the **last** place it looks, after the folder you named,
> `~/Downloads`, `~/Desktop` and the current folder, so a newer script you
> downloaded still wins over the one baked into your build. The app log always
> says which copy ran, and when yours wins over a packaged one of the same name
> it says whether the two differ.
>
> **The overnight and morning shell wrappers are retired.** The former
> `platterpusovernight.sh` and `platterpusmorning.sh` did, from a terminal, what
> Tools → Run tests… now does inside the app — hold sleep off, run the
> batch, gather every rip folder into one file. Two routes to one bundle is two
> answers to *"which file do I upload"*, so the app's route is the only one. A
> build older than v0.6.32 has no menu item; both files are still in the source
> tree of every release up to v0.6.61.

## Before a Full acceptance run: `quickcheck.txt`

**About five minutes on the reference disc, one track.** Run it before a Full
acceptance run, so a wrong ripper, a drive with no offset, an unreachable
MusicBrainz or a rip that no longer comes out right costs five minutes instead
of a night (TASKS R22).

```sh
./platterpus-x86_64.AppImage --run-script quickcheck
```

It checks the installed ripper exactly as the Full acceptance run's section A does (and
stops on the same two failures), sets the drive's offset, rescans and picks the
release, then rips **track 2 only** (3:01 on the reference disc, neither edge of
it) on the shipped Fast Verified settings with overread off, and grades it with
the acceptance run's own verbs: completion, the post-rip checks, `-l` sent and
`-O` not (read from the argv as spawned), the self-audit, AccurateRip, CTDB
`partial` (one track is not a disc, so CTDB must decline), tags, cover art and
`rig-check`. The run's own bundle is the one file to send. Its length is held
by `tests/test_rig_scripts.py`, which costs the rip with the app's own
estimator over the reference disc's committed track lengths: about a minute for
the rip at the drive's speed since the fork's `.26` (it was 3m20s before), and the 1800 s wait covers the worst case of every re-read up to the
retry ceiling (about 19 minutes). A pass means *worth starting the Full acceptance run*,
never *the Full acceptance run passed*.

## A disc MusicBrainz does not know: `unknowndiscacceptance.txt`

**About 15 minutes, and it needs a different disc.** `fullacceptance.txt` stops
at its section E when the disc is not identified, on purpose, so the
unknown-album path never ran in an acceptance run. This second script takes it
(ruled 2026-10-05, `PLANNING.md` KDD-41 C4); since TASKS R277 the Full acceptance
run also takes it, when one of your other discs is one MusicBrainz does not know
(Z11 to Z13). Use a disc MusicBrainz does not
know with at least two tracks: a CD-R you burned from your own recordings is the
reliable choice. **Tools → Run tests…**, choosing *Unknown-disc acceptance*,
runs it with the same session folder, sleep lock, settings restore and one file
to send as the Full acceptance run; `--run-script unknowndiscacceptance` reaches the same
file.

It starts from the Full acceptance run's baseline (held identical by
`tests/test_unknown_disc_acceptance.py`), checks the ripper and the offset,
rescans and accepts *Rip as unknown album* with Picard unticked, asserts the
disc was **not** identified (`expect-unidentified`), rips two tracks, and grades
them: completion, the post-rip checks, the self-audit, AccurateRip, CTDB, the
placeholder tags, no cover art (there is no release to fetch it from), and the
report recording the unknown-album path (`expect-unknown-record`). On a disc
MusicBrainz knows, section E stops the run in its first minutes and says why.

## The T1-only path: `securereread.txt`

**T1 alone, about two hours on the rig's reference disc (3 to 3½ hours on builds before the fork's `.26`) — measured, not estimated.** This said *"about 2–2.5 hours"* until v0.6.37, and the script under it budgeted three hours for the wait. Both came from the same wrong model: a whole-disc pass on this rig is 50–70 minutes *without* the secure re-read, and uniform `-Z 2` reads every track at least twice. The 2026-09-03 run measured **3h05m** and **3h07m** for the two whole-disc uniform re-reads it did, and the section that allowed 10800s timed out at 10800.1s with a track still re-reading. Since the fork's `.26` (round 36) the same drive reads about three times as fast: the same uniform re-read took 1 h 57 min in the Full acceptance run of 2026-12-23, and Run tests lists this test as about 35 min to 2 h at the test rig's speed. Use this rather than the full file when the only
thing outstanding is the whole-disc uniform secure re-read.

```sh
~/Applications/platterpus-x86_64.AppImage --run-script securereread.txt
```

The 2026-08-24 acceptance run passed 209 of 212 steps and lost only its last
section — a complete 14-of-14 rip, `-T unicode` confirmed on disk, all three
derived formats, cancel and recovery all passed. Re-running the whole file would
spend six hours re-confirming those. This file rips every track in uniform mode
and runs the one `rig-check` that reads the counters.

**What a pass looks like:** `rig-check`'s `parser/paranoia` row reporting
`secure re-read genuinely exercised: YES`. A run reporting `no` is a valid result
about the disc, not a pass — it means the disc converged on the first read and
the test did not get to measure anything.

## Track 3 after track 2: `track3abba.txt`

**About 12 to 40 minutes at the test rig's speed, by the app's own
estimate; twelve rips of track 3 of the reference disc.** In the owner's Full acceptance runs, track 3 read wrong
whenever it was ripped straight after track 2 and right when ripped alone
(TASKS R123). This script varies one thing at a time, as the fork's round 37
lap 7 S11 asks: tracks 2 and 3 together against track 3 alone, four of each in
ABBA order; then `-S 4` on the pair; then `-P 0` on the pair. Every rip sends
`--cache-probe`, so each carries the cache model it read under.

```sh
./platterpus-x86_64.AppImage --run-script track3abba
```

Each rip goes straight through cyanrip (an app rip cannot send `--cache-probe` or
`-P 0`) into its own `t3<label>` folder in the rips folder. `record-accuracy
<label> <folder>` reads that rip's log, and `compare-conditions 3 …` prints, per
condition, right in N of M with the CRC32s, FIXUP_ATOM and cache probe of each
rip. All of it is `info`, a measurement for the fork, not a pass or a fail. The
run's own bundle is the one file to send: its transcript holds every result.

## Drive mode and session: `drivemode.txt`

**About 8 to 27 minutes at the test rig's speed, as Run tests works it
out; twelve rips: track 5 and track 3 alone, alternating, three early and three late
in the session.** Round 38's research found two candidate causes for tracks 3 and 5
of the reference disc reading differently between sessions on one drive: the
drive's PureRead mode (set only by Pioneer's Windows or Mac utility; "Standard"
interpolates silently over a frame it cannot correct) and the session itself
(whether the disc was just put in, whether it was cleaned, how warm the drive
is). The owner runs the same file under each condition and says, with each
bundle, the PureRead mode, whether the disc was just inserted, and whether it was
cleaned. `compare-conditions` prints early against late per track. Its first rip
adds `--read-vendor-settings` (the fork's `.30`, `cyanrip@5cc1c6b3`; the owner's
word of 2026-11-05, *"Yes do this"*, TASKS R137), so that rip's diagnostics record carries
the drive's own PureRead answer, read-only, under `drive_declared.vendor_settings`;
an earlier build refuses the option and only that rip fails. It is *Drive mode* in
**Tools → Run tests…**, and ships in the app, so there is nothing to download:

```sh
~/Applications/platterpus-x86_64.AppImage --run-script drivemode
```

Like every rig run it is **unattended**: it never stops to ask for anything, and
the disc is touched only between runs (the owner, 2026-11-04). A Full acceptance
run follows the same rule; a cleaned-disc comparison is two runs, one with the disc
left in and one after it is taken out and cleaned, never a prompt mid-run. The
findings it serves: `docs/eac-parity.md` Part G.

## Drive speed: `drivespeed.txt`

**About 14 to 48 minutes at the test rig's speed, as Run tests works it out;
eighteen rips.** Track 3 of the reference disc reads
right in some sessions and wrong in others, and the drive picks its own read speed
(Pioneer's default *Quiet Mode*: slow after insertion, then "depending on the
situation"). This file takes the choice away: track 3 three times at the drive's
own speed, at `-S 4` and at `-S 24`, track 5 twice unset, three times at `-S 4` (the fork asked for track 5 at a forced lower speed) and once at `-S 24`, then track 3 once at `-S 48` (above the drive's declared 40x) and once more unset, and last track 5 with up to twelve reads in one rip (`-Z 4 -r 12`, the fork's round 38 lap 8 S11).
Whether this drive honours `-S` is itself a result: since upstream `0be45a36`
(2026-10-10) cyanrip tries it, and since round 37 it reads on at the drive's own speed
when the drive refuses (`docs/dependency-contracts.md`). On the BDR-209D no set speed
took effect in round 38's drive test (our round 38 lap 17 S5). Its first rip asks the drive for its settings as
`drivemode.txt`'s does (`--read-vendor-settings`, read-only, `.30` or later), so
each run's record carries the drive's own PureRead answer. It is *Drive speed* in
**Tools → Run tests…**, and ships in the app:

```sh
~/Applications/platterpus-x86_64.AppImage --run-script drivespeed
```

Unattended, like every rig run. The findings it serves: `docs/eac-parity.md`
Part G.2.

## Any drive, any disc: `anydrive.txt`

**For a drive that is not the test rig's** (TASKS R137, part 2). Every test above
reads the reference disc by name, and Drive mode and Drive speed read its tracks 3
and 5. *Any drive*, in **Tools → Run tests…**, asks for any disc MusicBrainz and
AccurateRip know, and the drive set up once. With nobody there it reads what the
drive declares (the Full acceptance run's U, U3 and U2), checks its offset with
cyanrip's own finder, measures its cache and whether it reads slower when asked (the
Drive setup check), reads track 1
with no speed set, at 4x, at 24x and with none again (a drive that refuses a set
speed is a finding, not a fault), and rips the whole disc three times: every track
verified in every rip, each CRC the same in all three. Run tests gives its length for
your drive (about two to five hours at the rig's recorded speed). It is generated from
its blocks (`uiscript/blocks.py`, `ANY_DRIVE_ORDER`); edit those, never the file. Not
evidence: its test bundle is the report on one drive.

## A round's short test, `round48short.txt`

**`round48short.txt`, in this folder, tested only what round 48 still needed** (the owner,
2026-12-28: *"can we just test what we need and anything else common to be sure?"*). It was
run that day, in 21 minutes, and showed both things it was made for (evidence `2e065e04`,
`docs/handshake/artifactsround48short1228`). It is
here and not in the app's list because it is about one build of cyanrip and is of no use
after its round. Run it from **Tools → Run tests… → Script file**. What it covers, what it
leaves out and why is at its top; what came of it is on [`docs/rig-session.md`](../rig-session.md). Its
steps are copied from the app's own blocks, and
`tests/test_rig_scripts.py::test_every_script_file_we_send_is_one_the_app_can_run` checks
every script in this folder as the app checks a file that you choose.

## Round 38's drive test, and `drivetest.sh`

**Round 38's procedure, run 2026-11-09 and 2026-11-10, is kept as it was run in
[`docs/archive/rig-session-5cc1c6b.md`](../archive/rig-session-5cc1c6b.md)**; the
current sheet is [`docs/rig-session.md`](../rig-session.md), the one rig sheet,
rewritten in place when a round asks for a run. Round 38's test ran `drivemode.txt`
and `drivespeed.txt` above, in four phases on Bazzite and Windows 11, and its sheet
says for each step what it measured and what it could not verify.

**`drivetest.sh`, in this folder, runs every terminal step of it** (the owner,
2026-11-05, asking for *"a couple things instead of 15 steps where i am copy and
pasting"*): `bash drivetest.sh` for phases 1 and 2, `bash drivetest.sh perfect` after
Windows sets PureRead to Perfect, `bash drivetest.sh restored` after it is put back,
`bash drivetest.sh probe` (round 39's G4, with Platterpus closed: one disc read timed, two reads 2.4 s apart, and the C2 probe, ported from the fork's runner: a control at LBA 5000 and, since 2026-11-12, every whole second the wrong samples sit in, track 3's seconds 244, 251 and 252 and track 5's second 144, since 2026-11-16 track 3's second 245, where round 40's rip placed a misread too (the fork's round 41 lap 1 S19), and since 2026-11-23 track 3's second 240 and track 1's second 162 (the fork's round 42 lap 1 S32, G2), each read as three 26-frame windows from its first frame so the read offset's 1.13 frames stay inside, three reads a window after a cache flush; the summary gives one line a window with each flagged frame's disc LBA, and how long the 67 reads took), `bash drivetest.sh records` (every ripper `--diagnostics` record in the rips folder since 2026-11-09, in one upload, with no drive access: the fork's round 39 lap 1 S10; every other upload now carries the records written since its test began too), `bash drivetest.sh status` to see what is done. Raw reads keep only the bytes asked for (the sub-channel, the C2 pointers); each frame's audio is dropped before anything is uploaded (Critical rule #8). It keeps everything in `~/Downloads/output-platterpus/tests/drivetest<round>/` (`drivetest42` from 2026-11-23, when its defaults moved to round 42 and `.35`; under `~/platterpus-rig/` until 2026-12-26, TASKS R442) (and itself beside it, as `drivetest.sh`), the one folder the app keeps test runs in, and moves anything the earlier pastes left loose in the home folder into it, deleting nothing. It stops once (the disc wipe), resumes
from where it stopped, keeps the machine awake, retries a run only when it stopped
before its first rip, packs logs and never audio (the same `AUDIO_EXTS` list as
`platterpuscollect.sh`, and it lists the upload to prove it), and names one file to
upload each time. It does not replace a `.txt` script: it runs `drivemode` and
`drivespeed` through `--run-script` and does the shell-only steps (the drive readings,
the track 9 reads, packing) a script verb cannot, because they happen outside a rip and
between app launches.

## Is Platterpus open? One rule for every script

A script that needs the drive to itself has to know whether a window is open. Copy
`platterpus_pids()` from `drivetest.sh` and ask that; it prints one number for each open
copy, and nothing when there is none (TASKS R198). **Do not search for the AppImage's
name.** The program does not carry it: an AppImage starts its own Python, so the window is
`/tmp/.mount_platteXXXXXX/opt/python3.14/bin/python3.14 -m platterpus`, however it was
opened. On 2026-11-24 the round 42 wrapper searched for `platterpus.*AppImage`, found
nothing, and began a run of many hours beside a window left open since the evening before.
`tests/test_rig_scripts_find_the_app.py` runs the rule over lists of processes read from
an AppImage started from a terminal, by a script, after an update, without FUSE and under
another name, and refuses a script here that asks in any other way.

## Which collector gathers what

Four things can pack a session into a file, and **only the first two gather every
rip**. Worth stating because the others look as if they do. Those two write
their file to the one folder of files to send,
`~/Downloads/output-platterpus/bundles/`.

| collector | app log | script transcript + screenshots | the run's rip folders |
|---|---|---|---|
| **Tools → Run tests…** (the one test bundle) | ✅ | ✅ | ✅ **every rip the session made** (capped at 400; any dropped are counted in the bundle) |
| a `--run-script` run's own bundle (*"SEND THIS ONE FILE"*) | ✅ | ✅ | from 0.7.121, **every folder a scripted `cyanrip … -D` wrote** (`scriptrips/<folder>`, capped at 64, any dropped named), and from 0.7.131 the album folders of the app's own rips too (TASKS R197); before 0.7.121, ❌ |
| `--rig-session` | ✅ | ❌ | the **newest** `.platterpus.json` only |
| `platterpuscollect.sh` | ✅ | partial | **newest rip only** |

The acceptance run performs several rips. "The newest" is whichever ran last —
**not** the whole-disc uniform secure re-read from its section N, which is
the artifact round 14 closed on and the one a round asks for again. Collecting the
newest loses the night, and loses it *silently*: the bundle arrives looking
complete. So run the full acceptance test from the menu. For a script that makes
**one** rip (`securereread.txt`), `--rig-session` afterwards is enough, because the
newest rip is the only one.

No collector copies audio (Critical rule #8): each admits files by a text-suffix
allowlist, and the shell collector also sweeps its staging folder for audio before
it packs.

## The normal path: rip by hand, then run one command

**This is what almost everyone should do**, and it needs no script and no
editing:

```sh
# 1. Rip the disc normally, in the GUI. Nothing special.
# 2. Leave the disc in the drive.
# 3. Run this. No arguments.
./platterpus-x86_64.AppImage --rig-session
```

That one command does everything mechanical: app and ripper versions, `--doctor`,
the ripper's own diagnostics record (which a rip never sends), pre-gap
screening, a clean clone of the fork, handshake status, preflight — **then it finds
the rip you just made**, audits it, runs the cyanrip seam check, collects its text
artifacts, and packs the lot into a single `.tar.gz` to send.

It used to run their `-x` cache probe too. **It no longer does** (2026-08-19): `-x`
measures the cache and then rips the whole disc, so in a command you run *after* a
rig pass it spent five minutes re-reading the disc and left the drive held for
everything after it. The step announces itself as a recorded omission rather than
going quiet — a silent skip and a passed check look identical in a summary. See the
corrections further down.

Nothing is named and nothing is typed. The output directory defaults to a
timestamped one under `$HOME`, so re-running never overwrites the previous
session; the rip is **discovered** rather than named, because a folder you have to
type is a folder you can mistype — and auditing the *wrong* album still produces a
clean-looking report.

**No audio is ever copied.** The bundle carries logs, cue sheets and JSON reports
only. The CRCs inside them prove bit-perfection without the audio, and Critical
rule #8 forbids the rest.

If no rip is found, it says so and marks the step as not-a-pass rather than going
quiet — a silent skip and a clean audit look identical in a summary.

## The scripted path, for when the rip itself should be automated

Scripts in this folder drive the **real** GUI: the same slots a click reaches, the
same argv the app builds, the same ripper binary. There is no simulation layer,
which is deliberate — a harness that is safer or simpler than the product makes
the product's gap invisible.

Reach for this when you want a rip run **the same way twice** — a permutation
sweep, a cancel-path test, a re-rip of specific tracks — not for an ordinary
session. It needs a display (the window is real and on screen) and it needs the
two lines below edited for your disc.

## Running `police-rerip.txt`

```sh
# Put the disc in. Wait for the drive to settle. Confirm Platterpus identified
# the album — that part is still yours.
./platterpus-x86_64.AppImage --run-script police-rerip.txt
```

or, in a running window: **Tools → Run tests…** → **Script file**, choose this file, then **Run** (it is not in the pre-built list: TASKS R188 left it off, as a record of round 7).

> **⚠ It is the round-7 script, unchanged since.** Its section 0 expects the build
> `platterpus-fork-gddf7ac3` (`0.9.4-rc1+platterpus.5`), so on any current build those
> two steps record FAIL and the batch carries on; and its step 1a sends
> `cyanrip --cache-probe -N` **without `-I`**, which on a real drive measures and then
> rips the whole disc (2026-08-19, the table at the end of this file). Read it as the
> worked example of the two lines below, and check those steps before running it.

The window is real and on screen while it runs — the script drives it. This is
"no person needed", not "no display needed".

**Change these two lines for a different disc**, and do not delete either:

```
expect-tracks 14                                   # the disc's real track count
album Synchronicity (rig ddf7ac3 pass 1)           # a distinct folder per pass
```

`expect-tracks` is the floor. Without it a rip that identified nothing reports
success exactly like a real one. The `album` line is what stops pass 2 landing
on top of pass 1 — a session that overwrites its own evidence has destroyed the
thing it was run to produce.

## Running `rigcancelandoverread.txt` — the `[NOT PROVEN]` drive-open item

**This one needs no editing at all**, which is the difference from
`police-rerip.txt` above. Any ordinary audio CD; everything disc-specific is
discovered or expressed as "the first few tracks".

```sh
./platterpus-x86_64.AppImage --run-script rigcancelandoverread.txt
```

It exists because the v0.6.x line ships a claim it cannot make, and no amount of suite
can settle it:

1. **The drive-open fix** — cancelling must release the reader.

There used to be a second item: the fork's `-x` cache probe, which had never run on any
drive. It has now, so it is no longer an open claim — and what it turned out to *do*
makes it an obstacle to item 1 rather than a companion to it. See the two corrections
below.

> **⚠ Corrected 2026-08-18. This list said "`-x` (force overread) has never run
> on a real drive", which conflated two different flags — and did so *one screen
> above the table in this same file that separates them*.** Overread is **`-O`**,
> it **has** run on the BDR-209D (2026-07-22), and it **hung the drive for ~23
> minutes**: 13 of 14 tracks ripped perfectly, then the last track's lead-out
> froze the progress bar near 100 %. So the script must **not** turn overread on
> for this drive — doing so re-triggers a known hang under a claim that is false.
>
> The thing that was genuinely unproven is `-x`, the fork's cache probe, which the
> old script did not test at all. This is exactly the hazard the table below
> warns about, reached by reading this file's own opening.

> **⚠ Corrected again 2026-08-19, and this one corrects the correction above.** The
> 2026-08-18 note closed by saying the cache probe "costs seconds". **Measured
> false.** On the BDR-209D `cyanrip -x -N -s 0` printed
> `Cache probe: 32 sectors, 73.5 KiB, uncached read 362.6 ms` — the first data point
> in existence, and a good one — **and then went on to rip the entire disc**, ETA
> 1h 3m. The script verb killed it at 300 s and the child could not be reaped
> (`exit: null`), so the drive stayed held for the two rips that follow. That is the
> most likely reason that pass's evidence came back unusable.
>
> The `-x` step is therefore **removed from the script** until the fork ships a build
> whose `-x` exits after measuring; the measurement itself is recorded in the
> script's section C so it travels in every transcript. Note what happened here: the
> 2026-08-18 correction was right about `-O` vs `-x` and *guessed* about the cost,
> and the guess is the half that cost a session. `CLAUDE.md`: **did a correction get
> less scrutiny than a claim?** This is its second instance in two weeks
> (`docs/testing.md` §5.aq).

**The cancel test's proof is the rip *after* it, not the cancel.** A cancel is
easy to appear to fix: the button greys out, the status says cancelled, and the
drive is still held by a reader nobody can see. A snapshot taken straight after
cannot tell those apart, so section E starts a second rip; only a released
device allows one.

**That proof only works from v0.6.16 on.** Before it, a cancel left the 5-second
force-stop rescue armed even when the reader had already stopped, so the drive
was ejected moments after every *successful* cancel — which made section E
unanswerable in both directions: an empty tray reads as a failure that is not
real, and a reader freed by the rescue reads as a success the cancel did not
earn. On an older build, section E proves nothing.

Section F no longer restores `force_overread`, because the script never turns it
on; the assertion is kept as a **guard** — if overread is on when the script
ends, something else set it, and that matters before the next disc.

Dialog sizing is **screenshots, not assertions** — clipping is a fact about the
operator's real font size and DPI, and nothing in the script can see it.

About 9 to 29 minutes at the test rig's speed, as Run tests works it out. It rips a
handful of tracks twice, never the whole disc.
(It was 25–40 while section C ran the cache probe; dropping that step is where
the difference went.)

**Three things it could not assert when it was written**, named in the script itself
rather than left as silence. Two have a verb now: that a rip *succeeded*
(`expect-rip-complete`, which its section E uses; `wait-for-rip` only waits for the
worker to vanish) and *what argv* the rip sent (`expect-rip-argv`; the witness is the
`Invoked as:` line in the album's own cyanrip log). The third is *which album*
`rig-check` examined: bare `rig-check` auto-discovers and exits 0 when its log checks
skip, so name the album folder, or read the album in its output.

## Reading the result

The transcript is the evidence, not the screen. Every step records `PASS`,
`FAIL`, `ERROR`, `BLOCKED` or `SKIPPED`, with the exit code, the exact argv and
the complete output for anything that ran the ripper. A failing step does **not**
stop the batch — only `abort` does — so read to the end rather than watching.

Artifacts land in `~/Downloads/output-platterpus/tests/scriptrun<timestamp>/`.

## What the script surface can and cannot reach

Open `Tools → Run tests… → Edit script…`, press **Commands**, and read the built-in reference — it is rendered
from the vocabulary table itself, so it cannot drift from what actually works.

**Reaches:** the disc pipeline (`rescan`), album metadata (`album`,
`album-artist`), per-track selection (`select-tracks`, which is cyanrip's `-l`),
every Settings field by its `config.toml` name (`set`, `expect`,
`expect-contains` — validated by the same validator the dialog uses, so a script
cannot persist a value the dialog would refuse), the rip itself (`rip`,
`wait-for-rip`, `cancel-rip`), assertions (`expect-tracks`, `expect-dialog`),
evidence (`screenshot`, `snapshot`), dialogs (`open`, `ok`, `cancel`),
**cyanrip itself as a real passthrough** (`cyanrip <args…>`, `expect-cyanrip`,
`expect-exit`), and the **cyanrip seam check** (`rig-check [album-folder]`).

A new testing capability is a **verb here**, not a new command-line flag — that
is a written rule now (`CLAUDE.md`, Code conventions) with a ratchet test behind
it (`tests/test_script_surface_is_the_default.py`). A flag is justified only when
a verb cannot serve: the app has no window yet (`--doctor`), a caller in another
repository must invoke it (`--rig-check`, which the cyanrip fork's own script
calls), or it is how a script run is *started* (`--run-script`). When both are
warranted they are two thin callers of one function, never two implementations.

**Does not reach, on purpose:** ejecting, deleting, uninstalling, installing a
dependency, launching an external app. The failure mode of an unattended
destructive action is unbounded, and all of those are reachable from a GUI a
person is driving. A script that needs one of them is a script that needs a
person. The argued exceptions since are `install-ripper`, for the builds our record
knows, and the drive tests' tray steps (`cycle-tray`, `swap-disc`,
`eject-while-ripping`); `uiscript/verbs.py` gives each its reason.

**`expect-status` now reaches, and the gap it used to be is worth recording.**
It was unimplemented on the argument that there is no single status widget — the
rip-progress pane has one, the disc panel another — so any implementation would
pick one surface and *silently* mean only that. The objection was about the
silence, not the ambiguity: it now reads `RipProgress.current_status()` (the
label under the Overall bar, and the same accessor the desktop notification
reads) and names that surface in its help text and in every failure message.

What forced it: the full-acceptance script *used* the verb, because the generated
reference lists it, and got an ERROR back at **step 179 of 288, 1h 49m in**. Two
things came out of that. The verb is implemented; and the pre-run `_preflight`
now names any step whose verb has no handler, alongside the `cyanrip` steps it
already checked — so a batch says what cannot run before it spends a disc pass
finding out. `expect-status Finished` was also simply *wrong*: the line reads
`Done — all N tracks ripped cleanly, …`, so the assertion would have failed even
implemented. Assert against the artifact, not against a remembered wording.

### The cyanrip passthrough is real, and it is still guarded

`cyanrip <args…>` runs the host-exported binary through
`adapters.rip_backend.run_capture` — the same seam the application's own probes
use, so a script exercises the real path rather than a parallel one that could
drift from it. It inherits that seam's killable child, bounded timeout and
diagnostics-on-failure.

It is **not** unguarded. A scripted argv bypasses the chokepoint every
application-built rip argv passes, so `sanitise_cyanrip_args` re-establishes it
by *delegating* to that same chokepoint: a rip invocation missing `-N` is
refused. Probe flags (`--version`, `-V`, `-v`, `--help`, `-h`) are exempt because they
never reach the metadata path; `-x` and `-j` are not, since either can go on to rip.
Without `-N`, cyanrip runs its own MusicBrainz
lookup and can block on an interactive prompt with no terminal attached — an
unattended batch would hang forever, which is the exact failure the whole
feature exists to prevent.

Arguments carrying a control character or line break are refused too. That is not injection — we
never use a shell — it is **log forgery**: cyanrip writes its argv into an
archival log, and a newline could fabricate a line in a document whose whole
purpose is being trustworthy evidence.

## ⚠ `-x` is the cache probe. `-O` is overread. Do not confuse them.

| flag | what it does | note |
|---|---|---|
| `-x` / `--cache-probe` | measures the drive's readback cache; **alone it then rips the whole disc** — measured 2026-08-19, ETA 1h 3m, unreapable when killed. With `-I` it is probe-only and writes no audio: the Full acceptance run's section P sends `-N --cache-probe -I` | fork-only, from round 7 lap 1 |
| `-O` | overread into lead-in/lead-out | **confirmed to hang the BDR-209D for ~23 minutes** on builds before `.24`; `.24` and every later build bound it (`fork_source.BUILD_TAGS_BOUNDING_OVERREAD`, read from each build's source), and only the over-read probe sends it (`overreadprobe.txt`, whose read the Full acceptance run and *Short checks* run too), after `expect-ripper-bounds-overread`, under the verb's fixed 300 s limit |
| `-x` / `--force-overread` | overread | **the ripper used before cyanrip only** — never cyanrip |

Older revisions of `docs/dependency-contracts.md` said `-x` did not exist in
cyanrip. That was true when measured (2026-07-21, against 0.9.3.1 and upstream
master) and went stale two weeks later when the fork added it. The doc now
carries the correction; this table is here because the confusion is a hardware
hazard rather than a documentation nit.

**`-x` executed on a real drive for the first time on 2026-08-19** (BDR-209D, fork
`platterpus-fork-gddf7ac3`), having never run on any drive by anyone before that. The
measurement: `Cache probe: 32 sectors, 73.5 KiB, uncached read 362.6 ms`. It required
`-s 0` — without an offset cyanrip refuses to open the drive and exits 1 in two
seconds, which wasted the probe's first two attempts.

**And then it ripped the disc**, which is the finding that matters and the reason the
step left `rigcancelandoverread.txt`. It came back in the Full acceptance run as section P in its
probe-only form, `-x -I`, which writes no audio. The absurd-number case the old wording braced
for turned out to be an absurd *behaviour* instead; that it was a finding rather than a
disappointment is still true. What we still do not know, said out loud so nobody reads
the silence as a pass: whether 32 sectors is this drive's real cache, and which of the
`Cache probe:` states a different drive would report.

*Last updated for Platterpus v0.7.143.*
