# Manual & release testing

> **Who this is for.** The maintainer running a full pre-release check, and the
> external testers coming on board. These are the validations that **can't run
> in CI** — they need a real CD + drive, a desktop session, or a maintainer
> credential.
>
> **Just want to test the release that's in your hand?** Follow
> [`rig-session.md`](rig-session.md), the current run sheet, and run
> **Tools → Run tests…** in the app, which keeps everything a
> run makes — rips, screenshots, transcript and one `.tar.gz` — in one session
> folder in `~/Downloads/output-platterpus/tests/` ([`rig-scripts/README.md`](rig-scripts/README.md)).
> The **Hardware test checklist** near the end of this document holds the few checks
> that still need a person at the drive; this document is the full reference behind
> both.
>
> Two halves, in order of how you'll use them:
> - **Parts 0–D + Reporting** — the end-to-end *release/acceptance run*: a clean
>   uninstall → fresh install → rip → verify cycle, the **EAC output-parity**
>   check, and the **distribution + problem-permutation matrices** to spread
>   across testers.
> - **Part E** — the *failure-derived gate*: the classes of defect that have
>   actually bitten this project, how to tell a normal failure from an anomalous
>   run, and what a **pass** has to prove before it may be counted. Read it before
>   Parts 0–D on any release run.
> - **Part F** — the *hardware, firmware and programming edge cases* (TASKS R265):
>   each case against the Full acceptance run section that covers it, what was
>   added, what is by hand, and what was rejected as unsafe.
> - **Hardware test checklist** — the few checks a person still has to make by hand at
>   a real drive, then a table of every item the old list held and where each went (its
>   ids are its own, so its A11 is not Part A's). It was the standalone
>   `hardware-test-checklist.md` until 2026-11-16, and was rewritten on 2026-12-24.
> - **Single-feature cases (Test 1–14)** — the deep, individually-gated cases
>   (CTDB verify CRC, PyPI go-live, the cyanrip parity run, and the
>   multi-format output proof). Run one at a time and record the result.
>   The cases written for the previous backend were **rewritten for the cyanrip-only reality on
>   2026-07-21** (maintainer-approved): Test 3 is now the wizard success-screens
>   capture (absorbing Test 4, retired), Test 8 is the cyanrip parity record,
>   Test 10 is retired (feature inert under the sole backend), A8 is retired
>   into A6, and Tests 12–14 add the newer hardware-gated features. Test 9,
>   the deep uninstall, was merged into Part A on 2026-12-16 (TASKS R292). Test
>   numbers are stable IDs — retired numbers are kept as one-line stubs so
>   cross-references stay valid.
>
> Everything here is already *implemented* (or, for upstream-blocked items,
> *decided*) — these tests confirm reality matches intent and capture the real
> output the docs still need.
>
> **Status marker** in each case heading (same convention as `TASKS.md`):
> `[ ]` = not yet run · `[x]` = passed · `[?]` = failed / needs rework (note it
> in the **Record** box).

## Which test should I run?

Every test below is on **Tools → Run tests…**, tab *Pre-built and yours*, and
the list there is `uiscript/prebuilt.py`'s. Pick it, press **Run**, and send the
one test bundle it leaves. The window gives each test's estimated time when
you pick it, worked out from the script.

![Which test should I run? From Tools, Run tests: is the run for a release or a handshake close? Yes: Full acceptance, recommended, before a release or a handshake close, when you can stay for its first hour or two with your other discs to hand; it counts as evidence toward a version or a handshake close. No: pick the one whose when fits. Full acceptance, one disc: overnight when nobody can swap discs; it is not evidence. New release, short test: after updating Platterpus or cyanrip, before a Full acceptance run. Quick acceptance: after an update, to see that a rip still works, in under ten minutes. Standard acceptance: after a change to how a rip is made, with an hour or two to spare. Drive setup check: once for each new drive, and again after its firmware changes. Any drive: with a drive that is not the test rig's, to see how it reads and to send us its test bundle. Short checks: before a long run, to catch a setup problem in minutes. Quick check: just before a Full acceptance run, to see one rip come out right. Any other test in the list: its line in Help, User Guide, Running the full acceptance test, says when, and most are for when we ask you to; not evidence, only the whole Full acceptance run is.](diagrams/test-chooser.svg)

*Generated, never drawn by hand: `python3 scripts/emit_diagrams.py`
(`scripts/diagramgen/acceptance.py`); each test's title and when line are read
from `uiscript/prebuilt.py`, and `tests/test_diagrams.py` fails while the committed
file is stale.*

*In words:* for a release or a handshake close, run **Full
acceptance** and stay for its first hour or two: it is the only run that counts
as evidence. Otherwise run **Full acceptance, one disc** overnight when nobody can
change discs, **New release, short test** after updating Platterpus or cyanrip and
before a Full acceptance run, **Quick acceptance** after an update, **Standard acceptance** after
a change to how a rip is made, **Drive setup check** or **Any drive** for a drive,
**Short checks** or **Quick check** before a long run, and a single test when we
ask for it. Each answer is that test's *when* line in `uiscript/prebuilt.py`.

| Test | Discs it needs | What it is | Evidence? |
|---|---|---|---|
| **⭐ Full acceptance** | Any CD MusicBrainz knows, at least 5 tracks; your other discs if you have them (E3) | First, for an hour or two, it asks for your other discs in any order and says what it still wants; then every test runs on the disc you started with, alone. The one run that counts as evidence. | **Yes, the only one** |
| Full acceptance, one disc | A CD MusicBrainz knows, at least 5 tracks | Every test on the disc you start with, once, overnight, with no disc to change: the Full acceptance run without your other discs. Its last step is yours. | No |
| Standard acceptance | A CD MusicBrainz knows, at least 5 tracks | The Full acceptance run's sections that say whether a normal rip is right. | No |
| Quick acceptance | A CD MusicBrainz knows, at least 5 tracks | The Full acceptance run's quickest sections: does it still work? | No |
| Drive tests | The test rig's reference disc | Drive mode, Drive speed and Read-speed cap on the reference disc, in one run; its last step is yours. | No |
| All discs census | Every disc you have, one at a time | The Disc census of every disc you have, in one run: it asks for each. | No |
| Damaged disc | The test rig's damaged disc | With the damaged disc in: Read-speed cap's damaged-disc test, then a secure re-read of tracks 1 to 17. | No |
| Short checks | A CD MusicBrainz knows | Quick check, Drive setup check, Disc ISRC and the over-read probe, in one run. | No |
| New release, short test | Any audio CD of 4 tracks or more that MusicBrainz knows | What only a drive can show of what changed: the eject button during a search, a Force stop, a rip after it, and the drive's speed. Stay for the first five minutes. | No |
| Quick check | A CD MusicBrainz knows | One track, graded like the Full acceptance run's rips, before you start one. | No |
| Repeat rips ×5 | A CD MusicBrainz knows | Five default whole-disc rips: every track verified in every run, and each track's CRC the same in all five. | No |
| Drive setup check | A CD MusicBrainz knows | Once per drive: its read offset, cyanrip's own offset finder, its cache, whether it reads slower when asked. | No |
| Any drive | Any disc AccurateRip knows | Your drive on any disc AccurateRip knows: what it declares, its offset and cache, a set speed, and three whole-disc rips compared. | No |
| Over-read probe | A CD MusicBrainz knows | One bounded -O read of the last track, then of track 1. | No |
| Disc ISRC | A disc whose sub-channel carries ISRCs | For a disc whose sub-channel carries ISRCs: two tracks, with and without --prefer-disc-isrc. | No |
| Drive mode | The test rig's reference disc | Do tracks 3 and 5 read the same way every time? Twelve rips. | No |
| Drive speed | The test rig's reference disc | Does a set speed change track 3, or the drive's own cap? 18 rips. | No |
| Read-speed cap | The test rig's reference disc | What moves the drive's read-speed cap: idle, cache probe, hard tracks, tray. | No |
| Read-speed cap, damaged disc | The test rig's damaged disc | With the damaged disc: track 17 at -P 0 and with C2, 18 timed, one stop. | No |
| Close the console mid-rip | The test rig's reference disc | With the reference disc in, a rip starts and you close the test window while it reads (the fork's PP-13): two minutes if you close it. | No |
| Disc census | Any disc | What one disc declares, and the drive's read-speed cap. Nothing ripped. | No |
| Secure re-read | Any audio CD MusicBrainz knows | The whole-disc secure re-read on its own: one disc, one rip. | No |
| Cancel and over-read | Any audio CD MusicBrainz knows | The cancel path, the completed re-rip after it, and the PlainText fix. | No |
| Unknown-disc acceptance | A disc MusicBrainz does not know, at least 2 tracks | With a disc MusicBrainz does not know: the unknown-album path. | No |
| Walkthrough pictures | A commercial disc AccurateRip and CTDB both know, in a fresh account | Shoots the getting-started guide's pictures. Not acceptance evidence. | No |

Its rows are `uiscript/prebuilt.py`'s list in the window's order, and *What it
is* is each test's own line there (`tests/test_prebuilt_tests.py` fails if a test
is missing from this table). The disc each needs is read from its setup blocks
(`needdisc`, `needreference`, `needdamaged`) and its script's own header; *the test
rig's reference disc* and *its damaged disc* mean that the test was written for
that drive and those discs. The window says for each whether it counts: *✓ Counts
as evidence toward a version or a handshake close* for the whole Full acceptance
run, *ⓘ Not evidence: only the whole Full acceptance run is* for every other
(`prebuilt.evidence_sentence`). Each test's line in **Help → User Guide →
*Running the full acceptance test*** adds when to run it.

## 0. Before you start — record your environment

Capture this once per tester/run; paste it at the top of every report:

```
Distro + version : (e.g. Bazzite 41 / Fedora Silverblue 41 / Ubuntu 24.04)
Desktop          : (KDE Plasma 6 / GNOME 46 / …)
CPU arch         : x86_64   (the only supported arch today)
Drive            : (vendor + model, e.g. PIONEER BD-RW BDR-209D)
Install method   : AppImage  (or pipx / source)
App version      : (Help → About Platterpus, or `platterpus --version`)
Container backend: podman ___  / docker ___  (distrobox list)
```

A run is only meaningful with the **log** attached:
`~/Downloads/output-platterpus/logs/log.txt` (a copy; **Help → Report a problem → Open
logs folder** makes it fresh), and the rip's `.log` next to the FLACs.
For a hard-to-reproduce issue, turn on **Debug logging** (Settings → Configure Platterpus…, Advanced tab) first — it
raises the log file to verbose DEBUG.

> ⚠️ **Never put ripped audio in the repo** (`CLAUDE.md` Critical rule #8). These
> tests rip and re-encode real commercial CDs — keep all `.flac`/`.wav`/`.mp3`
> output under `~/Music/…` or a temp dir, **never** inside the working tree, and
> never `git add` one even temporarily. When a test asks you to attach evidence,
> attach the **log** (and per-track CRCs), never the audio.

### 0.1 — [ ] Preflight / "doctor" (no CD needed) — do this FIRST

Before inserting a disc, run the first-pass environment check:

```
platterpus --doctor        # or: python scripts/preflight.py
```

It verifies everything the rip pipeline needs *except* the disc read: the
Distrobox→cyanrip routing reaches the backend, the drive is detected +
accessible, the dependency tools are present, and the host can reach MusicBrainz
/ Cover Art Archive / CTDB (and LRCLIB, only while Settings' Lyrics is on). **Expected:** a report ending `Preflight: … ready`
(exit 0). Any `✖` blocker means a normal rip won't work yet — fix it (the report
gives a hint) before continuing. This knocks out the boring environmental
failures; it does **not** replace the bit-perfect hardware proof below.

---

## Part A — Uninstall and reinstall, then the Full acceptance run

**The one uninstall-and-reinstall procedure** (TASKS R292, gap G19; the owner,
2026-12-05: *"all the steps and checks"*). It was two copies, both run from a
terminal: this Part's A1 to A4 and Test 9's deep uninstall. On 2026-12-16 they
became this one, in the app's own windows, with nothing typed. **Help → User Guide → *Uninstalling*** links
here. It is written for the owner's machine, Bazzite with KDE Plasma and the
BDR-209D, on its default settings: nothing here asks for a setting to be changed.

**Three steps and a file to run:**

1. **Uninstall.** **Tools → Uninstall Platterpus…**, the boxes as A1 says (the
   three *Keep* boxes unticked), **Uninstall…**, **Yes**.
   Read its last line (A2).
2. **Install fresh.** Download `platterpus-x86_64.AppImage` from the project's
   Releases page in your browser, let it run as a program and open it, as
   *Getting started* step 1 says. Answer **Yes** to *Add app shortcut?* and to
   *Install the ripping tools and set up your drive?* (A3, A4). When setup ends,
   **Set up drive** opens by itself showing **+667**: press **Save offset** (A5).
3. **Run the file.** With a CD MusicBrainz knows in the drive (at least 5
   tracks; one AccurateRip knows too lets every accuracy check give a verdict),
   **Tools → Run tests…**, choose **Full acceptance**, press **Run**, and stay
   for its first hour or two: it asks for your other discs by what it needs, in
   any order (Part E, E3). Send its one test bundle as the window says when it
   ends.

The checks below say who makes each one. Most are made by the app itself, or by
the Full acceptance run in its transcript; the few only your desktop can show say
so, and are the only ones you look for yourself.

### A1 — [ ] Uninstall: the window's choices
**Tools → Uninstall Platterpus…** (or the *Uninstall Platterpus* menu entry). It
scans first and lists exactly what it found. The choices, and the one to take
for this procedure:

| Box | What it does | For this procedure |
|---|---|---|
| *Keep* → **My settings and measured drive data** | Keeps `~/.config/platterpus`: settings, the drive's offset and cache verdict, the first-run answers | **Unticked (Recommended).** A reinstall that keeps them never asks the first-run questions or shows Set up drive finding the offset, which are what this run tests |
| *Keep* → **Logs, test runs and report bundles** | Keeps `~/.local/state/platterpus`, the app's logs and histories, and `~/Downloads/output-platterpus`: copies of the logs, the test runs and the files to send | **Unticked (Recommended)** for a clean slate. Tick it only if `bundles/` in it holds a bundle you have not sent yet |
| *Keep* → **MusicBrainz Picard** | Keeps Picard (a Flatpak) and its settings | **Unticked (Recommended)**, so the first run offers Picard again; ticked saves the download |
| *Also remove* → **Distrobox and podman** | Shown only when Platterpus installed them | Not shown on Bazzite, where they are the system's. Left unticked wherever it shows |

**Your music is never removed**, and there is no box for it (TASKS R445): the window
says so at the top.

The list under the boxes is what will go; press **Uninstall…**, then **Yes**. The
log underneath shows each step as it runs. Launched from the AppImage, the
uninstaller removes that file too.

### A2 — [ ] The checks after the uninstall

| Check | Who checks | Expected |
|---|---|---|
| Everything Platterpus made is gone: `~/.local/bin/cyanrip` and the other exported tools, the `ripping` container and its image (unless another container uses it), `~/.config/platterpus`, `~/.cache/platterpus`, the menu and desktop entries and their icons, the AppImage, `~/Downloads/output-platterpus`, `~/.local/state/platterpus`, `~/platterpus-rig`, Picard, and any leftovers of older versions | **The uninstaller.** After removing, it scans every one of those places again and compares (TASKS R190) | Its last line: *✓ Uninstalled, and a check afterwards found nothing of Platterpus's left behind.* Anything else (*⚠ N item(s) are still on this computer*) names each item: copy the window's log into the report |
| Your rips are intact | **The app** after A5: **File → Check an old rip…**, choose one album's folder, **Check** | Every track *verified* as it was |
| Distrobox and podman still work, and any other container is still there | **Setup**, in A4 | Setup does not offer to install Distrobox or podman, and asks for no password on Bazzite |
| The menu entry is gone from the launcher | **You**: only your desktop can show this | No Platterpus in the application launcher. The uninstaller asks KDE to refresh its menu; if an entry lingers, it goes at the next log-in |

### A3 — [ ] The fresh download
In your browser, download `platterpus-x86_64.AppImage` from the latest release on
the project's Releases page (`https://github.com/rmccann-hub/Platterpus/releases/latest`).
In Dolphin, right-click it → *Properties* → *Permissions* → tick *Is executable*,
then double-click it (*Getting started*, step 1, the same words).

*Expected:* the window appears **at once** and **stays responsive**, with no "Not
Responding" while the container is cold (the launch probes run off the GUI
thread). **Add app shortcut?** → **Yes**: the file moves to
`~/Applications/platterpus-x86_64.AppImage` and the follow-up names the new path;
a menu entry appears. (A copy left in `~/Downloads` is no longer the app, which
was once mistaken for a bug, rig session of 2026-08-05.)

### A4 — [ ] First-run setup, timed, with the approved cyanrip build
**Install the ripping tools and set up your drive?** → **Yes**. Setup builds the
`ripping` container, installs flac, metaflac and cd-paranoia, and builds and
exports the approved cyanrip build (Help → About Platterpus names it). On Bazzite
it asks for no password: Distrobox and podman are already there.

| Check | Who checks | Expected |
|---|---|---|
| How long setup took (settles TASKS R293, gap G20: the app says "up to twenty minutes", and nobody has measured it) | **The app.** The window counts *Elapsed:* as it runs, and keeps the total when it ends (`setup_runs`); the Full acceptance run's section S reads it back into its transcript (`expect-installed setup`) | The transcript's line: *the last setup ended … and took … : a run that installed, so a first-run time*. Only your machine and your network can give this figure |
| Every step finished | **The window**, when it ends | *✓ Setup complete*; a failed step is named with its cause and the tool's own words: copy them into the report |
| The approved cyanrip build is the one installed | **The Full acceptance run**, section A, in its first seconds | Section A passes; if not, the run stops before any drive time is spent. While a handshake round tests a newer build, **Settings → Change cyanrip build…** opens with the build the run needs selected: press **Install** first (the User Guide, *Before you start, check the ripper*) |
| The shortcuts, the exported tools and the log | **The Full acceptance run**, section S (`expect-installed shortcuts`, `tools`, `log`) | Each passes: the menu, uninstaller and Desktop entries launch the installed AppImage, the tools are in `~/.local/bin`, no traceback was logged |
| The Picard offer comes back | **You** | It is offered; your call |

### A5 — [ ] Set up drive finds +667
When setup ends, **Set up drive** opens by itself, with no second question.

| Check | Who checks | Expected |
|---|---|---|
| The read offset is filled in from AccurateRip's list of drives | **You**, in the window | **+667** for the BDR-209D, before any disc is read; press **Save offset**. (A drive AccurateRip does not list: the window searches for its offset with an AccurateRip disc in, or **Find offset from this disc**) |
| The offset and the cache verdict are saved for this drive | **The Full acceptance run**: B (the saved offset, used by every rip), O (cyanrip's own offset finder agrees), S (`expect-installed drive`) | Each passes |

Then step 3: the Full acceptance run, chosen in **Tools → Run tests…**. A6, A9
and A9b (a recognised rip, an unknown disc, a cancel) are by-hand checks the Full
acceptance run also makes by script, so after this procedure read its transcript
rather than repeating them. A7 (a comparison with an EAC log) and A10 (a real
update to a newer release) stay by hand: the run cannot make either.

**Record:** last line of the uninstall `____`; rips kept? `____`; setup took (S's
line) `____`; offset shown `____`; Full acceptance run's result and bundle `____`.

### A6 — [ ] Rip a recognized CD
Insert a commercial CD → it's identified via MusicBrainz, the track list fills →
**Start rip**.
*Expected:* progress bars + current-track move; on finish the status reads a
**fidelity verdict** (*"✓ Bit-perfect: all N tracks verified against AccurateRip"*). Files
land under your output folder, tagged, with embedded cover art. Open the saved
`.log` (View log) — every track **Test CRC == Copy CRC**. (This is the default
**FLAC** output; to validate the **WavPack / MP3 / WAV** output formats, see
**Test 11**.)

### A7 — [ ] EAC output-parity check  ⭐ (the headline)
If you have an EAC log for this exact disc + drive (we have one for *The Police —
Every Breath You Take: The Classics* on a BDR-209D at
`output_reference/EAC_flac/eac_baseline_police_classics.log`), compare. See **Part B** for
the full procedure, the per-track CRC baseline, and what "exact" means.

### A8 — retired (2026-07-21)

*(Was "cyanrip backend rip" — a backend-switch step from when the previous
ripper was the default. cyanrip is the sole backend (KDD-18), so A6 **is** the cyanrip rip and
carries this step's expectations: cover art fetched from the Cover Art Archive,
the cyanrip fidelity verdict. Number kept so A9+/Part C references stay valid;
full text in git history. Parity checklist: **Test 8**.)*

### A9 — [ ] Edge discs
- **Unknown disc / offline:** *Rip → Rip as unknown album…* → placeholders →
  Start → FLACs tagged from what you typed, cover art fetched if a release was
  picked. *Expected:* no MusicBrainz TTY prompt ever surfaces. (Picard
  auto-launch flow: **Test 6**.)
- **CD-R (home-burned):** rips with no switch — cyanrip is CD-R-native (the
  previous backend's "Continue on CD-R" toggle was removed with KDD-18).

### A9b — [ ] Cancel / crash / new-disc edge cases (0.4.12, HARDWARE-GATED)
- **New-disc auto-detect:** with the app idle (no rip running), eject and insert
  a different CD. *Expected:* within ~2–3 s the app auto-rescans (disc info →
  MusicBrainz) with **no** click on “Rescan disc”. Then: start a rip, **Cancel**
  it (the drive stops; the tray opens only for *Force stop*), eject, insert a new
  CD → *Expected:* the new disc is auto-detected. (Backed by `drive_media.probe_disc_status` /
  `MediaWatcher`; the ioctl is the hardware-gated piece — validate here.)
- **A drive that goes away and comes back (TASKS R418):** with a disc read, a
  release chosen and one title edited, unplug the drive (a USB drive's cable, or
  a SATA drive's power). *Expected:* after ten seconds or so, not before, the
  Drive line and the drive's entry in the list say `⚠ … is not answering`; the
  album stays on screen and the window never freezes. Plug it back in.
  *Expected:* within a few seconds the warning goes, the disc is read again, and
  the release and the edit are still there. If Linux gave the drive another name
  (`ls /dev/sr*`), the list shows the new one. Then hold the drive with another
  program for a minute (`cat /dev/sr0 > /dev/null`): *Expected:* no warning. Time
  how long the drive takes to be listed again after it is plugged in: ten seconds
  is the kernel's own allowance, not a measurement of this rig.
  (`drive_presence.read_presence` and `drive_watch.ABSENCE_CONFIRM_S` are the
  hardware-gated pieces.)
- **A drive that goes away during a test run (TASKS R419):** start *Repeat rips
  ×5*, and pull the drive's cable while the first rip reads. *Expected:* the rip
  ends with its own error, and no later step starts; the *Your turn* window asks
  for the drive's power and cable. Plug it back in within ten minutes.
  *Expected:* the disc is read again and the run goes on, with a line saying how
  long the drive was gone. Then do it again and leave it unplugged. *Expected:*
  after ten minutes the run stops with one sentence naming the drive, and the
  bundle is packed. What only hardware shows: whether a drive that drops off its
  SATA link disappears from `/dev` at once or reads `offline` first, and how the
  ripper ends when it does.
- **Incremental report on a hard stop:** start a rip; after a few tracks finish,
  **kill the app hard** (`kill -9` the process, or pull power). *Expected:* the
  album folder still has a `<album>.platterpus.json` with `outcome.status:
  "in_progress"` and the tracks completed so far (not an empty/missing report).
- **Status timestamp:** during any rip, the status line reads `<time> · <phase>`, the
  time with its seconds in the form the desktop's region settings give (`2:05:09 PM`
  on a US system, `14:05:09` on a German one), and it advances as phases change.

### A10 — [ ] In-app update (when a newer release exists)
**Help → Check for updates….** *Expected:* one reply names Platterpus's and
cyanrip's state; if Platterpus is newer, **Update Platterpus** downloads it in a window titled
*Updating Platterpus to X.Y.Z* whose bar shows the percentage and time left (cancellable),
shows phase labels (Downloading → Verifying → *"Installing — almost
done, please don't close…"*), verifies the checksum and the build attestation, installs to `~/Applications`,
and offers to **restart**. The window must **not** go "Not Responding," and
Cancel/✕ must stay responsive throughout (the 2026-06-13 freeze fixes).

### A11 — [ ] Uninstall again (clean removal)
Repeat A1 and A2. *Expected:* the uninstaller's last line says it found nothing
left, and your rips are kept. (Test 9's deeper run was merged into A1 and A2 on
2026-12-16, TASKS R292.)

---

## Part B — EAC output parity (making the rip *exact*)

The product goal is a rip whose **audio is bit-identical to EAC's**, provable by
matching CRCs. UI differences don't matter; the bytes do.

**What must match the EAC baseline (`output_reference/EAC_flac/eac_baseline_police_classics.log`):**

| Field | EAC baseline | Where ours shows it |
|---|---|---|
| Per-track **CRC32** | the table below | cyanrip **EAC CRC32** (same algorithm as EAC's Copy CRC) |
| Read **offset** | `667` | Settings / drive setup; printed in our `.log` |
| AccurateRip | confidence per track | our rip-log panel + `.log` |

> **Status (2026-10-07):** one row of this table is not ground truth. EAC's track 5,
> `E0036697`, is not AccurateRip's value; AccurateRip verifies `C96464AB`, which our
> drive read once (2026-10-07). A rip that differs from this table on track 5 only
> is not a failure until it has been checked against AccurateRip
> (`docs/eac-parity.md` Part A, TL;DR item 1).

**The per-track CRC32 baseline** (ground truth — a cyanrip rip of this disc
must reproduce these EXACTLY; EAC's "Copy CRC" and cyanrip's "EAC CRC32" are
the same algorithm, as was the previous backend's Test/Copy CRC historically). Disc: *The Police —
Every Breath You Take: The Classics*, EAC V1.8 on a BDR-209D at offset +667:

| Track | EAC CRC32 | | Track | EAC CRC32 |
|---|---|---|---|---|
| 1 | B0D122E7 | | 8 | D723C1B0 |
| 2 | 985AAE32 | | 9 | 6F6E4A5F |
| 3 | 59D352DD | | 10 | 3A33519F |
| 4 | 60D796AE | | 11 | 56BFC63D |
| 5 | E0036697 | | 12 | D78CEAEF |
| 6 | B32769D6 | | 13 | DA6A4DAF |
| 7 | CCBFF669 | | 14 | 787BA2D6 |

**Procedure:**
1. Rip the disc with our app (A6), or run `python3 scripts/eac_parity.py
   output_reference/EAC_flac/eac_baseline_police_classics.log <your rip's .log>`
   for the same comparison in one command.
2. For each track, compare the `.log`'s EAC CRC32 to the table above.
3. Record the comparison in the **Test 8** Record box.

**They should match exactly** when the rip is bit-perfect. If a track's CRC
differs, it's almost always one of these *parity variables* — check them before
assuming a bug:
- **Read offset** — must be the EAC value (**+667** here). A wrong offset shifts
  every sample → every CRC differs.
- **Gap/pregap handling** — EAC here used **"Appended to previous track."**
  cyanrip's **default already matches this** — verified against upstream (README
  §"Pregap handling", 0.9.3.1 and master): *"By default, track 1 pregap is
  ignored, while any other track's pregap is merged into the previous track.
  This is identical to EAC's default behaviour."* We deliberately pass **no
  `-p` flag**, so the rip uses that EAC-equivalent default (which is exactly how
  the committed 12/14 parity proof was ripped). So a clean track's CRC differing
  while the offset is right is **not** expected from gap handling on this path;
  investigate the offset or a disc defect first. (cyanrip's `-p` is a *per-track*
  override — `-p track_number=action`, actions `default`/`merge`/`drop`/`track` —
  not a global switch; `drop` deletes pregap audio and breaks cyanrip's
  no-discontinuities guarantee, so it isn't an archival option.) Tracks with no
  surrounding gap (most of a typical album) are unaffected either way.
- **Lead-in/out overread** — EAC: **No** overread here. Keep Settings'
  **Overread** box (*Read the disc's outermost samples*) unticked, its default,
  to match.
- **Null samples in CRC** — EAC: **Yes**. (cyanrip CRCs the decoded PCM,
  which includes nulls — consistent.)
- **A genuine disc defect** — e.g. our reference disc's **track 5** mismatches in
  *every* tool (CTDB: "differs in 3 samples"). A track that differs everywhere is
  the disc, not the ripper — don't chase it. *(2026-10-07: track 5 turned out not to
  be one; a secure re-read reached AccurateRip's value. See the status note above.)*

> **Known reference facts (banked from the EAC baseline):** track 3 rips *clean*
> in EAC, so the previous backend's historical track-3 failure was its **>587-offset bug**,
> not disc damage — cyanrip should clear it. Track 5 is a real disc quirk.

If every CRC matches → **output parity achieved** for this disc (the committed
state is 12/14 — T3 read-instability + T5 disc defect — see Test 8). Repeat on a few more discs (a clean pressing, a multi-disc set, a disc
with a known pregap) to generalize.

---

## Part C — Linux distribution matrix

Spread these across testers. The GUI needs Qt 6; ripping runs in a Fedora
container, so the host only needs Distrobox + a container backend. Minimum per
distro: **A3 (install) + A4 (wizard) + A6 (one rip)**.

| Distro family | Install path notes | Must pass | Priority |
|---|---|---|---|
| **Bazzite / Fedora Silverblue** | podman + distrobox preinstalled; zero host prompts | A1–A11 (primary target) | ⭐ highest |
| **Fedora Workstation / RHEL / CentOS** | dnf installs distrobox/podman if missing | A3–A6 | high |
| **Ubuntu / Debian 24.04+** | installer adds `podman` (distrobox only *recommends* it) | A3–A6 | high |
| **Linux Mint / Pop!_OS / elementary** | Ubuntu-based — same as Ubuntu | A3–A6 | medium |
| **Arch / Manjaro / EndeavourOS** | pacman installs distrobox + podman | A3–A6 | medium |
| **openSUSE Leap / Tumbleweed** | zypper installs distrobox + podman | A3–A6 | medium |
| **Other / older** | Distrobox's official installer; ensure podman/docker first | A3–A6, note fallbacks | low |

Record for each: did the window launch responsively (A3), did the wizard finish
(A4), did one rip complete with a bit-perfect AccurateRip verdict (A6)?

---

## Part D — Problem-permutation matrix

Force each failure mode and confirm the app behaves as below (degrades loudly +
recovers, never hangs or silently fails). One row = one test.

| # | Force this | Expected behaviour | Recovery |
|---|---|---|---|
| D1 | **No drive / no disc** | Drive picker shows "(no drives found)"; *Tools → Diagnose drive access…* explains why | insert disc / fix below |
| D2 | **Drive not readable** (user not in the drive's group) | Diagnosis names the exact `sudo usermod -aG … $USER` fix | run it, log out/in |
| D3 | **No FUSE** (minimal host) | AppImage won't mount | run `APPIMAGE_EXTRACT_AND_RUN=1 ./…AppImage` |
| D4 | **podman/distrobox absent** | Wizard offers to install them (one polkit prompt) | accept |
| D5 | **Container has no network** during a known rip | No effect: cyanrip runs offline (`-N`) with the GUI's already-fetched tags | none needed |
| D6 | **Cold container** (first launch after boot) | window appears + stays responsive; probes finish in the background | wait a few seconds |
| D7 | **Disc not ready** (scanned while spinning up) | friendly "couldn't read the TOC… click Rescan disc" — *not* a traceback | **Rescan disc** |
| D8 | **Disc unknown to MusicBrainz** | numbered blank rows + offer to *Rip as unknown album*; no TTY prompt | rip as unknown |
| D9 | **CD-R (home-burned)** | just works — cyanrip is CD-R-native (no toggle) | — |
| D10 | **Scratched / unreadable track** | clear "Track N couldn't be read… clean it" hint; the secure re-read's ceiling (Max retries, `-r`) + stall detection (0.4.13) bound the retry time | clean the disc, or raise "Extra matching reads to trust a track" (keeping Max retries above it) |
| D11 | **Drive offset unknown** (drive not in the list) | rip is blocked with a "set up your drive first" prompt → wizard | type the offset from the AccurateRip list |
| D12 | **Cancel mid-rip** | the drive stops once the read in progress ends; if it has not after about two minutes, Platterpus asks the cancelled rip's own reader to stop, without opening the tray (or press **Force stop**, which ejects; what it costs depends on the cyanrip installed, as the window then says: up to `.41` every audio file of the rip can be empty, from `.42` the finished tracks stay). Once with `.42`: run *New release, short test* from **Tools → Run tests…**, whose section NR1 presses it in the third track and decodes the first two against the rip's own log (TASKS R513, R523) | — |
| D13 | **Update downloaded over the old file's path** | integration still offered; menu entry/icon fixed | accept the offer |
| D14 | **Quit while a rip / wizard / update runs** | clean shutdown (threads joined); no crash/zombie | — |
| D15 | **Network off for the whole of a known rip** (unplug it once the disc's album is shown, before Start; Settings' Cover art on). Unplugged later, the cover is usually there already, because it is fetched while the disc is read (TASKS R512) | the log says how often the cover was asked for, then a line under the finished rip says the Cover Art Archive could not be reached, with **Get the cover** (TASKS R427) | plug it in and press the button: every track has the cover, the copies, checksums and report are made again, and the audio's own MD5 in the report is unchanged |

Each D-row that misbehaves → file a report with the log.

---

# Single-feature cases (Test 1–14)

The individually-gated deep cases. Each is self-contained: do the steps, record
the result, follow **If it fails**. Several are unblocked by — or feed back
into — the acceptance run above and link to it rather than repeating it.

## Recognized-CD walkthrough (ties the cases together)

A **recognized CD** (in MusicBrainz, ideally in AccurateRip + CTDB — a popular
album works best) exercises almost everything in one sitting:

1. **Calibrate the drive** — the wizard pre-fills the offset from the bundled
   AccurateRip list (or take manual entry); capture the wizard screens ("what
   success looks like"). *(This is **Test 3**.)*
2. **Rip it** from the GUI → confirm every track's **Test CRC == Copy CRC** and
   the AccurateRip confidence. Screenshot — **Test 5**.
3. **CTDB-verify the rip** — **Test 1**, the highest-value step:
   ```bash
   source .venv/bin/activate
   python3 scripts/ctdb_verify.py "$HOME/Music/rips/<Artist>/<Album>/"
   ```
   Paste the full output (TOC, lookup URL, verdict) — this validates or corrects
   the `toc=` wire format and the CRC.
4. If you have a second recognized disc, repeat step 3: a standard studio album
   is the cleanest CTDB data point, so two discs disambiguate "wrong wire format"
   (both fail) from "this pressing isn't in CTDB" (one fails).

> CTDB's CRC needs host `flac`. If `flac --version` fails, export it from the
> container once: `distrobox enter ripping -- distrobox-export --bin /usr/bin/flac`.
> Even without it, the **lookup half** of Test 1 still validates the wire format.

## Test 1 — [x] CTDB verify: wire format + CRC (KDD-16)

**Goal:** confirm (or correct) the CTDB lookup wire format and the audio-CRC
algorithm, which were written clean-room from the spec and are unvalidated.
This unblocks wiring CTDB verify into the GUI.

> **Status (2026-07-05, real-hardware v0.4.10 rip of The Police — "Every Breath
> You Take: The Classics"):** the **`toc=` wire format is now hardware-CONFIRMED**
> — the disc was found in CTDB (confidence 1347, entries returned), so the lookup
> half of this test passes. The result was **`no_match` (disc found, CRC differs)**
> against an AccurateRip-confidence-200 rip, which is the documented signature of
> the **placeholder CRC** — so the ONE remaining piece is the bit-exact CRC trim
> (see the `no_match` branch below). The verify wording no longer misreports this
> as "your rip differs" (v0.4.11). **DONE (2026-07-07):** a `--ctdb-calibrate`
> run on the v0.4.19 re-rip reproduced a stored CTDB CRC at aligned offset 0
> (frames 157,999,716; trim front 5880 / back 9996; CRC `0x5DA89FCD`), so
> `crc.CRC_VALIDATED` is now `True` with that vector as the golden-vector
> regression fixture (`crc.CONFIRMED_VECTOR` + `test_kdd16_confirmed_vector_trim`).
>
> **Calibration vehicle (v0.4.11):** run it from the shipped AppImage — no dev
> checkout, no re-rip:
> ```bash
> ./platterpus-x86_64.AppImage --ctdb-calibrate "~/Music/rips/<Artist>/<Album>/"
> ```
> It sweeps the candidate offset-guard trims over the existing FLACs and prints
> the `(front, back)` trim that reproduces a DB CRC — paste that back to bake it
> into `ctdb/crc.py`. (`scripts/ctdb_verify.py --calibrate` is the dev-checkout
> equivalent; both share `ctdb/diagnose.py`.)

**Preconditions**
- A pressed commercial CD that is very likely in CTDB (a well-known album).
- The disc ripped to FLAC through the GUI (a folder of `NN - Title.flac`).
- Host has `flac` and `metaflac` (`flac --version`); network reachable.
- A checkout with the package importable (`pip install -e .`, or prefix the
  command with `PYTHONPATH=src`).

**Steps**
1. Run the standalone verifier against the ripped album folder:
   ```bash
   python3 scripts/ctdb_verify.py "~/Music/rips/<Artist>/<Album>/"
   ```
2. Read the printed **Disc TOC** and **Lookup URL**.
3. Open the Lookup URL in a browser (or `curl` it) and compare to the script's
   parsed verdict.

**Record**
- Disc TOC string: `__________`
- Verdict (`not_in_db` / `no_match` / `match` / `no_decoder` / `lookup_error`):
  `__________`
- Confidence: `____` · Our CRC: `________` · A DB CRC: `________`

**Interpreting the result**
- **`lookup_error`** → transport/parse problem. Capture the URL + raw response;
  the issue is in `adapters/ctdb_client.py` (transport) or `parse_lookup_response`.
- **`not_in_db` for a disc you're sure is in CTDB** → the **`toc=` wire format
  is wrong**. This is the most likely first failure. Compare our TOC string to
  what CUERipper/CUETools sends for the same disc (Wireshark, or CUETools' log).
  Likely culprits: the +150 lead-in (`toc.LEAD_IN_SECTORS`), how the lead-out is
  expressed, or per-track vs. cumulative offsets (`disc_toc_from_files`). Fix
  `ctdb/toc.py` and re-run.
- **`no_match` (disc found, CRC differs)** → the lookup format is right; the
  **CRC algorithm needs the bit-exact fix**. Read the **GPL-2.0-or-later**
  `CUETools.AccurateRip` (`AccurateRipVerify.CTDBCRC`) + `CUETools.Parity` for
  the polynomial/init/reflection and the ±5879-frame offset sweep (CTDB's
  range, `CDRepair.FindOffset` — wider than AccurateRip's ±2939), then replace
  `ctdb/crc.py:ctdb_crc_offset0` (the single seam). **Do not read
  `python-cuetoolsdb`** (GPL-2.0; KDD-16). Re-run until it matches a DB CRC.
- **`match`** → success (achieved 2026-07-07). The ±5879 offset sweep is
  implemented, `crc.CRC_VALIDATED = True`, and the real CRC vector is pinned as a
  regression test (`crc.CONFIRMED_VECTOR`).

**If it fails:** record the URL, raw XML, and TOC; the fix lives in `ctdb/toc.py`
(format) or `ctdb/crc.py` (CRC) — both are isolated for exactly this.

### Test 1b — [x] wire CTDB verify into the GUI — BUILT 2026-06-17 (experimental seam)
The GUI wiring shipped ahead of the hardware validation, kept safe behind the
`crc.CRC_VALIDATED=False` seam (a match showed as **EXPERIMENTAL**, never
"verified"); since 2026-07-07 `CRC_VALIDATED=True`, so a match now reads
**verified**. As built: `workers/ctdb_worker.py::verify_rip_dir` (runs on a
daemon thread reporting via a queued signal; joins the post-rip metaflac thread
first so it never decodes a file mid-rewrite); a CTDB verdict line under the
AccurateRip table in `ui/rip_progress.py` (`set_ctdb_status`/`set_ctdb_result`
+ the pure `ctdb_verdict_line` renderer); a `Config.ctdb_verify_after_rip`
Settings toggle (originally default off; **on by default since 0.4.5**); tests for the worker
signal flow, the UI render (incl. experimental labelling), and the off-thread
MainWindow wiring.

**Done (2026-07-07):** Test 1 confirmed the `toc=` wire format and a trustworthy
`match`, so `crc.CRC_VALIDATED` was flipped → `True` (the single seam) and matches
now read "verified ✓". (Host `flac` export in the wizard is tracked separately.)

## Test 2 — [ ] CTDB repair direction (Phase 2, KDD-14)

> **Overtaken, 2026-11-25 (the audit).** The decision below was made the other way:
> CTDB repair was built natively in Python with no .NET dependency (PLANNING.md KDD-47,
> 2026-11-04), runs automatically after a rip from 2026-11-05, and was proven on hardware
> on 2026-11-10 and in every round 42 whole-disc rip (`docs/eac-parity.md` Part H.1). The
> text below is kept as the record of the question.

**Goal:** decide and prototype parity repair. **Depends on Test 1 passing.**

**Open decision (needs your call):** `ctdb-cli` is **C#/.NET 10**, so bundling
it in the AppImage is heavy. Choose: (a) bundle a self-contained .NET publish,
(b) route it through the dependency subsystem as an *optional* user-installed
tool (like Picard), or (c) revisit a pure-Python `CUETools.Parity` port. (Record
the choice in `TASKS.md` / KDD-14.)

**Steps (exploratory, on a disc that ends with uncorrectable errors)**
1. Install `ctdb-cli` (`github.com/Masterisk-F/ctdb-cli`).
2. Run `ctdb-cli verify <cue>` then `ctdb-cli repair <cue>` on the damaged rip;
   capture the exact CLI surface + `--xml` output shape.
3. Record whether repair reconstructs + re-verifies, and the parity download size.

**Record:** chosen bundling option `____`; `ctdb-cli` CLI/output notes `____`.

## Test 3 — [ ] Drive-setup wizard: success screens + auto-vs-manual offset (rewritten 2026-07-21)

*(Successor to the previous backend's `drive analyze`/`offset find` string
captures — that backend is gone (KDD-18). The wizard fills the offset from the bundled
AccurateRip drive list, or takes manual entry; since 2026-11-25 it also finds it from a
disc with `cyanrip -f`, by itself for a drive with no offset (KDD-50). The acceptance
run's section O runs the same finder.)*

**Goal:** capture what wizard success actually looks like on real hardware —
screenshots/strings for the README and the wizard's own help text — and confirm
the auto-filled offset matches an independent manual lookup.

**Steps**
1. Run **Settings → Set up drive…** with your drive connected (no disc needed —
   the lookup is by drive model).
2. Capture the wizard's screens: the recognized-drive state (offset pre-filled,
   e.g. **+667** for the BDR-209D), and the save confirmation. Note the exact
   wording shown.
3. Independently look your drive up at
   [accuraterip.com/driveoffsets.htm](https://www.accuraterip.com/driveoffsets.htm)
   and compare to the pre-filled value.
4. Confirm the saved offset lands in the GUI config (Settings shows it
   read-only) and is passed to cyanrip as `-s` on the next rip (visible in the
   rip log banner).

**Record:** wizard wording `__________`; auto offset `____`; manual lookup
`____`; match? `____`; screenshots saved for README/help? `____`.

## Test 4 — retired (2026-07-21)

*(Was the previous backend's "`offset find` success output" — merged into **Test 3**: the
auto-vs-manual offset comparison is its step 3. Number kept as a stable ID;
full text in git history.)*

## Test 5 — [ ] GUI screenshot

**Goal:** confirm the GUI looks right on Bazzite KDE Plasma 6 and add a
screenshot to the top of the README. Still open as gap G30 (TASKS R302): the
picture is taken after a verified rip, on a real desktop, with no copyrighted
cover art in it.

**Steps**
1. Launch the published AppImage on Bazzite/KDE.
2. Screenshot the main window (ideally mid-rip, track table populated, current
   track highlighted).
3. Save to `docs/img/platterpus.png` and embed it near the top of `README.md`.

**Record:** screenshot committed? `____`; any layout issues `__________`.

## Test 6 — [ ] Picard auto-launch UX

**Goal:** verify the unknown-disc → Picard flow end-to-end and document what the
toggle actually does.

**Steps**
1. In Settings, enable **Tick "launch Picard" by default on unknown discs** (Picard
   installed via the GUI's dependency manager).
2. Rip a disc MusicBrainz can't identify (or use *Rip → Rip as unknown album…*).
3. Observe whether Picard launches with the ripped files on finish.

**Record:** Picard launched? `____`; files loaded? `____`; UX notes `__________`.
Update README Step 6 with the real behaviour.

## Test 7 — [x] PyPI go-live — DONE (live since v0.4.22; the wheel publishes automatically on each release)

**Status (2026-07-08):** the Trusted Publisher is configured and the wheel
publishes automatically on each release — `platterpus` is on PyPI through
**v0.4.22** and `pipx install platterpus` works. The steps below are retained as
the record of what was set up.

**Goal:** make `pipx install platterpus` work from PyPI. The `publish-pypi.yml`
workflow is already in place (Trusted Publishing) and is dispatched automatically
by `release.yml` after each release (it keeps `publish-pypi.yml` as the OIDC
entry workflow, so the publisher config in step 1 is exactly right). Note: the
publish only ever *failed* before because the publisher wasn't configured —
step 1 is the missing piece.

**Steps**
1. On PyPI: **Publishing → add a pending publisher** with — project
   `platterpus`, owner `rmccann-hub`, repository
   `Platterpus`, workflow `publish-pypi.yml`, environment
   `pypi`.
2. Cut a release the usual way (bump `__version__`, roll `CHANGELOG.md`, dispatch
   the Release workflow — see `CLAUDE.md` *CI / release*).
3. Watch the **Publish to PyPI** action; confirm the release on PyPI.
4. On a clean machine: `pipx install platterpus` and launch `platterpus`.

**Record:** published version `____`; `pipx install` works? `____`. Then drop
the "if it's not on PyPI yet" caveat from the README.

## Test 8 — [~] cyanrip EAC-parity record + remaining `-Z` convergence (rewritten 2026-07-21)

**Status:** the parity core **ran on real hardware 2026-07-05/07** — the
committed result is **12/14 byte-identical vs EAC** (T3 read-instability, T5
disc defect), proof in `output_reference/cyanrip_flac/`, pinned by
`tests/test_parity.py`; a v0.4.13 re-rip reached **13/14** (T3 converged
partial→exact). What remains open here is the deliberate `-Z` convergence
re-rip below. *(The original test's backend-switch/wizard-install steps died
with the previous backend — that install path is now covered by A4; text in git history.)*

**Goal:** prove on a marginal track that raising **Extra matching reads to
trust a track** (`-Z N`) converges a near-miss to the AccurateRip consensus.

**Steps**
1. Rip the Police disc (A6). If a track reads as a near-miss/offset-variant
   (T3-class), set Settings → Configure Platterpus… → **Extra matching reads to trust a track → 3** (2 is
   the default) and re-rip.
   - [ ] The re-rip's argv includes `-Z 3` (visible in the log).
   - [ ] The track converges to the consensus CRC (matches Part B). (T5 is a
         physical disc defect; EAC fails it too — not expected to converge.)
2. Run `scripts/eac_parity.py` against the Part B baseline; record the count.
3. **Verification UX:** confirm the **verdict banner** and the disc-panel
   "AccurateRip" line **agree** on the verified count (one shared
   `confidence ≥ 1` rule), and that the status line matches.

**Record:** cyanrip version `____`; `-Z 2` converged the near-miss? `____`;
CRCs vs Part B `____`/14; banner = panel count? `____`; log file `____`.

## Test 9 — retired (2026-12-16)

*(Was "In-app uninstaller: deep no-terminal run", a second copy of Part A's
uninstall, with `ls`, `distrobox list`, `podman images` and `flatpak list` before
and after. Merged into Part A, A1 to A5, as the one uninstall-and-reinstall
procedure (TASKS R292): the uninstaller's own scan before and its re-scan after
replace the terminal lists, and A2 says who makes each check. Number kept as a
stable ID; the full text is in git history.)*

---

## Test 10 — retired (2026-07-21)

*(Was "FLAC re-compress: bit-perfect + metadata survives + smaller" — the
opt-in re-encode existed for the previous backend's `-5` FLACs. cyanrip, the sole backend,
already encodes at maximum compression, so the Settings toggle was permanently
disabled and the post-rip step always skipped it. The toggle, its setting and the
adapter were removed on 2026-10-07 on the maintainer's ruling. Number kept as a
stable ID; the full real-binary procedure is in git history.)*

## Test 11 — [ ] Multi-format output: WavPack / MP3 / WAV (v0.3.0, KDD-22)

**Goal:** prove the **Output format** feature on real files: selecting a non-FLAC
format produces a correct file in that format, the **FLAC master is always kept**,
the **lossless** formats (WavPack, WAV) are bit-identical to the FLAC, **tags +
cover art** are present per what each container allows, and the WAV warning shows.
The adapter is unit- and real-ffmpeg integration-tested in the dev environment;
this is the on-hardware, real-rip proof. Needs host `ffmpeg` + `flac`/`metaflac`.

**Design recap (so the checks make sense):** every rip produces FLAC first (the
master); a non-FLAC choice is a post-rip ffmpeg transcode of that FLAC, kept
*alongside* it. FLAC and MP3 embed the cover; WavPack and WAV can't embed via
ffmpeg, so the front cover is force-saved to the album folder as `cover.<ext>`.

**Setup**
1. Rip a recognized CD with **Output format = FLAC** (the A6 run) so you have a
   known-good tagged + arted FLAC master. Snapshot its decoded-PCM fingerprint —
   this is the lossless ground truth every other format must reproduce:
   ```bash
   D="$HOME/Music/rips/<Artist>/<Album>"
   pcm() { ffmpeg -v error -i "$1" -map 0:a -f s16le -c:a pcm_s16le - | md5sum | cut -d' ' -f1; }
   for f in "$D"/*.flac; do echo "$(basename "$f")  $(pcm "$f")"; done | tee /tmp/flac_pcm.txt
   ```

**Run — once per format**
2. Settings → Configure Platterpus… → **Output format → WavPack** → OK. Re-rip the same disc. Repeat for
   **MP3** and **WAV**. (Each rip re-creates the FLAC + the chosen sibling; watch
   the rip log for `Transcode: N file(s) written.`) When you pick **WAV**, confirm
   the dialog shows the **⚠ "WAV keeps only basic tags: title, artist, album, track
   number, year and genre…"** warning, and
   that it is **hidden** for FLAC/WavPack/MP3.

**Verify**
3. **FLAC master always kept:** after every non-FLAC rip, `ls "$D"` shows the
   `.flac` files next to the `.wv`/`.mp3`/`.wav`.
4. **Lossless (WavPack + WAV) — the priority:** each decoded-PCM MD5 must match the
   FLAC ground truth track-for-track:
   ```bash
   for f in "$D"/*.wv;  do echo "$(basename "$f")  $(pcm "$f")"; done
   for f in "$D"/*.wav; do echo "$(basename "$f")  $(pcm "$f")"; done
   # compare the hashes to /tmp/flac_pcm.txt — they must be identical per track
   ```
5. **Tags + cover art, per container:**
   - **WavPack:** APEv2 tags present and a folder cover exists —
     `ffprobe -hide_banner "$D"/01*.wv 2>&1 | grep -iE "title|artist|album"`
     and `ls "$D"/cover.*` (the `.wv` can't embed art, so the folder image is its
     cover — this is the v0.3.0 cover-art fix; **a missing `cover.*` is a fail**).
   - **MP3:** ID3 tags **and** an embedded cover —
     `ffprobe -hide_banner "$D"/01*.mp3 2>&1 | grep -iE "title|artist|album|Video:"`
     (a `Video:` stream == the APIC cover).
   - **WAV:** only title, artist, album, track number, year and genre in the RIFF
     INFO chunk, no album artist, no cover —
     `ffprobe -hide_banner "$D"/01*.wav 2>&1 | grep -iE "title|artist|album|track|date|genre"`
     — confirms the warning was honest.
6. **Best-practice MP3:** the encode is VBR `-V0` (≈245 kbps). `ffprobe` should
   report a VBR-ish bitrate well above 128k; it's lossy by design (not bit-compared).

**Parity proof (banks the artifact):** for each format, open the rip's `.log` and
confirm the per-track Copy/EAC CRC matches the **Part B** baseline (lossless → same
extraction CRC; MP3 → the *extraction* CRC still matches, the encode is separate).
Commit the passing **log only** (never audio — Rule #8) under
`output_reference/<backend>_<format>/` to close the WAV/MP3 rows in `TASKS.md`.

**Record:** FLAC master kept for every format? `____`; WavPack PCM == FLAC? `____`;
WAV PCM == FLAC? `____`; WavPack tags + folder cover present? `____`; MP3 tags +
embedded cover? `____`; WAV warning shown? `____`; logs committed? `____`.

**If it fails:** a missing/empty non-FLAC file → check host `ffmpeg` is present and
on PATH (`platterpus --doctor` reports it); a PCM mismatch on WavPack/WAV → a real
transcode bug (the adapter is `adapters/transcode.py`); a missing WavPack folder
cover → the cover-art force-save gate in `main_window_rip._finish_rip` (reached from `_on_rip_finished`).


## Test 12 — [ ] Read-speed ladder, auto-fix re-rip-and-swap, and the speed-locked drive (added 2026-07-21)

**Goal:** hardware-prove the adaptive read-effort stack shipped in 0.4.7–0.4.13
on the BDR-209D — none of it can be validated headless. Three checks in one run
(a scuffed/marginal disc is ideal):

**Steps**
1. **Speed-locked `-S` safety (BDR-209D-specific):** the drive reports its
   speed as *unchangeable*, and until round 37 cyanrip **aborted** on `-S` there
   (it reads on at the drive's own speed since). The app keeps its lock: after
   pass 1 the ladder must lock the speed and escalate via `-Z` only. Rip a
   marginal disc; confirm the rip **never aborts with an `-S`/EINVAL error**
   and later passes show `-Z` escalation, not `-S`, in the log.
2. **Auto-fix re-rip-and-swap:** when a single track reads unstable, the
   auto-fix re-rips just that track (`-l N` in the argv) and keeps the better
   read. Confirm the report's `retried_tracks[]` names the track and trigger,
   and the kept file's CRC matches the better read.
3. **Ladder behaviour:** on repeated read errors the disc is re-read more
   slowly (where the drive allows) — confirm the per-pass speeds in the log
   descend, and quality only ever goes up (a verified track is never
   re-ripped).

**Record:** drive `____`; disc `____`; `-S` abort seen? `____` (must be no);
auto-fix track + trigger `____`; final verified count `____`/N.

## Test 13 — [ ] CD-Extra / data-track disc: CTDB TOC + rip behaviour (added 2026-07-21)

**Goal:** a disc with a data session (CD-Extra/enhanced CD) has a TOC the CTDB
`toc=` string must encode correctly (audio tracks only + the data-track
convention) — owed from the 2026-07-02 audit; unverifiable without such a disc.

**Steps**
1. Rip a CD-Extra/enhanced disc (audio + data session) end-to-end.
2. Confirm the rip covers the audio tracks only and completes with a verdict.
3. Confirm the CTDB verify returns a real lookup result (found/not-found —
   either is fine; what must NOT happen is a malformed-TOC 404/timeout on a
   disc CTDB knows).

**Record:** disc `____`; audio/data track split `____`; CTDB verdict `____`;
any TOC error verbatim `__________`.

## Test 14 — [ ] EAC-compatible companion log + goal presets (added 2026-07-21)

**Goal:** exercise the two newer GUI-visible features that have no manual test
row: the EAC-layout companion log (v0.4.16; on by default since 2026-11-12) and the Settings goal
presets (0.4.0).

**Steps**
1. In Settings → Configure Platterpus…, confirm **EAC-style log** is ticked on a fresh config (the default) → rip → confirm
   `<Album> (EAC-compatible).log` appears beside the rip, renders EAC's layout,
   is **plainly attributed to Platterpus and carries no checksum signature**,
   and `scripts/eac_parity.py` reads it interchangeably with cyanrip's own log
   as a *candidate*. Handed in as the *baseline* it is refused, exit 2, naming
   its first line (`docs/eac-parity.md`, P1).
2. Settings → Configure Platterpus… → **Goal → Archival exact / Fast verified / Portable** — confirm
   each preset snaps the format/verification controls as documented, and that
   editing any snapped control flips the goal to *Custom*. With **EAC-style log**
   unticked, choosing *Archival exact* ticks it; unticking it again leaves the
   goal on Archival exact (the log is not a field the goal is matched on).

**Record:** companion log present + attributed? `____`; parity script reads it?
`____`; presets snap/flip correctly? `____`.

---

## Part E — The failure-derived gate: what actually breaks, and what a pass has to prove

**Maintainer directive, 2026-08-20:** *"look at all past failures, look at what
normal failures are, look at everything, and devise a procedure to test against,
and if allowed to pass then it should be scrutinized and documented."*

Parts 0–D say **what to exercise**. This part says **what to disbelieve**, and it
is derived from the record rather than from imagination: the numbered cases in
[`testing.md` §5](testing.md), the `[Fixed]` entries in `CHANGELOG.md`, and the
rig runs in the [§5B evidence ledger](testing.md) (twenty-one rows on 2026-10-19, four of them
`full-green`, all on one machine). A pass on this project has
been wrong often enough that "it passed" is the beginning of the check, not the end.

### E0. The two measurements that reframe everything here

Both are counted, not felt, and both come out of the hardware runs:

1. **On three rig runs, EVERY failure descended from ONE defect.** v0.6.17: 8 of
   8 steps, all one race. v0.6.18: `pass=55 fail=5`, all five one latch. v0.6.28,
   2026-08-26: 218 steps, 211 pass and 7 fail, all seven one duplicate-picker
   defect. So the
   **number of failures carries almost no information about how much is wrong** —
   and, more dangerously, five separately-plausible explanations were available and
   would each have "fixed" one symptom. *Root-cause to a single mechanism before
   triaging anything.*
2. **Every defect that mattered in August was found on hardware, by a person, with
   the suite green throughout** — and three of them were inside the feature built
   the day before to make reporting easier. A green suite is evidence about this
   repository on a CI runner. It is not evidence about the software.

### E1. The failure classes that have actually bitten, and what catches each

Read this as a list of things to *check for*, not a history lesson. The right-hand
column is what makes the class visible; where it says **procedure**, no code check
exists and a human has to look.

| # | Class | Times | What it looks like | What catches it |
|---|---|---|---|---|
| 1 | **A check that cannot fail** — satisfied by finding nothing | 4+ | A gate reports success having examined zero things; "entries were moved" printed by a check that only tested emptiness | A floor: *examined ≥ N*. §5.ae, §5.ad |
| 2 | **A check that passes for the WRONG reason** | 3 | A required section matched by a stray sentence starting with the same letter; the contract really was present, so the verdict was right and the reason was not | Match the *label* **and** the *subject*. §5.ad |
| 3 | **Two surfaces answering one question by different keys** | 2 | Each module's own tests green; the defect lives strictly in the relation between them | One predicate, N callers; test the *relation*. §5.al |
| 4 | **Two witnesses that share an ancestor** | 2 | Cross-checking two builds/fixtures agrees perfectly, and both carry the inherited bug | Assert against the **source artifact**, plus a non-triviality assertion. §5.ac |
| 5 | **Asking for a thing vs. having it** (async seam) | 2 | A step drives a subsystem, records PASS, and the work lands 124 ms later | Assert the *state*, not the request. §5.ap |
| 6 | **A frozen or destroyed input** | 2 | A correct detector describing the design, because the value it reads is pinned by a clamp — or overwritten by a second feature that is *supposed* to overwrite it | Ask *what pins / what else writes this?* §5.ah, §5.aq |
| 7 | **The fix unblocks states that never ran** | 2 | A correctness fix makes a path reachable whose downstream has no tests and arrives already believed-in | Ask what downstream does with answers it never used to receive. §5.ak |
| 8 | **A GUI-thread block** | 4 | "Not Responding"; a dialog that installs/probes in its own button slot | `CLAUDE.md` rule; **procedure** — click during every long step |
| 9 | **A run that vanishes or hangs** | 3 | Exit 0 with no summary; progress dots then silence; a job that eats its timeout | Session sentinel; `faulthandler_timeout`. §5.ar |
| 10 | **A promise of completeness nothing sweeps** | 3 | An index missing 19 of 122 modules, decaying invisibly because a map is only ever wrong by omission | Derive the expected set from the filesystem. §5.af |
| 11 | **A number quoted from an open population** | 1 | A bound set from the legs that had finished — i.e. the fast tail — landing inside the healthy range | Close the population, or put the qualifier *in* the number. §5.ao |
| 12 | **A correction trusted more than a claim** | 3 | "You got this wrong", well-argued, applied faster than anything made in-house, and wrong | Scrutinise a correction like a claim. §5.u, §5.ax |

### E2. What a NORMAL failure looks like — and what is an ANOMALY

This distinction is the point of the directive, because the two need opposite
responses: a normal failure is *information* and you keep going; an anomaly means
**the run itself is not trustworthy** and its passes cannot be counted either.

**Normal** — one named expectation, one observed value, and the batch continues:

```
✖ expect-tracks 3 — found 0
✖ album "… (ripper)" — no build tag captured yet
```

Diagnose, fix, re-run. A script step failing does **not** stop the batch (only
`abort` does), deliberately: a run that stops at the first problem hides every
problem behind it, and a disc pass costs an hour nobody gets back.

**Anomalous — stop and investigate the RUN, not the feature.** Every one of these
has happened here:

- **No output where output was due.** Progress and then silence; a timed-out job
  with no stack. *The diagnosis existed and was discarded.*
- **A pass count that does not add up.** `passed + failed + skipped` ≠ collected,
  or a summary line missing entirely. Check `.pytest-session-complete`: absent
  means the run never reached session finish and **its exit code means nothing**.
- **Exit 0 with a truncated run.** Historically real: an `os._exit(0)` in product
  code ended pytest at 76% and CI called it green.
- **Many failures with one timestamp cluster.** Suspect one cause (E0.1) before
  writing more than one fix.
- **A step that passes in less time than the work takes.** A rip step that
  "passes" in under a second is an async seam (class 5), not a fast disc.
- **A dialog you did not expect, or one that will not close.** A modal over a live
  progress view, or a second one on top of the first (§5.ar).
- **A verdict of `not_determined` reported as a pass.** Tri-state is not boolean;
  absent evidence is not negative evidence and is certainly not positive.

### E3. The procedure

1. **Record the environment** (§0) and the **exact build**: `--version` output
   including the fingerprint, plus the AppImage's SHA-256. Two artifacts from two
   binaries are not interchangeable evidence.
2. **`--doctor` first.** It costs seconds and it fails on the things that would
   otherwise waste the disc pass.
3. **Run Tools → Run tests…, choosing Full acceptance** (324 steps at v0.6.65; 1,005 from TASKS R260, 1,204 once the census's twenty runs are counted, and the run states its own estimate when it starts)
   end to end. Only a Full acceptance run counts as evidence. Do not stop at the first failure.
   **Since TASKS R260 (2026-12-04) Full is every pre-built test once, and the
   discs it asks you for; since TASKS R362 (the owner's *"Your turns first
   (Recommended)"*, 2026-12-16) every step that needs you comes first; since
   TASKS R388 (the owner's words of 2026-12-19, *"do not ask for specific disk,
   as not all people have that"* and *"keep the test as easy and simple as
   possible"*) it asks for discs by what they are, in any order, each in once.**

   **The discs it asks for, in its own words** (`uiscript/disc_roles.py`):

   | What the run asks for | Why | Needed |
   |---|---|---|
   | A CD that MusicBrainz knows, with at least 5 tracks, in the drive when you start (one AccurateRip knows too lets every accuracy check give a verdict) | most of the run rips and re-reads this disc | **required**: E stops the run without it |
   | A disc MusicBrainz does not know, if you have one (a CD-R of your own recordings is the surest) | the run rips two of its tracks as an unknown album (Z11 to Z13) | optional |
   | A CD-R you burned, if you have one | the run checks that the drive and the rip's report both say it is a recordable disc (Z19) | optional |
   | A scratched or damaged disc, if you have one: click *This disc is damaged* in the test console before you close the tray on it | the run reads it with the secure re-read and records what the drive does (Z2, Z6, N2 to N6) | optional |
   | Two discs from the same set (disc 1 and disc 2 of one album, say), one straight after the other, if you have a set | the run checks each disc's number, the set's total, and that both carry the same album name (Z20) | optional |

   One disc fills every need it meets: a CD-R of your own recordings is both
   the second row and the third. Start the run with the first row's disc in and
   **stay for its first hour or two**. After the opening (A to E2, U and U3,
   about two minutes) the tray opens and the console lists what the run still
   wants (Z7). Put in any disc you have, one at a time, in any order: the run
   reads each once (Z8: one `cyanrip -I` probe with the drive's read-speed cap,
   the Disc census of that disc), says what it is and how each fact is known
   (measured: MusicBrainz's answer, the track count, the drive's CD-R answer;
   offered by you: damaged; recognised: this rig's own disc), and runs every
   part it fills before it asks for the next disc; a disc that fills nothing
   still wanted is counted, and that is all. Each wait is up to twelve hours.
   **When you have no more discs, close the tray with nothing in it** (or put
   back a disc this run has already read): whatever is still wanted is
   declined, not failed, and Z21 says which disc filled which need and which
   were declined and why. Then it asks for the disc you started with, back
   (Z17, your last disc change and the run's one return; nothing if it is in
   already), probes it once more (Z14, the fork's A: the loop's two ends are
   each a change of disc minutes apart), and a few minutes later asks for two
   presses of the drive's eject button: one while `cyanrip -f` searches (X8, on
   `.42` or later; click *I am at the drive* first, and the tray should open) and
   one under a locked rip (X7). Whenever the tray opens, leave it open with the
   same disc in it: the step looks for that and closes it. **Then you can
   go**: that disc runs F to Q alone, about eleven hours on the rig on
   2026-12-14, and the run **ends by itself** at Q. If you are not there, the
   loop ends after twelve hours with no disc, its needs are declined, and Z17
   finds the disc you started with still in and the run goes on.

   **The sections written for this rig's own discs** (the owner's decision of
   2026-12-19, *"Rig section if recognised"*) run only when the run recognises
   the disc by its MusicBrainz disc ID (`if-disc is`), and are declined, not
   failed, on anyone else's: on this rig's start disc (`pNtImOkdBm9RMBIalzx0w9cfsYY-`),
   the drive tests on its tracks 3 and 5, which this drive reads oddly (R1, R2,
   R4, P6, W1 to W3, Y1 to Y8, X3, X4: the fork's open drive rows); on this
   rig's damaged disc (`zxtbw2JgJ.kZBiyIcKOQvn2ZTUM-`, disc 1 of a four-disc
   set, 18 tracks), tracks 17 and 18 (Z3, Z15, Z16, Z4, Z5, Z18) and the re-read
   of tracks 1 to 17 (N3); any other damaged disc gets N6, every track.

   **Disc changes, with the owner's discs** (their start disc, one burned CD-R and
   three discs of one four-disc set, one of them the damaged disc 1): until
   R388, eight (two census discs, the start disc back to end the census, Z14's
   two, the CD-R for Z10, the damaged disc by title, the start disc back at Z17;
   the CD-R left out of the census, or Z10 would have declined it as a disc
   already read); now five (the four other discs, each once, then the start
   disc back at Z17, the one return). Put the three discs of the set in a row
   and the first two of them fill the set's need. Until R362 the swaps came after
   Q (R356), so on 2026-12-14 the first by-hand step came 10 h 15 min in, at
   about 4 AM. **The console-close step (Z9, the fork's PP-13) left the Full
   run**, because closing the console ends a run: it is its own pre-built test,
   *Close the console mid-rip* (`closeconsole.txt`, about two minutes), run
   straight after a Full acceptance run with the disc you started with still
   in. The single tests (Read-speed cap, Drive speed, the Disc census and the
   rest) stay on the Run tests screen as they were, and four bundles join them:
   Drive tests, All discs census, Damaged disc and Short checks. **Full
   acceptance, one disc** (the owner, 2026-12-09) is the part on the disc you
   start with, alone: every section but the disc loop (Z7, Z8, each disc's
   parts, Z21) and Z17, so no swap asks for a disc and only its last step, Z9's
   close, is by hand; since R388 it runs on any disc MusicBrainz knows with at
   least five tracks, declining this rig's own sections on any other.
   It is not evidence; the run a round closes on is the whole one.
4. **Upload the test bundle**, not a transcript. One file, self-describing,
   with the exit code (tri-state — `null` for a child never reaped is a real
   answer), the exact argv as spawned, and complete output with stderr merged and
   any elision counted.
5. **Classify every failure against E1**, then **collapse them to root causes**
   (E0.1). Report the count of *causes*, not the count of *symptoms*.
6. **Then, and only then, scrutinise the passes** — E4.

### E3a. The Full acceptance run's discs, at a glance

![The Full acceptance run's discs, top to bottom. The disc you start with: a CD that MusicBrainz knows, with at least 5 tracks, in the drive when you start; section E stops the run without it, the one need it cannot do without. Sections A, B, C, D, D2, E, E2, U and U3 take about two minutes. Z7, next-disc: the tray opens and the console lists what is still wanted, the 4 needs below; put in any disc, one at a time, in any order, and click This disc is damaged first for a damaged one. Z8: one cyanrip -I probe, then classify-disc; one disc fills every need it meets, and no need is filled twice. Every part the disc fills runs, then the next ask: Z11, Z12 and Z13 for a disc MusicBrainz does not know; Z19 for a CD-R you burned; Z2 to Z6, Z15, Z16, Z18 and N2 to N6 for a scratched or damaged disc, some only on this rig's own disc; Z20 for two discs from one set. When you have no more discs the loop ends: the tray closed empty, a disc already read put back, no disc in 12 hours, or 6 discs read; every need still wanted is declined, not failed. Z21, disc-needs: which disc filled which need, and which were declined and why. Z17: the disc you start with, back, the run's one return, then a few more minutes with you. F to Q: that disc, alone, and the run ends by itself.](diagrams/full-run-discs.svg)

*Generated, never drawn by hand: `python3 scripts/emit_diagrams.py`
(`scripts/diagramgen/disc_flow.py`); the needs are read from
`uiscript/disc_roles.py`, the verbs from `uiscript/verbs.py`, and the sections,
the loop's count and its wait from `rig_scripts/fullacceptance.txt` and its block
`discloop.txt`, so a renamed section or need makes the generator fail.*

*In words* (from `rig_scripts/fullacceptance.txt`, its blocks
`discloop.txt` and `referenceback.txt`, and `uiscript/disc_roles.py` and
`disc_ledger.py`): the run starts on any CD MusicBrainz knows with at least five
tracks, and section E stops it if the disc is not one. After about two minutes
the disc loop (Z7, `run-block discloop ×6`) asks for any other disc: each new
disc is probed once (Z8), classified (`classify-disc`, one disc filling every need
it meets), and every part it fills runs before the next ask. Click *This disc is
damaged* in the console before you close the tray on a damaged disc. Closing the
tray empty, putting back a disc already read, twelve hours with no disc or six
discs read ends the loop, and whatever is still wanted is declined, never failed.
Z21 then says which disc filled which need, Z17 asks once for the disc you
started with, and the long part runs on it alone. The rig's own sections run only
on a disc the run recognises by its MusicBrainz disc ID (`if-disc is`).

### E4. Scrutinising a pass (the part that is usually skipped)

A pass is a claim, and this project's record is that a wrong pass costs more than a
failure, because **a failure gets investigated and a pass gets cited**. For every
step that passed, the run report must be able to answer:

- **Could it have failed?** Name the condition that would have made it fail, and
  whether that condition was reachable in this run. A check satisfied by finding
  nothing is decoration (class 1).
- **Did it verify the thing, or the request for the thing?** (class 5)
- **Was it verified where it could fail?** An invariant confirmed under conditions
  that arithmetically force it has not been tested.
- **What was the input, and what pinned it?** (class 6)
- **If the other side relabelled this without changing the artifact, would the
  answer change?** If yes, the check is keyed on a label, not an identity (class 3).
- **Is any verdict `not_determined`?** Those are neither passes nor failures and
  must be listed separately, never folded into the pass count.

### E5. Documenting it — a run is not finished until it is a ledger row

The output of this procedure is **one row appended to the §5B evidence ledger** in
`testing.md`, plus the bundle. The row records `partial` unless **every** step
passed in that single run — that is the maintainer's ruling and the reason the
ledger holds partials at all: a ledger of successes only makes the denominator
invisible. `tests/test_no_stale_version_claims.py` parses the table, so the row is
not decoration — it is what a future version bump is allowed to claim.

**The reading of a run is the `README.md` of the folder it is filed in**, from the next
run we read, the same on both sides (`docs/handshake/draft-shared-v15/lap-format.md` §6). It opens with
the pair and both commits, the bundle's SHA-256 and size, when the run began and ended in
UTC, and whether the pair was the newest at both. Then three headings, by these words:
*What it establishes*, each close condition and each item that waited for a drive, with
the file and line that shows it; *What it does not say*, what was not run and what a
reader might wrongly take from it; and the last, below, each of its items with an owner.
The lap that follows says what the README found, and does not replace it.

**That last heading is *Questions, gaps and next time*** (TASKS R463, the
fork's practice since the owner's word of 2026-11-03: *"note everything you question and
may be missing, plan to add for next time, or have additional info"*;
`cyanrip-handshake.md` §7.7p, row 19). Four parts, each item naming its log file and
line, what would settle it and who has it, and each that needs work becoming a row of
`TASKS.md`:

- **Questioned:** a value or a wording that looks wrong, is not explained, or claims
  more than was seen.
- **Possibly missing:** a line, field, step or file that was expected and is not there.
- **To add next time:** the log line, field, step or disc that would have answered it.
- **More than we asked:** what the logs hold beyond what was asked.

## Part F — Hardware, firmware and programming edge cases: what the Full acceptance run covers

**Why this part exists** (TASKS R265). The owner, 2026-12-04: *"if you have a full
acceptance test, you might as well make it count right? get every test, edge case,
cool down, heat up, speed low hi, locking, unlocking, everything that i cant think
of that are firmware, programming, or odd hardware edge cases"*. This is the
inventory: each case, why it matters for a bit-perfect rip or for us, whether the
Full acceptance run covers it and in which section (the letters are
`fullacceptance.txt`'s, each with its severity and tier in `docs/testing.md` →
*Acceptance severity* and *Acceptance tiers*), and the plan. A case is one of:

* **Covered** — Full already ran it before R265;
* **Added** — R265 built it into Full (R1, R2, Y8, and new steps in U, U2 and Z1;
  since TASKS R388 Z1's steps are in the disc loop's Z7, Z21 and Z17);
* **By hand** — it needs a person, so it sits beside a disc change (Z7 or Z17), where the
  person already is, never on a call-back of its own (since TASKS R362 every
  by-hand step of the Full acceptance run is in its first one to two hours);
* **Disc-gated** — it needs a disc with the feature; the census (Z7) finds one if
  the owner has it;
* **Needs the fork** — cyanrip asks the drive nothing that answers it yet; asked
  in our round 45 lap 1;
* **Owner** — buildable, but it crosses a line the owner draws (see the end);
* **Rejected (unsafe)** — never built, for the reason given.

**The safety rules every row was held to.** Never write firmware or send WRITE
BUFFER; never send MODE SELECT or a vendor command that changes a drive setting
(Pioneer's PureRead and quiet mode included); never induce a SATA reset, bus reset
or power cut; never write a disc. Read-only queries and START STOP UNIT are the
only commands to the drive a test may cause, every command to the ripper passes the
argv chokepoint (Critical rule 12), and a new host probe would go through the
dependency subsystem as a declared optional tool (Critical rule 6). **R265 sends
the drive nothing new**: its two verbs read answers cyanrip already asks for before
every read (INQUIRY, GET CONFIGURATION, MODE SENSE (10) for every page under all
four page controls; `cyanrip@89593eb:src/cyanrip_main.c:630-669`), and the cold
start uses the drive's own standby timer, not a command.

**What the first reading found, from the drive's own filed bytes** (the BDR-209D's
MODE SENSE reply pinned in `tests/test_drive_speed.py`, decoded by
`drive_declared_pages.py`): the drive retries a bad read **3 times itself** (page
01h byte 3), keeps its **read cache on** (page 08h, RCD 0), goes **idle after 20 s
and to standby after 8 minutes**, both enabled (page 1Ah), and declares its tray
lock supported and, at that moment, held (page 2Ah byte 6). No page 0Dh came back,
so its inactivity multiplier is not read.

### F1. Thermal

| Case | Why it matters | Full covers it? | Plan |
|---|---|---|---|
| Cold start: the first rip after the drive sat idle long enough to spin down | A cold laser, motor and disc read differently; tracks 3 and 5 of the reference disc already read right in some sessions only (the fork's HW-25) | **Added**, R1 | Thirty minutes with nothing touching the drive (nearly four times its declared 8-minute standby), `expect-drive-free` either side, then tracks 3 and 5 as the first reads, with C2 (`(read-c2)`) and the drive's declared settings from that rip's record |
| Heat soak: several back-to-back whole-disc reads, then the same rip | Hours of reading is as hot as a normal day gets; a drive that reads worse hot would misplace the blame on the disc | **Added**, R2 | Straight after R's five whole-disc rips (each with its securing pass): the same two tracks, `compare-conditions` cold against hot per track, `compare-drive-declared cold heat`, the kernel's lines |
| CRCs, read speed, C2 counts and retries compared cold and hot | The four things that would move | **Added**, R1 and R2 | AccurateRip result and CRC32 (`record-accuracy`), the read-speed cap (`record-drive-speed`), C2 per sector and paranoia's retry counters per track in each `-j` record (the bundle carries them), compared per track |
| The drive's standby timer | Says how long "idle" has to be | **Added**, U and R1 | `record-drive-declared` decodes page 1Ah (idle and standby timers) and 0Dh (inactivity multiplier) |
| The drive's temperature | Would make hot and cold a number, not a history | **Needs the fork** | MMC has no temperature command; SPC's LOG SENSE temperature page (0Dh), if the drive lists it on page 00h, is a read cyanrip does not make (round 45 lap 1, S1) |

### F2. Speed

| Case | Why it matters | Full covers it? | Plan |
|---|---|---|---|
| Low, middle, high, the cap, above the cap | The drive may read hard tracks right only at some speeds (R255, HW-25) | **Covered**, Y1 to Y4 (the drive's own, 4x, 24x, 48x above the declared 40x, HW-9); **Added**, Y8 (1x and 40x) | Y8 reads track 3 at `-S 1` and `-S 40`, then unset, each followed by the cap |
| A speed change mid-run | A set speed may stay set, or move the cap | **Covered**, Y5 (unset after Y2 to Y4) and Y8 (unset after 1x and 40x); U2 names the step after which the cap moved | Within one rip: not built. cyanrip sets the speed once per run of it, and EAC does the same, so no read changes speed mid-track |
| `-S` per rip against the drive's own default | Our rips set no speed (the default) | **Covered**, Y1 and Y5 against Y2 to Y4; Y8 | — |
| CRCs match across speeds; the offset does not move with speed | An offset that moved would shift every sample | **Covered**, Y, and **Added**, Y8: AccurateRip checks each read at this drive's offset, so a one-sample shift would miss | An offset-finder run at a set speed: **Needs the fork** (whether `-f` honours `-S`; round 45 lap 1, S7) |

### F3. Tray and lock

| Case | Why it matters | Full covers it? | Plan |
|---|---|---|---|
| Lock and unlock | A tray that opens mid-read loses the rip | **Covered**: app rips send `--lock-tray` (`.37`, HW-26); X4 and X5; **Added**: the drive's Lock State bit read at U, R1, R2 and U2 (page 2Ah byte 6) | —. **Asking is not holding** (TASKS R267): on 2026-12-04 every rip asked and none held (`Tray lock: not held: libcdio returned "driver operation not permitted", with no sense data`); since `.38`, which opens the drive for writing under `--lock-tray`, every log that asked has printed `held` (from 2026-12-10; our round 46 lap 8 S40), and on 2026-12-19 the tray still opened under a held lock when its button was pressed (S30). Every tray step reads the rip's own row before it relies on a lock |
| Eject while locked (refused?), and an eject request during a read | The lock's point is the refusal | **Added**, X7 (Read-speed cap's G2), on the owner's *"Allow, as a measurement"*; its second step is **by hand** | Two steps under one app rip of tracks 1 to 3 that reads with `--lock-tray`, the one argued exception to `cycle-tray`'s refusal under a rip, and only for a locked rip of this script's on a build that lists the flag. First `eject-while-ripping`, a software request by `eject`'s CD-ROM method alone (its SCSI method allows removal first and would lift any lock). As we read the Linux cdrom driver (`drivers/cdrom/cdrom.c`, `cdrom_ioctl_eject`; not re-read here), CDROMEJECT is refused with EBUSY while another program has the drive open, before the drive is asked, so that request measures the kernel; a refusal in those words is said as "refused by the kernel (the device is open), so the drive's lock was not reached". Then the real check, `press-eject-button 120`: a person presses the drive's own front-panel button once, which is what PREVENT MEDIUM REMOVAL guards, and clicks *I pressed the eject button* in the console; nobody there is "not measured". Each says whether the tray moved and how the rip ended, closes a tray that opened once the rip is over, and never fails; `record-accuracy` records the rip's CRCs and AccurateRip results, and X6's kernel log covers the moment. **Only over a lock that holds** (TASKS R267): both first wait for the live rip's own `Tray lock:` row and go on only if it says held. On 2026-12-04 no rip's lock held (every row, 132 at a line start in 34 filed files, `not held: libcdio returned "driver operation not permitted", with no sense data`; the fork's round 44 lap 7 S7 reads it as libcdio opening the drive read-only, which we have not verified), so on that rig both record "not measured" and the prompt never appears |
| A lock left after a SIGKILL (HW-26) | SIGKILL runs no release | **Covered**, X4 then X5 | —. G's `held-is-measured` never assumed the lock held, but its line said the tray stayed shut because of the lock; since R267 it names the SIGKILLed rip's `Tray lock:` row as where to read whether one held. With every row `not held` on 2026-12-04, X4 and X5 measured no lock |
| The tray closed with no disc | The drive and the window's disc read meet an empty tray | **By hand**, Z7 (added; Z1 until TASKS R388) | The disc loop ends when you close the tray with nothing in it; Z21's `record-kernel-log emptytray` then keeps the kernel's lines |
| The same disc put back | A reload may reset the cap or the disc read | **Covered**, X5 (three cycles with the disc in); Z7 never counts a disc twice | — |
| A fast swap | The window must see the new disc, not keep the old one | **Covered in effect**, every Z8 ask and Z17: `next-disc` and `swap-disc` pass only when a different disc ID shows | A deliberately timed fast swap: not built; nothing can time a person's hand |
| The tray open at the start | The window's first disc read finds no disc | Not built | An unattended run cannot start with its tray open and still read the disc it starts with; Z7's empty-tray close (Z1's until TASKS R388) exercises the same no-disc path |

### F4. Power and link

| Case | Why it matters | Full covers it? | Plan |
|---|---|---|---|
| The drive in standby, then woken by a read | Spin-up, focus and the cache start empty | **Added**, R1, by the drive's own standby timer | An explicit START STOP UNIT (stop, then a read wakes it): **Needs the fork**, on the owner's answer to decision 1 (round 45 lap 1 S4); nothing persistent either way; X7's button press (F3) is this table's other by-hand step |
| Host suspend and wake, restart, full power-off | The cap moved across deep sleeps (HW-12) | **By hand**, after the run: Z17 says it, each followed by a Disc census run | Read-speed cap's own after-run steps; Full's last section ends the run, so Z17, the person's last disc change, is where a person reads them |
| A SATA link reset, observed passively | A reset or a link stepped down to UDMA/33 between reads (HW-24) would explain a read difference | **Covered**: `record-kernel-log` (U2, X6, Y7, Z6, each census disc) and `record-drive-speed`'s SATA link from sysfs; **Added**: R2 (`thermal`) and Z21 (`emptytray`, in Z1 until TASKS R388) | Inducing one: **Rejected (unsafe)** |

### F5. Cache

| Case | Why it matters | Full covers it? | Plan |
|---|---|---|---|
| Cache defeat | A re-read served from cache proves nothing | **Covered**, P (`cd-paranoia -A`), X2, the `Cache model:` line in every log | — |
| FUA | — | **Rejected (not applicable)** | Audio is read with READ CD (BEh), which has no FUA bit; only READ (10) and (12) carry one. Paranoia defeats the cache with a far seek, which P measures |
| The cache-size probe | Sizes the far seek | **Covered**, P and `--cache-probe` in W and Y | — |
| A re-read after the cache warmed | The second read of a track straight after the first | **Covered**, W1 and W2 (tracks 3 and 5 three times each, back to back) and Y (three per speed) | — |
| The drive's own read-cache switch (RCD) | A drive with its cache off reads differently | **Added**, U and R1 | Page 08h decoded; the BDR-209D reads RCD 0. Turning it off would be MODE SELECT: **Rejected (unsafe)** |

### F6. Read features

| Case | Why it matters | Full covers it? | Plan |
|---|---|---|---|
| C2 on and off | The drive's own error flags against paranoia's verdict | **Covered**: app rips without, X3, X4 and Y with `--read-c2`; **Added**: R1, R2 and Y8 with it | — |
| Over-read into lead-in and lead-out | EAC's over-read option; a drive that cannot is an offset limit | **Covered**, T4 and T5 (bounded `-O`) | — |
| HTOA and a pregap before track 1 | Audio before track 1 is lost without it | **Disc-gated**, Z7 (HW-11, HW-21); P4 compares every rip's pregaps | — |
| Pre-emphasis | The flag must survive into the files | **Covered**, P3 and the sub-code read every rip makes (HW-23); a pre-emphasised disc: **Disc-gated**, Z7 (HW-7) | — |
| Data tracks and Enhanced CD | The TOC and the AccurateRip ID change | **Disc-gated**, Z7 (HW-15); Test 13 | — |
| CD-TEXT | Tags from the disc | **Disc-gated**, Z7 (HW-4) | — |
| ISRC and MCN | Provenance codes | **Covered**, T1 and T2; the `Disc MCN:` line every rip (HW-19) | — |
| Subchannel | Where ISRC and pre-emphasis come from | **Covered** through T1 and HW-23's per-track read | — |
| The accurate-stream flag | Whether paranoia must work harder | **Covered**, drive setup and every log's `Accurate stream:` line (HW-5) | — |

### F7. Errors and timeouts

| Case | Why it matters | Full covers it? | Plan |
|---|---|---|---|
| The damaged disc | The case paranoia exists for | **Covered**, Z2 to Z6; **Added** (TASKS R277), its whole-disc secure re-read, N2 to N5, straight after Z6 while the disc is in | — |
| Retry limits | `-r` bounds the frame retries | **Covered**, `-r 5` everywhere, `-r 12 -Z 4` in Y6; **Added**: the drive's own retry count (page 01h; 3 on the BDR-209D) | Changing the drive's count would be MODE SELECT: **Rejected (unsafe)** |
| The per-track re-read time limit | A securing pass must end | **Covered** where it bites: every app rip's securing pass sends `--reread-time-limit`; Z on the damaged disc | — |
| The chase budget | Secure re-read's reads | **Covered**, N and R | — |
| A step timeout | A read that hangs must be killed | **Covered**, X4 (`cyanrip-timeout 30` kills a read) | — |
| A cancel at each phase | Each must leave a signed log and a free drive | **Covered**: the album pass (I), the console closed mid-rip (Z9, since TASKS R362 its own test, *Close the console mid-rip*, since closing the console ends a run), SIGKILL (X4), SIGTERM on the damaged disc (Z4); the securing pass is the unknown-disc test's G, in Full since TASKS R277 as Z13 when an unknown disc is put in | Identify: not built (a disc read has no cancel; a rescan replaces it). Verification, encoding and the post-rip checks: not built, they have no cancel and run to their end |

### F8. Contention

| Case | Why it matters | Full covers it? | Plan |
|---|---|---|---|
| Another process holding the drive (udisks, a file manager) | Its reads interleave with ours | **Covered** passively: `expect-drive-free` (fuser) before the reads that matter (J, X4, R1) | Starting one on purpose: not built |
| Our own second open during a rip | Two readers on one drive | Refused by design: the `cyanrip` verb will not open the drive under a rip (measured 2026-08-24: a cache probe opened the drive 1.2 s into a whole-disc rip) | Kept refused, on the owner's answer to decision 5 |

### F9. Long-run stability

| Case | Why it matters | Full covers it? | Plan |
|---|---|---|---|
| Repeat-rip consistency | The same disc must give the same CRCs | **Covered**, R (five rips, `same-crc`, `verified`) | — |
| The drive after hours | Drift over a night | **Covered**, W2 late against W1 early, U2 against U; **Added**, R2 against R1, and the drive's declared settings start against end (U2) | — |

### F10. Firmware

| Case | Why it matters | Full covers it? | Plan |
|---|---|---|---|
| MODE SENSE pages, GET CONFIGURATION features and GET PERFORMANCE, before and after | A drive whose declared settings move mid-run has a state we must not blame on a disc | **Added**: `record-drive-declared` at U, R1, R2 and U2; `compare-drive-declared first end` (U2) and `cold heat` (R2) name every feature and mode page byte that changed; GET PERFORMANCE stays `record-drive-speed`'s | — |
| The firmware revision recorded | A firmware update changes what the drive does | **Added**: INQUIRY's revision in every `record-drive-declared` line, beside every log's `Drive used:` line | — |
| A vendor-specific behaviour (Pioneer's quiet mode and PureRead) | The fork's rows name it as a candidate for the moving cap | **Covered**, read only: `--read-vendor-settings` (READ BUFFER) in U, W1 and X | Setting it: **Rejected (unsafe)** until the owner says otherwise. The saved form is persistent; the unsaved one of quiet mode is forgotten at power-off (the owner's test, 2026-12-26), and the owner allowed that one form in one test the same day, run and done (TASKS R441); in a rip it waits for their word (TASKS R447) |
| The drive's power state (active, idle, standby) at open | Would say cold or warm without inferring it | **Needs the fork** | GET EVENT STATUS NOTIFICATION, power class (round 45 lap 1, S2) |

### F11. Found while taking the inventory

| Case | Why it matters | Plan |
|---|---|---|
| The *Repeat rips ×5* pre-built test ran every setup block, the damaged disc's included | With the reference disc in, `needdamaged`'s `expect-tracks 18+` failed and its `abort-if-failed` ended the run before the first rip (since R260 added the setup blocks for the bundles) | Fixed in R265: it runs the ripper, offset and disc setup only, with a regression test |
| The declarations are asked once, before the read | A drive that changes during a rip shows only at the next run of cyanrip | **Needs the fork**: the same questions asked again at the end (round 45 lap 1, S5) |

### F12. Rejected as unsafe, and why

* **WRITE BUFFER (3Bh), Pioneer's vendor command 0xFA, any firmware download or
  decryption**: writes the drive's firmware; one mistake ends the drive.
* **MODE SELECT, any page** (power timers, read cache, the retry count, a speed
  page): with *save* it is persistent, and every later program inherits it; without
  it the drive still carries it until a reset. A ripper must leave the drive as it
  found it.
* **A vendor command that sets PureRead or quiet mode**: persistent when saved. Quiet
  mode's unsaved form lasts until the power goes, and still outlives the test unless it
  is put back; the owner allowed that one form in one
  test on 2026-12-26, which puts it back (TASKS R441).
* **Inducing a SATA link reset** (sysfs host reset, `hdparm -w`), a bus reset, a
  power cut, a cable pull, or **ATA SLEEP** (`hdparm -Y`, which only a reset wakes):
  each can leave the drive offline (HW-24's capture shows how that ends).
* **Writing a disc**, or blanking a CD-RW.
* **`eject -x`** (a speed set around the argv chokepoint) and **`eject -a`** or the
  `dev.cdrom` sysctls (kernel settings that last until a reboot).

### F13. What needs the owner's word, and the owner's answers

**Answered 2026-12-04:** 1, *"Ask the fork for a flag (Recommended)"* (round 45
lap 1 S4; R1 keeps relying on the drive's own standby timer meanwhile); 2,
*"Allow, as a measurement (Recommended)"*, built as X7; 4, *"30 minutes
(Recommended)"*, as built; 5, *"Keep refusing (Recommended)"*. 3 was not asked:
R1 and R2 stay in the Full acceptance run only, as recommended.

**X7 needs a person, so since TASKS R362 the Full acceptance run asks for it
while you are there.** Until then X7 ran about ten hours in, and on 2026-12-14
its press prompt came at about 4 AM, found nobody and recorded "not measured"
after two minutes. It is now the last of the Full acceptance run's turns for you, a few
minutes after the reference disc goes back (Z17); the rest of its rip runs on
alone. In the *Read-speed cap* single test, the *Drive tests* bundle and the
one-disc run it is still where it was, mid-run, and needs someone at the drive.

**And only where the lock holds** (TASKS R267). Both X7 steps now wait for the
live rip's `Tray lock:` row and act only on `held`. On the rig no lock held on
2026-12-04; since `.38` every log that asked has printed `held` (from 2026-12-10;
our round 46 lap 8 S40), so X7 asks for the press there. On 2026-12-19 it was
pressed, and the drive reported its tray open while the rip still held it (S30).

1. **An explicit spin-down (START STOP UNIT).** R1 uses the drive's own standby
   timer, which needs nothing new. **Recommended: (A)** ask the fork for a
   flag that sends START STOP UNIT (stop) and exits, so it passes the argv
   chokepoint and the routing rule; (B) the kernel's `CDROMSTOP` from the host in
   Python, a new kind of drive access from the app; (C) `sg_start` from sg3_utils,
   a dependency not in `DEPENDENCIES.md`.
2. **An eject request under a live, locked read.** **Recommended: (A)** an argued
   exception to `cycle-tray`'s refusal, `held-is-measured` only, on a build whose
   contract lists `--lock-tray` (a refusal is the pass; a tray that opens loses
   that one rip and is a finding about the lock); (B) leave it to X5.
3. **A Thermal bundle on Run tests** (R1, R, R2, about 4 to 8 hours). Built and
   measured: one more row puts the Run tests window at its 1,100 px height cap
   (`tests/test_ui_opens_full_size.py`). **Recommended: (A)** keep R1 and R2 in the
   Full acceptance run only until the list can take a row; (B) drop another row.
4. **The idle before R1.** **Recommended: (A)** thirty minutes (nearly four times
   the declared standby); (B) sixty, for a cooler drive, at half an hour more.
5. **Our own second open during a rip.** **Recommended: (A)** keep the refusal;
   (B) an argued exception that runs one `cyanrip -I` under a rip, to see whether
   the rip stays bit-perfect.


### F14. What the Full acceptance run still cannot do, and why

**Why this section exists** (TASKS R277). The owner, 2026-12-05: *"make the full
acceptance run test for everything it can. if there are other things you need
then spell them out and why the full acceptance run will not do it"*. R277 put
the two remaining script-reachable tests into Full: the damaged disc's
whole-disc secure re-read (N2 to N5, right after Z6 while that disc is in, so it
costs no swap) and the unknown-disc path (Z10: after the census the run asks for
a disc MusicBrainz does not know; skipping it, or a disc MusicBrainz knows,
declines it, never fails it; the census of 2026-12-04 found one, the 16-track
disc `PKt4tUZ9zkm_5aEh6ButPQLlNs0-` that neither MusicBrainz nor AccurateRip
knows, first met in the round 30 runs, our round 30 lap 8 S17; since TASKS R388
the unknown-disc path runs in the disc loop, on whichever disc MusicBrainz does
not know, and nothing keys on this disc's ID). What is left
below is each thing Full still cannot do, why, and what to do instead. The
User Guide's *Running the full acceptance test* carries a short version
(`help_content.py`).

| What | Why Full cannot do it | What to do instead |
|---|---|---|
| A restart, a full power-off and a suspend of this computer, each followed by a Disc census | A test run cannot carry on across a reboot or a suspend of its own computer: the app, its runner and the session end with the machine, and nothing restarts them. The cap moving across deep sleeps (HW-12) is what each would measure | **By hand, after the run** (Z17's by-hand lines, Z1's until TASKS R388; TASKS R265 F4): suspend and wake, then run *Disc census*; restart, then *Disc census*; power off fully, then *Disc census*. Send each run's bundle: three bundles, each `record-drive-speed census` and the kernel's lines |
| The Walkthrough pictures (`walkthrough.txt`) | They must be taken in a fresh Linux account after first-run setup, so no real name, path or library shows in a picture (KDD-42 W2). A run in the owner's account cannot be that, and the pictures are not acceptance evidence | Run *Walkthrough pictures* in a `demo` account on the rig, on a commercial disc AccurateRip and CTDB both know (KDD-42 W5) |
| The drive's own eject button under a tray lock (X7's second step), with nobody at the drive | A script cannot press a button. The lock itself reads `held` in every log that asked since 2026-12-10 (`.38` on; our round 46 lap 8 S40), where every `Tray lock:` row of the owner's run of 2026-12-04 read `not held` (the fork's round 44 lap 7 S7; HW-26). Pressed once, on 2026-12-19: the tray opened under the held lock and cyanrip stopped the rip (S30). In the one-disc run of 2026-12-22 nobody was there, so the press was not measured | Be at the drive when X7 asks, a few minutes after the disc you started with is back, press the button once, and click *I pressed the eject button* in the console |
| The drive's own eject button under `cyanrip -f` (X8, the fork's HW-36), with nobody at the drive | The same: a script cannot press a button, and a software eject is refused by the kernel while cyanrip has the drive open. No run has carried X8 yet | Be at the drive when X8 asks, just before X7, on the fork's `.42` or later: click *I am at the drive*, then press the button once when the window says so |
| Discs the owner may not have: pre-emphasis, a track before track 1 (HTOA), CD-TEXT, an MCN, a data track or Enhanced CD, a non-ISO ISRC | Each needs a disc that carries it. Full's census (Z7) reads every disc the owner has and records each of these when present; the census of 2026-12-04 found none | Lend or buy such a disc and run Full (or *Disc census* then the test that uses it); a pre-emphasised disc also lets P3 grade real de-emphasis |
| The offset refusal (E2's graded path, the one N/A step) | It needs a drive AccurateRip does not list; the rig's BDR-209D is listed, so the step changes nothing there | Run Full on a drive AccurateRip does not list |
| A second machine and a second distro | 0.8.1's bar is every test green in one run, twice, on two machines and two distros (`CLAUDE.md`, KDD-35); one rig cannot be two | Run Full on a second computer with another distro |
| Tools → Uninstall Platterpus… | It removes the app under test, its settings and its logs, mid-run | By hand, before a run: Part A's procedure (A1 and A2), whose checks the uninstaller's own re-scan makes, then the Full acceptance run on the reinstall |
| A real self-update | It needs a newer published release to update to, and releases are held. What Full does test of the update path: section A's `expect-newest-pair` reads both projects' release lists and fails unless this app is our newest release and the ripper the fork's newest, and B round-trips `update_channel` through the validator. The download, the attestation check and the swap of the running AppImage are not run | When a newer release exists: run the older AppImage, Check for updates, install, and run Full on the result |
| A fresh first-run setup | It needs a machine without the `ripping` container and the exported ripper; the Full acceptance run runs on a set-up machine, and setting up again would replace the build under test | Part A's procedure (A3 to A5) after an uninstall; the setup window keeps its time and the Full acceptance run's S reads it back (`expect-installed setup`); `platterpus --install-ripper` for the ripper alone |

**The features being built for 0.7.134 on other branches.** Each gets a Full
section once it merges; the section each should get, so the follow-up is
mechanical (each is UX or ARCHIVAL as declared in `docs/testing.md` before it
runs, and Full-size unless said):

*Where they stand, 2026-12-21:* every one has merged (TASKS R216, R217, R218,
R210, R211, R214 and R207 done; R204 built, in progress until it is run on real
old rips). Only R217's formats have their Full sections, K5 to K9, one track in
each (with R318's AAC); the run's baseline, before section A, sets extra
formats, the playlist, the cover size limit and rip on insert to their shipped
defaults (none, off, no limit, off). The other rows below are still to build. Since TASKS
R388 the census and Z10 are the disc loop (Z7, Z8, each disc's parts), so a row
that says *census* or *Z10* means the loop's disc and its unknown-disc part
(Z11 to Z13).

| Feature (TASKS) | The section Full should get |
|---|---|
| Several output formats in one rip (R216) and ALAC, Opus, Vorbis and AIFF (R217) | A two-track rip with every derived format chosen at once, after K3: `expect-derived-output <fmt>` for each, each checked against the FLAC master; then K4 restores FLAC alone. ARCHIVAL for each lossless format (its decoded audio must match the master), UX for the lossy ones, as K1 |
| An M3U playlist beside the rip (R218) | After F: the playlist exists, lists every track file of F's rip in order, by relative path, and each path resolves. UX |
| A cover size limit or resize on embed (R210) | In K or after it: a rip with the limit set below the release's cover, then `expect-cover-art` reading the embedded picture's size within the limit, and the limit back. UX |
| The MusicBrainz submit link for an unknown disc (R211) | In the disc loop's unknown-disc part (Z10 until TASKS R388), after Z11: the link is offered for the unknown disc and is the disc's own `musicbrainz_submit_url` (read, never opened). UX |
| Rip on insert (R214) | At a swap: turn it on before the census's first swap and off after, so the disc put in starts its own rip; then `wait-for-rip` and `expect-rip-complete`. Better as its own section after Z7 with one disc, so the census still reads rather than rips |
| Finding a release by hand (R207) | After E, on the reference disc: search for it by text and by a pasted release URL, and `expect-identified` with the reference release; on Z10's unknown disc, a search that finds nothing says so. UX |
| Checking an old rip (R204) | After R: check F's whole-disc rip from its files (AccurateRip and CTDB) and expect the same per-track results as F's own log; a copy with a deliberate offset error is found and named. ARCHIVAL |

## Hardware test checklist

**Five things below still need a person, four of them at a real drive.** Everything else this list
once held is done, or is tested another way. The table at the end says where each old
item went.

You need the drive, any audio CD and roughly half an hour, most of it the drive
reading. Do the five in any order. They are not evidence toward a version: only a
whole Full acceptance run is ([`testing.md`](testing.md) §5B holds that record).

**To report a result:** say which item, and what you saw. Then choose
**Help → Report a problem → Open logs folder** and send `log.txt` and `problems.txt`. Never send audio.

**When an item passes,** delete it here, write the date in its table row, and add it to
[`session-log.md`](session-log.md).

Other by-hand checks sit beside the test they belong to, and are not repeated here:

- What the Full acceptance run cannot do, and what to do instead (a restart, a power
  off, a suspend, special discs, a second computer): Part F, *F14*.
- A drive unplugged and plugged back in, a hard kill, a new disc noticed by itself:
  Part A, *A9b*.
- The console closed during a rip: the pre-built test *Close the console mid-rip*. It
  closes the console, not Platterpus itself, so it does not cover the first item below.

### By hand 1 — [ ] Close Platterpus while a rip reads

*The old A11 and A13; `TASKS.md` R325.* A script cannot do this, because closing the
main window ends the script too. Tests hold the code that stops the drive. Only a real
drive shows that it stops, and that the rip's log is finished properly.

1. Start a rip of a whole disc and wait until it is reading track 2.
2. Close the window with its close button. **Quit Platterpus?** opens. Answer **Yes**.
3. Wait until the drive is quiet, then press the drive's eject button.
4. In a terminal, check the log the rip left. Use the album folder's own `.log`, not
   the `(EAC-compatible).log`, and keep the quotes:

   ```sh
   ~/.local/bin/cyanrip -Y "/full/path/to/the album.log"; echo "exit $?"
   ```

5. Start Platterpus again and start another rip. If *Album already ripped* opens, choose
   **Rip to a new folder**. While it reads, press **Cancel**, close the window and
   answer **Yes**, all within five seconds. Then do step 3 again.

**You should see:** the window goes at once, both times. The drive stops within about
two minutes: Platterpus waits that long, with no window, for cyanrip to finish its log.
The tray opens on the first press. The check prints `exit 0`. In `log.txt`, after a
`window close requested` line that ends `(rip active=True)`, there is a line that reads
`exit check: nothing holds /dev/sr0; no ripper process is running`.

**It failed if:** the desktop reports a crash, the drive is still turning after five
minutes, the eject button does nothing, the check prints another number, or the
`exit check` line says `STILL HELD` or `STILL RUNNING`.

### By hand 2 — [ ] Stop the drive's cache check

*The old A14; `TASKS.md` R53.* The check runs a program, `cd-paranoia`, inside the
container. Tests show that Platterpus tells it to stop. Only a real drive shows that the
disc stops too, and that the check starts by itself on a drive it has never measured.
Straight after Part A's reinstall is the best time: if you did not keep your settings,
every drive is new again.

1. Put an audio CD in and open **Settings → Set up drive…**. On a drive never measured,
   the check starts with no click. On a drive already measured nothing starts: press
   **Re-analyze cache**. (On a new drive the check of its reading speed follows by
   itself; `TASKS.md` R457. **Skip check** stops that one the same way.)
2. Wait about 15 seconds and press **Skip check**.
3. Start the check again with its button, wait about 15 seconds, and close the *Set up
   drive* window.

**You should see:** after step 2 the window says *Check stopped.* and still answers.
After each stop the disc slows down within a few seconds. `log.txt` has
`Skip check pressed`, then `cache probe: stopped by Platterpus`. On a new drive it also
has `automatic cache check for /dev/sr0: start`.

**It failed if:** the disc goes on spinning for minutes, or this still prints a line ten
seconds after a stop:

```sh
ps aux | grep '[c]d-paranoia'
```

### By hand 3 — [ ] Start Platterpus with no disc in the drive

*The old F3, case 1; `TASKS.md` R339.* The cyanrip fork asked for cyanrip's own words
and exit number when the drive is empty. A test run cannot take the disc out.

1. Take the disc out, close the empty tray and start Platterpus.
2. Once the disc panel has answered, put any CD in and click nothing.

**You should see:** the panel quotes cyanrip's own words, then says *The drive reports no
disc. Insert one and it is read automatically*. After step 2 the disc is read by itself.
`log.txt` has a line with `cyanrip exited`, a number, the command and what cyanrip
printed. That line is what the fork needs, so send it.

**It failed if:** Platterpus offers to rip an unknown album with no disc in, step 2 needs
a click, or `log.txt` has no `cyanrip exited` line.

### By hand 4 — [ ] See the desktop notification when a rip ends

*The old B5.* The records filed in this repository say it was sent after 28 rips. No
record says that a person has seen one, and a log cannot know.

1. In **Settings → Configure Platterpus…**, check that **Show a desktop notification when
   a rip finishes** is ticked.
2. Untick every track but one, start the rip, and work in another program until it ends.

**You should see:** a desktop notification titled *Platterpus — rip complete*, with the
same words as the status line in the window. It lasts a few seconds.

**It failed if:** nothing appears. Look in `log.txt` for `completion notification`:
*posted* means the desktop did not show it, and *skipped* gives the reason.

### By hand 5 — [ ] Clear old files, and see them in the Trash

*New on 2026-12-26, amended 2026-12-28; `TASKS.md` R446 and R509.* Tests hold which files are listed and that the
music never is, with a stand-in for the Trash. Only a real desktop shows that the files
arrive there and can be put back. No disc is needed.

1. Open **Tools → Clean up old files…**, set **List** to *Everything Platterpus does not
   need*, and read the list. Your music, your settings and the app must not be in it, and
   what is under *Not offered now* must say why.
2. Leave one test run ticked, untick everything else, and press **Move to the Trash**.
3. Open the desktop's Trash and use its *Restore*.
4. Start a rip, open **Tools → Clean up old files…** again, then cancel the rip.

**You should see:** after step 2 the row is gone, and the last line of the window reads
*Cleared 1 item*, with its size. After step 3 the folder is back in `~/Downloads/output-platterpus/tests/`
with its files. In step 4 a message says that a rip is running, and no list opens.

**It failed if:** anything of yours is in the list, the folder is not in the Trash, or the
list opens during a rip.

### By hand 6 — [ ] Close the window in the middle of a test, and get its file

*New on 2026-12-28; `TASKS.md` R510.* Tests hold the packing, also after a crash, with a
stand-in for the ripper. Only a real run shows that a rip cut short in it is in the file.

1. Start **Quick** in **Tools → Run tests…**, and close Platterpus while it rips.
2. Start Platterpus again and wait a minute.

**You should see:** before step 1 ends, a question that names the rip and the test, and
says that the next start packs what the test had. After step 2, a line at the bottom of
the window with a button that opens the folder, and in it one file named for that test.

**It failed if:** there is no such file, or it holds no `transcript.txt` or no `log.txt`.

### Where every old item went

This list was a run sheet written for versions 0.5.19 to 0.6.0. It was rewritten on
2026-12-24 (`TASKS.md` R170). The old text, with every step, is this file as it stood at
the tag `v0.7.141`.

**The ids are this list's own.** Its A11 is not Part A's A11, and its F1 to F3 are not
Part F's headings of the same name. An id is never used again.

In the last column, **Full** is the Full acceptance run (**Tools → Run tests…**) with the
letter of the section that does the check. **Test** is an automated test that needs no
drive. **Done** was settled on the date given, or no longer applies.

| Old id | What it asked | Where it is now |
|---|---|---|
| 0 | Update to the release under test | **Full** A, which stops unless Platterpus and cyanrip are the newest pair. The update itself is Part A, *A10* |
| A10 | Typed titles land on the right files when tracks are unticked | **Done** 2026-07-30, on a 16-track CD-R. **Full** Z12 checks the tags of an unknown disc |
| A11 | Cancel, then quit within five seconds | **Stays:** by hand 1. Partly passed 2026-07-30: the drive was freed 5.1 s after Cancel and the tray was open at 8.0 s, but the log could not show that the quit fell inside the five seconds. The tray no longer opens by itself after a Cancel |
| A12 | Force stop is recorded as *cancelled*, not as a failure | **Test** `test_ui_main_window.py::test_force_stop_records_the_users_choice_as_a_cancellation` |
| A13 | Closing the window during a rip does not crash | **Stays:** by hand 1 |
| A14 | Stopping the cache check stops the disc | **Stays:** by hand 2 |
| A15 | Quitting during the startup dependency check is quick | **Test** `test_qthread_ownership.py::test_every_worker_cancel_is_actually_invoked_at_a_stop_site` |
| A16 | *Rescan disc* during a scan stops the old reader | **Test** `test_ui_main_window.py::test_a_rescan_frees_the_superseded_probes_drive_before_the_new_probe` |
| A17 | A disc that cannot be read says why | **Test** `test_cyanrip_backend.py::test_a_failed_disc_probe_raises_instead_of_looking_like_an_unknown_disc`. Its one risk, a good disc refused, would stop **Full** at E |
| A18 | *Set up drive* never cuts off its own text | **Test** `test_ui_drive_setup_dialog.py::test_the_dialog_cannot_be_shrunk_until_its_text_is_clipped`. **Full** D takes its picture |
| A19 | The gap row of the EAC-layout log uses EAC's words | **Done:** failed 2026-07-30, fixed in 0.5.19. **Test** `test_eac_log_export.py::test_gap_row_matches_the_forks_ACTUAL_published_wording` |
| A20 | A folder with files left by an earlier rip: they are not tagged, converted or given a cover | **Test** `test_rip_files.py::test_master_files_exclude_a_cancelled_rips_leftovers`, and the rest of that file. **Full** H2 replaces a rip in its own folder and checks the album |
| A21 | A tagging failure is never reported as *Done* | **Test** `test_ui_main_window.py::test_tagging_failure_reaches_the_json_report_as_an_issue` |
| A22 | *In the database, but no match* reads as its own answer. The owner's words: *"we need to be able to confidently be the gold standard first-burn proof as well"* | **Test** `test_surface_consistency.py::test_the_log_and_the_results_table_agree_on_the_accuraterip_state`. **Full** F takes the picture of the results |
| A23 | A green *Bit-perfect* never returns over a failed check | **Test** `test_audit_regressions.py::test_a_recorded_downgrade_survives_a_later_log_parse` |
| A24 | The one report file holds the logs, the cue and the disc's track count | **Full** F (`expect-album-audit`). **Test** `test_report_artifacts.py`. The report's version number is `rip_report.REPORT_SCHEMA_VERSION` |
| A25 | A disc that proves the pregap-length fix | **Done** 2026-08-04: ten tracks of the reference disc had one, and track 2's length of 160 frames was right ([the session's sheet](archive/rig-session-c5fb909.md), step 1). A disc whose own table of contents declares a pregap has still not been found: **Full** Z7 reads every other disc you put in |
| A26 | The *open* buttons never do nothing | **Test** `test_ui_external_open.py`, every button. Whether a file with no program to open it was the cause of the owner's report was never settled. If a button does nothing again, look for `declined to open` in `log.txt` |
| A27 | Why a cancelled rip left a 0-byte `.cue` | **Done:** cyanrip kept the text in memory until it had enough to write. The fork fixed it (`docs/handshake/outbound/round-3.md`). **Test** `test_rip_audit.py::test_empty_audio_after_a_cancel_is_reported_as_expected` covers empty audio files |
| A28 | A cancelled rip's log never says *All tracks accurately ripped* | **Test** `test_audit_regressions.py::test_the_attested_log_cannot_say_incomplete_at_the_top_and_all_at_the_bottom`. **Full** I cancels a rip and checks its log |
| B2 | An interrupted rip says so | **Done** 2026-07-30. **Test** `test_eac_log_export.py::test_interrupted_rip_is_declared_not_silently_complete` |
| B3 | Quitting during the securing pass is written in the log | **Test** `test_eac_log_export.py::test_a_cancelled_securing_pass_names_the_cancel_as_the_cause`. **Full** Z13 cancels in that pass |
| B5 | The desktop notification | **Stays:** by hand 4 |
| B5c | One scroll bar, and the wheel always works | **Test** `test_ui_rip_progress.py::test_the_pane_never_shows_two_scrollbars_at_once` and `test_no_scroll_surface_is_nested_inside_another`. The nesting was what made the dead spots |
| B6 | Your own `cover.jpg` survives a second rip | **Test** `test_audit_regressions.py::test_embed_only_cover_art_never_touches_an_existing_cover_file` |
| B7 | A read offset out of range is refused | **Full** C, which tries 99999 and -99999 and checks the drive's offset is unchanged |
| B8 | Uninstall removes `cd-paranoia` too | Part A, *A1* and *A2*: the uninstaller looks again and names anything left. **Test** `test_deps_host_teardown.py::test_default_uninstall_removes_everything_and_the_rescan_finds_nothing` |
| B9 | Started from its icon, the app finds its tools | **Full** D (`expect-installed dependencies`) and S (the shortcuts and tools), when you start Platterpus from the menu |
| C2 | The same disc ripped twice gives the same tracks | **Full** R rips the whole disc five times, and P6 compares pairs of track 3. The value it expected for track 5 was wrong: Part B's note |
| C4 | The *Rip?* column | **Full** H to K rip chosen tracks. **Test** `test_ui_track_table.py::test_set_only_selected_ticks_just_those` and `test_set_all_selected_false_then_validate_fails` |
| C5 | Every track read twice | **Full** N, the whole disc |
| C8 | The app works without `cd-paranoia` | **Test** `test_cache_probe.py::test_describe_distinguishes_the_three_unknown_causes` and `test_preflight.py::test_check_dependencies_optional_missing_warns` |
| C9 | The cache check with no disc, or closed part way | No disc: **Test** `test_cache_check_auto.py::test_the_check_does_not_start_with_a_saved_verdict_no_disc_or_a_busy_drive`. Closed part way: by hand 2 |
| C10 | Settings survive a restart | **Full** D2, which reads the saved file. **Test** `test_config.py::test_save_then_load_roundtrip` |
| C11 | Settings that contradict each other still rip | **Full** J2 (every track, with no extra reads). **Test** `test_eac_log_export.py::test_single_read_track_has_no_fabricated_test_crc` |
| C12 | The log's checksum survives the move to the library | **Full** J2 moves a finished rip. **Test** `test_eac_log_export.py::test_checksum_is_openly_verifiable_with_a_plain_sha256`; the move itself is `test_library_move.py` |
| C13 | An update loses no setting | **Full** S (`expect-installed drive`). An unmounted library: **Test** `test_audit_regressions.py::test_an_unmounted_volume_is_a_warning_not_a_config_rewrite` |
| C16 | Help, tooltips, *About* and copying a value | **Test** `test_ui_help_dialogs.py`, `test_setting_homes.py`, `test_ui_disc_info_panel.py` and `test_ui_main_window.py::test_scan_force_stopped_shows_clean_message` |
| D1 | Does a rip of some tracks still ask AccurateRip? | **Done** 2026-07-30: yes |
| D1b | The same, on a disc AccurateRip knows | **Done** 2026-11-03: a rip of track 1 alone was verified ([`cyanrip-fork.md`](cyanrip-fork.md) §3.3). **Full** K1 to K9 ask again each run |
| D2 | Does the drive report C2 errors? | **Done** 2026-07-30: cyanrip says so itself. **Full** U reads the drive's own answer |
| D3 | EAC lists pregaps that cyanrip did not | **Done:** the fork reads them from the disc's sub-channel now (`PLANNING.md` KDD-32). **Full** P4 compares every rip's list |
| D4 | Should titles you type for an unknown disc also name its files? | **Yes** (the owner, 2026-12-24; `TASKS.md` R430), as EAC does. **Full** Z12 types a title and reads the file's name. **Test** `test_ui_main_window.py::test_an_unknown_discs_files_are_named_after_the_titles_you_typed` |
| E | Build cyanrip by hand | **Done:** setup builds the approved build (`PLANNING.md` KDD-33) |
| F1 | A track after the first with a real pregap | **Done** 2026-08-04, with A25. **Full** P4 |
| F2 | The over-read log line | **Full** T4 to T6, which reads past the end with a limit. Leave **Overread** off on the BDR-209D: on 2026-07-22, before the fork put a limit on that read, it held the drive for about 23 minutes ([`dependency-contracts.md`](dependency-contracts.md)) |
| F3 | What cyanrip says when it refuses (the forced-error corpus), five cases | **Stays** for case 1, no disc: by hand 3. **Full** V has case 2 (no such device) and case 4 (a track the disc lacks); P2 has case 3 (no offset). Case 5 (a speed refused): Y asks the BDR-209D for speeds from 1 to 48, more than it declares, and the *Any drive* test asks another drive |
| B1, B4, C1, C3, C6, C7, C14, C15 | Numbers this list never had | **Done** or dropped before it was numbered on 2026-07-30. The runs are in `docs/archive/session-log-to-2026-10-15.md` |
| Reference table | The test computer, the drive, the disc | Each run's bundle records the computer and the versions. The disc's CRCs are Part B's table. Two facts other files look up here follow this table |
| *Wording changes* | Words in 0.5.19 to 0.6.0 that were changed on purpose | **Done:** see the archived changelog, `docs/archive/changelog-to-0.6.66.md` |
| *Priority* and *Send back* | What to do first, and what to send | Gone with the items. Each test run now leaves one bundle to send |

**The reference disc** is The Police, *Every Breath You Take: The Classics*, 14 tracks:
MusicBrainz release `d14a7546-815b-43c6-8af6-35cff6cee1d0`, disc ID
`pNtImOkdBm9RMBIalzx0w9cfsYY-`. Track 3 is a weak spot on that disc, not a fault in the
app: its first six runs gave `52DFDF7D`, `3D8FCF0C`, `59D352DD` and `1AC787A1`.

**The reference drive** is a Pioneer BDR-209D. Its read offset is **+667**, and
Platterpus says of it *"confirmed — two independent sources agree"*.

---

## Reporting template

```
### Test report
Environment : (paste the §0 block)
Ran         : A1–A11 ✓/✗ per step  |  Part C row: ____  |  Part D rows: ____
EAC parity  : cyanrip CRCs match Part B baseline? ✓/✗   (attach the .log + EAC log)
Cases       : Test N ✓/✗ + Record-box values
Failures    : (step/case ID + what happened, verbatim)
Logs        : ~/Downloads/output-platterpus/logs/log.txt  +  the rip .log
```

File issues at the repo's Issues page (Help → About Platterpus has the link). Keep one
issue per distinct failure.

## After a test passes

- Update the marker (`[ ]` → `[x]`, or `[?]` on failure) with the date and notes.
  In the **Hardware test checklist** a passed item is removed instead: the date goes in
  its row of that section's table, and the record in `docs/session-log.md`.
- Land the follow-up the test unblocks (Test 1 → GUI wiring; Tests 3/4/5/6 →
  README updates; Test 7 → README caveat removal).
- Update `TASKS.md` and `CHANGELOG.md`.

---

*Last updated for Platterpus v0.7.143.*
