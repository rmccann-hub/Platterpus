# UX design principles — trust-first CD ripping

**Status:** living guidance (2026-06-28). Distilled from three independent
deep-research reports on *why Exact Audio Copy made bit-perfect ripping usable*
and how to design a modern ripper (provided as research input this session).
This is the **why** behind Platterpus's UX decisions and the bar new features
are held to. Companion to [`architecture.md`](architecture.md) (the *how*).

## The core thesis

EAC's breakthrough was **not** minimalism — consumer rippers (iTunes, Windows
Media Player) were always fewer clicks. EAC won a *different* job: letting an
ordinary person on ordinary hardware produce a rip they could **defend as
correct**, without auditioning every track. It did that by turning hidden
hardware problems (jitter, caching, C2 reliability, read offset, pregaps) into a
**guided workflow, visible status, and auditable logs**.

So the north star for Platterpus is the same as the maintainer's
("good music, good cover image, good everything" + *prove it*):

> The user's real goal is not to *finish* the rip — it's to **know whether the
> result can be trusted**. Treat trust as a first-class UI object, not a backend
> detail.

EAC's own weaknesses are equally instructive — and are things to *avoid*:
its defaults could still be unsafe (burst mode), its learnability lived
*outside* the app (no official docs; a community wiki was effectively required),
and important settings were scattered across many dialogs.

## The principles (and how Platterpus measures up)

1. **Make verification first-class and legible.** Show trust states — *Verified
   / Secure-but-unverified / Suspicious / Inaccurate / Aborted* — in the main
   workflow, with the "why" one click away. *Platterpus:* ✅ the colour-coded
   verdict banner + AccurateRip/CTDB, one honest `confidence ≥ 1` rule shared by
   every surface.
2. **Default to the safest true path.** If the promise is bit-perfect, the first
   rip after install must already be on a defensible path; never let the fast
   mode masquerade as the trustworthy one. *Platterpus:* ✅ secure by default;
   tracks that don't match AccurateRip are automatically secure-re-ripped
   (`-Z 2` by default — an *agreement* count, so three identical reads) since
   0.4.9 — no opt-in needed; the count is a Settings spinner (0 disables), and the
   ceiling on reads is `-r` (`max_retries`, default 5), which must exceed it.
3. **Progressive disclosure, two axes.** Defer advanced controls by *task phase*
   (setup → rip → verify) and by *expertise* (basic → advanced → forensic) — but
   the beginner path must still produce a trustworthy result. *Platterpus:*
   ✅ first-run wizard + **goal presets** ("Fast Verified" / "Archival Exact" /
   "Portable" — gap #1, shipped 2026-06-28, 0.4.0).
4. **Outcome-oriented terminology.** Lead with the *effect*, then the term:
   "Drive caches audio — needs slower secure reads," not "Cache defeat."
   *Platterpus:* ✅ goal presets + the format/verdict labels already lead with
   the effect; the two remaining jargon-first surfaces (overread, the
   drive-setup cache verdict) were reworded effect-first (gap #5, 2026-06-29).
5. **Localize failure.** Report the exact time positions of anomalies and let the
   user play them back; for every error say *what happened / what it means for
   the output / what the software already tried / what to do next*. *Platterpus:*
   ⚠️ partial — we surface per-track status; no timestamp-level playback (gap #3).
6. **Two logs, always — and tamper-evident.** A human-readable narrative *and* a
   machine-readable structure. *Platterpus:* ✅ human log + the EAC-layout
   renderer, **plus** the per-rip `.platterpus.json` (the machine-readable log,
   gap #2 — shipped 2026-06-28; it embeds this session's log so one file is a
   self-contained debug record, 0.4.2). **The machine-readable log also makes a
   rip *comparable across time*:** because it records every track's checksum,
   `rip_compare` can diff a re-rip against a prior rip of the same disc and catch
   a track that silently changed — the thing a stateless per-rip tool otherwise
   can't see (2026-07-09). A `.platterpus.json` isn't just a record; it's the
   memory the app itself lacks.
7. **Per-drive profiles, keyed by stable hardware identity.** Separate
   learned-once drive facts (offset, cache, C2) from per-disc session state, with
   *provenance + confidence* on each detection. *Platterpus:* ✅ a drive-profile
   ledger (`drive_profiles.py`, 2026-06-29) keyed by a stable fingerprint
   (WWN → serial → vendor/model) records each offset's source + confidence and
   shows it as a trust line, and guards the identical-drive / offset-disagreement
   cases. It is a **record/display/guard layer** — the GUI's own offset override
   (`Config.read_offset`, passed to cyanrip as `-s N`) is the **sole** offset
   authority (KDD-23, tightened by the 0.4.19 offset-gate fix); a
   `~/.config/whipper/whipper.conf` left over from older versions is not read
   at all (until 2026-09-24 it was shown as a reference only, never applied);
   *applying* a remembered offset per drive is the deferred, hardware-gated
   piece.
8. **Metadata = reviewable suggestions, not truth.** Auto-fetch and prefill;
   surface confidence/disagreement; never force manual tagging nor silently
   accept a low-confidence match. *Platterpus:* ✅ MusicBrainz pick + editable
   track table.
9. **Documentation lives in the product.** Tooltips, in-context term
   explanations, log explanations — community guides are *supplemental*, not the
   happy path. *Platterpus:* ✅ in-app User Guide + tooltips.
10. **Accessibility from the start.** Accessible names on every control, keyboard
    access to every action, status conveyed by **text/symbol, never colour
    alone**, focus-safe live updates. *Platterpus:* ✅ (names pass 0.4.4; the
    remaining half — the full keyboard-reachability sweep + focus-safe live
    announcements — shipped 2026-07-21): every status/verdict surface, field,
    and button carries an accessible name; trust is text + symbol, never colour
    alone; menus **and every prominent button** have mnemonics, unique within
    each menu, submenu and right-click menu (`tests/test_ui_conformance.py`); every
    affordance is keyboard-reachable (tab-focusable copyable disc IDs,
    keyboard-followable links, keyboard-selectable fix commands); and the live
    surfaces (rip status by phase, verdict banners, CTDB, re-rip comparison,
    disc identification, wizard steps, install rows, Settings validation)
    announce via `ui/accessibility.py` — Qt's announcement events, spoken
    without ever moving focus (`docs/architecture.md` §3.8 is the pattern's
    home). *Honestly held caveat:* proven headless (offscreen) + by regression
    tests; a **live screen-reader session (e.g. Orca) on real hardware hasn't
    run yet** — that confirmation is hardware-gated.

## Gap backlog (ranked) — tracked in [`TASKS.md`](../TASKS.md)

The reports converge on six things Platterpus does **not** yet do. Ranked by
user impact ÷ effort:

| # | Gap | Why it matters | Rough size |
|---|---|---|---|
| 1 | ✅ **Goal presets** ("Fast Verified" / "Archival Exact" / "Portable") (`goal_presets.py` + the Settings Goal combo; 2026-06-28) | Anchors all config to user *intent* instead of asking novices to reason about abstract toggles first (EAC's "accuracy vs speed" was this, bluntly). | M |
| 2 | ✅ **Machine-readable (JSON) log** beside the human one (`platterpus.rip_report` → `<name>.platterpus.json`; 2026-06-28) | Powers QA, re-verification, repair tooling, support; "two outputs every time." | S–M |
| 3 | **Timestamp-localized anomalies + one-click playback** of flagged regions | The single most "friendly to demanding users" EAC trait — review only where confidence broke, not the whole disc. | M (HW-gated) |
| 4 | ✅ **Accessibility pass** (names pass 0.4.4; keyboard-reachability sweep + focus-safe live announcements via `ui/accessibility.py`, 2026-07-21) | Accessible names, keyboard coverage, non-colour-only status, focus-safe live updates. Reports rank this the #1 modern gap. *Hardware-gated fraction:* a live screen-reader (Orca) session on the real rig. | S–M |
| 5 | ✅ **Outcome-oriented wording** across Settings/labels (overread + drive-setup cache verdict reworded effect-first; 2026-06-29) | Cuts the learning cost without removing the precise term. | S |
| 6 | ✅ **Drive profiles keyed by stable fingerprint** + detection provenance/confidence (record/display/guard ledger shipped 2026-06-29; per-drive offset *application* deferred as hardware-gated — KDD-23) | Identical-drive collisions and silent wrong-offset rips are the classic *state* bugs (EAC hit exactly this in 2007). | M |

**Status:** gaps #1 and #2 shipped 2026-06-28, #5 on 2026-06-29; #6 shipped 2026-06-29 (the
record/display/guard ledger; per-drive offset *application* deferred as
hardware-gated); #4 is ✅ complete (names pass 0.4.4; the keyboard-reachability
sweep + focus-safe live announcements shipped 2026-07-21 — see principle 10 and
`docs/architecture.md` §3.8; the one honestly-held remainder is a live
screen-reader session on real hardware, which only the rig can prove). Only #3
(timestamp-localized anomalies + one-click playback) is untouched — it is
hardware-gated (needs real anomaly-bearing rip output to write a position-level
parser against, and a real FLAC + CC0 sample to validate playback).

**2026-11-25 (the audit, `docs/eac-parity.md` Part H).** #6's deferred half shipped: the
read offset is applied per drive and checked every rip (`read_offset_check.py`). #3's parser
half is done: since the fork's `.25`, positions are read into the report's
`disc.error_positions` (`error_positions.py`). What is left of #3 is the log wording (TASKS
R44) and showing and playing the positions (R205). Other rippers' interface features the
survey found (rip on insert, a manual release search, a disc-ID submit link, two drives)
are decided in Part H.6 and ordered in `TASKS.md`.

## Conformance target: WCAG 2.2 AA — audited 2026-08-14

**Why this doc and not a new one.** The maintainer commissioned a UI/UX &
accessibility standards review and asked for an audit "so we do not regress".
This is the home the rule already had — principles, gaps, the bar for new
features — and `CLAUDE.md`'s last-resort rule says a new file must name the
homes it rejected. Considered and rejected: a new `accessibility.md`
(duplicates principle 10 and this backlog one screen away, and *"a second doc
that duplicates a home is worse than one long home"*); `docs/testing.md` (the
enforcement lives there by reference, but the *principle* is UX); `CLAUDE.md`
(one convention graduated there — the rest is too long for the always-loaded
file).

**The target is WCAG 2.2 AA**, now also ISO/IEC 40500:2025. It back-ports to
every law referencing 2.1, and its six new A/AA criteria are exactly the ones a
dense editable grid fails. Not WCAG 3.0 — still a Working Draft, years from
Recommendation; track it, do not build to it.

### What transfers, and what does not

The review targets **web** line-of-business apps. Platterpus is **desktop Qt**,
so roughly half of it does not apply and is deliberately *not* claimed:
`scroll-padding-top`, `appearance: base-select`, `<input type="date">`
divergence, reflow to 320 px, TV overscan safe areas, `role="grid"` vs
`<table>`. Ticking those boxes would make the conformance claim worthless.
**Say which half you are claiming.**

### Audited, and the result

Measured 2026-08-14 by reading the source and *calling* the real functions —
not by inspection. Enforcement is `tests/test_accessibility_standards.py`,
one test per row, because a passing state with nothing holding it decays
silently and *a comment where a check belongs is not a fix*.

| Criterion | Level | Result | Held by |
|---|---|---|---|
| **1.4.1 Use of Color** | A | **pass** — every verdict level carries `✓` / `⚠` / `ⓘ`; colour is reinforcement | test calls the real `accuraterip_verdict` across five branches and requires distinct markers per level |
| **2.1.4 Character Key Shortcuts** | A | **pass** — zero single-key shortcuts; all three go through `main_window.standard_shortcut()`, which asks Qt for a `QKeySequence.StandardKey` and falls back to a modifier-bearing literal when Qt supplies none | source sweep, with a floor asserting the sweep reaches the package *and* finds shortcuts at all; plus `test_every_fallback_carries_a_modifier`, so the fallback cannot reintroduce a bare letter; plus (2026-09-27) a **rendered** walk of every action in every menu, submenu and the disc panel's right-click menu, which reads the shortcuts Qt actually bound — a bare key set through `QKeySequence(Qt.Key…)` passes the source sweep and fails this one (revert-probed) |
| **3.2.6 Consistent Help** | A | **pass** — one Help menu, platform Help key | a test holds both |
| **4.1.3 Status Messages** | AA | **pass** — `ui/accessibility.announce()`, used, and it does not `setFocus()` | a test holds the no-focus half, which is the part that gets lost |
| **2.5.8 Target Size** | AA | **pass** for our explicit sizing (24 px floor) | sweep over `setFixed/MinimumHeight/Width` |
| **2.4.7 Focus Visible** | AA | inherited from the Qt style | not ours to break; not claimed as verified |
| **3.3.8 Accessible Authentication** | AA | **n/a** — no authentication anywhere | — |
| **1.4.3 / 1.4.11 Contrast** | AA | **not yet measured** | honest gap; needs a rendered-pixel check, below |

**2.1.4 is worth naming.** The review calls it *"the criterion most often missed
on Excel-like grids"* — a bare letter shortcut fires while a speech-input user
is dictating. We pass by construction today; the test is what keeps it true the
first time someone reaches for `setShortcut("R")`.

### The numbers, so sizing stops being taste

- **24×24 px** absolute floor (WCAG 2.5.8 AA).
- **44×44 px** for anything that **commits** — Start rip, Cancel, Force stop.
  Matches Apple HIG 44 pt and WCAG 2.5.5 AAA; MIT Touch Lab puts a fingertip at
  16–20 mm, far above 24 px.
- Qt sizing from the platform style is the *user-agent control* exception — but
  **the moment we set an explicit height we own it**, which is why the sweep
  checks our own calls and nothing else.

### Still open

1. **Contrast measured, not assumed** — 4.5:1 text / 3:1 non-text, from rendered
   pixels rather than from the palette we hope is applied.
2. **Greyscale + CVD pass** — ~8% of men have red/green CVD. The verdict banner
   passes by construction; the *track table* cells have not been checked in
   greyscale.
3. **Forced-colors / High Contrast** — status carried by a background colour
   vanishes under it. `_banner_style` sets `color:`, which survives; the
   validation-error border (`border: 1px solid …`) needs checking.
4. ~~**Committing actions measured against 44 px**~~ — **closed 2026-12-05**
   (TASKS R224). One shared constant, `ui.accessibility.COMMIT_HEIGHT_PX`, sizes
   every button that commits: **Start rip**, **Cancel** and **Force stop**
   (`ui/rip_controls.py`), the ripper picker's install buttons and Run tests'
   **Run**. `tests/test_accessibility_standards.py` sweeps every use of it
   (`test_a_COMMIT_size_is_at_least_44px`), refuses a window that keeps its own
   copy (`test_no_window_keeps_its_own_commit_height`) and measures the three
   rip buttons on the built widget (`test_the_rip_buttons_are_44px_tall`).

Items 1 to 3 are tracked together as TASKS R225 (2026-11-25).
5. ~~**The remaining scroll areas**~~ — **closed 2026-08-14.** Both rules are now
   applied by *sweep* rather than per widget, and the sweep is a test
   (`tests/test_scroll_guards.py::TestTheRuleIsAppliedEverywhere`) with two
   ratcheted allowlists. Newly guarded: the **read offset** in drive setup (the
   control the rule was written for — it becomes cyanrip's `-s`), the drive
   combo on the main window, and the host-setup and uninstall result panes.
   `rip_progress` keeps its own append path deliberately: its pane sits in a
   non-current tab where Qt leaves `maximum()` stale, so it tracks follow-state
   across appends instead — a superset of the shared helper, and a test holds
   that claim true so the exemption cannot outlive its reason. Diagnostics and
   the file viewer `setPlainText` once and never append, so neither rule applies.

### Moved from `CLAUDE.md` (2026-09-26): Accessibility is a code convention — the convention in full

*Verbatim from `CLAUDE.md` at `f5305a7` (Code conventions, the accessibility bullet), moved here when that file was trimmed to its rules and pointers. Inside it, “here” and “this file” mean `CLAUDE.md`, and “above” / “below” mean the neighbouring entries of that section.*

**Accessibility is a code convention, not a polish pass — target WCAG 2.2 AA.** Full audit, the numbers, and what does *not* transfer from web guidance live in `docs/ux-design-principles.md` → *Conformance target*; enforcement is `tests/test_accessibility_standards.py`. The three that bite in code review: **(1) status is never colour alone** — every level carries a marker (`✓`/`⚠`/`ⓘ`) because ~8% of men have red/green CVD and a greyscale screenshot or a forced-colors theme drops hue entirely; **(2) no single-character keyboard shortcuts** — use `QKeySequence.StandardKey` or add a modifier, because a bare letter fires while a speech-input user is dictating (WCAG 2.1.4, the one the standards review names as most-often-missed); **(3) an explicit size is a size you own** — Qt's platform-style default is the user-agent exception, but `setFixedHeight(20)` forfeits it, so ours are held to a 24 px floor and 44 px for anything that commits. And the rule that generalises them: **a gesture must never change a value** — a scroll over a spin box that edits it is a data-integrity defect here, not an annoyance, because those controls are calibration that reaches cyanrip's argv and a nudged read offset rips the next disc wrong with a clean-looking log (`ui/scroll_guards.py`, 2026-08-13).

## Terms both projects use

**One name per thing, in the app, in our documents and in the fork's** (the
owner, 2026-12-04: *"be consistent on your wording vs what is in the app vs what
is in cyanrip fork, it should all align for everything"*). Where users see a
thing, the app's clearest on-screen word is its name; where an on-screen word
read wrong ("Tested build" for the approved build, beside "Build under test"),
the clearer one replaced it. Everything else says the same word: labels, the
User Guide, the rip report, log lines, our documents and our laps. The fork is
asked to hold the same list in its tree (our round 45 lap 1).

**The Avoid column is enforced.** `tests/test_terms_both_projects_use.py` parses
this table and refuses each avoided word in every string the app shows and every
live document; records keep what they said (sent laps, `docs/archive/`, the
session log, the CHANGELOG's released sections), and quotes and inline code are
quotes. A new row here is a new rule there. Program names (`PIN_UNDER_REVIEW`,
`drivecap.txt`, `HANDSHAKE-TEST-PIN`) are not words a reader is told, and keep
their spelling.

| Term | What it means | Where users see it | Avoid | The fork's word today |
|---|---|---|---|---|
| **approved build** | The cyanrip fork build this version of Platterpus installs and accepts by default: the one a closed handshake round approved (`fork_source.FORK_PIN`; `.35`, commit `1280aa4`, today). | Tools → Setup & Updates… (*Approved build:*), Help → About Platterpus… (the *Approved build* row), the ripper offers, each rip report's ripper line | `tested build`, `default build`, `pinned build`, `approved pin`, `production pin` | "the pin", "approved pin" |
| **build under test** | The build an open handshake round is testing, before it is approved (`fork_source.PIN_UNDER_REVIEW`; `.37`, commit `a815ed3`, in round 44). This Platterpus accepts it, and a rip made with it records its ripper as not yet approved. | Help → About Platterpus… (the *Build under test* row; status *Being tested, not approved yet*), the ripper offer (*still being tested*); test scripts name it with `expect-ripper-under-test` and `install-ripper (under-test)` (renamed outright on the owner's word of 2026-12-04, no old spelling kept) | `build under review`, `pin under review` | "build under review", "candidate" |
| **trial build** | A build both projects chose for one round's hardware session only: not a release, never approved, never the approved build (the protocol's `HANDSHAKE-TEST-PIN`; none in use since round 21). | Help → About Platterpus… (status *Trial build, not a release*), the ripper offer, the rip report's approval line | `test pin`, `test build` | "test pin" (seam rule S-15 uses it for the build under test; our round 45 lap 1 proposes the split, the owner's choice of 2026-12-04) |
| **Full acceptance run** | The *Full acceptance* test at its Full size: every section in order, then the other reference-disc tests and the disc swaps, about 14 to 23 hours at the project test rig's recorded speed plus the time taken to swap discs (the Run tests list works it out from the script, at the drive's own speed once it has one), and the one run that counts as evidence toward a version or a handshake close. *Standard acceptance* and *Quick acceptance* are its shorter cuts; *Full* alone is a run size. | Tools → Advanced → Run tests… (the test list; *Not evidence: only the whole Full acceptance run is*) | `Full run`, `round's run` | "full run", "the round's run" |
| **Repeat rips** | The *Repeat rips ×5* test: five whole-disc rips on the defaults, every track verified in each, each track's CRC the same in all five. *The five-rip run* says the same. | Run tests (the test list) | — | "repeat rips" |
| **Disc census** | The *Disc census* test: what one disc declares, and the drive's read-speed cap with it, with no audio read. | Run tests (the test list) | — | "census" |
| **read-speed cap** | The fastest the drive says it will read, on its capabilities page (MODE SENSE 2Ah) and in GET PERFORMANCE. The drive moves it by itself; Platterpus never sets it. The tests that measure what moves it are *Read-speed cap* and *Read-speed cap, damaged disc* (called "Drive cap" until the owner's "Rename to 'Read-speed cap'" of 2026-12-04; their files keep the program names `drivecap.txt` and `drivecapdamaged.txt`). | Help → Report this drive (*Read-speed cap:*); Run tests (the *Read-speed cap* tests, the Drive tests and Damaged disc bundles, and the Full acceptance run's X and Z sections) | `read cap`, `speed cap`, `drive cap` | "read cap", "drive cap", "read-speed cap" |
| **tray lock** | cyanrip's `--lock-tray`: asking the drive to refuse to give up the disc while it reads; cyanrip says whether it holds in its *Tray lock:* line. | Help → Report this drive (*Tray lock:*), the rip log | — | "tray lock" |
| **secure re-read** | cyanrip's `-Z`: reading a track again until enough reads agree, reported in its *Secure re-read:* row. Settings → *Extra matching reads* sets how many must agree. | Settings, the rip plan, the rip log, the EAC-layout log | — | "secure re-read" |
| **securing pass** | Platterpus's second cyanrip run after the album pass: only the tracks that need it, each alone, with secure re-read on. A re-read is kept only when it is the better read. | The rip report, the EAC-layout log | — | "securing pass" |
| **AccurateRip** | The database of other people's rips that a rip is checked against, and its checksums. Spelt in full; the short spelling older builds printed is quoted in code only. | The disc and track panels, the rip report, the rip log | `Accurip` | "AccurateRip" in `.37`'s output; its README's `-f` row still says "AccuRip DB entry" |
| **rip report** | Platterpus's own report of one rip, rendered and as JSON, written into the album folder. | The rip pane, Report bundle | — | "the rip report" |
| **diagnostics record** | cyanrip's `-j` JSON file about one run of it. | The rip report (what became of each record) | — | "diagnostics record" |
| **report bundle** | The single file of one rip's logs, report and checks, never audio, that the rip pane's *Report bundle* button shows in its folder, ready to attach to a message. | The rip pane (*Report bundle*), Tools → Uninstall Platterpus… | `support bundle` | "bundle" |
| **test bundle** | The single file a test run leaves (*Send this one file*), carrying every rip's report bundle, the transcript and the run's report. | The message when Run tests or a test script finishes | `session bundle`, `acceptance bundle`, `evidence bundle`, `run bundle` | "the bundle" |
| **Setup & Updates** | The window at Tools → Setup & Updates…: the app, the ripper build, the dependencies and the drive. Menu paths are spelt as `ui/main_window.py` builds the menus, held by `tests/test_help_documents_the_menu.py`. | The Tools menu | `Setup center` | "Setup & Updates" |
| **Run tests** | The window at Tools → Advanced → Run tests…: the pre-built tests, combinations and test scripts. It replaced *Run acceptance test…* (TASKS R188); a path to that item is refused by the menu test above. | The Tools menu | — | "Run tests" |
| **burn** | Burn means writing a disc, and nothing else (the owner, 2026-11-11); held by `tests/test_burn_means_writing_a_disc.py`. | Nowhere: Platterpus writes no discs | — | the same rule |

## The bar for new features

Before a rip-related feature is "done," ask: does it make trust **more visible**,
keep the **safe path the default**, and explain failure in the **four layers**
(what / meaning / tried / next)? If a feature needs a wiki tour to use, it isn't
finished — put the explanation *in the product*.

---

*Last updated for Platterpus v0.7.133.*
