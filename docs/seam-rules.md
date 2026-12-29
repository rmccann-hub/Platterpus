# Seam rules — one file, both repos, byte-identical

**This file is shared. Neither project owns it.** It lives at the same path in
Platterpus and in the cyanrip fork and its contents are identical; a change is a
version bump both sides ship before the next round closes. A faithful restatement
is still a second spec that can drift — that is the whole reason for one file
rather than two summaries.

**Every rule is tagged with who it binds.** Both sides read the whole document,
including the rules that bind only the other. That is deliberate: a consumer who
does not know what the provider guarantees will re-derive it wrongly, and a
provider who does not know what the consumer parses will change a line thinking
it is free.

| tag | binds | but read by |
|---|---|---|
| **`[BOTH]`** | Platterpus **and** cyanrip | — universal |
| **`[PLATTERPUS]`** | the GUI only | cyanrip, so they know what we promise |
| **`[CYANRIP]`** | the ripper only | Platterpus, so we know what to expect |

Format version: **13** (`SEAM-RULES-VERSION: 13`). Cite it when you claim
conformance.

---

## 1. Universal rules

### `[BOTH]` S-1 — Both directions are validated, at the boundary, by code

The seam has an **outbound** half (what you hand the other side) and an
**inbound** half (what you take back from it). **Each needs its own validator.**
Not one; not a shared intention. A rule enforced on the path you remember and
absent on the path you wrote most recently is the failure this exists to stop.

### `[BOTH]` S-2 — A new route re-establishes the guard by delegating, never by restating

Any new way across the seam — a debug console, a test harness, a forwarding flag,
a script verb — calls the existing chokepoint. It does not reimplement the rule.
**A second copy of a safety check is a second thing to drift**, and the test that
proves delegation is one asserting the refusal text is byte-identical to the
chokepoint's.

### `[BOTH]` S-3 — Received text is external input

Whatever the other side sends you is untrusted *in the ordinary sense*: not
malicious, but not yours, and shaped by things neither of us controls (a pressed
disc, a MusicBrainz entry, a user's tag edit). Control characters and NULs are
**flagged**, not silently stripped — a stripped byte and a byte that was never
there are indistinguishable downstream. Lengths are **bounded**. Everything else
is preserved **verbatim**: we are consumers of each other's evidence, and
"helpfully" reformatting is how a log stops being evidence.

### `[BOTH]` S-4 — Every elision is counted and marked

Head **and** tail where output must be bounded, because a tool's fatal message is
the *last* thing it prints and a head-only cap drops precisely the line that
explains the failure. **A silent truncation reads as completeness.**

### `[BOTH]` S-5 — Neither half is evidence for the other

Checking the argv you send says nothing about the log you parse. This is not
theoretical: the `-V` blocker sat in a committed file for a full round because the
input half had a contract test and the output half did not.

### `[BOTH]` S-6 — Each side validates independently, as a double check

Two validators at one boundary beat one careful validator, because a value either
side waves through still meets a guard. **Neither side treats the other's
checking as a reason to skip its own.**

### `[BOTH]` S-7 — Exit codes are tri-state

`0`, non-zero, and **`null` for a child never reaped**. A process that was killed,
timed out, or never started has no exit status, and writing that as `0` is a
claim you do not have.

### `[BOTH]` S-8 — Every argument is documented, whether or not you use it

**Completeness is over the *tool's* surface, not over the surface you happen to
exercise.** A flag you do not send, a variable you do not read, a setting you
leave default — all of it gets a row. The reason is not tidiness: *we may have to
use or fix it in the future*, and the moment that happens, an undocumented
argument is a thing somebody has to rediscover under time pressure, usually
during an incident.

The 41-versus-18 gap was the example. They documented 41 flags; we sent 18. Two
sentences that sound alike are entirely different claims — *"these are the flags
we send"* and *"these are the flags worth sending"* — and only the first was
recorded anywhere until round 35, when `seam-commands.md` §1b gave every flag a
row. **A flag absent from the table is indistinguishable from a flag nobody
thought about.**

Each row states, explicitly, which it is: `HAVE` (we use it), `NO` (declined,
**with a reason**), or `?` (**not yet examined — an open row, not a passing
one**).

### `[BOTH]` S-9 — Limits and error behaviour are established by black-box testing, not by reading

**Each side tests its own application. Neither tests the other's.** That division
is deliberate and it is symmetric: we do not run your test suite and you do not
run ours, because the side that owns the code is the side that can tell a
measurement from a coincidence — and a claim about *your* behaviour that we
derived from *our* reading of your docs is exactly the class of error this
protocol keeps finding.

For every argument in the table, its owner establishes **by running the binary**,
not by reading the source:

| what | why reading it is not enough |
|---|---|
| **valid range** — the real accepted min and max | the declared type is not the accepted range; `int` says nothing about whether `-1` is taken |
| **boundary behaviour** — at min, at max, and **one past each** | off-by-one at a boundary is the single most common argument defect, and it is invisible in a type |
| **what it does when the value is wrong** — exit code, message, and *whether the whole operation dies or the flag is ignored* | this is the difference between a bad tag and a lost rip. `-t 17=` on a 16-track disc killed a rip in **two seconds**; the type was fine |
| **interactions** — mutual exclusions, ordering, flags that silently override others | `-I` must never appear with `-J` in our builder, and what cyanrip does with the pair was recorded by running it: refused, exit 64 (`seam-commands.md` §7) |
| **the empty / absent / zero case** | `0` frequently means "auto" rather than zero, and that is never in a type signature |

**Exhaustive means exhaustive.** Every argument, including the ones neither side
sends today. Where a limit genuinely cannot be probed without hardware or a
specific disc, the row says **`not-probed: <reason>`** — which is a recorded
finding, not a blank. A blank reads as *tested and fine*, and that is the
failure this whole document exists to stop.

### `[BOTH]` S-10 — The table travels with every handshake file, from here forward

Not on request, not when something changed — **every round, both directions**. A
round that changed nothing in the table says so explicitly, so *"nobody sent it"*
is never confusable with *"nothing changed"*. And a closing file names the table
version it audited, because a shared artifact nobody re-reads is the same
artifact as no artifact: their flag table said `-v`/`--version` with **no `-V`**
for a full round while every version probe we shipped sent `-V`, and a rejected
flag exits non-zero, which every probe reads as *"the tool is not installed"*.
**The document was right. Nobody looked at it against the code.**

### `[BOTH]` S-11 — Every row is a test, and every defect found becomes a regression test

A documented limit that nothing asserts is a **comment**, and this protocol's
whole history is comments that were true when written and silently stopped being
true. So:

**Each row in the command table is backed by a test in its owner's suite**, named
so the row can cite it. The row says `-t` accepts `1..<track count>`; a test
asserts the boundary and one past it. If no test exists, the row's status is
**`documented-untested`** — which is honest, and which the audit counts
separately from `verified`, because *"we wrote it down"* and *"we checked it"*
are different claims and this protocol has confused them before.

**Every defect found at this seam gets a regression test in the same change as
the fix.** Not the next release, not a follow-up issue — the same change. Both
projects already hold this rule internally; S-11 makes it a *seam* obligation, so
a fix on one side is verifiable from the other side's file rather than taken on
trust.

**The regression test names the round that found it.** A future reader tracing
why an assertion exists lands on the correspondence rather than on a commit
message, and the finding keeps its provenance. `-V` would today be
`test_cyanrip_version_flag` citing round 7; the `-t 17=` rip-killer would cite
its own.

**What each side reports every round:** how many rows are `verified`, how many
`documented-untested`, how many `not-probed`, and **which regression tests were
added since the last round**. Three numbers and a list. A round where all three
numbers are unchanged and the list is empty is a round where nothing was checked,
and it should be visible as that rather than as silence.

### `[BOTH]` S-12 — An error code that does not distinguish anything is a defect, not a datum

Recording an exit code satisfies S-7. It does **not** make the code *useful*, and
those are different bars. **A code that is the same for every failure carries
almost no information** — knowing "it exited 1" tells a caller that something went
wrong, which it already knew from the fact that nothing was produced. The
maintainer's framing, and it is the right one: *an error code that means nothing
is only ten percent valuable.*

So every row's `on a bad value` cell is graded, not merely filled:

| grade | means |
|---|---|
| **usable** | the code, or the code plus a machine-matchable message, identifies **which** failure this is, distinctly from the others |
| **generic** | the code is shared with unrelated failures. **Flag it as something to fix** — this is a defect row, not a documented behaviour |
| **absent** | no code at all, or a code contradicted by the message |

**A `generic` grade is an action item on the side that owns the binary**, and it
stays visible in the table until it is fixed or explicitly accepted with a reason.
It does not quietly become "documented".

**Why this is at the seam and not internal to each project.** A caller cannot
recover differently from failures it cannot tell apart. Every automatic
behaviour a consumer might want — retry this but not that, re-read at a lower
speed, surface *this* sentence to the user, fail the rip versus drop one flag —
requires distinguishing the cause, and a shared exit code forecloses all of them.
The `-V` case is the sharpest version: a rejected flag exits non-zero, and every
probe read non-zero as *"the tool is not installed"*, because nothing in the code
said which of the two it was.

**Where a message is the distinguishing part rather than the code**, that is fine
and it is recorded as such — but the message then becomes contract surface, and
S-11's test asserts on it, so it cannot be reworded freely.

### `[BOTH]` S-13 — A round's close conditions are fixed at its lap 1 and cannot grow

A criterion discovered later belongs to the **next** round, unless it is a
regression in the build under test.

Measured from round 7's own record, which is the only reason this is a rule and
not a preference:

| | round 5 | round 6 | round 7 |
|---|---|---|---|
| laps to close | 1 | 1 | **39** |
| trial builds declared | 1 | 1 | **10** |
| pre-releases shipped inside it | 0 | 0 | **8** |
| releases produced | 1 | 1 | **1**, `+platterpus.5`, after the round closed |

**Nothing in round 7 was bad work.** It found a memory disclosure into an
archival record, four segfaults, a gate that graded a crash as a clean refusal,
and a tarball build that could not name itself. It failed anyway, because it
had no closing condition that could not be extended — and the properties that
make the work good are exactly the ones that keep extending it. Without this
rule the finish line moves every time either side is thorough, and thoroughness
is the one thing neither side will give up.

### `[BOTH]` S-14 — A finding is fixed within the round, and is never a blocker by being real

**v7 replaces the first half of this rule**, *"a finding defaults to the next
round"*, with `PROTOCOL.md` v7's R3 (round 30, D4): every defect a round finds
that can be fixed without a drive, the other side's code, or the operator's
decision is fixed and landed before that side's closing lap, and ships in
that side's next release (v8). A lap lists only what could not be fixed that
way, each item with why and whose it is.

**The second half stays.** A fix never holds the verdict on the build that was
tested. Promoting a finding to blocking requires naming **what it breaks in
the artifact under review**; *"it is a real defect"* is an argument for fixing
it, never on its own for holding a release.

None of round 7's findings made the reviewed pin unsafe; they made the *next*
build better. Every one was promoted to a blocker by reflex. That is what the
second half stops, and it is why the first half could change without it.

### `[BOTH]` S-15 — The agreed build under test does not move for the rest of the round

Unless it is found unsafe. Fixes land past the pin within the round (R3, S-14)
and ship in that side's next release (v8); the next round reviews them. A trial
build, when one is agreed, is named apart from it, in `HANDSHAKE-TEST-PIN`.

A pin that moves whenever something is fixed guarantees that the hardware
evidence is always about a build nobody is reviewing any more — ten trial builds
in one round, each invalidating the evidence gathered against the last.

### `[BOTH]` S-16 — Questions carry a target, and a questions section may be empty

`BLOCKING` or `NEXT-ROUND`, and `BLOCKING` must satisfy S-14.

The return-file spec *requires* a questions section, so every lap manufactures
roughly five new open items by construction and a round cannot converge faster
than it invents work. **"No questions" is a complete section.**

### `[BOTH]` S-17 — A round names its artifact before it opens

Platterpus's rule, offered in round 7 and accepted in lap 38 as **stronger than
S-13**, which is worth recording because the two look similar and are not.
S-13 freezes the *conditions*; S-17 fixes the *evidence those conditions are
about*. Round 7's evidence was "a rip", which is not a thing anyone can be
finished with, and the ten pins followed from that rather than from the
criteria.

### `[BOTH]` S-18 — A pre-commit to the close binds

A lap may declare *"our next lap is `GO` unless X"*, naming X. It binds.

It costs nothing and it is the only thing that stops the reflex to find one
more thing — a reflex that is otherwise unbounded, because there is always one
more thing and both projects are built to find it. Neither side used it until
round 7 lap 36; both used it in laps 36–37 and the round closed.

**S-18's content has been in force since round 7 and its NUMBER is new in v5.**
Said plainly because minting a number for an agreed rule is still minting, and
§5's *"a rule you have not implemented is not a rule you may cite"* cuts both
ways: cite it by number only once both sides ship this version.

### `[BOTH]` S-19 — A close condition that names a filing names the repository and path it is filed in

Platterpus's rule, in its round 39 lap 6 S29(e)'s words, from its S11, which
cyanrip's lap 7 S4 agreed. Round 39's G5 said *"filed beside the June logs"*
and named no repository; cyanrip looked for the file in its own evidence
manifest, and it was in Platterpus's `output_reference/`.

### `[BOTH]` S-20 — A test or rig script names no round, release or build in what it writes, unless that name is read from the run

Platterpus's rule, in its round 40 lap 4 S21(b)'s words, which cyanrip's
round 41 lap 1 S21 accepted as written: *"a name typed for one round becomes
a false statement in the next."*

### `[BOTH]` S-21 — What either side generates goes in one folder, and nothing removes the person's music

Both programs put what they generate in one folder, `output-platterpus` in the
person's Downloads folder as the desktop names it: files to send in `bundles/`,
Platterpus's log and histories in `logs/`, each test run in its own folder in
`tests/`, a run's folder and its file carrying one UTC stamp. Nothing goes loose
in the home folder. Neither program, by an uninstall, a clean-up or a test,
removes the person's music, or a folder that holds it; a rip a test made goes
with that test's folder. What a clean-up may list is what one of the two wrote,
by a name both know, and it goes to the Trash, not away.

One file has a second copy outside that folder, on purpose: Platterpus's
`problems.txt`, its warnings, errors and crashes alone, is also in
`~/.local/state/platterpus`, where the desktop standard puts logs, so that a person
who empties Downloads does not lose them.

For cyanrip this binds the tools of its fork that a person runs. The ripper
itself writes where its caller tells it to and nowhere else, and makes no folder
in a Downloads folder of its own accord.

Platterpus's rule, in its round 48 lap 2 S40's words, on the owner's words of
2026-12-26; the second paragraph is cyanrip's, in its lap 3.

### `[BOTH]` S-22 — Every lap says where everything stands

Every lap says where everything stands, under Landmarks, Closed, New, Pending, Open,
Documents and Enforced. Every item open on either side's list is under Pending or
Open, with where it is, whom it is on by name, what closes it, and whether the other
side agrees. What was found since the sender's last lap is under New, and is a row of
its list first; what finished since is under Closed, with the documents changed for
it. Both lists are read when the lap is sent, from the branches of record, never from
memory. Every lap asks the other side to agree to every item, to bring its own
documents and list up to date, and to have its own tool refuse a lap of its own for
each of these; the answer names the check, or says when there will be one. An item
neither side can name a close for is decided or dropped in that round.

Platterpus's rule and its words, those above from its `docs/cyanrip-handshake.md`
§7.7n at `platterpus@d286a56e`, in place of the ones its round 48 lap 2 S41 gave. From
the owner's of 2026-12-26, *"every lap should check for open items, where they are,
who is responcible, and how we close them, and get an agreement from the other side,
every time, for all open items"*, and of 2026-12-27, *"well enforce all on our end
(and add anything we can that is not enforced yet) we can, and make sure laps ask they
be enforced on the other end as well."*

`docs/lap-format.md` §5 names each check that refuses a lap for it, among them the
parity record's unsettled regards, the other side's asks, and the lap's own findings.

Before a round opens, each side reads its own list and its own parity claims again,
each claim beside the code it rests on, and says in the file for which round it did.

### `[BOTH]` S-23 — Every lap has one form, and both sides' checkers read it before it is sent

`docs/lap-format.md`, the same file in both repos, gives a lap's header, its
sections, the language of its body, its words, and how a lap and a Full acceptance
run are tested. Each side's own checker holds its laps to it. Before a lap is sent
the other side's checker of the language has read it too, and the lap names the
commit of that checker.

From the owner's words of 2026-12-27: *"both sides to to align on lap/round
testing, formatting, language, etc. so make sure you work through that as well
before closing the round"*. By then the two checkers of the language gave one
answer on every lap of rounds 45 to 48, and yet no shared file held the language
or said how a lap is laid out, and each side had its own headings.

---

## 2. Rules binding Platterpus only

### `[PLATTERPUS]` P-1 — Every rip argv passes one chokepoint

`assert_metadata_lookup_disabled`. It refuses an argv lacking `-N` and validates
the `--consumer` tag. **Why cyanrip should care:** it is our guarantee that we
never trigger your interactive metadata prompt, which has no terminal to talk to
and would hang us both.

### `[PLATTERPUS]` P-2 — The rendering surface is pinned to plain text

Qt's default auto-detects HTML, so a captured line that merely *looks* like markup
is interpreted rather than shown. Swept across the UI, not spot-fixed. **Why
cyanrip should care:** it means we will render your output literally, so you never
have to escape anything for our benefit.

### `[PLATTERPUS]` P-3 — Parsers of your output never raise

Best-effort dataclass out, plus a `hypothesis` never-raises property test. **Why
cyanrip should care:** a log-line change degrades our parse; it does not crash the
GUI. That buys you room to move — it does not make a change free (see S-5).

---

## 3. Rules binding cyanrip only

### `[CYANRIP]` C-1 — The build identifies itself

`platterpus-fork` in the version banner's parenthetical, on `--version` *and*
every rip's logfile, with a `-dirty` marker when the tree is dirty. **Why
Platterpus should care:** a build tag names a commit, not what was built — two
golden references in round 6 carried banners naming commits three behind the pin.

### `[CYANRIP]` C-2 — Validate what you receive from us

Particularly the `-a` tag blob: it is one colon-delimited string carrying
user-edited and MusicBrainz-sourced text, and we hand it to you whole.

### `[CYANRIP]` C-3 — Bound what you emit

A pathological disc or a hostile tag producing an unbounded log line is our
GUI-thread problem and your log-integrity problem simultaneously.

---

## 4. What crosses the seam, with types

**This table is the point of the document.** A rule that says "validate the
inputs" without saying *which inputs and of what type* is satisfied by whoever
last read it. Every row names a direction, a type, and what must be checked.

### 4a. Outbound — Platterpus → cyanrip

| what | type | validated for | rule |
|---|---|---|---|
| device path | `str`, absolute path | exists; is a block device | P-1 |
| `-N` presence | flag | **required**; refuse the argv without it | P-1, S-2 |
| `--consumer` | `str`, `<name>/<version>` | no whitespace (would split into two argv words and record only the first); contains `/` | P-1 |
| `-a` tag blob | `str`, colon-delimited | no newline, no NUL (log forgery); bounded length | S-3, C-2 |
| `-t` track metadata | `str`, `n=<escaped blob>` | **its track number within the disc's real track count** — a `-t 17=` on a 16-track disc killed a rip in two seconds | S-1 |
| `-c` disc position | `int/int` | both ints; `number <= total`; drop the flag rather than lose the rip | S-1 |
| `-s` read offset | `int`, samples | within the drive's plausible range | S-1 |
| `-S` read speed | `int` multiplier | bounded; `0` means drive max | S-1 |
| any scripted argv | `list[str]` | the whole of P-1, re-entered by delegation | S-2 |

### 4b. Inbound — cyanrip → Platterpus

| what | type | validated / sanitised for | rule |
|---|---|---|---|
| exit code | `int \| None` | **tri-state**; `null` never written as `0` | S-7 |
| argv as spawned | `list[str]` | read off `Popen.args`, so it cannot drift from what the OS received | S-3 |
| stdout+stderr | `str`, merged | control chars flagged; length bounded head **and** tail; content verbatim | S-3, S-4 |
| log lines | `str`, per-line | parsed by named-group regex, never column index; parser never raises | P-3 |
| version banner | `str` | classified **tri-state** — fork / stock / **not determined**; an unrecognised tag is never reported as either | C-1 |
| build tag | `str` | `-dirty` respected; keyed on the fork *id*, never on a pinned sha | C-1 |
| per-track CRCs | `str`, hex | shape-checked; an all-zero CRC is **not** a match | S-3 |
| durations | `MM:SS.FF`, CD frames | **not** ms, **not** cs — this shape changed upstream and was misattributed to the fork | S-5 |
| fatal messages | `str` | matched from **published format strings**, not a hand-maintained list | S-5 |
| anything rendered to a user | `str` | plain text, never auto-detected markup | P-2 |

### 4c. Types that are neither side's

| what | type | who validates | why it is listed |
|---|---|---|---|
| album / track titles | `str`, arbitrary Unicode | **both** | from MusicBrainz. May contain `<`, `&`, `:`, `/`, newlines. Each side must survive them independently — S-6 |
| the disc itself | physical | neither | the only thing in this system neither of us can validate, which is why every claim about it is measured rather than assumed |

---

## 5. Conformance

State the version and which tags you implement:

```
SEAM-RULES-VERSION: 13
IMPLEMENTS: BOTH(S-1..S-23) PLATTERPUS(P-1..P-3)
```

A side claiming `BOTH` claims all twenty-three. Partial conformance names the gaps
explicitly — **a rule you have not implemented is not a rule you may cite.**

**That last clause is why v5 exists.** S-13 through S-17 were agreed in round 7,
lap 38 recorded that they *"become BOTH(S-13..S-17) at seam-rules v5 in round
8's first lap"*, and that never happened. Both projects then cited them by
number through rounds 8, 9, 10, 11, 12 and 13 — against a shared spec that
defined S-1..S-12 and a conformance block that said claiming `BOTH` claimed
twelve. Five rounds of correspondence rested on numbers this file did not
assign, and the rule forbidding exactly that is in this section.

**v6 changes one table and nothing else.** S-13's round-7 column was measured
while the round was open, at lap 37. Round 7 closed `GO` at lap 39 and produced
one release, `+platterpus.5`. A version-frozen file keeps a present-tense figure
until the next bump, and this is that bump.

**v7 changes S-14, and S-15's sentence on fixes to agree with it, and nothing
else**, to match `PROTOCOL.md` v7's R3 and R4, since the two stated one rule
twice and a change to one would otherwise leave the other contradicting it.
Agreed in round 30: D4 of cyanrip's release-cycle proposal, accepted in
Platterpus's lap 4 S21, whose `CLAUDE.md` changes in the commit that lands this
file, and S-15 by Platterpus's lap 6 S20. Round 30's laps declare
SEAM-RULES-VERSION 6; v7 binds from round 31, as PROTOCOL v7 §15 says.

**v8 changes S-14's and S-15's sentence on where a fix ships, and nothing
else**: *"in the release the close authorises"* becomes *"in that side's next
release"*, to match `PROTOCOL.md` v8's R3 and R4, since from v8 a close
authorises no release (E2, E6). Agreed in round 31: cyanrip's lap 1 E6,
accepted in Platterpus's lap 2 S10. Round 31's laps declare
SEAM-RULES-VERSION 7; v8 binds from round 32, as PROTOCOL v8 §16 says.

**v9 corrects three statements and changes no rule**: S-8's 41-versus-18 gap,
which `seam-commands.md` §1b closed in round 35; S-9's `-I`/`-J` example,
whose outcome cyanrip's probe has recorded; and §4a's `-t` row, which called
track metadata a track selection of type `int`. Proposed in round 41:
cyanrip's lap 1 S26, with `PROTOCOL.md` v10. Round 41's laps declare
SEAM-RULES-VERSION 8; v9 binds from round 42, as PROTOCOL v10 §18 says.

**v10 adds S-19 and S-20 and changes no other rule.** Each is Platterpus's,
in the words of the lap that proposed it, and cyanrip accepted each in a
lap: S-19 in round 39 (Platterpus's lap 6 S29(e), cyanrip's lap 7 S4), and
S-20 in round 41 (Platterpus's round 40 lap 4 S21(b), cyanrip's round 41
lap 1 S21). Neither was written here until now (Platterpus's TASKS R229).
Their numbers are new in v10, so, as for S-18, cite them by number only once
both sides ship it. Proposed with `PROTOCOL.md` v11 in cyanrip's round 43
lap 1 S18. Round 43's laps declare SEAM-RULES-VERSION 9; v10 binds from
round 44, as PROTOCOL v11 §19 says.

**v11 corrects two names and S-15's heading, and changes no rule.** S-13's
*pin under review* is the build under test; its table's and S-15's *test
pins* are trial builds, the builds `HANDSHAKE-TEST-PIN` names; S-15's heading
names the agreed build under test, and its rule says a trial build is named
apart from it. Platterpus's round 44 lap 8 S16 asked for one name per thing;
cyanrip's round 45 lap 3 S18 proposed the list with `PROTOCOL.md` v13, and
Platterpus's lap 4 S16 accepted it. Round 45's laps declare
SEAM-RULES-VERSION 10; v11 binds from round 46, as PROTOCOL v13 §21 says.

**v12 says which version a lap binds, and changes no rule.** The version a lap
binds is the one its declared protocol names (`PROTOCOL.md` v14 §22). Each *"vK
binds from round M"* above means the laps of round M that declare the protocol
naming vK. §5's example gives this version, where it still read 10. cyanrip's
round 46 lap 7 S6 proposed it with `PROTOCOL.md` v14, and Platterpus's lap 8 S3
accepted it.

---

**v13 adds S-21, S-22 and S-23 and changes no other rule.** The first two are
Platterpus's, proposed in its round 48 lap 2, S40 and S41, on words the owner gave
both sides on 2026-12-26, S-22 in the later words it gives. S-23 is cyanrip's, in its
round 48 lap 5, on the owner's words of the day after. Their numbers are new in v13,
so, as for S-18, cite them by number only once both sides ship it. Proposed with
`PROTOCOL.md` v15 in cyanrip's round 48 lap 3. A lap binds the version its declared protocol names, so v13 binds the
laps that declare 15.
