# OWNERSHIP — who owns what, where, when

**OWNERSHIP-VERSION: 5**

**CUSTODY IS cyanrip's. AUTHORSHIP IS JOINT.** This file and the other shared
seam documents — `docs/handshake/PROTOCOL.md`, `docs/seam-rules.md`,
`docs/seam-commands.md` — have their **canonical copy in `cyanrip`**, at these
paths, on the `platterpus-fork` branch. Every consumer holds a copy — **not
necessarily at the same path**: Platterpus holds the protocol at
`docs/handshake-protocol.md` and the other three at these paths, so copies are
paired by document, never by path — and **the canonical one is what a hash is
checked against.**

**That is custody, not authority.** cyanrip is the provider, it is forkable, and
a fork needs exactly one address to fetch the rules from and one hash to check
them against — two copies drifting in the dark is a failure `PROTOCOL.md` has
already suffered. **But a change still requires the consumer's assent**, because
a rule imposed on a consumer is a decree and not a protocol, and the entire
handshake exists so a consumer can say no. A version bump ships from custody
*after* both sides agree, never before.

**Written for the class, not for one consumer.** Platterpus is the consumer that
exists today; every rule here reads "the consumer" and must keep working when a
second one appears. **If adding a consumer would require rewriting this file,
that is the defect.**

**It is enforced, not remembered.** Its SHA-256 is declared in every lap's
`HANDSHAKE-SHARED-HASHES`, and each side's checker recomputes that hash from its
own copy. **A lap whose declared hash does not match the receiver's file FAILS,
and a round cannot close over a failing lap.** That is what "both sides agree
100% every time" means mechanically: not a promise, a comparison.

> **If the two copies differ, the lap does not pass. Reconcile the file first.**

---

## 1. The test, before the lists

Two questions decide every case, and they are the same two that have decided
every ownership argument this seam has had:

> **RECOVERABILITY — is the disc still needed?**
> If getting this fact wrong means putting the disc back in the drive, it is
> **cyanrip's**, and it must be measured and reported at rip time.
> If it can be fixed by re-reading files already on disk, it is **Platterpus's**.
>
> **EXECUTABILITY — who can run the thing being judged?**
> A gate belongs to the side that can execute what it gates. Neither side may
> gate the other's internals, because neither can run them.

The lists below are consequences of those two. **When a new case is not on a
list, decide it with the test and add the row** — do not argue it in a lap.

## 2. cyanrip owns — everything that requires the disc in the drive

| what | when |
|---|---|
| Drive I/O, TOC, pregaps, sub-channel, ISRC/MCN/CD-TEXT, pre-emphasis | rip time |
| Drive identity, read offset, cache model and `--cache-probe` | rip time |
| C2 and paranoia counters, timing, read-stall detection | rip time |
| The audio bytes and **every checksum over them** | rip time |
| The log and the cue **as a stable record of all of it** | rip time |
| Its own binary, provider contract, golden reference, and release gate | always |
| **Its own outgoing laps**, checked before they are sent | always |

**And the rule that gives those their value:** cyanrip **reports measurements
with provenance and never emits a verdict about a rip's quality.** `none` and
`unknown (reason)` are different claims. "Modelled" is not "defeated". "None
reported by libcdio" is not "the disc has none".

## 3. Platterpus owns — everything derivable after the disc is out

| what | when |
|---|---|
| Parsing our log, cue and `--diagnostics` record | after the rip |
| Network lookups: MusicBrainz selection, cover art, CTDB | after the rip |
| Cross-disc state, library layout, presentation, EAC-format rendering | after the rip |
| **Policy** — what counts as acceptable, when to retry or quarantine | after the rip |
| The rig, the acceptance script, and the evidence bundle | at test time |
| **The gate over incoming artifacts, and the systematic feedback duty** | every lap |

**§3's last row was decided 2026-08-26, and it is the reason this file
exists.** The systematic-gate duty is Platterpus's because **they can execute
both sides and cyanrip can execute one**: they run our binary, parse our log and
hold the drive; we do not run their program and hold no drive. **We can read
their source** — both repositories are public — and a claim about it must cite
what was read (§5). But reading is not executing, and a gate over a system you
cannot execute produces confident wrong findings. Round 12's `BLOCKING` claim
about a constant in their source is the measured proof: nobody had read the
constant, and it could have been read.

## 4. Neither owns — both must agree, or it does not ship

| what | how agreement is shown |
|---|---|
| **The log's text**: wording, indentation, field order, units of any parsed line | a handshake round, before it ships |
| `PROTOCOL.md`, `seam-rules.md`, `seam-commands.md`, **this file** | agreed by both, then shipped from cyanrip's canonical copy with the version bumped |
| The build under test | declared as a SHA in both sides' laps |
| Whether a round closes | both verdicts `GO`, transcribed from the file the other sent |

## 5. Neither may — and these are absolute

- **Neither states a mechanism in the other's code without citing the artifact it
  was read from**, or marking it unverified. Both repositories are public, so each
  can read the other's source: cite it as `<repo>@<sha>:<path>:<line>`, pinned to
  a commit. Reading verifies a claim; it does not license authoring one on the
  other's behalf.
- **Neither gates the other's internals.** Each gates the other's *emissions* —
  files actually sent — and its own everything.
- **Neither closes a round on the other's silence.** "They did not object" is not
  "they agreed".
- **Neither reads an absence as evidence** unless the channel is known to retain
  presence — and the side producing a capture is responsible for saying what its
  capture drops.
- **NEITHER REPORTS A LAP AS MISSING. FETCH IT.** Every lap declares
  `HANDSHAKE-FROM-REPO` and `HANDSHAKE-FROM-COMMIT`; together they locate every
  lap its sender has written. **A lap absent from your inbound is a lap you have
  not fetched** — it is not missing until a fetch fails, and only a failed fetch
  is worth a word.

  **And it is never the operator's problem.** They copied the file; a hand-carry
  that did not land is the channel's fault and neither project's, so **nobody
  asks the operator to re-send anything.** Fetch it, or say the fetch failed and
  what it returned. *"We never received your lap N"* is not a finding — it is a
  step that was skipped, and it has cost this seam two rounds of argument over
  laps that were on the branch the whole time.

## 6. When the two disagree

**First, separate the four kinds of disagreement, because they need different
responses and treating them alike is how a seam stalls.**

| kind | what it means | what to do |
|---|---|---|
| **A RECORDS DIFFERENCE** | both sides computed correctly from what each holds, and the holdings differ | **RECONCILE.** Exchange the enumerated population, compute the set difference, and each side sends what the other lacks. **Nobody is wrong and nobody re-does work.** |
| **A RULES DIFFERENCE** | the two sides are grading against different specs | **STOP.** Reconcile the shared file first; nothing else in the lap has been graded. |
| **A CLAIM DIFFERENCE** | both hold the same inputs and disagree about what they show | **§1's test decides**, and if it cannot, §6.3. |
| **A NEARLY-RIGHT PROPOSAL** | one side's answer would work with a tweak | **COUNTER-PROPOSE.** Name the smallest change that makes it work. **Refusing something you can name a working variant of is orthodoxy, not rigour.** |

**RULES, FAILURE AND TESTING ARE NOT NEGOTIABLE — RIGIDITY IS.** A gate must
fail what is *wrong*. It must not fail what is merely *different from how we
would have done it*, and the two are distinguishable by one question:

> **Can I name a small change that would make this work?**
> If yes, the response is that change, at `WARN`. If no, it is `FAIL`.

Applied to a checker: **`FAIL` is reserved for a claim that is false, a field
that is absent, or a record that cannot be reconciled.** Everything a
counter-proposal could fix is `WARN` with the counter-proposal attached. A `FAIL`
neither side can act on is a stalled round wearing a verdict's clothes.

**A gate that reports a records difference as a bare failure is a defective
gate.** It must print what each side holds, the exact set difference, and who
sends what — otherwise it turns "we have not exchanged everything yet" into an
argument. **Every side's checker owes a recommendation, not a rejection.**

> **BASELINE: every lap enumerates the record it computed its digest over.**
> A hash says *that* two records differ; the enumeration says *how*. Without it,
> a digest mismatch costs a lap to diagnose — which it did, twice, in round 14.

**Then, for the kinds that really are failures**, in this order and without
exception:

1. **A shared-file hash mismatch is settled before anything else.** The two
   copies are reconciled, both sides ship the reconciled version, and the lap is
   re-sent. Nothing else in the lap is judged until then, because a file graded
   against the wrong rules has not been graded.
2. **An ownership dispute is settled by §1's test, not by seniority.** Whoever
   can execute the thing, gates it. Whoever needs the disc back, owns it.
3. **A dispute §1 cannot settle is the operator's**, and it goes to them as one
   question with both positions stated — not as a lap of argument.

## 6a. Versions, so a hash check cannot false-fail

**A shared-file hash is checked against the version the lap declares, not against
the newest.** Every lap carries `OWNERSHIP-VERSION` and `SEAM-RULES-VERSION` for
exactly this: a lap sent under v1 is correct under v1, and a receiver who has
moved to v2 must not read it as a rules difference.

> **Version differs → `WARN`, and it names which side is behind.**
> **Version matches and the hash differs → `FAIL`**, because that is two copies
> of one version, which is the drift the hash exists to catch.

## 7. What this file does not do

It does not decide **schedule**, **priority**, or **who writes a given fix**.
Those are per-round and belong in the round. This file decides only **whose
answer is authoritative** when the two sides differ about a fact, a gate, or a
surface.

**And it is not a licence to defer.** An owner who cannot get to something says
so; ownership is about authority over the answer, never about a right to sit on
the question.

## 8. Changes in v3

**v3 corrects three statements v2 made, and changes no rule.**

- The opening said every consumer holds its copy at the same path. Platterpus
  holds the protocol at `docs/handshake-protocol.md`.
- §3 and §5 said neither side can read the other's source. Both repositories are
  public, and that has been false since 2026-09-13. §3's allocation of the gate
  duty is unchanged: it rests on what remains true, that Platterpus executes both
  sides and cyanrip executes one.

## 9. Changes in v4

**v4 corrects stale text v3 carried, and changes no rule.** It ships with
`PROTOCOL.md` v10 (§18), as cyanrip's round 41 lap 1 S26 proposed.

- §2 and §3 named cyanrip's options by `-x` and `-j`, letters cyanrip retired on
  2026-10-12. They are `--cache-probe` and `--diagnostics`.
- §3 called its last row new. It was decided on 2026-08-26.
- §6 said its table held two kinds of disagreement. It holds four, and a blank
  line left the fourth, a nearly-right proposal, outside the table.

## 10. Changes in v5

**v5 corrects one name, and changes no rule.** It ships with `PROTOCOL.md`
v13 (§21), as cyanrip's round 45 lap 3 S18 proposed and Platterpus's lap 4
S16 accepted.

- §4's table named *the pin under review*. It is the build under test: a
  round's pin is the build `HANDSHAKE-PIN` names, and the build a round
  reviews is another until the close moves the pin to it.
