# Lap format — one file, both repos, byte-identical

**This file is shared. Neither project owns it.** It says how a lap is laid out,
what language its body is written in, which words it uses, and how it and the Full
acceptance run are tested, on both sides alike. `PROTOCOL.md` says what a round is
and what each header field means; `seam-rules.md` S-22 says which items a lap
lists. This file says how they are written down, so that a lap of either side
reads the same and either side's checker can read both.

It lives at `docs/lap-format.md` in both trees. A change is a version both sides
ship. Its hash is `lap-format=` in `HANDSHAKE-SHARED-HASHES`.

Format version: **1**. It binds a lap that declares protocol 15 or later. A sent
lap is never edited to fit it.

**Each side checks its own laps against this file before it sends one**, and
builds that check itself, so that two readings of one text can disagree. Where
they do, that is a finding about this text.

---

## 1. The header

The fields a lap carries stand in this order, one to a line, before a blank line.
What each means is `PROTOCOL.md`'s. *Always* is every lap; the rest say when.

| Field | When |
|---|---|
| `HANDSHAKE-PROTOCOL` | always |
| `HANDSHAKE-ROUND` | always |
| `HANDSHAKE-LAP` | always |
| `HANDSHAKE-FROM` | always |
| `HANDSHAKE-TO` | always |
| `HANDSHAKE-FROM-REPO` | always |
| `HANDSHAKE-TO-REPO` | always |
| `HANDSHAKE-OPENER` | the opener's laps |
| `HANDSHAKE-READY-TO-READ` | always |
| `HANDSHAKE-VERDICT` | always |
| `HANDSHAKE-VERDICT-SOURCE` | always |
| `HANDSHAKE-PEER-VERDICT` | always |
| `HANDSHAKE-PEER-VERDICT-SOURCE` | always |
| `HANDSHAKE-APP-VERSION` | always |
| `HANDSHAKE-RIPPER-VERSION` | always |
| `HANDSHAKE-PIN` | always |
| `HANDSHAKE-PIN-POLICY` | always |
| `HANDSHAKE-TEST-PIN` | always |
| `HANDSHAKE-OUR-VERSION` | always |
| `HANDSHAKE-OUR-PIN` | always |
| `HANDSHAKE-PEER-VERSION` | from lap 2 |
| `HANDSHAKE-PEER-PIN` | from lap 2 |
| `HANDSHAKE-PEER-PIN-SOURCE` | from lap 2 |
| `HANDSHAKE-OVERRIDE` | when a rule is overridden |
| `HANDSHAKE-OVERRIDE-BY` | when a rule is overridden |
| `HANDSHAKE-OVERRIDE-WHY` | when a rule is overridden |
| `HANDSHAKE-TESTED` | from lap 2 |
| `HANDSHAKE-FROM-COMMIT` | always |
| `HANDSHAKE-FROM-COMMIT-SOURCE` | always |
| `HANDSHAKE-BREAKING` | always |
| `HANDSHAKE-INBOUND-HELD` | always |
| `HANDSHAKE-INBOUND-OBSERVED` | always |
| `HANDSHAKE-AGREED-CHANGES` | from lap 2 |
| `HANDSHAKE-ROUND-DIGEST` | always |
| `HANDSHAKE-SHARED-HASHES` | always |
| `HANDSHAKE-SHARED-HASHES-SOURCE` | always |
| `HANDSHAKE-CLOSE-BY` | always |
| `HANDSHAKE-NEXT-LAP` | always |
| `HANDSHAKE-TO-VERSION` | always |
| `SEAM-RULES-VERSION` | always |
| `OWNERSHIP-VERSION` | always |
| `LSL` | always |

A field not in the table may stand anywhere, and binds nobody until it is here.
`HANDSHAKE-READY-TO-READ` stands near the top because it is the first thing a
reader has to know. A blank line stands before `SEAM-RULES-VERSION` and before
`LSL`.

## 2. The sections

The headings a lap carries, each a `## ` line and in this order. A heading may go
on after a colon (`## Corrections: what we said of the slower passes`). A section
with nothing in it holds one statement saying so, because an absent section and an
empty one are different claims.

| Heading | When | What stands under it |
|---|---|---|
| `What this lap carries` | always | one `NOTE`: what the reader has to know and do |
| `Confirmations` | from lap 2 | the other side's laps filed, and its claims checked, with how |
| *the lap's subjects* | as needed | one heading for each subject, in the writer's words |
| `Corrections` | always | what this side said that was wrong, or *none* |
| `Where everything stands: Landmarks` | always | what was reached since this side's last lap, and what is next |
| `Where everything stands: Closed` | always | each item finished since then, on either list, with `Documents:` and the path of each document changed for one of the writer's own, or *none* and why |
| `Where everything stands: New` | always | each item found since then, already a row of its list |
| `Where everything stands: Pending` | always | each item built, and waiting to be seen, published or answered |
| `Where everything stands: Open` | always | each item not built or not decided, and the `ASK` to agree to every item |
| `Where everything stands: Documents` | always | what each side brought up to date and has still to, and the `ASK` that the other bring its documents and its list up to date |
| `Where everything stands: Enforced` | always | each check of §5 by its name, any item the other side's last lap left out, and the `ASK` that its own tool refuse its own laps for each |
| `Questions` | always | every `ASK` of this lap by its number, or *none* |
| `Explicitly not asking` | always | what the reader need not do |
| `The run and the close` | always | the Full acceptance run, the close conditions, and the `VERDICT` |
| `Round summary` | a lap that declares `GO` | seven headings: `1. Timeline`, `2. Instructions that were wrong or incomplete`, `3. Defects found, with fixes and tests`, `4. Measurements, before and after`, `5. Environment limits`, `6. What should become a general rule`, `7. What we would do differently, and what is left open` |
| `Diagnostics` | always | eight `NOTE`s, each opening with its key: `D1 Instructions`, `D2 Defects`, `D3 Environment`, `D4 CI`, `D5 Sizes`, `D6 Time`, `D7 Versions`, `D8 Questions` |

`Where everything stands` may stand once on its own, before `Landmarks`, over a
statement saying what the lists were read from. The short reading lap of
`PROTOCOL.md` §6d keeps its own four headings in place of the subjects and of *The
run and the close*, and the rest of this table still holds.

**An item under Pending or Open** answers four questions, in these words:

| Answer | What it says |
|---|---|
| `Where:` | the file, lap or run that holds its detail |
| `On:` | whose it is, opening with `us`, `you`, `both`, `neither`, `our owner`, `your owner`, `upstream` or `GitHub`, and then what they are to do |
| `Closes when:` | what will be seen when it is done |
| `Agreed:` | `yes`, `no` or `asked here`, and where |

Several items may share one statement where all four answers are the same for each.

**The two lists stay each side's own**: cyanrip's `docs/OPEN-ITEMS.md` holds open
rows only, and a row leaves when it closes; Platterpus's `TASKS.md` keeps every
row and marks it `[ ]`, `[~]` or `[x]`. In a lap both read alike: *Closed* is a row
gone or marked `[x]`, and *Pending* and *Open* are told apart by the table above,
never by the mark.

## 3. The language

The body is written in **LSL 4**, the lap statement language. It is what `LSL: 4`
at column 0 declares, and everything after that line is a statement, a field, a
continuation, a blank line or a `## ` heading. This section is the language as it
stands, and replaces the two drafts it grew from as the text a lap is held to:
cyanrip's `docs/handshake/PROPOSAL-lap-statement-language.md` and Platterpus's
`docs/handshake/outbound/artifacts/lsl-amendments-1.md`. They stay as records, and
for one thing as the text still: which `run:` commands B1 may run again, and how
the output is compared, in the first one's §*LSL 3*.

```
S<n> <KIND>[ <grade>]: <what it says>
  <field>: <value>
    <the value, continued>
```

- `S<n>` runs from `S1` with no gap. A statement is cited from anywhere as
  `<side>:R<round>.L<lap>.S<n>`, with `side` `cyanrip` or `platterpus`.
- A field name is lowercase letters. A field may repeat. A blank line or a heading
  ends the statement above it, so a field after one is refused.
- *Us* and *our* are the lap's author's, read from `HANDSHAKE-FROM`; *you* is the
  reader.

### Kinds

| Kind | It says | Requires |
|---|---|---|
| `FACT measured` | we ran something and saw this | `evidence` `holds` `examined` |
| `FACT read` | an artifact says this | `evidence` `holds` |
| `FACT reproduced` | we derived the other side's claim again | `re` `evidence` `holds` |
| `FACT relayed` | someone outside both repositories told us | `source` |
| `NONE` | we looked and found nothing | `scope` `evidence` `examined` |
| `UNKNOWN` | we could not establish it | `reason` |
| `DID` | an act of the author | `commit` |
| `WILL` | a commitment | `owner` `when` |
| `ACCEPT` | agreement with a statement | `re` |
| `AMEND` | agreement on changed terms | `re` `to` |
| `REFUSE` | disagreement | `re` `because` |
| `CORRECT` | a statement already sent was wrong | `re` `was` `now` `evidence` |
| `ASK` | a question or a request | `target` |
| `FINDING ours` | a defect in the author's tree | `in` `shape` `target` `evidence` `portable` |
| `FINDING yours` | a defect in the reader's tree | `in` `shape` `target` `evidence` |
| `FINDING upstream` | a defect in neither side's | `in` `shape` `target` `evidence` |
| `FINDING unknown` | a defect whose origin is not established | `in` `shape` `target` `evidence` |
| `TERM set` | a close condition | `requires` |
| `TERM met` | a close condition is met | `term` `evidence` |
| `TERM unmet` | a close condition is not met | `term` `reason` |
| `TERM waived` | a close condition is waived | `term` `override` |
| `TERM pending` | a close condition waits | `term` `on` `remains` |
| `VERDICT` | `GO`, `HOLD` or `OPEN`, equal to the header's, and one to a lap | `basis` |
| `NOTE` | prose for a reader; it carries no weight | |

### Values

| Field | Its value |
|---|---|
| `evidence` | an artifact, or `run: <command> => <what it printed>` |
| `re` | a statement or an artifact |
| `because`, `basis` | statements only, and none that A6 refuses |
| `holds` | a commit or a version it is true of |
| `examined` | `<n> <unit>, closed`, or `…, open` with a `missing` |
| `owner` | `us`, `them` or `operator` |
| `when` | a condition, never a date |
| `target` | `BLOCKING` with a `breaks`, or `NEXT-ROUND`; for a `FINDING`, also `FIXED` with a `landed` |
| `portable` | `yes` or `no`: whether the other side could have the same defect |
| `on` | `us` or `them` |
| `answers` | an `ASK` of the other side's, on a statement that carries weight |
| `verdict` | on a `WILL` of ours: the verdict our next lap will declare; `unless` names what would stop it, and `when` is exactly `our next lap` |
| `triggers` | the pre-commit of ours that this statement answers for |
| `restates`, `regression` | on a `TERM set` after lap 1: why it is not a new condition |
| `at` | the commit a `run:` ran at, where it is not `HANDSHAKE-FROM-COMMIT` |

### References

An artifact is `<side>@<commit>:<path>`, with `:<line>` or `:<first>-<last>` where
one is meant. It always names a commit and never a branch, and the commit is one a
fresh clone finds on that side's branch of record: `platterpus-fork` for cyanrip,
`main` for Platterpus. A filed run's file is cited at a commit of that side's
`evidence` branch, followed in the same value by its SHA-256 (`PROTOCOL.md` §17).
A statement reference names a lap both sides hold.

### Rules

Every refusal names one of these, in both checkers, so that two checkers which
disagree can say about what. **This is the whole list.**

| Id | Does | When |
|---|---|---|
| `LSL.1` | refuses | a kind or grade not in the table |
| `LSL.2` | refuses | a required field is missing, or evidence is of the wrong sort |
| `LSL.3` | refuses | no statements, or a gap or repeat in the numbers |
| `LSL.4` | refuses | a reference that does not parse or does not resolve |
| `LSL.5` | refuses | not exactly one `VERDICT`, one unlike the header, or a `basis` it cannot rest on |
| `LSL.6` | refuses | a `BLOCKING` with no `breaks` |
| `LSL.syntax` | refuses | a line that is none of the shapes above |
| `LSL.field` | refuses | a field not in the tables |
| `LSL.value` | refuses | a value outside its shape |
| `LSL.header` | refuses | a header naming neither side, or no round or lap |
| `LSL.version` | cannot check | no `LSL:` line, or a version not implemented |
| `LSL.file` | cannot check | the file cannot be read |
| `LSL.offrecord` | warns | a commit on another branch than its side's of record |
| `LSL.relayed` | warns | a `FACT relayed` |
| `LSL.unchecked` | warns | a reference into a tree not given, or a commit not in the clone |
| `A1` | refuses | a `TERM` out of shape; a new condition after lap 1; or a `GO` over a condition with no status, an unmet one, or one pending on its author |
| `A2` | refuses | a pre-commit out of shape, or broken by the author's next lap with no `triggers` |
| `A3` | refuses | a `FINDING` out of shape or in the wrong tree, or one of ours that is not portable and blocks nothing |
| `A4` | refuses | a `FACT` with no `holds`, or one naming no commit or version |
| `A5` | refuses | a measurement or a `NONE` with no `examined`, one over nothing, or an open one with no `missing` |
| `A6` | refuses | a `basis` or `because` on a `WILL`, an `UNKNOWN` or a `FACT relayed`; a `because` on a `NOTE`, `ASK` or `VERDICT` |
| `A7` | refuses | an `answers` naming no `ASK` of the other side's, or a `GO` over a `BLOCKING` one with no answer |
| `A8` | refuses | a `CORRECT` with no `evidence` |
| `B1` | refuses | a `run:` naming no one commit, or, run again, not printing what the lap quotes |
| `B2` | refuses | a `GO` in a round with no `TERM set` |
| `B3` | refuses | an `answers` on a statement that carries no weight |
| `HR-2.6a` | refuses | a citation of a filed run's file with no SHA-256 or a wrong one, or not on the `evidence` branch |
| `HR-2.6b` | refuses | such a citation with no row in its side's manifest, or whose bytes are not its row's |

A1, A2, A7, B2 and B3 read the whole round, and a checker prints how much it read,
since a `GO` over nothing satisfies them by finding nothing.

## 4. The words

- **One claim to a statement, in at most 200 words**, and most in far fewer. Its head line is counted,
  its fields are not. An item list too long for that is several statements.
- **One name for each thing.** Platterpus's list, *Terms both projects use*
  (`docs/ux-design-principles.md`; cyanrip's copy is `docs/TERMS.md`), gives the
  name and the words it replaced. A lap uses the name. A word in quotation marks or
  in code is a quotation.
- **Plain American English**: what was seen, said as seen.
- **The one person both projects answer to** is *our owner* in prose and `operator`
  in a field's value. No lap names them, their machine or their folders.
- **Times are UTC in a lap**, as `2026-12-27` or `05:57Z`.
- **A build is named once with its commit**, `` `.41` at `178ed48` ``, and by its
  short name after that.

## 5. How a lap is tested

**Before it is sent**, its author runs, and all of them pass:

1. its own checker of the language, against a clone of the other side's branch of
   record;
2. **the other side's checker of the language**, at that side's branch of record,
   in a throwaway clone, against a clone of its own tree. `D7 Versions` names the
   commit of that checker, as `<side>@<commit>`;
3. its own check of this file: header, sections, answers, keys and words;
4. its own check that nothing is left out (`seam-rules.md` S-22);
5. the round's digest and the shared files' hashes, derived and not copied;
6. its whole test suite.

**What refuses a lap, by name.** Each side's own tools hold its own laps to every one
of these, and its lap names them under *Enforced*, so that the other side is asked
about all of them and never about a selection.

| Check | A lap is refused unless |
|---|---|
| `every-item` | every item open on either side's list is under *Pending* or *Open* |
| `four-answers` | each says where it is, on whom, what closes it and whether that is agreed |
| `on-whom` | the party is one of §2's, by name |
| `a-row-each` | each statement about an item names one, and it is a row: what is found becomes a row before a lap speaks of it |
| `new` | each item opened on the writer's list since its last lap is under *New* |
| `closed` | each one finished since is under *Closed*, and each document named for one did change |
| `documents` | the other side is asked to bring its documents and its list up to date |
| `agreement` | the other side is asked to agree to every item |
| `fresh` | the other side's list is read from its branch of record as it is at the sending |
| `read-back` | an open item of the writer's that the other side's last lap left out is named to it |
| `enforced` | the other side is asked to refuse its own laps for each of these |
| `parity` | each regard of the parity record graded behind, or on one drive or disc only, or not shown yet, is under *Pending* or *Open* by its `row <n>` |
| `answered` | each `ASK` of the other side's newest lap is answered or named |
| `own-work` | each `FINDING` and `ASK` of the lap itself is under *Pending* or *Open*, so that it has an owner |
| `form` | the header, the sections, the keys and the words are as §1, §2 and §4 say |
| `both-checkers` | `D7` names the commit of the other side's checker that read it |

The first eleven are Platterpus's, by its names (`docs/cyanrip-handshake.md` §7.7n at
`platterpus@d286a56e`); the last five are cyanrip's.

**When it arrives**, the reader files it byte for byte, compares its hash and size
with those announced, and runs its own checks of the language, of this file and of
the hashes on it: 1, 3 and 5. What they refuse goes in the reader's next lap as a
`FINDING`, and the sent lap stays as it is.

**The two checkers of the language agree on every lap.** Where one refuses a lap
the other passes, either this text is unclear or one of them is wrong, and it is
settled in the round that finds it. Neither side copies the other's checker.

## 6. How a Full acceptance run is read

It is run on the newest released pair, and a round closes on it (`PROTOCOL.md`
R8). Both sides file the same bundle byte for byte, and both read the whole of it.
A side's reading stands in the README of the folder it filed the run in, and its
next lap says what it found. The README has these parts:

| Part | What it says |
|---|---|
| the opening | the pair with both commits, the bundle's SHA-256 and size, when the run started and ended in UTC, and whether the pair was the newest at both |
| `What it establishes` | each close condition and each item that waited for a drive, with the file and line that shows it |
| `What it does not say` | what was not run, and what a reader might take from it that it does not show |
| `Questions, gaps and next time` | what looks wrong or is unexplained, what is missing, and what to add to the next run, each with its owner |

A run on a drive, disc or build that is not the round's is filed and read the same
way, and closes nothing.

## 7. The handoff

A reply to our owner that releases a lap, pushes evidence, merges what the other
side needs, or needs something, ends with this block and nothing after it. Any
other ends `HANDOFF: none`.

```
HANDOFF from <platterpus|fork>, <US Eastern time> (<UTC time>): my turn to <send|wait>. Round <n> lap <n> <what became of it>; expecting round <n> lap <n>.
DONE: <what happened>
READ: <repo> <branch> <path, pull request or evidence commit> at <commit>
NEXT: <what the reader does now, or "nothing, for information">
ASK: <a question for the operator, or none>
```

---

**v1** is new. It writes down what both sides' laps already did by round 48 and
settles where they differed, on our owner's word of 2026-12-27: *"both sides to to
align on lap/round testing, formatting, language, etc. so make sure you work
through that as well before closing the round"*. Proposed in cyanrip's round 48
lap 5.
