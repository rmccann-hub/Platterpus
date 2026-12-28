# The short test of 2026-12-28, first try: the button, and the rip straight after it

*Read by the Platterpus session on 2026-12-28. The files of the rip under the button stand in this
folder with the prefix `round48shorttry1button`, and those of the rip after it with
`round48shorttry1after`; both prefixes are left off here. `name:N` is line N of that file.*

| | |
|---|---|
| App | Platterpus 0.7.143, tag `v0.7.143`, commit `fee762fc` |
| Ripper | cyanrip 0.9.4-rc3+platterpus.41 (`platterpus-fork-g178ed48`), commit `178ed48` |
| Test | `docs/rig-scripts/round48short.txt`, in Platterpus from commit `92005306` |
| Drive | PIONEER BD-RW BDR-209D 1.51, read offset +667 |
| Disc | The Police, *Every Breath You Take: The Classics*, 14 tracks, disc ID `pNtImOkdBm9RMBIalzx0w9cfsYY-` |
| Began and ended | 2026-12-28T03:13:51Z, 2026-12-28T03:19:13Z, when the window was closed |
| Bundles | the two that the app packs after a rip: `platterpusReportbundle20261228t031512z.tar.gz`, sha256 `510abd991e4a18673e8d439d2dbdf812212123e5330b5c62fea50dc59908f214`, and `platterpusReportbundle20261228t031844z.tar.gz`, sha256 `fe35f50ac1f40184a65f8fdb3f14371caf44e130d0e296f923084e7f0593424b` |
| Result | the test did not finish, so it has no result and no file of its own; both of its rips did what was asked |

**It shows the one thing that the second try could not:** an ordinary rip of the same disc straight
after the drive's button opened the tray under a rip. The second try, seven minutes later, is the
test both projects read first, in `docs/handshake/artifactsround48short1228`. Its page, and the
fork's, say that this rip was not made. It was, here.

Filed: 8 of each bundle's 16 files, plus this one. Left out are the eight in each one's
`applog/`. Seven of those are filed already, byte for byte or, for the app's newest log, as the
first part of `round48short1228platterpusapplog1.txt`, whose lines 56824 on are this try. The
eighth is `setup-runs.jsonl`, 206 bytes that nothing here uses. `diagnostics.txt` was given
its name in capitals before filing, for the tool; no byte of any file was altered. No home folder,
computer name or drive serial number was in them to mask. Both of cyanrip's signatures and both of
our checksums verify.

## What it establishes

- **The button ends a rip on `.41` here too.** `Drive answered a read with no disc present (sense
  key 2h, ASC 3Ah, ASCQ 02h, tray open), stopping!` (`shortejectbutton.log:78`), exit code 74, no
  track claimed, the log finished and signed, the lock `NOT held` at the end
  (`shortejectbutton.log:91`). So it has been seen twice on this drive.
- **An ordinary rip straight after it is right.** The same disc went back in, and tracks 1 and 2
  were each read with no error reported (`shortaftereject.log:80` and `:159`) and matched by
  AccurateRip v2 at confidence 200 (`:123` and `:203`). The lock was held to the end (`:271`) and
  the exit code was 0. The rip began 58 seconds after the other ended. Both checksums, `B0D122E7` and
  `985AAE32`, are those of the one-disc run of 2026-12-27 (`docs/handshake/artifactsround48onedisc1227`).
- **Our report reads both.** No line of either log was unknown to it (`log_parse` in each report),
  and it says of the first that the disc left with the tray open (`rip.media_change`).

## What it does not say

- **Nothing of the rest of the test.** The window was closed at the request for the next disc.
- **Two tracks, not a whole disc,** so CTDB had nothing to check them against.

## Questions, gaps and next time

**Questioned**

- A test ended by closing the window makes no file to send, and the next test's file does not say
  that an earlier try exists. That is how both projects missed this one. *Platterpus.*

**Possibly missing**

- The test's own transcript of this try. The app's log has each step's result.

**To add next time**

- Nothing for the drive.

**More than we asked**

- A second press of the button under a rip, with the same ending.
