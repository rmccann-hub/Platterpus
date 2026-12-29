"""What the cyanrip handshake has *affirmatively* approved, and how a rip checks it.

**Why this module exists (maintainer directive, 2026-08-04).** *"Both of you should
not make a new release until you are both happy with the handshake files, and proper
testing is needed… This needs to be an affirmative handshake and include what
versions you both are and what to use, and verify at the time of rip as well so we
can confirm."*

Three obligations follow, and each was previously enforced somewhere other than
where it mattered:

1. **Affirmative, and bilateral.** A round closes only when **both** sides declare
   ``GO``. Silence is not consent and neither is one side's GO — the gate used to
   read our verdict alone, which meant their `HOLD` could not block our release.
   Enforced in ``scripts/handshake.py``; the *approved pair* it produces is
   recorded here.
2. **Both versions named, not just theirs.** A record saying *"pin `2f950c8`"* does
   not say which Platterpus that pin was approved *for*. Two artifacts from the
   same ripper and different app versions are not interchangeable evidence, and
   the pair is what a support question is actually about.
3. **Checked at rip time, not only in CI.** A release gate runs once, on a machine
   that never rips a disc. The user's rig is where an unapproved binary would
   actually be used, and until now nothing there compared the installed build
   against what the handshake approved: `ripper_identity` answers *"fork, stock, or
   undetermined"*, which is a different question from *"the build we verified"*.

**Tri-state, never a bare negative** (Code conventions: *say which build produced
an artifact*). An unrecognised or absent build tag reports ``not_determined``. A
build tag we do not recognise is not evidence of an unapproved build — it is
absence of evidence, and the two must not render the same way.

This module is **pure**: no subprocess, no I/O, no Qt. It takes a banner string
and returns a verdict, so the rip path, the report, the EAC-style log and the
preflight can all reach the same answer without three implementations of it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from platterpus import __version__, handshake_note
from platterpus.deps import fork_source
from platterpus.setup_runs import HOW_LONG

#: The Platterpus version the currently-pinned ripper was approved **for**.
#:
#: Not ``__version__``: this names the release that carried the verification, and
#: it stays put while the app version moves on. When they differ, a rip is running
#: an approved *ripper* under an app the round never saw — worth saying, not worth
#: refusing, because our own changes are ours to make between rounds.
#:
#: **Derived from the record, and now gated against it.** Read off the
#: ``HANDSHAKE-APP-VERSION`` of the newest **closed** round's verification file that
#: names :data:`~platterpus.deps.fork_source.FORK_PIN` — today round 29's
#: ``docs/handshake/inbound/round-29-lap-03.md``, which declares ``platterpus
#: 0.6.63`` against pin ``51cc789``. First, round 7 lap 41: 0.6.5 on ``ddf7ac3``.
#: **Moved to `platterpus/0.6.28` when round 14 closed** — its verification,
#: `docs/handshake/outbound/round-14-lap-18.md`, declares that against pin
#: `d9c058c`, and it is the first close whose evidence is a whole-disc secure
#: re-read on real hardware rather than a suite result.
#: **Moved to `platterpus/0.6.37` when round 15 closed (2026-09-06)**, read off
#: `HANDSHAKE-APP-VERSION` in our lap 13 — the newest closed round's verification
#: naming pin `978f9b0`. The approval is for a *pair*, so this is not cosmetic:
#: 0.6.37 is the app version that produced the eight-rip acceptance bundle the
#: close rests on, and stamping 0.6.28 beside pin `978f9b0` would name a pairing
#: no evidence covers.
#: **Moved to `platterpus/0.6.46` when round 17 closed (2026-09-12)**, read off
#: `HANDSHAKE-APP-VERSION` in our lap 2 and our verification
#: `docs/handshake/verified/round-17-lap-04.md`, both of which name pin `fe4d2c4`.
#: **It stays `0.6.46` even though the release carrying it is `0.6.47`**, and the
#: distinction is the whole point of this constant: round 17 approved the *pair*
#: (`fe4d2c4`, Platterpus `0.6.46`), and `0.6.47` is the commit that rolls the pin —
#: our own change, made between rounds, which the docstring above already says is
#: ours to make. Writing `0.6.47` here would credit the round with approving a
#: pairing it never saw.
#: **Moved to `platterpus/0.6.47` when round 18 closed (2026-09-13)** — because the
#: RECORD moved, not because the awkwardness above went away. Round 18 shipped no
#: build and moved no pin; what it did was close `GO`/`GO` with both sides declaring
#: the pair (`fe4d2c4`, `0.6.47`), and their closing lap's `HANDSHAKE-PEER-VERSION`
#: is the attestation this value is read from. **The consequence: the 2026-09-12
#: full-green hardware run stops being evidence about the pin alone and becomes
#: evidence about the approved pair** — so the guard written one day earlier to
#: forbid exactly that sentence (`tests/test_no_stale_version_claims.py`) stands down
#: of its own accord once this equals ``__version__``. Written for the window, not
#: against the claim.
#: **Moved to `platterpus/0.6.49` when round 20 closed (2026-09-16)** — because
#: the RECORD moved, which is the only thing that ever moves it. Round 20 shipped
#: no build and moved no pin; it closed `GO`/`GO` with both sides declaring the
#: pair (`fe4d2c4`, `0.6.49`), and their lap 3's `HANDSHAKE-PEER-VERSION:
#: platterpus/0.6.49` is the attestation this value is read from.
#: **The fork argued the other side of this one round earlier and was right then
#: too.** Our round-20 lap 2 raised the `0.6.47`-while-`0.6.49`-ships gap as a
#: NEXT-ROUND item; their §2.3 refused it, because the field names *the pairing
#: the record approves*, not the newest that exists — rolling it forward on a
#: release that changed no seam surface would convert a claim about REVIEW into a
#: claim about CURRENCY, and those come apart exactly when a release does change
#: something. Nothing about that reasoning changed; what changed is that a round
#: closed on the new pair, so the review now covers it.
#: **Moved to `0.6.50` when round 21 closed `GO`/`GO` (2026-09-18).** Read, as this
#: comment's own rule says, from the PEER's closing lap — their round-21 lap 5
#: declares `HANDSHAKE-APP-VERSION: platterpus 0.6.50`, filed here byte-exact at
#: sha256 `9c69fce540f8e751…`. **And round 21 is the first move of this constant
#: backed by hardware on the round's own subject**: rounds 18, 19 and 20 re-approved
#: `fe4d2c4` on evidence that predated them, where round 21 ran a whole-disc rip on
#: the agreed test pin and read both of its breaking log changes off the artifact.
#: The pin is unchanged and **the test pin `3952c03` does NOT become a release** —
#: the fork's §6a, stated in their closing lap, recorded here because a constant
#: that moves on a close is exactly where a close could be misread as a promotion.
#: **Round 22 moves it to 0.6.51**, read from the peer's closing lap as the rule
#: above requires: their round-22 lap 3 declares
#: `HANDSHAKE-APP-VERSION: platterpus 0.6.51`, filed byte-exact at sha256
#: `9931dc3c00f246ee…`. Round 22 approved a *new* pin (`fe4d2c4` -> `2cce60d`), so
#: unlike rounds 18-20 this is a genuine move of the subject rather than a
#: re-approval, and unlike round 21 the evidence is a parse measurement rather than
#: a disc: their §0.3 per-track rename applied to the real `3952c03` log takes our
#: track count from 14 to 0. Both sides recorded that the rename is still untested
#: on real output, because no build emits it yet.
#: **Round 23 moves it to 0.6.52**, read from the peer's closing lap as the rule
#: above requires: their round-23 lap 3 declares
#: `HANDSHAKE-PEER-VERSION: platterpus 0.6.52`, filed byte-exact at sha256
#: `7e8d5a5b78ba9170…`, 19,731 bytes, read at `cyanrip@e5008c9`. **The pin does
#: NOT move** — round 23 reviewed `2cce60d` a second time for a different
#: property, its behaviour on a drive, which no filed rig session had covered.
#: Reviewing one commit twice for two properties is not a stalled pin, and this
#: is the first time this constant moves while `FORK_PIN` stands still.
#: The evidence is the 2026-09-22 acceptance session on 0.6.52 + `2cce60d`.
#: **Our own ledger grades that session `partial`** — three of eight rips had
#: their post-rip checks dropped and nothing graded them — and that is a
#: statement about our acceptance script, not about the pin. Round 23's close
#: condition was never "zero failures"; it was that every non-pass be
#: dispositioned, and it was.
#: **Round 24 moves it to 0.6.53**, read from the peer's round-24 lap as the rule
#: above requires: their lap 1 declares `HANDSHAKE-APP-VERSION: platterpus 0.6.53`
#: (and `HANDSHAKE-PEER-VERSION` the same), filed byte-exact at sha256
#: `78313e10…`, 18,746 bytes, read at `cyanrip@ace22cf`. **Their lap 1 is the
#: peer's lap of record for this close, not a later one**: under protocol v5 our
#: gate closes round 24 on OUR lap 2, because §5b resolves their `none` peer source
#: to our newer held lap, so there is no peer "closing lap" after ours to read. A
#: new pin (`2cce60d` -> `3e01bb3`, `+platterpus.14`), approved on the fork's golden
#: reference rather than on hardware — the change is log text, as their §0.1 says.
#: **Round 25 leaves it at 0.6.53**, read from their closing lap as the rule
#: requires: round 25 lap 5 declares `HANDSHAKE-APP-VERSION: platterpus 0.6.53`
#: (sha256 `bca120c0…`, 9,137 bytes, `cyanrip@714f0a5`). A round that reviewed
#: shared TEXT and declared the pin unchanged approves the same pair again.
#: **Round 26 moves it to 0.6.55**, read from the peer's closing lap as the rule
#: requires: round 26 lap 4 declares `HANDSHAKE-APP-VERSION: platterpus 0.6.55`
#: (sha256 `7a56b1d2…`, 12,904 bytes, `cyanrip@9764970`), the release the real test
#: ran on. A new pin (`3e01bb3` -> `df91ae7`, `+platterpus.15`), and the first pin
#: this record approves on the round's own hardware evidence.
#: **Round 27 moves it to 0.6.60**, read from the peer's closing lap as the rule
#: requires: round 27 lap 4 declares `HANDSHAKE-APP-VERSION: platterpus 0.6.60`
#: (sha256 `90b7f401…`, 14,585 bytes, `cyanrip@e9d3868`), the release the quick run
#: ran on. A new pin (`df91ae7` -> `221a1df`, `+platterpus.16`).
#: **Round 28 moves it to 0.6.61**, read from the peer's closing lap as the rule
#: requires: round 28 lap 8 declares `HANDSHAKE-APP-VERSION: platterpus 0.6.61`
#: (sha256 `547872a5…`, 12,348 bytes, `cyanrip@59f1d6a`), the release the Full acceptance run
#: ran on. A new pin (`221a1df` -> `e0471f4`, `+platterpus.17`).
#: **Round 29 moves it to 0.6.63**, read from the peer's closing lap as the rule
#: requires: round 29 lap 3 declares `HANDSHAKE-APP-VERSION: platterpus 0.6.63`
#: (sha256 `9c24b579…`, 22,260 bytes, `cyanrip@b89cbce4`), the release the Full acceptance run
#: ran on. A new pin (`e0471f4` -> `51cc789`, `+platterpus.18`).
#: **Round 30 moves it to 0.6.66b1**, read from the peer's closing lap as the rule
#: requires: round 30 lap 17 declares `HANDSHAKE-APP-VERSION: platterpus 0.6.66b1`
#: (sha256 `5d67c114…`, 17,185 bytes, `cyanrip@f422ed9`) beside
#: `HANDSHAKE-RIPPER-VERSION: cyanrip 0.9.4-rc2+platterpus.19`, the pair its wire header
#: declares. A new pin (`51cc789` -> `174a134`, `+platterpus.19`, round 30's declared
#: pin). The closing run itself ran 0.6.66b1 with `.20`; `.19`'s own Full acceptance run was on
#: 0.6.65, and 0.6.66b1 still carries both flags `.19` needs.
#: **Round 31 moves it to 0.6.66**, read from the peer's closing lap as the rule
#: requires: round 31 lap 4 declares `HANDSHAKE-APP-VERSION: platterpus 0.6.66`
#: (sha256 `26384bfd…`, 19,785 bytes, `cyanrip@d6be7b7`) beside
#: `HANDSHAKE-RIPPER-VERSION: cyanrip 0.9.4-rc2+platterpus.21`, the pair round 31
#: reviewed and its Full acceptance run tested (2026-10-07, 425 pass, none failed, E2 the one
#: step the drive cannot reach). A new pin (`174a134` -> `ca3f3ea`, `+platterpus.21`).
#: **Round 32 moves it to 0.7.104**, read from the peer's closing lap as the rule
#: requires: round 32 lap 9 declares `HANDSHAKE-APP-VERSION: platterpus 0.7.104`
#: (sha256 `2ba92839…`, 12,868 bytes, `cyanrip@aa45b97`) beside
#: `HANDSHAKE-RIPPER-VERSION: cyanrip 0.9.4-rc2+platterpus.22`, the pair round 32
#: reviewed and its Full acceptance run tested (2026-10-13, 424 pass, none failed, E2 the one
#: step the drive cannot reach). A new pin (`ca3f3ea` -> `200530e`, `+platterpus.22`).
#: **Round 33 moves it to 0.7.105**, read from the peer's closing lap as the rule
#: requires: round 33 lap 7 declares `HANDSHAKE-APP-VERSION: platterpus 0.7.105`
#: (sha256 `51ca0a6d…`, 21,918 bytes, `cyanrip@9aee54a`) beside
#: `HANDSHAKE-RIPPER-VERSION: cyanrip 0.9.4-rc2+platterpus.22`, the pair round 33
#: reviewed and its Full acceptance run tested (2026-10-14, 425 pass, none failed, one step
#: blocked by the Cover Art Archive's HTTP 500, E2 unreachable on this drive). The
#: pin does not move (`200530e`, `+platterpus.22`): round 33 was HR-2's round.
#: **Round 34 moves it to 0.7.106**, read from the peer's closing lap: round 34 lap 3
#: declares `HANDSHAKE-APP-VERSION: platterpus 0.7.106` (sha256 `776e8bbe…`, 36,007
#: bytes, `cyanrip@68f56fa`) beside `HANDSHAKE-RIPPER-VERSION: cyanrip
#: 0.9.4-rc3+platterpus.23`, the pair round 34 reviewed and its Full acceptance run tested
#: (2026-10-16, 426 pass, none failed, E2 unreachable on this drive). A new pin
#: (`200530e` -> `891c79e`, `+platterpus.23`).
#: **Round 35 moves it to 0.7.110**, read from the peer's closing lap: round 35 lap
#: 17 declares `HANDSHAKE-APP-VERSION: platterpus 0.7.110` (sha256 `f5aa05dd…`,
#: 24,252 bytes, `cyanrip@8885ed23`) beside `HANDSHAKE-RIPPER-VERSION: cyanrip
#: 0.9.4-rc3+platterpus.25`, the pair round 35 reviewed and its Full acceptance run tested
#: (2026-10-20, 434 pass, one failure of the script's own). A new pin (`891c79e` ->
#: `5f1d036`, `+platterpus.25`).
#: **Rounds 36 to 38 moved it to 0.7.114, 0.7.117 and 0.7.121**, each read from the
#: peer's closing lap (round 36 lap 18, round 37 lap 7, round 38 lap 18) beside
#: `.27`, `.28` and `.30`, the pairs those rounds' Full acceptance runs tested; new pins
#: `5aeefc4`, `3f288fb` and `5cc1c6b`. The laps carry each one's sha256 and size.
#: **Round 39 moves it to 0.7.123**, read from the peer's closing lap: round 39 lap
#: 7 declares `HANDSHAKE-APP-VERSION: platterpus 0.7.123` (17,684 bytes,
#: `cyanrip@2a49776a`) beside `cyanrip 0.9.4-rc3+platterpus.31`, the pair round
#: 39 reviewed. Its five-rip run ran through 0.7.122; 0.7.123 is the app version
#: both closing laps name. A new pin (`5cc1c6b` -> `e531a33`, `+platterpus.31`).
#: **Round 40 moves it to 0.7.125**, read from both closing laps: round 40 lap 3
#: declares `HANDSHAKE-APP-VERSION: platterpus 0.7.125` (19,489 bytes,
#: `cyanrip@b1cdec95`) beside `cyanrip 0.9.4-rc3+platterpus.32`, the pair round 40
#: reviewed and the owner's Full acceptance run of 2026-11-14 tested. A new pin (`e531a33` ->
#: `edb73dd`, `+platterpus.32`).
#: **Round 41 moves it to 0.7.127**, read from both closing laps: round 41 lap 5
#: declares `HANDSHAKE-APP-VERSION: platterpus 0.7.127` (21,516 bytes,
#: `cyanrip@8b33a6c1`) beside `cyanrip 0.9.4-rc3+platterpus.34`, the pair round 41
#: reviewed and the owner's Full acceptance run of 2026-11-17 tested. A new pin (`edb73dd` ->
#: `fb28088`, `+platterpus.34`).
#: **Round 42 moves it to 0.7.129**, read from both closing laps: round 42 lap 5
#: declares `HANDSHAKE-APP-VERSION: platterpus 0.7.129` (14,909 bytes,
#: `cyanrip@a06c8de`) beside `cyanrip 0.9.4-rc3+platterpus.35`, the pair round 42
#: reviewed and the owner's two Full acceptance runs of 2026-11-23 and 24 tested. A new pin
#: (`fb28088` -> `1280aa4`, `+platterpus.35`).
#: **Round 43 moves it to 0.7.131**, read from both closing laps: round 43 lap 7
#: declares `HANDSHAKE-PEER-VERSION: platterpus 0.7.131` (12,931 bytes,
#: `cyanrip@17f19f5`). The owner's runs ran through 0.7.130, as round 39's did
#: through the release before; 0.7.131 is the version both closing laps name. No
#: new pin: round 43 reviewed `.35` (`1280aa4`) again.
#: **Round 44 moves it to 0.7.133**, read from both closing laps: round 44 lap 9
#: declares `HANDSHAKE-PEER-VERSION: platterpus 0.7.133` (17,734 bytes,
#: `cyanrip@f36fe52`) beside `.37`, the pair its runs tested. A new pin (`1280aa4`
#: -> `a815ed3`, `+platterpus.37`).
#: **Round 45 moves it to 0.7.136**, read from both closing laps: round 45 lap 11
#: declares `HANDSHAKE-PEER-VERSION: platterpus 0.7.136` (26,417 bytes,
#: `cyanrip@31a1bb22`) beside `.38`, the pair the rerun tested. A new pin
#: (`a815ed3` -> `6366c07`, `+platterpus.38`).
#: **Round 46 moves it to 0.7.138**, read from both closing laps: round 46 lap 13
#: declares `HANDSHAKE-PEER-VERSION: platterpus 0.7.138` (23,978 bytes,
#: `cyanrip@794f06fe`) beside `.39`, the pair the Full acceptance run tested. A new
#: pin (`6366c07` -> `b01dfff`, `+platterpus.39`).
#: **Round 47 moves it to 0.7.141**, read from both closing laps: round 47 lap 5
#: declares `HANDSHAKE-PEER-VERSION: platterpus 0.7.141` (30,289 bytes,
#: `cyanrip@a73b1626`) beside `.40`, the pair the Full acceptance run tested. A new
#: pin (`b01dfff` -> `9559c6f`, `+platterpus.40`).
#: **Round 48 moves it to 0.7.143**, read from both closing laps: round 48 lap 9
#: declares `HANDSHAKE-PEER-VERSION: platterpus 0.7.143` (31,962 bytes,
#: `cyanrip@2c42315f`) beside `.41`, the pair the runs were made with. A new
#: pin (`9559c6f` -> `178ed48`, `+platterpus.41`).
APPROVED_FOR_PLATTERPUS_VERSION: Final[str] = "0.7.143"

#: The handshake round whose **bilateral** GO approved the current pin.
#:
#: **This pair went stale for two releases and nothing caught it** (found
#: 2026-08-07). When round 7 closed, ``FORK_PIN`` moved to the round-7 release and a
#: test derived from the handshake record confirmed it — but these two constants sat
#: beside it untouched since v0.6.4b4, so v0.6.4 and v0.6.5 both stamped *"handshake
#: round 6 approved, for Platterpus 0.6.3"* into every rip report and every EAC-
#: compatible log, about a pin round **7** approved. Round 6 approved ``2f950c8``, a
#: different commit entirely.
#:
#: The reason it survived is the one `CLAUDE.md` names: **a list checked against
#: itself is consistent, not verified.** Both tests that touched these values
#: asserted ``str(APPROVED_BY_ROUND) in approval.detail`` — that the constant we
#: printed is the constant we hold. That is true for every possible value, including
#: a wrong one. Nothing compared either constant to the *record*, even though the
#: constant one line away in ``fork_source`` had exactly such a check and it was that
#: check which moved the pin correctly.
#:
#: ``tests/test_fork_source.py::test_the_approval_round_and_app_version_match_the_record``
#: now derives both from ``docs/handshake/`` the same way the pin is derived, so the
#: three values move together or the suite fails.
#: **Moved 7 -> 8 on 2026-08-17, when round 8 finally closed.** Round 8's GO was
#: bilateral five days earlier; what was missing was our side's ability to
#: *transcribe* their lap 17 from the file, which had not reached us. Filing
#: `round-08-lap-18.md` moved the newest CLOSED round, and this constant with it.
#: The test below caught it in the same run -- which is the whole point of
#: deriving it from the record: closing a round has a product consequence, and
#: nothing else in the codebase would have noticed the attribution going stale.
#: **Moved 14 -> 15 on 2026-09-06, when round 15 closed GO/GO on `978f9b0`.**
#: Their lap 14 is the closing lap. The gate caught this in the same run as the
#: pin roll, which is the mechanism working: a close has a product consequence —
#: every rip report and EAC-compatible log credits a round for approving the
#: binary that made it — and this is the constant that would otherwise have gone
#: on naming round 14 for a pin round 15 approved. That is precisely the v0.6.4
#: defect recorded above, and the derivation is why it cannot recur silently.
#: **Moved 15 -> 17 on 2026-09-12, skipping 16, and the skip is correct rather than
#: an omission.** Round 16 closed GO/GO on `a9aedf0` and the fork never published
#: it, so the pin could not roll and this constant could not follow — an approval
#: that names a round for a build nobody installed would be the same wrong pairing
#: it exists to prevent. Round 17 approved `fe4d2c4` and their lap 3 §5 step 2
#: published it to both channels, so the round, the pin and the installable artifact
#: are one object again for the first time since round 14.
#:
#: **The window between their publish and this line was a live defect**, not a
#: formality: `approve_ripper` reads these constants while the in-app update offer
#: reads *their* manifest, so for that window the offer installed `fe4d2c4` and
#: every report, log and EAC export stamped it `unapproved`.
#: **Moved 17 -> 18 on 2026-09-13, when round 18 closed GO/GO on the same
#: `fe4d2c4`.** A round that moves no pin still moves this constant, because what it
#: names is *which bilateral GO the pin rests on* — and re-approving the same binary
#: against a newer app version is a stronger claim than round 17 made, not a repeat.
#: Had round 18 instead been a HOLD, the pin would have stayed and this would have
#: stayed at 17: the two disagreeing about one binary is a real state, not a slip.
#: **Moved 18 -> 19 on 2026-09-14, when round 19 closed GO/GO on the same
#: `fe4d2c4` and the same Platterpus `0.6.47`.** Third consecutive round to
#: re-approve one binary, and the reason it is still not a repeat: round 19 is the
#: first whose approval rests on a provider contract **regenerated from the pin
#: itself** — `round-19-lap-03-provider-contract-g7b2fda6.md`, from which our
#: fatal-message inventory rebuilds byte-identically (120 P5 + 7 P5a). Rounds 17
#: and 18 approved this build against a flag table three rounds old. Same pin,
#: better evidence.
#: **Moved 20 -> 21 on 2026-09-18, when round 21 closed `GO`/`GO` on the same
#: `fe4d2c4`.** Fourth consecutive round to re-approve one binary, and the reason it
#: is not a repeat is the strongest of the four: round 21 is the first whose
#: approval rests on **hardware run against the round's own subject** — a whole-disc
#: `fast_verified` rip on the test pin `3952c03`, `Ripping errors: 0`, 14 of 14
#: tracks, with both of the round's breaking log changes read off the artifact
#: rather than off a fixture. Rounds 18-20 re-approved this build on evidence that
#: predated them.
#: **And the first attempt at that evidence was VOID**, which belongs in this
#: comment rather than only in the lap: a full acceptance session reported 247 of
#: 247 green on the RELEASE pin while the round's condition was about the TEST pin,
#: and the guard that exists for exactly that passed, because round 16 had widened
#: it on the measured grounds that the two pins were then the same program. Round 21
#: is the first round where that was false. A constant that names *which bilateral
#: GO the pin rests on* is the right place to record that the GO nearly rested on a
#: session about a different binary.
#: **23 on 2026-09-22**, closed `GO`/`GO` at four laps. It approves the SAME pin
#: round 22 did, for a property round 22 did not examine: round 22 reviewed
#: `2cce60d`'s contract, round 23 reviewed its behaviour on a drive. So a rip
#: report now credits 23, and the distinction matters — the hardware claim rests
#: on this round and not on the earlier one.
#: **24 on 2026-09-23**, closed on our gate at two laps — their lap 1 `GO`, our lap 2
#: `GO` — the first round closed under protocol v5, and the first in which our gate
#: and theirs close on DIFFERENT laps (theirs needs their lap 3; see
#: `fork_source.FORK_PIN`). It approves a NEW pin, `3e01bb3`.
#: **25 on 2026-09-23**, closed `GO`/`GO` at five laps — the first round under
#: protocol v6's text in both trees. It declared `HANDSHAKE-PIN: 3e01bb3` in every
#: lap and reviewed shared documents, not a build, so it re-approves the pin round
#: 24 approved, the way round 23 re-approved `2cce60d`. The hardware claim for
#: `3e01bb3` still rests on nothing: round 24 approved it on the fork's golden
#: reference, and no rig session has run it.
#: **26 on 2026-09-24**, closed on our gate at five laps — their lap 4 `GO` from the
#: real test, our lap 5 `GO` from our reading of the same bundle. It approves a NEW
#: pin, `df91ae7`, and unlike 24 and 25 it rests on a drive: the acceptance run on
#: 0.6.55 with `df91ae7` installed (`docs/handshake/artifactsround26/`).
#: **27 on 2026-09-26**, closed on our gate at five laps — their lap 4 `GO`, our lap 5
#: `GO`, both from the quick run on 0.6.60 with `221a1df` installed
#: (`docs/handshake/artifactsround27/`), which stands in for the Full acceptance run by the
#: operator's override of R1. It approves a NEW pin, `221a1df`, on a drive, but a
#: quick run declined the sections that reach both of `.16`'s changes: the approval
#: rests on the build ripping correctly, not on those changes having been exercised.
#: **28 on 2026-09-28**, closed on our gate at nine laps — their lap 8 `GO`, our lap 9
#: `GO`, both from the Full acceptance run on 0.6.61 with `e0471f4` installed
#: (`docs/handshake/artifactsround28/`), 320 of 320 steps. It approves a NEW pin,
#: `e0471f4`, on a drive and on a Full acceptance run. Our reading found two archival defects
#: in 0.6.61, not in the pin, both fixed for 0.6.63 (our lap 9 S8 to S15).
#: **29 on 2026-09-29**, closed on our gate at four laps — their lap 3 `GO`, our lap 4
#: `GO`, both from the Full acceptance run on 0.6.63 with `51cc789` installed
#: (`docs/handshake/artifactsround29/`), 320 of 323 steps. It approves a NEW pin,
#: `51cc789`, on a drive and on a Full acceptance run. The three failures are screenshot steps
#: of ours, not in the pin; our reading found two record defects of ours, both fixed
#: for 0.6.64 (our lap 4's two FINDINGs).
#: **30 on 2026-10-07**, closed on our gate at seventeen laps — our lap 16 `GO`, their
#: lap 17 `GO` (lap 15's, restated with the agreed-change ledger it left out) — on the
#: operator's close conditions of 2026-10-05: betas of both applications and an
#: acceptance run of both. It approves round 30's DECLARED pin, `174a134` (`.19`),
#: which R4 held fixed while `.20` landed past it; `.19`'s Full acceptance run on 0.6.65 passed
#: 316 steps, its 7 failures all screenshot steps of ours. The closing run on 0.6.66b1
#: with `.20` (418 pass, 7 fail, one check of ours) found no ARCHIVAL defect in either
#: build. `.21`, `.20`'s source cut from the closed tree, is round 31's to review.
#: **31 on 2026-10-11**, closed on our gate at five laps: their lap 4 `GO` (v8 landed
#: in their tree, their lap 15 S9 and S10 fixed with the wordings our lap 2 accepted),
#: our lap 5 `GO` (v8 landed in ours, our gate at protocol 8), released on the
#: operator's word. It approves the pair it reviewed, `.21` (`ca3f3ea`) with 0.6.66
#: (v8 R8 point 1, E2): the first `full-green` Full acceptance run, 425 of 426 with E2 unreachable
#: on this drive, read by both sides. The round closes under v7; v8 governs from 32.
#: **32 on 2026-10-14**, closed on both gates at nine laps: our lap 8 `GO` and their
#: lap 9 `GO`, the first round run under v8. It approves the pair it reviewed, `.22`
#: (`200530e`) with 0.7.104: the Full acceptance run of 2026-10-13, 424 pass and none failed with
#: E2 unreachable on this drive, filed in both trees from one bundle and read by both.
#: Their lap 9 S4 names one defect of theirs the run shows (the sub-channel search
#: reading track 4's pregap as none in the secure re-read), older than `.22` and
#: moving no audio byte, carried open on their side.
#: **33 on 2026-10-15**, closed on both gates at seven laps: our lap 6 `GO` and their
#: lap 7 `GO`, the first round under protocol v9. Its task was HR-2, run evidence
#: moved to each side's `evidence` branch, and it re-approves the same pin, `.22`
#: (`200530e`), with 0.7.105: the Full acceptance run of 2026-10-14, filed on our evidence
#: branch at `f57cdc2b` and cited by our lap 6 S6, which their checker passed.
#: **34 on 2026-10-16**, closed on both gates at three laps: our lap 2 `GO` and their
#: lap 3 `GO`. It approves `.23` (`891c79e`, upstream rc3) with 0.7.106 on the Full
#: run of 2026-10-16, filed on our evidence branch at `fe13de0c` and read in our lap 2.
#: **35 on 2026-10-20**, closed on both gates at eighteen laps: their lap 17 `GO`
#: and our lap 18 `GO`. It approves `.25` (`5f1d036`) with 0.7.110 on the Full acceptance run
#: of 2026-10-20, filed on our evidence branch at `37482669` and read in our lap 18.
#: **36 on 2026-10-28**, closed on both gates at eighteen laps: our lap 17 `GO`
#: and their lap 18 `GO`. It approves `.27` (`5aeefc4`) with 0.7.114 on the Full acceptance run
#: of 2026-10-28, filed on our evidence branch at `4e3830ca`, on the owner's word.
#: **37 on 2026-11-03**, closed on both gates at seven laps: our lap 6 `GO` and
#: their lap 7 `GO`. It approves `.28` (`3f288fb`) with 0.7.117 on the Full acceptance run of
#: 2026-11-03, filed on our evidence branch at `1bb98a2c`, on the owner's word.
#: **38 on 2026-11-11**, closed on both gates at eighteen laps: our lap 17 `GO` and
#: their lap 18 `GO`. It approves `.30` (`5cc1c6b`) with 0.7.121 on the drive test
#: of 2026-11-09 and the Full acceptance run of 2026-11-10, filed on the fork's evidence branch
#: at `198ee58` and `60b545e` and read by both sides.
#: **39 on 2026-11-13**, closed on both gates at seven laps: our lap 6 `GO` and
#: their lap 7 `GO`. It approves `.31` (`e531a33`) with 0.7.123 on the five-rip run
#: of 2026-11-11 on 0.7.122, the C2 probe and the owner's EAC re-rip of 2026-11-12,
#: G1 to G5 met and read by both sides.
#: **40 on 2026-11-16**, closed on both gates at four laps: their lap 3 `GO` and
#: our lap 4 `GO`. It approves `.32` (`edb73dd`) with 0.7.125 on the owner's Full
#: run of 2026-11-14, G1 to G3 met and read by both sides.
#: **41 on 2026-11-18**, closed on both gates at six laps: their lap 5 `GO` and
#: our lap 6 `GO`. It approves `.34` (`fb28088`) with 0.7.127 on the owner's Full
#: run of 2026-11-17 and the over-read probe of the same day, G1 to G4 met and
#: read by both sides.
#: **42 on 2026-11-25**, closed on both gates at six laps: their lap 5 `GO` and
#: our lap 6 `GO`. It approves `.35` (`1280aa4`) with 0.7.129 on the owner's two
#: Full acceptance runs of 2026-11-23 and 24 and the C2 probe of 2026-11-24, G1 to G4 met
#: and read by both sides.
#: **43 on 2026-11-30**, closed on both gates at seven laps: our lap 6 `GO` and
#: their lap 7 `GO`. It approves `.35` (`1280aa4`) again, with 0.7.131, on the
#: owner's two Full acceptance runs of 2026-11-25 and 26, G1 to G5 met and read by both sides.
#: **44 on 2026-12-07**, closed on both gates at ten laps: their lap 9 `GO` and our
#: lap 10 `GO`. It approves `.37` (`a815ed3`) with 0.7.133, G1 to G5 met, two runs
#: and HW-26 carried to round 45 on the owner's word, read by both sides.
#: **45 on 2026-12-14**, closed on both gates at twelve laps: their lap 11 `GO` and
#: our lap 12 `GO`. It approves `.38` (`6366c07`) with 0.7.136, G1 to G5 met, read by
#: both sides; the census, the unknown disc and Z9 go to round 46's run.
#: **46 on 2026-12-23**, closed on both gates at thirteen laps: our lap 12 `GO` and
#: their lap 13 `GO`. It approves `.39` (`b01dfff`) with 0.7.138, G1 to G4 met on the
#: Full acceptance run of 2026-12-19 and the *Close the console* test of 2026-12-22.
#: **47 on 2026-12-26**, closed on both gates at five laps: our lap 4 `GO` and their
#: lap 5 `GO`. It approves `.40` (`9559c6f`) with 0.7.141, G1 to G4 met on the Full
#: acceptance run of 2026-12-25 to 26, read by both sides.
#: **48 on 2026-12-29**, closed on both gates: our lap 10 `GO` and their
#: lap 9 `GO`. It approves `.41` (`178ed48`) with 0.7.143,
#: on the owner's one-disc run and short test (`evidence` `7454c96f`, `2e065e04`).
APPROVED_BY_ROUND: Final[int] = 48

#: Verdict values. Strings rather than an enum so they cross the JSON boundary
#: unchanged and read the same in the log, the report and a bug report.
APPROVED: Final[str] = "approved"
UNAPPROVED: Final[str] = "unapproved"
NOT_DETERMINED: Final[str] = "not_determined"


@dataclass(frozen=True)
class RipperApproval:
    """Whether the ripper that produced a rip is the one the handshake approved."""

    verdict: str
    #: One sentence, written for the user rather than for a log parser. Always
    #: populated — a verdict with no explanation is what made the old dependency
    #: dialog accurate and useless.
    detail: str
    #: What the binary said it was, as far as we could read it. Empty when absent.
    observed_banner: str
    #: What the handshake approved, so the two sit side by side in any report.
    approved_banner: str = fork_source.FORK_EXPECTED_BANNER
    #: The Platterpus version the pair was verified as.
    approved_for_platterpus: str = APPROVED_FOR_PLATTERPUS_VERSION
    #: The round whose bilateral GO settled it.
    approved_by_round: int = APPROVED_BY_ROUND

    @property
    def is_approved(self) -> bool:
        """True only for an affirmative match. ``not_determined`` is **not** a pass."""
        return self.verdict == APPROVED


def _build_tag_of(banner: str) -> str:
    """The parenthetical build tag in a cyanrip banner, or ``""``.

    Deliberately tolerant of the whole banner being absent or malformed: this runs
    over a dependency's output, and the parse-never-raises rule applies.
    """
    if "(" not in banner or ")" not in banner:
        return ""
    inner = banner[banner.index("(") + 1 : banner.rindex(")")].strip()
    return inner


def approved_build_tag_for(commit: str) -> str:
    """The build tag a correct build of ``commit`` prints, by *our* construction.

    Built from :data:`~platterpus.deps.fork_source.FORK_BRANCH` rather than the
    literal ``"platterpus-fork"`` so there is one spelling of the fork's id in the
    predicate path. The fork's ``src/cyanrip_log.c`` renders
    ``<PROJECT_FORK_ID>-g<short sha>``, and meson's ``vcs_tag`` fills the sha from
    ``git rev-parse --short HEAD``.
    """
    return f"{fork_source.FORK_BRANCH}-g{(commit or '').strip()}"


def _tag_is_approved(tag: str) -> bool:
    """**THE** predicate: does our record approve the build carrying ``tag``?

    Extracted so :func:`approve_ripper` and :func:`approves_commit` cannot answer
    the same question differently. That is not hygiene — it is the fix for a real
    defect (2026-08-18): :mod:`platterpus.deps.ripper_offer` decided whether a build
    was one *"our record approves"* from the manifest's **round label**
    (``round_closed and handshake_round <= APPROVED_BY_ROUND``) while this module
    decided it from the **build tag**. Those are not the same question in this
    project and the record says so out loud: rounds 9, 10 and 11 all closed here
    against commits that are *not* ``FORK_PIN``, because a round can review a pin
    without our installing it (round 11 §5 — ``ddf7ac3`` has hardware behind it and
    the reviewed commit does not). So a manifest head from a round we have closed,
    carrying a different commit, was reported as approved and offered as a
    one-click install with *"nothing to weigh"* — and every rip made afterwards
    stamped ``unapproved`` into its report, its log and its EAC export.

    Measured, not reasoned: four constructed heads (the fork's own round-8 beta
    builds at seq 12 and 13, and round 7's ``104f6d4`` and the **withdrawn**
    ``422d12a``) all produced ``auto_installable=True`` against
    ``approve_ripper(...) == unapproved``.

    Exact, case-insensitive equality — deliberately **not**
    :func:`~platterpus.deps.fork_source.same_commit`. A prefix match would accept a
    full 40-character sha whose *printed tag* then differs from the approved one, so
    the offer would promise an approval the rip-time check must refuse. Where the two
    could disagree, the one that decides what lands in an archival record wins.
    """
    return (tag or "").strip().casefold() == (
        fork_source.FORK_EXPECTED_BUILD_TAG.casefold()
    )


def approves_commit(commit: str) -> bool:
    """Whether **our** record approves the build at ``commit``.

    The question :mod:`platterpus.deps.ripper_offer` has to ask before it may offer
    an install as costing nothing. Answered through :func:`_tag_is_approved`, the
    same computation :func:`approve_ripper` performs at rip time, so the offer's
    promise and the report's verdict are one fact rather than two agreeing opinions.

    Empty or malformed input is ``False``: an unnamed build is not an approved one.
    """
    if not (commit or "").strip():
        return False
    return _tag_is_approved(approved_build_tag_for(commit))


def _why_this_build_is_here(tag: str) -> str:
    """A sentence naming *why* a recognised-but-unapproved build is installed.

    The verdict stays ``unapproved`` — a build under test or nominated for testing
    has been approved by nobody, and softening that would be the whole point of the
    check thrown away. What this adds is the *reason*, because "NOT the build this
    Platterpus was verified against" is the shape of message the old dependency
    dialog used to produce: every word true, and the user left thinking something
    broke. During a hardware session the test pin is *supposed* to be installed, and
    a report that cannot say so is the same failure as one that cannot say anything.

    Returns ``""`` for a build we have no story for — silence beats a guess.
    """
    lowered = tag.casefold()
    # First, because every branch below matches the commit as a substring and would
    # describe a dirty build as the clean build it was made from (the
    # claude-code-skills review of 2026-10-26, item 2.2).
    if fork_source.is_dirty_build(tag):
        return (
            " Its build tag ends in -dirty: the binary says it was built from a"
            " source tree with changes, so it is not the published build of the"
            " commit it names, whichever commit that is."
        )
    # Asked, not read off `FORK_TEST_PIN`: that constant keeps the last test pin
    # ANY round nominated, and read directly it described round 21's pin as "the
    # test pin, expected during a session" while round 26 named none (2026-09-24).
    test_pin = fork_source.current_test_pin()
    if test_pin and test_pin.casefold() in lowered:
        return (
            f" That build is the round-{fork_source.FORK_TEST_PIN_ROUND} **trial build**"
            f" ({test_pin}, cyanrip {fork_source.FORK_TEST_VERSION}) — nominated by"
            " both projects to gather the hardware evidence the round needs to"
            " close. Seeing it here during a test session is expected; a trial build"
            " is not a release and no round has approved it."
        )
    for retired in fork_source.retired_test_pins():
        if retired.casefold() in lowered:
            # Deliberately does NOT name a round for the retired build. It used to
            # say "a round-{FORK_TEST_PIN_ROUND} test pin", which reads as true and
            # is not: that constant names the round of the CURRENT pin, so the
            # moment a round closed every previously-retired build was relabelled
            # into the new one. The retired pins on that list span rounds 6 to 21;
            # we do not track which, so the honest sentence omits it rather than
            # asserting the only number to hand.
            current = (
                f"the current one is {test_pin} (cyanrip"
                f" {fork_source.FORK_TEST_VERSION}, round"
                f" {fork_source.FORK_TEST_PIN_ROUND})"
                if test_pin
                else "no trial build is in use now"
                + (
                    f"; the build under test is {fork_source.PIN_UNDER_REVIEW}"
                    if fork_source.a_round_is_reviewing_a_build()
                    else ""
                )
            )
            return (
                f" That build was a trial build from an EARLIER round and has since"
                f" been RETIRED; {current}. Evidence gathered with a"
                " retired trial build is not what the round is waiting for."
            )
    under_review = fork_source.PIN_UNDER_REVIEW
    if under_review and under_review.casefold() in lowered:
        # Delegated, not composed here: this sentence had its own copy, which said
        # an OPEN round proposed the build and that neither project had approved it,
        # both false on 2026-10-07 (round 31 had no lap, and the fork had published
        # the build). `pin_under_review_role` is the one sentence about this pin.
        return f" {fork_source.pin_under_review_role()}."
    return ""


def approve_ripper(banner: str | None) -> RipperApproval:
    """Compare an observed cyanrip banner against the handshake-approved build.

    ``banner`` is the ripper's first log line or ``--version`` output — whatever we
    actually saw. ``None`` or empty means we never got one, which is
    ``not_determined`` and not a failure of the binary.

    Never raises.
    """
    text = (banner or "").strip()
    if not text:
        return RipperApproval(
            verdict=NOT_DETERMINED,
            detail=(
                "the ripper did not report a version banner, so whether it is the "
                "build this Platterpus was verified against could not be checked"
            ),
            observed_banner="",
        )

    tag = _build_tag_of(text)
    if not tag:
        return RipperApproval(
            verdict=NOT_DETERMINED,
            detail=(
                f"the ripper reported {text!r} with no build tag, so which build "
                "produced this rip is not determined — an absent tag is not "
                "evidence of an unapproved build"
            ),
            observed_banner=text,
        )

    # Through the shared predicate, NOT a second inline comparison — see
    # `_tag_is_approved` for the defect that came from having two.
    if _tag_is_approved(tag):
        return RipperApproval(
            verdict=APPROVED,
            detail=(
                f"ripper build {tag} is the one handshake round "
                f"{APPROVED_BY_ROUND} approved, verified by both projects, for "
                f"Platterpus {APPROVED_FOR_PLATTERPUS_VERSION}"
            ),
            observed_banner=text,
        )

    # A *recognisable* build that is not the approved one. This is the real
    # negative, and it is the case worth a loud line: the user is ripping with a
    # ripper no closed round has verified, which makes the archival claims on this
    # rip weaker than the ones on a verified rip — a fact only they can weigh.
    extra = _why_this_build_is_here(tag)
    return RipperApproval(
        verdict=UNAPPROVED,
        detail=(
            f"ripper build {tag} is NOT the build this Platterpus was verified "
            f"against ({fork_source.FORK_EXPECTED_BUILD_TAG}, approved by handshake "
            f"round {APPROVED_BY_ROUND}). The rip is still bit-perfect if its own "
            f"checks passed — but it was not produced by a jointly-verified "
            f"ripper.{extra}"
        ),
        observed_banner=text,
    )


def approve_rip_log(rip_log: object) -> RipperApproval:
    """The same check, taken off a **parsed** rip log.

    Accepts ``object`` and reads the attributes defensively because this is called
    from the report builder, which must never raise on a partially-parsed log.

    **Reads ``ripper_build`` FIRST, and that is the whole point of this function.**
    It used to read only ``log_creator`` — and the parser *splits the banner*: given
    ``cyanrip 0.9.4-rc1+platterpus.5-beta.1 (platterpus-fork-g9003e6f)`` it stores
    ``log_creator`` **without** the parenthetical and puts the tag in
    ``ripper_build``. So :func:`approve_ripper` was handed a string with no ``(``,
    concluded "no build tag", and returned ``not_determined``.

    That was not merely a wrong *reason* — it was a **wrong verdict**. The same log,
    given its full first line, returns ``unapproved`` and names the test pin. Every
    real fork rip therefore reported *"which build produced this rip is not
    determined"* about a build it had already extracted and could name. The
    maintainer's own instruction predicted the right value — *"expect
    ripper_handshake_approval: unapproved on every rip"* — and we shipped the other
    one.

    Found by the cyanrip fork reading our JSON (round 7 lap 10, H2). Two lessons,
    both already written down here and both re-earned:

    * **The fixture was more capable than the product.** The test added the same day
      built its fixture with ``log_creator=FORK_EXPECTED_BANNER`` — the *whole*
      banner, which the parser never produces — so it exercised a string shape the
      product cannot hand this function. *"What does my stand-in do that the real
      thing does not?"*
    * **A tri-state's two negatives are not interchangeable.** ``not_determined``
      and ``unapproved`` are different claims about different evidence, and
      collapsing them the safe-looking direction still misreports.
    """
    build = str(getattr(rip_log, "ripper_build", "") or "").strip()
    banner = str(getattr(rip_log, "log_creator", "") or "").strip()
    if build:
        # Reassemble the banner the ripper actually printed. `approve_ripper` is the
        # single classifier — the log, the report, the UI and `--doctor` all reach it
        # — so this normalises the input rather than adding a second code path that
        # could disagree with it.
        return approve_ripper(f"{banner} ({build})" if banner else f"({build})")
    return approve_ripper(banner)


def cross_check_note(verdict: str, note: str | None) -> str:
    """Compare our verdict on the banner against the binary's own statement.

    Two **independent** witnesses to the same fact. ``verdict`` comes from
    :func:`approve_ripper` reading the build tag against our record; ``note`` is the
    ``Handshake:`` line the fork's build system compiled into the binary. Neither is
    derived from the other, which is the only reason comparing them is worth
    anything — and it is why a build from an open-round tree says so *permanently*,
    in a way no banner can.

    Returns ``""`` when they agree or when there is nothing to compare, and a
    sentence naming the disagreement otherwise.

    **Why this function exists at all.** Our own round-7 lap-10 file told the fork
    that *"when the two disagree, the disagreement is the finding"* — and nothing in
    the code compared them. That is the capture-without-surfacing shape one layer up:
    we parsed the note (schema v17), stored it, published a claim about what we would
    do with it, and did nothing. The same defect the ``ripper_handshake_approval``
    block itself had until lap 10, when it turned out to be read by nothing.

    Pure; never raises.
    """
    text = (note or "").strip()
    if not text:
        return ""
    # The one shared reading of the note (`handshake_note`): its released arm
    # decides, and a note too old to have one falls back to its round word.
    says_unreleased = handshake_note.release_state(text) == "unreleased"

    if verdict == APPROVED and says_unreleased:
        # The dangerous direction. We approved a build that states, in its own
        # compiled-in text, that it came from a tree whose round had not closed.
        # Either our approved build is wrong or their build tag is stale — CLAUDE.md
        # rule 12: a build tag names a commit, not what was built.
        return (
            "the ripper's own build-time note says it is NOT a released build "
            f"({text!r}) while our build-tag check reports it as the approved build. "
            "Two independent witnesses disagree, so one of them is wrong: either the "
            "approved build is not what we think it is, or the binary carries a build "
            "tag for a different tree"
        )
    if verdict == NOT_DETERMINED:
        # Not a disagreement — the note is the ONLY witness here, and saying so is
        # the point: a reader must know the provenance rests on a self-description
        # we cannot corroborate.
        return (
            "the ripper's build tag could not be classified, so the only statement "
            f"about this build's provenance is its own: {text!r}"
        )
    return ""


#: The tool name, as cyanrip's own banner already spells it. A banner *starts* with
#: this word, so any renderer that prefixes "cyanrip " to one prints it twice.
_RIPPER_NAME: Final[str] = "cyanrip"


def _named_banner(banner: str) -> str:
    """A banner with the tool name exactly once. **Both renderers go through here.**

    Both of them said ``f"… + cyanrip {banner}"`` while every banner they are handed —
    :data:`fork_source.FORK_EXPECTED_BANNER`, and whatever the ripper actually reported
    — already begins ``cyanrip ``. So the maintainer-requested pair line rendered
    *"Platterpus 0.6.4b3 + cyanrip cyanrip 0.9.4-rc1 (platterpus-fork-g2f950c8)"*, in the
    Copy-diagnostics bundle, which is the one place its whole job is to be quotable.

    Kept as a shared helper rather than fixed twice: the defect was **two** renderers
    making the same assumption, and fixing each in place leaves the assumption in two
    places to be made again by a third.

    A banner that does *not* name the tool still gets the prefix, because a bare version
    or build tag is exactly the case where the reader needs to be told which tool it is.
    """
    text = banner.strip()
    if text.casefold().startswith(f"{_RIPPER_NAME} "):
        return text
    return f"{_RIPPER_NAME} {text}" if text else f"{_RIPPER_NAME} (no banner)"


def version_pair_line(*, app_version: str | None = None) -> str:
    """One line naming **both** versions and what they were approved as.

    The maintainer's ask, rendered once so the log, the report and `--doctor`
    cannot phrase it three ways: *"include what versions you both are and what to
    use."*

    **It answers "what does the record approve", never "what is installed", and it
    now says so in its own text.** Until v0.6.36 it opened
    ``Platterpus 0.6.34 + cyanrip … (platterpus-fork-gd9c058c) — pair verified …``
    directly under the ``=== Platterpus diagnostics ===`` banner, where a reader
    takes it for a description of their setup. Measured in the 2026-09-03
    acceptance bundle: that header named `d9c058c` for a session whose every rip
    was produced by `978f9b0`, the build under test. Every clause was true and
    the sentence misled — this repository's most-repeated defect, two surfaces
    answering one question from different keys, arriving in the one artifact whose
    whole job is to be quotable in a bug report.

    The fix is the label rather than the value, because the value is right: the
    approved pair is exactly what a support reader needs beside the observed one.
    :func:`observed_version_pair_line` renders the other half and the structured
    report already carries it per rip (`ripper_build`,
    `ripper_handshake_approval`); wiring that renderer into this dialog needs the
    launch-time probe's banner plumbed to it, which is tracked in `TASKS.md` and
    is not something to invent during a release.

    **Both halves of the pair come from the record (2026-09-28, the round-28 Full
    run).** The app half used to be ``__version__`` — the RUNNING app — so the
    line read *"Approved pair: Platterpus 0.6.61 + cyanrip … — verified by
    handshake round 27 (approved for Platterpus 0.6.60)"*: it named 0.6.61 as half
    of a pair and, in the same sentence, said the pair was approved for 0.6.60.
    Self-contradictory, in the header of the file a bug report quotes. The pair is
    now :data:`APPROVED_FOR_PLATTERPUS_VERSION` + the approved banner, and the
    running version is stated separately by :func:`_running_app_clause`, which
    says plainly whether the round approved this app — tri-state, like every
    other approval answer here.

    ``app_version`` exists so a test can pin each state; every production caller
    passes nothing and gets the running version.
    """
    running = __version__ if app_version is None else app_version
    approved = APPROVED_FOR_PLATTERPUS_VERSION.strip() or "(none named)"
    return (
        f"Approved pair: Platterpus {approved} + "
        f"{_named_banner(fork_source.FORK_EXPECTED_BANNER)} "
        f"— verified by handshake round {APPROVED_BY_ROUND}. "
        f"{_running_app_clause(running)} "
        "The pair is what the record APPROVES, not what is installed — the ripper "
        "build that produced a given rip is named in that rip's own log and report."
    )


def _running_app_clause(running: str) -> str:
    """Whether the round behind the pair approved THIS app. **Tri-state.**

    * the record names the running version → it approved this app;
    * the record names another version → it did not, said as a plain negative,
      because comparing two version strings we both hold IS evidence, not a guess;
    * the record names no app version → not determined. The pair still stands, but
      nothing says which app it was verified with, and "not approved" would be a
      claim the record does not make.

    Pure; never raises.
    """
    approved = APPROVED_FOR_PLATTERPUS_VERSION.strip()
    if not approved:
        return (
            f"This app is Platterpus {running}; the record names no app version for "
            "this pair, so whether that round approved this app is not determined."
        )
    if running.strip() == approved:
        return f"This app is Platterpus {running}, the version that round approved."
    return (
        f"This app is Platterpus {running}, which that round did NOT approve — it "
        f"verified this ripper build with Platterpus {approved} and never saw this app."
    )


def observed_version_pair_line(banner: str | None) -> str:
    """The same line, but reporting what this rip *actually* ran.

    Used where the artifact must say what happened rather than what should have:
    an archival log that names the approved pair while a different binary produced
    it is the stale-build-tag failure with the roles swapped.

    **Called from nowhere in `src/` as of v0.6.4b4** — the structured report carries the
    same facts as `ripper_version` / `ripper_build` / `ripper_handshake_approval`, so
    nothing is missing from a diagnosis; what is missing is this rendering, and the
    docstring above asserted a use it does not have. Recorded here rather than deleted
    or given a call site invented during a release: a renderer with no caller is the
    shape `RipHandle.cancel` had, and the honest state is worth writing down until it
    has the one it should have (`TASKS.md`, round-7 block).
    """
    approval = approve_ripper(banner)
    observed = approval.observed_banner or ""
    return (
        f"Platterpus {__version__} + {_named_banner(observed)} — "
        f"handshake approval: {approval.verdict}"
    )


__all__ = [
    "APPROVED",
    "APPROVED_BY_ROUND",
    "APPROVED_FOR_PLATTERPUS_VERSION",
    "NOT_DETERMINED",
    "UNAPPROVED",
    "RipperApproval",
    "approve_rip_log",
    "approve_ripper",
    "cross_check_note",
    "observed_version_pair_line",
    "version_pair_line",
]


def rebuild_offer(rip_log: object) -> str:
    """The sentence offering to rebuild cyanrip, or ``""`` when none is due.

    **Why (the owner's Full acceptance runs of 2026-11-25 and 26, TASKS R249).** A cyanrip
    built by 0.7.130's setup wizard is the approved commit compiled without
    ``-Ddeclare_released=true``, so every log it writes says ``NOT a released
    build`` while we score it approved, and every rip's audit reports the
    disagreement. Updating Platterpus does not fix it: setup sees the approved
    commit installed and builds nothing. So when a rip shows exactly that pair,
    approved by its build tag and not declared released by its own note, the
    window offers the rebuild (`ui/main_window_update._offer_ripper_rebuild`).
    Any other pair offers nothing: an unapproved build is the update offer's
    business, and a note we cannot read is not evidence. Pure; never raises.
    """
    if approve_rip_log(rip_log).verdict != APPROVED:
        return ""
    note = getattr(rip_log, "handshake_note", "")
    if handshake_note.release_state(note if isinstance(note, str) else "") != (
        "unreleased"
    ):
        return ""
    return (
        "ⓘ This rip's cyanrip is the approved build, but it was compiled without "
        'the release option, so its logs say "NOT a released build" and each '
        "rip's check reports it. The audio is unaffected. Rebuild cyanrip to fix "
        f"the logs; it takes {HOW_LONG} and needs no disc."
    )
