# `output_reference/` — rip-output baselines for EAC parity

This directory holds **reference rip outputs** used to prove Platterpus's rips
are correct by comparing them against a known-good baseline.

**EAC is the baseline.** Exact Audio Copy is the gold standard this project is
measured against (see [`../docs/test-plan.md`](../docs/test-plan.md) → *EAC
output-parity check*). The EAC reference is committed here now. cyanrip (the sole backend since
2026-06-30, KDD-18) rips are committed once there is a **hardware run worth
documenting** — imperfections stated honestly in the dir README (the
"store the text, document the imperfection" practice). Full 14/14 parity was
reached by the Platterpus fork of cyanrip on 2026-08-04 (`cyanrip_fork_flac/`,
below).

## What "parity" means here (and why there's no audio)

A rip is bit-perfect when its **per-track CRC matches EAC's**. EAC's log records,
for every track, a `Test CRC` and a `Copy CRC` (e.g. `Copy CRC B0D122E7`); when
those two match each other the rip is internally consistent, and when a ripper's
`Copy CRC` equals EAC's for the same track the two rips are **bit-identical**.
AccurateRip / CTDB confidence values in the log corroborate this against the
wider community database.

> **Log encoding:** EAC writes its `.log` as **UTF-16** — the logs here are stored
> verbatim in that native encoding (the authentic artifact), and the parity
> checker + tests decode them via `platterpus.parity.decode_log_bytes`.
> `.gitattributes` marks `output_reference/**/*.log` `-text` so line-ending
> normalization can't corrupt the UTF-16. (`.cue` sheets are ASCII text.) Don't
> "fix" a log to UTF-8 — that silently broke the checker once; the decoder, not a
> conversion, is the right layer.

So the comparison is **log-to-log (CRCs)**, not audio-to-audio. That's why this
directory stores **logs and cue sheets, never the decoded audio**:

- **Copyright (project-wide rule — `CLAUDE.md` Critical rule #8).** This
  repository is public. The reference disc (*The Police — Every Breath You Take:
  The Classics*) is a commercial recording; committing its FLAC/WAV/MP3 audio
  here would publicly redistribute copyrighted material. Owning the disc does not
  grant that right. This applies to **any** copyrighted media **anywhere in the
  repo, even a temporary test file** — never `git add` one. `.gitignore` denies
  audio extensions as a backstop.
- **It isn't needed.** The CRCs in the log already prove bit-perfection.
- **Repo bloat.** Full-album audio is hundreds of MB and would live in git
  history forever.

If a test ever genuinely needs real PCM to exercise the decode/CRC path, it
**generates** it at test time (a synthetic tone with a known CRC, written under
the test's temporary folder) or reads a freely-licensed sample from **outside**
the repo — never a commercial track. Nothing with an audio extension is
committed, not even a CC0 sample: the pre-commit hook blocks it, and
`git commit --no-verify` does not get past CI, whose required `media-guard`
refuses the same file on push.

## Layout — backend × format

EAC is the baseline for each format; the backend dirs hold a documented
hardware rip's **log** (+ `.cue`) with its result stated honestly. **Priority order: FLAC (1) → WAV (2) →
MP3 (3)** — FLAC is the archival master and the first parity target; the
derived *output formats* ship (WavPack, MP3 and WAV since KDD-22; ALAC, AIFF, Opus,
Vorbis and AAC since), but their per-backend parity *proofs* still await
real-hardware rips (see `TASKS.md`).

| | FLAC (priority 1) | WAV (priority 2) | MP3 (priority 3) |
|---|---|---|---|
| **EAC** (baseline) | `EAC_flac/` ✅ committed | `EAC_wav/` 🟡 13/14, and the 2026-11-12 re-rip 12/14; **WavPack not plain WAV** (see below) | `EAC_mp3/` 🟡 imperfect (12/14; see its README) |
| **previous backend** *(removed 2026-06-30, KDD-18 — historical row; no proof will be added)* | — | — | — |
| **cyanrip** | `cyanrip_flac/` 🟡 12/14 (T3+T5; stock 0.9.3) | `cyanrip_wav/` ⬜ | `cyanrip_mp3/` 🟡 13/14 (T5 only) |
| **cyanrip, Platterpus fork** | `cyanrip_fork_flac/` ✅ 14/14 (its own README) | — | — |

The committed EAC baseline (`EAC_flac/eac_baseline_police_classics.log`) is the
canonical extraction reference. Its per-track **Copy CRC** is the CRC of the
ripped PCM, so it's the bit-perfect target for **both FLAC and WAV** (both are
lossless → decode to identical PCM → identical CRC). **MP3 is lossy**, so an MP3
encode is *not* bit-comparable; "MP3 parity" means the same extraction CRCs +
correct encoder/tag behaviour, not identical audio. `EAC_wav/` and `EAC_mp3/`
therefore reuse this same extraction baseline rather than duplicating it.

## What is in each directory

Consolidated here from nine per-directory READMEs, because nine files describing
one 3×3 matrix meant the shared rules (no audio, UTF-16, how to replace a rip)
were restated nine times and could drift nine ways. The per-rip findings below
are unchanged. The one directory that keeps its own README is
`cyanrip_fork_flac/`, added after the consolidation, because its README records
what the artifact caught as well as what it proves.

### `EAC_flac/` — the canonical baseline ✅

`eac_baseline_police_classics.log` / `.cue` — a real **EAC V1.8** secure rip
(Test & Copy) of the reference disc on the Pioneer BDR-209D, read offset **+667**.
This is the extraction baseline every parity check measures against
(`scripts/eac_parity.py`, `tests/test_parity.py`, `docs/test-plan.md` Part B).

`eac_pcm_md5.txt` (2026-08-05) holds the FLAC STREAMINFO MD5s of the decoded PCM
of five of the EAC rip's fourteen tracks, read from EAC's own FLAC files: a
direct proof of bit-identity, stronger than a CRC32, and still pure text.

⚠️ **The `.log` is UTF-16 — do not re-encode or "fix" it.** See the log-encoding
note above; converting it to UTF-8 silently broke the parity checker once.

⚠️ **The file holds two complete EAC logs, one after the other**, so a script that
counts rows counts everything twice: the disc has ten pre-gap rows, and the file has
twenty.

### `EAC_mp3/` — 12/14. Kept for EAC's *encoder configuration* 🟡

`eac_mp3_police_classics.log` / `.cue` (2026-06-25). **Not a clean baseline** —
12/14 extraction CRCs match `EAC_flac/`. Tracks 3 and 4 took read errors this
session (the disc's known marginal zone, not an MP3 problem; on track 4 EAC's
*Test* CRC matched the baseline while the *Copy* pass picked up a transient
error). Track 5 differs from AccurateRip but matches our baseline — the
consistent pressing quirk.

**Why it is still valuable:** it documents EAC's own MP3 settings — encoder
`lame3.100.1`, options **`-V 0`** (VBR, ~245 kbps), ID3 tags on. That *confirms
our design* (`docs/archive/mp3-wav-support-2026-06.md` §3): our FLAC→MP3 transcode
(`adapters/transcode.py`, `ffmpeg -q:a 0`, equivalent to lame `-V0`) matches what
EAC does.

### `EAC_wav/` — 13/14, and it is **WavPack**, deliberately 🟡

`eac_wav_police_classics.log` / `.cue` (2026-06-25). EAC's User Defined Encoder
here was **`wavpack.exe -h -m`**, so the output is WavPack (`.wv`) — lossless
compressed with APEv2-style tags, not plain PCM WAV. The maintainer confirmed
keeping it (2026-06-25), and it is **equivalent for parity**: WavPack is lossless,
decodes to identical PCM, so identical per-track Copy CRC. WavPack has since
shipped as a real output format (KDD-22), which makes this reference doubly
useful.

**13/14 Copy CRCs match `EAC_flac/`** — the best run of the three sessions. Track
3 differs (`329DC760` vs baseline `59D352DD`) — the persistent marginal spot.
Track 4 came back **clean** here having errored in the MP3 session, which is what
establishes the trouble as transient disc surface rather than systematic. Cue nit:
this session's cue dropped track 10's ISRC.

#### `EAC_wav/eac_wav_police_classics_20261112.log` — the round 39 re-rip, 12/14 🟡

The owner's EAC re-rip of 2026-11-12, round 39's gate G5 (`docs/cyanrip-handshake.md`):
EAC V1.8, the same disc, drive and offset (+667), secure mode with Test & Copy,
C2 not used, and the same `wavpack.exe -h -m` encoder as the June run. No `.cue`
was saved with it.

| Track | Test CRC | Copy CRC | Baseline | AccurateRip v2 | CTDB |
|---|---|---|---|---|---|
| 3 | `80035387` | `2AC1F945` | `59D352DD` | cannot be verified (`36776BF1`, database `96DF8C22`) | 1426 of 1528 differ in 2 samples at 04:04.68 |
| 4 | `1D0079A1` | `60D796AE` | `60D796AE` | accurately ripped | accurately ripped |
| 5 | `E0036697` | `6902BCF0` | `E0036697` | cannot be verified (`268CCD94`, database `BCF4E815`) | 1426 of 1528 differ in 6 samples at 02:24.59 and 02:24.72 |

The other eleven tracks match the baseline and AccurateRip at confidence 200. EAC
still printed **"No errors occurred"**: its summary counts read errors, not
verification. Track 4's Test and Copy passes disagreed and the Copy pass was the
right one. On this drive, the five-rip run of the fork's `.31` read track 3 right in
all five rips and verified track 5 in every rip, so this re-rip is where Platterpus
did better than EAC (`docs/eac-parity.md` G.7).

**What was changed from the file EAC wrote, and only this.** The owner chose to hide
their Windows user folder: every `Filename` line's `C:\Users\<their name>\Music\`
reads `C:\Users\<name>\Music\` here, 28 lines (14 tracks, and the file holds
the whole log twice, as EAC appended it a second time; the two copies are identical).
Every CRC, verdict and setting is as EAC wrote it. **EAC's own log checksum no longer
verifies** on this copy, because the checksum covers the text that was changed. The
file EAC wrote, which the owner keeps, is 33,554 bytes with sha256
`a83dd4f43932b5a09c570daa209ea38117f3bbcba92b00b23a1c05fd5c0d38ab`; this copy is
33,498 bytes with sha256
`76e58eb0e8eae28396d4e343cdf1aed4e5a1b9d75eabbe801b1793c175b884c3`. It stays UTF-16
LE with its BOM and CRLF, like the June logs.

### `cyanrip_flac/` — 12/14 🟡

Real cyanrip 0.9.3 rip, same disc/drive/offset, captured 2026-06-27. The
comparison matches EAC's per-track **Copy CRC** against cyanrip's **EAC CRC32**
(cyanrip computes the EAC-style CRC, so they are directly comparable). **TOC is
identical** — every start/end sector matches EAC exactly. Both rips report
AccurateRip confidence 200 where they verify.

Two tracks differ:

> **Status (2026-10-07): track 5 is not "the disc".** A later secure re-read on the
> same drive converged on `C96464AB`, which AccurateRip verifies (v2 `BCF4E815`,
> confidence 200, the value EAC's own log says AccurateRip returned). EAC's
> `E0036697` is the unverified read. Measured over all 18 committed rips:
> `docs/eac-parity.md` Part A, TL;DR item 1. The notes below are the dated record.

- **Track 5 — the disc, not the ripper, and a tie.** EAC *also* could not verify
  track 5, and its CTDB pass shows track 5 "Differs in 3 samples @02:24:59".
  cyanrip rates it partially accurate via the AccurateRip offset-450 check. Both
  rippers hit the same ~3-sample spot and resolved it differently.
- **Track 3 — a genuine cyanrip ↔ EAC divergence** at the time: EAC matched the
  main AccurateRip database at confidence 200, cyanrip matched only offset-450.
  Superseded by `cyanrip_mp3/` below, which got track 3 right.

### `cyanrip_mp3/` — 13/14, better than the FLAC reference 🟡

Real MP3-output rip, same disc/drive/offset, 2026-06-27. **Note the log says
`Outputs: flac` and the cue references `.flac`** — that is the transcode-always
model (KDD-22): cyanrip always extracts to FLAC and the GUI derives MP3 from it,
so this log *is* the FLAC extraction record and the MP3s are a lossy derivative of
the same verified samples. The extraction CRCs are the proof.

- **Track 3 matches EAC exactly (`59D352DD`)**, where the earlier cyanrip FLAC run
  missed it — **confirming that divergence was transient and a re-rip resolves
  it.**
- **Track 5 is genuinely unstable:** three rips, three different CRCs (EAC
  `E0036697`, cyanrip-FLAC `4065BECC`, cyanrip-MP3 `6902BCF0`), and EAC could not
  verify it either. Repair-class tooling (CUETools/CTDB) or a cleaner disc is the
  only path to a verified track 5. *(Not so: see the 2026-10-07 status note above.)*

### `cyanrip_fork_flac/` — 14/14, the fork's whole-disc rip ✅

A 2026-08-04 rip by the Platterpus fork of cyanrip (`platterpus-fork-g9003e6f`) on
the same disc, drive and offset: every Copy CRC equals EAC's, and all ten of EAC's
`Pre-gap length` rows match. Its own README says what it proves and what reading
it caught, and `tests/test_fork_rip_eac_parity.py` reads these files. Read its
track-5 result with the 2026-10-07 status note above: it matches EAC's
`E0036697`, which is not AccurateRip's value.

### `cyanrip_wav/` — pending ⬜

Empty until a cyanrip WAV rip matches the baseline (WAV is lossless, so the target
is the same per-track `Copy CRC`). Priority 2, after FLAC.

### The previous backend's row — historical, permanently empty

The ripper Platterpus used before cyanrip was removed as a backend on
**2026-06-30 (KDD-18)** before reaching any parity proof, so its row will stay
empty (its three planned directories were never created). Retained as the
record of the originally-planned backend×format matrix.

### Replacing an imperfect rip

Clean the disc around the failing tracks, re-rip with EAC in **Test & Copy** mode
until all 14 match, then overwrite that directory's `.log` and `.cue`. Keeping
WavPack for the WAV slot is fine — the maintainer's call.

## How to add a parity proof (when a backend reaches it)

1. Rip the **same disc** (*The Police — …: The Classics*, AccurateRip offset
   +667 on the BDR-209D) with the backend, in the format you're proving.
2. Run the parity checker against the EAC baseline:
   ```
   python3 scripts/eac_parity.py \
       output_reference/EAC_flac/eac_baseline_police_classics.log \
       path/to/the/backend/Album.log
   ```
   It prints a per-track PASS/FAIL table and exits 0 only on full parity. (It
   auto-detects EAC, cyanrip and legacy-format logs; the comparison logic is
   `platterpus.parity`.) It first says who wrote the baseline, from the
   baseline's own first line, and it **refuses one of Platterpus's own
   EAC-compatible exports as the baseline** (exit 2): a rip always matches our
   own export of it, so that "parity" would prove nothing. Details:
   `docs/eac-parity.md`, P1.
3. When it passes, drop the backend's `.log` (and `.cue`) into the matching
   directory above, and tick the task in `TASKS.md` with the date + result
   ("14/14 Copy CRCs match EAC").

That commit is the durable evidence the backend is bit-perfect against EAC.

> A second, unrelated EAC sample log (*Shark Tale* soundtrack) lives in
> `../tests/fixtures/rip_log_eac_reference.log`; it's a format-reference sample for `docs/eac-parity.md`
> (not parsed by any test), not a parity baseline.

---

*Last updated for Platterpus v0.7.141.*
