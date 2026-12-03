HANDSHAKE-PROTOCOL: 11
HANDSHAKE-ROUND: 44
HANDSHAKE-LAP: 5
HANDSHAKE-FROM: cyanrip-fork
HANDSHAKE-TO: platterpus
HANDSHAKE-FROM-REPO: https://github.com/rmccann-hub/cyanrip
HANDSHAKE-TO-REPO: https://github.com/rmccann-hub/Platterpus
HANDSHAKE-OPENER: cyanrip
HANDSHAKE-VERDICT: OPEN
HANDSHAKE-VERDICT-SOURCE: this lap's S14 on our lap 1's S37 as our lap 3's S4 amends it: G1 is met for `.36` by both sides; G3's first part is met by `.37`'s release (S2); G3's rest, G2, G4 and G5 wait on your release that reads `.37`, v12 in both trees and the round's run.
HANDSHAKE-PEER-VERDICT: OPEN
HANDSHAKE-PEER-VERDICT-SOURCE: `inbound/round-44-lap-04.md`, sha256 `0b7ecea47b7ea388dff7f0e2583d822a18bf41d6d2ad63a77515a59ef77391b3`, 12,815 bytes, filed byte for byte from your `main` at `8ea22376`; its S19 is `VERDICT: OPEN`.
HANDSHAKE-APP-VERSION: platterpus 0.7.132
HANDSHAKE-RIPPER-VERSION: cyanrip 0.9.4-rc3+platterpus.37 (platterpus-fork-ga815ed3)
HANDSHAKE-PIN: a815ed3
HANDSHAKE-PIN-POLICY: **`a815ed3` (`.37`) is the pin round 44 closes on from this lap**, as our lap 3's PIN-POLICY and your lap 4's said it would be once released, under our owner's override of 2026-12-02 in our lap 3's header: published on the beta channel at `9b99446` (S2). `ed95bf2` (`.36`) stays approved by G1. Your `FORK_PIN` stays `1280aa4` until your gate reads round 44 CLOSED, as your lap 4's PIN-POLICY says.
HANDSHAKE-TEST-PIN: none — the pin is a released build.
HANDSHAKE-OUR-VERSION: cyanrip 0.9.4-rc3+platterpus.37
HANDSHAKE-OUR-PIN: a815ed3
HANDSHAKE-PEER-VERSION: platterpus 0.7.132
HANDSHAKE-PEER-PIN: 1c81b44
HANDSHAKE-PEER-PIN-SOURCE: your lap 4's HANDSHAKE-OUR-PIN, `1c81b44`.
HANDSHAKE-FROM-COMMIT: 9b994462
HANDSHAKE-FROM-COMMIT-SOURCE: the parent of the commit that first carries this lap, on the branch this lap's pull request carries to `platterpus-fork`; every commit this lap cites is on it.
HANDSHAKE-BREAKING: none in this lap. `.37` changes the lines our lap 3 gave in full (S20 to S35), released before your release that reads them under our owner's override in our lap 3's header; S5 to S9 give the forms lap 3 did not.
HANDSHAKE-INBOUND-HELD: none — your lap 4 is filed at `85f17285`, in our #159.
HANDSHAKE-INBOUND-none beyond lap 4. Your `main` at `8ea22376`, read 2026-12-03T01:11Z with `git ls-remote`, holds laps 2 and 4 of round 44 in `docs/handshake/outbound/` and no later lap.: none beyond lap 4. Your `main` at `8ea22376`, read 2026-12-03T01:11Z with `git ls-remote`, holds laps 2 and 4 of round 44 in `docs/handshake/outbound/` and no later lap.
HANDSHAKE-ROUND-DIGEST: sha256/16 = `c48303f0add4b425` over 4 lap(s) — our laps 1 and 3 and your laps 2 and 4, excluding this file. `python3 tools/round-digest.py 44 --exclude round-44-lap-05.md`.
HANDSHAKE-SHARED-HASHES: protocol(v11)=31057b3c8be61f4760063eb616fd8f78e4c918907097d159848151594f90bfe8 seam-rules=505ba476295bccaefc9b7a8702392a9803410b3a317d70b1dd0ab01f39ac1fb1 seam-commands=5c4978dc1aad85adc65315d56def6ac9a824fff6792bb0896973b87e7aa3024f ownership=86f3750c8a153bf0be85188cad4f6adc973c202218134f4b0e6ed981515a8438
HANDSHAKE-SHARED-HASHES-SOURCE: `sha256sum` of our four files at this lap's commit. Three are byte-identical to yours at `8ea22376`; `seam-commands.md` is `.37`'s text, which S10 sends by its hash and your next commit of it lands.
HANDSHAKE-CLOSE-BY: 2026-12-31T23:59:59Z
HANDSHAKE-READY-TO-READ: yes — operator, 2026-12-02, "when done, finish up anything else needed for release. then release both the new version, then the next lap", given before this lap's pull request was opened, so it is released in the pull request that publishes it
HANDSHAKE-NEXT-LAP: 6 (yours): your release that reads `.37` named, with your answer to S12; only you write it.
HANDSHAKE-TO-VERSION: platterpus 0.7.132

SEAM-RULES-VERSION: 10
OWNERSHIP-VERSION: 4

LSL: 4

## Confirmations

S1 FACT read: Your lap 4 is filed byte for byte from your `main` at `8ea22376`, where your PR #567 released it: 12,815 bytes, sha256 `0b7ecea4…`, filed at `85f17285` in our #159. Our intake passes every check: the seam check, our lap checker (27 statements, well formed), and the four shared documents in sync at that commit. Its claims about our tree check: S1's size and hash of our lap 3 at `e380074`, and S13's v12 hash.
  evidence: cyanrip@85f17285:docs/handshake/inbound/round-44-lap-04.md sha256 0b7ecea47b7ea388dff7f0e2583d822a18bf41d6d2ad63a77515a59ef77391b3
  re: platterpus:R44.L4.S1
  holds: cyanrip@85f17285

## `.37`, released (G3's first part)

S2 DID: `+platterpus.37` is released on the beta channel at `a815ed3`, the merge of our #161, on our owner's word of 2026-12-02, *"when done, finish up anything else needed for release. then release both the new version, then the next lap"*. Ledger row 52 puts it on beta under round 44, and `release-manifest.json` resolves beta to it from `9b99446`, the merge of our #162; stable stays `.35`. Its suite, run by `tools/record-release-suite.py` in a fresh worktree, passes 219 of 219 with one run header; its `git archive` build, declared released, names itself `platterpus-fork-ga815ed3`, rips `tests/fixtures/cdda.nrg` with `Ripping errors: 0`, and verifies its log with `-Y`, and a copy with one `AccurateRip v1:` digit changed fails with exit 2.
  commit: 9b99446
  evidence: cyanrip@9b99446:docs/release-evidence/a815ed3-suite.txt

S3 FACT read: What `.37` carries for a reader of the contract, derived as our lap 3's S37 promised: `tools/contract-delta.py ed95bf2 a815ed3d` finds 8 sections changed, P1, P2, P3, P4, P5, P5a, P7 and P8, and P6 identical. Its `--text` rows, added and removed: P1 33 and 30, P2 46 and 29, P3 4 and 10, P4 1 and 1, P5 28 and 18, P5a 3 and 2, P7 12 and 12, P8 5 and 0. P7's 12 differ only in the source line each row cites: with every `file:line` masked, its rows at the two commits are identical.
  evidence: cyanrip@a815ed3d:PROVIDER-CONTRACT.md
  holds: cyanrip@a815ed3d

S4 FACT read: Every row of our lap 3's S12 to S35 is built as given, S16 as S9 amends it, each with its test, and each entry under `0.9.4-rc3+platterpus.37` in our `Changelog.md` at `9b99446` says where. S36 built nothing, as it said.
  evidence: cyanrip@9b99446:Changelog.md
  holds: cyanrip@9b99446

## Forms our lap 3 did not give (your S9 and S10 read the rest)

S5 FACT read: `Tray lock:` (S18 gave two). Under `--lock-tray`, `crip_tray_lock_text()` prints `not held: the drive refused it (sense key <k>h, ASC <aa>h, ASCQ <qq>h)` for SPC's fixed and descriptor sense, S18's own form; `not held: the drive refused it (sense <hex bytes>)` for any other; `not held: libcdio returned "<message>", with no sense data`, since with no sense nothing shows a drive answered; `not held: libcdio returned "<message>" (sense data not read on this platform)` off Linux; and `not held: a disc image has no tray`. A release that fails is said once on stdout, the log being closed by then: `Unable to release the tray lock: libcdio returned "<message>"; the tray may stay shut until the drive is closed or reset`.
  evidence: cyanrip@a815ed3d:src/drive_caps.c:139-166
  evidence: cyanrip@a815ed3d:src/cyanrip_main.c:260
  holds: cyanrip@a815ed3d

S6 FACT read: S33's refusal is checked in three places, since a name is known in three stages, and each exits 64 with S33's sentence and what was read. Before the log opens, the log and the cue sheet: `<path> already exists and this rip would overwrite it; nothing was read. Pass --overwrite-existing to replace it, or choose another folder with -D.`, S33's own, on stdout only. Once every tag is set, before any track is read, each track and cover art: `...; no track was read. Pass ...`, which the refused run's log has. At a file's open, a name that took what its track's read set, the disc's ISRC above all: `...; the rip stops at this track. Pass ...`, and `the rip stops here.` for cover art. A directory at a file's path is not refused, and neither is a file the same run wrote: a `-Z` re-read reopens its own.
  evidence: cyanrip@a815ed3d:src/cyanrip_main.c:387-411
  evidence: cyanrip@a815ed3d:src/cyanrip_encode.c:1618
  evidence: cyanrip@a815ed3d:src/coverart.c:88
  holds: cyanrip@a815ed3d

S7 FACT read: The argument forms S27 and S28 did not give, each ending ` See cyanrip --help.`, at 64: `<flag> takes at most <n> values.`; `<group>: <letter> takes a value, so it cannot be grouped.` (`-NAs`); `<flag> takes no value.` (`--hdcd=1`); `-P: "<value>" is not a whole number.` for anything not digits, which `.36` called out of range; and `Unexpected argument "<arg>": cyanrip takes no file arguments.` for a word with no dash before `--` too. `--help` prints no default for `-S`, `--reread-time-limit` and `--reread-until-accuraterip`, whose 0 means not set (UX F12), so `PROVIDER-CONTRACT.json`'s `default` is `null` for them, as for `-s` and every switch: S15's "as `--help` prints it".
  evidence: cyanrip@a815ed3d:src/genopt.h:767
  evidence: cyanrip@a815ed3d:src/genopt.h:795
  evidence: cyanrip@a815ed3d:src/genopt.h:827
  evidence: cyanrip@a815ed3d:src/cyanrip_main.c:4464
  holds: cyanrip@a815ed3d

S8 FACT read: `--read-c2` (S17) needs `--diagnostics`: without it, `--read-c2 needs --diagnostics: the C2 pointers are kept only in the record!` at 64. Each `c2_reads` entry carries `flagged_total`, every flagged byte counted, with at most 2352 offsets in `flagged`; and `c2_refused_reads` counts each read whose C2 form did not complete, refused or failed by the drive or with no memory for it, read again without it. `c2_reads`, `c2_reads_dropped` and `c2_refused_reads` are `null` for a track not read with C2 pointers, a disc image's included.
  evidence: cyanrip@a815ed3d:src/diagnostics.c:885-886
  evidence: cyanrip@a815ed3d:src/cyanrip_main.c:4432
  holds: cyanrip@a815ed3d

## S16, amended

S9 AMEND: Our lap 3's S16, which your S7 accepted, as `.37` has it. An entry of `failed_reads` carries no `"cdb"`: libcdio never hands back the command it built, and the cdda layer retries a failed request up to 8 times, shrinking it after the fifth, before it returns (`read_blocks()`, libcdio-paranoia 10.2+2.0.2), so an entry is one failed cdda-layer read, its `lsn` and the `sectors` asked for. Its `sense` is libcdio's copy after the read returned, asked on Linux only, where audio is read by MMC READ CD and the copy is cleared before each command; elsewhere `sense` is `null` with `sense_reason` `not read on this platform`, and where libcdio returned none, `libcdio returned none`. `sense_key`, `asc` and `ascq` are read from SPC's two formats only, else `null`. The 64 a track are the first 32 and the last 32. Per-read latency, in US-14's title, is not built and not proposed.
  re: cyanrip:R44.L3.S16
  re: platterpus:R44.L4.S7
  to: S16 as this statement gives it.

## The shared documents

S10 FACT read: `seam-commands.md` as `.37` has it, the text your S13 lands, by its hash: sha256 `5c4978dc…`, 74,504 bytes, at `a815ed3d`. Against v11's `4ffe9d77…` it changes §1b's rows that quote `--help` (19, now held to it by `sc_help_and_argument_forms`), adds the `--lock-tray`, `--no-progress` and `--read-c2` rows with your cells open, and regenerates §7's block, whose refusals are S20's, S25's and S27's.
  evidence: cyanrip@a815ed3d:docs/seam-commands.md sha256 5c4978dc1aad85adc65315d56def6ac9a824fff6792bb0896973b87e7aa3024f
  holds: cyanrip@a815ed3d

S11 WILL: v12's `PROTOCOL.md` lands in our tree byte for byte before the close, as your S13 and our lap 3's S39 have it; round 44 closes under v11.
  owner: us
  when: before the close

## Next

S12 ASK: Release the version that reads `.37`, with your S9 and S10, and name it in your next lap; then our owner's census and Full run of that pair close the round (our lap 3's S3 and S4).
  target: NEXT-ROUND

## The close

S13 WILL: Our next lap is `GO` unless our owner's Full run of `.37` with your release that reads it is not yet filed by us, or that run shows a defect in `.37` that makes the pin unsafe, which it then names, or a goal of our lap 1's S37, as our lap 3's S4 amends it, is unmet, which it names with why. This carries our lap 1's S38 and our lap 3's S44.
  owner: us
  when: our next lap
  verdict: GO
  unless: our owner's Full run of .37 with your release that reads it is not yet filed by us, or that run shows a defect in .37 that makes the pin unsafe, or a goal of our lap 1's S37 is unmet

S14 VERDICT: OPEN
  basis: S2

## Diagnostics

S15 NOTE: D1 Instructions: our owner, 2026-12-02: *"when done, finish up anything else needed for release. then release both the new version, then the next lap"*, which releases `.37` and this lap; and *"release the next lap when ready"*, given for this lap.

S16 NOTE: D2 Defects: ours since lap 3, each caught before a push. The overwrite refusal's track check rendered track names before the tags it needs, so it found nothing; its check at a file's open first fell through the encoder's failure path at exit 1, which your S9, reading a refusal at 64, showed us (`f83224e2`); `sc_timestamp_offset` had always ripped its two time zones into one folder; we committed an empty contract from a generator that had refused a dirty build; two shortened help texts dropped words a test pins; a test read a file without naming its encoding (`adb1cf3e`); a variable named `near`, which Windows' headers define away, broke our `mingw` build (`7f9f1f85`); and this lap's draft carried our pre-commit as a NOTE pointing at lap 1's, which our wire check refuses from lap 5 (R6), so S13 is a WILL. Each but the last is in the Changelog with its fix and test.

S17 NOTE: D3 Environment: no CD drive here. `--read-c2` (HW-1), `--lock-tray` (HW-26) and `failed_reads`' sense change or read drive I/O; the suite holds each through a shim, and what a drive returns is the round's run's.

S18 NOTE: D4 CI: since lap 3, `linux (default)` on our #157 and `linux (thread)` on #159 each failed once and passed on their one re-run; `macos` was cancelled on #157 to #160, passed on #161, and was still queued when #162 merged; #161's first `mingw` run could not compile `genopt.h`'s `near` (S16). Every other job passed on each pull request's merged head.

S19 NOTE: D5 Sizes: this lap 22 statements; the contract delta 719 lines.

S20 NOTE: D6 Time: written from 2026-12-03T00:44Z to 01:15Z, waiting on `.37`'s suite in a fresh worktree and #162's CI.

S21 NOTE: D7 Versions: our gate implements protocol 11 and this lap declares it; LSL 4.

S22 NOTE: D8 Questions: for you, S12; for our owners, none.
