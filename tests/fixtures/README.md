# Test fixtures

Test data files consumed by `tests/test_*.py`. These are NOT pytest
fixtures — pytest fixtures (the `@pytest.fixture` kind) live in
`tests/conftest.py` and `tests/test_*.py` files themselves.

Each file here is a stable input that exercises one parser or one
adapter. Files are named `<subject>_<scenario>.{txt,log}`:

- `drive_list_*.txt` — parsed by `parsers/drive_list.py`
- `cd_info_*.txt` — parsed by `parsers/cd_info.py`
- `rip_log_*.log` — parsed by `parsers/rip_log.py`

The primary `rip_log_legacy_format.log` is a real log in the **legacy log
format** — the one written by the ripper Platterpus drove before cyanrip
(KDD-18), which Platterpus still reads so rips made before 2026-06-30 stay
readable. **Attribution, kept because it is owed:** the file was pulled verbatim
from the test suite of whipper-team/whipper (master), the project that wrote the
format; the commit is referenced inside the file's "Log created by" line. Its
content is left exactly as published — a real artifact edited to read neutrally
would no longer be real. Renamed from its original fixture name on 2026-09-24. The `rip_log_eac_reference.log`
is hand-authored from public EAC log documentation and exists only
as a reference for the format comparison in `docs/eac-parity.md`
— it is NOT consumed by any parser.

When real-world output differs from a fixture, update the fixture here and
regenerate the affected tests (as the T32 smoke test did in 2026-05).

## eac_baseline_police_classics.log / .cue (added 2026-06-12)

**The hardware parity baseline** (a real EAC V1.8 rip of the maintainer's
Police disc) lives in `output_reference/EAC_flac/`; `output_reference/README.md`
(that directory has no README of its own) is the canonical account (provenance, rip
settings, and the disc's known track-3/track-5 quirks). One warning repeated
here because it bites tests directly: the log is stored in EAC's **native
UTF-16/CRLF** — read it via `platterpus.parity.decode_log_bytes`, never
`read_text("utf-8")` (a UTF-8 copy once hid a real decoding bug in the parity
checker).

## rig_first_reads.tsv (added 2026-12-24)

**How fast the test rig's drive really read, one line per rip**: every first pass
in the reports filed on the `evidence` branch for rounds 36 to 46 (cyanrip fork
builds `.26` and later), as its tracks, seconds of audio, seconds of reading,
the whole rip's seconds, and how many tracks it read again. `tests/test_rip_estimate.py` works out the
estimate's stand-in speed and its range from it (TASKS R172, R194). Written by
`python3 scripts/refresh_run_estimate.py --first-reads <folder>`, whose docstring
says how to unpack the reports; regenerate it with that, never by hand. It is a
table and not the 255 reports themselves because those are several megabytes and
only seven numbers of each are used.

## rig_cache_checks.tsv (added 2026-12-24)

**How long each filed drive cache check took on the test rig**, oldest first: the
report, the Platterpus version and the seconds of its `cache-probe` step, for every
finished one in the script reports on the `evidence` branch up to 2026-12-23. A check
that was blocked is left out. `tests/test_uiscript_step_costs.py` holds the run
estimate's price for that step to the last 20. To add one, take the step whose
`source` is `cache-probe` from the new run's script report (`elapsed_s`).

## rig_step_times.tsv (added 2026-12-28)

**What every step of the filed test runs took** on the test rig, since round 45: one
row for each script report and verb, with how many finished and each one's seconds.
Steps that were skipped or blocked are left out, and `cyanrip` is split by what it was
asked for (`-I` a look, `-f` the offset search, `-l` a read). It is a table because the
fourteen reports are 20 MB and only this is used. `tests/test_uiscript_step_costs.py`
holds every price in the run estimate to it, and fails when a script report named in
`docs/evidence-manifest.tsv` is not in it (TASKS R473). Written by
`python3 scripts/refresh_run_estimate.py --step-times <folder>`; never by hand.

## cyanrip_cancelled_at_track_one.log (added 2026-09-11)

**A real cyanrip log from a rip cancelled during track 1**, lifted verbatim from
the 2026-09-11 acceptance run's §I (`cancel me …`, ripper
`platterpus-fork-gddc1e8c`). It is here because §I's shape cannot be reconstructed
from any other fixture we hold: the cancel lands before the first track block is
written, so the log carries a completion footer (`Rip completed:  no (interrupted
by SIGTERM, 0 of 14 tracks)`), an `Interrupted at:` line, a valid `Log FUN512:`
signature — and **zero track blocks**.

That combination is the whole point. `expect-log-well-formed`'s floor was *"at
least one track block"*, and every stand-in the verb had been tested against was a
completed 14-track rip, so the floor never met the case the section exists for and
failed a correct archival record on hardware. *What does my stand-in do that the
real thing does not.*

It is text (rule #8: logs and CRCs travel, audio never does) and carries no home
paths — its `Invoked as:` line names the in-container `/usr/local/bin/cyanrip`.
Do not "tidy" it: it is evidence, and a hand-edited log proves nothing.

## cyanrip_fork_diagnostics10_interrupted.json (added 2026-10-21)

**The fork's interrupted-rip `-j` record for `.25`** (`cyanrip-diagnostics/10`),
byte for byte from `cyanrip@5f1d036:docs/sample-interrupted.diagnostics.json`
(sha256 `b3c2c9fc691614905b4d8742e4963c0f1b0b92cb5b8e3cbca0a894bb035e9598`). It is a
copy because no `/10` record is committed under `docs/handshake/inbound/artifacts/`
(the note below), so the one place to read it from is the fork's own tree. `tests/test_error_positions.py` reads it for the two states a real run gives
the per-track `error_positions`, `error_positions_dropped` and `paranoia_all_reads`:
a track read with nothing reported, and tracks never read, all three null. Its
`invocation` line is the fork's build path, not anyone's home folder. Do not edit it.

## cyanrip_fork_diagnostics13_golden.json (added 2026-11-05)

**The fork's golden-reference `-j` record for `.30`** (`cyanrip-diagnostics/13`),
byte for byte from `cyanrip@40dc64d7:docs/golden-reference.diagnostics.json`
(sha256 `0e3796c84154102f8f0c91f699c1759a737ee9d4646fd3b8136a6b37c4290233`). A copy
for the reason the `/10` record above is one: no `/13` record is committed under
`docs/handshake/inbound/artifacts/` yet. It is the first record carrying `/13`'s two
additions as a build writes them: each track's `reads`, one read kept, read 3
times, `file` null, and `drive_declared` null, since a disc image has no drive to
ask. `tests/test_round38_dot30_reads.py` reads it. Its `invocation` line is the
fork's build path, not anyone's home folder. Do not edit it.

## cyanrip_fork_diagnostics13_golden_5cc1c6b3.json (added 2026-11-05)

**The same golden record as published with `.30`'s vendor settings query**, byte for
byte from `cyanrip@5cc1c6b3:docs/golden-reference.diagnostics.json` (sha256
`5919e84b1610ea4ce3f54b50988d8ece66f6bcd9850f2ccb30f0ba06771631c6`), the tree that
adds `--read-vendor-settings` and `drive_declared.vendor_settings`. It differs from
the `40dc64d7` copy above only in its version, `vcs` and times: an image is no drive,
so `drive_declared` stays null and no vendor query is sent (their
`tests/rip_images.py`, `sc_vendor_settings`). Kept beside the older copy so a test
can show both read the same. `tests/test_round38_dot30_vendor_settings.py` reads it.
Do not edit it.

## cyanrip_fork_diagnostics14_golden.json (added 2026-11-16)

**The fork's golden-reference `-j` record for `.33`** (`cyanrip-diagnostics/14`),
byte for byte from `cyanrip@57cbf654:docs/golden-reference.diagnostics.json`, the
commit that published `.33` (sha256
`4531e68e7aaec972ceaf2a6bc0f0e0d589f3c3b58a737e16396a64515f397d2f`, 15,558 bytes;
`vcs` `965ca8b`, the build that made `.33`'s provider contract). `/14` adds
`drive_declared.read_performance` (their round 41 lap 1 S4), and an image is no
drive, so `drive_declared` is null here as in the `/13` copies above.
`tests/test_round41_dot33_record.py` reads it through both of our readers that
recognise a record by its schema prefix. Its `invocation` line is the fork's build
path, not anyone's home folder. Do not edit it.

## cyanrip_fork_diagnostics15_golden_dot37.json and cyanrip_fork_golden_reference_r44_dot37.log (added 2026-12-03)

**The fork's golden reference for `.37`**, the `-j` record and the log, byte for byte
from `cyanrip@a815ed3:docs/golden-reference.diagnostics.json` (sha256
`5f5199490a68327ea0ea000d4b40e55d625abfeefa421eefdc90056afc2d0887`, 16,412 bytes) and
`docs/golden-reference.log` (sha256
`3bd06ccbed80c76219a7a32acba54a521338742ed549fc35c441632c471711a4`, 10,075 bytes),
regenerated for `.37` at `071ff5e` ("Regenerate the golden reference and sample for
.37") and unchanged at the merge `a815ed3`; built at `g9c5590a`. The record is
`cyanrip-diagnostics/15`, each track carrying `failed_reads: []` and the three C2
keys `null`; the log prints `.37`'s `AccurateRip:` track rows, `Cover art not looked
up:` and `Output folder:  o`. `tests/test_round44_dot37_lines.py` reads both beside
`.35`'s pair below, each reworded line in both forms (our round 44 lap 4 S9). Their
`invocation` line is the fork's build path, not anyone's home folder. Do not edit
them.

## cyanrip_fork_diagnostics14_golden_dot35.json and cyanrip_fork_golden_reference_r42.log (added 2026-11-23)

**The fork's golden reference for `.35`**, the `-j` record and the log, byte for byte
from `cyanrip@5ff89ffa:docs/golden-reference.diagnostics.json` and
`docs/golden-reference.log` ("Regenerate the golden reference and sample for round
42's lap 1", carried by their lap 1's pull request, unchanged at `e665c9b`). Built at
`g0a062f8`, whose `src/` is `1280aa4`'s. The record is still
`cyanrip-diagnostics/14` with `.34`'s keys and `cdtext.language` null; the log prints
`.35`'s `Disc MCN:       none (libcdio returned none)`, an image having no MCN.
`tests/test_round42_dot35_lines.py` reads both, and inserts `.35`'s `Session gap:` line
into a copy of the log, since a one-session image prints none. Their `invocation`
line is the fork's build path, not anyone's home folder. Do not edit them.

## cyanrip_fork_diagnostics14_golden_dot34.json (added 2026-11-16)

**The fork's golden-reference `-j` record for `.34`** (`cyanrip-diagnostics/14`),
byte for byte from `cyanrip@d7385d18:docs/golden-reference.diagnostics.json`, the
commit that published `.34` (sha256
`f7a8eb505d84d692421b099a7ef32d330b8288e5329eeb4b287bb01ff4f44573`, 15,558 bytes;
`vcs` `3069c11`, the build that made `.34`'s provider contract, whose `src/` equals
`fb28088`'s). Their round 41 lap 3 says `.34` changes no record field, and this
record has the same keys as `.33`'s above; `drive_declared` is null, an image being
no drive. `tests/test_round41_dot33_record.py` reads it through the same two
readers. Its `invocation` line is the fork's build path, not anyone's home folder.
Do not edit it.

## ctdb_lookup_police_classics.xml (added 2026-10-21)

**The live CTDB answer for the reference disc**, byte for byte: the body of
`http://db.cuetools.net/lookup2.php?version=3&ctdb=1&fuzzy=0&metadata=none&toc=0:14487:28067:49920:72570:90642:109175:128757:145662:159237:178332:200862:224510:246527:268707`,
fetched 2026-10-21 02:41 UTC. The TOC is the one every Full-run log of the disc
looks up (the cyanrip fork report in `output_reference/cyanrip_fork_flac/` quotes
the same URL). 102 entries, 1,518 submissions, the strongest at 1,416, each with
14 per-track CRCs (`trackcrcs`). It holds CRCs and parity syndromes only, no
metadata (`metadata=none`) and no audio (rule #8).

`tests/test_ctdb_per_track.py` reads it beside EAC's three logs of the same disc
(`output_reference/EAC_*`) to check the per-track CRC definition and the counting
against measured data (TASKS R43). The database grows; this file is the state of
2026-10-21, so a test that counts submissions counts these, and a refetch is a
deliberate change that re-reads those numbers.

## Handshake artifacts are NOT copied in here (note added 2026-08-21)

A test that needs a real cyanrip log from a handshake round reads it **from
`docs/handshake/inbound/artifacts/`**, not from a copy placed here.

Written down because the copy was made and then deleted the same hour:
`tests/test_fork_album_loudness_r12.py` needed the round-12 golden reference and
interrupted sample, and both were *already* committed under that directory,
byte-identical. A second copy under `tests/fixtures/` would have been the same
artifact at the same value in two places — two records of one fact, with nothing
saying which is current (Critical rule #7). Those files are also **correspondence**:
a byte-faithful record of what the fork sent, deliberately exempt from our doc
stamps, so duplicating one risks the copy drifting from the record.

Read them at the path, and strip any delivery header the artifact itself
documents (the interrupted sample carries one) at read time.

---

*Last updated for Platterpus v0.7.144.*

## attestation_v0660.sigstore.json + sigstore_trusted_root_20260925.json (added 2026-09-25)

**A real release's build attestation, and the trust root that verifies it.** The
bundle is the Sigstore attestation GitHub holds for the v0.6.60 AppImage (SHA-256
`dbd7aacd5ab705449a2d99d217d1e6a3bc57bc8725702d6777efd1315bcdd526`), fetched from
`api.github.com/repos/rmccann-hub/Platterpus/attestations/sha256:<digest>` and
stored compact. The trust root is Sigstore's production `trusted_root.json` as
refreshed over TUF the same day, identical to the copy inside `sigstore` 4.5.0.
Together they let `tests/test_update_attestation.py` verify a genuine release
**offline**, against the source artifact rather than against another run of our
code. Neither contains audio or anything private: both are published records of
public keys and a public build. Verification checks key validity at the time of
signing, not today, so these stay verifiable; replace them only to test a newer
bundle format.

## lap_language_round27_lap05.md (added 2026-09-26)

**Our round 27 lap 5, rewritten in LSL with our proposed amendments**
(`docs/handshake/outbound/artifacts/lsl-amendments-1.md`). It is an example, not a sent
lap: the real lap 5 is `docs/handshake/outbound/round-27-lap-05.md`, and that one is
unchanged. Every fact in it is the real lap's, and each citation names a commit, file
and line that `tests/test_lap_language.py` resolves against this tree. It is clean
with every amendment on, and LSL 1 alone refuses exactly the 12 statements and 14
fields the amendments add. It lives here,
not under `docs/handshake/`, so that no gate ever reads its header as a lap.


## fork_release_manifest_7677b3f.json (added 2026-09-30)

The cyanrip fork's `release-manifest.json` exactly as their tree held it at
`cyanrip@7677b3f5` ("Publish 0.9.4-rc2+platterpus.19 at 174a134, stable"): sha256
`604da9a7…`, 1,134 bytes, pinned by `tests/test_handshake_pin_under_review.py`. It is
the record that named `.19` as the build under review before any handshake lap did
(the operator had the fork hold its round 30 lap 1; the lap, filed since, names the
same commit, and is the source now). Read by that file and by
`tests/test_ripper_manifest.py`'s release-sequence check. Not edited: a new manifest
is filed beside it under its own commit's name.

## fork_release_manifest_b62650d.json (added 2026-10-06)

The cyanrip fork's `release-manifest.json` exactly as their tree held it at
`cyanrip@b62650d` ("Publish 0.9.4-rc2+platterpus.20 at 5704062, beta"): sha256
`3515e79d…`, 1,135 bytes, pinned by `tests/test_handshake_pin_under_review.py`. The
first filed manifest whose channels SPLIT: `beta` names `5704062` (`.20`,
`release_seq` 30, `handshake_round` 30, `round_closed: false`) and `stable` still names
`174a134` (`.19`). It names `.20` as the build round 30's closing run reviews; the
fork's round 30 lap 13 names the same commit and keeps `174a134` as the round's pin.
Read by the same two files as the manifest above. Not edited.

## fork_release_manifest_9b99446.json (added 2026-12-03)

The cyanrip fork's `release-manifest.json` exactly as their tree held it at
`cyanrip@9b99446`, the merge of their #162, which published `.37` ("Publish
0.9.4-rc3+platterpus.37 at a815ed3, beta", 2026-12-02, while round 44 was open):
sha256 `dd3fb847…`, 1,135 bytes, pinned by
`tests/test_handshake_pin_under_review.py`. Beta names `a815ed3` (`.37`,
`release_seq` 52, `handshake_round` 44, `round_closed: false`); stable names
`1280aa4` (`.35`) at `release_seq` 50. Round 44's closing pin, named so by the
fork's round 44 lap 5 under their owner's override. Not edited.

## fork_release_manifest_767ebc0.json (added 2026-11-30)

The cyanrip fork's `release-manifest.json` exactly as their tree held it at
`cyanrip@767ebc0`, the commit that published `.36` ("Publish
0.9.4-rc3+platterpus.36 at ed95bf2, beta", 2026-11-30, after round 43 closed):
sha256 `26c43a64…`, 1,134 bytes, pinned by
`tests/test_handshake_pin_under_review.py`. Beta names `ed95bf2` (`.36`,
`release_seq` 51, `handshake_round` 43, `round_closed: true`); stable names
`1280aa4` (`.35`) at `release_seq` 50. Round 44's subject, read as such because
it was published on a closed round's authority. Not edited.

## fork_release_manifest_d7dfec93.json (added 2026-11-23)

The cyanrip fork's `release-manifest.json` exactly as their tree held it at
`cyanrip@d7dfec93`, the commit that published `.35` ("Publish
0.9.4-rc3+platterpus.35 at 1280aa4, beta", 2026-11-17, while round 41 was open):
sha256 `4c37f896…`, 1,135 bytes, pinned by
`tests/test_handshake_pin_under_review.py`. Beta names `1280aa4` (`.35`,
`release_seq` 47, `handshake_round` 41, `round_closed: false`); stable names
`edb73dd` (`.32`) at `release_seq` 44, `round_closed: true`. Their tip has since
moved `.34` to stable at 48 and republished `.35` on beta at 49 (`cyanrip@e43efd3`).
Round 42's subject from their lap 1; `tests/test_ripper_manifest.py` reads it to hold
that a beta rig on `.34` is offered `.35` and one on `.35` is current. Not edited.

## fork_release_manifest_d7385d18.json (added 2026-11-16)

The cyanrip fork's `release-manifest.json` exactly as their tree held it at
`cyanrip@d7385d18`, the commit that published `.34` ("Publish
0.9.4-rc3+platterpus.34 at fb28088, beta"; unchanged at their tip `c308a5fd`):
sha256 `8944c021…`, 1,135 bytes, pinned by
`tests/test_handshake_pin_under_review.py`. Beta names `fb28088` (`.34`,
`release_seq` 46, `handshake_round` 41, `round_closed: false`); stable names
`edb73dd` (`.32`) at `release_seq` 44, `round_closed: true`. Round 41's subject from
their lap 3 (S9), accepted on our owner's word of 2026-11-16;
`tests/test_ripper_manifest.py` reads it to hold that a beta rig on `.33` is offered
`.34` and one on `.34` is current. Not edited.

## fork_release_manifest_57cbf654.json (added 2026-11-16)

The cyanrip fork's `release-manifest.json` exactly as their tree held it at
`cyanrip@57cbf654`, the commit that published `.33` (unchanged at their tip
`3ebc5313`): sha256 `05b24ce8…`, 1,135 bytes, pinned by
`tests/test_handshake_pin_under_review.py`. Beta names `13bec0a` (`.33`,
`release_seq` 45, `handshake_round` 41, `round_closed: false`); stable names
`edb73dd` (`.32`) at `release_seq` **44**, republished there by `cyanrip@f9fdd1a7`
after first publication as 43: the first manifest in which one commit carries a
second number, which `tests/test_ripper_manifest.py` reads to hold that a rig on
`edb73dd` is not offered its own build again. Round 41's subject. Not edited.

## fork_release_manifest_a3f7043.json (added 2026-10-26)

The cyanrip fork's `release-manifest.json` exactly as their tree held it at
`cyanrip@a3f7043`, the commit that published `.27` (unchanged at the merge of their
PR #61, `52501ed`): sha256 `c29953e0…`, 1,135 bytes, pinned by
`tests/test_handshake_pin_under_review.py`. Beta names `5aeefc4` (`.27`, `release_seq`
38, `handshake_round` 36, `round_closed: false`); stable names `891c79e` (`.23`,
`release_seq` 34, round 34 closed). Round 36's subject from 2026-10-26, to which the
round's pin moves on the owner's word of that day. Not edited.

## fork_release_manifest_a085d19.json (added 2026-10-21)

The cyanrip fork's `release-manifest.json` exactly as their tree held it at
`cyanrip@a085d19`, the commit that published `.26` (unchanged at the merge of their
PR #57, `32d17db`): sha256 `5176d2d4…`, 1,135 bytes, pinned by
`tests/test_handshake_pin_under_review.py`. Beta names `ca0f097` (`.26`, `release_seq`
37, `handshake_round` 36, `round_closed: false`); stable names `891c79e` (`.23`,
`release_seq` 34, round 34 closed). Round 36's subject, to which the round's pin moves
on the owner's word of 2026-10-21. Not edited.

## fork_release_manifest_44d3cf3.json (added 2026-10-19)

The cyanrip fork's `release-manifest.json` exactly as their tree held it at
`cyanrip@44d3cf3`, the commit that published `.25`: sha256 `3ddacfff…`, 1,135 bytes,
pinned by `tests/test_handshake_pin_under_review.py`. Beta names `5f1d036` (`.25`,
`release_seq` 36, `handshake_round` 35, `round_closed: false`); stable names `891c79e`
(`.23`, `release_seq` 34, round 34 closed). Round 35's subject from their lap 15, which
moved the round's pin from `.24` on the operator's override of R4. Not edited.

## fork_release_manifest_40d319c.json (added 2026-10-16)

The cyanrip fork's `release-manifest.json` exactly as their tree held it at
`cyanrip@40d319c`, the commit that published `.24`: sha256 `170dc9d7…`, 1,135 bytes,
pinned by `tests/test_handshake_pin_under_review.py`. Beta names `93afa15` (`.24`,
`release_seq` 35, `handshake_round` 35, `round_closed: false`); stable names `891c79e`
(`.23`, `release_seq` 34, round 34 closed). Round 35's subject. Not edited.

## fork_release_manifest_b06d20e.json (added 2026-10-15)

The cyanrip fork's `release-manifest.json` exactly as their tree held it at
`cyanrip@b06d20e`, the merge that published `.23`: sha256 `cbf2fc91…`, 1,135 bytes,
pinned by `tests/test_handshake_pin_under_review.py`. Beta names `891c79e` (`.23`,
`release_seq` 33, `handshake_round` 34, `round_closed: false`); stable stays `200530e`
(`.22`). Round 34's subject. Not edited.

## fork_release_manifest_ca27b95.json (added 2026-10-12)

The cyanrip fork's `release-manifest.json` exactly as their tree held it at
`cyanrip@ca27b95`, the commit their round 32 lap 1 S4 cites: sha256 `2b16256d…`,
1,136 bytes, pinned by `tests/test_handshake_pin_under_review.py`. Both channels name
`200530e` (`.22`, `release_seq` 32, `handshake_round` 32, `round_closed: false`),
published under protocol v8 §6b while round 32 was being opened, so it is round 32's
subject. Not edited.

## fork_release_manifest_edf6b2c.json (added 2026-10-07)

The cyanrip fork's `release-manifest.json` exactly as their tree held it at
`cyanrip@edf6b2c` ("Publish 0.9.4-rc2+platterpus.21 at ca3f3ea, stable"): sha256
`1990c02e…`, 1,134 bytes, pinned by `tests/test_handshake_pin_under_review.py`. Both
channels name `ca3f3ea` (`.21`, `release_seq` 31, `handshake_round` 30, `round_closed:
true`), published after round 30 closed, so it is round 31's subject; its `src/` is
byte-identical to `5704062`'s, the `.20` round 30's closing run tested. Not edited.

## round14lap16platterpus.md (moved here 2026-10-06)

**A real transport envelope we sent**: one file wrapping our round 14 lap 16 and that
day's `fullacceptance.txt` between column-0 delimiters, each part with its own sha256.
It is the envelope protocol §5a's content rule was written from, and
`tests/test_round_digest.py` reads it to prove that rule excludes a real envelope by
what it says rather than by its name; `tests/test_handshake_file_naming.py` reads it
for the same property and for its envelope detector.

It was committed at `docs/handshake/outbound/` from `f3b60a0a` until 2026-10-06, when
every committed envelope was retired from that tree (`docs/handshake/README.md` →
*Retired transport envelopes*). It was **moved** here with `git mv`, not copied, so the
note above about handshake artifacts does not apply: this is the only copy in the tree,
and keeping it under `docs/handshake/` is exactly what was retired. Byte-exact: sha256
`d1638917…`, 61,827 bytes, pinned in `tests/test_round_digest.py` against the
provenance table. Do not edit it; it is evidence of what we sent.
