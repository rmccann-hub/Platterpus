"""Where the Platterpus fork of cyanrip comes from, and how to build it.

Platterpus depends on a *forked* cyanrip. Everything the archival log claims
beyond stock cyanrip's output — per-track pre-gap length and provenance, sample
peak, per-track extraction speed and elapsed time, the ``Rip completed:`` footer,
the ``Invoked as:`` line — comes from that fork, and the whole
``docs/cyanrip-handshake.md`` process exists to keep the two halves in step. So
"which cyanrip is installed" is not a preference; it is the difference between a
log that can reach EAC parity and one that cannot.

Until this module existed the fork was installed **by hand, from a terminal**,
which broke the project's zero-terminal bar (KDD-17) in the one place it matters
most, and — as the maintainer discovered by reading the dependency dialog — left
no in-app path to a fork install at all. The one-time setup wizard installs the
stock COPR package first (fast, GPG-signed, and it drags in every runtime
library the fork also needs), then this step builds the fork over it.

**Why build from source rather than package it.** The fork is a moving pin
tracked by a bidirectional handshake, not a release. Packaging it would add a
second release process and a second thing to keep in step with the handshake;
building the pinned commit means the binary can never be newer or older than the
commit both sides verified.

**Why the stock package stays.** If the source build fails — no network, a
missing devel package, a compiler change — the user is left with a *working*
ripper rather than none. The fork step is additive and its failure is reported
as "you are on stock cyanrip", which is exactly true and exactly recoverable.

Everything here is data and pure argv construction: no subprocess, no Qt. The
step engine in :mod:`platterpus.deps.host_setup` runs what this module returns,
so the plan can be asserted in tests without a container.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from platterpus.cyanrip_cli import VERSION_BANNER_SNIPPET

# --- Provenance: the one place the pin is written ---------------------------
#
# Changing the pin is a handshake event, not an edit: per CLAUDE.md's deviation
# policy, switching the container to a new cyanrip pin while a handshake round
# is open requires asking first. A test asserts this value matches the pin named
# in the newest closed round under `docs/handshake/`, so the code and the record
# cannot drift apart silently.

#: The fork's clone URL. HTTPS rather than SSH: the wizard runs unattended and
#: must not depend on the user having a key agent.
FORK_REPO_URL: Final[str] = "https://github.com/rmccann-hub/cyanrip.git"

#: Upstream cyanrip, the project the fork is a fork of. Nothing at run time
#: clones it; the bill of materials names it as the fork's ancestor
#: (`scripts/bommap/ripper_entries.py`), and this is where it reads it.
UPSTREAM_REPO_URL: Final[str] = "https://github.com/cyanreg/cyanrip"

#: The branch the fork's work lands on. Cloned by name, then detached onto the
#: pin — the branch alone is a moving target and would silently install
#: unverified work.
FORK_BRANCH: Final[str] = "platterpus-fork"

#: The handshake-verified commit, the build the newest closed round approved
#: (the history below starts at round 6's release **r2**). Short form
#: because that is what ``git rev-parse --short HEAD`` bakes into the banner, and
#: matching the two by eye is part of verifying an install.
#:
#: **A commit, never a tag, and that is not a style preference.** The fork ships
#: annotated release tags, but its environment's git proxy refuses tag pushes
#: (HTTP 403), so ``git ls-remote --tags origin`` returns nothing — no release tag
#: has ever reached the remote. A wizard that cloned a tag would fail on a ref
#: that does not exist. They told us rather than letting our pin-agreement test
#: discover it, which is the handshake working.
#:
#: **Not** ``ad65a24``, which round 6 asked for and round 6b withdrew hours later:
#: at that commit, ripping a BIN/CUE, NRG or cdrdao *disc image* at any paranoia
#: level above 0 returned one correct sector followed by silence — 99.7% of
#: samples zeroed, reported as ``Ripping errors: 0``. The defect is inherited from
#: upstream (``c431d58`` set paranoia's cachemodel, which doubles as its ``c_block``
#: read-chunk size, to 1 sector for image drivers), so every earlier fork build and
#: stock upstream carry it equally. **Real drives were never affected** — the
#: override applies only to the three image drivers — so no disc ripped on the rig
#: is in question. The fix — cachemodel 16 — landed at ``22de22f``.
#:
#: **``2f950c8`` (r2) is also superseded**: round 7 §0 retracted r2's read-liveness
#: heartbeat, which never fired because it was emitted from libcdio-paranoia's
#: status callback — silent in exactly the case it existed for, since a drive
#: grinding on a bad sector blocks inside a single SCSI command and paranoia never
#: calls back. r3 moves it to its own thread. We never consumed that heartbeat (our
#: own stall detection is independent and demonstrably fired on the same stalls), so
#: this is a correctness improvement for them rather than a fix we needed.
#:
#: **The pin decides the banner, which is the release identity.** ``vcs_tag`` bakes
#: in ``git rev-parse --short HEAD``, and no tag from this fork has ever reached the
#: remote (the git proxy refuses tag pushes; they re-probed it in round 7). So the
#: commit SHA is the only resolvable release identifier, and the pin is an
#: *identification* choice as much as a code one.
#: **Moved to the round-7 release on 2026-08-07, when round 7 closed** (both
#: verdicts GO, laps 38/40). It names the *released* commit `422d12a`, not the
#: approved pin `104f6d4`, and that distinction is deliberate and recorded in our
#: lap 40 §A rather than left in a constant:
#:
#: * `104f6d4` is what the round approved, and `HANDSHAKE-PIN` still says so on
#:   both sides.
#: * `422d12a` is the release built from that code — `git diff 104f6d4 422d12a --
#:   src/` is empty on their side, and we verified the consequence rather than the
#:   claim: all twelve `EAC CRC32`/`Accurip` lines of their regenerated golden
#:   reference are byte-identical to the `104f6d4` one we hold.
#:
#: **Why not simply install the approved pin.** cyanrip bakes its handshake state
#: in at build time. `104f6d4` was built while round 7 was open, so every log it
#: writes says `round 7 lap 33 OPEN, verdict HOLD -- NOT a released build` — we
#: have one, from the J1 rip. That was true when it compiled and is false now.
#: Shipping a stable Platterpus whose every archival record carries that sentence
#: is the worse of the two errors.
#:
#: **Corrected `422d12a` → `ddf7ac3` on 2026-08-07, hours after v0.6.4 shipped.**
#: The fork withdrew `422d12a` as the build to fetch: it **fails 2 of its own 33
#: tests**, because it bumps the version to `+platterpus.5` while its in-tree
#: golden reference and provider contract still describe `beta.8`. Verified here
#: rather than accepted — at `422d12a` the reference banner reads
#: `0.9.4-rc1+platterpus.5-beta.8 (platterpus-fork-g92ceeed)` against a
#: `+platterpus.5` build; at `ddf7ac3` both agree.
#:
#: **The binary is fine either way** — `422d12a` produces a correct program with
#: the right version and the right `Handshake:` line, and no rip made with it is
#: suspect. The failure is only visible to someone who *builds from source and
#: runs the suite*, which — because our wizard builds from source — is every one
#: of our users. That is why it is a correction and not a footnote.
#:
#: `git diff 104f6d4 ddf7ac3 -- 'src/*.c' 'src/*.h'` is empty, so this is still
#: the approved code; `HANDSHAKE-PIN` has not moved and stays `104f6d4`.
#:
#: **The rule both projects took from it:** choose the released commit *after* the
#: derived artifacts agree, never at the version bump. Bump-then-regenerate
#: guarantees one commit exists whose own suite fails.
#: **Rolled forward to `d9c058c` on 2026-08-26, when round 14 CLOSED with GO/GO.**
#: That is the post-close step the cycle turns on: the pin a closed round approved
#: becomes the production pin, and the next round reviews what both sides then
#: release. Permitted because the round is closed — the deviation policy forbids
#: moving it only while one is OPEN.
#:
#: The gate that should have demanded this roll passed instead, and the reason is
#: worth keeping: it asserted `FORK_PIN in text` against the verification file, a
#: bare substring, and round 14's verification discusses `ddf7ac3` at length
#: *because it was the wrong value* — nine laps of our `HANDSHAKE-OUR-PIN`. So the
#: check was satisfied by the defect it existed to catch. It now reads the
#: declared `HANDSHAKE-PIN:` field.
#:
#: **Rolled forward to `978f9b0` on 2026-09-06, when round 15 CLOSED with GO/GO.**
#: Their lap 14 is the closing lap and declares `HANDSHAKE-PIN: 978f9b0` with
#: `HANDSHAKE-VERDICT: GO` and `HANDSHAKE-PEER-VERDICT: GO`; `handshake.py --status`
#: reports round 15 CLOSED. Same post-close step as round 14 above, and permitted
#: for the same reason — the deviation policy forbids moving the pin only while a
#: round is OPEN.
#:
#: The pin did not move for the whole of round 15, which is S-15 working: the
#: hardware evidence that closed it (an eight-rip acceptance bundle) was gathered on
#: this exact build, so the artifact and the approval describe the same binary.
#: Their lap 14 notes their tree has since moved past it — those are round-16 fixes
#: and none is part of this close.
#:
#: **Rolled forward to `fe4d2c4` on 2026-09-12, when round 17 CLOSED with GO/GO —
#: and this is the first roll in three rounds, because the two before it approved
#: builds nobody could install.** Round 16 approved `a9aedf0` and round 17 approved
#: `fe4d2c4`; the pin could not move to the first because the fork never published
#: it, and `release_seq_for_commit("a9aedf0")` is still `None` today, which is *not
#: determined* rather than a gap. `fe4d2c4` is different: their §5 step 2 published
#: it, and `release-manifest.json` resolves **both** channels to it at `release_seq`
#: 22 with `round_closed: true`.
#:
#: **The roll is not bookkeeping — it was a live defect the moment they published.**
#: `approve_ripper` keys the verdict on these constants, and the in-app update offer
#: keys on *their* manifest. Between their publish and this commit the two
#: disagreed: the offer would install `fe4d2c4` and every report, log and EAC export
#: made with it said `unapproved`. That is `docs/testing.md` §5.al arriving from the
#: other direction — the same two-surfaces-two-keys shape, with the roles swapped,
#: because last time *we* were ahead of them and this time they were ahead of us.
#: A closed round whose pin has not rolled is not a neutral state; it is a window in
#: which the approved build is stamped as unapproved.
#: **Rolled to `2cce60d` on round 22's close (2026-09-21).** Lap 4 named this as
#: the post-close step in its own `HANDSHAKE-PIN-POLICY` — *"`FORK_PIN` on our side
#: moves to `2cce60d` when this round closes and not before — that is the act a
#: close authorises, and it is separate from the close itself."* The roll is not
#: optional once the round closes: the comment above describes the window it would
#: otherwise open, where the approved build is stamped `unapproved` in every report,
#: log and EAC export we write.
#: **Rolled to `3e01bb3` on round 24's close on OUR gate (2026-09-23)** — our lap 2
#: `GO`, released that day, against their lap 1 `GO`. **This is earlier than our lap
#: 2's `HANDSHAKE-PIN-POLICY` said**, and the difference is recorded rather than
#: smoothed over: that lap promised the roll *"when round 24 closes on BOTH gates — on
#: your pre-committed next lap"*, while this file's own check
#: (`test_the_pin_is_the_one_the_newest_closed_handshake_round_verified`) binds the
#: constant to OUR gate's close and forbids waiting, for the reason the paragraph
#: above gives. The two disagree because the two gates close on different laps under
#: v5 — ours resolves their `none` peer source to our newer lap (§5b step 3), theirs
#: keeps the literal reading of "enumerated" until v6 — so "the round closed" named
#: two different laps. What our lap promised is kept where it matters to a user: the
#: RELEASE that ships this constant (0.6.54) waits for their lap 3. The wording fix
#: and the one-lap close are round-25 items (`TASKS.md`).
#: **Rolled to `df91ae7` (`+platterpus.15`) on round 26's close on OUR gate
#: (2026-09-24)** — our lap 5 `GO`, released on the maintainer's word, against their
#: lap 4 `GO`. The first pin approved on hardware from the round's own real test: the
#: acceptance run on 0.6.55 with `df91ae7` installed, 258 of 261, whose three
#: failures were one external stop of the container (`docs/testing.md` §5.br). Our
#: lap 5 said this commit would roll it, so this time promise and binding agree. As in
#: round 24 the fork's gate closes one lap later, on their lap 6; the RELEASE that
#: ships this constant (0.6.56) waits for that lap and for their `.16`.
#: **Rolled to `221a1df` (`+platterpus.16`) on round 27's close on OUR gate
#: (2026-09-26)** — our lap 5 `GO`, released on the maintainer's word ("release the
#: lap when ready"), against their lap 4 `GO`. Round 27's evidence is a QUICK run on
#: 0.6.60 with `221a1df` installed, 206 of 320 steps with 0 failed and every skip
#: declined by the run size, standing in for the Full run by the operator's override
#: of R1 (`docs/handshake/artifactsround27/`). Our lap 5 said this commit would roll
#: it. The RELEASE that ships this constant (0.6.61) waits for their lap 6, their
#: `.17`, and their round 28 lap 1, so it carries `.17` as the next subject too
#: (the maintainer's choice, 2026-09-26: ship both together).
#: **Rolled to `e0471f4` (`+platterpus.17`) on round 28's close on OUR gate
#: (2026-09-28)** — our lap 9 `GO`, released on the maintainer's word ("announce
#: when ready"), against their lap 8 `GO`. Round 28's evidence is the FULL run on
#: 0.6.61 with `e0471f4` installed, 320 of 320 steps with none failed, errored or
#: skipped (`docs/handshake/artifactsround28/`). Our lap 9 said this commit would
#: roll it. The RELEASE that ships this constant is 0.6.63, our closing release.
#: **Rolled to `51cc789` (`+platterpus.18`) on round 29's close on OUR gate
#: (2026-09-29)** — our lap 4 `GO`, released on the maintainer's word ("Announce"),
#: against their lap 3 `GO`. Round 29's evidence is the FULL run on 0.6.63 with
#: `51cc789` installed through the app, 320 of 323 steps, the three failures being
#: screenshot steps of ours and none in a rip (`docs/handshake/artifactsround29/`).
#: Our lap 4 said this commit would roll it. The RELEASE that ships this constant is
#: 0.6.64, our closing release.
#: **Rolled to `174a134` (`+platterpus.19`) on round 30's close on OUR gate
#: (2026-10-07)**: our lap 16 `GO`, released on the maintainer's word ("you can
#: release when ready"), against their lap 17 `GO`, which restated lap 15's with the
#: agreed-change ledger it left out. `174a134` is round 30's DECLARED pin
#: (`HANDSHAKE-PIN` on every lap of the round), which R4 held fixed while `.20`
#: landed past it; R4's own words are that such fixes "ship in the release the close
#: authorises; the next round reviews them", so `.21`, cut from the closed tree with
#: `.20`'s source, is round 31's to review. Our lap 16's PIN-POLICY said `5704062`;
#: that contradicted R4 and this module's own rule, and the maintainer chose `.19`
#: (2026-10-07). `.19`'s logs say *released build*, where `.20`'s say *NOT a released
#: build*. Round 30's evidence on `.19` is its first Full run, on 0.6.65 with
#: `174a134` installed (`docs/handshake/artifactsround30/`, prefix `round30full`):
#: 316 pass and 7 fail, all seven screenshot steps of ours, and cyanrip verified all
#: eight of its logs. The RELEASE that ships this constant is 0.6.66: the maintainer
#: first held it for `.21` (published to both channels at `ca3f3ea` the same day; see
#: :data:`PIN_UNDER_REVIEW`), then chose to release it on `.19` with `.21` under review.
#: **Rolled to `ca3f3ea` (`+platterpus.21`) on round 31's close on OUR gate
#: (2026-10-11)**: our lap 5 `GO`, released on the maintainer's word ("release lap
#: 5"), against their lap 4 `GO`. `ca3f3ea` is round 31's declared pin and the build
#: of the pair it reviewed (v8 R8 point 1: a close approves the pair it reviewed, and
#: the consumer's pin moves only to that pair's provider build). Its evidence is the
#: 2026-10-07 Full run on 0.6.66 with `ca3f3ea` installed, 425 of 426 steps passing,
#: the one left being E2, which this drive cannot reach (`docs/handshake/artifactsround31/`).
#: `.21` was published to both of the fork's channels at `ca3f3ea` with
#: `round_closed: true`, so its logs say *released build*. Our first release after this
#: commit installs it by default.
#: **Rolled to `200530e` (`+platterpus.22`) on round 32's close (2026-10-14)**: our
#: lap 8 `GO`, released on the maintainer's word, against their lap 9 `GO`
#: (`docs/handshake/inbound/round-32-lap-09.md`, sha256 `2ba92839…`, released at
#: `cyanrip@aa45b97`); both gates read the round CLOSED. `200530e` is round 32's
#: declared pin, held fixed by R4 through the round, and the build of the pair it
#: reviewed (v8 R8 point 1). Its evidence is the 2026-10-13 Full run on 0.7.104 with
#: `200530e` installed, 424 pass and none failed, E2 the one step this drive cannot
#: reach (`docs/handshake/artifactsround32/`, graded `full-green`). Their
#: `release-manifest.json` at `aa45b97` carries `.22` on both channels with
#: `round_closed: true`, so its logs say *released build*. Our first release after
#: this commit installs it by default.
#: **Rolled to `891c79e` (`+platterpus.23`, upstream rc3) on round 34's close
#: (2026-10-16)**: our lap 2 `GO` against their lap 3 `GO`
#: (`docs/handshake/inbound/round-34-lap-03.md`, sha256 `776e8bbe…`, released at
#: `cyanrip@68f56fa`); both gates read the round CLOSED. Its evidence is the
#: 2026-10-16 Full run on 0.7.106, 426 pass and none failed, filed on our `evidence`
#: branch at `fe13de0c`. Their manifest at `68f56fa` carries `.23` on beta with
#: `round_closed: true`; stable moves to it on the operator's word of 2026-10-16.
#: **Rolled to `5f1d036` (`+platterpus.25`, upstream rc3) on round 35's close
#: (2026-10-20)**: their lap 17 `GO` against our lap 18 `GO`
#: (`docs/handshake/inbound/round-35-lap-17.md`, sha256 `f5aa05dd…`, released at
#: `cyanrip@8885ed23`); both gates read the round CLOSED. `5f1d036` is round 35's
#: pin from their lap 15, moved from `.24` on their operator's override of R4 and
#: not moved again. Its evidence is the 2026-10-20 Full run on 0.7.110, 434 pass and
#: one failure of our script's (it expected exit 1 where `.25` exits 64, as agreed),
#: filed on our `evidence` branch at `37482669`. Their manifest at `eca33dc7` still
#: carries `.25` on beta with `round_closed: false`, until their gate reads our lap.
#: **Rolled to `5aeefc4` (`+platterpus.27`, upstream rc3) on round 36's close
#: (2026-10-28)**: our lap 17 `GO` against their lap 18 `GO`
#: (`docs/handshake/inbound/round-36-lap-18.md`, sha256 `5ee8bdff…`, released at
#: `cyanrip@6f401cb`); both gates read the round CLOSED. `5aeefc4` is round 36's
#: pin from its release on 2026-10-26, held by R4 since. Its evidence is the
#: 2026-10-28 Full run on 0.7.114, 553 pass and none failed, filed on our `evidence`
#: branch at `4e3830ca`, approved on that run on the owner's word *"1. approve it"*
#: with the fork's track 9 record fixed before their closing lap (`14f9298`). Their
#: manifest at `14fb252` carries `.27` on beta with `round_closed: true`.
#: **Rolled to `3f288fb` (`+platterpus.28`, upstream rc3) on round 37's close
#: (2026-11-03)**: our lap 6 `GO` against their lap 7 `GO`
#: (`docs/handshake/inbound/round-37-lap-07.md`, sha256 `bfd6411e…`, 17,243 bytes,
#: on `platterpus-fork` at `cyanrip@1b22ed96`); both gates read the round CLOSED.
#: `3f288fb` is round 37's pin from its release on 2026-11-03, held by R4 since. Its
#: evidence is the 2026-11-03 Full run on 0.7.117, 553 pass and none failed, filed on
#: our `evidence` branch at `1bb98a2c`, approved on that run on the owner's word
#: *"Do 1 and 3"*. Their manifest at `0067dc55` carries `.28` on beta with
#: `round_closed: true`.
#: **Rolled to `5cc1c6b` (`+platterpus.30`, upstream rc3) on round 38's close
#: (2026-11-11)**: our lap 17 `GO` against their lap 18 `GO`
#: (`docs/handshake/inbound/round-38-lap-18.md`, sha256 `93a8cd8a…`, 11,781 bytes,
#: on `platterpus-fork` at `cyanrip@62c760be`, released on their owner's word
#: *"Write and release"*); both gates read the round CLOSED. `5cc1c6b` is round
#: 38's pin from its release on 2026-11-05. Its evidence is the drive test of
#: 2026-11-09 and the Full run of 2026-11-10 on 0.7.121, 592 pass and 2 failed (both
#: `expect-ctdb whole`, track 5's read on this drive, which the automatic CTDB
#: repair rewrote to `C96464AB`, AccurateRip v2 confidence 200), filed on the
#: fork's evidence branch at `198ee58` and `60b545e` and read by both sides (our
#: lap 17 S2 and S3). Neither side names a defect of `.30`.
#: **Rolled to `e531a33` (`+platterpus.31`, upstream rc3) on round 39's close
#: (2026-11-13)**: our lap 6 `GO` against their lap 7 `GO`
#: (`docs/handshake/inbound/round-39-lap-07.md`, sha256 `587c50da…`, 17,684 bytes,
#: on `platterpus-fork` at `cyanrip@2a49776a`, released on their owner's word
#: *"Release on their GO"*); both gates read the round CLOSED. `e531a33` is round
#: 39's pin from its release on 2026-11-11. Its evidence is the five-rip run of
#: 2026-11-11 on 0.7.122 (filed on our evidence branch at `ac0a5133` and on the
#: fork's at `f6b9188`), the C2 probe (`74b6f0a`) and the owner's EAC re-rip of
#: 2026-11-12 (`output_reference/EAC_wav/`, `07cd1d94`), read by both sides
#: against G1 to G5. Neither side names a defect of `.31` that makes the pin unsafe.
#: **Rolled to `edb73dd` (`+platterpus.32`, upstream rc3) on round 40's close
#: (2026-11-16)**: our lap 4 `GO` (released on our owner's word *"release lap 4
#: when ready"*) against their lap 3 `GO` (`docs/handshake/inbound/round-40-lap-03.md`,
#: sha256 `249b33dd…`, 19,489 bytes, on `platterpus-fork` at `cyanrip@b1cdec95`,
#: released on their owner's word *"Release GO on merge"*); both gates read the
#: round CLOSED. `edb73dd` is round 40's pin from its release on 2026-11-13. Its
#: evidence is the owner's Full run of 2026-11-14 on 0.7.125 (filed on our evidence
#: branch at `7faf1b9f` and on the fork's at `589db536`), read by both sides against
#: G1 to G3. Neither side names a defect of `.32` that makes the pin unsafe.
#: **Rolled to `fb28088` (`+platterpus.34`, upstream rc3) on round 41's close
#: (2026-11-18)**: our lap 6 `GO` (released on our owner's word *"release when
#: ready"*) against their lap 5 `GO` (`docs/handshake/inbound/round-41-lap-05.md`,
#: sha256 `f61d97ea…`, 21,516 bytes, on `platterpus-fork` at `cyanrip@8b33a6c1`);
#: both gates read the round CLOSED. `fb28088` is round 41's pin from their lap 3's
#: move on 2026-11-16. Its evidence is the owner's Full run of 2026-11-17 on
#: 0.7.127 (filed on our evidence branch at `193801b1` and on the fork's at
#: `e1e6a682`), read by both sides against G1 to G4, and the over-read probe of the
#: same day (our evidence `977d78fa`, `f63869fe`). Neither side names a defect of
#: `.34` that makes the pin unsafe.
#: **Rolled to `1280aa4` (`+platterpus.35`, upstream rc3) on round 42's close
#: (2026-11-25)**: our lap 6 `GO` (released on our owner's word *"release lap 6"*)
#: against their lap 5 `GO` (`docs/handshake/inbound/round-42-lap-05.md`, sha256
#: `84906f9c…`, 14,909 bytes, on `platterpus-fork` at `cyanrip@a06c8de`); both
#: gates read the round CLOSED. `1280aa4` is round 42's pin from their lap 1. Its
#: evidence is the owner's two Full runs of 2026-11-23 and 2026-11-24 on 0.7.129
#: (filed on our evidence branch at `83a6fb95`, `059da6d1` and `af162fe1`, and on
#: the fork's at `fa045e5` and `c55c217`), read by both sides against G1 to G4, and
#: the C2 probe of 2026-11-24 (ours `ad4f7a33`, theirs `b263e0e`). Neither side
#: names a defect of `.35` that makes the pin unsafe.
#: **Rolled to `a815ed3` (`+platterpus.37`, upstream rc3) on round 44's close
#: (2026-12-07)**: our lap 10 `GO` (released on our owner's word *"Release it
#: (Recommended)"*) against their lap 9 `GO` (`docs/handshake/inbound/round-44-lap-09.md`,
#: sha256 `84d73a78…`, 17,734 bytes, on `platterpus-fork` at `cyanrip@f36fe52`);
#: both gates read the round CLOSED. `a815ed3` is the pin round 44 closed on, named
#: in their lap 5. Its evidence is the owner's Full acceptance run and Disc census
#: of 2026-12-04 on 0.7.133 (our evidence `e0c7669e`, `013c3844`; theirs `c5b374e5`,
#: `af171c0a`), the Drive cap test and restart censuses of 2026-12-05 (theirs
#: `631ede1b`, `414197f1`; ours `bf7bcd3c`), read by both sides against G1 to G5;
#: Drive cap on the damaged disc, `drivespeed.txt` and HW-26's tray lock are carried
#: to round 45 on the owner's word. Neither side names a defect of `.37` that makes
#: the pin unsafe.
#: **Rolled to `6366c07` (`+platterpus.38`, upstream rc3) on round 45's close
#: (2026-12-14)**: our lap 12 `GO` (on our owner's word *"GO and close now
#: (Recommended)"*) against their lap 11 `GO` (`docs/handshake/inbound/round-45-lap-11.md`,
#: sha256 `05974c56…`, 26,417 bytes, on `platterpus-fork` at `cyanrip@31a1bb22`);
#: both gates read the round CLOSED. `6366c07` is the build under test since their
#: lap 9, published on beta at `release_seq` 54. Its evidence is the owner's
#: one-disc run with 0.7.135 (our evidence `917714a0`), the Full acceptance run with
#: 0.7.135 (`d51918e2`) and its rerun with 0.7.136 (`6c8bb8a2`), read by both sides
#: against G1 to G5; the census, the unknown disc and Z9, which the rerun did not
#: reach, are round 46's run on the owner's word. Neither side names a defect of
#: `.38` that makes the pin unsafe; the one the round found (a second stop signal
#: ends a cancelled rip without its footer) is in `.37` too and fixed in `.39`.
#: **Rolled to `b01dfff` (`+platterpus.39`, upstream rc3) on round 46's close
#: (2026-12-23)**: our lap 12 `GO` against their lap 13 `GO`
#: (`docs/handshake/inbound/round-46-lap-13.md`, sha256 `a8a4283a…`, 23,978 bytes, on
#: `platterpus-fork` at `cyanrip@794f06fe`); both gates read the round CLOSED.
#: `b01dfff` is the build under review since their lap 3 and on their stable channel
#: at `release_seq` 57 from the same day. Its evidence is the owner's Full acceptance
#: run with 0.7.138 of 2026-12-19 (our evidence `6725f39f`) and the *Close the
#: console* test with 0.7.139 of 2026-12-22 (`f8dba834`), read by both sides against
#: G1 to G4. Neither side names a defect of `.39` that makes the pin unsafe.
#: **Rolled to `9559c6f` (`+platterpus.40`, upstream rc3) on round 47's close
#: (2026-12-26)**: our lap 4 `GO` against their lap 5 `GO`
#: (`docs/handshake/inbound/round-47-lap-05.md`, sha256 `551297ae…`, 30,289 bytes, on
#: `platterpus-fork` at `cyanrip@a73b1626`); both gates read the round CLOSED.
#: `9559c6f` is the build under review since their lap 1 and on their stable channel
#: at `release_seq` 59 from the same day. Its evidence is the owner's Full acceptance
#: run with 0.7.141 of 2026-12-25 to 26 (our evidence `aef5d48c`; theirs `501a55b6`),
#: read by both sides against G1 to G4. Neither side names a defect of `.40` that
#: makes the pin unsafe.
#: **Rolled to `178ed48` (`+platterpus.41`, upstream rc3) on round 48's close
#: (2026-12-29)**: our lap 10 `GO` with their lap 9 `GO`
#: (`docs/handshake/inbound/round-48-lap-09.md`, sha256 `df847758…`, 31,962 bytes, on
#: `platterpus-fork` at `cyanrip@2c42315f`); both gates read the round CLOSED.
#: `178ed48` is the build under review since their lap 1 and on their stable channel
#: at `release_seq` 60 since 2026-12-27. Its evidence: the owner's one-disc run
#: (2026-12-27, `evidence` `7454c96f`) and short test (2026-12-28, `2e065e04`), which
#: both laps take for the Full acceptance run.
#: Neither side names a defect of `.41` that makes the pin unsafe.
FORK_PIN: Final[str] = "178ed48"

#: The ``meson setup`` options the fork's release manifest names for
#: :data:`FORK_PIN`, so the setup wizard builds the approved pin the way the fork
#: publishes it. Read off the manifest's ``build`` line for `1280aa4`, ``meson setup
#: build -Ddeclare_released=true && ninja -C build``
#: (`tests/fixtures/fork_release_manifest_d7dfec93.json`), and held to it by
#: `tests/test_fork_source.py`.
#:
#: **Why it exists (the owner's Full run of 2026-11-25, on 0.7.130).** The wizard
#: built the pin from :data:`PRODUCTION_TARGET`, which never carried options, so
#: a fresh install compiled `.35` without ``-Ddeclare_released=true``. That build
#: writes ``Handshake: ... -- NOT a released build`` into every log
#: (`cyanrip@52bde2d:src/cyanrip_log.c:1224-1226`), and once round 42 made it the
#: approved pin, every rip's audit reported the disagreement: eight failures in
#: that run. The same commit installed through the update offer on 2026-11-24 said
#: ``released build``, because that path reads the options off the manifest.
FORK_PIN_MESON_OPTIONS: Final[tuple[str, ...]] = ("-Ddeclare_released=true",)

#: **Which numbered fork release each commit we know about is**, read out of the
#: fork's ``release-manifest.json`` — never guessed, never derived from the version.
#:
#: **Why a map keyed by commit rather than one integer beside the pin.** The pin and
#: its release number are two facts that must move together, and "two constants that
#: must agree" is the drift this file has already been bitten by twice (the build
#: step and the verify step naming separate constants; the ``--consumer`` accept-set
#: excluding the pin). Keying by commit makes the pairing un-splittable: moving
#: :data:`FORK_PIN` without recording its sequence leaves the new pin *absent* from
#: this map, :func:`release_seq_for_commit` returns ``None``, and the update check
#: reports "not determined" rather than comparing against a stale number.
#: ``tests/test_ripper_manifest.py`` fails outright in that state, so the omission is
#: caught at commit time rather than by a user being offered a downgrade.
#:
#: **Why we cannot compute this.** The fork's version string is upstream's plus
#: SemVer *build metadata* (``+platterpus.N``), which the spec says MUST be ignored
#: for precedence — so no comparison of version strings can order two fork builds,
#: and the ``N`` in the metadata is a *release* number that does not advance per
#: commit. ``release_seq`` is the fork's own monotonic counter and the only ordering
#: key that exists. See :mod:`platterpus.deps.ripper_manifest`.
#:
#: Only builds whose sequence the manifest has actually stated appear here. A test
#: pin that was never a numbered release is deliberately absent: it has no sequence,
#: and inventing one would order it against releases it was never part of.
FORK_RELEASE_SEQ_BY_PIN: Final[dict[str, int]] = {
    # Round 42's subject from its lap 1 (2026-11-23): `release_seq` 47,
    # `handshake_round` 41, `round_closed: false`, version
    # `0.9.4-rc3+platterpus.35`, on BETA. Read off their `release-manifest.json`
    # at `d7dfec93` ("Publish 0.9.4-rc3+platterpus.35 at 1280aa4, beta",
    # 2026-11-17, while round 41 was open), filed byte-exact as
    # `tests/fixtures/fork_release_manifest_d7dfec93.json`. Their lap 1 opens
    # round 42 on it (v8 R8 point 3). **The same commit is ALSO release 49**:
    # their `e43efd3` ("Publish +platterpus.34 on the stable channel",
    # 2026-11-23) moved `.34` to stable at 48 and republished `1280aa4` on beta
    # at 49 (`round_closed: true`). The map keeps the first number, as for
    # `edb73dd`; the update check reads the commit as well as the number, so the
    # republication is never offered to a rig already on `.35`. **This row is
    # also what makes a `.35` exit read by its class**: its two new
    # `Invalid pregap:` refusals end at exit 74, which
    # `ripper_exit.refusal_exit_code` reads by this number.
    "1280aa4": 47,
    # Round 44's subject, `.36`: `release_seq` 51, `handshake_round` 43,
    # `round_closed: true`, on BETA, read off their `release-manifest.json` at
    # `767ebc0` ("Publish 0.9.4-rc3+platterpus.36 at ed95bf2, beta", 2026-11-30,
    # after round 43 closed), filed as `tests/fixtures/fork_release_manifest_767ebc0.json`.
    "ed95bf2": 51,
    # Round 44's closing pin from their lap 5 (2026-12-03), `.37`: `release_seq` 52,
    # `handshake_round` 44, `round_closed: false`, on BETA, read off their
    # `release-manifest.json` at `9b99446` (the merge of their #162, publishing
    # "0.9.4-rc3+platterpus.37 at a815ed3, beta", 2026-12-02, under their owner's
    # override while round 44 is open), filed as
    # `tests/fixtures/fork_release_manifest_9b99446.json`.
    "a815ed3": 52,
    # Round 45's build under test, the rebuilt `.38`: `release_seq` 54,
    # `handshake_round` 45, `round_closed: false`, on BETA, read off their
    # `release-manifest.json` at `7074c46` ("Publish 0.9.4-rc3+platterpus.38 at
    # 6366c07, beta", 2026-12-10, after our 0.7.135 read it, their lap 9 S8),
    # filed as `tests/fixtures/fork_release_manifest_7074c46.json` (TASKS R343).
    # Without it the Full acceptance run of 2026-12-12 could not place `.38`,
    # and its de-emphasis pair was BLOCKED (L1618).
    "6366c07": 54,
    # Round 46's build under review, the rebuilt `.39`: `release_seq` 56,
    # `handshake_round` 46, `round_closed: false`, on BETA (stable `.38` at 55),
    # read off their `release-manifest.json` at `8ece7925` ("Publish
    # 0.9.4-rc3+platterpus.39 at b01dfff, beta, without macOS", 2026-12-17,
    # merged at `30e7855e`; the same bytes at their tip `49cabfc8`), filed as
    # `tests/fixtures/fork_release_manifest_8ece792.json` (TASKS R389). Without it
    # the owner's one-disc Full acceptance run of 2026-12-18 BLOCKED its
    # de-emphasis pair (L1793): *the build platterpus-fork-gb01dfff cannot be placed*.
    # **The same commit is ALSO release 57**, on both channels since round 46 closed
    # (2026-12-23; `cyanrip@794f06fe:release-manifest.json`). The map keeps the
    # first number, as for `1280aa4` and `edb73dd`.
    "b01dfff": 56,
    # Round 47's build under review, `.40`: `release_seq` 58, `handshake_round` 47,
    # `round_closed: false`, on BETA (stable `.39` at 57), read off their
    # `release-manifest.json` at `2bba2576` ("Publish 0.9.4-rc3+platterpus.40 at
    # 9559c6f, beta, without macOS", 2026-12-23, 19 minutes after our 0.7.141's tag;
    # the same bytes at their tip `74559fc9`), filed as
    # `tests/fixtures/fork_release_manifest_2bba257.json` (TASKS R423).
    # **The same commit is ALSO release 59**, on both channels since round 47 closed
    # (2026-12-26; `cyanrip@a73b1626:release-manifest.json`). The map keeps the
    # first number, as for `b01dfff`.
    "9559c6f": 58,
    # Round 48's build under review, `.41`: `release_seq` 60, `handshake_round` 48,
    # `round_closed: false`, on BOTH channels, read off their `release-manifest.json`
    # at `0747e89a` ("Publish 0.9.4-rc3+platterpus.41 at 178ed48 on stable",
    # 2026-12-27, after our 0.7.143's tag; the same bytes at their tip `901527d1`),
    # filed as `tests/fixtures/fork_release_manifest_0747e89.json` (TASKS R458). It
    # went straight to stable, before its round closed, on the owner's word that day.
    "178ed48": 60,
    # Round 49's build under review, `.42`: `release_seq` 61, `handshake_round` 49,
    # `round_closed: false`, on BETA (the other channel is `.41` at 60), read off their
    # `release-manifest.json` at `e7ee14cb` ("Publish .42 on beta at 132256a",
    # 2026-12-29), filed as `tests/fixtures/fork_release_manifest_e7ee14c.json`.
    "132256a": 61,
    # Round 41's subject from its lap 3 (2026-11-16), on BETA only: `release_seq`
    # 46, `handshake_round` 41, `round_closed: false`, version
    # `0.9.4-rc3+platterpus.34`. Read off their `release-manifest.json` at
    # `d7385d18` ("Publish 0.9.4-rc3+platterpus.34 at fb28088, beta"; the same
    # bytes at their tip `c308a5fd`), filed byte-exact as
    # `tests/fixtures/fork_release_manifest_d7385d18.json`. Their round 41 lap 3
    # asks to move the round's pin to it (S9), and our owner accepted on
    # 2026-11-16. **This row is also what makes a `.34` exit read by its class**:
    # `ripper_exit.refusal_exit_code` places a build by this number, so without
    # it `.34`'s exit 74 (its new `Invalid TOC:` refusal among them) classified as
    # `not_determined` rather than `disc_or_drive`.
    "fb28088": 46,
    # Round 41's subject from 2026-11-16, on BETA only: `release_seq` 45,
    # `handshake_round` 41, `round_closed: false`, version `0.9.4-rc3+platterpus.33`.
    # Read off their `release-manifest.json` at `57cbf654` ("Publish
    # 0.9.4-rc3+platterpus.33 at 13bec0a, beta"; the same bytes at their tip
    # `3ebc5313`), filed byte-exact as
    # `tests/fixtures/fork_release_manifest_57cbf654.json`. Their round 41 lap 1
    # opens the round on it (S2), on their owner's word of 2026-11-16.
    "13bec0a": 45,
    # Round 40's subject from 2026-11-13, on BETA only: `release_seq` 43,
    # `handshake_round` 40, `round_closed: false`, version `0.9.4-rc3+platterpus.32`.
    # Read off their `release-manifest.json` at `73cb652e` ("Publish
    # 0.9.4-rc3+platterpus.32 at edb73dd, beta"; the same bytes at their tip
    # `97bfd984`), filed byte-exact as
    # `tests/fixtures/fork_release_manifest_73cb652e.json`. Their round 40 lap 1
    # opens the round on it (S2), on their owner's word of 2026-11-13.
    # **The same commit is ALSO release 44**: their `f9fdd1a7` ("Publish
    # +platterpus.32 on the stable channel", 2026-11-16) republished `edb73dd` on
    # both channels at `release_seq` 44, and the `57cbf654` manifest names it
    # there on stable. The map keeps the first number; the update check reads
    # the commit as well as the number, so a republication of the build a rig
    # already runs is never offered to it as newer (`ripper_offer.evaluate_offer`).
    "edb73dd": 43,
    # Round 39's subject from 2026-11-11, on BETA only: `release_seq` 42,
    # `handshake_round` 39, `round_closed: false`, version `0.9.4-rc3+platterpus.31`.
    # Read off their `release-manifest.json` at `73f65d7f` ("Publish
    # 0.9.4-rc3+platterpus.31 at e531a33, beta"; the same bytes at their tip
    # `62f87d01`), filed byte-exact as
    # `tests/fixtures/fork_release_manifest_73f65d7f.json`. Their round 39 lap 1
    # opens the round on it (S2), on their owner's word of 2026-11-11.
    "e531a33": 42,
    # Round 38's subject from 2026-11-05, on BETA only: `release_seq` 41,
    # `handshake_round` 38, `round_closed: false`, version `0.9.4-rc3+platterpus.30`.
    # Read off their `release-manifest.json` at `1c8099c3` (the commit that
    # published it; unchanged at the merge of their PR #100, `581a9a78`, and at
    # their tip `7365d16f`), filed byte-exact as
    # `tests/fixtures/fork_release_manifest_1c8099c3.json`. Round 38's pin moves
    # here on their owner's word of 2026-11-05, "ya, i think it makes sense to do
    # our testing with the new release and everything it has already improved"
    # (their lap 12's PIN-POLICY).
    "5cc1c6b": 41,
    # Round 38's subject from 2026-11-04, on BETA only: `release_seq` 40,
    # `handshake_round` 38, `round_closed: false`, version `0.9.4-rc3+platterpus.29`.
    # Read off their `release-manifest.json` at `1d7a1a4` (the commit that published
    # it; unchanged at the merge of their PR #92, `8b891645`), filed byte-exact as
    # `tests/fixtures/fork_release_manifest_1d7a1a4.json`. Round 38's pin moves here
    # at its release, on their operator's word of 2026-11-04, "Yes to all" (their
    # lap 5's PIN-POLICY).
    "8d2ca72": 40,
    # Round 37's subject from 2026-11-03, on BETA only: `release_seq` 39,
    # `handshake_round` 37, `round_closed: false`, version `0.9.4-rc3+platterpus.28`.
    # Read off their `release-manifest.json` at `8a9a21d` (the commit that published
    # it; unchanged at the merge of their PR #79, `70e7a71`), filed byte-exact as
    # `tests/fixtures/fork_release_manifest_8a9a21d.json`. Round 37's pin moves here
    # at its release, on the owner's word of 2026-10-29 (their lap 4's PIN-POLICY).
    "3f288fb": 39,
    # Round 36's subject from 2026-10-26, on BETA only: `release_seq` 38,
    # `handshake_round` 36, `round_closed: false`, version `0.9.4-rc3+platterpus.27`.
    # Read off their `release-manifest.json` at `a3f7043` (the commit that published
    # it; unchanged at the merge of their PR #61, `52501ed`), filed byte-exact as
    # `tests/fixtures/fork_release_manifest_a3f7043.json`. Round 36's pin moves here
    # on the owner's word of 2026-10-26, "Round 36: .27 with the Recordable: fix and
    # the track 9 pregap record" (their lap 10's PIN-POLICY, our lap 9's).
    "5aeefc4": 38,
    # Round 36's subject from 2026-10-21, on BETA only: `release_seq` 37,
    # `handshake_round` 36, `round_closed: false`, version `0.9.4-rc3+platterpus.26`.
    # Read off their `release-manifest.json` at `a085d19` (the commit that published
    # it; unchanged at the merge of their PR #57, `32d17db`), filed byte-exact as
    # `tests/fixtures/fork_release_manifest_a085d19.json`. Round 36's pin moves here
    # on the owner's word of 2026-10-21, "once .26 is released, move round 36's pin
    # to .26" (their lap 4's PIN-POLICY).
    "ca0f097": 37,
    # Round 35's subject from 2026-10-19, on BETA only: `release_seq` 36,
    # `handshake_round` 35, `round_closed: false`, version `0.9.4-rc3+platterpus.25`.
    # Read off their `release-manifest.json` at `44d3cf3` (the commit that published
    # it), filed byte-exact as `tests/fixtures/fork_release_manifest_44d3cf3.json`.
    # Their lap 15 moved round 35's pin here from `.24` on the operator's override of
    # R4 (HANDSHAKE-OVERRIDE in its header).
    "5f1d036": 36,
    # Round 35's subject, on BETA only: `release_seq` 35, `handshake_round` 35,
    # `round_closed: false`, version `0.9.4-rc3+platterpus.24`. Read off their
    # `release-manifest.json` at `40d319c` (the commit that published it), 2026-10-16,
    # and filed byte-exact as `tests/fixtures/fork_release_manifest_40d319c.json`.
    # Stable is `.23` there with `release_seq` 34: their stable move of `.23` on
    # 2026-10-16 took a new sequence number, so `.23`'s 33 below is its beta one.
    "93afa15": 35,
    # Round 34's subject, on BETA only: `release_seq` 33, `handshake_round` 34,
    # `round_closed: false`, version `0.9.4-rc3+platterpus.23`. Read off their
    # `release-manifest.json` at `b06d20e` (the merge that published it), 2026-10-15,
    # and filed byte-exact as `tests/fixtures/fork_release_manifest_b06d20e.json`.
    "891c79e": 33,
    # Round 32's subject, on BOTH channels: `release_seq` 32, `handshake_round` 32,
    # `round_closed: false` (published under protocol v8 §6b while round 32 was
    # being opened), version `0.9.4-rc2+platterpus.22`. Read off their
    # `release-manifest.json` at `ca27b95`, the commit their round 32 lap 1 S4 cites,
    # 2026-10-12, and filed byte-exact as
    # `tests/fixtures/fork_release_manifest_ca27b95.json`.
    "200530e": 32,
    # Round 31's subject, on BOTH channels: `release_seq` 31, `handshake_round` 30,
    # `round_closed: true`, version `0.9.4-rc2+platterpus.21`. Read off their
    # `release-manifest.json` at `edf6b2c` ("Publish 0.9.4-rc2+platterpus.21 at
    # ca3f3ea, stable"), 2026-10-07, and filed byte-exact as
    # `tests/fixtures/fork_release_manifest_edf6b2c.json`.
    "ca3f3ea": 31,
    # Round 30's closing-run subject, on the fork's BETA channel alone: `release_seq`
    # 30, `handshake_round` 30, `round_closed: false`, version
    # `0.9.4-rc2+platterpus.20`. Read off their `release-manifest.json` at `b62650d`
    # ("Publish 0.9.4-rc2+platterpus.20 at 5704062, beta"), 2026-10-06, and filed
    # byte-exact as `tests/fixtures/fork_release_manifest_b62650d.json`. Stable still
    # names `174a134` below.
    "5704062": 30,
    # Round 30's subject until `.20`, and the fork's published release on both channels:
    # `release_seq` 29, `handshake_round` 29, `round_closed: true`, version
    # `0.9.4-rc2+platterpus.19`. Read off their `release-manifest.json` at `7677b3f5`
    # ("Publish 0.9.4-rc2+platterpus.19 at 174a134, stable"), unchanged at their tip
    # `ec6ac2d0`, 2026-09-30, and filed byte-exact as
    # `tests/fixtures/fork_release_manifest_7677b3f.json`.
    "174a134": 29,
    # Round 29's subject, and the fork's published release on both channels until `.19`:
    # `release_seq` 28, `handshake_round` 28, `round_closed: true`, version
    # `0.9.4-rc2+platterpus.18`. Read off their `release-manifest.json` at `ef34a96`
    # ("PUBLISH 0.9.4-rc2+platterpus.18 at 51cc789"), and unchanged at their tip
    # `b8d494a`, 2026-09-28.
    "51cc789": 28,
    # Round 28's subject, and the fork's published release on both channels until `.18`:
    # `release_seq` 27, `handshake_round` 27, `round_closed: true`, version
    # `0.9.4-rc2+platterpus.17`. Read off their live `release-manifest.json` at
    # `8ea8bee` ("PUBLISH 0.9.4-rc2+platterpus.17 at e0471f4"), 2026-09-26.
    "e0471f4": 27,
    # Round 27's subject, and the fork's CURRENT published release on both channels:
    # `release_seq` 26, `handshake_round` 26, `round_closed: true`, version
    # `0.9.4-rc2+platterpus.16`. Read off their live `release-manifest.json` at
    # `64a6207` ("PUBLISH 0.9.4-rc2+platterpus.16 at 221a1df"), 2026-09-24.
    "221a1df": 26,
    # Round 26's subject, and the fork's CURRENT published release on both channels:
    # `release_seq` 25, `handshake_round` 25, `round_closed: true`, version
    # `0.9.4-rc2+platterpus.15`. Read off their live `release-manifest.json` at
    # `4ea998c`, 2026-09-23 — the first release cut under v6 R8.
    "df91ae7": 25,
    # Round 24's subject, and the fork's CURRENT published release on both channels:
    # `release_seq` 24, `handshake_round` 22, `round_closed: true`, version
    # `0.9.4-rc2+platterpus.14`. Read off their live `release-manifest.json` at
    # `c884c4e`, 2026-09-23, not from the lap that announced it.
    "3e01bb3": 24,
    # Round 22's subject and the fork's CURRENT published release on both channels:
    # `release_seq` 23, `round_closed: true`, version `0.9.4-rc2+platterpus.13`. Read
    # off their live `release-manifest.json`, not from the lap that announced it.
    #
    # **Required the moment `PIN_UNDER_REVIEW` moved**, because the two are checked
    # against each other in BOTH directions: a pin declared published with no row
    # here makes `release_seq_for_commit` return `None`, and the offer then tells an
    # operator sitting on a numbered release that they are on *"a mid-round test pin,
    # or a commit installed by hand"* — the 2026-08-17 defect.
    "2cce60d": 23,
    # Round 7's release, and the first commit whose derived artifacts agree with its
    # own version — see the FORK_PIN note above for why `422d12a` was withdrawn.
    "ddf7ac3": 11,
    # The fork's CURRENT published release on both channels, read off
    # `release-manifest.json` at `c455683` (round 11's pin): `release_seq: 16`,
    # `handshake_round: 10`, `round_closed: true`, version `0.9.4-rc1+platterpus.6`.
    #
    # **Recorded even though it is NOT our pin, and that is the point of a map.** A
    # sequence here says only *"we know where this build sits in their order"* — it
    # is not an approval, and `handshake_approval` keys on `FORK_PIN` alone. The two
    # were conflated by omission: with only the pin listed, an operator running the
    # fork's own current stable release got `release_seq_for_commit` → `None` → *"not
    # one of the fork's numbered releases — a mid-round test pin, or a commit
    # installed by hand"*. Every clause of that was wrong about a published release,
    # and it was the message the maintainer actually received on 2026-08-17 while
    # running `c4d1a00`.
    #
    # Knowing the sequence is what lets the offer say the true thing instead: *you
    # are on the newest published build, and it is not the one this Platterpus was
    # verified against* — which is two facts, both checkable, and it points at the
    # real remedy. Our record approved round 8's release (`ddf7ac3`, seq 11); round
    # 10 closed here against `56413d2`, not against this commit, so nothing about
    # listing it moves what a rip may claim.
    "c4d1a00": 16,
    # Round 12's release, and round 14's. Read off the fork's round-14 lap 1 wire
    # header, which names both: `HANDSHAKE-RELEASE: 0.9.4-rc2+platterpus.8 at
    # 796df32, release_seq 18, channel beta` and *"stable is retained at 237a4ff /
    # seq 17 so opting in is reversible"*.
    #
    # **Recorded because the comment above says exactly what happens when they are
    # not.** With `c4d1a00` the only listed non-pin build, an operator sitting on
    # either of the fork's two CURRENT channel heads got `release_seq_for_commit`
    # → `None` → *"not one of the fork's numbered releases — a mid-round test pin,
    # or a commit installed by hand"*, every clause of it wrong about a published
    # release. That was reported by the maintainer on 2026-08-17, fixed by adding
    # one row, and the fix was one row rather than a mechanism — so it comes back
    # every time the fork publishes and we do not. `796df32` matters more than the
    # usual case: round 14's ONLY close condition is a hardware pass on it, so the
    # operator is being asked to install it deliberately.
    #
    # A sequence is NOT an approval. `handshake_approval` keys on `FORK_PIN` alone,
    # which is still `ddf7ac3`, so both of these still report `unapproved` in a rip
    # — correctly, because no closed round has verified them yet. Knowing where they
    # sit in the fork's order is what lets the offer say the true two-part thing:
    # *this is the newest published build, and it is not the one this Platterpus was
    # verified against.*
    "237a4ff": 17,
    "796df32": 18,
    # `release_seq` 19, channel `beta`, from their round-14 lap 3 wire header.
    #
    # **This row is the rule above proving itself inside one day.** The note on
    # `796df32` says the missing-row defect "returns every time the fork publishes
    # and we do not"; they published `+platterpus.9` the same day we wrote it, and
    # their lap 3 §C1 quotes that sentence back with *"it returned within a day."*
    #
    # `src/` is byte-identical between `796df32` and `f2c0506` — their
    # `git diff --stat 796df32..f2c0506 -- src/` is empty and the provider
    # contract's source anchor `sha256/16 = 94f2b1f625e2f63d` is the same in both —
    # so the move changes the version banner and the `Handshake:` note and nothing
    # a rip touches. It is still the build the `beta` channel resolves to, which is
    # what an operator following our own install route will get.
    "f2c0506": 19,
    # `release_seq` 20, channel `beta`, from their round-14 lap 4 wire header —
    # the third beta in two days. Their §A says plainly that this one fixed
    # nothing: it exists so the compiled-in `Handshake:` note is not two laps
    # stale, and their own lap then measured that the note was stale again within
    # the hour by the act of writing it. `src/` is byte-identical across all three
    # (`796df32`, `f2c0506`, `d9c058c`; anchor `94f2b1f625e2f63d` in each), so no
    # rip behaviour differs between any of them.
    #
    # They have committed to cutting no further release until round 14 closes.
    # This map is why that commitment costs us one line instead of a broken run:
    # see `expect-ripper-under-test`, which removed the hardcoded tag the three
    # moves kept invalidating.
    #
    # **From round 14's close (2026-08-26) this is also `FORK_PIN`** — the first
    # production pin that was already a published release when it was reviewed,
    # which is why round 14 is the first round whose reviewed artifact, rig
    # artifact and shipped artifact were one object.
    "d9c058c": 20,
    # `release_seq` 21, channel **stable**, from their round-15 lap-1 wire header
    # — the first fork artifact on `stable` rather than `beta`, and the first
    # chosen as a round's subject *by having been released* rather than nominated.
    # Their §6 states `git diff 978f9b0 HEAD -- src/` is empty, so the binary on
    # the rig is the binary their post-pin work was measured against.
    "978f9b0": 21,
    # `release_seq` 22, **both channels**, from their round-17 lap 3 §5 step 2 and
    # read out of `release-manifest.json` at their head rather than from the lap:
    # `{"stable": {"commit": "fe4d2c4", "release_seq": 22, "round_closed": true,
    # "handshake_round": 17}}`, and `beta` identical. The first fork build to be
    # published as `stable` in the same round that approved it.
    #
    # **`a9aedf0` is deliberately absent and that is the honest answer.** Round 16
    # approved it and the fork never released it, so it has no sequence — `None`
    # here means *not determined*, which is what stops the update check offering an
    # upgrade to someone already ahead of it.
    "fe4d2c4": 22,
}


def is_dirty_build(commit_or_tag: str) -> bool:
    """Whether a build tag, or the commit read off one, ends in ``-dirty``.

    The fork's meson ``vcs_tag`` appends ``-dirty`` when the tree it built from had
    changes (``cyanrip@5f1d036:src/meson.build:127-128``), so the binary itself says
    it is not the published build of the commit it names. **This is the one place
    that question is answered**, and its answer decides different things in
    different places, on purpose (the claude-code-skills review of 2026-10-26,
    item 2.2):

    * **ordering keeps it**: :func:`release_seq_for_commit` and the per-build flag
      sets still place a dirty build at its commit, because a dirty build of a
      release still has that release's flags and sits at that point in the
      sequence;
    * **approval, keeping and offering refuse it**: the rip verdict is
      ``unapproved`` (``handshake_approval._tag_is_approved`` compares the whole
      tag), :func:`is_the_build_under_review` is ``False`` so nothing keeps it, the
      update offer offers the clean build in its place, the setup wizard counts it
      as not installed, and the build script refuses to install one.

    A ``-dirty`` tag on a commit we know is *recognised*, so ``unapproved`` is the
    honest verdict for it; an unrecognised tag stays ``not_determined``.
    """
    return (commit_or_tag or "").strip().casefold().endswith("-dirty")


def release_seq_for_commit(commit: str) -> int | None:
    """Which numbered fork release ``commit`` is, or ``None`` if we do not know.

    **Tri-state, and ``None`` is a real answer**: a build we cannot place in the
    release sequence cannot be compared against one we can, so the update check must
    report "not determined" rather than assume it is older (which would offer an
    upgrade to someone already ahead) or newer (which would suppress a real one).

    Tolerant of a ``-dirty`` suffix and of case, like :func:`accepts_consumer_flag`:
    a dirty build of a listed commit is still that release for ordering purposes,
    even though its *artifacts* carry the usual dirty-tree caveat.
    """
    key = (commit or "").strip().casefold()
    if key.endswith("-dirty"):
        key = key[: -len("-dirty")]
    return FORK_RELEASE_SEQ_BY_PIN.get(key)


#: The release sequence of the build this Platterpus pins. ``None`` would mean the
#: pin moved without its sequence being recorded, which the test suite refuses.
FORK_PIN_RELEASE_SEQ: Final[int | None] = release_seq_for_commit(FORK_PIN)

#: What the built binary must print. cyanrip's banner is
#: ``cyanrip <version> (<PROJECT_FORK_ID>-g<short sha>)`` (fork
#: ``src/cyanrip_log.c``), and ``meson``'s ``vcs_tag`` fills the sha from
#: ``git rev-parse --short HEAD`` in the source tree — so a correct build of
#: :data:`FORK_PIN` prints exactly this. Verified as the *last* command of the
#: build step: an install that does not identify as the fork is a failed step,
#: not a quiet downgrade.
FORK_EXPECTED_BUILD_TAG: Final[str] = f"{FORK_BRANCH}-g{FORK_PIN}"

#: The full version string the pinned build prints, banner parenthetical excluded.
#:
#: **Recorded because the fork's version no longer tracks upstream's, and because
#: our test doubles were about to lie about it.** Through r1 and r2 the fork carried
#: upstream's string byte for byte (``0.9.4-rc1``) — which we called exactly right,
#: since it means a version number can never answer *"is this the fork?"*; only
#: ``PROJECT_FORK_ID`` can. That property still holds. What it also meant is that r1
#: and r2 were indistinguishable by version, so r3 appends SemVer **build metadata**:
#: ``+platterpus.N``. Upstream will never mint one, so it cannot collide — unlike
#: their withdrawn first attempt (``0.9.4-rc3``), which minted an identifier inside
#: upstream's namespace and was pulled before release for that reason.
#:
#: **Never match on the bare upstream number.** ``0.9.4-rc1`` is answered by stock
#: upstream too. Match ``platterpus-fork`` (the build tag) or the ``+platterpus.``
#: substring; never infer the fork release number from the RC number.
#:
#: This constant exists so the *fakes* cannot drift from the product: several tests
#: simulate the installed fork's ``--version`` output, and every one of them derived
#: the version from a hardcoded ``0.9.4-rc1`` literal. Those tests would have gone on
#: passing against r3 while asserting a string the real binary no longer prints — a
#: harness staler than the product, which is the failure mode CLAUDE.md's "what does
#: my stand-in do that the real thing does not" question exists to catch.
#: Round 7's release drops the `-beta.N` suffix: `0.9.4-rc1+platterpus.5`.
#: Read off the fork's own `HANDSHAKE-RIPPER-VERSION` in round 14 laps 16-19 —
#: `cyanrip 0.9.4-rc2+platterpus.10 (platterpus-fork-gd9c058c)` — a pairing they
#: stated rather than one we inferred.
#: **Rolled to `0.9.4-rc2+platterpus.11` on 2026-09-06, with `FORK_PIN`, and it
#: was nearly missed.** `FORK_EXPECTED_BUILD_TAG` above is *derived* from
#: `FORK_PIN`, so it rolled by itself; this is a hand-maintained literal and did
#: not — leaving `FORK_EXPECTED_BANNER` reading
#: `cyanrip 0.9.4-rc2+platterpus.10 (platterpus-fork-g978f9b0)`, a version and a
#: build tag **no binary has ever printed together**. The 2026-08-18 mis-pairing
#: shape, and the suite was green with it.
#:
#: The guard for exactly this existed one file away —
#: `test_the_under_review_pin_and_version_are_one_pairing_from_one_lap`, written
#: on 2026-09-01 when the *under-review* pair came apart the same way — and had
#: never been extended to the production pair. `docs/testing.md` §5.o: enforce a
#: rule across the codebase, not at the place it was learned. It now has a
#: sibling that derives this pairing from the newest CLOSED round's lap.
#:
#: **Rolled to `0.9.4-rc2+platterpus.12` on 2026-09-12, with `FORK_PIN`, and this
#: time the sibling guard caught it in the same run as the roll.** That is the
#: mechanism above working as designed rather than a near miss:
#: `test_the_PRODUCTION_pin_and_version_are_one_pairing_too` failed with the exact
#: sentence the 2026-09-06 defect needed — *"`FORK_EXPECTED_BUILD_TAG` is DERIVED
#: from the pin and this is a literal, so a roll moves one and not the other"* —
#: and named `round-17-lap-03.md` as the lap that declares the pairing. Read off
#: their closing lap's `HANDSHAKE-RIPPER-VERSION`, not typed from the version we
#: expected to see.
#: **Rolled to `0.9.4-rc2+platterpus.14` on 2026-09-23, with `FORK_PIN`**, read off
#: round 24 lap 1's `HANDSHAKE-RIPPER-VERSION` — `cyanrip 0.9.4-rc2+platterpus.14
#: (platterpus-fork-g3e01bb3)` — and cross-checked against `meson.build` at
#: `3e01bb3` in their tree, which declares the same string.
#: **Rolled to `0.9.4-rc2+platterpus.15` on 2026-09-24, with `FORK_PIN`**, read off
#: round 26 lap 4's `HANDSHAKE-RIPPER-VERSION` — `cyanrip 0.9.4-rc2+platterpus.15
#: (platterpus-fork-gdf91ae7)` — and cross-checked against `meson.build` at
#: `df91ae7` in their tree (line 21), which declares the same string.
#: **Rolled to `0.9.4-rc2+platterpus.16` on 2026-09-26, with `FORK_PIN`**, read off
#: round 27 lap 4's `HANDSHAKE-RIPPER-VERSION` — `cyanrip 0.9.4-rc2+platterpus.16
#: (platterpus-fork-g221a1df)` — and cross-checked against `meson.build` at
#: `221a1df` in their tree (line 21), which declares the same string.
#: **Rolled to `0.9.4-rc2+platterpus.17` on 2026-09-28, with `FORK_PIN`**, read off
#: round 28 lap 8's `HANDSHAKE-RIPPER-VERSION` — `cyanrip 0.9.4-rc2+platterpus.17
#: (platterpus-fork-ge0471f4)` — and cross-checked against `meson.build` at
#: `e0471f4` in their tree (line 21), which declares the same string.
#: **Rolled to `0.9.4-rc2+platterpus.18` on 2026-09-29, with `FORK_PIN`**, read off
#: round 29 lap 3's `HANDSHAKE-RIPPER-VERSION` — `cyanrip 0.9.4-rc2+platterpus.18
#: (platterpus-fork-g51cc789)` — and cross-checked against `meson.build` at
#: `51cc789` in their tree (line 21), which declares the same string.
#: **Rolled to `0.9.4-rc2+platterpus.19` on 2026-10-07, with `FORK_PIN`**, read off
#: round 30 lap 17's `HANDSHAKE-RIPPER-VERSION`, `cyanrip 0.9.4-rc2+platterpus.19
#: (platterpus-fork-g174a134)`, and cross-checked against `meson.build` at `174a134` in
#: their tree (line 21), which declares the same string.
#: **Rolled to `0.9.4-rc2+platterpus.21` on 2026-10-11, with `FORK_PIN`**, read off
#: round 31 lap 4's `HANDSHAKE-RIPPER-VERSION`, `cyanrip 0.9.4-rc2+platterpus.21
#: (platterpus-fork-gca3f3ea)`, and cross-checked against `meson.build` at `ca3f3ea`
#: in their tree, which declares the same string.
#: **Rolled to `0.9.4-rc2+platterpus.22` on 2026-10-14, with `FORK_PIN`**, read off
#: round 32 lap 9's `HANDSHAKE-RIPPER-VERSION`, `cyanrip 0.9.4-rc2+platterpus.22
#: (platterpus-fork-g200530e)`, and cross-checked against `meson.build` at `200530e`
#: in their tree, which declares the same string.
#: **Rolled to `0.9.4-rc3+platterpus.23` on 2026-10-16, with `FORK_PIN`**, read off
#: round 34 lap 3's `HANDSHAKE-RIPPER-VERSION`, `cyanrip 0.9.4-rc3+platterpus.23
#: (platterpus-fork-g891c79e)`, and cross-checked against `meson.build` at `891c79e`.
#: **Rolled to `0.9.4-rc3+platterpus.25` on 2026-10-20, with `FORK_PIN`**, read off
#: round 35 lap 17's `HANDSHAKE-RIPPER-VERSION`, `cyanrip 0.9.4-rc3+platterpus.25
#: (platterpus-fork-g5f1d036)`, and cross-checked against `meson.build` at `5f1d036`.
#: **Rolled to `0.9.4-rc3+platterpus.27` on 2026-10-28, with `FORK_PIN`**, read off
#: round 36 lap 18's `HANDSHAKE-RIPPER-VERSION` and cross-checked against
#: `meson.build:21` at `5aeefc4`, which declares the same string.
#: **Rolled to `0.9.4-rc3+platterpus.28` on 2026-11-03, with `FORK_PIN`**, read off
#: round 37 lap 7's `HANDSHAKE-RIPPER-VERSION` and cross-checked against
#: `meson.build:21` at `3f288fb`, which declares the same string.
#: **Rolled to `0.9.4-rc3+platterpus.30` on 2026-11-11, with `FORK_PIN`**, read off
#: round 38 lap 18's `HANDSHAKE-RIPPER-VERSION` and cross-checked against
#: `meson.build:21` at `5cc1c6b`, which declares the same string.
#: **Rolled to `0.9.4-rc3+platterpus.31` on 2026-11-13, with `FORK_PIN`**, read off
#: round 39 lap 7's `HANDSHAKE-RIPPER-VERSION` and cross-checked against
#: `meson.build:21` at `e531a33`, which declares the same string.
#: **Rolled to `0.9.4-rc3+platterpus.32` on 2026-11-16, with `FORK_PIN`**, read off
#: `meson.build:21` at `edb73dd`, which declares the same string.
#: **Rolled to `0.9.4-rc3+platterpus.34` on 2026-11-18, with `FORK_PIN`**, read off
#: `meson.build:21` at `fb28088`, which declares the same string.
#: **Rolled to `0.9.4-rc3+platterpus.35` on 2026-11-25, with `FORK_PIN`**, read off
#: `meson.build:21` at `1280aa4`, which declares the same string.
#: **Rolled to `0.9.4-rc3+platterpus.37` on 2026-12-07, with `FORK_PIN`**, read off
#: `meson.build:21` at `a815ed3`, which declares the same string.
#: **Rolled to `0.9.4-rc3+platterpus.38` on 2026-12-14, with `FORK_PIN`**, read off
#: `meson.build:21` at `6366c078`, which declares the same string.
#: **Rolled to `0.9.4-rc3+platterpus.39` on 2026-12-23, with `FORK_PIN`**, read off
#: `meson.build:21` at `b01dfff0`, which declares the same string.
#: **Rolled to `0.9.4-rc3+platterpus.40` on 2026-12-26, with `FORK_PIN`**, read off
#: `meson.build:21` at `9559c6fd`, which declares the same string.
#: **Rolled to `0.9.4-rc3+platterpus.41` on 2026-12-29, with `FORK_PIN`**, read off
#: `meson.build:21` at `178ed480`, which declares the same string.
FORK_EXPECTED_VERSION: Final[str] = "0.9.4-rc3+platterpus.41"

#: The exact first line the pinned build prints, assembled from the two above.
FORK_EXPECTED_BANNER: Final[str] = (
    f"cyanrip {FORK_EXPECTED_VERSION} ({FORK_EXPECTED_BUILD_TAG})"
)

# --- History: round 7's proposed next pin, kept as `FORK_RELEASE_4_COMMIT` ---
#
# Round 7 lap 4 asked for `5bc654d` (fork release **r4**, version
# `0.9.4-rc1+platterpus.4`), superseding lap 2's `345241b` (r3), which superseded
# lap 1's `d5d12ec`, which superseded round 6's `ad65a24`. **Four SHAs in one open
# round**, and the fork-release number moved `.3` → `.4` because r4 adds `-dirty`
# to the build tag (our A9), the paranoia semantics in their generated contract
# (A8), and their own release gate. The base stays `0.9.4-rc1` deliberately: the
# maintainer asked for `0.9.5-rc1` and the fork declined with reasons we accept —
# it would mint a number inside upstream's namespace (exactly why `0.9.4-rc3` was
# withdrawn, which we endorsed) and assert a base that does not exist. Our
# `parse_version` returning `(0, 9, 4)` for this tree is *correct*.
#
# (Superseded note, kept for the record: lap 2 asked for `345241b` (fork release r3, version
# `0.9.4-rc1+platterpus.3`) — superseding lap 1's `d5d12ec`, which superseded
# round 6's `ad65a24`. Three SHAs for one unreleased version, and the version
# string is right to be unchanged: `+platterpus.N` increments when a *release*
# happens, not when a commit lands, and this open round is what stops the release.
# Both new commits came out of our own lap-1 file (their release gate, and the
# `Duration:` sign correction), which is the handshake working.
# **The pin did NOT move to it then, on purpose.** Two independent reasons, either
# sufficient:
#
#   * CLAUDE.md's deviation policy forbids switching the container to a new
#     cyanrip pin while a handshake round is open, and round 7 was open.
#   * Their own round-7 §15 asked us to hold: *"We are not releasing r3 while this
#     round is open, and we ask you to hold too. We expect this to take more than
#     one lap."* r3 carries a retraction, a corrected measurement affecting stored
#     records, and a version scheme changed twice.
#
# Recorded here rather than only in the round file so the values are in the code's
# reach when the round closes, and so `test_fork_source` keeps asserting the LIVE
# pin against the newest *closed* round — the check that caught an attempt to move
# it early.
# NOTE on their branch tip vs the pin: `345241b` is the last commit that touches
# `src/`, so it is what the version banner resolves to and what a build must use.
# Their branch tip adds only `tools/release-gate.py` + its test — `meson test`
# reports 20/20 at the pin and 21/21 at the tip, and the executable is identical.
FORK_RELEASE_4_COMMIT: Final[str] = "5bc654d"

#: The commit the **currently open** handshake round proposes as the next pin.
#:
#: **Split out of the constant above on 2026-08-21, because the two were one slot
#: holding two facts with different lifetimes** — the `CLAUDE.md` shape whose tell
#: is a lifetime mismatch stated in the field's own docstring. `5bc654d` is a
#: *durable* fact: fork release 4, whose published flag table lists `--consumer`
#: and `--verify-log`, which is why it is a member of both capability sets below
#: and always will be. "The pin an open round proposes" is a *transient* fact that
#: changes every round. One name served both, so the capability sets and the
#: explanation clause could not be updated independently — and the transient half
#: therefore never was.
#:
#: Measured consequence: it sat at the round-7 value for five rounds, with the
#: comment above it still reading *"round 7 is open"*. So
#: `handshake_approval._why_this_build_is_here` returned `""` for the round-12
#: build, and a rip against it reported a bare *"NOT the build this Platterpus was
#: verified against"* with no reason — the *"every word accurate, the user left
#: thinking something broke"* failure that function exists to prevent, with the
#: mechanism working perfectly and its input rotted.
#:
#: **This is NOT a capability claim, and it is deliberately absent from both sets
#: below.** A build we have not been handed a flag table for has unknown
#: capabilities, and the tri-state's whole point is to say so rather than guess.
#: Round 12's pin is also, by the fork's own policy, not a release and not to be
#: installed — so recording capabilities for it would describe a build nobody
#: runs. The rows go in when it becomes a release or a declared test pin.
#:
#: Hand-set but **not hand-trusted**: `tests/test_handshake_pin_under_review.py`
#: derives the expected value from the newest inbound lap (or a newer filed fork
#: manifest no lap names yet) and fails if this lags it. It is a constant, not a
#: runtime read, because `docs/` is not present in an installed AppImage.
#:
#: **Round 14's pin is different in kind from every previous one: it IS a
#: release** (`0.9.4-rc2+platterpus.10`, `release_seq` 20, channel `beta`), because
#: round 13's close condition was mis-specified precisely by measuring a build
#: that could not be the shipped one. So unlike round 12's, this pin is installed
#: on purpose — CC-2 is a hardware pass on it — and its sequence is recorded in
#: :data:`FORK_RELEASE_SEQ_BY_PIN` above.
#:
#: It still does **not** join the capability sets below, and the reason is
#: unchanged: those record what a flag table has told us a build accepts, and this
#: one is under review rather than approved. `approve_ripper` keys on
#: :data:`FORK_PIN`, which stays at `ddf7ac3` until round 14 closes — so every
#: artifact the acceptance run produces reports `unapproved`, correctly, because
#: the run is the evidence that would approve it.
#:
#: **Round 15 (2026-09-01): `d9c058c` → `978f9b0`, and the lag it left is worth
#: keeping.** Round 14 closed on 2026-08-26 and this constant stayed at the build
#: that close had just *promoted* — so for five days it named `FORK_PIN` itself,
#: `a_round_is_reviewing_a_build()` answered False (correctly), and the acceptance
#: script's `expect-ripper-under-test` demanded a binary the fork had already
#: superseded. The fork's round-15 lap 1 §3 read it off our own rig log.
#:
#: **The mechanism was never the problem and adding one would be the wrong fix.**
#: `tests/test_handshake_pin_under_review.py` derives this value from the newest
#: committed inbound lap, which is precisely what the fork proposed (*"if that
#: value can be read from our `release-manifest.json` … it stops needing an edit
#: per round"*) — one key, one checker. What it cannot do is know about a round
#: whose opener has not arrived: between a close and the next opener there is no
#: newer lap to derive from, so the constant is *correct* and *stale* at the same
#: time. That window is real and this is what it costs; the fix that would close
#: it is a round-16 conversation about what the constant should say when no round
#: is open, not another copy of the value.
#: **Round 16 (2026-09-07): `978f9b0` → `a9aedf0`.** Their lap 1 wire header,
#: lines 10–11: `cyanrip 0.9.4-rc2+platterpus.11 (platterpus-fork-ga9aedf0)`,
#: `HANDSHAKE-PIN: a9aedf0`, declared frozen for the round under S-15. **The
#: version did NOT move with it** — `+platterpus.11` covers both `978f9b0` and
#: `a9aedf0`, so the pairing below carries the same string against a new commit.
#: That is the opposite of the 2026-08-18 mis-pairing and it is legitimate: there
#: the version was stale against a moved pin, here the fork has published both
#: halves against this commit in its own header. Read off the artifact either way.
#: **Moved `a9aedf0` -> `fe4d2c4` on 2026-09-12, when round 17 opened.** Round 16
#: closed GO/GO on `a9aedf0`; round 17 is the RELEASE round and proposes a new
#: candidate. Their lap 1 §2 is explicit that `fe4d2c4` is deliberately NOT the
#: bump: `6a9a080` moved the version, `a2523c4` regenerated the derived artifacts,
#: and `fe4d2c4` is the first commit at which the version and every artifact
#: agree. `6a9a080` is red on its own suite and must never be released.
#: **Moved `fe4d2c4` -> `2cce60d` on 2026-09-18, when round 22 opened**, and it is
#: **the first round in five to open on a new pin** -- rounds 18 through 21 all sat
#: on `fe4d2c4`. `+platterpus.13` was cut on round 21's authority: `release_seq` 23,
#: published to BOTH channels, `round_closed: true`, read off their live
#: `release-manifest.json` rather than transcribed from the lap.
#: **`2cce60d` and round 21's test pin `3952c03` are the same SOURCE** -- their lap 1
#: declares `git diff --stat 3952c03 2cce60d -- src/` empty -- so round 21's hardware
#: session transfers to this pin, which is why round 22 opens with
#: `HANDSHAKE-TEST-PIN: none` and needs no drive at all.
#: **This is NOT :data:`FORK_PIN`**, which stays at `fe4d2c4` until round 22 closes.
#: Switching the installed pin while a round is open is the one thing the deviation
#: policy still requires asking about; a round's OPENING is exactly the moment the
#: subject moves and the approval does not.
#: **Moved `2cce60d` -> `3e01bb3` on 2026-09-23, when round 24 opened.** `+platterpus.14`,
#: `release_seq` 24, published to BOTH channels on round 22's authority before this
#: round opened — read off their live `release-manifest.json` (`channels.stable` and
#: `channels.beta` both name `3e01bb3`), not transcribed from the lap. Round 24's one
#: close condition is our verdict on it. **`FORK_PIN` stays `2cce60d` until round 24
#: closes**, for the same reason as above. **It closed on our gate the same day and
#: `FORK_PIN` rolled with it** — so this is now also the release pin, and it stays
#: here until the next round opens on a new subject.
#: **Moved `3e01bb3` -> `df91ae7` on 2026-09-23, when round 26 opened** on
#: `+platterpus.15`, `release_seq` 25, both channels — read off their live
#: `release-manifest.json`, and `meson.build` at `df91ae7` declares the version.
#: Round 26's close condition is the real test ON this build, installed through our
#: app, so moving this constant IS the mechanism: `expect-ripper-under-test` then
#: demands it and the ripper offer marks it the build the acceptance run needs.
#: **`FORK_PIN` stays `3e01bb3` until round 26 closes** — the approval is the
#: close's to give, and a round opening is when the subject moves and the approval
#: does not. **It closed on our gate on 2026-09-24 and `FORK_PIN` rolled with it**,
#: so this is now also the release pin until the next round opens on a new subject.
#: **Moved `df91ae7` -> `221a1df` on 2026-09-24, when round 27 opened** on
#: `+platterpus.16`, `release_seq` 26, both channels — read off their live
#: `release-manifest.json` at `64a6207`, and `meson.build` at `221a1df` declares the
#: version. Same mechanism as round 26: the close condition is the real test ON this
#: build (their lap 1 §0.1), so moving this constant is what lets section A accept
#: it. A quick run on 0.6.58 with `.16` installed stopped at section A the same day,
#: exactly as their lap 1 predicted. **`FORK_PIN` stays `df91ae7` until round 27
#: closes.** **It closed on our gate on 2026-09-26 and `FORK_PIN` rolled with it**,
#: so this is now also the release pin until round 28 opens on `.17`.
#: **Moved `221a1df` -> `e0471f4` on 2026-09-26, when round 28 opened** on
#: `+platterpus.17`, `release_seq` 27, both channels — read off their live
#: `release-manifest.json` at `8ea8bee`, and `meson.build` at `e0471f4` declares the
#: version. Same mechanism again: close condition 1 is the Full run ON this build
#: from our 0.6.61 (their lap 1 S6), so moving this constant is what lets section A
#: accept it. `git log 221a1df..e0471f4 -- src/` is three commits (`10f36fe`,
#: `ec0fe47`, `ee0221c`) and none touches option parsing. **`FORK_PIN` stays
#: `221a1df` until round 28 closes.** **It closed on our gate on 2026-09-28 and
#: `FORK_PIN` rolled with it**, so this is now also the release pin until round 29
#: opens on a new subject.
#: **Moved `e0471f4` -> `51cc789` on 2026-09-28, when round 29 opened** on
#: `+platterpus.18`, `release_seq` 28, both channels — read off their
#: `release-manifest.json` at `ef34a96`, and `meson.build` at `51cc789` line 21
#: declares the version. Same mechanism as rounds 26 to 28: close condition 1 is the
#: Full run ON this build (their round 29 lap 1 S6), so moving this constant is what
#: lets section A accept it. `.18`'s change to `src/` is five commits of theirs and
#: the merge of upstream's `f8ebf48` (`git log --first-parent e0471f4..51cc789 --
#: src/`), and that merge changes only `musicbrainz.c`; none touches option parsing.
#: **`FORK_PIN` stays `e0471f4` until round 29 closes.** **It closed on our gate on
#: 2026-09-29 and `FORK_PIN` rolled with it**, so this is now also the release pin
#: until round 30 opens on a new subject.
#: **Moved `51cc789` -> `174a134` on 2026-09-30, before round 30 had a lap**, on
#: `+platterpus.19`, `release_seq` 29, both channels — first read off their
#: `release-manifest.json` at `7677b3f5` (filed as
#: `tests/fixtures/fork_release_manifest_7677b3f.json`), because the operator had
#: chosen that the fork hold round 30 lap 1 until the Full run on `.19` existed.
#: The same day the operator overrode R8 point 3 and round 30 lap 1
#: (`docs/handshake/inbound/round-30-lap-01.md`, `HANDSHAKE-PIN: 174a134`) opened
#: the round before the run; `tests/test_handshake_pin_under_review.py` now reads
#: the pin off that lap (a filed manifest wins only when it publishes a release no
#: lap names yet). `meson.build` line 21 at `174a134` declares the version.
#: `.19`'s change to `src/` is five commits past `.18` (`git log 51cc789..174a134 --
#: src/`: `bf50705`, `9669d84`, `fb31a2b`, `22f7aae`, `ad11743`), the five their
#: round 29 lap 3 S18 names. **`FORK_PIN` stays `51cc789`**, round 29's approval.
#: **Moved `174a134` -> `5704062` on 2026-10-06**, on `+platterpus.20`, `release_seq`
#: 30, published to the fork's BETA channel only (stable stays `.19`), inside round 30
#: while it is open: the operator's close conditions of 2026-10-05 are betas of both
#: applications and an acceptance run of both on that pair, and our round 30 lap 12's
#: PIN-POLICY said this pin moves to `.20` in our 0.6.66 beta once `.20` is on beta.
#: Derived from their tree, not a lap: `release-manifest.json` at `b62650d`, filed as
#: `tests/fixtures/fork_release_manifest_b62650d.json`; `meson.build` at `5704062`
#: declares `0.9.4-rc2+platterpus.20`; `174a134` is its ancestor, and `git log
#: 174a134..5704062 -- src/` is the nineteen commits their release plan's §2 names.
#: Their `PROVIDER-CONTRACT.md` at `5704062` (built at `g5fd7b1e`, whose `src/` and
#: `meson.build` equal `5704062`'s) is byte-identical to the one filed with their
#: round 30 lap 11 (`g8ab9a8d`) but for its `Build:` line, so the inventory and the
#: parser read `.20` as verified then. **`FORK_PIN` stays `51cc789`.**
#: **Moved `5704062` -> `174a134` on 2026-10-07**, when round 30 closed on our gate and
#: `FORK_PIN` rolled to round 30's declared pin, `174a134`. No round is reviewing a
#: build until round 31 opens and names `.21`, so the two pins coincide and
#: `a_round_is_reviewing_a_build()` answers False until then.
#: **Moved `174a134` -> `ca3f3ea` the same day**, on `+platterpus.21`, `release_seq`
#: 31, published to BOTH channels on round 30's authority with `round_closed: true`,
#: so it is round 31's subject (their round-31 lap 1 is theirs to write and names
#: it). Derived from their tree, not a lap: `release-manifest.json` at `edf6b2c`,
#: filed as `tests/fixtures/fork_release_manifest_edf6b2c.json`. `git diff 5704062
#: ca3f3ea -- src/` is empty, so `.21` is `.20`'s program, the build round 30's
#: closing run tested; `meson.build` differs only in its version line, which declares
#: `0.9.4-rc2+platterpus.21`; and `PROVIDER-CONTRACT.md` differs from `.20`'s only in
#: its `Build:` line (`g0df8784`). Its compiled `Handshake:` state, generated from
#: their round files by `tools/gen-handshake-state.py` on a `git archive` of
#: `ca3f3ea`, is "round 30 lap 17 closed, verdict GO". **`FORK_PIN` stays
#: `174a134`** until round 31 closes.
#: **Round 31 closed on our gate on 2026-10-11** and `FORK_PIN` rolled to `ca3f3ea`,
#: so the two pins coincide again and `a_round_is_reviewing_a_build()` answers False
#: until round 32 opens and names `.22`.
#: **Moved `ca3f3ea` -> `200530e` on 2026-10-12, when round 32 opened** on
#: `+platterpus.22`, `release_seq` 32, both channels: their round 32 lap 1
#: (`docs/handshake/inbound/round-32-lap-01.md`, `HANDSHAKE-PIN: 200530e`) names it,
#: their `release-manifest.json` at `ca27b95` resolves both channels to it (filed as
#: `tests/fixtures/fork_release_manifest_ca27b95.json`), and `meson.build` line 21 at
#: `200530e` declares the version. `git diff ca3f3ea 200530e -- src/` touches two
#: files and no option parsing: the one-frame tally's new label (`Tracks matched on
#: one frame only`), the repeat-limit line naming a last read that was not kept, and
#: the `Gaps:` row for a pregap whose search failed, the three wordings our round 31
#: lap 2 accepted and 0.7.101 reads. Its `PROVIDER-CONTRACT.md` (built at
#: `g1fc27b8`, one commit before `200530e` with the same `src/` and `meson.build`)
#: is filed as `round-32-lap-01-provider-contract-g1fc27b8.md`. Close condition 1 is
#: the Full run ON this build (their lap 1 S6). **`FORK_PIN` stays `ca3f3ea` until
#: round 32 closes.**
#: **Round 32 closed on 2026-10-14** and `FORK_PIN` rolled to `200530e`, so the two
#: pins coincide again and `a_round_is_reviewing_a_build()` answers False until
#: round 33 opens and names its build.
#: **Moved `200530e` -> `891c79e` on 2026-10-15, on the operator's word, for round
#: 34** on `+platterpus.23` (upstream rc3), `release_seq` 33, beta only: their
#: manifest at `b06d20e` names it (`tests/fixtures/fork_release_manifest_b06d20e.json`)
#: and `meson.build` at `891c79e` declares the version. Its `PROVIDER-CONTRACT.md`
#: (built at `g3f71347`, whose `src/` and `meson.build` equal `891c79e`'s) is filed
#: as `round-34-lap-01-provider-contract-g3f71347.md`; P1 keeps `--consumer` and
#: `-Y`, and drops the short `-u`, which we never send. **`FORK_PIN` stays
#: `200530e` until round 34 closes.**
#: **Round 34 closed on 2026-10-16** and `FORK_PIN` rolled to `891c79e`.
#: **Moved `891c79e` -> `93afa15` on 2026-10-16 for round 35**, which their lap 1
#: opens on `+platterpus.24` (`release_seq` 35, beta only): their manifest at
#: `40d319c` names it (`tests/fixtures/fork_release_manifest_40d319c.json`) and
#: `meson.build` at `93afa15` declares the version. Its `PROVIDER-CONTRACT.md` (built
#: at `g16b9469`, whose `src/` and `meson.build` equal `93afa15`'s) is filed as
#: `round-35-lap-01-provider-contract-g16b9469.md`; P1 adds `--prefer-disc-isrc` and
#: keeps `--consumer` and `-Y`. **`FORK_PIN` stays `891c79e` until round 35 closes.**
#: **Moved `93afa15` -> `5f1d036` on 2026-10-19, still round 35**: their lap 15
#: (`cyanrip@1279445a`) moves the round's pin to `+platterpus.25` on the operator's
#: override of R4, and its run to `.25` (S5, S6). Their manifest at `44d3cf3` names
#: it (`release_seq` 36, beta only; `tests/fixtures/fork_release_manifest_44d3cf3.json`)
#: and `meson.build` at `5f1d036` declares the version. Its `PROVIDER-CONTRACT.md`
#: (built at `g3e978f9`, whose `src/` and `meson.build` equal `5f1d036`'s) is filed
#: as `round-35-lap-15-provider-contract-g3e978f9.md`; P1 keeps `--consumer`,
#: `--prefer-disc-isrc` and `-Y`. **`FORK_PIN` stays `891c79e` until round 35
#: closes.**
#: **Round 35 closed on 2026-10-20** and `FORK_PIN` rolled to `5f1d036`, so the two
#: pins coincided while round 36's lap 1 opened on `.25`, the newest released pair.
#: **Moved `5f1d036` -> `ca0f097` on 2026-10-21, still round 36**, on the owner's
#: word of that day, *"Yes: once .26 is released, move round 36's pin to .26."*, which
#: their lap 4's PIN-POLICY quotes too. `.26` is published on beta at `a085d19`
#: (`release_seq` 37, `round_closed: false`;
#: `tests/fixtures/fork_release_manifest_a085d19.json`), merged at `32d17db` (their
#: PR #57), and `meson.build` line 21 at `ca0f097` declares the version. Its
#: `PROVIDER-CONTRACT.md` (built at `ge2b52b1`, whose `src/` and `meson.build` equal
#: `ca0f097`'s) is filed as `round-36-lap-04-provider-contract-ge2b52b1.md`; P1 keeps
#: `--consumer` (line 58), `--prefer-disc-isrc` (line 60) and `-Y` (line 109).
#: **`FORK_PIN` stays `5f1d036` until round 36 closes.**
#: **Moved `ca0f097` -> `5aeefc4` on 2026-10-26, still round 36**, on the owner's
#: word of that day, *"Round 36: .27 with the Recordable: fix and the track 9 pregap
#: record, then a Full run of the reference disc"*, which our lap 9's PIN-POLICY and
#: their lap 10's record. `.27` is published on beta at `a3f7043` (`release_seq` 38,
#: `round_closed: false`; `tests/fixtures/fork_release_manifest_a3f7043.json`),
#: merged at `52501ed` (their PR #61), and `meson.build` line 21 at `5aeefc4`
#: declares the version. Its `PROVIDER-CONTRACT.md` (built at `g580c46c`, whose
#: `src/` and `meson.build` equal `5aeefc4`'s) is filed as
#: `round-36-lap-10-provider-contract-g580c46c.md`; P1 keeps `--consumer` (line 58),
#: `--prefer-disc-isrc` (line 60) and `-Y` (line 110), and adds
#: `--prefer-accuraterip-match` (line 61). **`FORK_PIN` stays `5f1d036` until round
#: 36 closes.**
#: **Round 36 closed on 2026-10-28** and `FORK_PIN` rolled to `5aeefc4`; round 37's
#: lap 1 opened on `.27`, the newest released pair, so the two pins coincided.
#: **Moved `5aeefc4` -> `3f288fb` on 2026-11-03, round 37**, at `.28`'s release, on
#: the owner's word of 2026-10-29 (R4), which their lap 4's PIN-POLICY records. `.28`
#: is published on beta at `8a9a21d` (`release_seq` 39, `round_closed: false`;
#: `tests/fixtures/fork_release_manifest_8a9a21d.json`), merged at `70e7a71` (their
#: PR #79), and `meson.build` line 21 at `3f288fb` declares the version. Its
#: `PROVIDER-CONTRACT.md` (built at `gef413b1`, whose `src/` and `meson.build` equal
#: `3f288fb`'s; source anchor `aac0811f4fd28a6c` recomputed at both) is filed as
#: `round-37-lap-04-provider-contract-gef413b1.md`; P1 keeps `--consumer` (line 58),
#: `--prefer-disc-isrc` (line 60), `--prefer-accuraterip-match` (line 61) and `-Y`
#: (line 111), and adds `--reread-time-limit` (line 62), which we read and do not
#: send. **`FORK_PIN` stays `5aeefc4` until round 37 closes.**
#: **Round 37 closed on 2026-11-03** and `FORK_PIN` rolled to `3f288fb`; round 38's
#: lap 1 opened on `.28`, the newest released pair, so the two pins coincided.
#: **Moved `3f288fb` -> `8d2ca72` on 2026-11-04, round 38**, at `.29`'s release, on
#: their operator's word of that day, *"Yes to all"*, which their lap 5's PIN-POLICY
#: records (their lap 1's said the pin moves only on that word). `.29` is published
#: on beta at `1d7a1a4` (`release_seq` 40, `round_closed: false`;
#: `tests/fixtures/fork_release_manifest_1d7a1a4.json`), merged at `8b891645` (their
#: PR #92), and `meson.build` line 21 at `8d2ca72` declares the version. Its
#: `PROVIDER-CONTRACT.md` (built at `g2a06e064`, whose `src/` and `meson.build` equal
#: `8d2ca72`'s; source anchor `70549c5b81227f06` recomputed at both) is filed as
#: `round-38-lap-05-provider-contract-g2a06e064.md`; P1 keeps `--consumer` (line 58),
#: `--prefer-disc-isrc` (line 60), `--prefer-accuraterip-match` (line 61),
#: `--reread-time-limit` (line 62), which we read and do not send, and `-Y` (line
#: 111). **`FORK_PIN` stays `3f288fb` until round 38 closes.**
#: **Moved `8d2ca72` -> `5cc1c6b` on 2026-11-05, round 38**, at `.30`'s release, on
#: their owner's word of that day, *"ya, i think it makes sense to do our testing
#: with the new release and everything it has already improved"*, which their lap
#: 12's PIN-POLICY records; our owner's word for the same, that day: the fork
#: releases `.30` "so we can do the testing on the new version with its
#: improvements". `.30` is published on beta at `1c8099c3` (`release_seq` 41,
#: `round_closed: false`; `tests/fixtures/fork_release_manifest_1c8099c3.json`),
#: merged at `581a9a78` (their PR #100), and `meson.build` line 21 at `5cc1c6b`
#: declares the version. Its `PROVIDER-CONTRACT.md` (built at `g0c276fc`, whose
#: `src/` and `meson.build` equal `5cc1c6b`'s; source anchor `ea7e371fa0b470b1`
#: recomputed at both) is filed as `round-38-lap-12-provider-contract-g0c276fc.md`;
#: P1 keeps `--consumer` (line 58), `--prefer-disc-isrc` (line 60),
#: `--prefer-accuraterip-match` (line 61), `--reread-time-limit` (line 62) and `-Y`
#: (line 113), and adds `--read-vendor-settings` (line 63) and `--keep-every-read`
#: (line 64), which an app rip does not send (our round 38 rig scripts send
#: `--read-vendor-settings`). **`FORK_PIN` stays `3f288fb` until round 38 closes.**
#: **Round 38 closed on 2026-11-11** and `FORK_PIN` rolled to `5cc1c6b`, so the two
#: pins coincide until round 39 names `.31`.
#: **Moved `5cc1c6b` -> `e531a33` on 2026-11-11, round 39**, which their lap 1
#: (`docs/handshake/inbound/round-39-lap-01.md`, `HANDSHAKE-PIN: e531a33`) opens on
#: `.31`, published on beta by the same pull request on their owner's word of that
#: day, *"both applications release their next version with everything fixed so
#: far, nothing held back"* (their S2). `.31` is published at `73f65d7f`
#: (`release_seq` 42, `round_closed: false`;
#: `tests/fixtures/fork_release_manifest_73f65d7f.json`), and `meson.build` line 21
#: at `e531a33` declares the version. Its `PROVIDER-CONTRACT.md` (built at
#: `g6eacb8b`, whose `src/` and `meson.build` equal `e531a33`'s; source anchor
#: `552afad4d7bed301` recomputed by their method at both) is filed as
#: `round-39-lap-01-provider-contract-g6eacb8b.md`; P1 keeps every option `.30`'s
#: does at the same line up to `--reread-time-limit` (62), adds
#: `--reread-until-accuraterip` (63), which we send on every `-Z` pass
#: (`adapters/reread_until_accuraterip_args.py`), and moves
#: `--read-vendor-settings` (64), `--keep-every-read` (65) and `-Y` (114) down one.
#: **`FORK_PIN` stays `5cc1c6b` until round 39 closes.** **Round 39 closed on
#: 2026-11-13** and `FORK_PIN` rolled to `e531a33`, so the two pins coincide until
#: round 40 names the fork's next build.
#: **Moved `e531a33` -> `edb73dd` on 2026-11-13, round 40**, which their lap 1
#: (`docs/handshake/inbound/round-40-lap-01.md`, `HANDSHAKE-PIN: edb73dd`) opens on
#: `.32`, published on beta by the same pull request on their owner's word of that
#: day, *"do your own thing if you can without their input"* (their
#: READY-TO-READ; S2). `.32` is published at `73cb652e` (`release_seq` 43,
#: `round_closed: false`; `tests/fixtures/fork_release_manifest_73cb652e.json`),
#: and `meson.build` line 21 at `edb73dd` declares the version. Its
#: `PROVIDER-CONTRACT.md` (built at `gbfe2766`, whose `src/` and `meson.build`
#: equal `edb73dd`'s; source anchor `c043ff9a9c4d6d93` recomputed by their method
#: at both) is filed as `round-40-lap-01-provider-contract-gbfe2766.md`; its P1 is
#: byte-identical to `.31`'s, so every gated option sits at the same line.
#: **`FORK_PIN` stays `e531a33` until round 40 closes.**
#: **Moved `edb73dd` -> `13bec0a` on 2026-11-16, round 41**, which their lap 1
#: (`docs/handshake/inbound/round-41-lap-01.md`, `HANDSHAKE-PIN: 13bec0a`) opens on
#: `.33`, published on beta by the same pull request on their owner's word of that
#: day, *"do all recommendations"* (their READY-TO-READ; S2). `.33` is published at
#: `57cbf654` (`release_seq` 45, `round_closed: false`;
#: `tests/fixtures/fork_release_manifest_57cbf654.json`), and `meson.build` line 21
#: at `13bec0a` declares the version. Its `PROVIDER-CONTRACT.md` (built at
#: `g965ca8b`, whose `src/` and `meson.build` equal `13bec0a`'s; source anchor
#: `3a7f0fee355883a7` recomputed by their method at both) is filed as
#: `round-41-lap-01-provider-contract-g965ca8b.md`; its P1 differs from `.32`'s only
#: in `-H`'s help text, so every gated option sits at the same line.
#: **`FORK_PIN` stays `edb73dd` until round 41 closes.**
#: **Moved `13bec0a` -> `fb28088` on 2026-11-16, still round 41**, at their lap 3's
#: S9 (`docs/handshake/inbound/round-41-lap-03.md`, `HANDSHAKE-PIN: fb28088`), which
#: asks to review `.34` in place of `.33` because our 0.7.127, which would have
#: named `.33`, had not shipped; our owner accepted that day. `.34` is published at
#: `d7385d18` (`release_seq` 46, `round_closed: false`;
#: `tests/fixtures/fork_release_manifest_d7385d18.json`), and `meson.build` line 21
#: at `fb28088` declares the version. Its `PROVIDER-CONTRACT.md` (built at
#: `g3069c11`, whose `src/` and `meson.build` equal `fb28088`'s; source anchor
#: `6343712aa598c2d8` recomputed by their method at both) is filed as
#: `round-41-lap-03-provider-contract-g3069c11.md`; its P1 is byte-identical to
#: `.33`'s, so every gated option sits at the same line.
#: **`FORK_PIN` stays `edb73dd` until round 41 closes.**
#: **Moved `fb28088` -> `1280aa4` on 2026-11-23, round 42**, which their lap 1
#: (`docs/handshake/inbound/round-42-lap-01.md`, `HANDSHAKE-PIN: 1280aa4`) opens on
#: `.35`, the newest release of each side (v8 R8 point 3), on their owner's words
#: of 2026-11-17 and 2026-11-23 (their READY-TO-READ). `.35` was published on beta
#: at `d7dfec93` (`release_seq` 47, `handshake_round` 41, `round_closed: false`;
#: `tests/fixtures/fork_release_manifest_d7dfec93.json`), and `meson.build` line 21
#: at `1280aa4` declares the version. Its `PROVIDER-CONTRACT.md` (built at
#: `g11c2d91`, whose `src/` and `meson.build` equal `1280aa4`'s; source anchor
#: `177406a756af7d73` recomputed by their method at both, the same method giving
#: `.34`'s `6343712aa598c2d8` at `fb28088`) is filed as
#: `round-42-lap-01-provider-contract-g11c2d91.md`; its P1 differs from `.34`'s
#: only in `--prefer-disc-isrc`'s help text (now a no-op: the disc's ISRC wins by
#: default, their lap 1 S4), so every gated option sits at the same line.
#: **`FORK_PIN` stays `fb28088` until round 42 closes.**
#: **Moved `ed95bf2` -> `a815ed3` on 2026-12-03, still round 44**: their lap 5
#: (`HANDSHAKE-PIN: a815ed3`) names `.37`, published on beta at `9b99446`
#: (`release_seq` 52, `handshake_round` 44, `round_closed: false`), the pin round 44
#: closes on under their owner's override of 2026-12-02; `meson.build` line 21 at
#: `a815ed3` declares the version. Its `PROVIDER-CONTRACT.md` (built at `g01fbb78`,
#: whose `src/` and `meson.build` equal `a815ed3`'s) is filed as
#: `round-44-lap-05-provider-contract-g01fbb78.md`, beside its `.json`.
#: **`FORK_PIN` stays `1280aa4` until round 44 closes.**
#: **Moved `a815ed3` -> `6366c07` on 2026-12-09, round 45**: the fork's lap 9
#: (`docs/handshake/inbound/round-45-lap-09.md`, its PIN-POLICY and S8) names `.38`
#: at `6366c078557c…`, rebuilt with our status's part B on their owner's word of
#: 2026-12-09, round 45's build under test, replacing `1a05e185`, which was never
#: published and never named here. It is NOT published: their
#: `release-manifest.json` at `6366c078` still resolves both channels to `.37`
#: (`release_seq` 53), and `.38` goes on beta after our 0.7.135 reads it (their
#: S8), so :data:`PIN_UNDER_REVIEW_IS_PUBLISHED` is False and
#: :data:`FORK_RELEASE_SEQ_BY_PIN` has no row for it, as for round 16's `a9aedf0`.
#: Their lap names it in `HANDSHAKE-PIN-POLICY` with `HANDSHAKE-TEST-PIN: none`, as
#: their round 45 lap 5 S12 (A) proposed and our lap 6 S6 accepted, so it is named
#: here and not as :data:`FORK_TEST_PIN`. `meson.build` line 21 at `6366c078`
#: declares the version. Its `PROVIDER-CONTRACT.md` (built at `g43349d5`, whose
#: `src/` and `meson.build` equal `6366c078`'s: `git diff --shortstat 43349d5
#: 6366c078 -- src meson.build` is empty) is filed as
#: `round-45-lap-09-provider-contract-g43349d5.md`, beside its `.json`.
#: **`FORK_PIN` stays `a815ed3` until round 45 closes.**
#: **Moved `6366c07` -> `b01dfff` on 2026-12-16, round 46**: the fork's lap 3
#: (`docs/handshake/inbound/round-46-lap-03.md`, its `HANDSHAKE-VERDICT-SOURCE`
#: and S2) names `.39` rebuilt at `b01dfff08ce5…`, `.39` with their S44 (the
#: per-track stop, `--stop-track-file`) and S45 (each read's own time), the build
#: round 46 reviews under their owner's override of R8 point 3 (their lap 1),
#: replacing `ab41c79f`, which was never published and never named here. It is NOT
#: published: their `release-manifest.json` at `b01dfff0` resolves both channels
#: to `.38` (`release_seq` 55), and `.39` goes on beta after our 0.7.138 reads it
#: (their S2), so :data:`PIN_UNDER_REVIEW_IS_PUBLISHED` is False and
#: :data:`FORK_RELEASE_SEQ_BY_PIN` has no row for it, as for `.38` on 2026-12-09.
#: `HANDSHAKE-PIN` names `.38`, the approved pin, with `HANDSHAKE-TEST-PIN: none`;
#: the build under review is named in the verdict source, which
#: `tests/test_handshake_pin_under_review.py` reads. `meson.build` line 21 at
#: `b01dfff0` declares the version. Its `PROVIDER-CONTRACT.md` (built at
#: `g8e710b4`, whose `src/` and `meson.build` equal `b01dfff0`'s: `git diff
#: --shortstat 8e710b44 b01dfff0 -- src meson.build` is empty) is filed as
#: `round-46-lap-03-provider-contract-g8e710b4.md`, beside its `.json`.
#: **`FORK_PIN` stays `6366c07` until round 46 closes.** Published on beta at
#: `release_seq` 56 on 2026-12-17 (see :data:`PIN_UNDER_REVIEW_IS_PUBLISHED`).
#: **Moved `b01dfff` -> `9559c6f` on 2026-12-23, round 47**: the fork's lap 1
#: (`docs/handshake/inbound/round-47-lap-01.md`, its `HANDSHAKE-VERDICT-SOURCE`
#: and S4) names `.40` built at `9559c6f`, the build round 47 reviews under their
#: owner's override of R8 point 3. It is NOT published: it goes on beta at that
#: commit the day our 0.7.141, which reads its wordings, is out (their S10), so
#: :data:`PIN_UNDER_REVIEW_IS_PUBLISHED` is False and it has no release row, as
#: for `.39` on 2026-12-16. `meson.build` line 21 there declares the version. Its
#: `PROVIDER-CONTRACT.md` (built at `g4a7b8a6`, whose `src/` and `meson.build`
#: equal `9559c6fd`'s) is filed as `round-47-lap-01-provider-contract-g4a7b8a6.md`,
#: beside its `.json`. **`FORK_PIN` stays `b01dfff` until round 47 closes.**
#: Published on beta at `release_seq` 58 on 2026-12-23. Their lap 3 S6 regenerated
#: the contract from the same sources, seven failure messages longer: filed as
#: `round-47-lap-03-provider-contract-g9ff2d13.md`.
#: **Moved `9559c6f` -> `178ed48` on 2026-12-27, round 48**: the fork's lap 1
#: (`docs/handshake/inbound/round-48-lap-01.md`, its `HANDSHAKE-VERDICT-SOURCE`
#: and S4) names `.41` built at `178ed48`, the build round 48 reviews under their
#: owner's override of R8 point 3. It is NOT published: it goes on beta at that
#: commit once a release of ours reads its wordings and names it (their S9), so
#: :data:`PIN_UNDER_REVIEW_IS_PUBLISHED` is False and it has no release row, as
#: for `.40` on 2026-12-23. (Published on both channels at `release_seq` 60 later
#: that day.) `meson.build` line 21 there declares the version. Its
#: `PROVIDER-CONTRACT.md` (built at `gb5be292`, whose `src/` and `meson.build`
#: equal `178ed480`'s) is filed as `round-48-lap-01-provider-contract-gb5be292.md`,
#: beside its `.json`. **`FORK_PIN` stays `9559c6f` until round 48 closes.**
#: **Moved `178ed48` -> `132256a` on 2026-12-29**: the fork published `.42`, built and
#: proved at `132256ae`, inside round 49
#: (`tests/fixtures/fork_release_manifest_e7ee14c.json`). `.42` before our 0.7.144 is
#: what both sides agreed (their round 48 lap 9 S15, our lap 10 S5). Its
#: `PROVIDER-CONTRACT.md` (built at `g153d790`, whose `src/` and `meson.build` equal
#: `132256ae`'s) is filed as `round-48-lap-09-provider-contract-g153d790.md`, beside
#: its `.json`. **`FORK_PIN` stays `178ed48` until round 49 closes.**
PIN_UNDER_REVIEW: Final[str] = "132256a"

#: The ``meson setup`` options the fork's manifest names for
#: :data:`PIN_UNDER_REVIEW` (the manifest's ``build`` line for its channel row),
#: for the reason :data:`FORK_PIN_MESON_OPTIONS` gives. Held to the manifest by
#: `tests/test_fork_source.py`; moves with the pin. For `.38` (`6366c07`, from
#: 2026-12-09), which has no manifest row yet, the options are the ones its build
#: was made with in the fork's round 45 lap 9 S8 ("Built from `git archive
#: 6366c078` with `-Ddeclare_released=true`"), the same as `.37`'s row. For `.39`
#: (`b01dfff`, from 2026-12-16), also with no row: the fork's laps 1 and 3 state
#: no options for it, and every row of their manifest at `b01dfff0` names
#: `-Ddeclare_released=true`, so the wizard builds it the one way it builds `.38`.
#: Its beta row at `8ece7925` (2026-12-17) names the same options. For `.40`
#: (`9559c6f`, from 2026-12-23), with no row yet: the fork's round 47 lap 1 S4
#: proved its `git archive` build "declared released", the same option. For `.41`
#: (`178ed48`, from 2026-12-27), with no row yet: their round 48 lap 1 S4 says the
#: same of its build, and both its rows at `0747e89a` name the same option. For `.42`
#: (`132256a`, from 2026-12-29): its row at `e7ee14cb` names it too.
PIN_UNDER_REVIEW_MESON_OPTIONS: Final[tuple[str, ...]] = ("-Ddeclare_released=true",)

#: The round :data:`PIN_UNDER_REVIEW` belongs to. **Stated, like
#: :data:`FORK_TEST_PIN_ROUND`, and held to the record by
#: `tests/test_handshake_pin_under_review.py`.** It exists so a test pin can be
#: matched to the round that nominated it: before 2026-09-23 the rig's install
#: target compared the two pins and nothing else, so opening round 24 — which
#: declares `HANDSHAKE-TEST-PIN: none` — would have sent an operator to round 21's
#: retired test pin `3952c03` and marked it "INSTALL THIS ONE".
#: **25 from 2026-09-23**: round 25 declares `HANDSHAKE-PIN: 3e01bb3` unchanged and
#: reviews shared TEXT, not a build — so the pin is the production pin, and
#: `a_round_is_reviewing_a_build()` answers False, correctly.
#: **26 from 2026-09-23**: round 26 names `df91ae7` and reviews it on a drive, so
#: `a_round_is_reviewing_a_build()` answers True again.
#: **27 from 2026-09-24**: round 27 names `221a1df` and reviews it on a drive.
#: **28 from 2026-09-26**: round 28 names `e0471f4` and reviews it on a drive.
#: **29 from 2026-09-28**: round 29 names `51cc789` and reviews it on a drive.
#: **30 from 2026-09-30**: `.19`, published on round 29's authority, is round 30's
#: subject; round 30 lap 1 names it and opened before the Full run, under the
#: operator's override of R8 point 3 (see :data:`PIN_UNDER_REVIEW`).
#: **Still 30 for `.20` from 2026-10-06**: published inside round 30 while it is open
#: (`round_closed: false`), so its review is round 30's closing run, not round 31's.
#: **31 from 2026-10-07**: `.21`, published on round 30's authority after it closed
#: (`round_closed: true`), is round 31's subject.
#: **32 from 2026-10-12**: `.22`, published on both channels under v8 §6b, is round
#: 32's subject, and their round 32 lap 1 names it.
#: **33 from 2026-10-14**: round 33 reviews `.22` again (its main task is HR-2), as
#: their round 33 lap 1 names it, so the pin under review is unchanged.
#: **34 from 2026-10-15**: `.23`, published on beta after round 33 closed, is round
#: 34's subject; 0.7.106 ships with it under review before their lap 1 opens it.
#: **35 from 2026-10-16**: `.24` is round 35's subject, as their lap 1 names it.
#: **36 from 2026-10-21**: their lap 1 opens round 36 on `.25` (the newest released
#: pair); the pin moves to `.26` when it is released, on the owner's word of that day.
#: **Still 36 for `.26` from 2026-10-21**: published on beta inside round 36 while it
#: is open (`round_closed: false`), so its review is round 36's closing run.
#: **Still 36 for `.27` from 2026-10-26**: the same, one build along (`release_seq`
#: 38, `handshake_round` 36, `round_closed: false`).
#: **37 from 2026-10-29**: their lap 1 opens round 37 on `.27`, the newest released
#: pair; the pin moves to `.28` when it is released, on the owner's word (R4).
#: **Still 37 for `.28` from 2026-11-03**: published on beta inside round 37 while it
#: is open (`release_seq` 39, `handshake_round` 37, `round_closed: false`).
#: **38 from 2026-11-04**: their lap 1 opens round 38 on `.28`, the newest released
#: pair, reviewing `.29`; the pin moves to `.29` when it is released, on the owner's word.
#: **Still 38 for `.29` (2026-11-04) and `.30` (2026-11-05)**: each published on beta
#: inside round 38 while it is open (`release_seq` 40 and 41, `round_closed: false`).
#: **39 from 2026-11-11**: their lap 1 opens round 39 on `.31` (`release_seq` 42,
#: `handshake_round` 39, `round_closed: false`).
#: **40 from 2026-11-13**: their lap 1 opens round 40 on `.32` (`release_seq` 43,
#: `handshake_round` 40, `round_closed: false`).
#: **41 from 2026-11-16**: their lap 1 opens round 41 on `.33` (`release_seq` 45,
#: `handshake_round` 41, `round_closed: false`).
#: **Still 41 for `.34` from 2026-11-16**: published on beta inside round 41 while it
#: is open (`release_seq` 46, `handshake_round` 41, `round_closed: false`), and
#: named in place of `.33` at their lap 3's S9 on our owner's word.
#: **42 from 2026-11-23**: their lap 1 opens round 42 on `.35`, published on beta
#: during round 41 (`release_seq` 47, `handshake_round` 41, `round_closed: false`)
#: and not its subject, so round 42 is the round that reviews it.
#: **43 from 2026-11-26**: their lap 1 opens round 43 on `.35` again, `FORK_PIN` since
#: round 42 closed; `.36` is built inside it, published after our 0.7.131 (their S4).
#: **44 from 2026-11-30**: `.36` at `ed95bf2`, published on beta after round 43
#: closed (`release_seq` 51, `handshake_round` 43, `round_closed: true`).
#: **Still 44 for `.37` from 2026-12-03**: published on beta inside round 44 while it
#: is open (`release_seq` 52, `handshake_round` 44, `round_closed: false`), the
#: round's closing pin under their owner's override (their lap 5's PIN-POLICY).
#: **45 from 2026-12-08**: their lap 1 opens round 45 on `.37`, `FORK_PIN` since
#: round 44 closed; `.38` is built inside it and published after our 0.7.135
#: (their S4), under their owner's override of R8 point 3.
#: **Still 45 for `.38` at `6366c07` from 2026-12-09**: built inside round 45 and
#: not published (their lap 9 S8), the build the round closes on (their S4, S40).
#: **46 from 2026-12-16**: their lap 1 names `.38` the pin and `.39` built, unpublished.
#: **Still 46 for `.39` at `b01dfff` from 2026-12-16**: rebuilt inside round 46 with
#: their S44 and S45 and not published (their lap 3 S2), the build the round
#: closes on (their lap 1's override of R8 point 3).
#: **47 from 2026-12-23**: their lap 1 opens round 47 on `.39` and reviews `.40`.
#: **48 from 2026-12-27**: their lap 1 opens round 48 on `.40` and reviews `.41`.
#: **49 from 2026-12-29**: `.42` is published after round 48 closed, so the next round
#: reviews it (our lap 10 S14), which their lap 1 opens.
PIN_UNDER_REVIEW_ROUND: Final[int] = 49

#: Whether the fork has PUBLISHED :data:`PIN_UNDER_REVIEW` as a numbered release.
#:
#: **Set deliberately every round, and it is checked against reality rather than
#: believed.** `tests/test_rig_scripts.py::test_the_pin_under_review_has_a_release_sequence`
#: asserts this flag agrees with whether `FORK_RELEASE_SEQ_BY_PIN` actually carries
#: a row, in **both** directions — so declaring `True` without a row fails (the
#: 2026-08-17 defect: the offer telling someone on a published release they are on
#: *"a mid-round test pin, or a commit installed by hand"*), and leaving a stale row
#: behind after declaring `False` fails too.
#:
#: **Why it is a declaration and not a lookup.** The fact lives in the fork's
#: `release-manifest.json`, which we cannot read at test time, and inventing a
#: sequence to quiet a red test would make the check pass for the wrong reason.
#:
#: **`False` for round 16, and the consequence was real.** Their lap 1 opened on
#: `a9aedf0`, which is absent from both their ledger (tops out at `978f9b0`,
#: `release_seq` 21) and their manifest. Round 15 was *"the first pin chosen as a
#: subject by having been released"* — one round, not a standing rule — so a
#: nominated pin is legitimate and no row should be invented for it.
#:
#: What it cost: `--install-ripper a9aedf0` and the `--install-ripper list` menu
#: reach the build, but the **update offer** cannot, because that reads their
#: manifest. `ripper_choices()` then had no GUI caller (`ui/ripper_picker.py`, Choose
#: a build…, is one now), so a GUI-only operator had no route to the build an open
#: round reviewed — a KDD-17 gap, raised with the fork as a NEXT-ROUND ask rather
#: than a blocker, as it did not make the reviewed pin unsafe.
#:
#: **`True` for round 17, and it flipped mid-day rather than at the round's open.**
#: Their lap 1 named `fe4d2c4` unpublished — `release-manifest.json` still resolved
#: both channels to `978f9b0`, so this was `False` and correctly so. Their lap 3 §5
#: step 2 then published it, at which point the manifest carried `release_seq` 22
#: and this flag's honest value changed **without any lap being written**. The paired
#: row in :data:`FORK_RELEASE_SEQ_BY_PIN` went in at the same time, which is what the
#: two-directional test demands.
#:
#: The lesson worth keeping is the timing, not the value: a declaration whose subject
#: is *the other project's publishing state* can go stale between two commits of
#: ours, with nothing in our tree changing. That is why the test checks it against
#: the sequence table in both directions instead of trusting the declaration.
#:
#: **`False` for `.38` from 2026-12-09.** The fork's round 45 lap 9 names `.38` at
#: `6366c078` the build under test and says it goes on beta only after our 0.7.135
#: reads it (their S8); their manifest at `6366c078` resolves both channels to `.37`
#: at `release_seq` 53. When they publish it, this flips with its row, as round 17's
#: did. **`True` from 2026-12-13** (TASKS R343): their `7074c46` published `.38` on
#: beta at `release_seq` 54 on 2026-12-10, and its row is in
#: :data:`FORK_RELEASE_SEQ_BY_PIN`.
#:
#: **`False` for `.39` from 2026-12-16.** The fork's round 46 lap 3 names `.39`
#: rebuilt at `b01dfff0` the build under review and says it goes on beta only
#: after our 0.7.138 reads it (their S2); their manifest at `b01dfff0` resolves
#: both channels to `.38`. When they publish it, this flips with its row.
#: **`True` from 2026-12-19** (TASKS R389): their `8ece7925` published `.39` on
#: beta at `release_seq` 56 on 2026-12-17, and its row is in
#: :data:`FORK_RELEASE_SEQ_BY_PIN`. 0.7.138 shipped with `False`, so the owner's
#: run of 2026-12-18 could not place the build it was testing (L1793).
#:
#: **`False` for `.40` from 2026-12-23**: the fork publishes it on beta the day our
#: 0.7.141 is out (their round 47 lap 1 S10). 0.7.141 therefore ships with `False`
#: too, and since R389 the run places the build by the manifest it read instead.
#: **`True` from 2026-12-24** (TASKS R423): their `2bba2576` published it on beta at
#: `release_seq` 58 on 2026-12-23, and its row is in :data:`FORK_RELEASE_SEQ_BY_PIN`.
#:
#: **`False` for `.41` from 2026-12-27**: their manifest at `14753562` resolves both
#: channels to `.40` (`release_seq` 59), and `.41` goes on beta after a release of
#: ours that names it (their round 48 lap 1 S9). 0.7.143 therefore ships with `False`.
#: **`True` from later that day** (TASKS R458): their `0747e89a` published it at
#: `release_seq` 60, on stable as well as beta, and its row is in
#: :data:`FORK_RELEASE_SEQ_BY_PIN`.
#:
#: **`True` for `.42` from the day it is named, 2026-12-29**: `.42` went out before our
#: 0.7.144, so this release is the first of ours whose build under test already has
#: its row (`release_seq` 61).
PIN_UNDER_REVIEW_IS_PUBLISHED: Final[bool] = True

#: The fork's **test pin** — a build designated to gather the hardware evidence a
#: close requires, which is *not* a release and never moves :data:`FORK_PIN`.
#:
#: Their round-7 lap-6 §1 named the deadlock this resolves: a round cannot close
#: without `HANDSHAKE-TESTED`; that evidence needs the reviewed build on the rig;
#: installing it is forbidden while the round is open. Every step is a rule both
#: projects hold and together they are unsatisfiable. A test pin breaks it without
#: weakening the release gate.
#: Moved twice inside round 7, and **each move retired a build we were told not to
#: install** — `f750890` (lap 6) was withdrawn in lap 7 because its `-x` cache probe
#: ran *before* the stall watchdog started, so a hang on the least-tested read path
#: in the program was silent; `d9c7124` (lap 7) was superseded hours later by the
#: beta. The pin is a variable rather than a sentence in a doc precisely because it
#: moves faster than a release cycle.
#: Moved a third time in lap 21 — `9003e6f` → `c5fb909`, `beta.1` → `beta.2`. The fork's
#: own words: *"INSTALL `c5fb909`, NOT `9003e6f`"*. Six commits, one of them a fix to a
#: log value we parse (track 1's pre-gap counted the 2-second lead-in twice).
#: Moved a fifth time in lap 25's second revision — `f5e11ba` → `9048082`,
#: `beta.4` → `beta.5`. The fork's own words: *"`beta.4` (`f5e11ba`) is superseded and
#: should not be installed."* One change, and it is the cue fix for a defect our rip found.
#:
#: **Pin the ARTIFACTS commit, not the version bump.** `c10cc94` is where `meson.build`
#: says `beta.5`; `9048082` is where the regenerated `PROVIDER-CONTRACT.md` lands, and it
#: is the same ripping code (`git diff c10cc94..9048082 -- src/ meson.build` is empty).
#: Their contract generator reads the *built binary* and refuses on a dirty tree, so a
#: contract can never be regenerated in the commit that bumps the version — six of their
#: seven bumps shipped a contract describing the previous release.
#: Moved a sixth time in round 7 lap 32/33 — `9048082` → `4a35604`, `beta.5` → `beta.7`.
#: **`beta.6` (`dc21958`) never reached this constant**, so no user could install it
#: through the app; it was declared as a test pin in lap 30 and withdrawn in lap 32
#: before the pin moved. That is the `HANDSHAKE-TEST-PIN` mechanism working: naming a
#: build to test cost nobody an install.
#:
#: **Why beta.6 was withdrawn, and why beta.7 is not optional.** Our lap 31 reported
#: that cyanrip's `-t` parse does `strtol()` then `end += 1` without checking a `=` is
#: there, reading one past the NUL. The fork ran it: `append_missing_keys()` then
#: `strlen`s and parses what it read, and argv is contiguous with the environment
#: block — so an environment variable landed **in a FLAC tag, in the log and in the
#: cue, at exit 0 with nothing printed** (their lap 32 §B). Generalising the report
#: into a malformed-shape probe axis found four more crashes (`-c /`, `-c //`, `-p =`,
#: `-p ==`, all NULL-deref in `strtol`). Fixed in `3923dee` and `58f5151`.
#:
#: Platterpus can never emit a bare `-t N` — the builder only adds `-t` when a tag
#: exists, and `assert_meta_args_are_parseable` refuses the shape at the chokepoint —
#: so this is not a defence of the app. It is about the **artifact**: a rip made on a
#: build with a known path from adjacent memory into the archival record is evidence
#: we would then have to argue about, and the rip exists to settle things.
#: **Moved to `104f6d4` / `beta.8`. The pin moved three times in one hour** —
#: `4a35604` → `92ceeed` → `104f6d4` — and the first two arrived OUT OF BAND, reported
#: by the maintainer rather than by a lap. `104f6d4` is their lap-33 commit ("gate the
#: golden reference's version, and pin beta.8"); `92ceeed` is its ancestor. Recorded
#: rather than smoothed over: our lap 34 declares it and asks them to confirm.
#: The maintainer reported it directly (2026-08-06); no lap declares it. Our lap 33 and
#: their lap 32 both name `4a35604` / `beta.7`, so the record and the rig disagree until
#: a lap 34 closes the gap. Recorded here rather than smoothed over.
#:
#: **Why taking it is safe, verified rather than assumed.** beta.8 changes no ripping
#: code at all:
#:
#:     git diff 4a35604..104f6d4 -- 'src/*.c' 'src/*.h'   # empty
#:
#: and their own `HANDSHAKE-SOURCE-ANCHOR` is unchanged at `8290677bea1a834d` across
#: both builds — which is independent confirmation, because that anchor is *defined* as
#: a hash over exactly those files. The diff is `.gitattributes`, a `Changelog.md`
#: entry, `src/archive-version.txt`, meson version detection for tarball builds, their
#: test harness, and a one-line version string in `PROVIDER-CONTRACT.md`. Nothing we
#: parse can have moved.
#:
#: **Why we must pin it anyway even though the code is identical.** Every rip verifies
#: its own ripper against the approved build (`handshake_approval.py`, report schema
#: v15). A beta.8 banner against a `4a35604` expectation would report an unapproved
#: binary on a rip that is behaviourally the declared one — a false alarm on the very
#: artifact the round is waiting for.
#:
#: **Moved to `cb440bd` / `platterpus.6-beta.1` — the ROUND 8 test pin** (their round-8
#: lap 1, 2026-08-10), built and verified on the rig the same day: the installer's own
#: verify step read the banner back and confirmed `platterpus-fork-gcb440bd`.
#:
#: **One discrepancy, recorded rather than smoothed over, because their own publication
#: mechanism does not carry it.** Their lap 1 §A names the pin as *"`release-manifest.json`
#: seq 12, channel `beta`"* — deliberately not writing the SHA, on the sound argument that
#: a lap cannot name the build that contains it. But the manifest **at `cb440bd` itself**
#: still reads `latest_seq: 11` with both channels at `ddf7ac3`, and `cb440bd` is not on
#: `platterpus-fork` (whose head is `104f6d4`), so the raw URL our own
#: `ripper_manifest.py` fetches cannot see it either. The pin is real and installs; the
#: *publication* of it did not happen. Named here so the value is reachable from code
#: while their manifest catches up — which is exactly the fallback a machine-readable
#: channel is supposed to remove the need for, and is worth one line back to them.
#: **NOT the same thing as :data:`PIN_UNDER_REVIEW`, and aliasing them was tried
#: and reverted on 2026-08-26.** Worth the paragraph, because the two docstrings
#: read as one sentence and the merge looked obviously right:
#:
#: The real defect found that day was that `ripper_choices()` — the
#: ``--install-ripper list`` menu — offered this constant and the approved build,
#: while `fullacceptance.txt` asserts `expect-ripper-under-test`, which keys on
#: :data:`PIN_UNDER_REVIEW`. **The app's own menu offered nothing that could
#: satisfy the app's own acceptance gate**, so an operator following it would have
#: had an unattended run die on its first ripper assertion. That is real and it is
#: fixed — by `ripper_choices()` offering the build under review as its own
#: labelled entry, *not* by declaring the two constants equal.
#:
#: **Why the alias was wrong: round 14's pin under review IS a published release**
#: (`release_seq` 20, channel `beta`) and a test pin, by definition, is not. Five
#: tests said so within one run, and two of them were reporting real damage rather
#: than a stale fixture: the approval detail flipped to a branch whose text reads
#: *"a test pin is not a release and no round has approved it"* — a false sentence
#: about a release — and `test_a_session_test_pin_is_never_installed_over` went
#: from `not_determined` to `up_to_date`, i.e. the guard that stops a rig being
#: silently upgraded off the pin a round is reviewing stopped holding.
#:
#: The general lesson, which is `CLAUDE.md`'s *what does the code downstream do
#: with answers it never used to receive?*: **two constants that have always been
#: equal in every observed case are not therefore one concept.** Every previous
#: test pin was unnumbered, so nothing had ever exercised the difference; making
#: them identical did not remove a distinction, it hid one.
#: **Round 16 (2026-09-07): `cb440bd` → `ddc1e8c`.** Agreed in their lap 2 §A and
#: our lap 3, which declares the same value verbatim — §6a requires both sides to
#: name the same test pin in writing before a session, and this is our half of it.
#:
#: **It is the same program as the reviewed pin.** Verified here rather than taken:
#: `git diff a9aedf0..ddc1e8c -- src/ meson.build` is empty, and the source anchor
#: recomputes identically at both (`c0f550c75450f031`, 44 files). Everything between
#: the two commits is `tools/`, `docs/` and regenerated artifacts.
#:
#: **Why a test pin at all when the reviewed pin would build the same binary**: its
#: logs say `Handshake: round 16 lap 1 OPEN` instead of `round 15 lap 14 closed`, so
#: a rip gathered for this round cannot label itself with the previous, closed one —
#: and it is the commit that carries their rig script.
#: **Round 21 (2026-09-16): `ddc1e8c` → `3952c03`.** Named in their lap 1 as
#: `HANDSHAKE-TEST-PIN` and declared here as our half of §6a's both-sides-in-writing
#: requirement.
#:
#: **It is NOT the same program as the reviewed pin, and that is the point of it** —
#: the inverse of round 16's note above, so do not read that reasoning forward.
#: `git diff fe4d2c4..3952c03 -- src/ meson.build` is 211 insertions across five
#: files, and it carries both of round 21's declared breaking changes: the
#: `Frame retries:` → `Retry limit:` rename in `cyanrip_log.c`, and the
#: `cyanrip_log_finish_report()` move in `cyanrip_main.c` that makes
#: `Ripping errors:` count encoder failures. Also `cache_probe.c`/`.h` for the new
#: `-j` block and `diagnostics.c` for schema `cyanrip-diagnostics/6`. A rip on this
#: pin therefore differs from one on `fe4d2c4` **on both fields**, which is exactly
#: the evidence §0.1's hardware session is for — and every logfile it writes says
#: `NOT a released build`.
#:
#: At round 21 `FORK_PIN` stayed `fe4d2c4`; round 22 moved it to `2cce60d`. Rounds
#: 22-23 named no test pin, so this is still round 21's — read FORK_TEST_PIN_ROUND.
FORK_TEST_PIN: Final[str] = "3952c03"
FORK_TEST_VERSION: Final[str] = "0.9.4-rc2+platterpus.12"
#: Which round nominated it. Stated rather than derived from the approved round + 1:
#: a test pin belongs to *a* round, and arithmetic on the approved round is only
#: accidentally right — it breaks the first time two rounds pass without a close.
FORK_TEST_PIN_ROUND: Final[int] = 21
FORK_TEST_BUILD_TAG: Final[str] = f"{FORK_BRANCH}-g{FORK_TEST_PIN}"

#: **Is the agreed test pin the SAME PROGRAM as the reviewed pin?**
#:
#: `False` for round 21, and this constant exists because its being `True` was an
#: unstated assumption that two separate checks had already been widened on.
#:
#: When round 16 agreed a test pin, `git diff a9aedf0..ddc1e8c -- src/ meson.build`
#: was **empty** — the test pin differed only in `tools/`, `docs/` and regenerated
#: artifacts, so a rip on either produced byte-identical behaviour and "accept
#: either build" cost nothing. Both `expect-ripper-under-test` and
#: `tests/test_handshake_pin_under_review.py` were widened to accept either on
#: exactly that reasoning, and both recorded it.
#:
#: **Round 21 is the first round where it is false.** `git diff fe4d2c4..3952c03
#: -- src/ meson.build` is 211 insertions across five files and carries both
#: breaking changes, so a rip on the reviewed pin prints `Frame retries:` where a
#: rip on the test pin prints `Retry limit:`, and counts `Ripping errors:`
#: differently. Two builds that answer the round's close condition differently are
#: not interchangeable evidence, and "accept either" stops being free.
#:
#: **Measured, on 2026-09-17, by the session that proved it:** an acceptance run
#: on `fe4d2c4` passed **247 of 247 steps** — including
#: `expect-ripper-under-test`, which accepted it — while establishing nothing
#: about either breaking change, because the build predates both. The guard was
#: present, called, and pointed at a key that could not distinguish the two.
#:
#: A `bool` rather than a diff at runtime: the rig cannot clone the fork, and the
#: fact is settled when the test pin is agreed. It is declared here beside the pin
#: it describes, and `tests/test_fork_source.py` holds it to the pins' actual
#: relationship so it cannot rot into a lie the next time a pin moves.
#: **RE-DECLARED `False` -> `True` on 2026-09-18, when round 22 moved the reviewed
#: pin to `2cce60d`.** Derived here, not taken from their lap: `git diff --stat
#: 2cce60d..3952c03 -- src/ meson.build` in the fork reports **one** changed file,
#: `meson.build`, **one** line, and that line is the version string
#: (`+platterpus.12` -> `+platterpus.13`). `src/` is byte-identical.
#:
#: **Their lap's claim is narrower than this flag's scope, and both are right.**
#: They declare `git diff --stat 3952c03 2cce60d -- src/` empty, which is exactly
#: true. This declaration covers `src/` **and** `meson.build`, so it has to account
#: for one more file — and the delta there is a release bump rather than behaviour.
#: Same program; different name for itself.
#:
#: **What flipping this to `True` re-enables, stated plainly because `False` is what
#: round 21 needed:** `expect-ripper-under-test` accepts either pin again. That is
#: correct now and was a defect then. Round 21's test pin carried both breaking log
#: changes and the reviewed pin did not, so accepting either graded a session against
#: a program that could not answer the question. Here the two ARE one program, which
#: is the premise round 16 asserted, round 21 falsified, and this round re-establishes
#: by measurement rather than by inheritance.
#: **`False` again from 2026-09-23, derived when round 24 moved the reviewed pin
#: to `3e01bb3`:** `git diff --stat 3e01bb3 3952c03 -- src/ meson.build` is 4
#: files, +8 −147 — `3952c03` lacks round 22's rename and the `Encoder errors:`
#: footer. Round 24 names no test pin, so no acceptance run should be on `3952c03`
#: at all; the flag says so rather than carrying round 22's `True` forward.
#: **Still `False` at round 26, re-derived against `df91ae7`**: `git diff --stat
#: df91ae7 3952c03 -- src/ meson.build` is non-empty (every change of rounds 22-25),
#: and round 26 names no test pin, so no acceptance run belongs on `3952c03`.
#: **Still `False` at round 27, re-derived against `221a1df`**: `git diff --stat
#: 221a1df 3952c03 -- src/ meson.build` is non-empty, and round 27 names no test pin.
#: **Still `False` at round 28, re-derived against `e0471f4`**: `git diff --stat
#: e0471f4 3952c03 -- src/ meson.build` is non-empty (5 files), and round 28 names no
#: test pin.
#: **Still `False` at round 29, re-derived against `51cc789`**: `git diff --stat
#: 51cc789 3952c03 -- src/ meson.build` is non-empty (6 files), and round 29 names no
#: test pin.
#: **Still `False` for round 30, re-derived against `174a134`**: `git diff --stat
#: 174a134 3952c03 -- src/ meson.build` is non-empty (8 files), and no round names a
#: test pin for `.19`.
#: **Still `False` for `.20`, re-derived against `5704062`**: `git diff --stat 5704062
#: 3952c03 -- src/ meson.build` is non-empty (12 files), and no round names a test
#: pin for `.20`.
#: **Still `False` after round 30 closed (2026-10-07)**, with the pin under review
#: back on `174a134`: `git diff --stat 174a134 3952c03 -- src/ meson.build` is 8
#: files, +109 −581, re-run rather than read from the round-30 line above.
#: **Still `False` for `.21`, re-derived against `ca3f3ea`** the same day: `git diff
#: --stat ca3f3ea 3952c03 -- src/ meson.build` is 12 files, +281 −1287.
TEST_PIN_IS_SAME_PROGRAM_AS_REVIEWED: Final[bool] = False

#: Test pins this round has already retired. Listed **only** so a rig that built one
#: before the pin moved still receives ``--consumer`` (they all carry the flag — it
#: landed in r4, before any of them). Not an endorsement: the current test pin is
#: :data:`FORK_TEST_PIN` and the fork's lap 8 says plainly *"do not install
#: `f750890`"*. The cost of omitting them would be a silent `Consumer: not
#: identified` in a rig log, which is exactly the half-recorded pair this flag
#: exists to prevent.
#:
#: **`9003e6f` joined the list in lap 21**, and it is the one a rig is most likely to
#: still have built: it was the pin for thirteen laps and it is what the 2026-08-04 rig
#: session actually ran, so every artifact we hold from real hardware came from it.
SUPERSEDED_TEST_PINS: Final[tuple[str, ...]] = (
    # Retired when round 21 moved the test pin to `3952c03`. `ddc1e8c` was round
    # 16's pin and is the build the 2026-09-11 rig session ran, so it stays listed
    # for the same reason `9003e6f` and `c5fb909` do: a rig that has not rebuilt
    # must still receive `--consumer`, or its log records a half-identified pair.
    "ddc1e8c",
    # Retired when round 8 opened with `cb440bd`. `104f6d4` was round SEVEN's final test
    # pin (beta.8) and round 7 CLOSED at lap 39 with a mutual GO, so a rig still holding
    # it is not merely stale — it is gathering evidence for a round that is over.
    "104f6d4",
    # Withdrawn as the fetch target hours after v0.6.4 shipped — it fails 2 of
    # its own 33 tests (version bumped, derived artifacts not yet regenerated).
    # Listed so a rig that already built it still receives `--consumer`: the
    # BINARY is correct, only the source tree's self-tests disagree.
    "422d12a",
    "f750890",
    "d9c7124",
    "9003e6f",
    # Retired in lap 25. `c5fb909` is the build the 2026-08-04 rig session actually ran,
    # so it stays listed for the same reason `9003e6f` does: a rig that has not rebuilt
    # still gets `--consumer`. Its successor `e61e75a` is **observably identical** to it —
    # the fork measured log body (275 lines), cue, decoded PCM and the `-j` record side by
    # side (their lap 24 §C2) — so the rig evidence transfers; the one code change is a
    # `dev_path` leak on argument-validation refusals, which made their sanitizers
    # unusable and touches no line we parse.
    "c5fb909",
    # Retired in lap 26, one lap after it arrived — MAINTAINER DIRECTIVE, 2026-08-05:
    # *"take the newest beta and release based on that, i want to test cutting edge. with
    # our logs we should see failure, and that in itself is a test"* — for both projects.
    #
    # This reverses what our own lap 26 §M recommended (promote `e61e75a`, the
    # conservative build). The maintainer's reasoning is better than ours was: their §A2
    # denominator change **cannot be verified anywhere but the rig**, so a session spent
    # on the conservative build leaves the one unverifiable change unverified, and the
    # next session has to happen anyway. Our own A2 consumer fix ships in the same
    # release, so both halves of that change land together rather than a build arriving
    # ahead of the code that can describe it.
    "e61e75a",
    # Retired in lap 25's SECOND revision, 2026-08-05. `f5e11ba` is the build two rig
    # sessions actually ran (b7 and b8), so it stays listed for the usual reason — a rig
    # that has not rebuilt still gets `--consumer`.
    #
    # It is retired for a defect OUR OWN RIP FOUND, which is the first time that has been
    # the reason: on tracks 3, 6, 11 and 12 the log says `Pregap length: 0 frames` and the
    # cue writes an `INDEX 00` anyway, one frame past the end of the previous `FILE`.
    # Present in all three cue sheets on record, so it is as old as their sub-channel
    # pre-gap search rather than a `beta.4` regression.
    "f5e11ba",
    # Retired in lap 33 when the pin moved to `4a35604` (beta.7). `9048082` is the
    # build the 2026-08-05 rig session ran and the one the rig still has built, so it
    # stays listed for the usual reason: a rig that has not rebuilt still receives
    # `--consumer`, and a silent `Consumer: not identified` in a rig log is the
    # half-recorded pair that flag exists to prevent.
    "9048082",
    # `dc21958` (beta.6) never became FORK_TEST_PIN and so was never installable
    # through the app — see the note on FORK_TEST_PIN. Listed anyway because it WAS
    # named to the maintainer as a test pin in lap 30, so a hand-built copy could
    # exist on the rig, and `--consumer` costs nothing to keep working on it. Being
    # listed here is explicitly not an endorsement: it is withdrawn.
    "dc21958",
    # Retired when the pin moved to `92ceeed` (beta.8). `4a35604` is the build BOTH
    # SIDES DECLARED in writing (their lap 32, our lap 33) and it is behaviourally
    # identical to beta.8 — the `src/*.c` + `src/*.h` diff between them is empty and
    # their source anchor did not move. A rig that built beta.7 is running the same
    # ripping code and must keep receiving `--consumer`.
    "4a35604",
    # The commit that GENERATED their beta.7 golden reference. Never a test pin: their
    # lap 32 as first sent named it as one by mistake and they corrected the file in
    # place. Listed because a rig could have built it from that first copy.
    "400155b",
    # Retired within the hour by `104f6d4`. Same ripping code — the `src/*.c` +
    # `src/*.h` diff from `4a35604` all the way to `104f6d4` is empty — so a rig that
    # built it is running the declared code and must keep receiving `--consumer`.
    "92ceeed",
)

#: Build tags known to accept ``--consumer``. **Sending it to a build without it
#: is a release blocker, not a cosmetic miss**: cyanrip exits non-zero on an
#: unrecognised option, and every availability probe here reads a non-zero exit as
#: *"the tool is not installed"* — the exact `-V` failure from round 5, in the
#: opposite direction. The flag arrived in the fork's r4, so the r2 build that was
#: then :data:`FORK_PIN` must never be sent it.
#:
#: A set rather than a version comparison on purpose: the fork's version string is
#: deliberately upstream's plus build metadata, so it cannot be ordered, and
#: `0.9.4-rc1` is answered by stock upstream too.
#:
#: **:data:`FORK_EXPECTED_BUILD_TAG` joined this set when round 7 closed, and
#: leaving it out would have been a silent regression.** The sentence above was
#: written when ``FORK_PIN`` was the r2 build, which predates the flag — so the
#: rule *"the pinned build must never be sent it"* was correct then and became
#: false the moment the pin moved to the round-7 release, which accepts it (its
#: own golden reference is invoked with ``-u platterpus/0.6.4b12``). Nothing would
#: have crashed; every rip on the new pin would simply have stopped recording who
#: drove it, which is the provenance line the whole seam exists to carry.
#:
#: The former production pin ``2f950c8`` is deliberately **absent**: it is r2, it
#: does not accept the flag, and a rig still running it must not be sent one.
BUILD_TAGS_ACCEPTING_CONSUMER_FLAG: Final[frozenset[str]] = frozenset(
    {
        FORK_EXPECTED_BUILD_TAG,  # the current production pin
        # **Round 17's candidate, and the claim is BACKED rather than assumed.**
        # `tests/test_handshake_pin_under_review.py` requires any capability we
        # assert for the build under review to be listed in the newest provider
        # contract we hold, and `round-16-lap-06-provider-contract-g12f2081.md`
        # lists `--consumer` and `--verify-log` both. Their round-17 lap 1 §3 says
        # the same independently — *"The CLI surface did not move at all -- no flag
        # added, removed or renamed"* — and their §2 reports `contract-delta.py`
        # finding no P1 flag changed from `+platterpus.11`. Two routes, one answer.
        "platterpus-fork-gfe4d2c4",
        # **Round 22's subject, and adding it here is the LIVE HALF of a finding we
        # sent them last round.** Our lap-4 §H2 reported that this accept-set is a
        # table of THEIR build tags shipped inside OUR release, so it cannot know a
        # pin agreed after that release — and for the whole life of round 21 every
        # rip on the test pin logged `Consumer: not identified (no --consumer
        # given)`. The gate that caught it here is
        # `tests/test_rig_scripts.py::test_the_pin_under_review_is_resolved_in_the_
        # consumer_flag_set`, which fires the moment the reviewed pin moves rather
        # than waiting for someone to read a log.
        #
        # **Backed, not assumed**, which is what the capability rule demands: the
        # contract they shipped with this lap —
        # `round-22-lap-01-provider-contract-g2f7d9c9.md` — lists `--consumer`. And
        # independently, `2cce60d` is byte-identical to `3952c03` across `src/`
        # (their declaration, re-derived here), and `3952c03` is already in this set.
        # Two routes, one answer, same as the row above.
        "platterpus-fork-g2cce60d",
        # **Round 24's subject, backed by two routes.** The contract their lap 1
        # shipped — `round-24-lap-01-provider-contract-g2e6d97d.md`, from a build
        # with `src/` identical to `3e01bb3` — lists `-u`/`--consumer` in P1, and
        # its P1 is row-identical to `2cce60d`'s, which is in this set. And their
        # golden reference at the pin was invoked with `-u` and logged `Consumer:`.
        "platterpus-fork-g3e01bb3",
        # Round 26's pin, `+platterpus.15`. Its own contract — `PROVIDER-CONTRACT.md`
        # at `df91ae7`, filed as `round-26-lap-01-provider-contract-g37f946b.md` —
        # lists `-u`/`--consumer` in P1, and the candidate's golden reference (same
        # `src/`) was invoked with `-u`. Added when the pin moved, because the rig
        # installs this build for the real test and a rip on it must still send
        # `--consumer`.
        "platterpus-fork-gdf91ae7",
        # Round 27's pin, `+platterpus.16`. Its `PROVIDER-CONTRACT.md` at `221a1df`
        # (built at `gf56c16c`) equals `.15`'s apart from line numbers, the build
        # line and the source anchor, so `-u`/`--consumer` is in P1 unchanged.
        "platterpus-fork-g221a1df",
        # Round 28's pin, `+platterpus.17`. Its `PROVIDER-CONTRACT.md` at `e0471f4`
        # (built at `g74872db`, same `src/` and `meson.build`) equals `.16`'s apart
        # from line numbers, the build line, the source anchor and the one-frame
        # Accurip wording round 27 accepted, so `-u`/`--consumer` is in P1 unchanged.
        "platterpus-fork-ge0471f4",
        # Round 29's pin, `+platterpus.18`. Its `PROVIDER-CONTRACT.md` at `51cc789`
        # (built at `g3770a32`, whose `src/` and `meson.build` equal `51cc789`'s)
        # equals `.17`'s in P1, every flag, so `-u`/`--consumer` is in P1 unchanged.
        "platterpus-fork-g51cc789",
        # Round 30's pin, `+platterpus.19`. Its `PROVIDER-CONTRACT.md` at `174a134`
        # (built at `g7476e28`, whose `src/` and `meson.build` equal `174a134`'s)
        # has the same 41 P1 flag rows as `.18`'s, byte for byte, so `-u`/`--consumer`
        # is in P1 unchanged (line 58 there).
        "platterpus-fork-g174a134",
        # Round 30's closing-run build, `+platterpus.20`. Its `PROVIDER-CONTRACT.md`
        # at `5704062` (built at `g5fd7b1e`, `src/` and `meson.build` equal
        # `5704062`'s) carries `-u`/`--consumer` in P1 at line 58, unchanged.
        "platterpus-fork-g5704062",
        # Round 31's subject, `+platterpus.21`. Its `PROVIDER-CONTRACT.md` at
        # `ca3f3ea` (built at `g0df8784`) differs from `.20`'s only in its `Build:`
        # line, and `src/` is byte-identical to `5704062`'s, so `-u`/`--consumer` is
        # in P1 at line 58, unchanged.
        "platterpus-fork-gca3f3ea",
        # Round 32's subject, `+platterpus.22`. Its `PROVIDER-CONTRACT.md` at
        # `200530e` (built at `g1fc27b8`, whose `src/` and `meson.build` equal
        # `200530e`'s) carries `-u`/`--consumer` in P1 at line 58, unchanged; `.22`'s
        # change to `src/` adds three log lines and touches no option parsing.
        "platterpus-fork-g200530e",
        # Round 34's subject, `+platterpus.23`. Its `PROVIDER-CONTRACT.md` at
        # `891c79e` (built at `g3f71347`, same `src/` and `meson.build`) carries
        # `--consumer` in P1 at line 58 with no short form; we send the long one.
        "platterpus-fork-g891c79e",
        # Round 35's subject, `+platterpus.24`. Its `PROVIDER-CONTRACT.md` at
        # `93afa15` (built at `g16b9469`, same `src/` and `meson.build`) carries
        # `--consumer` in P1 at line 58, unchanged.
        "platterpus-fork-g93afa15",
        # Round 35's subject from 2026-10-19, `+platterpus.25`. Its
        # `PROVIDER-CONTRACT.md` at `5f1d036` (built at `g3e978f9`, same `src/` and
        # `meson.build`) carries `--consumer` in P1 at line 58, unchanged.
        "platterpus-fork-g5f1d036",
        # Round 36's subject from 2026-10-21, `+platterpus.26`. Its
        # `PROVIDER-CONTRACT.md` at `ca0f097` (built at `ge2b52b1`, same `src/` and
        # `meson.build`) carries `--consumer` in P1 at line 58, unchanged.
        "platterpus-fork-gca0f097",
        # Round 36's subject from 2026-10-26, `+platterpus.27`. Its
        # `PROVIDER-CONTRACT.md` at `5aeefc4` (built at `g580c46c`, same `src/` and
        # `meson.build`) carries `--consumer` in P1 at line 58, unchanged.
        "platterpus-fork-g5aeefc4",
        # Round 37's subject from 2026-11-03, `+platterpus.28`. Its
        # `PROVIDER-CONTRACT.md` at `3f288fb` (built at `gef413b1`, same `src/` and
        # `meson.build`) carries `--consumer` in P1 at line 58, unchanged.
        "platterpus-fork-g3f288fb",
        # Round 38's subject from 2026-11-04, `+platterpus.29`. Its
        # `PROVIDER-CONTRACT.md` at `8d2ca72` (built at `g2a06e064`, same `src/` and
        # `meson.build`) carries `--consumer` in P1 at line 58, unchanged.
        "platterpus-fork-g8d2ca72",
        # Round 38's subject from 2026-11-05, `+platterpus.30`. Its
        # `PROVIDER-CONTRACT.md` at `5cc1c6b` (built at `g0c276fc`, same `src/` and
        # `meson.build`) carries `--consumer` in P1 at line 58, unchanged.
        "platterpus-fork-g5cc1c6b",
        # Round 39's subject from 2026-11-11, `+platterpus.31`. Its
        # `PROVIDER-CONTRACT.md` at `e531a33` (built at `g6eacb8b`, same `src/` and
        # `meson.build`) carries `--consumer` in P1 at line 58, unchanged.
        "platterpus-fork-ge531a33",
        # Round 40's subject from 2026-11-13, `+platterpus.32`. Its
        # `PROVIDER-CONTRACT.md` at `edb73dd` (built at `gbfe2766`, same `src/` and
        # `meson.build`) carries `--consumer` in P1 at line 58, unchanged.
        "platterpus-fork-gedb73dd",
        # Round 41's subject from 2026-11-16, `+platterpus.33`. Its
        # `PROVIDER-CONTRACT.md` at `13bec0a` (built at `g965ca8b`, same `src/` and
        # `meson.build`) carries `--consumer` in P1 at line 58, unchanged.
        "platterpus-fork-g13bec0a",
        # Round 41's subject from its lap 3 (2026-11-16), `+platterpus.34`. Its
        # `PROVIDER-CONTRACT.md` at `fb28088` (built at `g3069c11`, same `src/` and
        # `meson.build`) carries `--consumer` in P1 at line 58, unchanged.
        "platterpus-fork-gfb28088",
        # Round 42's subject from 2026-11-23, `+platterpus.35`. Its
        # `PROVIDER-CONTRACT.md` at `1280aa4` (built at `g11c2d91`, same `src/` and
        # `meson.build`) carries `--consumer` in P1 at line 58, unchanged.
        "platterpus-fork-g1280aa4",
        # `.36`, round 44's subject from 2026-11-30: its `PROVIDER-CONTRACT.md` at `ed95bf2` (built at `g93422c9`, same `src/` and `meson.build`) carries `--consumer` (line 58) in P1.
        "platterpus-fork-ged95bf2",
        # `.37`, round 44's closing pin from 2026-12-03: its `PROVIDER-CONTRACT.md` at `a815ed3` (built at `g01fbb78`, same `src/` and `meson.build`) carries `--consumer` (line 58) in P1.
        "platterpus-fork-ga815ed3",
        # `.38`, round 45's build, approved 2026-12-14: its `PROVIDER-CONTRACT.md` at `6366c078` (built at `g43349d5`, same `src/` and `meson.build`) carries `--consumer` (line 59) in P1.
        "platterpus-fork-g6366c07",
        # `.39` rebuilt, round 46's build, approved 2026-12-23: its `PROVIDER-CONTRACT.md` at `b01dfff0` (built at `g8e710b4`, same `src/` and `meson.build`) carries `--consumer` (line 59) in P1.
        "platterpus-fork-gb01dfff",
        # `.40`, round 47's build under review from 2026-12-23, on beta since that day: its `PROVIDER-CONTRACT.md` at `9559c6fd` (built at `g4a7b8a6`, same `src/` and `meson.build`) carries `--consumer` (line 59) in P1.
        "platterpus-fork-g9559c6f",
        # `.41`, round 48's build under review from 2026-12-27, published that day: its `PROVIDER-CONTRACT.md` at `178ed480` (built at `gb5be292`, same `src/` and `meson.build`) carries `--consumer` (line 59) in P1.
        "platterpus-fork-g178ed48",
        # `.42`, read ahead of its release on 2026-12-29: its `PROVIDER-CONTRACT.md` at `132256ae` (built at `g153d790`, same `src/` and `meson.build`) carries `--consumer` (line 59) in P1.
        "platterpus-fork-g132256a",
        # **SUPERSEDED PRODUCTION PINS STAY, and this one nearly did not.**
        # `ddf7ac3` was in this set only by way of `FORK_EXPECTED_BUILD_TAG`, so
        # rolling the pin forward at round 14's close removed it — silently, and
        # a rig still holding the previous production build would have gone back
        # to logging `Consumer: not identified`. That is precisely the failure the
        # note below records from 2026-08-24, arriving a second time by a
        # different route: not a set that was never updated, but one that was
        # updated *correctly* and lost an entry as a side effect.
        #
        # Superseded test pins already had this protection (`SUPERSEDED_TEST_PINS`
        # is splatted in below) and superseded PRODUCTION pins had none, which is
        # the asymmetry. A pin we shipped is at least as likely to still be on a
        # rig as a test pin nobody was told to keep.
        f"{FORK_BRANCH}-gddf7ac3",  # round 7's release; production until round 14
        f"{FORK_BRANCH}-g{FORK_RELEASE_4_COMMIT}",  # fork release 4
        FORK_TEST_BUILD_TAG,  # round 21's test pin, retired; may still be on a rig
        *(f"{FORK_BRANCH}-g{pin}" for pin in SUPERSEDED_TEST_PINS),
        # ROUND 14's THREE BETAS. Added on the artifact, not on trust: the provider
        # contract shipped with their round-14 lap 3 declares `-u` / `--consumer`
        # in its flag table, and `src/` is byte-identical across `796df32`,
        # `f2c0506` and `d9c058c` (their source anchor `sha256/16 =
        # 94f2b1f625e2f63d` in all three), so that one table covers all three.
        #
        # **This set going stale is not cosmetic, and the 2026-08-24 rig run is
        # what it cost.** All nine rips logged `Consumer: not identified (no
        # --consumer given)`, because the flag is gated here and no beta was in
        # the set. The consumer tag is how an archival log records which program
        # drove the rip — in the round whose whole subject is provenance on a
        # released pair.
        #
        # The note above used to say the pin under review is "deliberately absent
        # … a build we have not been handed a flag table for has unknown
        # capabilities". Sound, and its precondition no longer holds: the fork
        # ships a generated flag table with every lap. `tests/test_fork_source.py`
        # now requires `PIN_UNDER_REVIEW` to be resolved here one way or the
        # other, so the next pin move cannot re-open the gap in silence.
        f"{FORK_BRANCH}-g796df32",
        f"{FORK_BRANCH}-gf2c0506",
        f"{FORK_BRANCH}-gd9c058c",
        # ROUND 15's PIN. Backed by their `PROVIDER-CONTRACT.md` **as committed at
        # `978f9b0`** (sha256
        # 35fb586d4e28768b6c0eb44b2218a5806a4b224179850d8a08c2e8c96d6939d0), whose
        # P1 table carries `-u` / `--consumer` at line 49 and `-Y` /
        # `--verify-log` at line 95. Fetched from the pin itself rather than from
        # their branch head, so the table is the one that tree publishes.
        #
        # **It is filed under `g009a573`, not `g978f9b0`, and that is not a typo.**
        # Its own `Build:` line reads `platterpus-fork-g009a573` — a generated
        # document naming a commit other than the one it was committed at, which
        # is the round-6 provenance shape rule #12 exists for. `tests/
        # test_handshake_artifact_naming.py` caught the first filing and is right
        # to: only the banner is derivable from the content, so the filename names
        # the build the ARTIFACT asserts. **The mismatch is why this comment
        # cannot cite the filename as evidence about `978f9b0`** — what licenses
        # the row is the flag table being a fact about `src/`, plus their lap-1 §6
        # statement that `git diff 978f9b0 HEAD -- src/` is empty. Reported back
        # to them in our lap 2 as information, not proposed as blocking.
        f"{FORK_BRANCH}-g978f9b0",
        # ROUND 16's PIN, AND THE FIRST ROW HERE LICENSED BY A RECOMPUTED ANCHOR
        # RATHER THAN BY THE FORK'S WORD FOR IT.
        #
        # Their round-16 contract is filed under
        # `docs/handshake/inbound/artifacts/` and its P1 table carries `-u` /
        # `--consumer` at line 58 and `-Y` / `--verify-log` at line 104.
        #
        # Its banner names `g0d0ae8e`, the parent — the same generated-artifact
        # provenance shape as the `g009a573` row above, and the reason the filename
        # names the build the ARTIFACT asserts. What is different this time is that
        # the banner no longer has to be the evidence: the document publishes a
        # **source anchor**, `sha256/16 = c0f550c75450f031` over `src/*.c` and
        # `src/*.h`, and that anchor **recomputes here over the fork's tree at
        # `a9aedf0`** — 44 files, using their own construction read out of
        # `tools/gen-provider-contract.py::source_hash()` at the pin (sorted flat
        # listing of `src/`, each file's NAME hashed before its bytes; a recursive
        # walk without the names gives `c8de8623734d0620` and is not their method).
        #
        # So the row rests on a derivation rather than on their lap's statement
        # that `git diff -- src/` is empty. The round-15 comment above had to say
        # its filename could not be cited as evidence about the pin; this one does
        # not, because the content proves which source it describes — `CLAUDE.md`'s
        # *"any claim about an artifact's provenance must be derivable from the
        # artifact's content, not only from its banner"*, actually satisfied.
        f"{FORK_BRANCH}-ga9aedf0",
    }
)


#: Build tags whose published flag table lists ``-Y`` / ``--verify-log``.
#:
#: **Why this exists rather than a match on the ripper's error text** (their round-7
#: lap 12, J4): our first version of the log-verification classifier decided
#: "rejected flag" versus "rejected log" by matching cyanrip's *wording* —
#: ``Unable to parse command line argument: …``. The fork told us that string is
#: **genopt's, not theirs, and one upstream sync from changing**, and asked us to key
#: on the exit code plus the flag's presence in their published table instead. They
#: are right, and the mistake is one we have made from the other side: a matcher
#: built on a dependency's prose is a hand-maintained list of shapes, which is the
#: round-5 lesson exactly.
#:
#: Every tag here is a fork build named by a round whose P1 table contains the flag;
#: `tests/test_verify_log_support.py` derives that set from the committed inbound
#: tables and asserts agreement, so this cannot drift from the documents.
BUILD_TAGS_ACCEPTING_VERIFY_LOG: Final[frozenset[str]] = frozenset(
    {
        FORK_EXPECTED_BUILD_TAG,  # FORK_PIN, the approved production pin
        f"{FORK_BRANCH}-g{FORK_RELEASE_4_COMMIT}",  # fork release 4
        FORK_TEST_BUILD_TAG,
        *(f"{FORK_BRANCH}-g{pin}" for pin in SUPERSEDED_TEST_PINS),
        # The pin currently under review — i.e. THE BUILD THE RIG IS RUNNING.
        # Absent until 2026-08-25, which made it the one build not covered by a
        # set whose whole purpose is to stop the log-integrity check going quiet.
        # It went quiet exactly there: the 2026-08-24 cancelled rip reported
        # *"we cannot establish that this build accepts --verify-log"*, so a real
        # `failed` was downgraded to `not_determined` on the build being tested.
        # Document-backed on the same footing as every other entry — every pin
        # here post-dates round 4 and `test_no_published_table_has_ever_withdrawn`
        # establishes no published table has withdrawn the flag since.
        f"{FORK_BRANCH}-g{PIN_UNDER_REVIEW}",
        # `.24`, the build under review from 2026-10-16 until the fork's round 35
        # lap 15 moved the round to `.25` on 2026-10-19, and still on rigs that
        # took the beta. Moving the pin under review off `93afa15` would drop it
        # here: the 2026-08-25 defect below, one build along. Its
        # `PROVIDER-CONTRACT.md` (built at `g16b9469`) carries `-Y` in P1.
        f"{FORK_BRANCH}-g93afa15",
        # `.19`, the build under review until 2026-10-06, the fork's STABLE channel
        # while `.20` was on beta, and `FORK_PIN` from round 30's close (so
        # `FORK_EXPECTED_BUILD_TAG` covers it too; the line stays for when it rolls). Without this line, moving the pin to `.20`
        # would drop it from this set, and a stable-channel rig would see its log
        # integrity check go to `not_determined`: the 2026-08-25 defect above, moved
        # one build along. Its `PROVIDER-CONTRACT.md` at `174a134` carries `-Y` in P1
        # (line 104).
        f"{FORK_BRANCH}-g174a134",
        # `.20`, the build under review from 2026-10-06 until round 30 closed on
        # 2026-10-07, and the fork's BETA channel until `.21` replaced it on both
        # channels that day. The same defect one build along: moving the pin under
        # review off `5704062` dropped `.20` from this set while a rig that took the
        # beta can still be running it. Its `PROVIDER-CONTRACT.md` at `5704062`
        # carries `-Y` in P1, as `--consumer`'s note in the set above records.
        f"{FORK_BRANCH}-g5704062",
        # `.21`, the build under review for round 31 and `FORK_PIN` from its close
        # (so `FORK_EXPECTED_BUILD_TAG` covers it today). Listed by name because
        # round 32 moved the pin under review to `.22`, and `FORK_PIN` will follow
        # when round 32 closes: the same defect as `.19` and `.20` above, one build
        # along. Its `PROVIDER-CONTRACT.md` at `ca3f3ea` carries `-Y` in P1.
        f"{FORK_BRANCH}-gca3f3ea",
        # `.22`, `FORK_PIN` since round 32 closed. Listed by name because round 34
        # moved the pin under review to `.23`, and `FORK_PIN` follows only when
        # round 34 closes. Its `PROVIDER-CONTRACT.md` at `200530e` carries `-Y`.
        f"{FORK_BRANCH}-g200530e",
        # `.23`, `FORK_PIN` from round 34's close until round 35's, and the fork's
        # stable channel until their gate reads round 35 closed. Listed by name for
        # the same reason as `.22`. Its `PROVIDER-CONTRACT.md` carries `-Y` in P1.
        f"{FORK_BRANCH}-g891c79e",
        # `.25`, `FORK_PIN` since round 35's close (so `FORK_EXPECTED_BUILD_TAG`
        # covers it today). Listed by name because round 36 moved the pin under
        # review to `.26` on 2026-10-21 and `FORK_PIN` follows only when round 36
        # closes: the same defect as `.22` above, one build along. Its
        # `PROVIDER-CONTRACT.md` (built at `g3e978f9`) carries `-Y` in P1 at line 109.
        f"{FORK_BRANCH}-g5f1d036",
        # `.26`, the build under review from 2026-10-21 until round 36's pin moved to
        # `.27` on 2026-10-26, and still on rigs that took the beta. It was in this
        # set only as `PIN_UNDER_REVIEW`, so the move would drop it: the 2026-08-25
        # defect, one build along. Its `PROVIDER-CONTRACT.md` (built at `ge2b52b1`)
        # carries `-Y` in P1 at line 109.
        f"{FORK_BRANCH}-gca0f097",
        # `.27`, `FORK_PIN` from round 36's close until round 37's (2026-11-03), and
        # covered until then only as `FORK_EXPECTED_BUILD_TAG` and, before that, as
        # `PIN_UNDER_REVIEW`. The roll to `.28` would drop it while every rig that
        # installed 0.7.115 to 0.7.118's default still runs it: the 2026-08-25
        # defect, one build along. Its `PROVIDER-CONTRACT.md` (built at `g580c46c`)
        # carries `-Y` in P1 at line 110.
        f"{FORK_BRANCH}-g5aeefc4",
        # `.29`, the build under review from 2026-11-04 until round 38's pin moved
        # to `.30` on 2026-11-05, and still on rigs that took the beta. It was in
        # this set only as `PIN_UNDER_REVIEW`, so the move would drop it: the
        # 2026-08-25 defect, one build along, as for `.26`. Its
        # `PROVIDER-CONTRACT.md` (built at `g2a06e064`) carries `-Y` in P1 at line
        # 111. `.30` takes its place as `PIN_UNDER_REVIEW` (built at `g0c276fc`,
        # line 113).
        f"{FORK_BRANCH}-g8d2ca72",
        # `.28`, `FORK_PIN` from round 37's close until round 38's (2026-11-11), and
        # covered until then only as `FORK_EXPECTED_BUILD_TAG`. The roll to `.30`
        # would drop it while every rig that installed 0.7.119 to 0.7.121's default
        # still runs it: the 2026-08-25 defect, one build along. Its
        # `PROVIDER-CONTRACT.md` (built at `gef413b1`) carries `-Y` in P1 at line
        # 111.
        f"{FORK_BRANCH}-g3f288fb",
        # `.30`, `FORK_PIN` since round 38's close (so `FORK_EXPECTED_BUILD_TAG`
        # covers it today), and the build under review until round 39 named `.31`
        # on 2026-11-11. Listed by name so the roll to `.31` at round 39's close
        # cannot drop it while rigs on 0.7.122's default still run it: the
        # 2026-08-25 defect, one build along. Its `PROVIDER-CONTRACT.md` (built at
        # `g0c276fc`) carries `-Y` in P1 at line 113. `.31` takes its place as
        # `PIN_UNDER_REVIEW` (built at `g6eacb8b`, line 114).
        f"{FORK_BRANCH}-g5cc1c6b",
        # `.31`, `FORK_PIN` since round 39's close (so `FORK_EXPECTED_BUILD_TAG`
        # covers it today), and the build under review until round 40 named `.32`
        # on 2026-11-13. Listed by name so the roll to `.32` at round 40's close
        # cannot drop it while rigs on 0.7.124's default still run it: the
        # 2026-08-25 defect, one build along. Its `PROVIDER-CONTRACT.md` (built at
        # `g6eacb8b`) carries `-Y` in P1 at line 114. `.32` takes its place as
        # `PIN_UNDER_REVIEW` (built at `gbfe2766`, line 114).
        f"{FORK_BRANCH}-ge531a33",
        # `.32`, `FORK_PIN` since round 40's close (so `FORK_EXPECTED_BUILD_TAG`
        # covers it today), and the build under review until round 41 named `.33`
        # on 2026-11-16. Listed by name so the roll to `.33` at round 41's close
        # cannot drop it while rigs on 0.7.126's default still run it: the
        # 2026-08-25 defect, one build along. Its `PROVIDER-CONTRACT.md` (built at
        # `gbfe2766`) carries `-Y` in P1 at line 114. `.33` takes its place as
        # `PIN_UNDER_REVIEW` (built at `g965ca8b`, line 114).
        f"{FORK_BRANCH}-gedb73dd",
        # `.33`, the build under review from round 41's lap 1 until their lap 3's
        # S9 moved the round to `.34` on 2026-11-16, and still on rigs that took
        # the beta. It was in this set only as `PIN_UNDER_REVIEW`, so the move would
        # drop it: the 2026-08-25 defect, one build along, as for `.26` and `.29`.
        # Its `PROVIDER-CONTRACT.md` (built at `g965ca8b`) carries `-Y` in P1 at
        # line 114. `.34` takes its place as `PIN_UNDER_REVIEW` (built at
        # `g3069c11`, line 114).
        f"{FORK_BRANCH}-g13bec0a",
        # `.34`, `FORK_PIN` from round 41's close (2026-11-18; so
        # `FORK_EXPECTED_BUILD_TAG` covers it today), and the build under review
        # until round 42 named `.35` on 2026-11-23. Listed by name so the roll to
        # `.35` at round 42's close cannot drop it while rigs on 0.7.128's default
        # still run it: the 2026-08-25 defect, one build along. Its
        # `PROVIDER-CONTRACT.md` (built at `g3069c11`) carries `-Y` in P1 at line
        # 114. `.35` takes its place as `PIN_UNDER_REVIEW` (built at `g11c2d91`,
        # line 114).
        f"{FORK_BRANCH}-gfb28088",
        # `.36`, the build under review for round 44 from 2026-11-30 until their
        # lap 5 named `.37` on 2026-12-03, and on beta at `release_seq` 51, so on
        # rigs that took it. It was in this set only as `PIN_UNDER_REVIEW`, so the
        # move would drop it: the 2026-08-25 defect, one build along. Its
        # `PROVIDER-CONTRACT.md` (built at `g93422c9`) carries `-Y` in P1 at line
        # 115. `.37` takes its place as `PIN_UNDER_REVIEW` (built at `g01fbb78`,
        # line 118).
        f"{FORK_BRANCH}-ged95bf2",
        # `.35`, `FORK_PIN` from round 42's close (2026-11-25) until round 44's
        # (2026-12-07), and on the fork's channels at `release_seq` 47, so on every
        # rig 0.7.129 to 0.7.133 installed by default. It was in this set only as
        # `FORK_EXPECTED_BUILD_TAG`, so the roll to `.37` would drop it: the
        # 2026-08-25 defect, one build along. Its `PROVIDER-CONTRACT.md` (built at
        # `g11c2d91`) carries `-Y` in P1 at line 114.
        f"{FORK_BRANCH}-g1280aa4",
        # `.37`, `FORK_PIN` from round 44's close (2026-12-07) until round 45's
        # (2026-12-14), on the fork's stable channel at `release_seq` 53, so on every
        # rig 0.7.134 to 0.7.136 installed by default. It was in this set only as
        # `FORK_EXPECTED_BUILD_TAG`, so the roll to `.38` would drop it: the
        # 2026-08-25 defect, one build along. Its `PROVIDER-CONTRACT.md` (built at
        # `g01fbb78`) carries `-Y` in P1 at line 118.
        f"{FORK_BRANCH}-ga815ed3",
        # `.38`, `FORK_PIN` from round 45's close (2026-12-14) until round 46's
        # (2026-12-23), on the fork's stable channel at `release_seq` 55, so on every
        # rig 0.7.137 to 0.7.139 installed by default. It was in this set only as
        # `FORK_EXPECTED_BUILD_TAG`, so the roll to `.39` would drop it: the
        # 2026-08-25 defect, one build along. Its `PROVIDER-CONTRACT.md` (built at
        # `g43349d5`) carries `-Y` in P1 at line 120.
        f"{FORK_BRANCH}-g6366c07",
        # `.39`, `FORK_PIN` from round 46's close (2026-12-23) until round 47's
        # (2026-12-26), on the fork's stable channel at `release_seq` 57, so on every
        # rig 0.7.140 to 0.7.142 installed by default. It was in this set only as
        # `FORK_EXPECTED_BUILD_TAG`, so the roll to `.40` would drop it: the
        # 2026-08-25 defect, one build along. Its `PROVIDER-CONTRACT.md` (built at
        # `g8e710b4`) carries `-Y` in P1 at line 121.
        f"{FORK_BRANCH}-gb01dfff",
        # `.40`, `FORK_PIN` from round 47's close (2026-12-26) until round 48's
        # (2026-12-29), on the fork's stable channel at `release_seq` 59, so on every
        # rig 0.7.143 installed by default. It was in this set only as
        # `FORK_EXPECTED_BUILD_TAG`, so the roll to `.41` would drop it: the
        # 2026-08-25 defect, one build along. Its `PROVIDER-CONTRACT.md` (built at
        # `g4a7b8a6`) carries `-Y` in P1 at line 121.
        f"{FORK_BRANCH}-g9559c6f",
    }
)


def accepts_verify_log(build_tag: str) -> bool | None:
    """Whether a build accepts ``--verify-log``. **Tri-state.**

    ``True`` a published flag table lists it for this build. ``None`` we do not
    know — and that is deliberately NOT ``False``: no document in this repository
    says any cyanrip *lacks* the flag, so claiming absence would be inventing
    evidence. Stock upstream lands here, including builds that very likely do
    support it (every stock 0.9.3 log in `output_reference/` carries a
    ``Log FUN512:`` footer, which is evidence about the footer and not about the
    flag — see `docs/cyanrip-handshake.md`; lap 13 asks the fork for the earliest
    build with ``-Y`` so this can return ``True`` for the stock line too).

    ``False`` is reserved for a build we affirmatively know rejects it, and nothing
    populates that today.

    Tolerant of a ``-dirty`` suffix, like :func:`accepts_consumer_flag`: a dirty
    build of a listed commit still has the flag.
    """
    tag = (build_tag or "").strip().casefold()
    if not tag:
        return None
    if tag.endswith("-dirty"):
        tag = tag[: -len("-dirty")]
    if tag in {t.casefold() for t in BUILD_TAGS_ACCEPTING_VERIFY_LOG}:
        return True
    return None


def accepts_consumer_flag(build_tag: str) -> bool:
    """Whether a build identified by ``build_tag`` will accept ``--consumer``.

    Tolerant of a ``-dirty`` suffix: a dirty build of a listed commit still has
    the flag. Deliberately **False for anything unrecognised** — an unknown build
    is not evidence the flag is safe, and the failure mode of guessing wrong is a
    ripper that reports itself missing.
    """
    tag = (build_tag or "").strip().casefold()
    if tag.endswith("-dirty"):
        tag = tag[: -len("-dirty")]
    return tag in {t.casefold() for t in BUILD_TAGS_ACCEPTING_CONSUMER_FLAG}


#: Builds whose provider contract lists ``--prefer-disc-isrc`` in P1. **Enumerated,
#: never inferred from a version**, for the reason ``--consumer``'s set gives.
#: ``.24`` is the first (its ``PROVIDER-CONTRACT.md`` at ``93afa15``, built at
#: ``g16b9469``, line 60; round 35, TASKS R20). A later build joins when its own
#: contract is filed and still lists the option: ``.25`` (``5f1d036``, built at
#: ``g3e978f9``, line 60) on 2026-10-19; ``.26`` (``ca0f097``, built at
#: ``ge2b52b1``, line 60) on 2026-10-21; ``.27`` (``5aeefc4``, built at
#: ``g580c46c``, line 60) on 2026-10-26; ``.28`` (``3f288fb``, built at
#: ``gef413b1``, line 60) on 2026-11-03; ``.29`` (``8d2ca72``, built at
#: ``g2a06e064``, line 60) on 2026-11-04; ``.30`` (``5cc1c6b``, built at
#: ``g0c276fc``, line 60) on 2026-11-05; ``.31`` (``e531a33``, built at
#: ``g6eacb8b``, line 60) on 2026-11-11; ``.32`` (``edb73dd``, built at
#: ``gbfe2766``, line 60) on 2026-11-13; ``.33`` (``13bec0a``, built at
#: ``g965ca8b``, line 60) on 2026-11-16; ``.34`` (``fb28088``, built at
#: ``g3069c11``, line 60) on 2026-11-16, at the fork's round 41 lap 3 S9; ``.35``
#: (``1280aa4``, built at ``g11c2d91``, line 60) on 2026-11-23, where the option is
#: **accepted and ignored**: the disc's ISRC wins by default since ``.35`` (their
#: round 42 lap 1 S4, as our round 41 lap 4 S14 answered; the selection at
#: ``cyanrip@1280aa4:src/cyanrip_main.c:1371-1373``, the option still declared at
#: ``:3467-3468``). It stays in the set because cyanrip still accepts it, and our
#: rip is unchanged by the move: the flag asked for what is now the default.
BUILD_TAGS_ACCEPTING_PREFER_DISC_ISRC: Final[frozenset[str]] = frozenset(
    {
        "platterpus-fork-g93afa15",
        "platterpus-fork-g5f1d036",
        "platterpus-fork-gca0f097",
        "platterpus-fork-g5aeefc4",
        "platterpus-fork-g3f288fb",
        "platterpus-fork-g8d2ca72",
        "platterpus-fork-g5cc1c6b",
        "platterpus-fork-ge531a33",
        "platterpus-fork-gedb73dd",
        "platterpus-fork-g13bec0a",
        "platterpus-fork-gfb28088",
        "platterpus-fork-g1280aa4",
        # `.36`, round 44's subject from 2026-11-30: its `PROVIDER-CONTRACT.md` at `ed95bf2` (built at `g93422c9`, same `src/` and `meson.build`) carries `--prefer-disc-isrc` (line 60) in P1.
        "platterpus-fork-ged95bf2",
        # `.37`, round 44's closing pin from 2026-12-03: its `PROVIDER-CONTRACT.md` at `a815ed3` (built at `g01fbb78`, same `src/` and `meson.build`) carries `--prefer-disc-isrc` (line 60) in P1.
        "platterpus-fork-ga815ed3",
        # `.38`, round 45's build, approved 2026-12-14: its `PROVIDER-CONTRACT.md` at `6366c078` (built at `g43349d5`, same `src/` and `meson.build`) carries `--prefer-disc-isrc` (line 61) in P1.
        "platterpus-fork-g6366c07",
        # `.39` rebuilt, round 46's build, approved 2026-12-23: its `PROVIDER-CONTRACT.md` at `b01dfff0` (built at `g8e710b4`, same `src/` and `meson.build`) carries `--prefer-disc-isrc` (line 61) in P1.
        "platterpus-fork-gb01dfff",
        # `.40`, round 47's build under review from 2026-12-23, on beta since that day: its `PROVIDER-CONTRACT.md` at `9559c6fd` (built at `g4a7b8a6`, same `src/` and `meson.build`) carries `--prefer-disc-isrc` (line 61) in P1.
        "platterpus-fork-g9559c6f",
        # `.41`, round 48's build under review from 2026-12-27, published that day: its `PROVIDER-CONTRACT.md` at `178ed480` (built at `gb5be292`, same `src/` and `meson.build`) carries `--prefer-disc-isrc` (line 61) in P1.
        "platterpus-fork-g178ed48",
        # `.42`, read ahead of its release on 2026-12-29: its `PROVIDER-CONTRACT.md` at `132256ae` (built at `g153d790`, same `src/` and `meson.build`) carries `--prefer-disc-isrc` (line 61) in P1.
        "platterpus-fork-g132256a",
    }
)


def accepts_prefer_disc_isrc(build_tag: str) -> bool:
    """Whether a build identified by ``build_tag`` accepts ``--prefer-disc-isrc``.

    Tolerant of a ``-dirty`` suffix, and False for anything unrecognised, exactly
    as :func:`accepts_consumer_flag`: cyanrip refuses an unknown option, and a
    refused rip reads as a missing ripper.
    """
    tag = (build_tag or "").strip().casefold()
    if tag.endswith("-dirty"):
        tag = tag[: -len("-dirty")]
    return tag in {t.casefold() for t in BUILD_TAGS_ACCEPTING_PREFER_DISC_ISRC}


#: Builds whose provider contract lists ``--prefer-accuraterip-match`` in P1.
#: The fork built it in ``.27`` (``6e2ca21``; their round 36 lap 7 S3, which our
#: lap 3 S4 accepted): at the ``-Z`` repeat limit it keeps first a read AccurateRip
#: matches, by its v1 or v2 checksum at confidence 1 or more, the higher confidence
#: winning (``cyanrip@709337a:src/cyanrip_main.c:1809-1834``). **``.27`` is the
#: first, from 2026-10-26**: released on beta at ``5aeefc4`` (their round 36 lap
#: 10 S4), and P1 of ITS filed contract lists the option
#: (``round-36-lap-10-provider-contract-g580c46c.md`` line 61, built at
#: ``g580c46c``, whose ``src/`` and ``meson.build`` equal ``5aeefc4``'s), as
#: ``.24``'s, ``.25``'s and ``.26``'s tags joined
#: :data:`BUILD_TAGS_ACCEPTING_PREFER_DISC_ISRC`. A later build joins when its own
#: contract is filed and still lists it: ``.28`` (``3f288fb``, built at
#: ``gef413b1``, line 61) on 2026-11-03; ``.29`` (``8d2ca72``, built at
#: ``g2a06e064``, line 61) on 2026-11-04; ``.30`` (``5cc1c6b``, built at
#: ``g0c276fc``, line 61) on 2026-11-05; ``.31`` (``e531a33``, built at
#: ``g6eacb8b``, line 61) on 2026-11-11; ``.32`` (``edb73dd``, built at
#: ``gbfe2766``, line 61) on 2026-11-13; ``.33`` (``13bec0a``, built at
#: ``g965ca8b``, line 61) on 2026-11-16; ``.34`` (``fb28088``, built at
#: ``g3069c11``, line 61) on 2026-11-16; ``.35`` (``1280aa4``, built at
#: ``g11c2d91``, line 61) on 2026-11-23. Enumerated, never inferred from a
#: version, for the reason ``--consumer``'s set gives: cyanrip refuses an option
#: it does not know, and a refused rip reads as a missing ripper. Every build not
#: listed reaches the verified-read chase instead (``verified_read_chase.py``,
#: TASKS R7), which stays for every build without the option.
BUILD_TAGS_ACCEPTING_PREFER_ACCURATERIP_MATCH: Final[frozenset[str]] = frozenset(
    {
        "platterpus-fork-g5aeefc4",
        "platterpus-fork-g3f288fb",
        "platterpus-fork-g8d2ca72",
        "platterpus-fork-g5cc1c6b",
        "platterpus-fork-ge531a33",
        "platterpus-fork-gedb73dd",
        "platterpus-fork-g13bec0a",
        "platterpus-fork-gfb28088",
        "platterpus-fork-g1280aa4",
        # `.36`, round 44's subject from 2026-11-30: its `PROVIDER-CONTRACT.md` at `ed95bf2` (built at `g93422c9`, same `src/` and `meson.build`) carries `--prefer-accuraterip-match` (line 61) in P1.
        "platterpus-fork-ged95bf2",
        # `.37`, round 44's closing pin from 2026-12-03: its `PROVIDER-CONTRACT.md` at `a815ed3` (built at `g01fbb78`, same `src/` and `meson.build`) carries `--prefer-accuraterip-match` (line 61) in P1.
        "platterpus-fork-ga815ed3",
        # `.38`, round 45's build, approved 2026-12-14: its `PROVIDER-CONTRACT.md` at `6366c078` (built at `g43349d5`, same `src/` and `meson.build`) carries `--prefer-accuraterip-match` (line 62) in P1.
        "platterpus-fork-g6366c07",
        # `.39` rebuilt, round 46's build, approved 2026-12-23: its `PROVIDER-CONTRACT.md` at `b01dfff0` (built at `g8e710b4`, same `src/` and `meson.build`) carries `--prefer-accuraterip-match` (line 62) in P1.
        "platterpus-fork-gb01dfff",
        # `.40`, round 47's build under review from 2026-12-23, on beta since that day: its `PROVIDER-CONTRACT.md` at `9559c6fd` (built at `g4a7b8a6`, same `src/` and `meson.build`) carries `--prefer-accuraterip-match` (line 62) in P1.
        "platterpus-fork-g9559c6f",
        # `.41`, round 48's build under review from 2026-12-27, published that day: its `PROVIDER-CONTRACT.md` at `178ed480` (built at `gb5be292`, same `src/` and `meson.build`) carries `--prefer-accuraterip-match` (line 62) in P1.
        "platterpus-fork-g178ed48",
        # `.42`, read ahead of its release on 2026-12-29: its `PROVIDER-CONTRACT.md` at `132256ae` (built at `g153d790`, same `src/` and `meson.build`) carries `--prefer-accuraterip-match` (line 62) in P1.
        "platterpus-fork-g132256a",
    }
)


def accepts_prefer_accuraterip_match(build_tag: str) -> bool:
    """Whether a build identified by ``build_tag`` accepts ``--prefer-accuraterip-match``.

    Tolerant of a ``-dirty`` suffix, and False for anything unrecognised, exactly
    as :func:`accepts_prefer_disc_isrc`. True for ``.27`` (``5aeefc4``), ``.28``
    (``3f288fb``), ``.29`` (``8d2ca72``), ``.30`` (``5cc1c6b``), ``.31``
    (``e531a33``), ``.32`` (``edb73dd``), ``.33`` (``13bec0a``), ``.34``
    (``fb28088``), ``.35`` (``1280aa4``), ``.36`` (``ed95bf2``), ``.37``
    (``a815ed3``), ``.38`` (``6366c07``), ``.39`` (``b01dfff``), ``.40`` (``9559c6f``),
    ``.41`` (``178ed48``) and ``.42`` (``132256a``) today.
    """
    tag = (build_tag or "").strip().casefold()
    if tag.endswith("-dirty"):
        tag = tag[: -len("-dirty")]
    return tag in {t.casefold() for t in BUILD_TAGS_ACCEPTING_PREFER_ACCURATERIP_MATCH}


#: Builds whose provider contract lists ``--reread-time-limit SECONDS`` in P1:
#: after each whole-track ``-Z`` read of a track that has not converged, once its
#: reads have taken SECONDS or more, no further read starts (their round 36 lap
#: 10 S11, accepted by our lap 11 S6). ``.28`` is the first: ``3f288fb``, P1 line
#: 62 of ``round-37-lap-04-provider-contract-gef413b1.md``; then ``.29``
#: (``8d2ca72``, ``round-38-lap-05-provider-contract-g2a06e064.md`` line 62) and
#: ``.30`` (``5cc1c6b``, ``round-38-lap-12-provider-contract-g0c276fc.md`` line
#: 62), ``.31`` (``e531a33``, ``round-39-lap-01-provider-contract-g6eacb8b.md``
#: line 62), ``.32`` (``edb73dd``,
#: ``round-40-lap-01-provider-contract-gbfe2766.md`` line 62), ``.33``
#: (``13bec0a``, ``round-41-lap-01-provider-contract-g965ca8b.md`` line 62,
#: ``GEN_OPT_ONE`` at ``cyanrip@13bec0a:src/cyanrip_main.c:3378``) and ``.34``
#: (``fb28088``, ``round-41-lap-03-provider-contract-g3069c11.md`` line 62,
#: ``GEN_OPT_ONE`` at ``cyanrip@fb28088:src/cyanrip_main.c:3415``) and ``.35``
#: (``1280aa4``, ``round-42-lap-01-provider-contract-g11c2d91.md`` line 62,
#: ``GEN_OPT_ONE`` at ``cyanrip@1280aa4:src/cyanrip_main.c:3471``). ``.27``'s
#: contract does not list it. The range is a whole number from 1
#: to INT32_MAX (the option's ``GEN_OPT_ONE`` row at
#: ``cyanrip@3f288fb:src/cyanrip_main.c:2990``, ``cyanrip@8d2ca72:…:3035`` and
#: ``cyanrip@5cc1c6b:…:3214``), and it is refused without ``-Z``
#: (``cyanrip@5cc1c6b:src/cyanrip_main.c:3414-3417``). Sent on the securing pass
#: from round 39 (``securing_time_limit.securing_pass_time_limit``). Enumerated, never
#: inferred from a version, for ``--consumer``'s reason.
BUILD_TAGS_ACCEPTING_REREAD_TIME_LIMIT: Final[frozenset[str]] = frozenset(
    {
        "platterpus-fork-g3f288fb",
        "platterpus-fork-g8d2ca72",
        "platterpus-fork-g5cc1c6b",
        "platterpus-fork-ge531a33",
        "platterpus-fork-gedb73dd",
        "platterpus-fork-g13bec0a",
        "platterpus-fork-gfb28088",
        "platterpus-fork-g1280aa4",
        # `.36`, round 44's subject from 2026-11-30: its `PROVIDER-CONTRACT.md` at `ed95bf2` (built at `g93422c9`, same `src/` and `meson.build`) carries `--reread-time-limit` (line 62) in P1.
        "platterpus-fork-ged95bf2",
        # `.37`, round 44's closing pin from 2026-12-03: its `PROVIDER-CONTRACT.md` at `a815ed3` (built at `g01fbb78`, same `src/` and `meson.build`) carries `--reread-time-limit` (line 62) in P1.
        "platterpus-fork-ga815ed3",
        # `.38`, round 45's build, approved 2026-12-14: its `PROVIDER-CONTRACT.md` at `6366c078` (built at `g43349d5`, same `src/` and `meson.build`) carries `--reread-time-limit` (line 63) in P1.
        "platterpus-fork-g6366c07",
        # `.39` rebuilt, round 46's build, approved 2026-12-23: its `PROVIDER-CONTRACT.md` at `b01dfff0` (built at `g8e710b4`, same `src/` and `meson.build`) carries `--reread-time-limit` (line 63) in P1.
        "platterpus-fork-gb01dfff",
        # `.40`, round 47's build under review from 2026-12-23, on beta since that day: its `PROVIDER-CONTRACT.md` at `9559c6fd` (built at `g4a7b8a6`, same `src/` and `meson.build`) carries `--reread-time-limit` (line 63) in P1.
        "platterpus-fork-g9559c6f",
        # `.41`, round 48's build under review from 2026-12-27, published that day: its `PROVIDER-CONTRACT.md` at `178ed480` (built at `gb5be292`, same `src/` and `meson.build`) carries `--reread-time-limit` (line 63) in P1.
        "platterpus-fork-g178ed48",
        # `.42`, read ahead of its release on 2026-12-29: its `PROVIDER-CONTRACT.md` at `132256ae` (built at `g153d790`, same `src/` and `meson.build`) carries `--reread-time-limit` (line 63) in P1.
        "platterpus-fork-g132256a",
    }
)


def accepts_reread_time_limit(build_tag: str) -> bool:
    """Whether a build identified by ``build_tag`` accepts ``--reread-time-limit``.

    Tolerant of a ``-dirty`` suffix, and False for anything unrecognised, exactly
    as :func:`accepts_prefer_accuraterip_match`. True for ``.28`` (``3f288fb``),
    ``.29`` (``8d2ca72``), ``.30`` (``5cc1c6b``), ``.31`` (``e531a33``),
    ``.32`` (``edb73dd``), ``.33`` (``13bec0a``), ``.34`` (``fb28088``) and
    ``.35`` (``1280aa4``), ``.36`` (``ed95bf2``), ``.37`` (``a815ed3``), ``.38``
    (``6366c07``), ``.39`` (``b01dfff``), ``.40`` (``9559c6f``),
    ``.41`` (``178ed48``) and ``.42`` (``132256a``) today.
    """
    tag = (build_tag or "").strip().casefold()
    if tag.endswith("-dirty"):
        tag = tag[: -len("-dirty")]
    return tag in {t.casefold() for t in BUILD_TAGS_ACCEPTING_REREAD_TIME_LIMIT}


#: Builds whose provider contract lists ``--reread-until-accuraterip CONF`` in P1:
#: under ``-Z``, an agreement on a read AccurateRip does not match, on a track it
#: holds at confidence CONF or more, does not end the track; the track reads on
#: until a read AccurateRip matches at CONF or more, or a limit (their round 38
#: lap 16 S13, accepted by our lap 17 S8; built as their round 39 lap 1 S4 says).
#: ``.31`` is the first: ``e531a33``, P1 line 63 of
#: ``round-39-lap-01-provider-contract-g6eacb8b.md``; ``.30``'s contract does not
#: list it. ``.32`` joined on 2026-11-13: ``edb73dd``, P1 line 63 of
#: ``round-40-lap-01-provider-contract-gbfe2766.md`` (``GEN_OPT_ONE`` at
#: ``cyanrip@edb73dd:src/cyanrip_main.c:3364``, the refusal at ``:3572-3575``).
#: ``.33`` joined on 2026-11-16: ``13bec0a``, P1 line 63 of
#: ``round-41-lap-01-provider-contract-g965ca8b.md`` (``GEN_OPT_ONE`` at
#: ``cyanrip@13bec0a:src/cyanrip_main.c:3380``, the refusal at ``:3588-3591``).
#: ``.34`` joined on 2026-11-16, at the fork's round 41 lap 3 S9: ``fb28088``, P1
#: line 63 of ``round-41-lap-03-provider-contract-g3069c11.md`` (``GEN_OPT_ONE`` at
#: ``cyanrip@fb28088:src/cyanrip_main.c:3417``, the refusal at ``:3625-3628``).
#: ``.35`` joined on 2026-11-23, at the fork's round 42 lap 1: ``1280aa4``, P1
#: line 63 of ``round-42-lap-01-provider-contract-g11c2d91.md`` (``GEN_OPT_ONE`` at
#: ``cyanrip@1280aa4:src/cyanrip_main.c:3473``, the refusal at ``:3681-3684``). The range is a whole number from 1 to INT32_MAX (``GEN_OPT_ONE`` at
#: ``cyanrip@e531a33:src/cyanrip_main.c:3345``), refused without ``-Z`` (exit 64,
#: ``cyanrip@e531a33:src/cyanrip_main.c:3553-3556``). Sent on every ``-Z`` pass,
#: never without (``adapters/reread_until_accuraterip_args.py``). Enumerated, never
#: inferred from a version, for ``--consumer``'s reason.
BUILD_TAGS_ACCEPTING_REREAD_UNTIL_ACCURATERIP: Final[frozenset[str]] = frozenset(
    {
        "platterpus-fork-ge531a33",
        "platterpus-fork-gedb73dd",
        "platterpus-fork-g13bec0a",
        "platterpus-fork-gfb28088",
        "platterpus-fork-g1280aa4",
        # `.36`, round 44's subject from 2026-11-30: its `PROVIDER-CONTRACT.md` at `ed95bf2` (built at `g93422c9`, same `src/` and `meson.build`) carries `--reread-until-accuraterip` (line 63) in P1.
        "platterpus-fork-ged95bf2",
        # `.37`, round 44's closing pin from 2026-12-03: its `PROVIDER-CONTRACT.md` at `a815ed3` (built at `g01fbb78`, same `src/` and `meson.build`) carries `--reread-until-accuraterip` (line 63) in P1.
        "platterpus-fork-ga815ed3",
        # `.38`, round 45's build, approved 2026-12-14: its `PROVIDER-CONTRACT.md` at `6366c078` (built at `g43349d5`, same `src/` and `meson.build`) carries `--reread-until-accuraterip` (line 64) in P1.
        "platterpus-fork-g6366c07",
        # `.39` rebuilt, round 46's build, approved 2026-12-23: its `PROVIDER-CONTRACT.md` at `b01dfff0` (built at `g8e710b4`, same `src/` and `meson.build`) carries `--reread-until-accuraterip` (line 64) in P1.
        "platterpus-fork-gb01dfff",
        # `.40`, round 47's build under review from 2026-12-23, on beta since that day: its `PROVIDER-CONTRACT.md` at `9559c6fd` (built at `g4a7b8a6`, same `src/` and `meson.build`) carries `--reread-until-accuraterip` (line 64) in P1.
        "platterpus-fork-g9559c6f",
        # `.41`, round 48's build under review from 2026-12-27, published that day: its `PROVIDER-CONTRACT.md` at `178ed480` (built at `gb5be292`, same `src/` and `meson.build`) carries `--reread-until-accuraterip` (line 64) in P1.
        "platterpus-fork-g178ed48",
        # `.42`, read ahead of its release on 2026-12-29: its `PROVIDER-CONTRACT.md` at `132256ae` (built at `g153d790`, same `src/` and `meson.build`) carries `--reread-until-accuraterip` (line 64) in P1.
        "platterpus-fork-g132256a",
    }
)


def accepts_reread_until_accuraterip(build_tag: str) -> bool:
    """Whether ``build_tag``'s build accepts ``--reread-until-accuraterip``.

    Tolerant of a ``-dirty`` suffix, and False for anything unrecognised, exactly
    as :func:`accepts_reread_time_limit`. True for ``.31`` (``e531a33``),
    ``.32`` (``edb73dd``), ``.33`` (``13bec0a``), ``.34`` (``fb28088``) and
    ``.35`` (``1280aa4``), ``.36`` (``ed95bf2``), ``.37`` (``a815ed3``), ``.38``
    (``6366c07``), ``.39`` (``b01dfff``), ``.40`` (``9559c6f``),
    ``.41`` (``178ed48``) and ``.42`` (``132256a``) today.
    """
    tag = (build_tag or "").strip().casefold()
    if tag.endswith("-dirty"):
        tag = tag[: -len("-dirty")]
    return tag in {t.casefold() for t in BUILD_TAGS_ACCEPTING_REREAD_UNTIL_ACCURATERIP}


# --- Round 44's three sends (our lap 4 S10) ------------------------------------
#
# Three options our release for `.37` sends, each only to a build whose provider
# contract lists it in P1, for `--consumer`'s reason: cyanrip refuses an option it
# does not know, and a refused rip reads as a missing ripper. Enumerated, never
# inferred from a version. The words, and which route sends each, live in
# `adapters/drive_flags_args.py`.

#: Builds whose provider contract lists ``--overwrite-existing`` in P1. ``.36``
#: (``ed95bf2``) is the first, as a no-op (P1 line 88 of
#: ``round-43-lap-05-provider-contract-g93422c9.md``, "which every rip does
#: now; accepted so a caller can ask for it"; ``GEN_OPT_ONE`` at
#: ``cyanrip@ed95bf2:src/cyanrip_main.c:3744``); ``.37`` (``a815ed3``, P1 line 91
#: of ``round-44-lap-05-provider-contract-g01fbb78.md``, ``GEN_OPT_ONE`` at
#: ``cyanrip@a815ed3:src/cyanrip_main.c:4244``) refuses, at 64, a rip that would
#: overwrite a file without it (the fork's round 44 lap 3 S33, lap 5 S6). ``.35``'s
#: contract does not list it, so ``.35`` never gets it. ``.38`` (``6366c07``, round
#: 45's build under test, P1 line 93 of
#: ``round-45-lap-09-provider-contract-g43349d5.md``, ``GEN_OPT_ONE`` at
#: ``cyanrip@6366c078:src/cyanrip_main.c:4546``) refuses as ``.37`` does, and so
#: does ``.39`` rebuilt (``b01dfff``, round 46's build under review, P1 line 94 of
#: ``round-46-lap-03-provider-contract-g8e710b4.md``, ``GEN_OPT_ONE`` at
#: ``cyanrip@b01dfff0:src/cyanrip_main.c:4792``) and ``.40`` (``9559c6f``, round
#: 47's build under review, P1 line 94 of ``round-47-lap-01-provider-contract-g4a7b8a6.md``,
#: ``GEN_OPT_ONE`` at ``cyanrip@9559c6fd:src/cyanrip_main.c:4799``). ``.41``
#: (``178ed48``, round 48's build under review) refuses too: P1 line 94 of
#: ``round-48-lap-01-provider-contract-gb5be292.md``, ``cyanrip@178ed480:src/cyanrip_main.c:4835``.
#: ``.42`` (``132256a``) too: P1 line 94 of ``round-48-lap-09-provider-contract-g153d790.md``,
#: ``cyanrip@132256ae:src/cyanrip_main.c:5128``.
BUILD_TAGS_ACCEPTING_OVERWRITE_EXISTING: Final[frozenset[str]] = frozenset(
    {
        "platterpus-fork-ged95bf2",
        "platterpus-fork-ga815ed3",
        "platterpus-fork-g6366c07",
        "platterpus-fork-gb01dfff",
        "platterpus-fork-g9559c6f",
        "platterpus-fork-g178ed48",
        "platterpus-fork-g132256a",
    }
)

#: Builds whose provider contract lists ``--lock-tray`` in P1: ``.37`` only
#: (``a815ed3``, P1 line 67 of ``round-44-lap-05-provider-contract-g01fbb78.md``;
#: ``GEN_OPT_ONE`` at ``cyanrip@a815ed3:src/cyanrip_main.c:4194``). It sends
#: PREVENT ALLOW MEDIUM REMOVAL after the drive opens and releases it on every exit
#: it runs, not on SIGKILL (the fork's round 44 lap 3 S18, our R223). ``.38``
#: (``6366c07``, round 45's build under test, P1 line 68 of
#: ``round-45-lap-09-provider-contract-g43349d5.md``; ``GEN_OPT_ONE`` at
#: ``cyanrip@6366c078:src/cyanrip_main.c:4494``) lists it too, and so does ``.39``
#: rebuilt (``b01dfff``, P1 line 68 of
#: ``round-46-lap-03-provider-contract-g8e710b4.md``; ``GEN_OPT_ONE`` at
#: ``cyanrip@b01dfff0:src/cyanrip_main.c:4738``) and ``.40`` (``9559c6f``, P1 line 68
#: of ``round-47-lap-01-provider-contract-g4a7b8a6.md``; ``GEN_OPT_ONE`` at
#: ``cyanrip@9559c6fd:src/cyanrip_main.c:4745``). ``.41`` (``178ed48``) lists it at P1
#: line 68 of ``round-48-lap-01-provider-contract-gb5be292.md``
#: (``cyanrip@178ed480:src/cyanrip_main.c:4781``), and ``.42`` (``132256a``) at line 68
#: of ``round-48-lap-09-provider-contract-g153d790.md`` (``cyanrip@132256ae:src/cyanrip_main.c:5074``).
BUILD_TAGS_ACCEPTING_LOCK_TRAY: Final[frozenset[str]] = frozenset(
    {
        "platterpus-fork-ga815ed3",
        "platterpus-fork-g6366c07",
        "platterpus-fork-gb01dfff",
        "platterpus-fork-g9559c6f",
        "platterpus-fork-g178ed48",
        "platterpus-fork-g132256a",
    }
)

#: Builds whose provider contract lists ``--read-c2`` in P1: ``.37`` only
#: (``a815ed3``, P1 line 66 of ``round-44-lap-05-provider-contract-g01fbb78.md``;
#: ``GEN_OPT_ONE`` at ``cyanrip@a815ed3:src/cyanrip_main.c:4192``, refused without
#: ``--diagnostics`` at ``:4432``, exit 64, the fork's round 44 lap 5 S8). ``.38``
#: (``6366c07``, round 45's build under test, P1 line 67 of
#: ``round-45-lap-09-provider-contract-g43349d5.md``; ``GEN_OPT_ONE`` at
#: ``cyanrip@6366c078:src/cyanrip_main.c:4492``, refused without ``--diagnostics``
#: at ``:4736``) lists it too, and so does ``.39`` rebuilt (``b01dfff``, P1 line 67
#: of ``round-46-lap-03-provider-contract-g8e710b4.md``; ``GEN_OPT_ONE`` at
#: ``cyanrip@b01dfff0:src/cyanrip_main.c:4736``, refused without ``--diagnostics``
#: at ``:4990``) and ``.40`` (``9559c6f``, P1 line 67 of
#: ``round-47-lap-01-provider-contract-g4a7b8a6.md``; ``GEN_OPT_ONE`` at
#: ``cyanrip@9559c6fd:src/cyanrip_main.c:4743``, refused at ``:4997``). ``.41``
#: (``178ed48``) lists it at P1 line 67 of
#: ``round-48-lap-01-provider-contract-gb5be292.md``
#: (``cyanrip@178ed480:src/cyanrip_main.c:4779``, refused at ``:5033``), and ``.42``
#: (``132256a``) at line 67 of ``round-48-lap-09-provider-contract-g153d790.md``
#: (``cyanrip@132256ae:src/cyanrip_main.c:5072``, refused at ``:5326``).
BUILD_TAGS_ACCEPTING_READ_C2: Final[frozenset[str]] = frozenset(
    {
        "platterpus-fork-ga815ed3",
        "platterpus-fork-g6366c07",
        "platterpus-fork-gb01dfff",
        "platterpus-fork-g9559c6f",
        "platterpus-fork-g178ed48",
        "platterpus-fork-g132256a",
    }
)


#: Builds whose provider contract lists ``--measure-accurate-stream`` in P1:
#: ``.38`` only (``6366c07``, round 45's build under test, P1 line 58 of
#: ``round-45-lap-09-provider-contract-g43349d5.md``; ``GEN_OPT_ONE`` at
#: ``cyanrip@6366c078:src/cyanrip_main.c:4467``; the fork's round 45 lap 9 S10,
#: their HW-30, our P3). Never an app rip's (``assert_no_measure_accurate_stream``
#: at the rip argv chokepoint); the Full acceptance run's U3 sends it through the
#: ``(measure-accurate-stream)`` placeholder (TASKS R342). ``.39`` rebuilt
#: (``b01dfff``) lists it at P1 line 58 of
#: ``round-46-lap-03-provider-contract-g8e710b4.md`` (``GEN_OPT_ONE`` at
#: ``cyanrip@b01dfff0:src/cyanrip_main.c:4711``), and ``.40`` (``9559c6f``) at P1 line
#: 58 of ``round-47-lap-01-provider-contract-g4a7b8a6.md`` (``:4718``). ``.41``
#: (``178ed48``): line 58 of ``round-48-lap-01-provider-contract-gb5be292.md``
#: (``cyanrip@178ed480:src/cyanrip_main.c:4754``). ``.42`` (``132256a``): line 58 of
#: ``round-48-lap-09-provider-contract-g153d790.md`` (``cyanrip@132256ae:src/cyanrip_main.c:5047``).
BUILD_TAGS_ACCEPTING_MEASURE_ACCURATE_STREAM: Final[frozenset[str]] = frozenset(
    {
        "platterpus-fork-g6366c07",
        "platterpus-fork-gb01dfff",
        "platterpus-fork-g9559c6f",
        "platterpus-fork-g178ed48",
        "platterpus-fork-g132256a",
    }
)


#: Builds whose provider contract lists ``--stop-disc-at-exit`` in P1: ``.38``
#: only (``6366c07``, P1 line 69 of
#: ``round-45-lap-09-provider-contract-g43349d5.md``; the fork's round 45 lap 1
#: S11 and our lap 2 S25, HW-27). Never an app rip's
#: (``assert_no_stop_disc_at_exit``); the Full acceptance run's R4 sends it once,
#: on a ``-I`` probe, so an hour's cooling starts at a known moment. ``.39`` rebuilt
#: (``b01dfff``) lists it at P1 line 69 of
#: ``round-46-lap-03-provider-contract-g8e710b4.md`` (``GEN_OPT_ONE`` at
#: ``cyanrip@b01dfff0:src/cyanrip_main.c:4740``), and ``.40`` (``9559c6f``) at P1 line
#: 69 of ``round-47-lap-01-provider-contract-g4a7b8a6.md`` (``:4747``). ``.41``
#: (``178ed48``): line 69 of ``round-48-lap-01-provider-contract-gb5be292.md``
#: (``cyanrip@178ed480:src/cyanrip_main.c:4783``). ``.42`` (``132256a``): line 69 of
#: ``round-48-lap-09-provider-contract-g153d790.md`` (``cyanrip@132256ae:src/cyanrip_main.c:5076``).
BUILD_TAGS_ACCEPTING_STOP_DISC_AT_EXIT: Final[frozenset[str]] = frozenset(
    {
        "platterpus-fork-g6366c07",
        "platterpus-fork-gb01dfff",
        "platterpus-fork-g9559c6f",
        "platterpus-fork-g178ed48",
        "platterpus-fork-g132256a",
    }
)


#: Builds whose provider contract lists ``--stop-track-file`` in P1: ``.39``
#: rebuilt only (``b01dfff``, round 46's build under review, P1 line 71 of
#: ``round-46-lap-03-provider-contract-g8e710b4.md``; ``GEN_OPT_ONE`` at
#: ``cyanrip@b01dfff0:src/cyanrip_main.c:4744``; the fork's round 46 lap 3 S4,
#: their US-76, our R49). ``.39`` as first built (``ab41c79f``) lacks it and was
#: never published or named here. An app rip sends it with the rip's own stop file
#: (``adapters/stop_track_file_args.py``), so *Stop this track* works; any other
#: build is sent nothing, and the control says why it is greyed out. ``.40``
#: (``9559c6f``) lists it at P1 line 71 of
#: ``round-47-lap-01-provider-contract-g4a7b8a6.md`` (``GEN_OPT_ONE`` at
#: ``cyanrip@9559c6fd:src/cyanrip_main.c:4751``), and ``.41`` (``178ed48``) at P1 line
#: 71 of ``round-48-lap-01-provider-contract-gb5be292.md``
#: (``cyanrip@178ed480:src/cyanrip_main.c:4787``). ``.42`` (``132256a``): line 71 of
#: ``round-48-lap-09-provider-contract-g153d790.md`` (``cyanrip@132256ae:src/cyanrip_main.c:5080``).
BUILD_TAGS_ACCEPTING_STOP_TRACK_FILE: Final[frozenset[str]] = frozenset(
    {
        "platterpus-fork-gb01dfff",
        "platterpus-fork-g9559c6f",
        "platterpus-fork-g178ed48",
        "platterpus-fork-g132256a",
    }
)


def _listed(tags: frozenset[str], build_tag: str) -> bool:
    """Whether ``build_tag`` is in ``tags``: ``-dirty`` tolerated, case folded."""
    tag = (build_tag or "").strip().casefold()
    if tag.endswith("-dirty"):
        tag = tag[: -len("-dirty")]
    return bool(tag) and tag in {t.casefold() for t in tags}


def accepts_overwrite_existing(build_tag: str) -> bool:
    """Whether ``build_tag``'s build accepts ``--overwrite-existing``.

    Tolerant of a ``-dirty`` suffix, and False for anything unrecognised, exactly
    as :func:`accepts_reread_until_accuraterip`. True for ``.36`` (``ed95bf2``) and
    ``.37`` (``a815ed3``) today.
    """
    return _listed(BUILD_TAGS_ACCEPTING_OVERWRITE_EXISTING, build_tag)


def accepts_lock_tray(build_tag: str) -> bool:
    """Whether ``build_tag``'s build accepts ``--lock-tray``. ``.37`` today."""
    return _listed(BUILD_TAGS_ACCEPTING_LOCK_TRAY, build_tag)


def accepts_read_c2(build_tag: str) -> bool:
    """Whether ``build_tag``'s build accepts ``--read-c2``. ``.37`` today."""
    return _listed(BUILD_TAGS_ACCEPTING_READ_C2, build_tag)


def accepts_stop_disc_at_exit(build_tag: str) -> bool:
    """Whether ``build_tag``'s build accepts ``--stop-disc-at-exit``. ``.38``."""
    return _listed(BUILD_TAGS_ACCEPTING_STOP_DISC_AT_EXIT, build_tag)


def accepts_measure_accurate_stream(build_tag: str) -> bool:
    """Whether ``build_tag``'s build accepts ``--measure-accurate-stream``. ``.38``."""
    return _listed(BUILD_TAGS_ACCEPTING_MEASURE_ACCURATE_STREAM, build_tag)


def accepts_stop_track_file(build_tag: str) -> bool:
    """Whether ``build_tag``'s build accepts ``--stop-track-file``. ``.39`` rebuilt."""
    return _listed(BUILD_TAGS_ACCEPTING_STOP_TRACK_FILE, build_tag)


#: Builds whose ``-O`` (over-read into the lead-in and lead-out) is BOUNDED: each
#: frame outside the disc is read once, through the cdda layer and not through
#: paranoia, a refused one is written as silence, and the track says so in a
#: ``Beyond disc: N of M frames refused (written as silence)`` line. Before
#: ``.24``, ``-O`` read those frames through paranoia to its retry limit, which
#: hung the rig's BDR-209D for about 23 minutes on 2026-07-22, so this set is
#: what lets ``overreadprobe.txt`` send ``-O`` at all (TASKS R24).
#:
#: **Read from each build's source, not from a lap** (Critical rule #12, *derive
#: the number*). Each entry has the three pieces: the one-frame read
#: (``crip_read_frame_beyond_disc``), the branch that sends every frame outside
#: the disc to it under ``-O``, and the log line, in ``src/cyanrip_main.c`` and
#: ``src/cyanrip_log.c``:
#:
#: * ``.24`` ``93afa15``: ``:648``, ``:683``, ``cyanrip_log.c:481``;
#: * ``.25`` ``5f1d036``: ``:662``, ``:697``, ``cyanrip_log.c:481``;
#: * ``.26`` ``ca0f097``: ``:717``, ``:752``, ``cyanrip_log.c:491``;
#: * ``.27`` ``5aeefc4``: ``:725``, ``:760``, ``cyanrip_log.c:533``;
#: * ``.28`` ``3f288fb``: ``:780``, ``:815``, ``cyanrip_log.c:544``;
#: * ``.29`` ``8d2ca72``: ``:783``, ``:818``, ``cyanrip_log.c:613``;
#: * ``.30`` ``5cc1c6b``: ``:848``, ``:883``, ``cyanrip_log.c:613``;
#: * ``.31`` ``e531a33``: ``:866``, ``:901``, ``cyanrip_log.c:613``;
#: * ``.32`` ``edb73dd``: ``:885``, ``:920``, ``cyanrip_log.c:627``;
#: * ``.33`` ``13bec0a``: ``:901``, ``:935-937``, ``cyanrip_log.c:627`` (the read
#:   at ``:910``, the bound ``ctx->audio_end_lsn`` set at ``:606`` and ``:701``);
#: * ``.34`` ``fb28088``: ``:924``, ``:958-960``, ``cyanrip_log.c:627`` (the read
#:   at ``:933``, the bound ``ctx->audio_end_lsn`` set at ``:614`` and ``:724``);
#: * ``.35`` ``1280aa4``: ``:983``, ``:1017-1019``, ``cyanrip_log.c:636`` (the read
#:   at ``:992``, the bound set at ``:614`` and ``:757``; lines 959-1119 are
#:   ``.34``'s 900-1060 line for line, read 2026-11-23).
#:
#: The one change since ``.24`` is where the lead-out begins: from ``.29`` the
#: branch's upper bound is ``ctx->audio_end_lsn``, not ``ctx->end_lsn``
#: (``cyanrip@6fa6fe57``, "Bound an Enhanced CD's offset read by the audio
#: session's end"). The two are the same frame on a one-session disc
#: (``cyanrip@edb73dd:src/cyanrip_main.c:590``); only an Enhanced CD moves it, to
#: session 1's end (``:685``). The read itself (``:894``, one ``cdio_cddap_read``
#: of one frame) and the line's wording are unchanged. ``.23`` (``891c79e``) has
#: no such function; :func:`bounds_overread` says ``False`` for it and for every
#: earlier numbered release. Enumerated, never inferred from a version: a later
#: build joins when its own source has been read.
BUILD_TAGS_BOUNDING_OVERREAD: Final[frozenset[str]] = frozenset(
    {
        "platterpus-fork-g93afa15",
        "platterpus-fork-g5f1d036",
        "platterpus-fork-gca0f097",
        "platterpus-fork-g5aeefc4",
        "platterpus-fork-g3f288fb",
        "platterpus-fork-g8d2ca72",
        "platterpus-fork-g5cc1c6b",
        "platterpus-fork-ge531a33",
        "platterpus-fork-gedb73dd",
        "platterpus-fork-g13bec0a",
        "platterpus-fork-gfb28088",
        "platterpus-fork-g1280aa4",
        # `.36`, round 44's subject from 2026-11-30: its `PROVIDER-CONTRACT.md` at `ed95bf2` (built at `g93422c9`, same `src/` and `meson.build`) carries `-O`, bounded (line 69; `crip_read_frame_beyond_disc` at `cyanrip@ed95bf2:src/cyanrip_main.c:990`) in P1.
        "platterpus-fork-ged95bf2",
        # `.37`, round 44's closing pin from 2026-12-03: its `PROVIDER-CONTRACT.md` at `a815ed3` (built at `g01fbb78`, same `src/` and `meson.build`) carries `-O`, bounded (line 72; `crip_read_frame_beyond_disc` at `cyanrip@a815ed3:src/cyanrip_main.c:1443`) in P1.
        "platterpus-fork-ga815ed3",
        # `.38`, round 45's build, approved 2026-12-14: its `PROVIDER-CONTRACT.md` at `6366c078` (built at `g43349d5`, same `src/` and `meson.build`) carries `-O`, bounded (line 74; `crip_read_frame_beyond_disc` at `cyanrip@6366c078:src/cyanrip_main.c:1733`) in P1.
        "platterpus-fork-g6366c07",
        # `.39` rebuilt, round 46's build, approved 2026-12-23: its `PROVIDER-CONTRACT.md` at `b01dfff0` (built at `g8e710b4`, same `src/` and `meson.build`) carries `-O`, bounded (line 75; `crip_read_frame_beyond_disc` at `cyanrip@b01dfff0:src/cyanrip_main.c:1735`) in P1.
        "platterpus-fork-gb01dfff",
        # `.40`, round 47's build under review from 2026-12-23, on beta since that day: its `PROVIDER-CONTRACT.md` at `9559c6fd` (built at `g4a7b8a6`, same `src/` and `meson.build`) carries `-O`, bounded (line 75; `crip_read_frame_beyond_disc` at `cyanrip@9559c6fd:src/cyanrip_main.c:1778`) in P1.
        "platterpus-fork-g9559c6f",
        # `.41`, round 48's build under review from 2026-12-27, published that day: its `PROVIDER-CONTRACT.md` at `178ed480` (built at `gb5be292`, same `src/` and `meson.build`) carries `-O`, bounded (line 75; `crip_read_frame_beyond_disc` at `cyanrip@178ed480:src/cyanrip_main.c:1795`) in P1.
        "platterpus-fork-g178ed48",
        # `.42`, read ahead of its release on 2026-12-29: its `PROVIDER-CONTRACT.md` at `132256ae` (built at `g153d790`, same `src/` and `meson.build`) carries `-O`, bounded (line 75; `crip_read_frame_beyond_disc` at `cyanrip@132256ae:src/cyanrip_main.c:2006`) in P1.
        "platterpus-fork-g132256a",
    }
)

#: The release sequence of ``.24`` (``93afa15``), the first build that bounds
#: ``-O``. A numbered release before it is KNOWN not to.
FIRST_RELEASE_BOUNDING_OVERREAD: Final[int] = 35


def bounds_overread(build_tag: str) -> bool | None:
    """Whether ``build_tag``'s build bounds ``-O``. **Tri-state.**

    ``True`` for a build in :data:`BUILD_TAGS_BOUNDING_OVERREAD`, tolerant of a
    ``-dirty`` suffix as the other per-build sets are. ``False`` for a numbered
    fork release older than ``.24``, which is known to read outside the disc
    through paranoia (``.23``, ``891c79e``, and before). ``None`` for everything
    else — stock cyanrip, a fork commit outside the release list, a later release
    whose source has not been read yet, no tag at all: not determined, which is
    not a pass either, and a caller deciding whether to send ``-O`` must refuse
    it. Never raises.
    """
    tag = (build_tag or "").strip().casefold()
    if tag.endswith("-dirty"):
        tag = tag[: -len("-dirty")]
    if not tag:
        return None
    if tag in {t.casefold() for t in BUILD_TAGS_BOUNDING_OVERREAD}:
        return True
    prefix = f"{FORK_BRANCH}-g".casefold()
    if not tag.startswith(prefix):
        return None
    seq = release_seq_for_commit(tag[len(prefix) :])
    if seq is not None and seq < FIRST_RELEASE_BOUNDING_OVERREAD:
        return False
    return None


# --- Builds whose -Z log the per-track record can read ----------------------------
#
# The two sets below are keyed by the fork's BUILD NUMBER (the ``N`` of
# ``+platterpus.N``, read off the rip's banner by
# ``track_record_sources.fork_build_number``), not by build tag, because the record
# reads the banner its log printed. They live here, beside the per-build sets
# above, so naming a build under review names it in them too: until 2026-11-17
# they lived in ``track_record_sources.py`` and stayed at ``.31`` while ``.32``,
# ``.33`` and ``.34`` were each named here, so every re-read track of a ``.34`` rip
# said "not determined" (the fork's round 41 lap 5 S18).
# ``tests/test_build_sets_cover_the_pin.py`` holds each set to the pin under review
# and the production pin. ``track_record_sources`` re-exports both names.

#: **Fork build numbers whose log we can read for the AccurateRip-guided ``-Z``
#: rule** (``--reread-until-accuraterip``). Its log text is P2 of each build's
#: provider contract, read by :mod:`platterpus.reread_ar_overrule` into the
#: track's ``secure_rerip_ar_overrule``. A build joins when its own source prints
#: the same lines from the same rule, each read by content, never by version:
#:
#: * ``.31`` ``e531a33`` (2026-11-11, their round 39 lap 1 S2): the early end
#:   ``cyanrip@e531a33:src/cyanrip_main.c:2140``, the limit lines naming the
#:   overrule ``:2180-2242``, the row ``src/cyanrip_log.c:852``; P2 of
#:   ``round-39-lap-01-provider-contract-g6eacb8b.md`` lines 376 and 504.
#: * ``.32`` ``edb73dd``: ``cyanrip@edb73dd:src/cyanrip_main.c:2159``,
#:   ``:2199-2261``, ``src/cyanrip_log.c:866``.
#: * ``.33`` ``13bec0a``: ``cyanrip@13bec0a:src/cyanrip_main.c:2175``,
#:   ``:2215-2277``, ``src/cyanrip_log.c:866``.
#: * ``.34`` ``fb28088``: ``cyanrip@fb28088:src/cyanrip_main.c:2212``,
#:   ``:2252-2314``, ``src/cyanrip_log.c:866``.
#: * ``.35`` ``1280aa4``: ``cyanrip@1280aa4:src/cyanrip_main.c:2268``,
#:   ``:2308-2370``, ``src/cyanrip_log.c:875``.
#:
#: Read 2026-11-17: ``cyanrip_rip_track`` (``.31`` lines 1738-2517) is
#: line-for-line the same at ``.32`` (``:1757-2536``), ``.33`` (``:1773-2552``) and
#: ``.34`` (``:1810-2589``), ``src/spool.h`` (the rule's ``crip_agreement_overruled``
#: and ``crip_spool_ar_verified``) is unchanged from ``e531a33`` to ``fb28088``, and
#: the track block's ``Secure re-read:`` rows (``.31``'s ``cyanrip_log.c:838-900``)
#: are the same at ``:852-914`` in each later build; each later contract's P2 lists
#: the same rows (``round-40-lap-01-provider-contract-gbfe2766.md`` lines 377 and
#: 505, ``round-41-lap-01-provider-contract-g965ca8b.md`` 377 and 505,
#: ``round-41-lap-03-provider-contract-g3069c11.md`` 377 and 506).
#: ``.35`` read 2026-11-23: ``crip_keep_reads`` and ``cyanrip_rip_track``
#: (``cyanrip@1280aa4:src/cyanrip_main.c:1556-2656``) are ``.34``'s lines
#: 1500-2600 line for line, ``src/spool.h`` is unchanged, and the track block's
#: rows at ``src/cyanrip_log.c:847-939`` are ``.34``'s 838-930; its contract's P2
#: lists the same rows (``round-42-lap-01-provider-contract-g11c2d91.md`` 378 and
#: 510).
#: * ``.36`` ``ed95bf2``: ``cyanrip@ed95bf2:src/cyanrip_main.c:2477``, the row
#:   ``src/cyanrip_log.c:1055``, read 2026-11-30.
#: * ``.37`` ``a815ed3``: ``cyanrip@a815ed3:src/cyanrip_main.c:2953``, the row
#:   ``src/cyanrip_log.c:1056``, ``src/spool.h`` unchanged from ``ed95bf2``, read
#:   2026-12-03.
#: * ``.38`` ``6366c07``: ``cyanrip@6366c078:src/cyanrip_main.c:3241``, the row
#:   ``src/cyanrip_log.c:1100``, read 2026-12-09: ``cyanrip_rip_track``
#:   (``:2834-3633``) is ``.37``'s ``:2543-3342`` line for line, the track block's
#:   ``Secure re-read:`` and ``Other read:`` rows (``src/cyanrip_log.c:1084-1164``)
#:   are ``.37``'s ``:1040-1120``, and ``src/spool.h`` is unchanged from ``a815ed3``.
#: * ``.39`` rebuilt ``b01dfff``: ``cyanrip@b01dfff0:src/cyanrip_main.c:3411``, the
#:   row ``src/cyanrip_log.c:1112``, read 2026-12-16: ``cyanrip_rip_track``
#:   (``:2941-3844``) is ``.38``'s ``:2834-3633`` with two additions only, the
#:   per-track stop (``--stop-track-file``: its frame check ``:3170``, its boundary
#:   check ``:3421`` after the early end and the agreement, and its own ``Done;``
#:   line ``:2472-2503``) and each read's time (``:3333-3350``); the early end and
#:   the limit lines are unchanged, the track block's rows (``src/cyanrip_log.c:
#:   1090-1176``) are ``.38``'s ``:1084-1164`` plus the stop's row ``:1104-1109``,
#:   and ``src/spool.h`` is unchanged from ``6366c078``. A stopped track's
#:   ``Done;`` line can carry the overrule clause, read by the same reader.
#: * ``.40`` ``9559c6f``: ``cyanrip@9559c6fd:src/cyanrip_main.c:3454``, the row
#:   ``src/cyanrip_log.c:1229``, read 2026-12-23: ``cyanrip_rip_track``,
#:   ``cyanrip_log_track_end`` and ``src/spool.h`` are ``.39``'s byte for byte.
#: * ``.41`` ``178ed48``: ``cyanrip@178ed480:src/cyanrip_main.c:3490``, the row
#:   ``src/cyanrip_log.c:1265``, read 2026-12-27: ``cyanrip_rip_track`` is ``.40``'s
#:   with one addition, the stop at a read answered with no disc present
#:   (``:3211-3220``), which ends the rip; ``cyanrip_log_track_end`` and
#:   ``src/spool.h`` are ``.40``'s byte for byte.
#: * ``.42`` ``132256a``: ``cyanrip@132256ae:src/cyanrip_main.c:3772``, the row
#:   ``src/cyanrip_log.c:1299``, read 2026-12-29: ``cyanrip_rip_track`` is ``.41``'s but
#:   for the track's time, taken sooner, and its files, written when the track is done
#:   (``:4066-4070``, ``:4188-4190``); no read is chosen differently.
#:   ``cyanrip_log_track_end`` and ``src/spool.h`` are ``.41``'s byte for byte.
AR_GUIDED_CONVERGENCE_BUILDS: Final[frozenset[int]] = frozenset(
    {31, 32, 33, 34, 35, 36, 37, 38, 39, 40, 41, 42}
)

#: **Fork builds whose log prints an ``Other read:`` line for EVERY ``-Z`` read
#: that was not kept** (:mod:`platterpus.other_reads`), so a converged track that
#: prints none had all its reads agree, and the record's count is exact (TASKS
#: R140, our round 39 lap 2 S16). Read in their source, not assumed: each distinct
#: checksum of a ``-Z`` track is filed as its own spool, a repeat adding a count,
#: every spool is copied onto the track when the track is decided
#: (``crip_keep_reads``), and the log prints one line per read not kept:
#:
#: * ``.30`` ``5cc1c6b``: spools ``cyanrip@5cc1c6b:src/cyanrip_main.c:2011``,
#:   ``crip_keep_reads`` ``:1422`` called at ``:2351``, the lines
#:   ``src/cyanrip_log.c:869-891``.
#: * ``.31`` ``e531a33``: spools ``cyanrip@e531a33:src/cyanrip_main.c:2034-2079``,
#:   ``crip_keep_reads`` ``:1442-1460`` called at ``:2480``, the lines
#:   ``src/cyanrip_log.c:874-896``.
#: * ``.32`` ``edb73dd``: ``cyanrip@edb73dd:src/cyanrip_main.c:2053-2098``,
#:   ``:1461-1479`` called at ``:2499``, ``src/cyanrip_log.c:888-910``.
#: * ``.33`` ``13bec0a``: ``cyanrip@13bec0a:src/cyanrip_main.c:2069-2114``,
#:   ``:1477-1495`` called at ``:2515``, ``src/cyanrip_log.c:888-910``.
#: * ``.34`` ``fb28088``: ``cyanrip@fb28088:src/cyanrip_main.c:2106-2151``,
#:   ``:1512-1530`` called at ``:2552``, ``src/cyanrip_log.c:888-910``.
#: * ``.35`` ``1280aa4``: ``cyanrip@1280aa4:src/cyanrip_main.c:2162-2207``,
#:   ``:1568-1586`` called at ``:2608``, ``src/cyanrip_log.c:897-919`` (read
#:   2026-11-23 as the set above says).
#:
#: ``.32`` to ``.34`` were read 2026-11-17: ``crip_keep_reads`` whole (``.31``'s
#: ``:1442-1505``) and ``cyanrip_rip_track`` whole are line-for-line ``.31``'s, and
#: so is the ``Other read:`` loop. The one gap in the chain is
#: ``crip_keep_reads``'s allocation failing, which prints no lines at all; a
#: converged ``-Z`` track has at most ``-r`` spools, so it is an out-of-memory case
#: only. Enumerated, never ``>= 30``: a later build joins when its own source is
#: read, and until then its record keeps the floor, which is true and only weaker.
#: ``.36`` ``ed95bf2``: ``crip_keep_reads`` at ``cyanrip@ed95bf2:src/cyanrip_main.c:1647``,
#: called at ``:2817``; the kept-read rows at ``src/cyanrip_log.c:1077``, read 2026-11-30.
#: ``.37`` ``a815ed3``: ``crip_keep_reads`` at ``cyanrip@a815ed3:src/cyanrip_main.c:2108``
#: (``.36``'s 1647-1669 line for line), called at ``:3297``; the kept-read rows at
#: ``src/cyanrip_log.c:1078``, read 2026-12-03.
#: ``.38`` ``6366c07``: ``crip_keep_reads`` at ``cyanrip@6366c078:src/cyanrip_main.c:2398``
#: (``.37``'s 2108-2171 line for line), called at ``:3588``; the kept-read rows at
#: ``src/cyanrip_log.c:1122``, read 2026-12-09.
#: ``.39`` rebuilt ``b01dfff``: ``crip_keep_reads`` at ``cyanrip@b01dfff0:src/cyanrip_main.c:2505``
#: (``.38``'s 2398-2461 line for line), called at ``:3791``, also for a track the
#: per-track stop ended after a whole read; the kept-read rows at
#: ``src/cyanrip_log.c:1134``, read 2026-12-16.
#: ``.40`` ``9559c6f``: ``crip_keep_reads`` at ``cyanrip@9559c6fd:src/cyanrip_main.c:2548``
#: (``.39``'s byte for byte), called at ``:3834``; the kept-read rows at
#: ``src/cyanrip_log.c:1251``, read 2026-12-23.
#: ``.41`` ``178ed48``: ``crip_keep_reads`` at ``cyanrip@178ed480:src/cyanrip_main.c:2573``
#: (``.40``'s byte for byte), called at ``:3870``; the kept-read rows at
#: ``src/cyanrip_log.c:1287``, read 2026-12-27.
#: ``.42`` ``132256a``: ``crip_keep_reads`` at ``cyanrip@132256ae:src/cyanrip_main.c:2855``
#: (``.41``'s byte for byte), called at ``:4159``; the kept-read rows at
#: ``src/cyanrip_log.c:1321``, read 2026-12-29.
OTHER_READS_COMPLETE_BUILDS: Final[frozenset[int]] = frozenset(
    {30, 31, 32, 33, 34, 35, 36, 37, 38, 39, 40, 41, 42}
)


NEXT_VERSION_UNDER_REVIEW: Final[str] = "0.9.4-rc1+platterpus.4"

# --- The full commits behind the short pins ---------------------------------
#
# **Why the short pins stay short, and the full commits sit BESIDE them.** The
# claude-code-skills review of 2026-10-26 (item 2.1) asked for the full 40-character
# SHA, compared with `git rev-parse HEAD` before building. The short pin is not only
# a git revision here: it is the build tag the binary prints. The fork's meson
# `vcs_tag` fills the banner from `git rev-parse --short HEAD`
# (`cyanrip@5f1d036:src/meson.build:125-128`), so `FORK_EXPECTED_BUILD_TAG`,
# `_tag_is_approved`'s exact comparison, every `BUILD_TAGS_*` set, the keys of
# `FORK_RELEASE_SEQ_BY_PIN`, the status block's D6 line and every lap of the
# handshake record are spelled in seven characters. A 40-character `FORK_PIN`
# would make the approved tag `platterpus-fork-g<40 hex>`, which no binary prints,
# and every rip would report `unapproved`. So the full commit is a second fact,
# recorded once in this table and read in one place: the build script, which
# refuses unless HEAD is exactly it.
#
# Resolved from the fork's own clone on 2026-10-26
# (`git -C /home/user/cyanrip rev-parse 5f1d036 5aeefc4 3952c03`), not typed from
# a lap. `tests/test_fork_source.py` holds each entry's prefix to its short pin,
# and refuses a named pin with no entry, so moving a pin without recording its
# full commit fails the suite rather than silently weakening the build check.

#: :data:`FORK_PIN` in full.
FORK_PIN_FULL: Final[str] = "178ed480f22b92a09323575e768f822a21dd1305"
#: :data:`PIN_UNDER_REVIEW` in full.
PIN_UNDER_REVIEW_FULL: Final[str] = "132256aefcddd2b6f9409da653c456345ccd647a"
#: :data:`FORK_TEST_PIN` in full.
FORK_TEST_PIN_FULL: Final[str] = "3952c03a397790b7c6bd4ae07a5a01c0a5d65e77"

#: Every full commit we have recorded, for :func:`full_commit_for`.
FULL_COMMITS: Final[tuple[str, ...]] = (
    FORK_PIN_FULL,
    PIN_UNDER_REVIEW_FULL,
    FORK_TEST_PIN_FULL,
)

_HEX_DIGITS: Final[frozenset[str]] = frozenset("0123456789abcdef")


def full_commit_for(pin: str) -> str:
    """The full 40-character commit ``pin`` names, or ``""`` when we have none.

    A pin that is already 40 hex characters is its own answer. A shorter one (at
    least seven characters, as every pin we use is) answers with the recorded full
    commit it is a prefix of. ``""`` means *not recorded*: a manifest's newer
    release, or a commit an operator typed, whose full SHA this file never held.
    The build script then checks only that HEAD begins with the pin, which is
    weaker, and says so in its log rather than pretending to the stronger check.
    """
    key = (pin or "").strip().lower()
    if len(key) < 7 or not set(key) <= _HEX_DIGITS:
        return ""
    if len(key) == 40:
        return key
    for full in FULL_COMMITS:
        if full.startswith(key):
            return full
    return ""


# --- Which build the wizard actually installs -------------------------------


@dataclass(frozen=True)
class ForkTarget:
    """A commit the wizard can build, with the banner a correct build must print.

    **Why this exists rather than one more constant.** The build step and the verify
    step each named a *separate* module constant — ``FORK_PIN`` and
    ``FORK_EXPECTED_BUILD_TAG`` — which happened to agree only because one is
    derived from the other. The moment a second installable build existed (a test
    pin, nominated mid-round), "build X, then assert it printed Y" became two
    independent edits, and getting one of them wrong installs a binary while
    reporting the other. Bundling the pin with the tag it must print makes the pair
    un-drift-able: there is one object, and the build and the check read the same
    field off it.
    """

    #: Short commit SHA to detach onto.
    pin: str
    #: The version string, banner parenthetical excluded.
    version: str
    #: Human-readable reason this target exists, for the log and the wizard UI.
    why: str
    #: ``meson setup`` options this pin needs, validated. **Empty by default, and the
    #: default is the safe one** — round 11 §0, measured: ``meson_options.txt`` is
    #: absent at ``ddf7ac3`` (our production pin), and meson fails the *entire*
    #: configure on an unknown ``-D``. A flag written as a constant would therefore
    #: have made the current pin unbuildable and killed the downgrade path, which is
    #: the one thing retaining a previous stable exists to guarantee.
    #:
    #: Belongs on ``ForkTarget`` for the same reason :attr:`build_tag` does: it is a
    #: property *of the pin*, and the class exists so pin-dependent facts cannot drift
    #: apart into separate constants that agree only by accident.
    meson_options: tuple[str, ...] = ()
    #: Where the approval is written (a lap's path), for the record and the test
    #: that checks it, never for the menu: a reader of the install menu was shown
    #: lap paths and rule numbers (TASKS R261), so :attr:`why` says it in words.
    record: str = ""

    @property
    def build_tag(self) -> str:
        """The banner parenthetical a correct build of :attr:`pin` prints."""
        return f"{FORK_BRANCH}-g{self.pin}"

    @property
    def full_commit(self) -> str:
        """The full commit HEAD must equal before building, or ``""`` if unrecorded.

        Derived from :attr:`pin` through :func:`full_commit_for`, so it cannot
        drift from the pin: one object owns the pin and every fact about it.
        """
        return full_commit_for(self.pin)

    @property
    def banner(self) -> str:
        """The exact first line a correct build prints.

        Only meaningful when :attr:`version` is a real version. For an
        operator-supplied commit it is not — read :attr:`expectation` instead, which
        says so rather than composing a sentence around a placeholder.
        """
        return f"cyanrip {self.version} ({self.build_tag})"

    @property
    def version_known(self) -> bool:
        """False for an operator-supplied commit, whose `meson.build` we cannot read."""
        return not self.version.startswith("(")

    @property
    def expectation(self) -> str:
        """What a correct build must print, stated as strictly as we can and no more.

        For a pinned build that is the whole banner. For a commit handed to
        ``--install-ripper`` it is the build tag alone, because the version string of an
        arbitrary commit is genuinely unknown to us and printing a guess next to the
        word "expects" would invite a comparison against a number we never measured.
        The verify step keys on the tag in both cases, so nothing is weakened.
        """
        if self.version_known:
            return self.banner
        return (
            f"a banner ending ({self.build_tag}) — the version string is not "
            "predictable for a commit we do not pin"
        )


# --- Round state: ONE predicate, and every surface delegates to it ------------
# `same_commit` used to live 70 lines below this point. It moved up because the
# constants here need it at import time, and because the alternative — a second
# prefix comparison inlined where it was needed — is exactly the "two surfaces
# answering one question" shape that `CLAUDE.md` names. One implementation, one
# place, called by everything.


def same_commit(a: str, b: str) -> bool:
    """Whether two git revisions name the same commit, allowing for short SHAs.

    Git abbreviations are prefixes, so ``ddf7ac3`` and a full 40-character SHA
    beginning ``ddf7ac3`` are the same commit and must compare equal. Comparison
    is case-insensitive because git accepts either case.

    **A prefix match is not proof of identity** — two commits can share a short
    prefix — but the alternative here is a bare ``==``, which reports *different*
    for two spellings of the same revision, and that is the error this exists to
    stop. The tighter check belongs to the build step, which reads the tag off the
    binary it just produced; this only decides which sentence to print.

    Empty strings never match: an unset pin is not "the same as" anything, and
    returning True there would silently approve a build nobody named.
    """
    left, right = a.strip().lower(), b.strip().lower()
    if not left or not right:
        return False
    return left.startswith(right) or right.startswith(left)


def a_round_is_reviewing_a_build() -> bool:
    """Whether a handshake round is currently reviewing a ripper build.

    **Derived from the pins, not from a flag anyone has to remember to clear.**
    A round under review means `PIN_UNDER_REVIEW` names something other than the
    approved production pin; the moment a round closes, the reviewed build *is*
    the approved build and the two coincide.

    Written after the alternative failed twice in one hour on 2026-08-27. Two
    separate user-facing strings — the acceptance script's wrong-ripper FAIL and
    :data:`UNDER_REVIEW_TARGET`'s own `why` — each carried a hard-coded sentence
    saying a round was open. Round 14 had closed. An operator who had installed
    the fork's *newer* release read that they had the wrong build for a round
    that was not running: every word deliberate, the sentence false, and false in
    the direction that tells someone they are behind when they are ahead.
    """
    return not same_commit(PIN_UNDER_REVIEW, FORK_PIN)


def is_the_build_under_review(commit: str) -> bool:
    """Whether ``commit`` is the build an open round is reviewing, so it must be kept.

    **One predicate for every surface that could replace an installed ripper.** On
    2026-09-25 the operator's Full run on 0.6.59 stopped at section A with `.15`
    installed, a day after `.16` had been. Two surfaces could have done it, each by
    comparing the installed build with `FORK_PIN` alone: the cyanrip update check
    offered to "put the approved build back" as a one-click default, and the setup
    wizard counted anything but `FORK_PIN` as "not installed" and rebuilt it. Both
    were right between rounds and wrong during one, because during a round the build
    to keep is the one under review. Asked here, once, so the offer and the wizard
    cannot answer differently.

    **A ``-dirty`` build of the pin under review is NOT it** (2026-10-26, the
    claude-code-skills review, item 2.2): :func:`same_commit` is a prefix match, so
    ``5aeefc4-dirty`` matched ``5aeefc4`` and the offer, the wizard and the ripper
    status all kept a binary that says itself it was built from a changed tree.
    """
    return (
        bool(commit)
        and not is_dirty_build(commit)
        and a_round_is_reviewing_a_build()
        and same_commit(commit, PIN_UNDER_REVIEW)
    )


def pin_under_review_role() -> str:
    """What `PIN_UNDER_REVIEW` *is* right now, in words true either way.

    The single sentence every surface prints about the pin's standing. A caller
    that wants to say this must call here rather than compose its own — a second
    copy is a second thing to go stale, which is the whole history of this
    function.
    """
    return f"{PIN_UNDER_REVIEW} {_pin_under_review_role_clause()}"


def pin_under_review_label() -> str:
    """The SHORT noun phrase for what ``PIN_UNDER_REVIEW`` is right now.

    The same fact as :func:`pin_under_review_role`, for a caller that needs a
    label rather than a sentence — *"the build under test"* while a round is
    open, *"the approved build"* when none is (the glossary's words, R261).

    **Added 2026-09-15 because a caller composed its own copy**, which is the one
    thing this function's neighbours' docstrings ask callers not to do. The
    acceptance run's section A printed:

        installed build is platterpus-fork-gfe4d2c4 — **the build under review**
        (fe4d2c4 **is the APPROVED production pin (no handshake round is open, so
        there is no build under review)**)

    Both halves come from this module; only the second was derived. The first was
    a dict literal in `uiscript/runner.py`, written when a round happened to be
    open, and it contradicts the clause printed beside it in the same breath —
    the same two-surfaces-one-question shape as `docs/testing.md` §5.al, at the
    scale of a single sentence, in the message an operator reads at 2am to decide
    whether the night's run is about the right binary.
    """
    if a_round_is_reviewing_a_build():
        return "the build under test"
    return "the approved build"


def pin_under_review_reason() -> str:
    """WHY the pin has the standing it has, without restating the standing.

    A companion to :func:`pin_under_review_label`, for the caller that has
    already printed the label and would otherwise repeat it. Section A's message
    is that caller: with the label derived it read *"the approved production pin
    (fe4d2c4 is the APPROVED production pin (no handshake round is open, so there
    is no build under review))"* — self-consistent at last, and saying the same
    thing three times inside two nested parentheses.
    """
    if a_round_is_reviewing_a_build():
        return "a handshake round is reviewing it"
    return "no handshake round is open"


def _pin_under_review_role_clause() -> str:
    """The clause alone, for a caller that has already named the pin.

    Names the round and never calls it OPEN (2026-10-07): a build is a round's
    subject before that round's first lap, so "open" was false in every report of
    that day's Full run on `.21`, while the round number is true throughout.
    """
    if a_round_is_reviewing_a_build():
        return (
            f"is the build handshake round {PIN_UNDER_REVIEW_ROUND} reviews; no "
            "handshake round has approved it yet"
        )
    return (
        "is the APPROVED build (no handshake round is open, so there is no "
        "build under test)"
    )


def pin_the_rig_should_install() -> str:
    """The one commit an acceptance run must have installed. **One place.**

    Extracted 2026-09-08 because the expression
    ``FORK_TEST_PIN if rig_installs_the_test_pin() else PIN_UNDER_REVIEW`` had
    reached two call sites and was about to reach a third (the GUI build picker).
    Two of the three surfaces that answer *"which build?"* had already disagreed
    that week — `ripper_choices`' menu called the reviewed pin mandatory, and the
    acceptance script's abort message told an operator to install it — and both
    were fixed by deriving rather than restating. Adding a third copy of the
    derivation would be the same defect with the fix applied to it.

    `docs/testing.md` §5.o, taken at the moment of writing the third caller
    rather than after a rig run finds them disagreeing.
    """
    return FORK_TEST_PIN if rig_installs_the_test_pin() else PIN_UNDER_REVIEW


def rig_installs_the_test_pin() -> bool:
    """Whether an acceptance run must install the TEST pin rather than the
    reviewed one.

    **Derived from the two pins, for the same reason
    :func:`a_round_is_reviewing_a_build` is.** Protocol §6a's sequence is *agree a
    test pin → both install it → run the session*, so when a round nominates a
    build distinct from the one it is reviewing, the rig installs the **test
    pin** — the reviewed build is the round's *subject*, not necessarily the
    binary that goes on the drive. When no separate test pin exists the two
    coincide and the reviewed build is what gets installed, which is why this is
    a comparison and not a flag.

    Written 2026-09-07 because :data:`UNDER_REVIEW_TARGET`'s `why` still said
    *"what an acceptance run must be on"* — true for every round up to 15, and
    false for round 16, which is the first to name a separate test pin. It is the
    exact defect that constant's own comment describes: a hard-coded answer to a
    question whose answer moves, in a string an operator reads at 2am while
    deciding what to install. `--install-ripper list` printed **two** candidates
    and told them the wrong one was mandatory.

    Nothing aborted on it — `expect-ripper-under-test` accepts both pins, and
    `git diff a9aedf0..ddc1e8c -- src/ meson.build` is empty, so the two round-16
    builds are behaviourally identical. What it would have cost is the artifact's
    provenance: a rip tagged `ga9aedf0` when both projects' records say the
    session ran `gddc1e8c`, which is the mis-pairing class this module exists to
    prevent rather than a wasted night.
    """
    # THE TEST PIN MUST BELONG TO THE ROUND BEING REVIEWED. Comparing only the two
    # pins answered "is there a test pin?" with "is there a stale one?": round 24
    # declares no test pin, `FORK_TEST_PIN` still held round 21's, and the pins
    # differ — so this returned True and the rig was pointed at a build two rounds
    # retired. A test pin is a round's nomination, not a standing setting.
    return (
        a_round_is_reviewing_a_build()
        and FORK_TEST_PIN_ROUND == PIN_UNDER_REVIEW_ROUND
        and not same_commit(FORK_TEST_PIN, PIN_UNDER_REVIEW)
    )


def current_test_pin() -> str | None:
    """This round's test pin, or ``None`` when the round names none. **One place.**

    :data:`FORK_TEST_PIN` is a standing constant and keeps the last test pin any
    round nominated. So "is this build the test pin?" asked of it directly answers
    for the wrong round as soon as a later round opens without one. That is how
    round 21's `3952c03` was still being described as *"the test pin — seeing it
    here during a test session is expected"* while round 26 was reviewing a
    different build. Every consumer asks here instead.
    """
    return FORK_TEST_PIN if rig_installs_the_test_pin() else None


def retired_test_pins() -> tuple[str, ...]:
    """Every test pin no open round is using: the superseded list, plus
    :data:`FORK_TEST_PIN` itself when it is not this round's.

    Excluded when it names the reviewed or the production commit, because then it
    is not retired: it is the build under review or the approved one, and calling
    it retired would be the same mistake in the opposite direction.
    """
    stale = (
        FORK_TEST_PIN
        and current_test_pin() is None
        and not same_commit(FORK_TEST_PIN, PIN_UNDER_REVIEW)
        and not same_commit(FORK_TEST_PIN, FORK_PIN)
    )
    return (FORK_TEST_PIN, *SUPERSEDED_TEST_PINS) if stale else SUPERSEDED_TEST_PINS


#: The role a build plays in section A, when the test pin is the only answer.
_TEST_PIN_ONLY_ROLE: Final[str] = (
    "the agreed trial build, and the ONLY build this round's close condition "
    "can be answered on"
)


def accepted_rig_builds() -> dict[str, str]:
    """``{build tag: role}`` — every build an acceptance run may be on. **One place.**

    `expect-ripper-under-test` asserts against this, and the evidence bundle's
    manifest describes it. Both used to derive the answer themselves from the raw
    test-pin constants, and on 2026-09-24 that stopped the maintainer's round-26
    acceptance run at its first assertion: the rig had exactly the build the round
    reviews (`df91ae7`), and section A refused it because it accepted only round
    21's test pin (`3952c03`). That pin was five rounds stale.
    :func:`rig_installs_the_test_pin` had already learned that a test pin belongs
    to one round. The build picker had been moved onto it the day before. Section
    A and the manifest never were — `docs/testing.md` §5.o, one fix applied at one
    of three surfaces.

    So the question is answered here, from the same predicate
    :func:`pin_the_rig_should_install` uses. The relation tests hold them
    together: the build the app tells the operator to install is always one this
    function accepts.

    * **No test pin for this round**, or one that is the reviewed commit: the
      reviewed pin, and nothing else.
    * **This round's test pin, and the same program as the reviewed pin**: either
      one (round 16 — the two were byte-identical in `src/`).
    * **This round's test pin, and a different program**: the test pin only. A
      session on the reviewed pin cannot answer the round's close condition
      (round 21, 2026-09-17).
    """
    reviewed = f"{FORK_BRANCH}-g{PIN_UNDER_REVIEW}"
    if not rig_installs_the_test_pin():
        return {reviewed: pin_under_review_label()}
    if TEST_PIN_IS_SAME_PROGRAM_AS_REVIEWED:
        return {
            reviewed: pin_under_review_label(),
            FORK_TEST_BUILD_TAG: "the agreed trial build",
        }
    return {FORK_TEST_BUILD_TAG: _TEST_PIN_ONLY_ROLE}


def expected_rig_build_text() -> str:
    """:func:`accepted_rig_builds` as one sentence for a failure or a manifest."""
    reviewed = f"{FORK_BRANCH}-g{PIN_UNDER_REVIEW}"
    accepted = accepted_rig_builds()
    if list(accepted) == [reviewed]:
        return reviewed
    if reviewed in accepted:
        return " or ".join(accepted)
    return (
        f"{FORK_TEST_BUILD_TAG} (and NOT {reviewed}: round "
        f"{FORK_TEST_PIN_ROUND}'s trial build is a different program this round)"
    )


#: The pin a **closed** round approved. Moves only when a round closes.
PRODUCTION_TARGET: Final[ForkTarget] = ForkTarget(
    pin=FORK_PIN,
    version=FORK_EXPECTED_VERSION,
    why=(
        "the approved build: both projects approved it in handshake round 48 "
        f"(cyanrip {FORK_EXPECTED_VERSION}, the fork's release 60, its version read "
        "from the fork's published release list and checked against the build's "
        "own source). Over +platterpus.40 it reads a doubtful gap between two tracks "
        "again in one more case, stops a rip at once when the disc leaves the drive "
        "and says whether the tray is open, and says more plainly what the drive "
        "answers about read errors; what a rip of a good disc delivers is unchanged. "
        "Round 48's evidence on it is a one-disc run and a short test on a drive through "
        "Platterpus 0.7.143, with no defect found in the build."
    ),
    record="docs/handshake/inbound/round-48-lap-09.md",
    # Built the way the fork publishes it, so its log says `released build`.
    meson_options=FORK_PIN_MESON_OPTIONS,
)


#: The build nominated to gather the hardware evidence an OPEN round needs.
def test_target_why() -> str:
    """The test pin's menu line, derived from the round state when it is called.

    A function rather than a literal so a test can supply a round state and get
    the line that state produces. When this was computed inline at import, the
    "INSTALL THIS ONE" branch could only run in a round that named a separate test
    pin, so the tests of that branch skipped in every other round, which is most of
    them (2026-09-26). Production still calls it once, at import, below.
    """
    return (
        (
            "INSTALL THIS ONE for an acceptance run while the round is open. T"
            if rig_installs_the_test_pin()
            else "t"
        )
        + f"he round-{FORK_TEST_PIN_ROUND} trial build, nominated by both projects "
        "for the joint hardware session — NOT a release, and no round has "
        "approved it, so every rip will report `unapproved`, which is the "
        "correct answer rather than a fault"
    )


def under_review_target_why() -> str:
    """The under-review build's menu line, derived from the round state when called.

    A function for the reason :func:`test_target_why` is: computed inline at
    import, a test could not supply a round state and see the line that state
    produces (2026-09-26).
    """
    return (
        "the round's SUBJECT, but NOT what the rig installs — the "
        f"test-pin entry ({FORK_TEST_PIN}) is. "
        if rig_installs_the_test_pin()
        else "what an acceptance run must be on — it "
    ) + (
        _pin_under_review_role_clause()
        if not rig_installs_the_test_pin()
        else f"It {_pin_under_review_role_clause()}."
    )


TEST_TARGET: Final[ForkTarget] = ForkTarget(
    pin=FORK_TEST_PIN,
    version=FORK_TEST_VERSION,
    why=test_target_why(),
)

#: The build the **currently open round** is reviewing — what `fullacceptance.txt`
#: asserts with `expect-ripper-under-test`, and therefore what an operator must
#: have installed before an acceptance run is worth starting.
#:
#: **Separate from :data:`TEST_TARGET` on purpose.** A test pin is a build
#: nominated to gather evidence and is *not* a release; round 14's reviewed pin is
#: a release (`release_seq` 20, channel `beta`), which is why round 13's close
#: condition was rewritten to measure the shipped artifact. Collapsing the two
#: constants was tried on 2026-08-26 and reverted — see :data:`FORK_TEST_PIN`.
#:
#: The version is **read off the fork's own `HANDSHAKE-RIPPER-VERSION`**, today in
#: round 30 lap 1 (`cyanrip 0.9.4-rc2+platterpus.19 (platterpus-fork-g174a134)`),
#: first in round 14 laps 16 and 17 (`+platterpus.10` on `d9c058c`)
#: — from the artifact, not from memory of it, and it is a pairing they stated
#: rather than one we inferred. The verify step still keys on the build tag, so a
#: wrong version string here would be caught rather than believed.
UNDER_REVIEW_TARGET: Final[ForkTarget] = ForkTarget(
    pin=PIN_UNDER_REVIEW,
    # Round 16's pairing, from their lap-1 wire header lines 10–11:
    # `cyanrip 0.9.4-rc2+platterpus.11 (platterpus-fork-ga9aedf0)`. Read off the
    # artifact. **The version did not move this round and that is correct**: the
    # fork published `+platterpus.11` against `a9aedf0` in its own header, and its
    # ledger has no new numbered release — the same version legitimately covers
    # `978f9b0` and `a9aedf0`. "Move together" means *the pairing is whatever the
    # newest lap states*, never "both strings must change"; a version rendered
    # against a commit the fork did NOT pair it with is the mis-pairing
    # of 2026-08-18 (every field true, the sentence false). It said
    # `+platterpus.10` while `pin` had moved for about as long as it took to
    # notice, which is why the pairing is now asserted by
    # `tests/test_fork_source.py` against the newest inbound lap rather than read.
    # **Round 17's pairing, from their lap-1 wire header lines 13-14:**
    # `cyanrip 0.9.4-rc2+platterpus.12 (platterpus-fork-gfe4d2c4)`. Unlike round
    # 16, the version DID move this round -- it is a release candidate, and the
    # bump is what makes it one. Read off the artifact, not incremented.
    # **Round 22's pairing, from their lap-1 wire header:**
    # `cyanrip 0.9.4-rc2+platterpus.13 (platterpus-fork-g2cce60d)`. Both halves moved
    # this round, and both are read off that ONE line of that ONE lap -- which is the
    # whole point of the pairing test, since reading them from two places is how they
    # came apart before.
    # **Round 24's pairing, from their lap-1 wire header line 14:**
    # `cyanrip 0.9.4-rc2+platterpus.14 (platterpus-fork-g3e01bb3)`. One line of one
    # lap, as the pairing test requires.
    # **Round 26's pairing, from their lap-1 wire header line 14:**
    # `cyanrip 0.9.4-rc2+platterpus.15 (platterpus-fork-gdf91ae7)`.
    # **Round 27's pairing, from their lap-1 wire header line 14:**
    # `cyanrip 0.9.4-rc2+platterpus.16 (platterpus-fork-g221a1df)`.
    # **Round 28's pairing, from their lap-1 wire header line 14:**
    # `cyanrip 0.9.4-rc2+platterpus.17 (platterpus-fork-ge0471f4)`.
    # **Round 29's pairing, from their lap-1 wire header line 14:**
    # `cyanrip 0.9.4-rc2+platterpus.18 (platterpus-fork-g51cc789)`.
    # **Round 30's pairing**, first read off ONE entry of their manifest at
    # `7677b3f5` while lap 1 was held, then off their lap-1 wire header line 14:
    # `cyanrip 0.9.4-rc2+platterpus.19 (platterpus-fork-g174a134)`. `meson.build`
    # line 21 at `174a134` declares the same version.
    # **Round 30's closing run, from their manifest's beta entry at `b62650d`**:
    # `commit` `5704062`, `version` `0.9.4-rc2+platterpus.20`, and `meson.build` at
    # `5704062` declares the same version. That pairing stood here from the beta
    # cut until round 30 closed (2026-10-07).
    # **Round 30 closed**: the pin under review went back to the round's declared
    # pin, `174a134`, which is `FORK_PIN` too, so no round reads as reviewing a
    # build. Their lap-17 wire header line 14 pairs it again:
    # `cyanrip 0.9.4-rc2+platterpus.19 (platterpus-fork-g174a134)`.
    # **Round 31's subject, from their manifest at `edf6b2c`, both channels**:
    # `commit` `ca3f3ea`, `version` `0.9.4-rc2+platterpus.21`, and `meson.build` at
    # `ca3f3ea` declares the same version. One entry of one file, as for `.20`.
    # **Round 32's pairing, from their lap-1 wire header line 14:**
    # `cyanrip 0.9.4-rc2+platterpus.22 (platterpus-fork-g200530e)`, and their
    # manifest at `ca27b95` pairs the same two on both channels.
    # **Round 34's subject, from their manifest's beta entry at `b06d20e`**: `commit`
    # `891c79e`, `version` `0.9.4-rc3+platterpus.23`, as `meson.build` there declares.
    # **Round 35's subject, from their manifest's beta entry at `40d319c`**: `commit`
    # `93afa15`, `version` `0.9.4-rc3+platterpus.24`, as `meson.build` there declares.
    # **Moved to `.25` on 2026-10-19 (their lap 15's R4 override), from their
    # manifest's beta entry at `44d3cf3`**: `commit` `5f1d036`, `version`
    # `0.9.4-rc3+platterpus.25`, as `meson.build` there declares.
    # **Round 36's subject from 2026-10-21 (the owner's word to move round 36's pin
    # to `.26` once released), from their manifest's beta entry at `a085d19`**:
    # `commit` `ca0f097`, `version` `0.9.4-rc3+platterpus.26`, as `meson.build` line
    # 21 there declares.
    # **Moved to `.27` on 2026-10-26 (the owner's word of that day), from their
    # manifest's beta entry at `a3f7043`**: `commit` `5aeefc4`, `version`
    # `0.9.4-rc3+platterpus.27`, as `meson.build` line 21 there declares.
    # **Round 37's subject from 2026-11-03, `.28`, from their manifest's beta entry
    # at `8a9a21d`**: `commit` `3f288fb`, `version` `0.9.4-rc3+platterpus.28`, as
    # `meson.build` line 21 there declares.
    # **Round 38's subject from 2026-11-04, `.29`, from their manifest's beta entry
    # at `1d7a1a4`**: `commit` `8d2ca72`, `version` `0.9.4-rc3+platterpus.29`, as
    # `meson.build` line 21 there declares.
    # **Moved to `.30` on 2026-11-05 (their owner's word of that day, their lap
    # 12's PIN-POLICY), from their manifest's beta entry at `1c8099c3`**: `commit`
    # `5cc1c6b`, `version` `0.9.4-rc3+platterpus.30`, as `meson.build` line 21
    # there declares.
    # **Round 39's subject from 2026-11-11, `.31`, from their lap 1's
    # `HANDSHAKE-RIPPER-VERSION` and their manifest's beta entry at `73f65d7f`**:
    # `commit` `e531a33`, `version` `0.9.4-rc3+platterpus.31`, as `meson.build`
    # line 21 there declares.
    # **Round 40's subject from 2026-11-13, `.32`, from their lap 1's
    # `HANDSHAKE-RIPPER-VERSION` and their manifest's beta entry at `73cb652e`**:
    # `commit` `edb73dd`, `version` `0.9.4-rc3+platterpus.32`, as `meson.build`
    # line 21 there declares.
    # **Round 41's subject from 2026-11-16, `.33`, from their lap 1's
    # `HANDSHAKE-RIPPER-VERSION` and their manifest's beta entry at `57cbf654`**:
    # `commit` `13bec0a`, `version` `0.9.4-rc3+platterpus.33`, as `meson.build`
    # line 21 there declares.
    # **`.34` from 2026-11-16, still round 41, from their lap 3's
    # `HANDSHAKE-RIPPER-VERSION` and their manifest's beta entry at `d7385d18`**:
    # `commit` `fb28088`, `version` `0.9.4-rc3+platterpus.34`, as `meson.build`
    # line 21 there declares.
    # **Round 42's subject from 2026-11-23, `.35`, from their lap 1's
    # `HANDSHAKE-RIPPER-VERSION` and their manifest's beta entry at `d7dfec93`**:
    # `commit` `1280aa4`, `version` `0.9.4-rc3+platterpus.35`, as `meson.build`
    # line 21 there declares.
    # **Round 44's subject from 2026-11-30, `.36`**: their manifest's beta entry at
    # `767ebc0`, `commit` `ed95bf2`, `version` `0.9.4-rc3+platterpus.36`, as
    # `meson.build` line 21 there declares.
    # **Round 44's closing pin from 2026-12-03, `.37`**: their manifest's beta entry
    # at `9b99446`, `commit` `a815ed3`, `version` `0.9.4-rc3+platterpus.37`, as
    # `meson.build` line 21 there declares.
    # **Round 45's build under test from 2026-12-09, `.38`**: not published, so no
    # manifest entry; `commit` `6366c078`, `version` `0.9.4-rc3+platterpus.38`, as
    # `meson.build` line 21 there declares and their lap 9 S8's banner shows.
    # **Round 46's build under review from 2026-12-16, `.39` rebuilt**: not
    # published, so no manifest entry; `commit` `b01dfff0`, `version`
    # `0.9.4-rc3+platterpus.39`, as `meson.build` line 21 there declares and their
    # lap 3 S2 states ("version unchanged" from `ab41c79f`'s `.39`). Published
    # 2026-12-17: their manifest's beta entry at `8ece7925` names the same
    # commit and version (TASKS R389).
    # **Round 47's build under review from 2026-12-23, `.40`**: not published, so no
    # manifest entry; `commit` `9559c6fd`, `version` `0.9.4-rc3+platterpus.40`, as
    # `meson.build` line 21 there declares and their lap 1 S4 states. Published
    # 2026-12-23: their manifest's beta entry at `2bba2576` names the same commit
    # and version (TASKS R423).
    # **Round 48's build under review from 2026-12-27, `.41`**: not published then, so no
    # manifest entry; `commit` `178ed480`, `version` `0.9.4-rc3+platterpus.41`, as
    # `meson.build` line 21 there declares and their lap 1 S4 states. Published
    # 2026-12-27: both entries of their manifest at `0747e89a` name the same commit
    # and version (TASKS R458).
    # **Round 49's build under review from 2026-12-29, `.42`**: their manifest at
    # `e7ee14cb`, `commit` `132256a`, `version` `0.9.4-rc3+platterpus.42`, as
    # `meson.build` line 21 there declares.
    version="0.9.4-rc3+platterpus.42",
    # **DERIVED, NOT ASSERTED.** This sentence used to read "round 14 is the round
    # that would [approve it], and it is open" — a hard-coded claim about round
    # state, which went false the moment round 14 closed and `PIN_UNDER_REVIEW`
    # became the approved production pin. It was the SAME defect, in the same
    # hour, as the acceptance script's wrong-ripper message, which asserted an
    # open round to an operator who was in fact ahead of it. `docs/testing.md`
    # §5.o: enforce a rule across the codebase, not at the place it was learned —
    # so both surfaces now call `pin_under_review_role()` rather than each
    # carrying their own sentence about the same fact.
    why=under_review_target_why(),
    meson_options=PIN_UNDER_REVIEW_MESON_OPTIONS,
)

#: **What the setup wizard and ``--install-ripper`` build by default.**
#:
#: Pointed at :data:`TEST_TARGET` for the v0.6.4b1 beta on the maintainer's explicit
#: instruction — *"Point the test pin / wizard build target at 9003e6f"* — because
#: the beta exists for one purpose: to put both projects on the same build for the
#: joint hardware session. Round 7 is OPEN, so a rip with this installed reports
#: ``ripper_handshake_approval: unapproved``, and **that is the correct answer**, not
#: a defect: a test pin has been approved by nobody. The wizard says so at install
#: time rather than letting the rip report be the first place it surfaces.
#:
#: **Flipping back is this one line.** When round 7 closes, move :data:`FORK_PIN` to
#: the approved pin and point this at :data:`PRODUCTION_TARGET`. Deliberately a
#: separate knob from ``FORK_PIN``: the deviation policy forbids moving the pin while
#: a round is open, and conflating "what we install for a test" with "what a closed
#: round approved" is how a test build becomes the production record by accident.
#: **Flipped back to PRODUCTION_TARGET on 2026-08-07**, which is the one line the
#: note above says it would be. Round 7 closed with GO on both sides, so the test
#: pin has done its job and the wizard builds the release again.
WIZARD_TARGET: Final[ForkTarget] = PRODUCTION_TARGET


def _known_pairing_for(pin: str) -> tuple[str, str] | None:
    """``(version, what this pin IS)`` when ``pin`` is one we hold a pairing for.

    **`target_for_commit` knew this about ONE of its three known pins.** Its
    production branch carries a comment explaining that saying *"version not
    known"* about a commit we DO pin *"printed a false sentence about our own
    pin"*, and that *"a sentence false in a small way is how a night gets lost"*.
    Both true — and the reviewed pin and the **test pin** fell through to the
    honest-for-an-arbitrary-commit default anyway, so `--install-ripper ddc1e8c`
    told an operator the version was unpredictable for the one commit round 16
    agreed on, whose pairing both projects declared at column 0.

    `docs/testing.md` §5.o, at the scale of one function: the rule was written,
    and applied at the place it was learned. This is the sweep, so a fourth known
    pin cannot arrive without one.

    Returns None for a genuinely arbitrary commit, where the default is correct.
    """
    for target, role in (
        (PRODUCTION_TARGET, "the APPROVED build"),
        (UNDER_REVIEW_TARGET, "the build UNDER TEST in the open round"),
        (TEST_TARGET, f"the round-{FORK_TEST_PIN_ROUND} agreed TRIAL BUILD"),
    ):
        if same_commit(pin, target.pin) and target.version:
            return target.version, role
    return None


def target_for_commit(
    pin: str,
    *,
    version: str | None = None,
    meson_options: tuple[str, ...] = (),
) -> ForkTarget:
    """A build target for an ARBITRARY fork commit, for ``--install-ripper <commit>``.

    ``version`` and ``meson_options`` are for the **callers that genuinely know
    them**: the in-app ripper update and ``--install-ripper latest``, each building a
    commit the fork's release manifest described. What the manifest states has been
    validated at that boundary (``ripper_manifest._clean_version`` and
    ``_clean_build_options``), so passing them through is carrying a measured fact
    rather than widening what an operator can inject — an operator typing a commit on
    the command line still gets the honest "version not known" default below, because
    for *them* it genuinely is not.

    ``meson_options`` matters rather than being cosmetic: from schema 2 the manifest
    names the options a commit needs (``-Ddeclare_released=true``), meson fails the
    *whole* configure on an unknown ``-D``, and the empty default is what makes older
    pins still buildable. Threading it here is what lets one install path serve both.

    **Why this exists, and it closes a gap in a rule we had already written.**
    `CLAUDE.md` Critical rule #12 says *"a moving pin needs a route to it that does not
    ship inside a release"*, and names ``platterpus --install-ripper`` as that route.
    It was only half true: the flag existed, but it built :data:`WIZARD_TARGET`, whose
    pin is a module constant — so reaching a new pin still required cutting a release,
    which is the granularity the rule says is wrong. The fork's pin has now moved
    **five times inside one round**, twice in a single day.

    So the pin becomes an argument. What we can still check, we check: a correct build
    of ``pin`` must print ``platterpus-fork-g<pin>``, and :attr:`ForkTarget.build_tag`
    is derived, so the verify step is as strict as for a pinned build.

    What we CANNOT check is the version string — an arbitrary commit's
    ``meson.build`` is unknown to us, and inventing one would put a number we never
    measured into a banner comparison. :attr:`version` therefore says exactly that,
    and the resulting :attr:`banner` is not usable as an equality test. That is the
    honest shape: the tag is verified, the version is declared unknown, and nothing
    pretends otherwise.
    """
    # A commit handed to `--install-ripper` may BE the approved pin — an operator
    # re-installing it deliberately, which is exactly what a rig does when the
    # round's test pin has drifted and it wants the reviewed build back. Saying
    # "no round has approved it" without comparing is a claim we never checked,
    # and it contradicts what `handshake_approval` will report for the very same
    # binary (it keys on the installed BUILD TAG, not on how it was installed).
    # Two surfaces disagreeing about one fact is the failure CLAUDE.md names; the
    # fix is that only one of them decides, and the deciding field is the pin.
    if same_commit(pin, PRODUCTION_TARGET.pin):
        # Deliberately NOT importing `handshake_approval` to name the round:
        # that module imports THIS one, so the reference would be circular. The
        # pin is the fact that matters and it is right here.
        return ForkTarget(
            pin=pin,
            # **THE VERSION IS KNOWN HERE, AND SAYING OTHERWISE PRINTED A FALSE
            # SENTENCE ABOUT OUR OWN PIN.** The default used to be a placeholder,
            # which makes `version_known` False, which makes `expectation` read
            # *"the version string is not predictable for a commit we do not
            # pin"* — about the commit we DO pin, in the preamble of the exact
            # command an operator is told to run. The general rule from the same
            # hour: a sentence false in a small way is how a night gets lost.
            #
            # It is a measured pairing, not a guess: `FORK_EXPECTED_VERSION` and
            # `FORK_PIN` are the pair both projects declared at column 0 in round
            # 14 laps 17, 18 and 19. An explicit `version=` still wins, and the
            # arbitrary-commit branch below keeps its honest "not known".
            version=version or FORK_EXPECTED_VERSION,
            why=(
                f"commit {pin}, supplied on the command line — and this IS the "
                f"approved build ({PRODUCTION_TARGET.pin}), the one a closed round "
                "approved. Rips with this installed report "
                "ripper_handshake_approval: approved"
            ),
            # The approved pin is built as the fork publishes it unless the
            # caller read other options off the manifest (2026-11-25: built
            # without them, the log says `NOT a released build`).
            meson_options=meson_options or PRODUCTION_TARGET.meson_options,
        )
    known = _known_pairing_for(pin)
    return ForkTarget(
        pin=pin,
        # A pin we hold a MEASURED pairing for gets that version; only a genuinely
        # arbitrary commit gets the honest default. See `_known_pairing_for`.
        version=(
            version
            or (known[0] if known else None)
            or "(version not known for an operator-supplied commit)"
        ),
        why=(
            f"commit {pin}, supplied on the command line — NOT the approved build "
            f"({PRODUCTION_TARGET.pin})"
            + (f", but it IS {known[1]}" if known else "")
            + ". Every rip with this installed reports "
            "ripper_handshake_approval: unapproved, which is the correct answer"
        ),
        meson_options=(
            meson_options
            or (
                UNDER_REVIEW_TARGET.meson_options
                if same_commit(pin, UNDER_REVIEW_TARGET.pin)
                else ()
            )
        ),
    )


# --- Where it lives inside the container ------------------------------------

#: Source tree, **relative to the container user's ``$HOME``** — deliberately with
#: no ``$HOME`` in it.
#:
#: **This constant used to be the literal string ``"$HOME/.cache/platterpus/
#: cyanrip-fork"``, with a comment claiming "``$HOME`` is expanded by the shell
#: inside the container, not here". That comment was false, and it cost a release
#: cycle to find out** (real-user log, 2026-08-04, v0.6.4b2).
#:
#: The value was passed as a positional argument into ``sh -c SCRIPT``, where the
#: script did ``src="$1"``. **Parameter expansion does not recurse:** ``$HOME``
#: inside a *variable's value* is never re-expanded, so ``src`` stayed the literal
#: 8 characters ``$HOME/…`` and every path built from it was a RELATIVE path
#: beginning with a directory literally named ``$HOME``. The user's log said so in
#: plain text and nobody had ever read it::
#:
#:     Source dir: ~/$HOME/.cache/platterpus/cyanrip-fork
#:     ninja: Entering directory `$HOME/.cache/platterpus/cyanrip-fork/build'
#:
#: **Why it went unnoticed for so long:** the clone, the configure, the compile and
#: the install *all* used the same wrong string, so they agreed with each other and
#: the build genuinely succeeded — right commit, right version, 31/31 targets. The
#: only casualty was meson's ``vcs_tag``, which could not resolve a git revision
#: from that path and fell back to upstream cyanrip's literal ``release``. So the
#: binary self-identified as ``platterpus-fork-grelease``: a build tag naming no
#: commit, which our verify step correctly refused. Consistently wrong is the
#: hardest kind of wrong to see.
#:
#: The script now expands ``$HOME`` **at the point of use** (``src="$HOME/$1"``),
#: which is what the old comment believed was happening.
FORK_SOURCE_SUBPATH: Final[str] = ".cache/platterpus/cyanrip-fork"

#: The same path as the uninstaller and the "where did the source go" message use
#: it: relative to the host home. Distrobox mounts the host home at the same path
#: inside the container, so these are one directory.
FORK_SOURCE_DIR_HOST: Final[str] = FORK_SOURCE_SUBPATH

#: Human-readable form for logs and UI **only** — never passed to a shell. Written
#: with a tilde rather than ``$HOME`` precisely so it cannot be mistaken for
#: something a shell will expand.
FORK_SOURCE_DIR_DISPLAY: Final[str] = f"~/{FORK_SOURCE_SUBPATH}"


def assert_shell_safe_subpath(subpath: str) -> str:
    """Return ``subpath`` unchanged, or raise if it could not survive a shell.

    **The argv-chokepoint guard for the `$HOME` bug** (CLAUDE.md: *validate every
    output to a dependency, enforced by code at the argv chokepoint — not merely
    stated*). A path handed to the container must be a plain relative path: no
    shell variable, no leading slash, no traversal, no metacharacter.

    ``$`` is the one that actually bit us, and it bit *silently* — the build
    succeeded into a directory named ``$HOME`` and only the build tag came out
    wrong. A path containing ``$`` is never what anyone meant, so it is an error
    rather than something to expand on the caller's behalf.

    Raises :class:`ValueError` with the offending character named, because a guard
    that fails without saying why is the class of message this whole cycle was
    about.
    """
    if not subpath or subpath.strip() != subpath:
        raise ValueError(f"fork source subpath is empty or padded: {subpath!r}")
    if subpath.startswith("/"):
        raise ValueError(
            f"fork source subpath must be relative to $HOME, got absolute: {subpath!r}"
        )
    if ".." in subpath.split("/"):
        raise ValueError(f"fork source subpath escapes its parent: {subpath!r}")
    # `$` first and by name: it is the failure this function exists for.
    if "$" in subpath:
        raise ValueError(
            f"fork source subpath contains '$' ({subpath!r}) — a shell variable in a "
            "path is never expanded when it arrives as an argument, which is the "
            "v0.6.4b2 `$HOME` defect. Pass a plain relative path."
        )
    forbidden = set("`\"'\\;|&<>()*?[]{}!\n\r\t")
    bad = sorted(forbidden.intersection(subpath))
    if bad:
        raise ValueError(
            f"fork source subpath contains shell metacharacter(s) {bad}: {subpath!r}"
        )
    return subpath


#: Install target. ``/usr/local/bin`` precedes ``/usr/bin`` on Fedora's default
#: PATH, so the fork wins over the COPR package for anything inside the
#: container too — not only for the host export.
FORK_INSTALL_PATH: Final[str] = "/usr/local/bin/cyanrip"

# --- Build dependencies -----------------------------------------------------
#
# READ OFF THE FORK'S OWN `src/meson.build` AT THE PIN, not remembered: every
# `dependency('x')` line there appears here as `pkgconfig(x)`, plus the build
# tools. Requesting the pkg-config *virtual provide* rather than a package name
# is the same trick the cd-paranoia step uses — dnf resolves whichever package
# ships it, so this keeps working whether the container has Fedora's
# `ffmpeg-free-devel` or RPM Fusion's `ffmpeg-devel`, which conflict with each
# other and cannot both be named.
FORK_BUILD_PACKAGES: Final[tuple[str, ...]] = (
    # Toolchain
    "git",
    "meson",
    "ninja-build",
    "gcc",
    # ffmpeg libs (src/meson.build: libavcodec/libavformat/libswresample/
    # libavfilter/libavutil)
    "pkgconfig(libavcodec)",
    "pkgconfig(libavformat)",
    "pkgconfig(libswresample)",
    "pkgconfig(libavfilter)",
    "pkgconfig(libavutil)",
    # Disc reading + metadata + network
    "pkgconfig(libcdio)",
    "pkgconfig(libcdio_paranoia)",
    "pkgconfig(libmusicbrainz5)",
    "pkgconfig(libcurl)",
)

# --- The build script -------------------------------------------------------
#
# One `sh -c` because `cd`/`git`/`meson`/`ninja` must share a working tree, and
# the step engine runs one argv per command with no shell state between them.
#
# Every value it needs arrives as a POSITIONAL ARGUMENT ("$1"…), never spliced
# into this string — the same discipline the COPR repo stanza uses, so nothing
# in a URL, a branch name or a path can be re-interpreted by the shell.
#
# `set -eu` so a failed clone cannot fall through to "build whatever is already
# in that directory" — which would install a stale binary while reporting
# success, the exact class of silent-wrong-answer this project keeps hunting.
_BUILD_SCRIPT: Final[str] = """\
set -eu
# $1 is a path RELATIVE TO $HOME, and $HOME is expanded HERE — at the point of
# use, inside the container's own shell. Passing a pre-baked "$HOME/..." string
# does NOT work: parameter expansion does not recurse, so it stayed literal and
# every path became a relative one under a directory named '$HOME'. See
# FORK_SOURCE_SUBPATH for the full post-mortem.
src="$HOME/$1"
url="$2"
branch="$3"
pin="$4"
# $6 — `meson setup` options for THIS pin, or empty. Word-split deliberately
# (the one place in this script that wants splitting), because it is either
# empty or a short list of `-Dkey=value`. Every element was validated against an
# allowlist in Python before it got here: see `_clean_build_options` in
# ripper_manifest.py for why the manifest's build command is PARSED and never
# executed. Empty is the correct value for every commit predating the option —
# round 11 §0 measured that meson fails the WHOLE configure on an unknown -D, so
# a constant flag here would break the downgrade path to our own current pin.
meson_opts="${6-}"
# $7 — the FULL 40-character commit HEAD must be, or empty when this Platterpus
# never recorded one for $4 (a newer manifest release, a commit an operator
# typed). See `full_commit_for` in fork_source.py for why the pin itself stays
# short.
full="${7-}"

# --- Say where we are before doing anything ---------------------------------
# These four lines are the ones that would have ended the v0.6.4b2 hunt in
# seconds. The failure was entirely visible in a path and nobody printed it.
echo "platterpus: HOME=$HOME"
echo "platterpus: cwd=$(pwd)"
echo "platterpus: source tree=$src"
echo "platterpus: requested pin=$pin branch=$branch"
case "$src" in
  /*) : ;;
  *) echo "platterpus: FATAL source tree is not an absolute path: $src" >&2
     exit 1 ;;
esac
case "$src" in
  *'$'*) echo "platterpus: FATAL source tree contains an unexpanded variable:" \\
              "$src — this is the v0.6.4b2 defect" >&2
         exit 1 ;;
esac

mkdir -p "$(dirname "$src")"
if [ -d "$src/.git" ]; then
  echo "platterpus: reusing existing clone, fetching $branch"
  git -C "$src" remote set-url origin "$url"
  git -C "$src" fetch --force origin "$branch"
else
  echo "platterpus: no clone at $src — cloning $branch"
  git clone --branch "$branch" "$url" "$src"
fi
# Detach onto the verified commit — the FULL one when we have it, because a short
# name is resolved as a ref before it is resolved as a commit, so a tag or branch
# spelled like the pin would win. `--force` discards a half-finished previous
# attempt; the tree is a build cache we own, never the user's work.
git -C "$src" checkout --force --detach "${full:-$pin}"
# THE BUILD TAG'S LENGTH MUST NOT DEPEND ON THE CLONE'S SIZE (2026-11-04). The
# fork's meson `vcs_tag` prints `git rev-parse --short HEAD`, and git sizes a
# short hash by how many objects the repository holds: seven characters until
# a clone passes about 16,000 objects, eight after. The fork's repository passed
# that line with `.29`, so a reused clone built a tag ending `-g8d2ca726` where
# the published build, and the pin, end `-g8d2ca72`, and the check
# below refused a correct build (the owner's install of 0.7.120, 2026-11-04).
# Seven, git's own floor, is what the fork publishes; git still lengthens a
# prefix that is ambiguous, and the check below then refuses, which is right.
git -C "$src" config core.abbrev 7

# --- Prove the tree is what we asked for, before building it ----------------
# A build tag names a commit; it does not name what was built (CLAUDE.md rule
# 12). So state the commit we actually landed on, REFUSE unless it is the one we
# asked for, and REFUSE a dirty tree: a dirty tree bakes a tag for a different
# tree, silently. Both refusals happen before anything is built or installed.
head="$(git -C "$src" rev-parse HEAD)"
echo "platterpus: HEAD=$head"
echo "platterpus: HEAD short=$(git -C "$src" rev-parse --short HEAD)"
echo "platterpus: describe=$(git -C "$src" describe --always --dirty 2>&1 || true)"
if [ -n "$full" ]; then
  if [ "$head" != "$full" ]; then
    echo "platterpus: FATAL HEAD is $head but the pin $pin is commit $full" >&2
    echo "platterpus: refusing to build — /usr/local/bin/cyanrip and the host" \\
         "export are UNCHANGED" >&2
    exit 1
  fi
  echo "platterpus: HEAD is exactly the recorded commit $full"
else
  # No full commit recorded for this pin: the weaker check, said as weaker.
  pin_lc="$(printf '%s' "$pin" | tr 'A-F' 'a-f')"
  case "$head" in
    "$pin_lc"*)
      echo "platterpus: HEAD begins with $pin_lc (no full commit is recorded" \\
           "for this pin, so only the prefix is checked)" ;;
    *)
      echo "platterpus: FATAL HEAD is $head, which does not begin with $pin" >&2
      echo "platterpus: refusing to build — /usr/local/bin/cyanrip and the host" \\
           "export are UNCHANGED" >&2
      exit 1 ;;
  esac
fi
# `git status --porcelain` lists changed tracked files and untracked ones that
# are not ignored; `build/` is ignored at every pin we build, so a reused build
# dir is not dirt. An untracked file can still change what compiles (a stray
# header next to the sources), which is why it counts.
if ! dirt="$(git -C "$src" status --porcelain 2>&1)"; then
  echo "platterpus: FATAL could not read the source tree's status:" >&2
  printf '%s\\n' "$dirt" >&2
  echo "platterpus: refusing to build a tree whose state is unknown —" \\
       "/usr/local/bin/cyanrip and the host export are UNCHANGED" >&2
  exit 1
fi
if [ -n "$dirt" ]; then
  echo "platterpus: FATAL the source tree is DIRTY — the build tag would not" \\
       "describe what is built:" >&2
  printf '%s\\n' "$dirt" >&2
  echo "platterpus: refusing to build it. Delete $src and run the install" \\
       "again for a fresh clone; /usr/local/bin/cyanrip and the host export" \\
       "are UNCHANGED" >&2
  exit 1
fi
echo "platterpus: tree is clean"
# meson's vcs_tag resolves the build tag by running git in the source root. If
# THAT cannot work, the tag silently becomes upstream's `release` fallback — the
# v0.6.4b2 symptom — so probe it here, where a failure is attributable.
if git -C "$src" rev-parse --short HEAD >/dev/null 2>&1; then
  echo "platterpus: git is usable in the source root (vcs_tag should resolve)"
else
  echo "platterpus: WARNING git is NOT usable in the source root — meson's" \\
       "vcs_tag will fall back and the build tag will name no commit" >&2
fi

# `--wipe` reconfigures an existing build dir (and fails if there isn't one),
# so branch on it rather than deleting anything.
echo "platterpus: meson options=${meson_opts:-(none)}"
# Unquoted on purpose — see `meson_opts` above. `set -eu` is active, so an empty
# value expands to nothing rather than to an empty argument.
# shellcheck disable=SC2086
if [ -d "$src/build" ]; then
  echo "platterpus: reconfiguring existing build dir"
  meson setup --wipe $meson_opts "$src/build" "$src"
else
  echo "platterpus: configuring a fresh build dir"
  meson setup $meson_opts "$src/build" "$src"
fi
ninja -C "$src/build"

# --- Read the banner off the thing we just built ----------------------------
# The build step's own self-check. Previously the first time anyone learned the
# banner was wrong was three commands later, in the verify step, which reported
# only what it EXPECTED. Reading it here attributes a wrong tag to the build
# that produced it.
built="$src/build/src/cyanrip"
if [ -x "$built" ]; then
  echo "platterpus: built binary=$built"
  _banner=''
  for _f in -V --version; do
    if _out="$("$built" "$_f" 2>/dev/null)"; then
      _banner="$(printf '%s\\n' "$_out" | head -n 1)"
      echo "platterpus: built banner=$_banner"
      break
    fi
  done
else
  echo "platterpus: FATAL ninja reported success but $built is not executable" >&2
  exit 1
fi

# --- REFUSE HERE, BEFORE ANYTHING IS INSTALLED ------------------------------
# $5 is the build tag a correct build of $4 must print. Checking it *here* is
# the whole point: the steps that follow are `sudo install` over
# /usr/local/bin/cyanrip and `distrobox-export` over the host wrapper, and both
# are irreversible. Verifying only after them means a failed check reports the
# problem accurately and still leaves the wrong ripper on the ripping path,
# with no rollback — the guard meant to be the last word running after the
# point of no return.
#
# The post-install verify stays. Two checks are not redundant here: this one
# says "we built the right thing", the later one says "the right thing is what
# landed and got exported". A single check cannot cover both, because install
# and export are exactly where a correct build could still go astray.
if [ -z "$_banner" ]; then
  echo "platterpus: FATAL the binary we just built answered none of: -V --version" >&2
  echo "platterpus: refusing to install it — nothing has been changed" >&2
  exit 1
fi
# The tag must be the WHOLE parenthetical: `*"$5"*` alone also accepted
# `($5-dirty)`, a binary that says itself it was built from a modified tree
# (the claude-code-skills review of 2026-10-26, item 2.2).
case "$_banner" in
  *"($5)"*)
    echo "platterpus: built binary identifies as $5 — safe to install" ;;
  *)
    echo "platterpus: FATAL built binary reports \\"$_banner\\"" >&2
    echo "platterpus: but commit $4 must produce build tag \\"$5\\"" >&2
    case "$_banner" in
      *"($5"[0-9a-f]*)
        echo "platterpus: that is the right commit with a LONGER short hash" \\
             "than the published tag; the source tree's git abbreviates it" \\
             "differently, so the binary's tag would not match the pin" >&2 ;;
      *"($5-dirty)"*)
        echo "platterpus: that is a DIRTY build of the right commit — its own" \\
             "tag says the tree it was built from had changes, so it is not" \\
             "the published build" >&2 ;;
      *-grelease*|*-gunknown*)
        echo "platterpus: that tag names no commit at all — meson's vcs_tag fell" \\
             "back to its literal default, so the binary cannot prove which" \\
             "source built it" >&2 ;;
    esac
    echo "platterpus: refusing to install it — /usr/local/bin/cyanrip and the" \\
         "host export are UNCHANGED, so the previously working ripper is still" \\
         "in place" >&2
    exit 1 ;;
esac
"""

#: Verifies the freshly installed binary is the fork *and* the pinned build,
#: by reading its own banner. Runs as the last command of the step, so a build
#: that produced something unexpected fails the step loudly instead of leaving
#: a mystery binary on the ripping path.
_VERIFY_SCRIPT: Final[str] = (
    "set -eu\n"
    # Which flag prints the version depends on the build: `-V` on 0.9.3.x, `-v`
    # from 0.9.4-rc1 on. Verifying a fork build with `-V` alone made a perfect
    # install report FAILED. The snippet is generated from the same
    # VERSION_FLAGS tuple the Python probes use, so the shell and the Python
    # cannot disagree about which flags exist or in what order to try them.
    + VERSION_BANNER_SNIPPET
    + "\n"
    "printf '%s\\n' \"$banner\"\n"
    'case "$banner" in\n'
    '  *"$2"*) echo "platterpus: installed binary identifies as $2" ; exit 0 ;;\n'
    "esac\n"
    # NAME WHAT WE GOT, NOT ONLY WHAT WE WANTED.
    #
    # This said only "does not identify as the pinned fork build ($2)". The
    # observed banner was printed one line ABOVE on stdout — and
    # `HostSetup._run_commands` keeps only the LAST line for the UI, so the one
    # fact that mattered was discarded at exactly the moment it mattered. The real
    # answer was `platterpus-fork-grelease`: not a wrong commit, a tag naming NO
    # commit, which points at meson's vcs_tag rather than at the checkout. Two
    # sessions were spent guessing at what one string would have settled.
    #
    # `grelease` gets its own sentence, because it has a specific cause and a
    # user should not have to know that to act on it.
    # ORDER MATTERS: `HostSetup._run_commands` shows the UI only the LAST
    # meaningful line, so the line carrying BOTH banners has to be last. The
    # `grelease` explanation goes first — it is context, and the log keeps every
    # line regardless now.
    'case "$banner" in\n'
    "  *-grelease*|*-gunknown*)\n"
    '    echo "note: that build tag names no commit at all (meson vcs_tag fell'
    " back to its literal default), so the binary cannot prove which source it"
    ' was built from" >&2 ;;\n'
    "esac\n"
    'echo "installed cyanrip reports \\"$banner\\" but this Platterpus expects'
    ' build tag \\"$2\\"" >&2\n'
    "exit 1\n"
)


def _enter(container: str, *argv: str) -> list[str]:
    """``distrobox enter <container> -- <argv>``.

    Critical rule #3: the GUI never talks to podman directly, and the ripper is
    only ever reached through the host export. Container *setup* is the one
    place we drive Distrobox, and it goes through this single helper so every
    command in the plan has the same shape.
    """
    return ["distrobox", "enter", container, "--", *argv]


def build_deps_command(container: str) -> list[str]:
    """Install the toolchain and headers the fork's meson build requires."""
    return _enter(container, "sudo", "dnf", "install", "-y", *FORK_BUILD_PACKAGES)


def build_command(container: str, target: ForkTarget | None = None) -> list[str]:
    """Clone-or-fetch, detach onto the pin, configure and compile.

    The four values the script needs are appended as positional arguments.
    ``sh -c SCRIPT NAME ARG1 …`` assigns ``NAME`` to ``$0``, so the first real
    argument must be a throwaway label — ``"build-cyanrip-fork"`` here, which
    also makes the command self-describing in the log.

    ``target`` defaults to :data:`WIZARD_TARGET` — resolved at *call* time, not
    bound as a default argument value, so a caller that overrides it in a test
    cannot be silently answered with the module's own choice. (The fork hit exactly
    this in their gate: a ``directory=HANDSHAKE_DIR`` default bound at definition
    time made a test point at a throwaway record and measure the real one.)
    """
    chosen = target if target is not None else WIZARD_TARGET
    return _enter(
        container,
        "sh",
        "-c",
        _BUILD_SCRIPT,
        "build-cyanrip-fork",
        assert_shell_safe_subpath(FORK_SOURCE_SUBPATH),
        FORK_REPO_URL,
        FORK_BRANCH,
        chosen.pin,
        # $5 — the tag a correct build must print, so the build step can refuse
        # BEFORE `sudo install` and `distrobox-export` make the change
        # irreversible. Passed from `ForkTarget.build_tag` rather than rebuilt
        # in shell from $3 and $4: one object owns the pin-to-tag relationship
        # (that is why ForkTarget exists), and a shell reconstruction would be a
        # second spelling of it, free to drift the first time the tag format
        # changes.
        chosen.build_tag,
        # $6 — `meson setup` options for this pin, space-joined. Empty string for
        # every pin that needs none, which is the default and the safe direction.
        # Joined here rather than in shell so the *only* thing the container sees
        # is a list Python already validated.
        " ".join(chosen.meson_options),
        # $7 — the full commit HEAD must be before anything is built, or "" when
        # none is recorded for this pin (the script then checks the prefix and
        # says it did). Read off the target, like the tag, so it cannot drift.
        chosen.full_commit,
    )


#: Copies the built binary into place, through a shell so ``$HOME`` resolves the
#: SAME WAY the build script resolves it.
#:
#: **This has to go through ``sh -c`` now, and that is the point.** It used to be a
#: bare ``sudo install`` with the path spliced in Python — and it "worked" only
#: because the spliced string was the same wrong literal the build used, so both
#: agreed on a directory named ``$HOME``. Fixing the build alone would have left
#: this one copying from a path that no longer exists. Two expressions of one path
#: is the drift; one expansion rule, applied in both places, is the fix.
_INSTALL_SCRIPT: Final[str] = """\
set -eu
src="$HOME/$1"
built="$src/build/src/cyanrip"
if [ ! -x "$built" ]; then
  echo "platterpus: FATAL nothing to install — $built is missing or not executable" >&2
  echo "platterpus: (the build step is what creates it; did it run?)" >&2
  exit 1
fi
echo "platterpus: installing $built -> $2"
sudo install -Dm0755 "$built" "$2"
echo "platterpus: installed $(ls -l "$2")"
"""


def install_command(container: str) -> list[str]:
    """Copy the built binary over the COPR one, on the container's PATH."""
    return _enter(
        container,
        "sh",
        "-c",
        _INSTALL_SCRIPT,
        "install-cyanrip-fork",
        assert_shell_safe_subpath(FORK_SOURCE_SUBPATH),
        FORK_INSTALL_PATH,
    )


def export_command(container: str) -> list[str]:
    """Re-point the host export at the fork.

    ``distrobox-export --bin`` writes ``~/.local/bin/cyanrip`` regardless of
    which in-container path it wraps, so exporting the fork *after* the generic
    export step is what makes the fork the binary Platterpus actually runs.
    """
    return _enter(container, "distrobox-export", "--bin", FORK_INSTALL_PATH)


def verify_command(container: str, target: ForkTarget | None = None) -> list[str]:
    """Assert the installed binary prints the built target's build tag.

    Reads the tag off the **same** :class:`ForkTarget` the build used. Previously
    this named ``FORK_EXPECTED_BUILD_TAG`` while the build named ``FORK_PIN``; with
    one installable build those always agreed, and with two they would not have —
    the verify would have demanded the production tag from a test-pin build and
    failed a correct install.
    """
    chosen = target if target is not None else WIZARD_TARGET
    return _enter(
        container,
        "sh",
        "-c",
        _VERIFY_SCRIPT,
        "verify-cyanrip-fork",
        FORK_INSTALL_PATH,
        chosen.build_tag,
    )


def fork_build_commands(
    container: str, target: ForkTarget | None = None
) -> list[list[str]]:
    """The whole step, in order: deps → build → install → export → verify.

    Verify is deliberately last rather than first: the point is to check what we
    just installed, and a check that runs before the install can only ever
    confirm the previous state.

    One ``target`` is resolved here and passed to *both* the build and the verify,
    so the two cannot be given different builds by a caller that overrides only one.
    """
    chosen = target if target is not None else WIZARD_TARGET
    return [
        build_deps_command(container),
        build_command(container, chosen),
        install_command(container),
        export_command(container),
        verify_command(container, chosen),
    ]


@dataclass(frozen=True)
class RipperChoice:
    """One installable cyanrip build, as an operator would choose it.

    Carries the **build tag** (`platterpus-fork-g<sha>`) because that is the
    string the binary itself prints and the only thing that proves, after the
    fact, which source produced it. A menu that offered "the newest beta"
    without naming the tag would be asking someone to pick a build they cannot
    later identify in a log — which is the confusion that cost this project a
    rig session's evidence when a rip turned out to be on `g2ce8993` while the
    round under review was `ddf7ac3`.
    """

    #: Short commit SHA to build.
    pin: str
    #: What this build is *for*, in one word: "approved", "test-pin", "custom".
    kind: str
    #: Human-readable reason, straight from the underlying :class:`ForkTarget`.
    why: str
    #: The banner parenthetical a correct build must print.
    build_tag: str
    #: True when a closed handshake round has approved this exact build.
    is_approved: bool

    @property
    def label(self) -> str:
        """One line for a menu, naming the tag rather than only the role.

        The role is said in the glossary's words (TASKS R261), never the
        program's ``kind`` key: a reader saw ``under-review: a815ed3``.
        """
        mark = "✓" if self.is_approved else "⚠"
        role = _CHOICE_NAMES.get(self.kind, self.kind)
        return f"{mark} {role}: {self.pin} ({self.build_tag})"

    @property
    def plain(self) -> str:
        """The build's one plain first sentence; :attr:`why` is its Details."""
        return plain_build_sentence(self.kind)


#: Each :attr:`RipperChoice.kind` as a reader is told it
#: (`docs/ux-design-principles.md` → *Terms both projects use*).
_CHOICE_NAMES: Final[dict[str, str]] = {
    "approved": "Approved build",
    "under-review": "Build under test",
    "test-pin": "Trial build",
}


#: ONE PLAIN FIRST SENTENCE PER KIND OF BUILD (TASKS R306, gap G34; the owner's
#: word of 2026-12-09, *"Do recommended"*, option a). *Change cyanrip build…* and
#: About described a build in the handshake's record: "both projects approved it
#: in handshake round 44 … Over +platterpus.35 it asks the drive …". That record
#: stays, under a *Details* line; this is what a person reads first. Each says
#: what the build is FOR, in the glossary's words, with no round or release in it.
_CHOICE_PLAIN: Final[dict[str, str]] = {
    "approved": "The build this Platterpus installs; tested with it on real drives.",
    "under-review": (
        "The build being tested with this Platterpus now, before it is approved; "
        "the Full acceptance run needs it."
    ),
    "test-pin": "A trial build for a test session; not approved yet.",
}


def plain_build_sentence(kind: str) -> str:
    """The one plain first sentence for a build of ``kind`` (TASKS R306).

    An unknown kind gets a sentence that claims nothing, never another kind's.
    """
    return _CHOICE_PLAIN.get(kind, "A cyanrip build this Platterpus can install.")


def ripper_choices() -> list[RipperChoice]:
    """The cyanrip builds this Platterpus knows how to install, best first.

    **Ordering is by trust, not by date**, and that is deliberate. For the app
    itself "newest" is the right default because a newer release is a better
    release. For the *ripper* it is not: the build a closed handshake round
    approved is the one whose output both projects have verified, and a newer
    test pin is by definition less checked, not more. So the approved build
    leads, then the build an open round is reviewing, then the round's test pin
    (only while the rig is told to install one), each labelled with what it is.

    **It does not read the fork's published releases.** That is the update
    check's job (it reads their `release-manifest.json`; *Change cyanrip build…*
    lists both, TASKS R262).
    Every entry below is one we can state from our own constants, so this menu
    cannot list a build that may not exist. (Its GUI caller is
    `ui/ripper_picker.py`, *Change cyanrip build…*.)

    A commit typed by hand still reaches the installer through
    :func:`target_for_commit`; this is the menu, not the only door.
    """
    seen: set[str] = set()
    out: list[RipperChoice] = []
    for target, kind in (
        (PRODUCTION_TARGET, "approved"),
        # **THE BUILD AN OPEN ROUND IS REVIEWING, added 2026-08-26.** Without it
        # this menu offered nothing that could satisfy `fullacceptance.txt`'s
        # `expect-ripper-under-test`, which keys on `PIN_UNDER_REVIEW` — so an
        # operator who followed the app's own menu would have had an unattended
        # acceptance run die on its first ripper assertion, hours from anyone
        # noticing, with a disc already in the drive. Two surfaces answering
        # "which build should be installed" with different keys, which is the
        # shape `CLAUDE.md` names; the relation is now asserted by a test.
        #
        # It is a THIRD entry rather than a re-pointing of `TEST_TARGET`, and
        # that distinction was paid for: aliasing `FORK_TEST_PIN` to
        # `PIN_UNDER_REVIEW` was tried first and reverted, because round 14's pin
        # is a published release while a test pin is by definition not one — the
        # merge made the approval text say *"a test pin is not a release"* about a
        # release, and dropped the guard that stops a rig being upgraded off the
        # reviewed pin mid-round. See the note on `FORK_TEST_PIN`.
        (UNDER_REVIEW_TARGET, "under-review"),
        (TEST_TARGET, "test-pin"),
    ):
        if target.pin in seen:
            # The two constants coincide whenever a round has just closed and the
            # test pin has been promoted. Showing one build twice under two names
            # would read as two options.
            continue
        if kind == "test-pin" and not rig_installs_the_test_pin():
            # **A TEST PIN IS A ROUND'S NOMINATION, NOT A STANDING MENU ITEM.**
            # `rig_installs_the_test_pin` learned this at round 24 — `FORK_TEST_PIN`
            # still held round 21's `3952c03`, so comparing pins alone pointed the
            # rig at a build two rounds retired — and was fixed THERE, while this
            # menu kept listing that build on every round since. The maintainer
            # saw it in the picker at round 26, which names no test pin at all:
            # *"this is still showing an older test pin, should that be there?"*
            # It should not. Same predicate, so the menu and the rig cannot
            # disagree about whether a test pin exists (`docs/testing.md` §5.o).
            # A retired build is still installable by commit, through
            # `target_for_commit`; it just is not offered as a choice.
            continue
        seen.add(target.pin)
        out.append(
            RipperChoice(
                pin=target.pin,
                kind=kind,
                why=target.why,
                build_tag=target.build_tag,
                is_approved=same_commit(target.pin, PRODUCTION_TARGET.pin),
            )
        )
    return out
