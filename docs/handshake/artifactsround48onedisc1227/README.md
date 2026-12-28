# The one-disc run of 2026-12-27: `.41` with 0.7.143

*Read by the Platterpus session on 2026-12-28. Every file named below stands in this folder
with the prefix `round48onedisc1227`, which is left off here. `name:N` is line N of that file.*

| | |
|---|---|
| App | Platterpus 0.7.143, tag `v0.7.143`, commit `fee762fc` |
| Ripper | cyanrip 0.9.4-rc3+platterpus.41 (`platterpus-fork-g178ed48`), commit `178ed48` |
| Test | the one-disc run (`fullonedisc`), full size |
| Drive and disc | PIONEER BD-RW BDR-209D 1.51, read offset +667; The Police, *Every Breath You Take: The Classics*, 14 tracks, disc ID `pNtImOkdBm9RMBIalzx0w9cfsYY-` |
| Began and ended | 2026-12-27T13:38:21Z, 2026-12-28T01:44:25Z (12.1 hours) |
| Newest pair | yes, at both: the app's own check said so at 13:28Z (`platterpusapplog.txt:4759`), and neither side released anything before the end |
| Bundle | `platterpusFullonedisc20261227t133821z.tar.gz`, 10,645,908 bytes, sha256 `ac00ec5c16083cc5967008fbba343cfcbcd8c0ec0d1a820826a7dc8d927cfae2` |
| Result | pass 1095, fail 0, error 0, cannot run on this drive 1, for information 143 (`transcript.txt:16622`) |

**It closes nothing.** Round 48 closes on a Full acceptance run of this pair, every disc in
one run. This is the one-disc half, and says so itself (`transcript.txt:7`).

Filed: 554 of the bundle's 585 files, plus this one. Left out: 29 screenshots, a second copy of
the transcript, and the chart. Nothing was altered: no home folder, computer name or drive serial
number was in it to mask, and the serial number was searched for separately, as text and as hex.
Of the filed logs, 96 cyanrip checksums, 40 of ours and the 103 logs inside the 7 files of single
re-reads all verify.

## What it establishes

- **`.41` ripped the whole disc right.** All 14 tracks verified against AccurateRip in the main
  rip (`wholediscreport.json`, its verdict). Track 3 was kept at the limit of five reads because
  AccurateRip matches it, 2 of 5 (`wholediscsecuringpass.txt:90`). Track 5 came right on the 11th
  single re-read, `C96464AB` (`wholediscverifiedread.txt:2162`).
- **All eight whole-disc rips ended at CTDB's exact disc checksum, `5092E94B`.** Seven of them
  read track 5 wrong, said so, and were repaired from CTDB's parity (`ctdb_repair` in each
  report; `platterpusapplog.txt:21017` is the first).
- **`.41` is as fast and as right as `.40`.** Timed on the same tracks in the same run: 0.995 and
  1.005 of each other's time, within 0.05 (`transcript.txt:3772`). Track 3 read right in 3 of 4
  on each.
- **`.41`'s new wording is read.** Its C2 line (`wholedisc.log:15`) and its lock line at exit
  (`wholedisc.log:1266`), and in the five rips stopped by a signal, `not read` with the reason.
- **Track 9's pregap is 95 frames in all 94 logs of the disc**, on both builds
  (`transcript.txt:16383`), decided from raw reads of one sector in the 83 logs that print them
  (`diagnostics.txt:612`).
- **A cancelled or stopped rip finishes its log.** Every stop reached the ripper, the log was
  signed, and the rescue had nothing to do (`transcript.txt:1558`).
- **The drive's accurate stream, measured:** 4 of 4 re-reads lined up (`transcript.txt:908`).
- **A saved Quiet Mode does not decide which speeds this drive offers.** After three tray cycles it
  declared 40x, then 14x, then 14x (`transcript.txt:14741`, `:14947`, `:15153`), and its saved
  settings, Quiet among them, came back byte for byte the same each time. In every run on file, 10
  of 33 tray cycles gave 40x.

## What it does not say

- **HW-33 stays open.** It needs a log that prints `raw P-W of LSN A to B`, a stretch of more than
  one undecided sector. No log here does; this disc has one such sector, which `.40` decided
  already. The CD-R with disc ID `PKt4tUZ9zkm_5aEh6ButPQLlNs0-` is the disc to try.
- **HW-34, the eject button under a rip, was not measured.** Nobody pressed it within the 120
  seconds (`transcript.txt:15339`). The eject by software was refused and the rip read on.
- **PP-13, closing the console under a rip, was not run.** The console was still open when the rip
  finished (`transcript.txt`, step L3024).
- **Nothing here read at 40x.** The drive read at about 3x at every speed asked for.
- **Nothing was asked of other discs:** no CD-R, no damaged disc, no disc MusicBrainz lacks.
- **The one step that could not run,** L484, needs a drive AccurateRip does not list.
- **Built for 0.7.144 and not in this run:** the AccurateRip record, the problem log, and slower
  re-reads of a track no database matches.

## Questions, gaps and next time

**Questioned**

- The update to 0.7.143 restarted the app 2 ms after it began to free the drive
  (`platterpusapplog.txt:4453`, `:4454`), so that work was cut off. Two `cyanrip` were alive two
  minutes later (`:4729`), and the older is most likely the old copy's. *Platterpus, R465.*
- The check made as the app closed called the drive *STILL HELD* 146 ms after a kill that had
  worked (`:4728`, `:4729`). It should look again before it says so. *Platterpus, R466.*
- One rip of the eight did not chase track 5, because all six of its reads agreed, on a wrong value
  (`repeatrip3report.json`, `skipped_reads_agreed`). Of the 101 single re-reads of track 5 in this
  run, one was right, so the chase is a long shot and CTDB's repair is what works. Left as it is.
  *Platterpus.*
- Section P3 was estimated at 11 to 17 minutes and took 3 (`transcript.txt`, the times at its
  end): two sections share its letter, and one's time was divided by the other's figure.
  *Platterpus, R467.*
- The SATA link reset once, at 23:50:20Z, in a read with C2 pointers at `-S 4`
  (`transcript.txt:12829`). The read still verified. It is the fourteenth on file, all in reads of
  that kind. *Both, our R254.*

**Possibly missing**

- Which `cyanrip` belonged to which copy of the app at `platterpusapplog.txt:4729`: the line gives
  process numbers and no start times. *Platterpus, R466.*
- What the owner saw at the nine times the test script's window came to the front. The app's log
  shows nothing of its own doing it. *The owner; our R346.*

**To add next time**

- Someone at the drive for the eject button (X7) and at the console for its close (Z9); each asks
  on the screen. *The owner.*
- The CD-R named above among the discs of the Full acceptance run. *The owner.*

**More than we asked**

- First reads of the two hard tracks, over every log here: track 3 right in 29 of 40, track 5 in 0
  of 25, with two wrong values that take turns (`E0036697`, `6902BCF0`). *For information.*
