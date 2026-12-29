"""TASKS R188: the blocks rebuild Full and Quick exactly, and each test exists once.

**The proof the owner asked for before anything changes**: *"before anything
changes, a test proves the new Full and Quick lists expand to exactly today's
`fullacceptance.txt` and `quickcheck.txt` steps."* So the two files are pinned
here by their SHA-256 as they stood at ``origin/main`` when they were cut
(``93a45b62``), and the blocks, joined in the catalogue's order, must give those
bytes and those step counts (675 and 78). A later edit to a block changes the
hash and fails here first: that is the point, and the fix is to re-pin in the
same change with the reason.
"""

from __future__ import annotations

import hashlib
import importlib.util
import shutil
import sys
from pathlib import Path
from typing import Final

import pytest
from conftest import repo_files

from platterpus.uiscript import (
    blocks,
    derived_blocks,
    prebuilt,
    run_sizes,
    script_files,
)
from platterpus.uiscript.find_script import packaged_scripts_dir
from platterpus.uiscript.run_block import expand_run_blocks
from platterpus.uiscript.script import parse

_REPO: Final[Path] = Path(__file__).resolve().parents[1]

#: SHA-256 of each file at origin/main 93a45b62, the day it was cut (2026-11-23),
#: and its step count there. Re-pinned 2026-11-25 for the full run's new section
#: S, the installation and the app's own health (the owner's word that day; 675
#: steps to 682, the seven of `installation.txt`). Re-pinned 2026-12-01 for U and
#: U2, the drive's read cap at the start and the end (TASKS R255, the owner's
#: word that day; 682 steps to 691), then for V, cyanrip's own refusals, and J's
#: `expect-drive-free` (the owner's word that round 44 tests everything open a
#: run can settle; 691 to 696), then U2's kernel log (the owner's word of
#: 2026-12-02 for journalctl; 696 to 697), then the baseline's three post-rip extras settings (TASKS R201-R203: the image off, the de-emphasised copy and the HDCD check on; 697 to 700).
#: Re-pinned 2026-12-04 for TASKS R260, the owner's "Everything, one run": every
#: other pre-built test that uses the reference disc, once, then the damaged disc,
#: the census of every other disc and Read-speed cap's console-close step (W1 to Z9),
#: and the header and Q's closing lines saying so; 700 steps to 1005 (1204 once
#: the census's `run-block` is expanded, `tests/test_full_run_every_disc.py`).
#: Re-pinned 2026-12-04 for TASKS R261, the owner's "Rename outright": the
#: verb `expect-ripper-under-test` and the token `(under-test)`, no step added.
#: Re-pinned the same day for R261's glossary ("Full acceptance run",
#: "read-speed cap", "build under test") and the owner's "Rename to
#: 'Read-speed cap'": comments, `log` lines, section titles and the header's
#: words for the build picker's rows; no step added.
#: Both re-pinned the same day for TASKS R262, the owner's decisions of
#: 2026-12-04 ("Drop the menu item (Recommended)", "One button (Recommended)"):
#: fullacceptance.txt's header named Choose a build… and Check for cyanrip
#: updates, now Change cyanrip build… and Check for updates, and quickcheck.txt's
#: named Tools → Advanced → Run test script…, now Run tests; comment lines only,
#: so 1005 and 78 steps. Then (TASKS R263) its header gives the Full
#: run as about 13 to 21 hours at the rig's recorded speed; comment lines only.
#: Re-pinned 2026-12-04 for TASKS R265, the owner's "get every test, edge case,
#: cool down, heat up, speed low hi ... firmware ... or odd hardware edge
#: cases": R1 (a cold start after thirty idle minutes) before R, R2 (the same
#: tracks after R's heat soak) after it, Y8 (track 3 at -S 1 and -S 40) after
#: X6, the drive's declared settings read at U and compared at U2
#: (`record-drive-declared`, `compare-drive-declared`), and Z1's by-hand lines
#: (close the tray empty; the after-run suspend, restart and power-off); 1005
#: steps to 1056 (1255 once the census is expanded), and the header's Full
#: figure, worked out again, from 13 to 21 hours to 14 to 22.
#: Re-pinned the same day for R265's decision 2, the owner's "Allow, as a
#: measurement (Recommended)": X7, Read-speed cap's G2, an app rip of tracks 1
#: to 3 with the tray asked to open under its lock (`eject-while-ripping`);
#: 1056 steps to 1067 (1266 expanded), the header's figure 14 to 23 hours.
#: Then X7's real check, the person asked to press the drive's own eject
#: button under the same rip (`press-eject-button 120`), since a software
#: eject is refused by the kernel while the drive is open: 1067 to 1068.
#: Re-pinned the same day for TASKS R267: comments in F and G2 saying that
#: asking for the lock is not holding it, and that both X7 steps wait for the
#: rip's own Tray lock: row to say held; no step added (1068).
#: Re-pinned 2026-12-05 for TASKS R270, the owner's "i dont want to need to look
#: around": the DONE lines of both (the defaults and quickdefaults blocks) name
#: the one folder of files to send, `~/platterpus-rig/bundles/`, and the Help
#: item that opens it; log lines only, 1068 to 1069 (1268 expanded) and 78 to 81.
#: Re-pinned 2026-12-05 for TASKS R277, the owner's "make the full acceptance
#: run test for everything it can": the damaged disc's secure re-read (N2 to
#: N5) after Z6, the unknown-disc part (Z10, one `run-block` of Unknown-disc
#: acceptance's E, F and G) after the census, Z9's `swap-disc back`, and the
#: header's and Q's words saying so; 1068 steps to 1122 (1372 expanded), the
#: header's figure 17 to 27 hours; and Z1's and R1's by-hand lines name the
#: User Guide's By hand recipe (gap G23, TASKS R296), no step added.
#: Re-pinned 2026-12-07 when R277 met R270 on one branch (both above): the
#: merged blocks, regenerated, 1123 steps (1373 expanded); Q's DONE lines
#: name the folder of files to send (R270) and the unknown disc (R277).
#: Re-pinned 2026-12-07 at round 44's close: `.37` became the approved build while
#: still the build under test, so the A/B comparison sections skip and the
#: header's figure reads 16 to 25 hours (17 to 27 while a newer build is tested);
#: a comment only, no step changed.
#: Re-pinned 2026-12-05 for TASKS R310 (the owner's "everything where there is
#: a change, makes a new drive setup and review"): A5, `log` and
#: `expect-installed drive-setup` in section A, recording whether the drive's
#: measurements were taken with what is installed now and when its last drive
#: review ran; then merged 2026-12-07 with R277 and R270 above: two steps on main's count.
#: Re-pinned 2026-12-05 for TASKS R210 and R214 (merged with R270's pin): the
#: baseline sets the two new settings to their shipped defaults (`set
#: rip_on_insert off`, `set cover_art_max_px 0`), so a run never borrows the
#: operator's; 1069 to 1071 (1270 expanded).
#: Re-pinned 2026-12-05 for TASKS R216-R218 (merged after R270 on 2026-12-07):
#: K5 to K8, a one-track rip in each of the four formats added that day (ALAC,
#: AIFF, Opus, Vorbis), so the run rips in every format the program offers, and
#: the baseline's two new settings (no extra formats, no playlist): 1069 steps to
#: 1143 (1342 expanded). Then the owner's "Do all" of 2026-12-05: the baseline
#: sets Opus bitrate and Vorbis quality to their defaults, and the header counts
#: K5 to K8 in the main run's length: 1145 (1344 expanded).
#: Re-pinned 2026-12-07 on r45-batch, where R310 (the drive review, A5),
#: R210 and R214 (two baseline settings), R216 to R218 and the owner's "Do
#: all" (four baseline settings, K5 to K8) met round 44's close: the merged
#: blocks, regenerated, 1203 steps (1453 expanded); Quick 81 (81).
#: Re-pinned 2026-12-08 for TASKS R312: X7 waits for its rip (`wait-for-rip
#: 3600`) before `record-accuracy`, after the owner's Full run of that day went on
#: without it and every later step found the rip still reading: 1204 (1454).
#: Re-pinned 2026-12-09 for TASKS R313: X4\'s `cyanrip-timeout 30 planned`, so its
#: deliberate kill is recorded as info: still 1204 (1454).
#: Re-pinned 2026-12-09 for TASKS R298 (gap G25): the header named Tools ->
#: Advanced -> Run acceptance test..., removed by R188; it now names Run tests...;
#: a comment only, still 1204. The one-disc file's header is its own, unchanged.
#: Re-pinned 2026-12-13 for TASKS R347: X7's `wait-for-rip 3600` after
#: `press-eject-button` becomes `expect-no-rip`, since the press step waits the
#: rip out itself and the wait found none in both runs of 2026-12-10 and
#: 2026-12-12: one step for one, still 1204; the one-disc file the same, 1099.
#: Re-pinned 2026-12-14 for TASKS R356, the owner's "Reorder, longer wait
#: (Recommended)": the census (Z7) and the unknown disc (Z10) move before the
#: damaged disc (Z1 to Z6, N2 to N5), so every attended swap falls in one
#: evening; N3's wait is `wait-for-rip 57600 overnight` (a sixteen-hour ceiling
#: for that step alone); the census, Z1 and Z9 name their discs (the reference
#: disc and the damaged disc by title); the header's and the banner's words say
#: the new order. No step added: 1204 (1454 expanded); the one-disc file changes
#: only in Z9's words, 1099.
#: Re-pinned 2026-12-14 for TASKS R342 (the fork's HW-30): U3, one `cyanrip -N
#: -I (measure-accurate-stream)` probe in the start-of-run drive block, its
#: `expect-exit 0` and `record-accurate-stream start`: 1204 steps to 1209 (1459
#: expanded); the one-disc file the same five, 1104.
#: Re-pinned 2026-12-14 for the fork's K1, K2 and W (round 45 lap 1 S28, our
#: lap 2 S19 to S21): Z3's `-P 0` rip of track 17 gains `(read-c2)` and a
#: `compare-c2-positions`; Z15 (track 17 at the default paranoia level with
#: `-Z 2` and C2) and Z16 (track 18 with `--stall-secs 2`, `record-read-stalls`)
#: are cut from Read-speed cap, damaged disc's new D2 and D3: 1209 steps to 1226
#: (1476 expanded); the one-disc file has no damaged disc and does not change.
#: Re-pinned 2026-12-14 for the fork's T4 and T3 (round 45 lap 1 S28, our lap 2
#: S25): a new block after the heat soak, R3 (the cache probe while hot) and R4
#: (an hour awake with nothing reading, opened by `(stop-disc-at-exit)`, then a
#: cap probe and tracks 3 and 5 compared across cold, hot and cooled); the
#: header says the 70 minutes it adds, and the damaged disc's part as 1 to 6
#: hours since Z15 and Z16: 1226 steps to 1259 (1509 expanded); the one-disc
#: file carries the same block, 1104 to 1137.
#: Re-pinned 2026-12-14 for the fork's O (round 45 lap 1 S28, our lap 2 S24):
#: H3 in the overwrite block, one track ripped three times into one folder by
#: `cyanrip` steps (the second refused, the third with `(overwrite-existing)`),
#: each judged by `record-folder-files` and `compare-folder-files`: 1259 steps
#: to 1274 (1524 expanded); the one-disc file the same fifteen, 1152.
#: Re-pinned 2026-12-14 for the fork's A (round 45 lap 1 S28, our lap 2 S26):
#: Z14 after the census, the reference disc and the census's last disc in turn
#: (`swap-disc back`, `swap-disc again`, `swap-disc back`), a cap probe each and
#: `compare-drive-speed`; the header, Help and the test plan name the two more
#: changes: 1274 steps to 1287 (1537 expanded); the one-disc file has no swaps
#: and does not change.
#: Re-pinned 2026-12-14 for the fork's I1 to I3 and Q (round 45 lap 1 S28, our
#: lap 2 S22 and S23): four sections after J in the cancel block, the app's
#: Cancel while the drive opens, straight after a track's read and during a
#: `-Z 2` re-read, each with `expect-drive-free 600` and `sigterm-world`, and
#: J3, one `cyanrip-alongside -I` beside a one-track rip: 1287 steps to 1331
#: (1581 expanded); the one-disc file the same 44, 1152 to 1196. The header's
#: figure is the Run tests list's, worked out from the script at the rig's
#: speed since the run grew: about 17 to 27 hours (19 to 29 while a round
#: compares two builds), as Help and the glossary say.
#: Re-pinned 2026-12-14 for TASKS R357: section I's fixed wait after its cancel
#: is the app's own log wait again, which now covers the rescue's wait for a
#: reader the cancel reached (`wait 135` to `wait 250`), and its comment says
#: so: still 1331 (1581 expanded); the one-disc file the same, 1196.
#: Re-pinned 2026-12-14 for TASKS R348, the owner's menu layout: the headers and
#: hints name Tools -> Run tests..., Help -> Check for updates..., Settings ->
#: Change cyanrip build... and Settings, Set up drive (Setup & Updates and the
#: Advanced submenu are retired), and the closing `log` line names Help -> Report
#: a problem -> Open the folder of files to send: words only, the
#: step counts unchanged (merged after the harness work above).
#: Re-pinned 2026-12-14 for TASKS R337: section D asserts the dependency window
#: it opens (`expect-installed dependencies` after `open dependencies`) instead
#: of only photographing it: one step more in each Full run
#: (merged after the work above): 1332 (1582 expanded); the one-disc file 1197.
#: Re-pinned 2026-12-16 for TASKS R360, the owner's "Tracks 1-17 only
#: (Recommended)": N3 rips tracks 1 to 17 (`select-tracks 1-17`, its header
#: saying so) and expects three hours under the ordinary ceiling (`wait-for-rip
#: 10800`, no `overnight`), with one `log` line saying why; the header and Z1's
#: comments give its new length: 1332 steps to 1333 (1583 expanded). The
#: one-disc file has no damaged disc and does not change (1197).
#: Re-pinned 2026-12-16 for TASKS R362, the owner's "Your turns first
#: (Recommended)": every part that needs the person runs straight after U3
#: (the census, Z14, Z10, the damaged disc's part and N2 to N5), then Z17, a
#: new section asking for the reference disc back (its by-hand lines, the after-
#: run ones moved from Z1, E's question again, what N5 left asserted, the
#: runner's own `cyanrip-timeout 300`), then X7 cut alone (`lockedeject`, with
#: the reference release asked again), then the reference disc's part to Q, the
#: run's last section; Z9 leaves the Full run for a test of its own; N5 no
#: longer turns debug logging off (a `log` line); the header, the banner, Z1, the
#: census, Z14, Z10 and Q's closing lines say the new order: 1333 steps to 1329
#: (1579 expanded). The one-disc file changes only in Q's closing banner, four
#: `log` lines for four (still 1197): it keeps the order it always had.
#: Pinned the same day: `closeconsole.txt`, the Close the console mid-rip test
#: (its opening, three setup blocks and Z9), 49 steps.
#: Re-pinned 2026-12-16 for TASKS R318: K9, an AAC rip of track 1 shaped like
#: K8, after K8, and `set aac_bitrate_kbps 256` in the baseline: 19 steps more in
#: each Full acceptance run, 1329 to 1348 (1598 expanded); the one-disc file
#: 1197 to 1216.
#: Re-pinned 2026-12-16 for TASKS R43's acceptance, merged onto R318's: N, the
#: reference disc's whole-disc archival rip, ends its CTDB checks with
#: `ctdb-submission-dry-run compare` and `expect-ctdb-submission 32115`; N3, the
#: damaged disc's rip, with a `log` line and `ctdb-submission-dry-run refused`;
#: and the baseline sets `ctdb_submit_after_rip off`, the new row's shipped
#: default: 5 steps more, 1348 to 1353 (1598 to 1603 expanded); the one-disc
#: file gains N's two and the baseline's one, 1216 to 1219.
#: Re-pinned 2026-12-16 for TASKS R352, merged onto R43's: each baseline sets
#: `fetch_lyrics off`, the new Lyrics row's shipped default: 1353 to 1354 (1603
#: to 1604 expanded); the one-disc file 1219 to 1220.
#: Re-pinned 2026-12-16 for TASKS R292 and R293: section S's `expect-installed
#: setup`, INFO, how long setup took when it last ran and whether it installed
#: anything, so the owner's uninstall-and-reinstall run reports the first-run
#: time nobody had measured: one step more in each, 1348 to 1349 (1599
#: expanded); the one-disc file 1216 to 1217.
#: Re-pinned 2026-12-16 for TASKS R49: Z18, *Stop this track* on the damaged
#: disc's track 18 (cut from the secure re-read test's new E2, after N4 and
#: before N5): 11 steps more, 1355 to 1366 (1605 to 1616 expanded); the one-disc
#: file, which does not ask for the damaged disc, is unchanged.
#: Re-pinned 2026-12-19 for TASKS R388, the owner's words of that day ("use the
#: order in any way ... do not ask for specific disk"; "amalgomize what you can
#: into one and keep the test as easy and simple as possible") and their four
#: decisions: the swaps after U3 (the census, Z14's two, the unknown disc, the
#: damaged disc by title) are one disc loop (Z7, `run-block discloop ×6 as disc`,
#: each disc's Z8 and the parts it fills: Z20 a set, Z11 to Z13 an unknown disc,
#: Z19 a CD-R, Z2 to Z6 with N2 to N6 a damaged disc, every section opened by its
#: `if-disc` gate) and Z21's summary; Z17 is the one return, with Z14's probe
#: after it and no swap of its own; E picks the rig's release `or 1` and runs
#: `start-disc`; X5, X7, Z17 and Z9 pick `started`; the drive tests on tracks 3
#: and 5 of the rig's own disc (R1, R2, R4, P6, W1 to W3, Y1 to Y8, X3, X4) open
#: with `if-disc is` its disc ID; the header and the banner say it in generic
#: words. 1366 steps to 1251 (1616 to 2738 expanded: six runs of the loop, of
#: which a run uses one per disc and declines the rest). The one-disc file
#: gains `start-disc` and the 17 rig gates, 1221 to 1239, and its header's
#: words; Close the console mid-rip's Z9 says "the disc you started with" and
#: picks `started`, still 49. Re-pinned 2026-12-21 for the header's Quick time,
#: "about 15 minutes" to "about 10 minutes", the run estimate's 8 to 12 at the
#: test rig's speed and prebuilt.py's own "about ten minutes"; still 1251 steps.
#: Re-pinned 2026-12-21 for the header's Standard time, "about an hour" to "an
#: hour or two", the run estimate's 1 h 40 min to 2 h 30 min at the test rig's
#: speed and prebuilt.py's own words (TASKS R399); still 1251 steps.
PINNED: Final[dict[str, tuple[str, int]]] = {
    # 2026-12-23, round 47: the header names no hours, which moved with every round
    # that adds or drops the build comparison; no step changed. Was 33f0e9ab….
    # The documentation pass of 2026-12-23: the lengths the headers gave had gone stale,
    # so they name Run tests' own figure; comments and `log` lines only, no step changed.
    # Were: fullacceptance.txt e41f7838…, quickcheck.txt 0bca42b9….
    # 2026-12-24 (TASKS R172, R194): the lengths in both headers, and quickcheck's
    # one `log` line, follow the drive's speed as measured since the fork's `.26`
    # and the rig's four one-disc runs; no step changed. Were 9cba2137…, 08660da5….
    # 2026-12-24 (TASKS R430): the baseline's `set disc_template_unknown` went with
    # the setting, and Z12, once for each pass of the disc loop, types a title. Were
    # d71fcff1…, 2738 expanded; the one-disc file, which has no Z12, 4e024d9e…, 1239.
    # Re-pinned the same day (TASKS R431): `set disc_template` and its `expect` went
    # with that setting, from the baseline, M and, once per disc, Z20. Were
    # 78f9245b…, 1250, 2743 expanded; the one-disc file f8547096…, 1238.
    # Re-pinned 2026-12-25 (TASKS R432): section D waits for the app's own disc
    # lookup (`settle-scan`) and says three times that no window is left. Were
    # 2aa1c279…, 1247, 2716 expanded; the one-disc file e7dd3bf9…, 1235.
    # Re-pinned 2026-12-26 (TASKS R442): the closing lines of all five name the one
    # folder, `~/Downloads/output-platterpus/bundles/`; no step changed. Were
    # a4542a9f…, e71d10d6…, d039b9ed…, 43d38b7d… and 31dcb7a4….
    # Re-pinned 2026-12-28 (TASKS R507): X8, the button pressed while cyanrip
    # searches (8 steps in Full, before X7; 6 in the one-disc file, whose disc never
    # changes), and `record-speed-at-exit` after the first rip at each set speed (5
    # in both, 2 in anydrive.txt); in Full, Z17's words for the two presses. Were
    # e6a368b9…, 1251, 2720 expanded; the one-disc file e156bfd6…, 1239;
    # anydrive.txt 601fd6b1…, 107, 166 expanded.
    # Re-pinned 2026-12-28 (TASKS R457): `speed-check` last in U2, once in each of the
    # two Full files; in anydrive.txt also as the Drive setup check's last question.
    # Were ef4dd4cc…, 1264, 2733 expanded; f264c81b…, 1250;
    # anydrive.txt 7beceeff…, 109, 168 expanded.
    # And again the same day (TASKS R165, R338): comments only, on which rip
    # `rig-check` grades and on the colon net that came down; every step the same.
    # Were 2a917047…; the one-disc file c4a3bcfb….
    # Re-pinned 2026-12-29 (TASKS R524): H2's rips use a naming pattern with every
    # code and `expect-file-names` reads where they landed (6 steps), and M sets a
    # pattern that differs and is refused one that climbs out (4). Were 0531f2e5…,
    # 1265, 2734 expanded; the one-disc file 54d2e7ac…, 1251.
    "fullacceptance.txt": (
        "41f928db49a7b672e3a15317e4fe196400450be7fc819cbc41ad3b6f8cb2774a",
        1275,
    ),
    # The owner, 2026-12-09: the Full run less its disc swaps, from the same blocks.
    "fullacceptanceonedisc.txt": (
        "2fcceb655394908f5c06b44b54a55909fd1efe87f1d01fc5ecd674178d021c92",
        1261,
    ),
    "quickcheck.txt": (
        "2c9d61e4ee67dfb1d2a022d53c49935720f55d413504b50a87980863fdd9a528",
        81,
    ),
    # TASKS R362: the Full run's old last step, Z9, on its own.
    "closeconsole.txt": (
        "e8c8ef176e7e18804680ca8ebad025ae481a2408ec796d321993591e587a9877",
        49,
    ),
    # TASKS R137, part 2 (2026-12-16): the Any drive test, for any drive and any
    # disc AccurateRip knows: its opening, three setup blocks, U and U3, the
    # Drive setup check, track 1 with and without a set speed, three whole-disc
    # rips compared (one `run-block`, 168 steps once expanded), U2 and its end.
    # Re-pinned the same day: its track-1 rips send no `(read-c2)`, which goes
    # only where a handshake round named it (test_round44_drive_scripts.py).
    "anydrive.txt": (
        "642fbebb84cdea873665f56414bdfe7b86822df57e36ffd05cf651c344b7485b",
        112,
    ),
}


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_the_full_run_has_its_blocks_in_order() -> None:
    assert blocks.FULL_ORDER == (
        "fullstart",
        "fullbaseline",
        "identity",
        "settingsdialogs",
        "disc",
        "drivespeedstart",
        # TASKS R362 (the owner, 2026-12-16, "Your turns first"): every part that
        # needs the person, straight after the opening, in their first hour or
        # two; X8's and X7's presses last, minutes after the disc the run started with
        # is back. Then that disc alone, and the run ends by itself at Q.
        # TASKS R388 (2026-12-19): the swaps are one disc loop, any order.
        "discsasked",  # Z7 (the loop, Z8 and each disc's parts) and Z21
        "referenceback",  # Z17, the one return, and Z14's probe
        "lockedeject",  # X8 and X7, cut alone
        "wholedisc",
        "overwrite",
        "cancelrecovery",
        "permutations",
        "outputformats",
        "presetsnaming",
        "secureread",
        "offsetfinder",
        "cacheprobe",
        "nooffsetrefusal",
        "forcederrors",
        "deemphasis",
        "buildcomparison",
        # TASKS R265: the cold read before R's five rips, the hot one after.
        "thermalcold",
        "repeatrips",
        "thermalheat",
        "thermalcool",  # the fork's T4 and T3 (round 45): R3 and R4
        # TASKS R260: the other reference-disc tests, then U2, P4, S and Q, then
        # the swaps.
        "drivemodetests",
        "isrctests",
        "overreadtests",
        "drivespeedtests",
        "drivecapunattended",  # Read-speed cap less X7 (R362)
        # TASKS R265: the speed ends, after Read-speed cap's measurements.
        "driveedges",
        "drivespeedend",
        "pregaps",
        "installation",
        "defaults",  # Q, last: the run ends by itself (R362; Z9 is its own test)
    )
    assert len(blocks.QUICK_ORDER) == 8
    # The floor under the hash sweep below: every generated file is pinned.
    assert (
        set(PINNED)
        == set(blocks.GENERATED_FILES)
        == {
            "fullacceptance.txt",
            "fullacceptanceonedisc.txt",
            "quickcheck.txt",
            "closeconsole.txt",
            "anydrive.txt",
        }
    )


@pytest.mark.parametrize("name", sorted(PINNED))
def test_the_blocks_join_to_the_file_as_it_was_byte_for_byte(name: str) -> None:
    sha, count = PINNED[name]
    joined, problem = blocks.joined_text(blocks.GENERATED_FILES[name])
    assert not problem, problem
    assert _sha(joined) == sha, f"{name}: the blocks no longer join to the pinned file"
    assert len(parse(joined)) == count
    on_disk = (packaged_scripts_dir() / name).read_text(encoding="utf-8")
    assert on_disk == joined, (
        f"{name} is stale: run python3 scripts/emit_rig_scripts.py"
    )


def test_every_block_in_the_catalogue_has_a_file_and_every_file_a_block() -> None:
    files = {path.stem for path in blocks.blocks_dir().glob("*.txt")}
    assert len(files) >= 32, f"only {len(files)} block files: the glob found too little"
    assert files == set(blocks.BY_NAME), sorted(files ^ set(blocks.BY_NAME))


@pytest.mark.parametrize("block", blocks.BLOCKS, ids=lambda b: b.name)
def test_every_block_parses_with_no_bad_line(block: blocks.Block) -> None:
    text, problem = blocks.block_text(block.name)
    assert text is not None, problem
    if block.kind == blocks.KIND_REPEAT:
        assert blocks.LABEL_PLACEHOLDER in text
        text = text.replace(blocks.LABEL_PLACEHOLDER, "repeat1")
    steps = parse(text)
    assert steps, f"{block.name} has no steps"
    assert [s.error for s in steps if not s.ok] == []


def test_a_title_is_never_the_internal_name() -> None:
    """The owner's screenshots showed `needripper, drivesetup`: a defect."""
    for block in blocks.BLOCKS:
        assert block.title != block.name
        assert " " in block.title, f"{block.name}: {block.title!r} reads as a name"


def test_a_combination_gets_each_setup_once_in_the_fixed_order() -> None:
    chosen = blocks.combination(["pregaps", "wholedisc", "drivesetup", "secureread"])
    assert chosen == (
        "needripper",
        "needoffset",
        "needdisc",
        "drivesetup",
        "wholedisc",
        "secureread",
        "pregaps",
    )
    assert blocks.combination(["presetsnaming"]) == ("presetsnaming",)
    # Round 44's drive-cap probes and cyanrip's own refusals, back on the
    # Combination tab (TASKS R256), need the ripper and the disc, not the offset.
    assert blocks.combination(["drivespeedend", "forcederrors", "drivespeedstart"]) == (
        "needripper",
        "needdisc",
        "drivespeedstart",
        "forcederrors",
        "drivespeedend",
    )
    # Not combinable: the Full run's header, a setup block on its own, a quick block.
    assert blocks.combination(["fullstart", "needdisc", "quickrip"]) == ()


def test_the_generator_check_passes_and_catches_a_hand_edit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spec = importlib.util.spec_from_file_location(
        "emit_rig_scripts", _REPO / "scripts" / "emit_rig_scripts.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["emit_rig_scripts"] = module
    spec.loader.exec_module(module)
    assert module.main(["--check"]) == 0
    # A hand-edited copy is stale: point the generator at a copy and edit it.
    #
    # The WHOLE folder is copied, blocks and all, and every reader of it is
    # pointed at the copy (TASKS R370). Writing must never reach the package:
    # `main([])` rewrites the derived blocks as well as the joined files, and
    # under `pytest -n 4` another worker reading a block while it was being
    # rewritten saw an empty file ("consoleclose has no steps"). The monkeypatch
    # reaches only this worker's process, and is undone when the test ends.
    package = packaged_scripts_dir()
    before = _mtimes(package)
    copy = tmp_path / "rig_scripts"
    shutil.copytree(package, copy)
    for name in blocks.GENERATED_FILES:
        with (copy / name).open("a", encoding="utf-8") as handle:
            handle.write("# hand\n")
    for owner in (module, blocks, derived_blocks):
        monkeypatch.setattr(owner, "packaged_scripts_dir", lambda: copy)
    assert module.main(["--check"]) == 1
    assert module.main([]) == 0
    assert module.main(["--check"]) == 0
    # The floor: the copy really was written, so the check above was not
    # satisfied by a generator that wrote nowhere.
    assert "# hand" not in (copy / next(iter(blocks.GENERATED_FILES))).read_text(
        encoding="utf-8"
    )
    assert _mtimes(package) == before, "the generator wrote into the package"


def _mtimes(folder: Path) -> dict[str, int]:
    """Every file under ``folder`` and when it was last written, in nanoseconds."""
    # `repo_files`, not `rglob`: a parallel worker can delete a cache folder
    # mid-walk (TASKS R18/R28), and the shared walker skips one that vanishes.
    return {
        str(path.relative_to(folder)): path.stat().st_mtime_ns
        for path in repo_files(folder)
    }


# --- The pre-built tests ------------------------------------------------------


def test_the_prebuilt_list_has_its_tests_in_order() -> None:
    names = [test.name for test in prebuilt.PREBUILT]
    assert names[:12] == [
        "full",
        "fullonedisc",
        "standard",
        "quick",
        "drivetests",
        "allcensus",
        "damageddisc",
        "shortchecks",
        "newrelease",
        "quickcheck",
        "repeatrips",
        "drivesetup",
    ]
    assert len(names) == len(set(names)) >= 19


@pytest.mark.parametrize(
    ("name", "file", "steps"),
    [
        ("full", "fullacceptance.txt", 2816),
        ("quickcheck", "quickcheck.txt", 81),
        ("closeconsole", "closeconsole.txt", 49),
        ("anydrive", "anydrive.txt", 171),
    ],
)
def test_full_and_quick_expand_to_their_files_byte_for_byte(
    name: str, file: str, steps: int
) -> None:
    """The owner's proof, through the pre-built definitions themselves."""
    test = prebuilt.PREBUILT_BY_NAME[name]
    text, problem = test.text()
    assert not problem, problem
    assert _sha(text) == PINNED[file][0]
    expanded = expand_run_blocks(parse(text)).steps
    assert len(expanded) == steps
    assert test.packaged_path() == packaged_scripts_dir() / file


def test_the_three_acceptance_sizes_are_one_list_of_blocks() -> None:
    sizes = {}
    for name in ("full", "standard", "quick"):
        test = prebuilt.PREBUILT_BY_NAME[name]
        assert test.blocks == blocks.FULL_ORDER
        sizes[name] = test.size
    assert sizes == {
        "full": run_sizes.FULL,
        "standard": run_sizes.STANDARD,
        "quick": run_sizes.QUICK,
    }


def test_full_s_five_repeat_rips_stay_one_fixed_block() -> None:
    """The owner, 2026-11-23: not a counted entry, so Full's steps do not change."""
    full = prebuilt.PREBUILT_BY_NAME["full"]
    assert "repeatrips" in full.blocks and not full.repeats


def test_repeat_rips_five_runs_the_block_five_times_and_compares_them() -> None:
    test = prebuilt.PREBUILT_BY_NAME["repeatrips"]
    text, problem = test.text()
    assert not problem, problem
    expansion = expand_run_blocks(parse(text))
    assert expansion.runs == {"repeat": 5}
    checks = [s.joined() for s in expansion.steps if s.verb == "expect-repeats"]
    assert checks == ["repeat verified", "repeat same-crc"]
    assert test.run_titles()[-1] == "One repeat rip ×5"


def test_no_prebuilt_test_sets_up_two_discs_that_cannot_both_be_in() -> None:
    """TASKS R265: Repeat rips ×5 ran every setup block, the damaged disc's
    `expect-tracks 18+` and its `abort-if-failed` included, so with the reference
    disc in it ended before its first rip. One drive holds one disc: no test's
    setup may ask for the reference disc and the damaged disc both."""
    for test in prebuilt.PREBUILT:
        setup = {n for n in test.blocks if blocks.BY_NAME[n].kind == blocks.KIND_SETUP}
        assert not {blocks.NEED_REFERENCE, blocks.NEED_DAMAGED} <= setup, test.name
    repeat = prebuilt.PREBUILT_BY_NAME["repeatrips"]
    assert repeat.blocks == (blocks.NEED_RIPPER, blocks.NEED_OFFSET, blocks.NEED_DISC)
    text, _ = repeat.text()
    assert "expect-tracks 18+" not in text


@pytest.mark.parametrize("test", prebuilt.PREBUILT, ids=lambda t: t.name)
def test_every_prebuilt_test_reads_and_every_line_is_valid(
    test: prebuilt.PrebuiltTest,
) -> None:
    text, problem = test.text()
    assert not problem, problem
    steps = expand_run_blocks(parse(text)).steps
    assert steps
    assert [s.error for s in steps if not s.ok] == []
    for title in test.run_titles():
        assert title not in blocks.BY_NAME, f"{test.name} shows the name {title!r}"


def test_every_packaged_script_is_offered_generated_or_left_off_with_a_reason() -> None:
    offered = {t.script_file for t in prebuilt.PREBUILT if t.script_file}
    generated = set(blocks.GENERATED_FILES)
    left = set(prebuilt.LEFT_OFF_THE_LIST)
    assert left == {"round08joint.txt", "police-rerip.txt", "track3abba.txt"}
    on_disk = {p.name for p in packaged_scripts_dir().glob("*.txt")}
    assert len(on_disk) >= 10
    assert on_disk == offered | generated | left, sorted(
        on_disk ^ (offered | generated | left)
    )
    assert not (offered & left) and not (offered & generated)
    assert "overreadprobe.txt" in offered, "R188 began with the over-read probe"


def test_only_the_full_test_at_full_size_is_evidence() -> None:
    """Evidence status is unchanged: the Full run, or an unnamed hand run."""
    for test in prebuilt.PREBUILT:
        expected = test.name == "full"
        assert prebuilt.evidence_sentence(test.size, test.name) == (
            prebuilt.EVIDENCE_YES if expected else prebuilt.EVIDENCE_NO
        ), test.name
    assert run_sizes.counts_as_evidence(run_sizes.FULL)  # a hand run, as before
    assert not run_sizes.counts_as_evidence(run_sizes.FULL, "combination")
    assert prebuilt.EVIDENCE_YES.startswith("✓")
    assert prebuilt.EVIDENCE_NO.startswith("ⓘ")


def test_a_combination_names_its_setup_and_its_blocks_by_title() -> None:
    test = prebuilt.combination_test(["wholedisc", "pregaps"])
    assert test.run_titles() == (
        "Setup: the ripper answers",
        "Setup: the drive's read offset",
        "Setup: the disc identified",
        "Whole-disc rip and its checks",
        "Pregap agreement",
    )
    assert not run_sizes.counts_as_evidence(test.size, test.name)


# --- The owner's scripts, checked by content ------------------------------------


def test_a_valid_file_passes_whatever_its_extension(tmp_path: Path) -> None:
    path = tmp_path / "mine.script"
    path.write_text("log hello\nrun-block repeatrip ×2 as r\n", encoding="utf-8")
    check = script_files.check_script_file(path)
    assert check.ok, check.problems
    assert check.steps > 2


@pytest.mark.parametrize(
    ("content", "said"),
    [
        (b"\xff\xfe not utf-8", "not plain UTF-8"),
        (b"log ok\nnot-a-verb here\n", "line 2"),
        (b"# only a comment\n", "no steps"),
        (b"log a\x00b\n", "NUL"),
        (b"run-block nosuch x2 as r\n", "line 1"),
    ],
)
def test_a_file_that_may_not_run_says_why(
    tmp_path: Path, content: bytes, said: str
) -> None:
    path = tmp_path / "bad"
    path.write_bytes(content)
    check = script_files.check_script_file(path)
    assert not check.ok
    assert said in " ".join(check.problems), check.problems


def test_a_file_over_the_cap_is_refused_before_it_is_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(script_files, "MAX_SCRIPT_BYTES", 10)
    path = tmp_path / "big.txt"
    path.write_text("log this is longer than ten bytes\n", encoding="utf-8")
    check = script_files.check_script_file(path)
    assert not check.ok and "at most" in check.problems[0]
    missing = script_files.check_script_file(tmp_path / "absent.txt")
    assert not missing.ok


def test_the_scripts_folder_lists_files_by_name_and_skips_the_rest(
    tmp_path: Path,
) -> None:
    (tmp_path / "b.txt").write_text("log b\n", encoding="utf-8")
    (tmp_path / "A run").write_text("log a\n", encoding="utf-8")
    (tmp_path / ".swap").write_text("x", encoding="utf-8")
    (tmp_path / "folder").mkdir()
    assert [p.name for p in script_files.user_scripts(tmp_path)] == ["A run", "b.txt"]
    assert script_files.user_scripts(tmp_path / "absent") == ()


# --- The one-disc Full acceptance run (the owner, 2026-12-09) -----------------


def test_the_one_disc_run_is_the_full_run_less_its_swaps_and_asks_for_no_disc() -> None:
    """*"split up full acceptance into the primary which will be mutiple disks
    and such, and one that is 1 disk at a time"*: every block of the Full run
    but its header and the parts that ask for another disc, and not one
    `swap-disc` that could ask for a disc.

    TASKS R362 (the owner's "Your turns first", 2026-12-16) moved the Full run's
    parts that need the person to its start and took Z9 out of it; the one-disc
    run swaps nothing and keeps the order it always had. So it is the Full run
    less its header and YOUR_TURNS, in the Full run's order, with Read-speed cap
    whole (X7 inside it, where it always ran) and Z9 still last."""
    order = blocks.ONE_DISC_ORDER
    assert order[0] == "onediscstart"
    whole = {variant: name for name, variant in blocks.FULL_VARIANTS.items()}
    assert order[1:] == tuple(
        whole.get(name, name)
        for name in blocks.FULL_ORDER
        if name != "fullstart" and name not in blocks.YOUR_TURNS
    ) + (blocks.CONSOLE_CLOSE,)
    assert order[1:] == blocks.REFERENCE_RUN
    # A floor, so the check cannot pass by leaving everything out.
    assert len(order) >= len(blocks.FULL_ORDER) - len(blocks.YOUR_TURNS)
    assert blocks.MULTI_DISC <= set(blocks.YOUR_TURNS) <= set(blocks.FULL_ORDER)
    assert not set(blocks.YOUR_TURNS) & set(order)
    text, problem = blocks.joined_text(order)
    assert not problem
    swaps = [
        line.split() for line in text.splitlines() if line.startswith("swap-disc ")
    ]
    # The console-close section's `swap-disc ... back` passes at once when the
    # disc the run began with is still in, so it asks for nothing.
    assert all("back" in words for words in swaps), swaps
    assert "the damaged disc" not in "\n".join(
        line for line in text.splitlines() if line.startswith("log ---")
    )


def test_the_one_disc_run_is_offered_and_is_not_evidence() -> None:
    test = prebuilt.PREBUILT_BY_NAME["fullonedisc"]
    assert test.blocks == blocks.ONE_DISC_ORDER
    assert prebuilt.evidence_sentence(test.size, test.name) == prebuilt.EVIDENCE_NO
    full = prebuilt.PREBUILT_BY_NAME[prebuilt.FULL_TEST]
    assert prebuilt.evidence_sentence(full.size, full.name) == prebuilt.EVIDENCE_YES


def test_splitting_the_header_left_the_full_run_byte_for_byte() -> None:
    """The header was cut in two so the one-disc run could have its own; the
    Full run joined from the two halves is the file the pins above hold."""
    text, problem = blocks.joined_text(blocks.FULL_ORDER)
    assert not problem
    packaged = (blocks.blocks_dir().parent / "fullacceptance.txt").read_text(
        encoding="utf-8"
    )
    assert text == packaged


# --- What each test is for, and when to run it (TASKS R290, gap G17) ---------


def test_every_prebuilt_test_says_when_to_run_it() -> None:
    """A *when* line on every test: what it is for alone does not tell the owner
    whether tonight is the night for it."""
    missing = [t.title for t in prebuilt.PREBUILT if not t.when.strip()]
    assert not missing, f"no *when* line: {missing}"
    unfinished = [t.title for t in prebuilt.PREBUILT if not t.when.endswith(".")]
    assert not unfinished, f"a *when* line is not a sentence: {unfinished}"


def _guide_test_section() -> str:
    """The rendered Guide's test section, up to the next ``## `` heading."""
    from platterpus.help_content import user_guide

    guide = user_guide()
    start = guide.index("## Running the full acceptance test")
    return guide[start : guide.index("\n## ", start + 1)]


def test_the_guide_lists_every_prebuilt_test_with_its_purpose_and_when() -> None:
    """REGRESSION (R290): the Guide described Full, Standard, Quick, the bundles
    and three single tests, and had no line for Drive mode, Drive speed,
    Read-speed cap (and its damaged-disc test), Disc census, Secure re-read,
    Cancel and over-read, Disc ISRC, the Over-read probe or Walkthrough pictures.

    One line per test, in the rendered Guide, each carrying the test's own
    title, purpose and *when*: read from the list Run tests shows, so the two
    cannot drift. Counted, so a list that lost a line fails.
    """
    section = _guide_test_section()
    lines = [line for line in section.splitlines() if line.startswith("- **")]
    for test in prebuilt.PREBUILT:
        mine = [line for line in lines if line.startswith(f"- **{test.title}**:")]
        assert len(mine) == 1, (test.title, mine)
        assert test.about in mine[0] and test.when in mine[0], mine[0]
    # The gap's own list, by name: each of these had no line before.
    for title in (
        "Drive mode",
        "Drive speed",
        "Read-speed cap",
        "Read-speed cap, damaged disc",
        "Disc census",
        "Secure re-read",
        "Cancel and over-read",
        "Disc ISRC",
        "Over-read probe",
        "Walkthrough pictures",
    ):
        assert f"- **{title}**:" in section, title


def test_the_raw_guide_holds_the_token_and_the_rendered_one_does_not() -> None:
    """The list is built at render time; its placeholder never reaches a reader."""
    from platterpus import help_content

    assert help_content.TESTS_TOKEN in help_content.USER_GUIDE
    assert help_content.TESTS_TOKEN not in help_content.user_guide()


# --- Any drive (TASKS R137, part 2) ---------------------------------------------


def _any_drive_steps() -> list[tuple[str, tuple[str, ...]]]:
    """The Any drive test's steps, expanded as a run expands them: (verb, args)."""
    test = prebuilt.PREBUILT_BY_NAME["anydrive"]
    text, problem = test.text()
    assert not problem, problem
    steps = expand_run_blocks(parse(text)).steps
    assert [s.error for s in steps if not s.ok] == []
    return [(s.verb, s.args) for s in steps]


def _track_values(args: tuple[str, ...]) -> list[str]:
    """Every ``-l`` value in a ``cyanrip`` step's arguments."""
    return [args[i + 1] for i, word in enumerate(args[:-1]) if word == "-l"]


def test_any_drive_asks_for_no_disc_by_name() -> None:
    """R137 (2): "any drive on any disc", not the reference disc's tracks 3 and 5.

    Every other drive test picks the reference release by its MBID and reads
    tracks 3 and 5. This one must identify whatever disc is in, never ask for a
    named or swapped disc, and read only track 1 on its own, which every audio
    CD has.
    """
    test = prebuilt.PREBUILT_BY_NAME["anydrive"]
    assert test.blocks == blocks.ANY_DRIVE_ORDER
    assert blocks.NEED_DISC in test.blocks
    assert blocks.NEED_REFERENCE not in test.blocks
    assert blocks.NEED_DAMAGED not in test.blocks
    steps = _any_drive_steps()
    verbs = [verb for verb, _ in steps]
    assert "swap-disc" not in verbs
    picks = [args for verb, args in steps if verb == "pick-release"]
    assert picks == [("1", "120")], picks  # needdisc's: the first release, any disc
    tracks = {
        t for verb, args in steps if verb == "cyanrip" for t in _track_values(args)
    }
    assert tracks == {"1"}, tracks


def test_any_drive_measures_the_four_things_the_row_names() -> None:
    """Cache, a set speed honoured, repeat reads of every track against AccurateRip,
    and what the drive declares, each by the verb that records it."""
    steps = _any_drive_steps()
    verbs = [verb for verb, _ in steps]
    cyanrips = [args for verb, args in steps if verb == "cyanrip"]
    # What the drive declares, at the start and the end (U, U3, U2).
    assert verbs.count("record-drive-declared") == 2
    assert "record-accurate-stream" in verbs
    # The offset finder and the cache: the Drive setup check, whole.
    assert any("-f" in args for args in cyanrips)
    assert any("--cache-probe" in args and "-I" in args for args in cyanrips)
    assert "cache-probe" in verbs and "expect-found-offset" in verbs
    # A set speed: track 1 with none, at 4x and 24x, then none again, compared.
    speeds = [args[args.index("-S") + 1] for args in cyanrips if "-S" in args]
    assert speeds == ["4", "4", "24", "24"], speeds
    compared = [args for verb, args in steps if verb == "compare-conditions"]
    assert len(compared) == 1 and compared[0][0] == "1" and len(compared[0]) == 8
    assert "compare-drive-speed" in verbs
    # Repeat reads of every track: three whole-disc rips, judged across all three.
    assert verbs.count("rip") == 3
    assert ("select-tracks", ("all",)) in steps
    repeats = [args for verb, args in steps if verb == "expect-repeats"]
    assert repeats == [("anydrive", "verified"), ("anydrive", "same-crc")]


def test_any_drive_a_refused_speed_is_a_finding_and_a_failed_read_is_not() -> None:
    """The severity the header declares: a drive may refuse ``-S`` (cyanrip says
    "Device does not support changing speeds!"), so a fixed-speed rip carries no
    exit check; a rip at the drive's own speed that does not exit 0 is a fail."""
    steps = _any_drive_steps()
    for index, (verb, args) in enumerate(steps):
        if verb != "cyanrip" or "-l" not in args:
            continue
        following = steps[index + 1][0] if index + 1 < len(steps) else ""
        if "-S" in args:
            assert following != "expect-exit", args
        else:
            assert following == "expect-exit", args


def test_any_drive_is_offered_is_not_evidence_and_has_a_plain_file_name() -> None:
    test = prebuilt.PREBUILT_BY_NAME["anydrive"]
    assert prebuilt.evidence_sentence(test.size, test.name) == prebuilt.EVIDENCE_NO
    assert test.packaged_path() == packaged_scripts_dir() / "anydrive.txt"
    # CLAUDE.md, Artifact filenames: ASCII letters and digits only.
    assert test.packaged_path() is not None
    assert test.packaged_path().stem.isascii() and test.packaged_path().stem.isalnum()
    for name in blocks.ANY_DRIVE_ORDER:
        assert name.isascii() and name.isalnum(), name
    assert "h" in test.duration, test.duration  # worked out, not "not known yet"


def _test_plan_table_titles() -> list[str]:
    """The first cell of each row of the test plan's *Which test should I run?* table."""
    text = (_REPO / "docs" / "test-plan.md").read_text(encoding="utf-8")
    section = text.split("## Which test should I run?", 1)[1].split("\n## ", 1)[0]
    titles: list[str] = []
    in_table = False
    for line in section.splitlines():
        if line.startswith("| Test | Discs it needs |"):
            in_table = True
            continue
        if in_table and line.startswith("|---"):
            continue
        if in_table and line.startswith("| "):
            cell = line.split("|")[1].strip()
            titles.append(cell.replace("**", "").replace("⭐", "").strip())
        elif in_table:
            break
    return titles


def test_the_test_plan_table_lists_every_prebuilt_test_by_its_title() -> None:
    """The owner, 2026-12-21: *"add options … make it accurate"*. The test plan's
    chooser table is written by hand, so it is held to the list the window shows:
    every pre-built test by its title, in the window's order, and nothing else."""
    titles = _test_plan_table_titles()
    assert len(titles) >= 20, titles  # the table was found, not an empty match
    assert titles == [test.title for test in prebuilt.PREBUILT], (
        "docs/test-plan.md's 'Which test should I run?' table does not list "
        "uiscript/prebuilt.py's tests by title in the window's order: "
        f"{titles}"
    )
