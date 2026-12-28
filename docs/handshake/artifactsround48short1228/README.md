# The short test of 2026-12-28: `.41` with 0.7.143

*Read by the Platterpus session on 2026-12-28. Every file named below stands in this folder
with the prefix `round48short1228`, which is left off here. `name:N` is line N of that file.*

| | |
|---|---|
| App | Platterpus 0.7.143, tag `v0.7.143`, commit `fee762fc` |
| Ripper | cyanrip 0.9.4-rc3+platterpus.41 (`platterpus-fork-g178ed48`), commit `178ed48` |
| Test | `docs/rig-scripts/round48short.txt`, in Platterpus from commit `92005306` |
| Drive | PIONEER BD-RW BDR-209D 1.51, read offset +667 |
| Discs | The Police, *Every Breath You Take: The Classics*, 14 tracks, disc ID `pNtImOkdBm9RMBIalzx0w9cfsYY-`; and the owner's CD-R, 16 tracks, disc ID `PKt4tUZ9zkm_5aEh6ButPQLlNs0-` |
| Began and ended | 2026-12-28T03:20:20Z, 2026-12-28T03:41:09Z (21 minutes) |
| Newest pair | yes: the run checked it itself, in its part A, and neither side released anything before the end |
| Bundle | `platterpusFileroundshort20261228t032020z.tar.gz`, sha256 `5981674dcc6ce77f600ee5705bfd9d03811e7f76801aa82625097490a015374b` |
| Result | pass 166, fail 1, error 0, held back 14, for information 7 (`transcript.txt:6438`) |

**It shows HW-33 and HW-34, the two things `.41` changed that no drive had done.** It is not the
Full acceptance run and closes no round by itself.

Filed: 74 of the bundle's 76 files, plus this one. Left out: a second copy of the transcript, and
a chart drawn from a file that is here. Nothing was altered: no home folder, computer name or
drive serial number was in it to mask, and the serial number was searched for separately, as text
and as hex. Five cyanrip checksums and three of ours verify.

## What it establishes

- **HW-33: two undecided sectors are read again raw, and that decides them.** Look 12 of 30 at the
  CD-R's gaps left `LSN 21078 to 21079 undecided` for track 2, after 200 further tries. One raw
  read then settled it: `Pregap re-read: raw P-W of LSN 21078 to 21079: 1 reads; 0 failed the CRC;
  0 frames were another sector's; decided it` (`jrecord20261228t033242z.json:236`). The gap it
  found, LSN 21078 and 150 frames, is the one the other 29 looks and the rip of that track found.
  `.40` reads only a single undecided sector again, so it would have left this look undecided.
- **HW-34: a rip whose tray opens under it ends at that read.** The owner pressed the drive's eject
  button in a rip. It ended on `Drive answered a read with no disc present (sense key 2h, ASC 3Ah,
  ASCQ 02h, tray open), stopping!` (`shortejectbutton.log:81`), with exit code 74, no track claimed
  and its log finished and signed. With `.40`, in the fork's button test of 2026-12-26, the same
  press left 480 lines of failed reads first.
- **Platterpus reads that rip right** (our R439). No line of its log was unknown to us
  (`shortejectbuttonreport.json`, `log_parse`), the report says the disc left with the tray open
  (`rip.media_change`), and the window showed cyanrip's own sentence and what to do.
- **The drive's own button opens the tray although the lock is on.** The lock was held at the start
  and `NOT held` at the end (`shortejectbutton.log:94`), as in the fork's button test of 2026-12-26.
- **An unknown album from a CD-R, two tracks: right in every check** (`transcript.txt:2286` on).
  Both tracks read the same way twice. AccurateRip and CTDB do not hold the disc, and say so.
- **A rip cancelled in its second read ended in time,** kept its log and let the drive go.
- **The gap lists agree** over the four logs of the CD-R (`transcript.txt:6381`).
- **The kernel logged nothing about the drive** in the whole run (`ungraded.txt`, part 2).

## What it does not say

- **A normal rip straight after the tray opened was not made** (part D). It needed the first disc
  again, and the CD-R was in the drive (`transcript.txt:192`). The 13 steps held back there are
  that one cause. Our own message is at fault: it asks for the button to be pressed and does not
  say to leave the same disc in.
- **How often the CD-R leaves the two sectors undecided:** 1 look in 30 here, where its earlier
  logs had suggested about 1 in 6. Too few to give a rate.
- **Nothing was asked of** a disc in a set, a damaged disc, or a second computer.

## Questions, gaps and next time

**Questioned**

- The request for the eject button does not say to keep the same disc in. *Platterpus, R470.*
- The 30 looks took 6.9 minutes and were estimated at 15 seconds, so the whole test was
  estimated at 11 to 16 minutes and took 19 (`transcript.txt`, the times at its end). *Platterpus,
  R471.*

**Possibly missing**

- The transcript keeps the start and the end of a long `cyanrip` answer and leaves out the middle,
  which is where the raw re-read's line stood. The ripper's own record had it whole, so nothing was
  lost, but a reader of the transcript alone would have said it never came. *Platterpus, R471.*

**To add next time**

- Nothing. Both rows this test was made for are answered.

**More than we asked**

- The whole look, with the raw re-read in it, took 13.8 seconds, against 11.7 to 16.9 for the others:
  the new step costs nothing that shows.
