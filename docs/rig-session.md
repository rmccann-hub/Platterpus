# Rig session — the current sheet

> **Which builds this run is for is not written here.** The Platterpus release, the
> cyanrip build it installs by default and the build a handshake round is testing all
> move with each release, so they are read where the code states them:
> **Help → About Platterpus** (its *Ripper* section names the approved build and any
> *Build under test*), `src/platterpus/deps/fork_source.py`, and the generated map in
> [`DEPENDENCIES.md`](../DEPENDENCIES.md#the-full-map-machine-readable-bomcdxjson). What
> the open round asks a run to show is in its laps under
> [`docs/handshake/`](handshake/).
>
> **Drive:** Pioneer BDR-209D 1.51, read offset +667.

**This is the one rig sheet.** It is rewritten in place when the procedure changes,
never joined by a sibling. Superseded originals are in [`docs/archive/`](archive/) with
their audit trail intact.

---

## What the next session is for

**The short test is done, and it answered both of its questions** (the owner ran it on
2026-12-28, in 21 minutes; `docs/rig-scripts/round48short.txt`,
[about it](rig-scripts/README.md#a-rounds-short-test-round48shorttxt)). A gap that a
search left two sectors undecided in was read again raw and decided, and a rip whose tray
the drive's own button opened ended at that read, with cyanrip saying why. Its reading is
the README of `docs/handshake/artifactsround48short1228` on the `evidence` branch, at
`2e065e04`. One part of it was not run, a checked rip on the first disc after the button:
our request did not say to keep that disc in, and now does (TASKS R470).

- **It is not the Full acceptance run**, and it counts toward no version: 0.8.1 still
  needs the whole one.
- **It and the one-disc run of 2026-12-27 are the runs round 48 closes on**, both sides
  agreed (the fork's lap 7 S4, and our lap 8). No run of `.41` is left to do.

**Next, as soon as the fork's `.42` and our 0.7.144 are both out: the short test** (TASKS
R523). Put in any audio CD of 4 tracks or more that MusicBrainz knows, open **Tools →
Run tests…**, choose **New release, short test** and press **Run**. Stay for the first five
minutes: it asks you to press the drive's own eject button once. Then it runs alone, about a
quarter of an hour in all, and opens and closes the tray by itself once. Send the one file
it names. What it is for: whether the finished tracks of a rip outlive a *Force stop*, and
whether the drive reads slower when asked. It counts toward no version.

**The next whole Full acceptance run comes once, at the end** (the owner, 2026-12-28): when
everything either side can build is in and released, the work on speed first, however many
releases that takes. Its pair is the fork's build after `.42` and the release of ours that
reads it; this sheet will name both. The three things below hold for that run too.

**Round 48's Full acceptance run, as the round was opened; it was not needed.** Round 48 opened on
2026-12-27 and reviews the fork's `.41` (`cyanrip@178ed48`). It closes on one Full
acceptance run of `.41` with the Platterpus release that reads `.41`'s lines (0.7.143,
released 2026-12-27). `.41` was published the same day, on the fork's stable channel and
its beta one, on the owner's word. To get the pair: update Platterpus, then **Settings →
Change cyanrip build…**, where the build this run needs is already selected, and
**Install**. It is marked not approved yet; this run is what approves it.

**Three things that run needs from a person** (the fork's round 48 lap 1 S36, agreed in
our lap 2):

1. **The CD-R of disc ID `PKt4tUZ9zkm_5aEh6ButPQLlNs0-` among its discs**, for the disc
   MusicBrainz does not know. Its track 2 left two sectors of a gap undecided in two
   rips, and `.41` is the first build that reads such a stretch again.
2. **Somebody at the drive for steps X8 and X7**, to press the drive's own button once
   while cyanrip searches for the offset (X8, new, for `.42`), and once while a rip holds
   the tray (X7). They come one after the other in the run's first one to two hours, and
   each prompt says when.
3. **The run left to its end, and its folder left where it is until then.** The run of
   2026-12-25 lost its folder to the Trash in the night, and all ten of its faults were
   that.

Round 47's run is done: it
closed on 2026-12-26 and approved the fork's `.40` (`cyanrip@9559c6f`), on the owner's
Full acceptance run of `.40` with 0.7.141, from 2026-12-25T15:36Z to its last step at
2026-12-26T10:16Z over five discs (our evidence `aef5d48c`). What a round asks of the
rig is in its newest laps under [`docs/handshake/`](handshake/); `python3 scripts/handshake.py --status` says which
round is open and what blocks its close.

The steps a Full acceptance run leaves to a person afterwards are the User Guide's
*By hand, during and after a Full acceptance run* (**Help → User Guide**): **Close the
console mid-rip** with the disc you started with still in, then **Disc census** after
a suspend, after a restart and after a power-off, sending each bundle.

## Earlier rounds' sheets

Round 41's run (one Full acceptance run with `.34` through 0.7.127, then the over-read
probe, both run on 2026-11-17) was this sheet's subject until 2026-12-21; that text is
`git show 8163c123:docs/rig-session.md`. Round 39's five-rip run (run 2026-11-11) and
round 38's drive test (run 2026-11-09 and 2026-11-10) moved to [`archive/rig-session-e531a33.md`](archive/rig-session-e531a33.md)
and [`archive/rig-session-5cc1c6b.md`](archive/rig-session-5cc1c6b.md) on 2026-11-16,
after their rounds closed, as earlier sheets did.

## What each step measures, and what is not verified

The owner's rule of 2026-11-05: *"measure thing you can test and verify, and if you
cannot measure and verify, ask the need for the test, or how to do better."* So each
step says which of the two it is.

| Step | What it measures | Verified before you run it | Not verified, and how we find out |
|---|---|---|---|
| the script itself | nothing; it runs the steps | `shellcheck` 0.11 finds nothing; a stand-in run (fake AppImage, container and drive, 2026-11-05) took it through a run that stops before its first rip and is retried, three packed runs, the wipe stop, phase 2, the upload (no audio inside, checked by listing it), resume, `perfect` and `restored`; its Pioneer-byte comparison read the owner's real `pioneer-f4.txt` and matched `.30`'s JSON byte for byte | what the stand-in does not: a real AppImage's report, real `sg_turs` on this drive, `systemd-inhibit` on Bazzite. The first real run settles them |
| tools | nothing; installs | `tests/test_rig_scripts.py` checks every verb and setting the rip scripts use | that `sudo` inside the container asks no password on your machine: the command either runs or asks |
| drive readings | the drive's own settings and feature list | the command's shape against `sg_raw` and `sg_get_config` 1.46's own help (`-R` opens the drive **read-only**, `-r 256` reads 256 bytes, the output is a hex dump); the 10-byte READ BUFFER command against the SCSI layout | what buffer `0xF4`'s bytes mean on this firmware: a published census's reading, which the Windows step checks (A4 in lap 7) |
| rips folder | nothing; finds a folder | the setting is a top-level `output_dir` in `config.toml`, default `~/Music/rips` (`config.py:141`, `paths.py:76`) | none |
| Runs A, B, D | tracks 3 and 5, early and late, disc left in and reinserted | the script's verbs, labels and folder names (`dm…`) by test | how long a run takes: the first run measures it |
| Run C | tracks 3 and 5 at the drive's own speed, 4x and 24x | the same, and the folder names (`ds…`) | whether this drive accepts a set speed at all: that is what the run finds out |
| 2 | track 9's sub-channel, and a second program's table of contents | the READ CD commands' bytes and sizes (the fork's lap 8 S2, S12, S13); `cdrdao read-toc --device` against `cdrdao` 1.2.4's own help | whether the cache flush worked: each pass's time says, and a pass that came from the cache is reported, not counted |
| 3 | PureRead's effect, if the utility opens | the utility's own help text, read from its archive | whether it opens on the BDR-209DBK, and whether a setting made in Windows survives a restart into Bazzite: the dumps before and after show it |
| 4 | the whole app, with repair running on its own | the release's own CI and suite | the repair on real hardware: this run is its first proof |

**Where a test cannot settle a question, the round says so** rather than guessing:
lap 7's S23 lets an assumption close as *named by both sides as what no run here can
settle*.

## Before any run

- **Do not enable Overread (`-O`) on this drive**, in Settings or in any rip. It has
  run on the BDR-209D and hung the drive for about 23 minutes on a build that did not
  bound it (`docs/dependency-contracts.md`). The Full acceptance run forces it off. **The one
  exception is `overreadprobe`**, which stops unless the installed build is one that
  bounds `-O` (`.24` and later, `fork_source.BUILD_TAGS_BOUNDING_OVERREAD`), reads
  one track at a time, and kills the ripper at the step's fixed limit of 300 seconds.
  Killing the ripper may not free a stalled drive at once, so it runs last.
- **Do not update the drive's firmware** for this test, and do not flash another
  model's firmware to get a feature: either can leave the drive unusable, and a
  different firmware would make every earlier result incomparable.
- **Never send audio.** Bundles and the script's uploads carry logs, cue sheets,
  reports and CRCs only (Critical rule #8).

## A Full acceptance run, in general

When a handshake round asks for a Full acceptance run, the steps are: update, install the build under test if the round names one (**Settings → Change cyanrip build…**, then check **Help → About Platterpus** shows the same
commit on its *Installed* line as on its *Build under test* line), then **Tools → Run tests…**, **Full acceptance**. Only a Full acceptance run counts as evidence; Quick
and Standard check the setup. The next version gate is **0.8.1**: two `full-green` rows
on at least two machines and two distros (`docs/testing.md` §5B). `-Z` is on in dynamic
mode, and the `[plan]` block at the top of each rip's live log names every flag it uses.
A rip's wait follows the rip (TASKS R253, 2026-12-01): each `wait-for-rip` number is
what the script expects, and a rip still reading past it is waited for, up to ten
hours, so a damaged disc's re-reads end by their own limits rather than by the run's.

---

*Last updated for Platterpus v0.7.143.*
